import asyncio
import json
import os
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

import httpx
from loguru import logger
from mitmproxy.http import HTTPFlow, Response

from models.mitmproxy_common import FlowItem
from utils.http_defaults import DEFAULT_HTTP_TIMEOUT
from utils.mitm_body_encoding import decode_body, infer_encoding

from .runtime_config import RuntimeConfig
from .local_mock import (
    build_local_mock_headers,
    format_local_mock_file_error,
    load_local_mock_content,
    match_local_mock_rule,
)


class MockHandle:
    BREAKPOINT_WAIT_TIMEOUT_SECONDS = 180.0
    BREAKPOINT_MOCK_PROBE_TIMEOUT_SECONDS = 0.2
    # mock 响应头透传黑名单（小写比较）：
    # content-encoding —— httpx 探测时已自动解压 body，透传压缩声明会与明文 body 不一致导致解压失败；
    # content-length —— Response.make 赋值 content 时按新 body 自动重算；
    # transfer-encoding/connection/keep-alive —— 逐跳头，仅对 mock 服务器到代理这一跳有意义。
    MOCK_RESPONSE_HEADER_SKIP = frozenset(
        {"content-length", "content-encoding", "transfer-encoding", "connection", "keep-alive"}
    )

    def __init__(
        self,
        flow_dispatcher=None,
        emit_flows: bool = True,
        breakpoint_manager=None,
    ):
        self._flow_dispatcher = flow_dispatcher
        self._emit_flows = emit_flows
        self._breakpoint_manager = breakpoint_manager
        # mock 探测复用的 httpx 客户端，按代理会话（MockHandle 实例）持有
        self._mock_client: httpx.AsyncClient | None = None
        self._mock_client_loop: asyncio.AbstractEventLoop | None = None
        # 存活的 flow 引用表（flow_id → HTTPFlow）：原始 Body 字节只在 flow 对象上，
        # 编码选择器手动重解码时按 id 取回。会话结束随 MockHandle 一起释放。
        self._live_flows: dict[str, HTTPFlow] = {}

    async def _get_mock_client(self) -> httpx.AsyncClient:
        """
        获取 mock 探测复用的 AsyncClient。

        连接池按代理会话复用，避免每个请求重建连接与 TLS 握手；
        事件循环变化（如代理重启后换了 loop）时自动重建，防止客户端绑定到已关闭的 loop。
        :return: 可复用的 httpx 异步客户端
        """
        loop = asyncio.get_running_loop()
        client = self._mock_client
        if client is None or client.is_closed or self._mock_client_loop is not loop:
            if client is not None and not client.is_closed:
                try:
                    await client.aclose()
                except Exception as e:
                    logger.debug(f"关闭旧 mock 探测客户端失败: {e}")
            client = httpx.AsyncClient(
                timeout=DEFAULT_HTTP_TIMEOUT,
                follow_redirects=True,
                limits=httpx.Limits(
                    max_connections=50,
                    max_keepalive_connections=20,
                    keepalive_expiry=30.0,
                ),
            )
            self._mock_client = client
            self._mock_client_loop = loop
        return client

    async def aclose_client(self):
        """
        关闭 mock 探测客户端，代理会话结束时调用，释放连接池资源。
        :return:
        """
        client = self._mock_client
        self._mock_client = None
        self._mock_client_loop = None
        if client is not None and not client.is_closed:
            try:
                await client.aclose()
            except Exception as e:
                logger.debug(f"关闭 mock 探测客户端失败: {e}")

    def _emit_flow(self, event_type: str, item: FlowItem):
        """
        分发流量事件到上层。
        :param event_type: 事件类型（new/update）
        :param item: 流量对象
        :return:
        """
        if not self._emit_flows:
            return
        if self._flow_dispatcher:
            self._flow_dispatcher(event_type, item)
            return
        # 无分发器时（如 helper 子进程内直接运行 mock）事件无处投递，仅保留调试日志。
        logger.debug(f"flow 事件无分发器，已丢弃 event_type={event_type}, flow_id={getattr(item, 'id', '')}")

    async def request(self, flow: HTTPFlow):
        """
        处理请求阶段：记录流量、按规则执行断点、再执行 mock/真实请求逻辑。
        :param flow: mitmproxy 请求流
        :return:
        """
        config = RuntimeConfig.get()
        path = str(flow.request.path or "")

        # ===== 流量过滤：命中规则的流量完全放行，不记录、不 mock、不延迟 =====
        # 系统代理模式下全机器流量都会进入这里，静态资源等无关请求直接放行，
        # 避免每条流量全量构造 FlowItem 拖慢代理与 UI 链路。
        if config and self._is_flow_filtered(config, path):
            flow.metadata["flow_filtered"] = True
            return

        item = FlowItem(
            id=flow.id,
            method=flow.request.method,
            url=flow.request.pretty_url,
            path=flow.request.path,
            status_code=None,
            size=0,
            time=datetime.now(),
            request_scheme=flow.request.scheme,
            request_host=self._resolve_request_host(flow),
            request_port=flow.request.port,
            request_http_version=flow.request.http_version,
            request_query=self._format_query(flow),
            request_headers=self._format_headers(
                self._iter_items(flow.request.headers)
            ),
            request_cookies=self._format_headers(
                self._iter_items(flow.request.cookies), separator="="
            ),
            request_form=self._format_headers(
                self._iter_items(flow.request.urlencoded_form),
                separator="=",
            ),
            request_content_type=flow.request.headers.get("content-type", ""),
            client_address=self._format_address(flow.client_conn.peername),
            server_address=self._format_address(flow.server_conn.address),
        )
        # Body 解码放在构造后：需按 content_type 走编码链，同时回填实际编码供前端选择器默认选中
        request_content = self._resolve_message_content(flow.request)
        item.request_body, item.request_body_encoding = self._format_content(
            request_content,
            item.request_content_type,
        )

        flow.metadata["ui_item"] = item
        flow.metadata["breakpoint_matched"] = False
        # 注册存活 flow：供编码选择器手动重解码时按 id 取回原始字节
        self._live_flows[flow.id] = flow

        self._emit_flow("new", item)

        if not config:
            return

        if self._is_breakpoint_match(config, flow):
            flow.metadata["breakpoint_matched"] = True
            try:
                item.breakpoint_matched = True
                item.breakpoint_stage = "request"
                item.breakpoint_paused = True
                item.breakpoint_status_text = "请求已暂停，等待放行"
                self._emit_flow("update", item)

                pause_started_at = datetime.now()
                override_payload = await self._wait_for_breakpoint_continue(
                    flow.id, "request"
                )
                wait_ms = int((datetime.now() - pause_started_at).total_seconds() * 1000)
                flow.metadata["breakpoint_wait_ms"] = wait_ms
                self._apply_request_override(flow, override_payload)
                self._update_request_item(item, flow)
                item.breakpoint_stage = "request"
                item.breakpoint_paused = False
                item.breakpoint_status_text = "请求已放行，等待响应"
                self._emit_flow("update", item)
                logger.info(
                    f"断点请求已放行 flow_id={flow.id}, wait_ms={wait_ms}"
                )
            except Exception as e:
                item.breakpoint_stage = "request"
                item.breakpoint_paused = False
                item.breakpoint_status_text = f"请求断点处理异常，已自动放行: {e}"
                self._emit_flow("update", item)
                logger.exception(f"请求断点处理异常 flow_id={flow.id}: {e}")

        # ===== 请求延迟 =====
        if config.request_delay.enabled and path in config.request_delay.delay_path:
            await asyncio.sleep(config.request_delay.delay)

        # ===== mock开关 =====
        if not config.is_mock:
            return

        # ===== include/exclude =====
        include_paths = self._split_paths(config.include)
        exclude_paths = self._split_paths(config.exclude)

        if config.open_include and path not in include_paths:
            return

        if config.open_exclude and path in exclude_paths:
            return

        # ===== 本地文件 Mock：命中规则直接返回本地文件内容，短路远程 mock 探测 =====
        # 大数据量响应模板（十几MB级别）不宜入库，规则值直接指向本地文件；
        # 命中本地规则后不再探测远程 mock 服务，未命中落回远程探测链路。
        if getattr(config, "local_mock_enabled", False):
            local_rule = match_local_mock_rule(
                getattr(config, "local_mock_rules", None) or [],
                flow.request.method,
                path,
            )
            if local_rule is not None:
                await self._apply_local_mock(flow, item, local_rule)
                return

        try:
            probe_timeout = DEFAULT_HTTP_TIMEOUT
            if flow.metadata.get("breakpoint_matched"):
                probe_timeout = self.BREAKPOINT_MOCK_PROBE_TIMEOUT_SECONDS
            json_data, form_data = self._build_mock_payload(flow, config.add_body)
            headers = self._parse_key_values(config.add_headers)

            client = await self._get_mock_client()
            # 复用连接池的同时清理 cookie，避免 mock 服务端的会话状态跨请求残留
            client.cookies.clear()
            resp = await client.post(
                f"{config.mock_server}{path}",
                json=json_data,
                data=form_data,
                headers=headers,
                timeout=probe_timeout,
            )

            if resp.status_code == 505:
                logger.info(f"mock 未命中规则，继续真实请求: {path}")
                return

            # 全量透传 mock 响应头（含 mockId 与用户在响应头模板中配置的自定义头），
            # 保持与直连 mock 服务器行为一致；按 multi_items 逐条编码添加，
            # 避免多条 Set-Cookie 被字典形式合并。元组列表形式 make 不做 str 转换，需显式编码为 bytes。
            # 黑名单外的标准头（server/date 等）一并透传，与真实服务器响应语义一致。
            passthrough_headers = [
                (key.encode("utf-8", "surrogateescape"), value.encode("utf-8", "surrogateescape"))
                for key, value in resp.headers.multi_items()
                if key.lower() not in self.MOCK_RESPONSE_HEADER_SKIP
            ]

            flow.response = Response.make(
                resp.status_code,
                resp.content,
                passthrough_headers,
            )

        except httpx.TimeoutException:
            logger.info(
                f"mock 规则探测超时，继续真实请求: {path}, timeout={probe_timeout}s"
            )
            return
        except Exception as e:
            logger.exception(e)

    async def _apply_local_mock(self, flow: HTTPFlow, item: FlowItem, rule):
        """
        执行本地文件 Mock：读本地文件内容构造响应并直接返回。

        处理顺序：规则延迟 → 线程池读文件（带 mtime 缓存）→ Response.make 构造响应。
        文件读取失败时不放行真实请求也不探测远程 mock（规则已命中，语义上是"这个
        路径就该被 mock"），返回 500 并在 UI 标注原因，便于发现文件被移动/删除。

        :param flow: mitmproxy 请求流
        :param item: UI 流量对象
        :param rule: 命中的本地 mock 规则
        """
        if rule.delay_ms and rule.delay_ms > 0:
            await asyncio.sleep(rule.delay_ms / 1000.0)

        try:
            content = await load_local_mock_content(rule.file_path)
        except Exception as e:
            message = format_local_mock_file_error(rule.file_path, e)
            logger.error(message)
            if item:
                item.mock_source = f"local-file(错误: {e})"
                self._emit_flow("update", item)
            flow.response = Response.make(
                500,
                message.encode("utf-8"),
                {"content-type": "text/plain; charset=utf-8"},
            )
            return

        flow.response = Response.make(
            rule.status_code,
            content,
            build_local_mock_headers(rule),
        )
        if item:
            item.mock_source = f"local-file({os.path.basename(rule.file_path)})"
        logger.info(
            f"本地mock命中 rule={rule.name}, path={flow.request.path}, "
            f"file={rule.file_path}, bytes={len(content)}, status={rule.status_code}"
        )

    async def response(self, flow: HTTPFlow):
        """
        处理响应阶段：记录响应详情并在断点命中时暂停，支持放行前修改响应。
        :param flow: mitmproxy 请求流
        :return:
        """
        # 请求阶段已过滤的流量，响应阶段同样完全放行
        if flow.metadata.get("flow_filtered"):
            return

        logger.info(
            f"收到响应 flow_id={flow.id}, path={flow.request.path}, status={getattr(flow.response, 'status_code', None)}"
        )
        item = flow.metadata.get("ui_item")
        if item:
            self._update_response_item(item, flow)
            self._emit_flow("update", item)

        config = RuntimeConfig.get()
        if not config:
            return

        path = flow.request.path
        if config.response_delay.enabled and path in config.response_delay.delay_path:
            await asyncio.sleep(config.response_delay.delay)

        if not item:
            return

        if not flow.metadata.get("breakpoint_matched"):
            return

        try:
            item.breakpoint_matched = True
            item.breakpoint_stage = "response"
            item.breakpoint_paused = True
            item.breakpoint_status_text = "响应已暂停，等待放行"
            self._emit_flow("update", item)

            override_payload = await self._wait_for_breakpoint_continue(flow.id, "response")
            self._apply_response_override(flow, override_payload)
            self._update_response_item(item, flow)
            item.breakpoint_stage = "response"
            item.breakpoint_paused = False
            item.breakpoint_status_text = "响应已放行"
            self._emit_flow("update", item)
            logger.info(f"断点响应已放行 flow_id={flow.id}")
        except Exception as e:
            item.breakpoint_stage = "response"
            item.breakpoint_paused = False
            item.breakpoint_status_text = f"响应断点处理异常，已自动放行: {e}"
            self._emit_flow("update", item)
            logger.exception(f"响应断点处理异常 flow_id={flow.id}: {e}")

    async def error(self, flow: HTTPFlow):
        """
        处理请求错误（如连接失败/超时），避免界面看起来“无响应”。
        :param flow: mitmproxy 请求流
        :return:
        """
        error_message = str(getattr(flow, "error", "") or "")
        logger.warning(
            f"请求异常 flow_id={flow.id}, path={flow.request.path}, error={error_message}"
        )
        item = flow.metadata.get("ui_item")
        if not item:
            return

        item.status_code = 0
        item.response_reason = "ERROR"
        item.response_http_version = ""
        item.response_headers = ""
        item.response_body = error_message
        item.response_content_type = "text/plain"
        item.response_body_encoding = "utf-8"
        item.duration_ms = self._calculate_duration_ms(flow, item)
        item.breakpoint_paused = False
        item.breakpoint_stage = ""
        item.breakpoint_status_text = f"请求失败: {error_message}"
        self._emit_flow("update", item)

    async def _wait_for_breakpoint_continue(self, flow_id: str, stage: str) -> dict:
        """
        等待 UI 放行断点。
        :param flow_id: 流量id
        :param stage: 断点阶段（request/response）
        :return: 覆盖数据
        """
        manager = self._breakpoint_manager
        if not manager:
            return {}
        try:
            payload = await asyncio.wait_for(
                manager.wait_for_continue(flow_id, stage),
                timeout=self.BREAKPOINT_WAIT_TIMEOUT_SECONDS,
            )
            return payload if isinstance(payload, dict) else {}
        except asyncio.TimeoutError:
            logger.warning(
                f"断点等待超时，自动放行 flow_id={flow_id}, stage={stage}, timeout={self.BREAKPOINT_WAIT_TIMEOUT_SECONDS}s"
            )
            return {}
        except Exception as e:
            logger.warning(f"断点等待异常 flow_id={flow_id}, stage={stage}, err={e}")
            return {}

    def _is_flow_filtered(self, config: Any, path: str) -> bool:
        """
        判断当前请求是否命中流量过滤规则。

        规则按逗号或换行分隔；以 . 开头的规则按路径后缀匹配（忽略大小写），
        其余规则按路径子串匹配；query 部分不参与匹配。
        :param config: 运行时配置
        :param path: 请求路径（可含 query）
        :return: 是否命中过滤（命中则完全放行，不记录）
        """
        enabled = bool(getattr(config, "flow_filter_enabled", False))
        raw_pattern = str(getattr(config, "flow_filter_pattern", "") or "").strip()
        if not enabled or not raw_pattern:
            return False

        normalized_path = path.split("?", 1)[0].lower()
        if not normalized_path:
            return False

        for token in self._split_paths(raw_pattern):
            rule = token.lower()
            if not rule:
                continue
            if rule.startswith("."):
                if normalized_path.endswith(rule):
                    return True
            elif rule in normalized_path:
                return True
        return False

    def _is_breakpoint_match(self, config: Any, flow: HTTPFlow) -> bool:
        """
        判断当前请求是否命中断点规则。
        :param config: 运行时配置
        :param flow: mitmproxy 请求流
        :return: 是否命中
        """
        enabled = bool(getattr(config, "breakpoint_enabled", False))
        raw_pattern = str(getattr(config, "breakpoint_pattern", "") or "").strip()
        if not enabled or not raw_pattern:
            return False

        patterns = self._split_paths(raw_pattern)
        if not patterns:
            return False

        url = str(flow.request.pretty_url or "")
        path = str(flow.request.path or "")
        for pattern in patterns:
            if pattern and (pattern in url or pattern in path):
                return True
        return False

    def _update_request_item(self, item: FlowItem, flow: HTTPFlow):
        """
        按当前 flow 更新请求侧展示字段。
        :param item: 流量对象
        :param flow: mitmproxy 请求流
        :return:
        """
        item.method = flow.request.method
        item.url = flow.request.pretty_url
        item.path = flow.request.path
        item.request_scheme = flow.request.scheme
        item.request_host = self._resolve_request_host(flow)
        item.request_port = flow.request.port
        item.request_http_version = flow.request.http_version
        item.request_query = self._format_query(flow)
        item.request_headers = self._format_headers(self._iter_items(flow.request.headers))
        item.request_cookies = self._format_headers(
            self._iter_items(flow.request.cookies),
            separator="=",
        )
        item.request_form = self._format_headers(
            self._iter_items(flow.request.urlencoded_form),
            separator="=",
        )
        request_content = self._resolve_message_content(flow.request)
        item.request_body, item.request_body_encoding = self._format_content(
            request_content,
            flow.request.headers.get("content-type", ""),
        )
        item.request_content_type = flow.request.headers.get("content-type", "")

    def _update_response_item(self, item: FlowItem, flow: HTTPFlow):
        """
        按当前 flow 更新响应侧展示字段。
        :param item: 流量对象
        :param flow: mitmproxy 请求流
        :return:
        """
        duration_ms = self._calculate_duration_ms(flow, item)
        item.status_code = flow.response.status_code
        item.size = len(flow.response.content or b"")
        item.response_reason = getattr(flow.response, "reason", "")
        item.response_http_version = getattr(flow.response, "http_version", "")
        item.response_headers = self._format_headers(self._iter_items(flow.response.headers))
        response_content = self._resolve_message_content(flow.response)
        item.response_content_type = flow.response.headers.get("content-type", "")
        item.response_body, item.response_body_encoding = self._format_content(
            response_content,
            item.response_content_type,
        )
        item.duration_ms = duration_ms

    def _apply_request_override(self, flow: HTTPFlow, payload: dict):
        """
        应用请求阶段的编辑结果。
        :param flow: mitmproxy 请求流
        :param payload: 覆盖数据
        :return:
        """
        if not isinstance(payload, dict):
            return

        method = str(payload.get("method", "") or "").strip().upper()
        if method:
            flow.request.method = method

        request_url = str(payload.get("url", "") or "").strip()
        if request_url:
            flow.request.url = request_url

        if "headers" in payload:
            self._set_message_headers(flow.request, str(payload.get("headers", "") or ""))

        if "body" in payload:
            self._set_message_body(flow.request, payload.get("body"))

    def _apply_response_override(self, flow: HTTPFlow, payload: dict):
        """
        应用响应阶段的编辑结果。
        :param flow: mitmproxy 请求流
        :param payload: 覆盖数据
        :return:
        """
        if not isinstance(payload, dict) or not flow.response:
            return

        status_code_raw = payload.get("status_code")
        if status_code_raw not in (None, ""):
            try:
                status_code = int(status_code_raw)
                if status_code > 0:
                    flow.response.status_code = status_code
            except Exception:
                logger.warning(f"忽略非法响应状态码: {status_code_raw}")

        if "reason" in payload:
            reason = str(payload.get("reason", "") or "").strip()
            if reason:
                try:
                    flow.response.reason = reason
                except Exception:
                    pass

        if "headers" in payload:
            self._set_message_headers(flow.response, str(payload.get("headers", "") or ""))

        if "body" in payload:
            self._set_message_body(flow.response, payload.get("body"))

    def _set_message_headers(self, message: Any, raw_headers: str):
        """
        用编辑后的文本覆盖消息头。
        :param message: HTTP 请求或响应对象
        :param raw_headers: 文本头，按行分隔
        :return:
        """
        parsed_headers = self._parse_header_lines(raw_headers)
        if not parsed_headers:
            return
        try:
            message.headers.clear()
            for key, value in parsed_headers:
                message.headers.add(key, value)
        except Exception as e:
            logger.warning(f"覆盖消息头失败: {e}")

    def _set_message_body(self, message: Any, raw_body: Any):
        """
        用编辑后的文本覆盖消息体。
        :param message: HTTP 请求或响应对象
        :param raw_body: 文本消息体
        :return:
        """
        if raw_body is None:
            return
        body_text = str(raw_body)
        try:
            if hasattr(message, "set_text"):
                message.set_text(body_text)
            else:
                message.content = body_text.encode("utf-8", errors="replace")
        except Exception as e:
            logger.warning(f"覆盖消息体失败: {e}")

    def _parse_header_lines(self, raw_headers: str) -> list[tuple[str, str]]:
        """
        解析多行请求头文本。
        :param raw_headers: 文本头，支持 `Key: Value`
        :return: 键值对列表
        """
        result: list[tuple[str, str]] = []
        for line in (raw_headers or "").splitlines():
            current_line = line.strip()
            if not current_line:
                continue
            if ":" in current_line:
                key, value = current_line.split(":", 1)
            elif "=" in current_line:
                key, value = current_line.split("=", 1)
            else:
                continue
            key = key.strip()
            value = value.strip()
            if key:
                result.append((key, value))
        return result

    def _format_address(self, address) -> str:
        """
        格式化连接地址。
        :param address: 地址元组
        :return: host:port 文本
        """
        if not address:
            return ""
        if len(address) >= 2:
            return f"{address[0]}:{address[1]}"
        return str(address)

    def _format_query(self, flow: HTTPFlow) -> str:
        """
        格式化请求 query 参数。
        :param flow: mitmproxy 请求流
        :return: 文本 query
        """
        return self._format_headers(self._iter_items(flow.request.query), separator="=")

    def _resolve_request_host(self, flow: HTTPFlow) -> str:
        """
        解析请求 host。
        :param flow: mitmproxy 请求流
        :return: host 文本
        """
        request = flow.request
        candidates = [
            self._host_from_url(getattr(request, "pretty_url", "")),
            str(getattr(request, "pretty_host", "") or "").strip(),
            self._host_from_authority(getattr(request, "host_header", "")),
            self._host_from_authority(request.headers.get("host", "")),
            str(getattr(request, "host", "") or "").strip(),
        ]
        for candidate in candidates:
            if candidate:
                return candidate
        return ""

    def _host_from_url(self, url: str) -> str:
        """
        从 URL 提取 host。
        :param url: URL 文本
        :return: host
        """
        raw_url = str(url or "").strip()
        if not raw_url:
            return ""
        try:
            return str(urlsplit(raw_url).hostname or "").strip()
        except Exception:
            return ""

    def _host_from_authority(self, authority: str) -> str:
        """
        从 authority 提取 host。
        :param authority: host[:port] 文本
        :return: host
        """
        raw_authority = str(authority or "").strip()
        if not raw_authority:
            return ""
        if "://" not in raw_authority:
            raw_authority = f"tcp://{raw_authority}"
        try:
            return str(urlsplit(raw_authority).hostname or "").strip()
        except Exception:
            return ""

    def _calculate_duration_ms(self, flow: HTTPFlow, item: FlowItem) -> int | None:
        """
        计算请求耗时（毫秒）。
        :param flow: mitmproxy 请求流
        :param item: 流量对象
        :return: 耗时毫秒
        """
        request_start = getattr(flow.request, "timestamp_start", None)
        response_end = getattr(flow.response, "timestamp_end", None) or getattr(
            flow.response, "timestamp_start", None
        )
        if request_start and response_end and response_end >= request_start:
            return int((response_end - request_start) * 1000)

        elapsed = datetime.now() - item.time
        return max(int(elapsed.total_seconds() * 1000), 0)

    def _split_paths(self, raw_value: str) -> list[str]:
        """
        按换行与逗号拆分路径列表。
        :param raw_value: 原始文本
        :return: 路径列表
        """
        paths = []
        for line in (raw_value or "").splitlines():
            for item in line.split(","):
                value = item.strip()
                if value:
                    paths.append(value)
        return paths

    def _parse_key_values(self, raw_value: str) -> dict[str, str]:
        """
        解析 `k=v` 形式文本为字典。
        :param raw_value: 原始文本
        :return: 字典
        """
        values = {}
        for line in (raw_value or "").splitlines():
            if "=" not in line:
                continue
            key, value = line.split("=", 1)
            key = key.strip()
            value = value.strip()
            if key:
                values[key] = value
        return values

    def _build_mock_payload(self, flow: HTTPFlow, extra_body_raw: str):
        """
        构造发送到 mock 服务器的请求负载。
        :param flow: mitmproxy 请求流
        :param extra_body_raw: 额外 body 文本
        :return: (json_data, form_data)
        """
        extra_body = self._parse_key_values(extra_body_raw)
        form_data = dict(flow.request.urlencoded_form)

        json_data = None
        try:
            parsed = flow.request.json()
            json_data = parsed if parsed is not None else None
        except Exception:
            json_data = None

        if isinstance(json_data, dict) and extra_body:
            json_data = {**json_data, **extra_body}
        elif form_data and extra_body:
            form_data = {**form_data, **extra_body}
        elif extra_body and json_data is None:
            form_data = extra_body

        return json_data, form_data or None

    def _iter_items(self, mapping):
        """
        兼容 mitmproxy 映射对象迭代。
        :param mapping: mapping 对象
        :return: 键值对列表
        """
        try:
            return list(mapping.items(multi=True))
        except TypeError:
            return list(mapping.items())

    def _resolve_message_content(self, message) -> bytes:
        """
        获取 HTTP 消息内容，优先使用 mitmproxy 解码后的 body，失败时回退原始字节。
        :param message: 请求或响应对象
        :return: 原始字节
        """
        if message is None:
            return b""

        get_content = getattr(message, "get_content", None)
        if callable(get_content):
            content = None
            try:
                content = get_content(strict=False)
            except TypeError:
                try:
                    content = get_content()
                except Exception:
                    content = None
            except Exception:
                content = None
            if isinstance(content, bytes):
                return content
            if isinstance(content, bytearray):
                return bytes(content)
            if isinstance(content, str):
                return content.encode("utf-8", errors="replace")

        content = getattr(message, "content", None)
        if isinstance(content, bytes):
            return content
        if isinstance(content, bytearray):
            return bytes(content)
        if isinstance(content, str):
            return content.encode("utf-8", errors="replace")

        raw_content = getattr(message, "raw_content", None)
        if isinstance(raw_content, bytes):
            return raw_content
        if isinstance(raw_content, bytearray):
            return bytes(raw_content)
        if isinstance(raw_content, str):
            return raw_content.encode("utf-8", errors="replace")
        return b""

    def _format_headers(self, items, separator=": ") -> str:
        """
        格式化键值对文本。
        :param items: 键值对可迭代对象
        :param separator: 分隔符
        :return: 多行文本
        """
        lines = []
        for key, value in items:
            lines.append(f"{key}{separator}{value}")
        return "\n".join(lines)

    def _format_content(self, content: bytes, content_type: str) -> tuple[str, str]:
        """
        将字节内容按编码链解码为可展示文本，并返回实际使用的编码。
        编码链：Content-Type charset / 内容特征推断 → gb18030、utf-8 兜底 →
        utf-8 + replace 展示，不依赖本机系统编码（详见 utils/mitm_body_encoding.py）。
        :param content: 原始字节
        :param content_type: Content-Type
        :return: (文本内容, 实际使用的编码名称)；二进制内容编码返回空串
        """
        if not content:
            return "", "utf-8"

        normalized_type = (content_type or "").lower()
        if self._is_textual_content(normalized_type):
            text, encoding_name = decode_body(content, content_type)
            if "json" in normalized_type:
                try:
                    parsed = json.loads(text)
                    return json.dumps(parsed, indent=2, ensure_ascii=False), encoding_name
                except Exception:
                    return text, encoding_name
            return text, encoding_name

        # 非文本 Content-Type：utf-8 可解码且绝大多数为可打印字符才按文本展示，
        # 否则判定为二进制内容，不展示 Body（编码置空，前端隐藏编码选择器）
        try:
            text = content.decode("utf-8")
            printable = sum(ch.isprintable() or ch in "\r\n\t" for ch in text)
            if printable / max(len(text), 1) > 0.9:
                return text, "utf-8"
        except Exception:
            pass

        return f"<binary content: {len(content)} bytes>", ""

    def _infer_body_encoding(self, content: bytes, content_type: str) -> str:
        """
        仅推断 Body 编码（不解码），供无需文本结果的场景复用推断口径。
        :param content: 原始字节
        :param content_type: Content-Type
        :return: 推断出的编码名称
        """
        return infer_encoding(content or b"", content_type or "")

    def decode_flow_body(self, flow_id: str, stage: str, encoding: str) -> dict | None:
        """
        按用户指定编码重新解码指定流量的 Body（编码选择器手动切换链路）。
        :param flow_id: 流量id
        :param stage: 解码目标（request/response）
        :param encoding: 用户选择的编码名称
        :return: {body, encoding, content_type}；流量不存在时返回 None
        """
        flow = self._live_flows.get(flow_id)
        if flow is None:
            return None

        if stage == "request":
            message = flow.request
        else:
            message = flow.response
            if message is None:
                return None

        content = self._resolve_message_content(message)
        content_type = message.headers.get("content-type", "")
        text, used_encoding = decode_body(content, content_type, preferred_encoding=encoding)
        if "json" in (content_type or "").lower():
            # 与展示链路一致：JSON 按解析重排，保证切换编码后格式不回退
            try:
                text = json.dumps(json.loads(text), indent=2, ensure_ascii=False)
            except Exception:
                pass
        return {"body": text, "encoding": used_encoding, "content_type": content_type}

    def _is_textual_content(self, content_type: str) -> bool:
        """
        判断 Content-Type 是否文本类型。
        :param content_type: Content-Type
        :return: 是否文本类型
        """
        return any(
            marker in content_type
            for marker in (
                "json",
                "xml",
                "html",
                "text/",
                "javascript",
                "x-www-form-urlencoded",
                "graphql",
                "svg",
            )
        )
