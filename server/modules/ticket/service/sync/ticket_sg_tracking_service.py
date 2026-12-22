"""SG 存量可见性核验和本地 SLA 时钟，不重新派单或抓取正文。"""

import asyncio
from datetime import datetime, timezone

from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.dao.ticket_reconcile_sheet_dao import sheet_only_numbers
from modules.ticket.dao.ticket_sg_tracking_dao import SgCandidate, TicketSgTrackingDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.service.sync.ticket_customer_status_writeback_service import TicketCustomerStatusWritebackService
from modules.ticket.service.sync.ticket_external_reconcile_sheet_service import TicketExternalReconcileSheetService
from modules.ticket.service.sync.ticket_pull_rotation_service import TicketPullRotationService
from modules.ticket.service.sync.ticket_pull_snapshot_service import TicketPullSnapshotService
from modules.ticket.service.sync.ticket_resolution_service import TicketResolutionService
from modules.ticket.service.sync.ticket_sg_otrs_detail_service import TicketSgOtrsDetailService
from modules.ticket.service.sync.ticket_sg_otrs_open_pull_service import (
    TicketSgOtrsOpenPullService,
)
from modules.ticket.service.sync.ticket_sg_otrs_session_service import TicketSgOtrsSessionService
from modules.ticket.service.sync.ticket_status_transition_service import TicketStatusTransitionService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.util.ticket_external_sla_util import sla_fields
from modules.ticket.util.ticket_reconcile_number_util import base_number, terminal_states
from utils.log_util import logger


