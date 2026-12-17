"""Resolution SLA 的选择、失败保护、事务与定向回写回归；所有网络调用均为 mock。"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from modules.ticket.dao.ticket_service_now_sla_dao import TicketServiceNowSlaDao
from modules.ticket.service.sync.ticket_service_now_sla_candidate_service import TicketServiceNowSlaCandidateService
from modules.ticket.service.sync.ticket_service_now_sla_service import TicketServiceNowSlaService as Service
from modules.ticket.service.sync.ticket_snow_bitable_writeback_service import (
    TicketSnowBitableWritebackService as Writeback,
)
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from modules.ticket.util.ticket_service_now_sla_util import (
    SlaCandidateSelection,
    TrackedSlaTicket,
    parse_resolution_sla,
    select_resolution_sla,
)
from modules.ticket.util.ticket_service_now_table_api_util import ServiceNowTableApiUtil

SYS_ID = "a" * 32
OTHER_SYS_ID = "b" * 32
FIELD = "Resolution Business Time Left"
SERVICE_MODULE = "modules.ticket.service.sync.ticket_service_now_sla_service"


def _row(
    *,
    value="0",
    display="0 Seconds",
    active="true",
    stage="in_progress",
    sys_id="sla-1",
    name="Resolution - 5 days",
    task=SYS_ID,
    start="2026-12-01 00:00:00",
):
    """生成 display_value=all 的 task_sla，避免把显示名称误用为原始关联 ID。"""
    values = {
        "sys_id": sys_id,
        "task": task,
        "sla": "definition-1",
        "sla.name": name,
        "active": active,
        "stage": stage,
        "start_time": start,
        "sys_updated_on": "2026-12-02 00:00:00",
        "business_time_left": value,
    }
    row = {key: {"value": item, "display_value": item} for key, item in values.items()}
    row["task"]["display_value"] = "INC0001"
    row["sla"]["display_value"] = name
    row["business_time_left"]["display_value"] = display
    return row


@pytest.fixture(autouse=True)
def no_real_http(monkeypatch):
    """测试仅允许桩请求，意外网络访问直接失败。"""
    monkeypatch.setattr(httpx, "get", MagicMock(side_effect=AssertionError("禁止测试访问真实 HTTP")))


@pytest.fixture
def environment(monkeypatch):
    """独立候选快照与最新行模拟人工并发改动，并保留真实服务选择/合并逻辑。"""
    old_extra = {
        "service_now_pull": {"table": "incident", "recordId": SYS_ID},
        "external_field_mapping": {"resolutionBusinessTimeLeft": "old time", "customerExternalStatus": "In Progress"},
        "service_now_sla": {"businessTimeLeft": "old time", "refreshedAt": "old success"},
        "manualLocks": {"owner": False},
    }
    ticket = SimpleNamespace(ticket_id=7, ticket_no="INC0001", extra_data=old_extra)
    latest = SimpleNamespace(
        ticket_no="INC0001",
        extra_data={**old_extra, "manualLocks": {"owner": True}, "otherDomain": {"new": True}},
    )
    config = {
        "snowPull": {
            "enabled": False,
            "instanceUrl": "https://snow.example.com",
            "credentialBindingId": "4",
            "ackWrite": {"writeCredentialBindingId": "9"},
            "resolutionSla": {"enabled": True, "dryRun": False},
            "bitableWriteback": {"appToken": "app", "tableId": "table"},
        },
    }
    credentials = MagicMock(return_value={"Authorization": "Basic mock"})
    query = MagicMock(return_value=([_row()], False))
    writeback = AsyncMock(return_value={"updated": True})
    db = MagicMock()
    monkeypatch.setattr(f"{SERVICE_MODULE}.TicketSyncConfigService.load_sync_config_sync", lambda db: config)
    monkeypatch.setattr(f"{SERVICE_MODULE}.CredentialResolveService.resolve_http_headers_sync", credentials)
    candidates = MagicMock(return_value=[ticket])

    def collect_candidates(db, *, snow_config, instance_url, headers, max_tickets, stop_checker=None):
        """隔离候选扫描，只覆盖 task_sla 阶段，不访问 ServiceNow。"""
        rows = candidates(db, limit=max_tickets)
        targets = []
        for item in rows:
            meta = item.extra_data.get("service_now_pull") or {}
            targets.append(
                TrackedSlaTicket(
                    ticket_id=item.ticket_id,
                    ticket_no=item.ticket_no,
                    table=meta.get("table", "incident"),
                    sys_id=meta.get("recordId", SYS_ID),
                    extra_data=dict(item.extra_data),
                )
            )
        return SlaCandidateSelection(tickets=targets, scanned_count=len(targets), matched_count=len(targets))

    monkeypatch.setattr(TicketServiceNowSlaCandidateService, "collect_candidates", collect_candidates)
    lock = MagicMock(return_value=latest)
    monkeypatch.setattr(TicketServiceNowSlaDao, "get_latest_for_update", lock)
    monkeypatch.setattr(ServiceNowTableApiUtil, "request_list", query)
    monkeypatch.setattr(Writeback, "writeback_existing_field_async", writeback)
    return SimpleNamespace(
        ticket=ticket,
        latest=latest,
        config=config,
        db=db,
        credentials=credentials,
        query=query,
        writeback=writeback,
        candidates=candidates,
        lock=lock,
    )


@pytest.mark.parametrize(
    "display,raw,expected",
    [
        ("0 Seconds", "0", "0"),
        ("0 seconds", "0", "0"),
        ("0", "0", "0"),
        ("00:00:00", "1970-01-01 00:00:00", "0"),
        (" 1 Hour 0 Minutes ", "3600", " 1 Hour 0 Minutes "),
        ("-2 Seconds", "-2", "-2 Seconds"),
    ],
)
def test_display_preserved_and_zero_normalized(display, raw, expected):
    """显示文本原样保留，零字符串与负值不被 truthiness 误判。"""
    assert parse_resolution_sla(_row(value=raw, display=display)).business_time_left == expected


def test_selection_active_rehung_time_and_id_are_deterministic():
    """取消项不能遮蔽暂停项；重挂以较新开始时间优先，相同时间按 ID 稳定选择。"""
    rows = [
        _row(sys_id="z", name="Response", start="2026-12-15 00:00:00"),
        _row(sys_id="old", active="false", start="2026-12-15 00:00:00"),
        _row(sys_id="cancel", stage="cancelled", start="2026-12-15 00:00:00"),
        _row(sys_id="a", stage="paused", start="2026-12-10 00:00:00"),
        _row(sys_id="b", stage="paused", start="2026-12-10 00:00:00"),
        _row(sys_id="older", stage="in_progress", start="2026-12-09 00:00:00"),
    ]
    parsed = [parse_resolution_sla(row) for row in rows]
    assert select_resolution_sla(parsed, ["resolution"]).sys_id == "b"
    assert select_resolution_sla(list(reversed(parsed)), ["resolution"]).sys_id == "b"
    assert select_resolution_sla(parsed, ["Response"]).sys_id == "z"


def test_max_tickets_is_capped_at_public_limit(environment):
    """运行时配置上限与公共配置/UI的5000保持一致。"""
    env = environment
    Service.run_refresh_services(env.db, overrides={"maxTickets": 9000})
    assert env.candidates.call_args.kwargs["limit"] == 5000


@pytest.mark.parametrize("dry_run", [True, False])
def test_candidate_scan_failure_never_writes_business_data(environment, monkeypatch, dry_run):
    """候选扫描不完整时整轮终止，不把缺失的外部集合当作无 SLA 清空。"""
    env = environment
    monkeypatch.setattr(
        TicketServiceNowSlaCandidateService,
        "collect_candidates",
        MagicMock(side_effect=ValueError("SN status ACL missing")),
    )
    result = Service.run_refresh_services(env.db, overrides={"dryRun": dry_run})
    assert result["failedCount"] == 1
    assert result["refreshedCount"] == 0
    assert result["failures"][0]["reason"] == "refresh_setup_failed"
    env.db.commit.assert_not_called()
    env.query.assert_not_called()
    env.writeback.assert_not_awaited()


def test_default_disabled_does_not_query_or_resolve_credentials(environment):
    environment.config["snowPull"]["resolutionSla"]["enabled"] = False
    result = Service.run_refresh_services(environment.db)
    assert result["skipped"] is True
    environment.credentials.assert_not_called()
    environment.query.assert_not_called()


def test_refresh_merges_latest_json_and_uses_read_credential(environment):
    env = environment
    result = Service.run_refresh_services(env.db)
    assert result["refreshedCount"] == result["writebackCount"] == 1
    assert result["failedCount"] == 0
    assert env.latest.extra_data["manualLocks"] == {"owner": True}
    assert env.latest.extra_data["otherDomain"] == {"new": True}
    assert env.latest.extra_data["external_field_mapping"]["resolutionBusinessTimeLeft"] == "0"
    assert env.latest.extra_data["service_now_sla"]["businessTimeLeft"] == "0"
    env.credentials.assert_called_once_with(env.db, "4", target_url="https://snow.example.com")
    env.db.commit.assert_called_once()
    assert env.writeback.await_args.kwargs["value"] == "0"
    assert env.writeback.await_args.kwargs["ticket"].ticket_id == 7


def test_legacy_ticket_sla_updates_without_changing_original_source(environment):
    """已关联的历史同号单可更新 SLA，但不补写 snow_pull 来源或触发状态流转。"""
    env = environment
    legacy_source = {"source": {"system": "bitable_pull", "recordId": "rec-legacy"}}
    for item in (env.ticket, env.latest):
        item.extra_data = {"external_sync": legacy_source, "manualLocks": {"owner": True}}
    result = Service.run_refresh_services(env.db)
    assert result["refreshedCount"] == 1
    assert env.latest.extra_data["external_sync"] == legacy_source
    assert "service_now_pull" not in env.latest.extra_data
    assert env.latest.extra_data["external_field_mapping"]["resolutionBusinessTimeLeft"] == "0"


def test_concurrent_source_change_does_not_modify_new_sources_sla(environment):
    """网络期间来源被改绑后，不保存成功值或失败留痕到新来源。"""
    env = environment
    env.latest.extra_data["service_now_pull"] = {"table": "incident", "recordId": OTHER_SYS_ID}
    result = Service.run_refresh_services(env.db)
    assert result["failedCount"] == 1
    assert env.latest.extra_data["external_field_mapping"]["resolutionBusinessTimeLeft"] == "old time"
    env.db.commit.assert_not_called()
    env.writeback.assert_not_awaited()


def test_query_runs_outside_db_transaction(environment):
    env = environment

    def query(**kwargs):
        """HTTP 前候选查询事务必须结束，且没有持有任何行锁。"""
        env.db.rollback.assert_called_once()
        env.lock.assert_not_called()
        return [_row()], False

    env.query.side_effect = query
    Service.run_refresh_services(env.db)


@pytest.mark.parametrize(
    "overrides",
    [
        {"dryRun": True},
        {"resolutionSla": {"dryRun": True}},
        {"snowPull": {"resolutionSla": {"dryRun": True}}},
    ],
)
def test_dry_run_has_no_db_or_external_writes(environment, overrides):
    env = environment
    result = Service.run_refresh_services(env.db, overrides=overrides)
    assert result["dryRun"] is True
    env.lock.assert_not_called()
    env.db.commit.assert_not_called()
    assert env.writeback.await_args.kwargs["dry_run"] is True
    assert env.latest.extra_data["external_field_mapping"]["resolutionBusinessTimeLeft"] == "old time"


@pytest.mark.parametrize("rows", [[], [_row(name="Response")], [_row(stage="cancelled")]])
def test_complete_success_without_applicable_sla_clears(environment, rows):
    env = environment
    env.query.return_value = rows, False
    result = Service.run_refresh_services(env.db)
    assert result["noSlaCount"] == 1
    assert env.latest.extra_data["external_field_mapping"]["resolutionBusinessTimeLeft"] is None
    assert env.latest.extra_data["service_now_sla"]["status"] == "no_sla"
    assert env.writeback.await_args.kwargs["value"] is None


@pytest.mark.parametrize("failure", [PermissionError("403"), RuntimeError("timeout")])
def test_query_errors_preserve_success_and_record_failure(environment, failure):
    env = environment
    env.query.side_effect = failure
    result = Service.run_refresh_services(env.db)
    assert result["failedCount"] == 1
    assert result["noSlaCount"] == 0
    assert env.latest.extra_data["external_field_mapping"]["resolutionBusinessTimeLeft"] == "old time"
    assert env.latest.extra_data["service_now_sla"]["refreshedAt"] == "old success"
    assert env.latest.extra_data["service_now_sla"]["error"] == str(failure)
    assert env.latest.extra_data["manualLocks"] == {"owner": True}
    env.writeback.assert_not_awaited()


@pytest.mark.parametrize("field", ["task", "sla", "active", "stage", "business_time_left", "sys_updated_on"])
def test_silent_acl_missing_field_cannot_clear(environment, field):
    env = environment
    row = _row()
    row.pop(field)
    env.query.return_value = [row], False
    result = Service.run_refresh_services(env.db)
    assert result["failedCount"] == 1
    assert result["noSlaCount"] == 0
    assert env.latest.extra_data["external_field_mapping"]["resolutionBusinessTimeLeft"] == "old time"
    env.writeback.assert_not_awaited()


def test_late_page_failure_discards_whole_batch(environment):
    env = environment
    env.query.side_effect = [([_row()], True), RuntimeError("second page failed")]
    result = Service.run_refresh_services(env.db)
    assert result["failedCount"] == 1
    assert result["refreshedCount"] == 0
    assert env.latest.extra_data["external_field_mapping"]["resolutionBusinessTimeLeft"] == "old time"
    env.writeback.assert_not_awaited()


def test_query_paginates_and_uses_raw_task_ids(environment):
    env = environment
    env.query.side_effect = [([_row()], True), ([_row(sys_id="sla-2", active="false")], False)]
    result = Service.run_refresh_services(env.db)
    assert result["refreshedCount"] == 1
    calls = env.query.call_args_list
    assert calls[0].kwargs["display_value"] == "all"
    assert calls[1].kwargs["offset"] == Service.QUERY_PAGE_SIZE
    assert f"taskIN{SYS_ID}" in calls[0].kwargs["query"]
    assert calls[0].kwargs["table"] == "task_sla"


def test_batch_incident_and_sc_task_in_one_request(environment):
    env = environment
    env.candidates.return_value.append(
        SimpleNamespace(
            ticket_id=8,
            ticket_no="SCTASK0002",
            extra_data={"service_now_pull": {"table": "sc_task", "recordId": OTHER_SYS_ID}},
        )
    )
    result = Service.run_refresh_services(env.db, overrides={"dryRun": True})
    assert result["ticketCount"] == 2
    assert env.query.call_count == 1
    assert f"taskIN{SYS_ID},{OTHER_SYS_ID}" in env.query.call_args.kwargs["query"]


def test_truncated_query_never_clears(environment, monkeypatch):
    monkeypatch.setattr(Service, "MAX_QUERY_PAGES", 1)
    environment.query.return_value = [], True
    result = Service.run_refresh_services(environment.db)
    assert result["failedCount"] == 1
    assert environment.latest.extra_data["external_field_mapping"]["resolutionBusinessTimeLeft"] == "old time"


def test_refresh_every_run_ignores_main_snapshot_hash(environment):
    env = environment
    env.query.side_effect = [
        ([_row(display="1 Hour", value="3600")], False),
        ([_row(display="30 Minutes", value="1800")], False),
    ]
    Service.run_refresh_services(env.db)
    Service.run_refresh_services(env.db)
    assert env.latest.extra_data["external_field_mapping"]["resolutionBusinessTimeLeft"] == "30 Minutes"
    assert env.writeback.await_count == 2


def test_stop_before_execution_avoids_all_queries(environment):
    result = Service.run_refresh_services(environment.db, stop_checker=lambda: True)
    assert result["stopped"] is True
    environment.credentials.assert_not_called()
    environment.query.assert_not_called()


def test_stop_during_pagination_does_not_persist_partial_result(environment):
    checks = iter([False, False, False, True])
    environment.query.return_value = [_row()], True
    result = Service.run_refresh_services(environment.db, stop_checker=lambda: next(checks))
    assert result["stopped"] is True
    assert result["failedCount"] == 0
    environment.lock.assert_not_called()
    environment.writeback.assert_not_awaited()


@pytest.fixture
def targeted(monkeypatch):
    """真实定向入口搭配飞书请求桩；任何通用新增/附件/链接/人员调用都导致测试失败。"""
    locate = AsyncMock(return_value=("rec-1", ""))
    current = AsyncMock(return_value={FIELD: "old", "Other": "keep"})
    update = AsyncMock()
    metadata = AsyncMock(return_value=[{"field_name": FIELD, "type": 1}])
    monkeypatch.setattr(Writeback, "_locate_record_async", locate)
    monkeypatch.setattr(Writeback, "_read_record_fields_async", current)
    monkeypatch.setattr(TicketSyncNotifyService, "update_bitable_record_fields_async", update)
    monkeypatch.setattr(TicketSyncNotifyService, "query_bitable_fields_async", metadata)
    for name in (
        "_build_write_fields_async",
        "_resolve_record_shared_url_async",
        "_send_feishu_link_reply_async",
        "_convert_user_async",
    ):
        monkeypatch.setattr(Writeback, name, AsyncMock(side_effect=AssertionError(f"定向入口不允许调用 {name}")))
    monkeypatch.setattr(
        TicketSyncNotifyService, "create_bitable_record_async", AsyncMock(side_effect=AssertionError("不允许新增空壳"))
    )
    config = {
        "snowPull": {
            "bitableWriteback": {
                "appToken": "app",
                "tableId": "table",
                "createWhenMissing": True,
                "fieldMappings": [{"valueType": "attachment"}, {"valueType": "user"}],
            }
        }
    }
    return SimpleNamespace(locate=locate, current=current, update=update, metadata=metadata, config=config)


def _targeted_run(env, value, *, dry_run=False):
    """驱动真实异步定向入口。"""
    return asyncio.run(
        Writeback.writeback_existing_field_async(
            config=env.config,
            ticket=SimpleNamespace(ticket_no="INC0001"),
            bitable_field=FIELD,
            value=value,
            dry_run=dry_run,
        )
    )


@pytest.mark.parametrize("value,expected", [(None, ""), ("0", "0"), (" 1 Hour ", " 1 Hour ")])
def test_targeted_only_updates_one_text_field_and_explicit_clear(targeted, value, expected):
    result = _targeted_run(targeted, value)
    assert result["updated"] is True
    assert targeted.update.await_args.kwargs["fields"] == {FIELD: expected}


@pytest.mark.parametrize("locate", [("", ""), ("", "lookup_failed_no_create")])
def test_targeted_missing_or_failed_lookup_never_creates(targeted, locate):
    targeted.locate.return_value = locate
    result = _targeted_run(targeted, "0")
    assert result["skipped"] is True
    targeted.update.assert_not_awaited()
    targeted.current.assert_not_awaited()


def test_targeted_metadata_must_be_text(targeted):
    targeted.metadata.return_value = [{"field_name": FIELD, "type": 17}]
    result = _targeted_run(targeted, "0")
    assert result["reason"] == "target_field_not_text"
    targeted.update.assert_not_awaited()
    targeted.locate.assert_not_awaited()


def test_targeted_empty_omitted_column_can_receive_value(targeted):
    targeted.current.return_value = {"Other": "keep"}
    assert _targeted_run(targeted, "0")["updated"] is True
    assert targeted.update.await_args.kwargs["fields"] == {FIELD: "0"}


def test_targeted_diff_and_dry_run_suppress_external_writes(targeted):
    targeted.current.return_value = {FIELD: [{"text": "0", "type": "text"}]}
    assert _targeted_run(targeted, "0")["reason"] == "no_diff"
    result = _targeted_run(targeted, None, dry_run=True)
    assert result["wouldUpdate"] == {FIELD: ""}
    targeted.update.assert_not_awaited()


@pytest.mark.parametrize("display,expected", [(True, "true"), (False, "false"), ("all", "all")])
def test_table_api_display_all_preserves_boolean_modes(monkeypatch, display, expected):
    response = httpx.Response(200, json={"result": []})
    request = MagicMock(return_value=response)
    monkeypatch.setattr(httpx, "get", request)
    ServiceNowTableApiUtil.request_list(
        instance_url="https://snow.example.com",
        table="task_sla",
        query="",
        page_size=50,
        offset=0,
        headers={},
        fields="sys_id",
        display_value=display,
    )
    assert request.call_args.kwargs["params"]["sysparm_display_value"] == expected
