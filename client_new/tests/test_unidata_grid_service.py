"""生产查询执行节点服务测试：action 分发、路径白名单与网关请求转发（httpx MockTransport）。"""

import asyncio
import json
import sys
from pathlib import Path

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.unidata_grid_service import UnidataGridService


def _run(coro):
    return asyncio.run(coro)


def _patch_transport(monkeypatch, handler):
    """把服务内部构造的 AsyncClient 指向 MockTransport，捕获真实发出去的请求。"""
    captured = {}

    def wrapped_handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["method"] = request.method
        captured["authorization"] = request.headers.get("Authorization")
        captured["json"] = json.loads(request.content.decode("utf-8")) if request.content else None
        return handler(request)

    real_client = httpx.AsyncClient

    def fake_client(**kwargs):
        kwargs["transport"] = httpx.MockTransport(wrapped_handler)
        return real_client(**kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", fake_client)
    return captured


def test_unknown_action_rejected():
    result = _run(UnidataGridService.handle_request({"action": "other"}))
    assert result["success"] is False and "未知 action" in result["message"]


def test_non_gateway_path_rejected(monkeypatch):
    """白名单：仅允许 /api/v1/ 前缀的大数据网关接口，防止节点被当作通用代理。"""

    def _unexpected(request):
        raise AssertionError("非网关路径不应发起请求")

    _patch_transport(monkeypatch, _unexpected)
    result = _run(
        UnidataGridService.handle_request(
            {
                "action": "gateway_request",
                "gateway_request": {
                    "base_url": "https://open-d.rta-os.com",
                    "headers": {"Authorization": "Bearer t"},
                    "method": "GET",
                    "path": "/admin/secret",
                },
            }
        )
    )
    assert result["success"] is False and "/api/v1/" in result["message"]


def test_gateway_request_forwarding(monkeypatch):
    """转发语义：方法/路径/查询参数/JSON 体/鉴权头按载荷拼装，结果带回状态码与耗时。"""
    captured = {}

    def handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["method"] = request.method
        captured["authorization"] = request.headers.get("Authorization")
        captured["json"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json={"success": True, "data": {"list": [1, 2]}})

    _patch_transport(monkeypatch, handler)
    result = _run(
        UnidataGridService.handle_request(
            {
                "action": "gateway_request",
                "gateway_request": {
                    "base_url": "https://open-d.rta-os.com",
                    "headers": {"Authorization": "Bearer test-key"},
                    "method": "POST",
                    "path": "/api/v1/assets/query/execute",
                    "params": {"workbenchCode": "ddw_order"},
                    "json": {"sql": "SELECT 1", "maxRows": 10},
                    "timeout_seconds": 30,
                },
            }
        )
    )
    assert result["success"] is True
    data = result["data"]
    assert data["status_code"] == 200
    assert data["body"]["data"]["list"] == [1, 2]
    assert isinstance(data["elapsed_ms"], int)
    assert captured["method"] == "POST"
    assert captured["url"].startswith("https://open-d.rta-os.com/api/v1/assets/query/execute")
    assert "workbenchCode=ddw_order" in captured["url"]
    assert captured["authorization"] == "Bearer test-key"
    assert captured["json"]["sql"] == "SELECT 1"


def test_network_error_translated(monkeypatch):
    """本机到网关网络不通：转成带原因的失败结果而非抛异常（由服务端统一转译）。"""

    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("connection refused", request=request)

    _patch_transport(monkeypatch, handler)
    result = _run(
        UnidataGridService.handle_request(
            {
                "action": "gateway_request",
                "gateway_request": {
                    "base_url": "https://open-d.rta-os.com",
                    "headers": {"Authorization": "Bearer t"},
                    "method": "GET",
                    "path": "/api/v1/assets/databases",
                },
            }
        )
    )
    assert result["success"] is False and "无法访问大数据网关" in result["message"]


def test_non_json_body_falls_back_to_text(monkeypatch):
    """网关返回非 JSON（如 HTML 错误页）：回传截断文本，不抛解析异常。"""

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="<html>oops</html>")

    _patch_transport(monkeypatch, handler)
    result = _run(
        UnidataGridService.handle_request(
            {
                "action": "gateway_request",
                "gateway_request": {
                    "base_url": "https://open-d.rta-os.com",
                    "headers": {"Authorization": "Bearer t"},
                    "method": "GET",
                    "path": "/api/v1/assets/databases",
                },
            }
        )
    )
    assert result["success"] is True
    assert result["data"]["status_code"] == 500
    assert "<html>oops</html>" in result["data"]["body"]


def test_ping_action_returns_pong_without_gateway(monkeypatch):
    """ping 是服务端能力探测用的最轻量命令：不构造任何网关请求。"""

    def _unexpected(**kwargs):
        raise AssertionError("ping 不应发起网关请求")

    monkeypatch.setattr(httpx, "AsyncClient", _unexpected)
    result = asyncio.run(UnidataGridService.handle_request({"action": "ping"}))
    assert result == {"success": True, "message": "pong"}
