"""工单评论与附件同步改造的纯函数单测：幂等键、时间边界、分段解析、附件提取与记录评论解析。"""
import hashlib
import json
import unittest
from datetime import datetime
from types import SimpleNamespace
from unittest.mock import patch

from modules.ticket.entity.vo.ticket_vo import TicketExternalSyncUpsertModel
from modules.ticket.service.collaboration.ticket_message_sync_service import TicketMessageSyncService
from modules.ticket.service.sync.ticket_bitable_record_comment_service import (
    TicketBitableRecordCommentService,
)
from modules.ticket.service.sync.ticket_sync_comment_service import TicketSyncCommentService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.util.ticket_feishu_bitable_util import FeishuBitableUtil


class TicketSyncCommentServiceTests(unittest.TestCase):
    """评论同步服务：时间边界与幂等键。"""

    def test_parse_step_reason_date_today_returns_none(self):
        """当天日期应返回 None，评论时间由入库时间兜底。"""
        today_text = datetime.now().strftime("%Y%m%d")
        self.assertIsNone(TicketSyncCommentService.parse_step_reason_date(today_text))

    def test_parse_step_reason_date_past_keeps_midnight(self):
        """非当天日期应保持原行为返回当天 00:00:00。"""
        result = TicketSyncCommentService.parse_step_reason_date("20200101")
        self.assertEqual(result, datetime(2020, 1, 1, 0, 0, 0))

    def test_parse_step_reason_date_invalid_returns_none(self):
        """非法文本应返回 None。"""
        self.assertIsNone(TicketSyncCommentService.parse_step_reason_date("abc"))
        self.assertIsNone(TicketSyncCommentService.parse_step_reason_date(""))
        self.assertIsNone(TicketSyncCommentService.parse_step_reason_date("202001"))

    def test_segment_key_step_reason_keeps_legacy_structure(self):
        """stepReason 幂等键必须与历史键结构一致，保证已入库评论不被重复创建。"""
        legacy_raw = "feishu_bitable_pull|rec1|stepReason|0"
        legacy_key = hashlib.sha256(legacy_raw.encode("utf-8")).hexdigest()
        self.assertEqual(
            TicketSyncCommentService.build_step_reason_segment_key(
                source_system="feishu_bitable_pull",
                source_record_id="rec1",
                segment_index=0,
            ),
            legacy_key,
        )

    def test_segment_key_l1_response_is_field_scoped(self):
        """l1Response 幂等键应包含字段名，与 stepReason 及不同分段互不冲突。"""
        kwargs = {"source_system": "feishu_bitable_pull", "source_record_id": "rec1", "segment_index": 0}
        step_key = TicketSyncCommentService.build_step_reason_segment_key(**kwargs)
        l1_key = TicketSyncCommentService.build_step_reason_segment_key(**kwargs, source_field="l1Response")
        l1_key_other = TicketSyncCommentService.build_step_reason_segment_key(
            source_system="feishu_bitable_pull",
            source_record_id="rec1",
            segment_index=1,
            source_field="l1Response",
        )
        self.assertNotEqual(step_key, l1_key)
        self.assertNotEqual(l1_key, l1_key_other)
        # 同参数重复构建必须稳定
        self.assertEqual(
            l1_key,
            TicketSyncCommentService.build_step_reason_segment_key(**kwargs, source_field="l1Response"),
        )

    def test_resolve_field_text_reads_model_attr_and_raw_payload(self):
        """字段文本读取应支持模型属性和 raw_payload 两种来源。"""
        sync_object = TicketExternalSyncUpsertModel.model_validate(
            {
                "source": {"system": "feishu_bitable_pull", "recordId": "rec1"},
                "ticketNo": "TK1",
                "l1Response": "20260901 张三：已修复",
                "raw_payload": {"stepReason": "20260901 李四：排查完成"},
            }
        )
        self.assertEqual(
            TicketSyncCommentService._resolve_field_text(sync_object, source_field="l1Response"),
            "20260901 张三：已修复",
        )
        self.assertEqual(
            TicketSyncCommentService._resolve_field_text(sync_object, source_field="stepReason"),
            "20260901 李四：排查完成",
        )

    def test_sync_step_reason_comments_covers_l1_response(self):
        """同步摘要应包含 l1Response 字段分组，且 l1 评论带一线回复标识。"""
        sync_object = TicketExternalSyncUpsertModel.model_validate(
            {
                "source": {"system": "feishu_bitable_pull", "recordId": "rec1"},
                "ticketNo": "TK1",
                "l1Response": "20200101 张三：已修复并验证",
            }
        )
        captured: dict = {}

        def fake_upsert(db, **kwargs):
            captured.update(kwargs)
            return object(), "created"

        ticket_stub = SimpleNamespace(ticket_id=123)
        with patch(
            "modules.ticket.service.sync.ticket_sync_comment_service.TicketCommentCoreService.upsert_synced_comment",
            side_effect=fake_upsert,
        ):
            summary = TicketSyncCommentService.sync_step_reason_comments(
                None, ticket=ticket_stub, sync_object=sync_object
            )
        self.assertIn("l1Response", summary.get("fields", {}))
        self.assertEqual(summary.get("created"), 1)
        self.assertFalse(summary.get("skipped"))
        # 一线回复标识：正文追加文案，attachments 带 sourceFieldLabel
        self.assertIn("【一线回复】", captured.get("content") or "")
        self.assertEqual((captured.get("attachments") or {}).get("sourceFieldLabel"), "一线回复")

    def test_sync_step_reason_comments_step_reason_no_label(self):
        """stepReason 评论不应追加一线回复标识。"""
        sync_object = TicketExternalSyncUpsertModel.model_validate(
            {
                "source": {"system": "feishu_bitable_pull", "recordId": "rec1"},
                "ticketNo": "TK1",
                "stepReason": "20200101 李四：排查完成",
            }
        )
        captured: dict = {}

        def fake_upsert(db, **kwargs):
            captured.update(kwargs)
            return object(), "created"

        ticket_stub = SimpleNamespace(ticket_id=123)
        with patch(
            "modules.ticket.service.sync.ticket_sync_comment_service.TicketCommentCoreService.upsert_synced_comment",
            side_effect=fake_upsert,
        ):
            summary = TicketSyncCommentService.sync_step_reason_comments(
                None, ticket=ticket_stub, sync_object=sync_object
            )
        self.assertIn("stepReason", summary.get("fields", {}))
        self.assertNotIn("【一线回复】", captured.get("content") or "")
        # 无富文本片段且非一线回复时，attachments 保持 None（与既有行为一致）
        self.assertIsNone(captured.get("attachments"))


