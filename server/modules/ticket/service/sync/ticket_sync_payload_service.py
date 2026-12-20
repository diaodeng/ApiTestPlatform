"""
工单外部同步入库载荷构造服务。

只负责把外部同步模型、字段识别结果和历史工单合成为 Ticket 持久化 payload，
不执行 AI、通知、日志拉取等后续副作用。
"""
import re
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from module_admin.entity.vo.user_vo import CurrentUserModel
from module_hrm.entity.do.module_do import HrmModule
from module_hrm.entity.do.project_do import HrmProject
from module_hrm.enums.enums import QtrDataStatusEnum
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.entity.vo.ticket_vo import TicketExternalSyncUpsertModel
from modules.ticket.enums.ticket_enums import TicketStatus
from modules.ticket.service.core.ticket_processing_metric_service import TicketProcessingMetricService
from modules.ticket.service.sync.ticket_assignment_decision_service import TicketAssignmentDecisionService
from modules.ticket.service.sync.ticket_external_facts_service import TicketExternalFactsService
from modules.ticket.service.sync.ticket_sync_field_mapping_service import (
    ModuleMappingResult,
    TicketSyncFieldMappingService,
)
from modules.ticket.service.sync.ticket_sync_module_guard_service import TicketSyncModuleGuardService
from modules.ticket.service.sync.ticket_sync_status_guard_service import TicketSyncStatusGuardService
from modules.ticket.util.sync_util import SyncUtil
from modules.ticket.util.ticket_common_util import normalize_ticket_version_key
from modules.ticket.util.ticket_common_util import user_id as _user_id
from modules.ticket.util.ticket_common_util import user_name as _user_name
from modules.ticket.util.ticket_priority_util import complete_ticket_priority_pair
from modules.ticket.util.ticket_store_resolution_util import TicketStoreResolutionUtil
from utils.log_util import logger


