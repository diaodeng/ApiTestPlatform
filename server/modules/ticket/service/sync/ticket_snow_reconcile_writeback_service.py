"""SN 对账变更的研发状态及解决时间批量回写。"""

from collections import Counter
from dataclasses import dataclass
from time import perf_counter
from typing import Any

from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_bitable_writeback_dao import BitableWritebackState, TicketBitableWritebackDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.entity.domain.ticket_bitable_record import BitableTarget, BitableUpdate
from modules.ticket.service.sync.ticket_bitable_record_locator_service import TicketBitableRecordLocatorService
from modules.ticket.service.sync.ticket_bitable_record_service import BitableRecordService
from modules.ticket.service.sync.ticket_resolution_service import ResolutionLookup, TicketResolutionService
from modules.ticket.service.sync.ticket_snow_bitable_writeback_service import TicketSnowBitableWritebackService
from modules.ticket.util.ticket_bitable_writeback_util import (
    read_ticket_field_text,
    resolve_ticket_bitable_writeback_runtime_config,
)
from utils.log_util import logger


@dataclass(frozen=True)
class SnowReconcileFieldWriteback:
    """本轮确实变化、允许局部回写的工单字段。"""

    ticket: Ticket
    fields: frozenset[str]


@dataclass(frozen=True)
class SnowReconcileFieldResult:
    """逐票结果，供对账统计补充字段失败。"""

    reason: str
    failed: bool = False
    updated: bool = False


