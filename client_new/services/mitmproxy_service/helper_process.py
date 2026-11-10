import asyncio
import concurrent.futures
import errno
import hashlib
import json
import os
import sys
import threading
import traceback
import uuid
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from loguru import logger
from mitmproxy import io as io_mitm
from mitmproxy import master as mitm_master
from mitmproxy.http import HTTPFlow as MitmHTTPFlow
from mitmproxy.addons import export as mitm_export
from mitmproxy.options import Options
from mitmproxy.tools.dump import DumpMaster
from mitmproxy.tools.web.master import WebMaster
from mitmproxy.utils import asyncio_utils

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from model.config import MitmProxyConfigModel
from services.mitmproxy_service.mock_handle import MockHandle
from services.mitmproxy_service.passthrough_domains import build_ignore_hosts
from services.mitmproxy_service.tcp_monitor import TcpMonitor
from services.mitmproxy_service.websocket_monitor import WebsocketMonitor
from services.mitmproxy_service.runtime_config import RuntimeConfig
from services.mitmproxy_service.windows_redirector_util import (
    ensure_windows_redirector_gui_subsystem,
)
from utils import common as utils_common


class ManagedWebMaster(WebMaster):
    def __init__(self, opts: Options, with_termlog: bool = True):
        super().__init__(opts, with_termlog=with_termlog)
        self._http_server: tornado.httpserver.HTTPServer | None = None

    async def running(self):
        # tornado 已拆入 proxy 插件（主程序打包不含），仅在 mitmweb 模式运行到这里时导入
        import tornado.httpserver
        import tornado.ioloop

        tornado.ioloop.IOLoop.current()

        if self._http_server is None:
            self._http_server = tornado.httpserver.HTTPServer(
                self.app,
                max_buffer_size=2**32,
            )

        try:
            self._http_server.listen(self.options.web_port, self.options.web_host)
        except OSError as e:
            message = (
                f"Web server failed to listen on {self.options.web_host or '*'}:"
                f"{self.options.web_port} with {e}"
            )
            if e.errno == errno.EADDRINUSE:
                message += (
                    "\nTry specifying a different port by using "
                    f"`--set web_port={self.options.web_port + 2}`."
                )
            raise OSError(e.errno, message, e.filename) from e

        logger.info(f"Web server listening at {self.web_url}")
        return await mitm_master.Master.running(self)

    async def done(self) -> None:
        if self._http_server is not None:
            try:
                self._http_server.stop()
                await self._http_server.close_all_connections()
            except Exception:
                logger.exception("关闭 mitmweb 服务失败")
            finally:
                self._http_server = None
        await super().done()


class HelperProtocol:
    def __init__(self):
        self._write_lock = threading.Lock()
        self._stdout = getattr(sys, "__stdout__", None) or sys.stdout

    def send(self, message_type: str, **payload):
        message = {"type": message_type, **payload}
        line = json.dumps(message, ensure_ascii=False)
        with self._write_lock:
            self._stdout.write(line + "\n")
            self._stdout.flush()


class BreakpointManager:
    def __init__(self):
        self._waiters: dict[tuple[str, str], asyncio.Future] = {}

    async def wait_for_continue(self, flow_id: str, stage: str) -> dict:
        """
        在事件循环线程中等待指定流量断点放行。
        :param flow_id: 流量id
        :param stage: 断点阶段（request/response）
        :return: 放行时携带的覆盖数据
        """
        loop = asyncio.get_running_loop()
        key = (flow_id, stage)
        future = loop.create_future()
        old_future = self._waiters.get(key)
        if old_future and not old_future.done():
            old_future.set_result({})
        self._waiters[key] = future
        try:
            result = await future
            return result if isinstance(result, dict) else {}
        finally:
            self._waiters.pop(key, None)

    def continue_flow(
        self,
        flow_id: str,
        stage: str,
        payload: dict | None = None,
    ) -> tuple[bool, str]:
        """
        放行指定流量断点。
        :param flow_id: 流量id
        :param stage: 断点阶段（request/response）
        :param payload: 覆盖请求/响应数据
        :return: 放行结果
        """
        key = (flow_id, stage)
        future = self._waiters.get(key)
        resolved_stage = stage
        if not future:
            for (wait_flow_id, wait_stage), wait_future in self._waiters.items():
                if wait_flow_id == flow_id and not wait_future.done():
                    future = wait_future
                    resolved_stage = wait_stage
                    break
        if not future:
            return False, "未找到可放行的断点，可能已被处理"
        if future.done():
            return False, "断点已放行"
        future.set_result(payload or {})
        return True, f"已放行 stage={resolved_stage}"

    def release_all(self, payload: dict | None = None):
        """
        释放全部等待中的断点，通常用于停止代理时兜底。
        :param payload: 释放时传递给等待方的数据
        :return:
        """
        data = payload or {}
        for key, future in list(self._waiters.items()):
            if not future.done():
                future.set_result(data)
            self._waiters.pop(key, None)