class TicketSyncPayloadService:
    """外部工单同步入库 payload 构造。"""

    SOURCE_CODE = "external_sync"
    META_KEY = "external_sync"
    PUBLISH_STATUS_READY = "ready"

    @classmethod
    def build_meta(cls, extra_data: dict[str, Any] | None) -> dict[str, Any]:
        """
        构造或补齐外部同步元数据。
        :param extra_data: 工单扩展字段。
        :return: 补齐默认同步状态后的 external_sync 元数据。
        """
        source = extra_data if isinstance(extra_data, dict) else {}
        meta = source.get(cls.META_KEY) if isinstance(source.get(cls.META_KEY), dict) else {}
        sync_state = meta.get("sync_state") if isinstance(meta.get("sync_state"), dict) else {}
        meta.setdefault("revision", 0)
        meta.setdefault("source", {})
        meta["sync_state"] = {
            "status": str(sync_state.get("status") or "pending"),
            "last_pulled_at": sync_state.get("last_pulled_at"),
            "last_consumer": sync_state.get("last_consumer"),
            "last_batch_id": sync_state.get("last_batch_id"),
            "consumers": sync_state.get("consumers") if isinstance(sync_state.get("consumers"), dict) else {},
            "automation": sync_state.get("automation") if isinstance(sync_state.get("automation"), dict) else {},
            "publish_ready": bool(sync_state.get("publish_ready", True)),
            "publish_status": str(sync_state.get("publish_status") or cls.PUBLISH_STATUS_READY),
            "publish_reason": str(sync_state.get("publish_reason") or "").strip(),
            "publish_updated_at": sync_state.get("publish_updated_at"),
            "ai_task_status": str(sync_state.get("ai_task_status") or "").strip(),
            "group_push_sent_once": bool(sync_state.get("group_push_sent_once", False)),
            "group_push_sent_at": sync_state.get("group_push_sent_at"),
            "group_push_scene": sync_state.get("group_push_scene"),
            "group_push_revision": sync_state.get("group_push_revision"),
            "group_push_processing": bool(sync_state.get("group_push_processing", False)),
            "group_push_processing_at": sync_state.get("group_push_processing_at"),
            "group_push_processing_scene": sync_state.get("group_push_processing_scene"),
            "group_push_processing_revision": sync_state.get("group_push_processing_revision"),
            # 2026-09 拆表说明：话题锚点已迁移到独立表 ticket_group_push_anchor，
            # 回帖幂等已迁移到 ticket_ai_analysis_task.result_replied_at 列，
            # 不再存于 sync_state，避免同步更新链路读改写时被白名单重建静默擦除。
            # 最近一次入库同步场景（external_sync/remote_pull/bitable_pull/manual_create），
            # 供 AI 终态等异步回调还原触发场景，历史数据为空由调用方按来源推断。
            "sync_scene": str(sync_state.get("sync_scene") or "").strip(),
        }
        return meta

    @classmethod
    def attach_meta(cls, extra_data: dict[str, Any] | None, meta: dict[str, Any]) -> dict[str, Any]:
        """
        将同步元数据写回扩展字段。
        :param extra_data: 原始扩展字段。
        :param meta: external_sync 元数据。
        :return: 写入 external_sync 后的扩展字段。
        """
        payload = dict(extra_data or {})
        payload[cls.META_KEY] = meta
        return payload

    @classmethod
    def normalize_auto_log_pull_date_text(cls, value: Any) -> str:
        """
        将任意输入归一化为日志拉取日期（YYYY-MM-DD）。
        :param value: 原始日期值。
        :return: 标准日期文本，无法解析时返回空字符串。
        """
        if value in (None, "", []):
            return ""
        parsed = SyncUtil.parse_datetime_value(value)
        if parsed:
            return parsed.strftime("%Y-%m-%d")
        value_text = str(value).strip()
        if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value_text):
            return value_text
        if re.fullmatch(r"\d{4}/\d{2}/\d{2}", value_text):
            return value_text.replace("/", "-")
        return ""

    @classmethod
    def resolve_auto_log_pull_modify_time(
        cls,
        *,
        sync_object: TicketExternalSyncUpsertModel,
        log_pull_payload: dict[str, Any] | None,
    ) -> str:
        """
        解析自动拉日志使用的 modifyTime（日期）。
        :param sync_object: 外部同步模型。
        :param log_pull_payload: 当前日志拉取参数。
        :return: YYYY-MM-DD 日期文本，缺失时返回空字符串。
        """
        payload = log_pull_payload if isinstance(log_pull_payload, dict) else {}
        payload_candidate = (
            SyncUtil.payload_field_value(payload, "modifyTime", "modify_time", default="")
            or SyncUtil.payload_field_value(payload, "logDate", "log_date", default="")
            or SyncUtil.payload_field_value(payload, "ticketDate", "ticket_date", default="")
        )
        normalized_payload_date = cls.normalize_auto_log_pull_date_text(payload_candidate)
        if normalized_payload_date:
            return normalized_payload_date

        raw_payload = sync_object.raw_payload if isinstance(sync_object.raw_payload, dict) else {}
        hints = sync_object.extra_data.get("log_pull_hints") if isinstance(sync_object.extra_data, dict) else {}
        hints = hints if isinstance(hints, dict) else {}
        hint_candidate = (
            SyncUtil.payload_field_value(hints, "modifyTime", "modify_time", default="")
            or SyncUtil.payload_field_value(hints, "logDate", "log_date", default="")
            or SyncUtil.payload_field_value(hints, "ticketDate", "ticket_date", default="")
        )
        normalized_hint_date = cls.normalize_auto_log_pull_date_text(hint_candidate)
        if normalized_hint_date:
            return normalized_hint_date
        for camel_key, snake_key in (
            ("modifyTime", "modify_time"),
            ("logDate", "log_date"),
            ("businessDate", "business_date"),
            ("ticketDate", "ticket_date"),
            ("occurDate", "occur_date"),
            ("date", "date"),
            ("createTime", "create_time"),
        ):
            candidate = SyncUtil.payload_field_value(raw_payload, camel_key, snake_key, default="")
            normalized_date = cls.normalize_auto_log_pull_date_text(candidate)
            if normalized_date:
                return normalized_date
        # SN（snow_pull）兜底：原始负载为 {table, sysId, record:{...}} 结构，时间嵌套在
        # record 内层（sys_updated_on/sys_created_on），顶层白名单覆盖不到导致 SN 工单
        # modifyTime 恒空。取 record 内更新时间（优先）与创建时间作为最后兜底。
        sn_record = raw_payload.get("record") if isinstance(raw_payload.get("record"), dict) else {}
        for record_key in ("sys_updated_on", "sys_created_on"):
            normalized_date = cls.normalize_auto_log_pull_date_text(sn_record.get(record_key, ""))
            if normalized_date:
                return normalized_date
        return ""

    @classmethod
    def refresh_log_pull_hints(
        cls,
        *,
        extra_data: dict[str, Any],
        sync_object: TicketExternalSyncUpsertModel,
        detected: dict[str, Any] | None,
        incoming_project_value: bool,
    ) -> dict[str, Any]:
        """
        基于当前识别结果和同步对象刷新日志拉取提示快照。

        该快照（extra_data.log_pull_hints）是工单详情页手动拉日志弹窗的回填数据源之一，
        也可供自动化链路复用。主入库路径和延后后处理路径（AI 提取回填完成后）都应调用，
        保证 AI 提取出的门店、POS/SCO 和日期也能回填到弹窗。
        :param extra_data: 工单扩展字段（调用方负责持久化）。
        :param sync_object: 外部同步模型。
        :param detected: 字段识别结果。
        :param incoming_project_value: 入参是否携带项目信息，用于决定是否清理 vendorId。
        :return: 刷新后的提示快照（可能为空字典，调用方仅在非空时写回）。
        """
        log_pull_hints = (
            dict(extra_data.get("log_pull_hints") or {})
            if isinstance(extra_data.get("log_pull_hints"), dict)
            else {}
        )
        vendor_id_hint = SyncUtil.safe_int((detected or {}).get("vendorId"))
        source_store_code_hint = TicketStoreResolutionUtil.resolve_source_store_code(
            raw_payload=sync_object.raw_payload,
            extra_data=extra_data,
            log_pull_config=sync_object.log_pull_config,
        )
        store_id_hint = str((detected or {}).get("storeId") or "").strip()
        # storeMappingMatched 由 detect_fields 输出：True 表示 storeId 来自当前源数据的
        # 唯一成功映射（org_no 空间，含精确查表与级联补位命中）；False 且 storeId 非空时，
        # storeId 来自 hints/任务级配置回填而非本次映射，同样不能当作本次映射结果落 hints。
        # 键缺失（旧调用方/手工构造的 detected）时按旧口径视为已匹配，保持向后兼容。
        # 2026-12-04 起 resolve_store_by_external_value 失败契约改为返回空串，未匹配时
        # detected.storeId 只会来自 hints 回填分支（automation_service :414-417），
        # 原始门店文本始终经 sourceStoreCode 保全。
        detected_mapping_matched = (detected or {}).get("storeMappingMatched")
        store_mapping_matched = True if detected_mapping_matched is None else bool(detected_mapping_matched)
        pos_no_hint = (
            SyncUtil.safe_int((detected or {}).get("posNo"))
            or SyncUtil.safe_int((detected or {}).get("scoNo"))
            or SyncUtil.safe_int((sync_object.log_pull_config or {}).get("posNo"))
            or SyncUtil.safe_int((sync_object.log_pull_config or {}).get("scoNo"))
        )
        modify_time_hint = cls.resolve_auto_log_pull_modify_time(
            sync_object=sync_object,
            log_pull_payload=sync_object.log_pull_config,
        )
        if vendor_id_hint:
            log_pull_hints["vendorId"] = vendor_id_hint
        elif incoming_project_value:
            log_pull_hints.pop("vendorId", None)
            log_pull_hints.pop("vendor_id", None)
        if source_store_code_hint:
            log_pull_hints["sourceStoreCode"] = source_store_code_hint
        if store_id_hint and store_mapping_matched:
            log_pull_hints["storeId"] = store_id_hint
        elif store_id_hint and not store_mapping_matched:
            # 未匹配成功时 detected.storeId 来自 hints/配置回填（本次映射失败返回空串），
            # 不是本次源数据的映射结果，不能更新 hints.storeId。
            if store_id_hint == source_store_code_hint:
                # 回填值等于源编码：本次源数据指向的门店在配置中不存在，
                # 旧 storeId（上次映射结果）已不可信，一并清除避免 web 回显串店。
                log_pull_hints.pop("storeId", None)
                log_pull_hints.pop("store_id", None)
            # 其余情况（如远端同步从旧 hints 回填的 org_no）不写入也不清除，保持现状。
        if pos_no_hint:
            log_pull_hints["posNo"] = pos_no_hint
        if modify_time_hint:
            log_pull_hints["modifyTime"] = modify_time_hint
        return log_pull_hints

    @classmethod
    def build_upsert_payload(
        cls,
        db: Session,
        ticket: Ticket | None,
        sync_object: TicketExternalSyncUpsertModel,
        detected: dict[str, Any] | None,
        current_user: CurrentUserModel,
        sync_scene: str = "external_sync",
        sync_config: dict[str, Any] | None = None,
        force_status_sync: bool = False,
    ) -> tuple[dict[str, Any], dict[str, Any], int]:
        """
        构造 Ticket 创建或更新使用的 payload。
        :param db: 数据库会话。
        :param ticket: 历史工单，创建场景为空。
        :param sync_object: 外部同步模型。
        :param detected: 字段识别结果。
        :param current_user: 当前用户。
        :param sync_scene: 同步场景，支持 external_sync/remote_pull。
        :param sync_config: 同步全局配置（模块未命中留空开关 moduleNameKeepRawOnMiss 等）；
            空时按默认口径（true 保留原始文本）处理，兼容既有调用与测试桩。
        :param force_status_sync: 强制状态同步（SN/SG 任务参数 forceStatusSync）：守卫跳过
            "文本未变化"拦截，内部状态按本次映射结果落库（订正/修复场景用）。
        :return: (payload, meta, revision)。
        """
        now = datetime.now()
        # SN 状态文本变更守卫：必须在下方 incoming extra_data 合并覆盖之前、
        # 基于存量实体读取上次 SN 状态文本并完成判定（合并后再读只能读到本次值，守卫失效）。
        # 拦截时只拦"状态"这一个字段，其他字段照常更新；审计块在 payload 组装尾部写入。
        status_guard_decision = TicketSyncStatusGuardService.evaluate_main_flow(
            ticket=ticket,
            sync_object=sync_object,
            incoming_mapped_status=str((detected or {}).get("status") or "").strip(),
            sync_scene=sync_scene,
            force_status_sync=force_status_sync,
        )
        # 模块未命中守卫：SN/SG 拉取场景库内已有定案模块（人工/AI/回填产物）时，
        # 映射未命中不清空不覆写模块三字段（判定只读 ORM 列，无时序要求）。
        # 拦截语义在下方模块未命中分支生效；审计块在 payload 组装尾部写入。
        module_guard_decision = TicketSyncModuleGuardService.evaluate_main_flow(
            ticket=ticket,
            sync_scene=sync_scene,
        )
        source_extra = dict(ticket.extra_data or {}) if ticket and isinstance(ticket.extra_data, dict) else {}
        extra_data = dict(source_extra)
        if isinstance(sync_object.extra_data, dict):
            # 防止远端拉取携带的 external_sync 覆盖本地同步状态（尤其是 group_push_sent_once）。
            incoming_extra_data = dict(sync_object.extra_data)
            incoming_extra_data.pop(cls.META_KEY, None)
            incoming_extra_data.pop("externalSync", None)
            if sync_scene in {"snow_pull", "sg_pull"}:
                # 拉取快照没有 ACK 的写入权，只更新来源已知的快照键。
                if isinstance(incoming_extra_data.get("service_now_pull"), dict):
                    snow_snapshot = dict(source_extra.get("service_now_pull") or {})
                    snapshot_keys = {
                        "recordId", "table", "snapshotHash", "sourceSystem", "pulledAt", "sysUpdatedOn",
                    }
                    snow_snapshot.update({
                        key: value
                        for key, value in incoming_extra_data["service_now_pull"].items()
                        if key in snapshot_keys
                    })
                    incoming_extra_data["service_now_pull"] = snow_snapshot
                previous_mapping = source_extra.get("external_field_mapping") or {}
                current_mapping = incoming_extra_data.get("external_field_mapping") or {}
                mapping = dict(current_mapping)
                # SLA 任务独立维护的字段保留显式 None，来源快照不得覆写。
                for key in ("resolutionBusinessTimeLeft", "resolutionSlaFetchedAt"):
                    if key in previous_mapping:
                        mapping[key] = previous_mapping[key]
                incoming_extra_data["external_field_mapping"] = mapping
            extra_data.update(incoming_extra_data)
        if isinstance(sync_object.raw_payload, dict):
            extra_data["raw_payload"] = sync_object.raw_payload
        if sync_scene in {"snow_pull", "sg_pull"}:
            previous_mapping = source_extra.get("external_field_mapping") or {}
            mapping = extra_data.get("external_field_mapping") or {}
            extra_data["external_field_mapping"] = TicketExternalFactsService.refresh_customer_status(
                mapping, previous_mapping
            )
        if str(getattr(sync_object, "step_reason", "") or "").strip():
            extra_data["step_reason"] = str(sync_object.step_reason or "").strip()

        meta = cls.build_meta(extra_data)
        revision = int(meta.get("revision") or 0) + 1
        external_create_time = cls.resolve_external_create_time(sync_object=sync_object, existing_meta=meta)
        remote_source_revision = SyncUtil.safe_int((sync_object.extra_data or {}).get("_remote_sync_revision"))
        if remote_source_revision is None:
            remote_source_revision = SyncUtil.safe_int(meta.get("sourceRevision"))
        resolved_ticket_url = (
            str(sync_object.ticket_url or "").strip()
            or str(sync_object.source.record_url or "").strip()
            or (str(getattr(ticket, "ticket_url", "") or "").strip() if ticket else "")
        )
        source_snapshot = {
            "system": sync_object.source.system,
            "recordId": sync_object.source.record_id,
            "recordUrl": sync_object.source.record_url,
            "ticketUrl": resolved_ticket_url or None,
            "pushedAt": (
                sync_object.source.pushed_at.isoformat()
                if sync_object.source.pushed_at
                else SyncUtil.now_iso()
            ),
            "externalCreateTime": external_create_time,
        }
        meta.update(
            {
                "revision": revision,
                "sourceSystem": sync_object.source.system,
                "sourceRecordId": sync_object.source.record_id,
                "sourceRecordUrl": sync_object.source.record_url,
                "ticketUrl": resolved_ticket_url or None,
                "lastImportedAt": SyncUtil.now_iso(),
                "externalCreateTime": external_create_time,
                "source": source_snapshot,
            }
        )
        if remote_source_revision is not None:
            meta["sourceRevision"] = remote_source_revision
        sync_state = meta.get("sync_state") if isinstance(meta.get("sync_state"), dict) else {}
        sync_state.setdefault("status", "pending")
        sync_state.setdefault("automation", {})
        # 记录本次入库的同步场景，供 AI 终态等异步回调读取真实场景而不是默认值。
        sync_state["sync_scene"] = str(sync_scene or "external_sync").strip() or "external_sync"
        meta["sync_state"] = sync_state

        is_remote_pull = sync_scene == "remote_pull"
        resolved_assignee_id = SyncUtil.safe_int((detected or {}).get("assigneeId"))
        resolved_assignee_name = str((detected or {}).get("assigneeName") or "").strip()
        # 1线/内部负责人的本轮解析结果：与处理人同源取自 detected，供落库防线判断"有名称无 ID"。
        resolved_first_line_id = SyncUtil.safe_int((detected or {}).get("firstLineAssigneeId"))
        resolved_first_line_name = str((detected or {}).get("firstLineAssigneeName") or "").strip()
        resolved_internal_owner_id = SyncUtil.safe_int((detected or {}).get("internalOwnerId"))
        resolved_internal_owner_name = str((detected or {}).get("internalOwnerName") or "").strip()
        sync_is_problem = getattr(sync_object, "is_problem", None)
        customer_priority, internal_priority = complete_ticket_priority_pair(
            getattr(sync_object, "customer_priority", None),
            getattr(sync_object, "internal_priority", None),
        )
        payload: dict[str, Any] = {
            "ticket_no": sync_object.ticket_no,
            "title": sync_object.title,
            "description": sync_object.description,
            "customer_priority": customer_priority or (ticket.customer_priority if ticket else "P3"),
            "internal_priority": internal_priority or (ticket.internal_priority if ticket else "P3"),
            "severity": sync_object.severity or (ticket.severity if ticket else ""),
            "source": cls.SOURCE_CODE,
            "issue_type_id": getattr(sync_object, "issue_type_id", None) or (ticket.issue_type_id if ticket else ""),
            "issue_type_name": getattr(sync_object, "issue_type_name", None)
            or (ticket.issue_type_name if ticket else ""),
            "reporter_id": sync_object.reporter_id or (ticket.reporter_id if ticket else _user_id(current_user)),
            "reporter_name": sync_object.reporter_name
            or (ticket.reporter_name if ticket else _user_name(current_user)),
            # 人员 ID 口径（三分支）：
            # 1) 本轮解析命中本地用户 → 写解析出的 ID；
            # 2) 本轮带了人员名称但解析失败 → 必须置空，禁止回填旧工单/旧载荷的历史 ID，
            #    否则会产生"ID 是上一个人的、名称是新人"的串人脏数据（按 ID 统计/查询/@提醒都会算错）；
            # 3) 本轮完全没带人员信息 → 保留库中现值（人员未变化）。
            "current_assignee_id": (
                resolved_assignee_id
                if resolved_assignee_id
                else (
                    None
                    if resolved_assignee_name
                    else sync_object.current_assignee_id or (ticket.current_assignee_id if ticket else None)
                )
            ),
            "current_assignee_name": (
                resolved_assignee_name
                if is_remote_pull and resolved_assignee_name
                else sync_object.current_assignee_name or (ticket.current_assignee_name if ticket else "")
            ),
            "first_line_assignee_id": getattr(sync_object, "first_line_assignee_id", None)
            or (ticket.first_line_assignee_id if ticket else None),
            "first_line_assignee_name": getattr(sync_object, "first_line_assignee_name", None)
            or (ticket.first_line_assignee_name if ticket else ""),
            "internal_owner_id": getattr(sync_object, "internal_owner_id", None)
            or (ticket.internal_owner_id if ticket else None),
            "internal_owner_name": getattr(sync_object, "internal_owner_name", None)
            or (ticket.internal_owner_name if ticket else ""),
            "status": sync_object.status or (ticket.status if ticket else TicketStatus.PENDING.value),
            "is_problem": sync_is_problem if sync_is_problem is not None else (ticket.is_problem if ticket else None),
            "root_cause_type": getattr(sync_object, "root_cause_type", None)
            or (ticket.root_cause_type if ticket else ""),
            "solution_type": getattr(sync_object, "solution_type", None)
            or (ticket.solution_type if ticket else ""),
            "resolution_code": getattr(sync_object, "resolution_code", None)
            or (ticket.resolution_code if ticket else ""),
            "resolution_name": getattr(sync_object, "resolution_name", None)
            or (ticket.resolution_name if ticket else ""),
            "problem_pattern_code": getattr(sync_object, "problem_pattern_code", None)
            or (ticket.problem_pattern_code if ticket else ""),
            "problem_pattern_name": getattr(sync_object, "problem_pattern_name", None)
            or (ticket.problem_pattern_name if ticket else ""),
            "problem_pattern_confidence": getattr(sync_object, "problem_pattern_confidence", None)
            if getattr(sync_object, "problem_pattern_confidence", None) is not None
            else (ticket.problem_pattern_confidence if ticket else None),
            "problem_pattern_source": getattr(sync_object, "problem_pattern_source", None)
            or (ticket.problem_pattern_source if ticket else ""),
            "problem_pattern_verified": getattr(sync_object, "problem_pattern_verified", None)
            if getattr(sync_object, "problem_pattern_verified", None) is not None
            else (ticket.problem_pattern_verified if ticket else None),
            "root_cause": sync_object.root_cause or (ticket.root_cause if ticket else None),
            "solution": sync_object.solution or (ticket.solution if ticket else None),
            "tags": sync_object.tags or (ticket.tags if ticket else None),
            "ticket_url": resolved_ticket_url or None,
            "update_by": _user_name(current_user),
            "update_time": now,
        }

        project_id = SyncUtil.safe_int((detected or {}).get("projectId")) or (
            None if is_remote_pull else sync_object.project_id
        )
        module_id = SyncUtil.safe_int((detected or {}).get("moduleId")) or (
            None if is_remote_pull else sync_object.module_id
        )
        external_fields = TicketSyncFieldMappingService.extract_external_mapping_fields(sync_object)
        raw_project_name = str(
            sync_object.project_name
            or sync_object.merchant_name
            or str((detected or {}).get("projectName") or "").strip()
            or external_fields.get("ticketVender")
            or ""
        ).strip()
        incoming_project_name = (
            str((detected or {}).get("projectName") or "").strip()
            or str(sync_object.project_name or "").strip()
            or str(sync_object.merchant_name or "").strip()
            or str(external_fields.get("ticketVender") or "").strip()
        )
        incoming_project_value = TicketSyncFieldMappingService.has_incoming_project_value(sync_object, detected)
        if is_remote_pull and not (incoming_project_name or raw_project_name):
            incoming_project_value = False
        if project_id:
            project = (
                db.query(HrmProject)
                .filter(
                    HrmProject.project_id == project_id,
                    HrmProject.status == QtrDataStatusEnum.normal.value,
                    HrmProject.del_flag == "0",
                )
                .first()
            )
            if project:
                payload["project_id"] = project.project_id
                payload["merchant_name"] = project.project_name
            else:
                project_id = None
        if not project_id and incoming_project_value:
            # 本次同步携带了项目归属但未解析到有效本地项目时，清空旧ID并保留本次文本。
            payload["project_id"] = None
            payload["merchant_name"] = incoming_project_name or raw_project_name
        elif not project_id and ticket:
            payload["project_id"] = ticket.project_id
            payload["merchant_name"] = ticket.merchant_name
        elif not project_id:
            payload["merchant_name"] = (
                sync_object.project_name
                or sync_object.merchant_name
                or str((detected or {}).get("projectName") or "").strip()
                or ""
            )
        if raw_project_name and not str(payload.get("merchant_name") or "").strip():
            payload["merchant_name"] = raw_project_name

        # 模块未命中保留原始文本开关（moduleNameKeepRawOnMiss，默认 true 现状行为）：
        # false 时不把未命中的外部模块文本写入 module_name/module_code（留空由人工/回填任务补），
        # 原始文本仍留存 extra_data.external_field_mapping 快照与 meta.source.moduleName 可追溯。
        # 提到分支外读取：命中轮虽不消费该开关，守卫审计如实记录当轮配置值。
        keep_raw_on_miss = (sync_config or {}).get("moduleNameKeepRawOnMiss")
        keep_raw_on_miss = True if keep_raw_on_miss is None else bool(keep_raw_on_miss)
        # 模块写入：使用 detected 中的 ModuleMappingResult 原子写入三个字段
        # incoming_module_name 审计默认空串：映射命中轮不进入未命中分支，保持默认即可。
        incoming_module_name = ""
        module_result = (detected or {}).get("moduleMappingResult") if isinstance(detected, dict) else None
        if isinstance(module_result, ModuleMappingResult) and (
            module_result.mapping_matched or module_result.resolved_module_id
        ):
            # 映射命中：优先 resolved（查到记录），其次 mapped（映射规则值）
            if module_result.resolved_module_id is not None:
                payload["module_id"] = module_result.resolved_module_id
                payload["module_code"] = module_result.resolved_module_code
                payload["module_name"] = module_result.resolved_module_name
            elif module_result.mapping_matched:
                payload["module_id"] = module_result.mapped_module_id
                payload["module_code"] = module_result.mapped_module_code
                payload["module_name"] = module_result.mapped_module_name
        else:
            # 映射未命中，走原有兜底逻辑
            if module_id:
                module_query = db.query(HrmModule).filter(
                    HrmModule.module_id == module_id,
                    HrmModule.status == QtrDataStatusEnum.normal.value,
                )
                if payload.get("project_id"):
                    module_query = module_query.filter(HrmModule.project_id == payload.get("project_id"))
                module = module_query.first()
                if module:
                    payload["module_id"] = module.module_id
                    payload["module_code"] = str(module.module_code or "").strip()
                    payload["module_name"] = module.module_name
                else:
                    module_id = None
            module_name_fallback = (
                str((detected or {}).get("moduleName") or "").strip()
                or str(sync_object.module_name or "").strip()
                or str(external_fields.get("ticketModle") or "").strip()
                or (str(ticket.module_name or "").strip() if ticket else "")
            )
            incoming_module_name = (
                str((detected or {}).get("moduleName") or "").strip()
                or str(sync_object.module_name or "").strip()
                or str(external_fields.get("ticketModle") or "").strip()
            )
            incoming_module_value = TicketSyncFieldMappingService.has_incoming_module_value(sync_object, detected)
            if is_remote_pull and not incoming_module_name:
                incoming_module_value = False
            if not module_id and incoming_module_value and keep_raw_on_miss:
                if module_guard_decision.keep_internal:
                    # 模块守卫拦截：库内已有定案模块（映射命中/AI 分类/回填任务/人工编辑产物），
                    # 映射未命中不清空不覆写，保留库内三字段；源原文仍留存
                    # extra_data.external_field_mapping 快照与 meta.source.moduleName 可追溯。
                    payload["module_id"] = ticket.module_id
                    payload["module_code"] = str(getattr(ticket, "module_code", "") or "").strip()
                    payload["module_name"] = ticket.module_name
                else:
                    payload["module_id"] = None
                    payload["module_code"] = ""
                    payload["module_name"] = incoming_module_name
            elif not module_id and ticket:
                payload["module_id"] = ticket.module_id
                payload["module_code"] = str(getattr(ticket, "module_code", "") or "").strip()
                payload["module_name"] = ticket.module_name
            elif not module_id:
                payload["module_id"] = None
                payload["module_code"] = ""
                payload["module_name"] = (
                    sync_object.module_name
                    or str((detected or {}).get("moduleName") or "").strip()
                    or ""
                ) if keep_raw_on_miss else ""
            if not str(payload.get("module_name") or "").strip():
                payload["module_name"] = module_name_fallback if keep_raw_on_miss else ""
            if module_name_fallback and keep_raw_on_miss:
                meta_source = meta.get("source") if isinstance(meta.get("source"), dict) else {}
                meta_source["moduleName"] = module_name_fallback
                meta["source"] = meta_source

        # 守卫拦截时剔除本次检测出的状态：merge 不再覆写库内状态，其他字段照常合并。
        # detected 用本地副本，避免污染调用方传入的原始字典（事件审计仍能看到原始 detected）。
        merge_detected = dict(detected or {})
        if status_guard_decision.keep_internal:
            merge_detected.pop("status", None)
        payload = cls.merge_external_text_fields(payload, merge_detected, sync_object)
        # 只允许规则结果更新 SN/SG 内部人员，空槽位不从来源字段回填。
        if sync_scene in {"snow_pull", "sg_pull"}:
            assignment = (detected or {}).get("ticketAssignmentResult") or {}
            identities = dict(source_extra.get("assignment_identity") or {})
            for role, id_col, name_col in (
                ("currentAssignee", "current_assignee_id", "current_assignee_name"),
                ("firstLine", "first_line_assignee_id", "first_line_assignee_name"),
                ("internalOwner", "internal_owner_id", "internal_owner_name"),
            ):
                person = (assignment.get("roles") or {}).get(role)
                if isinstance(person, dict):
                    payload[id_col] = SyncUtil.safe_int(person.get("userId")) or None
                    payload[name_col] = str(person.get("name") or "").strip()
                    identities[role] = {
                        "userId": payload[id_col],
                        "name": payload[name_col],
                        "email": str(person.get("email") or ""),
                    }
                else:
                    payload[id_col] = getattr(ticket, id_col, None)
                    payload[name_col] = str(getattr(ticket, name_col, "") or "")
            extra_data["assignment_identity"] = identities

        if status_guard_decision.keep_internal and ticket is not None:
            # 普通状态同步被守卫拦截时保留库内值，但新进入/语义变化的规则状态可覆盖。
            payload["status"] = str(ticket.status or "").strip()
        if is_remote_pull and resolved_assignee_name and not resolved_assignee_id:
            payload["current_assignee_id"] = None
        # 串人防线：解析失败（本轮有人员名称但 ID 未命中）时强制置空本轮写入的 ID，
        # 覆盖 merge_external_text_fields 之外所有兜底路径，保证 ID 与名称同轮同源。
        # 判据用"本轮解析出了名称但没解析出 ID"，与 remote_pull 置空口径一致。
        if resolved_assignee_name and not resolved_assignee_id and "current_assignee_id" in payload:
            payload["current_assignee_id"] = None
        if resolved_first_line_name and not resolved_first_line_id and "first_line_assignee_id" in payload:
            payload["first_line_assignee_id"] = None
        if resolved_internal_owner_name and not resolved_internal_owner_id and "internal_owner_id" in payload:
            payload["internal_owner_id"] = None
        version_key = normalize_ticket_version_key((detected or {}).get("versionKey")) or normalize_ticket_version_key(
            sync_object.detected_version_key
        )
        payload["submit_time"] = TicketProcessingMetricService.resolve_submit_time(
            explicit_submit_time=sync_object.submit_time or (ticket.submit_time if ticket else None),
            extra_data=extra_data,
            create_time=external_create_time,
            fallback_time=now,
        )
        payload["affected_version_id"] = sync_object.affected_version_id or (
            ticket.affected_version_id if ticket else None
        )
        payload["planned_fix_version_id"] = sync_object.planned_fix_version_id or (
            ticket.planned_fix_version_id if ticket else None
        )
        payload["fixed_version_id"] = sync_object.fixed_version_id or (ticket.fixed_version_id if ticket else None)
        payload["released_version_id"] = sync_object.released_version_id or (
            ticket.released_version_id if ticket else None
        )
        if version_key and not payload["affected_version_id"]:
            payload["_detected_affected_version_key"] = version_key
        payload["processed_at"] = sync_object.processed_at or (ticket.processed_at if ticket else None)
        payload["released_at"] = sync_object.released_at or (ticket.released_at if ticket else None)
        payload["verified_at"] = sync_object.verified_at or (ticket.verified_at if ticket else None)
        # 规则状态与外部原文守卫独立：新语义进入可突破旧原文未变化的守卫，
        # 持续命中不覆盖本轮真实外部状态映射；状态留痕不复用人员 assignment_rule_mark。
        assignment_result = (detected or {}).get("ticketAssignmentResult")
        rule_status = TicketAssignmentDecisionService.resolve_rule_status(
            assignment_result, source_extra.get("rule_status_state")
        )
        extra_data["rule_status_state"] = rule_status.state
        if rule_status.apply:
            payload["status"] = rule_status.status
        if isinstance(assignment_result, dict):
            assignment_result["statusApplied"] = rule_status.apply
        logger.info(
            f"规则状态进入判定: ticket_no={sync_object.ticket_no}, apply={rule_status.apply}, "
            f"active={rule_status.state['active']}, status={rule_status.status or '-'}"
        )
        event = (detected or {}).get("statusEvent")
        previous_event = source_extra.get("statusEvent") or {}
        if isinstance(event, dict):
            entered = not previous_event.get("active") or previous_event.get("fingerprint") != event.get("fingerprint")
            if entered:
                payload["status"] = event["status"]
            elif ticket is not None and not rule_status.apply:
                payload["status"] = ticket.status
            extra_data["statusEvent"] = {**event, "active": True, "entered": entered}
            logger.info(
                f"外部状态事件判定: ticket_no={sync_object.ticket_no}, "
                f"entered={entered}, status={payload['status']}"
            )
        elif (detected or {}).get("statusEventObserved"):
            extra_data["statusEvent"] = {"active": False}
        # SN/SG 同步工单解决时间（resolved_at）按状态定稿写/清（2026-12-20）：
        # 状态映射/人员规则状态/状态事件/守卫全部定稿后取 payload["status"] 终值判定；
        # 终态名单来自 snowPull/sgPull.resolvedStatuses（置空=关闭）；仅同步拉取场景生效，
        # bitable 等其他来源的 payload 不携带 pull 配置段，天然跳过。
        if sync_scene in {"snow_pull", "sg_pull"} and isinstance(sync_config, dict):
            pull_config = sync_config.get("snowPull" if sync_scene == "snow_pull" else "sgPull")
            if isinstance(pull_config, dict):
                TicketProcessingMetricService.apply_resolved_at_sync(
                    ticket=ticket,
                    to_status=str(payload.get("status") or ""),
                    resolved_statuses=pull_config.get("resolvedStatuses") or [],
                    update_data=payload,
                    now=now,
                )
        if ticket:
            TicketProcessingMetricService.apply_status_time_fields(
                ticket=ticket,
                from_status=ticket.status,
                to_status=str(payload.get("status") or ""),
                update_data=payload,
                now=now,
            )
        elif not payload.get("processed_at") and (
            str(payload.get("status") or "") in TicketProcessingMetricService.PROCESSED_STATUSES
            or TicketProcessingMetricService.has_processing_conclusion(payload)
        ):
            payload["processed_at"] = now

        log_pull_hints = cls.refresh_log_pull_hints(
            extra_data=extra_data,
            sync_object=sync_object,
            detected=detected,
            incoming_project_value=incoming_project_value,
        )
        if log_pull_hints:
            extra_data["log_pull_hints"] = log_pull_hints

        bitable_email_sync = (
            dict(extra_data.pop("_bitable_email_sync"))
            if isinstance(extra_data.get("_bitable_email_sync"), dict)
            else {}
        )
        if bitable_email_sync:
            meta["bitableEmailSync"] = bitable_email_sync
        # SN 状态守卫审计写入 external_sync.statusGuard：记录判定依据（本次/上次 SN 状态文本、
        # 本次映射结果、库内状态）供详情页透出与排查还原；非 snow_pull 场景 audit.scope 为场景名。
        meta["statusGuard"] = status_guard_decision.audit
        # 模块守卫审计写入 external_sync.moduleGuard：记录拦截口径（库内定案模块、未命中的源原文、
        # 开关与映射命中状态）供排查还原；放行轮同样写入，与状态守卫审计口径一致。
        # incomingModuleName 只在未命中分支有定义，命中轮保持分支前的空串默认值。
        meta["moduleGuard"] = TicketSyncModuleGuardService.build_audit_with_context(
            decision=module_guard_decision,
            incoming_module_name=incoming_module_name,
            keep_raw_on_miss=keep_raw_on_miss,
            mapping_matched=bool(
                isinstance(module_result, ModuleMappingResult)
                and (module_result.mapping_matched or module_result.resolved_module_id)
            ),
        )
        extra_data = cls.attach_meta(extra_data, meta)
        payload["extra_data"] = extra_data
        if not ticket:
            payload.update(
                {
                    "create_by": _user_name(current_user),
                    "create_time": now,
                }
            )
        payload["extra_data"] = extra_data
        return payload, meta, revision

    @classmethod
    def resolve_external_create_time(
        cls,
        *,
        sync_object: TicketExternalSyncUpsertModel,
        existing_meta: dict[str, Any] | None,
    ) -> str:
        """
        解析并固定外部工单创建时间。
        :param sync_object: 外部同步模型。
        :param existing_meta: 已存在的同步元数据。
        :return: ISO 格式创建时间文本。
        """
        current_meta = existing_meta if isinstance(existing_meta, dict) else {}
        source_snapshot = current_meta.get("source") if isinstance(current_meta.get("source"), dict) else {}
        existing_external_time = current_meta.get("externalCreateTime") or source_snapshot.get("externalCreateTime")
        parsed_existing = SyncUtil.parse_datetime_value(existing_external_time)
        if parsed_existing:
            return parsed_existing.isoformat()

        raw_payload = sync_object.raw_payload if isinstance(sync_object.raw_payload, dict) else {}
        parsed_candidate = (
            SyncUtil.parse_datetime_value(sync_object.create_time)
            or SyncUtil.parse_datetime_value(raw_payload.get("externalCreateTime"))
            or SyncUtil.parse_datetime_value(raw_payload.get("external_create_time"))
            or SyncUtil.parse_datetime_value(raw_payload.get("createTime"))
            or SyncUtil.parse_datetime_value(raw_payload.get("create_time"))
            or SyncUtil.parse_datetime_value(sync_object.source.pushed_at)
            or datetime.now()
        )
        return parsed_candidate.isoformat()

    @classmethod
    def merge_external_text_fields(
        cls,
        base_data: dict[str, Any],
        detected: dict[str, Any],
        sync_object: TicketExternalSyncUpsertModel,
    ) -> dict[str, Any]:
        """
        将识别出的外部文本字段合并到 Ticket payload 和同步来源快照。
        :param base_data: 已构造的 Ticket payload。
        :param detected: 字段识别结果。
        :param sync_object: 外部同步模型。
        :return: 合并后的 payload。
        """
        merged = dict(base_data)
        status_value = str(detected.get("status") or "").strip()
        assignee_id = SyncUtil.safe_int(detected.get("assigneeId"))
        assignee_name = str(detected.get("assigneeName") or "").strip()
        first_line_assignee_id = SyncUtil.safe_int(detected.get("firstLineAssigneeId"))
        first_line_assignee_name = str(detected.get("firstLineAssigneeName") or "").strip()
        internal_owner_id = SyncUtil.safe_int(detected.get("internalOwnerId"))
        internal_owner_name = str(detected.get("internalOwnerName") or "").strip()
        detected_module_name = str(detected.get("moduleName") or "").strip()
        if status_value:
            merged["status"] = status_value
        # 人员三字段（当前处理人/1线/内部负责人）更新口径：本轮携带该角色的任何信息（ID 或名称）
        # 时 ID 与名称一起更新，保持两个字段来自同一轮解析结果，杜绝"ID 是旧人、名称是新人"的串人组合。
        # 解析失败时 ID 为 None 且名称为外部原样文本，二者一起写入（ID 置空语义）。
        if assignee_id or assignee_name:
            merged["current_assignee_id"] = assignee_id or None
            merged["current_assignee_name"] = assignee_name
        if first_line_assignee_id or first_line_assignee_name:
            merged["first_line_assignee_id"] = first_line_assignee_id or None
            merged["first_line_assignee_name"] = first_line_assignee_name
            # 一线与提单人已按角色解耦（2026-12-02 映射化改造）：一线来源=字段映射 firstLineAssigneeName
            # 或工单人员规则复写；报告人由 sync_object.reporter_name 独立写入，不再反向联动污染。
        if internal_owner_id or internal_owner_name:
            merged["internal_owner_id"] = internal_owner_id or None
            merged["internal_owner_name"] = internal_owner_name

        extra_data = dict(merged.get("extra_data") or {}) if isinstance(merged.get("extra_data"), dict) else {}
        external_sync = extra_data.get(cls.META_KEY) if isinstance(extra_data.get(cls.META_KEY), dict) else {}
        source_snapshot = external_sync.get("source") if isinstance(external_sync.get("source"), dict) else {}
        source_snapshot.update(
            {
                "status": status_value or source_snapshot.get("status"),
                "assigneeId": assignee_id or source_snapshot.get("assigneeId"),
                "assigneeName": assignee_name or source_snapshot.get("assigneeName"),
                "firstLineAssigneeId": first_line_assignee_id or source_snapshot.get("firstLineAssigneeId"),
                "firstLineAssigneeName": first_line_assignee_name or source_snapshot.get("firstLineAssigneeName"),
                "internalOwnerId": internal_owner_id or source_snapshot.get("internalOwnerId"),
                "internalOwnerName": internal_owner_name or source_snapshot.get("internalOwnerName"),
                "ticketUrl": str(sync_object.ticket_url or "").strip() or source_snapshot.get("ticketUrl"),
                "projectName": str(sync_object.project_name or "").strip() or source_snapshot.get("projectName"),
                "moduleName": str(sync_object.module_name or "").strip()
                or detected_module_name
                or source_snapshot.get("moduleName"),
                "vendorId": SyncUtil.safe_int(detected.get("vendorId")) or source_snapshot.get("vendorId"),
                "vendorName": str(detected.get("vendorName") or "").strip() or source_snapshot.get("vendorName"),
                "sourceStoreCode": TicketStoreResolutionUtil.resolve_source_store_code(
                    raw_payload=sync_object.raw_payload,
                    extra_data=extra_data,
                    log_pull_config=sync_object.log_pull_config,
                )
                or source_snapshot.get("sourceStoreCode"),
                "storeId": str(detected.get("storeId") or "").strip() or source_snapshot.get("storeId"),
                "storeName": str(detected.get("storeName") or "").strip() or source_snapshot.get("storeName"),
                "posNo": SyncUtil.safe_int(detected.get("posNo")) or source_snapshot.get("posNo"),
                "scoNo": SyncUtil.safe_int(detected.get("scoNo")) or source_snapshot.get("scoNo"),
            }
        )
        external_sync["source"] = source_snapshot
        extra_data[cls.META_KEY] = external_sync
        merged["extra_data"] = extra_data
        return merged
