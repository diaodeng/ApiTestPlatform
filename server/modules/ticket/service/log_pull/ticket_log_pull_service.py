from __future__ import annotations

import base64
import gc
import gzip
import io
import json
import os
import re
import shutil
import tempfile
import threading
import time
import traceback
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from datetime import time as dt_time
from ftplib import FTP, error_perm
from ftplib import all_errors as ftp_errors
from io import BytesIO
from pathlib import Path, PurePosixPath
from typing import Any
from urllib.parse import urlparse

import httpx
from openpyxl import Workbook, load_workbook
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from config.database import SessionLocal
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_hrm.entity.vo.common_vo import CrudResponseModel
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.dao.ticket_log_pull_dao import TicketLogPullDao
from modules.ticket.entity.do.ticket_do import TicketEvent
from modules.ticket.entity.do.ticket_log_pull_do import (
    TicketLogPullProjectVendorMap,
    TicketLogPullRecord,
    TicketLogPullStoreConfig,
)
from modules.ticket.entity.vo.ticket_log_pull_vo import (
    TicketLogPullContentModel,
    TicketLogPullContentQueryModel,
    TicketLogPullCreateModel,
    TicketLogPullEnvironmentItemOptionModel,
    TicketLogPullEnvironmentOptionModel,
    TicketLogPullEnvResolveResultModel,
    TicketLogPullListItemModel,
    TicketLogPullParamExampleItemModel,
    TicketLogPullPostProcessConfigModel,
    TicketLogPullProjectVendorMapModel,
    TicketLogPullProjectVendorMapQueryModel,
    TicketLogPullProjectVendorMapUpsertModel,
    TicketLogPullQueryModel,
    TicketLogPullStorageConfigModel,
    TicketLogPullStoreConfigQueryModel,
    TicketLogPullStoreOptionModel,
    TicketLogPullSummaryModel,
    TicketLogPullVendorConfigItemModel,
    TicketLogPullVendorConfigSaveModel,
    TicketLogPullVendorOptionModel,
    TicketLogPullVendorStoreOptionsModel,
)
from modules.ticket.enums.ticket_enums import (
    TicketEventType,
    TicketLogDataType,
    TicketLogPullStatus,
)
from modules.ticket.service.ai.ticket_auto_ai_analysis_condition_service import TicketAutoAiAnalysisConditionService
from modules.ticket.service.core.ticket_version_service import TicketVersionService
from modules.ticket.service.log_pull import store_config_row_util
from modules.ticket.service.log_pull.store_config_row_util import (
    STORE_IMPORT_HEADERS as STORE_CONFIG_ROW_UTIL_STORE_IMPORT_HEADERS,
)
from modules.ticket.service.log_pull.ticket_log_post_process_service import TicketLogPostProcessService
from modules.ticket.service.log_pull.ticket_log_pull_agent_dispatch_service import TicketLogPullAgentDispatchService
from modules.ticket.service.log_pull.ticket_log_pull_ai_convergence_service import TicketLogPullAiConvergenceService
from modules.ticket.service.notification.ticket_feishu_log_pull_notification_service import reply_log_pull_result
from modules.ticket.service.notification.ticket_notify_service import TicketNotifyService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.util.ticket_common_util import normalize_ticket_version_key
from modules.ticket.util.ticket_log_archive_util import TicketLogArchiveUtil
from modules.ticket.util.ticket_log_version_extract_util import (
    DEFAULT_LOG_VERSION_PATTERNS,
    extract_version_key_by_patterns,
    parse_log_version_patterns,
)
from utils.common_util import CamelCaseUtil
from utils.log_util import logger
from utils.metrics.task_memory import get_task_memory_observer


class TicketLogContentTooLargeError(Exception):
    """
    日志内容超过入库上限时抛出的异常。
    """


