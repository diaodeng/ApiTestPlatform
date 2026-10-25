"""工单评论图片能力单测：post 文本元素拆分、发布归一化、图片校验、飞书上传/直连下载与出站图文回帖分支。"""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from modules.ticket.service.attachment.ticket_comment_media_url_service import TicketCommentMediaUrlService
from modules.ticket.service.collaboration.ticket_comment_image_service import TicketCommentImageService
from modules.ticket.service.collaboration.ticket_message_sync_service import TicketMessageSyncService
from modules.ticket.service.sync.ticket_feishu_group_member_service import TicketFeishuGroupMemberService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService


class BuildPostTextElementsTests(unittest.TestCase):
    """post 富文本元素拆分：文本消息 at 标签字符串 → post text/at 元素。"""

    def test_plain_text_single_element(self):
        """无 at 标签的文本应拆为单个 text 元素。"""
        elements = TicketFeishuGroupMemberService.build_post_text_elements("纯文本内容")
        self.assertEqual(elements, [{"tag": "text", "text": "纯文本内容"}])

    def test_at_tag_split(self):
        """at 标签应拆为独立的 at 元素，前后文本保留。"""
        text = '前缀 <at user_id="ou_1">张三</at> 后缀'
        elements = TicketFeishuGroupMemberService.build_post_text_elements(text)
        self.assertEqual(
            elements,
            [
                {"tag": "text", "text": "前缀 "},
                {"tag": "at", "user_id": "ou_1"},
                {"tag": "text", "text": " 后缀"},
            ],
        )

    def test_adjacent_at_tags_no_empty_text(self):
        """相邻 at 标签之间不应产生空文本元素。"""
        text = '<at user_id="ou_1">张三</at><at user_id="ou_2">李四</at>'
        elements = TicketFeishuGroupMemberService.build_post_text_elements(text)
        self.assertEqual(
            elements,
            [{"tag": "at", "user_id": "ou_1"}, {"tag": "at", "user_id": "ou_2"}],
        )

    def test_unresolved_placeholder_stays_text(self):
        """未替换的 @占位（无 at 标签）保持原样为 text 元素。"""
        elements = TicketFeishuGroupMemberService.build_post_text_elements("请 @王五 关注")
        self.assertEqual(elements, [{"tag": "text", "text": "请 @王五 关注"}])

    def test_empty_text_returns_empty_list(self):
        """空文本应返回空列表，便于纯图评论构建 img-only 行。"""
        self.assertEqual(TicketFeishuGroupMemberService.build_post_text_elements(""), [])


class NormalizeCommentAttachmentsTests(unittest.TestCase):
    """发布链路归一化：内部评论拦截、image_key 校验、media_content 派生。"""

    def test_no_images_returns_as_is(self):
        """无图片的 attachments 原样返回，不影响既有纯文本评论。"""
        attachments = {"comment_attachments": [{"fileToken": "t1"}]}
        result = TicketCommentImageService.normalize_comment_attachments(attachments=attachments, is_internal=False)
        self.assertEqual(result, attachments)

    def test_non_dict_attachments_returned_as_is(self):
        """非 dict 形态（list/None）原样返回。"""
        self.assertIsNone(
            TicketCommentImageService.normalize_comment_attachments(attachments=None, is_internal=False)
        )
        self.assertEqual(
            TicketCommentImageService.normalize_comment_attachments(attachments=[{"a": 1}], is_internal=False),
            [{"a": 1}],
        )

    def test_images_normalized_and_media_content_derived(self):
        """有图时应去重保序保留 comment_images，并派生 post_media 形态的 media_content。"""
        attachments = {
            "comment_images": [{"image_key": "img_a"}, {"imageKey": "img_b"}, {"image_key": "img_a"}],
        }
        result = TicketCommentImageService.normalize_comment_attachments(attachments=attachments, is_internal=False)
        self.assertEqual(result["comment_images"], [{"image_key": "img_a"}, {"image_key": "img_b"}])
        media_content = json.loads(result["media_content"])
        self.assertEqual(
            media_content,
            {"post_media": [{"image_key": "img_a"}, {"image_key": "img_b"}]},
        )

    def test_internal_with_images_rejected(self):
        """内部评论携带图片必须直接拒绝。"""
        with self.assertRaises(ValueError):
            TicketCommentImageService.normalize_comment_attachments(
                attachments={"comment_images": [{"image_key": "img_a"}]}, is_internal=True
            )

    def test_missing_image_key_rejected(self):
        """image_key 为空必须拒绝，提示重新上传。"""
        with self.assertRaises(ValueError):
            TicketCommentImageService.normalize_comment_attachments(
                attachments={"comment_images": [{"image_key": " "}]}, is_internal=False
            )

    def test_too_many_images_rejected(self):
        """超过单条评论图片上限必须拒绝。"""
        images = [{"image_key": f"img_{i}"} for i in range(10)]
        with self.assertRaises(ValueError):
            TicketCommentImageService.normalize_comment_attachments(
                attachments={"comment_images": images}, is_internal=False
            )


