"""TCP 直通监控 addon：直通可见性开启时，为 tcp_hosts 连接生成列表占位行。

设计要点：
- 仅在 passthrough_tcp_visible 开启时工作（此时直通域名走 tcp_hosts，
  mitmproxy 产生 TCPFlow；关闭时走 ignore_hosts，无任何事件，本 addon 空转）；
- 数据面零参与：TLS 密文转发由 TCPLayer 完成，本 addon 只读消息计数/字节
  并推送 UI 占位行，不影响转发；
- 内容展示占位化：密文无可读内容，response_body 只显示透传统计；
- 消息条数上限：超限清理 flow.messages 最早记录（与 ws 监控同款，防长传输
  内存累积，只影响历史查看不影响转发）。
"""

from datetime import datetime

from loguru import logger
from mitmproxy import flow as flow_module
from mitmproxy import tcp

from models.mitmproxy_common import FlowItem
from utils.flow_filter import match_flow_rule
from .runtime_config import RuntimeConfig

# 每条 TCP 连接保留的消息条数上限：超限丢弃最早记录（与 ws 监控同款策略）
TCP_MESSAGE_LIMIT = 500


class TcpMonitor:
    """TCP 直通监控 addon：与 MockHandle 挂在同一 master 上。"""

    def __init__(self, flow_dispatcher=None, emit_flows: bool = True):
        self._flow_dispatcher = flow_dispatcher
        self._emit_flows = emit_flows

    # ===== 内部辅助 =====

    def _tcp_visible(self) -> bool:
        """直通可见性开关：仅 passthrough_tcp_visible 开启时记录。"""
        config = RuntimeConfig.get()
        return bool(config and getattr(config, "passthrough_tcp_visible", False))

    def _is_flow_filtered(self, flow: flow_module.Flow) -> bool:
        """流量过滤命中（host 规则）的 TCP 连接同样完全放行，不记录。"""
        config = RuntimeConfig.get()
        if not config or not bool(getattr(config, "flow_filter_enabled", False)):
            return False
        pattern = str(getattr(config, "flow_filter_pattern", "") or "")
        host = str(getattr(flow.request, "host", "") or "")
        return bool(host) and match_flow_rule("", host, pattern)

    def _emit_flow(self, event_type: str, item: FlowItem):
        """分发流量事件到上层，与 MockHandle 同一投递链路。"""
        if not self._emit_flows:
            return
        if self._flow_dispatcher:
            self._flow_dispatcher(event_type, item)
            return
        logger.debug(f"tcp flow 事件无分发器，已丢弃 event_type={event_type}")

    def _update_item(self, flow: flow_module.Flow, item: FlowItem, emit: bool = True):
        """按当前 flow 状态刷新 TCP 占位展示字段并按需投递 update 事件。"""
        item.is_tcp = True
        tcp_data = flow.tcp
        count = len(tcp_data.messages) if tcp_data else 0
        item.response_body = f"（TLS 密文透传，已透传 {count} 块数据）"
        item.response_content_type = "text/plain"
        if emit:
            self._emit_flow("update", item)

    def _apply_message_limit(self, flow: flow_module.Flow):
        """应用消息条数上限：超限清理 flow.messages 最早记录，不影响转发。"""
        tcp_data = flow.tcp
        if not tcp_data or not tcp_data.messages:
            return
        excess = len(tcp_data.messages) - TCP_MESSAGE_LIMIT
        if excess > 0:
            del tcp_data.messages[:excess]

    # ===== mitmproxy 钩子 =====

    def tcp_start(self, flow: flow_module.Flow):
        """
        TCP 连接建立（直通可见性开启时才会到达）：创建占位行。
        过滤命中（host 规则）的连接不记录。
        """
        if not self._tcp_visible() or self._is_flow_filtered(flow):
            return
        item = FlowItem(
            id=flow.id,
            method="TCP",
            url=str(getattr(flow.request, "host", "") or ""),
            path="",
            status_code=None,
            size=0,
            time=datetime.now(),
            request_host=str(getattr(flow.request, "host", "") or ""),
            request_port=getattr(flow.request, "port", None),
        )
        flow.metadata["ui_item"] = item
        self._update_item(flow, item)
        logger.info(f"TCP 直通连接建立 flow_id={flow.id}, host={item.request_host}")

    def tcp_message(self, flow: flow_module.Flow):
        """
        每块数据到达：累加字节、应用消息上限后投递 update。
        UI 侧按 50ms 窗口批量合并，高频数据块不会造成 evaluate_js 洪流。
        """
        if not self._tcp_visible() or self._is_flow_filtered(flow):
            return
        item = flow.metadata.get("ui_item")
        if item is None or not flow.tcp:
            return
        message = flow.tcp.messages[-1] if flow.tcp.messages else None
        if message is not None:
            item.size = (item.size or 0) + len(message.content or b"")
        self._apply_message_limit(flow)
        self._update_item(flow, item)

    def tcp_end(self, flow: flow_module.Flow):
        """TCP 连接结束：投递最终状态。"""
        if not self._tcp_visible():
            return
        item = flow.metadata.get("ui_item")
        if item is None:
            return
        self._update_item(flow, item)
        logger.info(f"TCP 直通连接关闭 flow_id={flow.id}, size={item.size}")
