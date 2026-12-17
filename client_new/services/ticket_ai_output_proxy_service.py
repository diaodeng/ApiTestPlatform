"""Codex responses 专用任务级本地窄代理，不读取或修改 CLI 配置。"""
from __future__ import annotations

import asyncio
import gzip
import json
import secrets
import socket
import threading
import zlib
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from queue import Empty, Full, Queue
from typing import Any
from urllib.parse import urlsplit

import httpx
from loguru import logger


_HOP_HEADERS = {
    "connection", "keep-alive", "proxy-authenticate", "proxy-authorization", "te",
    "trailer", "transfer-encoding", "upgrade", "content-length", "host",
}
_MAX_BODY_BYTES = 64 * 1024 * 1024


def _forward_headers(headers: list[tuple[str, str]], *, changed_body: bool = False) -> list[tuple[str, str]]:
    """删除逐跳头及 Connection 指定字段；改写请求后同步删除旧编码和摘要。"""
    excluded = set(_HOP_HEADERS)
    for name, value in headers:
        if name.lower() == "connection":
            excluded.update(part.strip().lower() for part in value.split(","))
    if changed_body:
        excluded.update({"content-encoding", "content-md5", "digest"})
    return [(name, value) for name, value in headers if name.lower() not in excluded]


class TicketAiOutputProxyError(RuntimeError):
    """输出上限代理错误；消息只包含安全的静态描述。"""

    code = "AI_OUTPUT_LIMIT_PROXY_ERROR"

    def __init__(self, message: str = "Codex responses 代理失败"):
        """提供稳定业务错误码，消息不承载 URL、凭证或上游正文。"""
        super().__init__(message)


class _ProxyHTTPServer(ThreadingHTTPServer):
    """固定绑定 loopback；处理线程不阻止任务关闭。"""

    daemon_threads = True
    block_on_close = False
    allow_reuse_address = False

    def __init__(self, service: "TicketAiOutputProxyService"):
        """让操作系统分配任务独享端口。"""
        self.service = service
        super().__init__(("127.0.0.1", 0), _ProxyRequestHandler)

    def handle_error(self, request: Any, client_address: Any) -> None:
        """仅记固定错误，避免标准库 traceback 暴露请求上下文。"""
        self.service.record_failure("代理本地连接处理失败")