class TicketSgTrackingService:
    """定量轮转已跟踪工单，列表截断、登录异常均不作为转出证据。"""

    @classmethod
    def run(
        cls,
        db: Session,
        *,
        pull: dict,
        config: dict,
        cookie: str,
        seen: set[str],
        visible_states: dict[str, str] | None = None,
    ) -> dict:
        """CSV 已见单批量核验状态，缺失的已跟踪活动单才按号反查。"""
        terminal = TicketSyncConfigService.default_resolved_statuses() + ["transfered"]
        limit = int(pull.get("reconcileLimit") or 50)
        # 队列白名单是 SG 数据来源前提：白名单外队列的库内旧单不再进入核验候选，
        # 防止按号反查绕过 CSV 层过滤继续回写（快照 ticketModle 即 OTRS Queue 映射值）。
        search_queues = {str(q).strip() for q in (pull.get("searchQueues") or []) if str(q).strip()}
        stats = {"checked": 0, "missing": 0, "failed": 0, "refreshed": 0}
        if pull.get("reconcileEnabled"):
            visible = visible_states or {}
            effective = {**config, "sgPull": pull}
            standalone = []
            sheet_states = {}
            rotation = {**pull, "sheetScope": "sg"}
            if pull.get("handlingMode") == "external":
                db.rollback()
                try:
                    sheet = asyncio.run(TicketExternalReconcileSheetService.read_pending(effective, sg=True))
                except Exception as exc:
                    sheet = frozenset()
                    stats["failed"] += 1
                    logger.exception(f"SG表格范围读取失败，继续核验库内工单: error={exc}")
                numbers = sheet_only_numbers(db, sheet)
                db.rollback()
                candidates = TicketSgTrackingDao.external_candidates(
                    db, visible, sheet, terminal_states(pull), limit, search_queues=sorted(search_queues)
                )
                db.rollback()
                standalone = TicketExternalReconcileSheetService.select_batch(numbers, rotation, limit, len(candidates))
                candidates = candidates[: limit - len(standalone)]
            else:
                # 总核验量仍受 reconcileLimit 控制，为不在全量 CSV 的直连单保留少量配额。
                absent = TicketSgTrackingDao.candidates(
                    db,
                    terminal=terminal,
                    limit=max(1, limit // 5) if visible else limit,
                    seen=set(visible) if visible_states is not None else seen,
                    include_observed_legacy=True,
                    search_queues=sorted(search_queues),
                )
                candidates = []
                for ticket in absent:
                    # 队列白名单前提：白名单外队列的旧单不入候选（快照非空才判，空快照保守放行）
                    if search_queues:
                        mapping = (ticket.extra_data or {}).get("external_field_mapping") or {}
                        queue = str(mapping.get("ticketModle") or "").strip()
                        if queue and queue not in search_queues:
                            continue
                    source = ticket.extra_data.get("external_sync") or {}
                    record_id = str((ticket.extra_data.get("sg_otrs_pull") or {}).get("recordId") or "")
                    if (
                        not record_id
                        and ticket.ticket_no.isdigit()
                        and source.get("sourceSystem") == "feishu_bitable_pull"
                    ):
                        record_id = str(int(ticket.ticket_no) - 1)
                    if record_id:
                        candidates.append(
                            SgCandidate(
                                ticket.ticket_id,
                                ticket.ticket_no,
                                record_id,
                                source.get("revision"),
                                source.get("sourceSystem"),
                                previously_visible=True,
                            )
                        )
                candidates.extend(
                    TicketSgTrackingDao.visible_candidates(
                        db,
                        visible_states=visible,
                        required_states=pull.get("requiredExternalStatuses") or [],
                        terminal=terminal,
                        limit=limit - len(candidates),
                        search_queues=sorted(search_queues),
                    )
                )
            db.rollback()
            observed = {}
            with TicketSgOtrsSessionService.build_http_client(timeout_sec=int(pull["timeoutSec"])) as client:
                for entry in standalone:
                    try:
                        # 仅表格单也必须限定队列，否则按号补查会重新命中已转出的工单。
                        state = cls.probe_state(
                            client, cookie, pull["host"], entry.ticket_no, "", visible,
                            search_queues=sorted(search_queues),
                        )
                        stats["checked"] += 1
                        if state:
                            sheet_states[entry.ticket_no] = state
                        elif state is None:
                            stats["missing"] += 1
                            # 仅可信空响应允许判转出，人工尾号无法确定归属时仍保留原值。
                            if base_number(entry.ticket_no) != entry.ticket_no:
                                logger.info(f"SG仅表格后缀工单补查未命中，保留原值: no={entry.ticket_no}")
                            else:
                                sheet_states[entry.ticket_no] = "transfered"
                                logger.info(
                                    f"SG仅表格工单范围内确认不可见，判定transfered: no={entry.ticket_no}, "
                                    f"queueCount={len(search_queues)}, dryRun={pull.get('dryRun', True)}"
                                )
                    except Exception as exc:
                        stats["failed"] += 1
                        logger.warning(f"SG仅表格工单核验失败: no={entry.ticket_no}, error={exc}")
                for item in candidates:
                    try:
                        state = cls.probe_state(
                            client, cookie, pull["host"], item.number, item.record_id, visible,
                            search_queues=sorted(search_queues),
                        )
                        if state is None:
                            stats["missing"] += 1
                            if base_number(item.number) != item.number or (
                                item.source != "sg_pull" and not item.previously_visible
                            ):
                                logger.info(f"SG历史或后缀工单未确认，保留原值: no={item.number}")
                            else:
                                state = "transfered"
                        observed[item.ticket_id] = (state, "")
                        stats["checked"] += 1
                    except Exception as exc:
                        observed[item.ticket_id] = (None, type(exc).__name__)
                        stats["failed"] += 1
                        logger.warning(f"SG核验未知，保留上次结果: id={item.ticket_id}, error={exc}")
            if not pull.get("dryRun", True):
                stats["failed"] += TicketExternalReconcileSheetService.write_confirmed(effective, sheet_states, sg=True)
                if standalone and len(numbers) > len(standalone):
                    TicketPullRotationService.advance(rotation, standalone)
                try:
                    snapshots = cls.persist_batch(db, candidates, observed, pull, config, terminal)
                except Exception as exc:
                    db.rollback()
                    stats["failed"] += len(candidates)
                    logger.exception(f"SG存量批次保存失败: count={len(candidates)}, error={exc}")
                    snapshots = []
                if snapshots:
                    outcomes = asyncio.run(
                        TicketCustomerStatusWritebackService.write_batch_async(
                            config={**config, "sgPull": pull},
                            tickets=[x[0] for x in snapshots],
                            scene="sg_pull",
                        )
                    )
                    stats["failed"] += sum(outcome.failed for outcome in outcomes.values())
                    try:
                        cls.finish_customer_writeback(db, snapshots, outcomes)
                    except Exception as exc:
                        db.rollback()
                        stats["failed"] += 1
                        logger.exception(f"SG客户状态补偿留痕失败: error={exc}")
                    for ticket, changed in snapshots:
                        result = outcomes.get(ticket.ticket_id)
                        if result and result.failed:
                            logger.warning(f"SG客户状态回写失败: no={ticket.ticket_no}, reason={result.reason}")
                        if changed:
                            TicketPullSnapshotService.write_fields(db, ticket, "sg_pull", changed, pull)
                    db.rollback()
        if not pull.get("dryRun", True):
            ids = [
                t.ticket_id
                for t in TicketSgTrackingDao.candidates(
                    db,
                    terminal=terminal,
                    limit=limit,
                    clock=True,
                    seen=seen,
                    search_queues=sorted(search_queues),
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
    def probe_state(
        client,
        cookie: str,
        host: str,
        number: str,
        record_id: str,
        visible: dict[str, str],
        search_queues: list[str] | None = None,
    ) -> str | None:
        """优先无窗 CSV 和精确原号；仅在合法空响应后去除人工后缀复查一次。"""
        for current in dict.fromkeys([number, base_number(number)]):
            if current != number:
                logger.info(f"SG对账去字母后缀复查: no={number}")
            state = visible.get(current) or TicketSgOtrsOpenPullService.state_by_number(
                client, cookie, host, current, search_queues=search_queues
            )
            if state is None:
                continue
            if state:
                return state
            detail_id = record_id or (str(int(current) - 1) if current.isdigit() else "")
            if not detail_id:
                raise ValueError("SG 可见记录缺少状态及详情编号")
            return TicketSgOtrsDetailService.read_state(client, cookie, host, detail_id, current)
        return None

    @classmethod
    def persist_batch(
        cls,
        db: Session,
        candidates: list[SgCandidate],
        observed: dict,
        pull: dict,
        config: dict,
        terminal: list[str],
    ) -> list[tuple[Ticket, frozenset[str]]]:
        """批量锁定并提交外部事实；历史表格归属不因状态核验而被接管。"""
        by_id = {item.ticket_id: item for item in candidates}
        snapshots = []
        for ticket in TicketSgTrackingDao.lock_candidates(db, list(observed)):
            item = by_id[ticket.ticket_id]
            state, error = observed[ticket.ticket_id]
            extra = dict(ticket.extra_data or {})
            source = extra.get("external_sync") or {}
            if (
                ticket.ticket_no != item.number
                or source.get("sourceSystem") != item.source
                or source.get("revision") != item.revision
            ):
                continue
            mapping = dict(extra.get("external_field_mapping") or {})
            previous = dict(mapping)
            now = datetime.now()
            audit = dict(extra.get("sgReconcile") or {})
            audit.update(checkedAt=now.isoformat(timespec="microseconds"), error=error)
            if state:
                audit["lastProbeFound"] = state != "transfered"
            extra["sgReconcile"] = audit
            updates = {"extra_data": extra}
            old_status, old_resolved = ticket.status, ticket.resolved_at
            if state:
                missing = state == "transfered"
                # 历史单只在此前已确认可见且本次精确按号核验缺失时判转出。
                terminal_missing = missing and (
                    mapping.get("handlingRequired") is False
                    or (mapping.get("handlingRequired") is None and ticket.status in terminal)
                )
                if not terminal_missing:
                    if not missing:
                        mapping["ticketStatus"] = state
                    mapping["customerExternalStatus"] = state
                    # SG 的旧转出标记不能越过当前可见状态。
                    mapping.pop("externalGroupInScope", None)
                    extra["external_field_mapping"] = mapping
                    TicketStatusTransitionService.observe(
                        db,
                        ticket,
                        updates,
                        {**config, "sgPull": pull},
                        "sg_pull",
                        now,
                        missing=missing,
                        legacy=item.source != "sg_pull" and not missing,
                    )
                    if mapping.get("customerExternalStatus") != previous.get("customerExternalStatus") and (
                        pull.get("bitableWriteback") or {}
                    ).get("enabled"):
                        audit["writebackPending"] = True
            for key, value in updates.items():
                setattr(ticket, key, value)
            if state and not terminal_missing:
                snapshot = Ticket(**{column.name: getattr(ticket, column.name) for column in Ticket.__table__.columns})
                changed = frozenset(
                    key
                    for key, yes in (
                        ("status", ticket.status != old_status),
                        (
                            "resolved_at",
                            ticket.resolved_at != old_resolved or TicketResolutionService.needs_lookup(mapping, extra),
                        ),
                    )
                    if yes
                )
                snapshots.append((snapshot, changed))
        db.commit()
        return snapshots

    @staticmethod
    def finish_customer_writeback(db: Session, snapshots: list[tuple[Ticket, frozenset[str]]], outcomes: dict) -> None:
        """失败状态在后续核验继续补偿；只修改本次版本的独立核验留痕。"""
        pending = {
            ticket.ticket_id: ticket
            for ticket, _ in snapshots
            if ticket.ticket_id in outcomes
            and (
                outcomes[ticket.ticket_id].failed
                or (ticket.extra_data.get("sgReconcile") or {}).get("writebackPending")
            )
        }
        if not pending:
            return
        for ticket in TicketSgTrackingDao.lock_candidates(db, list(pending)):
            extra = dict(ticket.extra_data or {})
            audit = dict(extra.get("sgReconcile") or {})
            snapshot = pending[ticket.ticket_id]
            if audit.get("checkedAt") != (snapshot.extra_data.get("sgReconcile") or {}).get("checkedAt") or (
                extra.get("external_field_mapping") or {}
            ).get("customerExternalStatus") != (snapshot.extra_data.get("external_field_mapping") or {}).get(
                "customerExternalStatus"
            ):
                continue
            result = outcomes[ticket.ticket_id]
            audit.update(writebackPending=result.failed or result.reason == "dry_run", writebackReason=result.reason)
            extra["sgReconcile"] = audit
            ticket.extra_data = extra
        db.commit()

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
