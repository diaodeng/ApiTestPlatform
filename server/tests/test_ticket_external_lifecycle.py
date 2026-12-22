"""直连生命周期跨入口测试，使用内存数据库和模拟外部响应。"""

from contextlib import nullcontext
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, Mock, patch

import httpx
import pytest
from sqlalchemy import create_engine
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_dao import _handling_scope_filter
from modules.ticket.dao.ticket_service_now_reconcile_dao import SnowReconcileCandidate, TicketServiceNowReconcileDao
from modules.ticket.dao.ticket_sg_tracking_dao import SgCandidate, TicketSgTrackingDao
from modules.ticket.entity.do.ticket_do import Ticket, TicketStatusHistory
from modules.ticket.service.sync import ticket_sync_service as sync
from modules.ticket.service.sync.ticket_assignment_decision_service import TicketAssignmentDecisionService
from modules.ticket.service.sync.ticket_assignment_rule_service import TicketAssignmentRuleService
from modules.ticket.service.sync.ticket_bitable_record_locator_service import (
    BitableRecordLookupResult,
    BitableRecordMatch,
)
from modules.ticket.service.sync.ticket_handling_service import TicketHandlingService
from modules.ticket.service.sync.ticket_pull_rotation_service import TicketPullRotationService
from modules.ticket.service.sync.ticket_pull_snapshot_service import TicketPullSnapshotService
from modules.ticket.service.sync.ticket_resolution_service import ResolutionLookup, TicketResolutionService
from modules.ticket.service.sync.ticket_sg_otrs_open_pull_service import (
    SgOtrsOpenTicketEntry,
    TicketSgOtrsOpenPullService,
)
from modules.ticket.service.sync.ticket_sg_otrs_session_service import TicketSgOtrsSessionService
from modules.ticket.service.sync.ticket_sg_pull_service import TicketSgPullService
from modules.ticket.service.sync.ticket_sg_tracking_service import TicketSgTrackingService
from modules.ticket.service.sync.ticket_snow_bitable_writeback_service import TicketSnowBitableWritebackService
from modules.ticket.service.sync.ticket_snow_reconcile_observation_service import TicketSnowReconcileObservationService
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
    # 明确前态，只有真正跨过处理边界才能补当前时间或撤回旧值。
    TicketHandlingService.apply(ticket, {"ticketStatus": state}, RULES, [], updates, now, before=not existing)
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
        TicketSnowReconcileObservationService.apply_batch(
            db, candidates=[SnowReconcileCandidate(1, "001", "processing", True, None, 1, "", False)],
            records={}, table="incident", config={"snowPull": RULES},
        )
        incoming["external_field_mapping"]["externalGroupInScope"] = True
    else:
        TicketSgTrackingService.persist_batch(db, [SgCandidate(1, "001", "1", 1)],
                                              {1: ("transfered", "")}, RULES, {}, [])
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
        # 单纯修改名单没有发生真实流转，不能伪造解决时间。
        assert ticket.resolved_at is None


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
            TicketSgOtrsOpenPullService.state_by_number(client, "", "example.test", "001")
    else:
        state = TicketSgOtrsOpenPullService.state_by_number(client, "", "example.test", "001")
        assert state == ("Open" if visible else None)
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


def test_sn_candidate_min_age_independent_of_sla_update(db):
    """刚刷新 SLA 的历史转出单仍可按独立核验时间回查，缺失 handling 标识保留未知。"""
    old = (datetime.now() - timedelta(days=2)).isoformat()
    ticket = Ticket(ticket_id=1, ticket_no="INC1", title="t", status="processing",
                    extra_data={"external_sync": {"sourceSystem": "feishu_bitable_pull", "revision": 1},
                                "external_field_mapping": {
                                    "customerExternalStatus": "transfered", "ticketStatus": "Open"},
                                "snowReconcile": {"lastCheckedAt": old}})
    db.add(ticket)
    db.commit()
    rows = TicketServiceNowReconcileDao.list_candidates(
        db, prefix="INC", statuses=["processing"], cutoff=datetime.now() - timedelta(minutes=30),
        legacy_enabled=True, limit=5, terminal_statuses=["closed"],
        terminal_cutoff=(datetime.now() - timedelta(hours=24)).isoformat(),
    )
    assert len(rows) == 1 and rows[0].ticket_id == 1 and rows[0].handling_required is None


