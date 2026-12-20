"""
工单同步字段识别与自动化执行服务。

负责外部同步入库后的项目/模块/人员/门店/版本号识别，以及相似工单、自动拉日志、
自动 AI 分析等同步自动化步骤。
"""
import re
from dataclasses import asdict, is_dataclass
from datetime import date, datetime
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from module_admin.entity.vo.user_vo import CurrentUserModel
from module_hrm.entity.do.module_do import HrmModule
from module_hrm.entity.do.project_do import HrmProject
from module_hrm.enums.enums import QtrDataStatusEnum
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.entity.do.ticket_image_recognition_do import TicketImageRecognitionRecord
from modules.ticket.entity.do.ticket_log_pull_do import TicketLogPullStoreConfig
from modules.ticket.entity.vo.ticket_log_pull_vo import TicketLogPullCreateModel
from modules.ticket.entity.vo.ticket_vo import TicketExternalSyncUpsertModel
from modules.ticket.service.ai.ticket_auto_ai_analysis_condition_service import TicketAutoAiAnalysisConditionService
from modules.ticket.service.ai.ticket_embedding_service import TicketEmbeddingService
from modules.ticket.service.log_pull.ticket_log_pull_automation_decision_service import (
    TicketLogPullAutomationDecisionService,
)
from modules.ticket.service.log_pull.ticket_log_pull_service import TicketLogPullService
from modules.ticket.service.notification.ticket_notify_service import TicketNotifyService
from modules.ticket.service.sync.ticket_assignment_decision_service import TicketAssignmentDecisionService
from modules.ticket.service.sync.ticket_external_facts_service import TicketExternalFactsService
from modules.ticket.service.sync.ticket_handling_service import TicketHandlingService
from modules.ticket.service.sync.ticket_store_cascade_service import TicketStoreCascadeService
from modules.ticket.service.sync.ticket_sync_automation_input_service import TicketSyncAutomationInputService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_field_mapping_service import (
    ModuleMappingResult,
    TicketSyncFieldMappingService,
)
from modules.ticket.service.sync.ticket_sync_payload_service import TicketSyncPayloadService
from modules.ticket.util.sync_state_util import SyncStateUtil
from modules.ticket.util.sync_util import SyncUtil
from modules.ticket.util.ticket_common_util import normalize_ticket_version_key
from modules.ticket.util.ticket_common_util import user_name as _user_name
from modules.ticket.util.ticket_store_candidate_util import (
    extract_candidates_from_image_json,
    extract_candidates_from_reporter,
    extract_candidates_from_store_text,
    merge_candidates,
)
from utils.log_util import logger


