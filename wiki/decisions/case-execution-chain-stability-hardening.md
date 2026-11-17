---
title: 用例执行链路稳定性加固
type: decision
source_type: code
created: 2026-11-10
updated: 2026-11-10
---

# 用例执行链路稳定性加固（2026-11-10）

## 背景

针对用例执行链路的稳定性/资源/性能分析（见会话内报告），实施以下加固。涉及四个批次：

- 批A：手动终止链路修复 + 结果 writer 异常保护 + gather 加固
- 批B：步骤超时兜底（默认 5s，步骤级可覆盖）
- 批C：Redis 停止检查客户端单例化 + 断言 JSON 缓存
- 批F：残留同步点收尾（push_async 切换、历史接口线程池化、gc 移线程池）

## 追加：手动执行停止功能（2026-11-11）

### 背景

批A修复后，定时任务可通过任务页「执行中任务→终止」真正停止；但手动执行（`/hrm/runner/test`）不在 Celery 任务体系内（`global_vars._task_id=0`），既无停止入口也无停止通道。

### 方案：循环内标记 + 报告页停止按钮

- **运行标识**：手动执行以 `report_id` 为唯一运行标识（报告执行开始即创建）；
- **停止标记**：Redis 键 `hrm:run:stop:{report_id}`（独立前缀，与定时任务的 `celery:task:stop:{task_id}` 空间隔离；ID 空间类型不同但语义分开更干净），载荷含操作人与时间，TTL 600s 兜底；
- **能力函数**：`runtime_control.py` 新增 `request_run_stop / is_run_stop_requested / clear_run_stop`，复用既有单例客户端；
- **检查点接入**：`runner_service.py` 三处检查点（run_by_batch 每项目、_run_worker 每用例、run_by_concurrent 生产者每用例）统一扩展为"task_id 或 report_id 任一命中即停"，worker 侧命中后优雅退出（复用批A机制），生产者侧命中后 `_stop_all_workers` 整组取消并抛 `TaskStopRequestedError` 走报告中止收尾；
- **停止接口**：`POST /hrm/runner/stop`（权限 `hrm:case:run`），校验报告存在且状态=running(9) 后写标记；`ReportRunStopModel.report_id` 兼容字符串 BIGINT 入参（前端按字符串传避免精度丢失）；
- **前端**：报告页（hrm/report）状态=running 的行操作列新增「停止执行」按钮（icon SwitchButton，`String(reportId)` 传参），确认弹窗后调用并刷新列表。

### 语义边界

- **停止粒度 = 用例间**：正在执行的用例会跑完（配合批B步骤超时 5s，单用例最长阻塞有限）；未开始的用例直接丢弃；
- **已产生结果不丢**：writer 在取消前 flush 缓冲，已执行用例的结果正常落库；
- **报告状态**：停止后走 `run_by_async` 的 `TaskStopRequestedError` 分支（批A修复），当前状态记为 failed；与"失败"的区分暂用 last_message/日志体现，未新增"已中止"状态枚举（可选后续增强）；
- **同步模式可用**：isAsync=false 时执行阻塞 HTTP 请求，但停止检查在独立 Redis 键上，报告页另开会话仍可停止。

### 验证

- ruff 零新增（3 个报错均为存量行）、AST 通过、pytest 全量与基线一致（1F/6E 存量）；
- 冒烟：run 停止键构建/零值短路、ReportRunStopModel 字符串 BIGINT 归一化通过；
- 前端 vite build exit=0。


## 决策与实现

### 1. 手动终止链路（批A）

**根因**：`run_by_batch` 的 `except Exception` 会吞掉 `TaskStopRequestedError`（RuntimeError 子类），导致 `run_by_async` 的中止分支成为死代码；生产者在加载阶段检测到停止标记时，已创建的 worker/writer 协程未被取消，队列中最多 500 条用例会继续执行并写库。

