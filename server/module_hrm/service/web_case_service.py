from __future__ import annotations

import asyncio
import hashlib
import json
import uuid
from datetime import datetime
from typing import Any
from urllib.parse import urlparse

from sqlalchemy.orm import Session

from module_admin.entity.do.config_do import SysConfig
from module_hrm.dao.web_case_dao import WebCaseDao
from module_hrm.entity.do.web_case_do import (
    HrmWebCase,
    HrmWebCaseLocatorSnapshot,
    HrmWebCaseRun,
    HrmWebCaseStep,
    HrmWebCaseStepTargetSnapshot,
    HrmWebElement,
    HrmWebElementCandidate,
    HrmWebElementLocator,
    HrmWebRecordingEvent,
    HrmWebRecordingSession,
)
from module_hrm.entity.vo.agent_vo import AgentModel
from module_hrm.entity.vo.common_vo import CrudResponseModel
from module_hrm.entity.vo.web_case_vo import (
    AddWebCaseModel,
    WebAssertionModel,
    WebCaseDetailModel,
    WebCaseModel,
    WebCasePageQueryModel,
    WebCaseRunDetailModel,
    WebCaseRunCancelRequestModel,
    WebCaseRunRecordModel,
    WebCaseRunRecordPageQueryModel,
    WebCaseRunContinueRequestModel,
    WebCaseRunStopRequestModel,
    WebCaseRunRequestModel,
    WebLocatorModel,
    WebRecordingApplyRequestModel,
    WebRecordingCancelRequestModel,
    WebRecordingContinueRequestModel,
    WebRecordingDetailModel,
    WebRecordingEventModel,
    WebRecordingStepDeleteRequestModel,
    WebRecordingReplayRequestModel,
    WebRecordingSaveCaseRequestModel,
    WebRecordingSessionPageQueryModel,
    WebRecordingStartRequestModel,
    WebRecordingStopRequestModel,
    WebStepModel,
    WebTargetSnapshotModel,
)
from module_hrm.enums.enums import AgentResponseEnum, CaseRunStatus, TstepTypeEnum
from module_hrm.service.agent_service import AgentService
from module_qtr.service.agent_service import AgentResponseWebUI, send_message
from utils.log_util import logger
from utils.page_util import PageResponseModel


