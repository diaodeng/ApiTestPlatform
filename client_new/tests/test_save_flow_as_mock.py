"""存为 Mock（抓包响应沉淀为本地 Mock 规则）的单元测试。

覆盖：
- 校验分支（空 id / 未运行 / 流量已淘汰 / 响应未到达 / ws / 流式）
- 正常路径：响应字节落盘（明文/解压后）+ 规则 JSON 契约
  （exact 匹配/方法/状态码/Content-Type/附加头去 query 路径/file_path 存在）
- 附加头剔除 content-length/content-encoding 等回放冲突头
- main() 命令接线
"""

import json
import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import gzip
import pytest
from mitmproxy.http import Response
from mitmproxy.test import tflow

from services.mitmproxy_service import helper_process
from services.mitmproxy_service.helper_process import HelperRuntime


class _FakeProtocol:
    def send(self, *args, **kwargs):
        pass


def _runtime_with_flow(flow) -> HelperRuntime:
    runtime = HelperRuntime.__new__(HelperRuntime)
    runtime.protocol = _FakeProtocol()
    runtime._lock = threading.Lock()
    runtime._state = "running"
    runtime._loop = None
    runtime._master = None
    runtime._mock_handle = type(
        "M", (), {"_touch_live_flow": staticmethod(lambda fid: flow)}
    )()
    return runtime


class TestSaveAsMockValidation:
    """参数与状态校验分支。"""

    def test_empty_flow_id_rejected(self):
        runtime = _runtime_with_flow(tflow.tflow())
        ok, message = runtime.save_flow_as_mock("")
        assert ok is False
        assert "flow_id" in message

    def test_not_running_rejected(self):
        runtime = _runtime_with_flow(tflow.tflow())
        runtime._mock_handle = None
        ok, message = runtime.save_flow_as_mock("abc")
        assert ok is False
        assert "未运行" in message

    def test_flow_expired_rejected(self):
        runtime = _runtime_with_flow(tflow.tflow())
        runtime._mock_handle = type("M", (), {"_touch_live_flow": staticmethod(lambda fid: None)})()
        ok, message = runtime.save_flow_as_mock("missing")
        assert ok is False
        assert "不存在或已过期" in message

    def test_response_not_arrived_rejected(self):
        flow = tflow.tflow()
        flow.response = None
        runtime = _runtime_with_flow(flow)
        ok, message = runtime.save_flow_as_mock(flow.id)
        assert ok is False
        assert "尚未到达" in message

    def test_streamed_flow_rejected(self):
        flow = tflow.tflow()
        flow.response = Response.make(200, b"ok")
        flow.metadata["response_streamed"] = True
        runtime = _runtime_with_flow(flow)
        ok, message = runtime.save_flow_as_mock(flow.id)
        assert ok is False
        assert "流式" in message

    def test_websocket_flow_rejected(self):
        flow = tflow.tflow()
        flow.response = Response.make(101)
        flow.websocket = object()  # 非 None 即视为 ws
        runtime = _runtime_with_flow(flow)
        ok, message = runtime.save_flow_as_mock(flow.id)
        assert ok is False
        assert "WebSocket" in message


class TestSaveAsMockSuccess:
    """正常路径：落盘 + 规则契约。"""

    def test_rule_contract_and_file_written(self, tmp_path, monkeypatch):
        body = b'{"code":0,"data":"hello"}'
        flow = tflow.tflow()
        flow.request.path = "/api/detail?id=42"
        flow.request.method = "GET"
        flow.response = Response.make(
            200, body, {"content-type": "application/json", "x-custom": "v1"}
        )
        runtime = _runtime_with_flow(flow)
        # 落盘目录锚定到临时目录（get_client_root_dir 返回 utils/common.py 的上级）
        monkeypatch.setattr(
            helper_process.utils_common, "get_client_root_dir", lambda: tmp_path
        )

        ok, message = runtime.save_flow_as_mock(flow.id)
        assert ok is True, message
        rule = json.loads(message)

        # 规则契约：精确匹配、路径去 query、响应字段承接
        assert rule["match_type"] == "exact"
        assert rule["path"] == "/api/detail"
        assert rule["method"] == "GET"
        assert rule["status_code"] == 200
        assert rule["content_type"] == "application/json"
        assert rule["enabled"] is True
        assert rule["name"].startswith("抓包: ")
        assert "x-custom=v1" in rule["extra_headers"]
        # 回放冲突头不进附加头
        assert "content-length" not in rule["extra_headers"].lower()
        assert "content-encoding" not in rule["extra_headers"].lower()

        # 响应文件已落盘且内容为明文 body
        file_path = Path(rule["file_path"])
        assert file_path.exists()
        assert file_path.read_bytes() == body
        assert file_path.parent.name == "mock_captured"

    def test_gzip_response_saved_as_plain(self, tmp_path, monkeypatch):
        # mitmproxy content getter 自动解压：存盘应为明文（与本地 Mock 回放语义一致）
        plain = b'{"a":1}'
        flow = tflow.tflow()
        flow.response = Response.make(200)
        flow.response.content = gzip.compress(plain)
        flow.response.headers["content-encoding"] = "gzip"
        runtime = _runtime_with_flow(flow)
        monkeypatch.setattr(
            helper_process.utils_common, "get_client_root_dir", lambda: tmp_path
        )

        ok, message = runtime.save_flow_as_mock(flow.id)
        assert ok is True, message
        rule = json.loads(message)
        assert Path(rule["file_path"]).read_bytes() == plain

    def test_query_excluded_from_match_path(self, tmp_path, monkeypatch):
        flow = tflow.tflow()
        flow.request.path = "/a/b?ts=123&flag=x"
        flow.response = Response.make(200, b"ok")
        runtime = _runtime_with_flow(flow)
        monkeypatch.setattr(
            helper_process.utils_common, "get_client_root_dir", lambda: tmp_path
        )
        ok, message = runtime.save_flow_as_mock(flow.id)
        assert ok is True
        assert json.loads(message)["path"] == "/a/b"


class TestSaveAsMockWiring:
    def test_main_dispatch_has_save_flow_as_mock(self):
        import inspect

        src = inspect.getsource(helper_process.main)
        assert '"save_flow_as_mock"' in src
        assert "runtime.save_flow_as_mock" in src
