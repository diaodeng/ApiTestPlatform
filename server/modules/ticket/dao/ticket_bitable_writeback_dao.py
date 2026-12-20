"""飞书多维表格回写留痕 DAO，只承接工单 JSON 的锁定合并与持久化。"""

from dataclasses import dataclass

from sqlalchemy.orm import Session, load_only

from modules.ticket.entity.do.ticket_do import Ticket


@dataclass(frozen=True)
class BitableWritebackState:
    """一条已验证定位的回写状态。"""

    ticket_id: int
    expected_ticket_no: str
    state: dict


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


    @classmethod
    def save_states(cls, db: Session, states: list[BitableWritebackState]) -> None:
        """批量锁内合并定位状态，只有发生变化才提交，避免覆盖其它 JSON 域。"""
        if not states:
            return
        try:
            tickets = {
                ticket.ticket_id: ticket for ticket in (
                    db.query(Ticket)
                    .options(load_only(Ticket.ticket_id, Ticket.ticket_no, Ticket.extra_data))
                    .filter(Ticket.ticket_id.in_([item.ticket_id for item in states]), Ticket.del_flag == "0")
                    .order_by(Ticket.ticket_id)
                    .populate_existing()
                    .with_for_update()
                    .all()
                )
            }
            changed = False
            for item in states:
                ticket = tickets.get(item.ticket_id)
                if ticket is None or str(ticket.ticket_no) != item.expected_ticket_no:
                    continue
                extra = dict(ticket.extra_data) if isinstance(ticket.extra_data, dict) else {}
                current = extra.get("snow_bitable_writeback")
                current = current if isinstance(current, dict) else {}
                if all(key in current and current[key] == value for key, value in item.state.items()):
                    continue
                extra["snow_bitable_writeback"] = {**current, **item.state}
                ticket.extra_data = extra
                changed = True
            if changed:
                db.commit()
            else:
                db.rollback()
        except Exception:
            db.rollback()
            raise