def test_sg_window_and_cursor_use_actual_change_time():
    """真实变更窗口及限量轮转不再反复命中首批。"""
    params = dict(TicketSgOtrsOpenPullService._build_search_payload(
        {"windowMinutes": 30, "windowOverlapMultiplier": 3},
    ))
    assert params["ChangeTimeSearchType"] == "TimePoint"
    assert params["TicketChangeTimePoint"] == "90"
    assert params["TicketChangeTimePointFormat"] == "minute"
    assert "TicketTimeNewerDate" not in params
    assert TicketSgOtrsOpenPullService._parse_ticket_csv("TicketNumber;State\n0001;Assigned") == [
        {"ticket_no": "0001", "state": "Assigned"},
    ]
    entries = [SgOtrsOpenTicketEntry(f"{i:04d}") for i in range(1, 6)]
    with patch.object(TicketPullRotationService, "_read_cursor", new_callable=AsyncMock, return_value="0004"):
        assert [row.ticket_no for row in TicketPullRotationService.select(entries, {}, 2)] == ["0003", "0002"]


def test_sg_search_payload_queue_whitelist():
    """队列白名单进 Queues 多值键；留空不追加任何队列参数。"""
    payload = TicketSgOtrsOpenPullService._build_search_payload(
        {"disableTimeWindow": True, "searchQueues": ["QueueA", "QueueB"], "searchStates": ["Closed"]}
    )
    pairs = payload
    assert pairs.count(("Queues", "QueueA")) == 1 and pairs.count(("Queues", "QueueB")) == 1
    assert ("States", "Closed") in pairs
    # 按号反查同款参数透传：白名单队列在按号查询时同样生效
    client = Mock()
    client.post.return_value = httpx.Response(200, text="TicketNumber;State\n")
    TicketSgOtrsOpenPullService.state_by_number(
        client, "", "example.test", "001", search_queues=["QueueA"]
    )
    request = client.post.call_args.kwargs["content"]
    assert "Queues=QueueA" in request and "TicketNumber=001" in request
    # 留空/None=不过滤（现行为不变）
    empty_payload = TicketSgOtrsOpenPullService._build_search_payload({"disableTimeWindow": True})
    assert not [pair for pair in empty_payload if pair[0] == "Queues"]


def test_sg_tracking_queue_whitelist_excludes_old_tickets(db):
    """白名单外队列的库内旧单不进核验候选，白名单内与空快照单保留。"""
    for no, queue in [("0001", "QueueA"), ("0002", "QueueB"), ("0003", "")]:
        db.add(Ticket(
            ticket_id=int(no), ticket_no=no, title=no, status="processing",
            extra_data={
                "external_sync": {"sourceSystem": "sg_pull", "revision": 1},
                "external_field_mapping": {
                    "ticketStatus": "Open", "customerExternalStatus": "Open", "ticketModle": queue},
                "sg_otrs_pull": {"recordId": str(int(no) - 1)},
            },
        ))
    db.commit()
    # 无白名单：全部候选（行为不变）
    rows = TicketSgTrackingDao.candidates(
        db, terminal=[], limit=10, include_observed_legacy=False, search_queues=None
    )
    assert {row.ticket_no for row in rows} == {"0001", "0002", "0003"}
    # 白名单 [QueueA]：QueueB 被剔除，空快照单保守放行
    rows = TicketSgTrackingDao.candidates(
        db, terminal=[], limit=10, include_observed_legacy=False, search_queues=["QueueA"]
    )
    assert {row.ticket_no for row in rows} == {"0001", "0003"}
    # visible/external 两分支同口径
    visible = TicketSgTrackingDao.visible_candidates(
        db, visible_states={"0001": "Open", "0002": "Open", "0003": "Open"},
        required_states=[], terminal=[], limit=10, search_queues=["QueueA"],
    )
    assert {item.number for item in visible} == {"0001", "0003"}
    external = TicketSgTrackingDao.external_candidates(
        db, visible={}, sheet=frozenset(), terminal=frozenset({"closed"}), limit=10,
        search_queues=["QueueA"],
    )
    assert {item.number for item in external} == {"0001", "0003"}
    # 倒计时圈定（clock=True）同样受白名单约束
    for row in db.query(Ticket).all():
        row.extra_data = {**row.extra_data, "external_field_mapping": {
            **row.extra_data["external_field_mapping"], "slaDueAt": "2026-12-22T00:00:00+00:00"}}
    db.commit()
    rows = TicketSgTrackingDao.candidates(db, terminal=[], limit=10, clock=True, search_queues=["QueueA"])
    assert {row.ticket_no for row in rows} == {"0001", "0003"}


