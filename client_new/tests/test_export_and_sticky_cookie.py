"""导出流量（Export）与粘性 Cookie（StickyCookie）的单元测试。

覆盖：
- HelperRuntime.export_flow：格式校验/流量淘汰/五种格式真实生成（mitmproxy Export 函数）
- _runtime_options_updates 的 stickycookie 三态（关/开无表达式/开有表达式）
- main() 命令接线
"""

import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mitmproxy.http import Response
from mitmproxy.test import tflow

from model.config import MitmProxyConfigModel
from services.mitmproxy_service import helper_process
from services.mitmproxy_service.helper_process import HelperRuntime


def _config(**overrides) -> MitmProxyConfigModel:
    config = MitmProxyConfigModel()
    for key, value in overrides.items():
        setattr(config, key, value)
    return config


class TestStickyCookieOption:
    """stickycookie 选项集：开关与表达式组合的三态契约。"""

    def test_enabled_with_filter(self):
        updates = HelperRuntime._runtime_options_updates(
            _config(sticky_cookie_enabled=True, sticky_cookie_filter="~d api.example.com")
        )
        assert updates["stickycookie"] == "~d api.example.com"

    def test_disabled_returns_none(self):
        updates = HelperRuntime._runtime_options_updates(
            _config(sticky_cookie_enabled=False, sticky_cookie_filter="~d api.example.com")
        )
        assert updates["stickycookie"] is None

    def test_enabled_empty_filter_is_none(self):
        # 开关开但表达式空：不下发（mitmproxy None=关闭语义，空串会报 OptionsError）
        updates = HelperRuntime._runtime_options_updates(
            _config(sticky_cookie_enabled=True, sticky_cookie_filter="  ")
        )
        assert updates["stickycookie"] is None

    def test_default_off(self):
        updates = HelperRuntime._runtime_options_updates(_config())
        assert updates["stickycookie"] is None


class _FakeProtocol:
    def send(self, *args, **kwargs):
        pass


class _FakeExportAddon:
    """Export addon 替身：契约对齐真实 addon 的命令方法 export_str(format, flow)。"""

    def export_str(self, fmt, flow):
        from mitmproxy.addons import export as export_mod
        fn = export_mod.curl_command if fmt == "curl" else export_mod.httpie_command
        return fn(flow)


class _FakeAddons:
    def __init__(self, addon):
        self._addon = addon

    def get(self, name):
        return self._addon if name == "export" else None


class _FakeMaster:
    def __init__(self):
        self.addons = _FakeAddons(_FakeExportAddon())


def _runtime_with_flow(flow, with_master: bool = False) -> HelperRuntime:
    runtime = HelperRuntime.__new__(HelperRuntime)
    runtime.protocol = _FakeProtocol()
    runtime._lock = threading.Lock()
    runtime._state = "running"
    runtime._loop = None
    runtime._master = _FakeMaster() if with_master else None
    runtime._mock_handle = type(
        "M", (), {"_touch_live_flow": staticmethod(lambda fid: flow)}
    )()
    return runtime


class TestExportFlow:
    """导出流量：格式分发与真实生成。"""

    def test_empty_flow_id_rejected(self):
        runtime = _runtime_with_flow(tflow.tflow())
        ok, message = runtime.export_flow("", "curl")
        assert ok is False
        assert "flow_id" in message

    def test_unsupported_format_rejected(self):
        runtime = _runtime_with_flow(tflow.tflow())
        ok, message = runtime.export_flow("abc", "locust")
        assert ok is False
        assert "不支持的导出格式" in message

    def test_flow_expired_rejected(self):
        runtime = _runtime_with_flow(tflow.tflow())
        runtime._mock_handle = type("M", (), {"_touch_live_flow": staticmethod(lambda fid: None)})()
        ok, message = runtime.export_flow("missing", "curl")
        assert ok is False
        assert "不存在或已过期" in message

    def test_curl_export_contains_method_and_url(self):
        import asyncio

        from mitmproxy.options import Options
        from mitmproxy.master import Master
        from mitmproxy.addons.export import Export

        flow = tflow.tflow()
        runtime = _runtime_with_flow(flow, with_master=True)
        # curl/httpie 依赖 ctx.options：真实装载 Export addon 后走 export_str 命令方法
        async def _run():
            o = Options()
            m = Master(o)
            m.addons.add(Export())
            runtime._master = m  # 必须指向真实 Master：验证真实 Export 实例而非替身
            return runtime.export_flow(flow.id, "curl")
        ok, text = asyncio.run(_run())
        assert ok is True
        assert "curl" in text.lower()
        assert flow.request.method in text or flow.request.host in text

    def test_httpie_export(self):
        import asyncio

        from mitmproxy.options import Options
        from mitmproxy.master import Master
        from mitmproxy.addons.export import Export

        flow = tflow.tflow()
        runtime = _runtime_with_flow(flow, with_master=True)

        async def _run():
            o = Options()
            m = Master(o)
            m.addons.add(Export())
            runtime._master = m
            return runtime.export_flow(flow.id, "httpie")
        ok, text = asyncio.run(_run())
        assert ok is True
        assert "http" in text.lower()

    def test_raw_request_and_response(self):
        flow = tflow.tflow()
        flow.response = Response.make(200, b'{"ok":1}')
        runtime = _runtime_with_flow(flow)
        ok, text = runtime.export_flow(flow.id, "raw_request")
        assert ok is True
        assert flow.request.method in text
        ok, text = runtime.export_flow(flow.id, "raw_response")
        assert ok is True
        assert "200" in text

    def test_raw_contains_both_parts(self):
        flow = tflow.tflow()
        flow.response = Response.make(200, b"hello")
        runtime = _runtime_with_flow(flow)
        ok, text = runtime.export_flow(flow.id, "raw")
        assert ok is True
        # 完整报文 = 请求头 + \r\n\r\n 分隔 + 响应头
        assert flow.request.method in text
        assert "200" in text


class TestExportCommandWiring:
    def test_main_dispatch_has_export_flow(self):
        import inspect

        src = inspect.getsource(helper_process.main)
        assert '"export_flow"' in src
        assert "runtime.export_flow" in src
