"""SG 存量核验与倒计时刷新使用的有界查询。"""

from sqlalchemy import func
from sqlalchemy.orm import Session

from modules.ticket.entity.do.ticket_do import Ticket


class TicketSgTrackingDao:
    """按最早核验或刷新时间轮转，避免长期只处理首批。"""

    @staticmethod
    def candidates(
        db: Session, *, terminal: list[str], limit: int, clock: bool = False, seen: set[str] | None = None,
    ) -> list[Ticket]:
        """仅查询 SG 来源、未转出、内部非终态的未删除记录。"""
        fields = Ticket.extra_data["external_field_mapping"]
        query = db.query(Ticket).filter(
            Ticket.del_flag == "0",
            Ticket.extra_data["external_sync"]["sourceSystem"].as_string() == "sg_pull",
            Ticket.status.notin_(terminal),
            func.coalesce(fields["customerExternalStatus"].as_string(), "") != "transfered",
        )
        if seen:
            query = query.filter(Ticket.ticket_no.notin_(seen))
        if clock:
            query = query.filter(fields["slaDueAt"].as_string().isnot(None))
            last = fields["slaFetchedAt"].as_string()
        else:
            query = query.filter(Ticket.extra_data["sg_otrs_pull"]["recordId"].as_string().isnot(None))
            last = Ticket.extra_data["sgReconcile"]["checkedAt"].as_string()
        return query.order_by(func.coalesce(last, ""), Ticket.ticket_id).limit(limit).all()
