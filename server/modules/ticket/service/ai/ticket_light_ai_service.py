from __future__ import annotations

import json
import re
from datetime import date, datetime
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from config.database import SessionLocal, loop_bound_session_factory
from module_admin.dao.ai_provider_dao import AiProviderDao
from module_admin.service.ai_prompt_template_service import AiPromptTemplateService
from module_admin.service.ai_provider_capability_service import AiProviderCapabilityService
from module_admin.service.ai_provider_protocol_service import AiProviderProtocolService
from module_admin.service.ai_task_execution_service import AiTaskExecutionService
from modules.ticket.service.sync.ticket_sync_ai_config_service import TicketSyncAiConfigService
from modules.ticket.service.sync.ticket_sync_extract_state_service import TicketSyncExtractStateService
from modules.ticket.util.ticket_log_version_extract_util import extract_version_key_by_patterns
from utils.log_util import logger


class TicketLightAiService:
    """
    工单轻量 AI 任务服务，负责翻译、规则提取等无需 Codex 的接口调用。
    """

    DEFAULT_TIMEOUT_SEC = 60
    # 结构化错误码：超时类失败统一标记，供审计筛选和后续补偿任务判定使用
    ERROR_CODE_TIMEOUT = "AI_TIMEOUT"
    # 结构化错误码：HTTP 层失败（状态码非 2xx），审计落库时随 error_code 记录
    ERROR_CODE_HTTP_FAILED = "AI_HTTP_FAILED"
    # 结构化错误码：响应 JSON 解析/结构校验失败
    ERROR_CODE_UNPARSEABLE = "AI_RESULT_UNPARSEABLE"
    # 结构化错误码：其余未知异常的兜底分类，保证审计失败记录不再出现 error_code 空值
    ERROR_CODE_UNKNOWN = "AI_UNKNOWN_ERROR"
    # httpx 超时异常类型名集合：协议层未包装异常，按类型名判定超时类失败
    TIMEOUT_EXCEPTION_NAMES = frozenset(
        {"TimeoutException", "ConnectTimeout", "ReadTimeout", "WriteTimeout", "PoolTimeout"}
    )
    # HTTP 状态错误异常类型名集合：httpx raise_for_status / openai SDK 状态错误
    HTTP_STATUS_EXCEPTION_NAMES = frozenset({"HTTPStatusError", "APIStatusError"})
    JSON_BLOCK_PATTERN = re.compile(r"```(?:json)?\s*(.*?)\s*```", re.IGNORECASE | re.DOTALL)
    TICKET_CATEGORY_CANDIDATES = (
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
    # 2026-11-13 删除 TICKET_CATEGORY_ALIASES 别名映射表（原 25 条：promotion→促销、
    # 优惠券→券、卡死→POS卡死等）：归一化改为两级匹配（候选精确→候选双向包含）后，
    # 变体输出统一按"预设外新内容"处理，由 autoExpandCategory 开关决定入清单或留空；
    # 等值/大小写类条目本就被候选匹配兜住，语义变体条目的纠正职责移交自动扩展机制。

    DEFAULT_STRUCTURED_CLASSIFICATION_PROMPT = (
        "你是工单分类标注助手。请基于工单标题、描述、当前字段和候选枚举，"
        "输出一个严格 JSON 对象，不要输出 Markdown。"
        "\n\n目标：\n"
        "1. 判断这张工单是否真实问题。\n"
        "2. 判断问题/咨询类型、所属模块、严重程度、根因分类、解决方式和关闭结果。\n"
        "3. 只使用候选枚举中的编码和值；不确定时留空字符串，不要编造。\n\n"
        "输出 JSON 字段：\n"
        "{\n"
        '  "categoryName": "旧分类名称，可选",\n'
        '  "isProblem": true,\n'
        '  "issueTypeId": "候选工单类型编码",\n'
        '  "issueTypeName": "候选工单类型名称",\n'
        '  "moduleName": "业务模块名称，可为空",\n'
        '  "severity": "高/中/低/轻微，可为空",\n'
        '  "rootCauseType": "候选根因分类名称或编码",\n'
        '  "solutionType": "候选解决方式名称或编码",\n'
        '  "resolutionCode": "候选关闭结果编码",\n'
        '  "resolutionName": "候选关闭结果名称",\n'
        '  "problemPatternCode": "候选细分问题类型编码",\n'
        '  "problemPatternName": "候选细分问题类型名称",\n'
        '  "problemPatternConfidence": 0.0,\n'
        '  "rootCause": "简短根因，关闭或已有排查信息时填写",\n'
        '  "solution": "简短解决方案，关闭或已有排查信息时填写",\n'
        '  "needRnd": false,\n'
        '  "needMonitor": false,\n'
        '  "needKb": false,\n'
        '  "confidence": 0.0,\n'
        '  "reason": "一句话解释"\n'
        "}\n\n"
        "判定规则：\n"
        "- 用户咨询、操作问题、需求如此、重复工单通常不是系统真实问题。\n"
        "- 代码缺陷、配置错误、数据异常、接口异常、性能问题通常是真实问题。\n"
        "- 细分问题类型只能从 problemPatterns 候选中选择；没有明确匹配时留空。\n"
        "- moduleName 只能从 moduleOptions 候选中精确选择（按候选名称原文输出）；没有明确匹配时留空，绝不自造模块名。\n"
        "- 工单未关闭或没有处理结论时，rootCauseType、solutionType、resolutionCode 可以留空。\n"
        "- confidence 使用 0 到 1 的小数。"
    )

    DEFAULT_SYNC_EXTRACT_PROMPT = (
        "你是工单信息提取助手。请从工单标题、描述和原始入参中提取关键信息。"
        "输出一个严格 JSON 对象，不要输出 Markdown。\n\n"
        "提取目标：\n"
        "1. title: 如果工单标题不够清晰，可以生成一个更简洁的标题（30字以内）\n"
        "2. category: 从可选分类中选择一个最匹配的分类\n"
        "3. storeName: 门店名称，如'北京一店'、'上海旗舰店'等\n"
        "4. posNo: POS机台编号，输出正整数或null，不是金额、金额片段、订单号、日期、时间或门店编号\n"
        "5. scoNo: SCO机台编号，输出正整数或null，不是金额、金额片段、订单号、日期、时间或门店编号\n"
        "6. logDate: 日志日期，格式 YYYY-MM-DD\n"
        "7. versionKey: 版本号，如'1.0.0.0'、'v2.3.1.0'等\n\n"
        "提取规则：\n"
        "- 如果某个字段在工单中找不到明确信息，返回空字符串或null\n"
        "- POS/SCO 只表示收银机机台编号；应根据 POS/SCO 与编号之间的语义关系判断，不要把普通数字直接当作机台编号\n"
        "- 金额、货币符号、千分位金额、金额小数、订单号、日期、时间、门店编号和日志行号都不能填写到 posNo/scoNo\n"
        "- 例如“#2 POS, $44,510.00”中 posNo 必须为 2，$44,510.00 是金额，不能输出 44、44510 或 510\n"
        "- 若存在多个数字候选但无法确认哪个是机台编号，posNo/scoNo 返回 null，不要猜测\n"
        "- posNo和scoNo输出正整数或null，不要输出带货币符号、千分位或其他说明文字的值\n"
        "- logDate必须是YYYY-MM-DD格式\n"
        "- 不要编造不存在的信息\n\n"
        "输出 JSON 格式：\n"
        "{\n"
        '  "title": "简洁标题",\n'
        '  "category": "分类名称",\n'
        '  "storeName": "门店名称",\n'
        '  "posNo": 2,\n'
        '  "scoNo": null,\n'
        '  "logDate": "YYYY-MM-DD",\n'
        '  "versionKey": "版本号"\n'
        "}"
    )

    @classmethod
    def is_translation_enabled(cls, db: Session) -> bool:
        """
        读取工单轻量翻译总开关。
        :param db: 数据库会话
        :return: 是否启用翻译
        """
        return TicketSyncAiConfigService.is_enabled(db, "translateConfig")

    @classmethod
    def is_title_summary_enabled(cls, db: Session) -> bool:
        """
        读取工单标题总结总开关。
        :param db: 数据库会话
        :return: 是否启用标题总结
        """
        return TicketSyncAiConfigService.is_enabled(db, "titleSummaryConfig")

    @classmethod
    def is_sync_extract_enabled_for_scene(cls, db: Session, sync_scene: str) -> bool:
        """
        判断指定同步场景是否启用AI统一提取。
        从同步配置 JSON 的 aiSyncExtract 中读取场景级开关。
        :param db: 数据库会话
        :param sync_scene: 同步场景，支持 external_sync/remote_pull/bitable_pull
        :return: 是否启用该场景的AI提取
        """
        return TicketSyncAiConfigService.is_sync_extract_enabled_for_scene(db, sync_scene)

    @classmethod
    def extract_version_key_from_text(cls, text: str | None) -> str:
        """
        从文本中提取版本号，使用工单文本专用兜底正则：
        version 前不允许字母/下划线（排除 launcher_version 等带前缀字段），
        版本形态要求 x.y.z 起步（排除 OpenGL parsed version: 4 这类单数字片段）。
        :param text: 待分析文本
        :return: 版本号，未命中返回空字符串
        """
        return extract_version_key_by_patterns(text, None)

    @staticmethod
    def _build_translation_prompt(title: str, content: str) -> str:
        """
        构建工单翻译请求内容。
        :param title: 工单标题
        :param content: 工单原文
        :return: 请求文本
        """
        parts = [f"标题：{title}".strip(), f"原文：\n{content}".strip()]
        return "\n\n".join([part for part in parts if part.strip()])

    @staticmethod
    def _build_title_summary_prompt(content: str) -> str:
        """
        构建工单标题总结请求内容。
        :param content: 工单描述
        :return: 请求文本
        """
        return f"工单描述：\n{content}".strip()

    @classmethod
    def _build_structured_classification_prompt(
        cls,
        *,
        title: str,
        content: str,
        comments: list[str] | None = None,
        current_fields: dict[str, Any],
        stat_options: dict[str, Any],
        image_info_text: str = "",
    ) -> str:
        """
        构建工单结构化分类请求内容。
        :param title: 工单标题。
        :param content: 工单描述。
        :param comments: 工单评论上下文。
        :param current_fields: 当前工单已有字段。
        :param stat_options: 可视化维护的统计枚举。
        :param image_info_text: 工单附件识别文本（空=无识别结果不追加）。
        :return: 用户提示词。
        """
        comment_lines = [str(item or "").strip() for item in comments or [] if str(item or "").strip()]
        comments_text = "\n".join(comment_lines) if comment_lines else "无"
        parts = [
            f"工单标题：{title}".strip(),
            f"工单描述：\n{content}".strip(),
            f"工单评论：\n{comments_text}".strip(),
            "当前字段：\n" + json.dumps(current_fields, ensure_ascii=False, default=str),
        ]
        if str(image_info_text or "").strip():
            parts.append(f"工单附件图片信息（AI识别，供分类参考）：\n{image_info_text.strip()}")
        parts.extend(
            [
                "候选枚举：\n" + json.dumps(stat_options, ensure_ascii=False, default=str),
                "请按系统提示词要求输出严格 JSON 对象。",
            ]
        )
        return "\n\n".join(parts).strip()

    @classmethod
    def _build_sync_extract_prompt(
        cls,
        title: str,
        content: str,
        raw_payload: dict[str, Any] | None = None,
        candidates: tuple[str, ...] | None = None,
        image_info_text: str = "",
    ) -> str:
        """
        构建工单同步统一提取请求内容。
        :param title: 工单标题
        :param content: 工单描述
        :param raw_payload: 原始外部入参
        :param candidates: 旧分类候选清单（可选；None 用默认清单）
        :param image_info_text: 工单附件识别文本（空=无识别结果不追加）
        :return: 请求文本
        """
        categories = "、".join(candidates or cls.TICKET_CATEGORY_CANDIDATES)
        raw_payload_text = (
            json.dumps(raw_payload, ensure_ascii=False, separators=(",", ":"), default=str)
            if isinstance(raw_payload, dict)
            else ""
        )
        parts = [
            f"可选分类：{categories}",
            f"工单标题：{title}".strip(),
            f"工单描述：\n{content}".strip(),
            f"外部原始入参：\n{raw_payload_text}".strip(),
        ]
        if str(image_info_text or "").strip():
            parts.append(f"工单附件图片信息（AI识别，供提取门店/机台/时间等参考）：\n{image_info_text.strip()}")
        parts.append(
            "请先理解工单语义，再完成全部字段提取："
            "title、category、storeName、posNo、scoNo、logDate、versionKey。"
            "其中 storeName 字段的值必须是门店编码或门店编号，"
            "不是优先提取门店名称；posNo 和 scoNo 都表示收银机机台编号，"
            "只有明确具有收银机语义时才能填写。"
            "金额、货币符号和千分位金额不能作为 posNo 或 scoNo；例如“#2 POS, $44,510.00”必须提取 posNo=2。"
            "不要因为信息不在标题中就跳过描述、日志片段、附件图片信息或原始入参中的信息。"
            "无法确认时按系统提示词返回空字符串或 null。"
        )
        return "\n\n".join([part for part in parts if str(part or "").strip()])

    @classmethod
    def get_ticket_category_candidates(cls, config: dict[str, Any] | None = None) -> tuple[str, ...]:
        """
        读取旧分类候选清单：优先取同步配置 statClassification.categories，
        配置缺失或为空时回退类常量默认清单（历史硬编码清单）。
        :param config: 已加载的同步配置（可选；None 时回退默认清单）。
        :return: 候选分类元组。
        """
        stat_config = (config or {}).get("statClassification")
        stat_config = stat_config if isinstance(stat_config, dict) else {}
        categories = stat_config.get("categories")
        if isinstance(categories, list):
            normalized = [str(item or "").strip() for item in categories if str(item or "").strip()]
            if normalized:
                return tuple(normalized)
        return cls.TICKET_CATEGORY_CANDIDATES

    @classmethod
    def is_category_auto_expand_enabled(cls, config: dict[str, Any] | None = None) -> bool:
        """
        读取"AI 返回预设外分类时自动加入候选清单"开关（statClassification.autoExpandCategory，默认否）。
        :param config: 已加载的同步配置（可选）。
        :return: 开关是否开启。
        """
        stat_config = (config or {}).get("statClassification")
        stat_config = stat_config if isinstance(stat_config, dict) else {}
        return bool(stat_config.get("autoExpandCategory"))

    @classmethod
    def _normalize_ticket_category(cls, raw_category: str, candidates: tuple[str, ...] | None = None) -> str:
        """
        将历史分类返回值归一化为标准分类名称。

        2026-11-12 收紧：预设外文本不再原样保留入库（旧兜底 `or raw` 会把 AI 自由发挥的
        分类名写入 category_name，污染统计维度）；识别失败统一返回空字符串，与提示词
        "不确定时留空"口径一致。候选清单从同步配置读取（categories 可视化维护）。
        2026-11-13 删除别名表：归一化收敛为两级匹配（候选精确 → 候选双向包含）；
        AI 返回变体（如"日结算""优惠券"）判为预设外新内容，按 autoExpandCategory
        开关决定入清单采用或留空丢弃，不再经硬编码映射纠正。
        :param raw_category: 模型返回分类文本。
        :param candidates: 候选清单（可选；None 时使用类常量默认清单）。
        :return: 标准分类，无法识别时返回空字符串。
        """
        category_text = str(raw_category or "").strip()
        if not category_text:
            return ""
        effective_candidates = candidates or cls.TICKET_CATEGORY_CANDIDATES
        if category_text in effective_candidates:
            return category_text
        lowered = category_text.lower()
        for candidate in effective_candidates:
            if candidate.lower() in lowered or lowered in candidate.lower():
                return candidate
        return ""

    @staticmethod
    def _normalize_bool_or_none(value: Any) -> bool | None:
        """
        将模型返回的布尔含义归一化为 bool 或 None。
        :param value: 原始值。
        :return: bool 或 None。
        """
        if isinstance(value, bool):
            return value
        text = str(value or "").strip().lower()
        if text in {"true", "1", "yes", "y", "是", "真实问题", "问题"}:
            return True
        if text in {"false", "0", "no", "n", "否", "非问题", "不是问题"}:
            return False
        return None

    @staticmethod
    def _normalize_float(value: Any) -> float | None:
        """
        将模型返回的小数归一化到 0 到 1。
        :param value: 原始值。
        :return: 置信度。
        """
        try:
            number = float(value)
        except Exception:
            return None
        if number > 1:
            number = number / 100
        return max(0.0, min(number, 1.0))

    @staticmethod
    def _find_option_by_value_or_label(options: list[dict[str, Any]], raw_value: Any) -> dict[str, Any] | None:
        """
        按编码或名称查找统计枚举。
        :param options: 枚举行。
        :param raw_value: 模型返回值。
        :return: 命中的枚举行。
        """
        text = str(raw_value or "").strip()
        if not text:
            return None
        lowered = text.lower()
        for option in options:
            value = str(option.get("value") or "").strip()
            label = str(option.get("label") or "").strip()
            if lowered in {value.lower(), label.lower()}:
                return option
        for option in options:
            value = str(option.get("value") or "").strip()
            label = str(option.get("label") or "").strip()
            if lowered and (lowered in value.lower() or lowered in label.lower()):
                return option
        return None

    @classmethod
    def _normalize_structured_classification_result(
        cls,
        raw_payload: dict[str, Any],
        *,
        response_text: str,
        stat_options: dict[str, Any],
        category_candidates: tuple[str, ...] | None = None,
    ) -> dict[str, Any]:
        """
        归一化结构化分类结果。
        :param raw_payload: 模型 JSON。
        :param response_text: 原始模型输出。
        :param stat_options: 统计枚举。
        :param category_candidates: 旧分类候选清单（可选；None 用默认清单）。
        :return: 可直接回填主表的结构化字段。
        """
        payload = raw_payload if isinstance(raw_payload, dict) else {}
        issue_options = (
            stat_options.get("issueTypes") if isinstance(stat_options.get("issueTypes"), list) else []
        )
        root_options = (
            stat_options.get("rootCauseTypes") if isinstance(stat_options.get("rootCauseTypes"), list) else []
        )
        solution_options = (
            stat_options.get("solutionTypes") if isinstance(stat_options.get("solutionTypes"), list) else []
        )
        resolution_options = (
            stat_options.get("resolutions") if isinstance(stat_options.get("resolutions"), list) else []
        )
        problem_pattern_options = (
            stat_options.get("problemPatterns") if isinstance(stat_options.get("problemPatterns"), list) else []
        )

        issue_option = cls._find_option_by_value_or_label(
            issue_options,
            payload.get("issueTypeId") or payload.get("issue_type_id") or payload.get("issueTypeName"),
        )
        root_option = cls._find_option_by_value_or_label(
            root_options,
            payload.get("rootCauseType") or payload.get("root_cause_type"),
        )
        solution_option = cls._find_option_by_value_or_label(
            solution_options,
            payload.get("solutionType") or payload.get("solution_type"),
        )
        resolution_option = cls._find_option_by_value_or_label(
            resolution_options,
            payload.get("resolutionCode") or payload.get("resolution_code") or payload.get("resolutionName"),
        )
        problem_pattern_option = cls._find_option_by_value_or_label(
            problem_pattern_options,
            payload.get("problemPatternCode")
            or payload.get("problem_pattern_code")
            or payload.get("problemPatternName")
            or payload.get("problem_pattern_name"),
        )

        raw_category = str(
            payload.get("categoryName")
            or payload.get("category")
            or payload.get("classification")
            or ""
        ).strip()
        normalized = {
            # 预设外分类不再原样保留（识别失败返回空字符串），自动扩展在调用方处理。
            "categoryName": cls._normalize_ticket_category(raw_category, candidates=category_candidates),
            "isProblem": cls._normalize_bool_or_none(payload.get("isProblem") or payload.get("is_problem")),
            "issueTypeId": str((issue_option or {}).get("value") or payload.get("issueTypeId") or "").strip(),
            "issueTypeName": str((issue_option or {}).get("label") or payload.get("issueTypeName") or "").strip(),
            "moduleName": str(payload.get("moduleName") or payload.get("module") or "").strip(),
            "severity": str(payload.get("severity") or "").strip(),
            "rootCauseType": str((root_option or {}).get("value") or payload.get("rootCauseType") or "").strip(),
            "solutionType": str((solution_option or {}).get("value") or payload.get("solutionType") or "").strip(),
            "resolutionCode": str(
                (resolution_option or {}).get("value") or payload.get("resolutionCode") or ""
            ).strip(),
            "resolutionName": str(
                (resolution_option or {}).get("label") or payload.get("resolutionName") or ""
            ).strip(),
            "problemPatternCode": str(
                (problem_pattern_option or {}).get("value") or payload.get("problemPatternCode") or ""
            ).strip(),
            "problemPatternName": str(
                (problem_pattern_option or {}).get("label") or payload.get("problemPatternName") or ""
            ).strip(),
            "problemPatternConfidence": cls._normalize_float(
                payload.get("problemPatternConfidence") or payload.get("problem_pattern_confidence")
            ),
            "rootCause": str(payload.get("rootCause") or payload.get("root_cause") or "").strip(),
            "solution": str(payload.get("solution") or "").strip(),
            "needRnd": cls._normalize_bool_or_none(payload.get("needRnd") or payload.get("need_rnd")),
            "needMonitor": cls._normalize_bool_or_none(payload.get("needMonitor") or payload.get("need_monitor")),
            "needKb": cls._normalize_bool_or_none(payload.get("needKb") or payload.get("need_kb")),
            "confidence": cls._normalize_float(payload.get("confidence")),
            "reason": str(payload.get("reason") or "").strip(),
            "rawPayload": payload,
            "responseText": response_text,
        }
        if normalized["isProblem"] is None and issue_option and isinstance(issue_option.get("isProblem"), bool):
            normalized["isProblem"] = issue_option.get("isProblem")
        if (
            normalized["isProblem"] is None
            and resolution_option
            and isinstance(resolution_option.get("isProblem"), bool)
        ):
            normalized["isProblem"] = resolution_option.get("isProblem")
        return normalized

    @staticmethod
    def _normalize_pos_or_sco_no(value: Any) -> int | None:
        """
        将模型返回的 POS/SCO 值归一化为整数编号。

        仅对明确的纯数字值或带明确机台语义的文本取值；金额和千分位数字直接拒绝，
        避免把金额的首段数字误当成 POS/SCO。
        :param value: 原始值。
        :return: 纯数字编号，无法确认返回 None。
        """
        if value in (None, "", []):
            return None
        if isinstance(value, bool):
            return None
        if isinstance(value, (int, float)):
            number = int(value)
            return number if number > 0 else None
        text = str(value).strip()
        if not text or re.search(r"(?:[$￥€£]|\d[\d,]*\.\d{2}\b|\d{1,3}(?:,\d{3})+)", text):
            return None
        if text.isdigit():
            number = int(text)
            return number if number > 0 else None
        semantic_match = re.search(
            r"(?:^|[^A-Za-z0-9])(?:POS|SCO|机台|收银机)\s*[-#号编号:]?\s*(\d{1,10})"
            r"|(?:^|[^A-Za-z0-9#])(\d{1,10})\s*(?:POS|SCO|号机台|号收银机)",
            text,
            flags=re.IGNORECASE,
        )
        if not semantic_match:
            return None
        raw_number = next((item for item in semantic_match.groups() if item), "")
        number = int(raw_number)
        return number if number > 0 else None

    @classmethod
    def _extract_explicit_machine_no(cls, text: str, label: str) -> int | None:
        """从带 POS/SCO 机台语义的文本中提取明确编号。"""
        if not text:
            return None
        escaped_label = re.escape(label)
        matched = re.search(
            rf"(?:^|[^A-Za-z0-9]){escaped_label}\s*[-#号编号:]?\s*(\d{{1,10}})"
            rf"|(?:^|[^A-Za-z0-9])#?\s*(\d{{1,10}})\s*{escaped_label}(?:\b|[^A-Za-z0-9])"
            rf"|(?:^|[^A-Za-z0-9])(?:\d{{1,10}})\s*号?{escaped_label}(?:\b|[^A-Za-z0-9])",
            text,
            flags=re.IGNORECASE,
        )
        if not matched:
            return None
        candidates = [item for item in matched.groups() if item]
        if not candidates:
            return None
        number = int(candidates[0])
        return number if number > 0 else None

    @classmethod
    def _extract_all_explicit_machine_nos(cls, text: str, label: str) -> list[int]:
        """提取原文中全部带机台语义的编号候选，按出现顺序去重。

        防误提规则：
        1. 编号数字紧邻冒号或"数字+冒号"（时间 HH:mm 语境）不作为候选，避免
           "[08/09 23:56 POS#2 ]" 中 23:56 的分钟被当成 "56 POS"、"POS 23:56" 的小时
           被当成机台号；
        2. "数字在前 POS 在后" 的两个分支在 POS 后追加负向前瞻，排除 POS 自身还紧跟
           分隔符+数字的情况（那是 "POS 在前数字在后" 分支的领地），避免 finditer 消耗
           掉 POS token 后 "POS#2" 无法再被匹配，导致正确机台号从候选中消失。
        """
        if not text:
            return []
        escaped_label = re.escape(label)
        result: list[int] = []
        for matched in re.finditer(
            rf"(?:^|[^A-Za-z0-9]){escaped_label}\s*[-#号编号:]?\s*(\d{{1,10}})(?!\d*[:：]\d)"
            rf"|(?:^|[^A-Za-z0-9])#?\s*(?<![:：])(\d{{1,10}})\s*{escaped_label}(?:\b|[^A-Za-z0-9])(?![\s]*[-#号编号:]?\s*\d)"
            rf"|(?:^|[^A-Za-z0-9])(?<![:：])(\d{{1,10}})\s*号?{escaped_label}(?:\b|[^A-Za-z0-9])(?![\s]*[-#号编号:]?\s*\d)",
            text,
            flags=re.IGNORECASE,
        ):
            candidates = [item for item in matched.groups() if item]
            if not candidates:
                continue
            number = int(candidates[0])
            if number > 0 and number not in result:
                result.append(number)
        return result

    @classmethod
    def _normalize_sync_extract_machine_numbers(
        cls,
        parsed_payload: dict[str, Any],
        title: str,
        content: str,
        raw_payload: dict[str, Any] | None,
    ) -> tuple[int | None, int | None, list[str]]:
        """
        校验模型机台编号结果与原文机台语义的一致性，返回校验告警。

        归一化策略为模型结果优先、正则仅兜底：模型具备语义判断能力且可随提示词
        进化，只有当模型返回无效值（如金额片段）或未填写时，才用原文正则候选兜
        底；模型返回了有效编号但不在原文候选中时，不再用原文候选覆盖（正则无法
        判断语义，时间/金额/单号都可能被误提取为候选，历史上曾把 "23:56 POS#2"
        的分钟 56 当成唯一候选反向覆盖模型的正确值），统一保留模型结果并输出告警
        供人工复核。原文出现多个机台候选时（常见于"检查过A机、故障在B机"的工单），
        同样不猜测该信任哪一个，以模型结果为准并告警。
        """
        raw_pos_value = (
            parsed_payload.get("posNo")
            or parsed_payload.get("pos_no")
            or parsed_payload.get("pos")
            or parsed_payload.get("posId")
        )
        raw_sco_value = (
            parsed_payload.get("scoNo")
            or parsed_payload.get("sco_no")
            or parsed_payload.get("sco")
            or parsed_payload.get("scoId")
        )
        pos_no = cls._normalize_pos_or_sco_no(raw_pos_value)
        sco_no = cls._normalize_pos_or_sco_no(raw_sco_value)
        source_text = "\n".join(
            item for item in (
                str(title or "").strip(),
                str(content or "").strip(),
                json.dumps(raw_payload, ensure_ascii=False, default=str) if isinstance(raw_payload, dict) else "",
            ) if item
        )
        warnings: list[str] = []
        pos_candidates = cls._extract_all_explicit_machine_nos(source_text, "POS")
        sco_candidates = cls._extract_all_explicit_machine_nos(source_text, "SCO")
        pos_no = cls._reconcile_machine_no_with_source(
            "POS", pos_no, raw_pos_value, pos_candidates, warnings
        )
        sco_no = cls._reconcile_machine_no_with_source(
            "SCO", sco_no, raw_sco_value, sco_candidates, warnings
        )
        if pos_no and sco_no and pos_no == sco_no:
            warnings.append("POS与SCO编号相同，请确认原文机台语义")
        return pos_no, sco_no, warnings

    @classmethod
    def _reconcile_machine_no_with_source(
        cls,
        label: str,
        model_no: int | None,
        raw_value: Any,
        candidates: list[int],
        warnings: list[str],
    ) -> int | None:
        """
        按模型优先、正则兜底策略对齐单个机台编号与原文候选。

        :param label: 机台标签（POS/SCO），用于告警文案。
        :param model_no: 模型返回并归一化后的编号，无效为 None。
        :param raw_value: 模型返回的原始值，用于判断模型是否填写了该字段。
        :param candidates: 原文中全部机台语义编号候选（按出现顺序去重）。
        :param warnings: 告警收集列表。
        :return: 对齐后的最终编号。
        """
        if not candidates:
            return model_no
        if model_no is None:
            # 模型未给出有效编号：原文存在候选时兜底采用原文第一个候选。
            if str(raw_value or "").strip():
                warnings.append(f"模型{label}值{raw_value}无效，已采用原文候选{label}={candidates[0]}")
            else:
                # 模型未填写该字段且原文有明确候选：视为模型遗漏，采用候选并提示。
                warnings.append(f"原文存在明确{label}={candidates[0]}，模型未提取，已采用原文值")
            return candidates[0]
        if model_no in candidates:
            return model_no
        # 模型值有效但不在原文候选中（不论候选数量）：正则候选可能来自时间/金额/单号等
        # 误提取，不具备语义判断能力，不再用候选覆盖模型值；保留模型结果并告警供人工复核。
        warnings.append(
            f"模型{label}={model_no}不在原文机台候选{candidates}中，已保留模型值，请人工复核"
        )
        return model_no

    @classmethod
    def _normalize_log_date_text(cls, value: Any, default_year: int | None = None) -> str:
        """
        将 AI 返回的日期归一化为 YYYY-MM-DD，缺少年份时补当前年份。
        :param value: 原始日期文本或日期对象
        :param default_year: 缺少年份时使用的年份
        :return: 归一化日期文本，无法解析返回空字符串
        """
        if value in (None, "", []):
            return ""
        if isinstance(value, datetime):
            return value.strftime("%Y-%m-%d")
        if isinstance(value, date):
            return value.strftime("%Y-%m-%d")
        default_year = int(default_year or datetime.now().year)
        text = str(value).strip()
        if not text:
            return ""

        normalized_text = (
            text.replace("年", "-")
            .replace("月", "-")
            .replace("日", "")
            .replace(".", "-")
            .replace("/", "-")
        )
        year_match = re.search(r"(\d{4})-(\d{1,2})-(\d{1,2})", normalized_text)
        if year_match:
            try:
                parsed = datetime(
                    int(year_match.group(1)),
                    int(year_match.group(2)),
                    int(year_match.group(3)),
                )
                return parsed.strftime("%Y-%m-%d")
            except Exception:
                return ""

        month_day_match = re.search(r"(\d{1,2})-(\d{1,2})", normalized_text)
        if month_day_match:
            try:
                parsed = datetime(
                    default_year,
                    int(month_day_match.group(1)),
                    int(month_day_match.group(2)),
                )
                return parsed.strftime("%Y-%m-%d")
            except Exception:
                return ""
        return ""

    @classmethod
    def _resolve_task_settings(cls, db: Session, section_name: str) -> tuple[str, str, str, int]:
        """
        解析轻量 AI 任务使用的 Provider、模型、提示词编码和调用超时秒数。
        :param db: 数据库会话
        :param section_name: 工单同步配置中的任务配置段名称
        :return: (provider_code, model_name, prompt_code, timeout_sec)
        """
        return TicketSyncAiConfigService.resolve_task_settings(db, section_name)

    @classmethod
    def _resolve_classification_task_settings(cls, db: Session) -> tuple[str, str, str, int]:
        """
        解析工单分类统计使用的 Provider、模型、提示词编码和调用超时秒数。
        :param db: 数据库会话。
        :return: (provider_code, model_name, prompt_code, timeout_sec)。
        """
        provider_code, model_name, prompt_code, timeout_sec = cls._resolve_task_settings(db, "aiClassification")
        if not prompt_code or prompt_code == "ticket_category_classify_default":
            prompt_code = "ticket_stat_classify_default"
        return provider_code, model_name, prompt_code, timeout_sec

    @staticmethod
    def _json_safe_value(value: Any) -> Any:
        """
        将任意值归一化为可写入 JSON 的内容。
        :param value: 原始值
        :return: JSON 安全值
        """
        if isinstance(value, dict):
            return {key: TicketLightAiService._json_safe_value(item) for key, item in value.items()}
        if isinstance(value, list):
            return [TicketLightAiService._json_safe_value(item) for item in value]
        if isinstance(value, tuple):
            return [TicketLightAiService._json_safe_value(item) for item in value]
        if hasattr(value, "model_dump"):
            try:
                return TicketLightAiService._json_safe_value(value.model_dump(by_alias=False, exclude_none=False))
            except Exception:
                return str(value)
        if isinstance(value, (str, int, float, bool)) or value is None:
            return value
        return str(value)

    @classmethod
    def _build_knowledge_context(cls, ticket, timeline: dict[str, Any]) -> str:
        """
        构建工单知识提炼上下文。
        :param ticket: 工单数据库对象
        :param timeline: 工单时间线数据
        :return: 上下文文本
        """
        rca = timeline.get("rca")
        messages = timeline.get("messages") or []
        events = timeline.get("events") or []
        ai_payload = ticket.ai_analysis if isinstance(ticket.ai_analysis, dict) else {}
        # 口径约定（2026-10-03 起）：description 即原文
        description = str(getattr(ticket, "description", "") or "").strip()
        current_root_cause = (
            getattr(ticket, "root_cause", None)
            or getattr(rca, "root_cause_detail", None)
            or ai_payload.get("root_cause")
            or "-"
        )
        current_solution = (
            getattr(ticket, "solution", None)
            or getattr(rca, "fix_solution", None)
            or ai_payload.get("fix_suggestion")
            or "-"
        )
        verify_method = getattr(rca, "verify_method", None) or "-"
        prevention_solution = getattr(rca, "prevention_solution", None) or "-"
        investigation_lines = [
            f"- {item.create_time:%Y-%m-%d %H:%M:%S} {item.event_type}: {item.content or ''}"
            for item in events[-20:]
        ]
        message_lines = [
            f"- {item.create_time:%Y-%m-%d %H:%M:%S} [{item.role}/{item.message_type}] {item.content}"
            for item in messages[-20:]
        ]
        sections = [
            f"工单编号：{getattr(ticket, 'ticket_no', '') or ''}",
            f"工单标题：{getattr(ticket, 'title', '') or ''}",
            f"版本号：{getattr(ticket, 'version_key', '') or ''}",
            f"项目：{getattr(ticket, 'project_name', '') or ''}",
            f"模块：{getattr(ticket, 'module_name', '') or ''}",
            f"分类：{getattr(ticket, 'category_name', '') or ''}",
            f"原始描述：\n{description or '-'}",
            f"当前根因：\n{current_root_cause}",
            f"当前解决方案：\n{current_solution}",
            f"验证与预防：\n{verify_method}\n{prevention_solution}",
            f"AI分析摘要：\n{ai_payload.get('analysis_summary') or '-'}",
            f"排查过程：\n{cls._join_text_lines(investigation_lines, empty='-')}",
            f"协同消息：\n{cls._join_text_lines(message_lines, empty='-')}",
        ]
        return "\n\n".join(section for section in sections if str(section or "").strip())

    @staticmethod
    def _normalize_tags(tags: Any) -> list[str]:
        """
        将 AI 返回的标签归一化为字符串数组。
        :param tags: 原始标签值
        :return: 标签数组
        """
        if isinstance(tags, str):
            tags = re.split(r"[，,;；\s]+", tags)
        if not isinstance(tags, list):
            return []
        normalized: list[str] = []
        for item in tags:
            tag = str(item or "").strip()
            if tag and tag not in normalized:
                normalized.append(tag)
        return normalized

    @staticmethod
    def _join_text_lines(lines: list[str], *, empty: str = "-") -> str:
        """
        合并多行文本。
        :param lines: 文本列表
        :param empty: 为空时的占位文本
        :return: 合并后的文本
        """
        filtered_lines = [str(item or "").strip() for item in lines if str(item or "").strip()]
        if not filtered_lines:
            return empty
        return "\n".join(filtered_lines)

    @classmethod
    def extract_json_object(cls, response_text: str) -> dict[str, Any]:
        """
        从模型输出中提取 JSON 对象。
        :param response_text: 模型原始输出
        :return: 解析后的字典
        """
        raw_text = str(response_text or "").strip()
        if not raw_text:
            return {}
        match = cls.JSON_BLOCK_PATTERN.search(raw_text)
        if match:
            raw_text = match.group(1).strip()
        first_brace = raw_text.find("{")
        last_brace = raw_text.rfind("}")
        if first_brace >= 0 and last_brace >= first_brace:
            raw_text = raw_text[first_brace : last_brace + 1]
        try:
            parsed = json.loads(raw_text)
        except Exception:
            return {}
        if not isinstance(parsed, dict):
            return {}
        return parsed

    @staticmethod
    def _normalize_knowledge_case_data(raw_data: Any) -> dict[str, Any]:
        """
        归一化知识提炼结果。
        :param raw_data: 模型返回结果
        :return: 归一化后的字典
        """
        data = raw_data if isinstance(raw_data, dict) else {}
        if not data and isinstance(raw_data, list) and raw_data:
            first_item = raw_data[0] if isinstance(raw_data[0], dict) else {}
            data = first_item
        candidate = data.get("data") if isinstance(data.get("data"), dict) else data
        normalized = {
            "symptom": str(candidate.get("symptom") or candidate.get("analysis_summary") or "").strip(),
            "root_cause": str(candidate.get("root_cause") or "").strip(),
            "solution": str(candidate.get("solution") or candidate.get("fix_solution") or "").strip(),
            "prevention": str(candidate.get("prevention") or candidate.get("prevention_solution") or "").strip(),
            "summary": str(candidate.get("summary") or "").strip(),
            "title_suffix": str(candidate.get("title_suffix") or "").strip(),
            "tags": TicketLightAiService._normalize_tags(candidate.get("tags")),
        }
        return {key: value for key, value in normalized.items() if value not in (None, "", [])}

    @classmethod
    def _build_execution_payload(
        cls,
        *,
        task_type: str,
        task_name: str,
        source_type: str | None = None,
        source_id: int | None = None,
        source_ref: str | None = None,
        provider_code: str | None = None,
        prompt_code: str | None = None,
        model_name: str | None = None,
        base_url: str | None = None,
        request_payload: Any = None,
        response_payload: Any = None,
        response_text: str | None = None,
        token_usage: dict[str, Any] | None = None,
        status: str = "pending",
        error_message: str | None = None,
        error_code: str | None = None,
        created_by_name: str | None = None,
    ) -> dict[str, Any]:
        """
        构建审计记录载荷。
        :param task_type: 任务类型编码
        :param task_name: 任务名称
        :param source_type: 来源类型
        :param source_id: 来源ID
        :param source_ref: 来源引用
        :param provider_code: Provider编码
        :param prompt_code: 提示词编码
        :param model_name: 模型名称
        :param base_url: 调用地址
        :param request_payload: 请求载荷
        :param response_payload: 响应载荷
        :param response_text: 原始响应文本
        :param token_usage: Token用量
        :param status: 执行状态
        :param error_message: 错误信息
        :param error_code: 结构化错误码（如 AI_TIMEOUT），仅失败态写入
        :param created_by_name: 创建人名称
        :return: 审计记录数据
        """
        return {
            "task_type": task_type,
            "task_name": task_name,
            "source_type": source_type,
            "source_id": source_id,
            "source_ref": source_ref,
            "provider_code": provider_code,
            "prompt_code": prompt_code,
            "model_name": model_name,
            "base_url": base_url,
            "status": status,
            "request_payload": cls._json_safe_value(request_payload) if request_payload is not None else None,
            "response_payload": cls._json_safe_value(response_payload) if response_payload is not None else None,
            "response_text": response_text,
            "token_usage": cls._json_safe_value(token_usage) if token_usage is not None else None,
            "error_message": error_message,
            # 错误码仅在失败态写入，成功/跳过态显式置空防止残留旧值
            "error_code": error_code if status == "failed" else None,
            "created_by_name": created_by_name or "system",
        }

    @classmethod
    def _resolve_error_code(cls, exc: Exception) -> str | None:
        """
        按异常类型判定结构化错误码。

        判定顺序：超时类 → AI_TIMEOUT；HTTP 状态错误 → AI_HTTP_FAILED；
        JSON 解析类 → AI_RESULT_UNPARSEABLE；其余 → AI_UNKNOWN_ERROR 兜底。
        此前仅识别超时，其余异常 error_code 落空（prod 近30天 stat_classify
        722 条、sync_extract 299 条失败记录 error_code 为 null），排查不便。

        :param exc: 捕获到的异常
        :return: 结构化错误码或 None（仅当 exc 为 None 之类非法入参）
        """
        if exc is None:
            return None
        current: BaseException | None = exc
        # 逐层解包异常链（raise from / implicit context），任一层命中即按对应类别判定
        while current is not None:
            type_name = type(current).__name__
            if type_name in cls.TIMEOUT_EXCEPTION_NAMES:
                return cls.ERROR_CODE_TIMEOUT
            if type_name in cls.HTTP_STATUS_EXCEPTION_NAMES:
                return cls.ERROR_CODE_HTTP_FAILED
            if type_name in ("JSONDecodeError", "ValueError") and "json" in type_name.lower():
                return cls.ERROR_CODE_UNPARSEABLE
            current = current.__cause__ or current.__context__
        # 兜底：未知异常统一标记，避免审计 error_code 空值
        return cls.ERROR_CODE_UNKNOWN

    @classmethod
    def generate_ticket_knowledge_case(
        cls,
        db: Session,
        *,
        ticket,
        timeline: dict[str, Any],
        current_user_name: str | None = None,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """
        基于工单上下文生成知识库案例结构化内容。
        :param db: 数据库会话
        :param ticket: 工单数据库对象
        :param timeline: 工单时间线数据
        :param current_user_name: 当前用户名称
        :return: (结构化结果, 元信息)
        """
        if not TicketSyncAiConfigService.is_enabled(db, "knowledgeConfig"):
            logger.info(
                f"工单知识提炼AI跳过: 总开关关闭, ticket_no={getattr(ticket, 'ticket_no', '') or '-'}"
            )
            return {}, {"provider_code": "", "prompt_code": "", "skipped": True}
        provider_code, model_name, prompt_code, timeout_sec = cls._resolve_task_settings(db, "knowledgeConfig")
        context_text = cls._build_knowledge_context(ticket, timeline)
        # 口径约定（2026-10-03 起）：description 即原文，不再读 extra_data.origin_description
        request_payload = {
            "ticketNo": getattr(ticket, "ticket_no", None),
            "title": getattr(ticket, "title", None),
            "versionKey": getattr(ticket, "version_key", None),
            "contextText": context_text,
            "originDescription": str(getattr(ticket, "description", "") or "").strip(),
        }
        if not provider_code or not prompt_code:
            execution_id = cls._write_execution_record(
                execution_data=cls._build_execution_payload(
                    task_type="ticket_knowledge_extract",
                    task_name="工单知识库提炼",
                    source_type="ticket",
                    source_id=getattr(ticket, "ticket_id", None),
                    source_ref=getattr(ticket, "ticket_no", None),
                    status="skipped",
                    error_message="未配置知识提炼Provider或提示词",
                    request_payload=request_payload,
                    created_by_name=current_user_name,
                ),
            )
            cls._finish_execution_record(
                db,
                execution_id,
                status="skipped",
                error_message="未配置知识提炼Provider或提示词",
            )
            return {}, {"provider_code": provider_code, "prompt_code": prompt_code, "status": "skipped"}

        provider = AiProviderDao.get_ai_provider_by_code(db, provider_code)
        if not provider or not bool(getattr(provider, "enabled", True)):
            execution_id = cls._write_execution_record(
                execution_data=cls._build_execution_payload(
                    task_type="ticket_knowledge_extract",
                    task_name="工单知识库提炼",
                    source_type="ticket",
                    source_id=getattr(ticket, "ticket_id", None),
                    source_ref=getattr(ticket, "ticket_no", None),
                    provider_code=provider_code,
                    prompt_code=prompt_code,
                    status="skipped",
                    error_message="Provider不存在或已停用",
                    request_payload=request_payload,
                    created_by_name=current_user_name,
                ),
            )
            cls._finish_execution_record(db, execution_id, status="skipped", error_message="Provider不存在或已停用")
            return {}, {"provider_code": provider_code, "prompt_code": prompt_code, "status": "skipped"}

        prompt_templates = AiPromptTemplateService.get_prompt_template_texts_by_codes(db, [prompt_code])
        if not prompt_templates:
            execution_id = cls._write_execution_record(
                execution_data=cls._build_execution_payload(
                    task_type="ticket_knowledge_extract",
                    task_name="工单知识库提炼",
                    source_type="ticket",
                    source_id=getattr(ticket, "ticket_id", None),
                    source_ref=getattr(ticket, "ticket_no", None),
                    provider_code=provider_code,
                    prompt_code=prompt_code,
                    model_name=str(getattr(provider, "default_model", "") or "").strip() or None,
                    base_url=str(getattr(provider, "base_url", "") or "").strip() or None,
                    status="skipped",
                    error_message="未找到提示词模板",
                    request_payload=request_payload,
                    created_by_name=current_user_name,
                ),
            )
            cls._finish_execution_record(db, execution_id, status="skipped", error_message="未找到提示词模板")
            return {}, {"provider_code": provider_code, "prompt_code": prompt_code, "status": "skipped"}

        prompt_template = prompt_templates[0]
        system_prompt = AiPromptTemplateService.render_prompt_text(
            prompt_template["promptContent"],
            {"content": context_text},
        )
        user_prompt = "请严格只输出JSON对象，不要输出Markdown、代码块或额外解释。"
        execution_id = cls._write_execution_record(
            execution_data=cls._build_execution_payload(
                task_type="ticket_knowledge_extract",
                task_name="工单知识库提炼",
                source_type="ticket",
                source_id=getattr(ticket, "ticket_id", None),
                source_ref=getattr(ticket, "ticket_no", None),
                provider_code=provider_code,
                prompt_code=prompt_code,
                model_name=str(getattr(provider, "default_model", "") or "").strip() or None,
                base_url=str(getattr(provider, "base_url", "") or "").strip() or None,
                request_payload={**request_payload, "systemPrompt": system_prompt, "userPrompt": user_prompt},
                status="running",
                created_by_name=current_user_name,
            ),
        )
        try:
            raw_text, token_usage = cls._call_model_api(
                provider=provider,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=0.2,
                timeout_sec=timeout_sec,
                model_name=model_name if model_name else None,
            )
            parsed_data = cls._normalize_knowledge_case_data(cls.extract_json_object(raw_text))
            cls._finish_execution_record(
                db,
                execution_id,
                status="success",
                response_text=raw_text,
                response_payload={"rawText": raw_text, "parsed": parsed_data},
                token_usage=token_usage,
            )
            return parsed_data, {
                "provider_code": provider_code,
                "prompt_code": prompt_code,
                "status": "success",
                "raw_text": raw_text,
                "parsed": parsed_data,
                "token_usage": token_usage,
            }
        except Exception as exc:
            logger.warning(f"工单知识库提炼失败，已回退规则提炼: {exc}")
            cls._finish_execution_record(
                db, execution_id, status="failed", error_message=str(exc), error_code=cls._resolve_error_code(exc)
            )
            return {}, {
                "provider_code": provider_code,
                "prompt_code": prompt_code,
                "status": "failed",
                "error": str(exc),
            }

    @classmethod
    def _write_execution_record(
        cls,
        *,
        execution_data: dict[str, Any],
    ) -> int | None:
        """
        新增轻量 AI 审计记录。
        :param db: 数据库会话
        :param execution_data: 审计数据
        :return: 审计ID，失败返回None
        """
        with SessionLocal() as audit_db:
            result = AiTaskExecutionService.add_ai_task_execution_services(audit_db, execution_data)
            if not result.is_success or not result.result:
                return None
            return getattr(result.result, "execution_id", None)

    @classmethod
    def _finish_execution_record(
        cls,
        db: Session,
        execution_id: int | None,
        *,
        status: str,
        response_payload: Any = None,
        response_text: str | None = None,
        token_usage: dict[str, Any] | None = None,
        error_message: str | None = None,
        error_code: str | None = None,
    ) -> None:
        """
        更新轻量 AI 审计记录。
        :param db: 数据库会话
        :param execution_id: 审计ID
        :param status: 执行状态
        :param response_payload: 响应载荷
        :param response_text: 原始响应文本
        :param token_usage: Token用量
        :param error_message: 错误信息
        :param error_code: 结构化错误码（如 AI_TIMEOUT）
        :return: 无
        """
        if not execution_id:
            return
        try:
            with SessionLocal() as audit_db:
                AiTaskExecutionService.update_ai_task_execution_services(
                    audit_db,
                    execution_id,
                    {
                        "status": status,
                        "response_payload": (
                            cls._json_safe_value(response_payload) if response_payload is not None else None
                        ),
                        "response_text": response_text,
                        "token_usage": cls._json_safe_value(token_usage) if token_usage is not None else None,
                        "error_message": error_message,
                        "error_code": error_code,
                    },
                )
        except Exception as exc:
            logger.warning(f"轻量AI审计记录[{execution_id}]更新失败: {exc}")

    @classmethod
    def _call_model_api(
        cls,
        *,
        provider,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        timeout_sec: int | None = None,
        model_name: str | None = None,
    ) -> tuple[str, dict[str, Any] | None]:
        """
        调用具备工单轻量AI能力的Provider文本生成接口，并透出 Token 用量。
        :param provider: Provider数据库对象
        :param system_prompt: 系统提示词
        :param user_prompt: 用户提示词
        :param temperature: 温度参数
        :param timeout_sec: 超时时间
        :param model_name: 可选覆盖模型名称，为空时使用Provider默认模型
        :return: (模型回复文本, Token用量字典)，上游未返回用量时用量为 None
        """
        AiProviderCapabilityService.require_provider_eligibility(
            provider,
            usage="ticket_light_text",
            executor="direct_http",
        )
        generation_result = AiProviderProtocolService.generate_text_with_usage(
            provider=provider,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            timeout_sec=timeout_sec or cls.DEFAULT_TIMEOUT_SEC,
            model_name=model_name,
        )
        content = generation_result.text
        logger.debug(f"调用AI返回结果：{content}")
        if not str(content or "").strip():
            raise ValueError("AI接口未返回可解析的内容")
        return str(content).strip(), generation_result.token_usage

    @classmethod
    def extract_ticket_sync_fields(
        cls,
        db: Session,
        *,
        title: str,
        description: str,
        raw_payload: dict[str, Any] | None = None,
        source_type: str = "ticket",
        source_id: int | None = None,
        source_ref: str | None = None,
        current_user_name: str | None = None,
        sync_scene: str | None = None,
        cached_extract_state: dict[str, Any] | None = None,
        source_fields: dict[str, Any] | None = None,
        mapping_snapshot: dict[str, Any] | None = None,
        image_info_text: str = "",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """
        统一提取工单同步所需信息（标题、分类、POS/SCO、日志日期）。
        :param db: 数据库会话
        :param title: 工单标题
        :param description: 工单描述
        :param raw_payload: 外部原始载荷
        :param source_type: 来源类型
        :param source_id: 来源ID
        :param source_ref: 来源引用
        :param current_user_name: 当前用户名称
        :param sync_scene: 同步场景（external_sync/remote_pull/bitable_pull），用于场景级开关判断
        :param cached_extract_state: 工单中已保存的统一提取状态，用于同源缓存复用
        :param mapping_snapshot: 外部字段映射快照（extra_data.external_field_mapping），
            作为提取指纹的优先口径；缺失时回退 rawPayload 过滤口径
        :param image_info_text: 工单附件识别文本（调用方预先识别并传入；
            纳入 source_hash 口径，识别文本变化自然触发重提取）
        :return: (提取结果, 元信息)
        """
        title_text = str(title or "").strip()
        content = str(description or "").strip()
        # 旧分类候选清单从同步配置读取（statClassification.categories 可视化维护）；
        # 配置服务与本模块存在循环导入，按项目惯例函数内延迟导入。
        from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService

        sync_config = TicketSyncConfigService.load_sync_config_sync(db)
        category_candidates = cls.get_ticket_category_candidates(sync_config)
        request_payload = {
            "title": title_text,
            "description": content,
            "rawPayload": raw_payload if isinstance(raw_payload, dict) else {},
            "categories": list(category_candidates),
        }
        empty_result = {
            "title": "",
            "categoryName": "",
            "store": "",
            "posNo": None,
            "scoNo": None,
            "logDate": "",
            "versionKey": "",
        }
        if not title_text and not content and not isinstance(raw_payload, dict):
            return empty_result, {"provider_code": "", "prompt_code": "", "skipped": True}
        # 参数提取只由工单同步配置中的场景开关控制。
        if sync_scene and not cls.is_sync_extract_enabled_for_scene(db, sync_scene):
            logger.info(f"AI同步提取已跳过：场景 {sync_scene} 未启用")
            return empty_result, {"provider_code": "", "prompt_code": "", "skipped": True}

        ai_sync_extract = TicketSyncAiConfigService.load_section(db, "aiSyncExtract")
        provider_code = str(ai_sync_extract.get("providerCode") or "").strip()
        model_name = str(ai_sync_extract.get("modelName") or "").strip()
        prompt_code = str(ai_sync_extract.get("promptCode") or "").strip()
        # 调用超时秒数：从统一提取配置段读取，非法值回退全局默认
        timeout_sec = TicketSyncAiConfigService.normalize_timeout_sec(ai_sync_extract.get("timeoutSec"))
        if not provider_code:
            execution_id = cls._write_execution_record(
                execution_data=cls._build_execution_payload(
                    task_type="ticket_sync_extract",
                    task_name="工单同步统一提取",
                    source_type=source_type,
                    source_id=source_id,
                    source_ref=source_ref,
                    status="skipped",
                    error_message="未配置日志参数提取Provider或提示词",
                    request_payload=request_payload,
                    created_by_name=current_user_name,
                ),
            )
            cls._finish_execution_record(
                db,
                execution_id,
                status="skipped",
                error_message="未配置日志参数提取Provider或提示词",
            )
            return empty_result, {"provider_code": provider_code, "prompt_code": prompt_code, "skipped": True}

        provider = AiProviderDao.get_ai_provider_by_code(db, provider_code)
        if not provider or not bool(getattr(provider, "enabled", True)):
            execution_id = cls._write_execution_record(
                execution_data=cls._build_execution_payload(
                    task_type="ticket_sync_extract",
                    task_name="工单同步统一提取",
                    source_type=source_type,
                    source_id=source_id,
                    source_ref=source_ref,
                    provider_code=provider_code,
                    prompt_code=prompt_code,
                    status="skipped",
                    error_message="Provider不存在或已停用",
                    request_payload=request_payload,
                    created_by_name=current_user_name,
                ),
            )
            cls._finish_execution_record(db, execution_id, status="skipped", error_message="Provider不存在或已停用")
            return empty_result, {"provider_code": provider_code, "prompt_code": prompt_code, "skipped": True}

        prompt_templates = AiPromptTemplateService.get_prompt_template_texts_by_codes(db, [prompt_code])
        if not prompt_templates:
            execution_id = cls._write_execution_record(
                execution_data=cls._build_execution_payload(
                    task_type="ticket_sync_extract",
                    task_name="工单同步统一提取",
                    source_type=source_type,
                    source_id=source_id,
                    source_ref=source_ref,
                    provider_code=provider_code,
                    prompt_code=prompt_code,
                    model_name=str(getattr(provider, "default_model", "") or "").strip() or None,
                    base_url=str(getattr(provider, "base_url", "") or "").strip() or None,
                    status="skipped",
                    error_message="未找到提示词模板",
                    request_payload=request_payload,
                    created_by_name=current_user_name,
                ),
            )
            cls._finish_execution_record(db, execution_id, status="skipped", error_message="未找到提示词模板")
            return empty_result, {"provider_code": provider_code, "prompt_code": prompt_code, "skipped": True}

        prompt_template = prompt_templates[0]
        extract_fields = set(ai_sync_extract.get("extractFields") or [])
        # 附件识别文本纳入源哈希：无识别文本时传空串不改变哈希口径（存量工单不受影响）
        effective_image_text = str(image_info_text or "").strip()
        source_snapshot, source_hash = TicketSyncExtractStateService.build_source_hash(
            title=title_text,
            description=content,
            raw_payload=raw_payload,
            source_fields=source_fields,
            mapping_snapshot=mapping_snapshot,
            image_info_text=effective_image_text,
        )
        effective_model_name = model_name or str(getattr(provider, "default_model", "") or "").strip()
        prompt_hash = TicketSyncExtractStateService.build_prompt_hash(
            prompt_code=prompt_code,
            prompt_content=str(prompt_template.get("promptContent") or ""),
            extract_fields=extract_fields,
            categories=category_candidates,
            provider_code=provider_code,
            model_name=effective_model_name,
        )
        cached_result = TicketSyncExtractStateService.get_cache_hit(
            cached_extract_state,
            source_hash=source_hash,
            prompt_hash=prompt_hash,
        )
        if cached_result is not None:
            logger.info(
                f"工单同步统一提取命中缓存：source_ref={source_ref}, sourceHash={source_hash}, promptHash={prompt_hash}"
            )
            return dict(cached_result), {
                "provider_code": provider_code,
                "prompt_code": prompt_code,
                "model_name": effective_model_name,
                "sourceHash": source_hash,
                "promptHash": prompt_hash,
                "success": True,
                "cacheHit": True,
                "skipped": True,
            }
        filtered_raw_payload = source_snapshot.get("rawPayload")
        system_prompt = AiPromptTemplateService.render_prompt_text(
            prompt_template["promptContent"],
            {
                "title": title_text,
                "content": content,
                "description": content,
                "raw_payload": json.dumps(filtered_raw_payload, ensure_ascii=False, default=str),
                "categories": "、".join(category_candidates),
            },
        )
        user_prompt = cls._build_sync_extract_prompt(
            title_text, content, filtered_raw_payload, category_candidates, image_info_text=effective_image_text
        )
        execution_id = cls._write_execution_record(
            execution_data=cls._build_execution_payload(
                task_type="ticket_sync_extract",
                task_name="工单同步统一提取",
                source_type=source_type,
                source_id=source_id,
                source_ref=source_ref,
                provider_code=provider_code,
                prompt_code=prompt_code,
                model_name=str(getattr(provider, "default_model", "") or "").strip() or None,
                base_url=str(getattr(provider, "base_url", "") or "").strip() or None,
                request_payload={
                    **request_payload,
                    "system_prompt": system_prompt,
                    "user_prompt": user_prompt,
                },
                status="running",
                created_by_name=current_user_name,
            ),
        )
        try:
            response_text, token_usage = cls._call_model_api(
                provider=provider,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                timeout_sec=timeout_sec,
                model_name=model_name if model_name else None,
            )
            parsed_payload = cls.extract_json_object(response_text)
            title_candidate = str(
                parsed_payload.get("title")
                or parsed_payload.get("summaryTitle")
                or parsed_payload.get("ticketTitle")
                or ""
            ).strip()
            category_candidate = str(
                parsed_payload.get("category")
                or parsed_payload.get("categoryName")
                or parsed_payload.get("classification")
                or ""
            ).strip()
            pos_no, sco_no, machine_number_warnings = cls._normalize_sync_extract_machine_numbers(
                parsed_payload,
                title_text,
                content,
                raw_payload,
            )
            log_date = cls._normalize_log_date_text(
                parsed_payload.get("logDate")
                or parsed_payload.get("log_date")
                or parsed_payload.get("date")
                or parsed_payload.get("modifyTime")
                or parsed_payload.get("modify_time")
            )
            normalized_category = cls._normalize_ticket_category(category_candidate, candidates=category_candidates)
            # 从 AI 响应中提取门店和版本号
            store_name = str(
                parsed_payload.get("storeName")
                or parsed_payload.get("store")
                or parsed_payload.get("store_name")
                or ""
            ).strip()
            version_key = str(
                parsed_payload.get("versionKey")
                or parsed_payload.get("version_key")
                or parsed_payload.get("version")
                or ""
            ).strip()
            # 根据 extractFields 配置过滤提取的字段
            extract_fields = set(ai_sync_extract.get("extractFields") or [])
            extracted = {}
            # title 和 categoryName 始终提取（用于工单标题和分类）
            extracted["title"] = title_candidate
            extracted["categoryName"] = normalized_category
            # 以下字段根据配置决定是否提取
            if "storeName" in extract_fields and store_name:
                extracted["store"] = store_name
            if "posNo" in extract_fields:
                extracted["posNo"] = pos_no
            if "scoNo" in extract_fields:
                extracted["scoNo"] = sco_no
            if "logDate" in extract_fields:
                extracted["logDate"] = log_date
            if "versionKey" in extract_fields and version_key:
                extracted["versionKey"] = version_key
            if machine_number_warnings:
                logger.warning(
                    f"工单同步AI提取机台编号校验: source_ref={source_ref}, "
                    f"warnings={machine_number_warnings}"
                )
            cls._finish_execution_record(
                db,
                execution_id,
                status="success",
                response_text=response_text,
                response_payload={
                    "rawText": response_text,
                    "parsed": parsed_payload,
                    "normalized": extracted,
                    "machineNumberWarnings": machine_number_warnings,
                },
                token_usage=token_usage,
            )
            return extracted, {
                "provider_code": provider_code,
                "prompt_code": prompt_code,
                "model_name": effective_model_name,
                "raw_payload": parsed_payload,
                "raw_text": response_text,
                "result": extracted,
                "sourceHash": source_hash,
                "promptHash": prompt_hash,
                "success": True,
                "cacheHit": False,
                "token_usage": token_usage,
            }
        except Exception as exc:
            cls._finish_execution_record(
                db, execution_id, status="failed", error_message=str(exc), error_code=cls._resolve_error_code(exc)
            )
            logger.warning(f"工单同步统一提取失败: {exc}")
            return empty_result, {
                "provider_code": provider_code,
                "prompt_code": prompt_code,
                "model_name": effective_model_name,
                "sourceHash": source_hash,
                "promptHash": prompt_hash,
                "success": False,
                "error": str(exc),
            }

    @classmethod
    def summarize_ticket_title(
        cls,
        db: Session,
        *,
        description: str,
        source_type: str = "ticket",
        source_id: int | None = None,
        source_ref: str | None = None,
        current_user_name: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """
        根据工单描述生成标题。
        :param db: 数据库会话
        :param description: 工单描述
        :param source_type: 来源类型
        :param source_id: 来源ID
        :param source_ref: 来源引用
        :param current_user_name: 当前用户名称
        :return: (标题, 元信息)
        """
        content = str(description or "").strip()
        if not content:
            return "", {"provider_code": "", "prompt_code": "", "summary_title": "", "skipped": True}
        if not cls.is_title_summary_enabled(db):
            logger.info(
                f"工单标题总结跳过: 总开关关闭, source_type={source_type}, "
                f"source_id={source_id}, source_ref={source_ref}"
            )
            return "", {"provider_code": "", "prompt_code": "", "summary_title": "", "skipped": True}

        provider_code, model_name, prompt_code, timeout_sec = cls._resolve_task_settings(db, "titleSummaryConfig")
        if not provider_code or not prompt_code:
            execution_id = cls._write_execution_record(
                execution_data=cls._build_execution_payload(
                    task_type="ticket_title_summary",
                    task_name="工单标题总结",
                    source_type=source_type,
                    source_id=source_id,
                    source_ref=source_ref,
                    status="skipped",
                    error_message="未配置标题总结Provider或提示词",
                    request_payload={"description": content},
                    created_by_name=current_user_name,
                ),
            )
            cls._finish_execution_record(
                db,
                execution_id,
                status="skipped",
                error_message="未配置标题总结Provider或提示词",
            )
            return "", {
                "provider_code": provider_code,
                "prompt_code": prompt_code,
                "summary_title": "",
                "skipped": True,
            }

        provider = AiProviderDao.get_ai_provider_by_code(db, provider_code)
        if not provider or not bool(getattr(provider, "enabled", True)):
            execution_id = cls._write_execution_record(
                execution_data=cls._build_execution_payload(
                    task_type="ticket_title_summary",
                    task_name="工单标题总结",
                    source_type=source_type,
                    source_id=source_id,
                    source_ref=source_ref,
                    provider_code=provider_code,
                    prompt_code=prompt_code,
                    status="skipped",
                    error_message="Provider不存在或已停用",
                    request_payload={"description": content},
                    created_by_name=current_user_name,
                ),
            )
            cls._finish_execution_record(
                db,
                execution_id,
                status="skipped",
                error_message="Provider不存在或已停用",
            )
            return "", {
                "provider_code": provider_code,
                "prompt_code": prompt_code,
                "summary_title": "",
                "skipped": True,
            }

        prompt_templates = AiPromptTemplateService.get_prompt_template_texts_by_codes(db, [prompt_code])
        if not prompt_templates:
            execution_id = cls._write_execution_record(
                execution_data=cls._build_execution_payload(
                    task_type="ticket_title_summary",
                    task_name="工单标题总结",
                    source_type=source_type,
                    source_id=source_id,
                    source_ref=source_ref,
                    provider_code=provider_code,
                    prompt_code=prompt_code,
                    model_name=str(getattr(provider, "default_model", "") or "").strip() or None,
                    base_url=str(getattr(provider, "base_url", "") or "").strip() or None,
                    status="skipped",
                    error_message="未找到提示词模板",
                    request_payload={"description": content},
                    created_by_name=current_user_name,
                ),
            )
            cls._finish_execution_record(
                db,
                execution_id,
                status="skipped",
                error_message="未找到提示词模板",
            )
            return "", {
                "provider_code": provider_code,
                "prompt_code": prompt_code,
                "summary_title": "",
                "skipped": True,
            }

        prompt_template = prompt_templates[0]
        system_prompt = AiPromptTemplateService.render_prompt_text(
            prompt_template["promptContent"],
            {"content": content},
        )
        user_prompt = cls._build_title_summary_prompt(content)
        execution_id = cls._write_execution_record(
            execution_data=cls._build_execution_payload(
                task_type="ticket_title_summary",
                task_name="工单标题总结",
                source_type=source_type,
                source_id=source_id,
                source_ref=source_ref,
                provider_code=provider_code,
                prompt_code=prompt_code,
                model_name=str(getattr(provider, "default_model", "") or "").strip() or None,
                base_url=str(getattr(provider, "base_url", "") or "").strip() or None,
                request_payload={
                    "description": content,
                    "system_prompt": system_prompt,
                    "user_prompt": user_prompt,
                },
                status="running",
                created_by_name=current_user_name,
            ),
        )
        try:
            raw_summary, token_usage = cls._call_model_api(
                provider=provider,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                timeout_sec=timeout_sec,
                model_name=model_name if model_name else None,
            )
            summary_title = str(raw_summary or "").strip()
            summary_title = summary_title.replace("\r", " ").replace("\n", " ").strip()
            cls._finish_execution_record(
                db,
                execution_id,
                status="success",
                response_text=summary_title,
                response_payload={"summaryTitle": summary_title},
                token_usage=token_usage,
            )
            return summary_title, {
                "provider_code": provider_code,
                "prompt_code": prompt_code,
                "summary_title": summary_title,
                "token_usage": token_usage,
            }
        except Exception as exc:
            logger.warning(f"工单标题总结失败，已回退描述截断: {exc}")
            cls._finish_execution_record(
                db, execution_id, status="failed", error_message=str(exc), error_code=cls._resolve_error_code(exc)
            )
            return "", {
                "provider_code": provider_code,
                "prompt_code": prompt_code,
                "summary_title": "",
                "error": str(exc),
            }

    @classmethod
    def summarize_ticket_status(
        cls,
        db: Session,
        *,
        ticket,
        comments: list[str] | None = None,
        trigger_status: str = "",
        source_type: str = "ticket",
        source_id: int | None = None,
        source_ref: str | None = None,
        current_user_name: str | None = None,
        override_provider_code: str | None = None,
        override_model_name: str | None = None,
        override_prompt_code: str | None = None,
        skip_enabled_check: bool = False,
    ) -> tuple[str, dict[str, Any]]:
        """
        根据工单内容（标题/描述/根因/解决方案）和评论生成一句话总结。

        与标题总结不同：本方法面向"工单流转到指定状态后给人看的问题说明"，
        输入包含评论上下文，且支持手动生成时通过 override 参数绕过自动链路配置。
        失败不抛出异常，由调用方根据 meta 中的 status/error 决定提示方式。
        :param db: 数据库会话
        :param ticket: 工单数据库对象
        :param comments: 评论上下文行（已按时间升序拼好前缀）
        :param trigger_status: 触发总结的目标状态（用于日志与审计）
        :param source_type: 来源类型
        :param source_id: 来源ID
        :param source_ref: 来源引用
        :param current_user_name: 当前用户名称
        :param override_provider_code: 手动生成时覆盖 Provider 编码
        :param override_model_name: 手动生成时覆盖模型名称
        :param override_prompt_code: 手动生成时覆盖提示词编码
        :param skip_enabled_check: 手动生成时跳过总开关检查（自动链路传 False）
        :return: (总结文本, 元信息)
        """
        config = TicketSyncAiConfigService.load_section(db, "statusSummaryConfig")
        if not skip_enabled_check and not bool(config.get("enabled")):
            logger.info(
                f"工单状态总结跳过: 总开关关闭, source_type={source_type}, "
                f"source_id={source_id}, source_ref={source_ref}, trigger_status={trigger_status or '-'}"
            )
            return "", {"provider_code": "", "prompt_code": "", "summary_text": "", "skipped": True,
                        "skipReason": "状态总结总开关关闭"}

        provider_code = str(override_provider_code or "").strip() or str(config.get("providerCode") or "").strip()
        model_name = str(override_model_name or "").strip() or str(config.get("modelName") or "").strip()
        prompt_code = str(override_prompt_code or "").strip() or str(config.get("promptCode") or "").strip()
        # 调用超时秒数：状态总结配置段独立维护，非法值回退全局默认
        timeout_sec = TicketSyncAiConfigService.normalize_timeout_sec(config.get("timeoutSec"))

        title_text = str(getattr(ticket, "title", "") or "").strip()
        description_text = str(getattr(ticket, "description", "") or "").strip()
        root_cause_text = str(getattr(ticket, "root_cause", "") or "").strip()
        solution_text = str(getattr(ticket, "solution", "") or "").strip()
        comment_lines = [str(item or "").strip() for item in comments or [] if str(item or "").strip()]
        if not any([title_text, description_text, root_cause_text, solution_text, comment_lines]):
            logger.info(
                f"工单状态总结跳过: 标题、描述、根因、解决方案和评论均为空, source_id={source_id}"
            )
            return "", {"provider_code": provider_code, "prompt_code": prompt_code,
                        "summary_text": "", "skipped": True, "skipReason": "工单内容为空"}

        context_text = cls._build_status_summary_context(
            ticket=ticket,
            comments=comment_lines,
            max_input_chars=int(config.get("maxInputChars") or 12000),
        )
        request_payload = {
            "ticketNo": getattr(ticket, "ticket_no", None),
            "triggerStatus": trigger_status,
            "contextText": context_text,
        }
        skipped_reason = ""
        if not provider_code or not prompt_code:
            skipped_reason = "未配置状态总结Provider或提示词"
        else:
            provider = AiProviderDao.get_ai_provider_by_code(db, provider_code)
            if not provider or not bool(getattr(provider, "enabled", True)):
                skipped_reason = "Provider不存在或已停用"
            else:
                prompt_templates = AiPromptTemplateService.get_prompt_template_texts_by_codes(db, [prompt_code])
                if not prompt_templates:
                    skipped_reason = "未找到提示词模板"
        if skipped_reason:
            execution_id = cls._write_execution_record(
                execution_data=cls._build_execution_payload(
                    task_type="ticket_status_summary",
                    task_name="工单状态总结",
                    source_type=source_type,
                    source_id=source_id,
                    source_ref=source_ref,
                    provider_code=provider_code,
                    prompt_code=prompt_code,
                    status="skipped",
                    error_message=skipped_reason,
                    request_payload=request_payload,
                    created_by_name=current_user_name,
                ),
            )
            cls._finish_execution_record(db, execution_id, status="skipped", error_message=skipped_reason)
            return "", {"provider_code": provider_code, "prompt_code": prompt_code,
                        "summary_text": "", "skipped": True, "skipReason": skipped_reason}

        provider = AiProviderDao.get_ai_provider_by_code(db, provider_code)
        prompt_template = AiPromptTemplateService.get_prompt_template_texts_by_codes(db, [prompt_code])[0]
        system_prompt = AiPromptTemplateService.render_prompt_text(
            prompt_template["promptContent"],
            {"content": context_text},
        )
        user_prompt = "请根据以上工单信息输出一句话总结，不要输出任何解释。"
        execution_id = cls._write_execution_record(
            execution_data=cls._build_execution_payload(
                task_type="ticket_status_summary",
                task_name="工单状态总结",
                source_type=source_type,
                source_id=source_id,
                source_ref=source_ref,
                provider_code=provider_code,
                prompt_code=prompt_code,
                model_name=model_name or str(getattr(provider, "default_model", "") or "").strip() or None,
                base_url=str(getattr(provider, "base_url", "") or "").strip() or None,
                request_payload={**request_payload, "systemPrompt": system_prompt, "userPrompt": user_prompt},
                status="running",
                created_by_name=current_user_name,
            ),
        )
        try:
            raw_text, token_usage = cls._call_model_api(
                provider=provider,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=0.2,
                timeout_sec=timeout_sec,
                model_name=model_name if model_name else None,
            )
            # 一句话总结：压平换行，防止模型输出多段文本破坏展示位
            summary_text = str(raw_text or "").strip().replace("\r", " ").replace("\n", " ").strip()
            cls._finish_execution_record(
                db,
                execution_id,
                status="success",
                response_text=summary_text,
                response_payload={"summaryText": summary_text, "triggerStatus": trigger_status},
                token_usage=token_usage,
            )
            return summary_text, {
                "provider_code": provider_code,
                "prompt_code": prompt_code,
                "model_name": model_name,
                "summary_text": summary_text,
                "trigger_status": trigger_status,
                "token_usage": token_usage,
                "status": "success",
            }
        except Exception as exc:
            logger.warning(
                f"工单状态总结失败: source_id={source_id}, source_ref={source_ref or '-'}, error={exc}"
            )
            cls._finish_execution_record(
                db, execution_id, status="failed", error_message=str(exc), error_code=cls._resolve_error_code(exc)
            )
            return "", {"provider_code": provider_code, "prompt_code": prompt_code,
                        "summary_text": "", "status": "failed", "error": str(exc)}

    @staticmethod
    def _build_status_summary_context(
        *,
        ticket,
        comments: list[str],
        max_input_chars: int = 12000,
    ) -> str:
        """
        构建状态总结的模型输入上下文，超出长度上限时按优先级截断（评论优先丢弃尾部）。

        长度护栏参照 AI 分析链路的超长教训：描述+全部评论可能极长，直接下发易触发
        上游 429 或超时；截断顺序为 评论尾部 -> 描述尾部，标题/根因/解决方案保留完整。
        :param ticket: 工单数据库对象
        :param comments: 评论上下文行
        :param max_input_chars: 输入总长度上限（字符）
        :return: 截断后的上下文文本
        """
        title_text = str(getattr(ticket, "title", "") or "").strip()
        description_text = str(getattr(ticket, "description", "") or "").strip()
        root_cause_text = str(getattr(ticket, "root_cause", "") or "").strip()
        solution_text = str(getattr(ticket, "solution", "") or "").strip()
        ticket_no = str(getattr(ticket, "ticket_no", "") or "").strip()
        status_value = str(getattr(ticket, "status", "") or "").strip()

        def _truncate(text: str, limit: int) -> str:
            text = str(text or "").strip()
            if limit <= 0 or len(text) <= limit:
                return text
            return text[:limit] + f"...(已截断，原文共{len(text)}字)"

        # 先给非评论部分预留空间，评论用剩余额度；不够时再收缩描述
        fixed_sections = [
            f"工单编号：{ticket_no or '-'}",
            f"当前状态：{status_value or '-'}",
            f"工单标题：{title_text or '-'}",
            f"根因：{_truncate(root_cause_text, 2000) or '-'}",
            f"解决方案：{_truncate(solution_text, 2000) or '-'}",
        ]
        comments_chars = sum(len(line) for line in comments)
        fixed_chars = sum(len(item) for item in fixed_sections) + 20
        desc_budget = max(int(max_input_chars) - fixed_chars - comments_chars, 1000)
        description_text = _truncate(description_text, desc_budget)
        sections = [
            *fixed_sections[:3],
            f"工单描述：\n{description_text or '-'}",
            *fixed_sections[3:],
        ]
        if comments:
            comment_budget = max(int(max_input_chars) - sum(len(item) for item in sections) - 20, 500)
            kept_comments: list[str] = []
            used = 0
            for line in comments:
                if used + len(line) + 1 > comment_budget:
                    kept_comments.append("...(更多评论已截断)")
                    break
                kept_comments.append(line)
                used += len(line) + 1
            sections.append("处理过程与评论：\n" + "\n".join(kept_comments))
        else:
            sections.append("处理过程与评论：-")
        return "\n\n".join(sections)

    @classmethod
    def classify_ticket_statistics(
        cls,
        db: Session,
        *,
        title: str,
        description: str,
        comments: list[str] | None = None,
        current_fields: dict[str, Any] | None = None,
        stat_options: dict[str, Any] | None = None,
        override_provider_code: str | None = None,
        override_prompt_code: str | None = None,
        source_type: str = "ticket",
        source_id: int | None = None,
        source_ref: str | None = None,
        current_user_name: str | None = None,
        image_info_text: str = "",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """
        使用轻量 AI 生成工单统计分类结构化字段。
        :param db: 数据库会话。
        :param title: 工单标题。
        :param description: 工单描述。
        :param comments: 工单评论上下文。
        :param current_fields: 当前工单已有字段。
        :param stat_options: 可视化维护的统计枚举。
        :param override_provider_code: 可选覆盖 Provider 编码。
        :param override_prompt_code: 可选覆盖提示词编码。
        :param source_type: 来源类型。
        :param source_id: 来源ID。
        :param source_ref: 来源引用。
        :param current_user_name: 当前用户名称。
        :param image_info_text: 工单附件识别文本（调用方预先识别传入，空=不注入）。
        :return: (结构化分类结果, 元信息)。
        """
        title_text = str(title or "").strip()
        content = str(description or "").strip()
        comment_lines = [str(item or "").strip() for item in comments or [] if str(item or "").strip()]
        empty_result: dict[str, Any] = {}
        if not title_text and not content and not comment_lines:
            logger.info(
                f"工单AI分类统计跳过: 标题、描述和评论均为空, source_type={source_type}, "
                f"source_id={source_id}, source_ref={source_ref}"
            )
            return empty_result, {
                "provider_code": "",
                "prompt_code": "",
                "skipped": True,
                "skipReason": "标题和描述为空",
            }

        default_provider_code, default_model_name, default_prompt_code, default_timeout_sec = (
            cls._resolve_classification_task_settings(db)
        )
        provider_code = str(override_provider_code or "").strip() or default_provider_code
        prompt_code = str(override_prompt_code or "").strip() or default_prompt_code
        timeout_sec = default_timeout_sec
        if not prompt_code or prompt_code == "ticket_category_classify_default":
            prompt_code = "ticket_stat_classify_default"
        options = stat_options if isinstance(stat_options, dict) else {}
        fields = current_fields if isinstance(current_fields, dict) else {}
        # 旧分类候选清单与自动扩展开关从同步配置读取（statClassification.categories 可视化维护）；
        # 配置服务与本模块存在循环导入（config→notify→本模块），按项目惯例函数内延迟导入。
        from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService

        sync_config = TicketSyncConfigService.load_sync_config_sync(db)
        category_candidates = cls.get_ticket_category_candidates(sync_config)
        category_auto_expand = cls.is_category_auto_expand_enabled(sync_config)
        logger.info(
            f"工单AI分类统计准备: source_type={source_type}, source_id={source_id}, source_ref={source_ref}, "
            f"title_len={len(title_text)}, description_len={len(content)}, comment_count={len(comment_lines)}, "
            f"provider_code={provider_code or '-'}, prompt_code={prompt_code or '-'}, "
            f"category_candidates={len(category_candidates)}, category_auto_expand={category_auto_expand}"
        )
        request_payload = {
            "title": title_text,
            "description": content,
            "comments": comment_lines,
            "currentFields": fields,
            "statOptions": options,
            "overrideProviderCode": str(override_provider_code or "").strip() or None,
            "overridePromptCode": str(override_prompt_code or "").strip() or None,
        }
        if not provider_code or not prompt_code:
            logger.info(
                f"工单AI分类统计跳过: provider/prompt 未配置, provider={provider_code or '-'}, "
                f"prompt={prompt_code or '-'}, source_ref={source_ref}"
            )
            execution_id = cls._write_execution_record(
                execution_data=cls._build_execution_payload(
                    task_type="ticket_stat_classify",
                    task_name="工单AI分类统计",
                    source_type=source_type,
                    source_id=source_id,
                    source_ref=source_ref,
                    status="skipped",
                    error_message="未配置分类统计Provider或提示词",
                    request_payload=request_payload,
                    created_by_name=current_user_name,
                ),
            )
            cls._finish_execution_record(
                db,
                execution_id,
                status="skipped",
                error_message="未配置分类统计Provider或提示词",
            )
            return empty_result, {
                "provider_code": provider_code,
                "prompt_code": prompt_code,
                "skipped": True,
            }

        provider = AiProviderDao.get_ai_provider_by_code(db, provider_code)
        if not provider or not bool(getattr(provider, "enabled", True)):
            logger.warning(
                f"工单AI分类统计跳过: Provider不存在或已停用, provider={provider_code}, source_ref={source_ref}"
            )
            execution_id = cls._write_execution_record(
                execution_data=cls._build_execution_payload(
                    task_type="ticket_stat_classify",
                    task_name="工单AI分类统计",
                    source_type=source_type,
                    source_id=source_id,
                    source_ref=source_ref,
                    provider_code=provider_code,
                    prompt_code=prompt_code,
                    status="skipped",
                    error_message="Provider不存在或已停用",
                    request_payload=request_payload,
                    created_by_name=current_user_name,
                ),
            )
            cls._finish_execution_record(db, execution_id, status="skipped", error_message="Provider不存在或已停用")
            return empty_result, {"provider_code": provider_code, "prompt_code": prompt_code, "skipped": True}

        prompt_templates = AiPromptTemplateService.get_prompt_template_texts_by_codes(db, [prompt_code])
        if prompt_templates:
            prompt_template = prompt_templates[0]
            system_prompt = AiPromptTemplateService.render_prompt_text(
                prompt_template["promptContent"],
                {
                    "title": title_text,
                    "content": content,
                    "current_fields": json.dumps(fields, ensure_ascii=False, default=str),
                    "stat_options": json.dumps(options, ensure_ascii=False, default=str),
                },
            )
        else:
            system_prompt = cls.DEFAULT_STRUCTURED_CLASSIFICATION_PROMPT
        user_prompt = cls._build_structured_classification_prompt(
            title=title_text,
            content=content,
            comments=comment_lines,
            current_fields=fields,
            stat_options=options,
            image_info_text=image_info_text,
        )
        execution_id = cls._write_execution_record(
            execution_data=cls._build_execution_payload(
                task_type="ticket_stat_classify",
                task_name="工单AI分类统计",
                source_type=source_type,
                source_id=source_id,
                source_ref=source_ref,
                provider_code=provider_code,
                prompt_code=prompt_code,
                model_name=str(getattr(provider, "default_model", "") or "").strip() or None,
                base_url=str(getattr(provider, "base_url", "") or "").strip() or None,
                request_payload={**request_payload, "system_prompt": system_prompt, "user_prompt": user_prompt},
                status="running",
                created_by_name=current_user_name,
            ),
        )
        logger.info(
            f"工单AI分类统计开始执行: execution_id={execution_id}, provider_code={provider_code}, "
            f"prompt_code={prompt_code}, "
            f"model_name={str(getattr(provider, 'default_model', '') or '').strip() or '-'}, "
            f"source_type={source_type}, source_ref={source_ref}"
        )
        logger.debug(f"工单AI分类统计参数：system_prompt： {system_prompt}, user_prompt: {user_prompt}")
        try:
            response_text, token_usage = cls._call_model_api(
                provider=provider, system_prompt=system_prompt, user_prompt=user_prompt,
                timeout_sec=timeout_sec,
                model_name=default_model_name if default_model_name else None,
            )
            response_text = response_text.strip()

            parsed_payload = cls.extract_json_object(response_text)
            normalized_result = cls._normalize_structured_classification_result(
                parsed_payload,
                response_text=response_text,
                stat_options=options,
                category_candidates=category_candidates,
            )
            # 自动扩展：AI 返回了预设外分类且开关开启时，把该分类加入候选清单并采用；
            # 开关关闭时保持归一化结果（预设外已留空）。扩展失败只影响清单扩充，不影响本次结果。
            if category_auto_expand:
                raw_category_text = str(
                    parsed_payload.get("categoryName")
                    or parsed_payload.get("category")
                    or parsed_payload.get("classification")
                    or ""
                ).strip() if isinstance(parsed_payload, dict) else ""
                if raw_category_text and not normalized_result.get("categoryName"):
                    from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService

                    expanded = TicketSyncConfigService.append_ticket_category_candidate(
                        db, raw_category_text, str(current_user_name or "").strip() or "system"
                    )
                    if expanded:
                        normalized_result["categoryName"] = raw_category_text
            cls._finish_execution_record(
                db,
                execution_id,
                status="success",
                response_text=response_text,
                response_payload=normalized_result,
                token_usage=token_usage,
            )

            logger.info(
                f"工单AI分类统计完成: execution_id={execution_id}, source_type={source_type}, "
                f"source_ref={source_ref}, result={json.dumps(parsed_payload, ensure_ascii=False, default=str)}"
            )
            return normalized_result, {
                "provider_code": provider_code,
                "prompt_code": prompt_code,
                "skipped": False,
                "token_usage": token_usage,
            }
        except Exception as exc:
            logger.warning(f"工单AI分类统计失败: {exc}")
            cls._finish_execution_record(
                db, execution_id, status="failed", error_message=str(exc), error_code=cls._resolve_error_code(exc)
            )
            return empty_result, {
                "provider_code": provider_code,
                "prompt_code": prompt_code,
                "skipped": True,
                "error": str(exc),
            }

    @classmethod
    def translate_ticket_description(
        cls,
        db: Session,
        *,
        title: str,
        content: str,
        source_type: str = "ticket",
        source_id: int | None = None,
        source_ref: str | None = None,
        current_user_name: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """
        翻译工单内容并返回拼接后的描述文本。
        :param db: 数据库会话
        :param title: 工单标题
        :param content: 工单原文
        :param source_type: 来源类型
        :param source_id: 来源ID
        :param source_ref: 来源引用
        :param current_user_name: 当前用户名称
        :return: (翻译后内容, 元信息)
        """
        origin_text = str(content or "").strip()
        if not origin_text:
            logger.info(
                f"工单轻量翻译跳过: 原文为空, source_type={source_type}, source_id={source_id}, source_ref={source_ref}"
            )
            return "", {}
        if not cls.is_translation_enabled(db):
            logger.info(
                f"工单轻量翻译跳过: 总开关关闭, source_type={source_type}, "
                f"source_id={source_id}, source_ref={source_ref}"
            )
            return origin_text, {"provider_code": "", "prompt_code": "", "translated_text": "", "skipped": True}
        provider_code, model_name, prompt_code, timeout_sec = cls._resolve_task_settings(db, "translateConfig")
        if not provider_code or not prompt_code:
            logger.info(
                f"工单轻量翻译跳过: provider/prompt 未配置, provider={provider_code or '-'}, "
                f"prompt={prompt_code or '-'}, source_ref={source_ref}"
            )
            execution_id = cls._write_execution_record(
                execution_data=cls._build_execution_payload(
                    task_type="ticket_translate",
                    task_name="工单轻量翻译",
                    source_type=source_type,
                    source_id=source_id,
                    source_ref=source_ref,
                    status="skipped",
                    error_message="未配置翻译Provider或提示词",
                    request_payload={"title": title, "content": origin_text},
                    created_by_name=current_user_name,
                ),
            )
            cls._finish_execution_record(db, execution_id, status="skipped", error_message="未配置翻译Provider或提示词")
            return origin_text, {"provider_code": provider_code, "prompt_code": prompt_code, "translated_text": ""}
        provider = AiProviderDao.get_ai_provider_by_code(db, provider_code)
        if not provider or not bool(getattr(provider, "enabled", True)):
            logger.warning(f"工单翻译跳过：Provider{provider_code}不存在或已停用")
            execution_id = cls._write_execution_record(
                execution_data=cls._build_execution_payload(
                    task_type="ticket_translate",
                    task_name="工单轻量翻译",
                    source_type=source_type,
                    source_id=source_id,
                    source_ref=source_ref,
                    provider_code=provider_code,
                    prompt_code=prompt_code,
                    status="skipped",
                    error_message="Provider不存在或已停用",
                    request_payload={"title": title, "content": origin_text},
                    created_by_name=current_user_name,
                ),
            )
            cls._finish_execution_record(db, execution_id, status="skipped", error_message="Provider不存在或已停用")
            return origin_text, {"provider_code": provider_code, "prompt_code": prompt_code, "translated_text": ""}

        prompt_templates = AiPromptTemplateService.get_prompt_template_texts_by_codes(db, [prompt_code])
        if not prompt_templates:
            logger.warning(f"工单翻译跳过：未找到提示词模板{prompt_code}")
            execution_id = cls._write_execution_record(
                execution_data=cls._build_execution_payload(
                    task_type="ticket_translate",
                    task_name="工单轻量翻译",
                    source_type=source_type,
                    source_id=source_id,
                    source_ref=source_ref,
                    provider_code=provider_code,
                    prompt_code=prompt_code,
                    model_name=str(getattr(provider, "default_model", "") or "").strip() or None,
                    base_url=str(getattr(provider, "base_url", "") or "").strip() or None,
                    status="skipped",
                    error_message="未找到提示词模板",
                    request_payload={"title": title, "content": origin_text},
                    created_by_name=current_user_name,
                ),
            )
            cls._finish_execution_record(db, execution_id, status="skipped", error_message="未找到提示词模板")
            return origin_text, {"provider_code": provider_code, "prompt_code": prompt_code, "translated_text": ""}
        prompt_template = prompt_templates[0]
        system_prompt = AiPromptTemplateService.render_prompt_text(
            prompt_template["promptContent"],
            {"content": origin_text},
        )
        user_prompt = cls._build_translation_prompt(title, origin_text)
        execution_id = cls._write_execution_record(
            execution_data=cls._build_execution_payload(
                task_type="ticket_translate",
                task_name="工单轻量翻译",
                source_type=source_type,
                source_id=source_id,
                source_ref=source_ref,
                provider_code=provider_code,
                prompt_code=prompt_code,
                model_name=str(getattr(provider, "default_model", "") or "").strip() or None,
                base_url=str(getattr(provider, "base_url", "") or "").strip() or None,
                request_payload={
                    "title": title,
                    "content": origin_text,
                    "system_prompt": system_prompt,
                    "user_prompt": user_prompt,
                },
                status="running",
                created_by_name=current_user_name,
            ),
        )
        try:
            translated_text, token_usage = cls._call_model_api(
                provider=provider,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                timeout_sec=timeout_sec,
                model_name=model_name if model_name else None,
            )
            cls._finish_execution_record(
                db,
                execution_id,
                status="success",
                response_text=translated_text,
                response_payload={"translatedText": translated_text},
                token_usage=token_usage,
            )
        except Exception as exc:
            logger.warning(f"工单翻译失败，已回退原文: {exc}")
            cls._finish_execution_record(
                db, execution_id, status="failed", error_message=str(exc), error_code=cls._resolve_error_code(exc)
            )
            return origin_text, {
                "provider_code": provider_code,
                "prompt_code": prompt_code,
                "translated_text": "",
                "error": str(exc),
            }

        # 口径约定：description 只存原始内容，译文独立存 extra_data.ai_translation；
        # 双语拼接（原文+【AI翻译】+译文）由向量化链路在构建索引文本时自建，不落库。
        return translated_text, {
            "provider_code": provider_code,
            "prompt_code": prompt_code,
            "translated_text": translated_text,
            "token_usage": token_usage,
        }

    @classmethod
    async def _write_execution_record_async(cls, *, execution_data: dict[str, Any]) -> int | None:
        """
        新增轻量 AI 审计记录（异步版）。

        使用独立异步短会话写审计，与调用方请求会话解耦；审计失败不阻断翻译主流程。
        会话走循环感知工厂：本服务会被飞书指令（派发循环）等链路调用，
        硬编码全局 AsyncSessionLocal 会跨循环 checkout 主循环池连接。
        :param execution_data: 审计数据
        :return: 审计ID，失败返回None
        """
        try:
            async with loop_bound_session_factory()() as audit_db:
                result = await AiTaskExecutionService.add_ai_task_execution_services_async(audit_db, execution_data)
                if not result.is_success or not result.result:
                    return None
                return getattr(result.result, "execution_id", None)
        except Exception as exc:
            logger.warning(f"轻量AI审计记录写入失败: error={exc}")
            return None

    @classmethod
    async def _finish_execution_record_async(
        cls,
        execution_id: int | None,
        *,
        status: str,
        response_payload: Any = None,
        response_text: str | None = None,
        token_usage: dict[str, Any] | None = None,
        error_message: str | None = None,
        error_code: str | None = None,
    ) -> None:
        """
        更新轻量 AI 审计记录（异步版），使用独立异步短会话，失败仅告警。

        :param execution_id: 审计ID
        :param status: 执行状态
        :param response_payload: 响应载荷
        :param response_text: 原始响应文本
        :param token_usage: Token用量
        :param error_message: 错误信息
        :param error_code: 结构化错误码（如 AI_TIMEOUT）
        :return: 无
        """
        if not execution_id:
            return
        try:
            # 终态更新与写入同口径：循环感知工厂独立会话
            async with loop_bound_session_factory()() as audit_db:
                await AiTaskExecutionService.update_ai_task_execution_services_async(
                    audit_db,
                    execution_id,
                    {
                        "status": status,
                        "response_payload": (
                            cls._json_safe_value(response_payload) if response_payload is not None else None
                        ),
                        "response_text": response_text,
                        "token_usage": cls._json_safe_value(token_usage) if token_usage is not None else None,
                        "error_message": error_message,
                        "error_code": error_code,
                    },
                )
        except Exception as exc:
            logger.warning(f"轻量AI审计记录[{execution_id}]更新失败: {exc}")

    @classmethod
    async def translate_ticket_description_async(
        cls,
        db: AsyncSession,
        *,
        title: str,
        content: str,
        source_type: str = "ticket",
        source_id: int | None = None,
        source_ref: str | None = None,
        current_user_name: str | None = None,
    ) -> tuple[str, dict[str, Any]]:
        """
        翻译工单内容并返回拼接后的描述文本（异步主方法，语义与同步版逐行对齐）。

        与同步版的关键差异：配置读取、Provider 查询、提示词查询全部走异步 DAO；
        LLM 调用走 _call_model_api_async（httpx.AsyncClient，事件循环内零线程桥接）；
        审计记录写独立异步短会话，不占用调用方请求会话的连接。
        :param db: 异步数据库会话
        :param title: 工单标题
        :param content: 工单原文
        :param source_type: 来源类型
        :param source_id: 来源ID
        :param source_ref: 来源引用
        :param current_user_name: 当前用户名称
        :return: (翻译后内容, 元信息)
        """
        origin_text = str(content or "").strip()
        if not origin_text:
            logger.info(
                f"工单轻量翻译跳过: 原文为空, source_type={source_type}, source_id={source_id}, source_ref={source_ref}"
            )
            return "", {}
        if not await TicketSyncAiConfigService.is_enabled_async(db, "translateConfig"):
            logger.info(
                f"工单轻量翻译跳过: 总开关关闭, source_type={source_type}, "
                f"source_id={source_id}, source_ref={source_ref}"
            )
            return origin_text, {"provider_code": "", "prompt_code": "", "translated_text": "", "skipped": True}
        task_settings = await TicketSyncAiConfigService.resolve_task_settings_async(db, "translateConfig")
        provider_code, model_name, prompt_code, timeout_sec = task_settings
        if not provider_code or not prompt_code:
            logger.info(
                f"工单轻量翻译跳过: provider/prompt 未配置, provider={provider_code or '-'}, "
                f"prompt={prompt_code or '-'}, source_ref={source_ref}"
            )
            execution_id = await cls._write_execution_record_async(
                execution_data=cls._build_execution_payload(
                    task_type="ticket_translate",
                    task_name="工单轻量翻译",
                    source_type=source_type,
                    source_id=source_id,
                    source_ref=source_ref,
                    status="skipped",
                    error_message="未配置翻译Provider或提示词",
                    request_payload={"title": title, "content": origin_text},
                    created_by_name=current_user_name,
                ),
            )
            await cls._finish_execution_record_async(
                execution_id, status="skipped", error_message="未配置翻译Provider或提示词"
            )
            return origin_text, {"provider_code": provider_code, "prompt_code": prompt_code, "translated_text": ""}
        provider = await AiProviderDao.get_ai_provider_by_code_async(db, provider_code)
        if not provider or not bool(getattr(provider, "enabled", True)):
            logger.warning(f"工单翻译跳过：Provider{provider_code}不存在或已停用")
            execution_id = await cls._write_execution_record_async(
                execution_data=cls._build_execution_payload(
                    task_type="ticket_translate",
                    task_name="工单轻量翻译",
                    source_type=source_type,
                    source_id=source_id,
                    source_ref=source_ref,
                    provider_code=provider_code,
                    prompt_code=prompt_code,
                    status="skipped",
                    error_message="Provider不存在或已停用",
                    request_payload={"title": title, "content": origin_text},
                    created_by_name=current_user_name,
                ),
            )
            await cls._finish_execution_record_async(
                execution_id, status="skipped", error_message="Provider不存在或已停用"
            )
            return origin_text, {"provider_code": provider_code, "prompt_code": prompt_code, "translated_text": ""}

        prompt_templates = await AiPromptTemplateService.get_prompt_template_texts_by_codes_async(db, [prompt_code])
        if not prompt_templates:
            logger.warning(f"工单翻译跳过：未找到提示词模板{prompt_code}")
            execution_id = await cls._write_execution_record_async(
                execution_data=cls._build_execution_payload(
                    task_type="ticket_translate",
                    task_name="工单轻量翻译",
                    source_type=source_type,
                    source_id=source_id,
                    source_ref=source_ref,
                    provider_code=provider_code,
                    prompt_code=prompt_code,
                    model_name=str(getattr(provider, "default_model", "") or "").strip() or None,
                    base_url=str(getattr(provider, "base_url", "") or "").strip() or None,
                    status="skipped",
                    error_message="未找到提示词模板",
                    request_payload={"title": title, "content": origin_text},
                    created_by_name=current_user_name,
                ),
            )
            await cls._finish_execution_record_async(execution_id, status="skipped", error_message="未找到提示词模板")
            return origin_text, {"provider_code": provider_code, "prompt_code": prompt_code, "translated_text": ""}
        prompt_template = prompt_templates[0]
        system_prompt = AiPromptTemplateService.render_prompt_text(
            prompt_template["promptContent"],
            {"content": origin_text},
        )
        user_prompt = cls._build_translation_prompt(title, origin_text)
        execution_id = await cls._write_execution_record_async(
            execution_data=cls._build_execution_payload(
                task_type="ticket_translate",
                task_name="工单轻量翻译",
                source_type=source_type,
                source_id=source_id,
                source_ref=source_ref,
                provider_code=provider_code,
                prompt_code=prompt_code,
                model_name=str(getattr(provider, "default_model", "") or "").strip() or None,
                base_url=str(getattr(provider, "base_url", "") or "").strip() or None,
                request_payload={
                    "title": title,
                    "content": origin_text,
                    "system_prompt": system_prompt,
                    "user_prompt": user_prompt,
                },
                status="running",
                created_by_name=current_user_name,
            ),
        )
        try:
            translated_text, token_usage = await cls._call_model_api_async(
                provider=provider,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                timeout_sec=timeout_sec,
                model_name=model_name if model_name else None,
            )
            await cls._finish_execution_record_async(
                execution_id,
                status="success",
                response_text=translated_text,
                response_payload={"translatedText": translated_text},
                token_usage=token_usage,
            )
        except Exception as exc:
            logger.warning(f"工单翻译失败，已回退原文: {exc}")
            await cls._finish_execution_record_async(
                execution_id, status="failed", error_message=str(exc), error_code=cls._resolve_error_code(exc)
            )
            return origin_text, {
                "provider_code": provider_code,
                "prompt_code": prompt_code,
                "translated_text": "",
                "error": str(exc),
            }

        # 口径约定：description 只存原始内容，译文独立存 extra_data.ai_translation；
        # 双语拼接（原文+【AI翻译】+译文）由向量化链路在构建索引文本时自建，不落库。
        return translated_text, {
            "provider_code": provider_code,
            "prompt_code": prompt_code,
            "translated_text": translated_text,
            "token_usage": token_usage,
        }

    @classmethod
    async def _call_model_api_async(
        cls,
        *,
        provider,
        system_prompt: str,
        user_prompt: str,
        temperature: float = 0.2,
        timeout_sec: int | None = None,
        model_name: str | None = None,
    ) -> tuple[str, dict[str, Any] | None]:
        """
        调用具备工单轻量AI能力的Provider文本生成接口，并透出 Token 用量（异步主方法，
        语义与同步版一致：走批10 httpx.AsyncClient 协议层，事件循环内零线程桥接）。
        :param provider: Provider数据库对象
        :param system_prompt: 系统提示词
        :param user_prompt: 用户提示词
        :param temperature: 温度参数
        :param timeout_sec: 超时时间
        :param model_name: 可选覆盖模型名称，为空时使用Provider默认模型
        :return: (模型回复文本, Token用量字典)，上游未返回用量时用量为 None
        """
        AiProviderCapabilityService.require_provider_eligibility(
            provider,
            usage="ticket_light_text",
            executor="direct_http",
        )
        generation_result = await AiProviderProtocolService.generate_text_with_usage_async(
            provider=provider,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            temperature=temperature,
            timeout_sec=timeout_sec or cls.DEFAULT_TIMEOUT_SEC,
            model_name=model_name,
        )
        content = generation_result.text
        logger.debug(f"调用AI返回结果：{content}")
        if not str(content or "").strip():
            raise ValueError("AI接口未返回可解析的内容")
        return str(content).strip(), generation_result.token_usage
