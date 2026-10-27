"""工单评论文件能力单测：file_type 归一化、文件校验、发布归一化、飞书文件上传/直连下载与出站拆分回帖。"""
import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from modules.ticket.service.attachment.ticket_comment_media_url_service import TicketCommentMediaUrlService
from modules.ticket.service.collaboration.ticket_comment_file_service import TicketCommentFileService
from modules.ticket.service.collaboration.ticket_message_sync_service import TicketMessageSyncService
from modules.ticket.service.sync.ticket_sync_config_service import TicketSyncConfigService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService


class NormalizeFeishuFileTypeTests(unittest.TestCase):
    """file_type 归一化：扩展名映射白名单，其余统一 stream。"""

    def test_known_extensions_mapped(self):
        """pdf/doc/docx/xls/xlsx/ppt/pptx/mp4/opus 应映射到飞书白名单类型。"""
        cases = {
            "a.pdf": "pdf",
            "a.doc": "doc",
            "a.docx": "doc",
            "a.xls": "xls",
            "a.xlsx": "xls",
            "a.ppt": "ppt",
            "a.pptx": "ppt",
            "a.mp4": "mp4",
            "a.opus": "opus",
        }
        for filename, expected in cases.items():
            self.assertEqual(
                TicketSyncNotifyService.normalize_feishu_file_type(filename=filename, content_type=""),
                expected,
                filename,
            )

    def test_unknown_extensions_fallback_stream(self):
        """csv/txt/zip/json 与无扩展名文件统一回退 stream 通用类型。"""
        for filename in ("a.csv", "a.txt", "a.zip", "a.json", "a.md", "noext", ""):
            self.assertEqual(
                TicketSyncNotifyService.normalize_feishu_file_type(filename=filename, content_type=""),
                "stream",
                filename,
            )

    def test_case_insensitive(self):
        """扩展名大小写不敏感。"""
        self.assertEqual(
            TicketSyncNotifyService.normalize_feishu_file_type(filename="A.PDF", content_type=""), "pdf"
        )

    def test_invalid_file_type_rejected(self):
        """upload_feishu_file_async 对白名单外 file_type 必须在发请求前直接拒绝。"""
        token_mock = AsyncMock(return_value="token")
        with patch.object(TicketSyncNotifyService, "_get_tenant_access_token_async", new=token_mock):
            with self.assertRaises(RuntimeError):
                import asyncio

                async def _run():
                    return await TicketSyncNotifyService.upload_feishu_file_async(
                        app_id="cli_x", app_secret="s", file_bytes=b"x", filename="a.bin", file_type="exe"
                    )

                asyncio.run(_run())
        # 白名单拦截在取 token 之前不应发生（先 token 后校验类型亦可，但不应发起 HTTP 请求）：
        # 此处仅断言抛错路径，HTTP 层由 test_upload_returns_file_key 的桩保证


class ValidateCommentFileTests(unittest.TestCase):
    """评论文件名称与大小校验。"""

    def test_valid_file_returns_file_type(self):
        """合法文件应返回归一化 file_type。"""
        file_type = TicketCommentFileService.validate_comment_file(file_bytes=b"data", filename="报告.pdf")
        self.assertEqual(file_type, "pdf")

    def test_oversize_rejected(self):
        """超过 30MB 的文件必须拒绝。"""
        with self.assertRaises(ValueError):
            TicketCommentFileService.validate_comment_file(
                file_bytes=b"x" * (TicketCommentFileService.MAX_FILE_BYTES + 1), filename="big.zip"
            )

    def test_empty_name_rejected(self):
        """文件名为空必须拒绝。"""
        with self.assertRaises(ValueError):
            TicketCommentFileService.validate_comment_file(file_bytes=b"data", filename="")

    def test_hidden_name_rejected(self):
        """点开头（无有效名）文件必须拒绝。"""
        with self.assertRaises(ValueError):
            TicketCommentFileService.validate_comment_file(file_bytes=b"data", filename=".hidden")

    def test_empty_bytes_rejected(self):
        """空内容必须拒绝。"""
        with self.assertRaises(ValueError):
            TicketCommentFileService.validate_comment_file(file_bytes=b"", filename="a.csv")


