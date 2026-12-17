"""统一外部事实和人员决策服务的契约测试。"""
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import Session

from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.service.sync.ticket_assignment_decision_service import TicketAssignmentDecisionService
from modules.ticket.service.sync.ticket_assignment_replay_service import TicketAssignmentReplayService
from modules.ticket.service.sync.ticket_external_facts_service import TicketExternalFactsService
from modules.ticket.service.sync.ticket_external_group_scope_service import TicketExternalGroupScopeService


def test_external_facts_preserve_unknown_assignee_and_scope():
    """缺字段表示未知，不能混同 SN 明确空值或组外。"""
    facts = TicketExternalFactsService.from_mapping(
        {"snowTable": "incident", "ticketStatus": "In Progress", "externalAssignmentGroup": "Ops"},
        "snow_pull",
    )
    assert facts.assigned_to is None
    assert facts.group_in_scope is None
    assert facts.condition_fields()["external_assigned_to_empty"] is None


def test_customer_status_transfered_only_for_confirmed_nonterminal_incident():
    """只有已确认转出范围的非终态 incident 才生成客户派生状态。"""
    mapping = {"snowTable": "incident", "ticketStatus": "In Progress", "externalGroupInScope": False}
    assert TicketExternalFactsService.refresh_customer_status(mapping)["customerExternalStatus"] == "transfered"
    terminal = {**mapping, "ticketStatus": "Resolved"}
    assert TicketExternalFactsService.refresh_customer_status(terminal)["customerExternalStatus"] == "Resolved"
    scoped = {**mapping, "externalGroupInScope": True}
    assert TicketExternalFactsService.refresh_customer_status(scoped)["customerExternalStatus"] == "In Progress"
    unknown = {key: value for key, value in mapping.items() if key != "externalGroupInScope"}
    assert TicketExternalFactsService.refresh_customer_status(
        unknown, {"customerExternalStatus": "transfered"}
    )["customerExternalStatus"] == "transfered"


def test_customer_status_transfered_for_confirmed_nonterminal_sc_task():
    """服务单（sc_task）同权派生 transfered，终态按服务单口径判定（2026-12-17 放开）。"""
    mapping = {"snowTable": "sc_task", "ticketStatus": "New", "externalGroupInScope": False}
    assert TicketExternalFactsService.refresh_customer_status(mapping)["customerExternalStatus"] == "transfered"
    # 服务单终态：Complete/Closed Complete 等，不再派生 transfered，写原文
    for terminal_text in ("Complete", "Closed Complete", "Closed Incomplete"):
        terminal = {**mapping, "ticketStatus": terminal_text}
        assert TicketExternalFactsService.refresh_customer_status(terminal)["customerExternalStatus"] == terminal_text
    # 非服务单终态的 Resolved 对 sc_task 是中间态：仍派生 transfered（区别于 incident 终态口径）
    resolved = {**mapping, "ticketStatus": "Resolved"}
    assert TicketExternalFactsService.refresh_customer_status(resolved)["customerExternalStatus"] == "transfered"


def test_group_scope_confirmation_queries_preserve_or_boundaries():
    """每个 OR 分支分别与 sys_id 绑定，且仅提取安全支持的分组运算符。"""
    query = "active=true^assignment_group.nameLIKEOps^ORassignment_groupDYNAMICabc^state=2"
    assert TicketExternalGroupScopeService.extract_group_clauses(query) == [
        "assignment_group.nameLIKEOps",
        "assignment_groupDYNAMICabc",
    ]
    assert TicketExternalGroupScopeService.build_verification_queries("abc123", query) == [
        "sys_id=abc123^assignment_group.nameLIKEOps",
        "sys_id=abc123^assignment_groupDYNAMICabc",
    ]


def test_status_event_requires_confirmed_scope_and_explicit_empty_assignee():
    """范围未知、非空指派和终态都不触发事件，且不依赖重复组名配置。"""
    config = {"enabled": True, "status": "handle_one", "tables": ["incident"], "excludeStates": ["Resolved"]}
    fields = {
        "source_system": "snow_pull",
        "source_table": "incident",
        "external_group_in_scope": True,
        "external_assignment_group": "Support",
        "external_assigned_to_empty": True,
        "external_state_is_terminal": False,
        "external_status_text": "In Progress",
    }
    assert TicketAssignmentDecisionService._resolve_status_event(config, fields)["status"] == "handle_one"
    unknown_scope = {**fields, "external_group_in_scope": None}
    assigned = {**fields, "external_assigned_to_empty": False}
    assert TicketAssignmentDecisionService._resolve_status_event(config, unknown_scope) is None
    assert TicketAssignmentDecisionService._resolve_status_event(config, assigned) is None
    assert TicketAssignmentDecisionService._resolve_status_event(config, {**fields, "source_system": "sg_pull"}) is None
    assert TicketAssignmentDecisionService._resolve_status_event(
        config, {**fields, "external_status_text": "Resolved", "external_state_is_terminal": True}
    ) is None
    assert TicketAssignmentDecisionService._resolve_status_event(
        {**config, "groupNameKeywords": ["NeverMatch"]}, fields
    ) is None