class ValidateCommentImageTests(unittest.TestCase):
    """评论图片类型与大小校验。"""

    def test_valid_png(self):
        """合法 PNG 应返回 png 扩展名。"""
        extension = TicketCommentImageService.validate_comment_image(
            image_bytes=b"\x89PNG\r\n\x1a\n", filename="a.png", content_type="image/png"
        )
        self.assertEqual(extension, "png")

    def test_oversize_rejected(self):
        """超过 10MB 的图片必须拒绝。"""
        with self.assertRaises(ValueError):
            TicketCommentImageService.validate_comment_image(
                image_bytes=b"x" * (TicketCommentImageService.MAX_IMAGE_BYTES + 1),
                filename="a.png",
                content_type="image/png",
            )

    def test_unsupported_type_rejected(self):
        """非图片 MIME 且无图片扩展名必须拒绝。"""
        with self.assertRaises(ValueError):
            TicketCommentImageService.validate_comment_image(
                image_bytes=b"data", filename="a.txt", content_type="text/plain"
            )

    def test_mime_missing_fallback_by_extension(self):
        """截图粘贴常无可靠 MIME，应按扩展名兜底识别（jpeg 归一为 jpg）。"""
        extension = TicketCommentImageService.validate_comment_image(
            image_bytes=b"data", filename="screenshot.jpeg", content_type=""
        )
        self.assertEqual(extension, "jpg")

    def test_empty_bytes_rejected(self):
        """空内容必须拒绝。"""
        with self.assertRaises(ValueError):
            TicketCommentImageService.validate_comment_image(
                image_bytes=b"", filename="a.png", content_type="image/png"
            )


class _FakeUploadResponse:
    """httpx 响应桩：upload_feishu_image_async 单测用。"""

    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code
        self.text = json.dumps(payload, ensure_ascii=False)

    def json(self):
        return self._payload


class _FakeAsyncClient:
    """httpx.AsyncClient 桩：记录 post 调用参数并返回预设响应。"""

    def __init__(self, response):
        self._response = response
        self.calls = []

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return False

    async def post(self, **kwargs):
        self.calls.append(kwargs)
        return self._response


class UploadFeishuImageAsyncTests(unittest.IsolatedAsyncioTestCase):
    """飞书图片上传（im/v1/images）。"""

    async def test_upload_returns_image_key(self):
        """成功上传应返回 image_key，且表单携带 image_type=message 与图片文件。"""
        fake_client = _FakeAsyncClient(_FakeUploadResponse({"code": 0, "data": {"image_key": "img_v3_abc"}}))
        with patch.object(
            TicketSyncNotifyService, "_get_tenant_access_token_async", new=AsyncMock(return_value="token")
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.httpx.AsyncClient", return_value=fake_client
        ):
            image_key = await TicketSyncNotifyService.upload_feishu_image_async(
                app_id="cli_x", app_secret="secret", image_bytes=b"\x89PNG", filename="a.png", content_type="image/png"
            )
        self.assertEqual(image_key, "img_v3_abc")
        self.assertEqual(fake_client.calls[0]["data"], {"image_type": "message"})
        self.assertIn("files", fake_client.calls[0])

    async def test_upload_business_error_raises(self):
        """飞书返回非 0 code 应抛 RuntimeError。"""
        fake_client = _FakeAsyncClient(_FakeUploadResponse({"code": 230013, "msg": "无权限"}))
        with patch.object(
            TicketSyncNotifyService, "_get_tenant_access_token_async", new=AsyncMock(return_value="token")
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.httpx.AsyncClient", return_value=fake_client
        ):
            with self.assertRaises(RuntimeError):
                await TicketSyncNotifyService.upload_feishu_image_async(
                    app_id="cli_x", app_secret="secret", image_bytes=b"\x89PNG"
                )

    async def test_upload_missing_config_raises(self):
        """缺少应用凭证应直接抛错，不发起请求。"""
        with self.assertRaises(RuntimeError):
            await TicketSyncNotifyService.upload_feishu_image_async(
                app_id="", app_secret="", image_bytes=b"\x89PNG"
            )


