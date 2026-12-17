"""拆分层级终态、补偿扫描和同任务回落排队的离线回归测试。"""

from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_ai_dao import TicketAiDao
from modules.ticket.entity.do.ticket_do import TicketAiAnalysisTask
from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService
from modules.ticket.service.ai.ticket_ai_recovery_service import TicketAiRecoveryService
from modules.ticket.service.ai.ticket_ai_slice_service import TicketAiSliceService

ANALYSIS_MODULE = "modules.ticket.service.ai.ticket_ai_analysis_service"
RECOVERY_MODULE = "modules.ticket.service.ai.ticket_ai_recovery_service"


@pytest.fixture
def db():
    """仅创建任务表的内存库，不连接配置中的数据库。"""
    engine = create_engine("sqlite://")
    TicketAiAnalysisTask.__table__.create(engine)
    with Session(engine, expire_on_commit=False) as session:
        yield session
    engine.dispose()


@pytest.fixture(autouse=True)
def isolate_side_effects(monkeypatch):
    """禁用审计、索引和通知的外部副作用，所有断言只访问内存任务表。"""
    for name in ("_update_execution_record", "_log_task_step", "_notify_agent_task_canceled",
                 "_write_terminal_ai_message", "_finalize_sync_publish_after_ai"):
        monkeypatch.setattr(TicketAiAnalysisService, name, MagicMock())
    monkeypatch.setattr(f"{RECOVERY_MODULE}.TicketNotifyService.send_ticket_notification", MagicMock())
    monkeypatch.setattr(f"{RECOVERY_MODULE}.TicketDao.get_ticket_by_id_sync", lambda *a: None)
    monkeypatch.setattr(f"{ANALYSIS_MODULE}.TicketDao.add_event_sync", MagicMock())
    monkeypatch.setattr(f"{ANALYSIS_MODULE}.TicketDao.add_event", AsyncMock())
    monkeypatch.setattr(TicketAiAnalysisService, "_update_execution_record_async", AsyncMock())


def make_task(db, task_id, status="running", *, parent=None, slice_no=None, result=None, context=None):
    """创建字段齐全的最小任务实体，主任务默认保留规划角色。"""
    row = TicketAiAnalysisTask(
        task_id=task_id, ticket_id=1, version_id=1, project_id=1, status=status,
        parent_task_id=parent, slice_no=slice_no, analysis_result=result,
        analysis_context=context if context is not None else ({"sliceRole": "planning"} if parent is None else {}),
        request_fingerprint=f"fp-{task_id}", active_lock=f"fp-{task_id}" if status in ("running", "created") else None,
        error_message="测试错误" if status == "failed" else None,
    )
    db.add(row)
    db.commit()
    return row


def findings():
    """构造一条有效取证线索。"""
    return {"slices": [{"sliceNo": 1, "findings": [{"summary": "测试异常"}]}]}


def test_reopen_failed_parent_for_explicit_child_retry(db):
    """显式重试失败子任务时父任务重开；取消父任务不被重开。"""
    parent = make_task(db, 100, "failed")
    make_task(db, 101, "failed", parent=100, slice_no=1)
    assert TicketAiSliceService.reopen_parent_for_retry(db, 100)
    db.commit()
    assert parent.status == "running"
    assert parent.finished_at is None
    parent.status = "canceled"
    parent.finished_at = datetime.now()
    db.commit()
    assert not TicketAiSliceService.reopen_parent_for_retry(db, 100)
    assert parent.status == "canceled"


def test_reopen_failed_parent_does_not_reopen_fallback_parent(db):
    """普通分析回落父任务即使失败，也不通过层级重试方法改状态。"""
    parent = make_task(db, 100, "failed", context={})
    assert not TicketAiSliceService.reopen_parent_for_retry(db, parent.task_id)
    assert parent.status == "failed"


