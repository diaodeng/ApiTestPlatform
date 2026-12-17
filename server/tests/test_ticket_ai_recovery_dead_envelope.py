"""恢复扫描失败信封死循环修复回归测试（2026-12-07 任务 2079748338658304）。

背景：Agent 补交的失败信封（事件发送异常污染整个响应为 AI_AGENT_EXECUTION_ERROR）
同样写入 Redis 结果缓存；恢复扫描此前用 _peek_agent_result_cache 只判断缓存
key 是否存在，失败信封也触发"重新排队"，而执行入口 _load_recovered_agent_response
只接受成功信封，任务仍处 pending_recovery 被"继续等待"拦下，且排队分支在期限
检查之前 return——恢复期限过期后依然每轮空转，直到缓存 TTL（24h）结束。

修复口径：
1. _inspect_agent_result_cache 三态探测：区分"成功信封（可写回）"与
   "存在缓存但非成功（不可写回）"；
2. 恢复扫描只有成功信封才重新排队，非成功缓存落入恢复期限检查，
   到期置败自动收尾；
3. 期限到期置败消息明确提示"Agent 侧可能已执行成功，可在工作区查看 result.json"。
"""

import json
from datetime import datetime, timedelta
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.encoders import jsonable_encoder

from module_qtr.service.agent_service import AgentResponseWebUI, HandleResponse
from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService
from modules.ticket.service.ai.ticket_ai_recovery_service import TicketAiRecoveryService

SERVICE_MODULE_PATH = "modules.ticket.service.ai.ticket_ai_analysis_service"


class _FakeTaskWithRequestId:
    """带审计 request_id 的最小任务桩。"""

    task_id = 1001
    audit_execution_id = 9001


def _patch_audit_request_id(request_id: str):
    """打桩 _resolve_task_last_request_id 返回固定 request_id。"""
    return patch.object(
        TicketAiAnalysisService,
        "_resolve_task_last_request_id",
        classmethod(lambda cls, task: request_id),
    )


def _build_envelope_raw(success: bool, error_code: str | None = None) -> str:
    """按调度侧 _store_result 的真实序列化链构造缓存信封 JSON。"""
    webui = AgentResponseWebUI(
        request_type=6,
        command="run_ticket_ai_analysis",
        success=success,
        error_code=error_code,
        message="操作成功" if success else "Agent 执行失败",
        **{"result": {"analysis_result": {"root_cause": "r1"}}} if success else {"result": None},
    )
    transport = HandleResponse(
        status_code=200 if success else 500,
        response=webui,
        message="迟到响应补交",
    )
    return json.dumps(jsonable_encoder(transport), ensure_ascii=False)


def _drive_load_coro(coro, cached_raw: str | None) -> str | None:
    """驱动 _inspect 内部协程：消费 create_redis_pool/close 并返回缓存值。"""
    coro.close()
    return cached_raw


# ---------------------------------------------------------------------------
# 1) 三态探测
# ---------------------------------------------------------------------------


def test_inspect_cache_success_envelope():
    """成功信封缓存：返回 (True, True)，可重新排队写回。"""
    raw = _build_envelope_raw(success=True)
    with _patch_audit_request_id("req-good"):
        with patch("asyncio.run", lambda coro: _drive_load_coro(coro, raw)):
            is_success, has_cache = TicketAiAnalysisService._inspect_agent_result_cache(
                1001, _FakeTaskWithRequestId()
            )
    assert (is_success, has_cache) == (True, True)


def test_inspect_cache_failure_envelope_is_not_success():
    """失败信封缓存（本 bug 根因形态）：返回 (False, True)，不得触发重新排队写回。"""
    raw = _build_envelope_raw(success=False, error_code="AI_AGENT_EXECUTION_ERROR")
    with _patch_audit_request_id("req-bad"):
        with patch("asyncio.run", lambda coro: _drive_load_coro(coro, raw)):
            is_success, has_cache = TicketAiAnalysisService._inspect_agent_result_cache(
                1001, _FakeTaskWithRequestId()
            )
    assert (is_success, has_cache) == (False, True)


def test_inspect_cache_missing_returns_no_cache():
    """无缓存：返回 (False, False)，继续等待补交。"""
    with _patch_audit_request_id("req-none"):
        with patch("asyncio.run", lambda coro: _drive_load_coro(coro, None)):
            is_success, has_cache = TicketAiAnalysisService._inspect_agent_result_cache(
                1001, _FakeTaskWithRequestId()
            )
    assert (is_success, has_cache) == (False, False)


def test_inspect_cache_query_failure_conservatively_no_cache():
    """缓存查询异常时按无缓存处理（False, False），落入期限检查兜底。"""
    with _patch_audit_request_id("req-err"):
        with patch("asyncio.run", lambda coro: (_ for _ in ()).throw(RuntimeError("redis down"))):
            is_success, has_cache = TicketAiAnalysisService._inspect_agent_result_cache(
                1001, _FakeTaskWithRequestId()
            )
    assert (is_success, has_cache) == (False, False)


# ---------------------------------------------------------------------------
# 2) 恢复扫描决策：失败信封不得绕过期限检查
# ---------------------------------------------------------------------------


