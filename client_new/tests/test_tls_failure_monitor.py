"""TLS 握手失败监控（TlsFailureMonitor）的单元测试。"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mitmproxy import tls

from models.mitmproxy_common import FlowItem
from services.mitmproxy_service.tls_failure_monitor import (
    TLS_ERROR_DISPLAY_LIMIT,
    TlsFailureMonitor,
)


class _FakeConn:
    """模拟 mitmproxy connection.Connection 的最小字段面。"""

    def __init__(self, host: str = "pinned.example.com", port: int = 443,
                 sni: str = "pinned.example.com", error: str = ""):

        self.id = "conn-fake-1"
        self.address = (host, port)
        self.sni = sni
        self.error = error


def _tls_data(conn: _FakeConn) -> tls.TlsData:
    """构造 TlsData：context 用最小 Client+Options 组装（monitor 不读 context 内容）。"""
    from mitmproxy import connection
    from mitmproxy.options import Options
    from mitmproxy.proxy import context as proxy_context

    client = connection.Client(peername=("127.0.0.1", 12345), sockname=("127.0.0.1", 9080))
    ctx = proxy_context.Context(client, Options())
    return tls.TlsData(conn=conn, context=ctx)


def _monitor(events: list) -> TlsFailureMonitor:
    return TlsFailureMonitor(flow_dispatcher=lambda t, i: events.append((t, i)))


class TestTlsFailedClient:
    """客户端侧握手失败：占位行字段面与投递。"""

    def test_creates_failed_item(self):
        events: list = []
        conn = _FakeConn(error="The client may not trust the proxy's certificate")
        _monitor(events).tls_failed_client(_tls_data(conn))
        assert len(events) == 1
        event_type, item = events[0]
        assert event_type == "update"
        assert isinstance(item, FlowItem)
        assert item.is_tls_failed is True
        assert item.method == "TLS"
        assert item.status_code == 0
        assert item.request_host == "pinned.example.com"
        assert item.request_port == 443
        assert "客户端侧" in item.response_body
        assert "not trust" in item.response_body

    def test_sni_preferred_over_ip(self):
        """有 SNI 时展示 SNI 而非裸地址。"""
        events: list = []
        conn = _FakeConn(host="1.2.3.4", sni="api.example.com", error="handshake failed")
        _monitor(events).tls_failed_client(_tls_data(conn))
        assert events[0][1].request_host == "api.example.com"

    def test_missing_sni_falls_back_to_address(self):
        """SNI 缺失（如非 TLS 流量误入）回落 address host。"""
        events: list = []
        conn = _FakeConn(host="1.2.3.4", sni="", error="handshake failed")
        _monitor(events).tls_failed_client(_tls_data(conn))
        assert events[0][1].request_host == "1.2.3.4"


class TestTlsFailedServer:
    """上游侧握手失败：阶段文案区分。"""

    def test_server_stage_text(self):
        events: list = []
        conn = _FakeConn(error="certificate verify failed")
        _monitor(events).tls_failed_server(_tls_data(conn))
        item = events[0][1]
        assert "上游侧" in item.response_body
        assert item.is_tls_failed is True


class TestErrorTextEdgeCases:
    """错误文本边界：空文本兜底、超长截断。"""

    def test_empty_error_fallback(self):
        events: list = []
        conn = _FakeConn(error="")
        _monitor(events).tls_failed_client(_tls_data(conn))
        assert "未知原因" in events[0][1].response_body

    def test_long_error_truncated(self):
        events: list = []
        conn = _FakeConn(error="x" * (TLS_ERROR_DISPLAY_LIMIT + 100))
        _monitor(events).tls_failed_client(_tls_data(conn))
        body = events[0][1].response_body
        assert len(body) < TLS_ERROR_DISPLAY_LIMIT + 100
        assert body.endswith("…")
