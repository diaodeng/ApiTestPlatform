"""
工单同步轻量 AI 配置服务：统一解析同步配置中的 AI 任务开关、Provider 和提示词。
"""

from copy import deepcopy
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from module_admin.entity.do.config_do import SysConfig
from modules.ticket.util.sync_util import SyncUtil


class TicketSyncAiConfigService:
    """工单同步轻量 AI 配置解析服务。"""

    CONFIG_KEY = "ticket.sync.automation"
    # 轻量AI调用超时的全局默认值与可配置边界（秒）：过小会放大超时失败率，过大阻塞同步链路。
    DEFAULT_TIMEOUT_SEC = 90
    MIN_TIMEOUT_SEC = 10
    MAX_TIMEOUT_SEC = 600
    SECTION_DEFAULTS: dict[str, dict[str, Any]] = {
        "translateConfig": {
            "enabled": False,
            "providerCode": "",
            "modelName": "",
            "promptCode": "ticket_translate_default",
            "timeoutSec": DEFAULT_TIMEOUT_SEC,
            "translateOnExternalSync": True,
            "translateOnRemotePull": True,
            "translateOnBitablePull": True,
            "translateOnManualCreate": False,
            "translateOnSnowPull": False,
            "translateOnSgPull": False,
        },
        "titleSummaryConfig": {
            "enabled": False,
            "providerCode": "",
            "modelName": "",
            "promptCode": "ticket_title_summary_default",
            "timeoutSec": DEFAULT_TIMEOUT_SEC,
        },
        "aiClassification": {
            "enabled": False,
            "providerCode": "",
            "modelName": "",
            "promptCode": "ticket_stat_classify_default",
            "timeoutSec": DEFAULT_TIMEOUT_SEC,
        },
        "aiSyncExtract": {
            "externalPushEnabled": False,
            "remotePullEnabled": False,
            "bitablePullEnabled": False,
            "manualCreateEnabled": False,
            "snowPullEnabled": False,
            "sgPullEnabled": False,
            "providerCode": "",
            "modelName": "",
            "promptCode": "ticket_sync_extract_default",
            "timeoutSec": DEFAULT_TIMEOUT_SEC,
            "extractFields": ["storeName", "posNo", "scoNo", "logDate", "versionKey"],
        },
        "knowledgeConfig": {
            "enabled": False,
            "providerCode": "",
            "modelName": "",
            "promptCode": "ticket_knowledge_extract_default",
            "timeoutSec": DEFAULT_TIMEOUT_SEC,
        },
        "statusSummaryConfig": {
            "enabled": False,
            "providerCode": "",
            "modelName": "",
            "promptCode": "ticket_status_summary_default",
            "timeoutSec": DEFAULT_TIMEOUT_SEC,
            "runOnStatusChange": True,
            "statusChangeTriggerStatuses": ["closed"],
            "regenerateOnReTrigger": True,
            "maxInputChars": 12000,
        },
        # 飞书统计指令意图识别（无独立前端配置卡，启用跟随 messageSync.aiCommandEnabled 总闸；
        # providerCode 留空时回退 aiClassification → translateConfig 的 Provider 配置）
        "aiStatsIntent": {
            "enabled": True,
            "providerCode": "",
            "modelName": "",
            "promptCode": "",
            "timeoutSec": 60,
        },
        # 工单附件识别（AI图片信息识别一期）：视觉模型识别工单附件/评论图片中的
        # 门店、机台、时间等信息，结果按内容键缓存后以文本注入各AI链路。
        "imageRecognizeConfig": {
            "enabled": False,
            "providerCode": "",
            "modelName": "",
            "promptCode": "ticket_image_recognize_default",
            "timeoutSec": 120,
            "recognizeOnIngest": False,
            "injectIntoSyncExtract": True,
            "injectIntoClassification": True,
            "injectIntoAnalysis": True,
            "maxImagesPerTicket": 5,
            "maxImageBytes": 5242880,
            "allowedMimeTypes": ["image/png", "image/jpeg", "image/webp", "image/gif"],
        },
        # 工单建议回复（相似案例消费端）：基于已验证案例由 AI 生成回复草稿，
        # 前端弹窗展示可编辑文本，人工审核后手动插入回复编辑器发送，全程无自动发送。
        "suggestedReplyConfig": {
            "enabled": False,
            "providerCode": "",
            "modelName": "",
            "promptCode": "ticket_suggested_reply_default",
            "timeoutSec": DEFAULT_TIMEOUT_SEC,
        },
    }
    BOOLEAN_FIELDS = {
        "enabled",
        "translateOnExternalSync",
        "translateOnRemotePull",
        "translateOnBitablePull",
        "translateOnManualCreate",
        "translateOnSnowPull",
        "translateOnSgPull",
        "externalPushEnabled",
        "remotePullEnabled",
        "bitablePullEnabled",
        "manualCreateEnabled",
        "snowPullEnabled",
        "sgPullEnabled",
        "runOnStatusChange",
        "regenerateOnReTrigger",
        "recognizeOnIngest",
        "injectIntoSyncExtract",
        "injectIntoClassification",
        "injectIntoAnalysis",
    }

    @classmethod
    def default_section(cls, section_name: str) -> dict[str, Any]:
        """
        获取轻量 AI 配置段默认值。

        :param section_name: 配置段名称。
        :return: 独立的默认配置字典。
        """
        return deepcopy(cls.SECTION_DEFAULTS.get(section_name) or {})

    @classmethod
    def normalize_section(cls, section_name: str, value: Any) -> dict[str, Any]:
        """
        归一化指定轻量 AI 配置段。

        :param section_name: 配置段名称。
        :param value: 待归一化的原始配置。
        :return: 合并默认值并清洗后的配置。
        """
        defaults = cls.default_section(section_name)
        source = value if isinstance(value, dict) else {}
        normalized = {**defaults, **source}
        for field_name in cls.BOOLEAN_FIELDS.intersection(normalized):
            normalized[field_name] = SyncUtil.to_bool(normalized.get(field_name), bool(defaults.get(field_name)))
        normalized["providerCode"] = str(normalized.get("providerCode") or "").strip()
        normalized["modelName"] = str(normalized.get("modelName") or "").strip()
        normalized["promptCode"] = str(
            normalized.get("promptCode") or defaults.get("promptCode") or ""
        ).strip()
        if "extractFields" in defaults:
            extract_fields = normalized.get("extractFields")
            normalized["extractFields"] = (
                list(dict.fromkeys(str(item or "").strip() for item in extract_fields if str(item or "").strip()))
                if isinstance(extract_fields, list)
                else list(defaults["extractFields"])
            )
        if "statusChangeTriggerStatuses" in defaults:
            trigger_statuses = normalized.get("statusChangeTriggerStatuses")
            normalized["statusChangeTriggerStatuses"] = (
                list(dict.fromkeys(str(item or "").strip() for item in trigger_statuses if str(item or "").strip()))
                if isinstance(trigger_statuses, list)
                else list(defaults["statusChangeTriggerStatuses"])
            )
        if "maxInputChars" in defaults:
            try:
                max_input_chars = int(normalized.get("maxInputChars") or defaults["maxInputChars"])
            except (TypeError, ValueError):
                max_input_chars = int(defaults["maxInputChars"])
            # 输入截断下限保护：过小会导致提示词上下文不足，总结质量不可用。
            normalized["maxInputChars"] = max(max_input_chars, 2000)
        if "timeoutSec" in defaults:
            normalized["timeoutSec"] = cls.normalize_timeout_sec(normalized.get("timeoutSec"))
        # 附件识别段专属归一化：数量/字节上限下限保护与MIME白名单清洗
        if "maxImagesPerTicket" in defaults:
            try:
                max_images = int(normalized.get("maxImagesPerTicket") or defaults["maxImagesPerTicket"])
            except (TypeError, ValueError):
                max_images = int(defaults["maxImagesPerTicket"])
            # 单工单识别数量下限1：0会使识别永远不生效，等于变相关死主开关。
            normalized["maxImagesPerTicket"] = max(1, max_images)
        if "maxImageBytes" in defaults:
            try:
                max_bytes = int(normalized.get("maxImageBytes") or defaults["maxImageBytes"])
            except (TypeError, ValueError):
                max_bytes = int(defaults["maxImageBytes"])
            # 单附件字节下限10KB：过小放不下一张合法截图；上限50MB防止单图撑爆内存。
            normalized["maxImageBytes"] = max(10240, min(max_bytes, 52428800))
        if "allowedMimeTypes" in defaults:
            mime_types = normalized.get("allowedMimeTypes")
            normalized["allowedMimeTypes"] = (
                list(dict.fromkeys(str(item or "").strip().lower() for item in mime_types if str(item or "").strip()))
                if isinstance(mime_types, list)
                else list(defaults["allowedMimeTypes"])
            )
        return normalized

    @classmethod
    def normalize_timeout_sec(cls, value: Any) -> int:
        """
        归一化轻量AI超时秒数：非法输入回退全局默认值，并限制在可配置边界内。

        :param value: 待归一化的原始超时秒数。
        :return: 归一化后的超时秒数（整数）。
        """
        try:
            timeout_sec = int(value)
        except (TypeError, ValueError):
            timeout_sec = cls.DEFAULT_TIMEOUT_SEC
        return max(cls.MIN_TIMEOUT_SEC, min(cls.MAX_TIMEOUT_SEC, timeout_sec))

    @classmethod
    def load_section(cls, db: Session, section_name: str) -> dict[str, Any]:
        """
        从工单同步配置读取指定轻量 AI 配置段。

        :param db: 数据库会话。
        :param section_name: 配置段名称。
        :return: 归一化后的配置段；配置不存在时返回默认值。
        """
        row = db.query(SysConfig).filter(SysConfig.config_key == cls.CONFIG_KEY).first()
        config = SyncUtil.json_loads(getattr(row, "config_value", None), {})
        section = config.get(section_name) if isinstance(config, dict) else None
        return cls.normalize_section(section_name, section)

    @classmethod
    async def load_section_async(cls, db: AsyncSession, section_name: str) -> dict[str, Any]:
        """
        从工单同步配置读取指定轻量 AI 配置段（异步主方法，语义与同步版一致）。
        供翻译链路异步化等异步调用方使用，避免异步链路借用同步查询。

        :param db: 异步数据库会话。
        :param section_name: 配置段名称。
        :return: 归一化后的配置段；配置不存在时返回默认值。
        """
        row = (await db.execute(select(SysConfig).where(SysConfig.config_key == cls.CONFIG_KEY))).scalars().first()
        config = SyncUtil.json_loads(getattr(row, "config_value", None), {})
        section = config.get(section_name) if isinstance(config, dict) else None
        return cls.normalize_section(section_name, section)

    @classmethod
    async def is_enabled_async(cls, db: AsyncSession, section_name: str) -> bool:
        """
        判断指定轻量 AI 任务总开关是否启用（异步主方法，语义与同步版一致）。

        :param db: 异步数据库会话。
        :param section_name: 配置段名称。
        :return: 是否启用。
        """
        return bool((await cls.load_section_async(db, section_name)).get("enabled"))

    @classmethod
    async def resolve_task_settings_async(cls, db: AsyncSession, section_name: str) -> tuple[str, str, str, int]:
        """
        解析指定轻量 AI 任务使用的 Provider、模型、提示词编码和调用超时秒数（异步主方法，语义与同步版一致）。

        :param db: 异步数据库会话。
        :param section_name: 配置段名称。
        :return: (Provider 编码, 模型名称, 提示词编码, 超时秒数)。
        """
        section = await cls.load_section_async(db, section_name)
        return (
            str(section.get("providerCode") or "").strip(),
            str(section.get("modelName") or "").strip(),
            str(section.get("promptCode") or "").strip(),
            cls.normalize_timeout_sec(section.get("timeoutSec")),
        )

    @classmethod
    def is_enabled(cls, db: Session, section_name: str) -> bool:
        """
        判断指定轻量 AI 任务总开关是否启用。

        :param db: 数据库会话。
        :param section_name: 配置段名称。
        :return: 是否启用。
        """
        return bool(cls.load_section(db, section_name).get("enabled"))

    @classmethod
    def resolve_task_settings(cls, db: Session, section_name: str) -> tuple[str, str, str, int]:
        """
        解析指定轻量 AI 任务使用的 Provider、模型、提示词编码和调用超时秒数。

        :param db: 数据库会话。
        :param section_name: 配置段名称。
        :return: (Provider 编码, 模型名称, 提示词编码, 超时秒数)。
        """
        section = cls.load_section(db, section_name)
        return (
            str(section.get("providerCode") or "").strip(),
            str(section.get("modelName") or "").strip(),
            str(section.get("promptCode") or "").strip(),
            cls.normalize_timeout_sec(section.get("timeoutSec")),
        )

    @classmethod
    def resolve_task_timeout_sec(cls, db: Session, section_name: str) -> int:
        """
        解析指定轻量 AI 任务的调用超时秒数（同步主方法）。

        :param db: 数据库会话。
        :param section_name: 配置段名称。
        :return: 归一化后的超时秒数。
        """
        return cls.normalize_timeout_sec(cls.load_section(db, section_name).get("timeoutSec"))

    @classmethod
    async def resolve_task_timeout_sec_async(cls, db: AsyncSession, section_name: str) -> int:
        """
        解析指定轻量 AI 任务的调用超时秒数（异步主方法，语义与同步版一致）。

        :param db: 异步数据库会话。
        :param section_name: 配置段名称。
        :return: 归一化后的超时秒数。
        """
        return cls.normalize_timeout_sec((await cls.load_section_async(db, section_name)).get("timeoutSec"))

    @classmethod
    def is_sync_extract_enabled_for_scene(cls, db: Session, sync_scene: str) -> bool:
        """
        判断指定同步场景是否启用 AI 参数提取。

        2026-12-04 补齐 snow_pull 场景键：此前映射表漏登记 snow_pull，导致
        snowPullEnabled 配置为死键（阿里云配置已开但 SN 工单 AI 统一提取仍被
        代码层拦死，当日 289 次"场景 snow_pull 未启用"跳过即此根因）。

        :param db: 数据库会话。
        :param sync_scene: 同步场景编码。
        :return: 是否启用该场景的参数提取。
        """
        scene_field_map = {
            "external_sync": "externalPushEnabled",
            "remote_pull": "remotePullEnabled",
            "bitable_pull": "bitablePullEnabled",
            "manual_create": "manualCreateEnabled",
            "snow_pull": "snowPullEnabled",
            "sg_pull": "sgPullEnabled",
        }
        field_name = scene_field_map.get(str(sync_scene or "").strip())
        if not field_name:
            return False
        return bool(cls.load_section(db, "aiSyncExtract").get(field_name))
