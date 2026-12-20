"""直连生命周期跨入口测试，使用内存数据库和模拟外部响应。"""

from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_dao import _handling_scope_filter
from modules.ticket.dao.ticket_service_now_reconcile_dao import TicketServiceNowReconcileDao
from modules.ticket.dao.ticket_sg_tracking_dao import TicketSgTrackingDao
from modules.ticket.entity.do.ticket_do import Ticket, TicketStatusHistory
from modules.ticket.service.sync import ticket_sync_service as sync
from modules.ticket.service.sync.ticket_assignment_decision_service import TicketAssignmentDecisionService
from modules.ticket.service.sync.ticket_assignment_rule_service import TicketAssignmentRuleService
from modules.ticket.service.sync.ticket_handling_service import TicketHandlingService
from modules.ticket.service.sync.ticket_pull_snapshot_service import TicketPullSnapshotService
from modules.ticket.service.sync.ticket_service_now_reconcile_service import TicketServiceNowReconcileService
from modules.ticket.service.sync.ticket_sg_otrs_open_pull_service import TicketSgOtrsOpenPullService
from modules.ticket.service.sync.ticket_sg_otrs_session_service import TicketSgOtrsSessionService
from modules.ticket.service.sync.ticket_sg_pull_service import TicketSgPullService
from modules.ticket.service.sync.ticket_sg_tracking_service import SgCandidate, TicketSgTrackingService
from modules.ticket.service.sync.ticket_snow_bitable_writeback_service import TicketSnowBitableWritebackService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.util.ticket_external_sla_util import sla_fields, ticket_type_fields
from modules.ticket.util.ticket_service_now_sla_util import business_time_left_to_seconds

RULES = {
    "handlingMode": "external",
    "requiredExternalStatuses": ["Open"],
    "resolvedExternalStatuses": ["Closed", "transfered"],
}


@pytest.fixture
def db():
    """每次独立建表，关闭后不保留任何数据。"""
    engine = create_engine("sqlite://")
    Ticket.__table__.create(engine)
    TicketStatusHistory.__table__.create(engine)
    with Session(engine) as session:
        yield session
    engine.dispose()


def tracked(db, scene="sg_pull"):
    """建立已有人员、已有外部快照的在办工单。"""
    ticket = Ticket(
        ticket_id=1,
        ticket_no="001",
        title="test",
        status="processing",
        del_flag="0",
        current_assignee_id=42,
        current_assignee_name="A",
        extra_data={
            "external_sync": {"sourceSystem": scene, "revision": 1},
            "sg_otrs_pull" if scene == "sg_pull" else "service_now_pull": {"recordId": "1", "snapshotHash": "h"},
            "external_field_mapping": {"ticketStatus": "Open", "customerExternalStatus": "Open"},
        },
    )
    db.add(ticket)
    db.commit()
    return ticket


@pytest.mark.parametrize(
    "state,existing,expected",
    [
        ("open", True, "clear"),
        ("OPEN", False, "keep"),
        ("closed", True, "keep"),
        ("Closed", False, "write"),
        ("", True, "keep"),
        ("other", True, "keep"),
    ],
)
def test_external_rules(state, existing, expected):
    """人工内部状态不参与解决时间判定。"""
    now = datetime.now()
    ticket = SimpleNamespace(status="resolved", resolved_at=now if existing else None)
    updates = {}
    TicketHandlingService.apply(ticket, {"ticketStatus": state}, RULES, [], updates, now)
    assert updates == {"clear": {"resolved_at": None}, "write": {"resolved_at": now}, "keep": {}}[expected]


def test_conflict_and_legacy():
    """冲突不写，兼容模式仍允许外部转组覆盖原始进行中。"""
    conflict = {**RULES, "requiredExternalStatuses": ["closed"]}
    assert TicketHandlingService.evaluate({"ticketStatus": "Closed"}, conflict, []).required is None
    fields = {"ticketStatus": "Open", "customerExternalStatus": "transfered", "externalGroupInScope": False}
    assert TicketHandlingService.evaluate(fields, {"resolvedStatuses": ["closed"]}, []).required is False
    assert TicketHandlingService.evaluate(fields, {"resolvedStatuses": []}, []).required is None


