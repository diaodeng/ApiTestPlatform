---
title: QTR 执行域
type: entity
entity_category: service
source_type: code
canonical: true
knowledge_state: stable
confidence: high
freshness: 2026-10-12
created: 2026-05-20
updated: 2026-10-12
related_files:
  - server/module_qtr/controller/agent_controller.py
  - server/module_qtr/service/agent_service.py
  - server/module_qtr/service/agent_bootstrap_service.py
  - server/module_qtr/service/agent_dispatch_service.py
  - server/module_qtr/entity/vo/agent_dispatch_vo.py
  - server/module_qtr/util/agent_dispatch_config.py
---

# QTR 执行域

QTR 域负责 Agent 侧的请求转发、执行上下文建立和连接管理，是桌面/浏览器自动化与远程代理执行的桥接层。

在工单 AI 场景里，QTR 域还承担 FastAPI 内部网关和结果缓存职责：Worker 进程通过受保护的内部接口提交 AI 分析请求，`AgentDispatchService` 负责把请求直接转发给指定 Agent 并缓存响应结果（原"按单 Agent 并发上限排队、抢占运行槽位"的 Redis 准入已于 2026-11-23 删除，并发改由服务端总并发 `ticket.ai.server.maxConcurrentTasks` 与 Agent 本机并发两层闸门控制；结果缓存 `agent:ai_analysis:result:*` 保留供幂等返回与重启恢复）。

```mermaid
graph TD
  A[Agent 控制器] --> B[Agent 服务]
  B --> C[请求分发]
  B --> D[WebSocket / HTTP / UI]
  B --> E[执行上下文]
  E --> F[远程客户端]
```

## 主要职责

- 管理 Agent 连接与消息分发。
- 根据请求类型选择 HTTP、WebSocket、WebUI 或桌面 UI 处理逻辑。
- 为跨进程 AI 分析提供内部网关、Redis 队列、运行中租约和失败回退。
- 作为后端与客户端执行端之间的桥梁。

## 分片注册表与内存治理（2026-08-27）

WebSocket 大消息按 5KB 分片传输，控制器使用两个进程内注册表暂存分片：

- `event_chunks`：事件消息分片组，键为 `{agent_code}:{chunk_id}`，附带 `first_seen_at` 首见时间戳。
- `response_futures`：请求-响应 Future 注册表，响应分片挂在条目的 `chunks` 字段上，附带 `chunks_first_seen_at`。

两者历史上只在"凑齐分片"或"连接关闭"时清理；一旦分片丢失、断流或未来不回帧，条目会永久驻留，
是工单模块内存缓慢增长的真实泄漏点之一。治理规则：

- 未凑齐且首见时间超过 `CHUNK_REGISTRY_EXPIRE_SECONDS`（10 分钟）的分片组，由心跳任务每 30 秒
  调用 `_sweep_stale_event_chunks` / `_prune_response_future_chunks` 清理；
- 响应分片回收时若 Future 仍在等待则只释放分片内容、保留条目，Future 已结束则整体移除；
- 单个事件分组收到超过 `EVENT_CHUNK_MAX_PIECES`（2048）片时整组丢弃；
- 等待方已消失的孤儿响应分片直接丢弃，不为孤儿请求重建注册表条目。

## 心跳与离线判定（2026-10-12 更新）

连接健康度模型：

- 服务端每 `HEARTBEAT_INTERVAL`（30 秒）向在线 Agent 发送 ping；离线判定只依赖
  "最后一次收到该 Agent 任何消息的时间"（`agent_status[agent_code]["heart_time"]`，
  由端点 receive 循环刷新，含 pong 与主动心跳），超过 `HEARTBEAT_OFFLINE_SECONDS`
  （120 秒）即判定离线：移除连接注册表、关闭 WebSocket、回写数据库离线状态。
- 客户端双通道保活：被动响应服务端 ping（pong）+ 独立周期主动心跳
  （`client_new/server/agent_server.py` `_proactive_heartbeat_loop`），并带看门狗
  静默超时自动重连；客户端另有待补交清单（重连后补交断连期间的响应）。
- 心跳 ping 发送带 `HEARTBEAT_SEND_TIMEOUT_SECONDS`（5 秒）超时：客户端事件循环
  被阻塞、TCP 缓冲打满时 send 可能长期不返回，无超时会挂住整个心跳循环拖累
  所有 Agent 的离线判定与分片注册表清理；超时按"发送失败"立即判离线。
- 客户端侧配套约束（2026-10-12）：AI 分析准备阶段（仓库运行目录解析含 git 子进程/整包日志下载/解压/时间窗口
  截取/关键词摘要）与日志查看命令（log_files/log_read/log_page/log_search）均为
  同步实现体 + 异步门面（`asyncio.to_thread`），不允许直接在事件循环上执行同步
  IO/CPU 密集操作，否则心跳停发会被服务端误判离线（假离线根因）。

## 参见

- [模块全景图](../../concepts/module-landscape.md)
- [HTTP API 入口流程](../../flows/http-api-entrypoint.md)
- [配置任务文件协议](../../contracts/configuration-task-file-protocol.md)
- [配置任务复用 Web 录制与执行](../../flows/configuration-task-web-reuse.md)

## 被引用

- [项目总览](../../overview.md)
- [模块全景图](../../concepts/module-landscape.md)
