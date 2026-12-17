"""飞书 1254607 "Data not ready" 退避重试包装的隔离测试。"""

import asyncio
from unittest.mock import patch

import pytest

from modules.ticket.service.sync.ticket_sync_notify_service import TicketSyncNotifyService


class TestDataNotReadyRetry:
    """1254607 瞬态错误退避重试语义测试。"""

    def test_async_retries_then_succeeds(self):
        """前两次抛 1254607、第三次成功时应按 2/5 秒退避并返回结果。"""
        delays = []
        responses = [
            RuntimeError("飞书接口调用失败: code=1254607, Data not ready, please try again later  https://x"),
            RuntimeError("飞书接口调用失败: code=1254607, Data not ready, please try again later  https://x"),
            {"code": 0, "data": {"ok": True}},
        ]
        with (
            patch.object(
                TicketSyncNotifyService,
                "_request_feishu_json_async_once",
                side_effect=responses,
            ) as once_mock,
            patch.object(TicketSyncNotifyService, "DATA_NOT_READY_RETRY_DELAYS_SEC", (2, 5, 10)),
            patch(
                "modules.ticket.service.sync.ticket_sync_notify_service.asyncio.sleep",
                side_effect=delays.append,
            ) as sleep_mock,
        ):
            result = asyncio.run(TicketSyncNotifyService._request_feishu_json_async(method="GET", url="https://x"))
        assert result == {"code": 0, "data": {"ok": True}}
        assert once_mock.call_count == 3
        # 前两次失败按配置退避，成功后不再等待
        assert delays == [2, 5]
        assert sleep_mock.call_count == 2

    def test_async_raises_after_retry_exhausted(self):
        """重试耗尽仍失败时应向上抛出原始错误。"""
        error = RuntimeError("飞书接口调用失败: code=1254607, Data not ready, please try again later  https://x")
        with (
            patch.object(
                TicketSyncNotifyService,
                "_request_feishu_json_async_once",
                side_effect=error,
            ) as once_mock,
            patch.object(TicketSyncNotifyService, "DATA_NOT_READY_RETRY_DELAYS_SEC", (0, 0, 0)),
            patch(
                "modules.ticket.service.sync.ticket_sync_notify_service.asyncio.sleep",
                side_effect=lambda _delay: None,
            ),
            pytest.raises(RuntimeError, match="Data not ready"),
        ):
            asyncio.run(TicketSyncNotifyService._request_feishu_json_async(method="GET", url="https://x"))
        assert once_mock.call_count == 4

    def test_sync_retries_then_succeeds(self):
        """同步版语义与异步版一致：退避后成功。"""
        delays = []
        with (
            patch.object(
                TicketSyncNotifyService,
                "_request_feishu_json_once",
                side_effect=[
                    RuntimeError("飞书接口调用失败: Data not ready, please try again later  https://x"),
                    {"code": 0},
                ],
            ) as once_mock,
            patch.object(TicketSyncNotifyService, "DATA_NOT_READY_RETRY_DELAYS_SEC", (2, 5, 10)),
            patch(
                "modules.ticket.service.sync.ticket_sync_notify_service.time.sleep",
                side_effect=delays.append,
            ),
        ):
            result = TicketSyncNotifyService._request_feishu_json(method="GET", url="https://x")
        assert result == {"code": 0}
        assert once_mock.call_count == 2
        assert delays == [2]

    def test_other_errors_fail_fast(self):
        """非 1254607 错误（如权限/限流）不得重试，立即向上抛出。"""
        with (
            patch.object(
                TicketSyncNotifyService,
                "_request_feishu_json_once",
                side_effect=RuntimeError("飞书接口调用失败: Forbidden  https://x"),
            ) as once_mock,
            patch.object(TicketSyncNotifyService, "DATA_NOT_READY_RETRY_DELAYS_SEC", (2, 5, 10)),
            pytest.raises(RuntimeError, match="Forbidden"),
        ):
            TicketSyncNotifyService._request_feishu_json(method="GET", url="https://x")
        assert once_mock.call_count == 1


class TestDataNotReadyDetection:
    """1254607 识别口径测试。"""

    def test_http_400_wrapped_code_detected(self):
        """HTTP 400 包装形态（显式带 code=1254607 重抛）应命中瞬态判断。"""
        exc = RuntimeError("飞书接口调用失败: code=1254607, Data not ready, please try again later  https://x")
        assert TicketSyncNotifyService._is_data_not_ready_error(exc) is True

    def test_http_200_business_code_detected(self):
        """HTTP 200 但业务 code=1254607（msg 文案形态）应命中瞬态判断。"""
        exc = RuntimeError("飞书接口调用失败: Data not ready, please try again later")
        assert TicketSyncNotifyService._is_data_not_ready_error(exc) is True

    def test_other_error_not_detected(self):
        """其他错误不得误判为瞬态。"""
        assert TicketSyncNotifyService._is_data_not_ready_error(RuntimeError("飞书接口调用失败: Forbidden")) is False

    def test_extract_feishu_error_code_parses_body(self):
        """_extract_feishu_error_code 应从响应体解析业务错误码，解析失败返回 0。"""

        class _Response:
            def json(self):
                return {"code": 1254607, "msg": "Data not ready, please try again later"}

        class _BadResponse:
            def json(self):
                raise ValueError("not json")

        assert TicketSyncNotifyService._extract_feishu_error_code(_Response()) == 1254607
        assert TicketSyncNotifyService._extract_feishu_error_code(_BadResponse()) == 0
