"""Resolution SLA 刷新专用查询 DAO，不承接选择和 JSON 合并规则。"""

from sqlalchemy import or_
from sqlalchemy.orm import Session

from modules.ticket.entity.do.ticket_do import Ticket


class TicketServiceNowSlaDao:
    """批量关联 SN 当前候选与已有工单，以及短事务内锁定最新工单。"""

    @classmethod
    def list_matching_tickets(
        cls, db: Session, *, record_ids: list[str], ticket_nos: list[str]
    ) -> list[Ticket]:
        """同时查找来源 ID 与精确工单号，保留重复来源以便业务层识别冲突。"""
        if not record_ids and not ticket_nos:
            return []
        return (
            db.query(Ticket)
            .filter(
                Ticket.del_flag == "0",
                or_(
                    Ticket.ticket_no.in_(ticket_nos),
                    Ticket.extra_data["service_now_pull"]["recordId"].as_string().in_(record_ids),
                    (
                        Ticket.extra_data["external_sync"]["sourceSystem"].as_string() == "snow_pull"
                    ) & Ticket.extra_data["external_sync"]["sourceRecordId"].as_string().in_(record_ids),
                    (
                        Ticket.extra_data["external_sync"]["source"]["system"].as_string() == "snow_pull"
                    ) & Ticket.extra_data["external_sync"]["source"]["recordId"].as_string().in_(record_ids),
                ),
            )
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