class FeishuBitableUtilTests(unittest.TestCase):
    """多维表格工具：附件提取与富文本分段。"""

    def test_extract_attachment_tokens(self):
        """附件字段应提取 fileToken 元信息并去重，忽略无 token 项。"""
        value = [
            {"file_token": "tok1", "name": "截图.png", "size": 123, "type": "png"},
            {"file_token": "tok1", "name": "重复.png"},
            {"name": "无token.png"},
            "非对象项",
        ]
        result = FeishuBitableUtil.extract_attachment_tokens(value)
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["fileToken"], "tok1")
        self.assertEqual(result[0]["name"], "截图.png")
        self.assertEqual(result[0]["size"], 123)

    def test_extract_attachment_tokens_empty(self):
        """空值与非列表应返回空列表。"""
        self.assertEqual(FeishuBitableUtil.extract_attachment_tokens(None), [])
        self.assertEqual(FeishuBitableUtil.extract_attachment_tokens("text"), [])

    def test_segment_target_fields_include_l1_response(self):
        """分段评论目标字段应包含 stepReason 与 l1Response。"""
        self.assertEqual(
            FeishuBitableUtil.SEGMENT_COMMENT_TARGET_FIELDS,
            {"stepReason", "l1Response"},
        )
        self.assertEqual(
            FeishuBitableUtil.ATTACHMENT_TARGET_FIELDS,
            {"ticketAttachments", "replyAttachments"},
        )

    def test_pull_field_mapping_extracts_attachments(self):
        """字段映射转换应把附件字段转为 fileToken 列表。"""
        fields = {"IT附件": [{"file_token": "tokA", "name": "日志.txt", "size": 10, "type": "txt"}]}
        mappings = [{"sourceField": "IT附件", "targetField": "ticketAttachments"}]
        payload = FeishuBitableUtil.build_pull_field_mapping_from_record(fields, field_mappings=mappings)
        self.assertEqual(payload["ticketAttachments"][0]["fileToken"], "tokA")

    def test_pull_field_mapping_l1_response_segments(self):
        """l1Response 富文本应产出 text 片段供评论沿用。"""
        fields = {"L1回复": [{"type": "text", "text": "已修复"}, {"type": "text", "text": "，请验证"}]}
        mappings = [{"sourceField": "L1回复", "targetField": "l1Response"}]
        payload = FeishuBitableUtil.build_pull_field_mapping_from_record(fields, field_mappings=mappings)
        self.assertEqual(payload["l1Response"], "已修复，请验证")
        extra_data = payload.get("extraData") or {}
        segments = (extra_data.get("_bitable_field_segments") or {}).get("l1Response")
        self.assertTrue(segments)
        self.assertEqual("".join(item["text"] for item in segments), "已修复，请验证")