def test_all_failed_parent_finishes_and_repeated_callback_is_noop(db):
    """普通失败和契约失败全部终态后置败，重复聚合不更改结束时间。"""
    parent = make_task(db, 100)
    child = make_task(db, 101, "failed", parent=100, slice_no=1)
    make_task(db, 102, "failed", parent=100, slice_no=2)
    queue = MagicMock()
    TicketAiSliceService.finalize_task_terminal(db, child, queue_task=queue)
    assert parent.status == "failed"
    assert parent.active_lock is None
    finished_at = parent.finished_at
    TicketAiSliceService.finalize_task_terminal(db, child, queue_task=queue)
    assert parent.finished_at == finished_at
    queue.assert_not_called()


def test_mixed_children_create_one_merge_only(db):
    """部分失败仍以成功片创建一次汇总，重复回调不重复派发。"""
    parent = make_task(db, 100)
    make_task(db, 101, "success", parent=100, slice_no=1, result=findings())
    child = make_task(db, 102, "failed", parent=100, slice_no=2)
    queue = MagicMock()
    for _ in range(2):
        TicketAiSliceService.finalize_task_terminal(db, child, queue_task=queue)
    merges = [row for row in TicketAiDao.list_child_tasks(db, 100) if row.slice_no == 0]
    assert len(merges) == 1
    queue.assert_called_once_with(merges[0].task_id)
    assert parent.status == "running"
    assert parent.active_lock == "fp-100"
    assert parent.finished_at is None


@pytest.mark.parametrize("merge_status,parent_status", [("success", "success"), ("failed", "failed"),
                                                        ("canceled", "canceled")])
def test_merge_terminal_backfill_is_idempotent(db, merge_status, parent_status):
    """汇总成功/失败/取消回填同一终态；重复成功回调不累加 token。"""
    parent = make_task(db, 100)
    parent.total_token_count = 3
    make_task(db, 101, "success", parent=100, slice_no=1, result=findings())
    merge = make_task(db, 102, merge_status, parent=100, slice_no=0, result={"root_cause": "测试"})
    merge.total_token_count = 7
    db.commit()
    queue = MagicMock()
    TicketAiSliceService.finalize_task_terminal(db, merge, queue_task=queue)
    finished = parent.finished_at
    TicketAiSliceService.finalize_task_terminal(db, merge, queue_task=queue)
    assert parent.status == parent_status
    assert parent.finished_at == finished
    assert parent.active_lock is None
    if merge_status == "success":
        assert parent.total_token_count == 10
        assert parent.analysis_result == merge.analysis_result
    queue.assert_not_called()


def test_canceled_parent_ignores_late_success_and_cancels_active_children(db):
    """已取消父任务不被迟到成功覆盖，级联覆盖汇总与恢复等待任务。"""
    parent = make_task(db, 100, "canceled")
    child = make_task(db, 101, "pending_recovery", parent=100, slice_no=1)
    merge = make_task(db, 102, "running", parent=100, slice_no=0)
    success = make_task(db, 103, "success", parent=100, slice_no=2, result=findings())
    TicketAiSliceService.finalize_task_terminal(db, success, queue_task=MagicMock())
    assert parent.status == "canceled"
    assert child.status == merge.status == "canceled"
    assert child.finished_at is not None
    assert merge.active_lock is None
    assert success.status == "success"
    TicketAiSliceService.finalize_parent_on_merge_done(db, merge)
    assert parent.status == "canceled"


def test_child_cancel_cascades_siblings_and_merge(db):
    """取消单片同样结束父任务，并取消正在运行的汇总。"""
    parent = make_task(db, 100)
    child = make_task(db, 101, "canceled", parent=100, slice_no=1)
    sibling = make_task(db, 102, "pending_recovery", parent=100, slice_no=2)
    merge = make_task(db, 103, "running", parent=100, slice_no=0)
    TicketAiSliceService.finalize_task_terminal(db, child, queue_task=MagicMock())
    assert parent.status == sibling.status == merge.status == "canceled"


