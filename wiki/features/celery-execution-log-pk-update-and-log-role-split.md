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

---

## 追加（同日第二批）：投递语义改至多一次 + 孤儿报告自动收敛

> 承接上文方案决策的落地。方案 A（调 visibility_timeout）/B（acks_late=False）详细对比见更新记录
> `web/public/docs/updates/2026-11-13-定时任务至多一次投递与孤儿报告自动收敛.md`。

### 决策链（用户拍板）

1. 方案 A 否决：任务会跑十多个小时，visibility_timeout 无法设合理值；且 A 下实例死亡后重投递消息会配合平台失联锁回收（`_recover_stale_task_lock` 主动清锁）**从头重跑**，重跑时机=超时值，不可控且有重复副作用风险。
2. 方案 B 顾虑撤销：最初否决理由是"执行中重启后 running 永不收敛"，实际 `_recover_stale_running_tasks`（celery_job_service.py:339，worker_ready 钩子 + 列表查询 + 手动执行三重触发）早已存在，任务/执行日志自动置 failed，B 与之完全兼容。
3. ack 与重投递均为 Celery/kombu 自带机制（Redis transport unacked 恢复循环），平台零自定义；`task_acks_late=False` 即"至多一次"语义，没有第三个折中配置。

### 实施内容

1. **`config/celery_app.py`**：`task_acks_late` True→False（附决策注释）。崩溃丢一轮由下一调度周期补偿。
2. **`module_task/runtime_control.py`**：新增 `filter_alive_run_states(report_ids)`——MGET 批量判活（异常返回空集合，靠调用方 90s 保护窗兜底）。
3. **`module_hrm/service/runner/runner_service.py`**：新增公共修正方法（判定与停止接口孤儿分支同口径）：
   - `fix_orphan_running_report(query_db, report_id, operator)`：单条修正——写停止标记兜底→status 置已终止(7)→统计按 0 兜底；内部自建会话二次校验 running 防并发重复修正；
   - `fix_orphan_running_reports(report_rows, operator)`：批量——筛 running→MGET 判活→心跳死且创建>90s（`RUN_STATE_TTL_SECONDS` 保护窗）→逐条修正。
4. **三个收敛入口（零定时任务）**：
   - 停止接口孤儿分支（runner_controler.py）：改调公共方法，新增并发兜底提示分支；
   - **报告列表惰性收敛**（report_controler.py report_list）：分页含 running 行才触发，MGET 一次往返；无 running 零开销；失败仅 warning 不影响列表。App 共用 `/hrm/report/list` 顺带受益；
   - **worker_ready 钩子**（celery_tasks.py）：重启完成后扫存量 running 报告收敛（同步钩子内 `asyncio.run` 执行 async 方法）。
5. **心跳归属确认**：心跳线程挂 `run_by_async`（报告创建后启动，daemon 每 30s 刷 `hrm:run:state:{report_id}` TTL 90s），手动执行与定时任务（`job_run_test`→`run_by_async`）共用，两链路报告均可收敛。任务配置页「锁超时(秒)」lockTtlSeconds 语义不变（锁初始 TTL + 续租值），继续有效。

### 验证记录（第二批）

- 孤儿收敛 6 场景单测（零开销分支/存活不修/批量修正+统计兜底/保护窗/Redis 故障/口径一致性）全过；
- celery 24 用例回归过；ruff 新代码零问题（修掉自查引入的 B905 zip strict）；
- 真实启动顺序（`import server`）导入过、acks_late=False 生效确认；直 import login_service 的循环导入为存量问题（基线复现，真实入口 server.py 固定顺序规避）。

### 残留风险

- 无人查看列表且服务长期不重启时，孤儿报告不会收敛（可接受：发现即修语义）；报表统计若依赖 status 需注意该窗口。
- `worker_cancel_long_running_tasks_on_connection_loss` 等相关配置未动（threads 池 + 默认值下行为可接受）。

---

## 追加（同日第三批）：common/permission 循环导入根治

### 病根

`import module_admin.service.login_service` 单独执行必炸（第二批验证时实锤的存量问题）。循环链：

```
login_service → api_key_service → common.permission(__init__ 第1行拉起 auth_check)
→ auth_check.py:8 → login_service
```

唯一病根边是 `common/permission/auth_check.py` 顶层 `from module_admin.service.login_service import LoginService`（仅在 `Depends()` 默认参数中使用，装饰求值期才需要）；包 `__init__` 的转发 re-export 让"只要 registry 的" api_key_service 也被迫加载 auth_check。此前靠 server.py 的固定导入顺序掩盖。