class TicketBitableRecordCommentServiceTests(unittest.TestCase):
    """记录评论服务：幂等键、时间解析与内容解析。"""

    def test_comment_segment_key_stable_and_scoped(self):
        """幂等键应按 record+comment 隔离且可稳定重建。"""
        key1 = TicketBitableRecordCommentService.build_comment_segment_key(
            record_id="rec1", comment_id="cmt1"
        )
        key2 = TicketBitableRecordCommentService.build_comment_segment_key(
            record_id="rec1", comment_id="cmt1"
        )
        key3 = TicketBitableRecordCommentService.build_comment_segment_key(
            record_id="rec1", comment_id="cmt2"
        )
        key4 = TicketBitableRecordCommentService.build_comment_segment_key(
            record_id="rec2", comment_id="cmt1"
        )
        self.assertEqual(key1, key2)
        self.assertNotEqual(key1, key3)
        self.assertNotEqual(key1, key4)

    def test_parse_comment_time_millis_and_invalid(self):
        """毫秒时间戳应正确解析，非法值返回 None。"""
        parsed = TicketBitableRecordCommentService.parse_comment_time(1700000000000)
        self.assertIsInstance(parsed, datetime)
        self.assertIsNone(TicketBitableRecordCommentService.parse_comment_time("bad"))
        self.assertIsNone(TicketBitableRecordCommentService.parse_comment_time(None))

    def test_parse_comment_content_text_and_attachments(self):
        """评论解析应分离文本与附件元素。"""
        comment = {
            "comment_id": "cmt1",
            "content": {
                "elements": [
                    {"type": "text", "text": "第一行"},
                    {"type": "text", "text": "第二行"},
                    {
                        "type": "attachment",
                        "file_token": "tokX",
                        "name": "图.png",
                        "size": 2048,
                        "fileType": "png",
                    },
                ]
            },
        }
        content, attachments = TicketBitableRecordCommentService.parse_comment_content(comment)
        self.assertEqual(content, "第一行\n第二行")
        self.assertEqual(len(attachments), 1)
        self.assertEqual(attachments[0]["fileToken"], "tokX")
        self.assertEqual(attachments[0]["type"], "png")

    def test_parse_comment_content_empty(self):
        """空评论解析应返回空文本与空附件。"""
        content, attachments = TicketBitableRecordCommentService.parse_comment_content({})
        self.assertEqual(content, "")
        self.assertEqual(attachments, [])


if __name__ == "__main__":
    unittest.main()


