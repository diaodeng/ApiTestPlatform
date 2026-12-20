from __future__ import annotations

import asyncio
import json
import re
import time
from collections.abc import AsyncIterator, Iterator
from datetime import datetime, timedelta
from typing import Any

import httpx
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from module_admin.dao.ai_provider_dao import AiProviderDao
from module_admin.entity.do.user_do import SysUser
from module_admin.service.ai_prompt_template_service import AiPromptTemplateService
from module_hrm.dao.push_dao import PushDao
from module_hrm.entity.do.push_do import PushTarget
from module_hrm.entity.vo.push_vo import PushModel
from module_hrm.utils.parser import parse_string
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.service.ai.ticket_light_ai_service import TicketLightAiService
from modules.ticket.service.sync.ticket_bitable_parent_service import TicketBitableParentService
from modules.ticket.service.sync.ticket_sync_condition_evaluator import evaluate_ticket_condition
from modules.ticket.util.ticket_assignment_identity_util import read_final_assignment_identity
from modules.ticket.util.ticket_condition_fields_util import ticket_to_condition_fields
from utils.log_util import logger
from utils.message_util import MessageHandler
from utils.ticket_web_link_util import TicketWebLinkUtil


class TicketSyncNotifyService:
    """
    工单同步通知服务，负责人维度催办提醒与群消息推送。
    """

    FEISHU_BASE_URL = "https://open.feishu.cn/open-apis"
    # 飞书 1254607 "Data not ready" 退避重试（秒）：批量建行/更新后位表后端
    # 短暂未就绪属瞬态故障，直接失败会污染同步摘要；重试耗尽后才向上抛错留痕
    DATA_NOT_READY_CODE = 1254607
    DATA_NOT_READY_RETRY_DELAYS_SEC = (2, 5, 10)
    # 飞书 99991663 "Invalid access token"：进程内 token 缓存过期临界（长任务
    # 持有旧 token 翻页时飞书侧已判定失效）。命中时清除对应缓存并重取重放一次；
    # 仅重试一次，避免 token 本身配置错误时无限循环外呼。
    INVALID_TOKEN_CODE = 99991663
    INVALID_TOKEN_MAX_RETRY = 1
    _tenant_token_cache: dict[str, dict[str, Any]] = {}
    # 邮箱→飞书用户短 TTL 缓存：群推送一次发送内会先后解析规则目标与四角色，
    # 人员重叠时避免重复外呼飞书；TTL 过期后自然刷新（人员邮箱变更最多延迟 5 分钟生效）。
    _email_feishu_user_cache: dict[str, tuple[datetime, dict[str, Any] | None]] = {}
    _email_feishu_user_cache_ttl_seconds = 300
    _email_pattern = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

    DEFAULT_PERSON_TEMPLATE = (
        "【工单催办提醒】\n"
        # "负责人：${person_name}\n"
        "阈值：${threshold_minutes} 分钟\n"
        "超时条数：${overdue_count}\n"
        "统计时间：${now_time}\n\n"
        "${rows_markdown}"
    )
    DEFAULT_PERSON_ROWS_MARKDOWN_TEMPLATE = "${index}. [${created_at}] 工单号：${detail_link}"
    DEFAULT_GROUP_TEMPLATE = (
        "【工单同步通知】\n"
        "工单：${ticket_no}\n"
        "标题：${ticket_title}\n"
        "项目：${project_name}\n"
        "模块：${module_name}\n"
        "状态：${ticket_status}\n"
        "当前处理人：${assignee_name}\n"
        "来源：${sync_source_system}\n"
        "修订：${sync_revision}\n"
        "链接：${ticket_url}\n"
        "说明：${description}"
    )
    DEFAULT_AI_RESULT_REPLY_TEMPLATE = (
        "【AI 分析${ai_status_label}】\n"
        "工单：${ticket_no}\n"
        "标题：${ticket_title}\n"
        "结论：${analysis_summary}\n"
        "根因：${root_cause}\n"
        "修复建议：${fix_suggestion}\n"
        "置信度：${confidence}\n"
        "详情：${ticket_url}"
    )
    DEFAULT_AI_RESULT_REPLY_FAILED_TEMPLATE = (
        "【AI 分析${ai_status_label}】\n"
        "工单：${ticket_no}\n"
        "标题：${ticket_title}\n"
        "失败原因：${ai_error_message}\n"
        "详情：${ticket_url}"
    )
    DEFAULT_SUMMARY_TEMPLATE = (
        "【工单汇总统计】\n"
        "统计范围：${start_time} ~ ${end_time}\n"
        "统计字段：${time_field}\n"
        "工单总数：${total_count}\n\n"
        "状态统计：\n${status_summary}\n\n"
        "分类统计：\n${category_summary}\n\n"
        "优先级统计：\n${priority_summary}\n\n"
        "AI解读：\n${ai_summary}\n\n"
        "生成时间：${now_time}"
    )
    SEND_MODE_PUSH_CONFIG = "push_config"
    SEND_MODE_FEISHU_APP = "feishu_app"
    SEND_MODE_HYBRID = "hybrid"
    PERSON_DATA_SOURCE_BITABLE = "bitable"
    PERSON_DATA_SOURCE_LOCAL = "local"
    SUMMARY_DATA_SOURCE_BITABLE = "bitable"
    SUMMARY_DATA_SOURCE_LOCAL = "local"

    @classmethod
    def _safe_int(cls, value: Any) -> int | None:
        """
        安全转换整数。

        :param value: 原始值。
        :return: 整数或 None。
        """
        try:
            if value in (None, ""):
                return None
            return int(value)
        except Exception:
            return None

    @classmethod
    def _normalize_push_ids(cls, value: Any) -> list[int]:
        """
        归一化推送配置ID数组。

        :param value: 原始值，可为列表或逗号分隔字符串。
        :return: 去重后的推送ID列表。
        """
        if isinstance(value, str):
            source_list = [item.strip() for item in value.split(",")]
        elif isinstance(value, list):
            source_list = value
        else:
            source_list = []
        result: list[int] = []
        for item in source_list:
            parsed = cls._safe_int(item)
            if parsed and parsed not in result:
                result.append(parsed)
        return result

    @classmethod
    def _normalize_email(cls, value: Any) -> str:
        """
        归一化邮箱文本。

        :param value: 原始邮箱值。
        :return: 小写邮箱字符串。
        """
        return str(value or "").strip().lower()

    @classmethod
    def _is_valid_email(cls, value: Any) -> bool:
        """
        判断文本是否是合法邮箱格式。

        :param value: 原始文本。
        :return: 是否满足邮箱格式。
        """
        normalized = cls._normalize_email(value)
        if not normalized:
            return False
        return bool(cls._email_pattern.match(normalized))

    @classmethod
    def _mask_email_for_log(cls, value: Any) -> str:
        """
        脱敏邮箱用于排查日志，避免直接输出完整邮箱。
        :param value: 原始邮箱值。
        :return: 脱敏后的邮箱文本。
        """
        normalized = cls._normalize_email(value)
        if "@" not in normalized:
            return normalized
        local_part, domain = normalized.split("@", 1)
        masked_local = f"{local_part[:2]}***{local_part[-1:]}" if len(local_part) > 2 else f"{local_part[:1]}*"
        if "." in domain:
            domain_name, suffix = domain.rsplit(".", 1)
            masked_domain = f"{domain_name[:1]}***.{suffix}"
        else:
            masked_domain = f"{domain[:1]}***"
        return f"{masked_local}@{masked_domain}"

    @classmethod
    def _normalize_send_mode(cls, value: Any) -> str:
        """
        归一化通知发送模式。

        :param value: 原始发送模式文本。
        :return: 归一化后的发送模式。
        """
        mode = str(value or "").strip().lower()
        if mode in {cls.SEND_MODE_PUSH_CONFIG, cls.SEND_MODE_FEISHU_APP, cls.SEND_MODE_HYBRID}:
            return mode
        return cls.SEND_MODE_PUSH_CONFIG

    @classmethod
    def _normalize_chat_ids(cls, value: Any) -> list[str]:
        """
        归一化群 chat_id 列表。

        :param value: 原始 chat_id 列表或逗号分隔文本。
        :return: 去重后的 chat_id 列表。
        """
        if isinstance(value, str):
            source_list = [item.strip() for item in value.split(",")]
        elif isinstance(value, list):
            source_list = value
        else:
            source_list = []
        result: list[str] = []
        for item in source_list:
            chat_id = str(item or "").strip()
            if chat_id and chat_id not in result:
                result.append(chat_id)
        return result

    # receive_id_type → 合法 ID 前缀映射：飞书群 chat_id 以 oc_ 开头、
    # 用户 open_id 以 ou_ 开头、union_id 以 on_ 开头；email 类型要求包含 @。
    _RECEIVE_ID_PREFIX_RULES: dict[str, tuple[str, ...]] = {
        "chat_id": ("oc_",),
        "open_id": ("ou_",),
        "union_id": ("on_",),
    }

    @classmethod
    def _filter_valid_receive_ids(cls, receive_id_type: str, receive_ids: list[Any]) -> list[str]:
        """
        归一化并校验 receive_id 列表，过滤掉明显无效的值。

        实现过程：
        1. 逐项转字符串去空白、去重（语义与 _normalize_chat_ids 一致）；
        2. 按 receive_id_type 校验格式：chat_id/open_id/union_id 校验飞书官方
           前缀，email 要求包含 @；未知类型不校验（避免误拦未来新类型）；
        3. 无效值记 warning 并剔除，不外呼飞书（历史案例：配置/上游解析失败
           产生 receive_id="0"，直接发送被飞书 230001 拒绝且难以定位来源）。

        :param receive_id_type: 接收ID类型（chat_id/open_id/union_id/email）。
        :param receive_ids: 原始接收ID列表（元素可为任意类型）。
        :return: 归一化且通过格式校验的接收ID列表。
        """
        prefix_rules = cls._RECEIVE_ID_PREFIX_RULES.get(str(receive_id_type or "").strip())
        result: list[str] = []
        for item in receive_ids or []:
            receive_id = str(item or "").strip()
            if not receive_id or receive_id in result:
                continue
            if prefix_rules is not None and not receive_id.startswith(prefix_rules):
                logger.warning(
                    f"飞书消息发送跳过无效receive_id: receive_id_type={receive_id_type}, "
                    f"receive_id={receive_id}, 期望前缀={'/'.join(prefix_rules)}"
                )
                continue
            if str(receive_id_type or "").strip() == "email" and "@" not in receive_id:
                logger.warning(
                    f"飞书消息发送跳过无效email: receive_id_type=email, receive_id={receive_id}"
                )
                continue
            result.append(receive_id)
        return result

    @classmethod
    def _normalize_priority(cls, value: Any) -> str:
        """
        归一化优先级文本。

        :param value: 原始优先级。
        :return: 规范化优先级（P1/P2/P3/P4）。
        """
        raw_text = str(value or "").strip()
        text = raw_text.upper().replace(" ", "")
        if not text:
            return ""
        if not text.startswith("P") and text.isdigit():
            text = f"P{text}"
        if text in {"P0", "P1", "P2", "P3", "P4"}:
            return text
        priority_match = re.search(r"P\s*([0-4])", raw_text, flags=re.IGNORECASE)
        if priority_match:
            return f"P{priority_match.group(1)}"
        number_match = re.search(r"([0-4])", raw_text)
        if number_match:
            return f"P{number_match.group(1)}"
        normalized_text = text.replace("-", "").replace("_", "").replace("/", "").replace("：", "").replace(":", "")
        if normalized_text in {"CRITICAL", "URGENT", "SEV1", "S1", "LEVELA"}:
            return "P1"
        if normalized_text in {"HIGH", "SEV2", "S2", "LEVELB"}:
            return "P2"
        if normalized_text in {"MEDIUM", "NORMAL", "SEV3", "S3", "LEVELC"}:
            return "P3"
        if normalized_text in {"LOW", "SEV4", "S4", "LEVELD"}:
            return "P4"
        if any(keyword in raw_text for keyword in ["紧急", "特急", "最高"]):
            return "P1"
        if any(keyword in raw_text for keyword in ["高优", "高"]):
            return "P2"
        if any(keyword in raw_text for keyword in ["中优", "中", "一般", "普通"]):
            return "P3"
        if any(keyword in raw_text for keyword in ["低优", "低"]):
            return "P4"
        return text

    @classmethod
    def _resolve_priority_from_ticket(cls, ticket: Ticket) -> str:
        """
        解析工单优先级（优先取 customer_priority，再取 internal_priority）。

        :param ticket: 工单对象。
        :return: 优先级文本。
        """
        customer_priority = cls._normalize_priority(getattr(ticket, "customer_priority", None))
        if customer_priority:
            return customer_priority
        return cls._normalize_priority(getattr(ticket, "internal_priority", None))

    @classmethod
    def _resolve_feishu_auth(cls, config: dict[str, Any]) -> tuple[str, str]:
        """
        解析飞书应用凭证。

        :param config: 通知配置。
        :return: (app_id, app_secret)。
        """
        app_id = (
            str(config.get("appId") or "").strip()
            or str(config.get("feishuAppId") or "").strip()
            or str(config.get("authAppId") or "").strip()
        )
        app_secret = (
            str(config.get("appSecret") or "").strip()
            or str(config.get("feishuAppSecret") or "").strip()
            or str(config.get("authAppSecret") or "").strip()
        )
        return app_id, app_secret

    @classmethod
    def resolve_feishu_auth(cls, config: dict[str, Any]) -> tuple[str, str]:
        """
        公开解析飞书应用凭证，供拆分后的子服务复用。

        :param config: 通知或多维表格配置。
        :return: (app_id, app_secret)。
        """
        return cls._resolve_feishu_auth(config)

    @classmethod
    def get_tenant_access_token(cls, app_id: str, app_secret: str) -> str:
        """
        公开获取飞书租户访问令牌（内存缓存共享），供子服务调用未封装的飞书接口。

        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :return: tenant_access_token。
        """
        return cls._get_tenant_access_token(app_id, app_secret)

    @classmethod
    def upload_bitable_attachment(
        cls,
        *,
        app_id: str,
        app_secret: str,
        app_token: str,
        file_bytes: bytes,
        filename: str,
        content_type: str = "application/octet-stream",
    ) -> str:
        """
        上传附件到飞书多维表格并返回 file_token（drive/v1/medias/upload_all）。

        实现过程：先校验凭证与文件大小（非空且不超过 20 MiB），再获取租户令牌，
        用多维表格信息接口把兼容 appToken 解析为规范 app_token；multipart 表单携带
        file_name/parent_type=bitable_file/parent_node=规范 app_token/size 与文件二进制。
        成功响应 data.file_token 用于现有 v1 records 附件列，不使用 IM 文件键。

        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :param app_token: 多维表格 app_token（作为附件父节点）。
        :param file_bytes: 文件二进制内容。
        :param filename: 上传文件名。
        :param content_type: 文件 MIME 类型。
        :return: 飞书 file_token。
        :raises RuntimeError: 凭证缺失、文件为空/超限、接口失败或响应缺少 file_token。
        """
        normalized_app_id = str(app_id or "").strip()
        normalized_secret = str(app_secret or "").strip()
        normalized_app_token = str(app_token or "").strip()
        if not normalized_app_id or not normalized_secret:
            raise RuntimeError("飞书应用 appId/appSecret 未配置，无法上传多维表格附件")
        if not normalized_app_token:
            raise RuntimeError("多维表格 appToken 未配置，无法上传附件")
        if not file_bytes:
            raise RuntimeError("附件内容为空，已跳过上传")
        # 在获取令牌前拒绝超限文件，校验失败不产生任何外部请求。
        max_attachment_bytes = 20 * 1024 * 1024
        if len(file_bytes) > max_attachment_bytes:
            raise RuntimeError(
                f"附件大小超出限制：{len(file_bytes)} 字节，单次上传上限为 "
                f"{max_attachment_bytes} 字节（20 MiB）"
            )
        token = cls._get_tenant_access_token(normalized_app_id, normalized_secret)
        parent_node = TicketBitableParentService.resolve_parent_node(
            normalized_app_token, token, cls.FEISHU_BASE_URL
        )
        if parent_node != normalized_app_token:
            logger.info("多维表格附件上传使用接口返回的规范父节点，记录读写仍沿用配置标识")
        url = f"{cls.FEISHU_BASE_URL}/drive/v1/medias/upload_all"
        headers = {"Authorization": f"Bearer {token}"}
        try:
            response = httpx.post(
                url,
                headers=headers,
                data={
                    "file_name": str(filename or "attachment"),
                    "parent_type": "bitable_file",
                    "parent_node": parent_node,
                    "size": str(len(file_bytes)),
                },
                files={"file": (str(filename or "attachment"), file_bytes, content_type or "application/octet-stream")},
                timeout=httpx.Timeout(60.0, connect=10.0),
            )
        except Exception as exc:
            raise RuntimeError(f"多维表格附件上传请求异常: {exc}") from exc
        if response.status_code != 200:
            raise RuntimeError(
                f"多维表格附件上传失败: http={response.status_code}, body={response.text[:300]}"
            )
        try:
            data = response.json()
        except Exception as exc:
            raise RuntimeError(f"多维表格附件上传响应解析失败: {response.text[:300]}") from exc
        if int(data.get("code") or 0) != 0:
            raise RuntimeError(
                f"多维表格附件上传失败: code={data.get('code')}, msg={data.get('msg')}"
            )
        file_token = str((data.get("data") or {}).get("file_token") or "").strip()
        if not file_token:
            raise RuntimeError(f"多维表格附件上传响应缺少 file_token: {data}")
        return file_token

    @classmethod
    def _request_feishu_json(
        cls,
        *,
        method: str,
        url: str,
        tenant_access_token: str | None = None,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout_sec: int = 30,
    ) -> dict[str, Any]:
        """
        调用飞书开放平台接口并返回 JSON。

        :param method: HTTP 方法。
        :param url: 完整请求地址。
        :param tenant_access_token: 飞书租户访问令牌，可为空。
        :param params: URL 查询参数。
        :param json_body: JSON 请求体。
        :param timeout_sec: 超时时间（秒）。
        :return: 响应 JSON 字典。
        """
        # 1254607 "Data not ready" 退避重试：语义与异步版一致
        attempt = 0
        invalid_token_retried = False
        while True:
            try:
                return cls._request_feishu_json_once(
                    method=method,
                    url=url,
                    tenant_access_token=tenant_access_token,
                    params=params,
                    json_body=json_body,
                    timeout_sec=timeout_sec,
                )
            except RuntimeError as exc:
                # 99991663 token 失效：清除缓存后重取重放一次（仅一次，防止
                # token 本身配置错误时无限循环外呼）
                if cls._is_invalid_token_error(exc) and not invalid_token_retried:
                    invalid_token_retried = True
                    cls._invalidate_cached_tenant_token(tenant_access_token)
                    logger.warning(f"飞书租户令牌失效，已清除缓存并重取重放: url={url}")
                    continue
                if not cls._is_data_not_ready_error(exc) or attempt >= len(cls.DATA_NOT_READY_RETRY_DELAYS_SEC):
                    raise
                delay = cls.DATA_NOT_READY_RETRY_DELAYS_SEC[attempt]
                attempt += 1
                logger.warning(
                    f"飞书数据未就绪退避重试({attempt}/{len(cls.DATA_NOT_READY_RETRY_DELAYS_SEC)}): "
                    f"delay={delay}s, url={url}, error={exc}"
                )
                time.sleep(delay)

    @classmethod
    def _request_feishu_json_once(
        cls,
        *,
        method: str,
        url: str,
        tenant_access_token: str | None = None,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout_sec: int = 30,
    ) -> dict[str, Any]:
        """单次调用飞书开放平台接口并返回 JSON（原 _request_feishu_json 实现，供重试包装）。"""
        try:
            headers = {"Content-Type": "application/json; charset=utf-8"}
            if tenant_access_token:
                headers["Authorization"] = f"Bearer {tenant_access_token}"
            response = httpx.request(
                method=method.upper(),
                url=url,
                params=params,
                json=json_body,
                headers=headers,
                timeout=httpx.Timeout(10.0, read=timeout_sec),
            )
            if response.status_code != 200:
                logger.error(
                    "Request failed with status code: "
                    f"{response.status_code}, {url} - {json.dumps(response.json(), ensure_ascii=False)}"
                )
                # 1254607 走 HTTP 400 时错误码只存在于响应体（raise_for_status 的
                # 异常文本不含 body），这里显式带上错误码供重试包装识别
                body_code = cls._extract_feishu_error_code(response)
                if body_code == cls.DATA_NOT_READY_CODE:
                    raise RuntimeError(
                        f"飞书接口调用失败: code={body_code}, {response.json().get('msg') or ''} {url}"
                    )
                if body_code == cls.INVALID_TOKEN_CODE:
                    raise RuntimeError(
                        f"飞书接口调用失败: code={body_code}, Invalid access token {url}"
                    )
                response.raise_for_status()
            data = response.json()
            if int(data.get("code") or 0) != 0:
                raise RuntimeError(f"飞书接口调用失败: {data.get('msg') or data}")
            return data
        except Exception as e:
            raise RuntimeError(f"飞书接口调用失败:{e}  {url}") from e

    @classmethod
    def _is_invalid_token_error(cls, exc: Exception) -> bool:
        """判断异常是否为飞书 99991663 "Invalid access token" 错误。

        覆盖两种形态：HTTP 400 + 响应体 code=99991663（重试前已显式带码重抛）、
        HTTP 200 但业务 code=99991663（msg 即 "Invalid access token..."）。
        """
        return "Invalid access token" in str(exc)

    @classmethod
    def _invalidate_cached_tenant_token(cls, tenant_access_token: str | None) -> None:
        """按 token 值反查并清除进程内租户令牌缓存。

        请求封装层只拿到 token 值、不知道所属 app_id，故遍历缓存按值匹配删除；
        缓存键数量极小（应用数个），遍历开销可忽略。token 为空时不处理。

        :param tenant_access_token: 本次请求使用的失效 token。
        """
        if not tenant_access_token:
            return
        stale_keys = [
            app_id
            for app_id, item in cls._tenant_token_cache.items()
            if isinstance(item, dict) and str(item.get("token") or "") == tenant_access_token
        ]
        for app_id in stale_keys:
            cls._tenant_token_cache.pop(app_id, None)

    @classmethod
    def request_feishu_json(
        cls,
        *,
        method: str,
        url: str,
        tenant_access_token: str | None = None,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout_sec: int = 30,
    ) -> dict[str, Any]:
        """
        公开调用飞书开放平台接口并返回 JSON，供拆分后的子服务复用。

        :param method: HTTP 方法。
        :param url: 完整请求地址。
        :param tenant_access_token: 飞书租户访问令牌，可为空。
        :param params: URL 查询参数。
        :param json_body: JSON 请求体。
        :param timeout_sec: 超时时间（秒）。
        :return: 响应 JSON 字典。
        """
        return cls._request_feishu_json(
            method=method,
            url=url,
            tenant_access_token=tenant_access_token,
            params=params,
            json_body=json_body,
            timeout_sec=timeout_sec,
        )

    @classmethod
    def _get_tenant_access_token(cls, app_id: str, app_secret: str) -> str:
        """
        获取飞书租户访问令牌并做内存缓存。

        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :return: tenant_access_token。
        """
        normalized_app_id = str(app_id or "").strip()
        normalized_secret = str(app_secret or "").strip()
        if not normalized_app_id or not normalized_secret:
            raise ValueError("飞书应用 app_id 或 app_secret 未配置")

        cache_item = cls._tenant_token_cache.get(normalized_app_id)
        now = datetime.now()
        if cache_item and isinstance(cache_item, dict):
            expire_at = cache_item.get("expire_at")
            cached_token = str(cache_item.get("token") or "").strip()
            if isinstance(expire_at, datetime) and expire_at > now and cached_token:
                return cached_token

        url = f"{cls.FEISHU_BASE_URL}/auth/v3/tenant_access_token/internal"
        response_data = cls._request_feishu_json(
            method="POST",
            url=url,
            json_body={
                "app_id": normalized_app_id,
                "app_secret": normalized_secret,
            },
        )
        token = str(response_data.get("tenant_access_token") or "").strip()
        expire = int(response_data.get("expire") or 7200)
        if not token:
            raise RuntimeError("飞书 tenant_access_token 为空")
        cls._tenant_token_cache[normalized_app_id] = {
            "token": token,
            "expire_at": now + timedelta(seconds=max(expire - 120, 60)),
        }
        return token

    @classmethod
    def get_tenant_access_token(cls, app_id: str, app_secret: str) -> str:
        """
        公开获取飞书租户访问令牌，供拆分后的子服务复用。

        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :return: tenant_access_token。
        """
        return cls._get_tenant_access_token(app_id, app_secret)

    @classmethod
    def send_configured_notification(
        cls,
        db: Session,
        *,
        config: dict[str, Any],
        content: str,
        feishu_card: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        按通用渠道配置发送文本或飞书卡片通知。

        :param db: 数据库会话。
        :param config: 包含 sendMode、pushIds、appChatIds、appId、appSecret 的通知配置。
        :param content: 推送配置和飞书文本消息使用的正文。
        :param feishu_card: 可选飞书交互卡片，传入后飞书应用渠道发送卡片。
        :return: 各渠道发送结果摘要。
        """
        send_mode = cls._normalize_send_mode(config.get("sendMode"))
        push_ids = cls._normalize_push_ids(config.get("pushIds"))
        chat_ids = cls._normalize_chat_ids(config.get("appChatIds"))
        app_id, app_secret = cls._resolve_feishu_auth(config)
        enable_push = send_mode in {cls.SEND_MODE_PUSH_CONFIG, cls.SEND_MODE_HYBRID} and bool(push_ids)
        enable_feishu = (
            send_mode in {cls.SEND_MODE_FEISHU_APP, cls.SEND_MODE_HYBRID}
            and bool(chat_ids and app_id and app_secret)
        )
        if not enable_push and not enable_feishu:
            reason = "未配置可用通知渠道"
            logger.info(f"通用通知跳过: send_mode={send_mode}, reason={reason}")
            return {"skipped": True, "skipReason": reason, "sendMode": send_mode}

        push_success_count = cls._send_push_messages(db, push_ids=push_ids, content=content) if enable_push else 0
        if enable_feishu:
            chat_success_count = (
                cls.send_feishu_card_messages(
                    app_id=app_id,
                    app_secret=app_secret,
                    chat_ids=chat_ids,
                    card=feishu_card,
                )
                if isinstance(feishu_card, dict)
                else cls._send_feishu_text_messages(
                    app_id=app_id,
                    app_secret=app_secret,
                    receive_id_type="chat_id",
                    receive_ids=chat_ids,
                    content=content,
                )
            )
        else:
            chat_success_count = 0
        return {
            "skipped": False,
            "sendMode": send_mode,
            "pushCount": len(push_ids),
            "pushSuccessCount": push_success_count,
            "chatCount": len(chat_ids),
            "chatSuccessCount": chat_success_count,
        }

    @classmethod
    def send_feishu_card_messages(
        cls,
        *,
        app_id: str,
        app_secret: str,
        chat_ids: list[str],
        card: dict[str, Any],
    ) -> int:
        """以飞书应用身份向多个群发送交互卡片。"""
        normalized_ids = cls._filter_valid_receive_ids("chat_id", cls._normalize_chat_ids(chat_ids))
        if not normalized_ids:
            return 0
        token = cls._get_tenant_access_token(app_id, app_secret)
        success_count = 0
        for chat_id in normalized_ids:
            try:
                cls._request_feishu_json(
                    method="POST",
                    url=f"{cls.FEISHU_BASE_URL}/im/v1/messages",
                    tenant_access_token=token,
                    params={"receive_id_type": "chat_id"},
                    json_body={
                        "receive_id": chat_id,
                        "msg_type": "interactive",
                        "content": json.dumps(card, ensure_ascii=False),
                    },
                )
                success_count += 1
            except Exception as exc:
                logger.warning(f"飞书应用卡片发送失败: chat_id={chat_id}, error={exc}")
        return success_count

    @classmethod
    def _send_feishu_text_messages(
        cls,
        *,
        app_id: str,
        app_secret: str,
        receive_id_type: str,
        receive_ids: list[str],
        content: str,
        mention_open_ids: list[str] | None = None,
    ) -> int:
        """
        通过飞书应用身份发送文本消息。

        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :param receive_id_type: 接收ID类型（chat_id/email）。
        :param receive_ids: 接收ID列表。
        :param content: 消息正文。
        :param mention_open_ids: 需要在消息中 @ 的 open_id 列表，仅 chat_id 场景生效。
        :return: 发送成功条数。
        """
        return len(
            cls._send_feishu_text_messages_with_details(
                app_id=app_id,
                app_secret=app_secret,
                receive_id_type=receive_id_type,
                receive_ids=receive_ids,
                content=content,
                mention_open_ids=mention_open_ids,
            )
        )

    @classmethod
    def _send_feishu_text_messages_with_details(
        cls,
        *,
        app_id: str,
        app_secret: str,
        receive_id_type: str,
        receive_ids: list[str],
        content: str,
        mention_open_ids: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """
        通过飞书应用身份发送文本消息并返回飞书消息明细。

        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :param receive_id_type: 接收ID类型（chat_id/email）。
        :param receive_ids: 接收ID列表。
        :param content: 消息正文。
        :param mention_open_ids: 需要在消息中 @ 的 open_id 列表，仅 chat_id 场景生效。
        :return: 发送成功的消息明细列表，包含 receiveId/messageId/rootId/threadId。
        """
        normalized_ids = cls._filter_valid_receive_ids(receive_id_type, receive_ids)
        if not normalized_ids:
            return []
        mention_text = ""
        message_text = str(content or "").strip()
        if receive_id_type == "chat_id" and isinstance(mention_open_ids, list) and "<at user_id=" not in message_text:
            mention_text = cls._build_feishu_at_tags(mention_open_ids)
        if mention_text:
            message_text = f"{mention_text}\n{message_text}" if message_text else mention_text
        token = cls._get_tenant_access_token(app_id, app_secret)
        sent_messages: list[dict[str, Any]] = []
        for receive_id in normalized_ids:
            try:
                url = f"{cls.FEISHU_BASE_URL}/im/v1/messages"
                response_data = cls._request_feishu_json(
                    method="POST",
                    url=url,
                    tenant_access_token=token,
                    params={"receive_id_type": receive_id_type},
                    json_body={
                        "receive_id": receive_id,
                        "msg_type": "text",
                        "content": json.dumps({"text": message_text}, ensure_ascii=False),
                    },
                )
                message_data = response_data.get("data") if isinstance(response_data.get("data"), dict) else {}
                message_id = str(message_data.get("message_id") or message_data.get("messageId") or "").strip()
                if not message_id:
                    # 发送成功但响应缺失 message_id 属于异常：消息无法回帖定位，不计入成功数，
                    # 避免上层把"发送成功但无锚点"误判为完整成功（历史 refs=null 问题的防御层）。
                    logger.error(
                        f"飞书应用消息发送成功但响应缺失 message_id，不计入成功: "
                        f"receive_id_type={receive_id_type}, receive_id={receive_id}, "
                        f"response={json.dumps(response_data, ensure_ascii=False)[:500]}"
                    )
                    continue
                sent_messages.append(
                    {
                        "receiveId": receive_id,
                        "receiveIdType": receive_id_type,
                        "messageId": message_id,
                        "rootId": str(message_data.get("root_id") or message_data.get("rootId") or message_id).strip(),
                        "threadId": str(message_data.get("thread_id") or message_data.get("threadId") or "").strip(),
                        "chatId": str(message_data.get("chat_id") or message_data.get("chatId") or "").strip(),
                    }
                )
            except Exception as exc:
                logger.warning(
                    f"飞书应用消息发送失败: receive_id_type={receive_id_type}, receive_id={receive_id}, error={exc}"
                )
        return sent_messages

    @classmethod
    def send_feishu_thread_reply(
        cls,
        *,
        app_id: str,
        app_secret: str,
        message_id: str,
        content: str,
        reply_in_thread: bool = True,
        card: dict[str, Any] | None = None,
        post_rows: list[list[dict[str, Any]]] | None = None,
    ) -> dict[str, Any]:
        """
        通过飞书应用身份回复指定消息或话题。

        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :param message_id: 根消息、父消息或话题内消息 ID。
        :param content: 回帖正文；card 或 post_rows 传入时该参数不再参与发送。
        :param reply_in_thread: 是否按话题内回复发送。
        :param card: 可选飞书交互卡片，传入后按 msg_type=interactive 发送卡片回帖；不传保持纯文本回帖。
        :param post_rows: 可选 post 富文本元素行（每行为元素列表，元素如
            {"tag":"text","text":...} / {"tag":"at","user_id":...} / {"tag":"img","image_key":...}），
            传入后按 msg_type=post 发送图文混排回帖，优先级低于 card。
        :return: 飞书响应中的消息明细。
        """
        normalized_message_id = str(message_id or "").strip()
        message_text = str(content or "").strip()
        if not normalized_message_id:
            raise ValueError("飞书回复 message_id 不能为空")
        use_card = isinstance(card, dict) and bool(card)
        use_post = isinstance(post_rows, list) and bool(post_rows) and not use_card
        if not use_card and not use_post and not message_text:
            raise ValueError("飞书回复内容不能为空")
        token = cls._get_tenant_access_token(app_id, app_secret)
        url = f"{cls.FEISHU_BASE_URL}/im/v1/messages/{normalized_message_id}/reply"
        if use_card:
            # 卡片回帖：飞书要求 interactive 消息的 content 是序列化后的卡片 JSON 文本。
            reply_content = json.dumps(card, ensure_ascii=False)
            reply_msg_type = "interactive"
        elif use_post:
            # post 富文本回帖：content 为序列化的 post 结构（zh_cn 内容行），文本与图片可混排。
            reply_content = json.dumps({"post": {"zh_cn": {"content": post_rows}}}, ensure_ascii=False)
            reply_msg_type = "post"
        else:
            reply_content = json.dumps({"text": message_text}, ensure_ascii=False)
            reply_msg_type = "text"
        response_data = cls._request_feishu_json(
            method="POST",
            url=url,
            tenant_access_token=token,
            json_body={
                "msg_type": reply_msg_type,
                "content": reply_content,
                "reply_in_thread": bool(reply_in_thread),
            },
        )
        message_data = response_data.get("data") if isinstance(response_data.get("data"), dict) else {}
        return {
            "messageId": str(message_data.get("message_id") or message_data.get("messageId") or "").strip(),
            "rootId": str(message_data.get("root_id") or message_data.get("rootId") or "").strip(),
            "threadId": str(message_data.get("thread_id") or message_data.get("threadId") or "").strip(),
            "chatId": str(message_data.get("chat_id") or message_data.get("chatId") or "").strip(),
        }

    @classmethod
    def send_feishu_file_reply(
        cls,
        *,
        app_id: str,
        app_secret: str,
        message_id: str,
        file_key: str,
        reply_in_thread: bool = True,
    ) -> dict[str, Any]:
        """通过飞书应用身份以 file 消息回复指定消息或话题。

        场景：工单评论本地上传文件回帖——post 富文本不支持 file 元素（发送契约
        仅 text/a/at/img/media/emotion，dev 群实测含 file 元素回帖报错 230001），
        文件须以独立 msg_type=file 消息承载，与正文 post 回帖拆分发送。

        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :param message_id: 根消息、父消息或话题内消息 ID。
        :param file_key: 飞书文件内容键（im/v1/files 上传返回的 file_v3_...）。
        :param reply_in_thread: 是否按话题内回复发送。
        :return: 飞书响应中的消息明细。
        :raises ValueError: message_id 或 file_key 为空。
        :raises RuntimeError: 飞书接口失败。
        """
        normalized_message_id = str(message_id or "").strip()
        normalized_file_key = str(file_key or "").strip()
        if not normalized_message_id:
            raise ValueError("飞书回复 message_id 不能为空")
        if not normalized_file_key:
            raise ValueError("飞书文件 file_key 不能为空")
        token = cls._get_tenant_access_token(app_id, app_secret)
        url = f"{cls.FEISHU_BASE_URL}/im/v1/messages/{normalized_message_id}/reply"
        response_data = cls._request_feishu_json(
            method="POST",
            url=url,
            tenant_access_token=token,
            json_body={
                "msg_type": "file",
                "content": json.dumps({"file_key": normalized_file_key}, ensure_ascii=False),
                "reply_in_thread": bool(reply_in_thread),
            },
        )
        message_data = response_data.get("data") if isinstance(response_data.get("data"), dict) else {}
        return {
            "messageId": str(message_data.get("message_id") or message_data.get("messageId") or "").strip(),
            "rootId": str(message_data.get("root_id") or message_data.get("rootId") or "").strip(),
            "threadId": str(message_data.get("thread_id") or message_data.get("threadId") or "").strip(),
            "chatId": str(message_data.get("chat_id") or message_data.get("chatId") or "").strip(),
        }

    @classmethod
    async def send_feishu_file_reply_async(
        cls,
        *,
        app_id: str,
        app_secret: str,
        message_id: str,
        file_key: str,
        reply_in_thread: bool = True,
    ) -> dict[str, Any]:
        """通过飞书应用身份以 file 消息回复指定消息或话题（异步主方法，语义与同步版逐行对齐）。

        场景：飞书统计指令链路在事件派发协程内回发统计结果文件——异步事件循环内
        不得使用同步 httpx（铁律），故提供与同步版同语义的异步实现。

        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :param message_id: 根消息、父消息或话题内消息 ID。
        :param file_key: 飞书文件内容键（im/v1/files 上传返回的 file_v3_...）。
        :param reply_in_thread: 是否按话题内回复发送。
        :return: 飞书响应中的消息明细。
        :raises ValueError: message_id 或 file_key 为空。
        :raises RuntimeError: 飞书接口失败。
        """
        normalized_message_id = str(message_id or "").strip()
        normalized_file_key = str(file_key or "").strip()
        if not normalized_message_id:
            raise ValueError("飞书回复 message_id 不能为空")
        if not normalized_file_key:
            raise ValueError("飞书文件 file_key 不能为空")
        token = await cls._get_tenant_access_token_async(app_id, app_secret)
        url = f"{cls.FEISHU_BASE_URL}/im/v1/messages/{normalized_message_id}/reply"
        response_data = await cls._request_feishu_json_async(
            method="POST",
            url=url,
            tenant_access_token=token,
            json_body={
                "msg_type": "file",
                "content": json.dumps({"file_key": normalized_file_key}, ensure_ascii=False),
                "reply_in_thread": bool(reply_in_thread),
            },
        )
        message_data = response_data.get("data") if isinstance(response_data.get("data"), dict) else {}
        return {
            "messageId": str(message_data.get("message_id") or message_data.get("messageId") or "").strip(),
            "rootId": str(message_data.get("root_id") or message_data.get("rootId") or "").strip(),
            "threadId": str(message_data.get("thread_id") or message_data.get("threadId") or "").strip(),
            "chatId": str(message_data.get("chat_id") or message_data.get("chatId") or "").strip(),
        }

    @classmethod
    def _join_list_fields(cls, value: Any, *, max_items: int = 5) -> str:
        """
        把 AI 结果中的列表字段转为可读行文本（超出条数截断）。
        :param value: 列表或字符串
        :param max_items: 最多展示条数
        :return: 拼接文本；空返回空字符串
        """
        if isinstance(value, str):
            return value.strip()
        if not isinstance(value, list):
            return ""
        items = [str(item).strip() for item in value if str(item or "").strip()]
        if not items:
            return ""
        if len(items) > max_items:
            items = items[:max_items] + [f"...等共 {len(value)} 条"]
        return "\n".join(f"- {item}" for item in items)

    @classmethod
    def build_ai_result_reply_content(
        cls,
        *,
        ticket: Ticket,
        follow_up_config: dict[str, Any] | None,
        ai_task_status: str,
        ai_result_payload: dict[str, Any] | None = None,
        ai_error_message: str = "",
    ) -> str:
        """
        构造 AI 分析结果话题回帖内容。
        工单基础变量复用群推送变量体系，AI 变量来自分析结果载荷；
        失败终态使用失败默认模板（除非用户模板可用）。
        :param ticket: 工单对象
        :param follow_up_config: aiResultFollowUp 配置
        :param ai_task_status: AI任务终态状态
        :param ai_result_payload: AI分析结果载荷
        :param ai_error_message: AI失败原因
        :return: 渲染后的回帖文本
        """
        config = follow_up_config if isinstance(follow_up_config, dict) else {}
        status = str(ai_task_status or "").strip().lower()
        payload = ai_result_payload if isinstance(ai_result_payload, dict) else {}
        is_failed = status != "success"
        variables = {
            "ticket_no": str(getattr(ticket, "ticket_no", "") or "-"),
            "ticket_title": str(getattr(ticket, "title", "") or "-"),
            # 外部链接保持原语义（ticket_url 不做平台链接替换）；平台详情页为独立变量
            # platformTicketUrl（WEB_BASE_URL 未配置时为空串），两个变量各自独立引用。
            "ticket_url": str(getattr(ticket, "ticket_url", "") or "-"),
            "ticketUrl": str(getattr(ticket, "ticket_url", "") or "-"),
            "platform_ticket_url": TicketWebLinkUtil.build_ticket_detail_url(
                getattr(ticket, "ticket_id", None)
            ),
            "platformTicketUrl": TicketWebLinkUtil.build_ticket_detail_url(
                getattr(ticket, "ticket_id", None)
            ),
            "module_name": str(getattr(ticket, "module_name", "") or "-"),
            "merchant_name": str(getattr(ticket, "merchant_name", "") or "-"),
            "ai_status_label": "失败" if is_failed else "成功",
            "analysis_summary": str(payload.get("analysis_summary") or "").strip(),
            "root_cause": str(payload.get("root_cause") or "").strip(),
            "fix_suggestion": str(payload.get("fix_suggestion") or "").strip(),
            "confidence": payload.get("confidence") if payload.get("confidence") is not None else "-",
            "related_files": cls._join_list_fields(payload.get("related_files")),
            "evidence": cls._join_list_fields(payload.get("evidence")),
            "risk_items": cls._join_list_fields(payload.get("risk_items")),
            "next_steps": cls._join_list_fields(payload.get("next_steps")),
            "ai_error_message": str(ai_error_message or payload.get("error_message") or "").strip() or "-",
        }
        default_template = (
            cls.DEFAULT_AI_RESULT_REPLY_FAILED_TEMPLATE
            if is_failed
            else cls.DEFAULT_AI_RESULT_REPLY_TEMPLATE
        )
        return cls._render_template(config.get("template"), variables, default_template)

    @classmethod
    def update_bitable_record_fields(
        cls,
        *,
        config: dict[str, Any],
        record_id: str,
        fields: dict[str, Any],
    ) -> dict[str, Any]:
        """
        更新飞书多维表格指定记录字段。

        :param config: 多维表格配置，包含 appId/appSecret/appToken/tableId。
        :param record_id: 飞书多维表格记录 ID。
        :param fields: 待更新字段字典。
        :return: 飞书接口响应数据。
        """
        app_id, app_secret = cls._resolve_feishu_auth(config)
        app_token = str(config.get("appToken") or "").strip()
        table_id = str(config.get("tableId") or "").strip()
        normalized_record_id = str(record_id or "").strip()
        if not app_id or not app_secret:
            raise ValueError("飞书应用 appId/appSecret 未配置")
        if not app_token or not table_id:
            raise ValueError("多维表格 appToken/tableId 未配置")
        if not normalized_record_id:
            raise ValueError("多维表格 record_id 不能为空")
        if not isinstance(fields, dict) or not fields:
            raise ValueError("多维表格更新字段不能为空")
        token = cls._get_tenant_access_token(app_id, app_secret)
        url = (
            f"{cls.FEISHU_BASE_URL}/bitable/v1/apps/{app_token}/tables/"
            f"{table_id}/records/{normalized_record_id}"
        )
        return cls._request_feishu_json(
            method="PUT",
            url=url,
            tenant_access_token=token,
            json_body={"fields": fields},
        )

    @classmethod
    def create_bitable_record(
        cls,
        *,
        config: dict[str, Any],
        fields: dict[str, Any],
    ) -> dict[str, Any]:
        """
        新增飞书多维表格记录（SN 回写"查不到记录时新建"使用）。

        :param config: 多维表格配置，包含 appId/appSecret/appToken/tableId。
        :param fields: 新记录字段字典。
        :return: 飞书接口响应数据（data.record.record_id 为新记录 ID）。
        """
        app_id, app_secret = cls._resolve_feishu_auth(config)
        app_token = str(config.get("appToken") or "").strip()
        table_id = str(config.get("tableId") or "").strip()
        if not app_id or not app_secret:
            raise ValueError("飞书应用 appId/appSecret 未配置")
        if not app_token or not table_id:
            raise ValueError("多维表格 appToken/tableId 未配置")
        if not isinstance(fields, dict) or not fields:
            raise ValueError("多维表格新增字段不能为空")
        token = cls._get_tenant_access_token(app_id, app_secret)
        url = (
            f"{cls.FEISHU_BASE_URL}/bitable/v1/apps/{app_token}/tables/"
            f"{table_id}/records"
        )
        return cls._request_feishu_json(
            method="POST",
            url=url,
            tenant_access_token=token,
            json_body={"fields": fields},
        )

    @classmethod
    async def create_bitable_record_async(
        cls,
        *,
        config: dict[str, Any],
        fields: dict[str, Any],
    ) -> dict[str, Any]:
        """新增飞书多维表格记录（异步主方法，校验与 URL 语义与同步版一致）。"""
        app_id, app_secret = cls._resolve_feishu_auth(config)
        app_token = str(config.get("appToken") or "").strip()
        table_id = str(config.get("tableId") or "").strip()
        if not app_id or not app_secret:
            raise ValueError("飞书应用 appId/appSecret 未配置")
        if not app_token or not table_id:
            raise ValueError("多维表格 appToken/tableId 未配置")
        if not isinstance(fields, dict) or not fields:
            raise ValueError("多维表格新增字段不能为空")
        token = await cls._get_tenant_access_token_async(app_id, app_secret)
        url = (
            f"{cls.FEISHU_BASE_URL}/bitable/v1/apps/{app_token}/tables/"
            f"{table_id}/records"
        )
        return await cls._request_feishu_json_async(
            method="POST",
            url=url,
            tenant_access_token=token,
            json_body={"fields": fields},
        )

    @classmethod
    def get_bitable_record_fields(
        cls,
        *,
        config: dict[str, Any],
        record_id: str,
    ) -> dict[str, Any]:
        """
        查询飞书多维表格指定记录字段。

        :param config: 多维表格配置，包含 appId/appSecret/appToken/tableId。
        :param record_id: 飞书多维表格记录 ID。
        :return: 记录字段字典。
        """
        app_id, app_secret = cls._resolve_feishu_auth(config)
        app_token = str(config.get("appToken") or "").strip()
        table_id = str(config.get("tableId") or "").strip()
        normalized_record_id = str(record_id or "").strip()
        if not app_id or not app_secret:
            raise ValueError("飞书应用 appId/appSecret 未配置")
        if not app_token or not table_id:
            raise ValueError("多维表格 appToken/tableId 未配置")
        if not normalized_record_id:
            raise ValueError("多维表格 record_id 不能为空")
        token = cls._get_tenant_access_token(app_id, app_secret)
        url = (
            f"{cls.FEISHU_BASE_URL}/bitable/v1/apps/{app_token}/tables/"
            f"{table_id}/records/{normalized_record_id}"
        )
        response_data = cls._request_feishu_json(
            method="GET",
            url=url,
            tenant_access_token=token,
            params={"with_shared_url": "true"},
        )
        data = response_data.get("data") if isinstance(response_data.get("data"), dict) else {}
        record = data.get("record") if isinstance(data.get("record"), dict) else data
        fields = record.get("fields") if isinstance(record.get("fields"), dict) else {}
        return fields

    @classmethod
    def _resolve_group_route_targets(
        cls,
        *,
        group_config: dict[str, Any],
        ticket_priority: str,
        override_push_ids: list[int] | None = None,
        override_chat_ids: list[str] | None = None,
        ticket: Ticket | None = None,
        status_name: str = "",
    ) -> tuple[list[int], list[str], dict[str, Any]]:
        """
        按优先级解析群推送目标（推送配置ID/群chat_id）。

        路由匹配规则（按配置顺序，首条命中即生效）：
        - 路由 condition 非空：对工单字段执行条件表达式求值，命中即选中该路由，
          priorities 不再参与该条路由的匹配（表达式优先）；
        - condition 为空：回退到既有 priorities 白名单匹配（向后兼容存量配置），
          与存量语义一致——priorities 为空的路由仅在工单优先级无法解析时命中；
        - 表达式语法错误按不命中处理并记录告警，避免配置错误阻断推送主链路。

        :param group_config: 群推送配置。
        :param ticket_priority: 当前工单优先级。
        :param override_push_ids: 覆盖 pushIds。
        :param override_chat_ids: 覆盖 chatIds。
        :param ticket: 工单 ORM 实体；配置了 condition 路由时必传，缺失时条件路由按不命中处理。
        :param status_name: 工作流状态显示名，供条件表达式引用 status_name 字段。
        :return: (push_ids, chat_ids, 路由命中信息)。
        """
        base_push_ids = cls._normalize_push_ids(group_config.get("pushIds"))
        base_chat_ids = cls._normalize_chat_ids(group_config.get("appChatIds"))
        if override_push_ids is not None:
            base_push_ids = cls._normalize_push_ids(override_push_ids)
        if override_chat_ids is not None:
            base_chat_ids = cls._normalize_chat_ids(override_chat_ids)

        routes = group_config.get("priorityRoutes") if isinstance(group_config.get("priorityRoutes"), list) else []
        normalized_priority = cls._normalize_priority(ticket_priority)
        route_hit: dict[str, Any] | None = None
        for route in routes:
            if not isinstance(route, dict):
                continue
            route_condition = str(route.get("condition") or "").strip()
            # 条件表达式路由：对工单字段求值，语法错误按不命中处理。
            if route_condition:
                if ticket is None:
                    logger.warning(
                        "群推送条件路由缺少工单对象，按不命中处理: "
                        f"condition={route_condition!r}"
                    )
                    continue
                ticket_fields = ticket_to_condition_fields(ticket, status_name=status_name)
                try:
                    condition_matched = evaluate_ticket_condition(route_condition, ticket_fields)
                except SyntaxError as exc:
                    logger.warning(
                        "群推送条件路由表达式语法错误，按不命中处理: "
                        f"condition={route_condition!r}, error={exc}"
                    )
                    continue
                except Exception as exc:
                    logger.error(
                        f"群推送条件路由表达式求值异常，按不命中处理: condition={route_condition!r}, error={exc}"
                    )
                    continue
                if not condition_matched:
                    continue
                route_push_ids = cls._normalize_push_ids(route.get("pushIds"))
                route_chat_ids = cls._normalize_chat_ids(route.get("chatIds") or route.get("appChatIds"))
                if route_push_ids:
                    base_push_ids = route_push_ids
                if route_chat_ids:
                    base_chat_ids = route_chat_ids
                route_hit = {
                    "matchedBy": "condition",
                    "condition": route_condition,
                    "pushIds": route_push_ids,
                    "chatIds": route_chat_ids,
                }
                break
            # 兼容存量：无 condition 时按优先级白名单匹配。
            priorities = route.get("priorities")
            if isinstance(priorities, str):
                candidate_priorities = [cls._normalize_priority(item) for item in priorities.split(",")]
            elif isinstance(priorities, list):
                candidate_priorities = [cls._normalize_priority(item) for item in priorities]
            else:
                candidate_priorities = []
            candidate_priorities = [item for item in candidate_priorities if item]
            if normalized_priority and normalized_priority not in candidate_priorities:
                continue
            route_push_ids = cls._normalize_push_ids(route.get("pushIds"))
            route_chat_ids = cls._normalize_chat_ids(route.get("chatIds") or route.get("appChatIds"))
            if route_push_ids:
                base_push_ids = route_push_ids
            if route_chat_ids:
                base_chat_ids = route_chat_ids
            route_hit = {
                "matchedBy": "priority" if candidate_priorities else "fallback",
                "priorities": candidate_priorities,
                "pushIds": route_push_ids,
                "chatIds": route_chat_ids,
            }
            break
        return base_push_ids, base_chat_ids, {"matchedPriority": normalized_priority or None, "matchedRoute": route_hit}

    @classmethod
    def _parse_datetime_value(cls, value: Any) -> datetime | None:
        """
        解析多种格式的时间值。

        :param value: 原始时间值。
        :return: datetime，解析失败返回 None。
        """
        if value is None or value == "":
            return None
        if isinstance(value, datetime):
            return value
        if isinstance(value, (int, float)):
            timestamp = float(value)
            if timestamp > 10_000_000_000:
                timestamp = timestamp / 1000.0
            try:
                return datetime.fromtimestamp(timestamp)
            except Exception:
                return None
        text = str(value).strip()
        if not text:
            return None
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
        except Exception:
            pass
        for fmt in (
            "%Y-%m-%d %H:%M:%S",
            "%Y/%m/%d %H:%M:%S",
            "%Y-%m-%d %H:%M",
            "%Y/%m/%d %H:%M",
            "%Y-%m-%d",
            "%Y/%m/%d",
        ):
            try:
                return datetime.strptime(text, fmt)
            except Exception:
                continue
        return None

    @classmethod
    def parse_datetime_value(cls, value: Any) -> datetime | None:
        """
        公开解析多种格式的时间值，供拆分后的子服务复用。

        :param value: 原始时间值。
        :return: datetime，解析失败返回 None。
        """
        return cls._parse_datetime_value(value)

    @classmethod
    def _extract_person_names(cls, value: Any) -> list[str]:
        """
        从多维表格人员字段中提取姓名列表。

        :param value: 字段值，可能是字符串、字典、列表。
        :return: 去重后的姓名列表。
        """
        if value is None:
            return []
        source_list: list[Any]
        if isinstance(value, list):
            source_list = value
        else:
            source_list = [value]

        names: list[str] = []
        for item in source_list:
            if isinstance(item, str):
                name = item.strip()
            elif isinstance(item, dict):
                name = str(item.get("email") or item.get("text") or item.get("value") or "").strip()
            else:
                name = str(item or "").strip()
            if name and name not in names:
                names.append(name)
        return names

    @classmethod
    def _extract_record_time(cls, record: dict[str, Any], time_field: str) -> datetime | None:
        """
        从记录中提取时间字段。

        :param record: 飞书多维表格记录。
        :param time_field: 时间字段名。
        :return: 记录时间。
        """
        fields = record.get("fields") if isinstance(record.get("fields"), dict) else {}
        if time_field:
            field_value = fields.get(time_field)
            if isinstance(field_value, list) and field_value:
                for item in field_value:
                    parsed = cls._parse_datetime_value(item)
                    if parsed:
                        return parsed
            parsed = cls._parse_datetime_value(field_value)
            if parsed:
                return parsed

        for fallback_key in ("created_time", "createdTime", "created_at", "createdAt"):
            parsed = cls._parse_datetime_value(record.get(fallback_key))
            if parsed:
                return parsed
        return None

    @classmethod
    def _resolve_sys_user_by_name(cls, db: Session, person_name: str):
        """
        根据姓名在系统用户中匹配账号。

        :param db: 数据库会话。
        :param person_name: 人员姓名。
        :return: 系统用户对象或 None。
        """
        normalized_name = str(person_name or "").strip()
        if not normalized_name:
            return None
        return (
            db.query(SysUser)
            .filter(
                SysUser.del_flag == "0",
                SysUser.status == "0",
                or_(
                    SysUser.user_name == normalized_name,
                    SysUser.nick_name == normalized_name,
                    SysUser.email == normalized_name,
                ),
            )
            .first()
        )

    @classmethod
    def _resolve_target_user(cls, db: Session, user_id: int | None, email: str | None):
        """
        根据用户ID或邮箱解析系统用户。

        :param db: 数据库会话。
        :param user_id: 用户ID。
        :param email: 用户邮箱。
        :return: 系统用户对象或 None。
        """
        if user_id:
            user = (
                db.query(SysUser)
                .filter(SysUser.user_id == user_id, SysUser.del_flag == "0", SysUser.status == "0")
                .first()
            )
            if user:
                return user
        normalized_email = cls._normalize_email(email)
        if normalized_email:
            return (
                db.query(SysUser)
                .filter(
                    SysUser.email == normalized_email,
                    SysUser.del_flag == "0",
                    SysUser.status == "0",
                )
                .first()
            )
        return None

    @classmethod
    def _extract_email_from_payload(cls, payload: Any, candidate_keys: list[str]) -> str:
        """
        从载荷中按候选键提取邮箱。

        :param payload: 载荷对象，支持字典。
        :param candidate_keys: 候选字段名列表。
        :return: 命中的邮箱；未命中返回空字符串。
        """
        if not isinstance(payload, dict):
            return ""
        for key in candidate_keys:
            if key not in payload:
                continue
            value = payload.get(key)
            normalized_email = cls._extract_email_from_value(value)
            if cls._is_valid_email(normalized_email):
                return normalized_email
        return ""

    @classmethod
    def _extract_email_from_payload_with_source(
        cls,
        payload: Any,
        candidate_keys: list[str],
    ) -> tuple[str, str]:
        """
        从载荷中按候选键提取邮箱，并返回命中的字段名用于日志排查。
        :param payload: 载荷对象，支持字典。
        :param candidate_keys: 候选字段名列表。
        :return: (命中的邮箱, 命中的字段名)，未命中返回空字符串。
        """
        if not isinstance(payload, dict):
            return "", ""
        for key in candidate_keys:
            if key not in payload:
                continue
            normalized_email = cls._extract_email_from_value(payload.get(key))
            if cls._is_valid_email(normalized_email):
                return normalized_email, key
        return "", ""

    @classmethod
    def _extract_email_from_value(cls, value: Any) -> str:
        """
        从任意人员字段值中提取邮箱。

        :param value: 字段值，支持邮箱字符串、人员对象或人员数组。
        :return: 命中的邮箱；未命中返回空字符串。
        """
        if value in (None, "", []):
            return ""
        if isinstance(value, dict):
            for key in ("email", "mail", "value", "text", "name"):
                if key not in value:
                    continue
                normalized_email = cls._extract_email_from_value(value.get(key))
                if cls._is_valid_email(normalized_email):
                    return normalized_email
            return ""
        if isinstance(value, list):
            for item in value:
                normalized_email = cls._extract_email_from_value(item)
                if cls._is_valid_email(normalized_email):
                    return normalized_email
            return ""
        text = str(value or "").strip()
        if cls._is_valid_email(text):
            return cls._normalize_email(text)
        email_match = re.search(r"[\w.\-+%]+@[\w.\-]+\.[A-Za-z]{2,}", text)
        if email_match:
            return cls._normalize_email(email_match.group(0))
        return ""

    @classmethod
    def _extract_email_from_raw_fields_by_name(
        cls,
        raw_fields: dict[str, Any],
        person_name: str,
    ) -> str:
        """
        从多维表格 raw_payload.fields 中遍历所有字段值，查找姓名匹配的人员对象并提取邮箱。

        飞书多维表格人员字段值为 [{"name":"张三","email":"foo@bar.com"}, ...] 格式，
        当 raw_payload 顶层或 external_field_mapping 都没有邮箱时，从这里兜底搜索。

        :param raw_fields: raw_payload.fields，key 为原始字段名，value 为人员数组。
        :param person_name: 要匹配的人员姓名。
        :return: 匹配到的邮箱，未命中返回空字符串。
        """
        if not raw_fields or not person_name:
            return ""
        normalized_name = str(person_name).strip().lower()
        for field_value in raw_fields.values():
            email = cls._match_person_email_by_name(field_value, normalized_name)
            if email:
                return email
        return ""

    @classmethod
    def _match_person_email_by_name(cls, field_value: Any, normalized_name: str) -> str:
        """
        从单个字段值中按姓名匹配人员对象并提取邮箱。

        :param field_value: 字段值（可能是人员对象列表、字典或文本）。
        :param normalized_name: 已归一化为小写的人员姓名。
        :return: 匹配到的邮箱，未命中返回空字符串。
        """
        items: list[Any] = []
        if isinstance(field_value, list):
            items = list(field_value)
        elif isinstance(field_value, dict):
            items = [field_value]
        else:
            return ""
        for item in items:
            if not isinstance(item, dict):
                continue
            item_name = str(
                item.get("name") or item.get("text") or item.get("en_name") or item.get("nickname")
                or ""
            ).strip().lower()
            if item_name and item_name == normalized_name:
                email = cls._extract_email_from_value(item)
                if email:
                    return email
        return ""

    @classmethod
    def _resolve_ticket_person_email(
        cls,
        db: Session,
        *,
        ticket: Ticket,
        person_role: str,
        person_name: str,
    ) -> str:
        """
        解析最终内部人员邮箱；报告人独立读取原始报告人信息。

        :param db: 数据库会话。
        :param ticket: 工单对象。
        :param person_role: 人员角色，支持 reporter/first_line/assignee/internal_owner。
        :param person_name: 人员名称。
        :return: 归一化邮箱，未命中返回空字符串。
        """
        identity = read_final_assignment_identity(ticket, person_role)
        if identity is not None:
            # 只认当前内部身份；缺邮箱只按当前 ID 补查，不借用来源快照中的旧人邮箱。
            email = cls._normalize_email(identity.email)
            source = "assignment_identity"
            if not email and identity.user_id:
                user = cls._resolve_target_user(db, identity.user_id, None)
                email = cls._normalize_email(getattr(user, "email", "")) if user else ""
                source = "sys_user_by_current_id"
            logger.info(
                f"群推送内部人员邮箱解析: ticket_no={ticket.ticket_no}, role={identity.role}, "
                f"source={source}, identity_matches={identity.snapshot_matches}, "
                f"resolved={bool(email)}, email={cls._mask_email_for_log(email)}"
            )
            return email
        extra_data = dict(ticket.extra_data or {}) if isinstance(ticket.extra_data, dict) else {}
        raw_payload = extra_data.get("raw_payload") if isinstance(extra_data.get("raw_payload"), dict) else {}
        external_mapping = (
            extra_data.get("external_field_mapping")
            if isinstance(extra_data.get("external_field_mapping"), dict)
            else {}
        )
        role = str(person_role or "").strip().lower()
        candidate_keys: list[str]
        if role == "reporter":
            candidate_keys = ["reporterEmail", "reporter_email", "reporterMail", "reporter_mail",
                              "reporterName", "reporter_name", "reporter"]
        elif role in {"internal_owner", "internalOwner"}:
            candidate_keys = [
                "internalOwnerEmail",
                "internal_owner_email",
                "internalOwnerName",
                "internal_owner_name",
                "internalOwner",
                "internal_owner",
            ]
        else:
            candidate_keys = [
                "currentAssigneeEmail",
                "current_assignee_email",
                "ticketAssigneeEmail",
                "ticket_assignee_email",
                "assigneeEmail",
                "assignee_email",
                "currentAssigneeName",
                "current_assignee_name",
                "ticketAssignee",
                "ticket_assignee",
                "currentAssignee",
                "current_assignee",
            ]
        direct_email, direct_key = cls._extract_email_from_payload_with_source(raw_payload, candidate_keys)
        if direct_email:
            logger.info(
                f"群推送人员邮箱解析: ticket_no={ticket.ticket_no}, role={role or '-'}, "
                f"name={person_name or '-'}, source=raw_payload, key={direct_key or '-'}, "
                f"email={cls._mask_email_for_log(direct_email)}"
            )
            return direct_email
        mapping_email, mapping_key = cls._extract_email_from_payload_with_source(external_mapping, candidate_keys)
        if mapping_email:
            logger.info(
                f"群推送人员邮箱解析: ticket_no={ticket.ticket_no}, role={role or '-'}, "
                f"name={person_name or '-'}, source=external_field_mapping, key={mapping_key or '-'}, "
                f"email={cls._mask_email_for_log(mapping_email)}"
            )
            return mapping_email
        # 从 raw_payload.fields（多维表格原始字段）中按姓名匹配人员对象提取邮箱
        raw_fields = raw_payload.get("fields") if isinstance(raw_payload.get("fields"), dict) else {}
        if raw_fields and person_name:
            fields_email = cls._extract_email_from_raw_fields_by_name(raw_fields, person_name)
            if fields_email:
                logger.info(
                    f"群推送人员邮箱解析: ticket_no={ticket.ticket_no}, role={role or '-'}, "
                    f"name={person_name or '-'}, source=raw_payload_fields_by_name, key=-, "
                    f"email={cls._mask_email_for_log(fields_email)}"
                )
                return fields_email
        user = cls._resolve_sys_user_by_name(db, person_name)
        user_email = cls._normalize_email(getattr(user, "email", "")) if user else ""
        if user_email:
            logger.info(
                f"群推送人员邮箱解析: ticket_no={ticket.ticket_no}, role={role or '-'}, "
                f"name={person_name or '-'}, source=sys_user_by_name, key=-, "
                f"email={cls._mask_email_for_log(user_email)}"
            )
            return user_email
        logger.info(
            f"群推送人员邮箱解析为空: ticket_no={ticket.ticket_no}, role={role or '-'}, "
            f"name={person_name or '-'}, candidate_keys={candidate_keys}"
        )
        return ""

    @classmethod
    def _resolve_group_mention_open_ids(
        cls,
        db: Session,
        *,
        ticket: Ticket,
        app_id: str,
        app_secret: str,
    ) -> tuple[list[str], list[dict[str, Any]]]:
        """
        解析工单提单人与当前处理人的飞书 open_id 列表。

        :param db: 数据库会话。
        :param ticket: 工单对象。
        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :return: (open_id 列表, 解析明细列表)。
        """
        if not app_id or not app_secret:
            return [], []
        mention_candidates: list[dict[str, Any]] = []
        reporter_name = str(ticket.reporter_name or "").strip()
        if reporter_name:
            mention_candidates.append({"role": "reporter", "name": reporter_name})
        first_line_name = str(getattr(ticket, "first_line_assignee_name", "") or "").strip()
        if first_line_name:
            mention_candidates.append({"role": "first_line", "name": first_line_name})
        assignee_name = str(ticket.current_assignee_name or "").strip()
        if assignee_name:
            mention_candidates.append({"role": "assignee", "name": assignee_name})
        internal_owner_name = str(getattr(ticket, "internal_owner_name", "") or "").strip()
        if internal_owner_name:
            mention_candidates.append({"role": "internal_owner", "name": internal_owner_name})
        if not mention_candidates:
            return [], []

        open_ids: list[str] = []
        detail_rows: list[dict[str, Any]] = []
        feishu_user_cache: dict[str, dict[str, Any] | None] = {}
        for candidate in mention_candidates:
            role = str(candidate.get("role") or "").strip()
            name = str(candidate.get("name") or "").strip()
            email = cls._resolve_ticket_person_email(
                db,
                ticket=ticket,
                person_role=role,
                person_name=name,
            )
            open_id = ""
            feishu_user = None
            if email:
                if email not in feishu_user_cache:
                    feishu_user_cache[email] = cls.query_feishu_user_by_email(
                        app_id=app_id,
                        app_secret=app_secret,
                        email=email,
                    )
                feishu_user = feishu_user_cache.get(email) if isinstance(feishu_user_cache.get(email), dict) else None
                open_id = str((feishu_user or {}).get("openId") or "").strip()
                feishu_user_name = str((feishu_user or {}).get("name") or "").strip()
                if open_id and name and feishu_user_name and name.lower() != feishu_user_name.lower():
                    logger.warning(
                        f"群推送人员邮箱疑似错配: ticket_no={ticket.ticket_no}, role={role or '-'}, "
                        f"candidate_name={name}, email={cls._mask_email_for_log(email)}, "
                        f"feishu_user_name={feishu_user_name}, open_id={open_id}"
                    )
                if open_id and open_id not in open_ids:
                    open_ids.append(open_id)
            detail_rows.append(
                {
                    "role": role,
                    "name": name or None,
                    "email": email or None,
                    "openId": open_id or None,
                }
            )
        return open_ids, detail_rows

    @classmethod
    def _resolve_group_mention_by_rules_or_legacy(
        cls,
        db: Session,
        *,
        ticket: Ticket,
        group_config: dict[str, Any],
        app_id: str,
        app_secret: str,
        legacy_open_ids: list[str] | None = None,
        legacy_targets: list[dict[str, Any]] | None = None,
    ) -> tuple[list[str], list[dict[str, Any]], bool]:
        """
        群消息圈人统一入口（同步版）：优先走圈人规则，未命中复用四角色解析结果。

        规则启用条件：groupConfig.mentionRules 非空。命中规则且解析出 open_id 时，
        返回规则圈中的人员（role 标记为 rule:规则名）并置 rule_hit=True；
        未配置、未命中或规则解析不出可@人员时返回四角色结果并置 rule_hit=False。

        :param db: 数据库会话。
        :param ticket: 工单对象。
        :param group_config: 群推送配置。
        :param app_id: 飞书应用 appId。
        :param app_secret: 飞书应用 appSecret。
        :param legacy_open_ids: 调用方预解析的四角色 open_id（传入则未命中时直接复用，不再重查）。
        :param legacy_targets: 调用方预解析的四角色明细。
        :return: (open_id 列表, 解析明细列表, 是否规则命中)。
        """
        from modules.ticket.dao.ticket_dao import TicketDao
        from modules.ticket.service.sync.ticket_group_mention_rule_service import TicketGroupMentionRuleService

        mention_rules = group_config.get("mentionRules") if isinstance(group_config.get("mentionRules"), list) else []
        if not mention_rules:
            return (legacy_open_ids or []) if legacy_open_ids is not None else cls._resolve_group_mention_open_ids(
                db,
                ticket=ticket,
                app_id=app_id,
                app_secret=app_secret,
            ), (legacy_targets or []) if legacy_targets is not None else [], False
        hit_strategy = TicketGroupMentionRuleService.normalize_hit_strategy(group_config.get("mentionRuleHitStrategy"))
        # 规则条件可用 status_name 引用工作流状态显示名；这里实时查工作流，
        # 保证与推送条件（should_skip_auto_group_push_by_condition）的取值口径一致。
        workflow_status = TicketDao.get_workflow_status_by_code_sync(db, str(ticket.status or "").strip())
        status_name = str(getattr(workflow_status, "name", "") or "").strip()
        open_ids, mention_targets, rule_name = TicketGroupMentionRuleService.resolve_group_mention_by_rules(
            db,
            ticket=ticket,
            rules=mention_rules,
            hit_strategy=hit_strategy,
            app_id=app_id,
            app_secret=app_secret,
            status_name=status_name,
        )
        if open_ids:
            logger.info(
                f"群推送圈人规则命中: ticket_no={ticket.ticket_no}, rule={rule_name or '-'}, "
                f"strategy={hit_strategy}, open_id_count={len(open_ids)}"
            )
            return open_ids, mention_targets, True
        logger.info(
            f"群推送圈人规则未解析出可@人员，回退四角色: ticket_no={ticket.ticket_no}, rule={rule_name or '-'}, "
            f"target_count={len(mention_targets)}"
        )
        if legacy_open_ids is not None:
            return legacy_open_ids, legacy_targets or [], False
        return cls._resolve_group_mention_open_ids(
            db,
            ticket=ticket,
            app_id=app_id,
            app_secret=app_secret,
        ), [], False

    @classmethod
    async def _resolve_group_mention_by_rules_or_legacy_async(
        cls,
        db: AsyncSession,
        *,
        ticket: Ticket,
        group_config: dict[str, Any],
        app_id: str,
        app_secret: str,
        legacy_open_ids: list[str] | None = None,
        legacy_targets: list[dict[str, Any]] | None = None,
    ) -> tuple[list[str], list[dict[str, Any]], bool]:
        """群消息圈人统一入口（异步版）：逻辑与同步版一致，返回值多一个规则命中标记。"""
        from modules.ticket.dao.ticket_dao import TicketDao
        from modules.ticket.service.sync.ticket_group_mention_rule_service import TicketGroupMentionRuleService

        mention_rules = group_config.get("mentionRules") if isinstance(group_config.get("mentionRules"), list) else []
        if not mention_rules:
            if legacy_open_ids is not None:
                return legacy_open_ids, legacy_targets or [], False
            open_ids, targets = await cls._resolve_group_mention_open_ids_async(
                db,
                ticket=ticket,
                app_id=app_id,
                app_secret=app_secret,
            )
            return open_ids, targets, False
        hit_strategy = TicketGroupMentionRuleService.normalize_hit_strategy(group_config.get("mentionRuleHitStrategy"))
        # 规则条件可用 status_name 引用工作流状态显示名；这里实时查工作流，
        # 保证与推送条件（should_skip_auto_group_push_by_condition）的取值口径一致。
        workflow_status = await TicketDao.get_workflow_status_by_code(db, str(ticket.status or "").strip())
        status_name = str(getattr(workflow_status, "name", "") or "").strip()
        open_ids, mention_targets, rule_name = await TicketGroupMentionRuleService.resolve_group_mention_by_rules_async(
            db,
            ticket=ticket,
            rules=mention_rules,
            hit_strategy=hit_strategy,
            app_id=app_id,
            app_secret=app_secret,
            status_name=status_name,
        )
        if open_ids:
            logger.info(
                f"群推送圈人规则命中: ticket_no={ticket.ticket_no}, rule={rule_name or '-'}, "
                f"strategy={hit_strategy}, open_id_count={len(open_ids)}"
            )
            return open_ids, mention_targets, True
        logger.info(
            f"群推送圈人规则未解析出可@人员，回退四角色: ticket_no={ticket.ticket_no}, rule={rule_name or '-'}, "
            f"target_count={len(mention_targets)}"
        )
        if legacy_open_ids is not None:
            return legacy_open_ids, legacy_targets or [], False
        open_ids, targets = await cls._resolve_group_mention_open_ids_async(
            db,
            ticket=ticket,
            app_id=app_id,
            app_secret=app_secret,
        )
        return open_ids, targets, False

    @classmethod
    def _build_group_mention_template_variables(
        cls,
        mention_targets: list[dict[str, Any]],
        legacy_targets: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        构建模板可直接引用的飞书 @ 变量。

        变量口径：${mention_at} 系列（mention_all_at/mention_names/mention_rule_name）
        从 mention_targets 取值——规则命中时即规则圈中的人，未命中时为四角色；
        单角色变量（${report_at}/${first_line_at}/${assignee_at}/${internal_owner_at}）
        始终从 legacy_targets（四角色解析结果）取值，保证规则命中后这些行不受影响。
        legacy_targets 未传时退化为旧口径（单角色与 mention 同源）。

        :param mention_targets: 规则解析（或回退后的四角色）@ 人员明细。
        :param legacy_targets: 四角色解析明细（规则命中时传入，用于单角色变量）。
        :return: mention 相关模板变量。
        """
        role_targets = legacy_targets if legacy_targets is not None else mention_targets
        legacy_open_ids: list[str] = []
        reporter_open_id = ""
        first_line_open_id = ""
        assignee_open_id = ""
        internal_owner_open_id = ""
        for item in role_targets or []:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "").strip().lower()
            open_id = str(item.get("openId") or "").strip()
            if not open_id:
                continue
            if open_id not in legacy_open_ids:
                legacy_open_ids.append(open_id)
            if role == "reporter" and not reporter_open_id:
                reporter_open_id = open_id
            elif role == "first_line" and not first_line_open_id:
                first_line_open_id = open_id
            elif role == "assignee" and not assignee_open_id:
                assignee_open_id = open_id
            elif role == "internal_owner" and not internal_owner_open_id:
                internal_owner_open_id = open_id
        # 一线和报告人是独立角色，未解析出一线身份时保持空，不借用报告人。
        if not assignee_open_id:
            assignee_open_id = internal_owner_open_id
        reporter_at = cls._build_feishu_at_tags([reporter_open_id]) if reporter_open_id else ""
        first_line_at = cls._build_feishu_at_tags([first_line_open_id]) if first_line_open_id else ""
        assignee_at = cls._build_feishu_at_tags([assignee_open_id]) if assignee_open_id else ""
        internal_owner_at = cls._build_feishu_at_tags([internal_owner_open_id]) if internal_owner_open_id else ""
        # ${mention_at} 语义保持"消息里要 @ 的全部人员"：规则命中时=规则结果，
        # 未命中回退时 mention_targets 就是四角色结果，口径自然一致。
        mention_open_ids: list[str] = []
        for item in mention_targets or []:
            if not isinstance(item, dict):
                continue
            open_id = str(item.get("openId") or "").strip()
            if open_id and open_id not in mention_open_ids:
                mention_open_ids.append(open_id)
        mention_at = cls._build_feishu_at_tags(mention_open_ids)
        # 圈人规则附加信息：命中规则名与人员姓名列表（四角色链路下均为空字符串）。
        rule_names: list[str] = []
        mention_names: list[str] = []
        for item in mention_targets or []:
            if not isinstance(item, dict):
                continue
            role = str(item.get("role") or "").strip()
            if role.startswith("rule:") and role[5:].strip() and role[5:].strip() not in rule_names:
                rule_names.append(role[5:].strip())
            name = str(item.get("name") or "").strip()
            if name and name not in mention_names:
                mention_names.append(name)
        return {
            "report_at": reporter_at,
            "reporter_at": reporter_at,
            "first_line_at": first_line_at,
            "first_line_assignee_at": first_line_at,
            "assignee_at": assignee_at,
            "current_assignee_at": assignee_at,
            "internal_owner_at": internal_owner_at,
            "mention_at": mention_at,
            "mention_all_at": mention_at,
            "mention_open_ids": mention_open_ids,
            "mention_targets": mention_targets,
            "mention_rule_name": "、".join(rule_names),
            "mention_names": "、".join(mention_names),
        }

    @classmethod
    def _build_feishu_at_tags(cls, open_ids: list[str]) -> str:
        """
        构建飞书文本消息中的 @ 标签文本。

        :param open_ids: 飞书 open_id 列表。
        :return: `<at user_id=\"...\"></at>` 拼接文本。
        """
        unique_ids: list[str] = []
        for open_id in open_ids:
            normalized_open_id = str(open_id or "").strip()
            if normalized_open_id and normalized_open_id not in unique_ids:
                unique_ids.append(normalized_open_id)
        if not unique_ids:
            return ""
        return " ".join([f'<at user_id="{open_id}"></at>' for open_id in unique_ids])

    @classmethod
    def query_feishu_user_by_email(cls, *, app_id: str, app_secret: str, email: str) -> dict[str, Any] | None:
        """
        根据邮箱查询飞书用户信息。

        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :param email: 邮箱地址。
        :return: 飞书用户信息，失败返回 None。
        """
        normalized_email = cls._normalize_email(email)
        if not normalized_email:
            return None
        # 短 TTL 缓存：一次发送内规则与四角色先后解析同批邮箱时不重复外呼。
        cached = cls._email_feishu_user_cache.get(normalized_email)
        if cached and (datetime.now() - cached[0]).total_seconds() < cls._email_feishu_user_cache_ttl_seconds:
            return cached[1]
        try:
            token = cls._get_tenant_access_token(app_id, app_secret)
            batch_url = f"{cls.FEISHU_BASE_URL}/contact/v3/users/batch_get_id"
            batch_data = (
                cls._request_feishu_json(
                    method="POST",
                    url=batch_url,
                    tenant_access_token=token,
                    params={"user_id_type": "open_id"},
                    json_body={"emails": [normalized_email]},
                ).get("data")
                or {}
            )
            user_list = batch_data.get("user_list") if isinstance(batch_data.get("user_list"), list) else []
            if not user_list:
                return {"email": normalized_email}
            first_user = user_list[0] if isinstance(user_list[0], dict) else {}
            open_id = str(first_user.get("user_id") or first_user.get("open_id") or "").strip()
            if not open_id:
                return {"email": normalized_email}
            user_detail_url = f"{cls.FEISHU_BASE_URL}/contact/v3/users/{open_id}"
            user_detail_data = (
                cls._request_feishu_json(
                    method="GET",
                    url=user_detail_url,
                    tenant_access_token=token,
                    params={"user_id_type": "open_id"},
                ).get("data")
                or {}
            )
            user_payload = user_detail_data.get("user") if isinstance(user_detail_data.get("user"), dict) else {}
            user_info = {
                "openId": open_id,
                "name": str(user_payload.get("name") or first_user.get("name") or "").strip(),
                "email": str(user_payload.get("email") or normalized_email).strip(),
            }
            cls._email_feishu_user_cache[normalized_email] = (datetime.now(), user_info)
            return user_info
        except Exception as exc:
            logger.warning(f"飞书用户查询失败，email={normalized_email}, error={exc}")
            return None

    @classmethod
    def query_feishu_user_by_open_id(cls, *, app_id: str, app_secret: str, open_id: str) -> dict[str, Any] | None:
        """
        根据 open_id 查询飞书用户信息，用于把消息事件里的内部 ID 转为可读用户名。

        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :param open_id: 飞书用户 open_id。
        :return: 飞书用户信息，失败返回 None。
        """
        normalized_open_id = str(open_id or "").strip()
        if not normalized_open_id:
            return None
        try:
            token = cls._get_tenant_access_token(app_id, app_secret)
            user_detail_url = f"{cls.FEISHU_BASE_URL}/contact/v3/users/{normalized_open_id}"
            user_detail_data = (
                cls._request_feishu_json(
                    method="GET",
                    url=user_detail_url,
                    tenant_access_token=token,
                    params={"user_id_type": "open_id"},
                ).get("data")
                or {}
            )
            user_payload = user_detail_data.get("user") if isinstance(user_detail_data.get("user"), dict) else {}
            display_name = str(
                user_payload.get("name")
                or user_payload.get("nickname")
                or user_payload.get("en_name")
                or user_payload.get("email")
                or ""
            ).strip()
            return {
                "openId": normalized_open_id,
                "name": display_name,
                "email": str(user_payload.get("email") or "").strip(),
            }
        except Exception as exc:
            logger.warning(f"飞书用户查询失败，open_id={normalized_open_id}, error={exc}")
            return None

    @classmethod
    def _normalize_bitable_record_url(cls, value: Any) -> str:
        """
        归一化飞书多维表格记录详情 URL。

        :param value: 原始链接值，可能为空或不是完整 URL。
        :return: 可直接访问的详情 URL；无法确认可访问时返回空字符串。
        """
        text = str(value or "").strip()
        if text.startswith("http://") or text.startswith("https://"):
            return text
        return ""

    @classmethod
    def get_bitable_record_url(cls, config: dict[str, Any], record_id: str, record_url: str | None = None) -> str:
        """
        获取飞书多维表格记录详情 URL。

        :param config: 人员催办配置，保留该参数以兼容现有调用。
        :param record_id: 飞书多维表格记录 ID，仅用于日志和兼容旧调用。
        :param record_url: 飞书接口返回的记录详情 URL。
        :return: 可打开的飞书记录详情 URL；仅有 record_id 时不再伪造不可访问链接。
        """
        normalized_record_url = cls._normalize_bitable_record_url(record_url)
        if normalized_record_url:
            return normalized_record_url
        return cls._normalize_bitable_record_url(record_id)

    @classmethod
    def _resolve_bitable_reminder_detail_url(
        cls,
        db: Session,
        *,
        config: dict[str, Any],
        ticket_no: str,
        record_id: str,
        record_url: str,
        ticket_url_cache: dict[str, str],
    ) -> str:
        """
        解析多维表格催办明细的详情 URL，优先使用本地工单 URL，缺失时回退飞书记录 URL。

        :param db: 数据库会话。
        :param config: 人员催办配置。
        :param ticket_no: 工单号。
        :param record_id: 飞书多维表格记录 ID。
        :param record_url: 飞书搜索接口直接返回的记录详情 URL。
        :param ticket_url_cache: 本地工单 URL 缓存。
        :return: 工单详情 URL 或飞书记录详情 URL。
        """
        detail_url = cls._resolve_ticket_detail_url_by_ticket_no(
            db,
            ticket_no=ticket_no,
            ticket_url_cache=ticket_url_cache,
        )
        if detail_url:
            return detail_url
        fallback_url = cls.get_bitable_record_url(config, record_id, record_url=record_url)
        if fallback_url:
            logger.info(f"催办详情链接使用飞书多维表格记录兜底: ticket_no={ticket_no or '-'}, record_id={record_id}")
        return fallback_url

    @classmethod
    def _normalize_bitable_filter_formula(cls, value: Any) -> dict:
        """
        归一化飞书多维表格过滤条件。

        :param value: 原始过滤条件，支持 JSON 字符串或字典。
        :return: 可直接传给飞书 records/search 接口 filter 参数的条件对象。
        """
        if isinstance(value, str):
            filter_formula = str(value or "").strip()
            if not filter_formula:
                return {}
            try:
                parsed = json.loads(filter_formula)
                return parsed
            except Exception as e:
                logger.warning(f"参数错误：{filter_formula}, 错误：{e}")
                raise ValueError("过滤条件格式错误，请填写飞书 records/search filter JSON") from e
        if not value:
            return {}
        else:
            return value

    @classmethod
    def query_bitable_records(cls, config: dict[str, Any]) -> list[dict[str, Any]]:
        """
        拉取飞书多维表格记录。

        :param config: 人员催办配置。
        :return: 记录列表。
        """
        return list(cls.iter_bitable_records(config))

    @classmethod
    def iter_bitable_records(
        cls, config: dict[str, Any], *, field_names: list[str] | None = None,
        descending_field: str = "", hydrate_urls: bool = True,
    ) -> Iterator[dict[str, Any]]:
        """
        分页迭代拉取飞书多维表格记录，供主动同步等大数据量链路逐页处理。

        :param config: 多维表格配置。
        :param field_names: 只读取指定列，默认保持完整记录。
        :param descending_field: 按指定列倒序，供增量任务提前结束分页。
        :param hydrate_urls: 关闭后不请求或补查共享链接。
        :return: 飞书记录迭代器。
        """
        app_id, app_secret = cls._resolve_feishu_auth(config)
        app_token = str(config.get("appToken") or "").strip()
        table_id = str(config.get("tableId") or "").strip()
        view_id = str(config.get("viewId") or "").strip()
        filter_formula = cls._normalize_bitable_filter_formula(config.get("filterFormula"))
        # filter_formula = str(config.get("filterFormula") or "").strip()
        page_size = min(max(int(config.get("pageSize") or 500), 1), 500)

        if not app_id or not app_secret:
            raise ValueError("飞书应用 appId/appSecret 未配置")
        if not app_token or not table_id:
            raise ValueError("多维表格 appToken/tableId 未配置")

        token = cls._get_tenant_access_token(app_id, app_secret)
        url = f"{cls.FEISHU_BASE_URL}/bitable/v1/apps/{app_token}/tables/{table_id}/records/search"
        page_token = ""
        seen_page_tokens: set[str] = set()
        total_count = 0
        max_pages = 200

        for page_index in range(max_pages):
            query_data: dict[str, Any] = {"page_size": page_size}
            if hydrate_urls:
                query_data["with_shared_url"] = "true"
            if page_token:
                query_data["page_token"] = page_token
                seen_page_tokens.add(page_token)
            params: dict[str, Any] = {}
            if view_id:
                params["view_id"] = view_id
            if filter_formula:
                params["filter"] = filter_formula
            if field_names:
                params["field_names"] = field_names
            if descending_field:
                params["sort"] = [{"field_name": descending_field, "desc": True}]
            if hydrate_urls:
                params["with_shared_url"] = True
            params["view_type"] = "raw"
            log_params = {**params, **query_data}
            logger.info(f"飞书多维表格查询参数: {json.dumps(log_params, ensure_ascii=False)}")
            try:
                response_data = (
                    cls._request_feishu_json(
                        method="POST",
                        url=url,
                        tenant_access_token=token,
                        json_body=params,
                        params=query_data,
                    ).get("data")
                    or {}
                )
            except RuntimeError as exc:
                # 99991663 token 失效（长任务翻页跨过 token 有效期边界）：
                # 清缓存重取 token 后重放当前页一次；再失败按原异常上抛
                if not cls._is_invalid_token_error(exc):
                    raise
                cls._invalidate_cached_tenant_token(token)
                token = cls._get_tenant_access_token(app_id, app_secret)
                logger.warning(f"飞书租户令牌失效，已重取并重放当前页: page={page_index + 1}, url={url}")
                response_data = (
                    cls._request_feishu_json(
                        method="POST",
                        url=url,
                        tenant_access_token=token,
                        json_body=params,
                        params=query_data,
                    ).get("data")
                    or {}
                )
            page_records = response_data.get("items")
            # logger.info(
            #     f"多维表格数据结构：{json.dumps(page_records[0] if page_records else {}, ensure_ascii=False)}"
            # )
            if not isinstance(page_records, list):
                page_records = []
            hydrated_records = [item for item in page_records if isinstance(item, dict)]
            if hydrate_urls:
                hydrated_records = cls._hydrate_bitable_record_shared_urls(
                    hydrated_records, config=config, tenant_access_token=token,
                )
            total_count += len(hydrated_records)
            yield from hydrated_records
            has_more = bool(response_data.get("has_more"))
            next_page_token = str(response_data.get("page_token") or "").strip()
            if descending_field and has_more and (
                not next_page_token or next_page_token in seen_page_tokens or page_index + 1 == max_pages
            ):
                raise RuntimeError("增量查询分页未完成，分页令牌异常或已达页数上限")
            if not has_more or not next_page_token:
                break
            if next_page_token in seen_page_tokens:
                logger.warning(
                    f"飞书多维表格分页令牌重复，停止继续拉取避免死循环: "
                    f"page={page_index + 1}, page_token={next_page_token}, accumulated={total_count}"
                )
                break
            page_token = next_page_token
            logger.info(
                f"飞书多维表格分页拉取中: page={page_index + 1}, "
                f"page_size={page_size}, page_records={len(page_records)}, accumulated={total_count}"
            )
        logger.info(f"飞书多维表格拉取完成: records={total_count}, table_id={table_id}, view_id={view_id or '-'}")

    @classmethod
    def query_bitable_fields(cls, config: dict[str, Any]) -> list[dict[str, Any]]:
        """
        拉取飞书多维表格字段元数据。

        :param config: 多维表格配置，包含 appId/appSecret/appToken/tableId/viewId。
        :return: 字段元数据列表。
        """
        app_id, app_secret = cls._resolve_feishu_auth(config)
        app_token = str(config.get("appToken") or "").strip()
        table_id = str(config.get("tableId") or "").strip()
        view_id = str(config.get("viewId") or "").strip()

        if not app_id or not app_secret:
            raise ValueError("飞书应用 appId/appSecret 未配置")
        if not app_token or not table_id:
            raise ValueError("多维表格 appToken/tableId 未配置")

        token = cls._get_tenant_access_token(app_id, app_secret)
        url = f"{cls.FEISHU_BASE_URL}/bitable/v1/apps/{app_token}/tables/{table_id}/fields"
        page_token = ""
        all_fields: list[dict[str, Any]] = []
        max_pages = 100

        for page_index in range(max_pages):
            params: dict[str, Any] = {"page_size": 100}
            if page_token:
                params["page_token"] = page_token
            if view_id:
                params["view_id"] = view_id
            logger.info(f"飞书多维表格字段查询参数: {json.dumps(params, ensure_ascii=False)}")
            response_data = (
                cls._request_feishu_json(
                    method="GET",
                    url=url,
                    tenant_access_token=token,
                    params=params,
                ).get("data")
                or {}
            )
            page_fields = response_data.get("items")
            if not isinstance(page_fields, list):
                page_fields = []
            all_fields.extend([item for item in page_fields if isinstance(item, dict)])
            has_more = bool(response_data.get("has_more"))
            page_token = str(response_data.get("page_token") or "").strip()
            if not has_more or not page_token:
                break
            logger.info(f"飞书多维表格字段分页拉取中: page={page_index + 1}, accumulated={len(all_fields)}")
        logger.info(
            f"飞书多维表格字段拉取完成: fields={len(all_fields)}, "
            f"table_id={table_id}, view_id={view_id or '-'}"
        )
        return all_fields

    @classmethod
    def _hydrate_bitable_record_shared_urls(
        cls,
        records: list[dict[str, Any]],
        *,
        config: dict[str, Any],
        tenant_access_token: str,
    ) -> list[dict[str, Any]]:
        """
        为搜索结果补齐飞书记录详情链接。

        :param records: 查询记录接口返回的原始记录列表。
        :param config: 多维表格配置。
        :param tenant_access_token: 飞书租户访问令牌。
        :return: 补齐后的记录列表。
        """
        if not isinstance(records, list) or not records:
            return records

        app_token = str(config.get("appToken") or "").strip()
        table_id = str(config.get("tableId") or "").strip()
        if not app_token or not table_id or not tenant_access_token:
            return records

        missing_record_ids: list[str] = []
        for record in records:
            if not isinstance(record, dict):
                continue
            current_url = str(
                record.get("record_url")
                or record.get("recordUrl")
                or record.get("shared_url")
                or record.get("sharedUrl")
                or ""
            ).strip()
            record_id = str(record.get("record_id") or record.get("recordId") or "").strip()
            if not current_url and record_id and record_id not in missing_record_ids:
                missing_record_ids.append(record_id)

        if not missing_record_ids:
            return records

        logger.info(
            f"飞书多维表格开始批量补齐记录详情链接: missing_count={len(missing_record_ids)}, "
            f"table_id={table_id}, app_token={app_token}"
        )
        detail_url_map = cls._batch_get_bitable_record_shared_urls(
            config=config,
            tenant_access_token=tenant_access_token,
            record_ids=missing_record_ids,
        )
        if not detail_url_map:
            return records

        hydrated_count = 0
        for record in records:
            if not isinstance(record, dict):
                continue
            record_id = str(record.get("record_id") or record.get("recordId") or "").strip()
            if not record_id:
                continue
            detail_url = str(detail_url_map.get(record_id) or "").strip()
            if not detail_url:
                continue
            if not str(record.get("shared_url") or "").strip():
                record["shared_url"] = detail_url
            if not str(record.get("sharedUrl") or "").strip():
                record["sharedUrl"] = detail_url
            hydrated_count += 1
        logger.info(
            f"飞书多维表格记录详情链接补齐完成: hydrated_count={hydrated_count}, "
            f"missing_count={len(missing_record_ids)}"
        )
        return records

    @classmethod
    def _batch_get_bitable_record_shared_urls(
        cls,
        *,
        config: dict[str, Any],
        tenant_access_token: str,
        record_ids: list[str],
    ) -> dict[str, str]:
        """
        按 record_id 批量补查飞书记录分享链接。

        :param config: 多维表格配置。
        :param tenant_access_token: 飞书租户访问令牌。
        :param record_ids: 待查询的记录 ID 列表。
        :return: `record_id -> shared_url` 映射。
        """
        normalized_record_ids = [str(item or "").strip() for item in record_ids if str(item or "").strip()]
        if not normalized_record_ids:
            return {}

        app_token = str(config.get("appToken") or "").strip()
        table_id = str(config.get("tableId") or "").strip()
        if not app_token or not table_id:
            return {}

        url = f"{cls.FEISHU_BASE_URL}/bitable/v1/apps/{app_token}/tables/{table_id}/records/batch_get"
        record_url_map: dict[str, str] = {}
        batch_size = 100
        for start_index in range(0, len(normalized_record_ids), batch_size):
            batch_record_ids = normalized_record_ids[start_index : start_index + batch_size]
            try:
                response_data = cls._request_batch_get_record_urls_once(
                    url=url,
                    tenant_access_token=tenant_access_token,
                    batch_record_ids=batch_record_ids,
                )
            except RuntimeError as exc:
                # 99991663 token 失效：按配置重取 token（配置里有 appId/appSecret）
                # 后重放当前批一次；再失败落入下方统一 warning 兜底
                if not cls._is_invalid_token_error(exc):
                    logger.warning(
                        f"飞书多维表格批量补查记录链接失败: batch_size={len(batch_record_ids)}, error={exc}"
                    )
                    continue
                app_id, app_secret = cls._resolve_feishu_auth(config)
                cls._invalidate_cached_tenant_token(tenant_access_token)
                tenant_access_token = cls._get_tenant_access_token(app_id, app_secret)
                logger.warning(
                    f"飞书租户令牌失效，已重取并重放当前批: batch_size={len(batch_record_ids)}, url={url}"
                )
                try:
                    response_data = cls._request_batch_get_record_urls_once(
                        url=url,
                        tenant_access_token=tenant_access_token,
                        batch_record_ids=batch_record_ids,
                    )
                except Exception as retry_exc:
                    logger.warning(
                        f"飞书多维表格批量补查记录链接失败: batch_size={len(batch_record_ids)}, error={retry_exc}"
                    )
                    continue
            response_records = response_data.get("records")
            if not isinstance(response_records, list):
                response_records = []
            for item in response_records:
                if not isinstance(item, dict):
                    continue
                record_id = str(item.get("record_id") or item.get("recordId") or "").strip()
                shared_url = str(item.get("shared_url") or item.get("sharedUrl") or "").strip()
                if record_id and shared_url:
                    record_url_map[record_id] = shared_url
            logger.info(
                f"飞书多维表格批量补查记录链接完成: batch_size={len(batch_record_ids)}, "
                f"resolved_count={len(record_url_map)}"
            )
        return record_url_map

    @classmethod
    def _request_batch_get_record_urls_once(
        cls,
        *,
        url: str,
        tenant_access_token: str,
        batch_record_ids: list[str],
    ) -> dict[str, Any]:
        """单批调用 batch_get 记录分享链接接口并返回响应 data（供失效重试复用）。"""
        return (
            cls._request_feishu_json(
                method="POST",
                url=url,
                tenant_access_token=tenant_access_token,
                json_body={
                    "record_ids": batch_record_ids,
                    "with_shared_url": True,
                },
            ).get("data")
            or {}
        )

    @classmethod
    def _render_template(cls, template: str, variables: dict[str, Any], default_template: str) -> str:
        """
        渲染消息模板变量。

        :param template: 自定义模板。
        :param variables: 模板变量。
        :param default_template: 默认模板。
        :return: 渲染后的文本。
        """
        template_text = str(template or "").strip() or default_template
        try:
            return str(parse_string(template_text, variables or {}, {}, False))
        except Exception as exc:
            logger.warning(f"通知模板渲染失败，使用原模板兜底: error={exc}")
            return template_text

    @classmethod
    def _send_push_messages(
        cls,
        db: Session,
        *,
        push_ids: list[int],
        content: str,
        at_user_ids: list[str] | None = None,
    ) -> int:
        """
        按推送配置发送消息。

        :param db: 数据库会话。
        :param push_ids: 推送配置ID列表。
        :param content: 消息内容。
        :param at_user_ids: 运行时 @ 的飞书用户ID列表。
        :return: 成功发送的配置条数。
        """
        success_count = 0
        for push_id in push_ids:
            try:
                push_row = PushDao.get(db, int(push_id))
                if not push_row:
                    logger.warning(f"推送配置不存在，已跳过: push_id={push_id}")
                    continue
                MessageHandler(PushModel.model_validate(push_row), {}).push(
                    content=content,
                    at_user_ids=at_user_ids,
                )
                success_count += 1
            except Exception as exc:
                logger.warning(f"推送发送失败: push_id={push_id}, error={exc}")
        return success_count

    @classmethod
    def _build_rows_markdown(cls, rows: list[dict[str, Any]], max_rows: int) -> str:
        """
        构建催办记录的文本摘要。

        :param rows: 原始记录列表。
        :param max_rows: 最大展示条数。
        :return: 文本摘要。
        """
        lines: list[str] = []
        for index, row in enumerate(rows[: max(max_rows, 1)], start=1):
            logger.info(f"index={index}, row={row}")
            created_at = cls._parse_datetime_value(row.get("createdAt"))
            created_text = created_at.strftime("%Y-%m-%d %H:%M:%S") if created_at else "-"
            ticket_no = cls._extract_ticket_no_from_row_payload(row) or "-"
            detail_url = row.get("detailUrl", "")
            line_data = f"{index}. [{created_text}]（工单ID: {ticket_no}）"
            if detail_url:
                line_data = f"{line_data} [详情]({row.get('detailUrl', '')})"
            lines.append(line_data)
        return "\n".join(lines) if lines else "暂无明细"

    @classmethod
    def _build_rows_markdown_with_template(
        cls,
        rows: list[dict[str, Any]],
        max_rows: int,
        rows_markdown_template: str | None,
    ) -> str:
        """
        使用可配置模板构建催办明细 Markdown。

        :param rows: 催办明细列表。
        :param max_rows: 最多输出的明细条数。
        :param rows_markdown_template: 明细行模板文本。
        :return: Markdown 文本。
        """
        lines: list[str] = []
        row_template = str(rows_markdown_template or "").strip() or cls.DEFAULT_PERSON_ROWS_MARKDOWN_TEMPLATE
        for index, row in enumerate(rows[: max(max_rows, 1)], start=1):
            created_at = cls._parse_datetime_value(row.get("createdAt"))
            created_text = created_at.strftime("%Y-%m-%d %H:%M:%S") if created_at else "-"
            ticket_no = row.get("ticketNo", "-")
            detail_url = str(row.get("detailUrl") or "").strip()
            detail_link = f" [{ticket_no}]({detail_url})" if detail_url else ""
            # 平台详情页链接独立透出（row 数据源已带 platformDetailUrl 键，
            # WEB_BASE_URL 未配置时为空串），与外部链接各自独立不做兜底替换。
            platform_detail_url = str(row.get("platformDetailUrl") or "").strip()
            platform_detail_link = f" [{ticket_no}]({platform_detail_url})" if platform_detail_url else ""
            # 飞书多维表格记录链接独立透出（bitable 行自带/local 行按工单留痕取值，
            # 取不到为空串），与外部/平台链接各自独立不做兜底替换。
            feishu_record_url = str(row.get("feishuRecordUrl") or "").strip()
            feishu_record_link = f" [{ticket_no}]({feishu_record_url})" if feishu_record_url else ""
            variables = {
                "index": index,
                "row_index": index,
                "created_at": created_text,
                "createdAt": created_text,
                "ticket_no": ticket_no,
                "ticketNo": ticket_no,
                "detail_url": detail_url,
                "detailUrl": detail_url,
                "detail_link": detail_link,
                "detailLink": detail_link,
                "platform_detail_url": platform_detail_url,
                "platformDetailUrl": platform_detail_url,
                "platform_detail_link": platform_detail_link,
                "platformDetailLink": platform_detail_link,
                "feishu_record_url": feishu_record_url,
                "feishuRecordUrl": feishu_record_url,
                "feishu_record_link": feishu_record_link,
                "feishuRecordLink": feishu_record_link,
            }
            try:
                line_data = str(parse_string(row_template, variables, {}, False))
            except Exception as exc:
                logger.warning(f"person reminder row template render failed, fallback to default: error={exc}")
                line_data = f"{index}. [{created_text}] 工单号：{ticket_no}{detail_link}"
            lines.append(line_data)
        return "\n".join(lines) if lines else "暂无明细"

    @classmethod
    def _extract_ticket_no_from_row_payload(cls, row: dict[str, Any]) -> str:
        """
        从催办明细行中提取工单号。

        :param row: 催办明细行。
        :return: 工单号文本，未命中返回空字符串。
        """
        if not isinstance(row, dict):
            return ""
        fields = row.get("fields") if isinstance(row.get("fields"), dict) else {}
        for key in (
            "ticketNo",
            "ticket_no",
            "(IT)SNow工单号_TICKET_NO",
            "工单号",
            "ticketId",
            "ticket_id",
        ):
            value = fields.get(key)
            if value:
                if isinstance(value, str):
                    return value
                else:
                    if isinstance(value, list) and len(value) > 0:
                        return value[0].get("text", "")
        return ""

    @classmethod
    def _resolve_ticket_detail_url_by_ticket_no(
        cls,
        db: Session,
        *,
        ticket_no: str,
        ticket_url_cache: dict[str, str],
    ) -> str:
        """
        根据工单号解析工单详情 URL，并缓存结果。

        :param db: 数据库会话。
        :param ticket_no: 工单号。
        :param ticket_url_cache: 工单URL缓存。
        :return: 工单详情 URL，未命中返回空字符串。
        """
        normalized_ticket_no = str(ticket_no or "").strip()
        if not normalized_ticket_no:
            return ""
        if normalized_ticket_no in ticket_url_cache:
            return ticket_url_cache[normalized_ticket_no]
        ticket_row = db.query(Ticket).filter(Ticket.ticket_no == normalized_ticket_no, Ticket.del_flag == "0").first()
        detail_url = str(getattr(ticket_row, "ticket_url", "") or "").strip() if ticket_row else ""
        ticket_url_cache[normalized_ticket_no] = detail_url
        return detail_url

    @classmethod
    def _build_counter_markdown(cls, counter: dict[str, int]) -> str:
        """
        构建分组计数的文本摘要。

        :param counter: 分组计数字典。
        :return: 可读文本。
        """
        if not counter:
            return "暂无数据"
        ordered = sorted(counter.items(), key=lambda item: (-int(item[1] or 0), str(item[0] or "")))
        return "\n".join([f"- {key}: {count}" for key, count in ordered])

    @classmethod
    def _resolve_summary_time_field(cls, value: Any) -> str:
        """
        归一化汇总统计时间字段。

        :param value: 原始时间字段。
        :return: 可用字段名。
        """
        time_field = str(value or "").strip()
        if time_field in {"create_time", "update_time", "closed_at", "resolved_at", "started_at"}:
            return time_field
        return "create_time"

    @classmethod
    def _normalize_person_data_source(cls, value: Any) -> str:
        """
        归一化按人催办统计数据源。

        :param value: 原始数据源文本。
        :return: 归一化后的数据源（bitable/local）。
        """
        source = str(value or "").strip().lower()
        if source in {cls.PERSON_DATA_SOURCE_BITABLE, cls.PERSON_DATA_SOURCE_LOCAL}:
            return source
        return cls.PERSON_DATA_SOURCE_BITABLE

    @classmethod
    def _normalize_summary_data_source(cls, value: Any) -> str:
        """
        归一化汇总统计数据源。

        :param value: 原始数据源文本。
        :return: 归一化后的数据源（bitable/local）。
        """
        source = str(value or "").strip().lower()
        if source in {cls.SUMMARY_DATA_SOURCE_BITABLE, cls.SUMMARY_DATA_SOURCE_LOCAL}:
            return source
        return cls.SUMMARY_DATA_SOURCE_LOCAL

    @classmethod
    def _resolve_local_person_time_field(cls, value: Any) -> str:
        """
        归一化本地工单统计使用的时间字段。

        :param value: 原始时间字段。
        :return: 可用的工单时间字段名。
        """
        field = str(value or "").strip()
        if field in {"create_time", "update_time", "closed_at", "resolved_at", "started_at"}:
            return field
        return "update_time"

    @classmethod
    def _resolve_bitable_summary_time_field(cls, value: Any) -> str:
        """
        归一化飞书多维表格汇总统计时间字段。

        :param value: 原始时间字段名。
        :return: 时间字段名，未配置返回空字符串。
        """
        return str(value or "").strip()

    @classmethod
    def _normalize_summary_counter_label(cls, value: Any) -> str:
        """
        归一化汇总统计字段值，便于计数聚合。

        :param value: 原始字段值。
        :return: 归一化后的文本。
        """
        if value is None:
            return ""
        if isinstance(value, list):
            merged: list[str] = []
            for item in value:
                item_text = cls._normalize_summary_counter_label(item)
                if item_text and item_text not in merged:
                    merged.append(item_text)
            return "、".join(merged)
        if isinstance(value, dict):
            for key in ("text", "name", "value", "label"):
                item_text = str(value.get(key) or "").strip()
                if item_text:
                    return item_text
            return ""
        return str(value).strip()

    @classmethod
    def _is_closed_status_value(cls, value: Any) -> bool:
        """
        判断状态是否可视为已关闭/已完成。

        :param value: 状态文本。
        :return: 是否为关闭态。
        """
        status_text = str(value or "").strip().lower()
        if not status_text:
            return False
        closed_values = {
            "closed",
            "已关闭",
            "done",
            "已完成",
            "resolved",
            "已解决",
            "close",
            "完成",
        }
        if status_text in closed_values:
            return True
        return any(keyword in status_text for keyword in ["关闭", "完成", "解决"])

    @classmethod
    def _validate_person_reminder_config(cls, config: dict[str, Any]) -> list[str]:
        """
        校验人员催办统计的关键配置是否完整。

        :param config: 人员催办配置。
        :return: 缺失配置项对应的错误信息列表。
        """
        errors: list[str] = []
        data_source = cls._normalize_person_data_source(config.get("dataSource"))
        if data_source == cls.PERSON_DATA_SOURCE_LOCAL:
            return errors
        app_id, app_secret = cls._resolve_feishu_auth(config)
        app_token = str(config.get("appToken") or "").strip()
        table_id = str(config.get("tableId") or "").strip()
        person_field = str(config.get("personField") or "").strip()
        time_field = str(config.get("timeField") or "").strip()
        if not app_id or not app_secret:
            errors.append("飞书应用 appId/appSecret 未配置")
        if not app_token or not table_id:
            errors.append("多维表格 appToken/tableId 未配置")
        if not person_field:
            errors.append("人员字段(personField)未配置")
        if not time_field:
            errors.append("时间字段(timeField)未配置")
        return errors

    @classmethod
    def _validate_summary_report_config(cls, config: dict[str, Any]) -> list[str]:
        """
        校验汇总统计关键配置是否完整。

        :param config: 汇总统计配置。
        :return: 配置错误列表。
        """
        errors: list[str] = []
        data_source = cls._normalize_summary_data_source(config.get("dataSource"))
        if data_source == cls.SUMMARY_DATA_SOURCE_LOCAL:
            return errors
        app_id, app_secret = cls._resolve_feishu_auth(config)
        app_token = str(config.get("appToken") or "").strip()
        table_id = str(config.get("tableId") or "").strip()
        if not app_id or not app_secret:
            errors.append("飞书应用 appId/appSecret 未配置")
        if not app_token or not table_id:
            errors.append("多维表格 appToken/tableId 未配置")
        return errors

    @classmethod
    def _build_person_reminder_skipped_result(
        cls,
        *,
        config: dict[str, Any],
        skip_reason: str,
        config_errors: list[str] | None = None,
        trigger_source: str | None = None,
    ) -> dict[str, Any]:
        """
        构建人员催办跳过结果，避免配置缺失场景抛出异常。

        :param config: 人员催办配置。
        :param skip_reason: 跳过原因。
        :param config_errors: 配置错误列表。
        :param trigger_source: 可选触发来源。
        :return: 统一的跳过结果。
        """
        result: dict[str, Any] = {
            "skipped": True,
            "skipReason": skip_reason,
            "configErrors": config_errors or [],
            "dataSource": cls._normalize_person_data_source(config.get("dataSource")),
            "thresholdMinutes": max(int(config.get("thresholdMinutes") or 30), 1),
            "totalRecordCount": 0,
            "overdueRecordCount": 0,
            "skippedNoPersonCount": 0,
            "skippedNoTimeCount": 0,
            "skippedNotOverdueCount": 0,
            "personCount": 0,
            "people": [],
        }
        if trigger_source:
            result["triggerSource"] = trigger_source
        return result

    @classmethod
    def _send_person_reminder_to_receivers(
        cls,
        db: Session,
        *,
        config: dict[str, Any],
        trigger_source: str,
        receivers: list[str],
        message_template: str,
        rows_markdown_template: str,
        max_rows_per_person: int,
        summary: dict[str, Any],
        send_mode: str,
        push_ids: list[int],
        enable_push_channel: bool,
        enable_feishu_app: bool,
        app_id: str,
        app_secret: str,
    ) -> dict[str, Any]:
        """
        固定收件人直发模式（催办）：把超时清单整单发给 receivers 中的每个收件人。

        收件人支持邮箱或姓名（姓名经系统用户表解析邮箱）；数据范围仍由
        现有过滤配置决定（bitable=filterFormula，local=阈值+关闭态过滤）。
        发送渠道复用现有逻辑：推送渠道 @ 收件人、飞书应用私聊收件人邮箱。

        :param db: 数据库会话。
        :param config: 人员催办配置。
        :param trigger_source: 触发来源。
        :param receivers: 固定收件人列表（邮箱或姓名）。
        :return: 执行结果摘要。
        """
        flat_rows = cls._collect_person_overdue_flat_rows_from_local(db, config=config)
        overdue_count = len(flat_rows)
        rows_markdown = cls._build_rows_markdown_with_template(
            flat_rows,
            max_rows_per_person,
            rows_markdown_template,
        )
        sent_people = 0
        sent_push_count = 0
        sent_private_count = 0
        person_results: list[dict[str, Any]] = []
        for receiver in receivers:
            # 收件人解析：邮箱直接可用；姓名查系统用户表换邮箱。
            email = cls._extract_email_from_value(receiver)
            display_name = receiver if not email else receiver
            if not email:
                user = cls._resolve_sys_user_by_name(db, receiver)
                email = cls._normalize_email(getattr(user, "email", "")) if user else ""
                display_name = (
                    str(getattr(user, "nick_name", "") or getattr(user, "user_name", "") or receiver)
                    if user
                    else receiver
                )
            variables = {
                "person_name": display_name,
                "threshold_minutes": summary.get("thresholdMinutes") or 0,
                "overdue_count": overdue_count,
                "rows_markdown": rows_markdown,
                "now_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "email": email or "-",
            }
            content = cls._render_template(message_template, variables, cls.DEFAULT_PERSON_TEMPLATE)
            open_id = ""
            if email and app_id and app_secret:
                feishu_user = cls.query_feishu_user_by_email(app_id=app_id, app_secret=app_secret, email=email)
                open_id = str((feishu_user or {}).get("openId") or "").strip()
            at_user_ids = [open_id] if open_id else None
            push_success_count = 0
            if enable_push_channel:
                push_success_count = cls._send_push_messages(
                    db,
                    push_ids=push_ids,
                    content=content,
                    at_user_ids=at_user_ids,
                )
            private_success_count = 0
            if enable_feishu_app:
                if email:
                    private_success_count = cls._send_feishu_text_messages(
                        app_id=app_id,
                        app_secret=app_secret,
                        receive_id_type="email",
                        receive_ids=[email],
                        content=content,
                    )
                else:
                    logger.warning(
                        f"固定收件人催办私聊跳过（未解析到邮箱）: receiver={receiver}, trigger={trigger_source}"
                    )
            sent_people += 1
            sent_push_count += push_success_count
            sent_private_count += private_success_count
            person_results.append(
                {
                    "personName": display_name,
                    "email": email or None,
                    "overdueCount": overdue_count,
                    "pushSuccessCount": push_success_count,
                    "privateSuccessCount": private_success_count,
                    "atOpenId": open_id or None,
                }
            )
            logger.info(
                f"固定收件人催办发送完成: receiver={display_name}, overdue={overdue_count}, "
                f"push_success={push_success_count}, private_success={private_success_count}, trigger={trigger_source}"
            )
        return {
            "triggerSource": trigger_source,
            "skipped": False,
            "sendMode": send_mode,
            "circleMode": "receivers",
            "personCount": len(receivers),
            "sentPeople": sent_people,
            "sentPushCount": sent_push_count,
            "sentPrivateCount": sent_private_count,
            "skippedPeople": 0,
            "skippedPrivateCount": 0,
            "statSummary": summary,
            "personResults": person_results,
        }

    @classmethod
    def _send_person_reminder_by_receiver_rules(
        cls,
        db: Session,
        *,
        config: dict[str, Any],
        trigger_source: str,
        receiver_rules: list[dict[str, Any]],
        message_template: str,
        rows_markdown_template: str,
        max_rows_per_person: int,
        summary: dict[str, Any],
        send_mode: str,
        push_ids: list[int],
        enable_push_channel: bool,
        enable_feishu_app: bool,
        app_id: str,
        app_secret: str,
    ) -> dict[str, Any]:
        """
        圈人规则模式（催办）：逐条超时工单求值规则（第一条命中），
        按"规则解析出的收件人邮箱"聚合其名下工单清单后，复用现有发送渠道发送。

        规则未命中的工单（含无规则可命中）不发送；规则解析结果为空的工单记日志跳过。
        第一期仅支持 local 数据源（flat 收集器基于本地工单表）。

        :param db: 数据库会话。
        :param config: 人员催办配置。
        :param trigger_source: 触发来源。
        :param receiver_rules: 归一化收件人规则列表。
        :return: 执行结果摘要。
        """
        from modules.ticket.service.sync.ticket_group_mention_rule_service import TicketGroupMentionRuleService

        flat_rows = cls._collect_person_overdue_flat_rows_from_local(db, config=config)
        grouped: dict[str, dict[str, Any]] = {}
        skipped_no_rule = 0
        skipped_no_receiver = 0
        for row in flat_rows:
            ticket = row.get("ticket")
            resolution = TicketGroupMentionRuleService.resolve_rule_receivers_from_ticket(
                db,
                ticket=ticket,
                rules=receiver_rules,
                hit_strategy=TicketGroupMentionRuleService.HIT_STRATEGY_FIRST,
            )
            if not resolution.get("hit"):
                skipped_no_rule += 1
                continue
            emails = resolution.get("emails") or []
            names = resolution.get("names") or []
            if not emails and not names:
                logger.warning(
                    f"催办圈人规则未解析出收件人，工单跳过: ticket_no={row.get('ticketNo')}, "
                    f"rule={resolution.get('ruleName') or '-'}"
                )
                skipped_no_receiver += 1
                continue
            row_payload = {k: v for k, v in row.items() if k != "ticket"}
            # 以邮箱为主键聚合；仅有姓名（未解析到邮箱）时按姓名键聚合，发送时再尝试解析。
            if emails:
                group_key = f"email:{emails[0]}"
            else:
                group_key = f"name:{names[0]}"
            entry = grouped.setdefault(
                group_key,
                {
                    "emails": [],
                    "names": [],
                    "ruleName": resolution.get("ruleName") or "",
                    "rows": [],
                },
            )
            for email in emails:
                if email not in entry["emails"]:
                    entry["emails"].append(email)
            for name in names:
                if name not in entry["names"]:
                    entry["names"].append(name)
            entry["rows"].append(row_payload)

        sent_people = 0
        sent_push_count = 0
        sent_private_count = 0
        skipped_private_count = 0
        person_results: list[dict[str, Any]] = []
        for entry in grouped.values():
            rows = entry.get("rows") or []
            overdue_count = len(rows)
            rows_markdown = cls._build_rows_markdown_with_template(
                rows,
                max_rows_per_person,
                rows_markdown_template,
            )
            display_name = entry.get("names", [None])[0] if entry.get("names") else (entry.get("emails") or ["-"])[0]
            variables = {
                "person_name": display_name or "-",
                "threshold_minutes": summary.get("thresholdMinutes") or 0,
                "overdue_count": overdue_count,
                "rows_markdown": rows_markdown,
                "now_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "email": (entry.get("emails") or ["-"])[0] if entry.get("emails") else "-",
            }
            content = cls._render_template(message_template, variables, cls.DEFAULT_PERSON_TEMPLATE)
            # 发送目标：规则解析出的每个邮箱（私聊按邮箱、推送渠道 @ 对应 open_id）。
            open_ids: list[str] = []
            for email in entry.get("emails") or []:
                if app_id and app_secret:
                    feishu_user = cls.query_feishu_user_by_email(app_id=app_id, app_secret=app_secret, email=email)
                    open_id = str((feishu_user or {}).get("openId") or "").strip()
                    if open_id:
                        open_ids.append(open_id)
            push_success_count = 0
            if enable_push_channel:
                push_success_count = cls._send_push_messages(
                    db,
                    push_ids=push_ids,
                    content=content,
                    at_user_ids=open_ids or None,
                )
            private_success_count = 0
            if enable_feishu_app:
                if entry.get("emails"):
                    private_success_count = cls._send_feishu_text_messages(
                        app_id=app_id,
                        app_secret=app_secret,
                        receive_id_type="email",
                        receive_ids=entry.get("emails") or [],
                        content=content,
                    )
                else:
                    skipped_private_count += 1
            sent_people += 1
            sent_push_count += push_success_count
            sent_private_count += private_success_count
            person_results.append(
                {
                    "personName": display_name,
                    "email": (entry.get("emails") or [None])[0],
                    "ruleName": entry.get("ruleName") or "",
                    "overdueCount": overdue_count,
                    "pushSuccessCount": push_success_count,
                    "privateSuccessCount": private_success_count,
                    "atOpenIds": open_ids or None,
                }
            )
            logger.info(
                f"催办圈人规则发送完成: receiver={display_name}, rule={entry.get('ruleName') or '-'}, "
                f"overdue={overdue_count}, push_success={push_success_count}, "
                f"private_success={private_success_count}, trigger={trigger_source}"
            )
        logger.info(
            f"催办圈人规则模式执行完成: trigger={trigger_source}, overdue_rows={len(flat_rows)}, "
            f"receiver_groups={len(grouped)}, skipped_no_rule={skipped_no_rule}, "
            f"skipped_no_receiver={skipped_no_receiver}"
        )
        return {
            "triggerSource": trigger_source,
            "skipped": False,
            "sendMode": send_mode,
            "circleMode": "rule",
            "personCount": len(grouped),
            "sentPeople": sent_people,
            "sentPushCount": sent_push_count,
            "sentPrivateCount": sent_private_count,
            "skippedPeople": skipped_no_rule + skipped_no_receiver,
            "skippedPrivateCount": skipped_private_count,
            "statSummary": summary,
            "personResults": person_results,
        }

    @classmethod
    def _collect_value_from_fields(cls, field_data):
        if isinstance(field_data, dict):
            return field_data.get("value", [])[0].get("text", "")
        elif isinstance(field_data, list):
            return field_data[0].get("text", "")
        elif isinstance(field_data, str):
            return field_data.strip()
        else:
            return field_data

    @classmethod
    def _collect_person_overdue_data(
        cls,
        db: Session,
        *,
        config: dict[str, Any],
        user_id: int | None = None,
        email: str | None = None,
        all: bool = False,
    ) -> dict[str, Any]:
        """
        统计按人聚合的超时记录。

        :param db: 数据库会话。
        :param config: 人员催办配置。
        :param user_id: 可选用户ID过滤。
        :param email: 可选邮箱过滤。
        :return: 统计结果。
        """
        data_source = cls._normalize_person_data_source(config.get("dataSource"))
        if data_source == cls.PERSON_DATA_SOURCE_LOCAL:
            return cls._collect_person_overdue_data_from_local(db, config=config, user_id=user_id, email=email)

        person_field = str(config.get("personField") or "").strip()
        time_field = str(config.get("timeField") or "").strip()
        threshold_minutes = max(int(config.get("thresholdMinutes") or 30), 1)
        if not person_field:
            raise ValueError("人员字段(personField)未配置")
        if not time_field:
            raise ValueError("时间字段(timeField)未配置")

        target_user = cls._resolve_target_user(db, user_id=user_id, email=email)
        if not all and not target_user:
            raise ValueError("未指定用户")

        records = cls.query_bitable_records(config)
        now = datetime.now()

        grouped: dict[str, list[dict[str, Any]]] = {}
        skipped_no_person = 0
        skipped_no_time = 0
        skipped_not_overdue = 0
        overdue_rows = 0
        ticket_url_cache: dict[str, str] = {}

        for record in records:
            fields = record.get("fields") if isinstance(record.get("fields"), dict) else {}
            person_emails = cls._extract_person_names(fields.get(person_field))

            if not person_emails:
                skipped_no_person += 1
                continue

            if not all and target_user and target_user.email not in person_emails:
                skipped_no_person += 1
                continue
            created_at = cls._extract_record_time(record, time_field)
            if not created_at:
                skipped_no_time += 1
                continue
            overdue_minutes = int((now - created_at).total_seconds() // 60)
            if overdue_minutes < threshold_minutes:
                skipped_not_overdue += 1
                continue
            record_id = str(record.get("record_id") or record.get("recordId") or "").strip()
            record_url = str(
                record.get("record_url")
                or record.get("recordUrl")
                or record.get("shared_url")
                or record.get("sharedUrl")
                or ""
            ).strip()
            ticket_no = (
                fields.get("ticketNo")
                or fields.get("ticket_no")
                or fields.get("(IT)SNow工单号_TICKET_NO")
                or fields.get("工单号")
                or fields.get("ticketId")
                or fields.get("ticket_id")
                or ""
            )

            ticket_no = cls._collect_value_from_fields(ticket_no)
            detail_url = cls._resolve_bitable_reminder_detail_url(
                db,
                config=config,
                ticket_no=ticket_no,
                record_id=record_id,
                record_url=record_url,
                ticket_url_cache=ticket_url_cache,
            )
            row_payload = {
                "detailUrl": detail_url,
                "recordId": record_id,
                # bitable 数据源行自带记录链接（shared_url/recordUrl），直接透出；
                # 取不到为空串，行模板空值不渲染
                "feishuRecordUrl": record_url,
                "recordUrl": record_url,
                "ticketNo": ticket_no,
                "title": str(
                    fields.get("title")
                    or fields.get("标题")
                    or fields.get("ticketNo")
                    or fields.get("ticket_no")
                    or "-"
                ).strip(),
                "createdAt": created_at.strftime("%Y-%m-%d %H:%M:%S"),
                "overdueMinutes": overdue_minutes,
                "fields": fields,
            }
            for person_email in person_emails:
                grouped.setdefault(person_email, []).append(row_payload)
                overdue_rows += 1

        feishu_user_cache: dict[str, dict[str, Any] | None] = {}
        app_id, app_secret = cls._resolve_feishu_auth(config)
        people: list[dict[str, Any]] = []
        for person_email, person_rows in grouped.items():
            if not all and target_user and person_email != target_user.email:
                continue
            feishu_user = None
            if app_id and app_secret:
                if person_email not in feishu_user_cache:
                    feishu_user_cache[person_email] = cls.query_feishu_user_by_email(
                        app_id=app_id,
                        app_secret=app_secret,
                        email=person_email,
                    )
                feishu_user = feishu_user_cache.get(person_email)
            people.append(
                {
                    # "personName": target_user.user_name,
                    # "userId": target_user.user_id,
                    # "userName": target_user.user_name,
                    # "nickName": target_user.nick_name,
                    "email": person_email,
                    "feishuUser": feishu_user,
                    "overdueCount": len(person_rows),
                    "rows": sorted(person_rows, key=lambda item: item.get("overdueMinutes", 0), reverse=True),
                }
            )
            logger.info(f"催办人： {person_email}, IDS: {[i.get('ticketNo', '') for i in person_rows]}")

        people.sort(key=lambda item: item.get("overdueCount") or 0, reverse=True)
        return {
            "dataSource": data_source,
            "thresholdMinutes": threshold_minutes,
            "totalRecordCount": len(records),
            "overdueRecordCount": overdue_rows,
            "skippedNoPersonCount": skipped_no_person,
            "skippedNoTimeCount": skipped_no_time,
            "skippedNotOverdueCount": skipped_not_overdue,
            "personCount": len(people),
            "people": people,
        }

    @classmethod
    def _collect_person_overdue_data_from_local(
        cls,
        db: Session,
        *,
        config: dict[str, Any],
        user_id: int | None = None,
        email: str | None = None,
    ) -> dict[str, Any]:
        """
        基于本地工单数据统计按人聚合的超时记录。

        :param db: 数据库会话。
        :param config: 人员催办配置。
        :param user_id: 可选用户ID过滤。
        :param email: 可选邮箱过滤。
        :return: 统计结果。
        """
        threshold_minutes = max(int(config.get("thresholdMinutes") or 30), 1)
        time_field = cls._resolve_local_person_time_field(config.get("timeField"))
        include_closed = bool(config.get("includeClosed", False))
        closed_status_values = {"closed", "已关闭", "done", "已完成", "resolved", "已解决"}
        target_user = cls._resolve_target_user(db, user_id=user_id, email=email)
        target_email = cls._normalize_email(email or getattr(target_user, "email", ""))
        target_user_id = int(target_user.user_id) if target_user else (user_id or None)
        now = datetime.now()

        rows = db.query(Ticket).filter(Ticket.del_flag == "0").all()
        grouped: dict[str, dict[str, Any]] = {}
        skipped_no_person = 0
        skipped_no_time = 0
        skipped_not_overdue = 0
        overdue_rows = 0

        user_by_id_cache: dict[int, Any] = {}
        feishu_user_cache: dict[str, dict[str, Any] | None] = {}
        app_id, app_secret = cls._resolve_feishu_auth(config)

        for row in rows:
            row_status = str(getattr(row, "status", "") or "").strip()
            if not include_closed and row_status.lower() in closed_status_values:
                continue
            row_user_id = cls._safe_int(getattr(row, "current_assignee_id", None))
            row_person_name = str(getattr(row, "current_assignee_name", "") or "").strip()
            resolved_user = None
            if row_user_id:
                if row_user_id not in user_by_id_cache:
                    user_by_id_cache[row_user_id] = (
                        db.query(SysUser)
                        .filter(SysUser.user_id == row_user_id, SysUser.del_flag == "0", SysUser.status == "0")
                        .first()
                    )
                resolved_user = user_by_id_cache.get(row_user_id)
            if not row_person_name and resolved_user:
                row_person_name = str(
                    getattr(resolved_user, "nick_name", "") or getattr(resolved_user, "user_name", "") or ""
                ).strip()
            if not row_person_name:
                skipped_no_person += 1
                continue

            row_time = cls._parse_datetime_value(getattr(row, time_field, None))
            if not row_time:
                skipped_no_time += 1
                continue
            overdue_minutes = int((now - row_time).total_seconds() // 60)
            if overdue_minutes < threshold_minutes:
                skipped_not_overdue += 1
                continue

            group_key = f"id:{row_user_id}" if row_user_id else f"name:{row_person_name}"
            if group_key not in grouped:
                grouped[group_key] = {
                    "personName": row_person_name,
                    "userId": row_user_id,
                    "userName": getattr(resolved_user, "user_name", None) if resolved_user else None,
                    "nickName": getattr(resolved_user, "nick_name", None) if resolved_user else None,
                    "email": (
                        cls._normalize_email(getattr(resolved_user, "email", "")) or None if resolved_user else None
                    ),
                    "rows": [],
                }
            grouped[group_key]["rows"].append(
                {
                    "recordId": str(getattr(row, "ticket_no", "") or getattr(row, "ticket_id", "") or "").strip(),
                    "ticketNo": str(getattr(row, "ticket_no", "") or "").strip(),
                    # 外部链接保持原语义；平台详情页为独立键 platformDetailUrl
                    # （WEB_BASE_URL 未配置时为空串），两个键各自独立引用，不做兜底替换。
                    "detailUrl": str(getattr(row, "ticket_url", "") or "").strip(),
                    "platformDetailUrl": TicketWebLinkUtil.build_ticket_detail_url(
                        getattr(row, "ticket_id", None)
                    ),
                    # 飞书多维表格记录链接（工单留痕取值，取不到为空串不渲染）
                    "feishuRecordUrl": TicketWebLinkUtil.extract_feishu_record_url(row),
                    "title": str(getattr(row, "title", "") or "-").strip(),
                    "createdAt": row_time.strftime("%Y-%m-%d %H:%M:%S"),
                    "overdueMinutes": overdue_minutes,
                    "fields": {
                        "ticketNo": getattr(row, "ticket_no", None),
                        "status": getattr(row, "status", None),
                        "assigneeName": row_person_name,
                    },
                }
            )
            overdue_rows += 1

        people: list[dict[str, Any]] = []
        active_row_count = (
            sum(len(item.get("rows") or []) for item in grouped.values())
            + skipped_not_overdue
            + skipped_no_person
            + skipped_no_time
        )
        for item in grouped.values():
            person_name = str(item.get("personName") or "").strip()
            user_id_value = cls._safe_int(item.get("userId"))
            user = None
            if user_id_value:
                if user_id_value not in user_by_id_cache:
                    user_by_id_cache[user_id_value] = (
                        db.query(SysUser)
                        .filter(SysUser.user_id == user_id_value, SysUser.del_flag == "0", SysUser.status == "0")
                        .first()
                    )
                user = user_by_id_cache.get(user_id_value)
            if not user and person_name:
                user = cls._resolve_sys_user_by_name(db, person_name)
            user_id_value = int(user.user_id) if user else user_id_value
            if target_user_id and user_id_value != target_user_id:
                continue

            user_email = cls._normalize_email(getattr(user, "email", "") if user else item.get("email"))
            if target_email and user_email != target_email:
                continue

            feishu_user = None
            if user_email and app_id and app_secret:
                if user_email not in feishu_user_cache:
                    feishu_user_cache[user_email] = cls.query_feishu_user_by_email(
                        app_id=app_id,
                        app_secret=app_secret,
                        email=user_email,
                    )
                feishu_user = feishu_user_cache.get(user_email)

            person_rows = item.get("rows") if isinstance(item.get("rows"), list) else []
            people.append(
                {
                    "personName": person_name or "-",
                    "userId": user_id_value,
                    "userName": getattr(user, "user_name", None) if user else item.get("userName"),
                    "nickName": getattr(user, "nick_name", None) if user else item.get("nickName"),
                    "email": user_email or None,
                    "feishuUser": feishu_user,
                    "overdueCount": len(person_rows),
                    "rows": sorted(person_rows, key=lambda row_item: row_item.get("overdueMinutes", 0), reverse=True),
                }
            )

        people.sort(key=lambda item: item.get("overdueCount") or 0, reverse=True)
        return {
            "dataSource": cls.PERSON_DATA_SOURCE_LOCAL,
            "timeField": time_field,
            "thresholdMinutes": threshold_minutes,
            "totalRecordCount": active_row_count if not include_closed else len(rows),
            "overdueRecordCount": overdue_rows,
            "skippedNoPersonCount": skipped_no_person,
            "skippedNoTimeCount": skipped_no_time,
            "skippedNotOverdueCount": skipped_not_overdue,
            "personCount": len(people),
            "people": people,
        }

    @classmethod
    def _collect_person_overdue_flat_rows_from_local(
        cls,
        db: Session,
        *,
        config: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """
        收集本地超时工单的平铺清单（不按人聚合），供催办圈人规则 / 固定收件人模式使用。

        过滤口径与 _collect_person_overdue_data_from_local 一致：
        阈值（thresholdMinutes）、本地时间字段（timeField）、是否包含关闭态（includeClosed）。
        每行附带 ticket ORM 对象，供规则条件表达式求值。

        :param db: 数据库会话。
        :param config: 人员催办配置。
        :return: 平铺行列表，每行含 ticket 对象与展示字段。
        """
        threshold_minutes = max(int(config.get("thresholdMinutes") or 30), 1)
        time_field = cls._resolve_local_person_time_field(config.get("timeField"))
        include_closed = bool(config.get("includeClosed", False))
        closed_status_values = {"closed", "已关闭", "done", "已完成", "resolved", "已解决"}
        now = datetime.now()

        rows = db.query(Ticket).filter(Ticket.del_flag == "0").all()
        flat_rows: list[dict[str, Any]] = []
        for row in rows:
            row_status = str(getattr(row, "status", "") or "").strip()
            if not include_closed and row_status.lower() in closed_status_values:
                continue
            row_time = cls._parse_datetime_value(getattr(row, time_field, None))
            if not row_time:
                continue
            overdue_minutes = int((now - row_time).total_seconds() // 60)
            if overdue_minutes < threshold_minutes:
                continue
            flat_rows.append(
                {
                    "ticket": row,
                    "ticketNo": str(getattr(row, "ticket_no", "") or "").strip(),
                    # 外部链接保持原语义；平台详情页为独立键 platformDetailUrl
                    # （WEB_BASE_URL 未配置时为空串），两个键各自独立引用，不做兜底替换。
                    "detailUrl": str(getattr(row, "ticket_url", "") or "").strip(),
                    "platformDetailUrl": TicketWebLinkUtil.build_ticket_detail_url(
                        getattr(row, "ticket_id", None)
                    ),
                    # 飞书多维表格记录链接（工单留痕取值，取不到为空串不渲染）
                    "feishuRecordUrl": TicketWebLinkUtil.extract_feishu_record_url(row),
                    "title": str(getattr(row, "title", "") or "-").strip(),
                    "createdAt": row_time.strftime("%Y-%m-%d %H:%M:%S"),
                    "overdueMinutes": overdue_minutes,
                }
            )
        flat_rows.sort(key=lambda item: item.get("overdueMinutes", 0), reverse=True)
        return flat_rows

    @classmethod
    def preview_person_overdue_statistics(
        cls,
        db: Session,
        *,
        config: dict[str, Any],
        user_id: int | None = None,
        email: str | None = None,
    ) -> dict[str, Any]:
        """
        预览按人聚合的催办统计。

        :param db: 数据库会话。
        :param config: 人员催办配置。
        :param user_id: 可选用户ID过滤。
        :param email: 可选邮箱过滤。
        :return: 统计结果。
        """
        logger.info(
            f"开始预览人员催办统计: user_id={user_id or '-'}, email={email or '-'}, "
            f"enabled={bool(config.get('enabled'))}, "
            f"data_source={cls._normalize_person_data_source(config.get('dataSource'))}"
        )
        config_errors = cls._validate_person_reminder_config(config)
        if config_errors:
            skip_reason = "；".join(config_errors)
            logger.warning(
                f"人员催办统计预览跳过: user_id={user_id or '-'}, email={email or '-'}, reason={skip_reason}"
            )
            return cls._build_person_reminder_skipped_result(
                config=config,
                skip_reason=skip_reason,
                config_errors=config_errors,
            )
        result = cls._collect_person_overdue_data(db, config=config, user_id=user_id, email=email)
        logger.info(
            f"人员催办统计完成: person_count={result.get('personCount')}, "
            f"overdue_record_count={result.get('overdueRecordCount')}"
        )
        return result

    @classmethod
    def run_person_overdue_reminder(
        cls,
        db: Session,
        *,
        config: dict[str, Any],
        trigger_source: str,
        user_id: int | None = None,
        email: str | None = None,
        is_all: bool = False,
    ) -> dict[str, Any]:
        """
        执行按人催办通知。

        :param db: 数据库会话。
        :param config: 人员催办配置。
        :param trigger_source: 触发来源，如 scheduler/manual。
        :param user_id: 可选用户ID过滤。
        :param email: 可选邮箱过滤。
        :param is_all: 是否通知所有人
        :return: 执行结果摘要。
        """
        if not bool(config.get("enabled")):
            logger.info(f"人员催办通知跳过: enabled=false, trigger={trigger_source}")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "人员催办开关未启用"}
        logger.info(
            "人员催办通知开始执行: "
            f"trigger={trigger_source}, data_source={cls._normalize_person_data_source(config.get('dataSource'))}, "
            f"user_id={user_id or '-'}, email={email or '-'}"
        )

        send_mode = cls._normalize_send_mode(config.get("sendMode"))
        push_ids = cls._normalize_push_ids(config.get("pushIds"))
        app_id, app_secret = cls._resolve_feishu_auth(config)
        require_push_channel = send_mode in {cls.SEND_MODE_PUSH_CONFIG, cls.SEND_MODE_HYBRID}
        require_feishu_app = send_mode in {cls.SEND_MODE_FEISHU_APP, cls.SEND_MODE_HYBRID}
        enable_push_channel = require_push_channel and bool(push_ids)
        enable_feishu_app = require_feishu_app and bool(app_id and app_secret)
        if send_mode == cls.SEND_MODE_PUSH_CONFIG and not enable_push_channel:
            logger.info(f"人员催办通知跳过: send_mode={send_mode}, pushIds 为空, trigger={trigger_source}")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "未配置催办推送渠道"}
        if send_mode == cls.SEND_MODE_FEISHU_APP and not enable_feishu_app:
            logger.info(f"人员催办通知跳过: send_mode={send_mode}, 飞书凭证缺失, trigger={trigger_source}")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "飞书应用凭证未配置"}
        if send_mode == cls.SEND_MODE_HYBRID and not (enable_push_channel or enable_feishu_app):
            logger.info(f"人员催办通知跳过: send_mode={send_mode}, 推送与应用配置都不可用, trigger={trigger_source}")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "未配置可用的催办发送渠道"}
        if send_mode == cls.SEND_MODE_HYBRID and not enable_push_channel:
            logger.warning(
                f"人员催办通知降级: send_mode=hybrid, pushIds 为空，仅使用飞书应用发送, trigger={trigger_source}"
            )
        if send_mode == cls.SEND_MODE_HYBRID and not enable_feishu_app:
            logger.warning(
                f"人员催办通知降级: send_mode=hybrid, 飞书凭证缺失，仅使用推送配置发送, trigger={trigger_source}"
            )

        config_errors = cls._validate_person_reminder_config(config)
        if config_errors:
            skip_reason = "；".join(config_errors)
            logger.warning(
                f"人员催办通知跳过: trigger={trigger_source}, user_id={user_id or '-'}, "
                f"email={email or '-'}, reason={skip_reason}"
            )
            return cls._build_person_reminder_skipped_result(
                config=config,
                skip_reason=skip_reason,
                config_errors=config_errors,
                trigger_source=trigger_source,
            )

        summary = cls._collect_person_overdue_data(db, config=config, user_id=user_id, email=email, all=is_all)
        message_template = str(config.get("messageTemplate") or "").strip() or cls.DEFAULT_PERSON_TEMPLATE
        rows_markdown_template = str(config.get("rowsMarkdownTemplate") or "").strip()
        max_rows_per_person = max(int(config.get("maxRowsPerPerson") or 20), 1)

        # 固定收件人直发模式：receivers 非空时催办清单整单发给这些收件人，不再按数据中的人员圈定。
        direct_receivers = config.get("receivers") if isinstance(config.get("receivers"), list) else []
        if direct_receivers:
            return cls._send_person_reminder_to_receivers(
                db,
                config=config,
                trigger_source=trigger_source,
                receivers=direct_receivers,
                message_template=message_template,
                rows_markdown_template=rows_markdown_template,
                max_rows_per_person=max_rows_per_person,
                summary=summary,
                send_mode=send_mode,
                push_ids=push_ids,
                enable_push_channel=enable_push_channel,
                enable_feishu_app=enable_feishu_app,
                app_id=app_id,
                app_secret=app_secret,
            )

        # 圈人规则模式：逐条超时工单求值 receiverRules（第一条命中），
        # 按"规则解析出的收件人"聚合其名下工单后发送；规则未覆盖的工单回退按人聚合结果。
        circle_mode = str(config.get("circleMode") or "person").strip().lower()
        receiver_rules = config.get("receiverRules") if isinstance(config.get("receiverRules"), list) else []
        if circle_mode == "rule" and receiver_rules:
            return cls._send_person_reminder_by_receiver_rules(
                db,
                config=config,
                trigger_source=trigger_source,
                receiver_rules=receiver_rules,
                message_template=message_template,
                rows_markdown_template=rows_markdown_template,
                max_rows_per_person=max_rows_per_person,
                summary=summary,
                send_mode=send_mode,
                push_ids=push_ids,
                enable_push_channel=enable_push_channel,
                enable_feishu_app=enable_feishu_app,
                app_id=app_id,
                app_secret=app_secret,
            )

        sent_people = 0
        sent_push_count = 0
        sent_private_count = 0
        skipped_people = 0
        skipped_private_count = 0
        person_results: list[dict[str, Any]] = []
        for person in summary.get("people") or []:
            overdue_count = int(person.get("overdueCount") or 0)
            if overdue_count <= 0:
                skipped_people += 1
                continue
            rows = person.get("rows") if isinstance(person.get("rows"), list) else []
            rows_markdown = cls._build_rows_markdown_with_template(
                rows,
                max_rows_per_person,
                rows_markdown_template,
            )
            variables = {
                "person_name": person.get("personName") or "-",
                "threshold_minutes": summary.get("thresholdMinutes") or 0,
                "overdue_count": overdue_count,
                "rows_markdown": rows_markdown,
                "now_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "email": person.get("email") or "-",
            }
            content = cls._render_template(message_template, variables, cls.DEFAULT_PERSON_TEMPLATE)
            feishu_user = person.get("feishuUser") if isinstance(person.get("feishuUser"), dict) else {}
            open_id = str(feishu_user.get("openId") or "").strip()
            at_user_ids = [open_id] if open_id else None
            push_success_count = 0
            if enable_push_channel:
                push_success_count = cls._send_push_messages(
                    db,
                    push_ids=push_ids,
                    content=content,
                    at_user_ids=at_user_ids,
                )
            private_success_count = 0
            person_email = cls._normalize_email(person.get("email"))
            if enable_feishu_app:
                logger.info(f"推送：{person_email}   --  {content}")

                if person_email:
                    private_success_count = cls._send_feishu_text_messages(
                        app_id=app_id,
                        app_secret=app_secret,
                        receive_id_type="email",
                        receive_ids=[person_email],
                        content=content,
                    )
                else:
                    skipped_private_count += 1
            sent_people += 1
            sent_push_count += push_success_count
            sent_private_count += private_success_count
            person_results.append(
                {
                    "personName": person.get("personName"),
                    "email": person.get("email"),
                    "overdueCount": overdue_count,
                    "pushSuccessCount": push_success_count,
                    "privateSuccessCount": private_success_count,
                    "atOpenId": open_id or None,
                }
            )
            logger.info(
                f"人员催办发送完成: person={person.get('personName')}, overdue={overdue_count}, "
                f"push_success={push_success_count}, private_success={private_success_count}, "
                f"send_mode={send_mode}, trigger={trigger_source}"
            )

        return {
            "triggerSource": trigger_source,
            "skipped": False,
            "sendMode": send_mode,
            "personCount": summary.get("personCount"),
            "sentPeople": sent_people,
            "sentPushCount": sent_push_count,
            "sentPrivateCount": sent_private_count,
            "skippedPeople": skipped_people,
            "skippedPrivateCount": skipped_private_count,
            "statSummary": summary,
            "personResults": person_results,
        }

    @classmethod
    def list_push_options(cls, db: Session) -> list[dict[str, Any]]:
        """
        查询可用推送配置下拉选项。

        :param db: 数据库会话。
        :return: 推送配置选项。
        """
        rows = db.query(PushTarget).filter(PushTarget.allow_push == 1).order_by(PushTarget.create_time.desc()).all()
        return [
            {
                "pushId": row.push_id,
                "name": row.name,
                "type": row.type,
                "allowPush": row.allow_push,
                "label": f"{row.name}（{row.push_id}）",
            }
            for row in rows
        ]

    @classmethod
    def _build_group_ticket_variables(
        cls,
        ticket: Ticket,
        sync_summary: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        构建群推送模板变量。

        :param ticket: 工单对象。
        :param sync_summary: 同步摘要信息。
        :return: 模板变量字典。
        """
        sync_data = sync_summary if isinstance(sync_summary, dict) else {}
        extra_data = dict(ticket.extra_data or {}) if isinstance(ticket.extra_data, dict) else {}
        external_sync = extra_data.get("external_sync") if isinstance(extra_data.get("external_sync"), dict) else {}
        source_snapshot = external_sync.get("source") if isinstance(external_sync.get("source"), dict) else {}
        external_field_mapping = (
            extra_data.get("external_field_mapping")
            if isinstance(extra_data.get("external_field_mapping"), dict)
            else {}
        )
        description = str(ticket.description or "").strip()
        if len(description) > 200:
            description = f"{description[:200]}..."
        ticket_url = (
            str(getattr(ticket, "ticket_url", "") or "").strip()
            or str(sync_data.get("ticketUrl") or sync_data.get("sourceRecordUrl") or "").strip()
        )
        store_id = str(source_snapshot.get("storeId") or "").strip()
        store_name = str(source_snapshot.get("storeName") or "").strip()
        raw_store_info = str(external_field_mapping.get("ticketStore") or "").strip()
        if store_name and store_id:
            store_info = f"{store_name}({store_id})"
        elif store_name:
            store_info = store_name
        elif store_id:
            store_info = store_id
        else:
            store_info = raw_store_info
        reporter_name = str(ticket.reporter_name or "").strip()
        first_line_assignee_name = str(getattr(ticket, "first_line_assignee_name", "") or "").strip()
        internal_owner_name = str(getattr(ticket, "internal_owner_name", "") or "").strip()
        current_assignee_name = str(getattr(ticket, "current_assignee_name", "") or "").strip()
        display_assignee_name = current_assignee_name or internal_owner_name
        # 取一次复用双键，避免工具方法内"无值"日志重复输出两条
        feishu_record_url = TicketWebLinkUtil.extract_feishu_record_url(ticket)
        return {
            "ticket_id": ticket.ticket_id,
            "ticket_no": ticket.ticket_no or "-",
            "ticket_title": ticket.title or "-",
            "project_name": ticket.merchant_name or "-",
            "module_name": ticket.module_name or "-",
            "ticket_status": ticket.status or "-",
            "reporter_name": reporter_name or "-",
            "reporterName": reporter_name or "-",
            "first_line_assignee_name": first_line_assignee_name or "-",
            "firstLineAssigneeName": first_line_assignee_name or "-",
            "assignee_name": display_assignee_name or "-",
            "current_assignee_name": display_assignee_name or "-",
            "currentAssigneeName": display_assignee_name or "-",
            "raw_assignee_name": current_assignee_name or "-",
            "rawCurrentAssigneeName": current_assignee_name or "-",
            "internal_owner_name": internal_owner_name or "-",
            "internalOwnerName": internal_owner_name or "-",
            "customer_priority": ticket.customer_priority or "-",
            "internal_priority": ticket.internal_priority or "-",
            "source": ticket.source or "-",
            "store_info": store_info or "-",
            "storeInfo": store_info or "-",
            "store_id": store_id or "-",
            "store_name": store_name or "-",
            "description": description or "-",
            # 外部链接保持原语义（ticket_url 不做平台链接替换）；平台详情页为独立变量
            # platformTicketUrl（WEB_BASE_URL 未配置时为空串），两个变量各自独立引用。
            "ticket_url": ticket_url or "-",
            "ticketUrl": ticket_url or "-",
            # 飞书多维表格记录链接（bitable 拉取/SN 回写留痕取值，取不到为空串不报错）
            "feishu_record_url": feishu_record_url,
            "feishuRecordUrl": feishu_record_url,
            "platform_ticket_url": TicketWebLinkUtil.build_ticket_detail_url(ticket.ticket_id),
            "platformTicketUrl": TicketWebLinkUtil.build_ticket_detail_url(ticket.ticket_id),
            "sync_revision": sync_data.get("revision") or "-",
            "sync_source_system": sync_data.get("sourceSystem") or "-",
            "sync_source_record_url": sync_data.get("sourceRecordUrl") or "-",
            "sync_status": sync_data.get("status") or "-",
            "update_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }

    @classmethod
    def send_group_message_for_ticket(
        cls,
        db: Session,
        *,
        ticket: Ticket,
        group_config: dict[str, Any],
        scene: str,
        manual_trigger: bool = False,
        override_push_ids: list[int] | None = None,
        override_chat_ids: list[str] | None = None,
        override_template: str | None = None,
        sync_summary: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        按工单发送群消息通知。

        :param db: 数据库会话。
        :param ticket: 工单对象。
        :param group_config: 群推送配置。
        :param scene: 触发场景，支持 external_sync/remote_pull/manual。
        :param manual_trigger: 是否手动触发。
        :param override_push_ids: 手动触发时覆盖推送ID。
        :param override_chat_ids: 手动触发时覆盖群 chat_id。
        :param override_template: 手动触发时覆盖消息模板。
        :param sync_summary: 同步摘要信息。
        :return: 推送结果摘要。
        """
        enabled = bool(group_config.get("enabled"))
        if not enabled:
            logger.info(f"群推送跳过: enabled=false, scene={scene}, ticket_no={ticket.ticket_no}")
            return {"skipped": True, "skipReason": "群推送开关未启用", "scene": scene}

        if not manual_trigger:
            # 场景开关拦截必须打工单号：AI 终态等异步回调链路只有这里的日志可定位跳过原因。
            if scene == "external_sync" and not bool(group_config.get("sendAfterExternalSync")):
                logger.info(
                    f"群推送跳过: sendAfterExternalSync=false, scene={scene}, ticket_no={ticket.ticket_no}"
                )
                return {"skipped": True, "skipReason": "外部同步后群推送未启用", "scene": scene}
            if scene == "remote_pull" and not bool(group_config.get("sendAfterRemotePull")):
                logger.info(
                    f"群推送跳过: sendAfterRemotePull=false, scene={scene}, ticket_no={ticket.ticket_no}"
                )
                return {"skipped": True, "skipReason": "远端拉取后群推送未启用", "scene": scene}
        send_mode = cls._normalize_send_mode(group_config.get("sendMode"))
        app_id, app_secret = cls._resolve_feishu_auth(group_config)
        ticket_priority = cls._resolve_priority_from_ticket(ticket)
        # 条件路由需要 status_name 引用工作流状态显示名；实时查工作流，
        # 与推送条件（should_skip_auto_group_push_by_condition）取值口径一致。
        from modules.ticket.dao.ticket_dao import TicketDao

        workflow_status = TicketDao.get_workflow_status_by_code_sync(db, str(ticket.status or "").strip())
        route_status_name = str(getattr(workflow_status, "name", "") or "").strip()
        push_ids, chat_ids, route_info = cls._resolve_group_route_targets(
            group_config=group_config,
            ticket_priority=ticket_priority,
            override_push_ids=override_push_ids,
            override_chat_ids=override_chat_ids,
            ticket=ticket,
            status_name=route_status_name,
        )
        configured_routes = (
            group_config.get("priorityRoutes") if isinstance(group_config.get("priorityRoutes"), list) else []
        )
        if configured_routes and not route_info.get("matchedRoute"):
            route_priorities: list[list[str]] = []
            for route in configured_routes:
                if not isinstance(route, dict):
                    continue
                priorities = route.get("priorities")
                if isinstance(priorities, list):
                    normalized_route_priorities = [cls._normalize_priority(item) for item in priorities]
                elif isinstance(priorities, str):
                    normalized_route_priorities = [cls._normalize_priority(item) for item in priorities.split(",")]
                else:
                    normalized_route_priorities = []
                normalized_route_priorities = [item for item in normalized_route_priorities if item]
                if normalized_route_priorities:
                    route_priorities.append(normalized_route_priorities)
            logger.warning(
                f"群推送优先级路由未命中，将回退默认目标: "
                f"ticket_no={ticket.ticket_no}, scene={scene}, resolved_priority={ticket_priority or '-'}, "
                f"route_priorities={route_priorities}, fallback_push_ids={push_ids}, fallback_chat_ids={chat_ids}"
            )

        require_push_channel = send_mode in {cls.SEND_MODE_PUSH_CONFIG, cls.SEND_MODE_HYBRID}
        require_feishu_app = send_mode in {cls.SEND_MODE_FEISHU_APP, cls.SEND_MODE_HYBRID}
        enable_push_channel = require_push_channel and bool(push_ids)
        enable_feishu_app = require_feishu_app and bool(chat_ids and app_id and app_secret)
        if send_mode == cls.SEND_MODE_PUSH_CONFIG and not enable_push_channel:
            logger.info(f"群推送跳过: send_mode={send_mode}, pushIds 为空, ticket_no={ticket.ticket_no}")
            return {"skipped": True, "skipReason": "未配置群推送渠道", "scene": scene}
        if send_mode == cls.SEND_MODE_FEISHU_APP and not chat_ids:
            logger.info(f"群推送跳过: send_mode={send_mode}, appChatIds 为空, ticket_no={ticket.ticket_no}")
            return {"skipped": True, "skipReason": "未配置群 chat_id", "scene": scene}
        if send_mode == cls.SEND_MODE_FEISHU_APP and (not app_id or not app_secret):
            logger.info(f"群推送跳过: send_mode={send_mode}, 飞书凭证缺失, ticket_no={ticket.ticket_no}")
            return {"skipped": True, "skipReason": "飞书应用凭证未配置", "scene": scene}
        if send_mode == cls.SEND_MODE_HYBRID and not (enable_push_channel or enable_feishu_app):
            logger.info(f"群推送跳过: send_mode={send_mode}, 推送与应用配置都不可用, ticket_no={ticket.ticket_no}")
            return {"skipped": True, "skipReason": "未配置可用的群推送渠道", "scene": scene}
        if send_mode == cls.SEND_MODE_HYBRID and not enable_push_channel:
            logger.warning(f"群推送降级: ticket_no={ticket.ticket_no}, send_mode=hybrid, pushIds 为空，仅应用身份发送")
        if send_mode == cls.SEND_MODE_HYBRID and not enable_feishu_app:
            logger.warning(
                f"群推送降级: ticket_no={ticket.ticket_no}, send_mode=hybrid, 应用 chat_id/凭证不可用，仅推送配置发送"
            )

        message_template = str(override_template or "").strip()
        if not message_template:
            manual_template = str(group_config.get("manualTemplate") or "").strip()
            default_template = str(group_config.get("template") or "").strip()
            message_template = manual_template if manual_trigger and manual_template else default_template

        template_variables = cls._build_group_ticket_variables(ticket, sync_summary=sync_summary)
        # 圈人规则优先（同步链）：规则命中用规则结果决定 ${mention_at}；
        # 四角色始终解析（同批邮箱走短 TTL 缓存不重复外呼），保证
        # ${report_at}/${first_line_at}/${assignee_at} 等单角色变量不受规则命中影响。
        legacy_open_ids, legacy_targets = cls._resolve_group_mention_open_ids(
            db,
            ticket=ticket,
            app_id=app_id,
            app_secret=app_secret,
        )
        rule_open_ids, rule_targets, rule_hit = cls._resolve_group_mention_by_rules_or_legacy(
            db,
            ticket=ticket,
            group_config=group_config,
            app_id=app_id,
            app_secret=app_secret,
            legacy_open_ids=legacy_open_ids,
            legacy_targets=legacy_targets,
        )
        template_variables.update(
            cls._build_group_mention_template_variables(rule_targets, legacy_targets=legacy_targets)
        )
        mention_open_ids = rule_open_ids
        mention_targets = rule_targets
        if rule_hit:
            logger.info(
                f"群推送圈人变量口径: ticket_no={ticket.ticket_no}, "
                f"mention=规则结果({len(rule_open_ids)}人), 单角色变量=四角色结果({len(legacy_open_ids)}人)"
            )
        content = cls._render_template(message_template, template_variables, cls.DEFAULT_GROUP_TEMPLATE)
        content_has_explicit_mentions = "<at user_id=" in content
        logger.info(
            f"群推送消息内容: ticket_no={ticket.ticket_no}, scene={scene}, "
            f"send_mode={send_mode}, push_ids={push_ids}, chat_ids={chat_ids}, "
            f"mention_targets={mention_targets}, content={content}"
        )
        push_success_count = 0
        if enable_push_channel:
            push_success_count = cls._send_push_messages(
                db,
                push_ids=push_ids,
                content=content,
                at_user_ids=None if content_has_explicit_mentions else mention_open_ids or None,
            )
        app_success_count = 0
        feishu_message_refs: list[dict[str, Any]] = []
        if enable_feishu_app:
            feishu_message_refs = cls._send_feishu_text_messages_with_details(
                app_id=app_id,
                app_secret=app_secret,
                receive_id_type="chat_id",
                receive_ids=chat_ids,
                content=content,
                mention_open_ids=None if content_has_explicit_mentions else mention_open_ids,
            )
            app_success_count = len(feishu_message_refs)
        logger.info(
            f"群推送发送完成: ticket_no={ticket.ticket_no}, scene={scene}, "
            f"ticket_priority={ticket_priority or '-'}, push_success_count={push_success_count}, "
            f"app_success_count={app_success_count}, send_mode={send_mode}, "
            f"mention_count={len(mention_open_ids)}"
        )
        return {
            "skipped": False,
            "scene": scene,
            "ticketNo": ticket.ticket_no,
            "ticketPriority": ticket_priority or None,
            "sendMode": send_mode,
            "routeInfo": route_info,
            "pushCount": len(push_ids),
            "pushSuccessCount": push_success_count,
            "chatCount": len(chat_ids),
            "chatSuccessCount": app_success_count,
            "feishuMessageRefs": feishu_message_refs,
            "mentionOpenIds": mention_open_ids,
            "mentionTargets": mention_targets,
            "templateVariables": template_variables,
        }

    @classmethod
    def _collect_ticket_summary(
        cls,
        db: Session,
        *,
        config: dict[str, Any],
        start_time: datetime,
        end_time: datetime,
        time_field: str,
        include_closed: bool,
    ) -> dict[str, Any]:
        """
        在指定时间窗口内统计工单状态/分类/优先级数量（支持本地与多维表格）。

        :param db: 数据库会话。
        :param config: 汇总统计配置。
        :param start_time: 统计开始时间。
        :param end_time: 统计结束时间。
        :param time_field: 时间字段。
        :param include_closed: 是否包含已关闭工单。
        :return: 统计结果摘要。
        """
        data_source = cls._normalize_summary_data_source(config.get("dataSource"))
        if data_source == cls.SUMMARY_DATA_SOURCE_BITABLE:
            return cls._collect_ticket_summary_from_bitable(
                config=config,
                start_time=start_time,
                end_time=end_time,
                include_closed=include_closed,
            )
        return cls._collect_ticket_summary_from_local(
            db,
            start_time=start_time,
            end_time=end_time,
            time_field=time_field,
            include_closed=include_closed,
        )

    @classmethod
    def _collect_ticket_summary_from_local(
        cls,
        db: Session,
        *,
        start_time: datetime,
        end_time: datetime,
        time_field: str,
        include_closed: bool,
    ) -> dict[str, Any]:
        """
        使用本地工单数据统计状态/分类/优先级。

        :param db: 数据库会话。
        :param start_time: 统计开始时间。
        :param end_time: 统计结束时间。
        :param time_field: 本地工单时间字段。
        :param include_closed: 是否包含关闭态。
        :return: 统计结果摘要。
        """
        normalized_time_field = cls._resolve_summary_time_field(time_field)
        time_column = getattr(Ticket, normalized_time_field, Ticket.create_time)
        query = db.query(Ticket).filter(Ticket.del_flag == "0", time_column >= start_time, time_column <= end_time)
        if not include_closed:
            query = query.filter(~Ticket.status.in_(["CLOSED", "closed", "已关闭"]))
        rows = query.all()

        status_counter: dict[str, int] = {}
        category_counter: dict[str, int] = {}
        priority_counter: dict[str, int] = {}
        for row in rows:
            status_value = str(getattr(row, "status", "") or "").strip() or "未知状态"
            category_value = str(getattr(row, "category_name", "") or "").strip() or "未分类"
            priority_value = cls._resolve_priority_from_ticket(row) or "未知优先级"
            status_counter[status_value] = status_counter.get(status_value, 0) + 1
            category_counter[category_value] = category_counter.get(category_value, 0) + 1
            priority_counter[priority_value] = priority_counter.get(priority_value, 0) + 1

        return {
            "dataSource": cls.SUMMARY_DATA_SOURCE_LOCAL,
            "timeField": normalized_time_field,
            "startTime": start_time.strftime("%Y-%m-%d %H:%M:%S"),
            "endTime": end_time.strftime("%Y-%m-%d %H:%M:%S"),
            "totalCount": len(rows),
            "sourceRecordCount": len(rows),
            "skippedNoTimeCount": 0,
            "skippedOutOfRangeCount": 0,
            "skippedClosedCount": 0,
            "statusCounter": status_counter,
            "categoryCounter": category_counter,
            "priorityCounter": priority_counter,
        }

    @classmethod
    def _collect_ticket_summary_from_bitable(
        cls,
        *,
        config: dict[str, Any],
        start_time: datetime,
        end_time: datetime,
        include_closed: bool,
    ) -> dict[str, Any]:
        """
        使用飞书多维表格数据统计状态/分类/优先级。

        :param config: 汇总统计配置。
        :param start_time: 统计开始时间。
        :param end_time: 统计结束时间。
        :param include_closed: 是否包含关闭态。
        :return: 统计结果摘要。
        """
        status_field = str(config.get("statusField") or "状态").strip() or "状态"
        category_field = str(config.get("categoryField") or "分类").strip() or "分类"
        priority_field = str(config.get("priorityField") or "优先级").strip() or "优先级"
        time_field = cls._resolve_bitable_summary_time_field(config.get("bitableTimeField"))
        records = cls.query_bitable_records(config)

        status_counter: dict[str, int] = {}
        category_counter: dict[str, int] = {}
        priority_counter: dict[str, int] = {}
        skipped_no_time = 0
        skipped_out_of_range = 0
        skipped_closed = 0
        included_count = 0

        for record in records:
            fields = record.get("fields") if isinstance(record.get("fields"), dict) else {}
            record_time = cls._extract_record_time(record, time_field)
            if not record_time:
                skipped_no_time += 1
                continue
            if record_time < start_time or record_time > end_time:
                skipped_out_of_range += 1
                continue

            status_value = cls._normalize_summary_counter_label(fields.get(status_field)) or "未知状态"
            if not include_closed and cls._is_closed_status_value(status_value):
                skipped_closed += 1
                continue
            category_value = cls._normalize_summary_counter_label(fields.get(category_field)) or "未分类"
            priority_value = (
                cls._normalize_priority(cls._normalize_summary_counter_label(fields.get(priority_field)))
                or "未知优先级"
            )
            status_counter[status_value] = status_counter.get(status_value, 0) + 1
            category_counter[category_value] = category_counter.get(category_value, 0) + 1
            priority_counter[priority_value] = priority_counter.get(priority_value, 0) + 1
            included_count += 1

        return {
            "dataSource": cls.SUMMARY_DATA_SOURCE_BITABLE,
            "timeField": time_field or "created_time",
            "startTime": start_time.strftime("%Y-%m-%d %H:%M:%S"),
            "endTime": end_time.strftime("%Y-%m-%d %H:%M:%S"),
            "totalCount": included_count,
            "sourceRecordCount": len(records),
            "skippedNoTimeCount": skipped_no_time,
            "skippedOutOfRangeCount": skipped_out_of_range,
            "skippedClosedCount": skipped_closed,
            "statusCounter": status_counter,
            "categoryCounter": category_counter,
            "priorityCounter": priority_counter,
        }

    @classmethod
    def _build_summary_ai_user_prompt(cls, summary: dict[str, Any]) -> str:
        """
        构建汇总统计 AI 解读的用户提示词。

        :param summary: 汇总统计结果。
        :return: 用户提示词文本。
        """
        summary_json = json.dumps(summary or {}, ensure_ascii=False, separators=(",", ":"), default=str)
        return (
            "请基于以下工单汇总统计结果给出简洁解读。\n"
            "要求：\n"
            "1) 总结核心问题和变化趋势；\n"
            "2) 给出1-3条可执行建议；\n"
            "3) 输出纯文本，不要Markdown列表编号。\n\n"
            f"统计数据：{summary_json}"
        )

    @classmethod
    def _build_summary_ai_text(
        cls,
        db: Session,
        *,
        config: dict[str, Any],
        summary: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        """
        调用轻量 AI 生成汇总统计解读。

        :param db: 数据库会话。
        :param config: 汇总统计配置。
        :param summary: 汇总统计结果。
        :return: (AI解读文本, 元信息)。
        """
        if not bool(config.get("aiEnabled")):
            return "", {"skipped": True, "skipReason": "aiEnabled=false"}
        provider_code = str(config.get("aiProviderCode") or "").strip()
        prompt_code = str(config.get("aiPromptCode") or "").strip()
        if not provider_code or not prompt_code:
            return "", {
                "skipped": True,
                "skipReason": "未配置 aiProviderCode 或 aiPromptCode",
                "providerCode": provider_code,
                "promptCode": prompt_code,
            }

        provider = AiProviderDao.get_ai_provider_by_code(db, provider_code)
        if not provider or not bool(getattr(provider, "enabled", True)):
            return "", {
                "skipped": True,
                "skipReason": "Provider不存在或已停用",
                "providerCode": provider_code,
                "promptCode": prompt_code,
            }

        prompt_templates = AiPromptTemplateService.get_prompt_template_texts_by_codes(db, [prompt_code])
        if not prompt_templates:
            return "", {
                "skipped": True,
                "skipReason": "提示词模板不存在或未启用",
                "providerCode": provider_code,
                "promptCode": prompt_code,
            }
        prompt_template = prompt_templates[0]
        system_prompt = AiPromptTemplateService.render_prompt_text(
            prompt_template.get("promptContent") or "",
            {
                "start_time": summary.get("startTime"),
                "end_time": summary.get("endTime"),
                "total_count": summary.get("totalCount"),
                "data_source": summary.get("dataSource"),
                "summary_json": json.dumps(summary or {}, ensure_ascii=False, default=str),
            },
        )
        user_prompt = cls._build_summary_ai_user_prompt(summary)
        try:
            ai_text = TicketLightAiService._call_model_api(
                provider=provider,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=0.2,
            )
            return str(ai_text or "").strip(), {
                "skipped": False,
                "providerCode": provider_code,
                "promptCode": prompt_code,
            }
        except Exception as exc:
            logger.warning(f"工单汇总AI解读失败: provider={provider_code}, prompt={prompt_code}, error={exc}")
            return "", {
                "skipped": True,
                "providerCode": provider_code,
                "promptCode": prompt_code,
                "error": str(exc),
            }

    @classmethod
    def run_ticket_summary_report(
        cls,
        db: Session,
        *,
        config: dict[str, Any],
        trigger_source: str,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
    ) -> dict[str, Any]:
        """
        执行工单汇总统计通知。

        :param db: 数据库会话。
        :param config: 汇总通知配置。
        :param trigger_source: 触发来源（scheduler/manual）。
        :param start_time: 可选统计开始时间。
        :param end_time: 可选统计结束时间。
        :return: 发送结果摘要。
        """
        if not bool(config.get("enabled")):
            logger.info(f"工单汇总通知跳过: enabled=false, trigger={trigger_source}")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "汇总通知开关未启用"}

        data_source = cls._normalize_summary_data_source(config.get("dataSource"))
        config_errors = cls._validate_summary_report_config(config)
        if config_errors:
            skip_reason = "；".join(config_errors)
            logger.warning(
                f"工单汇总通知跳过: trigger={trigger_source}, data_source={data_source}, reason={skip_reason}"
            )
            return {
                "triggerSource": trigger_source,
                "skipped": True,
                "skipReason": skip_reason,
                "configErrors": config_errors,
                "dataSource": data_source,
            }

        time_field = cls._resolve_summary_time_field(config.get("timeField"))
        include_closed = bool(config.get("includeClosed", True))
        now = datetime.now()
        resolved_end_time = end_time
        if resolved_end_time is None:
            resolved_end_time = cls._parse_datetime_value(config.get("endTime"))
        if resolved_end_time is None:
            end_delay_minutes = max(cls._safe_int(config.get("endDelayMinutes")) or 0, 0)
            resolved_end_time = now - timedelta(minutes=end_delay_minutes)

        resolved_start_time = start_time
        if resolved_start_time is None:
            resolved_start_time = cls._parse_datetime_value(config.get("startTime"))
        if resolved_start_time is None:
            window_minutes = max(cls._safe_int(config.get("windowMinutes")) or 60, 1)
            resolved_start_time = resolved_end_time - timedelta(minutes=window_minutes)

        if resolved_start_time > resolved_end_time:
            resolved_start_time, resolved_end_time = resolved_end_time, resolved_start_time

        summary = cls._collect_ticket_summary(
            db,
            config=config,
            start_time=resolved_start_time,
            end_time=resolved_end_time,
            time_field=time_field,
            include_closed=include_closed,
        )
        ai_summary_text, ai_summary_meta = cls._build_summary_ai_text(db, config=config, summary=summary)
        if ai_summary_text:
            ai_summary = ai_summary_text
        elif str(ai_summary_meta.get("error") or "").strip():
            ai_summary = f"AI处理失败：{ai_summary_meta.get('error')}"
        elif str(ai_summary_meta.get("skipReason") or "").strip():
            ai_summary = f"未启用AI处理：{ai_summary_meta.get('skipReason')}"
        else:
            ai_summary = "未启用AI处理"

        message_template = str(config.get("messageTemplate") or "").strip() or cls.DEFAULT_SUMMARY_TEMPLATE
        variables = {
            "data_source": summary.get("dataSource"),
            "start_time": summary.get("startTime"),
            "end_time": summary.get("endTime"),
            "time_field": summary.get("timeField"),
            "total_count": summary.get("totalCount"),
            "status_summary": cls._build_counter_markdown(summary.get("statusCounter") or {}),
            "category_summary": cls._build_counter_markdown(summary.get("categoryCounter") or {}),
            "priority_summary": cls._build_counter_markdown(summary.get("priorityCounter") or {}),
            "ai_summary": ai_summary,
            "now_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        content = cls._render_template(message_template, variables, cls.DEFAULT_SUMMARY_TEMPLATE)

        send_mode = cls._normalize_send_mode(config.get("sendMode"))
        push_ids = cls._normalize_push_ids(config.get("pushIds"))
        chat_ids = cls._normalize_chat_ids(config.get("appChatIds"))
        app_id, app_secret = cls._resolve_feishu_auth(config)
        require_push_channel = send_mode in {cls.SEND_MODE_PUSH_CONFIG, cls.SEND_MODE_HYBRID}
        require_feishu_app = send_mode in {cls.SEND_MODE_FEISHU_APP, cls.SEND_MODE_HYBRID}
        enable_push_channel = require_push_channel and bool(push_ids)
        enable_feishu_app = require_feishu_app and bool(chat_ids and app_id and app_secret)
        if send_mode == cls.SEND_MODE_PUSH_CONFIG and not enable_push_channel:
            logger.info(f"工单汇总通知跳过: send_mode={send_mode}, pushIds 为空")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "未配置汇总推送渠道"}
        if send_mode == cls.SEND_MODE_FEISHU_APP and not chat_ids:
            logger.info(f"工单汇总通知跳过: send_mode={send_mode}, appChatIds 为空")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "未配置汇总群 chat_id"}
        if send_mode == cls.SEND_MODE_FEISHU_APP and (not app_id or not app_secret):
            logger.info(f"工单汇总通知跳过: send_mode={send_mode}, 飞书凭证缺失")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "飞书应用凭证未配置"}
        if send_mode == cls.SEND_MODE_HYBRID and not (enable_push_channel or enable_feishu_app):
            logger.info(f"工单汇总通知跳过: send_mode={send_mode}, 推送与应用配置都不可用")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "未配置可用的汇总发送渠道"}
        if send_mode == cls.SEND_MODE_HYBRID and not enable_push_channel:
            logger.warning("工单汇总通知降级: send_mode=hybrid, pushIds 为空，仅应用身份发送")
        if send_mode == cls.SEND_MODE_HYBRID and not enable_feishu_app:
            logger.warning("工单汇总通知降级: send_mode=hybrid, 应用 chat_id/凭证不可用，仅推送配置发送")

        push_success_count = 0
        if enable_push_channel:
            push_success_count = cls._send_push_messages(db, push_ids=push_ids, content=content, at_user_ids=None)
        chat_success_count = 0
        if enable_feishu_app:
            chat_success_count = cls._send_feishu_text_messages(
                app_id=app_id,
                app_secret=app_secret,
                receive_id_type="chat_id",
                receive_ids=chat_ids,
                content=content,
            )

        logger.info(
            f"工单汇总通知发送完成: trigger={trigger_source}, send_mode={send_mode}, "
            f"data_source={summary.get('dataSource')}, push_success_count={push_success_count}, "
            f"chat_success_count={chat_success_count}, total_count={summary.get('totalCount')}, "
            f"time_field={summary.get('timeField')}, ai_enabled={bool(config.get('aiEnabled'))}"
        )
        return {
            "triggerSource": trigger_source,
            "skipped": False,
            "sendMode": send_mode,
            "pushCount": len(push_ids),
            "pushSuccessCount": push_success_count,
            "chatCount": len(chat_ids),
            "chatSuccessCount": chat_success_count,
            "statSummary": summary,
            "messageVariables": variables,
            "aiSummaryMeta": ai_summary_meta,
        }

    @classmethod
    async def list_push_options_async(cls, db: AsyncSession) -> list[dict[str, Any]]:
        """
        查询可用推送配置下拉选项（异步主方法，语义与同步版一致）。

        :param db: 异步数据库会话。
        :return: 推送配置选项。
        """
        stmt = select(PushTarget).where(PushTarget.allow_push == 1).order_by(PushTarget.create_time.desc())
        rows = (await db.execute(stmt)).scalars().all()
        return [
            {
                "pushId": row.push_id,
                "name": row.name,
                "type": row.type,
                "allowPush": row.allow_push,
                "label": f"{row.name}（{row.push_id}）",
            }
            for row in rows
        ]

    @classmethod
    async def _request_feishu_json_async(
        cls,
        *,
        method: str,
        url: str,
        tenant_access_token: str | None = None,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout_sec: int = 30,
    ) -> dict[str, Any]:
        """调用飞书开放平台接口并返回 JSON（异步主方法，语义与同步版一致）。

        :param method: HTTP 方法。
        :param url: 完整请求地址。
        :param tenant_access_token: 飞书租户访问令牌，可为空。
        :param params: URL 查询参数。
        :param json_body: JSON 请求体。
        :param timeout_sec: 超时秒数。
        :return: 响应 JSON 字典。
        """
        # 1254607 "Data not ready" 退避重试：位表后端瞬态未就绪，按固定间隔重试后仍失败才抛错
        attempt = 0
        invalid_token_retried = False
        while True:
            try:
                return await cls._request_feishu_json_async_once(
                    method=method,
                    url=url,
                    tenant_access_token=tenant_access_token,
                    params=params,
                    json_body=json_body,
                    timeout_sec=timeout_sec,
                )
            except RuntimeError as exc:
                # 99991663 token 失效：清除缓存，下次调用自然重取（异步调用方的
                # 定点重取重放见 iter_bitable_records_async / batch_get 异步版）
                if cls._is_invalid_token_error(exc) and not invalid_token_retried:
                    invalid_token_retried = True
                    cls._invalidate_cached_tenant_token(tenant_access_token)
                    logger.warning(f"飞书租户令牌失效，已清除缓存: url={url}")
                if not cls._is_data_not_ready_error(exc) or attempt >= len(cls.DATA_NOT_READY_RETRY_DELAYS_SEC):
                    raise
                delay = cls.DATA_NOT_READY_RETRY_DELAYS_SEC[attempt]
                attempt += 1
                logger.warning(
                    f"飞书数据未就绪退避重试({attempt}/{len(cls.DATA_NOT_READY_RETRY_DELAYS_SEC)}): "
                    f"delay={delay}s, url={url}, error={exc}"
                )
                await asyncio.sleep(delay)

    @classmethod
    def _is_data_not_ready_error(cls, exc: Exception) -> bool:
        """判断异常是否为飞书 1254607 "Data not ready" 瞬态错误。

        覆盖两种包装形态：HTTP 400 + 响应体 code=1254607（重试前已显式带码重抛）、
        HTTP 200 但业务 code=1254607（msg 即 "Data not ready..."）。该 msg 文案为
        1254607 专属，命中即按瞬态处理。
        """
        return "Data not ready" in str(exc)

    @staticmethod
    def _extract_feishu_error_code(response: httpx.Response) -> int:
        """从非 200 响应体提取飞书业务错误码；解析失败返回 0（按未知错误处理）。"""
        try:
            return int(response.json().get("code") or 0)
        except Exception:
            return 0

    @classmethod
    async def _request_feishu_json_async_once(
        cls,
        *,
        method: str,
        url: str,
        tenant_access_token: str | None = None,
        params: dict[str, Any] | None = None,
        json_body: dict[str, Any] | None = None,
        timeout_sec: int = 30,
    ) -> dict[str, Any]:
        """单次调用飞书开放平台接口并返回 JSON（原 _request_feishu_json_async 实现，供重试包装）。"""
        try:
            headers = {"Content-Type": "application/json; charset=utf-8"}
            if tenant_access_token:
                headers["Authorization"] = f"Bearer {tenant_access_token}"
            async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=timeout_sec)) as client:
                response = await client.request(
                    method=method.upper(),
                    url=url,
                    params=params,
                    json=json_body,
                    headers=headers,
                )
            if response.status_code != 200:
                logger.error(
                    "Request failed with status code: "
                    f"{response.status_code}, {url} - {json.dumps(response.json(), ensure_ascii=False)}"
                )
                # 1254607 走 HTTP 400 时错误码只存在于响应体（raise_for_status 的
                # 异常文本不含 body），这里显式带上错误码供重试包装识别
                body_code = cls._extract_feishu_error_code(response)
                if body_code == cls.DATA_NOT_READY_CODE:
                    raise RuntimeError(
                        f"飞书接口调用失败: code={body_code}, {response.json().get('msg') or ''} {url}"
                    )
                if body_code == cls.INVALID_TOKEN_CODE:
                    raise RuntimeError(
                        f"飞书接口调用失败: code={body_code}, Invalid access token {url}"
                    )
                response.raise_for_status()
            data = response.json()
            if int(data.get("code") or 0) != 0:
                raise RuntimeError(f"飞书接口调用失败: {data.get('msg') or data}")
            return data
        except Exception as e:
            raise RuntimeError(f"飞书接口调用失败:{e}  {url}") from e

    @classmethod
    async def request_feishu_resource_stream_async(
        cls,
        *,
        url: str,
        tenant_access_token: str | None = None,
        params: dict[str, Any] | None = None,
        timeout_sec: int = 60,
    ) -> tuple[bytes | None, str]:
        """调用飞书资源类接口并返回二进制内容（异步主方法）。

        与 _request_feishu_json_async 的差异：im/v1/messages/{id}/resources/{key}
        等素材接口成功时直接 200 返回文件二进制（非 JSON、非 302），故返回
        (bytes, content_type)；失败返回 (None, 错误说明)。

        :param url: 完整请求地址。
        :param tenant_access_token: 飞书租户访问令牌，可为空。
        :param params: URL 查询参数。
        :param timeout_sec: 超时秒数（媒体下载较慢，默认 60）。
        :return: (文件二进制, content_type)；失败时 bytes 为 None。
        """
        try:
            headers = {}
            if tenant_access_token:
                headers["Authorization"] = f"Bearer {tenant_access_token}"
            async with httpx.AsyncClient(
                timeout=httpx.Timeout(10.0, read=timeout_sec), follow_redirects=False
            ) as client:
                response = await client.get(url=url, params=params, headers=headers)
            if response.status_code == 200:
                content_type = str(response.headers.get("content-type") or "application/octet-stream")
                return response.content, content_type
            # 非 200：飞书以 JSON 返回错误信息
            try:
                data = response.json()
                message = f"code={data.get('code')}, msg={data.get('msg')}"
            except Exception:
                message = f"status={response.status_code}"
            logger.warning(f"飞书资源下载失败: {message}, url={url}")
            return None, message
        except Exception as e:
            logger.warning(f"飞书资源下载异常: {e} {url}")
            return None, str(e)

    @classmethod
    async def upload_feishu_image_async(
        cls,
        *,
        app_id: str,
        app_secret: str,
        image_bytes: bytes,
        filename: str = "image.png",
        content_type: str = "image/png",
    ) -> str:
        """上传图片到飞书并返回 image_key（异步主方法，供工单评论发图等场景使用）。

        实现过程：走 im/v1/images 接口（image_type=message），multipart 表单携带
        图片二进制；成功响应 data.image_key 即图片内容键，可立即用于 post 消息
        img 元素或 GET /im/v1/images/{image_key} 下载。

        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :param image_bytes: 图片二进制内容。
        :param filename: 上传文件名（仅用于表单描述，飞书按二进制识别图片）。
        :param content_type: 图片 MIME 类型。
        :return: 飞书 image_key。
        :raises RuntimeError: 凭证缺失、接口失败或响应缺少 image_key。
        """
        normalized_app_id = str(app_id or "").strip()
        normalized_secret = str(app_secret or "").strip()
        if not normalized_app_id or not normalized_secret:
            raise RuntimeError("飞书应用 app_id/app_secret 未配置，无法上传评论图片")
        if not image_bytes:
            raise RuntimeError("评论图片内容为空，已跳过上传")
        token = await cls._get_tenant_access_token_async(normalized_app_id, normalized_secret)
        url = f"{cls.FEISHU_BASE_URL}/im/v1/images"
        headers = {"Authorization": f"Bearer {token}"}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=60)) as client:
                response = await client.post(
                    url=url,
                    headers=headers,
                    data={"image_type": "message"},
                    files={"image": (filename or "image.png", image_bytes, content_type or "image/png")},
                )
        except Exception as exc:
            raise RuntimeError(f"飞书图片上传请求异常: {exc}") from exc
        if response.status_code != 200:
            raise RuntimeError(f"飞书图片上传失败: http={response.status_code}, body={response.text[:300]}")
        try:
            data = response.json()
        except Exception as exc:
            raise RuntimeError(f"飞书图片上传响应解析失败: {response.text[:300]}") from exc
        if int(data.get("code") or 0) != 0:
            raise RuntimeError(f"飞书图片上传失败: code={data.get('code')}, msg={data.get('msg')}")
        image_key = str((data.get("data") or {}).get("image_key") or "").strip()
        if not image_key:
            raise RuntimeError(f"飞书图片上传响应缺少 image_key: {data}")
        return image_key

    # 飞书 im/v1/files 接口 file_type 白名单 → 默认文件名（stream 为通用二进制兜底）
    FEISHU_FILE_TYPES: set[str] = {
        "opus", "mp4", "pdf", "doc", "xls", "ppt", "stream",
    }

    @classmethod
    def normalize_feishu_file_type(cls, *, filename: str, content_type: str) -> str:
        """
        归一化飞书文件上传的 file_type 参数（纯函数，无副作用）。

        实现过程：优先按原始扩展名映射到飞书 file_type 白名单（pdf/doc/xls/ppt
        传对类型可获得飞书端在线预览），命中白名单外的扩展名（csv/txt/zip/json/
        word 等一切其他文件）统一回退 stream 通用二进制类型，飞书仅按原样存储。

        :param filename: 原始文件名。
        :param content_type: MIME 类型（当前飞书以扩展名判定 file_type，MIME 仅兜底参考）。
        :return: 飞书 file_type（pdf/doc/xls/ppt/mp4/opus/stream 之一）。
        """
        del content_type
        lower_name = str(filename or "").lower().strip()
        known_map = {
            "pdf": "pdf",
            "doc": "doc", "docx": "doc",
            "xls": "xls", "xlsx": "xls",
            "ppt": "ppt", "pptx": "ppt",
            "mp4": "mp4",
            "opus": "opus",
        }
        suffix = lower_name.rsplit(".", 1)[-1] if "." in lower_name else ""
        return known_map.get(suffix, "stream")

    @classmethod
    async def upload_feishu_file_async(
        cls,
        *,
        app_id: str,
        app_secret: str,
        file_bytes: bytes,
        filename: str,
        file_type: str = "stream",
    ) -> str:
        """上传任意文件到飞书并返回 file_key（异步主方法，供工单评论发文件等场景使用）。

        实现过程：走 im/v1/files 接口，multipart 表单携带 file_type（pdf/doc/
        xls/ppt/mp4/opus/stream 白名单，其余文件一律 stream）、file_name 与
        文件二进制；成功响应 data.file_key 即文件内容键，可用于 file 消息发送
        （post 富文本不支持 file 元素，需独立消息承载）与 GET /im/v1/files/{file_key}
        下载（仅应用自传文件可用）。

        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :param file_bytes: 文件二进制内容。
        :param filename: 原始文件名（飞书按该名称在聊天中展示）。
        :param file_type: 飞书 file_type（见 normalize_feishu_file_type）。
        :return: 飞书 file_key。
        :raises RuntimeError: 凭证缺失、file_type 非法、接口失败或响应缺少 file_key。
        """
        normalized_app_id = str(app_id or "").strip()
        normalized_secret = str(app_secret or "").strip()
        if not normalized_app_id or not normalized_secret:
            raise RuntimeError("飞书应用 app_id/app_secret 未配置，无法上传评论文件")
        if not file_bytes:
            raise RuntimeError("评论文件内容为空，已跳过上传")
        normalized_type = str(file_type or "stream").strip() or "stream"
        if normalized_type not in cls.FEISHU_FILE_TYPES:
            raise RuntimeError(f"飞书文件类型非法: {normalized_type}")
        normalized_name = str(filename or "").strip() or "file"
        token = await cls._get_tenant_access_token_async(normalized_app_id, normalized_secret)
        url = f"{cls.FEISHU_BASE_URL}/im/v1/files"
        headers = {"Authorization": f"Bearer {token}"}
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(10.0, read=120)) as client:
                response = await client.post(
                    url=url,
                    headers=headers,
                    data={"file_type": normalized_type, "file_name": normalized_name},
                    files={"file": (normalized_name, file_bytes, "application/octet-stream")},
                )
        except Exception as exc:
            raise RuntimeError(f"飞书文件上传请求异常: {exc}") from exc
        if response.status_code != 200:
            raise RuntimeError(f"飞书文件上传失败: http={response.status_code}, body={response.text[:300]}")
        try:
            data = response.json()
        except Exception as exc:
            raise RuntimeError(f"飞书文件上传响应解析失败: {response.text[:300]}") from exc
        if int(data.get("code") or 0) != 0:
            raise RuntimeError(f"飞书文件上传失败: code={data.get('code')}, msg={data.get('msg')}")
        file_key = str((data.get("data") or {}).get("file_key") or "").strip()
        if not file_key:
            raise RuntimeError(f"飞书文件上传响应缺少 file_key: {data}")
        return file_key

    @classmethod
    async def _get_tenant_access_token_async(cls, app_id: str, app_secret: str) -> str:
        """获取飞书租户访问令牌并做内存缓存（异步主方法，缓存与同步版共享）。"""
        normalized_app_id = str(app_id or "").strip()
        normalized_secret = str(app_secret or "").strip()
        if not normalized_app_id or not normalized_secret:
            raise ValueError("飞书应用 app_id 或 app_secret 未配置")

        cache_item = cls._tenant_token_cache.get(normalized_app_id)
        now = datetime.now()
        if cache_item and isinstance(cache_item, dict):
            expire_at = cache_item.get("expire_at")
            cached_token = str(cache_item.get("token") or "").strip()
            if isinstance(expire_at, datetime) and expire_at > now and cached_token:
                return cached_token

        url = f"{cls.FEISHU_BASE_URL}/auth/v3/tenant_access_token/internal"
        response_data = await cls._request_feishu_json_async(
            method="POST",
            url=url,
            json_body={
                "app_id": normalized_app_id,
                "app_secret": normalized_secret,
            },
        )
        token = str(response_data.get("tenant_access_token") or "").strip()
        expire = int(response_data.get("expire") or 7200)
        if not token:
            raise RuntimeError("飞书 tenant_access_token 为空")
        cls._tenant_token_cache[normalized_app_id] = {
            "token": token,
            "expire_at": now + timedelta(seconds=max(expire - 120, 60)),
        }
        return token

    @classmethod
    async def resolve_feishu_auth_async(cls, config: dict[str, Any]) -> tuple[str, str]:
        """公开解析飞书应用凭证（异步命名对齐版；解析为纯函数，内部复用同步实现）。"""
        return cls._resolve_feishu_auth(config)

    @classmethod
    async def update_bitable_record_fields_async(
        cls,
        *,
        config: dict[str, Any],
        record_id: str,
        fields: dict[str, Any],
    ) -> dict[str, Any]:
        """更新飞书多维表格指定记录字段（异步主方法，校验与 URL 语义与同步版一致）。"""
        app_id, app_secret = cls._resolve_feishu_auth(config)
        app_token = str(config.get("appToken") or "").strip()
        table_id = str(config.get("tableId") or "").strip()
        normalized_record_id = str(record_id or "").strip()
        if not app_id or not app_secret:
            raise ValueError("飞书应用 appId/appSecret 未配置")
        if not app_token or not table_id:
            raise ValueError("多维表格 appToken/tableId 未配置")
        if not normalized_record_id:
            raise ValueError("多维表格 record_id 不能为空")
        if not isinstance(fields, dict) or not fields:
            raise ValueError("多维表格更新字段不能为空")
        token = await cls._get_tenant_access_token_async(app_id, app_secret)
        url = (
            f"{cls.FEISHU_BASE_URL}/bitable/v1/apps/{app_token}/tables/"
            f"{table_id}/records/{normalized_record_id}"
        )
        return await cls._request_feishu_json_async(
            method="PUT",
            url=url,
            tenant_access_token=token,
            json_body={"fields": fields},
        )

    @classmethod
    async def get_bitable_record_fields_async(
        cls,
        *,
        config: dict[str, Any],
        record_id: str,
    ) -> dict[str, Any]:
        """查询飞书多维表格指定记录字段（异步主方法，解析语义与同步版一致）。"""
        app_id, app_secret = cls._resolve_feishu_auth(config)
        app_token = str(config.get("appToken") or "").strip()
        table_id = str(config.get("tableId") or "").strip()
        normalized_record_id = str(record_id or "").strip()
        if not app_id or not app_secret:
            raise ValueError("飞书应用 appId/appSecret 未配置")
        if not app_token or not table_id:
            raise ValueError("多维表格 appToken/tableId 未配置")
        if not normalized_record_id:
            raise ValueError("多维表格 record_id 不能为空")
        token = await cls._get_tenant_access_token_async(app_id, app_secret)
        url = (
            f"{cls.FEISHU_BASE_URL}/bitable/v1/apps/{app_token}/tables/"
            f"{table_id}/records/{normalized_record_id}"
        )
        response_data = await cls._request_feishu_json_async(
            method="GET",
            url=url,
            tenant_access_token=token,
            params={"with_shared_url": "true"},
        )
        data = response_data.get("data") if isinstance(response_data.get("data"), dict) else {}
        record = data.get("record") if isinstance(data.get("record"), dict) else data
        fields = record.get("fields")
        if not isinstance(fields, dict):
            raise RuntimeError("多维表格记录响应缺少有效 fields，停止覆盖写入")
        return fields

    @classmethod
    async def query_bitable_records_async(cls, config: dict[str, Any]) -> list[dict[str, Any]]:
        """拉取飞书多维表格记录（异步主方法，语义与同步版一致）。"""
        return [record async for record in cls.iter_bitable_records_async(config)]

    @classmethod
    async def list_chat_messages_async(
        cls,
        *,
        app_id: str,
        app_secret: str,
        chat_id: str,
        start_time_ms: int,
        end_time_ms: int,
        page_size: int = 50,
        max_messages: int = 2000,
    ) -> list[dict[str, Any]]:
        """
        按时间窗分页拉取指定飞书群的历史消息（异步主方法，供对账兜底任务使用）。

        实现过程：
        1. 获取 tenant_access_token 后按 container_id_type=chat 分页拉取消息；
        2. 按 ByCreateTimeAsc 排序，消息数达到 max_messages 上限时停止（防止超大群拉爆 API 用量）；
        3. 返回飞书原始消息 dict 列表（含 message_id/root_id/thread_id/create_time/msg_type/body），
           不做内容归一化，由调用方按事件体口径处理。

        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :param chat_id: 飞书群 chat_id。
        :param start_time_ms: 起始时间（毫秒时间戳，含）。
        :param end_time_ms: 结束时间（毫秒时间戳，含）。
        :param page_size: 单页大小（1-100）。
        :param max_messages: 单次拉取消息数上限。
        :return: 飞书原始消息列表。
        """
        token = await cls._get_tenant_access_token_async(app_id, app_secret)
        url = f"{cls.FEISHU_BASE_URL}/im/v1/messages"
        resolved_page_size = max(1, min(int(page_size or 50), 100))
        page_token: str | None = None
        messages: list[dict[str, Any]] = []
        while True:
            params: dict[str, Any] = {
                "container_id_type": "chat",
                "container_id": chat_id,
                "start_time": int(start_time_ms) // 1000,
                "end_time": int(end_time_ms) // 1000,
                "page_size": resolved_page_size,
                "sort_type": "ByCreateTimeAsc",
            }
            if page_token:
                params["page_token"] = page_token
            payload = await cls._request_feishu_json_async(
                method="GET",
                url=url,
                tenant_access_token=token,
                params=params,
            )
            data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
            page_items = data.get("items") or []
            messages.extend(item for item in page_items if isinstance(item, dict))
            if not data.get("has_more") or not messages or len(messages) >= max_messages:
                if len(messages) > max_messages:
                    messages = messages[:max_messages]
                break
            page_token = str(data.get("page_token") or "") or None
            if not page_token:
                break
        logger.info(
            f"飞书群历史消息拉取完成: chat_id={chat_id}, count={len(messages)}, "
            f"start_time_ms={start_time_ms}, end_time_ms={end_time_ms}"
        )
        return messages

    @classmethod
    async def iter_bitable_records_async(cls, config: dict[str, Any]) -> AsyncIterator[dict[str, Any]]:
        """分页迭代拉取飞书多维表格记录（异步主方法：逐页 await 外发，保留分页防环逻辑）。"""
        app_id, app_secret = cls._resolve_feishu_auth(config)
        app_token = str(config.get("appToken") or "").strip()
        table_id = str(config.get("tableId") or "").strip()
        view_id = str(config.get("viewId") or "").strip()
        filter_formula = cls._normalize_bitable_filter_formula(config.get("filterFormula"))
        page_size = min(max(int(config.get("pageSize") or 500), 1), 500)

        if not app_id or not app_secret:
            raise ValueError("飞书应用 appId/appSecret 未配置")
        if not app_token or not table_id:
            raise ValueError("多维表格 appToken/tableId 未配置")

        token = await cls._get_tenant_access_token_async(app_id, app_secret)
        url = f"{cls.FEISHU_BASE_URL}/bitable/v1/apps/{app_token}/tables/{table_id}/records/search"
        page_token = ""
        seen_page_tokens: set[str] = set()
        total_count = 0
        max_pages = 200

        for page_index in range(max_pages):
            query_data: dict[str, Any] = {"page_size": page_size, "with_shared_url": "true"}
            if page_token:
                query_data["page_token"] = page_token
                seen_page_tokens.add(page_token)
            params: dict[str, Any] = {}
            if view_id:
                params["view_id"] = view_id
            if filter_formula:
                params["filter"] = filter_formula
            params["with_shared_url"] = True
            params["view_type"] = "raw"
            log_params = {**params, **query_data}
            logger.info(f"飞书多维表格查询参数: {json.dumps(log_params, ensure_ascii=False)}")
            try:
                response_data = (
                    (await cls._request_feishu_json_async(
                        method="POST",
                        url=url,
                        tenant_access_token=token,
                        json_body=params,
                        params=query_data,
                    )).get("data")
                    or {}
                )
            except RuntimeError as exc:
                # 99991663 token 失效（长任务翻页跨过 token 有效期边界）：
                # 清缓存重取 token 后重放当前页一次；再失败按原异常上抛
                if not cls._is_invalid_token_error(exc):
                    raise
                cls._invalidate_cached_tenant_token(token)
                token = await cls._get_tenant_access_token_async(app_id, app_secret)
                logger.warning(f"飞书租户令牌失效，已重取并重放当前页: page={page_index + 1}, url={url}")
                response_data = (
                    (await cls._request_feishu_json_async(
                        method="POST",
                        url=url,
                        tenant_access_token=token,
                        json_body=params,
                        params=query_data,
                    )).get("data")
                    or {}
                )
            page_records = response_data.get("items")
            if not isinstance(page_records, list):
                page_records = []
            hydrated_records = await cls._hydrate_bitable_record_shared_urls_async(
                [item for item in page_records if isinstance(item, dict)],
                config=config,
                tenant_access_token=token,
            )
            total_count += len(hydrated_records)
            for record in hydrated_records:
                yield record
            has_more = bool(response_data.get("has_more"))
            next_page_token = str(response_data.get("page_token") or "").strip()
            if not has_more or not next_page_token:
                break
            if next_page_token in seen_page_tokens:
                logger.warning(
                    f"飞书多维表格分页令牌重复，停止继续拉取避免死循环: "
                    f"page={page_index + 1}, page_token={next_page_token}, accumulated={total_count}"
                )
                break
            page_token = next_page_token
            logger.info(
                f"飞书多维表格分页拉取中: page={page_index + 1}, "
                f"page_size={page_size}, page_records={len(page_records)}, accumulated={total_count}"
            )
        logger.info(f"飞书多维表格拉取完成: records={total_count}, table_id={table_id}, view_id={view_id or '-'}")

    @classmethod
    async def query_bitable_fields_async(cls, config: dict[str, Any]) -> list[dict[str, Any]]:
        """拉取飞书多维表格字段元数据（异步主方法，语义与同步版一致）。"""
        app_id, app_secret = cls._resolve_feishu_auth(config)
        app_token = str(config.get("appToken") or "").strip()
        table_id = str(config.get("tableId") or "").strip()
        view_id = str(config.get("viewId") or "").strip()

        if not app_id or not app_secret:
            raise ValueError("飞书应用 appId/appSecret 未配置")
        if not app_token or not table_id:
            raise ValueError("多维表格 appToken/tableId 未配置")

        token = await cls._get_tenant_access_token_async(app_id, app_secret)
        url = f"{cls.FEISHU_BASE_URL}/bitable/v1/apps/{app_token}/tables/{table_id}/fields"
        page_token = ""
        all_fields: list[dict[str, Any]] = []
        max_pages = 100

        for page_index in range(max_pages):
            params: dict[str, Any] = {"page_size": 100}
            if page_token:
                params["page_token"] = page_token
            if view_id:
                params["view_id"] = view_id
            logger.info(f"飞书多维表格字段查询参数: {json.dumps(params, ensure_ascii=False)}")
            response_data = (
                (await cls._request_feishu_json_async(
                    method="GET",
                    url=url,
                    tenant_access_token=token,
                    params=params,
                )).get("data")
                or {}
            )
            page_fields = response_data.get("items")
            if not isinstance(page_fields, list):
                page_fields = []
            all_fields.extend([item for item in page_fields if isinstance(item, dict)])
            has_more = bool(response_data.get("has_more"))
            page_token = str(response_data.get("page_token") or "").strip()
            if not has_more or not page_token:
                break
            logger.info(f"飞书多维表格字段分页拉取中: page={page_index + 1}, accumulated={len(all_fields)}")
        logger.info(
            f"飞书多维表格字段拉取完成: fields={len(all_fields)}, "
            f"table_id={table_id}, view_id={view_id or '-'}"
        )
        return all_fields

    @classmethod
    async def _hydrate_bitable_record_shared_urls_async(
        cls,
        records: list[dict[str, Any]],
        *,
        config: dict[str, Any],
        tenant_access_token: str,
    ) -> list[dict[str, Any]]:
        """为搜索结果补齐飞书记录详情链接（异步主方法，语义与同步版一致）。"""
        if not isinstance(records, list) or not records:
            return records

        app_token = str(config.get("appToken") or "").strip()
        table_id = str(config.get("tableId") or "").strip()
        if not app_token or not table_id or not tenant_access_token:
            return records

        missing_record_ids: list[str] = []
        for record in records:
            if not isinstance(record, dict):
                continue
            record_id = str(record.get("record_id") or record.get("recordId") or "").strip()
            shared_url = str(record.get("shared_url") or record.get("sharedUrl") or "").strip()
            if record_id and not shared_url:
                missing_record_ids.append(record_id)
        if not missing_record_ids:
            return records

        record_url_map = await cls._batch_get_bitable_record_shared_urls_async(
            config=config,
            tenant_access_token=tenant_access_token,
            record_ids=missing_record_ids,
        )
        if not record_url_map:
            return records
        hydrated: list[dict[str, Any]] = []
        for record in records:
            if not isinstance(record, dict):
                hydrated.append(record)
                continue
            record_id = str(record.get("record_id") or record.get("recordId") or "").strip()
            shared_url = str(record.get("shared_url") or record.get("sharedUrl") or "").strip()
            if record_id and not shared_url and record_id in record_url_map:
                record = dict(record)
                record["shared_url"] = record_url_map[record_id]
            hydrated.append(record)
        return hydrated

    @classmethod
    async def _batch_get_bitable_record_shared_urls_async(
        cls,
        *,
        config: dict[str, Any],
        tenant_access_token: str,
        record_ids: list[str],
    ) -> dict[str, str]:
        """按 record_id 批量补查飞书记录分享链接（异步主方法，语义与同步版一致）。"""
        normalized_record_ids = [str(item or "").strip() for item in record_ids if str(item or "").strip()]
        if not normalized_record_ids:
            return {}

        app_token = str(config.get("appToken") or "").strip()
        table_id = str(config.get("tableId") or "").strip()
        if not app_token or not table_id:
            return {}

        url = f"{cls.FEISHU_BASE_URL}/bitable/v1/apps/{app_token}/tables/{table_id}/records/batch_get"
        record_url_map: dict[str, str] = {}
        batch_size = 100
        for start_index in range(0, len(normalized_record_ids), batch_size):
            batch_record_ids = normalized_record_ids[start_index : start_index + batch_size]
            try:
                response_data = (
                    (await cls._request_feishu_json_async(
                        method="POST",
                        url=url,
                        tenant_access_token=tenant_access_token,
                        json_body={
                            "record_ids": batch_record_ids,
                            "with_shared_url": True,
                        },
                    )).get("data")
                    or {}
                )
            except RuntimeError as exc:
                # 99991663 token 失效：按配置重取 token 后重放当前批一次；
                # 再失败落入下方统一 warning 兜底（语义与同步版一致）
                if not cls._is_invalid_token_error(exc):
                    logger.warning(
                        f"飞书多维表格批量补查记录链接失败: batch_size={len(batch_record_ids)}, error={exc}"
                    )
                    continue
                app_id, app_secret = cls._resolve_feishu_auth(config)
                cls._invalidate_cached_tenant_token(tenant_access_token)
                tenant_access_token = await cls._get_tenant_access_token_async(app_id, app_secret)
                logger.warning(
                    f"飞书租户令牌失效，已重取并重放当前批: batch_size={len(batch_record_ids)}, url={url}"
                )
                try:
                    response_data = (
                        (await cls._request_feishu_json_async(
                            method="POST",
                            url=url,
                            tenant_access_token=tenant_access_token,
                            json_body={
                                "record_ids": batch_record_ids,
                                "with_shared_url": True,
                            },
                        )).get("data")
                        or {}
                    )
                except Exception as retry_exc:
                    logger.warning(
                        f"飞书多维表格批量补查记录链接失败: batch_size={len(batch_record_ids)}, error={retry_exc}"
                    )
                    continue
                response_records = response_data.get("records")
                if not isinstance(response_records, list):
                    response_records = []
                for item in response_records:
                    if not isinstance(item, dict):
                        continue
                    record_id = str(item.get("record_id") or item.get("recordId") or "").strip()
                    shared_url = str(item.get("shared_url") or item.get("sharedUrl") or "").strip()
                    if record_id and shared_url:
                        record_url_map[record_id] = shared_url
                logger.info(
                    f"飞书多维表格批量补查记录链接完成: batch_size={len(batch_record_ids)}, "
                    f"resolved_count={len(record_url_map)}"
                )
                continue
            response_records = response_data.get("records")
            if not isinstance(response_records, list):
                response_records = []
            for item in response_records:
                if not isinstance(item, dict):
                    continue
                record_id = str(item.get("record_id") or item.get("recordId") or "").strip()
                shared_url = str(item.get("shared_url") or item.get("sharedUrl") or "").strip()
                if record_id and shared_url:
                    record_url_map[record_id] = shared_url
            logger.info(
                f"飞书多维表格批量补查记录链接完成: batch_size={len(batch_record_ids)}, "
                f"resolved_count={len(record_url_map)}"
            )
        return record_url_map

    @classmethod
    async def _resolve_target_user_async(cls, db: AsyncSession, user_id: int | None, email: str | None):
        """根据用户ID或邮箱解析系统用户（异步主方法，语义与同步版一致）。"""
        if user_id:
            stmt = select(SysUser).where(
                SysUser.user_id == user_id, SysUser.del_flag == "0", SysUser.status == "0"
            ).limit(1)
            user = (await db.execute(stmt)).scalars().first()
            if user:
                return user
        normalized_email = cls._normalize_email(email)
        if normalized_email:
            stmt = select(SysUser).where(
                SysUser.email == normalized_email,
                SysUser.del_flag == "0",
                SysUser.status == "0",
            ).limit(1)
            return (await db.execute(stmt)).scalars().first()
        return None

    @classmethod
    async def _resolve_sys_user_by_name_async(cls, db: AsyncSession, person_name: str):
        """根据姓名在系统用户中匹配账号（异步主方法，语义与同步版一致）。"""
        normalized_name = str(person_name or "").strip()
        if not normalized_name:
            return None
        stmt = select(SysUser).where(
            SysUser.del_flag == "0",
            SysUser.status == "0",
            or_(
                SysUser.user_name == normalized_name,
                SysUser.nick_name == normalized_name,
                SysUser.email == normalized_name,
            ),
        ).limit(1)
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def _resolve_ticket_detail_url_by_ticket_no_async(
        cls,
        db: AsyncSession,
        *,
        ticket_no: str,
        ticket_url_cache: dict[str, str],
    ) -> str:
        """按工单号解析工单详情 URL（异步主方法，缓存语义与同步版一致）。"""
        normalized_ticket_no = str(ticket_no or "").strip()
        if not normalized_ticket_no:
            return ""
        if normalized_ticket_no in ticket_url_cache:
            return ticket_url_cache[normalized_ticket_no]
        stmt = select(Ticket).where(Ticket.ticket_no == normalized_ticket_no, Ticket.del_flag == "0").limit(1)
        ticket_row = (await db.execute(stmt)).scalars().first()
        detail_url = str(getattr(ticket_row, "ticket_url", "") or "").strip() if ticket_row else ""
        ticket_url_cache[normalized_ticket_no] = detail_url
        return detail_url

    @classmethod
    async def _send_push_messages_async(
        cls,
        db: AsyncSession,
        *,
        push_ids: list[int],
        content: str,
        at_user_ids: list[str] | None = None,
    ) -> int:
        """按推送配置发送消息（异步主方法：配置查询走 async DAO，飞书机器人渠道走 push_async）。"""
        success_count = 0
        for push_id in push_ids:
            try:
                push_row = await PushDao.get_by_id_async(db, int(push_id))
                if not push_row:
                    logger.warning(f"推送配置不存在，已跳过: push_id={push_id}")
                    continue
                await MessageHandler(PushModel.model_validate(push_row), {}).push_async(
                    content=content,
                    at_user_ids=at_user_ids,
                )
                success_count += 1
            except Exception as exc:
                logger.warning(f"推送发送失败: push_id={push_id}, error={exc}")
        return success_count

    @classmethod
    async def query_feishu_user_by_email_async(
        cls, *, app_id: str, app_secret: str, email: str
    ) -> dict[str, Any] | None:
        """根据邮箱查询飞书用户信息（异步主方法，语义与同步版一致）。"""
        normalized_email = cls._normalize_email(email)
        if not normalized_email:
            return None
        # 短 TTL 缓存：一次发送内规则与四角色先后解析同批邮箱时不重复外呼。
        cached = cls._email_feishu_user_cache.get(normalized_email)
        if cached and (datetime.now() - cached[0]).total_seconds() < cls._email_feishu_user_cache_ttl_seconds:
            return cached[1]
        try:
            token = await cls._get_tenant_access_token_async(app_id, app_secret)
            batch_url = f"{cls.FEISHU_BASE_URL}/contact/v3/users/batch_get_id"
            batch_data = (
                (await cls._request_feishu_json_async(
                    method="POST",
                    url=batch_url,
                    tenant_access_token=token,
                    params={"user_id_type": "open_id"},
                    json_body={"emails": [normalized_email]},
                )).get("data")
                or {}
            )
            user_list = batch_data.get("user_list") if isinstance(batch_data.get("user_list"), list) else []
            if not user_list:
                return {"email": normalized_email}
            first_user = user_list[0] if isinstance(user_list[0], dict) else {}
            open_id = str(first_user.get("user_id") or first_user.get("open_id") or "").strip()
            if not open_id:
                return {"email": normalized_email}
            user_detail_url = f"{cls.FEISHU_BASE_URL}/contact/v3/users/{open_id}"
            user_detail_data = (
                (await cls._request_feishu_json_async(
                    method="GET",
                    url=user_detail_url,
                    tenant_access_token=token,
                    params={"user_id_type": "open_id"},
                )).get("data")
                or {}
            )
            user_payload = user_detail_data.get("user") if isinstance(user_detail_data.get("user"), dict) else {}
            user_info = {
                "openId": open_id,
                "name": str(user_payload.get("name") or first_user.get("name") or "").strip(),
                "email": str(user_payload.get("email") or normalized_email).strip(),
            }
            cls._email_feishu_user_cache[normalized_email] = (datetime.now(), user_info)
            return user_info
        except Exception as exc:
            logger.warning(f"飞书用户查询失败，email={normalized_email}, error={exc}")
            return None

    @classmethod
    async def query_feishu_user_by_open_id_async(
        cls, *, app_id: str, app_secret: str, open_id: str
    ) -> dict[str, Any] | None:
        """根据 open_id 查询飞书用户信息（异步主方法，语义与同步版一致）。"""
        normalized_open_id = str(open_id or "").strip()
        if not normalized_open_id:
            return None
        try:
            token = await cls._get_tenant_access_token_async(app_id, app_secret)
            user_detail_url = f"{cls.FEISHU_BASE_URL}/contact/v3/users/{normalized_open_id}"
            user_detail_data = (
                (await cls._request_feishu_json_async(
                    method="GET",
                    url=user_detail_url,
                    tenant_access_token=token,
                    params={"user_id_type": "open_id"},
                )).get("data")
                or {}
            )
            user_payload = user_detail_data.get("user") if isinstance(user_detail_data.get("user"), dict) else {}
            display_name = str(
                user_payload.get("name")
                or user_payload.get("nickname")
                or user_payload.get("en_name")
                or user_payload.get("email")
                or ""
            ).strip()
            return {
                "openId": normalized_open_id,
                "name": display_name,
                "email": str(user_payload.get("email") or "").strip(),
            }
        except Exception as exc:
            logger.warning(f"飞书用户查询失败，open_id={normalized_open_id}, error={exc}")
            return None

    @classmethod
    async def send_feishu_card_messages_async(
        cls,
        *,
        app_id: str,
        app_secret: str,
        chat_ids: list[str],
        card: dict[str, Any],
    ) -> int:
        """以飞书应用身份向多个群发送交互卡片（异步主方法，语义与同步版一致）。"""
        normalized_ids = cls._filter_valid_receive_ids("chat_id", cls._normalize_chat_ids(chat_ids))
        if not normalized_ids:
            return 0
        token = await cls._get_tenant_access_token_async(app_id, app_secret)
        success_count = 0
        for chat_id in normalized_ids:
            try:
                await cls._request_feishu_json_async(
                    method="POST",
                    url=f"{cls.FEISHU_BASE_URL}/im/v1/messages",
                    tenant_access_token=token,
                    params={"receive_id_type": "chat_id"},
                    json_body={
                        "receive_id": chat_id,
                        "msg_type": "interactive",
                        "content": json.dumps(card, ensure_ascii=False),
                    },
                )
                success_count += 1
            except Exception as exc:
                logger.warning(f"飞书应用卡片发送失败: chat_id={chat_id}, error={exc}")
        return success_count

    @classmethod
    async def _send_feishu_text_messages_async(
        cls,
        *,
        app_id: str,
        app_secret: str,
        receive_id_type: str,
        receive_ids: list[str],
        content: str,
        mention_open_ids: list[str] | None = None,
    ) -> int:
        """通过飞书应用身份发送文本消息（异步主方法，返回发送成功条数）。"""
        sent_messages = await cls._send_feishu_text_messages_with_details_async(
            app_id=app_id,
            app_secret=app_secret,
            receive_id_type=receive_id_type,
            receive_ids=receive_ids,
            content=content,
            mention_open_ids=mention_open_ids,
        )
        return len(sent_messages)

    @classmethod
    async def _send_feishu_text_messages_with_details_async(
        cls,
        *,
        app_id: str,
        app_secret: str,
        receive_id_type: str,
        receive_ids: list[str],
        content: str,
        mention_open_ids: list[str] | None = None,
    ) -> list[dict[str, Any]]:
        """通过飞书应用身份发送文本消息并返回飞书消息明细（异步主方法，语义与同步版一致）。"""
        normalized_ids = cls._filter_valid_receive_ids(receive_id_type, receive_ids)
        if not normalized_ids:
            return []
        mention_text = ""
        message_text = str(content or "").strip()
        if receive_id_type == "chat_id" and isinstance(mention_open_ids, list) and "<at user_id=" not in message_text:
            mention_text = cls._build_feishu_at_tags(mention_open_ids)
        if mention_text:
            message_text = f"{mention_text}\n{message_text}" if message_text else mention_text
        token = await cls._get_tenant_access_token_async(app_id, app_secret)
        sent_messages: list[dict[str, Any]] = []
        for receive_id in normalized_ids:
            try:
                url = f"{cls.FEISHU_BASE_URL}/im/v1/messages"
                response_data = await cls._request_feishu_json_async(
                    method="POST",
                    url=url,
                    tenant_access_token=token,
                    params={"receive_id_type": receive_id_type},
                    json_body={
                        "receive_id": receive_id,
                        "msg_type": "text",
                        "content": json.dumps({"text": message_text}, ensure_ascii=False),
                    },
                )
                message_data = response_data.get("data") if isinstance(response_data.get("data"), dict) else {}
                message_id = str(message_data.get("message_id") or message_data.get("messageId") or "").strip()
                if not message_id:
                    # 发送成功但响应缺失 message_id 属于异常：消息无法回帖定位，不计入成功数。
                    logger.error(
                        f"飞书应用消息发送成功但响应缺失 message_id，不计入成功: "
                        f"receive_id_type={receive_id_type}, receive_id={receive_id}, "
                        f"response={json.dumps(response_data, ensure_ascii=False)[:500]}"
                    )
                    continue
                sent_messages.append(
                    {
                        "receiveId": receive_id,
                        "receiveIdType": receive_id_type,
                        "messageId": message_id,
                        "rootId": str(message_data.get("root_id") or message_data.get("rootId") or message_id).strip(),
                        "threadId": str(message_data.get("thread_id") or message_data.get("threadId") or "").strip(),
                        "chatId": str(message_data.get("chat_id") or message_data.get("chatId") or "").strip(),
                    }
                )
            except Exception as exc:
                logger.warning(
                    f"飞书应用消息发送失败: receive_id_type={receive_id_type}, receive_id={receive_id}, error={exc}"
                )
        return sent_messages

    @classmethod
    async def send_feishu_thread_reply_async(
        cls,
        *,
        app_id: str,
        app_secret: str,
        message_id: str,
        content: str,
        reply_in_thread: bool = True,
        card: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """通过飞书应用身份回复指定消息或话题（异步主方法，语义与同步版一致）。"""
        normalized_message_id = str(message_id or "").strip()
        message_text = str(content or "").strip()
        if not normalized_message_id:
            raise ValueError("飞书回复 message_id 不能为空")
        use_card = isinstance(card, dict) and bool(card)
        if not use_card and not message_text:
            raise ValueError("飞书回复内容不能为空")
        token = await cls._get_tenant_access_token_async(app_id, app_secret)
        url = f"{cls.FEISHU_BASE_URL}/im/v1/messages/{normalized_message_id}/reply"
        if use_card:
            reply_content = json.dumps(card, ensure_ascii=False)
            reply_msg_type = "interactive"
        else:
            reply_content = json.dumps({"text": message_text}, ensure_ascii=False)
            reply_msg_type = "text"
        response_data = await cls._request_feishu_json_async(
            method="POST",
            url=url,
            tenant_access_token=token,
            json_body={
                "msg_type": reply_msg_type,
                "content": reply_content,
                "reply_in_thread": bool(reply_in_thread),
            },
        )
        message_data = response_data.get("data") if isinstance(response_data.get("data"), dict) else {}
        return {
            "messageId": str(message_data.get("message_id") or message_data.get("messageId") or "").strip(),
            "rootId": str(message_data.get("root_id") or message_data.get("rootId") or "").strip(),
            "threadId": str(message_data.get("thread_id") or message_data.get("threadId") or "").strip(),
            "chatId": str(message_data.get("chat_id") or message_data.get("chatId") or "").strip(),
        }

    @classmethod
    async def _resolve_bitable_reminder_detail_url_async(
        cls,
        db: AsyncSession,
        *,
        config: dict[str, Any],
        ticket_no: str,
        record_id: str,
        record_url: str,
        ticket_url_cache: dict[str, str],
    ) -> str:
        """解析多维表格催办明细的详情 URL（异步主方法，优先本地工单 URL，缺失回退飞书记录 URL）。"""
        detail_url = await cls._resolve_ticket_detail_url_by_ticket_no_async(
            db,
            ticket_no=ticket_no,
            ticket_url_cache=ticket_url_cache,
        )
        if detail_url:
            return detail_url
        fallback_url = cls.get_bitable_record_url(config, record_id, record_url=record_url)
        if fallback_url:
            logger.info(f"催办详情链接使用飞书多维表格记录兜底: ticket_no={ticket_no or '-'}, record_id={record_id}")
        return fallback_url

    @classmethod
    async def _collect_person_overdue_data_async(
        cls,
        db: AsyncSession,
        *,
        config: dict[str, Any],
        user_id: int | None = None,
        email: str | None = None,
        all: bool = False,
    ) -> dict[str, Any]:
        """统计按人聚合的超时记录（异步主方法：飞书分支走 async 查询链，本地分支走 async DAO）。"""
        data_source = cls._normalize_person_data_source(config.get("dataSource"))
        if data_source == cls.PERSON_DATA_SOURCE_LOCAL:
            return await cls._collect_person_overdue_data_from_local_async(
                db, config=config, user_id=user_id, email=email
            )

        person_field = str(config.get("personField") or "").strip()
        time_field = str(config.get("timeField") or "").strip()
        threshold_minutes = max(int(config.get("thresholdMinutes") or 30), 1)
        if not person_field:
            raise ValueError("人员字段(personField)未配置")
        if not time_field:
            raise ValueError("时间字段(timeField)未配置")

        target_user = await cls._resolve_target_user_async(db, user_id=user_id, email=email)
        if not all and not target_user:
            raise ValueError("未指定用户")

        records = await cls.query_bitable_records_async(config)
        now = datetime.now()

        grouped: dict[str, list[dict[str, Any]]] = {}
        skipped_no_person = 0
        skipped_no_time = 0
        skipped_not_overdue = 0
        overdue_rows = 0
        ticket_url_cache: dict[str, str] = {}

        for record in records:
            fields = record.get("fields") if isinstance(record.get("fields"), dict) else {}
            person_emails = cls._extract_person_names(fields.get(person_field))

            if not person_emails:
                skipped_no_person += 1
                continue

            if not all and target_user and target_user.email not in person_emails:
                skipped_no_person += 1
                continue
            created_at = cls._extract_record_time(record, time_field)
            if not created_at:
                skipped_no_time += 1
                continue
            overdue_minutes = int((now - created_at).total_seconds() // 60)
            if overdue_minutes < threshold_minutes:
                skipped_not_overdue += 1
                continue
            record_id = str(record.get("record_id") or record.get("recordId") or "").strip()
            record_url = str(
                record.get("record_url")
                or record.get("recordUrl")
                or record.get("shared_url")
                or record.get("sharedUrl")
                or ""
            ).strip()
            ticket_no = (
                fields.get("ticketNo")
                or fields.get("ticket_no")
                or fields.get("(IT)SNow工单号_TICKET_NO")
                or fields.get("工单号")
                or fields.get("ticketId")
                or fields.get("ticket_id")
                or ""
            )

            ticket_no = cls._collect_value_from_fields(ticket_no)
            detail_url = await cls._resolve_bitable_reminder_detail_url_async(
                db,
                config=config,
                ticket_no=ticket_no,
                record_id=record_id,
                record_url=record_url,
                ticket_url_cache=ticket_url_cache,
            )
            row_payload = {
                "detailUrl": detail_url,
                "recordId": record_id,
                # bitable 数据源行自带记录链接（shared_url/recordUrl），直接透出；
                # 取不到为空串，行模板空值不渲染
                "feishuRecordUrl": record_url,
                "recordUrl": record_url,
                "ticketNo": ticket_no,
                "title": str(
                    fields.get("title")
                    or fields.get("标题")
                    or fields.get("ticketNo")
                    or fields.get("ticket_no")
                    or "-"
                ).strip(),
                "createdAt": created_at.strftime("%Y-%m-%d %H:%M:%S"),
                "overdueMinutes": overdue_minutes,
                "fields": fields,
            }
            for person_email in person_emails:
                grouped.setdefault(person_email, []).append(row_payload)
                overdue_rows += 1

        feishu_user_cache: dict[str, dict[str, Any] | None] = {}
        app_id, app_secret = cls._resolve_feishu_auth(config)
        people: list[dict[str, Any]] = []
        for person_email, person_rows in grouped.items():
            if not all and target_user and person_email != target_user.email:
                continue
            feishu_user = None
            if app_id and app_secret:
                if person_email not in feishu_user_cache:
                    feishu_user_cache[person_email] = await cls.query_feishu_user_by_email_async(
                        app_id=app_id,
                        app_secret=app_secret,
                        email=person_email,
                    )
                feishu_user = feishu_user_cache.get(person_email)
            people.append(
                {
                    "email": person_email,
                    "feishuUser": feishu_user,
                    "overdueCount": len(person_rows),
                    "rows": sorted(person_rows, key=lambda item: item.get("overdueMinutes", 0), reverse=True),
                }
            )
            logger.info(f"催办人： {person_email}, IDS: {[i.get('ticketNo', '') for i in person_rows]}")

        people.sort(key=lambda item: item.get("overdueCount") or 0, reverse=True)
        return {
            "dataSource": data_source,
            "thresholdMinutes": threshold_minutes,
            "totalRecordCount": len(records),
            "overdueRecordCount": overdue_rows,
            "skippedNoPersonCount": skipped_no_person,
            "skippedNoTimeCount": skipped_no_time,
            "skippedNotOverdueCount": skipped_not_overdue,
            "personCount": len(people),
            "people": people,
        }

    @classmethod
    async def _collect_person_overdue_data_from_local_async(
        cls,
        db: AsyncSession,
        *,
        config: dict[str, Any],
        user_id: int | None = None,
        email: str | None = None,
    ) -> dict[str, Any]:
        """基于本地工单数据统计按人聚合的超时记录（异步主方法：工单全量与用户查询走 async DAO）。"""
        threshold_minutes = max(int(config.get("thresholdMinutes") or 30), 1)
        time_field = cls._resolve_local_person_time_field(config.get("timeField"))
        include_closed = bool(config.get("includeClosed", False))
        closed_status_values = {"closed", "已关闭", "done", "已完成", "resolved", "已解决"}
        target_user = await cls._resolve_target_user_async(db, user_id=user_id, email=email)
        target_email = cls._normalize_email(email or getattr(target_user, "email", ""))
        target_user_id = int(target_user.user_id) if target_user else (user_id or None)
        now = datetime.now()

        rows = (await db.execute(select(Ticket).where(Ticket.del_flag == "0"))).scalars().all()
        grouped: dict[str, dict[str, Any]] = {}
        skipped_no_person = 0
        skipped_no_time = 0
        skipped_not_overdue = 0
        overdue_rows = 0

        user_by_id_cache: dict[int, Any] = {}
        feishu_user_cache: dict[str, dict[str, Any] | None] = {}
        app_id, app_secret = cls._resolve_feishu_auth(config)

        for row in rows:
            row_status = str(getattr(row, "status", "") or "").strip()
            if not include_closed and row_status.lower() in closed_status_values:
                continue
            row_user_id = cls._safe_int(getattr(row, "current_assignee_id", None))
            row_person_name = str(getattr(row, "current_assignee_name", "") or "").strip()
            resolved_user = None
            if row_user_id:
                if row_user_id not in user_by_id_cache:
                    stmt = select(SysUser).where(
                        SysUser.user_id == row_user_id, SysUser.del_flag == "0", SysUser.status == "0"
                    ).limit(1)
                    user_by_id_cache[row_user_id] = (await db.execute(stmt)).scalars().first()
                resolved_user = user_by_id_cache.get(row_user_id)
            if not row_person_name and resolved_user:
                row_person_name = str(
                    getattr(resolved_user, "nick_name", "") or getattr(resolved_user, "user_name", "") or ""
                ).strip()
            if not row_person_name:
                skipped_no_person += 1
                continue

            row_time = cls._parse_datetime_value(getattr(row, time_field, None))
            if not row_time:
                skipped_no_time += 1
                continue
            overdue_minutes = int((now - row_time).total_seconds() // 60)
            if overdue_minutes < threshold_minutes:
                skipped_not_overdue += 1
                continue

            group_key = f"id:{row_user_id}" if row_user_id else f"name:{row_person_name}"
            if group_key not in grouped:
                grouped[group_key] = {
                    "personName": row_person_name,
                    "userId": row_user_id,
                    "userName": getattr(resolved_user, "user_name", None) if resolved_user else None,
                    "nickName": getattr(resolved_user, "nick_name", None) if resolved_user else None,
                    "email": (
                        cls._normalize_email(getattr(resolved_user, "email", "")) or None if resolved_user else None
                    ),
                    "rows": [],
                }
            grouped[group_key]["rows"].append(
                {
                    "recordId": str(getattr(row, "ticket_no", "") or getattr(row, "ticket_id", "") or "").strip(),
                    "ticketNo": str(getattr(row, "ticket_no", "") or "").strip(),
                    # 外部链接保持原语义；平台详情页为独立键 platformDetailUrl
                    # （WEB_BASE_URL 未配置时为空串），两个键各自独立引用，不做兜底替换。
                    "detailUrl": str(getattr(row, "ticket_url", "") or "").strip(),
                    "platformDetailUrl": TicketWebLinkUtil.build_ticket_detail_url(
                        getattr(row, "ticket_id", None)
                    ),
                    # 飞书多维表格记录链接（工单留痕取值，取不到为空串不渲染）
                    "feishuRecordUrl": TicketWebLinkUtil.extract_feishu_record_url(row),
                    "title": str(getattr(row, "title", "") or "-").strip(),
                    "createdAt": row_time.strftime("%Y-%m-%d %H:%M:%S"),
                    "overdueMinutes": overdue_minutes,
                    "fields": {
                        "ticketNo": getattr(row, "ticket_no", None),
                        "status": getattr(row, "status", None),
                        "assigneeName": row_person_name,
                    },
                }
            )
            overdue_rows += 1

        people: list[dict[str, Any]] = []
        active_row_count = (
            sum(len(item.get("rows") or []) for item in grouped.values())
            + skipped_not_overdue
            + skipped_no_person
            + skipped_no_time
        )
        for item in grouped.values():
            person_name = str(item.get("personName") or "").strip()
            user_id_value = cls._safe_int(item.get("userId"))
            user = None
            if user_id_value:
                if user_id_value not in user_by_id_cache:
                    stmt = select(SysUser).where(
                        SysUser.user_id == user_id_value, SysUser.del_flag == "0", SysUser.status == "0"
                    ).limit(1)
                    user_by_id_cache[user_id_value] = (await db.execute(stmt)).scalars().first()
                user = user_by_id_cache.get(user_id_value)
            if not user and person_name:
                user = await cls._resolve_sys_user_by_name_async(db, person_name)
            user_id_value = int(user.user_id) if user else user_id_value
            if target_user_id and user_id_value != target_user_id:
                continue

            user_email = cls._normalize_email(getattr(user, "email", "") if user else item.get("email"))
            if target_email and user_email != target_email:
                continue

            feishu_user = None
            if user_email and app_id and app_secret:
                if user_email not in feishu_user_cache:
                    feishu_user_cache[user_email] = await cls.query_feishu_user_by_email_async(
                        app_id=app_id,
                        app_secret=app_secret,
                        email=user_email,
                    )
                feishu_user = feishu_user_cache.get(user_email)

            person_rows = item.get("rows") if isinstance(item.get("rows"), list) else []
            people.append(
                {
                    "personName": person_name or "-",
                    "userId": user_id_value,
                    "userName": getattr(user, "user_name", None) if user else item.get("userName"),
                    "nickName": getattr(user, "nick_name", None) if user else item.get("nickName"),
                    "email": user_email or None,
                    "feishuUser": feishu_user,
                    "overdueCount": len(person_rows),
                    "rows": sorted(person_rows, key=lambda row_item: row_item.get("overdueMinutes", 0), reverse=True),
                }
            )

        people.sort(key=lambda item: item.get("overdueCount") or 0, reverse=True)
        return {
            "dataSource": cls.PERSON_DATA_SOURCE_LOCAL,
            "timeField": time_field,
            "thresholdMinutes": threshold_minutes,
            "totalRecordCount": active_row_count if not include_closed else len(rows),
            "overdueRecordCount": overdue_rows,
            "skippedNoPersonCount": skipped_no_person,
            "skippedNoTimeCount": skipped_no_time,
            "skippedNotOverdueCount": skipped_not_overdue,
            "personCount": len(people),
            "people": people,
        }

    @classmethod
    async def _collect_person_overdue_flat_rows_from_local_async(
        cls,
        db: AsyncSession,
        *,
        config: dict[str, Any],
    ) -> list[dict[str, Any]]:
        """
        收集本地超时工单的平铺清单（异步主方法，语义与同步版一致）。

        过滤口径与 _collect_person_overdue_data_from_local_async 一致，
        工单全量查询走 async 链，每行附带 ticket ORM 对象供规则条件求值。

        :param db: 异步数据库会话。
        :param config: 人员催办配置。
        :return: 平铺行列表。
        """
        threshold_minutes = max(int(config.get("thresholdMinutes") or 30), 1)
        time_field = cls._resolve_local_person_time_field(config.get("timeField"))
        include_closed = bool(config.get("includeClosed", False))
        closed_status_values = {"closed", "已关闭", "done", "已完成", "resolved", "已解决"}
        now = datetime.now()

        rows = (await db.execute(select(Ticket).where(Ticket.del_flag == "0"))).scalars().all()
        flat_rows: list[dict[str, Any]] = []
        for row in rows:
            row_status = str(getattr(row, "status", "") or "").strip()
            if not include_closed and row_status.lower() in closed_status_values:
                continue
            row_time = cls._parse_datetime_value(getattr(row, time_field, None))
            if not row_time:
                continue
            overdue_minutes = int((now - row_time).total_seconds() // 60)
            if overdue_minutes < threshold_minutes:
                continue
            flat_rows.append(
                {
                    "ticket": row,
                    "ticketNo": str(getattr(row, "ticket_no", "") or "").strip(),
                    # 外部链接保持原语义；平台详情页为独立键 platformDetailUrl
                    # （WEB_BASE_URL 未配置时为空串），两个键各自独立引用，不做兜底替换。
                    "detailUrl": str(getattr(row, "ticket_url", "") or "").strip(),
                    "platformDetailUrl": TicketWebLinkUtil.build_ticket_detail_url(
                        getattr(row, "ticket_id", None)
                    ),
                    # 飞书多维表格记录链接（工单留痕取值，取不到为空串不渲染）
                    "feishuRecordUrl": TicketWebLinkUtil.extract_feishu_record_url(row),
                    "title": str(getattr(row, "title", "") or "-").strip(),
                    "createdAt": row_time.strftime("%Y-%m-%d %H:%M:%S"),
                    "overdueMinutes": overdue_minutes,
                }
            )
        flat_rows.sort(key=lambda item: item.get("overdueMinutes", 0), reverse=True)
        return flat_rows

    @classmethod
    async def preview_person_overdue_statistics_async(
        cls,
        db: AsyncSession,
        *,
        config: dict[str, Any],
        user_id: int | None = None,
        email: str | None = None,
    ) -> dict[str, Any]:
        """预览按人聚合的催办统计（异步主方法：数据收集走 async 链）。"""
        logger.info(
            f"开始预览人员催办统计: user_id={user_id or '-'}, email={email or '-'}, "
            f"enabled={bool(config.get('enabled'))}, "
            f"data_source={cls._normalize_person_data_source(config.get('dataSource'))}"
        )
        config_errors = cls._validate_person_reminder_config(config)
        if config_errors:
            skip_reason = "；".join(config_errors)
            logger.warning(
                f"人员催办统计预览跳过: user_id={user_id or '-'}, email={email or '-'}, reason={skip_reason}"
            )
            return cls._build_person_reminder_skipped_result(
                config=config,
                skip_reason=skip_reason,
                config_errors=config_errors,
            )
        result = await cls._collect_person_overdue_data_async(db, config=config, user_id=user_id, email=email)
        logger.info(
            f"人员催办统计完成: person_count={result.get('personCount')}, "
            f"overdue_record_count={result.get('overdueRecordCount')}"
        )
        return result

    @classmethod
    async def run_person_overdue_reminder_async(
        cls,
        db: AsyncSession,
        *,
        config: dict[str, Any],
        trigger_source: str,
        user_id: int | None = None,
        email: str | None = None,
        is_all: bool = False,
    ) -> dict[str, Any]:
        """执行按人催办通知（异步主方法：飞书外发与推送渠道均走 async 链，事件循环零线程桥接）。"""
        if not bool(config.get("enabled")):
            logger.info(f"人员催办通知跳过: enabled=false, trigger={trigger_source}")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "人员催办开关未启用"}
        logger.info(
            "人员催办通知开始执行: "
            f"trigger={trigger_source}, data_source={cls._normalize_person_data_source(config.get('dataSource'))}, "
            f"user_id={user_id or '-'}, email={email or '-'}"
        )

        send_mode = cls._normalize_send_mode(config.get("sendMode"))
        push_ids = cls._normalize_push_ids(config.get("pushIds"))
        app_id, app_secret = cls._resolve_feishu_auth(config)
        require_push_channel = send_mode in {cls.SEND_MODE_PUSH_CONFIG, cls.SEND_MODE_HYBRID}
        require_feishu_app = send_mode in {cls.SEND_MODE_FEISHU_APP, cls.SEND_MODE_HYBRID}
        enable_push_channel = require_push_channel and bool(push_ids)
        enable_feishu_app = require_feishu_app and bool(app_id and app_secret)
        if send_mode == cls.SEND_MODE_PUSH_CONFIG and not enable_push_channel:
            logger.info(f"人员催办通知跳过: send_mode={send_mode}, pushIds 为空, trigger={trigger_source}")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "未配置催办推送渠道"}
        if send_mode == cls.SEND_MODE_FEISHU_APP and not enable_feishu_app:
            logger.info(f"人员催办通知跳过: send_mode={send_mode}, 飞书凭证缺失, trigger={trigger_source}")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "飞书应用凭证未配置"}
        if send_mode == cls.SEND_MODE_HYBRID and not (enable_push_channel or enable_feishu_app):
            logger.info(f"人员催办通知跳过: send_mode={send_mode}, 推送与应用配置都不可用, trigger={trigger_source}")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "未配置可用的催办发送渠道"}
        if send_mode == cls.SEND_MODE_HYBRID and not enable_push_channel:
            logger.warning(
                f"人员催办通知降级: send_mode=hybrid, pushIds 为空，仅使用飞书应用发送, trigger={trigger_source}"
            )
        if send_mode == cls.SEND_MODE_HYBRID and not enable_feishu_app:
            logger.warning(
                f"人员催办通知降级: send_mode=hybrid, 飞书凭证缺失，仅使用推送配置发送, trigger={trigger_source}"
            )

        config_errors = cls._validate_person_reminder_config(config)
        if config_errors:
            skip_reason = "；".join(config_errors)
            logger.warning(
                f"人员催办通知跳过: trigger={trigger_source}, user_id={user_id or '-'}, "
                f"email={email or '-'}, reason={skip_reason}"
            )
            return cls._build_person_reminder_skipped_result(
                config=config,
                skip_reason=skip_reason,
                config_errors=config_errors,
                trigger_source=trigger_source,
            )

        summary = await cls._collect_person_overdue_data_async(
            db, config=config, user_id=user_id, email=email, all=is_all
        )
        message_template = str(config.get("messageTemplate") or "").strip() or cls.DEFAULT_PERSON_TEMPLATE
        rows_markdown_template = str(config.get("rowsMarkdownTemplate") or "").strip()
        max_rows_per_person = max(int(config.get("maxRowsPerPerson") or 20), 1)

        # 固定收件人直发模式（异步链）：超时清单走 async 收集，飞书外发走 async 链。
        direct_receivers = config.get("receivers") if isinstance(config.get("receivers"), list) else []
        if direct_receivers:
            flat_rows = await cls._collect_person_overdue_flat_rows_from_local_async(db, config=config)
            return await cls._send_person_reminder_to_receivers_async(
                db,
                config=config,
                trigger_source=trigger_source,
                receivers=direct_receivers,
                message_template=message_template,
                rows_markdown_template=rows_markdown_template,
                max_rows_per_person=max_rows_per_person,
                summary=summary,
                send_mode=send_mode,
                push_ids=push_ids,
                enable_push_channel=enable_push_channel,
                enable_feishu_app=enable_feishu_app,
                app_id=app_id,
                app_secret=app_secret,
                flat_rows=flat_rows,
            )

        # 圈人规则模式（异步链）：逻辑与同步版一致，超时清单与规则求值走 async 链。
        circle_mode = str(config.get("circleMode") or "person").strip().lower()
        receiver_rules = config.get("receiverRules") if isinstance(config.get("receiverRules"), list) else []
        if circle_mode == "rule" and receiver_rules:
            flat_rows = await cls._collect_person_overdue_flat_rows_from_local_async(db, config=config)
            return await cls._send_person_reminder_by_receiver_rules_async(
                db,
                config=config,
                trigger_source=trigger_source,
                receiver_rules=receiver_rules,
                message_template=message_template,
                rows_markdown_template=rows_markdown_template,
                max_rows_per_person=max_rows_per_person,
                summary=summary,
                send_mode=send_mode,
                push_ids=push_ids,
                enable_push_channel=enable_push_channel,
                enable_feishu_app=enable_feishu_app,
                app_id=app_id,
                app_secret=app_secret,
                flat_rows=flat_rows,
            )

        sent_people = 0
        sent_push_count = 0
        sent_private_count = 0
        skipped_people = 0
        skipped_private_count = 0
        person_results: list[dict[str, Any]] = []
        for person in summary.get("people") or []:
            overdue_count = int(person.get("overdueCount") or 0)
            if overdue_count <= 0:
                skipped_people += 1
                continue
            rows = person.get("rows") if isinstance(person.get("rows"), list) else []
            rows_markdown = cls._build_rows_markdown_with_template(
                rows,
                max_rows_per_person,
                rows_markdown_template,
            )
            variables = {
                "person_name": person.get("personName") or "-",
                "threshold_minutes": summary.get("thresholdMinutes") or 0,
                "overdue_count": overdue_count,
                "rows_markdown": rows_markdown,
                "now_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "email": person.get("email") or "-",
            }
            content = cls._render_template(message_template, variables, cls.DEFAULT_PERSON_TEMPLATE)
            feishu_user = person.get("feishuUser") if isinstance(person.get("feishuUser"), dict) else {}
            open_id = str(feishu_user.get("openId") or "").strip()
            at_user_ids = [open_id] if open_id else None
            push_success_count = 0
            if enable_push_channel:
                push_success_count = await cls._send_push_messages_async(
                    db,
                    push_ids=push_ids,
                    content=content,
                    at_user_ids=at_user_ids,
                )
            private_success_count = 0
            person_email = cls._normalize_email(person.get("email"))
            if enable_feishu_app:
                logger.info(f"推送：{person_email}   --  {content}")

                if person_email:
                    private_success_count = await cls._send_feishu_text_messages_async(
                        app_id=app_id,
                        app_secret=app_secret,
                        receive_id_type="email",
                        receive_ids=[person_email],
                        content=content,
                    )
                else:
                    skipped_private_count += 1
            sent_people += 1
            sent_push_count += push_success_count
            sent_private_count += private_success_count
            person_results.append(
                {
                    "personName": person.get("personName"),
                    "email": person.get("email"),
                    "overdueCount": overdue_count,
                    "pushSuccessCount": push_success_count,
                    "privateSuccessCount": private_success_count,
                    "atOpenId": open_id or None,
                }
            )
            logger.info(
                f"人员催办发送完成: person={person.get('personName')}, overdue={overdue_count}, "
                f"push_success={push_success_count}, private_success={private_success_count}, "
                f"send_mode={send_mode}, trigger={trigger_source}"
            )

        return {
            "triggerSource": trigger_source,
            "skipped": False,
            "sendMode": send_mode,
            "personCount": summary.get("personCount"),
            "sentPeople": sent_people,
            "sentPushCount": sent_push_count,
            "sentPrivateCount": sent_private_count,
            "skippedPeople": skipped_people,
            "skippedPrivateCount": skipped_private_count,
            "statSummary": summary,
            "personResults": person_results,
        }

    @classmethod
    async def _send_person_reminder_to_receivers_async(
        cls,
        db: AsyncSession,
        *,
        config: dict[str, Any],
        trigger_source: str,
        receivers: list[str],
        message_template: str,
        rows_markdown_template: str,
        max_rows_per_person: int,
        summary: dict[str, Any],
        send_mode: str,
        push_ids: list[int],
        enable_push_channel: bool,
        enable_feishu_app: bool,
        app_id: str,
        app_secret: str,
        flat_rows: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """
        固定收件人直发模式（异步主方法，语义与同步版一致）。

        :param db: 异步数据库会话（推送渠道经 async DAO 查询）。
        :param flat_rows: 已收集的超时平铺清单（调用方经 async 收集器取得）。
        :return: 执行结果摘要。
        """
        overdue_count = len(flat_rows)
        rows_markdown = cls._build_rows_markdown_with_template(
            flat_rows,
            max_rows_per_person,
            rows_markdown_template,
        )
        sent_people = 0
        sent_push_count = 0
        sent_private_count = 0
        person_results: list[dict[str, Any]] = []
        for receiver in receivers:
            # 收件人解析：邮箱直接可用；姓名走 async 用户查询换邮箱。
            email = cls._extract_email_from_value(receiver)
            display_name = receiver
            if not email:
                user = await cls._resolve_sys_user_by_name_async(db, receiver)
                email = cls._normalize_email(getattr(user, "email", "")) if user else ""
                display_name = (
                    str(getattr(user, "nick_name", "") or getattr(user, "user_name", "") or receiver)
                    if user
                    else receiver
                )
            variables = {
                "person_name": display_name,
                "threshold_minutes": summary.get("thresholdMinutes") or 0,
                "overdue_count": overdue_count,
                "rows_markdown": rows_markdown,
                "now_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "email": email or "-",
            }
            content = cls._render_template(message_template, variables, cls.DEFAULT_PERSON_TEMPLATE)
            open_id = ""
            if email and app_id and app_secret:
                feishu_user = await cls.query_feishu_user_by_email_async(
                    app_id=app_id, app_secret=app_secret, email=email
                )
                open_id = str((feishu_user or {}).get("openId") or "").strip()
            at_user_ids = [open_id] if open_id else None
            push_success_count = 0
            if enable_push_channel:
                push_success_count = await cls._send_push_messages_async(
                    db,
                    push_ids=push_ids,
                    content=content,
                    at_user_ids=at_user_ids,
                )
            private_success_count = 0
            if enable_feishu_app:
                if email:
                    private_success_count = await cls._send_feishu_text_messages_async(
                        app_id=app_id,
                        app_secret=app_secret,
                        receive_id_type="email",
                        receive_ids=[email],
                        content=content,
                    )
                else:
                    logger.warning(
                        f"固定收件人催办私聊跳过（未解析到邮箱）: receiver={receiver}, trigger={trigger_source}"
                    )
            sent_people += 1
            sent_push_count += push_success_count
            sent_private_count += private_success_count
            person_results.append(
                {
                    "personName": display_name,
                    "email": email or None,
                    "overdueCount": overdue_count,
                    "pushSuccessCount": push_success_count,
                    "privateSuccessCount": private_success_count,
                    "atOpenId": open_id or None,
                }
            )
            logger.info(
                f"固定收件人催办发送完成: receiver={display_name}, overdue={overdue_count}, "
                f"push_success={push_success_count}, private_success={private_success_count}, trigger={trigger_source}"
            )
        return {
            "triggerSource": trigger_source,
            "skipped": False,
            "sendMode": send_mode,
            "circleMode": "receivers",
            "personCount": len(receivers),
            "sentPeople": sent_people,
            "sentPushCount": sent_push_count,
            "sentPrivateCount": sent_private_count,
            "skippedPeople": 0,
            "skippedPrivateCount": 0,
            "statSummary": summary,
            "personResults": person_results,
        }

    @classmethod
    async def _send_person_reminder_by_receiver_rules_async(
        cls,
        db: AsyncSession,
        *,
        config: dict[str, Any],
        trigger_source: str,
        receiver_rules: list[dict[str, Any]],
        message_template: str,
        rows_markdown_template: str,
        max_rows_per_person: int,
        summary: dict[str, Any],
        send_mode: str,
        push_ids: list[int],
        enable_push_channel: bool,
        enable_feishu_app: bool,
        app_id: str,
        app_secret: str,
        flat_rows: list[dict[str, Any]],
    ) -> dict[str, Any]:
        """
        圈人规则模式（异步主方法，语义与同步版一致）。

        :param db: 异步数据库会话。
        :param flat_rows: 已收集的超时平铺清单（调用方经 async 收集器取得）。
        :return: 执行结果摘要。
        """
        from modules.ticket.service.sync.ticket_group_mention_rule_service import TicketGroupMentionRuleService

        grouped: dict[str, dict[str, Any]] = {}
        skipped_no_rule = 0
        skipped_no_receiver = 0
        for row in flat_rows:
            ticket = row.get("ticket")
            resolution = await TicketGroupMentionRuleService.resolve_rule_receivers_from_ticket_async(
                db,
                ticket=ticket,
                rules=receiver_rules,
                hit_strategy=TicketGroupMentionRuleService.HIT_STRATEGY_FIRST,
            )
            if not resolution.get("hit"):
                skipped_no_rule += 1
                continue
            emails = resolution.get("emails") or []
            names = resolution.get("names") or []
            if not emails and not names:
                logger.warning(
                    f"催办圈人规则未解析出收件人，工单跳过: ticket_no={row.get('ticketNo')}, "
                    f"rule={resolution.get('ruleName') or '-'}"
                )
                skipped_no_receiver += 1
                continue
            row_payload = {k: v for k, v in row.items() if k != "ticket"}
            group_key = f"email:{emails[0]}" if emails else f"name:{names[0]}"
            entry = grouped.setdefault(
                group_key,
                {
                    "emails": [],
                    "names": [],
                    "ruleName": resolution.get("ruleName") or "",
                    "rows": [],
                },
            )
            for email in emails:
                if email not in entry["emails"]:
                    entry["emails"].append(email)
            for name in names:
                if name not in entry["names"]:
                    entry["names"].append(name)
            entry["rows"].append(row_payload)

        sent_people = 0
        sent_push_count = 0
        sent_private_count = 0
        skipped_private_count = 0
        person_results: list[dict[str, Any]] = []
        for entry in grouped.values():
            rows = entry.get("rows") or []
            overdue_count = len(rows)
            rows_markdown = cls._build_rows_markdown_with_template(
                rows,
                max_rows_per_person,
                rows_markdown_template,
            )
            display_name = entry.get("names", [None])[0] if entry.get("names") else (entry.get("emails") or ["-"])[0]
            variables = {
                "person_name": display_name or "-",
                "threshold_minutes": summary.get("thresholdMinutes") or 0,
                "overdue_count": overdue_count,
                "rows_markdown": rows_markdown,
                "now_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                "email": (entry.get("emails") or ["-"])[0] if entry.get("emails") else "-",
            }
            content = cls._render_template(message_template, variables, cls.DEFAULT_PERSON_TEMPLATE)
            open_ids: list[str] = []
            for email in entry.get("emails") or []:
                if app_id and app_secret:
                    feishu_user = await cls.query_feishu_user_by_email_async(
                        app_id=app_id, app_secret=app_secret, email=email
                    )
                    open_id = str((feishu_user or {}).get("openId") or "").strip()
                    if open_id:
                        open_ids.append(open_id)
            push_success_count = 0
            if enable_push_channel:
                push_success_count = await cls._send_push_messages_async(
                    db,
                    push_ids=push_ids,
                    content=content,
                    at_user_ids=open_ids or None,
                )
            private_success_count = 0
            if enable_feishu_app:
                if entry.get("emails"):
                    private_success_count = await cls._send_feishu_text_messages_async(
                        app_id=app_id,
                        app_secret=app_secret,
                        receive_id_type="email",
                        receive_ids=entry.get("emails") or [],
                        content=content,
                    )
                else:
                    skipped_private_count += 1
            sent_people += 1
            sent_push_count += push_success_count
            sent_private_count += private_success_count
            person_results.append(
                {
                    "personName": display_name,
                    "email": (entry.get("emails") or [None])[0],
                    "ruleName": entry.get("ruleName") or "",
                    "overdueCount": overdue_count,
                    "pushSuccessCount": push_success_count,
                    "privateSuccessCount": private_success_count,
                    "atOpenIds": open_ids or None,
                }
            )
            logger.info(
                f"催办圈人规则发送完成: receiver={display_name}, rule={entry.get('ruleName') or '-'}, "
                f"overdue={overdue_count}, push_success={push_success_count}, "
                f"private_success={private_success_count}, trigger={trigger_source}"
            )
        logger.info(
            f"催办圈人规则模式执行完成: trigger={trigger_source}, overdue_rows={len(flat_rows)}, "
            f"receiver_groups={len(grouped)}, skipped_no_rule={skipped_no_rule}, "
            f"skipped_no_receiver={skipped_no_receiver}"
        )
        return {
            "triggerSource": trigger_source,
            "skipped": False,
            "sendMode": send_mode,
            "circleMode": "rule",
            "personCount": len(grouped),
            "sentPeople": sent_people,
            "sentPushCount": sent_push_count,
            "sentPrivateCount": sent_private_count,
            "skippedPeople": skipped_no_rule + skipped_no_receiver,
            "skippedPrivateCount": skipped_private_count,
            "statSummary": summary,
            "personResults": person_results,
        }

    @classmethod
    async def _resolve_ticket_person_email_async(
        cls,
        db: AsyncSession,
        *,
        ticket: Ticket,
        person_role: str,
        person_name: str,
    ) -> str:
        """解析最终内部人员邮箱；按当前 ID 的补查使用异步查询，报告人保持独立。"""
        identity = read_final_assignment_identity(ticket, person_role)
        if identity is not None:
            # 与同步链路一致：快照失配或缺邮箱时只按当前 ID 查询，不回退外部旧人员。
            email = cls._normalize_email(identity.email)
            source = "assignment_identity"
            if not email and identity.user_id:
                user = await cls._resolve_target_user_async(db, identity.user_id, None)
                email = cls._normalize_email(getattr(user, "email", "")) if user else ""
                source = "sys_user_by_current_id"
            logger.info(
                f"群推送内部人员邮箱解析: ticket_no={ticket.ticket_no}, role={identity.role}, "
                f"source={source}, identity_matches={identity.snapshot_matches}, "
                f"resolved={bool(email)}, email={cls._mask_email_for_log(email)}"
            )
            return email
        extra_data = dict(ticket.extra_data or {}) if isinstance(ticket.extra_data, dict) else {}
        raw_payload = extra_data.get("raw_payload") if isinstance(extra_data.get("raw_payload"), dict) else {}
        external_mapping = (
            extra_data.get("external_field_mapping")
            if isinstance(extra_data.get("external_field_mapping"), dict)
            else {}
        )
        role = str(person_role or "").strip().lower()
        candidate_keys: list[str]
        if role == "reporter":
            candidate_keys = ["reporterEmail", "reporter_email", "reporterMail", "reporter_mail",
                              "reporterName", "reporter_name", "reporter"]
        elif role in {"internal_owner", "internalOwner"}:
            candidate_keys = [
                "internalOwnerEmail",
                "internal_owner_email",
                "internalOwnerName",
                "internal_owner_name",
                "internalOwner",
                "internal_owner",
            ]
        else:
            candidate_keys = [
                "currentAssigneeEmail",
                "current_assignee_email",
                "ticketAssigneeEmail",
                "ticket_assignee_email",
                "assigneeEmail",
                "assignee_email",
                "currentAssigneeName",
                "current_assignee_name",
                "assigneeName",
                "assignee_name",
                "assignee",
            ]
        direct_email, direct_key = cls._extract_email_from_payload_with_source(raw_payload, candidate_keys)
        if direct_email:
            logger.info(
                f"群推送人员邮箱解析: ticket_no={ticket.ticket_no}, role={role or '-'}, "
                f"name={person_name or '-'}, source=raw_payload, key={direct_key or '-'}, "
                f"email={cls._mask_email_for_log(direct_email)}"
            )
            return direct_email
        mapping_email, mapping_key = cls._extract_email_from_payload_with_source(external_mapping, candidate_keys)
        if mapping_email:
            logger.info(
                f"群推送人员邮箱解析: ticket_no={ticket.ticket_no}, role={role or '-'}, "
                f"name={person_name or '-'}, source=external_field_mapping, key={mapping_key or '-'}, "
                f"email={cls._mask_email_for_log(mapping_email)}"
            )
            return mapping_email
        # 从 raw_payload.fields（多维表格原始字段）中按姓名匹配人员对象提取邮箱
        raw_fields = raw_payload.get("fields") if isinstance(raw_payload.get("fields"), dict) else {}
        if raw_fields and person_name:
            fields_email = cls._extract_email_from_raw_fields_by_name(raw_fields, person_name)
            if fields_email:
                logger.info(
                    f"群推送人员邮箱解析: ticket_no={ticket.ticket_no}, role={role or '-'}, "
                    f"name={person_name or '-'}, source=raw_payload_fields_by_name, key=-, "
                    f"email={cls._mask_email_for_log(fields_email)}"
                )
                return fields_email
        user = await cls._resolve_sys_user_by_name_async(db, person_name)
        user_email = cls._normalize_email(getattr(user, "email", "")) if user else ""
        if user_email:
            logger.info(
                f"群推送人员邮箱解析: ticket_no={ticket.ticket_no}, role={role or '-'}, "
                f"name={person_name or '-'}, source=sys_user_by_name, key=-, "
                f"email={cls._mask_email_for_log(user_email)}"
            )
            return user_email
        logger.info(
            f"群推送人员邮箱解析为空: ticket_no={ticket.ticket_no}, role={role or '-'}, "
            f"name={person_name or '-'}, candidate_keys={candidate_keys}"
        )
        return ""

    @classmethod
    async def _resolve_group_mention_open_ids_async(
        cls,
        db: AsyncSession,
        *,
        ticket: Ticket,
        app_id: str,
        app_secret: str,
    ) -> tuple[list[str], list[dict[str, Any]]]:
        """解析工单提单人与当前处理人的飞书 open_id 列表（异步主方法，语义与同步版一致）。"""
        if not app_id or not app_secret:
            return [], []
        mention_candidates: list[dict[str, Any]] = []
        reporter_name = str(ticket.reporter_name or "").strip()
        if reporter_name:
            mention_candidates.append({"role": "reporter", "name": reporter_name})
        first_line_name = str(getattr(ticket, "first_line_assignee_name", "") or "").strip()
        if first_line_name:
            mention_candidates.append({"role": "first_line", "name": first_line_name})
        assignee_name = str(ticket.current_assignee_name or "").strip()
        if assignee_name:
            mention_candidates.append({"role": "assignee", "name": assignee_name})
        internal_owner_name = str(getattr(ticket, "internal_owner_name", "") or "").strip()
        if internal_owner_name:
            mention_candidates.append({"role": "internal_owner", "name": internal_owner_name})
        if not mention_candidates:
            return [], []

        open_ids: list[str] = []
        detail_rows: list[dict[str, Any]] = []
        feishu_user_cache: dict[str, dict[str, Any] | None] = {}
        for candidate in mention_candidates:
            role = str(candidate.get("role") or "").strip()
            name = str(candidate.get("name") or "").strip()
            email = await cls._resolve_ticket_person_email_async(
                db,
                ticket=ticket,
                person_role=role,
                person_name=name,
            )
            open_id = ""
            feishu_user = None
            if email:
                if email not in feishu_user_cache:
                    feishu_user_cache[email] = await cls.query_feishu_user_by_email_async(
                        app_id=app_id,
                        app_secret=app_secret,
                        email=email,
                    )
                feishu_user = feishu_user_cache.get(email)
                open_id = str((feishu_user or {}).get("openId") or "").strip()
            if open_id:
                open_ids.append(open_id)
            detail_rows.append(
                {
                    "role": role,
                    "name": name,
                    "email": email or None,
                    "openId": open_id or None,
                }
            )
        return open_ids, detail_rows

    @classmethod
    async def send_group_message_for_ticket_async(
        cls,
        db: AsyncSession,
        *,
        ticket: Ticket,
        group_config: dict[str, Any],
        scene: str,
        manual_trigger: bool = False,
        override_push_ids: list[int] | None = None,
        override_chat_ids: list[str] | None = None,
        override_template: str | None = None,
        sync_summary: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """按工单发送群消息通知（异步主方法：飞书外发走 async 链，推送渠道经桥接）。"""
        enabled = bool(group_config.get("enabled"))
        if not enabled:
            logger.info(f"群推送跳过: enabled=false, scene={scene}, ticket_no={ticket.ticket_no}")
            return {"skipped": True, "skipReason": "群推送开关未启用", "scene": scene}

        if not manual_trigger:
            # 场景开关拦截必须打工单号：AI 终态等异步回调链路只有这里的日志可定位跳过原因。
            if scene == "external_sync" and not bool(group_config.get("sendAfterExternalSync")):
                logger.info(
                    f"群推送跳过: sendAfterExternalSync=false, scene={scene}, ticket_no={ticket.ticket_no}"
                )
                return {"skipped": True, "skipReason": "外部同步后群推送未启用", "scene": scene}
            if scene == "remote_pull" and not bool(group_config.get("sendAfterRemotePull")):
                logger.info(
                    f"群推送跳过: sendAfterRemotePull=false, scene={scene}, ticket_no={ticket.ticket_no}"
                )
                return {"skipped": True, "skipReason": "远端拉取后群推送未启用", "scene": scene}
        send_mode = cls._normalize_send_mode(group_config.get("sendMode"))
        app_id, app_secret = cls._resolve_feishu_auth(group_config)
        ticket_priority = cls._resolve_priority_from_ticket(ticket)
        # 条件路由需要 status_name 引用工作流状态显示名；实时查工作流，
        # 与推送条件（should_skip_auto_group_push_by_condition）取值口径一致。
        from modules.ticket.dao.ticket_dao import TicketDao

        workflow_status = await TicketDao.get_workflow_status_by_code(db, str(ticket.status or "").strip())
        route_status_name = str(getattr(workflow_status, "name", "") or "").strip()
        push_ids, chat_ids, route_info = cls._resolve_group_route_targets(
            group_config=group_config,
            ticket_priority=ticket_priority,
            override_push_ids=override_push_ids,
            override_chat_ids=override_chat_ids,
            ticket=ticket,
            status_name=route_status_name,
        )
        require_push_channel = send_mode in {cls.SEND_MODE_PUSH_CONFIG, cls.SEND_MODE_HYBRID}
        require_feishu_app = send_mode in {cls.SEND_MODE_FEISHU_APP, cls.SEND_MODE_HYBRID}
        enable_push_channel = require_push_channel and bool(push_ids)
        enable_feishu_app = require_feishu_app and bool(chat_ids and app_id and app_secret)
        if send_mode == cls.SEND_MODE_PUSH_CONFIG and not enable_push_channel:
            logger.info(f"群推送跳过: send_mode={send_mode}, pushIds 为空, ticket_no={ticket.ticket_no}")
            return {"skipped": True, "skipReason": "未配置群推送渠道", "scene": scene}
        if send_mode == cls.SEND_MODE_FEISHU_APP and not chat_ids:
            logger.info(f"群推送跳过: send_mode={send_mode}, appChatIds 为空, ticket_no={ticket.ticket_no}")
            return {"skipped": True, "skipReason": "未配置群 chat_id", "scene": scene}
        if send_mode == cls.SEND_MODE_FEISHU_APP and (not app_id or not app_secret):
            logger.info(f"群推送跳过: send_mode={send_mode}, 飞书凭证缺失, ticket_no={ticket.ticket_no}")
            return {"skipped": True, "skipReason": "飞书应用凭证未配置", "scene": scene}
        if send_mode == cls.SEND_MODE_HYBRID and not (enable_push_channel or enable_feishu_app):
            logger.info(f"群推送跳过: send_mode={send_mode}, 渠道均不可用, ticket_no={ticket.ticket_no}")
            return {"skipped": True, "skipReason": "未配置可用的群推送渠道", "scene": scene}
        if send_mode == cls.SEND_MODE_HYBRID and not enable_push_channel:
            logger.warning(f"群推送降级: ticket_no={ticket.ticket_no}, send_mode=hybrid, pushIds 为空，仅应用身份发送")
        if send_mode == cls.SEND_MODE_HYBRID and not enable_feishu_app:
            logger.warning(
                f"群推送降级: ticket_no={ticket.ticket_no}, send_mode=hybrid, 应用 chat_id/凭证不可用，仅推送配置发送"
            )

        message_template = str(override_template or "").strip()
        if not message_template:
            manual_template = str(group_config.get("manualTemplate") or "").strip()
            default_template = str(group_config.get("template") or "").strip()
            message_template = manual_template if manual_trigger and manual_template else default_template

        template_variables = cls._build_group_ticket_variables(ticket, sync_summary=sync_summary)
        # 圈人规则优先（异步链）：规则命中用规则结果决定 ${mention_at}；
        # 四角色始终解析（同批邮箱走短 TTL 缓存不重复外呼），保证
        # ${report_at}/${first_line_at}/${assignee_at} 等单角色变量不受规则命中影响。
        legacy_open_ids, legacy_targets = await cls._resolve_group_mention_open_ids_async(
            db,
            ticket=ticket,
            app_id=app_id,
            app_secret=app_secret,
        )
        rule_open_ids, rule_targets, rule_hit = await cls._resolve_group_mention_by_rules_or_legacy_async(
            db,
            ticket=ticket,
            group_config=group_config,
            app_id=app_id,
            app_secret=app_secret,
            legacy_open_ids=legacy_open_ids,
            legacy_targets=legacy_targets,
        )
        template_variables.update(
            cls._build_group_mention_template_variables(rule_targets, legacy_targets=legacy_targets)
        )
        mention_open_ids = rule_open_ids
        mention_targets = rule_targets
        if rule_hit:
            logger.info(
                f"群推送圈人变量口径: ticket_no={ticket.ticket_no}, "
                f"mention=规则结果({len(rule_open_ids)}人), 单角色变量=四角色结果({len(legacy_open_ids)}人)"
            )
        content = cls._render_template(message_template, template_variables, cls.DEFAULT_GROUP_TEMPLATE)
        content_has_explicit_mentions = "<at user_id=" in content
        logger.info(
            f"群推送消息内容: ticket_no={ticket.ticket_no}, scene={scene}, "
            f"send_mode={send_mode}, push_ids={push_ids}, chat_ids={chat_ids}, "
            f"mention_targets={mention_targets}, content={content}"
        )
        push_success_count = 0
        if enable_push_channel:
            push_success_count = await cls._send_push_messages_async(
                db,
                push_ids=push_ids,
                content=content,
                at_user_ids=None if content_has_explicit_mentions else mention_open_ids or None,
            )
        app_success_count = 0
        feishu_message_refs: list[dict[str, Any]] = []
        if enable_feishu_app:
            feishu_message_refs = await cls._send_feishu_text_messages_with_details_async(
                app_id=app_id,
                app_secret=app_secret,
                receive_id_type="chat_id",
                receive_ids=chat_ids,
                content=content,
                mention_open_ids=None if content_has_explicit_mentions else mention_open_ids,
            )
            app_success_count = len(feishu_message_refs)
        logger.info(
            f"群推送发送完成: ticket_no={ticket.ticket_no}, scene={scene}, "
            f"ticket_priority={ticket_priority or '-'}, push_success_count={push_success_count}, "
            f"app_success_count={app_success_count}, send_mode={send_mode}, "
            f"mention_count={len(mention_open_ids)}"
        )
        return {
            "skipped": False,
            "scene": scene,
            "ticketNo": ticket.ticket_no,
            "ticketPriority": ticket_priority or None,
            "sendMode": send_mode,
            "routeInfo": route_info,
            "pushCount": len(push_ids),
            "pushSuccessCount": push_success_count,
            "chatCount": len(chat_ids),
            "chatSuccessCount": app_success_count,
            "feishuMessageRefs": feishu_message_refs,
            "mentionOpenIds": mention_open_ids,
            "mentionTargets": mention_targets,
            "templateVariables": template_variables,
        }

    @classmethod
    async def _collect_ticket_summary_from_local_async(
        cls,
        db: AsyncSession,
        *,
        start_time: datetime,
        end_time: datetime,
        time_field: str,
        include_closed: bool,
    ) -> dict[str, Any]:
        """使用本地工单数据统计状态/分类/优先级（异步主方法，过滤条件与同步版一致）。"""
        normalized_time_field = cls._resolve_summary_time_field(time_field)
        time_column = getattr(Ticket, normalized_time_field, Ticket.create_time)
        stmt = select(Ticket).where(Ticket.del_flag == "0", time_column >= start_time, time_column <= end_time)
        if not include_closed:
            stmt = stmt.where(~Ticket.status.in_(["CLOSED", "closed", "已关闭"]))
        rows = (await db.execute(stmt)).scalars().all()

        status_counter: dict[str, int] = {}
        category_counter: dict[str, int] = {}
        priority_counter: dict[str, int] = {}
        for row in rows:
            status_value = str(getattr(row, "status", "") or "").strip() or "未知状态"
            category_value = str(getattr(row, "category_name", "") or "").strip() or "未分类"
            priority_value = cls._resolve_priority_from_ticket(row) or "未知优先级"
            status_counter[status_value] = status_counter.get(status_value, 0) + 1
            category_counter[category_value] = category_counter.get(category_value, 0) + 1
            priority_counter[priority_value] = priority_counter.get(priority_value, 0) + 1

        return {
            "dataSource": cls.SUMMARY_DATA_SOURCE_LOCAL,
            "timeField": normalized_time_field,
            "startTime": start_time.strftime("%Y-%m-%d %H:%M:%S"),
            "endTime": end_time.strftime("%Y-%m-%d %H:%M:%S"),
            "totalCount": len(rows),
            "sourceRecordCount": len(rows),
            "skippedNoTimeCount": 0,
            "skippedOutOfRangeCount": 0,
            "skippedClosedCount": 0,
            "statusCounter": status_counter,
            "categoryCounter": category_counter,
            "priorityCounter": priority_counter,
        }

    @classmethod
    async def _collect_ticket_summary_from_bitable_async(
        cls,
        *,
        config: dict[str, Any],
        start_time: datetime,
        end_time: datetime,
        include_closed: bool,
    ) -> dict[str, Any]:
        """使用飞书多维表格数据统计状态/分类/优先级（异步主方法，查询走 async 链）。"""
        status_field = str(config.get("statusField") or "状态").strip() or "状态"
        category_field = str(config.get("categoryField") or "分类").strip() or "分类"
        priority_field = str(config.get("priorityField") or "优先级").strip() or "优先级"
        time_field = cls._resolve_bitable_summary_time_field(config.get("bitableTimeField"))
        records = await cls.query_bitable_records_async(config)

        status_counter: dict[str, int] = {}
        category_counter: dict[str, int] = {}
        priority_counter: dict[str, int] = {}
        skipped_no_time = 0
        skipped_out_of_range = 0
        skipped_closed = 0
        included_count = 0

        for record in records:
            fields = record.get("fields") if isinstance(record.get("fields"), dict) else {}
            record_time = cls._extract_record_time(record, time_field)
            if not record_time:
                skipped_no_time += 1
                continue
            if record_time < start_time or record_time > end_time:
                skipped_out_of_range += 1
                continue

            status_value = cls._normalize_summary_counter_label(fields.get(status_field)) or "未知状态"
            if not include_closed and cls._is_closed_status_value(status_value):
                skipped_closed += 1
                continue
            category_value = cls._normalize_summary_counter_label(fields.get(category_field)) or "未分类"
            priority_value = (
                cls._normalize_priority(cls._normalize_summary_counter_label(fields.get(priority_field)))
                or "未知优先级"
            )
            status_counter[status_value] = status_counter.get(status_value, 0) + 1
            category_counter[category_value] = category_counter.get(category_value, 0) + 1
            priority_counter[priority_value] = priority_counter.get(priority_value, 0) + 1
            included_count += 1

        return {
            "dataSource": cls.SUMMARY_DATA_SOURCE_BITABLE,
            "timeField": time_field or "created_time",
            "startTime": start_time.strftime("%Y-%m-%d %H:%M:%S"),
            "endTime": end_time.strftime("%Y-%m-%d %H:%M:%S"),
            "totalCount": included_count,
            "sourceRecordCount": len(records),
            "skippedNoTimeCount": skipped_no_time,
            "skippedOutOfRangeCount": skipped_out_of_range,
            "skippedClosedCount": skipped_closed,
            "statusCounter": status_counter,
            "categoryCounter": category_counter,
            "priorityCounter": priority_counter,
        }

    @classmethod
    async def _collect_ticket_summary_async(
        cls,
        db: AsyncSession,
        *,
        config: dict[str, Any],
        start_time: datetime,
        end_time: datetime,
        time_field: str,
        include_closed: bool,
    ) -> dict[str, Any]:
        """在指定时间窗口内统计工单状态/分类/优先级数量（异步主方法，按数据源分派）。"""
        data_source = cls._normalize_summary_data_source(config.get("dataSource"))
        if data_source == cls.SUMMARY_DATA_SOURCE_BITABLE:
            return await cls._collect_ticket_summary_from_bitable_async(
                config=config,
                start_time=start_time,
                end_time=end_time,
                include_closed=include_closed,
            )
        return await cls._collect_ticket_summary_from_local_async(
            db,
            start_time=start_time,
            end_time=end_time,
            time_field=time_field,
            include_closed=include_closed,
        )

    @classmethod
    async def _build_summary_ai_text_async(
        cls,
        db: AsyncSession,
        *,
        config: dict[str, Any],
        summary: dict[str, Any],
    ) -> tuple[str, dict[str, Any]]:
        """调用轻量 AI 生成汇总统计解读（异步主方法：批10/批11 后 DAO、提示词与模型调用全链直 await）。"""
        if not bool(config.get("aiEnabled")):
            return "", {"skipped": True, "skipReason": "aiEnabled=false"}
        provider_code = str(config.get("aiProviderCode") or "").strip()
        prompt_code = str(config.get("aiPromptCode") or "").strip()
        if not provider_code or not prompt_code:
            return "", {
                "skipped": True,
                "skipReason": "未配置 aiProviderCode 或 aiPromptCode",
                "providerCode": provider_code,
                "promptCode": prompt_code,
            }

        provider = await AiProviderDao.get_ai_provider_by_code_async(db, provider_code)
        if not provider or not bool(getattr(provider, "enabled", True)):
            return "", {
                "skipped": True,
                "skipReason": "Provider不存在或已停用",
                "providerCode": provider_code,
                "promptCode": prompt_code,
            }
        prompt_templates = await AiPromptTemplateService.get_prompt_template_texts_by_codes_async(db, [prompt_code])
        if not prompt_templates:
            return "", {
                "skipped": True,
                "skipReason": "提示词模板不存在或未启用",
                "providerCode": provider_code,
                "promptCode": prompt_code,
            }
        prompt_template = prompt_templates[0]
        system_prompt = AiPromptTemplateService.render_prompt_text(
            prompt_template.get("promptContent") or "",
            {
                "start_time": summary.get("startTime"),
                "end_time": summary.get("endTime"),
                "total_count": summary.get("totalCount"),
                "data_source": summary.get("dataSource"),
                "summary_json": json.dumps(summary or {}, ensure_ascii=False, default=str),
            },
        )
        user_prompt = cls._build_summary_ai_user_prompt(summary)
        try:
            ai_text, _ = await TicketLightAiService._call_model_api_async(
                provider=provider,
                system_prompt=system_prompt,
                user_prompt=user_prompt,
                temperature=0.2,
            )
            return str(ai_text or "").strip(), {
                "skipped": False,
                "providerCode": provider_code,
                "promptCode": prompt_code,
            }
        except Exception as exc:
            logger.warning(f"工单汇总AI解读失败: provider={provider_code}, prompt={prompt_code}, error={exc}")
            return "", {
                "skipped": True,
                "providerCode": provider_code,
                "promptCode": prompt_code,
                "error": str(exc),
            }

    @classmethod
    async def run_ticket_summary_report_async(
        cls,
        db: AsyncSession,
        *,
        config: dict[str, Any],
        trigger_source: str,
        start_time: datetime | None = None,
        end_time: datetime | None = None,
    ) -> dict[str, Any]:
        """执行工单汇总统计通知（异步主方法：统计与飞书外发走 async 链，AI 解读经桥接）。"""
        if not bool(config.get("enabled")):
            logger.info(f"工单汇总通知跳过: enabled=false, trigger={trigger_source}")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "汇总通知开关未启用"}

        data_source = cls._normalize_summary_data_source(config.get("dataSource"))
        config_errors = cls._validate_summary_report_config(config)
        if config_errors:
            skip_reason = "；".join(config_errors)
            logger.warning(
                f"工单汇总通知跳过: trigger={trigger_source}, data_source={data_source}, reason={skip_reason}"
            )
            return {
                "triggerSource": trigger_source,
                "skipped": True,
                "skipReason": skip_reason,
                "configErrors": config_errors,
                "dataSource": data_source,
            }

        time_field = cls._resolve_summary_time_field(config.get("timeField"))
        include_closed = bool(config.get("includeClosed", True))
        now = datetime.now()
        resolved_end_time = end_time
        if resolved_end_time is None:
            resolved_end_time = cls._parse_datetime_value(config.get("endTime"))
        if resolved_end_time is None:
            end_delay_minutes = max(cls._safe_int(config.get("endDelayMinutes")) or 0, 0)
            resolved_end_time = now - timedelta(minutes=end_delay_minutes)

        resolved_start_time = start_time
        if resolved_start_time is None:
            resolved_start_time = cls._parse_datetime_value(config.get("startTime"))
        if resolved_start_time is None:
            window_minutes = max(cls._safe_int(config.get("windowMinutes")) or 60, 1)
            resolved_start_time = resolved_end_time - timedelta(minutes=window_minutes)

        if resolved_start_time > resolved_end_time:
            resolved_start_time, resolved_end_time = resolved_end_time, resolved_start_time

        summary = await cls._collect_ticket_summary_async(
            db,
            config=config,
            start_time=resolved_start_time,
            end_time=resolved_end_time,
            time_field=time_field,
            include_closed=include_closed,
        )
        ai_summary_text, ai_summary_meta = await cls._build_summary_ai_text_async(db, config=config, summary=summary)
        if ai_summary_text:
            ai_summary = ai_summary_text
        elif str(ai_summary_meta.get("error") or "").strip():
            ai_summary = f"AI处理失败：{ai_summary_meta.get('error')}"
        elif str(ai_summary_meta.get("skipReason") or "").strip():
            ai_summary = f"未启用AI处理：{ai_summary_meta.get('skipReason')}"
        else:
            ai_summary = "未启用AI处理"

        message_template = str(config.get("messageTemplate") or "").strip() or cls.DEFAULT_SUMMARY_TEMPLATE
        variables = {
            "data_source": summary.get("dataSource"),
            "start_time": summary.get("startTime"),
            "end_time": summary.get("endTime"),
            "time_field": summary.get("timeField"),
            "total_count": summary.get("totalCount"),
            "status_summary": cls._build_counter_markdown(summary.get("statusCounter") or {}),
            "category_summary": cls._build_counter_markdown(summary.get("categoryCounter") or {}),
            "priority_summary": cls._build_counter_markdown(summary.get("priorityCounter") or {}),
            "ai_summary": ai_summary,
            "now_time": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        }
        content = cls._render_template(message_template, variables, cls.DEFAULT_SUMMARY_TEMPLATE)

        send_mode = cls._normalize_send_mode(config.get("sendMode"))
        push_ids = cls._normalize_push_ids(config.get("pushIds"))
        chat_ids = cls._normalize_chat_ids(config.get("appChatIds"))
        app_id, app_secret = cls._resolve_feishu_auth(config)
        require_push_channel = send_mode in {cls.SEND_MODE_PUSH_CONFIG, cls.SEND_MODE_HYBRID}
        require_feishu_app = send_mode in {cls.SEND_MODE_FEISHU_APP, cls.SEND_MODE_HYBRID}
        enable_push_channel = require_push_channel and bool(push_ids)
        enable_feishu_app = require_feishu_app and bool(chat_ids and app_id and app_secret)
        if send_mode == cls.SEND_MODE_PUSH_CONFIG and not enable_push_channel:
            logger.info(f"工单汇总通知跳过: send_mode={send_mode}, pushIds 为空")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "未配置汇总推送渠道"}
        if send_mode == cls.SEND_MODE_FEISHU_APP and not chat_ids:
            logger.info(f"工单汇总通知跳过: send_mode={send_mode}, appChatIds 为空")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "未配置汇总群 chat_id"}
        if send_mode == cls.SEND_MODE_FEISHU_APP and (not app_id or not app_secret):
            logger.info(f"工单汇总通知跳过: send_mode={send_mode}, 飞书凭证缺失")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "飞书应用凭证未配置"}
        if send_mode == cls.SEND_MODE_HYBRID and not (enable_push_channel or enable_feishu_app):
            logger.info(f"工单汇总通知跳过: send_mode={send_mode}, 推送与应用配置都不可用")
            return {"triggerSource": trigger_source, "skipped": True, "skipReason": "未配置可用的汇总发送渠道"}
        if send_mode == cls.SEND_MODE_HYBRID and not enable_push_channel:
            logger.warning("工单汇总通知降级: send_mode=hybrid, pushIds 为空，仅应用身份发送")
        if send_mode == cls.SEND_MODE_HYBRID and not enable_feishu_app:
            logger.warning("工单汇总通知降级: send_mode=hybrid, 应用 chat_id/凭证不可用，仅推送配置发送")

        push_success_count = 0
        if enable_push_channel:
            push_success_count = await cls._send_push_messages_async(
                db, push_ids=push_ids, content=content, at_user_ids=None
            )
        chat_success_count = 0
        if enable_feishu_app:
            chat_success_count = await cls._send_feishu_text_messages_async(
                app_id=app_id,
                app_secret=app_secret,
                receive_id_type="chat_id",
                receive_ids=chat_ids,
                content=content,
            )

        logger.info(
            f"工单汇总通知发送完成: trigger={trigger_source}, send_mode={send_mode}, "
            f"data_source={summary.get('dataSource')}, push_success_count={push_success_count}, "
            f"chat_success_count={chat_success_count}, total_count={summary.get('totalCount')}, "
            f"time_field={summary.get('timeField')}, ai_enabled={bool(config.get('aiEnabled'))}"
        )
        return {
            "triggerSource": trigger_source,
            "skipped": False,
            "sendMode": send_mode,
            "pushCount": len(push_ids),
            "pushSuccessCount": push_success_count,
            "chatCount": len(chat_ids),
            "chatSuccessCount": chat_success_count,
            "statSummary": summary,
            "messageVariables": variables,
            "aiSummaryMeta": ai_summary_meta,
        }


    @classmethod
    async def send_configured_notification_async(
        cls,
        db: AsyncSession,
        *,
        config: dict[str, Any],
        content: str,
        feishu_card: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """
        按通用渠道配置发送文本或飞书卡片通知（异步主方法，语义与同步版一致：
        推送渠道走 MessageHandler.push_async，飞书应用渠道走批6/7 async 链）。
        :param db: 异步数据库会话。
        :param config: 包含 sendMode、pushIds、appChatIds、appId、appSecret 的通知配置。
        :param content: 推送配置和飞书文本消息使用的正文。
        :param feishu_card: 可选飞书交互卡片，传入后飞书应用渠道发送卡片。
        :return: 各渠道发送结果摘要。
        """
        send_mode = cls._normalize_send_mode(config.get("sendMode"))
        push_ids = cls._normalize_push_ids(config.get("pushIds"))
        chat_ids = cls._normalize_chat_ids(config.get("appChatIds"))
        app_id, app_secret = cls._resolve_feishu_auth(config)
        enable_push = send_mode in {cls.SEND_MODE_PUSH_CONFIG, cls.SEND_MODE_HYBRID} and bool(push_ids)
        enable_feishu = (
            send_mode in {cls.SEND_MODE_FEISHU_APP, cls.SEND_MODE_HYBRID}
            and bool(chat_ids and app_id and app_secret)
        )
        if not enable_push and not enable_feishu:
            reason = "未配置可用通知渠道"
            logger.info(f"通用通知跳过: send_mode={send_mode}, reason={reason}")
            return {"skipped": True, "skipReason": reason, "sendMode": send_mode}

        push_success_count = (
            await cls._send_push_messages_async(db, push_ids=push_ids, content=content) if enable_push else 0
        )
        if enable_feishu:
            chat_success_count = (
                await cls.send_feishu_card_messages_async(
                    app_id=app_id,
                    app_secret=app_secret,
                    chat_ids=chat_ids,
                    card=feishu_card,
                )
                if isinstance(feishu_card, dict)
                else await cls._send_feishu_text_messages_async(
                    app_id=app_id,
                    app_secret=app_secret,
                    receive_id_type="chat_id",
                    receive_ids=chat_ids,
                    content=content,
                )
            )
        else:
            chat_success_count = 0
        return {
            "skipped": False,
            "sendMode": send_mode,
            "pushCount": len(push_ids),
            "pushSuccessCount": push_success_count,
            "chatCount": len(chat_ids),
            "chatSuccessCount": chat_success_count,
        }