### 方案对比（用户解除不顺手不改约束后复盘）

- **Branch 1（采纳）：层级归位**。病根本质是层级倒挂——common（公共层）反向依赖 module_admin（业务域）。把"强制依赖 login_service 的三个文件"迁回 module_admin：
  - `auth_check.py` 实现本体合并进 `module_admin/aspect/interface_auth.py`（原转发壳删除，58 个控制器 import 路径零改动）；
  - `route_scanner.py` → `module_admin/service/menu_permission_scanner.py`（isinstance 依赖鉴权类，归属本域）；
  - `sync.py` → `module_admin/service/menu_sync_service.py`（直接写 SysMenu 表，本就是 module_admin 域的事）。
  - `common/permission` 收缩为**纯定义注册层**（model + registry，零业务依赖），`__init__` 不再 re-export 鉴权类。
- **Branch 2（否决）：registry 拆独立包**。只剪断这一条边，common→module_admin 倒挂仍在；权限域拆两包；9 个 perms.py + api_key_service 全改导入；还要加转发层（AGENTS.md 禁止 re-export shim）。

### 修后依赖方向（完全单向）

```
controllers/perms → common.permission(纯定义)
module_admin.aspect.interface_auth → login_service → api_key_service → common.permission.registry(纯)
module_admin.service.menu_sync_service → registry + scanner + SysMenu
```

### 引用面变更（共 6 处）

interface_auth.py（壳→本体）、server.py、security_2fa_controller.py、tests/test_memory_leak_fixes.py（引导导入换新路径）、modules/configuration_task/perms.py（docstring 路径订正）、common/permission/__init__.py（收缩）。

### 验证

- 独立 `import module_admin.service.login_service` 成功（环根治）；
- 纯净进程导入 `common.permission` 后 sys.modules 无任何 module_* 泄漏；
- `import server` 成功 + 路由权限扫描识别 313 权限码/632 路径（切面 isinstance 判断在新位置仍生效）；
- 鉴权行为回归：超管通配/精确命中/未授权拦截/PermDef 归一/列表 any 模式全过；
- 44 个直接相关测试 + 全量 1204 过（1 failed + 6 error 均为存量：feishu 引擎压力用例 stash 基线同炸、其余 dev 库连不上）；ruff 全过（含 I001 导入排序修正）。

---

## 追加（11-14）：方案 C 两处实现缺陷修复（prod 实证）

### 暴露过程

17a5b2d3 部署后 prod 日志刷 `更新任务日志失败：type object 'CeleryTaskExecutionLog' has no attribute 'id'`，
所有执行日志终态更新静默失败、全部卡 running（任务行 last_status 正常，任务显示成功——与 2026-11-13 深夜
32339500 卡"执行中"现象同源，当时误判为重投递双行，实为下述缺陷）。

### 缺陷一：主键列名写错

模型主键是 `log_id`（celery_job_models.py:81），方案 C 代码写了 `row.id` 和
`CeleryTaskExecutionLog.id`：create 返回主键时 AttributeError 被吞恒返回 None；
降级分支同样写错再抛同错误。终态更新整体瘫痪。

### 缺陷二：降级分支 Query.update() 带 limit 非法

降级路径 `order_by(log_id.desc()).limit(1)` 直接接 `.update()`，SQLAlchemy 抛
`InvalidRequestError: Can't call Query.update() when limit() has been called`——即使缺陷一修好降级路径也不工作。

### 修复

celery_tasks.py `_create_execution_log`/`_update_execution_log`：
- `row.id`→`row.log_id`、`CeleryTaskExecutionLog.id`→`.log_id`（附注释防再犯）；
- 降级分支改为先查出目标行主键（业务键+未终态+order by log_id desc first），再按主键 update——
  绕开 limit+update 限制，语义不变。

### 为什么本地没测出来

24 个回归用例全部 mock 掉 DB 层，`row.id` 这类属性错误只有真实 ORM 加载/flush 才暴露。
补验方式：真实 SQLAlchemy + SQLite 内存表跑 create→主键更新/降级更新/全终态不误伤/同键取最新四场景全过。
教训：**改 SQLA 查询代码的验证必须过真实 ORM，mock 测试对属性/方言错误零防护**。

### 部署与存量处理

- 部署：仅服务端重启（可与 cfd290e8 一起发）。
- 存量修数：17a5b2d3 部署后产生的卡 running 执行日志（status='running' 且所属任务已终态）需一次性
  置 failed；此后新执行不再产生。