**修复**（`runner_service.py`）：
- `run_by_batch` 增加 `except TaskStopRequestedError: raise` 前置分支，停止异常原样上抛；
- `_run_worker` 检测到停止标记不再抛异常，改为丢弃余量、向结果队列投递 None 后优雅退出；终止信号的传播由生产者统一负责；
- `run_by_concurrent` 新增 `_stop_all_workers()`：非阻塞清空执行队列 → cancel 全部 worker 与 writer → gather 收尾；生产者循环在停止检测点与 CancelledError 分支调用；
- `asyncio.gather(*tasks, return_exceptions=True)` 收集 worker 退出，`TaskStopRequestedError` 统一识别上抛，其他异常记日志不再跳过 writer 等待；
- 中止后报告状态由 `run_by_async` 的 `except TaskStopRequestedError` 分支正确收尾（此前为死代码）。

### 2. 结果 writer 异常保护（批A）

`_run_result_write_worker` 的批量落库抽取为 `_flush()`：失败重试一次，仍失败记入 `stats["write_failed"]` 并放弃该批，writer 不中断消费；`run_by_concurrent` 返回值追加 `write_failed`，`run_by_async` 在失败条数 >0 时输出提示日志。**语义**：写库失败的结果明细会丢失（无法补救），但失败可见（日志+统计）而非静默跳过收尾。

### 3. 步骤超时兜底（批B，默认 5s）

**实测验证**（httpx 0.27.0）：请求级显式 `timeout=None` 会覆盖 client 级默认超时为无限等待；不传则使用 client 默认。因此只给 client 加默认超时无效，必须两处配合：
- `CaseRunModel` 新增 `step_timeout: float = 5.0`（默认兜底超时秒数）；
- `run_by_batch` / 调试链路的 `AsyncClient` 增加同级默认超时；
- `case_runner.teststep_other_config_handler` 未启用步骤级超时时由显式 `None` 改为传 `run_info.step_timeout`（步骤级 `time_out.enable` 启用时仍优先用步骤配置值）；
- WebSocket 步骤：`websockets.connect(open_timeout=ws_timeout, close_timeout=10)` + 每次 `recv` 用 `asyncio.wait_for` 包裹，超时值与 http 步骤同口径。

**用例超时与兜底优先级**：步骤级 time_out（启用时）> `step_timeout` 默认 5s。此前未配置超时的请求可无限挂死并占死信号量槽位，现在最长 5s。

### 4. Redis 停止检查客户端单例化（批C）

`runtime_control.is_task_stop_requested` / `clear_task_runtime_state` 每次调用新建 Redis 客户端（新 TCP 连接+AUTH+SELECT），每条用例调用 2 次，大任务下数千次短连接。改为模块级单例 `get_runtime_client()`（redis-py 客户端线程安全且内置连接池）。

**并发安全性结论**：所有命令都以 `task_id` 隔离键名（`celery:task:stop:{task_id}`），多个任务/用例并发共用一个客户端**不存在串数据问题**；单例只是复用连接池，不改变任何键的读写语义。

### 5. 断言 JSON 缓存（批C）

`RequestRunner` 新增 `_response_json_cached()`：首次调用 `Response.json()` 后缓存，`__get_validate_key` 中 `json`/`json.`/默认 jmespath 分支全部走缓存。同一响应 N 个断言只解析一次。缓存发生在 validate 首次调用时，与既有"hook 修改 response.body 后再校验"的语义一致。

### 6. 残留同步点收尾（批F）

- `TestResultPushHandler` 新增 `push_async`（配置主键查询经 `run_in_threadpool`，发送走 `MessageHandler.push_async` → AsyncClient）；执行链路 3 个调用点（成功/失败/接口异常）全部切到 `push_async`，接口异常分支用 `asyncio.create_task` 旁路化；
- `run_history_detail` / `run_history_del` 的同步 DAO 与大 JSON 解压经 `run_in_threadpool` 包装；
- `run_by_batch` / `run_by_async` 的显式 `gc.collect()` 移入线程池。

## 明确不做/暂缓