def test_sg_visible_legacy_status_without_full_pull(db):
    """历史多维表格来源单按 CSV 状态核验，保留原来源和人员且不逐号访问详情。"""
    ticket = Ticket(ticket_id=2, ticket_no="0002", title="t", status="processing",
                    current_assignee_id=42, extra_data={
                        "external_sync": {"sourceSystem": "feishu_bitable_pull", "revision": 1},
                        "external_field_mapping": {
                            "ticketStatus": "In Progress", "customerExternalStatus": "In Progress"},
                    })
    db.add(ticket)
    db.commit()
    pull = {"dryRun": False, "reconcileEnabled": True, "reconcileLimit": 10,
            "timeoutSec": 5, "host": "example.test", "handlingMode": "external",
            "requiredExternalStatuses": ["Assigned", "In Progress"], "resolvedExternalStatuses": ["Closed"]}
    client = Mock()
    with patch.object(TicketSgOtrsSessionService, "build_http_client", return_value=nullcontext(client)):
        stats = TicketSgTrackingService.run(
            db, pull=pull, config={}, cookie="", seen=set(), visible_states={"0002": "Assigned"}
        )
    assert stats["checked"] == 1 and stats["failed"] == 0
    client.post.assert_not_called()
    assert ticket.extra_data["external_field_mapping"]["customerExternalStatus"] == "Assigned"
    assert ticket.extra_data["external_sync"]["sourceSystem"] == "feishu_bitable_pull"
    assert ticket.current_assignee_id == 42


RESOLUTION_MAPPING = {
    "ticketField": "resolved_at", "bitableField": "Done", "valueType": "date",
    "fillIfEmpty": False, "clearWhenEmpty": True,
}


@pytest.mark.parametrize("value,expected", [
    ("manual", datetime(2026, 1, 1, 10)), ("empty", datetime(2026, 1, 2, 11)),
    ("invalid", None), ("dry", None),
])
def test_resolution_reconcile(db, value, expected):
    """批量定位优先反补人工值，空列取本次来源日期，异常值和演练均不修改。"""
    ticket = tracked(db, "snow_pull")
    wb = {
        "enabled": True, "dryRun": False, "appToken": "app", "tableId": "table", "appId": "id",
        "appSecret": "secret", "lookup": {"bitableField": "Number", "ticketField": "ticket_no"},
        "fieldMappings": [RESOLUTION_MAPPING],
    }
    config = {"snowPull": {**RULES, "bitableWriteback": wb}}
    observations = TicketSnowReconcileObservationService.apply_batch(
        db, candidates=[SnowReconcileCandidate(1, "001", "processing", True, None, 1, "", False)],
        records={"001": {"state": "Closed", "resolved_at": "2026-01-02 11:00:00"}},
        table="incident", config=config,
    )
    assert ticket.resolved_at is None
    fields = {} if value == "empty" else {"Done": int(datetime(2026, 1, 1, 10).timestamp() * 1000)}
    if value == "invalid":
        fields["Done"] = "bad date"
    wb["dryRun"] = value == "dry"
    service = MagicMock()
    service.__aenter__ = AsyncMock(return_value=service)
    service.__aexit__ = AsyncMock()
    service.list_fields = AsyncMock(return_value=[{"field_name": "Done", "type": 5}])
    service.update_records = AsyncMock(return_value={"r": Mock(updated=True)})
    located = BitableRecordLookupResult(matches={"1": BitableRecordMatch("r", fields, False)})
    with patch(
        "modules.ticket.service.sync.ticket_snow_reconcile_writeback_service.BitableRecordService", return_value=service
    ), patch(
        "modules.ticket.service.sync.ticket_bitable_record_locator_service.TicketBitableRecordLocatorService.locate_records",
        new_callable=AsyncMock, return_value=located,
    ), patch(
        "modules.ticket.service.sync.ticket_snow_reconcile_observation_service.TicketCustomerStatusWritebackService.write_batch_async",
        new_callable=AsyncMock, return_value={},
    ):
        result = TicketSnowReconcileObservationService.writeback_observations(db, observations, config)
    assert not result
    assert ticket.resolved_at == expected
    if value == "empty":
        assert service.update_records.await_args.args[0][0].fields == {"Done": int(expected.timestamp() * 1000)}
    else:
        service.update_records.assert_not_awaited()


