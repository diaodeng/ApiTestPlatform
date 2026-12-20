"""SN 当前待处理全集与本地 SLA 候选关联，所有 HTTP/业务写入均隔离。"""

from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from modules.ticket.dao.ticket_service_now_sla_dao import TicketServiceNowSlaDao
from modules.ticket.service.sync.ticket_service_now_sla_candidate_service import (
    TicketServiceNowSlaCandidateService as Candidate,
)
from modules.ticket.util.ticket_service_now_query_util import ServiceNowQueryUtil
from modules.ticket.util.ticket_service_now_sla_util import SlaTicketReference, snow_source_identity
from modules.ticket.util.ticket_service_now_table_api_util import ServiceNowTableApiUtil

SYS_ID = "a" * 32
OTHER_ID = "b" * 32
THIRD_ID = "c" * 32
BASE_QUERY = "assignment_group.nameLIKEExample^ORassignment_groupDYNAMICexample^stateNOT IN6,7,8"


def row(sys_id=SYS_ID, number="INC1", state="In Progress"):
    """生成 SN 轻量只读事实。"""
    return {
        "sys_id": {"value": sys_id, "display_value": sys_id},
        "number": {"value": number, "display_value": number},
        "state": {"value": "2", "display_value": state},
    }


def ticket(ticket_id=1, number="INC1", *, record_id=SYS_ID, table="incident", last_attempt="", extra=None):
    """生成本地工单身份投影桩，仅携带关联和排序字段。"""
    source = extra if extra is not None else {"service_now_pull": {"table": table, "recordId": record_id}}
    return SlaTicketReference(ticket_id, number, snow_source_identity(source), last_attempt)



@pytest.fixture
def env(monkeypatch):
    """候选扫描只允许通过桩访问数据库和远端。"""
    request = MagicMock(return_value=([row()], False))
    lookup = MagicMock(return_value=[ticket()])
    monkeypatch.setattr(ServiceNowTableApiUtil, "request_list", request)
    monkeypatch.setattr(TicketServiceNowSlaDao, "list_matching_tickets", lookup)
    config = {"windowMinutes": 120, "tables": [{"table": "incident", "enabled": True, "queryOverride": BASE_QUERY}]}
    db = MagicMock()
    return SimpleNamespace(request=request, lookup=lookup, config=config, db=db)


def collect(env, *, max_tickets=500, stop_checker=None):
    """驱动完整扫描与本地候选选择，不运行刷新写入流程。"""
    return Candidate.collect_candidates(
        env.db,
        snow_config=env.config,
        instance_url="https://snow.example.com",
        headers={},
        max_tickets=max_tickets,
        stop_checker=stop_checker,
    )


def test_pending_scope_ignores_internal_closed_and_does_not_add_window(env):
    result = collect(env)
    assert [target.ticket_id for target in result.tickets] == [1]
    query = env.request.call_args.kwargs["query"]
    assert query == f"{BASE_QUERY}^ORDERBYsys_id"
    assert "sys_updated_on" not in query
    assert "assigned_to" not in query
    assert env.request.call_args.kwargs["display_value"] == "all"
    env.db.rollback.assert_called_once()
    env.db.commit.assert_not_called()


@pytest.mark.parametrize(
    "table,state",
    [
        ("incident", "Resolved"),
        ("incident", "Closed"),
        ("incident", "Canceled"),
        ("sc_task", "Complete"),
        ("sc_task", "Closed Complete"),
        ("sc_task", "Closed Incomplete"),
        ("sc_task", "Closed Skipped"),
    ],
)
def test_terminal_from_sn_never_enters_sla_or_clears_old_values(env, table, state):
    env.config["tables"][0]["table"] = table
    env.request.return_value = [row(state=state)], False
    result = collect(env)
    assert result.tickets == []
    assert result.terminal_count == result.scanned_count == 1
    env.lookup.assert_not_called()
    env.db.commit.assert_not_called()


def test_range_exit_never_falls_back_to_internal_nonterminal_union(env):
    env.request.return_value = [], False
    assert collect(env).tickets == []
    env.lookup.assert_not_called()


def test_full_pagination_precedes_fair_limit_and_rotates(env):
    first = ticket(last_attempt="2026-12-17T12:00:00")
    never = ticket(2, "INC2", record_id=OTHER_ID)
    env.request.side_effect = [([row()], True), ([row(OTHER_ID, "INC2")], False)]
    env.lookup.return_value = [first, never]
    result = collect(env, max_tickets=1)
    assert result.scanned_count == result.matched_count == 2
    assert [target.ticket_no for target in result.tickets] == ["INC2"]
    assert env.request.call_args_list[1].kwargs["offset"] == Candidate.PAGE_SIZE
    env.lookup.return_value[1] = ticket(2, "INC2", record_id=OTHER_ID, last_attempt="2026-12-17T13:00:00")
    env.request.side_effect = [([row(), row(OTHER_ID, "INC2")], False)]
    assert collect(env, max_tickets=1).tickets[0].ticket_no == "INC1"


