"""Codex responses 任务级窄代理的独立测试。"""
from __future__ import annotations

import gzip
import json
import os
import shutil
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.ticket_ai_output_proxy_service import (  # noqa: E402
    TicketAiOutputProxyError,
    TicketAiOutputProxyService,
)


class _UpstreamState:
    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.mode = "normal"
        self.started = threading.Event()


class _UpstreamHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    state: _UpstreamState

    def log_message(self, format, *args):
        return

    def do_POST(self):
        size = int(self.headers.get("Content-Length", "0"))
        payload = self.rfile.read(size)
        self.state.requests.append(
            {"method": "POST", "path": self.path, "headers": dict(self.headers), "body": json.loads(payload)}
        )
        self.state.started.set()
        if self.state.mode == "hang":
            time.sleep(10)
            return
        if self.state.mode == "redirect":
            self.send_response(307)
            self.send_header("Location", "http://127.0.0.1:1/should-not-follow")
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        if self.state.mode == "status":
            body = b'{"error":{"message":"rate limited"}}'
            self.send_response(429)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.state.mode == "compressed":
            body = gzip.compress(b'{"compressed":true}')
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Encoding", "gzip")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)
            return
        if self.state.mode == "stream":
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Encoding", "identity")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            self.wfile.write(b"data: first\n\n")
            self.wfile.flush()
            time.sleep(0.25)
            self.wfile.write(b"data: second\n\n")
            self.wfile.flush()
            self.wfile.write(b"data: [DONE]\n\n")
            self.wfile.flush()
            return
        if self.state.mode == "codex":
            response_id = f"resp_{len(self.state.requests)}"
            response = {
                "id": response_id, "object": "response", "created_at": 1,
                "status": "completed", "model": "mock-model", "error": None,
                "output": [{"id": "msg_1", "type": "message", "role": "assistant", "status": "completed",
                            "content": [{"type": "output_text", "text": "MOCK_OK", "annotations": []}]}],
                "usage": {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2},
            }
            events = [
                {"type": "response.created", "response": {**response, "status": "in_progress", "output": []}},
                {"type": "response.output_item.added", "output_index": 0, "item": response["output"][0]},
                {"type": "response.output_text.delta", "item_id": "msg_1", "output_index": 0,
                 "content_index": 0, "delta": "MOCK_OK"},
                {"type": "response.output_item.done", "output_index": 0, "item": response["output"][0]},
                {"type": "response.completed", "response": response},
            ]
            encoded = b"".join(f"event: {event['type']}\ndata: {json.dumps(event)}\n\n".encode() for event in events)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(encoded)))
            self.end_headers()
            self.wfile.write(encoded)
            self.wfile.flush()
            return
        body = b'{"ok":true}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("X-Upstream", "kept")
        self.send_header("Connection", "keep-alive")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        self.state.requests.append({"method": "GET", "path": self.path, "headers": dict(self.headers)})
        body = b'{"data":[]}'
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)


@pytest.fixture

def upstream():
    state = _UpstreamState()
    handler = type("StatefulHandler", (_UpstreamHandler,), {"state": state})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    server.daemon_threads = True
    server.block_on_close = False
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1", state
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=1)


def test_enablement_requires_codex_responses_and_positive_exact_int():
    assert TicketAiOutputProxyService.should_enable("codex", "responses", 100)
    for provider, wire, limit in [
        ("claude", "responses", 100),
        ("codex", "chat", 100),
        ("codex", "responses", 0),
        ("codex", "responses", True),
        ("codex", "responses", "100"),
    ]:
        assert not TicketAiOutputProxyService.should_enable(provider, wire, limit)
    with pytest.raises(TicketAiOutputProxyError):
        TicketAiOutputProxyService("", 100)
    with pytest.raises(TicketAiOutputProxyError):
        TicketAiOutputProxyService("https://upstream.example/v1", True)


def test_responses_body_auth_headers_and_fixed_route(upstream):
    upstream_url, state = upstream
    proxy = TicketAiOutputProxyService(upstream_url, 777).start()
    try:
        with httpx.Client(timeout=3) as client:
            response = client.post(
                f"{proxy.base_url}/responses?trace=1",
                headers={"Authorization": "Bearer secret", "OpenAI-Organization": "org-x", "Connection": "x-private", "X-Private": "drop"},
                json={"model": "m", "max_output_tokens": 5, "stream": True},
            )
            assert response.status_code == 200
            assert response.json() == {"ok": True}
            assert response.headers["x-upstream"] == "kept"
            assert "content-length" not in response.headers
            assert "connection" not in response.headers
            assert "transfer-encoding" in response.headers
            assert "secret" not in response.text
        sent = state.requests[0]
        assert sent["path"] == "/v1/responses?trace=1"
        assert sent["body"]["max_output_tokens"] == 777
        assert sent["body"]["model"] == "m"
        assert sent["headers"]["Authorization"] == "Bearer secret"
        assert {key.lower(): value for key, value in sent["headers"].items()}["openai-organization"] == "org-x"
        assert "X-Private" not in sent["headers"]
    finally:
        proxy.close()