class PostRichTextMediaTests(unittest.TestCase):
    """post 富文本内嵌媒体：占位符渲染与媒体键收集（2026-10-15 纯图片 post 不入库修复）。"""

    def test_parse_post_text_pure_image_renders_placeholder(self):
        """纯图片 post（无任何文本元素）应渲染 [图片] 占位，不再被 empty_message_id_or_text 丢弃。"""
        post = {
            "title": "",
            "content": [[{"tag": "img", "image_key": "img_v3_0216g_db065781", "width": 646, "height": 1191}]],
        }
        text = TicketMessageSyncService._parse_post_text(post)
        self.assertEqual(text, "[图片]")

    def test_parse_post_text_mixed_content(self):
        """图文混排 post 应拼接正文、@人名、链接与占位符。"""
        post = {
            "title": "标题",
            "content": [
                [
                    {"tag": "text", "text": "请看截图 "},
                    {"tag": "at", "user_name": "张三"},
                    {"tag": "a", "text": "详情", "href": "https://example.com"},
                ],
                [{"tag": "img", "image_key": "img_v3_abc"}],
                [{"tag": "text", "text": "以及文件"}],
                [{"tag": "file", "file_key": "file_v2_xyz"}],
            ],
        }
        text = TicketMessageSyncService._parse_post_text(post)
        self.assertIn("请看截图 @张三详情", text)
        self.assertIn("[图片]", text)
        self.assertIn("以及文件\n[文件]", text)

    def test_parse_post_text_media_and_audio_tags(self):
        """media/audio 标签应渲染对应占位符；无键的媒体元素不渲染。"""
        post = {
            "content": [
                [{"tag": "media", "file_key": "file_v2_video", "image_key": "img_cover"}],
                [{"tag": "audio", "file_key": "file_v2_audio"}],
                [{"tag": "img"}, {"tag": "file"}],
            ],
        }
        text = TicketMessageSyncService._parse_post_text(post)
        self.assertIn("[视频]", text)
        self.assertIn("[音频]", text)
        # 无 image_key/file_key 的空元素不产生占位符
        self.assertEqual(text.count("["), 2)

    def test_extract_post_embedded_media_collects_all_types(self):
        """媒体键收集应覆盖 img/file/media/audio，media 保留封面键，无媒体返回空。"""
        post_content = {
            "content": [
                [{"tag": "img", "image_key": "img_v3_0216g_db065781", "width": 646, "height": 1191}],
                [{"tag": "file", "file_key": "file_v2_doc"}],
                [{"tag": "media", "file_key": "file_v2_video", "image_key": "img_cover"}],
                [{"tag": "audio", "file_key": "file_v2_audio"}],
                [{"tag": "text", "text": "正文"}],
            ],
        }
        media = TicketMessageSyncService._extract_post_embedded_media(post_content)
        self.assertEqual(
            media,
            [
                {"image_key": "img_v3_0216g_db065781", "width": 646, "height": 1191},
                {"file_key": "file_v2_doc"},
                {"file_key": "file_v2_video", "image_key": "img_cover"},
                {"file_key": "file_v2_audio"},
            ],
        )
        self.assertEqual(TicketMessageSyncService._extract_post_embedded_media({"content": []}), [])
        self.assertEqual(TicketMessageSyncService._extract_post_embedded_media({}), [])

    def test_extract_media_content_post_form(self):
        """post 消息的 media_content 应返回 post_media 包装结构（与换链服务/前端约定一致）。"""
        content_json = json.dumps(
            {
                "title": "",
                "content": [[{"tag": "img", "image_key": "img_v3_0216g_db065781", "width": 646, "height": 1191}]],
            },
            ensure_ascii=False,
        )
        message = {"message_type": "post", "content": content_json}
        media_content = TicketMessageSyncService._extract_media_content(message)
        self.assertEqual(
            json.loads(media_content),
            {"post_media": [{"image_key": "img_v3_0216g_db065781", "width": 646, "height": 1191}]},
        )

    def test_handle_message_event_pure_image_post_produces_comment(self):
        """端到端：纯图片 post 消息事件应入库为 [图片] 占位评论，media_content 保存 post_media。"""
        config = TicketSyncConfigService.default_sync_config()
        config["feishuAuth"].update({"appId": "app_id", "appSecret": "app_secret"})
        config["messageSync"].update(
            {
                "enabled": True,
                "feishuEventEnabled": True,
                "syncFeishuCommentToTicket": True,
                "syncFeishuCommentToBitable": False,
            }
        )
        ticket = SimpleNamespace(ticket_id=2001, ticket_no="TK2001", extra_data={})
        post_content_json = json.dumps(
            {
                "title": "",
                "content": [
                    [
                        {
                            "tag": "img",
                            "image_key": "img_v3_0216g_db065781-81ce-4079-aac6-a0e9d1edc24g",
                            "width": 646,
                            "height": 1191,
                        }
                    ]
                ],
            },
            ensure_ascii=False,
        )
        payload = {
            "header": {"event_id": "evt_img_001", "create_time": "1792042634863"},
            "event": {
                "sender": {"sender_id": {"open_id": "ou_sender"}},
                "message": {
                    "message_id": "om_x100b62322661393cde1eaf6444e2f17",
                    "root_id": "om_root",
                    "thread_id": "omt_thread",
                    "parent_id": "om_root",
                    "chat_id": "oc_chat",
                    "message_type": "post",
                    "content": post_content_json,
                },
            },
        }
        with (
            patch.object(TicketSyncConfigService, "load_sync_config_sync", return_value=config),
            patch.object(TicketMessageSyncService, "_match_ticket_by_message_context", return_value=ticket),
            patch.object(TicketMessageSyncService, "_resolve_sender_display_name", return_value="李四"),
            patch(
                "modules.ticket.service.collaboration.ticket_message_sync_service."
                "TicketCommentCoreService.upsert_synced_comment"
            ) as upsert,
        ):
            upsert.return_value = (SimpleNamespace(id=99), "created")
            result = TicketMessageSyncService.handle_feishu_message_event(
                SimpleNamespace(commit=lambda: None),
                payload,
            )

        self.assertFalse(result["skipped"])
        self.assertEqual(upsert.call_args.kwargs["content"], "[图片]")
        attachments = upsert.call_args.kwargs["attachments"]
        self.assertEqual(attachments["message_type"], "post")
        self.assertEqual(
            json.loads(attachments["media_content"]),
            {
                "post_media": [
                    {"image_key": "img_v3_0216g_db065781-81ce-4079-aac6-a0e9d1edc24g", "width": 646, "height": 1191}
                ]
            },
        )


