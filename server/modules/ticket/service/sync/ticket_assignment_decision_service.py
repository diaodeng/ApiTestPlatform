"""人员规则入口，状态决策由独立策略处理。"""
from dataclasses import dataclass
from typing import Any

from sqlalchemy.orm import Session

from modules.ticket.service.sync.ticket_assignment_rule_service import TicketAssignmentRuleService


@dataclass(frozen=True)
class TicketAssignmentDecision:
    """人员规则决策。"""

    assignment: dict[str, Any] | None


class TicketAssignmentDecisionService:
    """集中运行 ticketAssignments，保证规则重放入口复用同一人员解析器。"""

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
        """只求值人员槽位。"""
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
        return TicketAssignmentDecision(assignment=assignment)
