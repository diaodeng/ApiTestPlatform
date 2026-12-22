"""
ServiceNow 拉取回写飞书多维表格子服务。

职责：SN 同步链路入库成功后的延后后处理阶段，把工单变更反向回写到目标多维表格——
按配置的自定义字段（如工单编号列）反查目标记录，查到则按字段映射 diff 后更新，
查不到且允许新增时创建记录；查到的记录 ID 会缓存回工单 extra_data 加速下次回写。

设计要点：
- 挂载点：TicketSyncPostProcessService.execute_deferred_sync_post_process 尾部（snow_pull 场景门控）。
  延后后处理只在快照哈希变化时派发，天然满足"全部同步变更单"触发口径，无需额外去重。
- 防环硬规则：更新前先读记录现值逐字段 diff，无差异不写（PUT 不发出）；
  目标表若同时是 bitablePull 源表，INC/SCTASK 号段默认在 bitablePull 的 skipNumberPrefixes 内，不会回环。
- 类型感知写入：按字段元数据（query_bitable_fields）把内部值转换为飞书写入格式——
  text 直写、single_select 走 valueMap 匹配选项文本、user 解析 open_id、date 转毫秒时间戳。
- 人员口径（用户拍板）：人员字段写 open_id；邮箱优先（emailField 配置的内部字段），
  邮箱解析不到退回姓名匹配群成员缓存，再不行跳过该字段并告警，不阻断整条回写。
- 失败口径：写失败仅告警不重试；定位失败、冲突、权限拒绝或未知状态均不当作不存在。
- 缓存验证：field_match 校验编号；record_id 的同目标缓存允许编号不同，legacy 缓存仍校验编号。
- 留痕即提交：短事务锁定最新 JSON 并合并回写域；无差异和后续更新失败仍保存已确认的定位。
- dryRun：只计算差异，不上传附件、不写目标记录、不写缓存或数据库留痕。
- 全异步：后处理执行层已入 Celery/本地线程池，本服务统一用异步主方法。
"""
import asyncio
import json
from datetime import datetime
from typing import Any

from modules.ticket.dao.ticket_bitable_writeback_dao import TicketBitableWritebackDao
from modules.ticket.dao.ticket_feishu_group_member_dao import TicketFeishuGroupMemberDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.entity.domain.ticket_bitable_record import BitableTarget
from modules.ticket.service.sync.ticket_bitable_attachment_writeback_service import (
    TicketBitableAttachmentWritebackService,
)
from modules.ticket.service.sync.ticket_bitable_record_locator_service import (
    TicketBitableRecordLocatorService,
)
from modules.ticket.service.sync.ticket_bitable_record_service import BitableRecordService
from modules.ticket.service.sync.ticket_resolution_service import ResolutionLookup, TicketResolutionService
from modules.ticket.service.sync.ticket_sync_condition_evaluator import evaluate_ticket_condition
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from modules.ticket.util.ticket_assignment_identity_util import read_final_assignment_identity
from modules.ticket.util.ticket_bitable_writeback_util import (
    read_ticket_field_text,
    read_ticket_field_value,
    resolve_ticket_bitable_writeback_runtime_config,
)
from modules.ticket.util.ticket_feishu_bitable_util import FeishuBitableUtil
from utils.log_util import logger


