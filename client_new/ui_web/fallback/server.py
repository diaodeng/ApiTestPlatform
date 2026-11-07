"""浏览器回退模式的本地 HTTP 服务。

标准库 http.server 实现，承担三件事：
1. 静态资源托管：服务 ui_web/static 前端 SPA（index.html 注入垫片脚本）；
2. Bridge 分发：POST /bridge/<命名空间>/<方法> 反射调用 Bridge 公开方法，
   与 pywebview js_api 同一套后端对象，业务逻辑零复制；
3. 事件推送：GET /bridge/events 为 SSE 长连接，作为 event_bus 在回退模式下的
   事件出口（替代 evaluate_js）。

安全边界：只绑定 127.0.0.1；Bridge 方法走白名单命名空间 + 白名单顶层方法；
静态资源解析后校验必须位于静态目录内，防目录穿越。
"""

import json
import mimetypes
import queue
import select
import socket
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from loguru import logger

from ui_web.fallback.shim import SHIM_JS

# Bridge 允许被 HTTP 调用的子 API 命名空间（与 Bridge 子 API 聚合一致）
_ALLOWED_NAMESPACES = frozenset({"app", "agent", "pos", "sqlite", "mitm", "log", "about"})
# Bridge 允许被 HTTP 调用的顶层透传方法
_ALLOWED_TOP_METHODS = frozenset({"resolve_dialog", "choose_file", "choose_dir", "quit_app"})

# SSE 心跳间隔（秒）：空闲期发注释帧保活，防止代理/浏览器掐断连接
_SSE_HEARTBEAT_SECONDS = 15

# 页面全部断开后的退出宽限期（秒）：窗口关闭/页面刷新都会短暂断连，
# 宽限期内重连（如页面刷新）不退出，超过则视为用户已关闭窗口
_LIFECYCLE_GRACE_SECONDS = 10

# index.html 垫片注入点：<head> 后插入，保证先于所有业务脚本执行
_SHIM_TAG = '<script src="/bridge/shim.js"></script>'


