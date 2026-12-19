"""独立刷新 ServiceNow Resolution SLA 并定向回写客户表格字段。"""

import asyncio
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from modules.credential.service.credential_resolve_service import CredentialResolveService
from modules.ticket.dao.ticket_service_now_sla_dao import TicketServiceNowSlaDao
from modules.ticket.service.sync.ticket_service_now_sla_candidate_service import TicketServiceNowSlaCandidateService
from modules.ticket.service.sync.ticket_service_now_sla_writeback_service import (
    TicketServiceNowSlaWritebackRequest,
    TicketServiceNowSlaWritebackService,
)
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.util.sync_util import SyncUtil
from modules.ticket.util.ticket_service_now_sla_util import (
    ResolutionSla,
    TrackedSlaTicket,
    business_time_left_to_seconds,
    compute_sla_due_at,
    parse_resolution_sla,
    select_resolution_sla,
    validate_sla_identity,
)
from modules.ticket.util.ticket_service_now_table_api_util import ServiceNowTableApiUtil
from utils.log_util import logger


class TicketServiceNowSlaService:
    """SN SLA 只读采集、短事务落库，并按批调用独立定向回写服务。"""

    DEFAULT_CONFIG = {
        "enabled": False,
        "dryRun": True,
        "batchSize": 50,
        "maxTickets": 500,
        "slaNameKeywords": ["Resolution"],
        "bitableField": "Resolution Business Time Left",
        # SLA 截止时刻回写列（近似口径：task_sla.sys_updated_on + business_time_left，
        # business 时间跨非工作时段时偏晚）；留空=只落库不回写该列
        "dueAtBitableField": "",
    }
    MAX_QUERY_PAGES = 200
    QUERY_PAGE_SIZE = 200

    @classmethod
    def run_refresh_services(
        cls,
        db: Session,
        *,
        overrides: dict[str, Any] | None = None,
        stop_checker: Callable[[], bool] | None = None,
    ) -> dict[str, Any]:
        """同步调度入口；每个 SN 批次先短事务保存，再一次调用批量回写服务。

        演练只读和计算差异，不落库或外写。每轮都刷新，不使用主工单 snapshotHash。
        成功完整的批量查询才允许清空；任一页错误或缺字段保留整批上次成功值。
        """
        summary: dict[str, Any] = {
            "skipped": False,
            "dryRun": True,
            "ticketCount": 0,
            "scannedCount": 0,
            "terminalSkippedCount": 0,
            "matchedCount": 0,
            "unmatchedCount": 0,
            "conflictCount": 0,
            "deferredCount": 0,
            "refreshedCount": 0,
            "noSlaCount": 0,
            "failedCount": 0,
            "writebackCount": 0,
            "writebackSkippedCount": 0,
            "writebackSkipReasons": {},
            "failures": [],
        }
        try:
            config = TicketSyncConfigService.load_sync_config_sync(db)
            snow = config.get("snowPull") if isinstance(config.get("snowPull"), dict) else {}
            configured = snow.get("resolutionSla") if isinstance(snow.get("resolutionSla"), dict) else {}
            sla_config = {**cls.DEFAULT_CONFIG, **configured}
            override = overrides or {}
            if isinstance(override.get("snowPull"), dict):
                override = override["snowPull"]
            if isinstance(override.get("resolutionSla"), dict):
                override = override["resolutionSla"]
            sla_config.update({key: value for key, value in override.items() if key in cls.DEFAULT_CONFIG})
            summary["dryRun"] = SyncUtil.to_bool(sla_config.get("dryRun"), True)
            if not SyncUtil.to_bool(sla_config.get("enabled"), False):
                summary.update(skipped=True, reason="disabled")
                logger.info("SN SLA 刷新跳过: resolutionSla.enabled=false")
                return summary
            if stop_checker and stop_checker():
                summary["stopped"] = True
                return summary
            instance_url = str(snow.get("instanceUrl") or "").strip().rstrip("/")
            binding_id = snow.get("credentialBindingId")
            if not instance_url or not binding_id:
                raise ValueError("ServiceNow 读取配置缺少 instanceUrl 或 credentialBindingId")
            keywords_value = sla_config.get("slaNameKeywords")
            if not isinstance(keywords_value, list):
                raise ValueError("slaNameKeywords 必须为非空字符串列表")
            keywords = [value.strip() for value in keywords_value if isinstance(value, str) and value.strip()]
            if not keywords:
                raise ValueError("slaNameKeywords 不可为空，拒绝把无匹配规则当成无 SLA")
            headers = {"Accept": "application/json", "User-Agent": "api-test-platform-snow-sla/1.0"}
            headers.update(CredentialResolveService.resolve_http_headers_sync(db, binding_id, target_url=instance_url))
            max_tickets = max(1, min(int(sla_config.get("maxTickets", 500)), 5000))
            batch_size = max(1, min(int(sla_config.get("batchSize", 50)), 50))
            db.rollback()
            try:
                selection = TicketServiceNowSlaCandidateService.collect_candidates(
                    db,
                    snow_config=snow,
                    instance_url=instance_url,
                    headers=headers,
                    max_tickets=max_tickets,
                    stop_checker=stop_checker,
                )
            except InterruptedError:
                summary["stopped"] = True
                return summary
            targets = selection.tickets
            summary.update(
                ticketCount=len(targets),
                scannedCount=selection.scanned_count,
                terminalSkippedCount=selection.terminal_count,
                matchedCount=selection.matched_count,
                unmatchedCount=selection.unmatched_count,
                conflictCount=selection.conflict_count,
                deferredCount=max(0, selection.matched_count - len(targets)),
            )
            logger.info(
                f"SN SLA 刷新开始: scanned={selection.scanned_count}, selected={len(targets)}, "
                f"batchSize={batch_size}, dryRun={summary['dryRun']}"
            )
            for offset in range(0, len(targets), batch_size):
                if stop_checker and stop_checker():
                    summary["stopped"] = True
                    break
                batch = targets[offset : offset + batch_size]
                try:
                    by_task = cls._fetch_task_slas(instance_url, headers, batch, stop_checker=stop_checker)
                except InterruptedError:
                    summary["stopped"] = True
                    break
                except Exception as exc:
                    for tracked in batch:
                        cls._record_failure(db, tracked, exc, summary, phase="task_sla_query_failed")
                    continue
                refreshed_rows: list[tuple[TrackedSlaTicket, TrackedSlaTicket, str | None]] = []
                for tracked in batch:
                    if stop_checker and stop_checker():
                        summary["stopped"] = True
                        break
                    try:
                        sla = select_resolution_sla(by_task[tracked.sys_id], keywords)
                        refreshed = cls._persist_result(db, tracked, sla, dry_run=summary["dryRun"])
                        summary["refreshedCount"] += 1
                        if sla is None:
                            summary["noSlaCount"] += 1
                        value = refreshed.extra_data["external_field_mapping"]["resolutionBusinessTimeLeft"]
                        refreshed_rows.append((tracked, refreshed, value))
                    except Exception as exc:
                        cls._record_failure(db, tracked, exc, summary, phase="ticket_refresh_failed")
                if summary.get("stopped"):
                    break
                if not refreshed_rows:
                    continue
                try:
                    writeback_requests = [
                        TicketServiceNowSlaWritebackRequest(
                            ticket_id=tracked.ticket_id,
                            tracked=refreshed,
                            value="" if value is None else str(value),
                            lookup=TicketServiceNowSlaWritebackService.build_lookup_request(
                                tracked, refreshed, str(tracked.ticket_id)
                            ),
                        )
                        for tracked, refreshed, value in refreshed_rows
                    ]
                    outcomes = asyncio.run(
                        TicketServiceNowSlaWritebackService.write_batch_async(
                            db=db,
                            config=config,
                            requests=writeback_requests,
                            bitable_field=str(sla_config.get("bitableField") or "").strip(),
                            dry_run=summary["dryRun"],
                            stop_checker=stop_checker,
                        )
                    )
                    for tracked, _, _ in refreshed_rows:
                        outcome = outcomes.by_ticket_id.get(tracked.ticket_id)
                        if outcome is None:
                            cls._record_failure(
                                db, tracked, RuntimeError("批量写回结果缺少工单"), summary,
                                phase="bitable_batch_result_incomplete",
                            )
                            continue
                        if outcome.stopped:
                            summary["stopped"] = True
                            continue
                        if outcome.failed:
                            cls._record_failure(
                                db,
                                tracked,
                                RuntimeError(outcome.error or outcome.reason),
                                summary,
                                phase=outcome.phase or "bitable_writeback_failed",
                            )
                            continue
                        if outcome.updated or (summary["dryRun"] and outcome.reason == "would_update"):
                            summary["writebackCount"] += 1
                        if outcome.skipped:
                            summary["writebackSkippedCount"] += 1
                            reason = outcome.reason or "unknown"
                            summary["writebackSkipReasons"][reason] = summary["writebackSkipReasons"].get(reason, 0) + 1
                            logger.info(f"SN SLA 定向回写跳过: ticket_no={tracked.ticket_no}, reason={reason}")
                except InterruptedError:
                    summary["stopped"] = True
                except Exception as exc:
                    for tracked, _, _ in refreshed_rows:
                        cls._record_failure(db, tracked, exc, summary, phase="bitable_batch_writeback_failed")
                # 第二列：SLA 截止时刻（近似推算值）可选回写；列名留空=只落库不回写。
                # 复用同批 refreshed_rows 与定位缓存（recordId 缓存在回写服务内按 appToken/tableId 维度），
                # 值空（无 SLA）同样传空串由回写服务按"明确清空"口径处理。
                due_at_field = str(sla_config.get("dueAtBitableField") or "").strip()
                if due_at_field and not summary.get("stopped"):
                    try:
                        due_at_requests = [
                            TicketServiceNowSlaWritebackRequest(
                                ticket_id=tracked.ticket_id,
                                tracked=refreshed,
                                value="" if due_at is None else str(due_at),
                                lookup=TicketServiceNowSlaWritebackService.build_lookup_request(
                                    tracked, refreshed, str(tracked.ticket_id)
                                ),
                            )
                            for tracked, refreshed, due_at in (
                                (
                                    tracked,
                                    refreshed,
                                    refreshed.extra_data.get("external_field_mapping", {}).get("resolutionSlaDueAt"),
                                )
                                for tracked, refreshed, _ in refreshed_rows
                            )
                        ]
                        due_at_outcomes = asyncio.run(
                            TicketServiceNowSlaWritebackService.write_batch_async(
                                db=db,
                                config=config,
                                requests=due_at_requests,
                                bitable_field=due_at_field,
                                dry_run=summary["dryRun"],
                                stop_checker=stop_checker,
                            )
                        )
                        for tracked, _, _ in refreshed_rows:
                            outcome = due_at_outcomes.by_ticket_id.get(tracked.ticket_id)
                            if outcome is None:
                                cls._record_failure(
                                    db, tracked, RuntimeError("批量写回结果缺少工单"), summary,
                                    phase="bitable_due_at_batch_result_incomplete",
                                )
                                continue
                            if outcome.stopped:
                                summary["stopped"] = True
                                continue
                            if outcome.failed:
                                cls._record_failure(
                                    db,
                                    tracked,
                                    RuntimeError(outcome.error or outcome.reason),
                                    summary,
                                    phase=outcome.phase or "bitable_due_at_writeback_failed",
                                )
                                continue
                            if outcome.updated or (summary["dryRun"] and outcome.reason == "would_update"):
                                summary["dueAtWritebackCount"] = summary.get("dueAtWritebackCount", 0) + 1
                            if outcome.skipped:
                                reason = outcome.reason or "unknown"
                                summary["writebackSkipReasons"][reason] = (
                                    summary["writebackSkipReasons"].get(reason, 0) + 1
                                )
                    except InterruptedError:
                        summary["stopped"] = True
                    except Exception as exc:
                        for tracked, _, _ in refreshed_rows:
                            cls._record_failure(
                                db, tracked, exc, summary, phase="bitable_due_at_batch_writeback_failed"
                            )
            logger.info(
                f"SN SLA 刷新结束: refreshed={summary['refreshedCount']}, noSla={summary['noSlaCount']}, "
                f"failed={summary['failedCount']}, writebacks={summary['writebackCount']}, "
                f"dryRun={summary['dryRun']}, stopped={summary.get('stopped', False)}"
            )
            return summary
        except Exception as exc:
            db.rollback()
            summary["failedCount"] += 1
            summary["failures"].append({"reason": "refresh_setup_failed", "detail": str(exc)})
            logger.warning(f"SN SLA 刷新初始化失败: {exc}")
            return summary

    @classmethod
    def _fetch_task_slas(
        cls,
        instance_url: str,
        headers: dict[str, str],
        tickets: list[TrackedSlaTicket],
        *,
        stop_checker: Callable[[], bool] | None = None,
    ) -> dict[str, list[ResolutionSla]]:
        """按 task IN 完整分页读取，任一页缺字段、错结构或截断均拒绝整批清空。"""
        ids = sorted({ticket.sys_id for ticket in tickets})
        result: dict[str, list[ResolutionSla]] = {item: [] for item in ids}
        seen: set[str] = set()
        for page in range(cls.MAX_QUERY_PAGES):
            if stop_checker and stop_checker():
                raise InterruptedError("任务已停止")
            rows, has_more = ServiceNowTableApiUtil.request_list(
                instance_url=instance_url,
                table="task_sla",
                query=f"taskIN{','.join(ids)}^ORDERBYsys_id",
                page_size=cls.QUERY_PAGE_SIZE,
                offset=page * cls.QUERY_PAGE_SIZE,
                headers=headers,
                fields="sys_id,task,sla,sla.name,active,stage,start_time,sys_updated_on,business_time_left",
                display_value="all",
            )
            for row in rows:
                parsed = parse_resolution_sla(row)
                if parsed.task_id not in result or parsed.sys_id in seen:
                    raise ValueError("task_sla 返回越界或重复记录，拒绝把不完整查询当成无 SLA")
                seen.add(parsed.sys_id)
                result[parsed.task_id].append(parsed)
            if not has_more:
                return result
        raise RuntimeError("task_sla 查询超过分页上限，不允许基于截断数据清空")

    @classmethod
    def _persist_result(
        cls, db: Session, tracked: TrackedSlaTicket, sla: ResolutionSla | None, *, dry_run: bool
    ) -> TrackedSlaTicket:
        """短事务重读最新 JSON，仅合并 SLA 域与展示映射；演练返回同口径预览快照。"""
        if dry_run:
            ticket = None
            extra = dict(tracked.extra_data)
        else:
            ticket = TicketServiceNowSlaDao.get_latest_for_update(db, tracked.ticket_id)
            if ticket is None:
                raise LookupError("跟踪工单已不存在")
            extra = dict(ticket.extra_data) if isinstance(ticket.extra_data, dict) else {}
            validate_sla_identity(tracked, str(ticket.ticket_no), extra)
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
        # business 时间按工作日历计，跨非工作时段时该值比真实截止时刻偏晚（字段说明已标注）。
        # business_time_left=0 的单（超期/到期）推算值=sys_updated_on 本身，语义为"最迟该时刻解决"。
        sla_due_at = compute_sla_due_at(sla.updated_time, sla.business_time_left) if sla else None
        # resolutionSlaRemainingSeconds=business 倒计时秒数（SN 口径：business 时间按工作日历计，
        # 超期恒为 0 无负数——SN 侧与 SG 的负数剩余秒不同源，字段说明已标注）；解析失败留空不猜。
        sla_remaining_seconds = (
            business_time_left_to_seconds(sla.business_time_left) if sla and sla.business_time_left else None
        )
        extra["external_field_mapping"] = {
            **mapping,
            "resolutionBusinessTimeLeft": sla.business_time_left if sla else None,
            "resolutionSlaFetchedAt": refreshed_at,
            "resolutionSlaDueAt": sla_due_at,
            "resolutionSlaRemainingSeconds": sla_remaining_seconds,
        }
        result = replace(tracked, extra_data=extra)
        if dry_run:
            logger.info(f"SN SLA 演练不落库: ticket_no={tracked.ticket_no}, matched={sla is not None}")
            return result
        ticket.extra_data = extra
        db.commit()
        logger.info(f"SN SLA 刷新已保存: ticket_no={tracked.ticket_no}, matched={sla is not None}")
        return result

    @classmethod
    def _record_failure(
        cls, db: Session, tracked: TrackedSlaTicket, error: Exception, summary: dict[str, Any], *, phase: str
    ) -> None:
        """失败保留成功值，仅合并本域错误留痕；错误事务立即回滚。"""
        db.rollback()
        summary["failedCount"] += 1
        summary["failures"].append({"reason": phase, "ticketNo": tracked.ticket_no, "detail": str(error)})
        logger.warning(f"SN SLA 刷新失败，保留成功值: ticket_no={tracked.ticket_no}, phase={phase}, error={error}")
        if summary["dryRun"]:
            return
        try:
            ticket = TicketServiceNowSlaDao.get_latest_for_update(db, tracked.ticket_id)
            if ticket is None:
                db.rollback()
                return
            extra = dict(ticket.extra_data) if isinstance(ticket.extra_data, dict) else {}
            validate_sla_identity(tracked, str(ticket.ticket_no), extra)
            current = extra.get("service_now_sla") if isinstance(extra.get("service_now_sla"), dict) else {}
            extra["service_now_sla"] = {
                **current,
                "lastAttemptAt": datetime.now().isoformat(timespec="microseconds"),
                "error": str(error)[:500],
                "errorPhase": phase,
            }
            ticket.extra_data = extra
            db.commit()
        except Exception as exc:
            db.rollback()
            logger.warning(f"SN SLA 失败留痕未保存: ticket_no={tracked.ticket_no}, error={exc}")
