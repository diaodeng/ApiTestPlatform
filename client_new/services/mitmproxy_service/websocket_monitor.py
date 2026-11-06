"""WebSocket 监控 addon：帧级流量在 UI 展示 + 消息条数上限。

设计要点：
- 只做旁路记录：ws 帧转发由 mitmproxy 的 websocket 层完成（边收边转发），
  addon 钩子读帧内容推 UI，慢了最多丢几帧显示，不影响连接本身；
- ws 升级请求本身就是一次 HTTP 请求，MockHandle 已为其创建 FlowItem（状态 101），
  本 addon 复用同一 flow 对象上的 ui_item 打 is_websocket 标记，避免列表出现重复行；
- 消息条数上限：超限后清掉 flow.websocket.messages 中最早的记录——该列表只用于
  hook 顺序保真与 UI 历史，清理不影响转发通道；预览列表同步裁剪；
- 单帧预览与预览条数上限为模块常量：预览只进 UI 文本，不持有完整帧字节。
"""

from datetime import datetime

from loguru import logger
from mitmproxy import http
from mitmproxy.websocket import WebSocketMessage

from models.mitmproxy_common import FlowItem

from .runtime_config import RuntimeConfig

# UI 预览保留的最近消息条数：超出后最早预览行丢弃（仅影响展示）
PREVIEW_MESSAGE_COUNT = 30
# 单帧预览文本最大字符数：超出截断（二进制帧显示占位说明）
PREVIEW_FRAME_CHARS = 500


