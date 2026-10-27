"""工单评论@人结构化与穿插展示单测：封闭集合切分、segments 归一化、出站优先级与入站占位符位置切分。"""
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from modules.ticket.service.collaboration.ticket_comment_segment_service import TicketCommentSegmentService
from modules.ticket.service.collaboration.ticket_message_sync_service import TicketMessageSyncService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService


class NormalizeCommentMentionsTests(unittest.TestCase):
    """mentions 归一化：过滤无效项、去重、按正文实际出现过滤。"""

    def test_filters_absent_and_invalid(self):
        """正文中未出现的 @姓名、缺 openId 的条目应被剔除。"""
        result = TicketCommentSegmentService.normalize_comment_mentions(
            content="处理完成 @张三",
            mentions=[
                {"name": "张三", "openId": "ou_1"},
                {"name": "李四", "openId": "ou_2"},
                {"name": "王五", "openId": ""},
                {"name": "", "openId": "ou_3"},
            ],
        )
        self.assertEqual(result, [{"name": "张三", "openId": "ou_1"}])

    def test_dedupes_same_name_and_openid(self):
        """同 name+openId 的重复条目应去重。"""
        result = TicketCommentSegmentService.normalize_comment_mentions(
            content="@张三 @张三",
            mentions=[
                {"name": "张三", "openId": "ou_1"},
                {"name": "张三", "openId": "ou_1"},
            ],
        )
        self.assertEqual(result, [{"name": "张三", "openId": "ou_1"}])

    def test_non_list_returns_empty(self):
        """非法形态应返回空列表。"""
        self.assertEqual(TicketCommentSegmentService.normalize_comment_mentions(content="x", mentions=None), [])


class BuildCommentSegmentsTests(unittest.TestCase):
    """位置感知片段构建：@人封闭集合精确成段、[图片] 占位符原位消费、未选中 @文本 保持原样。"""

    def test_zhang_test_case(self):
        """"@zhang test 一下"（实际人名 zhang）应命中 @zhang，" test 一下" 留为文本。"""
        segments = TicketCommentSegmentService.build_comment_segments(
            content="@zhang test 一下",
            mentions=[{"name": "zhang", "openId": "ou_z"}],
            image_keys=[],
        )
        self.assertEqual(
            segments,
            [
                {"type": "mention", "text": "@zhang", "name": "zhang", "openId": "ou_z"},
                {"type": "text", "text": " test 一下"},
            ],
        )

    def test_long_name_first(self):
        """长名优先：@Michael Lo 应整体命中 Michael Lo 而非 Michael。"""
        segments = TicketCommentSegmentService.build_comment_segments(
            content="找 @Michael Lo 确认",
            mentions=[
                {"name": "Michael", "openId": "ou_m"},
                {"name": "Michael Lo", "openId": "ou_ml"},
            ],
            image_keys=[],
        )
        mention_segments = [seg for seg in segments if seg["type"] == "mention"]
        self.assertEqual(len(mention_segments), 1)
        self.assertEqual(mention_segments[0]["openId"], "ou_ml")

    def test_inline_image_position(self):
        """[图片] 占位符应按原文位置消费图片键（编辑器行内插图核心场景）。"""
        segments = TicketCommentSegmentService.build_comment_segments(
            content="看图[图片]完了",
            mentions=[],
            image_keys=["img_a"],
        )
        self.assertEqual(
            segments,
            [
                {"type": "text", "text": "看图"},
                {"type": "image", "imageKey": "img_a"},
                {"type": "text", "text": "完了"},
            ],
        )

    def test_placeholder_more_than_images_keeps_text(self):
        """占位符多于图片（异常场景）：多余占位符保留为普通文本。"""
        segments = TicketCommentSegmentService.build_comment_segments(
            content="看[图片]和[图片]",
            mentions=[],
            image_keys=["img_a"],
        )
        self.assertEqual(
            segments,
            [
                {"type": "text", "text": "看"},
                {"type": "image", "imageKey": "img_a"},
                {"type": "text", "text": "和"},
                {"type": "text", "text": "[图片]"},
            ],
        )

    def test_images_without_placeholder_appended_tail(self):
        """正文无占位符（App 端选图/一期旧数据）：图片尾部追加。"""
        segments = TicketCommentSegmentService.build_comment_segments(
            content="纯文本描述",
            mentions=[],
            image_keys=["img_a", "img_b"],
        )
        self.assertEqual(
            segments,
            [
                {"type": "text", "text": "纯文本描述"},
                {"type": "image", "imageKey": "img_a"},
                {"type": "image", "imageKey": "img_b"},
            ],
        )

    def test_empty_content_with_images(self):
        """空正文纯图评论应仅返回图片片段。"""
        segments = TicketCommentSegmentService.build_comment_segments(content="", mentions=[], image_keys=["img_a"])
        self.assertEqual(segments, [{"type": "image", "imageKey": "img_a"}])

    def test_no_mentions_no_images_single_text(self):
        """无提及无图片应返回单个文本片段。"""
        segments = TicketCommentSegmentService.build_comment_segments(content="纯文本", mentions=[], image_keys=[])
        self.assertEqual(segments, [{"type": "text", "text": "纯文本"}])


