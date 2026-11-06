# mitmproxy 流式透传 / WebSocket 监控 / 内存治理

- 日期：2026-11-06
- 状态：已实施
- 域：client_new（桌面客户端 / mitmproxy 服务）

## 背景与动机

对 mitmproxy 链路做能力边界分析（大文件、WebSocket、内存）后确认三类问题：

1. **大文件上传/下载整包缓冲**：mitmproxy 默认收完整个 body 才触发 `request`/`response` 钩子，本地文件 Mock 也是整读内存（`LocalMockFileCache` 缓存全字节），GB 级文件会把代理进程打爆；
2. **WebSocket 盲区**：MockHandle 只挂 request/response/error 钩子，ws 帧级流量静默透传（连接能用但 UI 不可见），且 `flow.websocket.messages` 无上限累积；
3. **会话级内存积压（P0）**：`_live_flows` 只增不清——所有流量（含完整原始 Body）常驻 helper 内存直到代理重启；FlowItem body 全文随事件整份复制到 IPC 与前端。

mitmproxy 12.2.3 源码核实（`http.py` Message.stream 注释、`proxy/layers/http/__init__.py` 钩子时序）：
`stream` 标志必须在 `requestheaders`/`responseheaders` 钩子设置（在 `request`/`response` 里设置已晚）；
两个 headers 钩子均在 stream 判定**之前**触发，决策前移可行。

## 方案设计

### 流式透传（决策前移）

```
requestheaders:  过滤判定 → 断点判定 → mock 链路判定 → 本地规则判定 → 体积/类型判定 → flow.request.stream = True
responseheaders: mock_applied/breakpoint 判定 → 体积/类型判定 → flow.response.stream = True
```

- 决策纯函数独立模块 `services/mitmproxy_service/stream_passthrough.py`（阈值换算/类型关键词子串匹配/方向判定），MockHandle 只做编排；
- **不透传的硬排除**：断点命中（需编辑 body）、远程 mock 链路活跃（`_build_mock_payload` 需整包 JSON）、本地 Mock 规则命中（响应将被替换）、`mock_applied`（响应已替换）——mock/断点与透传天然互斥，无需配置冲突处理；
- 请求侧带防御守卫：`request` 钩子里若 body 已流式（配置热变更的极端时序）跳过远程 mock 探测；
- 响应流式时 `_update_response_item` 大小按 Content-Length 头展示（分块无该头显示 0），Body 置空并标 `response_streamed`。

### 配置（MitmProxyConfigModel 新增，均热生效、不进 RESTART_SENSITIVE_FIELDS）

- `stream_passthrough: StreamPassthroughConfigModel`：enabled（默认关）/ size_threshold_mb（默认 1，校验器兜底 0.01~10240）/ file_types_enabled（默认开）/ file_types（默认 10 类常见文件与 multipart，逗号换行分隔子串匹配）/ stream_request / stream_response（默认开）；
- `websocket_monitor: WebsocketMonitorConfigModel`：enabled（默认开）/ message_limit（默认 500，校验器兜底 50~100000）。

### WebSocket 监控（独立 addon）

新文件 `services/mitmproxy_service/websocket_monitor.py`，`WebsocketMonitor` 与 MockHandle 同挂 master（`helper_process._build_master` 注册）：

- 复用同一 flow 对象上 MockHandle 已创建的 `metadata["ui_item"]` 打 `is_websocket` 标记（ws 升级请求本身就是 HTTP 请求），避免列表重复行；
- `websocket_message`：计数/字节累加、预览保留最近 30 条（单帧 500 字符截断，二进制帧占位），应用 message_limit 后清 `flow.websocket.messages` 最早记录（该列表只用于 hook 顺序保真与 UI 历史，清理不影响转发）；
- 过滤命中 / 配置关闭 / 旧配置无字段时全部空操作（保持旧行为）。

### 大 Body 截断 + 按需查看完整

- `BODY_DISPLAY_LIMIT = 100_000` 字符：FlowItem 展示文本截断，新增 `request_body_truncated` / `response_body_truncated` 标记；
- 「查看完整」复用 `decode_flow_body`（helper 内存原始字节按需重解码），扩展支持 `auto`/空编码（自动推断链），编码选择器/放大/复制请求响应 cURL/断点编辑全部走同一按需链路；
- 断点编辑弹窗对截断 Body 后台回填完整内容，**加载完成前禁止放行**（防截断文本覆盖原值）。

### 存活 flow LRU 治理（P0）

- `_live_flows` 改 OrderedDict + `threading.Lock`（钩子在 helper 事件循环线程、`decode_flow_body` 由 stdin 线程调用）；
- 双约束淘汰：`LIVE_FLOW_MAX_COUNT = 200` 条 + `LIVE_FLOW_MAX_BYTES = 256MB` 预算，按字节估算（请求+响应 raw_content）在注册、响应到达、访问（touch）三个时机重估并淘汰最早记录。

## 关键决策与坑

| 决策点 | 结论 | 原因 |
| --- | --- | --- |
| 流式透传做成配置还是全量开 | 配置型、默认关 | Body 不可见是查看能力的取舍，由用户按场景开关 |
| mock/断点与透传冲突 | 决策前移天然互斥，不做配置项 | mock 需整包替换响应，透传需不缓冲，物理上不可兼得 |
| 本地文件 Mock 的大文件流式 | 不做（内嵌文件服务方案搁置） | mitmproxy 流式数据源只能是上游连接，本地 mock 无上游；GB 级 mock 场景用户明确暂不支持 |
| ws 上限清理 messages 是否影响连接 | 不影响 | 帧转发在 websocket 层完成，messages 仅 hook 顺序保真与 UI 历史 |
| 截断是否丢查看能力 | 不丢 | 全文按需从 helper 内存取回；只有 LRU 淘汰/代理停止后取不到 |
| FlowItem 放 metadata 还是持久字段 | 新增字段直接进 dataclass | asdict 全字段透传链路（与 mock_source 同口径） |

## 测试与验证

- `tests/test_stream_passthrough.py` 12 用例：阈值换算/类型匹配/方向开关/默认清单 multipart 命中/配置默认值/旧配置兼容/校验器兜底；
- `tests/test_live_flows_lru.py` 7 用例：条数淘汰/字节预算/LRU 顺序/淘汰后 decode 返回 None/auto 编码/截断标记/真实 Response 注册回归；
- `tests/test_websocket_monitor.py` 8 用例：标记/预览与计数/预览裁剪/上限清理/过滤放行/关闭空操作/旧配置兼容/帧截断；
- 存量 `test_local_mock.py`、`test_mitm_body_encoding.py` 全过（59/59）；全量套件中 12 个失败经 stash 对照确认为存量基线问题（p0_async_facade / ticket_ai 域），与本次无关。

## 部署注意

- 仅客户端改动：**client_new 需重新打包**；服务端零改动、无库表变更；
- 旧配置文件无新字段（pydantic extra=allow 静默接受默认值），行为与改造前一致；
- 用户说明同步：`web/public/docs/client/mitm-proxy.md`（流式透传 / WebSocket 监控 / 大 Body 截断三节 + 常见问题），更新记录 `updates/2026-11-06-mitm-stream-ws-memory.md`。