class _ProxyRequestHandler(BaseHTTPRequestHandler):
    """处理白名单端点；每个响应主动关闭连接，避免关闭时遗留 keep-alive。"""

    protocol_version = "HTTP/1.1"

    def setup(self) -> None:
        """登记活动连接，以便任务取消时打断本地慢请求。"""
        super().setup()
        self.connection.settimeout(30.0)
        self.service = self.server.service
        with self.service._state_lock:
            self.service._connections.add(self.connection)

    def finish(self) -> None:
        """清理连接登记；关闭竞争导致的断管无需输出堆栈。"""
        try:
            super().finish()
        except OSError:
            pass
        finally:
            with self.service._state_lock:
                self.service._connections.discard(self.connection)

    def log_message(self, format: str, *args: Any) -> None:
        """禁用包含随机 path secret 的标准库访问日志。"""

    def do_POST(self) -> None:
        """仅接受 responses JSON，完整保留其他业务字段。"""
        with self.service._state_lock:
            self.service.handled_requests += 1
        if not self._allowed_route("responses"):
            self._send_error(404, b"Not Found")
            return
        content_type = self.headers.get("Content-Type", "").split(";", 1)[0].strip().lower()
        if content_type != "application/json":
            self._send_error(415, b"JSON Required")
            return
        try:
            body = self._read_body()
            encoding = self.headers.get("Content-Encoding", "identity").strip().lower()
            if encoding == "gzip":
                body = gzip.decompress(body)
            elif encoding == "deflate":
                body = zlib.decompress(body)
            elif encoding not in {"", "identity"}:
                self._send_error(415, b"Unsupported Content Encoding")
                return
            if len(body) > _MAX_BODY_BYTES:
                self._send_error(413, b"Request Too Large")
                return
            payload = json.loads(body)
            if not isinstance(payload, dict):
                raise ValueError
            payload["max_output_tokens"] = self.service.max_output_tokens
            body = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode("utf-8")
        except (ValueError, UnicodeError, OSError, EOFError, zlib.error):
            self._send_error(400, b"Invalid JSON Request")
            return
        self._proxy("POST", "/responses", body)

    def do_GET(self) -> None:
        """只允许同一固定上游的 models 列表，不提供任意 URL 转发。"""
        with self.service._state_lock:
            self.service.handled_requests += 1
        if not self._allowed_route("models"):
            self._send_error(404, b"Not Found")
            return
        self._proxy("GET", "/models", None)

    def _allowed_route(self, route: str) -> bool:
        """精确匹配 secret 路径，不解码或归一化客户端路径。"""
        path = self.path.split("?", 1)[0]
        expected = f"/{self.service._secret}/{route}"
        return secrets.compare_digest(path.encode("utf-8"), expected.encode("ascii"))

    def _read_body(self) -> bytes:
        """读取有限长或 chunked 请求，拒绝冲突 framing 及超大请求。"""
        lengths = self.headers.get_all("Content-Length", [])
        transfer = self.headers.get("Transfer-Encoding", "").lower()
        if transfer:
            if transfer != "chunked" or lengths:
                raise ValueError
            chunks = bytearray()
            while True:
                line = self.rfile.readline(128)
                if not line.endswith(b"\r\n"):
                    raise ValueError
                size = int(line.split(b";", 1)[0].strip(), 16)
                if size < 0 or len(chunks) + size > _MAX_BODY_BYTES:
                    raise ValueError
                if size == 0:
                    # 不使用 trailers，且限制逐行读取长度。
                    while True:
                        trailer = self.rfile.readline(8193)
                        if trailer == b"\r\n":
                            return bytes(chunks)
                        if not trailer or len(trailer) > 8192:
                            raise ValueError
                chunk = self.rfile.read(size)
                if len(chunk) != size or self.rfile.read(2) != b"\r\n":
                    raise ValueError
                chunks.extend(chunk)
        if len(lengths) != 1:
            raise ValueError
        size = int(lengths[0])
        if size < 0 or size > _MAX_BODY_BYTES:
            raise ValueError
        body = self.rfile.read(size)
        if len(body) != size:
            raise ValueError
        return body

    def _proxy(self, method: str, route: str, body: bytes | None) -> None:
        """桥接同步本地 HTTP 处理和可取消的异步上游流。"""
        self.close_connection = True
        service = self.service
        headers = _forward_headers(list(self.headers.items()), changed_body=body is not None)
        target = f"{service._upstream_base_url}{route}"
        if "?" in self.path:
            target += "?" + self.path.split("?", 1)[1]
        output: Queue[tuple[str, Any]] = Queue(maxsize=8)
        with service._state_lock:
            if service._closing.is_set() or service._loop is None:
                self._send_error(503, b"Proxy Closed")
                return
            future = asyncio.run_coroutine_threadsafe(service.stream_upstream(method, target, headers, body, output), service._loop)
        sent_headers = False
        try:
            while not service._closing.is_set():
                try:
                    kind, value = output.get(timeout=0.1)
                except Empty:
                    if future.done():
                        break
                    continue
                if kind == "headers":
                    status, response_headers = value
                    self.send_response(status)
                    for name, header_value in _forward_headers(response_headers):
                        self.send_header(name, header_value)
                    self.send_header("Transfer-Encoding", "chunked")
                    self.end_headers()
                    self.wfile.flush()
                    sent_headers = True
                elif kind == "chunk":
                    if value:
                        self.wfile.write(f"{len(value):X}\r\n".encode("ascii") + value + b"\r\n")
                        self.wfile.flush()
                elif kind == "error":
                    if not sent_headers:
                        self._send_error(502, b"Upstream Request Failed")
                    # 已开始的 SSE 中断不得伪造成完整的成功响应。
                    return
                elif kind == "done":
                    if sent_headers:
                        self.wfile.write(b"0\r\n\r\n")
                        self.wfile.flush()
                    return
        except OSError:
            pass
        finally:
            future.cancel()

    def _send_error(self, status: int, body: bytes) -> None:
        """发送固定脱敏错误，不回显路径、请求或上游异常。"""
        self.close_connection = True
        try:
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Connection", "close")
            self.end_headers()
            self.wfile.write(body)
        except OSError:
            pass


