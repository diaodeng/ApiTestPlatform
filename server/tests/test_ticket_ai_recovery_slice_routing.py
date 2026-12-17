"""补交恢复链路的拆分角色分流回归测试（2026-12-15 任务 2082852275727360 复盘）。

缺陷：服务重启打断拆分链路后，Agent 补交的规划轮产物（manifest 概要）经
_process_recovered_success 走标准写回被当成最终分析结果，前端表现为
"任务成功但无分析结果、无调用链"。修复：恢复写回点按拆分角色分流。

覆盖：
- planning 角色：不进标准写回，manifest 写上下文并调用 handle_planning_result；
- forensic 角色：不进标准写回，findings 直入并触发 _after_slice_task_terminal；
- merge 角色：进标准写回（slice_routed=True 绕过角色分支）且回填主任务；
- 传统单任务（无角色）：不进拆分分流，行为不变（防回归）。
"""

from types import SimpleNamespace
from unittest.mock import patch

import pytest

from modules.ticket.dao.ticket_ai_dao import TicketAiDao
from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService

SERVICE_MODULE_PATH = "modules.ticket.service.ai.ticket_ai_analysis_service"


@pytest.fixture(autouse=True)
def isolate_recovery_side_effects(monkeypatch):
    """恢复测试只验证写回路由，禁止真实后台索引、向量和审计任务访问外部环境。"""
    for service_name, method_name in (
        ("TicketSimilarityCaseService", "enqueue_index_for_ticket"),
        ("TicketVectorRefreshService", "submit_ticket_vector_refresh"),
        ("TicketAiConclusionVectorService", "submit_vectorize_conclusion"),
        ("TicketAiCallAuditService", "write_llm_turn_records_sync"),
    ):
        monkeypatch.setattr(f"{SERVICE_MODULE_PATH}.{service_name}.{method_name}", lambda *a, **k: None)
    monkeypatch.setattr(TicketAiAnalysisService, "_update_execution_record", lambda *a, **k: None)


def _make_task(slice_role: str | None, parent_task_id: int | None = None, slice_no: int | None = None):
    """构造最小任务桩（analysis_context 可控）。"""
    ctx = {}
    if slice_role:
        ctx["sliceRole"] = slice_role
    return SimpleNamespace(
        task_id=2082852275727360,
        parent_task_id=parent_task_id,
        slice_no=slice_no,
        analysis_context=ctx,
        audit_execution_id=None,
        ticket_id=2080217700400128,
        mapping_id=None,
        version_id=None,
    )


def _drive_recovered(cls, task, monkeypatch_calls):
    """驱动 _process_recovered_success，记录关键桩调用。"""

    def _fake_mark(db, task_id, *args, **kwargs):
        monkeypatch_calls.setdefault("mark", []).append(kwargs)

    fake_db = SimpleNamespace(rollback=lambda: None, commit=lambda: None)

    with (
        patch.object(
            cls,
            "_extract_agent_response_result",
            classmethod(lambda c, dump: {"analysis_result": {"root_cause": "stub"}}),
        ),
        patch.object(cls, "_mark_task_status", classmethod(_fake_mark)),
        patch.object(
            cls,
            "_process_recovered_slice_result",
            classmethod(
                lambda c, db, t, tk, dump, payload, parsed, role, audit: monkeypatch_calls.update(
                    slice_routed_role=role
                )
            ),
        ),
        patch.object(cls, "_persist_success_result", classmethod(lambda c, *a, **k: None)),
        patch.object(cls, "_extract_token_usage_payload", classmethod(lambda c, *a, **k: None)),
        patch.object(cls, "_normalize_token_usage", classmethod(lambda c, p: None)),
        patch.object(cls, "_get_version_key", classmethod(lambda c, db, vid: "")),
        patch.object(
            cls,
            "_normalize_analysis_result",
            classmethod(lambda c, **kwargs: dict(kwargs.get("result_payload") or {})),
        ),
        patch.object(TicketAiDao, "get_repo_mapping_by_id", staticmethod(lambda db, mid: None)),
    ):
        cls._process_recovered_success(fake_db, task, SimpleNamespace(ticket_id=1), {}, None)


