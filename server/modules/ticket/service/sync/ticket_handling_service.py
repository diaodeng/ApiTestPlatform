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
        before: bool | None = None,
        source_time: datetime | None = None,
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
        # 只以明确的外部流转授权清空或使用观察时间。配置变化、初次核验不构成流转。
        wb = pull.get("bitableWriteback") or {}
        mapped = wb.get("enabled") and not wb.get("dryRun", True) and any(
            row.get("ticketField") == "resolved_at" for row in wb.get("fieldMappings") or []
        )
        clear_enabled = mapped and any(
            row.get("ticketField") == "resolved_at" and row.get("clearWhenEmpty")
            for row in wb.get("fieldMappings") or []
        )
        for key in ("resolutionCandidate", "resolutionClearId"):
            mapping.pop(key, None)
        if decision.required is False and current is not None and mapped:
            # 已有库值也要允许补齐飞书空列，不回写已有时间。
            mapping["resolutionCandidate"] = None
        elif decision.required is False and current is None:
            candidate = source_time or (now if before is True else None)
            if mapped:
                # 定位飞书后再决定入库值；重试沿用原流转时间，绝不使用重试时间。
                mapping["resolutionCandidate"] = (
                    candidate.isoformat() if candidate else previous.get("resolutionCandidate")
                )
            elif candidate:
                updates["resolved_at"] = candidate
        elif decision.required is True and before is False:
            if current is not None:
                updates["resolved_at"] = None
            if clear_enabled:
                mapping["resolutionClearId"] = now.isoformat(timespec="microseconds")
        elif decision.required is True and previous.get("resolutionClearId") and clear_enabled:
            mapping["resolutionClearId"] = previous["resolutionClearId"]
        elif decision.required is None:
            # 未知观察保留待处理凭据，但本轮不允许执行。
            for key in ("resolutionCandidate", "resolutionClearId"):
                if key in previous:
                    mapping[key] = previous[key]
        if "resolved_at" in updates:
            logger.info(
                f"解决时间变更: ticket={getattr(ticket, 'ticket_no', 'new')}, old={current}, "
                f"new={updates['resolved_at']}, reason={decision.reason}, before={before}, after={decision.required}"
            )
        if "resolved_at" in updates or decision.required is None:
            logger.info(
                f"外部处理判定: ticket={getattr(ticket, 'ticket_no', 'new')}, reason={decision.reason}, "
                f"required={decision.required}, update_time={'resolved_at' in updates}"
            )
        return decision
