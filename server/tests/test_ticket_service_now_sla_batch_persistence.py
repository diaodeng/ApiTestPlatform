"""SLA 真实 ORM 批量读写、轮转投影、事务边界与缓存回归。"""

from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import create_engine, event
from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_bitable_writeback_dao import BitableWritebackState, TicketBitableWritebackDao
from modules.ticket.dao.ticket_service_now_sla_dao import TicketServiceNowSlaDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.service.sync.ticket_service_now_sla_persistence_service import (
    TicketServiceNowSlaPersistenceService as Persistence,
)
from modules.ticket.service.sync.ticket_service_now_sla_service import TicketServiceNowSlaService
from modules.ticket.service.sync.ticket_service_now_sla_writeback_service import (
    TicketServiceNowSlaWritebackBatchResult,
    TicketServiceNowSlaWritebackResult,
    TicketServiceNowSlaWritebackService,
)
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.util.ticket_service_now_sla_util import (
    ResolutionSla,
    SlaRefreshCandidate,
    snow_source_identity,
)
from modules.ticket.util.ticket_service_now_table_api_util import ServiceNowTableApiUtil


@pytest.fixture
def db():
    """使用真实 SQLite 工单表与 SQL/事务计数，隔离网络和生产数据。"""
    engine = create_engine("sqlite://")
    Ticket.__table__.create(engine)
    session = Session(engine, expire_on_commit=False)
    try:
        yield session
    finally:
        session.close()
        engine.dispose()


def insert_tickets(db, count=3):
    """构造独立来源与旧 SLA、其他 JSON 域，便于验证仅更新本域。"""
    candidates = []
    for index in range(1, count + 1):
        sys_id = f"{index:032x}"
        no = f"INC{index:07d}"
        attempted_at = f"2026-12-01T00:{index // 60:02d}:{index % 60:02d}"
        extra = {
            "service_now_pull": {"table": "incident", "recordId": sys_id},
            "external_field_mapping": {"resolutionBusinessTimeLeft": "old time", "other": "keep"},
            "service_now_sla": {"businessTimeLeft": "old time", "lastAttemptAt": attempted_at},
            "other_domain": {"value": index},
        }
        db.add(Ticket(ticket_id=index, ticket_no=no, title="SLA", extra_data=extra))
        candidates.append(SlaRefreshCandidate(
            index, no, "incident", sys_id, snow_source_identity(extra), attempted_at,
        ))
    db.commit()
    return candidates


def zero_sla(candidate):
    """明确零秒是有效值，只有没有适用记录时才允许清空。"""
    return ResolutionSla(
        sys_id=f"sla-{candidate.ticket_id}", task_id=candidate.sys_id, name="Resolution", active=True,
        stage="in_progress", start_time="2026-12-01 00:00:00", updated_time="2026-12-02 00:00:00",
        business_time_left="0",
    )


def sql_stats(db):
    """只计实际 SQL 和提交，不记录业务值。"""
    statements = []
    commits = []

    @event.listens_for(db.get_bind(), "before_cursor_execute")
    def capture(_conn, _cursor, statement, _params, _context, executemany):
        statements.append((statement.lower(), executemany))

    @event.listens_for(db, "after_commit")
    def capture_commit(_session):
        commits.append(True)

    return statements, commits


def test_candidate_projection_reads_only_identity_and_rotation(db):
    """查询来源/编号兼容 legacy，只返回 JSON 路径投影，不加载整个工单。"""
    candidates = insert_tickets(db)
    first = db.get(Ticket, 1)
    extra = dict(first.extra_data)
    extra["service_now_pull"] = {}
    extra["external_sync"] = {"source": {"system": "snow_pull", "recordId": candidates[0].sys_id}}
    first.extra_data = extra
    db.commit()
    statements, commits = sql_stats(db)
    rows = TicketServiceNowSlaDao.list_matching_tickets(
        db, record_ids=[candidates[0].sys_id], ticket_nos=[candidates[1].ticket_no],
    )
    assert {row.ticket_id for row in rows} == {1, 2}
    item = next(row for row in rows if row.ticket_id == 1)
    assert item.source_identity == snow_source_identity(extra)
    assert item.last_attempt_at == "2026-12-01T00:00:01"
    assert len(statements) == 1 and "json_extract" in statements[0][0]
    assert "ticket.extra_data as" not in statements[0][0]
    assert not commits


