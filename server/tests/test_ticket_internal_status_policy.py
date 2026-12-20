"""跨来源状态策略、旧配置迁移和误触发保护。"""

import hashlib
import json
from copy import deepcopy
from datetime import datetime
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from modules.ticket.service.sync.ticket_assignment_rule_service import TicketAssignmentRuleService
from modules.ticket.service.sync.ticket_internal_status_config_service import InternalStatusPolicy
from modules.ticket.service.sync.ticket_internal_status_policy_service import TicketInternalStatusPolicyService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService


@pytest.fixture(params=["snow_pull", "sg_pull"])
def case(request):
    """两条直连链路用相同的状态事实和规则。"""
    pull = {
        "handlingMode": "external",
        "requiredExternalStatuses": ["Open", "Assigned", "On Hold"],
        "resolvedExternalStatuses": ["Closed", "Resolved", "transfered"],
    }
    cfg = {
        "snowPull": pull,
        "sgPull": pull,
        "statusMappings": [{"keywords": ["open"], "status": "processing"}],
        "internalStatusPolicy": {},
    }
    return SimpleNamespace(config=cfg, policy=cfg["internalStatusPolicy"], source=request.param, ticket=None)


def observe(case, raw, *, customer=None, force=False, legacy=False, missing=False, **fields):
    """模拟锁内读取旧工单后提交本轮增量，保留实际的状态和处理记忆。"""
    item = case.ticket
    extra = deepcopy(item.extra_data) if item else {}
    extra["external_field_mapping"] = {"ticketStatus": raw, "customerExternalStatus": customer or raw, **fields}
    updates = {"extra_data": extra}
    decision = TicketInternalStatusPolicyService.apply(
        item,
        extra,
        updates,
        case.config,
        case.source,
        datetime.now(),
        force=force,
        legacy=legacy,
        missing=missing,
    )
    if item is None:
        item = SimpleNamespace(status="", resolved_at=None)
        case.ticket = item
    vars(item).update(updates)
    return decision


def state(case):
    """读取统一决策审计。"""
    return case.ticket.extra_data["internal_status_sync"]


def test_default_reentry_keeps_manual_progress_once(case):
    assert observe(case, "Open").target == "processing"
    case.ticket.status = "wait_dev"
    assert observe(case, "On Hold").target == "wait_dev"
    assert observe(case, "Resolved").target == "wait_dev"
    when = case.ticket.resolved_at
    assert when
    assert observe(case, "Closed").target == "wait_dev"
    assert case.ticket.resolved_at == when
    assert observe(case, "Assigned").target == "handle_one"
    assert state(case)["writebackAllowed"] and not case.ticket.resolved_at
    case.ticket.status = "wait_release"
    assert observe(case, "Assigned").target == "wait_release"
    assert not state(case)["writebackAllowed"]
    assert state(case)["reentryCount"] == 1


def test_unknown_does_not_consume_reentry(case):
    observe(case, "Open", customer="transfered")
    observe(case, "Unknown")
    assert observe(case, "Open").reason == "reentry"
    assert state(case)["lastReentryReason"] == "transfered"


def test_transfer_same_raw_two_cycles(case):
    observe(case, "Open")
    for count in [1, 2]:
        observe(case, "Open", customer="transfered")
        assert observe(case, "Open").target == "handle_one"
        assert state(case)["reentryCount"] == count
        assert state(case)["statusChanged"] is (count == 1)
        assert state(case)["writebackAllowed"]


def test_rule_change_is_not_a_return(case):
    observe(case, "Closed")
    pull = case.config["snowPull"]
    pull["resolvedExternalStatuses"].remove("Closed")
    pull["requiredExternalStatuses"].append("Closed")
    assert observe(case, "Closed").reason == "preserve"
    assert state(case)["reentryCount"] == 0
    assert case.ticket.resolved_at is None


def test_custom_keep_beats_set_and_default(case):
    case.policy["rules"] = [
        {"name": "later", "priority": 50, "target": "pending"},
        {"name": "first", "priority": 2, "action": "keep", "condition": "internalStatus in ['wait_dev']"},
    ]
    observe(case, "Closed")
    case.ticket.status = "wait_dev"
    assert observe(case, "Assigned").target == "wait_dev"
    assert state(case)["matchedRule"] == "first" and not state(case)["writebackAllowed"]
    observe(case, "Closed")
    case.ticket.status = "wait_user"
    assert observe(case, "Open").target == "pending"


def test_initialize_only_and_force(case):
    case.policy[case.source] = "initialize_only"
    assert observe(case, "Unmapped raw").target == "handle_one"
    case.ticket.status = ""
    assert observe(case, "Open").target == "processing"
    observe(case, "Closed")
    assert observe(case, "Open").target == "processing"
    assert observe(case, "Closed", force=True).target == "closed"


def test_follow_external_and_fixed(case):
    case.policy.update(initialMode="fixed", defaultStatus="wait_dev")
    case.policy[case.source] = "follow_external"
    assert observe(case, "Open").target == "wait_dev"
    assert observe(case, "Open").target == "wait_dev"
    assert observe(case, "Closed").target == "closed"


