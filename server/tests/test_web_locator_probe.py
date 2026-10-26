"""定位器探针服务（web_locator_probe_service）单元测试。

覆盖：
- 请求模型校验：camelCase 别名、selectors 数量上限、timeout_ms 范围；
- URL 协议白名单（file:// 拒绝）；
- Agent 解析（agent_code 直用 / agent_id 兜底 / 都缺失报错）；
- 下发消息组装（requestType=3 整型、probeId、selectors 拍平）；
- 响应解析（AgentResponseWebUI 形态 / dict 形态 / result 与 data 双承载 /
  失败响应转 ValueError / 单选择器 error 保留）。

不依赖真实 Agent 与数据库：_resolve_agent 走 monkeypatch 桩。
"""

import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

SERVER_ROOT = Path(__file__).resolve().parents[1]
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

# noqa: E402 —— SERVER_ROOT 路径注入必须先于项目内 import（同 tests/conftest.py 约定）
from module_hrm.entity.vo.web_case_vo import (  # noqa: E402
    WebLocatorProbeItemModel,
    WebLocatorProbeRequestModel,
)
from module_hrm.service.web_locator_probe_service import (  # noqa: E402
    LOCATOR_PROBE_SEND_TIMEOUT_SECONDS,
    WebLocatorProbeService,
)

# ---------- 请求模型 ----------


def test_request_model_camel_case_alias():
    model = WebLocatorProbeRequestModel.model_validate(
        {
            "agentCode": "a1",
            "selectors": [{"locatorType": "css", "locatorValue": {"selector": "div"}}],
            "timeoutMs": 3000,
            "browserSessionId": "s1",
        }
    )
    assert model.agent_code == "a1"
    assert model.browser_session_id == "s1"
    assert model.timeout_ms == 3000
    assert model.selectors[0].locator_type == "css"


def test_request_model_rejects_too_many_selectors():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        WebLocatorProbeRequestModel.model_validate(
            {
                "agentCode": "a1",
                "selectors": [
                    {"locatorType": "css", "locatorValue": {"selector": "div"}}
                ]
                * 11,
            }
        )


def test_request_model_rejects_timeout_out_of_range():
    from pydantic import ValidationError

    with pytest.raises(ValidationError):
        WebLocatorProbeRequestModel.model_validate(
            {
                "agentCode": "a1",
                "selectors": [{"locatorType": "css", "locatorValue": {}}],
                "timeoutMs": 20000,
            }
        )


# ---------- URL 协议白名单 ----------


@pytest.mark.asyncio
async def test_probe_rejects_file_url(monkeypatch):
    model = WebLocatorProbeRequestModel(
        agent_code="a1",
        url="file:///etc/passwd",
        selectors=[WebLocatorProbeItemModel(locator_type="css", locator_value={})],
    )
    with pytest.raises(ValueError, match="http/https"):
        await WebLocatorProbeService.probe(object(), model)


# ---------- Agent 解析 ----------


@pytest.mark.asyncio
async def test_probe_requires_agent(monkeypatch):
    model = WebLocatorProbeRequestModel(
        selectors=[WebLocatorProbeItemModel(locator_type="css", locator_value={})]
    )
    with pytest.raises(ValueError, match="Agent"):
        await WebLocatorProbeService.probe(object(), model)