def test_zero_findings_fallback_ignores_repeated_child_callbacks(db):
    """父任务回落普通分析后，重复子任务回调不能再次改写或重新排队。"""
    parent = make_task(db, 100)
    child = make_task(db, 101, "success", parent=100, slice_no=1,
                      result={"slices": [{"sliceNo": 1, "findings": []}]})
    queue = MagicMock()
    TicketAiSliceService.finalize_task_terminal(db, child, queue_task=queue)
    TicketAiSliceService.finalize_task_terminal(db, child, queue_task=queue)
    assert parent.status == "created"
    assert "sliceRole" not in parent.analysis_context
    queue.assert_called_once_with(100)


def test_scanner_repairs_all_failed_and_completed_merge_without_pending_tasks(db):
    """既有扫描在没有 pending_recovery 时仍补偿漏聚合和漏回填。"""
    parent = make_task(db, 100)
    make_task(db, 101, "failed", parent=100, slice_no=1)
    merged_parent = make_task(db, 200)
    make_task(db, 201, "success", parent=200, slice_no=1, result=findings())
    make_task(db, 202, "success", parent=200, slice_no=0, result={"root_cause": "恢复结论"})
    summary = TicketAiRecoveryService.scan_pending_recovery_tasks(db)
    assert summary["scanned"] == 0
    assert summary["sliceScanned"] == summary["sliceRepaired"] == 2
    assert parent.status == "failed"
    assert merged_parent.status == "success"
    again = TicketAiRecoveryService.scan_pending_recovery_tasks(db)
    assert again["sliceScanned"] == 0


def test_scan_query_is_bounded_and_excludes_plain_or_active_families(db):
    """普通任务、尚在执行和已回落的父任务不进入补偿候选，单轮有固定上限。"""
    make_task(db, 1, context={})
    make_task(db, 10)
    make_task(db, 11, "running", parent=10, slice_no=1)
    make_task(db, 20, context={})
    make_task(db, 21, "failed", parent=20, slice_no=1)
    for task_id in range(100, 110, 2):
        make_task(db, task_id)
        make_task(db, task_id + 1, "failed", parent=task_id, slice_no=1)
    rows = TicketAiDao.list_incomplete_slice_parent_tasks(db, limit=2)
    assert [row.task_id for row in rows] == [100, 102]


def test_recovery_expiry_aggregates_parent_once(db):
    """恢复超期失败先提交再聚合；重复超期处理不重复写审计。"""
    parent = make_task(db, 100)
    child = make_task(db, 101, "pending_recovery", parent=100, slice_no=1)
    TicketAiRecoveryService._mark_recovery_expired(db, child)
    finished_at = parent.finished_at
    TicketAiRecoveryService._mark_recovery_expired(db, child)
    assert child.error_code == "AI_RECOVERY_DEADLINE_EXCEEDED"
    assert child.status == parent.status == "failed"
    assert parent.finished_at == finished_at
    TicketAiAnalysisService._update_execution_record.assert_called_once()


@pytest.mark.parametrize("payload", [{"status": "ok", "findingCount": 1}, {"slices": []},
                                     {"slices": [None]}, {"slices": [{"findings": "wrong"}]}])
def test_recovered_forensic_ack_cannot_be_success(db, payload):
    """补交的成功信封不替代 findings 结构契约，非法产物必须置败并聚合。"""
    parent = make_task(db, 100)
    child = make_task(db, 101, "pending_recovery", parent=100, slice_no=1)
    TicketAiAnalysisService._process_recovered_slice_result(
        db, child, SimpleNamespace(ticket_id=1), {}, {}, payload, "forensic", None
    )
    assert child.status == parent.status == "failed"
    assert child.error_code == "AI_SLICE_FINDINGS_INVALID"
    assert child.analysis_result is None


def test_recovered_valid_empty_findings_remain_valid(db, monkeypatch):
    """合法的空 findings 不等于缺失文件，仍走既有零线索回落规则。"""
    parent = make_task(db, 100)
    child = make_task(db, 101, "pending_recovery", parent=100, slice_no=1)
    payload = {"slices": [{"sliceNo": 1, "findings": []}]}
    queue = MagicMock()
    monkeypatch.setattr(TicketAiAnalysisService, "queue_task_after_active", queue)
    TicketAiAnalysisService._process_recovered_slice_result(
        db, child, SimpleNamespace(ticket_id=1), {}, {}, payload, "forensic", None
    )
    assert child.status == "success"
    assert parent.status == "created"
    queue.assert_called_once_with(100)


