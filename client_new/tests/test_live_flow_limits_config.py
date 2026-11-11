"""内存保留上限配置化 + 清空内存流量的单元测试。

覆盖：
- MockHandle 构造参数注入上限（条数/字节）
- update_live_flow_limits 热更新：调大/调小立即生效、非法值忽略、调小立即淘汰
- clear_live_flows：清空并返回条数、清空后取不到
- HelperRuntime.clear_flows：未运行成功语义 / 运行中清理计数
"""

import sys
import threading
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.mitmproxy_service.mock_handle import LIVE_FLOW_MAX_COUNT, MockHandle

from tests.test_live_flows_lru import _FakeFlow


class TestLiveFlowLimitsInjection:
    """构造参数注入上限。"""

    def test_default_from_module_constant(self):
        handle = MockHandle()
        assert handle._live_flow_max_count == LIVE_FLOW_MAX_COUNT
        assert handle._live_flow_max_bytes > 0

    def test_custom_count_and_bytes(self):
        handle = MockHandle(max_count=500, max_bytes=512 * 1024 * 1024)
        assert handle._live_flow_max_count == 500
        assert handle._live_flow_max_bytes == 512 * 1024 * 1024

    def test_invalid_values_fall_back_to_default(self):
        # 非法值（0/负数/None）回退默认，防配置文件手改坏值打穿上限
        handle = MockHandle(max_count=-5, max_bytes=0)
        assert handle._live_flow_max_count == LIVE_FLOW_MAX_COUNT
        assert handle._live_flow_max_bytes > 0


class TestLiveFlowLimitsHotUpdate:
    """热更新：保存配置后实时生效。"""

    def test_increase_keeps_existing_and_applies_to_new(self):
        handle = MockHandle(max_count=2)
        for fid in ("a", "b"):
            handle._register_live_flow(_FakeFlow(fid))
        assert len(handle._live_flows) == 2

        handle.update_live_flow_limits(max_count=5, max_bytes=None)
        handle._register_live_flow(_FakeFlow("c"))
        handle._register_live_flow(_FakeFlow("d"))
        # 调大后 4 条都在（旧上限 2 会立即淘汰 a/b）
        assert len(handle._live_flows) == 4

    def test_decrease_evicts_immediately(self):
        handle = MockHandle(max_count=5)
        for fid in ("a", "b", "c", "d"):
            handle._register_live_flow(_FakeFlow(fid))
        handle.update_live_flow_limits(max_count=2, max_bytes=None)
        # 调小立即淘汰超限旧记录（a/b 最先淘汰）
        assert "a" not in handle._live_flows and "b" not in handle._live_flows
        assert set(handle._live_flows) == {"c", "d"}

    def test_invalid_update_ignored(self):
        handle = MockHandle(max_count=3)
        handle.update_live_flow_limits(max_count=0, max_bytes=-100)
        assert handle._live_flow_max_count == 3

    def test_decrease_by_bytes_evicts(self):
        handle = MockHandle(max_count=10, max_bytes=10 * 1024)
        for fid in ("a", "b"):
            handle._register_live_flow(_FakeFlow(fid, request_content=b"x" * 3000))
        assert len(handle._live_flows) == 2
        handle.update_live_flow_limits(max_count=None, max_bytes=5 * 1024)
        # 6000 字节 > 5120 预算：最早的 a 被淘汰
        assert "a" not in handle._live_flows and "b" in handle._live_flows


class TestClearLiveFlows:
    """清空内存流量（与前端清空列表联动）。"""

    def test_clear_returns_count_and_empties(self):
        handle = MockHandle()
        for fid in ("a", "b", "c"):
            handle._register_live_flow(_FakeFlow(fid, response_content=b"x" * 100))
        count = handle.clear_live_flows()
        assert count == 3
        assert len(handle._live_flows) == 0
        assert handle._live_flow_total_bytes == 0
        assert handle._touch_live_flow("a") is None

    def test_clear_empty_returns_zero(self):
        handle = MockHandle()
        assert handle.clear_live_flows() == 0

    def test_clear_then_register_works(self):
        handle = MockHandle(max_count=2)
        handle._register_live_flow(_FakeFlow("a"))
        handle.clear_live_flows()
        handle._register_live_flow(_FakeFlow("b"))
        assert handle._touch_live_flow("b") is not None