class NormalizeCommentFileAttachmentsTests(unittest.TestCase):
    """发布链路文件归一化：内部评论拦截、file_key 校验、media_content 合并派生。"""

    def test_no_files_returns_as_is(self):
        """无文件的 attachments 原样返回。"""
        attachments = {"comment_images": [{"image_key": "img_a"}]}
        result = TicketCommentFileService.normalize_comment_attachments(attachments=attachments, is_internal=False)
        self.assertEqual(result, attachments)

    def test_files_normalized_and_media_content_merged(self):
        """有文件时应去重保序保留 comment_files，并追加派生 post_media（file_key 形态）。"""
        attachments = {
            "comment_files": [
                {"file_key": "f_a", "file_name": "数据.csv", "file_type": "stream"},
                {"fileKey": "f_b", "fileName": "报告.pdf", "fileType": "pdf"},
                {"file_key": "f_a"},
            ],
        }
        result = TicketCommentFileService.normalize_comment_attachments(attachments=attachments, is_internal=False)
        self.assertEqual(
            result["comment_files"],
            [
                {"file_key": "f_a", "file_name": "数据.csv", "file_type": "stream"},
                {"file_key": "f_b", "file_name": "报告.pdf", "file_type": "pdf"},
            ],
        )
        media_content = json.loads(result["media_content"])
        self.assertEqual(media_content, {"post_media": [{"file_key": "f_a"}, {"file_key": "f_b"}]})

    def test_files_merged_after_existing_images(self):
        """图片归一化已写入的 post_media（image_key 形态）应保留在前，文件项追加其后。"""
        media_content = json.dumps({"post_media": [{"image_key": "img_a"}]}, ensure_ascii=False)
        attachments = {
            "comment_files": [{"file_key": "f_a", "file_name": "a.zip", "file_type": "stream"}],
            "media_content": media_content,
        }
        result = TicketCommentFileService.normalize_comment_attachments(attachments=attachments, is_internal=False)
        media = json.loads(result["media_content"])
        self.assertEqual(media["post_media"], [{"image_key": "img_a"}, {"file_key": "f_a"}])

    def test_internal_with_files_rejected(self):
        """内部评论携带文件必须直接拒绝。"""
        with self.assertRaises(ValueError):
            TicketCommentFileService.normalize_comment_attachments(
                attachments={"comment_files": [{"file_key": "f_a"}]}, is_internal=True
            )

    def test_missing_file_key_rejected(self):
        """file_key 为空必须拒绝。"""
        with self.assertRaises(ValueError):
            TicketCommentFileService.normalize_comment_attachments(
                attachments={"comment_files": [{"file_key": " "}]}, is_internal=False
            )

    def test_too_many_files_rejected(self):
        """超过单条评论文件上限必须拒绝。"""
        files = [{"file_key": f"f_{i}", "file_name": f"a{i}.csv"} for i in range(10)]
        with self.assertRaises(ValueError):
            TicketCommentFileService.normalize_comment_attachments(
                attachments={"comment_files": files}, is_internal=False
            )

    def test_extract_comment_files_helper(self):
        """extract_comment_files 应兼容 snake/camel 键名并去重保序，非法输入返回空列表。"""
        self.assertEqual(
            TicketCommentFileService.extract_comment_files(
                {"comment_files": [{"file_key": "f_a", "file_name": "a.zip"}, {"fileKey": "f_b"}, {"file_key": "f_a"}]}
            ),
            [
                {"file_key": "f_a", "file_name": "a.zip", "file_type": "stream"},
                {"file_key": "f_b", "file_name": "", "file_type": "stream"},
            ],
        )
        self.assertEqual(TicketCommentFileService.extract_comment_files(None), [])
        self.assertEqual(TicketCommentFileService.extract_comment_files({"comment_files": "bad"}), [])


class _FakeUploadResponse:
    """httpx 响应桩：upload_feishu_file_async 单测用。"""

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


class UploadFeishuFileAsyncTests(unittest.IsolatedAsyncioTestCase):
    """飞书文件上传（im/v1/files）。"""

    async def test_upload_returns_file_key(self):
        """成功上传应返回 file_key，且表单携带 file_type/file_name 与文件二进制。"""
        fake_client = _FakeAsyncClient(_FakeUploadResponse({"code": 0, "data": {"file_key": "file_v3_abc"}}))
        with patch.object(
            TicketSyncNotifyService, "_get_tenant_access_token_async", new=AsyncMock(return_value="token")
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.httpx.AsyncClient", return_value=fake_client
        ):
            file_key = await TicketSyncNotifyService.upload_feishu_file_async(
                app_id="cli_x", app_secret="secret", file_bytes=b"csv-data", filename="数据.csv", file_type="stream"
            )
        self.assertEqual(file_key, "file_v3_abc")
        self.assertEqual(fake_client.calls[0]["data"], {"file_type": "stream", "file_name": "数据.csv"})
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
                await TicketSyncNotifyService.upload_feishu_file_async(
                    app_id="cli_x", app_secret="secret", file_bytes=b"data", filename="a.pdf", file_type="pdf"
                )

    async def test_upload_missing_config_raises(self):
        """缺少应用凭证应直接抛错，不发起请求。"""
        with self.assertRaises(RuntimeError):
            await TicketSyncNotifyService.upload_feishu_file_async(
                app_id="", app_secret="", file_bytes=b"data", filename="a.pdf"
            )

    async def test_upload_empty_bytes_raises(self):
        """空内容应直接抛错。"""
        with self.assertRaises(RuntimeError):
            await TicketSyncNotifyService.upload_feishu_file_async(
                app_id="cli_x", app_secret="secret", file_bytes=b"", filename="a.pdf"
            )

    async def test_upload_illegal_file_type_raises(self):
        """file_type 白名单外必须直接拒绝，不发起请求。"""
        with patch.object(
            TicketSyncNotifyService, "_get_tenant_access_token_async", new=AsyncMock(return_value="token")
        ):
            with self.assertRaises(RuntimeError):
                await TicketSyncNotifyService.upload_feishu_file_async(
                    app_id="cli_x", app_secret="secret", file_bytes=b"data", filename="a.exe", file_type="exe"
                )


