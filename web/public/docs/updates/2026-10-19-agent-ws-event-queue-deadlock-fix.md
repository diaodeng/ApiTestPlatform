# 配置任务调试运行 Agent 断连死锁修复：ws 事件处理移出端点循环

- 日期：2026-10-19
- 影响范围：服务端 QTR Agent WebSocket 网关（`module_qtr/controller/agent_controller.py`）
- 缺陷现象：生产任务 2053467369917440 v6 调试三连失败（run 2062511990090752 / 2062513370565632 / 2062515226749952），错误码 `AGENT_SEND_FAILED`（5009），"连接中断，请求等待被取消"

## 根因（服务端日志 app_20261019-2.log + Agent 本地日志联合实锤）

完整死锁链：

1. Agent 每步上报截图产物事件（`web_run_artifact`，metadata-only）；
2. 服务端 ws 端点循环（`while True: receive_text()` 结构）在 receive 循环内**直接 await** 事件处理 → `register_agent_screenshot` → `_probe_agent_resource` → 向同一个 Agent 发 `file_stat` 探测（`timeout_seconds=30`）。await 期间端点循环停在处理分支上，**最长 30 秒不执行 receive、不读 socket**；
3. Agent 后续截图事件（每张约 100KB / 25 分片）持续发送 → 服务端 TCP 接收缓冲堆满 → Agent 发送被背压挂起；客户端 `websockets` 库所有发送共享同一写锁，**主动心跳/pong 全部排队停发**；
4. 服务端心跳 ping 堆在服务端→nginx 发送缓冲，nginx→Agent 段无数据。谁的超时先到谁先断：
   - run1：服务端 ping `send_text` 5 秒超时 → "心跳发送失败，立即判定离线"（close 1011）；
   - run2：nginx read_timeout（60s）切断 → 服务端收到 1006 ABNORMAL_CLOSURE；
   - run3：Agent 90 秒看门狗触发 → 自行 abort 重连，服务端"新连接接管"清理旧会话，取消在途 Future；
5. 30 秒后 file_stat 必然超时（其响应只能由停止 receive 的端点循环读出——自己等自己），端点恢复后把积压事件一次性处理完，但连接已死，运行落 `AGENT_SEND_FAILED`。

日志佐证：三次断连都紧跟首个截图产物登记（30 秒窗口内）；该 Agent 的 file_stat 全部超时且响应全部"迟到写入结果缓存"；run2 断连同一秒 5 个积压登记爆发处理。

## 修复内容（`server/module_qtr/controller/agent_controller.py`）

- 新增**每 Agent 事件队列 + 单消费协程**：`_enqueue_agent_event` / `_consume_agent_events` / `_teardown_agent_event_queue`；队列上限 500，满时丢弃当前事件并告警（背压保护，不阻塞端点）。
- ws 端点循环两处事件分发（完整消息 + 分片拼合后）从 `await _dispatch_agent_event(...)` 改为 `await _enqueue_agent_event(...)`：入队是纯内存操作，端点循环立即回到 receive 持续读 socket——**事件处理再慢（30 秒 file_stat）也不堵接收方向，死锁链断裂**。
- 事件处理保持单 Agent 按序消费（与原语义一致）；处理慢只影响该 Agent 后续事件延迟，不跨 Agent 传染。
- 会话清理（`manager.disconnect`）打关闭标记：旧消费协程把队列存量事件处理完（断连前最后的运行结果/产物事件不丢）后自然退出；重连后入队自动新建队列并拉起新消费协程。
- 事件类型白名单收敛为模块级 `AGENT_EVENT_KNOWN_TYPES`，入队判定与分发处理共用。

## 验证

- 新增 `tests/test_agent_event_queue.py` 5 个用例：按序处理、**慢处理不阻塞入队**（核心死锁语义防腐化）、teardown 后存量事件处理完再退出、重连新队列、队列满丢弃不挂起——全部通过；
- agent 域既有回归（chunk_registry / connection_session / dispatch_service）24 用例全部通过；ruff 通过；
- 开发期发现并修复一个丢数据缺陷：teardown 若直接移除队列引用，尚未启动的消费协程会丢掉存量事件——改为关闭标记方案（已在测试中固化）；
- 未做生产实测；部署后观察配置任务调试运行是否再出现 `AGENT_SEND_FAILED`，以及日志中 file_stat 是否还会"迟到响应"（修复后应正常完成或快速失败）。

## 后续建议（未实施）

- Agent 端：发送加超时/心跳独立写通道，防止单条大消息背压把心跳一起堵死（纵深防御）；
- 运维确认 nginx 对 ws 链路的 `proxy_read_timeout`（现行为像默认 60s，建议 ≥90s，与服务端 30s ping 间隔拉开余量）。
