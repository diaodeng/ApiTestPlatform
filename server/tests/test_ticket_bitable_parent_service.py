"""多维表格素材上传父节点解析服务契约测试。"""
import unittest
from unittest.mock import patch

import httpx

from modules.ticket.service.sync.ticket_bitable_parent_service import TicketBitableParentService


class TicketBitableParentServiceTests(unittest.TestCase):
    """验证兼容标识解析和飞书接口错误处理。"""

    def test_alias_resolves_to_canonical_app_token_without_caching(self):
        """兼容标识应解析成响应中的规范 token，重复调用应重新请求。"""
        response = httpx.Response(
            200,
            json={"code": 0, "data": {"app": {"app_token": "canonical-token"}}},
        )
        with patch(
            "modules.ticket.service.sync.ticket_bitable_parent_service.httpx.get",
            return_value=response,
        ) as get_mock:
            results = [
                TicketBitableParentService.resolve_parent_node(
                    "alias-token", "tenant-token", "https://open.feishu.cn/open-apis/"
                )
                for _ in range(2)
            ]

        self.assertEqual(results, ["canonical-token", "canonical-token"])
        self.assertEqual(get_mock.call_count, 2)
        for call in get_mock.call_args_list:
            self.assertEqual(
                call.args[0],
                "https://open.feishu.cn/open-apis/bitable/v1/apps/alias-token",
            )
            self.assertEqual(
                call.kwargs["headers"], {"Authorization": "Bearer tenant-token"}
            )
            self.assertEqual(call.kwargs["timeout"].connect, 10.0)

    def test_canonical_app_token_is_returned(self):
        """输入已是规范 token 时仍以接口返回的 app_token 为准。"""
        response = httpx.Response(
            200,
            json={"code": 0, "data": {"app": {"app_token": "canonical-token"}}},
        )
        with patch(
            "modules.ticket.service.sync.ticket_bitable_parent_service.httpx.get",
            return_value=response,
        ) as get_mock:
            result = TicketBitableParentService.resolve_parent_node(
                "canonical-token", "tenant-token", "https://open.feishu.cn/open-apis"
            )

        self.assertEqual(result, "canonical-token")
        self.assertEqual(
            get_mock.call_args.args[0],
            "https://open.feishu.cn/open-apis/bitable/v1/apps/canonical-token",
        )

    def test_http_error_raises_without_fallback(self):
        """HTTP 非 200 必须失败，不得回退到输入标识。"""
        response = httpx.Response(503, text="temporarily unavailable")
        with patch(
            "modules.ticket.service.sync.ticket_bitable_parent_service.httpx.get",
            return_value=response,
        ) as get_mock:
            with self.assertRaisesRegex(RuntimeError, "http=503.*temporarily unavailable"):
                TicketBitableParentService.resolve_parent_node(
                    "alias-token", "tenant-token", "https://open.feishu.cn/open-apis"
                )

        get_mock.assert_called_once()

    def test_api_error_code_raises_without_fallback(self):
        """飞书 code 非零必须失败，不得回退到输入标识。"""
        response = httpx.Response(200, json={"code": 999, "msg": "app not found"})
        with patch(
            "modules.ticket.service.sync.ticket_bitable_parent_service.httpx.get",
            return_value=response,
        ):
            with self.assertRaisesRegex(RuntimeError, "code=999, msg=app not found"):
                TicketBitableParentService.resolve_parent_node(
                    "alias-token", "tenant-token", "https://open.feishu.cn/open-apis"
                )

    def test_missing_canonical_token_raises_without_fallback(self):
        """缺少 data.app.app_token 时必须失败，不得回退到输入标识。"""
        responses = (
            httpx.Response(200, json={"code": 0, "data": {}}),
            httpx.Response(200, json={"code": 0, "data": {"app": {"app_token": " "}}}),
        )
        with patch(
            "modules.ticket.service.sync.ticket_bitable_parent_service.httpx.get",
            side_effect=responses,
        ) as get_mock:
            for _ in responses:
                with self.assertRaisesRegex(RuntimeError, "缺少 data.app.app_token"):
                    TicketBitableParentService.resolve_parent_node(
                        "alias-token", "tenant-token", "https://open.feishu.cn/open-apis"
                    )

        self.assertEqual(get_mock.call_count, 2)


if __name__ == "__main__":
    unittest.main()
