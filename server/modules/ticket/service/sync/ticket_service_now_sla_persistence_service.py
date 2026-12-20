"""SLA 批次短事务，负责成功结果与失败留痕的锁内合并。"""

from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_service_now_sla_dao import TicketServiceNowSlaDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.util.ticket_external_sla_util import sla_fields
from modules.ticket.util.ticket_service_now_sla_util import (
    ResolutionSla,
    SlaRefreshCandidate,
    TrackedSlaTicket,
    business_time_left_to_seconds,
    compute_sla_due_at,
    validate_sla_identity,
)
from utils.log_util import logger


@dataclass(frozen=True)
class SlaRefreshFailure:
    """失败阶段和工单身份，供统一计数与失败留痕。"""

    candidate: SlaRefreshCandidate
    error: str
    phase: str


class TicketServiceNowSlaPersistenceService:
    """每批一次锁定查询与事务提交；不在持锁期间访问远端。"""

    @staticmethod
    def _latest_extra(candidate: SlaRefreshCandidate, ticket: Ticket | None) -> dict[str, Any]:
        """在最新行检查候选来源，仅对身份仍一致的工单合并 JSON。"""
        if ticket is None:
            raise LookupError("跟踪工单已不存在")
        extra = dict(ticket.extra_data) if isinstance(ticket.extra_data, dict) else {}
        validate_sla_identity(candidate, str(ticket.ticket_no), extra)
        return extra

    @classmethod
    def refresh_batch(
        cls, db: Session, candidates: list[SlaRefreshCandidate],
        selected: dict[str, ResolutionSla | None], *, dry_run: bool,
    ) -> tuple[list[TrackedSlaTicket], list[SlaRefreshFailure]]:
        """单条来源变化/解析失败隔离；批量事务失败时整批成功项回滚，不进入回写。"""
        refreshed: list[TrackedSlaTicket] = []
        failures: list[SlaRefreshFailure] = []
        try:
            latest = {
                ticket.ticket_id: ticket for ticket in TicketServiceNowSlaDao.load_batch(
                    db, [item.ticket_id for item in candidates], lock=not dry_run,
                )
            }
            for candidate in candidates:
                try:
                    ticket = latest.get(candidate.ticket_id)
                    extra = cls._latest_extra(candidate, ticket)
                    extra = cls._merge_result(extra, selected[candidate.sys_id])
                except Exception as exc:
                    failures.append(SlaRefreshFailure(candidate, str(exc), "ticket_refresh_failed"))
                    continue
                if not dry_run:
                    ticket.extra_data = extra
                refreshed.append(TrackedSlaTicket(
                    candidate.ticket_id, candidate.ticket_no, candidate.table, candidate.sys_id, extra,
                ))
            if refreshed and not dry_run:
                # ORM flush 对相同更新列使用 executemany，整批只提交一次。
                db.commit()
            else:
                db.rollback()
        except Exception as exc:
            db.rollback()
            failed_ids = {item.candidate.ticket_id for item in failures}
            failures.extend(
                SlaRefreshFailure(candidate, str(exc), "ticket_refresh_batch_failed")
                for candidate in candidates if candidate.ticket_id not in failed_ids
            )
            refreshed.clear()
        return refreshed, failures

    @staticmethod
    def _merge_result(extra: dict[str, Any], sla: ResolutionSla | None) -> dict[str, Any]:
        """复用现有 SLA 展示、剩余秒、截止时刻、采集时间的全部计算口径。"""
        current = extra.get("service_now_sla") if isinstance(extra.get("service_now_sla"), dict) else {}
        refreshed_at = datetime.now().isoformat(timespec="microseconds")
        extra["service_now_sla"] = {
            **current,
            "businessTimeLeft": sla.business_time_left if sla else None,
            "slaId": sla.sys_id if sla else None,
            "slaName": sla.name if sla else None,
            "active": sla.active if sla else None,
            "stage": sla.stage if sla else None,
            "startTime": sla.start_time if sla else None,
            "updatedTime": sla.updated_time if sla else None,
            "refreshedAt": refreshed_at,
            "lastAttemptAt": refreshed_at,
            "status": "matched" if sla else "no_sla",
            "error": None,
        }
        mapping = extra.get("external_field_mapping") if isinstance(extra.get("external_field_mapping"), dict) else {}
        # slaDueAt=SLA 截止时刻近似推算（task_sla.sys_updated_on + business_time_left）；
        # 工作时间和自然时间口径不同，估算值不能作为是否超期的依据。
        # business_time_left=0 的单（超期/到期）推算值=sys_updated_on 本身，语义为"最迟该时刻解决"。
        sla_due_at = compute_sla_due_at(sla.updated_time, sla.business_time_left) if sla else None
        # resolutionSlaRemainingSeconds=business 倒计时秒数（SN 口径：business 时间按工作日历计，
        # 超期恒为 0 无负数——SN 侧与 SG 的负数剩余秒不同源，字段说明已标注）；解析失败留空不猜。
        sla_remaining_seconds = (
            business_time_left_to_seconds(sla.business_time_left) if sla and sla.business_time_left else None
        )
        # Table API 的 sys_updated_on 原始时间为 UTC；工作时间推算只作为估算值。
        due = datetime.fromisoformat(sla_due_at).replace(tzinfo=timezone.utc) if sla_due_at else None
        extra["external_field_mapping"] = {
            **mapping,
            **sla_fields(
                due=due, seconds=sla_remaining_seconds, fetched=datetime.now(timezone.utc),
                raw=sla.business_time_left if sla else "", name=sla.name if sla else "", business=True,
                overdue=sla.breached if sla else None,
            ),
            "resolutionBusinessTimeLeft": sla.business_time_left if sla else None,
            "resolutionSlaFetchedAt": refreshed_at,
            "resolutionSlaDueAt": sla_due_at,
            "resolutionSlaRemainingSeconds": sla_remaining_seconds,
        }
        return extra

    @classmethod
    def save_failures(cls, db: Session, failures: list[SlaRefreshFailure]) -> None:
        """失败批量写入尝试时间及错误，原成功值和其他 JSON 域保留。"""
        if not failures:
            return
        try:
            latest = {
                ticket.ticket_id: ticket for ticket in TicketServiceNowSlaDao.load_batch(
                    db, list({item.candidate.ticket_id for item in failures}), lock=True,
                )
            }
            changed = False
            for failure in failures:
                candidate = failure.candidate
                ticket = latest.get(candidate.ticket_id)
                try:
                    extra = cls._latest_extra(candidate, ticket)
                except (LookupError, ValueError, AttributeError, TypeError) as exc:
                    logger.warning(f"SN SLA 失败留痕跳过: ticket_no={candidate.ticket_no}, error={exc}")
                    continue
                current = extra.get("service_now_sla")
                current = current if isinstance(current, dict) else {}
                extra["service_now_sla"] = {
                    **current,
                    "lastAttemptAt": datetime.now().isoformat(timespec="microseconds"),
                    "error": failure.error[:500],
                    "errorPhase": failure.phase,
                }
                ticket.extra_data = extra
                changed = True
            if changed:
                db.commit()
            else:
                db.rollback()
        except Exception as exc:
            db.rollback()
            logger.warning(f"SN SLA 批量失败留痕未保存: count={len(failures)}, error={exc}")