class TicketSnowBitableWritebackService:
    """SN 工单变更回写多维表格：查到更新、查不到新增（可配置/dryRun/类型感知）。"""

    # 回写结果写入工单 extra_data 的键（记录缓存 + 最近回写留痕）
    EXTRA_WRITEBACK_KEY = "snow_bitable_writeback"

    # 新增前二次确认窗口（秒）：窗口内已有成功新增留痕则拒绝再建（防极端情况连续建行）
    RECENT_CREATE_GUARD_WINDOW_SEC = 600
    # 回写后补发飞书链接回帖的留痕标记键（extra_data.snow_bitable_writeback 内布尔值）：
    # 每张工单只补一次（首轮推送时链接必然未生成，回写拿到链接后话题内补一条）
    FEISHU_LINK_REPLIED_KEY = "feishuLinkReplied"

    @classmethod
    def writeback_for_ticket(cls, db, ticket: Ticket, *, sync_scene: str) -> dict[str, Any]:
        """
        回写同步门面（供延后后处理的同步执行层调用）。

        兼容两种调用环境（参照 AI 分析服务 dual-mode 手法）：
        - 后台线程（Celery worker/本地后台任务，无运行中事件循环）：直接 asyncio.run；
        - 事件循环内（FastAPI 线程池包装误入等极端场景）：借独立线程驱动，避免嵌套 asyncio.run 报错。

        注意：db 为同步 Session，协程内只做同步 DAO 查询与飞书异步外发，无 AsyncSession 参与。

        :param db: 同步数据库会话。
        :param ticket: 已入库工单 ORM 实体。
        :param sync_scene: 同步触发场景。
        :return: 回写结果摘要。
        """
        import asyncio
        import concurrent.futures

        async def _run() -> dict[str, Any]:
            return await cls.writeback_for_ticket_async(db, ticket, sync_scene=sync_scene)

        try:
            asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(_run())
        # 事件循环已运行：借独立线程驱动协程，避免在循环内嵌套 asyncio.run
        with concurrent.futures.ThreadPoolExecutor(max_workers=1) as executor:
            return executor.submit(lambda: asyncio.run(_run())).result(timeout=60)

    @classmethod
    async def writeback_for_ticket_async(
        cls, db, ticket: Ticket, *, sync_scene: str, only_fields: frozenset[str] | None = None,
    ) -> dict[str, Any]:
        """
        对单张工单执行回写（延后后处理挂点入口）。

        实现过程：
        1. 读全局同步配置取 snowPull.bitableWriteback 段，enabled=false 直接跳过；
        2. 合并运行时目标表配置（独立配置优先，bitableCommon/feishuAuth 兜底）；
        3. condition 表达式判定触发范围（解析失败按不命中处理并告警，防表达式错误放大写入面）；
        4. 定位目标记录：record_id 模式优先用工单缓存记录 ID，field_match 模式按自定义字段反查；
        5. 按字段映射构造写入值 → 与记录现值 diff → 有差异且非 dryRun 才 PUT/POST；
        6. 结果留痕到工单 extra_data（记录 ID 缓存 + 最近回写摘要），失败仅告警。

        :param db: 数据库会话（延后后处理执行层传入的同步会话）。
        :param ticket: 已入库工单 ORM 实体。
        :param sync_scene: 同步触发场景（本服务仅在 snow_pull 场景被调用）。
        :return: 回写结果摘要（skipped/updated/created/failed/dryRun + 明细）。
        """
        summary: dict[str, Any] = {
            "skipped": True,
            "updated": False,
            "created": False,
            "dryRun": False,
            "reason": "",
        }
        config = TicketSyncConfigService.load_sync_config_sync(db)
        # 场景感知取回写段：snow_pull 用 snowPull.bitableWriteback，sg_pull 用 sgPull.bitableWriteback
        # （SG 拉取复用 SN 回写模式：查到更新/查不到新增，配置结构同构）
        if sync_scene == "sg_pull":
            scene_config = config.get("sgPull") if isinstance(config.get("sgPull"), dict) else {}
            writeback = TicketSyncConfigService.normalize_sg_otrs_pull_config(scene_config).get("bitableWriteback")
            if not isinstance(writeback, dict):
                writeback = TicketSyncConfigService.normalize_service_now_bitable_writeback_config(None)
        else:
            snow_pull = config.get("snowPull") if isinstance(config.get("snowPull"), dict) else {}
            writeback = (
                snow_pull.get("bitableWriteback")
                if isinstance(snow_pull.get("bitableWriteback"), dict)
                else TicketSyncConfigService.normalize_service_now_bitable_writeback_config(None)
            )
        if not writeback.get("enabled"):
            return summary
        mappings = writeback.get("fieldMappings") or []
        decision = (ticket.extra_data or {}).get("internal_status_sync") or {}
        event_id = decision.get("writebackId") if decision.get("writebackAllowed") else None
        if only_fields is not None:
            # 对账与时钟刷新只能更新已有行的指定列，不能触发建行、附件或消息。
            mappings = [row for row in mappings if row.get("ticketField") in only_fields]
            writeback = {**writeback, "fieldMappings": mappings, "createWhenMissing": False}
        if not mappings:
            summary["reason"] = "fieldMappings_empty"
            return summary

        condition_reason = cls.condition_skip_reason(ticket, writeback)
        if condition_reason:
            summary["reason"] = condition_reason
            return summary

        runtime_config = resolve_ticket_bitable_writeback_runtime_config(config, writeback)
        has_target = all(
            str(runtime_config.get(key) or "").strip() for key in ("appToken", "tableId")
        )
        if not has_target:
            summary["reason"] = "missing_app_token_or_table_id"
            logger.warning(f"SN回写跳过: 目标表配置不完整, ticket_no={ticket.ticket_no}")
            return summary

        target = BitableTarget.from_config(runtime_config)
        dry_run = bool(writeback.get("dryRun"))
        summary["dryRun"] = dry_run
        record_id = ""

        try:
            # 步骤1：定位目标记录并复用定位器已读字段，避免重复 GET。
            if not target.app_id or not target.app_secret:
                summary["reason"] = "missing_app_id_or_secret"
                return summary
            lookup = writeback.get("lookup") if isinstance(writeback.get("lookup"), dict) else {}
            lookup_field = str(lookup.get("bitableField") or "工单编号").strip()
            lookup_value = cls._read_ticket_field_text(ticket, str(lookup.get("ticketField") or "ticket_no"))
            if not lookup_field or not lookup_value:
                summary["reason"] = "lookup_field_or_value_missing"
                return summary
            request = TicketBitableRecordLocatorService.build_request(ticket, str(ticket.ticket_id), lookup_value)
            async with BitableRecordService(target) as service:
                located = await TicketBitableRecordLocatorService.locate_records(
                    service=service, lookup={**lookup, "bitableField": lookup_field}, requests=[request]
                )
            if request.key in located.failures:
                summary["reason"] = located.failures[request.key] or "lookup_failed_no_create"
                return summary
            if request.key in located.conflicts:
                summary["reason"] = "lookup_conflict_no_create"
                return summary
            located_match = located.matches.get(request.key)
            if located_match is None and request.key not in located.missing:
                summary["reason"] = "lookup_failed_no_create"
                return summary
            record_id = located_match.record_id if located_match is not None else ""
            if located_match is not None and located_match.shared_url:
                summary["recordUrl"] = located_match.shared_url

            # 写入资格及原附件先确认：被新增护栏拦截时不产生附件上传副作用。
            # current_fields 同时是"仅填空"（fillIfEmpty）判定依据：目标列已有值时该映射跳过写入。
            current_fields = dict(located_match.fields) if located_match is not None else {}
            if not dry_run and any(m.get("ticketField") == "resolved_at" for m in mappings):
                TicketResolutionService.fill_missing(db, [ResolutionLookup(ticket, mappings, [current_fields])])
            if not record_id:
                if not bool(writeback.get("createWhenMissing")):
                    summary["reason"] = "record_not_found_and_create_disabled"
                    return summary
                duplicate_note = cls._check_recent_create_guard(ticket)
                if duplicate_note:
                    summary["reason"] = duplicate_note
                    logger.warning(f"SN回写新增拦截: ticket_no={ticket.ticket_no}, reason={duplicate_note}")
                    return summary
                # 新建记录的附件列当前为空；创建资格与重复守卫已在此之前通过。
                current_fields = {
                    str(mapping.get("bitableField") or "").strip(): []
                    for mapping in mappings
                    if str(mapping.get("valueType") or "").strip().lower() == "attachment"
                    and str(mapping.get("bitableField") or "").strip()
                }

            # 步骤2：字段元数据（类型感知写入依据）；附件列缺元数据时禁止上传。
            field_meta = await cls._load_field_meta_async(runtime_config)

            # 步骤3：按映射构造写入值（值缺失/转换失败的映射跳过并告警）
            write_fields, build_notes = await cls.build_write_fields_async(
                db=db,
                runtime_config=runtime_config,
                writeback=writeback,
                ticket=ticket,
                field_meta=field_meta,
                current_fields=current_fields,
                sync_config=config,
                dry_run=dry_run,
                sync_scene=sync_scene,
                is_create=not record_id,
            )
            if any(m.get("ticketField") == "resolved_at" and m.get("clearWhenEmpty") for m in mappings):
                summary["resolutionClearId"] = TicketResolutionService.clear_id(ticket.extra_data or {})
            if event_id and any(
                row.get("ticketField") == "status" and row.get("bitableField") in write_fields for row in mappings
            ):
                summary["statusDecisionId"] = event_id
            if build_notes:
                summary["buildNotes"] = build_notes
            if not write_fields:
                summary["reason"] = summary.get("reason") or "no_writable_fields"
                return summary

            if record_id:
                # 步骤4a：更新路径——先读现值 diff，无差异不写（防环硬规则）
                diff_fields = cls.diff_fields(write_fields, current_fields)
                if not diff_fields:
                    summary["skipped"] = False
                    summary["reason"] = "no_diff"
                    return summary
                if dry_run:
                    summary["skipped"] = False
                    summary["reason"] = "dry_run"
                    summary["wouldUpdate"] = {key: diff_fields[key] for key in diff_fields}
                    logger.info(
                        f"SN回写演练(将更新): ticket_no={ticket.ticket_no}, record_id={record_id}, "
                        f"字段={json.dumps(summary['wouldUpdate'], ensure_ascii=False, default=str)}"
                    )
                    return summary
                try:
                    await TicketSyncNotifyService.update_bitable_record_fields_async(
                        config=runtime_config, record_id=record_id, fields=diff_fields,
                    )
                except Exception:
                    # 飞书整笔多字段更新失败时，已定位的客户状态独立补偿；保留原失败摘要。
                    customer_fields = {
                        row.get("bitableField"): diff_fields[row.get("bitableField")]
                        for row in mappings
                        if str(row.get("ticketField") or "").replace(".", "_").casefold() in {
                            "customerexternalstatus", "external_field_mapping_customerexternalstatus",
                        } and row.get("bitableField") in diff_fields
                    }
                    if customer_fields and len(customer_fields) < len(diff_fields):
                        try:
                            await TicketSyncNotifyService.update_bitable_record_fields_async(
                                config=runtime_config, record_id=record_id, fields=customer_fields,
                            )
                            logger.info(f"客户状态独立补偿成功: ticket_no={ticket.ticket_no}")
                        except Exception as exc:
                            logger.warning(f"客户状态独立补偿失败: ticket_no={ticket.ticket_no}, error={exc}")
                    raise
                summary["skipped"] = False
                summary["updated"] = True
                summary["recordId"] = record_id
                # 定位结果已携带分享链接；仅缺链接时补查，不重复读取记录字段。
                if only_fields is None and not summary.get("recordUrl"):
                    summary["recordUrl"] = await cls._resolve_record_shared_url_async(
                        runtime_config=runtime_config, record_id=record_id
                    )
                logger.info(
                    f"SN回写更新成功: ticket_no={ticket.ticket_no}, record_id={record_id}, "
                    f"字段={list(diff_fields.keys())}"
                )
            else:
                # 步骤4b：新增资格已在附件处理前确认。
                if dry_run:
                    summary["skipped"] = False
                    summary["reason"] = "dry_run"
                    summary["wouldCreate"] = write_fields
                    logger.info(
                        f"SN回写演练(将新增): ticket_no={ticket.ticket_no}, "
                        f"字段={json.dumps(write_fields, ensure_ascii=False, default=str)}"
                    )
                    return summary
                response = await TicketSyncNotifyService.create_bitable_record_async(
                    config=runtime_config,
                    fields=write_fields,
                )
                data = response.get("data") if isinstance(response.get("data"), dict) else {}
                record = data.get("record") if isinstance(data.get("record"), dict) else {}
                new_record_id = str(record.get("record_id") or "").strip()
                summary["skipped"] = False
                summary["created"] = True
                summary["recordId"] = new_record_id
                record_id = new_record_id
                # 新增路径同样补查记录分享链接留痕（失败不影响主链路）
                if new_record_id:
                    summary["recordUrl"] = await cls._resolve_record_shared_url_async(
                        runtime_config=runtime_config, record_id=new_record_id
                    )
                logger.info(f"SN回写新增成功: ticket_no={ticket.ticket_no}, record_id={new_record_id or '-'}")
            # 回写拿到飞书链接后话题内补发链接消息（幂等，失败不影响主链路）：
            # 首轮群推送先于回写时 feishuRecordUrl 必为空，这里兜底补一条直达链接
            if only_fields is None:
                await cls._send_feishu_link_reply_async(
                    db, ticket, record_url=str(summary.get("recordUrl") or ""), summary=summary
                )
            return summary
        except Exception as exc:
            # 失败口径（用户拍板）：仅告警不重试，下轮快照变化自然重试
            logger.warning(f"SN回写失败(仅告警不重试): ticket_no={ticket.ticket_no}, error={exc}")
            summary["reason"] = f"writeback_failed: {exc}"
            return summary
        finally:
            # 仅保存本轮定位或创建已确认的 ID；演练模式不写缓存和数据库。
            if record_id and not dry_run and (
                only_fields is None or summary.get("statusDecisionId") or summary.get("resolutionClearId")
            ):
                cls._attach_ticket_audit(db, ticket, summary, record_id=record_id, target=target)

    @classmethod
    async def writeback_existing_field_async(
        cls,
        *,
        config: dict[str, Any],
        ticket: Ticket,
        bitable_field: str,
        value: str | None,
        dry_run: bool,
    ) -> dict[str, Any]:
        """只更新已存在记录的指定字段，不创建记录或触发附件、审计和通知链路。"""
        snow_pull = config.get("snowPull") if isinstance(config.get("snowPull"), dict) else {}
        writeback = snow_pull.get("bitableWriteback") if isinstance(snow_pull.get("bitableWriteback"), dict) else {}
        runtime_config = resolve_ticket_bitable_writeback_runtime_config(config, writeback)
        if not all(str(runtime_config.get(key) or "").strip() for key in ("appToken", "tableId")):
            return {"skipped": True, "reason": "missing_bitable_target"}
        if not bitable_field.strip():
            return {"skipped": True, "reason": "missing_bitable_field"}
        try:
            fields = await TicketSyncNotifyService.query_bitable_fields_async(runtime_config)
        except Exception as exc:
            logger.warning(f"SN SLA 定向回写读取字段元数据失败，安全跳过: field={bitable_field}, error={exc}")
            return {"skipped": True, "reason": "field_metadata_failed"}
        field_meta = next(
            (
                item for item in fields
                if isinstance(item, dict) and str(item.get("field_name") or "").strip() == bitable_field
            ),
            None,
        )
        if not field_meta:
            return {"skipped": True, "reason": "target_field_missing"}
        # 目标列类型白名单：文本(1)直写、单选(3)经选项校验后写入（2026-12-17 客户状态列即单选，
        # 旧逻辑只认文本导致对账客户状态回写被静默拦截）；其余类型仍拒绝。
        field_type = str(field_meta.get("type"))
        if field_type not in {"1", "3"}:
            return {"skipped": True, "reason": "target_field_type_unsupported"}
        target = BitableTarget.from_config(runtime_config)
        if not target.app_id or not target.app_secret:
            return {"skipped": True, "reason": "missing_app_id_or_secret"}
        lookup = writeback.get("lookup") if isinstance(writeback.get("lookup"), dict) else {}
        lookup_field = str(lookup.get("bitableField") or "工单编号").strip()
        lookup_value = cls._read_ticket_field_text(ticket, str(lookup.get("ticketField") or "ticket_no"))
        if not lookup_field or not lookup_value:
            return {"skipped": True, "reason": "lookup_field_or_value_missing"}
        request = TicketBitableRecordLocatorService.build_request(ticket, str(ticket.ticket_id), lookup_value)
        try:
            async with BitableRecordService(target) as service:
                located = await TicketBitableRecordLocatorService.locate_records(
                    service=service, lookup={**lookup, "bitableField": lookup_field}, requests=[request]
                )
        except InterruptedError:
            raise
        except Exception:
            return {"skipped": True, "reason": "lookup_failed_no_create"}
        if request.key in located.failures:
            return {"skipped": True, "reason": located.failures[request.key] or "lookup_failed_no_create"}
        if request.key in located.conflicts:
            return {"skipped": True, "reason": "lookup_conflict_no_create"}
        match = located.matches.get(request.key)
        if match is None:
            missing_reason = "record_not_found" if request.key in located.missing else "lookup_failed_no_create"
            return {"skipped": True, "reason": missing_reason}
        record_id, current_fields = match.record_id, match.fields
        # 飞书可能省略空列，列存在性和类型由上面的字段元数据确认。
        current_value = current_fields.get(bitable_field)
        target_value: Any = value
        # 单选列(3)：写入前校验目标值在选项集合内（None 清空除外），不命中即跳过并留痕，
        # 与通用链路 _convert_single_select 的拦截口径一致。
        if field_type == "3" and target_value is not None:
            choices = (
                (field_meta.get("property") or {}).get("options")
                if isinstance(field_meta.get("property"), dict)
                else None
            )
            choice_names = {
                str(choice.get("name") or "").strip()
                for choice in (choices or [])
                if isinstance(choice, dict)
            }
            target_text_raw = str(target_value).strip()
            if choice_names and target_text_raw not in choice_names:
                logger.warning(
                    f"SN定向回写单选值不在目标表选项集合，跳过写入: field={bitable_field}, "
                    f"value={target_text_raw!r}, ticket_no={getattr(ticket, 'ticket_no', '-')}"
                )
                return {"skipped": True, "reason": "single_select_option_missing"}
            target_value = target_text_raw
        current_text = cls._scalar_text(current_value)
        # None 代表明确清空；飞书文本列清空使用空字符串。
        target_text = "" if target_value is None else str(target_value)
        if current_text == target_text:
            return {"skipped": False, "reason": "no_diff", "recordId": record_id}
        if dry_run:
            return {
                "skipped": False, "dryRun": True, "reason": "dry_run",
                "recordId": record_id, "wouldUpdate": {bitable_field: target_text},
            }
        await TicketSyncNotifyService.update_bitable_record_fields_async(
            config=runtime_config, record_id=record_id, fields={bitable_field: target_text}
        )
        return {"skipped": False, "updated": True, "recordId": record_id}

    @staticmethod
    def condition_skip_reason(ticket: Ticket, writeback: dict[str, Any]) -> str:
        """统一回写条件判定，表达式为空允许，求值失败按不命中处理。"""
        condition = str(writeback.get("condition") or "").strip()
        if not condition:
            return ""
        try:
            if hasattr(ticket, "__table__"):
                ticket_fields = {c.name: getattr(ticket, c.name, None) for c in ticket.__table__.columns}
            else:
                ticket_fields = dict(getattr(ticket, "__dict__", {}) or {})
            return "" if evaluate_ticket_condition(condition, ticket_fields) else "condition_not_matched"
        except Exception as exc:
            logger.warning(f"SN回写条件表达式求值失败: ticket_no={ticket.ticket_no}, error={exc}")
            return "condition_eval_failed"

    @classmethod
    async def _load_field_meta_async(cls, runtime_config: dict[str, Any]) -> dict[str, dict[str, Any]]:
        """
        拉取目标表字段元数据（字段名 → {type, property}），失败返回空表按文本兜底。
        """
        try:
            fields = await TicketSyncNotifyService.query_bitable_fields_async(runtime_config)
        except Exception as exc:
            logger.warning(f"SN回写字段元数据拉取失败按文本兜底: error={exc}")
            return {}
        return {
            str(item.get("field_name") or "").strip(): item
            for item in fields
            if isinstance(item, dict) and str(item.get("field_name") or "").strip()
        }

    @classmethod
    async def build_write_fields_async(
        cls,
        *,
        db,
        runtime_config: dict[str, Any],
        writeback: dict[str, Any],
        ticket: Ticket,
        field_meta: dict[str, dict[str, Any]],
        current_fields: dict[str, Any] | None = None,
        sync_config: dict[str, Any] | None = None,
        dry_run: bool = False,
        sync_scene: str = "",
        is_create: bool = False,
    ) -> tuple[dict[str, Any], list[str]]:
        """
        按字段映射把内部工单值转换成飞书写入格式。

        fillIfEmpty 映射（模块列等对端人工维护口径，用户拍板 2026-12-17）：目标列已有
        非空值时跳过该字段写入（系统不覆盖表格人工值），仅目标列为空时才写入系统值；
        跳过记入 notes 供留痕。新增路径（目标列尚未建立）不消费现值，fillIfEmpty 不生效。

        SN/SG 研发状态只消费本轮决策；飞书已有值默认受保护。
        """
        write_pairs: list[tuple[str, Any]] = []
        notes: list[str] = []
        for mapping in writeback.get("fieldMappings") or []:
            bitable_field = str(mapping.get("bitableField") or "").strip()
            ticket_field = str(mapping.get("ticketField") or "").strip()
            value_type = str(mapping.get("valueType") or "text").strip()
            # 已有配置可能仍把数字列配置为文本。按真实列类型转换，避免整条回写被拒。
            if value_type == "text" and str((field_meta.get(bitable_field) or {}).get("type")) == "2":
                value_type = "number"
            # 超链接列（飞书 type=15/Url）同款自动升级：文本直写 URL 字符串不会变超链，
            # 必须对象形态 {"link", "text"}，按真实列类型升级避免用户漏配写入类型。
            if value_type == "text" and str((field_meta.get(bitable_field) or {}).get("ui_type") or "") == "Url":
                value_type = "url"
            raw_value = cls._read_ticket_field_value(ticket, ticket_field)
            if ticket_field == "resolved_at" and sync_scene in ("snow_pull", "sg_pull"):
                extra = ticket.extra_data or {}
                facts = extra.get("external_field_mapping") or {}
                occupied = cls._scalar_text((current_fields or {}).get(bitable_field))
                if raw_value is None:
                    if not TicketResolutionService.clear_id(extra):
                        notes.append(f"{bitable_field}: 无重开事件，保留表格解决时间")
                        continue
                elif occupied or facts.get("handlingRequired") is not False:
                    notes.append(f"{bitable_field}: 解决时间仅在确认无需处理且表格为空时补写")
                    continue
            if sync_scene in ("snow_pull", "sg_pull") and ticket_field == "status":
                state = (ticket.extra_data or {}).get("internal_status_sync") or {}
                previous = (ticket.extra_data or {}).get("snow_bitable_writeback") or {}
                consumed = bool(state.get("writebackId") and state["writebackId"] == previous.get("statusDecisionId"))
                occupied = cls._scalar_text((current_fields or {}).get(bitable_field))
                # 有值的研发列只接受本轮明确授权的变更。无审计的历史记录也只补空。
                if not is_create and occupied and (
                    consumed or not state.get("writebackAllowed") or state.get("targetInternalStatus") != raw_value
                ):
                    notes.append(f"{bitable_field}: 统一策略保护已有研发状态")
                    continue
            if value_type != "attachment" and (
                raw_value is None or (isinstance(raw_value, str) and not raw_value.strip())
            ):
                # 空值清空开关（clearWhenEmpty，2026-12-20）：内部字段无值且目标列有值时写 null
                # 清空表格单元格（解决时间 reopen 清空等"表格随 DB 撤回"口径）；目标列本就无值时
                # 无事可做跳过。仅 date/text 类型支持；新增行豁免（新行目标列尚不存在，无需清）。
                if (
                    bool(mapping.get("clearWhenEmpty"))
                    and value_type in {"date", "text", "number"}
                    and not is_create
                    and cls._scalar_text((current_fields or {}).get(bitable_field))
                ):
                    write_pairs.append((bitable_field, None))
                    continue
                notes.append(f"{bitable_field}: 内部字段 {ticket_field} 无值跳过")
                continue
            # 仅填空映射：目标列现值非空（系统值已回写过或人工已填）时跳过，不覆盖对端值。
            # 新增路径的 current_fields 只含附件空列构造，非附件字段取不到现值 → 天然不拦截。
            if (
                bool(mapping.get("fillIfEmpty"))
                and cls._scalar_text((current_fields or {}).get(bitable_field))
            ):
                notes.append(f"{bitable_field}: 目标列已有值仅填空跳过")
                continue
            try:
                if value_type == "single_select":
                    converted = cls._convert_single_select(raw_value, mapping, bitable_field, field_meta)
                elif value_type == "user":
                    converted = await cls._convert_user_async(
                        db=db,
                        runtime_config=runtime_config,
                        ticket=ticket,
                        mapping=mapping,
                        raw_value=raw_value,
                    )
                elif value_type == "number":
                    converted = int(raw_value)
                elif value_type == "date":
                    converted = cls._convert_date(raw_value)
                elif value_type == "url":
                    converted = cls._convert_url(raw_value, mapping, ticket)
                elif value_type == "attachment":
                    plan = TicketBitableAttachmentWritebackService.build_plan(
                        ticket, bitable_field, field_meta, (current_fields or {}).get(bitable_field)
                    )
                    if dry_run:
                        # 预览只含待追加清单，不伪造 token，也不下载或上传。
                        if plan.pending:
                            write_pairs.append((bitable_field, {
                                "wouldAppend": [{"name": item.name, "size": item.size} for item in plan.pending],
                                "existingCount": len(plan.existing_tokens),
                            }))
                        continue
                    converted = await TicketBitableAttachmentWritebackService.convert(
                        ticket=ticket, bitable_field=bitable_field, plan=plan,
                        sync_config=sync_config or {}, runtime_config=runtime_config,
                    )
                else:
                    converted = str(raw_value)
            except Exception as exc:
                notes.append(f"{bitable_field}: 转换失败跳过({exc})")
                continue
            if converted is None:
                # 人员解析不到等软失败：跳过该字段并留痕（用户拍板口径）
                notes.append(f"{bitable_field}: 解析不到写入值跳过")
                continue
            # 多选列感知：目标列元数据为 MultiSelect（type=4）时写入值必须包成列表，
            # 文本直写会被飞书 MultiSelectFieldConvFail 整条拒绝（连累其余字段一起丢）；
            # 人员字段本身就是 [{"id": ...}] 列表形态，不在包装范围。
            converted = cls._wrap_multiselect_if_needed(bitable_field, converted, field_meta)
            write_pairs.append((bitable_field, converted))
        return dict(write_pairs), notes

    @classmethod
    def _wrap_multiselect_if_needed(
        cls,
        bitable_field: str,
        converted: Any,
        field_meta: dict[str, dict[str, Any]],
    ) -> Any:
        """
        目标列是 MultiSelect 时把写入值包装为列表形态（飞书多选列写入契约）。

        实现过程：查字段元数据 type（飞书 4=MultiSelect）；
        - 命中且当前值不是列表 → 包成单元素列表（如 "SG FOOD" → ["SG FOOD"]）；
        - 命中且已是列表（人员字段 [{"id":...}] 等结构） → 原样返回不二次包装；
        - 无元数据（拉取失败按文本兜底场景） → 原样返回，保持存量灰度兼容。
        """
        meta = field_meta.get(bitable_field)
        if not meta:
            return converted
        field_type = meta.get("type")
        # 元数据 type 可能是数字 4 或字符串 "4"/"MultiSelect"，宽松兼容
        type_tokens = {str(field_type), str(meta.get("type_name") or "")}
        if not (type_tokens & {"4", "MultiSelect", "MULTI_SELECT"}):
            return converted
        if isinstance(converted, list):
            return converted
        return [converted]

    @classmethod
    def _convert_single_select(
        cls,
        raw_value: Any,
        mapping: dict[str, Any],
        bitable_field: str,
        field_meta: dict[str, dict[str, Any]],
    ) -> str | None:
        """
        单选字段转换：内部值经 valueMap 映射为选项文本。

        映射结果与目标表实际选项集合（字段元数据）双向校验：
        映射文本不在选项集合时告警返回 None（飞书会直接报错，提前拦截）；
        无元数据时只按 valueMap 映射放行（存量灰度兼容）。
        """
        value_map = mapping.get("valueMap") if isinstance(mapping.get("valueMap"), dict) else {}
        text = str(value_map.get(str(raw_value).strip()) or "").strip()
        if not text:
            # 无映射条目时回退原值（配置者可能直接用与选项一致的内部值）
            text = str(raw_value).strip()
        meta = field_meta.get(bitable_field)
        if meta:
            choices = (
                (meta.get("property") or {}).get("options")
                if isinstance(meta.get("property"), dict)
                else None
            )
            if isinstance(choices, list) and choices:
                choice_names = {
                    str(choice.get("name") or "").strip()
                    for choice in choices
                    if isinstance(choice, dict)
                }
                if text not in choice_names:
                    logger.warning(
                        f"SN回写单选值不在目标表选项集合: field={bitable_field}, text={text}, "
                        f"choices={sorted(n for n in choice_names if n)}"
                    )
                    return None
        return text

    @classmethod
    async def _convert_user_async(
        cls,
        *,
        db,
        runtime_config: dict[str, Any],
        ticket: Ticket,
        mapping: dict[str, Any],
        raw_value: Any,
    ) -> list[dict[str, str]] | None:
        """
        人员字段转换（用户拍板：写 open_id）。

        内部角色优先匹配最终身份快照，空邮箱同样阻止外部邮箱回退；SN/SG 不读旧外部人员邮箱。
        邮箱解析不到时只按当前 ORM 姓名匹配群成员缓存，两条路失败均跳过。
        其它来源且无最终身份快照时保持既有 emailField 兼容行为。
        """
        name = str(raw_value).strip()
        role_identity = read_final_assignment_identity(ticket, mapping.get("ticketField", ""))
        if role_identity:
            name = role_identity.name
        extra = ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
        external_meta = extra.get("external_sync") if isinstance(extra.get("external_sync"), dict) else {}
        nested_source = external_meta.get("source") if isinstance(external_meta.get("source"), dict) else {}
        sync_state = extra.get("sync_state") if isinstance(extra.get("sync_state"), dict) else {}
        source_tokens = {
            str(external_meta.get("sourceSystem") or ""), str(external_meta.get("system") or ""),
            str(nested_source.get("system") or ""), str(sync_state.get("sync_scene") or ""),
        }
        is_sn_sg = (
            isinstance(extra.get("service_now_pull"), dict) or isinstance(extra.get("sg_otrs_pull"), dict)
            or bool(source_tokens & {"snow_pull", "sg_pull"})
        )
        identities = extra.get("assignment_identity")
        has_role_snapshot = bool(role_identity and isinstance(identities, dict) and role_identity.role in identities)
        if role_identity and not role_identity.name:
            logger.info(f"SN回写内部人员跳过: role={role_identity.role}, reason=当前ORM姓名为空")
            return None
        # 内部角色 identity 命中后邮箱是最终事实，即使明确为空也不能被 emailField 抢占。
        identity_email_authoritative = bool(role_identity and role_identity.snapshot_matches)
        email = role_identity.email if identity_email_authoritative else ""
        email_field = str(mapping.get("emailField") or "").strip()
        if not identity_email_authoritative and not (role_identity and (is_sn_sg or has_role_snapshot)):
            email = cls._read_ticket_field_text(ticket, email_field) if email_field else ""
        app_id = str(runtime_config.get("appId") or "").strip()
        app_secret = str(runtime_config.get("appSecret") or "").strip()
        if email:
            user = await TicketSyncNotifyService.query_feishu_user_by_email_async(
                app_id=app_id, app_secret=app_secret, email=email
            )
            # 键名兼容：query_feishu_user_by_email_async 返回驼峰 openId（历史契约），
            # 部分调用方/测试桩可能给 open_id/user_id 下划线形态，逐一兜底取到为止
            open_id = str(
                (user or {}).get("openId")
                or (user or {}).get("open_id")
                or (user or {}).get("user_id")
                or ""
            ).strip()
            if open_id:
                return [{"id": open_id}]
        # 邮箱路失败：退回姓名匹配群成员缓存（同步 DAO + 纯函数匹配，executor 包装防阻塞事件循环）
        if role_identity:
            open_id = await asyncio.get_running_loop().run_in_executor(
                None, lambda: cls._match_open_id_by_name_unique_sync(db, name=name)
            )
        else:
            open_id = await asyncio.get_running_loop().run_in_executor(
                None, lambda: cls._match_open_id_by_name_sync(db, name=name)
            )
        if open_id:
            return [{"id": open_id}]
        logger.warning(f"SN回写人员解析不到open_id跳过: name={name}, email={email or '-'}")
        return None

    @classmethod
    def _match_open_id_by_name_sync(cls, db, *, name: str) -> str:
        """
        按姓名在工单群成员缓存表匹配 open_id（同步 DAO；精确同名优先，前缀容错次之）。

        :return: open_id 或空串。
        """
        if not name or db is None:
            return ""
        try:
            # 局部导入避免顶层依赖初始化顺序；search_members 是同步 DAO，可安全用于同步会话
            from modules.ticket.service.sync.ticket_feishu_group_member_service import (
                TicketFeishuGroupMemberService,
            )

            rows = TicketFeishuGroupMemberDao.search_members(db, keyword=name, limit=20)
            member = TicketFeishuGroupMemberService.match_members_for_names(rows, name)
            return str((member or {}).get("openId") or "").strip()
        except Exception as exc:
            logger.warning(f"SN回写姓名匹配群成员缓存失败: name={name}, error={exc}")
            return ""

    @classmethod
    def _match_open_id_by_name_unique_sync(cls, db, *, name: str) -> str:
        """内部身份姓名回退仅接受唯一匹配，不从同名候选中猜测。"""
        if not name or db is None:
            return ""
        try:

            rows = TicketFeishuGroupMemberDao.search_members(db, keyword=name, limit=20)
            exact = [row for row in rows if str(row.name or "").strip() == name]
            candidates = exact or [row for row in rows if str(row.name or "").strip().startswith(name)]
            open_ids = {str(row.open_id or "").strip() for row in candidates if str(row.open_id or "").strip()}
            if len(open_ids) != 1 or len(rows) >= 20:
                if len(open_ids) > 1 or len(rows) >= 20:
                    logger.warning(f"SN回写内部人员姓名匹配不唯一跳过: name={name}, candidates={len(open_ids)}")
                return ""
            return next(iter(open_ids))
        except Exception as exc:
            logger.warning(f"SN回写内部人员姓名匹配失败: name={name}, error={exc}")
            return ""

    @classmethod
    def _convert_date(cls, raw_value: Any) -> int | None:
        """
        日期字段转换：内部时间（datetime/毫秒数字/常见文本格式）统一转毫秒时间戳。
        """
        from datetime import datetime as dt

        if isinstance(raw_value, dt):
            return int(raw_value.timestamp() * 1000)
        if isinstance(raw_value, (int, float)):
            return int(raw_value)
        text = str(raw_value).strip()
        if not text:
            return None
        # 常见文本格式逐一尝试（ISO / 标准日期时间 / 纯日期）
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d", "%m/%d/%Y %H:%M", "%m/%d/%Y %H:%M:%S"):
            try:
                return int(dt.strptime(text, fmt).timestamp() * 1000)
            except Exception:
                continue
        try:
            return int(dt.fromisoformat(text).timestamp() * 1000)
        except Exception:
            return None

    @classmethod
    def _convert_url(cls, raw_value: Any, mapping: dict[str, Any], ticket: Ticket) -> dict[str, str] | None:
        """
        超链接字段转换：内部链接值转飞书 Url 字段对象契约 {"link", "text"}。

        实现过程：
        1. 链接取映射内部字段值（ticket_url 等，SN 单=ServiceNow 详情页、SG 单=OTRS 详情页）；
           非 http/https 开头的值视为非法链接返回 None（跳过留痕，不写脏数据）；
        2. 显示文本按映射 linkText 指定的内部字段取值（如 ticket_no 显示工单号），
           配置为空或取不到值时回退链接本身（飞书允显示文本与链接不同源）；
        3. 返回 {"link": 链接, "text": 显示文本} 对象形态。

        :param raw_value: 映射内部字段读出的原始链接值。
        :param mapping: 字段映射行（linkText 指定显示文本来源内部字段）。
        :param ticket: 工单 ORM 实体（回退取 ticket_no 展示）。
        :return: 飞书超链接写入对象；链接非法时 None（调用方跳过留痕）。
        """
        link = str(raw_value or "").strip()
        if not (link.startswith("http://") or link.startswith("https://")):
            return None
        link_text_field = str(mapping.get("linkText") or "").strip()
        text = cls._read_ticket_field_text(ticket, link_text_field) if link_text_field else ""
        if not text:
            # 未配置显示文本来源或取不到值：回退链接本身，保证列内可读
            text = link
        return {"link": link, "text": text}

    @classmethod
    def diff_fields(
        cls, write_fields: dict[str, Any], current_fields: dict[str, Any]
    ) -> dict[str, Any]:
        """
        逐字段 diff：只保留与现值不一致的字段（无差异不写是防环硬规则）。
        """
        diff: dict[str, Any] = {}
        for field_name, target_value in write_fields.items():
            current_value = current_fields.get(field_name)
            if not cls._bitable_value_equal(target_value, current_value):
                diff[field_name] = target_value
        return diff

    @classmethod
    def _bitable_value_equal(cls, target: Any, current: Any) -> bool:
        """
        飞书记录现值与写入值的宽松相等比较（现值可能是富文本/人员数组/时间戳等结构）。
        """
        if current is None:
            return False
        if isinstance(target, (int, float)) and isinstance(current, (int, float)):
            return target == current
        # 超链接字段：写入 {"link", "text"}、现值 {"link", "text", "type":"url"}。
        # 必须按 link+text 双键比较——若走到下方标量归一化会只取 text 键（显示文本），
        # 链接已变而显示文本未变时会被误判相等，导致超链永不更新。
        if isinstance(target, dict) and "link" in target:
            if not isinstance(current, dict):
                return False
            return (
                str(target.get("link") or "").strip() == str(current.get("link") or "").strip()
                and str(target.get("text") or "").strip() == str(current.get("text") or "").strip()
            )
        # 人员字段：现值 [{"id": ...}]，与目标 [{"id": ...}] 按 id 集合比较
        if isinstance(target, list) and target and isinstance(target[0], dict) and "id" in target[0]:
            if not isinstance(current, list):
                return False
            target_ids = {str(item.get("id") or "") for item in target if isinstance(item, dict)}
            current_ids = {
                str(item.get("id") or "")
                for item in current
                if isinstance(item, dict)
            }
            return target_ids == current_ids
        # 附件字段：写入 [{"file_token": ...}]、现值 [{"file_token", "name", "size", "type"}]，
        # 结构不同不能走标量归一（json dump 恒不等会破坏"只增不改"幂等），按 token 集合比较
        target_tokens = cls._attachment_token_set(target)
        if target_tokens is not None:
            current_tokens = cls._attachment_token_set(current)
            if current_tokens is None:
                return False
            return target_tokens == current_tokens
        # 其余类型统一归一化文本比较（单选现值是选项文本、日期现值是毫秒时间戳）
        return cls._scalar_text(target) == cls._scalar_text(current)

    @classmethod
    def _attachment_token_set(cls, value: Any) -> set[str] | None:
        """
        提取附件字段值的 file_token 集合；非附件列表结构返回 None（交给其他比较分支）。

        实现过程：值必须是列表且每个元素都是带 file_token/fileToken 键的 dict 才视为
        附件形态（写入形态只有 file_token，现值形态含 name/size/type）；空列表视为
        附件形态的空集合（目标列为空时用于"写入空=现值空"判定）。
        """
        if not isinstance(value, list):
            return None
        tokens: set[str] = set()
        for item in value:
            if not isinstance(item, dict):
                return None
            token = str(item.get("file_token") or item.get("fileToken") or "").strip()
            if not token:
                return None
            tokens.add(token)
        return tokens

    @classmethod
    def _scalar_text(cls, value: Any) -> str:
        """把飞书记录值归一化为比较文本（复用拉取链路的标量归一化）。"""
        try:
            normalized = FeishuBitableUtil.normalize_record_scalar(value, join_separator="\n")
        except Exception:
            normalized = value
        return str(normalized if normalized is not None else "").strip()

    @classmethod
    def _read_ticket_field_value(cls, ticket: Ticket, field_name: str) -> Any:
        """读内部工单字段值（纯逻辑下沉 util，入口保留供类内调用与既有测试引用）。"""
        return read_ticket_field_value(ticket, field_name)

    @classmethod
    def _read_ticket_field_text(cls, ticket: Ticket, field_name: str) -> str:
        """读内部工单字段值的文本形态（纯逻辑下沉 util，入口保留供类内调用）。"""
        return read_ticket_field_text(ticket, field_name)

    @classmethod
    def _check_recent_create_guard(cls, ticket: Ticket) -> str:
        """
        新增前二次确认：短窗口内已有成功新增留痕时返回拦截原因（空串=放行）。

        实现过程：读 extra_data.snow_bitable_writeback 的 created 标记与 lastWritebackAt，
        窗口内（RECENT_CREATE_GUARD_WINDOW_SEC）且 created=True 且 recordId 非空 →
        判定疑似重复建行，返回拦截原因；超过窗口放行（表格行可能已被人工删除需重建）。
        依赖留痕 commit 落库（_attach_ticket_audit 内已提交），无留痕=放行不影响首次新增。
        """
        extra_data = ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
        writeback = extra_data.get(cls.EXTRA_WRITEBACK_KEY)
        if not isinstance(writeback, dict):
            return ""
        if not (bool(writeback.get("created")) and str(writeback.get("recordId") or "").strip()):
            return ""
        last_at = str(writeback.get("lastWritebackAt") or "").strip()
        if not last_at:
            return ""
        try:
            last_dt = datetime.strptime(last_at, "%Y-%m-%d %H:%M:%S")
        except Exception:
            return ""
        elapsed = (datetime.now() - last_dt).total_seconds()
        if elapsed > cls.RECENT_CREATE_GUARD_WINDOW_SEC:
            return ""
        return (
            f"recent_create_guard_hit: 已于 {last_at} 新增过记录 "
            f"recordId={writeback.get('recordId')}，{cls.RECENT_CREATE_GUARD_WINDOW_SEC}秒窗口内拒绝重复建行"
        )

    @classmethod
    async def _resolve_record_shared_url_async(
        cls,
        *,
        runtime_config: dict[str, Any],
        record_id: str,
    ) -> str:
        """
        按记录 ID 补查飞书记录分享链接（供回写留痕，模板变量 feishuRecordUrl 消费）。

        实现过程：取飞书凭证 + 租户 token 后复用批量补查接口（单条也走批量，
        与现有实现复用同一请求链路）；任何异常只告警返回空串，不影响回写主链路。

        :param runtime_config: 回写运行时配置（appToken/tableId/appId/appSecret）。
        :param record_id: 飞书多维表格记录 ID。
        :return: 记录分享链接；查询失败或未返回时为空串。
        """
        normalized_record_id = str(record_id or "").strip()
        if not normalized_record_id:
            return ""
        try:
            app_id, app_secret = TicketSyncNotifyService._resolve_feishu_auth(runtime_config)
            tenant_token = await TicketSyncNotifyService._get_tenant_access_token_async(app_id, app_secret)
            url_map = await TicketSyncNotifyService._batch_get_bitable_record_shared_urls_async(
                config=runtime_config,
                tenant_access_token=tenant_token,
                record_ids=[normalized_record_id],
            )
            return str(url_map.get(normalized_record_id) or "").strip()
        except Exception as exc:
            logger.warning(
                f"SN回写补查记录链接失败(不影响主链路): ticket_no={getattr(runtime_config, 'ticket_no', '-')}, "
                f"record_id={normalized_record_id}, error={exc}"
            )
            return ""

    @classmethod
    async def _send_feishu_link_reply_async(
        cls,
        db,
        ticket: Ticket,
        *,
        record_url: str,
        summary: dict[str, Any],
    ) -> None:
        """
        回写拿到飞书记录链接后，在工单群话题内补发一条链接回帖（异步主方法）。

        背景：延后后处理链路里群推送先于回写执行，首轮推送时飞书记录尚未创建，
        模板变量 feishuRecordUrl 必为空（2026-12-14 SCTASK000000677198 定案）；
        回写成功补查到链接后，在已发话题内补一条链接消息，保证群里可直达多维表格行。

        实现过程：
        1. 前置校验：链接为空/非 dryRun/首次（extra_data.snow_bitable_writeback.feishuLinkReplied
           不为 true）任一不满足直接返回；dryRun 或无链接不补帖也不置标记（下轮真实回写再补）；
        2. 读群推送锚点（同步 DAO：本协程内 db 是同步 Session）：无锚点=工单没发过群消息，
           无话题可回帖，静默返回（补帖是增强能力，不触发补发工单信息）；
        3. 置幂等标记并随留痕提交（先占坑再发送：发送失败只告警不回滚标记，
           下轮回写 no_diff 短路时仍会走到本方法补发，避免因偶发失败永久丢失链接消息）；
        4. 按锚点逐群发纯文本回帖（reply_in_thread=True），内容=工单号+飞书链接。

        :param db: 同步数据库会话。
        :param ticket: 工单 ORM 实体。
        :param record_url: 回写补查到的飞书记录分享链接。
        :param summary: 回写结果摘要（dryRun 判定用）。
        """
        normalized_url = str(record_url or "").strip()
        if not normalized_url or bool(summary.get("dryRun")):
            return
        # 后续 rollback/commit 会使 ORM 属性失效，日志和 DAO 使用稳定身份快照。
        ticket_id, ticket_no = ticket.ticket_id, str(ticket.ticket_no or "")
        try:
            extra_data = dict(ticket.extra_data or {}) if isinstance(ticket.extra_data, dict) else {}
            writeback = (
                extra_data.get(cls.EXTRA_WRITEBACK_KEY)
                if isinstance(extra_data.get(cls.EXTRA_WRITEBACK_KEY), dict)
                else {}
            )
            # 幂等闸门：已补发过（feishuLinkReplied=true）直接返回
            if bool(writeback.get(cls.FEISHU_LINK_REPLIED_KEY)):
                return
            # 置幂等标记并立即落库（先占坑：即使发送失败，下轮 no_diff 短路也会重试补发）
            db.rollback()
            saved = TicketBitableWritebackDao.save_state(
                db, ticket_id=ticket_id, expected_ticket_no=ticket_no,
                state={cls.FEISHU_LINK_REPLIED_KEY: True},
            )
            if saved is None:
                return
            ticket.extra_data = dict(saved.extra_data or {})
        except Exception as exc:
            try:
                db.rollback()
            except Exception:
                pass
            logger.warning(
                f"SN回写链接补帖幂等标记失败(不影响主链路): ticket_no={ticket_no}, error={exc}"
            )
            return
        try:
            # 查群消息锚点（同步 Session）：无锚点=没发过群消息，无话题可回帖
            from modules.ticket.dao.ticket_group_push_anchor_dao import TicketGroupPushAnchorDao

            anchors = TicketGroupPushAnchorDao.list_anchors_by_ticket_id(db, ticket_id)
            if not anchors:
                logger.info(
                    f"SN回写链接补帖跳过: ticket_no={ticket_no}, reason=工单无群消息锚点（未发过群推送）"
                )
                return
            # 回帖凭证复用群推送配置：从全局同步配置解析 feishuApp 凭证
            full_config = TicketSyncConfigService.load_sync_config_sync(db)
            push_config = full_config.get("groupPush") if isinstance(full_config.get("groupPush"), dict) else {}
            app_id, app_secret = TicketSyncNotifyService.resolve_feishu_auth(push_config)
            if not app_id or not app_secret:
                logger.warning(
                    f"SN回写链接补帖跳过: ticket_no={ticket_no}, reason=飞书应用凭证未配置"
                )
                return
            content = f"{ticket_no} 飞书多维表格记录：{normalized_url}"
            success_count = 0
            for anchor in anchors:
                message_id = str(anchor.message_id or "").strip()
                if not message_id:
                    continue
                try:
                    await TicketSyncNotifyService.send_feishu_thread_reply_async(
                        app_id=app_id,
                        app_secret=app_secret,
                        message_id=message_id,
                        content=content,
                        reply_in_thread=True,
                    )
                    success_count += 1
                except Exception as exc:
                    logger.warning(
                        f"SN回写链接补帖发送失败(不影响主链路): ticket_no={ticket_no}, "
                        f"message_id={message_id}, error={exc}"
                    )
            logger.info(
                f"SN回写链接补帖完成: ticket_no={ticket_no}, "
                f"anchors={len(anchors)}, success={success_count}, url={normalized_url}"
            )
        except Exception as exc:
            logger.warning(f"SN回写链接补帖失败(不影响主链路): ticket_no={ticket_no}, error={exc}")

    @staticmethod
    def build_audit_state(
        summary: dict[str, Any], *, record_id: str, target: BitableTarget | None = None,
    ) -> dict[str, Any]:
        """按回写结果构造公共留痕，仅成功或无差异时消费研发状态决策。"""
        state = {
            "recordId": record_id,
            "updated": bool(summary.get("updated")),
            "created": bool(summary.get("created")),
            "dryRun": bool(summary.get("dryRun")),
            "reason": str(summary.get("reason") or ""),
            "lastWritebackAt": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        if summary.get("statusDecisionId") and (
            summary.get("created") or summary.get("updated") or summary.get("reason") == "no_diff"
        ):
            state["statusDecisionId"] = summary["statusDecisionId"]
        if summary.get("resolutionClearId") and (
            summary.get("updated") or summary.get("reason") in {"no_diff", "no_writable_fields"}
        ):
            state["resolutionClearId"] = summary["resolutionClearId"]
        if target is not None:
            state.update(appToken=target.app_token, tableId=target.table_id)
        record_url = str(summary.get("recordUrl") or "").strip()
        if record_url:
            state["recordUrl"] = record_url
        return state

    @classmethod
    def _attach_ticket_audit(
        cls,
        db,
        ticket: Ticket,
        summary: dict[str, Any],
        *,
        record_id: str,
        target: BitableTarget | None = None,
    ) -> None:
        """
        用短事务合并记录 ID、目标表身份和本次回写摘要，并同步内存工单。

        DAO 锁定重读最新 extra_data，只更新本次状态；未获得的新链接和链接补帖标记均保留数据库现值。
        先清理网络阶段遗留的读事务，避免旧快照覆盖并发更新；异常回滚后只告警。
        target 为可选参数，兼容现有直接调用和 mock；普通回写始终传入目标身份。
        """
        if bool(summary.get("dryRun")):
            return
        ticket_id, ticket_no = ticket.ticket_id, str(ticket.ticket_no or "")
        try:
            state = cls.build_audit_state(summary, record_id=record_id, target=target)
            # rollback 会使 ORM 属性过期；之后只用上述身份快照做查询与记录日志。
            db.rollback()
            saved = TicketBitableWritebackDao.save_state(
                db, ticket_id=ticket_id, expected_ticket_no=ticket_no, state=state
            )
            if saved is None:
                logger.warning(f"SN回写留痕跳过: ticket_no={ticket_no}, reason=工单不存在或编号已变化")
                return
            ticket.extra_data = dict(saved.extra_data or {})
        except Exception as exc:
            try:
                db.rollback()
            except Exception:
                pass
            logger.warning(f"SN回写留痕失败(不影响主链路): ticket_no={ticket_no}, error={exc}")