def _run_scan_decision(inspect_result: tuple[bool, bool], deadline: datetime | None) -> dict:
    """打桩全部依赖后执行 _process_one_task，返回调用计数。"""
    calls: dict = {"queued": 0, "expired": 0}

    def fake_queue(task_id):
        calls["queued"] += 1

    def fake_expired(db, task):
        calls["expired"] += 1

    summary = {"scanned": 1, "recovered": 0, "expired": 0, "waiting": 0, "failed": 0}
    with (
        patch.object(
            TicketAiAnalysisService,
            "_inspect_agent_result_cache",
            classmethod(lambda cls, task_id, t: inspect_result),
        ),
        patch.object(TicketAiAnalysisService, "queue_task", classmethod(lambda cls, task_id: fake_queue(task_id))),
        patch.object(
            TicketAiRecoveryService, "_mark_recovery_expired", classmethod(lambda cls, db, t: fake_expired(db, t))
        ),
        patch.object(
            TicketAiRecoveryService,
            "_resolve_recovery_deadline",
            classmethod(lambda cls, t: deadline),
        ),
    ):
        TicketAiRecoveryService._process_one_task(None, SimpleNamespace(task_id=1001), datetime.now(), summary)
    calls["summary"] = summary
    return calls


def test_scan_queues_only_on_success_envelope():
    """成功信封：重新排队并计入 recovered，不走向期检查。"""
    calls = _run_scan_decision((True, True), deadline=None)
    assert calls["queued"] == 1 and calls["expired"] == 0
    assert calls["summary"]["recovered"] == 1
    assert calls["summary"]["waiting"] == 0 and calls["summary"]["expired"] == 0


def test_scan_failure_envelope_within_deadline_keeps_waiting():
    """失败信封且未超期：继续等待（waiting），绝不重新排队。"""
    deadline = datetime.now() + timedelta(hours=1)
    calls = _run_scan_decision((False, True), deadline=deadline)
    assert calls["queued"] == 0 and calls["expired"] == 0
    assert calls["summary"]["waiting"] == 1
    assert calls["summary"]["recovered"] == 0


def test_scan_failure_envelope_past_deadline_expires():
    """失败信封且已超期（本 bug 修复点）：置败收尾，不再排队空转。"""
    deadline = datetime.now() - timedelta(minutes=1)
    calls = _run_scan_decision((False, True), deadline=deadline)
    assert calls["expired"] == 1 and calls["queued"] == 0
    assert calls["summary"]["recovered"] == 0 and calls["summary"]["waiting"] == 0


def test_scan_no_cache_within_deadline_keeps_waiting():
    """无缓存且未超期：正常等待（原行为保持）。"""
    deadline = datetime.now() + timedelta(hours=1)
    calls = _run_scan_decision((False, False), deadline=deadline)
    assert calls["queued"] == 0 and calls["expired"] == 0
    assert calls["summary"]["waiting"] == 1


# ---------------------------------------------------------------------------
# 3) 期限到期置败消息提示 Agent 侧结果可取回
# ---------------------------------------------------------------------------


def test_expired_failure_message_mentions_workspace_result():
    """置败消息必须包含 result.json 取回提示，避免用户盲目重试重复消耗 token。"""

    captured: dict = {}

    def fake_log_step(task_id, step, message, **kwargs):
        captured["log_message"] = message

    def fake_mark_status(db, task_id, **kwargs):
        captured["mark_kwargs"] = kwargs

    class _FakeDB:
        def commit(self):
            pass

    task = SimpleNamespace(
        task_id=1001, ticket_id=2002, audit_execution_id=None, analysis_context={}, status="pending_recovery"
    )
    with (
        patch(
            "modules.ticket.service.ai.ticket_ai_recovery_service.TicketAiDao.get_task_by_id_for_update",
            return_value=task,
        ),
        patch("modules.ticket.service.ai.ticket_ai_recovery_service.TicketAiDao.get_task_by_id", return_value=None),
        patch.object(TicketAiAnalysisService, "_log_task_step", staticmethod(fake_log_step)),
        patch.object(TicketAiAnalysisService, "_mark_task_status", staticmethod(fake_mark_status)),
        patch.object(TicketAiAnalysisService, "_update_execution_record", staticmethod(lambda *a, **k: None)),
        # 工单/通知链路整体打桩：本测试只验证置败消息文案与错误码，不覆盖通知。
        patch(f"{SERVICE_MODULE_PATH}.TicketDao"),
        patch(f"{SERVICE_MODULE_PATH}.TicketNotifyService"),
        patch.object(
            TicketAiAnalysisService,
            "_finalize_sync_publish_after_ai",
            classmethod(lambda cls, *args, **kwargs: None),
        ),
        patch.object(TicketAiRecoveryService, "_resolve_notify_config", classmethod(lambda cls, db, t: None)),
        patch(f"{SERVICE_MODULE_PATH.replace('ticket_ai_analysis_service', 'ticket_ai_recovery_service')}.TicketDao"),
    ):
        TicketAiRecoveryService._mark_recovery_expired(_FakeDB(), task)

    message = captured["mark_kwargs"]["error_message"]
    assert "result.json" in message, "置败消息必须提示可在 Agent 工作区查看 result.json"
    assert captured["mark_kwargs"]["error_code"] == "AI_RECOVERY_DEADLINE_EXCEEDED"
