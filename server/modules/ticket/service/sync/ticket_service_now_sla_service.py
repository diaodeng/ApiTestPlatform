"""独立刷新 ServiceNow Resolution SLA 并定向回写客户表格字段。"""

import asyncio
import re
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from modules.credential.service.credential_resolve_service import CredentialResolveService
from modules.ticket.dao.ticket_service_now_sla_dao import TicketServiceNowSlaDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.service.sync.ticket_snow_bitable_writeback_service import TicketSnowBitableWritebackService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.util.sync_util import SyncUtil
from modules.ticket.util.ticket_service_now_sla_util import (
    ResolutionSla,
    TrackedSlaTicket,
    parse_resolution_sla,
    select_resolution_sla,
)
from modules.ticket.util.ticket_service_now_table_api_util import ServiceNowTableApiUtil
from utils.log_util import logger


class TicketServiceNowSlaService:
    """SN SLA 只读采集、短事务落库，并定向回写一个已存在文本列。"""

    DEFAULT_CONFIG = {
        "enabled": False,
        "dryRun": True,
        "batchSize": 50,
        "maxTickets": 500,
        "slaNameKeywords": ["Resolution"],
        "bitableField": "Resolution Business Time Left",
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
        """同步调度入口；overrides 支持平铺 SLA、resolutionSla、snowPull.resolutionSla。

        演练只读和计算差异，不落库或外写。每轮都刷新，不使用主工单 snapshotHash。
        成功完整的批量查询才允许清空；任一页错误或缺字段保留整批上次成功值。
        """
        summary: dict[str, Any] = {
            "skipped": False,
            "dryRun": True,
            "ticketCount": 0,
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
            batch_size = max(1, min(int(sla_config.get("batchSize", 50)), 200))
            tickets = TicketServiceNowSlaDao.list_tracked_tickets(db, limit=max_tickets)
            targets: list[TrackedSlaTicket] = []
            summary["ticketCount"] = len(tickets)
            for ticket in tickets:
                try:
                    targets.append(cls._to_tracked_ticket(ticket))
                except Exception as exc:
                    invalid_target = TrackedSlaTicket(
                        ticket_id=int(getattr(ticket, "ticket_id", 0) or 0),
                        ticket_no=str(getattr(ticket, "ticket_no", "") or ""),
                        table="", sys_id="", extra_data=(
                            dict(ticket.extra_data) if isinstance(getattr(ticket, "extra_data", None), dict) else {}
                        ),
                    )
                    cls._record_failure(
                        db, invalid_target, exc, summary, phase="tracked_ticket_invalid"
                    )
            # 网络阶段仅使用 dataclass 快照，先结束候选查询/凭证解析事务。
            db.rollback()
            logger.info(
                f"SN SLA 刷新开始: tickets={len(tickets)}, valid={len(targets)}, "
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
                        # 不经过同步后处理，只消费唯一字段值；不依赖通用映射和建行开关。
                        result = asyncio.run(
                            TicketSnowBitableWritebackService.writeback_existing_field_async(
                                config=config,
                                ticket=refreshed,
                                bitable_field=str(sla_config.get("bitableField") or "").strip(),
                                value=refreshed.extra_data["external_field_mapping"]["resolutionBusinessTimeLeft"],
                                dry_run=summary["dryRun"],
                            )
                        )
                        if result.get("updated") or result.get("wouldUpdate"):
                            summary["writebackCount"] += 1
                        if result.get("skipped"):
                            summary["writebackSkippedCount"] += 1
                            reason = str(result.get("reason") or "unknown")
                            summary["writebackSkipReasons"][reason] = summary["writebackSkipReasons"].get(reason, 0) + 1
                            logger.info(f"SN SLA 定向回写跳过: ticket_no={tracked.ticket_no}, reason={reason}")
                    except Exception as exc:
                        cls._record_failure(db, tracked, exc, summary, phase="ticket_refresh_failed")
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
    def _to_tracked_ticket(cls, ticket: Ticket) -> TrackedSlaTicket:
        """提取可离开 ORM 会话的追踪值，拒绝非法来源表和可注入查询的外部 ID。"""
        extra = ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
        meta = extra.get("service_now_pull") if isinstance(extra.get("service_now_pull"), dict) else {}
        table = str(meta.get("table") or "").strip()
        sys_id = str(meta.get("recordId") or "").strip()
        if table not in {"incident", "sc_task"} or not re.fullmatch(r"[0-9a-fA-F]{32}", sys_id):
            raise ValueError(f"SN 跟踪元数据无效: ticket_no={ticket.ticket_no}")
        return TrackedSlaTicket(
            ticket_id=int(ticket.ticket_id),
            ticket_no=str(ticket.ticket_no or ""),
            table=table,
            sys_id=sys_id,
            extra_data=dict(extra),
        )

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
            current_meta = extra.get("service_now_pull") or {}
            if current_meta.get("recordId") != tracked.sys_id or current_meta.get("table") != tracked.table:
                raise ValueError("跟踪工单来源已变化，拒绝写入过期 SLA")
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
        extra["external_field_mapping"] = {
            **mapping,
            "resolutionBusinessTimeLeft": sla.business_time_left if sla else None,
            "resolutionSlaFetchedAt": refreshed_at,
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
