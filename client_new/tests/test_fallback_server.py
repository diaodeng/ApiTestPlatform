"""浏览器回退模式测试：Bridge 分发白名单、静态托管、垫片注入、SSE 事件、event_bus 联动。"""

import json
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from ui_web.event_bus import EventBus
from ui_web.fallback.server import FallbackHttpServer, _dispatch_bridge

STATIC_DIR = Path(__file__).resolve().parents[1] / "ui_web" / "static"


class _FakeAppApi:
    """模拟 AppApi：正常方法 + 业务失败 + 抛异常 + 非 dict 返回值。"""

    def get_bootstrap(self):
        return {"ok": True, "theme": "auto"}

    def fail_method(self):
        return {"ok": False, "message": "业务失败"}

    def boom(self):
        raise RuntimeError("boom")

    def plain_value(self):
        return "plain"


class _FakeBridge:
    """模拟 Bridge：子 API 命名空间 + 顶层透传方法 + 不应被暴露的内部方法。"""

    def __init__(self):
        self.app = _FakeAppApi()

    def resolve_dialog(self, req_id, value):
        return {"ok": True, "req": req_id, "value": value}

    def shutdown(self):
        return {"ok": True}


@pytest.fixture()
def fake_bridge():
    return _FakeBridge()


# ===== _dispatch_bridge 单元测试 =====


def test_dispatch_namespace_method(fake_bridge):
    """命名空间方法分发：返回 dict 时原样返回。"""
    result = _dispatch_bridge(fake_bridge, ["app", "get_bootstrap"], [])
    assert result == {"ok": True, "theme": "auto"}


def test_dispatch_top_level_method(fake_bridge):
    """顶层透传方法分发：位置参数按序传递。"""
    result = _dispatch_bridge(fake_bridge, ["resolve_dialog"], ["req-1", True])
    assert result == {"ok": True, "req": "req-1", "value": True}


def test_dispatch_non_dict_wrapped(fake_bridge):
    """非 dict 返回值包装为 {"ok": True, "value": ...}（与 js_api 语义对齐）。"""
    result = _dispatch_bridge(fake_bridge, ["app", "plain_value"], [])
    assert result == {"ok": True, "value": "plain"}


def test_dispatch_business_failure_passthrough(fake_bridge):
    """业务失败（ok:false）原样透传，不吞不包装。"""
    result = _dispatch_bridge(fake_bridge, ["app", "fail_method"], [])
    assert result == {"ok": False, "message": "业务失败"}


def test_dispatch_exception_becomes_ok_false(fake_bridge):
    """方法抛异常统一转 {"ok": False, "message": ...}，不炸 HTTP 层。"""
    result = _dispatch_bridge(fake_bridge, ["app", "boom"], [])
    assert result["ok"] is False
    assert "boom" in result["message"]


def test_dispatch_blocks_internal_method(fake_bridge):
    """白名单外的方法（如 shutdown）不允许经 HTTP 调用。"""
    result = _dispatch_bridge(fake_bridge, ["shutdown"], [])
    assert result["ok"] is False


def test_dispatch_blocks_unknown_path(fake_bridge):
    """不存在的命名空间/方法返回明确错误。"""
    assert _dispatch_bridge(fake_bridge, ["nope", "x"], [])["ok"] is False
    assert _dispatch_bridge(fake_bridge, ["app", "nope"], [])["ok"] is False
    assert _dispatch_bridge(fake_bridge, [], [])["ok"] is False
    assert _dispatch_bridge(fake_bridge, ["app", "get_bootstrap", "extra"], [])["ok"] is False


# ===== HTTP 服务集成测试 =====


@pytest.fixture()
def server(fake_bridge):
    """启动真实 HTTP 服务（随机端口），用例结束关闭。"""
    srv = FallbackHttpServer(STATIC_DIR, fake_bridge)
    port = srv.start()
    assert port, "回退 HTTP 服务启动失败"
    yield srv
    srv.shutdown()


