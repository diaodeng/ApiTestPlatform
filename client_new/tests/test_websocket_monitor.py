"""WebSocket 监控 addon 的单元测试：可见性标记、预览、消息上限、过滤放行。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from model.config import WebsocketMonitorConfigModel
from services.mitmproxy_service.runtime_config import RuntimeConfig
from services.mitmproxy_service.websocket_monitor import (
    PREVIEW_MESSAGE_COUNT,
    WebsocketMonitor,
)


class _FakeWsMessage:
    """最小 WebSocketMessage 替身。"""

    def __init__(self, content: bytes, from_client: bool):
        self.content = content
        self.from_client = from_client


class _FakeWebSocket:
    def __init__(self):
        self.messages: list = []


class _FakeItem:
    """最小 FlowItem 替身（动态属性，预置默认值供未监控场景断言）。"""

    is_websocket = False
    ws_message_count = 0
    size = 0
    response_body = ""
    response_content_type = ""


class _FakeFlow:
    def __init__(self, flow_id: str = "ws-1", filtered: bool = False):
        self.id = flow_id
        self.request = type("R", (), {"path": "/ws/echo", "method": "GET", "pretty_url": "ws://x/ws/echo", "pretty_host": "x"})()
        self.metadata: dict = {"flow_filtered": True} if filtered else {}
        self.websocket = _FakeWebSocket()
        self.metadata.setdefault("ui_item", None)

    def attach_item(self):
        item = _FakeItem()
        self.metadata["ui_item"] = item
        return item


def _make_monitor(events: list) -> WebsocketMonitor:
    return WebsocketMonitor(flow_dispatcher=lambda event_type, item: events.append((event_type, item)))


def test_websocket_start_marks_item():
    """握手完成：复用 ui_item 打 ws 标记并投递 update。"""
    RuntimeConfig.set(type("C", (), {"websocket_monitor": WebsocketMonitorConfigModel()})())
    flow = _FakeFlow()
    item = flow.attach_item()
    events: list = []
    _make_monitor(events).websocket_start(flow)
    assert item.is_websocket is True
    assert item.ws_message_count == 0
    assert events and events[0][0] == "update"
    RuntimeConfig.set(None)


def test_websocket_message_preview_and_count():
    """每帧到达：计数累加、预览保留最近 N 条、size 累计字节。"""
    RuntimeConfig.set(type("C", (), {"websocket_monitor": WebsocketMonitorConfigModel()})())
    flow = _FakeFlow()
    item = flow.attach_item()
    monitor = _make_monitor([])
    monitor.websocket_start(flow)
    for i in range(5):
        flow.websocket.messages.append(_FakeWsMessage(f"msg-{i}".encode(), from_client=True))
        monitor.websocket_message(flow)
    assert item.ws_message_count == 5
    assert item.size == sum(len(f"msg-{i}".encode()) for i in range(5))
    assert "[C] msg-0" in item.response_body and "[C] msg-4" in item.response_body
    # 二进制帧显示占位
    flow.websocket.messages.append(_FakeWsMessage(b"\x00\x01\xff", from_client=False))
    monitor.websocket_message(flow)
    assert "<binary 3 bytes>" in item.response_body
    RuntimeConfig.set(None)


def test_preview_keeps_recent_messages_only():
    """预览只保留最近 PREVIEW_MESSAGE_COUNT 条。"""
    RuntimeConfig.set(type("C", (), {"websocket_monitor": WebsocketMonitorConfigModel()})())
    flow = _FakeFlow()
    item = flow.attach_item()
    monitor = _make_monitor([])
    monitor.websocket_start(flow)
    total = PREVIEW_MESSAGE_COUNT + 10
    for i in range(total):
        flow.websocket.messages.append(_FakeWsMessage(f"m{i}".encode(), from_client=True))
        monitor.websocket_message(flow)
    assert item.ws_message_count == total
    assert f"m{total - 1}" in item.response_body
    assert "m0]" not in item.response_body  # 最早预览行已被裁掉
    RuntimeConfig.set(None)


def test_message_limit_drops_oldest_records():
    """消息条数上限：超限后 flow.websocket.messages 最早的记录被清掉（不影响计数展示）。"""
    RuntimeConfig.set(
        type("C", (), {"websocket_monitor": WebsocketMonitorConfigModel(message_limit=3)})()
    )
    flow = _FakeFlow()
    flow.attach_item()
    monitor = _make_monitor([])
    monitor.websocket_start(flow)
    for i in range(10):
        flow.websocket.messages.append(_FakeWsMessage(f"m{i}".encode(), from_client=True))
        monitor.websocket_message(flow)
    assert len(flow.websocket.messages) == 3
    # 保留的是最近 3 条
    assert flow.websocket.messages[0].content == b"m7"
    RuntimeConfig.set(None)


def test_filtered_flow_not_monitored():
    """流量过滤命中的 ws 连接完全放行：不标记不投递。"""
    RuntimeConfig.set(type("C", (), {"websocket_monitor": WebsocketMonitorConfigModel()})())
    flow = _FakeFlow(filtered=True)
    item = flow.attach_item()
    events: list = []
    monitor = _make_monitor(events)
    monitor.websocket_start(flow)
    flow.websocket.messages.append(_FakeWsMessage(b"hello", from_client=True))
    monitor.websocket_message(flow)
    assert item.is_websocket is False
    assert events == []
    RuntimeConfig.set(None)


def test_disabled_config_not_monitored():
    """监控关闭时所有钩子为空操作。"""
    RuntimeConfig.set(
        type("C", (), {"websocket_monitor": WebsocketMonitorConfigModel(enabled=False)})()
    )
    flow = _FakeFlow()
    item = flow.attach_item()
    events: list = []
    monitor = _make_monitor(events)
    monitor.websocket_start(flow)
    flow.websocket.messages.append(_FakeWsMessage(b"hello", from_client=True))
    monitor.websocket_message(flow)
    assert item.is_websocket is False
    assert events == []
    RuntimeConfig.set(None)


def test_no_config_keeps_old_behavior():
    """旧配置文件无 websocket_monitor 字段：保持旧行为（不监控、不报错）。"""
    RuntimeConfig.set(type("C", (), {})())
    flow = _FakeFlow()
    item = flow.attach_item()
    events: list = []
    _make_monitor(events).websocket_start(flow)
    assert item.is_websocket is False
    assert events == []
    RuntimeConfig.set(None)


def test_format_frame_text_truncation():
    """超长文本帧预览截断并标注总字节。"""
    monitor = WebsocketMonitor()
    text = "x" * 1000
    line = monitor._format_frame_text(_FakeWsMessage(text.encode(), True))
    assert "…（截断，共 1000 字节）" in line
    assert line.startswith("[C]")
