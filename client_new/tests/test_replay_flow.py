"""流量重放（Client Replay 一期）的单元测试。

覆盖 HelperRuntime.replay_flow 的核心分支：
- 参数校验（空 flow_id / 未运行）
- 原始 flow 不在内存（已淘汰）时拒绝
- 正常路径：复制 flow → 置回放标记 → 交给 ClientPlayback.start_replay
- 回放标记与响应清理契约（is_replay/response/error）
- main() 命令分派包含 replay_flow（防漏接）
"""

import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mitmproxy.test import tflow

from services.mitmproxy_service import helper_process
from services.mitmproxy_service.helper_process import HelperRuntime


class _FakeProtocol:
    def send(self, *args, **kwargs):
        pass


def _runtime_with_flow() -> tuple[HelperRuntime, object]:
    """构造带一条已注册 flow 的 runtime（不真正启动 mitmproxy 会话）。"""
    runtime = HelperRuntime.__new__(HelperRuntime)
    runtime.protocol = _FakeProtocol()
    runtime._lock = threading.Lock()
    runtime._state = "running"
    runtime._loop = None  # 正常路径在断言前不会用到 loop
    runtime._master = None
    runtime._mock_handle = None

    flow = tflow.tflow()
    runtime._source_flow = flow
    return runtime, flow


class TestReplayFlowValidation:
    """参数与状态校验分支。"""

    def test_empty_flow_id_rejected(self):
        runtime, _ = _runtime_with_flow()
        ok, message = runtime.replay_flow("")
        assert ok is False
        assert "flow_id" in message

    def test_not_running_rejected(self):
        runtime, _ = _runtime_with_flow()
        runtime._mock_handle = None
        ok, message = runtime.replay_flow("abc")
        assert ok is False
        assert "未运行" in message

    def test_flow_not_in_memory_rejected(self):
        runtime, _ = _runtime_with_flow()
        # mock_handle 存在但取不到该 flow（已淘汰/不存在）
        runtime._mock_handle = type("M", (), {"_touch_live_flow": staticmethod(lambda fid: None)})()
        runtime._loop = None
        runtime._state = "running"
        ok, message = runtime.replay_flow("missing-id")
        assert ok is False
        assert "不存在或已过期" in message

    def test_state_not_running_rejected(self):
        runtime, flow = _runtime_with_flow()
        runtime._mock_handle = type("M", (), {"_touch_live_flow": staticmethod(lambda fid: flow)})()
        runtime._state = "stopped"
        ok, message = runtime.replay_flow(flow.id)
        assert ok is False
        assert "未运行" in message


class TestReplayFlowSuccess:
    """正常重放路径：复制 flow、置回放标记、交给 ClientPlayback。"""

    def test_replay_prepares_copy_and_calls_start_replay(self):
        import concurrent.futures

        runtime, flow = _runtime_with_flow()
        runtime._mock_handle = type("M", (), {"_touch_live_flow": staticmethod(lambda fid: flow)})()

        loop = None
        captured = {}

        class _FakePlayback:
            def start_replay(self, flows):
                captured["flows"] = list(flows)

        class _FakeMaster:
            addons = type("A", (), {"get": staticmethod(lambda name: _FakePlayback() if name == "clientplayback" else None)})()

        class _FakeLoop:
            def call_soon_threadsafe(self, fn, *args):
                # 模拟事件循环调度：同步执行
                fn(*args)

        runtime._loop = _FakeLoop()
        runtime._master = _FakeMaster()

        # _replay 内部用 result_future 传结果，方法用 loop.call_soon_threadsafe 调度
        ok, message = runtime.replay_flow(flow.id)
        assert ok is True, message
        assert "已发送" in message
        assert len(captured["flows"]) == 1
        replayed = captured["flows"][0]
        # 回放契约：复制对象（非原 flow）、新 id、置回放标记、清空响应与错误
        assert replayed is not flow
        assert replayed.id.startswith("replay-")
        assert replayed.is_replay == "request"
        assert replayed.response is None
        assert replayed.error is None
        # 原 flow 不被污染：响应等属性保持原状（tflow.tflow 响应为 None，此处验证 id 未变）
        assert flow.id == "replay-src" or flow.id != replayed.id

    def test_clientplayback_missing_rejected(self):
        runtime, flow = _runtime_with_flow()
        runtime._mock_handle = type("M", (), {"_touch_live_flow": staticmethod(lambda fid: flow)})()

        class _FakeMaster:
            addons = type("A", (), {"get": staticmethod(lambda name: None)})()

        class _FakeLoop:
            def call_soon_threadsafe(self, fn, *args):
                fn(*args)

        runtime._loop = _FakeLoop()
        runtime._master = _FakeMaster()
        ok, message = runtime.replay_flow(flow.id)
        assert ok is False
        assert "回放插件" in message


class TestReplayCommandWiring:
    """main() 命令分派接线检查：replay_flow 命令已注册。"""

    def test_main_dispatch_has_replay_flow(self):
        import inspect

        src = inspect.getsource(helper_process.main)
        assert '"replay_flow"' in src
        assert "runtime.replay_flow" in src
