"""Resolution SLA 刷新专用查询 DAO，不承接选择和 JSON 合并规则。"""

from sqlalchemy import or_
from sqlalchemy.orm import Session, load_only

from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.util.ticket_service_now_sla_util import SlaTicketReference


class TicketServiceNowSlaDao:
    """批量关联 SN 当前候选与已有工单，以及短事务内锁定最新工单。"""

    @classmethod
    def list_matching_tickets(
        cls, db: Session, *, record_ids: list[str], ticket_nos: list[str]
    ) -> list[SlaTicketReference]:
        """按现有来源 ID 和精确编号查询，只投影身份和轮转字段，保留冲突候选。"""
        if not record_ids and not ticket_nos:
            return []
        extra = Ticket.extra_data
        table = extra["service_now_pull"]["table"].as_string()
        record_id = extra["service_now_pull"]["recordId"].as_string()
        system = extra["external_sync"]["sourceSystem"].as_string()
        legacy_id = extra["external_sync"]["sourceRecordId"].as_string()
        nested_system = extra["external_sync"]["source"]["system"].as_string()
        nested_id = extra["external_sync"]["source"]["recordId"].as_string()
        last_attempt = extra["service_now_sla"]["lastAttemptAt"].as_string()
        rows = db.query(
            Ticket.ticket_id, Ticket.ticket_no, table, record_id, system, legacy_id,
            nested_system, nested_id, last_attempt,
        ).filter(
            Ticket.del_flag == "0",
            or_(
                Ticket.ticket_no.in_(ticket_nos),
                record_id.in_(record_ids),
                (system == "snow_pull") & legacy_id.in_(record_ids),
                (nested_system == "snow_pull") & nested_id.in_(record_ids),
            ),
        ).all()
        return [
            SlaTicketReference(
                int(row[0]), str(row[1]), tuple(str(value or "") for value in row[2:8]), str(row[8] or ""),
            )
            for row in rows
        ]

    @classmethod
    def load_batch(cls, db: Session, ticket_ids: list[int], *, lock: bool) -> list[Ticket]:
        """按主键顺序批量读取最新扩展数据，真实写入才加行锁。"""
        if not ticket_ids:
            return []
        query = (
            db.query(Ticket)
            .options(load_only(Ticket.ticket_id, Ticket.ticket_no, Ticket.extra_data))
            .filter(Ticket.ticket_id.in_(ticket_ids), Ticket.del_flag == "0")
            .order_by(Ticket.ticket_id)
            .populate_existing()
        )
        if lock:
            query = query.with_for_update()
        return query.all()
