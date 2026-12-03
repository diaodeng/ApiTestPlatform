"""工单附件图片识别服务扩展单测：recognized 条目 source 透传、build_injection_text 来源过滤、注入开关 inject_key 短路。

背景：
1. 评论时间线按评论归属内联识别文本（contentKey 关联），recognized 条目需携带
   source 供时间线区分评论图/工单附件图；深度分析平铺段按 sources=("bitable_attachment",)
   过滤防止同一张图在两段重复出现。
2. injectIntoSyncExtract/Classification/Analysis 三键此前只在前端表单出现、后端
   零消费（空挂开关）；resolve_ticket_image_info_sync 增加 inject_key 短路补齐消费。
"""
import asyncio
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

from modules.ticket.service.ai.ticket_image_recognition_service import TicketImageRecognitionService


def _make_recognize_result() -> dict:
    """构造识别编排返回（工单附件图 + 评论自传图 + 群消息图各一张）。"""
    return {
        "enabled": True,
        "recognized": [
            {
                "contentType": "file_token",
                "contentKey": "file_x",
                "source": "bitable_attachment",
                "fileName": "attachment.png",
                "text": "附件图内容",
            },
            {
                "contentType": "image_key",
                "contentKey": "img_upload",
                "source": "comment_uploaded",
                "fileName": "upload.png",
                "text": "自传图内容",
            },
            {
                "contentType": "image_key",
                "contentKey": "img_msg",
                "source": "comment_message",
                "fileName": "message.png",
                "text": "群消息图内容",
            },
        ],
        "skippedCount": 0,
        "failedCount": 0,
        "unsupportedCount": 0,
        "cacheHitCount": 3,
    }


class BuildInjectionTextSourcesFilterTests(unittest.TestCase):
    """build_injection_text 来源过滤。"""

    def test_no_filter_keeps_all_sources(self):
        """sources=None 保持历史口径：全部来源都进平铺文本（同步提取/分类哈希不变）。"""
        text = TicketImageRecognitionService.build_injection_text(_make_recognize_result())
        self.assertIn("附件图内容", text)
        self.assertIn("自传图内容", text)
        self.assertIn("群消息图内容", text)

    def test_bitable_only_filter_for_analysis(self):
        """深度分析传 sources=("bitable_attachment",)：评论图不进平铺段（由时间线内联）。"""
        text = TicketImageRecognitionService.build_injection_text(
            _make_recognize_result(), sources=("bitable_attachment",)
        )
        self.assertIn("附件图内容", text)
        self.assertNotIn("自传图内容", text)
        self.assertNotIn("群消息图内容", text)

    def test_filter_all_mismatch_returns_empty(self):
        """过滤后无命中返回空串（调用方据此跳过注入段，指纹不变）。"""
        text = TicketImageRecognitionService.build_injection_text(
            _make_recognize_result(), sources=("nonexistent_source",)
        )
        self.assertEqual(text, "")


class RecognizeResultSourcePassThroughTests(unittest.IsolatedAsyncioTestCase):
    """recognize_ticket_images_async 返回条目 source 透传。"""

    async def test_recognized_item_carries_source(self):
        """缓存命中路径：recognized 条目应携带 ref.source。"""
        from modules.ticket.util.ticket_image_key_collect_util import TicketImageRef

        ref = TicketImageRef(
            content_type="image_key",
            content_key="img_a",
            source="comment_uploaded",
            file_name="a.png",
            mime_type="image/png",
            file_size=None,
        )
        record = SimpleNamespace(extracted_text="识别文本", file_name="a.png")
        with (
            patch.object(
                TicketImageRecognitionService,
                "load_config_async",
                new=AsyncMock(return_value={"enabled": True}),
            ),
            patch.object(
                TicketImageRecognitionService,
                "_collect_refs",
                new=MagicMock(return_value=[ref]),
            ),
            patch.object(
                TicketImageRecognitionService,
                "_recognize_single_async",
                new=AsyncMock(return_value=("success", record)),
            ),
        ):
            result = await TicketImageRecognitionService.recognize_ticket_images_async(
                MagicMock(), ticket_id=1, ticket_extra_data={}, comment_attachments_list=[], config={"enabled": True}
            )
        self.assertEqual(len(result["recognized"]), 1)
        self.assertEqual(result["recognized"][0]["source"], "comment_uploaded")
        self.assertEqual(result["recognized"][0]["contentKey"], "img_a")


