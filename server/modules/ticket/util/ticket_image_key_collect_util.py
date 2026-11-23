"""工单附件图片键收集 util。

纯函数集合：从工单与评论的附件元信息中收集待识别的图片内容键
（不含下载、不含提示词、不含数据库访问），供识别子服务按键查缓存与下载。
收集口径与既有展示链路一致：
- 多维表格附件：extra_data.bitable_attachments.ticketAttachments（fileToken/type/name/size）；
- 评论/消息媒体：TicketMessage.attachments JSON（image 消息的 image_key、post 富文本
  内嵌 post_media 列表），解析口径复用 TicketCommentMediaUrlService 的既有方法。
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from modules.ticket.service.attachment.ticket_comment_media_url_service import TicketCommentMediaUrlService


@dataclass(frozen=True)
class TicketImageRef:
    """待识别附件引用（唯一标识一个飞书内容键）。"""

    content_type: str  # image_key / file_token
    content_key: str
    source: str  # bitable_attachment / comment_message / comment_uploaded
    file_name: str
    mime_type: str
    file_size: int | None
    # 承载消息ID（群消息图换链必填；应用自传图与 bitable 附件为空串）
    message_id: str = ""


class TicketImageKeyCollectUtil:
    """工单附件图片键收集工具（无副作用纯函数）。"""

    # 常见图片扩展名（fileToken 附件 type 缺失时按文件名兜底判断）
    IMAGE_EXTENSIONS = (".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp")

    @classmethod
    def collect_ticket_image_refs(cls, ticket_extra_data: Any) -> list[TicketImageRef]:
        """
        从工单 extra_data 收集多维表格附件中的图片引用。
        :param ticket_extra_data: 工单 extra_data（dict 或 JSON 字符串）
        :return: 图片引用列表（按出现顺序去重）
        """
        extra = cls._as_dict(ticket_extra_data)
        if not extra:
            return []
        # 真实结构为 {"ticketAttachments": [{name,size,type,fileToken}]} 包一层
        attachments = cls._as_dict(extra.get("bitable_attachments")).get("ticketAttachments")
        return cls._collect_bitable_refs(attachments if isinstance(attachments, list) else [])

    @classmethod
    def collect_comment_image_refs(cls, comment_attachments_list: list[Any]) -> list[TicketImageRef]:
        """
        从评论/消息的 attachments 元信息列表收集图片引用。
        :param comment_attachments_list: 各评论的 attachments（dict/JSON字符串混合列表）
        :return: 图片引用列表（按出现顺序去重）
        """
        refs: list[TicketImageRef] = []
        for raw in comment_attachments_list or []:
            attachments = cls._as_dict(raw)
            if not attachments:
                continue
            message_type = str(attachments.get("message_type") or "").strip().lower()
            media_content = attachments.get("media_content")
            # 承载消息ID：入站群消息图片必有；本地评论自传图只存 image_key 无 message_id
            message_id = str(attachments.get("message_id") or "").strip()
            # post 富文本内嵌媒体：post_media 按序与 comment_images 对应，
            # 有 message_id=入站群消息（resources 接口），无=应用自传（直连下载）
            post_queries = TicketCommentMediaUrlService.build_post_media_queries(media_content)
            is_uploaded_post = bool(post_queries) and not message_id
            if message_type == "image":
                # 单图消息：media_content.image_key
                content = TicketCommentMediaUrlService.parse_media_content(media_content)
                image_key = str(content.get("image_key") or "").strip()
                if image_key:
                    # 本地自传单图：attachments.comment_images 携带且无 message_id
                    uploaded = not message_id and bool(attachments.get("comment_images"))
                    refs.append(
                        TicketImageRef(
                            content_type="image_key",
                            content_key=image_key,
                            source="comment_uploaded" if uploaded else "comment_message",
                            file_name="",
                            mime_type="image/png",
                            file_size=None,
                            message_id=message_id,
                        )
                    )
                continue
            for content_key, resource_type in post_queries:
                if resource_type != "image":
                    continue
                refs.append(
                    TicketImageRef(
                        content_type="image_key",
                        content_key=content_key,
                        source="comment_uploaded" if is_uploaded_post else "comment_message",
                        file_name="",
                        mime_type="image/png",
                        file_size=None,
                        message_id=message_id,
                    )
                )
        return cls._dedupe(refs)

    @classmethod
    def merge_refs(cls, *ref_lists: list[TicketImageRef]) -> list[TicketImageRef]:
        """
        合并多来源引用并按内容键去重（先出现者优先）。
        :param ref_lists: 多组引用列表
        :return: 合并去重后的引用列表
        """
        merged: list[TicketImageRef] = []
        for refs in ref_lists:
            merged.extend(refs)
        return cls._dedupe(merged)

    @classmethod
    def is_image_mime(cls, mime_type: str, file_name: str = "", allowed_mime_types: list[str] | None = None) -> bool:
        """
        判断附件是否属于允许识别的 MIME 白名单（类型扩展点：一期仅图片，
        后续协议层支持文档后在 allowedMimeTypes 中追加即自动开启）。
        :param mime_type: 附件 MIME 类型
        :param file_name: 附件文件名（MIME 缺失时按扩展名兜底）
        :param allowed_mime_types: 配置的允许识别 MIME 白名单
        :return: 是否允许识别
        """
        normalized = str(mime_type or "").strip().lower()
        allowed = {str(item or "").strip().lower() for item in (allowed_mime_types or []) if str(item or "").strip()}
        if normalized and allowed:
            if normalized in allowed:
                return True
        # MIME 缺失时按扩展名兜底（仅图片扩展，文件名可信度有限不放宽到任意白名单）
        if not normalized:
            name = str(file_name or "").strip().lower()
            if name.endswith(cls.IMAGE_EXTENSIONS) and (not allowed or any(a.startswith("image/") for a in allowed)):
                return True
        return False

    @classmethod
    def _collect_bitable_refs(cls, attachments: list[Any]) -> list[TicketImageRef]:
        """从 ticketAttachments 列表收集图片附件引用。"""
        refs: list[TicketImageRef] = []
        for item in attachments:
            if not isinstance(item, dict):
                continue
            file_token = str(item.get("fileToken") or "").strip()
            if not file_token:
                continue
            mime_type = str(item.get("type") or "").strip()
            file_name = str(item.get("name") or "").strip()
            size = item.get("size")
            refs.append(
                TicketImageRef(
                    content_type="file_token",
                    content_key=file_token,
                    source="bitable_attachment",
                    file_name=file_name,
                    mime_type=mime_type,
                    file_size=int(size) if isinstance(size, (int, float)) else None,
                )
            )
        return cls._dedupe(refs)

    @classmethod
    def _dedupe(cls, refs: list[TicketImageRef]) -> list[TicketImageRef]:
        """按 (content_type, content_key) 去重，保持出现顺序。"""
        seen: set[tuple[str, str]] = set()
        unique: list[TicketImageRef] = []
        for ref in refs:
            key = (ref.content_type, ref.content_key)
            if key in seen:
                continue
            seen.add(key)
            unique.append(ref)
        return unique

    @classmethod
    def _as_dict(cls, raw: Any) -> dict[str, Any]:
        """把 dict 或 JSON 字符串安全解析为 dict，失败返回空 dict。"""
        if isinstance(raw, dict):
            return raw
        text = str(raw or "").strip()
        if not text:
            return {}
        try:
            parsed = json.loads(text)
        except Exception:
            return {}
        return parsed if isinstance(parsed, dict) else {}
