"""直连解决时间的双向补空及重开授权。"""

from dataclasses import dataclass
from datetime import datetime

from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_service_now_reconcile_dao import TicketServiceNowReconcileDao
from modules.ticket.entity.do.ticket_do import Ticket
from utils.log_util import logger


@dataclass(frozen=True)
class ResolutionLookup:
    """一次已验证的飞书定位，空行表示已确认目标不存在。"""

    ticket: Ticket
    mappings: list[dict]
    rows: list[dict]


class TicketResolutionService:
    """保留双方非空值，按外部事实处理缺失时间。"""

    @staticmethod
    def source_time(record: dict | None) -> datetime | None:
        """仅使用本次 SN 返回的显示时间，已关闭工单允许回退到关闭时间。"""
        if not isinstance(record, dict):
            return None
        state = record.get("state")
        if isinstance(state, dict):
            state = state.get("display_value")
        keys = ["resolved_at"]
        if str(state or "").strip().casefold().startswith("closed"):
            keys.append("closed_at")
        for key in keys:
            value = record.get(key)
            if isinstance(value, dict):
                value = value.get("display_value")
            if not value:
                continue
            try:
                parsed = datetime.fromisoformat(str(value).strip())
                return parsed.astimezone().replace(tzinfo=None) if parsed.tzinfo else parsed
            except ValueError:
                logger.warning(f"解决时间解析失败，忽略来源字段: key={key}")
        return None

    @staticmethod
    def clear_id(extra: dict) -> str:
        """仅允许未成功消费的真实重开事件撤回飞书时间。"""
        facts = extra.get("external_field_mapping") or {}
        token = facts.get("resolutionClearId")
        consumed = (extra.get("snow_bitable_writeback") or {}).get("resolutionClearId")
        return token if facts.get("handlingRequired") is True and token and token != consumed else ""

    @classmethod
    def needs_lookup(cls, facts: dict, extra: dict) -> bool:
        """解决时间待补或重开待撤回时，允许同快照再次定位飞书。"""
        return (facts.get("handlingRequired") is False and "resolutionCandidate" in facts) or bool(cls.clear_id(extra))

    @staticmethod
    def sheet_time(value: object) -> datetime | None:
        """飞书日期是毫秒时间戳，与写出时使用相同本地时区。"""
        try:
            if isinstance(value, (int, float)) and value >= 10_000_000_000:
                return datetime.fromtimestamp(value / 1000)
        except (OverflowError, OSError, ValueError):
            pass
        return None

    @classmethod
    def fill_missing(cls, db: Session, lookups: list[ResolutionLookup]) -> None:
        """批量锁内核验观察版本，仅填空；网络请求均在事务外执行。"""
        pending = {}
        for lookup in lookups:
            ticket = lookup.ticket
            facts = (ticket.extra_data or {}).get("external_field_mapping") or {}
            if ticket.resolved_at is not None or facts.get("handlingRequired") is not False:
                continue
            columns = {m["bitableField"] for m in lookup.mappings if m.get("ticketField") == "resolved_at"}
            if not columns:
                continue
            values = {
                cls.sheet_time(row[name]) for row in lookup.rows for name in columns
                if row.get(name) not in (None, "", [])
            }
            if None in values or len(values) > 1:
                logger.warning(f"解决时间补空跳过: id={ticket.ticket_id}, 飞书时间冲突或格式无效")
                continue
            source = "feishu" if values else "external"
            candidate = next(iter(values)) if values else facts.get("resolutionCandidate")
            if not candidate:
                logger.info(f"解决时间补空跳过: id={ticket.ticket_id}, 无可靠历史时间")
                continue
            when = datetime.fromisoformat(candidate) if isinstance(candidate, str) else candidate
            pending[ticket.ticket_id] = (ticket, ticket.ticket_no, facts, when, source)
        if not pending:
            return
        saved = []
        try:
            for latest in TicketServiceNowReconcileDao.get_latest_batch_for_update(db, list(pending)):
                snapshot, number, facts, when, source = pending[latest.ticket_id]
                current = (latest.extra_data or {}).get("external_field_mapping") or {}
                if latest.ticket_no != number or latest.resolved_at is not None or current != facts:
                    logger.info(f"解决时间补空跳过: id={latest.ticket_id}, 工单已变化")
                    continue
                latest.resolved_at = when
                saved.append((snapshot, number, when, source))
            db.commit()
        except Exception:
            db.rollback()
            raise
        for snapshot, number, when, source in saved:
            # 批量路径传入独立快照，普通路径可能是当前会话实体。
            if snapshot not in db:
                snapshot.resolved_at = when
            logger.info(f"解决时间补空成功: ticket={number}, source={source}, old=None, new={when}")