def test_event_fingerprint_stable_for_same_input():
    """重复观察相同外部事件生成稳定指纹。"""
    config = {"enabled": True, "status": "handle_one", "tables": ["incident"]}
    fields = {
        "source_system": "snow_pull",
        "source_table": "incident",
        "external_group_in_scope": True,
        "external_assignment_group": "Ops",
        "external_assigned_to_empty": True,
        "external_state_is_terminal": False,
        "external_status_text": "In Progress",
    }
    first = TicketAssignmentDecisionService._resolve_status_event(config, fields)
    second = TicketAssignmentDecisionService._resolve_status_event(config, fields)
    assert first["fingerprint"] == second["fingerprint"]


@pytest.mark.parametrize("query", [
    "assignment_group.nameLIKEOps^assignment_groupDYNAMICabc",
    "assignment_group.nameLIKEOps^NQassignment_groupDYNAMICabc",
    "assignment_group=abc",
    "assignment_group.nameLIKEOps^ORstate=2",
    "state=2^ORassignment_group.nameLIKEOps",
    "assignment_group.nameLIKEOps^active=true^ORassignment_groupDYNAMICabc",
    ["assignment_group.nameLIKEOps", "active=true"],
])
def test_unsafe_group_query_is_unknown(query):
    """复杂编码结构无法等价提取时拒绝做范围外结论。"""
    assert TicketExternalGroupScopeService.extract_group_clauses(query) == []
    records = [{"sys_id": "a123"}]
    with patch(
        "modules.ticket.service.sync.ticket_external_group_scope_service.ServiceNowTableApiUtil.request_list"
    ) as request:
            result = TicketExternalGroupScopeService.confirm_records(
                records=records,
                query_override=query,
                instance_url="https://example.test",
                table="incident",
                headers={},
            )
    assert result == records
    request.assert_not_called()


@pytest.mark.parametrize("status", ["Complete", "Closed Complete", "Closed Incomplete", "Closed Skipped"])
def test_sc_task_terminal_display_text_excludes_event(status):
    """目录任务按真实显示文本判断终态，不复用 incident 数字状态。"""
    mapping = {
        "snowTable": "sc_task", "ticketStatus": status,
        "externalAssignedTo": "", "externalGroupInScope": True,
    }
    facts = TicketExternalFactsService.from_mapping(mapping, "snow_pull")
    assert facts.terminal is True
    assert TicketAssignmentDecisionService._resolve_status_event(
        {"enabled": True}, facts.condition_fields()
    ) is None
    assert TicketExternalFactsService.from_mapping({**mapping, "ticketStatus": "6"}).terminal is False


@pytest.mark.parametrize("source", ["snow_pull", "sg_pull"])
def test_replay_refreshes_latest_orm_and_preserves_other_domains(source):
    """锁内重读最新模块和 JSON，空人员直连新单可分配且不抹 ACK/SLA。"""
    engine = create_engine("sqlite:///:memory:")
    Ticket.__table__.create(engine)
    try:
        with Session(engine, expire_on_commit=False) as db:
            ticket = Ticket(
                ticket_id=1, ticket_no="TEST-1", title="test", status="processing",
                module_name="Old", current_assignee_id=None, current_assignee_name="",
                extra_data={"external_sync": {"sourceSystem": source}},
            )
            db.add(ticket)
            db.commit()
            # 绕过会话内旧实例，模拟独立任务刚写入模块与 ACK/SLA。
            latest_extra = {
                "external_sync": {"sourceSystem": source},
                "service_now_pull": {"ackWriteStatus": "success"},
                "external_field_mapping": {"resolutionBusinessTimeLeft": None, "ticketStatus": "In Progress"},
                "sla_audit": {"fresh": True},
            }
            with engine.begin() as connection:
                connection.execute(Ticket.__table__.update().where(Ticket.ticket_id == 1).values(
                    module_name="New", extra_data=latest_extra
                ))
            rules = [{
                "name": "new-module",
                "condition": "module_name == 'New'",
                "currentAssignee": {"email": "owner@example.test"},
            }]
            with patch(
                "modules.ticket.service.sync.ticket_assignment_identity_service."
                "TicketAssignmentIdentityService.resolve_person",
                return_value={"userId": None, "name": "owner", "email": "owner@example.test"},
            ):
                result = TicketAssignmentReplayService.replay_assignment_after_module_fill(
                    db, ticket, config={"ticketAssignments": {"enabled": True, "rules": rules}}
                )
            assert result["changedRoles"] == ["currentAssignee"]
            db.expire_all()
            saved = db.get(Ticket, 1)
            assert saved.current_assignee_name == "owner"
            assert saved.module_name == "New"
            assert saved.extra_data["sla_audit"] == {"fresh": True}
            assert saved.extra_data["service_now_pull"] == latest_extra["service_now_pull"]
            assert saved.extra_data["external_field_mapping"] == latest_extra["external_field_mapping"]
    finally:
        engine.dispose()