def test_overlap_between_queries_is_deduplicated(env):
    env.config["tables"][0]["queryOverride"] = [BASE_QUERY, "state=2"]
    result = collect(env)
    assert result.scanned_count == len(result.tickets) == 1
    assert env.request.call_count == 2


@pytest.mark.parametrize("failure", [PermissionError("403"), RuntimeError("timeout")])
def test_failed_late_page_never_processes_partial_candidates(env, failure):
    env.request.side_effect = [([row()], True), failure]
    with pytest.raises(type(failure)):
        collect(env)
    env.lookup.assert_not_called()
    env.db.commit.assert_not_called()


@pytest.mark.parametrize("missing", ["sys_id", "number", "state"])
def test_acl_missing_required_field_is_not_an_empty_scope(env, missing):
    source_row = row()
    source_row.pop(missing)
    env.request.return_value = [source_row], False
    with pytest.raises(ValueError, match="ACL"):
        collect(env)
    env.lookup.assert_not_called()


def test_duplicate_page_and_truncated_scan_are_rejected(env, monkeypatch):
    env.request.side_effect = [([row()], True), ([row()], False)]
    with pytest.raises(ValueError, match="重复"):
        collect(env)
    monkeypatch.setattr(Candidate, "MAX_PAGES", 1)
    env.request.side_effect = None
    env.request.return_value = [row()], True
    with pytest.raises(RuntimeError, match="上限"):
        collect(env)
    env.lookup.assert_not_called()


def test_missing_platform_ticket_is_skipped_without_creating(env):
    env.lookup.return_value = []
    result = collect(env)
    assert result.unmatched_count == 1
    assert result.tickets == []
    env.db.commit.assert_not_called()
    env.db.add.assert_not_called()


def test_same_number_legacy_can_refresh_without_source_migration(env):
    legacy_extra = {"external_sync": {"source": {"system": "bitable_pull", "recordId": "rec-legacy"}}}
    env.lookup.return_value = [ticket(extra=legacy_extra)]
    result = collect(env)
    assert result.tickets[0].sys_id == SYS_ID
    assert result.tickets[0].source_identity == snow_source_identity(legacy_extra)


@pytest.mark.parametrize(
    "extra",
    [
        {"external_sync": {"sourceSystem": "snow_pull", "sourceRecordId": SYS_ID}},
        {"external_sync": {"source": {"system": "snow_pull", "recordId": SYS_ID}}},
    ],
)
def test_legacy_snow_source_reference_paths_are_supported(env, extra):
    env.lookup.return_value = [ticket(extra=extra)]
    assert collect(env).tickets[0].ticket_id == 1


def test_sys_id_and_number_disagree_is_conflict_not_overwrite(env):
    env.lookup.return_value = [ticket(number="OLD-NO"), ticket(2, record_id=OTHER_ID)]
    result = collect(env)
    assert result.conflict_count == 1
    assert result.tickets == []
    env.db.commit.assert_not_called()


def test_same_number_bound_to_different_snow_id_is_skipped(env):
    env.lookup.return_value = [ticket(record_id=OTHER_ID)]
    result = collect(env)
    assert result.conflict_count == 1
    assert result.tickets == []


def test_duplicate_source_id_is_detected(env):
    env.lookup.return_value = [ticket(), ticket(2, "OTHER")]
    assert collect(env).conflict_count == 1


def test_stop_before_query_does_not_access_sn_or_database(env):
    with pytest.raises(InterruptedError):
        collect(env, stop_checker=lambda: True)
    env.lookup.assert_not_called()
    env.request.assert_not_called()


@pytest.mark.parametrize("query", ["", [], "ORDERBYsys_id"])
def test_missing_business_filter_never_scans_whole_instance(env, query):
    env.config["tables"][0]["queryOverride"] = query
    with pytest.raises(ValueError):
        collect(env)
    env.request.assert_not_called()


def test_business_query_removes_only_independent_update_window():
    query = f"{BASE_QUERY}^sys_updated_onRELATIVEGT@hour@ago@2^ORDERBYDESCnumber"
    assert ServiceNowQueryUtil.build_business_queries({"queryOverride": query}) == [BASE_QUERY]


@pytest.mark.parametrize(
    "query",
    [
        "state=2^ORsys_updated_on>=2026-12-01",
        "sys_updated_on>=2026-12-01^ORstate=2",
        "state=2^NQstate=1^sys_updated_on>=2026-12-01",
    ],
)
def test_ambiguous_time_branch_is_rejected(query):
    with pytest.raises(ValueError):
        ServiceNowQueryUtil.build_business_queries({"queryOverride": query})


def test_duplicate_candidate_across_lookup_batches_is_excluded(env, monkeypatch):
    """两个 SN 记录关联同一历史工单时，全局去重守卫必须覆盖查询批次边界。"""
    monkeypatch.setattr(Candidate, "MATCH_BATCH_SIZE", 1)
    env.request.return_value = [row(), row(OTHER_ID, "INC1")], False
    env.lookup.return_value = [ticket(extra={"external_sync": {"sourceSystem": "bitable_pull"}})]
    result = collect(env)
    assert result.tickets == []
    assert result.conflict_count == 1
    assert env.lookup.call_count == 2
    assert env.db.rollback.call_count == 2
