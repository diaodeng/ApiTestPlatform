"""ServiceNow 接单回写恢复候选查询 DAO。"""

from sqlalchemy.orm import Session

from modules.ticket.entity.do.ticket_do import Ticket


class TicketServiceNowAckWriteDao:
    """只负责查询带有受控接单恢复标记的工单。"""

    @classmethod
    def lock_ticket(cls, db: Session, ticket_id: int) -> Ticket | None:
        """持行锁重新加载最新工单 JSON，调用方在短事务内合并本域字段。"""
        return (
            db.query(Ticket)
            .filter(Ticket.ticket_id == ticket_id, Ticket.del_flag == "0")
            .populate_existing()
            .with_for_update()
            .one_or_none()
        )

    @classmethod
    def list_recovery_candidates(
        cls,
        db: Session,
        *,
        instance_url: str,
        table: str,
        due_at: str,
        max_attempts: int,
        exclude_ids: list[int],
        limit: int,
    ) -> list[Ticket]:
        """只查询本实例、本表、已到期且未耗尽次数的首次意图，排除本轮新单。"""
        meta = Ticket.extra_data["service_now_pull"]
        return (
            db.query(Ticket)
            .filter(
                Ticket.del_flag == "0",
                meta["ackState"].as_string() == "pending",
                meta["ackIntentVersion"].as_integer() == 1,
                meta["ackInstanceUrl"].as_string() == instance_url,
                meta["ackTable"].as_string() == table,
                meta["ackNextAttemptAt"].as_string() <= due_at,
                meta["ackAttempts"].as_integer() < max_attempts,
                Ticket.ticket_id.not_in(exclude_ids),
            )
            .order_by(meta["ackNextAttemptAt"].as_string().asc(), Ticket.ticket_id.asc())
            .limit(max(1, min(int(limit), 200)))
            .all()
        )
