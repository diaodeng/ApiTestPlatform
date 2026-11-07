"""流量过滤记录开关（flow_filter_record）的单元测试。

覆盖语义：
- 关（默认）：过滤命中流量完全静音（不建条目、无事件）；
- 开：命中流量记录到列表（flow_filtered 标记 + 「滤」展示），但跳过
  断点/延迟/Mock 全部后续环节；响应阶段更新展示。
"""

import asyncio
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from mitmproxy.http import Response
from mitmproxy.test import tflow

from model.config import MitmProxyConfigModel
from services.mitmproxy_service.mock_handle import MockHandle
from services.mitmproxy_service.runtime_config import RuntimeConfig


def _make_config(**overrides) -> MitmProxyConfigModel:
    config = MitmProxyConfigModel(
        flow_filter_enabled=True,
        flow_filter_pattern=".png,/static/",
        mock_server="http://127.0.0.1:1",  # 若被探测必然连接失败，用事件数断言兜底
    )
    for key, value in overrides.items():
        setattr(config, key, value)
    return config


def _make_flow(path: str = "/static/logo.png", host: str = "cdn.example.com"):
    flow = tflow.tflow()
    flow.request = flow.request.copy()
    flow.request.url = f"https://{host}{path}"
    flow.response = None
    return flow


def _run(handle: MockHandle, flow, config) -> list:
    events: list = []
    handle._flow_dispatcher = lambda event_type, item: events.append((event_type, item))
    RuntimeConfig.set(config)
    asyncio.run(handle.request(flow))
    RuntimeConfig.set(None)
    return events


def test_record_off_filtered_flow_silent():
    """默认（记录关）：过滤命中流量完全静音——无事件、不注册。"""
    handle = MockHandle()
    flow = _make_flow()
    events = _run(handle, flow, _make_config())
    assert events == []
    assert flow.id not in handle._live_flows
    assert flow.metadata.get("flow_filtered") is True


def test_record_on_filtered_flow_recorded():
    """记录开：命中流量入列表（flow_filtered 标记 + new 事件）。"""
    handle = MockHandle()
    flow = _make_flow()
    config = _make_config(flow_filter_record=True)
    collected: list = []
    handle._flow_dispatcher = lambda event_type, item: collected.append((event_type, item))
    RuntimeConfig.set(config)
    asyncio.run(handle.request(flow))
    RuntimeConfig.set(None)
    assert len(collected) == 1 and collected[0][0] == "new"
    item = collected[0][1]
    assert item.flow_filtered is True
    assert item.request_body  # 记录模式有请求体展示
    assert flow.id in handle._live_flows
    # 响应到达：更新展示
    flow.response = Response.make(200, b"png-bytes", {"Content-Type": "image/png"})
    RuntimeConfig.set(config)
    asyncio.run(handle.response(flow))
    RuntimeConfig.set(None)
    assert collected[-1][0] == "update"
    assert collected[-1][1].status_code == 200


def test_record_on_skips_breakpoint_and_mock():
    """记录开：过滤流量跳过断点与远程 Mock 探测（即使开关全开）。"""
    handle = MockHandle()
    flow = _make_flow()
    config = _make_config(
        flow_filter_record=True,
        breakpoint_enabled=True,
        breakpoint_pattern="/static/",
        is_mock=True,
    )
    collected: list = []
    handle._flow_dispatcher = lambda event_type, item: collected.append((event_type, item))
    RuntimeConfig.set(config)
    asyncio.run(handle.request(flow))
    RuntimeConfig.set(None)
    assert len(collected) == 1  # 只有 new，没有断点暂停的 update
    item = collected[0][1]
    assert item.breakpoint_paused is False
    assert flow.response is None  # 未被 mock 短路
    assert flow.metadata.get("breakpoint_matched") is False


def test_non_filtered_flow_unaffected():
    """未命中过滤的流量行为不变（正常记录，非过滤标记）。"""
    handle = MockHandle()
    flow = _make_flow(path="/api/login")
    config = _make_config(flow_filter_record=True)
    collected: list = []
    handle._flow_dispatcher = lambda event_type, item: collected.append((event_type, item))
    RuntimeConfig.set(config)
    asyncio.run(handle.request(flow))
    RuntimeConfig.set(None)
    assert len(collected) == 1
    assert collected[0][1].flow_filtered is False
