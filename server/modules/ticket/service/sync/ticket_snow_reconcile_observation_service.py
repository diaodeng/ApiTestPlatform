"""SN 存量工单外部状态观察的批次事务服务。"""

import asyncio
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_service_now_reconcile_dao import SnowReconcileCandidate, TicketServiceNowReconcileDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.service.sync.ticket_customer_status_writeback_service import (
    CustomerStatusWritebackResult,
    TicketCustomerStatusWritebackService,
)
from modules.ticket.service.sync.ticket_external_facts_service import TicketExternalFactsService
from modules.ticket.service.sync.ticket_pull_snapshot_service import TicketPullSnapshotService
from modules.ticket.service.sync.ticket_status_transition_service import TicketStatusTransitionService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.util.ticket_external_sla_util import ticket_type_fields
from utils.log_util import logger


@dataclass(frozen=True)
class SnowObservation:
    """提交后的独立回写快照及本次观察结果。"""

    ticket: Ticket
    transferred: bool
    internal_changed: bool
    resolved_changed: bool


class TicketSnowReconcileObservationService:
    """一次锁定小批工单并在原事务维护事实、内部状态事件及核验留痕。"""

    @classmethod
    def apply_batch(
        cls,
        db: Session,
        *,
        candidates: list[SnowReconcileCandidate],
        records: dict[str, dict[str, Any]],
        table: str,
        config: dict[str, Any],
        force: bool = False,
    ) -> list[SnowObservation]:
        """先前的网络观察不得覆盖已经被主拉取更新的工单版本。"""
        locked = {
            t.ticket_id: t
            for t in TicketServiceNowReconcileDao.get_latest_batch_for_update(
                db,
                [c.ticket_id for c in candidates],
            )
        }
        now = datetime.now()
        result = []
        for candidate in candidates:
            ticket = locked.get(candidate.ticket_id)
            if ticket is None or ticket.ticket_no != candidate.ticket_no:
                continue
            extra = ticket.extra_data or {}
            revision = (extra.get("external_sync") or {}).get("revision")
            checked = str((extra.get("snowReconcile") or {}).get("lastCheckedAt") or "")
            if str(revision or "") != str(candidate.revision or "") or checked != candidate.checked_at:
                logger.info(f"SN对账跳过已被并发更新的快照: ticket={candidate.ticket_no}")
                continue
            result.append(
                cls.observe_ticket(
                    db,
                    ticket=ticket,
                    record=records.get(candidate.ticket_no),
                    table=table,
                    config=config,
                    now=now,
                    legacy=not candidate.tracked,
                    force=force,
                )
            )
        # ORM 工作单元批量 flush 并一次提交。任何异常由调用方回滚整批。
        db.commit()
        return result

    @classmethod
    def observe_ticket(
        cls,
        db: Session,
        *,
        ticket: Ticket,
        record: dict[str, Any] | None,
        table: str,
        config: dict[str, Any],
        now: datetime,
        legacy: bool,
        force: bool = False,
    ) -> SnowObservation:
        """只合并本次明确的外部事实；不修改来源归属、正文、人员及主拉取快照哈希。"""
        extra = dict(ticket.extra_data or {})
        previous = dict(extra.get("external_field_mapping") or {})
        mapping = dict(previous)
        audit = dict(extra.get("snowReconcile") or {})
        pull = config.get("snowPull") or {}
        reconcile = pull.get("reconcile") or {}
        old_status, old_resolved = ticket.status, ticket.resolved_at
        transferred = False
        # 直接来源工单已终结或已确认转出后不可见时只留核验记录。
        terminal = set(TicketSyncConfigService.default_resolved_statuses()) | set(
            reconcile.get("terminalStatuses") or []
        )
        missing_terminal = (
            record is None
            and not legacy
            and (
                previous.get("handlingRequired") is False
                or (previous.get("handlingRequired") is None and ticket.status in terminal | {"transfered"})
                or previous.get("customerExternalStatus") == "transfered"
            )
        )
        if record is not None:
            mapping.update({"snowTable": table, **ticket_type_fields(table)})
            if record.get("sys_id"):
                mapping["snowRecordId"] = TicketExternalFactsService.text(record["sys_id"])
            for source, target in (
                ("state", "ticketStatus"),
                ("assignment_group", "externalAssignmentGroup"),
                ("assigned_to", "externalAssignedTo"),
            ):
                if source in record:
                    mapping[target] = TicketExternalFactsService.text(record[source])
            raw_state = record.get("state")
            if raw_state is not None:
                mapping["externalStateCode"] = (
                    str(raw_state.get("value") or "").strip() if isinstance(raw_state, dict) else str(raw_state)
                )
            mapping["externalGroupInScope"] = record.get("externalGroupInScope")
            returned = audit.get("lastProbeFound") is False
            mapping = TicketExternalFactsService.refresh_customer_status(mapping, {} if returned else previous)
        elif not legacy and not missing_terminal:
            mapping["customerExternalStatus"] = "transfered"
            mapping["externalGroupInScope"] = None
            transferred = True
        elif legacy:
            # 旧来源不可见保持原始外部事实，延续配置化历史兜底状态策略。
            if "ticketStatus" in mapping and "customerExternalStatus" not in mapping:
                mapping["customerExternalStatus"] = previous["ticketStatus"]
        if mapping:
            extra["external_field_mapping"] = mapping
        audit.update(
            lastCheckedAt=now.isoformat(timespec="microseconds"), lastProbeFound=record is not None, lastError=""
        )
        if record is not None and "state" in record:
            audit["lastSnState"] = TicketExternalFactsService.text(record["state"])
        wb = pull.get("bitableWriteback") or {}
        if (
            wb.get("enabled")
            and not wb.get("dryRun", True)
            and TicketCustomerStatusWritebackService.customer_mapping(pull)
            and mapping.get("customerExternalStatus") != previous.get("customerExternalStatus")
        ):
            audit["writebackPending"] = True
        extra["snowReconcile"] = audit
        updates = {"extra_data": extra}
        if not missing_terminal:
            TicketStatusTransitionService.observe(
                db,
                ticket,
                updates,
                config,
                "snow_pull",
                now,
                missing=record is None,
                force=force,
                legacy=legacy,
            )
        # 锁内 ORM 状态更新由工作单元合并提交，不执行逐票 UPDATE/commit。
        for field, value in updates.items():
            setattr(ticket, field, value)
        snapshot = Ticket(**{column.name: getattr(ticket, column.name) for column in Ticket.__table__.columns})
        return SnowObservation(snapshot, transferred, ticket.status != old_status, ticket.resolved_at != old_resolved)

    @classmethod
    def writeback_observations(
        cls,
        db: Session,
        observations: list[SnowObservation],
        config: dict[str, Any],
    ) -> dict[int, CustomerStatusWritebackResult]:
        """事务提交后独立核验客户列，并按真实变化处理其它状态字段。"""
        results = asyncio.run(
            TicketCustomerStatusWritebackService.write_batch_async(
                config=config,
                tickets=[item.ticket for item in observations],
                scene="snow_pull",
            )
        )
        cls.finish_writeback(db, observations, results)
        for item in observations:
            fields = frozenset(
                key
                for key, changed in (("status", item.internal_changed), ("resolved_at", item.resolved_changed))
                if changed
            )
            if fields:
                TicketPullSnapshotService.write_fields(
                    db, item.ticket, "snow_pull", fields, config.get("snowPull") or {}
                )
        db.rollback()
        return results

    @classmethod
    def finish_writeback(
        cls,
        db: Session,
        observations: list[SnowObservation],
        results: dict[int, CustomerStatusWritebackResult],
    ) -> None:
        """批量记录待补偿状态；只更新仍属于本次观察的审计，避免覆盖并发更新。"""
        snapshots = {
            item.ticket.ticket_id: item.ticket
            for item in observations
            if item.ticket.ticket_id in results
            and (
                results[item.ticket.ticket_id].failed
                or (item.ticket.extra_data.get("snowReconcile") or {}).get("writebackPending")
            )
        }
        if not snapshots:
            return
        try:
            for ticket in TicketServiceNowReconcileDao.get_latest_batch_for_update(db, list(snapshots)):
                snapshot = snapshots[ticket.ticket_id]
                extra = dict(ticket.extra_data or {})
                audit = dict(extra.get("snowReconcile") or {})
                old_audit = snapshot.extra_data.get("snowReconcile") or {}
                fields = extra.get("external_field_mapping") or {}
                old_fields = snapshot.extra_data.get("external_field_mapping") or {}
                if audit.get("lastCheckedAt") != old_audit.get("lastCheckedAt") or fields.get(
                    "customerExternalStatus"
                ) != old_fields.get("customerExternalStatus"):
                    continue
                result = results[ticket.ticket_id]
                audit["writebackPending"] = result.failed or result.reason == "dry_run"
                audit["writebackReason"] = result.reason
                extra["snowReconcile"] = audit
                ticket.extra_data = extra
            db.commit()
        except Exception:
            db.rollback()
            raise
