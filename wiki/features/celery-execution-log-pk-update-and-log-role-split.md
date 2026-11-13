# 定时任务执行日志防覆盖与服务端日志按进程分文件设计

> 2026-11-13 实施。两个问题同源（prod 任务 2000023 排查），一并落地：
> ①Celery 执行日志按业务键批量更新导致跨记录覆盖；②loguru sink 路径启动时求值固化导致日志目录/文件跨天不切换。

## 问题一：执行日志三键 UPDATE 覆盖 skipped 记录

### 现象与根因链（prod 实证）

任务 2000023（cron 每天 07:00）2026-11-13 执行：

1. 07:00:00 beat 派发，worker 开始执行，写第一条执行日志（running）；
2. 任务实际运行 2h22m（`task_memory_finish duration_ms=8525494`，09:22:05 完成）；
3. **08:00 整**：`task_acks_late=True`（`config/celery_app.py:51`）下消息一直 unacked，Redis broker 可见性超时（celery 5.4 Redis transport 默认 3600 秒，代码未配置 `broker_transport_options` 覆盖）到期，**原消息被重投递**；
4. 重投递实例进入 `execute_registered_job`，并发锁检查失败（7 点实例持锁且心跳健康）→ 插入第二条执行日志（status=skipped「任务并发冲突，已跳过」）。**防重闸门本身正常，任务没有双跑**；
5. 09:22:05 七点实例完成，`_update_execution_log` 按 `(task_id, owner_type, celery_task_id)` 三键 UPDATE——重投递实例的 `celery_task_id` 与原消息相同（重投递的是同一条消息），**两条记录全命中被整行覆盖**：
   - skipped 行 trace_id 被覆盖为 `job-9442b210` → 两条调度记录 TID 相同；
   - status 覆盖为 success → 8 点记录"变成执行成功"（create_time 仍是 08:00）。

### 修复方案（方案 C：按主键更新）

决策记录：方案 B（`task_acks_late=False` 消灭重投递源）因副作用被否——执行中重启服务会让 running 记录永不收敛（用户拍板暂缓）；方案 A（调大 visibility_timeout）因任务可能跑十多个小时，超时值无法合理设定被否。方案 C 只消灭"覆盖"这个实际危害：

`server/module_task/celery_tasks.py`：

- `_create_execution_log` 返回新插入行主键（失败返回 None）；
- `execute_registered_job`：try 开头 `running_log_id = None`（防 `memory_observer.start` 前置异常时 NameError），创建 running 日志后记住主键；终态/异常两处 `_update_execution_log` 传 `execution_log_id=running_log_id`；
- `_update_execution_log`：主键非空按主键精确更新；为 None（降级兜底）按业务键过滤并**强制叠加 `finished_at IS NULL`**（只更新未终态行），order by id desc limit 1。仍查不到时按旧逻辑补插新行。

重投递现象本身仍在（skipped 记录每个整点产生一条），但记录不再被覆盖，调度记录与实际执行一一对应；若未来实施 B 方案，本修复仍独立成立。

### 残留风险

- worker 崩溃时该任务执行日志可能停在 running（无收敛扫描任务）；重投递 skip 记录会随任务时长每个整点累积一条（可通过查 `celery_task_id` 相同 + status=skipped 识别）。
- `allow_concurrent=True` 的任务运行超 1 小时会**真实双跑**（锁不拦），配置长任务时须注意。

## 问题二：日志目录固化为启动日 + 多进程同名文件

### 根因

`server/utils/log_util.py` 旧实现 `logger.add(get_log_path(), rotation="500 MB", ...)`：

- `get_log_path()` 在进程 import 时求值一次，返回"启动当天"目录的固定字符串——loguru 一直写这个路径，**跨天不切换**（历史版本 f3fd10a3 之前的 `{time}` 模板 + `rotation="00:00"` 行为被改丢）；
- rotation 只按大小触发，轮转后 loguru 把写满文件改名归档、继续写原固定路径 → 单文件内容横跨多天（prod 395MB 文件从 11-12 22:01 连写到 11-13 09:52）；
- supervisord 三进程（fastapi/celery-beat/celery-worker）各自 import 各自求值：启动日不同则目录不同、启动日相同则同目录同名 `app.log`——loguru 不支持多进程共用文件 sink，rotation 改名会互相踩。

