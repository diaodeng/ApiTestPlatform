"""AI Provider 能力体系单测（方案C）：图片识别用途标签、协议×能力矩阵、模型级 capabilities 结构校验。

背景（prod 实证）：openai_com provider api_protocol=openai_responses，图片识别上线以来
0 条成功（948 条全 VISION_UNSUPPORTED）——视觉协议支持此前是协议服务 if 分支硬编码，
无"协议×能力"声明矩阵；模型粒度无能力声明位。方案C 双层落地：
1. Provider 级 supported_usages 增加 ticket_image_recognize 用途标签（粗筛，
   options 接口按用途过滤候选）；
2. 模型级 capability_overrides.capabilities 声明 vision/audio/video 布尔能力
   （细粒度，同 provider 下区分哪个模型真能看图）。
"""
import unittest

from module_admin.service.ai_provider_capability_service import AiProviderCapabilityService


class ImageRecognizeUsageValidationTests(unittest.TestCase):
    """validate_provider_contract：图片识别用途的协议/执行器约束。"""

    def test_chat_protocol_with_direct_http_passes(self):
        """chat 协议 + direct_http：合法组合。"""
        usages, executors = AiProviderCapabilityService.validate_provider_contract(
            platform_code="openai",
            api_protocol="openai_chat_completions",
            supported_usages=["ticket_image_recognize"],
            supported_executors=["direct_http"],
        )
        self.assertEqual(usages, ["ticket_image_recognize"])
        self.assertEqual(executors, ["direct_http"])

    def test_responses_protocol_now_accepted(self):
        """responses 协议声明图片识别用途：2026-12-03 网关升级实测视觉透传可用，放行。"""
        usages, executors = AiProviderCapabilityService.validate_provider_contract(
            platform_code="openai",
            api_protocol="openai_responses",
            supported_usages=["ticket_image_recognize"],
            supported_executors=["direct_http"],
        )
        self.assertEqual(usages, ["ticket_image_recognize"])
        self.assertEqual(executors, ["direct_http"])

    def test_ollama_protocol_rejected(self):
        """ollama_chat 协议声明图片识别用途：拒绝（矩阵中不支持）。"""
        with self.assertRaises(ValueError) as ctx:
            AiProviderCapabilityService.validate_provider_contract(
                platform_code="ollama",
                api_protocol="ollama_chat",
                supported_usages=["ticket_image_recognize"],
                supported_executors=["direct_http"],
            )
        self.assertIn("视觉", str(ctx.exception))

    def test_missing_direct_http_rejected(self):
        """图片识别用途必须配 direct_http（视觉调用无 Worker 链路）。"""
        with self.assertRaises(ValueError) as ctx:
            AiProviderCapabilityService.validate_provider_contract(
                platform_code="openai",
                api_protocol="openai_chat_completions",
                supported_usages=["ticket_image_recognize"],
                supported_executors=["codex"],
            )
        self.assertIn("直连", str(ctx.exception))

    def test_existing_usages_unchanged(self):
        """存量用途组合校验行为不变（回归保障）。"""
        usages, executors = AiProviderCapabilityService.validate_provider_contract(
            platform_code="openai",
            api_protocol="openai_responses",
            supported_usages=["ticket_light_text", "ticket_analysis_worker"],
            supported_executors=["direct_http", "codex"],
        )
        # responses 协议不满足 light_text 的直连协议矩阵（DIRECT_HTTP_PROTOCOLS 含 responses，通过）
        self.assertIn("ticket_light_text", usages)

    def test_usage_options_contains_image_recognize(self):
        """USAGE_OPTIONS 含图片识别用途（options 接口自动带出）。"""
        values = {item["value"] for item in AiProviderCapabilityService.USAGE_OPTIONS}
        self.assertIn("ticket_image_recognize", values)


class ProtocolCapabilityMatrixTests(unittest.TestCase):
    """PROTOCOL_CAPABILITIES 协议×能力矩阵常量。"""

    def test_vision_matches_protocol_service_branches(self):
        """vision 协议集合与协议服务视觉分支一致（chat/azure/anthropic/responses）。"""
        self.assertEqual(
            AiProviderCapabilityService.PROTOCOL_CAPABILITIES["vision"],
            {"openai_chat_completions", "azure_openai_chat", "anthropic_messages", "openai_responses"},
        )

    def test_audio_video_placeholder_empty(self):
        """audio/video 服务端生成未实现：空集合占位（声明即不支持）。"""
        self.assertEqual(AiProviderCapabilityService.PROTOCOL_CAPABILITIES["audio"], set())
        self.assertEqual(AiProviderCapabilityService.PROTOCOL_CAPABILITIES["video"], set())

    def test_capability_keys_defined(self):
        """MODEL_CAPABILITY_KEYS 定义三能力键。"""
        self.assertEqual(AiProviderCapabilityService.MODEL_CAPABILITY_KEYS, ("vision", "audio", "video"))


class CapabilitiesRuntimeConfigValidationTests(unittest.TestCase):
    """validate_runtime_config：capabilities 结构校验。"""

    def test_valid_capabilities_pass(self):
        """合法能力声明（布尔值）通过。"""
        AiProviderCapabilityService.validate_runtime_config(
            capability_overrides={"capabilities": {"vision": True, "audio": False}}
        )

    def test_invalid_capability_key_rejected(self):
        """非法能力键拒绝。"""
        with self.assertRaises(ValueError) as ctx:
            AiProviderCapabilityService.validate_runtime_config(
                capability_overrides={"capabilities": {"smell": True}}
            )
        self.assertIn("不支持的能力键", str(ctx.exception))

    def test_non_bool_capability_value_rejected(self):
        """非布尔能力值拒绝。"""
        with self.assertRaises(ValueError) as ctx:
            AiProviderCapabilityService.validate_runtime_config(
                capability_overrides={"capabilities": {"vision": "yes"}}
            )
        self.assertIn("布尔", str(ctx.exception))

    def test_capabilities_not_allowed_in_connection_config(self):
        """connection_config 不允许声明 capabilities（仅模型级能力覆盖）。"""
        with self.assertRaises(ValueError) as ctx:
            AiProviderCapabilityService.validate_runtime_config(
                connection_config={"capabilities": {"vision": True}}
            )
        self.assertIn("模型级", str(ctx.exception))

    def test_non_dict_capabilities_rejected(self):
        """capabilities 非对象结构拒绝。"""
        with self.assertRaises(ValueError) as ctx:
            AiProviderCapabilityService.validate_runtime_config(
                capability_overrides={"capabilities": True}
            )
        self.assertIn("对象结构", str(ctx.exception))

    def test_existing_runtime_keys_unchanged(self):
        """存量运行时键校验行为不变（回归保障）。"""
        AiProviderCapabilityService.validate_runtime_config(
            capability_overrides={"wire_protocol": "openai_responses", "reasoning_effort": "high"}
        )
        with self.assertRaises(ValueError):
            AiProviderCapabilityService.validate_runtime_config(
                capability_overrides={"wire_protocol": "invalid_protocol"}
            )


if __name__ == "__main__":
    unittest.main()