class WebsocketMonitor:
    """WebSocket 帧级监控 addon：与 MockHandle 挂在同一 master 上。"""

    def __init__(self, flow_dispatcher=None, emit_flows: bool = True):
        self._flow_dispatcher = flow_dispatcher
        self._emit_flows = emit_flows

    # ===== 内部辅助 =====

    def _ws_config(self):
        """读取 ws 监控配置；旧配置文件无该字段时返回 None（保持旧行为不监控）。"""
        config = RuntimeConfig.get()
        if not config:
            return None
        return getattr(config, "websocket_monitor", None)

    def _is_flow_filtered(self, flow: http.HTTPFlow) -> bool:
        """流量过滤命中的 ws 连接同样完全放行，不记录不监控。"""
        return bool(flow.metadata.get("flow_filtered"))

    def _emit_flow(self, event_type: str, item: FlowItem):
        """分发流量事件到上层，与 MockHandle 同一投递链路。"""
        if not self._emit_flows:
            return
        if self._flow_dispatcher:
            self._flow_dispatcher(event_type, item)
            return
        logger.debug(f"ws flow 事件无分发器，已丢弃 event_type={event_type}, flow_id={getattr(item, 'id', '')}")

    def _format_frame_text(self, message: WebSocketMessage) -> str:
        """
        单帧预览文本：文本帧解码展示，二进制帧显示占位说明。
        :param message: mitmproxy ws 消息对象
        :return: 形如 "[C] 文本..." / "[S] <binary 1234 bytes>" 的单行预览
        """
        direction = "[C]" if message.from_client else "[S]"
        content = message.content or b""
        try:
            text = content.decode("utf-8")
        except UnicodeDecodeError:
            return f"{direction} <binary {len(content)} bytes>"
        # 完全是可打印字符才按文本展示，否则按二进制占位（与 HTTP Body 口径一致）
        if text and sum(ch.isprintable() or ch in "\r\n\t" for ch in text) / len(text) <= 0.9:
            return f"{direction} <binary {len(content)} bytes>"
        if len(text) > PREVIEW_FRAME_CHARS:
            text = text[:PREVIEW_FRAME_CHARS] + f"…（截断，共 {len(content)} 字节）"
        return f"{direction} {text}"

    def _apply_message_limit(self, flow: http.HTTPFlow, limit: int):
        """
        应用消息条数上限：超限清掉 flow.websocket.messages 最早的记录。
        该列表仅用于 hook 顺序保真与 UI 历史，清理不影响帧转发。
        :param flow: ws 流量
        :param limit: 配置的条数上限
        """
        messages = flow.websocket.messages if flow.websocket else None
        if not messages or limit <= 0:
            return
        excess = len(messages) - limit
        if excess > 0:
            del messages[:excess]

    def _update_item(self, flow: http.HTTPFlow, item: FlowItem, emit: bool = True):
        """按当前 flow 状态刷新 ws 相关展示字段并按需投递 update 事件。"""
        ws = flow.websocket
        item.is_websocket = True
        item.ws_message_count = len(ws.messages) if ws else 0
        # 预览文本挂在 flow.metadata（不进 FlowItem 持久字段），刷新时写入 response_body
        preview_lines = flow.metadata.get("ws_preview_lines") or []
        item.response_body = "\n".join(preview_lines)
        if item.ws_message_count and not item.response_body:
            item.response_body = f"（{item.ws_message_count} 条消息，预览生成中）"
        item.response_content_type = "text/plain"
        if emit:
            self._emit_flow("update", item)

    # ===== mitmproxy 钩子 =====

    def websocket_start(self, flow: http.HTTPFlow):
        """
        ws 握手完成：复用 MockHandle 创建的 FlowItem（同一 flow 对象）打 ws 标记。
        过滤命中的流量不监控；无 ui_item 时（理论上不发生）兜底创建最小条目。
        :param flow: ws 流量
        """
        ws_config = self._ws_config()
        if not ws_config or not ws_config.enabled or self._is_flow_filtered(flow):
            return
        item: FlowItem | None = flow.metadata.get("ui_item")
        if item is None:
            # 兜底：升级请求被上游处理但 MockHandle 未建条目时构造最小展示
            item = FlowItem(
                id=flow.id,
                method=flow.request.method,
                url=flow.request.pretty_url,
                path=flow.request.path,
                status_code=getattr(flow.response, "status_code", None) if flow.response else None,
                size=0,
                time=datetime.now(),
                request_host=flow.request.pretty_host,
            )
            flow.metadata["ui_item"] = item
        flow.metadata["ws_preview_lines"] = []
        self._update_item(flow, item)
        logger.info(f"WebSocket 连接建立 flow_id={flow.id}, path={flow.request.path}")

    def websocket_message(self, flow: http.HTTPFlow):
        """
        每帧到达：累加计数与预览（保持最近 N 条），应用消息上限后投递 update。
        UI 侧按 50ms 窗口批量合并，高频帧不会造成 evaluate_js 洪流。
        :param flow: ws 流量
        """
        ws_config = self._ws_config()
        if not ws_config or not ws_config.enabled or self._is_flow_filtered(flow):
            return
        item: FlowItem | None = flow.metadata.get("ui_item")
        if item is None or not flow.websocket:
            return

        message = flow.websocket.messages[-1] if flow.websocket.messages else None
        if message is not None:
            lines = flow.metadata.setdefault("ws_preview_lines", [])
            lines.append(self._format_frame_text(message))
            if len(lines) > PREVIEW_MESSAGE_COUNT:
                del lines[: len(lines) - PREVIEW_MESSAGE_COUNT]
            item.size = (item.size or 0) + len(message.content or b"")

        self._apply_message_limit(flow, ws_config.message_limit)
        self._update_item(flow, item)

    def websocket_end(self, flow: http.HTTPFlow):
        """
        ws 连接结束：补一条结束提示并投递最终状态。
        :param flow: ws 流量
        """
        ws_config = self._ws_config()
        if not ws_config or not ws_config.enabled or self._is_flow_filtered(flow):
            return
        item: FlowItem | None = flow.metadata.get("ui_item")
        if item is None:
            return
        lines = flow.metadata.setdefault("ws_preview_lines", [])
        lines.append("[监控] WebSocket 连接已关闭")
        self._update_item(flow, item)
        logger.info(f"WebSocket 连接关闭 flow_id={flow.id}, messages={item.ws_message_count}")