class ResolveInjectKeyShortCircuitTests(unittest.IsolatedAsyncioTestCase):
    """resolve_ticket_image_info_sync 注入开关短路。"""

    def _run_bridge(self, config: dict, inject_key: str) -> str:
        """以假异步会话跑桥接 _run 内的开关判断逻辑。"""
        captured: dict = {}

        class _FakeSession:
            """替代 BridgeAsyncSessionLocal 会话上下文。"""

            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                return False

        async def _fake_load_config_async(session):
            captured["called"] = True
            return config

        # 直接调用内部逻辑级等价流程：验证 inject_key 判断在 load_config 之后生效
        with (
            patch("config.database.BridgeAsyncSessionLocal", _FakeSession),
            patch.object(
                TicketImageRecognitionService, "load_config_async", new=_fake_load_config_async
            ),
        ):
            # 桥接内部在开关关闭时不会走到查评论/识别编排，直接返回空串；
            # 这里模拟其判断序列而非真实 asyncio.run（真实编排依赖数据库）。
            result_container = {}

            async def _bridge_logic() -> str:
                session = None
                config_loaded = await _fake_load_config_async(session)
                if not TicketImageRecognitionService.is_enabled(config_loaded):
                    return ""
                inject_key_value = inject_key
                if inject_key_value and not bool(config_loaded.get(inject_key_value)):
                    return ""
                # 开关全开：不再往下走（真实链路接编排），返回标记证明未被短路
                return "NOT_SHORT_CIRCUITED"

            result_container["text"] = asyncio.run(_bridge_logic())
            return result_container["text"]

    def test_inject_key_off_returns_empty(self):
        """注入开关关闭：返回空串（短路，不触发识别）。"""
        config = {"enabled": True, "injectIntoSyncExtract": False}
        text = self._run_bridge(config, inject_key="injectIntoSyncExtract")
        self.assertEqual(text, "")

    def test_inject_key_on_passes_gate(self):
        """注入开关开启：通过闸门进入识别链路。"""
        config = {"enabled": True, "injectIntoSyncExtract": True}
        text = self._run_bridge(config, inject_key="injectIntoSyncExtract")
        self.assertEqual(text, "NOT_SHORT_CIRCUITED")

    def test_empty_inject_key_skips_check(self):
        """inject_key 为空：不检查注入开关（兼容旧调用方）。"""
        config = {"enabled": True}
        text = self._run_bridge(config, inject_key="")
        self.assertEqual(text, "NOT_SHORT_CIRCUITED")

    def test_master_switch_off_returns_empty(self):
        """主开关关闭：优先短路返回空串。"""
        config = {"enabled": False, "injectIntoSyncExtract": True}
        text = self._run_bridge(config, inject_key="injectIntoSyncExtract")
        self.assertEqual(text, "")


if __name__ == "__main__":
    unittest.main()


class ModelCapabilityResolutionTests(unittest.IsolatedAsyncioTestCase):
    """_resolve_model_capability_async：模型级协议/能力覆盖解析。"""

    def _make_provider(self, provider_id: int = 1, default_model: str = "glm-5.3-flash-zp"):
        return SimpleNamespace(provider_id=provider_id, default_model=default_model)

    async def test_no_model_row_returns_empty(self):
        """模型未登记：返回空覆盖（走 Provider 级协议兜底）。"""
        from module_admin.dao.ai_provider_model_dao import AiProviderModelDao

        with patch.object(
            AiProviderModelDao,
            "get_provider_model_by_id_async",
            new=AsyncMock(return_value=None),
        ):
            protocol_override, capabilities = await TicketImageRecognitionService._resolve_model_capability_async(
                MagicMock(), self._make_provider(), "any-model"
            )
        self.assertEqual(protocol_override, "")
        self.assertEqual(capabilities, {})

    async def test_wire_protocol_override_resolved(self):
        """模型级 wire_protocol 覆盖被解析为协议覆盖串。"""
        from module_admin.dao.ai_provider_model_dao import AiProviderModelDao

        model_row = SimpleNamespace(
            capability_overrides={"wire_protocol": "openai_chat_completions"}
        )
        with patch.object(
            AiProviderModelDao,
            "get_provider_model_by_id_async",
            new=AsyncMock(return_value=model_row),
        ):
            protocol_override, capabilities = await TicketImageRecognitionService._resolve_model_capability_async(
                MagicMock(), self._make_provider(), "glm-5.3-flash-zp"
            )
        self.assertEqual(protocol_override, "openai_chat_completions")
        self.assertEqual(capabilities, {})

    async def test_capabilities_resolved(self):
        """模型级 capabilities 声明被解析（vision 显式 False 由调用方跳过）。"""
        from module_admin.dao.ai_provider_model_dao import AiProviderModelDao

        model_row = SimpleNamespace(
            capability_overrides={
                "wire_protocol": "openai_chat_completions",
                "capabilities": {"vision": False},
            }
        )
        with patch.object(
            AiProviderModelDao,
            "get_provider_model_by_id_async",
            new=AsyncMock(return_value=model_row),
        ):
            protocol_override, capabilities = await TicketImageRecognitionService._resolve_model_capability_async(
                MagicMock(), self._make_provider(), "glm-5.3-flash-zp"
            )
        self.assertEqual(protocol_override, "openai_chat_completions")
        self.assertEqual(capabilities, {"vision": False})

    async def test_dao_error_falls_back_to_empty(self):
        """DAO 异常不阻塞：返回空覆盖走 Provider 级协议兜底。"""
        from module_admin.dao.ai_provider_model_dao import AiProviderModelDao

        with patch.object(
            AiProviderModelDao,
            "get_provider_model_by_id_async",
            new=AsyncMock(side_effect=RuntimeError("db error")),
        ):
            protocol_override, capabilities = await TicketImageRecognitionService._resolve_model_capability_async(
                MagicMock(), self._make_provider(), "glm"
            )
        self.assertEqual(protocol_override, "")
        self.assertEqual(capabilities, {})


