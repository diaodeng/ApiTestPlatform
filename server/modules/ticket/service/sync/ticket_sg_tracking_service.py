"""SG 存量可见性核验和本地 SLA 时钟，不重新派单或抓取正文。"""

from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.dao.ticket_sg_tracking_dao import TicketSgTrackingDao
from modules.ticket.service.sync.ticket_status_transition_service import TicketStatusTransitionService
from modules.ticket.service.sync.ticket_pull_snapshot_service import TicketPullSnapshotService
from modules.ticket.service.sync.ticket_sg_otrs_detail_service import TicketSgOtrsDetailService
from modules.ticket.service.sync.ticket_sg_otrs_open_pull_service import TicketSgOtrsOpenPullService
from modules.ticket.service.sync.ticket_sg_otrs_session_service import TicketSgOtrsSessionService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.util.ticket_external_sla_util import sla_fields
from utils.log_util import logger


@dataclass(frozen=True)
class SgCandidate:
    """释放读事务后仍可用于核验的最小快照。"""

    ticket_id: int
    number: str
    record_id: str
    revision: int | None


class TicketSgTrackingService:
    """定量轮转已跟踪工单，列表截断、登录异常均不作为转出证据。"""

    @classmethod
    def run(cls, db: Session, *, pull: dict, config: dict, cookie: str, seen: set[str]) -> dict:
        """核验不在本轮结果中的存量单；时钟独立于远端更新窗口。"""
        terminal = TicketSyncConfigService.default_resolved_statuses() + ["transfered"]
        limit = pull.get("reconcileLimit") or 50
        stats = {"checked": 0, "missing": 0, "failed": 0, "refreshed": 0}
        if pull.get("reconcileEnabled"):
            rows = TicketSgTrackingDao.candidates(db, terminal=terminal, limit=limit, seen=seen)
            candidates = [
                SgCandidate(
                    t.ticket_id,
                    t.ticket_no,
                    str(t.extra_data["sg_otrs_pull"]["recordId"]),
                    t.extra_data["external_sync"].get("revision"),
                )
                for t in rows
                if (t.extra_data.get("sg_otrs_pull") or {}).get("recordId")
            ]
            db.rollback()
            with TicketSgOtrsSessionService.build_http_client(timeout_sec=int(pull["timeoutSec"])) as client:
                for item in candidates:
                    state, error = None, ""
                    try:
                        if item.number not in seen:
                            visible = TicketSgOtrsOpenPullService.visible_by_number(
                                client,
                                cookie,
                                pull["host"],
                                item.number,
                            )
                            state = (
                                TicketSgOtrsDetailService.read_state(
                                    client,
                                    cookie,
                                    pull["host"],
                                    item.record_id,
                                    item.number,
                                )
                                if visible
                                else "transfered"
                            )
                            stats["checked"] += 1
                            stats["missing"] += int(not visible)
                            if not visible:
                                logger.info(f"SG 按号核验不可见: id={item.ticket_id}, dryRun={pull.get('dryRun')}")
                    except Exception as exc:
                        error = type(exc).__name__
                        stats["failed"] += 1
                        logger.warning(f"SG 核验未知，保留上次结果: id={item.ticket_id}, error={error}")
                    if not pull.get("dryRun", True):
                        try:
                            cls._persist(db, item, state, error, pull, config, terminal)
                        except Exception:
                            db.rollback()
                            stats["failed"] += 1
                            logger.exception(f"SG 存量核验保存失败: id={item.ticket_id}")
        if not pull.get("dryRun", True):
            ids = [
                t.ticket_id for t in TicketSgTrackingDao.candidates(
                    db, terminal=terminal, limit=limit, clock=True, seen=seen,
                )
            ]
            db.rollback()
            for ticket_id in ids:
                try:
                    stats["refreshed"] += int(cls._tick(db, ticket_id, pull, terminal))
                except Exception:
                    db.rollback()
                    stats["failed"] += 1
                    logger.exception(f"SG 倒计时刷新失败: id={ticket_id}")
        logger.info(f"SG 存量检查: enabled={pull.get('reconcileEnabled')}, dryRun={pull.get('dryRun')}, {stats}")
        return stats

    @staticmethod
    def _persist(
        db: Session, item: SgCandidate, state: str | None, error: str, pull: dict, config: dict, terminal: list[str]
    ) -> None:
        """锁内重验来源、版本与状态，未知或本轮已见只推进轮转时间。"""
        ticket = TicketDao.get_ticket_for_update_sync(db, item.ticket_id)
        extra = dict(getattr(ticket, "extra_data", None) or {})
        source = extra.get("external_sync") or {}
        mapping = dict(extra.get("external_field_mapping") or {})
        if (
            not ticket
            or mapping.get("handlingRequired") is False
            or (mapping.get("handlingRequired") is None and ticket.status in terminal)
            or ticket.ticket_no != item.number
            or source.get("sourceSystem") != "sg_pull"
            or source.get("revision") != item.revision
            or mapping.get("customerExternalStatus") == "transfered"
        ):
            db.rollback()
            return
        now = datetime.now()
        extra["sgReconcile"] = {"checkedAt": now.isoformat(timespec="microseconds"), "error": error}
        updates = {"extra_data": extra}
        previous = dict(mapping)
        if state:
            missing = state == "transfered"
            if not missing:
                mapping["ticketStatus"] = state
            mapping["customerExternalStatus"] = state
            extra["external_field_mapping"] = mapping
            TicketStatusTransitionService.observe(
                db, ticket, updates, {**config, "sgPull": pull}, "sg_pull", now, missing=missing,
            )
        TicketDao.update_ticket_sync(db, item.ticket_id, updates)
        db.commit()
        if mapping != previous or "resolved_at" in updates or "status" in updates:
            TicketPullSnapshotService.write_fields(db, ticket, "sg_pull", TicketPullSnapshotService.STATE_FIELDS, pull)
            db.rollback()

    @staticmethod
    def _tick(db: Session, ticket_id: int, pull: dict, terminal: list[str]) -> bool:
        """以已知绝对期限计算自然秒数，不依赖本轮是否拉到工单。"""
        ticket = TicketDao.get_ticket_for_update_sync(db, ticket_id)
        extra = dict(getattr(ticket, "extra_data", None) or {})
        mapping = dict(extra.get("external_field_mapping") or {})
        if (
            not ticket
            or mapping.get("handlingRequired") is False
            or (mapping.get("handlingRequired") is None and ticket.status in terminal)
            or not mapping.get("slaDueAt")
            or (extra.get("external_sync") or {}).get("sourceSystem") != "sg_pull"
            or mapping.get("customerExternalStatus") == "transfered"
        ):
            db.rollback()
            return False
        now = datetime.now(timezone.utc)
        due = datetime.fromisoformat(mapping["slaDueAt"])
        seconds = int((due - now).total_seconds())
        if seconds == mapping.get("slaRemainingSeconds"):
            db.rollback()
            return False
        mapping.update(
            sla_fields(
                due=due,
                seconds=seconds,
                fetched=now,
                name=mapping.get("slaName") or "",
                raw=mapping.get("slaRawText") or "",
                business=False,
            )
        )
        extra["external_field_mapping"] = mapping
        TicketDao.update_ticket_sync(db, ticket_id, {"extra_data": extra})
        db.commit()
        TicketPullSnapshotService.write_fields(db, ticket, "sg_pull", TicketPullSnapshotService.CLOCK_FIELDS, pull)
        db.rollback()
        return True