class WebCaseService:
    """Web 测试模块服务层。"""

    ELEMENT_PROMOTION_THRESHOLD = 3
    LOCATOR_LEARNING_META_KEY = "__qtrLearning"
    LOCATOR_LEARNING_DISABLE_THRESHOLD = 3
    LOCATOR_LEARNING_DISABLE_THRESHOLD_CONFIG_KEY = "hrm.web.locator.learning.disable_threshold"
    LOCATOR_LEARNING_DISABLE_THRESHOLD_MIN = 1
    LOCATOR_LEARNING_DISABLE_THRESHOLD_MAX = 20
    RUNTIME_PROFILE_CONFIG_KEY_PREFIX = "hrm.web.runtime.profile."
    BROWSER_SESSION_CONFIG_KEY_PREFIX = "hrm.web.browser.session."
    RUNTIME_VARIABLE_KEYS = (
        "variables",
        "runtimeVariables",
        "runtime_variables",
        "cookieVariables",
        "cookie_variables",
    )
    RUNTIME_COOKIE_RULE_KEYS = (
        "cookieRules",
        "cookie_rules",
        "cookieScopes",
        "cookie_scopes",
        "cookieProfiles",
        "cookie_profiles",
    )

    @staticmethod
    def _dumps(value: Any) -> str | None:
        if value is None:
            return None
        if isinstance(value, str):
            return value
        return json.dumps(value, ensure_ascii=False)

    @staticmethod
    def _loads(value: str | None, default: Any):
        if value in (None, ""):
            return default
        if isinstance(value, (dict, list)):
            return value
        try:
            return json.loads(value)
        except Exception:
            return default

    @classmethod
    def _runtime_profile_config_key(cls, profile_id: str) -> str:
        return f"{cls.RUNTIME_PROFILE_CONFIG_KEY_PREFIX}{profile_id}"

    @classmethod
    def _runtime_profile_id_from_key(cls, config_key: str | None) -> str:
        key = str(config_key or "")
        if key.startswith(cls.RUNTIME_PROFILE_CONFIG_KEY_PREFIX):
            return key[len(cls.RUNTIME_PROFILE_CONFIG_KEY_PREFIX):]
        return key

    @classmethod
    def _browser_session_config_key(cls, session_id: str) -> str:
        """根据SessionID生成浏览器会话配置键。"""
        return f"{cls.BROWSER_SESSION_CONFIG_KEY_PREFIX}{session_id}"

    @classmethod
    def _browser_session_id_from_key(cls, config_key: str | None) -> str:
        """从配置键中提取浏览器会话ID。"""
        key = str(config_key or "")
        if key.startswith(cls.BROWSER_SESSION_CONFIG_KEY_PREFIX):
            return key[len(cls.BROWSER_SESSION_CONFIG_KEY_PREFIX):]
        return key

    @staticmethod
    def _to_optional_int(value: Any) -> int | None:
        if value in (None, ""):
            return None
        try:
            return int(value)
        except Exception:
            return None

    @classmethod
    def _resolve_locator_learning_disable_threshold(cls, query_db: Session) -> int:
        """
        解析定位器自动停用阈值（系统参数）。

        :param query_db: 数据库会话。
        :return: 有效阈值，范围 [LOCATOR_LEARNING_DISABLE_THRESHOLD_MIN, LOCATOR_LEARNING_DISABLE_THRESHOLD_MAX]。
        """
        fallback = int(cls.LOCATOR_LEARNING_DISABLE_THRESHOLD)
        threshold = fallback
        config_row = (
            query_db.query(SysConfig)
            .filter(
                SysConfig.config_key == cls.LOCATOR_LEARNING_DISABLE_THRESHOLD_CONFIG_KEY
            )
            .first()
        )
        if config_row is None:
            return threshold

        raw_value = config_row.config_value
        parsed_candidate: Any = raw_value
        if isinstance(raw_value, str):
            raw_text = raw_value.strip()
            if not raw_text:
                return threshold
            try:
                parsed_candidate = json.loads(raw_text)
            except Exception:
                parsed_candidate = raw_text

        if isinstance(parsed_candidate, dict):
            parsed_candidate = (
                parsed_candidate.get("value")
                or parsed_candidate.get("threshold")
                or parsed_candidate.get("disableThreshold")
                or parsed_candidate.get("disable_threshold")
            )

        parsed_threshold = cls._to_optional_int(parsed_candidate)
        if parsed_threshold is not None:
            threshold = parsed_threshold

        return max(
            cls.LOCATOR_LEARNING_DISABLE_THRESHOLD_MIN,
            min(cls.LOCATOR_LEARNING_DISABLE_THRESHOLD_MAX, int(threshold)),
        )

    @staticmethod
    def _to_bool(value: Any, *, default: bool = True) -> bool:
        if value is None:
            return default
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return value != 0
        normalized = str(value).strip().lower()
        if normalized in {"1", "true", "yes", "on", "enabled"}:
            return True
        if normalized in {"0", "false", "no", "off", "disabled"}:
            return False
        return default

    @staticmethod
    def _normalize_state_source_type(value: Any) -> str:
        """
        标准化状态来源类型。

        :param value: 前端或运行态传入的状态来源类型。
        :return: 仅返回 session/cookie/none 三种值。
        """
        normalized = str(value or "").strip().lower()
        if normalized in {"session", "cookie"}:
            return normalized
        return "none"

    @staticmethod
    def _normalize_manual_login_wait_sec(value: Any, *, default: int = 120) -> int:
        """标准化手动登录等待秒数，避免无效值导致执行链路异常。"""
        try:
            wait_sec = int(value)
        except Exception:
            wait_sec = int(default)
        return max(0, min(wait_sec, 3600))

    @staticmethod
    def _parse_csv_int_ids(raw_ids: str) -> list[int]:
        """将逗号分隔ID字符串转换为去重后的整型列表。"""
        if not raw_ids:
            return []
        values: list[int] = []
        for item in str(raw_ids).split(","):
            text = str(item or "").strip()
            if not text:
                continue
            try:
                values.append(int(text))
            except Exception:
                continue
        return sorted(set(values))

    @classmethod
    def _merge_run_result_payload(
        cls,
        run_record: HrmWebCaseRun,
        extra_payload: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """合并执行记录结果载荷，用于停止/取消时保留上下文信息。"""
        merged_result = cls._loads(run_record.result_json, {})
        if not isinstance(merged_result, dict):
            merged_result = {}
        if isinstance(extra_payload, dict):
            merged_result.update(extra_payload)
        return merged_result

    @classmethod
    def _extract_step_identity(cls, step_payload: dict[str, Any]) -> tuple[str, int | None, str]:
        """提取步骤唯一标识：stepId、stepIndex、stepName。"""
        step_id = str(step_payload.get("stepId") or step_payload.get("step_id") or "").strip()
        step_index_raw = step_payload.get("stepIndex")
        if step_index_raw is None:
            step_index_raw = step_payload.get("step_index")
        try:
            step_index = int(step_index_raw) if step_index_raw not in (None, "") else None
        except Exception:
            step_index = None
        step_name = str(step_payload.get("stepName") or step_payload.get("step_name") or "").strip()
        return step_id, step_index, step_name

    @classmethod
    def _find_step_result_index(
        cls,
        step_results: list[dict[str, Any]],
        step_payload: dict[str, Any],
    ) -> int:
        """在步骤结果列表中查找匹配项索引，未命中返回-1。"""
        incoming_step_id, incoming_step_index, incoming_step_name = cls._extract_step_identity(step_payload)
        for index, item in enumerate(step_results):
            if not isinstance(item, dict):
                continue
            current_step_id, current_step_index, current_step_name = cls._extract_step_identity(item)
            if incoming_step_id and current_step_id and incoming_step_id == current_step_id:
                return index
            if incoming_step_index is not None and current_step_index is not None and incoming_step_index == current_step_index:
                return index
            if incoming_step_name and current_step_name and incoming_step_name == current_step_name:
                return index
        return -1

    @classmethod
    def _upsert_run_step_result(
        cls,
        result_payload: dict[str, Any],
        step_payload: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """将单步中间态写入结果JSON，已存在则更新，不存在则追加。"""
        step_results = result_payload.get("steps")
        if not isinstance(step_results, list):
            step_results = []
        normalized_step = cls._loads(step_payload, {})
        if not isinstance(normalized_step, dict):
            normalized_step = {}
        target_index = cls._find_step_result_index(step_results, normalized_step)
        if target_index >= 0:
            merged_step = step_results[target_index]
            if not isinstance(merged_step, dict):
                merged_step = {}
            merged_step.update(normalized_step)
            step_results[target_index] = merged_step
        else:
            step_results.append(normalized_step)
        result_payload["steps"] = step_results
        return step_results

    @classmethod
    def _merge_runtime_debug_payload(
        cls,
        result_payload: dict[str, Any],
        runtime_debug: dict[str, Any] | None,
    ) -> None:
        """合并运行时调试信息，避免覆盖已有字段。"""
        if not isinstance(runtime_debug, dict):
            return
        current_debug = result_payload.get("runtimeDebug")
        if not isinstance(current_debug, dict):
            current_debug = {}
        current_debug.update(runtime_debug)
        result_payload["runtimeDebug"] = current_debug

    @classmethod
    def _is_run_waiting_manual_confirm(cls, run_record: HrmWebCaseRun) -> bool:
        """判断执行记录是否处于“等待手工登录确认继续”状态。"""
        result_payload = cls._loads(run_record.result_json, {})
        if not isinstance(result_payload, dict):
            return False
        if result_payload.get("awaitingManualConfirm") is True:
            return True
        manual_gate = result_payload.get("manualLoginGate")
        if not isinstance(manual_gate, dict):
            runtime_debug = result_payload.get("runtimeDebug")
            if isinstance(runtime_debug, dict):
                manual_gate = runtime_debug.get("manualLoginGate")
        if isinstance(manual_gate, dict) and manual_gate.get("waitingConfirm") is True:
            return True
        status_text = str(result_payload.get("manualLoginStatus") or "").strip().lower()
        return status_text == "waiting_manual_login"

    @classmethod
    def _normalize_targets(cls, raw_targets: Any) -> list[str]:
        values: list[str] = []
        if isinstance(raw_targets, list):
            values = [str(item or "").strip().lower() for item in raw_targets]
        elif isinstance(raw_targets, str):
            values = [item.strip().lower() for item in raw_targets.split(",")]
        elif raw_targets not in (None, ""):
            values = [str(raw_targets).strip().lower()]
        normalized = [item for item in values if item]
        if not normalized:
            return ["web"]
        seen: set[str] = set()
        result: list[str] = []
        for item in normalized:
            if item in seen:
                continue
            seen.add(item)
            result.append(item)
        return result

    @classmethod
    def _collect_runtime_variables(cls, runtime_overrides: dict[str, Any] | None) -> dict[str, Any]:
        source = runtime_overrides or {}
        if not isinstance(source, dict):
            return {}
        result: dict[str, Any] = {}
        for key in cls.RUNTIME_VARIABLE_KEYS:
            value = source.get(key)
            if isinstance(value, dict):
                result.update(value)
        return result

    @classmethod
    def _collect_cookie_rules(cls, runtime_overrides: dict[str, Any] | None) -> list[dict[str, Any]]:
        source = runtime_overrides or {}
        if not isinstance(source, dict):
            return []
        result: list[dict[str, Any]] = []
        for key in cls.RUNTIME_COOKIE_RULE_KEYS:
            value = source.get(key)
            if isinstance(value, list):
                result.extend([item for item in value if isinstance(item, dict)])
        return result

    @classmethod
    def _normalize_host_patterns(cls, raw_value: Any) -> list[str]:
        """标准化作用域匹配域名列表，去重并保留顺序。"""
        values: list[str] = []
        if isinstance(raw_value, list):
            values = [str(item or "").strip().lower() for item in raw_value]
        elif isinstance(raw_value, str):
            values = [item.strip().lower() for item in raw_value.split(",")]
        elif raw_value not in (None, ""):
            values = [str(raw_value).strip().lower()]
        seen: set[str] = set()
        result: list[str] = []
        for item in values:
            if not item or item in seen:
                continue
            seen.add(item)
            result.append(item)
        return result

    @classmethod
    def _normalize_persist_context_scopes(cls, raw_scopes: Any) -> list[dict[str, Any]]:
        """标准化保留浏览器状态作用域配置。"""
        source_list = raw_scopes if isinstance(raw_scopes, list) else []
        normalized: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        for raw_item in source_list:
            if not isinstance(raw_item, dict):
                continue
            key = str(
                raw_item.get("key")
                or raw_item.get("scopeKey")
                or raw_item.get("scope_key")
                or raw_item.get("persistContextKey")
                or raw_item.get("persist_context_key")
                or ""
            ).strip()
            if not key:
                continue
            key_lower = key.lower()
            if key_lower in seen_keys:
                continue
            seen_keys.add(key_lower)
            label = str(raw_item.get("label") or raw_item.get("name") or key).strip()
            host_patterns = cls._normalize_host_patterns(
                raw_item.get("hostPatterns")
                if raw_item.get("hostPatterns") is not None
                else raw_item.get("host_patterns")
            )
            if not host_patterns:
                host_patterns = cls._normalize_host_patterns(raw_item.get("host") or raw_item.get("domain"))
            normalized.append(
                {
                    "key": key,
                    "label": label or key,
                    "hostPatterns": host_patterns,
                    "enabled": cls._to_bool(raw_item.get("enabled"), default=True),
                    "remark": raw_item.get("remark"),
                }
            )
        return normalized

    @classmethod
    def _resolve_persist_context_hosts(
        cls,
        runtime_overrides: dict[str, Any] | None,
        persist_context_key: str | None,
    ) -> list[str]:
        """根据作用域Key解析要持久化的域名列表；空列表表示全域持久化。"""
        source = runtime_overrides if isinstance(runtime_overrides, dict) else {}
        for key in (
            "persistContextHosts",
            "persist_context_hosts",
            "persistContextHostPatterns",
            "persist_context_host_patterns",
        ):
            hosts = cls._normalize_host_patterns(source.get(key))
            if hosts:
                return hosts

        scope_key = str(persist_context_key or "").strip().lower()
        if not scope_key:
            return []
        normalized_scopes = cls._normalize_persist_context_scopes(
            source.get("persistContextScopes")
            if source.get("persistContextScopes") is not None
            else source.get("persist_context_scopes")
        )
        for scope in normalized_scopes:
            item_key = str(scope.get("key") or "").strip().lower()
            if not item_key or item_key != scope_key:
                continue
            if scope.get("enabled") is False:
                return []
            return cls._normalize_host_patterns(scope.get("hostPatterns"))
        return []

    @classmethod
    def _merge_runtime_overrides(
        cls,
        base_runtime_overrides: dict[str, Any] | None,
        override_runtime_overrides: dict[str, Any] | None,
    ) -> dict[str, Any]:
        base = base_runtime_overrides if isinstance(base_runtime_overrides, dict) else {}
        override = override_runtime_overrides if isinstance(override_runtime_overrides, dict) else {}
        merged: dict[str, Any] = {**base}
        for key, value in override.items():
            if value is not None:
                merged[key] = value

        merged_variables = cls._collect_runtime_variables(base)
        merged_variables.update(cls._collect_runtime_variables(override))
        if merged_variables:
            merged["variables"] = merged_variables
        for key in cls.RUNTIME_VARIABLE_KEYS:
            if key != "variables":
                merged.pop(key, None)

        merged_rules = cls._collect_cookie_rules(base) + cls._collect_cookie_rules(override)
        if merged_rules:
            merged["cookieRules"] = merged_rules
        for key in cls.RUNTIME_COOKIE_RULE_KEYS:
            if key != "cookieRules":
                merged.pop(key, None)
        return merged

    @classmethod
    def _normalize_storage_state_payload(cls, raw_state: Any) -> dict[str, Any]:
        """标准化 storage_state，仅保留 cookies/origins 结构。"""
        state = raw_state if isinstance(raw_state, dict) else {}
        cookies = [item for item in state.get("cookies", []) if isinstance(item, dict)] if isinstance(state.get("cookies"), list) else []
        origins = [item for item in state.get("origins", []) if isinstance(item, dict)] if isinstance(state.get("origins"), list) else []
        return {
            "cookies": cookies,
            "origins": origins,
        }

    @classmethod
    def _extract_runtime_debug_payload(cls, payload: dict[str, Any] | None) -> dict[str, Any]:
        """提取 runtimeDebug 结构，统一兼容驼峰/下划线命名。"""
        source = payload if isinstance(payload, dict) else {}
        runtime_debug = source.get("runtimeDebug")
        if runtime_debug is None:
            runtime_debug = source.get("runtime_debug")
        if isinstance(runtime_debug, dict):
            return runtime_debug
        return {}

    @staticmethod
    def _pick_first_non_empty_text(*values: Any) -> str:
        """返回首个非空字符串值，找不到则返回空串。"""
        for value in values:
            text = str(value or "").strip()
            if text:
                return text
        return ""

    @staticmethod
    def _normalize_scope_token(value: Any, *, default: str) -> str:
        """
        标准化作用域键片段，仅保留字母数字与 `-`、`_`。

        :param value: 原始片段值。
        :param default: 当片段为空时使用的默认值。
        :return: 规范化后的片段文本。
        """
        raw = str(value or "").strip().lower()
        if not raw:
            raw = default
        normalized = "".join(ch if (ch.isalnum() or ch in {"-", "_"}) else "-" for ch in raw).strip("-_")
        return normalized or default

    @classmethod
    def _build_auto_persist_scope_key(
        cls,
        *,
        project_id: int | None,
        module_id: int | None,
        browser_name: str | None,
    ) -> str:
        """
        生成首次自动同步场景下的默认作用域键。

        :param project_id: 项目ID，用于提升同项目内复用稳定性。
        :param module_id: 模块ID，用于提升同模块内复用稳定性。
        :param browser_name: 浏览器名称。
        :return: 可复用的默认作用域键。
        """
        project_token = f"p{project_id}" if project_id is not None else "p0"
        module_token = f"m{module_id}" if module_id is not None else "m0"
        browser_token = cls._normalize_scope_token(browser_name, default="chromium")
        return f"auto-{project_token}-{module_token}-{browser_token}"

    @classmethod
    def _pick_runtime_option_value(
        cls,
        runtime_debug: dict[str, Any] | None,
        runtime_options: dict[str, Any] | None,
        keys: tuple[str, ...],
    ) -> Any:
        """按给定键名顺序从 runtimeDebug/runtimeOptions 中取值。"""
        for source in (runtime_debug, runtime_options):
            if not isinstance(source, dict):
                continue
            for key in keys:
                value = source.get(key)
                if value not in (None, ""):
                    return value
        return None

    @classmethod
    def _resolve_runtime_hosts(
        cls,
        runtime_debug: dict[str, Any] | None,
        runtime_options: dict[str, Any] | None,
    ) -> list[str]:
        """解析运行态上报中的持久化域名范围。"""
        for source in (runtime_debug, runtime_options):
            if not isinstance(source, dict):
                continue
            for key in (
                "persistContextHosts",
                "persist_context_hosts",
                "persistContextHostPatterns",
                "persist_context_host_patterns",
            ):
                hosts = cls._normalize_host_patterns(source.get(key))
                if hosts:
                    return hosts
        return []

    @classmethod
    def _extract_persist_final_state(
        cls,
        payload: dict[str, Any] | None,
        runtime_options: dict[str, Any] | None = None,
    ) -> dict[str, Any] | None:
        """从事件中提取最终 storage_state；未上报时返回 None。"""
        runtime_debug = cls._extract_runtime_debug_payload(payload)
        raw_state = cls._pick_runtime_option_value(
            runtime_debug,
            runtime_options,
            (
                "persistContextFinalState",
                "persist_context_final_state",
            ),
        )
        if raw_state is None:
            return None
        normalized = cls._normalize_storage_state_payload(cls._loads(raw_state, {}))
        return normalized

    @staticmethod
    def _extract_cookie_host_from_url(url: Any) -> str:
        """从Cookie URL中提取主机名，失败时返回空串。"""
        text = str(url or "").strip()
        if not text:
            return ""
        try:
            return str(urlparse(text).hostname or "").strip().lower()
        except Exception:
            return ""

    @classmethod
    def _normalize_cookie_from_storage_state(
        cls,
        raw_cookie: dict[str, Any] | None,
        *,
        fallback_host: str | None,
    ) -> dict[str, Any] | None:
        """
        将 storage_state 中的单条 Cookie 标准化为 runtime profile cookie 规则条目。

        :param raw_cookie: 原始 Cookie 字典。
        :param fallback_host: 缺少 domain/url 时用于兜底的主机名。
        :return: 规范化后的 Cookie；无效时返回 None。
        """
        source = raw_cookie if isinstance(raw_cookie, dict) else {}
        name = str(source.get("name") or "").strip()
        if not name:
            return None
        value = str(source.get("value") or "")
        cookie: dict[str, Any] = {
            "name": name,
            "value": value,
        }

        path = str(source.get("path") or "/").strip() or "/"
        domain = str(source.get("domain") or "").strip()
        url_value = str(source.get("url") or "").strip()
        if domain:
            cookie["domain"] = domain
            cookie["path"] = path
        elif url_value:
            cookie["url"] = url_value
        else:
            host = str(fallback_host or "").strip().lower().lstrip(".")
            if host:
                cookie["domain"] = host
                cookie["path"] = path

        if "httpOnly" in source:
            cookie["httpOnly"] = bool(source.get("httpOnly"))
        elif "http_only" in source:
            cookie["httpOnly"] = bool(source.get("http_only"))

        if "secure" in source:
            cookie["secure"] = bool(source.get("secure"))

        same_site = source.get("sameSite")
        if same_site is None:
            same_site = source.get("same_site")
        if same_site not in (None, ""):
            cookie["sameSite"] = str(same_site)

        expires_raw = source.get("expires")
        if expires_raw not in (None, ""):
            try:
                expires_value = float(expires_raw)
                if expires_value == expires_value and expires_value != float("inf") and expires_value != float("-inf"):
                    cookie["expires"] = int(expires_value)
            except Exception:
                pass
        return cookie

    @classmethod
    def _build_cookie_rule_from_storage_state(
        cls,
        *,
        final_state: dict[str, Any] | None,
        host_patterns: list[str] | None,
        scene_label: str,
    ) -> dict[str, Any] | None:
        """
        根据最终 storage_state 构建可落库的 Cookie 规则。

        :param final_state: 客户端上报的最终浏览器状态。
        :param host_patterns: 运行态解析出的主机范围。
        :param scene_label: 场景标识，用于日志追踪。
        :return: Cookie规则；无可用 Cookie 时返回 None。
        """
        state = final_state if isinstance(final_state, dict) else {}
        raw_cookies = state.get("cookies")
        cookie_list = raw_cookies if isinstance(raw_cookies, list) else []
        normalized_hosts = cls._normalize_host_patterns(host_patterns or [])
        fallback_host = normalized_hosts[0] if normalized_hosts else ""

        cookies: list[dict[str, Any]] = []
        derived_hosts: list[str] = list(normalized_hosts)
        seen_derived: set[str] = set(derived_hosts)

        for raw_cookie in cookie_list:
            cookie = cls._normalize_cookie_from_storage_state(raw_cookie, fallback_host=fallback_host)
            if not cookie:
                continue
            cookies.append(cookie)
            cookie_domain = str(cookie.get("domain") or "").strip().lower().lstrip(".")
            cookie_url_host = cls._extract_cookie_host_from_url(cookie.get("url"))
            for host in (cookie_domain, cookie_url_host):
                if not host or host in seen_derived:
                    continue
                seen_derived.add(host)
                derived_hosts.append(host)

        if not cookies:
            logger.info(f"[{scene_label}] 本次未捕获到可同步的Cookie，跳过Cookie配置更新")
            return None

        rule_name = f"自动同步Cookie-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        rule: dict[str, Any] = {
            "name": rule_name,
            "enabled": True,
            "applyOn": ["before_start"],
            "cookies": cookies,
        }
        if derived_hosts:
            rule["match"] = {
                "host": derived_hosts,
            }
        return rule

    @classmethod
    def _sync_runtime_state_to_runtime_profile(
        cls,
        query_db: Session,
        *,
        profile_id: str | None,
        final_state: dict[str, Any] | None,
        host_patterns: list[str] | None,
        default_project_id: int | None,
        default_module_id: int | None,
        user_name: str | None,
        scene_label: str,
    ) -> bool:
        """
        将最终浏览器状态同步到指定 Cookie 配置（runtime profile）。

        :param query_db: 数据库会话。
        :param profile_id: Cookie配置ID，空值表示自动新建配置。
        :param final_state: 最终 storage_state。
        :param host_patterns: 域名范围。
        :param default_project_id: 默认项目ID。
        :param default_module_id: 默认模块ID。
        :param user_name: 操作人。
        :param scene_label: 场景标识。
        :return: True 表示已更新配置，False 表示无需更新。
        """
        profile_id_value = str(profile_id or "").strip()

        cookie_rule = cls._build_cookie_rule_from_storage_state(
            final_state=final_state,
            host_patterns=host_patterns,
            scene_label=scene_label,
        )
        if cookie_rule is None:
            return False

        config_row: SysConfig | None = None
        if profile_id_value:
            config_key = cls._runtime_profile_config_key(profile_id_value)
            config_row = query_db.query(SysConfig).filter(SysConfig.config_key == config_key).first()

        current_time = datetime.now()
        if config_row is None:
            if not profile_id_value:
                profile_id_value = uuid.uuid4().hex
            profile_name = f"Auto-Cookie-{current_time.strftime('%Y%m%d%H%M%S')}"
            payload_to_save = {
                "profileId": profile_id_value,
                "profileName": profile_name,
                "profileType": "runtime",
                "targets": ["web"],
                "enabled": True,
                "projectId": cls._to_optional_int(default_project_id),
                "moduleId": cls._to_optional_int(default_module_id),
                "sort": 0,
                "runtimeOverrides": {},
                "variables": {},
                "cookieRules": [cookie_rule],
                "persistContextScopes": [],
                "remark": "自动同步生成",
                "schemaVersion": 1,
                "createdAt": current_time.isoformat(),
                "createdBy": user_name or "system",
                "updatedAt": current_time.isoformat(),
                "updatedBy": user_name or "system",
            }
            query_db.add(
                SysConfig(
                    config_name=profile_name,
                    config_key=cls._runtime_profile_config_key(profile_id_value),
                    config_value=cls._dumps(payload_to_save),
                    config_type="N",
                    create_by=user_name or "system",
                    update_by=user_name or "system",
                    remark="自动同步生成",
                )
            )
            logger.info(
                f"[{scene_label}] 已自动创建Cookie配置 profile_id={profile_id_value}，cookie_count={len(cookie_rule.get('cookies') or [])}"
            )
            return True

        current_payload = cls._loads(getattr(config_row, "config_value", None), {})
        if not isinstance(current_payload, dict):
            current_payload = {}
        normalized_payload = cls._normalize_runtime_profile_payload(current_payload)
        profile_name = str(normalized_payload.get("profileName") or config_row.config_name or "").strip() or profile_id_value
        runtime_overrides = (
            dict(normalized_payload.get("runtimeOverrides"))
            if isinstance(normalized_payload.get("runtimeOverrides"), dict)
            else {}
        )
        for key in cls.RUNTIME_COOKIE_RULE_KEYS:
            runtime_overrides.pop(key, None)

        payload_to_save = {
            **normalized_payload,
            "profileId": profile_id_value,
            "profileName": profile_name,
            "runtimeOverrides": runtime_overrides,
            "cookieRules": [cookie_rule],
            "schemaVersion": 1,
            "updatedAt": current_time.isoformat(),
            "updatedBy": user_name or config_row.update_by or "system",
        }

        created_at = current_payload.get("createdAt") or current_payload.get("created_at")
        created_by = current_payload.get("createdBy") or current_payload.get("created_by")
        if created_at:
            payload_to_save["createdAt"] = created_at
        if created_by:
            payload_to_save["createdBy"] = created_by

        config_row.config_name = profile_name
        config_row.config_value = cls._dumps(payload_to_save)
        config_row.remark = normalized_payload.get("remark") or config_row.remark
        config_row.update_by = user_name or config_row.update_by or "system"
        config_row.update_time = current_time
        logger.info(f"[{scene_label}] 已同步Cookie到配置 profile_id={profile_id_value}，cookie_count={len(cookie_rule.get('cookies') or [])}")
        return True

    @classmethod
    def _find_browser_session_by_scope_key(
        cls,
        query_db: Session,
        scope_key: str,
        *,
        project_id: int | None,
        module_id: int | None,
        browser_name: str | None,
    ) -> tuple[SysConfig | None, WebBrowserSessionModel | None]:
        """根据 scope_key 反查最匹配的 Browser Session 配置。"""
        scope_key_text = str(scope_key or "").strip().lower()
        if not scope_key_text:
            return None, None

        records = (
            query_db.query(SysConfig)
            .filter(SysConfig.config_key.like(f"{cls.BROWSER_SESSION_CONFIG_KEY_PREFIX}%"))
            .order_by(SysConfig.update_time.desc(), SysConfig.config_id.desc())
            .all()
        )
        target_browser = str(browser_name or "").strip().lower()
        best_pair: tuple[SysConfig | None, WebBrowserSessionModel | None] = (None, None)
        best_score = -1
        for row in records:
            model = cls._build_browser_session_model_from_config(row)
            if model is None:
                continue
            model_scope = str(model.scope_key or model.session_id or "").strip().lower()
            if not model_scope or model_scope != scope_key_text:
                continue
            score = 0
            if project_id is not None:
                score += 3 if model.project_id == project_id else (1 if model.project_id is None else 0)
            if module_id is not None:
                score += 3 if model.module_id == module_id else (1 if model.module_id is None else 0)
            if target_browser:
                model_browser = str(model.browser_name or "").strip().lower()
                score += 2 if model_browser == target_browser else (1 if not model_browser else 0)
            if score > best_score:
                best_score = score
                best_pair = (row, model)
        return best_pair

    @classmethod
    def _upsert_browser_session_from_runtime(
        cls,
        query_db: Session,
        *,
        session_id: str | None,
        scope_key: str | None,
        browser_name: str | None,
        host_patterns: list[str] | None,
        project_id: int | None,
        module_id: int | None,
        storage_state: dict[str, Any],
        user_name: str | None,
    ) -> None:
        """将运行结束态写回 Browser Session（存在则更新，不存在则创建）。"""
        normalized_state = cls._normalize_storage_state_payload(storage_state)
        session_id_text = str(session_id or "").strip()
        scope_key_text = str(scope_key or "").strip()
        browser_name_text = str(browser_name or "").strip().lower() or None
        normalized_hosts = cls._normalize_host_patterns(host_patterns or [])

        existed_row: SysConfig | None = None
        existed_model: WebBrowserSessionModel | None = None
        target_session_id = session_id_text
        if target_session_id:
            config_key = cls._browser_session_config_key(target_session_id)
            existed_row = query_db.query(SysConfig).filter(SysConfig.config_key == config_key).first()
            existed_model = cls._build_browser_session_model_from_config(existed_row) if existed_row is not None else None

        if existed_row is None and scope_key_text:
            existed_row, existed_model = cls._find_browser_session_by_scope_key(
                query_db,
                scope_key_text,
                project_id=project_id,
                module_id=module_id,
                browser_name=browser_name_text,
            )
            if existed_model is not None:
                target_session_id = str(existed_model.session_id or "").strip() or target_session_id

        if not target_session_id:
            target_session_id = uuid.uuid4().hex
        if not scope_key_text:
            scope_key_text = str(existed_model.scope_key if existed_model else "").strip() or target_session_id

        merged_hosts = cls._normalize_host_patterns(
            (existed_model.host_patterns if existed_model and existed_model.host_patterns else normalized_hosts)
            or normalized_hosts
        )
        target_session_name = (
            str(existed_model.session_name if existed_model else "").strip()
            or f"Auto-{scope_key_text}"
        )
        # 已有 session 配置时，保持原有 project/module，不随运行链路覆盖。
        target_project_id = cls._to_optional_int(
            existed_model.project_id if existed_model is not None else project_id
        )
        target_module_id = cls._to_optional_int(
            existed_model.module_id if existed_model is not None else module_id
        )
        target_browser_name = browser_name_text or (
            str(existed_model.browser_name or "").strip().lower() if existed_model else None
        )
        target_enabled = bool(existed_model.enabled) if existed_model is not None else True
        target_sort = int(existed_model.sort or 0) if existed_model is not None else 0
        target_remark = (
            str(existed_model.remark if existed_model else "").strip()
            or "Web运行链路自动同步"
        )

        current_time = datetime.now()
        payload_to_save = {
            "sessionId": target_session_id,
            "sessionName": target_session_name,
            "scopeKey": scope_key_text,
            "enabled": target_enabled,
            "projectId": target_project_id,
            "moduleId": target_module_id,
            "browserName": target_browser_name,
            "sort": max(target_sort, 0),
            "hostPatterns": merged_hosts,
            "storageState": normalized_state,
            "remark": target_remark,
            "schemaVersion": 1,
            "updatedAt": current_time.isoformat(),
            "updatedBy": user_name or (existed_row.update_by if existed_row is not None else "system"),
        }
        if existed_row is None:
            payload_to_save["createdAt"] = current_time.isoformat()
            payload_to_save["createdBy"] = user_name or "system"
            query_db.add(
                SysConfig(
                    config_name=target_session_name,
                    config_key=cls._browser_session_config_key(target_session_id),
                    config_value=cls._dumps(payload_to_save),
                    config_type="N",
                    create_by=user_name or "system",
                    update_by=user_name or "system",
                    remark=target_remark,
                )
            )
            return

        existed_row.config_name = target_session_name
        existed_row.config_value = cls._dumps(payload_to_save)
        existed_row.remark = existed_row.remark or target_remark
        existed_row.update_by = user_name or existed_row.update_by or "system"
        existed_row.update_time = current_time

    @classmethod
    def _sync_runtime_state_to_browser_session(
        cls,
        query_db: Session,
        *,
        payload: dict[str, Any] | None,
        runtime_options: dict[str, Any] | None,
        default_session_id: str | None,
        default_scope_key: str | None,
        default_browser_name: str | None,
        default_project_id: int | None,
        default_module_id: int | None,
        user_name: str | None,
        scene_label: str,
    ) -> None:
        """旧 Session/Profile 回写入口已废弃，统一凭证仅允许显式创建。"""
        logger.info(f"[{scene_label}] 跳过旧 Browser Session/Profile 自动回写，凭证状态仅支持显式保存")
        return

        runtime_debug = cls._extract_runtime_debug_payload(payload)
        auto_sync_flag = cls._pick_runtime_option_value(
            runtime_debug,
            runtime_options,
            (
                "persistContextAutoSyncSession",
                "persist_context_auto_sync_session",
                "persistContextSyncToSession",
                "persist_context_sync_to_session",
            ),
        )
        if not cls._to_bool(auto_sync_flag, default=False):
            return

        final_state = cls._extract_persist_final_state(payload, runtime_options)
        if final_state is None:
            return

        session_id = cls._pick_first_non_empty_text(
            cls._pick_runtime_option_value(
                runtime_debug,
                runtime_options,
                (
                    "browserSessionId",
                    "browser_session_id",
                    "persistContextSessionId",
                    "persist_context_session_id",
                    "sessionProfileId",
                    "session_profile_id",
                ),
            ),
            default_session_id,
        )
        runtime_profile_id = cls._pick_first_non_empty_text(
            cls._pick_runtime_option_value(
                runtime_debug,
                runtime_options,
                (
                    "runtimeProfileId",
                    "runtime_profile_id",
                ),
            )
        )
        raw_state_source_type = str(
            cls._pick_runtime_option_value(
                runtime_debug,
                runtime_options,
                (
                    "stateSourceType",
                    "state_source_type",
                ),
            )
            or ""
        ).strip().lower()
        state_source_type = cls._normalize_state_source_type(raw_state_source_type)
        if not raw_state_source_type:
            if session_id:
                state_source_type = "session"
            elif runtime_profile_id:
                state_source_type = "cookie"
            else:
                state_source_type = "none"
        scope_key = cls._pick_first_non_empty_text(
            cls._pick_runtime_option_value(
                runtime_debug,
                runtime_options,
                (
                    "persistContextKey",
                    "persist_context_key",
                    "preserveContextKey",
                    "preserve_context_key",
                ),
            ),
            default_scope_key,
        )

        browser_name = cls._pick_first_non_empty_text(
            cls._pick_runtime_option_value(
                runtime_debug,
                runtime_options,
                (
                    "browserName",
                    "browser_name",
                ),
            ),
            default_browser_name,
        )
        host_patterns = cls._resolve_runtime_hosts(runtime_debug, runtime_options)
        try:
            if state_source_type == "none":
                logger.info(f"[{scene_label}] 状态来源为 none，跳过浏览器状态同步")
                return

            if state_source_type == "cookie":
                synced = cls._sync_runtime_state_to_runtime_profile(
                    query_db,
                    profile_id=runtime_profile_id or None,
                    final_state=final_state,
                    host_patterns=host_patterns,
                    default_project_id=default_project_id,
                    default_module_id=default_module_id,
                    user_name=user_name,
                    scene_label=scene_label,
                )
                if synced:
                    query_db.commit()
                return

            # session 分支：支持“未选择Session但开启保留状态”时自动创建。
            if not session_id and not scope_key:
                scope_key = cls._build_auto_persist_scope_key(
                    project_id=default_project_id,
                    module_id=default_module_id,
                    browser_name=browser_name or default_browser_name,
                )
                logger.info(f"[{scene_label}] 未指定作用域与Session，自动生成作用域: {scope_key}")

            cls._upsert_browser_session_from_runtime(
                query_db,
                session_id=session_id or None,
                scope_key=scope_key or None,
                browser_name=browser_name or None,
                host_patterns=host_patterns,
                project_id=default_project_id,
                module_id=default_module_id,
                storage_state=final_state,
                user_name=user_name,
            )
            query_db.commit()
        except Exception as exc:
            query_db.rollback()
            logger.warning(f"[{scene_label}] 自动同步浏览器状态失败: {exc}")

    @classmethod
    def _normalize_browser_session_payload(cls, payload: dict[str, Any] | None) -> dict[str, Any]:
        """标准化浏览器Session配置载荷。"""
        source = payload if isinstance(payload, dict) else {}
        session_id = str(source.get("sessionId") or source.get("session_id") or "").strip()
        session_name = str(source.get("sessionName") or source.get("session_name") or "").strip()
        scope_key = str(
            source.get("scopeKey")
            or source.get("scope_key")
            or source.get("persistContextKey")
            or source.get("persist_context_key")
            or session_id
            or ""
        ).strip()
        browser_name = str(source.get("browserName") or source.get("browser_name") or "").strip().lower()
        host_patterns = cls._normalize_host_patterns(
            source.get("hostPatterns")
            if source.get("hostPatterns") is not None
            else source.get("host_patterns")
        )
        if not host_patterns:
            host_patterns = cls._normalize_host_patterns(source.get("host") or source.get("domain"))
        storage_state = cls._normalize_storage_state_payload(
            cls._loads(
                source.get("storageState")
                if source.get("storageState") is not None
                else source.get("storage_state"),
                {},
            )
        )
        try:
            sort = int(source.get("sort") or 0)
        except Exception:
            sort = 0
        project_id = source.get("projectId")
        if project_id is None:
            project_id = source.get("project_id")
        module_id = source.get("moduleId")
        if module_id is None:
            module_id = source.get("module_id")
        return {
            "sessionId": session_id or None,
            "sessionName": session_name,
            "scopeKey": scope_key,
            "enabled": cls._to_bool(source.get("enabled"), default=True),
            "projectId": cls._to_optional_int(project_id),
            "moduleId": cls._to_optional_int(module_id),
            "browserName": browser_name or None,
            "sort": max(sort, 0),
            "hostPatterns": host_patterns,
            "storageState": storage_state,
            "remark": source.get("remark"),
        }

    @classmethod
    def _build_browser_session_model_from_config(cls, config: SysConfig) -> WebBrowserSessionModel | None:
        """将系统配置行转换为浏览器Session模型。"""
        payload = cls._loads(getattr(config, "config_value", None), {})
        if not isinstance(payload, dict):
            payload = {}
        if not payload.get("sessionId") and not payload.get("session_id"):
            payload["sessionId"] = cls._browser_session_id_from_key(getattr(config, "config_key", ""))
        if not payload.get("sessionName") and not payload.get("session_name"):
            payload["sessionName"] = getattr(config, "config_name", "") or ""
        if payload.get("remark") in (None, ""):
            payload["remark"] = getattr(config, "remark", None)
        normalized = cls._normalize_browser_session_payload(payload)
        if not normalized.get("sessionId"):
            return None
        if not normalized.get("scopeKey"):
            normalized["scopeKey"] = normalized.get("sessionId")
        return WebBrowserSessionModel(
            **normalized,
            createBy=getattr(config, "create_by", None),
            updateBy=getattr(config, "update_by", None),
            createTime=getattr(config, "create_time", None),
            updateTime=getattr(config, "update_time", None),
        )

    @classmethod
    def _normalize_runtime_profile_payload(cls, payload: dict[str, Any] | None) -> dict[str, Any]:
        source = payload if isinstance(payload, dict) else {}
        runtime_overrides = cls._loads(
            source.get("runtimeOverrides") if source.get("runtimeOverrides") is not None else source.get("runtime_overrides"),
            {},
        )
        if not isinstance(runtime_overrides, dict):
            runtime_overrides = {}
        variables = cls._loads(source.get("variables"), {})
        if not isinstance(variables, dict):
            variables = {}
        cookie_rules = cls._loads(source.get("cookieRules") if source.get("cookieRules") is not None else source.get("cookie_rules"), [])
        if not isinstance(cookie_rules, list):
            cookie_rules = []
        persist_context_scopes = cls._loads(
            source.get("persistContextScopes")
            if source.get("persistContextScopes") is not None
            else source.get("persist_context_scopes"),
            [],
        )

        profile_name = str(source.get("profileName") or source.get("profile_name") or "").strip()
        profile_type = str(source.get("profileType") or source.get("profile_type") or "runtime").strip().lower() or "runtime"
        profile_id = str(source.get("profileId") or source.get("profile_id") or "").strip()

        try:
            sort = int(source.get("sort") or 0)
        except Exception:
            sort = 0

        project_id = source.get("projectId")
        if project_id is None:
            project_id = source.get("project_id")
        module_id = source.get("moduleId")
        if module_id is None:
            module_id = source.get("module_id")

        return {
            "profileId": profile_id or None,
            "profileName": profile_name,
            "profileType": profile_type,
            "targets": cls._normalize_targets(source.get("targets")),
            "enabled": cls._to_bool(source.get("enabled"), default=True),
            "projectId": cls._to_optional_int(project_id),
            "moduleId": cls._to_optional_int(module_id),
            "sort": max(sort, 0),
            "runtimeOverrides": runtime_overrides,
            "variables": variables,
            "cookieRules": [item for item in cookie_rules if isinstance(item, dict)],
            "persistContextScopes": cls._normalize_persist_context_scopes(persist_context_scopes),
            "remark": source.get("remark"),
        }

    @classmethod
    def _build_runtime_profile_model_from_config(cls, config: SysConfig) -> WebRuntimeProfileModel | None:
        payload = cls._loads(getattr(config, "config_value", None), {})
        if not isinstance(payload, dict):
            payload = {}
        if not payload.get("profileId") and not payload.get("profile_id"):
            payload["profileId"] = cls._runtime_profile_id_from_key(getattr(config, "config_key", ""))
        if not payload.get("profileName") and not payload.get("profile_name"):
            payload["profileName"] = getattr(config, "config_name", "") or ""
        if payload.get("remark") in (None, ""):
            payload["remark"] = getattr(config, "remark", None)
        normalized = cls._normalize_runtime_profile_payload(payload)
        if not normalized.get("profileId"):
            return None
        return WebRuntimeProfileModel(
            **normalized,
            createBy=getattr(config, "create_by", None),
            updateBy=getattr(config, "update_by", None),
            createTime=getattr(config, "create_time", None),
            updateTime=getattr(config, "update_time", None),
        )

    @classmethod
    def _compose_runtime_overrides_from_profile(cls, profile_model: WebRuntimeProfileModel) -> dict[str, Any]:
        runtime_overrides = (
            dict(profile_model.runtime_overrides)
            if isinstance(profile_model.runtime_overrides, dict)
            else {}
        )
        if profile_model.variables:
            existing_variables = cls._collect_runtime_variables(runtime_overrides)
            runtime_overrides["variables"] = {**existing_variables, **profile_model.variables}
        if profile_model.cookie_rules:
            existing_rules = cls._collect_cookie_rules(runtime_overrides)
            runtime_overrides["cookieRules"] = [*existing_rules, *profile_model.cookie_rules]
        if profile_model.persist_context_scopes:
            runtime_overrides["persistContextScopes"] = [
                item.model_dump(by_alias=True) if hasattr(item, "model_dump") else item
                for item in profile_model.persist_context_scopes
            ]
        for key in cls.RUNTIME_VARIABLE_KEYS:
            if key != "variables":
                runtime_overrides.pop(key, None)
        for key in cls.RUNTIME_COOKIE_RULE_KEYS:
            if key != "cookieRules":
                runtime_overrides.pop(key, None)
        return runtime_overrides

    @classmethod
    def _resolve_runtime_profile_runtime_overrides(
        cls,
        query_db: Session,
        profile_id: str | None,
    ) -> dict[str, Any]:
        profile_id_value = str(profile_id or "").strip()
        if not profile_id_value:
            return {}

        config_key = cls._runtime_profile_config_key(profile_id_value)
        config_row = query_db.query(SysConfig).filter(SysConfig.config_key == config_key).first()
        if config_row is None:
            raise ValueError("所选Cookie配置不存在，请刷新后重试")

        profile_model = cls._build_runtime_profile_model_from_config(config_row)
        if profile_model is None:
            raise ValueError("所选Cookie配置无效，请检查配置内容")
        if not profile_model.enabled:
            raise ValueError("所选Cookie配置已停用")

        targets = set(cls._normalize_targets(profile_model.targets))
        if not {"web", "all", "*"}.intersection(targets):
            raise ValueError("所选Cookie配置不支持Web链路")
        return cls._compose_runtime_overrides_from_profile(profile_model)

    @classmethod
    def _resolve_browser_session_runtime_overrides(
        cls,
        query_db: Session,
        session_id: str | None,
    ) -> dict[str, Any]:
        """解析浏览器Session并转换为运行时覆盖配置。"""
        session_id_value = str(session_id or "").strip()
        if not session_id_value:
            return {}

        config_key = cls._browser_session_config_key(session_id_value)
        config_row = query_db.query(SysConfig).filter(SysConfig.config_key == config_key).first()
        if config_row is None:
            raise ValueError("所选浏览器Session不存在，请刷新后重试")

        session_model = cls._build_browser_session_model_from_config(config_row)
        if session_model is None:
            raise ValueError("所选浏览器Session无效，请检查配置内容")
        if not session_model.enabled:
            raise ValueError("所选浏览器Session已停用")

        scope_key = str(session_model.scope_key or session_model.session_id or "").strip()
        runtime_overrides: dict[str, Any] = {
            "persistContextEnabled": True,
        }
        if scope_key:
            runtime_overrides["persistContextKey"] = scope_key
        host_patterns = cls._normalize_host_patterns(session_model.host_patterns)
        if host_patterns:
            runtime_overrides["persistContextHosts"] = host_patterns
        if session_model.storage_state:
            runtime_overrides["persistContextSeedState"] = cls._normalize_storage_state_payload(session_model.storage_state)
        return runtime_overrides

    @classmethod
    async def _resolve_credential_runtime_overrides(
        cls,
        query_db: Session,
        binding_id: str | None,
        allow_empty_state: bool = False,
    ) -> dict[str, Any]:
        """将统一凭证的 Playwright storageState 转为本次只读浏览器初始化状态。

        :param allow_empty_state: 允许凭证内容为空（storageState 未配置）。
            手动登录场景下浏览器状态可能尚未产生（首次录制/首次执行登录），
            此时凭证只作为"目标站点 + 回写目标"的引用，登录完成后的最终状态
            由 Agent 上报并显式保存/回写，因此允许空状态继续执行。
        """
        binding_id_value = str(binding_id or "").strip()
        if not binding_id_value:
            return {}
        from modules.credential.service.credential_resolve_service import CredentialResolveService

        storage_state = await CredentialResolveService.resolve_playwright_storage_state(
            query_db, binding_id_value, allow_empty_state=allow_empty_state
        )
        return {"persistContextSeedState": cls._normalize_storage_state_payload(storage_state)}

    @classmethod
    def _build_case_model(cls, web_case: HrmWebCase) -> WebCaseModel:
        return WebCaseModel(
            id=web_case.id,
            webCaseId=web_case.web_case_id,
            caseName=web_case.case_name,
            projectId=web_case.project_id,
            moduleId=web_case.module_id,
            startUrl=web_case.start_url,
            browserName=web_case.browser_name,
            headless=web_case.headless,
            runtimeSettings=cls._loads(web_case.runtime_settings_json, {}),
            notes=web_case.notes,
            sort=web_case.sort,
            status=web_case.status,
            remark=web_case.remark,
            manager=web_case.manager,
            deptId=web_case.dept_id,
            createBy=web_case.create_by,
            updateBy=web_case.update_by,
            createTime=web_case.create_time,
            updateTime=web_case.update_time,
        )

    @classmethod
    def _build_target_model(
        cls,
        snapshot: HrmWebCaseStepTargetSnapshot | None,
        locator_map: dict[int, list[HrmWebCaseLocatorSnapshot]],
    ) -> WebTargetSnapshotModel | None:
        if snapshot is None:
            return None
        locators = [
            WebLocatorModel(
                locatorSnapshotId=item.locator_snapshot_id,
                locatorType=item.locator_type,
                locatorValue=cls._loads(item.locator_value_json, {}),
                priority=item.priority,
                enabled=item.enabled,
            )
            for item in locator_map.get(snapshot.target_snapshot_id, [])
        ]
        return WebTargetSnapshotModel(
            targetSnapshotId=snapshot.target_snapshot_id,
            fingerprint=snapshot.fingerprint,
            elementText=snapshot.element_text,
            stableScore=snapshot.stable_score,
            context=cls._loads(snapshot.context_json, {}),
            locators=locators,
        )

    @classmethod
    def _build_step_model(
        cls,
        step: HrmWebCaseStep,
        target_map: dict[int, HrmWebCaseStepTargetSnapshot],
        locator_map: dict[int, list[HrmWebCaseLocatorSnapshot]],
    ) -> WebStepModel:
        return WebStepModel(
            stepId=step.step_id,
            stepIndex=step.step_index,
            stepName=step.step_name,
            actionType=step.action_type,
            enabled=step.enabled,
            timeoutMs=step.timeout_ms,
            continueOnFailure=step.continue_on_failure,
            recordOrigin=step.record_origin,
            elementId=step.element_id,
            params=cls._loads(step.params_json, {}),
            assertions=cls._loads(step.assertions_json, []),
            rawEvent=cls._loads(step.raw_event_json, {}),
            targetSnapshot=cls._build_target_model(target_map.get(step.step_id), locator_map),
        )

    @classmethod
    def _build_detail_model(cls, query_db: Session, web_case: HrmWebCase) -> WebCaseDetailModel:
        base_case = cls._build_case_model(web_case)
        steps = WebCaseDao.list_steps(query_db, web_case.web_case_id)
        step_ids = [item.step_id for item in steps]
        targets = WebCaseDao.list_targets_by_step_ids(query_db, step_ids)
        target_map = {item.step_id: item for item in targets}
        locator_map: dict[int, list[HrmWebCaseLocatorSnapshot]] = {item.target_snapshot_id: [] for item in targets}
        for item in WebCaseDao.list_locators_by_target_ids(query_db, list(locator_map.keys())):
            locator_map.setdefault(item.target_snapshot_id, []).append(item)
        return WebCaseDetailModel(
            **base_case.model_dump(by_alias=True),
            steps=[cls._build_step_model(item, target_map, locator_map) for item in steps],
        )

    @classmethod
    def _serialize_assertions(cls, assertions: list[WebAssertionModel] | list[dict[str, Any]]) -> list[dict[str, Any]]:
        result: list[dict[str, Any]] = []
        for item in assertions:
            if isinstance(item, WebAssertionModel):
                result.append(item.model_dump(by_alias=True))
            elif isinstance(item, dict):
                result.append(item)
        return result

    @classmethod
    def _is_recording_assert_pick_event(cls, payload: dict[str, Any]) -> bool:
        if not payload:
            return False
        raw_event = cls._loads(payload.get("rawEvent") or payload.get("raw_event"), {})
        if isinstance(raw_event, dict):
            event_type = str(raw_event.get("eventType") or raw_event.get("event_type") or "").strip().lower()
            if event_type == "assert_pick_attach_prev":
                return True
            if event_type == "assert_pick":
                attach_mode = str(raw_event.get("assertionAttachMode") or raw_event.get("assertion_attach_mode") or "").strip().lower()
                if attach_mode == "inside_step":
                    return True
            if raw_event.get("attachToPreviousStep") is True or raw_event.get("attach_to_previous_step") is True:
                return True
        return False

    @classmethod
    def _build_assertion_from_recording_payload(cls, payload: dict[str, Any]) -> WebAssertionModel | None:
        action_type = str(payload.get("actionType") or payload.get("action_type") or "").strip().lower()
        params = cls._loads(payload.get("params"), {})
        if not isinstance(params, dict):
            params = {}

        assert_type = ""
        expected: Any = None
        actual_source: str | None = None
        if action_type == "assert_text_contains":
            assert_type = "text_contains"
            expected = params.get("expected") or params.get("text")
            actual_source = "text"
        elif action_type == "assert_text_equals":
            assert_type = "text_equals"
            expected = params.get("expected") or params.get("text")
            actual_source = "text"
        elif action_type in {"wait_visible", "assert_visible"}:
            assert_type = "visible"
        else:
            return None

        target_snapshot = payload.get("targetSnapshot")
        if target_snapshot is None:
            target_snapshot = payload.get("target_snapshot")

        wait_ms = params.get("waitMs")
        if wait_ms in (None, ""):
            wait_ms = params.get("wait_ms")

        assertion_payload = {
            "assertType": assert_type,
            "expected": expected,
            "actualSource": actual_source,
            "enabled": True,
            "waitMs": wait_ms if wait_ms not in (None, "") else None,
            "targetSnapshot": target_snapshot,
        }
        try:
            return WebAssertionModel.model_validate(assertion_payload)
        except Exception:
            logger.warning("录制断言转换失败，已忽略")
            return None

    @classmethod
    def _attach_recording_assertion_to_previous_step(cls, steps: list[WebStepModel], payload: dict[str, Any]) -> bool:
        if not steps:
            return False
        assertion_model = cls._build_assertion_from_recording_payload(payload)
        if assertion_model is None:
            return False
        previous_step = steps[-1]
        previous_step.assertions.append(assertion_model)
        return True

    @classmethod
    def _normalize_recording_step(cls, payload: dict[str, Any], step_index: int) -> WebStepModel | None:
        if not payload:
            return None
        try:
            step = WebStepModel.model_validate(payload)
        except Exception:
            logger.warning(f"录制事件转换步骤失败，step_index={step_index}")
            return None
        if not step.action_type:
            return None
        if not step.step_name:
            step.step_name = f"{step.action_type}-{step_index}"
        step.step_index = step_index
        if not step.record_origin:
            step.record_origin = "recording"
        return step

    @classmethod
    def _build_steps_from_recording_events(cls, events: list[HrmWebRecordingEvent]) -> list[WebStepModel]:
        return [item["step"] for item in cls._build_recording_step_entries(events)]

    @classmethod
    def _build_recording_step_entries(cls, events: list[HrmWebRecordingEvent]) -> list[dict[str, Any]]:
        """根据录制事件构建步骤及其来源事件映射。"""
        steps: list[WebStepModel] = []
        step_entries: list[dict[str, Any]] = []
        for event in events:
            payload = cls._loads(event.payload_json, {})
            if cls._is_recording_assert_pick_event(payload):
                if cls._attach_recording_assertion_to_previous_step(steps, payload):
                    if step_entries:
                        step_entries[-1]["event_ids"].append(int(event.event_id))
                        step_entries[-1]["event_indexes"].append(int(event.event_index))
                    continue
            step = cls._normalize_recording_step(payload, len(steps) + 1)
            if step is not None:
                steps.append(step)
                step_entries.append(
                    {
                        "step": step,
                        "event_ids": [int(event.event_id)],
                        "event_indexes": [int(event.event_index)],
                    },
                )
        return step_entries

    @classmethod
    def _locate_recording_step_entry(
        cls,
        step_entries: list[dict[str, Any]],
        request_model: WebRecordingStepDeleteRequestModel,
    ) -> dict[str, Any] | None:
        """根据步骤标识定位当前录制中的步骤来源事件。"""
        target_step_id = str(request_model.step_id or "").strip()
        if target_step_id:
            for item in step_entries:
                if str(item["step"].step_id or "").strip() == target_step_id:
                    return item

        target_event_id = cls._to_optional_int(request_model.event_id)
        if target_event_id is not None:
            for item in step_entries:
                if target_event_id in item["event_ids"]:
                    return item

        target_step_index = cls._to_optional_int(request_model.step_index)
        if target_step_index is not None:
            for item in step_entries:
                if int(item["step"].step_index or 0) == target_step_index:
                    return item

        target_event_index = cls._to_optional_int(request_model.event_index)
        if target_event_index is not None:
            event = next(
                (
                    item
                    for item in step_entries
                    if item["event_indexes"] and int(item["event_indexes"][0]) == target_event_index
                ),
                None,
            )
            if event is not None:
                return event

        return None

    @classmethod
    def _clone_step_for_persist(cls, step: WebStepModel, step_index: int) -> WebStepModel:
        cloned_step = WebStepModel.model_validate(step.model_dump(mode="python", by_alias=True))
        cloned_step.step_id = None
        cloned_step.step_index = step_index
        cloned_step.record_origin = cloned_step.record_origin or "recording"
        if cloned_step.target_snapshot is not None:
            cloned_step.target_snapshot.target_snapshot_id = None
            for locator in cloned_step.target_snapshot.locators:
                locator.locator_snapshot_id = None
        return cloned_step

    @classmethod
    def _build_run_record_model(
        cls,
        run_record: HrmWebCaseRun,
        *,
        case_name: str | None = None,
    ) -> WebCaseRunDetailModel:
        return WebCaseRunDetailModel(
            webCaseRunId=run_record.web_case_run_id,
            webCaseId=run_record.web_case_id,
            recordingId=run_record.recording_id,
            caseName=case_name,
            agentId=run_record.agent_id,
            agentCode=run_record.agent_code,
            triggerType=run_record.trigger_type,
            status=run_record.status,
            startedAt=run_record.started_at,
            endedAt=run_record.ended_at,
            durationMs=run_record.duration_ms,
            result=cls._loads(run_record.result_json, {}),
            errorMessage=run_record.error_message,
            createTime=run_record.create_time,
            updateTime=run_record.update_time,
            createBy=run_record.create_by,
            updateBy=run_record.update_by,
            manager=run_record.manager,
            deptId=run_record.dept_id,
        )

    @classmethod
    def _extract_run_error_message(cls, response_result: dict[str, Any]) -> str | None:
        if not isinstance(response_result, dict):
            return None
        step_results = response_result.get("steps")
        if isinstance(step_results, list):
            for item in step_results:
                if not isinstance(item, dict):
                    continue
                if item.get("status") in ("passed", "success", 1, "ok", "skipped", "skip"):
                    continue
                step_name = str(item.get("stepName") or item.get("step_name") or item.get("stepId") or "未知步骤").strip()
                reason_candidates = (
                    item.get("error"),
                    item.get("errorMessage"),
                    item.get("message"),
                    item.get("reason"),
                    item.get("errorType"),
                    item.get("error_type"),
                )
                reason = ""
                for candidate in reason_candidates:
                    candidate_text = str(candidate or "").strip()
                    if candidate_text:
                        reason = candidate_text
                        break
                if reason and step_name and step_name not in reason:
                    return f"[{step_name}] {reason}"
                if reason:
                    return reason
                return f"[{step_name}] 执行失败（无详细错误）"

        for key in ("error", "errorMessage", "message"):
            value = response_result.get(key)
            value_text = str(value or "").strip()
            if value_text:
                return value_text
        return None

    @classmethod
    def _is_generic_success_message(cls, message: str | None) -> bool:
        normalized = str(message or "").strip().lower()
        return normalized in {"操作成功", "success", "ok", "执行成功", "执行完成"}

    @classmethod
    def _infer_run_success_from_result(cls, response_result: dict[str, Any]) -> bool | None:
        if not isinstance(response_result, dict):
            return None
        raw_success = response_result.get("success")
        if isinstance(raw_success, bool):
            return raw_success

        step_results = response_result.get("steps")
        if not isinstance(step_results, list) or not step_results:
            return None

        for item in step_results:
            if not isinstance(item, dict):
                continue
            step_status = item.get("status")
            if step_status in ("passed", "success", 1, "ok", True, "skipped", "skip"):
                continue
            return False
        return True

    @classmethod
    def _extract_webui_run_response(cls, response) -> tuple[bool, dict[str, Any], str | None]:
        response_payload = response.response
        response_result: dict[str, Any] = {}
        success = True
        message: str | None = None
        payload_status = ""

        if isinstance(response_payload, AgentResponseWebUI):
            success = bool(response_payload.success)
            payload_status = str(response_payload.status or "").strip().lower()
            if isinstance(response_payload.result, dict):
                response_result = response_payload.result
            elif isinstance(response_payload.data, dict):
                response_result = response_payload.data
            message = response_payload.message
        elif isinstance(response_payload, dict):
            if "success" in response_payload:
                success = bool(response_payload.get("success"))
            payload_status = str(response_payload.get("status") or "").strip().lower()
            if isinstance(response_payload.get("result"), dict):
                response_result = response_payload["result"]
            elif isinstance(response_payload.get("data"), dict):
                response_result = response_payload["data"]
            message = response_payload.get("message")

        inferred_success = cls._infer_run_success_from_result(response_result)
        if inferred_success is not None:
            success = inferred_success
        elif payload_status in {"failed", "fail", "error"}:
            success = False

        if not success:
            extracted_error = cls._extract_run_error_message(response_result)
            if extracted_error and (not message or cls._is_generic_success_message(message)):
                message = extracted_error
            if not message or cls._is_generic_success_message(message):
                message = extracted_error or "执行失败"
        return success, response_result, message

    @classmethod
    def _extract_agent_webui_payload(cls, response) -> tuple[bool, str, dict[str, Any], str | None]:
        """提取 Agent WebUI 响应中的成功态、状态码、结果与消息。"""
        response_payload = response.response
        success = True
        status = ""
        result: dict[str, Any] = {}
        message: str | None = None
        if isinstance(response_payload, AgentResponseWebUI):
            success = bool(response_payload.success)
            status = str(response_payload.status or "").strip().lower()
            message = response_payload.message
            if isinstance(response_payload.result, dict):
                result = response_payload.result
            elif isinstance(response_payload.data, dict):
                result = response_payload.data
        elif isinstance(response_payload, dict):
            if "success" in response_payload:
                success = bool(response_payload.get("success"))
            status = str(response_payload.get("status") or "").strip().lower()
            message = response_payload.get("message")
            if isinstance(response_payload.get("result"), dict):
                result = response_payload.get("result")
            elif isinstance(response_payload.get("data"), dict):
                result = response_payload.get("data")
        return success, status, result, message

    @classmethod
    def _extract_locator_learning_from_attempts(
        cls,
        attempts: list[Any],
    ) -> tuple[int | None, list[int], str | None, list[str]]:
        """
        从单步定位尝试结果提取学习信息。

        :param attempts: Agent 回传的 attempts 列表。
        :return:
            - selected_locator_id: 本步最终命中的定位器快照ID（无则 None）；
            - failed_locator_ids: 本步尝试且失败的定位器快照ID（按出现顺序去重）；
            - selected_signature: 本步最终命中的定位器签名（无则 None）；
            - failed_signatures: 本步尝试且失败的定位器签名（按出现顺序去重）；
        """
        selected_locator_id: int | None = None
        selected_signature = ""
        failed_locator_ids: list[int] = []
        failed_signatures: list[str] = []
        seen_failed_locator_ids: set[int] = set()
        seen_failed_signatures: set[str] = set()

        for raw_item in attempts:
            item = raw_item if isinstance(raw_item, dict) else {}
            locator_snapshot_id = cls._to_optional_int(
                item.get("locatorSnapshotId")
                if item.get("locatorSnapshotId") is not None
                else item.get("locator_snapshot_id")
            )
            signature = str(item.get("signature") or "").strip()

            is_selected = bool(item.get("selected"))
            tries = cls._to_optional_int(item.get("tries")) or 0
            raw_count = cls._to_optional_int(
                item.get("rawCount")
                if item.get("rawCount") is not None
                else item.get("raw_count")
            )
            error_text = str(item.get("error") or "").strip()
            failed_this_round = tries > 0 and (bool(error_text) or raw_count != 1)

            if is_selected:
                if selected_locator_id is None and locator_snapshot_id is not None:
                    selected_locator_id = locator_snapshot_id
                if not selected_signature and signature:
                    selected_signature = signature
                continue

            if failed_this_round:
                if (
                    locator_snapshot_id is not None
                    and locator_snapshot_id not in seen_failed_locator_ids
                ):
                    failed_locator_ids.append(locator_snapshot_id)
                    seen_failed_locator_ids.add(locator_snapshot_id)
                if signature and signature not in seen_failed_signatures:
                    failed_signatures.append(signature)
                    seen_failed_signatures.add(signature)

        return (
            selected_locator_id,
            failed_locator_ids,
            selected_signature or None,
            failed_signatures,
        )

    @classmethod
    def _build_locator_signature(
        cls,
        locator_type: Any,
        locator_value_payload: Any,
    ) -> str:
        """
        构建定位器签名，保持与 Agent 侧签名算法一致。

        :param locator_type: 定位器类型（如 css/xpath/role）。
        :param locator_value_payload: 定位器参数。
        :return: 签名字符串（locator_type + 规范化后的 locator_value）。
        """
        normalized_type = str(locator_type or "").strip().lower()
        business_value = cls._strip_locator_learning_from_value(locator_value_payload)
        try:
            payload_text = json.dumps(business_value, sort_keys=True, ensure_ascii=False)
        except Exception:
            payload_text = json.dumps({}, sort_keys=True, ensure_ascii=False)
        return f"{normalized_type}:{payload_text}"

    @classmethod
    def _normalize_locator_learning_meta_payload(
        cls,
        raw_meta: Any,
    ) -> dict[str, Any]:
        """
        规范化定位器学习元信息。

        :param raw_meta: 原始学习元信息对象。
        :return: 标准化后的学习元信息字典。
        """
        meta = raw_meta if isinstance(raw_meta, dict) else {}
        return {
            "failCount": max(cls._to_optional_int(meta.get("failCount")) or 0, 0),
            "successCount": max(cls._to_optional_int(meta.get("successCount")) or 0, 0),
            "preferred": bool(meta.get("preferred")),
            "disabled": bool(meta.get("disabled")),
            "autoDisabled": bool(meta.get("autoDisabled")),
            "updatedAt": str(meta.get("updatedAt") or "").strip() or None,
        }

    @classmethod
    def _split_locator_learning_payload(
        cls,
        locator_value_payload: Any,
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """
        拆分定位器业务参数与学习元信息。

        :param locator_value_payload: 定位器原始 JSON 对象。
        :return: (业务参数, 学习元信息)。
        """
        value = locator_value_payload if isinstance(locator_value_payload, dict) else {}
        business_value = dict(value)
        raw_meta = business_value.pop(cls.LOCATOR_LEARNING_META_KEY, None)
        if raw_meta is None:
            raw_meta = business_value.pop("__qtr_learning", None)
        learning_meta = cls._normalize_locator_learning_meta_payload(raw_meta)
        return business_value, learning_meta

    @classmethod
    def _merge_locator_learning_payload(
        cls,
        business_value: dict[str, Any],
        learning_meta: dict[str, Any],
    ) -> dict[str, Any]:
        """
        将学习元信息写回定位器参数。

        :param business_value: 业务定位参数。
        :param learning_meta: 学习元信息。
        :return: 合并后的定位器参数。
        """
        payload = dict(business_value or {})
        normalized_meta = cls._normalize_locator_learning_meta_payload(learning_meta)
        payload[cls.LOCATOR_LEARNING_META_KEY] = normalized_meta
        return payload

    @classmethod
    def _strip_locator_learning_from_value(
        cls,
        locator_value_payload: Any,
    ) -> dict[str, Any]:
        """
        去除定位器参数中的学习元信息。

        :param locator_value_payload: 定位器原始 JSON 对象。
        :return: 不含学习字段的业务定位参数。
        """
        business_value, _learning_meta = cls._split_locator_learning_payload(locator_value_payload)
        return business_value

    @classmethod
    def _apply_locator_learning_to_case(
        cls,
        query_db: Session,
        detail: WebCaseDetailModel,
        response_result: dict[str, Any],
        user_name: str | None,
    ) -> int:
        """
        将执行阶段定位器学习结果落库（优先级重排 + 可选停用）。

        :param query_db: 数据库会话。
        :param detail: 当前执行用例详情（含步骤/目标快照/定位器）。
        :param response_result: Agent 回传执行结果，需包含 steps[].attempts。
        :param user_name: 更新人。
        :return: 实际更新的定位器数量。
        """
        if detail is None or not isinstance(response_result, dict):
            return 0
        step_results = response_result.get("steps")
        if not isinstance(step_results, list) or not step_results:
            return 0

        step_target_map_by_id: dict[str, int] = {}
        step_target_map_by_index: dict[int, int] = {}
        target_ids: list[int] = []
        for step in detail.steps:
            if step is None or step.target_snapshot is None:
                continue
            target_snapshot_id = cls._to_optional_int(
                step.target_snapshot.target_snapshot_id
            )
            if target_snapshot_id is None:
                continue
            step_id_text = str(step.step_id or "").strip()
            if step_id_text:
                step_target_map_by_id[step_id_text] = target_snapshot_id
            step_index = cls._to_optional_int(step.step_index)
            if step_index is not None and step_index not in step_target_map_by_index:
                step_target_map_by_index[step_index] = target_snapshot_id
            target_ids.append(target_snapshot_id)

        if not target_ids:
            return 0

        locator_rows = WebCaseDao.list_locators_by_target_ids(query_db, sorted(set(target_ids)))
        locators_by_target: dict[int, list[HrmWebCaseLocatorSnapshot]] = {}
        for row in locator_rows:
            locators_by_target.setdefault(int(row.target_snapshot_id), []).append(row)

        now = datetime.now()
        disable_threshold = cls._resolve_locator_learning_disable_threshold(query_db)
        normalized_user = str(user_name or "").strip()
        update_count = 0

        for raw_step_result in step_results:
            step_result = raw_step_result if isinstance(raw_step_result, dict) else {}
            step_status = str(step_result.get("status") or "").strip().lower()
            if step_status not in {"passed", "success", "ok", "1", "true"}:
                continue

            attempts = step_result.get("attempts")
            if not isinstance(attempts, list) or not attempts:
                continue
            (
                selected_locator_id,
                failed_locator_ids,
                selected_signature,
                failed_signatures,
            ) = cls._extract_locator_learning_from_attempts(attempts)

            if (
                selected_locator_id is None
                and not failed_locator_ids
                and not selected_signature
                and not failed_signatures
            ):
                continue

            step_id_text = str(
                step_result.get("stepId")
                if step_result.get("stepId") is not None
                else step_result.get("step_id")
                or ""
            ).strip()
            target_snapshot_id = (
                step_target_map_by_id.get(step_id_text)
                if step_id_text
                else None
            )
            if target_snapshot_id is None:
                step_index = cls._to_optional_int(
                    step_result.get("stepIndex")
                    if step_result.get("stepIndex") is not None
                    else step_result.get("step_index")
                )
                if step_index is not None:
                    target_snapshot_id = step_target_map_by_index.get(step_index)
            if target_snapshot_id is None:
                continue

            rows = locators_by_target.get(target_snapshot_id) or []
            if not rows:
                continue
            row_map = {int(item.locator_snapshot_id): item for item in rows}
            ordered_ids = [
                int(item.locator_snapshot_id)
                for item in sorted(rows, key=lambda x: (int(x.priority or 0), x.create_time or now))
            ]
            ordered_rank = {
                locator_id: rank for rank, locator_id in enumerate(ordered_ids)
            }
            signature_to_locator_ids: dict[str, list[int]] = {}
            for row in rows:
                locator_signature = cls._build_locator_signature(
                    row.locator_type,
                    cls._loads(row.locator_value_json, {}),
                )
                locator_snapshot_id = int(row.locator_snapshot_id)
                signature_to_locator_ids.setdefault(locator_signature, []).append(
                    locator_snapshot_id
                )
            for candidate_ids in signature_to_locator_ids.values():
                candidate_ids.sort(key=lambda item: ordered_rank.get(item, 10**9))

            selected_locator_candidate = (
                selected_locator_id if selected_locator_id in row_map else None
            )
            if selected_locator_candidate is None and selected_signature:
                for locator_id in signature_to_locator_ids.get(selected_signature, []):
                    if locator_id in row_map:
                        selected_locator_candidate = locator_id
                        break

            failed_set: set[int] = {
                locator_id
                for locator_id in failed_locator_ids
                if locator_id in row_map and locator_id != selected_locator_candidate
            }
            for failed_signature in failed_signatures:
                for locator_id in signature_to_locator_ids.get(failed_signature, []):
                    if (
                        locator_id in row_map
                        and locator_id != selected_locator_candidate
                    ):
                        failed_set.add(locator_id)

            if selected_locator_candidate is None and not failed_set:
                continue
            if selected_locator_candidate is not None:
                middle_ids = [
                    locator_id
                    for locator_id in ordered_ids
                    if locator_id not in failed_set
                    and locator_id != selected_locator_candidate
                ]
                tail_ids = [
                    locator_id
                    for locator_id in ordered_ids
                    if locator_id in failed_set
                    and locator_id != selected_locator_candidate
                ]
                new_order = [selected_locator_candidate] + middle_ids + tail_ids
            elif failed_set:
                middle_ids = [
                    locator_id for locator_id in ordered_ids if locator_id not in failed_set
                ]
                tail_ids = [
                    locator_id for locator_id in ordered_ids if locator_id in failed_set
                ]
                new_order = middle_ids + tail_ids
            else:
                new_order = list(ordered_ids)

            for new_priority, locator_id in enumerate(new_order):
                row = row_map.get(locator_id)
                if row is None:
                    continue
                update_data: dict[str, Any] = {}
                raw_locator_value = cls._loads(row.locator_value_json, {})
                if not isinstance(raw_locator_value, dict):
                    raw_locator_value = {}
                business_value, learning_meta = cls._split_locator_learning_payload(
                    raw_locator_value
                )

                if int(row.priority or 0) != new_priority:
                    update_data["priority"] = new_priority

                fail_count = int(learning_meta.get("failCount") or 0)
                success_count = int(learning_meta.get("successCount") or 0)
                auto_disabled = bool(learning_meta.get("autoDisabled"))

                if (
                    selected_locator_candidate is not None
                    and locator_id == selected_locator_candidate
                ):
                    success_count += 1
                    fail_count = max(fail_count - 1, 0)
                    learning_meta["preferred"] = True
                    learning_meta["disabled"] = False
                    learning_meta["autoDisabled"] = False
                    if row.enabled is False and auto_disabled:
                        update_data["enabled"] = True
                else:
                    if locator_id in failed_set:
                        fail_count += 1
                    learning_meta["preferred"] = False
                    should_disable = (
                        success_count <= 0
                        and fail_count >= disable_threshold
                    )
                    if should_disable:
                        learning_meta["disabled"] = True
                        learning_meta["autoDisabled"] = True
                        if bool(row.enabled):
                            update_data["enabled"] = False
                    else:
                        learning_meta["disabled"] = bool(learning_meta.get("disabled"))
                        learning_meta["autoDisabled"] = bool(learning_meta.get("autoDisabled"))

                learning_meta["failCount"] = fail_count
                learning_meta["successCount"] = success_count
                learning_meta["updatedAt"] = now.isoformat()
                merged_locator_value = cls._merge_locator_learning_payload(
                    business_value,
                    learning_meta,
                )
                if merged_locator_value != raw_locator_value:
                    update_data["locator_value_json"] = cls._dumps(merged_locator_value)

                if not update_data:
                    continue
                update_data["update_time"] = now
                if normalized_user:
                    update_data["update_by"] = normalized_user
                WebCaseDao.update_locator_snapshot(query_db, locator_id, update_data)
                update_count += 1

        return update_count

    @classmethod
    def _build_fingerprint(cls, target_snapshot: WebTargetSnapshotModel) -> str:
        locator_items = [
            {
                "type": locator.locator_type,
                "value": cls._strip_locator_learning_from_value(locator.locator_value),
                "priority": locator.priority,
            }
            for locator in target_snapshot.locators
            if locator.enabled
        ]
        raw_value = json.dumps(locator_items, sort_keys=True, ensure_ascii=False)
        return hashlib.sha1(raw_value.encode("utf-8")).hexdigest()

    @classmethod
    def _upsert_steps(
        cls,
        query_db: Session,
        web_case: HrmWebCase,
        steps: list[WebStepModel],
        *,
        manager: int | None,
        dept_id: int | None,
        create_by: str | None,
        update_by: str | None,
    ) -> None:
        WebCaseDao.delete_steps_by_case_id(query_db, web_case.web_case_id)
        for index, step in enumerate(steps, start=1):
            step_orm = HrmWebCaseStep(
                web_case_id=web_case.web_case_id,
                step_id=int(step.step_id) if step.step_id else None,
                step_index=step.step_index if step.step_index else index,
                step_name=step.step_name or f"步骤{index}",
                action_type=step.action_type,
                enabled=step.enabled,
                timeout_ms=step.timeout_ms,
                continue_on_failure=step.continue_on_failure,
                record_origin=step.record_origin,
                element_id=step.element_id,
                params_json=cls._dumps(step.params),
                assertions_json=cls._dumps(cls._serialize_assertions(step.assertions)),
                raw_event_json=cls._dumps(step.raw_event),
                manager=manager,
                dept_id=dept_id or -1,
                create_by=create_by or "",
                update_by=update_by or "",
            )
            query_db.add(step_orm)
            query_db.flush()

            target_snapshot = step.target_snapshot
            if target_snapshot is None:
                continue

            target_orm = HrmWebCaseStepTargetSnapshot(
                step_id=step_orm.step_id,
                target_snapshot_id=int(target_snapshot.target_snapshot_id)
                if target_snapshot.target_snapshot_id
                else None,
                context_json=cls._dumps(target_snapshot.context.model_dump(by_alias=True)),
                fingerprint=target_snapshot.fingerprint or cls._build_fingerprint(target_snapshot),
                element_text=target_snapshot.element_text,
                stable_score=target_snapshot.stable_score,
                manager=manager,
                dept_id=dept_id or -1,
                create_by=create_by or "",
                update_by=update_by or "",
            )
            query_db.add(target_orm)
            query_db.flush()

            for locator_index, locator in enumerate(target_snapshot.locators):
                locator_orm = HrmWebCaseLocatorSnapshot(
                    target_snapshot_id=target_orm.target_snapshot_id,
                    locator_snapshot_id=int(locator.locator_snapshot_id) if locator.locator_snapshot_id else None,
                    locator_type=locator.locator_type,
                    locator_value_json=cls._dumps(locator.locator_value),
                    priority=locator.priority if locator.priority else locator_index,
                    enabled=locator.enabled,
                    manager=manager,
                    dept_id=dept_id or -1,
                    create_by=create_by or "",
                    update_by=update_by or "",
                )
                query_db.add(locator_orm)

    @classmethod
    def get_web_case_list_services(
        cls,
        query_db: Session,
        query_object: WebCasePageQueryModel,
        data_scope_sql=True,
    ) -> PageResponseModel:
        return WebCaseDao.get_web_case_list(query_db, query_object, data_scope_sql)

    @classmethod
    def list_runtime_profile_services(
        cls,
        query_db: Session,
        query_object: WebRuntimeProfilePageQueryModel,
    ) -> list[WebRuntimeProfileModel]:
        records = (
            query_db.query(SysConfig)
            .filter(SysConfig.config_key.like(f"{cls.RUNTIME_PROFILE_CONFIG_KEY_PREFIX}%"))
            .order_by(SysConfig.update_time.desc(), SysConfig.config_id.desc())
            .all()
        )
        result: list[WebRuntimeProfileModel] = []
        name_keyword = str(query_object.profile_name or "").strip().lower()
        target_filter = str(query_object.target or "").strip().lower()
        for item in records:
            profile = cls._build_runtime_profile_model_from_config(item)
            if profile is None:
                continue
            if name_keyword and name_keyword not in str(profile.profile_name or "").lower():
                continue
            if query_object.enabled is not None and bool(profile.enabled) != bool(query_object.enabled):
                continue
            if query_object.project_id is not None and profile.project_id not in (None, int(query_object.project_id)):
                continue
            if query_object.module_id is not None and profile.module_id not in (None, int(query_object.module_id)):
                continue
            if target_filter and target_filter not in cls._normalize_targets(profile.targets):
                continue
            result.append(profile)
        result.sort(
            key=lambda profile: (
                int(profile.sort or 0),
                str(profile.profile_name or ""),
                str(profile.profile_id or ""),
            )
        )
        return result

    @classmethod
    def save_runtime_profile_services(
        cls,
        query_db: Session,
        profile_model: WebRuntimeProfileSaveModel,
        *,
        user_name: str | None,
        require_existing: bool,
    ) -> CrudResponseModel:
        normalized = cls._normalize_runtime_profile_payload(profile_model.model_dump(by_alias=True))
        profile_name = str(normalized.get("profileName") or "").strip()
        if not profile_name:
            return CrudResponseModel(is_success=False, message="配置名称不能为空")

        provided_profile_id = str(normalized.get("profileId") or "").strip()
        profile_id = provided_profile_id or uuid.uuid4().hex
        config_key = cls._runtime_profile_config_key(profile_id)

        current_time = datetime.now()
        existed_row = query_db.query(SysConfig).filter(SysConfig.config_key == config_key).first()
        if require_existing and existed_row is None:
            return CrudResponseModel(is_success=False, message="配置不存在或已被删除")
        if (not require_existing) and existed_row is not None and not provided_profile_id:
            profile_id = uuid.uuid4().hex
            config_key = cls._runtime_profile_config_key(profile_id)
            existed_row = None

        payload_to_save = {
            **normalized,
            "profileId": profile_id,
            "schemaVersion": 1,
            "updatedAt": current_time.isoformat(),
            "updatedBy": user_name or (existed_row.update_by if existed_row else "system"),
        }
        if existed_row is None:
            payload_to_save["createdAt"] = current_time.isoformat()
            payload_to_save["createdBy"] = user_name or "system"

        try:
            if existed_row is None:
                query_db.add(
                    SysConfig(
                        config_name=profile_name,
                        config_key=config_key,
                        config_value=cls._dumps(payload_to_save),
                        config_type="N",
                        create_by=user_name or "system",
                        update_by=user_name or "system",
                        remark=normalized.get("remark") or "Web运行Cookie配置",
                    )
                )
            else:
                existed_row.config_name = profile_name
                existed_row.config_value = cls._dumps(payload_to_save)
                existed_row.remark = normalized.get("remark") or existed_row.remark
                existed_row.update_by = user_name or existed_row.update_by or "system"
                existed_row.update_time = current_time

            query_db.commit()
            saved_row = query_db.query(SysConfig).filter(SysConfig.config_key == config_key).first()
            saved_model = cls._build_runtime_profile_model_from_config(saved_row) if saved_row is not None else None
            return CrudResponseModel(
                is_success=True,
                message="保存成功",
                result=saved_model.model_dump(mode="json", by_alias=True) if saved_model else None,
            )
        except Exception as exc:
            query_db.rollback()
            raise exc

    @classmethod
    def delete_runtime_profile_services(
        cls,
        query_db: Session,
        profile_id: str,
    ) -> CrudResponseModel:
        profile_id_value = str(profile_id or "").strip()
        if not profile_id_value:
            return CrudResponseModel(is_success=False, message="配置ID不能为空")
        config_key = cls._runtime_profile_config_key(profile_id_value)
        existed_row = query_db.query(SysConfig).filter(SysConfig.config_key == config_key).first()
        if existed_row is None:
            return CrudResponseModel(is_success=False, message="配置不存在或已被删除")
        try:
            query_db.delete(existed_row)
            query_db.commit()
            return CrudResponseModel(is_success=True, message="删除成功")
        except Exception as exc:
            query_db.rollback()
            raise exc

    @classmethod
    def list_browser_session_services(
        cls,
        query_db: Session,
        query_object: WebBrowserSessionPageQueryModel,
    ) -> list[WebBrowserSessionModel]:
        """查询浏览器Session配置列表。"""
        records = (
            query_db.query(SysConfig)
            .filter(SysConfig.config_key.like(f"{cls.BROWSER_SESSION_CONFIG_KEY_PREFIX}%"))
            .order_by(SysConfig.update_time.desc(), SysConfig.config_id.desc())
            .all()
        )
        result: list[WebBrowserSessionModel] = []
        name_keyword = str(query_object.session_name or "").strip().lower()
        browser_filter = str(query_object.browser_name or "").strip().lower()
        session_id_filter = str(query_object.session_id or "").strip().lower()
        for item in records:
            session_model = cls._build_browser_session_model_from_config(item)
            if session_model is None:
                continue
            if name_keyword and name_keyword not in str(session_model.session_name or "").lower():
                continue
            if session_id_filter and session_id_filter != str(session_model.session_id or "").lower():
                continue
            if query_object.enabled is not None and bool(session_model.enabled) != bool(query_object.enabled):
                continue
            if query_object.project_id is not None and session_model.project_id not in (None, int(query_object.project_id)):
                continue
            if query_object.module_id is not None and session_model.module_id not in (None, int(query_object.module_id)):
                continue
            if browser_filter and str(session_model.browser_name or "").lower() not in ("", browser_filter):
                continue
            result.append(session_model)
        result.sort(
            key=lambda item: (
                int(item.sort or 0),
                str(item.session_name or ""),
                str(item.session_id or ""),
            )
        )
        return result

    @classmethod
    def save_browser_session_services(
        cls,
        query_db: Session,
        session_model: WebBrowserSessionSaveModel,
        *,
        user_name: str | None,
        require_existing: bool,
    ) -> CrudResponseModel:
        """保存浏览器Session配置。"""
        normalized = cls._normalize_browser_session_payload(session_model.model_dump(by_alias=True))
        session_name = str(normalized.get("sessionName") or "").strip()
        if not session_name:
            return CrudResponseModel(is_success=False, message="Session名称不能为空")

        provided_session_id = str(normalized.get("sessionId") or "").strip()
        target_session_id = provided_session_id or uuid.uuid4().hex
        scope_key = str(normalized.get("scopeKey") or "").strip() or target_session_id
        normalized["scopeKey"] = scope_key

        config_key = cls._browser_session_config_key(target_session_id)
        current_time = datetime.now()
        existed_row = query_db.query(SysConfig).filter(SysConfig.config_key == config_key).first()
        if require_existing and existed_row is None:
            return CrudResponseModel(is_success=False, message="浏览器Session不存在或已被删除")
        if (not require_existing) and existed_row is not None and not provided_session_id:
            target_session_id = uuid.uuid4().hex
            normalized["sessionId"] = target_session_id
            normalized["scopeKey"] = scope_key or target_session_id
            config_key = cls._browser_session_config_key(target_session_id)
            existed_row = None

        payload_to_save = {
            **normalized,
            "sessionId": target_session_id,
            "scopeKey": normalized.get("scopeKey") or target_session_id,
            "schemaVersion": 1,
            "updatedAt": current_time.isoformat(),
            "updatedBy": user_name or (existed_row.update_by if existed_row else "system"),
        }
        if existed_row is None:
            payload_to_save["createdAt"] = current_time.isoformat()
            payload_to_save["createdBy"] = user_name or "system"

        try:
            if existed_row is None:
                query_db.add(
                    SysConfig(
                        config_name=session_name,
                        config_key=config_key,
                        config_value=cls._dumps(payload_to_save),
                        config_type="N",
                        create_by=user_name or "system",
                        update_by=user_name or "system",
                        remark=normalized.get("remark") or "Web浏览器Session配置",
                    )
                )
            else:
                existed_row.config_name = session_name
                existed_row.config_value = cls._dumps(payload_to_save)
                existed_row.remark = normalized.get("remark") or existed_row.remark
                existed_row.update_by = user_name or existed_row.update_by or "system"
                existed_row.update_time = current_time

            query_db.commit()
            saved_row = query_db.query(SysConfig).filter(SysConfig.config_key == config_key).first()
            saved_model = cls._build_browser_session_model_from_config(saved_row) if saved_row is not None else None
            return CrudResponseModel(
                is_success=True,
                message="保存成功",
                result=saved_model.model_dump(mode="json", by_alias=True) if saved_model else None,
            )
        except Exception as exc:
            query_db.rollback()
            raise exc

    @classmethod
    def delete_browser_session_services(
        cls,
        query_db: Session,
        session_id: str,
    ) -> CrudResponseModel:
        """删除浏览器Session配置。"""
        session_id_value = str(session_id or "").strip()
        if not session_id_value:
            return CrudResponseModel(is_success=False, message="Session ID不能为空")
        config_key = cls._browser_session_config_key(session_id_value)
        existed_row = query_db.query(SysConfig).filter(SysConfig.config_key == config_key).first()
        if existed_row is None:
            return CrudResponseModel(is_success=False, message="浏览器Session不存在或已被删除")
        try:
            query_db.delete(existed_row)
            query_db.commit()
            return CrudResponseModel(is_success=True, message="删除成功")
        except Exception as exc:
            query_db.rollback()
            raise exc

    @classmethod
    def web_case_detail_services(cls, query_db: Session, web_case_id: int) -> WebCaseDetailModel | None:
        web_case = WebCaseDao.get_web_case_by_id(query_db, web_case_id)
        if web_case is None:
            return None
        return cls._build_detail_model(query_db, web_case)

    @classmethod
    def add_web_case_services(cls, query_db: Session, page_object: AddWebCaseModel) -> CrudResponseModel:
        case = WebCaseDao.get_web_case_by_name(query_db, page_object.case_name or "")
        if case:
            return CrudResponseModel(is_success=False, message="Web用例名称已存在")

        try:
            web_case = HrmWebCase(
                web_case_id=int(page_object.web_case_id) if page_object.web_case_id else None,
                case_name=page_object.case_name or "新增Web用例",
                project_id=page_object.project_id,
                module_id=page_object.module_id,
                start_url=page_object.start_url,
                browser_name=page_object.browser_name,
                headless=page_object.headless,
                runtime_settings_json=cls._dumps(page_object.runtime_settings),
                notes=page_object.notes,
                sort=page_object.sort,
                status=page_object.status,
                remark=page_object.remark,
                manager=page_object.manager,
                dept_id=page_object.dept_id or -1,
                create_by=page_object.create_by or "",
                update_by=page_object.update_by or "",
            )
            WebCaseDao.add_web_case(query_db, web_case)
            cls._upsert_steps(
                query_db,
                web_case,
                page_object.steps,
                manager=page_object.manager,
                dept_id=page_object.dept_id,
                create_by=page_object.create_by,
                update_by=page_object.update_by,
            )
            query_db.commit()
            detail = cls._build_detail_model(query_db, web_case)
            return CrudResponseModel(is_success=True, message="新增成功", result=detail.model_dump(by_alias=True))
        except Exception as exc:
            query_db.rollback()
            raise exc

    @classmethod
    def edit_web_case_services(cls, query_db: Session, page_object: WebCaseDetailModel) -> CrudResponseModel:
        if not page_object.web_case_id:
            return CrudResponseModel(is_success=False, message="Web用例不存在")
        web_case = WebCaseDao.get_web_case_by_id(query_db, int(page_object.web_case_id))
        if web_case is None:
            return CrudResponseModel(is_success=False, message="Web用例不存在")

        if page_object.case_name and page_object.case_name != web_case.case_name:
            existed = WebCaseDao.get_web_case_by_name(query_db, page_object.case_name)
            if existed and existed.web_case_id != web_case.web_case_id:
                return CrudResponseModel(is_success=False, message="Web用例名称已存在")

        try:
            WebCaseDao.edit_web_case(
                query_db,
                int(page_object.web_case_id),
                {
                    "case_name": page_object.case_name or web_case.case_name,
                    "project_id": page_object.project_id,
                    "module_id": page_object.module_id,
                    "start_url": page_object.start_url,
                    "browser_name": page_object.browser_name,
                    "headless": page_object.headless,
                    "runtime_settings_json": cls._dumps(page_object.runtime_settings),
                    "notes": page_object.notes,
                    "sort": page_object.sort,
                    "status": page_object.status,
                    "remark": page_object.remark,
                    "update_by": page_object.update_by or web_case.update_by,
                    "update_time": datetime.now(),
                },
            )
            refreshed_case = WebCaseDao.get_web_case_by_id(query_db, int(page_object.web_case_id))
            cls._upsert_steps(
                query_db,
                refreshed_case,
                page_object.steps,
                manager=page_object.manager or refreshed_case.manager,
                dept_id=page_object.dept_id or refreshed_case.dept_id,
                create_by=page_object.create_by or refreshed_case.create_by,
                update_by=page_object.update_by or refreshed_case.update_by,
            )
            query_db.commit()
            return CrudResponseModel(is_success=True, message="更新成功")
        except Exception as exc:
            query_db.rollback()
            raise exc

    @classmethod
    def delete_web_case_services(cls, query_db: Session, web_case_ids: str) -> CrudResponseModel:
        if not web_case_ids:
            return CrudResponseModel(is_success=False, message="传入Web用例ID为空")
        try:
            for case_id in web_case_ids.split(","):
                case_id_int = int(case_id)
                WebCaseDao.delete_steps_by_case_id(query_db, case_id_int)
                WebCaseDao.delete_web_case(query_db, case_id_int)
            query_db.commit()
            return CrudResponseModel(is_success=True, message="删除成功")
        except Exception as exc:
            query_db.rollback()
            raise exc

    @classmethod
    async def delete_run_record_services(cls, query_db: Session, web_case_run_ids: str) -> CrudResponseModel:
        """删除执行记录，若仍在执行中会先尝试停止。"""
        run_ids = cls._parse_csv_int_ids(web_case_run_ids)
        if not run_ids:
            return CrudResponseModel(is_success=False, message="传入执行记录ID为空")

        run_records = WebCaseDao.list_run_records_by_ids(query_db, run_ids)
        if not run_records:
            return CrudResponseModel(is_success=False, message="执行记录不存在")

        try:
            for run_record in run_records:
                if int(run_record.status or 0) != CaseRunStatus.running.value:
                    continue
                agent = await cls._resolve_agent(query_db, run_record.agent_id, run_record.agent_code)
                if agent is None or not agent.agent_code:
                    continue
                try:
                    await send_message(
                        agent.agent_code,
                        {
                            "requestType": TstepTypeEnum.webui.value,
                            "command": "stop_run_case",
                            "webCaseRunId": run_record.web_case_run_id,
                            "reason": "执行记录删除时自动停止",
                        },
                        timeout_seconds=30,
                    )
                except Exception:
                    logger.exception("删除执行记录时尝试停止运行失败")

            for run_record in run_records:
                WebCaseDao.delete_run_record(query_db, run_record.web_case_run_id)
            query_db.commit()
            return CrudResponseModel(is_success=True, message=f"删除成功，共 {len(run_records)} 条执行记录")
        except Exception as exc:
            query_db.rollback()
            raise exc

    @classmethod
    async def delete_recording_services(cls, query_db: Session, recording_ids: str) -> CrudResponseModel:
        """删除录制记录，若仍在录制中会先尝试停止。"""
        parsed_ids = cls._parse_csv_int_ids(recording_ids)
        if not parsed_ids:
            return CrudResponseModel(is_success=False, message="传入录制记录ID为空")

        sessions = WebCaseDao.list_recording_sessions_by_ids(query_db, parsed_ids)
        if not sessions:
            return CrudResponseModel(is_success=False, message="录制会话不存在")

        try:
            for session_obj in sessions:
                if int(session_obj.status or 0) != 2:
                    continue
                agent = await cls._resolve_agent(query_db, session_obj.agent_id, session_obj.agent_code)
                if agent is None or not agent.agent_code:
                    continue
                try:
                    await send_message(
                        agent.agent_code,
                        {
                            "requestType": TstepTypeEnum.webui.value,
                            "command": "stop_recording",
                            "recordingId": session_obj.recording_id,
                            "closeBrowserOnStop": True,
                        },
                        timeout_seconds=30,
                    )
                except Exception:
                    logger.exception("删除录制记录时尝试停止录制失败")

            WebCaseDao.delete_recording_events_by_ids(query_db, [session.recording_id for session in sessions])
            for session_obj in sessions:
                WebCaseDao.delete_recording_session(query_db, session_obj.recording_id)
            query_db.commit()
            return CrudResponseModel(is_success=True, message=f"删除成功，共 {len(sessions)} 条录制记录")
        except Exception as exc:
            query_db.rollback()
            raise exc

    @classmethod
    def delete_recording_step_services(
        cls,
        query_db: Session,
        request_model: WebRecordingStepDeleteRequestModel,
        *,
        user_name: str | None,
    ) -> CrudResponseModel:
        """删除录制中的单个步骤及其对应的录制事件。"""
        session_obj = WebCaseDao.get_recording_session(query_db, request_model.recording_id)
        if session_obj is None:
            return CrudResponseModel(is_success=False, message="录制会话不存在")

        events = WebCaseDao.list_recording_events(query_db, int(request_model.recording_id))
        if not events:
            return CrudResponseModel(is_success=False, message="当前录制会话没有可删除的步骤")

        step_entries = cls._build_recording_step_entries(events)
        target_entry = cls._locate_recording_step_entry(step_entries, request_model)
        if target_entry is None:
            return CrudResponseModel(is_success=False, message="录制步骤不存在")

        delete_event_ids = [int(event_id) for event_id in target_entry.get("event_ids", []) if event_id]
        if not delete_event_ids:
            return CrudResponseModel(is_success=False, message="录制步骤不存在")

        now = datetime.now()
        try:
            WebCaseDao.delete_recording_events_by_event_ids(query_db, delete_event_ids)
            WebCaseDao.update_recording_session(
                query_db,
                int(session_obj.recording_id),
                {
                    "update_time": now,
                    "update_by": user_name or session_obj.update_by,
                },
            )
            query_db.commit()
            deleted_step = target_entry["step"]
            return CrudResponseModel(
                is_success=True,
                message="录制步骤已删除",
                result={
                    "recordingId": request_model.recording_id,
                    "deletedStepId": deleted_step.step_id,
                    "deletedStepIndex": deleted_step.step_index,
                    "deletedEventIds": delete_event_ids,
                    "deletedEventIndexes": [
                        int(item)
                        for item in target_entry.get("event_indexes", [])
                        if item is not None
                    ],
                },
            )
        except Exception as exc:
            query_db.rollback()
            raise exc

    @classmethod
    async def _resolve_agent(cls, query_db, agent_id: int | None, agent_code: str | None) -> AgentModel | None:
        try:
            if agent_code:
                return await AgentService.get_agent_detail_services(query_db, agent_code)
            if agent_id:
                return await AgentService.agent_detail_services(query_db, agent_id)
        except Exception:
            return None
        return None

    @classmethod
    def list_recording_services(
        cls,
        query_db: Session,
        query_object: WebRecordingSessionPageQueryModel,
    ) -> PageResponseModel:
        return WebCaseDao.list_recording_sessions(query_db, query_object)

    @classmethod
    def recording_detail_services(cls, query_db: Session, recording_id: int) -> WebRecordingDetailModel | None:
        session_obj = WebCaseDao.get_recording_session(query_db, recording_id)
        if session_obj is None:
            return None
        events = WebCaseDao.list_recording_events(query_db, recording_id)
        steps = cls._build_steps_from_recording_events(events)
        return WebRecordingDetailModel(
            recordingId=session_obj.recording_id,
            webCaseId=session_obj.web_case_id,
            source=session_obj.source or "web_case",
            agentId=session_obj.agent_id,
            agentCode=session_obj.agent_code,
            sessionName=session_obj.session_name,
            startUrl=session_obj.start_url,
            browserName=session_obj.browser_name,
            headless=session_obj.headless,
            options=cls._loads(session_obj.options_json, {}),
            status=session_obj.status,
            startedAt=session_obj.started_at,
            endedAt=session_obj.ended_at,
            lastEventAt=session_obj.last_event_at,
            errorMessage=session_obj.error_message,
            resultSummary=cls._loads(session_obj.result_summary_json, {}),
            events=[
                WebRecordingEventModel(
                    eventId=item.event_id,
                    recordingId=item.recording_id,
                    eventIndex=item.event_index,
                    eventType=item.event_type,
                    payload=cls._loads(item.payload_json, {}),
                    createTime=item.create_time,
                    updateTime=item.update_time,
                    createBy=item.create_by,
                    updateBy=item.update_by,
                    manager=item.manager,
                    deptId=item.dept_id,
                )
                for item in events
            ],
            steps=steps,
            createTime=session_obj.create_time,
            updateTime=session_obj.update_time,
            createBy=session_obj.create_by,
            updateBy=session_obj.update_by,
            manager=session_obj.manager,
            deptId=session_obj.dept_id,
        )

    @classmethod
    async def create_credential_from_recording_services(cls, query_db: Session, recording_id: int, credential_name: str, binding_name: str, target_url: str, sharing_mode: str, current_user) -> CrudResponseModel:
        """将录制完成后 Agent 上报的 storageState 保存为新的统一浏览器凭证和绑定。"""
        session = WebCaseDao.get_recording_session(query_db, recording_id)
        if not session:
            return CrudResponseModel(is_success=False, message="录制记录不存在")
        summary = cls._loads(session.result_summary_json, {})
        options = cls._loads(session.options_json, {}).get("runtimeOptions", {})
        final_state = cls._extract_persist_final_state(summary, options)
        if not final_state:
            return CrudResponseModel(is_success=False, message="录制未上报最终浏览器状态，请先完成录制并停止浏览器")
        from modules.credential.entity.vo.credential_vo import CredentialBindingSaveModel, CredentialSaveModel
        from modules.credential.service.credential_binding_service import CredentialBindingService
        from modules.credential.service.credential_service import CredentialService
        credential_result = await CredentialService.create_credential(query_db, CredentialSaveModel(credentialName=credential_name, credentialType="browser_storage", authMode="manual", secret={"storageState": final_state}, sharingMode=sharing_mode), current_user)
        if not credential_result.is_success:
            return credential_result
        binding_result = await CredentialBindingService.create_binding(query_db, CredentialBindingSaveModel(bindingName=binding_name or credential_name, credentialId=str(credential_result.result["credentialId"]), businessType="web_case", projectionType="playwright_storage", targetUrl=target_url or session.start_url, sharingMode=sharing_mode), current_user)
        if not binding_result.is_success:
            return binding_result
        return CrudResponseModel(is_success=True, message="已从录制状态创建统一凭证和 Web 绑定", result={"credentialId": credential_result.result["credentialId"], "bindingId": binding_result.result["bindingId"]})

    @classmethod
    async def writeback_recording_state_services(cls, query_db: Session, recording_id: int, binding_id: str, current_user) -> CrudResponseModel:
        """把录制会话上报的最终浏览器状态回写到指定的 Web 凭证绑定。

        与 create_credential_from_recording_services（保存为新凭证）互补：
        录制时选择了已有凭证且希望登录态覆盖写回时使用。expectedRevision 由
        服务端读取当前值，避免前端持有过期版本号导致必然冲突。
        回写前置校验（绑定存在、business/projection 类型、writeback_enabled、
        storageState 结构合法、乐观锁冲突）统一由 CredentialWritebackService 负责。
        """
        session = WebCaseDao.get_recording_session(query_db, recording_id)
        if not session:
            return CrudResponseModel(is_success=False, message="录制记录不存在")
        summary = cls._loads(session.result_summary_json, {})
        options = cls._loads(session.options_json, {}).get("runtimeOptions", {})
        final_state = cls._extract_persist_final_state(summary, options)
        if not final_state:
            return CrudResponseModel(is_success=False, message="录制未上报最终浏览器状态，请先完成录制并停止浏览器")

        from modules.credential.dao.credential_dao import CredentialDao
        from modules.credential.entity.vo.credential_vo import CredentialWritebackModel
        from modules.credential.service.credential_writeback_service import CredentialWritebackService

        try:
            binding_int = int(binding_id)
        except (TypeError, ValueError):
            return CrudResponseModel(is_success=False, message="凭证绑定 ID 不合法")
        binding = await CredentialDao.get_binding(query_db, binding_int)
        if not binding:
            return CrudResponseModel(is_success=False, message="凭证绑定不存在")
        credential = await CredentialDao.get_credential(query_db, binding.credential_id)
        if not credential:
            return CrudResponseModel(is_success=False, message="绑定的凭证不存在")

        writeback = await CredentialWritebackService.writeback_storage_state(
            query_db,
            binding_int,
            CredentialWritebackModel(
                expectedRevision=credential.revision,
                storageState=final_state,
                # 回写的是录制会话上报的状态，与客户端本地缓存无关，直接放行该项检查。
                localCacheEnabled=True,
            ),
            current_user.user.user_name if current_user.user else "system",
        )
        if not writeback.get("success"):
            return CrudResponseModel(is_success=False, message=writeback.get("message") or "回写失败")
        return CrudResponseModel(
            is_success=True,
            message=f"浏览器状态已回写到凭证「{credential.credential_name}」",
            result={"bindingId": str(binding_int), "revision": writeback.get("revision")},
        )

    @classmethod
    async def start_recording_services(
        cls,
        query_db: Session,
        request_model: WebRecordingStartRequestModel,
        *,
        manager: int | None,
        dept_id: int | None,
        user_name: str | None,
    ) -> CrudResponseModel:
        agent = await cls._resolve_agent(query_db, request_model.agent_id, request_model.agent_code)
        if agent is None or not agent.agent_code:
            return CrudResponseModel(is_success=False, message="未找到可用的Agent")

        credential_binding_id = str(request_model.credential_binding_id or "").strip()
        state_source_type = "credential" if credential_binding_id else "none"
        manual_login_enabled = bool(request_model.manual_login_enabled)
        try:
            # 手动登录时凭证内容允许为空：首次录制/执行还没有浏览器状态，
            # 凭证仅作为目标站点与回写目标的引用，登录后的最终状态由 Agent 上报。
            profile_runtime_overrides = await cls._resolve_credential_runtime_overrides(
                query_db, credential_binding_id, allow_empty_state=manual_login_enabled
            )
            browser_session_runtime_overrides = {}
        except ValueError as exc:
            return CrudResponseModel(is_success=False, message=str(exc))
        merged_runtime_overrides = cls._merge_runtime_overrides(profile_runtime_overrides, browser_session_runtime_overrides)
        merged_runtime_overrides = cls._merge_runtime_overrides(merged_runtime_overrides, request_model.runtime_overrides)
        runtime_options_payload: dict[str, Any] = {}
        if merged_runtime_overrides:
            runtime_options_payload["runtimeOverrides"] = merged_runtime_overrides
        runtime_options_payload["stateSourceType"] = state_source_type
        runtime_options_payload["credentialBindingId"] = credential_binding_id
        manual_login_wait_sec = cls._normalize_manual_login_wait_sec(request_model.manual_login_wait_sec)
        manual_login_require_confirm = bool(request_model.manual_login_require_confirm)
        persist_context_enabled = bool(credential_binding_id and request_model.persist_context_enabled)
        persist_context_auto_sync_session = bool(
            persist_context_enabled and request_model.persist_context_auto_sync_session
        )
        persist_context_key = str(
            request_model.persist_context_key or ""
        ).strip()
        runtime_options_payload["manualLoginEnabled"] = manual_login_enabled
        runtime_options_payload["manualLoginWaitSec"] = manual_login_wait_sec
        runtime_options_payload["manualLoginRequireConfirm"] = manual_login_require_confirm
        runtime_options_payload["persistContextEnabled"] = persist_context_enabled
        runtime_options_payload["persistContextAutoSyncSession"] = persist_context_auto_sync_session
        if persist_context_key:
            runtime_options_payload["persistContextKey"] = persist_context_key
        if persist_context_enabled:
            persist_context_hosts = cls._resolve_persist_context_hosts(merged_runtime_overrides, persist_context_key)
            if persist_context_hosts:
                runtime_options_payload["persistContextHosts"] = persist_context_hosts

        session_name = request_model.session_name or f"录制-{datetime.now().strftime('%Y%m%d%H%M%S')}"
        recording_options_payload = request_model.recording_options.model_dump(by_alias=True)
        if runtime_options_payload:
            recording_options_payload["runtimeOptions"] = runtime_options_payload
        # 录制来源白名单：非法值回退 web_case（仅影响筛选展示，不影响执行链路）。
        recording_source = (request_model.source or "").strip().lower()
        if recording_source not in {"web_case", "config_task"}:
            recording_source = "web_case"
        recording_session = HrmWebRecordingSession(
            session_name=session_name,
            start_url=request_model.start_url,
            browser_name=request_model.browser_name,
            headless=request_model.headless,
            web_case_id=request_model.web_case_id,
            source=recording_source,
            agent_id=agent.agent_id,
            agent_code=agent.agent_code,
            options_json=cls._dumps(recording_options_payload),
            status=2,
            started_at=datetime.now(),
            last_event_at=datetime.now(),
            manager=manager,
            dept_id=dept_id or -1,
            create_by=user_name or "",
            update_by=user_name or "",
        )

        try:
            WebCaseDao.create_recording_session(query_db, recording_session)
            query_db.commit()
            query_db.refresh(recording_session)
        except Exception as exc:
            query_db.rollback()
            raise exc

        message = {
            "requestType": TstepTypeEnum.webui.value,
            "command": "start_recording",
            "recordingId": recording_session.recording_id,
            "sessionName": recording_session.session_name,
            "startUrl": recording_session.start_url,
            "browserName": recording_session.browser_name,
            "headless": recording_session.headless,
            "recordingOptions": request_model.recording_options.model_dump(by_alias=True),
        }
        if runtime_options_payload:
            message["runtimeOptions"] = runtime_options_payload
        start_timeout_seconds: int | None = None
        if manual_login_enabled:
            start_timeout_seconds = max(120, manual_login_wait_sec + 90)
        result = await send_message(agent.agent_code, message, timeout_seconds=start_timeout_seconds)
        if result.status_code != AgentResponseEnum.SUCCESS.value:
            WebCaseDao.update_recording_session(
                query_db,
                recording_session.recording_id,
                {
                    "status": 4,
                    "error_message": result.message,
                    "ended_at": datetime.now(),
                },
            )
            query_db.commit()
            return CrudResponseModel(is_success=False, message=result.message)

        return CrudResponseModel(
            is_success=True,
            message="录制已启动",
            result={"recordingId": recording_session.recording_id},
        )

    @classmethod
    async def continue_recording_services(
        cls,
        query_db: Session,
        request_model: WebRecordingContinueRequestModel,
    ) -> CrudResponseModel:
        session_obj = WebCaseDao.get_recording_session(query_db, request_model.recording_id)
        if session_obj is None:
            return CrudResponseModel(is_success=False, message="录制会话不存在")

        agent = await cls._resolve_agent(
            query_db,
            request_model.agent_id or session_obj.agent_id,
            request_model.agent_code or session_obj.agent_code,
        )
        if agent is None or not agent.agent_code:
            return CrudResponseModel(is_success=False, message="未找到可用的Agent")

        result = await send_message(
            agent.agent_code,
            {
                "requestType": TstepTypeEnum.webui.value,
                "command": "continue_recording",
                "recordingId": session_obj.recording_id,
            },
            timeout_seconds=120,
        )
        if result.status_code != AgentResponseEnum.SUCCESS.value:
            return CrudResponseModel(is_success=False, message=result.message)
        return CrudResponseModel(
            is_success=True,
            message="已确认继续录制",
            result={"recordingId": session_obj.recording_id},
        )

    @classmethod
    async def cancel_recording_services(
        cls,
        query_db: Session,
        request_model: WebRecordingCancelRequestModel,
    ) -> CrudResponseModel:
        """取消录制准备态并释放浏览器资源。"""
        session_obj = WebCaseDao.get_recording_session(query_db, request_model.recording_id)
        if session_obj is None:
            return CrudResponseModel(is_success=False, message="录制会话不存在")

        status_value = int(session_obj.status or 0)
        if status_value != 2:
            return CrudResponseModel(is_success=False, message="当前录制会话不处于可取消状态")

        summary_payload = cls._loads(session_obj.result_summary_json, {})
        waiting_confirm = False
        if isinstance(summary_payload, dict):
            manual_gate = summary_payload.get("manualLoginGate")
            if isinstance(manual_gate, dict):
                waiting_confirm = bool(manual_gate.get("waitingConfirm"))
            waiting_confirm = waiting_confirm or str(summary_payload.get("status") or "").strip().lower() == "waiting_manual_login"
        if not waiting_confirm:
            return CrudResponseModel(is_success=False, message="当前录制会话不处于准备等待确认状态")

        agent = await cls._resolve_agent(
            query_db,
            request_model.agent_id or session_obj.agent_id,
            request_model.agent_code or session_obj.agent_code,
        )
        if agent is None or not agent.agent_code:
            return CrudResponseModel(is_success=False, message="未找到可用的Agent")

        cancel_reason = str(request_model.reason or "已取消录制准备").strip() or "已取消录制准备"
        cancel_message = {
            "requestType": TstepTypeEnum.webui.value,
            "command": "cancel_recording_prepare",
            "recordingId": session_obj.recording_id,
            "reason": cancel_reason,
        }
        result = await send_message(
            agent.agent_code,
            cancel_message,
            timeout_seconds=90,
        )
        if result.status_code != AgentResponseEnum.SUCCESS.value:
            return CrudResponseModel(is_success=False, message=result.message)

        now = datetime.now()
        WebCaseDao.update_recording_session(
            query_db,
            session_obj.recording_id,
            {
                "status": 5,
                "ended_at": now,
                "last_event_at": now,
                "error_message": cancel_reason,
                "result_summary_json": cls._dumps(
                    {
                        "status": "cancelled",
                        "message": cancel_reason,
                        "cancelledAt": now.isoformat(),
                    }
                ),
                "update_time": now,
            },
        )
        query_db.commit()
        return CrudResponseModel(
            is_success=True,
            message="已取消录制准备",
            result={"recordingId": session_obj.recording_id},
        )

    @classmethod
    async def stop_recording_services(
        cls,
        query_db: Session,
        request_model: WebRecordingStopRequestModel,
    ) -> CrudResponseModel:
        session_obj = WebCaseDao.get_recording_session(query_db, request_model.recording_id)
        if session_obj is None:
            return CrudResponseModel(is_success=False, message="录制会话不存在")

        agent = await cls._resolve_agent(
            query_db,
            request_model.agent_id or session_obj.agent_id,
            request_model.agent_code or session_obj.agent_code,
        )
        if agent is None or not agent.agent_code:
            return CrudResponseModel(is_success=False, message="未找到可用的Agent")

        stop_message = {
            "requestType": TstepTypeEnum.webui.value,
            "command": "stop_recording",
            "recordingId": session_obj.recording_id,
        }
        updated_options: dict[str, Any] | None = None
        if request_model.close_browser_on_stop is not None:
            updated_options = cls._loads(session_obj.options_json, {})
            updated_options["closeBrowserOnStop"] = request_model.close_browser_on_stop
            stop_message["closeBrowserOnStop"] = request_model.close_browser_on_stop

        result = await send_message(
            agent.agent_code,
            stop_message,
        )
        if result.status_code != AgentResponseEnum.SUCCESS.value:
            # 停止指令没送达（Agent 离线/超时）：本地会话仍收敛到"已停止"终态，
            # 否则录制会话永久卡在"录制中"，前端停止按钮永远不复位。
            # 已捕获的事件保留，仍可用于录制转模板。
            now = datetime.now()
            WebCaseDao.update_recording_session(
                query_db,
                session_obj.recording_id,
                {
                    "status": 5,
                    "ended_at": now,
                    "last_event_at": now,
                    "error_message": f"停止指令发送失败（{result.message}），录制会话已按停止处理",
                    "update_time": now,
                },
            )
            query_db.commit()
            logger.warning(
                f"录制停止指令发送失败，本地收敛为已停止: recording_id={session_obj.recording_id}, "
                f"agent={agent.agent_code}, error={result.message}"
            )
            return CrudResponseModel(
                is_success=False,
                message=f"停止指令发送失败（{result.message}），录制会话已标记停止；已捕获步骤仍可转模板",
            )
        if isinstance(result.response, AgentResponseWebUI) and result.response.success is False:
            return CrudResponseModel(
                is_success=False,
                message=result.response.message or "客户端停止录制失败",
            )

        now = datetime.now()
        stop_summary_payload: dict[str, Any] = {
            "status": "stop_requested",
            "message": "录制停止指令已发送",
            "stopRequestedAt": now.isoformat(),
        }
        if isinstance(result.response, AgentResponseWebUI) and isinstance(result.response.data, dict):
            stop_summary_payload["stopResult"] = result.response.data
        update_data = {
            "status": 5,
            "ended_at": now,
            "last_event_at": now,
            "result_summary_json": cls._dumps(stop_summary_payload),
        }
        if updated_options is not None:
            update_data["options_json"] = cls._dumps(updated_options)
        affected_rows = (
            query_db.query(HrmWebRecordingSession)
            .filter(
                HrmWebRecordingSession.recording_id == session_obj.recording_id,
                HrmWebRecordingSession.status.in_([2]),
            )
            .update(update_data)
        )
        query_db.commit()
        if affected_rows <= 0:
            return CrudResponseModel(is_success=True, message="录制会话已结束")
        return CrudResponseModel(is_success=True, message="录制停止指令已发送")

    @classmethod
    def apply_recording_to_case_services(
        cls,
        query_db: Session,
        request_model: WebRecordingApplyRequestModel,
        *,
        manager: int | None,
        dept_id: int | None,
        user_name: str | None,
    ) -> CrudResponseModel:
        session_obj = WebCaseDao.get_recording_session(query_db, request_model.recording_id)
        if session_obj is None:
            return CrudResponseModel(is_success=False, message="录制会话不存在")

        web_case_id = request_model.web_case_id or session_obj.web_case_id
        if not web_case_id:
            return CrudResponseModel(is_success=False, message="缺少目标Web用例ID")

        web_case = WebCaseDao.get_web_case_by_id(query_db, web_case_id)
        if web_case is None:
            return CrudResponseModel(is_success=False, message="目标Web用例不存在")

        events = WebCaseDao.list_recording_events(query_db, request_model.recording_id)
        recording_steps = cls._build_steps_from_recording_events(events)
        if not recording_steps:
            return CrudResponseModel(is_success=False, message="录制会话中没有可用步骤")

        detail = cls._build_detail_model(query_db, web_case)
        merged_steps: list[WebStepModel] = []
        if not request_model.replace_steps:
            for index, step in enumerate(detail.steps, start=1):
                step.step_index = index
                merged_steps.append(step)

        for step in recording_steps:
            merged_steps.append(cls._clone_step_for_persist(step, len(merged_steps) + 1))

        detail.steps = merged_steps
        detail.update_by = user_name
        detail.create_by = detail.create_by or user_name
        detail.manager = manager or detail.manager
        detail.dept_id = dept_id or detail.dept_id
        result = cls.edit_web_case_services(query_db, detail)
        if result.is_success:
            WebCaseDao.update_recording_session(
                query_db,
                request_model.recording_id,
                {
                    "web_case_id": web_case_id,
                    "update_by": user_name or session_obj.update_by,
                    "update_time": datetime.now(),
                },
            )
            query_db.commit()
        return result

    @classmethod
    def save_recording_as_case_services(
        cls,
        query_db: Session,
        request_model: WebRecordingSaveCaseRequestModel,
        *,
        manager: int | None,
        dept_id: int | None,
        user_name: str | None,
    ) -> CrudResponseModel:
        session_obj = WebCaseDao.get_recording_session(query_db, request_model.recording_id)
        if session_obj is None:
            return CrudResponseModel(is_success=False, message="录制会话不存在")

        events = WebCaseDao.list_recording_events(query_db, request_model.recording_id)
        recording_steps = cls._build_steps_from_recording_events(events)
        if not recording_steps:
            return CrudResponseModel(is_success=False, message="录制会话中没有可用步骤")

        source_case = None
        if session_obj.web_case_id:
            source_case = WebCaseDao.get_web_case_by_id(query_db, session_obj.web_case_id)

        add_case = AddWebCaseModel(
            caseName=request_model.case_name,
            projectId=request_model.project_id if request_model.project_id is not None else getattr(source_case, "project_id", None),
            moduleId=request_model.module_id if request_model.module_id is not None else getattr(source_case, "module_id", None),
            startUrl=request_model.start_url
            if request_model.start_url is not None
            else (session_obj.start_url or getattr(source_case, "start_url", None)),
            browserName=request_model.browser_name or session_obj.browser_name or getattr(source_case, "browser_name", "chromium"),
            headless=request_model.headless
            if request_model.headless is not None
            else bool(session_obj.headless if session_obj.headless is not None else getattr(source_case, "headless", False)),
            runtimeSettings=cls._loads(getattr(source_case, "runtime_settings_json", None), {}),
            notes=request_model.notes
            if request_model.notes is not None
            else (getattr(source_case, "notes", None) or f"由录制[{session_obj.session_name}]生成"),
            status=request_model.status,
            remark=request_model.remark,
            steps=[cls._clone_step_for_persist(step, index) for index, step in enumerate(recording_steps, start=1)],
            manager=manager,
            deptId=dept_id,
            createBy=user_name,
            updateBy=user_name,
        )
        result = cls.add_web_case_services(query_db, add_case)
        if result.is_success:
            created_case_id = None
            if isinstance(result.result, dict):
                created_case_id = result.result.get("webCaseId") or result.result.get("web_case_id")
            WebCaseDao.update_recording_session(
                query_db,
                session_obj.recording_id,
                {
                    "web_case_id": created_case_id,
                    "update_by": user_name or session_obj.update_by,
                    "update_time": datetime.now(),
                },
            )
            query_db.commit()
        return result

    @classmethod
    async def replay_recording_services(
        cls,
        query_db: Session,
        request_model: WebRecordingReplayRequestModel,
        *,
        manager: int | None = None,
        dept_id: int | None = None,
        user_name: str | None = None,
    ) -> CrudResponseModel:
        """录制回放（异步两段式）：校验并创建执行记录后立即返回，后台下发执行。

        此前回放是同步长请求（等 Agent 跑完全部步骤），多步录制必然触发
        服务端/前端超时且不留任何执行记录。现对齐用例执行与配置任务运行
        的模式：回放记录落 hrm_web_case_run（recording_id 指向来源录制、
        trigger_type=recording_replay），创建即返回；Agent 的
        web_run_step/status/finished/error 事件经既有事件路由实时推进该
        记录状态，前端到「执行记录」中查看进度与结果。

        :param manager: 操作人用户 ID（数据权限）
        :param dept_id: 操作人部门 ID（数据权限）
        :param user_name: 操作人账号（审计字段）
        """
        session_obj = WebCaseDao.get_recording_session(query_db, request_model.recording_id)
        if session_obj is None:
            return CrudResponseModel(is_success=False, message="录制会话不存在")

        recording_detail = cls.recording_detail_services(query_db, request_model.recording_id)
        if recording_detail is None or not recording_detail.steps:
            return CrudResponseModel(is_success=False, message="录制会话中没有可回放步骤")

        agent = await cls._resolve_agent(
            query_db,
            request_model.agent_id or session_obj.agent_id,
            request_model.agent_code or session_obj.agent_code,
        )
        if agent is None or not agent.agent_code:
            return CrudResponseModel(is_success=False, message="未找到可用的Agent")

        credential_binding_id = str(request_model.credential_binding_id or "").strip()
        state_source_type = "credential" if credential_binding_id else "none"
        try:
            profile_runtime_overrides = await cls._resolve_credential_runtime_overrides(query_db, credential_binding_id)
            browser_session_runtime_overrides = {}
        except ValueError as exc:
            return CrudResponseModel(is_success=False, message=str(exc))
        merged_runtime_overrides = cls._merge_runtime_overrides(
            profile_runtime_overrides,
            browser_session_runtime_overrides,
        )
        merged_runtime_overrides = cls._merge_runtime_overrides(
            merged_runtime_overrides,
            request_model.runtime_overrides,
        )

        runtime_options = request_model.model_dump(
            mode="json",
            by_alias=True,
            exclude={
                "recording_id",
                "agent_id",
                "agent_code",
                "persist_context_enabled",
                "persist_context_auto_sync_session",
                "persist_context_key",
                "credential_binding_id",
                "runtime_overrides",
            },
        )
        persist_context_enabled = bool(credential_binding_id and request_model.persist_context_enabled)
        persist_context_auto_sync_session = bool(
            persist_context_enabled and request_model.persist_context_auto_sync_session
        )
        persist_context_key = str(
            request_model.persist_context_key
            or ""
        ).strip()
        runtime_options["stateSourceType"] = state_source_type
        runtime_options["persistContextEnabled"] = persist_context_enabled
        runtime_options["persistContextAutoSyncSession"] = persist_context_auto_sync_session
        runtime_options["credentialBindingId"] = credential_binding_id
        if persist_context_key:
            runtime_options["persistContextKey"] = persist_context_key
        if persist_context_enabled:
            persist_context_hosts = cls._resolve_persist_context_hosts(
                merged_runtime_overrides,
                persist_context_key,
            )
            if persist_context_hosts:
                runtime_options["persistContextHosts"] = persist_context_hosts
        if merged_runtime_overrides:
            runtime_options["runtimeOverrides"] = merged_runtime_overrides

        start_url = (
            merged_runtime_overrides.get("startUrl")
            or merged_runtime_overrides.get("start_url")
            or recording_detail.start_url
        )
        browser_name = request_model.browser_name or recording_detail.browser_name
        headless = (
            request_model.headless
            if request_model.headless is not None
            else recording_detail.headless
        )
        case_data = {
            "webCaseId": recording_detail.web_case_id or 0,
            "caseName": recording_detail.session_name or f"录制回放-{recording_detail.recording_id}",
            "startUrl": start_url,
            "browserName": browser_name,
            "headless": headless,
            "steps": [step.model_dump(mode="json", by_alias=True) for step in recording_detail.steps],
        }

        # 创建回放执行记录并立即返回：状态 RUNNING，Agent 事件随后推进终态。
        # recording_id 指向来源录制会话，trigger_type 与用例执行区分。
        started_at = datetime.now()
        run_record = HrmWebCaseRun(
            web_case_id=recording_detail.web_case_id,
            recording_id=recording_detail.recording_id,
            agent_id=agent.agent_id,
            agent_code=agent.agent_code,
            trigger_type="recording_replay",
            status=CaseRunStatus.running.value,
            started_at=started_at,
            result_json=cls._dumps(
                {
                    "recordingId": recording_detail.recording_id,
                    "recordingSessionName": recording_detail.session_name,
                    "replay": True,
                }
            ),
            manager=manager,
            dept_id=dept_id or -1,
            create_by=user_name or "",
            update_by=user_name or "",
        )
        WebCaseDao.create_run_record(query_db, run_record)
        query_db.commit()
        run_id = run_record.web_case_run_id

        # 后台任务下发执行命令：不阻塞请求返回。Agent 事件按 webCaseRunId
        # 回流到 handle_agent_run_event，命中本记录后实时推进状态；
        # 下发失败时直接把记录置为失败终态（无事件可依赖）。
        async def _dispatch_replay() -> None:
            try:
                response = await send_message(
                    agent.agent_code,
                    {
                        "requestType": TstepTypeEnum.webui.value,
                        "command": "run_case",
                        "webCaseRunId": run_id,
                        "caseData": case_data,
                        "runtimeOptions": runtime_options,
                    },
                    timeout_seconds=None,
                )
                if response.status_code != AgentResponseEnum.SUCCESS.value:
                    cls._fail_replay_run_in_new_session(
                        run_id,
                        response.message or "回放下发失败",
                        agent.agent_code,
                    )
            except Exception as exc:  # noqa: BLE001 下发异常同样收敛为终态
                logger.warning(f"录制回放下发异常: run_id={run_id}, error={exc}")
                cls._fail_replay_run_in_new_session(run_id, str(exc) or "回放下发异常", agent.agent_code)

        asyncio.create_task(_dispatch_replay())

        return CrudResponseModel(
            is_success=True,
            message="回放已开始，请到执行记录中查看进度与结果",
            result={
                "webCaseRunId": str(run_id),
                "recordingId": recording_detail.recording_id,
                "sessionName": recording_detail.session_name,
                "status": "running",
                "async": True,
            },
        )

    @classmethod
    def _fail_replay_run_in_new_session(
        cls, run_id: int, error_message: str, agent_code: str
    ) -> None:
        """回放下发失败时用独立会话把执行记录置为失败终态。

        后台任务中请求会话已不可用，必须自建会话；仅在记录仍处于
        RUNNING 时写入，避免覆盖事件已写入的终态。
        """
        from config.database import SessionLocal

        try:
            with SessionLocal() as db:
                run_record = WebCaseDao.get_run_record(db, run_id)
                if run_record is None or int(run_record.status or 0) != CaseRunStatus.running.value:
                    return
                now = datetime.now()
                started_at = run_record.started_at or now
                WebCaseDao.update_run_record(
                    db,
                    run_id,
                    {
                        "status": CaseRunStatus.failed.value,
                        "error_message": error_message,
                        "ended_at": now,
                        "duration_ms": max(0, int((now - started_at).total_seconds() * 1000)),
                        "update_time": now,
                    },
                )
                db.commit()
        except Exception as exc:  # noqa: BLE001 收敛失败只记日志
            logger.warning(f"回放执行记录失败终态写入异常: run_id={run_id}, error={exc}")

    @classmethod
    def list_run_record_services(
        cls,
        query_db: Session,
        query_object: WebCaseRunRecordPageQueryModel,
    ) -> PageResponseModel:
        return WebCaseDao.list_run_records(query_db, query_object)

    @classmethod
    def run_record_detail_services(cls, query_db: Session, web_case_run_id: int) -> WebCaseRunDetailModel | None:
        run_record = WebCaseDao.get_run_record(query_db, web_case_run_id)
        if run_record is None:
            return None
        web_case = (
            WebCaseDao.get_web_case_by_id(query_db, run_record.web_case_id)
            if run_record.web_case_id
            else None
        )
        return cls._build_run_record_model(
            run_record,
            case_name=web_case.case_name if web_case else None,
        )

    @classmethod
    async def run_web_case_services(
        cls,
        query_db: Session,
        request_model: WebCaseRunRequestModel,
        *,
        manager: int | None,
        dept_id: int | None,
        user_name: str | None,
    ) -> CrudResponseModel:
        detail = cls.web_case_detail_services(query_db, request_model.web_case_id)
        if detail is None:
            return CrudResponseModel(is_success=False, message="Web用例不存在")

        agent = await cls._resolve_agent(query_db, request_model.agent_id, request_model.agent_code)
        if agent is None or not agent.agent_code:
            return CrudResponseModel(is_success=False, message="未找到可用的Agent")

        state_source_type = "credential" if str(request_model.credential_binding_id or "").strip() else "none"
        credential_binding_id = str(request_model.credential_binding_id or "").strip()
        try:
            # 手动登录时凭证内容允许为空：首次执行还没有浏览器状态，登录后由 Agent 上报。
            profile_runtime_overrides = await cls._resolve_credential_runtime_overrides(
                query_db, credential_binding_id, allow_empty_state=bool(request_model.manual_login_enabled)
            )
            browser_session_runtime_overrides = {}
        except ValueError as exc:
            return CrudResponseModel(is_success=False, message=str(exc))
        merged_runtime_overrides = cls._merge_runtime_overrides(profile_runtime_overrides, browser_session_runtime_overrides)
        merged_runtime_overrides = cls._merge_runtime_overrides(merged_runtime_overrides, request_model.runtime_overrides)

        started_at = datetime.now()
        run_record = HrmWebCaseRun(
            web_case_id=int(detail.web_case_id),
            agent_id=agent.agent_id,
            agent_code=agent.agent_code,
            trigger_type=request_model.trigger_type,
            status=CaseRunStatus.running.value,
            started_at=started_at,
            manager=manager,
            dept_id=dept_id or -1,
            create_by=user_name or "",
            update_by=user_name or "",
        )
        WebCaseDao.create_run_record(query_db, run_record)
        query_db.commit()

        case_data = detail.model_dump(mode="json", by_alias=True)
        runtime_options = request_model.model_dump(
            mode="json",
            by_alias=True,
            exclude={"web_case_id", "agent_id", "agent_code", "credential_binding_id", "runtime_overrides"},
        )
        manual_login_enabled = bool(request_model.manual_login_enabled)
        manual_login_wait_sec = cls._normalize_manual_login_wait_sec(request_model.manual_login_wait_sec)
        manual_login_require_confirm = bool(request_model.manual_login_require_confirm)
        persist_context_enabled = bool(credential_binding_id and request_model.persist_context_enabled)
        persist_context_auto_sync_session = bool(
            persist_context_enabled and request_model.persist_context_auto_sync_session
        )
        persist_context_key = str(
            request_model.persist_context_key
            or ""
        ).strip()
        runtime_options["manualLoginEnabled"] = manual_login_enabled
        runtime_options["manualLoginWaitSec"] = manual_login_wait_sec
        runtime_options["manualLoginRequireConfirm"] = manual_login_require_confirm
        runtime_options["stateSourceType"] = state_source_type
        runtime_options["persistContextEnabled"] = persist_context_enabled
        runtime_options["persistContextAutoSyncSession"] = persist_context_auto_sync_session
        runtime_options["credentialBindingId"] = credential_binding_id
        if persist_context_key:
            runtime_options["persistContextKey"] = persist_context_key
        if persist_context_enabled:
            persist_context_hosts = cls._resolve_persist_context_hosts(merged_runtime_overrides, persist_context_key)
            if persist_context_hosts:
                runtime_options["persistContextHosts"] = persist_context_hosts
        if merged_runtime_overrides:
            runtime_options["runtimeOverrides"] = merged_runtime_overrides

        if manual_login_enabled and manual_login_require_confirm:
            prepare_response = await send_message(
                agent.agent_code,
                {
                    "requestType": TstepTypeEnum.webui.value,
                    "command": "prepare_run_case",
                    "webCaseRunId": run_record.web_case_run_id,
                    "caseData": case_data,
                    "runtimeOptions": runtime_options,
                },
                timeout_seconds=max(120, manual_login_wait_sec + 90),
            )
            if prepare_response.status_code != AgentResponseEnum.SUCCESS.value:
                ended_at = datetime.now()
                duration_ms = int((ended_at - started_at).total_seconds() * 1000)
                WebCaseDao.update_run_record(
                    query_db,
                    run_record.web_case_run_id,
                    {
                        "status": CaseRunStatus.failed.value,
                        "ended_at": ended_at,
                        "duration_ms": duration_ms,
                        "error_message": prepare_response.message,
                        "update_by": user_name or run_record.update_by,
                        "update_time": datetime.now(),
                    },
                )
                query_db.commit()
                return CrudResponseModel(is_success=False, message=prepare_response.message)

            agent_success, agent_status, prepare_result, prepare_message = cls._extract_agent_webui_payload(prepare_response)
            if not agent_success:
                ended_at = datetime.now()
                duration_ms = int((ended_at - started_at).total_seconds() * 1000)
                failure_message = prepare_message or "执行准备失败"
                WebCaseDao.update_run_record(
                    query_db,
                    run_record.web_case_run_id,
                    {
                        "status": CaseRunStatus.failed.value,
                        "ended_at": ended_at,
                        "duration_ms": duration_ms,
                        "result_json": cls._dumps(prepare_result),
                        "error_message": failure_message,
                        "update_by": user_name or run_record.update_by,
                        "update_time": datetime.now(),
                    },
                )
                query_db.commit()
                return CrudResponseModel(is_success=False, message=failure_message)

            waiting_result = {
                **(prepare_result if isinstance(prepare_result, dict) else {}),
                "awaitingManualConfirm": True,
                "manualLoginStatus": agent_status or "waiting_manual_login",
            }
            WebCaseDao.update_run_record(
                query_db,
                run_record.web_case_run_id,
                {
                    "status": CaseRunStatus.running.value,
                    "result_json": cls._dumps(waiting_result),
                    "error_message": None,
                    "update_by": user_name or run_record.update_by,
                    "update_time": datetime.now(),
                },
            )
            query_db.commit()
            return CrudResponseModel(
                is_success=True,
                message=prepare_message or "浏览器已就绪，请手动登录后继续执行",
                result=WebCaseRunRecordModel(
                    webCaseRunId=run_record.web_case_run_id,
                    webCaseId=run_record.web_case_id,
                    agentId=run_record.agent_id,
                    agentCode=run_record.agent_code,
                    triggerType=run_record.trigger_type,
                    status=CaseRunStatus.running.value,
                    startedAt=started_at,
                    endedAt=None,
                    durationMs=None,
                    result=waiting_result,
                    errorMessage=None,
                ).model_dump(by_alias=True),
            )

        request_timeout_seconds: int | None = None
        if manual_login_enabled:
            request_timeout_seconds = max(120, manual_login_wait_sec + 600)
        response = await send_message(
            agent.agent_code,
            {
                "requestType": TstepTypeEnum.webui.value,
                "command": "run_case",
                "webCaseRunId": run_record.web_case_run_id,
                "caseData": case_data,
                "runtimeOptions": runtime_options,
            },
            timeout_seconds=request_timeout_seconds,
        )
        ended_at = datetime.now()
        duration_ms = int((ended_at - started_at).total_seconds() * 1000)

        if response.status_code != AgentResponseEnum.SUCCESS.value:
            WebCaseDao.update_run_record(
                query_db,
                run_record.web_case_run_id,
                {
                    "status": CaseRunStatus.failed.value,
                    "ended_at": ended_at,
                    "duration_ms": duration_ms,
                    "error_message": response.message,
                    "update_by": user_name or run_record.update_by,
                    "update_time": datetime.now(),
                },
            )
            query_db.commit()
            return CrudResponseModel(is_success=False, message=response.message)

        success, response_result, failure_message = cls._extract_webui_run_response(response)
        run_status = CaseRunStatus.passed.value if success else CaseRunStatus.failed.value
        WebCaseDao.update_run_record(
            query_db,
            run_record.web_case_run_id,
            {
                "status": run_status,
                "ended_at": ended_at,
                "duration_ms": duration_ms,
                "result_json": cls._dumps(response_result),
                "error_message": None if success else failure_message,
                "update_by": user_name or run_record.update_by,
                "update_time": datetime.now(),
            },
        )
        # 定位回学与元素候选记录仅对关联了用例的执行生效；录制回放记录无用例时跳过。
        if detail is not None:
            cls._apply_locator_learning_to_case(
                query_db,
                detail,
                response_result,
                user_name=user_name,
            )
            if success:
                cls._record_element_candidates(query_db, detail, response_result, manager, dept_id, user_name)
        query_db.commit()

        return CrudResponseModel(
            is_success=success,
            message="执行完成" if success else (failure_message or "执行失败"),
            result=WebCaseRunRecordModel(
                webCaseRunId=run_record.web_case_run_id,
                webCaseId=run_record.web_case_id,
                agentId=run_record.agent_id,
                agentCode=run_record.agent_code,
                triggerType=run_record.trigger_type,
                status=run_status,
                startedAt=started_at,
                endedAt=ended_at,
                durationMs=duration_ms,
                result=response_result,
                errorMessage=None if success else failure_message,
            ).model_dump(by_alias=True),
        )

    @classmethod
    async def continue_web_case_services(
        cls,
        query_db: Session,
        request_model: WebCaseRunContinueRequestModel,
    ) -> CrudResponseModel:
        run_record = WebCaseDao.get_run_record(query_db, request_model.web_case_run_id)
        if run_record is None:
            return CrudResponseModel(is_success=False, message="执行记录不存在")
        if int(run_record.status or 0) != CaseRunStatus.running.value:
            return CrudResponseModel(is_success=False, message="当前执行记录不处于可继续状态")

        agent = await cls._resolve_agent(
            query_db,
            request_model.agent_id or run_record.agent_id,
            request_model.agent_code or run_record.agent_code,
        )
        if agent is None or not agent.agent_code:
            return CrudResponseModel(is_success=False, message="未找到可用的Agent")

        response = await send_message(
            agent.agent_code,
            {
                "requestType": TstepTypeEnum.webui.value,
                "command": "continue_run_case",
                "webCaseRunId": run_record.web_case_run_id,
            },
            timeout_seconds=3600,
        )
        ended_at = datetime.now()
        started_at = run_record.started_at or ended_at
        duration_ms = int((ended_at - started_at).total_seconds() * 1000)

        if response.status_code != AgentResponseEnum.SUCCESS.value:
            WebCaseDao.update_run_record(
                query_db,
                run_record.web_case_run_id,
                {
                    "status": CaseRunStatus.failed.value,
                    "ended_at": ended_at,
                    "duration_ms": duration_ms,
                    "error_message": response.message,
                    "update_by": run_record.update_by,
                    "update_time": datetime.now(),
                },
            )
            query_db.commit()
            return CrudResponseModel(is_success=False, message=response.message)

        success, response_result, failure_message = cls._extract_webui_run_response(response)
        run_status = CaseRunStatus.passed.value if success else CaseRunStatus.failed.value
        WebCaseDao.update_run_record(
            query_db,
            run_record.web_case_run_id,
            {
                "status": run_status,
                "ended_at": ended_at,
                "duration_ms": duration_ms,
                "result_json": cls._dumps(response_result),
                "error_message": None if success else failure_message,
                "update_by": run_record.update_by,
                "update_time": datetime.now(),
            },
        )
        detail = (
            cls.web_case_detail_services(query_db, run_record.web_case_id)
            if run_record.web_case_id
            else None
        )
        if detail is not None:
            cls._apply_locator_learning_to_case(
                query_db,
                detail,
                response_result,
                user_name=run_record.update_by,
            )
            if success:
                cls._record_element_candidates(query_db, detail, response_result, run_record.manager, run_record.dept_id, run_record.update_by)
        query_db.commit()

        return CrudResponseModel(
            is_success=success,
            message="执行完成" if success else (failure_message or "执行失败"),
            result=WebCaseRunRecordModel(
                webCaseRunId=run_record.web_case_run_id,
                webCaseId=run_record.web_case_id,
                agentId=run_record.agent_id,
                agentCode=run_record.agent_code,
                triggerType=run_record.trigger_type,
                status=run_status,
                startedAt=started_at,
                endedAt=ended_at,
                durationMs=duration_ms,
                result=response_result,
                errorMessage=None if success else failure_message,
            ).model_dump(by_alias=True),
        )

    @classmethod
    async def _stop_or_cancel_web_case_services(
        cls,
        query_db: Session,
        request_model: WebCaseRunStopRequestModel,
        *,
        command: str,
        default_reason: str,
        require_waiting_confirm: bool,
    ) -> CrudResponseModel:
        """通用执行中断逻辑：用于停止执行与取消准备态。"""
        run_record = WebCaseDao.get_run_record(query_db, request_model.web_case_run_id)
        if run_record is None:
            return CrudResponseModel(is_success=False, message="执行记录不存在")
        if int(run_record.status or 0) != CaseRunStatus.running.value:
            return CrudResponseModel(is_success=False, message="当前执行记录不处于可中断状态")
        if require_waiting_confirm and not cls._is_run_waiting_manual_confirm(run_record):
            return CrudResponseModel(is_success=False, message="当前执行记录不处于准备等待确认状态")

        agent = await cls._resolve_agent(
            query_db,
            request_model.agent_id or run_record.agent_id,
            request_model.agent_code or run_record.agent_code,
        )
        if agent is None or not agent.agent_code:
            return CrudResponseModel(is_success=False, message="未找到可用的Agent")

        cancel_reason = str(request_model.reason or default_reason).strip() or default_reason
        response = await send_message(
            agent.agent_code,
            {
                "requestType": TstepTypeEnum.webui.value,
                "command": command,
                "webCaseRunId": run_record.web_case_run_id,
                "reason": cancel_reason,
            },
            timeout_seconds=120,
        )
        if response.status_code != AgentResponseEnum.SUCCESS.value:
            return CrudResponseModel(is_success=False, message=response.message)

        ended_at = datetime.now()
        started_at = run_record.started_at or ended_at
        duration_ms = int((ended_at - started_at).total_seconds() * 1000)
        merged_result = cls._merge_run_result_payload(
            run_record,
            {
                "cancelled": True,
                "cancelReason": cancel_reason,
                "cancelCommand": command,
                "cancelledAt": ended_at.isoformat(),
            },
        )
        WebCaseDao.update_run_record(
            query_db,
            run_record.web_case_run_id,
            {
                "status": CaseRunStatus.failed.value,
                "ended_at": ended_at,
                "duration_ms": duration_ms,
                "result_json": cls._dumps(merged_result),
                "error_message": cancel_reason,
                "update_by": run_record.update_by,
                "update_time": datetime.now(),
            },
        )
        query_db.commit()
        return CrudResponseModel(
            is_success=True,
            message=cancel_reason,
            result=WebCaseRunRecordModel(
                webCaseRunId=run_record.web_case_run_id,
                webCaseId=run_record.web_case_id,
                agentId=run_record.agent_id,
                agentCode=run_record.agent_code,
                triggerType=run_record.trigger_type,
                status=CaseRunStatus.failed.value,
                startedAt=started_at,
                endedAt=ended_at,
                durationMs=duration_ms,
                result=merged_result,
                errorMessage=cancel_reason,
            ).model_dump(by_alias=True),
        )

    @classmethod
    async def stop_web_case_services(
        cls,
        query_db: Session,
        request_model: WebCaseRunStopRequestModel,
    ) -> CrudResponseModel:
        """停止执行中的Web用例。"""
        return await cls._stop_or_cancel_web_case_services(
            query_db,
            request_model,
            command="stop_run_case",
            default_reason="已手动停止执行",
            require_waiting_confirm=False,
        )

    @classmethod
    async def cancel_web_case_services(
        cls,
        query_db: Session,
        request_model: WebCaseRunCancelRequestModel,
    ) -> CrudResponseModel:
        """取消等待确认中的执行准备态。"""
        return await cls._stop_or_cancel_web_case_services(
            query_db,
            request_model,
            command="cancel_run_case",
            default_reason="已取消执行准备",
            require_waiting_confirm=True,
        )

    @classmethod
    def _record_element_candidates(
        cls,
        query_db: Session,
        detail: WebCaseDetailModel,
        response_result: dict[str, Any],
        manager: int | None,
        dept_id: int | None,
        user_name: str | None,
    ) -> None:
        step_results = response_result.get("steps", [])
        if not isinstance(step_results, list):
            return

        step_map = {str(step.step_id): step for step in detail.steps if step.target_snapshot}
        for item in step_results:
            if not isinstance(item, dict):
                continue
            if item.get("status") not in ("passed", "success", 1, "ok"):
                continue

            step_id = str(item.get("stepId") or item.get("step_id") or "")
            step = step_map.get(step_id)
            if step is None or step.target_snapshot is None:
                continue

            target_snapshot = step.target_snapshot
            fingerprint = target_snapshot.fingerprint or cls._build_fingerprint(target_snapshot)
            candidate = WebCaseDao.get_element_candidate(query_db, detail.project_id, detail.module_id, fingerprint)
            if candidate is None:
                candidate = HrmWebElementCandidate(
                    project_id=detail.project_id,
                    module_id=detail.module_id,
                    web_case_id=int(detail.web_case_id) if detail.web_case_id else None,
                    step_id=int(step.step_id) if step.step_id else None,
                    candidate_name=step.step_name or target_snapshot.element_text or "录制元素",
                    fingerprint=fingerprint,
                    context_json=cls._dumps(target_snapshot.context.model_dump(by_alias=True)),
                    locator_summary_json=cls._dumps([loc.model_dump(by_alias=True) for loc in target_snapshot.locators]),
                    success_count=1,
                    status=1,
                    last_seen_at=datetime.now(),
                    manager=manager,
                    dept_id=dept_id or -1,
                    create_by=user_name or "",
                    update_by=user_name or "",
                )
                WebCaseDao.add_element_candidate(query_db, candidate)
            else:
                WebCaseDao.touch_candidate(
                    query_db,
                    candidate.candidate_id,
                    {
                        "success_count": candidate.success_count + 1,
                        "last_seen_at": datetime.now(),
                        "update_by": user_name or candidate.update_by,
                        "update_time": datetime.now(),
                    },
                )
                candidate.success_count += 1

            if candidate.success_count < cls.ELEMENT_PROMOTION_THRESHOLD:
                continue

            existed_element = WebCaseDao.get_element_by_fingerprint(query_db, detail.project_id, detail.module_id, fingerprint)
            if existed_element is not None:
                WebCaseDao.touch_candidate(
                    query_db,
                    candidate.candidate_id,
                    {"status": 2, "update_by": user_name or candidate.update_by, "update_time": datetime.now()},
                )
                continue

            element = HrmWebElement(
                project_id=detail.project_id,
                module_id=detail.module_id,
                element_name=step.step_name or target_snapshot.element_text or "自动沉淀元素",
                fingerprint=fingerprint,
                description=f"来源Web用例[{detail.case_name}]步骤[{step.step_name}]",
                status=2,
                manager=manager,
                dept_id=dept_id or -1,
                create_by=user_name or "",
                update_by=user_name or "",
            )
            WebCaseDao.add_element(query_db, element)
            for locator in target_snapshot.locators:
                WebCaseDao.add_element_locator(
                    query_db,
                    HrmWebElementLocator(
                        element_id=element.element_id,
                        locator_type=locator.locator_type,
                        locator_value_json=cls._dumps(locator.locator_value),
                        priority=locator.priority,
                        enabled=locator.enabled,
                        manager=manager,
                        dept_id=dept_id or -1,
                        create_by=user_name or "",
                        update_by=user_name or "",
                    ),
                )
            WebCaseDao.touch_candidate(
                query_db,
                candidate.candidate_id,
                {"status": 2, "update_by": user_name or candidate.update_by, "update_time": datetime.now()},
            )

    @classmethod
    def handle_agent_recording_event(
        cls,
        query_db: Session,
        agent_code: str,
        message_data: dict[str, Any],
    ) -> None:
        recording_id = message_data.get("recording_id") or message_data.get("recordingId")
        if not recording_id:
            return

        session_obj = WebCaseDao.get_recording_session(query_db, int(recording_id))
        if session_obj is None:
            logger.warning(f"未找到录制会话，recording_id={recording_id}")
            return

        message_type = message_data.get("type")
        payload = message_data.get("payload") or {}
        recording_options = cls._loads(session_obj.options_json, {})
        runtime_options = {}
        if isinstance(recording_options, dict):
            runtime_options = cls._loads(recording_options.get("runtimeOptions"), {})
            if not isinstance(runtime_options, dict):
                runtime_options = {}
        now = datetime.now()

        if message_type == "record_event":
            event_index = message_data.get("event_index") or message_data.get("eventIndex")
            if event_index is None:
                event_index = WebCaseDao.get_next_recording_event_index(query_db, int(recording_id))
            event_obj = HrmWebRecordingEvent(
                recording_id=int(recording_id),
                event_index=int(event_index),
                event_type=payload.get("actionType") or payload.get("eventType") or "event",
                payload_json=cls._dumps(payload),
                manager=session_obj.manager,
                dept_id=session_obj.dept_id,
                create_by=session_obj.create_by,
                update_by=session_obj.update_by,
            )
            WebCaseDao.add_recording_event(query_db, event_obj)
            WebCaseDao.update_recording_session(
                query_db,
                int(recording_id),
                {
                    "status": 2,
                    "last_event_at": now,
                    "agent_code": agent_code,
                    "update_time": now,
                },
            )
            query_db.commit()
            return

        if message_type == "record_finished":
            summary_payload = payload if isinstance(payload, dict) else {}
            if not summary_payload.get("status"):
                summary_payload = {
                    **summary_payload,
                    "status": "finished",
                }
            WebCaseDao.update_recording_session(
                query_db,
                int(recording_id),
                {
                    "status": 3,
                    "ended_at": now,
                    "last_event_at": now,
                    "result_summary_json": cls._dumps(summary_payload),
                    "error_message": None,
                    "update_time": now,
                },
            )
            query_db.commit()
            web_case = (
                WebCaseDao.get_web_case_by_id(query_db, int(session_obj.web_case_id))
                if session_obj.web_case_id
                else None
            )
            cls._sync_runtime_state_to_browser_session(
                query_db,
                payload=summary_payload,
                runtime_options=runtime_options,
                default_session_id=cls._pick_first_non_empty_text(
                    runtime_options.get("browserSessionId"),
                    runtime_options.get("browser_session_id"),
                ),
                default_scope_key=cls._pick_first_non_empty_text(
                    runtime_options.get("persistContextKey"),
                    runtime_options.get("persist_context_key"),
                ),
                default_browser_name=cls._pick_first_non_empty_text(
                    runtime_options.get("browserName"),
                    runtime_options.get("browser_name"),
                    session_obj.browser_name,
                ),
                default_project_id=getattr(web_case, "project_id", None),
                default_module_id=getattr(web_case, "module_id", None),
                user_name=session_obj.update_by or session_obj.create_by,
                scene_label=f"recording-{recording_id}",
            )
            return

        if message_type == "record_error":
            summary_payload = payload if isinstance(payload, dict) else {}
            if not summary_payload.get("status"):
                summary_payload = {
                    **summary_payload,
                    "status": "failed",
                }
            WebCaseDao.update_recording_session(
                query_db,
                int(recording_id),
                {
                    "status": 4,
                    "ended_at": now,
                    "last_event_at": now,
                    "error_message": message_data.get("message") or payload.get("message"),
                    "result_summary_json": cls._dumps(summary_payload),
                    "update_time": now,
                },
            )
            query_db.commit()
            web_case = (
                WebCaseDao.get_web_case_by_id(query_db, int(session_obj.web_case_id))
                if session_obj.web_case_id
                else None
            )
            cls._sync_runtime_state_to_browser_session(
                query_db,
                payload=summary_payload,
                runtime_options=runtime_options,
                default_session_id=cls._pick_first_non_empty_text(
                    runtime_options.get("browserSessionId"),
                    runtime_options.get("browser_session_id"),
                ),
                default_scope_key=cls._pick_first_non_empty_text(
                    runtime_options.get("persistContextKey"),
                    runtime_options.get("persist_context_key"),
                ),
                default_browser_name=cls._pick_first_non_empty_text(
                    runtime_options.get("browserName"),
                    runtime_options.get("browser_name"),
                    session_obj.browser_name,
                ),
                default_project_id=getattr(web_case, "project_id", None),
                default_module_id=getattr(web_case, "module_id", None),
                user_name=session_obj.update_by or session_obj.create_by,
                scene_label=f"recording-{recording_id}",
            )
            return

        if message_type == "record_status":
            WebCaseDao.update_recording_session(
                query_db,
                int(recording_id),
                {
                    "last_event_at": now,
                    "result_summary_json": cls._dumps(payload),
                    "update_time": now,
                },
            )
            query_db.commit()
            return

    @classmethod
    def handle_agent_run_event(
        cls,
        query_db: Session,
        agent_code: str,
        message_data: dict[str, Any],
    ) -> None:
        """处理 Agent 上报的 Web 执行中间态事件，并实时落库。"""
        payload = message_data.get("payload")
        if not isinstance(payload, dict):
            payload = {}
        run_id = (
            message_data.get("web_case_run_id")
            or message_data.get("webCaseRunId")
            or payload.get("webCaseRunId")
            or payload.get("web_case_run_id")
        )
        if not run_id:
            return
        try:
            run_id_int = int(run_id)
        except Exception:
            return

        run_record = WebCaseDao.get_run_record(query_db, run_id_int)
        if run_record is None:
            logger.warning(f"未找到Web执行记录，web_case_run_id={run_id_int}")
            return

        message_type = str(message_data.get("type") or "").strip().lower()
        now = datetime.now()
        result_payload = cls._merge_run_result_payload(run_record)
        if not isinstance(result_payload, dict):
            result_payload = {}

        update_data: dict[str, Any] = {
            "agent_code": agent_code,
            "update_time": now,
        }
        if run_record.update_by:
            update_data["update_by"] = run_record.update_by

        current_status = int(run_record.status or 0)
        finished_statuses = {
            CaseRunStatus.passed.value,
            CaseRunStatus.failed.value,
            CaseRunStatus.error.value,
        }

        def _attach_common_payload() -> None:
            """将通用中间态字段写入结果JSON。"""
            phase = str(payload.get("phase") or "").strip().lower()
            if phase:
                result_payload["runPhase"] = phase
            if payload.get("pageUrl"):
                result_payload["pageUrl"] = payload.get("pageUrl")
            progress = payload.get("progress")
            if isinstance(progress, dict):
                result_payload["progress"] = progress
            current_step = payload.get("currentStep")
            if isinstance(current_step, dict):
                result_payload["currentStep"] = current_step
            if payload.get("awaitingManualConfirm") is True:
                result_payload["awaitingManualConfirm"] = True
            if payload.get("manualLoginStatus") is not None:
                result_payload["manualLoginStatus"] = payload.get("manualLoginStatus")
            result_patch = payload.get("resultPatch")
            if isinstance(result_patch, dict):
                result_payload.update(result_patch)
            cls._merge_runtime_debug_payload(
                result_payload,
                payload.get("runtimeDebug") if isinstance(payload.get("runtimeDebug"), dict) else None,
            )
            result_payload["lastProgressAt"] = now.isoformat()

        if message_type == "web_run_step":
            _attach_common_payload()
            step_payload = payload.get("step")
            if isinstance(step_payload, dict):
                step_results = cls._upsert_run_step_result(result_payload, step_payload)
                failed_reason = cls._extract_run_error_message({"steps": step_results})
                if failed_reason:
                    update_data["error_message"] = failed_reason
            if current_status not in finished_statuses:
                update_data["status"] = CaseRunStatus.running.value
            update_data["result_json"] = cls._dumps(result_payload)
            WebCaseDao.update_run_record(query_db, run_id_int, update_data)
            query_db.commit()
            return

        if message_type == "web_run_status":
            _attach_common_payload()
            if current_status not in finished_statuses:
                update_data["status"] = CaseRunStatus.running.value
            update_data["result_json"] = cls._dumps(result_payload)
            WebCaseDao.update_run_record(query_db, run_id_int, update_data)
            query_db.commit()
            return

        if message_type == "web_run_error":
            _attach_common_payload()
            if isinstance(payload.get("step"), dict):
                cls._upsert_run_step_result(result_payload, payload.get("step"))
            error_message = (
                str(message_data.get("message") or "").strip()
                or str(payload.get("message") or "").strip()
                or cls._extract_run_error_message(result_payload)
                or "执行失败"
            )
            update_data.update(
                {
                    "status": CaseRunStatus.failed.value,
                    "error_message": error_message,
                    "ended_at": now,
                    "result_json": cls._dumps(result_payload),
                }
            )
            started_at = run_record.started_at or now
            update_data["duration_ms"] = max(0, int((now - started_at).total_seconds() * 1000))
            WebCaseDao.update_run_record(query_db, run_id_int, update_data)
            # web_run_error 即执行失败，失败事件不做定位回学（学习发生在成功路径）；
            # web_case_id 判空兼容录制回放记录（回放记录可能没有关联用例）。
            if run_record.web_case_id:
                detail = cls.web_case_detail_services(query_db, int(run_record.web_case_id))
                if detail is not None:
                    cls._apply_locator_learning_to_case(
                        query_db,
                        detail,
                        result_payload,
                        user_name=run_record.update_by or run_record.create_by,
                    )
            query_db.commit()
            runtime_debug_fallback = (
                result_payload.get("runtimeDebug")
                if isinstance(result_payload.get("runtimeDebug"), dict)
                else {}
            )
            web_case = (
                WebCaseDao.get_web_case_by_id(query_db, int(run_record.web_case_id))
                if run_record.web_case_id
                else None
            )
            cls._sync_runtime_state_to_browser_session(
                query_db,
                payload=payload,
                runtime_options=runtime_debug_fallback,
                default_session_id=cls._pick_first_non_empty_text(
                    runtime_debug_fallback.get("browserSessionId"),
                    runtime_debug_fallback.get("browser_session_id"),
                ),
                default_scope_key=cls._pick_first_non_empty_text(
                    runtime_debug_fallback.get("persistContextKey"),
                    runtime_debug_fallback.get("persist_context_key"),
                ),
                default_browser_name=cls._pick_first_non_empty_text(
                    runtime_debug_fallback.get("browserName"),
                    runtime_debug_fallback.get("browser_name"),
                    getattr(web_case, "browser_name", None),
                ),
                default_project_id=getattr(web_case, "project_id", None),
                default_module_id=getattr(web_case, "module_id", None),
                user_name=run_record.update_by or run_record.create_by,
                scene_label=f"run-{run_id_int}",
            )
            return

        if message_type == "web_run_finished":
            _attach_common_payload()
            steps_payload = payload.get("steps")
            if isinstance(steps_payload, list):
                result_payload["steps"] = [item for item in steps_payload if isinstance(item, dict)]
            success_from_payload = payload.get("success")
            if isinstance(success_from_payload, bool):
                run_success = success_from_payload
            else:
                inferred = cls._infer_run_success_from_result(result_payload)
                run_success = inferred if inferred is not None else True
            failure_message = cls._extract_run_error_message(result_payload)
            update_data.update(
                {
                    "status": CaseRunStatus.passed.value if run_success else CaseRunStatus.failed.value,
                    "error_message": None if run_success else (failure_message or "执行失败"),
                    "ended_at": now,
                    "result_json": cls._dumps(result_payload),
                }
            )
            started_at = run_record.started_at or now
            update_data["duration_ms"] = max(0, int((now - started_at).total_seconds() * 1000))
            WebCaseDao.update_run_record(query_db, run_id_int, update_data)
            query_db.commit()
            runtime_debug_fallback = (
                result_payload.get("runtimeDebug")
                if isinstance(result_payload.get("runtimeDebug"), dict)
                else {}
            )
            web_case = (
                WebCaseDao.get_web_case_by_id(query_db, int(run_record.web_case_id))
                if run_record.web_case_id
                else None
            )
            cls._sync_runtime_state_to_browser_session(
                query_db,
                payload=payload,
                runtime_options=runtime_debug_fallback,
                default_session_id=cls._pick_first_non_empty_text(
                    runtime_debug_fallback.get("browserSessionId"),
                    runtime_debug_fallback.get("browser_session_id"),
                ),
                default_scope_key=cls._pick_first_non_empty_text(
                    runtime_debug_fallback.get("persistContextKey"),
                    runtime_debug_fallback.get("persist_context_key"),
                ),
                default_browser_name=cls._pick_first_non_empty_text(
                    runtime_debug_fallback.get("browserName"),
                    runtime_debug_fallback.get("browser_name"),
                    getattr(web_case, "browser_name", None),
                ),
                default_project_id=getattr(web_case, "project_id", None),
                default_module_id=getattr(web_case, "module_id", None),
                user_name=run_record.update_by or run_record.create_by,
                scene_label=f"run-{run_id_int}",
            )
