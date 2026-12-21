"""仅表格候选按原始编号排除已入库工单，避免绕过并发校验与轮转限制。"""

from sqlalchemy.orm import Session

from modules.ticket.entity.do.ticket_do import Ticket


def sheet_only_numbers(db: Session, numbers: frozenset[str]) -> list[str]:
    """分批检查当前有效工单，不读取正文。"""
    remaining = set(numbers)
    ordered = sorted(numbers)
    for start in range(0, len(ordered), 500):
        rows = (
            db.query(Ticket.ticket_no)
            .filter(Ticket.del_flag == "0", Ticket.ticket_no.in_(ordered[start : start + 500]))
            .all()
        )
        remaining.difference_update(row[0] for row in rows)
    return sorted(remaining)