class GetUploadedFileAsyncTests(unittest.IsolatedAsyncioTestCase):
    """应用自传文件直连下载（GET /im/v1/files/{file_key}）。"""

    def setUp(self):
        TicketCommentMediaUrlService._cache.clear()

    def tearDown(self):
        TicketCommentMediaUrlService._cache.clear()

    async def test_direct_download_with_cache(self):
        """首次下载外呼飞书并写入缓存，第二次同 key 直接命中缓存不再外呼。"""
        stream_mock = AsyncMock(return_value=(b"csv-bytes", "application/octet-stream"))
        with patch.object(
            TicketSyncNotifyService, "_get_tenant_access_token_async", new=AsyncMock(return_value="token")
        ), patch.object(
            TicketSyncNotifyService, "request_feishu_resource_stream_async", new=stream_mock
        ):
            content, content_type = await TicketCommentMediaUrlService.get_uploaded_file_async(
                app_id="cli_x", app_secret="secret", file_key="file_v3_k1"
            )
            self.assertEqual(content, b"csv-bytes")
            self.assertEqual(content_type, "application/octet-stream")
            content_again, _ = await TicketCommentMediaUrlService.get_uploaded_file_async(
                app_id="cli_x", app_secret="secret", file_key="file_v3_k1"
            )
            self.assertEqual(content_again, b"csv-bytes")
        self.assertEqual(stream_mock.await_count, 1)

    async def test_download_failure_returns_none(self):
        """下载失败应返回 (None, 错误说明) 供接口层转换为失败响应。"""
        stream_mock = AsyncMock(return_value=(None, "code=230002, msg=文件不存在"))
        with patch.object(
            TicketSyncNotifyService, "_get_tenant_access_token_async", new=AsyncMock(return_value="token")
        ), patch.object(
            TicketSyncNotifyService, "request_feishu_resource_stream_async", new=stream_mock
        ):
            content, reason = await TicketCommentMediaUrlService.get_uploaded_file_async(
                app_id="cli_x", app_secret="secret", file_key="file_v3_missing"
            )
        self.assertIsNone(content)
        self.assertIn("230002", reason)


class SendFeishuFileReplyTests(unittest.TestCase):
    """文件独立话题回复（msg_type=file）。"""

    def test_file_reply_sent_as_file_message(self):
        """file 回复应按 msg_type=file 发送，content 为 file_key JSON。"""
        captured = {}

        def _fake_request(**kwargs):
            captured.update(kwargs)
            return {"data": {"message_id": "om_new", "root_id": "om_root", "thread_id": "th1", "chat_id": "oc1"}}

        with patch.object(TicketSyncNotifyService, "_get_tenant_access_token", return_value="token"), patch.object(
            TicketSyncNotifyService, "_request_feishu_json", side_effect=_fake_request
        ):
            result = TicketSyncNotifyService.send_feishu_file_reply(
                app_id="cli_x", app_secret="secret", message_id="om_root", file_key="file_v3_k1"
            )
        self.assertEqual(result["messageId"], "om_new")
        self.assertEqual(captured["json_body"]["msg_type"], "file")
        self.assertEqual(json.loads(captured["json_body"]["content"]), {"file_key": "file_v3_k1"})
        self.assertTrue(captured["json_body"]["reply_in_thread"])

    def test_empty_file_key_rejected(self):
        """file_key 为空必须直接拒绝。"""
        with self.assertRaises(ValueError):
            TicketSyncNotifyService.send_feishu_file_reply(
                app_id="cli_x", app_secret="secret", message_id="om_root", file_key=" "
            )