def _post(url: str, payload: dict) -> dict:
    req = urllib.request.Request(
        url, data=json.dumps(payload).encode("utf-8"), headers={"Content-Type": "application/json"}
    )
    with urllib.request.urlopen(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _get(url: str) -> tuple[int, bytes]:
    with urllib.request.urlopen(url, timeout=5) as resp:
        return resp.status, resp.read()


def test_server_bridge_post_roundtrip(server):
    """HTTP POST 分发：命名空间方法与顶层方法均可调用。"""
    base = server.url
    assert _post(f"{base}/bridge/app/get_bootstrap", {"args": []}) == {"ok": True, "theme": "auto"}
    assert _post(f"{base}/bridge/resolve_dialog", {"args": ["r1", 1]}) == {"ok": True, "req": "r1", "value": 1}


def test_server_blocks_internal_over_http(server):
    """HTTP 层同样拦截白名单外方法。"""
    assert _post(f"{server.url}/bridge/shutdown", {"args": []})["ok"] is False


def test_server_serves_shim_and_injects_index(server):
    """垫片可获取；index.html 输出时已注入垫片标签且只注入一次。"""
    status, shim = _get(f"{server.url}/bridge/shim.js")
    assert status == 200 and b"pywebview" in shim
    _, index = _get(f"{server.url}/")
    assert index.count(b'/bridge/shim.js') == 1
    # 垫片脚本必须先于业务脚本（core.js/app.js）执行
    assert index.index(b'/bridge/shim.js') < index.index(b'js/core.js')
    assert index.index(b'/bridge/shim.js') < index.index(b'js/app.js')


def test_server_blocks_path_traversal(server):
    """目录穿越被 403 拦截。"""
    try:
        status, _ = _get(f"{server.url}/..%2F..%2Fpyproject.toml")
        # urllib 对 403 会抛 HTTPError，走到这里说明未拦截
        assert status != 200
    except urllib.error.HTTPError as e:
        assert e.code in (403, 404)


def test_server_sse_and_event_bus_integration(server):
    """event_bus 绑定回退出口后 push 的事件可从 SSE 流读到，帧结构与前端垫片约定一致。"""
    bus = EventBus()
    bus.bind_fallback(server)
    with urllib.request.urlopen(f"{server.url}/bridge/events", timeout=5) as resp:
        # 另一线程延迟推送，主线程在 SSE 流上等数据帧
        def _push():
            time.sleep(0.2)
            bus.push("mitm_flow_new", {"id": 1, "text": "中文"})

        threading.Thread(target=_push, daemon=True).start()
        deadline = time.time() + 5
        got = None
        buffer = b""
        while time.time() < deadline and got is None:
            chunk = resp.read1(1024) if hasattr(resp, "read1") else resp.read(1)
            buffer += chunk
            if b"\n\n" in buffer:
                for frame in buffer.split(b"\n\n"):
                    if frame.startswith(b"data: "):
                        got = json.loads(frame[len(b"data: "):].decode("utf-8"))
                        break
            assert got is not None
        assert got["event"] == "mitm_flow_new"
        assert got["payload"] == {"id": 1, "text": "中文"}
    bus.unbind()


def test_lifecycle_monitor_triggers_after_all_clients_closed():
    """生命周期监视：页面连接过且全部断开超过宽限期后，触发退出回调。"""
    fired = threading.Event()
    srv = FallbackHttpServer(STATIC_DIR, _FakeBridge(), lifecycle_grace_seconds=1)
    srv.set_lifecycle_callback(fired.set)
    try:
        assert srv.start(), "服务启动失败"
        assert not fired.is_set()
        # 模拟前端页面：建立 SSE 连接后关闭
        resp = urllib.request.urlopen(f"{srv.url}/bridge/events", timeout=5)
        time.sleep(0.5)
        resp.close()
        # 宽限期 1s + 监视间隔 1s，最多等 6s
        assert fired.wait(timeout=6), "页面全部断开后未触发退出回调"
    finally:
        srv.shutdown()


def test_lifecycle_monitor_ignores_before_first_connection():
    """从未有页面连接过时不触发退出（浏览器尚未打开页面的场景）。"""
    fired = threading.Event()
    srv = FallbackHttpServer(STATIC_DIR, _FakeBridge(), lifecycle_grace_seconds=1)
    srv.set_lifecycle_callback(fired.set)
    try:
        assert srv.start()
        assert not fired.wait(timeout=3), "未有任何页面连接不应触发退出回调"
    finally:
        srv.shutdown()

