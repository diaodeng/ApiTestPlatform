"""MockHandle 存活 flow 生命周期（LRU + 字节预算）与 Body 展示截断的单元测试。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mitmproxy.http import Response

from services.mitmproxy_service import mock_handle as mock_handle_module
from services.mitmproxy_service.mock_handle import (
    BODY_DISPLAY_LIMIT,
    LIVE_FLOW_MAX_COUNT,
    MockHandle,
)


class _FakeMessage:
    """最小 Message 替身：只提供 raw_content 与 headers。"""

    def __init__(self, content: bytes, content_type: str = ""):
        self.raw_content = content
        self.headers = {"content-type": content_type} if content_type else {}


class _FakeFlow:
    """最小 HTTPFlow 替身：只含 LRU 管理与截断测试所需字段。"""

    def __init__(self, flow_id: str, request_content: bytes = b"", response_content: bytes | None = None):
        self.id = flow_id
        self.request = _FakeMessage(request_content)
        self.response = _FakeMessage(response_content) if response_content is not None else None
        self.metadata: dict = {}


def test_register_and_lru_eviction_by_count():
    """超过条数上限后最早的 flow 被淘汰。"""
    handle = MockHandle()
    small = mock_handle_module.LIVE_FLOW_MAX_COUNT
    mock_handle_module.LIVE_FLOW_MAX_COUNT = 3
    try:
        ids = [f"flow-{i}" for i in range(5)]
        for fid in ids:
            handle._register_live_flow(_FakeFlow(fid))
        assert "flow-0" not in handle._live_flows
        assert "flow-1" not in handle._live_flows
        assert "flow-4" in handle._live_flows
        assert len(handle._live_flows) <= 3
    finally:
        mock_handle_module.LIVE_FLOW_MAX_COUNT = small


def test_lru_eviction_by_bytes_budget():
    """单条超大 flow 超过字节预算时被淘汰，预算总量受控。"""
    handle = MockHandle()
    big = _FakeFlow("big", request_content=b"x" * (mock_handle_module.LIVE_FLOW_MAX_BYTES + 1))
    handle._register_live_flow(big)
    # 超预算记录立即被淘汰（否则独占预算撑爆内存）
    assert "big" not in handle._live_flows
    assert handle._live_flow_total_bytes == 0

    # 多条小 flow 挤压最早记录
    small_bytes = mock_handle_module.LIVE_FLOW_MAX_BYTES // 2 + 1
    handle._register_live_flow(_FakeFlow("a", request_content=b"x" * small_bytes))
    handle._register_live_flow(_FakeFlow("b", request_content=b"x" * small_bytes))
    assert "a" not in handle._live_flows and "b" in handle._live_flows


def test_touch_and_refresh_lru_order():
    """访问与刷新都会刷新 LRU 顺序，避免仍在使用的 flow 被先淘汰。"""
    handle = MockHandle()
    small = mock_handle_module.LIVE_FLOW_MAX_COUNT
    mock_handle_module.LIVE_FLOW_MAX_COUNT = 2
    try:
        handle._register_live_flow(_FakeFlow("a"))
        handle._register_live_flow(_FakeFlow("b"))
        # 访问 a 使其变为最新，再注册 c 应淘汰 b 而非 a
        assert handle._touch_live_flow("a") is not None
        handle._register_live_flow(_FakeFlow("c"))
        assert "a" in handle._live_flows and "b" not in handle._live_flows

        # 响应到达刷新大小：不改变存活状态
        flow_c = handle._touch_live_flow("c")
        flow_c.response = _FakeMessage(b"y" * 10)
        handle._refresh_live_flow_size(flow_c)
        assert handle._live_flow_sizes["c"] >= 10
    finally:
        mock_handle_module.LIVE_FLOW_MAX_COUNT = small


def test_decode_flow_body_after_eviction_returns_none():
    """被 LRU 淘汰的 flow 不再支持重解码（查看完整 Body 提示过期）。"""
    handle = MockHandle()
    small = mock_handle_module.LIVE_FLOW_MAX_COUNT
    mock_handle_module.LIVE_FLOW_MAX_COUNT = 1
    try:
        handle._register_live_flow(_FakeFlow("old", response_content=b"hello"))
        handle._register_live_flow(_FakeFlow("new", response_content=b"world"))
        assert handle.decode_flow_body("old", "response", "auto") is None
        assert handle.decode_flow_body("new", "response", "auto") is not None
    finally:
        mock_handle_module.LIVE_FLOW_MAX_COUNT = small


def test_decode_flow_body_auto_encoding():
    """decode_flow_body 支持 auto 编码：按内容自动推断（GBK 无声明兜底）。"""
    handle = MockHandle()
    flow = _FakeFlow("auto-1", response_content="中文响应".encode("gbk"))
    # GBK 兜底链路要求文本类 Content-Type（与 _format_content 自动链口径一致）
    flow.response.headers = {"content-type": "text/html"}
    handle._register_live_flow(flow)
    result = handle.decode_flow_body("auto-1", "response", "auto")
    assert result is not None
    assert result["body"] == "中文响应"
    assert result["encoding"] == "gb18030"

    # 空串等价 auto
    result2 = handle.decode_flow_body("auto-1", "response", "")
    assert result2 is not None and result2["body"] == "中文响应"


def test_body_display_limit_truncation_flags():
    """超上限的 Body 展示文本被截断并打标记，完整解码链不受影响。"""
    handle = MockHandle()
    big_text = "x" * (BODY_DISPLAY_LIMIT + 100)
    assert len(big_text) > BODY_DISPLAY_LIMIT
    # 模拟 _update_response_item 的截断口径
    body, _ = handle._format_content(big_text.encode("utf-8"), "text/plain")
    truncated = len(body) > BODY_DISPLAY_LIMIT
    if truncated:
        body = body[:BODY_DISPLAY_LIMIT]
    assert truncated is True
    assert len(body) == BODY_DISPLAY_LIMIT

    # 小 Body 不截断
    small_body, _ = handle._format_content("短内容".encode(), "text/plain")
    assert len(small_body) < BODY_DISPLAY_LIMIT


def test_live_flow_count_constant_reasonable():
    """常量约定锁定：条数上限与字节预算防止会话级内存积压。"""
    assert LIVE_FLOW_MAX_COUNT >= 50
    assert mock_handle_module.LIVE_FLOW_MAX_BYTES >= 64 * 1024 * 1024


def test_real_flow_registered_via_request_payload():
    """真实 mitmproxy Response 构造的 flow 走注册-取回链路（回归 test_mitm_body_encoding 同款场景）。"""
    handle = MockHandle()
    response = Response.make(200, "中文响应内容".encode("gbk"), {"Content-Type": "text/html"})

    class _FakeRequest:
        id = "real-1"
        raw_content = b""

    class _FakeFlow:
        id = "real-1"
        request = _FakeRequest()
        response = None

    fake_flow = _FakeFlow()
    fake_flow.response = response
    handle._register_live_flow(fake_flow)  # type: ignore[arg-type]
    result = handle.decode_flow_body("real-1", "response", "gb18030")
    assert result is not None
    assert result["body"] == "中文响应内容"