def test_fallback_requeues_only_after_active_is_released(db, monkeypatch):
    """同任务延迟请求合并为一次；普通 queue 在 active 期间仍保持去重。"""
    service = TicketAiAnalysisService
    task = make_task(db, 100, "created")
    observer = MagicMock()
    monkeypatch.setattr(f"{ANALYSIS_MODULE}.get_task_memory_observer", lambda: observer)
    monkeypatch.setattr(f"{ANALYSIS_MODULE}.SessionLocal", lambda: db)
    monkeypatch.setattr(service, "_acquire_server_concurrency_gate", lambda *a: None)
    monkeypatch.setattr(service, "_release_server_concurrency_gate", lambda *a: None)
    executor = MagicMock()
    monkeypatch.setattr(service, "_executor", executor)
    monkeypatch.setattr(service, "_active_task_ids", {100})
    monkeypatch.setattr(service, "_deferred_task_ids", set())

    def process_one_round(session, task_id):
        """模拟规划回落的多次重排请求，确认尚未提交新的线程任务。"""
        service.queue_task(task_id)
        service.queue_task_after_active(task_id)
        service.queue_task_after_active(task_id)
        executor.submit.assert_not_called()
        assert task_id in service._active_task_ids
        assert task.status == "created"

    monkeypatch.setattr(service, "_process_task", process_one_round)
    service._run_task(100)
    executor.submit.assert_called_once_with(service._run_task, 100)
    assert service._deferred_task_ids == set()
    assert service._active_task_ids == {100}


def test_contract_exception_thread_exit_finishes_parent(db, monkeypatch):
    """大 try 外契约异常已经置败时，线程 finally 仍完成父任务收尾。"""
    parent = make_task(db, 100)
    child = make_task(db, 101)
    child.parent_task_id = 100
    child.slice_no = 1
    db.commit()
    service = TicketAiAnalysisService
    monkeypatch.setattr(f"{ANALYSIS_MODULE}.SessionLocal", lambda: db)
    monkeypatch.setattr(f"{ANALYSIS_MODULE}.get_task_memory_observer", MagicMock())
    monkeypatch.setattr(service, "_acquire_server_concurrency_gate", lambda *a: None)
    monkeypatch.setattr(service, "_release_server_concurrency_gate", lambda *a: None)
    monkeypatch.setattr(service, "_active_task_ids", {101})
    monkeypatch.setattr(service, "_deferred_task_ids", set())

    def contract_failure(session, task_id):
        """按真实契约组装失败路径先置败提交，再抛异常。"""
        service._mark_task_status(session, task_id, status="failed", status_desc="契约失败",
                                  error_code="AI_SLICE_CONTRACT_ASSEMBLE_ERROR", finished_at=datetime.now())
        session.commit()
        raise ValueError("契约组装失败")

    monkeypatch.setattr(service, "_process_task", contract_failure)
    service._run_task(101)
    assert parent.status == "failed"
    assert child.error_code == "AI_SLICE_CONTRACT_ASSEMBLE_ERROR"
    assert service._active_task_ids == set()


