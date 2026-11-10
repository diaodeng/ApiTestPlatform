import json
import queue
import subprocess
import sys
import threading
from datetime import datetime
from pathlib import Path

from loguru import logger

from server.config import MitmproxyConfig
from ui_web.event_bus import event_bus
from utils.mitmproxy_cert import (
    append_mitmproxy_cert_to_certifi,
    describe_windows_cert_status,
    install_mitmproxy_cert_for_current_user,
    install_mitmproxy_cert_for_local_machine,
    is_mitmproxy_cert_trusted_for_local_machine,
    resolve_certifi_paths_for_processes,
    resolve_mitmproxy_cert_path,
)

# helper 子进程状态轮询间隔（秒）：负责 IO 队列消费与进程退出检测。
_MONITOR_INTERVAL = 0.05
# 证书状态检查超时（秒），超过后提示状态未确认（与原 Qt 版一致）。
_CERT_CHECK_TIMEOUT = 25.0


class _PipeReaderThread(threading.Thread):
    """
    helper 子进程管道读取线程：逐行读入队列，避免阻塞监控线程。
    """

    def __init__(self, stream, target_queue: queue.Queue, name: str):
        super().__init__(name=name, daemon=True)
        self._stream = stream
        self._target_queue = target_queue

    def run(self):
        if self._stream is None:
            return
        try:
            for line in iter(self._stream.readline, ""):
                if not line:
                    break
                self._target_queue.put(line)
        except Exception:
            return