class GetUploadedImageAsyncTests(unittest.IsolatedAsyncioTestCase):
    """应用自传图片直连下载（GET /im/v1/images/{image_key}）。"""

    def setUp(self):
        TicketCommentMediaUrlService._cache.clear()

    def tearDown(self):
        TicketCommentMediaUrlService._cache.clear()

    async def test_direct_download_with_cache(self):
        """首次下载外呼飞书并写入缓存，第二次同 key 直接命中缓存不再外呼。"""
        stream_mock = AsyncMock(return_value=(b"\x89PNG-data", "image/png"))
        with patch.object(
            TicketSyncNotifyService, "_get_tenant_access_token_async", new=AsyncMock(return_value="token")
        ), patch.object(
            TicketSyncNotifyService, "request_feishu_resource_stream_async", new=stream_mock
        ):
            content, content_type = await TicketCommentMediaUrlService.get_uploaded_image_async(
                app_id="cli_x", app_secret="secret", image_key="img_v3_k1"
            )
            self.assertEqual(content, b"\x89PNG-data")
            self.assertEqual(content_type, "image/png")
            content_again, _ = await TicketCommentMediaUrlService.get_uploaded_image_async(
                app_id="cli_x", app_secret="secret", image_key="img_v3_k1"
            )
            self.assertEqual(content_again, b"\x89PNG-data")
        self.assertEqual(stream_mock.await_count, 1)

    async def test_download_failure_returns_none(self):
        """下载失败应返回 (None, 错误说明) 供接口层转换为失败响应。"""
        stream_mock = AsyncMock(return_value=(None, "code=230002, msg=图片不存在"))
        with patch.object(
            TicketSyncNotifyService, "_get_tenant_access_token_async", new=AsyncMock(return_value="token")
        ), patch.object(
            TicketSyncNotifyService, "request_feishu_resource_stream_async", new=stream_mock
        ):
            content, reason = await TicketCommentMediaUrlService.get_uploaded_image_async(
                app_id="cli_x", app_secret="secret", image_key="img_v3_missing"
            )
        self.assertIsNone(content)
        self.assertIn("230002", reason)


class SendFeishuThreadReplyPostRowsTests(unittest.TestCase):
    """话题回帖 post_rows 分支：post 富文本与纯文本路径契约。"""

    def test_post_rows_sent_as_post_message(self):
        """传入 post_rows 应按 msg_type=post 发送，content 为序列化 post 结构。"""
        post_rows = [
            [{"tag": "text", "text": "用户：已处理"}],
            [{"tag": "img", "image_key": "img_a"}],
        ]
        captured = {}

        def _fake_request(**kwargs):
            captured.update(kwargs)
            return {"data": {"message_id": "om_new", "root_id": "om_root", "thread_id": "th1", "chat_id": "oc1"}}

        with patch.object(TicketSyncNotifyService, "_get_tenant_access_token", return_value="token"), patch.object(
            TicketSyncNotifyService, "_request_feishu_json", side_effect=_fake_request
        ):
            result = TicketSyncNotifyService.send_feishu_thread_reply(
                app_id="cli_x",
                app_secret="secret",
                message_id="om_root",
                content="用户：已处理",
                reply_in_thread=True,
                post_rows=post_rows,
            )
        self.assertEqual(result["messageId"], "om_new")
        self.assertEqual(captured["json_body"]["msg_type"], "post")
        payload = json.loads(captured["json_body"]["content"])
        self.assertEqual(payload["post"]["zh_cn"]["content"], post_rows)

    def test_text_path_unchanged_without_post_rows(self):
        """不传 post_rows 时必须保持原有纯文本回帖契约（回归保护）。"""
        captured = {}

        def _fake_request(**kwargs):
            captured.update(kwargs)
            return {"data": {"message_id": "om_new"}}

        with patch.object(TicketSyncNotifyService, "_get_tenant_access_token", return_value="token"), patch.object(
            TicketSyncNotifyService, "_request_feishu_json", side_effect=_fake_request
        ):
            TicketSyncNotifyService.send_feishu_thread_reply(
                app_id="cli_x",
                app_secret="secret",
                message_id="om_root",
                content="<at user_id=\"ou_1\">张三</at>：纯文本回帖",
                reply_in_thread=True,
            )
        self.assertEqual(captured["json_body"]["msg_type"], "text")
        self.assertEqual(
            json.loads(captured["json_body"]["content"]),
            {"text": "<at user_id=\"ou_1\">张三</at>：纯文本回帖"},
        )