class TicketSyncAutomationService:
    """工单同步字段识别与自动化执行。"""

    @classmethod
    def collect_text(cls, payload: TicketExternalSyncUpsertModel | Ticket) -> str:
        """
        收集用于字段识别和相似检索的工单文本。
        :param payload: 外部同步模型或工单对象。
        :return: 拼接后的文本。
        """
        if isinstance(payload, Ticket):
            extra_data = payload.extra_data if isinstance(payload.extra_data, dict) else {}
            raw_payload = extra_data.get("raw_payload")
            parts = [
                payload.ticket_no,
                payload.title,
                payload.description,
                payload.merchant_name,
                payload.module_name,
                payload.root_cause,
                payload.solution,
                SyncUtil.json_dumps(raw_payload) if isinstance(raw_payload, dict) else "",
            ]
        else:
            parts = [
                payload.ticket_no,
                payload.title,
                payload.description,
                payload.project_name,
                payload.merchant_name,
                payload.module_name,
                payload.root_cause,
                payload.solution,
                SyncUtil.json_dumps(payload.raw_payload) if isinstance(payload.raw_payload, dict) else "",
                SyncUtil.json_dumps(payload.extra_data) if isinstance(payload.extra_data, dict) else "",
            ]
        return "\n".join(str(item).strip() for item in parts if str(item or "").strip())

    @classmethod
    def extract_pattern(cls, text: str, patterns: Any) -> str | None:
        """
        按正则列表提取第一个命中值。
        :param text: 待匹配文本。
        :param patterns: 正则表达式列表。
        :return: 第一个分组或完整匹配值。
        """
        if not isinstance(patterns, list):
            return None
        for pattern in patterns:
            try:
                matched = re.search(str(pattern), text, flags=re.IGNORECASE)
            except re.error:
                continue
            if not matched:
                continue
            if matched.groups():
                return str(matched.group(1)).strip()
            return str(matched.group(0)).strip()
        return None

    @classmethod
    def detect_fields(
        cls,
        db: Session,
        sync_object: TicketExternalSyncUpsertModel,
        config: dict[str, Any],
        apply_external_mappings: bool = True,
        existing_ticket: Ticket | None = None,
    ) -> dict[str, Any]:
        """
        解析同步入库所需的内部字段。
        :param db: 数据库会话。
        :param sync_object: 同步入库模型。
        :param config: 同步配置。
        :param apply_external_mappings: 是否应用外部字段映射。
        :param existing_ticket: 库内存量工单（更新场景由调用方传入，新建为 None）。
            用于：① 人员规则条件表达式注入库内字段（internal_current_assignee_id 等，
            支撑"库内已有人时只改状态"类规则）；② 池槽位粘性守卫（同规则反复命中
            时保留库内人员现值，不重新池选）。缺省 None 时行为与旧版完全一致。
        :return: 标准化后的内部字段候选值。
        """
        text = cls.collect_text(sync_object).lower()
        external_fields = TicketSyncFieldMappingService.extract_external_mapping_fields(sync_object)
        ticket_vender = external_fields.get("ticketVender") or ""
        ticket_modle = external_fields.get("ticketModle") or ""
        ticket_status = external_fields.get("ticketStatus") or ""
        ticket_store = external_fields.get("ticketStore") or ""
        ticket_assignee = external_fields.get("ticketAssignee") or ""
        current_assignee = external_fields.get("currentAssigneeName") or ticket_assignee
        current_assignee_email = (
            external_fields.get("currentAssigneeEmail")
            or external_fields.get("ticketAssigneeEmail")
            or ""
        )
        # 一线人员来源=字段映射产出（firstLineAssigneeName/Email），不再由 reporterName 跨角色写死直填；
        # 未配置 firstLine 映射的历史链路（external_sync 推送等）由调用入口的条件回退兜底。
        first_line_person = (
            external_fields.get("firstLineAssigneeName")
            or str(getattr(sync_object, "first_line_assignee_name", "") or "").strip()
        )
        first_line_email = external_fields.get("firstLineAssigneeEmail") or ""
        internal_owner = (
            external_fields.get("internalOwner")
            or str(getattr(sync_object, "internal_owner_name", "") or "").strip()
        )
        internal_owner_email = external_fields.get("internalOwnerEmail") or ""
        ticket_pos = external_fields.get("ticketPos") or ""
        ticket_sco = external_fields.get("ticketSco") or ""
        extra_data = sync_object.extra_data if isinstance(sync_object.extra_data, dict) else {}
        raw_payload = sync_object.raw_payload if isinstance(sync_object.raw_payload, dict) else {}
        mapping_payload = (
            extra_data.get("external_field_mapping")
            if isinstance(extra_data.get("external_field_mapping"), dict)
            else {}
        )
        log_pull_hints = extra_data.get("log_pull_hints") if isinstance(extra_data.get("log_pull_hints"), dict) else {}
        if not isinstance(log_pull_hints, dict):
            log_pull_hints = {}

        # 工单字段归属规则（ticketFieldRules）：条件命中直接写归属，优先于 projectMappings/moduleMappings
        # 关键词链（规则短路，未命中走原链兜底，存量配置零影响）。
        # 条件字段=工单模型字段+外部字段映射快照键（fieldMappings 的 targetField 名，如
        # ticketVender/ticketStore/reporterEmail），因此 location/u_site 等任意外部字段
        # 经 fieldMappings 搬运后即可在规则条件中引用。
        field_rule_result = None
        field_rule_config = (
            config.get("ticketFieldRules") if isinstance(config.get("ticketFieldRules"), dict) else {}
        )
        if field_rule_config.get("enabled") and field_rule_config.get("rules"):
            field_rule_result = TicketSyncFieldMappingService.resolve_ticket_field_rules(
                db,
                condition_fields=cls._build_assignment_condition_fields(
                    sync_object,
                    snapshot_keys=mapping_payload,
                    # 字段归属规则与人员规则共用条件字段：更新场景同步注入库内键
                    #（internal_* 人员槽位 + 定案模块），保证"库内有人/按定案模块分流"
                    # 类归属规则在主链路与人员规则同口径
                    existing_ticket=existing_ticket,
                ),
                rules=field_rule_config.get("rules") or [],
            )
        rule_assignments = (field_rule_result or {}).get("assignments") or {}
        rule_project_id = SyncUtil.safe_int(rule_assignments.get("projectId")) or 0
        rule_module_id = SyncUtil.safe_int(rule_assignments.get("moduleId")) or 0
        rule_ticket_store = str(rule_assignments.get("ticketStore") or "").strip()
        if field_rule_result:
            logger.info(
                f"工单字段归属规则命中: rule={field_rule_result.get('matchedRule', {}).get('name') or '-'}, "
                f"assignments={rule_assignments}"
            )
        if rule_ticket_store:
            # 规则指定门店文本：覆盖外部 ticketStore，供门店解析链（按商家+org_no 匹配门店配置）使用；
            # 未命中门店配置时保留文本原样并走 AI 提取/人工链路兜底（不阻断入库）
            ticket_store = rule_ticket_store

        project = None
        project_name_by_vendor = ""
        raw_project_name = str(sync_object.project_name or sync_object.merchant_name or ticket_vender or "").strip()
        if rule_project_id:
            # 字段归属规则命中：直接按规则 projectId 查项目，短路关键词映射链（查不到记告警走原链兜底）
            project = (
                db.query(HrmProject)
                .filter(
                    HrmProject.project_id == rule_project_id,
                    HrmProject.status == QtrDataStatusEnum.normal.value,
                    HrmProject.del_flag == "0",
                )
                .first()
            )
            if project is not None:
                project_name_by_vendor = str(getattr(project, "project_name", "") or "").strip()
            else:
                logger.warning(f"工单字段归属规则引用的项目不存在或已停用: projectId={rule_project_id}")
        if not project and apply_external_mappings and ticket_vender:
            project, project_name_by_vendor = TicketSyncFieldMappingService.resolve_project_by_ticket_vender(
                db,
                ticket_vender=ticket_vender,
                project_mappings=config.get("projectMappings") or [],
            )
        if not project and str(sync_object.project_code or "").strip():
            project = (
                db.query(HrmProject)
                .filter(
                    HrmProject.project_code == str(sync_object.project_code).strip(),
                    HrmProject.status == QtrDataStatusEnum.normal.value,
                    HrmProject.del_flag == "0",
                )
                .first()
            )
        if apply_external_mappings and not project and sync_object.project_id:
            project = (
                db.query(HrmProject)
                .filter(
                    HrmProject.project_id == sync_object.project_id,
                    HrmProject.status == QtrDataStatusEnum.normal.value,
                    HrmProject.del_flag == "0",
                )
                .first()
            )

        # 模块解析：使用 ModuleMappingResult 统一处理映射和查表
        module_result = None  # type: ModuleMappingResult | None
        if rule_module_id:
            # 字段归属规则命中：直接按规则 moduleId 查模块，短路关键词映射链
            module_record = (
                db.query(HrmModule)
                .filter(
                    HrmModule.module_id == rule_module_id,
                    HrmModule.status == QtrDataStatusEnum.normal.value,
                )
                .first()
            )
            if module_record is not None:
                module_result = ModuleMappingResult(
                    resolved_module_id=module_record.module_id,
                    resolved_module_code=str(module_record.module_code or "").strip(),
                    resolved_module_name=str(module_record.module_name or "").strip(),
                    matched_by="field_rule",
                )
            else:
                logger.warning(f"工单字段归属规则引用的模块不存在或已停用: moduleId={rule_module_id}")
        if apply_external_mappings and module_result is None:
            module_result = TicketSyncFieldMappingService.resolve_module_by_ticket_modle(
                db,
                ticket_modle=ticket_modle,
                project_id=getattr(project, "project_id", None),
                module_mappings=config.get("moduleMappings") or [],
            )
        # 映射未命中或未查到记录时，尝试直接用 module_code 查表
        if not module_result or (not module_result.mapping_matched and not module_result.resolved_module_id):
            if str(sync_object.module_code or "").strip():
                module_query = db.query(HrmModule).filter(
                    func.lower(HrmModule.module_code) == str(sync_object.module_code).strip().lower(),
                    HrmModule.status == QtrDataStatusEnum.normal.value,
                )
                if getattr(project, "project_id", None):
                    module_query = module_query.filter(HrmModule.project_id == getattr(project, "project_id", None))
                resolved = module_query.first()
                if resolved:
                    module_result = ModuleMappingResult(
                        resolved_module_id=resolved.module_id,
                        resolved_module_code=str(resolved.module_code or "").strip(),
                        resolved_module_name=str(resolved.module_name or "").strip(),
                        matched_by="direct_code",
                    )
        # 仍未命中，尝试用 module_name 走映射
        if not module_result or (not module_result.mapping_matched and not module_result.resolved_module_id):
            if apply_external_mappings and str(sync_object.module_name or "").strip():
                module_result = TicketSyncFieldMappingService.resolve_module_by_ticket_modle(
                    db,
                    ticket_modle=str(sync_object.module_name or "").strip(),
                    project_id=getattr(project, "project_id", None),
                    module_mappings=config.get("moduleMappings") or [],
                )
        # 仍未命中，尝试用 module_id 直接查表
        if not module_result or (not module_result.mapping_matched and not module_result.resolved_module_id):
            if apply_external_mappings and sync_object.module_id:
                module_query = db.query(HrmModule).filter(
                    HrmModule.module_id == sync_object.module_id,
                    HrmModule.status == QtrDataStatusEnum.normal.value,
                )
                if getattr(project, "project_id", None):
                    module_query = module_query.filter(HrmModule.project_id == getattr(project, "project_id", None))
                resolved = module_query.first()
                if resolved:
                    module_result = ModuleMappingResult(
                        resolved_module_id=resolved.module_id,
                        resolved_module_code=str(resolved.module_code or "").strip(),
                        resolved_module_name=str(resolved.module_name or "").strip(),
                        matched_by="direct_id",
                    )

        # 从 ModuleMappingResult 提取最终模块字段值
        # 优先级：resolved（查到记录）> mapped（映射规则）> 空
        module_id_val = (
            module_result.resolved_module_id
            if module_result and module_result.resolved_module_id is not None
            else (module_result.mapped_module_id if module_result and module_result.mapping_matched else None)
        )
        module_code_val = (
            module_result.resolved_module_code
            if module_result and module_result.resolved_module_code
            else (module_result.mapped_module_code if module_result else "")
        )
        module_name_val = (
            module_result.resolved_module_name
            if module_result and module_result.resolved_module_name
            else (module_result.mapped_module_name if module_result else "")
        )
        # 记录本轮模块映射最终命中状态（口径与模块守卫审计 mapping_matched 一致：
        # 映射规则命中或字段归属规则/direct_code/direct_id 查到字典记录都算命中）。
        # 未命中时源系统原文会透传进 overrides，供人员规则求值按守卫口径注入库内
        # 定案模块（SG 拉取实例：AI 回填的含 POS 模块被队列原文顶掉）。
        module_mapping_hit = bool(
            module_result is not None
            and (module_result.mapping_matched or SyncUtil.safe_int(module_result.resolved_module_id))
        )

        if apply_external_mappings:
            vendor_id, vendor_name = TicketSyncFieldMappingService.resolve_vendor_by_ticket_vender(
                ticket_vender=ticket_vender,
                vendor_mappings=config.get("vendorMappings") or [],
            )
            # 记录 vendorMappings 关键词命中状态：未命中时 resolver 契约是返回
            # (None, 源原文)——原文非空照样进 overrides 覆盖商家条件字段，导致
            # merchant in [...] 类规则全不命中；供求值注入库内定案商家做判定依据。
            vendor_mapping_hit = vendor_id is not None
        else:
            vendor_id, vendor_name = None, ""
            # 非映射链路（remote_pull 等）不介入求值注入，维持既有行为
            vendor_mapping_hit = None
        if apply_external_mappings and not vendor_id:
            vendor_id = TicketSyncFieldMappingService.resolve_vendor_by_project(
                db,
                project_id=getattr(project, "project_id", None),
            )
        if not vendor_id:
            vendor_id = SyncUtil.safe_int(log_pull_hints.get("vendorId") or log_pull_hints.get("vendor_id"))
        if not vendor_id:
            vendor_id = SyncUtil.safe_int((sync_object.log_pull_config or {}).get("vendorId"))
        if vendor_id and not vendor_name:
            vendor_name = (
                ticket_vender
                or project_name_by_vendor
                or str(getattr(project, "project_name", "") or "").strip()
            )
        store_cascade_audit: dict[str, Any] | None = None
        if apply_external_mappings:
            # 自动分析环境与日志拉取配置的默认环境一致，取其分组部分（冒号前）用于门店过滤。
            default_log_pull_environment = str(
                (config.get("logPullDefaults") or {}).get("environment") or ""
            ).strip().split(":", 1)[0].strip()
            store_id, store_name = TicketSyncFieldMappingService.resolve_store_by_external_value(
                db,
                vendor_id=vendor_id,
                ticket_store=ticket_store,
                environment=default_log_pull_environment,
            )
            if not store_id and ticket_store:
                # 门店级联提取补位（2026-12-03 松绑定案；2026-12-04 起可真实触发）：
                # 精确查表未命中（resolve_store_by_external_value 失败契约已改为返回空串）
                # 时，从门店原文/报告人快照/图片识别 storeNo/AI 提取值多来源提取候选键，
                # 按四级联口径（sap精确→去字母→倒数第2-3-4位唯一→parent上家）确定性查表。
                # 唯一命中才采纳（多候选/未命中保持原值透传，不静默选值）。
                store_cascade_audit = cls.resolve_store_by_cascade(
                    db,
                    vendor_id=vendor_id,
                    ticket_store=ticket_store,
                    # 报告人快照不在 extract_external_mapping_fields 返回内，直接读映射快照键
                    reporter_name=str(mapping_payload.get("reporterName") or "").strip(),
                    extra_data=extra_data,
                    config=config,
                    environment=default_log_pull_environment,
                )
                if store_cascade_audit.get("matched"):
                    store_id = str(store_cascade_audit.get("orgNo") or "").strip()
                    store_name = str(store_cascade_audit.get("orgName") or "").strip()
        else:
            store_id, store_name = "", ""
        store_candidates = (
            TicketSyncFieldMappingService.list_store_candidates_by_external_value(
                db,
                vendor_id=vendor_id,
                ticket_store=ticket_store,
                environment=default_log_pull_environment,
            )
            if apply_external_mappings
            else []
        )
        store_mapping_ambiguous = len(store_candidates) > 1
        if store_mapping_ambiguous:
            # 多个 org_no 命中同一外部编码时禁止静默选值，交由自动日志参数校验中断。
            store_id, store_name = "", ""
        # 标记 storeId 是否来自当前源数据的唯一成功映射（org_no 空间）。
        # 2026-12-04 起 resolve_store_by_external_value 失败契约改为返回空串（不再原样
        # 透传门店原文），store_id 非空即代表精确查表或级联命中（org_no 空间）。
        # hints 写入端（TicketSyncPayloadService）按 store_mapping_matched 防护：
        # 未匹配时绝不把门店原文写进 hints.storeId，只写 sourceStoreCode 保全原值。
        # 级联补位命中时 storeId 已是级联查表返回的 org_no（org_no 空间），同样视为已匹配；
        # 精确查表本身歧义（len>1）时上面已清空 store_id，此处级联结果不再参与，保持拦截语义。
        store_mapping_matched = (bool(store_id) and len(store_candidates) == 1) or (
            bool(store_cascade_audit) and store_cascade_audit.get("matched") and not store_mapping_ambiguous
        )
        if store_cascade_audit and store_cascade_audit.get("matched") and store_mapping_matched:
            # 级联命中时把级联产出的 org_no 恢复（精确查表歧义分支已清空，级联不越权覆盖）。
            store_id = store_id or str(store_cascade_audit.get("orgNo") or "").strip()
            store_name = store_name or str(store_cascade_audit.get("orgName") or "").strip()
        if not store_name:
            store_name = str(log_pull_hints.get("storeName") or log_pull_hints.get("store_name") or "").strip()
        if not store_id and not store_mapping_ambiguous:
            store_id = str(log_pull_hints.get("storeId") or log_pull_hints.get("store_id") or "").strip()
        if not store_id and not store_mapping_ambiguous:
            store_id = str((sync_object.log_pull_config or {}).get("storeId") or "").strip()
        if apply_external_mappings:
            status_code = TicketSyncFieldMappingService.resolve_status_by_external_value(
                status_text=ticket_status or str(sync_object.status or "").strip(),
                status_mappings=config.get("statusMappings") or [],
            )
            assignee_id, assignee_name = TicketSyncFieldMappingService.resolve_external_person_by_mapping_or_email(
                db,
                person_text=current_assignee or str(sync_object.current_assignee_name or "").strip(),
                person_email=current_assignee_email,
                assignee_mappings=config.get("assigneeMappings") or [],
            )
            (
                first_line_assignee_id,
                first_line_assignee_name,
            ) = TicketSyncFieldMappingService.resolve_external_person_by_mapping_or_email(
                db,
                person_text=first_line_person,
                person_email=first_line_email,
                assignee_mappings=config.get("assigneeMappings") or [],
            )
            (
                internal_owner_id,
                internal_owner_name,
            ) = TicketSyncFieldMappingService.resolve_external_person_by_mapping_or_email(
                db,
                person_text=internal_owner,
                person_email=internal_owner_email,
                assignee_mappings=config.get("assigneeMappings") or [],
            )
        else:
            # 远端拉取不复用公网项目/模块/用户 ID，但状态与人员文本仍允许按内网本地配置映射。
            status_code = TicketSyncFieldMappingService.resolve_status_by_external_value(
                status_text=ticket_status or str(sync_object.status or "").strip(),
                status_mappings=config.get("statusMappings") or [],
            )
            assignee_email = str(
                current_assignee_email or SyncUtil.payload_field_value(
                    mapping_payload,
                    "currentAssigneeEmail",
                    "current_assignee_email",
                    "ticketAssigneeEmail",
                    "ticket_assignee_email",
                    default=SyncUtil.payload_field_value(
                        raw_payload,
                        "currentAssigneeEmail",
                        "current_assignee_email",
                        default=SyncUtil.payload_field_value(
                            raw_payload,
                            "ticketAssigneeEmail",
                            "ticket_assignee_email",
                            default=SyncUtil.payload_field_value(
                                raw_payload,
                                "assigneeEmail",
                                "assignee_email",
                                default="",
                            ),
                        ),
                    ),
                )
                or ""
            ).strip()
            assignee_name = ticket_assignee or str(sync_object.current_assignee_name or "").strip()
            assignee_id, assignee_name = TicketSyncFieldMappingService.resolve_external_person_by_mapping_or_email(
                db,
                person_text=assignee_name,
                person_email=assignee_email,
                assignee_mappings=config.get("assigneeMappings") or [],
            )
            (
                first_line_assignee_id,
                first_line_assignee_name,
            ) = TicketSyncFieldMappingService.resolve_external_person_by_mapping_or_email(
                db,
                person_text=first_line_person,
                person_email=first_line_email,
                assignee_mappings=config.get("assigneeMappings") or [],
            )
            (
                internal_owner_id,
                internal_owner_name,
            ) = TicketSyncFieldMappingService.resolve_external_person_by_mapping_or_email(
                db,
                person_text=internal_owner,
                person_email=internal_owner_email,
                assignee_mappings=config.get("assigneeMappings") or [],
            )
        # 人员解析失败的兜底口径：ID 一律置空（None），名称保留外部原样文本。
        # 禁止回填旧工单/旧载荷里的历史人员 ID——那会造成"ID 是上一个人的、名称是新人"的串人数据，
        # 按 ID 统计/查询/@提醒都会算错。解析失败说明邮箱和名称都命中不了本地用户，ID 只能为空。
        if not assignee_name:
            assignee_name = str(sync_object.current_assignee_name or "").strip()
        # 一线人员不再回退 reporter_name：一线归属=字段映射 firstLineAssigneeName（或规则复写），
        # 与报告人角色彻底解耦；未配置 firstLine 映射的历史链路由外部推送入口的条件回退兜底。
        if not first_line_assignee_name:
            first_line_assignee_name = str(getattr(sync_object, "first_line_assignee_name", "") or "").strip()
        if not internal_owner_name:
            internal_owner_name = str(getattr(sync_object, "internal_owner_name", "") or "").strip()
        # SN/SG 人员仅留外部事实，未配置规则的槽位保留存量值，新单为空。
        facts_only = str(getattr(getattr(sync_object, "source", None), "system", "") or "") in {"snow_pull", "sg_pull"}
        if facts_only:
            assignee_id = getattr(existing_ticket, "current_assignee_id", None)
            assignee_name = str(getattr(existing_ticket, "current_assignee_name", "") or "")
            first_line_assignee_id = getattr(existing_ticket, "first_line_assignee_id", None)
            first_line_assignee_name = str(getattr(existing_ticket, "first_line_assignee_name", "") or "")
            internal_owner_id = getattr(existing_ticket, "internal_owner_id", None)
            internal_owner_name = str(getattr(existing_ticket, "internal_owner_name", "") or "")
        assignment_result = None
        assignment_emails: dict[str, str] = {}
        assignment_applied = False
        assignment_config = (
            config.get("ticketAssignments") if isinstance(config.get("ticketAssignments"), dict) else {}
        )
        assignment_config = dict(assignment_config)
        if facts_only:
            pull_key = "snowPull" if sync_object.source.system == "snow_pull" else "sgPull"
            handling = TicketHandlingService.evaluate(
                mapping_payload, config.get(pull_key) or {}, config.get("statusMappings") or [],
            )
            if handling.required is not True and handling.reason != "disabled":
                # 只收紧人员写入，不改变特殊状态规则的匹配语义。
                assignment_config["rolePolicies"] = dict.fromkeys(
                    ("currentAssignee", "firstLine", "internalOwner"), "disabled",
                )
                logger.info(f"跳过自动派人: ticket_no={sync_object.ticket_no}, reason={handling.reason}")
        assignment_config["statusEvents"] = (config.get("snowPull") or {}).get("statusEvents", {})
        decision = TicketAssignmentDecisionService.decide(
                db,
            direct_pull=facts_only,
                assignment_config=assignment_config,
                condition_fields=cls._build_assignment_condition_fields(
                    sync_object,
                    {
                        "module_id": module_id_val,
                        "module_name": module_name_val,
                        "module_code": module_code_val,
                        "project_name": (
                            getattr(project, "project_name", "") or project_name_by_vendor or ""
                        ).strip(),
                        "project_code": getattr(project, "project_code", "") or "",
                        "merchant_name": vendor_name,
                        "status": status_code,
                    },
                    snapshot_keys=mapping_payload,
                    existing_ticket=existing_ticket,
                    # 映射未命中时按守卫口径注入库内定案模块/商家（SG 队列原文顶掉定案模块实例修复）
                    module_mapping_hit=module_mapping_hit,
                    vendor_mapping_hit=vendor_mapping_hit,
                ),
                # 存量实体用于人员池粘性保留。
                existing_ticket=existing_ticket,
            )
        assignment_result = decision.assignment
        status_event = decision.status_event
        if assignment_result:
            roles = assignment_result.get("roles") or {}
            # 状态槽位保留为候选，由 payload 和重放共用进入判定后再应用；
            # 不修改状态映射结果，避免持续命中用旧规则覆盖外部 Closed 等真实状态变化。
            # 三槽位复写语义：规则命中即覆盖实际配置的人员槽位。
            # 优先级链=字段映射默认值 → 规则复写；规则条件求值时引用的仍是复写前的内部字段值。
            current_person = roles.get("currentAssignee")
            if current_person:
                assignee_id = current_person.get("userId")
                assignee_name = str(current_person.get("name") or "").strip()
                if current_person.get("email"):
                    assignment_emails["currentAssigneeEmail"] = str(current_person["email"])
                assignment_applied = True
            first_line_rule_person = roles.get("firstLine")
            if first_line_rule_person:
                first_line_assignee_id = first_line_rule_person.get("userId")
                first_line_assignee_name = str(first_line_rule_person.get("name") or "").strip()
                if first_line_rule_person.get("email"):
                    assignment_emails["firstLineAssigneeEmail"] = str(first_line_rule_person["email"])
                assignment_applied = True
            internal_owner_person = roles.get("internalOwner")
            if internal_owner_person:
                internal_owner_id = internal_owner_person.get("userId")
                internal_owner_name = str(internal_owner_person.get("name") or "").strip()
                if internal_owner_person.get("email"):
                    assignment_emails["internalOwnerEmail"] = str(internal_owner_person["email"])
                assignment_applied = True
            if assignment_applied:
                assignment_result["appliedEmails"] = assignment_emails
                logger.info(
                    f"工单人员映射规则命中并复写: rule={assignment_result.get('matchedRule', {}).get('name') or '-'}, "
                    f"roles={list(roles.keys())}, emails={list(assignment_emails.keys())}"
                )
        # 版本文本仅在同步输入边界用于解析版本中心ID，不写入工单扩展字段。
        version_key = (
            normalize_ticket_version_key(sync_object.detected_version_key)
            or normalize_ticket_version_key(cls.extract_pattern(text, config.get("versionPatterns")))
        )
        return {
            "projectId": getattr(project, "project_id", None)
            or (sync_object.project_id if apply_external_mappings else None),
            "projectName": (
                getattr(project, "project_name", "")
                or project_name_by_vendor
                or sync_object.project_name
                or sync_object.merchant_name
                or (raw_project_name if apply_external_mappings else "")
                or ""
            ),
            "projectCode": getattr(project, "project_code", "") or sync_object.project_code or "",
            "moduleId": module_id_val,
            "moduleName": module_name_val or sync_object.module_name
            or (ticket_modle if apply_external_mappings else "") or "",
            "moduleCode": module_code_val or sync_object.module_code or "",
            "moduleMappingResult": module_result,  # 附加完整的映射匹配结果，供后续审计写入
            "vendorId": vendor_id,
            "vendorName": vendor_name,
            "storeId": store_id,
            "storeName": store_name,
            "storeMappingMatched": store_mapping_matched,
            "storeMappingAmbiguous": store_mapping_ambiguous,
            "storeMappingCandidates": store_candidates,
            # 门店级联提取审计：候选来源/命中口径/尝试明细；未启用或未触发时为 None
            "storeCascadeResult": store_cascade_audit,
            "status": status_code or str(sync_object.status or "").strip(),
            "assigneeId": assignee_id,
            "assigneeName": assignee_name,
            "firstLineAssigneeId": first_line_assignee_id,
            "firstLineAssigneeName": first_line_assignee_name,
            "internalOwnerId": internal_owner_id,
            "internalOwnerName": internal_owner_name,
            "posNo": SyncUtil.safe_int(ticket_pos)
            or SyncUtil.safe_int(log_pull_hints.get("posNo"))
            or SyncUtil.safe_int(log_pull_hints.get("pos_no"))
            or SyncUtil.safe_int((sync_object.log_pull_config or {}).get("posNo"))
            or SyncUtil.safe_int((sync_object.log_pull_config or {}).get("pos_id"))
            or SyncUtil.safe_int((sync_object.log_pull_config or {}).get("posId"))
            or SyncUtil.safe_int(cls.extract_pattern(text, config.get("posPatterns"))),
            "scoNo": SyncUtil.safe_int(ticket_sco)
            or SyncUtil.safe_int(log_pull_hints.get("scoNo"))
            or SyncUtil.safe_int(log_pull_hints.get("sco_no"))
            or SyncUtil.safe_int((sync_object.log_pull_config or {}).get("scoNo"))
            or SyncUtil.safe_int((sync_object.log_pull_config or {}).get("sco_no"))
            or SyncUtil.safe_int((sync_object.log_pull_config or {}).get("scoId"))
            or SyncUtil.safe_int((sync_object.log_pull_config or {}).get("sco_id"))
            or SyncUtil.safe_int(cls.extract_pattern(text, config.get("scoPatterns"))),
            "versionKey": version_key,
            "rawTextLength": len(text),
            # 工单字段归属规则审计：命中规则与归属 assignments；未命中为 None
            "ticketFieldRuleResult": field_rule_result,
            # 工单→人员映射审计：命中规则/角色人员/邮箱，供分派通知与排查；未命中为 None
            "ticketAssignmentResult": assignment_result,
            "statusEvent": status_event,
            "statusEventObserved": (
                TicketExternalFactsService.from_mapping(mapping_payload).assigned_to is not None
                and TicketExternalFactsService.from_mapping(mapping_payload).group_in_scope is not None
            ),
        }

    @classmethod
    def resolve_store_by_cascade(
        cls,
        db: Session,
        *,
        vendor_id: int | None,
        ticket_store: str,
        reporter_name: str = "",
        extra_data: dict[str, Any] | None = None,
        config: dict[str, Any] | None = None,
        environment: str | None = None,
    ) -> dict[str, Any]:
        """
        门店级联提取补位（2026-12-03 松绑定案）。

        精确查表（resolve_store_by_external_value）未命中时调用：从多来源提取门店
        编码候选键，按四级联口径（sap精确→sap去字母→sap倒数第2-3-4位唯一→parent上家）
        确定性查表仲裁。唯一命中才返回 org_no（org_no 空间，与精确查表输出语义一致），
        多候选/未命中返回 matched=False，由调用方保持原值透传（不静默选值）。

        候选来源优先级：
        1. 门店原文（u_site/ticketStore 快照）：括号编码数字段/Store号/前缀编码/裸数字/字母码；
        2. 报告人快照（SN 自动化会把 "SEHK Store 1449*2" 写进 reporter，受 reporterCandidatesEnabled）；
        3. 图片识别缓存表 storeNo（受 imageStoreCandidatesEnabled，需 vendor_id 与工单ID）。

        :param db: 数据库会话。
        :param vendor_id: 已解析商家ID（级联只在该商家+环境门店池内查表）。
        :param ticket_store: 门店原文（u_site 快照值）。
        :param reporter_name: 报告人快照文本。
        :param extra_data: 工单扩展字段（用于读取工单ID与已有提取结果）。
        :param config: 同步自动化全局配置（读 storeExtractionConfig 段）。
        :param environment: 环境分组 key（与精确查表口径一致）。
        :return: 级联结果 dict（含 matched/matchedVia/orgNo/orgName/candidates/tried 审计）。
        """
        extraction_config = TicketSyncConfigService.default_store_extraction_config()
        merged_config = (config or {}).get("storeExtractionConfig")
        if isinstance(merged_config, dict):
            extraction_config = {**extraction_config, **merged_config}
        result: dict[str, Any] = {
            "enabled": bool(extraction_config.get("enabled")),
            "matched": False,
            "matchedVia": "",
            "orgNo": "",
            "orgName": "",
            "sapOrgNo": "",
            "source": "",
            "candidateKey": "",
            "candidates": [],
            "tried": [],
        }
        # 总开关关闭：直接返回未命中（存量行为零变化）。
        if not result["enabled"] or not vendor_id or not ticket_store:
            return result

        extra = extra_data if isinstance(extra_data, dict) else {}
        # 来源1：门店原文候选（不受子开关限制——原文候选是级联的主输入）。
        candidates = extract_candidates_from_store_text(ticket_store)
        # 来源2：报告人快照候选。
        if extraction_config.get("reporterCandidatesEnabled") and reporter_name:
            candidates = merge_candidates(candidates, extract_candidates_from_reporter(reporter_name))
        # 来源3：图片识别缓存表 storeNo（第3轮 detect_fields 时缓存已写入）。
        if extraction_config.get("imageStoreCandidatesEnabled"):
            ticket_id = SyncUtil.safe_int(extra.get("ticketId"))
            if ticket_id:
                image_candidates = cls._load_image_store_candidates(db, ticket_id)
                candidates = merge_candidates(candidates, image_candidates)

        # 候选数量上限保护：防异常长文本产出过多候选拖慢查表。
        max_candidates = SyncUtil.safe_int(extraction_config.get("maxCandidates")) or 8
        candidates = candidates[: max(1, max_candidates)]
        result["candidates"] = [c.as_dict() for c in candidates]
        if not candidates:
            return result

        # 该商家+环境下的门店配置池（与 list_store_candidates_by_external_value 同过滤口径）。
        store_query = db.query(TicketLogPullStoreConfig).filter(
            TicketLogPullStoreConfig.vender_no == str(vendor_id),
        )
        resolved_environment = str(environment or "").strip()
        if resolved_environment:
            store_query = store_query.filter(TicketLogPullStoreConfig.environment == resolved_environment)
        store_rows = store_query.all()
        if not store_rows:
            return result

        cascade = TicketStoreCascadeService.resolve_cascade(
            candidates,
            store_rows,
            tail3_enabled=bool(extraction_config.get("tail3Enabled")),
        )
        result.update(
            {
                "matched": cascade.matched,
                "matchedVia": cascade.matched_via,
                "orgNo": cascade.org_no,
                "orgName": cascade.org_name,
                "sapOrgNo": cascade.sap_org_no,
                "source": cascade.source,
                "candidateKey": cascade.candidate_key,
                "tried": cascade.tried,
            }
        )
        if cascade.matched:
            logger.info(
                f"门店级联提取命中: vendorId={vendor_id}, 候选={cascade.candidate_key}({cascade.source}), "
                f"口径={cascade.matched_via}, orgNo={cascade.org_no}, orgName={cascade.org_name}"
            )
        return result

    @classmethod
    def _load_image_store_candidates(cls, db: Session, ticket_id: int) -> list:
        """
        读取图片识别缓存表中该工单的 storeNo/storeName 候选。

        只取 success 状态且 extracted_json 含门店字段的记录，识别文本不重复消费
        （文本注入统一提取走既有链路）。查询失败静默返回空，不阻塞主链路。
        :param db: 数据库会话。
        :param ticket_id: 工单ID。
        :return: 图片候选键列表（可能为空）。
        """
        try:
            rows = (
                db.query(TicketImageRecognitionRecord.extracted_json)
                .filter(
                    TicketImageRecognitionRecord.ticket_id == ticket_id,
                    TicketImageRecognitionRecord.recognition_status == "success",
                )
                .all()
            )
        except Exception as exc:
            logger.warning(f"门店级联提取读取图片识别缓存失败（忽略）: ticketId={ticket_id}, error={exc}")
            return []
        candidates: list = []
        for (extracted_json,) in rows:
            candidates.extend(extract_candidates_from_image_json(extracted_json))
        return candidates

    @classmethod
    def _build_assignment_condition_fields(
        cls,
        sync_object: TicketExternalSyncUpsertModel,
        overrides: dict[str, Any] | None = None,
        *,
        snapshot_keys: dict[str, Any] | None = None,
        existing_ticket: Ticket | None = None,
        module_mapping_hit: bool | None = None,
        vendor_mapping_hit: bool | None = None,
    ) -> dict[str, Any]:
        """
        构建条件表达式求值字段字典（人员映射/字段归属规则共用）。

        四层取值：工单模型字段为基底（ticket_to_condition_fields 按 getattr 取值），
        叠加外部字段映射快照键（external_field_mapping 的 targetField 名，如 ticketVender/
        ticketStore/reporterEmail，仅补充模型没有的键，不覆盖识别结果），再叠加数据来源键
        （sourceSystem=external_sync.system 快照，snow_pull/sg_pull 等拉取链路各自独立取值，
        供规则条件按来源分流，如"仅 SN 未指派单改一线"），再叠加库内存量工单键
        （internal_current_assignee_id/internal_first_line_assignee_id/internal_internal_owner_id，
        取库内现值，供规则按"库内是否已有人"分流，如 SN reopen 未指派但库内已有人时只改状态；
        模块三键同理——本轮载荷/识别值/快照都没有模块时注入库内定案模块，避免 SN 每轮
        同步都按"模块为空"评估规则、兜底规则把首轮按定案模块写对的人员复写回去，
        INC00002409715 实例：replay 按模块写对熊杰后，下轮主链 module_name 空 →「其余」
        兜底复写 Andrew），最后叠加本轮识别结果覆盖（模块/项目/商家/状态以识别值为准）。
        识别结果覆盖之后还有一层 SN/SG 拉取守卫注入：本轮模块/商家映射未命中且库内已有
        定案值时，求值改用库内定案值替换透传原文（与模块守卫保留口径一致，
        2026-12-18 SG 拉取实例），见函数末尾注入段。

        :param sync_object: 外部同步载荷模型。
        :param overrides: 识别结果覆盖键值。
        :param snapshot_keys: 外部字段映射快照键（targetField 名 → 原始值）。
        :param existing_ticket: 库内存量工单（更新场景传入，新建为 None）；提供时注入
            internal_* 三个人员槽位库内 ID 键（无人为 None，None 与数字比较安全返回 False）；
            模块三键在识别值/快照均无值时注入库内定案值（识别值与快照优先，与
            模块链"字典命中>AI 回填>透传文本"优先级同构——库内现值即上游定案产物）。
        :param module_mapping_hit: 本轮模块映射最终命中状态（True=映射规则/字典查表命中，
            False=未命中源原文透传，None=调用方未判定不介入）。仅人员规则求值传入；
            SN/SG 拉取未命中时与模块守卫同口径用库内定案模块替换透传原文。
        :param vendor_mapping_hit: 本轮 vendorMappings 关键词命中状态（True=命中，
            False=未命中原文透传，None=非映射链路不介入）。SN/SG 拉取未命中时
            注入库内定案商家，避免 merchant in [...] 类规则每轮落空走兜底复写。
        :return: 条件表达式求值字段字典。
        """
        from modules.ticket.util.ticket_condition_fields_util import ticket_to_condition_fields

        fields = ticket_to_condition_fields(sync_object)
        for key, value in (snapshot_keys or {}).items():
            # 快照键仅补充模型字段集合中没有的键（如 ticketStore/ticketVender），识别结果优先
            if key not in fields and value not in (None, ""):
                fields[key] = value
        # 数据来源键：external_sync.system 快照（snow_pull/sg_pull/bitable_pull 等），
        # 仅在模型字段没有 sourceSystem 键时注入，供规则条件按数据来源分流
        extra = sync_object.extra_data if isinstance(sync_object.extra_data, dict) else {}
        source_snapshot = extra.get("external_sync") if isinstance(extra.get("external_sync"), dict) else {}
        source_system = str(source_snapshot.get("system") or "").strip()
        if source_system and "sourceSystem" not in fields:
            fields["sourceSystem"] = source_system
        if isinstance(snapshot_keys, dict):
            external_facts = TicketExternalFactsService.from_mapping(snapshot_keys, source_system)
            fields.update(external_facts.condition_fields())
        # 库内存量工单键：internal_ 前缀避免与本次载荷字段混淆；仅更新场景（有存量工单）注入，
        # 新建场景（None）不注入，保证"库内有人"条件在首派时判定为 False（键缺失同样返回 False）
        if existing_ticket is not None:
            fields["internal_current_assignee_id"] = SyncUtil.safe_int(
                getattr(existing_ticket, "current_assignee_id", None)
            ) or None
            fields["internal_first_line_assignee_id"] = SyncUtil.safe_int(
                getattr(existing_ticket, "first_line_assignee_id", None)
            ) or None
            fields["internal_internal_owner_id"] = SyncUtil.safe_int(
                getattr(existing_ticket, "internal_owner_id", None)
            ) or None
            # 库内定案模块键：SN/SG 等拉取链路本轮载荷不带模块（SN 队列文本映射未命中、
            # AI 分类回填是后处理），识别值/快照也拿不到时若仍按空模块求值，含模块条件的
            # 专属规则全不命中、兜底规则每轮复写人员（INC00002409715 二轮回退根因）。
            # 注入库内定案值后规则链与首轮口径一致；识别值/快照有值时以它们优先（见下方
            # overrides 叠加），SG 透传文本场景库内也是透传文本，行为与旧版一致。
            if not str(fields.get("module_name") or "").strip() and not SyncUtil.safe_int(
                fields.get("module_id")
            ):
                existing_module_name = str(getattr(existing_ticket, "module_name", "") or "").strip()
                existing_module_id = SyncUtil.safe_int(getattr(existing_ticket, "module_id", None))
                if existing_module_name or existing_module_id:
                    fields["module_name"] = existing_module_name
                    fields["module_id"] = existing_module_id
                    fields["module_code"] = str(getattr(existing_ticket, "module_code", "") or "").strip()
        for key, value in (overrides or {}).items():
            if value not in (None, ""):
                fields[key] = value
        # SN/SG 拉取场景映射未命中守卫注入（2026-12-18 修复，细节见 server/scripts 存档）：
        # 本轮模块映射/vendorMappings 关键词未命中时，resolver 会把源系统原文
        # （SG 队列文本等）透传进 overrides，透传原文非空
        # 会顶掉上方"识别值为空才注入库内定案模块"的兜底，导致 contains(module_name,
        # 'POS')、merchant in [...] 类规则全不命中，兜底规则每轮复写人员并发变更通知。
        # 此处与模块守卫（TicketSyncModuleGuardService）同口径：库内已有定案值
        # （映射命中/AI 分类/回填任务/人工编辑产物）时，求值改用库内定案值；
        # 映射命中（hit=True）维持识别值优先不变；非拉取链路/未判定（hit=None）不介入。
        if existing_ticket is not None and source_system in {"snow_pull", "sg_pull"}:
            if module_mapping_hit is False and SyncUtil.safe_int(
                getattr(existing_ticket, "module_id", None)
            ):
                fields["module_name"] = str(getattr(existing_ticket, "module_name", "") or "").strip()
                fields["module_id"] = SyncUtil.safe_int(getattr(existing_ticket, "module_id", None))
                fields["module_code"] = str(getattr(existing_ticket, "module_code", "") or "").strip()
            if vendor_mapping_hit is False:
                existing_merchant = str(getattr(existing_ticket, "merchant_name", "") or "").strip()
                if existing_merchant:
                    fields["merchant_name"] = existing_merchant
        return fields

    @classmethod
    def _json_safe_detected(cls, detected: dict[str, Any] | None) -> dict[str, Any]:
        """将字段识别结果转换为可写入 JSON 的结构，保留模块映射审计字段。"""
        payload = dict(detected or {}) if isinstance(detected, dict) else {}
        module_result = payload.get("moduleMappingResult")
        if isinstance(module_result, ModuleMappingResult):
            payload["moduleMappingResult"] = module_result.to_payload()
        return cls._json_safe_value(payload)

    @classmethod
    def _json_safe_value(cls, value: Any) -> Any:
        """递归转换自动化审计值，确保 JSON 扩展字段不包含 ORM 或时间对象。"""
        if isinstance(value, (datetime, date)):
            return value.isoformat()
        if isinstance(value, ModuleMappingResult):
            return cls._json_safe_value(value.to_payload())
        if hasattr(value, "model_dump"):
            return cls._json_safe_value(value.model_dump(mode="json"))
        if is_dataclass(value):
            return cls._json_safe_value(asdict(value))
        if isinstance(value, dict):
            return {str(key): cls._json_safe_value(item) for key, item in value.items()}
        if isinstance(value, (list, tuple, set)):
            return [cls._json_safe_value(item) for item in value]
        return value

    # mark_automation_step 已下沉到 modules.ticket.util.sync_state_util.SyncStateUtil
    # （2026-10-07 日志拉取失败收敛链路需要复用，log_pull 域反向导入本服务会成环）。

    @classmethod
    def apply_auto_ai_result(cls, meta: dict[str, Any], summary: dict[str, Any], result: dict[str, Any]) -> None:
        """
        将自动 AI 触发结果同步到自动化摘要和审计步骤。
        :param meta: 自动化元数据
        :param summary: 自动化执行摘要
        :param result: 自动 AI 处理结果
        :return: 无
        """
        safe_result = cls._json_safe_value(result if isinstance(result, dict) else {})
        status = str((safe_result or {}).get("status") or "").strip().lower()
        reason = str((safe_result or {}).get("reason") or "").strip()
        if status == "submitted":
            summary["aiAnalysis"] = safe_result
            SyncStateUtil.mark_automation_step(meta, step="ai_analysis", status="submitted", detail=safe_result)
            return
        if status == "skipped":
            summary["aiAnalysisSkipReason"] = reason or "自动 AI 分析已跳过"
            SyncStateUtil.mark_automation_step(meta, step="ai_analysis", status="skipped", detail=safe_result)
            return
        failure_reason = reason or "自动 AI 分析执行失败"
        summary["aiAnalysisError"] = failure_reason
        SyncStateUtil.mark_automation_step(
            meta,
            step="ai_analysis",
            status="failed",
            detail=safe_result,
            error=failure_reason,
        )

    @classmethod
    def run_sync_automation(
        cls,
        db: Session,
        ticket_id: int,
        sync_object: TicketExternalSyncUpsertModel,
        detected: dict[str, Any],
        current_user: CurrentUserModel,
        sync_scene: str = "external_sync",
    ) -> dict[str, Any]:
        """
        执行同步后自动化链路。
        :param db: 数据库会话。
        :param ticket_id: 工单ID。
        :param sync_object: 外部同步模型。
        :param detected: 字段识别结果。
        :param current_user: 当前用户。
        :param sync_scene: 同步场景，automation 为 None 时从 automationConfig 读取。
        :return: 自动化执行摘要。
        """
        ticket = TicketDao.get_ticket_by_id_sync(db, ticket_id)
        if not ticket:
            return {}
        config = TicketSyncConfigService.load_sync_config_sync(db)
        automation = sync_object.automation
        notification_config = (
            config.get("automationNotification")
            if isinstance(config.get("automationNotification"), dict)
            else {}
        )
        log_pull_defaults = config.get("logPullDefaults") if isinstance(config.get("logPullDefaults"), dict) else {}
        auto_ai_analysis_condition = (
            dict(log_pull_defaults.get("autoAiAnalysisCondition"))
            if isinstance(log_pull_defaults.get("autoAiAnalysisCondition"), dict)
            else {"analysisMode": "always", "statusFilterEnabled": False, "statusCodes": []}
        )
        # 优先级: 任务级 automation > automationConfig 页面配置
        if automation is not None:
            auto_log_pull = bool(automation.auto_log_pull)
            auto_ai_analysis = bool(automation.auto_ai_analysis)
            ai_agent_code = automation.ai_agent_code
            ai_provider_code = automation.ai_provider_code
        else:
            auto_config = config.get("automationConfig") if isinstance(config.get("automationConfig"), dict) else {}
            scene_map = {
                "external_sync": "ExternalSync",
                "remote_pull": "RemotePull",
                "bitable_pull": "BitablePull",
                "manual_create": "ManualCreate",
                "snow_pull": "SnowPull",
            }
            scene_suffix = scene_map.get(sync_scene, "")
            auto_log_pull = bool(auto_config.get(f"autoLogPullOn{scene_suffix}"))
            auto_ai_analysis = bool(auto_config.get(f"autoAiAnalysisOn{scene_suffix}"))
            ai_agent_code = str(log_pull_defaults.get("aiAgentCode") or "").strip() or None
            ai_provider_code = str(log_pull_defaults.get("aiProviderCode") or "").strip() or None
        extra_data = dict(ticket.extra_data or {}) if isinstance(ticket.extra_data, dict) else {}
        ticket_automation = (
            dict(extra_data.get("ticket_automation"))
            if isinstance(extra_data.get("ticket_automation"), dict)
            else {}
        )
        # 自动化执行时固化通知配置，避免后台日志/AI任务读取到后续修改后的配置。
        ticket_automation["notifyConfig"] = notification_config
        extra_data["ticket_automation"] = ticket_automation
        TicketDao.update_ticket_sync(db, ticket_id, {"extra_data": extra_data})
        db.flush()
        ticket = TicketDao.get_ticket_by_id_sync(db, ticket_id) or ticket
        meta = TicketSyncPayloadService.build_meta(extra_data)
        safe_detected = cls._json_safe_detected(detected)
        summary: dict[str, Any] = {"detected": safe_detected}
        try:
            SyncStateUtil.mark_automation_step(meta, step="identify", status="success", detail=safe_detected)
            update_data: dict[str, Any] = {}
            detected_project_id = SyncUtil.safe_int(detected.get("projectId"))
            detected_project_name = str(detected.get("projectName") or "").strip()

            if detected_project_id and detected_project_id != ticket.project_id:
                update_data["project_id"] = detected_project_id
            if detected_project_name and detected_project_name != str(ticket.merchant_name or "").strip():
                update_data["merchant_name"] = detected_project_name

            # 模块字段原子更新：module_id/module_code/module_name 任一变化则三个一起更新。
            # 模块优先级守卫（2026-12-13）：字典命中 > AI 分类回填 > 原始透传文本，
            # identify 步不允许用"映射未命中时的透传文本兜底值"倒退覆盖已归类的现值——
            # 否则 AI 刚回填的模块会被同轮 identify 步刷回透传文本，模块成果丢失且
            # 人员规则已按该模块复写（SG CSSVDR 单错入 POS 池实例根因）。
            # 优先级口径与守卫实现见 _apply_module_update_with_guard。
            detected_module_id = SyncUtil.safe_int(detected.get("moduleId"))
            detected_module_code = str(detected.get("moduleCode") or "").strip()
            detected_module_name = str(detected.get("moduleName") or "").strip()
            module_update = cls._apply_module_update_with_guard(
                ticket,
                detected_module_id=detected_module_id,
                detected_module_code=detected_module_code,
                detected_module_name=detected_module_name,
                module_mapping_result=detected.get("moduleMappingResult"),
            )
            if module_update:
                update_data.update(module_update)

            if update_data:
                update_data.update(
                    {
                        "update_by": _user_name(current_user),
                        "update_time": datetime.now(),
                    }
                )
                TicketDao.update_ticket_sync(db, ticket_id, update_data)
                ticket = TicketDao.get_ticket_by_id_sync(db, ticket_id)

            # 相似检索文本与入库向量同构：使用 build_ticket_text（symptom scope），
            # 不再复用 collect_text（其含 raw_payload 全量 JSON 和工单号，超长会击穿
            # 外部 Embedding 的 token 上限，且查询/入库向量字段分布不一致）。
            similarity_config = TicketEmbeddingService.get_similarity_config(db)
            search_text = TicketEmbeddingService.build_ticket_text(
                ticket, config=similarity_config, scope=TicketEmbeddingService.SCOPE_SYMPTOM
            )
            similar_tickets = [
                item
                for item in TicketEmbeddingService.search_tickets(db, search_text, 6)
                if item.get("ticketId") != ticket_id
            ]
            summary["similarTickets"] = similar_tickets[:5]
            SyncStateUtil.mark_automation_step(
                meta,
                step="similar_ticket",
                status="success",
                detail={"ticketIds": [item.get("ticketId") for item in similar_tickets[:5]]},
            )

            if auto_log_pull:
                runtime_config = TicketSyncAutomationInputService.resolve_runtime_config(
                    db=db,
                    config=config,
                    automation=automation,
                    sync_object=sync_object,
                    detected=detected,
                    ticket_id=ticket_id,
                    ticket_extra_data=extra_data,
                )
                resolved_vendor_id = SyncUtil.safe_int(runtime_config.get("vendorId"))
                resolved_store_id = str(runtime_config.get("storeId") or "").strip()
                resolved_pos_no = SyncUtil.safe_int(runtime_config.get("posNo")) or SyncUtil.safe_int(
                    runtime_config.get("scoNo")
                )
                resolved_modify_time = TicketSyncAutomationInputService.resolve_modify_time(
                    sync_object=sync_object,
                    runtime_config=runtime_config,
                )
                runtime_config.update(
                    {
                        "ticketId": ticket_id,
                        "vendorId": resolved_vendor_id,
                        "storeId": resolved_store_id,
                        "posNo": resolved_pos_no,
                        "modifyTime": resolved_modify_time,
                    }
                )
                runtime_config["notifyConfig"] = notification_config
                automation_snapshot = (
                    dict(runtime_config.get("automationSnapshot"))
                    if isinstance(runtime_config.get("automationSnapshot"), dict)
                    else {}
                )
                automation_snapshot["autoCreated"] = True
                automation_snapshot["notifyConfig"] = notification_config
                if auto_ai_analysis:
                    runtime_config["autoAiEnabled"] = True
                    # MCP 自助取证开关跟随 logPullDefaults 配置固化到拉取记录快照，供后台触发自动AI时读取。
                    ai_mcp_enabled = bool(log_pull_defaults.get("aiMcpEnabled"))
                    runtime_config["aiMcpEnabled"] = ai_mcp_enabled
                    runtime_config["aiAgentCode"] = ai_agent_code
                    runtime_config["aiProviderCode"] = ai_provider_code
                    # 将自动分析条件一并写入日志拉取记录，保证后台执行使用创建时快照。
                    runtime_config["autoAiAnalysisCondition"] = auto_ai_analysis_condition
                    automation_snapshot["autoAiEnabled"] = True
                    automation_snapshot["aiMcpEnabled"] = ai_mcp_enabled
                    automation_snapshot["aiAgentCode"] = ai_agent_code
                    automation_snapshot["aiProviderCode"] = ai_provider_code
                    automation_snapshot["autoAiAnalysisCondition"] = auto_ai_analysis_condition
                runtime_config["automationSnapshot"] = automation_snapshot
                stop_context = TicketSyncConfigService.match_auto_log_pull_stop_condition(ticket.status, config)
                store_mapping_ambiguous = bool(runtime_config.get("storeMappingAmbiguous"))
                store_mapping_candidates = runtime_config.get("storeMappingCandidates")
                if stop_context.get("matched"):
                    skip_reason = str(stop_context.get("reason") or "工单状态命中自动拉日志停止条件")
                    audit_detail = {
                        "reason": skip_reason,
                        "ticketStatus": stop_context.get("ticketStatus"),
                        "configuredStatusCodes": stop_context.get("condition", {}).get("statusCodes", []),
                        "cancelActiveRecords": bool(
                            stop_context.get("condition", {}).get("cancelActiveRecords")
                        ),
                        **runtime_config,
                    }
                    summary["logPullSkipReason"] = skip_reason
                    SyncStateUtil.mark_automation_step(
                        meta,
                        step="log_pull",
                        status="skipped",
                        detail=audit_detail,
                    )
                    if auto_ai_analysis:
                        ai_skip_reason = "工单状态命中自动拉日志停止条件，自动AI分析跳过"
                        summary["aiAnalysisSkipReason"] = ai_skip_reason
                        SyncStateUtil.mark_automation_step(
                            meta,
                            step="ai_analysis",
                            status="skipped",
                            detail={
                                "reason": ai_skip_reason,
                                "ticketStatus": stop_context.get("ticketStatus"),
                            },
                        )
                else:
                    missing_log_pull_fields: list[str] = []
                    if store_mapping_ambiguous:
                        # 同一商家和外部编码命中多个 org_no 时必须人工消歧，禁止静默提交任一门店。
                        missing_log_pull_fields.append("storeId(外部门店编码匹配到多个org_no)")
                    if not resolved_vendor_id:
                        missing_log_pull_fields.append("vendorId")
                    if not str(runtime_config.get("environment") or "").strip():
                        missing_log_pull_fields.append("environment")
                    if not resolved_store_id and not store_mapping_ambiguous:
                        missing_log_pull_fields.append("storeId")
                    elif resolved_store_id and not store_mapping_ambiguous:
                        # 按商家过滤后的门店中校验 org_no 是否匹配。
                        if resolved_vendor_id:
                            # 门店配置按环境隔离，使用运行时环境分组（group:item 的 group 部分）校验。
                            runtime_environment_group = str(
                                runtime_config.get("environment") or ""
                            ).strip().split(":", 1)[0].strip()
                            store_verified = TicketLogPullDao.verify_store_by_org_no(
                                db,
                                vendor_no=str(resolved_vendor_id),
                                org_no=resolved_store_id,
                                environment=runtime_environment_group,
                            )
                            if not store_verified:
                                missing_log_pull_fields.append("storeId(门店未匹配到正确的org_no)")
                    if not resolved_pos_no:
                        missing_log_pull_fields.append("posNo/SCO")
                    if not resolved_modify_time:
                        missing_log_pull_fields.append("modifyTime")
                    if missing_log_pull_fields:
                        skip_reason = (
                            "外部门店编码匹配到多个日志门店，无法自动选择"
                            if store_mapping_ambiguous
                            else f"自动拉日志参数不完整，缺少: {', '.join(missing_log_pull_fields)}"
                        )
                        audit_detail = {
                            "reason": skip_reason,
                            **runtime_config,
                        }
                        if store_mapping_ambiguous:
                            audit_detail["storeMappingCandidates"] = store_mapping_candidates or []
                        logger.warning(
                            f"自动拉日志跳过: ticket_no={sync_object.ticket_no}, "
                            f"ticket_id={ticket_id}, scene={sync_scene}, reason={skip_reason}, "
                            f"vendorId={resolved_vendor_id}, sourceStoreCode={runtime_config.get('sourceStoreCode')}, "
                            f"storeMappingCandidates={store_mapping_candidates or []}, "
                            f"runtime_config={runtime_config}"
                        )
                        summary["logPullSkipReason"] = skip_reason
                        if store_mapping_ambiguous:
                            summary["storeMappingCandidates"] = store_mapping_candidates or []
                        SyncStateUtil.mark_automation_step(
                            meta,
                            step="log_pull",
                            status="skipped",
                            detail=audit_detail,
                        )
                        TicketNotifyService.send_ticket_notification(
                            db,
                            ticket,
                            title="工单自动化结果通知",
                            status="failed",
                            message="自动日志拉取已跳过",
                            detail=skip_reason,
                            notify_config=notification_config,
                            stage="log_pull",
                        )
                        if auto_ai_analysis:
                            summary["aiAnalysisSkipReason"] = "自动拉日志未触发，自动AI分析跳过"
                            SyncStateUtil.mark_automation_step(
                                meta,
                                step="ai_analysis",
                                status="skipped",
                                detail={
                                    "reason": "自动拉日志参数不完整，跳过自动AI分析",
                                    "storeMappingCandidates": store_mapping_candidates or [],
                                },
                            )
                    else:
                        try:
                            create_model = TicketLogPullCreateModel.model_validate(runtime_config)
                            # 同参数决策矩阵：按同参数最新记录状态决定创建/等待/复用/静默跳过，
                            # 失败记录不再反复创建拉取与重复通知，进行中记录等待完成后由既有链路驱动。
                            decision = TicketLogPullAutomationDecisionService.decide(
                                db,
                                ticket_id,
                                create_model,
                                auto_ai_enabled=auto_ai_analysis,
                            )
                            if decision.action == "create":
                                log_result = TicketLogPullService.create_log_pull_services(
                                    db,
                                    ticket_id,
                                    create_model,
                                    current_user,
                                    pull_source="automation",
                                    pull_source_scene=sync_scene,
                                )
                                if log_result.is_success:
                                    summary["logPull"] = log_result.result
                                    SyncStateUtil.mark_automation_step(
                                        meta,
                                        step="log_pull",
                                        status="submitted",
                                        detail={"runtimeConfig": runtime_config, "result": log_result.result},
                                    )
                                    if auto_ai_analysis:
                                        SyncStateUtil.mark_automation_step(
                                            meta,
                                            step="ai_analysis",
                                            status="queued",
                                            detail={"via": "log_pull_auto_ai", "agentCode": ai_agent_code},
                                        )
                                else:
                                    summary["logPullError"] = log_result.message
                                    SyncStateUtil.mark_automation_step(
                                        meta,
                                        step="log_pull",
                                        status="failed",
                                        error=log_result.message,
                                    )
                                    TicketNotifyService.send_ticket_notification(
                                        db,
                                        ticket,
                                        title="工单自动化结果通知",
                                        status="failed",
                                        message="自动日志拉取任务创建失败",
                                        detail=log_result.message,
                                        notify_config=notification_config,
                                        stage="log_pull",
                                    )
                            elif decision.action == "wait":
                                # 同参数记录拉取中：不创建、不通知，留痕后等待既有链路完成
                                summary["logPullSkipReason"] = decision.reason
                                SyncStateUtil.mark_automation_step(
                                    meta,
                                    step="log_pull",
                                    status="skipped",
                                    detail={"reason": decision.reason, **decision.detail},
                                )
                                TicketLogPullAutomationDecisionService.record_skip_event(
                                    db,
                                    ticket_id=ticket_id,
                                    decision=decision,
                                    sync_scene=sync_scene,
                                )
                                if auto_ai_analysis:
                                    summary["aiAnalysisSkipReason"] = "同参数日志拉取仍在进行中，完成后自动触发AI分析"
                                    SyncStateUtil.mark_automation_step(
                                        meta,
                                        step="ai_analysis",
                                        status="skipped",
                                        detail={"reason": "同参数日志拉取仍在进行中，等待完成后由拉取链路触发"},
                                    )
                            elif decision.action == "reuse":
                                # 复用成功记录：不重复拉取，按记录级 AI 任务决定是否触发分析
                                summary["logPull"] = {
                                    "recordId": str(decision.record_id),
                                    "status": decision.record_status or "success",
                                    "reused": True,
                                }
                                summary["logPullSkipReason"] = decision.reason
                                SyncStateUtil.mark_automation_step(
                                    meta,
                                    step="log_pull",
                                    status="skipped",
                                    detail={"reason": decision.reason, **decision.detail},
                                )
                                if decision.analyze_existing:
                                    # 复用记录可能是他人手工创建且未勾选自动AI的记录，
                                    # 开关/条件/Agent/Provider/MCP 以本次自动化场景配置为准，避免被复用记录快照误跳过。
                                    ai_result = TicketLogPullService.trigger_auto_ai_analysis(
                                        db,
                                        decision.record_id,
                                        force_enabled=True,
                                        condition_override=auto_ai_analysis_condition,
                                        agent_code_override=ai_agent_code,
                                        provider_code_override=ai_provider_code,
                                        mcp_enabled_override=bool(log_pull_defaults.get("aiMcpEnabled")),
                                    )
                                    cls.apply_auto_ai_result(meta, summary, ai_result)
                                elif auto_ai_analysis:
                                    skip_reason = "复用的成功记录已有AI分析任务，跳过重复分析"
                                    summary["aiAnalysisSkipReason"] = skip_reason
                                    SyncStateUtil.mark_automation_step(
                                        meta,
                                        step="ai_analysis",
                                        status="skipped",
                                        detail={"reason": skip_reason, **decision.detail},
                                    )
                            else:
                                # skip_failed：同参数最新记录已失败，静默跳过（不创建、不AI、不通知）
                                summary["logPullSkipReason"] = decision.reason
                                SyncStateUtil.mark_automation_step(
                                    meta,
                                    step="log_pull",
                                    status="skipped",
                                    detail={"reason": decision.reason, **decision.detail},
                                )
                                if auto_ai_analysis:
                                    summary["aiAnalysisSkipReason"] = "同参数日志拉取记录已失败，自动AI分析跳过"
                                    SyncStateUtil.mark_automation_step(
                                        meta,
                                        step="ai_analysis",
                                        status="skipped",
                                        detail={"reason": "同参数拉取记录已失败，不触发AI分析", **decision.detail},
                                    )
                                TicketLogPullAutomationDecisionService.record_skip_event(
                                    db,
                                    ticket_id=ticket_id,
                                    decision=decision,
                                    sync_scene=sync_scene,
                                )
                        except Exception as exc:
                            summary["logPullError"] = str(exc)
                            SyncStateUtil.mark_automation_step(meta, step="log_pull", status="failed", error=str(exc))
                            TicketNotifyService.send_ticket_notification(
                                db,
                                ticket,
                                title="工单自动化结果通知",
                                status="failed",
                                message="自动日志拉取任务创建异常",
                                detail=str(exc),
                                notify_config=notification_config,
                                stage="log_pull",
                            )
            elif auto_ai_analysis:
                condition_skip = TicketAutoAiAnalysisConditionService.check_conditions(
                    db, ticket, auto_ai_analysis_condition
                )
                if condition_skip:
                    skip_reason, skip_detail = condition_skip
                    summary["aiAnalysisSkipReason"] = skip_reason
                    logger.info(
                        f"工单[{ticket_id}]同步自动AI分析跳过 | reason={skip_reason}, detail={skip_detail}"
                    )
                    SyncStateUtil.mark_automation_step(
                        meta,
                        step="ai_analysis",
                        status="skipped",
                        detail={"reason": skip_reason, **skip_detail},
                    )
                else:
                    latest_success_record = TicketLogPullDao.get_latest_success_record_by_ticket_id(db, ticket_id)
                    if latest_success_record:
                        # 最近成功记录同样可能是手工创建且未勾选自动AI的记录，覆盖参数保证自动化场景配置生效。
                        ai_result = TicketLogPullService.trigger_auto_ai_analysis(
                            db,
                            latest_success_record.id,
                            force_enabled=auto_ai_analysis,
                            condition_override=auto_ai_analysis_condition,
                            agent_code_override=ai_agent_code,
                            provider_code_override=ai_provider_code,
                            mcp_enabled_override=bool(log_pull_defaults.get("aiMcpEnabled")),
                        )
                        cls.apply_auto_ai_result(meta, summary, ai_result)
                    else:
                        reason = "缺少成功日志记录，跳过自动 AI"
                        summary["aiAnalysisSkipReason"] = reason
                        SyncStateUtil.mark_automation_step(
                            meta, step="ai_analysis", status="skipped", detail={"reason": reason}
                        )
                        TicketNotifyService.send_ticket_notification(
                            db,
                            ticket,
                            title="工单自动化结果通知",
                            status="failed",
                            message="自动 AI 分析已跳过",
                            detail=reason,
                            notify_config=notification_config,
                            stage="ai_analysis",
                        )

        except Exception as exc:
            SyncStateUtil.mark_automation_step(meta, step="automation", status="failed", error=str(exc))
            logger.exception(f"工单[{ticket_id}]同步自动化执行异常: {exc}")
            TicketNotifyService.send_ticket_notification(
                db,
                ticket,
                title="工单自动化结果通知",
                status="failed",
                message="同步后自动化执行异常",
                detail=str(exc),
                notify_config=notification_config,
                stage="automation",
            )
        finally:
            ticket = TicketDao.get_ticket_by_id_sync(db, ticket_id)
            extra_data = dict(ticket.extra_data or {}) if ticket and isinstance(ticket.extra_data, dict) else {}
            extra_data = TicketSyncPayloadService.attach_meta(extra_data, meta)
            TicketDao.update_ticket_sync(
                db,
                ticket_id,
                {
                    "extra_data": extra_data,
                    "update_by": _user_name(current_user),
                    "update_time": datetime.now(),
                },
            )
            db.commit()
        return summary

    @classmethod
    def _apply_module_update_with_guard(
        cls,
        ticket: Ticket,
        *,
        detected_module_id: int | None,
        detected_module_code: str,
        detected_module_name: str,
        module_mapping_result: ModuleMappingResult | None,
    ) -> dict[str, Any]:
        """
        识别步模块三字段更新组装（含优先级守卫，2026-12-13）。

        模块优先级：字典命中 > AI 分类回填 > 原始透传文本。判定口径：
        ① 本次 detected 为字典精确命中（resolved/mapped 任一解析出记录）→ 优先级最高，
           允许覆盖 AI 值与透传文本（映射规则变更后的纠错语义）；
        ② 现值为 AI 归类（classification_source='ai' 且 module_name 非空，含 module_id
           空的扩展候选名快照）且本次 detected 非字典命中 → 跳过覆盖，保留 AI 成果；
        ③ 现值为透传文本（无 AI 归类）→ 照常覆盖（维持旧口径）。

        :param ticket: 库内工单对象（读取现值与 classification_source）。
        :param detected_module_id: detected 的 moduleId（SyncUtil.safe_int 后值）。
        :param detected_module_code: detected 的 moduleCode（已 strip）。
        :param detected_module_name: detected 的 moduleName（已 strip）。
        :param module_mapping_result: detected 的 moduleMappingResult（对象或 None）。
        :return: 需要写库的模块字段 dict（空 dict = 守卫拦截或无变化）。
        """
        current_module_id = ticket.module_id
        current_module_code = str(getattr(ticket, "module_code", "") or "").strip()
        current_module_name = str(ticket.module_name or "").strip()

        # 本次 detected 是否字典精确命中：moduleMappingResult 的 resolved/mapped
        # 任一解析出记录即视为命中（matched_by 含 unresolved/空 的均为未命中）。
        detected_resolved_id = None
        if isinstance(module_mapping_result, ModuleMappingResult):
            detected_resolved_id = (
                module_mapping_result.resolved_module_id
                if module_mapping_result.resolved_module_id is not None
                else (module_mapping_result.mapped_module_id if module_mapping_result.mapping_matched else None)
            )
        detected_is_dict_hit = detected_resolved_id is not None or detected_module_id is not None

        module_changed = False
        if detected_module_id is not None and detected_module_id != current_module_id:
            module_changed = True
        if detected_module_code and detected_module_code != current_module_code:
            module_changed = True
        if detected_module_name and detected_module_name != current_module_name:
            module_changed = True
        if not module_changed:
            return {}

        # 守卫：现值已是字典命中或 AI 归类，且本次 detected 非字典命中时，
        # 识别步的兜底文本不得倒退覆盖。
        if not detected_is_dict_hit:
            current_is_dict_hit = current_module_id is not None
            current_is_ai_classified = (
                str(getattr(ticket, "classification_source", "") or "").strip() == "ai"
                and bool(current_module_name)
            )
            if current_is_dict_hit or current_is_ai_classified:
                logger.info(
                    f"识别步模块覆盖守卫生效跳过: ticket_id={getattr(ticket, 'ticket_id', '-')}, "
                    f"current=({current_module_id!r},{current_module_name!r},"
                    f"classification={getattr(ticket, 'classification_source', '')!r}), "
                    f"detected=({detected_module_id!r},{detected_module_name!r}), "
                    f"reason=现值为字典命中/AI归类，识别兜底文本不倒退覆盖"
                )
                return {}
        return {
            "module_id": detected_module_id,
            "module_code": detected_module_code,
            "module_name": detected_module_name,
        }
