"""
Agent 响应可靠投递（先落盘后发送 + 补交窗口）测试。

覆盖：
- 发送前先落盘：发送失败时记录已在清单中（断连不丢结果）；
- 发送成功打 sentAt 标记且记录保留（覆盖半关闭竞态的补发窗口）；
- _flush_pending_responses 排序规则：未发送记录优先、已发送记录最后；
- 已发送记录补发成功后清除、补发失败保留并累计 retryCount（随重连继续补发）；
- 未发送记录补发成功后清除、失败保留并累计 retryCount；
- 滞留超过上限（PENDING_DELIVERY_STALE_HOURS）的记录按过期清除（防永久滞留）；
- 重复发送同一 request_id 不覆盖已有记录（保留最早一次）。
"""

import asyncio
import json
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import server.agent_server as agent_server_module
from server.agent_server import WebSocketClient


class PendingResponseDeliveryTests(unittest.TestCase):
    def setUp(self):
        """每个用例使用独立的临时清单文件，避免互相污染。"""
        self._tmpdir = tempfile.TemporaryDirectory()
        self._pending_file = Path(self._tmpdir.name) / "pending_response_deliveries.json"
        self._patcher = patch.object(agent_server_module, "PENDING_RESPONSE_FILE", self._pending_file)
        self._patcher.start()
        self._client = WebSocketClient.__new__(WebSocketClient)
        # 不启动真实连接：发送行为全部 mock 掉
        self._sent: list[str] = []
        self._fail_next_send = False

    def tearDown(self):
        self._patcher.stop()
        self._tmpdir.cleanup()

    def _install_send_mock(self):
        """替换 _send_chunked_message：可编程失败，记录成功发送的 payload 长度。"""
        client = self._client

        async def fake_send(payload, *, chunk_type, extra):
            if self._fail_next_send:
                self._fail_next_send = False
                raise RuntimeError("simulated connection closed")
            self._sent.append(str(extra.get("request_id")))

        client._send_chunked_message = fake_send

    def test_send_failure_keeps_record_before_attempt(self):
        """发送失败：记录必须存在（先落盘保证断连不丢结果）。"""
        self._install_send_mock()
        self._fail_next_send = True

        async def run():
            return await self._client._send_response_with_recovery("payload-a", request_id="req-1")

        ok = asyncio.run(run())
        self.assertFalse(ok)
        entries = WebSocketClient._load_pending_responses()
        self.assertIn("req-1", entries)
        self.assertEqual(entries["req-1"]["payload"], "payload-a")
        self.assertEqual(entries["req-1"]["retryCount"], 0)
        # 未成功发送：不应有 sentAt 标记
        self.assertNotIn("sentAt", entries["req-1"])
        # 失败时发送不应发生
        self.assertNotIn("req-1", self._sent)

    def test_send_success_marks_sent_and_keeps_record(self):
        """发送成功：打 sentAt 标记，记录保留至下次重连补发。"""
        self._install_send_mock()

        async def run():
            return await self._client._send_response_with_recovery("payload-b", request_id="req-2")

        ok = asyncio.run(run())
        self.assertTrue(ok)
        self.assertIn("req-2", self._sent)
        entries = WebSocketClient._load_pending_responses()
        self.assertIn("req-2", entries)
        self.assertIn("sentAt", entries["req-2"])

    def test_duplicate_send_does_not_overwrite(self):
        """同一 request_id 重复入队不覆盖最早记录。"""
        WebSocketClient._save_pending_responses(
            {
                "req-3": {
                    "payload": "original",
                    "queuedAt": datetime.now().isoformat(timespec="seconds"),
                    "retryCount": 1,
                }
            }
        )

        async def run():
            await self._client._send_response_with_recovery("newer-payload", request_id="req-3")

        asyncio.run(run())
        entries = WebSocketClient._load_pending_responses()
        self.assertEqual(entries["req-3"]["payload"], "original")

    def test_flush_order_unsent_first(self):
        """补交排序：未发送记录优先于已发送记录。"""
        WebSocketClient._save_pending_responses(
            {
                "sent-first": {
                    "payload": "p1",
                    "queuedAt": datetime.now().isoformat(timespec="seconds"),
                    "retryCount": 0,
                    "sentAt": datetime.now().isoformat(timespec="seconds"),
                },
                "unsent-later": {
                    "payload": "p2",
                    "queuedAt": datetime.now().isoformat(timespec="seconds"),
                    "retryCount": 0,
                },
            }
        )
        self._install_send_mock()

        async def run():
            await self._client._flush_pending_responses()

        asyncio.run(run())
        # 未发送的先被补交
        self.assertEqual(self._sent[0], "unsent-later")
        self.assertEqual(self._sent[1], "sent-first")

    def test_flush_resend_success_clears_sent_record(self):
        """已发送记录补发成功清除，未发送记录失败保留并累计 retryCount。"""
        WebSocketClient._save_pending_responses(
            {
                "sent-keep": {
                    "payload": "p1",
                    "queuedAt": datetime.now().isoformat(timespec="seconds"),
                    "retryCount": 0,
                    "sentAt": datetime.now().isoformat(timespec="seconds"),
                },
                "unsent-keep": {
                    "payload": "p2",
                    "queuedAt": datetime.now().isoformat(timespec="seconds"),
                    "retryCount": 0,
                },
            }
        )
        self._install_send_mock()
        self._fail_next_send = True  # 第一条（未发送）失败

        async def run():
            await self._client._flush_pending_responses()

        asyncio.run(run())
        entries = WebSocketClient._load_pending_responses()
        # 未发送记录失败：保留并累计 retryCount
        self.assertIn("unsent-keep", entries)
        self.assertEqual(entries["unsent-keep"]["retryCount"], 1)
        # 已发送记录补发成功（第二批未注入失败）：清除
        self.assertNotIn("sent-keep", entries)

    def test_flush_resend_failure_keeps_record(self):
        """已发送记录补发失败：保留记录并累计 retryCount（2026-12-07 改，
        连接刚建立不等于链路稳定，一次抖动不应丢弃兜底记录）。"""
        WebSocketClient._save_pending_responses(
            {
                "sent-keep": {
                    "payload": "p1",
                    "queuedAt": datetime.now().isoformat(timespec="seconds"),
                    "retryCount": 0,
                    "sentAt": datetime.now().isoformat(timespec="seconds"),
                }
            }
        )
        self._install_send_mock()
        self._fail_next_send = True

        async def run():
            return await self._client._flush_pending_responses()

        asyncio.run(run())
        entries = WebSocketClient._load_pending_responses()
        # 补发失败：记录保留（滞留上限兜底防永久滞留），retryCount 累计
        self.assertIn("sent-keep", entries)
        self.assertEqual(entries["sent-keep"]["retryCount"], 1)

    def test_flush_stale_record_cleared_after_limit(self):
        """滞留超过上限的记录按过期清除（防永久滞留），未超限的保留继续重试。"""
        stale_time = (datetime.now() - timedelta(hours=agent_server_module.PENDING_DELIVERY_STALE_HOURS + 1)).isoformat(
            timespec="seconds"
        )
        fresh_time = datetime.now().isoformat(timespec="seconds")
        WebSocketClient._save_pending_responses(
            {
                "req-stale": {"payload": "p1", "queuedAt": stale_time, "retryCount": 3},
                "req-fresh": {"payload": "p2", "queuedAt": fresh_time, "retryCount": 3},
            }
        )
        # 恒失败 mock（区别于 _install_send_mock 的单次失败）：fresh 记录走失败保留
        # 路径；stale 记录滞留超限被清除。
        client = self._client

        async def always_fail(payload, *, chunk_type, extra):
            raise RuntimeError("always fail")

        client._send_chunked_message = always_fail

        async def run():
            await self._client._flush_pending_responses()

        asyncio.run(run())
        entries = WebSocketClient._load_pending_responses()
        self.assertNotIn("req-stale", entries, "滞留超限的记录必须清除（防永久滞留）")
        self.assertIn("req-fresh", entries, "未超限的记录必须保留继续重试")

    def test_flush_success_clears_unsent(self):
        """未发送记录补交成功后清除。"""
        WebSocketClient._save_pending_responses(
            {"req-4": {"payload": "p4", "queuedAt": datetime.now().isoformat(timespec="seconds"), "retryCount": 2}}
        )
        self._install_send_mock()

        async def run():
            await self._client._flush_pending_responses()

        asyncio.run(run())
        entries = WebSocketClient._load_pending_responses()
        self.assertNotIn("req-4", entries)
        self.assertEqual(json.dumps(entries), "{}")


if __name__ == "__main__":
    unittest.main()
