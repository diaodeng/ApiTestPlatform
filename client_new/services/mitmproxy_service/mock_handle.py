import asyncio
import json
import os
import threading
from collections import OrderedDict
from datetime import datetime
from typing import Any
from urllib.parse import urlsplit

import httpx
from loguru import logger
from mitmproxy.http import HTTPFlow, Response

from models.mitmproxy_common import FlowItem
from utils.flow_filter import match_flow_rule
from utils.http_defaults import DEFAULT_HTTP_TIMEOUT
from utils.mitm_body_encoding import decode_body, infer_encoding

from .runtime_config import RuntimeConfig
from .local_mock import (
    build_local_mock_headers,
    format_local_mock_file_error,
    load_local_mock_content,
    match_local_mock_rule,
)
from .stream_passthrough import should_stream_request, should_stream_response

# mitmproxy 过滤表达式编译缓存：断点规则每个请求都会判定，避免逐请求重复解析；
# 上限截断防膨胀（规则数远小于此，clear 即简单回收）
_FLOWFILTER_CACHE: dict[str, Any] = {}
_FLOWFILTER_CACHE_LOCK = threading.Lock()


def _flowfilter_matches(expr: str, flow: HTTPFlow) -> bool:
    """
    编译并匹配 mitmproxy 过滤表达式（如 ``~d api.example.com & ~m POST``）。

    解析失败记日志并按不命中处理（不因规则写错中断整体链路，与本地 Mock 的
    正则容错口径一致）。
    :param expr: 以 ~ 开头的过滤表达式
    :param flow: mitmproxy 请求流
    :return: 是否命中
    """
    with _FLOWFILTER_CACHE_LOCK:
        compiled = _FLOWFILTER_CACHE.get(expr)
    if compiled is None:
        try:
            from mitmproxy.flowfilter import parse as _parse_flowfilter

            compiled = _parse_flowfilter(expr)
        except Exception as e:
            logger.warning(f"断点过滤表达式解析失败 expr={expr}: {e}")
            compiled = False
        with _FLOWFILTER_CACHE_LOCK:
            if len(_FLOWFILTER_CACHE) >= 64:
                _FLOWFILTER_CACHE.clear()
            _FLOWFILTER_CACHE[expr] = compiled
    if not compiled:
        return False
    try:
        return bool(compiled(flow))
    except Exception as e:
        logger.warning(f"断点过滤表达式匹配异常 expr={expr}: {e}")
        return False

# Body 展示文本截断上限（字符）：列表链路（FlowItem → IPC → 前端）只传截断文本，
# 避免大响应把 IPC 与前端渲染链路整份复制；完整内容仍按需经 decode_flow_body
# 从 helper 内存原始字节取回（UI「查看完整 Body」按钮），不丢失查看能力。
BODY_DISPLAY_LIMIT = 100_000

