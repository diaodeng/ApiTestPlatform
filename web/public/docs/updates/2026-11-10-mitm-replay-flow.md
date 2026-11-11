# 2026-11-10 mitmproxy 流量重放（Client Replay 一期）

## 变更主题

流量列表行内新增「**重放**」按钮：把抓到的流量请求**原样重新发送给真实服务器**（mitmproxy Client Replay 机制，与 mitmproxy 自带 web 页面的 replay 行为一致），无需任何前置操作——抓包列表里点一下即可再次运行。

- **入口**：流量列表「状态」列，可重放的行内直接显示「重放」按钮；
- **结果**：生成一条新的流量记录（新 id，与原条目并存可对比），重放流量**重新走完整处理链路**（净化→改写→Mock→断点→记录），当前配置的断点/Mock 规则对重放流量同样生效；
- **可重放范围**：仅 HTTP 流量；WebSocket（WS）/TCP 直通（TCP）/流式透传（流式）标记的行不显示按钮；仅运行期间未淘汰的流量可重放（内存 LRU 淘汰后提示「流量不存在或已过期」）。

## 实现说明

- **helper**（`helper_process.py`）：`HelperRuntime.replay_flow`——按 flow_id 从 MockHandle 内存 LRU 注册表（`_touch_live_flow`）取原 flow → `flow.copy()` 复制（不污染原条目）→ 新 id（`replay-` 前缀）+ `is_replay="request"` + 清空 response/error（与原生 `start_replay` 同构）→ `master.addons.get("clientplayback").start_replay([...])`；经 `loop.call_soon_threadsafe` 切回事件循环线程执行（与 `continue_flow` 同模式），命令分派接入 `main()` 的 `replay_flow` 分支。
- **主进程**（`mitm_api.py`）：`MitmApi.replay_flow`——行协议请求-响应，复用 `decode_flow_body` 的 request_seq 等待机制（等待线程 + `_decode_waiters`），`_handle_helper_message` 的 result 配对分支扩展为 `{decode_flow_body, replay_flow}`。
- **前端**（`mitm.js`）：行内状态列新增重放按钮（`canReplayFlow` 判定：非 ws/非 TCP/非流式才显示）+ `replayFlow` 函数（toast 反馈）。

## 边界与语义

- 重放发送**当时的请求内容**，响应取决于当前服务器状态（登录态过期/数据变更会导致响应不同）；
- 带副作用请求（POST/DELETE）重放会真实再次执行；
- ClientPlayback 内部队列串行发送，重复点击多次重放按序执行；
- 重放流量与新抓流量在列表中无外观差异（is_replay 标记仅在 helper 内部使用）。

## 验证

- 新增 `tests/test_replay_flow.py` 7 用例：参数校验（空 id/未运行/流量已淘汰/状态非 running）、正常路径（复制非原对象/replay- 前缀 id/is_replay/响应清理/原 flow 未污染）、回放插件缺失拒绝、main() 命令接线；
- mitm 相关测试全量回归通过；node --check 通过。

## 部署

仅客户端（client_new）改动，需重新打包。

## 二期规划（未实施）

- 流量文件录制（`save_stream_file` 热更新）+ 文件回放（`io.read_flows_from_paths`）；
- server_replay 整会话离线回放（与现有 Mock 重叠，按需后置）。