@pytest.mark.parametrize("scene", ["snow_pull", "sg_pull"])
def test_transfer_and_same_snapshot_return(db, scene):
    """不可见只变客户状态，转回同一业务快照也能重新清空时间。"""
    ticket = tracked(db, scene)
    incoming = ticket.extra_data
    if scene == "snow_pull":
        TicketServiceNowReconcileService._mark_transferred(
            db,
            {"ticketId": 1, "ticketNo": "001"},
            RULES,
            [],
            {},
        )
        db.commit()
        incoming["external_field_mapping"]["externalGroupInScope"] = True
    else:
        TicketSgTrackingService._persist(db, SgCandidate(1, "001", "1", 1), "transfered", "", RULES, {}, [])
        assert not TicketSgTrackingDao.candidates(db, terminal=[], limit=10)
    assert ticket.resolved_at and ticket.status == "processing" and ticket.current_assignee_id == 42
    assert ticket.extra_data["external_field_mapping"]["ticketStatus"] == "Open"
    assert ticket.extra_data["external_field_mapping"]["customerExternalStatus"] == "transfered"
    with patch.object(TicketSyncConfigService, "load_sync_config_sync", return_value={}):
        TicketPullSnapshotService.refresh(db, ticket, scene, incoming, RULES)
        assert ticket.resolved_at is None
        assert ticket.status == "handle_one"
        assert ticket.extra_data["internal_status_sync"]["reentryCount"] == 1
        assert db.query(TicketStatusHistory).count() == 1
        assert ticket.extra_data["external_field_mapping"]["handlingRequired"] is True
        TicketPullSnapshotService.refresh(
            db, ticket, scene, incoming, {**RULES, "requiredExternalStatuses": [], "resolvedExternalStatuses": ["Open"]}
        )
        assert ticket.resolved_at


@pytest.mark.parametrize(
    "body,visible",
    [
        ("TicketNumber;State\n", False),
        ("TicketNumber;State\n1;Open", True),
        ("<html>Login</html>", None),
        ("bad header", None),
        ("TicketNumber;State\n77;Open", None),
    ],
)
def test_exact_sg_search(body, visible):
    """无窗口按号反查，异常结果不会伪造转出。"""
    client = Mock()
    client.post.return_value = httpx.Response(200, text=body)
    if visible is None:
        with pytest.raises(RuntimeError):
            TicketSgOtrsOpenPullService.visible_by_number(client, "", "example.test", "001")
    else:
        assert TicketSgOtrsOpenPullService.visible_by_number(client, "", "example.test", "001") is visible
    request = client.post.call_args.kwargs["content"]
    assert "TicketNumber=001" in request and "TimeSearchType" not in request and "States=" not in request


def test_sg_clock_without_remote_updates(db):
    """未进入增量窗口的 SG 单也更新本地倒计时，不触发全量处理。"""
    ticket = tracked(db)
    due = datetime.now(timezone.utc) - timedelta(hours=1)
    ticket.extra_data = {**ticket.extra_data, "external_field_mapping": {"slaDueAt": due.isoformat()}}
    db.commit()
    result = TicketSgTrackingService.run(db, pull={"dryRun": False}, config={}, cookie="", seen=set())
    assert result["refreshed"] == 1
    fields = ticket.extra_data["external_field_mapping"]
    assert fields["slaRemainingSeconds"] <= -3600 and fields["slaCountdown"].startswith("-")
    assert fields["slaOverdue"] and ticket.current_assignee_id == 42


@pytest.mark.parametrize(
    "who",
    [
        {"current_assignee_id": 2},
        {"current_assignee_name": "A"},
        {"extra_data": {"assignment_identity": {"currentAssignee": {"email": "a@test.invalid"}}}},
    ],
)
def test_roles_fill_only(who):
    """已有人时不触发该角色选人，其他空角色可以补齐。"""
    rule = {"condition": "", "currentAssignee": {"userId": 3}, "firstLine": {"userId": 4}}
    with patch.object(
        TicketAssignmentRuleService, "resolve_ticket_assignment_person", return_value={"userId": 4, "name": "new"}
    ) as pick:
        result = TicketAssignmentDecisionService.decide(
            Mock(),
            assignment_config={"enabled": True, "rules": [rule]},
            condition_fields={},
            existing_ticket=SimpleNamespace(**who),
            direct_pull=True,
        )
    assert set(result.assignment["roles"]) == {"firstLine"}
    assert pick.call_count == 1


def test_sla_format():
    """秒数、超期、日期类型正确，保留零值。"""
    now = datetime.now(timezone.utc)
    data = sla_fields(due=now, seconds=0, fetched=now, raw="0", name="test", business=True)
    assert data["slaRemainingSeconds"] == 0 and data["slaCountdown"] == "0d 00h 00m 00s"
    assert data["slaOverdue"] is None and data["slaDueAtEstimated"] is True
    assert TicketSnowBitableWritebackService._convert_date("12/17/2026 15:55")
    assert ticket_type_fields("sc_task")["externalTicketType"] == "service_request"
    assert business_time_left_to_seconds("1 Hour 2 Minutes") == 3720


