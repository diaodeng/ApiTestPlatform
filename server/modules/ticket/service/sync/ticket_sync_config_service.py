"""
工单同步配置管理服务：默认配置工厂、配置规范化和持久化。
"""
import json
from collections.abc import Iterator
from datetime import datetime
from typing import Any
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from module_admin.entity.do.config_do import SysConfig
from module_hrm.entity.vo.common_vo import CrudResponseModel
from modules.ticket.service.stats.ticket_custom_statistics_definition_service import (
    TicketCustomStatisticsDefinitionService,
)
from modules.ticket.service.sync.ticket_ai_result_reply_card_service import TicketAiResultReplyCardService
from modules.ticket.service.sync.ticket_automation_scope_service import TicketAutomationScopeService
from modules.ticket.service.sync.ticket_sync_ai_config_service import TicketSyncAiConfigService
from modules.ticket.service.sync.ticket_sync_condition_evaluator import validate_ticket_condition_syntax
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from modules.ticket.util.sync_util import SyncUtil
from modules.ticket.util.ticket_feishu_bitable_util import FeishuBitableUtil
from utils.log_util import logger


class TicketSyncConfigService:
    """工单同步自动化配置管理。"""

    CONFIG_KEY = "ticket.sync.automation"

    # 旧分类（category_name）候选清单默认值：原硬编码在 TicketLightAiService.TICKET_CATEGORY_CANDIDATES，
    # 2026-11-12 起下沉为配置项 statClassification.categories 可视化维护；
    # AI 服务与同步提取链路均从配置读取，此处常量仅作为默认值与配置缺失时的兜底。
    DEFAULT_TICKET_CATEGORY_CANDIDATES = (
        "促销",
        "券",
        "会员",
        "取单挂单",
        "eservice",
        "POS卡死",
        "POS客户端",
        "现金管理",
        "销售回传",
        "日结",
        "支持类",
    )

    DEFAULT_EXTERNAL_SYNC_REQUIRED_FIELDS = [
        "ticketNo",
        "description",
        "internalPriority",
        "ticketVender",
        "ticketModle",
        "createTime",
        "reporterName",
    ]
    DEFAULT_EXTERNAL_FIELD_MODEL_FIELDS = [
        {"fieldName": "ticketNo", "label": "工单号", "required": True, "category": "basic"},
        {"fieldName": "title", "label": "工单标题", "required": False, "category": "basic"},
        {"fieldName": "description", "label": "问题描述", "required": True, "category": "basic"},
        {"fieldName": "customerPriority", "label": "对方优先级", "required": False, "category": "priority"},
        {"fieldName": "internalPriority", "label": "内部优先级", "required": True, "category": "priority"},
        {"fieldName": "ticketVender", "label": "商家/供应商", "required": True, "category": "mapping"},
        {"fieldName": "ticketModle", "label": "模块", "required": True, "category": "mapping"},
        {"fieldName": "ticketStatus", "label": "外部状态", "required": False, "category": "mapping"},
        {"fieldName": "ticketStore", "label": "门店信息", "required": False, "category": "mapping"},
        {"fieldName": "ticketPos", "label": "POS号", "required": False, "category": "mapping"},
        {"fieldName": "ticketSco", "label": "SCO号", "required": False, "category": "mapping"},
        {"fieldName": "createTime", "label": "创建时间", "required": True, "category": "time"},
        {"fieldName": "reporterName", "label": "报告人", "required": True, "category": "person"},
        {"fieldName": "reporterEmail", "label": "报告人邮箱", "required": False, "category": "person"},
        {"fieldName": "firstLineAssigneeName", "label": "一线人员", "required": False, "category": "person"},
        {"fieldName": "firstLineAssigneeEmail", "label": "一线人员邮箱", "required": False, "category": "person"},
        {"fieldName": "currentAssigneeName", "label": "当前处理人", "required": False, "category": "person"},
        {"fieldName": "currentAssigneeEmail", "label": "当前处理人邮箱", "required": False, "category": "person"},
        {"fieldName": "internalOwner", "label": "内部负责人", "required": False, "category": "person"},
        {"fieldName": "internalOwnerEmail", "label": "内部负责人邮箱", "required": False, "category": "person"},
        {"fieldName": "ticketUrl", "label": "工单链接", "required": False, "category": "basic"},
        {"fieldName": "recordId", "label": "多维表格记录ID", "required": False, "category": "source"},
        {"fieldName": "reason", "label": "原因说明", "required": False, "category": "basic"},
        {"fieldName": "stepReason", "label": "排查过程", "required": False, "category": "basic"},
        {"fieldName": "l1Response", "label": "一线回复", "required": False, "category": "basic"},
        # 2026-12-19 SG 拉取新增：类型/SLA/解决时间（SG 页面 label 与拆分键，
        # 默认映射已产出，此处登记供字段映射 target 下拉与回写列配置选择）
        {"fieldName": "ticketType", "label": "工单类型(SG)", "required": False, "category": "mapping"},
        {"fieldName": "slaName", "label": "SLA名称(SG)", "required": False, "category": "mapping"},
        {"fieldName": "slaDueTime", "label": "SLA解决时间(SG)", "required": False, "category": "time"},
        {"fieldName": "slaCountdown", "label": "SLA倒计时", "required": False, "category": "time"},
        {"fieldName": "slaDueAt", "label": "SLA截止时间", "required": False, "category": "time"},
        {"fieldName": "externalTicketType", "label": "外部类型码", "required": False, "category": "basic"},
        {"fieldName": "externalTicketTypeName", "label": "外部工单类型", "required": False, "category": "basic"},
        # 2026-12-19 SLA 数值化：SG 剩余秒（dueTime-now 超期负数，拉取轮刷新静态快照）、
        # SN 截止时刻（task_sla.sys_updated_on+business_time_left 近似推算，独立 SLA 任务落库，
        # business 时间跨非工作时段偏晚；回写需在 SN Resolution SLA 配置 dueAtBitableField 列名）、
        # SN business 剩余秒（business_time_left 换算秒，超期恒 0 无负数——business 日历口径与 SG 不同源）
        {"fieldName": "slaRemainingSeconds", "label": "SLA剩余秒", "required": False, "category": "time"},
        {"fieldName": "resolutionSlaDueAt", "label": "SLA截止时刻(SN)", "required": False, "category": "time"},
        {"fieldName": "resolutionSlaRemainingSeconds", "label": "SLA剩余秒(SN)", "required": False, "category": "time"},
        # 2026-12-19 工单来源：external_sync.sourceSystem（snow_pull/sg_pull），
        # 回写取值经 read_ticket_field_value 第四层回退穿透 external_sync 嵌套层，
        # 位表侧用单选 + valueMap 把内部码映射为展示文本（如 snow_pull→ServiceNow）
        {"fieldName": "sourceSystem", "label": "工单来源", "required": False, "category": "source"},
        # SN 拉取表名（external_field_mapping.snowTable，incident/sc_task）：SN 单类型区分口径，
        # 位表侧用单选 + valueMap（incident→Incident、sc_task→Service Request）
        {"fieldName": "snowTable", "label": "SN表名", "required": False, "category": "source"},
        {"fieldName": "ticketAttachments", "label": "工单附件", "required": False, "category": "attachment"},
        {"fieldName": "replyAttachments", "label": "答复附件", "required": False, "category": "attachment"},
    ]
    DEFAULT_TICKET_STAT_CLASSIFICATIONS = {
        "issueTypes": [
            {"value": "system_bug", "label": "系统Bug", "isProblem": True},
            {"value": "data_error", "label": "数据错误", "isProblem": True},
            {"value": "config_issue", "label": "配置问题", "isProblem": True},
            {"value": "performance_issue", "label": "性能问题", "isProblem": True},
            {"value": "support_consulting", "label": "支持咨询", "isProblem": False},
            {"value": "requirement_consulting", "label": "需求咨询", "isProblem": False},
            {"value": "user_operation", "label": "用户操作问题", "isProblem": False},
            {"value": "api_exception", "label": "接口异常", "isProblem": True},
        ],
        "rootCauseTypes": [
            {"value": "code_defect", "label": "代码缺陷"},
            {"value": "config_error", "label": "配置错误"},
            {"value": "data_exception", "label": "数据异常"},
            {"value": "third_party", "label": "第三方问题"},
            {"value": "network_issue", "label": "网络问题"},
            {"value": "environment_issue", "label": "环境问题"},
            {"value": "operation_mistake", "label": "操作失误"},
            {"value": "requirement_design", "label": "需求设计问题"},
            {"value": "unknown", "label": "未知"},
        ],
        "solutionTypes": [
            {"value": "code_fix", "label": "代码修复"},
            {"value": "config_fix", "label": "配置修复"},
            {"value": "data_fix", "label": "数据修复"},
            {"value": "temporary_workaround", "label": "临时处理"},
            {"value": "manual_process", "label": "人工处理"},
            {"value": "no_action", "label": "无需处理"},
        ],
        "resolutions": [
            {"value": "fixed", "label": "已修复", "isProblem": True},
            {"value": "non_problem", "label": "非问题", "isProblem": False},
            {"value": "data_processed", "label": "数据已处理", "isProblem": True},
            {"value": "config_fixed", "label": "配置已修复", "isProblem": True},
            {"value": "user_canceled", "label": "用户撤销", "isProblem": False},
            {"value": "duplicated", "label": "重复工单", "isProblem": False},
            {"value": "cannot_reproduce", "label": "无法复现", "isProblem": None},
            {"value": "as_designed", "label": "需求如此", "isProblem": False},
            {"value": "transferred", "label": "已转其他团队", "isProblem": None},
        ],
        "problemPatterns": [
            {
                "value": "memory_leak",
                "label": "内存泄露",
                "moduleCode": "",
                "issueTypeId": "performance_issue",
                "isProblem": True,
                "rootCauseType": "code_defect",
                "resolutionCode": "fixed",
                "description": "进程内存持续增长、未释放或最终 OOM 的问题模式。",
                "positiveExamples": ["内存泄露", "内存泄漏", "memory leak", "OOM"],
                "negativeExamples": ["单次内存高峰", "磁盘空间不足"],
                "enabled": True,
            },
            {
                "value": "coupon_280_paper_rule",
                "label": "280开头券为纸质券规则说明",
                "moduleCode": "coupon",
                "issueTypeId": "support_consulting",
                "isProblem": False,
                "rootCauseType": "requirement_design",
                "resolutionCode": "as_designed",
                "description": "用户反馈 280 开头券不能按电子券处理，实际业务规则定义为纸质券。",
                "positiveExamples": ["280开头券", "纸质券", "券规则说明"],
                "negativeExamples": ["电子券接口报错", "券配置错误"],
                "enabled": True,
            },
        ],
    }

    # --- migrated from TicketSyncService._default_sync_config ---

    @classmethod
    def default_sync_config(cls) -> dict[str, Any]:
        return {
            "defaultPullLimit": 50,
            "feishuAuth": cls.default_feishu_auth_config(),
            "bitableCommon": cls.default_bitable_common_config(),
            "externalFieldModel": cls.default_external_field_model_config(),
            "externalSyncBitable": cls.default_external_sync_bitable_config(),
            "remoteSync": cls.default_remote_sync_config(),
            "bitablePull": cls.default_bitable_pull_config(),
            "groupPush": cls.default_group_push_config(),
            "groupMemberSync": cls.default_group_member_sync_config(),
            "messageSync": cls.default_message_sync_config(),
            "personReminder": cls.default_person_reminder_config(),
            "summaryReport": cls.default_summary_report_config(),
            "versionRegistrationCheck": cls.default_version_registration_check_config(),
            "statClassification": cls.default_stat_classification_config(),
            "externalClassificationMappings": [],
            "statisticFieldKeys": ["issueTypeId", "isProblem", "status", "rootCauseType", "resolutionCode"],
            "customTrendMetrics": [],
            "customStatisticsProfiles": [],
            "aiClassification": cls.default_ai_classification_config(),
            "aiSyncExtract": cls.default_ai_sync_extract_config(),
            "translateConfig": cls.default_translate_config(),
            "titleSummaryConfig": cls.default_title_summary_config(),
            "knowledgeConfig": cls.default_knowledge_config(),
            "statusSummaryConfig": cls.default_status_summary_config(),
            "storeExtractionConfig": cls.default_store_extraction_config(),
            "imageRecognizeConfig": TicketSyncAiConfigService.default_section("imageRecognizeConfig"),
            # 飞书统计指令意图识别段（无前端卡；跟随 messageSync.aiCommandEnabled 总闸）
            "aiStatsIntent": TicketSyncAiConfigService.default_section("aiStatsIntent"),
            "automationConfig": cls.default_automation_config(),
            "automationNotification": cls.default_automation_notification_config(),
            "automationScope": TicketAutomationScopeService.default_config(),
            "externalSyncRequiredFields": list(cls.DEFAULT_EXTERNAL_SYNC_REQUIRED_FIELDS),
            "projectMappings": [],
            # 模块映射未命中时是否保留原始文本写入 module_name：
            # true=现状行为（module_name 落外部原文、module_id 空）；false=未命中 module_name 也留空，
            # 避免误导性的伪模块名（原始文本仍留存 extra_data.external_field_mapping 快照不丢信息）。
            "moduleNameKeepRawOnMiss": True,
            "vendorMappings": [],
            "storeMappings": [],
            "statusMappings": [],
            "assigneeMappings": [],
            "posPatterns": [r"(?:^|[^A-Z0-9])POS[^0-9]{0,3}(\d{1,10})(?:[^A-Z0-9]|$)"],
            "scoPatterns": [r"(?:^|[^A-Z0-9])SCO[^0-9]{0,3}(\d{1,10})(?:[^A-Z0-9]|$)"],
            "versionPatterns": [
                r"(?:版本|version|app[_\\s-]*version)[:：\\s-]*([A-Za-z0-9._/-]+)",
            ],
            "logPullDefaults": {
                "environment": "",
                "commandDataType": 1,
                "fileMaxSize": 500,
                "zipMaxSize": 500,
                "storageMode": "local",
                "rangeBeforeMinutes": 10,
                "rangeAfterMinutes": 10,
                "autoAiEnabled": False,
                # 自动AI分析是否启用MCP自助取证（aiMcpEnabled）：开启后自动触发的AI分析任务
                # 会签发任务token并让Agent注册ticket_diag MCP Server，AI可按需拉取POS/后端日志等
                "aiMcpEnabled": False,
                # MCP 自助取证单任务 POS 拉取次数预算（mcpPosPullMaxPerTask）：
                # AI 在一次分析任务内可通过 pull_pos_logs 发起的拉取次数上限，
                # 超限返回明确错误提示 AI 转向已有证据；多机台×多日志类型场景
                # （pos/promotion/cart）建议不低于 20
                "mcpPosPullMaxPerTask": 20,
                # 发起 AI 分析时仓库映射缺失自动派生开关（autoCreateRepoMapping）：
                # 开启后按同项目既有映射的仓库地址为缺失版本自动建映射（分支留空走
                # 智能匹配回填），避免"未找到映射"直接拦截；默认关保持显式拦截口径
                "autoCreateRepoMapping": False,
                # 自动派生单项目数量上限（autoCreateRepoMappingMaxPerProject）：
                # 防版本号混乱项目被批量灌水；超出后回退显式报错
                "autoCreateRepoMappingMaxPerProject": 3,
                "aiAgentCode": "",
                "aiProviderCode": "",
                "autoAiAnalysisCondition": {
                    "analysisMode": "always",
                    "statusFilterEnabled": False,
                    "statusCodes": [],
                },
                "autoLogPullStopCondition": cls.default_auto_log_pull_stop_condition(),
            },
            "promptTemplates": {
                "classificationHint": "预留给后续 AI 识别场景，当前版本由可配置规则和正则完成识别。",
            },
        }

    # --- AI 同步提取默认配置 ---

    @classmethod
    def default_ai_sync_extract_config(cls) -> dict[str, Any]:
        """
        构建 AI 同步提取默认配置。

        :return: AI 同步提取配置默认值。
        """
        return TicketSyncAiConfigService.default_section("aiSyncExtract")

    # --- 门店级联提取默认配置 ---

    @classmethod
    def default_store_extraction_config(cls) -> dict[str, Any]:
        """
        构建门店级联提取默认配置。

        门店提取松绑（2026-12-03 定案）：在 sap_org_no 精确等值查表之外启用多口径
        级联（sap精确→去字母→倒数第2-3-4位→parent上家），并支持图片识别结构化
        storeNo 与 AI 提取值作为候选源。默认关闭（enabled=False）保持存量行为，
        启用后 cascade 配置项生效。
        :return: 门店级联提取配置默认值。
        """
        return {
            # 总开关：关闭时 detect_fields 门店解析完全走原链路（存量行为零变化）
            "enabled": False,
            # 倒数第2-3-4位口径（Wellcome/MO 711 等尾缀商家专属；服务内按商家池唯一性自动防歧义）
            "tail3Enabled": True,
            # 是否从报告人快照提取候选（SN 自动化会把 "SEHK Store 1449*2" 写进 reporter）
            "reporterCandidatesEnabled": True,
            # 是否消费图片识别缓存表的 storeNo（识别文本注入提取是另一开关，结构化字段直连查表）
            "imageStoreCandidatesEnabled": True,
            # 候选键最大数量上限：防异常长文本产出过多候选拖慢查表
            "maxCandidates": 8,
        }

    # --- 翻译默认配置 ---

    @classmethod
    def default_auto_log_pull_stop_condition(cls) -> dict[str, Any]:
        """
        默认自动拉日志停止条件配置。
        :return: 停止条件默认值
        """
        return {
            "enabled": False,
            "statusCodes": [],
            "cancelActiveRecords": True,
        }

    @classmethod
    def default_translate_config(cls) -> dict[str, Any]:
        """
        构建工单翻译默认配置（按场景独立控制）。

        :return: 翻译配置默认值。
        """
        return TicketSyncAiConfigService.default_section("translateConfig")

    @classmethod
    def default_title_summary_config(cls) -> dict[str, Any]:
        """
        构建工单标题总结默认配置。

        :return: 标题总结配置默认值。
        """
        return TicketSyncAiConfigService.default_section("titleSummaryConfig")

    @classmethod
    def default_knowledge_config(cls) -> dict[str, Any]:
        """
        构建工单知识提炼默认配置。

        :return: 知识提炼配置默认值。
        """
        return TicketSyncAiConfigService.default_section("knowledgeConfig")

    @classmethod
    def default_status_summary_config(cls) -> dict[str, Any]:
        """
        构建工单状态总结默认配置。

        :return: 状态总结配置默认值。
        """
        return TicketSyncAiConfigService.default_section("statusSummaryConfig")

    # --- 自动化默认配置 ---

    @classmethod
    def default_automation_config(cls) -> dict[str, Any]:
        """
        构建同步后自动化默认配置（按场景独立控制）。

        :return: 自动化配置默认值。
        """
        return {
            "autoIdentifyOnExternalSync": False,
            "autoIdentifyOnRemotePull": False,
            "autoIdentifyOnBitablePull": True,
            "autoIdentifyOnManualCreate": False,
            "autoIdentifyOnSnowPull": False,
            "autoIdentifyOnSgPull": False,
            "autoLogPullOnExternalSync": False,
            "autoLogPullOnRemotePull": False,
            "autoLogPullOnBitablePull": False,
            "autoLogPullOnManualCreate": False,
            "autoLogPullOnSnowPull": False,
            "autoLogPullOnSgPull": False,
            "autoAiAnalysisOnExternalSync": False,
            "autoAiAnalysisOnRemotePull": False,
            "autoAiAnalysisOnBitablePull": False,
            "autoAiAnalysisOnManualCreate": False,
            "autoAiAnalysisOnSnowPull": False,
            "autoAiAnalysisOnSgPull": False,
        }

    @classmethod
    def default_automation_notification_config(cls) -> dict[str, Any]:
        """
        构建自动化结果通知默认配置。

        :return: 自动拉日志和自动 AI 分析共用的通知配置。
        """
        return {
            "enabled": False,
            "pushIds": [],
            "success": {"push": True},
            "failed": {"push": True},
            "messageTemplate": "",
        }


    # --- migrated from TicketSyncService._default_feishu_auth_config ---

    @classmethod
    def default_feishu_auth_config(cls) -> dict[str, Any]:
        """
        构建飞书应用统一凭证默认配置。

        :return: 统一凭证配置默认值。
        """
        return {
            "appId": "",
            "appSecret": "",
        }

    # --- migrated from TicketSyncService._default_bitable_common_config ---

    @classmethod
    def default_bitable_common_config(cls) -> dict[str, Any]:
        """
        构建飞书多维表格公共配置。

        :return: 公共多维表格配置默认值。
        """
        return {
            "appId": "",
            "appSecret": "",
            "appToken": "",
            "tableId": "",
            "viewId": "",
            "pageSize": 500,
            "filterFormula": "",
        }

    # --- migrated from TicketSyncService._default_external_field_model_config ---

    @classmethod
    def default_external_field_model_config(cls) -> dict[str, Any]:
        """
        构建外部工单字段模型默认配置。

        :return: 外部字段模型默认值。
        """
        return {
            "fields": [dict(item) for item in cls.DEFAULT_EXTERNAL_FIELD_MODEL_FIELDS],
        }

    # --- migrated from TicketSyncService._default_external_sync_bitable_config ---

    @classmethod
    def default_external_sync_bitable_config(cls) -> dict[str, Any]:
        """
        构建外部同步多维表格补充查询默认配置。

        :return: 外部同步多维表格配置默认值。
        """
        return {
            "enabled": False,
            "appId": "",
            "appSecret": "",
            "appToken": "",
            "tableId": "",
            "viewId": "",
        }

    # --- migrated from TicketSyncService._default_bitable_pull_config ---

    @classmethod
    def default_bitable_pull_config(cls) -> dict[str, Any]:
        """
        构建飞书多维表格主动拉取默认配置。

        :return: 主动拉取配置默认值。
        """
        return {
            "enabled": False,
            "appId": "",
            "appSecret": "",
            "appToken": "",
            "tableId": "",
            "viewId": "",
            "pageSize": 200,
            "filterFormula": "",
            "fieldMappings": [],
            "sourceSystem": "feishu_bitable_pull",
            "ticketNoField": "ticketNo",
            "updatedAtField": "",
            "sortField": "",
            "includeRecordUrl": True,
            "createdAfter": "",
            "createdBefore": "",
            "forceSync": False,
            "autoAppendTimeFilter": True,
            # 来源冲突策略：skip（默认，SN 号段单与 snow_pull 归属单跳过）/ overwrite（bitable 数据为准）
            "conflictPolicy": "skip",
            # SN 标准号段前缀：单号命中即视为 SN 直连链路维护，bitable 拉取跳过
            "skipNumberPrefixes": ["INC", "SCTASK"],
        }

    @classmethod
    def default_resolved_statuses(cls) -> list[str]:
        """
        构建同步工单解决时间（resolved_at）终态名单默认值。

        与人工链路 _is_end_status 同口径：状态映射结果落在名单内视为"无需处理"，
        解决时间为空则补当前时间；不在名单内视为"需要处理"，有解决时间则清空（reopen 场景）。

        :return: 默认终态状态码列表（与人工链路 _is_end_status 同口径的 7 个状态码）。
        """
        return [
            "resolved",
            "closed",
            "rejected",
            "non_problem",
            "design_as_expected",
            "user_misoperation",
            "duplicated",
        ]

    @classmethod
    def normalize_resolved_statuses(cls, value: Any) -> list[str]:
        """
        归一化解决时间终态名单配置（snowPull/sgPull.resolvedStatuses 通用）。

        :param value: 原始配置（字符串逗号分隔或数组均可）。
        :return: 非空状态码列表；空数组=关闭解决时间同步能力（保留空不回填默认值）。
        """
        if isinstance(value, str):
            items = value.split(",")
        elif isinstance(value, list):
            items = value
        else:
            items = []
        return [str(item or "").strip() for item in items if str(item or "").strip()]

    @classmethod
    def normalize_handling_rules(cls, config: dict[str, Any]) -> None:
        """两侧独立保存外部状态名单，空名单不回填，兼容原有映射模式。"""
        config["handlingMode"] = "external" if config.get("handlingMode") == "external" else "mapped"
        for key, default in (("requiredExternalStatuses", []), ("resolvedExternalStatuses", ["transfered"])):
            config[key] = list(dict.fromkeys(cls.normalize_resolved_statuses(config.get(key, default))))

    @classmethod
    def default_service_now_pull_config(cls) -> dict[str, Any]:
        """
        构建 ServiceNow 工单拉取（snowPull）默认配置。

        :return: ServiceNow 拉取配置默认值；tables 默认启用 incident、关闭 sc_task。
        """
        return {
            "enabled": False,
            # ServiceNow 实例地址（如 https://dfiretailgroupdev.service-now.com）
            "instanceUrl": "",
            # 凭证绑定 ID（basic_auth 投影），账密不落配置明文
            "credentialBindingId": "",
            # 增量窗口基数（分钟）；实际窗口 = windowMinutes × windowOverlapMultiplier
            "windowMinutes": 30,
            # 窗口重叠倍数：覆盖调度间隔边界与时钟偏差，重复拉到的靠快照哈希去重
            "windowOverlapMultiplier": 3,
            "pageSize": 200,
            # 来源冲突策略：skip（默认，存量单属 bitable_pull 时跳过）/ overwrite（SN 数据为准）
            "conflictPolicy": "skip",
            # 查询覆盖叠加增量窗口开关：true=过滤条件 AND 窗口同时生效；false=override 全量拉取
            "overrideApplyWindow": True,
            # SN 优先级数字编码 → 内部 P 码映射
            "priorityMappings": {"1": "P0", "2": "P1", "3": "P2", "4": "P3", "5": "P3"},
            # 解决时间（resolved_at）终态名单：状态映射结果落在名单内=无需处理，无解决时间则补当前时间；
            # 不在名单内（视为需要处理，如 reopen）且有解决时间则清空。置空数组=关闭该能力。
            "resolvedStatuses": cls.default_resolved_statuses(),
            # 各表独立开关与查询覆盖
            "tables": [
                {
                    "table": "incident",
                    "enabled": True,
                    # 非空时整体替换默认的 sys_updated_on 窗口查询（全量补数/自定义过滤入口）
                    "queryOverride": "",
                    "fieldMappings": [],
                    "requiredFields": [],
                },
                {
                    "table": "sc_task",
                    "enabled": False,
                    "queryOverride": "",
                    "fieldMappings": [],
                    "requiredFields": [],
                },
            ],
            "forceSync": False,
            # 评论同步段（二期，独立通道）：数据源为记录本体 comments/work_notes 字段
            # （dv=true 聚合文本拆条；journal 底表 ACL 静默返回空已废弃，见拉取服务注释），
            # 幂等键 snow_comment_v2|sys_id|条目哈希；写评论不动工单 revision、不触发后处理。
            "commentSync": {
                # 客户可见备注（comments）默认同步，总开关默认关（上线灰度用）
                "enabled": False,
                # 内部工作日志（work_notes）默认关：SN 侧内部讨论敏感，可手动打开
                "includeWorkNotes": False,
            },
            # 附件同步段：SN sys_attachment 采集 → 上传飞书位表附件列（默认关）。
            # 目标表/凭证/记录定位复用 bitableWriteback 段配置，仅附件列名独立可配。
            "attachmentSync": {
                # 总开关：默认关（上线灰度用）
                "enabled": False,
                # 目标附件列名（必须存在于 bitableWriteback 目标表且为附件列类型）
                "bitableField": "(IT)工单附件",
            },
            # 接单回写段：对本轮新建且同步成功的工单把 assigned_to 写回 SN 表示已接单（默认关）
            "ackWrite": cls.default_service_now_ack_write_config(),
            # Resolution SLA 独立刷新段：定时查询 task_sla 并定向回写指定列，默认关闭。
            "resolutionSla": cls.default_service_now_resolution_sla_config(),
            # SN 分组未指派状态事件配置，独立于人员规则求值，默认关闭。
            "statusEvents": cls.default_service_now_status_events_config(),
            # 对账段：按工单号反查 SN 真实状态，回刷“已离开拉取过滤范围”的失联工单
            # （queryOverride 过滤掉的单拉取链路永远看不到，靠对账闭环到终态）。详见对账子服务。
            "reconcile": cls.default_service_now_reconcile_config(),
            # 回写段：SN 同步变更反向回写飞书多维表格（查到更新/查不到新增），默认关
            "bitableWriteback": cls.default_service_now_bitable_writeback_config(),
            # 模块回填段：定时任务从多维表格按工单号反查"系统模块"列，
            # 回填 module_id 为空的 SN 直连单（只补空不覆盖，默认关）
            "bitableModuleBackfill": cls.default_service_now_bitable_module_backfill_config(),
        }

    @classmethod
    def default_service_now_ack_write_config(cls) -> dict[str, Any]:
        """
        构建 ServiceNow 接单回写（snowPull.ackWrite）默认配置。

        触发口径：仅本轮"新建且同步成功"的工单回写一次，且仅当 SN 记录 assigned_to
        显示值为空时执行（SN 侧已被人工指派的单跳过）；存量单不补写。

        :return: 接单回写配置默认值。
        """
        return {
            # 总开关：默认关（上线灰度用）
            "enabled": False,
            # 演练模式：true 只记录将 PATCH 的单不真写，观察候选清单无误后再关
            "dryRun": True,
            # 写凭据绑定 ID：留空复用读凭据 credentialBindingId（选配口径）
            "writeCredentialBindingId": "",
            # 要写入 SN assigned_to 的值（SN 用户 sys_id 或显示名，按 assignToIsDisplayValue 解释）
            "assignTo": "",
            # 值形态：false=assignTo 是 sys_id 直写；true=assignTo 是显示名（PATCH 带 sysparm_input_display_value）
            "assignToIsDisplayValue": False,
            # 可重试错误（网络异常/5xx/429）的当轮立即重试次数（0=不重试，上限 5）
            "retryAttempts": 2,
            # 仅恢复已经持久化的首次接单意图，不扫描全部历史空单。
            "recoveryEnabled": True,
            "recoveryBatchSize": 50,
            "recoveryMaxAttempts": 5,
            "recoveryIntervalSeconds": 300,
        }

    @classmethod
    def default_service_now_resolution_sla_config(cls) -> dict[str, Any]:
        """构建 ServiceNow Resolution SLA 独立刷新默认配置。"""
        return {
            "enabled": False,
            "dryRun": True,
            "batchSize": 50,
            "maxTickets": 500,
            "slaNameKeywords": ["Resolution"],
            "bitableField": "Resolution Business Time Left",
            # SLA 截止时刻回写列（近似推算值，business 时间跨非工作时段偏晚）；空=不回写该列
            "dueAtBitableField": "",
            # 字段→位表列映射清单（2026-12-20 起）：支持把 SLA 任务维护的任意键直写任意列，
            # 可写键白名单见 SLA_WRITEBACK_FIELD_KEYS；与旧 bitableField/dueAtBitableField 合并存效
            "writebackFields": [],
        }

    @classmethod
    def default_service_now_status_events_config(cls) -> dict[str, Any]:
        """构建 ServiceNow 外部事实状态事件默认配置。"""
        return {
            "enabled": False,
            "status": "handle_one",
            "groupNameKeywords": [],
            "tables": ["incident", "sc_task"],
            "excludeStates": ["Resolved", "Closed", "Canceled"],
        }

    @classmethod
    def normalize_service_now_resolution_sla_config(cls, value: Any) -> dict[str, Any]:
        """归一化 Resolution SLA 刷新配置，保留文本列和可控批量上限。"""
        source = value if isinstance(value, dict) else {}
        merged = {**cls.default_service_now_resolution_sla_config(), **source}
        merged["enabled"] = SyncUtil.to_bool(merged.get("enabled"), False)
        merged["dryRun"] = SyncUtil.to_bool(merged.get("dryRun"), True)
        merged["batchSize"] = min(max(SyncUtil.safe_int(merged.get("batchSize")) or 50, 1), 200)
        merged["maxTickets"] = min(max(SyncUtil.safe_int(merged.get("maxTickets")) or 500, 1), 5000)
        keywords = merged.get("slaNameKeywords") if isinstance(merged.get("slaNameKeywords"), list) else []
        merged["slaNameKeywords"] = list(dict.fromkeys(
            str(item or "").strip() for item in keywords if str(item or "").strip()
        )) or ["Resolution"]
        merged["bitableField"] = (
            str(merged.get("bitableField") or "Resolution Business Time Left").strip()
            or "Resolution Business Time Left"
        )
        # SLA 截止时刻回写列：留空=只落库不回写（默认空，开启需用户在位表建列后填列名）
        merged["dueAtBitableField"] = str(merged.get("dueAtBitableField") or "").strip()
        # 字段→位表列映射清单归一化：白名单过滤 + 去重（同一内部字段只保留最后一条）；
        # 与旧 bitableField/dueAtBitableField 在 SLA 服务运行时合并生效，旧键无需迁移
        merged["writebackFields"] = cls._normalize_sla_writeback_fields(merged.get("writebackFields"))
        return merged

    # SLA 任务可写原始和统一格式的三类字段。
    SLA_WRITEBACK_FIELD_KEYS = (
        "resolutionBusinessTimeLeft",
        "resolutionSlaDueAt",
        "resolutionSlaRemainingSeconds",
        "slaDueAt", "slaCountdown", "slaRemainingSeconds",
    )

    @classmethod
    def _normalize_sla_writeback_fields(cls, value: Any) -> list[dict[str, str]]:
        """
        归一化 SLA 字段→位表列映射清单（纯函数）。

        实现过程：
        1. 逐条校验结构（field/bitabiField 均为非空文本）；
        2. field 只允许 SLA_WRITEBACK_FIELD_KEYS 白名单内的键；
        3. 同一 field 重复时保留最后一条（后配覆盖先配）。

        :param value: 原始映射清单。
        :return: 归一化后的清单 [{field, bitableField}]，保持配置顺序。
        """
        rows = value if isinstance(value, list) else []
        normalized: dict[str, str] = {}
        for row in rows:
            if not isinstance(row, dict):
                continue
            field_name = str(row.get("field") or "").strip()
            bitable_field = str(row.get("bitableField") or "").strip()
            if not field_name or not bitable_field or field_name not in cls.SLA_WRITEBACK_FIELD_KEYS:
                continue
            normalized[field_name] = bitable_field
        return [
            {"field": field_name, "bitableField": bitable_field}
            for field_name, bitable_field in normalized.items()
        ]

    @classmethod
    def normalize_service_now_status_events_config(cls, value: Any) -> dict[str, Any]:
        """归一化 SN 分组未指派状态事件配置。"""
        source = value if isinstance(value, dict) else {}
        merged = {**cls.default_service_now_status_events_config(), **source}
        merged["enabled"] = SyncUtil.to_bool(merged.get("enabled"), False)
        merged["status"] = str(merged.get("status") or "handle_one").strip() or "handle_one"
        keywords = merged.get("groupNameKeywords") if isinstance(merged.get("groupNameKeywords"), list) else []
        merged["groupNameKeywords"] = list(dict.fromkeys(
            str(item or "").strip() for item in keywords if str(item or "").strip()
        ))
        tables = merged.get("tables") if isinstance(merged.get("tables"), list) else []
        merged["tables"] = list(dict.fromkeys(
            str(item or "").strip() for item in tables if str(item or "").strip()
        )) or ["incident", "sc_task"]
        states = merged.get("excludeStates") if isinstance(merged.get("excludeStates"), list) else []
        merged["excludeStates"] = list(dict.fromkeys(
            str(item or "").strip() for item in states if str(item or "").strip()
        )) or ["Resolved", "Closed", "Canceled"]
        return merged

    @classmethod
    def default_service_now_reconcile_config(cls) -> dict[str, Any]:
        """
        构建 ServiceNow 对账（snowPull.reconcile）默认配置。

        双轨口径：snowPull 来源单（extra_data 含 service_now_pull 标记）全量状态回刷；
        多维表格等 legacy 来源单仅终态回刷（防 SN 标准状态把业务细粒度状态打粗）。

        :return: 对账配置默认值。
        """
        return {
            # 总开关：默认关（上线灰度用）
            "enabled": False,
            # 演练模式：true 只记录将对账出的动作不写库，观察差集准确后再关
            "dryRun": True,
            # 参与对账的内部状态白名单（候选状态）；不在名单内的单不反查
            "candidateStatuses": [
                "pending",
                "processing",
                "handle_one",
                "pending_one",
                "processing_one",
                "processing_two",
                "wait_dev",
                "dev_done",
                "wait_release",
                "wait_verify",
                "wait_user",
            ],
        # 仅对非直连历史单使用，直连单不以内部状态表达不可见。
            "missingStatus": "wait_user",
            # numberIN 单批工单号数（控制 URL 长度）
            "batchSize": 50,
            # 保护期（分钟）：最近更新过的单跳过本轮对账，防与拉取链路竞态误判
            "minAgeMinutes": 30,
            # legacy 来源单（无 service_now_pull 标记）是否参与对账
            "legacyEnabled": True,
            # legacy 来源单仅当状态映射结果落在该名单内才回刷（默认只认终态，
            # 防止 SN 粗粒度状态覆盖多维表格维护的业务细粒度中间态）
            "legacyFinalStatuses": ["closed"],
            # 跟踪单公平轮转，终态降低复查频率以发现外部重开。
            "maxCandidates": 500,
            "terminalStatuses": ["closed", "rejected"],
            "terminalRecheckHours": 24,
        }

    @classmethod
    def normalize_service_now_ack_write_config(cls, value: Any) -> dict[str, Any]:
        """
        归一化 ServiceNow 接单回写配置（snowPull.ackWrite）。

        :param value: 原始配置（可能为空或结构不完整）。
        :return: 带默认值与类型约束的配置。
        """
        source = value if isinstance(value, dict) else {}
        merged = {**cls.default_service_now_ack_write_config(), **source}
        merged["enabled"] = SyncUtil.to_bool(merged.get("enabled"), False)
        merged["dryRun"] = SyncUtil.to_bool(merged.get("dryRun"), True)
        merged["writeCredentialBindingId"] = str(merged.get("writeCredentialBindingId") or "").strip()
        merged["assignTo"] = str(merged.get("assignTo") or "").strip()
        merged["assignToIsDisplayValue"] = SyncUtil.to_bool(merged.get("assignToIsDisplayValue"), False)
        # 可重试次数：缺省/负数回退 2，上限 5（负数视为非法输入而非 0）
        retry_attempts = SyncUtil.safe_int(merged.get("retryAttempts"))
        merged["retryAttempts"] = min(
            max(retry_attempts if retry_attempts is not None and retry_attempts >= 0 else 2, 0), 5
        )
        merged["recoveryEnabled"] = SyncUtil.to_bool(merged.get("recoveryEnabled"), True)
        merged["recoveryBatchSize"] = min(max(SyncUtil.safe_int(merged.get("recoveryBatchSize")) or 50, 1), 200)
        merged["recoveryMaxAttempts"] = min(max(SyncUtil.safe_int(merged.get("recoveryMaxAttempts")) or 5, 1), 20)
        merged["recoveryIntervalSeconds"] = min(
            max(SyncUtil.safe_int(merged.get("recoveryIntervalSeconds")) or 300, 60), 86400
        )
        return merged

    @classmethod
    def normalize_service_now_reconcile_config(cls, value: Any) -> dict[str, Any]:
        """
        归一化 ServiceNow 对账配置。

        :param value: 原始配置（可能为空或结构不完整）。
        :return: 带默认值与类型约束的配置。
        """
        source = value if isinstance(value, dict) else {}
        merged = {**cls.default_service_now_reconcile_config(), **source}
        merged["enabled"] = SyncUtil.to_bool(merged.get("enabled"), False)
        merged["dryRun"] = SyncUtil.to_bool(merged.get("dryRun"), True)
        # 候选状态白名单：只保留非空状态码并去重
        statuses: list[str] = []
        raw_statuses = merged.get("candidateStatuses") if isinstance(merged.get("candidateStatuses"), list) else []
        for item in raw_statuses:
            status_code = str(item or "").strip()
            if status_code and status_code not in statuses:
                statuses.append(status_code)
        merged["candidateStatuses"] = statuses
        merged["missingStatus"] = str(merged.get("missingStatus") or "").strip()
        merged["batchSize"] = min(max(SyncUtil.safe_int(merged.get("batchSize")) or 50, 1), 200)
        merged["minAgeMinutes"] = min(max(SyncUtil.safe_int(merged.get("minAgeMinutes")) or 30, 0), 1440)
        merged["legacyEnabled"] = SyncUtil.to_bool(merged.get("legacyEnabled"), True)
        legacy_statuses: list[str] = []
        raw_legacy = merged.get("legacyFinalStatuses") if isinstance(merged.get("legacyFinalStatuses"), list) else []
        for item in raw_legacy:
            status_code = str(item or "").strip()
            if status_code and status_code not in legacy_statuses:
                legacy_statuses.append(status_code)
        merged["legacyFinalStatuses"] = legacy_statuses
        merged["maxCandidates"] = min(max(SyncUtil.safe_int(merged.get("maxCandidates")) or 500, 1), 5000)
        merged["terminalRecheckHours"] = min(
            max(SyncUtil.safe_int(merged.get("terminalRecheckHours")) or 24, 1), 720
        )
        terminal = merged.get("terminalStatuses") if isinstance(merged.get("terminalStatuses"), list) else []
        merged["terminalStatuses"] = list(dict.fromkeys(
            str(item or "").strip() for item in terminal if str(item or "").strip()
        )) or ["closed", "rejected"]
        return merged

    @classmethod
    def default_service_now_bitable_writeback_config(cls) -> dict[str, Any]:
        """
        构建 ServiceNow 拉取回写多维表格（snowPull.bitableWriteback）默认配置。

        场景：SN 同步产生的工单变更，反向回写到飞书多维表格——
        按自定义字段（如工单编号列）反查目标记录，查到则按映射更新，查不到可新增。

        :return: 回写配置默认值（总开关默认关，dryRun 默认开，灰度口径与对账段一致）。
        """
        return {
            # 总开关：默认关（上线灰度用）
            "enabled": False,
            # 演练模式：true 只计算差异不真写（前端可看"将写入什么"），验证后再关
            "dryRun": True,
            # 独立飞书应用凭证（可选）；留空时按 bitableCommon → feishuAuth 顺序兜底合并
            "appId": "",
            "appSecret": "",
            # 目标表 appToken/tableId；留空时按独立配置优先、bitableCommon/feishuAuth 兜底合并
            "appToken": "",
            "tableId": "",
            # 触发范围条件表达式（群推送同引擎）：空=全部同步变更单
            "condition": "",
            # 记录查找：mode=field_match 按自定义字段反查 | record_id 优先用工单已存记录ID（无则降级 field_match）
            "lookup": {
                "mode": "field_match",
                # 反查用的多维表格字段名（如工单编号列标题）
                "bitableField": "工单编号",
                # 对应内部工单字段名（如 ticket_no）
                "ticketField": "ticket_no",
            },
            # 反查不到记录时是否新增
            "createWhenMissing": True,
            # 字段映射：bitableField=表格列名；ticketField=内部工单字段；
            # valueType=text/single_select/user/date（类型感知写入）；
            # valueMap=内部值→表格选项文本（single_select 必配）；emailField=人员字段解析 open_id 用的邮箱来源字段
            "fieldMappings": [],
        }

    @classmethod
    def normalize_service_now_bitable_writeback_config(cls, value: Any) -> dict[str, Any]:
        """
        归一化 ServiceNow 回写多维表格配置（snowPull.bitableWriteback）。

        :param value: 原始配置（可能为空或结构不完整）。
        :return: 带默认值与类型约束的配置。
        """
        source = value if isinstance(value, dict) else {}
        merged = {**cls.default_service_now_bitable_writeback_config(), **source}
        merged["enabled"] = SyncUtil.to_bool(merged.get("enabled"), False)
        merged["dryRun"] = SyncUtil.to_bool(merged.get("dryRun"), True)
        # 独立飞书应用凭证归一化（与 appToken/tableId 同口径：strip 后留空走兜底链）
        merged["appId"] = str(merged.get("appId") or "").strip()
        merged["appSecret"] = str(merged.get("appSecret") or "").strip()
        merged["appToken"] = str(merged.get("appToken") or "").strip()
        merged["tableId"] = str(merged.get("tableId") or "").strip()
        merged["condition"] = str(merged.get("condition") or "").strip()
        merged["createWhenMissing"] = SyncUtil.to_bool(merged.get("createWhenMissing"), True)
        raw_lookup = merged.get("lookup") if isinstance(merged.get("lookup"), dict) else {}
        lookup_mode = str(raw_lookup.get("mode") or "field_match").strip().lower()
        merged["lookup"] = {
            "mode": lookup_mode if lookup_mode in {"field_match", "record_id"} else "field_match",
            "bitableField": str(raw_lookup.get("bitableField") or "工单编号").strip(),
            "ticketField": str(raw_lookup.get("ticketField") or "ticket_no").strip(),
        }
        # 字段映射归一化：普通映射需内部字段，附件映射只需目标附件列；valueType 限定枚举
        # attachment：SG 拉取附件写入飞书附件列（现取现传 + 按文件名幂等追加）
        raw_mappings = merged.get("fieldMappings") if isinstance(merged.get("fieldMappings"), list) else []
        normalized_mappings: list[dict[str, Any]] = []
        value_types = {"text", "single_select", "user", "date", "number", "attachment"}
        for item in raw_mappings:
            if not isinstance(item, dict):
                continue
            bitable_field = str(item.get("bitableField") or "").strip()
            ticket_field = str(item.get("ticketField") or "").strip()
            value_type = str(item.get("valueType") or "text").strip().lower()
            value_type = value_type if value_type in value_types else "text"
            if not bitable_field or (value_type != "attachment" and not ticket_field):
                continue
            # 附件来源固定为 SG 已保存附件，内部字段不参与转换。
            if value_type == "attachment":
                ticket_field = ""
            raw_value_map = item.get("valueMap") if isinstance(item.get("valueMap"), dict) else {}
            value_map = {
                str(key).strip(): str(val).strip()
                for key, val in raw_value_map.items()
                if str(key).strip() and str(val).strip()
            }
            normalized_mappings.append({
                "bitableField": bitable_field,
                "ticketField": ticket_field,
                "valueType": value_type if value_type in value_types else "text",
                "valueMap": value_map,
                # 人员字段专用：open_id 解析用的邮箱来源内部字段（空则退回姓名匹配群成员缓存）
                "emailField": str(item.get("emailField") or "").strip(),
                # 仅填空开关（默认关）：开启后目标列已有值时跳过写入（系统不覆盖表格人工值，
                # 仅目标列为空时写系统值；模块列等对端人工维护口径使用）
                "fillIfEmpty": SyncUtil.to_bool(item.get("fillIfEmpty"), False),
                # 空值清空开关（默认关，仅 date/text 类型生效）：开启后内部字段无值且目标列有值时，
                # 写 null 清空表格单元格（解决时间 reopen 清空等"DB 值随之撤回"口径使用）
                "clearWhenEmpty": SyncUtil.to_bool(item.get("clearWhenEmpty"), False),
            })
        merged["fieldMappings"] = normalized_mappings
        return merged

    @classmethod
    def default_service_now_bitable_module_backfill_config(cls) -> dict[str, Any]:
        """
        构建 ServiceNow 模块回填（snowPull.bitableModuleBackfill）默认配置。

        场景：SN 直连单同步时无法从 SN 侧解析出模块（module_id 为空），人工在
        飞书多维表格中修正了"系统模块"列；本配置驱动定时任务从表格按工单号反查
        模块文本，回填到系统内 module_id 为空的工单。

        覆盖口径（用户拍板 2026-12-17）：默认只补空不覆盖——系统里已有模块（含 AI 分类补出的）
        的工单一律不回填；可开 overrideExisting 切换为覆盖模式：表格"系统模块"有值且解析成功的
        工单始终以表格值覆盖系统模块（旧模块值留痕）；表格"系统模块"列留空的行两种模式下都
        天然不参与（不会把系统值清成空）。pushAfterBackfill 开启时模块实际变化的单联动自动群推送。

        :return: 模块回填配置默认值（总开关默认关，dryRun 默认开，灰度口径与回写段一致）。
        """
        return {
            # 总开关：默认关（上线灰度用）
            "enabled": False,
            # 演练模式：true 只统计匹配结果不写库，验证解析准确后再关
            "dryRun": True,
            # 数据源表 appToken/tableId；留空回退 bitableCommon（与回写段合并语义一致）
            "appToken": "",
            "tableId": "",
            # 工单号反查列名（多维表格列标题，与 bitablePull.ticketNoField 同源）
            "ticketNoField": "(IT)SNow工单号_TICKET_NO",
            # 系统模块列名（多维表格列标题）
            "moduleField": "系统模块",
            # 单次任务最多回填工单数（防首轮回填通知量过大，0=不限制）
            "maxTicketsPerRun": 100,
            # 回填成功后是否重放工单→人员映射规则（补空只补空处理人；覆盖模式走完整重求值）
            "replayAssignment": True,
            # 覆盖模式（默认关）：开启后表格模块有值且解析成功即覆盖系统模块（含已有模块的单，
            # 旧模块值留痕）；关闭时保持"只补空"守卫，已有模块一律不动
            "overrideExisting": False,
            # 回填/覆盖后自动群推送（默认关）：模块实际变化的单尝试自动群推送，
            # 沿用现有推送条件/场景开关/发送一次去重门槛（已发送过的单不会重复发）
            "pushAfterBackfill": False,
        }

    @classmethod
    def normalize_service_now_bitable_module_backfill_config(cls, value: Any) -> dict[str, Any]:
        """
        归一化 ServiceNow 模块回填配置（snowPull.bitableModuleBackfill）。

        :param value: 原始配置（可能为空或结构不完整）。
        :return: 带默认值与类型约束的配置。
        """
        source = value if isinstance(value, dict) else {}
        merged = {**cls.default_service_now_bitable_module_backfill_config(), **source}
        merged["enabled"] = SyncUtil.to_bool(merged.get("enabled"), False)
        merged["dryRun"] = SyncUtil.to_bool(merged.get("dryRun"), True)
        merged["appToken"] = str(merged.get("appToken") or "").strip()
        merged["tableId"] = str(merged.get("tableId") or "").strip()
        merged["ticketNoField"] = str(merged.get("ticketNoField") or "").strip() or "(IT)SNow工单号_TICKET_NO"
        merged["moduleField"] = str(merged.get("moduleField") or "").strip() or "系统模块"
        # 单次上限夹取：0（不限制）或 1~500
        max_per_run = SyncUtil.safe_int(merged.get("maxTicketsPerRun"))
        merged["maxTicketsPerRun"] = 0 if max_per_run <= 0 else min(max(max_per_run, 1), 500)
        merged["replayAssignment"] = SyncUtil.to_bool(merged.get("replayAssignment"), True)
        # 覆盖模式开关（默认关）：开启后表格模块覆盖系统已有模块（留痕旧值）
        merged["overrideExisting"] = SyncUtil.to_bool(merged.get("overrideExisting"), False)
        # 回填后自动群推送开关（默认关）：模块实际变化时沿用现有推送链路门槛
        merged["pushAfterBackfill"] = SyncUtil.to_bool(merged.get("pushAfterBackfill"), False)
        return merged

    # --- migrated from TicketSyncService._default_group_push_config ---

    @classmethod
    def default_group_member_sync_config(cls) -> dict[str, Any]:
        """
        构建工单飞书群成员同步默认配置。

        群成员定时拉取到本地缓存表，供工单手动发消息输入框 @ 人（本地联系人查询）使用。
        支持手动指定多个群（chatIds），不与群推送的群配置联动（两处群集合语义不同：
        推送群是发消息目标，成员同步群是联系人来源，后者通常包含前者）。

        :return: 群成员同步配置默认值。
        """
        return {
            # 手动指定的待同步群 chat_id 列表；为空时回退群推送优先级路由中配置的群并集
            "chatIds": [],
            # 是否启用定时同步（关闭后定时任务跳过，手动刷新接口不受影响）
            "enabled": True,
            # 单次同步的邮箱详情查询间隔基数（秒），防御性配置保留默认即可
            "detailFetchIntervalSec": 0.05,
            # 独立飞书应用凭证（可选）；留空时回退统一凭证 feishuAuth，再回退 groupPush 段凭证
            "appId": "",
            "appSecret": "",
        }

    @classmethod
    def normalize_group_member_sync_config(cls, value: Any) -> dict[str, Any]:
        """
        归一化群成员同步配置。

        :param value: 原始配置（可能为空或结构不完整）。
        :return: 归一化后的 groupMemberSync 配置。
        """
        config = value if isinstance(value, dict) else {}
        merged = {**cls.default_group_member_sync_config(), **config}
        chat_ids: list[str] = []
        raw_ids = merged.get("chatIds")
        if isinstance(raw_ids, list):
            for item in raw_ids:
                chat_id = str(item or "").strip()
                if chat_id and chat_id not in chat_ids:
                    chat_ids.append(chat_id)
        merged["chatIds"] = chat_ids
        merged["enabled"] = bool(merged.get("enabled", True))
        merged["appId"] = str(merged.get("appId") or "").strip()
        merged["appSecret"] = str(merged.get("appSecret") or "").strip()
        try:
            interval = float(merged.get("detailFetchIntervalSec") or 0.05)
        except Exception:
            interval = 0.05
        merged["detailFetchIntervalSec"] = max(0.0, min(interval, 2.0))
        return merged

    @classmethod
    def default_group_push_config(cls) -> dict[str, Any]:
        """
        构建工单群推送默认配置。

        :return: 群推送配置默认值。
        """
        return {
            "enabled": False,
            "sendMode": "push_config",
            "pushIds": [],
            "appChatIds": [],
            "autoPushCondition": "",
            "priorityRoutes": [],
            # 圈人规则列表：条件表达式 → targets（固定邮箱/字段）→ fallbacks（兜底）。
            # 留空表示不启用规则，群消息圈人回退四角色解析的现有行为。
            "mentionRules": [],
            # 命中策略：first 第一条命中规则生效 / all 所有命中规则并集。
            "mentionRuleHitStrategy": "first",
            "sendAfterExternalSync": False,
            "sendAfterRemotePull": False,
            "sendAfterBitablePull": False,
            "sendAfterManualCreate": False,
            "sendAfterSnowPull": False,
            "sendAfterSgPull": False,
            "template": "",
            "manualTemplate": "",
            "aiResultFollowUp": {
                # AI 分析完成后向工单群话题回帖分析结果；默认整体关闭，上线零行为变化。
                "enabled": False,
                # none 不推送 / success 仅成功 / failed 仅失败 / always 成功失败都推；取消态永不推送。
                "sendOn": "none",
                "replyInThread": True,
                "template": "",
                # 无话题锚点时的处理策略：skip 记日志跳过（默认，防止对已有群消息的工单重复发送）；
                # send_then_reply 先补发一条工单信息消息建立话题再回帖。
                "noAnchorStrategy": "skip",
                # 幂等粒度：false 任务级（默认，同一任务只回一次，多次分析多次回帖）；
                # true 工单级（该工单只要回帖成功过一次，后续分析不再回帖）。
                "oncePerTicket": False,
                # 消息形态（仅回帖模板留空时生效）：card 飞书卡片（默认）/ text 默认纯文本模板；
                # 配置了自定义回帖模板时始终按模板发纯文本。
                "messageStyle": "card",
                # 卡片模式展示字段白名单（取值见 TicketAiResultReplyCardService.CARD_FIELD_KEYS）；
                # 留空默认全量展示，配置后只渲染对应区块。
                "cardFields": [],
                # 卡片内链接来源，独立配置、不做自动兜底：external=外部工单链接（默认，
                # 行为与历史版本一致）；platform=平台详情页链接（需环境配置 WEB_BASE_URL，
                # 未配置时卡片内无链接可用，工单号/按钮退化为纯文本）。
                "cardLinkSource": "external",
            },
        }

    @classmethod
    def _normalize_ai_result_follow_up_config(cls, value: Any) -> dict[str, Any]:
        """
        归一化 AI 分析结果话题回帖配置。

        :param value: 原始配置（可能为空或结构不完整）。
        :return: 归一化后的 aiResultFollowUp 配置。
        """
        config = value if isinstance(value, dict) else {}
        send_on = str(config.get("sendOn") or "none").strip().lower()
        if send_on not in {"none", "success", "failed", "always"}:
            send_on = "none"
        no_anchor_strategy = str(config.get("noAnchorStrategy") or "skip").strip().lower()
        if no_anchor_strategy not in {"skip", "send_then_reply"}:
            no_anchor_strategy = "skip"
        message_style = str(config.get("messageStyle") or "card").strip().lower()
        if message_style not in {"card", "text"}:
            message_style = "card"
        # 卡片内链接来源：external=外部工单链接（默认）/ platform=平台详情页链接；
        # 两者独立配置不做自动兜底，非法取值回退 external。
        card_link_source = str(config.get("cardLinkSource") or "external").strip().lower()
        if card_link_source not in {"external", "platform"}:
            card_link_source = "external"
        return {
            "enabled": bool(config.get("enabled")),
            "sendOn": send_on,
            "replyInThread": bool(config.get("replyInThread", True)),
            "template": str(config.get("template") or "").strip(),
            "noAnchorStrategy": no_anchor_strategy,
            "oncePerTicket": bool(config.get("oncePerTicket", False)),
            "messageStyle": message_style,
            # 卡片展示字段白名单；无效字段剔除，留空表示默认全量展示。
            "cardFields": TicketAiResultReplyCardService.normalize_card_fields(config.get("cardFields")),
            # 卡片内链接来源（独立配置，external/platform）。
            "cardLinkSource": card_link_source,
        }

    # --- migrated from TicketSyncService._default_message_sync_config ---

    @classmethod
    def default_message_sync_config(cls) -> dict[str, Any]:
        """
        构建工单评论多端同步默认配置。

        :return: 评论同步配置默认值。
        """
        return {
            "enabled": False,
            "feishuEventEnabled": False,
            "feishuWsEnabled": False,
            "feishuWsEncryptKey": "",
            "feishuWsVerificationToken": "",
            "allowedChatIds": [],
            "ignoreBotOpenIds": [],
            "syncFeishuCommentToTicket": True,
            "syncFeishuCommentToBitable": False,
            "syncTicketCommentToBitable": False,
            "syncTicketCommentToFeishuThread": False,
            "syncBitableNewStepToFeishuThread": False,
            "syncBitableRecordComments": False,
            "bitableRecordCommentMaxTickets": 200,
            "bitableRecordCommentApiPath": "",
            # 长连接对账兜底：定时拉取群历史消息比对补录，规避长连接静默丢消息
            "reconcileLookbackMinutes": 120,
            "reconcileChatIds": [],
            "bitableStepReasonField": "stepReason",
            "bitableTicketNoField": "ticketNo",
            "appendStepReasonFormat": "{date} {user}：{content}",
            # 飞书卡片快捷操作总开关：AI 结果回帖卡片渲染快捷按钮 + 回调允许执行（默认关闭，上线零行为变化）
            "cardActionEnabled": False,
            # @机器人 统一意图识别总开关：话题内 @机器人 任意消息经轻量 AI 识别意图后分发
            # （分析/继续分析/重新分析/统计/拉日志/帮助/自由问答），无关键词配置（默认关闭）
            "aiCommandEnabled": False,
            # @机器人 自由问答开关：意图识别为"普通问答"时，结合工单上下文调用轻量 AI
            # 回答并回帖话题；关闭时该类消息落普通评论（指令意图不受此开关影响）
            "aiFreeCommandEnabled": False,
            # 自由问答独立 Provider/模型/超时（全部留空回退 AI 分类任务配置）
            "aiFreeCommandConfig": {
                "providerCode": "",
                "modelName": "",
                "timeoutSec": 60,
            },
        }

    # --- migrated from TicketSyncService._default_person_reminder_config ---

    @classmethod
    def default_person_reminder_config(cls) -> dict[str, Any]:
        """
        构建按人催办默认配置。

        :return: 人维度催办配置默认值。
        """
        return {
            "enabled": False,
            "sendMode": "push_config",
            "dataSource": "bitable",
            "pushIds": [],
            "appId": "",
            "appSecret": "",
            "feishuAppId": "",
            "feishuAppSecret": "",
            "appToken": "",
            "tableId": "",
            "viewId": "",
            "filterFormula": "",
            "personField": "",
            "timeField": "",
            "thresholdMinutes": 30,
            "messageTemplate": "",
            "rowsMarkdownTemplate": "",
            "maxRowsPerPerson": 20,
            "pageSize": 500,
            # 收件人圈定模式：person=按数据中的人员字段聚合（现有行为）；rule=按 receiverRules 条件圈收件人。
            "circleMode": "person",
            # rule 模式收件人规则，结构与群推送 mentionRules 一致。
            "receiverRules": [],
            # 固定收件人（邮箱/姓名列表）：非空时催办清单整单直发这些收件人，
            # 优先级高于 circleMode/receiverRules，可由定时任务 kwargs 级覆盖。
            "receivers": [],
        }

    @classmethod
    def default_version_registration_check_config(cls) -> dict[str, Any]:
        """
        构建工单版本登记对账默认配置。

        实现过程：配置段对应「工单版本登记对账」通知能力，飞书连接字段留空时
        运行时按「本段 → bitableCommon → feishuAuth」顺序继承（resolve_bitable_runtime_config）。

        :return: 版本登记对账配置默认值。
        """
        return {
            "enabled": False,
            "sendMode": "feishu_app",
            "pushIds": [],
            "appId": "",
            "appSecret": "",
            # 多维表格链接：支持 wiki 链接（自动解析 obj_token）或 base 直链。
            "spaceUrl": "",
            "tableId": "",
            "viewId": "",
            # 登记工单号字段名（如「CR# or IN# or Jira No.」），与表格列名完全一致。
            "crField": "",
            # 表格发布版本字段名，选填：未配置时只做登记对比，不做版本一致性检查（记日志说明）。
            "versionField": "",
            # 仅对比这些版本键（version_key），留空=全部启用版本。
            "versionKeys": [],
            # 状态过滤默认关闭：留空=不过滤任何状态（含已关闭工单都参与对账）。
            "excludedStatuses": [],
            # 版本号范围过滤（闭区间，按点分段数字比较），如 minVersion=1.1.1.1 表示只检查
            # 大于等于 1.1.1.1 的版本；留空=不限制。
            "minVersion": "",
            "maxVersion": "",
            "pageSize": 500,
            # 固定收件人（邮箱或姓名，姓名经系统用户表解析邮箱）。
            "receivers": [],
            "messageTemplate": "",
            "rowTemplate": "",
            # 版本不一致清单行模板，留空使用内置默认。
            "mismatchRowTemplate": "",
            # 消息中最多展示行数，超出截断提示。
            "maxRowsInMessage": 100,
        }

    # --- migrated from TicketSyncService._default_summary_report_config ---

    @classmethod
    def normalize_version_registration_check_config(cls, value: Any) -> dict[str, Any]:
        """
        归一化版本登记对账配置（供配置保存与任务覆盖合并后复用）。

        实现过程：与 normalize_sync_config 中该段的归一化保持同一套规则，
        独立成方法避免覆盖合并路径漏掉归一化。

        :param value: 原始配置。
        :return: 归一化后的配置。
        """
        source = value if isinstance(value, dict) else {}
        merged = {**cls.default_version_registration_check_config(), **source}
        merged["enabled"] = bool(merged.get("enabled"))
        merged["sendMode"] = TicketSyncNotifyService._normalize_send_mode(merged.get("sendMode"))
        merged["pushIds"] = TicketSyncNotifyService._normalize_push_ids(merged.get("pushIds"))
        merged["appId"] = str(merged.get("appId") or "").strip()
        merged["appSecret"] = str(merged.get("appSecret") or "").strip()
        merged["spaceUrl"] = str(merged.get("spaceUrl") or "").strip()
        merged["tableId"] = str(merged.get("tableId") or "").strip()
        merged["viewId"] = str(merged.get("viewId") or "").strip()
        merged["crField"] = str(merged.get("crField") or "").strip()
        merged["versionField"] = str(merged.get("versionField") or "").strip()
        merged["versionKeys"] = cls._normalize_version_registration_str_list(merged.get("versionKeys"))
        # 状态过滤默认关闭：留空=不过滤任何状态；填写后才生效。
        merged["excludedStatuses"] = cls._normalize_version_registration_str_list(
            merged.get("excludedStatuses")
        )
        merged["minVersion"] = str(merged.get("minVersion") or "").strip()
        merged["maxVersion"] = str(merged.get("maxVersion") or "").strip()
        merged["pageSize"] = min(max(SyncUtil.safe_int(merged.get("pageSize")) or 500, 1), 500)
        from modules.ticket.service.sync.ticket_group_mention_rule_service import TicketGroupMentionRuleService

        merged["receivers"] = TicketGroupMentionRuleService.normalize_receivers(merged.get("receivers"))
        merged["messageTemplate"] = str(merged.get("messageTemplate") or "").strip()
        merged["rowTemplate"] = str(merged.get("rowTemplate") or "").strip()
        merged["mismatchRowTemplate"] = str(merged.get("mismatchRowTemplate") or "").strip()
        merged["maxRowsInMessage"] = max(SyncUtil.safe_int(merged.get("maxRowsInMessage")) or 100, 1)
        return merged

    @classmethod
    def _normalize_version_registration_str_list(cls, value: Any) -> list[str]:
        """
        归一化版本登记对账的字符串列表配置（版本键/排除状态）。

        :param value: 原始取值，支持列表或逗号分隔字符串。
        :return: 去空去重后的字符串列表。
        """
        if isinstance(value, str):
            items = [part.strip() for part in value.split(",")]
        elif isinstance(value, list):
            items = [str(item or "").strip() for item in value]
        else:
            items = []
        result: list[str] = []
        for item in items:
            if item and item not in result:
                result.append(item)
        return result
    @classmethod
    def default_summary_report_config(cls) -> dict[str, Any]:
        """
        构建工单汇总通知默认配置。

        :return: 汇总通知配置默认值。
        """
        return {
            "enabled": False,
            "sendMode": "push_config",
            "dataSource": "local",
            "pushIds": [],
            "appChatIds": [],
            "appId": "",
            "appSecret": "",
            "timeField": "create_time",
            "appToken": "",
            "tableId": "",
            "viewId": "",
            "filterFormula": "",
            "statusField": "状态",
            "categoryField": "分类",
            "priorityField": "优先级",
            "bitableTimeField": "",
            "pageSize": 500,
            "aiEnabled": False,
            "aiProviderCode": "",
            "aiPromptCode": "",
            "windowMinutes": 60,
            "endDelayMinutes": 0,
            "startTime": "",
            "endTime": "",
            "includeClosed": True,
            "messageTemplate": "",
        }

    # --- migrated from TicketSyncService._default_remote_sync_config ---

    @classmethod
    def default_remote_sync_config(cls) -> dict[str, Any]:
        """
        构建远端工单同步默认配置。

        :return: 默认远端同步配置。
        """
        return {
            "enabled": False,
            "pullUrl": "",
            "ackUrl": "",
            "consumer": "",
            "sourceSystem": "public",
            "limit": 50,
            "includeClosed": True,
            "timeoutSec": 30,
            "credentialBindingId": "",
            "origin": "",
        }

    # --- migrated from TicketSyncService._default_stat_classification_config ---

    @classmethod
    def default_stat_classification_config(cls) -> dict[str, Any]:
        """
        构建工单分类统计枚举默认配置。

        :return: 分类统计枚举配置。
        """
        return {
            "issueTypes": [dict(item) for item in cls.DEFAULT_TICKET_STAT_CLASSIFICATIONS["issueTypes"]],
            "rootCauseTypes": [dict(item) for item in cls.DEFAULT_TICKET_STAT_CLASSIFICATIONS["rootCauseTypes"]],
            "solutionTypes": [dict(item) for item in cls.DEFAULT_TICKET_STAT_CLASSIFICATIONS["solutionTypes"]],
            "resolutions": [dict(item) for item in cls.DEFAULT_TICKET_STAT_CLASSIFICATIONS["resolutions"]],
            "problemPatterns": [dict(item) for item in cls.DEFAULT_TICKET_STAT_CLASSIFICATIONS["problemPatterns"]],
            # 旧分类（category_name）候选清单：AI 分类统计与同步统一提取共用；可视化维护。
            "categories": list(cls.DEFAULT_TICKET_CATEGORY_CANDIDATES),
            # AI 返回预设外分类时是否自动加入候选清单（默认否：按留空处理，不污染分类维度）。
            "autoExpandCategory": False,
        }

    # --- migrated from TicketSyncService._default_ai_classification_config ---

    @classmethod
    def default_ai_classification_config(cls) -> dict[str, Any]:
        """
        构建工单 AI 分类统计默认配置。

        :return: AI 分类统计配置。
        """
        return {
            **TicketSyncAiConfigService.default_section("aiClassification"),
            "runOnExternalSync": False,
            "runOnRemotePull": False,
            "runOnManualCreate": False,
            "runOnStatusChange": False,
            "runOnBitablePull": False,
            "runOnSnowPull": False,
            "runOnSgPull": False,
            "statusChangeTriggerStatuses": [],
            "statusChangeForceReclassify": False,
            "moduleOptions": [],
        }

    # --- migrated from TicketSyncService._normalize_stat_option_rows ---

    @classmethod
    def normalize_stat_option_rows(cls, value: Any, default_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """
        归一化可视化维护的统计枚举行。

        :param value: 前端提交的枚举行。
        :param default_rows: 默认枚举。
        :return: 去重后的枚举行。
        """
        source_rows = value if isinstance(value, list) else default_rows
        result: list[dict[str, Any]] = []
        seen_values: set[str] = set()
        for row in source_rows:
            if not isinstance(row, dict):
                continue
            option_value = str(row.get("value") or row.get("code") or row.get("id") or "").strip()
            option_label = str(row.get("label") or row.get("name") or option_value).strip()
            if not option_value or option_value in seen_values:
                continue
            normalized_row: dict[str, Any] = {
                "value": option_value,
                "label": option_label or option_value,
            }
            if "isProblem" in row:
                raw_is_problem = row.get("isProblem")
                normalized_row["isProblem"] = raw_is_problem if isinstance(raw_is_problem, bool) else None
            elif "is_problem" in row:
                raw_is_problem = row.get("is_problem")
                normalized_row["isProblem"] = raw_is_problem if isinstance(raw_is_problem, bool) else None
            if str(row.get("remark") or "").strip():
                normalized_row["remark"] = str(row.get("remark") or "").strip()
            for extra_key in (
                "moduleCode",
                "issueTypeId",
                "rootCauseType",
                "resolutionCode",
                "description",
                "positiveExamples",
                "negativeExamples",
                "enabled",
            ):
                if extra_key in row:
                    normalized_row[extra_key] = row.get(extra_key)
            for snake_key, camel_key in (
                ("module_code", "moduleCode"),
                ("issue_type_id", "issueTypeId"),
                ("root_cause_type", "rootCauseType"),
                ("resolution_code", "resolutionCode"),
                ("positive_examples", "positiveExamples"),
                ("negative_examples", "negativeExamples"),
            ):
                if snake_key in row and camel_key not in normalized_row:
                    normalized_row[camel_key] = row.get(snake_key)
            result.append(normalized_row)
            seen_values.add(option_value)
        return result or [dict(item) for item in default_rows]

    # --- migrated from TicketSyncService._normalize_stat_classification_config ---

    @classmethod
    def normalize_stat_classification_config(cls, value: Any) -> dict[str, Any]:
        """
        归一化工单分类统计配置。

        :param value: 原始配置。
        :return: 带默认值的配置。
        """
        source = value if isinstance(value, dict) else {}
        defaults = cls.default_stat_classification_config()
        return {
            "issueTypes": cls.normalize_stat_option_rows(
                source.get("issueTypes") or source.get("issue_types"),
                defaults["issueTypes"],
            ),
            "rootCauseTypes": cls.normalize_stat_option_rows(
                source.get("rootCauseTypes") or source.get("root_cause_types"),
                defaults["rootCauseTypes"],
            ),
            "solutionTypes": cls.normalize_stat_option_rows(
                source.get("solutionTypes") or source.get("solution_types"),
                defaults["solutionTypes"],
            ),
            "resolutions": cls.normalize_stat_option_rows(
                source.get("resolutions"),
                defaults["resolutions"],
            ),
            "problemPatterns": cls.normalize_stat_option_rows(
                source.get("problemPatterns") or source.get("problem_patterns"),
                defaults["problemPatterns"],
            ),
            # 旧分类候选清单：纯字符串列表，去重去空保序；空/非列表时回退默认值。
            "categories": cls.normalize_ticket_category_candidates(
                source.get("categories") or source.get("category_names")
            ),
            # 预设外分类自动扩展开关：仅布尔，默认 False。
            "autoExpandCategory": bool(source.get("autoExpandCategory")),
        }

    @classmethod
    def normalize_ticket_category_candidates(cls, value: Any) -> list[str]:
        """
        归一化旧分类候选清单（纯字符串列表，去重去空保序）。

        :param value: 原始配置值（列表或空）。
        :return: 归一化后的候选清单；输入为空/非法时返回默认清单。
        """
        if not isinstance(value, list):
            return list(cls.DEFAULT_TICKET_CATEGORY_CANDIDATES)
        seen: set[str] = set()
        result: list[str] = []
        for item in value:
            text = str(item or "").strip()
            if not text or text in seen:
                continue
            seen.add(text)
            result.append(text)
        return result or list(cls.DEFAULT_TICKET_CATEGORY_CANDIDATES)

    @classmethod
    def append_ticket_category_candidate(cls, db: Session, category: str, current_user_name: str = "system") -> bool:
        """
        向旧分类候选清单追加一个新分类并持久化（AI 预设外分类自动扩展用）。

        仅在分类不存在于当前清单时追加；已存在时静默返回。失败不抛出（自动扩展是
        附加能力，写失败只影响清单扩充，不影响本次分类结果）。
        :param db: 数据库会话。
        :param category: 待追加的分类名。
        :param current_user_name: 当前用户名（审计用）。
        :return: 是否发生了追加。
        """
        category_text = str(category or "").strip()
        if not category_text:
            return False
        try:
            config = cls.load_sync_config_sync(db)
            stat_config = config.get("statClassification")
            stat_config = stat_config if isinstance(stat_config, dict) else {}
            candidates = cls.normalize_ticket_category_candidates(stat_config.get("categories"))
            if category_text in candidates:
                return False
            candidates.append(category_text)
            stat_config["categories"] = candidates
            config["statClassification"] = stat_config
            cls.update_sync_automation_config_services(db, config, current_user_name)
            logger.info(
                f"AI分类预设外分类已自动加入候选清单: category={category_text}, "
                f"total={len(candidates)}, operator={current_user_name or 'system'}"
            )
            return True
        except Exception as exc:
            db.rollback()
            logger.warning(
                f"AI分类预设外分类自动加入候选清单失败: category={category_text or '-'}, error={exc}"
            )
            return False

    @classmethod
    def normalize_external_classification_mappings(cls, value: Any, issue_types: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """校验外部接口字段到工单类型的映射规则，并为规则生成稳定 ID。"""
        valid_issue_type_ids = {str(item.get("value") or "").strip() for item in issue_types if isinstance(item, dict)}
        result: list[dict[str, Any]] = []
        for index, item in enumerate(value if isinstance(value, list) else []):
            if not isinstance(item, dict):
                continue
            source_field = str(item.get("sourceField") or "").strip()
            issue_type_id = str(item.get("issueTypeId") or "").strip()
            operator = str(item.get("operator") or "equals").strip().lower()
            match_values = item.get("matchValues") if isinstance(item.get("matchValues"), list) else [item.get("matchValue")]
            match_values = [str(row).strip() for row in match_values if str(row or "").strip()]
            if not source_field or issue_type_id not in valid_issue_type_ids or operator not in {"equals", "contains", "in", "regex"} or not match_values:
                continue
            result.append({
                "ruleId": str(item.get("ruleId") or f"ecm_{uuid4().hex}").strip(),
                "enabled": bool(item.get("enabled", True)), "priority": int(item.get("priority") or (len(value) - index) * 10),
                "sourceField": source_field, "operator": operator, "matchValues": match_values, "issueTypeId": issue_type_id,
            })
        return result

    @classmethod
    def normalize_custom_trend_metrics(cls, value: Any) -> list[dict[str, Any]]:
        """归一化可配置趋势指标，拒绝未注册字段和无效分组。"""
        allowed_fields = {"issueTypeId", "isProblem", "status", "source", "rootCauseType", "solutionType", "resolutionCode", "internalPriority", "projectId", "moduleId", "moduleCode"}
        metrics: list[dict[str, Any]] = []
        seen_codes: set[str] = set()
        for item in value if isinstance(value, list) else []:
            if not isinstance(item, dict):
                continue
            metric_code = str(item.get("metricCode") or "").strip()
            if not metric_code or metric_code in seen_codes:
                continue
            groups: list[dict[str, Any]] = []
            seen_groups: set[str] = set()
            for group in item.get("groups") if isinstance(item.get("groups"), list) else []:
                if not isinstance(group, dict):
                    continue
                group_code = str(group.get("groupCode") or "").strip()
                if not group_code or group_code in seen_groups:
                    continue
                conditions = []
                for condition in group.get("conditions") if isinstance(group.get("conditions"), list) else []:
                    field = str(condition.get("sourceField") or "").strip()
                    operator = str(condition.get("operator") or "equals").strip().lower()
                    values = condition.get("matchValues") if isinstance(condition.get("matchValues"), list) else [condition.get("matchValue")]
                    values = [str(row).strip() for row in values if str(row or "").strip()]
                    supported_operators = {"equals", "contains", "in", "regex", "is_empty", "is_not_empty"}
                    if field in allowed_fields and operator in supported_operators and (
                        values or operator in {"is_empty", "is_not_empty"}
                    ):
                        conditions.append(
                            {
                                "sourceField": field,
                                "operator": operator,
                                "matchValues": [] if operator in {"is_empty", "is_not_empty"} else values,
                            }
                        )
                if conditions:
                    groups.append({"groupCode": group_code, "label": str(group.get("label") or group_code).strip(), "priority": int(group.get("priority") or 0), "conditionMode": "any" if str(group.get("conditionMode") or "all").lower() == "any" else "all", "conditions": conditions})
                    seen_groups.add(group_code)
            if groups:
                metrics.append({"metricCode": metric_code, "label": str(item.get("label") or metric_code).strip(), "enabled": bool(item.get("enabled", True)), "overlapMode": "exclusive" if str(item.get("overlapMode") or "allow").lower() == "exclusive" else "allow", "groups": groups})
                seen_codes.add(metric_code)
        return metrics

    # --- migrated from TicketSyncService._normalize_ai_classification_config ---

    @classmethod
    def normalize_ai_classification_config(cls, value: Any) -> dict[str, Any]:
        """
        归一化工单 AI 分类统计配置。

        :param value: 原始配置。
        :return: 带默认值的配置。
        """
        source = value if isinstance(value, dict) else {}
        defaults = cls.default_ai_classification_config()
        return {
            "enabled": bool(source.get("enabled", defaults["enabled"])),
            "runOnExternalSync": bool(source.get("runOnExternalSync", source.get("run_on_external_sync", False))),
            "runOnRemotePull": bool(source.get("runOnRemotePull", source.get("run_on_remote_pull", False))),
            "runOnManualCreate": bool(source.get("runOnManualCreate", source.get("run_on_manual_create", False))),
            "runOnStatusChange": bool(source.get("runOnStatusChange", source.get("run_on_status_change", False))),
            "runOnBitablePull": bool(source.get("runOnBitablePull", source.get("run_on_bitable_pull", False))),
            "runOnSnowPull": bool(source.get("runOnSnowPull", source.get("run_on_snow_pull", False))),
            "runOnSgPull": bool(source.get("runOnSgPull", source.get("run_on_sg_pull", False))),
            "statusChangeTriggerStatuses": cls.normalize_ai_classification_status_triggers(
                source.get("statusChangeTriggerStatuses", source.get("status_change_trigger_statuses"))
            ),
            "statusChangeForceReclassify": bool(
                source.get("statusChangeForceReclassify", source.get("status_change_force_reclassify", False))
            ),
            # AI 分类模块候选扩展名单：店务/价签/WMS 等不在 hrm_module 字典里的业务模块名（字符串列表）
            "moduleOptions": cls.normalize_ai_classification_module_options(
                source.get("moduleOptions", source.get("module_options"))
            ),
            "providerCode": str(source.get("providerCode") or source.get("provider_code") or "").strip(),
            "modelName": str(source.get("modelName") or source.get("model_name") or "").strip(),
            "promptCode": str(
                source.get("promptCode")
                or source.get("prompt_code")
                or defaults["promptCode"]
                or ""
            ).strip(),
            # 调用超时秒数：与轻量AI其他配置段一致可配置化（2026-11-03），非法值回退默认
            "timeoutSec": TicketSyncAiConfigService.normalize_timeout_sec(
                source.get("timeoutSec", defaults.get("timeoutSec"))
            ),
        }

    # --- migrated from TicketSyncService._normalize_ai_classification_status_triggers ---

    @classmethod
    def normalize_ai_classification_module_options(cls, value: Any) -> list[str]:
        """
        归一化 AI 分类模块候选扩展名单（moduleOptions）。

        实现过程：仅接受字符串列表，逐项去空白、去空串、去重（保持原顺序）；
        非列表输入回退空列表（空列表=不注入扩展候选，仅用 hrm_module 字典名）。
        :param value: 原始配置值。
        :return: 模块候选扩展名称列表。
        """
        if not isinstance(value, list):
            return []
        names: list[str] = []
        for item in value:
            text = str(item or "").strip()
            if text and text not in names:
                names.append(text)
        return names

    @classmethod
    def normalize_ai_classification_status_triggers(cls, value: Any) -> list[str]:
        """
        归一化状态变更触发 AI 分类统计的目标状态列表。

        :param value: 前端或历史配置提交的状态编码列表。
        :return: 去重后的状态编码列表。
        """
        if not isinstance(value, list):
            return []
        normalized: list[str] = []
        for item in value:
            status = str(item or "").strip()
            if status and status not in normalized:
                normalized.append(status)
        return normalized

    # --- migrated from TicketSyncService._normalize_external_field_model_config ---

    @classmethod
    def normalize_external_field_model_config(cls, value: Any) -> dict[str, Any]:
        """
        归一化外部工单字段模型配置。

        :param value: 原始配置。
        :return: 归一化后的字段模型。
        """
        source = value if isinstance(value, dict) else {}
        source_fields = source.get("fields") if isinstance(source.get("fields"), list) else []
        normalized_fields: list[dict[str, Any]] = []
        seen_field_names: set[str] = set()
        for field in source_fields or []:
            if not isinstance(field, dict):
                continue
            field_name = str(field.get("fieldName") or field.get("value") or field.get("name") or "").strip()
            if not field_name or field_name in seen_field_names:
                continue
            normalized_fields.append(
                {
                    "fieldName": field_name,
                    "label": str(field.get("label") or field.get("name") or field_name).strip() or field_name,
                    "required": bool(field.get("required")),
                    "snowRequired": bool(field.get("snowRequired") or field.get("snow_required")),
                    "sgRequired": bool(field.get("sgRequired") or field.get("sg_required")),
                    "category": str(field.get("category") or "custom").strip() or "custom",
                    "description": str(field.get("description") or "").strip(),
                }
            )
            seen_field_names.add(field_name)
        # 默认字段增量合并：存量配置缺的新增默认字段（如 firstLineAssigneeName/Email）自动补齐到清单末尾，
        # 已存在的字段以存量为准（用户改过的 label/required/顺序不被默认值覆盖）。
        if source_fields:
            for default_field in cls.DEFAULT_EXTERNAL_FIELD_MODEL_FIELDS:
                if default_field["fieldName"] in seen_field_names:
                    continue
                normalized_fields.append(dict(default_field))
                seen_field_names.add(default_field["fieldName"])
        if not normalized_fields:
            normalized_fields = [dict(item) for item in cls.DEFAULT_EXTERNAL_FIELD_MODEL_FIELDS]
        return {"fields": normalized_fields}

    # --- migrated from TicketSyncService._derive_required_fields_from_external_field_model ---

    @classmethod
    def derive_required_fields_from_external_field_model(cls, value: Any) -> list[str]:
        """
        根据外部字段模型推导必填字段列表。

        :param value: 外部字段模型配置。
        :return: 必填字段列表。
        """
        model_config = cls.normalize_external_field_model_config(value)
        required_fields: list[str] = []
        for item in model_config.get("fields") or []:
            if not isinstance(item, dict):
                continue
            if not bool(item.get("required")):
                continue
            field_name = str(item.get("fieldName") or "").strip()
            if field_name and field_name not in required_fields:
                required_fields.append(field_name)
        return required_fields

    @classmethod
    def derive_snow_required_fields_from_external_field_model(cls, value: Any) -> list[str]:
        """
        根据外部字段模型推导 ServiceNow 拉取（snowPull）的必填字段列表。

        按"SN必填"开关（snowRequired）派生，仅作用于 snowPull 场景；
        未配置任何 SN 必填开关时回落内置默认清单（DEFAULT_EXTERNAL_SYNC_REQUIRED_FIELDS），
        保持 SN 拉取的必填校验不放松；多维表格/外部推送的必填口径不受影响。

        :param value: 外部字段模型配置。
        :return: SN 必填字段列表（fieldName），未配置返回空列表。
        """
        model_config = cls.normalize_external_field_model_config(value)
        snow_required: list[str] = []
        for item in model_config.get("fields") or []:
            if not isinstance(item, dict):
                continue
            if not bool(item.get("snowRequired")):
                continue
            field_name = str(item.get("fieldName") or "").strip()
            if field_name and field_name not in snow_required:
                snow_required.append(field_name)
        return snow_required or list(cls.DEFAULT_EXTERNAL_SYNC_REQUIRED_FIELDS)

    @classmethod
    def derive_sg_required_fields_from_external_field_model(cls, value: Any) -> list[str]:
        """
        根据外部字段模型推导 SG 工单提取（sgPull）的必填字段列表。

        按"SG必填"开关（sgRequired）派生，仅作用于 sgPull 场景；
        未配置任何 SG 必填开关时返回空列表，由调用方回落"默认必填"（required）派生链，
        保持 SG 拉取的必填校验行为不变；外部推送/多维表格/SN 拉取的必填口径不受影响。

        :param value: 外部字段模型配置。
        :return: SG 必填字段列表（fieldName），未配置返回空列表。
        """
        model_config = cls.normalize_external_field_model_config(value)
        sg_required: list[str] = []
        for item in model_config.get("fields") or []:
            if not isinstance(item, dict):
                continue
            if not bool(item.get("sgRequired")):
                continue
            field_name = str(item.get("fieldName") or "").strip()
            if field_name and field_name not in sg_required:
                sg_required.append(field_name)
        return sg_required

    # --- migrated from TicketSyncService._normalize_bitable_filter_config ---

    @classmethod
    def normalize_bitable_filter_config(cls, value: Any) -> str | dict[str, Any]:
        """
        归一化飞书多维表格查询过滤配置。

        :param value: 页面保存的 JSON 字符串，或任务参数直接传入的 JSON 对象。
        :return: 字符串或对象；空值返回空字符串。
        """
        if isinstance(value, dict):
            return value
        if value in (None, ""):
            return ""
        return str(value or "").strip()

    # --- migrated from TicketSyncService._parse_bitable_filter_config ---

    @classmethod
    def parse_bitable_filter_config(cls, value: Any) -> dict[str, Any]:
        """
        将飞书多维表格过滤配置解析为条件对象。

        :param value: JSON 字符串或字典。
        :return: 可传给飞书 records/search 的 filter 对象；无效时返回空字典。
        """
        if isinstance(value, dict):
            return dict(value)
        if value in (None, ""):
            return {}
        try:
            parsed = json.loads(str(value or "").strip())
        except Exception as exc:
            raise ValueError("过滤条件格式错误，请填写飞书 records/search filter JSON") from exc
        return dict(parsed) if isinstance(parsed, dict) else {}

    # --- migrated from TicketSyncService._format_bitable_filter_config ---

    @classmethod
    def format_bitable_filter_config(cls, value: Any) -> str | dict[str, Any]:
        """
        按原输入形态输出过滤配置，兼容页面保存字符串和任务参数对象。

        :param value: 过滤条件对象。
        :return: JSON 字符串或对象。
        """
        if isinstance(value, dict):
            return value
        return ""

    # --- migrated from TicketSyncService._normalize_bitable_common_config ---

    @classmethod
    def normalize_bitable_common_config(cls, value: Any, *, feishu_auth: dict[str, Any]) -> dict[str, Any]:
        """
        归一化飞书多维表格公共配置。

        :param value: 原始公共配置。
        :param feishu_auth: 飞书统一凭证。
        :return: 归一化后的公共配置。
        """
        source = value if isinstance(value, dict) else {}
        config = {**cls.default_bitable_common_config(), **source}
        config["appId"] = str(config.get("appId") or "").strip()
        config["appSecret"] = str(config.get("appSecret") or "").strip()
        config["appToken"] = str(config.get("appToken") or "").strip()
        config["tableId"] = str(config.get("tableId") or "").strip()
        config["viewId"] = str(config.get("viewId") or "").strip()
        config["pageSize"] = min(max(SyncUtil.safe_int(config.get("pageSize")) or 500, 1), 500)
        config["filterFormula"] = cls.normalize_bitable_filter_config(config.get("filterFormula"))
        return config

    # --- migrated from TicketSyncService._apply_bitable_common_defaults ---

    @classmethod
    def apply_bitable_common_defaults(
        cls,
        config: dict[str, Any] | None,
        *,
        bitable_common: dict[str, Any],
        keep_filter_formula: bool = True,
    ) -> dict[str, Any]:
        """
        将公共多维表格配置补齐到具体业务配置中。

        :param config: 业务侧配置。
        :param bitable_common: 公共多维表格配置。
        :param keep_filter_formula: 是否保留业务侧的 filterFormula 覆盖。
        :return: 合并后的配置。
        """
        source = dict(config or {})
        for key in ("appId", "appSecret", "appToken", "tableId", "viewId"):
            if not str(source.get(key) or "").strip():
                source[key] = bitable_common.get(key)
        page_size = SyncUtil.safe_int(source.get("pageSize"))
        if page_size is None:
            source["pageSize"] = bitable_common.get("pageSize")
        else:
            source["pageSize"] = min(max(page_size, 1), 500)
        if keep_filter_formula and not cls.normalize_bitable_filter_config(source.get("filterFormula")):
            source["filterFormula"] = bitable_common.get("filterFormula")
        return source

    # --- migrated from TicketSyncService._resolve_bitable_runtime_config ---

    @classmethod
    def resolve_bitable_runtime_config(
        cls,
        config: dict[str, Any],
        section_key: str,
        default_config: dict[str, Any],
        *,
        keep_filter_formula: bool = True,
    ) -> dict[str, Any]:
        """
        解析运行时多维表格配置，只在真正执行飞书查询前继承公共配置。

        :param config: 完整同步配置。
        :param section_key: 业务配置段名称。
        :param default_config: 业务配置默认值。
        :param keep_filter_formula: 是否允许公共过滤公式兜底。
        :return: 已按“独立配置优先，公共配置兜底”合并后的运行时配置。
        """
        feishu_auth = config.get("feishuAuth") if isinstance(config.get("feishuAuth"), dict) else {}
        bitable_common = config.get("bitableCommon") if isinstance(config.get("bitableCommon"), dict) else {}
        section_config = config.get(section_key) if isinstance(config.get(section_key), dict) else {}
        runtime_config = {**default_config, **section_config}
        runtime_config = cls.apply_bitable_common_defaults(
            runtime_config,
            bitable_common=bitable_common,
            keep_filter_formula=keep_filter_formula,
        )
        if not str(runtime_config.get("appId") or "").strip():
            runtime_config["appId"] = str(feishu_auth.get("appId") or "").strip()
        if not str(runtime_config.get("appSecret") or "").strip():
            runtime_config["appSecret"] = str(feishu_auth.get("appSecret") or "").strip()
        return runtime_config

    # --- migrated from TicketSyncService._merge_non_empty_runtime_override ---

    @classmethod
    def merge_non_empty_runtime_override(
        cls,
        base_config: dict[str, Any],
        override_config: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """
        合并运行时覆盖配置，空字符串不覆盖已继承的公共配置。

        :param base_config: 已解析的基础运行时配置。
        :param override_config: 页面预览或定时任务传入的覆盖配置。
        :return: 合并后的运行时配置。
        """
        merged_config = dict(base_config or {})
        if not isinstance(override_config, dict):
            return merged_config
        for key, value in override_config.items():
            if value is None:
                continue
            if isinstance(value, str) and not value.strip():
                continue
            merged_config[key] = value
        return merged_config

    # --- migrated from TicketSyncService._normalize_bitable_field_mappings ---

    @classmethod
    def normalize_bitable_field_mappings(cls, value: Any) -> list[dict[str, Any]]:
        """
        归一化多维表格字段映射列表。

        :param value: 原始映射列表。
        :return: 归一化后的映射。
        """
        source_rows = value if isinstance(value, list) else []
        mappings: list[dict[str, Any]] = []
        seen_targets: set[str] = set()
        for row in source_rows:
            if not isinstance(row, dict):
                continue
            source_field = str(row.get("sourceField") or row.get("from") or row.get("bitableField") or "").strip()
            target_field = FeishuBitableUtil.normalize_pull_target_field(
                row.get("targetField") or row.get("to") or row.get("externalField")
            )
            if not source_field or not target_field:
                continue
            unique_key = f"{source_field}->{target_field}"
            if unique_key in seen_targets:
                continue
            mappings.append(
                {
                    "sourceField": source_field,
                    "targetField": target_field,
                    "defaultValue": row.get("defaultValue"),
                    "joinSeparator": str(row.get("joinSeparator") or "").strip() or ",",
                }
            )
            seen_targets.add(unique_key)
        return mappings

    # --- migrated from TicketSyncService._normalize_bitable_pull_target_field ---

    @classmethod
    def normalize_bitable_pull_target_field(cls, value: Any) -> str:
        """委托到 FeishuBitableUtil.normalize_pull_target_field。"""
        return FeishuBitableUtil.normalize_pull_target_field(value)

    # --- migrated from TicketSyncService._normalize_bitable_pull_config ---

    @classmethod
    def normalize_bitable_pull_config(
        cls,
        value: Any,
        *,
        feishu_auth: dict[str, Any],
        bitable_common: dict[str, Any],
    ) -> dict[str, Any]:
        """
        归一化飞书多维表格主动拉取配置。

        :param value: 原始配置。
        :param feishu_auth: 飞书统一凭证。
        :param bitable_common: 多维公共配置。
        :return: 归一化后的主动拉取配置。
        """
        source = value if isinstance(value, dict) else {}
        config = {**cls.default_bitable_pull_config(), **source}
        config["enabled"] = SyncUtil.to_bool(config.get("enabled"), False)
        config["appId"] = str(config.get("appId") or "").strip() or str(feishu_auth.get("appId") or "").strip()
        config["appSecret"] = (
            str(config.get("appSecret") or "").strip() or str(feishu_auth.get("appSecret") or "").strip()
        )
        config["appToken"] = str(config.get("appToken") or "").strip()
        config["tableId"] = str(config.get("tableId") or "").strip()
        config["viewId"] = str(config.get("viewId") or "").strip()
        config["pageSize"] = min(max(SyncUtil.safe_int(config.get("pageSize")) or 200, 1), 500)
        config["filterFormula"] = cls.normalize_bitable_filter_config(config.get("filterFormula"))
        config["sourceSystem"] = (
            str(config.get("sourceSystem") or "feishu_bitable_pull").strip() or "feishu_bitable_pull"
        )
        config["ticketNoField"] = str(config.get("ticketNoField") or "ticketNo").strip() or "ticketNo"
        config["updatedAtField"] = str(config.get("updatedAtField") or "").strip()
        config["sortField"] = str(config.get("sortField") or "").strip()
        config["includeRecordUrl"] = SyncUtil.to_bool(config.get("includeRecordUrl"), True)
        config["createdAfter"] = str(config.get("createdAfter") or "").strip()
        config["createdBefore"] = str(config.get("createdBefore") or "").strip()
        config["forceSync"] = SyncUtil.to_bool(config.get("forceSync"), False)
        config["autoAppendTimeFilter"] = SyncUtil.to_bool(config.get("autoAppendTimeFilter"), True)
        # 冲突策略只允许 skip/overwrite，非法值回退 skip（保守默认防交叉覆盖，与 snowPull 同口径）
        conflict_policy = str(config.get("conflictPolicy") or "skip").strip().lower()
        config["conflictPolicy"] = conflict_policy if conflict_policy in {"skip", "overwrite"} else "skip"
        # SN 标准号段前缀清单：保留非空项并统一大写，命中即让位给 snow_pull 直连链路
        raw_prefixes = config.get("skipNumberPrefixes") if isinstance(config.get("skipNumberPrefixes"), list) else []
        config["skipNumberPrefixes"] = [
            str(item or "").strip().upper() for item in raw_prefixes if str(item or "").strip()
        ]
        config["fieldMappings"] = cls.normalize_bitable_field_mappings(config.get("fieldMappings"))
        config.pop("automation", None)
        return config

    # --- ServiceNow 拉取（snowPull）配置归一化 ---

    @classmethod
    def normalize_service_now_pull_config(cls, value: Any) -> dict[str, Any]:
        """
        归一化 ServiceNow 工单拉取配置。

        :param value: 原始配置（可能为空或结构不完整）。
        :return: 带默认值与类型约束的配置。
        """
        source = value if isinstance(value, dict) else {}
        config = {**cls.default_service_now_pull_config(), **source}
        config["enabled"] = SyncUtil.to_bool(config.get("enabled"), False)
        config["instanceUrl"] = str(config.get("instanceUrl") or "").strip().rstrip("/")
        config["credentialBindingId"] = str(config.get("credentialBindingId") or "").strip()
        config["windowMinutes"] = min(max(SyncUtil.safe_int(config.get("windowMinutes")) or 30, 5), 1440)
        config["windowOverlapMultiplier"] = min(max(SyncUtil.safe_int(config.get("windowOverlapMultiplier")) or 3, 1), 10)
        config["pageSize"] = min(max(SyncUtil.safe_int(config.get("pageSize")) or 200, 1), 1000)
        # 冲突策略只允许 skip/overwrite，非法值回退 skip（保守默认防交叉覆盖）
        conflict_policy = str(config.get("conflictPolicy") or "skip").strip().lower()
        config["conflictPolicy"] = conflict_policy if conflict_policy in {"skip", "overwrite"} else "skip"
        # 查询覆盖叠加增量窗口开关（默认 true：过滤条件与窗口同时生效）
        config["overrideApplyWindow"] = SyncUtil.to_bool(config.get("overrideApplyWindow"), True)
        # 优先级映射：只保留非空字符串键值对
        raw_priority_mappings = config.get("priorityMappings") if isinstance(config.get("priorityMappings"), dict) else {}
        priority_mappings = {
            str(key).strip(): str(val).strip()
            for key, val in raw_priority_mappings.items()
            if str(key).strip() and str(val).strip()
        }
        config["priorityMappings"] = priority_mappings or {"1": "P0", "2": "P1", "3": "P2", "4": "P3", "5": "P3"}
        config["tables"] = cls.normalize_service_now_pull_tables(config.get("tables"))
        # 解决时间终态名单归一化（置空数组=关闭能力，不回填默认值防误开）
        config["resolvedStatuses"] = cls.normalize_resolved_statuses(config.get("resolvedStatuses"))
        cls.normalize_handling_rules(config)
        config["forceSync"] = SyncUtil.to_bool(config.get("forceSync"), False)
        raw_comment_sync = config.get("commentSync") if isinstance(config.get("commentSync"), dict) else {}
        config["commentSync"] = {
            "enabled": SyncUtil.to_bool(raw_comment_sync.get("enabled"), False),
            "includeWorkNotes": SyncUtil.to_bool(raw_comment_sync.get("includeWorkNotes"), False),
        }
        # 附件同步段归一化（SN 附件上传飞书位表附件列，默认关；目标表复用 bitableWriteback）
        raw_attachment_sync = config.get("attachmentSync") if isinstance(config.get("attachmentSync"), dict) else {}
        config["attachmentSync"] = {
            "enabled": SyncUtil.to_bool(raw_attachment_sync.get("enabled"), False),
            # 目标附件列名：strip 后留空回退默认列名（防手写空串写坏映射）
            "bitableField": str(raw_attachment_sync.get("bitableField") or "(IT)工单附件").strip() or "(IT)工单附件",
        }
        # 接单回写段归一化（新建工单把 assigned_to 写回 SN 表示已接单，默认关）
        config["ackWrite"] = cls.normalize_service_now_ack_write_config(config.get("ackWrite"))
        # Resolution SLA 独立刷新段，不依赖 snowPull.enabled。
        config["resolutionSla"] = cls.normalize_service_now_resolution_sla_config(config.get("resolutionSla"))
        # 分组未指派状态事件独立于人员规则首条匹配。
        config["statusEvents"] = cls.normalize_service_now_status_events_config(config.get("statusEvents"))
        # 对账段归一化（双轨：snowPull 来源全量回刷 / legacy 来源仅终态回刷）
        config["reconcile"] = cls.normalize_service_now_reconcile_config(config.get("reconcile"))
        # 回写段归一化（SN 同步变更反向回写多维表格，默认关）
        config["bitableWriteback"] = cls.normalize_service_now_bitable_writeback_config(
            config.get("bitableWriteback")
        )
        # 模块回填段归一化（定时任务从多维表格回填空模块 SN 单，只补空不覆盖，默认关）
        config["bitableModuleBackfill"] = cls.normalize_service_now_bitable_module_backfill_config(
            config.get("bitableModuleBackfill")
        )
        config.pop("automation", None)
        return config

    @classmethod
    def default_sg_otrs_pull_config(cls) -> dict[str, Any]:
        """
        构建 SG 工单提取（sgPull）默认配置。

        SG 链路按 SN 拉取同模式接入公共入库链路：从 OTRS/Znuny 前端抓取开放工单，
        经 fieldMappings 映射到内部工单模型后走 sync_external_ticket 公共入库
        （模块归属/状态映射/人员映射/通知/AI 全走公共解析）；回写段复用 SN 回写模式。

        :return: SG 工单提取配置默认值。
        """
        return {
            # 总开关：默认关（上线灰度用）
            "enabled": False,
            # 演练模式：true 只抓取与构建同步对象，不写库不回写（观察解析/映射结果后再关）
            "dryRun": True,
            # OTRS/Znuny 前端域名（原脚本内置 helpdesk.css1983.com）
            "host": "helpdesk.css1983.com",
            # OTRS 客服账密凭证绑定 ID（basic_auth 凭证投影，账密不落配置明文）
            "credentialBindingId": "",
            # 单请求超时（秒）
            "timeoutSec": 30,
            # 单轮最多处理工单数（防首轮存量过大灌入）
            "maxTickets": 50,
            # 增量窗口基数（分钟）：实际窗口 = windowMinutes × windowOverlapMultiplier，
            # 按 OTRS TicketUpdate 时间（等价 SN sys_updated_on）增量查询，所有状态进窗
            # （含 Closed/Resolved，解决关闭事件同步不到的问题）
            "windowMinutes": 30,
            # 窗口重叠倍数：覆盖调度间隔边界与时钟偏差，重复拉到的靠快照哈希去重
            "windowOverlapMultiplier": 3,
            # 关闭时间窗全量拉取开关（全量补数/首轮初始化用；工单量大时注意单轮限量）
            "disableTimeWindow": False,
            # 状态过滤覆盖（逗号分隔文本或数组）：空=全部状态进窗；如 ["Closed"] 只拉关闭单
            "searchStates": [],
            # 瞬态网络错误重试次数与基础退避秒数（等待 = delay × attempt）
            "maxRetries": 3,
            "retryDelaySec": 2,
            # 来源冲突策略：skip（默认，存量单属 bitable_pull 时跳过）/ overwrite
            "conflictPolicy": "skip",
            # 字段映射覆盖（[{sourceField, targetField}]）：sourceField 为 OTRS 页面字段名
            # （Ticket No/Title/Email Content/Queue/Site/State/Service/Created/Customer Email 等），
            # targetField 为内部模型标准外部字段（ticketNo/title/description/ticketModle/ticketStatus 等）
            "fieldMappings": [],
            # Service P1-P4 → 内部优先级码映射（与 SN priorityMappings 同口径）
            "priorityMappings": {"P1": "P0", "P2": "P1", "P3": "P2", "P4": "P3"},
            # 解决时间（resolved_at）终态名单：与 snowPull.resolvedStatuses 同口径，SG 侧独立可配
            "resolvedStatuses": cls.default_resolved_statuses(),
            # 附件策略：邮件图片 URL 可匿名直连时存直连链接；否则传飞书 im 文件（mediaKey）
            # （attachmentMode 预留：auto=直连优先/always_upload=一律传飞书）
            "attachmentMode": "auto",
            # 回写段：复用 SN 回写模式（查到更新/查不到新增），仅作用于 sg_pull 场景工单
            "bitableWriteback": cls.default_service_now_bitable_writeback_config(),
            # 模块回填段：复用 SN 模块回填模式（多维表格按工单号反查"系统模块"列回填空模块单，
            # 只补空不覆盖），仅作用于 source_system=sg_pull 的工单
            "bitableModuleBackfill": cls.default_service_now_bitable_module_backfill_config(),
        }

    @classmethod
    def normalize_sg_otrs_pull_config(cls, value: Any) -> dict[str, Any]:
        """
        归一化 SG 工单提取配置。

        :param value: 原始配置（可能为空或结构不完整）。
        :return: 带默认值与类型约束的配置。
        """
        source = value if isinstance(value, dict) else {}
        config = {**cls.default_sg_otrs_pull_config(), **source}
        # 清掉旧版直写飞书链路的遗留键（target/列名映射/商家映射/POS 路由已废弃，
        # 存量配置里可能残留，不清理会一直带着脏键透传；maxListingPages 为 v2 前全量
        # 口径的翻页防护，增量窗口口径下无意义）
        for legacy_key in (
            "target", "fieldMapping", "merchantMap", "genericMerchant",
            "priorityResponseMap", "posRouting", "maxListingPages",
        ):
            config.pop(legacy_key, None)
        config["enabled"] = SyncUtil.to_bool(config.get("enabled"), False)
        config["dryRun"] = SyncUtil.to_bool(config.get("dryRun"), True)
        # host：剥掉协议与斜杠，只留域名（请求时统一拼 https）
        config["host"] = (
            str(config.get("host") or "").strip()
            .removeprefix("https://").removeprefix("http://").rstrip("/")
        )
        config["credentialBindingId"] = str(config.get("credentialBindingId") or "").strip()
        config["timeoutSec"] = min(max(SyncUtil.safe_int(config.get("timeoutSec")) or 30, 5), 120)
        config["maxTickets"] = min(max(SyncUtil.safe_int(config.get("maxTickets")) or 50, 1), 500)
        config["windowMinutes"] = min(max(SyncUtil.safe_int(config.get("windowMinutes")) or 30, 5), 1440)
        config["windowOverlapMultiplier"] = min(max(SyncUtil.safe_int(config.get("windowOverlapMultiplier")) or 3, 1), 10)
        config["disableTimeWindow"] = SyncUtil.to_bool(config.get("disableTimeWindow"), False)
        raw_search_states = config.get("searchStates")
        if isinstance(raw_search_states, str):
            search_states = [item.strip() for item in raw_search_states.split(",") if item.strip()]
        elif isinstance(raw_search_states, list):
            search_states = [str(item or "").strip() for item in raw_search_states if str(item or "").strip()]
        else:
            search_states = []
        config["searchStates"] = search_states
        config["maxRetries"] = min(max(SyncUtil.safe_int(config.get("maxRetries")) or 3, 1), 10)
        config["retryDelaySec"] = min(max(SyncUtil.safe_int(config.get("retryDelaySec")) or 2, 1), 30)
        # 冲突策略只允许 skip/overwrite，非法值回退 skip（保守默认防交叉覆盖，与 snowPull 同口径）
        conflict_policy = str(config.get("conflictPolicy") or "skip").strip().lower()
        config["conflictPolicy"] = conflict_policy if conflict_policy in {"skip", "overwrite"} else "skip"
        # 字段映射覆盖：复用 bitable/SN 同款行归一（sourceField/targetField/默认值/拼接符）
        config["fieldMappings"] = cls.normalize_bitable_field_mappings(config.get("fieldMappings"))
        # 解决时间终态名单归一化（与 snowPull 同口径，置空数组=关闭能力）
        config["resolvedStatuses"] = cls.normalize_resolved_statuses(config.get("resolvedStatuses"))
        cls.normalize_handling_rules(config)
        config["reconcileEnabled"] = SyncUtil.to_bool(config.get("reconcileEnabled"), False)
        config["reconcileLimit"] = min(max(SyncUtil.safe_int(config.get("reconcileLimit")) or 50, 1), 500)
        # 优先级映射：只保留非空字符串键值对（P 码大写）
        raw_priority_map = config.get("priorityMappings") if isinstance(config.get("priorityMappings"), dict) else {}
        config["priorityMappings"] = {
            str(key).strip().upper(): str(val).strip()
            for key, val in raw_priority_map.items()
            if str(key).strip() and str(val).strip()
        }
        attachment_mode = str(config.get("attachmentMode") or "auto").strip().lower()
        config["attachmentMode"] = attachment_mode if attachment_mode in {"auto", "always_upload"} else "auto"
        # 回写段归一化（复用 SN 回写配置结构，仅作用于 sg_pull 场景）
        config["bitableWriteback"] = cls.normalize_service_now_bitable_writeback_config(
            config.get("bitableWriteback")
        )
        # 模块回填段归一化（复用 SN 模块回填配置结构，仅作用于 sg_pull 来源工单）
        config["bitableModuleBackfill"] = cls.normalize_service_now_bitable_module_backfill_config(
            config.get("bitableModuleBackfill")
        )
        return config

    @classmethod
    def default_ticket_assignments_config(cls) -> dict[str, Any]:
        """
        构建工单→人员映射（ticketAssignments）默认配置。

        规则 = 条件表达式 + 三类人员槽位（当前处理人/一线人员/内部负责人），
        人员槽位兼容系统人员库 userId 与纯邮箱两种来源；外部载荷带人时规则不覆盖（外部赢）。

        :return: 工单人员映射配置默认值。
        """
        return {
            # 总开关：关闭时完全跳过人员映射（含通知）
            "enabled": False,
            # 分派通知开关：分派实际生效（新建或人员变化）时在飞书会话 @ 对应人
            "rolePolicies": dict.fromkeys(("currentAssignee", "firstLine", "internalOwner"), "fill_empty"),
            "notifyOnAssign": False,
            # 无群话题锚点时是否先发工单信息消息新建话题（复用 AI 回帖 send_then_reply 模式）
            "createThreadIfMissing": False,
            # 独立通知群 chat_id 列表；留空走现有群推送路由规则选群
            "notificationChatIds": [],
            # 通知正文模板；留空用内置默认
            "template": "",
            # 规则列表：{name, condition, status, currentAssignee:{userId,email}, firstLine:{...}, internalOwner:{...}}
            "rules": [],
        }

    @classmethod
    def _normalize_assignment_person_slot(cls, value: Any) -> dict[str, Any]:
        """
        归一化单个人员槽位（{"userId": 数字, "email": 文本}）。

        :param value: 原始槽位配置。
        :return: 归一化后的槽位（userId=0 表示未选择人员库用户）。
        """
        source = value if isinstance(value, dict) else {}
        return {
            "userId": SyncUtil.safe_int(source.get("userId")) or 0,
            "email": str(source.get("email") or "").strip(),
        }

    # 人员槽位池形态的选人策略枚举（least_pending=按待处理工单数分层随机，含兜底人/cap 口径）
    ASSIGNMENT_POOL_STRATEGIES = ("least_pending",)

    @classmethod
    def _normalize_assignment_person_pool(cls, value: Any) -> dict[str, Any]:
        """
        归一化人员槽位的池形态（{"mode": "pool", "members": [...], "strategy", ...}）。

        池形态用于负载均衡分配：命中规则时按成员当前待处理（非终态）工单数动态选人。
        选人算法（用户拍板 2026-12-09）：
        1. 统计池内每人非终态工单数（wait_user 计入负载，清单可配）；
        2. 配了 cap（>0）时先剔除已达上限者；
        3. 分层随机：优先 count<lowThreshold → 次选 count<highThreshold → 兜底全剩余者随机；
        4. 剩余为空（cap 剔除光）走 fallback 兜底人；未配兜底则全池随机。

        :param value: 原始池配置。
        :return: 归一化后的池配置（members 为空时仍返回结构，选人时自然回退静态槽位语义）。
        """
        source = value if isinstance(value, dict) else {}
        members: list[int] = []
        raw_members = source.get("members") if isinstance(source.get("members"), list) else []
        for item in raw_members:
            # 成员支持 {"userId": x} 或纯数字两种写法；去重保序（负载统计与展示口径一致）
            user_id = SyncUtil.safe_int(item.get("userId") if isinstance(item, dict) else item) or 0
            if user_id > 0 and user_id not in members:
                members.append(user_id)
        strategy = str(source.get("strategy") or "least_pending").strip().lower()
        low = SyncUtil.safe_int(source.get("lowThreshold"))
        high = SyncUtil.safe_int(source.get("highThreshold"))
        cap = SyncUtil.safe_int(source.get("cap"))
        statuses = source.get("nonTerminalStatuses") if isinstance(source.get("nonTerminalStatuses"), list) else []
        normalized_statuses = [str(item or "").strip() for item in statuses if str(item or "").strip()]
        return {
            "mode": "pool",
            "members": members,
            "strategy": strategy if strategy in cls.ASSIGNMENT_POOL_STRATEGIES else "least_pending",
            # 分层阈值：负数/缺省归 0（0 表示该层不启用，直接看下一层）
            "lowThreshold": max(low or 0, 0),
            "highThreshold": max(high or 0, 0),
            # 单人待处理上限：0=不启用 cap；>0 时达上限者退出选人、剩余空走兜底人
            "cap": max(cap or 0, 0),
            # 非终态清单（计负载口径）：空则用选人时的内置默认（枚举六工作态）
            "nonTerminalStatuses": normalized_statuses,
            # 统一选人开关：开启时同一规则内多个池槽位只做一次真实池选（首槽位选人结果
            # 复用到其余池槽位），保证三槽位人员一致；关闭时各池槽位独立随机选人
            "sharedSelection": bool(source.get("sharedSelection")),
            # 兜底人（cap 剔除光时给谁）：静态槽位结构 {"userId","email"}
            "fallback": cls._normalize_assignment_person_slot(source.get("fallback")),
        }

    @classmethod
    def _is_assignment_pool_slot(cls, value: Any) -> bool:
        """
        判断槽位配置是否为池形态（{"mode": "pool", ...}）。

        :param value: 原始槽位配置。
        :return: 是否池形态。
        """
        return isinstance(value, dict) and str(value.get("mode") or "").strip().lower() == "pool"

    @classmethod
    def normalize_ticket_assignments_config(cls, value: Any, *, strict: bool = False) -> dict[str, Any]:
        """
        归一化工单→人员映射配置。

        :param value: 原始配置。
        :param strict: 严格模式（保存链路）：条件表达式语法错误直接抛 ValueError，
            避免规则被静默丢弃（与圈人规则 normalize_rules(strict=True) 同口径）。
        :return: 带默认值与类型约束的配置。
        """
        source = value if isinstance(value, dict) else {}
        config = {**cls.default_ticket_assignments_config(), **source}
        config["enabled"] = bool(config.get("enabled"))
        config["notifyOnAssign"] = bool(config.get("notifyOnAssign"))
        policies = source.get("rolePolicies")
        policies = policies if isinstance(policies, dict) else {}
        allowed = {"fill_empty", "create_only", "rule_changed", "always", "disabled"}
        config["rolePolicies"] = {
            role: mode if (mode := str(policies.get(role))) in allowed else "fill_empty"
            for role in ("currentAssignee", "firstLine", "internalOwner")
        }
        config["createThreadIfMissing"] = bool(config.get("createThreadIfMissing"))
        config["notificationChatIds"] = TicketSyncNotifyService._normalize_chat_ids(config.get("notificationChatIds"))
        config["template"] = str(config.get("template") or "").strip()
        rules: list[dict[str, Any]] = []
        for row in config.get("rules") if isinstance(config.get("rules"), list) else []:
            if not isinstance(row, dict):
                continue
            condition = str(row.get("condition") or "").strip()
            if strict and condition:
                # 保存链路校验条件语法；求值链路对语法错误按不命中处理（resolve_ticket_assignment）
                from modules.ticket.service.sync.ticket_sync_condition_evaluator import validate_ticket_condition_syntax

                validate_ticket_condition_syntax(condition)
            normalized_rule: dict[str, Any] = {
                "name": str(row.get("name") or "").strip(),
                "condition": condition,
                # 状态槽位（可选）：命中规则且非空时覆盖状态映射结果（规则 > statusMappings）；
                # 不做枚举硬校验，允许扩展状态码（与现有 statusMappings 透传口径一致）
                "status": str(row.get("status") or "").strip(),
            }
            for role_key in ("currentAssignee", "firstLine", "internalOwner"):
                raw_slot = row.get(role_key)
                # 槽位双形态：{"mode":"pool",...} 池（负载均衡）或 {"userId","email"} 静态单人选人
                if cls._is_assignment_pool_slot(raw_slot):
                    normalized_rule[role_key] = cls._normalize_assignment_person_pool(raw_slot)
                else:
                    normalized_rule[role_key] = cls._normalize_assignment_person_slot(raw_slot)
            # 至少配置一个人员槽位或状态槽位才保留规则，避免空规则白白消耗条件求值
            def _slot_has_value(slot: dict[str, Any]) -> bool:
                """槽位是否配置了有效值（池形态看成员数，静态形态看 userId/email）。"""
                if slot.get("mode") == "pool":
                    return bool(slot.get("members"))
                return bool(slot.get("userId") or slot.get("email"))

            if normalized_rule["status"] or any(
                _slot_has_value(normalized_rule[role])
                for role in ("currentAssignee", "firstLine", "internalOwner")
            ):
                rules.append(normalized_rule)
        config["rules"] = rules
        return config

    @classmethod
    def default_ticket_field_rules_config(cls) -> dict[str, Any]:
        """
        构建工单字段归属规则（ticketFieldRules）默认配置。

        与 ticketAssignments（人员映射）平行独立：条件命中直接写归属字段
        （projectId/moduleId/ticketStore），优先于 projectMappings/moduleMappings 关键词链；
        未命中走原关键词链兜底，存量配置零影响。

        :return: 工单字段归属规则配置默认值。
        """
        return {
            # 总开关：关闭时完全走原关键词映射链
            "enabled": False,
            # 规则列表：{name, condition, assignments:{projectId, moduleId, ticketStore}}
            "rules": [],
        }

    @classmethod
    def normalize_ticket_field_rules_config(cls, value: Any, *, strict: bool = False) -> dict[str, Any]:
        """
        归一化工单字段归属规则配置。

        :param value: 原始配置。
        :param strict: 严格模式（保存链路）：条件表达式语法错误直接抛 ValueError（与圈人规则同口径）。
        :return: 带默认值与类型约束的配置。
        """
        source = value if isinstance(value, dict) else {}
        config = {**cls.default_ticket_field_rules_config(), **source}
        config["enabled"] = bool(config.get("enabled"))
        rules: list[dict[str, Any]] = []
        for row in config.get("rules") if isinstance(config.get("rules"), list) else []:
            if not isinstance(row, dict):
                continue
            condition = str(row.get("condition") or "").strip()
            if strict and condition:
                from modules.ticket.service.sync.ticket_sync_condition_evaluator import validate_ticket_condition_syntax

                validate_ticket_condition_syntax(condition)
            assignments_source = row.get("assignments") if isinstance(row.get("assignments"), dict) else {}
            assignments = {
                "projectId": SyncUtil.safe_int(assignments_source.get("projectId")) or 0,
                "moduleId": SyncUtil.safe_int(assignments_source.get("moduleId")) or 0,
                "ticketStore": str(assignments_source.get("ticketStore") or "").strip(),
            }
            # 至少写一个归属字段才保留规则，避免空规则白白消耗条件求值
            if assignments["projectId"] or assignments["moduleId"] or assignments["ticketStore"]:
                rules.append(
                    {
                        "name": str(row.get("name") or "").strip(),
                        "condition": condition,
                        "assignments": assignments,
                    }
                )
        config["rules"] = rules
        return config

    @classmethod
    def normalize_service_now_pull_tables(cls, value: Any) -> list[dict[str, Any]]:
        """
        归一化 ServiceNow 拉取的表配置列表。

        兼容历史/手写配置缺表的情况：incident 与 sc_task 缺失时按默认值补齐。

        :param value: 原始表配置列表。
        :return: 归一化后的表配置列表（保持 incident/sc_task 顺序）。
        """
        source_rows = value if isinstance(value, list) else []
        normalized_by_table: dict[str, dict[str, Any]] = {}
        for row in source_rows:
            if not isinstance(row, dict):
                continue
            table = str(row.get("table") or "").strip()
            if not table or table in normalized_by_table:
                continue
            mappings = []
            seen_targets: set[str] = set()
            for mapping_row in row.get("fieldMappings") if isinstance(row.get("fieldMappings"), list) else []:
                if not isinstance(mapping_row, dict):
                    continue
                source_field = str(mapping_row.get("sourceField") or "").strip()
                target_field = str(mapping_row.get("targetField") or "").strip()
                if not source_field or not target_field:
                    continue
                unique_key = f"{source_field}->{target_field}"
                if unique_key in seen_targets:
                    continue
                seen_targets.add(unique_key)
                mappings.append({"sourceField": source_field, "targetField": target_field})
            # 查询覆盖归一化：兼容历史单条字符串与多条列表（每条一条编码查询，拉取时遍历合并去重）。
            raw_overrides = row.get("queryOverride")
            if isinstance(raw_overrides, list):
                override_lines = [str(item or "").strip() for item in raw_overrides]
            else:
                override_lines = [line.strip() for line in str(raw_overrides or "").splitlines()]
            normalized_by_table[table] = {
                "table": table,
                "enabled": SyncUtil.to_bool(row.get("enabled"), False),
                "queryOverride": [line for line in override_lines if line],
                "fieldMappings": mappings,
                "requiredFields": [
                    str(item or "").strip()
                    for item in (row.get("requiredFields") if isinstance(row.get("requiredFields"), list) else [])
                    if str(item or "").strip()
                ],
            }
        result: list[dict[str, Any]] = []
        for default_row in cls.default_service_now_pull_config()["tables"]:
            table = default_row["table"]
            if table in normalized_by_table:
                result.append(normalized_by_table[table])
            else:
                result.append(dict(default_row))
        # 自定义表（不在默认清单中的表名）追加在尾部，保留扩展能力
        for table, row in normalized_by_table.items():
            if all(item["table"] != table for item in result):
                result.append(row)
        return result

    # --- migrated from TicketSyncService._resolve_bitable_pull_created_after ---

    @classmethod
    def resolve_bitable_pull_created_after(cls, value: Any) -> datetime | None:
        """
        解析飞书多维表格主动拉取的创建时间下限。

        :param value: 用户指定的时间，支持 datetime、时间戳或常见日期时间文本。
        :return: 可比较的时间对象；为空或无法解析时返回 None。
        """
        if value in (None, ""):
            return None
        return SyncUtil.parse_datetime_value(value)

    # --- migrated from TicketSyncService._datetime_to_bitable_filter_millis ---

    @classmethod
    def datetime_to_bitable_filter_millis(cls, value: datetime) -> int:
        """
        将 datetime 转换为飞书多维表格日期过滤使用的毫秒时间戳。

        :param value: 时间对象；无时区时按本地时间解释。
        :return: 13 位毫秒时间戳。
        """
        return int(value.timestamp() * 1000)

    # --- migrated from TicketSyncService._resolve_bitable_pull_create_time_field ---

    @classmethod
    def resolve_bitable_pull_create_time_field(cls, field_mappings: list[dict[str, Any]]) -> str:
        """
        从主动拉取字段映射中解析外部创建时间对应的多维字段名。

        :param field_mappings: 字段映射配置。
        :return: 多维表格创建时间字段名。
        """
        for item in field_mappings or []:
            if not isinstance(item, dict):
                continue
            if str(item.get("targetField") or "").strip() == "createTime":
                source_field = str(item.get("sourceField") or "").strip()
                if source_field:
                    return source_field
        return "创建时间"

    # --- migrated from TicketSyncService._condition_needs_dynamic_time_value ---

    @classmethod
    def condition_needs_dynamic_time_value(
        cls,
        condition: dict[str, Any],
        *,
        time_field_names: set[str],
    ) -> bool:
        """
        判断过滤条件是否需要补齐动态时间值。

        :param condition: 飞书 filter 条件。
        :param time_field_names: 可识别为时间字段的字段名集合。
        :return: 时间比较条件 value 为空时返回 True。
        """
        if not isinstance(condition, dict):
            return False
        operator = str(condition.get("operator") or "").strip()
        if operator not in {"isGreater", "isGreaterEqual", "isLess", "isLessEqual"}:
            return False
        field_name = str(condition.get("field_name") or "").strip()
        if field_name not in time_field_names:
            return False
        return condition.get("value") in (None, "", [])

    # --- migrated from TicketSyncService._fill_dynamic_time_filter_values ---

    @classmethod
    def fill_dynamic_time_filter_values(
        cls,
        filter_item: Any,
        *,
        time_field_names: set[str],
        filter_value: Any,
    ) -> Any:
        """
        递归补齐时间过滤条件中的动态 value。

        :param filter_item: 飞书 filter 条件、条件组或条件列表。
        :param time_field_names: 可识别为时间字段的字段名集合。
        :param filter_value: 时间窗口下限值。
        :return: 补齐后的 filter 条件结构。
        """
        if isinstance(filter_item, list):
            return [
                cls.fill_dynamic_time_filter_values(
                    item,
                    time_field_names=time_field_names,
                    filter_value=filter_value,
                )
                for item in filter_item
                if isinstance(item, dict)
            ]
        if not isinstance(filter_item, dict):
            return filter_item

        normalized_filter = dict(filter_item)
        if isinstance(normalized_filter.get("children"), list):
            normalized_filter["children"] = cls.fill_dynamic_time_filter_values(
                normalized_filter.get("children"),
                time_field_names=time_field_names,
                filter_value=filter_value,
            )
        if isinstance(normalized_filter.get("conditions"), list):
            normalized_filter["conditions"] = cls.fill_dynamic_time_filter_values(
                normalized_filter.get("conditions"),
                time_field_names=time_field_names,
                filter_value=filter_value,
            )
        if cls.condition_needs_dynamic_time_value(
            normalized_filter,
            time_field_names=time_field_names,
        ):
            normalized_filter["value"] = filter_value
        return normalized_filter

    # --- migrated from TicketSyncService._build_bitable_pull_time_filters ---

    @classmethod
    def build_bitable_pull_time_filters(
        cls,
        *,
        filter_formula: Any,
        created_after: datetime | None,
        created_before: datetime | None = None,
        updated_at_field: str = "",
        auto_append_time_filter: bool = True,
    ) -> list[dict[str, Any]]:
        """
        构建主动拉取时间窗口对应的飞书 records/search filter 列表。

        :param filter_formula: 用户配置的 filter 条件。
        :param created_after: 时间窗口下限。
        :param created_before: 时间窗口上限。
        :param updated_at_field: 多维表格更新时间字段名。
        :param auto_append_time_filter: True 时保持现有行为（自动追加过去1小时窗口）；
            False 时使用精确时间比较（isGreater / isLess）。
        :return: 一个或多个 filter 条件对象；多个对象表示需要分别请求飞书后按 record_id 合并。
        """
        parsed_filter = cls.parse_bitable_filter_config(filter_formula)

        if auto_append_time_filter and not created_after:
            return [parsed_filter] if parsed_filter else []

        time_field = str(updated_at_field or "").strip()
        time_conditions = []
        if created_after:
            start_millis = cls.datetime_to_bitable_filter_millis(created_after)
            time_conditions.append(
                {
                    "field_name": time_field,
                    "operator": "isGreater",
                    "value": ["ExactDate", f"{start_millis}"],
                }
            )
        if created_before:
            end_millis = cls.datetime_to_bitable_filter_millis(created_before)
            time_conditions.append(
                {
                    "field_name": time_field,
                    "operator": "isLess",
                    "value": ["ExactDate", f"{end_millis}"],
                }
            )

        if not parsed_filter:
            return [{"conjunction": "and", "conditions": time_conditions}] if time_conditions else []

        if isinstance(parsed_filter.get("children"), list):
            if time_conditions:
                parsed_filter["children"].append(
                    {
                        "conjunction": "and",
                        "conditions": time_conditions,
                    }
                )
            return [parsed_filter]

        return [parsed_filter]


    # --- migrated from TicketSyncService._query_bitable_pull_records ---

    @classmethod
    def query_bitable_pull_records(
        cls,
        pull_config: dict[str, Any],
        filters: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """
        按一个或多个飞书 filter 查询主动拉取记录，并按 record_id 去重。

        :param pull_config: 主动拉取配置。
        :param filters: 过滤条件列表。
        :return: 去重后的飞书记录。
        """
        return list(cls.iter_bitable_pull_records(pull_config, filters))

    @classmethod
    def iter_bitable_pull_records(
        cls,
        pull_config: dict[str, Any],
        filters: list[dict[str, Any]],
    ) -> Iterator[dict[str, Any]]:
        """
        按一个或多个飞书 filter 分页迭代主动拉取记录，并按 record_id 去重。

        :param pull_config: 主动拉取配置。
        :param filters: 过滤条件列表。
        :return: 去重后的飞书记录迭代器。
        """
        if not filters:
            yield from TicketSyncNotifyService.iter_bitable_records(pull_config)
            return
        seen_record_ids: set[str] = set()
        for filter_item in filters:
            query_config = dict(pull_config)
            query_config["filterFormula"] = filter_item
            for record in TicketSyncNotifyService.iter_bitable_records(query_config):
                if not isinstance(record, dict):
                    continue
                record_id = str(record.get("record_id") or record.get("recordId") or "").strip()
                unique_key = record_id or SyncUtil.text_sha256(json.dumps(record, ensure_ascii=False, sort_keys=True))
                if unique_key in seen_record_ids:
                    continue
                seen_record_ids.add(unique_key)
                yield record

    # --- migrated from TicketSyncService._normalize_sync_config ---

    @classmethod
    def normalize_sync_config(cls, config: dict[str, Any] | None) -> dict[str, Any]:
        merged = cls.default_sync_config()
        if isinstance(config, dict):
            merged.update(config)
        feishu_auth = merged.get("feishuAuth") if isinstance(merged.get("feishuAuth"), dict) else {}
        feishu_auth = {**cls.default_feishu_auth_config(), **feishu_auth}
        feishu_auth["appId"] = str(feishu_auth.get("appId") or "").strip()
        feishu_auth["appSecret"] = str(feishu_auth.get("appSecret") or "").strip()
        merged["feishuAuth"] = feishu_auth
        merged["bitableCommon"] = cls.normalize_bitable_common_config(
            merged.get("bitableCommon"),
            feishu_auth=feishu_auth,
        )
        merged["externalFieldModel"] = cls.normalize_external_field_model_config(merged.get("externalFieldModel"))
        merged["groupMemberSync"] = cls.normalize_group_member_sync_config(merged.get("groupMemberSync"))
        if not isinstance(merged.get("logPullDefaults"), dict):
            merged["logPullDefaults"] = cls.default_sync_config()["logPullDefaults"]
        else:
            merged["logPullDefaults"] = {
                **cls.default_sync_config()["logPullDefaults"],
                **merged["logPullDefaults"],
            }
        merged["logPullDefaults"]["environment"] = str(
            merged["logPullDefaults"].get("environment") or ""
        ).strip()
        # 自动 AI 条件使用内部状态编码快照，避免运行时再次依赖外部状态文案。
        raw_ai_condition = merged["logPullDefaults"].get("autoAiAnalysisCondition")
        raw_ai_condition = raw_ai_condition if isinstance(raw_ai_condition, dict) else {}
        analysis_mode = str(raw_ai_condition.get("analysisMode") or "always").strip()
        if analysis_mode not in {"always", "not_successful"}:
            analysis_mode = "always"
        status_codes: list[str] = []
        raw_status_codes = raw_ai_condition.get("statusCodes")
        if isinstance(raw_status_codes, list):
            for item in raw_status_codes:
                status_code = str(item or "").strip()
                if status_code and status_code not in status_codes:
                    status_codes.append(status_code)
        merged["logPullDefaults"]["autoAiAnalysisCondition"] = {
            "analysisMode": analysis_mode,
            "statusFilterEnabled": bool(raw_ai_condition.get("statusFilterEnabled")),
            "statusCodes": status_codes,
        }
        # 自动AI MCP自助取证开关归一化：只接受布尔值，存量配置缺键时取默认 False（旁路能力不动现状）。
        merged["logPullDefaults"]["aiMcpEnabled"] = bool(merged["logPullDefaults"].get("aiMcpEnabled"))
        # MCP POS 拉取预算归一化：正整数、下限 1 上限 100，存量缺键取默认 20。
        try:
            budget_value = int(merged["logPullDefaults"].get("mcpPosPullMaxPerTask") or 20)
        except (TypeError, ValueError):
            budget_value = 20
        merged["logPullDefaults"]["mcpPosPullMaxPerTask"] = max(1, min(100, budget_value))
        # 仓库映射自动派生开关归一化：布尔开关 + 单项目上限（1~50，缺省 3）。
        merged["logPullDefaults"]["autoCreateRepoMapping"] = bool(
            merged["logPullDefaults"].get("autoCreateRepoMapping")
        )
        try:
            auto_mapping_limit = int(merged["logPullDefaults"].get("autoCreateRepoMappingMaxPerProject") or 3)
        except (TypeError, ValueError):
            auto_mapping_limit = 3
        merged["logPullDefaults"]["autoCreateRepoMappingMaxPerProject"] = max(1, min(50, auto_mapping_limit))
        merged["logPullDefaults"]["autoLogPullStopCondition"] = cls.normalize_auto_log_pull_stop_condition(
            merged["logPullDefaults"].get("autoLogPullStopCondition")
        )
        # 最大并发数已迁移到日志拉取存储配置（maxWorkers），这里剔除历史遗留字段，避免两处配置不一致。
        merged["logPullDefaults"].pop("logPullConcurrency", None)
        if not isinstance(merged.get("promptTemplates"), dict):
            merged["promptTemplates"] = cls.default_sync_config()["promptTemplates"]
        merged["statClassification"] = cls.normalize_stat_classification_config(merged.get("statClassification"))
        merged["aiClassification"] = cls.normalize_ai_classification_config(merged.get("aiClassification"))
        external_sync_bitable = (
            merged.get("externalSyncBitable")
            if isinstance(merged.get("externalSyncBitable"), dict)
            else {}
        )
        external_sync_bitable = {
            **cls.default_external_sync_bitable_config(),
            **external_sync_bitable,
        }
        external_sync_bitable["enabled"] = bool(external_sync_bitable.get("enabled"))
        external_sync_bitable["appId"] = str(external_sync_bitable.get("appId") or "").strip()
        external_sync_bitable["appSecret"] = str(external_sync_bitable.get("appSecret") or "").strip()
        external_sync_bitable["appToken"] = str(external_sync_bitable.get("appToken") or "").strip()
        external_sync_bitable["tableId"] = str(external_sync_bitable.get("tableId") or "").strip()
        external_sync_bitable["viewId"] = str(external_sync_bitable.get("viewId") or "").strip()
        merged["externalSyncBitable"] = external_sync_bitable
        merged["bitablePull"] = cls.normalize_bitable_pull_config(
            merged.get("bitablePull"),
            feishu_auth=feishu_auth,
            bitable_common=merged["bitableCommon"],
        )
        # ServiceNow 拉取段：默认值兜底 + 归一化，保证保存其他配置段时该段不被冲掉
        merged["snowPull"] = cls.normalize_service_now_pull_config(merged.get("snowPull"))
        # SG 工单提取段：默认值兜底 + 归一化，保证保存其他配置段时该段不被冲掉
        merged["sgPull"] = cls.normalize_sg_otrs_pull_config(merged.get("sgPull"))
        external_sync_required_fields = merged.get("externalSyncRequiredFields")
        if isinstance(external_sync_required_fields, list):
            normalized_required_fields: list[str] = []
            for item in external_sync_required_fields:
                field_name = str(item or "").strip()
                if field_name and field_name not in normalized_required_fields:
                    normalized_required_fields.append(field_name)
            merged["externalSyncRequiredFields"] = normalized_required_fields or list(
                cls.DEFAULT_EXTERNAL_SYNC_REQUIRED_FIELDS
            )
        else:
            merged["externalSyncRequiredFields"] = cls.derive_required_fields_from_external_field_model(
                merged.get("externalFieldModel")
            )
        if not isinstance(merged.get("remoteSync"), dict):
            merged["remoteSync"] = cls.default_remote_sync_config()
        else:
            remote_sync = dict(cls.default_remote_sync_config())
            remote_sync.update(merged.get("remoteSync") or {})
            remote_sync.pop("headers", None)
            remote_sync["credentialBindingId"] = str(remote_sync.get("credentialBindingId") or "").strip()
            remote_sync["origin"] = str(remote_sync.get("origin") or "").strip()
            remote_sync["enabled"] = bool(remote_sync.get("enabled"))
            remote_sync["limit"] = min(max(int(remote_sync.get("limit") or 50), 1), 200)
            remote_sync["includeClosed"] = bool(remote_sync.get("includeClosed", True))
            remote_sync["timeoutSec"] = max(int(remote_sync.get("timeoutSec") or 30), 10)
            remote_sync["pullUrl"] = str(remote_sync.get("pullUrl") or "").strip()
            remote_sync["ackUrl"] = str(remote_sync.get("ackUrl") or "").strip()
            remote_sync["consumer"] = str(remote_sync.get("consumer") or "").strip()
            remote_sync["sourceSystem"] = str(remote_sync.get("sourceSystem") or "public").strip() or "public"
            merged["remoteSync"] = remote_sync
        group_push = merged.get("groupPush") if isinstance(merged.get("groupPush"), dict) else {}
        default_group_push = cls.default_group_push_config()
        group_push = {**default_group_push, **group_push}
        group_push["sendMode"] = TicketSyncNotifyService._normalize_send_mode(group_push.get("sendMode"))
        group_push["enabled"] = bool(group_push.get("enabled"))
        group_push["sendAfterExternalSync"] = bool(group_push.get("sendAfterExternalSync"))
        group_push["sendAfterRemotePull"] = bool(group_push.get("sendAfterRemotePull"))
        group_push["sendAfterBitablePull"] = bool(group_push.get("sendAfterBitablePull"))
        group_push["sendAfterManualCreate"] = bool(group_push.get("sendAfterManualCreate"))
        group_push["sendAfterSnowPull"] = bool(group_push.get("sendAfterSnowPull"))
        group_push["sendAfterSgPull"] = bool(group_push.get("sendAfterSgPull"))
        group_push["pushIds"] = TicketSyncNotifyService._normalize_push_ids(group_push.get("pushIds"))
        group_push["appChatIds"] = TicketSyncNotifyService._normalize_chat_ids(group_push.get("appChatIds"))
        group_push["autoPushCondition"] = str(group_push.get("autoPushCondition") or "").strip()
        # 延迟导入：规则服务与配置服务互相依赖（规则服务经群推送服务引用配置），
        # 模块级导入会形成循环依赖，方法内导入打破引用环。
        from modules.ticket.service.sync.ticket_group_mention_rule_service import TicketGroupMentionRuleService

        # strict=True：保存链路下条件语法错误直接抛错，避免规则被静默丢弃让用户误以为保存成功。
        group_push["mentionRules"] = TicketGroupMentionRuleService.normalize_rules(
            group_push.get("mentionRules"), strict=True
        )
        # 工单→人员映射段归一化：条件语法同样按保存链路严格校验（缺段时默认值兜底不被冲掉）。
        merged["ticketAssignments"] = cls.normalize_ticket_assignments_config(
            merged.get("ticketAssignments"), strict=True
        )
        # 工单字段归属规则段归一化：条件语法保存链路严格校验（缺段时默认值兜底不被冲掉）。
        merged["ticketFieldRules"] = cls.normalize_ticket_field_rules_config(
            merged.get("ticketFieldRules"), strict=True
        )
        group_push["mentionRuleHitStrategy"] = TicketGroupMentionRuleService.normalize_hit_strategy(
            group_push.get("mentionRuleHitStrategy")
        )
        group_push["appId"] = str(group_push.get("appId") or "").strip()
        group_push["appSecret"] = str(group_push.get("appSecret") or "").strip()
        group_push["aiResultFollowUp"] = cls._normalize_ai_result_follow_up_config(group_push.get("aiResultFollowUp"))
        priority_routes = group_push.get("priorityRoutes") if isinstance(group_push.get("priorityRoutes"), list) else []
        normalized_priority_routes: list[dict[str, Any]] = []
        for route in priority_routes:
            if not isinstance(route, dict):
                continue
            route_condition = str(route.get("condition") or "").strip()
            priorities_raw = route.get("priorities")
            if isinstance(priorities_raw, str):
                priorities = [TicketSyncNotifyService._normalize_priority(item) for item in priorities_raw.split(",")]
            elif isinstance(priorities_raw, list):
                priorities = [TicketSyncNotifyService._normalize_priority(item) for item in priorities_raw]
            else:
                priorities = []
            priorities = [item for item in priorities if item]
            push_ids = TicketSyncNotifyService._normalize_push_ids(route.get("pushIds"))
            chat_ids = TicketSyncNotifyService._normalize_chat_ids(route.get("chatIds") or route.get("appChatIds"))
            # 条件路由：condition 非空时保存前校验语法，错误直接抛错（与推送条件、圈人规则同口径），
            # 避免路由被静默丢弃让用户误以为保存成功；条件路由允许不配 priorities。
            if route_condition:
                validate_ticket_condition_syntax(route_condition)
            elif not priorities:
                # 兼容存量：无 condition 的路由仍必须有 priorities 才保留（兜底路由由主推送目标承担）。
                continue
            normalized_priority_routes.append(
                {
                    "condition": route_condition,
                    "priorities": priorities,
                    "pushIds": push_ids,
                    "chatIds": chat_ids,
                }
            )
        group_push["priorityRoutes"] = normalized_priority_routes
        group_push["template"] = str(group_push.get("template") or "").strip()
        group_push["manualTemplate"] = str(group_push.get("manualTemplate") or "").strip()
        if not group_push["appId"]:
            group_push["appId"] = feishu_auth["appId"]
        if not group_push["appSecret"]:
            group_push["appSecret"] = feishu_auth["appSecret"]
        merged["groupPush"] = group_push

        message_sync = merged.get("messageSync") if isinstance(merged.get("messageSync"), dict) else {}
        default_message_sync = cls.default_message_sync_config()
        message_sync = {**default_message_sync, **message_sync}
        message_sync["enabled"] = SyncUtil.to_bool(message_sync.get("enabled"), False)
        message_sync["feishuEventEnabled"] = SyncUtil.to_bool(message_sync.get("feishuEventEnabled"), False)
        message_sync["feishuWsEnabled"] = SyncUtil.to_bool(message_sync.get("feishuWsEnabled"), False)
        message_sync["feishuWsEncryptKey"] = str(message_sync.get("feishuWsEncryptKey") or "").strip()
        message_sync["feishuWsVerificationToken"] = str(
            message_sync.get("feishuWsVerificationToken") or ""
        ).strip()
        # 卡片快捷操作总开关（读写两端键列表须同步维护，漏配会被默认 False 覆盖）
        message_sync["cardActionEnabled"] = SyncUtil.to_bool(message_sync.get("cardActionEnabled"), False)
        # @机器人 AI 指令开关（同上，读写两端键列表须同步维护）
        message_sync["aiCommandEnabled"] = SyncUtil.to_bool(message_sync.get("aiCommandEnabled"), False)
        # @机器人 自由问答开关（读写两端键列表须同步维护）
        message_sync["aiFreeCommandEnabled"] = SyncUtil.to_bool(message_sync.get("aiFreeCommandEnabled"), False)
        # 自由问答独立 Provider/模型/超时（留空回退 AI 分类任务配置；读写两端键列表须同步维护）
        raw_free_config = message_sync.get("aiFreeCommandConfig")
        free_config = raw_free_config if isinstance(raw_free_config, dict) else {}
        message_sync["aiFreeCommandConfig"] = {
            "providerCode": str(free_config.get("providerCode") or "").strip(),
            "modelName": str(free_config.get("modelName") or "").strip(),
            "timeoutSec": min(max(SyncUtil.safe_int(free_config.get("timeoutSec")) or 60, 10), 600),
        }
        try:
            reconcile_minutes = int(message_sync.get("reconcileLookbackMinutes") or 120)
        except (TypeError, ValueError):
            reconcile_minutes = 120
        message_sync["reconcileLookbackMinutes"] = max(5, min(reconcile_minutes, 1440))
        message_sync["reconcileChatIds"] = TicketSyncNotifyService._normalize_chat_ids(
            message_sync.get("reconcileChatIds")
        )
        message_sync["allowedChatIds"] = TicketSyncNotifyService._normalize_chat_ids(
            message_sync.get("allowedChatIds")
        )
        message_sync["ignoreBotOpenIds"] = [
            str(item or "").strip()
            for item in (
                message_sync.get("ignoreBotOpenIds")
                if isinstance(message_sync.get("ignoreBotOpenIds"), list)
                else str(message_sync.get("ignoreBotOpenIds") or "").split(",")
            )
            if str(item or "").strip()
        ]
        message_sync["syncFeishuCommentToTicket"] = SyncUtil.to_bool(
            message_sync.get("syncFeishuCommentToTicket"),
            True,
        )
        message_sync["syncFeishuCommentToBitable"] = SyncUtil.to_bool(
            message_sync.get("syncFeishuCommentToBitable"),
            False,
        )
        message_sync["syncTicketCommentToBitable"] = SyncUtil.to_bool(
            message_sync.get("syncTicketCommentToBitable"),
            False,
        )
        message_sync["syncTicketCommentToFeishuThread"] = SyncUtil.to_bool(
            message_sync.get("syncTicketCommentToFeishuThread"),
            False,
        )
        message_sync["syncBitableNewStepToFeishuThread"] = SyncUtil.to_bool(
            message_sync.get("syncBitableNewStepToFeishuThread"),
            False,
        )
        message_sync["syncBitableRecordComments"] = SyncUtil.to_bool(
            message_sync.get("syncBitableRecordComments"),
            False,
        )
        message_sync["bitableRecordCommentMaxTickets"] = max(
            SyncUtil.safe_int(message_sync.get("bitableRecordCommentMaxTickets")) or 200,
            1,
        )
        message_sync["bitableRecordCommentApiPath"] = str(
            message_sync.get("bitableRecordCommentApiPath") or ""
        ).strip()
        message_sync["bitableStepReasonField"] = (
            str(message_sync.get("bitableStepReasonField") or "stepReason").strip() or "stepReason"
        )
        message_sync["bitableTicketNoField"] = (
            str(message_sync.get("bitableTicketNoField") or "ticketNo").strip() or "ticketNo"
        )
        message_sync["appendStepReasonFormat"] = (
            str(message_sync.get("appendStepReasonFormat") or "{date} {user}：{content}").strip()
            or "{date} {user}：{content}"
        )
        merged["messageSync"] = message_sync

        person_reminder = merged.get("personReminder") if isinstance(merged.get("personReminder"), dict) else {}
        default_person_reminder = cls.default_person_reminder_config()
        person_reminder = {**default_person_reminder, **person_reminder}
        person_reminder["sendMode"] = TicketSyncNotifyService._normalize_send_mode(person_reminder.get("sendMode"))
        person_reminder["dataSource"] = TicketSyncNotifyService._normalize_person_data_source(
            person_reminder.get("dataSource")
        )
        person_reminder["enabled"] = bool(person_reminder.get("enabled"))
        person_reminder["pushIds"] = TicketSyncNotifyService._normalize_push_ids(person_reminder.get("pushIds"))
        person_reminder["appId"] = str(person_reminder.get("appId") or "").strip()
        person_reminder["appSecret"] = str(person_reminder.get("appSecret") or "").strip()
        person_reminder["feishuAppId"] = str(person_reminder.get("feishuAppId") or "").strip()
        person_reminder["feishuAppSecret"] = str(person_reminder.get("feishuAppSecret") or "").strip()
        person_reminder["appToken"] = str(person_reminder.get("appToken") or "").strip()
        person_reminder["tableId"] = str(person_reminder.get("tableId") or "").strip()
        person_reminder["viewId"] = str(person_reminder.get("viewId") or "").strip()
        person_reminder["filterFormula"] = cls.normalize_bitable_filter_config(person_reminder.get("filterFormula"))
        person_reminder["personField"] = str(person_reminder.get("personField") or "").strip()
        person_reminder["timeField"] = str(person_reminder.get("timeField") or "").strip()
        person_reminder["thresholdMinutes"] = max(SyncUtil.safe_int(person_reminder.get("thresholdMinutes")) or 30, 1)
        person_reminder["messageTemplate"] = str(person_reminder.get("messageTemplate") or "").strip()
        person_reminder["rowsMarkdownTemplate"] = str(person_reminder.get("rowsMarkdownTemplate") or "").strip()
        person_reminder["maxRowsPerPerson"] = max(SyncUtil.safe_int(person_reminder.get("maxRowsPerPerson")) or 20, 1)
        person_reminder["pageSize"] = min(max(SyncUtil.safe_int(person_reminder.get("pageSize")) or 500, 1), 500)
        from modules.ticket.service.sync.ticket_group_mention_rule_service import TicketGroupMentionRuleService

        circle_mode = str(person_reminder.get("circleMode") or "person").strip().lower()
        person_reminder["circleMode"] = circle_mode if circle_mode in {"person", "rule"} else "person"
        person_reminder["receiverRules"] = TicketGroupMentionRuleService.normalize_rules(
            person_reminder.get("receiverRules"), strict=True
        )
        person_reminder["receivers"] = TicketGroupMentionRuleService.normalize_receivers(
            person_reminder.get("receivers")
        )
        if not person_reminder["appId"]:
            person_reminder["appId"] = person_reminder["feishuAppId"]
        if not person_reminder["appSecret"]:
            person_reminder["appSecret"] = person_reminder["feishuAppSecret"]
        person_reminder["feishuAppId"] = person_reminder["appId"]
        person_reminder["feishuAppSecret"] = person_reminder["appSecret"]
        merged["personReminder"] = person_reminder

        summary_report = merged.get("summaryReport") if isinstance(merged.get("summaryReport"), dict) else {}
        default_summary_report = cls.default_summary_report_config()
        summary_report = {**default_summary_report, **summary_report}
        summary_report["enabled"] = bool(summary_report.get("enabled"))
        summary_report["sendMode"] = TicketSyncNotifyService._normalize_send_mode(summary_report.get("sendMode"))
        summary_report["dataSource"] = TicketSyncNotifyService._normalize_summary_data_source(
            summary_report.get("dataSource")
        )
        summary_report["pushIds"] = TicketSyncNotifyService._normalize_push_ids(summary_report.get("pushIds"))
        summary_report["appChatIds"] = TicketSyncNotifyService._normalize_chat_ids(summary_report.get("appChatIds"))
        summary_report["appId"] = str(summary_report.get("appId") or "").strip()
        summary_report["appSecret"] = str(summary_report.get("appSecret") or "").strip()
        summary_report["timeField"] = TicketSyncNotifyService._resolve_summary_time_field(
            summary_report.get("timeField")
        )
        summary_report["appToken"] = str(summary_report.get("appToken") or "").strip()
        summary_report["tableId"] = str(summary_report.get("tableId") or "").strip()
        summary_report["viewId"] = str(summary_report.get("viewId") or "").strip()
        summary_report["filterFormula"] = cls.normalize_bitable_filter_config(summary_report.get("filterFormula"))
        summary_report["statusField"] = str(summary_report.get("statusField") or "状态").strip() or "状态"
        summary_report["categoryField"] = str(summary_report.get("categoryField") or "分类").strip() or "分类"
        summary_report["priorityField"] = str(summary_report.get("priorityField") or "优先级").strip() or "优先级"
        summary_report["bitableTimeField"] = str(summary_report.get("bitableTimeField") or "").strip()
        summary_report["pageSize"] = min(max(SyncUtil.safe_int(summary_report.get("pageSize")) or 500, 1), 500)
        summary_report["aiEnabled"] = bool(summary_report.get("aiEnabled"))
        summary_report["aiProviderCode"] = str(summary_report.get("aiProviderCode") or "").strip()
        summary_report["aiPromptCode"] = str(summary_report.get("aiPromptCode") or "").strip()
        summary_report["windowMinutes"] = max(SyncUtil.safe_int(summary_report.get("windowMinutes")) or 60, 1)
        summary_report["endDelayMinutes"] = max(SyncUtil.safe_int(summary_report.get("endDelayMinutes")) or 0, 0)
        summary_report["startTime"] = str(summary_report.get("startTime") or "").strip()
        summary_report["endTime"] = str(summary_report.get("endTime") or "").strip()
        summary_report["statisticsMode"] = str(summary_report.get("statisticsMode") or "snapshot").strip().lower()
        summary_report["includeClosed"] = bool(summary_report.get("includeClosed", True))
        summary_report["messageTemplate"] = str(summary_report.get("messageTemplate") or "").strip()
        merged["summaryReport"] = summary_report

        from modules.ticket.service.sync.ticket_group_mention_rule_service import TicketGroupMentionRuleService

        merged["versionRegistrationCheck"] = cls.normalize_version_registration_check_config(
            merged.get("versionRegistrationCheck")
        )

        stat_classification = cls.normalize_stat_classification_config(merged.get("statClassification"))
        merged["statClassification"] = stat_classification
        merged["externalClassificationMappings"] = cls.normalize_external_classification_mappings(
            merged.get("externalClassificationMappings"), stat_classification["issueTypes"]
        )
        merged["statisticFieldKeys"] = [
            item for item in (merged.get("statisticFieldKeys") if isinstance(merged.get("statisticFieldKeys"), list) else [])
            if item in {"issueTypeId", "isProblem", "status", "source", "rootCauseType", "solutionType", "resolutionCode", "internalPriority", "projectId", "moduleId", "moduleCode"}
        ]
        merged["customTrendMetrics"] = cls.normalize_custom_trend_metrics(merged.get("customTrendMetrics"))
        merged["customStatisticsProfiles"] = TicketCustomStatisticsDefinitionService.normalize_profiles(
            merged.get("customStatisticsProfiles")
        )

        merged["aiSyncExtract"] = TicketSyncAiConfigService.normalize_section(
            "aiSyncExtract", merged.get("aiSyncExtract")
        )
        merged["translateConfig"] = TicketSyncAiConfigService.normalize_section(
            "translateConfig", merged.get("translateConfig")
        )
        merged["titleSummaryConfig"] = TicketSyncAiConfigService.normalize_section(
            "titleSummaryConfig", merged.get("titleSummaryConfig")
        )
        merged["knowledgeConfig"] = TicketSyncAiConfigService.normalize_section(
            "knowledgeConfig", merged.get("knowledgeConfig")
        )
        merged["statusSummaryConfig"] = TicketSyncAiConfigService.normalize_section(
            "statusSummaryConfig", merged.get("statusSummaryConfig")
        )
        # 附件识别段：默认值兜底 + 归一化，保证保存其他配置段时识别段不被冲掉
        merged["imageRecognizeConfig"] = TicketSyncAiConfigService.normalize_section(
            "imageRecognizeConfig", merged.get("imageRecognizeConfig")
        )
        # 统计指令意图识别段：同上，保证保存其他配置段时该段不被冲掉
        merged["aiStatsIntent"] = TicketSyncAiConfigService.normalize_section(
            "aiStatsIntent", merged.get("aiStatsIntent")
        )

        # 门店级联提取段：默认值兜底 + 字段归一化，保证保存其他配置段时该段不被冲掉
        store_extraction = {
            **cls.default_store_extraction_config(),
            **(merged.get("storeExtractionConfig") if isinstance(merged.get("storeExtractionConfig"), dict) else {}),
        }
        store_extraction["enabled"] = bool(store_extraction.get("enabled"))
        store_extraction["tail3Enabled"] = bool(store_extraction.get("tail3Enabled"))
        store_extraction["reporterCandidatesEnabled"] = bool(store_extraction.get("reporterCandidatesEnabled"))
        store_extraction["imageStoreCandidatesEnabled"] = bool(store_extraction.get("imageStoreCandidatesEnabled"))
        try:
            raw_max = store_extraction.get("maxCandidates")
            # 显式传入 0 也算非法值（0 会使级联永不命中），与 None/非数字一并回退默认。
            max_candidates = int(raw_max) if raw_max not in (None, "", 0) else 8
        except (TypeError, ValueError):
            max_candidates = 8
        # 候选上限 1-20：0 会使级联永不命中（变相关死总开关），过大拖慢查表。
        store_extraction["maxCandidates"] = max(1, min(max_candidates, 20))
        merged["storeExtractionConfig"] = store_extraction

        automation_config = merged.get("automationConfig") if isinstance(merged.get("automationConfig"), dict) else {}
        default_automation = cls.default_automation_config()
        automation_config = {**default_automation, **automation_config}
        for key in (
            "autoIdentifyOnExternalSync", "autoIdentifyOnRemotePull", "autoIdentifyOnBitablePull",
            "autoIdentifyOnManualCreate", "autoIdentifyOnSnowPull",
            "autoLogPullOnExternalSync", "autoLogPullOnRemotePull", "autoLogPullOnBitablePull",
            "autoLogPullOnManualCreate", "autoLogPullOnSnowPull",
            "autoAiAnalysisOnExternalSync", "autoAiAnalysisOnRemotePull", "autoAiAnalysisOnBitablePull",
            "autoAiAnalysisOnManualCreate", "autoAiAnalysisOnSnowPull",
        ):
            automation_config[key] = bool(automation_config.get(key))
        merged["automationConfig"] = automation_config

        automation_notification = (
            merged.get("automationNotification")
            if isinstance(merged.get("automationNotification"), dict)
            else {}
        )
        automation_notification = {
            **cls.default_automation_notification_config(),
            **automation_notification,
        }
        automation_notification["enabled"] = bool(automation_notification.get("enabled"))
        automation_notification["pushIds"] = TicketSyncNotifyService._normalize_push_ids(
            automation_notification.get("pushIds") or automation_notification.get("push_ids")
        )
        for status_key in ("success", "failed"):
            status_config = automation_notification.get(status_key)
            automation_notification[status_key] = {
                "push": bool(status_config.get("push"))
                if isinstance(status_config, dict)
                else True
            }
        automation_notification["messageTemplate"] = str(
            automation_notification.get("messageTemplate")
            or automation_notification.get("message_template")
            or ""
        ).strip()
        merged["automationNotification"] = automation_notification
        merged["automationScope"] = TicketAutomationScopeService.normalize_config(
            merged.get("automationScope")
        )
        if not isinstance(merged.get("projectMappings"), list):
            merged["projectMappings"] = []
        if not isinstance(merged.get("moduleMappings"), list):
            merged["moduleMappings"] = []
        # 模块未命中留空开关：布尔归一（缺失/非法值回落 true 保持现状行为）
        merged["moduleNameKeepRawOnMiss"] = bool(merged.get("moduleNameKeepRawOnMiss", True))
        if not isinstance(merged.get("vendorMappings"), list):
            merged["vendorMappings"] = []
        if not isinstance(merged.get("storeMappings"), list):
            merged["storeMappings"] = []
        if not isinstance(merged.get("statusMappings"), list):
            merged["statusMappings"] = []
        if not isinstance(merged.get("assigneeMappings"), list):
            merged["assigneeMappings"] = []
        if not isinstance(merged.get("posPatterns"), list):
            merged["posPatterns"] = cls.default_sync_config()["posPatterns"]
        if not isinstance(merged.get("scoPatterns"), list):
            merged["scoPatterns"] = cls.default_sync_config()["scoPatterns"]
        if not isinstance(merged.get("versionPatterns"), list):
            merged["versionPatterns"] = cls.default_sync_config()["versionPatterns"]
        merged["defaultPullLimit"] = min(max(int(merged.get("defaultPullLimit") or 50), 1), 200)
        return merged

    @classmethod
    def normalize_auto_log_pull_stop_condition(cls, condition: dict[str, Any] | None) -> dict[str, Any]:
        """
        归一化自动拉日志停止条件。
        :param condition: 原始停止条件
        :return: 归一化后的停止条件
        """
        raw_condition = condition if isinstance(condition, dict) else {}
        normalized_status_codes: list[str] = []
        raw_status_codes = raw_condition.get("statusCodes")
        if isinstance(raw_status_codes, list):
            for item in raw_status_codes:
                status_code = str(item or "").strip()
                if status_code and status_code not in normalized_status_codes:
                    normalized_status_codes.append(status_code)
        return {
            "enabled": bool(raw_condition.get("enabled")),
            "statusCodes": normalized_status_codes,
            "cancelActiveRecords": bool(raw_condition.get("cancelActiveRecords", True)),
        }

    @classmethod
    def get_auto_log_pull_stop_condition(cls, config: dict[str, Any] | None) -> dict[str, Any]:
        """
        从同步配置中提取自动拉日志停止条件。
        :param config: 同步配置
        :return: 归一化后的停止条件
        """
        log_pull_defaults = config.get("logPullDefaults") if isinstance(config, dict) else {}
        if not isinstance(log_pull_defaults, dict):
            log_pull_defaults = {}
        return cls.normalize_auto_log_pull_stop_condition(log_pull_defaults.get("autoLogPullStopCondition"))

    @classmethod
    def match_auto_log_pull_stop_condition(
        cls,
        ticket_status: str | None,
        config: dict[str, Any] | None,
    ) -> dict[str, Any]:
        """
        判断工单状态是否命中自动拉日志停止条件。
        :param ticket_status: 当前工单内部状态编码
        :param config: 同步配置
        :return: 命中结果与上下文
        """
        condition = cls.get_auto_log_pull_stop_condition(config)
        normalized_status = str(ticket_status or "").strip()
        matched = bool(
            condition.get("enabled")
            and normalized_status
            and normalized_status in condition.get("statusCodes", [])
        )
        reason = f"工单状态[{normalized_status}]命中自动拉日志停止条件" if matched else ""
        return {
            "matched": matched,
            "ticketStatus": normalized_status,
            "reason": reason,
            "condition": condition,
        }


    # --- migrated from TicketSyncService.ensure_param_config_rows ---

    @classmethod
    async def ensure_param_config_rows(cls, db: AsyncSession) -> None:
        """懒初始化同步配置行；AsyncSession 版本供异步链路使用。"""
        now = datetime.now()
        existing = (await db.execute(select(SysConfig).where(SysConfig.config_key == cls.CONFIG_KEY))).scalars().first()
        if existing:
            return
        db.add(
            SysConfig(
                config_name="工单同步自动化配置",
                config_key=cls.CONFIG_KEY,
                config_value=SyncUtil.json_dumps(cls.default_sync_config()),
                config_type="Y",
                create_by="system",
                update_by="system",
                create_time=now,
                update_time=now,
                remark="外部工单同步、内网拉取、规则识别和自动化链路配置 JSON",
            )
        )
        await db.flush()

    @classmethod
    def ensure_param_config_rows_sync(cls, db: Session) -> None:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        now = datetime.now()
        existing = db.query(SysConfig).filter(SysConfig.config_key == cls.CONFIG_KEY).first()
        if existing:
            return
        db.add(
            SysConfig(
                config_name="工单同步自动化配置",
                config_key=cls.CONFIG_KEY,
                config_value=SyncUtil.json_dumps(cls.default_sync_config()),
                config_type="Y",
                create_by="system",
                update_by="system",
                create_time=now,
                update_time=now,
                remark="外部工单同步、内网拉取、规则识别和自动化链路配置 JSON",
            )
        )
        db.flush()

    # --- migrated from TicketSyncService._load_sync_config ---

    @classmethod
    async def load_sync_config(cls, db: AsyncSession) -> dict[str, Any]:
        """读取同步配置（异步主方法）；未迁移调用方请使用 load_sync_config_sync。"""
        await cls.ensure_param_config_rows(db)
        row = (await db.execute(select(SysConfig).where(SysConfig.config_key == cls.CONFIG_KEY))).scalars().first()
        config = SyncUtil.json_loads(getattr(row, "config_value", None), cls.default_sync_config())
        if not isinstance(config, dict):
            return cls.default_sync_config()
        return cls.normalize_sync_config(config)

    @classmethod
    def load_sync_config_sync(cls, db: Session) -> dict[str, Any]:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        cls.ensure_param_config_rows_sync(db)
        row = db.query(SysConfig).filter(SysConfig.config_key == cls.CONFIG_KEY).first()
        config = SyncUtil.json_loads(getattr(row, "config_value", None), cls.default_sync_config())
        if not isinstance(config, dict):
            return cls.default_sync_config()
        return cls.normalize_sync_config(config)

    # --- migrated from TicketSyncService.get_sync_automation_config_services ---

    @classmethod
    def get_sync_automation_config_services(cls, db: Session) -> dict[str, Any]:
        config_value = cls.load_sync_config_sync(db)
        config_value["externalSyncRequiredFields"] = cls.derive_required_fields_from_external_field_model(
            config_value.get("externalFieldModel")
        )
        return {
            "configKey": cls.CONFIG_KEY,
            "configValue": config_value,
        }

    # --- migrated from TicketSyncService.get_ticket_stat_classification_options ---

    @classmethod
    async def get_ticket_stat_classification_options(cls, db: AsyncSession) -> dict[str, Any]:
        """
        获取工单分类统计枚举选项（异步主方法）。
        :param db: 数据库会话
        :return: 工单分类统计枚举配置
        """
        config = await cls.load_sync_config(db)
        return cls.normalize_stat_classification_config(config.get("statClassification"))

    @classmethod
    def get_ticket_stat_classification_options_sync(cls, db: Session) -> dict[str, Any]:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        config = cls.load_sync_config_sync(db)
        return cls.normalize_stat_classification_config(config.get("statClassification"))

    # --- migrated from TicketSyncService.update_sync_automation_config_services ---

    @classmethod
    def update_sync_automation_config_services(
        cls,
        db: Session,
        config_value: dict[str, Any],
        current_user_name: str,
    ) -> CrudResponseModel:
        """
        保存工单同步自动化配置。

        :param db: 数据库会话。
        :param config_value: 前端提交的完整同步配置。
        :param current_user_name: 当前用户名。
        :return: 保存结果。
        """
        try:
            merged = cls.normalize_sync_config(config_value)
            now = datetime.now()
            row = db.query(SysConfig).filter(SysConfig.config_key == cls.CONFIG_KEY).first()
            if row:
                row.config_name = "工单同步自动化配置"
                row.config_value = SyncUtil.json_dumps(merged)
                row.config_type = "Y"
                row.update_by = current_user_name
                row.update_time = now
            else:
                db.add(
                    SysConfig(
                        config_name="工单同步自动化配置",
                        config_key=cls.CONFIG_KEY,
                        config_value=SyncUtil.json_dumps(merged),
                        config_type="Y",
                        create_by=current_user_name,
                        update_by=current_user_name,
                        create_time=now,
                        update_time=now,
                        remark="外部工单同步、内网拉取、规则识别和自动化链路配置 JSON",
                    )
                )
            db.commit()
            return CrudResponseModel(is_success=True, message="保存成功", result=merged)
        except Exception as exc:
            db.rollback()
            raise exc

    # --- migrated from TicketSyncService.get_sync_notify_push_options_services ---

    @classmethod
    def get_sync_notify_push_options_services(cls, db: Session) -> list[dict[str, Any]]:
        """
        查询通知相关可选推送配置。

        :param db: 数据库会话。
        :return: 推送配置列表。
        """
        return TicketSyncNotifyService.list_push_options(db)

    # --- 批5：异步主方法（供 controller 事件循环直 await；同步版保留给 celery 与未迁移域）---

    @classmethod
    async def get_sync_automation_config_services_async(cls, db: AsyncSession) -> dict[str, Any]:
        """读取工单同步自动化配置（异步主方法，语义与同步版一致）。"""
        config_value = await cls.load_sync_config(db)
        config_value["externalSyncRequiredFields"] = cls.derive_required_fields_from_external_field_model(
            config_value.get("externalFieldModel")
        )
        return {
            "configKey": cls.CONFIG_KEY,
            "configValue": config_value,
        }

    @classmethod
    async def update_sync_automation_config_services_async(
        cls,
        db: AsyncSession,
        config_value: dict[str, Any],
        current_user_name: str,
    ) -> CrudResponseModel:
        """
        保存工单同步自动化配置（异步主方法，语义与同步版一致）。

        :param db: 异步数据库会话。
        :param config_value: 前端提交的完整同步配置。
        :param current_user_name: 当前用户名。
        :return: 保存结果。
        """
        try:
            merged = cls.normalize_sync_config(config_value)
            now = datetime.now()
            stmt = select(SysConfig).where(SysConfig.config_key == cls.CONFIG_KEY).limit(1)
            row = (await db.execute(stmt)).scalars().first()
            if row:
                row.config_name = "工单同步自动化配置"
                row.config_value = SyncUtil.json_dumps(merged)
                row.config_type = "Y"
                row.update_by = current_user_name
                row.update_time = now
            else:
                db.add(
                    SysConfig(
                        config_name="工单同步自动化配置",
                        config_key=cls.CONFIG_KEY,
                        config_value=SyncUtil.json_dumps(merged),
                        config_type="Y",
                        create_by=current_user_name,
                        update_by=current_user_name,
                        create_time=now,
                        update_time=now,
                        remark="外部工单同步、内网拉取、规则识别和自动化链路配置 JSON",
                    )
                )
            await db.commit()
            return CrudResponseModel(is_success=True, message="保存成功", result=merged)
        except Exception as exc:
            await db.rollback()
            raise exc

    @classmethod
    async def get_sync_notify_push_options_services_async(cls, db: AsyncSession) -> list[dict[str, Any]]:
        """
        查询通知相关可选推送配置（异步主方法，语义与同步版一致）。

        :param db: 异步数据库会话。
        :return: 推送配置列表。
        """
        return await TicketSyncNotifyService.list_push_options_async(db)