class NormalizeCommentAttachmentsSegmentsTests(unittest.TestCase):
    """发布归一化：mentions+图片 → segments（text/mention + 尾部 image）。"""

    def test_segments_with_mentions_and_images(self):
        """有提及与图片时应生成完整有序 segments 并保留 mentions。"""
        attachments = {
            "comment_images": [{"image_key": "img_a"}],
            "mentions": [{"name": "张三", "openId": "ou_1"}],
        }
        result = TicketCommentSegmentService.normalize_comment_attachments(
            attachments=attachments, content="看图 @张三"
        )
        self.assertEqual(result["mentions"], [{"name": "张三", "openId": "ou_1"}])
        self.assertEqual(
            result["segments"],
            [
                {"type": "text", "text": "看图 "},
                {"type": "mention", "text": "@张三", "name": "张三", "openId": "ou_1"},
                {"type": "image", "imageKey": "img_a"},
            ],
        )

    def test_no_mentions_no_images_returns_as_is(self):
        """无提及无图片应原样返回，不影响纯文本评论。"""
        attachments = {"comment_attachments": [{"fileToken": "t1"}]}
        result = TicketCommentSegmentService.normalize_comment_attachments(attachments=attachments, content="纯文本")
        self.assertEqual(result, attachments)

    def test_mentions_absent_in_content_dropped(self):
        """全部 mentions 都不在正文中时应原样返回（不生成空 segments）。"""
        attachments = {"mentions": [{"name": "李四", "openId": "ou_2"}]}
        result = TicketCommentSegmentService.normalize_comment_attachments(attachments=attachments, content="纯文本")
        self.assertEqual(result, attachments)


