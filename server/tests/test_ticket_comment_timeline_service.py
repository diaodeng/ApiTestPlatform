"""工单评论时间线服务单测：升序排序、外部时间优先、内部标记、图片识别文本按 contentKey 内联、占位与截断。

背景：深度分析 prompt 此前只含工单标题/描述，评论从未进入分析上下文；
本服务提供按时间升序的评论时间线文本，评论图片识别文本按评论归属内联
（识别结果按 content_key 精确关联，无需改表）。
"""
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from modules.ticket.service.ai.ticket_comment_timeline_service import (
    TicketCommentTimelineItem,
    TicketCommentTimelineService,
)


# 真实入库的评论图片 attachments 结构（collect_comment_image_refs 只认这两种）：
# 单图消息 message_type=image + media_content.image_key；自传图无 message_id + comment_images
def _image_attachments(image_key: str, uploaded: bool = True) -> dict:
    """构造单图消息 attachments。"""
    attachments = {"message_type": "image", "media_content": {"image_key": image_key}}
    if uploaded:
        attachments["comment_images"] = [{"image_key": image_key}]
    return attachments


def _make_item(
    comment_id: int = 1,
    user_name: str = "张三",
    content: str = "门店反映POS无法结账",
    is_internal: bool = False,
    create_time: datetime | None = None,
    external_created_at: datetime | None = None,
    attachments: dict | None = None,
) -> TicketCommentTimelineItem:
    """构造时间线条目（display_time 由外部时间优先语义在外部计算）。"""
    display_time = external_created_at or create_time
    return TicketCommentTimelineItem(
        comment_id=comment_id,
        user_name=user_name,
        content=content,
        is_internal=is_internal,
        display_time=display_time,
        attachments=attachments,
    )


class BuildCommentTimelineTextTests(unittest.TestCase):
    """build_comment_timeline_text 纯构建逻辑。"""

    def test_ascending_order_and_line_format(self):
        """评论文本行格式：时间 人员：内容。"""
        items = [_make_item(comment_id=1, content="第一条")]
        text = TicketCommentTimelineService.build_comment_timeline_text(items, None)
        self.assertIn("第一条", text)
        self.assertIn("张三", text)
        # 无时间时前缀只剩人员
        self.assertIn("：第一条", text)

    def test_internal_mark(self):
        """内部评论应追加（内部）标记。"""
        items = [_make_item(is_internal=True, content="内部备注")]
        text = TicketCommentTimelineService.build_comment_timeline_text(items, None)
        self.assertIn("张三（内部）：内部备注", text)

    def test_empty_content_with_image_shows_placeholder_body(self):
        """无文字纯图评论：正文显示（仅图片，无文字）。"""
        items = [_make_item(content="", attachments=_image_attachments("img_a"))]
        text = TicketCommentTimelineService.build_comment_timeline_text(items, None)
        self.assertIn("（仅图片，无文字）", text)
        self.assertIn("[图片（未识别）]", text)

    def test_empty_content_no_image_skipped(self):
        """无文字且无图片的评论整行跳过。"""
        items = [_make_item(content="   ", attachments=None)]
        text = TicketCommentTimelineService.build_comment_timeline_text(items, None)
        self.assertEqual(text, "")

    def test_recognized_image_inline_by_content_key(self):
        """识别命中：按 contentKey 关联并在评论行下缩进插入识别文本。"""
        items = [
            _make_item(
                content="看这张图",
                attachments={"message_type": "image", "media_content": {"image_key": "img_a"}},
            )
        ]
        recognize_result = {
            "recognized": [
                {
                    "contentType": "image_key",
                    "contentKey": "img_a",
                    "source": "comment_uploaded",
                    "fileName": "receipt.png",
                    "text": "小票号1040 时间09:59",
                }
            ]
        }
        text = TicketCommentTimelineService.build_comment_timeline_text(items, recognize_result)
        self.assertIn("[图片 receipt.png 识别] 小票号1040 时间09:59", text)
        # 缩进内联（挂在评论行下）
        self.assertIn("\n    [图片", text)

    def test_unrecognized_image_placeholder(self):
        """识别未命中（截断/失败）：显示未识别占位，AI 知道此处曾有图。"""
        items = [
            _make_item(
                content="看图",
                attachments={"message_type": "image", "media_content": {"image_key": "img_missing"}},
            )
        ]
        text = TicketCommentTimelineService.build_comment_timeline_text(items, {"recognized": []})
        self.assertIn("[图片（未识别）]", text)

    def test_include_image_text_false_only_placeholder(self):
        """include_image_text=False：识别命中也不产文本，只占位（注入开关关闭场景）。"""
        items = [
            _make_item(
                content="看图",
                attachments={"message_type": "image", "media_content": {"image_key": "img_a"}},
            )
        ]
        recognize_result = {
            "recognized": [
                {"contentKey": "img_a", "source": "comment_uploaded", "fileName": "a.png", "text": "内容"}
            ]
        }
        text = TicketCommentTimelineService.build_comment_timeline_text(
            items, recognize_result, include_image_text=False
        )
        self.assertIn("[图片 a.png（未识别）]", text)
        self.assertNotIn("识别]", text)

    def test_bitable_attachment_not_inlined_into_timeline(self):
        """工单附件图（bitable_attachment 来源）不属于任何评论，不进时间线。"""
        items = [_make_item(content="纯文字评论")]
        recognize_result = {
            "recognized": [
                {"contentKey": "file_x", "source": "bitable_attachment", "fileName": "f.png", "text": "附件内容"}
            ]
        }
        text = TicketCommentTimelineService.build_comment_timeline_text(items, recognize_result)
        self.assertNotIn("附件内容", text)
        self.assertIn("纯文字评论", text)

    def test_max_chars_truncation(self):
        """超长文本截断并注明。"""
        items = [_make_item(content="很长的评论" * 200)]
        text = TicketCommentTimelineService.build_comment_timeline_text(items, None, max_chars=100)
        self.assertTrue(text.startswith("...") is False)
        self.assertLessEqual(len(text), 100 + len("\n...（已截断：评论时间线过长）"))
        self.assertIn("已截断", text)

    def test_empty_items_return_empty_string(self):
        """空评论列表返回空串（调用方据此跳过 prompt 段落）。"""
        self.assertEqual(TicketCommentTimelineService.build_comment_timeline_text([], None), "")
        self.assertEqual(TicketCommentTimelineService.build_comment_timeline_text(None, None), "")


