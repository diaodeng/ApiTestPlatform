"""统一人员槽位和外部状态事件决策；不承担数据库写入。"""
import hashlib
import json
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from modules.ticket.service.sync.ticket_assignment_rule_service import TicketAssignmentRuleService


@dataclass(frozen=True)
class RuleStatusDecision:
    """规则状态进入决策；与人员留痕和外部状态事件各自独立。"""

    apply: bool
    status: str
    state: dict[str, Any]


@dataclass(frozen=True)
class TicketAssignmentDecision:
    """人员规则及独立状态事件的合并决策。"""

    assignment: dict[str, Any] | None
    status_event: dict[str, Any] | None


class TicketAssignmentDecisionService:
    """集中运行 ticketAssignments 与状态事件，保证规则重放入口复用同一人员解析器。"""

    @classmethod
    def decide(
        cls,
        db: Session,
        *,
        assignment_config: dict[str, Any] | None,
        condition_fields: dict[str, Any],
        existing_ticket: Any | None = None,
        direct_pull: bool = False,
    ) -> TicketAssignmentDecision:
        """人员规则首条命中与状态事件并行求值，事件不截断人员规则。"""
        config = assignment_config if isinstance(assignment_config, dict) else {}
        assignment = None
        if config.get("enabled") and config.get("rules"):
            assignment = TicketAssignmentRuleService.resolve_ticket_assignment(
                db,
                condition_fields=condition_fields,
                rules=config.get("rules") or [],
                existing_ticket=existing_ticket,
                role_policies=(config.get("rolePolicies") or {}) if direct_pull else None,
            )
        event = cls._resolve_status_event(config.get("statusEvents"), condition_fields)
        return TicketAssignmentDecision(assignment=assignment, status_event=event)

    @staticmethod
    def resolve_rule_status(
        assignment: dict[str, Any] | None,
        previous_state: dict[str, Any] | None,
    ) -> RuleStatusDecision:
        """状态规则首次命中、语义变化或退出后重入才应用，持续命中让出状态映射。"""
        result = assignment if isinstance(assignment, dict) else {}
        previous = previous_state if isinstance(previous_state, dict) else {}
        status = str(result.get("statusOverride") or "").strip()
        if not status:
            return RuleStatusDecision(apply=False, status="", state={"active": False})
        # 纯状态规则独立匹配时，其身份优先于同时命中的人员规则。
        rule = result.get("legacyStatusRule") or result.get("matchedRule") or {}
        semantic_key = str(rule.get("semanticKey") or "")
        if not semantic_key:
            # 兼容历史结果结构，摘要只含条件和目标状态，显示名不影响进入判定。
            semantic_key = TicketAssignmentRuleService.semantic_key({
                "condition": str(rule.get("condition") or ""), "status": status,
            })
        entered = (
            not previous.get("active")
            or previous.get("semanticKey") != semantic_key
            or previous.get("status") != status
        )
        return RuleStatusDecision(
            apply=entered,
            status=status,
            state={"active": True, "semanticKey": semantic_key, "status": status},
        )

    @staticmethod
    def _resolve_status_event(raw_config: Any, facts: dict[str, Any]) -> dict[str, Any] | None:
        """按明确外部事实过滤状态事件，并生成稳定事件指纹。"""
        config = raw_config if isinstance(raw_config, dict) else {}
        if not config.get("enabled"):
            return None
        if str(facts.get("source_system") or "") != "snow_pull":
            return None
        tables = config.get("tables") if isinstance(config.get("tables"), list) else ["incident", "sc_task"]
        if facts.get("source_table") not in tables:
            return None
        if facts.get("external_group_in_scope") is not True:
            return None
        if facts.get("external_assigned_to_empty") is not True or facts.get("external_state_is_terminal") is True:
            return None
        keywords = config.get("groupNameKeywords") if isinstance(config.get("groupNameKeywords"), list) else []
        group = str(facts.get("external_assignment_group") or "").casefold()
        if keywords and not any(str(keyword or "").strip().casefold() in group for keyword in keywords):
            return None
        exclude_states = config.get("excludeStates") if isinstance(config.get("excludeStates"), list) else []
        state_text = str(facts.get("external_status_text") or "").strip().casefold()
        if any(str(state or "").strip().casefold() == state_text for state in exclude_states):
            return None
        status = str(config.get("status") or "handle_one").strip()
        if not status:
            return None
        identity = {
            "table": facts.get("source_table"),
            "group": group,
            "status": status,
            "mode": str(config.get("mode") or "on_enter"),
            "lifecycle": str(facts.get("external_status_text") or "").casefold(),
        }
        fingerprint = hashlib.sha256(json.dumps(identity, ensure_ascii=False, sort_keys=True).encode()).hexdigest()
        return {"name": "statusEvents", "fingerprint": fingerprint, "mode": identity["mode"], "status": status}