def test_only_responses_and_models_routes_are_forwarded(upstream):
    upstream_url, state = upstream
    proxy = TicketAiOutputProxyService(upstream_url, 50).start()
    try:
        with httpx.Client(timeout=3) as client:
            bad = client.get(f"{proxy.base_url}/arbitrary?url=http://example.org")
            assert bad.status_code == 404
            models = client.get(f"{proxy.base_url}/models", headers={"Authorization": "Bearer key"})
            assert models.status_code == 200
        assert [request["path"] for request in state.requests] == ["/v1/models"]
        assert state.requests[0]["headers"]["Authorization"] == "Bearer key"
    finally:
        proxy.close()


def test_sse_is_delivered_in_chunks_before_upstream_finishes(upstream):
    upstream_url, state = upstream
    state.mode = "stream"
    proxy = TicketAiOutputProxyService(upstream_url, 50).start()
    try:
        with httpx.Client(timeout=3) as client:
            started = time.monotonic()
            with client.stream("POST", f"{proxy.base_url}/responses", json={"stream": True}) as response:
                iterator = response.iter_raw()
                first = next(iterator)
                first_at = time.monotonic()
                assert b"first" in first
                assert first_at - started < 0.2
                second = next(iterator)
                assert b"second" in second
                assert time.monotonic() - first_at >= 0.15
    finally:
        proxy.close()


def test_redirect_status_is_preserved_and_not_followed(upstream):
    upstream_url, state = upstream
    state.mode = "redirect"
    proxy = TicketAiOutputProxyService(upstream_url, 50).start()
    try:
        with httpx.Client(timeout=3) as client:
            response = client.post(f"{proxy.base_url}/responses", json={})
        assert response.status_code == 307
        assert response.headers["location"].endswith("/should-not-follow")
        assert len(state.requests) == 1
    finally:
        proxy.close()


def test_close_cancels_active_upstream_without_waiting_for_read_timeout(upstream):
    upstream_url, state = upstream
    state.mode = "hang"
    proxy = TicketAiOutputProxyService(upstream_url, 50).start()
    result: list[BaseException | int] = []

    def send_request():
        try:
            result.append(httpx.post(f"{proxy.base_url}/responses", json={}, timeout=None).status_code)
        except BaseException as exc:
            result.append(exc)

    request_thread = threading.Thread(target=send_request, daemon=True)
    request_thread.start()
    assert state.started.wait(2)
    started = time.monotonic()
    proxy.close()
    assert time.monotonic() - started < 2
    request_thread.join(timeout=1)
    assert not request_thread.is_alive()


def test_context_manager_closes_listener(upstream):
    upstream_url, _ = upstream
    with TicketAiOutputProxyService(upstream_url, 25) as proxy:
        local_url = proxy.base_url
        assert local_url.startswith("http://127.0.0.1:")
    assert proxy.base_url == ""
    with pytest.raises(httpx.RequestError):
        httpx.get(f"{local_url}/models", timeout=0.2)