@pytest.mark.asyncio
async def test_probe_resolves_agent_by_id(monkeypatch):
    captured = {}

    async def fake_dispatch(agent_code, message, timeout_seconds=None):
        captured["agent_code"] = agent_code
        captured["message"] = message
        return SimpleNamespace(
            status_code=200,
            response=SimpleNamespace(
                success=True,
                message="ok",
                result={
                    "probeId": message["probeId"],
                    "pageUrl": "https://x.com/",
                    "reusedSession": False,
                    "results": [
                        {
                            "locatorType": "css",
                            "locatorValue": {"selector": "div"},
                            "count": 1,
                            "samples": [{"index": 0, "text": "hello", "visible": True}],
                            "error": None,
                        }
                    ],
                },
            ),
            message="ok",
        )

    from module_hrm.service import web_locator_probe_service as svc_mod

    class _FakeAgent:
        agent_code = "resolved-agent"

    async def fake_resolve_agent(query_db, agent_id, agent_code):
        return _FakeAgent()

    monkeypatch.setattr(
        "module_hrm.service.web_case_service.WebCaseService._resolve_agent",
        staticmethod(fake_resolve_agent),
    )
    monkeypatch.setattr(svc_mod, "send_message_cross_process", fake_dispatch)

    model = WebLocatorProbeRequestModel(
        agent_id=7,
        selectors=[WebLocatorProbeItemModel(locator_type="css", locator_value={"selector": "div"})],
    )
    result = await WebLocatorProbeService.probe(object(), model)
    assert captured["agent_code"] == "resolved-agent"
    assert result.page_url == "https://x.com/"
    assert result.results[0].count == 1
    assert result.results[0].samples[0].text == "hello"


# ---------- 下发消息组装 ----------


@pytest.mark.asyncio
async def test_probe_message_assembly(monkeypatch):
    captured = {}

    async def fake_dispatch(agent_code, message, timeout_seconds=None):
        captured["timeout"] = timeout_seconds
        captured["message"] = message
        return SimpleNamespace(
            status_code=200,
            response=SimpleNamespace(success=True, message="ok", result={"results": []}),
            message="ok",
        )

    from module_hrm.service import web_locator_probe_service as svc_mod

    monkeypatch.setattr(svc_mod, "send_message_cross_process", fake_dispatch)

    model = WebLocatorProbeRequestModel.model_validate(
        {
            "agentCode": "a1",
            "url": "https://x.com/",
            "timeoutMs": 2000,
            "selectors": [
                {"locatorType": "css", "locatorValue": {"selector": "div"}},
                {"locatorType": "role", "locatorValue": {"role": "button"}},
            ],
        }
    )
    await WebLocatorProbeService.probe(object(), model)
    assert captured["timeout"] == LOCATOR_PROBE_SEND_TIMEOUT_SECONDS
    message = captured["message"]
    # requestType 必须是整型 3（字符串会被客户端判"请求类型错误"）
    assert message["requestType"] == 3
    assert message["command"] == "locator_probe"
    assert message["timeoutMs"] == 2000
    assert len(message["selectors"]) == 2
    assert message["selectors"][0] == {"locatorType": "css", "locatorValue": {"selector": "div"}}


# ---------- 响应解析 ----------


def test_parse_response_failure_raises():
    response = SimpleNamespace(
        status_code=200,
        response=SimpleNamespace(success=False, message="Agent 探针执行失败", result=None),
        message="Agent 探针执行失败",
    )
    with pytest.raises(ValueError, match="探针执行失败"):
        WebLocatorProbeService._parse_response(response, "p1")


def test_parse_response_dict_shape():
    response = {
        "success": True,
        "message": "ok",
        "result": {
            "probeId": "p9",
            "pageUrl": "https://x.com/",
            "reusedSession": True,
            "results": [
                {
                    "locatorType": "css",
                    "locatorValue": {"selector": "#a"},
                    "count": None,
                    "samples": [],
                    "error": "语法错误",
                },
                {"locatorType": "role", "locatorValue": {"role": "button"}, "count": 0, "samples": [], "error": None},
            ],
        },
    }
    parsed = WebLocatorProbeService._parse_response(response, "p1")
    assert parsed.probe_id == "p9"
    assert parsed.reused_session is True
    assert parsed.results[0].error == "语法错误"
    assert parsed.results[0].count is None
    assert parsed.results[1].count == 0


def test_parse_response_empty_result_raises():
    response = SimpleNamespace(
        status_code=200,
        response=SimpleNamespace(success=True, message="ok", result=None, data=None),
        message="ok",
    )
    with pytest.raises(ValueError, match="未返回探针结果"):
        WebLocatorProbeService._parse_response(response, "p1")
