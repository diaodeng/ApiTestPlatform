"""飞书多维表格回写留痕 DAO，只承接工单 JSON 的锁定合并与持久化。"""

from sqlalchemy.orm import Session

from modules.ticket.entity.do.ticket_do import Ticket


class TicketBitableWritebackDao:
    """为回写留痕提供短事务行锁，避免并发覆盖工单其它 extra_data 域。"""

    @classmethod
    def save_state(
        cls,
        db: Session,
        *,
        ticket_id: int,
        state: dict,
        expected_ticket_no: str = "",
    ) -> Ticket | None:
        """锁定并重读最新工单，只合并 snow_bitable_writeback 子对象后提交。"""
        ticket = (
            db.query(Ticket)
            .filter(Ticket.ticket_id == ticket_id, Ticket.del_flag == "0")
            .populate_existing()
            .with_for_update()
            .first()
        )
        if ticket is None or (expected_ticket_no and str(ticket.ticket_no) != expected_ticket_no):
            db.rollback()
            return None
        extra = dict(ticket.extra_data) if isinstance(ticket.extra_data, dict) else {}
        current = extra.get("snow_bitable_writeback")
        current = dict(current) if isinstance(current, dict) else {}
        extra["snow_bitable_writeback"] = {**current, **state}
        ticket.extra_data = extra
        try:
            db.commit()
        except Exception:
            db.rollback()
            raise
        return ticket
