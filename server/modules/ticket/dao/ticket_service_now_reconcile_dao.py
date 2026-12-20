"""ServiceNow 对账专用有界候选查询与短事务实体读取。"""

from datetime import datetime

from sqlalchemy import func, not_, or_
from sqlalchemy.orm import Session

from modules.ticket.entity.do.ticket_do import Ticket


class TicketServiceNowReconcileDao:
    """只封装候选查询与行锁，不处理外部事实、状态或网络调用。"""

    @classmethod
    def list_candidates(
        cls,
        db: Session,
        *,
        prefix: str,
        statuses: list[str],
        cutoff: datetime | None,
        legacy_enabled: bool,
        limit: int,
        terminal_statuses: list[str],
        terminal_cutoff: str,
    ) -> list:
        """已跟踪 SN 不受内部状态限制；legacy 仍按配置状态筛选，单表总量有界。"""
        tracked = or_(
            Ticket.extra_data["service_now_pull"]["table"].as_string().in_(["incident", "sc_task"]),
            Ticket.extra_data["external_sync"]["sourceSystem"].as_string() == "snow_pull",
        )
        scope = or_(tracked, Ticket.status.in_(statuses)) if legacy_enabled and statuses else tracked
        required = Ticket.extra_data["external_field_mapping"]["handlingRequired"].as_boolean()
        query = db.query(
            required.label("handling_required"),
            Ticket.ticket_id, Ticket.ticket_no, Ticket.status, tracked.label("tracked"),
            Ticket.extra_data["external_sync"]["revision"].as_integer().label("revision"),
        ).filter(
            Ticket.del_flag == "0", Ticket.ticket_no.like(f"{prefix}%"), scope,
            (Ticket.status != "transfered") | required.is_(True),
            func.coalesce(
                Ticket.extra_data["external_field_mapping"]["customerExternalStatus"].as_string(), "",
            ) != "transfered",
        )
        if cutoff is not None:
            query = query.filter(Ticket.update_time < cutoff)
        # 已知终态单只在重查窗口过后再次入选；其它候选按 lastCheckedAt 公平轮转。
        terminal = required.is_(False) | (required.is_(None) & Ticket.status.in_(terminal_statuses))
        terminal_recent = terminal & (
            Ticket.extra_data["snowReconcile"]["lastCheckedAt"].as_string() >= terminal_cutoff
        )
        query = query.filter(or_(
            Ticket.extra_data["snowReconcile"]["lastCheckedAt"].as_string().is_(None),
            not_(terminal_recent),
        ))
        # 用 lastCheckedAt 的高精度 ISO 时间轮转；同一秒内批量处理多条也不能饿死后续工单。
        return query.order_by(
            Ticket.extra_data["snowReconcile"]["lastCheckedAt"].as_string().asc(), Ticket.ticket_id.asc()
        ).limit(limit).all()

    @classmethod
    def get_latest_for_update(cls, db: Session, ticket_id: int) -> Ticket | None:
        """刷新 identity map 并锁定最新实体，JSON patch 与状态历史在调用方短事务提交。"""
        return (
            db.query(Ticket)
            .filter(Ticket.ticket_id == ticket_id, Ticket.del_flag == "0")
            .populate_existing()
            .with_for_update()
            .first()
        )
