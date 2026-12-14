"""
工单字段映射与人员解析服务：外部字段到内部字段的映射匹配、项目/模块/供应商/门店/状态解析、人员分配识别。
从 TicketSyncService 中提取。
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Any

from sqlalchemy import func
from sqlalchemy.orm import Session

from module_hrm.entity.do.module_do import HrmModule
from module_hrm.entity.do.project_do import HrmProject
from module_hrm.enums.enums import QtrDataStatusEnum
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.do.ticket_log_pull_do import TicketLogPullProjectVendorMap, TicketLogPullStoreConfig
from modules.ticket.entity.vo.ticket_vo import TicketExternalSyncUpsertModel
from modules.ticket.enums.ticket_enums import TicketStatus
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.util.sync_util import SyncUtil
from utils.log_util import logger


@dataclass(frozen=True)
class ModuleMappingResult:
    """
    模块映射匹配结果，包含映射规则和最终解析信息。
    用于同步入库时原子写入 module_id/module_code/module_name 三个字段。
    """

    mapping_matched: bool = False
    """是否命中映射规则。"""
    mapped_module_id: int | None = None
    """映射规则中配置的 moduleId。"""
    mapped_module_code: str = ""
    """映射规则中配置的 moduleCode。"""
    mapped_module_name: str = ""
    """映射规则中配置的 moduleName。"""
    resolved_module_id: int | None = None
    """最终查到 hrm_module 表的模块 ID。"""
    resolved_module_code: str = ""
    """最终查到 hrm_module 表的模块 Code。"""
    resolved_module_name: str = ""
    """最终查到 hrm_module 表的模块名称。"""
    matched_by: str = ""
    """匹配方式：mapping_moduleId/mapping_moduleCode/mapping_moduleName/direct_code/direct_name。"""

    def to_payload(self) -> dict[str, Any]:
        """转换为可写入 JSON 字段的稳定审计结构。"""
        return {
            "mappingMatched": self.mapping_matched,
            "mappedModuleId": self.mapped_module_id,
            "mappedModuleCode": self.mapped_module_code,
            "mappedModuleName": self.mapped_module_name,
            "resolvedModuleId": self.resolved_module_id,
            "resolvedModuleCode": self.resolved_module_code,
            "resolvedModuleName": self.resolved_module_name,
            "matchedBy": self.matched_by,
        }


class TicketSyncFieldMappingService:
    """工单外部字段映射与人员解析。"""

    @classmethod
    def extract_external_mapping_fields(cls, sync_object: TicketExternalSyncUpsertModel) -> dict[str, str]:
        """
        提取外部同步字段映射上下文。
        :param sync_object: 外部同步模型
        :return: 字段映射字典
        """
        raw_payload = sync_object.raw_payload if isinstance(sync_object.raw_payload, dict) else {}
        extra_data = sync_object.extra_data if isinstance(sync_object.extra_data, dict) else {}
        mapping_payload = (
            extra_data.get("external_field_mapping")
            if isinstance(extra_data.get("external_field_mapping"), dict)
            else {}
        )
        ticket_vender = str(
            SyncUtil.payload_field_value(
                raw_payload,
                "ticketVender",
                "ticket_vender",
                default=SyncUtil.payload_field_value(mapping_payload, "ticketVender", "ticket_vender", default=""),
            )
            or ""
        ).strip()
        ticket_modle = str(
            SyncUtil.payload_field_value(
                raw_payload,
                "ticketModle",
                "ticket_modle",
                default=SyncUtil.payload_field_value(mapping_payload, "ticketModle", "ticket_modle", default=""),
            )
            or ""
        ).strip()
        ticket_status = str(
            SyncUtil.payload_field_value(
                raw_payload,
                "ticketStatus",
                "ticket_status",
                default=SyncUtil.payload_field_value(raw_payload, "status", "status", default=""),
            )
            or ""
        ).strip()
        # AI提取的门店作为兜底，优先级：raw_payload > mapping_payload > AI提取
        ai_extract_payload = extra_data.get("_ai_extract") if isinstance(extra_data.get("_ai_extract"), dict) else {}
        ai_store = str(ai_extract_payload.get("store") or "").strip() if isinstance(ai_extract_payload, dict) else ""
        ticket_store = str(
            SyncUtil.payload_field_value(
                raw_payload,
                "ticketStore",
                "ticket_store",
                default=SyncUtil.payload_field_value(
                    raw_payload,
                    "storeInfo",
                    "store_info",
                    default=SyncUtil.payload_field_value(
                        raw_payload,
                        "storeId",
                        "store_id",
                        default=SyncUtil.payload_field_value(
                            mapping_payload,
                            "ticketStore",
                            default=ai_store,
                        ),
                    ),
                ),
            )
            or ""
        ).strip()
        ticket_assignee = str(
            SyncUtil.payload_field_value(
                raw_payload,
                "ticketAssignee",
                "ticket_assignee",
                default=SyncUtil.payload_field_value(
                    raw_payload,
                    "currentAssigneeName",
                    "current_assignee_name",
                    default="",
                ),
            )
            or ""
        ).strip()
        current_assignee = str(
            SyncUtil.payload_field_value(
                raw_payload,
                "currentAssigneeName",
                "current_assignee_name",
                default=SyncUtil.payload_field_value(
                    mapping_payload,
                    "currentAssigneeName",
                    "current_assignee_name",
                    default=ticket_assignee,
                ),
            )
            or ""
        ).strip()
        ticket_assignee_email = str(
            SyncUtil.payload_field_value(
                raw_payload,
                "ticketAssigneeEmail",
                "ticket_assignee_email",
                default=SyncUtil.payload_field_value(
                    raw_payload,
                    "currentAssigneeEmail",
                    "current_assignee_email",
                    default=SyncUtil.payload_field_value(
                        raw_payload,
                        "assigneeEmail",
                        "assignee_email",
                        default=SyncUtil.payload_field_value(
                            mapping_payload,
                            "ticketAssigneeEmail",
                            "ticket_assignee_email",
                            default="",
                        ),
                    ),
                ),
            )
            or ""
        ).strip()
        current_assignee_email = str(
            SyncUtil.payload_field_value(
                raw_payload,
                "currentAssigneeEmail",
                "current_assignee_email",
                default=SyncUtil.payload_field_value(
                    mapping_payload,
                    "currentAssigneeEmail",
                    "current_assignee_email",
                    default=ticket_assignee_email,
                ),
            )
            or ""
        ).strip()
        reporter_email = str(
            SyncUtil.payload_field_value(
                raw_payload,
                "reporterEmail",
                "reporter_email",
                default=SyncUtil.payload_field_value(
                    mapping_payload,
                    "reporterEmail",
                    "reporter_email",
                    default="",
                ),
            )
            or ""
        ).strip()
        internal_owner = str(
            SyncUtil.payload_field_value(
                raw_payload,
                "internalOwner",
                "internal_owner",
                default=SyncUtil.payload_field_value(
                    raw_payload,
                    "internalOwnerName",
                    "internal_owner_name",
                    default=SyncUtil.payload_field_value(
                        mapping_payload,
                        "internalOwner",
                        "internal_owner",
                        default=SyncUtil.payload_field_value(
                            mapping_payload,
                            "internalOwnerName",
                            "internal_owner_name",
                            default="",
                        ),
                    ),
                ),
            )
            or ""
        ).strip()
        internal_owner_email = str(
            SyncUtil.payload_field_value(
                raw_payload,
                "internalOwnerEmail",
                "internal_owner_email",
                default=SyncUtil.payload_field_value(
                    mapping_payload,
                    "internalOwnerEmail",
                    "internal_owner_email",
                    default="",
                ),
            )
            or ""
        ).strip()
        ticket_pos = str(
            SyncUtil.payload_field_value(
                raw_payload,
                "ticketPos",
                "ticket_pos",
                default=SyncUtil.payload_field_value(
                    raw_payload,
                    "posNo",
                    "pos_no",
                    default=SyncUtil.payload_field_value(
                        raw_payload,
                        "posId",
                        "pos_id",
                        default=SyncUtil.payload_field_value(mapping_payload, "ticketPos", "ticket_pos", default=""),
                    ),
                ),
            )
            or ""
        ).strip()
        ticket_sco = str(
            SyncUtil.payload_field_value(
                raw_payload,
                "ticketSco",
                "ticket_sco",
                default=SyncUtil.payload_field_value(
                    raw_payload,
                    "scoNo",
                    "sco_no",
                    default=SyncUtil.payload_field_value(
                        raw_payload,
                        "scoId",
                        "sco_id",
                        default=SyncUtil.payload_field_value(mapping_payload, "ticketSco", "ticket_sco", default=""),
                    ),
                ),
            )
            or ""
        ).strip()
        # 一线人员姓名/邮箱（内部标准字段）：来源为字段映射产出（firstLineAssigneeName/Email），
        # 与 reporterName 解耦——reporterName 是外部报告人原始文本，一线归属由映射或规则决定。
        first_line_name = str(
            SyncUtil.payload_field_value(
                raw_payload,
                "firstLineAssigneeName",
                "first_line_assignee_name",
                default=SyncUtil.payload_field_value(
                    mapping_payload,
                    "firstLineAssigneeName",
                    "first_line_assignee_name",
                    default="",
                ),
            )
            or ""
        ).strip()
        first_line_email = str(
            SyncUtil.payload_field_value(
                raw_payload,
                "firstLineAssigneeEmail",
                "first_line_assignee_email",
                default=SyncUtil.payload_field_value(
                    mapping_payload,
                    "firstLineAssigneeEmail",
                    "first_line_assignee_email",
                    default="",
                ),
            )
            or ""
        ).strip()
        return {
            "ticketVender": ticket_vender,
            "ticketModle": ticket_modle,
            "ticketStatus": ticket_status,
            "ticketStore": ticket_store,
            "ticketAssignee": ticket_assignee,
            "ticketAssigneeEmail": ticket_assignee_email,
            "currentAssigneeName": current_assignee,
            "currentAssigneeEmail": current_assignee_email,
            "reporterEmail": reporter_email,
            "internalOwner": internal_owner,
            "internalOwnerEmail": internal_owner_email,
            "ticketPos": ticket_pos,
            "ticketSco": ticket_sco,
            "firstLineAssigneeName": first_line_name,
            "firstLineAssigneeEmail": first_line_email,
        }

    @classmethod
    def has_incoming_project_value(
        cls,
        sync_object: TicketExternalSyncUpsertModel,
        detected: dict[str, Any] | None,
    ) -> bool:
        """
        判断本次同步是否携带项目归属字段，用于决定更新场景是否允许覆盖旧项目。
        :param sync_object: 外部同步模型
        :param detected: 字段识别结果
        :return: 本次同步存在项目ID或项目文本时返回 True
        """
        external_fields = cls.extract_external_mapping_fields(sync_object)
        return any(
            str(value or "").strip()
            for value in (
                (detected or {}).get("projectId"),
                (detected or {}).get("projectName"),
                getattr(sync_object, "project_id", None),
                getattr(sync_object, "project_code", None),
                getattr(sync_object, "project_name", None),
                getattr(sync_object, "merchant_name", None),
                external_fields.get("ticketVender"),
            )
        )

    @classmethod
    def has_incoming_module_value(
        cls,
        sync_object: TicketExternalSyncUpsertModel,
        detected: dict[str, Any] | None,
    ) -> bool:
        """
        判断本次同步是否携带模块归属字段，用于决定更新场景是否允许覆盖旧模块。
        :param sync_object: 外部同步模型
        :param detected: 字段识别结果
        :return: 本次同步存在模块ID或模块文本时返回 True
        """
        external_fields = cls.extract_external_mapping_fields(sync_object)
        return any(
            str(value or "").strip()
            for value in (
                (detected or {}).get("moduleId"),
                (detected or {}).get("moduleName"),
                getattr(sync_object, "module_id", None),
                getattr(sync_object, "module_code", None),
                getattr(sync_object, "module_name", None),
                external_fields.get("ticketModle"),
            )
        )

    @classmethod
    def match_mapping_by_type(cls, field_value: str, mappings: Any) -> dict[str, Any] | None:
        """
        按条目 matchType 匹配映射配置（exact 精确 / prefix 开头为 / contains 包含）。

        实现过程：条目可携带 matchType 字段声明匹配方式，缺省 exact 精确等值
        （兼容存量配置行为不变）；值与关键词统一小写去空白后比较，首个命中的
        条目返回。适用外部值为"前缀-后缀"形态（如 SG Site 的 SGCS-SSC/门店名）
        无法逐值枚举的场景。

        :param field_value: 外部字段值。
        :param mappings: 映射配置列表（条目含 keywords/matchType）。
        :return: 命中的映射对象；无命中返回 None。
        """
        target = str(field_value or "").strip().lower()
        if not target or not isinstance(mappings, list):
            return None
        for mapping in mappings:
            if not isinstance(mapping, dict):
                continue
            match_type = str(mapping.get("matchType") or "exact").strip().lower()
            if match_type not in {"exact", "prefix", "contains"}:
                match_type = "exact"
            for keyword in cls.mapping_keywords(mapping):
                keyword_text = str(keyword).strip().lower()
                if not keyword_text:
                    continue
                if (
                    (match_type == "exact" and target == keyword_text)
                    or (match_type == "prefix" and target.startswith(keyword_text))
                    or (match_type == "contains" and keyword_text in target)
                ):
                    return mapping
        return None

    @classmethod
    def match_mapping_exact(cls, field_value: str, mappings: Any) -> dict[str, Any] | None:
        """
        按完整关键字做精确映射，不进行模糊猜测。
        :param field_value: 外部字段值
        :param mappings: 映射配置列表
        :return: 命中的映射对象
        """
        target = str(field_value or "").strip().lower()
        if not target or not isinstance(mappings, list):
            return None
        for mapping in mappings:
            if not isinstance(mapping, dict):
                continue
            keywords = cls.mapping_keywords(mapping)
            if target in keywords:
                return mapping
        return None

    @classmethod
    def match_mapping_contains(cls, field_value: str, mappings: Any) -> dict[str, Any] | None:
        """
        按关键字匹配映射配置（保持历史“包含”语义的精确等值实现：外部字段值归一化后
        与任意关键词完全相等即命中，不做模糊猜测）。
        :param field_value: 外部字段值
        :param mappings: 映射配置列表
        :return: 命中的映射对象
        """
        target = str(field_value or "").strip().lower()
        if not target or not isinstance(mappings, list):
            return None
        for mapping in mappings:
            if not isinstance(mapping, dict):
                continue
            keywords = cls.mapping_keywords(mapping)
            if target in keywords:
                return mapping
        return None

    @classmethod
    def resolve_project_by_ticket_vender(
        cls,
        db: Session,
        *,
        ticket_vender: str,
        project_mappings: list[dict[str, Any]],
    ) -> tuple[HrmProject | None, str]:
        """
        按 ticketVender 匹配所属项目与项目名称。
        :param db: 数据库会话
        :param ticket_vender: 外部商家文本
        :param project_mappings: 项目映射配置
        :return: (项目对象, 项目名称)
        """
        vendor_text = str(ticket_vender or "").strip()
        if not vendor_text:
            return None, ""
        # matchType 支持 exact/prefix/contains（缺省 exact 兼容存量），适配
        # "前缀-后缀"形态外部值（如 SG Site）无法逐值枚举的场景
        matched_mapping = cls.match_mapping_by_type(vendor_text, project_mappings)
        if isinstance(matched_mapping, dict):
            project_id = SyncUtil.safe_int(
                matched_mapping.get("projectId") or matched_mapping.get("project_id") or matched_mapping.get("id")
            )
            project_code = str(matched_mapping.get("projectCode") or matched_mapping.get("project_code") or "").strip()
            project_name = str(matched_mapping.get("projectName") or matched_mapping.get("project_name") or "").strip()
            query = db.query(HrmProject).filter(
                HrmProject.status == QtrDataStatusEnum.normal.value,
                HrmProject.del_flag == "0",
            )
            if project_id:
                project = query.filter(HrmProject.project_id == project_id).first()
                if project:
                    return project, str(project.project_name or "").strip()
            if project_code:
                project = query.filter(HrmProject.project_code == project_code).first()
                if project:
                    return project, str(project.project_name or "").strip()
            if project_name:
                project = query.filter(func.lower(HrmProject.project_name) == project_name.lower()).first()
                if project:
                    return project, str(project.project_name or "").strip()
                return None, project_name

        # 向后兼容：若商户编号本身可直接匹配项目商家映射表，则仍可命中项目。
        project_vendor_row = (
            db.query(TicketLogPullProjectVendorMap)
            .filter(TicketLogPullProjectVendorMap.vender_no == vendor_text)
            .order_by(TicketLogPullProjectVendorMap.modifid.desc(), TicketLogPullProjectVendorMap.id.desc())
            .first()
        )
        if not project_vendor_row:
            return None, ""
        project = (
            db.query(HrmProject)
            .filter(
                HrmProject.project_id == project_vendor_row.project_id,
                HrmProject.status == QtrDataStatusEnum.normal.value,
                HrmProject.del_flag == "0",
            )
            .first()
        )
        if project:
            return project, str(project.project_name or "").strip()
        return None, str(project_vendor_row.project_name or "").strip()

    @classmethod
    def resolve_module_by_ticket_modle(
        cls,
        db: Session,
        *,
        ticket_modle: str,
        project_id: int | None,
        module_mappings: list[dict[str, Any]],
    ) -> ModuleMappingResult:
        """
        按 ticketModle 匹配所属模块，返回完整的映射匹配结果。

        匹配优先级：
        1. 在 moduleMappings 中按关键字匹配（支持 projectId 项目隔离）
        2. 命中映射后按 moduleId → moduleCode → moduleName 查 hrm_module 表
        3. 映射未命中时直接用 module_code / module_name 精确匹配 hrm_module 表

        :param db: 数据库会话
        :param ticket_modle: 外部模块字段
        :param project_id: 已匹配项目ID
        :param module_mappings: 模块映射配置
        :return: ModuleMappingResult，包含映射规则和最终解析信息
        """
        module_text = str(ticket_modle or "").strip()
        if not module_text:
            return ModuleMappingResult()

        # 第一步：在 moduleMappings 中按关键字匹配，支持 projectId 项目隔离
        matched_mapping = cls._match_module_mapping_with_project(module_text, module_mappings, project_id)
        mapping_matched = matched_mapping is not None

        mapped_module_id = SyncUtil.safe_int(
            (matched_mapping or {}).get("moduleId") or (matched_mapping or {}).get("module_id")
        )
        mapped_module_code = str(
            (matched_mapping or {}).get("moduleCode") or (matched_mapping or {}).get("module_code") or ""
        ).strip()
        mapped_module_name = str(
            (matched_mapping or {}).get("moduleName") or (matched_mapping or {}).get("module_name") or ""
        ).strip()

        # 第二步：命中映射 → 按 moduleId → moduleCode → moduleName 查 hrm_module 表
        if mapping_matched:
            query = db.query(HrmModule).filter(HrmModule.status == QtrDataStatusEnum.normal.value)
            if project_id:
                query = query.filter(HrmModule.project_id == project_id)

            resolved = None
            matched_by = ""
            if mapped_module_id:
                resolved = query.filter(HrmModule.module_id == mapped_module_id).first()
                if resolved:
                    matched_by = "mapping_moduleId"
            if not resolved and mapped_module_code:
                resolved = query.filter(func.lower(HrmModule.module_code) == mapped_module_code.lower()).first()
                if resolved:
                    matched_by = "mapping_moduleCode"
            if not resolved and mapped_module_name:
                resolved = query.filter(func.lower(HrmModule.module_name) == mapped_module_name.lower()).first()
                if resolved:
                    matched_by = "mapping_moduleName"

            if resolved:
                return ModuleMappingResult(
                    mapping_matched=True,
                    mapped_module_id=mapped_module_id,
                    mapped_module_code=mapped_module_code,
                    mapped_module_name=mapped_module_name,
                    resolved_module_id=resolved.module_id,
                    resolved_module_code=str(resolved.module_code or "").strip(),
                    resolved_module_name=str(resolved.module_name or "").strip(),
                    matched_by=matched_by,
                )
            # 映射命中但查不到记录 → 返回映射规则值，resolved_* 为空
            return ModuleMappingResult(
                mapping_matched=True,
                mapped_module_id=mapped_module_id,
                mapped_module_code=mapped_module_code,
                mapped_module_name=mapped_module_name,
                resolved_module_id=None,
                resolved_module_code="",
                resolved_module_name="",
                matched_by="mapping_unresolved",
            )

        # 第三步：映射未命中 → 直接用 module_code / module_name 精确匹配 hrm_module 表
        query = db.query(HrmModule).filter(HrmModule.status == QtrDataStatusEnum.normal.value)
        if project_id:
            query = query.filter(HrmModule.project_id == project_id)

        resolved = query.filter(func.lower(HrmModule.module_code) == module_text.lower()).first()
        if resolved:
            return ModuleMappingResult(
                mapping_matched=False,
                resolved_module_id=resolved.module_id,
                resolved_module_code=str(resolved.module_code or "").strip(),
                resolved_module_name=str(resolved.module_name or "").strip(),
                matched_by="direct_code",
            )

        resolved = query.filter(func.lower(HrmModule.module_name) == module_text.lower()).first()
        if resolved:
            return ModuleMappingResult(
                mapping_matched=False,
                resolved_module_id=resolved.module_id,
                resolved_module_code=str(resolved.module_code or "").strip(),
                resolved_module_name=str(resolved.module_name or "").strip(),
                matched_by="direct_name",
            )

        # 完全未命中
        return ModuleMappingResult(matched_by="unmatched")

    @classmethod
    def _match_module_mapping_with_project(
        cls,
        module_text: str,
        module_mappings: list[dict[str, Any]],
        project_id: int | None,
    ) -> dict[str, Any] | None:
        """
        按关键字匹配 moduleMappings，支持 projectId 项目隔离校验。

        如果映射条目设置了 projectId，则要求与上下文 project_id 匹配才命中；
        没有设置 projectId 的条目向后兼容（不做项目校验）。

        :param module_text: 外部模块文本
        :param module_mappings: 模块映射配置列表
        :param project_id: 上下文项目ID
        :return: 命中的映射条目，无命中返回 None
        """
        target = str(module_text or "").strip()
        if not target or not isinstance(module_mappings, list):
            return None
        # keywords 经 SyncUtil.normalize_keywords 归一化后已统一小写，此处 target 必须同步小写比较，
        # 否则大小写不一致会导致映射永远无法命中（module_id/module_code 全部落空）。
        target_lower = target.lower()
        for mapping in module_mappings:
            if not isinstance(mapping, dict):
                continue
            # projectId 项目隔离校验：映射条目有 projectId 时要求匹配
            mapping_project_id = SyncUtil.safe_int(mapping.get("projectId") or mapping.get("project_id"))
            if mapping_project_id is not None and mapping_project_id != project_id:
                continue
            keywords = cls.mapping_keywords(mapping)
            if target_lower in keywords:
                return mapping
        return None

    @classmethod
    def resolve_status_by_external_value(
        cls,
        *,
        status_text: str,
        status_mappings: list[dict[str, Any]],
    ) -> str:
        """
        按显式外部状态字段匹配本地状态，不做模糊猜测。
        :param status_text: 外部状态值
        :param status_mappings: 状态映射配置
        :return: 本地状态编码或原始状态值
        """
        source_status = str(status_text or "").strip()
        if not source_status:
            return ""
        status_map = {
            "pending": TicketStatus.PENDING.value,
            "processing": TicketStatus.PROCESSING.value,
            "wait_user": TicketStatus.WAIT_USER.value,
            "wait_dev": TicketStatus.WAIT_DEV.value,
            "wait_release": TicketStatus.WAIT_RELEASE.value,
            "wait_verify": TicketStatus.WAIT_VERIFY.value,
            "resolved": TicketStatus.RESOLVED.value,
            "closed": TicketStatus.CLOSED.value,
            "rejected": TicketStatus.REJECTED.value,
            "non_problem": TicketStatus.NON_PROBLEM.value,
            "design_as_expected": TicketStatus.DESIGN_AS_EXPECTED.value,
            "user_misoperation": TicketStatus.USER_MISOPERATION.value,
            "duplicated": TicketStatus.DUPLICATED.value,
        }
        matched_mapping = cls.match_mapping_exact(source_status, status_mappings)
        status_candidate = source_status
        if isinstance(matched_mapping, dict):
            status_candidate = str(
                matched_mapping.get("status")
                or matched_mapping.get("ticketStatus")
                or matched_mapping.get("statusCode")
                or matched_mapping.get("value")
                or source_status
            ).strip()
        return status_map.get(status_candidate.lower(), status_candidate)

    @classmethod
    def resolve_vendor_by_ticket_vender(
        cls,
        *,
        ticket_vender: str,
        vendor_mappings: list[dict[str, Any]],
    ) -> tuple[int | None, str]:
        """
        按 ticketVender 解析日志拉取商家信息。
        :param ticket_vender: 外部商家文本
        :param vendor_mappings: 商家映射配置
        :return: (vendor_id, vendor_name)
        """
        vendor_text = str(ticket_vender or "").strip()
        if not vendor_text:
            return None, ""
        matched_mapping = cls.match_mapping_by_type(vendor_text, vendor_mappings)
        if isinstance(matched_mapping, dict):
            vendor_id = SyncUtil.safe_int(
                matched_mapping.get("vendorId") or matched_mapping.get("vendor_id") or matched_mapping.get("id")
            )
            vendor_name = str(matched_mapping.get("vendorName") or matched_mapping.get("vendor_name") or "").strip()
            if vendor_id:
                return vendor_id, vendor_name or vendor_text
        return None, vendor_text

    @classmethod
    def resolve_vendor_by_project(cls, db: Session, *, project_id: int | None) -> int | None:
        """
        按项目映射配置回退解析商家ID。
        :param db: 数据库会话
        :param project_id: 项目ID
        :return: 商家ID，未命中返回 None
        """
        if not project_id:
            return None
        row = (
            db.query(TicketLogPullProjectVendorMap)
            .filter(TicketLogPullProjectVendorMap.project_id == project_id)
            .order_by(TicketLogPullProjectVendorMap.modifid.desc(), TicketLogPullProjectVendorMap.id.desc())
            .first()
        )
        if not row:
            return None
        return SyncUtil.safe_int(getattr(row, "vender_no", None))

    @classmethod
    def list_store_candidates_by_external_value(
        cls,
        db: Session,
        *,
        vendor_id: int | None,
        ticket_store: str,
        environment: str | None = None,
    ) -> list[dict[str, str]]:
        """
        查询商家下与外部门店编码匹配的全部有效候选。
        :param db: 数据库会话
        :param vendor_id: 已匹配商家ID
        :param ticket_store: 外部门店字段，通常对应 sap_org_no
        :param environment: 环境分组 key，传入时只匹配该环境的门店配置
        :return: 去重后的候选门店列表
        """
        store_text = str(ticket_store or "").strip()
        if not store_text or not vendor_id:
            return []
        query = db.query(TicketLogPullStoreConfig).filter(
            TicketLogPullStoreConfig.sap_org_no == store_text,
            TicketLogPullStoreConfig.vender_no == str(vendor_id),
        )
        resolved_environment = str(environment or "").strip()
        if resolved_environment:
            query = query.filter(TicketLogPullStoreConfig.environment == resolved_environment)
        rows = query.order_by(TicketLogPullStoreConfig.modifid.desc(), TicketLogPullStoreConfig.id.desc()).all()
        candidates: list[dict[str, str]] = []
        seen_org_nos: set[str] = set()
        for row in rows:
            org_no = str(row.org_no or row.sap_org_no or "").strip()
            if not org_no or org_no in seen_org_nos:
                continue
            seen_org_nos.add(org_no)
            candidates.append(
                {
                    "orgNo": org_no,
                    "orgName": str(row.org_name or "").strip(),
                    "sapOrgNo": str(row.sap_org_no or store_text).strip(),
                }
            )
        return candidates

    @classmethod
    def resolve_store_by_external_value(
        cls,
        db: Session,
        *,
        vendor_id: int | None,
        ticket_store: str,
        environment: str | None = None,
    ) -> tuple[str, str]:
        """
        按商家ID + 外部门店字段（sap_org_no）匹配门店配置。

        2026-12-04 修正失败契约：匹配失败（无商家/候选非唯一）返回 ("", "") 而不是
        原值透传。历史版本失败时把门店原文塞进 store_id（store_code 空间），导致
        detect_fields 的级联提取补位条件 `if not store_id and ticket_store` 永假，
        门店级联提取从未执行（阿里云 SN 工单 36/36 拉日志跳过的根因之一）。
        原始门店文本保全口径不变：调用方经 external_field_mapping.ticketStore 快照
        与 log_pull_hints.sourceStoreCode 双落点留痕，payload 写入端已有
        store_mapping_matched 防护，未匹配时绝不会把原文写进 hints.storeId。

        :param db: 数据库会话
        :param vendor_id: 已匹配商家ID
        :param ticket_store: 外部门店字段
        :param environment: 环境分组 key，传入时只匹配该环境的门店配置
        :return: (store_id, store_name)；未匹配返回 ("", "")
        """
        store_text = str(ticket_store or "").strip()
        if not store_text:
            return "", ""
        if not vendor_id:
            return "", ""

        candidates = cls.list_store_candidates_by_external_value(
            db,
            vendor_id=vendor_id,
            ticket_store=store_text,
            environment=environment,
        )
        if len(candidates) != 1:
            return "", ""
        candidate = candidates[0]
        return candidate["orgNo"], candidate["orgName"]

    @classmethod
    def match_assignee_mapping_exact(cls, assignee_text: str, assignee_mappings: Any) -> dict[str, Any] | None:
        """
        按人员名称做完整匹配（不支持模糊包含）。
        :param assignee_text: 外部处理人文本
        :param assignee_mappings: 处理人映射配置
        :return: 命中的映射对象
        """
        target = str(assignee_text or "").strip().lower()
        if not target or not isinstance(assignee_mappings, list):
            return None
        for mapping in assignee_mappings:
            if not isinstance(mapping, dict):
                continue
            candidates = cls.mapping_keywords(mapping)
            candidates.extend(
                SyncUtil.normalize_keywords(
                    [
                        mapping.get("userName"),
                        mapping.get("user_name"),
                        mapping.get("name"),
                        mapping.get("email"),
                    ]
                )
            )
            if any(target == candidate for candidate in candidates if candidate):
                return mapping
        return None

    @classmethod
    def resolve_assignee_by_external_value(
        cls,
        db: Session,
        *,
        assignee_text: str,
        assignee_mappings: list[dict[str, Any]],
    ) -> tuple[int | None, str]:
        """
        按显式处理人字段匹配本地用户，不做包含式猜测。
        :param db: 数据库会话
        :param assignee_text: 外部处理人字段
        :param assignee_mappings: 处理人映射配置
        :return: (处理人ID, 处理人名称)
        """
        from module_admin.entity.do.user_do import SysUser

        source_text = str(assignee_text or "").strip()
        matched_mapping = cls.match_assignee_mapping_exact(source_text, assignee_mappings)
        mapped_user_id = SyncUtil.safe_int(
            (matched_mapping or {}).get("userId")
            or (matched_mapping or {}).get("user_id")
            or (matched_mapping or {}).get("assigneeId")
        )
        mapped_email = str((matched_mapping or {}).get("email") or "").strip()
        mapped_user_name = str(
            (matched_mapping or {}).get("userName")
            or (matched_mapping or {}).get("user_name")
            or (matched_mapping or {}).get("name")
            or source_text
        ).strip()
        if mapped_user_id:
            user = (
                db.query(SysUser)
                .filter(
                    SysUser.user_id == mapped_user_id,
                    SysUser.status == "0",
                    SysUser.del_flag == "0",
                )
                .first()
            )
            if user:
                # 显示名统一昵称优先：user_name 是登录名（如 panda），nick_name 才是对外展示名（如 熊杰）。
                return user.user_id, user.nick_name or user.user_name or mapped_user_name
        if mapped_email:
            user = (
                db.query(SysUser)
                .filter(
                    SysUser.status == "0",
                    SysUser.del_flag == "0",
                    func.lower(SysUser.email) == mapped_email.lower(),
                )
                .first()
            )
            if user:
                return user.user_id, user.nick_name or user.user_name or mapped_user_name
        if mapped_user_name:
            user = (
                db.query(SysUser)
                .filter(
                    SysUser.status == "0",
                    SysUser.del_flag == "0",
                    (SysUser.user_name == mapped_user_name) | (SysUser.nick_name == mapped_user_name),
                )
                .first()
            )
            if user:
                return user.user_id, user.nick_name or user.user_name or mapped_user_name
        if source_text:
            user = (
                db.query(SysUser)
                .filter(
                    SysUser.status == "0",
                    SysUser.del_flag == "0",
                    (
                        (SysUser.user_name == source_text)
                        | (SysUser.nick_name == source_text)
                        | (func.lower(SysUser.email) == source_text.lower())
                    ),
                )
                .first()
            )
            if user:
                return user.user_id, user.nick_name or user.user_name or source_text
        return None, mapped_user_name or source_text

    @classmethod
    def resolve_sys_user_by_email(cls, db: Session, email: str):
        """
        根据邮箱匹配本地系统用户。
        :param db: 数据库会话
        :param email: 邮箱地址
        :return: 系统用户对象或 None
        """
        from module_admin.entity.do.user_do import SysUser

        normalized_email = str(email or "").strip().lower()
        if not normalized_email:
            return None
        return (
            db.query(SysUser)
            .filter(
                SysUser.status == "0",
                SysUser.del_flag == "0",
                func.lower(SysUser.email) == normalized_email,
            )
            .first()
        )

    @classmethod
    def resolve_external_person_by_mapping_or_email(
        cls,
        db: Session,
        *,
        person_text: str,
        person_email: str,
        assignee_mappings: list[dict[str, Any]],
    ) -> tuple[int | None, str]:
        """
        外部推送人员先按显式映射表解析，再用多维表格邮箱匹配本地用户；失败时只保留名称。

        名称口径：始终使用外部系统传入的原始名称，禁止用内部昵称覆盖（外部名称方便识别，
        内部昵称可自定义漂移）；仅当外部名称为空且邮箱匹配到本地用户时，才用内部昵称补名称。
        匹配失败时 ID 返回 None（由调用方决定是否保留旧 ID，标准是置空），名称原样返回。
        :param db: 数据库会话
        :param person_text: 外部人员名称
        :param person_email: 多维表格或入参补充邮箱
        :param assignee_mappings: 人员映射配置
        :return: (本地用户ID, 人员名称)
        """
        from module_admin.entity.do.user_do import SysUser

        source_text = str(person_text or "").strip()
        matched_mapping = cls.match_assignee_mapping_exact(source_text, assignee_mappings)
        mapped_user_id = SyncUtil.safe_int(
            (matched_mapping or {}).get("userId")
            or (matched_mapping or {}).get("user_id")
            or (matched_mapping or {}).get("assigneeId")
        )
        mapped_email = str((matched_mapping or {}).get("email") or "").strip()
        mapped_user_name = str(
            (matched_mapping or {}).get("userName")
            or (matched_mapping or {}).get("user_name")
            or (matched_mapping or {}).get("name")
            or source_text
        ).strip()
        # 外部原始名称：映射命中时映射配置里的名称也属于"外部配置的名称"，优先级低于外部传入文本。
        external_name = source_text or mapped_user_name
        if mapped_user_id:
            user = (
                db.query(SysUser)
                .filter(
                    SysUser.user_id == mapped_user_id,
                    SysUser.status == "0",
                    SysUser.del_flag == "0",
                )
                .first()
            )
            if user:
                # 命中显式映射：ID 用映射的，名称仍用外部原始名称（外部名为空才用内部昵称补）。
                return user.user_id, external_name or (user.nick_name or user.user_name)
        lookup_email = mapped_email or str(person_email or "").strip()
        if lookup_email:
            user = cls.resolve_sys_user_by_email(db, lookup_email)
            if user:
                # 邮箱匹配成功：ID 用邮箱命中的本地用户，名称保持外部原始名称。
                return user.user_id, external_name or (user.nick_name or user.user_name)

        if matched_mapping and mapped_user_name:
            user = (
                db.query(SysUser)
                .filter(
                    SysUser.status == "0",
                    SysUser.del_flag == "0",
                    (SysUser.user_name == mapped_user_name) | (SysUser.nick_name == mapped_user_name),
                )
                .first()
            )
            if user:
                return user.user_id, external_name or (user.nick_name or user.user_name)

        return None, external_name

    @classmethod
    def resolve_remote_assignee_by_email_or_name(
        cls,
        db: Session,
        *,
        assignee_email: str,
        assignee_name: str,
    ) -> tuple[int | None, str]:
        """
        远端拉取人员只按邮箱或名称关联本地用户，禁止使用跨环境用户 ID。

        名称口径：始终使用远端传入的原始名称，禁止用内部昵称覆盖；仅当远端名称为空
        且邮箱匹配到本地用户时，才用内部昵称补名称。未命中时只返回名称不返回 ID。
        :param db: 数据库会话
        :param assignee_email: 远端处理人邮箱
        :param assignee_name: 远端处理人名称
        :return: (本地用户ID, 处理人名称)，未命中时只返回名称不返回ID
        """
        from module_admin.entity.do.user_do import SysUser

        normalized_email = str(assignee_email or "").strip().lower()
        normalized_name = str(assignee_name or "").strip()
        if normalized_email:
            user = (
                db.query(SysUser)
                .filter(
                    SysUser.status == "0",
                    SysUser.del_flag == "0",
                    func.lower(SysUser.email) == normalized_email,
                )
                .first()
            )
            if user:
                # 邮箱命中：ID 用本地用户，名称保持远端原始名称（远端名为空才用内部昵称补）。
                return user.user_id, normalized_name or (user.nick_name or user.user_name)
        if normalized_name:
            user = (
                db.query(SysUser)
                .filter(
                    SysUser.status == "0",
                    SysUser.del_flag == "0",
                    (
                        (SysUser.user_name == normalized_name)
                        | (SysUser.nick_name == normalized_name)
                        | (func.lower(SysUser.email) == normalized_name.lower())
                    ),
                )
                .first()
            )
            if user:
                # 名称命中：ID 用本地用户，名称保持远端原始名称。
                return user.user_id, normalized_name
        return None, normalized_name or normalized_email

    @classmethod
    def mapping_keywords(cls, mapping: dict[str, Any]) -> list[str]:
        keywords = SyncUtil.normalize_keywords(mapping.get("keywords") or mapping.get("aliases"))
        if mapping.get("matchText"):
            keywords.extend(SyncUtil.normalize_keywords([mapping.get("matchText")]))
        return [keyword for keyword in keywords if keyword]

    # --- 工单字段归属规则（ticketFieldRules）解析 ---

    @classmethod
    def resolve_ticket_field_rules(
        cls,
        db: Session,
        *,
        condition_fields: dict[str, Any],
        rules: list[dict[str, Any]],
    ) -> dict[str, Any] | None:
        """
        工单字段归属规则解析：条件命中直接写归属字段（projectId/moduleId/ticketStore），首条命中即停。

        条件字段集=工单模型字段+外部字段映射快照键（fieldMappings 的 targetField 名），
        与人员映射（resolve_ticket_assignment）同引擎不同职责：本方法写归属，人员方法写人员槽位。

        :param db: 数据库会话。
        :param condition_fields: 条件求值字段字典（由调用方按工单上下文构建）。
        :param rules: ticketFieldRules.rules 规则列表。
        :return: {"matchedRule": {...}, "assignments": {projectId, moduleId, ticketStore}}；未命中返回 None。
        """
        from modules.ticket.service.sync.ticket_sync_condition_evaluator import evaluate_ticket_condition

        for rule in rules or []:
            if not isinstance(rule, dict):
                continue
            condition = str(rule.get("condition") or "").strip()
            try:
                matched = bool(evaluate_ticket_condition(condition, condition_fields))
            except SyntaxError as exc:
                logger.warning(
                    f"工单字段归属规则条件语法错误，规则按不命中处理: name={rule.get('name') or '-'}, error={exc}"
                )
                continue
            except Exception as exc:
                logger.error(
                    f"工单字段归属规则条件求值异常，规则按不命中处理: name={rule.get('name') or '-'}, error={exc}"
                )
                continue
            if not matched:
                continue
            assignments = rule.get("assignments") if isinstance(rule.get("assignments"), dict) else {}
            if not any(
                assignments.get(key) for key in ("projectId", "moduleId", "ticketStore")
            ):
                return None
            return {
                "matchedRule": {"name": str(rule.get("name") or "").strip(), "condition": condition},
                "assignments": {
                    "projectId": SyncUtil.safe_int(assignments.get("projectId")) or 0,
                    "moduleId": SyncUtil.safe_int(assignments.get("moduleId")) or 0,
                    "ticketStore": str(assignments.get("ticketStore") or "").strip(),
                },
            }
        return None

    # --- 工单→人员映射（ticketAssignments）解析 ---

    @classmethod
    def resolve_ticket_assignment(
        cls,
        db: Session,
        *,
        condition_fields: dict[str, Any],
        rules: list[dict[str, Any]],
        existing_ticket: Any | None = None,
    ) -> dict[str, Any] | None:
        """
        工单→人员映射解析：按规则条件求值（首条命中即停），解析命中规则的三类人员槽位。

        条件表达式与群推送推送条件/圈人规则同引擎（evaluate_ticket_condition）；
        人员槽位支持系统人员库 userId 与纯邮箱两种来源（邮箱先反查人员库，未命中
        按外部人员处理：ID 置空、名称取邮箱前缀、邮箱保留供飞书圈人）。

        池槽位粘性守卫（2026-12-13 拍板口径）：库内留痕（extra_data.assignment_rule_mark.rule）
        与本次命中规则同名且库内槽位有系统用户(id>0)时，池形态槽位保留库内人员现值、
        不重新池选——池选人是负载分层随机的不确定结果，同规则反复命中反复选人会在
        reopen/无关字段更新时换人；不同规则命中不粘（保留规则切换后的纠错重算语义）。
        守卫在池选人执行前判定（粘住的槽位根本不触发池统计查询）；静态槽位不守卫
        （解析幂等且管理员改配置需生效）；状态槽位不守卫（每次命中照常应用）。

        :param db: 数据库会话。
        :param condition_fields: 条件求值字段字典（由调用方按工单上下文构建）。
        :param rules: ticketAssignments.rules 规则列表。
        :param existing_ticket: 库内存量工单（更新场景由调用方传入，新建为 None）；
            None 时粘性守卫天然不生效（首派正常池选）。
        :return: 命中结果 {"matchedRule": {...}, "roles": {角色: {"userId","name","email","source"}},
            "statusOverride": 状态槽位文本（可空）, "poolSelections": {角色: 池选人结果}（可空，审计用），
            "sharedSelection": 是否发生统一选人复用（可空）, "sharedSlots": 复用槽位列表（可空），
            "stickyKept": 是否发生粘性保留（可空）}；未命中返回 None。

        统一选人（2026-12-14 新增，池槽位 sharedSelection 开关）：同一规则内多个池槽位
        只做一次真实池选——首个触发池选的槽位为"首选槽位"，其选人结果直接复用到其余
        池槽位（三槽位人员一致，如 POS 单当前处理人/一线/内部负责人都是同一人）；
        关闭时各池槽位独立随机选人（原口径不变）。粘性保留优先于统一选人：粘住的槽位
        用库内现值不算首选，其余池槽位仍会触发一次池选并作为共享源。
        """
        from modules.ticket.service.sync.ticket_sync_condition_evaluator import evaluate_ticket_condition

        for rule in rules or []:
            if not isinstance(rule, dict):
                continue
            condition = str(rule.get("condition") or "").strip()
            try:
                matched = bool(evaluate_ticket_condition(condition, condition_fields))
            except SyntaxError as exc:
                logger.warning(
                    f"工单人员映射规则条件语法错误，规则按不命中处理: name={rule.get('name') or '-'}, error={exc}"
                )
                continue
            except Exception as exc:
                logger.error(
                    f"工单人员映射规则条件求值异常，规则按不命中处理: name={rule.get('name') or '-'}, error={exc}"
                )
                continue
            if not matched:
                continue
            roles: dict[str, dict[str, Any]] = {}
            pool_selections: dict[str, dict[str, Any]] = {}
            # 粘性槽位 = 库内留痕同名 + 库内有系统用户 + 规则实际配置了该池槽位。
            # 纯状态规则（无人员槽位）粘性集合为空 → 人员零改动且不写 mark（保证
            # "只改状态"的 R1 类规则不污染池规则留痕，同规则粘性判定不被打穿）
            sticky_slots = cls._resolve_pool_sticky_slots(
                existing_ticket,
                str(rule.get("name") or "").strip(),
                rule=rule,
            )
            # 统一选人（池槽位）：sharedSelection 开启时同一规则内多个池槽位只做一次
            # 真实池选（首个触发池选的槽位结果复用到其余池槽位），保证三槽位人员一致；
            # 粘性保留优先于统一选人（粘住的槽位不算"首选"，其余槽位仍可触发一次池选）
            shared_selection_used: dict[str, dict[str, Any]] | None = None
            pool_primary_slot = ""
            for role_key in ("currentAssignee", "firstLine", "internalOwner"):
                # 池槽位粘性保留：命中规则与库内留痕同名且库内有系统用户 → 用库内现值
                # 替代池选人（不触发池统计查询），审计记 stickyKept/stickySlots 便于排查
                if role_key in sticky_slots:
                    kept = dict(sticky_slots[role_key])
                    kept["source"] = "pool_sticky_kept"
                    roles[role_key] = kept
                    logger.info(
                        f"人员池粘性守卫保留库内现值: rule={rule.get('name') or '-'}, "
                        f"slot={role_key}, keptUser={kept.get('userId')}({kept.get('name')})"
                    )
                    continue
                # 规则未配置该槽位（或归一化补齐的占位空槽位 userId=0/email=''）：完全跳过
                # （不解析不粘），保证纯状态规则不碰人员
                raw_slot = rule.get(role_key)
                if not isinstance(raw_slot, dict) or (
                    not TicketSyncConfigService._is_assignment_pool_slot(raw_slot)
                    and not (SyncUtil.safe_int(raw_slot.get("userId")) or str(raw_slot.get("email") or "").strip())
                ):
                    continue
                # 统一选人：本槽位是池形态、共享开关开启且已有首选结果 → 直接复用（不再池选）
                if (
                    TicketSyncConfigService._is_assignment_pool_slot(raw_slot)
                    and isinstance(shared_selection_used, dict)
                ):
                    roles[role_key] = dict(shared_selection_used[role_key])
                    logger.info(
                        f"人员池统一选人复用首槽位结果: rule={rule.get('name') or '-'}, "
                        f"slot={role_key}, reusedUser={shared_selection_used[role_key].get('userId')}"
                        f"({shared_selection_used[role_key].get('name')})"
                    )
                    continue
                person = cls.resolve_ticket_assignment_person(db, raw_slot)
                if person:
                    roles[role_key] = person
                    # 池槽位真实选人结果单独留档（与粘性保留区分，供审计还原真实派单依据）
                    if TicketSyncConfigService._is_assignment_pool_slot(rule.get(role_key)):
                        pool_selections[role_key] = person
                        # 统一选人：首个真实池选结果登记为共享源（后续池槽位复用，不再独立选人）
                        if shared_selection_used is None and bool((rule.get(role_key) or {}).get("sharedSelection")):
                            shared_selection_used = {
                                other: person
                                for other in ("currentAssignee", "firstLine", "internalOwner")
                                if TicketSyncConfigService._is_assignment_pool_slot(rule.get(other) or {})
                            }
                            pool_primary_slot = role_key
            # 状态槽位（可选）：命中规则且配置了 status 时由调用方覆盖状态映射结果；
            # 不做枚举硬校验，允许扩展状态码（与 statusMappings 透传口径一致）
            status_override = str(rule.get("status") or "").strip()
            if not roles and not status_override:
                return None
            result = {
                "matchedRule": {"name": str(rule.get("name") or "").strip(), "condition": condition},
                "roles": roles,
                "statusOverride": status_override,
            }
            if pool_selections:
                result["poolSelections"] = pool_selections
            if shared_selection_used:
                result["sharedSelection"] = True
                result["sharedSlots"] = [key for key in shared_selection_used if key != pool_primary_slot]
            if sticky_slots:
                result["stickyKept"] = True
                result["stickySlots"] = list(sticky_slots.keys())
            return result
        return None

    @classmethod
    def _resolve_pool_sticky_slots(
        cls,
        existing_ticket: Any,
        matched_rule_name: str,
        *,
        rule: dict[str, Any] | None = None,
    ) -> dict[str, dict[str, Any]]:
        """
        解析本次命中规则下的池槽位粘性保留集合（同规则粘性口径，主链路/replay 共用）。

        粘性槽位三条件取交集：① 库内留痕规则名与本次命中同名；② 库内该槽位有系统
        用户(id>0 且名称非空)；③ 规则实际配置了该槽位且为池形态（纯状态规则/静态
        槽位规则粘性集合为空，人员零改动且不写 mark）。

        :param existing_ticket: 库内存量工单（None 返回空 → 不粘）。
        :param matched_rule_name: 本次命中的规则名。
        :param rule: 本次命中的规则配置（用于限定只有规则配置的池槽位才参与粘性）。
        :return: {角色键: {"userId","name"}} 需要粘性保留的池槽位集合（空字典=不粘）。
        """
        if existing_ticket is None:
            return {}
        extra_data = getattr(existing_ticket, "extra_data", None)
        rule_mark = extra_data.get("assignment_rule_mark") if isinstance(extra_data, dict) else None
        marked_rule = str((rule_mark or {}).get("rule") or "").strip() if isinstance(rule_mark, dict) else ""
        # 留痕规则名与本次命中不同（或无留痕）→ 不粘：池正常重选（规则切换的纠错语义）
        if not marked_rule or marked_rule != matched_rule_name:
            return {}
        slot_columns = {
            "currentAssignee": ("current_assignee_id", "current_assignee_name"),
            "firstLine": ("first_line_assignee_id", "first_line_assignee_name"),
            "internalOwner": ("internal_owner_id", "internal_owner_name"),
        }
        sticky: dict[str, dict[str, Any]] = {}
        for role_key, (id_col, name_col) in slot_columns.items():
            # 条件③：规则必须配置了该槽位且为池形态（静态槽位不守卫；未配置槽位不粘）
            if not TicketSyncConfigService._is_assignment_pool_slot((rule or {}).get(role_key)):
                continue
            # 条件②：库内无人（id=0 或名称空）不粘——池正常选人补位
            # （人工清空处理人=显式要求重新分配）
            person_id = SyncUtil.safe_int(getattr(existing_ticket, id_col, None)) or 0
            person_name = str(getattr(existing_ticket, name_col, "") or "").strip()
            if person_id <= 0 or not person_name:
                continue
            sticky[role_key] = {"userId": person_id, "name": person_name}
        return sticky

    @classmethod
    def resolve_ticket_assignment_person(cls, db: Session, person: Any) -> dict[str, Any] | None:
        """
        解析单个人员槽位：userId 优先（系统人员库），否则邮箱（先反查人员库，未命中按外部邮箱人）。

        槽位双形态（2026-12-09 负载均衡改造）：{"mode":"pool",...} 池形态走人员池
        负载均衡选人（统计在手非终态工单数分层随机，cap/兜底人口径见池服务）；
        {"userId","email"} 静态形态走原有单人选人。两种形态输出结构一致，
        下游（入库链路/replay/分派通知）零改动。

        :param db: 数据库会话。
        :param person: 人员槽位配置（池形态或 {"userId": 数字, "email": 文本}）。
        :return: {"userId", "name", "email", "source"}；槽位为空返回 None。
        """
        from module_admin.entity.do.user_do import SysUser

        if not isinstance(person, dict):
            return None
        # 池形态：委托人员池负载均衡服务选人
        if TicketSyncConfigService._is_assignment_pool_slot(person):
            from modules.ticket.service.sync.ticket_assignment_pool_service import (
                TicketAssignmentPoolService,
            )

            return TicketAssignmentPoolService.pick_from_pool(db, pool=person)
        user_id = SyncUtil.safe_int(person.get("userId")) or 0
        email = str(person.get("email") or "").strip()
        if user_id > 0:
            user = (
                db.query(SysUser)
                .filter(
                    SysUser.user_id == user_id,
                    SysUser.status == "0",
                    SysUser.del_flag == "0",
                )
                .first()
            )
            if user:
                return {
                    "userId": user.user_id,
                    "name": user.nick_name or user.user_name,
                    "email": email or str(user.email or "").strip(),
                    "source": "system_user",
                }
            logger.warning(f"工单人员映射引用的用户不存在或已停用: userId={user_id}")
            return None
        if not email:
            return None
        user = (
            db.query(SysUser)
            .filter(
                SysUser.status == "0",
                SysUser.del_flag == "0",
                func.lower(SysUser.email) == email.lower(),
            )
            .first()
        )
        if user:
            return {
                "userId": user.user_id,
                "name": user.nick_name or user.user_name,
                "email": email,
                "source": "email_matched_user",
            }
        # 纯外部邮箱人：本系统无账号，ID 置空、名称取邮箱前缀（用户确认口径），邮箱保留供圈人
        return {
            "userId": None,
            "name": email.split("@", 1)[0] or email,
            "email": email,
            "source": "external_email",
        }

    @classmethod
    def replay_assignment_after_module_fill(
        cls,
        db: Session,
        ticket: Any,
        *,
        config: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """
        AI 补模块后重放工单→人员映射规则（2026-12-03 INC00002356902 竞态修复；
        2026-12-13 升级为完整重求值：三槽位+状态槽位+规则留痕守卫放宽；
        2026-12-13 同步接入池槽位粘性守卫：同规则命中保留库内现值不重选）。

        背景：ticketAssignments 规则在同步入库时求值，SN/SG 原始单不带模块 → 条件含
        module_name 的规则不命中 → 落到条件为空的兜底规则；AI 分类稍后补出模块，
        但此前不重放规则，后续 SN 轮次快照未变化跳过，错误归属固化。

        完整重求值口径（2026-12-13）：
        - 三槽位（currentAssignee/firstLine/internalOwner）全部按规则重求值复写；
        - 状态槽位（status）非空时同步覆盖工单状态（与主链路 statusOverride 语义一致）；
        - 守卫分三类：
          ① 留痕守卫放宽：extra_data.assignment_rule_mark 存在且其 rule 命中本次重放
            规则时，视为"当前人员是规则兜底写入"（非外部真实指派），允许复写——
            解决"规则兜底写了系统人员 userId>0 → 旧守卫跳过 → 固化"问题；
          ② 无留痕时的保守守卫（历史单兼容）：仅复写 current_assignee_id 为空的
            纯邮箱兜底角色，真实外部人员（id 有值）不动（原口径不变）；
          ③ 池槽位粘性守卫（与主链路同口径）：留痕规则与本次重放规则同名且库内槽位
            有系统用户(id>0)时，池槽位直接采用库内现值（source=pool_sticky_kept），
            复写循环里与现值相同自然跳过写库，仅刷新留痕——同规则重放不重新池选。
        - 首条命中即停；复写后更新留痕（规则名+时间），供下次重放识别；
        - 新值与现值相同（同名同人）时跳过写库但仍刷新留痕。

        :param db: 数据库会话。
        :param ticket: AI 分类回填后的最新工单对象（module_name 已是识别值）。
        :param config: 同步自动化配置（不传则现读）。
        :return: 复写结果审计 {"matchedRule", "roles", "appliedEmails", "changed",
            "statusApplied", "guardRelaxed"}；规则未启用/未命中/无可复写角色返回 None。
        """
        ta_config = (
            config.get("ticketAssignments")
            if isinstance(config, dict) and isinstance(config.get("ticketAssignments"), dict)
            else {}
        )
        if not ta_config.get("enabled") or not ta_config.get("rules"):
            return None
        assignee_id = SyncUtil.safe_int(getattr(ticket, "current_assignee_id", None)) or 0
        assignee_name = str(getattr(ticket, "current_assignee_name", "") or "").strip()
        extra_data = ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
        rule_mark = (
            extra_data.get("assignment_rule_mark")
            if isinstance(extra_data.get("assignment_rule_mark"), dict)
            else {}
        )
        marked_rule = str(rule_mark.get("rule") or "").strip()
        # 守卫放宽判定：留痕存在 → 当前处理人是历史规则兜底写入（非外部真实指派），可复写
        guard_relaxed = bool(marked_rule)
        # 无留痕时维持保守守卫：只补"当前处理人 id 为空"的纯邮箱兜底角色，
        # 真实外部人员（id 有值）不被覆盖
        if not guard_relaxed and (assignee_id > 0 or not assignee_name):
            return None
        condition_fields = {
            "module_id": getattr(ticket, "module_id", None),
            "module_name": str(getattr(ticket, "module_name", "") or "").strip(),
            "module_code": str(getattr(ticket, "module_code", "") or "").strip(),
            "project_id": getattr(ticket, "project_id", None),
            "merchant_name": str(getattr(ticket, "merchant_name", "") or "").strip(),
            "status": str(getattr(ticket, "status", "") or "").strip(),
            # 数据来源键：extra_data.external_sync.system 快照（snow_pull/sg_pull 等），
            # 供规则条件按来源分流（与主链路 _build_assignment_condition_fields 同口径）
            "sourceSystem": str(
                (extra_data.get("external_sync") or {}).get("system") or ""
            ).strip() if isinstance(extra_data.get("external_sync"), dict) else "",
            # 库内人员槽位现值键：与主链路 existing_ticket 注入同口径，供"库内已有人时
            # 只改状态"类规则在重放链路同样按库内事实分流
            "internal_current_assignee_id": SyncUtil.safe_int(getattr(ticket, "current_assignee_id", None)) or None,
            "internal_first_line_assignee_id": SyncUtil.safe_int(
                getattr(ticket, "first_line_assignee_id", None)
            ) or None,
            "internal_internal_owner_id": SyncUtil.safe_int(getattr(ticket, "internal_owner_id", None)) or None,
        }
        # 池槽位粘性守卫（与主链路同口径）：existing_ticket=ticket 传入后，同规则命中的
        # 池槽位由解析器直接采用库内现值（source=pool_sticky_kept），复写循环里与现值
        # 相同自然跳过写库，仅刷新留痕——同规则重放不重新池选
        assignment_result = cls.resolve_ticket_assignment(
            db,
            condition_fields=condition_fields,
            rules=ta_config.get("rules") or [],
            existing_ticket=ticket,
        )
        if not assignment_result:
            return None
        roles = assignment_result.get("roles") or {}
        matched_name = str(assignment_result.get("matchedRule", {}).get("name") or "").strip()
        status_override = str(assignment_result.get("statusOverride") or "").strip()
        # 无人员槽位且无状态槽位（如规则只写了不相关配置）→ 无可复写内容
        if not roles and not status_override:
            return None
        # 三槽位复写（update_data 动态组装，最后一次性写库）
        update_data: dict[str, Any] = {
            "update_by": "system",
            "update_time": datetime.now(),
        }
        emails: dict[str, str] = {}
        slot_columns = {
            "currentAssignee": ("current_assignee_id", "current_assignee_name"),
            "firstLine": ("first_line_assignee_id", "first_line_assignee_name"),
            "internalOwner": ("internal_owner_id", "internal_owner_name"),
        }
        slot_email_keys = {
            "currentAssignee": "currentAssigneeEmail",
            "firstLine": "firstLineAssigneeEmail",
            "internalOwner": "internalOwnerEmail",
        }
        changed = False
        for role_key, (id_col, name_col) in slot_columns.items():
            person = roles.get(role_key)
            if not isinstance(person, dict):
                continue
            person_id = SyncUtil.safe_int(person.get("userId")) or 0
            person_name = str(person.get("name") or "").strip()
            if not person_name:
                continue
            # 纯邮箱人（规则未配 userId）：保持外部原文口径不覆盖（与旧 replay 口径一致）
            if person_id <= 0:
                continue
            # 规则解析出的邮箱始终随复写落到 efm 快照（不管姓名是否变化）：
            # 姓名/邮箱是同一轮规则解析的两半，只复写姓名不落邮箱会让回写
            # （SN回写 emailField 邮箱优先路）读到旧人邮箱——SCTASK000000677021
            # 姓名复写成熊杰但 firstLineAssigneeEmail 还是 SN 拉取快照 Andrew Wong，
            # 位表 L1 PIC 写成了错误人员的直接根因。
            if person.get("email"):
                emails[slot_email_keys[role_key]] = str(person["email"])
            # 新值与现值相同（同名同人）跳过写库
            if SyncUtil.safe_int(getattr(ticket, id_col, None)) == person_id and (
                str(getattr(ticket, name_col, "") or "").strip() == person_name
            ):
                continue
            update_data[id_col] = person_id
            update_data[name_col] = person_name
            changed = True
        # 状态槽位（可选）：命中规则且配置了 status 时覆盖状态映射结果
        if status_override:
            update_data["status"] = status_override
            assignment_result["statusApplied"] = True
            changed = True
        # 姓名无变化但解析出邮箱时（上轮只复写了姓名/邮箱后补配），仍需落盘邮箱快照
        if emails and not changed:
            efm_existing = extra_data.get("external_field_mapping")
            next_efm = dict(efm_existing) if isinstance(efm_existing, dict) else {}
            next_efm.update(emails)
            next_extra_data = dict(extra_data)
            next_extra_data["external_field_mapping"] = next_efm
            update_data["extra_data"] = next_extra_data
            changed = True
        if not changed:
            return None
        # 复写三槽位/状态 + 刷新规则留痕（供下次重放守卫放宽识别）
        next_extra_data = dict(extra_data)
        next_extra_data["assignment_rule_mark"] = {
            "rule": matched_name,
            "replayedAt": SyncUtil.now_iso(),
        }
        # 规则邮箱并入 efm 快照（主链路 appliedEmails 同落点）：回写 emailField 从这里取值，
        # 必须与三槽位姓名同步更新，否则回写邮箱路读到旧人邮箱（本服务根治前的生产问题）
        if emails:
            efm_existing = next_extra_data.get("external_field_mapping")
            next_efm = dict(efm_existing) if isinstance(efm_existing, dict) else {}
            next_efm.update(emails)
            next_extra_data["external_field_mapping"] = next_efm
        update_data["extra_data"] = next_extra_data
        TicketDao.update_ticket_sync(db, ticket.ticket_id, update_data)
        db.commit()
        if emails:
            assignment_result["appliedEmails"] = emails
        assignment_result["changed"] = True
        assignment_result["guardRelaxed"] = guard_relaxed
        logger.info(
            f"补模块后重放人员映射规则复写: ticket_id={ticket.ticket_id}, "
            f"ticket_no={getattr(ticket, 'ticket_no', '')}, rule={matched_name}, "
            f"roles={list(roles.keys())}, status={status_override or '-'}, "
            f"guardRelaxed={guard_relaxed}, oldAssignee=({assignee_id},{assignee_name!r})"
        )
        return assignment_result
