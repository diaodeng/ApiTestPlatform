"""Resolution SLA 刷新专用查询 DAO，不承接选择和 JSON 合并规则。"""

from sqlalchemy.orm import Session

from modules.ticket.entity.do.ticket_do import Ticket


class TicketServiceNowSlaDao:
    """查询已跟踪的 incident/sc_task，以及短事务内锁定最新工单。"""

    @classmethod
    def list_tracked_tickets(cls, db: Session, *, limit: int) -> list[Ticket]:
        """优先查询从未刷新或最早尝试的工单，避免 maxTickets 导致长期饥饿。"""
        return (
            db.query(Ticket)
            .filter(
                Ticket.del_flag == "0",
                Ticket.extra_data["service_now_pull"]["table"].as_string().in_(["incident", "sc_task"]),
                Ticket.extra_data["service_now_pull"]["recordId"].as_string().isnot(None),
            )
            .order_by(
                Ticket.extra_data["service_now_sla"]["lastAttemptAt"].as_string().asc(),
                Ticket.ticket_id.asc(),
            )
            .limit(limit)
            .all()
        )

    @classmethod
    def get_latest_for_update(cls, db: Session, ticket_id: int) -> Ticket | None:
        """行锁查询并刷新 ORM identity map，调用方只在本短事务内合并本域 JSON。"""
        return (
            db.query(Ticket)
            .filter(Ticket.ticket_id == ticket_id, Ticket.del_flag == "0")
            .populate_existing()
            .with_for_update()
            .first()
        )