@pytest.mark.parametrize("scene", ["snow_pull", "sg_pull"])
@pytest.mark.asyncio
async def test_protect_and_reopen_once(scene):
    """即使旧映射未开启仅填空，也只允许真实重开清空一次。"""
    now = datetime.now()
    ticket = Ticket(ticket_id=1, resolved_at=now, extra_data={"external_field_mapping": {"handlingRequired": False}})
    wb = {"enabled": True, "dryRun": False, "fieldMappings": [RESOLUTION_MAPPING]}
    writer = TicketSnowBitableWritebackService

    async def fields():
        """读取实际的回写载荷。"""
        values, _ = await writer.build_write_fields_async(
            db=None, runtime_config={}, writeback=wb, ticket=ticket, field_meta={}, sync_scene=scene,
            current_fields={"Done": 1700000000000},
        )
        return values

    assert await fields() == {}
    updates = {}
    mapping = {"ticketStatus": "Open"}
    TicketHandlingService.apply(ticket, mapping, {**RULES, "bitableWriteback": wb}, [], updates, now, before=False)
    ticket.extra_data = {"external_field_mapping": mapping}
    ticket.resolved_at = updates["resolved_at"]
    assert await fields() == {"Done": None}
    summary = {"resolutionClearId": mapping["resolutionClearId"], "updated": False}
    ticket.extra_data["snow_bitable_writeback"] = writer.build_audit_state(summary, record_id="r")
    assert await fields() == {"Done": None}
    summary["updated"] = True
    ticket.extra_data["snow_bitable_writeback"] = writer.build_audit_state(summary, record_id="r")
    assert await fields() == {}


def test_resolution_no_fabricated_transition(db):
    """首次发现和未变化不能用检查时间替代历史值，重试不刷新首次观察。"""
    ticket = tracked(db)
    pull = {**RULES, "bitableWriteback": {"enabled": True, "dryRun": False, "fieldMappings": [RESOLUTION_MAPPING]}}
    initial = None
    for before in (None, False, True, False):
        mapping = {"ticketStatus": "Closed"}
        updates = {}
        now = datetime.now()
        TicketHandlingService.apply(ticket, mapping, pull, [], updates, now, before=before)
        if before:
            initial = now.isoformat()
        else:
            assert mapping["resolutionCandidate"] == initial
        ticket.extra_data = {"external_field_mapping": mapping}
        assert not updates
    assert mapping["resolutionCandidate"] == initial
    db.commit()
    stale = Ticket(ticket_id=1, ticket_no="001", extra_data=ticket.extra_data)
    ticket.extra_data = {"external_field_mapping": {"handlingRequired": True}}
    db.commit()
    TicketResolutionService.fill_missing(db, [ResolutionLookup(stale, [RESOLUTION_MAPPING], [{"Done": 1700000000000}])])
    assert ticket.resolved_at is None
