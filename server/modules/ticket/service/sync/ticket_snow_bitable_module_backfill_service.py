"""
ServiceNow/SG 模块回填子服务（飞书多维表格 → 系统空模块工单）。

职责：定时任务周期性从飞书多维表格按工单号反查"系统模块"列，
把模块文本解析成内部模块后，回填到系统内 module_id 为空的对应来源单
（scene=snow_pull 命中 SN 直连单；scene=sg_pull 命中 SG 提取单，复用同款回填模式）。

覆盖口径（用户拍板 2026-12-17 调整）：
- 覆盖模式可选：overrideExisting=false（默认）只补空不覆盖——只处理 module_id 为空的
  工单（SQL WHERE module_id IS NULL 乐观守卫），系统里已有模块（含 AI 分类补出的）一律不动；
  overrideExisting=true 时表格"系统模块"有值且解析成功的工单始终以表格值覆盖系统模块
  （含模块 ID 非空的单），覆盖前旧模块值留痕便于追溯；表格"系统模块"留空的行两种模式下
  都天然不参与（不会把系统值清成空）。
- 定向更新：只写 module_id/module_code/module_name 三个模块字段 + extra_data 留痕，
  不走同步管线，结构上保证不会覆盖门店/商家/状态等任何其他字段。
- 解析失败不猜：模块文本走既有解析链（moduleMappings 关键词 + hrm_module 精确匹配），
  解析不出只记日志跳过，绝不写猜测值。
- 回填成功后可联动重放工单→人员映射规则（replayAssignment 开关）；
  覆盖且模块实际变化时重放走完整重求值（非只补空），保证 POS 等模块规则在新模块下生效。
- 模块实际变化（补空或覆盖出不同模块）后可联动自动群推送（pushAfterBackfill 开关）：
  复用现有自动推送全链路（条件表达式/场景开关/发送一次去重/锚点），未发送过的单据此建立话题。

设计要点：
- 全异步主方法 + 同步门面（照回写服务 dual-mode 手法：无循环 asyncio.run / 有循环借线程）。
- 倒序读取修改窗口，按批查询、更新，批次提交后只联动真实变更。
- dryRun：只统计将回填的清单不写库，日志透出供灰度验证。
- 定时任务入口：module_task.scheduler_maintenance.backfill_service_now_module_from_bitable。
"""
import asyncio
import concurrent.futures
from datetime import datetime
from itertools import islice
from typing import Any

from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_module_backfill_dao import ModuleChange, TicketModuleBackfillDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.service.sync.ticket_assignment_replay_service import TicketAssignmentReplayService
from modules.ticket.service.sync.ticket_module_window_service import TicketModuleWindowService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_field_mapping_service import (
    ModuleMappingResult,
    TicketSyncFieldMappingService,
)
from modules.ticket.service.sync.ticket_sync_group_push_service import TicketSyncGroupPushService
from utils.log_util import logger

# 回填留痕写入工单 extra_data 的键（最近一次模块回填摘要）
EXTRA_MODULE_BACKFILL_KEY = "snow_bitable_module_backfill"


