import hashlib
from datetime import datetime
from typing import Any

from fastapi.concurrency import run_in_threadpool
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from config.database import SessionLocal
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_admin.service.ai_prompt_template_service import AiPromptTemplateService
from module_hrm.entity.do.module_do import HrmModule
from module_hrm.entity.do.project_do import HrmProject
from module_hrm.entity.vo.common_vo import CrudResponseModel
from module_hrm.enums.enums import QtrDataStatusEnum
from modules.ticket.dao.ticket_dao import TicketDao, _date_end, _date_start
from modules.ticket.dao.ticket_issue_dao import TicketIssueDao
from modules.ticket.entity.do.ticket_do import (
    KnowledgeArticle,
    Ticket,
    TicketAssignHistory,
    TicketComment,
    TicketEvent,
    TicketMessage,
    TicketRca,
    TicketSnapshot,
    TicketStatusHistory,
    WorkflowStatus,
    WorkflowTransition,
)
from modules.ticket.entity.vo.ticket_log_pull_vo import TicketLogPullCreateModel
from modules.ticket.entity.vo.ticket_read_vo import TicketCustomerDisplayModel
from modules.ticket.entity.vo.ticket_vo import (
    KnowledgeArticleModel,
    KnowledgeArticleQueryModel,
    TicketAiAnalysisRequestModel,
    TicketAssignModel,
    TicketCommentCreateModel,
    TicketCreateModel,
    TicketEventCreateModel,
    TicketMessageCreateModel,
    TicketQueryModel,
    TicketRcaModel,
    TicketSnapshotModel,
    TicketStatusChangeModel,
    TicketUpdateModel,
    WorkflowStatusModel,
    WorkflowTransitionModel,
)
from modules.ticket.enums.ticket_enums import TicketEventType, TicketStatus
from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService
from modules.ticket.service.ai.ticket_auto_classification_service import TicketAutoClassificationService
from modules.ticket.service.ai.ticket_embedding_service import TicketEmbeddingService
from modules.ticket.service.ai.ticket_light_ai_service import TicketLightAiService
from modules.ticket.service.ai.ticket_prompt_service import TicketPromptService
from modules.ticket.service.ai.ticket_similarity_case_service import TicketSimilarityCaseService
from modules.ticket.service.ai.ticket_similarity_query_service import TicketSimilarityQueryService
from modules.ticket.service.ai.ticket_status_summary_service import TicketStatusSummaryService
from modules.ticket.service.ai.ticket_vector_refresh_service import TicketVectorRefreshService
from modules.ticket.service.collaboration.ticket_comment_core_service import TicketCommentCoreService
from modules.ticket.service.collaboration.ticket_comment_file_service import TicketCommentFileService
from modules.ticket.service.collaboration.ticket_comment_image_service import TicketCommentImageService
from modules.ticket.service.collaboration.ticket_comment_segment_service import TicketCommentSegmentService
from modules.ticket.service.collaboration.ticket_message_sync_service import TicketMessageSyncService
from modules.ticket.service.core.ticket_processing_metric_service import TicketProcessingMetricService
from modules.ticket.service.core.ticket_read_service import TicketReadService
from modules.ticket.service.core.ticket_version_service import TicketVersionService
from modules.ticket.service.log_pull.ticket_log_pull_service import TicketLogPullService
from modules.ticket.service.sync.ticket_manual_create_post_process_service import (
    TicketManualCreatePostProcessService,
)
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.util.sync_util import SyncUtil
from modules.ticket.util.ticket_common_util import (
    user_id as _user_id,
)
from modules.ticket.util.ticket_common_util import (
    user_name as _user_name,
)
from utils.common_util import CamelCaseUtil
from utils.log_util import logger
from utils.snowflake import snowIdWorker


def _dump_model(model, *, exclude_none: bool = True) -> dict[str, Any]:
    """
    将 Pydantic 模型转换为数据库字段字典。
    :param model: Pydantic模型
    :param exclude_none: 是否排除空值
    :return: 字典
    """
    return model.model_dump(by_alias=False, exclude_none=exclude_none)