- **执行链路 DAO 换 AsyncSession**：`CaseInfoHandle/CaseInfoToRun/InToOut` 体系硬编码同步 Session 并纵向渗透（14 处 DAO 调用点 + handler 签名），改造是跨 6+ 文件的连锁变更；且 AsyncSession 不可跨并发协程共享，每个 worker 协程需独立会话。现有 `run_in_threadpool` 模式已把阻塞转移到线程池，收益/风险比不成立，维持现状。
- **套件 N+1 批量化**（暂缓）：存在单用例参数化拆解后达数十万行的场景，一次性 `in_` 全量拉取 case+参数化数据有内存风险，需先设计分批加载方案再实施（见下方"套件 N+1 内存疑虑答复"）。
- **日志/响应截断**：按用户约束，日志与请求响应是关键证据，一律不截断；原方案中"按级别短路 DEBUG 序列化""响应体单份存储""run_detail 按字节切批"未实施，仅保留分析结论。

## 验证

- httpx 超时覆盖语义：本地脚本实测 3 场景（显式 None=无限等待 / 显式值生效 / 不传用 client 默认）；
- ruff：改动前后错误数一致（20 个存量），零新增；
- pytest 全量：`1 failed, 1181 passed, 6 errors` 与改动前基线**完全一致**（失败项为飞书事件派发引擎测试与 post_async 的 sqlalchemy 存量问题）；
- 冒烟：`CaseRunModel.step_timeout` 默认 5.0、Redis 单例同一实例、worker 无停止异常抛出、push_async 存在，全部通过。

## 影响面

- 定时任务与手动执行的**步骤默认超时从无限变为 5s**：依赖长响应接口（>5s）的存量用例，如果步骤未配置 time_out，将从"一直等"变为"5s 超时失败"。此类用例需在步骤级显式配置更长的超时时间。
- 停止任务后报告状态语义修复：此前停止被记为"失败"，现在正确走"已中止"分支。

## 追加：孤儿报告停止兜底（运行态心跳，2026-11-11）

### 缺口

停止接口只写 Redis 标记 `hrm:run:stop:{report_id}`，依赖执行循环消费。若执行实例已死亡（服务重启/进程崩溃），标记无人消费、600s TTL 过期后报告永久卡在 running(9)，点停止看似成功实际状态永远不变。用户要求：**点停止必须至少保证状态被修改**。

### 方案：运行态心跳 + 停止接口两阶段判定

1. **心跳**：`run_by_async` 报告落库后启动 daemon 线程，每 30s 刷新 `hrm:run:state:{report_id}`（TTL 90s，载荷含 heartbeat_at）。实例死亡后心跳停更、键在 TTL 内自然过期——"键是否存在"即执行实例存活判定。模式与定时任务 `celery:task:state:{task_id}`（celery_tasks.py `_refresh_task_runtime_state`）一致。执行 finally 中 `stop_event.set()` + `clear_run_state`，正常收尾的报告走"非执行中"拦截不会被误判孤儿。
2. **停止接口两阶段**（`runner_controler.stop_run`）：状态=running 校验通过后先查 `is_run_alive`——
   - **存活** → 写停止标记（原行为），提示"将在当前用例执行完成后中断"；
   - **孤儿**（键不存在）→ 写停止标记（安全兜底）后**直接修正**报告状态为已终止 warnings(7)，保留已有统计（total/success 空值按 0），test_duration 按 0 兜底，提示"执行实例已停止（服务重启或异常退出），状态已直接修正"。
3. **异常安全侧**：Redis get 抛异常时 `is_run_alive` 返回 False（判死），但写标记会同步失败并提前报错返回，不会误改状态；Redis 正常时误判窗口 = TTL 90s 内的极端时序，方向安全。

### 边界说明

- 已终止(7) 状态消费者此前已审计过：统计/DAO 过滤/推送/前端均无硬编码依赖，复用安全。
- 孤儿分支修正的状态由控制器直接写库（与中止分支的 service 侧写库语义一致，保留统计不清零）。
- 心跳线程为 daemon，服务关闭不阻塞；每报告一个线程，手动执行并发量级下开销可忽略。