class _SseHub:
    """
    SSE 订阅中心：event_bus 的回退事件出口。

    每个前端页面（EventSource 连接）持有一个队列；任意线程调用 broadcast
    投递事件帧，SSE 写线程阻塞取帧输出。断连时写失败自动移除订阅。
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._subscribers: list[queue.Queue] = []
        # 活跃连接数与"至少连接过一次"标记：供生命周期监视判断"页面已全部关闭"
        self._connections = 0
        self._ever_connected = False

    def subscribe(self) -> queue.Queue:
        """注册一个 SSE 订阅队列（每个 EventSource 连接一个）。"""
        q: queue.Queue = queue.Queue(maxsize=256)
        with self._lock:
            self._subscribers.append(q)
            self._connections += 1
            self._ever_connected = True
        return q

    def unsubscribe(self, q: queue.Queue) -> None:
        with self._lock:
            if q in self._subscribers:
                self._subscribers.remove(q)
                self._connections -= 1

    @property
    def connections(self) -> int:
        with self._lock:
            return self._connections

    @property
    def ever_connected(self) -> bool:
        with self._lock:
            return self._ever_connected

    def broadcast(self, frame: str) -> None:
        """
        向所有订阅者投递一帧 SSE 数据（已格式化，如 "data: {...}\\n\\n"）。

        队列满时丢弃该订阅者的本帧（前端断连的僵尸队列），不阻塞事件源线程。
        """
        with self._lock:
            subscribers = list(self._subscribers)
        for q in subscribers:
            try:
                q.put_nowait(frame)
            except queue.Full:
                logger.warning("SSE 订阅队列已满，丢弃一帧事件（疑似僵尸连接）")


class FallbackHttpServer:
    """
    回退渲染模式的本地 HTTP 服务封装。

    用法（见 ui_web/app.py 的 _run_fallback_app）：
        server = FallbackHttpServer(static_dir, bridge)
        port = server.start()          # 非阻塞，返回实际端口
        event_bus.bind_fallback(server)  # 事件出口切换到 SSE
        server.serve_forever()          # 主线程阻塞直到 shutdown 被调用
    """

    def __init__(self, static_dir: Path, bridge, lifecycle_grace_seconds: int = _LIFECYCLE_GRACE_SECONDS):
        """
        :param static_dir: 前端静态资源目录（ui_web/app.get_static_dir 的结果）
        :param bridge: ui_web.api.bridge.Bridge 实例（与 pywebview js_api 共用）
        :param lifecycle_grace_seconds: 页面全部断开后的退出宽限期（测试可调小）
        """
        self._static_dir = static_dir.resolve()
        self._bridge = bridge
        self._hub = _SseHub()
        self._server: ThreadingHTTPServer | None = None
        self._port = 0
        self._lifecycle_grace = lifecycle_grace_seconds
        self._on_last_client_closed = None
        # 停止信号：serve_forever() 阻塞等它，shutdown() 置位。
        # 注意 serve_forever 循环只在 start() 的线程里跑一份，本包装方法绝不能
        # 再调 server.serve_forever()（同一 BaseServer 跑两个循环会导致 shutdown
        # 只能停掉其中一个，另一个永久 select 已关闭的 socket）。
        self._stop_event = threading.Event()

    # ===== 生命周期 =====

    def set_lifecycle_callback(self, callback) -> None:
        """
        设置"页面全部关闭"回调（应用退出清理），由生命周期监视线程触发。

        背景：Edge/Chrome 启动器进程会把工作移交浏览器进程树后立刻退出，
        无法用 proc.wait() 监视窗口关闭；改用 SSE 连接数判断——前端页面关闭
        后 EventSource 断开，连接数归零且超过宽限期即视为窗口已关闭。

        :param callback: 无参回调，在监视线程中调用
        """
        self._on_last_client_closed = callback

    def start(self) -> int:
        """
        启动 HTTP 服务（非阻塞），同时启动页面生命周期监视线程。

        :return: 实际监听端口（0 表示启动失败）
        """
        try:
            server = ThreadingHTTPServer(("127.0.0.1", 0), self._make_handler())
            server.daemon_threads = True
        except Exception as e:
            logger.exception(f"回退 HTTP 服务启动失败: {e}")
            return 0
        self._server = server
        self._port = server.server_address[1]
        thread = threading.Thread(target=server.serve_forever, name="fallback-http", daemon=True)
        thread.start()
        threading.Thread(target=self._monitor_lifecycle, name="fallback-lifecycle", daemon=True).start()
        logger.info(f"回退 HTTP 服务已启动: http://127.0.0.1:{self._port}")
        return self._port

    def serve_forever(self) -> None:
        """阻塞当前线程直到 shutdown 被调用（内部循环已由 start 线程运行）。"""
        self._stop_event.wait()
        self._hub.broadcast("event: shutdown\ndata: {}\n\n")

    def _monitor_lifecycle(self) -> None:
        """
        页面生命周期监视线程：前端页面全部断开且超过宽限期时触发退出回调。

        监视从"至少有一个页面连接过"开始（避免浏览器尚未打开页面时误退）；
        宽限期内重连（页面刷新）会重置计时，不触发退出。
        """
        zero_since: float | None = None
        while self._server is not None:
            time.sleep(1)
            if not self._hub.ever_connected:
                continue
            if self._hub.connections > 0:
                zero_since = None
                continue
            if zero_since is None:
                zero_since = time.time()
                continue
            if time.time() - zero_since >= self._lifecycle_grace:
                logger.info("前端页面已全部关闭，触发应用退出")
                callback = self._on_last_client_closed
                if callback is not None:
                    callback()
                return

    def shutdown(self) -> None:
        """
        停止 HTTP 服务（可在任意线程调用）。

        顺序：先等内部循环退出（shutdown 阻塞语义），再关 listening socket；
        最后置位停止事件放行 serve_forever() 的调用方线程。
        """
        if self._server is not None:
            try:
                self._server.shutdown()
                self._server.server_close()
            except Exception as e:
                logger.warning(f"回退 HTTP 服务关闭异常: {e}")
            self._server = None
        self._stop_event.set()

    @property
    def url(self) -> str:
        """服务访问地址（start 成功后有效）。"""
        return f"http://127.0.0.1:{self._port}"

    # ===== event_bus 回退事件出口（sink 协议：push_json） =====

    def push_json(self, event: str, payload_json: str) -> None:
        """
        接收 event_bus 转发的事件帧（payload 已序列化为 JSON）。

        :param event: 事件名（前端 __qtrDispatch 的第一个参数）
        :param payload_json: 已序列化的 payload JSON 字符串
        """
        try:
            payload = json.loads(payload_json)
        except Exception as e:
            logger.warning(f"回退事件帧 payload 反序列化失败 event={event}: {e}")
            return
        frame_data = json.dumps({"event": event, "payload": payload}, ensure_ascii=False)
        # 纯 data 帧：EventSource 默认派发到 onmessage（与垫片约定一致）
        self._hub.broadcast(f"data: {frame_data}\n\n")

    # ===== 请求处理 =====

    def _make_handler(self):
        """构造绑定本实例状态的 RequestHandler 类（闭包携带 static_dir/bridge/hub）。"""
        static_dir = self._static_dir
        bridge = self._bridge
        hub = self._hub

        class _Handler(BaseHTTPRequestHandler):
            # 静态资源缓存策略：开发迭代友好，打包态体积小无所谓
            protocol_version = "HTTP/1.1"
            server_version = "QTRClientFallback"

            def log_message(self, fmt, *args):
                # 屏蔽 BaseHTTPRequestHandler 默认的 stderr 访问日志，统一走 loguru
                logger.debug(f"[fallback-http] {self.address_string()} {fmt % args}")

            # ---- GET ----

            def do_GET(self):
                path = self.path.split("?", 1)[0].split("#", 1)[0]
                if path == "/bridge/events":
                    self._handle_sse()
                elif path == "/bridge/shim.js":
                    self._send_bytes(SHIM_JS.encode("utf-8"), "text/javascript; charset=utf-8")
                else:
                    self._handle_static(path)

            def _handle_sse(self):
                """
                SSE 长连接：注册队列后持续输出事件帧，断连自动清理。

                断连探测：客户端关闭页面后服务端写操作未必立刻失败，这里每秒
                用 MSG_PEEK 探测一次对端（客户端不会上报数据，读到 EOF 即断连），
                保证"关窗即感知"，生命周期监视的宽限期才有意义。
                """
                q = hub.subscribe()
                try:
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream; charset=utf-8")
                    self.send_header("Cache-Control", "no-cache")
                    self.send_header("Connection", "keep-alive")
                    self.end_headers()
                    idle = 0
                    while True:
                        frame = None
                        try:
                            frame = q.get(timeout=1)
                        except queue.Empty:
                            idle += 1
                            if idle >= _SSE_HEARTBEAT_SECONDS:
                                frame = ": ping\n\n"  # 空闲心跳
                                idle = 0
                        readable, _, _ = select.select([self.connection], [], [], 0)
                        if readable:
                            try:
                                if not self.connection.recv(1, socket.MSG_PEEK):
                                    break  # 对端已关闭连接
                            except (ConnectionError, OSError):
                                break
                        if frame is not None:
                            self.wfile.write(frame.encode("utf-8"))
                            self.wfile.flush()
                except (ConnectionError, BrokenPipeError, OSError, TimeoutError):
                    pass  # 前端关闭页面/断连，正常现象
                finally:
                    hub.unsubscribe(q)
                    self.close_connection = True

            def _handle_static(self, path: str):
                """静态资源输出；/ 与 /index.html 注入垫片脚本。"""
                if path in ("", "/"):
                    path = "/index.html"
                target = (static_dir / path.lstrip("/\\")).resolve()
                # 目录穿越防护：解析后必须仍位于静态目录内
                if not str(target).startswith(str(static_dir)):
                    self._send_bytes(b"forbidden", "text/plain; charset=utf-8", status=403)
                    return
                if not target.is_file():
                    self._send_bytes(b"not found", "text/plain; charset=utf-8", status=404)
                    return
                data = target.read_bytes()
                if target.name == "index.html":
                    data = data.replace(b"<head>", b"<head>" + _SHIM_TAG.encode("ascii"), 1)
                content_type = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
                if content_type.startswith("text/") or content_type in ("application/javascript", "application/json"):
                    content_type += "; charset=utf-8"
                self._send_bytes(data, content_type)

            # ---- POST ----

            def do_POST(self):
                path = self.path.split("?", 1)[0]
                if not path.startswith("/bridge/"):
                    self._send_bytes(b"not found", "text/plain; charset=utf-8", status=404)
                    return
                try:
                    length = int(self.headers.get("Content-Length") or 0)
                    body = json.loads(self.rfile.read(length) or b"{}")
                except Exception as e:
                    self._send_result({"ok": False, "message": f"请求体解析失败: {e}"})
                    return
                segments = [seg for seg in path[len("/bridge/"):].split("/") if seg]
                args = body.get("args") or []
                result = _dispatch_bridge(bridge, segments, args)
                self._send_result(result)

            def _send_result(self, result: dict):
                """Bridge 调用结果统一 200 + JSON（业务失败用 ok:false 表达，与 js_api 语义对齐）。"""
                self._send_bytes(
                    json.dumps(result, ensure_ascii=False, default=str).encode("utf-8"),
                    "application/json; charset=utf-8",
                )

            def _send_bytes(self, data: bytes, content_type: str, status: int = 200):
                try:
                    self.send_response(status)
                    self.send_header("Content-Type", content_type)
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                except (ConnectionError, BrokenPipeError):
                    pass

        return _Handler


def _dispatch_bridge(bridge, segments: list[str], args: list) -> dict:
    """
    反射调用 Bridge 公开方法（白名单校验），异常统一转 {"ok": False}。

    支持两种路径形态（与前端 rawCall 的两级形态对齐）：
    - /bridge/<顶层方法>，如 /bridge/resolve_dialog；
    - /bridge/<命名空间>/<方法名>，如 /bridge/app/get_bootstrap。

    :param segments: 去掉 /bridge/ 前缀后的路径段
    :param args: 前端传来的位置参数列表（pywebview js_api 同为位置传参）
    :return: 方法返回值（非 dict 时包装为 {"ok": True, "value": ...}）
    """
    try:
        if not segments or len(segments) > 2:
            return {"ok": False, "message": f"非法的 Bridge 调用路径: {'/'.join(segments)}"}
        target = getattr(bridge, segments[0], None)
        if target is None:
            return {"ok": False, "message": f"后端接口不存在: {segments[0]}"}
        if len(segments) == 1:
            # 顶层透传方法（resolve_dialog 等）
            if segments[0] not in _ALLOWED_TOP_METHODS or not callable(target):
                return {"ok": False, "message": f"接口不允许调用: {segments[0]}"}
            result = target(*args)
        else:
            # 命名空间子 API 方法
            if segments[0] not in _ALLOWED_NAMESPACES or callable(target):
                return {"ok": False, "message": f"接口不允许调用: {segments[0]}"}
            method = getattr(target, segments[1], None)
            if not callable(method):
                return {"ok": False, "message": f"后端接口不存在: {'.'.join(segments)}"}
            result = method(*args)
        if isinstance(result, dict):
            return result
        return {"ok": True, "value": result}
    except Exception as e:
        logger.exception(f"回退模式 Bridge 调用异常: {'/'.join(segments)}")
        return {"ok": False, "message": str(e)}