def test_real_codex_first_turn_and_resume_with_local_mock_only(upstream, tmp_path):
    """真实 CLI 双轮均访问本地 Mock；缺少 CLI 时明确跳过，不使用用户配置或真实模型。"""
    codex = shutil.which("codex")
    if not codex:
        pytest.skip("未安装 Codex CLI")
    if os.name == "nt" and Path(codex).suffix.lower() in {".cmd", ".bat"}:
        # npm 包装器会让 Node 子进程继承输出管道；直接执行随包提供的原生 CLI，
        # 避免 wrapper 已退出但 communicate 仍等待子进程关闭管道的偶发超时。
        package = Path(codex).parent / "node_modules" / "@openai" / "codex"
        native = list(package.glob("node_modules/@openai/codex-*/vendor/*/bin/codex.exe"))
        if native:
            codex = str(native[0])
    upstream_url, state = upstream
    state.mode = "codex"
    codex_home = tmp_path / "codex-home"
    codex_home.mkdir()
    workspace = tmp_path / "workspace"
    workspace.mkdir()
    env = os.environ.copy()
    env["CODEX_HOME"] = str(codex_home)
    env["PROXY_TEST_API_KEY"] = "proxy-e2e-key"
    with TicketAiOutputProxyService(upstream_url, 321) as proxy:
        (codex_home / "config.toml").write_text(
            'model = "mock-model"\nmodel_provider = "local_mock"\n'
            'check_for_update_on_startup = false\n'
            '[model_providers.local_mock]\nname = "Local mock"\n'
            f'base_url = "{proxy.base_url}"\n'
            'wire_api = "responses"\nenv_key = "PROXY_TEST_API_KEY"\n'
            'request_max_retries = 0\nstream_max_retries = 0\n',
            encoding="utf-8",
        )
        first = subprocess.run(
            [codex, "exec", "--json", "--skip-git-repo-check", "-C", str(workspace),
             "-s", "read-only", "Return MOCK_OK without using tools."],
            cwd=workspace, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
        assert first.returncode == 0, first.stderr + first.stdout
        events = [json.loads(line) for line in first.stdout.splitlines() if line.startswith("{")]
        thread_id = next(event["thread_id"] for event in events if event.get("type") == "thread.started")
        resumed = subprocess.run(
            [codex, "exec", "resume", "--json", "--skip-git-repo-check", thread_id, "Return MOCK_OK once again without using tools."],
            cwd=workspace, env=env, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=30,
        )
        assert resumed.returncode == 0, resumed.stderr + resumed.stdout
        proxy.raise_if_failed()
    posts = [request for request in state.requests if request["method"] == "POST"]
    assert len(posts) == 2
    assert all(request["body"]["max_output_tokens"] == 321 for request in posts)
    assert all(
        next((value for key, value in request["headers"].items() if key.lower() == "authorization"), None)
        == "Bearer proxy-e2e-key"
        for request in posts
    )
    assert all(request["path"] == "/v1/responses" for request in posts)


def test_gzip_request_body_is_decoded_before_token_limit_rewrite(upstream):
    upstream_url, state = upstream
    proxy = TicketAiOutputProxyService(upstream_url, 902).start()
    try:
        payload = gzip.compress(b'{"model":"m","max_output_tokens":3}')
        response = httpx.post(
            f"{proxy.base_url}/responses", content=payload,
            headers={"Content-Type": "application/json", "Content-Encoding": "gzip"}, timeout=3,
        )
        assert response.status_code == 200
        assert state.requests[0]["body"]["max_output_tokens"] == 902
        assert "content-encoding" not in {key.lower() for key in state.requests[0]["headers"]}
    finally:
        proxy.close()


def test_compressed_upstream_response_keeps_raw_encoding_boundary(upstream):
    upstream_url, state = upstream
    state.mode = "compressed"
    proxy = TicketAiOutputProxyService(upstream_url, 10).start()
    try:
        response = httpx.post(f"{proxy.base_url}/responses", json={}, timeout=3)
        assert response.status_code == 200
        assert response.json() == {"compressed": True}
        assert response.headers["content-encoding"] == "gzip"
    finally:
        proxy.close()


def test_business_error_status_and_response_body_are_preserved(upstream):
    upstream_url, state = upstream
    state.mode = "status"
    proxy = TicketAiOutputProxyService(upstream_url, 10).start()
    try:
        response = httpx.post(f"{proxy.base_url}/responses", json={}, timeout=3)
        assert response.status_code == 429
        assert response.json()["error"]["message"] == "rate limited"
    finally:
        proxy.close()


def test_userinfo_is_rejected_and_error_code_is_stable():
    with pytest.raises(TicketAiOutputProxyError) as caught:
        TicketAiOutputProxyService("http://user:secret@127.0.0.1:1/v1", 10)
    assert caught.value.code == "AI_OUTPUT_LIMIT_PROXY_ERROR"
    assert "secret" not in str(caught.value)


def test_transport_error_is_public_safe_and_not_retried(monkeypatch):
    requests = []

    def fail(request):
        requests.append(request)
        raise httpx.ConnectError("secret-password prompt-content upstream.example", request=request)

    monkeypatch.setattr(httpx, "AsyncHTTPTransport", lambda **kwargs: httpx.MockTransport(fail))
    with TicketAiOutputProxyService("https://upstream.example/v1", 10) as proxy:
        response = httpx.post(f"{proxy.base_url}/responses", json={}, timeout=3)
        assert response.status_code == 502
        assert len(requests) == 1
        with pytest.raises(TicketAiOutputProxyError) as caught:
            proxy.raise_if_failed()
        assert caught.value.code == "AI_OUTPUT_LIMIT_PROXY_ERROR"
        for private in ("secret-password", "prompt-content", "upstream.example"):
            assert private not in str(caught.value)
            assert private not in response.text


def test_initialization_failure_cleans_up_loop_thread(monkeypatch):
    def fail(**kwargs):
        raise RuntimeError("secret-init-message")

    monkeypatch.setattr(httpx, "AsyncClient", fail)
    proxy = TicketAiOutputProxyService("http://127.0.0.1:1/v1", 10)
    with pytest.raises(TicketAiOutputProxyError) as caught:
        proxy.start()
    assert caught.value.code == "AI_OUTPUT_LIMIT_PROXY_ERROR"
    assert "secret-init-message" not in str(caught.value)
    assert not proxy._loop_thread.is_alive()
    assert proxy.base_url == ""