def test_batch_refresh_uses_one_select_one_executemany_one_commit(db):
    """三张工单同批保存，完整新值及其他域保留，网络返回使用脱离 ORM 的快照。"""
    candidates = insert_tickets(db)
    statements, commits = sql_stats(db)
    selected = {item.sys_id: zero_sla(item) for item in candidates}
    selected[candidates[-1].sys_id] = None
    refreshed, failures = Persistence.refresh_batch(db, candidates, selected, dry_run=False)
    assert len(refreshed) == 3 and failures == []
    assert len(commits) == 1
    assert len([sql for sql, _ in statements if sql.startswith("select")]) == 1
    writes = [(sql, many) for sql, many in statements if sql.startswith("update")]
    assert len(writes) == 1 and writes[0][1]
    assert not db.in_transaction()
    db.expire_all()
    for item in candidates:
        extra = db.get(Ticket, item.ticket_id).extra_data
        expected = None if item.ticket_id == 3 else "0"
        assert extra["external_field_mapping"]["resolutionBusinessTimeLeft"] == expected
        assert extra["external_field_mapping"]["other"] == "keep"
        assert extra["other_domain"]["value"] == item.ticket_id


def test_source_changed_isolated_and_failure_keeps_old_sla(db):
    """并发来源改变的单既不更新成功值也不写错误留痕；同批合法单继续。"""
    candidates = insert_tickets(db)
    changed = db.get(Ticket, 2)
    changed.extra_data = {**changed.extra_data, "service_now_pull": {"recordId": "b" * 32, "table": "incident"}}
    db.commit()
    refreshed, failures = Persistence.refresh_batch(
        db, candidates, {item.sys_id: zero_sla(item) for item in candidates}, dry_run=False,
    )
    assert [item.ticket_id for item in refreshed] == [1, 3]
    assert [failure.candidate.ticket_id for failure in failures] == [2]
    Persistence.save_failures(db, failures)
    db.expire_all()
    assert db.get(Ticket, 2).extra_data["service_now_sla"]["businessTimeLeft"] == "old time"
    assert "error" not in db.get(Ticket, 2).extra_data["service_now_sla"]


def test_commit_failure_rolls_back_whole_batch_and_failure_trace_is_batched(db, monkeypatch):
    """即使 flush 已发送多条更新，提交异常也回滚整批并禁止使用预览结果回写。"""
    candidates = insert_tickets(db)
    original = db.commit

    def fail_commit():
        db.flush()
        raise RuntimeError("commit failed")

    monkeypatch.setattr(db, "commit", fail_commit)
    refreshed, failures = Persistence.refresh_batch(
        db, candidates, {item.sys_id: zero_sla(item) for item in candidates}, dry_run=False,
    )
    assert refreshed == []
    assert len(failures) == 3
    assert {item.phase for item in failures} == {"ticket_refresh_batch_failed"}
    monkeypatch.setattr(db, "commit", original)
    statements, commits = sql_stats(db)
    Persistence.save_failures(db, failures)
    assert len(commits) == 1
    assert len([sql for sql, _ in statements if sql.startswith("select")]) == 1
    assert len([sql for sql, _ in statements if sql.startswith("update")]) == 1
    for item in candidates:
        extra = db.get(Ticket, item.ticket_id).extra_data
        assert extra["service_now_sla"]["businessTimeLeft"] == "old time"
        assert extra["service_now_sla"]["error"] == "commit failed"


def test_dry_run_reads_current_data_without_writing(db):
    """演练也使用最新快照计算差异，结束读事务并且零 UPDATE。"""
    candidates = insert_tickets(db)
    statements, commits = sql_stats(db)
    refreshed, failures = Persistence.refresh_batch(
        db, candidates, {item.sys_id: zero_sla(item) for item in candidates}, dry_run=True,
    )
    assert len(refreshed) == 3 and failures == []
    assert not db.in_transaction()
    assert not commits
    assert all(not sql.startswith("update") for sql, _ in statements)
    assert db.get(Ticket, 1).extra_data["service_now_sla"]["businessTimeLeft"] == "old time"


