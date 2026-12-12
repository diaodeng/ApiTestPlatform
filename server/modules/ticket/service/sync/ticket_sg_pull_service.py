"""
工单 SG 拉取服务（sgPull，SN 同模式接入公共入库链路）。

该服务只负责 OTRS/Znuny 前端工单的抓取编排与转换入库：
1. 会话建立与开放工单清单抓取（复用 session/open_pull/detail 三服务，原脚本提取逻辑不变）；
2. fieldMappings 映射到内部工单模型（TicketExternalSyncUpsertModel，SN 同款机制）；
3. 双层查重（ticketNo 权威 + sourceRecordId 辅助）、快照哈希去重、来源冲突让位；
4. 走 TicketSyncService.sync_external_ticket 公共入库（模块归属/状态/人员/通知/AI
   全部由 detect_fields 公共解析，本服务不承载任何业务路由）；
5. 附件策略：邮件图片 URL 可匿名直连时存直连链接，否则二进制传飞书 im 文件（mediaKey）。

设计要点（详见 wiki/features/ticket-sg-otrs-pull-design.md）：
- SOURCE_SYSTEM/SYNC_SCENE = "sg_pull"，与 snow_pull/bitable_pull 并列的独立来源；
- 回写段复用 SN 回写模式（sgPull.bitableWriteback，查到更新/查不到新增），
  挂在延后后处理的 sg_pull 场景门控内。
"""

import asyncio
import json
from typing import Any

import httpx
from sqlalchemy.orm import Session

from module_admin.entity.vo.user_vo import CurrentUserModel
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.entity.vo.ticket_sg_otrs_vo import SgOtrsTicketData
from modules.ticket.entity.vo.ticket_vo import TicketExternalSyncUpsertModel
from modules.ticket.service.sync.ticket_sg_otrs_detail_service import TicketSgOtrsDetailService
from modules.ticket.service.sync.ticket_sg_otrs_open_pull_service import TicketSgOtrsOpenPullService
from modules.ticket.service.sync.ticket_sg_otrs_session_service import (
    SgOtrsSessionInvalidError,
    TicketSgOtrsSessionService,
)
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from modules.ticket.service.sync.ticket_sync_owner_service import TicketSyncOwnerService
from modules.ticket.service.sync.ticket_sync_post_process_service import TicketSyncPostProcessService
from modules.ticket.service.sync.ticket_sync_service import TicketSyncService
from modules.ticket.util.sync_util import SyncUtil
from modules.ticket.util.ticket_person_alias_util import complete_assignee_alias_pair
from modules.ticket.util.ticket_priority_util import complete_ticket_priority_pair
from modules.ticket.util.ticket_sg_otrs_field_util import (
    extract_priority_level,
    parse_otrs_datetime,
)
from utils.log_util import logger


