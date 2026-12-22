"""SG 存量核验与倒计时刷新使用的有界查询。"""

from dataclasses import dataclass
from datetime import datetime, timedelta

from sqlalchemy import String, cast, func, literal, or_
from sqlalchemy.orm import Session

from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.util.ticket_reconcile_number_util import base_number, valid_number


@dataclass(frozen=True)
class SgCandidate:
    """SG 状态核验的轻量来源和版本快照。"""

    ticket_id: int
    number: str
    record_id: str
    revision: int | None
    source: str = "sg_pull"
    previously_visible: bool = False
    queue: str = ""


class TicketSgTrackingDao:
    """按最早核验或刷新时间轮转，避免长期只处理首批。"""

    @staticmethod
    def _queue_not_excluded(fields, search_queues: list[str] | None):
        """
        构造队列白名单过滤条件（数据来源前提，白名单外旧单一律排除）。

        实现过程：白名单为空返回 True（不过滤，行为不变）；非空时按库内
        队列快照（external_field_mapping.ticketModle，即 OTRS Queue 的映射值）
        精确匹配白名单，快照为空的老单保守放行（防止误杀历史单，首轮 CSV
        命中后快照补齐队列值自然归位）。

        :param fields: extra_data.external_field_mapping 的 JSON 列引用。
        :param search_queues: 队列白名单（空列表/None=不过滤）。
        :return: SQLAlchemy 布尔条件。
        """
        if not search_queues:
            return literal(True)
        queue_value = func.coalesce(fields["ticketModle"].as_string(), "")
        return queue_value.in_(list(search_queues)) | (queue_value == "")

    @staticmethod
    def candidates(
        db: Session,
        *,
        terminal: list[str],
        limit: int,
        clock: bool = False,
        seen: set[str] | None = None,
        include_observed_legacy: bool = False,
        search_queues: list[str] | None = None,
    ) -> list[Ticket]:
        """优先取需要处理的 SG 工单，尚无明确判定时兼容旧内部状态。"""
        fields = Ticket.extra_data["external_field_mapping"]
        required = func.coalesce(func.lower(cast(fields["handlingRequired"].as_string(), String)), "")
        source = Ticket.extra_data["external_sync"]["sourceSystem"].as_string()
        direct = source == "sg_pull"
        legacy = (source == "feishu_bitable_pull") & (
            func.lower(cast(Ticket.extra_data["sgReconcile"]["lastProbeFound"].as_string(), String)).in_(["true", "1"])
        )
        queue_filter = TicketSgTrackingDao._queue_not_excluded(fields, search_queues)
        query = db.query(Ticket).filter(
            Ticket.del_flag == "0",
            or_(*(Ticket.ticket_no.like(f"{digit}%") for digit in "0123456789")),
            (direct | legacy) if include_observed_legacy and not clock else direct,
            required.in_(["true", "1"]) | (required.in_(["", "null"]) & Ticket.status.notin_(terminal)),
            func.coalesce(fields["customerExternalStatus"].as_string(), "") != "transfered",
            queue_filter,
        )
        if seen:
            query = query.filter(Ticket.ticket_no.notin_(seen))
        if clock:
            query = query.filter(fields["slaDueAt"].as_string().isnot(None))
            last = fields["slaFetchedAt"].as_string()
        else:
            has_id = Ticket.extra_data["sg_otrs_pull"]["recordId"].as_string().isnot(None)
            query = query.filter((direct & has_id) | legacy if include_observed_legacy else has_id)
            last = Ticket.extra_data["sgReconcile"]["checkedAt"].as_string()
        return query.order_by(func.coalesce(last, ""), Ticket.ticket_id).limit(limit).all()

    @staticmethod
    def external_candidates(
        db: Session,
        visible: dict[str, str],
        sheet: frozenset[str],
        terminal: frozenset[str],
        limit: int,
        search_queues: list[str] | None = None,
    ) -> list[SgCandidate]:
        """按外部客户状态取并集，表格在办、外部回流、未知及补偿单均按上次核验时间轮转。"""
        focused = {base_number(n) for n in sheet}
        excluded_queues = {str(q).strip() for q in (search_queues or []) if str(q).strip()}
        rows = db.query(
            Ticket.ticket_id,
            Ticket.ticket_no,
            Ticket.extra_data["external_sync"],
            Ticket.extra_data["external_field_mapping"]["customerExternalStatus"].as_string(),
            Ticket.extra_data["external_field_mapping"]["ticketModle"].as_string(),
            Ticket.extra_data["sg_otrs_pull"]["recordId"].as_string(),
            Ticket.extra_data["sgReconcile"],
        ).filter(Ticket.del_flag == "0", or_(*(Ticket.ticket_no.like(f"{d}%") for d in "0123456789")))
        ranked = []
        for tid, number, meta, customer, queue, record_id, audit in rows.yield_per(256):
            source = (meta or {}).get("sourceSystem")
            if source not in {"sg_pull", "feishu_bitable_pull"} or not valid_number(number, True):
                continue
            # 队列白名单前提：白名单外队列（快照非空才判，空快照保守放行）的旧单不进候选
            if excluded_queues and str(queue or "").strip() and str(queue).strip() not in excluded_queues:
                continue
            audit = audit or {}
            local = str(customer or "").strip().casefold()
            remote = visible.get(number) or visible.get(base_number(number))
            if (
                local in terminal
                and base_number(number) not in focused
                and not audit.get("writebackPending")
                and (not remote or remote.casefold() == local)
            ):
                continue
            item = SgCandidate(
                tid, number, str(record_id or ""), meta.get("revision"), source,
                audit.get("lastProbeFound") is True, str(queue or "").strip(),
            )
            ranked.append((str(audit.get("checkedAt") or ""), tid, item))
        ranked.sort()
        return [item for _, _, item in ranked[:limit]]

    @staticmethod
    def visible_candidates(
        db: Session,
        *,
        visible_states: dict[str, str],
        required_states: list[str],
        terminal: list[str],
        limit: int,
        search_queues: list[str] | None = None,
    ) -> list[SgCandidate]:
        """按 CSV 已确认可见的工单号索引分批读取历史及直连单，优先待办/差异。"""
        if limit <= 0:
            return []
        excluded_queues = {str(q).strip() for q in (search_queues or []) if str(q).strip()}
        numbers = list(visible_states)
        required = {value.casefold() for value in required_states}
        checked_cutoff = (datetime.now() - timedelta(hours=24)).isoformat()
        active, historical = [], []
        for offset in range(0, len(numbers), 128):
            rows = (
                db.query(
                    Ticket.ticket_id,
                    Ticket.ticket_no,
                    Ticket.status,
                    Ticket.extra_data["external_sync"],
                    Ticket.extra_data["external_field_mapping"],
                    Ticket.extra_data["sg_otrs_pull"],
                    Ticket.extra_data["sgReconcile"],
                    Ticket.extra_data["snow_bitable_writeback"],
                )
                .filter(Ticket.del_flag == "0", Ticket.ticket_no.in_(numbers[offset : offset + 128]))
                .all()
            )
            for ticket_id, number, status, source_meta, facts, sg_meta, audit, writeback in rows:
                source = (source_meta or {}).get("sourceSystem")
                if source not in {"sg_pull", "feishu_bitable_pull"}:
                    continue
                # 队列白名单前提：白名单外队列（快照非空才判，空快照保守放行）的旧单不进候选
                if excluded_queues:
                    queue = str((facts or {}).get("ticketModle") or "").strip()
                    if queue and queue not in excluded_queues:
                        continue
                facts, audit = facts or {}, audit or {}
                state = visible_states.get(number, "").strip()
                if not state:
                    continue
                customer = str(facts.get("customerExternalStatus") or facts.get("ticketStatus") or "")
                mismatch = state.casefold() != customer.casefold()
                is_active = (
                    state.casefold() in required
                    or customer.casefold() in required
                    or (not required and (facts.get("handlingRequired") is True or status not in terminal))
                )
                checked = str(audit.get("checkedAt") or "")
                # 首轮兼容旧通用回写失败留痕，优先补偿遗留差异。
                pending = bool(audit.get("writebackPending")) or (
                    not checked and str((writeback or {}).get("reason") or "").startswith("writeback_failed")
                )
                if not is_active and not mismatch and not pending and checked and checked >= checked_cutoff:
                    continue
                candidate = SgCandidate(
                    ticket_id,
                    number,
                    str((sg_meta or {}).get("recordId") or ""),
                    (source_meta or {}).get("revision"),
                    source,
                    queue=str((facts or {}).get("ticketModle") or "").strip(),
                )
                # 待办及失败补偿优先，同时留历史终态差异的轮转份额。
                rank = (checked, not (mismatch or pending), ticket_id)
                (active if is_active or pending else historical).append((rank, candidate))
        active.sort(key=lambda row: row[0])
        historical.sort(key=lambda row: row[0])
        quota = min(len(historical), max(1, limit // 5)) if limit > 1 else int(not active)
        active_count = min(len(active), limit - quota)
        historical_count = min(len(historical), limit - active_count)
        active_count = min(len(active), limit - historical_count)
        return [row[1] for row in active[:active_count] + historical[:historical_count]]

    @staticmethod
    def lock_candidates(db: Session, ticket_ids: list[int]) -> list[Ticket]:
        """按主键顺序锁定状态核验批次，一次查询加载待更新实体。"""
        if not ticket_ids:
            return []
        return (
            db.query(Ticket)
            .filter(Ticket.del_flag == "0", Ticket.ticket_id.in_(ticket_ids))
            .order_by(Ticket.ticket_id)
            .populate_existing()
            .with_for_update()
            .all()
        )
