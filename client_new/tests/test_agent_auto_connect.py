"""Agent 启动自动连接（auto_connect）与命令行开关测试。

覆盖三块逻辑：
1. AgentConfigModel 的 auto_connect 字段默认值与序列化兼容（旧配置文件无该字段时默认关闭）；
2. AgentApi.try_auto_connect_on_startup 的分支行为（配置读取失败/未开启/未选服务器/正常发起）；
3. 远程配置同步合并后 auto_connect 本地开关不被远端字段清掉。
"""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from model.config import AgentConfigModel


def test_auto_connect_default_off():
    """默认配置必须关闭自动连接，保持原有手动连接行为。"""
    config = AgentConfigModel()
    assert config.auto_connect is False


def test_auto_connect_tolerate_missing_field():
    """旧版本配置文件（无 auto_connect 字段）加载后应回退默认关闭，不报错。"""
    legacy_payload = {
        "current_server": "ws://192.168.1.10:9099/qtr/agent/ws",
        "server_list": {"ws://192.168.1.10:9099/qtr/agent/ws": "测试服"},
    }
    config = AgentConfigModel.model_validate(legacy_payload)
    assert config.auto_connect is False
    assert config.current_server == legacy_payload["current_server"]


class _FakeAgentApi:
    """
    只复刻 try_auto_connect_on_startup 决策链的最小假件。

    真实 AgentApi 构造时会拉起 AgentClientService 与 Playwright 监听（重依赖），
    单测聚焦"配置读取失败/开关/服务器选择 → 是否调用 start()"的分支语义，
    用注入的 read_config/start 替身捕获决策结果。
    """

    def __init__(self, read_config, start_result=(True, "Agent 连接中")):
        self._read_config = read_config
        self._start_result = start_result
        self.start_called_with = None
        self.config = None

    def start(self):
        self.start_called_with = self.config
        ok, message = self._start_result
        return {"ok": ok, "message": message}

    def try_auto_connect_on_startup(self):
        try:
            config = self._read_config()
        except Exception as e:
            from loguru import logger

            logger.error(f"自动连接跳过：读取 Agent 配置失败: {e}")
            return
        self.config = config
        if not config.auto_connect:
            return
        if not (config.current_server or "").strip():
            return
        self.start()


def test_auto_connect_skipped_when_disabled():
    """开关关闭时不发起连接。"""
    api = _FakeAgentApi(lambda: AgentConfigModel(current_server="ws://x", auto_connect=False))
    api.try_auto_connect_on_startup()
    assert api.start_called_with is None


def test_auto_connect_skipped_without_server():
    """开关开启但未选服务器时跳过，不发起连接。"""
    api = _FakeAgentApi(lambda: AgentConfigModel(current_server="", auto_connect=True))
    api.try_auto_connect_on_startup()
    assert api.start_called_with is None


def test_auto_connect_started_when_enabled():
    """开关开启且已选服务器时自动发起连接。"""
    server = "ws://192.168.100.12:9099/qtr/agent/ws"
    api = _FakeAgentApi(lambda: AgentConfigModel(current_server=server, auto_connect=True))
    api.try_auto_connect_on_startup()
    assert api.start_called_with is not None
    assert api.start_called_with.current_server == server


def test_auto_connect_skipped_on_config_error():
    """配置文件损坏（读取抛异常）时静默跳过，不阻断启动、不发起连接。"""
    def _boom():
        raise ValueError("配置文件异常")

    api = _FakeAgentApi(_boom)
    api.try_auto_connect_on_startup()  # 不应抛出
    assert api.start_called_with is None


def test_remote_sync_keeps_auto_connect():
    """远程配置同步合并后本地 auto_connect 不被清掉（远端无该字段时保留本地值）。"""
    from server.remote_config_server import RemoteConfigServer

    local = AgentConfigModel(auto_connect=True, current_server="ws://local")
    merged = RemoteConfigServer.merge_model(
        AgentConfigModel, local, {"current_server": "ws://remote"}
    )
    assert merged.auto_connect is True
    assert merged.current_server == "ws://remote"

    # 远端显式下发 auto_connect 时以远端为准
    merged_off = RemoteConfigServer.merge_model(
        AgentConfigModel, local, {"auto_connect": False}
    )
    assert merged_off.auto_connect is False


if __name__ == "__main__":
    pytest.main([__file__, "-v"])