### 验证

- ruff 零新增（3 个存量）；pytest `1F/1181P/6E` 与基线完全一致；
- 内存桩冒烟：判死/判活/清理/异常安全侧通过（dev Redis 192.168.100.12:6633 当日不可达，真实 Redis 冒烟待部署后验证）。

## 追加：手动停止死锁事故修复（优雅停机+排水模式，2026-11-13）

### 事故现象

prod 报告 2071350832389120 手动执行无法停止：连续 5 次点停止均返回"停止指令已发送"，报告永远卡执行中；error.log 同秒出现恰好 10 条 `local variable 'step_data' referenced before assignment`（10 = worker 数）。

### 根因链（三缺陷叠加）

1. **`_stop_all_workers` 硬 cancel worker+writer**（runner_service.py）：cancel 把 `CancelledError` 打进正在执行用例的步骤循环；worker 收尾仍向 result_queue 投递结果，writer 已被同时取消无人消费 → result_queue(600) 满 → worker 卡死在 put → gather 永不返回 → `TaskStopRequestedError` 永远抛不出 → 报告卡 running。
2. **case_runner 步骤循环**：`step_data` 未预绑定 + `except Exception` 接不住 BaseException → CancelledError 被步骤循环 finally 的 `UnboundLocalError` 掩盖成"用例执行失败"（error.log 那 10 条的来源，1 条 = 1 个 worker）。
3. **心跳独立存活**：执行链死锁但进程活着，心跳照跳 → 后续点停止全部走"存活→只写标记"分支，标记无人消费，永远无法自愈。

### 修复（三处）

1. **P0-A `_stop_all_workers` 改优雅停机**：不再 cancel——清空执行队列 → 投 worker_count 个 None 哨兵 → gather 等 worker 自然退出（在途用例跑完，步骤超时 5s 兜底）→ 等 writer 消费完剩余结果后自然收尾。writer 全程存活，任何 put 都有消费者，死锁不可能发生；**在途用例结果完整落库**（优于原硬取消丢结果）。
2. **worker 排水模式**：检测到停止标记不再 `put None; break` 直接退出（队列满时生产者阻塞在 put 到不了检查点、worker 全退出后剩余用例无人消费 = 第二种死锁形态），改为丢弃当前项 `continue` 排水，直到哨兵 None 才退出。
3. **P0-B case_runner 加固**：循环体开头 `step_data = step` 预绑定（finally 引用永远有值）；`except asyncio.CancelledError: raise` 前置分支保留取消语义，不再产生误导性"用例执行失败"日志。
4. **P1 writer 兜底 flush**：主循环包 try/except CancelledError，被取消（服务重启等意外场景）时先 flush 缓冲再传播取消。

### 停止检查粒度澄清（用户疑问）

参数化展开（`get_case_info_batch` → `get_parameters_case` → `load_table_iter`）是三层 async generator，SQL 参数化游标 1000 行/页**逐行 yield**；生产者的停止检查在**每行子用例产出后**的循环顶，不需要等整个用例展开完。展开与消费天然并行（队列满时生产者背压阻塞，worker 持续消费）。worker 排水模式保证生产者从背压中恢复后必然到达检查点。

### 已知边界（后置）

生产者卡在超大用例**单页 SQL 查询内部**（1000 行/页的 DB 查询本身）时，需等该页返回才能检查标记——DB 查询有数据库侧超时兜底，量级可控，单独评估。

### 存量处置

事故报告对应 pod 内协程已永久挂起，需重启 pod；重启后心跳 90s 过期，点停止走孤儿分支自动修正，或直接 SQL 改状态。重启同时带上本次修复。

### 验证

- ruff 零新增（14 个存量）；pytest `1F/1204P/6E` 与基线一致（runner 相关 25 测试全过）；
- 拓扑复现脚本（临时，已删）：背压队列 maxsize 故意小于用例数模拟事故现场——旧行为 producer 未完成（半死锁形态），新行为 producer 完成且 5s 内收敛。