class MitmApi:
    """
    mitmproxy 页面后端桥（替代原 Qt MitmController）。

    与原实现一致的职责：
    - 以 stdin/stdout JSON 行协议驱动 mitm helper 子进程；
    - 维护 helper 状态机（stopped/starting/running/stopping）；
    - 消费 flow_new/flow_update/state/result/error 消息并推送前端；
    - 配置保存后判定重启敏感字段，运行中自动重启生效。
    Qt 依赖的替换：QTimer 轮询 → 监控线程；Signal → EventBus；
    QMessageBox → 返回结果由前端提示。
    """

    # 修改这些字段后需要重启 helper 才能生效
    RESTART_SENSITIVE_FIELDS = {
        "port": "代理端口",
        "web_port": "Web端口",
        "web_open_browser": "启动浏览器",
        "ssl_insecure": "忽略 SSL 校验",
        "mitmproxy_config_dir": "配置目录",
        "cert_path": "证书路径",
        "startup_mode": "启动方式",
        "proxy_model": "代理模式",
        "proxy_model_value": "代理模式值",
        # 直通域名（passthrough_*）经 helper 的 _apply_ignore_hosts 热更新
        # mitmproxy ignore_hosts，非重启敏感字段
    }

    def __init__(self):
        self.config = MitmproxyConfig.read()
        self.helper: subprocess.Popen | None = None
        self.helper_state = "stopped"
        self.web_url = ""
        self._stdout_buffer = ""
        self._stderr_buffer = ""
        self._shutting_down = False
        self._restart_after_stop = False
        self._restart_reason = ""
        self._helper_stdout_queue: queue.Queue = queue.Queue()
        self._helper_stderr_queue: queue.Queue = queue.Queue()
        self._helper_stdout_thread: _PipeReaderThread | None = None
        self._helper_stderr_thread: _PipeReaderThread | None = None
        self._monitor_thread: threading.Thread | None = None
        self._monitor_stop = threading.Event()
        self._helper_finished_emitted = False
        self._cert_thread: threading.Thread | None = None
        self._cert_refresh_pending = False
        self._lock = threading.Lock()
        # decode_flow_body 请求-响应匹配：请求序号 → 等待事件/结果载荷
        self._decode_seq = 0
        self._decode_seq_lock = threading.Lock()
        self._decode_waiters: dict[int, threading.Event] = {}
        self._decode_waiters_lock = threading.Lock()
        self._decode_results: dict[int, dict | None] = {}
        # flow 事件批量推送：高频抓包时每条流量一次 evaluate_js（同步等待 UI 线程
        # 执行 JS）会把 WebView2 的 UI 线程任务队列灌满，用户点击等 input 事件被
        # 洪流延后甚至错过时机——表现为"列表点击间歇性失效"。按短窗口攒批合并：
        # 一个窗口内所有 flow 事件合成一次 evaluate_js，调用次数下降两个数量级。
        self._flow_batch_lock = threading.Lock()
        self._flow_batch: list[dict] = []  # [{event, item}]
        self._flow_batch_timer: threading.Timer | None = None
        self._start_monitor()

    # ===== 前端调用的接口 =====

    def get_state(self) -> dict:
        """
        返回当前运行状态、配置与证书状态，前端首次进入页面时调用。
        """
        self.config = MitmproxyConfig.read()
        cert_path = str(resolve_mitmproxy_cert_path(self.config))
        return self._ok(
            state=self.helper_state,
            web_url=self.web_url,
            config=self.config.model_dump(),
            cert={"trusted": False, "can_install": Path(cert_path).exists(), "cert_path": cert_path, "message": ""},
        )

    def start(self) -> dict:
        """
        启动 mitmproxy helper。
        """
        logger.info("启动 mitmproxy")
        try:
            self.config = MitmproxyConfig.read()
            self._ensure_helper()
            if self.helper_state in {"starting", "running", "stopping"}:
                return self._fail(f"当前状态 {self.helper_state}，启动请求被忽略")

            self.helper_state = "starting"
            self._send_command("start", config=self.config.model_dump())
            self._push_state()
            return self._ok(state=self.helper_state)
        except Exception as e:
            self.helper_state = "stopped"
            self._push_state()
            logger.exception(f"启动 mitmproxy 失败: {e}")
            return self._fail(str(e))

    def stop(self) -> dict:
        """
        停止 mitmproxy（等待 helper 优雅退出，超时强制结束）。
        """
        logger.info("停止 mitmproxy")
        try:
            self._restart_after_stop = False
            self._restart_reason = ""
            if self.helper_state not in {"starting", "running", "stopping"}:
                self.helper_state = "stopped"
                self._push_state()
                return self._ok(state=self.helper_state)
            if self.helper_state in {"stopped", "stopping"}:
                return self._ok(state=self.helper_state)

            self.config = MitmproxyConfig.read()
            self._request_proxy_stop()
            return self._ok(state=self.helper_state)
        except Exception as e:
            logger.exception(f"停止 mitmproxy 失败: {e}")
            return self._fail(str(e))

    def continue_flow(self, flow_id: str, stage: str, payload: dict | None = None) -> dict:
        """
        放行指定流量断点，可携带请求/响应覆盖数据。
        """
        normalized_flow_id = str(flow_id or "").strip()
        normalized_stage = str(stage or "").strip().lower()
        if not self._is_helper_running() or self.helper_state not in {"starting", "running"}:
            return self._fail("mitmproxy 未运行，无法放行断点")
        if not normalized_flow_id or normalized_stage not in {"request", "response"}:
            return self._fail(f"参数无效 flow_id={normalized_flow_id}, stage={normalized_stage}")

        self._send_command(
            "continue_flow",
            flow_id=normalized_flow_id,
            stage=normalized_stage,
            payload=payload or {},
        )
        return self._ok()

    def replay_flow(self, flow_id: str) -> dict:
        """
        重放指定流量（Client Replay）：helper 复制内存 flow 重新发送给真实服务器。

        走行协议请求-响应：发送 replay_flow 命令后在本线程等待对应 result 消息
        （按请求序号匹配，复用 decode_flow_body 的等待机制），超时或 helper 未
        运行直接失败，不阻塞 UI 链路。
        :param flow_id: 流量id
        :return: 标准结果字典（ok/message）
        """
        normalized_flow_id = str(flow_id or "").strip()
        if not normalized_flow_id:
            return self._fail("flow_id 不能为空")
        if not self._is_helper_running() or self.helper_state not in {"starting", "running"}:
            return self._fail("mitmproxy 未运行，无法重放")

        request_seq = self._next_decode_seq()
        done = threading.Event()
        with self._decode_waiters_lock:
            self._decode_waiters[request_seq] = done
        self._decode_results[request_seq] = None

        try:
            self._send_command("replay_flow", flow_id=normalized_flow_id, request_seq=request_seq)
            if not done.wait(timeout=8.0):
                logger.warning(f"重放等待超时 flow_id={normalized_flow_id}")
                return self._fail("重放请求超时")
            result = self._decode_results.pop(request_seq, None)
            if result is None:
                return self._fail("重放失败：helper 未返回结果")
            ok = bool(result.get("ok"))
            if not ok:
                return self._fail(str(result.get("message") or "重放失败"))
            return self._ok(message=str(result.get("message") or "重放请求已发送"))
        except Exception as e:
            logger.exception(f"重放流量失败 flow_id={normalized_flow_id}: {e}")
            return self._fail(str(e))
        finally:
            with self._decode_waiters_lock:
                self._decode_waiters.pop(request_seq, None)
            self._decode_results.pop(request_seq, None)

    def replay_file(self, file_path: str) -> dict:
        """
        从流量文件回放（Client Replay 二期）：helper 读取录制文件中的 HTTP 流量批量重放。

        走行协议请求-响应：复用 decode_flow_body 的 request_seq 等待机制
        （大文件读取放宽到 30s），超时或 helper 未运行直接失败。
        :param file_path: 流量文件路径
        :return: 标准结果字典（ok/message）
        """
        normalized_path = str(file_path or "").strip()
        if not normalized_path:
            return self._fail("文件路径不能为空")
        if not self._is_helper_running() or self.helper_state not in {"starting", "running"}:
            return self._fail("mitmproxy 未运行，无法回放")

        request_seq = self._next_decode_seq()
        done = threading.Event()
        with self._decode_waiters_lock:
            self._decode_waiters[request_seq] = done
        self._decode_results[request_seq] = None

        try:
            self._send_command("replay_file", file_path=normalized_path, request_seq=request_seq)
            if not done.wait(timeout=30.0):
                logger.warning(f"文件回放等待超时 path={normalized_path}")
                return self._fail("文件回放等待超时")
            result = self._decode_results.pop(request_seq, None)
            if result is None:
                return self._fail("文件回放失败：helper 未返回结果")
            ok = bool(result.get("ok"))
            if not ok:
                return self._fail(str(result.get("message") or "文件回放失败"))
            return self._ok(message=str(result.get("message") or "已开始回放"))
        except Exception as e:
            logger.exception(f"文件回放失败 path={normalized_path}: {e}")
            return self._fail(str(e))
        finally:
            with self._decode_waiters_lock:
                self._decode_waiters.pop(request_seq, None)
            self._decode_results.pop(request_seq, None)

    def clear_flows(self) -> dict:
        """
        清空内存流量数据（与前端「清空」列表按钮联动）。

        发送 clear_flows 命令给 helper（同步等待结果，fire-and-forget 语义：
        helper 未运行时也返回成功——未运行本就无内存数据）。前端在调用本接口的
        同时清空自己的列表数组，两者共同完成"清空列表+释放内存"。
        :return: 标准结果字典（ok/message）
        """
        if self._is_helper_running():
            try:
                self._send_command("clear_flows")
            except Exception as e:
                # 清理失败不阻断前端列表清空：内存数据由 LRU 兜底淘汰
                logger.warning(f"清理内存流量失败: {e}")
                return self._fail(f"清理内存流量失败: {e}")
        return self._ok(message="内存流量已清理")

    def save_flow_as_mock(self, flow_id: str) -> dict:
        """
        存为 Mock：抓包响应沉淀为本地 Mock 规则。

        链路：helper 取内存 flow 的原始响应字节落盘（mock_captured/）并生成规则 JSON →
        主进程把规则追加进 local_mock_rules 并落配置 → 运行中经 update 命令热生效
        （local_mock_rules 不在重启敏感字段内）。规则 JSON 经 request_seq 等待机制取回。
        :param flow_id: 流量id
        :return: 标准结果字典（ok/message/rule）
        """
        normalized_flow_id = str(flow_id or "").strip()
        if not normalized_flow_id:
            return self._fail("flow_id 不能为空")
        if not self._is_helper_running() or self.helper_state not in {"starting", "running"}:
            return self._fail("mitmproxy 未运行，无法存为 Mock")

        request_seq = self._next_decode_seq()
        done = threading.Event()
        with self._decode_waiters_lock:
            self._decode_waiters[request_seq] = done
        self._decode_results[request_seq] = None

        try:
            self._send_command("save_flow_as_mock", flow_id=normalized_flow_id, request_seq=request_seq)
            if not done.wait(timeout=10.0):
                logger.warning(f"存为 Mock 等待超时 flow_id={normalized_flow_id}")
                return self._fail("存为 Mock 等待超时")
            result = self._decode_results.pop(request_seq, None)
            if result is None:
                return self._fail("存为 Mock 失败：helper 未返回结果")
            ok = bool(result.get("ok"))
            if not ok:
                return self._fail(str(result.get("message") or "存为 Mock 失败"))

            # 解析 helper 返回的规则 JSON，追加进 local_mock_rules 并落配置（热生效）
            rule = json.loads(result.get("message") or "{}")
            if not isinstance(rule, dict) or not rule.get("file_path"):
                return self._fail("存为 Mock 失败：规则数据无效")
            config_data = self.config.model_dump()
            rules = config_data.get("local_mock_rules") or []
            rules.append(rule)
            config_data["local_mock_rules"] = rules
            config_data["local_mock_enabled"] = True  # 首次沉淀规则时自动开启本地 Mock 链路
            save_res = self.save_config(config_data)
            if not save_res.get("ok"):
                # 响应文件已落盘但配置写入失败：提示规则文件位置，用户可手工补规则
                return self._fail(f"规则文件已生成（{rule.get('file_path')}），但保存配置失败：{save_res.get('message')}")
            logger.info(f"本地 Mock 规则已追加并生效 rule={rule.get('name')}, file={rule.get('file_path')}")
            return self._ok(
                message="已存为本地 Mock 规则并生效",
                rule=rule,
                config=save_res.get("config"),
            )
        except Exception as e:
            logger.exception(f"存为 Mock 失败 flow_id={normalized_flow_id}: {e}")
            return self._fail(str(e))
        finally:
            with self._decode_waiters_lock:
                self._decode_waiters.pop(request_seq, None)
            self._decode_results.pop(request_seq, None)

    def export_flow(self, flow_id: str, fmt: str) -> dict:
        """
        按指定格式导出流量文本（复制下拉按钮用）。

        走行协议请求-响应：复用 decode_flow_body 的 request_seq 等待机制，
        helper 调 mitmproxy Export addon 函数生成文本后经 message 返回。
        :param flow_id: 流量id
        :param fmt: 导出格式（curl/httpie/raw/raw_request/raw_response）
        :return: 标准结果字典（ok/text=导出文本）
        """
        normalized_flow_id = str(flow_id or "").strip()
        normalized_fmt = str(fmt or "").strip().lower()
        if not normalized_flow_id or not normalized_fmt:
            return self._fail(f"参数无效 flow_id={normalized_flow_id}, fmt={normalized_fmt}")
        if not self._is_helper_running() or self.helper_state not in {"starting", "running"}:
            return self._fail("mitmproxy 未运行，无法导出")

        request_seq = self._next_decode_seq()
        done = threading.Event()
        with self._decode_waiters_lock:
            self._decode_waiters[request_seq] = done
        self._decode_results[request_seq] = None

        try:
            self._send_command(
                "export_flow", flow_id=normalized_flow_id, fmt=normalized_fmt, request_seq=request_seq
            )
            if not done.wait(timeout=10.0):
                logger.warning(f"导出等待超时 flow_id={normalized_flow_id}, fmt={normalized_fmt}")
                return self._fail("导出等待超时")
            result = self._decode_results.pop(request_seq, None)
            if result is None:
                return self._fail("导出失败：helper 未返回结果")
            if not bool(result.get("ok")):
                return self._fail(str(result.get("message") or "导出失败"))
            return self._ok(text=str(result.get("message") or ""))
        except Exception as e:
            logger.exception(f"导出流量失败 flow_id={normalized_flow_id}: {e}")
            return self._fail(str(e))
        finally:
            with self._decode_waiters_lock:
                self._decode_waiters.pop(request_seq, None)
            self._decode_results.pop(request_seq, None)

    def decode_flow_body(self, flow_id: str, stage: str, encoding: str) -> dict:
        """
        按用户指定编码重新解码指定流量的 Body（前端编码选择器切换时调用）。

        重解码依赖 helper 内存中的原始字节，走行协议请求-响应：
        发送 decode_flow_body 命令后在本线程等待对应 result 消息（按请求序号匹配），
        超时或 helper 未运行直接失败，不阻塞 UI 链路。
        """
        normalized_flow_id = str(flow_id or "").strip()
        normalized_stage = str(stage or "").strip().lower()
        normalized_encoding = str(encoding or "").strip()
        if not normalized_flow_id or normalized_stage not in {"request", "response"}:
            return self._fail(f"参数无效 flow_id={normalized_flow_id}, stage={normalized_stage}")
        if not normalized_encoding:
            return self._fail("编码不能为空")
        if not self._is_helper_running():
            return self._fail("mitmproxy 未运行，无法重解码")

        request_seq = self._next_decode_seq()
        done = threading.Event()
        with self._decode_waiters_lock:
            self._decode_waiters[request_seq] = done
        self._decode_results[request_seq] = None

        try:
            self._send_command(
                "decode_flow_body",
                flow_id=normalized_flow_id,
                stage=normalized_stage,
                encoding=normalized_encoding,
                request_seq=request_seq,
            )
            if not done.wait(timeout=5.0):
                logger.warning(
                    f"重解码等待超时 flow_id={normalized_flow_id}, stage={normalized_stage}, encoding={normalized_encoding}"
                )
                return self._fail("重解码等待超时")
            result = self._decode_results.pop(request_seq, None)
            if result is None:
                return self._fail("重解码失败：helper 未返回结果")
            ok = bool(result.get("ok"))
            if not ok:
                return self._fail(str(result.get("message") or "重解码失败"))
            payload = json.loads(result.get("message") or "{}")
            return self._ok(
                body=payload.get("body", ""),
                encoding=payload.get("encoding", normalized_encoding),
                content_type=payload.get("content_type", ""),
            )
        except Exception as e:
            logger.exception(f"重解码流量 Body 失败 flow_id={normalized_flow_id}: {e}")
            return self._fail(str(e))
        finally:
            with self._decode_waiters_lock:
                self._decode_waiters.pop(request_seq, None)
            self._decode_results.pop(request_seq, None)

    def read_script_file(self, path: str) -> dict:
        """
        读取脚本文件内容（脚本内容编辑链路：编辑已有脚本时回填编辑框）。
        :param path: 脚本文件绝对路径
        :return: {ok, content}
        """
        normalized = str(path or "").strip()
        if not normalized:
            return self._fail("路径不能为空")
        target = Path(normalized)
        if not target.is_file():
            return self._fail(f"文件不存在：{normalized}")
        try:
            content = target.read_text(encoding="utf-8", errors="replace")
        except Exception as e:
            logger.exception(f"读取脚本文件失败 {normalized}: {e}")
            return self._fail(f"读取失败：{e}")
        return self._ok(content=content)

    def save_script_file(self, path: str, content: str, overwrite: bool = False) -> dict:
        """
        保存脚本文件：新建脚本（模板落盘）或写回编辑后的内容（UTF-8）。

        :param path: 脚本文件绝对路径，必须以 .py 结尾
        :param content: 文件内容
        :param overwrite: 是否允许覆盖已存在文件（新建脚本 False；编辑内容写回 True）
        :return: {ok, path}
        """
        normalized = str(path or "").strip()
        if not normalized:
            return self._fail("路径不能为空")
        if not normalized.lower().endswith(".py"):
            return self._fail("脚本文件必须以 .py 结尾")
        target = Path(normalized)
        if target.exists() and not overwrite:
            return self._fail("文件已存在：请换一个文件名，或直接用「编辑内容」修改已有脚本")
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(str(content or ""), encoding="utf-8")
        except Exception as e:
            logger.exception(f"保存脚本文件失败 {normalized}: {e}")
            return self._fail(f"写入失败：{e}")
        logger.info(f"脚本文件已保存：{normalized}")
        return self._ok(path=normalized)

    def save_config(self, data: dict) -> dict:
        """
        保存配置；运行中且修改了重启敏感字段时自动重启 helper。
        """
        try:
            old_config = self.config
            MitmproxyConfig.write(data)
            self.config = MitmproxyConfig.read()

            self._refresh_cert_status_async()
            if self._is_proxy_active():
                changed = [
                    display
                    for field, display in self.RESTART_SENSITIVE_FIELDS.items()
                    if getattr(old_config, field, None) != getattr(self.config, field, None)
                ]
                if changed:
                    self._restart_after_stop = True
                    self._restart_reason = "、".join(changed)
                    logger.info(f"mitmproxy 关键配置已变更，准备重启后应用：{self._restart_reason}")
                    self._request_proxy_stop()
                else:
                    self._send_command("update", config=self.config.model_dump())

            logger.info("mitmproxy 配置已保存")
            return self._ok(config=self.config.model_dump(), state=self.helper_state)
        except Exception as e:
            logger.exception(f"保存 mitmproxy 配置失败: {e}")
            return self._fail(str(e))

    def install_cert(self) -> dict:
        """
        安装 mitmproxy CA 证书到三种信任来源，覆盖不同运行时的校验方式。

        三步覆盖不同运行时的信任来源：
        1. 导入当前用户根证书库：浏览器与读取用户证书库的运行时生效；
        2. 追加到「拦截应用」进程的 certifi/cacert.pem：requests 只信任 certifi
           自带 CA，不读 Windows 证书库；
        3. 导入本地计算机根证书库（需管理员，会弹 UAC）：Python 3.6 的默认 SSL
           上下文只加载机器级证书库，aiohttp 等依赖这一步。
        """
        try:
            self.config = MitmproxyConfig.read()
            ok, message, _cert_path = install_mitmproxy_cert_for_current_user(self.config)
            self._refresh_cert_status_async()
            if ok:
                logger.info(message)
            else:
                logger.warning(message)

            certifi_message, certifi_ok = self._append_cert_to_certifi()
            if certifi_message:
                message = f"{message}；{certifi_message}"

            machine_message = self._install_cert_for_local_machine()
            if machine_message:
                message = f"{message}；{machine_message}"
            return {"ok": ok or certifi_ok, "message": message}
        except Exception as e:
            logger.exception(f"安装 mitmproxy 证书失败: {e}")
            return self._fail(str(e))

    def _install_cert_for_local_machine(self) -> str:
        """
        将 mitmproxy CA 导入本地计算机根证书库（需管理员，会弹 UAC）。

        已信任时直接跳过，避免每次点击都弹授权框。该步骤失败（如用户取消 UAC）
        不影响前两步的结果，只作为提示信息返回。
        """
        try:
            if is_mitmproxy_cert_trusted_for_local_machine():
                return "本地计算机证书库已信任 mitmproxy CA"
            ok, message, _cert_path = install_mitmproxy_cert_for_local_machine(self.config)
            if ok:
                logger.info(message)
            else:
                logger.warning(message)
            return message
        except Exception as e:
            logger.exception(f"导入本地计算机证书库失败: {e}")
            return f"导入本地计算机证书库失败：{e}"

    def _append_cert_to_certifi(self) -> tuple[str, bool]:
        """
        把 mitmproxy CA 追加到「拦截应用」进程使用的 certifi/cacert.pem。

        目标文件按配置的拦截进程名定位：找到正在运行的进程后，由其可执行文件
        推导 certifi 路径（标准安装 / venv / PyInstaller 打包三种布局）。
        目标进程未启动时无法定位，返回提示由用户先启动程序再点一次。

        :return: (结果说明, 是否成功定位并处理了 certifi)
        """
        process_names = [
            name.strip()
            for name in str(getattr(self.config, "proxy_model_value", "") or "").split(",")
            if name.strip()
        ]
        if not process_names:
            return "未配置拦截应用，certifi 未追加", False

        targets = resolve_certifi_paths_for_processes(process_names)
        if not targets:
            names = "/".join(process_names)
            return (
                f"未找到运行中的 {names} 进程，certifi 未追加"
                "（请先启动被拦截程序，再点一次「安装当前用户证书」）",
                False,
            )

        cert_path = resolve_mitmproxy_cert_path(self.config)
        appended, already, failed = append_mitmproxy_cert_to_certifi(cert_path, targets)

        parts = []
        if appended:
            parts.append("已追加 certifi：" + "、".join(appended))
        if already:
            parts.append("certifi 已存在，无需追加：" + "、".join(already))
        if failed:
            parts.append("certifi 追加失败：" + "、".join(failed))
        return "；".join(parts), bool(appended or already)

    def open_web(self) -> dict:
        """
        返回 mitmproxy Web 页面地址（Web 模式且已运行），前端自行打开浏览器。
        """
        self.config = MitmproxyConfig.read()
        if str(getattr(self.config, "startup_mode", "dump") or "dump").strip().lower() != "web":
            return self._fail("当前不是 Web 模式")
        if self.helper_state != "running":
            return self._fail("请先启动 mitmproxy，再打开 Web 页面")

        web_url = self.web_url.strip() or f"http://127.0.0.1:{self.config.web_port}/"
        logger.info(f"打开 mitmproxy Web 页面: {web_url}")
        return self._ok(web_url=web_url)

    def refresh_cert_status(self) -> dict:
        """
        主动刷新证书状态（后台线程执行，完成后推送 mitm_cert_status 事件）。
        """
        self._refresh_cert_status_async()
        return self._ok()

    def list_processes(self) -> dict:
        """
        列出当前系统进程名（去重、按名称排序），供设置弹窗「拦截应用」下拉选择。

        与旧版 ProcessSelectorWidget 一致：优先取进程名，缺失时回退 exe 文件名；
        大小写不敏感去重；列举失败返回失败结果由前端提示。
        """
        try:
            import os

            import psutil

            names: dict[str, str] = {}
            for proc in psutil.process_iter(["name", "exe"]):
                try:
                    name = (proc.info.get("name") or "").strip()
                    exe = (proc.info.get("exe") or "").strip()
                except (psutil.AccessDenied, psutil.NoSuchProcess, psutil.ZombieProcess):
                    continue
                display = name or os.path.basename(exe)
                if not display:
                    continue
                names.setdefault(display.lower(), display)
            processes = sorted(names.values(), key=str.lower)
            logger.info(f"列举系统进程完成，共 {len(processes)} 个")
            return self._ok(processes=processes)
        except Exception as e:
            logger.exception(f"列举系统进程失败: {e}")
            return self._fail(str(e))

    def shutdown(self) -> None:
        """
        应用退出时停止 helper 并清理线程。
        """
        if self._shutting_down:
            return
        self._shutting_down = True
        self._monitor_stop.set()

        helper = self.helper
        if helper and self._is_helper_running():
            try:
                self._send_command("shutdown", timeout=5.0)
                try:
                    helper.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    helper.terminate()
                    try:
                        helper.wait(timeout=2.0)
                    except subprocess.TimeoutExpired:
                        helper.kill()
                        helper.wait(timeout=2.0)
            except Exception as e:
                logger.exception(f"关闭 mitmproxy helper 失败: {e}")

        self._dispose_helper()

    # ===== 内部实现 =====

    def _next_decode_seq(self) -> int:
        """
        生成 decode_flow_body 请求序号，用于 result 消息与等待线程的配对。
        """
        with self._decode_seq_lock:
            self._decode_seq += 1
            return self._decode_seq

    def _start_monitor(self):
        """
        启动后台监控线程，替代原 QTimer：消费管道队列、检测进程退出。
        """
        self._monitor_thread = threading.Thread(
            target=self._monitor_loop, name="mitm-monitor", daemon=True
        )
        self._monitor_thread.start()

    def _monitor_loop(self):
        while not self._monitor_stop.wait(_MONITOR_INTERVAL):
            try:
                self._drain_helper_stdout()
                self._drain_helper_stderr()
                if self.helper and not self._helper_finished_emitted:
                    exit_code = self.helper.poll()
                    if exit_code is not None:
                        self._helper_finished_emitted = True
                        exit_status = "NormalExit" if exit_code == 0 else "CrashExit"
                        self._on_helper_finished(exit_code, exit_status)
            except Exception as e:
                logger.exception(f"mitmproxy 监控线程异常: {e}")

    def _ensure_helper(self):
        if self._is_helper_running():
            return
        if self.helper:
            self._dispose_helper()

        program, arguments = self._resolve_helper_command()
        popen_kwargs = {
            "args": [program, *arguments],
            "cwd": str(Path(__file__).resolve().parents[2]),
            "stdin": subprocess.PIPE,
            "stdout": subprocess.PIPE,
            "stderr": subprocess.PIPE,
            "text": True,
            "encoding": "utf-8",
            "errors": "replace",
            "bufsize": 1,
        }
        if sys.platform.startswith("win"):
            creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= getattr(subprocess, "STARTF_USESHOWWINDOW", 0)
            startupinfo.wShowWindow = getattr(subprocess, "SW_HIDE", 0)
            popen_kwargs["creationflags"] = creationflags
            popen_kwargs["startupinfo"] = startupinfo

        helper = subprocess.Popen(**popen_kwargs)
        if helper.poll() is not None:
            raise RuntimeError("mitmproxy helper 进程启动失败")

        self.helper = helper
        self.helper_state = "stopped"
        self._stdout_buffer = ""
        self._stderr_buffer = ""
        self._helper_finished_emitted = False
        self._helper_stdout_queue = queue.Queue()
        self._helper_stderr_queue = queue.Queue()
        self._helper_stdout_thread = _PipeReaderThread(
            helper.stdout, self._helper_stdout_queue, "mitmproxy-helper-stdout"
        )
        self._helper_stderr_thread = _PipeReaderThread(
            helper.stderr, self._helper_stderr_queue, "mitmproxy-helper-stderr"
        )
        self._helper_stdout_thread.start()
        self._helper_stderr_thread.start()

    def _dispose_helper(self):
        stdout_thread = self._helper_stdout_thread
        stderr_thread = self._helper_stderr_thread
        if self.helper:
            for stream_name in ("stdin", "stdout", "stderr"):
                stream = getattr(self.helper, stream_name, None)
                if stream is None:
                    continue
                try:
                    stream.close()
                except Exception:
                    pass

        self.helper = None
        self.helper_state = "stopped"
        self._stdout_buffer = ""
        self._stderr_buffer = ""
        self._helper_finished_emitted = False
        for thread in (stdout_thread, stderr_thread):
            if thread and thread.is_alive():
                thread.join(timeout=2.0)
        self._helper_stdout_queue = queue.Queue()
        self._helper_stderr_queue = queue.Queue()
        self._helper_stdout_thread = None
        self._helper_stderr_thread = None

    def _is_helper_running(self) -> bool:
        return bool(self.helper and self.helper.poll() is None)

    def _is_proxy_active(self) -> bool:
        """
        代理是否处于活动状态（启动中/运行中/停止中），与旧 Qt 版语义一致；
        保存配置时据此决定是重启应用敏感变更还是热更新配置。
        """
        return self.helper_state in {"starting", "running", "stopping"}

    def _request_proxy_stop(self):
        if self.helper_state not in {"starting", "running", "stopping"}:
            self.helper_state = "stopped"
            self._push_state()
            return
        self.helper_state = "stopping"
        self._send_command("stop", timeout=10.0)
        self._push_state()
        # 停止超时兜底：15 秒后仍处于 stopping 则强制结束进程。
        threading.Timer(15.0, self._force_stop_if_needed).start()

    def _force_stop_if_needed(self):
        if self._shutting_down or self.helper_state != "stopping":
            return
        if not self._is_helper_running():
            return
        logger.warning("mitmproxy 停止超时，强制结束 helper 进程")
        try:
            self.helper.terminate()
            try:
                self.helper.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                self.helper.kill()
                self.helper.wait(timeout=2.0)
        except Exception as e:
            logger.exception(f"强制结束 mitmproxy helper 失败: {e}")

    def _resolve_helper_command(self) -> tuple[str, list[str]]:
        if getattr(sys, "frozen", False):
            executable_dir = Path(sys.executable).resolve().parent
            for name in ("QTRClientNewMitmHelper.exe", "QTRMitmHelper.exe"):
                candidate = executable_dir / name
                if candidate.exists():
                    return str(candidate), []
            return str(sys.executable), ["--mitm-helper"]

        helper_main = Path(__file__).resolve().parents[2] / "mitm_helper_main.py"
        return str(Path(sys.executable)), ["-Xfrozen_modules=off", "-u", str(helper_main)]

    def _send_command(self, cmd: str, timeout: float = 5.0, **payload):
        del timeout  # 行协议为阻塞写，保留参数兼容原调用形态
        if not self.helper:
            raise RuntimeError("mitmproxy helper 未启动")
        message = json.dumps({"cmd": cmd, **payload}, ensure_ascii=False) + "\n"
        stdin = self.helper.stdin
        if stdin is None:
            raise RuntimeError(f"发送命令失败: {cmd}")
        try:
            stdin.write(message)
            stdin.flush()
        except Exception as e:
            raise RuntimeError(f"发送命令失败: {cmd}: {e}") from e

    def _drain_helper_stdout(self):
        while True:
            try:
                line = self._helper_stdout_queue.get_nowait()
            except queue.Empty:
                break
            self._stdout_buffer += line

        while "\n" in self._stdout_buffer:
            line, self._stdout_buffer = self._stdout_buffer.split("\n", 1)
            line = line.strip()
            if not line:
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                logger.warning(f"helper stdout 非协议消息: {line[:200]}")
                continue
            self._handle_helper_message(message)

    def _drain_helper_stderr(self):
        while True:
            try:
                line = self._helper_stderr_queue.get_nowait()
            except queue.Empty:
                break
            self._stderr_buffer += line

        while "\n" in self._stderr_buffer:
            line, self._stderr_buffer = self._stderr_buffer.split("\n", 1)
            line = line.strip()
            if line:
                logger.warning(f"mitmproxy helper: {line[:300]}")

    # ===== flow 事件批量推送 =====

    _FLOW_BATCH_WINDOW = 0.05  # 批量推送窗口（秒）：同窗口内的 flow 事件合并为一次 evaluate_js

    def _queue_flow_event(self, event: str, item: dict):
        """
        flow 事件攒批：加入待推列表，窗口计时器到点后一次性推送。
        同一 flow 的多次 update 在前端 Bus 处理语义下天然正确（后到覆盖），
        批量下发不改变最终状态，只减少 UI 线程被打断的次数。
        :param event: 事件名（flow_new / flow_update）
        :param item: 归一化后的流量字典
        """
        flush_needed = False
        with self._flow_batch_lock:
            self._flow_batch.append({"event": event, "item": item})
            if self._flow_batch_timer is None:
                flush_needed = True
        if flush_needed:
            timer = threading.Timer(self._FLOW_BATCH_WINDOW, self._flush_flow_batch)
            timer.daemon = True
            with self._flow_batch_lock:
                # 并发下可能已有别的线程先建了计时器，以锁内二次检查为准
                if self._flow_batch_timer is None:
                    self._flow_batch_timer = timer
                    timer.start()
                    return
            timer.cancel()

    def _flush_flow_batch(self):
        """推送攒批窗口内积累的 flow 事件（每条事件仍独立推给前端 Bus，但共享一次 evaluate_js）。"""
        with self._flow_batch_lock:
            batch = self._flow_batch
            self._flow_batch = []
            self._flow_batch_timer = None
        if not batch:
            return
        try:
            event_bus.push("mitm_flow_batch", {"items": batch})
        except Exception as e:
            logger.warning(f"flow 批量事件推送失败: {e}")

    def _handle_helper_message(self, message: dict):
        msg_type = message.get("type")

        if msg_type == "ready":
            return

        if msg_type == "state":
            self.web_url = str(message.get("web_url") or "")
            self.helper_state = message.get("state", "stopped")
            self._push_state()
            if (
                self.helper_state == "stopped"
                and self._restart_after_stop
                and not self._shutting_down
            ):
                restart_reason = self._restart_reason
                self._restart_after_stop = False
                self._restart_reason = ""
                if restart_reason:
                    logger.info(f"mitmproxy 已停止，开始重新启动以应用配置：{restart_reason}")
                threading.Thread(target=self.start, name="mitm-restart", daemon=True).start()
            return

        if msg_type in ("flow_new", "flow_update"):
            self._queue_flow_event(msg_type, self._normalize_flow(message.get("item") or {}))
            return

        if msg_type == "result":
            # 行协议请求-响应配对（decode_flow_body/replay_flow/replay_file/save_flow_as_mock/export_flow）：
            # 唤醒对应等待线程后不走通用分支
            request_seq = message.get("request_seq")
            if message.get("cmd") in {"decode_flow_body", "replay_flow", "replay_file", "save_flow_as_mock", "export_flow"} and request_seq is not None:
                with self._decode_waiters_lock:
                    waiter = self._decode_waiters.get(request_seq)
                if waiter is not None:
                    self._decode_results[request_seq] = message
                    waiter.set()
                return

            if not message.get("ok", False):
                logger.warning(
                    f"helper 命令失败 cmd={message.get('cmd')}: {message.get('message')}"
                )
                if message.get("cmd") in {"start", "stop"}:
                    self.helper_state = "stopped"
                    self._push_state()
            elif message.get("cmd") == "continue_flow":
                logger.info(message.get("message", "断点已放行"))
            return

        if msg_type == "error":
            logger.error(message.get("message", "mitmproxy helper 发生未知错误"))
            if self.helper_state == "starting":
                self.helper_state = "stopped"
                self._push_state()

    def _normalize_flow(self, payload: dict) -> dict:
        """
        归一化流量数据：时间转字符串，供前端直接渲染表格与详情。
        """
        item = dict(payload)
        raw_time = item.get("time")
        try:
            parsed = datetime.fromisoformat(raw_time) if raw_time else datetime.now()
        except (TypeError, ValueError):
            parsed = datetime.now()
        item["time"] = parsed.strftime("%H:%M:%S.%f")[:-3]
        item["time_full"] = parsed.strftime("%Y-%m-%d %H:%M:%S")
        return item

    def _on_helper_finished(self, exit_code: int, exit_status: str):
        if not self._shutting_down:
            logger.warning(
                f"mitmproxy helper 已退出 exit_code={exit_code}, exit_status={exit_status}"
            )
        self._drain_helper_stdout()
        self._drain_helper_stderr()
        self.helper_state = "stopped"
        self._push_state()
        self._dispose_helper()

    def _push_state(self):
        event_bus.push(
            "mitm_state",
            {"state": self.helper_state, "web_url": self.web_url},
        )

    # ===== 证书状态 =====

    def _refresh_cert_status_async(self):
        cert_path = str(resolve_mitmproxy_cert_path(self.config))
        event_bus.push(
            "mitm_cert_status",
            {"message": "正在检查 mitmproxy CA...", "trusted": False, "can_install": False, "cert_path": cert_path},
        )

        thread = self._cert_thread
        if thread and thread.is_alive():
            self._cert_refresh_pending = True
            return

        self._cert_refresh_pending = False
        self._cert_thread = threading.Thread(
            target=self._cert_status_worker,
            args=(self.config.model_copy(deep=True),),
            name="mitm-cert-status",
            daemon=True,
        )
        self._cert_thread.start()
        # 超时兜底：超时后若检查线程仍在运行，推送“状态未确认”。
        threading.Timer(
            _CERT_CHECK_TIMEOUT,
            self._cert_status_timeout,
            args=(cert_path,),
        ).start()

    def _cert_status_worker(self, config):
        try:
            trusted, can_install, cert_path, message = describe_windows_cert_status(config)
        except Exception as e:
            cert_path = str(resolve_mitmproxy_cert_path(config))
            trusted, can_install, message = False, False, f"检查 mitmproxy 证书状态失败: {e}"
        self._cert_thread = None
        event_bus.push(
            "mitm_cert_status",
            {"trusted": trusted, "can_install": can_install, "cert_path": cert_path, "message": message},
        )
        if self._cert_refresh_pending:
            self._cert_refresh_pending = False
            self._refresh_cert_status_async()

    def _cert_status_timeout(self, cert_path: str):
        thread = self._cert_thread
        if thread is None or not thread.is_alive():
            return
        logger.warning("mitmproxy 证书状态检查超时")
        event_bus.push(
            "mitm_cert_status",
            {
                "message": "检查 mitmproxy CA 超时，状态暂未确认，可继续使用或稍后重试。",
                "trusted": False,
                "can_install": Path(cert_path).exists(),
                "cert_path": cert_path,
            },
        )

    # ===== 结果包装 =====

    @staticmethod
    def _ok(**data) -> dict:
        return {"ok": True, "message": "", **data}

    @staticmethod
    def _fail(message: str) -> dict:
        return {"ok": False, "message": message}
