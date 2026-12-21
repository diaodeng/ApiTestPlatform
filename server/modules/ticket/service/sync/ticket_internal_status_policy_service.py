"""SN/SG 的单一内部状态决策。只消费锁内旧快照和本次观察，不发送通知。"""

import hashlib
import json
import re
from dataclasses import dataclass
from datetime import datetime

from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.enums.ticket_enums import TicketStatus
from modules.ticket.service.sync.ticket_external_facts_service import TicketExternalFactsService
from modules.ticket.service.sync.ticket_handling_service import TicketHandlingService
from modules.ticket.service.sync.ticket_internal_status_config_service import InternalStatusPolicy, StatusRule
from modules.ticket.service.sync.ticket_resolution_service import TicketResolutionService
from modules.ticket.service.sync.ticket_sync_condition_evaluator import evaluate_ticket_condition
from modules.ticket.service.sync.ticket_sync_field_mapping_service import TicketSyncFieldMappingService
from utils.log_util import logger


@dataclass(frozen=True)
class StatusDecision:
    """一次观察最多生成一个目标，回流与实际状态变化分开记录。"""

    target: str
    reason: str
    rule: str = ""
    allow_write: bool = False


def mapped_status(raw: str, mappings: list) -> str:
    """只认配置中的合法映射或标准状态，禁止未匹配原文落入内部状态。"""
    value = TicketSyncFieldMappingService.resolve_status_by_external_value(status_text=raw, status_mappings=mappings)
    if not value or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]{0,49}", value):
        return ""
    if value in {item.value for item in TicketStatus} or value == "handle_one":
        return value
    if TicketSyncFieldMappingService.match_mapping_exact(raw, mappings):
        return value
    return ""


def match_rules(
    policy: InternalStatusPolicy, fields: dict, events: set[str], prior: dict
) -> tuple[StatusRule | None, dict]:
    """所有进入条件都留痕，低优先级规则不能在下一轮补触发。规则变化只建立新基准。"""
    active = {}
    winner = None
    for rule in sorted(policy.rules, key=lambda item: item.priority):
        if not rule.enabled or rule.source not in ("both", fields["sourceSystem"]):
            continue
        if rule.event != "enter" and rule.event not in events:
            continue
        key = hashlib.sha256(
            json.dumps([rule.source, rule.condition, rule.action, rule.target], ensure_ascii=False).encode()
        ).hexdigest()[:24]
        if rule.event == "enter" and (
            fields["currentHandlingRequired"] is None
            or (
                rule.migrated == "snow"
                and (fields["external_group_in_scope"] is None or fields["external_assigned_to_empty"] is None)
            )
        ):
            if key in prior:
                active[key] = prior[key]
            continue
        try:
            hit = bool(evaluate_ticket_condition(rule.condition, fields))
        except (TypeError, ValueError, KeyError) as exc:
            logger.warning(f"内部状态规则未执行: rule={rule.name}, reason={type(exc).__name__}")
            if key in prior:
                active[key] = prior[key]
            continue
        if rule.event == "enter":
            active[key] = hit
            # 新建时允许进入规则参与初始化，存量单初次观察仅建立条件基准。
            if not fields["isNew"] and prior.get(key, True):
                continue
            if fields["currentHandlingRequired"] is False:
                continue
        if hit and winner is None:
            winner = rule
    return winner, active


def choose_status(
    policy: InternalStatusPolicy,
    mode: str,
    old: str,
    mapped: str,
    events: set[str],
    rule: StatusRule | None,
    force: bool,
) -> StatusDecision:
    """显式订正、初始化、用户规则、默认回流、跟随映射按顺序裁决。"""
    initial = bool(events & {"create", "empty"})
    if force and mapped:
        return StatusDecision(mapped, "force", allow_write=True)
    if not initial and mode == "initialize_only":
        return StatusDecision(old, "initialize_only")
    if rule:
        target = {"set": rule.target, "keep": old, "map": mapped}.get(rule.action)
        if target or not initial:
            return StatusDecision(
                target or old, "rule_" + rule.action, rule.name, bool(target and rule.action != "keep" and not initial)
            )
    if initial:
        value = mapped if policy.initialMode == "map" else ""
        return StatusDecision(value or policy.defaultStatus, "initialize")
    if "reentry" in events:
        if policy.reentryEnabled:
            return StatusDecision(policy.reentryStatus, "reentry", allow_write=True)
        return StatusDecision(old, "reentry_disabled")
    if mode == "follow_external" and "external" in events and mapped:
        return StatusDecision(mapped, "follow_external", allow_write=True)
    return StatusDecision(old, "preserve")