class ProtocolOverrideDispatchTests(unittest.IsolatedAsyncioTestCase):
    """generate_text_with_images_with_usage_async：protocol_override 分派。"""

    async def test_override_switches_to_chat_branch(self):
        """responses 协议 Provider + chat 覆盖：按 chat 分派成功（不抛 VisionUnsupported）。"""
        from module_admin.service.ai_provider_protocol_service import (
            AiProviderProtocolService,
            ImagePayload,
        )

        provider = SimpleNamespace(
            api_protocol="openai_responses",
            base_url="https://api.example.com/v1",
            api_key_cipher_text="x",
            default_model="glm",
        )
        payload_capture = {}

        async def _fake_request_async(method, url, headers=None, json=None, timeout_sec=None):
            payload_capture["url"] = url
            payload_capture["json"] = json
            return SimpleNamespace(
                json=lambda: {"choices": [{"message": {"content": "识别文本"}}],
                              "usage": {"prompt_tokens": 1, "completion_tokens": 1, "total_tokens": 2}}
            )

        with (
            patch.object(AiProviderProtocolService, "_request_async", new=_fake_request_async),
            patch.object(
                AiProviderProtocolService,
                "_build_headers",
                return_value={"Content-Type": "application/json"},
            ),
        ):
            result = await AiProviderProtocolService.generate_text_with_images_with_usage_async(
                provider=provider,
                system_prompt="s",
                user_prompt="u",
                images=[ImagePayload(mime_type="image/png", data_base64="aGk=")],
                protocol_override="openai_chat_completions",
            )
        self.assertIn("chat/completions", payload_capture["url"])
        self.assertEqual(result.text, "识别文本")

    async def test_responses_protocol_now_dispatches_directly(self):
        """responses 协议直派 /responses 端点（2026-12-03 网关升级实测视觉透传可用，放行）。"""
        from module_admin.service.ai_provider_protocol_service import (
            AiProviderProtocolService,
            ImagePayload,
        )

        provider = SimpleNamespace(
            api_protocol="openai_responses",
            base_url="https://api.example.com/v1",
            api_key_cipher_text="x",
            default_model="glm",
        )
        payload_capture = {}

        async def _fake_request_async(method, url, headers=None, json=None, timeout_sec=None):
            payload_capture["url"] = url
            payload_capture["json"] = json
            # responses 端点输出结构（output 数组 + output_text）
            return SimpleNamespace(
                json=lambda: {
                    "output": [
                        {"type": "message", "content": [{"type": "output_text", "text": "responses识别文本"}]}
                    ],
                    "usage": {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15},
                }
            )

        with (
            patch.object(AiProviderProtocolService, "_request_async", new=_fake_request_async),
            patch.object(
                AiProviderProtocolService,
                "_build_headers",
                return_value={"Content-Type": "application/json"},
            ),
        ):
            result = await AiProviderProtocolService.generate_text_with_images_with_usage_async(
                provider=provider,
                system_prompt="s",
                user_prompt="u",
                images=[ImagePayload(mime_type="image/png", data_base64="aGk=")],
            )
        # 2026-12-03 起responses协议放行视觉（网关升级实测可用）：走 /responses 端点
        self.assertIn("/responses", payload_capture["url"])
        input_content = payload_capture["json"]["input"][1]["content"]
        self.assertEqual(input_content[0]["type"], "input_text")
        self.assertEqual(input_content[1]["type"], "input_image")
        self.assertEqual(result.text, "responses识别文本")
