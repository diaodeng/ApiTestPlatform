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
- 一次性分页扫表（只取工单号+模块两列构建映射），不逐单反查，控制飞书 API 用量。
- dryRun：只统计将回填的清单不写库，日志透出供灰度验证。
- 定时任务入口：module_task.scheduler_maintenance.backfill_service_now_module_from_bitable。
"""
import asyncio
from typing import Any

from sqlalchemy.orm import Session

from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.service.sync.ticket_assignment_replay_service import TicketAssignmentReplayService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_field_mapping_service import TicketSyncFieldMappingService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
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
        import concurrent.futures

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

        实现过程：
        0. 候选前置门卫：先用 SQL COUNT 粗查系统内本场景来源且 module_id 为空的工单数
           （snow_pull=INC/SCTASK 号段前缀；sg_pull=sourceSystem=sg_pull），为零直接跳过，
           避免每轮无谓全量分页扫表（大表一轮 200+ 次飞书请求）；
        1. 按场景读全局同步配置的回填段（snow_pull=snowPull.bitableModuleBackfill；
           sg_pull=sgPull.bitableModuleBackfill，复用 SN 回填模式）并合并任务参数覆盖；
           enabled=false 直接跳过；
        2. 合并运行时数据源表配置（独立配置优先，bitableCommon/feishuAuth 兜底）；
        3. 分页扫表构建 ticketNo → 模块文本映射（只保留模块列非空的行）；
        4. 查询系统内 module_id 为空且工单号命中映射的对应来源单
           （snow_pull=SN 直连单；sg_pull=source_system=sg_pull 的提取单）；
        5. 逐单解析模块文本（moduleMappings + hrm_module 精确匹配），解析失败只记日志；
        6. 非 dryRun 且解析成功：定向 UPDATE 模块三字段 + extra_data 留痕。
           overrideExisting=false 走 WHERE module_id IS NULL 乐观守卫（只补空）；
           overrideExisting=true 时系统模块非空的单也允许覆盖（旧模块值留痕），
           模块仍为空的单照常走补空守卫；replayAssignment 开启时对模块实际变化的单
           重放工单→人员映射（覆盖变化走完整重求值，补空沿用只补空处理人口径）；
           pushAfterBackfill 开启时对模块实际变化的单尝试自动群推送（沿用发送一次门槛）。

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
        # 任务参数覆盖（定时任务平铺参数）：非空才覆盖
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

        # 第零步（候选前置门卫）：先查系统内本场景来源且 module_id 为空的工单数。
        # 为零且未开启覆盖模式时说明当前没有任何待回填对象，直接跳过，避免每轮无谓全量
        # 分页扫表（大表一轮 200+ 次飞书请求；实测 12-16 阿里云 SN 表 13974 行/轮）。
        # 覆盖模式（overrideExisting）开启时不跳过：候选还包含"模块非空但表格有值"的单，
        # 表格是否有新值必须扫表才能判定（空模块数=0 不代表覆盖候选为空）。
        override_existing_enabled = bool(backfill.get("overrideExisting"))
        if not override_existing_enabled:
            empty_count = cls._count_empty_module_tickets(db, scene=scene)
            if empty_count <= 0:
                summary["reason"] = "no_empty_module_tickets_preflight"
                logger.info(f"{scene}场景模块回填候选前置检查：系统内无空模块工单，跳过本轮扫表")
                return summary

        # 第一步：分页扫表构建 工单号 → 模块文本 映射（只保留模块列非空的行）
        ticket_no_field = str(backfill.get("ticketNoField") or "").strip()
        module_field = str(backfill.get("moduleField") or "").strip()
        module_map = await cls._build_module_map_async(
            runtime_config=runtime_config,
            ticket_no_field=ticket_no_field,
            module_field=module_field,
        )
        summary["scannedRows"] = module_map.get("scannedRows", 0)
        summary["moduleRows"] = len(module_map.get("items", {}))
        if not module_map.get("items"):
            summary["reason"] = module_map.get("reason") or "no_module_rows"
            logger.info(
                f"{scene}场景模块回填扫表无可用模块行: "
                f"scanned={summary['scannedRows']}, reason={summary['reason']}"
            )
            return summary

        # 第二步：查询工单号命中映射的对应来源单。
        # 补空模式只查 module_id 为空的单；覆盖模式扩展到全部命中单（非空模块单在执行段
        # 走覆盖分支：同模块幂等跳过、不同模块覆盖并留痕）。
        ticket_nos = list(module_map["items"].keys())
        candidates = cls._query_empty_module_tickets(
            db, ticket_nos=ticket_nos, scene=scene,
            include_existing_modules=override_existing_enabled,
        )
        summary["matchedTickets"] = len(candidates)
        if not candidates:
            summary["skipped"] = False
            summary["reason"] = "no_empty_module_tickets"
            logger.info(f"{scene}场景模块回填无待回填工单: 表格模块行={summary['moduleRows']}")
            return summary

        dry_run = bool(backfill.get("dryRun"))
        summary["dryRun"] = dry_run
        summary["skipped"] = False
        max_per_run = int(backfill.get("maxTicketsPerRun") or 0)
        # 单次上限：0=不限制；候选按 ticket_id 升序（查询已排序），超出部分留待下轮
        effective = candidates[:max_per_run] if max_per_run > 0 else candidates
        summary["capped"] = len(candidates) - len(effective)

        module_mappings = config.get("moduleMappings") if isinstance(config.get("moduleMappings"), list) else []
        # 覆盖模式（用户拍板 2026-12-17）：开启后表格有值且解析成功即覆盖系统模块（含非空单）；
        # 前置门卫与候选查询已按该开关放宽（override_existing_enabled），此处读同一配置值
        override_existing = override_existing_enabled
        # 回填/覆盖后自动群推送开关：模块实际变化时尝试自动推送（沿用现有去重门槛）
        push_after_backfill = bool(backfill.get("pushAfterBackfill"))
        details: list[dict[str, Any]] = []
        for ticket in effective:
            ticket_no = str(ticket.ticket_no or "").strip()
            module_text = str(module_map["items"].get(ticket_no) or "").strip()
            # 解析模块文本：moduleMappings 关键词 + hrm_module 精确匹配，解析不出不猜
            result = TicketSyncFieldMappingService.resolve_module_by_ticket_modle(
                db,
                ticket_modle=module_text,
                project_id=None,
                module_mappings=module_mappings,
            )
            detail: dict[str, Any] = {
                "ticketNo": ticket_no,
                "moduleText": module_text,
                "matchedBy": result.matched_by,
                "resolvedModuleId": result.resolved_module_id,
                "resolvedModuleName": result.resolved_module_name,
            }
            if not result.resolved_module_id:
                summary["unresolved"] += 1
                details.append(detail)
                logger.warning(
                    f"{scene}场景模块回填解析失败跳过: ticket_no={ticket_no}, module_text={module_text!r}, "
                    f"matched_by={result.matched_by}"
                )
                continue
            summary["resolved"] += 1
            if dry_run:
                details.append(detail)
                continue
            # 定向回填：只写模块三字段 + extra_data 留痕。
            # 补空模式（模块仍为空）走 WHERE module_id IS NULL 乐观守卫；
            # 覆盖模式（系统已有模块且 overrideExisting 开启）允许覆盖现值并留痕旧模块。
            has_existing_module = ticket.module_id is not None
            overwrite_attempt = override_existing and has_existing_module
            changed = cls._apply_module_backfill(
                db, ticket, result, module_text, overwrite_existing=overwrite_attempt
            )
            if changed == "conflict":
                # 补空模式下现值已被人补过模块（WHERE 守卫拦截），跳过不覆盖
                summary["conflictSkipped"] += 1
                detail["result"] = "conflict_skipped"
                details.append(detail)
                continue
            if changed == "skipped_same_module":
                # 覆盖模式下表格解析出的模块与系统现值一致：无变化不写库（幂等）
                detail["result"] = "same_module_skipped"
                details.append(detail)
                continue
            if overwrite_attempt:
                summary["overwritten"] += 1
                detail["result"] = "overwritten"
            else:
                summary["backfilled"] += 1
                detail["result"] = "backfilled"
            # 模块实际变化后的联动编排（人员重放 + 自动群推送）
            replay_result = None
            if backfill.get("replayAssignment"):
                replay_result = TicketAssignmentReplayService.replay_assignment_after_module_fill(
                    db, ticket, config=config,
                    full_recompute=overwrite_attempt,
                )
                if replay_result:
                    summary["replayed"] += 1
                    detail["replayed"] = True
                else:
                    detail["replayed"] = False
            # 自动群推送：模块变化即尝试（沿用 autoPushCondition/场景开关/发送一次去重门槛，
            # 已发送过的单不会重复发；未发送过且条件命中的单据此建立话题）
            if push_after_backfill:
                push_result = cls._push_group_message_after_backfill(
                    db, ticket, scene=scene, override_existing=overwrite_attempt
                )
                detail["groupPush"] = push_result
                if push_result.get("pushed"):
                    summary["groupPushed"] += 1
            details.append(detail)

        summary["details"] = details[:50]
        if not dry_run:
            db.commit()
        logger.info(
            f"{scene}场景模块回填执行完成 | dryRun={dry_run} scanned={summary['scannedRows']} "
            f"moduleRows={summary['moduleRows']} matched={summary['matchedTickets']} "
            f"capped={summary.get('capped', 0)} resolved={summary['resolved']} "
            f"unresolved={summary['unresolved']} backfilled={summary['backfilled']} "
            f"conflict={summary['conflictSkipped']} replayed={summary['replayed']}"
        )
        return summary

    @classmethod
    async def _build_module_map_async(
        cls,
        *,
        runtime_config: dict[str, Any],
        ticket_no_field: str,
        module_field: str,
    ) -> dict[str, Any]:
        """
        分页扫多维表格，构建 工单号 → 模块文本 映射（异步壳，实际走同步读封装）。

        :return: {"scannedRows": 扫过的总行数, "items": {工单号: 模块文本}, "reason": 失败原因}。
        """
        result: dict[str, Any] = {"scannedRows": 0, "items": {}, "reason": ""}
        try:
            records = TicketSyncNotifyService.query_bitable_records(
                {**runtime_config, "pageSize": 500}
            )
        except Exception as exc:
            result["reason"] = f"bitable_query_failed:{exc}"
            logger.warning(f"模块回填扫表失败: {exc}")
            return result
        return cls._build_module_map_from_records(
            records, ticket_no_field=ticket_no_field, module_field=module_field
        )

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
        工单号列空的行跳过；同工单号多行时后写覆盖先写（正常业务下工单号唯一）。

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
            items[ticket_no] = module_text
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
    def _count_empty_module_tickets(cls, db: Session, *, scene: str = "snow_pull") -> int:
        """
        候选前置门卫：统计系统内本场景来源且 module_id 为空的工单数（不带工单号过滤的粗查计数）。

        口径与 _query_empty_module_tickets 的来源判定完全一致（SN 直连=INC/SCTASK 号段前缀；
        SG 提取单=extra_data.external_sync.sourceSystem=sg_pull），只做存在性判断不做逐单处理。
        用 SQL COUNT 完成毫秒级判定，供主流程在扫表前决定是否跳过本轮飞书全量扫描。

        :param db: 同步数据库会话。
        :param scene: 回填场景（snow_pull=SN 直连单；sg_pull=SG 提取单）。
        :return: 空模块候选工单数。
        """
        from sqlalchemy import func, or_

        filters = [
            Ticket.del_flag == "0",
            Ticket.module_id.is_(None),
        ]
        if scene == "sg_pull":
            # SG 提取单判定与 _query_empty_module_tickets 同口径（来源标识在 extra_data）
            filters.append(
                Ticket.extra_data["external_sync"]["sourceSystem"].as_string() == "sg_pull"
            )
        else:
            # SN 直连单判定：INC/SCTASK 号段前缀（bitablePull skipNumberPrefixes 同号段口径）
            filters.append(or_(Ticket.ticket_no.like("INC%"), Ticket.ticket_no.like("SCTASK%")))
        return int(db.query(func.count(Ticket.ticket_id)).filter(*filters).scalar() or 0)

    @classmethod
    def _query_empty_module_tickets(
        cls,
        db: Session,
        *,
        ticket_nos: list[str],
        scene: str = "snow_pull",
        include_existing_modules: bool = False,
    ) -> list[Ticket]:
        """
        查询工单号命中映射的对应来源单（默认仅空模块单；覆盖模式含已有模块单）。

        SN 直连判定：工单号 INC/SCTASK 前缀（bitablePull skipNumberPrefixes 同号段口径）；
        SG 提取单判定：source_system=sg_pull（SG 拉取入库写入的来源标识，号段无固定前缀）。
        include_existing_modules=false（补空模式）只取 module_id 为空的单；
        true（覆盖模式）不做模块空值过滤——非空模块单进执行段按覆盖分支处理
        （同模块幂等跳过 / 不同模块覆盖留痕），覆盖意志由配置显式给出。
        只取未删除单，按 ticket_id 升序保证多轮任务间回填顺序稳定（单次上限截断语义可预期）。

        :param db: 同步数据库会话。
        :param ticket_nos: 命中表格模块行的工单号列表。
        :param scene: 回填场景（snow_pull=SN 直连单；sg_pull=SG 提取单）。
        :param include_existing_modules: 是否包含已有模块的工单（覆盖模式）。
        :return: 工单 ORM 实体列表。
        """
        if not ticket_nos:
            return []
        # 工单号集合可能很大，按 500 个一批拆分查询后合并
        merged: list[Ticket] = []
        batch_size = 500
        for start in range(0, len(ticket_nos), batch_size):
            batch = ticket_nos[start:start + batch_size]
            filters = [
                Ticket.del_flag == "0",
                Ticket.ticket_no.in_(batch),
            ]
            # 补空模式保持只补空口径；覆盖模式不过滤模块空值（执行段按覆盖分支处理）
            if not include_existing_modules:
                filters.append(Ticket.module_id.is_(None))
            # sg_pull 场景只命中 SG 提取来源的单（来源标识在 extra_data.external_sync.sourceSystem，
            # Ticket 无 source_system 列），防止误回填其他来源同名号（如多维表格同名行）
            if scene == "sg_pull":
                filters.append(
                    Ticket.extra_data["external_sync"]["sourceSystem"].as_string() == "sg_pull"
                )
            rows = (
                db.query(Ticket)
                .filter(*filters)
                .order_by(Ticket.ticket_id.asc())
                .all()
            )
            merged.extend(rows)
        return merged

    @classmethod
    def _apply_module_backfill(
        cls,
        db: Session,
        ticket: Ticket,
        result: Any,
        module_text: str,
        *,
        overwrite_existing: bool = False,
    ) -> str:
        """
        定向回填单个工单的模块字段（只写模块三字段 + extra_data 留痕）。

        两种模式（用户拍板 2026-12-17）：
        - 补空模式（overwrite_existing=false，默认）：UPDATE 附加 WHERE module_id IS NULL
          （SQLAlchemy execute 返回 rowcount），现值已被人补过模块时返回 conflict 跳过，
          绝不覆盖人工/AI 补的模块。
        - 覆盖模式（overwrite_existing=true，overrideExisting 开启时对非空模块单启用）：
          允许覆盖现值，UPDATE 按 ticket_id 定位不附加 IS NULL 守卫；覆盖前先比对现值，
          与解析结果一致时返回 skipped_same_module 不写库（幂等），有差异才更新并留痕旧模块
          （previousModuleId/previousModuleName），便于追溯与必要时回滚。

        :param db: 同步数据库会话。
        :param ticket: 工单 ORM 实体（查询时的快照）。
        :param result: ModuleMappingResult（resolved_* 为最终模块值）。
        :param module_text: 表格模块文本（留痕用）。
        :param overwrite_existing: 是否覆盖已有模块（仅 overrideExisting 开启且现值非空时为 true）。
        :return: "backfilled" 补空成功 / "overwritten" 覆盖成功 /
                 "skipped_same_module" 表格模块与现值一致无变化 /
                 "conflict" 现值已变化（补空模式守卫拦截）。
        """
        from sqlalchemy import update

        extra_data = ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
        # 覆盖模式幂等：解析出的模块与系统现值完全一致（ID 相同）时无变化不写库
        if overwrite_existing and ticket.module_id == result.resolved_module_id:
            return "skipped_same_module"
        # 留痕结构：表格模块文本 + 解析方式 + 回填时间（覆盖模式追加旧模块值，JSON 安全后写入）
        backfill_meta = {
            "moduleText": module_text,
            "matchedBy": result.matched_by,
            "resolvedModuleId": result.resolved_module_id,
            "resolvedModuleName": result.resolved_module_name,
            "backfilledAt": cls._now_text(),
            "mode": "overwrite" if overwrite_existing else "fill_empty",
        }
        if overwrite_existing:
            backfill_meta["previousModuleId"] = ticket.module_id
            backfill_meta["previousModuleName"] = str(ticket.module_name or "")
        extra_data[EXTRA_MODULE_BACKFILL_KEY] = cls._json_safe(backfill_meta)
        if overwrite_existing:
            # 覆盖模式：按主键定位即可（现值模块 ID 非空，不附加 IS NULL 守卫）
            stmt = (
                update(Ticket)
                .where(Ticket.ticket_id == ticket.ticket_id)
                .values(
                    module_id=result.resolved_module_id,
                    module_code=result.resolved_module_code or None,
                    module_name=result.resolved_module_name or None,
                    extra_data=extra_data,
                )
            )
        else:
            # 补空模式：乐观守卫只补空，现值已有模块（人工/AI/并发回填）一律不覆盖
            stmt = (
                update(Ticket)
                .where(
                    Ticket.ticket_id == ticket.ticket_id,
                    Ticket.module_id.is_(None),
                )
                .values(
                    module_id=result.resolved_module_id,
                    module_code=result.resolved_module_code or None,
                    module_name=result.resolved_module_name or None,
                    extra_data=extra_data,
                )
            )
        rowcount = db.execute(stmt).rowcount
        if rowcount != 1:
            return "conflict"
        # 同步内存实体，供紧随其后的重放人员规则读到最新模块
        ticket.module_id = result.resolved_module_id
        ticket.module_code = result.resolved_module_code or None
        ticket.module_name = result.resolved_module_name or None
        ticket.extra_data = extra_data
        return "overwritten" if overwrite_existing else "backfilled"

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
        # 延迟导入避免顶层循环依赖（群推送服务依赖链路较重）
        from modules.ticket.service.sync.ticket_sync_group_push_service import TicketSyncGroupPushService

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

    @classmethod
    def _now_text(cls) -> str:
        """返回当前时间文本（留痕用，格式 yyyy-MM-dd HH:mm:ss）。"""
        from datetime import datetime

        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    @classmethod
    def _json_safe(cls, value: Any) -> Any:
        """
        递归转换留痕结构，确保可 JSON 序列化（datetime/ORM 对象转文本或丢弃）。
        """
        if value is None or isinstance(value, (bool, int, float, str)):
            return value
        if isinstance(value, dict):
            return {str(key): cls._json_safe(val) for key, val in value.items()}
        if isinstance(value, (list, tuple)):
            return [cls._json_safe(item) for item in value]
        return str(value)