### 修复设计

`server/utils/log_util.py` 重构三要素：

1. **`LOG_ROLE`**：读 `QTR_METRICS_ROLE` 环境变量（supervisord.conf 三个 program 已注入 api/celery_beat/celery_worker，此前仅 metrics 模块消费），文件名带角色后缀实现进程隔离；本地开发回退 `api`。
2. **`{time:YYYY-MM-DD}` 模板路径**（`build_log_sink_path`）：loguru 每次轮转时重新渲染模板，新文件自动落入当前日期目录。
3. **自定义 rotation 回调 `_make_size_or_day_rotation`**：loguru 单 sink 只支持一个 rotation 条件，"500MB 或跨天"需自定义回调：
   - 签名必须是 `(message, file)`——loguru 0.7.2 `_file_sink.py:203` 以两参调用（⚠️首版按文档单参实现，真实集成测试抓出 TypeError）；
   - `file` 参数是 loguru 当前打开的文件路径对象，作为大小/目录判据最可靠；回调闭包维护 `current_file` 状态仅用于轮转后自推下一个路径（loguru 不向回调暴露改名后的新路径，需按触发消息 record time 预渲染）；
   - 判据：文件大小 ≥ 500MB，或文件所在日期目录名 ≠ 本条日志 record time 日期；
   - enqueue=True（Linux）时写入串行无竞争；Windows（enqueue=False）用锁保护状态。
   - `get_log_path`（内存诊断快照等非 loguru 场景）保留即时求值语义，同步加角色后缀。

### 读端适配（`server_log_service.py`）

- 白名单从固定名 `{"app": "app.log", ...}` 改为前缀正则 `^(app|error|mock)(?:-[A-Za-z0-9_]+)?\.log$`，兼容旧无后缀文件；
- `logType` 复合类型 `app-api` / `app-celery_worker`：前缀 + 可选角色段；解析失败（前缀不在白名单/角色段非法字符）报 `TYPE_INVALID`，保持路径穿越防护；
- 三级回退：`{前缀}-{角色}` 精确 → `{前缀}-{本机角色}` → 无后缀旧名 → 该前缀任意角色文件（按名排序第一个）→ 历史平铺文件；
- `list_files` 返回的 `type` 为复合代码（去 `.log` 全名），前端据此渲染。

### 前端适配（`web/src/views/monitor/serverLog/index.vue`）

- 类型选择器动态生成：`loadTypeOptions(date)` 拉文件清单按 `type` 聚合，标签带进程标注（「运行日志（worker）」，celery_ 前缀剥离）；白名单外文件（type 为空）与 0 行文件不出选项；
- 切日期自动重建选项，当前类型不存在时自动切第一个可用类型；
- 旧前端（未重建 dist）传纯前缀 `app` 时后端回退本机角色文件，单角色部署（本地开发）行为不变——前端可独立灰度。

## 文件名演进对照

| 场景 | 旧 | 新 |
|---|---|---|
| prod api 进程 11-13 | `logs/2026-11-12/app.log`（启动日固化，跨天混写） | `logs/2026-11-13/app-api.log` |
| prod worker 进程 | 同目录 `app.log`（与 api 同名不同进程，或不同目录难对号） | `logs/2026-11-13/app-celery_worker.log` |
| 轮转归档 | loguru 时间戳改名，内容跨天 | 同机制，但归档文件归属其起始日期目录 |
| 内存诊断快照 | `memory_snapshot_{role}_{ts}.log`（无角色段） | 同名但 role 来自 LOG_ROLE（不变） |

## 验证记录

- rotation 回调 5 场景冒烟 + loguru 真实 sink 集成（写入/角色后缀/日期目录/跨天判定/大小判定/状态推进）全过；
- 读端 7 项（复合类型/纯前缀回退/角色不匹配回退/非法拦截/增量/搜索/分页）全过；
- `test_celery_job_trace_id.py` + `test_celery_schedule_parser.py` 24 用例回归过；
- ruff 无新增问题（2 个 E501 存量）；`vite build --mode test` 过。

## 部署

服务端重启 + 前端重建 dist。无 SQL、无 Agent 改动、无配置变更。prod 首次重启后三进程各自落 `logs/当天/app-{role}.log`，旧启动日目录中的旧文件保持原状（retention 7/30 天自然清理）。
