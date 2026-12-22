"""
工单 ServiceNow 拉取服务（snowPull）。

该服务只负责 ServiceNow Table API 拉取、编码查询窗口计算、字段映射、快照去重与来源冲突检查；
真正的工单入库和延后后处理继续调用 TicketSyncService 的同步主链路，避免复制外部同步业务逻辑。

设计要点（详见 wiki/features/ticket-snow-pull-design.md）：
1. 只读护栏：HTTP 封装仅允许 GET，非 GET 直接抛错；
2. 幂等：ticketNo（=SN number）为权威主键，sys_id 辅助核对；
3. 变更检测：sys_updated_on 时间窗增量 + 映射后载荷白名单快照哈希；
4. 来源冲突：ticketNo 命中存量单属于 bitable_pull 场景且 policy=skip 时跳过。
"""

import hashlib
import json
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from module_admin.entity.vo.user_vo import CurrentUserModel
from modules.credential.service.credential_resolve_service import CredentialResolveService
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.dao.ticket_service_now_reconcile_dao import SnowReconcileCandidate
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.entity.vo.ticket_vo import TicketExternalSyncUpsertModel, TicketSyncAutomationModel
from modules.ticket.service.collaboration.ticket_comment_core_service import TicketCommentCoreService
from modules.ticket.service.sync.ticket_external_facts_service import TicketExternalFactsService
from modules.ticket.service.sync.ticket_external_group_scope_service import TicketExternalGroupScopeService
from modules.ticket.service.sync.ticket_pull_snapshot_service import TicketPullSnapshotService
from modules.ticket.service.sync.ticket_service_now_ack_recovery_service import (
    AckWriteCandidate,
    TicketServiceNowAckRecoveryService,
)
from modules.ticket.service.sync.ticket_service_now_ack_write_service import TicketServiceNowAckWriteService
from modules.ticket.service.sync.ticket_service_now_attachment_sync_service import (
    TicketServiceNowAttachmentSyncService,
)
from modules.ticket.service.sync.ticket_service_now_variable_service import TicketServiceNowVariableService
from modules.ticket.service.sync.ticket_snow_reconcile_observation_service import TicketSnowReconcileObservationService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_owner_service import TicketSyncOwnerService
from modules.ticket.service.sync.ticket_sync_post_process_service import TicketSyncPostProcessService
from modules.ticket.service.sync.ticket_sync_service import TicketSyncService
from modules.ticket.util.sync_util import SyncUtil
from modules.ticket.util.ticket_external_sla_util import ticket_type_fields
from modules.ticket.util.ticket_person_alias_util import complete_assignee_alias_pair
from modules.ticket.util.ticket_priority_util import complete_ticket_priority_pair
from modules.ticket.util.ticket_service_now_query_util import ServiceNowQueryUtil
from modules.ticket.util.ticket_service_now_table_api_util import ServiceNowTableApiUtil
from modules.ticket.util.ticket_snow_comment_text_util import parse_comment_aggregate_text
from utils.log_util import logger