class FetchCommentRowsAsyncTests(unittest.IsolatedAsyncioTestCase):
    """fetch_comment_rows_async 查询与排序。"""

    def _make_row(self, *, id: int, create_time: datetime, external_created_at: datetime | None = None):
        """构造查询返回行（模拟 db.execute(...).all() 的 Row）。"""
        return SimpleNamespace(
            id=id,
            user_name=f"用户{id}",
            content=f"内容{id}",
            is_internal=False,
            create_time=create_time,
            external_created_at=external_created_at,
            attachments=None,
        )

    async def test_desc_query_reversed_to_ascending(self):
        """查询按 create_time desc 取最近N条，反转为时间升序输出。"""
        base = datetime(2026, 12, 1, 10, 0, 0)
        rows = [
            self._make_row(id=3, create_time=base),
            self._make_row(id=2, create_time=base),
            self._make_row(id=1, create_time=base),
        ]
        mock_db = MagicMock()
        mock_db.execute = AsyncMock(return_value=SimpleNamespace(all=lambda: rows))
        items = await TicketCommentTimelineService.fetch_comment_rows_async(mock_db, ticket_id=123)
        # 反转后 id=1 在最前（时间升序）
        self.assertEqual([item.comment_id for item in items], [1, 2, 3])

    async def test_display_time_prefers_external_created_at(self):
        """展示时间优先 external_created_at，缺失回退 create_time。"""
        base = datetime(2026, 12, 1, 10, 0, 0)
        external = datetime(2026, 11, 30, 8, 30, 0)
        rows = [self._make_row(id=1, create_time=base, external_created_at=external)]
        mock_db = MagicMock()
        mock_db.execute = AsyncMock(return_value=SimpleNamespace(all=lambda: rows))
        items = await TicketCommentTimelineService.fetch_comment_rows_async(mock_db, ticket_id=123)
        self.assertEqual(items[0].display_time, external)
        # 无外部时间回退 create_time
        rows2 = [self._make_row(id=2, create_time=base, external_created_at=None)]
        mock_db.execute = AsyncMock(return_value=SimpleNamespace(all=lambda: rows2))
        items2 = await TicketCommentTimelineService.fetch_comment_rows_async(mock_db, ticket_id=123)
        self.assertEqual(items2[0].display_time, base)


if __name__ == "__main__":
    unittest.main()