class OutboundSegmentsPriorityTests(unittest.TestCase):
    """出站同步：有 segments 时跳过模糊解析并用 openId 构建真实 @；post 行内穿插。"""

    def _run_outbound(self, attachments, content="处理完成 @张三", resolve_members=None):
        """在 mock 配置/锚点前提下执行出站同步，返回捕获。resolve_members 为模糊解析返回值。"""
        captured = {}
        ticket = SimpleNamespace(ticket_no="TK-1")
        send_mock = MagicMock(return_value={"messageId": "om_new"})
        resolve_members_mock = MagicMock(return_value=resolve_members if resolve_members is not None else [])

        def _fake_bitable(db, **kwargs):
            captured["bitableContent"] = kwargs.get("content")
            return {"skipped": False, "recordId": "rec1"}

        with patch.object(
            TicketSyncConfigService,
            "load_sync_config_sync",
            return_value={
                "messageSync": {
                    "enabled": True,
                    "syncTicketCommentToBitable": True,
                    "syncTicketCommentToFeishuThread": True,
                }
            },
        ), patch.object(
            TicketMessageSyncService, "_resolve_feishu_reply_anchor_with_chat", return_value=("om_root", "oc_1")
        ), patch.object(
            TicketSyncNotifyService, "resolve_feishu_auth", return_value=("cli_x", "secret")
        ), patch.object(
            TicketMessageSyncService, "_resolve_comment_members", new=resolve_members_mock
        ), patch.object(
            TicketSyncNotifyService, "send_feishu_thread_reply", new=send_mock
        ), patch.object(
            TicketMessageSyncService, "append_comment_to_bitable_step_reason", side_effect=_fake_bitable
        ):
            summary = TicketMessageSyncService.sync_local_comment_outbound(
                None,
                ticket=ticket,
                content=content,
                user_name="测试用户",
                created_at=None,
                attachments=attachments,
                is_internal=False,
                operator_email="",
            )
        if send_mock.called:
            captured["send_kwargs"] = send_mock.call_args.kwargs
        captured["resolve_members_called"] = resolve_members_mock.called
        captured["summary"] = summary
        return captured

    def test_segments_skip_fuzzy_resolution(self):
        """有 segments 时不得调用模糊解析，文本直接按选定 openId 构建 at 标签。"""
        segments = [
            {"type": "text", "text": "处理完成 "},
            {"type": "mention", "text": "@张三", "name": "张三", "openId": "ou_1"},
        ]
        captured = self._run_outbound(attachments={"segments": segments})
        self.assertFalse(captured["resolve_members_called"])
        self.assertEqual(
            captured["send_kwargs"]["content"],
            '测试用户：处理完成 <at user_id="ou_1"></at>',
        )
        self.assertIsNone(captured["send_kwargs"]["post_rows"])
        self.assertEqual(captured["summary"]["feishuThreadSync"]["mentionResolved"], 1)

    def test_segments_post_rows_interleaved(self):
        """带图+segments 时 post 行应按原文顺序：文本/at 同行、图片独立成行。"""
        segments = [
            {"type": "text", "text": "看截图 "},
            {"type": "mention", "text": "@张三", "name": "张三", "openId": "ou_1"},
            {"type": "image", "imageKey": "img_a"},
        ]
        captured = self._run_outbound(attachments={"segments": segments, "comment_images": [{"image_key": "img_a"}]})
        post_rows = captured["send_kwargs"]["post_rows"]
        self.assertEqual(
            post_rows,
            [
                [{"tag": "text", "text": "测试用户：看截图 "}, {"tag": "at", "user_id": "ou_1"}],
                [{"tag": "img", "image_key": "img_a"}],
            ],
        )

    def test_no_segments_keeps_fuzzy_path(self):
        """无 segments（旧数据/纯手打 @）应保持既有模糊解析路径（回归保护）。"""
        captured = self._run_outbound(
            attachments=None,
            content="处理完成 @张三",
            resolve_members=[{"openId": "ou_1", "name": "张三"}],
        )
        self.assertTrue(captured["resolve_members_called"])
        self.assertEqual(captured["send_kwargs"]["content"], "测试用户：处理完成 <at user_id=\"ou_1\">张三</at>")


class BuildPostRowsFromSegmentsTests(unittest.TestCase):
    """post 元素行构建：换行拆行、图片独立成行、mention 无 openId 回退文本。"""

    def test_newline_splits_rows(self):
        """text 片段内换行应拆分为多行。"""
        rows = TicketMessageSyncService._build_post_rows_from_segments(
            "用户：",
            [{"type": "text", "text": "第一行\n第二行"}],
        )
        self.assertEqual(
            rows,
            [[{"tag": "text", "text": "用户：第一行"}], [{"tag": "text", "text": "第二行"}]],
        )

    def test_image_own_row_and_mention_fallback(self):
        """image 片段独立成行；mention 无 openId 时回退文本（相邻文本合并为单元素）。"""
        rows = TicketMessageSyncService._build_post_rows_from_segments(
            "用户：",
            [
                {"type": "mention", "text": "@张三", "name": "张三", "openId": ""},
                {"type": "text", "text": "看图"},
                {"type": "image", "imageKey": "img_a"},
                {"type": "text", "text": "完了"},
            ],
        )
        self.assertEqual(
            rows,
            [
                [{"tag": "text", "text": "用户：@张三看图"}],
                [{"tag": "img", "image_key": "img_a"}],
                [{"tag": "text", "text": "完了"}],
            ],
        )


