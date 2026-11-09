"""流量文件录制与文件回放（Client Replay 二期）的单元测试。

覆盖：
- _runtime_options_updates 的 save_stream_file 三态（开+有路径/关/开但路径空）
- HelperRuntime.replay_file 的校验分支（空路径/文件不存在/未运行）
- 文件回放正常路径：读文件 → 过滤非 HTTP → 置回放标记 → start_replay
- 全部不可回放时的提示
- main() 命令分派接线
"""

import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import io as _io
from mitmproxy import io as mitm_io
from mitmproxy.test import tflow

from model.config import MitmProxyConfigModel
from services.mitmproxy_service import helper_process
from services.mitmproxy_service.helper_process import HelperRuntime


def _config(**overrides) -> MitmProxyConfigModel:
    config = MitmProxyConfigModel()
    for key, value in overrides.items():
        setattr(config, key, value)
    return config


class TestSaveStreamFileOption:
    """save_stream_file 选项集：录制开关与路径组合的三态契约。"""

    def test_enabled_with_path(self):
        updates = HelperRuntime._runtime_options_updates(
            _config(record_to_file_enabled=True, record_to_file_path="D:\\r\\a.flows")
        )
        assert updates["save_stream_file"] == "D:\\r\\a.flows"

    def test_disabled_returns_none(self):
        updates = HelperRuntime._runtime_options_updates(
            _config(record_to_file_enabled=False, record_to_file_path="D:\\r\\a.flows")
        )
        assert updates["save_stream_file"] is None

    def test_enabled_without_path_is_none(self):
        # 开关开但路径空：视为未配置不录制（前端已拦截保存，此处为后端兜底口径）
        updates = HelperRuntime._runtime_options_updates(
            _config(record_to_file_enabled=True, record_to_file_path="  ")
        )
        assert updates["save_stream_file"] is None

    def test_default_off(self):
        updates = HelperRuntime._runtime_options_updates(_config())
        assert updates["save_stream_file"] is None


class _FakeProtocol:
    def send(self, *args, **kwargs):
        pass


def _runtime() -> HelperRuntime:
    runtime = HelperRuntime.__new__(HelperRuntime)
    runtime.protocol = _FakeProtocol()
    runtime._lock = threading.Lock()
    runtime._state = "running"
    runtime._loop = None
    runtime._master = None
    runtime._mock_handle = None
    return runtime


def _write_flows_file(tmp_path: Path, flows: list) -> str:
    """把 flows 写成 mitmproxy 录制文件，返回路径。"""
    path = tmp_path / "record.flows"
    with open(path, "wb") as f:
        writer = mitm_io.FlowWriter(f)
        for flow in flows:
            writer.add(flow)
    return str(path)


class _FakePlayback:
    def __init__(self):
        self.started: list = []

    def start_replay(self, flows):
        self.started.append(list(flows))


class _FakeMaster:
    def __init__(self, playback):
        self._playback = playback
        self.addons = type(
            "A", (),
            {"get": staticmethod(lambda name: playback if name == "clientplayback" else None)},
        )()


class _FakeLoop:
    def call_soon_threadsafe(self, fn, *args):
        fn(*args)


class TestReplayFileValidation:
    """文件回放参数与状态校验。"""

    def test_empty_path_rejected(self):
        runtime = _runtime()
        ok, message = runtime.replay_file("")
        assert ok is False
        assert "路径" in message

    def test_missing_file_rejected(self):
        runtime = _runtime()
        ok, message = runtime.replay_file("Z:/not/exist/a.flows")
        assert ok is False
        assert "不存在" in message

    def test_not_running_rejected(self, tmp_path):
        runtime = _runtime()
        runtime._state = "stopped"
        path = _write_flows_file(tmp_path, [tflow.tflow()])
        ok, message = runtime.replay_file(path)
        assert ok is False
        assert "未运行" in message


class TestReplayFileSuccess:
    """文件回放正常路径。"""

    def test_replays_http_flows_with_replay_marks(self, tmp_path):
        runtime = _runtime()
        flow_a = tflow.tflow()
        flow_b = tflow.tflow()
        path = _write_flows_file(tmp_path, [flow_a, flow_b])

        playback = _FakePlayback()
        runtime._loop = _FakeLoop()
        runtime._master = _FakeMaster(playback)

        ok, message = runtime.replay_file(path)
        assert ok is True, message
        assert "2 条" in message
        assert len(playback.started) == 1
        batch = playback.started[0]
        assert len(batch) == 2
        for rf in batch:
            assert rf.is_replay == "request"
            assert rf.response is None
            assert rf.error is None
            # copy() 生成新 id（回放是新流量记录）；请求内容应与文件内 flow 一致
            assert rf.request.url in {flow_a.request.url, flow_b.request.url}

    def test_all_flows_not_replayable(self, tmp_path):
        # 文件里只有 TCP 流量（非 HTTPFlow）：全部跳过后提示无 HTTP 流量
        runtime = _runtime()
        tcp_flow = tflow.ttcpflow() if hasattr(tflow, "ttcpflow") else None
        flows = [tcp_flow] if tcp_flow is not None else []
        path = _write_flows_file(tmp_path, flows)

        playback = _FakePlayback()
        runtime._loop = _FakeLoop()
        runtime._master = _FakeMaster(playback)

        ok, message = runtime.replay_file(path)
        if tcp_flow is None:
            # 当前 mitmproxy 版本测试桩没有 TCP flow 构造器，退化为空文件场景
            ok, message = runtime.replay_file(path)
        assert ok is False
        assert "没有可回放" in message
        assert playback.started == []

    def test_empty_file_rejected(self, tmp_path):
        runtime = _runtime()
        path = _write_flows_file(tmp_path, [])
        playback = _FakePlayback()
        runtime._loop = _FakeLoop()
        runtime._master = _FakeMaster(playback)
        ok, message = runtime.replay_file(path)
        assert ok is False
        assert "没有可回放" in message


class TestReplayFileCommandWiring:
    """main() 命令分派接线检查。"""

    def test_main_dispatch_has_replay_file(self):
        import inspect

        src = inspect.getsource(helper_process.main)
        assert '"replay_file"' in src
        assert "runtime.replay_file" in src
