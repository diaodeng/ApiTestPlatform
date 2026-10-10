"""AI Provider 运行时配置解析工具的单元测试。"""

from utils.ticket_ai_runtime_config_util import build_worker_runtime_config


class TestBuildWorkerRuntimeConfig:
    """build_worker_runtime_config 合并与归一化行为。"""

    def test_empty_returns_empty(self):
        """未配置任何内容时应返回空字典，保持历史任务行为不变。"""
        assert build_worker_runtime_config(None, None, "") == {}
        assert build_worker_runtime_config(None, None, "anthropic_messages") == {
            "wire_protocol": "anthropic_messages"
        }

    def test_provider_level_wire_protocol_fallback(self):
        """未显式配置 wire_protocol 时按 api_protocol 推导。"""
        config = build_worker_runtime_config({"context_window": 262144}, None, "openai_responses")
        assert config == {"wire_protocol": "openai_responses", "context_window": 262144}

    def test_explicit_wire_protocol_overrides_api_protocol(self):
        """网关渠道协议与对外协议不一致时（glm responses 通/messages 拒），显式配置优先。"""
        config = build_worker_runtime_config(
            {"wire_protocol": "openai_responses"}, None, "anthropic_messages"
        )
        assert config["wire_protocol"] == "openai_responses"

    def test_invalid_values_ignored(self):
        """非法取值应被忽略而不是报错，保证任务不被脏配置阻断。"""
        config = build_worker_runtime_config(
            {
                "wire_protocol": "grpc",
                "reasoning_effort": "extreme",
                "context_window": -1,
                "max_output_tokens": "abc",
            },
            None,
            "",
        )
        assert config == {}

    def test_model_overrides_provider(self):
        """模型级配置覆盖 Provider 级同名键。"""
        config = build_worker_runtime_config(
            {"reasoning_effort": "medium", "context_window": 262144},
            {"reasoning_effort": "high", "thinking_required": True},
            "openai_responses",
        )
        assert config["reasoning_effort"] == "high"
        assert config["context_window"] == 262144
        assert config["thinking_required"] is True

    def test_reasoning_effort_normalized(self):
        """思考档位大小写与空格应归一化。"""
        config = build_worker_runtime_config({"reasoning_effort": " High "}, None, "")
        assert config["reasoning_effort"] == "high"

    def test_glm_scene(self):
        """本次故障场景：glm 渠道 responses 协议 + 强制思考 + max 档位。"""
        config = build_worker_runtime_config(
            {
                "wire_protocol": "openai_responses",
                "reasoning_effort": "max",
                "thinking_required": True,
                "context_window": "131072",
            },
            None,
            "anthropic_messages",
        )
        assert config == {
            "wire_protocol": "openai_responses",
            "reasoning_effort": "max",
            "thinking_required": True,
            "context_window": 131072,
        }
