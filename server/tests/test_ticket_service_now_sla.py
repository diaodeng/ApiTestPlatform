"""Resolution SLA 的选择、失败保护、事务与定向回写回归；所有网络调用均为 mock。"""

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
import pytest

from modules.ticket.dao.ticket_service_now_sla_dao import TicketServiceNowSlaDao
from modules.ticket.service.sync.ticket_service_now_sla_candidate_service import TicketServiceNowSlaCandidateService
from modules.ticket.service.sync.ticket_service_now_sla_service import TicketServiceNowSlaService as Service
from modules.ticket.service.sync.ticket_service_now_sla_writeback_service import (
    TicketServiceNowSlaWritebackBatchResult,
    TicketServiceNowSlaWritebackResult,
    TicketServiceNowSlaWritebackService,
)
from modules.ticket.service.sync.ticket_snow_bitable_writeback_service import (
    TicketSnowBitableWritebackService as Writeback,
)
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from modules.ticket.util.ticket_service_now_sla_util import (
    SlaCandidateSelection,
    SlaRefreshCandidate,
    business_time_left_to_seconds,
    compute_sla_due_at,
    parse_resolution_sla,
    select_resolution_sla,
    snow_source_identity,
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
        ticket_id=7,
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
    async def batch_writeback(**kwargs):
        """按新批量入口回传逐票结果，避免依赖缺失凭证触发旧测试特判。"""
        return TicketServiceNowSlaWritebackBatchResult(by_ticket_id={
            item.ticket_id: TicketServiceNowSlaWritebackResult(ticket_id=item.ticket_id, updated=True)
            for item in kwargs["requests"]
        })

    writeback = AsyncMock(side_effect=batch_writeback)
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
                SlaRefreshCandidate(
                    ticket_id=item.ticket_id,
                    ticket_no=item.ticket_no,
                    table=meta.get("table", "incident"),
                    sys_id=meta.get("recordId", SYS_ID),
                    source_identity=snow_source_identity(item.extra_data),
                    last_attempt_at="",
                )
            )
        return SlaCandidateSelection(tickets=targets, scanned_count=len(targets), matched_count=len(targets))

    monkeypatch.setattr(TicketServiceNowSlaCandidateService, "collect_candidates", collect_candidates)
    def load_batch(_db, ticket_ids, *, lock):
        """按真实批量读取契约返回候选对应的最新行。"""
        return [
            latest if item.ticket_id == latest.ticket_id else item
            for item in candidates.return_value if item.ticket_id in ticket_ids
        ]
    lock = MagicMock(side_effect=load_batch)
    monkeypatch.setattr(TicketServiceNowSlaDao, "load_batch", lock)
    monkeypatch.setattr(ServiceNowTableApiUtil, "request_list", query)
    monkeypatch.setattr(TicketServiceNowSlaWritebackService, "write_batch_async", writeback)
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


def test_business_time_left_to_seconds_parses_display_duration_and_zero():
    """business 倒计时秒解析：display 文本/duration 原始值/零/垃圾输入。"""
    assert business_time_left_to_seconds("1 d 2 h 3 m") == 93780
    assert business_time_left_to_seconds("0") == 0
    assert business_time_left_to_seconds("1970-01-01 00:05:00") == 300
    assert business_time_left_to_seconds("00:30:00") == 1800
    assert business_time_left_to_seconds("") is None
    assert business_time_left_to_seconds("not-a-duration") is None


def test_compute_sla_due_at_adds_business_remaining_to_updated_time():
    """截止时刻推算：sys_updated_on + business 剩余秒；零剩余=base 本身；坏入参 None。"""
    assert compute_sla_due_at("2026-12-19 10:00:00", "1 d 2 h 3 m") == "2026-12-20 12:03:00"
    assert compute_sla_due_at("2026-12-19 10:00:00", "0") == "2026-12-19 10:00:00"
    # 倒计时不可解析按 0 处理（SN 超期单恒为 0，同口径不猜）
    assert compute_sla_due_at("2026-12-19 10:00:00", "weird") is None
    assert compute_sla_due_at("bad-time", "1 h") is None
    assert compute_sla_due_at("", "1 h") is None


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
    assert env.writeback.await_args.kwargs["requests"][0].value == "0"
    assert env.writeback.await_args.kwargs["requests"][0].ticket_id == 7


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
    env.lock.assert_called_once_with(env.db, [7], lock=False)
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
    assert env.writeback.await_args.kwargs["requests"][0].value == ""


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
    environment.query.return_value = [_row()], True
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
    from modules.ticket.service.sync.ticket_bitable_record_locator_service import (
        BitableRecordLookupResult,
        BitableRecordMatch,
    )

    def _located_result(fields=None):
        return BitableRecordLookupResult(
            matches={
                "1": BitableRecordMatch(
                    record_id="rec-1", fields=fields or {FIELD: "old", "Other": "keep"}, used_cache=False
                )
            }
        )

    locate = AsyncMock(side_effect=lambda **kwargs: _located_result())
    update = AsyncMock()
    metadata = AsyncMock(return_value=[{"field_name": FIELD, "type": 1}])
    # 定位入口打桩在 locator 服务层（新架构：定向回写不再持有 _locate_record_async 私有方法）；
    # BitableRecordService 的 async context 也一并打桩，避免真实构造触网。
    import modules.ticket.service.sync.ticket_snow_bitable_writeback_service as wb_module

    class _FakeRecordService:
        def __init__(self, _target):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, *args):
            return False

    monkeypatch.setattr(
        "modules.ticket.service.sync.ticket_bitable_record_locator_service.TicketBitableRecordLocatorService.locate_records",
        locate,
    )
    monkeypatch.setattr(wb_module, "BitableRecordService", _FakeRecordService)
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
                # 新架构 BitableTarget.from_config 还要求 appId/appSecret（凭证解析）
                "appId": "app-id",
                "appSecret": "app-secret",
                "createWhenMissing": True,
                "fieldMappings": [{"valueType": "attachment"}, {"valueType": "user"}],
            }
        }
    }
    return SimpleNamespace(
        locate=locate, located_result=_located_result, update=update, metadata=metadata, config=config
    )


