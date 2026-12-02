from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from modules.ticket.entity.do.ticket_do import TicketComment
from modules.ticket.util.ticket_image_key_collect_util import (
    TicketImageKeyCollectUtil,
    TicketImageRef,
)
from utils.log_util import logger


@dataclass
class TicketCommentTimelineItem:
    """评论时间线条目（业务核心数据载体，禁止提前转 dict 参与业务编排）。"""

    comment_id: int
    user_name: str
    content: str
    is_internal: bool
    # 展示时间：外部评论优先 external_created_at，缺失回退 create_time
    display_time: datetime | None
    # 评论附件原样 JSON（含 message_id/media_content/comment_images），供图片键解析
    attachments: dict | None = field(default=None)


class TicketCommentTimelineService:
    """
    工单评论时间线服务。

    职责：为深度 AI 分析提供按时间升序的评论上下文文本，评论中的图片
    识别文本按评论归属内联（识别结果按 content_key 精确关联，无需改表）。
    该能力此前缺失：深度分析 prompt 只含工单标题/描述，AI 看不到
    处理沟通脉络与评论图片内容。
    """

    # 默认最多取最近评论条数（与分类链路 build_ticket_comment_context 口径一致）
    DEFAULT_COMMENT_LIMIT = 30
    # 注入文本总长上限（超出截断并注明，防止单条超长工单挤占 prompt 预算）
    DEFAULT_MAX_CHARS = 6000

    # ---------------- 查询 ----------------

    @classmethod
    async def fetch_comment_rows_async(
        cls, db: AsyncSession, *, ticket_id: int, limit: int = DEFAULT_COMMENT_LIMIT
    ) -> list[TicketCommentTimelineItem]:
        """
        查询工单评论并构建时间线条目（异步主方法）。

        实现过程：
        1. 按 create_time desc, id desc 取最近 limit 条（与既有评论链路排序口径一致）；
        2. 反转为时间升序，AI 可读出"先后干了什么、纠正了什么"；
        3. 展示时间优先 external_created_at（外部同步评论 create_time 已直接存
           外部时间，但更新分支只刷新 external_created_at 不回写 create_time，
           取两者较可信者），缺失回退 create_time。

        :param db: 异步数据库会话
        :param ticket_id: 工单ID
        :param limit: 最多取最近评论数量
        :return: 按时间升序排列的时间线条目列表
        """
        safe_limit = max(int(limit or cls.DEFAULT_COMMENT_LIMIT), 1)
        rows = (
            (
                await db.execute(
                    select(
                        TicketComment.id,
                        TicketComment.user_name,
                        TicketComment.content,
                        TicketComment.is_internal,
                        TicketComment.create_time,
                        TicketComment.external_created_at,
                        TicketComment.attachments,
                    )
                    .where(TicketComment.ticket_id == ticket_id)
                    .order_by(TicketComment.create_time.desc(), TicketComment.id.desc())
                    .limit(safe_limit)
                )
            )
            .all()
        )
        items: list[TicketCommentTimelineItem] = []
        for row in reversed(rows):
            # 反转为时间升序后再逐行构建
            display_time = row.external_created_at or row.create_time
            attachments = row.attachments if isinstance(row.attachments, dict) else None
            items.append(
                TicketCommentTimelineItem(
                    comment_id=int(row.id),
                    user_name=str(row.user_name or "").strip(),
                    content=str(row.content or "").strip(),
                    is_internal=bool(row.is_internal),
                    display_time=display_time,
                    attachments=attachments,
                )
            )
        return items

    # ---------------- 文本构建 ----------------

    @classmethod
    def build_comment_timeline_text(
        cls,
        comment_items: list[TicketCommentTimelineItem],
        recognize_result: dict[str, Any] | None = None,
        *,
        include_image_text: bool = True,
        max_chars: int = DEFAULT_MAX_CHARS,
    ) -> str:
        """
        构建注入 AI prompt 的评论时间线文本（纯函数，无 DB 无网络副作用）。

        实现过程：
        1. 逐条评论渲染"时间 人员：内容"行（内部评论追加标记）；
        2. 评论图片内联：解析评论自身 attachments 的图片键，与识别编排返回的
           recognized 条目按 contentKey 匹配；命中则在该评论行下缩进插入识别文本，
           未命中（截断/未识别/失败）显示占位，让 AI 知道此处曾有图片但无内容；
        3. include_image_text=False 时只输出 [图片] 占位（注入开关关闭时识别被
           跳过的场景，时间线文本本身仍然输出）；
        4. 总长超限截断并注明；无有效评论返回空串（调用方据此跳过注入段）。

        :param comment_items: fetch_comment_rows_async 返回的时间线条目（升序）
        :param recognize_result: recognize_ticket_images_async 的返回结果（可为 None）
        :param include_image_text: 是否内联图片识别文本
        :param max_chars: 注入文本总长上限
        :return: 时间线文本；无有效评论返回空串
        """
        if not comment_items:
            return ""
        # 识别结果索引：contentKey -> {fileName, text}，供评论图片精确关联
        recognized_map = cls._build_recognized_map(recognize_result)
        lines: list[str] = []
        for item in comment_items:
            content = str(item.content or "").strip()
            user_text = str(item.user_name or "").strip() or "未知人员"
            time_text = cls._format_display_time(item.display_time)
            internal_mark = "（内部）" if item.is_internal else ""
            # 评论图片键解析（每条评论独立解析，识别文本按归属内联）
            comment_refs = TicketImageKeyCollectUtil.collect_comment_image_refs(
                [item.attachments] if item.attachments else []
            )
            has_images = bool(comment_refs)
            # 无文字但有图：正文用占位说明，避免空行让 AI 误读为分隔符
            body = content if content else ("（仅图片，无文字）" if has_images else "")
            if not body and not has_images:
                continue
            prefix_parts = [part for part in (time_text, f"{user_text}{internal_mark}") if part]
            prefix = " ".join(prefix_parts)
            line = f"{prefix}：{body}" if prefix else body
            lines.append(line)
            # 图片内联段（挂在对应评论行下）
            for ref in comment_refs:
                lines.extend(cls._render_image_lines(ref, recognized_map, include_image_text))
        if not lines:
            return ""
        body_text = "\n".join(lines)
        limit = max(int(max_chars or cls.DEFAULT_MAX_CHARS), 1)
        if len(body_text) > limit:
            logger.info(f"评论时间线注入文本截断: {len(body_text)}字符截为{limit}字符")
            body_text = body_text[:limit] + "\n...（已截断：评论时间线过长）"
        return body_text

    @classmethod
    def _build_recognized_map(cls, recognize_result: dict[str, Any] | None) -> dict[str, dict[str, str]]:
        """
        将识别编排返回的 recognized 列表转为 contentKey 索引。

        :param recognize_result: recognize_ticket_images_async 返回结果
        :return: {contentKey: {"fileName": ..., "text": ...}}（无识别结果返回空 dict）
        """
        recognized = (
            recognize_result.get("recognized") if isinstance(recognize_result, dict) else None
        )
        mapping: dict[str, dict[str, str]] = {}
        for item in recognized or []:
            if not isinstance(item, dict):
                continue
            content_key = str(item.get("contentKey") or "").strip()
            text = str(item.get("text") or "").strip()
            if not content_key or not text:
                continue
            # 同键重复时保留后出现者（编排已按键去重，此处防御）
            mapping[content_key] = {
                "fileName": str(item.get("fileName") or "").strip(),
                "text": text,
            }
        return mapping

    @classmethod
    def _render_image_lines(
        cls,
        ref: TicketImageRef,
        recognized_map: dict[str, dict[str, str]],
        include_image_text: bool,
    ) -> list[str]:
        """
        渲染单张评论图片的内联文本行（缩进挂在评论行下）。

        :param ref: 评论图片引用
        :param recognized_map: contentKey 索引的识别结果
        :param include_image_text: 是否内联识别文本
        :return: 文本行列表（含图片时非空）
        """
        recognized = recognized_map.get(ref.content_key)
        file_name = str((recognized or {}).get("fileName") or ref.file_name or "").strip()
        if not include_image_text:
            # 开关关闭：只占位不产识别文本
            return [f"    [图片{' ' + file_name if file_name else ''}（未识别）]"]
        if recognized:
            text = str(recognized.get("text") or "").strip()
            name_part = f" {file_name}" if file_name else ""
            return [f"    [图片{name_part} 识别] {text}"]
        # 未命中：截断/未识别/失败都归为未识别占位
        return [f"    [图片{' ' + file_name if file_name else ''}（未识别）]"]

    @staticmethod
    def _format_display_time(value: datetime | None) -> str:
        """
        格式化评论展示时间。

        :param value: 展示时间（external_created_at 优先，回退 create_time）
        :return: "YYYY-MM-DD HH:MM:SS"；空值返回空串
        """
        if isinstance(value, datetime):
            return value.strftime("%Y-%m-%d %H:%M:%S")
        return ""
