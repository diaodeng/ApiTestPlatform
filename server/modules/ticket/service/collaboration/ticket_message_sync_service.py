import asyncio
import hashlib
import json
import re
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.dao.ticket_group_push_anchor_dao import TicketGroupPushAnchorDao
from modules.ticket.entity.do.ticket_do import Ticket
from modules.ticket.entity.do.ticket_group_push_anchor_do import TicketGroupPushAnchor
from modules.ticket.service.collaboration.ticket_comment_core_service import TicketCommentCoreService
from modules.ticket.service.collaboration.ticket_comment_file_service import TicketCommentFileService
from modules.ticket.service.collaboration.ticket_feishu_command_service import TicketFeishuCommandService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService
from modules.ticket.util.ticket_feishu_bitable_util import FeishuBitableUtil
from utils.log_util import logger


class TicketMessageSyncService:
    """
    工单评论多端同步服务，处理飞书话题消息入站、评论幂等和可选多维表格回写。
    """

    SOURCE_TYPE_FEISHU_THREAD = "feishu_thread"

    # 非文本消息类型：无正文但需保留评论记录（文本用占位标识，原始内容键存 attachments）。
    # 2026-10-13 起支持，此前这些消息因无文本被 empty_message_id_or_text 拦截整条丢弃
    NON_TEXT_MSG_TYPES = {"image", "file", "media", "audio", "sticker"}
    NON_TEXT_MSG_TYPE_LABELS = {
        "image": "[图片]",
        "file": "[文件]",
        "media": "[视频]",
        "audio": "[音频]",
        "sticker": "[表情包]",
        # 2026-10-27 扩展：卡片/任务/合并转发有正文解析器（interactive/todo 解析失败
        # 时回退这些占位符），merge_forward 无解析器直接占位
        "interactive": "[卡片消息]",
        "todo": "[任务]",
        "merge_forward": "[合并转发]",
    }
    # 2026-11-29 prod 实锤：schema 2.0 卡片（AI 分析结果回帖等）经消息 API 拉取时，
    # 飞书服务端返回降级兼容骨架（title 保留真实标题 + elements 为 [图片, 升级提示文案]），
    # 该文案是飞书给旧端兼容生成的占位内容，不是真实卡片正文，不能当评论正文入库
    CARD_V2_DOWNGRADE_PLACEHOLDER = "请升级至最新版本客户端，以查看内容"
    META_KEY = "external_sync"

    @classmethod
    def _safe_getattr(cls, target: Any, name: str, default: Any = None) -> Any:
        """
        安全读取 SDK 对象或字典字段。
        :param target: SDK 模型对象或字典
        :param name: 字段名
        :param default: 字段不存在时的默认值
        :return: 字段值
        """
        if isinstance(target, dict):
            return target.get(name, default)
        return getattr(target, name, default)

    @classmethod
    def _normalize_sdk_mention(cls, value: Any) -> dict[str, Any]:
        """
        将 SDK Mention 模型对象转换为 webhook 等价的纯 dict（公开链路均可按 dict 消费）。

        实现过程：
        - SDK 长连接事件的 mentions 是 lark_oapi Mention 模型对象（非 dict），
          直接透传会被下游 _normalize_message_mentions 的 isinstance(value, dict)
          守卫全部跳过，导致 @占位符不还原（2026-10-13 生产实锤：ws 通道评论
          显示 @_user_1 原文）；
        - webhook 事件 mentions 形态为 {"key", "name", "id": {"open_id", "user_id", "union_id"}}，
          模型对象按 attribute_map/属性名逐字段映射为该形态。

        :param value: SDK Mention 模型对象
        :return: webhook 等价 dict；非模型对象返回空 dict
        """
        if isinstance(value, dict):
            return value
        key = str(cls._safe_getattr(value, "key", "") or "").strip()
        if not key:
            return {}
        raw_id = cls._safe_getattr(value, "id", None)
        return {
            "key": key,
            "name": str(cls._safe_getattr(value, "name", "") or ""),
            "id": {
                "open_id": str(cls._safe_getattr(raw_id, "open_id", "") or ""),
                "user_id": str(cls._safe_getattr(raw_id, "user_id", "") or ""),
                "union_id": str(cls._safe_getattr(raw_id, "union_id", "") or ""),
            },
            "tenant_key": str(cls._safe_getattr(value, "tenant_key", "") or ""),
        }

    @classmethod
    def build_sdk_event_payload(cls, sdk_event: Any) -> dict[str, Any]:
        """
        将飞书官方 SDK 长连接事件转换为 webhook 等价事件体（公开方法，供派发服务在
        SDK 回调线程内调用；纯内存转换，无 DB/网络副作用）。
        :param sdk_event: lark_oapi 推送的 P2ImMessageReceiveV1 事件对象
        :return: 可复用 handle_feishu_message_event 的标准事件字典
        """
        header = cls._safe_getattr(sdk_event, "header", None)
        event_data = cls._safe_getattr(sdk_event, "event", None)
        sender = cls._safe_getattr(event_data, "sender", None)
        sender_id = cls._safe_getattr(sender, "sender_id", None)
        message = cls._safe_getattr(event_data, "message", None)
        message_mentions = cls._safe_getattr(message, "mentions", [])
        # SDK 事件 mentions 是模型对象，必须转为纯 dict（纯内存事件体原则，
        # 且下游 mentions 归一化只认 dict 形态）
        normalized_mentions = [
            normalized
            for normalized in (
                cls._normalize_sdk_mention(item) for item in (message_mentions or [])
            )
            if normalized
        ]
        return {
            "schema": cls._safe_getattr(sdk_event, "schema", ""),
            "header": {
                "event_id": cls._safe_getattr(header, "event_id", ""),
                "token": cls._safe_getattr(header, "token", ""),
                "create_time": cls._safe_getattr(header, "create_time", ""),
                "event_type": cls._safe_getattr(header, "event_type", "im.message.receive_v1"),
                "tenant_key": cls._safe_getattr(header, "tenant_key", ""),
                "app_id": cls._safe_getattr(header, "app_id", ""),
            },
            "event": {
                "sender": {
                    "sender_id": {
                        "user_id": cls._safe_getattr(sender_id, "user_id", ""),
                        "open_id": cls._safe_getattr(sender_id, "open_id", ""),
                        "union_id": cls._safe_getattr(sender_id, "union_id", ""),
                    },
                    "sender_type": cls._safe_getattr(sender, "sender_type", ""),
                    "tenant_key": cls._safe_getattr(sender, "tenant_key", ""),
                },
                "message": {
                    "message_id": cls._safe_getattr(message, "message_id", ""),
                    "root_id": cls._safe_getattr(message, "root_id", ""),
                    "parent_id": cls._safe_getattr(message, "parent_id", ""),
                    "create_time": cls._safe_getattr(message, "create_time", ""),
                    "update_time": cls._safe_getattr(message, "update_time", ""),
                    "chat_id": cls._safe_getattr(message, "chat_id", ""),
                    "thread_id": cls._safe_getattr(message, "thread_id", ""),
                    "chat_type": cls._safe_getattr(message, "chat_type", ""),
                    "message_type": cls._safe_getattr(message, "message_type", ""),
                    "content": cls._safe_getattr(message, "content", ""),
                    "mentions": normalized_mentions,
                },
            },
        }

    @classmethod
    def handle_feishu_sdk_message_event(cls, db: Session, sdk_event: Any) -> dict[str, Any]:
        """
        处理飞书官方 SDK 长连接消息事件（同步兼容入口，仅供既有测试或脚本使用；
        长连接主链路已改为经派发服务走异步版本）。
        :param db: 数据库会话
        :param sdk_event: lark_oapi 长连接回调事件对象
        :return: 处理结果摘要
        """
        payload = cls.build_sdk_event_payload(sdk_event)
        return cls.handle_feishu_message_event(db, payload, inbound_channel="ws")

    @classmethod
    def _text_sha256(cls, value: Any) -> str:
        """
        计算评论内容哈希，用于跨来源去重。
        :param value: 原始内容
        :return: SHA256 摘要
        """
        normalized = str(value or "").strip()
        if not normalized:
            return ""
        return hashlib.sha256(normalized.encode("utf-8")).hexdigest()

    @classmethod
    def _extract_mention_key(cls, value: Any) -> str:
        """
        从飞书 mention 对象中提取正文占位符 key。
        :param value: mention 原始对象
        :return: `@_user_1` 这类占位符；缺失返回空字符串
        """
        if not isinstance(value, dict):
            return ""
        return str(value.get("key") or value.get("mention_key") or value.get("mentionKey") or "").strip()

    @classmethod
    def _extract_mention_name(cls, value: Any) -> str:
        """
        从飞书 mention 对象中提取展示名称。
        :param value: mention 原始对象
        :return: 用户展示名称；缺失返回空字符串
        """
        if not isinstance(value, dict):
            return ""
        raw_id = value.get("id") if isinstance(value.get("id"), dict) else {}
        for item in (
            value.get("name"),
            value.get("user_name"),
            value.get("userName"),
            raw_id.get("name"),
            raw_id.get("user_name"),
            raw_id.get("userName"),
        ):
            text = str(item or "").strip()
            if text:
                return text
        return ""

    @classmethod
    def _extract_mention_open_id(cls, value: Any) -> str:
        """
        从飞书 mention 对象中提取 open_id。
        :param value: mention 原始对象
        :return: open_id；缺失返回空字符串
        """
        if not isinstance(value, dict):
            return ""
        raw_id = value.get("id") if isinstance(value.get("id"), dict) else {}
        return str(
            value.get("open_id")
            or value.get("openId")
            or raw_id.get("open_id")
            or raw_id.get("openId")
            or ""
        ).strip()

    @classmethod
    def _extract_mention_user_id(cls, value: Any) -> str:
        """
        从飞书 mention 对象中提取 user_id。
        :param value: mention 原始对象
        :return: user_id；缺失返回空字符串
        """
        if not isinstance(value, dict):
            return ""
        raw_id = value.get("id") if isinstance(value.get("id"), dict) else {}
        return str(
            value.get("user_id")
            or value.get("userId")
            or raw_id.get("user_id")
            or raw_id.get("userId")
            or ""
        ).strip()

    @classmethod
    def _extract_mention_union_id(cls, value: Any) -> str:
        """
        从飞书 mention 对象中提取 union_id。
        :param value: mention 原始对象
        :return: union_id；缺失返回空字符串
        """
        if not isinstance(value, dict):
            return ""
        raw_id = value.get("id") if isinstance(value.get("id"), dict) else {}
        return str(
            value.get("union_id")
            or value.get("unionId")
            or raw_id.get("union_id")
            or raw_id.get("unionId")
            or ""
        ).strip()

    @classmethod
    def _normalize_message_mentions(cls, mentions: Any) -> list[dict[str, Any]]:
        """
        归一化飞书消息 mentions，建立正文占位符到用户信息的映射。
        :param mentions: 飞书 message.mentions 原始值
        :return: 归一化后的 mention 列表
        """
        if not isinstance(mentions, list):
            return []
        result: list[dict[str, Any]] = []
        seen_keys: set[str] = set()
        for item in mentions:
            if not isinstance(item, dict):
                continue
            key = cls._extract_mention_key(item)
            if not key or key in seen_keys:
                continue
            open_id = cls._extract_mention_open_id(item)
            name = cls._extract_mention_name(item) or open_id or key
            result.append(
                {
                    "key": key,
                    "name": name,
                    "openId": open_id,
                    "userId": cls._extract_mention_user_id(item),
                    "unionId": cls._extract_mention_union_id(item),
                }
            )
            seen_keys.add(key)
        return result

    @classmethod
    def _replace_mention_keys_with_names(cls, text: str, mentions: list[dict[str, Any]]) -> str:
        """
        将飞书正文里的 `@_user_1` 占位符替换为 `@用户名`。
        :param text: 原始消息文本
        :param mentions: 归一化 mention 列表
        :return: 可读文本
        """
        result = str(text or "")
        for mention in mentions:
            key = str(mention.get("key") or "").strip()
            name = str(mention.get("name") or "").strip()
            if key and name:
                result = result.replace(key, f"@{name}")
        return result.strip()

    @classmethod
    def _build_text_segments_from_mentions(cls, text: str, mentions: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """
        根据可读文本和 mention 元数据构建内部片段，便于外发时恢复 @。
        :param text: 可读文本
        :param mentions: 归一化 mention 列表
        :return: text/mention 片段列表
        """
        source = str(text or "")
        if not source:
            return []
        segments: list[dict[str, Any]] = []
        position = 0
        while position < len(source):
            next_match: tuple[int, dict[str, Any], str] | None = None
            for mention in mentions:
                name = str(mention.get("name") or "").strip()
                if not name:
                    continue
                token = f"@{name}"
                index = source.find(token, position)
                if index >= 0 and (next_match is None or index < next_match[0]):
                    next_match = (index, mention, token)
            if next_match is None:
                segments.append({"type": "text", "text": source[position:]})
                break
            index, mention, token = next_match
            if index > position:
                segments.append({"type": "text", "text": source[position:index]})
            segments.append(
                {
                    "type": "mention",
                    "text": token,
                    "name": mention.get("name"),
                    "openId": mention.get("openId"),
                    "userId": mention.get("userId"),
                    "unionId": mention.get("unionId"),
                    "key": mention.get("key"),
                }
            )
            position = index + len(token)
        return [item for item in segments if str(item.get("text") or "")]

    @classmethod
    def _build_bitable_text_value_from_segments(cls, segments: list[dict[str, Any]]) -> str | list[dict[str, Any]]:
        """
        将内部片段转换为多维表格文本字段值。
        :param segments: text/mention 片段列表
        :return: 含 mention_user_id 的富文本片段数组；无 mention 时返回纯文本
        """
        if not segments:
            return ""
        has_mentions = any(item.get("type") == "mention" for item in segments)
        if not has_mentions:
            return "".join(str(item.get("text") or "") for item in segments)
        result: list[dict[str, Any]] = []
        for item in segments:
            text = str(item.get("text") or "")
            if not text:
                continue
            if item.get("type") == "mention":
                segment = {"type": "mention", "text": text}
                mention_user_id = str(item.get("openId") or item.get("userId") or "").strip()
                if mention_user_id:
                    segment["mention_user_id"] = mention_user_id
                result.append(segment)
            else:
                result.append({"type": "text", "text": text})
        return result

    @classmethod
    def _build_feishu_text_from_segments(cls, segments: list[dict[str, Any]]) -> str:
        """
        将内部片段转换为飞书文本消息正文。
        :param segments: text/mention 片段列表
        :return: 包含 `<at user_id="..."></at>` 的飞书文本
        """
        parts: list[str] = []
        for item in segments:
            text = str(item.get("text") or "")
            if item.get("type") == "mention":
                open_id = str(item.get("openId") or "").strip()
                parts.append(f'<at user_id="{open_id}"></at>' if open_id else text)
            else:
                parts.append(text)
        return "".join(parts).strip()

    @classmethod
    def _extract_content_segments_from_attachments(cls, attachments: Any) -> list[dict[str, Any]]:
        """
        从评论附件或消息附件中读取正文片段。
        :param attachments: 评论 attachments 字段
        :return: text/mention 片段列表
        """
        if not isinstance(attachments, dict):
            return []
        for key in ("content_segments", "contentSegments"):
            value = attachments.get(key)
            if isinstance(value, list):
                return [item for item in value if isinstance(item, dict)]
        comment_attachments = attachments.get("comment_attachments")
        if isinstance(comment_attachments, dict):
            return cls._extract_content_segments_from_attachments(comment_attachments)
        return []

    @classmethod
    def _parse_datetime_value(cls, value: Any) -> datetime | None:
        """
        解析飞书事件时间。
        :param value: 秒/毫秒时间戳、毫秒时间戳字符串、datetime 或 ISO 字符串
        :return: datetime；解析失败返回 None

        注意：飞书 list 接口返回的 create_time 是毫秒时间戳**字符串**
        （如 "1791888455261"），纯字符串分支此前只走 fromisoformat 必然
        解析失败返回 None，导致补录评论时间全部回退为入库时间
        （2026-10-13 生产实锤）。此处先尝试纯数字字符串转时间戳。
        """
        if isinstance(value, datetime):
            return value
        if value in (None, ""):
            return None
        if isinstance(value, (int, float)):
            timestamp = float(value)
            if timestamp > 10_000_000_000:
                timestamp = timestamp / 1000
            try:
                return datetime.fromtimestamp(timestamp)
            except Exception:
                return None
        text = str(value or "").strip()
        if not text:
            return None
        # 纯数字字符串：按秒/毫秒时间戳解析（飞书 list 接口 create_time 形态）
        if text.isdigit():
            try:
                timestamp = float(text)
                if timestamp > 10_000_000_000:
                    timestamp = timestamp / 1000
                return datetime.fromtimestamp(timestamp)
            except Exception:
                return None
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00")).replace(tzinfo=None)
        except Exception:
            return None

    @classmethod
    def _extract_sender_open_id(cls, event: dict[str, Any]) -> str:
        """
        从飞书事件中提取发送人 open_id。
        :param event: 飞书事件体
        :return: open_id，缺失返回空字符串
        """
        sender = event.get("sender") if isinstance(event.get("sender"), dict) else {}
        sender_id = sender.get("sender_id") if isinstance(sender.get("sender_id"), dict) else {}
        return str(sender_id.get("open_id") or sender_id.get("openId") or "").strip()

    @classmethod
    def _extract_sender_name(cls, event: dict[str, Any]) -> str:
        """
        从飞书事件中提取发送人名称。
        :param event: 飞书事件体
        :return: 发送人名称
        """
        sender = event.get("sender") if isinstance(event.get("sender"), dict) else {}
        sender_id = sender.get("sender_id") if isinstance(sender.get("sender_id"), dict) else {}
        return str(
            sender.get("sender_name")
            or sender.get("name")
            or sender_id.get("union_id")
            or sender_id.get("open_id")
            or "飞书用户"
        ).strip()

    @classmethod
    def _resolve_sender_display_name(
        cls,
        *,
        sync_config: dict[str, Any],
        event: dict[str, Any],
        sender_open_id: str,
    ) -> str:
        """
        将飞书消息发送人解析为可读用户名，避免把 open_id/union_id 直接写入评论。

        :param sync_config: 工单同步配置。
        :param event: 飞书消息事件。
        :param sender_open_id: 发送人 open_id。
        :return: 可读用户名；查询失败时返回事件自带名称或 ID 兜底。
        """
        event_name = cls._extract_sender_name(event)
        if not sender_open_id:
            return event_name

        feishu_auth = sync_config.get("feishuAuth") if isinstance(sync_config.get("feishuAuth"), dict) else {}
        group_config = sync_config.get("groupPush") if isinstance(sync_config.get("groupPush"), dict) else {}
        bitable_config = TicketSyncConfigService.resolve_bitable_runtime_config(
            sync_config,
            "bitablePull",
            TicketSyncConfigService.default_bitable_pull_config(),
        )
        app_id, app_secret = TicketSyncNotifyService.resolve_feishu_auth(
            {**bitable_config, **group_config, **feishu_auth}
        )
        if not app_id or not app_secret:
            return event_name

        feishu_user = TicketSyncNotifyService.query_feishu_user_by_open_id(
            app_id=app_id,
            app_secret=app_secret,
            open_id=sender_open_id,
        )
        resolved_name = str((feishu_user or {}).get("name") or "").strip()
        if resolved_name:
            return resolved_name
        return event_name

    @classmethod
    async def _resolve_sender_display_name_async(
        cls,
        *,
        sync_config: dict[str, Any],
        event: dict[str, Any],
        sender_open_id: str,
    ) -> str:
        """将飞书消息发送人解析为可读用户名（异步主方法；配置解析纯函数直通，外发走 async 版）。"""
        event_name = cls._extract_sender_name(event)
        if not sender_open_id:
            return event_name

        feishu_auth = sync_config.get("feishuAuth") if isinstance(sync_config.get("feishuAuth"), dict) else {}
        group_config = sync_config.get("groupPush") if isinstance(sync_config.get("groupPush"), dict) else {}
        bitable_config = TicketSyncConfigService.resolve_bitable_runtime_config(
            sync_config,
            "bitablePull",
            TicketSyncConfigService.default_bitable_pull_config(),
        )
        app_id, app_secret = TicketSyncNotifyService.resolve_feishu_auth(
            {**bitable_config, **group_config, **feishu_auth}
        )
        if not app_id or not app_secret:
            return event_name

        feishu_user = await TicketSyncNotifyService.query_feishu_user_by_open_id_async(
            app_id=app_id,
            app_secret=app_secret,
            open_id=sender_open_id,
        )
        resolved_name = str((feishu_user or {}).get("name") or "").strip()
        if resolved_name:
            return resolved_name
        return event_name

    @classmethod
    def _extract_media_content(cls, message: dict[str, Any]) -> str:
        """
        提取非文本消息的原始内容键（不下载文件、不换取链接）。

        实现过程：飞书 image/file/media/audio/sticker 消息的 content JSON
        形如 {"image_key": "img_v2_xxx"} / {"file_key": "file_v2_xxx"}，
        原样返回该 JSON 字符串存 attachments.media_content；
        后续可按 message_id + content key 经 im/v1/messages/:id/resources/:type
        换取临时下载链接（链接有有效期，须现取现用）。

        2026-10-14 扩展：post 富文本消息的图片不是独立消息，而是嵌在正文
        content[i] 段落中的 {"tag":"img","image_key":...} 元素（file 元素同理）。
        该形态下本方法提取所有内嵌媒体键，以
        {"post_media": [{"image_key": ..., "width":..., "height":...}, ...]}
        结构返回，供 resources 接口换链展示。

        :param message: 事件体 message 字典
        :return: content JSON 字符串；解析失败返回空字符串
        """
        raw_content = message.get("content")
        if raw_content in (None, ""):
            return ""
        if isinstance(raw_content, str):
            try:
                parsed = json.loads(raw_content)
            except Exception:
                return ""
        elif isinstance(raw_content, dict):
            parsed = raw_content
        else:
            return ""
        if not isinstance(parsed, dict):
            return ""
        msg_type = str(message.get("message_type") or message.get("messageType") or "").strip()
        if msg_type == "post":
            post_media = cls._extract_post_embedded_media(parsed)
            if post_media:
                return json.dumps({"post_media": post_media}, ensure_ascii=False)
            return ""
        # text 消息正文是 {"text": ...}，无媒体键，返回空（2026-10-14 收敛：
        # 此前原样返回 content JSON，语义上不是媒体内容且无消费方）
        if msg_type == "text":
            return ""
        return json.dumps(parsed, ensure_ascii=False)

    @classmethod
    def _extract_post_embedded_media(cls, post_content: dict[str, Any]) -> list[dict[str, Any]]:
        """
        提取 post 富文本正文中内嵌的媒体元素（img/file/media/audio）。

        post 正文结构：{"title": ..., "content": [[{tag, ...}], ...]}；
        图片元素形如 {"tag":"img","image_key":"img_v3_...","width":305,"height":383}，
        文件元素形如 {"tag":"file","file_key":"file_v2_..."}，视频/音频元素带
        file_key（部分形态还带 image_key 封面）。媒体与文案混排时
        文本由 _parse_post_text 正常提取，媒体键由本方法单独收集。

        :param post_content: post 消息 content JSON（dict）
        :return: 内嵌媒体元素列表（保留原始键与宽高），无媒体返回空列表
        """
        paragraphs = post_content.get("content")
        if isinstance(paragraphs, dict):
            # 兼容 content 嵌套一层 {"content": [...]} 的形态
            paragraphs = paragraphs.get("content")
        if not isinstance(paragraphs, list):
            return []
        media_elements: list[dict[str, Any]] = []
        for paragraph in paragraphs:
            if not isinstance(paragraph, list):
                continue
            for element in paragraph:
                if not isinstance(element, dict):
                    continue
                tag = str(element.get("tag") or "").strip()
                if tag == "img":
                    image_key = str(element.get("image_key") or "").strip()
                    if not image_key:
                        continue
                    item: dict[str, Any] = {"image_key": image_key}
                    if isinstance(element.get("width"), int):
                        item["width"] = element["width"]
                    if isinstance(element.get("height"), int):
                        item["height"] = element["height"]
                    if all(existing.get("image_key") != image_key for existing in media_elements):
                        media_elements.append(item)
                elif tag == "file":
                    file_key = str(element.get("file_key") or "").strip()
                    if file_key and all(existing.get("file_key") != file_key for existing in media_elements):
                        media_elements.append({"file_key": file_key})
                elif tag in ("media", "audio"):
                    # 视频/音频以 file_key 换链（飞书 resources 接口 file 类型），
                    # 若带封面 image_key 一并保留便于后续展示封面
                    file_key = str(element.get("file_key") or "").strip()
                    if not file_key:
                        continue
                    item = {"file_key": file_key}
                    cover_key = str(element.get("image_key") or "").strip()
                    if cover_key:
                        item["image_key"] = cover_key
                    if all(existing.get("file_key") != file_key for existing in media_elements):
                        media_elements.append(item)
        return media_elements

    @classmethod
    def _extract_message_text(cls, message: dict[str, Any]) -> str:
        """
        从飞书消息中提取纯文本内容。

        实现过程：
        - text 直接取 content.text；
        - post 富文本走 _parse_post_text；
        - todo（任务）解析 summary 段落取任务标题（2026-10-27 生产实锤：
          SCTASK000000630733 话题内任务消息正文是原始 JSON）；
        - interactive（卡片）从 elements/i18n_elements 提取文本与链接
          （2026-10-27 生产实锤：INC00002189233 卡片消息正文是原始 JSON）；
        - 其余未知类型给 [未知消息类型: xxx] 占位符，不再把原始 JSON 当正文
          （原始 content JSON 始终存 attachments.media_content 备查）。

        :param message: 飞书 message 对象
        :return: 纯文本内容
        """
        msg_type = str(message.get("message_type") or message.get("messageType") or "").strip()
        raw_content = message.get("content")
        try:
            content = json.loads(raw_content) if isinstance(raw_content, str) else raw_content
        except Exception:
            content = raw_content
        if msg_type == "text":
            if isinstance(content, dict):
                return str(content.get("text") or "").strip()
            return str(content or "").strip()
        if msg_type == "post" and isinstance(content, dict):
            return cls._parse_post_text(content).strip()
        if msg_type == "todo" and isinstance(content, dict):
            return cls._parse_todo_text(content)
        if msg_type == "interactive" and isinstance(content, dict):
            return cls._parse_interactive_text(content)
        if isinstance(content, dict):
            # 未知结构化消息（merge_forward 等）不再把 JSON 当正文展示，
            # 只给占位符；原始 JSON 由调用方存 attachments.media_content 备查
            return cls.NON_TEXT_MSG_TYPE_LABELS.get(
                "unknown", "[未知消息类型]"
            ).replace("未知消息类型", f"未知消息类型: {msg_type or 'unknown'}")
        return str(content or "").strip()

    @classmethod
    def _parse_todo_text(cls, todo: dict[str, Any]) -> str:
        """
        将飞书任务（todo）消息解析为纯文本。

        实现过程：content JSON 形如
        {"task_id": "...", "summary": {"title": "", "content": [[{"tag": "text", "text": "任务标题"}]]},
        "due_time": "毫秒时间戳"}，
        summary.content 是与 post 同构的二维段落结构，复用段落文本拼接；
        due_time 存在时追加截止时间（毫秒转可读日期）。

        :param todo: todo 消息 content JSON
        :return: 形如 "[任务] 任务标题（截止 2026-11-21）" 的文本；解析不出正文回退占位符
        """
        summary = todo.get("summary") if isinstance(todo.get("summary"), dict) else {}
        text = cls._parse_post_rich_segments(summary).strip()
        if not text:
            return cls.NON_TEXT_MSG_TYPE_LABELS.get("todo", "[任务]")
        due_ms = str(todo.get("due_time") or "").strip()
        if due_ms.isdigit() and int(due_ms) > 0:
            try:
                due_date = datetime.fromtimestamp(int(due_ms) / 1000).strftime("%Y-%m-%d")
                return f"{text}（截止 {due_date}）"
            except Exception:
                logger.warning(f"todo 消息截止时间解析失败: due_time={due_ms}")
        return text

    @classmethod
    def _parse_post_rich_segments(cls, rich: dict[str, Any]) -> str:
        """
        拼接与 post 同构的富文本段落（summary.content / 卡片 elements 等）中的文本。

        实现过程：二维数组遍历，text 取 text 字段，a/link 取 text 或 href，
        at 取 user_name，其余 tag 忽略；段落间以空格衔接、行尾换行由调用方 strip。
        与 _parse_post_text 的差异：不追加图片/文件/音视频占位符（卡片/任务的
        内嵌媒体无法经 resources 换链展示，只保留文本骨架）。

        :param rich: 含 content 或 elements 二维段落的字典
        :return: 拼接后的文本（可能为空）
        """
        paragraphs = rich.get("content")
        if not isinstance(paragraphs, list):
            paragraphs = rich.get("elements")
        if not isinstance(paragraphs, list):
            return ""
        text_parts: list[str] = []
        for paragraph in paragraphs:
            if not isinstance(paragraph, list):
                continue
            line_parts: list[str] = []
            for element in paragraph:
                if not isinstance(element, dict):
                    continue
                tag = str(element.get("tag") or "").strip()
                if tag == "text":
                    line_parts.append(str(element.get("text") or ""))
                elif tag in {"a", "link"}:
                    line_parts.append(str(element.get("text") or element.get("href") or ""))
                elif tag == "at":
                    line_parts.append(f"@{element.get('user_name') or element.get('userName') or 'unknown'}")
                elif tag == "markdown" and str(element.get("content") or "").strip():
                    line_parts.append(str(element.get("content")))
            text_parts.append("".join(line_parts))
        return "\n".join(part for part in text_parts if part).strip()

    @classmethod
    def _is_card_v2_downgrade_text(cls, text: str) -> bool:
        """
        判断从卡片提取的文本是否为飞书 schema 2.0 卡片的降级占位文案。

        实现过程：降级骨架的唯一非空文本就是飞书兼容占位文案（可能按段落重复），
        逐行比对全部非空行均为该文案即判定降级；真实卡片正文几乎不可能恰好
        只含这一句飞书保留文案，误判风险可忽略。

        :param text: 从卡片 elements 提取拼接后的文本
        :return: True 表示是降级骨架占位文案，应视为无真实正文
        """
        placeholder = cls.CARD_V2_DOWNGRADE_PLACEHOLDER
        lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
        return bool(lines) and all(line == placeholder for line in lines)

    @classmethod
    def _parse_interactive_text(cls, card: dict[str, Any]) -> str:
        """
        将飞书卡片（interactive）消息解析为纯文本。

        实现过程：卡片 JSON 存在多种形态，逐层兼容——
        1) 顶层 elements/i18n_elements（经典卡片 2.0 之前的主流形态）；
        2) data/extra 内嵌 elements；
        3) 解析不出任何文本时回退 [卡片消息] 占位符，
           原始 JSON 始终存 attachments.media_content 备查。

        :param card: interactive 消息 content JSON
        :return: 卡片文本骨架；无文本回退占位符
        """
        text = cls._parse_post_rich_segments(card)
        if not text and isinstance(card.get("data"), dict):
            text = cls._parse_post_rich_segments(card["data"])
        if not text and isinstance(card.get("extra"), dict):
            text = cls._parse_post_rich_segments(card["extra"])
        # 飞书 2.0 卡片降级骨架：提取到的"正文"只是升级提示占位文案，视为无真实正文，
        # 替换为 [卡片消息] 占位符后继续走标题拼接（降级骨架的 title 仍是真实卡片标题）
        if cls._is_card_v2_downgrade_text(text):
            text = cls.NON_TEXT_MSG_TYPE_LABELS.get("interactive", "[卡片消息]")
        if not text:
            return cls.NON_TEXT_MSG_TYPE_LABELS.get("interactive", "[卡片消息]")
        # 卡片标题：经典卡片在顶层 title（2026-10-27 prod 实锤形态）或
        # header.title（{"tag": "plain_text", "content": "标题"}），取到即拼在正文前
        title_text = ""
        title = card.get("title")
        if isinstance(title, str) and title.strip():
            title_text = title.strip()
        elif isinstance(title, dict):
            title_text = str(title.get("content") or title.get("text") or "").strip()
        if not title_text:
            header = card.get("header") if isinstance(card.get("header"), dict) else {}
            header_title = header.get("title")
            if isinstance(header_title, dict):
                title_text = str(header_title.get("content") or header_title.get("text") or "").strip()
            elif isinstance(header_title, str):
                title_text = header_title.strip()
        if title_text:
            return f"{title_text}\n{text}"
        return text

    @classmethod
    def _extract_message_text_bundle(cls, message: dict[str, Any]) -> dict[str, Any]:
        """
        提取飞书消息正文和 mentions，生成系统展示与外部写回共用的文本结构。
        :param message: 飞书 message 对象
        :return: 包含 text/rawText/mentions/segments 的消息文本包
        """
        raw_text = cls._extract_message_text(message)
        mentions = cls._normalize_message_mentions(message.get("mentions"))
        display_text = cls._replace_mention_keys_with_names(raw_text, mentions)
        # 片段切分优先按飞书原始占位符（@_user_1）位置精确切分；post 等无占位符形态
        # （正文已直接渲染为 @姓名）回退按姓名反查（同名成员边界照旧）
        segments = cls._build_text_segments_from_mention_keys(raw_text, mentions)
        if not segments:
            segments = cls._build_text_segments_from_mentions(display_text, mentions)
        return {
            "text": display_text,
            "rawText": raw_text,
            "mentions": mentions,
            "segments": segments,
        }

    @classmethod
    def _build_text_segments_from_mention_keys(
        cls, raw_text: str, mentions: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """
        按飞书原始占位符（如 @_user_1）在正文中的位置精确切分 text/mention 片段。

        与 _build_text_segments_from_mentions（替换姓名后文本反查）的差异：
        占位符是飞书给定的精确标记，按位置切分不存在同名误绑与手打假 @ 误判
        （如两个同名成员各自被 @ 时 openId 能各归其位）。

        :param raw_text: 含占位符的原始正文（text 消息形态）
        :param mentions: 归一化 mention 列表（含 key/name/openId）
        :return: 片段列表；正文无占位符（post 形态等）返回空列表由调用方回退
        """
        text = str(raw_text or "")
        if not text:
            return []
        key_map: dict[str, dict[str, Any]] = {}
        for mention in mentions:
            key = str(mention.get("key") or "").strip()
            if key:
                key_map[key] = mention
        if not key_map:
            return []
        pattern = re.compile("|".join(re.escape(key) for key in sorted(key_map, key=len, reverse=True)))
        # 先确认正文确实含占位符再切分：post 富文本的 mentions 有 key 但正文渲染的是
        # @姓名（无 @_user_N 占位符），若不预检会返回"整段 text"非空列表，
        # 调用方按"非空=切分成功"跳过按姓名回退，post 消息 @ 人从此丢失片段着色
        # （2026-10-26 生产实锤：post 带 @ 全部整段 text）
        if not pattern.search(text):
            return []
        segments: list[dict[str, Any]] = []
        cursor = 0
        for match in pattern.finditer(text):
            if match.start() > cursor:
                segments.append({"type": "text", "text": text[cursor : match.start()]})
            mention = key_map[match.group(0)]
            name = str(mention.get("name") or "").strip()
            segments.append(
                {
                    "type": "mention",
                    "text": f"@{name}",
                    "name": name,
                    "openId": mention.get("openId"),
                    "userId": mention.get("userId"),
                    "unionId": mention.get("unionId"),
                    "key": mention.get("key"),
                }
            )
            cursor = match.end()
        if cursor < len(text):
            segments.append({"type": "text", "text": text[cursor:]})
        return [item for item in segments if str(item.get("text") or "") or item.get("type") == "mention"]

    @classmethod
    def _parse_post_text(cls, post: dict[str, Any]) -> str:
        """
        将飞书富文本 post 消息解析为纯文本。
        :param post: post 消息 JSON
        :return: 拼接后的文本
        """
        content = post.get("content")
        if isinstance(content, dict):
            content = content.get("content")
        text_parts: list[str] = []
        for paragraph in content if isinstance(content, list) else []:
            if not isinstance(paragraph, list):
                continue
            for element in paragraph:
                if not isinstance(element, dict):
                    continue
                tag = str(element.get("tag") or "").strip()
                if tag == "text":
                    text_parts.append(str(element.get("text") or ""))
                elif tag == "at":
                    text_parts.append(f"@{element.get('user_name') or element.get('userName') or 'unknown'}")
                elif tag in {"a", "link"}:
                    text_parts.append(str(element.get("text") or element.get("href") or ""))
                elif tag == "img" and str(element.get("image_key") or "").strip():
                    # 内嵌图片渲染占位符：纯图片 post 的文本提取结果不能为空，
                    # 否则主链路按 empty_message_id_or_text 整条丢弃
                    # （2026-10-15 生产实锤：INC00002131964 话题内图片回复未入库）
                    text_parts.append(cls.NON_TEXT_MSG_TYPE_LABELS.get("image", "[图片]"))
                elif tag == "file" and str(element.get("file_key") or "").strip():
                    text_parts.append(cls.NON_TEXT_MSG_TYPE_LABELS.get("file", "[文件]"))
                elif tag == "media" and str(element.get("file_key") or element.get("image_key") or "").strip():
                    text_parts.append(cls.NON_TEXT_MSG_TYPE_LABELS.get("media", "[视频]"))
                elif tag == "audio" and str(element.get("file_key") or "").strip():
                    text_parts.append(cls.NON_TEXT_MSG_TYPE_LABELS.get("audio", "[音频]"))
            text_parts.append("\n")
        return "".join(text_parts).strip()

    @classmethod
    def _extract_ticket_no_from_text(cls, text: str) -> str:
        """
        从消息文本中识别工单号。
        :param text: 消息文本
        :return: 工单号；未命中返回空字符串
        """
        match = re.search(r"\b(?:INC|TK|JD|TI)[A-Z0-9_-]*\d{3,}\b", str(text or ""), flags=re.IGNORECASE)
        return match.group(0).strip() if match else ""

    @classmethod
    def _match_ticket_by_message_context(
        cls,
        db: Session,
        *,
        chat_id: str,
        root_id: str,
        thread_id: str,
        text: str,
    ) -> Ticket | None:
        """
        根据飞书消息上下文匹配本地工单。
        2026-09 拆表：锚点存于 ticket_group_push_anchor 独立表，按消息值索引查询，
        替代原"全表扫描工单逐单解析 extra_data JSON"的 O(全表) 实现。
        :param db: 数据库会话
        :param chat_id: 飞书群 chat_id
        :param root_id: 飞书根消息 ID
        :param thread_id: 飞书话题 ID
        :param text: 消息文本
        :return: 匹配到的工单
        """
        candidates = []
        if root_id:
            candidates.append(root_id)
        if thread_id:
            candidates.append(thread_id)
        if candidates:
            candidate_set = {str(item).strip() for item in candidates if item}
            matched_ticket_ids = TicketGroupPushAnchorDao.match_ticket_ids_by_message_values(db, candidates)
            for matched_ticket_id in matched_ticket_ids:
                ticket = (
                    db.query(Ticket)
                    .filter(Ticket.ticket_id == matched_ticket_id, Ticket.del_flag == "0")
                    .first()
                )
                if not ticket:
                    continue
                # 逐锚点校验：命中值（messageId/rootId/threadId）匹配且群一致才认定归属，
                # 防止跨群消息 ID 撞库误匹配；语义与拆表前逐 ref 匹配一致。
                for anchor in TicketGroupPushAnchorDao.list_anchors_by_ticket_id(db, matched_ticket_id):
                    anchor_values = {
                        str(anchor.message_id or "").strip(),
                        str(anchor.root_id or "").strip(),
                        str(anchor.thread_id or "").strip(),
                    }
                    if not (anchor_values & candidate_set):
                        continue
                    anchor_chat_id = str(anchor.chat_id or "").strip()
                    if anchor_chat_id and chat_id and anchor_chat_id != chat_id:
                        continue
                    return ticket
        ticket_no = cls._extract_ticket_no_from_text(text)
        if ticket_no:
            return TicketDao.get_ticket_by_no_sync(db, ticket_no)
        return None

    @classmethod
    async def _match_ticket_by_message_context_async(
        cls,
        db: AsyncSession,
        *,
        chat_id: str,
        root_id: str,
        thread_id: str,
        text: str,
    ) -> Ticket | None:
        """根据飞书消息上下文匹配本地工单（异步主方法，锚点索引与防跨群误匹配语义与同步版一致）。"""
        candidates = []
        if root_id:
            candidates.append(root_id)
        if thread_id:
            candidates.append(thread_id)
        if candidates:
            candidate_set = {str(item).strip() for item in candidates if item}
            matched_ticket_ids = await TicketGroupPushAnchorDao.match_ticket_ids_by_message_values_async(
                db, candidates
            )
            for matched_ticket_id in matched_ticket_ids:
                ticket = (
                    await db.execute(
                        select(Ticket).where(Ticket.ticket_id == matched_ticket_id, Ticket.del_flag == "0")
                    )
                ).scalars().first()
                if not ticket:
                    continue
                # 逐锚点校验：命中值（messageId/rootId/threadId）匹配且群一致才认定归属，
                # 防止跨群消息 ID 撞库误匹配；语义与拆表前逐 ref 匹配一致。
                for anchor in await TicketGroupPushAnchorDao.list_anchors_by_ticket_id_async(db, matched_ticket_id):
                    anchor_values = {
                        str(anchor.message_id or "").strip(),
                        str(anchor.root_id or "").strip(),
                        str(anchor.thread_id or "").strip(),
                    }
                    if not (anchor_values & candidate_set):
                        continue
                    anchor_chat_id = str(anchor.chat_id or "").strip()
                    if anchor_chat_id and chat_id and anchor_chat_id != chat_id:
                        continue
                    return ticket
        ticket_no = cls._extract_ticket_no_from_text(text)
        if ticket_no:
            return await TicketDao.get_ticket_by_no(db, ticket_no)
        return None

    @classmethod
    def _build_feishu_source_segment_key(cls, message_id: str) -> str:
        """
        构建飞书消息评论幂等键。
        :param message_id: 飞书消息 ID
        :return: 幂等键
        """
        normalized_message_id = str(message_id or "").strip()
        if not normalized_message_id:
            return ""
        return hashlib.sha256(f"feishu_thread|{normalized_message_id}".encode()).hexdigest()

    @classmethod
    def _resolve_bitable_record_id(cls, ticket: Ticket) -> str:
        """
        从工单扩展信息中解析多维表格记录 ID。
        :param ticket: 工单对象
        :return: record_id；缺失返回空字符串
        """
        extra_data = ticket.extra_data if isinstance(ticket.extra_data, dict) else {}
        for key in ("bitable_pull", "external_field_mapping"):
            payload = extra_data.get(key) if isinstance(extra_data.get(key), dict) else {}
            record_id = str(
                payload.get("recordId")
                or payload.get("record_id")
                or payload.get("bitableRecordId")
                or payload.get("bitable_record_id")
                or ""
            ).strip()
            if record_id:
                return record_id
        raw_meta = extra_data.get(cls.META_KEY)
        meta = raw_meta if isinstance(raw_meta, dict) else {}
        source = meta.get("source") if isinstance(meta.get("source"), dict) else {}
        return str(source.get("recordId") or source.get("record_id") or "").strip()

    @classmethod
    def _format_step_reason_line(
        cls,
        *,
        config: dict[str, Any],
        user_name: str,
        content: str,
        created_at: datetime | None,
    ) -> str:
        """
        按配置格式化追加到多维表格排查过程的单行内容。
        :param config: messageSync 配置
        :param user_name: 评论人
        :param content: 评论内容
        :param created_at: 评论时间
        :return: 格式化后的文本
        """
        date_text = (created_at or datetime.now()).strftime("%Y%m%d")
        template = str(config.get("appendStepReasonFormat") or "{date} {user}：{content}").strip()
        try:
            return template.format(date=date_text, user=user_name or "飞书用户", content=content)
        except Exception:
            return f"{date_text} {user_name or '飞书用户'}：{content}"

    @classmethod
    def _build_step_reason_segments(
        cls,
        *,
        line_text: str,
        content: str,
        content_segments: list[dict[str, Any]] | None,
    ) -> list[dict[str, Any]]:
        """
        将排查过程追加行拆成多维表格可写片段，保留正文中的 @ 人员信息。
        :param line_text: 已格式化的完整追加行
        :param content: 评论正文
        :param content_segments: 评论正文的 text/mention 片段
        :return: 完整追加行片段
        """
        normalized_content = str(content or "")
        segments = content_segments if isinstance(content_segments, list) else []
        if not normalized_content or not segments:
            return [{"type": "text", "text": line_text}]
        prefix, matched, suffix = str(line_text or "").partition(normalized_content)
        if not matched:
            return [{"type": "text", "text": line_text}]
        result: list[dict[str, Any]] = []
        if prefix:
            result.append({"type": "text", "text": prefix})
        result.extend(segments)
        if suffix:
            result.append({"type": "text", "text": suffix})
        return result

    @classmethod
    def append_comment_to_bitable_step_reason(
        cls,
        db: Session,
        *,
        ticket: Ticket,
        content: str,
        user_name: str,
        created_at: datetime | None,
        content_segments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """
        将评论追加写回飞书多维表格排查过程字段。
        :param db: 数据库会话
        :param ticket: 工单对象
        :param content: 评论内容
        :param user_name: 评论人
        :param created_at: 评论时间
        :param content_segments: 评论正文片段，用于恢复多维表格 @ 人员样式
        :return: 写回结果摘要
        """
        sync_config = TicketSyncConfigService.load_sync_config_sync(db)
        message_config = sync_config.get("messageSync") if isinstance(sync_config.get("messageSync"), dict) else {}
        bitable_config = TicketSyncConfigService.resolve_bitable_runtime_config(
            sync_config,
            "bitablePull",
            TicketSyncConfigService.default_bitable_pull_config(),
        )
        record_id = cls._resolve_bitable_record_id(ticket)
        field_name = str(message_config.get("bitableStepReasonField") or "stepReason").strip() or "stepReason"
        if not record_id:
            return {"skipped": True, "reason": "missing_bitable_record_id"}
        if not bool(bitable_config.get("appToken")) or not bool(bitable_config.get("tableId")):
            return {"skipped": True, "reason": "missing_bitable_config"}
        try:
            current_fields = TicketSyncNotifyService.get_bitable_record_fields(
                config=bitable_config,
                record_id=record_id,
            )
            old_text = FeishuBitableUtil.normalize_record_scalar(
                current_fields.get(field_name),
                join_separator="\n",
            )
            append_line = cls._format_step_reason_line(
                config=message_config,
                user_name=user_name,
                content=content,
                created_at=created_at,
            )
            if append_line and append_line in old_text:
                return {"skipped": True, "reason": "line_already_exists", "recordId": record_id}
            if content_segments:
                append_segments = cls._build_step_reason_segments(
                    line_text=append_line,
                    content=content,
                    content_segments=content_segments,
                )
                merged_segments: list[dict[str, Any]] = []
                if old_text:
                    merged_segments.append({"type": "text", "text": f"{old_text.rstrip()}\n"})
                merged_segments.extend(append_segments)
                new_text = cls._build_bitable_text_value_from_segments(merged_segments)
            else:
                new_text = f"{old_text.rstrip()}\n{append_line}".strip() if old_text else append_line
            TicketSyncNotifyService.update_bitable_record_fields(
                config=bitable_config,
                record_id=record_id,
                fields={field_name: new_text},
            )
            logger.info(
                f"飞书评论已写回多维表格: ticket_no={ticket.ticket_no}, record_id={record_id}, field={field_name}"
            )
            return {"skipped": False, "recordId": record_id, "field": field_name}
        except Exception as exc:
            logger.warning(
                f"飞书评论写回多维表格失败: ticket_no={ticket.ticket_no}, "
                f"record_id={record_id}, error={exc}"
            )
            return {"skipped": True, "reason": str(exc), "recordId": record_id}

    @classmethod
    def _resolve_feishu_reply_anchor_with_chat(cls, db: Session, ticket: Ticket) -> tuple[str, str]:
        """
        解析最新锚点的回复目标与所在群（mention 解析需限定成员缓存群范围）。

        2026-09 拆表：锚点从 extra_data JSON 迁移到 ticket_group_push_anchor 独立表；
        取最新一条（create_time 倒序），与拆表前"最近锚点"语义一致。
        2026-10-24 起替代原 _resolve_feishu_reply_anchor（原仅返回 message_id 的版本已并入本方法）。

        :param db: 数据库会话。
        :param ticket: 工单对象。
        :return: (根消息 ID 或消息 ID, 群 chat_id)；无锚点返回 ("", "")。
        """
        anchor = (
            db.query(TicketGroupPushAnchor)
            .filter(TicketGroupPushAnchor.ticket_id == ticket.ticket_id)
            .order_by(TicketGroupPushAnchor.create_time.desc(), TicketGroupPushAnchor.id.desc())
            .first()
        )
        if not anchor:
            return "", ""
        return (
            str(anchor.root_id or anchor.message_id or "").strip(),
            str(anchor.chat_id or "").strip(),
        )

    @classmethod
    async def append_comment_to_bitable_step_reason_async(
        cls,
        db: AsyncSession,
        *,
        ticket: Ticket,
        content: str,
        user_name: str,
        created_at: datetime | None,
        content_segments: list[dict[str, Any]] | None = None,
    ) -> dict[str, Any]:
        """将评论追加写回飞书多维表格排查过程字段（异步主方法，去重/合并/外发语义与同步版逐行对齐）。"""
        sync_config = await TicketSyncConfigService.load_sync_config(db)
        message_config = sync_config.get("messageSync") if isinstance(sync_config.get("messageSync"), dict) else {}
        bitable_config = TicketSyncConfigService.resolve_bitable_runtime_config(
            sync_config,
            "bitablePull",
            TicketSyncConfigService.default_bitable_pull_config(),
        )
        record_id = cls._resolve_bitable_record_id(ticket)
        field_name = str(message_config.get("bitableStepReasonField") or "stepReason").strip() or "stepReason"
        if not record_id:
            return {"skipped": True, "reason": "missing_bitable_record_id"}
        if not bool(bitable_config.get("appToken")) or not bool(bitable_config.get("tableId")):
            return {"skipped": True, "reason": "missing_bitable_config"}
        try:
            current_fields = await TicketSyncNotifyService.get_bitable_record_fields_async(
                config=bitable_config,
                record_id=record_id,
            )
            old_text = FeishuBitableUtil.normalize_record_scalar(
                current_fields.get(field_name),
                join_separator="\n",
            )
            append_line = cls._format_step_reason_line(
                config=message_config,
                user_name=user_name,
                content=content,
                created_at=created_at,
            )
            if append_line and append_line in old_text:
                return {"skipped": True, "reason": "line_already_exists", "recordId": record_id}
            if content_segments:
                append_segments = cls._build_step_reason_segments(
                    line_text=append_line,
                    content=content,
                    content_segments=content_segments,
                )
                merged_segments: list[dict[str, Any]] = []
                if old_text:
                    merged_segments.append({"type": "text", "text": f"{old_text.rstrip()}\n"})
                merged_segments.extend(append_segments)
                new_text = cls._build_bitable_text_value_from_segments(merged_segments)
            else:
                new_text = f"{old_text.rstrip()}\n{append_line}".strip() if old_text else append_line
            await TicketSyncNotifyService.update_bitable_record_fields_async(
                config=bitable_config,
                record_id=record_id,
                fields={field_name: new_text},
            )
            logger.info(
                f"飞书评论已写回多维表格: ticket_no={ticket.ticket_no}, record_id={record_id}, field={field_name}"
            )
            return {"skipped": False, "recordId": record_id, "field": field_name}
        except Exception as exc:
            logger.warning(
                f"飞书评论写回多维表格失败: ticket_no={ticket.ticket_no}, "
                f"record_id={record_id}, error={exc}"
            )
            return {"skipped": True, "reason": str(exc), "recordId": record_id}

    @classmethod
    def _resolve_comment_members(cls, search_fn, content: str, anchor_chat_id: str) -> list[dict[str, Any]]:
        """
        评论 @姓名 解析为群成员（查询函数注入，同步/异步链路共用编排）。

        实现过程：
        1. 提取正文中的 @姓名 候选（人名内部空格保留，长名优先）；
        2. 对每个候选先限定锚点群查询，查不到再回退全部已同步群；
        3. 精确同名优先、前缀容错次之，返回去重后的成员列表。

        :param search_fn: 群成员查询函数，签名 (keyword: str, chat_ids: list[str] | None) -> rows。
        :param content: 评论正文（含 @姓名 占位）。
        :param anchor_chat_id: 锚点群 chat_id，为空直接查全部群。
        :return: 成员列表，元素形如 {"openId": "ou_xxx", "name": "显示名"}。
        """
        from modules.ticket.service.sync.ticket_feishu_group_member_service import (
            TicketFeishuGroupMemberService,
        )

        candidates = TicketFeishuGroupMemberService.extract_mention_names(content)
        if not candidates:
            return []
        seen: dict[str, dict[str, Any]] = {}
        for candidate in candidates:
            if candidate in seen:
                continue
            scopes: list[list[str] | None] = [[anchor_chat_id]] if anchor_chat_id else []
            scopes.append(None)
            for chat_ids in scopes:
                rows = search_fn(candidate, chat_ids)
                member = TicketFeishuGroupMemberService.match_members_for_names(rows, candidate)
                if member:
                    seen[candidate] = member
                    break
        return list(seen.values())

    @classmethod
    def _extract_comment_image_keys(cls, attachments: dict[str, Any] | list[dict[str, Any]] | None) -> list[str]:
        """
        从评论 attachments 中解析本地上传图片的 image_key 列表（去重、保序）。

        attachments 结构由发布链路归一化：comment_images 为 [{"image_key": ...}]；
        历史数据与外部同步评论无该键，返回空列表（走原纯文本出站路径）。

        :param attachments: 评论 attachments 字段。
        :return: image_key 列表，无图返回空列表。
        """
        if not isinstance(attachments, dict):
            return []
        images = attachments.get("comment_images")
        if not isinstance(images, list):
            return []
        keys: list[str] = []
        for item in images:
            if not isinstance(item, dict):
                continue
            key = str(item.get("image_key") or item.get("imageKey") or "").strip()
            if key and key not in keys:
                keys.append(key)
        return keys

    @classmethod
    def _build_bitable_comment_text(
        cls,
        content: str,
        image_keys: list[str],
        comment_files: list[dict[str, str]] | None = None,
    ) -> str:
        """
        构建写回多维表格 stepReason 的评论文本。

        排查过程字段为纯文本，无法承载图片/文件：带媒体评论若正文已含对应占位符
        （web 编辑器行内插图，占位在原文位置）则原样保留；无占位符形态（App 端
        选图/一期旧数据，图片追加文末）在正文末尾追加占位标记（单图 [图片]，
        多图 [图片]xN），文件占位符 [文件] 与图片占位符独立判断，保证群话题
        媒体与表格文本可对照。

        :param content: 评论正文。
        :param image_keys: 本地上传图片 image_key 列表。
        :param comment_files: 本地上传文件列表（file_key/file_name/file_type），可空。
        :return: 处理后的文本；无媒体时原样返回。
        """
        text = str(content or "").strip()
        has_files = bool(comment_files)
        if "[图片]" in text and (not has_files or "[文件]" in text):
            return text
        placeholders: list[str] = []
        if image_keys and "[图片]" not in text:
            placeholders.append("[图片]" if len(image_keys) == 1 else f"[图片]x{len(image_keys)}")
        if has_files and "[文件]" not in text:
            placeholders.append("[文件]" if len(comment_files) == 1 else f"[文件]x{len(comment_files)}")
        if not placeholders:
            return text
        suffix = " ".join(placeholders)
        return f"{text}\n{suffix}".strip() if text else suffix

    @classmethod
    def _extract_comment_segments(
        cls, attachments: dict[str, Any] | list[dict[str, Any]] | None
    ) -> list[dict[str, Any]]:
        """
        读取发布归一化生成的结构化片段（attachments.segments，text/mention/image 有序）。

        :param attachments: 评论 attachments 字段。
        :return: 有效片段列表；无则返回空列表（出站走既有回退链路）。
        """
        if not isinstance(attachments, dict):
            return []
        segments = attachments.get("segments")
        if not isinstance(segments, list):
            return []
        return [
            item
            for item in segments
            if isinstance(item, dict) and str(item.get("type") or "").strip()
        ]

    @classmethod
    def _build_post_rows_from_segments(
        cls, prefix_text: str, segments: list[dict[str, Any]]
    ) -> list[list[dict[str, Any]]]:
        """
        按结构化片段构建 post 富文本元素行（文本/@ 按原文顺序、图片独立成行）。

        实现过程：前缀（可能含操作人 at 标签）作为首行起始元素；text 片段按换行拆行；
        mention 片段转 at 元素（无 openId 回退文本）；image 片段独立成行
        （与列表展示、编辑器的"图文换行"形态一致，回帖图片尺寸更大）。

        :param prefix_text: 回帖前缀（如 "张三："，可能含 at 标签字符串）。
        :param segments: 结构化片段列表。
        :return: post 元素行列表。
        """
        from modules.ticket.service.sync.ticket_feishu_group_member_service import (
            TicketFeishuGroupMemberService as _GroupMemberService,
        )

        rows: list[list[dict[str, Any]]] = []
        current: list[dict[str, Any]] = _GroupMemberService.build_post_text_elements(prefix_text)

        def _append_text(text_value: str) -> None:
            """追加文本元素：与行尾相邻文本元素合并，避免碎片化元素。"""
            if not text_value:
                return
            if current and str(current[-1].get("tag") or "") == "text":
                current[-1]["text"] = f"{str(current[-1].get('text') or '')}{text_value}"
            else:
                current.append({"tag": "text", "text": text_value})

        for seg in segments:
            seg_type = str(seg.get("type") or "").strip()
            if seg_type == "mention":
                open_id = str(seg.get("openId") or "").strip()
                if open_id:
                    current.append({"tag": "at", "user_id": open_id})
                else:
                    _append_text(str(seg.get("text") or ""))
            elif seg_type == "image":
                image_key = str(seg.get("imageKey") or seg.get("image_key") or "").strip()
                if not image_key:
                    continue
                # 图片独立成行：与列表展示、编辑器的"图文换行"形态一致，回帖图片尺寸也更大
                if current:
                    rows.append(current)
                    current = []
                rows.append([{"tag": "img", "image_key": image_key}])
            else:
                text_value = str(seg.get("text") or "")
                if not text_value:
                    continue
                chunks = text_value.split("\n")
                for idx, chunk in enumerate(chunks):
                    if idx > 0 and current:
                        rows.append(current)
                        current = []
                    _append_text(chunk)
        if current:
            rows.append(current)
        return rows

    @classmethod
    def _send_comment_files_outbound(
        cls,
        *,
        app_id: str,
        app_secret: str,
        anchor_message_id: str,
        comment_files: list[dict[str, str]],
    ) -> list[dict[str, Any]]:
        """
        把本地评论文件逐个以 msg_type=file 独立话题回复发送（正文 post 回帖之后）。

        实现过程：post 富文本不支持 file 元素（dev 实测 230001），文件不能与正文
        合并；逐个调 send_feishu_file_reply 发送，单个文件失败仅记录该文件结果
        继续发送后续文件（部分成功优于整体失败，与正文回帖不回滚语义一致）。

        :param app_id: 飞书应用 app_id。
        :param app_secret: 飞书应用 app_secret。
        :param anchor_message_id: 话题锚点消息 ID。
        :param comment_files: 发布归一化的评论文件列表（file_key/file_name/file_type）。
        :return: 每个文件的发送结果列表 [{"fileName", "fileKey", "sent", "messageId"/"reason"}]。
        """
        results: list[dict[str, Any]] = []
        for item in comment_files:
            file_key = str(item.get("file_key") or "").strip()
            file_name = str(item.get("file_name") or "").strip()
            entry: dict[str, Any] = {"fileName": file_name, "fileKey": file_key[:24]}
            if not file_key:
                entry.update({"sent": False, "reason": "missing_file_key"})
                results.append(entry)
                continue
            try:
                reply_result = TicketSyncNotifyService.send_feishu_file_reply(
                    app_id=app_id,
                    app_secret=app_secret,
                    message_id=anchor_message_id,
                    file_key=file_key,
                    reply_in_thread=True,
                )
                entry.update({"sent": True, "messageId": reply_result.get("messageId")})
                logger.info(
                    f"评论文件回帖发送成功: name={file_name}, file_key={file_key[:16]}***"
                )
            except Exception as exc:
                entry.update({"sent": False, "reason": str(exc)[:200]})
                logger.warning(f"评论文件回帖发送失败: name={file_name}, error={exc}")
            results.append(entry)
        return results

    @classmethod
    def sync_local_comment_outbound(
        cls,
        db: Session,
        *,
        ticket: Ticket,
        content: str,
        user_name: str,
        created_at: datetime | None = None,
        attachments: dict[str, Any] | list[dict[str, Any]] | None = None,
        is_internal: bool = False,
        operator_email: str = "",
    ) -> dict[str, Any]:
        """
        本地工单评论创建后，按配置同步到多维表格和飞书话题。
        内部评论（is_internal=true）不外发：内部评论语义为仅系统内可见，
        写回飞书群/多维表格会暴露给群内所有人，与语义矛盾（2026-10-14 修复缺口）。
        :param db: 数据库会话
        :param ticket: 工单对象
        :param content: 评论内容
        :param user_name: 评论人（站内用户名，回帖前缀兜底）
        :param created_at: 评论创建时间
        :param attachments: 评论附件或引用信息
        :param is_internal: 是否内部评论，true 时跳过全部外发
        :param operator_email: 评论人邮箱（2026-10-24 起，用于按群成员缓存反查飞书名/at 形式前缀）
        :return: 出站同步结果摘要
        """
        if is_internal:
            return {"skipped": True, "reason": "is_internal"}

        # 本地上传图片（发布链路归一化的 comment_images.image_key 列表）：
        # 有图时话题回帖走 post 富文本分支，bitable 文本追加占位标记
        image_keys = cls._extract_comment_image_keys(attachments)
        # 本地上传文件（发布链路归一化的 comment_files 列表）：飞书 post 富文本不支持
        # file 元素（dev 实测错误码 230001），文件以独立 msg_type=file 话题回复发送，
        # 正文（含@与图片）仍走 post 一条；bitable 文本追加 [文件] 占位标记
        comment_files = TicketCommentFileService.extract_comment_files(attachments)

        sync_config = TicketSyncConfigService.load_sync_config_sync(db)
        message_config = sync_config.get("messageSync") if isinstance(sync_config.get("messageSync"), dict) else {}
        if not bool(message_config.get("enabled")):
            return {"skipped": True, "reason": "message_sync_disabled"}

        bitable_result = {"skipped": True, "reason": "syncTicketCommentToBitable=false"}
        if bool(message_config.get("syncTicketCommentToBitable")):
            bitable_result = cls.append_comment_to_bitable_step_reason(
                db,
                ticket=ticket,
                content=cls._build_bitable_comment_text(content, image_keys, comment_files),
                user_name=user_name,
                created_at=created_at,
            )

        feishu_result = {"skipped": True, "reason": "syncTicketCommentToFeishuThread=false"}
        if bool(message_config.get("syncTicketCommentToFeishuThread")):
            group_config = sync_config.get("groupPush") if isinstance(sync_config.get("groupPush"), dict) else {}
            app_id, app_secret = TicketSyncNotifyService.resolve_feishu_auth(group_config)
            anchor_message_id, anchor_chat_id = cls._resolve_feishu_reply_anchor_with_chat(db, ticket)
            if not anchor_message_id:
                feishu_result = {"skipped": True, "reason": "missing_group_message_anchor"}
            elif not app_id or not app_secret:
                feishu_result = {"skipped": True, "reason": "missing_feishu_app_config"}
            else:
                # 结构化片段优先：发布归一化生成的 segments（mention 含选定 openId、image 有序），
                # 直接重建 at 标签，跳过"正则提取+模糊查询"猜测链路；无 segments 走既有回退
                comment_segments = cls._extract_comment_segments(attachments)
                content_segments = cls._extract_content_segments_from_attachments(attachments)
                reply_prefix = f"{user_name or '系统用户'}"
                mention_resolved = 0
                if comment_segments:
                    feishu_content = cls._build_feishu_text_from_segments(comment_segments)
                    mention_resolved = sum(
                        1
                        for seg in comment_segments
                        if str(seg.get("type") or "") == "mention" and str(seg.get("openId") or "").strip()
                    )
                elif content_segments:
                    feishu_content = cls._build_feishu_text_from_segments(content_segments)
                else:
                    feishu_content = content
                # @姓名 占位解析为群成员缓存中的 open_id 并替换为 at 标签（真实@）；
                # 优先限定锚点群，查不到回退全部已同步群；解析不出的占位保持原样（不阻断评论）。
                # 有 segments 时 @人已在发布期确定 openId，无需再走模糊查询。
                try:
                    from modules.ticket.dao.ticket_feishu_group_member_dao import (
                        TicketFeishuGroupMemberDao,
                    )
                    from modules.ticket.service.sync.ticket_feishu_group_member_service import (
                        TicketFeishuGroupMemberService,
                    )

                    if not comment_segments:
                        members = cls._resolve_comment_members(
                            lambda keyword, chat_ids: TicketFeishuGroupMemberDao.search_members(
                                db, chat_ids=chat_ids, keyword=keyword, limit=5
                            ),
                            feishu_content,
                            anchor_chat_id,
                        )
                        if members:
                            feishu_content, mention_open_ids = (
                                TicketFeishuGroupMemberService.replace_text_mentions_with_at_tags(
                                    feishu_content, members
                                )
                            )
                            mention_resolved = len(mention_open_ids)
                    # 操作人前缀升级：按操作人邮箱反查群成员缓存，
                    # 命中则前缀用 at 形式（飞书名，操作人自己也收到红点提醒"我发的评论"），
                    # 仅命中缓存未携带邮箱时用飞书名纯文本，均查不到回退站内用户名。
                    operator_email = str(operator_email or "").strip().lower()
                    if operator_email:
                        operator_rows = TicketFeishuGroupMemberDao.search_members(
                            db, chat_ids=[anchor_chat_id] if anchor_chat_id else None,
                            keyword=operator_email, limit=5,
                        )
                        operator_member = next(
                            (row for row in operator_rows if str(row.email or "").strip().lower() == operator_email),
                            None,
                        )
                        if operator_member:
                            feishu_name = str(operator_member.name or "").strip()
                            operator_open_id = str(operator_member.open_id or "").strip()
                            reply_prefix = (
                                f'<at user_id="{operator_open_id}">{feishu_name}</at>'
                                if operator_open_id
                                else feishu_name or reply_prefix
                            )
                except Exception as mention_exc:
                    logger.warning(
                        f"评论@人解析失败，按原文回帖: ticket_no={ticket.ticket_no}, error={mention_exc}"
                    )
                reply_content = f"{reply_prefix}：{feishu_content}"
                try:
                    feishu_result = {"skipped": False}
                    # 纯文件评论（无正文文本、无图片）：不再发送"前缀：" 空正文回帖，
                    # 只逐个发送文件消息，避免飞书会话出现一条空消息
                    if not feishu_content.strip() and not image_keys:
                        feishu_result["filesOnly"] = True
                        logger.info(
                            f"评论仅含文件，跳过空正文回帖: ticket_no={ticket.ticket_no}, "
                            f"file_count={len(comment_files)}"
                        )
                    else:
                        post_rows: list[list[dict[str, Any]]] | None = None
                        if image_keys:
                            # 带图评论走 post 富文本回帖分支：单条消息承载前缀+正文+全部图片。
                            # 有结构化片段时按原文顺序穿插构建（文本/@/图片混排，图片独立成行与既有形态一致）；
                            # 无片段（旧数据）时 @占位已替换为 <at> 标签字符串，拆为 text/at 元素、每图独立一行。
                            if comment_segments:
                                post_rows = cls._build_post_rows_from_segments(f"{reply_prefix}：", comment_segments)
                            else:
                                from modules.ticket.service.sync.ticket_feishu_group_member_service import (
                                    TicketFeishuGroupMemberService as _GroupMemberService,
                                )

                                post_rows = [
                                    _GroupMemberService.build_post_text_elements(
                                        f"{reply_prefix}：{feishu_content}"
                                    )
                                ]
                                for image_key in image_keys:
                                    post_rows.append([{"tag": "img", "image_key": image_key}])
                        reply_result = TicketSyncNotifyService.send_feishu_thread_reply(
                            app_id=app_id,
                            app_secret=app_secret,
                            message_id=anchor_message_id,
                            content=reply_content,
                            reply_in_thread=True,
                            post_rows=post_rows,
                        )
                        feishu_result.update(reply_result)
                        feishu_result["skipped"] = False
                        feishu_result["mentionResolved"] = mention_resolved
                        if image_keys:
                            feishu_result["postImageCount"] = len(image_keys)
                    # 本地上传文件：post 富文本不支持 file 元素（dev 实测 230001），
                    # 文件逐个以 msg_type=file 独立话题回复发送（在正文回帖之后），
                    # 单个失败仅记录该文件结果，不回滚已发出的正文回帖
                    if comment_files:
                        file_results = cls._send_comment_files_outbound(
                            app_id=app_id,
                            app_secret=app_secret,
                            anchor_message_id=anchor_message_id,
                            comment_files=comment_files,
                        )
                        feishu_result["fileResults"] = file_results
                except Exception as exc:
                    logger.warning(f"系统评论同步飞书话题失败: ticket_no={ticket.ticket_no}, error={exc}")
                    feishu_result = {"skipped": True, "reason": str(exc)}

        return {"skipped": False, "bitableSync": bitable_result, "feishuThreadSync": feishu_result}

    @classmethod
    def handle_feishu_message_event(
        cls,
        db: Session,
        payload: dict[str, Any],
        inbound_channel: str = "webhook",
    ) -> dict[str, Any]:
        """
        处理飞书消息事件，按配置同步话题评论到工单评论和多维表格。
        :param db: 数据库会话
        :param payload: 飞书事件订阅请求体
        :param inbound_channel: 入站通道，webhook 表示公网回调，ws 表示 SDK 长连接
        :return: 处理结果摘要
        """
        if "challenge" in payload:
            return {"challenge": payload.get("challenge")}
        header = payload.get("header") if isinstance(payload.get("header"), dict) else {}
        event = payload.get("event") if isinstance(payload.get("event"), dict) else {}
        message = event.get("message") if isinstance(event.get("message"), dict) else {}
        if not message:
            return {"skipped": True, "reason": "empty_message"}

        sync_config = TicketSyncConfigService.load_sync_config_sync(db)
        message_config = sync_config.get("messageSync") if isinstance(sync_config.get("messageSync"), dict) else {}
        if not bool(message_config.get("enabled")):
            return {"skipped": True, "reason": "message_sync_disabled"}
        if inbound_channel == "reconcile":
            # 对账补录通道：只受总开关与群白名单约束，语义与异步版一致
            pass
        elif inbound_channel == "ws":
            if not bool(message_config.get("feishuWsEnabled")):
                return {"skipped": True, "reason": "message_sync_disabled"}
        elif not bool(message_config.get("feishuEventEnabled")):
            return {"skipped": True, "reason": "message_sync_disabled"}

        chat_id = str(message.get("chat_id") or message.get("chatId") or "").strip()
        raw_allowed_chat_ids = message_config.get("allowedChatIds")
        allowed_chat_ids = raw_allowed_chat_ids if isinstance(raw_allowed_chat_ids, list) else []
        if allowed_chat_ids and chat_id not in allowed_chat_ids:
            return {"skipped": True, "reason": "chat_not_allowed", "chatId": chat_id}

        sender_open_id = cls._extract_sender_open_id(event)
        raw_ignored_open_ids = message_config.get("ignoreBotOpenIds")
        ignored_open_ids = raw_ignored_open_ids if isinstance(raw_ignored_open_ids, list) else []
        if sender_open_id and sender_open_id in ignored_open_ids:
            return {"skipped": True, "reason": "sender_ignored", "senderOpenId": sender_open_id}

        message_id = str(message.get("message_id") or message.get("messageId") or "").strip()
        root_id = str(message.get("root_id") or message.get("rootId") or "").strip()
        thread_id = str(message.get("thread_id") or message.get("threadId") or "").strip()
        parent_id = str(message.get("parent_id") or message.get("parentId") or "").strip()
        text_bundle = cls._extract_message_text_bundle(message)
        text = str(text_bundle.get("text") or "").strip()
        # 非文本消息（image/file/media 等）无正文但需保留记录，语义与异步版一致
        msg_type = str(message.get("message_type") or message.get("messageType") or "").strip()
        if not text and msg_type in cls.NON_TEXT_MSG_TYPES:
            text = cls.NON_TEXT_MSG_TYPE_LABELS.get(msg_type, f"[{msg_type}]")
        if not message_id or not text:
            return {"skipped": True, "reason": "empty_message_id_or_text"}

        ticket = cls._match_ticket_by_message_context(
            db,
            chat_id=chat_id,
            root_id=root_id,
            thread_id=thread_id,
            text=text,
        )
        if not ticket:
            return {"skipped": True, "reason": "ticket_not_matched", "messageId": message_id}

        comment_action = "skipped"
        comment_id = None
        external_created_at = cls._parse_datetime_value(
            message.get("create_time")
            or message.get("createTime")
            or header.get("create_time")
            or header.get("createTime")
        )
        sender_display_name = ""
        if bool(message_config.get("syncFeishuCommentToTicket", True)):
            sender_display_name = cls._resolve_sender_display_name(
                sync_config=sync_config,
                event=event,
                sender_open_id=sender_open_id,
            )
            comment, comment_action = TicketCommentCoreService.upsert_synced_comment(
                db,
                ticket_id=ticket.ticket_id,
                content=text,
                user_name=sender_display_name,
                source_type=cls.SOURCE_TYPE_FEISHU_THREAD,
                source_system="feishu_im",
                source_record_id=message_id,
                source_field="thread_message",
                source_segment_key=cls._build_feishu_source_segment_key(message_id),
                source_segment_index=0,
                source_content_hash=cls._text_sha256(text),
                external_created_at=external_created_at,
                attachments={
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "root_id": root_id,
                    "thread_id": thread_id,
                    "parent_id": parent_id,
                    "sender_open_id": sender_open_id,
                    "event_id": header.get("event_id") or header.get("eventId"),
                    "mentions": text_bundle.get("mentions") or [],
                    "content_segments": text_bundle.get("segments") or [],
                    "raw_content_text": text_bundle.get("rawText") or "",
                    # 非文本消息保留消息类型与原始内容键（image_key/file_key 等），
                    # 不下载文件，后续可按需经 resources 接口换取临时链接
                    "message_type": msg_type,
                    "media_content": cls._extract_media_content(message),
                },
                is_internal=False,
            )
            comment_id = getattr(comment, "id", None) if comment else None

        bitable_result = {"skipped": True, "reason": "syncFeishuCommentToBitable=false"}
        if bool(message_config.get("syncFeishuCommentToBitable")) and comment_action in {"created", "updated"}:
            if not sender_display_name:
                sender_display_name = cls._resolve_sender_display_name(
                    sync_config=sync_config,
                    event=event,
                    sender_open_id=sender_open_id,
                )
            bitable_result = cls.append_comment_to_bitable_step_reason(
                db,
                ticket=ticket,
                content=text,
                user_name=sender_display_name,
                created_at=external_created_at,
                content_segments=text_bundle.get("segments") or [],
            )

        db.commit()
        return {
            "skipped": False,
            "ticketId": ticket.ticket_id,
            "ticketNo": ticket.ticket_no,
            "messageId": message_id,
            "commentAction": comment_action,
            "commentId": comment_id,
            "bitableSync": bitable_result,
        }

    @classmethod
    async def handle_feishu_message_event_async(
        cls,
        db: AsyncSession,
        payload: dict[str, Any],
        inbound_channel: str = "webhook",
    ) -> dict[str, Any]:
        """
        处理飞书消息事件（异步主方法，配置门禁/锚点匹配/评论落库/多维表格回写语义与同步版逐行对齐）。
        :param db: 异步数据库会话
        :param payload: 飞书事件订阅请求体
        :param inbound_channel: 入站通道，webhook 表示公网回调，ws 表示 SDK 长连接
        :return: 处理结果摘要
        """
        if "challenge" in payload:
            return {"challenge": payload.get("challenge")}
        header = payload.get("header") if isinstance(payload.get("header"), dict) else {}
        event = payload.get("event") if isinstance(payload.get("event"), dict) else {}
        message = event.get("message") if isinstance(event.get("message"), dict) else {}
        if not message:
            return {"skipped": True, "reason": "empty_message"}

        sync_config = await TicketSyncConfigService.load_sync_config(db)
        message_config = sync_config.get("messageSync") if isinstance(sync_config.get("messageSync"), dict) else {}
        if not bool(message_config.get("enabled")):
            return {"skipped": True, "reason": "message_sync_disabled"}
        if inbound_channel == "reconcile":
            # 对账补录通道：只受总开关与群白名单约束，不依赖 ws/webhook 开关，
            # 保证长连接断链期间漏掉的消息始终可以通过历史拉取补录
            pass
        elif inbound_channel == "ws":
            if not bool(message_config.get("feishuWsEnabled")):
                return {"skipped": True, "reason": "message_sync_disabled"}
        elif not bool(message_config.get("feishuEventEnabled")):
            return {"skipped": True, "reason": "message_sync_disabled"}

        chat_id = str(message.get("chat_id") or message.get("chatId") or "").strip()
        raw_allowed_chat_ids = message_config.get("allowedChatIds")
        allowed_chat_ids = raw_allowed_chat_ids if isinstance(raw_allowed_chat_ids, list) else []
        if allowed_chat_ids and chat_id not in allowed_chat_ids:
            return {"skipped": True, "reason": "chat_not_allowed", "chatId": chat_id}

        sender_open_id = cls._extract_sender_open_id(event)
        raw_ignored_open_ids = message_config.get("ignoreBotOpenIds")
        ignored_open_ids = raw_ignored_open_ids if isinstance(raw_ignored_open_ids, list) else []
        if sender_open_id and sender_open_id in ignored_open_ids:
            return {"skipped": True, "reason": "sender_ignored", "senderOpenId": sender_open_id}

        message_id = str(message.get("message_id") or message.get("messageId") or "").strip()
        root_id = str(message.get("root_id") or message.get("rootId") or "").strip()
        thread_id = str(message.get("thread_id") or message.get("threadId") or "").strip()
        parent_id = str(message.get("parent_id") or message.get("parentId") or "").strip()
        text_bundle = cls._extract_message_text_bundle(message)
        text = str(text_bundle.get("text") or "").strip()
        # 非文本消息（image/file/media 等）无正文但需保留记录：文本占位标识消息类型，
        # 原始 message_key 存 attachments（2026-10-13 起，此前图片消息被整条丢弃）
        msg_type = str(message.get("message_type") or message.get("messageType") or "").strip()
        media_placeholder = ""
        if not text and msg_type in cls.NON_TEXT_MSG_TYPES:
            media_placeholder = cls.NON_TEXT_MSG_TYPE_LABELS.get(msg_type, f"[{msg_type}]")
            text = media_placeholder
        if not message_id or not text:
            return {"skipped": True, "reason": "empty_message_id_or_text"}

        ticket = await cls._match_ticket_by_message_context_async(
            db,
            chat_id=chat_id,
            root_id=root_id,
            thread_id=thread_id,
            text=text,
        )
        if not ticket:
            return {"skipped": True, "reason": "ticket_not_matched", "messageId": message_id}

        # @机器人 AI 指令解析（messageSync.aiCommandEnabled 开关，默认关闭）：
        # 命中指令时触发 AI 分析并回帖确认，消息不再落评论——避免指令文本同时以
        # extraInstruction 与评论两份进入分析输入；返回 None 时继续正常落评论链路。
        command_result = await TicketFeishuCommandService.detect_and_dispatch_async(
            db,
            sync_config=sync_config,
            message_config=message_config,
            ticket=ticket,
            text=text,
            mentions=text_bundle.get("mentions") or [],
            sender_open_id=sender_open_id,
            message_id=message_id,
            thread_id=thread_id,
        )
        if command_result is not None:
            await db.commit()
            return {
                "skipped": False,
                "command": command_result,
                "messageId": message_id,
            }

        comment_action = "skipped"
        comment_id = None
        comment = None
        external_created_at = cls._parse_datetime_value(
            message.get("create_time")
            or message.get("createTime")
            or header.get("create_time")
            or header.get("createTime")
        )
        sender_display_name = ""
        if bool(message_config.get("syncFeishuCommentToTicket", True)):
            sender_display_name = await cls._resolve_sender_display_name_async(
                sync_config=sync_config,
                event=event,
                sender_open_id=sender_open_id,
            )
            comment, comment_action = await TicketCommentCoreService.upsert_synced_comment_async(
                db,
                ticket_id=ticket.ticket_id,
                content=text,
                user_name=sender_display_name,
                source_type=cls.SOURCE_TYPE_FEISHU_THREAD,
                source_system="feishu_im",
                source_record_id=message_id,
                source_field="thread_message",
                source_segment_key=cls._build_feishu_source_segment_key(message_id),
                source_segment_index=0,
                source_content_hash=cls._text_sha256(text),
                external_created_at=external_created_at,
                attachments={
                    "chat_id": chat_id,
                    "message_id": message_id,
                    "root_id": root_id,
                    "thread_id": thread_id,
                    "parent_id": parent_id,
                    "sender_open_id": sender_open_id,
                    "event_id": header.get("event_id") or header.get("eventId"),
                    "mentions": text_bundle.get("mentions") or [],
                    "content_segments": text_bundle.get("segments") or [],
                    "raw_content_text": text_bundle.get("rawText") or "",
                    # 非文本消息保留消息类型与原始内容键（image_key/file_key 等），
                    # 不下载文件，后续可按需经 resources 接口换取临时链接
                    "message_type": msg_type,
                    "media_content": cls._extract_media_content(message),
                },
                is_internal=False,
            )
            comment_id = getattr(comment, "id", None) if comment else None

        bitable_result = {"skipped": True, "reason": "syncFeishuCommentToBitable=false"}
        if bool(message_config.get("syncFeishuCommentToBitable")) and comment_action in {"created", "updated"}:
            if not sender_display_name:
                sender_display_name = await cls._resolve_sender_display_name_async(
                    sync_config=sync_config,
                    event=event,
                    sender_open_id=sender_open_id,
                )
            bitable_result = await cls.append_comment_to_bitable_step_reason_async(
                db,
                ticket=ticket,
                content=text,
                user_name=sender_display_name,
                created_at=external_created_at,
                content_segments=text_bundle.get("segments") or [],
            )

        await db.commit()
        # 评论图片入站旁路识别（recognizeOnIngest，二期）：入库成功且带图时
        # fire-and-forget 起识别协程，跑在当前派发循环上，绝不阻塞/影响本链路；
        # 开关与主开关在识别方法内部判断，未开时方法秒回 None（零开销）。
        if comment_action in {"created", "updated"} and comment_id:
            try:
                from modules.ticket.service.ai.ticket_image_recognition_service import (
                    TicketImageRecognitionService,
                )

                comment_attachments_snapshot = comment.attachments if comment is not None else None
                asyncio.create_task(
                    TicketImageRecognitionService.recognize_comment_image_on_ingest_async(
                        ticket_id=ticket.ticket_id,
                        attachments=comment_attachments_snapshot,
                    )
                )
            except Exception as ingest_exc:
                logger.warning(
                    f"评论图片入站旁路识别投递失败(不影响入库): ticket_id={ticket.ticket_id}, reason={ingest_exc}"
                )
        return {
            "skipped": False,
            "ticketId": ticket.ticket_id,
            "ticketNo": ticket.ticket_no,
            "messageId": message_id,
            "commentAction": comment_action,
            "commentId": comment_id,
            "bitableSync": bitable_result,
        }