def _targeted_run(env, value, *, dry_run=False):
    """驱动真实异步定向入口。"""
    return asyncio.run(
        Writeback.writeback_existing_field_async(
            config=env.config,
            # ticket_id 参与定位 key（str(ticket_id)），SimpleNamespace 必须携带
            ticket=SimpleNamespace(ticket_no="INC0001", ticket_id=1, extra_data={}),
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


@pytest.mark.parametrize("located", ["missing", "failed"])
def test_targeted_missing_or_failed_lookup_never_creates(targeted, located):
    # 新架构定位结果由 locator 返回：missing=真查不到、failed=接口失败，两者都不新增
    from modules.ticket.service.sync.ticket_bitable_record_locator_service import BitableRecordLookupResult

    if located == "missing":
        targeted.locate.side_effect = lambda **kwargs: BitableRecordLookupResult(missing={"1"})
    else:
        targeted.locate.side_effect = lambda **kwargs: BitableRecordLookupResult(
            failures={"1": "lookup_failed_no_create"}
        )
    result = _targeted_run(targeted, "0")
    assert result["skipped"] is True
    targeted.update.assert_not_awaited()


def test_targeted_metadata_unsupported_type_rejected(targeted):
    # 白名单外的类型（如 17=公式）仍拒绝；文本(1)与单选(3)在白名单内
    targeted.metadata.return_value = [{"field_name": FIELD, "type": 17}]
    result = _targeted_run(targeted, "0")
    assert result["reason"] == "target_field_type_unsupported"
    targeted.update.assert_not_awaited()
    targeted.locate.assert_not_awaited()


def test_targeted_single_select_updates_when_value_in_choices(targeted):
    # 单选列(3)：值在选项集合内则正常写入（2026-12-17 客户状态列回归）
    targeted.metadata.return_value = [
        {"field_name": FIELD, "type": 3, "property": {"options": [{"name": "Closed"}, {"name": "New"}]}}
    ]
    result = _targeted_run(targeted, "Closed")
    assert result["updated"] is True
    assert targeted.update.await_args.kwargs["fields"] == {FIELD: "Closed"}


def test_targeted_single_select_rejects_value_outside_choices(targeted):
    # 单选列：值不在选项集合内跳过写入并留痕，不外呼更新
    targeted.metadata.return_value = [
        {"field_name": FIELD, "type": 3, "property": {"options": [{"name": "Closed"}, {"name": "New"}]}}
    ]
    result = _targeted_run(targeted, "不存在的选项")
    assert result == {"skipped": True, "reason": "single_select_option_missing"}
    targeted.update.assert_not_awaited()


def test_targeted_empty_omitted_column_can_receive_value(targeted):
    # 飞书省略空列：定位返回的字段不含目标列，仍可写入
    targeted.locate.side_effect = lambda **kwargs: targeted.located_result({"Other": "keep"})
    assert _targeted_run(targeted, "0")["updated"] is True
    assert targeted.update.await_args.kwargs["fields"] == {FIELD: "0"}


def test_targeted_diff_and_dry_run_suppress_external_writes(targeted):
    # 富文本现值归一化后与目标一致 → no_diff；dry_run 只回显不写
    targeted.locate.side_effect = lambda **kwargs: targeted.located_result({FIELD: [{"text": "0", "type": "text"}]})
    assert _targeted_run(targeted, "0")["reason"] == "no_diff"
    targeted.locate.side_effect = lambda **kwargs: targeted.located_result()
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


def test_writeback_field_mappings_merge_legacy_and_new():
    """旧单值键与新映射清单合并：新清单覆盖旧键同字段配置，白名单外键被过滤。"""
    config = {
        "bitableField": "倒计时列",
        "dueAtBitableField": "截止列",
        "writebackFields": [
            {"field": "resolutionBusinessTimeLeft", "bitableField": "新倒计时列"},
            {"field": "resolutionSlaRemainingSeconds", "bitableField": "秒列"},
            {"field": "notAllowedField", "bitableField": "忽略"},
            {"field": "resolutionSlaDueAt", "bitableField": ""},
        ],
    }
    mappings = Service._build_writeback_field_mappings(config)
    by_field = {item["field"]: item["bitableField"] for item in mappings}
    # 新清单覆盖旧 bitableField 的同字段配置
    assert by_field["resolutionBusinessTimeLeft"] == "新倒计时列"
    # 旧 dueAtBitableField 仍生效
    assert by_field["resolutionSlaDueAt"] == "截止列"
    # 新增秒数字段
    assert by_field["resolutionSlaRemainingSeconds"] == "秒列"
    # 白名单外字段与空列名被过滤
    assert "notAllowedField" not in by_field
    assert len(mappings) == 3


def test_normalize_sla_config_filters_writeback_fields():
    """配置归一化：writebackFields 白名单过滤 + 同字段去重保最后一条。"""
    normalized = TicketSyncConfigService.normalize_service_now_resolution_sla_config({
        "writebackFields": [
            {"field": "resolutionSlaRemainingSeconds", "bitableField": "列A"},
            {"field": "resolutionSlaRemainingSeconds", "bitableField": "列B"},
            {"field": "bad", "bitableField": "列C"},
        ],
    })
    fields = normalized["writebackFields"]
    assert fields == [{"field": "resolutionSlaRemainingSeconds", "bitableField": "列B"}]