def test_migrate_once_preserves_person_slot(case):
    raw = {
        "snowPull": {"statusEvents": {"enabled": True, "tables": ["incident"], "groupNameKeywords": ["ops"]}},
        "ticketAssignments": {
            "enabled": True,
            "rules": [
                {"condition": "sourceSystem == 'sg_pull'", "status": "pending", "firstLine": {"userId": 2}},
                {"condition": "internal_current_assignee_id > 0", "status": "processing"},
            ],
        },
    }
    cfg = TicketSyncConfigService.normalize_sync_config(raw)
    assert "statusEvents" not in cfg["snowPull"]
    people = cfg["ticketAssignments"]["rules"]
    assert len(people) == 1 and "status" not in people[0] and people[0]["firstLine"]["userId"] == 2
    policy = cfg["internalStatusPolicy"]
    assert len(policy["rules"]) == 3
    assert TicketSyncConfigService.normalize_sync_config(cfg)["internalStatusPolicy"] == policy
    case.config["internalStatusPolicy"] = policy
    fields = {"snowTable": "incident", "externalAssignedTo": "", "externalAssignmentGroup": "Ops"}
    first = observe(case, "Open", externalGroupInScope=True, **fields)
    assert first.target == ("handle_one" if case.source == "snow_pull" else "pending")
    case.ticket.status = "wait_release"
    observe(case, "Open", externalGroupInScope=None, **fields)
    assert observe(case, "Open", externalGroupInScope=True, **fields).target == "wait_release"


@pytest.mark.parametrize(
    "event,before,after",
    [
        ("external", "Open", "Assigned"),
        ("customer", "Open", "Assigned"),
        ("resolved", "Open", "Resolved"),
        ("closed", "Open", "Closed"),
        ("transfer", "Open", "transfered"),
    ],
)
def test_transition_only_once(case, event, before, after):
    case.policy["rules"] = [{"name": event, "event": event, "target": "wait_verify"}]
    observe(case, before)
    assert observe(case, after).target == "wait_verify"
    case.ticket.status = "processing"
    assert observe(case, after).target == "processing"


def test_legacy_default_preserves_and_follow_can_close(case):
    observe(case, "Open")
    case.ticket.status = "wait_dev"
    assert observe(case, "Closed", legacy=True).target == "wait_dev"
    assert observe(case, "Closed", legacy=True, missing=True).target == "wait_dev"
    case.policy[case.source] = "follow_external"
    observe(case, "Assigned", legacy=True)
    assert observe(case, "Closed", legacy=True).target == "closed"


def test_old_transferred_baseline_without_new_fields(case):
    case.ticket = SimpleNamespace(
        status="wait_dev",
        extra_data={
            "external_field_mapping": {"ticketStatus": "Open", "customerExternalStatus": "transfered"},
        },
    )
    assert observe(case, "Open").reason == "reentry"


def test_invalid_rule_rejected():
    with pytest.raises(ValidationError):
        InternalStatusPolicy.model_validate({"rules": [{"name": "bad", "target": "invalid code"}]})


def test_entry_baseline_and_overlapping_rules(case):
    """存量初次观察只记录基准，同时命中的低优先级规则不能隔轮补触发。"""
    observe(case, "Open")
    case.policy["rules"] = [
        {
            "name": target,
            "priority": i,
            "event": "enter",
            "condition": "currentExternalStatus == 'Open'",
            "target": target,
        }
        for i, target in enumerate(("first", "second"))
    ]
    assert observe(case, "Open").target == "processing"
    observe(case, "Assigned")
    assert observe(case, "Open").target == "first"
    case.ticket.status = "manual"
    assert observe(case, "Open").target == "manual"


@pytest.mark.parametrize("status", ["", "handle_one"])
def test_migration_does_not_change_assignment_identity(status):
    """旧规则的人员留痕必须在迁移及后续调整状态策略后继续匹配。"""
    raw = {"condition": "", "firstLine": {"userId": 3}, "status": status}
    config = TicketSyncConfigService.normalize_sync_config({"ticketAssignments": {"rules": [raw]}})
    rule = config["ticketAssignments"]["rules"][0]
    old = {k: rule[k] for k in ("condition", "currentAssignee", "firstLine", "internalOwner")}
    key = hashlib.sha256(json.dumps({**old, "status": status}, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
    config["internalStatusPolicy"]["rules"] = []
    saved = TicketSyncConfigService.normalize_sync_config(config)["ticketAssignments"]["rules"][0]
    assert TicketAssignmentRuleService.semantic_key(saved) == key
    saved["condition"] = "moduleId == 42"
    assert TicketAssignmentRuleService.semantic_key(saved) != key


def test_initialization_does_not_lose_creation_rule_to_entry(case):
    """仅初始化模式中，隐藏的进入规则不影响创建规则。"""
    case.policy[case.source] = "initialize_only"
    case.policy["rules"] = [
        {"name": "entry", "event": "enter", "priority": 0, "target": "entry"},
        {"name": "create", "event": "create", "priority": 1, "target": "custom"},
    ]
    assert observe(case, "Open").target == "custom"


def test_missing_legacy_is_not_reapplied(case):
    """历史单持续查无记录时保留人工进度。"""
    case.policy[case.source] = "follow_external"
    case.config["snowPull"]["reconcile"] = {"missingStatus": "wait_user"}
    observe(case, "Open")
    assert observe(case, "Open", legacy=True, missing=True).target == "wait_user"
    case.ticket.status = "manual"
    case.ticket.extra_data["snowReconcile"] = {"lastProbeFound": False}
    assert observe(case, "Open", legacy=True, missing=True).target == "manual"