def test_sg_tracking_real_path(db):
    """实测轮转、按号结果、演练与写库之间的关系。"""
    ticket = tracked(db)
    pull = {**RULES, "reconcileEnabled": True, "host": "example.test", "timeoutSec": 5, "dryRun": True}
    client = Mock()
    client.post.return_value = httpx.Response(200, text="TicketNumber;State\n")
    with patch.object(
        TicketSgOtrsSessionService, "build_http_client", autospec=True, side_effect=lambda **_: nullcontext(client)
    ):
        for dry_run in [True, False]:
            pull["dryRun"] = dry_run
            result = TicketSgTrackingService.run(db, pull=pull, config={}, cookie="", seen=set())
            assert result["missing"] == 1 and not result["failed"]
            assert bool(ticket.resolved_at) != dry_run


@pytest.mark.parametrize("collision", [False, True])
def test_create_and_concurrent_retry(collision):
    """正常创建只选一次，唯一键冲突后重读赢家的人员，禁止复用失败请求的选人结果。"""
    existing = Ticket(ticket_id=1, ticket_no="1", status="processing", current_assignee_id=42)
    user = TicketSgPullService.build_system_current_user()
    obj = TicketSgPullService.build_sg_pull_sync_object(
        ticket_data=SimpleNamespace(
            ticket_no="1",
            ticket_id="1",
            article_id="1",
            host="example.test",
            title="test",
            title_full="test",
            queue="test",
            ticket_information={"State": "Open", "Queue": "Test"},
            customer_information={},
            email_content="test",
            attachments=[],
        ),
        pull_config={},
        config={},
        required_fields=["ticketNo"],
    )
    with (
        patch.object(sync, "TicketDao") as dao,
        patch.object(
            sync.TicketSyncConfigService, "load_sync_config_sync",
            return_value=TicketSyncConfigService.default_sync_config(),
        ),
        patch.object(sync.TicketSyncAutomationService, "detect_fields", return_value={}) as detect,
        patch.object(sync.TicketSyncCommentService, "sync_step_reason_comments", return_value={}),
        patch.object(sync.TicketService, "get_ticket_detail_services_sync", return_value={"ticketId": "1"}),
        patch.object(sync.TicketVersionService, "validate_ticket_version_ids_sync"),
    ):
        dao.get_ticket_by_no_sync.side_effect = [None, existing, existing]
        dao.get_ticket_for_update_sync.return_value = existing
        dao.get_ticket_by_id_sync.return_value = existing
        dao.add_ticket_sync.return_value = existing
        if collision:
            dao.add_ticket_sync.side_effect = IntegrityError("insert", {}, Exception("duplicate"))
        result = sync.TicketSyncService.sync_external_ticket(Mock(), obj, user, "sg_pull")
        assert result.is_success
        assert detect.call_count == 1 + int(collision)
        assert dao.add_status_history_sync.call_count == int(not collision)
        if collision:
            assert dao.update_ticket_sync.call_args.args[2]["current_assignee_id"] == 42
            dao.get_ticket_for_update_sync.assert_called_once()


@pytest.mark.parametrize("scene", ["snow_pull", "sg_pull"])
@pytest.mark.parametrize("required,scope", [(True, "required"), (False, "done"), (None, "unknown")])
def test_scope_and_candidates_prefer_external_facts(db, scene, required, scope):
    """内部已关闭但外部在办仍应入选，内部未关闭但无需处理的单应退出高频核验。"""
    ticket = tracked(db, scene)
    ticket.status = "closed" if required else "processing"
    ticket.extra_data = {
        **ticket.extra_data,
        "external_field_mapping": {"handlingRequired": required},
        "internal_status_sync": {"reentryCount": 1},
        "snowReconcile": {"lastCheckedAt": "2026-01-01T10:00:00"},
    }
    db.commit()
    for key in ("required", "done", "unknown", "returned"):
        assert db.query(Ticket).filter(_handling_scope_filter(key)).count() == int(key in {scope, "returned"})
    if scene == "sg_pull":
        rows = TicketSgTrackingDao.candidates(db, terminal=["closed"], limit=2)
    else:
        rows = TicketServiceNowReconcileDao.list_candidates(
            db, prefix="00", statuses=[], cutoff=None, legacy_enabled=False, limit=2,
            terminal_statuses=["closed"], terminal_cutoff="2026-01-01T09:00:00",
        )
    assert bool(rows) == (required is not False)