class TicketSnowReconcileWritebackService:
    """批量定位既有行，复用普通回写的转换、差异和研发状态授权规则。"""

    @classmethod
    async def write_batch_async(
        cls,
        db: Session,
        *,
        config: dict[str, Any],
        requests: list[SnowReconcileFieldWriteback],
    ) -> dict[int, SnowReconcileFieldResult]:
        """客户列独立回写后，附带字段每批只读取一次元数据、定位并批量提交。"""
        started = perf_counter()
        wb = (config.get("snowPull") or {}).get("bitableWriteback") or {}
        if not wb.get("enabled") or not requests:
            return {}
        mappings = wb.get("fieldMappings") or []
        active = []
        results: dict[int, SnowReconcileFieldResult] = {}
        writer = TicketSnowBitableWritebackService
        for item in requests:
            selected = [m for m in mappings if m.get("ticketField") in item.fields]
            if not selected:
                continue
            reason = writer.condition_skip_reason(item.ticket, wb)
            if reason:
                results[item.ticket.ticket_id] = SnowReconcileFieldResult(reason)
                continue
            active.append((item, selected))
        if not active:
            return results

        dry_run = bool(wb.get("dryRun", True))
        runtime = resolve_ticket_bitable_writeback_runtime_config(config, wb)
        lookup = wb.get("lookup") or {}
        lookup_key = str(lookup.get("ticketField") or "ticket_no")
        # 网络阶段前结束事务，所有快照均来自已提交的对账结果。
        db.rollback()
        request_count = 0
        audits: list[BitableWritebackState] = []
        try:
            target = BitableTarget.from_config(runtime)
            if not target.app_id or not target.app_secret:
                raise ValueError("缺少飞书应用凭据")
            async with BitableRecordService(target) as service:
                metadata = {str(m.get("field_name") or "").strip(): m for m in await service.list_fields()}
                located = await TicketBitableRecordLocatorService.locate_records(
                    service=service,
                    lookup=lookup,
                    reconcile_numbers=True,
                    requests=[
                        TicketBitableRecordLocatorService.build_request(
                            item.ticket,
                            str(item.ticket.ticket_id),
                            read_ticket_field_text(item.ticket, lookup_key),
                        )
                        for item, _ in active
                    ],
                )
                updates: list[BitableUpdate] = []
                pending = {}
                record_owners = Counter(match.record_id for match in located.matches.values())
                record_owners.update(m.record_id for group in located.duplicates.values() for m in group)
                if not dry_run:
                    lookups = []
                    for item, selected in active:
                        key = str(item.ticket.ticket_id)
                        if key in located.failures or key in located.conflicts:
                            continue
                        rows = [located.matches.get(key), *located.duplicates.get(key, [])]
                        if key in located.missing:
                            rows = []
                        elif any(not row or record_owners[row.record_id] != 1 for row in rows):
                            continue
                        lookups.append(ResolutionLookup(item.ticket, selected, [row.fields for row in rows]))
                    TicketResolutionService.fill_missing(db, lookups)
                for item, selected in active:
                    ticket = item.ticket
                    key = str(ticket.ticket_id)
                    matches = [located.matches.get(key), *located.duplicates.get(key, [])]
                    for match in matches:
                        if key in located.conflicts or key in located.failures:
                            results[ticket.ticket_id] = SnowReconcileFieldResult(
                                located.failures.get(key) or "record_lookup_conflict",
                                failed=True,
                            )
                            continue
                        if match is None:
                            results[ticket.ticket_id] = SnowReconcileFieldResult(
                                "record_not_found" if key in located.missing else "record_lookup_incomplete",
                                failed=key not in located.missing,
                            )
                            continue
                        if record_owners[match.record_id] != 1:
                            results[ticket.ticket_id] = SnowReconcileFieldResult("record_id_shared", failed=True)
                            continue
                        values, notes = await writer.build_write_fields_async(
                            db=db,
                            runtime_config=runtime,
                            writeback={**wb, "fieldMappings": selected},
                            ticket=ticket,
                            field_meta=metadata,
                            current_fields=match.fields,
                            sync_config=config,
                            dry_run=dry_run,
                            sync_scene="snow_pull",
                        )
                        if notes:
                            logger.info(f"SN对账附带字段回写说明: no={ticket.ticket_no}, notes={notes}")
                        decision = (ticket.extra_data or {}).get("internal_status_sync") or {}
                        event_id = decision.get("writebackId") if decision.get("writebackAllowed") else None
                        has_status = any(
                            m.get("ticketField") == "status" and m.get("bitableField") in values for m in selected
                        )
                        summary = {"dryRun": dry_run, "recordUrl": match.shared_url}
                        if any(m.get("ticketField") == "resolved_at" and m.get("clearWhenEmpty") for m in selected):
                            summary["resolutionClearId"] = TicketResolutionService.clear_id(ticket.extra_data or {})
                        if event_id and has_status:
                            summary["statusDecisionId"] = event_id
                        diff = writer.diff_fields(values, match.fields)
                        if not diff or dry_run:
                            reason = "dry_run" if dry_run else ("no_diff" if values else "no_writable_fields")
                            results[ticket.ticket_id] = SnowReconcileFieldResult(reason)
                            summary["reason"] = reason
                            if (summary.get("statusDecisionId") or summary.get("resolutionClearId")) and not dry_run:
                                audits.append(
                                    BitableWritebackState(
                                        ticket.ticket_id,
                                        ticket.ticket_no,
                                        writer.build_audit_state(summary, record_id=match.record_id, target=target),
                                    )
                                )
                            continue
                        updates.append(BitableUpdate(match.record_id, diff))
                        pending[match.record_id] = (ticket, summary)
                # API 按 50 行分批写入且核验部分成功响应。
                db.rollback()
                if updates:
                    written = await service.update_records(updates)
                    for record_id, (ticket, summary) in pending.items():
                        result = written.get(record_id)
                        ok = bool(result and result.updated)
                        reason = "updated" if ok else (result.reason if result else "missing_write_result")
                        if ticket.ticket_id not in results or not results[ticket.ticket_id].failed:
                            results[ticket.ticket_id] = SnowReconcileFieldResult(reason, failed=not ok, updated=ok)
                        summary.update(updated=ok, reason=reason)
                        if summary.get("statusDecisionId") or summary.get("resolutionClearId"):
                            audits.append(
                                BitableWritebackState(
                                    ticket.ticket_id,
                                    ticket.ticket_no,
                                    writer.build_audit_state(summary, record_id=record_id, target=target),
                                )
                            )
                request_count = service.request_count
            # 同一工单的所有行成功后才允许消费一次研发状态授权。
            audits = list({a.ticket_id: a for a in audits if not results[a.ticket_id].failed}.values())
            if audits:
                try:
                    TicketBitableWritebackDao.save_states(db, audits)
                except Exception as exc:
                    db.rollback()
                    logger.warning(f"SN对账附带字段回写留痕失败: error={exc}")
                    for audit in audits:
                        results[audit.ticket_id] = SnowReconcileFieldResult("audit_failed", failed=True)
        except Exception as exc:
            db.rollback()
            logger.warning(f"SN对账附带字段批量回写异常: error={exc}")
            for item, _ in active:
                results[item.ticket.ticket_id] = SnowReconcileFieldResult(str(exc), failed=True)
        logger.info(
            f"SN对账附带字段批量回写: tickets={len(active)}, updated={sum(r.updated for r in results.values())}, "
            f"failed={sum(r.failed for r in results.values())}, requests={request_count}, "
            f"elapsedMs={int((perf_counter() - started) * 1000)}"
        )
        return results