def _camelize(value):
    """
    递归转换字典键为小驼峰，保证接口返回与前端字段约定一致。
    :param value: 字典、列表或普通值
    :return: 转换后的结果
    """
    if isinstance(value, dict):
        return {CamelCaseUtil.snake_to_camel(key): _camelize(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_camelize(item) for item in value]
    return value


def _dump_ticket_update_fields(model: TicketUpdateModel) -> dict[str, Any]:
    """按请求实际携带字段构建人工编辑 payload，保留显式 None 作为清空意图。"""
    data = model.model_dump(by_alias=False, exclude_unset=True)
    for role in ("current_assignee", "first_line_assignee", "internal_owner"):
        id_key, name_key = f"{role}_id", f"{role}_name"
        if id_key in data and not data[id_key]:
            data[id_key] = None
            data[name_key] = str(data.get(name_key) or "").strip()
        elif name_key in data and id_key not in data:
            # 仅传显示名视为外部身份，清除可能存在的旧本地 ID。
            data[id_key] = None
            data[name_key] = str(data[name_key] or "").strip()
    return data


def _normalize_ticket_update_assignee_pairs(query_db: Session, data: dict[str, Any]) -> None:
    """人员 ID 显式变更时重建名称，避免 ID 与名称留存为不同人员。"""
    for role in ("current_assignee", "first_line_assignee", "internal_owner"):
        id_key, name_key = f"{role}_id", f"{role}_name"
        if id_key not in data or not data[id_key]:
            continue
        user = TicketDao.get_user_by_id_sync(query_db, data[id_key])
        data[name_key] = (
            user.nick_name or user.user_name or ""
            if user else str(data.get(name_key) or "").strip()
        )


# 人工编辑的槽位（snake）→ 身份快照键（camel）映射（人员所有权接管共用）
_TICKET_ROLE_IDENTITY_KEYS = {
    "current_assignee": "currentAssignee",
    "first_line_assignee": "firstLine",
    "internal_owner": "internalOwner",
}


def _collect_manual_person_changes(ticket: Any, data: dict[str, Any]) -> dict[str, tuple[int | None, str]]:
    """识别人工编辑中实际变更的人员槽位（与库内现值比对，值有变化才算人工接管）。

    仅按请求实际携带的字段比对：正常编辑链路经 _dump_ticket_update_fields 后 ID/名称
    成对出现；未携带的字段沿用库内现值，避免"只传 ID 重保存"误判为接管。
    """
    changed: dict[str, tuple[int | None, str]] = {}
    for role in ("current_assignee", "first_line_assignee", "internal_owner"):
        id_key, name_key = f"{role}_id", f"{role}_name"
        id_present, name_present = id_key in data, name_key in data
        if not id_present and not name_present:
            continue
        current_fallback_id = getattr(ticket, id_key, None) or None
        new_id = (SyncUtil.safe_int(data.get(id_key)) or None) if id_present else current_fallback_id
        new_name = (
            str(data.get(name_key) or "").strip()
            if name_present
            else str(getattr(ticket, name_key, "") or "").strip()
        )
        current_id = getattr(ticket, id_key, None) or None
        current_name = str(getattr(ticket, name_key, "") or "").strip()
        if (new_id or None) != (current_id or None) or new_name != current_name:
            changed[role] = (new_id, new_name)
    return changed


def _rebuild_manual_identity(
    extra_data: dict[str, Any], role_key: str, user_id: Any, user_name: Any, email: str
) -> None:
    """人工/流转变更人员后重建该槽位身份快照（userId/姓名/邮箱与主表人员保持一致）。"""
    identities = dict(extra_data.get("assignment_identity") or {})
    identities[role_key] = {
        "userId": SyncUtil.safe_int(user_id) or None,
        "name": str(user_name or ""),
        "email": str(email or ""),
    }
    extra_data["assignment_identity"] = identities


def _apply_manual_person_ownership(
    ticket: Any, data: dict[str, Any], query_db: Session, extra_data: dict[str, Any]
) -> bool:
    """人工编辑变更人员槽位时接管人员所有权：清规则留痕并重建身份快照。

    留痕（assignment_rule_mark）是"当前人员由人员规则写入"的所有权凭证；人工改人
    后清除留痕，人员规则解析守卫据此跳过"库内已有人且无有效留痕"的槽位（人工值
    不被同步规则覆写）。身份快照同步重建，保证飞书圈人/邮箱类消费不指向旧人。
    值无变化（重复保存同一人）不接管，避免误清池粘性。
    :return: 是否发生了人员接管（True 时需把 extra_data 写回保存 payload）。
    """
    changed = _collect_manual_person_changes(ticket, data)
    if not changed:
        return False
    extra_data.pop("assignment_rule_mark", None)
    identities = extra_data.get("assignment_identity") or {}
    for role, (new_id, new_name) in changed.items():
        role_key = _TICKET_ROLE_IDENTITY_KEYS[role]
        email = ""
        if new_id:
            user = TicketDao.get_user_by_id_sync(query_db, new_id)
            email = str(getattr(user, "email", "") or "").strip() if user else ""
        else:
            # 纯外部人（仅姓名）：姓名未变沿用旧邮箱，姓名变了旧邮箱不再可信
            old = identities.get(role_key) or {}
            if new_name and str(old.get("name") or "").strip() == new_name:
                email = str(old.get("email") or "").strip()
        _rebuild_manual_identity(extra_data, role_key, new_id, new_name, email)
    return True


def _normalize_int_list(value: Any) -> list[int]:
    """
    将前端多选参数归一化为整数列表。
    :param value: 逗号分隔字符串、数组或单个值
    :return: 去重后的整数列表
    """
    if value is None or value == "":
        return []
    raw_items = value if isinstance(value, (list, tuple, set)) else str(value).split(",")
    normalized: list[int] = []
    for item in raw_items:
        text = str(item or "").strip()
        if not text:
            continue
        try:
            item_id = int(text)
        except ValueError:
            continue
        if item_id not in normalized:
            normalized.append(item_id)
    return normalized


def _normalize_text_list(value: Any) -> list[str]:
    """
    将前端多选文本参数归一化为字符串列表。
    :param value: 逗号分隔字符串、数组或单个值
    :return: 去重后的非空字符串列表
    """
    if value is None or value == "":
        return []
    raw_items = value if isinstance(value, (list, tuple, set)) else str(value).split(",")
    normalized: list[str] = []
    for item in raw_items:
        text = str(item or "").strip()
        if text and text not in normalized:
            normalized.append(text)
    return normalized


def _ticket_no() -> str:
    """
    生成工单编号。
    :return: 工单编号
    """
    return f"TK{datetime.now().strftime('%Y%m%d')}{snowIdWorker.get_id()}"


def _text_sha256(value: Any) -> str:
    """
    计算文本 SHA256，用于记录翻译来源快照。
    :param value: 原始文本
    :return: SHA256 摘要
    """
    return hashlib.sha256(str(value or "").strip().encode("utf-8")).hexdigest()


def _resolve_ticket_original_description(ticket: Ticket) -> str:
    """
    获取工单原始描述。
    口径约定（2026-10-03 起）：description 只存原始内容，直接取字段；
    译文独立存 extra_data.ai_translation，不再需要任何拼接/拆分兼容。
    :param ticket: 工单对象
    :return: 工单原始描述
    """
    return str(ticket.description or "").strip()


def _extract_ticket_sync_summary(extra_data: Any) -> dict[str, Any] | None:
    """
    从扩展字段中提取同步摘要信息。
    :param extra_data: 工单扩展字段
    :return: 同步摘要
    """
    if not isinstance(extra_data, dict):
        return None
    sync_meta = extra_data.get("external_sync")
    if not isinstance(sync_meta, dict):
        sync_meta = extra_data.get("externalSync")
    if not isinstance(sync_meta, dict):
        return None
    sync_state = sync_meta.get("sync_state") if isinstance(sync_meta.get("sync_state"), dict) else {}
    if not isinstance(sync_state, dict):
        sync_state = sync_meta.get("syncState") if isinstance(sync_meta.get("syncState"), dict) else {}
    automation = sync_state.get("automation") if isinstance(sync_state.get("automation"), dict) else {}
    source_payload = sync_meta.get("source") if isinstance(sync_meta.get("source"), dict) else {}
    external_create_time = (
        sync_meta.get("externalCreateTime")
        or sync_meta.get("external_create_time")
        or source_payload.get("externalCreateTime")
        or source_payload.get("external_create_time")
    )
    return {
        "revision": int(sync_meta.get("revision") or 0),
        "sourceSystem": sync_meta.get("sourceSystem") or source_payload.get("system"),
        "sourceRecordId": (
            sync_meta.get("sourceRecordId") or source_payload.get("recordId") or source_payload.get("record_id")
        ),
        "sourceRecordUrl": (
            sync_meta.get("sourceRecordUrl") or source_payload.get("recordUrl") or source_payload.get("record_url")
        ),
        "externalCreateTime": external_create_time,
        "status": sync_state.get("status") or "pending",
        "lastPulledAt": sync_state.get("last_pulled_at"),
        "lastConsumer": sync_state.get("last_consumer"),
        "lastBatchId": sync_state.get("last_batch_id"),
        "automationStatus": automation.get("status"),
        "automationStep": automation.get("current_step"),
        "automationError": automation.get("last_error"),
    }


def _extract_ticket_store_info(extra_data: Any) -> dict[str, str]:
    """
    从扩展字段中提取门店展示信息。
    数据来源与优先级：
    1. external_sync.source.storeName/storeId（外部同步快照，storeId 为映射成功的 org_no 空间编号）；
    2. extra_data.log_pull_hints.storeName/storeId（日志拉取提示，创建工单时携带）。
    口径约定：只取 storeName（门店名称）与 storeId（org_no 空间编号）用于展示，
    绝不取 sourceStoreCode（store_code/SAP 空间），避免误导用户。
    :param extra_data: 工单扩展字段
    :return: 门店信息字典，含 storeName/storeId，可能为空字符串
    """
    if not isinstance(extra_data, dict):
        return {"storeName": "", "storeId": ""}
    source_payload = extra_data.get("external_sync")
    if not isinstance(source_payload, dict):
        source_payload = extra_data.get("externalSync")
    source_payload = source_payload.get("source") if isinstance(source_payload, dict) else None
    if not isinstance(source_payload, dict):
        source_payload = {}
    hints = extra_data.get("log_pull_hints")
    if not isinstance(hints, dict):
        hints = extra_data.get("logPullHints")
    hints = hints if isinstance(hints, dict) else {}
    store_name = str(source_payload.get("storeName") or hints.get("storeName") or hints.get("store_name") or "").strip()
    store_id = str(source_payload.get("storeId") or hints.get("storeId") or hints.get("store_id") or "").strip()
    return {"storeName": store_name, "storeId": store_id}


def _extract_ticket_automation_config(data: dict[str, Any]) -> tuple[bool, dict[str, Any] | None]:
    """
    提取工单创建或编辑时携带的日志自动化配置。
    :param data: 工单字段字典
    :return: 是否启用日志拉取、日志拉取配置
    """
    need_log_pull = bool(data.pop("need_log_pull", False))
    log_pull_config = data.pop("log_pull_config", None)
    if isinstance(log_pull_config, dict):
        return need_log_pull, log_pull_config
    return need_log_pull, None


def _extract_ticket_manual_automation_config(data: dict[str, Any]) -> bool:
    """
    提取工单创建或编辑时的手动自动翻译开关。
    从 translateConfig 读取手动创建场景开关。
    :param data: 工单字段字典
    :return: 是否自动翻译
    """
    return bool(data.pop("auto_translate", False))


def _is_end_status(status: str) -> bool:
    """
    判断状态是否为结束态。
    :param status: 状态编码
    :return: 是否结束态
    """
    return status in {
        TicketStatus.RESOLVED.value,
        TicketStatus.CLOSED.value,
        TicketStatus.REJECTED.value,
        TicketStatus.NON_PROBLEM.value,
        TicketStatus.DESIGN_AS_EXPECTED.value,
        TicketStatus.USER_MISOPERATION.value,
        TicketStatus.DUPLICATED.value,
    }


def _normalize_role_codes(raw_roles: Any) -> list[str]:
    """
    归一化流转规则中的角色编码列表。
    :param raw_roles: 原始角色数据
    :return: 去重后的角色编码列表
    """
    if not isinstance(raw_roles, list):
        return []
    normalized: list[str] = []
    for item in raw_roles:
        role_code = str(item or "").strip()
        if role_code and role_code not in normalized:
            normalized.append(role_code)
    return normalized


def _parse_transition_extension(raw_value: Any) -> dict[str, Any]:
    """
    从 `allowed_roles` JSON 中解析工单流转扩展配置。
    :param raw_value: 数据库中的 `allowed_roles`
    :return: 统一结构的扩展配置
    """
    extension = {
        "allowed_roles": [],
        "target_assignee_id": None,
        "target_assignee_name": "",
        "notify_enabled": False,
        "notify_remark": "",
    }
    if isinstance(raw_value, list):
        extension["allowed_roles"] = _normalize_role_codes(raw_value)
        return extension
    if not isinstance(raw_value, dict):
        return extension

    roles = raw_value.get("roles")
    if not isinstance(roles, list):
        roles = raw_value.get("allowedRoles")
    extension["allowed_roles"] = _normalize_role_codes(roles)

    assignee_payload = raw_value.get("assignee") if isinstance(raw_value.get("assignee"), dict) else {}
    extension["target_assignee_id"] = (
        assignee_payload.get("userId") or raw_value.get("targetAssigneeId") or raw_value.get("target_assignee_id")
    )
    extension["target_assignee_name"] = str(
        assignee_payload.get("userName")
        or raw_value.get("targetAssigneeName")
        or raw_value.get("target_assignee_name")
        or ""
    ).strip()

    notification_payload = raw_value.get("notification") if isinstance(raw_value.get("notification"), dict) else {}
    extension["notify_enabled"] = bool(
        notification_payload.get("enabled")
        if "enabled" in notification_payload
        else raw_value.get("notifyEnabled") or raw_value.get("notify_enabled")
    )
    extension["notify_remark"] = str(
        notification_payload.get("remark") or raw_value.get("notifyRemark") or raw_value.get("notify_remark") or ""
    ).strip()
    return extension


def _build_transition_storage_payload(transition_object: WorkflowTransitionModel) -> dict[str, Any]:
    """
    构建写入 `allowed_roles` JSON 列的流转扩展配置。
    :param transition_object: 流转规则入参
    :return: 可直接入库的 JSON 字典
    """
    role_source = transition_object.allowed_roles
    if isinstance(role_source, dict):
        role_source = _parse_transition_extension(role_source).get("allowed_roles")
    return {
        "roles": _normalize_role_codes(role_source),
        "assignee": {
            "userId": transition_object.target_assignee_id,
            "userName": (transition_object.target_assignee_name or "").strip(),
        },
        "notification": {
            "enabled": bool(transition_object.notify_enabled),
            "remark": (transition_object.notify_remark or "").strip(),
        },
    }


def _join_text_lines(values: list[Any], *, empty: str = "") -> str:
    """
    将字符串列表拼接为换行文本。
    :param values: 原始值列表
    :param empty: 空列表返回值
    :return: 换行文本
    """
    lines = [str(item).strip() for item in values if str(item or "").strip()]
    return "\n".join(lines) if lines else empty


class TicketService:
    """
    工单模块服务层，负责工单生命周期、状态机、事件和知识库业务逻辑。
    """

    @staticmethod
    def _expand_stat_filter_values(raw_value: Any, options: list[dict[str, Any]]) -> str | None:
        """
        将统计枚举筛选值扩展为编码和显示名，兼容历史数据把 label 写入主表的情况。
        :param raw_value: 前端传入的逗号分隔筛选值
        :param options: 当前统计枚举选项
        :return: 逗号分隔的编码和显示名；无有效值时返回 None
        """
        values = _normalize_text_list(raw_value)
        if not values:
            return None
        expanded: list[str] = []
        for value in values:
            if value not in expanded:
                expanded.append(value)
            lowered = value.lower()
            for option in options:
                option_value = str(option.get("value") or option.get("code") or "").strip()
                option_label = str(option.get("label") or option.get("name") or "").strip()
                if lowered not in {option_value.lower(), option_label.lower()}:
                    continue
                for candidate in (option_value, option_label):
                    if candidate and candidate not in expanded:
                        expanded.append(candidate)
        return ",".join(expanded) if expanded else None

    @classmethod
    async def _build_ticket_list_filter_query(cls, query_db: AsyncSession, query: TicketQueryModel) -> TicketQueryModel:
        """
        构建工单列表实际查询参数，补齐统计枚举筛选的编码和显示名兼容值。
        :param query_db: 数据库会话
        :param query: 原始查询参数
        :return: 可传入 DAO 的查询参数
        """
        if not any(
            _normalize_text_list(value)
            for value in (query.root_cause_types, query.root_cause_type, query.solution_types, query.solution_type)
        ):
            return query
        stat_config = await TicketSyncConfigService.get_ticket_stat_classification_options(query_db)
        root_cause_options = (
            stat_config.get("rootCauseTypes") if isinstance(stat_config.get("rootCauseTypes"), list) else []
        )
        solution_options = (
            stat_config.get("solutionTypes") if isinstance(stat_config.get("solutionTypes"), list) else []
        )
        update_data = {
            "root_cause_types": cls._expand_stat_filter_values(query.root_cause_types, root_cause_options),
            "root_cause_type": cls._expand_stat_filter_values(query.root_cause_type, root_cause_options),
            "solution_types": cls._expand_stat_filter_values(query.solution_types, solution_options),
            "solution_type": cls._expand_stat_filter_values(query.solution_type, solution_options),
        }
        return query.model_copy(update={key: value for key, value in update_data.items() if value is not None})

    @classmethod
    async def init_default_workflow(cls, query_db: AsyncSession) -> None:
        """
        初始化默认工单工作流状态和流转配置。
        :param query_db: 数据库会话
        :return: 无
        """
        default_statuses = [
            (TicketStatus.PENDING.value, "待受理", True, False, 1),
            (TicketStatus.PROCESSING.value, "处理中", False, False, 2),
            (TicketStatus.WAIT_USER.value, "待用户反馈", False, False, 3),
            (TicketStatus.WAIT_DEV.value, "待开发", False, False, 4),
            (TicketStatus.WAIT_RELEASE.value, "待上线", False, False, 5),
            (TicketStatus.WAIT_VERIFY.value, "待验证", False, False, 6),
            (TicketStatus.RESOLVED.value, "已解决", False, True, 7),
            (TicketStatus.CLOSED.value, "已关闭", False, True, 8),
            (TicketStatus.REJECTED.value, "已驳回", False, True, 9),
            (TicketStatus.NON_PROBLEM.value, "非问题", False, True, 10),
            (TicketStatus.DESIGN_AS_EXPECTED.value, "设计如此", False, True, 11),
            (TicketStatus.USER_MISOPERATION.value, "用户误操作", False, True, 12),
            (TicketStatus.DUPLICATED.value, "重复工单", False, True, 13),
        ]
        status_rows = await query_db.execute(select(WorkflowStatus))
        existing_status_codes = {row.code for row in status_rows.scalars().all()}
        for code, name, is_start, is_end, order_num in default_statuses:
            if code not in existing_status_codes:
                query_db.add(
                    WorkflowStatus(code=code, name=name, is_start=is_start, is_end=is_end, order_num=order_num)
                )

        default_transitions = [
            (TicketStatus.PENDING.value, TicketStatus.PROCESSING.value, False, False),
            (TicketStatus.PENDING.value, TicketStatus.REJECTED.value, True, False),
            (TicketStatus.PENDING.value, TicketStatus.NON_PROBLEM.value, True, False),
            (TicketStatus.PROCESSING.value, TicketStatus.WAIT_USER.value, False, False),
            (TicketStatus.PROCESSING.value, TicketStatus.WAIT_DEV.value, False, False),
            (TicketStatus.PROCESSING.value, TicketStatus.WAIT_RELEASE.value, False, False),
            (TicketStatus.PROCESSING.value, TicketStatus.WAIT_VERIFY.value, False, False),
            (TicketStatus.PROCESSING.value, TicketStatus.RESOLVED.value, True, True),
            (TicketStatus.WAIT_USER.value, TicketStatus.PROCESSING.value, False, False),
            (TicketStatus.WAIT_DEV.value, TicketStatus.PROCESSING.value, False, False),
            (TicketStatus.WAIT_DEV.value, TicketStatus.WAIT_RELEASE.value, False, False),
            (TicketStatus.WAIT_RELEASE.value, TicketStatus.WAIT_VERIFY.value, False, False),
            (TicketStatus.WAIT_VERIFY.value, TicketStatus.RESOLVED.value, True, True),
            (TicketStatus.RESOLVED.value, TicketStatus.CLOSED.value, False, False),
            (TicketStatus.PROCESSING.value, TicketStatus.DESIGN_AS_EXPECTED.value, True, False),
            (TicketStatus.PROCESSING.value, TicketStatus.USER_MISOPERATION.value, True, False),
            (TicketStatus.PROCESSING.value, TicketStatus.DUPLICATED.value, True, False),
        ]
        transition_rows = await query_db.execute(select(WorkflowTransition))
        existing_transitions = {(row.from_status, row.to_status) for row in transition_rows.scalars().all()}
        for from_status, to_status, need_comment, need_resolution in default_transitions:
            if (from_status, to_status) not in existing_transitions:
                query_db.add(
                    WorkflowTransition(
                        from_status=from_status,
                        to_status=to_status,
                        allowed_roles=[],
                        need_comment=need_comment,
                        need_resolution=need_resolution,
                    )
                )
        await query_db.commit()

    @staticmethod
    def _extract_version_key_from_text(text: str | None) -> str:
        """
        从工单正文或标题中提取版本号。
        :param text: 待分析文本
        :return: 版本号，未命中返回空字符串
        """
        return TicketLightAiService.extract_version_key_from_text(text)

    @classmethod
    def _decorate_ticket_item(cls, item: dict[str, Any]) -> dict[str, Any]:
        """
        为工单返回结果补充项目名称和详情链接兜底。
        :param item: 工单字典
        :return: 补充后的工单字典
        """
        project_name = str(item.get("projectName") or item.get("merchantName") or "").strip()
        item["projectName"] = project_name
        if "merchantName" not in item:
            item["merchantName"] = project_name
        extra_data = item.get("extraData")
        if isinstance(extra_data, dict):
            state = extra_data.get("internal_status_sync") or extra_data.get("internalStatusSync") or {}
            item["returnCount"] = state.get("reentryCount") or 0
            item["lastReturnTime"] = state.get("lastReentryAt")
            item["lastReturnReason"] = state.get("lastReentryReason")
        sync_summary = _extract_ticket_sync_summary(extra_data)
        # 门店展示字段：从扩展字段提取，供工单详情与问题实例绑定工单列表展示"所属门店"
        item.update(_extract_ticket_store_info(extra_data))
        if not str(item.get("ticketUrl") or "").strip() and isinstance(sync_summary, dict):
            item["ticketUrl"] = sync_summary.get("ticketUrl") or sync_summary.get("sourceRecordUrl")
        if isinstance(sync_summary, dict) and sync_summary.get("externalCreateTime"):
            item["externalCreateTime"] = sync_summary.get("externalCreateTime")
        item["processingConclusionStatus"] = "processed" if item.get("processedAt") else "unprocessed"
        # 口径约定（2026-10-03 起）：description 即原文，译文独立存 ai_translation
        item["originalDescription"] = str(item.get("description") or "").strip()
        item["aiTranslation"] = (extra_data or {}).get("ai_translation") or ""
        item["aiTranslationProviderCode"] = (extra_data or {}).get("ai_translation_provider_code") or ""
        item["aiTranslationPromptCode"] = (extra_data or {}).get("ai_translation_prompt_code") or ""
        item["syncSummary"] = sync_summary
        # 一句话总结（给人看）：从扩展字段透出，未生成时为空
        summary_meta = (extra_data or {}).get("status_summary_meta")
        item["statusSummary"] = str((extra_data or {}).get("status_summary") or "")
        item["statusSummaryMeta"] = summary_meta if isinstance(summary_meta, dict) else None
        # SN 侧原始状态展示（一期补偿）：SN 状态映射只覆盖内部状态的一部分，且内部改状态后
        # SN 未变化时守卫会保留内部状态，两侧可能不一致；透出 SN 原始文本与守卫拦截信息，
        # 让"内部改过但 SN 还没变"的漂移可见。数据来自 external_field_mapping.ticketStatus
        # （SN 拉取原样沉淀）与 external_sync.statusGuard（守卫判定审计）。
        external_mapping = (
            (extra_data or {}).get("external_field_mapping")
            if isinstance((extra_data or {}).get("external_field_mapping"), dict)
            else {}
        )
        external_sync_meta = (extra_data or {}).get("external_sync")
        if not isinstance(external_sync_meta, dict):
            external_sync_meta = {}
        status_guard_audit = (
            external_sync_meta.get("statusGuard") if isinstance(external_sync_meta.get("statusGuard"), dict) else {}
        )
        item["externalStatusText"] = str(external_mapping.get("ticketStatus") or "").strip()
        # 客户侧状态和 Resolution SLA 只作为展示投影透出，不参与人工编辑或内部 status。
        customer_status = (
            external_mapping.get("customerExternalStatus")
            if "customerExternalStatus" in external_mapping
            else external_mapping.get("ticketStatus")
        )
        item["customerExternalStatus"] = str(customer_status or "").strip()
        sla_meta = (extra_data or {}).get("service_now_sla")
        if not isinstance(sla_meta, dict):
            sla_meta = {}
        # 新键显式为空表示已确认没有适用 SLA，不能再用存量值回填。
        if "resolutionBusinessTimeLeft" in external_mapping:
            sla_value = external_mapping["resolutionBusinessTimeLeft"]
        else:
            sla_value = (extra_data or {}).get("resolutionBusinessTimeLeft", sla_meta.get("businessTimeLeft"))
        item["resolutionBusinessTimeLeft"] = "0" if sla_value == 0 else str(sla_value or "").strip()
        item["resolutionSlaFetchedAt"] = str(
            external_mapping.get("resolutionSlaFetchedAt") or sla_meta.get("refreshedAt") or ""
        ).strip()
        item.update(TicketCustomerDisplayModel.model_validate(item).model_dump(by_alias=True))
        item["externalStatusGuard"] = {
            "kept": bool(status_guard_audit.get("kept")),
            "reason": str(status_guard_audit.get("reason") or "").strip(),
            "incomingStatusText": str(status_guard_audit.get("incomingStatusText") or "").strip(),
        }
        return item

    @classmethod
    async def _attach_issue_summary(cls, query_db: AsyncSession, items: list[dict[str, Any]]) -> None:
        """
        为工单列表或详情补充归属问题实例摘要字段。
        :param query_db: 数据库会话
        :param items: 工单字典列表
        :return: 无
        """
        issue_ids = []
        for item in items:
            if not isinstance(item, dict):
                continue
            issue_id = item.get("issueId") or item.get("issue_id")
            if issue_id and issue_id not in issue_ids:
                issue_ids.append(issue_id)
        issue_map = await TicketIssueDao.list_issue_summary_by_ids(query_db, issue_ids)
        for item in items:
            if not isinstance(item, dict):
                continue
            issue = issue_map.get(item.get("issueId") or item.get("issue_id"))
            if issue:
                item["issueNo"] = issue.issue_no
                item["issueTitle"] = issue.title
                item["issueStatus"] = issue.status
                item["issueAffectedTicketCount"] = issue.affected_ticket_count
                item["issue"] = CamelCaseUtil.transform_result(issue)
            else:
                item["issueNo"] = item.get("issueNo") or ""
                item["issueTitle"] = item.get("issueTitle") or ""

    @classmethod
    async def _attach_relation_codes(cls, query_db: AsyncSession, item: dict[str, Any]) -> dict[str, Any]:
        """
        根据项目/模块ID补充业务码，供外部同步链路传递。
        """
        project_id = item.get("projectId") or item.get("project_id")
        if project_id is not None:
            try:
                project_stmt = select(HrmProject).where(
                    HrmProject.project_id == int(project_id),
                    HrmProject.status == QtrDataStatusEnum.normal.value,
                    HrmProject.del_flag == "0",
                )
                project = (await query_db.execute(project_stmt)).scalars().first()
                if project:
                    item["projectCode"] = str(getattr(project, "project_code", "") or "").strip()
            except Exception:
                pass

        module_id = item.get("moduleId") or item.get("module_id")
        if module_id is not None:
            try:
                module_stmt = select(HrmModule).where(
                    HrmModule.module_id == int(module_id),
                    HrmModule.status == QtrDataStatusEnum.normal.value,
                )
                module = (await query_db.execute(module_stmt)).scalars().first()
                if module:
                    item["moduleCode"] = str(getattr(module, "module_code", "") or "").strip()
            except Exception:
                pass
        return item

    @classmethod
    def _attach_issue_summary_sync(cls, query_db: Session, items: list[dict[str, Any]]) -> None:
        """
        为工单列表或详情补充归属问题实例摘要字段（同步链路变体，流程与异步版逐行对齐）。
        :param query_db: 数据库会话
        :param items: 工单字典列表
        :return: 无
        """
        issue_ids = []
        for item in items:
            if not isinstance(item, dict):
                continue
            issue_id = item.get("issueId") or item.get("issue_id")
            if issue_id and issue_id not in issue_ids:
                issue_ids.append(issue_id)
        issue_map = TicketIssueDao.list_issue_summary_by_ids_sync(query_db, issue_ids)
        for item in items:
            if not isinstance(item, dict):
                continue
            issue = issue_map.get(item.get("issueId") or item.get("issue_id"))
            if issue:
                item["issueNo"] = issue.issue_no
                item["issueTitle"] = issue.title
                item["issueStatus"] = issue.status
                item["issueAffectedTicketCount"] = issue.affected_ticket_count
                item["issue"] = CamelCaseUtil.transform_result(issue)
            else:
                item["issueNo"] = item.get("issueNo") or ""
                item["issueTitle"] = item.get("issueTitle") or ""

    @classmethod
    def _attach_relation_codes_sync(cls, query_db: Session, item: dict[str, Any]) -> dict[str, Any]:
        """
        根据项目/模块ID补充业务码，供外部同步链路传递（同步链路变体，流程与异步版逐行对齐）。
        """
        project_id = item.get("projectId") or item.get("project_id")
        if project_id is not None:
            try:
                project = (
                    query_db.query(HrmProject)
                    .filter(
                        HrmProject.project_id == int(project_id),
                        HrmProject.status == QtrDataStatusEnum.normal.value,
                        HrmProject.del_flag == "0",
                    )
                    .first()
                )
                if project:
                    item["projectCode"] = str(getattr(project, "project_code", "") or "").strip()
            except Exception:
                pass

        module_id = item.get("moduleId") or item.get("module_id")
        if module_id is not None:
            try:
                module = (
                    query_db.query(HrmModule)
                    .filter(
                        HrmModule.module_id == int(module_id),
                        HrmModule.status == QtrDataStatusEnum.normal.value,
                    )
                    .first()
                )
                if module:
                    item["moduleCode"] = str(getattr(module, "module_code", "") or "").strip()
            except Exception:
                pass
        return item

    @classmethod
    def _resolve_ticket_relation_fields(
        cls, query_db: Session, data: dict[str, Any]
    ) -> tuple[bool, str, dict[str, Any]]:
        """
        校验并回填工单关联的测试项目和模块名称。
        :param query_db: 数据库会话
        :param data: 工单字段字典
        :return: 校验结果、提示信息和需回填的字段
        """
        project_id = data.get("project_id")
        module_id = data.get("module_id")
        if not project_id:
            return False, "所属项目不能为空", {}

        project_stmt = select(HrmProject).where(
            HrmProject.project_id == project_id,
            HrmProject.status == QtrDataStatusEnum.normal.value,
            HrmProject.del_flag == "0",
        )
        project = query_db.execute(project_stmt).scalars().first()
        if not project:
            return False, "所属项目不存在或已停用", {}

        relation_fields = {
            "project_id": project.project_id,
            "merchant_name": project.project_name,
            "module_id": None,
            "module_name": str(data.get("module_name") or "").strip(),
        }

        if module_id:
            module_stmt = select(HrmModule).where(
                HrmModule.module_id == module_id,
                HrmModule.status == QtrDataStatusEnum.normal.value,
                HrmModule.project_id == project.project_id,
            )
            module = query_db.execute(module_stmt).scalars().first()
            if not module:
                return False, "所属模块不存在、已停用或不属于当前项目", {}
            relation_fields["module_id"] = module.module_id
            relation_fields["module_name"] = module.module_name

        return True, "", relation_fields

    @classmethod
    def _resolve_transition_assignee_name(
        cls, query_db: Session, target_assignee_id: int | None, target_assignee_name: str | None
    ) -> str:
        """
        补齐流转规则中的默认处理人名称。
        :param query_db: 数据库会话
        :param target_assignee_id: 处理人ID
        :param target_assignee_name: 处理人名称
        :return: 最终名称
        """
        if str(target_assignee_name or "").strip():
            return str(target_assignee_name).strip()
        user = TicketDao.get_user_by_id_sync(query_db, target_assignee_id)
        if not user:
            return ""
        return user.nick_name or user.user_name or ""

    @classmethod
    def _add_message(
        cls,
        query_db: Session,
        *,
        ticket_id: int,
        role: str,
        message_type: str,
        content: str,
        current_user: CurrentUserModel | None = None,
        attachments: Any = None,
        reference_type: str = "",
        reference_id: int | None = None,
        created_by_name: str | None = None,
        create_time: datetime | None = None,
    ) -> TicketMessage:
        """
        写入工单消息流。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :param role: 消息角色
        :param message_type: 消息类型
        :param content: 消息内容
        :param current_user: 当前登录用户
        :param attachments: 附件或引用信息
        :param reference_type: 来源对象类型
        :param reference_id: 来源对象ID
        :param created_by_name: 自定义创建人名称
        :param create_time: 创建时间
        :return: 消息对象
        """
        return TicketCommentCoreService.add_message(
            query_db,
            ticket_id=ticket_id,
            role=str(role or "user").strip() or "user",
            message_type=str(message_type or "comment").strip() or "comment",
            content=content,
            created_by_id=_user_id(current_user) if current_user else None,
            created_by_name=created_by_name if created_by_name is not None else _user_name(current_user),
            attachments=attachments,
            reference_type=reference_type,
            reference_id=reference_id,
            create_time=create_time,
        )

    @classmethod
    def _build_snapshot_payload_from_ticket(
        cls,
        ticket: Ticket,
        *,
        source_type: str = "manual",
        source_id: int | None = None,
        structured_data: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        基于工单当前态构建 ACR 快照数据。
        :param ticket: 工单对象
        :param source_type: 快照来源
        :param source_id: 来源对象ID
        :param structured_data: 结构化扩展数据
        :return: 快照字段
        """
        ai_payload = ticket.ai_analysis if isinstance(ticket.ai_analysis, dict) else {}
        next_steps = ai_payload.get("next_steps") or ai_payload.get("nextSteps") or []
        risk_items = ai_payload.get("risk_items") or ai_payload.get("riskItems") or []
        owner = (
            ai_payload.get("owner")
            or ai_payload.get("suggested_owner")
            or ai_payload.get("suggestedOwner")
            or ticket.current_assignee_name
            or ""
        )
        summary = ai_payload.get("analysis_summary") or ai_payload.get("analysisSummary") or ticket.description or ""
        root_cause = ticket.root_cause or str(ai_payload.get("root_cause") or ai_payload.get("rootCause") or "")
        solution = ticket.solution or str(ai_payload.get("fix_suggestion") or ai_payload.get("fixSuggestion") or "")
        return {
            "summary": str(summary),
            "root_cause": root_cause,
            "solution": solution,
            "prevention": _join_text_lines(next_steps) if isinstance(next_steps, list) else str(next_steps or ""),
            "risk": _join_text_lines(risk_items) if isinstance(risk_items, list) else str(risk_items or ""),
            "owner": str(owner or ""),
            "source_type": source_type,
            "source_id": source_id,
            "structured_data": structured_data or ai_payload or None,
        }

    @classmethod
    async def create_snapshot(
        cls,
        query_db: AsyncSession,
        ticket_id: int,
        snapshot_object: TicketSnapshotModel | None = None,
        current_user: CurrentUserModel | None = None,
        *,
        source_type: str = "manual",
        source_id: int | None = None,
        structured_data: dict[str, Any] | None = None,
    ) -> CrudResponseModel:
        """
        创建工单 ACR 快照，并保持工单当前根因和方案为最新快照。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :param snapshot_object: 快照参数；为空时从工单当前态生成
        :param current_user: 当前登录用户
        :param source_type: 快照来源
        :param source_id: 来源对象ID
        :param structured_data: 结构化快照数据
        :return: 操作结果
        """
        ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在")
        now = datetime.now()
        data = cls._build_snapshot_payload_from_ticket(
            ticket,
            source_type=source_type,
            source_id=source_id,
            structured_data=structured_data,
        )
        if snapshot_object:
            explicit = snapshot_object.model_dump(by_alias=False, exclude_none=True)
            explicit.pop("id", None)
            explicit.pop("ticket_id", None)
            explicit.pop("version", None)
            data.update(explicit)
        next_version = await TicketDao.get_next_snapshot_version(query_db, ticket_id)
        snapshot = await TicketDao.add_snapshot(
            query_db,
            TicketSnapshot(
                ticket_id=ticket_id,
                version=next_version,
                summary=data.get("summary"),
                root_cause=data.get("root_cause"),
                solution=data.get("solution"),
                prevention=data.get("prevention"),
                risk=data.get("risk"),
                owner=data.get("owner") or "",
                source_type=data.get("source_type") or source_type,
                source_id=data.get("source_id") or source_id,
                structured_data=data.get("structured_data"),
                created_by_id=_user_id(current_user) if current_user else None,
                created_by_name=_user_name(current_user) if current_user else "system",
                create_time=now,
            ),
        )
        update_data: dict[str, Any] = {
            "update_by": _user_name(current_user) if current_user else "system",
            "update_time": now,
        }
        if data.get("root_cause"):
            update_data["root_cause"] = data.get("root_cause")
        if data.get("solution"):
            update_data["solution"] = data.get("solution")
        await TicketDao.update_ticket(query_db, ticket_id, update_data)
        await TicketCommentCoreService.add_message_async(
            query_db,
            ticket_id=ticket_id,
            role="system",
            message_type="snapshot",
            content=f"ACR快照 V{snapshot.version} 已生成",
            created_by_id=_user_id(current_user) if current_user else None,
            created_by_name=_user_name(current_user) if current_user else "system",
            reference_type="snapshot",
            reference_id=snapshot.id,
            create_time=now,
        )
        await TicketDao.add_event(
            query_db,
            TicketEvent(
                ticket_id=ticket_id,
                event_type=TicketEventType.RCA.value,
                operator_id=_user_id(current_user) if current_user else None,
                operator_name=_user_name(current_user) if current_user else "system",
                content=f"ACR快照 V{snapshot.version} 已生成",
                event_data={
                    "snapshot_id": snapshot.id,
                    "version": snapshot.version,
                    "source_type": snapshot.source_type,
                },
                create_time=now,
            ),
        )
        return CrudResponseModel(
            is_success=True,
            message="快照生成成功",
            result=CamelCaseUtil.transform_result(snapshot),
        )

    @classmethod
    def create_snapshot_sync(
        cls,
        query_db: Session,
        ticket_id: int,
        snapshot_object: TicketSnapshotModel | None = None,
        current_user: CurrentUserModel | None = None,
        *,
        source_type: str = "manual",
        source_id: int | None = None,
        structured_data: dict[str, Any] | None = None,
    ) -> CrudResponseModel:
        """
        创建工单 ACR 快照（同步链路变体，供未迁移域过渡使用，阶段6删除）。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :param snapshot_object: 快照参数；为空时从工单当前态生成
        :param current_user: 当前登录用户
        :param source_type: 快照来源
        :param source_id: 来源对象ID
        :param structured_data: 结构化快照数据
        :return: 操作结果
        """
        ticket = TicketDao.get_ticket_by_id_sync(query_db, ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在")
        now = datetime.now()
        data = cls._build_snapshot_payload_from_ticket(
            ticket,
            source_type=source_type,
            source_id=source_id,
            structured_data=structured_data,
        )
        if snapshot_object:
            explicit = snapshot_object.model_dump(by_alias=False, exclude_none=True)
            explicit.pop("id", None)
            explicit.pop("ticket_id", None)
            explicit.pop("version", None)
            data.update(explicit)
        snapshot = TicketDao.add_snapshot_sync(
            query_db,
            TicketSnapshot(
                ticket_id=ticket_id,
                version=TicketDao.get_next_snapshot_version_sync(query_db, ticket_id),
                summary=data.get("summary"),
                root_cause=data.get("root_cause"),
                solution=data.get("solution"),
                prevention=data.get("prevention"),
                risk=data.get("risk"),
                owner=data.get("owner") or "",
                source_type=data.get("source_type") or source_type,
                source_id=data.get("source_id") or source_id,
                structured_data=data.get("structured_data"),
                created_by_id=_user_id(current_user) if current_user else None,
                created_by_name=_user_name(current_user) if current_user else "system",
                create_time=now,
            ),
        )
        update_data: dict[str, Any] = {
            "update_by": _user_name(current_user) if current_user else "system",
            "update_time": now,
        }
        if data.get("root_cause"):
            update_data["root_cause"] = data.get("root_cause")
        if data.get("solution"):
            update_data["solution"] = data.get("solution")
        TicketDao.update_ticket_sync(query_db, ticket_id, update_data)
        cls._add_message(
            query_db,
            ticket_id=ticket_id,
            role="system",
            message_type="snapshot",
            content=f"ACR快照 V{snapshot.version} 已生成",
            current_user=current_user,
            reference_type="snapshot",
            reference_id=snapshot.id,
            create_time=now,
        )
        TicketDao.add_event_sync(
            query_db,
            TicketEvent(
                ticket_id=ticket_id,
                event_type=TicketEventType.RCA.value,
                operator_id=_user_id(current_user) if current_user else None,
                operator_name=_user_name(current_user) if current_user else "system",
                content=f"ACR快照 V{snapshot.version} 已生成",
                event_data={
                    "snapshot_id": snapshot.id,
                    "version": snapshot.version,
                    "source_type": snapshot.source_type,
                },
                create_time=now,
            ),
        )
        return CrudResponseModel(
            is_success=True,
            message="快照生成成功",
            result=CamelCaseUtil.transform_result(snapshot),
        )

    @classmethod
    def _append_transition_assignment_and_notification(
        cls,
        query_db: Session,
        *,
        ticket: Ticket,
        ticket_id: int,
        transition: WorkflowTransition,
        target_status: str,
        current_user: CurrentUserModel,
        now: datetime,
        update_data: dict[str, Any],
    ) -> dict[str, Any]:
        """
        根据流转规则自动指派处理人，并写入通知占位事件。
        :param query_db: 数据库会话
        :param ticket: 当前工单对象
        :param ticket_id: 工单ID
        :param transition: 命中的流转规则
        :param target_status: 目标状态编码
        :param current_user: 当前登录用户
        :param now: 当前时间
        :param update_data: 工单待更新字段
        :return: 流转扩展结果
        """
        transition_extension = _parse_transition_extension(transition.allowed_roles)
        target_assignee_id = transition_extension.get("target_assignee_id")
        target_assignee_name = cls._resolve_transition_assignee_name(
            query_db,
            target_assignee_id=target_assignee_id,
            target_assignee_name=transition_extension.get("target_assignee_name"),
        )
        should_auto_assign = bool(target_assignee_id or target_assignee_name)
        assignee_changed = should_auto_assign and (
            int(target_assignee_id or 0) != int(ticket.current_assignee_id or 0)
            or str(target_assignee_name or "").strip() != str(ticket.current_assignee_name or "").strip()
        )

        if assignee_changed:
            assign_reason = f"状态流转到 {target_status} 后自动切换处理人"
            TicketDao.add_assign_history_sync(
                query_db,
                TicketAssignHistory(
                    ticket_id=ticket_id,
                    from_user_id=ticket.current_assignee_id,
                    from_user_name=ticket.current_assignee_name,
                    to_user_id=target_assignee_id,
                    to_user_name=target_assignee_name,
                    assigned_by=_user_id(current_user),
                    assigned_by_name=_user_name(current_user),
                    reason=assign_reason,
                    assigned_at=now,
                ),
            )
            update_data["current_assignee_id"] = target_assignee_id
            update_data["current_assignee_name"] = target_assignee_name
            # 流转自动指派同样接管人员所有权（2026-12-18 口径）：清规则留痕并重建身份
            # 快照，防止人员规则把流转指派值覆写回规则人
            transition_extra = dict(ticket.extra_data or {}) if isinstance(ticket.extra_data, dict) else {}
            transition_email = ""
            if target_assignee_id:
                transition_user = TicketDao.get_user_by_id_sync(query_db, target_assignee_id)
                transition_email = str(getattr(transition_user, "email", "") or "").strip() if transition_user else ""
            _rebuild_manual_identity(
                transition_extra, "currentAssignee", target_assignee_id, target_assignee_name, transition_email
            )
            transition_extra.pop("assignment_rule_mark", None)
            update_data["extra_data"] = transition_extra or None
            if not ticket.first_response_at:
                update_data["first_response_at"] = now
            TicketDao.add_event_sync(
                query_db,
                TicketEvent(
                    ticket_id=ticket_id,
                    event_type=TicketEventType.ASSIGNED.value,
                    operator_id=_user_id(current_user),
                    operator_name=_user_name(current_user),
                    content=assign_reason,
                    event_data={
                        "from_user_id": ticket.current_assignee_id,
                        "from_user_name": ticket.current_assignee_name,
                        "to_user_id": target_assignee_id,
                        "to_user_name": target_assignee_name,
                        "trigger_status": target_status,
                    },
                    create_time=now,
                ),
            )

        if transition_extension.get("notify_enabled") and (target_assignee_id or target_assignee_name):
            TicketDao.add_event_sync(
                query_db,
                TicketEvent(
                    ticket_id=ticket_id,
                    event_type=TicketEventType.NOTIFY_PENDING.value,
                    operator_id=_user_id(current_user),
                    operator_name=_user_name(current_user),
                    content=f"状态流转通知待发送：{target_assignee_name or target_assignee_id}",
                    event_data={
                        "target_status": target_status,
                        "target_user_id": target_assignee_id,
                        "target_user_name": target_assignee_name,
                        "notify_remark": transition_extension.get("notify_remark"),
                        "notify_status": "pending_channel_implementation",
                    },
                    create_time=now,
                ),
            )

        return {
            "target_assignee_id": target_assignee_id,
            "target_assignee_name": target_assignee_name,
            "notify_enabled": bool(transition_extension.get("notify_enabled")),
            "notify_remark": transition_extension.get("notify_remark") or "",
            "allowed_roles": transition_extension.get("allowed_roles") or [],
        }

    @classmethod
    def create_ticket(
        cls, query_db: Session, ticket_object: TicketCreateModel, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        创建工单并写入初始状态历史和创建事件。
        :param query_db: 数据库会话
        :param ticket_object: 新增工单参数
        :param current_user: 当前登录用户
        :return: 操作结果
        """
        try:
            now = datetime.now()
            data = _dump_model(ticket_object)
            data.pop("ticket_id", None)
            data.pop("project_name", None)
            auto_translate = _extract_ticket_manual_automation_config(data)
            need_log_pull, log_pull_config = _extract_ticket_automation_config(data)
            original_description = str(data.get("description") or "").strip()
            detected_version_key = cls._extract_version_key_from_text(
                "\n".join([str(data.get("title") or "").strip(), original_description]).strip()
            )
            extra_data = data.get("extra_data") if isinstance(data.get("extra_data"), dict) else {}
            manual_automation = (
                dict(extra_data.get("manual_automation") or {})
                if isinstance(extra_data.get("manual_automation"), dict)
                else {}
            )
            manual_automation["auto_translate"] = auto_translate
            extra_data["manual_automation"] = manual_automation
            if log_pull_config:
                extra_data["ticket_automation"] = {
                    "need_log_pull": need_log_pull or bool(log_pull_config),
                    "log_pull_config": log_pull_config,
                }
            if auto_translate:
                translated_description, translation_meta = TicketLightAiService.translate_ticket_description(
                    query_db,
                    title=str(data.get("title") or "").strip(),
                    content=original_description,
                    source_type="ticket",
                    source_id=None,
                    source_ref=str(data.get("ticket_no") or "").strip() or None,
                    current_user_name=_user_name(current_user),
                )
                if translation_meta.get("skipped"):
                    data["description"] = original_description
                elif str(translation_meta.get("translated_text") or "").strip():
                    # 口径约定（2026-10-03 起）：description 只存原始内容，
                    # 译文仅写入 extra_data.ai_translation，不再拼接进 description。
                    # source_hash 是后处理链路"已有成功翻译则跳过"查重的唯一依据。
                    extra_data["ai_translation"] = str(translation_meta.get("translated_text") or "").strip()
                    extra_data["ai_translation_source_hash"] = _text_sha256(original_description)
                    if translation_meta.get("provider_code"):
                        extra_data["ai_translation_provider_code"] = translation_meta.get("provider_code")
                    if translation_meta.get("prompt_code"):
                        extra_data["ai_translation_prompt_code"] = translation_meta.get("prompt_code")
            data["extra_data"] = extra_data or None
            data.pop("auto_translate", None)
            is_valid, message, relation_fields = cls._resolve_ticket_relation_fields(query_db, data)
            if not is_valid:
                return CrudResponseModel(is_success=False, message=message)
            if not str(data.get("ticket_no") or "").strip():
                return CrudResponseModel(is_success=False, message="工单号不能为空")
            if TicketDao.get_ticket_by_no_sync(query_db, str(data["ticket_no"]).strip()):
                return CrudResponseModel(is_success=False, message="工单号已存在")
            if need_log_pull or log_pull_config:
                if not log_pull_config:
                    return CrudResponseModel(is_success=False, message="启用日志拉取时需要填写日志拉取信息")
                TicketLogPullCreateModel.model_validate(log_pull_config)
            data.update(relation_fields)
            data["ticket_no"] = str(data.get("ticket_no") or "").strip()
            if data.get("problem_pattern_verified") is True:
                data["problem_pattern_source"] = data.get("problem_pattern_source") or "manual"
                data["problem_pattern_verified_by"] = _user_name(current_user)
                data["problem_pattern_verified_at"] = now
            data["status"] = data.get("status") or TicketStatus.PENDING.value
            data["reporter_id"] = data.get("reporter_id") or _user_id(current_user)
            data["reporter_name"] = data.get("reporter_name") or _user_name(current_user)
            data["create_by"] = _user_name(current_user)
            data["update_by"] = _user_name(current_user)
            data["create_time"] = now
            data["update_time"] = now
            TicketProcessingMetricService.apply_create_fields(data, now=now)
            ticket = Ticket(**data)
            TicketVersionService.validate_ticket_version_ids_sync(query_db, ticket)
            ticket = TicketDao.add_ticket_sync(query_db, ticket)
            if not ticket.affected_version_id and detected_version_key:
                TicketVersionService.assign_detected_ticket_version_sync(
                    query_db,
                    ticket,
                    version_type="affected",
                    version_key=detected_version_key,
                    source="manual",
                )
            TicketDao.add_status_history_sync(
                query_db,
                TicketStatusHistory(
                    ticket_id=ticket.ticket_id,
                    from_status=None,
                    to_status=ticket.status,
                    operator_id=_user_id(current_user),
                    operator_name=_user_name(current_user),
                    started_at=now,
                    comment="工单创建",
                ),
            )
            TicketDao.add_event_sync(
                query_db,
                TicketEvent(
                    ticket_id=ticket.ticket_id,
                    event_type=TicketEventType.TICKET_CREATED.value,
                    operator_id=_user_id(current_user),
                    operator_name=_user_name(current_user),
                    content="工单创建",
                    event_data={
                        "ticket_no": ticket.ticket_no,
                        "status": ticket.status,
                        "need_log_pull": bool(need_log_pull or log_pull_config),
                    },
                    create_time=now,
                ),
            )
            cls._add_message(
                query_db,
                ticket_id=ticket.ticket_id,
                role="user",
                message_type="ticket_created",
                content=f"{ticket.title}\n\n{ticket.description or ''}".strip(),
                current_user=current_user,
                reference_type="ticket",
                reference_id=ticket.ticket_id,
                create_time=now,
            )
            query_db.commit()
            # 统一提取/翻译/同步后自动化/向量刷新/发布收敛交由手动创建后处理编排，
            # 按场景开关与表单 automation 参数决定执行；此处不再内联执行 AI 分类。
            try:
                dispatch_result = TicketManualCreatePostProcessService.dispatch_manual_create_post_process(
                    query_db,
                    ticket,
                    log_pull_config=log_pull_config,
                    auto_translate=auto_translate,
                    need_log_pull=bool(need_log_pull),
                    current_user=current_user,
                )
                TicketManualCreatePostProcessService.log_dispatch_summary(ticket, dispatch_result)
            except Exception as exc:
                logger.warning(f"工单[{ticket.ticket_id}]手动创建后处理分发失败: {exc}")
            result = CamelCaseUtil.transform_result(ticket)
            cls._decorate_ticket_item(result)
            TicketVersionService.attach_ticket_version_labels_sync(query_db, [result])
            return CrudResponseModel(is_success=True, message="新增成功", result=result)
        except Exception:
            query_db.rollback()
            raise

    @classmethod
    async def get_ticket_list_services(cls, query_db: AsyncSession, query: TicketQueryModel):
        """
        获取工单列表。
        :param query_db: 数据库会话
        :param query: 查询参数
        :return: 分页结果或列表
        """
        query = await cls._build_ticket_list_filter_query(query_db, query)
        result = await TicketDao.get_ticket_list(query_db, query)
        if query.is_page:
            rows = result.rows or []
            ticket_ids = [item.get("ticketId") for item in rows if isinstance(item, dict) and item.get("ticketId")]
            summary_map = await TicketLogPullService.get_latest_summary_map(query_db, ticket_ids)
            ai_summary_map = await TicketAiAnalysisService.get_latest_summary_map(query_db, ticket_ids)
            for item in rows:
                if isinstance(item, dict):
                    cls._decorate_ticket_item(item)
                    item["latestLogPull"] = summary_map.get(item.get("ticketId"))
                    item["latestAiAnalysis"] = ai_summary_map.get(item.get("ticketId"))
            await TicketVersionService.attach_ticket_version_labels(query_db, rows)
            await cls._attach_issue_summary(query_db, rows)
            return result
        ticket_ids = [item.get("ticketId") for item in result if isinstance(item, dict) and item.get("ticketId")]
        summary_map = await TicketLogPullService.get_latest_summary_map(query_db, ticket_ids)
        ai_summary_map = await TicketAiAnalysisService.get_latest_summary_map(query_db, ticket_ids)
        for item in result:
            if isinstance(item, dict):
                cls._decorate_ticket_item(item)
                item["latestLogPull"] = summary_map.get(item.get("ticketId"))
                item["latestAiAnalysis"] = ai_summary_map.get(item.get("ticketId"))
        await TicketVersionService.attach_ticket_version_labels(query_db, result)
        await cls._attach_issue_summary(query_db, result)
        return result

    @classmethod
    async def get_ticket_detail_services(cls, query_db: AsyncSession, ticket_id: int) -> dict | None:
        """
        获取工单详情。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :return: 工单详情
        """
        ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
        if not ticket:
            return None
        result = CamelCaseUtil.transform_result(ticket)
        cls._decorate_ticket_item(result)
        await TicketVersionService.attach_ticket_version_labels(query_db, [result])
        await cls._attach_issue_summary(query_db, [result])
        await cls._attach_relation_codes(query_db, result)
        result["latestLogPull"] = await TicketLogPullService.get_latest_summary(query_db, ticket_id)
        result["latestAiAnalysis"] = await TicketAiAnalysisService.get_latest_summary(query_db, ticket_id)
        result["aiPromptLayers"] = await TicketPromptService.resolve_prompt_layers(query_db, ticket)
        # 发起AI分析弹窗默认值注入（不落库，仅详情响应）：全局 logPullDefaults.aiMcpEnabled
        # 是手动弹窗 MCP 开关的唯一事实源——工单 extraData.ticket_automation 只存拉取提示
        # 参数不含该键，前端读不到会导致默认恒为关。只注 MCP 开关：aiAgentCode/aiProviderCode
        # 是全局环境值（可能指向特定环境的 Agent），不随详情注入避免误导默认选择。
        try:
            sync_config = await TicketSyncConfigService.load_sync_config(query_db)
            result["ticketAutomationDefaults"] = TicketReadService._build_automation_defaults(
                sync_config.get("logPullDefaults")
            )
        except Exception as automation_exc:
            logger.warning(f"工单详情注入自动化默认值失败（跳过）: {automation_exc}")
            result["ticketAutomationDefaults"] = {"aiMcpEnabled": False}
        return result

    @classmethod
    def get_ticket_detail_services_sync(cls, query_db: Session, ticket_id: int) -> dict | None:
        """
        获取工单详情（同步链路变体，供未迁移的同步域如外部工单同步使用）。

        流程与异步主方法逐行对齐；协同消息、快照和相似推荐 bundle 未包含，
        与异步主方法保持一致（该部分由详情接口另行经线程池组装）。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :return: 工单详情
        """
        ticket = TicketDao.get_ticket_by_id_sync(query_db, ticket_id)
        if not ticket:
            return None
        result = CamelCaseUtil.transform_result(ticket)
        cls._decorate_ticket_item(result)
        TicketVersionService.attach_ticket_version_labels_sync(query_db, [result])
        cls._attach_issue_summary_sync(query_db, [result])
        cls._attach_relation_codes(query_db, result)
        result["latestLogPull"] = TicketLogPullService.get_latest_summary_sync(query_db, ticket_id)
        result["latestAiAnalysis"] = TicketAiAnalysisService.get_latest_summary_sync(query_db, ticket_id)
        result["aiPromptLayers"] = TicketPromptService.resolve_prompt_layers_sync(query_db, ticket)
        # 同步变体：与异步主方法同口径注入自动化默认值（仅 aiMcpEnabled，不落库）
        try:
            sync_config = TicketSyncConfigService.load_sync_config_sync(query_db)
            result["ticketAutomationDefaults"] = TicketReadService._build_automation_defaults(
                sync_config.get("logPullDefaults")
            )
        except Exception as automation_exc:
            logger.warning(f"工单详情注入自动化默认值失败（跳过）: {automation_exc}")
            result["ticketAutomationDefaults"] = {"aiMcpEnabled": False}
        return result

    @classmethod
    def update_ticket(
        cls, query_db: Session, ticket_object: TicketUpdateModel, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        更新工单基础信息并写入更新事件。
        :param query_db: 数据库会话
        :param ticket_object: 工单编辑参数
        :param current_user: 当前登录用户
        :return: 操作结果
        """
        ticket = TicketDao.get_ticket_by_id_sync(query_db, ticket_object.ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在")
        try:
            # 编辑使用字段存在性语义：未传保留原值，显式 null 允许清空；不改变新增等路径的 dump。
            data = _dump_ticket_update_fields(ticket_object)
            _normalize_ticket_update_assignee_pairs(query_db, data)
            data.pop("ticket_id", None)
            data.pop("project_code", None)
            data.pop("project_name", None)
            data.pop("module_code", None)
            data.pop("issue_no", None)
            data.pop("issue_title", None)
            auto_translate_requested = "auto_translate" in data
            log_pull_config_requested = "need_log_pull" in data or "log_pull_config" in data
            auto_translate = _extract_ticket_manual_automation_config(data) if auto_translate_requested else False
            need_log_pull, log_pull_config = (
                _extract_ticket_automation_config(data) if log_pull_config_requested else (False, None)
            )
            original_description = str(data.get("description") or ticket.description or "").strip()
            detected_version_key = cls._extract_version_key_from_text(
                "\n".join([str(data.get("title") or ticket.title or "").strip(), original_description]).strip()
            )
            extra_data = dict(ticket.extra_data or {}) if isinstance(ticket.extra_data, dict) else {}
            form_extra_data = data.get("extra_data") if isinstance(data.get("extra_data"), dict) else {}
            extra_data.update(form_extra_data)
            # 人员所有权接管（2026-12-18 口径）：编辑实际变更了人员槽位 → 清规则留痕并
            # 重建身份快照，此后同步人员规则不再覆写该单人员
            person_ownership_changed = _apply_manual_person_ownership(ticket, data, query_db, extra_data)
            manual_automation = (
                dict(extra_data.get("manual_automation") or {})
                if isinstance(extra_data.get("manual_automation"), dict)
                else {}
            )
            if auto_translate_requested:
                manual_automation["auto_translate"] = auto_translate
                extra_data["manual_automation"] = manual_automation
            if log_pull_config:
                extra_data["ticket_automation"] = {
                    "need_log_pull": need_log_pull or bool(log_pull_config),
                    "log_pull_config": log_pull_config,
                }
            elif log_pull_config_requested and "ticket_automation" in extra_data and not need_log_pull:
                extra_data.pop("ticket_automation", None)
            if auto_translate:
                translated_description, translation_meta = TicketLightAiService.translate_ticket_description(
                    query_db,
                    title=str(data.get("title") or ticket.title or "").strip(),
                    content=original_description,
                    source_type="ticket",
                    source_id=ticket.ticket_id,
                    source_ref=ticket.ticket_no,
                    current_user_name=_user_name(current_user),
                )
                if translation_meta.get("skipped"):
                    data["description"] = original_description
                elif str(translation_meta.get("translated_text") or "").strip():
                    # 口径约定（2026-10-03 起）：description 只存原始内容，
                    # 译文仅写入 extra_data.ai_translation，不再拼接进 description。
                    # source_hash 是后处理链路"已有成功翻译则跳过"查重的唯一依据。
                    extra_data["ai_translation"] = str(translation_meta.get("translated_text") or "").strip()
                    extra_data["ai_translation_source_hash"] = _text_sha256(original_description)
                    if translation_meta.get("provider_code"):
                        extra_data["ai_translation_provider_code"] = translation_meta.get("provider_code")
                    if translation_meta.get("prompt_code"):
                        extra_data["ai_translation_prompt_code"] = translation_meta.get("prompt_code")
            extra_data_write_needed = (
                "extra_data" in data
                or auto_translate_requested
                or log_pull_config_requested
                or person_ownership_changed
            )
            if extra_data_write_needed:
                data["extra_data"] = extra_data or None
            data.pop("auto_translate", None)
            relation_fields = {}
            if any(key in data for key in ("project_id", "module_id", "module_name")):
                # 仅校验本次实际编辑的关联字段；未传部分用现值组合，不制造空模块覆盖。
                relation_input = {
                    "project_id": ticket.project_id,
                    "module_id": ticket.module_id,
                    "module_name": ticket.module_name,
                    **data,
                }
                is_valid, message, relation_fields = cls._resolve_ticket_relation_fields(query_db, relation_input)
                if not is_valid:
                    return CrudResponseModel(is_success=False, message=message)
            ticket_no = str(data.get("ticket_no") or ticket.ticket_no or "").strip()
            if not ticket_no:
                return CrudResponseModel(is_success=False, message="工单号不能为空")
            existing = TicketDao.get_ticket_by_no_sync(query_db, ticket_no)
            if existing and existing.ticket_id != ticket.ticket_id:
                return CrudResponseModel(is_success=False, message="工单号已存在")
            data.update(relation_fields)
            data["update_by"] = _user_name(current_user)
            data["update_time"] = datetime.now()
            if (
                "issue_type_id" in data
                and str(data.get("issue_type_id") or "").strip() != str(ticket.issue_type_id or "").strip()
            ) or (
                "issue_type_name" in data
                and str(data.get("issue_type_name") or "").strip() != str(ticket.issue_type_name or "").strip()
            ):
                data["classification_source"] = "manual"
                data["classification_rule_id"] = ""
                data["classification_updated_at"] = data["update_time"]
            TicketProcessingMetricService.apply_update_version_fields(ticket, data)
            if data.get("problem_pattern_verified") is True:
                data["problem_pattern_source"] = data.get("problem_pattern_source") or "manual"
                data["problem_pattern_verified_by"] = _user_name(current_user)
                data["problem_pattern_verified_at"] = data["update_time"]
            data["ticket_no"] = ticket_no
            TicketDao.update_ticket_sync(query_db, ticket.ticket_id, data)
            refreshed_ticket = TicketDao.get_ticket_by_id_sync(query_db, ticket.ticket_id) or ticket
            TicketVersionService.validate_ticket_version_ids_sync(query_db, refreshed_ticket)
            if not refreshed_ticket.affected_version_id and detected_version_key:
                TicketVersionService.assign_detected_ticket_version_sync(
                    query_db,
                    refreshed_ticket,
                    version_type="affected",
                    version_key=detected_version_key,
                    source="manual",
                )
            TicketDao.add_event_sync(
                query_db,
                TicketEvent(
                    ticket_id=ticket.ticket_id,
                    event_type=TicketEventType.TICKET_UPDATED.value,
                    operator_id=_user_id(current_user),
                    operator_name=_user_name(current_user),
                    content="工单基础信息更新",
                    event_data=data,
                ),
            )
            query_db.commit()
            # 向量刷新移出保存事务：原先内联同步调用外部 Embedding 会拖慢保存接口。
            # 提交后按 manualUpdate 场景投递后台刷新（独立会话、哈希幂等，内容未变零外部调用）。
            TicketVectorRefreshService.submit_ticket_vector_refresh(
                ticket.ticket_id, scene="manualUpdate", source="manual_update"
            )
            return CrudResponseModel(is_success=True, message="更新成功")
        except Exception:
            query_db.rollback()
            raise

    @classmethod
    async def translate_ticket_description_services(
        cls, query_db: AsyncSession, ticket_id: int, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        手动翻译工单描述，并将原文与译文分别保存到扩展字段。

        实现说明：轻量 AI 翻译链路已异步化（translate_ticket_description_async），
        本接口直 await 完成读取工单、翻译、保存和事件的整段事务，不再线程池桥接，
        LLM 调用期间不占用请求会话以外的线程资源。
        :param query_db: 异步数据库会话
        :param ticket_id: 工单ID
        :param current_user: 当前登录用户
        :return: 翻译结果和刷新后的工单详情
        """
        ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在")
        # description 已收敛为纯原文，直接取字段；兼容函数保留一版待迁移确认后删除
        original_description = _resolve_ticket_original_description(ticket)
        if not original_description:
            return CrudResponseModel(is_success=False, message="当前工单描述为空，无法翻译")
        try:
            translated_text, translation_meta = await TicketLightAiService.translate_ticket_description_async(
                query_db,
                title=str(ticket.title or "").strip(),
                content=original_description,
                source_type="ticket_manual_translate",
                source_id=ticket.ticket_id,
                source_ref=ticket.ticket_no,
                current_user_name=_user_name(current_user),
            )
            translated_text = str(translation_meta.get("translated_text") or "").strip()
            if not translated_text:
                message = str(translation_meta.get("error") or "").strip()
                missing_translate_config = (
                    translation_meta.get("skipped")
                    or not translation_meta.get("provider_code")
                    or not translation_meta.get("prompt_code")
                )
                if missing_translate_config:
                    message = "未获取到自动翻译配置或翻译总开关未开启，请先配置翻译 Provider、提示词并开启翻译"
                return CrudResponseModel(is_success=False, message=message or "翻译未生成有效内容")
            extra_data = dict(ticket.extra_data or {}) if isinstance(ticket.extra_data, dict) else {}
            extra_data["ai_translation"] = translated_text
            extra_data["ai_translation_source_hash"] = _text_sha256(original_description)
            if translation_meta.get("provider_code"):
                extra_data["ai_translation_provider_code"] = translation_meta.get("provider_code")
            if translation_meta.get("prompt_code"):
                extra_data["ai_translation_prompt_code"] = translation_meta.get("prompt_code")
            # 口径约定（2026-10-03 起）：description 只存原始内容，译文独立存放；
            # 双语索引文本由向量化链路按 extra_data 自建，这里不再回写 description。
            await TicketDao.update_ticket(
                query_db,
                ticket.ticket_id,
                {
                    "extra_data": extra_data,
                    "update_by": _user_name(current_user),
                    "update_time": datetime.now(),
                },
            )
            await TicketDao.add_event(
                query_db,
                TicketEvent(
                    ticket_id=ticket.ticket_id,
                    event_type=TicketEventType.TICKET_UPDATED.value,
                    operator_id=_user_id(current_user),
                    operator_name=_user_name(current_user),
                    content="手动翻译工单描述",
                    event_data={
                        "provider_code": translation_meta.get("provider_code") or "",
                        "prompt_code": translation_meta.get("prompt_code") or "",
                    },
                ),
            )
            await query_db.commit()
            # 译文参与向量文本（双语索引拼接 ai_translation），翻译提交后刷新 symptom 向量，
            # 避免向量哈希过期导致相似工单不可用；翻译接口本身是慢接口，内联 await 刷新可接受。
            await TicketVectorRefreshService.refresh_ticket_vector_async(
                query_db, ticket.ticket_id, source="manual_translation"
            )
            detail = await cls.get_ticket_detail_services(query_db, ticket.ticket_id)
            return CrudResponseModel(is_success=True, message="翻译成功", result=detail)
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def delete_ticket(
        cls, query_db: AsyncSession, ticket_id: int, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        软删除工单并写入删除事件。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :param current_user: 当前登录用户
        :return: 操作结果
        """
        ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在")
        try:
            now = datetime.now()
            await TicketDao.delete_ticket(
                query_db,
                ticket_id,
                {"del_flag": "2", "update_by": _user_name(current_user), "update_time": now},
            )
            # 联动清理向量残留：本地向量记录行随主事务提交；Qdrant 点在事务
            # 提交后单独删除，删除失败不影响工单删除结果，由兜底重建任务的
            # 孤儿清扫二次收敛。
            deleted_embedding_rows = await TicketDao.delete_embedding_records_by_object_id(query_db, ticket_id)
            await TicketDao.add_event(
                query_db,
                TicketEvent(
                    ticket_id=ticket_id,
                    event_type=TicketEventType.TICKET_UPDATED.value,
                    operator_id=_user_id(current_user),
                    operator_name=_user_name(current_user),
                    content="工单删除",
                    event_data={"del_flag": "2", "embeddingRowsDeleted": deleted_embedding_rows},
                    create_time=now,
                ),
            )
            await query_db.commit()
        except Exception:
            await query_db.rollback()
            raise
        try:
            similarity_config = await TicketEmbeddingService.get_similarity_config_async(query_db)
            if similarity_config.get("enabled", True) and similarity_config.get("provider") == "qdrant":
                await TicketEmbeddingService.delete_ticket_from_qdrant_async(similarity_config, ticket_id)
        except Exception as exc:
            # 向量点删除失败只告警不回滚工单删除：孤儿点由兜底清扫任务兜底。
            logger.warning(f"工单删除后Qdrant向量点清理失败，等待孤儿清扫兜底: ticket_id={ticket_id}, error={exc}")
        return CrudResponseModel(is_success=True, message="删除成功")

    @classmethod
    async def assign_ticket(
        cls, query_db: AsyncSession, ticket_id: int, assign_object: TicketAssignModel, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        指派工单处理人并记录指派历史和事件。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :param assign_object: 指派参数
        :param current_user: 当前登录用户
        :return: 操作结果
        """
        ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在")
        try:
            now = datetime.now()
            await TicketDao.add_assign_history(
                query_db,
                TicketAssignHistory(
                    ticket_id=ticket_id,
                    from_user_id=ticket.current_assignee_id,
                    from_user_name=ticket.current_assignee_name,
                    to_user_id=assign_object.to_user_id,
                    to_user_name=assign_object.to_user_name,
                    assigned_by=_user_id(current_user),
                    assigned_by_name=_user_name(current_user),
                    reason=assign_object.reason,
                    assigned_at=now,
                ),
            )
            update_data = {
                "current_assignee_id": assign_object.to_user_id,
                "current_assignee_name": assign_object.to_user_name or "",
                "update_by": _user_name(current_user),
                "update_time": now,
            }
            # 人工指派接管人员所有权（2026-12-18 口径）：清规则留痕并重建身份快照，
            # 此后同步人员规则不覆写指派值
            extra_data = dict(ticket.extra_data or {}) if isinstance(ticket.extra_data, dict) else {}
            assignee_email = ""
            if assign_object.to_user_id:
                assignee_user = await TicketDao.get_user_by_id(query_db, assign_object.to_user_id)
                assignee_email = str(getattr(assignee_user, "email", "") or "").strip() if assignee_user else ""
            _rebuild_manual_identity(
                extra_data, "currentAssignee", assign_object.to_user_id, assign_object.to_user_name, assignee_email
            )
            extra_data.pop("assignment_rule_mark", None)
            update_data["extra_data"] = extra_data or None
            if not ticket.started_at:
                update_data["started_at"] = now
            if not ticket.first_response_at:
                update_data["first_response_at"] = now
            await TicketDao.update_ticket(query_db, ticket_id, update_data)
            await TicketDao.add_event(
                query_db,
                TicketEvent(
                    ticket_id=ticket_id,
                    event_type=TicketEventType.ASSIGNED.value,
                    operator_id=_user_id(current_user),
                    operator_name=_user_name(current_user),
                    content=assign_object.reason or "工单指派",
                    event_data={
                        "from_user_id": ticket.current_assignee_id,
                        "from_user_name": ticket.current_assignee_name,
                        "to_user_id": assign_object.to_user_id,
                        "to_user_name": assign_object.to_user_name,
                    },
                    create_time=now,
                ),
            )
            await query_db.commit()
            return CrudResponseModel(is_success=True, message="指派成功")
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    def change_ticket_status(
        cls, query_db: Session, ticket_id: int, status_object: TicketStatusChangeModel, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        按状态机流转工单状态，记录状态历史、事件和归档字段。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :param status_object: 状态流转参数
        :param current_user: 当前登录用户
        :return: 操作结果
        """
        ticket = TicketDao.get_ticket_by_id_sync(query_db, ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在")
        if ticket.status == status_object.to_status:
            # 目标状态与当前状态一致时不再整体拒绝：表单中的非状态字段（根因、解决方案、
            # 关闭结果等）仍需支持单独保存，只有全部字段都无实际变化才返回失败。
            return cls._save_status_unchanged_fields(query_db, ticket, ticket_id, status_object, current_user)

        transition = TicketDao.get_transition_sync(query_db, ticket.status, status_object.to_status)
        if not transition:
            message = f"不允许从 {ticket.status} 流转到 {status_object.to_status}"
            return CrudResponseModel(is_success=False, message=message)
        if transition.need_comment and not status_object.comment:
            return CrudResponseModel(is_success=False, message="该状态流转必须填写说明")
        if transition.need_resolution and not (status_object.solution or ticket.solution):
            return CrudResponseModel(is_success=False, message="该状态流转必须填写解决方案")

        try:
            now = datetime.now()
            TicketDao.close_open_status_history_sync(query_db, ticket_id, now)
            TicketDao.add_status_history_sync(
                query_db,
                TicketStatusHistory(
                    ticket_id=ticket_id,
                    from_status=ticket.status,
                    to_status=status_object.to_status,
                    operator_id=_user_id(current_user),
                    operator_name=_user_name(current_user),
                    started_at=now,
                    comment=status_object.comment,
                ),
            )
            update_data: dict[str, Any] = {
                "status": status_object.to_status,
                "update_by": _user_name(current_user),
                "update_time": now,
            }
            if status_object.root_cause is not None:
                update_data["root_cause"] = status_object.root_cause
            if status_object.solution is not None:
                update_data["solution"] = status_object.solution
            if status_object.is_problem is not None:
                update_data["is_problem"] = status_object.is_problem
            if status_object.root_cause_type is not None:
                update_data["root_cause_type"] = status_object.root_cause_type
            if status_object.solution_type is not None:
                update_data["solution_type"] = status_object.solution_type
            if status_object.resolution_code is not None:
                update_data["resolution_code"] = status_object.resolution_code
            if status_object.resolution_name is not None:
                update_data["resolution_name"] = status_object.resolution_name
            if status_object.problem_pattern_code is not None:
                update_data["problem_pattern_code"] = status_object.problem_pattern_code
                update_data["problem_pattern_source"] = "manual"
            if status_object.problem_pattern_name is not None:
                update_data["problem_pattern_name"] = status_object.problem_pattern_name
            if status_object.problem_pattern_verified is not None:
                update_data["problem_pattern_verified"] = status_object.problem_pattern_verified
                if status_object.problem_pattern_verified:
                    update_data["problem_pattern_verified_by"] = _user_name(current_user)
                    update_data["problem_pattern_verified_at"] = now
            if status_object.planned_fix_version_id is not None:
                update_data["planned_fix_version_id"] = status_object.planned_fix_version_id
            if status_object.fixed_version_id is not None:
                update_data["fixed_version_id"] = status_object.fixed_version_id
            if status_object.released_version_id is not None:
                update_data["released_version_id"] = status_object.released_version_id
            if not ticket.started_at and status_object.to_status == TicketStatus.PROCESSING.value:
                update_data["started_at"] = now
            TicketProcessingMetricService.apply_status_time_fields(
                ticket=ticket,
                from_status=ticket.status,
                to_status=status_object.to_status,
                update_data=update_data,
                now=now,
            )
            if _is_end_status(status_object.to_status):
                if not TicketProcessingMetricService.external_resolution_enabled(ticket):
                    update_data["resolved_at"] = ticket.resolved_at or now
                if status_object.to_status == TicketStatus.CLOSED.value:
                    update_data["closed_at"] = now
                start_time = ticket.started_at or ticket.create_time
                update_data["total_process_seconds"] = max(int((now - start_time).total_seconds()), 0)
            transition_extension = cls._append_transition_assignment_and_notification(
                query_db,
                ticket=ticket,
                ticket_id=ticket_id,
                transition=transition,
                target_status=status_object.to_status,
                current_user=current_user,
                now=now,
                update_data=update_data,
            )
            TicketDao.update_ticket_sync(query_db, ticket_id, update_data)
            TicketDao.add_event_sync(
                query_db,
                TicketEvent(
                    ticket_id=ticket_id,
                    event_type=TicketEventType.STATUS_CHANGED.value,
                    operator_id=_user_id(current_user),
                    operator_name=_user_name(current_user),
                    content=status_object.comment,
                    event_data={
                        "from_status": ticket.status,
                        "to_status": status_object.to_status,
                        "is_problem": status_object.is_problem,
                        "root_cause_type": status_object.root_cause_type,
                        "solution_type": status_object.solution_type,
                        "resolution_code": status_object.resolution_code,
                        "resolution_name": status_object.resolution_name,
                        "problem_pattern_code": status_object.problem_pattern_code,
                        "problem_pattern_name": status_object.problem_pattern_name,
                        "problem_pattern_verified": status_object.problem_pattern_verified,
                        "planned_fix_version_id": status_object.planned_fix_version_id,
                        "fixed_version_id": status_object.fixed_version_id,
                        "released_version_id": status_object.released_version_id,
                        "target_assignee_id": transition_extension.get("target_assignee_id"),
                        "target_assignee_name": transition_extension.get("target_assignee_name"),
                        "notify_enabled": transition_extension.get("notify_enabled"),
                        "notify_remark": transition_extension.get("notify_remark"),
                    },
                    create_time=now,
                ),
            )
            if _is_end_status(status_object.to_status):
                cls.create_snapshot_sync(
                    query_db,
                    ticket_id,
                    current_user=current_user,
                    source_type="status",
                    structured_data={
                        "from_status": ticket.status,
                        "to_status": status_object.to_status,
                        "comment": status_object.comment,
                    },
                )
            if status_object.to_status == TicketStatus.CLOSED.value:
                try:
                    cls.create_knowledge_from_ticket(query_db, ticket_id, current_user)
                except Exception as exc:
                    logger.warning(f"工单[{ticket_id}]关闭后自动提炼知识库失败: {exc}")
            query_db.commit()
            try:
                sync_config = TicketSyncConfigService.load_sync_config_sync(query_db)
                TicketLogPullService.cancel_auto_created_active_records_by_ticket_status(
                    query_db,
                    ticket_id=ticket_id,
                    ticket_status=status_object.to_status,
                    operator_name=_user_name(current_user),
                    operator_id=_user_id(current_user),
                    config=sync_config,
                    trigger_source="ticket_status_change",
                )
            except Exception as exc:
                logger.warning(f"工单[{ticket_id}]状态变更后自动停止日志任务失败: {exc}")
            cls._run_status_change_ai_classification(
                query_db,
                ticket_id=ticket_id,
                from_status=str(ticket.status or "").strip(),
                to_status=str(status_object.to_status or "").strip(),
                current_user=current_user,
            )
            cls._run_status_change_ai_summary(
                query_db,
                ticket_id=ticket_id,
                from_status=str(ticket.status or "").strip(),
                to_status=str(status_object.to_status or "").strip(),
                current_user=current_user,
            )
            return CrudResponseModel(is_success=True, message="状态流转成功")
        except Exception:
            query_db.rollback()
            raise

    @classmethod
    def _save_status_unchanged_fields(
        cls,
        query_db: Session,
        ticket,
        ticket_id: int,
        status_object: TicketStatusChangeModel,
        current_user: CurrentUserModel,
    ) -> CrudResponseModel:
        """
        目标状态与当前状态一致时，仅保存表单中的非状态字段。

        实现过程：逐字段比对请求值与库内当前值，值有实际变化的字段才写入 update_data；
        比对后无任何字段变化则返回失败（提示与当前状态一致），有变化则更新工单并写一条
        TICKET_UPDATED 事件留痕，不产生状态历史、不触发流转通知/AI 分类等流转副作用。

        :param query_db: 数据库会话
        :param ticket: 工单 ORM 实体
        :param ticket_id: 工单ID
        :param status_object: 状态流转参数（此时 to_status 与库内一致）
        :param current_user: 当前登录用户
        :return: 操作结果
        """
        update_data: dict[str, Any] = {
            "update_by": _user_name(current_user),
            "update_time": datetime.now(),
        }
        # 字段名 → (请求值, 库内当前值)：有实际变化才落库
        field_diff_map = {
            "root_cause": (status_object.root_cause, ticket.root_cause),
            "solution": (status_object.solution, ticket.solution),
            "is_problem": (status_object.is_problem, ticket.is_problem),
            "root_cause_type": (status_object.root_cause_type, ticket.root_cause_type),
            "solution_type": (status_object.solution_type, ticket.solution_type),
            "resolution_code": (status_object.resolution_code, ticket.resolution_code),
            "resolution_name": (status_object.resolution_name, ticket.resolution_name),
            "problem_pattern_code": (status_object.problem_pattern_code, ticket.problem_pattern_code),
            "problem_pattern_name": (status_object.problem_pattern_name, ticket.problem_pattern_name),
            "problem_pattern_verified": (status_object.problem_pattern_verified, ticket.problem_pattern_verified),
            "planned_fix_version_id": (status_object.planned_fix_version_id, ticket.planned_fix_version_id),
            "fixed_version_id": (status_object.fixed_version_id, ticket.fixed_version_id),
            "released_version_id": (status_object.released_version_id, ticket.released_version_id),
        }
        changed_fields: list[str] = []
        for field_name, (request_value, db_value) in field_diff_map.items():
            if request_value is None or request_value == db_value:
                continue
            update_data[field_name] = request_value
            changed_fields.append(field_name)
        # 细分问题类型人工确认的特殊留痕口径与正常流转保持一致
        if "problem_pattern_verified" in changed_fields and status_object.problem_pattern_verified:
            update_data["problem_pattern_verified_by"] = _user_name(current_user)
            update_data["problem_pattern_verified_at"] = update_data["update_time"]
        if "problem_pattern_code" in changed_fields:
            update_data["problem_pattern_source"] = "manual"
        if not changed_fields:
            return CrudResponseModel(is_success=False, message="目标状态与当前状态一致")
        try:
            TicketDao.update_ticket_sync(query_db, ticket_id, update_data)
            TicketDao.add_event_sync(
                query_db,
                TicketEvent(
                    ticket_id=ticket_id,
                    event_type=TicketEventType.TICKET_UPDATED.value,
                    operator_id=_user_id(current_user),
                    operator_name=_user_name(current_user),
                    content=status_object.comment,
                    event_data={
                        "status_unchanged_save": True,
                        "changed_fields": changed_fields,
                    },
                    create_time=update_data["update_time"],
                ),
            )
            query_db.commit()
            return CrudResponseModel(is_success=True, message="修改成功")
        except Exception:
            query_db.rollback()
            raise

    @classmethod
    def _run_status_change_ai_classification(
        cls,
        query_db: Session,
        *,
        ticket_id: int,
        from_status: str,
        to_status: str,
        current_user: CurrentUserModel,
    ) -> None:
        """
        状态流转完成后按配置触发 AI 分类统计。

        状态流转可能补充根因、解决方案和关闭结果，这些信息会提升分类准确性。该方法只在
        `ticket.sync.automation.aiClassification` 明确开启状态变更触发且目标状态命中配置列表时执行；
        已基于相同标题、描述和评论成功归类过的工单会由分类服务自动跳过，避免重复调用模型。
        :param query_db: 数据库会话。
        :param ticket_id: 工单ID。
        :param from_status: 原状态。
        :param to_status: 目标状态。
        :param current_user: 当前登录用户。
        :return: 无。
        """
        try:
            config = TicketSyncConfigService.load_sync_config_sync(query_db)
            ai_config = config.get("aiClassification") if isinstance(config.get("aiClassification"), dict) else {}
            if not bool(ai_config.get("enabled")) or not bool(ai_config.get("runOnStatusChange")):
                logger.info(
                    f"工单[{ticket_id}]状态变更AI分类跳过: reason=状态变更触发未开启, "
                    f"from_status={from_status or '-'}, to_status={to_status or '-'}"
                )
                return
            trigger_statuses = [
                str(item or "").strip()
                for item in (ai_config.get("statusChangeTriggerStatuses") or [])
                if str(item or "").strip()
            ]
            if not trigger_statuses:
                logger.info(
                    f"工单[{ticket_id}]状态变更AI分类跳过: reason=未配置触发状态, "
                    f"from_status={from_status or '-'}, to_status={to_status or '-'}"
                )
                return
            if str(to_status or "").strip() not in trigger_statuses:
                logger.info(
                    f"工单[{ticket_id}]状态变更AI分类跳过: reason=目标状态未命中配置, "
                    f"from_status={from_status or '-'}, to_status={to_status or '-'}, "
                    f"trigger_statuses={','.join(trigger_statuses)}"
                )
                return
            ticket = TicketDao.get_ticket_by_id_sync(query_db, ticket_id)
            if not ticket:
                logger.info(f"工单[{ticket_id}]状态变更AI分类跳过: reason=工单不存在")
                return
            _, summary = TicketAutoClassificationService.run_auto_ticket_ai_classification(
                query_db,
                ticket=ticket,
                title=str(ticket.title or "").strip(),
                description=str(ticket.description or "").strip(),
                current_user_name=_user_name(current_user),
                source_type="ticket_status_change_auto_category",
                source_ref=f"{ticket.ticket_no}:{from_status}->{to_status}",
                force_reclassify=bool(ai_config.get("statusChangeForceReclassify")),
                enabled_by_scene=True,
            )
            if summary.get("skipped"):
                logger.info(
                    f"工单[{ticket_id}]状态变更AI分类跳过: reason={summary.get('skipReason') or '-'}, "
                    f"from_status={from_status or '-'}, to_status={to_status or '-'}"
                )
            else:
                logger.info(
                    f"工单[{ticket_id}]状态变更AI分类完成: from_status={from_status or '-'}, "
                    f"to_status={to_status or '-'}, category={summary.get('categoryName') or '-'}, "
                    f"issue_type={summary.get('issueTypeName') or '-'}"
                )
        except Exception as exc:
            query_db.rollback()
            logger.warning(
                f"工单[{ticket_id}]状态变更AI分类失败: from_status={from_status or '-'}, "
                f"to_status={to_status or '-'}, error={exc}"
            )

    @classmethod
    def _run_status_change_ai_summary(
        cls,
        query_db: Session,
        *,
        ticket_id: int,
        from_status: str,
        to_status: str,
        current_user: CurrentUserModel,
    ) -> None:
        """
        状态流转完成后按配置触发一句话总结。

        与 AI 分类触发同构：只在 `ticket.sync.automation.statusSummaryConfig`
        开启状态变更触发且目标状态命中配置列表时执行。评论可能在状态变更后
        仍在异步同步中，因此总结按"当前已入库内容"生成，重开再关闭等再次命中
        触发状态时会按重复生成配置重新总结。
        :param query_db: 数据库会话。
        :param ticket_id: 工单ID。
        :param from_status: 原状态。
        :param to_status: 目标状态。
        :param current_user: 当前登录用户。
        :return: 无。
        """
        try:
            TicketStatusSummaryService.run_status_change_summary(
                query_db,
                ticket_id=ticket_id,
                from_status=from_status,
                to_status=to_status,
                current_user=current_user,
            )
        except Exception as exc:
            logger.warning(
                f"工单[{ticket_id}]状态变更AI总结触发失败: from_status={from_status or '-'}, "
                f"to_status={to_status or '-'}, error={exc}"
            )

    @classmethod
    def add_comment(
        cls, query_db: Session, ticket_id: int, comment_object: TicketCommentCreateModel, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        新增工单评论并写入评论事件。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :param comment_object: 评论参数
        :param current_user: 当前登录用户
        :return: 操作结果
        """
        if not TicketDao.get_ticket_by_id_sync(query_db, ticket_id):
            return CrudResponseModel(is_success=False, message="工单不存在")
        try:
            # 图片评论归一化：内部评论带图直接拒绝；image_key 去空去重与数量上限；
            # 由 image_key 派生 media_content 展示结构（与入站 post 评论同构）
            comment_object.attachments = TicketCommentImageService.normalize_comment_attachments(
                attachments=comment_object.attachments,
                is_internal=bool(comment_object.is_internal),
            )
        except ValueError as exc:
            return CrudResponseModel(is_success=False, message=str(exc))
        try:
            # 文件附件归一化：内部评论带文件直接拒绝；file_key 去空去重与数量上限；
            # 由 file_key 追加派生 media_content（与入站 post 评论同构，图片项在前）
            comment_object.attachments = TicketCommentFileService.normalize_comment_attachments(
                attachments=comment_object.attachments,
                is_internal=bool(comment_object.is_internal),
            )
        except ValueError as exc:
            return CrudResponseModel(is_success=False, message=str(exc))
        # @人结构化归一化：封闭集合切分 text/mention 片段并追加尾部 image 片段（纯校验，不抛失败）
        comment_object.attachments = TicketCommentSegmentService.normalize_comment_attachments(
            attachments=comment_object.attachments,
            content=comment_object.content,
        )
        try:
            comment = TicketDao.add_comment_sync(
                query_db,
                TicketComment(
                    ticket_id=ticket_id,
                    user_id=_user_id(current_user),
                    user_name=_user_name(current_user),
                    content=comment_object.content,
                    is_internal=comment_object.is_internal,
                    attachments=comment_object.attachments,
                    source_type="local",
                ),
            )
            cls._add_message(
                query_db,
                ticket_id=ticket_id,
                role="user",
                message_type="comment",
                content=comment_object.content,
                current_user=current_user,
                attachments={
                    "is_internal": comment_object.is_internal,
                    "comment_attachments": comment_object.attachments,
                    "source_type": "local",
                },
                reference_type="comment",
                reference_id=comment.id,
                create_time=comment.create_time,
            )
            TicketDao.add_event_sync(
                query_db,
                TicketEvent(
                    ticket_id=ticket_id,
                    event_type=TicketEventType.COMMENTED.value,
                    operator_id=_user_id(current_user),
                    operator_name=_user_name(current_user),
                    content=comment_object.content,
                    event_data={
                        "comment_id": comment.id,
                        "is_internal": comment_object.is_internal,
                        "source_type": "local",
                    },
                ),
            )
            outbound_summary = {"skipped": True, "reason": "not_attempted"}
            try:
                ticket = TicketDao.get_ticket_by_id_sync(query_db, ticket_id)
                if ticket:
                    outbound_summary = TicketMessageSyncService.sync_local_comment_outbound(
                        query_db,
                        ticket=ticket,
                        content=comment_object.content,
                        user_name=_user_name(current_user),
                        created_at=comment.create_time,
                        attachments=comment_object.attachments,
                        is_internal=bool(comment_object.is_internal),
                        operator_email=str(getattr(current_user.user, "email", "") or ""),
                    )
            except Exception as exc:
                logger.warning(f"工单[{ticket_id}]评论出站同步失败: {exc}")
            query_db.commit()
            return CrudResponseModel(
                is_success=True,
                message="评论成功",
                result={
                    **CamelCaseUtil.transform_result(comment),
                    "outboundSync": outbound_summary,
                },
            )
        except Exception:
            query_db.rollback()
            raise

    @classmethod
    async def list_comment_services(cls, query_db: AsyncSession, ticket_id: int) -> list | None:
        """
        获取工单评论列表。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :return: 评论列表；工单不存在时返回 None
        """
        if not await TicketDao.get_ticket_by_id(query_db, ticket_id):
            return None
        comments = await TicketDao.list_comments(query_db, ticket_id)
        return CamelCaseUtil.transform_result(comments)

    @classmethod
    def upsert_synced_comment(
        cls,
        query_db: Session,
        *,
        ticket_id: int,
        content: str,
        user_name: str,
        source_type: str,
        source_system: str,
        source_record_id: str,
        source_field: str,
        source_segment_key: str,
        source_segment_index: int,
        source_content_hash: str,
        external_created_at: datetime | None = None,
        attachments: dict[str, Any] | list[dict[str, Any]] | None = None,
        is_internal: bool = False,
    ) -> tuple[TicketComment | None, str]:
        """
        按外部分段幂等键新增或更新同步评论，本地评论不会被覆盖。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :param content: 评论内容
        :param user_name: 评论人名称
        :param source_type: 来源类型，如 feishu_bitable
        :param source_system: 来源系统
        :param source_record_id: 来源记录ID
        :param source_field: 来源字段
        :param source_segment_key: 外部分段幂等键
        :param source_segment_index: 外部分段序号
        :param source_content_hash: 外部内容哈希
        :param external_created_at: 外部评论时间
        :param attachments: 评论附件或引用
        :param is_internal: 是否内部评论
        :return: (评论对象, 动作 created/updated/skipped)
        """
        return TicketCommentCoreService.upsert_synced_comment(
            query_db,
            ticket_id=ticket_id,
            content=content,
            user_name=user_name,
            source_type=source_type,
            source_system=source_system,
            source_record_id=source_record_id,
            source_field=source_field,
            source_segment_key=source_segment_key,
            source_segment_index=source_segment_index,
            source_content_hash=source_content_hash,
            external_created_at=external_created_at,
            attachments=attachments,
            is_internal=is_internal,
        )

    @classmethod
    async def add_event(
        cls,
        query_db: AsyncSession,
        ticket_id: int,
        event_object: TicketEventCreateModel,
        current_user: CurrentUserModel,
    ) -> CrudResponseModel:
        """
        新增工单结构化事件，用于排查过程、复现步骤、日志分析、修复和验证记录。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :param event_object: 事件参数
        :param current_user: 当前登录用户
        :return: 操作结果
        """
        ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在")
        try:
            now = datetime.now()
            update_data: dict[str, Any] = {"update_by": _user_name(current_user), "update_time": now}
            TicketProcessingMetricService.apply_event_time_fields(
                ticket=ticket,
                event_type=event_object.event_type,
                content=event_object.content,
                event_data=event_object.event_data,
                update_data=update_data,
                now=now,
            )
            if len(update_data) > 2:
                await TicketDao.update_ticket(query_db, ticket_id, update_data)
            event = await TicketDao.add_event(
                query_db,
                TicketEvent(
                    ticket_id=ticket_id,
                    event_type=event_object.event_type,
                    operator_id=_user_id(current_user),
                    operator_name=_user_name(current_user),
                    content=event_object.content,
                    event_data=event_object.event_data,
                    create_time=now,
                ),
            )
            if event_object.content:
                await TicketCommentCoreService.add_message_async(
                    query_db,
                    ticket_id=ticket_id,
                    role="developer",
                    message_type=str(event_object.event_type or "action").lower(),
                    content=event_object.content,
                    created_by_id=_user_id(current_user),
                    created_by_name=_user_name(current_user),
                    attachments=event_object.event_data,
                    reference_type="event",
                    reference_id=event.id,
                    create_time=event.create_time,
                )
            await query_db.commit()
            return CrudResponseModel(
                is_success=True,
                message="事件记录成功",
                result=CamelCaseUtil.transform_result(event),
            )
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def get_timeline_services(cls, query_db: AsyncSession, ticket_id: int) -> dict | None:
        """
        获取工单完整生命周期时间线。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :return: 时间线数据
        """
        if not await TicketDao.get_ticket_by_id(query_db, ticket_id):
            return None
        timeline = await TicketDao.get_timeline(query_db, ticket_id, include_comments=False)
        return {key: CamelCaseUtil.transform_result(value) for key, value in timeline.items()}

    @classmethod
    def get_ticket_messages_bundle_sync(cls, query_db: Session, ticket_id: int) -> dict:
        """
        组装详情页协同消息和ACR快照（同步域，供详情接口经线程池调用）。

        说明：相似工单推荐已迁移到 /ticket/{id}/similar-tickets 接口（异步链路，
        向量缺失/过期时由该链路补偿刷新）。bundle 不再承载相似工单查询，
        避免保留第二条会触发外部 Embedding 的补偿路径。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :return: bundle 字典；工单不存在时返回空 bundle
        """
        ticket = TicketDao.get_ticket_by_id_sync(query_db, ticket_id)
        if not ticket:
            return {}
        snapshots = TicketDao.list_snapshots_sync(query_db, ticket_id)
        return {
            "messages": CamelCaseUtil.transform_result(TicketDao.list_messages_sync(query_db, ticket_id)),
            "snapshots": CamelCaseUtil.transform_result(snapshots),
            "latestSnapshot": CamelCaseUtil.transform_result(snapshots[0]) if snapshots else None,
        }

    @classmethod
    async def get_messages_services_async(cls, query_db: AsyncSession, ticket_id: int) -> dict | None:
        """
        获取工单协同消息、ACR快照和相似工单推荐（异步主方法）。

        相似工单查询走异步链路：向量缺失/过期时由该链路在异步域内补偿刷新后查询。
        :param query_db: 异步数据库会话
        :param ticket_id: 工单ID
        :return: 消息流、快照、最新快照和相似工单
        """
        ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
        if not ticket:
            return None
        similarity_result = await TicketSimilarityQueryService.search_similar_tickets_by_ticket_async(
            query_db, ticket_id, limit=5
        )
        snapshots = await TicketDao.list_snapshots(query_db, ticket_id)
        return {
            "messages": CamelCaseUtil.transform_result(await TicketDao.list_messages(query_db, ticket_id)),
            "snapshots": CamelCaseUtil.transform_result(snapshots),
            "latestSnapshot": CamelCaseUtil.transform_result(snapshots[0]) if snapshots else None,
            "similarTickets": similarity_result.get("similarTickets") or [],
            "symptomTickets": similarity_result.get("symptomTickets") or [],
            "caseTickets": similarity_result.get("caseTickets") or [],
            "similarEmbeddingStatus": similarity_result.get("similarEmbeddingStatus") or "disabled",
            "similarEmbeddingMessage": similarity_result.get("similarEmbeddingMessage") or "",
        }

    @staticmethod
    def _resolve_follow_up_prompt_template_codes(message_object: TicketMessageCreateModel) -> list[str] | None:
        """
        解析追问链路应使用的提示词模板编码。
        口径约定：前端显式传空数组=明确不追加任何模板；未传（None，含旧客户端）
        默认追加工单分析默认模板，避免追问 prompt 缺少配置的规则说明段
        （INC00002334448 复盘：追问链路漏模板导致模型输出漂移、任务失败）。
        模板已停用时 get_prompt_template_texts_by_codes 自然返回空，不会注入。
        :param message_object: 消息创建模型
        :return: 模板编码列表；空列表=明确不追加
        """
        if message_object.prompt_template_codes is not None:
            return message_object.prompt_template_codes
        return [AiPromptTemplateService.ANALYSIS_DEFAULT_TEMPLATE_CODE]

    @classmethod
    def add_message(
        cls,
        query_db: Session,
        ticket_id: int,
        message_object: TicketMessageCreateModel,
        current_user: CurrentUserModel,
    ) -> CrudResponseModel:
        """
        新增工单协同消息；可选同步提交 AI 追问任务。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :param message_object: 消息内容、角色、类型和 AI 追问参数
        :param current_user: 当前登录用户
        :return: 操作结果
        """
        ticket = TicketDao.get_ticket_by_id_sync(query_db, ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在")
        content = str(message_object.content or "").strip()
        if not content:
            return CrudResponseModel(is_success=False, message="消息内容不能为空")
        try:
            now = datetime.now()
            message = cls._add_message(
                query_db,
                ticket_id=ticket_id,
                role=message_object.role,
                message_type=message_object.message_type,
                content=content,
                current_user=current_user,
                attachments=message_object.attachments,
                create_time=now,
            )
            TicketDao.add_event_sync(
                query_db,
                TicketEvent(
                    ticket_id=ticket_id,
                    event_type=TicketEventType.COMMENTED.value,
                    operator_id=_user_id(current_user),
                    operator_name=_user_name(current_user),
                    content=content,
                    event_data={
                        "message_id": message.id,
                        "role": message.role,
                        "message_type": message.message_type,
                        "run_ai": message_object.run_ai,
                    },
                    create_time=now,
                ),
            )
            query_db.commit()
            ai_result = None
            ai_message = ""
            ai_success = False
            if message_object.run_ai:
                try:
                    version_id = message_object.version_id or ticket.affected_version_id
                    if not version_id:
                        ai_message = "当前工单缺少发生版本，未发起AI追问"
                    else:
                        ai_request = TicketAiAnalysisRequestModel(
                            versionId=version_id,
                            # 追问链路日志记录透传：用户在协同 tab 显式选择的拉取记录；
                            # 未选择时后端按"最新成功日志"兜底（与手动发起分析弹窗同口径）
                            logPullRecordId=message_object.log_pull_record_id,
                            agentCode=message_object.agent_code,
                            aiProviderCode=message_object.ai_provider_code,
                            aiModelName=message_object.ai_model_name,
                            forceRefresh=True,
                            extraInstruction=content,
                            # 追问链路模板透传：显式传空数组不追加，未传默认追加工单分析默认模板
                            promptTemplateCodes=cls._resolve_follow_up_prompt_template_codes(message_object),
                            # 本条消息本身已作为 question 写入消息流，任务创建时不再重复写追问消息
                            skipQuestionMessage=True,
                            # 消息链路透传"分析完成后是否回帖工单群"三态（follow/on/off）
                            aiResultFollowUp=message_object.ai_result_follow_up,
                            # MCP 自助取证三态透传：None=沿用上轮快照（后端继承），true/false=显式值
                            mcpEnabled=message_object.mcp_enabled,
                        )
                        ai_result = TicketAiAnalysisService.create_analysis_task_services(
                            query_db,
                            ticket_id,
                            ai_request,
                            current_user,
                        )
                        ai_success = bool(ai_result.is_success)
                        ai_message = ai_result.message
                except Exception as exc:
                    ai_message = f"AI追问提交失败: {exc}"
            return CrudResponseModel(
                is_success=True,
                message=(
                    "消息提交成功，AI追问任务已提交"
                    if ai_success
                    else f"消息已保存，但AI追问未发起：{ai_message}"
                    if message_object.run_ai and ai_message
                    else "消息提交成功"
                ),
                result={
                    "message": CamelCaseUtil.transform_result(message),
                    "aiTask": (
                        CamelCaseUtil.transform_result(ai_result.result) if ai_result and ai_result.is_success else None
                    ),
                    "aiTriggered": bool(message_object.run_ai),
                    "aiMessage": ai_message,
                    "aiSuccess": ai_success,
                },
            )
        except Exception:
            query_db.rollback()
            raise

    @classmethod
    async def add_comment_async(
        cls,
        query_db: AsyncSession,
        ticket_id: int,
        comment_object: TicketCommentCreateModel,
        current_user: CurrentUserModel,
    ) -> CrudResponseModel:
        """
        新增工单评论并写入评论事件（异步主方法，流程与同步版逐行对齐）。

        与同步版差异：出站同步段（多维表格/飞书话题外发）为同步域能力且无异步变体，
        此处直接跳过并返回 skipped 摘要，避免事件循环内同步外发；
        同步版继续由未迁移链路使用，阶段6一并收敛。
        :param query_db: 异步数据库会话
        :param ticket_id: 工单ID
        :param comment_object: 评论参数
        :param current_user: 当前登录用户
        :return: 操作结果
        """
        if not await TicketDao.get_ticket_by_id(query_db, ticket_id):
            return CrudResponseModel(is_success=False, message="工单不存在")
        try:
            # 图片评论归一化：内部评论带图直接拒绝；image_key 去空去重与数量上限；
            # 由 image_key 派生 media_content 展示结构（与入站 post 评论同构）
            comment_object.attachments = TicketCommentImageService.normalize_comment_attachments(
                attachments=comment_object.attachments,
                is_internal=bool(comment_object.is_internal),
            )
        except ValueError as exc:
            return CrudResponseModel(is_success=False, message=str(exc))
        try:
            # 文件附件归一化：内部评论带文件直接拒绝；file_key 去空去重与数量上限；
            # 由 file_key 追加派生 media_content（与入站 post 评论同构，图片项在前）
            comment_object.attachments = TicketCommentFileService.normalize_comment_attachments(
                attachments=comment_object.attachments,
                is_internal=bool(comment_object.is_internal),
            )
        except ValueError as exc:
            return CrudResponseModel(is_success=False, message=str(exc))
        # @人结构化归一化：封闭集合切分 text/mention 片段并追加尾部 image 片段（纯校验，不抛失败）
        comment_object.attachments = TicketCommentSegmentService.normalize_comment_attachments(
            attachments=comment_object.attachments,
            content=comment_object.content,
        )
        try:
            comment = await TicketDao.add_comment(
                query_db,
                TicketComment(
                    ticket_id=ticket_id,
                    user_id=_user_id(current_user),
                    user_name=_user_name(current_user),
                    content=comment_object.content,
                    is_internal=comment_object.is_internal,
                    attachments=comment_object.attachments,
                    source_type="local",
                ),
            )
            await TicketCommentCoreService.add_message_async(
                query_db,
                ticket_id=ticket_id,
                role="user",
                message_type="comment",
                content=comment_object.content,
                created_by_id=_user_id(current_user),
                created_by_name=_user_name(current_user),
                attachments={
                    "is_internal": comment_object.is_internal,
                    "comment_attachments": comment_object.attachments,
                    "source_type": "local",
                },
                reference_type="comment",
                reference_id=comment.id,
                create_time=comment.create_time,
            )
            await TicketDao.add_event(
                query_db,
                TicketEvent(
                    ticket_id=ticket_id,
                    event_type=TicketEventType.COMMENTED.value,
                    operator_id=_user_id(current_user),
                    operator_name=_user_name(current_user),
                    content=comment_object.content,
                    event_data={
                        "comment_id": comment.id,
                        "is_internal": comment_object.is_internal,
                        "source_type": "local",
                    },
                ),
            )
            # 先提交主事务，再用独立同步会话在线程池执行出站同步（bitable/飞书外发为同步域，
            # 事件循环内禁止直调；先提交避免双会话锁竞争，外发失败不影响评论已落库）
            await query_db.commit()
            outbound_summary = {"skipped": True, "reason": "not_attempted"}
            try:
                ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
                if ticket:

                    def _run_outbound_sync(ticket_id: int = ticket_id) -> dict[str, Any]:
                        # 独立同步会话内只读查询配置与锚点，外发后不再写库，无事务边界影响
                        with SessionLocal() as outbound_db:
                            outbound_ticket = TicketDao.get_ticket_by_id_sync(outbound_db, ticket_id)
                            if not outbound_ticket:
                                return {"skipped": True, "reason": "ticket_missing"}
                            return TicketMessageSyncService.sync_local_comment_outbound(
                                outbound_db,
                                ticket=outbound_ticket,
                                content=comment_object.content,
                                user_name=_user_name(current_user),
                                created_at=comment.create_time,
                                attachments=comment_object.attachments,
                                is_internal=bool(comment_object.is_internal),
                                operator_email=str(getattr(current_user.user, "email", "") or ""),
                            )

                    outbound_summary = await run_in_threadpool(_run_outbound_sync)
            except Exception as exc:
                logger.warning(f"工单[{ticket_id}]评论出站同步失败: {exc}")
            return CrudResponseModel(
                is_success=True,
                message="评论成功",
                result={
                    **CamelCaseUtil.transform_result(comment),
                    "outboundSync": outbound_summary,
                },
            )
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def add_message_async(
        cls,
        query_db: AsyncSession,
        ticket_id: int,
        message_object: TicketMessageCreateModel,
        current_user: CurrentUserModel,
    ) -> CrudResponseModel:
        """
        新增工单协同消息；可选同步提交 AI 追问任务（异步主方法，流程与同步版逐行对齐）。
        :param query_db: 异步数据库会话
        :param ticket_id: 工单ID
        :param message_object: 消息内容、角色、类型和 AI 追问参数
        :param current_user: 当前登录用户
        :return: 操作结果
        """
        ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在")
        content = str(message_object.content or "").strip()
        if not content:
            return CrudResponseModel(is_success=False, message="消息内容不能为空")
        try:
            now = datetime.now()
            message = await TicketCommentCoreService.add_message_async(
                query_db,
                ticket_id=ticket_id,
                role=message_object.role,
                message_type=message_object.message_type,
                content=content,
                created_by_id=_user_id(current_user),
                created_by_name=_user_name(current_user),
                attachments=message_object.attachments,
                create_time=now,
            )
            await TicketDao.add_event(
                query_db,
                TicketEvent(
                    ticket_id=ticket_id,
                    event_type=TicketEventType.COMMENTED.value,
                    operator_id=_user_id(current_user),
                    operator_name=_user_name(current_user),
                    content=content,
                    event_data={
                        "message_id": message.id,
                        "role": message.role,
                        "message_type": message.message_type,
                        "run_ai": message_object.run_ai,
                    },
                    create_time=now,
                ),
            )
            await query_db.commit()
            ai_result = None
            ai_message = ""
            ai_success = False
            if message_object.run_ai:
                try:
                    version_id = message_object.version_id or ticket.affected_version_id
                    if not version_id:
                        ai_message = "当前工单缺少发生版本，未发起AI追问"
                    else:
                        ai_request = TicketAiAnalysisRequestModel(
                            versionId=version_id,
                            # 追问链路日志记录透传：用户在协同 tab 显式选择的拉取记录；
                            # 未选择时后端按"最新成功日志"兜底（与手动发起分析弹窗同口径）
                            logPullRecordId=message_object.log_pull_record_id,
                            agentCode=message_object.agent_code,
                            aiProviderCode=message_object.ai_provider_code,
                            aiModelName=message_object.ai_model_name,
                            forceRefresh=True,
                            extraInstruction=content,
                            # 追问链路模板透传：显式传空数组不追加，未传默认追加工单分析默认模板
                            promptTemplateCodes=cls._resolve_follow_up_prompt_template_codes(message_object),
                            # 本条消息本身已作为 question 写入消息流，任务创建时不再重复写追问消息
                            skipQuestionMessage=True,
                            # 消息链路透传"分析完成后是否回帖工单群"三态（follow/on/off）
                            aiResultFollowUp=message_object.ai_result_follow_up,
                            # MCP 自助取证三态透传：None=沿用上轮快照（后端继承），true/false=显式值
                            mcpEnabled=message_object.mcp_enabled,
                        )
                        ai_result = await TicketAiAnalysisService.create_analysis_task_services_async(
                            query_db,
                            ticket_id,
                            ai_request,
                            current_user,
                        )
                        ai_success = bool(ai_result.is_success)
                        ai_message = ai_result.message
                except Exception as exc:
                    ai_message = f"AI追问提交失败: {exc}"
            return CrudResponseModel(
                is_success=True,
                message=(
                    "消息提交成功，AI追问任务已提交"
                    if ai_success
                    else f"消息已保存，但AI追问未发起：{ai_message}"
                    if message_object.run_ai and ai_message
                    else "消息提交成功"
                ),
                result={
                    "message": CamelCaseUtil.transform_result(message),
                    "aiTask": (
                        CamelCaseUtil.transform_result(ai_result.result) if ai_result and ai_result.is_success else None
                    ),
                    "aiTriggered": bool(message_object.run_ai),
                    "aiMessage": ai_message,
                    "aiSuccess": ai_success,
                },
            )
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def upsert_rca_async(
        cls, query_db: AsyncSession, ticket_id: int, rca_object: TicketRcaModel, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        新增或更新工单 RCA，并同步工单最终根因和解决方案（异步主方法，流程与同步版逐行对齐）。
        :param query_db: 异步数据库会话
        :param ticket_id: 工单ID
        :param rca_object: RCA 参数
        :param current_user: 当前登录用户
        :return: 操作结果
        """
        ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在")
        try:
            data = _dump_model(rca_object)
            data.pop("id", None)
            data["ticket_id"] = ticket_id
            data["created_by_id"] = data.get("created_by_id") or _user_id(current_user)
            data["created_by_name"] = data.get("created_by_name") or _user_name(current_user)
            rca = await TicketDao.upsert_rca(query_db, TicketRca(**data))
            ticket_update: dict[str, Any] = {"update_by": _user_name(current_user), "update_time": datetime.now()}
            if rca.root_cause_detail:
                ticket_update["root_cause"] = rca.root_cause_detail
            if rca.root_cause_category:
                ticket_update["root_cause_type"] = rca.root_cause_category
            if rca.fix_solution:
                ticket_update["solution"] = rca.fix_solution
            if not ticket.processed_at and TicketProcessingMetricService.rca_has_conclusion(data):
                ticket_update["processed_at"] = ticket_update["update_time"]
            await TicketDao.update_ticket(query_db, ticket_id, ticket_update)
            await TicketDao.add_event(
                query_db,
                TicketEvent(
                    ticket_id=ticket_id,
                    event_type=TicketEventType.RCA.value,
                    operator_id=_user_id(current_user),
                    operator_name=_user_name(current_user),
                    content="RCA记录更新",
                    event_data={"rca_id": rca.id, "root_cause_category": rca.root_cause_category},
                ),
            )
            await cls.create_snapshot(
                query_db,
                ticket_id,
                TicketSnapshotModel(
                    summary=rca.symptom,
                    root_cause=rca.root_cause_detail,
                    solution=rca.fix_solution,
                    prevention=rca.prevention_solution,
                    structured_data=rca.structured_data,
                ),
                current_user,
                source_type="rca",
                source_id=rca.id,
            )
            case = await TicketSimilarityCaseService.upsert_draft_async(query_db, ticket, rca=rca, source="rca")
            await query_db.commit()
            if case:
                TicketSimilarityCaseService.enqueue_index_for_ticket(ticket.ticket_id)
            return CrudResponseModel(is_success=True, message="RCA保存成功", result=CamelCaseUtil.transform_result(rca))
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    def create_knowledge_from_ticket(
        cls, query_db: Session, ticket_id: int, current_user: CurrentUserModel | None = None
    ) -> CrudResponseModel:
        """
        从已处理工单自动生成知识库案例文章并刷新工单向量。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :param current_user: 当前登录用户
        :return: 操作结果
        """
        ticket = TicketDao.get_ticket_by_id_sync(query_db, ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在")
        article_stmt = (
            select(KnowledgeArticle)
            .where(KnowledgeArticle.del_flag == "0")
            .order_by(KnowledgeArticle.update_time.desc(), KnowledgeArticle.create_time.desc())
        )
        existing_articles = list((query_db.execute(article_stmt)).scalars().all())
        for article in existing_articles:
            related_ids = article.related_ticket_ids or []
            if isinstance(related_ids, dict):
                related_ids = related_ids.get("ids") or []
            if ticket_id in related_ids:
                return CrudResponseModel(
                    is_success=True,
                    message="知识库案例已存在",
                    result=CamelCaseUtil.transform_result(article),
                )
        timeline = TicketDao.get_timeline_sync(query_db, ticket_id)
        rca = timeline.get("rca")
        messages = timeline.get("messages") or []
        events = timeline.get("events") or []
        ai_payload = ticket.ai_analysis if isinstance(ticket.ai_analysis, dict) else {}
        ai_case_data: dict[str, Any] = {}
        ai_case_meta: dict[str, Any] = {}
        try:
            ai_case_data, ai_case_meta = TicketLightAiService.generate_ticket_knowledge_case(
                query_db,
                ticket=ticket,
                timeline=timeline,
                current_user_name=_user_name(current_user) if current_user else "system",
            )
        except Exception as exc:
            logger.warning(f"工单[{ticket_id}]知识提炼AI执行失败，已回退规则方案: {exc}")
        investigation_lines = [
            f"- {item.create_time:%Y-%m-%d %H:%M:%S} {item.event_type}: {item.content or ''}" for item in events[-20:]
        ]
        message_lines = [
            f"- {item.create_time:%Y-%m-%d %H:%M:%S} [{item.role}/{item.message_type}] {item.content}"
            for item in messages[-20:]
        ]
        # 口径约定（2026-10-03 起）：description 即原文
        origin_description = ticket.description or ""
        symptom = (
            ai_case_data.get("symptom")
            or getattr(rca, "symptom", None)
            or origin_description
            or ai_payload.get("analysis_summary")
            or ""
        )
        root_cause = (
            ai_case_data.get("root_cause")
            or getattr(rca, "root_cause_detail", None)
            or ticket.root_cause
            or ai_payload.get("root_cause")
            or ""
        )
        solution = (
            ai_case_data.get("solution")
            or getattr(rca, "fix_solution", None)
            or ticket.solution
            or ai_payload.get("fix_suggestion")
            or ""
        )
        prevention = (
            ai_case_data.get("prevention")
            or getattr(rca, "prevention_solution", None)
            # next_steps 可能为 string（模型偏离 schema），join 前先判类型防逐字符拆行
            or _join_text_lines(ai_payload.get("next_steps") or [])
            if isinstance(ai_payload.get("next_steps"), list)
            else str(ai_payload.get("next_steps") or "")
        )
        summary = ai_case_data.get("summary") or ai_payload.get("analysis_summary") or ""
        title_suffix = ai_case_data.get("title_suffix") or ""
        article_title = f"{ticket.ticket_no} {ticket.title}".strip()
        if title_suffix:
            article_title = f"{article_title} - {title_suffix}".strip()
        content_sections = [
            f"# {ticket.title}",
        ]
        if summary:
            content_sections.extend(["", "## 提炼摘要", str(summary)])
        content_sections.extend(
            [
                "",
                "## 问题现象",
                str(symptom or "-"),
                "",
                "## 根因",
                str(root_cause or "-"),
                "",
                "## 解决方案",
                str(solution or "-"),
                "",
                "## 排查过程",
                _join_text_lines(investigation_lines, empty="-"),
                "",
                "## 协同消息",
                _join_text_lines(message_lines, empty="-"),
                "",
                "## 验证与预防",
                str(getattr(rca, "verify_method", None) or "-"),
                "",
                str(prevention or "-"),
            ]
        )
        if ai_case_meta.get("status") == "success":
            content_sections.extend(
                [
                    "",
                    "## AI提炼信息",
                    f"Provider：{ai_case_meta.get('provider_code') or '-'}",
                    f"Prompt：{ai_case_meta.get('prompt_code') or '-'}",
                ]
            )
        content = "\n".join(content_sections)
        tags = [
            item
            for item in {
                *(ai_case_data.get("tags") or []),
                ticket.merchant_name,
                ticket.module_name,
                ticket.category_name,
                getattr(rca, "root_cause_category", None) if rca else None,
                "工单案例",
            }
            if item
        ]
        article = TicketDao.add_knowledge_sync(
            query_db,
            KnowledgeArticle(
                title=article_title,
                content=content,
                category=ticket.category_name or "工单案例",
                tags=tags,
                related_ticket_ids=[ticket_id],
                embedding_status="pending",
                created_by_id=_user_id(current_user) if current_user else None,
                created_by_name=_user_name(current_user) if current_user else "system",
                create_time=datetime.now(),
                update_time=datetime.now(),
            ),
        )
        TicketDao.add_event_sync(
            query_db,
            TicketEvent(
                ticket_id=ticket_id,
                event_type=TicketEventType.AI_RECOMMENDED.value,
                operator_id=_user_id(current_user) if current_user else None,
                operator_name=_user_name(current_user) if current_user else "system",
                content="工单关闭后自动生成知识库案例",
                event_data={"article_id": article.article_id},
            ),
        )
        try:
            TicketEmbeddingService.vectorize_ticket_for_scene(query_db, ticket, "closeKnowledge")
        except Exception as exc:
            logger.warning(f"工单[{ticket_id}]向量刷新失败: {exc}")
        return CrudResponseModel(
            is_success=True,
            message="知识库案例生成成功",
            result=CamelCaseUtil.transform_result(article),
        )

    @classmethod
    def upsert_rca(
        cls, query_db: Session, ticket_id: int, rca_object: TicketRcaModel, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        新增或更新工单 RCA，并同步工单最终根因和解决方案。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :param rca_object: RCA 参数
        :param current_user: 当前登录用户
        :return: 操作结果
        """
        ticket = TicketDao.get_ticket_by_id_sync(query_db, ticket_id)
        if not ticket:
            return CrudResponseModel(is_success=False, message="工单不存在")
        try:
            data = _dump_model(rca_object)
            data.pop("id", None)
            data["ticket_id"] = ticket_id
            data["created_by_id"] = data.get("created_by_id") or _user_id(current_user)
            data["created_by_name"] = data.get("created_by_name") or _user_name(current_user)
            rca = TicketDao.upsert_rca_sync(query_db, TicketRca(**data))
            ticket_update: dict[str, Any] = {"update_by": _user_name(current_user), "update_time": datetime.now()}
            if rca.root_cause_detail:
                ticket_update["root_cause"] = rca.root_cause_detail
            if rca.root_cause_category:
                ticket_update["root_cause_type"] = rca.root_cause_category
            if rca.fix_solution:
                ticket_update["solution"] = rca.fix_solution
            if not ticket.processed_at and TicketProcessingMetricService.rca_has_conclusion(data):
                ticket_update["processed_at"] = ticket_update["update_time"]
            TicketDao.update_ticket_sync(query_db, ticket_id, ticket_update)
            TicketDao.add_event_sync(
                query_db,
                TicketEvent(
                    ticket_id=ticket_id,
                    event_type=TicketEventType.RCA.value,
                    operator_id=_user_id(current_user),
                    operator_name=_user_name(current_user),
                    content="RCA记录更新",
                    event_data={"rca_id": rca.id, "root_cause_category": rca.root_cause_category},
                ),
            )
            cls.create_snapshot_sync(
                query_db,
                ticket_id,
                TicketSnapshotModel(
                    summary=rca.symptom,
                    root_cause=rca.root_cause_detail,
                    solution=rca.fix_solution,
                    prevention=rca.prevention_solution,
                    structured_data=rca.structured_data,
                ),
                current_user,
                source_type="rca",
                source_id=rca.id,
            )
            case = TicketSimilarityCaseService.upsert_draft(query_db, ticket, rca=rca, source="rca")
            query_db.commit()
            if case:
                TicketSimilarityCaseService.enqueue_index_for_ticket(ticket.ticket_id)
            return CrudResponseModel(is_success=True, message="RCA保存成功", result=CamelCaseUtil.transform_result(rca))
        except Exception:
            query_db.rollback()
            raise

    @classmethod
    async def get_workflow_services(cls, query_db: AsyncSession) -> dict:
        """
        获取工单工作流状态和流转配置。
        :param query_db: 数据库会话
        :return: 工作流配置
        """
        transition_rows = []
        for transition in await TicketDao.list_workflow_transition(query_db):
            item = CamelCaseUtil.transform_result(transition)
            extension = _parse_transition_extension(transition.allowed_roles)
            item["allowedRoles"] = extension["allowed_roles"]
            item["targetAssigneeId"] = extension["target_assignee_id"]
            item["targetAssigneeName"] = extension["target_assignee_name"]
            item["notifyEnabled"] = extension["notify_enabled"]
            item["notifyRemark"] = extension["notify_remark"]
            transition_rows.append(item)
        statuses = await TicketDao.list_workflow_status(query_db)
        return {
            "statuses": CamelCaseUtil.transform_result(statuses),
            "transitions": transition_rows,
        }

    @classmethod
    async def save_workflow_status(
        cls, query_db: AsyncSession, status_object: WorkflowStatusModel
    ) -> CrudResponseModel:
        """
        新增或更新工作流状态节点。
        :param query_db: 数据库会话
        :param status_object: 状态节点参数
        :return: 操作结果
        """
        try:
            data = _dump_model(status_object)
            status_id = data.pop("id", None)
            same_code = await TicketDao.get_workflow_status_by_code(query_db, status_object.code)
            if same_code and same_code.id != status_id:
                return CrudResponseModel(is_success=False, message="状态编码已存在")
            if status_id:
                if not await TicketDao.get_workflow_status_by_id(query_db, status_id):
                    return CrudResponseModel(is_success=False, message="状态节点不存在")
                await TicketDao.update_workflow_status(query_db, status_id, data)
                await query_db.commit()
                return CrudResponseModel(is_success=True, message="状态节点更新成功")
            status = await TicketDao.add_workflow_status(query_db, WorkflowStatus(**data))
            await query_db.commit()
            return CrudResponseModel(
                is_success=True,
                message="状态节点新增成功",
                result=CamelCaseUtil.transform_result(status),
            )
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def delete_workflow_status(cls, query_db: AsyncSession, status_id: int) -> CrudResponseModel:
        """
        删除工作流状态节点，已被工单、历史或流转规则引用时禁止删除。
        :param query_db: 数据库会话
        :param status_id: 状态ID
        :return: 操作结果
        """
        status = await TicketDao.get_workflow_status_by_id(query_db, status_id)
        if not status:
            return CrudResponseModel(is_success=False, message="状态节点不存在")
        if await TicketDao.count_status_usage(query_db, status.code) > 0:
            return CrudResponseModel(is_success=False, message="状态已被工单、历史或流转规则引用，不能删除")
        try:
            await TicketDao.delete_workflow_status(query_db, status_id)
            await query_db.commit()
            return CrudResponseModel(is_success=True, message="状态节点删除成功")
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def save_workflow_transition(
        cls,
        query_db: AsyncSession,
        transition_object: WorkflowTransitionModel,
    ) -> CrudResponseModel:
        """
        新增或更新工作流流转规则。
        :param query_db: 数据库会话
        :param transition_object: 流转规则参数
        :return: 操作结果
        """
        if transition_object.from_status == transition_object.to_status:
            return CrudResponseModel(is_success=False, message="原状态和目标状态不能相同")
        if not await TicketDao.get_workflow_status_by_code(query_db, transition_object.from_status):
            return CrudResponseModel(is_success=False, message="原状态不存在")
        if not await TicketDao.get_workflow_status_by_code(query_db, transition_object.to_status):
            return CrudResponseModel(is_success=False, message="目标状态不存在")

        try:
            data = {
                "from_status": transition_object.from_status,
                "to_status": transition_object.to_status,
                "allowed_roles": _build_transition_storage_payload(transition_object),
                "need_comment": transition_object.need_comment,
                "need_resolution": transition_object.need_resolution,
            }
            transition_id = transition_object.id
            same_transition = await TicketDao.get_transition(
                query_db, transition_object.from_status, transition_object.to_status
            )
            if same_transition and same_transition.id != transition_id:
                return CrudResponseModel(is_success=False, message="该流转规则已存在")
            if transition_id:
                if not await TicketDao.get_workflow_transition_by_id(query_db, transition_id):
                    return CrudResponseModel(is_success=False, message="流转规则不存在")
                await TicketDao.update_workflow_transition(query_db, transition_id, data)
                await query_db.commit()
                return CrudResponseModel(is_success=True, message="流转规则更新成功")
            transition = await TicketDao.add_workflow_transition(query_db, WorkflowTransition(**data))
            await query_db.commit()
            return CrudResponseModel(
                is_success=True,
                message="流转规则新增成功",
                result=CamelCaseUtil.transform_result(transition),
            )
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def delete_workflow_transition(cls, query_db: AsyncSession, transition_id: int) -> CrudResponseModel:
        """
        删除工作流流转规则。
        :param query_db: 数据库会话
        :param transition_id: 流转规则ID
        :return: 操作结果
        """
        if not await TicketDao.get_workflow_transition_by_id(query_db, transition_id):
            return CrudResponseModel(is_success=False, message="流转规则不存在")
        try:
            await TicketDao.delete_workflow_transition(query_db, transition_id)
            await query_db.commit()
            return CrudResponseModel(is_success=True, message="流转规则删除成功")
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def get_user_options_services(
        cls, query_db: AsyncSession, keyword: str | None = None, limit: int = 20
    ) -> list[dict]:
        """
        获取工单指派用户选项。
        :param query_db: 数据库会话
        :param keyword: 用户名、昵称或手机号关键字
        :param limit: 返回数量限制
        :return: 用户选项列表
        """
        safe_limit = min(max(limit or 20, 1), 100)
        users = await TicketDao.get_user_options(query_db, keyword, safe_limit)
        return [
            {
                "userId": user.user_id,
                "userName": user.user_name,
                "nickName": user.nick_name,
                "phonenumber": user.phonenumber,
                "label": f"{user.nick_name or user.user_name}（{user.user_name}）",
            }
            for user in users
        ]

    @classmethod
    async def get_project_options_services(cls, query_db: AsyncSession) -> list[dict[str, Any]]:
        """
        获取工单可选测试项目列表。
        :param query_db: 数据库会话
        :return: 项目选项列表
        """
        project_stmt = (
            select(HrmProject)
            .where(
                HrmProject.status == QtrDataStatusEnum.normal.value,
                HrmProject.del_flag == "0",
            )
            .order_by(HrmProject.order_num.asc(), HrmProject.create_time.desc())
        )
        projects = list((await query_db.execute(project_stmt)).scalars().all())
        return [
            {
                "projectId": project.project_id,
                "projectName": project.project_name,
                "label": project.project_name,
            }
            for project in projects
        ]

    @classmethod
    async def get_module_options_services(
        cls, query_db: AsyncSession, project_id: int | None = None
    ) -> list[dict[str, Any]]:
        """
        获取工单可选测试模块列表。

        从两个来源合并去重：
        1. hrm_module 表中所有启用的模块
        2. 同步配置 moduleMappings 中配置的 moduleCode（仅存在于映射中的也返回）

        :param query_db: 数据库会话
        :param project_id: 目标项目ID；为空时返回全部有效模块
        :return: 模块选项列表
        """
        module_stmt = select(HrmModule).where(HrmModule.status == QtrDataStatusEnum.normal.value)
        if project_id:
            module_stmt = module_stmt.where(HrmModule.project_id == project_id)
        module_stmt = module_stmt.order_by(HrmModule.sort.asc(), HrmModule.create_time.desc())
        modules = list((await query_db.execute(module_stmt)).scalars().all())
        seen_module_ids: set[int] = set()
        unique_modules = []
        for module in modules:
            if module.module_id in seen_module_ids:
                continue
            seen_module_ids.add(module.module_id)
            unique_modules.append(module)

        # 从 hrm_module 表构建结果
        seen_codes: set[str] = set()
        result = []
        for module in unique_modules:
            code = str(module.module_code or "").strip()
            if code:
                seen_codes.add(code)
            result.append(
                {
                    "moduleId": module.module_id,
                    "moduleName": module.module_name,
                    "moduleCode": code,
                    "projectId": module.project_id,
                    "label": module.module_name,
                }
            )

        # 从同步配置 moduleMappings 中提取额外的 moduleCode
        try:
            config = await TicketSyncConfigService.load_sync_config(query_db)
            for mapping in config.get("moduleMappings") or []:
                if not isinstance(mapping, dict):
                    continue
                code = str(mapping.get("moduleCode") or mapping.get("module_code") or "").strip()
                if code and code not in seen_codes:
                    seen_codes.add(code)
                    result.append(
                        {
                            "moduleId": None,
                            "moduleName": code,
                            "moduleCode": code,
                            "projectId": SyncUtil.safe_int(mapping.get("projectId") or mapping.get("project_id")),
                            "label": code,
                        }
                    )
        except Exception:
            pass

        return result

    @classmethod
    async def create_knowledge(
        cls, query_db: AsyncSession, article_object: KnowledgeArticleModel, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        创建知识库文章。
        :param query_db: 数据库会话
        :param article_object: 文章参数
        :param current_user: 当前登录用户
        :return: 操作结果
        """
        try:
            data = _dump_model(article_object)
            data.pop("article_id", None)
            data["created_by_id"] = data.get("created_by_id") or _user_id(current_user)
            data["created_by_name"] = data.get("created_by_name") or _user_name(current_user)
            article = await TicketDao.add_knowledge(query_db, KnowledgeArticle(**data))
            await query_db.commit()
            return CrudResponseModel(
                is_success=True,
                message="新增成功",
                result=CamelCaseUtil.transform_result(article),
            )
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def get_knowledge_list_services(cls, query_db: AsyncSession, query: KnowledgeArticleQueryModel):
        """
        获取知识库文章列表。
        :param query_db: 数据库会话
        :param query: 查询参数
        :return: 分页结果或列表
        """
        return await TicketDao.get_knowledge_list(query_db, query)

    @classmethod
    async def get_knowledge_detail_services(cls, query_db: AsyncSession, article_id: int) -> dict | None:
        """
        获取知识库文章详情。
        :param query_db: 数据库会话
        :param article_id: 文章ID
        :return: 文章详情
        """
        article = await TicketDao.get_knowledge(query_db, article_id)
        return CamelCaseUtil.transform_result(article) if article else None

    @classmethod
    async def update_knowledge(
        cls, query_db: AsyncSession, article_object: KnowledgeArticleModel, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        更新知识库文章。
        :param query_db: 数据库会话
        :param article_object: 文章参数
        :param current_user: 当前登录用户
        :return: 操作结果
        """
        if not article_object.article_id or not await TicketDao.get_knowledge(query_db, article_object.article_id):
            return CrudResponseModel(is_success=False, message="知识库文章不存在")
        try:
            data = _dump_model(article_object)
            data.pop("article_id", None)
            data["update_time"] = datetime.now()
            await TicketDao.update_knowledge(query_db, article_object.article_id, data)
            await query_db.commit()
            return CrudResponseModel(is_success=True, message="更新成功")
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def delete_knowledge(
        cls, query_db: AsyncSession, article_id: int, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        软删除知识库文章。
        :param query_db: 数据库会话
        :param article_id: 文章ID
        :param current_user: 当前登录用户
        :return: 操作结果
        """
        if not await TicketDao.get_knowledge(query_db, article_id):
            return CrudResponseModel(is_success=False, message="知识库文章不存在")
        try:
            await TicketDao.update_knowledge(
                query_db,
                article_id,
                {
                    "del_flag": "2",
                    "created_by_name": _user_name(current_user),
                    "update_time": datetime.now(),
                },
            )
            await query_db.commit()
            return CrudResponseModel(is_success=True, message="删除成功")
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def get_statistics_services(
        cls,
        query_db: AsyncSession,
        begin_time=None,
        end_time=None,
        project_ids: Any = None,
        module_ids: Any = None,
        module_codes: Any = None,
    ) -> dict:
        """
        获取工单实时统计数据，时间范围按工单提交时间过滤。
        :param query_db: 数据库会话
        :param begin_time: 提交开始时间
        :param end_time: 提交结束时间
        :param project_ids: 项目ID多选过滤
        :param module_ids: 模块ID多选过滤
        :param module_codes: 模块业务码多选过滤
        :return: 统计结果
        """
        statistics = await TicketDao.get_ticket_statistics(
            query_db,
            _date_start(begin_time),
            _date_end(end_time),
            _normalize_int_list(project_ids),
            _normalize_int_list(module_ids),
            _normalize_text_list(module_codes),
        )
        return _camelize(statistics)

    @classmethod
    async def get_statistics_trend_services(
        cls,
        query_db: AsyncSession,
        begin_time=None,
        end_time=None,
        project_ids: Any = None,
        module_ids: Any = None,
        module_codes: Any = None,
        granularity: str | None = "week",
        problem_pattern_codes: Any = None,
    ) -> dict:
        """
        获取工单趋势统计数据，新增与存量按工单提交时间计算。
        :param query_db: 数据库会话
        :param begin_time: 提交开始时间
        :param end_time: 提交结束时间
        :param project_ids: 项目ID多选过滤
        :param module_ids: 模块ID多选过滤
        :param module_codes: 模块业务码多选过滤
        :param granularity: 统计粒度，day/week/month
        :param problem_pattern_codes: 细分问题类型编码多选过滤
        :return: 趋势统计结果
        """
        statistics = await TicketDao.get_statistics_trend(
            query_db,
            _date_start(begin_time),
            _date_end(end_time),
            _normalize_int_list(project_ids),
            _normalize_int_list(module_ids),
            _normalize_text_list(module_codes),
            granularity,
            _normalize_text_list(problem_pattern_codes),
        )
        return _camelize(statistics)

    @classmethod
    def create_ticket_with_independent_session(
        cls,
        ticket_object,
        current_user: CurrentUserModel,
    ):
        """
        在线程池中使用独立同步数据库会话创建工单，AI、日志拉取等保存链路尚未异步化，整体留在同步域。
        :param ticket_object: 新增工单请求体，包含标题、描述、项目、模块和自动化配置。
        :param current_user: 当前登录用户，用于写入创建人、更新人和审计字段。
        :return: 工单创建服务返回结果。
        """
        with SessionLocal() as db:
            return cls.create_ticket(db, ticket_object, current_user)

    @classmethod
    def update_ticket_with_independent_session(
        cls,
        ticket_object,
        current_user: CurrentUserModel,
    ):
        """
        在线程池中使用独立同步数据库会话更新工单，翻译等耗时链路尚未异步化，整体留在同步域。
        :param ticket_object: 编辑工单请求体，包含工单ID、基础字段、人员、标签和自动化配置。
        :param current_user: 当前登录用户，用于写入更新人和事件操作者。
        :return: 工单更新服务返回结果。
        """
        with SessionLocal() as db:
            return cls.update_ticket(db, ticket_object, current_user)
