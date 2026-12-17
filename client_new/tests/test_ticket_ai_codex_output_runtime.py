"""任务级 Codex 输出代理 runtime 集成测试，不启动真实监听或访问模型。"""
from __future__ import annotations

import tomllib
from types import SimpleNamespace

import pytest

from services import ticket_ai_codex_output_runtime as runtime_module
from services.ticket_ai_codex_output_runtime import TicketAiCodexOutputRuntime
from services.ticket_ai_output_proxy_service import TicketAiOutputProxyError


_CONFIG = '''# 测试配置；仅活动 Provider 可以改写
model_provider = "active"
wire_api = "responses"
[model_providers.active]
name = "Active mock"
base_url = "https://active.example.invalid/v1"
wire_api = "responses"
[model_providers.inactive]
name = "Inactive mock"
base_url = "https://inactive.example.invalid/v1"
wire_api = "responses"
[mcp_servers.local_test]
url = "https://mcp.example.invalid/rpc"
'''


@pytest.fixture
def runtime_case(tmp_path, monkeypatch):
    """所有配置位于 pytest 临时目录，代理替身不绑定端口也不访问上游。"""
    config_file = tmp_path / "config.toml"
    config_file.write_text(_CONFIG, encoding="utf-8")
    captured = SimpleNamespace(instances=[], events=[], failure=None)
    original_should_enable = runtime_module.TicketAiOutputProxyService.should_enable

    class Proxy:
        """记录 runtime 生命周期和实际选中的固定上游。"""
        should_enable = staticmethod(original_should_enable)

        def __init__(self, upstream_base_url, max_output_tokens):
            self.upstream = upstream_base_url
            self.limit = max_output_tokens
            self.base_url = "http://127.0.0.1:12345/test-task-secret"
            captured.instances.append(self)

        def start(self):
            captured.events.append("start")
            return self

        def raise_if_failed(self):
            captured.events.append("check")
            if captured.failure is not None:
                raise captured.failure

        def close(self):
            captured.events.append("close")

    monkeypatch.setattr(runtime_module, "TicketAiOutputProxyService", Proxy)
    captured.config_file = config_file
    captured.home = tmp_path
    return captured


def test_runtime_changes_active_provider_only_and_restores_exact_config(runtime_case):
    """活动 base 指向代理，其他 Provider/MCP 保持原值，close 完整恢复原始文本。"""
    original = runtime_case.config_file.read_text(encoding="utf-8")
    runtime = TicketAiCodexOutputRuntime(runtime_case.home, {"max_output_tokens": 789, "wire_protocol": "openai_responses"})
    runtime.start()
    config = tomllib.loads(runtime_case.config_file.read_text(encoding="utf-8"))
    assert config["model_providers"]["active"]["base_url"] == runtime_case.instances[0].base_url
    assert config["model_providers"]["inactive"]["base_url"] == "https://inactive.example.invalid/v1"
    assert config["mcp_servers"]["local_test"]["url"] == "https://mcp.example.invalid/rpc"
    assert runtime_case.instances[0].upstream == "https://active.example.invalid/v1"
    assert runtime_case.instances[0].limit == 789
    runtime.raise_if_failed()
    runtime.close()
    runtime.close()
    assert runtime_case.config_file.read_text(encoding="utf-8") == original
    assert runtime_case.events == ["start", "check", "close"]


def test_active_chat_protocol_overrides_responses_fallback_and_disables_proxy(runtime_case):
    """实际活动协议为 chat 时，即使顶层或 runtime 是 responses，也不能启用代理。"""
    original = _CONFIG.replace('base_url = "https://active.example.invalid/v1"\nwire_api = "responses"',
                               'base_url = "https://active.example.invalid/v1"\nwire_api = "chat"')
    runtime_case.config_file.write_text(original, encoding="utf-8")
    runtime = TicketAiCodexOutputRuntime(runtime_case.home, {"max_output_tokens": 789, "wire_protocol": "openai_responses"})
    runtime.start()
    runtime.raise_if_failed()
    runtime.close()
    assert runtime_case.instances == []
    assert runtime_case.config_file.read_text(encoding="utf-8") == original


@pytest.mark.parametrize("limit", [None, 0, -1, True, "789"])
def test_disabled_or_invalid_limit_never_reads_or_changes_config(runtime_case, limit):
    """未配置严格正整数上限时，无需存在 Codex 配置，也不创建代理。"""
    runtime_case.config_file.unlink()
    runtime = TicketAiCodexOutputRuntime(runtime_case.home, {"max_output_tokens": limit})
    runtime.start()
    runtime.close()
    assert runtime_case.instances == []
    assert not runtime_case.config_file.exists()


@pytest.mark.parametrize("config", [
    'model_provider = "active"\n[model_providers.active]\nwire_api = "responses"\n',
    'model_provider = "active"\n[model_providers.active]\nbase_url = ""\nwire_api = "responses"\n',
    'wire_api = "responses"\n',
])
def test_missing_explicit_upstream_fails_instead_of_direct_connection(runtime_case, config):
    """缺少活动 Provider 或非空 base 时，输出限制不能静默回退为直连。"""
    runtime_case.config_file.write_text(config, encoding="utf-8")
    runtime = TicketAiCodexOutputRuntime(runtime_case.home, {"max_output_tokens": 789})
    with pytest.raises(TicketAiOutputProxyError) as caught:
        runtime.start()
    assert caught.value.code == "AI_OUTPUT_LIMIT_PROXY_ERROR"
    assert runtime_case.instances == []
    assert runtime_case.config_file.read_text(encoding="utf-8") == config


def test_quoted_active_provider_section_is_patched_without_touching_other_sections(runtime_case):
    """合法带引号 Provider 节名仍按 TOML 实际活动值定位。"""
    original = _CONFIG.replace("[model_providers.active]", '[model_providers."active"]')
    runtime_case.config_file.write_text(original, encoding="utf-8")
    runtime = TicketAiCodexOutputRuntime(runtime_case.home, {"max_output_tokens": 21})
    runtime.start()
    patched = tomllib.loads(runtime_case.config_file.read_text(encoding="utf-8"))
    assert patched["model_providers"]["active"]["base_url"] == runtime_case.instances[0].base_url
    runtime.close()
    assert runtime_case.config_file.read_text(encoding="utf-8") == original


def test_runtime_propagates_proxy_error_and_still_restores_config(runtime_case):
    """运行中传输错误通过专用异常公开，finally 关闭仍能恢复配置。"""
    runtime_case.failure = TicketAiOutputProxyError("测试上游不可用")
    runtime = TicketAiCodexOutputRuntime(runtime_case.home, {"max_output_tokens": 21})
    runtime.start()
    try:
        with pytest.raises(TicketAiOutputProxyError) as caught:
            runtime.raise_if_failed()
        assert caught.value.code == "AI_OUTPUT_LIMIT_PROXY_ERROR"
    finally:
        runtime.close()
    assert runtime_case.config_file.read_text(encoding="utf-8") == _CONFIG
    assert runtime_case.events == ["start", "check", "close"]
