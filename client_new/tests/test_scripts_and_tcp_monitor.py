"""自定义脚本列表与直通可见性（TCP 占位）的单元测试。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mitmproxy.test import tflow

from model.config import MitmProxyConfigModel, ScriptEntryModel
from services.mitmproxy_service.helper_process import HelperRuntime
from services.mitmproxy_service.runtime_config import RuntimeConfig
from services.mitmproxy_service.tcp_monitor import TCP_MESSAGE_LIMIT, TcpMonitor


class _FakeItem:
    is_tcp = False
    size = 0
    response_body = ""
    response_content_type = ""


class _FakeTcp:
    def __init__(self):
        self.messages: list = []


class _FakeMessage:
    def __init__(self, content: bytes):
        self.content = content


class _FakeFlow:
    def __init__(self, flow_id: str = "tcp-1", host: str = "pinned.example.com"):
        self.id = flow_id
        self.request = type("R", (), {"host": host, "port": 443})()
        self.metadata: dict = {}
        self.tcp = _FakeTcp()


def _config(**overrides) -> MitmProxyConfigModel:
    config = MitmProxyConfigModel(passthrough_enabled=True, passthrough_domains="pinned.example.com")
    for key, value in overrides.items():
        setattr(config, key, value)
    return config


class TestScriptsOption:
    """scripts 选项集：仅启用条目进入，路径原样传递。"""

    def test_scripts_from_enabled_entries(self):
        config = _config(script_entries=[
            ScriptEntryModel(id="1", path="D:/s/a.py", remark="加头", enabled=True),
            ScriptEntryModel(id="2", path="D:/s/b.py", remark="停用", enabled=False),
        ])
        updates = HelperRuntime._runtime_options_updates(config)
        assert updates["scripts"] == ["D:/s/a.py"]

    def test_scripts_empty_and_blank_path_skipped(self):
        config = _config(script_entries=[
            ScriptEntryModel(id="1", path="  ", enabled=True),
            ScriptEntryModel(id="2", path="D:/s/c.py", enabled=True),
        ])
        updates = HelperRuntime._runtime_options_updates(config)
        assert updates["scripts"] == ["D:/s/c.py"]

    def test_no_entries(self):
        assert HelperRuntime._runtime_options_updates(_config())["scripts"] == []


class TestPassthroughTcpVisibility:
    """直通可见性开关：ignore_hosts 与 tcp_hosts 互斥切换。"""

    def test_default_uses_ignore_hosts(self):
        updates = HelperRuntime._runtime_options_updates(_config())
        assert updates["ignore_hosts"] and not updates["tcp_hosts"]

    def test_visible_uses_tcp_hosts(self):
        updates = HelperRuntime._runtime_options_updates(_config(passthrough_tcp_visible=True))
        assert updates["tcp_hosts"] and not updates["ignore_hosts"]


class TestTcpMonitor:
    """TcpMonitor：占位行/字节累计/上限清理/开关与过滤。"""

    def _monitor(self, events: list) -> TcpMonitor:
        return TcpMonitor(flow_dispatcher=lambda t, i: events.append((t, i)))

    def test_start_creates_placeholder_item(self):
        RuntimeConfig.set(_config(passthrough_tcp_visible=True))
        flow = _FakeFlow()
        events: list = []
        self._monitor(events).tcp_start(flow)
        item = flow.metadata["ui_item"]
        assert item.is_tcp is True
        assert item.method == "TCP"
        assert item.request_host == "pinned.example.com"
        assert events and events[0][0] == "update"
        RuntimeConfig.set(None)

    def test_message_accumulates_and_caps(self):
        RuntimeConfig.set(_config(passthrough_tcp_visible=True))
        flow = _FakeFlow()
        flow.metadata["ui_item"] = _FakeItem()
        monitor = self._monitor([])
        monitor.tcp_start(flow)
        for _ in range(TCP_MESSAGE_LIMIT + 10):
            flow.tcp.messages.append(_FakeMessage(b"x" * 10))
            monitor.tcp_message(flow)
        item = flow.metadata["ui_item"]
        assert item.size == (TCP_MESSAGE_LIMIT + 10) * 10  # 字节累计不受上限影响
        assert len(flow.tcp.messages) == TCP_MESSAGE_LIMIT  # 最早记录被清理
        assert "TLS 密文透传" in item.response_body
        RuntimeConfig.set(None)

    def test_disabled_or_invisible_noop(self):
        RuntimeConfig.set(_config())  # 可见性关
        flow = _FakeFlow()
        flow.metadata["ui_item"] = _FakeItem()
        events: list = []
        self._monitor(events).tcp_start(flow)
        assert events == []
        assert flow.metadata["ui_item"].is_tcp is False
        RuntimeConfig.set(None)

    def test_flow_filtered_host_not_recorded(self):
        """流量过滤 host 规则命中的 TCP 连接不记录。"""
        RuntimeConfig.set(_config(
            passthrough_tcp_visible=True,
            flow_filter_enabled=True,
            flow_filter_pattern="pinned.example.com",
        ))
        flow = _FakeFlow(host="pinned.example.com")
        events: list = []
        self._monitor(events).tcp_start(flow)
        assert events == []
        assert "ui_item" not in flow.metadata
        RuntimeConfig.set(None)