class HelperRuntime:
    def __init__(self, protocol: HelperProtocol):
        self.protocol = protocol
        self._lock = threading.Lock()
        self._state = "stopped"
        self._loop_ready = threading.Event()
        self._loop_thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._master: mitm_master.Master | None = None
        self._session_future: concurrent.futures.Future | None = None
        self._config: MitmProxyConfigModel | None = None
        self._stop_requested = False
        self._breakpoint_manager = BreakpointManager()
        self._mock_handle: MockHandle | None = None
        self._start_loop_thread()

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    def start(self, config_data: dict) -> tuple[bool, str]:
        config = MitmProxyConfigModel.model_validate(config_data)
        RuntimeConfig.set(config)

        with self._lock:
            if self._state != "stopped":
                return False, f"mitmproxy 当前状态为 {self._state}"
            if not self._loop:
                raise RuntimeError("helper 事件循环未初始化")

            self._state = "starting"
            self._config = config
            self._stop_requested = False

        self.protocol.send(
            "state", state="starting", **self._runtime_state_payload(config=config)
        )
        future = asyncio.run_coroutine_threadsafe(self._run_session(config), self._loop)
        future.add_done_callback(self._on_session_finished)

        with self._lock:
            self._session_future = future

        return True, "mitmproxy 启动中"

    def stop(self, timeout: float = 10.0) -> tuple[bool, str]:
        with self._lock:
            if self._state == "stopped":
                return True, "mitmproxy 已停止"
            if self._state == "stopping":
                return True, "mitmproxy 停止中"

            self._state = "stopping"
            self._stop_requested = True
            loop = self._loop
            master = self._master

        self.protocol.send(
            "state",
            state="stopping",
            **self._runtime_state_payload(master=master),
        )

        if loop and master:
            try:
                loop.call_soon_threadsafe(self._request_session_shutdown, master)
            except RuntimeError:
                pass

        return True, "mitmproxy 停止请求已发送"

    def update_config(self, config_data: dict) -> tuple[bool, str]:
        config = MitmProxyConfigModel.model_validate(config_data)
        RuntimeConfig.set(config)
        state = None
        master = None
        with self._lock:
            self._config = config
            state = self._state
            master = self._master
        self.protocol.send(
            "state",
            state=state or "stopped",
            **self._runtime_state_payload(config=config, master=master),
        )
        # 直通域名/请求净化/改写规则变更后无需重启：热更新 mitmproxy 运行时选项
        self._apply_runtime_options(master, config)
        # 存活 flow 保留上限变更：实时生效（调大=新建流量按新上限保留，已淘汰不复活；
        # 调小=立即淘汰超限旧记录）
        self._apply_live_flow_limits(master, config)
        return True, "配置已更新"

    def _apply_live_flow_limits(self, master, config: MitmProxyConfigModel):
        """
        把配置中的内存保留上限热更新到 MockHandle（需在 helper 事件循环线程执行）。
        :param master: 当前 mitmproxy master（未运行时为 None）
        :param config: 最新配置
        """
        if master is None:
            return
        mock_handle = self._mock_handle
        if mock_handle is None:
            return
        loop = self._loop
        if loop is None:
            return

        max_count = int(getattr(config, "live_flow_max_count", 0) or 0)
        max_bytes = int(getattr(config, "live_flow_max_bytes_mb", 0) or 0) * 1024 * 1024

        def _update():
            try:
                mock_handle.update_live_flow_limits(
                    max_count=max_count or None, max_bytes=max_bytes or None
                )
            except Exception as e:
                self.protocol.send("error", message=f"更新内存保留上限失败: {e}")

        try:
            loop.call_soon_threadsafe(_update)
        except RuntimeError:
            # 事件循环已关闭（代理正在停止），忽略
            pass

    def clear_flows(self) -> tuple[bool, str]:
        """
        清空全部存活 flow（内存原始数据）：与前端「清空」列表按钮联动，
        让"清空列表"同时释放内存中的原始流量字节（重放/完整 Body/存为 Mock 不再可用）。
        :return: (是否成功, 提示信息)
        """
        mock_handle = self._mock_handle
        if mock_handle is None:
            # 未运行时无内存数据可清，视为成功（前端清空按钮在未运行时也应可用）
            return True, "mitmproxy 未运行，无内存数据"
        return True, f"已清理 {mock_handle.clear_live_flows()} 条内存流量"

    @staticmethod
    def _parse_modify_rules(raw: str) -> list[str]:
        """
        解析改写规则文本为 mitmproxy modify_headers/modify_body 选项列表。

        每行一条规则（`过滤表达式|头部名|值` 或 `过滤表达式|正则|替换文本`），
        去空白、跳过空行与 # 注释行。
        :param raw: 用户输入的规则文本
        :return: 规则字符串列表
        """
        rules: list[str] = []
        for line in (raw or "").splitlines():
            rule = line.strip()
            if rule and not rule.startswith("#"):
                rules.append(rule)
        return rules

    @staticmethod
    def _resolve_ignore_hosts(config: MitmProxyConfigModel) -> list[str]:
        """
        从直通域名清单构建 mitmproxy ignore_hosts 正则。

        注意：直通是独立的 TLS 层配置（passthrough_domains），不从流量过滤规则
        提取——过滤是观察层（解密但不记录），直通是不解密直连，两者语义不同，
        混用会让同名字段产生两种行为。

        :param config: mitmproxy 配置
        :return: 正则列表；直通未启用时为空
        """
        if not bool(getattr(config, "passthrough_enabled", False)):
            return []
        return build_ignore_hosts(str(getattr(config, "passthrough_domains", "") or ""))

    @staticmethod
    def _runtime_options_updates(config: MitmProxyConfigModel) -> dict:
        """
        由配置计算 mitmproxy 运行时选项集（构建时传入与热更新共用同一口径）。

        覆盖：直通域名/拦截白名单（ignore_hosts/allow_hosts，TLS 层）、
        请求净化（anticache/anticomp）、规则化改写（modify_headers/modify_body）、
        上游 mTLS 客户端证书（client_certs）、上游校验 CA
        （ssl_verify_upstream_trusted_ca）、本地目录映射（map_local）、
        自定义脚本（scripts）、直通可见性（tcp_hosts）、流量文件录制
        （save_stream_file）、粘性 Cookie（stickycookie）。
        均不在重启敏感字段内，保存即生效；非法规则（如坏正则、不存在的映射路径、
        不存在的脚本文件）会触发 OptionsError 并以 error 消息上报。
        :param config: mitmproxy 配置
        :return: 选项名 → 值的字典
        """
        # 直通可见性开关：开启时直通域名改走 tcp_hosts（产生 TCP 流量对象，列表可见），
        # 关闭走 ignore_hosts（最轻路径）；两者互斥使用，避免同一连接双重处理
        passthrough = HelperRuntime._resolve_ignore_hosts(config)
        tcp_visible = bool(getattr(config, "passthrough_tcp_visible", False))
        script_entries = getattr(config, "script_entries", None) or []
        # 流量文件录制：开启且路径非空才下发 save_stream_file（Save addon 热更新，
        # 关闭时置 None 触发 addon 收尾落盘）；路径为空视为未配置不录制
        record_enabled = bool(getattr(config, "record_to_file_enabled", False))
        record_path = str(getattr(config, "record_to_file_path", "") or "").strip()
        return {
            "ignore_hosts": [] if tcp_visible else passthrough,
            "tcp_hosts": passthrough if tcp_visible else [],
            "allow_hosts": (
                build_ignore_hosts(str(getattr(config, "intercept_allow_domains", "") or ""))
                if bool(getattr(config, "intercept_allow_enabled", False))
                else []
            ),
            "save_stream_file": (record_path if record_enabled else None) or None,
            # 粘性 Cookie：开关开启且表达式非空才下发（mitmproxy None=关闭语义，
            # 空串会触发 OptionsError；None/空串统一为 None）
            "stickycookie": (
                (str(getattr(config, "sticky_cookie_filter", "") or "").strip() or None)
                if bool(getattr(config, "sticky_cookie_enabled", False))
                else None
            ),
            "anticache": bool(getattr(config, "anticache_enabled", False)),
            "anticomp": bool(getattr(config, "anticomp_enabled", False)),
            "modify_headers": HelperRuntime._parse_modify_rules(
                str(getattr(config, "modify_headers_rules", "") or "")
            ),
            "modify_body": HelperRuntime._parse_modify_rules(
                str(getattr(config, "modify_body_rules", "") or "")
            ),
            # 上游连接级：客户端证书与校验 CA，空值传 None（mitmproxy Optional[str] 语义）
            "client_certs": str(getattr(config, "client_certs_path", "") or "").strip() or None,
            "ssl_verify_upstream_trusted_ca": str(
                getattr(config, "upstream_verify_ca_path", "") or ""
            ).strip() or None,
            "map_local": HelperRuntime._parse_modify_rules(
                str(getattr(config, "map_local_rules", "") or "")
            ),
            # 自定义脚本：仅启用条目进入 scripts（mitmproxy ScriptLoader 热加载/卸载）
            "scripts": [
                str(getattr(entry, "path", "") or "").strip()
                for entry in script_entries
                if bool(getattr(entry, "enabled", False))
                and str(getattr(entry, "path", "") or "").strip()
            ],
        }

    def _apply_runtime_options(self, master, config: MitmProxyConfigModel):
        """
        运行中热更新 mitmproxy 运行时选项（需在 helper 事件循环线程执行）。

        选项集见 _runtime_options_updates。均不在重启敏感字段内，保存即生效；
        非法规则（如坏正则、不存在的映射路径）会触发 OptionsError 并以 error 消息上报。
        :param master: 当前 mitmproxy master（未运行时为 None）
        :param config: 最新配置
        """
        if master is None:
            return
        loop = self._loop
        if loop is None:
            return
        updates = self._runtime_options_updates(config)

        def _update():
            try:
                master.options.update(**updates)
            except Exception as e:
                self.protocol.send("error", message=f"更新运行时选项失败: {e}")

        try:
            loop.call_soon_threadsafe(_update)
        except RuntimeError:
            pass

    def continue_flow(
        self,
        flow_id: str,
        stage: str,
        payload: dict | None = None,
    ) -> tuple[bool, str]:
        """
        放行处于断点暂停状态的请求或响应。
        :param flow_id: 流量id
        :param stage: 断点阶段（request/response）
        :param payload: 覆盖请求/响应数据
        :return: 放行结果
        """
        normalized_flow_id = str(flow_id or "").strip()
        normalized_stage = str(stage or "").strip().lower()
        if not normalized_flow_id:
            return False, "flow_id 不能为空"
        if normalized_stage not in {"request", "response"}:
            return False, "stage 仅支持 request 或 response"

        with self._lock:
            loop = self._loop
            state = self._state

        if not loop or state == "stopped":
            return False, "mitmproxy 未运行"

        result_future: concurrent.futures.Future = concurrent.futures.Future()

        def _resume():
            try:
                ok, message = self._breakpoint_manager.continue_flow(
                    normalized_flow_id,
                    normalized_stage,
                    payload if isinstance(payload, dict) else {},
                )
                result_future.set_result((ok, message))
            except Exception as e:
                result_future.set_result((False, f"放行失败: {e}"))

        loop.call_soon_threadsafe(_resume)
        try:
            return result_future.result(timeout=2.0)
        except concurrent.futures.TimeoutError:
            return False, "放行超时"

    def replay_flow(self, flow_id: str) -> tuple[bool, str]:
        """
        重放指定流量：把 helper 内存中的原 flow 复制一份重新发送给真实服务器
        （mitmproxy Client Replay 机制），回放流量会重新走完整钩子链
        （净化→改写→Mock→断点→记录），列表新增一条新 id 的记录。

        仅支持运行中且仍在内存（未被 LRU 淘汰）的 HTTP 流量；
        WebSocket/TCP/流式透传流量由 ClientPlayback.check 原生拒绝。

        :param flow_id: 流量id
        :return: (是否成功, 提示信息)
        """
        normalized_flow_id = str(flow_id or "").strip()
        if not normalized_flow_id:
            return False, "flow_id 不能为空"

        mock_handle = self._mock_handle
        if mock_handle is None:
            return False, "mitmproxy 未运行，无法重放"

        # 从 LRU 注册表取原 flow（不动原对象的 LRU 顺序语义由 _touch_live_flow 维护）
        source_flow = mock_handle._touch_live_flow(normalized_flow_id)
        if source_flow is None:
            return False, "流量不存在或已过期（仅运行中未被淘汰的流量支持重放）"

        with self._lock:
            loop = self._loop
            state = self._state

        if not loop or state != "running":
            return False, "mitmproxy 未运行"

        result_future: concurrent.futures.Future = concurrent.futures.Future()

        def _replay():
            try:
                master = self._master
                if master is None:
                    result_future.set_result((False, "mitmproxy 未运行"))
                    return
                playback = master.addons.get("clientplayback")
                if playback is None:
                    result_future.set_result((False, "回放插件未加载"))
                    return
                # 复制原 flow 再置回放标记：不污染原条目（响应保留在列表里可对比）
                replay_flow_obj = source_flow.copy()
                replay_flow_obj.id = f"replay-{uuid.uuid4().hex}"
                replay_flow_obj.is_replay = "request"
                replay_flow_obj.response = None
                replay_flow_obj.error = None
                # start_replay 内部会再走一次 check（live/intercepted/ws 等原生校验），
                # 不合法的流量被跳过并在 helper 日志提示
                playback.start_replay([replay_flow_obj])
                result_future.set_result((True, "重放请求已发送"))
            except Exception as e:
                logger.exception(f"重放流量失败 flow_id={normalized_flow_id}: {e}")
                result_future.set_result((False, f"重放失败: {e}"))

        loop.call_soon_threadsafe(_replay)
        try:
            return result_future.result(timeout=5.0)
        except concurrent.futures.TimeoutError:
            return False, "重放请求超时"

    def replay_file(self, file_path: str) -> tuple[bool, str]:
        """
        从流量文件回放（Client Replay 二期）：读取 mitmproxy 录制文件
        （流量文件录制产出或 mitmproxy -w 保存的文件），把其中的 HTTP 流量
        重新发送给真实服务器。

        文件里的 WebSocket/TCP 流量由 ClientPlayback.check 原生跳过（helper 日志提示）；
        大文件一次性读入内存后进入回放队列（ClientPlayback 内部串行发送）。

        :param file_path: 流量文件路径
        :return: (是否成功, 提示信息)
        """
        normalized_path = str(file_path or "").strip()
        if not normalized_path:
            return False, "文件路径不能为空"
        if not os.path.isfile(normalized_path):
            return False, f"文件不存在: {normalized_path}"

        with self._lock:
            loop = self._loop
            state = self._state

        if not loop or state != "running":
            return False, "mitmproxy 未运行"

        result_future: concurrent.futures.Future = concurrent.futures.Future()

        def _replay_file():
            try:
                master = self._master
                if master is None:
                    result_future.set_result((False, "mitmproxy 未运行"))
                    return
                playback = master.addons.get("clientplayback")
                if playback is None:
                    result_future.set_result((False, "回放插件未加载"))
                    return
                # 读取录制文件（FlowReadException/OSError 直接失败并提示）
                flows = io_mitm.read_flows_from_paths([normalized_path])
                # 只取 HTTP 流量并逐条复制置回放标记（与 replay_flow 同构）；
                # ws/TCP 流量 start_replay 的 check 也会拒绝，这里先过滤减少噪音
                prepared = []
                skipped = 0
                for f in flows:
                    if not isinstance(f, MitmHTTPFlow) or f.websocket is not None:
                        skipped += 1
                        continue
                    rf = f.copy()
                    rf.is_replay = "request"
                    rf.response = None
                    rf.error = None
                    prepared.append(rf)
                if not prepared:
                    result_future.set_result(
                        (False, f"文件中没有可回放的 HTTP 流量（共 {len(flows)} 条，跳过 {skipped} 条）")
                    )
                    return
                playback.start_replay(prepared)
                suffix = f"，跳过 {skipped} 条不可回放流量" if skipped else ""
                result_future.set_result((True, f"已开始回放 {len(prepared)} 条流量{suffix}"))
            except Exception as e:
                logger.exception(f"从文件回放失败 path={normalized_path}: {e}")
                result_future.set_result((False, f"文件回放失败: {e}"))

        loop.call_soon_threadsafe(_replay_file)
        try:
            # 大文件读取可能耗时，放宽等待
            return result_future.result(timeout=30.0)
        except concurrent.futures.TimeoutError:
            return False, "文件回放请求超时"

    def decode_flow_body(self, flow_id: str, stage: str, encoding: str) -> tuple[bool, str]:
        """
        按用户指定编码重新解码指定流量的 Body 文本（前端编码选择器切换时调用）。
        原始字节只存在于 helper 进程内存中的 flow 对象，主进程无法直接读取，
        因此重解码必须在 helper 侧完成，结果经行协议返回主进程再推给前端。
        :param flow_id: 流量id
        :param stage: 解码目标（request/response）
        :param encoding: 用户选择的编码名称（utf-8/gb18030 等）
        :return: (是否成功, 结果 JSON 文本或错误信息)
        """
        normalized_flow_id = str(flow_id or "").strip()
        normalized_stage = str(stage or "").strip().lower()
        normalized_encoding = str(encoding or "").strip()
        if not normalized_flow_id:
            return False, "flow_id 不能为空"
        if normalized_stage not in {"request", "response"}:
            return False, "stage 仅支持 request 或 response"
        # 编码允许 auto/空串：按 Content-Type 与内容特征自动推断（查看完整 Body 默认走该链路）

        mock_handle = self._mock_handle
        if mock_handle is None:
            return False, "mitmproxy 未运行，无法重解码"

        try:
            result = mock_handle.decode_flow_body(
                normalized_flow_id, normalized_stage, normalized_encoding
            )
        except Exception as e:
            logger.exception(f"重解码流量 Body 失败 flow_id={normalized_flow_id}: {e}")
            return False, f"重解码失败: {e}"
        if result is None:
            return False, "流量不存在或已结束（仅运行中的流量支持重解码）"
        # 结果作为 message 传回：payload 含 body/encoding，由前端解析
        import json as _json

        return True, _json.dumps(result, ensure_ascii=False)

    def save_flow_as_mock(self, flow_id: str) -> tuple[bool, str]:
        """
        把抓包流量的响应沉淀为本地 Mock 规则（「存为 Mock」功能）。

        从 helper 内存取原始响应字节（mitmproxy content getter 自动解压，存明文），
        落盘到客户端根目录 mock_captured/ 下（文件名含方法/路径摘要/时间戳），
        生成一条 LocalMockRuleModel（match_type=exact、method/status/content_type 取自
        响应、非 content-type 头进附加响应头），序列化为 JSON 返回给主进程
        （主进程负责追加进 local_mock_rules 并落配置——配置文件在主进程侧维护）。

        边界：响应未到达 / 已被 LRU 淘汰 / WS/TCP/流式流量不可转。

        :param flow_id: 流量id
        :return: (是否成功, 规则 JSON 文本或错误信息)
        """
        normalized_flow_id = str(flow_id or "").strip()
        if not normalized_flow_id:
            return False, "flow_id 不能为空"

        mock_handle = self._mock_handle
        if mock_handle is None:
            return False, "mitmproxy 未运行，无法存为 Mock"

        flow = mock_handle._touch_live_flow(normalized_flow_id)
        if flow is None:
            return False, "流量不存在或已过期（仅运行中未被淘汰的流量支持存为 Mock）"
        if flow.response is None:
            return False, "该流量响应尚未到达，无法存为 Mock"
        if flow.websocket is not None:
            return False, "WebSocket 流量不支持存为 Mock"
        if flow.metadata.get("request_streamed") or flow.metadata.get("response_streamed"):
            return False, "流式透传流量的 Body 不在代理缓冲中，无法存为 Mock"

        try:
            response = flow.response
            # content getter 自动按 Content-Encoding 解压为明文（与本地 Mock 回放语义一致：
            # 回放时 Response.make 不带压缩声明，存明文避免二次压缩错配）
            content = response.content
            if content is None:
                content = b""
            content_type = str(response.headers.get("content-type", "") or "").strip()
            status_code = int(response.status_code or 200)
            method = str(flow.request.method or "GET").upper()
            # 规则匹配口径与本地 Mock 一致：路径去 query（query 变化不影响命中）
            path = str(flow.request.path or "").split("?", 1)[0]

            # 落盘目录：客户端根目录 mock_captured/（源码运行=client_new/mock_captured/）
            capture_dir = Path(utils_common.get_client_root_dir()) / "mock_captured"
            capture_dir.mkdir(parents=True, exist_ok=True)
            # 文件名：{method}_{路径摘要}_{时间戳}.bin——路径含大量特殊字符，摘要化避免非法文件名
            path_digest = hashlib.sha1(path.encode("utf-8", "surrogateescape")).hexdigest()[:16]
            ts = datetime.now().strftime("%Y%m%d_%H%M%S")
            ext = ".json" if "json" in content_type.lower() else ".bin"
            file_path = capture_dir / f"{method.lower()}_{path_digest}_{ts}{ext}"
            file_path.write_bytes(content)

            # 非 content-type 响应头进附加响应头（与本地 Mock 回放链路的 extra_headers 对齐；
            # content-type 由规则字段承载，其余头逐行 k=v）
            extra_lines = []
            skip_headers = {"content-type", "content-length", "content-encoding", "transfer-encoding"}
            for key, value in response.headers.items(multi=True):
                if key.lower() in skip_headers:
                    continue
                extra_lines.append(f"{key}={value}")

            rule = {
                "id": f"cap-{uuid.uuid4().hex[:12]}",
                "name": f"抓包: {path}",
                "enabled": True,
                "match_type": "exact",
                "method": method,
                "path": path,
                "status_code": status_code,
                "content_type": content_type or "application/json",
                "extra_headers": "\n".join(extra_lines),
                "delay_ms": 0,
                "file_path": str(file_path),
            }
            import json as _json

            logger.info(
                f"流量已存为本地 Mock 规则 flow_id={normalized_flow_id}, path={path}, "
                f"file={file_path}, bytes={len(content)}, status={status_code}"
            )
            return True, _json.dumps(rule, ensure_ascii=False)
        except Exception as e:
            logger.exception(f"存为 Mock 失败 flow_id={normalized_flow_id}: {e}")
            return False, f"存为 Mock 失败: {e}"

    def export_flow(self, flow_id: str, fmt: str) -> tuple[bool, str]:
        """
        按指定格式导出流量文本（复制下拉按钮用）。

        格式由 mitmproxy Export addon 的函数生成（与 mitmweb 导出一致）：
        curl=cURL 命令 / httpie=HTTPie 命令 / raw=完整报文(请求+响应) /
        raw_request=原始请求报文 / raw_response=原始响应报文。
        curl/httpie 依赖 ctx.options（export_preserve_original_ip 等选项），
        因此经 master.addons 获取 Export addon 实例再走其命令绑定（运行中 ctx 已就绪）；
        raw 系列纯函数无上下文依赖，直接调用。
        仅内存中未淘汰的流量可导出。

        :param flow_id: 流量id
        :param fmt: 导出格式（curl/httpie/raw/raw_request/raw_response）
        :return: (是否成功, 导出文本或错误信息)
        """
        normalized_flow_id = str(flow_id or "").strip()
        normalized_fmt = str(fmt or "").strip().lower()
        if not normalized_flow_id:
            return False, "flow_id 不能为空"
        supported = ("curl", "httpie", "raw", "raw_request", "raw_response")
        if normalized_fmt not in supported:
            return False, f"不支持的导出格式: {normalized_fmt}（支持 {', '.join(supported)}）"

        mock_handle = self._mock_handle
        if mock_handle is None:
            return False, "mitmproxy 未运行，无法导出"
        flow = mock_handle._touch_live_flow(normalized_flow_id)
        if flow is None:
            return False, "流量不存在或已过期（仅运行中未被淘汰的流量支持导出）"

        try:
            if normalized_fmt == "curl":
                export_addon = self._master.addons.get("export") if self._master else None
                if export_addon is None:
                    return False, "导出插件未加载"
                result = export_addon.export(flow, "curl")
            else:
                # raw/raw_request/raw_response/httpie 为纯函数；httpie 同样依赖 ctx，
                # 统一走 addon 命令
                if normalized_fmt in ("httpie",):
                    export_addon = self._master.addons.get("export") if self._master else None
                    if export_addon is None:
                        return False, "导出插件未加载"
                    result = export_addon.export(flow, "httpie")
                else:
                    result = getattr(mitm_export, normalized_fmt)(flow)
            if isinstance(result, bytes):
                # raw 系列返回字节：按 utf-8 解码（二进制体替换占位，避免解码失败）
                result = result.decode("utf-8", errors="replace")
            return True, result
        except Exception as e:
            logger.exception(f"导出流量失败 flow_id={normalized_flow_id}, fmt={normalized_fmt}: {e}")
            return False, f"导出失败: {e}"

    def shutdown(self, timeout: float = 5.0) -> tuple[bool, str]:
        ok, message = self.stop(timeout)

        loop = None
        thread = None
        future = None
        with self._lock:
            loop = self._loop
            thread = self._loop_thread
            future = self._session_future

        if future:
            try:
                future.result(timeout=timeout)
            except concurrent.futures.TimeoutError:
                ok = False
                message = "mitmproxy 关闭超时"
            except Exception as e:
                ok = False
                message = f"mitmproxy 关闭异常: {e}"

        if loop:
            loop.call_soon_threadsafe(loop.stop)
        if thread:
            thread.join(timeout=timeout)

        return ok, message

    def _start_loop_thread(self):
        self._loop_thread = threading.Thread(
            target=self._loop_thread_main,
            name="mitmproxy-helper-loop",
            daemon=True,
        )
        self._loop_thread.start()
        if not self._loop_ready.wait(timeout=5):
            raise RuntimeError("helper 事件循环线程启动超时")

    def _loop_thread_main(self):
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

        with self._lock:
            self._loop = loop

        self._loop_ready.set()

        try:
            loop.run_forever()
        finally:
            try:
                pending = asyncio.all_tasks(loop)
                for task in pending:
                    task.cancel()
                if pending:
                    loop.run_until_complete(
                        asyncio.gather(*pending, return_exceptions=True)
                    )
            except Exception:
                pass
            finally:
                with self._lock:
                    self._loop = None
                loop.close()

    def _request_session_shutdown(self, master: mitm_master.Master):
        self._breakpoint_manager.release_all({"release_reason": "shutdown"})
        proxyserver = master.addons.get("proxyserver")
        if proxyserver:
            asyncio_utils.create_task(
                proxyserver.servers.update([]),
                name="stop servers",
                keep_ref=True,
            )
        master.shutdown()

    def _normalize_startup_mode(self, startup_mode: str | None) -> str:
        mode = str(startup_mode or "dump").strip().lower()
        return mode if mode in {"dump", "web"} else "dump"

    def _should_emit_app_flows(self, config: MitmProxyConfigModel | None) -> bool:
        if not config:
            return True
        if (
            self._normalize_startup_mode(getattr(config, "startup_mode", "dump"))
            != "web"
        ):
            return True
        return bool(getattr(config, "web_show_in_app", True))

    def _runtime_state_payload(
        self,
        *,
        config: MitmProxyConfigModel | None = None,
        master: mitm_master.Master | None = None,
    ) -> dict:
        active_config = config
        active_master = master
        with self._lock:
            if active_config is None:
                active_config = self._config
            if active_master is None:
                active_master = self._master

        startup_mode = self._normalize_startup_mode(
            getattr(active_config, "startup_mode", "dump")
        )
        web_url = ""
        if startup_mode == "web" and isinstance(active_master, WebMaster):
            web_url = getattr(active_master, "web_url", "") or ""

        return {
            "startup_mode": startup_mode,
            "web_show_in_app": self._should_emit_app_flows(active_config),
            "web_url": web_url,
        }

    def _build_master(
        self,
        *,
        config: MitmProxyConfigModel,
        loop: asyncio.AbstractEventLoop,
    ) -> mitm_master.Master:
        if config.proxy_model == "local":
            logger.info("before ensure redirector")
            ok, message = ensure_windows_redirector_gui_subsystem()
            logger.info("after ensure redirector")
            if ok:
                logger.info(message)
            else:
                logger.warning(message)

        mode = [config.proxy_model] if config.proxy_model else []
        if config.proxy_model == "local":
            mode = [f"{config.proxy_model}:{config.proxy_model_value}"]

        config_dir = config.mitmproxy_config_dir
        if config_dir and not os.path.exists(config_dir):
            os.makedirs(config_dir)

        # 直通域名（TLS 层）：命中的连接不解密不缓冲原样转发，用于证书固定等无法解密的应用；
        # passthrough_tcp_visible 开启时改走 tcp_hosts（列表显示 TCP 占位行），
        # ignore_hosts 置空避免同一连接双重处理；构建与热更新共用 _runtime_options_updates 口径
        runtime_options = self._runtime_options_updates(config)
        passthrough_regexes = runtime_options["ignore_hosts"]
        if passthrough_regexes:
            logger.info(
                f"直通域名已启用 {len(passthrough_regexes)} 条（TLS 层不解密直通，列表不可见）"
            )
        if runtime_options["tcp_hosts"]:
            logger.info(
                f"直通可见性已启用 {len(runtime_options['tcp_hosts'])} 条"
                "（TLS 密文透传，列表显示 TCP 占位行）"
            )
        if runtime_options["allow_hosts"]:
            logger.info(
                f"拦截白名单已启用 {len(runtime_options['allow_hosts'])} 条"
                "（仅白名单内解密抓包，其余直通）"
            )

        # 仅核心选项在 Options 构造时传入；anticache/anticomp/modify_headers/
        # modify_body/map_local/scripts 是 addon 动态注册选项（mitmproxy 11/12 均如此），
        # 必须等 Master 构造装载默认插件集后再 update，否则抛 Unknown options
        opts = Options(
            listen_host="127.0.0.1",
            listen_port=config.port,
            ssl_insecure=bool(config.ssl_insecure),
            ignore_hosts=passthrough_regexes,
            allow_hosts=runtime_options["allow_hosts"],
            tcp_hosts=runtime_options["tcp_hosts"],
            client_certs=runtime_options["client_certs"],
            ssl_verify_upstream_trusted_ca=runtime_options["ssl_verify_upstream_trusted_ca"],
            mode=mode,
            confdir=config_dir or os.path.join(os.path.expanduser("~"), ".mitmproxy"),
        )

        # addon 注册的运行时选项：Master 构造后写入（默认插件集已在 addons.add 时注册选项表），
        # 与 _apply_runtime_options 热更新共用 _runtime_options_updates 口径
        addon_options = {
            "anticache": runtime_options["anticache"],
            "anticomp": runtime_options["anticomp"],
            "modify_headers": runtime_options["modify_headers"],
            "modify_body": runtime_options["modify_body"],
            "map_local": runtime_options["map_local"],
            "scripts": runtime_options["scripts"],
            # 粘性 Cookie（StickyCookie addon）：命中过滤表达式的请求，服务器下发的
            # Set-Cookie 自动回填到后续同域请求（重放/回放时自动续登录态）
            "stickycookie": runtime_options["stickycookie"],
        }

        startup_mode = self._normalize_startup_mode(config.startup_mode)
        if startup_mode == "web":
            master = ManagedWebMaster(opts, with_termlog=False)
            master.options.update(
                web_host="127.0.0.1",
                web_port=config.web_port,
                web_open_browser=bool(config.web_open_browser),
                **addon_options,
            )
        else:
            master = DumpMaster(
                opts,
                loop=loop,
                with_termlog=False,
                with_dumper=False,
            )
            master.options.update(**addon_options)

        mock_handle = MockHandle(
            flow_dispatcher=self._dispatch_flow,
            breakpoint_manager=self._breakpoint_manager,
            # 存活 flow 保留上限（可配置，默认 200 条/256MB；运行中经 update_config 热更新）
            max_count=int(getattr(config, "live_flow_max_count", 0) or 0) or None,
            max_bytes=int(getattr(config, "live_flow_max_bytes_mb", 0) or 0) * 1024 * 1024 or None,
        )
        # WebSocket 帧级监控 + 直通可见性 TCP 监控：旁路记录不影响转发，共用投递链路
        ws_monitor = WebsocketMonitor(flow_dispatcher=self._dispatch_flow)
        tcp_monitor = TcpMonitor(flow_dispatcher=self._dispatch_flow)
        master.addons.add(mock_handle, ws_monitor, tcp_monitor)
        self._mock_handle = mock_handle
        return master

    async def _run_session(self, config: MitmProxyConfigModel):
        master = self._build_master(
            config=config,
            loop=asyncio.get_running_loop(),
        )

        proxyserver = master.addons.get("proxyserver")
        with self._lock:
            self._master = master

        try:
            with (
                asyncio_utils.install_exception_handler(
                    master._asyncio_exception_handler
                ),
                asyncio_utils.set_eager_task_factory(),
            ):
                if proxyserver:
                    logger.info("before setup_servers")
                    ok = await proxyserver.setup_servers()
                    logger.info("after setup_servers")
                    if not ok:
                        raise RuntimeError("mitmproxy 服务器启动失败")

                await master.running()

                with self._lock:
                    self._state = "running"
                    should_stop = self._stop_requested

                self.protocol.send(
                    "state",
                    state="running",
                    **self._runtime_state_payload(config=config, master=master),
                )

                if should_stop:
                    master.shutdown()

                await master.should_exit.wait()
        except Exception as e:
            self.protocol.send(
                "error",
                message=f"mitmproxy 运行异常: {e}",
                detail=traceback.format_exc(),
            )
        finally:
            if proxyserver:
                try:
                    await proxyserver.servers.update([])
                except Exception as e:
                    self.protocol.send(
                        "error",
                        message=f"mitmproxy 关闭代理实例失败: {e}",
                        detail=traceback.format_exc(),
                    )

            try:
                await master.done()
            except Exception as e:
                self.protocol.send(
                    "error",
                    message=f"mitmproxy 清理异常: {e}",
                    detail=traceback.format_exc(),
                )
            finally:
                # 代理会话结束，释放 mock 探测复用的连接池
                mock_handle = self._mock_handle
                self._mock_handle = None
                if mock_handle is not None:
                    try:
                        await mock_handle.aclose_client()
                    except Exception as e:
                        self.protocol.send(
                            "error",
                            message=f"关闭 mock 探测客户端失败: {e}",
                        )

                with self._lock:
                    self._master = None
                    self._session_future = None
                    self._stop_requested = False
                    self._state = "stopped"

                self.protocol.send(
                    "state",
                    state="stopped",
                    startup_mode=self._normalize_startup_mode(config.startup_mode),
                    web_show_in_app=self._should_emit_app_flows(config),
                    web_url="",
                )

    def _on_session_finished(self, future: concurrent.futures.Future):
        try:
            future.result()
        except Exception as e:
            self.protocol.send(
                "error",
                message=f"mitmproxy 会话异常结束: {e}",
                detail=traceback.format_exc(),
            )

    def _dispatch_flow(self, event_type: str, item):
        config = RuntimeConfig.get()
        if not self._should_emit_app_flows(config):
            return
        payload = asdict(item)
        payload["time"] = item.time.isoformat()
        message_type = "flow_new" if event_type == "new" else "flow_update"
        self.protocol.send(message_type, item=payload)