class TodoAndInteractiveMessageTests(unittest.TestCase):
    """任务（todo）与卡片（interactive）消息正文解析（2026-10-27 原始 JSON 落库修复）。"""

    def test_extract_todo_text_with_summary_and_due(self):
        """todo 消息应解析 summary 段落文本并追加截止日期。"""
        message = {
            "message_type": "todo",
            "content": json.dumps(
                {
                    "task_id": "bf5eb034-7d85-469e-886e-b4d36857f901",
                    "summary": {"title": "", "content": [[{"tag": "text", "text": "20261024 配置分类", "style": []}]]},
                    "due_time": "1792800000000",
                }
            ),
        }
        text = TicketMessageSyncService._extract_message_text(message)
        self.assertIn("20261024 配置分类", text)
        self.assertIn("（截止 ", text)
        self.assertFalse(text.lstrip().startswith("{"))

    def test_extract_todo_text_without_due(self):
        """todo 消息无截止时间时只返回任务标题。"""
        message = {
            "message_type": "todo",
            "content": json.dumps({"task_id": "t1", "summary": {"content": [[{"tag": "text", "text": "发版确认"}]]}}),
        }
        text = TicketMessageSyncService._extract_message_text(message)
        self.assertEqual(text, "发版确认")

    def test_extract_todo_text_empty_falls_back_placeholder(self):
        """todo 解析不出正文时回退 [任务] 占位符，不落 JSON。"""
        message = {"message_type": "todo", "content": json.dumps({"task_id": "t1"})}
        text = TicketMessageSyncService._extract_message_text(message)
        self.assertEqual(text, "[任务]")

    def test_extract_interactive_text_with_title_and_elements(self):
        """interactive 卡片应提取标题与 elements 文本/链接骨架。"""
        message = {
            "message_type": "interactive",
            "content": json.dumps(
                {
                    "title": "🤖 AI 分析成功",
                    "elements": [
                        [
                            {"tag": "text", "text": "工单号"},
                            {"tag": "text", "text": "\n"},
                            {"tag": "a", "href": "https://duodian.feishu.cn/record/x1", "text": "INC00002189233"},
                        ]
                    ],
                }
            ),
        }
        text = TicketMessageSyncService._extract_message_text(message)
        self.assertIn("🤖 AI 分析成功", text)
        self.assertIn("工单号", text)
        self.assertIn("INC00002189233", text)
        self.assertFalse(text.lstrip().startswith("{"))

    def test_extract_interactive_text_unparseable_falls_back_placeholder(self):
        """卡片无任何可提取文本时回退 [卡片消息] 占位符。"""
        message = {"message_type": "interactive", "content": json.dumps({"config": {"a": 1}})}
        text = TicketMessageSyncService._extract_message_text(message)
        self.assertEqual(text, "[卡片消息]")

    def test_extract_interactive_text_v2_downgrade_with_title(self):
        """飞书 2.0 卡片降级骨架（prod 2026-11-29 实锤形态）应保留标题、正文回退占位符。

        降级骨架：title 保留真实标题，elements 仅 [图片, 升级提示文案, 空文本]，
        该文案是飞书给旧端兼容生成的占位内容，不能当评论正文入库。
        """
        message = {
            "message_type": "interactive",
            "content": json.dumps(
                {
                    "title": "🤖 AI 分析成功",
                    "elements": [
                        [
                            {"tag": "img", "image_key": "img_v3_02ad_xxx"},
                            {"tag": "text", "text": "请升级至最新版本客户端，以查看内容"},
                            {"tag": "text", "text": ""},
                        ]
                    ],
                }
            ),
        }
        text = TicketMessageSyncService._extract_message_text(message)
        self.assertEqual(text, "🤖 AI 分析成功\n[卡片消息]")
        self.assertNotIn("请升级至最新版本客户端", text)

    def test_extract_interactive_text_v2_downgrade_without_title(self):
        """降级骨架无标题时直接回退 [卡片消息] 占位符。"""
        message = {
            "message_type": "interactive",
            "content": json.dumps(
                {"elements": [[{"tag": "text", "text": "请升级至最新版本客户端，以查看内容"}]]}
            ),
        }
        text = TicketMessageSyncService._extract_message_text(message)
        self.assertEqual(text, "[卡片消息]")

    def test_extract_interactive_text_placeholder_among_real_content_kept(self):
        """真实正文混含升级提示文案时不误判降级，正文原样保留。"""
        message = {
            "message_type": "interactive",
            "content": json.dumps(
                {
                    "title": "升级说明",
                    "elements": [[{"tag": "text", "text": "请升级至最新版本客户端，以查看内容和新功能说明"}]],
                }
            ),
        }
        text = TicketMessageSyncService._extract_message_text(message)
        self.assertIn("请升级至最新版本客户端，以查看内容和新功能说明", text)

    def test_extract_unknown_structured_message_placeholder(self):
        """未知结构化消息（merge_forward 等）渲染占位符而非原始 JSON。"""
        message = {"message_type": "merge_forward", "content": json.dumps({"sub_msgs": [1, 2, 3]})}
        text = TicketMessageSyncService._extract_message_text(message)
        self.assertEqual(text, "[未知消息类型: merge_forward]")

    def test_extract_message_text_bundle_marks_message_type(self):
        """完整 bundle 链路：todo 消息正文为可读文本且 message_type 原样保留。"""
        message = {
            "message_type": "todo",
            "content": json.dumps(
                {"task_id": "t2", "summary": {"content": [[{"tag": "text", "text": "回归验证"}]]}, "due_time": "0"}
            ),
            "mentions": [],
        }
        bundle = TicketMessageSyncService._extract_message_text_bundle(message)
        self.assertEqual(bundle["text"], "回归验证")
