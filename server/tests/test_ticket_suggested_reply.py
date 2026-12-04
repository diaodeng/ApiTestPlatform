"""工单建议回复服务单测。

覆盖：案例前置校验、配置开关校验、Provider 配置校验、正常生成路径的
返回结构（主键字符串化）、参考案例只取已验证前 N 条。LLM 调用全程 mock，
不产生真实外部调用。
"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

from modules.ticket.service.ai import ticket_suggested_reply_service as reply_module
from modules.ticket.service.ai.ticket_suggested_reply_service import (
    ERROR_CASE_NOT_VERIFIED,
    ERROR_CONFIG_MISSING,
    ERROR_DISABLED,
    TicketSuggestedReplyService,
)


def _make_ticket(ticket_id: int = 101) -> SimpleNamespace:
    """构造最小可用工单实体（SimpleNamespace 规避 ORM 依赖）。"""
    return SimpleNamespace(
        ticket_id=ticket_id,
        ticket_no=f"INC{ticket_id:04d}",
        title="POS 启动失败",
        description="门店 POS 开机后卡在启动页",
        ai_analysis=None,
        extra_data=None,
        root_cause=None,
        solution=None,
    )


def _make_case(status: str = "verified") -> SimpleNamespace:
    """构造最小可用案例实体。"""
    return SimpleNamespace(
        ticket_id=101,
        case_status=status,
        case_revision=1,
        content_hash="hash",
        root_cause_summary="启动服务未注册",
        solution_summary="重新注册启动服务",
    )


def _run(coro):
    """独立事件循环执行协程（与既有测试同款，避免跨用例循环污染）。"""
    return asyncio.run(coro)


def test_case_missing_returns_error(monkeypatch):
    """案例不存在时不调用 LLM，返回 CASE_NOT_VERIFIED 业务错误。"""
    monkeypatch.setattr(reply_module.TicketDao, "get_ticket_by_id", AsyncMock(return_value=_make_ticket()))
    monkeypatch.setattr(reply_module.TicketDao, "get_ticket_similarity_case", AsyncMock(return_value=None))
    result = _run(TicketSuggestedReplyService.generate_reply_async(Mock(), 101, "tester"))
    assert result["success"] is False
    assert result["errorCode"] == ERROR_CASE_NOT_VERIFIED
    assert "已验证" in result["errorMessage"]


def test_case_not_verified_returns_error(monkeypatch):
    """案例为草稿状态时同样拒绝生成。"""
    monkeypatch.setattr(reply_module.TicketDao, "get_ticket_by_id", AsyncMock(return_value=_make_ticket()))
    monkeypatch.setattr(
        reply_module.TicketDao, "get_ticket_similarity_case", AsyncMock(return_value=_make_case("draft"))
    )
    result = _run(TicketSuggestedReplyService.generate_reply_async(Mock(), 101, "tester"))
    assert result["errorCode"] == ERROR_CASE_NOT_VERIFIED


def test_disabled_returns_error(monkeypatch):
    """总开关关闭时返回业务错误，不写审计不调 LLM。"""
    monkeypatch.setattr(reply_module.TicketDao, "get_ticket_by_id", AsyncMock(return_value=_make_ticket()))
    monkeypatch.setattr(
        reply_module.TicketDao, "get_ticket_similarity_case", AsyncMock(return_value=_make_case("verified"))
    )
    monkeypatch.setattr(
        reply_module.TicketSyncAiConfigService, "is_enabled_async", AsyncMock(return_value=False)
    )
    result = _run(TicketSuggestedReplyService.generate_reply_async(Mock(), 101, "tester"))
    assert result["errorCode"] == ERROR_DISABLED


def test_provider_missing_writes_skipped_audit(monkeypatch):
    """Provider 未配置时返回配置错误，且写一条 skipped 审计（捕获审计参数验证）。"""
    monkeypatch.setattr(reply_module.TicketDao, "get_ticket_by_id", AsyncMock(return_value=_make_ticket()))
    monkeypatch.setattr(
        reply_module.TicketDao, "get_ticket_similarity_case", AsyncMock(return_value=_make_case("verified"))
    )
    monkeypatch.setattr(
        reply_module.TicketSyncAiConfigService, "is_enabled_async", AsyncMock(return_value=True)
    )
    # 三级配置回退全部返回空 Provider
    monkeypatch.setattr(
        reply_module.TicketSyncAiConfigService,
        "resolve_task_settings_async",
        AsyncMock(return_value=("", "", "", 90)),
    )
    audit_calls: list[dict] = []

    async def fake_write_audit(*, execution_data):
        audit_calls.append(execution_data)
        return 1

    async def fake_finish_audit(execution_id, **kwargs):
        audit_calls[-1]["finish"] = kwargs

    monkeypatch.setattr(
        reply_module.TicketLightAiService, "_write_execution_record_async", AsyncMock(side_effect=fake_write_audit)
    )
    monkeypatch.setattr(
        reply_module.TicketLightAiService, "_finish_execution_record_async", AsyncMock(side_effect=fake_finish_audit)
    )
    result = _run(TicketSuggestedReplyService.generate_reply_async(Mock(), 101, "tester"))
    assert result["errorCode"] == ERROR_CONFIG_MISSING
    # skipped 审计被写入且状态闭环
    assert len(audit_calls) == 1
    assert audit_calls[0]["status"] == "skipped"
    assert audit_calls[0]["finish"]["status"] == "skipped"


def _patch_happy_path(monkeypatch, case_tickets: list[dict]) -> dict:
    """打齐正常路径依赖：配置、Provider、提示词、相似召回，返回捕获参数容器。"""
    captured: dict = {}

    async def fake_resolve(db, section):
        captured.setdefault("sections", []).append(section)
        return ("zhipu", "glm-4", "ticket_suggested_reply_default", 90)

    monkeypatch.setattr(
        reply_module.TicketSyncAiConfigService, "is_enabled_async", AsyncMock(return_value=True)
    )
    monkeypatch.setattr(
        reply_module.TicketSyncAiConfigService, "resolve_task_settings_async", AsyncMock(side_effect=fake_resolve)
    )

    async def fake_provider(db, code):
        return SimpleNamespace(enabled=True, default_model="glm-4", base_url="http://x")

    monkeypatch.setattr(
        reply_module.AiProviderDao, "get_ai_provider_by_code_async", AsyncMock(side_effect=fake_provider)
    )
    monkeypatch.setattr(
        reply_module.AiPromptTemplateService,
        "get_prompt_template_texts_by_codes_async",
        AsyncMock(return_value=[{"promptContent": "回复：{{caseRootCause}} / {{similarCases}}"}]),
    )
    monkeypatch.setattr(
        reply_module.TicketSimilarityCaseService, "build_case_payload", lambda ticket: {"rootCause": "根因X"}
    )

    async def fake_search(db, ticket_id, limit=5):
        captured["search_ticket_id"] = ticket_id
        return {"caseTickets": case_tickets}

    monkeypatch.setattr(
        reply_module.TicketSimilarityQueryService,
        "search_similar_tickets_by_ticket_async",
        AsyncMock(side_effect=fake_search),
    )

    async def fake_call_model(**kwargs):
        captured["model_kwargs"] = kwargs
        return "建议回复文本", {"prompt_tokens": 100, "completion_tokens": 50}

    monkeypatch.setattr(
        reply_module.TicketLightAiService, "_call_model_api_async", AsyncMock(side_effect=fake_call_model)
    )

    async def fake_write_audit(*, execution_data):
        captured["audit"] = execution_data
        return 7

    monkeypatch.setattr(
        reply_module.TicketLightAiService, "_write_execution_record_async", AsyncMock(side_effect=fake_write_audit)
    )
    finish_calls: list[dict] = []

    async def fake_finish(execution_id, **kwargs):
        finish_calls.append({"execution_id": execution_id, **kwargs})

    monkeypatch.setattr(
        reply_module.TicketLightAiService, "_finish_execution_record_async", AsyncMock(side_effect=fake_finish)
    )
    captured["finish_calls"] = finish_calls
    return captured


def test_generate_success_structure(monkeypatch):
    """正常路径：返回结构完整、主键字符串化、审计 success 闭环、任务类型正确。"""
    monkeypatch.setattr(reply_module.TicketDao, "get_ticket_by_id", AsyncMock(return_value=_make_ticket()))
    monkeypatch.setattr(
        reply_module.TicketDao, "get_ticket_similarity_case", AsyncMock(return_value=_make_case("verified"))
    )
    case_tickets = [
        {
            "ticketId": 201,
            "ticketNo": "INC0201",
            "title": "相似单A",
            "score": 0.9137,
            "caseStatus": "verified",
            "rootCause": "根因A",
            "solution": "方案A",
        },
        {
            "ticketId": 202,
            "ticketNo": "INC0202",
            "title": "相似单B",
            "score": 0.8,
            "caseStatus": "draft",
            "rootCause": "草稿不参与",
            "solution": "草稿不参与",
        },
    ]
    captured = _patch_happy_path(monkeypatch, case_tickets)
    result = _run(TicketSuggestedReplyService.generate_reply_async(Mock(), 101, "tester"))
    assert result["success"] is True
    assert result["replyText"] == "建议回复文本"
    # 主键字符串化
    assert result["references"][0]["ticketId"] == "201"
    # 只有 verified 进入参考
    assert len(result["references"]) == 1
    assert result["references"][0]["score"] == 0.91
    # 模型调用参数
    assert "provider" in captured["model_kwargs"]
    assert captured["model_kwargs"]["model_name"] == "glm-4"
    # 审计闭环
    assert captured["audit"]["task_type"] == "ticket_suggested_reply"
    assert captured["audit"]["source_id"] == 101
    finish_calls = captured["finish_calls"]
    assert finish_calls[-1]["status"] == "success"
    assert finish_calls[-1]["token_usage"]["completion_tokens"] == 50
    # 提示词变量注入了相似案例文本
    assert "根因X" in captured["audit"]["request_payload"]["variables"]["caseRootCause"]


def test_reference_cases_limit_and_self_excluded(monkeypatch):
    """参考案例上限 3 条且排除本单自身。"""
    case_tickets = [
        {
            "ticketId": 101,
            "ticketNo": "INC0101",
            "title": "本单（应排除）",
            "score": 0.99,
            "caseStatus": "verified",
            "rootCause": "自引",
            "solution": "自引",
        },
        *[
            {
                "ticketId": 300 + idx,
                "ticketNo": f"INC{300 + idx:04d}",
                "title": f"参考{idx}",
                "score": 0.8,
                "caseStatus": "verified",
                "rootCause": f"根因{idx}",
                "solution": f"方案{idx}",
            }
            for idx in range(5)
        ],
    ]
    monkeypatch.setattr(reply_module.TicketDao, "get_ticket_by_id", AsyncMock(return_value=_make_ticket()))
    monkeypatch.setattr(
        reply_module.TicketDao, "get_ticket_similarity_case", AsyncMock(return_value=_make_case("verified"))
    )
    _patch_happy_path(monkeypatch, case_tickets)
    result = _run(TicketSuggestedReplyService.generate_reply_async(Mock(), 101, "tester"))
    refs = result["references"]
    assert len(refs) == 3
    assert all(ref["ticketId"] != "101" for ref in refs)


def test_model_failure_returns_error_and_failed_audit(monkeypatch):
    """LLM 调用抛错时返回错误响应且审计闭环为 failed。"""
    monkeypatch.setattr(reply_module.TicketDao, "get_ticket_by_id", AsyncMock(return_value=_make_ticket()))
    monkeypatch.setattr(
        reply_module.TicketDao, "get_ticket_similarity_case", AsyncMock(return_value=_make_case("verified"))
    )
    _patch_happy_path(monkeypatch, [])
    # 覆盖为抛 httpx 超时异常（_resolve_error_code 按 httpx.ReadTimeout 判定 AI_TIMEOUT）
    import httpx

    async def fake_timeout(**kwargs):
        raise httpx.ReadTimeout("read timeout")

    monkeypatch.setattr(
        reply_module.TicketLightAiService, "_call_model_api_async", AsyncMock(side_effect=fake_timeout)
    )
    finish_calls: list[dict] = []

    async def fake_finish(execution_id, **kwargs):
        finish_calls.append({"execution_id": execution_id, **kwargs})

    monkeypatch.setattr(
        reply_module.TicketLightAiService, "_finish_execution_record_async", AsyncMock(side_effect=fake_finish)
    )
    result = _run(TicketSuggestedReplyService.generate_reply_async(Mock(), 101, "tester"))
    assert result["success"] is False
    assert result["errorCode"] == "AI_TIMEOUT"
    assert finish_calls[-1]["status"] == "failed"