# 存活 flow 保留策略（编码选择器/查看完整 Body 依赖 helper 内存中的原始字节）：
# 条数上限 + 总字节预算双约束，超限从最早记录开始淘汰，防止会话越长内存越涨。
LIVE_FLOW_MAX_COUNT = 200
LIVE_FLOW_MAX_BYTES = 256 * 1024 * 1024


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
        max_count: int | None = None,
        max_bytes: int | None = None,
    ):
        self._flow_dispatcher = flow_dispatcher
        self._emit_flows = emit_flows
        self._breakpoint_manager = breakpoint_manager
        # mock 探测复用的 httpx 客户端，按代理会话（MockHandle 实例）持有
        self._mock_client: httpx.AsyncClient | None = None
        self._mock_client_loop: asyncio.AbstractEventLoop | None = None
        # 存活 flow 保留上限：可配置（config live_flow_max_count/live_flow_max_bytes_mb），
        # 构造时由 helper 传入，运行中经 update_live_flow_limits 热更新；
        # 未传时取模块常量（默认值来源，既有测试 monkeypatch 常量路径保持可用）
        self._live_flow_max_count = int(max_count) if max_count and max_count > 0 else LIVE_FLOW_MAX_COUNT
        self._live_flow_max_bytes = int(max_bytes) if max_bytes and max_bytes > 0 else LIVE_FLOW_MAX_BYTES
        # 存活的 flow 引用表（flow_id → HTTPFlow）：原始 Body 字节只在 flow 对象上，
        # 编码选择器手动重解码时按 id 取回。会话结束随 MockHandle 一起释放。
        self._live_flows: OrderedDict[str, HTTPFlow] = OrderedDict()
        self._live_flows_lock = threading.Lock()
        self._live_flow_sizes: dict[str, int] = {}  # flow_id → 估算字节数（请求+响应体）
        self._live_flow_total_bytes = 0

    def update_live_flow_limits(self, max_count: int | None = None, max_bytes: int | None = None):
        """
        热更新存活 flow 保留上限（配置保存后实时生效）。

        调大：新建流量按新上限保留（已淘汰流量不复活）；调小：立即淘汰超限旧记录。
        :param max_count: 条数上限；None/非正数不更新
        :param max_bytes: 字节上限；None/非正数不更新
        """
        with self._live_flows_lock:
            if max_count and int(max_count) > 0:
                self._live_flow_max_count = int(max_count)
            if max_bytes and int(max_bytes) > 0:
                self._live_flow_max_bytes = int(max_bytes)
            # 上限调小时立即淘汰超限旧记录
            self._evict_live_flows_locked()

    def clear_live_flows(self) -> int:
        """
        清空全部存活 flow（内存原始数据），与前端「清空」列表按钮联动。

        流量对象同时被 mitmproxy 内部引用（如断点暂停），这里只解除本注册表的引用；
        正常抓包流量解除引用后即可被 GC 回收，断点暂停流量由断点放行链路自然释放。
        :return: 清理的流量条数
        """
        with self._live_flows_lock:
            count = len(self._live_flows)
            self._live_flows.clear()
            self._live_flow_sizes.clear()
            self._live_flow_total_bytes = 0
            return count

    # ===== 存活 flow 生命周期管理（LRU + 字节预算淘汰） =====

    def _estimate_flow_bytes(self, flow: HTTPFlow) -> int:
        """
        估算 flow 占用的 Body 字节量（请求+响应原始体）。
        :param flow: mitmproxy 流量
        :return: 估算字节数
        """
        request_bytes = len(getattr(flow.request, "raw_content", None) or b"")
        response_bytes = len(getattr(flow.response, "raw_content", None) or b"") if flow.response else 0
        return request_bytes + response_bytes

    def _evict_live_flows_locked(self):
        """
        淘汰存活 flow（调用方需持有 _live_flows_lock）：
        先按字节预算淘汰最早记录，再按条数上限兜底。被淘汰的 flow 不再支持
        编码选择器重解码与查看完整 Body（前端提示"流量已过期"）。
        上限为实例属性（可配置热更新），默认值取模块常量。
        """
        while self._live_flows and (
            self._live_flow_total_bytes > self._live_flow_max_bytes
            or len(self._live_flows) > self._live_flow_max_count
        ):
            flow_id, _ = self._live_flows.popitem(last=False)  # LRU：淘汰最早访问/注册的
            self._live_flow_total_bytes -= self._live_flow_sizes.pop(flow_id, 0)

    def _register_live_flow(self, flow: HTTPFlow):
        """
        注册存活 flow（请求阶段调用），随后按预算执行淘汰。
        :param flow: mitmproxy 流量
        """
        with self._live_flows_lock:
            # 重复注册（同 id 重入）先摘除旧记录再插到队尾，保持 LRU 语义
            if flow.id in self._live_flows:
                self._live_flow_total_bytes -= self._live_flow_sizes.pop(flow.id, 0)
                del self._live_flows[flow.id]
            self._live_flows[flow.id] = flow
            self._live_flow_sizes[flow.id] = self._estimate_flow_bytes(flow)
            self._live_flow_total_bytes += self._live_flow_sizes[flow.id]
            self._evict_live_flows_locked()

    def _refresh_live_flow_size(self, flow: HTTPFlow):
        """
        流量更新（响应到达/断点改写）后重估字节数并重新淘汰。
        :param flow: mitmproxy 流量
        """
        with self._live_flows_lock:
            if flow.id not in self._live_flows:
                return
            self._live_flows.move_to_end(flow.id)
            new_size = self._estimate_flow_bytes(flow)
            self._live_flow_total_bytes += new_size - self._live_flow_sizes.get(flow.id, 0)
            self._live_flow_sizes[flow.id] = new_size
            self._evict_live_flows_locked()

    def _touch_live_flow(self, flow_id: str) -> HTTPFlow | None:
        """
        按 id 取存活 flow 并刷新 LRU 顺序。
        :param flow_id: 流量 id
        :return: flow 对象；不存在（已淘汰或未注册）返回 None
        """
        with self._live_flows_lock:
            flow = self._live_flows.get(flow_id)
            if flow is not None:
                self._live_flows.move_to_end(flow_id)
            return flow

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

    async def requestheaders(self, flow: HTTPFlow):
        """
        请求头阶段（body 到达前）：流量过滤前移 + 流式透传决策。

        mitmproxy 12 约定：request.stream 必须在本钩子设置（request 钩子里设置已晚，
        body 已缓冲完）。决策规则：
        - 断点命中 / mock 链路会消费该路径请求体（远程探测需整包 JSON、断点需编辑）
          → 不透传；
        - 本地 Mock 规则命中 → 不透传（响应将被本地替换，避免流式请求与替换响应叠加）；
        - 其余按配置判定：Content-Length 超阈值 或 Content-Type 命中文件类关键词 → 透传。
        :param flow: mitmproxy 请求流
        """
        config = RuntimeConfig.get()
        if not config:
            return
        path = str(flow.request.path or "")

        # 流量过滤前移到 headers 阶段：命中规则完全放行（request 钩子里的同款检查保留兜底）
        if self._is_flow_filtered(config, path, self._resolve_request_host(flow)):
            flow.metadata["flow_filtered"] = True
            return

        sp = getattr(config, "stream_passthrough", None)
        if not sp or not sp.enabled or not sp.stream_request:
            return
        # 断点命中：请求体需要支持编辑，必须整包缓冲
        if self._is_breakpoint_match(config, flow):
            return
        # 远程 mock 探测链路会消费请求体（_build_mock_payload 需要 JSON/form），不透传
        if self._is_mock_chain_active(config, path):
            return
        # 本地 Mock 规则命中：响应将被本地替换，不透传（避免流式与替换响应叠加的边界行为）
        if getattr(config, "local_mock_enabled", False) and match_local_mock_rule(
            getattr(config, "local_mock_rules", None) or [],
            flow.request.method,
            path,
        ):
            return

        content_length = flow.request.headers.get("content-length", "")
        content_type = flow.request.headers.get("content-type", "")
        if should_stream_request(sp, content_length, content_type):
            flow.request.stream = True
            flow.metadata["request_streamed"] = True
            logger.info(
                f"请求体透传 flow_id={flow.id}, path={path}, "
                f"content_length={content_length or 'chunked'}, content_type={content_type}"
            )

    def _is_mock_chain_active(self, config: Any, path: str) -> bool:
        """
        判断该路径是否会走远程 mock 探测链路（与 request 钩子的 include/exclude 口径一致）。
        :param config: 运行时配置
        :param path: 请求路径
        :return: True=会进入远程 mock 探测（请求体需整包缓冲）
        """
        if not config.is_mock:
            return False
        include_paths = self._split_paths(config.include)
        exclude_paths = self._split_paths(config.exclude)
        if config.open_include and path not in include_paths:
            return False
        if config.open_exclude and path in exclude_paths:
            return False
        return True

    def _mark_streamed_request_item(self, item: FlowItem, flow: HTTPFlow):
        """
        请求体已流式透传时刷新展示字段：Body 不可得（未缓冲），仅标注状态。
        :param item: UI 流量对象
        :param flow: mitmproxy 请求流
        """
        item.request_streamed = True
        item.request_body = ""
        item.request_body_encoding = ""

    async def request(self, flow: HTTPFlow):
        """
        处理请求阶段：记录流量、按规则执行断点、再执行 mock/真实请求逻辑。
        :param flow: mitmproxy 请求流
        :return:
        """
        config = RuntimeConfig.get()
        path = str(flow.request.path or "")

        # ===== 流量过滤：命中规则的流量放行（不 mock、不延迟、不参与断点）=====
        # 系统代理模式下全机器流量都会进入这里，静态资源等无关请求直接放行，
        # 避免每条流量全量构造 FlowItem 拖慢代理与 UI 链路。
        # 规则同时支持按路径与按 host 匹配（过滤是观察层：命中流量仍正常解密转发）。
        # flow_filter_record 开启时命中流量仍记录到列表（仅展示，带「滤」徽标）。
        request_host = self._resolve_request_host(flow)
        filtered = bool(config and self._is_flow_filtered(config, path, request_host))
        if filtered:
            flow.metadata["flow_filtered"] = True
            if not bool(getattr(config, "flow_filter_record", False)):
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
        # Body 解码放在构造后：需按 content_type 走编码链，同时回填实际编码供前端选择器默认选中；
        # 请求体已流式透传时不解 Body（未缓冲，无字节可得），仅标注"已流式"
        if flow.metadata.get("request_streamed") or flow.request.stream:
            self._mark_streamed_request_item(item, flow)
        else:
            request_content = self._resolve_message_content(flow.request)
            item.request_body, item.request_body_encoding = self._format_content(
                request_content,
                item.request_content_type,
            )
            if len(item.request_body) > BODY_DISPLAY_LIMIT:
                item.request_body = item.request_body[:BODY_DISPLAY_LIMIT]
                item.request_body_truncated = True

        flow.metadata["ui_item"] = item
        flow.metadata["breakpoint_matched"] = False
        if filtered:
            # 记录模式：过滤流量仅展示（带「滤」徽标），跳过断点/延迟/Mock 全部后续环节
            item.flow_filtered = True
        # 注册存活 flow：供编码选择器/查看完整 Body 时按 id 取回原始字节（LRU 淘汰管理）
        self._register_live_flow(flow)

        self._emit_flow("new", item)

        if not config:
            return

        if filtered:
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
            # 防御守卫：决策钩子判定流式后配置热变更为启用 mock 的极端时序下，
            # 请求体已不在内存（流式转发），无法构造探测负载，跳过远程 mock 探测
            if flow.metadata.get("request_streamed") or flow.request.stream:
                logger.info(f"请求体已流式透传，跳过远程 mock 探测: {path}")
                return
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
            # 远程 mock 命中同样标记：responseheaders 钩子据此跳过流式透传决策
            flow.metadata["mock_applied"] = True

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
        # 标记 mock 已生效：responseheaders 钩子据此跳过流式透传决策（响应已被替换）
        flow.metadata["mock_applied"] = True
        if item:
            item.mock_source = f"local-file({os.path.basename(rule.file_path)})"
        logger.info(
            f"本地mock命中 rule={rule.name}, path={flow.request.path}, "
            f"file={rule.file_path}, bytes={len(content)}, status={rule.status_code}"
        )

    async def responseheaders(self, flow: HTTPFlow):
        """
        响应头阶段（body 到达前）：流式透传决策。

        mitmproxy 12 约定：response.stream 必须在本钩子设置。决策规则：
        - mock 已生效（本地/远程替换响应）→ 不透传（响应体已在内存）；
        - 断点命中 → 不透传（响应体需要支持编辑放行）；
        - 按配置判定：Content-Length 超阈值 或 Content-Type 命中文件类关键词 → 透传；
          分块响应（无 Content-Length）仅类型命中可透传。
        :param flow: mitmproxy 请求流
        """
        config = RuntimeConfig.get()
        if not config or flow.metadata.get("flow_filtered"):
            return
        sp = getattr(config, "stream_passthrough", None)
        if not sp or not sp.enabled or not sp.stream_response:
            return
        # mock 已替换响应 / 断点需要编辑：整包缓冲，不透传
        if flow.metadata.get("mock_applied") or flow.metadata.get("breakpoint_matched"):
            return
        if flow.response is None:
            return

        content_length = flow.response.headers.get("content-length", "")
        content_type = flow.response.headers.get("content-type", "")
        if should_stream_response(sp, content_length, content_type):
            flow.response.stream = True
            flow.metadata["response_streamed"] = True
            logger.info(
                f"响应体透传 flow_id={flow.id}, path={flow.request.path}, "
                f"content_length={content_length or 'chunked'}, content_type={content_type}"
            )

    async def response(self, flow: HTTPFlow):
        """
        处理响应阶段：记录响应详情并在断点命中时暂停，支持放行前修改响应。
        :param flow: mitmproxy 请求流
        :return:
        """
        # 请求阶段已过滤的流量：记录模式更新响应展示（不参与延迟/断点），静音模式完全放行
        if flow.metadata.get("flow_filtered"):
            if not bool(getattr(RuntimeConfig.get(), "flow_filter_record", False)):
                return
            item = flow.metadata.get("ui_item")
            if item:
                self._update_response_item(item, flow)
                self._emit_flow("update", item)
            self._refresh_live_flow_size(flow)
            return

        logger.info(
            f"收到响应 flow_id={flow.id}, path={flow.request.path}, status={getattr(flow.response, 'status_code', None)}"
        )
        item = flow.metadata.get("ui_item")
        if item:
            self._update_response_item(item, flow)
            self._emit_flow("update", item)
        # 响应体已完整到达：重估该 flow 的内存占用并按预算淘汰（LRU 管理）
        self._refresh_live_flow_size(flow)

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

    def _is_flow_filtered(self, config: Any, path: str, host: str = "") -> bool:
        """
        判断当前请求是否命中流量过滤规则。

        规则按逗号或换行分隔：
        - 以 . 开头：按请求路径后缀匹配（忽略大小写）；
        - 形如域名：按 host 子串匹配（如 img.rtacdn-os.com）；
        - 其余：按请求路径子串匹配。query 部分不参与匹配。
        :param config: 运行时配置
        :param path: 请求路径（可含 query）
        :param host: 请求 host
        :return: 是否命中过滤（命中则完全放行，不记录）
        """
        enabled = bool(getattr(config, "flow_filter_enabled", False))
        raw_pattern = str(getattr(config, "flow_filter_pattern", "") or "").strip()
        if not enabled or not raw_pattern:
            return False
        return match_flow_rule(path, host, raw_pattern)

    def _is_breakpoint_match(self, config: Any, flow: HTTPFlow) -> bool:
        """
        判断当前请求是否命中断点规则。

        支持两种写法（按行混合使用，任一命中即暂停）：
        - 普通关键字（兼容旧口径）：按行/逗号分隔，URL 或路径子串匹配，如 ``/pos/token``；
        - mitmproxy 过滤表达式：以 ``~`` 开头的行，如 ``~d api.example.com & ~m POST``，
          支持 ~d 域名 / ~m 方法 / ~u 路径 / ~b 内容等，可用 & | ! 与括号组合。
        :param config: 运行时配置
        :param flow: mitmproxy 请求流
        :return: 是否命中
        """
        enabled = bool(getattr(config, "breakpoint_enabled", False))
        raw_pattern = str(getattr(config, "breakpoint_pattern", "") or "").strip()
        if not enabled or not raw_pattern:
            return False

        url = str(flow.request.pretty_url or "")
        path = str(flow.request.path or "")
        for line in raw_pattern.splitlines():
            expr = line.strip()
            if not expr:
                continue
            if expr.startswith("~"):
                # 过滤表达式行：整行作为一条表达式参与匹配
                if _flowfilter_matches(expr, flow):
                    return True
            else:
                # 关键字行：兼容旧口径，行内逗号分隔多个关键字，子串匹配
                for keyword in expr.split(","):
                    keyword = keyword.strip()
                    if keyword and (keyword in url or keyword in path):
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
        if len(item.request_body) > BODY_DISPLAY_LIMIT:
            item.request_body = item.request_body[:BODY_DISPLAY_LIMIT]
            item.request_body_truncated = True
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
        item.response_reason = getattr(flow.response, "reason", "")
        item.response_http_version = getattr(flow.response, "http_version", "")
        item.response_headers = self._format_headers(self._iter_items(flow.response.headers))
        item.response_content_type = flow.response.headers.get("content-type", "")
        if flow.metadata.get("response_streamed") or flow.response.stream:
            # 流式透传响应：Body 未在代理缓冲（不可得），大小按 Content-Length 头展示，
            # 分块响应无该头时显示 0；仅标注"已流式"，不影响其他展示字段
            item.response_streamed = True
            try:
                item.size = int(flow.response.headers.get("content-length", "0") or 0)
            except ValueError:
                item.size = 0
            item.response_body = ""
            item.response_body_encoding = ""
        else:
            item.size = len(flow.response.content or b"")
            response_content = self._resolve_message_content(flow.response)
            item.response_body, item.response_body_encoding = self._format_content(
                response_content,
                item.response_content_type,
            )
            if len(item.response_body) > BODY_DISPLAY_LIMIT:
                item.response_body = item.response_body[:BODY_DISPLAY_LIMIT]
                item.response_body_truncated = True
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
        按指定编码重新解码指定流量的 Body 全文（编码选择器/查看完整 Body 共用链路）。
        编码传 auto/空串时按 Content-Type 与内容特征自动推断（默认链路）；
        传具体编码时按用户选择重解码。流量已被 LRU 淘汰或不存在时返回 None。
        :param flow_id: 流量id
        :param stage: 解码目标（request/response）
        :param encoding: 编码名称（utf-8/gb18030 等），auto 或空串表示自动推断
        :return: {body, encoding, content_type}；流量不存在时返回 None
        """
        flow = self._touch_live_flow(flow_id)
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
        normalized_encoding = (encoding or "").strip()
        if normalized_encoding.lower() in ("", "auto"):
            # 自动链路：按 Content-Type charset / 内容特征推断（含 GBK 兜底）
            text, used_encoding = decode_body(content, content_type)
        else:
            text, used_encoding = decode_body(content, content_type, preferred_encoding=normalized_encoding)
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
