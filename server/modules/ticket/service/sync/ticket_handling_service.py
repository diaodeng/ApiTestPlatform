"""直连工单处理范围判定，普通拉取与存量核验共用。"""

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.service.sync.ticket_sync_field_mapping_service import TicketSyncFieldMappingService
from utils.log_util import logger


@dataclass(frozen=True)
class HandlingDecision:
    """None 表示未观察到可靠结果，禁止据此写清时间。"""

    required: bool | None
    reason: str


class TicketHandlingService:
    """只依据外部事实决定是否还需处理，不使用内部流转状态或人员规则状态。"""

    @staticmethod
    def evaluate(mapping: dict, pull: dict, status_mappings: list, *, missing: bool = False) -> HandlingDecision:
        """原文名单优先，未启用时兼容外部状态映射码。转组必须有本次明确证据。"""
        explicit = pull.get("handlingMode") == "external"
        legacy = pull.get("resolvedStatuses") or []
        if not explicit and not legacy:
            return HandlingDecision(None, "disabled")
        raw = str(mapping.get("ticketStatus") or "").strip()
        transferred = missing or (
            mapping.get("externalGroupInScope") is False and mapping.get("customerExternalStatus") == "transfered"
        )
        if transferred:
            raw = "transfered"
        if not raw:
            return HandlingDecision(None, "no_external_state")
        if explicit:
            required = {s.casefold() for s in pull.get("requiredExternalStatuses") or []}
            done = {s.casefold() for s in pull.get("resolvedExternalStatuses") or []}
            key = raw.casefold()
            if key in required and key in done:
                return HandlingDecision(None, "conflicting_rules")
            if key in required:
                return HandlingDecision(True, "required_list")
            if key in done:
                return HandlingDecision(False, "resolved_list")
            return HandlingDecision(None, "unmatched_external_state")
        if raw.casefold() == "transfered":
            return HandlingDecision(False, "transfered")
        mapped = TicketSyncFieldMappingService.resolve_status_by_external_value(
            status_text=raw,
            status_mappings=status_mappings,
        )
        return HandlingDecision(mapped not in legacy, "external_mapping")

    @classmethod
    def apply(
        cls,
        ticket: Ticket | None,
        mapping: dict,
        pull: dict,
        status_mappings: list,
        updates: dict[str, Any],
        now: datetime,
        *,
        missing: bool = False,
    ) -> HandlingDecision:
        """以单次观察为准，只在必要时补写或清空解决时间，记录决策原因。"""
        decision = cls.evaluate(mapping, pull, status_mappings, missing=missing)
        previous = (getattr(ticket, "extra_data", None) or {}).get("external_field_mapping") or {}
        mapping["handlingReason"] = decision.reason
        mapping["handlingRequired"] = decision.required
        if previous.get("handlingRequired") != decision.required:
            mapping["handlingChangedAt"] = now.isoformat(timespec="seconds")
        elif previous.get("handlingChangedAt"):
            mapping["handlingChangedAt"] = previous["handlingChangedAt"]
        current = getattr(ticket, "resolved_at", None)
        if decision.required is False and current is None:
            updates["resolved_at"] = now
        elif decision.required is True and current is not None:
            updates["resolved_at"] = None
        if "resolved_at" in updates or decision.required is None:
            logger.info(
                f"外部处理判定: ticket={getattr(ticket, 'ticket_no', 'new')}, reason={decision.reason}, "
                f"required={decision.required}, update_time={'resolved_at' in updates}"
            )
        return decision