def test_cache_saves_only_changes_with_one_batch_commit(db):
    """重复定位缓存无差异时跳过更新，仍保留其他 JSON 域。"""
    candidates = insert_tickets(db)
    writes = [
        BitableWritebackState(item.ticket_id, item.ticket_no, {"recordId": str(item.ticket_id),
                                                              "appToken": "app", "tableId": "table"})
        for item in candidates
    ]
    statements, commits = sql_stats(db)
    TicketBitableWritebackDao.save_states(db, writes)
    assert len(commits) == 1
    assert len([sql for sql, _ in statements if sql.startswith("update")]) == 1
    statements.clear()
    commits.clear()
    TicketBitableWritebackDao.save_states(db, writes)
    assert not commits and not db.in_transaction()
    assert not any(sql.startswith("update") for sql, _ in statements)
    assert db.get(Ticket, 1).extra_data["other_domain"] == {"value": 1}


def test_full_refresh_120_tickets_three_transactions_and_network_outside_locks(db, monkeypatch):
    """调度真实入口跑完完整候选查询、三批本地写入和飞书回执。"""
    candidates = insert_tickets(db, 120)
    statements, commits = sql_stats(db)
    config = {
        "snowPull": {
            "instanceUrl": "https://snow.example.com",
            "credentialBindingId": "4",
            "tables": [{"table": "incident", "enabled": True, "queryOverride": "state=2"}],
            "resolutionSla": {"enabled": True, "dryRun": False, "batchSize": 50, "maxTickets": 120},
        }
    }
    monkeypatch.setattr(TicketSyncConfigService, "load_sync_config_sync", lambda _db: config)
    monkeypatch.setattr(
        "modules.ticket.service.sync.ticket_service_now_sla_service.CredentialResolveService."
        "resolve_http_headers_sync", lambda *args, **kwargs: {},
    )

    def request(**kwargs):
        """远端模拟必须在数据库事务结束后调用。"""
        assert not db.in_transaction()
        if kwargs["table"] == "incident":
            return [
                {"sys_id": item.sys_id, "number": item.ticket_no, "state": "In Progress"}
                for item in candidates
            ], False
        assert kwargs["table"] == "task_sla"
        identifiers = kwargs["query"].removeprefix("taskIN").split("^")[0].split(",")
        assert len(identifiers) <= 50
        return [
            {
                "sys_id": f"sla-{identifier}", "task": identifier, "sla": "Resolution", "active": "true",
                "stage": "in_progress", "start_time": "2026-12-01 00:00:00",
                "sys_updated_on": "2026-12-01 00:00:00", "business_time_left": "0",
            }
            for identifier in identifiers
        ], False

    async def writeback(**kwargs):
        """本地每批已经持久化，随后回写当前批不持有数据库锁。"""
        assert not db.in_transaction()
        return TicketServiceNowSlaWritebackBatchResult(by_ticket_id={
            item.ticket_id: TicketServiceNowSlaWritebackResult(ticket_id=item.ticket_id, updated=True)
            for item in kwargs["requests"]
        })

    request_mock = MagicMock(side_effect=request)
    writeback_mock = AsyncMock(side_effect=writeback)
    monkeypatch.setattr(ServiceNowTableApiUtil, "request_list", request_mock)
    monkeypatch.setattr(TicketServiceNowSlaWritebackService, "write_batch_async", writeback_mock)
    result = TicketServiceNowSlaService.run_refresh_services(db)
    assert result["failedCount"] == 0
    assert result["refreshedCount"] == result["writebackCount"] == 120
    assert request_mock.call_count == 4
    assert [len(call.kwargs["requests"]) for call in writeback_mock.await_args_list] == [50, 50, 20]
    assert len(commits) == 3
    assert len([sql for sql, _ in statements if sql.startswith("update")]) == 3
