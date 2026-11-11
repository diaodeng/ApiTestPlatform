# 2026-11-10 mitmproxy 流量文件录制 + 从文件回放（Client Replay 二期）

## 变更主题

一期行内重放的基础上补齐「文件」维度：

1. **流量文件录制**（`record_to_file_enabled`/`record_to_file_path`，设置弹窗新增「流量文件录制」组）：开启后抓到的流量实时流式写入指定 `.flows` 文件（mitmproxy Save addon 的 `save_stream_file` 机制，选项热更新——开关/路径保存即生效，关闭即收尾落盘）。仅记录 HTTP 流量；同文件重复录制为追加模式（`+` 前缀由 Save addon 原生处理，同路径再次开启时继续追加）。
2. **从文件回放**（工具栏新增「从文件回放」按钮）：选择 `.flows` 文件 → helper 读取其中全部 HTTP 流量（`io.read_flows_from_paths`）→ 逐条复制置回放标记（与一期 `replay_flow` 同构）→ `clientplayback.start_replay` 按序批量发送。文件中的 WebSocket/TCP 流量自动跳过并计数提示；兼容 mitmproxy 官方 `-w` 保存的文件。

## 实现说明

- **model**（`config.py`）：`record_to_file_enabled`（默认关）/`record_to_file_path`（空串）。
- **helper**（`helper_process.py`）：
  - `_runtime_options_updates` 新增 `save_stream_file` 键：开+有路径→路径；关或路径空→`None`（None 触发 Save addon `done()` 收尾落盘）。与构建时传入、热更新共用同一口径（一期 Unknown options 教训：save_stream_file 是 Save addon 动态注册选项，但本键在 Master 构造后才经 `options.update` 写入，构造参数不含它）。
  - `replay_file`：校验路径/运行态 → `call_soon_threadsafe` 切事件循环 → 读文件 → `isinstance(MitmHTTPFlow)` + 非 websocket 过滤 → copy+置标记 → `start_replay(prepared)`；等待超时 30s（大文件读取）。导入注意：`HTTPFlow` 在 `mitmproxy.http` 而非 `mitmproxy.flow`（`mitmproxy.flow` 无该属性，测试实证）。
  - `main()` 分派 `replay_file` 分支。
- **mitm_api**（`mitm_api.py`）：`MitmApi.replay_file` 复用 request_seq 等待机制（超时 30s）；result 配对分支扩为 `{decode_flow_body, replay_flow, replay_file}`。
- **前端**（`mitm.js`）：工具栏「从文件回放」按钮（未运行时提示先启动）；设置弹窗「流量文件录制」组（开关联动路径输入框置灰、开启但路径空阻止保存、隐藏不清空值）；保存配置接线两字段。

## 关键语义

- 回放流量走当前完整链路（净化/改写/Mock/断点），与行内重放一致；带副作用请求会真实再次执行（文档已提示）。
- `Flow.copy()` 在 12.x 生成**新 id**（回放=新流量记录的语义基础，一期行内重放同此行为）。
- 录制是旁路写入，不影响转发/列表/Mock 判定；流量过滤命中的流量不产生 flow 对象也就不写入。

## 验证

- 新增 `tests/test_record_and_replay_file.py` 11 用例：save_stream_file 三态契约、replay_file 校验分支（空路径/文件不存在/未运行）、正常路径（写文件→读回→置标记→批量 start_replay）、全不可回放/空文件提示、命令接线；`FlowWriter→FlowReader` id 保真实证、`copy()` 新 id 行为实证。
- 一期回放测试 7 用例不受影响（18 passed）；全量 352 passed（1 failed 为 ticket_ai 基线既有）；node --check 通过。

## 部署

仅客户端（client_new）改动，需重新打包。

## 后续（未实施，按需）

- 三期 server_replay 整会话离线回放（用录制文件的响应直接应答、不打服务器）：与现有 Mock 能力重叠，等真实需求。
- 录制文件管理（列表/删除/大小展示）：当前直接手输路径，文件多时可加文件选择历史。