class TicketAiOutputProxyService:
    """任务内 start/close（或 with）管理的代理，首轮与 resume 共用同一实例。

    ``base_url`` 是可直接用于 Codex provider 的完整本地 base。
    ``raise_if_failed()`` 交回后台传输错误；上游业务 HTTP 状态按原码转发。
    """

    def __init__(self, upstream_base_url: str, max_output_tokens: int):
        """验证显式上游和严格正整数，不允许缺失上游时回退直连。"""
        upstream = str(upstream_base_url or "").strip().rstrip("/")
        try:
            parsed = urlsplit(upstream)
            valid = (
                parsed.scheme in {"http", "https"} and bool(parsed.hostname)
                and parsed.username is None and parsed.password is None
                and not parsed.query and not parsed.fragment
                and not any(ord(char) < 32 or ord(char) == 127 for char in upstream)
            )
            parsed.port
        except ValueError:
            valid = False
        if not valid:
            raise TicketAiOutputProxyError("代理上游地址无效")
        if type(max_output_tokens) is not int or max_output_tokens <= 0:
            raise TicketAiOutputProxyError("输出 token 上限必须为正整数")
        self._upstream_base_url = upstream
        self.max_output_tokens = max_output_tokens
        self._secret = secrets.token_urlsafe(32)
        self._server: _ProxyHTTPServer | None = None
        self._server_thread: threading.Thread | None = None
        self._loop: asyncio.AbstractEventLoop | None = None
        self._loop_thread: threading.Thread | None = None
        self._client: httpx.AsyncClient | None = None
        self._active: set[asyncio.Task[Any]] = set()
        self._connections: set[socket.socket] = set()
        self._error: TicketAiOutputProxyError | None = None
        self._state_lock = threading.RLock()
        self._closing = threading.Event()
        self.base_url = ""
        # 已转发的请求数（含注入成功与透传）；close 时交由日志输出，用于确认 codex 确实经过了代理。
        self.handled_requests = 0

    @staticmethod
    def should_enable(provider_type: str, wire_api: str, max_output_tokens: Any) -> bool:
        """仅对 Codex 实际 responses 协议且配置正整数上限启用。"""
        return (
            str(provider_type or "").strip().lower() == "codex"
            and str(wire_api or "").strip().lower() == "responses"
            and type(max_output_tokens) is int
            and max_output_tokens > 0
        )

    @property
    def error(self) -> TicketAiOutputProxyError | None:
        """返回不含 URL、凭证或服务端正文的代理错误。"""
        with self._state_lock:
            return self._error

    def raise_if_failed(self) -> None:
        """将后台上游传输失败作为专用错误交给任务调用方。"""
        if self.error is not None:
            raise self.error

    def start(self) -> "TicketAiOutputProxyService":
        """绑定随机 loopback 端口并启动代理，运行期间重复调用保持幂等。"""
        with self._state_lock:
            if self._closing.is_set():
                raise TicketAiOutputProxyError("已关闭的任务代理不可重新启动")
            if self._server is not None:
                return self
            ready = threading.Event()
            self._loop_thread = threading.Thread(target=self._run_loop, args=(ready,), name="ticket-ai-output-proxy-loop", daemon=True)
            self._loop_thread.start()
            # 初始化线程不获取状态锁，避免启动阶段跨线程互锁。
            if not ready.wait(timeout=10) or self._client is None:
                self.close()
                raise TicketAiOutputProxyError("代理启动失败")
            try:
                self._server = _ProxyHTTPServer(self)
                self.base_url = f"http://127.0.0.1:{self._server.server_address[1]}/{self._secret}"
                self._server_thread = threading.Thread(target=self._server.serve_forever, kwargs={"poll_interval": 0.05}, name="ticket-ai-output-proxy-http", daemon=True)
                self._server_thread.start()
                upstream = urlsplit(self._upstream_base_url)
                if upstream.hostname in {"127.0.0.1", "localhost", "::1"} and upstream.port == self._server.server_address[1]:
                    raise TicketAiOutputProxyError("代理上游不可指向自身")
            except Exception:
                self.close()
                raise TicketAiOutputProxyError("代理启动失败") from None
        logger.info("Codex 输出上限代理已启动：仅 loopback，固定上游，禁用自动重试和重定向")
        return self

    def close(self) -> None:
        """中断活动连接与异步上游任务，最多短暂等待，不等待 HTTP 读超时。"""
        with self._state_lock:
            if self._closing.is_set():
                return
            self._closing.set()
            server, self._server = self._server, None
            connections = tuple(self._connections)
            loop = self._loop
        for connection in connections:
            try:
                connection.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            connection.close()
        if server:
            server.shutdown()
            server.server_close()
        if loop and loop.is_running():
            try:
                future = asyncio.run_coroutine_threadsafe(self._shutdown_upstream(), loop)
                future.result(timeout=1.0)
            except Exception:
                pass
            finally:
                if loop.is_running():
                    loop.call_soon_threadsafe(loop.stop)
        if self._loop_thread:
            self._loop_thread.join(timeout=1.0)
        if self._server_thread:
            self._server_thread.join(timeout=0.2)
        self.base_url = ""
        logger.info("Codex 输出上限代理已关闭：已取消活动上游连接")

    def __enter__(self) -> "TicketAiOutputProxyService":
        """进入任务代理生命周期。"""
        return self.start()

    def __exit__(self, exc_type: Any, exc: Any, traceback: Any) -> None:
        """异常与取消路径同样释放代理。"""
        self.close()

    def record_failure(self, message: str = "Codex responses 上游请求失败") -> None:
        """保存固定错误并输出无凭证日志，禁止传入原始 HTTPX 异常文本。"""
        with self._state_lock:
            if not self._closing.is_set() and self._error is None:
                self._error = TicketAiOutputProxyError(message)
                logger.warning(message)

    def _run_loop(self, ready: threading.Event) -> None:
        """为 HTTPX 建立独立事件循环，供同步任务安全启动与中止。"""
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)
        self._loop = loop
        try:
            self._client = httpx.AsyncClient(
                timeout=httpx.Timeout(connect=10.0, read=None, write=30.0, pool=10.0),
                follow_redirects=False,
                trust_env=False,
                transport=httpx.AsyncHTTPTransport(retries=0),
            )
            ready.set()
            if not self._closing.is_set():
                loop.run_forever()
        except Exception:
            ready.set()
        finally:
            pending = asyncio.all_tasks(loop)
            for task in pending:
                task.cancel()
            if pending:
                loop.run_until_complete(asyncio.gather(*pending, return_exceptions=True))
            if self._client:
                loop.run_until_complete(self._client.aclose())
            loop.close()

    async def _shutdown_upstream(self) -> None:
        """取消包括等待响应头、等待 SSE 下一块在内的所有上游请求。"""
        active = tuple(self._active)
        for task in active:
            task.cancel()
        if active:
            await asyncio.gather(*active, return_exceptions=True)
        if self._client:
            await self._client.aclose()

    async def stream_upstream(
        self,
        method: str,
        url: str,
        headers: list[tuple[str, str]],
        body: bytes | None,
        output: Queue[tuple[str, Any]],
    ) -> None:
        """单次发往已验证固定上游，按 raw 块转发，保留压缩响应的编码边界。"""
        task = asyncio.current_task()
        if task:
            self._active.add(task)
        try:
            assert self._client is not None
            async with self._client.stream(method, url, headers=headers, content=body) as response:
                await self._enqueue(output, ("headers", (response.status_code, list(response.headers.multi_items()))))
                async for chunk in response.aiter_raw():
                    await self._enqueue(output, ("chunk", chunk))
            await self._enqueue(output, ("done", None))
        except asyncio.CancelledError:
            raise
        except Exception:
            self.record_failure()
            await self._enqueue(output, ("error", None))
        finally:
            if task:
                self._active.discard(task)

    async def _enqueue(self, output: Queue[tuple[str, Any]], event: tuple[str, Any]) -> None:
        """通过有界队列施加背压，避免阻塞事件循环并保持关闭可取消。"""
        while not self._closing.is_set():
            try:
                output.put_nowait(event)
                return
            except Full:
                await asyncio.sleep(0.01)
