"""内部状态变化在原工单事务中落库，不另行提交。"""

from datetime import datetime

from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.do.ticket_do import Ticket, TicketStatusHistory
from modules.ticket.service.core.ticket_processing_metric_service import TicketProcessingMetricService
from modules.ticket.service.sync.ticket_internal_status_policy_service import TicketInternalStatusPolicyService


class TicketStatusTransitionService:
    """主拉取和局部核验共用历史及状态时间维护。"""

    @staticmethod
    def record(db: Session, ticket: Ticket, updates: dict, now: datetime) -> None:
        """仅真实变化写一条历史，回流但目标相同时只更新回流标记。"""
        state = (updates.get("extra_data") or {}).get("internal_status_sync") or {}
        if not state.get("statusChanged") or updates.get("status") != state.get("targetInternalStatus"):
            return
        previous = state.get("previousInternalStatus")
        reason = (
            f"外部同步 {state['lastDecision']} {state['matchedRule']} "
            f"{state['previousCustomerStatus']} → {state['currentCustomerStatus']}"
        )
        TicketDao.close_open_status_history_sync(db, ticket.ticket_id, now)
        TicketDao.add_status_history_sync(
            db,
            TicketStatusHistory(
                ticket_id=ticket.ticket_id,
                from_status=previous or None,
                to_status=updates["status"],
                operator_id=0,
                operator_name="system",
                started_at=now,
                comment=reason[:240],
            ),
        )

    @classmethod
    def observe(
        cls,
        db: Session,
        ticket: Ticket,
        updates: dict,
        config: dict,
        scene: str,
        now: datetime,
        *,
        missing: bool = False,
        force: bool = False,
        legacy: bool = False,
        source_record: dict | None = None,
    ) -> None:
        """局部同步同样消费状态事件；调用方已锁定工单，负责最终写入工单并提交。"""
        TicketInternalStatusPolicyService.apply(
            ticket,
            updates["extra_data"],
            updates,
            config,
            scene,
            now,
            missing=missing,
            force=force,
            legacy=legacy,
            source_record=source_record,
        )
        if "status" in updates:
            TicketProcessingMetricService.apply_status_time_fields(
                ticket=ticket,
                from_status=ticket.status,
                to_status=updates["status"],
                update_data=updates,
                now=now,
            )
            cls.record(db, ticket, updates, now)
