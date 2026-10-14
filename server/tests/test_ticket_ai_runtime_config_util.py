"""AI Provider 运行时配置解析工具的单元测试。"""

from utils.ticket_ai_runtime_config_util import (
    build_worker_runtime_config,
    convert_wire_protocol_for_executor,
)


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


class TestConvertWireProtocolForExecutor:
    """按执行器转换 wire 协议取值（INC00002073584 故障修复）。"""

    def test_codex_converts_platform_codes(self):
        """codex 执行器：平台协议编码转换为 wire_api 原生取值。"""
        config = convert_wire_protocol_for_executor(
            {"wire_protocol": "openai_responses", "reasoning_effort": "high"}, "codex"
        )
        assert config == {"wire_protocol": "responses", "reasoning_effort": "high"}
        assert convert_wire_protocol_for_executor(
            {"wire_protocol": "openai_chat_completions"}, "codex"
        ) == {"wire_protocol": "chat"}

    def test_codex_keeps_native_values(self):
        """codex 执行器：已是原生取值的历史快照原样保留。"""
        assert convert_wire_protocol_for_executor({"wire_protocol": "responses"}, "codex") == {
            "wire_protocol": "responses"
        }
        assert convert_wire_protocol_for_executor({"wire_protocol": "chat"}, "codex") == {
            "wire_protocol": "chat"
        }

    def test_codex_drops_unknown_variant(self):
        """codex 执行器：无映射规则的编码直接去掉，宁可回退模板原值也不能写非法变体。"""
        assert convert_wire_protocol_for_executor(
            {"wire_protocol": "anthropic_messages", "context_window": 131072}, "codex"
        ) == {"context_window": 131072}

    def test_claude_keeps_platform_code(self):
        """claude 执行器不消费 wire 协议，保持平台编码透传不误伤。"""
        assert convert_wire_protocol_for_executor({"wire_protocol": "openai_responses"}, "claude") == {
            "wire_protocol": "openai_responses"
        }

    def test_empty_executor_keeps_value(self):
        """执行器未知时保持原值（客户端兜底链路仍可按映射转换）。"""
        assert convert_wire_protocol_for_executor({"wire_protocol": "openai_responses"}, "") == {
            "wire_protocol": "openai_responses"
        }

    def test_empty_config_passthrough(self):
        """空配置原样返回空 dict，不报错。"""
        assert convert_wire_protocol_for_executor(None, "codex") == {}
        assert convert_wire_protocol_for_executor({}, "codex") == {}