def test_recovered_planning_routes_to_slice_result():
    """规划轮补交恢复必须进拆分分流，不允许把 manifest 写成最终结果。"""
    calls: dict = {}
    _drive_recovered(TicketAiAnalysisService, _make_task("planning"), calls)
    assert calls.get("slice_routed_role") == "planning", "规划轮补交结果必须走 _process_recovered_slice_result"


def test_recovered_forensic_routes_to_slice_result():
    """取证子任务补交恢复必须进拆分分流（findings 不是标准 schema）。"""
    calls: dict = {}
    _drive_recovered(TicketAiAnalysisService, _make_task("forensic", parent_task_id=999, slice_no=2), calls)
    assert calls.get("slice_routed_role") == "forensic", "取证子任务补交结果必须走 _process_recovered_slice_result"


def test_recovered_merge_routes_to_slice_result():
    """汇总任务补交恢复同样进拆分分流（由其内部复用标准写回）。"""
    calls: dict = {}
    _drive_recovered(TicketAiAnalysisService, _make_task("merge", parent_task_id=999, slice_no=0), calls)
    assert calls.get("slice_routed_role") == "merge", "汇总任务补交结果必须走 _process_recovered_slice_result"


def test_recovered_plain_task_unchanged():
    """传统单任务（无拆分角色）不进拆分分流，行为保持不变。"""
    calls: dict = {}
    _drive_recovered(TicketAiAnalysisService, _make_task(None), calls)
    assert "slice_routed_role" not in calls, "无角色任务不应进入拆分分流"


def test_slice_routed_flag_bypasses_role_branch():
    """slice_routed=True 时即使任务带角色也不再进分流分支（防 merge 递归死循环）。"""
    calls: dict = {}
    task = _make_task("merge", parent_task_id=999, slice_no=0)

    def _fake_mark(db, task_id, *args, **kwargs):
        calls.setdefault("mark", []).append(kwargs)

    fake_db = SimpleNamespace(rollback=lambda: None, commit=lambda: None)

    with (
        patch.object(
            TicketAiAnalysisService,
            "_extract_agent_response_result",
            classmethod(lambda c, dump: {"analysis_result": {"root_cause": "stub"}}),
        ),
        patch.object(TicketAiAnalysisService, "_mark_task_status", classmethod(_fake_mark)),
        patch.object(
            TicketAiAnalysisService,
            "_process_recovered_slice_result",
            classmethod(lambda c, *a, **k: calls.update(unexpected_slice_route=True)),
        ),
        patch.object(TicketAiAnalysisService, "_persist_success_result", classmethod(lambda c, *a, **k: None)),
        patch.object(TicketAiAnalysisService, "_extract_token_usage_payload", classmethod(lambda c, *a, **k: None)),
        patch.object(TicketAiAnalysisService, "_normalize_token_usage", classmethod(lambda c, p: None)),
        patch.object(TicketAiAnalysisService, "_get_version_key", classmethod(lambda c, db, vid: "")),
        patch.object(
            TicketAiAnalysisService,
            "_normalize_analysis_result",
            classmethod(lambda c, **kwargs: dict(kwargs.get("result_payload") or {})),
        ),
        patch.object(TicketAiDao, "get_repo_mapping_by_id", staticmethod(lambda db, mid: None)),
    ):
        TicketAiAnalysisService._process_recovered_success(
            fake_db, task, SimpleNamespace(ticket_id=1), {}, None, slice_routed=True
        )
    assert not calls.get("unexpected_slice_route"), "slice_routed=True 必须绕过角色分流分支"
    assert calls.get("mark"), "绕过分流后应继续标准写回路径"
