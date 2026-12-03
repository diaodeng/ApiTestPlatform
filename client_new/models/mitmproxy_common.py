from dataclasses import dataclass
from datetime import datetime


@dataclass
class FlowItem:
    id: str
    method: str
    url: str
    path: str
    status_code: int | None
    size: int
    time: datetime
    request_scheme: str = ""
    request_host: str = ""
    request_port: int | None = None
    request_http_version: str = ""
    request_query: str = ""
    request_headers: str = ""
    request_cookies: str = ""
    request_form: str = ""
    request_body: str = ""
    request_content_type: str = ""
    request_body_encoding: str = ""
    client_address: str = ""
    server_address: str = ""
    response_reason: str = ""
    response_http_version: str = ""
    response_headers: str = ""
    response_body: str = ""
    response_content_type: str = ""
    response_body_encoding: str = ""
    duration_ms: int | None = None
    breakpoint_matched: bool = False
    breakpoint_stage: str = ""
    breakpoint_paused: bool = False
    breakpoint_status_text: str = ""
    # 响应来源标记：空串=真实/远程mock响应；local-file(文件名)=本地文件Mock命中；错误时为 local-file(错误: 原因)
    mock_source: str = ""
    # Body 截断标记：True 表示展示文本被截断到 BODY_DISPLAY_LIMIT，
    # 完整内容按需经 decode_flow_body（helper 内存原始字节）取回
    request_body_truncated: bool = False
    response_body_truncated: bool = False
    # 流式透传标记：True 表示该侧 Body 未在代理缓冲，边收边转发（UI 不可见 Body）
    request_streamed: bool = False
    response_streamed: bool = False
    # WebSocket 监控：is_websocket=True 表示该流量是 ws 连接（响应体字段承载帧预览）
    is_websocket: bool = False
    ws_message_count: int = 0
    # 流量过滤命中标记：flow_filter_record 开启时过滤流量仍记录到列表（仅展示，
    # 不参与断点/延迟/Mock），UI 显示「滤」徽标
    flow_filtered: bool = False
    # TCP 直通占位标记：passthrough_tcp_visible 开启时直通连接以 TCP 行展示（密文透传）
    is_tcp: bool = False
    # TLS 握手失败占位标记：True 表示该行是握手失败记录（不可重放/不可存 Mock，
    # 响应体字段承载失败原因，UI 显示「TLS」徽标）
    is_tls_failed: bool = False