@pytest.mark.asyncio
async def test_async_cancel_uses_sync_adapted_session_and_aggregates(db, monkeypatch):
    """异步取消通过 run_sync 操作同步适配会话，不把 AsyncSession 交给同步 DAO。"""
    parent = make_task(db, 100)
    child = make_task(db, 101, parent=100, slice_no=1,
                      context={"selectedAgentCode": "test-agent"})
    async_db = MagicMock()
    async_db.commit = AsyncMock(side_effect=db.commit)
    async_db.run_sync = AsyncMock(side_effect=lambda callback: callback(db))
    monkeypatch.setattr(TicketAiDao, "get_task_by_id_async", AsyncMock(return_value=child))

    async def mark_async(_session, task_id, **fields):
        """写入真实内存任务行，模拟异步 DAO 更新后的对象状态。"""
        TicketAiAnalysisService._mark_task_status(db, task_id, **fields)

    monkeypatch.setattr(TicketAiAnalysisService, "_mark_task_status_async", mark_async)
    user = SimpleNamespace(user=SimpleNamespace(user_id=1, user_name="tester"))
    response = await TicketAiAnalysisService.cancel_analysis_task_services_async(async_db, 1, 101, user)
    assert response.is_success
    assert child.status == parent.status == "canceled"
    async_db.run_sync.assert_awaited_once()
    TicketAiAnalysisService._notify_agent_task_canceled.assert_called_once_with("test-agent", 101)


@pytest.mark.asyncio
@pytest.mark.parametrize("use_async", [False, True])
@pytest.mark.parametrize("parent_status", ["failed", "canceled"])
async def test_explicit_merge_retry_reopens_only_failed_parent(db, monkeypatch, use_async, parent_status):
    """同步和异步显式汇总重试均重开失败父任务，随后成功可回填；取消父保持取消。"""
    service = TicketAiAnalysisService
    parent = make_task(db, 100, parent_status)
    make_task(db, 101, "success", parent=100, slice_no=1, result=findings())
    merge = make_task(db, 102, "failed", parent=100, slice_no=0)
    merge.request_fingerprint = None
    db.commit()
    ticket = SimpleNamespace(ticket_id=1, ticket_no="TEST-1")
    user = SimpleNamespace(user=SimpleNamespace(user_id=1, user_name="tester"))
    monkeypatch.setattr(f"{ANALYSIS_MODULE}.TicketDao.get_ticket_by_id_sync", lambda *a: ticket)
    monkeypatch.setattr(f"{ANALYSIS_MODULE}.TicketDao.get_ticket_by_id", AsyncMock(return_value=ticket))
    monkeypatch.setattr(service, "_resolve_task_attempt_no", lambda *a: 1)
    monkeypatch.setattr(service, "_resolve_task_attempt_no_async", AsyncMock(return_value=1))
    monkeypatch.setattr(service, "_build_execution_payload", lambda **k: {})
    monkeypatch.setattr(f"{ANALYSIS_MODULE}.AiTaskExecutionDao.add_ai_task_execution_dao",
                        lambda *a: SimpleNamespace(execution_id=500))
    monkeypatch.setattr(f"{ANALYSIS_MODULE}.AiTaskExecutionDao.add_ai_task_execution_dao_async",
                        AsyncMock(return_value=SimpleNamespace(execution_id=500)))
    queue = MagicMock()
    monkeypatch.setattr(service, "queue_task", queue)
    if use_async:
        adapted_db = MagicMock()
        adapted_db.commit = AsyncMock(side_effect=db.commit)
        adapted_db.run_sync = AsyncMock(side_effect=lambda callback, *args: callback(db, *args))
        monkeypatch.setattr(TicketAiDao, "get_task_by_id_async", AsyncMock(return_value=merge))
        monkeypatch.setattr(
            TicketAiDao,
            "update_task_async",
            AsyncMock(side_effect=lambda _, task_id, fields: TicketAiDao.update_task(db, task_id, fields)),
        )
        response = await service.retry_analysis_task_services_async(adapted_db, 1, 102, user)
        adapted_db.run_sync.assert_awaited_once()
    else:
        response = service.retry_analysis_task_services(db, 1, 102, user)
    assert response.is_success
    assert merge.status == "created"
    assert parent.status == ("running" if parent_status == "failed" else "canceled")
    queue.assert_called_once_with(102)
    merge.status = "success"
    merge.analysis_result = {"root_cause": "重试后成功"}
    db.commit()
    TicketAiSliceService.finalize_task_terminal(db, merge, queue_task=MagicMock())
    assert parent.status == ("success" if parent_status == "failed" else "canceled")