class InboundMentionKeysSegmentsTests(unittest.TestCase):
    """入站切分：按飞书原始占位符位置精确切分（同名成员各归其位）。"""

    def test_same_name_distinct_openids(self):
        """两个同名成员分别被 @ 时 openId 应按占位符各归其位。"""
        raw_text = "前 @_user_1 中 @_user_2 后"
        mentions = [
            {"key": "@_user_1", "name": "张三", "openId": "ou_a"},
            {"key": "@_user_2", "name": "张三", "openId": "ou_b"},
        ]
        segments = TicketMessageSyncService._build_text_segments_from_mention_keys(raw_text, mentions)
        mention_segments = [seg for seg in segments if seg["type"] == "mention"]
        self.assertEqual([seg["openId"] for seg in mention_segments], ["ou_a", "ou_b"])
        self.assertEqual(segments[0], {"type": "text", "text": "前 "})
        self.assertEqual(segments[-1], {"type": "text", "text": " 后"})

    def test_no_keys_returns_empty(self):
        """无占位符（post 形态等）应返回空列表由调用方回退。"""
        self.assertEqual(
            TicketMessageSyncService._build_text_segments_from_mention_keys("纯文本", []),
            [],
        )
        self.assertEqual(
            TicketMessageSyncService._build_text_segments_from_mention_keys(
                "含 @张三 文本",
                [{"key": "", "name": "张三", "openId": "ou_1"}],
            ),
            [],
        )

    def test_post_body_without_placeholder_returns_empty(self):
        """mentions 带 key 但正文无占位符（post 富文本形态）应返回空列表走按姓名回退。

        2026-10-26 生产实锤：post 消息 mentions 带 @_user_N key 但正文渲染的是 @姓名，
        修复前本方法返回"整段 text"非空列表，调用方误判切分成功跳过按姓名回退，
        post 消息 @ 人全部丢失片段着色。
        """
        segments = TicketMessageSyncService._build_text_segments_from_mention_keys(
            "@张三@李四 看下这个问题",
            [
                {"key": "@_user_1", "name": "张三", "openId": "ou_1"},
                {"key": "@_user_2", "name": "李四", "openId": "ou_2"},
            ],
        )
        self.assertEqual(segments, [])

    def test_bundle_post_falls_back_to_name_matching(self):
        """端到端：post 无占位符时 bundle 应回退按姓名切分出 mention 片段。"""
        message = {
            "message_type": "post",
            "content": '{"content":[[{"tag":"at","user_name":"张三"},{"tag":"text","text":" 看下这个"}]]}',
            "mentions": [{"key": "@_user_1", "name": "张三", "id": {"open_id": "ou_1"}}],
        }
        bundle = TicketMessageSyncService._extract_message_text_bundle(message)
        self.assertEqual(bundle["text"], "@张三 看下这个")
        types = [seg["type"] for seg in bundle["segments"]]
        self.assertIn("mention", types)
        mention_seg = next(seg for seg in bundle["segments"] if seg["type"] == "mention")
        self.assertEqual(mention_seg["openId"], "ou_1")

    def test_bundle_text_still_uses_placeholder_split(self):
        """端到端：text 占位符消息仍走占位符精确切分（修复不回归既有路径）。"""
        message = {
            "message_type": "text",
            "content": '{"text":"@_user_1 看下这个"}',
            "mentions": [{"key": "@_user_1", "name": "张三", "id": {"open_id": "ou_1"}}],
        }
        bundle = TicketMessageSyncService._extract_message_text_bundle(message)
        types = [seg["type"] for seg in bundle["segments"]]
        self.assertEqual(types[0], "mention")
        self.assertEqual(bundle["segments"][0]["openId"], "ou_1")


if __name__ == "__main__":
    unittest.main()