class TicketServiceNowPullService:
    """
    工单 ServiceNow 拉取服务。

    与 TicketBitablePullService 同构：run_service_now_pull_services 为主入口，
    build_service_now_pull_sync_object 负责 SN 记录到外部同步模型的转换，
    should_skip_service_now_pull_record 负责快照去重判断。
    """

    # 来源系统标识与同步场景编码（与场景×步骤开关总表的 snow_pull 列对应）
    SOURCE_SYSTEM = "snow_pull"
    SYNC_SCENE = "snow_pull"
    # 分页循环防护：单表单轮最大页数，超出按异常截断记日志
    MAX_PAGES_PER_TABLE = 200

    @classmethod
    def build_system_current_user(cls) -> CurrentUserModel:
        """
        构造后台任务使用的系统用户上下文。

        :return: 包含空权限、空角色和 system 用户信息的当前用户模型。
        """
        return CurrentUserModel.model_validate(cls.build_system_current_user_payload())

    @classmethod
    def build_system_current_user_payload(cls) -> dict[str, Any]:
        """
        构造可跨 Celery 序列化的系统用户载荷。

        :return: 满足 CurrentUserModel 校验要求的用户字典。
        """
        return {
            "permissions": [],
            "roles": [],
            "user": {"userId": 0, "userName": "system", "nickName": "system"},
        }

    @classmethod
    def normalize_current_user_payload(cls, current_user_payload: dict[str, Any] | None) -> dict[str, Any]:
        """
        归一化延后后处理任务的当前用户载荷。

        :param current_user_payload: Celery 或本地后台任务传入的当前用户字典。
        :return: 补齐 permissions、roles 和 user 后的当前用户字典。
        """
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
    def run_service_now_pull_services(
        cls,
        db: Session,
        *,
        trigger_source: str,
        current_user: CurrentUserModel | None = None,
        service_now_pull_override: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        执行 ServiceNow 工单拉取并复用外部同步逻辑入库。

        :param db: 数据库会话。
        :param trigger_source: 触发来源，支持 manual/scheduler。
        :param current_user: 当前用户，定时任务场景可为空。
        :param service_now_pull_override: 任务级覆盖配置（支持 snowPull 嵌套或平铺两种写法）。
        :return: 执行结果摘要。
        """
        config = TicketSyncConfigService.load_sync_config_sync(db)
        pull_config = TicketSyncConfigService.normalize_service_now_pull_config(config.get("snowPull"))

        task_automation_override: dict[str, Any] | None = None
        if isinstance(service_now_pull_override, dict):
            nested_override = (
                service_now_pull_override.get("snowPull")
                if isinstance(service_now_pull_override.get("snowPull"), dict)
                else service_now_pull_override
            )
            if isinstance(nested_override, dict) and isinstance(nested_override.get("automation"), dict):
                task_automation_override = dict(nested_override["automation"])
            # 表级查询覆盖逐字段合并，防止一次性 queryOverride 丢失已配置字段映射。
            if isinstance(nested_override, dict) and isinstance(nested_override.get("tables"), list):
                table_configs = {row["table"]: dict(row) for row in pull_config.get("tables") or []}
                for table_override in nested_override["tables"]:
                    if not isinstance(table_override, dict):
                        continue
                    table_name = str(table_override.get("table") or "").strip()
                    if table_name:
                        table_configs[table_name] = {**table_configs.get(table_name, {}), **table_override}
                nested_override = {**nested_override, "tables": list(table_configs.values())}
            pull_config = TicketSyncConfigService.merge_non_empty_runtime_override(pull_config, nested_override)
        pull_config = TicketSyncConfigService.normalize_service_now_pull_config(pull_config)

        if not pull_config.get("enabled"):
            logger.info(f"ServiceNow 工单拉取已跳过: enabled=false, trigger={trigger_source}")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "ServiceNow 拉取未启用"}

        enabled_tables = [item for item in pull_config.get("tables") or [] if item.get("enabled")]
        config_errors: list[str] = []
        if not str(pull_config.get("instanceUrl") or "").strip():
            config_errors.append("instanceUrl")
        if not str(pull_config.get("credentialBindingId") or "").strip():
            config_errors.append("credentialBindingId")
        if not enabled_tables:
            config_errors.append("tables.enabled")
        if config_errors:
            return {
                "triggerSource": trigger_source,
                "skipped": True,
                "skipReason": f"ServiceNow 拉取配置不完整: {', '.join(config_errors)}",
                "configErrors": config_errors,
            }

        force_sync = SyncUtil.to_bool(pull_config.get("forceSync"), False)
        # 强制状态同步（任务参数 forceStatusSync）：守卫跳过"文本未变化"拦截、回写状态列按
        # 最新外部文本映射写入（订正/修复场景）；同时隐含绕过快照去重重跑同步。
        force_status_sync = SyncUtil.to_bool(pull_config.get("forceStatusSync"), False)
        # 必填字段优先级：模型"SN必填"开关（snowRequired）派生 > 模型"默认必填"（required）派生 >
        # 内置兜底。未配置任何 SN 必填字段时回落现有链（行为不变）。
        required_fields = TicketSyncConfigService.derive_snow_required_fields_from_external_field_model(
            config.get("externalFieldModel")
        ) or TicketSyncConfigService.derive_required_fields_from_external_field_model(config.get("externalFieldModel"))
        summary = {
            "triggerSource": trigger_source,
            "skipped": False,
            "forceSync": force_sync,
            "forceStatusSync": force_status_sync,
            "conflictPolicy": pull_config.get("conflictPolicy"),
            "recordCount": 0,
            "syncedCount": 0,
            "skippedCount": 0,
            "failedCount": 0,
            "skipReasons": {},
            "failures": [],
        }
        fallback_user = current_user or cls.build_system_current_user()
        deferred_current_user_payload = (
            cls.build_system_current_user_payload()
            if current_user is None
            else cls.normalize_current_user_payload(current_user.model_dump())
        )
        automation_model = (
            TicketSyncAutomationModel.model_validate(task_automation_override)
            if task_automation_override is not None
            else None
        )

        # 凭证绑定解析出 Basic 认证头（绑定校验强制 basic_auth 投影，账密不落配置明文）
        instance_url = str(pull_config.get("instanceUrl") or "").strip().rstrip("/")
        try:
            auth_headers = CredentialResolveService.resolve_http_headers_sync(
                db,
                pull_config.get("credentialBindingId"),
                target_url=instance_url,
            )
        except Exception as exc:
            logger.error(
                f"ServiceNow 拉取凭证绑定解析失败: binding_id={pull_config.get('credentialBindingId')}, error={exc}"
            )
            summary["failedCount"] += 1
            summary["failures"].append({"reason": "credential_resolve_failed", "detail": str(exc)})
            return summary
        request_headers = {"Accept": "application/json", "User-Agent": "api-test-platform-snow-pull/1.0"}
        request_headers.update(auth_headers)

        for table_config in enabled_tables:
            table = str(table_config.get("table") or "").strip()
            if not table:
                continue
            table_summary = cls._pull_single_table(
                db,
                pull_config=pull_config,
                table_config=table_config,
                table=table,
                instance_url=instance_url,
                request_headers=request_headers,
                automation_model=automation_model,
                required_fields=required_fields,
                fallback_user=fallback_user,
                deferred_current_user_payload=deferred_current_user_payload,
                force_sync=force_sync,
                force_status_sync=force_status_sync,
            )
            cls._merge_table_summary(summary, table_summary)

        logger.info(
            f"ServiceNow 工单拉取完成: trigger={trigger_source}, queried={summary.get('recordCount')} "
            f"synced={summary.get('syncedCount')} skipped={summary.get('skippedCount')} "
            f"failed={summary.get('failedCount')}"
        )
        return summary

    @classmethod
    def _merge_table_summary(cls, summary: dict[str, Any], table_summary: dict[str, Any]) -> None:
        """把单表执行摘要合并进总摘要（累加计数、合并原因与失败明细）。"""
        for count_key in ("recordCount", "syncedCount", "skippedCount", "failedCount"):
            summary[count_key] = int(summary.get(count_key) or 0) + int(table_summary.get(count_key) or 0)
        for reason, count in (table_summary.get("skipReasons") or {}).items():
            summary["skipReasons"][reason] = int(summary["skipReasons"].get(reason) or 0) + int(count)
        summary.setdefault("failures", []).extend(table_summary.get("failures") or [])
        # 接单是独立链路：总摘要保留各结果桶及逐单失败，不能只停留在表级摘要。
        if isinstance(table_summary.get("ackWrite"), dict):
            ack_total = summary.setdefault("ackWrite", TicketServiceNowAckWriteService.empty_summary(0))
            for key, value in table_summary["ackWrite"].items():
                if isinstance(value, int):
                    ack_total[key] = int(ack_total.get(key) or 0) + value
            ack_total.setdefault("failures", []).extend(table_summary["ackWrite"].get("failures") or [])

    @classmethod
    def _pull_single_table(
        cls,
        db: Session,
        *,
        pull_config: dict[str, Any],
        table_config: dict[str, Any],
        table: str,
        instance_url: str,
        request_headers: dict[str, str],
        automation_model: TicketSyncAutomationModel | None,
        required_fields: list[str] | None,
        fallback_user: CurrentUserModel,
        deferred_current_user_payload: dict[str, Any],
        force_sync: bool,
        force_status_sync: bool = False,
    ) -> dict[str, Any]:
        """
        拉取单张 ServiceNow 表并逐条入库。

        :return: 该表的执行摘要（recordCount/syncedCount/skippedCount/failedCount/skipReasons/failures）。
        """
        table_summary: dict[str, Any] = {
            "recordCount": 0,
            "syncedCount": 0,
            "skippedCount": 0,
            "failedCount": 0,
            "skipReasons": {},
            "failures": [],
        }
        queries = ServiceNowQueryUtil.build_queries(pull_config, table_config)
        page_size = int(pull_config.get("pageSize") or 200)
        # 本轮窗口内处理的记录清单（sys_id, ticket_no），供评论同步段按批查询 journal
        processed_records: list[tuple[str, str]] = []
        # 接单回写候选（ackWrite）：本轮"新建且同步成功"的工单（sys_id + 工单号 + SN 原始记录 + 内部工单 ID）
        ack_write_candidates: list[dict[str, Any]] = []
        # 跨查询去重：多条查询（如括号语义拆分的互斥/重叠子查询）可能返回同一工单，按 sys_id 跳过
        seen_sys_ids: set[str] = set()
        try:
            for query in queries:
                # 分页循环：offset 前进直到返回不足一页；seen_offsets 防御异常服务端重复返回同页
                offset = 0
                seen_offsets: set[int] = set()
                while True:
                    if offset in seen_offsets:
                        logger.error(f"ServiceNow 拉取分页循环熔断: table={table}, query={query[:60]}, offset={offset}")
                        table_summary["failedCount"] += 1
                        table_summary["failures"].append({"table": table, "reason": "pagination_loop_detected"})
                        break
                    seen_offsets.add(offset)
                    records, has_more = cls.request_service_now_records(
                        instance_url=instance_url,
                        table=table,
                        query=query,
                        page_size=page_size,
                        offset=offset,
                        headers=request_headers,
                    )
                    records = TicketExternalGroupScopeService.confirm_records(
                        records=records,
                        query_override=table_config.get("queryOverride"),
                        instance_url=instance_url,
                        table=table,
                        headers=request_headers,
                    )
                    table_summary["recordCount"] += len(records)
                    legacy_observations: list[tuple[SnowReconcileCandidate, dict[str, Any]]] = []
                    for record in records:
                        record_sys_id = str(record.get("sys_id") or "").strip()
                        record_no = str(record.get("number") or "").strip()
                        if record_sys_id in seen_sys_ids:
                            # 多查询重叠的同一工单：只处理一次
                            table_summary["skippedCount"] += 1
                            summary_key = "duplicate_across_queries"
                            prior = int(table_summary["skipReasons"].get(summary_key) or 0)
                            table_summary["skipReasons"][summary_key] = prior + 1
                            continue
                        if record_sys_id:
                            seen_sys_ids.add(record_sys_id)
                        if record_sys_id and record_no:
                            processed_records.append((record_sys_id, record_no))
                        cls.sync_single_record(
                            db,
                            record=record,
                            table=table,
                            pull_config=pull_config,
                            table_config=table_config,
                            automation_model=automation_model,
                            required_fields=required_fields,
                            fallback_user=fallback_user,
                            deferred_current_user_payload=deferred_current_user_payload,
                            force_sync=force_sync,
                            force_status_sync=force_status_sync,
                            summary=table_summary,
                            ack_write_candidates=ack_write_candidates,
                            request_headers=request_headers,
                            legacy_observations=legacy_observations,
                        )
                    if legacy_observations:
                        # 历史来源的回流仅观察外部状态，整页批量更新，不覆盖原来的来源和人员。
                        observation_config = {
                            **TicketSyncConfigService.load_sync_config_sync(db), "snowPull": pull_config,
                        }
                        try:
                            snapshots = TicketSnowReconcileObservationService.apply_batch(
                                db, candidates=[item[0] for item in legacy_observations],
                                records={item[0].ticket_no: item[1] for item in legacy_observations},
                                table=table, config=observation_config, force=force_status_sync,
                            )
                            results = TicketSnowReconcileObservationService.writeback_observations(
                                db, snapshots, observation_config,
                            )
                            table_summary["failedCount"] += sum(item.failed for item in results.values())
                            logger.info(f"SN主拉取历史来源状态核验: table={table}, count={len(snapshots)}")
                        except Exception as exc:
                            db.rollback()
                            table_summary["failedCount"] += len(legacy_observations)
                            table_summary["failures"].append({"table": table, "reason": str(exc)})
                            logger.exception(f"SN主拉取历史来源状态核验失败: table={table}, error={exc}")
                    if not has_more:
                        break
                    offset += page_size
                    if len(seen_offsets) >= cls.MAX_PAGES_PER_TABLE:
                        logger.error(f"ServiceNow 拉取超出单轮最大页数: table={table}, pages={len(seen_offsets)}")
                        table_summary["failedCount"] += 1
                        table_summary["failures"].append({"table": table, "reason": "max_pages_exceeded"})
                        break
        except Exception as exc:
            # 数据库超时后也必须结束失效事务，避免连累后续表和独立同步段。
            db.rollback()
            logger.exception(f"ServiceNow 拉取单表失败: table={table}, error={exc}")
            table_summary["failedCount"] += 1
            table_summary["failures"].append({"table": table, "reason": str(exc)})
        # 接单回写段（ackWrite）：对本轮"新建且同步成功"的工单把 assigned_to 写回 SN 表示已接单
        try:
            cls._run_ack_write_segment(
                db,
                pull_config=pull_config,
                table=table,
                instance_url=instance_url,
                request_headers=request_headers,
                ack_write_candidates=ack_write_candidates,
                summary=table_summary,
            )
        except Exception as exc:
            # 接单回写失败不影响工单数据，只记日志与失败明细
            logger.exception(f"ServiceNow 接单回写失败: table={table}, error={exc}")
            table_summary["failures"].append({"table": table, "reason": f"ack_write_failed: {exc}"})
        # 评论同步段（二期，独立通道）：不依赖工单是否入库更新，只要窗口内记录的工单存在即同步
        try:
            comment_summary = cls._sync_table_comments(
                db,
                pull_config=pull_config,
                table=table,
                instance_url=instance_url,
                request_headers=request_headers,
                processed_records=processed_records,
                page_size=page_size,
            )
            if comment_summary:
                table_summary["commentSync"] = comment_summary
        except Exception as exc:
            # 评论同步失败不影响工单数据，只记日志与失败明细
            logger.exception(f"ServiceNow 评论同步失败: table={table}, error={exc}")
            table_summary["failures"].append({"table": table, "reason": f"comment_sync_failed: {exc}"})
        # 附件同步段（独立通道）：sys_attachment 采集 → 飞书位表附件列追加上传；
        # 与评论段同级触发（窗口内单），不依赖快照哈希变化（纯附件追加不改工单哈希）
        try:
            attachment_summary = TicketServiceNowAttachmentSyncService.sync_table_attachments(
                db,
                pull_config=pull_config,
                table=table,
                instance_url=instance_url,
                request_headers=request_headers,
                processed_records=processed_records,
                page_size=page_size,
            )
            if attachment_summary:
                table_summary["attachmentSync"] = attachment_summary
        except Exception as exc:
            # 附件同步失败不影响工单数据，只记日志与失败明细
            logger.exception(f"ServiceNow 附件同步失败: table={table}, error={exc}")
            table_summary["failures"].append({"table": table, "reason": f"attachment_sync_failed: {exc}"})
        return table_summary

    @classmethod
    def sync_single_record(
        cls,
        db: Session,
        *,
        record: dict[str, Any],
        table: str,
        pull_config: dict[str, Any],
        table_config: dict[str, Any],
        automation_model: TicketSyncAutomationModel | None,
        required_fields: list[str] | None,
        fallback_user: CurrentUserModel,
        deferred_current_user_payload: dict[str, Any],
        force_sync: bool,
        summary: dict[str, Any],
        force_status_sync: bool = False,
        ack_write_candidates: list[dict[str, Any]] | None = None,
        request_headers: dict[str, Any] | None = None,
        legacy_observations: list[tuple[SnowReconcileCandidate, dict[str, Any]]] | None = None,
    ) -> None:
        """
        单条 ServiceNow 记录的转换、去重、冲突检查与入库（异常兜底到 failures，不中断整批）。

        :param ack_write_candidates: 接单回写候选收集容器（可空）；同步成功的新单追加进该列表，
            由表级拉取结束后统一执行接单回写段。
        :param request_headers: SN 请求头（含 Authorization）；透传给转换函数供
            sc_task 描述为空时二段拉取父单表单变量。
        :param legacy_observations: 历史来源冲突时的状态观察集合，由表级批次提交。
        :param force_status_sync: 强制状态同步：绕过快照去重与状态守卫，内部状态与回写状态列
            都按最新外部文本正确映射写入（订正/修复场景用）。
        """
        summary["recordCount"] = summary.get("recordCount", 0)
        sys_id = str(record.get("sys_id") or "").strip()
        sync_object = cls.build_service_now_pull_sync_object(
            record=record,
            table=table,
            config=pull_config,
            table_config=table_config,
            required_fields=required_fields,
            request_headers=request_headers,
        )
        if not sync_object:
            summary["failedCount"] += 1
            summary["failures"].append({"recordId": sys_id, "table": table, "reason": "record_to_sync_object_failed"})
            return
        sync_object = sync_object.model_copy(update={"automation": automation_model})

        # 双层查找：ticketNo 权威，sys_id 辅助（含改号分支与冲突策略），详见设计文档第 3/6 节
        existing_ticket, lookup_note = cls._resolve_existing_ticket(
            db,
            ticket_no=sync_object.ticket_no,
            sys_id=sys_id,
        )
        # 新单判定：双层查找都未命中（接单回写只对新建工单触发，存量单不补写）
        is_new_ticket = existing_ticket is None
        if lookup_note:
            # 改号分支已把旧工单号更新为新号；此处记录强告警供人工审计
            logger.warning(f"ServiceNow 工单改号分支: {lookup_note}")
        if not (force_sync or force_status_sync):
            should_skip, skip_reason = cls.should_skip_service_now_pull_record(
                existing_ticket=existing_ticket,
                sync_object=sync_object,
            )
            if should_skip:
                if existing_ticket and skip_reason == "snapshot_not_changed":
                    # 快照未变也要刷新快照留痕（pulledAt 等），但不重新入库
                    TicketPullSnapshotService.refresh(
                        db, existing_ticket, cls.SYNC_SCENE, sync_object.extra_data, pull_config
                    )
                summary["skippedCount"] += 1
                summary["skipReasons"][skip_reason] = int(summary["skipReasons"].get(skip_reason) or 0) + 1
                return
        conflict_skip, conflict_reason = cls.resolve_service_now_conflict(
            existing_ticket=existing_ticket,
            conflict_policy=str(pull_config.get("conflictPolicy") or "skip"),
        )
        if conflict_skip:
            if (existing_ticket is not None and legacy_observations is not None
                    and (pull_config.get("reconcile") or {}).get("legacyEnabled", True)):
                extra = existing_ticket.extra_data or {}
                previous = extra.get("external_field_mapping") or {}
                raw_state = TicketExternalFactsService.text(record.get("state"))
                scope = record.get("externalGroupInScope")
                customer = previous.get("customerExternalStatus")
                if raw_state and (raw_state != previous.get("ticketStatus")
                                  or raw_state != customer
                                  or isinstance(scope, bool) and scope != previous.get("externalGroupInScope")):
                    legacy_observations.append((SnowReconcileCandidate(
                        existing_ticket.ticket_id, existing_ticket.ticket_no, existing_ticket.status, False,
                        previous.get("handlingRequired"), (extra.get("external_sync") or {}).get("revision"),
                        str((extra.get("snowReconcile") or {}).get("lastCheckedAt") or ""), False,
                    ), record))
            summary["skippedCount"] += 1
            summary["skipReasons"][conflict_reason] = int(summary["skipReasons"].get(conflict_reason) or 0) + 1
            return
        try:
            result = TicketSyncService.sync_external_ticket(
                db,
                sync_object,
                fallback_user,
                cls.SYNC_SCENE,
                force_status_sync=force_status_sync,
            )
            if result.is_success:
                summary["syncedCount"] += 1
                # 接单回写候选：仅"新建且同步成功"的工单（存量单/快照未变/冲突跳过的单不触发）
                if ack_write_candidates is not None and is_new_ticket:
                    result_data = result.result if isinstance(result.result, dict) else {}
                    ticket_id = SyncUtil.safe_int(result_data.get("ticketId"))
                    if not ticket_id:
                        raise ValueError("ack_candidate_missing_sync_ticket_id")
                    candidate = {
                        "sysId": sys_id,
                        "ticketNo": sync_object.ticket_no,
                        "record": record,
                        "ticketId": ticket_id,
                    }
                    # 意图先落库再交给表尾 HTTP 段，后处理或进程中断后可独立恢复。
                    TicketServiceNowAckRecoveryService.prepare_intent(
                        db,
                        candidate=AckWriteCandidate(ticket_id, sys_id, sync_object.ticket_no),
                        instance_url=str(pull_config.get("instanceUrl") or "").rstrip("/"),
                        table=table,
                        ack_config=pull_config.get("ackWrite") or {},
                    )
                    ack_write_candidates.append(candidate)
                # 延后后处理派发对所有同步成功单（新建与存量更新）都必须执行：
                # 12-18 提交 585ead1e 曾把本赋值误缩进进 is_new_ticket 分支，导致存量单
                # 更新时 deferred_dispatch 未赋值即被下方引用，UnboundLocalError 把
                # 已成功落库的更新在收尾阶段炸成 failedCount（字段更新被回滚/后处理被吞）。
                deferred_dispatch = TicketSyncPostProcessService.dispatch_deferred_sync_post_process_task(
                    sync_object.model_dump(),
                    deferred_current_user_payload,
                    cls.SYNC_SCENE,
                    force_status_sync=force_status_sync,
                )
                if deferred_dispatch.get("mode") != TicketSyncPostProcessService.CELERY_DISPATCH_MODE:
                    TicketSyncPostProcessService.run_deferred_sync_post_process(
                        sync_object.model_dump(),
                        deferred_current_user_payload,
                        cls.SYNC_SCENE,
                    )
            else:
                summary["failedCount"] += 1
                summary["failures"].append(
                    {"recordId": sys_id, "ticketNo": sync_object.ticket_no, "reason": result.message}
                )
        except Exception as exc:
            logger.exception(
                f"ServiceNow 工单入库失败: sys_id={sys_id}, ticket_no={sync_object.ticket_no}, error={exc}"
            )
            summary["failedCount"] += 1
            summary["failures"].append(
                {"recordId": sys_id, "ticketNo": sync_object.ticket_no, "reason": str(exc)}
            )

    @classmethod
    def _resolve_existing_ticket(
        cls,
        db: Session,
        *,
        ticket_no: str,
        sys_id: str,
    ) -> tuple[Ticket | None, str]:
        """
        双层查找已存在工单：先按 ticketNo（权威），查不到再按 sourceRecordId（sys_id 辅助）。

        改号分支：sys_id 命中但工单号不同（SN 侧改号，极端场景），把旧工单号更新为最新号并返回
        强告警说明，后续 sync_external_ticket 按新号命中同一工单更新，绝不另建新单。

        :return: (已存在工单或 None, 改号说明文本或空串)。
        """
        existing_ticket = TicketDao.get_ticket_by_no_sync(db, ticket_no)
        if existing_ticket is not None:
            return existing_ticket, ""
        if not sys_id:
            return None, ""
        existing_ticket = TicketDao.get_ticket_by_source_record_sync(db, cls.SOURCE_SYSTEM, sys_id)
        if existing_ticket is None:
            return None, ""
        old_no = str(existing_ticket.ticket_no or "").strip()
        if old_no == ticket_no:
            return existing_ticket, ""
        TicketDao.update_ticket_sync(db, existing_ticket.ticket_id, {"ticket_no": ticket_no})
        note = f"sys_id={sys_id} 工单号从 {old_no} 变更为 {ticket_no}，已按同一工单更新"
        return existing_ticket, note

    @classmethod
    def request_service_now_records(
        cls,
        *,
        instance_url: str,
        table: str,
        query: str,
        page_size: int,
        offset: int,
        headers: dict[str, str],
    ) -> tuple[list[dict[str, Any]], bool]:
        """
        调用 ServiceNow Table API 工单列表查询（只读 GET 护栏）。

        :param instance_url: 实例地址（如 https://dfiretailgroupdev.service-now.com）。
        :param table: 表名（incident/sc_task）。
        :param query: 编码查询。
        :param page_size: 单页条数。
        :param offset: 分页偏移。
        :param headers: 请求头（含凭证绑定解析出的 Authorization）。
        :return: (记录列表, 是否还有下一页)。
        """
        fields = (
            "sys_id,number,task_effective_number,short_description,description,state,priority,"
            "sys_created_on,sys_updated_on,sys_updated_by,caller_id,caller_id.email,assigned_to,"
            "assigned_to.email,assignment_group,u_dfi_subcategory,category,subcategory,contact_type,"
            "opened_by,requested_for,requested_for.email,u_site,location,"
            "request_item.requested_for,request_item.requested_for.email,u_rich_description,"
            "close_code,close_notes,resolved_at,resolved_by,closed_at,closed_by,"
            "hold_reason,impact,urgency,severity,u_source_system,u_vendor_ticket_number,"
            "request_item,parent"
        )
        records, has_more = cls._request_service_now_list(
            instance_url=instance_url,
            table=table,
            query=query,
            page_size=page_size,
            offset=offset,
            headers=headers,
            fields=fields,
            display_value=True,
        )
        return records, has_more

    @classmethod
    def _request_service_now_list(
        cls,
        *,
        instance_url: str,
        table: str,
        query: str,
        page_size: int,
        offset: int,
        headers: dict[str, str],
        fields: str,
        display_value: bool,
    ) -> tuple[list[dict[str, Any]], bool]:
        """
        ServiceNow Table API 通用只读 GET 查询（委托 ServiceNowTableApiUtil）。

        实现已下沉 util 层（附件同步子服务共用，消除拉取服务↔附件子服务循环导入）；
        本方法保留作拉取链路调用入口与测试桩位置。

        :param instance_url: 实例地址。
        :param table: 表名（incident/sc_task/sys_attachment 等）。
        :param query: 编码查询。
        :param page_size: 单页条数。
        :param offset: 分页偏移。
        :param headers: 请求头（含 Authorization）。
        :param fields: sysparm_fields 字段白名单。
        :param display_value: 是否返回显示文本。
        :return: (记录列表, 是否还有下一页)。
        """
        return ServiceNowTableApiUtil.request_list(
            instance_url=instance_url,
            table=table,
            query=query,
            page_size=page_size,
            offset=offset,
            headers=headers,
            fields=fields,
            display_value=display_value,
        )

    # ServiceNow 字段 → 外部同步字段的内置默认映射；table_config.fieldMappings 提供时覆盖同名字段。
    # 支持同一 sourceField 映射到多个 targetField（成对 list，配置覆盖按 sourceField+targetField 匹配）。
    # incident 与 sc_task 共用：incident 无 requested_for/request_item（空值跳过）、sc_task 无 caller_id
    # （空值跳过），申请人/报障人统一落 reporterName——sc_task 的申请人在父单 RITM 上，走
    # request_item.requested_for dot-walk 获取（实例实证可用）；u_site/location 供门店识别。
    # caller_id/requested_for 同时映射 firstLineAssigneeName：一线字段默认值=报告人，
    # 工单人员规则（ticketAssignments）命中时复写覆盖；无规则配置时保持现状语义平滑兼容。
    # close_notes→stepReason（2026-12-10 起）：SN 关闭备注（解决说明）幂等同步为内部"排查过程"评论，
    # 只映射非空值；close_code/resolved_* 等扩展字段不默认映射，留配置 fieldMappings 按需启用。
    DEFAULT_FIELD_MAPPINGS: list[tuple[str, str]] = [
        ("number", "ticketNo"),
        ("short_description", "title"),
        ("description", "description"),
        ("sys_created_on", "createTime"),
        ("caller_id", "reporterName"),
        ("caller_id.email", "reporterEmail"),
        ("caller_id", "firstLineAssigneeName"),
        ("requested_for", "reporterName"),
        ("requested_for.email", "reporterEmail"),
        ("requested_for", "firstLineAssigneeName"),
        ("request_item.requested_for", "reporterName"),
        ("request_item.requested_for.email", "reporterEmail"),
        ("request_item.requested_for", "firstLineAssigneeName"),
        ("assigned_to", "currentAssigneeName"),
        ("assigned_to.email", "currentAssigneeEmail"),
        ("assignment_group", "internalOwner"),
        ("u_dfi_subcategory", "ticketModle"),
        ("state", "ticketStatus"),
        ("close_notes", "stepReason"),
    ]

    # ServiceNow 优先级数字编码 → 内部优先级（P 码）；可通过 snowPull.priorityMappings 覆盖
    DEFAULT_PRIORITY_MAPPINGS: dict[str, str] = {
        "1": "P0",
        "2": "P1",
        "3": "P2",
        "4": "P3",
        "5": "P3",
    }

    @classmethod
    def build_service_now_pull_sync_object(
        cls,
        *,
        record: dict[str, Any],
        table: str,
        config: dict[str, Any],
        table_config: dict[str, Any],
        required_fields: list[str] | None = None,
        request_headers: dict[str, str] | None = None,
    ) -> TicketExternalSyncUpsertModel | None:
        """
        将 ServiceNow 记录（display_value 模式）转换为外部工单同步模型。

        :param record: SN 记录（display_value=true，引用字段为人名/组名/显示文本）。
        :param table: 表名（incident/sc_task）。
        :param config: 归一化后的 snowPull 配置。
        :param table_config: 单表配置（含 fieldMappings/requiredFields 覆盖）。
        :param required_fields: 外部同步必填字段列表，来源于外部字段模型。
        :param request_headers: SN 请求头（含凭证投影的 Authorization）；提供且当前表为
            sc_task 时，描述为空会触发父单 RITM 表单变量二段拉取补描述（失败不阻断）。
        :return: 外部同步模型，缺少关键字段时返回 None。
        """
        sys_id = str(record.get("sys_id") or "").strip()
        if not sys_id:
            logger.warning(f"ServiceNow 记录缺少 sys_id，跳过: table={table}, record={str(record)[:200]}")
            return None
        instance_url = str(config.get("instanceUrl") or "").strip().rstrip("/")
        # 组装显示值字典：SN display_value 模式下值就是字符串；非字符串（嵌套对象）按原始值兜底取 value
        display_values: dict[str, Any] = {}
        for key, value in record.items():
            if isinstance(value, dict):
                display_values[key] = str(value.get("display_value") or value.get("value") or "").strip()
            else:
                display_values[key] = str(value or "").strip()

        # 1. 内置默认映射 + 配置覆盖（fieldMappings: [{sourceField, targetField}]）。
        # 默认映射为成对 list，支持同一 sourceField 映射到多个 targetField；
        # 配置覆盖按 (sourceField, targetField) 成对匹配：同对存在时替换，
        # 新增对（含同 sourceField 多 target）直接追加，不再按 sourceField 整体顶掉。
        field_mappings = table_config.get("fieldMappings") or []
        mapping_pairs: list[tuple[str, str]] = list(cls.DEFAULT_FIELD_MAPPINGS)
        for row in field_mappings or []:
            if not isinstance(row, dict):
                continue
            source_field = str(row.get("sourceField") or "").strip()
            target_field = str(row.get("targetField") or "").strip()
            if not source_field or not target_field:
                continue
            # 同 source+target 已存在则替换（用户改语义），否则追加（用户加一对多映射）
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
        # 商家/来源系统固定为 ServiceNow（自定义映射提供 ticketVender 时不覆盖）
        if not str(payload.get("ticketVender") or "").strip():
            payload["ticketVender"] = "ServiceNow"
        # 2. 优先级：display_value 模式下 priority 是"3 - Moderate"这类文本，
        #    取前导数字查映射表（兼容纯数字原始值），再走成对补齐规则补外部侧
        priority_text = str(record.get("priority") or "").strip()
        priority_code = priority_text[:1] if priority_text[:1].isdigit() else priority_text
        priority_mappings = config.get("priorityMappings") or dict(cls.DEFAULT_PRIORITY_MAPPINGS)
        internal_priority = str(priority_mappings.get(priority_code) or "").strip()
        customer_priority, internal_priority = complete_ticket_priority_pair(None, internal_priority)
        if customer_priority:
            payload["customerPriority"] = customer_priority
        if internal_priority:
            payload["internalPriority"] = internal_priority
        # 3. 处理人别名对补齐（ticketAssignee <-> currentAssigneeName），与外部推送同口径
        complete_assignee_alias_pair(payload)
        mapping_payload = dict(payload)
        # 4. 外部同步字段 → 模型顶层字段别名（与 bitablePull 同款），如 ticketVender→projectName、
        #    ticketModle→moduleName、internalOwner→internalOwnerName、ticketStatus→status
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
        # 5. 模块兜底：u_dfi_subcategory 缺失时回退 subcategory，保证 ticketModle 必填尽量满足
        if not str(payload.get("ticketModle") or "").strip():
            subcategory = str(display_values.get("subcategory") or "").strip()
            if subcategory:
                payload["ticketModle"] = subcategory
        # 6. 描述兜底（sc_task 优先父单表单变量）：
        #    6a. sc_task 的 description 表字段在目录类单据上常为空串，用户填写的真身在
        #        父单 RITM 表单变量里——description 为空且提供了请求头时，二段拉取变量值
        #        拼为描述（失败/无变量不阻断，继续走后续兜底）；
        #    6b. 仍为空时回退 short_description（必填字段）。
        if not str(payload.get("description") or "").strip() and table == "sc_task" and request_headers:
            variables_text = TicketServiceNowVariableService.fetch_variables_text(
                instance_url=instance_url,
                request_headers=request_headers,
                task_sys_id=sys_id,
                request_item_ref=record.get("request_item"),
            )
            if variables_text:
                payload["description"] = variables_text
                logger.info(
                    f"ServiceNow sc_task 描述回退父单表单变量: sys_id={sys_id}, "
                    f"variables_text_length={len(variables_text)}"
                )
        if not str(payload.get("description") or "").strip():
            short_desc = str(display_values.get("short_description") or "").strip()
            if short_desc:
                payload["description"] = short_desc

        ticket_no = str(payload.get("ticketNo") or "").strip()
        if not ticket_no:
            logger.warning(f"ServiceNow 记录缺少工单号，跳过: table={table}, sys_id={sys_id}")
            return None
        # 工单详情链接用新版工作台（Now SOW）可编辑形态：{instance}/now/sow/record/{table}/{sys_id}，
        # incident 与 sc_task 表同构（用户 2026-12-21 实锤），浏览器 SSO 会话下打开即可直接处理；
        # 旧 nav_to.do 形态打开是只读经典视图，用户拍板统一切换。回写超链列与飞书卡片均取此值。
        ticket_url = f"{instance_url}/now/sow/record/{table}/{sys_id}" if instance_url else ""
        if ticket_url:
            payload["ticketUrl"] = payload.get("ticketUrl") or ticket_url

        normalized_required_fields = [
            str(item or "").strip()
            for item in table_config.get("requiredFields") or required_fields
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
                f"ServiceNow 记录转换外部同步模型失败: table={table}, sys_id={sys_id}, "
                f"missing_required_fields={missing_required_fields}"
            )
            return None

        payload["recordId"] = sys_id
        payload["source"] = {
            "system": cls.SOURCE_SYSTEM,
            "recordId": sys_id,
            "recordUrl": ticket_url or None,
            "pushedAt": cls._parse_service_now_datetime(display_values.get("sys_updated_on")),
        }
        payload["raw_payload"] = {
            "table": table,
            "sysId": sys_id,
            "record": record,
        }

        extra_data = payload.get("extraData") if isinstance(payload.get("extraData"), dict) else {}
        extra_data = dict(extra_data or {})
        external_field_mapping = (
            dict(extra_data.get("external_field_mapping"))
            if isinstance(extra_data.get("external_field_mapping"), dict)
            else {}
        )
        external_field_mapping.update(mapping_payload)
        external_field_mapping["snowRecordId"] = sys_id
        external_field_mapping["snowTable"] = table
        external_field_mapping.update(ticket_type_fields(table))
        raw_state = record.get("state")
        external_field_mapping["externalStateCode"] = (
            str(raw_state.get("value") or "").strip() if isinstance(raw_state, dict)
            else str(raw_state or "").strip()
        )
        external_field_mapping["externalAssignmentGroup"] = str(display_values.get("assignment_group") or "").strip()
        # 空字符串表示 SN 明确返回未指派，字段缺失才视为未知。
        if "assigned_to" in record:
            external_field_mapping["externalAssignedTo"] = str(display_values.get("assigned_to") or "").strip()
        group_scope = record.get("externalGroupInScope")
        if isinstance(group_scope, bool):
            external_field_mapping["externalGroupInScope"] = group_scope
        external_field_mapping["customerExternalStatus"] = TicketExternalFactsService.refresh_customer_status(
            external_field_mapping,
            (extra_data.get("external_field_mapping") or {}) if isinstance(extra_data, dict) else {},
        ).get("customerExternalStatus", str(display_values.get("state") or "").strip())
        external_field_mapping["taskEffectiveNumber"] = str(display_values.get("task_effective_number") or "").strip()
        # number/task_effective_number 分歧只告警不切键（设计文档 3 节），等业务口径确认后配置切换
        task_effective_number = external_field_mapping["taskEffectiveNumber"]
        if task_effective_number and ticket_no and task_effective_number != ticket_no:
            logger.warning(
                f"ServiceNow 工单号与生效号不一致(仅告警): ticket_no={ticket_no}, "
                f"task_effective_number={task_effective_number}, sys_id={sys_id}"
            )
        extra_data["external_field_mapping"] = external_field_mapping
        extra_data["service_now_pull"] = {
            "recordId": sys_id,
            "table": table,
            "snapshotHash": cls._build_snapshot_hash(payload),
            "sourceSystem": cls.SOURCE_SYSTEM,
            "pulledAt": SyncUtil.now_iso(),
            "sysUpdatedOn": str(display_values.get("sys_updated_on") or "").strip(),
        }
        payload["extraData"] = extra_data
        try:
            return TicketExternalSyncUpsertModel.model_validate(payload)
        except Exception as exc:
            logger.warning(f"ServiceNow 记录转换外部同步模型失败: table={table}, sys_id={sys_id}, error={exc}")
            return None

    # 快照哈希输入白名单：只吃映射后的业务字段（工单变了能感知），剔除 sys_updated_by 等 SN 内部噪声。
    # stepReason（SN close_notes 关闭备注）纳入哈希：备注追加/变化能触发重新入库，
    # 保证 close_notes→排查过程评论的增量同步（与 bitable 拉取 stepReasonHash 语义对齐）。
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
    def _build_snapshot_hash(cls, payload: dict[str, Any]) -> str:
        """
        基于映射后载荷白名单字段计算快照哈希（稳定序列化，字段缺失参与计算为空串）。

        :param payload: 外部同步字段字典。
        :return: SHA256 哈希。
        """
        snapshot_source = {key: payload.get(key) for key in cls.SNAPSHOT_HASH_FIELDS}
        return SyncUtil.text_sha256(json.dumps(snapshot_source, ensure_ascii=False, sort_keys=True, default=str))

    @classmethod
    def _parse_service_now_datetime(cls, value: Any) -> datetime | None:
        """
        解析 ServiceNow 日期时间文本（YYYY-MM-DD HH:MM:SS），失败返回 None。

        :param value: 原始时间文本。
        :return: datetime 或 None。
        """
        text = str(value or "").strip()
        if not text:
            return None
        try:
            return datetime.strptime(text, "%Y-%m-%d %H:%M:%S")
        except ValueError:
            return None

    @classmethod
    def should_skip_service_now_pull_record(
        cls,
        *,
        existing_ticket: Ticket | None,
        sync_object: TicketExternalSyncUpsertModel,
    ) -> tuple[bool, str]:
        """
        判断 ServiceNow 记录是否因快照未变化而跳过入库。

        :param existing_ticket: 已存在工单。
        :param sync_object: 当前转换后的同步对象。
        :return: (是否跳过, 原因)。
        """
        if not existing_ticket or not isinstance(existing_ticket.extra_data, dict):
            return False, ""
        snow_meta = existing_ticket.extra_data.get("service_now_pull")
        if not isinstance(snow_meta, dict):
            return False, ""
        current_meta = (
            sync_object.extra_data.get("service_now_pull") if isinstance(sync_object.extra_data, dict) else {}
        )
        existing_hash = str(snow_meta.get("snapshotHash") or "").strip()
        current_hash = str((current_meta or {}).get("snapshotHash") or "").strip()
        existing_record_id = str(snow_meta.get("recordId") or "").strip()
        current_record_id = str((current_meta or {}).get("recordId") or "").strip()
        if existing_hash and current_hash and existing_hash == current_hash and existing_record_id == current_record_id:
            return True, "snapshot_not_changed"
        return False, ""

    @classmethod
    def resolve_service_now_conflict(
        cls,
        *,
        existing_ticket: Ticket | None,
        conflict_policy: str,
    ) -> tuple[bool, str]:
        """
        来源冲突检查：存量工单由飞书多维表格拉取（bitable_pull）维护时按策略处理。

        背景：飞书表格部分数据源自 ServiceNow，两条拉取链路同拉会交叉覆盖。
        策略 skip（默认）跳过并记审计日志，overwrite 以 SN 数据为准正常入库。
        场景归属判定统一委托共享的 TicketSyncOwnerService
        （与 bitable 拉取侧 resolve_bitable_pull_conflict 对称）。

        :param existing_ticket: 已存在工单。
        :param conflict_policy: 冲突策略（skip/overwrite）。
        :return: (是否跳过, 原因)。
        """
        return TicketSyncOwnerService.resolve_scene_owner_conflict(
            existing_ticket,
            owner_scene="bitable_pull",
            conflict_policy=conflict_policy,
            skip_reason="snow_conflict_bitable_owner",
        )

    @classmethod
    def _run_ack_write_segment(
        cls,
        db: Session,
        *,
        pull_config: dict[str, Any],
        table: str,
        instance_url: str,
        request_headers: dict[str, str],
        ack_write_candidates: list[dict[str, Any]],
        summary: dict[str, Any],
    ) -> None:
        """
        接单回写段（snowPull.ackWrite）：把本轮新建工单的 assigned_to 写回 SN 表示已接单。

        与评论同步段同构的后置段：工单入库不依赖本段结果，本段失败只记摘要不阻断；
        未启用时跳过（摘要仍带空 ackWrite 结构便于前端统一展示）。

        :param db: 数据库会话。
        :param pull_config: 归一化后的 snowPull 配置（含 ackWrite 段）。
        :param table: SN 业务表名。
        :param instance_url: SN 实例地址。
        :param request_headers: 拉取链路读凭据请求头（写凭据未配置时的回退来源）。
        :param ack_write_candidates: 本轮新建且同步成功的工单候选。
        :param summary: 表级摘要（结果并入 summary["ackWrite"]）。
        """
        try:
            TicketServiceNowAckWriteService.run_ack_write_for_records(
                db,
                pull_config=pull_config,
                table=table,
                instance_url=instance_url,
                read_auth_headers=request_headers,
                candidates=ack_write_candidates,
                summary=summary,
            )
        except Exception as exc:
            logger.error(f"ServiceNow 首次接单段失败，仍继续受控恢复: table={table}, error={exc}")
            summary.setdefault("failures", []).append({"table": table, "reason": "ack_new_segment_failed"})
        # 恢复段独立读取已持久化的首次意图；排除本轮新单，避免同轮重复 PATCH。
        ack_config = pull_config.get("ackWrite") if isinstance(pull_config.get("ackWrite"), dict) else {}
        recovery_candidates = TicketServiceNowAckRecoveryService.list_candidates(
            db,
            instance_url=instance_url,
            table=table,
            ack_config=ack_config,
            exclude_ids=[int(item.get("ticketId") or 0) for item in ack_write_candidates],
        )
        if recovery_candidates:
            recovery_summary: dict[str, Any] = {}
            TicketServiceNowAckWriteService.run_ack_write_for_records(
                db,
                pull_config=pull_config,
                table=table,
                instance_url=instance_url,
                read_auth_headers=request_headers,
                candidates=recovery_candidates,
                summary=recovery_summary,
            )
            current = summary.get("ackWrite") or TicketServiceNowAckWriteService.empty_summary(0)
            recovered = recovery_summary.get("ackWrite") or {}
            recovered["recoveryCandidateCount"] = len(recovery_candidates)
            for key, value in recovered.items():
                if isinstance(value, int):
                    current[key] = int(current.get(key) or 0) + value
            current.setdefault("failures", []).extend(recovered.get("failures") or [])
            summary["ackWrite"] = current

    # 评论同步（二期，独立通道）：数据源为记录本体 comments/work_notes 字段
    # （sysparm_display_value=true 返回"时间戳 - 人 (类型)"聚合文本）。
    # 历史背景：原走 journal 底表 sys_journal_field，2026-12-10/12-14 两次实测该表
    # 受表级 ACL 静默返回空（连全表对照也 0 条），而本体字段 dv=true 有值（journal
    # 字段级 ACL 放行聚合读），故换源。幂等键 = sha256("snow_comment_v2|{工单sys_id}|
    # {时间戳}|{作者}|{类型}|{内容哈希}")，复用 ticket_comment 的 source_segment_key +
    # source_content_hash 双口径去重；写评论不动工单 revision、不触发后处理。
    # 旧键前缀 snow_comment 依赖拿不到的 journal sys_id 且从未产出过数据，无需迁移。
    COMMENT_RECORD_FIELDS = "sys_id,comments,work_notes"
    # 评论/附件段 sys_idIN 批查分块大小：sys_id 32 字符，100 个约 3.3KB，
    # 超长编码查询会触发 SN "Pagination not supported" 400（全量拉取实测）
    COMMENT_QUERY_CHUNK_SIZE = 100

    @classmethod
    def build_comment_segment_key(cls, *, ticket_sys_id: str, entry_hash: str) -> str:
        """
        构建 SN 评论幂等键（与 bitable_comment 幂等键同构的稳定哈希）。

        v2 键：本体字段聚合文本拆条后无 journal sys_id 可用，改用
        "条目内容哈希"（时间戳+作者+类型+正文的 sha256，SnowParsedComment.content_hash）
        作条目唯一性锚点；SN 侧编辑评论会推高 sys_updated_on 使单进窗口，
        内容变化 → 条目哈希变化 → 生成新键走 created（旧键条目自然废弃，不删除）。

        :param ticket_sys_id: 工单在 SN 的 sys_id。
        :param entry_hash: 解析条目内容哈希（64 位十六进制）。
        :return: 稳定幂等键。
        """
        raw_key = "|".join(["snow_comment_v2", str(ticket_sys_id or "").strip(), str(entry_hash or "").strip()])
        return hashlib.sha256(raw_key.encode("utf-8")).hexdigest()

    @classmethod
    def _is_snow_owned_ticket(cls, ticket: Ticket | None) -> bool:
        """
        判断工单是否由 snow_pull 链路维护（external_sync.sourceSystem == snow_pull）。

        评论只同步给本链路维护的工单，防止把 SN 备注挂到其他来源（外部推送/多维表格）的
        同号工单上造成内容错挂。

        :param ticket: 工单对象。
        :return: 是否 snow_pull 来源。
        """
        if not ticket or not isinstance(ticket.extra_data, dict):
            return False
        external_sync = ticket.extra_data.get("external_sync")
        if not isinstance(external_sync, dict):
            return False
        return str(external_sync.get("sourceSystem") or "").strip() == cls.SOURCE_SYSTEM

    @classmethod
    def _sync_table_comments(
        cls,
        db: Session,
        *,
        pull_config: dict[str, Any],
        table: str,
        instance_url: str,
        request_headers: dict[str, str],
        processed_records: list[tuple[str, str]],
        page_size: int,
    ) -> dict[str, Any]:
        """
        评论同步段：对窗口内处理的记录批量读取本体评论字段并幂等写入内部评论。

        数据源（2026-12-14 换源）：记录本体 Table API 的 comments/work_notes 字段
        （dv=true 聚合文本）——journal 底表受表级 ACL 静默返回空已实锤两次。
        每批一次查询（sys_idIN）覆盖本批工单，聚合文本经
        TicketSnowCommentTextUtil.parse_comment_aggregate_text 拆条后逐条幂等入库。
        工单范围 = 本轮窗口拉到的记录对应的内部工单（不要求工单本次有字段变化——
        评论追加会推高 sys_updated_on 使记录进窗口，而工单哈希不含评论，所以
        快照跳过的单也要走评论同步）。仅处理 snow_pull 来源的工单。
        提交时机（2026-12-18 根因修复）：本段插入为独立数据，段末立即 commit——
        此后附件留痕段的防 1020 rollback 与任务结束的 session close 都不会再
        波及本段已落库评论。

        :param db: 数据库会话。
        :param pull_config: 归一化后的 snowPull 配置。
        :param table: SN 业务表名（incident/sc_task）。
        :param instance_url: 实例地址。
        :param request_headers: 请求头（含 Authorization）。
        :param processed_records: 本轮处理的 (工单sys_id, 工单号) 列表。
        :param page_size: 分页大小。
        :return: 评论同步摘要（queriedTickets/commentCount/created/updated/skipped）；未启用返回空 dict。
        """
        comment_config = pull_config.get("commentSync") if isinstance(pull_config.get("commentSync"), dict) else {}
        if not SyncUtil.to_bool(comment_config.get("enabled"), False):
            return {}
        if not processed_records:
            return {}
        include_work_notes = SyncUtil.to_bool(comment_config.get("includeWorkNotes"), False)

        # 解析内部工单：按工单号查找 + snow_pull 来源门控；返回 (ticket_sys_id, ticket_id) 映射
        ticket_map: dict[str, int] = {}
        for ticket_sys_id, ticket_no in processed_records:
            ticket = TicketDao.get_ticket_by_no_sync(db, ticket_no)
            if not cls._is_snow_owned_ticket(ticket):
                continue
            ticket_map[str(ticket_sys_id)] = int(ticket.ticket_id)
        summary: dict[str, Any] = {
            "queriedTickets": len(ticket_map),
            "commentCount": 0,
            "created": 0,
            "updated": 0,
            "skipped": 0,
        }
        if not ticket_map:
            return summary

        # 批量读取本体评论字段：sys_idIN 分块覆盖（每块默认 100 个 sys_id）；
        # 全量拉取场景 sys_id 拼接过长会触发 SN "Pagination not supported" 400，
        # 故按块多次查询合并；includeWorkNotes=false 时只取 comments
        # （本体字段是聚合文本，无增量窗口概念，每轮读全量靠幂等键收敛）
        fields = cls.COMMENT_RECORD_FIELDS if include_work_notes else "sys_id,comments"
        entries: list[dict[str, Any]] = []
        sys_ids = list(ticket_map.keys())
        for chunk_start in range(0, len(sys_ids), cls.COMMENT_QUERY_CHUNK_SIZE):
            chunk = sys_ids[chunk_start : chunk_start + cls.COMMENT_QUERY_CHUNK_SIZE]
            offset = 0
            seen_offsets: set[int] = set()
            sys_id_list = ",".join(chunk)
            while True:
                if offset in seen_offsets:
                    logger.error(
                        f"ServiceNow 评论本体字段分页循环熔断: table={table}, offset={offset}"
                    )
                    break
                seen_offsets.add(offset)
                records_page, has_more = cls._request_service_now_list(
                    instance_url=instance_url,
                    table=table,
                    query=f"sys_idIN{sys_id_list}^ORDERBYsys_created_on",
                    page_size=page_size,
                    offset=offset,
                    headers=request_headers,
                    fields=fields,
                    display_value=True,
                )
                entries.extend(records_page)
                if not has_more:
                    break
                offset += page_size
                if len(seen_offsets) >= cls.MAX_PAGES_PER_TABLE:
                    logger.error(f"ServiceNow 评论本体字段超出单轮最大页数: pages={len(seen_offsets)}")
                    break

        for record in entries:
            record_sys_id = str(record.get("sys_id") or "").strip()
            ticket_id = ticket_map.get(record_sys_id)
            if not ticket_id:
                summary["skipped"] += 1
                continue
            # 逐字段拆条入库：comments（外部可见）必处理；work_notes 仅配置打开时处理
            field_elements = [("comments", record.get("comments"))]
            if include_work_notes:
                field_elements.append(("work_notes", record.get("work_notes")))
            for element, aggregate_text in field_elements:
                for parsed in parse_comment_aggregate_text(aggregate_text):
                    content = parsed.content
                    if not content:
                        summary["skipped"] += 1
                        continue
                    # 降级条目（created_on 为空）：类型按字段名锚定，不信任解析结果
                    parsed_element = element if not parsed.created_on else parsed.element
                    # includeWorkNotes=false 时解析出的 work_notes 条目跳过（聚合文本里混入的内部内容不落库）
                    if parsed_element == "work_notes" and not include_work_notes:
                        summary["skipped"] += 1
                        continue
                    is_internal = parsed_element == "work_notes"
                    operator = parsed.author or "ServiceNow"
                    external_created_at = None
                    if parsed.created_on:
                        external_created_at = cls._parse_service_now_datetime(parsed.created_on)
                    action_result = TicketCommentCoreService.upsert_synced_comment(
                        db,
                        ticket_id=ticket_id,
                        content=content,
                        user_name=operator,
                        source_type="service_now",
                        source_system=cls.SOURCE_SYSTEM,
                        source_record_id=record_sys_id,
                        source_field=parsed_element,
                        source_segment_key=cls.build_comment_segment_key(
                            ticket_sys_id=record_sys_id, entry_hash=parsed.content_hash
                        ),
                        source_segment_index=0,
                        source_content_hash=SyncUtil.text_sha256(content),
                        external_created_at=external_created_at,
                        is_internal=is_internal,
                    )
                    action = str(action_result[1] or "skipped")
                    summary[action] = int(summary.get(action) or 0) + 1
        # 评论段末尾独立提交（2026-12-18 根因修复）：本段插入此前全程只 flush 不 commit，
        # 落库依赖同会话后续环节——附件留痕段为防 1020 行版本冲突会先 rollback 清整个
        # 会话，把同轮已插入的评论一并回滚（日志 created 反复出现而 DB 零行的"写入即
        # 蒸发"循环）；无附件上传且后续无任何 commit 的轮次则在任务结束 session close
        # 时静默丢失。评论是独立数据，段末立即提交与附件留痕/SN回写留痕"分步落库"先例
        # 一致；记录循环在此之前已按单 commit，此处不会连带未完成的半截数据。
        db.commit()
        summary["commentCount"] = int(summary["created"]) + int(summary["updated"])
        logger.info(
            f"ServiceNow 评论同步完成(本体字段): table={table}, queried_tickets={summary['queriedTickets']}, "
            f"created={summary['created']} updated={summary['updated']} skipped={summary['skipped']}"
        )
        return summary
