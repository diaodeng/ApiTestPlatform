"""TLS 握手失败监控 addon：为"抓不到"的连接生成可见的失败占位行。

背景（为什么需要这个 addon）：
- 证书固定（certificate pinning）、客户端不信任代理 CA 等场景下，TLS 握手在
  mitmproxy 内部失败，不会产生 HTTPFlow，流量列表表现为"这个接口凭空消失"；
- mitmproxy 内部对这类失败会发 TlsFailedClientHook / TlsFailedServerHook
  （proxy/layers/tls.py，错误文本写入 conn.error），但客户端构建 DumpMaster 时
  with_termlog=False 丢弃了内部日志，此前无任何 UI 感知。

设计要点（与 TcpMonitor 同款旁路思路）：
- 数据面零参与：本 addon 只读握手失败事件生成占位行，不影响代理转发链路；
- 事件源：tls_failed_client（客户端侧失败，最常见=不信任证书/证书固定）、
  tls_failed_server（上游侧失败，如上游证书校验不通过且未忽略 SSL 校验）；
- 失败原因从 data.conn.error 取（mitmproxy 已友好化的文本），SNI/域名从
  conn.sni / conn.address 取（握手失败时可能只有部分信息，逐项兜底为空串）；
- 一条失败连接只记录一行：同一条 flow 先后触发 client/server 失败时按
  stage 合并（更新原行，保留首个失败时间），避免列表刷屏；
- 错误文本可能较长（含 OpenSSL 错误串），展示侧截断到 TLS_ERROR_DISPLAY_LIMIT。

无开关设计：握手失败本身是异常现象，直接记录（与 MockHandle.error 钩子同口径），
不引入配置项；列表行的「TLS」徽标 + 失败原因文本即用户入口。
"""

from datetime import datetime

from loguru import logger

from models.mitmproxy_common import FlowItem
from mitmproxy import tls

# 失败原因展示截断上限（字符）：OpenSSL 错误串可能很长，列表与详情只展示前段，
# 根因信息集中在开头（如 "The client does not trust..."），截断不丢关键内容
TLS_ERROR_DISPLAY_LIMIT = 500

class TlsFailureMonitor:
    """TLS 握手失败监控 addon：与 MockHandle/TcpMonitor 挂在同一 master 上。"""

    def __init__(self, flow_dispatcher=None, emit_flows: bool = True):
        self._flow_dispatcher = flow_dispatcher
        self._emit_flows = emit_flows

    # ===== 内部辅助 =====

    def _emit_flow(self, event_type: str, item: FlowItem):
        """分发流量事件到上层，与 TcpMonitor 同一投递链路。"""
        if not self._emit_flows:
            return
        if self._flow_dispatcher:
            self._flow_dispatcher(event_type, item)
            return
        logger.debug(f"tls 失败事件无分发器，已丢弃 event_type={event_type}")

    def _resolve_target(self, conn) -> tuple[str, int | None, str]:
        """
        解析失败连接的目标信息（host/port/SNI）。
        握手失败时 address/sni 可能缺失，逐项兜底为空值。
        :param conn: mitmproxy 连接对象（TlsData.conn）
        :return: (host, port, sni)
        """
        address = getattr(conn, "address", None)
        host = ""
        port: int | None = None
        if address and len(address) >= 2:
            host = str(address[0] or "")
            port = address[1] if isinstance(address[1], int) else None
        sni = str(getattr(conn, "sni", "") or "")
        # SNI 通常比裸 IP 更有辨识度：有 SNI 时优先展示 SNI，端口仍取 address 的
        if sni:
            host = sni
        return host, port, sni

    def _build_item(self, flow_id: str, stage: str, error_text: str, conn) -> FlowItem:
        """
        构造 TLS 失败占位行。
        :param flow_id: 失败连接的 flow id
        :param stage: 失败阶段（client=客户端侧 / server=上游侧）
        :param error_text: mitmproxy 友好化的失败原因
        :param conn: 失败连接对象
        :return: 列表占位 FlowItem
        """
        host, port, sni = self._resolve_target(conn)
        error_display = (error_text or "").strip() or "未知原因"
        if len(error_display) > TLS_ERROR_DISPLAY_LIMIT:
            error_display = error_display[:TLS_ERROR_DISPLAY_LIMIT] + "…"
        # 阶段语义：client=应用→代理握手失败（最常见：不信任代理证书/证书固定）；
        # server=代理→上游握手失败（如未忽略 SSL 校验时上游证书异常）
        stage_text = "客户端侧" if stage == "client" else "上游侧"
        item = FlowItem(
            id=flow_id,
            method="TLS",
            url=host,
            path="",
            status_code=0,
            size=0,
            time=datetime.now(),
            request_scheme="tls",
            request_host=host,
            request_port=port,
            request_http_version="",
            request_content_type="",
            # response_body 承载失败原因（与 TCP 占位行复用响应体字段的口径一致）
            response_body=f"TLS 握手失败（{stage_text}）：{error_display}",
            response_content_type="text/plain",
            response_body_encoding="utf-8",
            is_tls_failed=True,
        )
        return item

    # ===== mitmproxy 钩子 =====

    def tls_failed_client(self, data: tls.TlsData):
        """
        客户端侧 TLS 握手失败（应用 → 代理）：生成失败占位行。
        最常见根因：应用不信任 mitmproxy CA 证书、证书固定（certificate pinning）。
        :param data: mitmproxy TLS 事件数据（错误文本在 data.conn.error）
        """
        self._record_failure("client", data)

    def tls_failed_server(self, data: tls.TlsData):
        """
        上游侧 TLS 握手失败（代理 → 上游服务）：生成失败占位行。
        常见根因：上游证书校验不通过且未开启「忽略 SSL 校验」、上游要求 mTLS 客户端证书。
        :param data: mitmproxy TLS 事件数据（错误文本在 data.conn.error）
        """
        self._record_failure("server", data)

    def _record_failure(self, stage: str, data: tls.TlsData):
        """
        记录一次握手失败：已存在同 id 行则原位更新（合并 client/server 两阶段），
        否则新建占位行投递。日志只记关键摘要，OpenSSL 原始错误串不重复落盘。
        :param stage: 失败阶段（client/server）
        :param data: mitmproxy TLS 事件数据
        """
        conn = data.conn
        flow_id = str(getattr(conn, "id", "") or "")
        error_text = str(getattr(conn, "error", "") or "")
        item = self._build_item(flow_id, stage, error_text, conn)
        self._emit_flow("update", item)
        logger.warning(
            f"TLS 握手失败 stage={stage}, host={item.request_host}, port={item.request_port}, "
            f"error={error_text[:200]}"
        )