class TicketSnowBitableModuleBackfillService:
    """SN 空模块工单回填：定时从多维表格反查"系统模块"列，只补空不覆盖。"""

    @classmethod
    def run_module_backfill(
        cls,
        db: Session,
        *,
        override: dict[str, Any] | None = None,
        scene: str = "snow_pull",
    ) -> dict[str, Any]:
        """
        回填同步门面（供定时任务调用）。

        兼容两种调用环境（参照回写服务 dual-mode 手法）：
        - 后台线程（Celery worker/本地后台任务，无运行中事件循环）：直接 asyncio.run；
        - 事件循环内（FastAPI 线程池包装误入等极端场景）：借独立线程驱动，避免嵌套 asyncio.run 报错。

        注意：db 为同步 Session，协程内只做同步 DAO 查询与飞书异步外发，无 AsyncSession 参与。

        :param db: 同步数据库会话。
        :param override: 配置覆盖（定时任务参数，与回填段同键名）。
        :param scene: 回填场景（snow_pull=SN 直连单；sg_pull=SG 提取单），决定读哪段配置与命中哪些工单。
        :return: 回填结果摘要。
        """

        async def _run() -> dict[str, Any]:
            return await cls.run_module_backfill_async(db, override=override, scene=scene)

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(_run())
        # 事件循环已运行：借独立线程驱动协程，避免在循环内嵌套 asyncio.run
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            return executor.submit(lambda: asyncio.run(_run())).result(timeout=600)

    @classmethod
    async def run_module_backfill_async(
        cls,
        db: Session,
        *,
        override: dict[str, Any] | None = None,
        scene: str = "snow_pull",
    ) -> dict[str, Any]:
        """
        执行一轮模块回填（异步主方法）。

        仅处理指定时间窗口内的修改。补空模式先查候选是否存在，覆盖模式直接查表。
        一批完成后释放行锁再执行人员与消息联动，后续页异常不回滚已提交的批次。

        :param db: 同步数据库会话。
        :param override: 任务参数覆盖（键名与回填段一致，如 {"enabled": true, "dryRun": false}）。
        :param scene: 回填场景（snow_pull=SN 直连单；sg_pull=SG 提取单）。
        :return: 回填结果摘要（scannedRows/matchedTickets/backfilled/dryRun/skipped 明细等）。
        """
        if scene not in {"snow_pull", "sg_pull"}:
            raise ValueError(f"不支持的模块回填场景: {scene}")
        summary: dict[str, Any] = {
            "skipped": True,
            "dryRun": False,
            "scannedRows": 0,
            "moduleRows": 0,
            "matchedTickets": 0,
            "resolved": 0,
            "unresolved": 0,
            "backfilled": 0,
            "overwritten": 0,
            "conflictSkipped": 0,
            "replayed": 0,
            "groupPushed": 0,
            "reason": "",
        }
        config = TicketSyncConfigService.load_sync_config_sync(db)
        # 场景感知取回填段：snow_pull 用 snowPull.bitableModuleBackfill；
        # sg_pull 用 sgPull.bitableModuleBackfill（SG 拉取复用 SN 回填模式，配置结构同构）
        if scene == "sg_pull":
            sg_pull = config.get("sgPull") if isinstance(config.get("sgPull"), dict) else {}
            backfill = (
                sg_pull.get("bitableModuleBackfill")
                if isinstance(sg_pull.get("bitableModuleBackfill"), dict)
                else TicketSyncConfigService.normalize_service_now_bitable_module_backfill_config(None)
            )
        else:
            snow_pull = config.get("snowPull") if isinstance(config.get("snowPull"), dict) else {}
            backfill = (
                snow_pull.get("bitableModuleBackfill")
                if isinstance(snow_pull.get("bitableModuleBackfill"), dict)
                else TicketSyncConfigService.normalize_service_now_bitable_module_backfill_config(None)
            )
        # 任务参数只覆盖本轮，不能污染共享配置。
        backfill = dict(backfill)
        for key, value in (override or {}).items():
            if value is None or (isinstance(value, str) and not value.strip()):
                continue
            backfill[key] = value
        backfill = TicketSyncConfigService.normalize_service_now_bitable_module_backfill_config(backfill)
        if not backfill.get("enabled"):
            summary["reason"] = "disabled"
            return summary

        runtime_config = cls._resolve_runtime_config(config, backfill)
        missing_keys = [
            key for key in ("appId", "appSecret", "appToken", "tableId")
            if not str(runtime_config.get(key) or "").strip()
        ]
        if missing_keys:
            summary["reason"] = f"config_missing:{','.join(missing_keys)}"
            logger.warning(f"{scene}场景模块回填配置缺失跳过: {summary['reason']}")
            return summary

        if not backfill["overrideExisting"] and not TicketModuleBackfillDao.has_empty(db, scene=scene):
            summary["reason"] = "no_empty_module_tickets_preflight"
            logger.info(f"{scene} 模块回填跳过：无空模块候选")
            return summary

        minutes = int(backfill.get("lookbackMinutes", 20))
        size = int(backfill.get("batchSize", 50))
        if not 1 <= minutes <= 10080 or not 1 <= size <= 100:
            raise ValueError("回看分钟应为 1~10080，批大小应为 1~100")
        summary.update(dryRun=backfill["dryRun"], details=[], planned=0, capped=0, batches=0, limitReached=False)
        records = None
        # 跨批只保留已见工单号，倒序下优先最新的非空模块，禁止旧页再次覆盖。
        seen: set[str] = set()
        while True:
            try:
                if records is None:
                    records = iter(TicketModuleWindowService.iter_recent(
                        runtime_config, ticket_field=backfill["ticketNoField"], module_field=backfill["moduleField"],
                        minutes=minutes, batch_size=size,
                        updated_field=str(backfill.get("updatedAtField") or "").strip(),
                    ))
                rows = list(islice(records, size))
            except Exception as exc:
                logger.error(f"{scene} 回填获取增量失败，已处理批次={summary['batches']} error={exc}")
                if summary["batches"]:
                    raise
                summary["reason"] = f"bitable_query_failed:{exc}"
                return summary
            if not rows:
                break
            summary["scannedRows"] += len(rows)
            module_map = cls._build_module_map_from_records(
                rows, ticket_no_field=backfill["ticketNoField"], module_field=backfill["moduleField"],
            )
            items = {no: value for no, value in module_map["items"].items() if no not in seen}
            if not items:
                continue
            seen.update(items)
            summary["moduleRows"] += len(items)
            summary["skipped"] = False
            cls._process_batch(db, items, scene=scene, config=config, backfill=backfill, summary=summary)
            summary["batches"] += 1
            if summary["limitReached"]:
                logger.warning(f"{scene} 模块回填已达本轮上限，停止翻页，必要时扩大窗口补跑")
                break
        if not summary["moduleRows"]:
            summary["reason"] = "no_module_rows"
        elif not summary["matchedTickets"]:
            summary["reason"] = "no_empty_module_tickets"
        logger.info(
            f"{scene} 模块增量回填完成: dryRun={summary['dryRun']} batches={summary['batches']} "
            f"scanned={summary['scannedRows']} matched={summary['matchedTickets']} "
            f"unresolved={summary['unresolved']} backfilled={summary['backfilled']} "
            f"overwritten={summary['overwritten']} capped={summary['capped']} reason={summary['reason']}"
        )
        return summary

    @classmethod
    def _process_batch(cls, db: Session, items: dict[str, str], *, scene: str, config: dict,
                       backfill: dict, summary: dict) -> None:
        """批量查候选和模块，限额只计可产生变化的单，避免重复窗口耗尽额度。"""
        dry_run = summary["dryRun"]
        limit = backfill["maxTicketsPerRun"]
        pending = []
        try:
            tickets = TicketModuleBackfillDao.candidates(
                db, ticket_nos=list(items), scene=scene, include_existing_modules=backfill["overrideExisting"],
                lock=not dry_run,
            )
            # 数据库可能不区分大小写，工单号仍要求精确命中。
            tickets = [ticket for ticket in tickets if ticket.ticket_no in items]
            summary["matchedTickets"] += len(tickets)
            texts = {items[t.ticket_no] for t in tickets}
            results = TicketSyncFieldMappingService.resolve_backfill_modules(
                db, texts, config.get("moduleMappings") or [],
            ) if texts else {}
            for ticket in tickets:
                text = items[ticket.ticket_no]
                result = results[text]
                detail = {
                    "ticketNo": ticket.ticket_no, "moduleText": text, "matchedBy": result.matched_by,
                    "resolvedModuleId": result.resolved_module_id, "resolvedModuleName": result.resolved_module_name,
                }
                if ticket.module_id is not None and not backfill["overrideExisting"]:
                    summary["conflictSkipped"] += 1
                    detail["result"] = "conflict_skipped"
                elif not result.resolved_module_id:
                    summary["unresolved"] += 1
                    detail["result"] = "unresolved"
                    if summary["unresolved"] <= 5:
                        logger.warning(f"{scene} 模块未解析，跳过: ticket_no={ticket.ticket_no}")
                elif ticket.module_id == result.resolved_module_id:
                    detail["result"] = "same_module_skipped"
                elif limit and summary["planned"] >= limit:
                    summary["capped"] += 1
                    continue
                else:
                    summary["planned"] += 1
                    summary["limitReached"] = bool(limit and summary["planned"] >= limit)
                    if not dry_run:
                        pending.append((cls._build_change(ticket, result, text), detail))
                if result.resolved_module_id:
                    summary["resolved"] += 1
                if len(summary["details"]) < 50:
                    summary["details"].append(detail)
            if not dry_run:
                TicketModuleBackfillDao.update_batch(db, [change for change, _ in pending])
                db.commit()
        except Exception:
            db.rollback()
            raise

        # 联动使用既有逐单行锁、人员池重算和发送去重，不能在模块批量事务内做网络调用。
        replay_failures = []
        for change, detail in pending:
            key = "overwritten" if change.overwrite else "backfilled"
            summary[key] += 1
            detail["result"] = key
            if backfill["replayAssignment"]:
                ticket_id = change.ticket.ticket_id
                try:
                    replayed = TicketAssignmentReplayService.replay_assignment_after_module_fill(
                        db, change.ticket, config=config, full_recompute=change.overwrite,
                    )
                except Exception:
                    # 当前批的模块已经提交。单条分派异常不应阻断同批其他工单的联动。
                    db.rollback()
                    logger.exception(f"模块回填后人员重放失败，跳过该单群推送: ticket_id={ticket_id}")
                    replay_failures.append(ticket_id)
                    continue
                detail["replayed"] = bool(replayed)
                summary["replayed"] += int(bool(replayed))
            if backfill["pushAfterBackfill"]:
                push = cls._push_group_message_after_backfill(
                    db, change.ticket, scene=scene, override_existing=change.overwrite,
                )
                detail["groupPush"] = push
                summary["groupPushed"] += int(bool(push.get("pushed")))
        if replay_failures:
            raise RuntimeError(f"模块已提交，以下工单人员重放失败，请单独补偿: {replay_failures}")

    @staticmethod
    def _build_change(ticket: Ticket, result: ModuleMappingResult, text: str) -> ModuleChange:
        """在锁内快照的副本上写留痕，避免 ORM 自动刷新产生逐条 UPDATE。"""
        overwrite = ticket.module_id is not None
        meta = {
            "moduleText": text, "matchedBy": result.matched_by,
            "resolvedModuleId": result.resolved_module_id, "resolvedModuleName": result.resolved_module_name,
            "backfilledAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "mode": "overwrite" if overwrite else "fill_empty",
        }
        if overwrite:
            meta.update(previousModuleId=ticket.module_id, previousModuleName=str(ticket.module_name or ""))
        extra = dict(ticket.extra_data) if isinstance(ticket.extra_data, dict) else {}
        extra[EXTRA_MODULE_BACKFILL_KEY] = meta
        return ModuleChange(ticket, result.resolved_module_id, result.resolved_module_code or None,
                            result.resolved_module_name or None, extra, overwrite)

    @classmethod
    def _build_module_map_from_records(
        cls,
        records: list[dict[str, Any]],
        *,
        ticket_no_field: str,
        module_field: str,
    ) -> dict[str, Any]:
        """
        从已拉取的表格记录构建 工单号 → 模块文本 映射（纯函数，便于单测）。

        只保留模块列非空的行（空模块行天然不参与回填，防清空系统值）；
        工单号列空的行跳过；同工单号优先最新非空模块（正常业务下工单号唯一）。

        :param records: 飞书记录列表（每条含 fields 字典）。
        :param ticket_no_field: 工单号列名。
        :param module_field: 系统模块列名。
        :return: {"scannedRows": 扫过的总行数, "items": {工单号: 模块文本}}。
        """
        result: dict[str, Any] = {"scannedRows": 0, "items": {}}
        items: dict[str, str] = {}
        for record in records:
            result["scannedRows"] += 1
            fields = record.get("fields") if isinstance(record.get("fields"), dict) else {}
            ticket_no = cls._read_field_text(fields, ticket_no_field)
            module_text = cls._read_field_text(fields, module_field)
            if not ticket_no or not module_text:
                continue
            items.setdefault(ticket_no, module_text)
        result["items"] = items
        return result

    @classmethod
    def _read_field_text(cls, fields: dict[str, Any], field_name: str) -> str:
        """
        从记录 fields 中读指定列的文本值。

        飞书文本列可能是字符串或多段富文本结构（[{text: "..."}]），统一摊平取文本；
        单选列返回选项文本。空值/无法解析返回空串。

        :param fields: 记录字段字典（列名 → 值）。
        :param field_name: 列名。
        :return: 文本值（strip 后）。
        """
        raw = fields.get(field_name)
        if raw is None:
            return ""
        # 多段富文本结构：[{text: "xxx"}, ...]
        if isinstance(raw, list):
            parts = []
            for segment in raw:
                if isinstance(segment, dict) and segment.get("text") is not None:
                    parts.append(str(segment.get("text") or ""))
                elif isinstance(segment, str):
                    parts.append(segment)
            return "".join(parts).strip()
        if isinstance(raw, dict):
            # 单选等结构：{"text": "xxx"} 兜底
            return str(raw.get("text") or "").strip()
        return str(raw).strip()

    @classmethod
    def _push_group_message_after_backfill(
        cls, db: Session, ticket: Ticket, *, scene: str, override_existing: bool
    ) -> dict[str, Any]:
        """
        模块回填/覆盖成功后尝试自动群推送（复用现有推送链路全部门槛）。

        实现过程：
        1. 按回填场景映射群推送场景开关键（snow_pull→sendAfterSnowPull、sg_pull→sendAfterSgPull），
           复用群推送服务统一的场景判定（未对场景启用的开关直接跳过）；
        2. 调 send_auto_group_message_once 完整推送链路：autoPushCondition 条件、
           自动化范围判定、并发锁、"发送一次"去重、锚点写入全部沿用现有实现——
           已发送过的工单不会重复发（用户拍板第 5 点不做新幂等键，沿用现有去重）；
        3. 推送失败/跳过只记日志与留痕进返回值，不影响回填主链路与本轮其余工单。

        注意：调用前需保证 ticket 内存实体已刷新为最新模块（回填方法已同步内存实体）；
        replayAssignment 重放若复写了人员，需在其 commit 之后调用（主循环顺序已保证）。

        :param db: 同步数据库会话。
        :param ticket: 模块已回填的工单 ORM 实体（内存 module_id/module_name 已是最新）。
        :param scene: 回填场景（snow_pull/sg_pull）。
        :param override_existing: 本轮是否为覆盖模式（仅留痕日志区分，推送链路无差别）。
        :return: 推送结果摘要 {"pushed": 是否实际推送成功, "skipReason": 跳过原因}。
        """

        push_result: dict[str, Any] = {"pushed": False, "skipReason": ""}
        try:
            config = TicketSyncConfigService.load_sync_config_sync(db)
            group_config = config.get("groupPush") if isinstance(config.get("groupPush"), dict) else {}
            # 场景开关：回填场景直接复用群推送场景判定（snow_pull/sg_pull 键已在映射表内）
            if not TicketSyncGroupPushService._should_send_group_push_for_scene(group_config, scene):
                push_result["skipReason"] = f"群推送未对场景 {scene} 启用"
                logger.info(f"模块回填后群推送跳过: ticket_no={ticket.ticket_no}, reason={push_result['skipReason']}")
                return push_result
            extra_data = dict(ticket.extra_data or {}) if isinstance(ticket.extra_data, dict) else {}
            meta = TicketSyncGroupPushService.build_meta(extra_data)
            result, refreshed_ticket, _meta = TicketSyncGroupPushService.send_auto_group_message_once(
                db,
                ticket=ticket,
                meta=meta,
                group_config=group_config,
                scene=scene,
                update_by="system",
            )
            skipped = bool(result.get("skipped"))
            push_result["skipReason"] = str(result.get("skipReason") or ("skipped" if skipped else ""))
            if not skipped:
                push_success = int(result.get("pushSuccessCount") or 0)
                app_success = int(result.get("chatSuccessCount") or 0)
                push_result["pushed"] = push_success > 0 or app_success > 0
                # 刷新后的工单实体（发送状态/锚点已落库）回写调用方，供后续轮次读到最新留痕
                if refreshed_ticket is not None:
                    ticket.extra_data = refreshed_ticket.extra_data
            mode_text = "覆盖" if override_existing else "补空"
            logger.info(
                f"模块回填后群推送完成: ticket_no={ticket.ticket_no}, mode={mode_text}, "
                f"pushed={push_result['pushed']}, skip_reason={push_result['skipReason'] or '-'}"
            )
        except Exception as exc:
            # 推送失败不影响回填主链路：仅告警留痕
            push_result["skipReason"] = f"push_failed: {exc}"
            logger.warning(f"模块回填后群推送失败(不影响回填): ticket_no={ticket.ticket_no}, error={exc}")
        return push_result

    @classmethod
    def _resolve_runtime_config(cls, config: dict[str, Any], backfill: dict[str, Any]) -> dict[str, Any]:
        """
        合并回填运行时数据源表配置：独立配置优先，bitableCommon/feishuAuth 兜底。

        合并语义与回写段 _resolve_runtime_config 一致（该段要求业务段存在于总配置，
        这里按同一优先级手工拼装）。

        :param config: 全局同步配置。
        :param backfill: 模块回填配置段。
        :return: 运行时配置（appToken/tableId/appId/appSecret）。
        """
        feishu_auth = config.get("feishuAuth") if isinstance(config.get("feishuAuth"), dict) else {}
        bitable_common = config.get("bitableCommon") if isinstance(config.get("bitableCommon"), dict) else {}
        runtime = {
            "appToken": str(backfill.get("appToken") or "").strip(),
            "tableId": str(backfill.get("tableId") or "").strip(),
        }
        # 公共段兜底（独立配置优先）
        for key in ("appToken", "tableId"):
            if not runtime[key] and str(bitable_common.get(key) or "").strip():
                runtime[key] = str(bitable_common.get(key) or "").strip()
        for key in ("appId", "appSecret"):
            value = str(backfill.get(key) or "").strip()
            if not value and str(bitable_common.get(key) or "").strip():
                value = str(bitable_common.get(key) or "").strip()
            if not value and str(feishu_auth.get(key) or "").strip():
                value = str(feishu_auth.get(key) or "").strip()
            runtime[key] = value
        return runtime