class TicketInternalStatusPolicyService:
    """统一消费外部事实。输入 extra 和 mapping 均为调用方的可写副本。"""

    @staticmethod
    def apply(
        ticket: Ticket | None,
        extra: dict,
        updates: dict,
        config: dict,
        scene: str,
        now: datetime,
        *,
        missing: bool = False,
        force: bool = False,
        context: dict | None = None,
        legacy: bool = False,
        source_record: dict | None = None,
    ) -> StatusDecision:
        """同一事务计算解决时间、回流、状态和飞书写入权限。"""
        policy = InternalStatusPolicy.model_validate(config.get("internalStatusPolicy") or {})
        mode = getattr(policy, scene)
        pull = config.get("snowPull" if scene == "snow_pull" else "sgPull") or {}
        mappings = config.get("statusMappings") or []
        old = str(getattr(ticket, "status", "") or "").strip()
        stored = getattr(ticket, "extra_data", None) or {}
        previous = stored.get("external_field_mapping") or {}
        prior = stored.get("internal_status_sync") or {}
        current = extra.setdefault("external_field_mapping", {})
        raw = str(current.get("ticketStatus") or "").strip()
        customer = str(current.get("customerExternalStatus") or raw)
        facts = TicketExternalFactsService.from_mapping(current, scene)
        # 未知观察不消耗最近一次可靠的前态。新旧事实均用本次规则计算，避免改名单产生伪回流。
        baseline = prior.get("lastKnownFacts") or previous
        before = TicketHandlingService.evaluate(
            baseline, pull, mappings, missing=baseline.get("customerExternalStatus") == "transfered"
        ).required
        if legacy and missing:
            # 历史导入单无可靠外部事实，只有跟随模式允许使用显式配置的兜底。
            fallback = (pull.get("reconcile") or {}).get("missingStatus")
            already_missing = (stored.get("snowReconcile") or {}).get("lastProbeFound") is False
            use_fallback = bool(fallback and mode == "follow_external" and not already_missing)
            decision = StatusDecision(fallback if use_fallback else old, "legacy_missing", allow_write=use_fallback)
            extra["internal_status_sync"] = {
                **prior,
                "previousInternalStatus": old,
                "targetInternalStatus": decision.target,
                "lastDecision": decision.reason,
                "matchedRule": "",
                "statusChanged": decision.target != old,
                "writebackAllowed": use_fallback,
                "previousCustomerStatus": customer,
                "currentCustomerStatus": customer,
            }
            if use_fallback:
                extra["internal_status_sync"]["writebackId"] = now.isoformat(timespec="microseconds")
            if old != decision.target:
                updates["status"] = decision.target
            return decision
        current_known = TicketHandlingService.apply(
            ticket, current, pull, mappings, updates, now, missing=missing or customer == "transfered",
            before=before,
            source_time=TicketResolutionService.source_time(source_record) if scene == "snow_pull" else None,
        ).required
        old_customer = str(baseline.get("customerExternalStatus") or baseline.get("ticketStatus") or "")
        old_raw = str(baseline.get("ticketStatus") or "")
        reentry = bool(ticket and before is False and current_known is True)
        events = set()
        if not ticket:
            events.add("create")
        elif not old:
            events.add("empty")
        if reentry:
            events.add("reentry")
        # 原文变化按相邻观察识别；回流单独使用最近一次明确事实，避免未知状态反复触发事件。
        observed_raw = previous.get("ticketStatus") or old_raw
        observed_customer = previous.get("customerExternalStatus") or old_customer
        if ticket and observed_raw and raw and raw.casefold() != observed_raw.casefold() and not missing:
            events.add("external")
            if raw.casefold() == "resolved":
                events.add("resolved")
            if raw.casefold() in {"closed", "complete", "closed complete", "closed incomplete", "closed skipped"}:
                events.add("closed")
        if ticket and observed_customer and customer and observed_customer.casefold() != customer.casefold():
            events.add("customer")
            if customer == "transfered":
                events.add("transfer")
        for key, event in (("externalAssignedTo", "assigned"), ("externalAssignmentGroup", "group")):
            if not missing and key in previous and key in current and current[key] != previous[key]:
                events.add(event)
        fields = {
            **(context or {}),
            **current,
            **facts.condition_fields(),
            "isNew": ticket is None,
            "status": old,
            "internalStatus": old,
            "sourceSystem": scene,
            "previousExternalStatus": old_raw,
            "currentExternalStatus": raw,
            "previousCustomerStatus": old_customer,
            "currentCustomerStatus": customer,
            "previousHandlingRequired": before,
            "currentHandlingRequired": current_known,
            "externalStatusLower": raw.casefold(),
            "externalGroupInScope": facts.group_in_scope,
            "externalAssignedToEmpty": facts.assigned_to == "" if facts.assigned_to is not None else None,
        }
        for key, alias in (
            ("project_id", "projectId"),
            ("module_id", "moduleId"),
            ("merchant_name", "merchantName"),
            ("module_name", "moduleName"),
            ("module_code", "moduleCode"),
        ):
            fields[key] = fields[alias] = updates.get(key) or getattr(ticket, key, None)
        for role in ("current_assignee", "first_line_assignee", "internal_owner"):
            fields[f"internal_{role}_id"] = getattr(ticket, f"{role}_id", None)
        fields["internalCurrentAssigneeId"] = fields["internal_current_assignee_id"]
        fields["current_assignee_name"] = (
            current.get("currentAssigneeName") or fields.get("current_assignee_name") or ""
        )
        # 仅初始化模式下，其他事件不得抢占创建/补空规则的优先级。
        eligible = policy
        if mode == "initialize_only":
            eligible = policy.model_copy(update={"rules": [r for r in policy.rules if r.event in ("create", "empty")]})
        rule, active = match_rules(eligible, fields, events, prior.get("activeConditions") or {})
        mapped = mapped_status(raw, mappings) if not missing else ""
        if (
            legacy
            and mode == "follow_external"
            and mapped not in ((pull.get("reconcile") or {}).get("legacyFinalStatuses", ["closed"]))
        ):
            events.discard("external")
        decision = choose_status(policy, mode, old, mapped, events, rule, force)
        changed = decision.target != old
        if changed or "status" in updates:
            updates["status"] = decision.target
        state = {
            **prior,
            "mode": mode,
            "activeConditions": active,
            "lastDecision": decision.reason,
            "matchedRule": decision.rule,
            "previousInternalStatus": old,
            "targetInternalStatus": decision.target,
            "statusChanged": changed,
            "writebackAllowed": decision.allow_write,
            "previousCustomerStatus": old_customer,
            "currentCustomerStatus": customer,
            "previousHandlingRequired": before,
            "currentHandlingRequired": current_known,
            "reentryCount": int(prior.get("reentryCount") or 0),
        }
        if decision.allow_write:
            state["writebackId"] = now.isoformat(timespec="microseconds")
        if current_known is None and not prior.get("lastKnownFacts") and before is not None:
            state["lastKnownFacts"] = {
                key: baseline.get(key) for key in ("ticketStatus", "customerExternalStatus", "externalGroupInScope")
            }
            state["lastKnownHandlingRequired"] = before
        if current_known is not None:
            state["lastKnownFacts"] = {
                k: current.get(k) for k in ("ticketStatus", "customerExternalStatus", "externalGroupInScope")
            }
            state["lastKnownHandlingRequired"] = current_known
        if reentry:
            state.update(
                reentryCount=state["reentryCount"] + 1,
                lastReentryAt=now.isoformat(timespec="microseconds"),
                lastReentryReason=old_customer,
                lastReentryTo=customer,
            )
        extra["internal_status_sync"] = state
        extra.pop("rule_status_state", None)
        extra.pop("statusEvent", None)
        logger.info(
            f"内部状态决策: id={getattr(ticket, 'ticket_id', None)}, source={scene}, "
            f"reason={decision.reason}, rule={decision.rule}, reentry={reentry}, {old}->{decision.target}"
        )
        return decision