class OutboundImageCommentTests(unittest.TestCase):
    """本地带图评论出站同步：post 图文回帖分支与纯文本回归。"""

    def _run_outbound(self, attachments, content="已处理 @张三", operator_email=""):
        """在 mock 配置/锚点/成员解析的前提下执行出站同步，返回发送调用捕获。"""
        captured = {}
        ticket = SimpleNamespace(ticket_no="TK-1")
        send_mock = MagicMock(return_value={"messageId": "om_new", "rootId": "om_root"})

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
            TicketMessageSyncService, "_resolve_comment_members", return_value=[{"openId": "ou_1", "name": "张三"}]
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
                operator_email=operator_email,
            )
        if send_mock.called:
            captured["send_kwargs"] = send_mock.call_args.kwargs
        captured["summary"] = summary
        return captured

    def test_outbound_with_images_builds_post_rows(self):
        """带图评论应走 post 分支：at 元素化正文 + 每图一行 img 元素 + bitable 占位。"""
        captured = self._run_outbound(
            attachments={"comment_images": [{"image_key": "img_a"}, {"image_key": "img_b"}]}
        )
        send_kwargs = captured["send_kwargs"]
        self.assertEqual(send_kwargs["message_id"], "om_root")
        post_rows = send_kwargs["post_rows"]
        # 第一行 = 前缀 + 正文，@张三 被成员解析替换为 at 元素
        self.assertEqual(
            post_rows[0],
            [{"tag": "text", "text": "测试用户：已处理 "}, {"tag": "at", "user_id": "ou_1"}],
        )
        # 每图独立一行 img 元素
        self.assertEqual(post_rows[1], [{"tag": "img", "image_key": "img_a"}])
        self.assertEqual(post_rows[2], [{"tag": "img", "image_key": "img_b"}])
        self.assertEqual(captured["summary"]["feishuThreadSync"]["postImageCount"], 2)
        # bitable 文本追加多图占位
        self.assertTrue(captured["bitableContent"].endswith("[图片]x2"))

    def test_outbound_text_only_unchanged(self):
        """纯文本评论必须保持原路径：不传 post_rows，文本按原格式回帖（回归保护）。"""
        captured = self._run_outbound(attachments=None, content="纯文本评论")
        send_kwargs = captured["send_kwargs"]
        self.assertIsNone(send_kwargs.get("post_rows"))
        self.assertEqual(send_kwargs["content"], "测试用户：纯文本评论")
        self.assertNotIn("postImageCount", captured["summary"]["feishuThreadSync"])
        self.assertFalse(captured["bitableContent"].endswith("[图片]"))

    def test_outbound_image_only_comment(self):
        """纯图评论（无正文）也应可出站：第一行仅前缀，后续 img 行。"""
        captured = self._run_outbound(
            attachments={"comment_images": [{"image_key": "img_a"}]}, content=""
        )
        post_rows = captured["send_kwargs"]["post_rows"]
        self.assertEqual(post_rows[0], [{"tag": "text", "text": "测试用户："}])
        self.assertEqual(post_rows[1], [{"tag": "img", "image_key": "img_a"}])
        self.assertEqual(captured["bitableContent"], "[图片]")

    def test_extract_image_keys_helper(self):
        """image_key 提取应兼容 snake/camel 键名并去重保序，非法输入返回空列表。"""
        self.assertEqual(
            TicketMessageSyncService._extract_comment_image_keys(
                {"comment_images": [{"image_key": "img_a"}, {"imageKey": "img_b"}, {"image_key": "img_a"}]}
            ),
            ["img_a", "img_b"],
        )
        self.assertEqual(TicketMessageSyncService._extract_comment_image_keys(None), [])
        self.assertEqual(TicketMessageSyncService._extract_comment_image_keys({"comment_images": "bad"}), [])

    def test_bitable_placeholder_builder(self):
        """bitable 占位规则：单图 [图片]，多图 [图片]xN，无图原样返回。"""
        self.assertEqual(TicketMessageSyncService._build_bitable_comment_text("处理完成", []), "处理完成")
        self.assertEqual(
            TicketMessageSyncService._build_bitable_comment_text("处理完成", ["img_a"]),
            "处理完成\n[图片]",
        )
        self.assertEqual(
            TicketMessageSyncService._build_bitable_comment_text("处理完成", ["img_a", "img_b"]),
            "处理完成\n[图片]x2",
        )
        self.assertEqual(TicketMessageSyncService._build_bitable_comment_text("", ["img_a"]), "[图片]")


if __name__ == "__main__":
    unittest.main()