# 与父进程（mitm_api.py 读取端 encoding="utf-8"）约定的固定编解码：
# 若不显式指定，子进程管道默认编码跟随 Windows 系统 ANSI 代码页（GBK 机器写 GBK 字节），
# 父进程按 UTF-8 解码即全部乱码；系统开启"Beta: UTF-8"的机器恰好掩盖该问题。
STREAM_ENCODING = "utf-8"


def main():
    protocol_stdout = getattr(sys, "__stdout__", None) or sys.stdout
    protocol_stderr = getattr(sys, "__stderr__", None) or sys.stderr
    if hasattr(protocol_stdout, "reconfigure"):
        protocol_stdout.reconfigure(encoding=STREAM_ENCODING, errors="replace", line_buffering=True)
    if hasattr(protocol_stderr, "reconfigure"):
        protocol_stderr.reconfigure(encoding=STREAM_ENCODING, errors="replace", line_buffering=True)
    if hasattr(sys.stdin, "reconfigure"):
        sys.stdin.reconfigure(encoding=STREAM_ENCODING, errors="replace")

    protocol = HelperProtocol()
    runtime = HelperRuntime(protocol)
    protocol.send("ready")

    try:
        for raw_line in sys.stdin:
            line = raw_line.lstrip("\ufeff").strip()
            if not line:
                continue

            try:
                command = json.loads(line)
            except json.JSONDecodeError as e:
                protocol.send("result", cmd="invalid", ok=False, message=str(e))
                continue

            cmd = command.get("cmd", "")

            try:
                if cmd == "start":
                    ok, message = runtime.start(command.get("config") or {})
                elif cmd == "stop":
                    ok, message = runtime.stop(float(command.get("timeout", 10.0)))
                elif cmd == "update":
                    ok, message = runtime.update_config(command.get("config") or {})
                elif cmd == "continue_flow":
                    ok, message = runtime.continue_flow(
                        command.get("flow_id", ""),
                        command.get("stage", ""),
                        command.get("payload") or {},
                    )
                elif cmd == "replay_flow":
                    # 单条重放：复制内存 flow 走 ClientPlayback 重新发送（Client Replay）
                    ok, message = runtime.replay_flow(command.get("flow_id", ""))
                elif cmd == "replay_file":
                    # 文件回放：读取录制文件中的 HTTP 流量批量重放（Client Replay 二期）
                    ok, message = runtime.replay_file(command.get("file_path", ""))
                elif cmd == "save_flow_as_mock":
                    # 存为 Mock：抓包响应沉淀为本地 Mock 规则（规则 JSON 经 message 返回）
                    ok, message = runtime.save_flow_as_mock(command.get("flow_id", ""))
                elif cmd == "clear_flows":
                    # 清空内存流量：与前端「清空」列表按钮联动，释放原始数据内存
                    ok, message = runtime.clear_flows()
                elif cmd == "export_flow":
                    # 按格式导出流量文本（curl/httpie/raw/raw_request/raw_response）
                    ok, message = runtime.export_flow(
                        command.get("flow_id", ""), command.get("fmt", "")
                    )
                elif cmd == "decode_flow_body":
                    # 手动重解码：前端编码选择器切换编码后，用 helper 内存中的原始字节重解码
                    ok, message = runtime.decode_flow_body(
                        command.get("flow_id", ""),
                        command.get("stage", ""),
                        command.get("encoding", ""),
                    )
                elif cmd == "shutdown":
                    ok, message = runtime.shutdown(float(command.get("timeout", 10.0)))
                    protocol.send("result", cmd=cmd, ok=ok, message=message)
                    break
                elif cmd == "ping":
                    ok, message = True, "pong"
                else:
                    ok, message = False, f"未知命令: {cmd}"
            except Exception as e:
                protocol.send(
                    "result",
                    cmd=cmd or "unknown",
                    ok=False,
                    message=str(e),
                    request_seq=command.get("request_seq"),
                    detail=traceback.format_exc(),
                )
            else:
                protocol.send(
                    "result",
                    cmd=cmd,
                    ok=ok,
                    message=message,
                    request_seq=command.get("request_seq"),
                )
    finally:
        try:
            runtime.shutdown(5.0)
        except Exception:
            logger.exception("helper 退出前停止 mitmproxy 失败")


if __name__ == "__main__":
    main()