class TicketLogPullService:
    """
    工单日志拉取服务层，负责配置管理、记录管理和后台拉取处理。
    """

    DEFAULT_INSERT_URL = ""
    DEFAULT_PAGE_URL = ""
    DEFAULT_TEMP_DIR = Path(__file__).resolve().parents[4] / "logs" / "ticket_log_pull" / "tmp"
    DEFAULT_LOCAL_DIR = Path(__file__).resolve().parents[4] / "logs" / "ticket_log_pull" / "archive"
    ACTIVE_STATUSES = {
        TicketLogPullStatus.CREATED.value,
        TicketLogPullStatus.SUBMITTING.value,
        TicketLogPullStatus.POLLING.value,
        TicketLogPullStatus.DOWNLOADING.value,
        TicketLogPullStatus.PROCESSING.value,
    }
    TIMESTAMP_PATTERN = re.compile(r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2},\d{3})")
    _executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ticket-log-pull")
    _executor_max_workers = 2
    _executor_lock = threading.Lock()
    _active_record_ids: set[int] = set()
    # 导入模板沿用公共常量；示例行仅模板首行展示用
    STORE_IMPORT_HEADERS = STORE_CONFIG_ROW_UTIL_STORE_IMPORT_HEADERS
    STORE_IMPORT_SAMPLE = {
        "集团编号": "G001",
        "商户编号": "V10001",
        "区域编号": "R001",
        "机构编号": "O10001",
        "机构名称": "示例门店",
        "SAP机构编号": "SAP10001",
        "会员渠道编号": "01",
        "上级机构编号": "P1000",
        "权限树节点ID": 0,
        "机构类型": 4,
        "所属公司代码": "C001",
        "城市编号": "010",
        "业态编号": "1",
        "状态": 1,
        "创建时间": "2026-01-01 10:00:00",
        "修改时间": "2026-01-01 10:00:00",
        "开业日期": "2026-01-01",
        "默认语言": "zh_HK",
    }

    @staticmethod
    def _user_id(current_user: CurrentUserModel) -> int | None:
        """
        获取当前登录用户ID。
        :param current_user: 当前登录用户
        :return: 用户ID
        """
        return current_user.user.user_id if current_user and current_user.user else None

    @staticmethod
    def _user_name(current_user: CurrentUserModel) -> str:
        """
        获取当前登录用户名。
        :param current_user: 当前登录用户
        :return: 用户名
        """
        if not current_user or not current_user.user:
            return "system"
        return current_user.user.user_name or current_user.user.nick_name or "system"

    @staticmethod
    def _json_dumps(value: Any) -> str:
        """
        将对象序列化为 JSON 字符串。
        :param value: 任意对象
        :return: JSON 字符串
        """
        return json.dumps(value, ensure_ascii=False)

    @staticmethod
    def _json_loads(value: Any, default: Any):
        """
        安全解析 JSON 字符串。
        :param value: 原始值
        :param default: 解析失败时默认值
        :return: 解析后的结果
        """
        if value in (None, ""):
            return default
        if isinstance(value, (dict, list)):
            return value
        try:
            return json.loads(str(value))
        except Exception:
            return default

    @staticmethod
    def _cell_text(value: Any) -> str:
        """
        将单元格值转为文本（委托公共工具，供类内既有调用点沿用）。
        :param value: 原始单元格值
        :return: 文本值
        """
        return store_config_row_util.cell_text(value)

    @staticmethod
    def _parse_import_datetime(value: Any) -> datetime | None:
        """
        解析导入文件中的日期时间值（委托公共工具）。
        :param value: 原始值
        :return: 日期时间
        """
        return store_config_row_util.parse_datetime_value(value)

    @staticmethod
    def _parse_import_date(value: Any) -> date | None:
        """
        解析导入文件中的日期值（委托公共工具）。
        :param value: 原始值
        :return: 日期
        """
        return store_config_row_util.parse_date_value(value)

    @staticmethod
    def _parse_import_int(value: Any, default: int = 0) -> int:
        """
        解析导入文件中的整数（委托公共工具）。
        :param value: 原始值
        :param default: 失败时默认值
        :return: 整数
        """
        return store_config_row_util.parse_int_value(value, default)

    @staticmethod
    def _first_present_value(source: dict[str, Any], *keys: str) -> Any:
        """
        按字段优先级读取第一个非空值。
        :param source: 数据来源字典
        :param keys: 候选字段名列表
        :return: 第一个非空字段值，未命中时返回 None
        """
        for key in keys:
            value = source.get(key)
            if value not in (None, ""):
                return value
        return None

    @staticmethod
    def _parse_positive_int(value: Any, default: int) -> int:
        """
        将历史记录中的数值字段安全解析为正整数。
        :param value: 原始值
        :param default: 解析失败或非正数时的默认值
        :return: 正整数
        """
        try:
            parsed_value = int(float(str(value).strip()))
            return parsed_value if parsed_value > 0 else default
        except Exception:
            return default

    @classmethod
    def _log_chain_step(
        cls,
        query_db: Session,
        *,
        ticket_id: int | None,
        record_id: int | None,
        step: str,
        status: str,
        reason: str = "",
        detail: dict[str, Any] | None = None,
        operator_name: str = "system",
    ) -> None:
        """
        记录日志拉取链路步骤日志。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :param record_id: 日志拉取记录ID
        :param step: 当前步骤
        :param status: 步骤状态
        :param reason: 说明或跳过原因
        :param detail: 结构化详情
        :param operator_name: 操作人名称
        :return: 无
        """
        payload = {
            "record_id": record_id,
            "step": step,
            "status": status,
            "reason": reason,
            "detail": detail or {},
        }
        logger.info("日志拉取步骤: {}", payload)
        if ticket_id:
            cls._add_ticket_event(
                query_db,
                ticket_id=ticket_id,
                operator_id=None,
                operator_name=operator_name,
                content=f"{step}:{status}",
                event_data=payload,
            )

    @classmethod
    def _default_storage_config(cls) -> dict[str, Any]:
        """
        构建默认日志拉取存储配置。
        :return: 默认配置字典
        """
        return {
            "mode": "local",
            "localDirectory": "",
            "ftp": {
                "host": "",
                "port": 21,
                "username": "",
                "password": "",
                "baseDir": "",
                "passive": True,
                "timeoutSec": 15,
                "encoding": "utf-8",
            },
            "effectiveLocalDirectory": str(cls.DEFAULT_LOCAL_DIR.resolve()),
            "maxWorkers": 2,
            "pollIntervalSec": 20,
            "pollTimeoutSec": 1800,
            "downloadTimeoutSec": 300,
            "maxContentChars": 500000,
            "maxExtractSeconds": 300,
            "maxExtractFileCount": 2000,
            "maxExtractTotalBytes": 2147483648,
            "maxSearchSeconds": 30,
            "maxSearchFileCount": 1000,
            "maxPythonSearchBytes": 268435456,
            "maxConcurrentSearches": 2,
            "maxSearchLineBytes": 524288,
            "postDownloadExtractEnabled": False,
            "postDownloadVersionExtractEnabled": False,
            "postDownloadIndexEnabled": False,
            "versionExtractPatterns": list(DEFAULT_LOG_VERSION_PATTERNS),
        }

    @classmethod
    def _default_external_config(cls) -> dict[str, Any]:
        """
        构建默认日志拉取外部接口配置（多环境格式）。
        :return: 默认外部接口配置，以 "default" 为默认环境 key
        """
        return {
            "default": {
                "insertUrl": cls.DEFAULT_INSERT_URL,
                "pageUrl": cls.DEFAULT_PAGE_URL,
                "credentialBindingId": "",
                "origin": "https://erp.rta-os.com",
                "vendors": [],
            }
        }

    @classmethod
    def _default_parameter_examples(cls) -> list[dict[str, str]]:
        """
        构建日志拉取参数示例的默认配置。
        :return: 参数示例列表，元素包含 name/value
        """
        return [
            {"name": "modifyTime 日期示例", "value": "2026-06-23"},
            {"name": "path 路径示例", "value": "/path/to/log_or_database"},
        ]

    @classmethod
    def _resolve_local_dir(cls, raw_path: str | None = None) -> Path:
        """
        解析本地归档目录。
        :param raw_path: 用户配置目录
        :return: 绝对路径
        """
        raw_value = str(raw_path or "").strip()
        if not raw_value:
            return cls.DEFAULT_LOCAL_DIR.resolve()
        path = Path(raw_value).expanduser()
        if not path.is_absolute():
            path = Path(__file__).resolve().parents[4] / path
        return path.resolve()

    @classmethod
    def _normalize_storage_config(cls, raw_config: Any) -> dict[str, Any]:
        """
        归一化日志拉取存储配置。
        :param raw_config: 原始配置对象
        :return: 标准化后的配置字典
        """
        defaults = cls._default_storage_config()
        config = dict(raw_config or {}) if isinstance(raw_config, dict) else {}
        ftp_config = config.get("ftp") if isinstance(config.get("ftp"), dict) else {}
        mode = str(config.get("mode") or defaults["mode"]).strip().lower()
        if mode not in {"local", "ftp"}:
            mode = "local"
        normalized = {
            **defaults,
            **config,
            "mode": mode,
            "ftp": {**defaults["ftp"], **ftp_config},
        }
        normalized["maxWorkers"] = min(
            max(cls._parse_positive_int(normalized.get("maxWorkers"), 2), 1), 20
        )
        normalized["pollIntervalSec"] = max(cls._parse_positive_int(normalized.get("pollIntervalSec"), 20), 3)
        normalized["pollTimeoutSec"] = max(cls._parse_positive_int(normalized.get("pollTimeoutSec"), 1800), 60)
        normalized["downloadTimeoutSec"] = max(cls._parse_positive_int(normalized.get("downloadTimeoutSec"), 300), 30)
        normalized["maxContentChars"] = max(cls._parse_positive_int(normalized.get("maxContentChars"), 500000), 10000)
        normalized["maxExtractSeconds"] = max(cls._parse_positive_int(normalized.get("maxExtractSeconds"), 300), 30)
        normalized["maxExtractFileCount"] = max(
            cls._parse_positive_int(normalized.get("maxExtractFileCount"), 2000), 100
        )
        normalized["maxExtractTotalBytes"] = max(
            cls._parse_positive_int(normalized.get("maxExtractTotalBytes"), 2147483648), 10485760
        )
        normalized["maxSearchSeconds"] = max(cls._parse_positive_int(normalized.get("maxSearchSeconds"), 30), 3)
        normalized["maxSearchFileCount"] = max(cls._parse_positive_int(normalized.get("maxSearchFileCount"), 1000), 10)
        normalized["maxPythonSearchBytes"] = max(
            cls._parse_positive_int(normalized.get("maxPythonSearchBytes"), 268435456), 10485760
        )
        normalized["maxConcurrentSearches"] = min(
            max(cls._parse_positive_int(normalized.get("maxConcurrentSearches"), 2), 1), 8
        )
        normalized["maxSearchLineBytes"] = min(
            max(cls._parse_positive_int(normalized.get("maxSearchLineBytes"), 524288), 1024), 4194304
        )
        normalized["postDownloadExtractEnabled"] = bool(normalized.get("postDownloadExtractEnabled"))
        normalized["postDownloadVersionExtractEnabled"] = bool(normalized.get("postDownloadVersionExtractEnabled"))
        normalized["postDownloadIndexEnabled"] = bool(normalized.get("postDownloadIndexEnabled"))
        # 版本提取正则：解析失败或全部非法时回退默认正则，保证提取链路始终有可用规则。
        normalized["versionExtractPatterns"] = parse_log_version_patterns(
            normalized.get("versionExtractPatterns")
        ) or list(DEFAULT_LOG_VERSION_PATTERNS)
        normalized["effectiveLocalDirectory"] = str(cls._resolve_local_dir(normalized.get("localDirectory")))
        return normalized

    @classmethod
    def _normalize_external_config(cls, raw_config: Any) -> dict[str, Any]:
        """
        归一化日志拉取外部接口配置，兼容旧单环境、旧多环境和新分组三种格式。

        旧格式（单环境）:
          {"insertUrl": "...", "pageUrl": "...", "credentialBindingId": "...", "origin": "...", "vendors": [...]}
          → 升级为新分组格式 {"default": {label:"默认环境", items:{default:{... vendorFilter:"*"}}}}

        旧格式（多环境）:
          {"env1": {"insertUrl": "...", "pageUrl": "...", "credentialBindingId": "...",
           "origin": "...", "vendors": [...]},
           "env2": {...}}
          → 升级为新分组格式，每个环境一个独立分组，vendorFilter 设为 "*"

        新分组格式:
          {"env1": {"label": "...", "items": {"sub1": {... vendorFilter:[...]}, ...}, "defaultItem": "..."},
           "env2": {...}}

        :param raw_config: 原始配置对象
        :return: 标准化后的分组格式外部接口配置
        """
        config = dict(raw_config or {}) if isinstance(raw_config, dict) else {}
        if not config:
            return cls._default_external_config()

        # 检测是否为旧格式（顶层包含 insertUrl 或 pageUrl，且没有 items 字段的旧多环境特征）
        if "insertUrl" in config or "pageUrl" in config:
            # 旧单环境格式 → 升级为一个默认分组
            return {
                "default": {
                    "label": "默认环境",
                    "items": {
                        "default": cls._normalize_env_item_config(config, vendor_filter=["*"]),
                    },
                    "defaultItem": "default",
                }
            }

        # 判断是旧多环境格式还是新分组格式：检查第一个值是否包含 "items" 字段
        first_value = next(iter(config.values()), None)
        is_group_format = isinstance(first_value, dict) and "items" in first_value

        if is_group_format:
            # 新分组格式：逐组归一化
            normalized_groups: dict[str, Any] = {}
            for group_key, group_config in config.items():
                if not isinstance(group_config, dict):
                    continue
                normalized_groups[group_key] = cls._normalize_env_group_config(group_config)
            return normalized_groups or cls._default_external_config()

        # 旧多环境格式：逐个环境升级为独立分组
        normalized_groups: dict[str, Any] = {}
        for env_key, env_config in config.items():
            if not isinstance(env_config, dict):
                continue
            normalized_item = cls._normalize_env_item_config(env_config, vendor_filter=["*"])
            normalized_groups[env_key] = {
                "label": str(env_key),
                "items": {env_key: normalized_item},
                "defaultItem": env_key,
            }
        return normalized_groups or cls._default_external_config()

    @classmethod
    def _normalize_env_group_config(cls, config: dict[str, Any]) -> dict[str, Any]:
        """
        归一化单个环境分组配置。
        :param config: 原始分组配置字典
        :return: 标准化后的分组配置
        """
        normalized: dict[str, Any] = {
            "label": str(config.get("label") or "").strip(),
            "items": {},
            "defaultItem": str(config.get("defaultItem") or "").strip() or None,
        }
        items = config.get("items") if isinstance(config.get("items"), dict) else {}
        for item_key, item_config in items.items():
            if not isinstance(item_config, dict):
                continue
            normalized["items"][str(item_key)] = cls._normalize_env_item_config(item_config)
        if not normalized["label"]:
            normalized["label"] = "未命名分组"
        return normalized

    @classmethod
    def _normalize_env_item_config(
        cls, config: dict[str, Any], vendor_filter: list[str] | None = None
    ) -> dict[str, Any]:
        """
        归一化单个子环境配置。
        :param config: 原始子环境配置字典
        :param vendor_filter: 覆盖默认 vendorFilter 的值，None 表示从 config 读取
        :return: 标准化后的子环境配置
        """
        defaults = {
            "insertUrl": cls.DEFAULT_INSERT_URL,
            "pageUrl": cls.DEFAULT_PAGE_URL,
            "credentialBindingId": "",
            "origin": "https://erp.rta-os.com",
        }
        item_config = {**defaults, **config}
        item_config["label"] = str(item_config.get("label") or "").strip()
        item_config["insertUrl"] = str(item_config.get("insertUrl") or defaults["insertUrl"]).strip()
        item_config["pageUrl"] = str(item_config.get("pageUrl") or defaults["pageUrl"]).strip()
        item_config.pop("headers", None)
        item_config["credentialBindingId"] = str(item_config.get("credentialBindingId") or "").strip()
        item_config["origin"] = str(item_config.get("origin") or "").strip()

        if vendor_filter is not None:
            item_config["vendorFilter"] = vendor_filter
        else:
            raw_filter = item_config.get("vendorFilter")
            if isinstance(raw_filter, str) and raw_filter.strip() == "*":
                item_config["vendorFilter"] = ["*"]
            elif isinstance(raw_filter, list):
                item_config["vendorFilter"] = [str(v or "").strip() for v in raw_filter if str(v or "").strip()]
                if not item_config["vendorFilter"]:
                    item_config["vendorFilter"] = ["*"]
            else:
                item_config["vendorFilter"] = ["*"]

        return item_config

    @classmethod
    def _normalize_vendor_store_options(cls, raw_vendors: Any) -> list[dict[str, Any]]:
        """
        归一化日志拉取商家/门店联动配置。
        :param raw_vendors: 原始商家配置列表
        :return: 规范化后的商家列表
        """
        if not isinstance(raw_vendors, list):
            return []

        normalized_vendors: list[dict[str, Any]] = []
        seen_vendor_ids: set[int] = set()
        for vendor in raw_vendors:
            if not isinstance(vendor, dict):
                continue
            try:
                vendor_id = int(vendor.get("vendorId"))
            except (TypeError, ValueError):
                continue
            if vendor_id <= 0 or vendor_id in seen_vendor_ids:
                continue
            seen_vendor_ids.add(vendor_id)
            stores = vendor.get("stores") if isinstance(vendor.get("stores"), list) else []
            normalized_stores: list[dict[str, Any]] = []
            seen_store_ids: set[str] = set()
            for store in stores:
                if not isinstance(store, dict):
                    continue
                store_id = cls._normalize_store_option_value(store.get("storeId"), store.get("storeCode"))
                if not store_id or store_id in seen_store_ids:
                    continue
                seen_store_ids.add(store_id)
                normalized_stores.append(
                    {
                        "storeId": store_id,
                        "storeCode": str(store.get("storeCode") or "").strip() or None,
                        "sapOrgNo": str(store.get("sapOrgNo") or "").strip() or None,
                        "storeName": str(store.get("storeName") or "").strip() or str(store_id),
                    }
                )
            normalized_vendors.append(
                {
                    "vendorId": vendor_id,
                    "vendorCode": str(vendor.get("vendorCode") or "").strip() or None,
                    "vendorName": str(vendor.get("vendorName") or "").strip() or str(vendor_id),
                    "stores": normalized_stores,
                }
            )
        return normalized_vendors

    @classmethod
    def _normalize_parameter_examples(cls, raw_examples: Any) -> list[dict[str, str]]:
        """
        归一化日志拉取参数示例配置。
        :param raw_examples: 参数配置原始值，期望为 name/value 字典列表
        :return: 过滤空值并去重后的示例列表
        """
        if not isinstance(raw_examples, list):
            return []
        normalized_examples: list[dict[str, str]] = []
        seen_values: set[str] = set()
        for item in raw_examples:
            if not isinstance(item, dict):
                continue
            name = str(item.get("name") or item.get("label") or "").strip()
            value = str(item.get("value") or "").strip()
            if not value or value in seen_values:
                continue
            seen_values.add(value)
            normalized_examples.append({"name": name or value, "value": value})
        return normalized_examples

    @staticmethod
    def _normalize_store_option_value(*values: Any) -> str:
        """
        归一化门店下拉实际提交值，优先返回 org_no，其次回退到 SAP 编号。
        :param values: 候选门店标识
        :return: 非空字符串值
        """
        for value in values:
            text = str(value or "").strip()
            if text:
                return text
        return ""

    @classmethod
    def _normalize_vendor_options(cls, raw_vendors: Any) -> list[TicketLogPullVendorOptionModel]:
        """
        归一化系统参数中的商家配置。
        :param raw_vendors: 参数配置 JSON 中的商家列表
        :return: 去重后的商家选项
        """
        if not isinstance(raw_vendors, list):
            return []

        vendors: list[TicketLogPullVendorOptionModel] = []
        seen_vender_nos: set[str] = set()
        for item in raw_vendors:
            if not isinstance(item, dict):
                continue
            vender_no = str(item.get("venderNo") or item.get("vender_no") or "").strip()
            vendor_name = str(item.get("vendorName") or item.get("vendor_name") or "").strip()
            if not vender_no or not vendor_name or vender_no in seen_vender_nos:
                continue
            seen_vender_nos.add(vender_no)
            vendors.append(TicketLogPullVendorOptionModel(vender_no=vender_no, vendor_name=vendor_name))
        return vendors

    @classmethod
    def _build_store_options(cls, store_configs: list[TicketLogPullStoreConfig]) -> list[TicketLogPullStoreOptionModel]:
        """
        将指定商户的门店配置转换为前端下拉选项。
        :param store_configs: 指定商户的门店配置
        :return: 门店选项
        """
        stores: list[TicketLogPullStoreOptionModel] = []
        seen_store_ids: set[str] = set()
        for store_config in store_configs:
            store_id = cls._normalize_store_option_value(store_config.org_no, store_config.sap_org_no)
            if not store_id or store_id in seen_store_ids:
                continue
            seen_store_ids.add(store_id)
            store_code = str(store_config.org_no or "").strip() or None
            sap_org_no = str(store_config.sap_org_no or "").strip() or None
            store_name = str(store_config.org_name or "").strip() or store_code or sap_org_no or store_id
            stores.append(
                TicketLogPullStoreOptionModel(
                    store_id=store_id,
                    store_code=store_code,
                    sap_org_no=sap_org_no,
                    store_name=store_name,
                )
            )
        return stores

    @classmethod
    def get_vendor_store_options_services(
        cls, query_db: Session, vender_no: str | None = None, environment: str | None = None
    ) -> TicketLogPullVendorStoreOptionsModel:
        """
        获取日志拉取页面使用的商家及按需加载的门店选项。
        :param query_db: 数据库会话
        :param vender_no: 可选商户编号，传入后只查询该商户的门店
        :param environment: 可选环境分组 key，传入后门店只返回该环境的配置
        :return: 商家/门店联动配置
        """
        cls.ensure_param_config_rows(query_db)
        vendor_config_row = TicketLogPullDao.get_vendor_config_row(query_db)
        raw_vendors = cls._json_loads(getattr(vendor_config_row, "config_value", None), [])
        vendors = cls._normalize_vendor_options(raw_vendors)
        config_row = TicketLogPullDao.get_param_example_config_row(query_db)
        raw_examples = cls._json_loads(getattr(config_row, "config_value", None), [])
        resolved_vender_no = str(vender_no or "").strip()
        stores = (
            cls._build_store_options(
                TicketLogPullDao.list_store_configs_by_vender_no(
                    query_db, resolved_vender_no, environment=environment
                )
            )
            if resolved_vender_no
            else []
        )
        return TicketLogPullVendorStoreOptionsModel(
            environments=cls._get_environment_options(query_db),
            vendors=vendors,
            stores=stores,
            parameter_examples=cls._normalize_parameter_examples(raw_examples),
        )

    @classmethod
    def build_store_config_import_template(cls) -> bytes:
        """
        生成门店配置导入模板。
        :return: Excel 文件字节
        """
        workbook = Workbook()
        sheet = workbook.active
        sheet.title = "门店配置导入模板"
        for index, header in enumerate(cls.STORE_IMPORT_HEADERS, 1):
            cell = sheet.cell(row=1, column=index, value=header)
            sheet.column_dimensions[cell.column_letter].width = 18
            sheet.cell(row=2, column=index, value=cls.STORE_IMPORT_SAMPLE.get(header, ""))
        output = BytesIO()
        workbook.save(output)
        return output.getvalue()

    @classmethod
    def get_store_config_list_services(cls, query_db: Session, query: TicketLogPullStoreConfigQueryModel):
        """
        查询门店配置列表。
        :param query_db: 数据库会话
        :param query: 查询参数
        :return: 分页结果
        """
        result = TicketLogPullDao.list_store_configs(query_db, query)
        if query.is_page:
            result.rows = [CamelCaseUtil.transform_result(row) for row in result.rows]
            return result
        return [CamelCaseUtil.transform_result(row) for row in result]

    @classmethod
    def import_store_config_services(
        cls,
        query_db: Session,
        file_content: bytes,
        import_mode: str,
        current_user: CurrentUserModel,
        environment: str | None = None,
    ) -> CrudResponseModel:
        """
        导入门店配置。
        :param query_db: 数据库会话
        :param file_content: Excel 文件内容
        :param import_mode: 导入方式，incremental 或 overwrite
        :param current_user: 当前登录用户
        :param environment: 环境分组 key，本次导入的门店归属该环境
        :return: 导入结果
        """
        resolved_environment = str(environment or "").strip()
        if not resolved_environment:
            return CrudResponseModel(is_success=False, message="导入门店配置必须选择环境")
        workbook = load_workbook(filename=BytesIO(file_content), data_only=True)
        sheet = workbook.active
        header_map = cls._build_store_header_map([cell.value for cell in sheet[1]])
        rows: list[tuple[int, dict[str, Any]]] = []
        for row_index, row in enumerate(sheet.iter_rows(min_row=2, values_only=True), 2):
            row_data = cls._read_store_row(row, header_map)
            if not any(value not in (None, "") for value in row_data.values()):
                continue
            rows.append((row_index, row_data))

        normalized_mode = str(import_mode or "incremental").strip().lower()
        if normalized_mode not in {"incremental", "overwrite"}:
            return CrudResponseModel(is_success=False, message="导入方式仅支持 incremental 或 overwrite")

        try:
            existing_store_map: dict[tuple[str, str, str, str], TicketLogPullStoreConfig] = {}
            if normalized_mode == "overwrite":
                # 覆盖导入只清空所选环境的旧数据，其他环境配置保持不变。
                deleted_count = TicketLogPullDao.delete_store_configs_by_environment(
                    query_db, resolved_environment
                )
                query_db.commit()
                logger.info(
                    f"门店配置导入-覆盖模式：清空环境 {resolved_environment} 旧数据 {deleted_count} 条"
                )
            else:
                # 先把已有配置放入内存，避免逐行查库和重复 flush。
                for store in TicketLogPullDao.list_all_store_configs(query_db):
                    match_key = cls._build_store_config_match_key(store)
                    if any(match_key):
                        existing_store_map[match_key] = store

            summary = {
                "totalRows": len(rows),
                "insertedCount": 0,
                "updatedCount": 0,
                "failedRows": [],
                "importMode": normalized_mode,
                "environment": resolved_environment,
            }
            now = datetime.now()
            # 每 BATCH_SIZE 条提交一次，避免单次事务过大导致超时
            BATCH_SIZE = 100
            for batch_start in range(0, len(rows), BATCH_SIZE):
                batch = rows[batch_start:batch_start + BATCH_SIZE]
                for row_index, row in batch:
                    try:
                        store = cls._build_store_config_entity(row, now, environment=resolved_environment)
                        match_key = cls._build_store_config_match_key(store)
                        # 四元组每一项都必须非空：environment 由入口强制，vender_no/org_no/sap_org_no 缺一即为残缺键。
                        # 不能用 any——environment 恒非空会让 any 永远为真，校验形同虚设（2026-10-20 生产事故）。
                        if not all(match_key):
                            raise ValueError("环境/vender_no/org_no/sap_org_no 均为必填，去重键不允许存在空值")

                        existing = existing_store_map.get(match_key)
                        if existing:
                            for field in (
                                "environment",
                                "group_no",
                                "vender_no",
                                "region_no",
                                "org_no",
                                "org_name",
                                "sap_org_no",
                                "platform_no",
                                "parent_org_no",
                                "perm_node_id",
                                "org_type",
                                "company_no",
                                "city_no",
                                "biz_type_no",
                                "status",
                                "created",
                                "modifid",
                                "open_date",
                                "language_desc",
                            ):
                                setattr(existing, field, getattr(store, field))
                            summary["updatedCount"] += 1
                        else:
                            query_db.add(store)
                            existing_store_map[match_key] = store
                            summary["insertedCount"] += 1

                    except Exception as exc:
                        summary["failedRows"].append({"row": row_index, "reason": str(exc)})
                        logger.warning(
                            f"门店配置导入-第 {row_index} 行失败：{exc}"
                        )
                # 每批结束后提交一次，避免 session 膨胀和单次 commit 超时
                query_db.commit()
                logger.info(
                    f"门店配置导入-已提交批次 batch_start={batch_start}，"
                    f"当前累计 新增={summary['insertedCount']} "
                    f"更新={summary['updatedCount']} "
                    f"失败={len(summary['failedRows'])}"
                )
            return CrudResponseModel(is_success=True, message="门店配置导入完成", result=summary)
        except Exception:
            query_db.rollback()
            raise

    @classmethod
    def get_project_vendor_map_list_services(cls, query_db: Session, query: TicketLogPullProjectVendorMapQueryModel):
        """
        查询项目商家映射列表。
        :param query_db: 数据库会话
        :param query: 查询参数
        :return: 分页结果
        """
        result = TicketLogPullDao.list_project_vendor_maps(query_db, query)
        if query.is_page:
            result.rows = [CamelCaseUtil.transform_result(row) for row in result.rows]
            return result
        return [CamelCaseUtil.transform_result(row) for row in result]

    @classmethod
    def get_project_vendor_map_options_services(cls, query_db: Session) -> list[dict[str, Any]]:
        """
        获取全部项目商家映射选项。
        :param query_db: 数据库会话
        :return: 映射列表
        """
        return [CamelCaseUtil.transform_result(row) for row in TicketLogPullDao.list_all_project_vendor_maps(query_db)]

    @classmethod
    def get_project_vendor_map_by_project_services(
        cls, query_db: Session, project_id: int
    ) -> TicketLogPullProjectVendorMapModel | None:
        """
        根据项目ID获取商家映射。
        :param query_db: 数据库会话
        :param project_id: 项目ID
        :return: 映射信息
        """
        row = TicketLogPullDao.get_project_vendor_map_by_project_id(query_db, project_id)
        return TicketLogPullProjectVendorMapModel.model_validate(row) if row else None

    @classmethod
    def save_project_vendor_map_services(
        cls,
        query_db: Session,
        payload: TicketLogPullProjectVendorMapUpsertModel,
        current_user: CurrentUserModel,
    ) -> CrudResponseModel:
        """
        保存项目商家映射。
        :param query_db: 数据库会话
        :param payload: 保存参数
        :param current_user: 当前登录用户
        :return: 保存结果
        """
        now = datetime.now()
        try:
            saved = TicketLogPullDao.save_project_vendor_map(
                query_db,
                TicketLogPullProjectVendorMap(
                    project_id=int(payload.project_id),
                    project_name=str(payload.project_name or "").strip(),
                    vender_no=str(payload.vender_no or "").strip(),
                    created=now,
                    modifid=now,
                ),
            )
            query_db.commit()
            cls._log_chain_step(
                query_db,
                ticket_id=None,
                record_id=int(saved.id),
                step="project-vendor-map",
                status="saved",
                reason="项目商家映射已保存",
                detail={
                    "projectId": saved.project_id,
                    "venderNo": saved.vender_no,
                    "user": cls._user_name(current_user),
                },
            )
            return CrudResponseModel(
                is_success=True,
                message="项目商家映射已保存",
                result=CamelCaseUtil.transform_result(saved),
            )
        except Exception:
            query_db.rollback()
            raise

    @classmethod
    def _build_store_config_entity(
        cls, row: dict[str, Any], now: datetime, *, environment: str = ""
    ) -> TicketLogPullStoreConfig:
        """
        根据导入行构建门店配置实体（委托公共工具，导入与大数据同步共用）。
        :param row: 导入行数据
        :param now: 当前时间
        :param environment: 环境分组 key，本次导入归属的环境
        :return: 门店配置实体
        """
        return store_config_row_util.build_store_config_entity(row, now, environment=environment)

    @classmethod
    def _build_store_config_match_key(cls, store: TicketLogPullStoreConfig) -> tuple[str, str, str, str]:
        """
        构建门店配置去重键（委托公共工具）。
        :param store: 门店配置实体
        :return: 去重键值元组
        """
        return store_config_row_util.build_store_config_match_key(store)

    @classmethod
    def _build_store_header_map(cls, headers: list[Any]) -> dict[str, int]:
        """
        构建门店配置导入表头映射（委托公共别名表）。
        :param headers: 首行表头
        :return: 字段映射
        """
        result: dict[str, int] = {}
        for index, header in enumerate(headers):
            header_text = cls._cell_text(header)
            for field_name, aliases in store_config_row_util.STORE_IMPORT_HEADER_ALIASES.items():
                if header_text in aliases and field_name not in result:
                    result[field_name] = index
        return result

    @classmethod
    def _read_store_row(cls, row: tuple[Any, ...], header_map: dict[str, int]) -> dict[str, Any]:
        """
        读取门店配置导入行。
        :param row: 行数据
        :param header_map: 表头映射
        :return: 字段字典
        """
        data: dict[str, Any] = {}
        for field_name, index in header_map.items():
            data[field_name] = row[index] if index < len(row) else None
        return data

    @classmethod
    def ensure_param_config_rows(cls, query_db: Session) -> None:
        """
        初始化日志拉取相关系统参数，确保参数配置管理中存在默认项。
        :param query_db: 数据库会话
        :return: 无
        """
        if not TicketLogPullDao.get_storage_config_row(query_db):
            payload = cls._default_storage_config()
            payload.pop("effectiveLocalDirectory", None)
            TicketLogPullDao.save_storage_config_row(
                query_db,
                config_value=cls._json_dumps(payload),
                user_name="system",
            )
        # 每次初始化后按当前存储配置校准线程池并发数，覆盖默认值与历史配置。
        # 注意：这里直接读取存储行并归一化，不能复用 _get_storage_config_dict，
        # 否则其内部会再次调用 ensure_param_config_rows 导致无限递归。
        storage_row = TicketLogPullDao.get_storage_config_row(query_db)
        storage_payload = cls._json_loads(getattr(storage_row, "config_value", None), {})
        max_workers = cls._normalize_storage_config(storage_payload).get("maxWorkers", 2)
        cls.apply_executor_max_workers(max_workers)
        if not TicketLogPullDao.get_external_config_row(query_db):
            TicketLogPullDao.save_external_config_row(
                query_db,
                config_value=cls._json_dumps(cls._default_external_config()),
                user_name="system",
            )
        if not TicketLogPullDao.get_param_example_config_row(query_db):
            TicketLogPullDao.save_config_row(
                query_db,
                config_key=TicketLogPullDao.PARAM_EXAMPLE_CONFIG_KEY,
                config_name=TicketLogPullDao.PARAM_EXAMPLE_CONFIG_NAME,
                config_value=cls._json_dumps(cls._default_parameter_examples()),
                user_name="system",
                remark="工单日志拉取 modifyTime/path 参数示例配置",
            )
        if not TicketLogPullDao.get_vendor_config_row(query_db):
            TicketLogPullDao.save_config_row(
                query_db,
                config_key=TicketLogPullDao.VENDOR_CONFIG_KEY,
                config_name=TicketLogPullDao.VENDOR_CONFIG_NAME,
                config_value="[]",
                user_name="system",
                remark='工单日志拉取商家配置，格式：[{"venderNo": "商户编号", "vendorName": "商家名称"}]',
            )

    @classmethod
    def _build_external_request_headers(cls, db: Session, config: dict[str, Any], target_url: str) -> dict[str, str]:
        """
        构建请求外部日志平台时使用的请求头。
        :param config: 外部接口配置
        :return: 请求头字典
        """
        from modules.credential.service.credential_resolve_service import CredentialResolveService

        binding_id = str(config.get("credentialBindingId") or "").strip()
        if not binding_id:
            raise ValueError("日志拉取外部接口未绑定凭证，请配置 credentialBindingId")
        try:
            headers = CredentialResolveService.resolve_http_headers_sync(db, binding_id, target_url)
        except ValueError as exc:
            raise ValueError(f"日志拉取外部接口凭证不可用：{exc}") from exc
        origin = str(config.get("origin") or "").strip()
        if origin:
            headers["Origin"] = origin
        return headers

    @classmethod
    def get_storage_config_services(cls, query_db: Session) -> TicketLogPullStorageConfigModel:
        """
        获取日志拉取存储配置。
        :param query_db: 数据库会话
        :return: 存储配置模型
        """
        return TicketLogPullStorageConfigModel.model_validate(cls._get_storage_config_dict(query_db))

    @classmethod
    def get_external_config_services(cls, query_db: Session) -> dict[str, Any]:
        """返回分组格式的日志拉取外部接口配置，同时兼容旧 environments 接口。"""
        cls.ensure_param_config_rows(query_db)
        config_row = TicketLogPullDao.get_external_config_row(query_db)
        payload = cls._json_loads(getattr(config_row, "config_value", None), {})
        return {"groups": cls._normalize_external_config(payload)}

    @classmethod
    def save_external_config_services(
        cls, query_db: Session, config: dict[str, Any], current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """保存日志拉取外部接口配置（分组格式），归一化时会移除任何旧内联认证 Header。"""
        raw_groups = config.get("groups") if isinstance(config, dict) else {}
        normalized = cls._normalize_external_config(raw_groups)
        try:
            TicketLogPullDao.save_external_config_row(
                query_db, config_value=cls._json_dumps(normalized), user_name=current_user.user.user_name
            )
            query_db.commit()
            return CrudResponseModel(is_success=True, message="日志拉取外部接口配置已保存")
        except Exception:
            query_db.rollback()
            raise

    @classmethod
    def save_storage_config_services(
        cls, query_db: Session, config_model: TicketLogPullStorageConfigModel, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        保存日志拉取存储配置。
        :param query_db: 数据库会话
        :param config_model: 存储配置模型
        :param current_user: 当前登录用户
        :return: 保存结果
        """
        payload = cls._normalize_storage_config(config_model.model_dump(by_alias=True))
        payload.pop("effectiveLocalDirectory", None)
        try:
            TicketLogPullDao.save_storage_config_row(
                query_db,
                config_value=cls._json_dumps(payload),
                user_name=cls._user_name(current_user),
            )
            query_db.commit()
            # 并发数属于运行态资源，保存后立即按最新配置调整线程池。
            cls.apply_executor_max_workers(payload.get("maxWorkers", 2))
            return CrudResponseModel(is_success=True, message="日志拉取存储配置已保存")
        except Exception:
            query_db.rollback()
            raise

    @classmethod
    def get_post_process_config_services(cls, query_db: Session) -> TicketLogPullPostProcessConfigModel:
        """
        获取日志下载完成后处理配置。
        :param query_db: 数据库会话
        :return: 日志后处理配置模型
        """
        storage_config = cls._get_storage_config_dict(query_db)
        return TicketLogPullPostProcessConfigModel.model_validate(
            {
                "postDownloadExtractEnabled": storage_config.get("postDownloadExtractEnabled"),
                "postDownloadVersionExtractEnabled": storage_config.get("postDownloadVersionExtractEnabled"),
                "postDownloadIndexEnabled": storage_config.get("postDownloadIndexEnabled"),
                "versionExtractPatterns": storage_config.get("versionExtractPatterns"),
            }
        )

    @classmethod
    def save_post_process_config_services(
        cls, query_db: Session, config_model: TicketLogPullPostProcessConfigModel, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        保存日志下载完成后处理配置，只覆盖后处理开关与版本提取正则，并保留存储目录、FTP 和资源保护参数。
        :param query_db: 数据库会话
        :param config_model: 日志后处理配置模型
        :param current_user: 当前登录用户
        :return: 保存结果
        """
        current_config = cls._get_storage_config_dict(query_db)
        post_process_payload = config_model.model_dump(by_alias=True)
        # 版本提取正则允许显式清空（回退默认正则），需从当前配置中剔除旧值避免被合并回来。
        if "versionExtractPatterns" in post_process_payload:
            current_config.pop("versionExtractPatterns", None)
        payload = cls._normalize_storage_config({**current_config, **post_process_payload})
        payload.pop("effectiveLocalDirectory", None)
        try:
            TicketLogPullDao.save_storage_config_row(
                query_db,
                config_value=cls._json_dumps(payload),
                user_name=cls._user_name(current_user),
            )
            query_db.commit()
            return CrudResponseModel(is_success=True, message="日志拉取后处理配置已保存")
        except Exception:
            query_db.rollback()
            raise

    @classmethod
    def retry_log_pull_services(
        cls, query_db: Session, record_id: int, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        基于原记录重新提交日志拉取任务。
        :param query_db: 数据库会话
        :param record_id: 原日志拉取记录ID
        :param current_user: 当前登录用户
        :return: 重新提交结果
        """
        record = TicketLogPullDao.get_record_meta_by_id(query_db, record_id)
        if not record:
            cls._log_chain_step(
                query_db,
                ticket_id=None,
                record_id=record_id,
                step="retry-log-pull",
                status="skipped",
                reason="日志拉取记录不存在",
            )
            return CrudResponseModel(is_success=False, message="日志拉取记录不存在")
        if record.status in cls.ACTIVE_STATUSES:
            cls._log_chain_step(
                query_db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="retry-log-pull",
                status="skipped",
                reason="当前日志拉取任务仍在执行中",
            )
            return CrudResponseModel(is_success=False, message="当前日志拉取任务仍在执行中，暂不能重新拉取")
        payload, payload_error = cls._build_retry_payload(record)
        if not payload:
            skip_reason = "当前记录缺少可重新拉取的原始参数"
            # 校验器真实失败原因拼进链路日志，便于排查；前端文案保持简洁统一
            if payload_error:
                skip_reason = f"{skip_reason}：{payload_error}"
            cls._log_chain_step(
                query_db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="retry-log-pull",
                status="skipped",
                reason=skip_reason,
            )
            return CrudResponseModel(is_success=False, message=skip_reason)
        if not str(payload.environment or "").strip():
            cls._log_chain_step(
                query_db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="retry-log-pull",
                status="skipped",
                reason="当前记录缺少环境信息，无法重新拉取",
            )
            return CrudResponseModel(is_success=False, message="当前记录缺少环境信息，无法重新拉取")
        cls._log_chain_step(
            query_db,
            ticket_id=record.ticket_id,
            record_id=record.id,
            step="retry-log-pull",
            status="requested",
            reason="重新拉取已重新提交",
        )
        return cls.create_log_pull_services(query_db, record.ticket_id, payload, current_user)

    @classmethod
    def _extract_version_key_from_text_with_session(cls, db: Session, text: str | None) -> str:
        """
        从日志文本中按存储配置的版本提取正则提取版本号（复用调用方数据库会话）。

        :param db: 调用方数据库会话。
        :param text: 日志文本。
        :return: 版本号，失败返回空字符串。
        """
        if not text:
            return ""
        patterns = cls._get_storage_config_dict(db).get("versionExtractPatterns")
        return extract_version_key_by_patterns(text, patterns)

    @staticmethod
    def _update_ticket_version_id(query_db: Session, ticket_id: int, version_key: str) -> int | None:
        """
        将日志中的版本文本解析为工单发生版本ID。

        :param query_db: 数据库会话。
        :param ticket_id: 工单ID。
        :param version_key: 版本号。
        :return: 版本中心ID，失败返回空。
        """
        ticket = TicketDao.get_ticket_by_id_sync(query_db, ticket_id)
        if not ticket:
            return None
        normalized_version_key = normalize_ticket_version_key(version_key)
        if not normalized_version_key:
            return None
        if ticket.affected_version_id:
            return ticket.affected_version_id
        ticket.update_by = "system"
        ticket.update_time = datetime.now()
        # 本方法为同步实现，必须调用同步版 assign；误调 async 版会返回
        # 未 await 的 coroutine，版本回写静默失效且后续 version.version_id 抛 AttributeError。
        version = TicketVersionService.assign_detected_ticket_version_sync(
            query_db,
            ticket,
            version_type="affected",
            version_key=normalized_version_key,
            source="log_extract",
        )
        query_db.commit()
        return version.version_id if version else None

    @classmethod
    def ensure_ticket_version_id_from_log(cls, query_db: Session, ticket_id: int, record_id: int) -> int | None:
        """
        日志拉取成功后确保工单具备发生版本ID，缺失时从日志正文提取并回填。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :param record_id: 日志拉取记录ID
        :return: 可用版本中心ID，未命中返回空。
        """
        ticket = TicketDao.get_ticket_by_id_sync(query_db, ticket_id)
        if not ticket:
            return None
        if ticket.affected_version_id:
            return ticket.affected_version_id

        log_text = ""
        try:
            log_content_model = cls.get_log_pull_content_services(query_db, record_id)
            log_text = log_content_model.text if log_content_model else ""
        except Exception as exc:
            logger.warning(f"日志拉取记录[{record_id}] 提取版本号前读取日志失败: {exc}")
        version_key = cls._extract_version_key_from_text_with_session(query_db, log_text)
        if not version_key:
            cls._log_chain_step(
                query_db,
                ticket_id=ticket_id,
                record_id=record_id,
                step="version-backfill",
                status="skipped",
                reason="未从日志中提取到版本号",
            )
            return None
        try:
            version_id = cls._update_ticket_version_id(query_db, ticket_id, version_key)
            cls._log_chain_step(
                query_db,
                ticket_id=ticket_id,
                record_id=record_id,
                step="version-backfill",
                status="success" if version_id else "failed",
                reason="已从日志提取并回填版本中心ID" if version_id else "版本中心记录创建失败",
                detail={"versionId": version_id},
            )
        except Exception as exc:
            query_db.rollback()
            logger.warning(f"日志拉取记录[{record_id}] 回填工单版本号失败: {exc}")
            cls._log_chain_step(
                query_db,
                ticket_id=ticket_id,
                record_id=record_id,
                step="version-backfill",
                status="failed",
                reason=str(exc),
            )
            return None
        return version_id

    @classmethod
    def _notify_automation(
        cls,
        query_db: Session,
        ticket_id: int | None,
        *,
        status: str,
        message: str,
        detail: str | None = None,
        notify_config: dict[str, Any] | None = None,
    ) -> None:
        """
        按工单自动化配置发送通知。

        :param query_db: 数据库会话。
        :param ticket_id: 工单ID。
        :param status: 状态，success 或 failed。
        :param message: 简要说明。
        :param detail: 额外说明。
        :return: 无。
        """
        if not ticket_id:
            return
        ticket = TicketDao.get_ticket_by_id_sync(query_db, ticket_id)
        if not ticket:
            return
        TicketNotifyService.send_ticket_notification(
            query_db,
            ticket,
            title="工单自动化通知",
            status=status,
            message=message,
            detail=detail,
            notify_config=notify_config,
            stage="auto_ai_analysis",
        )

    @staticmethod
    def _extract_record_notify_config(record: TicketLogPullRecord | None) -> dict[str, Any]:
        """
        从日志拉取记录原始命令中提取通知配置。
        :param record: 日志拉取记录
        :return: 通知配置字典，未配置时返回空字典
        """
        command_content = getattr(record, "command_content", None)
        if not isinstance(command_content, dict):
            return {}
        notify_config = command_content.get("notifyConfig") or command_content.get("notify_config")
        if isinstance(notify_config, dict):
            return notify_config
        automation = command_content.get("_automation")
        if isinstance(automation, dict):
            nested_notify = automation.get("notifyConfig") or automation.get("notify_config")
            if isinstance(nested_notify, dict):
                return nested_notify
        return {}

    @classmethod
    def _notify_log_pull_record(
        cls,
        query_db: Session,
        record: TicketLogPullRecord | None,
        *,
        status: str,
        message: str,
        detail: str | None = None,
    ) -> None:
        """
        按日志拉取记录中的通知配置发送拉取结果通知。
        :param query_db: 数据库会话
        :param record: 日志拉取记录
        :param status: 通知状态，success 或 failed
        :param message: 通知说明
        :param detail: 通知详情
        :return: 无
        """
        if not record:
            return
        notify_config = cls._extract_record_notify_config(record)
        if not notify_config:
            return
        ticket = TicketDao.get_ticket_by_id_sync(query_db, record.ticket_id) if record.ticket_id else None
        TicketNotifyService.send_ticket_notification(
            query_db,
            ticket,
            title="日志拉取通知",
            status=status,
            message=message,
            detail=detail,
            notify_config=notify_config,
            stage="log_pull",
        )

    @classmethod
    def redownload_log_pull_services(
        cls, query_db: Session, record_id: int, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        重新下载日志压缩包并恢复到原存储位置。
        :param query_db: 数据库会话
        :param record_id: 日志拉取记录ID
        :param current_user: 当前登录用户
        :return: 重新下载结果
        """
        record = TicketLogPullDao.get_record_meta_by_id(query_db, record_id)
        if not record:
            cls._log_chain_step(
                query_db,
                ticket_id=None,
                record_id=record_id,
                step="redownload-log-pull",
                status="skipped",
                reason="日志拉取记录不存在",
            )
            return CrudResponseModel(is_success=False, message="日志拉取记录不存在")
        if record.status in cls.ACTIVE_STATUSES:
            cls._log_chain_step(
                query_db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="redownload-log-pull",
                status="skipped",
                reason="当前日志拉取任务仍在执行中",
            )
            return CrudResponseModel(is_success=False, message="当前日志拉取任务仍在执行中，暂不能重新下载")
        if not str(record.command_result_url or "").strip():
            cls._log_chain_step(
                query_db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="redownload-log-pull",
                status="skipped",
                reason="当前记录缺少原始压缩包地址",
            )
            return CrudResponseModel(is_success=False, message="当前记录缺少原始压缩包地址，无法重新下载")

        temp_file_path: Path | None = None
        try:
            temp_file_path, file_size = cls._download_archive(record, query_db)
            storage_path = cls._restore_archive_storage(record, temp_file_path, query_db)
            now = datetime.now()
            TicketLogPullDao.update_record(
                query_db,
                record.id,
                {
                    "download_file_name": temp_file_path.name,
                    "download_file_size": file_size,
                    "storage_path": storage_path,
                    "update_by": cls._user_name(current_user),
                    "update_time": now,
                },
            )
            cls._add_ticket_event(
                query_db,
                ticket_id=record.ticket_id,
                operator_id=cls._user_id(current_user),
                operator_name=cls._user_name(current_user),
                content="重新下载日志压缩包",
                event_data={
                    "record_id": record.id,
                    "storage_mode": record.storage_mode,
                    "storage_path": storage_path,
                    "download_file_name": temp_file_path.name,
                    "download_file_size": file_size,
                },
            )
            cls._log_chain_step(
                query_db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="redownload-log-pull",
                status="success",
                reason="日志压缩包已重新下载",
                detail={"storagePath": storage_path, "fileSize": file_size},
            )
            query_db.commit()
            return CrudResponseModel(is_success=True, message="日志压缩包已重新下载")
        except Exception:
            query_db.rollback()
            raise
        finally:
            if temp_file_path and temp_file_path.exists():
                try:
                    temp_file_path.unlink()
                except Exception:
                    logger.warning(f"删除重新下载产生的临时文件失败: {temp_file_path}")

    @classmethod
    def delete_log_pull_services(
        cls, query_db: Session, record_id: int, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        删除日志拉取记录并同步清理对应文件。
        :param query_db: 数据库会话
        :param record_id: 日志拉取记录ID
        :param current_user: 当前登录用户
        :return: 删除结果
        """
        record = TicketLogPullDao.get_record_meta_by_id(query_db, record_id)
        if not record:
            cls._log_chain_step(
                query_db,
                ticket_id=None,
                record_id=record_id,
                step="delete-log-pull",
                status="skipped",
                reason="日志拉取记录不存在",
            )
            return CrudResponseModel(is_success=False, message="日志拉取记录不存在")
        if record.status in cls.ACTIVE_STATUSES:
            cls._log_chain_step(
                query_db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="delete-log-pull",
                status="skipped",
                reason="当前日志拉取任务仍在执行中",
            )
            return CrudResponseModel(is_success=False, message="当前日志拉取任务仍在执行中，暂不能删除")

        try:
            cls._log_chain_step(
                query_db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="delete-log-pull",
                status="requested",
                reason="准备删除日志拉取记录并清理文件",
            )
            cls._delete_record_storage(record, query_db)
            query_db.delete(record)
            cls._add_ticket_event(
                query_db,
                ticket_id=record.ticket_id,
                operator_id=cls._user_id(current_user),
                operator_name=cls._user_name(current_user),
                content="删除日志拉取记录",
                event_data={
                    "record_id": record.id,
                    "storage_mode": record.storage_mode,
                    "storage_path": record.storage_path,
                },
            )
            query_db.commit()
            cls._log_chain_step(
                query_db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="delete-log-pull",
                status="success",
                reason="日志拉取记录已删除",
            )
            return CrudResponseModel(is_success=True, message="日志拉取记录已删除")
        except Exception:
            query_db.rollback()
            raise

    @classmethod
    def reextract_log_pull_services(
        cls,
        query_db: Session,
        record_id: int,
        query: TicketLogPullContentQueryModel,
        current_user: CurrentUserModel,
    ) -> CrudResponseModel:
        """
        按新的时间范围重新截取并更新日志入库内容。
        :param query_db: 数据库会话
        :param record_id: 日志拉取记录ID
        :param query: 日志查看时间范围参数
        :param current_user: 当前登录用户
        :return: 重新截取结果
        """
        record = TicketLogPullDao.get_record_meta_by_id(query_db, record_id)
        if not record:
            cls._log_chain_step(
                query_db,
                ticket_id=None,
                record_id=record_id,
                step="reextract-log-pull",
                status="skipped",
                reason="日志拉取记录不存在",
            )
            return CrudResponseModel(is_success=False, message="日志拉取记录不存在")
        if record.status in cls.ACTIVE_STATUSES:
            cls._log_chain_step(
                query_db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="reextract-log-pull",
                status="skipped",
                reason="当前日志拉取任务仍在执行中",
            )
            return CrudResponseModel(is_success=False, message="当前日志拉取任务仍在执行中，暂不能重新截取")

        begin_time, end_time = cls._resolve_view_log_time_range(query)
        if not begin_time or not end_time:
            cls._log_chain_step(
                query_db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="reextract-log-pull",
                status="skipped",
                reason="重新截取时日志时间范围必填",
            )
            return CrudResponseModel(is_success=False, message="重新截取时日志时间范围必填")
        if begin_time > end_time:
            cls._log_chain_step(
                query_db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="reextract-log-pull",
                status="skipped",
                reason="开始时间不能晚于结束时间",
            )
            return CrudResponseModel(is_success=False, message="重新截取时开始时间不能晚于结束时间")

        archive_path, should_cleanup = cls._resolve_archive_source_for_view(record, query_db)
        if not archive_path:
            cls._log_chain_step(
                query_db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="reextract-log-pull",
                status="skipped",
                reason="当前记录没有可用压缩包",
            )
            return CrudResponseModel(is_success=False, message="当前记录没有可用的压缩包文件，无法重新截取")

        try:
            content_result = cls._extract_archive_content(
                record,
                archive_path,
                query_db,
                begin_time=begin_time,
                end_time=end_time,
            )
            now = datetime.now()
            TicketLogPullDao.update_record(
                query_db,
                record.id,
                {
                    "log_begin_time": begin_time,
                    "log_end_time": end_time,
                    "status": TicketLogPullStatus.SUCCESS.value,
                    "status_desc": "日志已按当前时间范围重新截取",
                    "is_error": False,
                    "error_message": None,
                    "exception_detail": None,
                    "archive_entry_count": content_result["archive_entry_count"],
                    "matched_entry_count": content_result["matched_entry_count"],
                    "content_char_count": content_result["content_char_count"],
                    "content_truncated": content_result["content_truncated"],
                    "compressed_content": content_result["compressed_content"],
                    "content_summary": content_result["content_summary"],
                    "finished_at": now,
                    "update_by": cls._user_name(current_user),
                    "update_time": now,
                },
            )
            cls._add_ticket_event(
                query_db,
                ticket_id=record.ticket_id,
                operator_id=cls._user_id(current_user),
                operator_name=cls._user_name(current_user),
                content="重新截取日志内容",
                event_data={
                    "record_id": record.id,
                    "view_begin_time": begin_time,
                    "view_end_time": end_time,
                    "matched_entry_count": content_result["matched_entry_count"],
                    "archive_entry_count": content_result["archive_entry_count"],
                },
            )
            cls._log_chain_step(
                query_db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="reextract-log-pull",
                status="success",
                reason="重新截取完成",
                detail={
                    "matchedEntryCount": content_result["matched_entry_count"],
                    "archiveEntryCount": content_result["archive_entry_count"],
                },
            )
            query_db.commit()
            return CrudResponseModel(is_success=True, message="日志已按当前时间范围重新截取")
        except Exception:
            query_db.rollback()
            raise
        finally:
            if should_cleanup and archive_path:
                try:
                    archive_path.unlink(missing_ok=True)
                except Exception:
                    logger.warning(f"删除重新截取产生的临时文件失败: {archive_path}")

    @classmethod
    def _normalize_pull_identity(cls, raw_identity: dict[str, Any]) -> str:
        """
        归一化影响日志内容的拉取参数签名，忽略通知和自动 AI 等自动化元数据。
        :param raw_identity: 原始拉取参数字典
        :return: 稳定可比较的签名字符串
        """
        normalized: dict[str, Any] = {}
        for key in sorted(raw_identity):
            value = raw_identity.get(key)
            if isinstance(value, datetime):
                normalized[key] = value.replace(microsecond=0).isoformat(sep=" ")
            elif isinstance(value, date):
                normalized[key] = value.isoformat()
            elif value in (None, ""):
                normalized[key] = None
            elif isinstance(value, str):
                normalized[key] = value.strip()
            else:
                normalized[key] = value
        return json.dumps(normalized, ensure_ascii=False, sort_keys=True)

    @classmethod
    def _build_pull_identity_from_payload(cls, payload: TicketLogPullCreateModel) -> str:
        """
        基于创建参数生成拉取签名，用于自动化去重。
        :param payload: 拉取创建模型
        :return: 当前请求的参数签名
        """
        log_begin_time, log_end_time = cls._resolve_log_time_range(payload)
        raw_identity = {
            "environment": str(payload.environment or "").strip() or None,
            "vendorId": int(payload.vendor_id),
            "storeId": str(payload.store_id or "").strip(),
            "posNo": int(payload.pos_no),
            "commandDataType": int(payload.command_data_type or 1),
            "modifyTime": payload.modify_time,
            "path": payload.path,
            "fileMaxSize": cls._parse_positive_int(payload.file_max_size, 500),
            "zipMaxSize": cls._parse_positive_int(payload.zip_max_size, 500),
            "logBeginTime": log_begin_time,
            "logEndTime": log_end_time,
        }
        return cls._normalize_pull_identity(raw_identity)

    @classmethod
    def _build_pull_identity_from_record(cls, record: TicketLogPullRecord) -> str:
        """
        基于历史成功记录生成拉取签名，供自动化复用时比对。
        :param record: 成功的日志拉取记录
        :return: 历史记录的参数签名
        """
        command_content = (
            dict(record.command_content)
            if isinstance(record.command_content, dict)
            else cls._json_loads(record.command_content, {})
        )
        if not isinstance(command_content, dict):
            command_content = {}
        raw_identity = {
            "environment": str(record.environment or "").strip() or None,
            "vendorId": int(record.vendor_id),
            "storeId": str(record.store_id or "").strip(),
            "posNo": int(record.pos_no),
            "commandDataType": int(record.command_data_type or 1),
            "modifyTime": cls._first_present_value(command_content, "modifyTime", "modify_time"),
            "path": cls._first_present_value(command_content, "path"),
            "fileMaxSize": cls._parse_positive_int(
                cls._first_present_value(command_content, "fileMaxSize", "file_max_size"), 500
            ),
            "zipMaxSize": cls._parse_positive_int(
                cls._first_present_value(command_content, "zipMaxSize", "zip_max_size"), 500
            ),
            "logBeginTime": (
                cls._first_present_value(command_content, "logBeginTime", "log_begin_time") or record.log_begin_time
            ),
            "logEndTime": (
                cls._first_present_value(command_content, "logEndTime", "log_end_time") or record.log_end_time
            ),
        }
        return cls._normalize_pull_identity(raw_identity)

    @classmethod
    def find_matching_success_record(
        cls, query_db: Session, ticket_id: int, payload: TicketLogPullCreateModel
    ) -> TicketLogPullRecord | None:
        """
        查询相同拉取参数下最近一条成功记录，供自动化跳过重复拉取。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :param payload: 当前拉取参数
        :return: 命中的成功记录，未命中返回 None
        """
        target_signature = cls._build_pull_identity_from_payload(payload)
        candidates = TicketLogPullDao.list_success_records_by_pull_identity(
            query_db,
            ticket_id=ticket_id,
            environment=payload.environment,
            vendor_id=int(payload.vendor_id),
            store_id=str(payload.store_id or "").strip(),
            pos_no=int(payload.pos_no),
            command_data_type=int(payload.command_data_type or 1),
        )
        for record in candidates:
            if cls._build_pull_identity_from_record(record) == target_signature:
                return record
        return None

    @classmethod
    def trigger_auto_ai_analysis(
        cls,
        db: Session,
        record_id: int,
        *,
        force_enabled: bool | None = None,
        condition_override: dict[str, Any] | None = None,
        agent_code_override: str | None = None,
        provider_code_override: str | None = None,
        mcp_enabled_override: bool | None = None,
    ) -> dict[str, Any]:
        """
        触发指定日志记录的自动 AI 分析，并返回结构化结果。
        :param db: 数据库会话
        :param record_id: 日志拉取记录ID
        :param force_enabled: 自动化链路传入的场景级自动AI开关；传入时覆盖记录快照中的
            autoAiEnabled（用于复用他人手工创建且未勾选自动AI的成功记录的场景）
        :param condition_override: 自动化链路传入的自动AI条件；传入时覆盖记录快照中的条件
        :param agent_code_override: 自动化链路传入的 Agent 编码；传入时覆盖记录快照中的编码
        :param provider_code_override: 自动化链路传入的 Provider 编码；传入时覆盖记录快照中的编码
        :param mcp_enabled_override: 自动化链路传入的 MCP 自助取证开关；传入时覆盖记录快照中的
            aiMcpEnabled（与 force_enabled 同场景：复用记录时以本次自动化配置为准）
        :return: 自动 AI 处理结果摘要
        """
        return cls._trigger_auto_ai_analysis(
            db,
            record_id,
            force_enabled=force_enabled,
            condition_override=condition_override,
            agent_code_override=agent_code_override,
            provider_code_override=provider_code_override,
            mcp_enabled_override=mcp_enabled_override,
        )

    @classmethod
    def create_log_pull_services(
        cls,
        query_db: Session,
        ticket_id: int | None,
        payload: TicketLogPullCreateModel,
        current_user: CurrentUserModel,
        *,
        pull_source: str = "manual",
        pull_source_scene: str | None = None,
        diagnosis_task_id: str | None = None,
    ) -> CrudResponseModel:
        """
        创建日志拉取记录并触发后台执行。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID，允许为空表示独立管理记录
        :param payload: 日志拉取参数
        :param current_user: 当前登录用户
        :param pull_source: 拉取来源，manual 人工创建（默认），automation 自动化链路创建
        :param pull_source_scene: 自动拉取触发场景（manual_create/ai_self_service 等，详见枚举）
        :param diagnosis_task_id: 发起拉取的AI分析任务ID（ai_self_service 场景回填，审计追溯用）
        :return: 创建结果
        """
        resolved_ticket_id = ticket_id if ticket_id is not None else payload.ticket_id
        ticket = TicketDao.get_ticket_by_id_sync(query_db, resolved_ticket_id) if resolved_ticket_id else None
        if resolved_ticket_id and not ticket:
            cls._log_chain_step(
                query_db,
                ticket_id=resolved_ticket_id,
                record_id=None,
                step="create-log-pull",
                status="skipped",
                reason="工单不存在",
            )
            return CrudResponseModel(is_success=False, message="工单不存在")

        storage_config = cls._get_storage_config_dict(query_db)
        storage_mode = str(payload.storage_mode or storage_config.get("mode") or "local").strip().lower()
        if storage_mode not in {"local", "ftp"}:
            storage_mode = "local"
        now = datetime.now()
        command_content = cls._build_command_content(payload)
        log_begin_time, log_end_time = cls._resolve_log_time_range(payload)
        has_explicit_range = cls._has_explicit_log_time_range(payload)
        if has_explicit_range and (not log_begin_time or not log_end_time):
            cls._log_chain_step(
                query_db,
                ticket_id=resolved_ticket_id,
                record_id=None,
                step="create-log-pull",
                status="skipped",
                reason="日志时间范围填写不完整",
            )
            return CrudResponseModel(is_success=False, message="日志时间范围填写不完整")
        if log_begin_time and log_end_time and log_begin_time > log_end_time:
            cls._log_chain_step(
                query_db,
                ticket_id=resolved_ticket_id,
                record_id=None,
                step="create-log-pull",
                status="skipped",
                reason="日志开始时间不能晚于结束时间",
            )
            return CrudResponseModel(is_success=False, message="日志开始时间不能晚于结束时间")

        # 校验门店：store_id 不能为空，否则传给外部接口必然失败
        resolved_store_id = str(payload.store_id or "").strip()
        if not resolved_store_id:
            cls._log_chain_step(
                query_db,
                ticket_id=resolved_ticket_id,
                record_id=None,
                step="create-log-pull",
                status="skipped",
                reason="门店（storeId）不能为空，请输入正确的 org_no",
            )
            return CrudResponseModel(is_success=False, message="门店（storeId）不能为空，请输入正确的 org_no")

        try:
            record = TicketLogPullDao.add_record(
                query_db,
                TicketLogPullRecord(
                    ticket_id=resolved_ticket_id,
                    environment=str(payload.environment or "").strip() or None,
                    vendor_id=payload.vendor_id,
                    store_id=payload.store_id,
                    pos_no=payload.pos_no,
                    command_type=1,
                    command_data_type=payload.command_data_type,
                    command_content=command_content,
                    log_begin_time=log_begin_time if has_explicit_range else None,
                    log_end_time=log_end_time if has_explicit_range else None,
                    storage_mode=storage_mode,
                    status=TicketLogPullStatus.CREATED.value,
                    status_desc="已创建，等待后台执行",
                    pull_source=str(pull_source or "manual").strip() or "manual",
                    pull_source_scene=str(pull_source_scene or "").strip() or None,
                    diagnosis_task_id=str(diagnosis_task_id or "").strip() or None,
                    is_error=False,
                    create_by=cls._user_name(current_user),
                    update_by=cls._user_name(current_user),
                    create_time=now,
                    update_time=now,
                ),
            )
            cls._add_ticket_event(
                query_db,
                ticket_id=resolved_ticket_id,
                operator_id=cls._user_id(current_user),
                operator_name=cls._user_name(current_user),
                content="提交日志拉取申请",
                event_data={
                    "record_id": record.id,
                    "vendor_id": payload.vendor_id,
                    "store_id": payload.store_id,
                    "pos_no": payload.pos_no,
                    "command_data_type": payload.command_data_type,
                    "storage_mode": storage_mode,
                    "log_begin_time": log_begin_time,
                    "log_end_time": log_end_time,
                    "auto_ai_enabled": bool(payload.auto_ai_enabled),
                    "ai_agent_code": str(payload.ai_agent_code or "").strip() or None,
                    "ai_provider_code": str(payload.ai_provider_code or "").strip() or None,
                },
            )
            cls._log_chain_step(
                query_db,
                ticket_id=resolved_ticket_id,
                record_id=record.id,
                step="create-log-pull",
                status="created",
                reason="日志拉取记录已创建，等待后台执行",
                detail={
                    "vendorId": payload.vendor_id,
                    "storeId": payload.store_id,
                    "posNo": payload.pos_no,
                    "commandDataType": payload.command_data_type,
                },
            )
            query_db.commit()
            cls.queue_record(record.id)
            cls._log_chain_step(
                query_db,
                ticket_id=resolved_ticket_id,
                record_id=record.id,
                step="create-log-pull",
                status="queued",
                reason="后台任务已入队",
            )
            return CrudResponseModel(
                is_success=True,
                message="日志拉取任务已提交",
                result=CamelCaseUtil.transform_result(record),
            )
        except Exception:
            query_db.rollback()
            raise

    @classmethod
    def list_log_pull_records_services(cls, query_db: Session, query: TicketLogPullQueryModel):
        """
        查询工单日志拉取记录列表。
        :param query_db: 数据库会话
        :param query: 查询参数
        :return: 分页结果
        """
        result = TicketLogPullDao.list_ticket_records(query_db, query)
        if query.is_page:
            result.rows = [cls._to_record_list_item(row) for row in result.rows]
            return result
        return [cls._to_record_list_item(row) for row in result]

    @classmethod
    def list_log_pull_management_records_services(cls, query_db: Session, query: TicketLogPullQueryModel):
        """
        查询日志拉取管理页记录。

        环境筛选按「分组 key / 分组:子环境 / 该分组下的历史子环境 key」匹配，
        与记录表实际存储口径对齐，避免选了环境却查不到数据。

        :param query_db: 数据库会话
        :param query: 查询参数
        :return: 分页结果或列表
        """
        environment_legacy_values = cls.resolve_environment_legacy_values(query_db, query.environment)
        result = TicketLogPullDao.list_log_pull_records(
            query_db, query, environment_legacy_values=environment_legacy_values
        )
        if query.is_page:
            result.rows = cls._enrich_record_list_items(query_db, result.rows)
            return result
        return cls._enrich_record_list_items(query_db, result)

    @classmethod
    def download_log_pull_file_services(
        cls, query_db: Session, record_id: int, source: str = "auto"
    ) -> tuple[Path | None, bool, str | None]:
        """
        获取日志拉取记录对应的可下载文件。
        :param query_db: 数据库会话
        :param record_id: 日志拉取记录ID
        :param source: 下载来源，auto 优先本服务归档并回退原始地址，service 仅本服务归档，original 仅原始地址
        :return: 文件路径、是否需要清理临时文件、下载文件名
        """
        record = TicketLogPullDao.get_record_meta_by_id(query_db, record_id)
        if not record:
            cls._log_chain_step(
                query_db,
                ticket_id=None,
                record_id=record_id,
                step="download-log-pull",
                status="skipped",
                reason="日志拉取记录不存在",
            )
            return None, False, None
        normalized_source = str(source or "auto").strip().lower()
        if normalized_source not in {"auto", "service", "original"}:
            normalized_source = "auto"
        archive_path, should_cleanup = cls._resolve_archive_source_for_download(
            record, query_db, source=normalized_source
        )
        if not archive_path:
            cls._log_chain_step(
                query_db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="download-log-pull",
                status="skipped",
                reason="没有可下载的归档文件",
                detail={"source": normalized_source},
            )
            return None, False, None
        cls._log_chain_step(
            query_db,
            ticket_id=record.ticket_id,
            record_id=record.id,
            step="download-log-pull",
            status="requested",
            reason="准备下载归档文件",
            detail={"source": normalized_source},
        )
        return archive_path, should_cleanup, cls._build_download_file_name(record, archive_path)

    @classmethod
    def get_log_pull_content_services(
        cls, query_db: Session, record_id: int, query: TicketLogPullContentQueryModel | None = None
    ) -> TicketLogPullContentModel | None:
        """
        获取日志拉取记录中的解压文本内容。
        :param query_db: 数据库会话
        :param record_id: 日志拉取记录ID
        :param query: 查看日志时的时间范围参数
        :return: 日志文本内容
        """
        record = TicketLogPullDao.get_record_by_id(query_db, record_id)
        if not record:
            return None
        text = cls._decompress_text(record.compressed_content)
        content_summary = record.content_summary
        view_begin_time = record.log_begin_time
        view_end_time = record.log_end_time
        view_source = "stored"
        content_char_count = record.content_char_count or len(text)
        content_truncated = bool(record.content_truncated)
        matched_entry_count = record.matched_entry_count or 0
        archive_entry_count = record.archive_entry_count or 0
        view_mode = str(getattr(query, "view_mode", "stored") or "stored").strip().lower()
        if view_mode == "archive":
            archive_path, should_cleanup = cls._resolve_archive_source_for_view(record, query_db)
            requested_range = cls._resolve_view_log_time_range(query) if query else (None, None)
            requested_begin_time, requested_end_time = requested_range
            view_begin_time = requested_begin_time or view_begin_time
            view_end_time = requested_end_time or view_end_time
            if archive_path:
                try:
                    content_result = cls._extract_archive_content(
                        record,
                        archive_path,
                        query_db,
                        begin_time=requested_begin_time,
                        end_time=requested_end_time,
                        return_text=True,
                    )
                    text = str(content_result.get("text") or "")
                    content_summary = content_result["content_summary"]
                    content_char_count = content_result["content_char_count"]
                    content_truncated = content_result["content_truncated"]
                    matched_entry_count = content_result["matched_entry_count"]
                    archive_entry_count = content_result["archive_entry_count"]
                    view_source = "realtime"
                except Exception as exc:
                    logger.warning(f"实时截取日志失败，回退到已入库内容: {exc}")
                    content_summary = cls._build_view_fallback_summary(
                        record.content_summary, "实时截取失败，已回退到入库内容"
                    )
                    view_source = "fallback"
            else:
                content_summary = cls._build_view_fallback_summary(
                    record.content_summary, "归档文件不可用，已返回入库内容"
                )
                view_source = "fallback"
            if should_cleanup and archive_path:
                try:
                    archive_path.unlink(missing_ok=True)
                except Exception:
                    pass
        return TicketLogPullContentModel(
            record_id=record.id,
            view_begin_time=view_begin_time,
            view_end_time=view_end_time,
            view_source=view_source,
            content_summary=content_summary,
            text=text,
            content_char_count=content_char_count,
            content_truncated=content_truncated,
            matched_entry_count=matched_entry_count,
            archive_entry_count=archive_entry_count,
            storage_path=record.storage_path,
            command_result_url=record.command_result_url,
        )

    @classmethod
    def iter_log_pull_content_stream(
        cls, query_db: Session, record_id: int, query: TicketLogPullContentQueryModel | None = None
    ):
        """
        以 NDJSON 形式流式输出日志内容，避免后端一次性构造完整 JSON 响应。
        :param query_db: 数据库会话
        :param record_id: 日志拉取记录ID
        :param query: 查看日志时的时间范围参数
        :return: NDJSON 字节迭代器
        """
        try:
            record = TicketLogPullDao.get_record_by_id(query_db, record_id)
            if not record:
                yield cls._content_stream_event("error", {"message": "日志拉取记录不存在"})
                return

            command_result_url = record.command_result_url
            view_begin_time = record.log_begin_time
            view_end_time = record.log_end_time
            view_source = "stored"
            view_mode = str(getattr(query, "view_mode", "stored") or "stored").strip().lower()
            meta = {
                "recordId": record.id,
                "viewBeginTime": view_begin_time,
                "viewEndTime": view_end_time,
                "viewSource": view_source,
                "contentSummary": record.content_summary,
                "contentCharCount": record.content_char_count or 0,
                "contentTruncated": bool(record.content_truncated),
                "matchedEntryCount": record.matched_entry_count or 0,
                "archiveEntryCount": record.archive_entry_count or 0,
                "storagePath": record.storage_path,
                "commandResultUrl": command_result_url,
            }

            if view_mode != "archive":
                yield cls._content_stream_event("meta", meta)
                streamed_chars = 0
                for chunk in cls._iter_decompressed_text_chunks(record.compressed_content):
                    streamed_chars += len(chunk)
                    yield cls._content_stream_event("chunk", {"text": chunk})
                meta["contentCharCount"] = record.content_char_count or streamed_chars
                yield cls._content_stream_event("done", meta)
                return

            requested_begin_time, requested_end_time = (
                cls._resolve_view_log_time_range(query) if query else (None, None)
            )
            archive_path, should_cleanup = cls._resolve_archive_source_for_view(record, query_db)
            meta["viewBeginTime"] = requested_begin_time or view_begin_time
            meta["viewEndTime"] = requested_end_time or view_end_time
            if not archive_path:
                meta["viewSource"] = "fallback"
                meta["contentSummary"] = cls._build_view_fallback_summary(
                    record.content_summary, "归档文件不可用，已返回入库内容"
                )
                yield cls._content_stream_event("meta", meta)
                streamed_chars = 0
                for chunk in cls._iter_decompressed_text_chunks(record.compressed_content):
                    streamed_chars += len(chunk)
                    yield cls._content_stream_event("chunk", {"text": chunk})
                meta["contentCharCount"] = record.content_char_count or streamed_chars
                yield cls._content_stream_event("done", meta)
                return

            try:
                yield cls._content_stream_event("meta", {**meta, "viewSource": "realtime"})
                stream_result = yield from cls._iter_archive_content_stream(
                    record,
                    archive_path,
                    query_db,
                    begin_time=requested_begin_time,
                    end_time=requested_end_time,
                )
                final_meta = {
                    **meta,
                    "viewSource": "realtime",
                    "contentSummary": stream_result["content_summary"],
                    "contentCharCount": stream_result["content_char_count"],
                    "contentTruncated": stream_result["content_truncated"],
                    "matchedEntryCount": stream_result["matched_entry_count"],
                    "archiveEntryCount": stream_result["archive_entry_count"],
                }
                yield cls._content_stream_event("done", final_meta)
            finally:
                if should_cleanup and archive_path:
                    archive_path.unlink(missing_ok=True)
        except Exception as exc:
            logger.warning(f"流式读取日志内容失败: record_id={record_id}, error={exc}")
            yield cls._content_stream_event("error", {"message": str(exc)})
        finally:
            gc.collect()

    @classmethod
    async def get_latest_summary_map(cls, query_db: AsyncSession, ticket_ids: list[int]) -> dict[int, dict[str, Any]]:
        """
        查询多个工单的最新日志拉取摘要（异步主方法）。
        :param query_db: 数据库会话
        :param ticket_ids: 工单ID列表
        :return: 以工单ID为键的摘要映射
        """
        latest_map = await TicketLogPullDao.list_latest_records_by_ticket_ids(query_db, ticket_ids)
        return {
            ticket_id: TicketLogPullSummaryModel.model_validate(cls._to_record_summary(record)).model_dump(
                by_alias=True
            )
            for ticket_id, record in latest_map.items()
        }

    @classmethod
    def get_latest_summary_map_sync(cls, query_db: Session, ticket_ids: list[int]) -> dict[int, dict[str, Any]]:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        latest_map = TicketLogPullDao.list_latest_records_by_ticket_ids_sync(query_db, ticket_ids)
        return {
            ticket_id: TicketLogPullSummaryModel.model_validate(cls._to_record_summary(record)).model_dump(
                by_alias=True
            )
            for ticket_id, record in latest_map.items()
        }

    @classmethod
    async def get_latest_summary(cls, query_db: AsyncSession, ticket_id: int) -> dict[str, Any] | None:
        """
        查询单个工单的最新日志拉取摘要（异步主方法）。
        :param query_db: 数据库会话
        :param ticket_id: 工单ID
        :return: 最新摘要
        """
        summary_map = await cls.get_latest_summary_map(query_db, [ticket_id])
        return summary_map.get(ticket_id)

    @classmethod
    def get_latest_summary_sync(cls, query_db: Session, ticket_id: int) -> dict[str, Any] | None:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        summary_map = cls.get_latest_summary_map_sync(query_db, [ticket_id])
        return summary_map.get(ticket_id)

    @classmethod
    def queue_record(cls, record_id: int) -> None:
        """
        将日志拉取记录放入后台线程池执行（提交申请或下载解析阶段）。
        :param record_id: 记录ID
        :return: 无
        """
        with cls._executor_lock:
            if record_id in cls._active_record_ids:
                return
            cls._active_record_ids.add(record_id)
            executor = cls._executor
        executor.submit(cls._run_record, record_id)

    @classmethod
    def apply_executor_max_workers(cls, max_workers: int) -> bool:
        """
        按配置动态调整日志拉取线程池并发数。
        ThreadPoolExecutor 创建后无法修改 max_workers，因此并发数变化时重建线程池；
        已在运行的任务由旧线程池继续执行完毕，新任务投递到新线程池，二者共享 _active_record_ids 去重。
        :param max_workers: 新的最大并发数
        :return: 是否发生了线程池重建
        """
        normalized = min(max(cls._parse_positive_int(max_workers, 2), 1), 20)
        with cls._executor_lock:
            if normalized == cls._executor_max_workers:
                return False
            old_executor = cls._executor
            cls._executor = ThreadPoolExecutor(
                max_workers=normalized, thread_name_prefix="ticket-log-pull"
            )
            cls._executor_max_workers = normalized
        # 旧线程池不再接收新任务，触发其在线程空闲时自动回收资源。
        old_executor.shutdown(wait=False, cancel_futures=False)
        logger.info(
            f"日志拉取线程池并发数已调整: {cls._executor_max_workers} "
            f"(旧线程池已停止接收新任务，运行中任务继续执行)"
        )
        return True

    @classmethod
    def resume_pending_records(cls) -> None:
        """
        服务启动后处理未完成的日志拉取记录。
        下载/解析中断（线程丢失）的记录清理为失败；已提交申请等待结果的记录保留，由后台周期任务接管继续探测。
        :return: 无
        """
        with SessionLocal() as db:
            records = TicketLogPullDao.list_recoverable_records(db, cls.ACTIVE_STATUSES)
            now = datetime.now()
            for record in records:
                if record.status in {
                    TicketLogPullStatus.DOWNLOADING.value,
                    TicketLogPullStatus.PROCESSING.value,
                }:
                    cls._fail_record(
                        db,
                        record.id,
                        status=TicketLogPullStatus.FAILED.value,
                        status_desc="服务重启前下载/解析中断，已清理为失败，可重新拉取",
                        error_message="服务重启前下载/解析中断，已清理为失败，可重新拉取",
                    )
                    cls._add_ticket_event(
                        db,
                        ticket_id=record.ticket_id,
                        operator_id=None,
                        operator_name="system",
                        content="日志拉取任务因服务重启中断清理为失败",
                        event_data={"record_id": record.id, "status": record.status, "cleaned_at": now.isoformat()},
                    )
            if records:
                db.commit()

    @classmethod
    def _run_record(cls, record_id: int) -> None:
        """
        在线程池中执行单条日志拉取记录，按当前状态调度到对应的处理阶段。
        :param record_id: 记录ID
        :return: 无
        """
        observation = get_task_memory_observer().start(
            {
                "task_id": record_id,
                "task_key": "ticket_log_pull",
                "task_family": "ticket_log_pull",
                "queue_name": "ticket-log-pull",
                "owner_type": "ticket",
                "trigger_type": "background",
            }
        )
        status = "success"
        try:
            with SessionLocal() as db:
                # 仅读取状态用于阶段分发，轻量查询避免提前加载压缩正文；
                # 各处理阶段内部会按需重新获取完整记录。
                record = TicketLogPullDao.get_record_meta_by_id(db, record_id)
                if not record:
                    return
                if record.status in {
                    TicketLogPullStatus.CREATED.value,
                    TicketLogPullStatus.SUBMITTING.value,
                }:
                    cls._process_submit(db, record_id)
                elif record.status in {
                    TicketLogPullStatus.DOWNLOADING.value,
                    TicketLogPullStatus.PROCESSING.value,
                }:
                    cls._process_download(db, record_id)
        except Exception as exc:
            status = "failed"
            logger.exception(f"日志拉取记录执行失败: record_id={record_id}, error={exc}")
        finally:
            with cls._executor_lock:
                cls._active_record_ids.discard(record_id)
            get_task_memory_observer().finish(
                {
                    "task_id": record_id,
                    "task_key": "ticket_log_pull",
                    "task_family": "ticket_log_pull",
                    "queue_name": "ticket-log-pull",
                    "owner_type": "ticket",
                    "trigger_type": "background",
                },
                observation,
                status,
            )
            gc.collect()

    @classmethod
    def _extract_record_automation_snapshot(cls, record: TicketLogPullRecord | dict[str, Any] | Any) -> dict[str, Any]:
        """
        提取日志记录中的内部自动化快照。
        :param record: 日志记录或命令内容
        :return: 自动化快照字典
        """
        command_content = record.command_content if hasattr(record, "command_content") else record
        if not isinstance(command_content, dict):
            command_content = cls._json_loads(command_content, {})
        if not isinstance(command_content, dict):
            return {}
        automation_snapshot = command_content.get("_automation")
        return dict(automation_snapshot) if isinstance(automation_snapshot, dict) else {}

    @classmethod
    def is_auto_created_record(cls, record: TicketLogPullRecord | dict[str, Any] | Any) -> bool:
        """
        判断日志记录是否由自动化链路自动创建。
        :param record: 日志记录或命令内容
        :return: 是否自动创建
        """
        automation_snapshot = cls._extract_record_automation_snapshot(record)
        return bool(automation_snapshot.get("autoCreated"))

    @classmethod
    def _cancel_record_by_stop_condition(
        cls,
        db: Session,
        record: TicketLogPullRecord,
        *,
        ticket_status: str,
        reason: str,
        operator_name: str,
        operator_id: int | None,
        trigger_source: str,
    ) -> bool:
        """
        将命中停止条件的自动日志记录标记为已取消。
        :param db: 数据库会话
        :param record: 日志拉取记录
        :param ticket_status: 当前工单状态
        :param reason: 取消原因
        :param operator_name: 操作人名称
        :param operator_id: 操作人ID
        :param trigger_source: 触发来源
        :return: 是否完成取消
        """
        if record.status not in cls.ACTIVE_STATUSES:
            return False
        now = datetime.now()
        status_desc = "工单状态命中自动拉日志停止条件，已自动停止"
        TicketLogPullDao.update_record(
            db,
            record.id,
            {
                "status": TicketLogPullStatus.CANCELLED.value,
                "status_desc": status_desc,
                "is_error": False,
                "update_by": operator_name,
                "update_time": now,
                "finished_at": now,
            },
        )
        if record.ticket_id:
            cls._add_ticket_event(
                db,
                ticket_id=record.ticket_id,
                operator_id=operator_id,
                operator_name=operator_name,
                content="工单状态命中自动拉日志停止条件，已停止自动日志拉取",
                event_data={
                    "record_id": record.id,
                    "status": record.status,
                    "ticket_status": ticket_status,
                    "stopped_at": now.isoformat(),
                    "reason": reason,
                    "trigger_source": trigger_source,
                },
            )
        cls._log_chain_step(
            db,
            ticket_id=record.ticket_id,
            record_id=record.id,
            step="stop-log-pull",
            status="cancelled",
            reason=reason,
            detail={
                "ticketStatus": ticket_status,
                "triggerSource": trigger_source,
                "autoCreated": True,
            },
        )
        return True

    @classmethod
    def cancel_auto_created_active_records_by_ticket_status(
        cls,
        db: Session,
        *,
        ticket_id: int,
        ticket_status: str | None,
        operator_name: str,
        operator_id: int | None = None,
        config: dict[str, Any] | None = None,
        trigger_source: str = "ticket_status",
    ) -> dict[str, Any]:
        """
        当工单状态命中停止条件时，批量停止仍在运行中的自动日志任务。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param ticket_status: 当前工单状态
        :param operator_name: 操作人名称
        :param operator_id: 操作人ID
        :param config: 已加载的同步配置
        :param trigger_source: 触发来源
        :return: 取消结果摘要
        """
        stop_context = TicketSyncConfigService.match_auto_log_pull_stop_condition(ticket_status, config)
        condition = stop_context.get("condition", {}) if isinstance(stop_context, dict) else {}
        if not stop_context.get("matched") or not bool(condition.get("cancelActiveRecords")):
            return {"matched": bool(stop_context.get("matched")), "cancelledRecordIds": []}
        active_records = TicketLogPullDao.list_active_records_by_ticket_id(db, ticket_id, cls.ACTIVE_STATUSES)
        cancelled_record_ids: list[int] = []
        for record in active_records:
            if not cls.is_auto_created_record(record):
                continue
            cancelled = cls._cancel_record_by_stop_condition(
                db,
                record,
                ticket_status=str(stop_context.get("ticketStatus") or ticket_status or "").strip(),
                reason=str(stop_context.get("reason") or "工单状态命中自动拉日志停止条件"),
                operator_name=operator_name,
                operator_id=operator_id,
                trigger_source=trigger_source,
            )
            if cancelled:
                cancelled_record_ids.append(record.id)
        if cancelled_record_ids:
            db.commit()
        return {
            "matched": bool(stop_context.get("matched")),
            "cancelledRecordIds": cancelled_record_ids,
        }

    @classmethod
    def cancel_record_if_stop_condition_hit(
        cls,
        db: Session,
        record: TicketLogPullRecord,
        *,
        config: dict[str, Any] | None = None,
        operator_name: str = "system",
        operator_id: int | None = None,
        trigger_source: str = "scan_pending_records",
    ) -> bool:
        """
        检查单条活动日志记录是否应因工单状态命中停止条件而被取消。
        :param db: 数据库会话
        :param record: 日志拉取记录
        :param config: 已加载的同步配置
        :param operator_name: 操作人名称
        :param operator_id: 操作人ID
        :param trigger_source: 触发来源
        :return: 是否已取消
        """
        if not record.ticket_id or record.status not in cls.ACTIVE_STATUSES or not cls.is_auto_created_record(record):
            return False
        ticket = TicketDao.get_ticket_by_id_sync(db, record.ticket_id)
        if not ticket:
            return False
        stop_context = TicketSyncConfigService.match_auto_log_pull_stop_condition(ticket.status, config)
        condition = stop_context.get("condition", {}) if isinstance(stop_context, dict) else {}
        if not stop_context.get("matched") or not bool(condition.get("cancelActiveRecords")):
            return False
        return cls._cancel_record_by_stop_condition(
            db,
            record,
            ticket_status=str(ticket.status or "").strip(),
            reason=str(stop_context.get("reason") or "工单状态命中自动拉日志停止条件"),
            operator_name=operator_name,
            operator_id=operator_id,
            trigger_source=trigger_source,
        )

    @classmethod
    def scan_pending_records(cls, db: Session) -> dict[str, int]:
        """
        后台周期任务入口：扫描待处理的日志拉取记录。
        1. created 兜底：投递到线程池提交外部申请；
        2. submitting/polling 超时：标记为轮询超时失败；
        3. submitting/polling 未超时：单次探测外部平台，命中可下载结果则投递下载解析。
        4. 命中自动拉日志停止条件的自动记录：直接取消，不再继续拉取。
        :param db: 数据库会话
        :return: 扫描摘要
        """
        summary = {
            "scanned": 0,
            "submitted": 0,
            "expired": 0,
            "failed": 0,
            "downloading": 0,
            "pending": 0,
            "cancelled": 0,
        }
        try:
            now = datetime.now()
            sync_config = TicketSyncConfigService.load_sync_config_sync(db)
            created_records = TicketLogPullDao.list_created_records(db, 100)
            for record in created_records:
                if cls.cancel_record_if_stop_condition_hit(db, record, config=sync_config):
                    summary["cancelled"] += 1
                    continue
                cls.queue_record(record.id)
                # 只需要确认状态是否离开 created，使用轻量查询避免加载压缩正文。
                current = TicketLogPullDao.get_record_meta_by_id(db, record.id)
                if current is not None and current.status != TicketLogPullStatus.CREATED.value:
                    summary["submitted"] += 1

            expired_records = TicketLogPullDao.list_expired_polling_records(
                db,
                now,
                [TicketLogPullStatus.SUBMITTING.value, TicketLogPullStatus.POLLING.value],
            )
            for record in expired_records:
                if cls.cancel_record_if_stop_condition_hit(db, record, config=sync_config):
                    summary["cancelled"] += 1
                    continue
                cls._fail_record(
                    db,
                    record.id,
                    status=TicketLogPullStatus.FAILED.value,
                    status_desc="轮询外部平台超时",
                    error_message="在配置的超时时间内未获取到日志拉取结果",
                )
                cls._add_ticket_event(
                    db,
                    ticket_id=record.ticket_id,
                    operator_id=None,
                    operator_name="system",
                    content="日志拉取轮询外部平台超时",
                    event_data={"record_id": record.id, "finished_at": now.isoformat()},
                )
                cls._log_chain_step(
                    db,
                    ticket_id=record.ticket_id,
                    record_id=record.id,
                    step="poll-external",
                    status="timeout",
                    reason="在配置超时时间内未获取到结果",
                )
                summary["expired"] += 1

            pending_records = TicketLogPullDao.list_polling_records(
                db,
                [TicketLogPullStatus.SUBMITTING.value, TicketLogPullStatus.POLLING.value],
                200,
            )
            for record in pending_records:
                if cls.cancel_record_if_stop_condition_hit(db, record, config=sync_config):
                    summary["cancelled"] += 1
                    continue
                summary["scanned"] += 1
                probe = cls._probe_external_status(db, record)
                if probe == "matched":
                    summary["downloading"] += 1
                    cls.queue_record(record.id)
                elif probe == "failed":
                    summary["failed"] += 1
                else:
                    summary["pending"] += 1
            db.commit()
        except Exception as exc:
            db.rollback()
            logger.exception(f"日志拉取周期扫描异常: {exc}")
        return summary

    @classmethod
    def stop_log_pull_services(cls, db: Session, record_id: int, current_user: CurrentUserModel) -> CrudResponseModel:
        """
        停止指定的日志拉取记录（协作式取消，在下次检查点生效，保留已有进度）。
        :param db: 数据库会话
        :param record_id: 记录ID
        :param current_user: 当前登录用户
        :return: 操作结果
        """
        record = TicketLogPullDao.get_record_meta_by_id(db, record_id)
        if not record:
            return CrudResponseModel(is_success=False, message="日志拉取记录不存在")
        if record.status not in cls.ACTIVE_STATUSES:
            return CrudResponseModel(is_success=False, message=f"当前状态({record.status})不允许停止")
        now = datetime.now()
        TicketLogPullDao.update_record(
            db,
            record_id,
            {
                "status": TicketLogPullStatus.CANCELLED.value,
                "status_desc": "已标记停止",
                "is_error": False,
                "update_by": cls._user_name(current_user),
                "update_time": now,
            },
        )
        cls._add_ticket_event(
            db,
            ticket_id=record.ticket_id,
            operator_id=cls._user_id(current_user),
            operator_name=cls._user_name(current_user),
            content="日志拉取任务已停止",
            event_data={"record_id": record.id, "status": record.status, "stopped_at": now.isoformat()},
        )
        db.commit()
        if getattr(record, "pull_source_scene", None) == "feishu_command":
            reply_log_pull_result(record_id)
        return CrudResponseModel(
            is_success=True,
            message="已请求停止任务",
            result={"recordId": record_id, "status": TicketLogPullStatus.CANCELLED.value},
        )

    @classmethod
    def _process_submit(cls, db: Session, record_id: int) -> None:
        """
        提交申请阶段：幂等检查外部列表，未命中则提交外部申请，命中则直接进入下载解析。
        :param db: 数据库会话
        :param record_id: 记录ID
        :return: 无
        """
        record = TicketLogPullDao.get_record_meta_by_id(db, record_id)
        if not record:
            return
        if record.status not in {
            TicketLogPullStatus.CREATED.value,
            TicketLogPullStatus.SUBMITTING.value,
        }:
            return
        try:
            rows = cls._fetch_external_rows(db, record)
            matched_row = cls._match_external_row(record, rows)
            if matched_row:
                external_status = int(matched_row.get("commandStatus") or 0)
                command_result_url = cls._extract_command_result_url(matched_row.get("commandResult"))
                if external_status == 2:
                    cls._fail_record(
                        db,
                        record_id,
                        status=TicketLogPullStatus.FAILED.value,
                        status_desc="外部平台日志拉取失败",
                        error_message=str(matched_row.get("errorMsg") or "外部平台返回失败"),
                    )
                    cls._add_ticket_event(
                        db,
                        ticket_id=record.ticket_id,
                        operator_id=None,
                        operator_name="system",
                        content="外部平台日志拉取失败",
                        event_data={"record_id": record.id, "error_message": matched_row.get("errorMsg")},
                    )
                    cls._notify_log_pull_record(
                        db,
                        record,
                        status="failed",
                        message="外部平台日志拉取失败",
                        detail=f"record_id={record.id}, error={matched_row.get('errorMsg')}",
                    )
                    db.commit()
                    return
                if external_status == 1 and command_result_url:
                    cls._update_status(
                        db,
                        record_id,
                        status=TicketLogPullStatus.DOWNLOADING.value,
                        status_desc="已匹配到外部平台结果，正在下载日志压缩包",
                        is_error=False,
                        update_by="system",
                        last_polled_at=datetime.now(),
                        external_command_id=matched_row.get("id"),
                        external_serial_number=matched_row.get("serialNumber"),
                        external_command_status=external_status,
                        external_command_status_desc=matched_row.get("commandStatusDesc"),
                        command_result_url=command_result_url,
                        source_created_at=cls._parse_external_datetime(matched_row),
                    )
                    record = TicketLogPullDao.get_record_meta_by_id(db, record_id)
                    if record is None:
                        return
                    cls._process_download(db, record_id)
                    return
            if record.status == TicketLogPullStatus.CREATED.value:
                cls._update_status(
                    db,
                    record_id,
                    status=TicketLogPullStatus.SUBMITTING.value,
                    status_desc="正在提交外部日志拉取申请",
                    is_error=False,
                    update_by="system",
                )
            record = TicketLogPullDao.get_record_meta_by_id(db, record_id)
            if record is None:
                return
            cls._submit_external_request(db, record)
        except Exception as exc:
            logger.exception(exc)
            try:
                cls._exception_record(
                    db,
                    record_id,
                    status_desc="日志拉取提交申请异常",
                    error_message=str(exc) or exc.__class__.__name__,
                    exception_detail=traceback.format_exc(),
                )
            except Exception:
                db.rollback()
            cls._maybe_converge_auto_ai_after_failure(db, record_id, str(exc) or exc.__class__.__name__)

    @classmethod
    def _probe_external_status(cls, db: Session, record: TicketLogPullRecord) -> str:
        """
        单次探测外部平台列表接口，返回 matched / failed / pending。
        :param db: 数据库会话
        :param record: 日志拉取记录
        :return: 探测结果
        """
        rows = cls._fetch_external_rows(db, record)
        matched_row = cls._match_external_row(record, rows)
        now = datetime.now()
        if not matched_row:
            TicketLogPullDao.update_record(
                db,
                record.id,
                {
                    "last_polled_at": now,
                    "status_desc": "已提交申请，轮询外部平台处理中",
                    "update_by": "system",
                    "update_time": now,
                },
            )
            db.commit()
            return "pending"
        external_status = int(matched_row.get("commandStatus") or 0)
        if external_status == 1:
            cls._update_status(
                db,
                record.id,
                status=TicketLogPullStatus.DOWNLOADING.value,
                status_desc="已匹配到外部平台结果，正在下载日志压缩包",
                is_error=False,
                update_by="system",
                last_polled_at=now,
                external_command_id=matched_row.get("id"),
                external_serial_number=matched_row.get("serialNumber"),
                external_command_status=external_status,
                external_command_status_desc=matched_row.get("commandStatusDesc"),
                command_result_url=cls._extract_command_result_url(matched_row.get("commandResult")),
                source_created_at=cls._parse_external_datetime(matched_row),
            )
            cls._log_chain_step(
                db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="poll-external",
                status="matched",
                reason="外部平台已生成可下载结果",
                detail={"externalStatus": external_status, "serialNumber": matched_row.get("serialNumber")},
            )
            return "matched"
        if external_status == 2:
            cls._fail_record(
                db,
                record.id,
                status=TicketLogPullStatus.FAILED.value,
                status_desc="外部平台日志拉取失败",
                error_message=str(matched_row.get("errorMsg") or "外部平台返回失败"),
            )
            cls._add_ticket_event(
                db,
                ticket_id=record.ticket_id,
                operator_id=None,
                operator_name="system",
                content="外部平台日志拉取失败",
                event_data={"record_id": record.id, "error_message": matched_row.get("errorMsg")},
            )
            cls._notify_log_pull_record(
                db,
                record,
                status="failed",
                message="外部平台日志拉取失败",
                detail=f"record_id={record.id}, error={matched_row.get('errorMsg')}",
            )
            cls._log_chain_step(
                db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="poll-external",
                status="failed",
                reason="外部平台返回失败",
                detail={"errorMessage": matched_row.get("errorMsg")},
            )
            return "failed"
        TicketLogPullDao.update_record(
            db,
            record.id,
            {
                "external_command_id": matched_row.get("id"),
                "external_serial_number": matched_row.get("serialNumber"),
                "external_command_status": external_status,
                "external_command_status_desc": matched_row.get("commandStatusDesc"),
                "last_polled_at": now,
                "update_by": "system",
                "update_time": now,
            },
        )
        db.commit()
        return "pending"

    @classmethod
    def _process_download(cls, db: Session, record_id: int) -> None:
        """
        下载解析阶段：下载压缩包、归档、按时间范围截取入库、后处理并触发 AI。
        协作式取消：下载前、解析前检查记录是否被标记为 CANCELLED，是则清理临时文件直接返回。
        下载分流（方案B，2026-11-17）：AI 自助场景（ai_self_service）在服务端照常
        下载的同时，额外把下载旁路分发给 Agent 落 AI 任务工作区 evidence 目录；
        派发为 best-effort 旁路（fire-and-forget，异常全吞），不影响本链路任何状态。
        :param db: 数据库会话
        :param record_id: 记录ID
        :return: 无
        """
        record = TicketLogPullDao.get_record_meta_by_id(db, record_id)
        if not record or record.status == TicketLogPullStatus.SUCCESS.value:
            return

        # AI 自助场景下载分流给 Agent（Web 手工/自动化链路条件不满足直接跳过）
        TicketLogPullAgentDispatchService.dispatch_download_to_agent(db, record_id)

        temp_file_path: Path | None = None
        try:
            has_log_time_range = bool(record.log_begin_time or record.log_end_time)
            if record.status == TicketLogPullStatus.CANCELLED.value:
                return
            if record.status != TicketLogPullStatus.DOWNLOADING.value:
                cls._update_status(
                    db,
                    record_id,
                    status=TicketLogPullStatus.DOWNLOADING.value,
                    status_desc="正在下载日志压缩包",
                    is_error=False,
                    update_by="system",
                )
            record = TicketLogPullDao.get_record_meta_by_id(db, record_id)
            if record is None or record.status == TicketLogPullStatus.CANCELLED.value:
                return
            temp_file_path, file_size = cls._download_archive(record, db)
            storage_path = cls._store_archive(record, temp_file_path, db)
            update_kwargs: dict[str, Any] = {
                "download_file_name": temp_file_path.name,
                "download_file_size": file_size,
                "storage_path": storage_path,
            }
            if has_log_time_range:
                record = TicketLogPullDao.get_record_meta_by_id(db, record_id)
                if record is None or record.status == TicketLogPullStatus.CANCELLED.value:
                    return
                cls._update_status(
                    db,
                    record_id,
                    status=TicketLogPullStatus.PROCESSING.value,
                    status_desc="正在解析日志内容并压缩入库",
                    is_error=False,
                    update_by="system",
                    **update_kwargs,
                )
                record = TicketLogPullDao.get_record_meta_by_id(db, record_id)
                if record is None:
                    return
                try:
                    content_result = cls._extract_archive_content(record, temp_file_path, db)
                except TicketLogContentTooLargeError as exc:
                    cls._fail_record(
                        db,
                        record_id,
                        status=TicketLogPullStatus.FAILED.value,
                        status_desc="日志内容超出入库上限",
                        error_message=str(exc),
                    )
                    cls._notify_log_pull_record(
                        db,
                        record,
                        status="failed",
                        message="日志内容超出入库上限",
                        detail=f"record_id={record.id}, error={exc}",
                    )
                    return
                success_desc = "日志拉取完成"
                if record.command_data_type == TicketLogDataType.DB.value:
                    success_desc = "DB 拉取完成"
                elif content_result["matched_entry_count"] == 0:
                    success_desc = "日志拉取完成，未匹配到时间范围内日志"
                # 条件写入：记录在下载/解析期间被人工置为 CANCELLED 时放弃覆盖，不再触发 AI
                status_written = cls._update_record_if_not_terminal(
                    db,
                    record_id,
                    {
                        "status": TicketLogPullStatus.SUCCESS.value,
                        "status_desc": success_desc,
                        "is_error": False,
                        "update_by": "system",
                        "update_time": datetime.now(),
                        "archive_entry_count": content_result["archive_entry_count"],
                        "matched_entry_count": content_result["matched_entry_count"],
                        "content_char_count": content_result["content_char_count"],
                        "content_truncated": content_result["content_truncated"],
                        "compressed_content": content_result["compressed_content"],
                        "content_summary": content_result["content_summary"],
                        "finished_at": datetime.now(),
                        **update_kwargs,
                    },
                )
                if not status_written:
                    logger.info(f"日志拉取记录[{record_id}] 已被终止，放弃写成功状态")
                    return
            else:
                archive_entry_count = cls._count_archive_entries(temp_file_path)
                # 条件写入：记录在下载期间被人工置为 CANCELLED 时放弃覆盖
                status_written = cls._update_record_if_not_terminal(
                    db,
                    record_id,
                    {
                        "status": TicketLogPullStatus.SUCCESS.value,
                        "status_desc": "日志已下载，未截取内容",
                        "is_error": False,
                        "update_by": "system",
                        "update_time": datetime.now(),
                        "archive_entry_count": archive_entry_count,
                        "matched_entry_count": 0,
                        "content_char_count": 0,
                        "content_truncated": False,
                        "compressed_content": None,
                        "content_summary": "日志已下载完成，未截取入库，AI 分析将使用整包压缩文件。",
                        "finished_at": datetime.now(),
                        **update_kwargs,
                    },
                )
                if not status_written:
                    logger.info(f"日志拉取记录[{record_id}] 已被终止，放弃写成功状态")
                    return
            cls._log_chain_step(
                db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="archive-process",
                status="success",
                reason="归档与解析完成" if has_log_time_range else "仅归档完成",
                detail={
                    "storagePath": storage_path,
                    "fileSize": file_size,
                    "hasLogTimeRange": has_log_time_range,
                },
            )
            cls._add_ticket_event(
                db,
                ticket_id=record.ticket_id,
                operator_id=None,
                operator_name="system",
                content="日志拉取完成" if has_log_time_range else "日志已下载，未截取内容",
                event_data={
                    "record_id": record.id,
                    "storage_mode": record.storage_mode,
                    "storage_path": storage_path,
                    "matched_entry_count": content_result["matched_entry_count"] if has_log_time_range else 0,
                    "archive_entry_count": (
                        content_result["archive_entry_count"] if has_log_time_range else archive_entry_count
                    ),
                    "whole_archive": not has_log_time_range,
                },
            )
            try:
                post_process_result = TicketLogPostProcessService.run_after_download(
                    db,
                    record,
                    temp_file_path,
                    cls._get_storage_config_dict(db),
                )
                if post_process_result.get("enabled"):
                    cls._log_chain_step(
                        db,
                        ticket_id=record.ticket_id,
                        record_id=record.id,
                        step="post-download-prepare",
                        status="success" if post_process_result.get("prepared") else "skipped",
                        reason=str(post_process_result.get("message") or "日志下载完成后处理完成"),
                        detail=post_process_result,
                    )
            except Exception as exc:
                logger.warning(f"日志下载完成后处理失败，record_id={record.id}，reason={exc}")
                cls._log_chain_step(
                    db,
                    ticket_id=record.ticket_id,
                    record_id=record.id,
                    step="post-download-prepare",
                    status="failed",
                    reason=str(exc),
                )
            if getattr(record, "pull_source_scene", None) == "feishu_command":
                reply_log_pull_result(record_id)
            cls._notify_log_pull_record(
                db,
                record,
                status="success",
                message="日志拉取已完成" if has_log_time_range else "日志压缩包已下载，未切割入库",
                detail=f"record_id={record.id}, storage_path={storage_path}",
            )
            db.commit()
            cls._trigger_auto_ai_analysis(db, record.id)
        except Exception as exc:
            logger.exception(exc)
            error_message = str(exc) or exc.__class__.__name__
            cls._log_chain_step(
                db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="archive-process",
                status="failed",
                reason=error_message,
            )
            cls._exception_record(
                db,
                record_id,
                status_desc="日志拉取流程执行异常",
                error_message=error_message,
                exception_detail=traceback.format_exc(),
            )
            cls._notify_log_pull_record(
                db,
                record,
                status="failed",
                message="日志拉取流程执行异常",
                detail=f"record_id={record.id}, error={error_message}",
            )
            cls._maybe_converge_auto_ai_after_failure(db, record_id, error_message)
        finally:
            if temp_file_path and temp_file_path.exists():
                try:
                    temp_file_path.unlink()
                except Exception:
                    logger.warning(f"删除临时日志压缩包失败: {temp_file_path}")


    @classmethod
    def _trigger_auto_ai_analysis(
        cls,
        db: Session,
        record_id: int,
        *,
        force_enabled: bool | None = None,
        condition_override: dict[str, Any] | None = None,
        agent_code_override: str | None = None,
        provider_code_override: str | None = None,
        mcp_enabled_override: bool | None = None,
    ) -> dict[str, Any]:
        """
        根据日志拉取记录中的自动化配置触发 AI 分析，并返回结构化结果。
        :param db: 数据库会话
        :param record_id: 日志拉取记录ID
        :param force_enabled: 自动化链路传入的场景级自动AI开关；传入时覆盖记录快照中的 autoAiEnabled
        :param condition_override: 自动化链路传入的自动AI条件；传入时覆盖记录快照中的条件
        :param agent_code_override: 自动化链路传入的 Agent 编码；传入时覆盖记录快照中的编码
        :param provider_code_override: 自动化链路传入的 Provider 编码；传入时覆盖记录快照中的编码
        :param mcp_enabled_override: 自动化链路传入的 MCP 自助取证开关；传入时覆盖记录快照中的 aiMcpEnabled
        :return: 自动 AI 处理结果摘要
        """
        record = TicketLogPullDao.get_record_meta_by_id(db, record_id)
        if not record or not isinstance(record.command_content, dict):
            reason = "缺少可用的命令内容"
            cls._log_chain_step(
                db,
                ticket_id=getattr(record, "ticket_id", None),
                record_id=record_id,
                step="auto-ai",
                status="skipped",
                reason=reason,
            )
            return {"status": "skipped", "reason": reason, "recordId": str(record_id)}
        if not record.ticket_id:
            reason = "未关联工单"
            cls._log_chain_step(
                db,
                ticket_id=None,
                record_id=record_id,
                step="auto-ai",
                status="skipped",
                reason=reason,
            )
            return {"status": "skipped", "reason": reason, "recordId": str(record.id)}
        ticket = TicketDao.get_ticket_by_id_sync(db, record.ticket_id)
        if not ticket:
            reason = "工单不存在"
            logger.warning(f"日志拉取记录[{record_id}] 自动AI触发失败，工单不存在")
            cls._log_chain_step(
                db,
                ticket_id=record.ticket_id,
                record_id=record_id,
                step="auto-ai",
                status="skipped",
                reason=reason,
            )
            return {
                "status": "skipped",
                "reason": reason,
                "recordId": str(record.id),
                "ticketId": str(record.ticket_id),
            }
        version_id = ticket.affected_version_id
        record_notify_config = cls._extract_record_notify_config(record)
        automation = record.command_content.get("_automation")
        if isinstance(automation, dict):
            auto_ai_enabled = bool(automation.get("autoAiEnabled"))
            # MCP 自助取证开关：从自动化快照读取，缺键时默认 False（存量记录行为不变）。
            ai_mcp_enabled = bool(automation.get("aiMcpEnabled"))
            agent_code = str(automation.get("aiAgentCode") or "").strip()
            provider_code = str(automation.get("aiProviderCode") or "").strip()
        else:
            auto_ai_enabled = bool(record.command_content.get("autoAiEnabled"))
            ai_mcp_enabled = bool(record.command_content.get("aiMcpEnabled"))
            agent_code = str(record.command_content.get("aiAgentCode") or "").strip()
            provider_code = str(record.command_content.get("aiProviderCode") or "").strip()
        # 自动化链路传入的覆盖值优先：复用他人手工创建的成功记录时，
        # 开关与 Agent/Provider 以触发本次自动化的场景配置为准，而不是被复用记录自身的快照。
        if force_enabled is not None:
            auto_ai_enabled = bool(force_enabled)
        # MCP 开关覆盖与 force_enabled 同语义：复用他人记录时以本次自动化场景配置为准。
        if mcp_enabled_override is not None:
            ai_mcp_enabled = bool(mcp_enabled_override)
        agent_code = str(agent_code_override or "").strip() or agent_code
        provider_code = str(provider_code_override or "").strip() or provider_code
        if not auto_ai_enabled:
            reason = "未启用自动AI"
            cls._log_chain_step(
                db,
                ticket_id=record.ticket_id,
                record_id=record_id,
                step="auto-ai",
                status="skipped",
                reason=reason,
            )
            return {
                "status": "skipped",
                "reason": reason,
                "recordId": str(record.id),
                "ticketId": str(record.ticket_id),
            }
        # 飞书"拉日志继续分析"指令的待续析标记：存在时用户意图明确，跳过自动AI条件判断。
        pending_resume = record.command_content.get("_pendingResumeCommand") if isinstance(
            record.command_content, dict
        ) else None
        # 仅信任由飞书确认链路写入的内部快照，普通网页请求不能借此绕过自动分析条件。
        if getattr(record, "pull_source_scene", None) == "feishu_command" and isinstance(automation, dict):
            pending_resume = automation.get("_pendingResumeCommand") or pending_resume
        pending_resume = pending_resume if isinstance(pending_resume, dict) else {}
        # 条件覆盖值优先：自动化链路复用记录时使用创建本次自动化时固化的条件，而非被复用记录快照的条件。
        auto_ai_condition = (
            TicketAutoAiAnalysisConditionService.normalize_condition(condition_override)
            if condition_override is not None
            else TicketAutoAiAnalysisConditionService.resolve_condition(record.command_content)
        )
        condition_skip = (
            None
            if pending_resume
            else TicketAutoAiAnalysisConditionService.check_conditions(db, ticket, auto_ai_condition)
        )
        if condition_skip:
            skip_reason, skip_detail = condition_skip
            logger.info(
                f"日志拉取记录[{record_id}] 自动AI分析跳过 | ticket_id={record.ticket_id}, "
                f"reason={skip_reason}, detail={skip_detail}"
            )
            cls._log_chain_step(
                db,
                ticket_id=record.ticket_id,
                record_id=record_id,
                step="auto-ai",
                status="skipped",
                reason=skip_reason,
                detail=skip_detail,
            )
            return {
                "status": "skipped",
                "reason": skip_reason,
                "detail": skip_detail,
                "recordId": str(record.id),
                "ticketId": str(record.ticket_id),
            }
        if not agent_code and not provider_code:
            reason = "未填写Provider或Agent"
            logger.warning(f"日志拉取记录[{record_id}] 已配置自动AI但未填写Provider或Agent")
            cls._log_chain_step(
                db,
                ticket_id=record.ticket_id,
                record_id=record_id,
                step="auto-ai",
                status="skipped",
                reason=reason,
            )
            cls._notify_automation(
                db,
                ticket.ticket_id,
                status="failed",
                message="日志拉取后自动AI已启用，但未配置Provider或Agent，已跳过分析",
                detail=f"{reason}（record_id={record_id}），请在工单自动化配置中补充 Provider 与 Agent",
                notify_config=record_notify_config,
            )
            return {
                "status": "skipped",
                "reason": reason,
                "recordId": str(record.id),
                "ticketId": str(record.ticket_id),
            }
        if not version_id:
            version_id = cls.ensure_ticket_version_id_from_log(db, record.ticket_id, record.id)
            if version_id:
                ticket = TicketDao.get_ticket_by_id_sync(db, record.ticket_id) or ticket
                logger.info(
                    f"日志拉取记录[{record_id}] 自动AI触发前已从日志回填发生版本 | "
                    f"ticket_id={record.ticket_id}, version_id={version_id}"
                )
        if not version_id:
            reason = "工单缺少发生版本"
            logger.warning(f"日志拉取记录[{record_id}] 自动AI触发失败，工单缺少发生版本")
            cls._log_chain_step(
                db,
                ticket_id=record.ticket_id,
                record_id=record_id,
                step="auto-ai",
                status="skipped",
                reason=reason,
            )
            cls._notify_automation(
                db,
                ticket.ticket_id,
                status="failed",
                message="日志拉取成功但未从日志中解析到版本中心记录，后续AI分析已跳过",
                detail=f"{reason}（record_id={record_id}），请确认日志中包含版本号或先在工单上维护发生版本",
                notify_config=record_notify_config,
            )
            return {
                "status": "skipped",
                "reason": reason,
                "recordId": str(record.id),
                "ticketId": str(record.ticket_id),
            }
        try:
            from module_admin.service.ai_prompt_template_service import AiPromptTemplateService
            from modules.ticket.entity.vo.ticket_vo import TicketAiAnalysisRequestModel
            from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService

            request = TicketAiAnalysisRequestModel(
                version_id=version_id,
                log_pull_record_id=record.id,
                agent_code=agent_code,
                ai_provider_code=provider_code,
                # 自动分析链路默认追加工单分析默认模板（模板停用时自动跳过注入），
                # 与追问/主弹窗链路对齐，避免自动分析 prompt 缺少配置规则段
                # （INC00002334448 复盘：无规则段时模型输出契约漂移概率上升）。
                prompt_template_codes=[AiPromptTemplateService.ANALYSIS_DEFAULT_TEMPLATE_CODE],
                mcp_enabled=ai_mcp_enabled,
                resume=bool(pending_resume),
                extra_instruction=str(pending_resume.get("instruction") or "") or None,
                skip_question_message=bool(pending_resume),
            )
            logger.info(
                f"日志拉取记录[{record_id}] 触发自动AI分析 | ticket_id={record.ticket_id}, "
                f"version_id={version_id}, agent_code={agent_code}, provider_code={provider_code}, "
                f"mcp_enabled={ai_mcp_enabled}, pendingResume={bool(pending_resume)}"
            )
            if pending_resume:
                # 待续析模式：跳过自动AI条件判断（用户意图明确），完成后在原话题回帖
                cls._log_chain_step(
                    db,
                    ticket_id=record.ticket_id,
                    record_id=record_id,
                    step="auto-ai",
                    status="pending_resume",
                    reason="飞书拉日志指令要求续析，跳过条件判断直接续析",
                )
            result = TicketAiAnalysisService.create_analysis_task_services(db, record.ticket_id, request, None)
            if not result.is_success:
                failure_reason = str(result.message or "自动AI分析任务提交未成功").strip()
                logger.warning(
                    f"日志拉取记录[{record_id}] 自动AI分析未成功提交 | "
                    f"ticket_id={record.ticket_id}, reason={failure_reason}"
                )
                cls._log_chain_step(
                    db,
                    ticket_id=record.ticket_id,
                    record_id=record_id,
                    step="auto-ai",
                    status="failed",
                    reason=failure_reason,
                    detail={
                        "versionId": version_id,
                        "agentCode": agent_code,
                        "providerCode": provider_code,
                        "failureStage": "submit",
                    },
                )
                cls._notify_automation(
                    db,
                    record.ticket_id,
                    status="failed",
                    message="日志拉取后自动AI提交失败",
                    detail=failure_reason,
                    notify_config=record_notify_config,
                )
                db.commit()
                return {
                    "status": "failed",
                    "reason": failure_reason,
                    "failureStage": "submit",
                    "recordId": str(record.id),
                    "ticketId": str(record.ticket_id),
                    "versionId": str(version_id),
                    "agentCode": agent_code or None,
                    "providerCode": provider_code or None,
                }

            task_id = getattr(result.result, "task_id", None)
            cls._log_chain_step(
                db,
                ticket_id=record.ticket_id,
                record_id=record_id,
                step="auto-ai",
                status="submitted",
                reason="自动AI分析已提交",
                detail={
                    "versionId": version_id,
                    "agentCode": agent_code,
                    "providerCode": provider_code,
                    "taskId": task_id,
                },
            )
            return {
                "status": "submitted",
                "recordId": str(record.id),
                "ticketId": str(record.ticket_id),
                "versionId": str(version_id),
                "agentCode": agent_code or None,
                "providerCode": provider_code or None,
                "taskId": str(task_id) if task_id is not None else None,
            }
        except Exception as exc:
            failure_reason = str(exc)
            logger.exception(f"日志拉取记录[{record_id}] 触发自动AI分析失败: {exc}")
            cls._log_chain_step(
                db,
                ticket_id=record.ticket_id,
                record_id=record_id,
                step="auto-ai",
                status="failed",
                reason=failure_reason,
            )
            cls._notify_automation(
                db,
                record.ticket_id,
                status="failed",
                message="日志拉取后自动AI分析触发异常",
                detail=f"{failure_reason}（record_id={record_id}）",
                notify_config=record_notify_config,
            )
            return {
                "status": "failed",
                "reason": failure_reason,
                "recordId": str(record.id),
                "ticketId": str(record.ticket_id),
            }

    @classmethod
    def _submit_external_request(cls, db: Session, record: TicketLogPullRecord) -> None:
        """
        向外部平台提交日志拉取申请。
        :param db: 数据库会话
        :param record: 日志拉取记录
        :return: 无
        """
        external_config = cls._get_external_config_dict(db, record.environment)
        request_url = str(external_config.get("insertUrl") or "").strip()
        page_url = str(external_config.get("pageUrl") or "").strip()
        loggable_config = dict(external_config)
        loggable_config.pop("headers", None)
        logger.info(
            f"日志拉取外部提交配置: record_id={record.id} ticket_id={record.ticket_id} "
            f"config={loggable_config} request_url={request_url} page_url={page_url}",
        )
        if not request_url:
            cls._log_chain_step(
                db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="submit-external",
                status="skipped",
                reason="外部提交地址未配置",
            )
            raise ValueError("日志拉取外部接口提交地址未配置，请检查 ticket.logPull.external.insertUrl")
        command_content = (
            record.command_content
            if isinstance(record.command_content, dict)
            else cls._json_loads(record.command_content, {})
        )
        command_content = cls._build_command_content(command_content, include_internal=False)
        response = httpx.post(
            request_url,
            data={
                "venderId": record.vendor_id,
                "storeId": str(record.store_id or "").strip(),
                "posNo": record.pos_no,
                "commandType": record.command_type,
                "commandDataType": record.command_data_type,
                "commandContent": cls._json_dumps(command_content),
            },
            timeout=httpx.Timeout(10.0, read=30.0),
            headers=cls._build_external_request_headers(db, external_config, request_url),
        )
        response.raise_for_status()
        payload = response.json()
        if int(payload.get("code") or 0) != 200 or payload.get("data") is not True:
            cls._log_chain_step(
                db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="submit-external",
                status="failed",
                reason=f"外部平台拒绝提交: {payload.get('msg') or payload}",
            )
            raise RuntimeError(f"提交日志拉取申请失败: {payload.get('msg') or payload}")
        storage_config = cls._get_storage_config_dict(db)
        poll_timeout_sec = int(storage_config.get("pollTimeoutSec") or 1800)
        now = datetime.now()
        cls._update_status(
            db,
            record.id,
            status=TicketLogPullStatus.POLLING.value,
            status_desc="已提交申请，等待外部平台生成压缩包",
            is_error=False,
            update_by="system",
            last_polled_at=now,
            poll_deadline_at=now + timedelta(seconds=poll_timeout_sec),
        )
        cls._log_chain_step(
            db,
            ticket_id=record.ticket_id,
            record_id=record.id,
            step="submit-external",
            status="success",
            reason="外部平台提交成功",
            detail={"requestUrl": request_url, "pageUrl": page_url},
        )

    @classmethod
    def _fetch_external_rows(cls, db: Session, record: TicketLogPullRecord) -> list[dict[str, Any]]:
        """
        查询外部平台日志拉取列表。
        :param db: 数据库会话
        :param record: 日志拉取记录
        :return: 外部平台列表数据
        """
        external_config = cls._get_external_config_dict(db, record.environment)
        response = httpx.get(
            external_config["pageUrl"],
            params={
                "currentPage": 1,
                "pageSize": 20,
                "venderId": record.vendor_id,
                "storeId": str(record.store_id or "").strip(),
                "posNo": record.pos_no,
                "commandType": "",
                "commandStatus": "",
                "_": int(datetime.now().timestamp() * 1000),
            },
            timeout=httpx.Timeout(10.0, read=30.0),
            headers=cls._build_external_request_headers(db, external_config, external_config["pageUrl"]),
        )
        response.raise_for_status()
        payload = response.json()
        if int(payload.get("code") or 0) != 200:
            raise RuntimeError(f"查询日志拉取列表失败: {payload.get('msg') or payload}")
        rows = payload.get("data") or []
        return rows if isinstance(rows, list) else []

    @classmethod
    def _match_external_row(cls, record: TicketLogPullRecord, rows: list[dict[str, Any]]) -> dict[str, Any] | None:
        """
        从外部平台列表结果中匹配当前日志拉取记录。
        :param record: 日志拉取记录
        :param rows: 外部接口返回列表
        :return: 匹配到的记录
        """
        # 外部平台不会回传内部自动化字段，匹配时需要忽略 `_automation`。
        record_command_content = cls._strip_internal_command_content(record.command_content)
        for row in rows:
            if record.external_command_id and int(row.get("id") or 0) == int(record.external_command_id):
                return row
            if int(row.get("venderId") or 0) != int(record.vendor_id):
                continue
            if str(row.get("storeId") or "").strip() != str(record.store_id or "").strip():
                continue
            if int(row.get("posNo") or 0) != int(record.pos_no):
                continue
            if int(row.get("commandType") or 0) != int(record.command_type):
                continue
            if int(row.get("commandDataType") or 0) != int(record.command_data_type):
                continue
            command_content = cls._json_loads(row.get("commandContent"), {})
            if not cls._match_command_content_for_download(record_command_content, command_content):
                continue
            source_created_at = cls._parse_external_datetime(row)
            if source_created_at and source_created_at < record.create_time - timedelta(minutes=5):
                continue
            return row
        return None

    # ---- 下载重试相关 ----
    _DOWNLOAD_MAX_RETRIES = 3

    @classmethod
    def _is_retryable_download_error(cls, exc: BaseException) -> bool:
        """
        判断下载异常是否可重试（网络波动、连接中断、服务端临时故障）。
        :param exc: 下载过程中捕获的异常
        :return: 可重试返回 True
        """
        # HTTP 5xx 服务端错误可重试
        if isinstance(exc, httpx.HTTPStatusError):
            status_code = getattr(getattr(exc, "response", None), "status_code", 0)
            return 500 <= status_code < 600
        # 连接错误、超时可重试
        if isinstance(exc, (httpx.ConnectError, httpx.TimeoutException)):
            return True
        # httpx 的流式下载中断/协议错误可重试
        if isinstance(exc, httpx.TransportError):
            return True
        # 通过异常类名或消息特征识别其他可重试错误
        error_type = type(exc).__name__
        error_str = str(exc)
        if "IncompleteRead" in error_type or "ProtocolError" in error_type:
            return True
        if "IncompleteRead" in error_str or "Connection broken" in error_str:
            return True
        return False

    @classmethod
    def _format_download_error(cls, exc: BaseException | None) -> str:
        """
        将下载异常转换为用户可读的错误消息。
        :param exc: 下载异常
        :return: 格式化后的错误消息
        """
        if exc is None:
            return "下载日志压缩包失败，原因未知"
        error_str = str(exc)
        # 提取 IncompleteRead 中的关键信息
        if "IncompleteRead" in error_str:
            match = re.search(r"IncompleteRead\((\d+) bytes read, (\d+) more expected\)", error_str)
            if match:
                read_bytes = int(match.group(1))
                expected_bytes = int(match.group(2))
                read_mb = read_bytes / (1024 * 1024)
                expected_mb = expected_bytes / (1024 * 1024)
                return (
                    f"日志压缩包下载中断：已接收 {read_mb:.1f} MB，"
                    f"还需 {expected_mb:.1f} MB（远端服务器提前关闭了连接），"
                    f"已自动重试 {cls._DOWNLOAD_MAX_RETRIES} 次仍未成功，请稍后重新拉取"
                )
            return (
                f"日志压缩包下载中断（远端服务器提前关闭了连接），"
                f"已自动重试 {cls._DOWNLOAD_MAX_RETRIES} 次仍未成功，请稍后重新拉取"
            )
        # HTTP 错误
        if isinstance(exc, httpx.HTTPStatusError):
            status_code = getattr(getattr(exc, "response", None), "status_code", 0)
            return f"下载日志压缩包失败（HTTP {status_code}），请检查下载地址是否有效"
        # 连接/超时错误
        if isinstance(exc, (httpx.ConnectError, httpx.TimeoutException)):
            return (
                f"下载日志压缩包失败（网络连接异常），已自动重试 {cls._DOWNLOAD_MAX_RETRIES} 次仍未成功，请稍后重新拉取"
            )
        # 其他错误，截断避免过长
        truncated = error_str[:300]
        return f"下载日志压缩包失败：{truncated}"

    @classmethod
    def _download_archive(
        cls,
        record: TicketLogPullRecord,
        db: Session,
        progress_callback: Callable[[int, int | None, str], None] | None = None,
    ) -> tuple[Path, int]:
        """
        下载外部压缩包到本地临时文件，支持断连自动重试。
        :param record: 日志拉取记录
        :param db: 数据库会话
        :param progress_callback: 下载进度回调，参数依次为已下载字节数、总字节数、来源
        :return: 临时文件路径和文件大小
        """
        config = cls._get_storage_config_dict(db)
        external_config = cls._get_external_config_dict(db, record.environment)
        timeout_seconds = int(config.get("downloadTimeoutSec") or 300)
        cls._log_chain_step(
            db,
            ticket_id=record.ticket_id,
            record_id=record.id,
            step="download-archive",
            status="running",
            reason="开始下载归档文件",
            detail={"timeoutSeconds": timeout_seconds, "storageMode": record.storage_mode},
        )
        cls.DEFAULT_TEMP_DIR.mkdir(parents=True, exist_ok=True)
        parsed_url = urlparse(str(record.command_result_url or ""))
        source_name = Path(parsed_url.path).name or f"{record.id}.zip"
        url = str(record.command_result_url)

        last_error: BaseException | None = None
        for attempt in range(cls._DOWNLOAD_MAX_RETRIES):
            temp_fd, temp_name = tempfile.mkstemp(
                prefix=f"{record.id}_",
                suffix=f"_{source_name}",
                dir=cls.DEFAULT_TEMP_DIR,
            )
            os.close(temp_fd)
            temp_file = Path(temp_name)
            total_size = 0
            try:
                with httpx.stream(
                    "GET",
                    url,
                    timeout=httpx.Timeout(10.0, read=timeout_seconds),
                    headers=cls._build_external_request_headers(db, external_config, url),
                ) as response:
                    response.raise_for_status()
                    content_length = response.headers.get("Content-Length")
                    total_bytes = int(content_length) if content_length and content_length.isdigit() else None
                    if progress_callback:
                        progress_callback(0, total_bytes, "http")
                    with temp_file.open("wb") as file_obj:
                        for chunk in response.iter_bytes(chunk_size=1024 * 1024):
                            if not chunk:
                                continue
                            file_obj.write(chunk)
                            total_size += len(chunk)
                            if progress_callback:
                                progress_callback(total_size, total_bytes, "http")
                return temp_file, total_size
            except httpx.HTTPStatusError as exc:
                last_error = exc
                temp_file.unlink(missing_ok=True)
                status_code = getattr(getattr(exc, "response", None), "status_code", 0)
                if 400 <= status_code < 500:
                    raise RuntimeError(f"下载日志压缩包失败（HTTP {status_code}），请检查下载地址是否有效") from exc
                if attempt < cls._DOWNLOAD_MAX_RETRIES - 1:
                    wait_seconds = 2 ** (attempt + 1)
                    logger.warning(
                        f"日志压缩包下载失败（HTTP {status_code}），{wait_seconds}s 后重试"
                        f"（第 {attempt + 2}/{cls._DOWNLOAD_MAX_RETRIES} 次），"
                        f"record_id={record.id}，错误：{exc}"
                    )
                    time.sleep(wait_seconds)
            except Exception as exc:
                last_error = exc
                temp_file.unlink(missing_ok=True)
                if cls._is_retryable_download_error(exc) and attempt < cls._DOWNLOAD_MAX_RETRIES - 1:
                    wait_seconds = 2 ** (attempt + 1)
                    error_clue = str(exc)[:200]
                    logger.warning(
                        f"日志压缩包下载中断，{wait_seconds}s 后重试"
                        f"（第 {attempt + 2}/{cls._DOWNLOAD_MAX_RETRIES} 次），"
                        f"record_id={record.id}，错误：{error_clue}"
                    )
                    time.sleep(wait_seconds)
                else:
                    raise RuntimeError(cls._format_download_error(exc)) from exc

        raise RuntimeError(cls._format_download_error(last_error)) from last_error

    @classmethod
    def _store_archive(cls, record: TicketLogPullRecord, temp_file_path: Path, db: Session) -> str:
        """
        将下载好的压缩包归档到本地或 FTP。
        :param record: 日志拉取记录
        :param temp_file_path: 临时文件路径
        :param db: 数据库会话
        :return: 最终归档地址
        """
        config = cls._get_storage_config_dict(db)
        storage_mode = str(record.storage_mode or config.get("mode") or "local").strip().lower()
        ticket = TicketDao.get_ticket_by_id_sync(db, record.ticket_id)
        ticket_no = getattr(ticket, "ticket_no", None) or str(record.ticket_id)
        relative_path = PurePosixPath(
            "ticket-log-pulls",
            ticket_no,
            datetime.now().strftime("%Y%m%d"),
            temp_file_path.name,
        )
        if storage_mode == "ftp":
            target_path = cls._build_ftp_storage_path(config, relative_path)
            cls._upload_file_to_ftp(config, target_path, temp_file_path)
            return target_path
        local_root = Path(config.get("effectiveLocalDirectory") or cls.DEFAULT_LOCAL_DIR)
        target_path = local_root / Path(relative_path.as_posix())
        target_path.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(temp_file_path, target_path)
        return str(target_path)

    @classmethod
    def _restore_archive_storage(cls, record: TicketLogPullRecord, temp_file_path: Path, db: Session) -> str:
        """
        将重新下载的压缩包恢复到原归档位置。
        :param record: 日志拉取记录
        :param temp_file_path: 临时文件路径
        :param db: 数据库会话
        :return: 归档位置
        """
        storage_mode = (
            str(record.storage_mode or cls._get_storage_config_dict(db).get("mode") or "local").strip().lower()
        )
        storage_path = str(record.storage_path or "").strip()
        if storage_mode == "ftp" and storage_path:
            config = cls._get_storage_config_dict(db)
            cls._upload_file_to_ftp(config, storage_path, temp_file_path)
            return storage_path
        if storage_mode == "local" and storage_path:
            target_path = Path(storage_path)
            target_path.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(temp_file_path, target_path)
            return str(target_path)
        return cls._store_archive(record, temp_file_path, db)

    @classmethod
    def _extract_archive_content(
        cls,
        record: TicketLogPullRecord,
        archive_path: Path,
        db: Session,
        begin_time: datetime | None = None,
        end_time: datetime | None = None,
        return_text: bool = False,
    ) -> dict[str, Any]:
        """
        从压缩包中提取日志文本并压缩入库。
        :param record: 日志拉取记录
        :param archive_path: 压缩包路径
        :param db: 数据库会话
        :param begin_time: 可选的查看开始时间
        :param end_time: 可选的查看结束时间
        :param return_text: 是否直接返回文本，日志查看场景用于避免压缩后再解压。
        :return: 提取结果
        """
        if int(record.command_data_type or TicketLogDataType.LOG.value) == TicketLogDataType.DB.value:
            return {
                "archive_entry_count": cls._count_archive_entries(archive_path),
                "matched_entry_count": 0,
                "content_char_count": 0,
                "content_truncated": False,
                "compressed_content": None,
                "text": "" if return_text else None,
                "content_summary": "DB 拉取完成，可在记录操作列点击「DB」在线查看表结构与数据。",
            }

        config = cls._get_storage_config_dict(db)
        max_content_chars = int(config.get("maxContentChars") or 500000)
        timestamp_start = begin_time if begin_time is not None else cls._parse_datetime(record.log_begin_time)
        timestamp_end = end_time if end_time is not None else cls._parse_datetime(record.log_end_time)
        archive_entry_count = 0
        matched_entry_count = 0
        current_char_count = 0
        content_buffer = io.StringIO() if return_text else None
        compressed_buffer = io.BytesIO() if not return_text else None

        with TicketLogArchiveUtil.open_archive_reader(archive_path) as archive:
            entry_names = [name for name in archive.namelist() if not name.endswith("/")]
            archive_entry_count = len(entry_names)
            target_entry_names = [name for name in entry_names if cls._is_target_log_entry(name)]
            if not target_entry_names:
                return {
                    "archive_entry_count": archive_entry_count,
                    "matched_entry_count": 0,
                    "content_char_count": 0,
                    "content_truncated": False,
                    "compressed_content": None,
                    "text": "" if return_text else None,
                    "content_summary": f"压缩包共 {archive_entry_count} 个文件，未发现 *_pos.log* 日志文件。",
                }
            if return_text:
                for entry_name in cls._sort_archive_entry_names(target_entry_names):
                    matched_entry_count, current_char_count = cls._extract_entry_logs(
                        archive=archive,
                        entry_name=entry_name,
                        record=record,
                        timestamp_start=timestamp_start,
                        timestamp_end=timestamp_end,
                        content_buffer=content_buffer,
                        current_char_count=current_char_count,
                        current_matched_count=matched_entry_count,
                        max_content_chars=max_content_chars,
                    )
            else:
                with gzip.GzipFile(fileobj=compressed_buffer, mode="wb") as gzip_file:
                    for entry_name in cls._sort_archive_entry_names(target_entry_names):
                        for entry_text in cls._iter_entry_log_texts(
                            archive=archive,
                            entry_name=entry_name,
                            timestamp_start=timestamp_start,
                            timestamp_end=timestamp_end,
                        ):
                            separator_length = 2 if current_char_count > 0 else 0
                            projected_length = current_char_count + len(entry_text) + separator_length
                            if projected_length > max_content_chars:
                                raise TicketLogContentTooLargeError(
                                    f"日志内容超过入库上限 {max_content_chars} 字符，请缩小时间范围后重新提交"
                                )
                            if separator_length:
                                gzip_file.write(b"\n\n")
                            gzip_file.write(entry_text.encode("utf-8"))
                            current_char_count = projected_length
                            matched_entry_count += 1

        full_text = content_buffer.getvalue() if content_buffer is not None else ""
        compressed_text = (
            base64.b64encode(compressed_buffer.getvalue()).decode("ascii")
            if compressed_buffer is not None and current_char_count > 0
            else None
        )
        return {
            "archive_entry_count": archive_entry_count,
            "matched_entry_count": matched_entry_count,
            "content_char_count": len(full_text) if return_text else current_char_count,
            "content_truncated": False,
            "compressed_content": None if return_text else compressed_text,
            "text": full_text if return_text else None,
            "content_summary": cls._build_content_summary(
                archive_entry_count=archive_entry_count,
                matched_entry_count=matched_entry_count,
                content_char_count=len(full_text) if return_text else current_char_count,
                content_truncated=False,
            ),
        }

    @staticmethod
    def _content_stream_event(event_type: str, data: dict[str, Any]) -> bytes:
        """
        构造日志内容流式输出的 NDJSON 事件。
        :param event_type: 事件类型，meta/chunk/done/error
        :param data: 事件数据
        :return: UTF-8 编码后的单行 JSON
        """
        return (json.dumps({"type": event_type, "data": data}, ensure_ascii=False, default=str) + "\n").encode("utf-8")

    @classmethod
    def _iter_decompressed_text_chunks(cls, encoded_text: str | None, chunk_size: int = 65536):
        """
        分块解压 gzip+base64 文本，降低响应阶段的大字符串峰值。
        :param encoded_text: 压缩后的文本
        :param chunk_size: 每次读取的字符数
        :return: 文本块迭代器
        """
        if not encoded_text:
            return
        compressed_bytes = base64.b64decode(encoded_text.encode("ascii"))
        with gzip.GzipFile(fileobj=io.BytesIO(compressed_bytes), mode="rb") as gzip_file:
            text_file = io.TextIOWrapper(gzip_file, encoding="utf-8", errors="replace")
            while True:
                chunk = text_file.read(chunk_size)
                if not chunk:
                    break
                yield chunk

    @classmethod
    def _iter_archive_content_stream(
        cls,
        record: TicketLogPullRecord,
        archive_path: Path,
        db: Session,
        begin_time: datetime | None = None,
        end_time: datetime | None = None,
    ):
        """
        从压缩包中流式提取日志文本并输出 NDJSON chunk 事件。
        :param record: 日志拉取记录
        :param archive_path: 压缩包路径
        :param db: 数据库会话
        :param begin_time: 可选的查看开始时间
        :param end_time: 可选的查看结束时间
        :return: 文本事件迭代器，并在结束时返回统计结果
        """
        if int(record.command_data_type or TicketLogDataType.LOG.value) == TicketLogDataType.DB.value:
            return {
                "archive_entry_count": cls._count_archive_entries(archive_path),
                "matched_entry_count": 0,
                "content_char_count": 0,
                "content_truncated": False,
                "content_summary": "DB 拉取完成，可在记录操作列点击「DB」在线查看表结构与数据。",
            }

        config = cls._get_storage_config_dict(db)
        max_content_chars = int(config.get("maxContentChars") or 500000)
        timestamp_start = begin_time if begin_time is not None else cls._parse_datetime(record.log_begin_time)
        timestamp_end = end_time if end_time is not None else cls._parse_datetime(record.log_end_time)
        archive_entry_count = 0
        matched_entry_count = 0
        current_char_count = 0

        with TicketLogArchiveUtil.open_archive_reader(archive_path) as archive:
            entry_names = [name for name in archive.namelist() if not name.endswith("/")]
            archive_entry_count = len(entry_names)
            target_entry_names = [name for name in entry_names if cls._is_target_log_entry(name)]
            for entry_name in cls._sort_archive_entry_names(target_entry_names):
                for entry_text in cls._iter_entry_log_texts(
                    archive=archive,
                    entry_name=entry_name,
                    timestamp_start=timestamp_start,
                    timestamp_end=timestamp_end,
                ):
                    separator_length = 2 if current_char_count > 0 else 0
                    projected_length = current_char_count + len(entry_text) + separator_length
                    if projected_length > max_content_chars:
                        raise TicketLogContentTooLargeError(
                            f"日志内容超过入库上限 {max_content_chars} 字符，请缩小时间范围后重新提交"
                        )
                    if separator_length:
                        yield cls._content_stream_event("chunk", {"text": "\n\n"})
                    yield cls._content_stream_event("chunk", {"text": entry_text})
                    current_char_count = projected_length
                    matched_entry_count += 1

        return {
            "archive_entry_count": archive_entry_count,
            "matched_entry_count": matched_entry_count,
            "content_char_count": current_char_count,
            "content_truncated": False,
            "content_summary": cls._build_content_summary(
                archive_entry_count=archive_entry_count,
                matched_entry_count=matched_entry_count,
                content_char_count=current_char_count,
                content_truncated=False,
            )
            if matched_entry_count
            else f"压缩包共 {archive_entry_count} 个文件，未发现时间范围内日志。",
        }

    @classmethod
    def _sort_archive_entry_names(cls, entry_names: list[str]) -> list[str]:
        """
        按压缩包日志文件尾号排序，尾号越小越接近当前时间，因此需要按尾号逆序拼接。
        :param entry_names: 压缩包中的日志文件名列表
        :return: 排序后的文件名列表
        """

        def _entry_sort_key(entry_name: str) -> tuple[int, int, str]:
            file_name = PurePosixPath(entry_name).name
            match = re.search(r"(\d+)(?=\D*$)", file_name)
            suffix_index = int(match.group(1)) if match else -1
            return (1 if match else 0, suffix_index, file_name.lower())

        return sorted(entry_names, key=_entry_sort_key, reverse=True)

    @classmethod
    def _match_command_content_for_download(
        cls, local_command_content: dict[str, Any] | None, remote_command_content: dict[str, Any] | None
    ) -> bool:
        """
        比较本地与远端 commandContent 中用于下载命中的参数。
        :param local_command_content: 本地记录中的命令内容
        :param remote_command_content: 外部平台返回的命令内容
        :return: 是否匹配
        """
        local_content = cls._strip_internal_command_content(local_command_content)
        remote_content = cls._strip_internal_command_content(remote_command_content)
        local_fields = {
            key: str(local_content.get(key)).strip()
            for key in ("modifyTime", "path")
            if str(local_content.get(key) or "").strip()
        }
        remote_fields = {
            key: str(remote_content.get(key)).strip()
            for key in ("modifyTime", "path")
            if str(remote_content.get(key) or "").strip()
        }
        if len(local_fields) != len(remote_fields):
            return False
        return local_fields == remote_fields

    @classmethod
    def _extract_entry_logs(
        cls,
        *,
        archive,
        entry_name: str,
        record: TicketLogPullRecord,
        timestamp_start: datetime | None,
        timestamp_end: datetime | None,
        content_buffer: io.StringIO,
        current_char_count: int,
        current_matched_count: int,
        max_content_chars: int,
    ) -> tuple[int, int]:
        """
        解析压缩包中的单个日志文件。
        :param archive: 压缩包对象
        :param entry_name: 文件名
        :param record: 日志拉取记录
        :param timestamp_start: 开始时间
        :param timestamp_end: 结束时间
        :param content_buffer: 已匹配文本片段的顺序写入缓冲区
        :param current_char_count: 当前已累积的字符数
        :param current_matched_count: 当前已命中的日志条目数
        :param max_content_chars: 最大保留字符数
        :return: 更新后的命中数和字符数
        """
        encoding = cls._detect_archive_entry_encoding(archive, entry_name)
        with archive.open(entry_name, "r") as binary_file:
            text_file = io.TextIOWrapper(binary_file, encoding=encoding, errors="replace")
            current_lines: list[str] = []
            current_timestamp: datetime | None = None
            matched_count = current_matched_count
            char_count = current_char_count
            for raw_line in text_file:
                line = raw_line.rstrip("\r\n")
                match = cls.TIMESTAMP_PATTERN.match(line)
                if match:
                    matched_count, char_count = cls._flush_log_entry(
                        current_lines=current_lines,
                        current_timestamp=current_timestamp,
                        begin_time=timestamp_start,
                        end_time=timestamp_end,
                        matched_count=matched_count,
                        content_buffer=content_buffer,
                        char_count=char_count,
                        max_content_chars=max_content_chars,
                    )
                    current_timestamp = datetime.strptime(match.group(1), "%Y-%m-%d %H:%M:%S,%f")
                    file_name = os.path.basename(entry_name)
                    current_lines = [f"[{file_name}]{line}"]
                    continue
                if current_lines:
                    current_lines.append(line)
            matched_count, char_count = cls._flush_log_entry(
                current_lines=current_lines,
                current_timestamp=current_timestamp,
                begin_time=timestamp_start,
                end_time=timestamp_end,
                matched_count=matched_count,
                content_buffer=content_buffer,
                char_count=char_count,
                max_content_chars=max_content_chars,
            )
            return matched_count, char_count

    @classmethod
    def _resolve_view_log_time_range(
        cls, query: TicketLogPullContentQueryModel | None
    ) -> tuple[datetime | None, datetime | None]:
        """
        将查看日志参数统一解析为开始和结束时间。
        :param query: 查看参数
        :return: 开始时间和结束时间
        """
        if not query:
            return None, None
        log_begin_time = cls._parse_datetime(query.log_begin_time)
        log_end_time = cls._parse_datetime(query.log_end_time)
        if log_begin_time or log_end_time:
            return log_begin_time, log_end_time

        point_time = cls._parse_datetime(query.log_point_time)
        if not point_time:
            return None, None
        before_minutes = max(int(query.range_before_minutes or 0), 0)
        after_minutes = max(int(query.range_after_minutes or 0), 0)
        return (
            point_time - timedelta(minutes=before_minutes),
            point_time + timedelta(minutes=after_minutes),
        )

    @classmethod
    def _resolve_archive_source_for_view(
        cls,
        record: TicketLogPullRecord,
        db: Session,
        progress_callback: Callable[[int, int | None, str], None] | None = None,
    ) -> tuple[Path | None, bool]:
        """
        解析查看日志时可用的压缩包来源。
        :param record: 日志拉取记录
        :param db: 数据库会话
        :param progress_callback: 下载进度回调，参数依次为已下载字节数、总字节数、来源
        :return: 压缩包路径和是否需要清理临时文件
        """
        storage_path = str(record.storage_path or "").strip()
        if storage_path:
            local_path = Path(storage_path)
            if local_path.exists() and local_path.is_file():
                return local_path, False
        prepared_source = cls._find_prepared_view_source(record)
        if prepared_source:
            return prepared_source, False
        storage_mode = str(record.storage_mode or "").strip().lower()
        if storage_mode == "ftp" and storage_path:
            try:
                return cls._download_file_from_ftp_to_temp(db, storage_path, progress_callback=progress_callback), True
            except Exception as exc:
                logger.warning(f"从 FTP 下载日志压缩包失败: {exc}")
        if str(record.command_result_url or "").strip():
            try:
                temp_file, _ = cls._download_archive(record, db, progress_callback=progress_callback)
                return temp_file, True
            except Exception as exc:
                logger.warning(f"从外部地址重新下载日志压缩包失败: {exc}")
        return None, False

    @classmethod
    def _find_prepared_view_source(cls, record: TicketLogPullRecord) -> Path | None:
        """
        查找日志查看准备流程已缓存的原始压缩包，避免同一记录重复远程下载。
        :param record: 日志拉取记录
        :return: 已缓存的压缩包路径，未命中时返回 None
        """
        ticket_id = int(record.ticket_id or 0)
        record_id = int(record.id or 0)
        if ticket_id <= 0 or record_id <= 0:
            return None
        source_dir = (
            Path(__file__).resolve().parents[4]
            / "data"
            / "logs"
            / f"ticket_{ticket_id}"
            / f"record_{record_id}"
            / "source"
        )
        if not source_dir.exists():
            return None
        for candidate in sorted(source_dir.iterdir()):
            if candidate.is_file():
                return candidate
        return None

    @classmethod
    def _resolve_archive_source_for_download(
        cls, record: TicketLogPullRecord, db: Session, *, source: str = "auto"
    ) -> tuple[Path | None, bool]:
        """
        按下载来源解析压缩包文件。
        :param record: 日志拉取记录
        :param db: 数据库会话
        :param source: 下载来源，auto/service/original
        :return: 压缩包路径和是否需要清理临时文件
        """
        normalized_source = str(source or "auto").strip().lower()
        storage_path = str(record.storage_path or "").strip()
        storage_mode = str(record.storage_mode or "").strip().lower()
        if normalized_source in {"auto", "service"} and storage_path:
            local_path = Path(storage_path)
            if local_path.exists() and local_path.is_file():
                return local_path, False
            if storage_mode == "ftp":
                try:
                    return cls._download_file_from_ftp_to_temp(db, storage_path), True
                except Exception as exc:
                    logger.warning(f"从 FTP 下载日志压缩包失败: {exc}")
            if normalized_source == "service":
                return None, False
        if normalized_source in {"auto", "original"} and str(record.command_result_url or "").strip():
            try:
                temp_file, _ = cls._download_archive(record, db)
                return temp_file, True
            except Exception as exc:
                logger.warning(f"从外部地址重新下载日志压缩包失败: {exc}")
        return None, False

    @classmethod
    def _build_download_file_name(cls, record: TicketLogPullRecord, archive_path: Path | None = None) -> str:
        """
        生成日志压缩包下载文件名。
        :param record: 日志拉取记录
        :param archive_path: 可选的归档文件路径
        :return: 下载文件名
        """
        candidates = [
            str(record.download_file_name or "").strip(),
            Path(str(record.storage_path or "")).name if str(record.storage_path or "").strip() else "",
            Path(urlparse(str(record.command_result_url or "")).path).name
            if str(record.command_result_url or "").strip()
            else "",
            archive_path.name if archive_path else "",
            f"ticket_log_pull_{record.id}.zip",
        ]
        for candidate in candidates:
            if not candidate:
                continue
            resolved = Path(candidate).name
            if resolved:
                return resolved
        return f"ticket_log_pull_{record.id}.zip"

    @classmethod
    def _download_file_from_ftp_to_temp(
        cls,
        db: Session,
        remote_path: str,
        progress_callback: Callable[[int, int | None, str], None] | None = None,
    ) -> Path:
        """
        从 FTP 下载文件到临时路径。
        :param db: 数据库会话
        :param remote_path: FTP 文件路径
        :param progress_callback: 下载进度回调，参数依次为已下载字节数、总字节数、来源
        :return: 临时文件路径
        """
        config = cls._get_storage_config_dict(db)
        cls.DEFAULT_TEMP_DIR.mkdir(parents=True, exist_ok=True)
        suffix = Path(PurePosixPath(remote_path).name).suffix or ".zip"
        temp_fd, temp_name = tempfile.mkstemp(prefix="ticket-log-view-", suffix=suffix, dir=cls.DEFAULT_TEMP_DIR)
        os.close(temp_fd)
        temp_path = Path(temp_name)
        ftp = cls._connect_ftp(config)
        try:
            try:
                total_bytes = ftp.size(remote_path)
            except ftp_errors:
                total_bytes = None
            downloaded_bytes = 0

            def write_chunk(chunk: bytes) -> None:
                """
                写入 FTP 下载块并通知调用方当前下载进度。
                :param chunk: 本次收到的二进制数据块
                :return: 无
                """
                nonlocal downloaded_bytes
                file_obj.write(chunk)
                downloaded_bytes += len(chunk)
                if progress_callback:
                    progress_callback(downloaded_bytes, total_bytes, "ftp")

            with temp_path.open("wb") as file_obj:
                if progress_callback:
                    progress_callback(0, total_bytes, "ftp")
                ftp.retrbinary(f"RETR {remote_path}", write_chunk)
            return temp_path
        except ftp_errors as exc:
            try:
                temp_path.unlink(missing_ok=True)
            except Exception:
                pass
            raise RuntimeError(f"FTP 下载失败: {exc}") from exc
        finally:
            try:
                ftp.quit()
            except Exception:
                try:
                    ftp.close()
                except Exception:
                    pass

    @classmethod
    def _delete_record_storage(cls, record: TicketLogPullRecord, db: Session) -> None:
        """
        删除日志拉取记录对应的文件数据。
        :param record: 日志拉取记录
        :param db: 数据库会话
        :return: 无
        """
        storage_path = str(record.storage_path or "").strip()
        if not storage_path:
            return
        storage_mode = (
            str(record.storage_mode or cls._get_storage_config_dict(db).get("mode") or "local").strip().lower()
        )
        if storage_mode == "ftp":
            ftp = cls._connect_ftp(cls._get_storage_config_dict(db))
            try:
                ftp.delete(storage_path)
            except error_perm as exc:
                message = str(exc)
                if "550" in message or "not found" in message.lower() or "no such file" in message.lower():
                    return
                raise RuntimeError(f"FTP 删除失败: {exc}") from exc
            except ftp_errors as exc:
                raise RuntimeError(f"FTP 删除失败: {exc}") from exc
            finally:
                try:
                    ftp.quit()
                except Exception:
                    try:
                        ftp.close()
                    except Exception:
                        pass
            return
        local_path = Path(storage_path)
        if local_path.exists():
            try:
                local_path.unlink()
            except Exception as exc:
                raise RuntimeError(f"删除本地文件失败: {exc}") from exc

    @staticmethod
    def _build_view_fallback_summary(base_summary: str | None, reason: str) -> str:
        """
        构建查看日志时的降级摘要。
        :param base_summary: 原始摘要
        :param reason: 降级原因
        :return: 合成摘要
        """
        base_text = str(base_summary or "").strip()
        reason_text = str(reason or "").strip()
        if base_text and reason_text:
            return f"{base_text}（{reason_text}）"
        return base_text or reason_text

    @classmethod
    def _flush_log_entry(
        cls,
        *,
        current_lines: list[str],
        current_timestamp: datetime | None,
        begin_time: datetime | None,
        end_time: datetime | None,
        matched_count: int,
        content_buffer: io.StringIO,
        char_count: int,
        max_content_chars: int,
    ) -> tuple[int, int]:
        """
        将当前正在累计的日志条目按时间范围写入结果集。
        :param current_lines: 当前条目文本行
        :param current_timestamp: 当前条目时间
        :param begin_time: 开始时间
        :param end_time: 结束时间
        :param matched_count: 当前命中数
        :param content_buffer: 结果缓冲区
        :param char_count: 当前字符数
        :param max_content_chars: 最大字符数
        :return: 更新后的命中数和字符数
        """
        if not current_lines or current_timestamp is None:
            return matched_count, char_count
        if begin_time and current_timestamp < begin_time:
            return matched_count, char_count
        if end_time and current_timestamp > end_time:
            return matched_count, char_count
        entry_text = "\n".join(current_lines)
        if not entry_text.strip():
            return matched_count, char_count
        separator_length = 2 if char_count > 0 else 0
        projected_length = char_count + len(entry_text) + separator_length
        if projected_length > max_content_chars:
            raise TicketLogContentTooLargeError(
                f"日志内容超过入库上限 {max_content_chars} 字符，请缩小时间范围后重新提交"
            )
        if separator_length:
            content_buffer.write("\n\n")
        content_buffer.write(entry_text)
        return matched_count + 1, projected_length

    @classmethod
    def _iter_entry_log_texts(
        cls,
        *,
        archive,
        entry_name: str,
        timestamp_start: datetime | None,
        timestamp_end: datetime | None,
    ):
        """
        流式解析压缩包中的单个日志文件，逐条产出命中的日志文本。
        :param archive: 压缩包对象
        :param entry_name: 文件名
        :param timestamp_start: 开始时间
        :param timestamp_end: 结束时间
        :return: 命中日志条目文本迭代器
        """
        encoding = cls._detect_archive_entry_encoding(archive, entry_name)
        with archive.open(entry_name, "r") as binary_file:
            text_file = io.TextIOWrapper(binary_file, encoding=encoding, errors="replace")
            current_lines: list[str] = []
            current_timestamp: datetime | None = None
            for raw_line in text_file:
                line = raw_line.rstrip("\r\n")
                match = cls.TIMESTAMP_PATTERN.match(line)
                if match:
                    entry_text = cls._build_matched_entry_text(
                        current_lines=current_lines,
                        current_timestamp=current_timestamp,
                        begin_time=timestamp_start,
                        end_time=timestamp_end,
                    )
                    if entry_text:
                        yield entry_text
                    current_timestamp = datetime.strptime(match.group(1), "%Y-%m-%d %H:%M:%S,%f")
                    file_name = os.path.basename(entry_name)
                    current_lines = [f"[{file_name}]{line}"]
                    continue
                if current_lines:
                    current_lines.append(line)
            entry_text = cls._build_matched_entry_text(
                current_lines=current_lines,
                current_timestamp=current_timestamp,
                begin_time=timestamp_start,
                end_time=timestamp_end,
            )
            if entry_text:
                yield entry_text

    @staticmethod
    def _build_matched_entry_text(
        *,
        current_lines: list[str],
        current_timestamp: datetime | None,
        begin_time: datetime | None,
        end_time: datetime | None,
    ) -> str:
        """
        将当前日志条目按时间范围转换为可输出文本。
        :param current_lines: 当前条目文本行
        :param current_timestamp: 当前条目时间
        :param begin_time: 开始时间
        :param end_time: 结束时间
        :return: 命中的条目文本，未命中返回空字符串
        """
        if not current_lines or current_timestamp is None:
            return ""
        if begin_time and current_timestamp < begin_time:
            return ""
        if end_time and current_timestamp > end_time:
            return ""
        entry_text = "\n".join(current_lines)
        return entry_text if entry_text.strip() else ""

    @classmethod
    def _detect_archive_entry_encoding(cls, archive, entry_name: str) -> str:
        """
        尝试识别压缩包中文本文件编码。
        :param archive: 压缩包对象
        :param entry_name: 文件名
        :return: 编码名称
        """
        with archive.open(entry_name, "r") as binary_file:
            sample = binary_file.read(4096)
        for encoding in ("utf-8", "gb18030", "latin-1"):
            try:
                sample.decode(encoding)
                return encoding
            except Exception:
                continue
        return "utf-8"

    @classmethod
    def _count_archive_entries(cls, archive_path: Path) -> int:
        """
        统计压缩包内文件数量。
        :param archive_path: 压缩包路径
        :return: 文件数量
        """
        with TicketLogArchiveUtil.open_archive_reader(archive_path) as archive:
            return len([name for name in archive.namelist() if not name.endswith("/")])

    @classmethod
    def _build_content_summary(
        cls, *, archive_entry_count: int, matched_entry_count: int, content_char_count: int, content_truncated: bool
    ) -> str:
        """
        生成日志内容摘要。
        :param archive_entry_count: 压缩包文件数
        :param matched_entry_count: 命中条目数
        :param content_char_count: 文本字符数
        :param content_truncated: 是否截断
        :return: 摘要文本
        """
        summary = (
            f"压缩包共 {archive_entry_count} 个文件，命中 {matched_entry_count} 条日志，"
            f"文本长度 {content_char_count} 字符"
        )
        if content_truncated:
            summary += "，已按配置截断"
        return summary

    @staticmethod
    def _has_explicit_log_time_range(payload: TicketLogPullCreateModel) -> bool:
        """
        判断提交参数是否包含明确的日志截取时间范围。
        :param payload: 日志拉取参数
        :return: 是否配置了时间范围
        """
        fields_set = getattr(payload, "model_fields_set", set()) or set()
        has_direct_range = any(field in fields_set for field in ("log_begin_time", "log_end_time"))
        has_point_range = any(
            field in fields_set for field in ("log_point_time", "range_before_minutes", "range_after_minutes")
        )
        return has_direct_range or has_point_range

    @classmethod
    def _compress_text(cls, text: str) -> str | None:
        """
        将文本按 gzip+base64 压缩。
        :param text: 原始文本
        :return: 压缩后的字符串
        """
        if not text:
            return None
        compressed = gzip.compress(text.encode("utf-8"))
        return base64.b64encode(compressed).decode("ascii")

    @classmethod
    def _decompress_text(cls, encoded_text: str | None) -> str:
        """
        将 gzip+base64 文本解压为普通字符串。
        :param encoded_text: 压缩后的字符串
        :return: 解压文本
        """
        if not encoded_text:
            return ""
        return gzip.decompress(base64.b64decode(encoded_text.encode("ascii"))).decode("utf-8")

    @classmethod
    def _build_command_content(
        cls,
        payload: TicketLogPullCreateModel | dict[str, Any],
        *,
        include_internal: bool = True,
    ) -> dict[str, Any]:
        """
        根据页面输入构造外部接口 commandContent，并附带内部自动化快照。
        :param payload: 页面请求参数
        :return: commandContent 字典
        """
        source = payload if isinstance(payload, dict) else payload.model_dump(by_alias=True, exclude_none=True)
        command_content: dict[str, Any] = {
            "fileMaxSize": str(source.get("fileMaxSize") or source.get("file_max_size") or 500),
            "zipMaxSize": str(source.get("zipMaxSize") or source.get("zip_max_size") or 500),
        }
        modify_time = source.get("modifyTime") or source.get("modify_time")
        if modify_time:
            command_content["modifyTime"] = str(modify_time)[:10]
        if str(source.get("path") or "").strip():
            command_content["path"] = str(source.get("path")).strip()
        command_content["commandDataType"] = int(source.get("commandDataType") or source.get("command_data_type") or 1)
        command_content["storageMode"] = (
            str(source.get("storageMode") or source.get("storage_mode") or "").strip() or None
        )
        point_time = cls._parse_datetime(source.get("logPointTime") or source.get("log_point_time"))
        begin_time = cls._parse_datetime(source.get("logBeginTime") or source.get("log_begin_time"))
        end_time = cls._parse_datetime(source.get("logEndTime") or source.get("log_end_time"))
        if point_time:
            command_content["timeRangeMode"] = "point"
            command_content["logPointTime"] = point_time.isoformat(sep=" ")
            command_content["rangeBeforeMinutes"] = int(
                source.get("rangeBeforeMinutes") or source.get("range_before_minutes") or 0
            )
            command_content["rangeAfterMinutes"] = int(
                source.get("rangeAfterMinutes") or source.get("range_after_minutes") or 0
            )
        elif begin_time or end_time:
            command_content["timeRangeMode"] = "between"
            if begin_time:
                command_content["logBeginTime"] = begin_time.isoformat(sep=" ")
            if end_time:
                command_content["logEndTime"] = end_time.isoformat(sep=" ")

        if include_internal:
            notify_config = source.get("notifyConfig") or source.get("notify_config")
            if isinstance(notify_config, dict):
                command_content["notifyConfig"] = dict(notify_config)

            raw_automation_snapshot = source.get("automationSnapshot") or source.get("automation_snapshot")
            automation_snapshot = dict(raw_automation_snapshot) if isinstance(raw_automation_snapshot, dict) else {}
            if source.get("autoAiEnabled") is not None or source.get("auto_ai_enabled") is not None:
                automation_snapshot["autoAiEnabled"] = bool(
                    source.get("autoAiEnabled") or source.get("auto_ai_enabled")
                )
            # 自动AI MCP自助取证开关随快照固化：仅 autoAiEnabled=true 时有意义，
            # 恢复/复用记录场景依赖该快照还原 MCP 配置（与 autoAiEnabled 同生命周期）。
            if source.get("aiMcpEnabled") is not None or source.get("ai_mcp_enabled") is not None:
                automation_snapshot["aiMcpEnabled"] = bool(
                    source.get("aiMcpEnabled") or source.get("ai_mcp_enabled")
                )
            ai_agent_code = str(source.get("aiAgentCode") or source.get("ai_agent_code") or "").strip()
            if ai_agent_code:
                automation_snapshot["aiAgentCode"] = ai_agent_code
            ai_provider_code = str(source.get("aiProviderCode") or source.get("ai_provider_code") or "").strip()
            if ai_provider_code:
                automation_snapshot["aiProviderCode"] = ai_provider_code
            auto_ai_condition = source.get("autoAiAnalysisCondition") or source.get("auto_ai_analysis_condition")
            if isinstance(auto_ai_condition, dict):
                automation_snapshot["autoAiAnalysisCondition"] = auto_ai_condition
            if isinstance(notify_config, dict) and "notifyConfig" not in automation_snapshot:
                automation_snapshot["notifyConfig"] = dict(notify_config)
            if automation_snapshot:
                command_content["_automation"] = automation_snapshot
        return command_content

    @staticmethod
    def _strip_internal_command_content(command_content: dict[str, Any] | None) -> dict[str, Any]:
        """
        移除 commandContent 中仅供系统内部使用的扩展字段。
        :param command_content: 原始 commandContent
        :return: 发送给外部接口的 commandContent
        """
        content = dict(command_content or {})
        content.pop("_automation", None)
        return content

    @classmethod
    def _resolve_log_time_range(cls, payload: TicketLogPullCreateModel) -> tuple[datetime | None, datetime | None]:
        """
        将日志时间范围统一解析为开始和结束时间。
        :param payload: 页面请求参数
        :return: 开始时间和结束时间
        """
        log_begin_time = cls._parse_datetime(payload.log_begin_time)
        log_end_time = cls._parse_datetime(payload.log_end_time)
        if log_begin_time and log_end_time:
            return log_begin_time, log_end_time

        point_time = cls._parse_datetime(payload.log_point_time)
        if not point_time:
            return None, None

        before_minutes = max(int(payload.range_before_minutes or 0), 0)
        after_minutes = max(int(payload.range_after_minutes or 0), 0)
        return (
            point_time - timedelta(minutes=before_minutes),
            point_time + timedelta(minutes=after_minutes),
        )

    @classmethod
    def _build_retry_payload(cls, record: TicketLogPullRecord) -> tuple[TicketLogPullCreateModel | None, str]:
        """
        从历史记录恢复重新拉取所需的提交参数。
        :param record: 日志拉取记录
        :return: (可重新提交的创建模型, 校验失败原因)；模型为 None 时原因非空，用于链路日志透出真实失败点
        """
        command_content = (
            dict(record.command_content)
            if isinstance(record.command_content, dict)
            else cls._json_loads(record.command_content, {})
        )
        if not isinstance(command_content, dict):
            command_content = {}
        time_range_mode = (
            str(cls._first_present_value(command_content, "timeRangeMode", "time_range_mode") or "").strip().lower()
        )
        payload_data: dict[str, Any] = {
            "vendorId": record.vendor_id,
            "storeId": str(record.store_id or "").strip(),
            "posNo": record.pos_no,
            # 重试延续原工单：提前注入 ticketId，保证校验口径与首次提交一致，
            # 否则"自动AI分析必须关联工单"的校验器会在 ticket_id 缺失时误杀本可重试的记录。
            "ticketId": record.ticket_id,
            "commandDataType": record.command_data_type,
            "environment": record.environment,
            "fileMaxSize": cls._parse_positive_int(
                cls._first_present_value(command_content, "fileMaxSize", "file_max_size"), 500
            ),
            "zipMaxSize": cls._parse_positive_int(
                cls._first_present_value(command_content, "zipMaxSize", "zip_max_size"), 500
            ),
            "storageMode": record.storage_mode,
        }
        modify_time = cls._first_present_value(command_content, "modifyTime", "modify_time")
        path = cls._first_present_value(command_content, "path")
        if modify_time:
            payload_data["modifyTime"] = str(modify_time)[:10]
        if path:
            payload_data["path"] = str(path).strip()

        point_time_value = cls._first_present_value(command_content, "logPointTime", "log_point_time")
        if time_range_mode == "point" and point_time_value not in (None, ""):
            before_minutes = cls._first_present_value(command_content, "rangeBeforeMinutes", "range_before_minutes")
            after_minutes = cls._first_present_value(command_content, "rangeAfterMinutes", "range_after_minutes")
            payload_data.update(
                {
                    "logPointTime": point_time_value,
                    "rangeBeforeMinutes": before_minutes,
                    "rangeAfterMinutes": after_minutes,
                }
            )
        else:
            # 历史记录可能没有配置日志截取范围，不能把 None 显式传给模型，否则会被判定为范围缺失。
            begin_time = (
                cls._first_present_value(command_content, "logBeginTime", "log_begin_time") or record.log_begin_time
            )
            end_time = cls._first_present_value(command_content, "logEndTime", "log_end_time") or record.log_end_time
            if begin_time or end_time:
                payload_data["logBeginTime"] = begin_time
                payload_data["logEndTime"] = end_time
        notify_config = command_content.get("notifyConfig") or command_content.get("notify_config")
        if not isinstance(notify_config, dict):
            automation = (
                command_content.get("_automation") if isinstance(command_content.get("_automation"), dict) else {}
            )
            notify_config = automation.get("notifyConfig") or automation.get("notify_config")
        if isinstance(notify_config, dict):
            payload_data["notifyConfig"] = notify_config
        automation = command_content.get("_automation") if isinstance(command_content.get("_automation"), dict) else {}
        if automation:
            payload_data["autoAiEnabled"] = automation.get("autoAiEnabled")
            # MCP 开关随自动化快照恢复，缺键时保持模型默认 False（存量记录行为不变）。
            payload_data["aiMcpEnabled"] = bool(automation.get("aiMcpEnabled"))
            payload_data["aiAgentCode"] = automation.get("aiAgentCode")
            payload_data["aiProviderCode"] = automation.get("aiProviderCode")
            if isinstance(automation.get("autoAiAnalysisCondition"), dict):
                payload_data["autoAiAnalysisCondition"] = automation.get("autoAiAnalysisCondition")
            # 飞书"拉日志继续分析"指令注入的待续析意图随快照恢复（拉取完成后由
            # _trigger_auto_ai_analysis 消费，复用上次会话续析）；无标记时行为不变。
            if isinstance(automation.get("_pendingResumeCommand"), dict):
                payload_data["_pendingResumeCommand"] = automation.get("_pendingResumeCommand")
        try:
            return TicketLogPullCreateModel.model_validate(payload_data), ""
        except Exception as exc:
            # 校验失败必须透出真实原因，避免笼统的"缺少原始参数"掩盖根因（如：未关联工单时不能启用自动AI分析）。
            logger.warning(f"恢复日志拉取参数失败: {exc}")
            return None, str(exc)

    @classmethod
    def _normalize_command_content(cls, content: Any) -> dict[str, str]:
        """
        标准化 commandContent，避免键顺序差异导致匹配失败。
        :param content: 原始内容
        :return: 标准化后的字典
        """
        raw = dict(content or {}) if isinstance(content, dict) else cls._json_loads(content, {})
        return {str(key): str(value) for key, value in sorted(raw.items(), key=lambda item: item[0])}

    @classmethod
    def _parse_datetime(cls, value: date | datetime | str | None) -> datetime | None:
        """
        解析日期/时间输入。
        :param value: 日期、时间或字符串
        :return: datetime 对象
        """
        if value in (None, ""):
            return None
        if isinstance(value, datetime):
            return value
        if isinstance(value, date):
            return datetime.combine(value, dt_time.min)
        text = str(value).strip()
        if not text:
            return None
        for formatter in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d"):
            try:
                parsed = datetime.strptime(text[:19] if "T" in text or " " in text else text[:10], formatter)
                if formatter == "%Y-%m-%d":
                    return datetime.combine(parsed.date(), dt_time.min)
                return parsed
            except Exception:
                continue
        return datetime.fromisoformat(text.replace("Z", ""))

    @classmethod
    def _parse_external_datetime(cls, row: dict[str, Any]) -> datetime | None:
        """
        解析外部接口返回的创建时间。
        :param row: 外部接口单条数据
        :return: datetime 对象
        """
        created_value = row.get("created")
        if created_value not in (None, ""):
            try:
                return datetime.fromtimestamp(int(created_value) / 1000)
            except Exception:
                pass
        created_formatted = row.get("createdF")
        if created_formatted:
            try:
                return datetime.strptime(str(created_formatted), "%Y-%m-%d %H:%M:%S")
            except Exception:
                return None
        return None

    @classmethod
    def _is_target_log_entry(cls, entry_name: str) -> bool:
        """
        判断压缩包条目是否属于当前需要解析的 POS 日志文件。
        :param entry_name: 压缩包内文件路径
        :return: 是否为目标日志
        """
        file_name = PurePosixPath(entry_name).name.lower()
        return "_pos.log" in file_name

    @classmethod
    def _extract_command_result_url(cls, command_result: Any) -> str | None:
        """
        提取外部命令结果中的压缩包地址。
        :param command_result: 外部 commandResult 字段
        :return: 压缩包地址
        """
        payload = command_result if isinstance(command_result, dict) else cls._json_loads(command_result, {})
        return str(payload.get("url") or "").strip() or None

    @classmethod
    def _update_status(cls, db: Session, record_id: int, **kwargs) -> None:
        """
        更新日志拉取记录状态字段并提交。

        条件更新防护：仅当记录不处于终态（success/failed/exception/cancelled）时才写入，
        避免人工停止（置 cancelled）后后台线程把状态覆盖回 success/failed 的竞态。
        终态写入请通过传递 status 的更新配合此防护语义，恢复链路使用 DAO 直改。
        :param db: 数据库会话
        :param record_id: 记录ID
        :param kwargs: 更新字段
        :return: 无
        """
        kwargs["update_time"] = kwargs.get("update_time") or datetime.now()
        target_status = str(kwargs.get("status") or "").strip()
        terminal_statuses = {
            TicketLogPullStatus.SUCCESS.value,
            TicketLogPullStatus.FAILED.value,
            TicketLogPullStatus.EXCEPTION.value,
            TicketLogPullStatus.CANCELLED.value,
        }
        if target_status in terminal_statuses:
            # 终态无条件写入（本链路终态只在正常流程尾部或失败处理时写入）
            TicketLogPullDao.update_record(db, record_id, kwargs)
            db.commit()
            return
        # 非终态及无 status 的更新：只允许在记录仍非终态时生效，防止覆盖已停止/已完成的记录
        cls._update_record_if_not_terminal(db, record_id, kwargs)

    @classmethod
    def _update_record_if_not_terminal(cls, db: Session, record_id: int, data: dict) -> None:
        """
        仅当记录不处于终态时执行字段更新，返回是否发生更新。
        :param db: 数据库会话
        :param record_id: 记录ID
        :param data: 更新字段
        :return: 是否更新
        """
        terminal_statuses = {
            TicketLogPullStatus.SUCCESS.value,
            TicketLogPullStatus.FAILED.value,
            TicketLogPullStatus.EXCEPTION.value,
            TicketLogPullStatus.CANCELLED.value,
        }
        updated = (
            db.query(TicketLogPullRecord)
            .filter(
                TicketLogPullRecord.id == record_id,
                TicketLogPullRecord.status.notin_(terminal_statuses),
            )
            .update(data)
        )
        db.commit()
        return bool(updated)

    @classmethod
    def _fail_record(cls, db: Session, record_id: int, *, status: str, status_desc: str, error_message: str) -> None:
        """
        将记录标记为失败状态。
        :param db: 数据库会话
        :param record_id: 记录ID
        :param status: 失败状态编码
        :param status_desc: 状态说明
        :param error_message: 错误信息
        :return: 无
        """
        cls._update_status(
            db,
            record_id,
            status=status,
            status_desc=status_desc,
            is_error=True,
            error_message=error_message,
            finished_at=datetime.now(),
            update_by="system",
        )
        cls._maybe_converge_auto_ai_after_failure(db, record_id, error_message or status_desc)

    @classmethod
    def _maybe_converge_auto_ai_after_failure(cls, db: Session, record_id: int, failure_desc: str) -> None:
        """
        日志拉取失败终态后尝试收敛自动化 ai_analysis 排队标记。

        自动 AI 只在拉取成功后才真正创建任务，失败路径若不收敛，工单
        ai_analysis 步骤会永久停在 queued，发布状态卡在 processing_ai，
        内网拉取与自动群推送被无限期阻塞。是否收敛由
        TicketLogPullAiConvergenceService 的四重前置条件判定
        （自动化来源+自动AI快照、queued 排队标记、无活动 AI 任务、
        无其他进行中的自动化拉取），任何条件不满足直接跳过；
        收敛自身异常只记日志，绝不影响拉取主链路。

        :param db: 数据库会话
        :param record_id: 到达失败/异常终态的记录ID
        :param failure_desc: 失败原因描述
        :return: 无
        """
        try:
            record = TicketLogPullDao.get_record_meta_by_id(db, record_id)
            if not record:
                return
            if getattr(record, "pull_source_scene", None) == "feishu_command":
                reply_log_pull_result(record_id)
            TicketLogPullAiConvergenceService.converge_after_pull_failure(
                db,
                record,
                failure_desc=failure_desc,
            )
        except Exception as exc:
            db.rollback()
            logger.warning(f"日志拉取失败后自动AI步骤收敛异常: record_id={record_id}, error={exc}")

    @classmethod
    def _exception_record(
        cls,
        db: Session,
        record_id: int,
        *,
        status_desc: str,
        error_message: str,
        exception_detail: str,
    ) -> None:
        """
        将记录标记为程序异常状态。
        :param db: 数据库会话
        :param record_id: 记录ID
        :param status_desc: 状态说明
        :param error_message: 错误信息
        :param exception_detail: 异常堆栈
        :return: 无
        """
        try:
            cls._update_status(
                db,
                record_id,
                status=TicketLogPullStatus.EXCEPTION.value,
                status_desc=status_desc,
                is_error=True,
                error_message=error_message,
                exception_detail=exception_detail,
                finished_at=datetime.now(),
                update_by="system",
            )
            record = TicketLogPullDao.get_record_meta_by_id(db, record_id)
            if record:
                cls._add_ticket_event(
                    db,
                    ticket_id=record.ticket_id,
                    operator_id=None,
                    operator_name="system",
                    content="日志拉取流程异常",
                    event_data={"record_id": record.id, "error_message": error_message},
                )
                db.commit()
        except Exception as exc:
            db.rollback()
            logger.exception(exc)

    @classmethod
    def _get_storage_config_dict(cls, db: Session) -> dict[str, Any]:
        """
        读取日志拉取存储配置字典。
        :param db: 数据库会话
        :return: 配置字典
        """
        cls.ensure_param_config_rows(db)
        config_row = TicketLogPullDao.get_storage_config_row(db)
        payload = cls._json_loads(getattr(config_row, "config_value", None), {})
        return cls._normalize_storage_config(payload)

    @classmethod
    def get_storage_config_dict(cls, db: Session) -> dict[str, Any]:
        """
        读取日志拉取存储配置字典，供日志查看、搜索等子服务复用运行保护阈值。
        :param db: 数据库会话
        :return: 标准化后的日志拉取存储配置
        """
        return cls._get_storage_config_dict(db)

    @classmethod
    def _get_external_config_dict(cls, db: Session, environment: str | None = None) -> dict[str, Any]:
        """
        读取日志拉取外部接口配置字典，支持 group:item 格式和旧单环境 key 格式。

        新格式（推荐）：environment = "uat:uat2"
          从 groups["uat"]["items"]["uat2"] 获取配置

        旧格式（兼容）：environment = "uat2"
          升级后的 normalized 中 key 已是分组名，尝试：
          1. 直接 key 匹配分组 → 使用 defaultItem 或第一个子环境
          2. 遍历所有分组的子环境查找 key

        :param db: 数据库会话
        :param environment: 环境标识，空值会直接报错，避免历史记录误用默认环境
        :return: 指定 environment 的外部接口配置（单环境dict，包含 insertUrl/pageUrl/credentialBindingId/origin）
        """
        cls.ensure_param_config_rows(db)
        config_row = TicketLogPullDao.get_external_config_row(db)
        payload = cls._json_loads(getattr(config_row, "config_value", None), {})
        normalized = cls._normalize_external_config(payload)
        env_key = str(environment or "").strip()
        if not env_key:
            raise ValueError("日志拉取记录未保存环境信息，无法重新拉取")

        # 尝试 group:item 格式拆分
        if ":" in env_key:
            group_key, item_key = env_key.split(":", 1)
            group_config = normalized.get(group_key)
            if not isinstance(group_config, dict):
                raise ValueError(
                    f"日志拉取环境分组 '{group_key}' 不存在，"
                    f"当前可用分组：{', '.join(str(k) for k in normalized.keys()) or '无'}"
                )
            items = group_config.get("items") if isinstance(group_config.get("items"), dict) else {}
            item_config = items.get(item_key)
            if not isinstance(item_config, dict):
                available_items = ", ".join(str(k) for k in items.keys()) or "无"
                raise ValueError(
                    f"日志拉取子环境 '{item_key}' 在分组 '{group_key}' 中不存在，"
                    f"当前可用子环境：{available_items}"
                )
            return dict(item_config)

        # 旧格式兼容：直接 key 匹配
        if env_key in normalized:
            group_config = normalized.get(env_key)
            if not isinstance(group_config, dict):
                raise ValueError(f"日志拉取环境 '{env_key}' 配置无效")
            # 如果该分组配置包含 items，使用 defaultItem 或第一个子环境
            items = group_config.get("items") if isinstance(group_config.get("items"), dict) else {}
            if items:
                # 是分组格式，取 defaultItem 或第一个子环境
                default_item = str(group_config.get("defaultItem") or "").strip()
                if default_item and default_item in items:
                    return dict(items[default_item])
                first_key = next(iter(items.keys()))
                return dict(items[first_key])
            # 旧单环境配置（已升级但直接key匹配到了分组），item没有items字段时应直接返回该分组
            # 这种情况在升级后的格式中不存在，但作为兼容兜底
            return dict(group_config)

        # 旧格式兼容：直接 key 在旧多环境格式中查找（未升级前的配置）
        # 遍历所有分组及其子环境查找匹配
        for group_config in normalized.values():
            if not isinstance(group_config, dict):
                continue
            items = group_config.get("items") if isinstance(group_config.get("items"), dict) else {}
            if env_key in items:
                return dict(items[env_key])

        available_envs = ", ".join(str(key) for key in normalized.keys()) or "无"
        raise ValueError(
            f"日志拉取环境 '{env_key}' 不存在，请检查 ticket.logPull.external 配置，"
            f"当前可用环境：{available_envs}"
        )

    @classmethod
    def _load_normalized_external_config(cls, db: Session) -> dict[str, Any]:
        """
        读取并归一化日志拉取外部接口配置（统一分组格式）。

        环境选项、环境过滤的历史值展开等只读场景统一走这里，避免各处重复
        “确保配置行 → 读 sys_config → JSON 解析 → 归一化”的步骤。

        :param db: 数据库会话
        :return: 归一化后的分组配置 {group_key: {label, items, defaultItem}}
        """
        cls.ensure_param_config_rows(db)
        config_row = TicketLogPullDao.get_external_config_row(db)
        payload = cls._json_loads(getattr(config_row, "config_value", None), {})
        return cls._normalize_external_config(payload)

    @classmethod
    def _get_environment_options(cls, db: Session) -> list[TicketLogPullEnvironmentOptionModel]:
        """
        获取所有可用环境分组选项列表，并带上各分组下的子环境选项。

        子环境选项供前端把记录中的 `分组:子环境` 还原成中文名，避免表格里直接
        展示被截断的原始复合值。

        :param db: 数据库会话
        :return: 环境分组选项列表
        """
        normalized = cls._load_normalized_external_config(db)
        options: list[TicketLogPullEnvironmentOptionModel] = []
        for group_key, group_config in normalized.items():
            label = str(group_config.get("label") or group_key)
            items_config = (
                group_config.get("items") if isinstance(group_config.get("items"), dict) else {}
            )
            options.append(
                TicketLogPullEnvironmentOptionModel(
                    key=group_key,
                    label=label,
                    items=[
                        TicketLogPullEnvironmentItemOptionModel(
                            key=str(item_key),
                            label=str(item_config.get("label") or item_key),
                        )
                        for item_key, item_config in items_config.items()
                        if isinstance(item_config, dict)
                    ],
                )
            )
        return options

    @classmethod
    def resolve_environment_legacy_values(cls, db: Session, environment: str | None) -> list[str]:
        """
        解析环境分组下的子环境 key，供记录列表按环境过滤时兼容历史记录。

        环境分组改造前的记录 environment 只存子环境 key（如 uat2），按分组 uat
        过滤必须把这些 key 一并纳入匹配；改造后的记录存 uat:uat2，由 DAO 的
        前缀匹配覆盖，因此这里只返回子环境 key 本身。

        :param db: 数据库会话
        :param environment: 环境分组 key，包含 ":" 的复合值无需展开
        :return: 该分组下的子环境 key 列表；未传环境或分组不存在时返回空列表
        """
        env_key = str(environment or "").strip()
        if not env_key or ":" in env_key:
            return []
        group_config = cls._load_normalized_external_config(db).get(env_key)
        if not isinstance(group_config, dict):
            logger.debug(f"日志拉取记录按环境过滤：环境分组 {env_key} 不在外部接口配置中，仅按原值匹配")
            return []
        items_config = group_config.get("items") if isinstance(group_config.get("items"), dict) else {}
        return [str(item_key).strip() for item_key in items_config if str(item_key).strip()]

    @classmethod
    def resolve_env_item_services(
        cls, db: Session, group_key: str, vender_no: str
    ) -> list[TicketLogPullEnvResolveResultModel]:
        """
        根据环境分组和商家编号，解析出所有匹配的子环境列表。
        :param db: 数据库会话
        :param group_key: 环境分组 key，如 "uat"
        :param vender_no: 商家编号
        :return: 匹配到的子环境列表，可能为空
        """
        cls.ensure_param_config_rows(db)
        config_row = TicketLogPullDao.get_external_config_row(db)
        payload = cls._json_loads(getattr(config_row, "config_value", None), {})
        normalized = cls._normalize_external_config(payload)
        resolved_group_key = str(group_key or "").strip()
        resolved_vender_no = str(vender_no or "").strip()
        if not resolved_group_key:
            raise ValueError("环境分组 key 不能为空")
        if not resolved_vender_no:
            raise ValueError("商家编号不能为空")
        group_config = normalized.get(resolved_group_key)
        if not isinstance(group_config, dict):
            raise ValueError(f"环境分组 '{resolved_group_key}' 不存在，请检查 ticket.logPull.external 配置")
        items = group_config.get("items") if isinstance(group_config.get("items"), dict) else {}
        results: list[TicketLogPullEnvResolveResultModel] = []
        for item_key, item_config in items.items():
            if not isinstance(item_config, dict):
                continue
            vendor_filter = item_config.get("vendorFilter")
            if isinstance(vendor_filter, list) and (
                "*" in vendor_filter or resolved_vender_no in vendor_filter
            ):
                results.append(
                    TicketLogPullEnvResolveResultModel(
                        group_key=resolved_group_key,
                        group_label=str(group_config.get("label") or resolved_group_key),
                        item_key=str(item_key),
                        item_label=str(item_config.get("label") or item_key),
                        credential_binding_id=str(item_config.get("credentialBindingId") or "").strip(),
                    )
                )
        return results

    @classmethod
    def _add_ticket_event(
        cls,
        db: Session,
        *,
        ticket_id: int | None,
        operator_id: int | None,
        operator_name: str,
        content: str,
        event_data: dict[str, Any] | None,
    ) -> None:
        """
        追加工单日志分析事件，方便时间线复盘。
        :param db: 数据库会话
        :param ticket_id: 工单ID
        :param operator_id: 操作人ID
        :param operator_name: 操作人名称
        :param content: 事件说明
        :param event_data: 结构化数据
        :return: 无
        """
        if not ticket_id:
            return
        TicketDao.add_event_sync(
            db,
            TicketEvent(
                ticket_id=ticket_id,
                event_type=TicketEventType.LOG_ANALYSIS.value,
                operator_id=operator_id,
                operator_name=operator_name,
                content=content,
                event_data=event_data,
                create_time=datetime.now(),
            ),
        )

    @classmethod
    def _to_record_summary(cls, record: TicketLogPullRecord) -> dict[str, Any]:
        """
        将记录对象转换为最新摘要。
        :param record: 日志拉取记录
        :return: 摘要字典
        """
        command_content = record.command_content if isinstance(record.command_content, dict) else {}
        modify_time = (
            getattr(record, "modify_time", None)
            or command_content.get("modifyTime")
            or command_content.get("modify_time")
        )
        return {
            "id": record.id,
            "status": record.status,
            "statusDesc": record.status_desc,
            "isError": record.is_error,
            "errorMessage": record.error_message,
            "vendorId": record.vendor_id,
            "storeId": str(record.store_id or "").strip() or None,
            "posNo": record.pos_no,
            "modifyTime": modify_time,
            "createTime": record.create_time,
        }

    @classmethod
    def _to_record_list_item(cls, row: dict[str, Any] | TicketLogPullRecord) -> dict[str, Any]:
        """
        将记录对象转换为前端列表项。
        :param row: 数据库对象或已转换字典
        :return: 列表项字典
        """
        payload = row if isinstance(row, dict) else CamelCaseUtil.transform_result(row)
        command_content = payload.get("commandContent")
        store_id = payload.get("storeId")
        if store_id is not None:
            payload["storeId"] = str(store_id).strip() or None
        if isinstance(command_content, dict):
            if not payload.get("modifyTime"):
                payload["modifyTime"] = command_content.get("modifyTime")
            if not payload.get("path"):
                payload["path"] = command_content.get("path")
            if not payload.get("pullMethod"):
                payload["pullMethod"] = "path" if command_content.get("path") else "time"
        if not payload.get("path") and not payload.get("pullMethod"):
            payload["pullMethod"] = "time"
        payload["hasContent"] = bool(payload.get("compressedContent"))
        # 拉取人归一化：自动化记录展示"自动"标记；存量数据缺 pull_source 列时按
        # command_content._automation.autoCreated 兜底识别，人工记录展示 create_by。
        pull_source = str(payload.get("pullSource") or "").strip()
        automation_snapshot = (
            command_content.get("_automation") if isinstance(command_content, dict) else None
        )
        if not pull_source:
            is_auto_created = isinstance(automation_snapshot, dict) and automation_snapshot.get("autoCreated")
            pull_source = "automation" if is_auto_created else "manual"
        payload["pullSource"] = pull_source
        if not payload.get("pullSourceScene") and isinstance(automation_snapshot, dict):
            payload["pullSourceScene"] = automation_snapshot.get("scene")
        if pull_source == "automation":
            payload["puller"] = "自动拉取"
        else:
            payload["puller"] = str(payload.get("createBy") or "").strip() or "未知"
        payload.pop("compressedContent", None)
        payload.pop("exceptionDetail", None)
        return TicketLogPullListItemModel.model_validate(payload).model_dump(by_alias=True)

    @classmethod
    def _enrich_record_list_items(cls, db: Session, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """
        为日志拉取列表补充工单信息。
        :param db: 数据库会话
        :param rows: 日志拉取记录列表
        :return: 补充后的列表
        """
        if not rows:
            return []
        ticket_ids = [item.get("ticketId") for item in rows if item.get("ticketId")]
        ticket_map = {ticket.ticket_id: ticket for ticket in TicketDao.get_tickets_by_ids(db, ticket_ids)}
        enriched_rows: list[dict[str, Any]] = []
        for item in rows:
            payload = dict(item or {})
            ticket_id = payload.get("ticketId")
            ticket = ticket_map.get(ticket_id)
            if ticket:
                payload["ticketNo"] = ticket.ticket_no
                payload["ticketTitle"] = ticket.title
                payload["projectName"] = ticket.merchant_name
                payload["moduleName"] = ticket.module_name
            enriched_rows.append(cls._to_record_list_item(payload))
        return enriched_rows

    @classmethod
    def _build_ftp_storage_path(cls, config: dict[str, Any], relative_path: PurePosixPath) -> str:
        """
        构建 FTP 归档路径。
        :param config: 存储配置
        :param relative_path: 相对路径
        :return: FTP 完整路径
        """
        base_dir = str(config.get("ftp", {}).get("baseDir") or "").strip().replace("\\", "/")
        target_path = PurePosixPath(base_dir or "/") / relative_path
        return target_path.as_posix()

    @classmethod
    def _connect_ftp(cls, config: dict[str, Any]) -> FTP:
        """
        建立 FTP 连接。
        :param config: 存储配置
        :return: FTP 连接对象
        """
        ftp_config = config.get("ftp") if isinstance(config.get("ftp"), dict) else {}
        host = str(ftp_config.get("host") or "").strip()
        username = str(ftp_config.get("username") or "").strip()
        if not host:
            raise RuntimeError("FTP 存储未配置 host")
        if not username:
            raise RuntimeError("FTP 存储未配置 username")
        ftp = FTP()
        ftp.encoding = str(ftp_config.get("encoding") or "utf-8")
        ftp.connect(
            host=host,
            port=int(ftp_config.get("port") or 21),
            timeout=max(int(ftp_config.get("timeoutSec") or 15), 1),
        )
        ftp.login(username, str(ftp_config.get("password") or ""))
        ftp.set_pasv(bool(ftp_config.get("passive", True)))
        return ftp

    @classmethod
    def _ensure_ftp_directory(cls, ftp: FTP, directory: str) -> None:
        """
        递归创建 FTP 目录。
        :param ftp: FTP 连接
        :param directory: 目录路径
        :return: 无
        """
        normalized = PurePosixPath(directory or "/")
        current_path = ""
        for part in normalized.parts:
            if part in ("", ".", "/"):
                continue
            current_path = f"{current_path}/{part}" if current_path else part
            try:
                ftp.mkd(current_path)
            except error_perm as exc:
                message = str(exc)
                if "File exists" in message or message.startswith("550") or message.startswith("521"):
                    continue
                raise

    @classmethod
    def _upload_file_to_ftp(cls, config: dict[str, Any], target_path: str, source_file: Path) -> None:
        """
        将本地文件上传到 FTP。
        :param config: 存储配置
        :param target_path: FTP 目标路径
        :param source_file: 本地源文件
        :return: 无
        """
        ftp = cls._connect_ftp(config)
        try:
            directory = str(PurePosixPath(target_path).parent)
            if directory and directory not in (".", "/"):
                cls._ensure_ftp_directory(ftp, directory)
            with source_file.open("rb") as file_obj:
                ftp.storbinary(f"STOR {target_path}", file_obj)
        except ftp_errors as exc:
            raise RuntimeError(f"FTP 上传失败: {exc}") from exc
        finally:
            try:
                ftp.quit()
            except Exception:
                try:
                    ftp.close()
                except Exception:
                    pass


    # ------------------------------------------------------------------
    # 批9 异步化：配置/选项链 async 方法（语义与同步版逐行对照）
    # ------------------------------------------------------------------

    @classmethod
    async def _add_ticket_event_async(
        cls,
        db: AsyncSession,
        *,
        ticket_id: int | None,
        operator_id: int | None,
        operator_name: str,
        content: str,
        event_data: dict[str, Any] | None,
    ) -> None:
        """
        追加工单日志分析事件（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param ticket_id: 工单ID
        :param operator_id: 操作人ID
        :param operator_name: 操作人名称
        :param content: 事件说明
        :param event_data: 结构化数据
        :return: 无
        """
        if not ticket_id:
            return
        await TicketDao.add_event(
            db,
            TicketEvent(
                ticket_id=ticket_id,
                event_type=TicketEventType.LOG_ANALYSIS.value,
                operator_id=operator_id,
                operator_name=operator_name,
                content=content,
                event_data=event_data,
                create_time=datetime.now(),
            ),
        )

    @classmethod
    async def _log_chain_step_async(
        cls,
        query_db: AsyncSession,
        *,
        ticket_id: int | None,
        record_id: int | None,
        step: str,
        status: str,
        reason: str = "",
        detail: dict[str, Any] | None = None,
        operator_name: str = "system",
    ) -> None:
        """
        记录日志拉取链路步骤日志（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param ticket_id: 工单ID
        :param record_id: 日志拉取记录ID
        :param step: 当前步骤
        :param status: 步骤状态
        :param reason: 说明或跳过原因
        :param detail: 结构化详情
        :param operator_name: 操作人名称
        :return: 无
        """
        payload = {
            "record_id": record_id,
            "step": step,
            "status": status,
            "reason": reason,
            "detail": detail or {},
        }
        logger.info("日志拉取步骤: {}", payload)
        if ticket_id:
            await cls._add_ticket_event_async(
                query_db,
                ticket_id=ticket_id,
                operator_id=None,
                operator_name=operator_name,
                content=f"{step}:{status}",
                event_data=payload,
            )

    @classmethod
    async def ensure_param_config_rows_async(cls, query_db: AsyncSession) -> None:
        """
        初始化日志拉取相关系统参数（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :return: 无
        """
        if not await TicketLogPullDao.get_storage_config_row_async(query_db):
            payload = cls._default_storage_config()
            payload.pop("effectiveLocalDirectory", None)
            await TicketLogPullDao.save_storage_config_row_async(
                query_db,
                config_value=cls._json_dumps(payload),
                user_name="system",
            )
        # 每次初始化后按当前存储配置校准线程池并发数，覆盖默认值与历史配置。
        # 注意：这里直接读取存储行并归一化，不能复用 _get_storage_config_dict_async，
        # 否则其内部会再次调用 ensure_param_config_rows_async 导致无限递归。
        storage_row = await TicketLogPullDao.get_storage_config_row_async(query_db)
        storage_payload = cls._json_loads(getattr(storage_row, "config_value", None), {})
        max_workers = cls._normalize_storage_config(storage_payload).get("maxWorkers", 2)
        cls.apply_executor_max_workers(max_workers)
        if not await TicketLogPullDao.get_external_config_row_async(query_db):
            await TicketLogPullDao.save_external_config_row_async(
                query_db,
                config_value=cls._json_dumps(cls._default_external_config()),
                user_name="system",
            )
        if not await TicketLogPullDao.get_param_example_config_row_async(query_db):
            await TicketLogPullDao.save_config_row_async(
                query_db,
                config_key=TicketLogPullDao.PARAM_EXAMPLE_CONFIG_KEY,
                config_name=TicketLogPullDao.PARAM_EXAMPLE_CONFIG_NAME,
                config_value=cls._json_dumps(cls._default_parameter_examples()),
                user_name="system",
                remark="工单日志拉取 modifyTime/path 参数示例配置",
            )
        if not await TicketLogPullDao.get_vendor_config_row_async(query_db):
            await TicketLogPullDao.save_config_row_async(
                query_db,
                config_key=TicketLogPullDao.VENDOR_CONFIG_KEY,
                config_name=TicketLogPullDao.VENDOR_CONFIG_NAME,
                config_value="[]",
                user_name="system",
                remark='工单日志拉取商家配置，格式：[{"venderNo": "商户编号", "vendorName": "商家名称"}]',
            )

    @classmethod
    async def _get_storage_config_dict_async(cls, db: AsyncSession) -> dict[str, Any]:
        """
        读取日志拉取存储配置字典（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :return: 配置字典
        """
        await cls.ensure_param_config_rows_async(db)
        config_row = await TicketLogPullDao.get_storage_config_row_async(db)
        payload = cls._json_loads(getattr(config_row, "config_value", None), {})
        return cls._normalize_storage_config(payload)

    @classmethod
    async def get_storage_config_dict_async(cls, db: AsyncSession) -> dict[str, Any]:
        """
        读取日志拉取存储配置字典，供日志查看、搜索等子服务复用运行保护阈值（异步主方法）。
        :param db: 异步数据库会话
        :return: 标准化后的日志拉取存储配置
        """
        return await cls._get_storage_config_dict_async(db)

    @classmethod
    async def _get_external_config_dict_async(
        cls, db: AsyncSession, environment: str | None = None
    ) -> dict[str, Any]:
        """
        读取日志拉取外部接口配置字典（异步主方法，语义与同步版一致）。

        支持 group:item 格式和旧单环境 key 格式，解析规则与同步版一致。
        :param db: 异步数据库会话
        :param environment: 环境标识，空值会直接报错，避免历史记录误用默认环境
        :return: 指定 environment 的外部接口配置（单环境dict）
        """
        await cls.ensure_param_config_rows_async(db)
        config_row = await TicketLogPullDao.get_external_config_row_async(db)
        payload = cls._json_loads(getattr(config_row, "config_value", None), {})
        normalized = cls._normalize_external_config(payload)
        env_key = str(environment or "").strip()
        if not env_key:
            raise ValueError("日志拉取记录未保存环境信息，无法重新拉取")

        # 尝试 group:item 格式拆分
        if ":" in env_key:
            group_key, item_key = env_key.split(":", 1)
            group_config = normalized.get(group_key)
            if not isinstance(group_config, dict):
                raise ValueError(
                    f"日志拉取环境分组 '{group_key}' 不存在，"
                    f"当前可用分组：{', '.join(str(k) for k in normalized.keys()) or '无'}"
                )
            items = group_config.get("items") if isinstance(group_config.get("items"), dict) else {}
            item_config = items.get(item_key)
            if not isinstance(item_config, dict):
                available_items = ", ".join(str(k) for k in items.keys()) or "无"
                raise ValueError(
                    f"日志拉取子环境 '{item_key}' 在分组 '{group_key}' 中不存在，"
                    f"当前可用子环境：{available_items}"
                )
            return dict(item_config)

        # 旧格式兼容：直接 key 匹配
        if env_key in normalized:
            group_config = normalized.get(env_key)
            if not isinstance(group_config, dict):
                raise ValueError(f"日志拉取环境 '{env_key}' 配置无效")
            # 如果该分组配置包含 items，使用 defaultItem 或第一个子环境
            items = group_config.get("items") if isinstance(group_config.get("items"), dict) else {}
            if items:
                # 是分组格式，取 defaultItem 或第一个子环境
                default_item = str(group_config.get("defaultItem") or "").strip()
                if default_item and default_item in items:
                    return dict(items[default_item])
                first_key = next(iter(items.keys()))
                return dict(items[first_key])
            # 旧单环境配置（已升级但直接key匹配到了分组），item没有items字段时应直接返回该分组
            # 这种情况在升级后的格式中不存在，但作为兼容兜底
            return dict(group_config)

        # 旧格式兼容：直接 key 在旧多环境格式中查找（未升级前的配置）
        # 遍历所有分组及其子环境查找匹配
        for group_config in normalized.values():
            if not isinstance(group_config, dict):
                continue
            items = group_config.get("items") if isinstance(group_config.get("items"), dict) else {}
            for item_key, item_config in items.items():
                if item_key == env_key and isinstance(item_config, dict):
                    return dict(item_config)

        available_envs = ", ".join(str(key) for key in normalized.keys()) or "无"
        raise ValueError(
            f"日志拉取环境 '{env_key}' 不存在，请检查 ticket.logPull.external 配置，"
            f"当前可用环境：{available_envs}"
        )

    @classmethod
    async def get_storage_config_services_async(cls, query_db: AsyncSession) -> TicketLogPullStorageConfigModel:
        """
        获取日志拉取存储配置（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :return: 存储配置模型
        """
        return TicketLogPullStorageConfigModel.model_validate(await cls._get_storage_config_dict_async(query_db))

    @classmethod
    async def get_external_config_services_async(cls, query_db: AsyncSession) -> dict[str, Any]:
        """返回分组格式的日志拉取外部接口配置（异步主方法，语义与同步版一致）。"""
        await cls.ensure_param_config_rows_async(query_db)
        config_row = await TicketLogPullDao.get_external_config_row_async(query_db)
        payload = cls._json_loads(getattr(config_row, "config_value", None), {})
        return {"groups": cls._normalize_external_config(payload)}

    @classmethod
    async def save_external_config_services_async(
        cls, query_db: AsyncSession, config: dict[str, Any], current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """保存日志拉取外部接口配置（异步主方法，语义与同步版一致，归一化时移除旧内联认证 Header）。"""
        raw_groups = config.get("groups") if isinstance(config, dict) else {}
        normalized = cls._normalize_external_config(raw_groups)
        try:
            await TicketLogPullDao.save_external_config_row_async(
                query_db, config_value=cls._json_dumps(normalized), user_name=current_user.user.user_name
            )
            await query_db.commit()
            return CrudResponseModel(is_success=True, message="日志拉取外部接口配置已保存")
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def save_storage_config_services_async(
        cls, query_db: AsyncSession, config_model: TicketLogPullStorageConfigModel, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        保存日志拉取存储配置（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param config_model: 存储配置模型
        :param current_user: 当前登录用户
        :return: 保存结果
        """
        payload = cls._normalize_storage_config(config_model.model_dump(by_alias=True))
        payload.pop("effectiveLocalDirectory", None)
        try:
            await TicketLogPullDao.save_storage_config_row_async(
                query_db,
                config_value=cls._json_dumps(payload),
                user_name=cls._user_name(current_user),
            )
            await query_db.commit()
            # 并发数属于运行态资源，保存后立即按最新配置调整线程池。
            cls.apply_executor_max_workers(payload.get("maxWorkers", 2))
            return CrudResponseModel(is_success=True, message="日志拉取存储配置已保存")
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def get_post_process_config_services_async(
        cls, query_db: AsyncSession
    ) -> TicketLogPullPostProcessConfigModel:
        """
        获取日志下载完成后处理配置（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :return: 日志后处理配置模型
        """
        storage_config = await cls._get_storage_config_dict_async(query_db)
        return TicketLogPullPostProcessConfigModel.model_validate(
            {
                "postDownloadExtractEnabled": storage_config.get("postDownloadExtractEnabled"),
                "postDownloadVersionExtractEnabled": storage_config.get("postDownloadVersionExtractEnabled"),
                "postDownloadIndexEnabled": storage_config.get("postDownloadIndexEnabled"),
                "versionExtractPatterns": storage_config.get("versionExtractPatterns"),
            }
        )

    @classmethod
    async def save_post_process_config_services_async(
        cls, query_db: AsyncSession, config_model: TicketLogPullPostProcessConfigModel, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        保存日志下载完成后处理配置（异步主方法，语义与同步版一致）。

        只覆盖后处理开关与版本提取正则，并保留存储目录、FTP 和资源保护参数。
        :param query_db: 异步数据库会话
        :param config_model: 日志后处理配置模型
        :param current_user: 当前登录用户
        :return: 保存结果
        """
        current_config = await cls._get_storage_config_dict_async(query_db)
        post_process_payload = config_model.model_dump(by_alias=True)
        # 版本提取正则允许显式清空（回退默认正则），需从当前配置中剔除旧值避免被合并回来。
        if "versionExtractPatterns" in post_process_payload:
            current_config.pop("versionExtractPatterns", None)
        payload = cls._normalize_storage_config({**current_config, **post_process_payload})
        payload.pop("effectiveLocalDirectory", None)
        try:
            await TicketLogPullDao.save_storage_config_row_async(
                query_db,
                config_value=cls._json_dumps(payload),
                user_name=cls._user_name(current_user),
            )
            await query_db.commit()
            return CrudResponseModel(is_success=True, message="日志拉取后处理配置已保存")
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def _load_normalized_external_config_async(cls, db: AsyncSession) -> dict[str, Any]:
        """
        读取并归一化日志拉取外部接口配置（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :return: 归一化后的分组配置
        """
        await cls.ensure_param_config_rows_async(db)
        config_row = await TicketLogPullDao.get_external_config_row_async(db)
        payload = cls._json_loads(getattr(config_row, "config_value", None), {})
        return cls._normalize_external_config(payload)

    @classmethod
    async def _get_environment_options_async(cls, db: AsyncSession) -> list[TicketLogPullEnvironmentOptionModel]:
        """
        获取所有可用环境分组选项列表（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :return: 环境分组选项列表
        """
        normalized = await cls._load_normalized_external_config_async(db)
        options: list[TicketLogPullEnvironmentOptionModel] = []
        for group_key, group_config in normalized.items():
            label = str(group_config.get("label") or group_key)
            items_config = (
                group_config.get("items") if isinstance(group_config.get("items"), dict) else {}
            )
            options.append(
                TicketLogPullEnvironmentOptionModel(
                    key=group_key,
                    label=label,
                    items=[
                        TicketLogPullEnvironmentItemOptionModel(
                            key=str(item_key),
                            label=str(item_config.get("label") or item_key),
                        )
                        for item_key, item_config in items_config.items()
                        if isinstance(item_config, dict)
                    ],
                )
            )
        return options

    @classmethod
    async def resolve_environment_legacy_values_async(
        cls, db: AsyncSession, environment: str | None
    ) -> list[str]:
        """
        解析环境分组下的子环境 key（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param environment: 环境分组 key，包含 ":" 的复合值无需展开
        :return: 该分组下的子环境 key 列表
        """
        env_key = str(environment or "").strip()
        if not env_key or ":" in env_key:
            return []
        group_config = (await cls._load_normalized_external_config_async(db)).get(env_key)
        if not isinstance(group_config, dict):
            logger.debug(f"日志拉取记录按环境过滤：环境分组 {env_key} 不在外部接口配置中，仅按原值匹配")
            return []
        items_config = group_config.get("items") if isinstance(group_config.get("items"), dict) else {}
        return [str(item_key).strip() for item_key in items_config if str(item_key).strip()]

    @classmethod
    async def get_vendor_store_options_services_async(
        cls, query_db: AsyncSession, vender_no: str | None = None, environment: str | None = None
    ) -> TicketLogPullVendorStoreOptionsModel:
        """
        获取日志拉取页面使用的商家及按需加载的门店选项（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param vender_no: 可选商户编号，传入后只查询该商户的门店
        :param environment: 可选环境分组 key，传入后门店只返回该环境的配置
        :return: 商家/门店联动配置
        """
        await cls.ensure_param_config_rows_async(query_db)
        vendor_config_row = await TicketLogPullDao.get_vendor_config_row_async(query_db)
        raw_vendors = cls._json_loads(getattr(vendor_config_row, "config_value", None), [])
        vendors = cls._normalize_vendor_options(raw_vendors)
        config_row = await TicketLogPullDao.get_param_example_config_row_async(query_db)
        raw_examples = cls._json_loads(getattr(config_row, "config_value", None), [])
        resolved_vender_no = str(vender_no or "").strip()
        stores = (
            cls._build_store_options(
                await TicketLogPullDao.list_store_configs_by_vender_no_async(
                    query_db, resolved_vender_no, environment=environment
                )
            )
            if resolved_vender_no
            else []
        )
        return TicketLogPullVendorStoreOptionsModel(
            environments=await cls._get_environment_options_async(query_db),
            vendors=vendors,
            stores=stores,
            parameter_examples=cls._normalize_parameter_examples(raw_examples),
        )

    @classmethod
    async def get_vendor_config_services_async(cls, query_db: AsyncSession) -> TicketLogPullVendorConfigSaveModel:
        """
        读取商家清单与参数示例配置（「拉取配置」弹窗用，管理口径返回原始数据）。
        :param query_db: 异步数据库会话
        :return: vendors 与 parameterExamples 两个键的清洗后配置
        """
        await cls.ensure_param_config_rows_async(query_db)
        vendor_row = await TicketLogPullDao.get_vendor_config_row_async(query_db)
        example_row = await TicketLogPullDao.get_param_example_config_row_async(query_db)
        # 复用 options 的清洗逻辑（trim/去重/剔空行），保证返回项即生效项
        vendors = [
            TicketLogPullVendorConfigItemModel(vender_no=item.vender_no, vendor_name=item.vendor_name)
            for item in cls._normalize_vendor_options(cls._json_loads(getattr(vendor_row, "config_value", None), []))
        ]
        examples = [
            TicketLogPullParamExampleItemModel(name=item.get("name", ""), value=item.get("value", ""))
            for item in cls._normalize_parameter_examples(
                cls._json_loads(getattr(example_row, "config_value", None), [])
            )
            if isinstance(item, dict)
        ]
        return TicketLogPullVendorConfigSaveModel(vendors=vendors, parameter_examples=examples)

    @classmethod
    async def save_vendor_config_services_async(
        cls,
        query_db: AsyncSession,
        save_model: TicketLogPullVendorConfigSaveModel,
        *,
        user_name: str | None,
    ) -> TicketLogPullVendorConfigSaveModel:
        """
        保存商家清单与参数示例配置（按键 upsert 两个 sys_config 键，保存后即生效）。
        保存时统一清洗：trim、剔除空行、商家编号去重（与 options 读取口径一致）。
        :param query_db: 异步数据库会话
        :param save_model: 待保存的商家清单与参数示例
        :param user_name: 操作人（审计字段）
        :return: 保存后的配置（清洗结果回显）
        """
        vendors_payload: list[dict[str, str]] = []
        seen_vender_nos: set[str] = set()
        for item in save_model.vendors:
            vender_no = str(item.vender_no or "").strip()
            vendor_name = str(item.vendor_name or "").strip()
            if not vender_no or not vendor_name or vender_no in seen_vender_nos:
                continue
            seen_vender_nos.add(vender_no)
            vendors_payload.append({"venderNo": vender_no, "vendorName": vendor_name})

        examples_payload: list[dict[str, str]] = []
        for item in save_model.parameter_examples:
            name = str(item.name or "").strip()
            value = str(item.value or "").strip()
            if not name or not value:
                continue
            examples_payload.append({"name": name, "value": value})

        await TicketLogPullDao.save_config_row_async(
            query_db,
            config_key=TicketLogPullDao.VENDOR_CONFIG_KEY,
            config_name=TicketLogPullDao.VENDOR_CONFIG_NAME,
            config_value=cls._json_dumps(vendors_payload),
            user_name=user_name or "system",
            remark='工单日志拉取商家配置，格式：[{"venderNo": "商户编号", "vendorName": "商家名称"}]',
        )
        await TicketLogPullDao.save_config_row_async(
            query_db,
            config_key=TicketLogPullDao.PARAM_EXAMPLE_CONFIG_KEY,
            config_name=TicketLogPullDao.PARAM_EXAMPLE_CONFIG_NAME,
            config_value=cls._json_dumps(examples_payload),
            user_name=user_name or "system",
            remark="工单日志拉取 modifyTime/path 参数示例配置",
        )
        await query_db.commit()
        return await cls.get_vendor_config_services_async(query_db)

    @classmethod
    async def resolve_env_item_services_async(
        cls, db: AsyncSession, group_key: str, vender_no: str
    ) -> list[TicketLogPullEnvResolveResultModel]:
        """
        根据环境分组和商家编号，解析出所有匹配的子环境列表（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param group_key: 环境分组 key，如 "uat"
        :param vender_no: 商家编号
        :return: 匹配到的子环境列表，可能为空
        """
        await cls.ensure_param_config_rows_async(db)
        config_row = await TicketLogPullDao.get_external_config_row_async(db)
        payload = cls._json_loads(getattr(config_row, "config_value", None), {})
        normalized = cls._normalize_external_config(payload)
        resolved_group_key = str(group_key or "").strip()
        resolved_vender_no = str(vender_no or "").strip()
        if not resolved_group_key:
            raise ValueError("环境分组 key 不能为空")
        if not resolved_vender_no:
            raise ValueError("商家编号不能为空")
        group_config = normalized.get(resolved_group_key)
        if not isinstance(group_config, dict):
            raise ValueError(f"环境分组 '{resolved_group_key}' 不存在，请检查 ticket.logPull.external 配置")
        items = group_config.get("items") if isinstance(group_config.get("items"), dict) else {}
        results: list[TicketLogPullEnvResolveResultModel] = []
        for item_key, item_config in items.items():
            if not isinstance(item_config, dict):
                continue
            vendor_filter = item_config.get("vendorFilter")
            if isinstance(vendor_filter, list) and (
                "*" in vendor_filter or resolved_vender_no in vendor_filter
            ):
                results.append(
                    TicketLogPullEnvResolveResultModel(
                        group_key=resolved_group_key,
                        group_label=str(group_config.get("label") or resolved_group_key),
                        item_key=str(item_key),
                        item_label=str(item_config.get("label") or item_key),
                        credential_binding_id=str(item_config.get("credentialBindingId") or "").strip(),
                    )
                )
        return results


    @classmethod
    async def get_store_config_list_services_async(
        cls, query_db: AsyncSession, query: TicketLogPullStoreConfigQueryModel
    ):
        """
        查询门店配置列表（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param query: 查询参数
        :return: 分页结果
        """
        result = await TicketLogPullDao.list_store_configs_async(query_db, query)
        if query.is_page:
            result.rows = [CamelCaseUtil.transform_result(row) for row in result.rows]
            return result
        return [CamelCaseUtil.transform_result(row) for row in result]

    @classmethod
    async def import_store_config_services_async(
        cls,
        query_db: AsyncSession,
        file_content: bytes,
        import_mode: str,
        current_user: CurrentUserModel,
        environment: str | None = None,
    ) -> CrudResponseModel:
        """
        导入门店配置（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param file_content: Excel 文件内容
        :param import_mode: 导入方式，incremental 或 overwrite
        :param current_user: 当前登录用户
        :param environment: 环境分组 key，本次导入的门店归属该环境
        :return: 导入结果
        """
        resolved_environment = str(environment or "").strip()
        if not resolved_environment:
            return CrudResponseModel(is_success=False, message="导入门店配置必须选择环境")
        workbook = load_workbook(filename=BytesIO(file_content), data_only=True)
        sheet = workbook.active
        header_map = cls._build_store_header_map([cell.value for cell in sheet[1]])
        rows: list[tuple[int, dict[str, Any]]] = []
        for row_index, row in enumerate(sheet.iter_rows(min_row=2, values_only=True), 2):
            row_data = cls._read_store_row(row, header_map)
            if not any(value not in (None, "") for value in row_data.values()):
                continue
            rows.append((row_index, row_data))

        normalized_mode = str(import_mode or "incremental").strip().lower()
        if normalized_mode not in {"incremental", "overwrite"}:
            return CrudResponseModel(is_success=False, message="导入方式仅支持 incremental 或 overwrite")

        try:
            existing_store_map: dict[tuple[str, str, str, str], TicketLogPullStoreConfig] = {}
            if normalized_mode == "overwrite":
                # 覆盖导入只清空所选环境的旧数据，其他环境配置保持不变。
                deleted_count = await TicketLogPullDao.delete_store_configs_by_environment_async(
                    query_db, resolved_environment
                )
                await query_db.commit()
                logger.info(
                    f"门店配置导入-覆盖模式：清空环境 {resolved_environment} 旧数据 {deleted_count} 条"
                )
            else:
                # 先把已有配置放入内存，避免逐行查库和重复 flush。
                for store in await TicketLogPullDao.list_all_store_configs_async(query_db):
                    match_key = cls._build_store_config_match_key(store)
                    if any(match_key):
                        existing_store_map[match_key] = store

            summary = {
                "totalRows": len(rows),
                "insertedCount": 0,
                "updatedCount": 0,
                "failedRows": [],
                "importMode": normalized_mode,
                "environment": resolved_environment,
            }
            now = datetime.now()
            # 每 BATCH_SIZE 条提交一次，避免单次事务过大导致超时
            BATCH_SIZE = 100
            for batch_start in range(0, len(rows), BATCH_SIZE):
                batch = rows[batch_start:batch_start + BATCH_SIZE]
                for row_index, row in batch:
                    try:
                        store = cls._build_store_config_entity(row, now, environment=resolved_environment)
                        match_key = cls._build_store_config_match_key(store)
                        # 四元组每一项都必须非空：environment 由入口强制，vender_no/org_no/sap_org_no 缺一即为残缺键。
                        # 不能用 any——environment 恒非空会让 any 永远为真，校验形同虚设（2026-10-20 生产事故）。
                        if not all(match_key):
                            raise ValueError("环境/vender_no/org_no/sap_org_no 均为必填，去重键不允许存在空值")

                        existing = existing_store_map.get(match_key)
                        if existing:
                            for field in (
                                "environment",
                                "group_no",
                                "vender_no",
                                "region_no",
                                "org_no",
                                "org_name",
                                "sap_org_no",
                                "platform_no",
                                "parent_org_no",
                                "perm_node_id",
                                "org_type",
                                "company_no",
                                "city_no",
                                "biz_type_no",
                                "status",
                                "created",
                                "modifid",
                                "open_date",
                                "language_desc",
                            ):
                                setattr(existing, field, getattr(store, field))
                            summary["updatedCount"] += 1
                        else:
                            query_db.add(store)
                            existing_store_map[match_key] = store
                            summary["insertedCount"] += 1

                    except Exception as exc:
                        summary["failedRows"].append({"row": row_index, "reason": str(exc)})
                        logger.warning(
                            f"门店配置导入-第 {row_index} 行失败：{exc}"
                        )
                # 每批结束后提交一次，避免 session 膨胀和单次 commit 超时
                await query_db.commit()
                logger.info(
                    f"门店配置导入-已提交批次 batch_start={batch_start}，"
                    f"当前累计 新增={summary['insertedCount']} "
                    f"更新={summary['updatedCount']} "
                    f"失败={len(summary['failedRows'])}"
                )
            return CrudResponseModel(is_success=True, message="门店配置导入完成", result=summary)
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def get_project_vendor_map_list_services_async(
        cls, query_db: AsyncSession, query: TicketLogPullProjectVendorMapQueryModel
    ):
        """
        查询项目商家映射列表（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param query: 查询参数
        :return: 分页结果
        """
        result = await TicketLogPullDao.list_project_vendor_maps_async(query_db, query)
        if query.is_page:
            result.rows = [CamelCaseUtil.transform_result(row) for row in result.rows]
            return result
        return [CamelCaseUtil.transform_result(row) for row in result]

    @classmethod
    async def get_project_vendor_map_options_services_async(cls, query_db: AsyncSession) -> list[dict[str, Any]]:
        """
        获取全部项目商家映射选项（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :return: 映射列表
        """
        rows = await TicketLogPullDao.list_all_project_vendor_maps_async(query_db)
        return [CamelCaseUtil.transform_result(row) for row in rows]

    @classmethod
    async def get_project_vendor_map_by_project_services_async(
        cls, query_db: AsyncSession, project_id: int
    ) -> TicketLogPullProjectVendorMapModel | None:
        """
        根据项目ID获取商家映射（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param project_id: 项目ID
        :return: 映射信息
        """
        row = await TicketLogPullDao.get_project_vendor_map_by_project_id_async(query_db, project_id)
        return TicketLogPullProjectVendorMapModel.model_validate(row) if row else None

    @classmethod
    async def save_project_vendor_map_services_async(
        cls,
        query_db: AsyncSession,
        payload: TicketLogPullProjectVendorMapUpsertModel,
        current_user: CurrentUserModel,
    ) -> CrudResponseModel:
        """
        保存项目商家映射（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param payload: 保存参数
        :param current_user: 当前登录用户
        :return: 保存结果
        """
        now = datetime.now()
        try:
            saved = await TicketLogPullDao.save_project_vendor_map_async(
                query_db,
                TicketLogPullProjectVendorMap(
                    project_id=int(payload.project_id),
                    project_name=str(payload.project_name or "").strip(),
                    vender_no=str(payload.vender_no or "").strip(),
                    created=now,
                    modifid=now,
                ),
            )
            await query_db.commit()
            await cls._log_chain_step_async(
                query_db,
                ticket_id=None,
                record_id=int(saved.id),
                step="project-vendor-map",
                status="saved",
                reason="项目商家映射已保存",
                detail={
                    "projectId": saved.project_id,
                    "venderNo": saved.vender_no,
                    "user": cls._user_name(current_user),
                },
            )
            return CrudResponseModel(
                is_success=True,
                message="项目商家映射已保存",
                result=CamelCaseUtil.transform_result(saved),
            )
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def _enrich_record_list_items_async(
        cls, db: AsyncSession, rows: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """
        为日志拉取列表补充工单信息（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param rows: 日志拉取记录列表
        :return: 补充后的列表
        """
        if not rows:
            return []
        ticket_ids = [item.get("ticketId") for item in rows if item.get("ticketId")]
        tickets = await TicketDao.get_tickets_by_ids_async(db, ticket_ids)
        ticket_map = {ticket.ticket_id: ticket for ticket in tickets}
        enriched_rows: list[dict[str, Any]] = []
        for item in rows:
            payload = dict(item or {})
            ticket_id = payload.get("ticketId")
            ticket = ticket_map.get(ticket_id)
            if ticket:
                payload["ticketNo"] = ticket.ticket_no
                payload["ticketTitle"] = ticket.title
                payload["projectName"] = ticket.merchant_name
                payload["moduleName"] = ticket.module_name
            enriched_rows.append(cls._to_record_list_item(payload))
        return enriched_rows

    @classmethod
    async def list_log_pull_records_services_async(cls, query_db: AsyncSession, query: TicketLogPullQueryModel):
        """
        查询工单日志拉取记录列表（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param query: 查询参数
        :return: 分页结果
        """
        result = await TicketLogPullDao.list_ticket_records_async(query_db, query)
        if query.is_page:
            result.rows = [cls._to_record_list_item(row) for row in result.rows]
            return result
        return [cls._to_record_list_item(row) for row in result]

    @classmethod
    async def list_log_pull_management_records_services_async(
        cls, query_db: AsyncSession, query: TicketLogPullQueryModel
    ):
        """
        查询日志拉取管理页记录（异步主方法，语义与同步版一致）。

        环境筛选同样按「分组 key / 分组:子环境 / 该分组下的历史子环境 key」匹配。
        :param query_db: 异步数据库会话
        :param query: 查询参数
        :return: 分页结果或列表
        """
        environment_legacy_values = await cls.resolve_environment_legacy_values_async(
            query_db, query.environment
        )
        result = await TicketLogPullDao.list_log_pull_records_async(
            query_db, query, environment_legacy_values=environment_legacy_values
        )
        if query.is_page:
            result.rows = await cls._enrich_record_list_items_async(query_db, result.rows)
            return result
        return await cls._enrich_record_list_items_async(query_db, result)

    @classmethod
    async def create_log_pull_services_async(
        cls,
        query_db: AsyncSession,
        ticket_id: int | None,
        payload: TicketLogPullCreateModel,
        current_user: CurrentUserModel,
        *,
        pull_source: str = "manual",
        pull_source_scene: str | None = None,
        diagnosis_task_id: str | None = None,
    ) -> CrudResponseModel:
        """
        创建日志拉取记录并触发后台执行（异步主方法，语义与同步版一致）。

        后台执行仍通过 queue_record 投递到专用线程池，与本异步链路解耦。
        :param query_db: 异步数据库会话
        :param ticket_id: 工单ID，允许为空表示独立管理记录
        :param payload: 日志拉取参数
        :param current_user: 当前登录用户
        :param pull_source: 拉取来源，manual 人工创建（默认），automation 自动化链路创建
        :param pull_source_scene: 自动拉取触发场景（manual_create/ai_self_service 等，详见枚举）
        :param diagnosis_task_id: 发起拉取的AI分析任务ID（ai_self_service 场景回填，审计追溯用）
        :return: 创建结果
        """
        resolved_ticket_id = ticket_id if ticket_id is not None else payload.ticket_id
        ticket = await TicketDao.get_ticket_by_id(query_db, resolved_ticket_id) if resolved_ticket_id else None
        if resolved_ticket_id and not ticket:
            await cls._log_chain_step_async(
                query_db,
                ticket_id=resolved_ticket_id,
                record_id=None,
                step="create-log-pull",
                status="skipped",
                reason="工单不存在",
            )
            return CrudResponseModel(is_success=False, message="工单不存在")

        storage_config = await cls._get_storage_config_dict_async(query_db)
        storage_mode = str(payload.storage_mode or storage_config.get("mode") or "local").strip().lower()
        if storage_mode not in {"local", "ftp"}:
            storage_mode = "local"
        now = datetime.now()
        command_content = cls._build_command_content(payload)
        log_begin_time, log_end_time = cls._resolve_log_time_range(payload)
        has_explicit_range = cls._has_explicit_log_time_range(payload)
        if has_explicit_range and (not log_begin_time or not log_end_time):
            await cls._log_chain_step_async(
                query_db,
                ticket_id=resolved_ticket_id,
                record_id=None,
                step="create-log-pull",
                status="skipped",
                reason="日志时间范围填写不完整",
            )
            return CrudResponseModel(is_success=False, message="日志时间范围填写不完整")
        if log_begin_time and log_end_time and log_begin_time > log_end_time:
            await cls._log_chain_step_async(
                query_db,
                ticket_id=resolved_ticket_id,
                record_id=None,
                step="create-log-pull",
                status="skipped",
                reason="日志开始时间不能晚于结束时间",
            )
            return CrudResponseModel(is_success=False, message="日志开始时间不能晚于结束时间")

        # 校验门店：store_id 不能为空，否则传给外部接口必然失败
        resolved_store_id = str(payload.store_id or "").strip()
        if not resolved_store_id:
            await cls._log_chain_step_async(
                query_db,
                ticket_id=resolved_ticket_id,
                record_id=None,
                step="create-log-pull",
                status="skipped",
                reason="门店（storeId）不能为空，请输入正确的 org_no",
            )
            return CrudResponseModel(is_success=False, message="门店（storeId）不能为空，请输入正确的 org_no")

        try:
            record = await TicketLogPullDao.add_record_async(
                query_db,
                TicketLogPullRecord(
                    ticket_id=resolved_ticket_id,
                    environment=str(payload.environment or "").strip() or None,
                    vendor_id=payload.vendor_id,
                    store_id=payload.store_id,
                    pos_no=payload.pos_no,
                    command_type=1,
                    command_data_type=payload.command_data_type,
                    command_content=command_content,
                    log_begin_time=log_begin_time if has_explicit_range else None,
                    log_end_time=log_end_time if has_explicit_range else None,
                    storage_mode=storage_mode,
                    status=TicketLogPullStatus.CREATED.value,
                    status_desc="已创建，等待后台执行",
                    pull_source=str(pull_source or "manual").strip() or "manual",
                    pull_source_scene=str(pull_source_scene or "").strip() or None,
                    diagnosis_task_id=str(diagnosis_task_id or "").strip() or None,
                    is_error=False,
                    create_by=cls._user_name(current_user),
                    update_by=cls._user_name(current_user),
                    create_time=now,
                    update_time=now,
                ),
            )
            await cls._add_ticket_event_async(
                query_db,
                ticket_id=resolved_ticket_id,
                operator_id=cls._user_id(current_user),
                operator_name=cls._user_name(current_user),
                content="提交日志拉取申请",
                event_data={
                    "record_id": record.id,
                    "vendor_id": payload.vendor_id,
                    "store_id": payload.store_id,
                    "pos_no": payload.pos_no,
                    "command_data_type": payload.command_data_type,
                    "storage_mode": storage_mode,
                    "log_begin_time": log_begin_time,
                    "log_end_time": log_end_time,
                    "auto_ai_enabled": bool(payload.auto_ai_enabled),
                    "ai_agent_code": str(payload.ai_agent_code or "").strip() or None,
                    "ai_provider_code": str(payload.ai_provider_code or "").strip() or None,
                },
            )
            await cls._log_chain_step_async(
                query_db,
                ticket_id=resolved_ticket_id,
                record_id=record.id,
                step="create-log-pull",
                status="created",
                reason="日志拉取记录已创建，等待后台执行",
                detail={
                    "vendorId": payload.vendor_id,
                    "storeId": payload.store_id,
                    "posNo": payload.pos_no,
                    "commandDataType": payload.command_data_type,
                },
            )
            await query_db.commit()
            cls.queue_record(record.id)
            await cls._log_chain_step_async(
                query_db,
                ticket_id=resolved_ticket_id,
                record_id=record.id,
                step="create-log-pull",
                status="queued",
                reason="后台任务已入队",
            )
            return CrudResponseModel(
                is_success=True,
                message="日志拉取任务已提交",
                result=CamelCaseUtil.transform_result(record),
            )
        except Exception:
            await query_db.rollback()
            raise

    @classmethod
    async def retry_log_pull_services_async(
        cls, query_db: AsyncSession, record_id: int, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        基于原记录重新提交日志拉取任务（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param record_id: 原日志拉取记录ID
        :param current_user: 当前登录用户
        :return: 重新提交结果
        """
        record = await TicketLogPullDao.get_record_meta_by_id_async(query_db, record_id)
        if not record:
            await cls._log_chain_step_async(
                query_db,
                ticket_id=None,
                record_id=record_id,
                step="retry-log-pull",
                status="skipped",
                reason="日志拉取记录不存在",
            )
            return CrudResponseModel(is_success=False, message="日志拉取记录不存在")
        if record.status in cls.ACTIVE_STATUSES:
            await cls._log_chain_step_async(
                query_db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="retry-log-pull",
                status="skipped",
                reason="当前日志拉取任务仍在执行中",
            )
            return CrudResponseModel(is_success=False, message="当前日志拉取任务仍在执行中，暂不能重新拉取")
        payload, payload_error = cls._build_retry_payload(record)
        if not payload:
            skip_reason = "当前记录缺少可重新拉取的原始参数"
            # 校验器真实失败原因拼进链路日志，便于排查；前端文案保持简洁统一
            if payload_error:
                skip_reason = f"{skip_reason}：{payload_error}"
            await cls._log_chain_step_async(
                query_db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="retry-log-pull",
                status="skipped",
                reason=skip_reason,
            )
            return CrudResponseModel(is_success=False, message=skip_reason)
        if not str(payload.environment or "").strip():
            await cls._log_chain_step_async(
                query_db,
                ticket_id=record.ticket_id,
                record_id=record.id,
                step="retry-log-pull",
                status="skipped",
                reason="当前记录缺少环境信息，无法重新拉取",
            )
            return CrudResponseModel(is_success=False, message="当前记录缺少环境信息，无法重新拉取")
        await cls._log_chain_step_async(
            query_db,
            ticket_id=record.ticket_id,
            record_id=record.id,
            step="retry-log-pull",
            status="requested",
            reason="重新拉取已重新提交",
        )
        return await cls.create_log_pull_services_async(query_db, record.ticket_id, payload, current_user)

    @classmethod
    async def stop_log_pull_services_async(
        cls, db: AsyncSession, record_id: int, current_user: CurrentUserModel
    ) -> CrudResponseModel:
        """
        停止指定的日志拉取记录（异步主方法，语义与同步版一致）。

        协作式取消：在下次检查点生效，保留已有进度。
        :param db: 异步数据库会话
        :param record_id: 记录ID
        :param current_user: 当前登录用户
        :return: 操作结果
        """
        record = await TicketLogPullDao.get_record_meta_by_id_async(db, record_id)
        if not record:
            return CrudResponseModel(is_success=False, message="日志拉取记录不存在")
        if record.status not in cls.ACTIVE_STATUSES:
            return CrudResponseModel(is_success=False, message=f"当前状态({record.status})不允许停止")
        now = datetime.now()
        await TicketLogPullDao.update_record_async(
            db,
            record_id,
            {
                "status": TicketLogPullStatus.CANCELLED.value,
                "status_desc": "已标记停止",
                "is_error": False,
                "update_by": cls._user_name(current_user),
                "update_time": now,
            },
        )
        await cls._add_ticket_event_async(
            db,
            ticket_id=record.ticket_id,
            operator_id=cls._user_id(current_user),
            operator_name=cls._user_name(current_user),
            content="日志拉取任务已停止",
            event_data={"record_id": record.id, "status": record.status, "stopped_at": now.isoformat()},
        )
        await db.commit()
        return CrudResponseModel(
            is_success=True,
            message="已请求停止任务",
            result={"recordId": record_id, "status": TicketLogPullStatus.CANCELLED.value},
        )

    @classmethod
    async def count_ai_self_pulls_async(cls, query_db: AsyncSession, *, task_id: str | None, ticket_id: int) -> int:
        """
        统计某次 AI 诊断（或工单维度）已发起的自助拉取次数（MCP 拉取预算用）。
        :param query_db: 异步数据库会话
        :param task_id: AI 分析任务ID（当前版本按工单维度统计，task_id 预留）
        :param ticket_id: 工单ID
        :return: ai_self_service 场景的拉取记录数
        """
        from sqlalchemy import func, select

        from modules.ticket.entity.do.ticket_log_pull_do import TicketLogPullRecord

        stmt = (
            select(func.count())
            .select_from(TicketLogPullRecord)
            .where(
                TicketLogPullRecord.ticket_id == ticket_id,
                TicketLogPullRecord.pull_source_scene == "ai_self_service",
            )
        )
        return int((await query_db.execute(stmt)).scalar() or 0)

    @classmethod
    async def get_pull_record_for_mcp_async(cls, query_db: AsyncSession, record_id: str | int, ticket_id: int):
        """
        MCP 轮询用记录查询：校验记录归属工单，防止跨工单读取。
        :param query_db: 异步数据库会话
        :param record_id: 拉取记录ID
        :param ticket_id: 工单ID
        :return: 记录实体或 None
        """
        from sqlalchemy import select

        from modules.ticket.entity.do.ticket_log_pull_do import TicketLogPullRecord

        try:
            resolved_record_id = int(record_id)
        except (TypeError, ValueError):
            return None
        stmt = select(TicketLogPullRecord).where(
            TicketLogPullRecord.id == resolved_record_id,
            TicketLogPullRecord.ticket_id == ticket_id,
        )
        return (await query_db.execute(stmt)).scalars().first()

    @classmethod
    async def get_log_pull_content_services_async(
        cls, query_db: AsyncSession, record_id: int, query: TicketLogPullContentQueryModel | None = None
    ) -> TicketLogPullContentModel | None:
        """
        获取日志拉取记录中的解压文本内容（异步主方法，stored 分支语义与同步版一致）。

        同步版的 archive 分支依赖文件系统解压与实时截取，AI 分析上下文只使用
        入库正文（stored）；查询模型对非法 view_mode 的校验（仅 stored/archive）
        与同步版一致，传 original 会抛 ValueError 由调用方兜底。
        :param query_db: 异步数据库会话
        :param record_id: 日志拉取记录ID
        :param query: 查看日志时的时间范围参数
        :return: 日志文本内容
        """
        record = await TicketLogPullDao.get_record_by_id_async(query_db, record_id)
        if not record:
            return None
        text = cls._decompress_text(record.compressed_content)
        view_mode = str(getattr(query, "view_mode", "stored") or "stored").strip().lower()
        if view_mode not in {"stored", "archive"}:
            raise ValueError("查看模式仅支持 stored 或 archive")
        return TicketLogPullContentModel(
            record_id=record.id,
            view_begin_time=record.log_begin_time,
            view_end_time=record.log_end_time,
            view_source="stored",
            content_summary=record.content_summary,
            text=text,
            content_char_count=record.content_char_count or len(text),
            content_truncated=bool(record.content_truncated),
            matched_entry_count=record.matched_entry_count or 0,
            archive_entry_count=record.archive_entry_count or 0,
            storage_path=record.storage_path,
            command_result_url=record.command_result_url,
        )

    @classmethod
    async def _update_ticket_version_id_async(
        cls, query_db: AsyncSession, ticket_id: int, version_key: str
    ) -> int | None:
        """
        将日志中的版本文本解析为工单发生版本ID（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param ticket_id: 工单ID
        :param version_key: 版本号
        :return: 版本中心ID，失败返回空
        """
        ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
        if not ticket:
            return None
        normalized_version_key = normalize_ticket_version_key(version_key)
        if not normalized_version_key:
            return None
        if ticket.affected_version_id:
            return ticket.affected_version_id
        ticket.update_by = "system"
        ticket.update_time = datetime.now()
        version = await TicketVersionService.assign_detected_ticket_version(
            query_db,
            ticket,
            version_type="affected",
            version_key=normalized_version_key,
            source="log_extract",
        )
        await query_db.commit()
        return version.version_id if version else None

    @classmethod
    async def _extract_version_key_from_text_with_session_async(
        cls, db: AsyncSession, text: str | None
    ) -> str:
        """
        从日志文本中按存储配置的版本提取正则提取版本号（异步主方法，语义与同步版一致）。
        :param db: 异步数据库会话
        :param text: 日志文本
        :return: 版本号，失败返回空字符串
        """
        if not text:
            return ""
        patterns = (await cls.get_storage_config_dict_async(db)).get("versionExtractPatterns")
        return extract_version_key_by_patterns(text, patterns)

    @classmethod
    async def ensure_ticket_version_id_from_log_async(
        cls, query_db: AsyncSession, ticket_id: int, record_id: int
    ) -> int | None:
        """
        日志拉取成功后确保工单具备发生版本ID，缺失时从日志正文提取并回填（异步主方法，语义与同步版一致）。
        :param query_db: 异步数据库会话
        :param ticket_id: 工单ID
        :param record_id: 日志拉取记录ID
        :return: 可用版本中心ID，未命中返回空
        """
        ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
        if not ticket:
            return None
        if ticket.affected_version_id:
            return ticket.affected_version_id

        log_text = ""
        try:
            log_content_model = await cls.get_log_pull_content_services_async(query_db, record_id)
            log_text = log_content_model.text if log_content_model else ""
        except Exception as exc:
            logger.warning(f"日志拉取记录[{record_id}] 提取版本号前读取日志失败: {exc}")
        version_key = await cls._extract_version_key_from_text_with_session_async(query_db, log_text)
        if not version_key:
            await cls._log_chain_step_async(
                query_db,
                ticket_id=ticket_id,
                record_id=record_id,
                step="version-backfill",
                status="skipped",
                reason="未从日志中提取到版本号",
            )
            return None
        try:
            version_id = await cls._update_ticket_version_id_async(query_db, ticket_id, version_key)
            await cls._log_chain_step_async(
                query_db,
                ticket_id=ticket_id,
                record_id=record_id,
                step="version-backfill",
                status="success" if version_id else "failed",
                reason="已从日志提取并回填版本中心ID" if version_id else "版本中心记录创建失败",
                detail={"versionId": version_id},
            )
        except Exception as exc:
            await query_db.rollback()
            logger.warning(f"日志拉取记录[{record_id}] 回填工单版本号失败: {exc}")
            await cls._log_chain_step_async(
                query_db,
                ticket_id=ticket_id,
                record_id=record_id,
                step="version-backfill",
                status="failed",
                reason=str(exc),
            )
            return None
        return version_id