class OutboundFileCommentTests(unittest.TestCase):
    """本地带文件评论出站同步：post 正文回帖 + 文件逐条独立回复。"""

    def _run_outbound(self, attachments, content="见附件", file_reply_mock=None):
        """在 mock 配置/锚点的前提下执行出站同步，返回发送调用捕获。"""
        captured = {}
        ticket = SimpleNamespace(ticket_no="TK-1")
        send_mock = MagicMock(return_value={"messageId": "om_new", "rootId": "om_root"})
        file_mock = file_reply_mock or MagicMock(return_value={"messageId": "om_file"})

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
            TicketSyncNotifyService, "send_feishu_thread_reply", new=send_mock
        ), patch.object(
            TicketSyncNotifyService, "send_feishu_file_reply", new=file_mock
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
            )
        if send_mock.called:
            captured["send_kwargs"] = send_mock.call_args.kwargs
        captured["fileMock"] = file_mock
        captured["summary"] = summary
        return captured

    def test_outbound_files_sent_as_separate_file_messages(self):
        """带文件评论：正文走 post/text 回帖，文件逐个以 msg_type=file 独立回复。"""
        captured = self._run_outbound(
            attachments={
                "comment_files": [
                    {"file_key": "f_a", "file_name": "数据.csv", "file_type": "stream"},
                    {"file_key": "f_b", "file_name": "报告.pdf", "file_type": "pdf"},
                ]
            }
        )
        # 正文回帖仍发一次（无图纯文本路径）
        self.assertIn("send_kwargs", captured)
        # 两个文件各发一条独立 file 回复
        self.assertEqual(captured["fileMock"].call_count, 2)
        keys = [call.kwargs["file_key"] for call in captured["fileMock"].call_args_list]
        self.assertEqual(keys, ["f_a", "f_b"])
        file_results = captured["summary"]["feishuThreadSync"]["fileResults"]
        self.assertTrue(all(item["sent"] for item in file_results))
        self.assertEqual([item["fileName"] for item in file_results], ["数据.csv", "报告.pdf"])
        # bitable 文本追加文件占位
        self.assertTrue(captured["bitableContent"].endswith("[文件]x2"))

    def test_outbound_text_only_no_file_reply(self):
        """纯文本评论不得触发文件回复（回归保护）。"""
        captured = self._run_outbound(attachments=None, content="纯文本评论")
        self.assertEqual(captured["fileMock"].call_count, 0)
        self.assertNotIn("fileResults", captured["summary"]["feishuThreadSync"])

    def test_outbound_file_reply_partial_failure_continues(self):
        """单个文件发送失败应记录原因并继续发送后续文件。"""
        file_mock = MagicMock(
            side_effect=[RuntimeError("飞书文件回帖失败"), {"messageId": "om_file2"}]
        )
        captured = self._run_outbound(
            attachments={
                "comment_files": [
                    {"file_key": "f_a", "file_name": "a.zip", "file_type": "stream"},
                    {"file_key": "f_b", "file_name": "b.zip", "file_type": "stream"},
                ]
            },
            file_reply_mock=file_mock,
        )
        self.assertEqual(file_mock.call_count, 2)
        file_results = captured["summary"]["feishuThreadSync"]["fileResults"]
        self.assertFalse(file_results[0]["sent"])
        self.assertIn("飞书文件回帖失败", file_results[0]["reason"])
        self.assertTrue(file_results[1]["sent"])

    def test_bitable_placeholder_with_files(self):
        """bitable 占位规则扩展：单文件 [文件]，多文件 [文件]xN，图文混排占位并存。"""
        file_item = {"file_key": "f_a", "file_name": "a.zip", "file_type": "stream"}
        self.assertEqual(TicketMessageSyncService._build_bitable_comment_text("处理完成", [], []), "处理完成")
        self.assertEqual(
            TicketMessageSyncService._build_bitable_comment_text("处理完成", [], [file_item]),
            "处理完成\n[文件]",
        )
        self.assertEqual(
            TicketMessageSyncService._build_bitable_comment_text("处理完成", [], [file_item, dict(file_item)]),
            "处理完成\n[文件]x2",
        )
        self.assertEqual(
            TicketMessageSyncService._build_bitable_comment_text("处理完成", ["img_a"], [file_item]),
            "处理完成\n[图片] [文件]",
        )
        self.assertEqual(TicketMessageSyncService._build_bitable_comment_text("", [], [file_item]), "[文件]")
        # 已含占位符不重复追加
        self.assertEqual(
            TicketMessageSyncService._build_bitable_comment_text("见[文件]", [], [file_item]), "见[文件]"
        )


if __name__ == "__main__":
    unittest.main()