class TicketSgPullService:
    """
    工单 SG 拉取服务。

    run_sg_pull_services 为主入口（与 SN 拉取服务入口同构），供定时任务与后续
    手动触发复用；sync_single_ticket 负责单工单的转换、去重、冲突检查与入库。
    """

    # 来源系统标识与同步场景编码（与场景×步骤开关总表的 sg_pull 列对应）
    SOURCE_SYSTEM = "sg_pull"
    SYNC_SCENE = "sg_pull"

    # OTRS 页面字段 → 内部模型标准外部字段的内置默认映射（fieldMappings 配置覆盖/追加，
    # 覆盖按 sourceField+targetField 成对匹配，语义与 SN DEFAULT_FIELD_MAPPINGS 一致）。
    # sourceField 键名与 OTRS 页面 label 一致（Ticket Information 原样 + 少量合成键）：
    # - "Ticket No"/"Title"/"Email Content" 为抓取结果顶层合成键；
    # - "Customer Email"/"Customer Name"/"Customer City"/"Customer Country" 为
    #   Customer Information 合成键；其余为 Ticket Information 页面 label 原文。
    DEFAULT_FIELD_MAPPINGS: list[tuple[str, str]] = [
        ("Ticket No", "ticketNo"),
        ("Title", "title"),
        ("Email Content", "description"),
        ("Created", "createTime"),
        ("Customer Email", "reporterEmail"),
        ("Customer Name", "reporterName"),
        ("Customer Name", "firstLineAssigneeName"),
        ("Queue", "ticketModle"),
        ("Site", "ticketVender"),
        ("State", "ticketStatus"),
        # Owner=OTRS 当前处理人（2026-12-13 补抓：Ticket Information widget 实测含 Owner/
        # Responsible 等 19 个 label，此前漏映射导致 SG 单恒无处理人信号、规则空判断全命中）；
        # Responsible=内部责任组映射 internalOwner（组名文本，与 SN assignment_group 同口径）
        ("Owner", "currentAssigneeName"),
        ("Responsible", "internalOwner"),
    ]

    # Service P1-P4 → 内部优先级码（P 码）；可通过 sgPull.priorityMappings 覆盖
    DEFAULT_PRIORITY_MAPPINGS: dict[str, str] = {
        "P1": "P0",
        "P2": "P1",
        "P3": "P2",
        "P4": "P3",
    }

    # 快照哈希输入白名单（SN 同口径：只吃映射后业务字段，附件不参与哈希）
    # currentAssigneeName/internalOwner 为 2026-12-13 补抓 Owner/Responsible 后新增产出键
    SNAPSHOT_HASH_FIELDS = (
        "ticketNo",
        "title",
        "description",
        "customerPriority",
        "internalPriority",
        "ticketStatus",
        "reporterName",
        "reporterEmail",
        "currentAssigneeName",
        "currentAssigneeEmail",
        "internalOwner",
        "ticketVender",
        "ticketModle",
        "projectName",
        "moduleName",
        "createTime",
        "ticketUrl",
        "stepReason",
    )

    @classmethod
    def build_system_current_user(cls) -> CurrentUserModel:
        """构造后台任务使用的系统用户上下文（SN 同款）。"""
        return CurrentUserModel.model_validate(cls.build_system_current_user_payload())

    @classmethod
    def build_system_current_user_payload(cls) -> dict[str, Any]:
        """构造可跨 Celery 序列化的系统用户载荷（SN 同款）。"""
        return {
            "permissions": [],
            "roles": [],
            "user": {"userId": 0, "userName": "system", "nickName": "system"},
        }

    @classmethod
    def normalize_current_user_payload(cls, current_user_payload: dict[str, Any] | None) -> dict[str, Any]:
        """归一化延后后处理任务的当前用户载荷（SN 同款）。"""
        payload = dict(current_user_payload or {})
        payload.setdefault("permissions", [])
        payload.setdefault("roles", [])
        user_payload = payload.get("user")
        if isinstance(user_payload, dict):
            payload["user"] = {
                "userId": user_payload.get("userId", user_payload.get("user_id")),
                "userName": user_payload.get("userName", user_payload.get("user_name")),
                "nickName": user_payload.get("nickName", user_payload.get("nick_name")),
            }
        else:
            payload["user"] = cls.build_system_current_user_payload()["user"]
        return payload

    @classmethod
    def run_sg_pull_services(
        cls,
        db: Session,
        *,
        trigger_source: str,
        current_user: CurrentUserModel | None = None,
        sg_pull_override: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        执行 SG 工单拉取并走公共入库链路（主入口，SN run_service_now_pull_services 同构）。

        :param db: 数据库会话。
        :param trigger_source: 触发来源，支持 manual/scheduler。
        :param current_user: 当前用户，定时任务场景可为空。
        :param sg_pull_override: 任务级覆盖配置（支持 sgPull 嵌套或平铺写法）。
        :return: 执行结果摘要。
        """
        config = TicketSyncConfigService.load_sync_config_sync(db)
        pull_config = TicketSyncConfigService.normalize_sg_otrs_pull_config(config.get("sgPull"))
        if isinstance(sg_pull_override, dict):
            nested_override = (
                sg_pull_override.get("sgPull")
                if isinstance(sg_pull_override.get("sgPull"), dict)
                else sg_pull_override
            )
            pull_config = TicketSyncConfigService.merge_non_empty_runtime_override(pull_config, nested_override)
        pull_config = TicketSyncConfigService.normalize_sg_otrs_pull_config(pull_config)

        if not pull_config.get("enabled"):
            logger.info(f"SG 工单拉取已跳过: enabled=false, trigger={trigger_source}")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "SG 工单拉取未启用"}

        config_errors: list[str] = []
        if not str(pull_config.get("host") or "").strip():
            config_errors.append("host")
        if not str(pull_config.get("credentialBindingId") or "").strip():
            config_errors.append("credentialBindingId")
        if config_errors:
            return {
                "triggerSource": trigger_source,
                "skipped": True,
                "skipReason": f"SG 工单拉取配置不完整: {', '.join(config_errors)}",
                "configErrors": config_errors,
            }

        force_sync = SyncUtil.to_bool(pull_config.get("forceSync"), False)
        dry_run = SyncUtil.to_bool(pull_config.get("dryRun"), True)
        summary: dict[str, Any] = {
            "triggerSource": trigger_source,
            "skipped": False,
            "dryRun": dry_run,
            "conflictPolicy": pull_config.get("conflictPolicy"),
            "recordCount": 0,
            "syncedCount": 0,
            "skippedCount": 0,
            "failedCount": 0,
            "skipReasons": {},
            "failures": [],
            "syncedTicketNos": [],
        }
        fallback_user = current_user or cls.build_system_current_user()
        deferred_current_user_payload = (
            cls.build_system_current_user_payload()
            if current_user is None
            else cls.normalize_current_user_payload(current_user.model_dump())
        )
        # 必填字段优先级：模型"SG必填"开关（sgRequired）派生 > 模型"默认必填"（required）派生；
        # 未配置任何 SG 必填开关时回落默认必填链（行为与 SN 拉取的 snowRequired 派生同构）。
        required_fields = (
            TicketSyncConfigService.derive_sg_required_fields_from_external_field_model(
                config.get("externalFieldModel")
            )
            or TicketSyncConfigService.derive_required_fields_from_external_field_model(
                config.get("externalFieldModel")
            )
        )

        # 1. 会话建立 + 增量窗口工单清单抓取（掉登录自动重登重试一次）
        host = str(pull_config.get("host") or "").strip()
        try:
            cookie = TicketSgOtrsSessionService.ensure_session_cookie(db, pull_config=pull_config)
            open_result = TicketSgOtrsOpenPullService.fetch_tickets_by_search(cookie, pull_config=pull_config)
        except SgOtrsSessionInvalidError:
            logger.info("SG 提取会话失效，重登后重试整轮列表抓取")
            TicketSgOtrsSessionService.invalidate_session_cookie(host)
            cookie = TicketSgOtrsSessionService.ensure_session_cookie(db, pull_config=pull_config)
            open_result = TicketSgOtrsOpenPullService.fetch_tickets_by_search(cookie, pull_config=pull_config)

        # 2. 单轮限量
        open_entries = open_result.entries
        max_tickets = int(pull_config.get("maxTickets") or 50)
        effective_entries = open_entries[:max_tickets]
        if len(effective_entries) < len(open_entries):
            summary["skipReasons"]["truncated_by_max_tickets"] = len(open_entries) - len(effective_entries)
            logger.warning(
                f"SG 工单拉取单轮限量截断: maxTickets={max_tickets}, "
                f"剩余 {len(open_entries) - len(effective_entries)} 单等下一轮"
            )
        summary["recordCount"] = len(open_entries)
        summary["searchCount"] = open_result.search_count
        logger.info(
            f"SG 工单拉取清单完成: 窗口命中={open_result.search_count}, 处理={len(effective_entries)}, dryRun={dry_run}"
        )

        # 3. 逐单处理（dryRun 只构建同步对象与判定，不写库；CSV 无内部 ID，
        #    详情提取按显示号-1 推算 TicketID，双层查重的 sourceRecordId 同值）
        for index, entry in enumerate(effective_entries, start=1):
            logger.info(f"SG 拉取处理工单 {index}/{len(effective_entries)}: no={entry.ticket_no}")
            try:
                cls.sync_single_ticket(
                    db,
                    cookie=cookie,
                    pull_config=pull_config,
                    config=config,
                    ticket_no=entry.ticket_no,
                    ticket_id="",
                    host=host,
                    dry_run=dry_run,
                    force_sync=force_sync,
                    required_fields=required_fields,
                    fallback_user=fallback_user,
                    deferred_current_user_payload=deferred_current_user_payload,
                    summary=summary,
                )
            except SgOtrsSessionInvalidError:
                # 会话失效：重登后当场重试当前单（清单不用重抓，抓取链路不再走全局重试）
                logger.warning(f"SG 拉取工单会话失效，重登后重试: no={entry.ticket_no}")
                TicketSgOtrsSessionService.invalidate_session_cookie(host)
                cookie = TicketSgOtrsSessionService.ensure_session_cookie(db, pull_config=pull_config)
                try:
                    cls.sync_single_ticket(
                        db,
                        cookie=cookie,
                        pull_config=pull_config,
                        config=config,
                        ticket_no=entry.ticket_no,
                        ticket_id="",
                        host=host,
                        dry_run=dry_run,
                        force_sync=force_sync,
                        required_fields=required_fields,
                        fallback_user=fallback_user,
                        deferred_current_user_payload=deferred_current_user_payload,
                        summary=summary,
                    )
                except Exception as exc:
                    summary["failedCount"] += 1
                    summary["failures"].append({"ticketNo": entry.ticket_no, "reason": str(exc)})
                    logger.error(f"SG 拉取工单处理失败(重登重试后): no={entry.ticket_no}, error={exc}")
            except Exception as exc:
                summary["failedCount"] += 1
                summary["failures"].append({"ticketNo": entry.ticket_no, "reason": str(exc)})
                logger.error(f"SG 拉取工单处理失败: no={entry.ticket_no}, error={exc}")

        logger.info(
            f"SG 工单拉取完成: trigger={trigger_source}, queried={summary.get('recordCount')} "
            f"synced={summary.get('syncedCount')} skipped={summary.get('skippedCount')} "
            f"failed={summary.get('failedCount')}, dryRun={dry_run}"
        )
        return summary

    @classmethod
    def sync_single_ticket(
        cls,
        db: Session,
        *,
        cookie: str,
        pull_config: dict[str, Any],
        config: dict[str, Any],
        ticket_no: str,
        ticket_id: str,
        host: str,
        dry_run: bool,
        force_sync: bool,
        required_fields: list[str] | None,
        fallback_user: CurrentUserModel,
        deferred_current_user_payload: dict[str, Any],
        summary: dict[str, Any],
    ) -> None:
        """
        单个工单的提取、转换、去重、冲突检查与入库（异常上抛由编排层记 failures）。

        :param cookie: 当前会话 cookie。
        :param pull_config: 归一化后的 sgPull 配置。
        :param config: 工单同步配置总字典（外部字段模型/飞书凭证来源）。
        :param ticket_no: 显示工单号。
        :param ticket_id: 列表行解析出的内部 TicketID（可为空）。
        :param host: OTRS 域名。
        :param dry_run: 演练模式（只构建与判定，不写库）。
        :param force_sync: 跳过快照增量判断强制入库。
        """
        timeout_sec = int(pull_config.get("timeoutSec") or 30)
        with TicketSgOtrsSessionService.build_http_client(timeout_sec=timeout_sec) as client:
            ticket_data = TicketSgOtrsDetailService.extract_ticket(
                client,
                cookie,
                ticket_no=ticket_no,
                ticket_id=ticket_id,
                host=host,
            )
        sync_object = cls.build_sg_pull_sync_object(
            ticket_data=ticket_data,
            pull_config=pull_config,
            config=config,
            required_fields=required_fields,
        )
        if not sync_object:
            summary["failedCount"] += 1
            summary["failures"].append({"ticketNo": ticket_no, "reason": "record_to_sync_object_failed"})
            return

        # 双层查找：ticketNo 权威，sourceRecordId（OTRS 内部 TicketID）辅助
        existing_ticket = cls._resolve_existing_ticket(
            db,
            ticket_no=sync_object.ticket_no,
            source_record_id=ticket_data.ticket_id,
        )
        if not force_sync:
            should_skip, skip_reason = cls.should_skip_sg_pull_record(
                existing_ticket=existing_ticket,
                sync_object=sync_object,
            )
            if should_skip:
                summary["skippedCount"] += 1
                summary["skipReasons"][skip_reason] = int(summary["skipReasons"].get(skip_reason) or 0) + 1
                return
        conflict_skip, conflict_reason = TicketSyncOwnerService.resolve_scene_owner_conflict(
            existing_ticket,
            owner_scene="bitable_pull",
            conflict_policy=str(pull_config.get("conflictPolicy") or "skip"),
            skip_reason="sg_conflict_bitable_owner",
        )
        if conflict_skip:
            summary["skippedCount"] += 1
            summary["skipReasons"][conflict_reason] = int(summary["skipReasons"].get(conflict_reason) or 0) + 1
            return
        if dry_run:
            # 演练模式：到这里为止的判定与真实链路一致，只差最后写库
            summary["syncedCount"] += 1
            summary.setdefault("dryRunCandidates", []).append(
                {
                    "ticketNo": sync_object.ticket_no,
                    "title": str(sync_object.title or ""),
                    "isNew": existing_ticket is None,
                }
            )
            logger.info(
                f"SG 拉取 dryRun 命中: no={sync_object.ticket_no}, "
                f"isNew={existing_ticket is None}"
            )
            return
        result = TicketSyncService.sync_external_ticket(
            db,
            sync_object,
            fallback_user,
            cls.SYNC_SCENE,
        )
        if not result.is_success:
            summary["failedCount"] += 1
            summary["failures"].append(
                {"ticketNo": sync_object.ticket_no, "reason": result.message}
            )
            return
        summary["syncedCount"] += 1
        summary["syncedTicketNos"].append(sync_object.ticket_no)
        deferred_dispatch = TicketSyncPostProcessService.dispatch_deferred_sync_post_process_task(
            sync_object.model_dump(),
            deferred_current_user_payload,
            cls.SYNC_SCENE,
        )
        if deferred_dispatch.get("mode") != TicketSyncPostProcessService.CELERY_DISPATCH_MODE:
            TicketSyncPostProcessService.run_deferred_sync_post_process(
                sync_object.model_dump(),
                deferred_current_user_payload,
                cls.SYNC_SCENE,
            )

    @classmethod
    def _resolve_existing_ticket(
        cls,
        db: Session,
        *,
        ticket_no: str,
        source_record_id: str,
    ) -> Ticket | None:
        """
        双层查找已存在工单：先按 ticketNo（权威），查不到再按 sourceRecordId（OTRS 内部 TicketID）。

        :return: 已存在工单或 None。
        """
        existing_ticket = TicketDao.get_ticket_by_no_sync(db, ticket_no)
        if existing_ticket is not None:
            return existing_ticket
        if not source_record_id:
            return None
        return TicketDao.get_ticket_by_source_record_sync(db, cls.SOURCE_SYSTEM, source_record_id)

    @classmethod
    def build_sg_pull_sync_object(
        cls,
        *,
        ticket_data: SgOtrsTicketData,
        pull_config: dict[str, Any],
        config: dict[str, Any],
        required_fields: list[str] | None = None,
    ) -> TicketExternalSyncUpsertModel | None:
        """
        将 OTRS 提取结果转换为外部工单同步模型（SN build_service_now_pull_sync_object 同构）。

        实现过程：
        1. 组装显示值字典（顶层合成键 + Ticket Information/Customer Information 原样）；
        2. 内置默认映射 + fieldMappings 配置覆盖（成对替换/追加）；
        3. Service P 码经 priorityMappings 映射内部优先级并成对补齐；
        4. 处理人别名对补齐 + 外部同步字段 → 模型顶层字段别名；
        5. 附件解析（URL 直连优先/否则传飞书）写入 extraData；
        6. 必填字段校验 → recordId/source/extraData（external_field_mapping + sg_otrs_pull 快照）。

        :param ticket_data: OTRS 详情提取结果。
        :param pull_config: 归一化后的 sgPull 配置。
        :param config: 工单同步配置总字典。
        :param required_fields: 外部同步必填字段列表。
        :return: 外部同步模型；缺少关键字段时返回 None。
        """
        info = ticket_data.ticket_information or {}
        customer = ticket_data.customer_information or {}
        # 1. 显示值字典：顶层合成键 + 页面 label 原文键
        customer_name = " ".join(
            part for part in (
                str(customer.get("Firstname") or "").strip(),
                str(customer.get("Lastname") or "").strip(),
            ) if part
        ).strip()
        customer_email = str(customer.get("Email") or customer.get("Username") or "").strip()
        display_values: dict[str, str] = {
            "Ticket No": str(ticket_data.ticket_no or "").strip(),
            "Title": str(ticket_data.title or "").strip(),
            "Email Content": str(ticket_data.email_content or "").strip(),
            "Customer Name": customer_name,
            "Customer Email": customer_email,
            "Customer City": str(customer.get("City") or "").strip(),
            "Customer Country": str(customer.get("Country") or "").strip(),
        }
        for key, value in info.items():
            display_values[str(key)] = str(value or "").strip()

        # 2. 内置默认映射 + 配置覆盖（成对替换/追加，SN 同款）
        mapping_pairs: list[tuple[str, str]] = list(cls.DEFAULT_FIELD_MAPPINGS)
        for row in pull_config.get("fieldMappings") or []:
            if not isinstance(row, dict):
                continue
            source_field = str(row.get("sourceField") or "").strip()
            target_field = str(row.get("targetField") or "").strip()
            if not source_field or not target_field:
                continue
            for index, (default_source, default_target) in enumerate(mapping_pairs):
                if default_source == source_field and default_target == target_field:
                    mapping_pairs[index] = (source_field, target_field)
                    break
            else:
                mapping_pairs.append((source_field, target_field))
        payload: dict[str, Any] = {}
        for source_field, target_field in mapping_pairs:
            value = display_values.get(source_field) or ""
            if str(value).strip():
                payload[target_field] = str(value).strip()
        # 商家固定为 SG Helpdesk（自定义映射提供 ticketVender 时不覆盖）
        if not str(payload.get("ticketVender") or "").strip():
            payload["ticketVender"] = "SG Helpdesk"

        # 3. 优先级：Service 的 P 码查映射表（缺失回退 Priority 字段数字），再成对补齐
        priority_mappings = pull_config.get("priorityMappings") or dict(cls.DEFAULT_PRIORITY_MAPPINGS)
        priority_code = extract_priority_level(display_values.get("Service") or "")
        if not priority_code:
            priority_text = str(display_values.get("Priority") or "").strip()
            priority_code = priority_text[:1] if priority_text[:1].isdigit() else priority_text
        internal_priority = str(priority_mappings.get(priority_code) or "").strip()
        customer_priority, internal_priority = complete_ticket_priority_pair(None, internal_priority)
        if customer_priority:
            payload["customerPriority"] = customer_priority
        if internal_priority:
            payload["internalPriority"] = internal_priority

        # 4. 处理人别名对补齐 + 顶层别名（SN 同款）
        complete_assignee_alias_pair(payload)
        mapping_payload = dict(payload)
        top_level_alias_map = {
            "ticketVender": "projectName",
            "ticketModle": "moduleName",
            "internalOwner": "internalOwnerName",
            "internalOwnerEmail": "internalOwnerEmail",
            "reporterName": "reporterName",
            "reporterEmail": "reporterEmail",
            "currentAssigneeName": "currentAssigneeName",
            "currentAssigneeEmail": "currentAssigneeEmail",
            "ticketStatus": "status",
            "ticketStore": "ticketStore",
            "ticketPos": "ticketPos",
            "ticketSco": "ticketSco",
            "stepReason": "stepReason",
            "l1Response": "l1Response",
            "customerPriority": "customerPriority",
            "internalPriority": "internalPriority",
        }
        for source_key, target_key in top_level_alias_map.items():
            if source_key in payload and payload.get(source_key) not in (None, "", []):
                payload.setdefault(target_key, payload.get(source_key))

        ticket_no = str(payload.get("ticketNo") or "").strip()
        if not ticket_no:
            logger.warning(f"SG 记录缺少工单号，跳过: ticket_id={ticket_data.ticket_id}")
            return None
        # createTime 兼容：OTRS Created 是页面文本（"11/10/2026 17:23 (Asia/Hong_Kong)"），
        # 内部模型要求 datetime，先解析（失败保留原文本由校验兜底拦截并告警）
        if str(payload.get("createTime") or "").strip():
            parsed_created = parse_otrs_datetime(payload.get("createTime"))
            if parsed_created:
                payload["createTime"] = parsed_created
        ticket_url = f"https://{ticket_data.host}/otrs/index.pl?Action=AgentTicketZoom;TicketID={ticket_data.ticket_id}"
        payload["ticketUrl"] = payload.get("ticketUrl") or ticket_url

        # 5. 必填字段校验（SN 同款链）
        normalized_required_fields = [
            str(item or "").strip()
            for item in required_fields
            or TicketSyncConfigService.DEFAULT_EXTERNAL_SYNC_REQUIRED_FIELDS
            if str(item or "").strip()
        ]
        missing_required_fields = [
            field_name
            for field_name in normalized_required_fields
            if payload.get(field_name) in (None, "", [])
        ]
        if missing_required_fields:
            logger.warning(
                f"SG 记录转换外部同步模型失败: ticket_no={ticket_no}, "
                f"missing_required_fields={missing_required_fields}"
            )
            return None

        # 6. 附件解析 + extraData（external_field_mapping 快照 + sg_otrs_pull 元数据）
        attachments = cls._resolve_ticket_attachments(
            config=config,
            pull_config=pull_config,
            images=ticket_data.images,
        )
        pushed_at = parse_otrs_datetime(display_values.get("Created"))
        payload["recordId"] = str(ticket_data.ticket_id or "")
        payload["source"] = {
            "system": cls.SOURCE_SYSTEM,
            "recordId": str(ticket_data.ticket_id or ""),
            "recordUrl": ticket_url or None,
            "pushedAt": pushed_at,
        }
        payload["raw_payload"] = {
            "ticketNo": ticket_data.ticket_no,
            "ticketId": ticket_data.ticket_id,
            "articleId": ticket_data.article_id,
            "queue": ticket_data.queue,
            "state": display_values.get("State") or "",
        }
        extra_data = dict(payload.get("extraData") or {})
        external_field_mapping = (
            dict(extra_data.get("external_field_mapping"))
            if isinstance(extra_data.get("external_field_mapping"), dict)
            else {}
        )
        external_field_mapping.update(mapping_payload)
        external_field_mapping["sgRecordId"] = ticket_data.ticket_id
        extra_data["external_field_mapping"] = external_field_mapping
        if attachments:
            extra_data["sg_otrs_attachments"] = {"otrsImages": attachments}
        extra_data["sg_otrs_pull"] = {
            "recordId": ticket_data.ticket_id,
            "snapshotHash": cls._build_snapshot_hash(payload),
            "sourceSystem": cls.SOURCE_SYSTEM,
            "pulledAt": SyncUtil.now_iso(),
        }
        payload["extraData"] = extra_data
        try:
            return TicketExternalSyncUpsertModel.model_validate(payload)
        except Exception as exc:
            logger.warning(f"SG 记录转换外部同步模型失败: ticket_no={ticket_no}, error={exc}")
            return None

    @classmethod
    def _resolve_ticket_attachments(
        cls,
        *,
        config: dict[str, Any],
        pull_config: dict[str, Any],
        images: list[Any],
    ) -> list[dict[str, Any]]:
        """
        解析邮件图片为附件条目（URL 直连优先，否则传飞书 im 文件）。

        实现过程：
        - always_upload：跳过直连测试一律上传飞书；
        - auto（默认）：不带会话 cookie 匿名 GET 图片 URL，HTTP 200 且响应为图片
          时视为可直连，存 {"name","url"}；否则把已下载的二进制传飞书
          （im/v1/files，feishuAuth 应用凭证），存 {"name","mediaKey","size"}；
        - 未配置飞书凭证时飞书形态降级为跳过并告警（不阻断工单入库）。

        :param config: 工单同步配置总字典（feishuAuth 凭证来源）。
        :param pull_config: 归一化后的 sgPull 配置。
        :param images: SgOtrsTicketImage 列表。
        :return: 附件条目列表（url 形态 / mediaKey 形态混合）。
        """
        if not images:
            return []
        attachment_mode = str(pull_config.get("attachmentMode") or "auto").strip().lower()
        app_id, app_secret = TicketSyncNotifyService.resolve_feishu_auth(config)
        attachments: list[dict[str, Any]] = []
        for image in images:
            name = image.filename or f"otrs_{image.file_id}.png"
            if attachment_mode != "always_upload":
                accessible, _ = cls._test_public_image_url(image.src_url)
                if accessible:
                    attachments.append({"name": name, "url": image.src_url})
                    continue
            if not app_id or not app_secret:
                logger.warning(
                    f"SG 附件无法上传飞书（feishuAuth 凭证未配置），跳过: name={name}"
                )
                continue
            try:
                media_key = TicketSgOtrsSessionService.call_with_retry(
                    lambda img=image: cls._upload_image_to_feishu(
                        app_id=app_id,
                        app_secret=app_secret,
                        image=img,
                    ),
                    f"上传 SG 附件 {name}",
                    max_retries=int(pull_config.get("maxRetries") or 3),
                    delay_sec=int(pull_config.get("retryDelaySec") or 2),
                )
                attachments.append(
                    {"name": name, "mediaKey": media_key, "size": len(image.content), "contentType": image.content_type}
                )
            except Exception as exc:
                logger.warning(f"SG 附件上传飞书失败（跳过不阻断）: name={name}, error={exc}")
        return attachments

    @classmethod
    def _test_public_image_url(cls, url: str) -> tuple[bool, str]:
        """
        匿名直连测试图片 URL（不带会话 cookie）。

        :param url: 图片地址。
        :return: (是否可匿名直连, 失败原因)。
        """
        normalized = str(url or "").strip()
        if not normalized:
            return False, "empty_url"
        try:
            response = httpx.get(normalized, timeout=8, follow_redirects=True)
        except Exception as exc:
            return False, str(exc)
        if response.status_code != 200:
            return False, f"http_{response.status_code}"
        content_type = response.headers.get("Content-Type", "").lower()
        if content_type and "image" not in content_type:
            return False, f"content_type_{content_type}"
        return True, ""

    @classmethod
    def _upload_image_to_feishu(cls, *, app_id: str, app_secret: str, image: Any) -> str:
        """
        上传图片二进制到飞书 im 文件并返回 media_key（同步包装异步上传）。

        实现过程：复用 notify 服务 upload_feishu_file_async（im/v1/files，file_type
        按扩展名归一），SG 拉取链路为同步执行，用 asyncio.run 驱动异步方法
        （与 SN 回写服务嵌套驱动先例同款）。

        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :param image: SgOtrsTicketImage。
        :return: 飞书 file_key（mediaKey）。
        """
        file_type = TicketSyncNotifyService.normalize_feishu_file_type(
            filename=image.filename, content_type=image.content_type
        )
        return asyncio.run(
            TicketSyncNotifyService.upload_feishu_file_async(
                app_id=app_id,
                app_secret=app_secret,
                file_bytes=image.content,
                filename=image.filename or "otrs_image.png",
                file_type=file_type,
            )
        )

    @classmethod
    def _build_snapshot_hash(cls, payload: dict[str, Any]) -> str:
        """
        基于映射后载荷白名单字段计算快照哈希（SN 同款口径）。

        :param payload: 外部同步字段字典。
        :return: SHA256 哈希。
        """
        snapshot_source = {key: payload.get(key) for key in cls.SNAPSHOT_HASH_FIELDS}
        return SyncUtil.text_sha256(json.dumps(snapshot_source, ensure_ascii=False, sort_keys=True, default=str))

    @classmethod
    def should_skip_sg_pull_record(
        cls,
        *,
        existing_ticket: Ticket | None,
        sync_object: TicketExternalSyncUpsertModel,
    ) -> tuple[bool, str]:
        """
        判断 SG 工单是否因快照未变化而跳过入库（SN 同款口径）。

        :param existing_ticket: 已存在工单。
        :param sync_object: 当前转换后的同步对象。
        :return: (是否跳过, 原因)。
        """
        if not existing_ticket or not isinstance(existing_ticket.extra_data, dict):
            return False, ""
        sg_meta = existing_ticket.extra_data.get("sg_otrs_pull")
        if not isinstance(sg_meta, dict):
            return False, ""
        current_meta = (
            sync_object.extra_data.get("sg_otrs_pull") if isinstance(sync_object.extra_data, dict) else {}
        )
        existing_hash = str(sg_meta.get("snapshotHash") or "").strip()
        current_hash = str((current_meta or {}).get("snapshotHash") or "").strip()
        existing_record_id = str(sg_meta.get("recordId") or "").strip()
        current_record_id = str((current_meta or {}).get("recordId") or "").strip()
        if existing_hash and current_hash and existing_hash == current_hash and existing_record_id == current_record_id:
            return True, "snapshot_not_changed"
        return False, ""
