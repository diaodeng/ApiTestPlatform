"""公共多维表格附件上传 HTTP 契约测试。"""
import unittest
from unittest.mock import patch

import httpx

from modules.ticket.service.sync.ticket_bitable_parent_service import TicketBitableParentService
from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService


class UploadBitableAttachmentContractTests(unittest.TestCase):
    """验证附件上传协议、大小校验与错误响应处理。"""

    def setUp(self):
        """默认返回规范父节点，供上传协议用例复用。"""
        self.parent_node_patcher = patch.object(
            TicketBitableParentService,
            "resolve_parent_node",
            return_value="canonical-app-token",
        )
        self.parent_node_mock = self.parent_node_patcher.start()
        self.addCleanup(self.parent_node_patcher.stop)

    def test_upload_uses_upload_all_multipart_contract_and_bearer_token(self):
        """上传应使用 upload_all、bitable_file 参数、租户令牌及合理超时。"""
        response = httpx.Response(200, json={"code": 0, "data": {"file_token": " file-token "}})
        with patch.object(
            TicketSyncNotifyService, "_get_tenant_access_token", return_value="tenant-token"
        ) as token_mock, patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.httpx.post",
            return_value=response,
        ) as post_mock:
            def resolve_parent_after_token(*args):
                """父节点查询必须位于获取令牌之后、上传请求之前。"""
                token_mock.assert_called_once_with("app-id", "app-secret")
                post_mock.assert_not_called()
                return "canonical-app-token"

            self.parent_node_mock.side_effect = resolve_parent_after_token
            result = TicketSyncNotifyService.upload_bitable_attachment(
                app_id=" app-id ",
                app_secret=" app-secret ",
                app_token=" app-token ",
                file_bytes=b"file-content",
                filename="report.bin",
                content_type="application/custom",
            )

        self.assertEqual(result, "file-token")
        token_mock.assert_called_once_with("app-id", "app-secret")
        self.parent_node_mock.assert_called_once_with(
            "app-token", "tenant-token", "https://open.feishu.cn/open-apis"
        )
        args, kwargs = post_mock.call_args
        self.assertEqual(
            args[0], "https://open.feishu.cn/open-apis/drive/v1/medias/upload_all"
        )
        self.assertEqual(kwargs["headers"], {"Authorization": "Bearer tenant-token"})
        self.assertEqual(
            kwargs["data"],
            {
                "file_name": "report.bin",
                "parent_type": "bitable_file",
                "parent_node": "canonical-app-token",
                "size": str(len(b"file-content")),
            },
        )
        self.assertEqual(
            kwargs["files"],
            {"file": ("report.bin", b"file-content", "application/custom")},
        )
        self.assertEqual(kwargs["timeout"].connect, 10.0)
        self.assertEqual(kwargs["timeout"].read, 60.0)

    def test_empty_file_fails_without_token_or_http_request(self):
        """空文件应在外呼令牌或上传请求前失败。"""
        with patch.object(TicketSyncNotifyService, "_get_tenant_access_token") as token_mock, patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.httpx.post"
        ) as post_mock:
            with self.assertRaisesRegex(RuntimeError, "附件内容为空"):
                TicketSyncNotifyService.upload_bitable_attachment(
                    app_id="id",
                    app_secret="secret",
                    app_token="app",
                    file_bytes=b"",
                    filename="empty.bin",
                )

        token_mock.assert_not_called()
        self.parent_node_mock.assert_not_called()
        post_mock.assert_not_called()

    def test_maximum_size_file_is_allowed(self):
        """恰好达到 20 MiB 上限的文件仍应正常上传。"""
        content = b"x" * (20 * 1024 * 1024)
        response = httpx.Response(200, json={"code": 0, "data": {"file_token": " file-token "}})
        with patch.object(
            TicketSyncNotifyService, "_get_tenant_access_token", return_value="tenant-token"
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.httpx.post",
            return_value=response,
        ) as post_mock:
            result = TicketSyncNotifyService.upload_bitable_attachment(
                app_id="id",
                app_secret="secret",
                app_token="app",
                file_bytes=content,
                filename="maximum.bin",
            )

        self.assertEqual(result, "file-token")
        self.assertEqual(post_mock.call_args.kwargs["data"]["size"], str(len(content)))

    def test_oversize_file_fails_without_token_or_http_request(self):
        """超过 20 MiB 的文件应给出明确错误且不产生外呼。"""
        oversized = b"x" * ((20 * 1024 * 1024) + 1)
        with patch.object(TicketSyncNotifyService, "_get_tenant_access_token") as token_mock, patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.httpx.post"
        ) as post_mock:
            with self.assertRaisesRegex(RuntimeError, "20 MiB"):
                TicketSyncNotifyService.upload_bitable_attachment(
                    app_id="id",
                    app_secret="secret",
                    app_token="app",
                    file_bytes=oversized,
                    filename="large.bin",
                )

        token_mock.assert_not_called()
        self.parent_node_mock.assert_not_called()
        post_mock.assert_not_called()

    def test_resolver_failure_prevents_upload_post(self):
        """父节点解析失败时不得发送素材上传请求。"""
        self.parent_node_mock.side_effect = RuntimeError("parent lookup failed")
        with patch.object(
            TicketSyncNotifyService, "_get_tenant_access_token", return_value="tenant-token"
        ) as token_mock, patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.httpx.post"
        ) as post_mock:
            with self.assertRaisesRegex(RuntimeError, "parent lookup failed"):
                TicketSyncNotifyService.upload_bitable_attachment(
                    app_id="id",
                    app_secret="secret",
                    app_token="app",
                    file_bytes=b"content",
                    filename="file.bin",
                )

        token_mock.assert_called_once_with("id", "secret")
        self.parent_node_mock.assert_called_once_with(
            "app", "tenant-token", "https://open.feishu.cn/open-apis"
        )
        post_mock.assert_not_called()

    def test_http_error_response_raises_runtime_error(self):
        """HTTP 非 200 响应应转换为带状态码和响应体的明确错误。"""
        response = httpx.Response(503, text="temporarily unavailable")
        with patch.object(
            TicketSyncNotifyService, "_get_tenant_access_token", return_value="tenant-token"
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.httpx.post",
            return_value=response,
        ):
            with self.assertRaisesRegex(RuntimeError, "http=503.*temporarily unavailable"):
                TicketSyncNotifyService.upload_bitable_attachment(
                    app_id="id",
                    app_secret="secret",
                    app_token="app",
                    file_bytes=b"content",
                    filename="file.bin",
                )

    def test_api_error_response_raises_runtime_error(self):
        """HTTP 成功但飞书 code 非零时应传播接口错误码和消息。"""
        response = httpx.Response(200, json={"code": 999, "msg": "invalid parent"})
        with patch.object(
            TicketSyncNotifyService, "_get_tenant_access_token", return_value="tenant-token"
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.httpx.post",
            return_value=response,
        ):
            with self.assertRaisesRegex(RuntimeError, "code=999, msg=invalid parent"):
                TicketSyncNotifyService.upload_bitable_attachment(
                    app_id="id",
                    app_secret="secret",
                    app_token="app",
                    file_bytes=b"content",
                    filename="file.bin",
                )
    def test_missing_file_token_response_raises_runtime_error(self):
        """仅有 IM file_key 的响应不能当作素材 file_token 使用。"""
        response = httpx.Response(200, json={"code": 0, "data": {"file_key": "im-file-key"}})
        with patch.object(
            TicketSyncNotifyService, "_get_tenant_access_token", return_value="tenant-token"
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.httpx.post",
            return_value=response,
        ):
            with self.assertRaisesRegex(RuntimeError, "缺少 file_token"):
                TicketSyncNotifyService.upload_bitable_attachment(
                    app_id="id",
                    app_secret="secret",
                    app_token="app",
                    file_bytes=b"content",
                    filename="file.bin",
                )

    def test_invalid_json_response_raises_runtime_error(self):
        """非 JSON 响应应转换为明确的解析错误。"""
        response = httpx.Response(200, text="invalid json")
        with patch.object(
            TicketSyncNotifyService, "_get_tenant_access_token", return_value="tenant-token"
        ), patch(
            "modules.ticket.service.sync.ticket_sync_notify_service.httpx.post",
            return_value=response,
        ):
            with self.assertRaisesRegex(RuntimeError, "响应解析失败"):
                TicketSyncNotifyService.upload_bitable_attachment(
                    app_id="id",
                    app_secret="secret",
                    app_token="app",
                    file_bytes=b"content",
                    filename="file.bin",
                )


if __name__ == "__main__":
    unittest.main()
