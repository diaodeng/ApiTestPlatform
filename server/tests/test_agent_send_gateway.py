"""Agent 跨进程派发网关（send_message_cross_process）单元测试。

覆盖进程适配矩阵：
- web 进程（直发可达）：透传，不触发 HTTP 回落；
- Celery worker（直发 5008）：回落本机 HTTP 网关，camelCase JSON 反序列化
  还原为与直发同构的响应；
- 非 5008 响应：原样透传（超时/执行失败不能二次转发，避免重复执行命令）；
- 网关异常：保留原始 5008 响应，不吞错。

不依赖真实数据库、Agent 与 web 进程：send_message 与 httpx 全部打桩。
"""

import asyncio
from types import SimpleNamespace

import module_qtr.util.agent_send_gateway as gateway_module
from config.env import AppConfig
from module_qtr.util.agent_send_gateway import send_message_cross_process


def _patch_http(monkeypatch, handler):
    """打桩 httpx.AsyncClient，handler(url, json, params) 返回 (status, body_dict) 或抛异常。"""
    calls = []

    class _FakeAsyncResponse:
        def __init__(self, status, body):
            self._status = status
            self._body = body

        def raise_for_status(self):
            if self._status >= 400:
                raise RuntimeError(f"HTTP {self._status}")

        def json(self):
            return self._body

    class _FakeAsyncClient:
        def __init__(self, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

        async def post(self, url, json=None, params=None):
            calls.append({"url": url, "json": json, "params": params})
            status, body = handler(url, json)
            return _FakeAsyncResponse(status, body)

    monkeypatch.setattr(gateway_module.httpx, "AsyncClient", _FakeAsyncClient)
    return calls


def test_direct_success_passes_through(monkeypatch):
    """web 进程场景：进程内直发成功即返回，不触发 HTTP 网关回落。"""
    direct = SimpleNamespace(status_code=200, response={"result": {}}, message="ok")

    async def fake_send_message(agent_code, message, timeout_seconds=None, request_id=None):
        return direct

    monkeypatch.setattr(gateway_module, "send_message", fake_send_message)
    result = asyncio.run(send_message_cross_process("a1", {"requestType": 9}, 60))
    assert result is direct


def test_not_connected_falls_back_to_gateway(monkeypatch):
    """Celery worker 场景：直发 5008 回落本机 HTTP 网关，camelCase 还原同构响应。"""
    not_connected = SimpleNamespace(status_code=5008, response=None, message="Agent not connected")
    message = {"requestType": 9, "command": "run_case"}

    async def fake_send_message(agent_code, msg, timeout_seconds=None, request_id=None):
        assert msg is message
        return not_connected


    def handler(url, json):
        expected_url = f"http://127.0.0.1:{AppConfig.app_port}/qtr/agent/send/a1"
        assert url == expected_url
        # 请求体即命令消息本身（requestType 平铺顶层，与 WS 直发一致）——
        # 此前包 {"message":...} 一层导致 Agent 收不到 requestType，
        # 回响应 request_type=None 被服务端报"响应数据类型【None】不支持"。
        assert json is message
        assert json["requestType"] == 9
        return 200, {
            "statusCode": 200,
            "response": {
                "requestType": 9,
                "command": "run_case",
                "success": True,
                "status": "success",
                "result": {"steps": 3},
            },
            "message": "操作成功",
        }

    monkeypatch.setattr(gateway_module, "send_message", fake_send_message)
    calls = _patch_http(monkeypatch, handler)
    result = asyncio.run(send_message_cross_process("a1", message, 60))
    assert len(calls) == 1
    # 超时经 query 参数传递（端点请求体是裸 dict 消息，不带包裹层）
    assert calls[0]["params"] == {"timeout_seconds": 60}
    # 还原为与直发同构的响应：response 为 AgentResponseWebUI 模型对象
    assert result.status_code == 200
    assert result.message == "操作成功"
    assert result.response.success is True
    assert result.response.result == {"steps": 3}


def test_non_not_connected_passes_through(monkeypatch):
    """超时（5009）/执行失败等响应原样透传——消息已到达 Agent，二次转发会重复执行。"""
    timeout_resp = SimpleNamespace(status_code=5009, response=None, message="timeout")
    httpx_called = []

    async def fake_send_message(agent_code, message, timeout_seconds=None, request_id=None):
        return timeout_resp

    monkeypatch.setattr(gateway_module, "send_message", fake_send_message)
    monkeypatch.setattr(
        gateway_module.httpx,
        "AsyncClient",
        lambda **kwargs: httpx_called.append(1) or (_ for _ in ()).throw(AssertionError("不应发起HTTP")),
    )
    result = asyncio.run(send_message_cross_process("a1", {"requestType": 9}, 10))
    assert result is timeout_resp
    assert not httpx_called


def test_gateway_error_keeps_original_response(monkeypatch):
    """网关异常（web 进程也未连 Agent/回环不通）时保留原始 5008 响应，不吞错。"""
    not_connected = SimpleNamespace(status_code=5008, response=None, message="Agent not connected")

    async def fake_send_message(agent_code, message, timeout_seconds=None, request_id=None):
        return not_connected

    def handler(url, json):
        raise RuntimeError("connection refused")

    monkeypatch.setattr(gateway_module, "send_message", fake_send_message)
    _patch_http(monkeypatch, handler)
    result = asyncio.run(send_message_cross_process("a1", {"requestType": 9}, 10))
    assert result is not_connected


def test_gateway_http_4xx_keeps_original_response(monkeypatch):
    """网关返回 4xx/5xx（raise_for_status 抛错）同样保留原始响应。"""
    not_connected = SimpleNamespace(status_code=5008, response=None, message="Agent not connected")

    async def fake_send_message(agent_code, message, timeout_seconds=None, request_id=None):
        return not_connected

    monkeypatch.setattr(gateway_module, "send_message", fake_send_message)
    _patch_http(monkeypatch, lambda url, json: (500, {"detail": "internal error"}))
    result = asyncio.run(send_message_cross_process("a1", {"requestType": 9}, 10))
    assert result is not_connected
