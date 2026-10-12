---
title: Agent假离线心跳阻塞修复
---

# Agent 假离线心跳阻塞修复（2026-10-12）

## 背景

工单 AI 分析链路中出现"Agent 被误判离线 → AI 任务进入恢复中（pending_recovery）"的现象。排查确认根因：**client_new Agent 的 WebSocket 事件循环被同步阻塞操作冻结**，导致心跳（被动 pong 与主动上报）停发，服务端超过 120 秒收不到该 Agent 任何消息后按离线判定并主动断开连接（`HEARTBEAT_OFFLINE_SECONDS = 120`）。

事件循环冻结的直接来源是两类业务在协程内直接执行同步 IO / CPU 密集操作：

| 阻塞点 | 位置 | 最坏耗时 |
| --- | --- | --- |
| 日志关键字扫描 log_search | `client_new/services/agent_log_service.py`（全文件逐行扫描，60 秒兜底） | 60 秒/次 |
| 日志翻页 log_page 建行索引 | 同上（文件变化即全文件重扫） | 大文件秒级 |
| AI 分析下载整包日志 | `client_new/services/ticket_ai_analysis_service.py`（同步 `httpx.stream`，超时 300 秒） | 可达 5 分钟 |
| 解压日志压缩包 | 同上（zip/7z/tar/gzip 同步解压） | 大包秒级~分钟级 |
| 日志 digest / 时间窗口截取 | 同上（全量读文件 + 逐行关键词/正则扫描） | 秒级~几十秒 |

服务端侧还有一个连带弱点：心跳循环对单个 Agent 的 ping 发送（`send_text`）没有超时保护，客户端冻结导致 TCP 缓冲打满时 ping 会挂住整个心跳循环，拖累所有 Agent 的 ping 发送与离线判定。

## 改造内容

原则：**把阻塞操作挪出事件循环（asyncio.to_thread），不改协议、不改响应契约**。

### 1. client_new AI 分析准备阶段线程化（services/ticket_ai_analysis_service.py）

五个阻塞函数改为"同步实现体 + 异步门面"双层结构，门面内 `asyncio.to_thread` 委托同步实现：

- `_download_archive` → `_download_archive_sync`（同步 HTTP 流式下载放线程池）
- `_extract_archive` → `_extract_archive_sync`（解压放线程池）
- `_extract_window_logs` → `_extract_window_logs_sync`（时间窗口截取放线程池）
- `_build_log_digest` → `_build_log_digest_sync`（关键词摘要放线程池）
- `_resolve_ai_repo_runtime_settings` → `_resolve_ai_repo_runtime_settings_sync`（git 子进程：分支校验/worktree/首次 bare clone，见 2.1）

四个调用点（整包日志模式分支内）同步改为 `await` 调用，行为与原实现一致。

### 2. client_new 日志查看服务线程化（services/agent_log_service.py）

`AgentLogService.handle_request` 拆为 `handle_request`（异步门面，`asyncio.to_thread` 委托）+ `handle_request_sync`（原实现体），四个命令 log_files / log_read / log_page / log_search 全部受益，调用方（`server/agent_server.py` requestType=9 分支）无需改动。

### 2.1 client_new AI 仓库运行目录解析线程化（同日补充）

`_resolve_ai_repo_runtime_settings` 同样改为"同步实现体（`_resolve_ai_repo_runtime_settings_sync`）+ 异步门面"：实现体内含同步 git 子进程调用——分支校验、worktree 创建、**首次场景 bare clone（timeout 1800 秒）/ fetch（timeout 600 秒）**，是整条 AI 链路上最长的潜在阻塞点（首次任务或新仓库首用时可达分钟级）。mapping 的解析结果回写在线程内完成（该 dict 为当前请求链路独享，无跨协程并发写）。`handle_request` 唯一调用点改为 `await`；`test_ticket_ai_auth_diagnostic` 的 patch 桩同步改为协程 `side_effect` 形式。

### 3. 服务端心跳 ping 限时（server/module_qtr/controller/agent_controller.py）

心跳循环内对每个 Agent 的 `send_text` ping 增加 `asyncio.wait_for` 超时保护（新常量 `HEARTBEAT_SEND_TIMEOUT_SECONDS = 5`）。发送超时按原有"发送失败"分支立即判定该 Agent 离线并移除连接，保证单个冻结连接不再拖住整个心跳循环（其余 Agent 的 ping、离线判定、分片注册表清理不受影响）。

## 修复后行为

- AI 分析任务下发带整包日志、Web 端远程查看/搜索客户端大日志时，Agent 事件循环不再被冻结，心跳保持新鲜，服务端不会误判离线；
- 即使连接因真实网络原因断开，Worker 仍在客户端后台线程执行，结果经待补交清单 → 重连补交 → Redis 结果缓存 → 恢复扫描任务（`module_task.scheduler_maintenance.scan_pending_recovery_ai_tasks`）自动写回，链路不变。

## 恢复扫描任务调度建议

- 任务键：`module_task.scheduler_maintenance.scan_pending_recovery_ai_tasks`；
- 建议 60 秒 ~ 2 分钟间隔（种子 SQL `server/sql/20260914_ticket_ai_recovery_scan_task.sql` 为 60 秒）；
- 任务必须存在：超期置败兜底也由它执行，缺失时 pending_recovery 任务永久滞留；
- 修改间隔在「任务调度」页面直接改即可，无需重启。

## 验证

- `py_compile` 三个改动文件通过；服务端 `ruff check` 通过；
- 客户端新增行为验证测试 `client_new/tests/test_p0_async_facade.py` 4 项全部通过（异步门面行为与原同步实现一致：清单/穿越拦截/未知命令、zip 解压产物、窗口命中、摘要落盘）；
- 客户端新增真实 git 场景测试 `client_new/tests/test_p0_resolve_settings_threaded.py` 4 项全部通过（localRepoPath 直连、分支不一致派生 worktree 且不污染源仓库、无远端时分支缺失明确报错、仓库缺失明确报错）；
- `test_ticket_ai_auth_diagnostic` 的 `_resolve_ai_repo_runtime_settings` 桩同步更新为协程 `side_effect`，13 项全部通过；
- 客户端测试套件 97 passed，3 个失败均为存量问题（`test_agent_file_service` 两个 error_code 语义漂移、`test_ticket_ai_result_retry` 一个测试桩签名落后于 `_prepare_ai_home` 新增参数），与本次改动无关（本次 diff 未触碰相关函数）；
- 服务端 `tests/test_agent_dispatch_service.py` + `tests/test_ticket_ai_active_lock.py` 13 passed。

## 遗留风险

- 心跳 ping 超时 5 秒为保守值：若个别 Agent 机器负载极高导致偶发超时，会按"发送失败"立即判离线，与原"发送异常即判离线"的语义一致，仅把"永久挂住"收敛为"5 秒后判离线"；
- worktree 根目录取 `AgentConfig.ticket_ai_workspace_root`（配置优先于 mapping.workspaceRoot），自动化测试注入临时仓库时会在真实配置根下产生 worktree 残留（测试后需清理），属既有设计行为非本次引入。
