---
title: 异步化改造（阶段1+2：基础设施与岗位试点）
type: feature
source_type: code
created: 2026-09-29
updated: 2026-09-29
related_files:
  - server/config/database.py
  - server/config/get_db.py
  - server/utils/async_io_util.py
  - server/utils/page_util.py
  - server/module_admin/dao/post_dao.py
  - server/module_admin/service/post_service.py
  - server/module_admin/controller/post_controler.py
  - server/tests/test_post_async.py
---

# 异步化改造（阶段1+2+3a：基础设施、岗位试点与 admin 简单子域）

## 背景

平台原有后端基于同步 SQLAlchemy（pymysql/sqlite3）+ 同步 httpx 构建，FastAPI 路由虽多为
`async def`，但内部直接调用同步 service/DAO，事件循环长期被数据库 IO 阻塞。本次改造目标：

1. MySQL 驱动切换为异步驱动（aiomysql，兼容 OceanBase MySQL 模式）；
2. httpx 同步调用改异步；
3. 所有阻塞性 IO 改异步；
4. 接口全链路 `async + await`，不在入口使用 `run_in_threadpool` 兜底。

改造在 `feature/async-stack` 分支进行，分六个阶段推进（0 基线 / 1 基础设施 /
2 试点 / 3 按域铺开 / 4 httpx / 5 后台与 Celery / 6 清理）。

## 阶段1：双引擎基础设施

`server/config/database.py` 采用**双引擎策略**：

- 同步引擎 `engine`/`SessionLocal` 保留：供 Celery worker、启动期 DDL（`_ensure_*` 系列）、
  脚本与未改造域使用；
- 新增异步引擎 `async_engine`（`mysql+aiomysql://` 或 `sqlite+aiosqlite://`）与
  `AsyncSessionLocal`（`async_sessionmaker`，`expire_on_commit=False` 防止响应序列化时
  MissingGreenlet）；
- SQLite 后端时两个引擎都注册 `utf8_general_ci` 排序规则与 `PRAGMA foreign_keys`；
  异步引擎的监听器挂在 `sync_engine` 上（SQLAlchemy 2.0 约束），协程操作经适配层
  `run_async` 执行。

`server/config/get_db.py`：

- 新增 `async_get_db` 异步依赖，事务语义与 `get_db_pro` 完全一致（成功 commit /
  异常 rollback / finally close）；
- 删除从未被引用的 `AsyncSessionProxy` 假异步包装（按 AGENTS.md 禁止 shim 规则）。

`server/utils/async_io_util.py`（新增）：`run_blocking`（`asyncio.to_thread` 包装
paramiko/py7zr/openpyxl/quickjs/bcrypt/psutil 等阻塞库）、`is_async_callable`、
`read_file`/`write_file`/`read_bytes` 异步文件工具。

`server/utils/page_util.py`：新增 `AsyncPageUtil.paginate`（面向 `AsyncSession` +
`select` 语句，count 复用 where 子查询）；原同步 `PageUtil.paginate` 保留供未改造域使用。

## 阶段2：岗位（Post）域试点

以 module_admin 的岗位管理作为首个完整改造样板，三层全部异步化：

- **DAO**（`post_dao.py`）：`db.query()` 全部改 `select()+await db.execute()` 风格，
  增删改用 `insert/update/delete` 语句；
- **Service**（`post_service.py`）：方法签名 `async def`，内部 `await` DAO；
- **Controller**（`post_controler.py`）：`Depends(get_db)` 换 `Depends(async_get_db)`，
  session 类型换 `AsyncSession`。

关联调用点迁移（过渡策略）：

- `login_service.__filter_valid_default_post_ids`：改 async 并通过
  `run_in_threadpool` 桥接（该链路的 query_db 仍为同步 Session，不与请求事务交叉）；
- `user_service.user_detail_services` / `edit_user_services`：改 async。posts 为只读
  下拉数据，通过**独立异步会话**（`AsyncSessionLocal`）查询，避免同步 Session 混用
  异步 DAO；其余 UserDao 同步调用保持在当前协程（与改造前行为一致，待 user 域
  整体异步化后消除）；
- `login_controller` 登录成功后更新最后登录时间改 `await edit_user_services`；
- `user_controller` 的 detail/edit 接口补 `await`。

## 验证结论（2026-09-29）

- `tests/test_post_async.py`（新增 6 用例）：async_get_db 事务语义、PostDao CRUD、
  PostService 业务规则、AsyncPageUtil 分页，全部通过；
- 全量回归：25 failed / 556 passed / 11 errors，与基线完全一致（均为存量失败）；
- E2E（sqlite + memory cache）：注册→登录→getInfo 全链路正常；
- aiomysql 与 OceanBase 的生产连通性验证待阶段3在 dev 环境执行。

## 后续阶段（未实施）

- 阶段3c：module_qtr → credential → configuration_task → module_hrm → ticket → unidata 按域铺开；
- 阶段4：httpx.Client → AsyncClient（14 个文件）；
- 阶段5：后台线程/Celery 桥接收口、27 处 SessionLocal 直接使用点审计；
- 阶段6：全局清理（`session.query` 残留 grep、删除过渡 run_in_threadpool 与双态方法）。

## 阶段3b（2026-09-29，commit 6c2b62b0）

module_admin 深度域横向铺开 + 全局鉴权链收口：

- **user/role/dept/menu/api_key 五域**：DAO（select 风格）→ service（全方法 async）→
  controller（`async_get_db`）三层完成。`user_dao` 的 `get_user_by_id/get_user_by_name`、
  `role_dao` 的 `get_role_by_id`、`dept_dao` 的 `get_dept_by_id`、`login_dao` 的
  `login_by_account` 保留**会话双态**（异步分支 + 原 query 同步分支）——它们被
  未迁移域同步链路引用，全部域收口后删除（阶段 6）；
- **鉴权链收口**：`LoginService.get_current_user` 的 `Depends` 切 `async_get_db`——
  全部接口的 JWT/API Key 鉴权不再阻塞事件循环；register/forget 密码链全 await 化，
  移除上一批的 `run_in_threadpool` 桥接；
- **GetDataScope 数据权限切面**：`__call__` 改 async + `async_get_db`，
  `in_(db.query(...))` 改 `in_(select(...))` 表达式（惰性执行，会话类型无关）；
- **AsyncPageUtil 多实体支持**：`_fetch_rows` 按查询列数分流——单实体走
  `scalars()`（旧行为），`select(A, B)` 双实体走 `all()` 保留 Row 配对，
  修复 `user/list` 的 (SysUser, SysDept) 联查结构；
- **共享 DAO 跨域兼容**：`ConfigDao.get_config_detail_by_key` 拆出
  `get_config_detail_by_key_sync` 显式同步变体，metrics 线程、ticket、unidata、
  ai_config 等未迁移域的 11 处同步调用点切换，消除协程泄漏
  （`test_memory_metrics` 的 mock 目标同步更新）。

**验证**：ruff 新增 0（总量 57 < 基线 66，顺手修复存量）；pytest 全量
556P/25F 与基线逐项一致；sqlite E2E：登录→鉴权→user/role/dept/menu/dict
增查 13 个接口全部 200，协程泄漏告警 0。

**教训记录**：迁移过程中两次脚本事故（heredoc 三引号截断产生字面 `\n` 损坏、
一次误用 `git checkout --` 丢失 user_service 改动），均从 git 恢复后用
脚本文件 + 容错断言方式重做；多实体分页语义（Row 双实体 → [dict, dict]）
通过与同步版 `CamelCaseUtil.transform_result` 行为逐行比对确认。

## 阶段3a（2026-09-29，commit ec2a9b6f）

module_admin 简单子域横向铺开，沿用岗位试点模式：

- **dict/config/notice/log 四个子域**：DAO（select 风格）→ service（全方法 async）→
  controller（`async_get_db`）三层完成；dict/config 的 redis 缓存刷新链一并 await 化；
  `get_redis.py` 启动期缓存初始化改用 `AsyncSessionLocal` 独立异步会话；
- **log_decorator（全局日志装饰器）**：落库调用 await 化；`log_service` 的两个
  add 方法做**会话类型自适应**——同步域的请求经装饰器传入同步 Session 时，
  通过独立同步会话 + `asyncio.to_thread` 落库（日志是独立事务，不跨线程共享
  请求会话）；
- **UserDao.get_user_by_id 双态化**（全局鉴权热路径，被 `LoginService.get_current_user`
  依赖链使用）：AsyncSession 走 select 异步实现（`_get_user_by_id_async`），同步
  Session 保留原 query 语义（`_get_user_by_id_sync`）——已迁移域与未迁移域的
  接口均可正常鉴权；
- ai_provider/api_key 域的密码校验点改用新增的轻量 `get_user_basic_by_id`
  （同步直查 SysUser 单表），不触碰双态入口。

**验证**：ruff 新增告警 0；全量 pytest 与基线逐项一致（25F/556P/11E 均存量）；
sqlite E2E：注册→登录→getInfo + dict/config/notice 增查全链路正常（响应结构、
分页 total、redis 缓存刷新均正确）。

## 阶段3b（2026-09-29，commit 6c2b62b0 / 3cc3706b）

admin 深度域（user/role/dept/menu）+ 鉴权链收口：

- **user/role/dept/menu DAO**：全量 select 风格；`get_user_by_id` 等
  全局热路径保持双态（`isinstance(db, AsyncSession)` 分流）；
- **user_service**：`user_detail_services` 的过渡期独立会话删除，直接复用
  `query_db`（此时已切 AsyncSession）；注册/找回密码链路全 await 化，
  `__filter_valid_default_post_ids` 改 async 后补上遗漏的 await（协程对象
  曾被塞进 AddUserModel 导致写入协程 repr）；
- **login_service.get_current_user 切 async_get_db**：全局鉴权依赖链完整
  异步化，请求生命周期内不再有线程池 DB 调用；
- **AsyncPageUtil 多实体分流**：`select(SysUser, SysDept)` 双实体分页此前
  用 `scalars()` 丢第二实体（user/list 报 KeyError），改为按列数分流，
  双实体走 `all()` 保留 Row 配对（CamelCaseUtil 后为 [user, dept] 列表）。

**验证**：ruff 新增 0；pytest 与基线一致；E2E user/role/dept/menu 全链路 200。

## 阶段3c-1（2026-09-29，commit b5b6eb9b）

Agent 域（module_qtr + module_hrm 的 agent 链路）：

- **AgentDao** 全量异步化 + `get_agent_by_id/get_agent_by_code` 双态；
- **qtr agent_controller**：3 个 DB 接口 + WebSocket 端点切 `async_get_db`，
  心跳循环改 `AsyncSessionLocal` + `await close()`；
- **双态不足的场景**：configuration_task、ticket AI 分析、case_data_handler
  等**同步域**调用 `async def` 只能拿到协程 → 拆显式同步变体
  `get_agent_by_code_sync` / `agent_detail_services_sync` 等 6 处调用点 +
  测试 mock 目标同步更新（mock 旧方法会静默绕过、真查询撞无表错误）。

**验证**：ruff 新增 0；pytest 与基线一致；E2E Agent 增查正常。

## 阶段3c-2（2026-09-29，本次）

credential 域（统一凭证）全链路异步化，含 httpx → AsyncClient：

- **CredentialDao**：全量异步化；`get_credential/get_binding` 保留同步变体
  （`*_sync`，供未迁移域过渡，阶段6删除）；`update_credential` 乐观锁用
  `result.rowcount == 1` 判定；
- **8 个 service**：credential（快照/版本/脱敏）、binding、audit、lease
  （`with_for_update` 改 `select(...).with_for_update()` + delete 语句化）、
  resolve（HTTP Header / Playwright storageState 投影）、writeback、refresh、
  login_chain 全部 async；
- **httpx 异步化**：refresh 的单次请求 `httpx.request(...)` →
  `async with httpx.AsyncClient(...)`；login_chain 的多步认证链
  `httpx.Client(...)` → `async with httpx.AsyncClient(...)`，Cookie Jar
  跨步骤延续语义不变（步骤间 Set-Cookie 自动进入后续请求）；
- **credential_controller**：15 个接口全部去除 `run_in_threadpool`，
  直接 `await` + `Depends(async_get_db)`；
- **外部同步调用点适配**（3 类模式）：
  1. 未迁移 async 方法内的调用（web_case 录制凭证三方法、runtime overrides）→
     方法本身改 async，调用链 await 化；
  2. 纯同步线程池段（configuration_task 的 `_prepare_run`/事件处理、
     resource_extended 的 SFTP 凭证解析、ticket 日志拉取/远端同步、unidata
     网关）→ 切 `*_sync` 显式同步变体；`_merge_stage_credential_seed` 因
     resolve 无同步版，内联了过渡桥 `_read_playwright_storage_state_sync`；
  3. 定时任务线程（scheduler_maintenance 的凭证刷新）→ 整段
     `asyncio.run(refresh_due_credentials(AsyncSessionLocal 会话))`，
     回写桥 `_run_writeback_in_fresh_async_session` 用独立异步会话（外层
     事务已 commit，避免会话交叉）；
- **测试**：login_chain/refresh 测试 mock 全部改 async（`async def` 替身 +
  `asyncio.run` 包裹）；httpx 请求替身改为捕获 `AsyncClient.request` 的
  `_FakeAsyncClient`（带 `__init__(self, *args, **kwargs)` 接收 timeout）；
  调度测试补建 `configuration_task_credential_mapping` 表并更新 mock 目标
  为 `get_agent_by_code_sync`；日志拉取重试守卫测试 mock 改 `resolve_http_headers_sync`。

**配套修复（E2E 暴露的存量问题）**：

- `config/get_db.init_create_table` 显式导入 `module_admin.entity.do.job_do`：
  SysJob/SysJobLog 模型已无业务引用（定时任务迁移 CeleryJobService），不在
  app 导入链上 → create_all 建不出 sys_job，而初始化 SQL 仍导入其数据 →
  seed 报"缺少目标表"；显式注册后 seed 正常（14 表 415 条）；
- `credential_do` 自增主键加 `BigInteger().with_variant(Integer, "sqlite")`：
  sqlite 的 BIGINT 主键不是 rowid alias、无法自增（MySQL 不受影响），凭证
  创建在 sqlite E2E 环境报 NOT NULL 失败；5 个自增主键统一走 `BigIntPK`。

**验证**：ruff 新增 0（总量 530，较基线 554 净减 24）；pytest 全量
557P/25F/17E 与基线一致（基线 26F/556P，差异为本批修复的
`ticket_log_pull_retry_guard`/`configuration_task_schedule` 用例）；sqlite
E2E：登录 → 凭证创建（自增主键生效）→ 详情/审计日志/租约查询 → 更新
（乐观锁 revision+1）→ 版本冲突拒绝（旧 revision 被拒）→ 绑定创建（业务
类型校验生效）→ 逻辑删除，全链路 200，协程泄漏告警 0。

## 阶段3c-3（2026-09-29，本次）

configuration_task 域全链路异步化（本域为最大单一域：5 DAO + 15 service + 3 controller）：

- **5 个 DAO**（task/stage_artifact/resource/resource_transfer/artifact_access_audit）：
  全量 select 风格 + async；`db.query(...).update()` → `update(...).values()` 语句化，
  `delete()` 语句化，`count` 改全量取回后 len（sqlite/aiosqlite 下行为一致）；
- **15 个 service 全 async**：task、task_run（1338 行核心）、stage、task_schedule、
  task_maintenance、evidence_status、artifact、artifact_access、resource、
  resource_extended、resource_transfer、report、version_lifecycle、
  credential_mapping、agent_upload_file；
- **过渡桥删除**（阶段3c-2 留下的 3 处全部还原为直接 await）：
  `_read_playwright_storage_state_sync` 删除 → 直接 await
  `CredentialResolveService.resolve_playwright_storage_state`；
  `_run_writeback_in_fresh_async_session` 删除 → 事件处理链路本身 async 后直接
  await 回写服务；resource_extended 的 `get_binding_sync/get_credential_sync`
  → await 异步主方法；
- **run_in_threadpool 清零**：3 个 controller 43 处调用全部转直接 await；
  task_run_service 的 `_prepare_run/_finalize_*/_prepare_stop` 从"线程池同步段"
  改为事件循环内 async 方法；`execute_run_sync` 删除（定时任务统一 asyncio.run 驱动）；
- **Agent 事件链异步化**：`_dispatch_agent_event` 改 async，配置任务域事件
  （web_run_* / web_run_artifact）走独立 `AsyncSessionLocal` 会话，未命中配置任务
  运行时回退 Web 用例链路（同步域保持同步会话）；两处 WS 循环调用点 await 化；
- **定时任务**：trigger/cleanup/recover 3 个任务改 `AsyncSessionLocal + asyncio.run`；
- **报告服务**：`_generate_report_sync`（独立同步会话）→ async `_generate_report`
  （AsyncSessionLocal），飞书通知改 async 方法（内部同步推送，阶段4 收口）；
- **配套修复**：task_controller `_result_response` 对无 `result` 属性的
  ScheduledRunResult 容错（存量 bug，HEAD 同样 500，E2E 暴露）。

**测试**：7 个测试文件（69 用例）全部转 pytest-asyncio 风格——fixture 换
aiosqlite 异步引擎、数据准备 helper async 化、断言链路 `_A` 异步包装、
mock 全部 async 替身（含 `AgentFileTransferService.send_command_async`）。

**验证**：ruff 535 vs 基线 530（+5 全部为 credential 测试存量 E501，源码 0 增量）；
pytest 全量 25F/557P/17E 与基线逐项一致；sqlite E2E：Agent 登记 → 任务创建 →
版本草稿 → 发布（指针回写）→ 运行执行（Agent 离线正确落 FAILED 终态）→ 阶段
快照查询 → 定时配置读写 → 版本复制 → 凭证映射保存 → 报告生成归档（Word 文件
落盘 + 产物登记）→ 产物列表，全链路 200，协程泄漏 0。

## 阶段4（2026-09-29，本次）

httpx 同步调用收口（第一批）：unidata 整域 + utils 层飞书推送。

先全量扫描了 server 下全部 `httpx.Client` / `httpx.post/get/...` 调用点（11 个文件），
按"是否在事件循环链路上"划分边界：

- **本批迁移**（事件循环可达）：unidata 整域 4 个 service + controller、
  message_util.FeiShuHandler（加 push_async 变体）、report_service 飞书推送 await 化；
- **留在同步域**（调用方在 run_in_threadpool / Celery 线程 / 专用采集线程，
  单点改 async 会破坏整链，随各域迁移一并收口）：ticket 域（embedding 13 处、
  analysis 网关、log_pull 外部提交/查询、remote_sync 拉取/回写、sync_notify 飞书
  开放平台）、module_admin 的 ai_provider_protocol、module_hrm 的 case_run_utils
  （quickjs 注入回调）、utils/metrics/collect（指标推送线程）。

### unidata 域改动

- `unidata_gateway_service`：`httpx.Client` → `httpx.AsyncClient`，
  `build_source_client` 改 async 并直接 await
  `CredentialResolveService.resolve_http_headers`（不再走 _sync 过渡变体），
  全部请求方法 `_request_json/_request_with_network_guard/list_*/execute_query/
  probe_engine/get_table_detail` async 化，`client.close()` → `await client.aclose()`；
  网络异常转译、分页保护、600s+30s 长超时语义全部不变；
- `unidata_config_service`：ConfigDao 切异步版 `get_config_detail_by_key`，
  懒初始化 `db.commit()/db.refresh()` await 化；
- `unidata_query_service`/`unidata_engine_service`：编排方法全 async，
  engine 探测缓存（进程内 TTL + threading.Lock）语义不变；
- `unidata_controller`：6 接口去 run_in_threadpool，`get_db` → `async_get_db` 直接 await；
- `resolve_http_headers_sync` 的 unidata 调用方清零（剩余调用方仅 ticket 域）。

### utils 层改动

- `message_util.FeiShuHandler` 新增 `push_async`（AsyncClient，语义与 push 一致）；
  同步 `push` 保留给未迁移域（ticket_notify/ticket_sync_notify/hrm runner），
  阶段6 统一删除；
- `configuration_task/report_service._notify_feishu` 改 await `push_async`，
  配置任务报告链路的飞书推送不再阻塞事件循环。

**显式不做**：`utils/feishu.py` 为死代码（仅 scheduler_promo.py 注释引用），
列入阶段6清理清单。

### 测试

`test_unidata_query_service.py` 13 用例全部转 pytest-asyncio：桩客户端 aclose 化、
mock 替身 async 化、`httpx.BaseTransport` → `httpx.AsyncBaseTransport`、
`handle_request` → `handle_async_request`；纯函数用例（strip_highlight 等）保持同步。

### 验证

- pytest 全量 25F/557P/17E 与基线逐项一致（diff 为空）；
- ruff concise 输出 611 条与基线逐条一致（0 增量）；
- sqlite E2E（真实起服 + 登录 + 建凭证/绑定 + 写 sys_config）：
  /unidata/sources（首次懒初始化）→ engines → databases → tables →
  table-columns → query 6 接口全 200；engines/query 走完整链
  （config 读取 → 凭证投影 → AsyncClient → 不可达地址 ConnectError →
  友好转译），错误文案与迁移前一致；协程泄漏 0；
  E2E 首轮发现并修复 `list_sources` 懒初始化 `db.commit()/db.refresh()` 漏 await
  （单测桩覆盖不到，真实会话才暴露）。

### 遗留

阶段4 剩余部分随域迁移收口：ticket 域 httpx（pull/remote_sync/sync_notify/
embedding/analysis）、ai_provider_protocol、hrm case_run_utils、metrics collect。

## 阶段3c-4 批1（2026-09-29，commit a9ef4795）

ticket 域整体迁移第一批：issue / version / release 核心 CRUD 子域。

ticket 域规模先做了盘点：76 service / 12 DAO / 10 controller / 151 处
run_in_threadpool / 测试 441 处调用点。按"依赖闭合、风险可控"切割批次，
批1 选取三个互相耦合最紧的核心子域先行。

### DAO 层

- `ticket_issue_dao`：17 方法全 async + `_sync` 变体（供未迁移域过渡，阶段6删除）；
  分页切 `AsyncPageUtil.paginate`；更新改语句式 `update(TicketIssue).where(...).values(**data)`；
- `ticket_version_dao`：8 方法全 async + `_sync` 变体；
- `ticket_dao`：精选 3 方法（`get_ticket_by_no`/`list_tickets_by_nos`/`add_event`）
  async + `_sync` 变体，其余方法不动。

### Service 层

- `ticket_issue_service` 全 async（19 方法）：`create_issue_from_ticket` 补
  `await`；`generate_issue_no`/`fill_issue_data_from_ticket` 保持同步（纯函数，
  误 async 化会导致 issue_no 落库 coroutine）；
- `ticket_relation_service` 3 方法 async 化；
- `ticket_version_service` 全 async；`list_version_services` 改全量取回后内存分页
  （原 query 切片语义等价）；
- `ticket_release_service`：batch_update_release_fields/get_version_statistics/
  list_statistics_tickets/add_release_events async 化。

### 未迁移域调用点切换（关键防回归）

DAO 主方法 async 化后，同步代码直调会拿到 coroutine（运行期 bug，不是测试问题）。
15 个未迁移 service 共 35 处调用点统一切到 `_sync` 变体：
ticket_service(16)、ai_analysis(5)、embedding/light_ai/similarity_case/comment_core/
message_sync/import_service/log_pull/bitable_pull/manual_automation/remote_sync/
sync_group_push/sync_post_process/sync_service。
5 个测试文件打桩目标同步改名（manual_automation/sync_mapping_boundary×3/
ai_reply_resend/ai_task_cancel）。

### Controller 层

issue(15 接口)/version(6)/release(2) 全部去 `run_in_threadpool` 直调 await，
`get_db` → `async_get_db`；`export_issue_tickets` 保留 threadpool
（TicketExportService 属批2）。

### 测试

- `test_ticket_issue_service` 12 用例转 pytest-asyncio：aiosqlite 不代理
  create_collation，用 creator 注入预注册 collation 的原生 sqlite3 连接 +
  StaticPool；精选建表 4 张规避 hrm_module 复合主键 autoincrement 的
  sqlite CompileError；顺带修复存量失败 test_issue_create（原文件缺 db_session 参数）；
- `test_ticket_version_service` 6 用例、`test_ticket_release_service` 2 用例转 async。

### 验证

- pytest 全量 24F vs HEAD 真基线 25F：唯一差异为顺带修复的
  test_issue_create_normalizes_blank_optional_integer_fields，无新增失败；
  （注意：早期 /tmp/baseline_25f.txt 是旧分支基线含 agent 系列，已废弃，
  以 HEAD 现测为准）；
- ruff concise 606 条 vs 基线 611：5 条全为减项
  （2 F821 为批1重写顺带修复、1 I001 + 2 F401 测试清理），零新增；
- sqlite E2E 16 项：issue 列表/详情/创建/更新、version 列表/options/创建/更新、
  release 登记/历史/批量维护/统计，全 200；versionId 等 BIGINT 以字符串回传；
  协程泄漏 0。

### 遗留

批2+：ticket_service（2781 行）及 read/export/import、sync 子域
（sync_config 入度 22）、stats、log_pull（5467 行）、AI 子域
（embedding 1970/analysis 5059）及域内 httpx 收口。

## 阶段3c-4 批2（2026-09-29）：ticket_service 编排域 + 工单 CRUD 全链路

### 边界决策（批2核心）

ticket_service 是跨子域编排中心：create/update/change_status/add_comment 等
编排方法调用 translate（在 commit 前写执行记录）、sync_local_comment_outbound
（commit 前含外发 HTTP）、upsert_draft（依赖同会话事务）等 sync 子服务，
这些依赖共享同步 Session 的事务原子性，无法用 AsyncSession 传参替换。
批2 边界收敛为：**纯 DAO 直连方法 async 化，跨子域重编排方法退回同步域**，
待批3 子域迁移后再收口。

### DAO 层（ticket_dao）

41 方法 async + `_sync` 变体：实体 CRUD、状态历史、指派历史、消息、快照、
时间线、工作流状态/流转、RCA、知识库、统计（get_ticket_statistics/
get_statistics_trend）、用户 options、相似案例、get_ticket_list（select 全
重写 + AsyncPageUtil）。补建 get_ticket_list_sync 手动分页变体（2.0 select
+ 同步 Session，export 链路用，语义与 PageUtil.paginate 一致）。

### Service 层

- ticket_service：30 方法 async（列表/详情/翻译/删除/指派/评论列表/事件/
  时间线/工作流 CRUD/知识库 CRUD/统计/options 等）；11 编排方法保持同步
  （create/update/change_status/add_comment/add_message/独立会话方法等）；
- 详情接口拆双链路：get_ticket_detail_services（async 主链路）+
  get_ticket_messages_bundle_sync（消息/快照/相似推荐 bundle，同步域）；
- 薄只读子服务 async 化 4 文件：ticket_sync_config_service
  （load_sync_config/get_ticket_stat_classification_options/ensure_param_config_rows）、
  ticket_log_pull_dao+service（latest 记录/摘要 map）、ticket_ai_dao+
  analysis_service（latest 任务/摘要 map/_attach_task_version_labels）、
  module_common_prompt_dao+ticket_prompt_service（resolve_prompt_layers）；
- ticket_version_service 补 4 个 _sync 变体（resolve_project_name/
  resolve_or_create_candidate/assign_detected_ticket_version/
  validate_ticket_version_ids），create_ticket 同步链路依赖；
- ticket_import_service：import_excel async 化（现有工单号查询/落库 await 化）。

### Controller 层

- crud controller：30 接口依赖分拣——12 个直 await 接口换
  `AsyncSession = Depends(async_get_db)`；16 个保留 threadpool 同步域
  （ReadService/EmbeddingService/编排方法/similarity_case_status）；
  search_ticket_natural_language 与 get_ticket_detail 采用**双会话模式**
  （async 主链路 + 同步域 bundle 经 threadpool）；
- config controller：11 接口直 await（workflow 5/stat options/knowledge 5），
  similarity 4 个、statistics 3 个保留 threadpool（批3 域）；
- update_ticket_similarity_case_status 的取工单改 get_ticket_by_id_sync
  （该接口整体同步域）。

### 防回归与事故

- 同步方法内直调 async 主方法拿到 coroutine：AST 全项目扫描清理 10 处
  （auto_ai_condition/comment_core/ticket_service/_add_message/log_pull/
  sync_config/group_push/log_service/ai_analysis×3 等）；
- ensure_param_config_rows_sync 缺 @classmethod（TypeError missing db）——
  修复后 AST 排查全部 _sync 变体装饰器齐全；
- E2E 发现 2 处 async 方法体内漏 await（get_workflow_services 的
  list_workflow_status、create_snapshot 的 get_next_snapshot_version、
  list_comment_services 的 list_comments）——已建 AST 扫描脚本方法论；
- 测试适配 12 文件：打桩名切 _sync（load_sync_config_sync 24 处/
  get_ticket_by_id_sync 等）、pytest-asyncio 转换、monkeypatch async 方法
  用 async 函数、select 语句直接 compile（无 .statement 属性）。

### 验证

- pytest 全量 24F/6E 与 HEAD 真基线逐项一致（失败集合完全相同，含
  post_async 6E 存量 sqlite 建表污染）；
- ruff 605 条 vs 基线 606：净减 1（module_common_prompt_dao E501 顺带
  折行修复），零新增（E501/I001/F401 全部处理）；
- sqlite E2E（sqlite+memory）：登录、列表、创建（含版本服务同步链路）、
  详情（双会话 bundle）、评论增/列、事件、时间线、消息、options×3、
  workflow config、stat options、time-config、knowledge list、删除——全 200；
  BIGINT 以字符串回传；协程泄漏 0。

### 遗留（批3+）

sync 子域（sync_config 入度 22/sync_notify/remote_sync）、stats 子域
（TicketProcessingStatsService/CustomMetric）、log_pull（5467 行）、
AI 子域（embedding 1970/analysis 5059）、httpx 收口（embedding 13 处/
log_pull/remote_sync/sync_notify/ai_provider_protocol/hrm case_run_utils/
metrics collect）；aiomysql×OceanBase 生产连通性待 dev 冒烟。

## 阶段3c-4 批3（2026-09-30）：工单统计（stats）域全链路

### 批3 边界决策

stats 域（TicketProcessingStatsService 2282 行 / TicketCustomMetricService /
TicketStatisticsTimeUtil / 4 个统计 DAO）以 CPU-bound 内存聚合为主，依赖闭包
收敛（不依赖 AI/embedding/sync 编排域），celery 快照任务可继续走同步变体。
反向双态模式：**sync 为主的方法追加 `_async` 后缀主方法**（原同步版保留给
celery 与未迁移域），与批1/2 的 `_sync` 后缀方向相反。

### DAO 层

- ticket_processing_stats_dao：`_build_scope_filters_async`（module_codes 走
  await helper）、`_metric_columns` 共用 19 列集合、
  `list_metric_tickets_async`/`list_trend_tickets_async`（yield_per(1000) 流式）；
- ticket_dao：新增模块级 `_resolve_module_ids_by_codes_async` 与类方法
  `resolve_module_ids_by_scope_async`（casefold 匹配）；
- ticket_statistics_daily_dao / period_snapshot_dao / metric_snapshot_dao：
  各补 `list_between_async`（条件列表 + select + order_by）。

### Service 层

- TicketProcessingStatsService：8 个 `_async` 主方法（resolve_automation_
  statistics_scope / get_statistics / get_statistics_trend / get_snapshot_
  statistics / get_snapshot_trend / get_business_week_snapshot_statistics /
  get_business_week_snapshot_trend / get_snapshot_custom_metrics），
  内部 await 化、scope 换 async 版、注解 AsyncSession；
- TicketCustomMetricService：get_definitions/selected_metrics/
  build_realtime_series 三方法 `_async` 化；
- TicketStatisticsTimeUtil：ensure_default_config/get_config async 化 +
  `_sync` 变体（celery scheduler_maintenance 2 处切 get_config_sync）；
- TicketAutomationScopeService：新增 resolve_statistics_scope_async /
  resolve_statistics_scope_module_ids_async。

### Controller 层（config controller 4 接口直 await）

get_ticket_statistics_time_config / get_ticket_statistics（overview）/
get_ticket_statistics_trend / get_ticket_statistics_metric_definitions
换 `AsyncSession = Depends(async_get_db)`，删除 run_in_threadpool 兜底。
原有 threadpool 版本注释"statistics 3 个保留 threadpool（批3 域）"作废。

### 防回归与事故

- 脚本迁移 async 方法树时丢失 @classmethod 装饰器（8 个 _async 方法全部
  缺失）：E2E 抓出 overview/trend 500（'AsyncSession' object has no
  attribute 'resolve_automation_statistics_scope_async'——cls 错位拿到的
  是 query_db），补齐装饰器后恢复；**方法论：脚本复制方法必须显式搬运
  装饰器，验证必须包含真实 HTTP 调用**；
- E501 折行：async 块内从同步版复制的超长行需逐一折行；同步/异步孪生
  行（无 await 的纯计算行）逐字相同，替换脚本按出现次数断言（expected=2）；
- ruff 归一化对比（strip 行号+长度）区分真新增与行号平移。

### 验证

- pytest 全量 24F/6E，失败集合与 HEAD 基线逐项完全一致（diff 为空）；
- ruff 596 条 vs 基线 605：净减 9（PS service 同步版 9 处存量 E501 顺带
  折行），零新增；
- sqlite E2E（sqlite+memory）：登录、统计 time-config/overview/trend/
  metric-definitions 全 200；注入 3 张工单后 overview total=3、trend
  day 粒度 7 桶、business_week 模式 200、工单详情（双会话链路）200；
  工单列表回归 200。

### 遗留（批4+）

sync 子域（sync_config 入度 22/sync_notify/remote_sync）、log_pull
（5467 行）、AI 子域（embedding 1970/analysis 5059）、httpx 收口
（embedding 13 处/log_pull/remote_sync/sync_notify/ai_provider_protocol/
hrm case_run_utils/metrics collect）；aiomysql×OceanBase 生产连通性待
dev 冒烟。

## 阶段3c-4 批4（2026-09-30）：工单读取/相似检索与 embedding 查询链

### 批4 边界决策

crud controller 剩余 5 个 threadpool 读接口（summary/edit-detail/similar-tickets/
messages-page/snapshots-page）依赖 TicketReadService → SimilarityQueryService →
HybridSimilarity → EmbeddingService 查询链，本批将该链路全量 async 化并收口
embedding service 的 Qdrant/外部 Embedding httpx 同步外发（12 处）。
写链路（vectorize/rebuild/批量向量化）保留同步版供 celery 与 sync 域使用。

### 语义差异（async 版与同步版唯一行为差异）

`search_similar_tickets_by_ticket_async`：向量 missing/stale 时**不做补偿刷新**
（刷新需同步调外部 Embedding/Qdrant 并 commit，事件循环内禁止同步外发），
返回原状态与提示，前端引导手动重建向量。同步版 bundle 链路保留补偿刷新。

### 改造清单

- DAO（ticket_dao）：get_embedding_record_async / get_tickets_by_ids_async /
  list_ticket_ids_by_similarity_signals_async / iter_ticket_embedding_pages_async
  （async 生成器，每页独立 LIMIT/OFFSET，保留内存优化语义）/
  get_ticket_similarity_profile_async / list_ticket_similarity_signals_async；
- DAO（ticket_ai_dao）：get_ticket_token_summary_async；
- TicketEmbeddingService：配置链 4 方法（get_similarity_config/ensure_default_config/
  save_similarity_config/build_config_with_qdrant_override）_async 化；
  查询链 11 方法 _async 化（search_tickets/_search_qdrant/_search_embedding/
  _search_local_hash/_resolve_signal_prescreen_ids/_score_embedding_pages/
  _build_ticket_search_result/get_ticket_embedding_context/search_tickets_by_vector/
  search_embedding_records_by_vector/search_qdrant_by_vector）；
  embed_text_async/_embed_text_openai_compatible_async（外部 Embedding 外发 await 化）；
  _ensure_qdrant_collection_async/_recreate_qdrant_collection_async/
  list_qdrant_collections_async/_get_qdrant_collection_summary_async
  （Qdrant 外发 httpx.AsyncClient 化）；
- TicketSimilarityProfileService.get_metadata_async；
- TicketHybridSimilarityService.search_by_vector_async（Qdrant 分支转调
  search_tickets_by_vector_async，本地分支转调 search_embedding_records_by_vector_async）；
- TicketReadService：5 读方法 + 3 attach 辅助 + cache key _async 化
  （summary 链 latestLogPull/latestAiAnalysis 直用批2 已有 get_latest_summary async 版）；
- Controller：crud 5 读接口 + 自然语言搜索（embedding_db 换 async 会话）+
  config 3 个 similarity 接口，共 9 接口切 AsyncSession 直 await。

### 防回归与事故

- 脚本生成的 httpx.AsyncClient 替换块缩进错乱（py_compile 能过但结构错误），
  E2E 前逐块人工复核修正——**脚本批量替换外发 HTTP 调用后必须目检生成的
  with 块结构**；
- _get_qdrant_collection_summary_async 首版返回结构与同步版不一致
  （自造字段 vs _extract_qdrant_vector_info），对照同步版重写对齐；
- profile service 脚本条件导入漏判（AsyncSession 已在替换文本中出现导致
  误判已导入）——F821 由 ruff 抓出；
- async for 生成器调用被 AST 扫描误报为漏 await（async for 语法本身合法）。

### 验证

- pytest 全量 24F/6E，失败集合与基线逐项完全一致；批4 测试零适配
  （只增 _async 主方法，既有测试全打在同步版上）；
- ruff 598 条 vs 基线 605：净减 7，零新增；
- sqlite E2E：similarity/config、summary（含 aiTokenSummary）、edit-detail
  （含 latestLogPull）、similar-tickets（status=missing 走新链路）、
  messages/page、snapshots/page 全 200；qdrant/collections 无真实 Qdrant
  时连接异常被 controller 正常捕获；批3 统计 overview 与批2 列表回归通过。

## 阶段3c-4 批5：工单同步配置与交付链异步化（2026-09-30）

### 边界决策

- 通知链（preview/run person overdue、ticket summary report）、群推手动发送、
  batch reclassify（AI 分类链 httpx.Client 同步外发）、外同步推送、bitable
  preview/manual-run 均含同步外发（飞书 _request_feishu_json / MessageHandler
  httpx / AI provider httpx），**保留同步域由 threadpool 兜底**，阶段5后随
  Celery 桥接改造再迁移；
- 本批只迁移纯 DB 编排：同步自动化配置 get/put、推送选项、待交付拉取、
  交付回执、自定义统计执行（send 走 run_in_threadpool 桥接）。

### 改造内容

- TicketSyncGroupPushService：can_recover_publish_state_async /
  resolve_ai_pending_state_async / persist_sync_meta_async /
  ensure_publish_ready_for_pull_async（AI 任务查询与工单回写走 async DAO）；
- TicketDao.get_tickets_for_sync_async（分页扫描逐页 await，跳过逻辑逐行对齐同步版）；
- TicketSyncDeliveryService.pull_pending_tickets / ack_sync_delivery async 化；
  **顺带修复批2遗留 coroutine 泄漏**：pull 内 get_ticket_detail_services 拿到
  coroutine 后被 `or transform_result(ticket)` 短路吞掉（`or` 只判 falsy 不触发
  await，后续 item["syncRevision"] 会 TypeError）；
- TicketSyncConfigService：get_sync_automation_config_services_async /
  update_sync_automation_config_services_async / get_sync_notify_push_options_services_async；
- TicketSyncNotifyService.list_push_options_async；PushDao.get_by_id_async /
  list_allow_push_async（备用，语义对齐同步 get）；
- TicketCustomStatisticsService.run_profiles_async / run_profile_async：
  通知发送链（send_result → send_configured_notification 含飞书与 MessageHandler
  同步外发）经 run_in_threadpool 桥接，查询聚合走 async DAO；
- TicketCustomStatisticsDao.list_tickets_async（db.stream + yield_per(500) 流式）；
- Controller 5 接口切 AsyncSession 直 await：GET/PUT /ticket/sync/automation、
  GET /ticket/sync/notify/push-options、GET /ticket/sync/pending、POST /ticket/sync/ack。

### 启动链泄漏修复（E2E 发现）

- server.py lifespan 内 `TicketService.init_default_workflow(db)`（批1-2 已 async 化）
  用同步 Session 直调——协程从未执行且 MethodError 不报错（RuntimeWarning 被
  日志吞掉），**全新部署默认工作流不会初始化**；改为 AsyncSessionLocal + await，
  并补齐 async 版尾部的 `await query_db.commit()`（原为同步 commit）；
- 其余 3 个 ensure（log_pull/ai_analysis/prompt_template）仍是同步 DB 方法，
  继续走同步 Session 不动。

### 防回归与事故

- E2E "泄漏 1 条" 排查路径：grep never awaited → 定位 server.py:108 →
  核对方法 async 化状态 → 修复后重启复查清零——**启动链不在 pytest 覆盖内，
  每批 E2E 必须查 never awaited 且要求清零**；
- ensure_publish_ready_for_pull 链内部 3 个同步 DAO（get_latest_task_by_ticket_id_sync
  / update_ticket_sync / get_ticket_by_id_sync）在 AsyncSession 上不可用——
  async 化外层编排时必须下钻一层检查内层 DB 依赖，不能只看方法体本身。

### 验证

- pytest 全量 24F/6E，失败集合与 HEAD 基线（stash 现测重建）逐项完全一致；
  批5 测试零适配；
- ruff 598=598 归一化零新增（修复 I001×2 + F401 + C416）；
- sqlite E2E 10 项：automation get/put/回读、push-options、pending pull
  （count=1，syncRevision=1，consumer 状态落库）、ack（updated=1，落库
  delivered_revision=1）、pull 去重（ack 后同 revision 不再返回）、
  custom-statistics 两条报错路径、never awaited=0。

## 阶段3c-4 批6：飞书外发核心层与同步页查询接口异步化（2026-09-30）

### 改造内容

- TicketSyncNotifyService 核心层 6 个 async 主方法：_request_feishu_json_async
  （httpx.AsyncClient，异常语义对齐）、_get_tenant_access_token_async（与同步版
  共享 _tenant_token_cache）、query_bitable_records_async/iter_bitable_records_async
  （async 生成器逐页外发 + 分页令牌防环）、query_bitable_fields_async、
  _hydrate_bitable_record_shared_urls_async/_batch_get_bitable_record_shared_urls_async；
- TicketBitablePullService.preview_bitable_pull_fields_services_async；
- TicketBatchReclassificationService.get_uncategorized_ticket_statistics_services_async
  （select+func.count，条件逐行对齐）；
- Controller 2 接口直 await：POST /ticket/sync/automation/bitable-pull/fields-preview
  （真实飞书外发进事件循环）、GET /ticket/sync/auto-category/stats。

### 边界决策

- remote_sync 保留同步：唯一入口 celery 定时任务（SessionLocal），入库编排
  sync_external_ticket 是同步大编排（后处理/通知/群推），整链迁移超单批边界；
- 通知发送链（文本/卡片/群推）保留 threadpool，待下批切 _request_feishu_json_async。

### 防回归与事故

- AST 漏 await 扫描新误报模式：`(await cls.x_async(...)).get('data')` ——
  Await.value 是外层 .get 的 Call，await 藏在其子树。扫描器必须递归收集
  Await 子树内所有 cls.X 调用，不能只看 Await.value.func 一层；
- heredoc 追加大段含三引号 docstring 的 Python 代码会被 bash 截断（无报错
  静默写入半截文件）——大段代码一律用 Write 工具写脚本文件。

### 验证

- pytest 全量 24F/6E 与基线逐项一致（零适配）；ruff 598=598 逐条一致；
- sqlite E2E：auto-category stats 200（口径正确）；fields-preview 缺凭证/
  假凭证/回归 3 路径符合预期，假凭证路径验证真实外发贯通飞书服务器
  （invalid param 转译返回）；never awaited=0。

## 阶段3c-4 批7：人员催办通知全链异步化（2026-09-30）

### 改造内容

- TicketSyncNotifyService 15 个 async 主方法，覆盖人员催办四层：
  helper（_resolve_target_user/_resolve_sys_user_by_name 三字段 or 匹配/
  _resolve_ticket_detail_url_by_ticket_no 缓存语义/_send_push_messages——
  推送配置走 async DAO，MessageHandler 同步外发经 run_in_threadpool 桥接）、
  发送（card/text/text_with_details 含 message_id 防御层/thread_reply）、
  用户查询（email/open_id，异常捕获返回 None）、collect（bitable 分支走批6
  async 查询链、local 分支 select 化、detail_url 回退）、门面（preview/run，
  skip 与降级分支逐字对齐同步版）；
- TicketSyncNotificationJobService 门面 2 个 async；
- Controller 2 接口直 await：POST /sync/notify/person/preview、
  POST /sync/notify/person/run。Celery 定时任务继续用同步版。

### 边界决策

- run_ticket_summary_report 树（_collect_ticket_summary）留批8；
- 群推手动发送维持 threadpool。

### 防回归与事故

- **脚本复制孪生方法时 skipReason 串行**：async 版 if 分支顺序与 sync 版
  错位（"人员催办开关未启用"错位到 sendMode 校验），对照 sync 版逐字修正——
  脚本生成的门面方法必须与 sync 版逐分支 diff；
- _resolve_sys_user_by_name_async 首版只匹配 user_name，sync 版是
  user_name/nick_name/email 三字段 or——已修正；
- E2E 假凭证下 send 抛 RuntimeError 500：与 sync 版同配置对照抛同样异常，
  确认既有语义——**语义对照法：async 版行为存疑时用 sync 版同配置直接跑一遍**；
- thresholdMinutes=0 被保存链归一化为 30（既有行为），E2E 造超时数据需按
  30 分钟阈值拨回 update_time。

### 验证

- pytest 24F/6E 与基线逐项一致（零适配）；ruff 598=598（修 1 处 E501）；
- sqlite E2E 8 项：preview/run 参数校验、未启用/凭证缺失/推送缺失三 skip、
  local 统计（含阈值语义）、推送配置不存在分支、假凭证用户查询捕获+发送抛错
  与 sync 版对照一致；never awaited=0。

## 阶段3c-4 批8：工单日报与群消息推送全链异步化（2026-09-30）

### 改造内容

- TicketGroupPushAnchorDao：insert_anchors_async（去重一致，提交归调用方）/
  trim_anchors_by_ticket_id_async（Core delete）；
- TicketSyncNotifyService 8 个 async：_resolve_ticket_person_email_async、
  _resolve_group_mention_open_ids_async（feishu 缓存一致）、
  send_group_message_for_ticket_async（skip/降级逐字对齐）、
  _collect_ticket_summary 三方法（local select 化/bitable 走批6 链）、
  _build_summary_ai_text_async（同步 DAO+httpx 统一桥接，桥接内独立同步
  会话读 ORM）、run_ticket_summary_report_async；
- 门面：GroupPush send_group_push_by_ticket_no_services_async（锚点/状态/
  元数据回写 async，事务边界一致）+ NotificationJob run_summary_report_services_async；
- Controller 2 接口直 await：notify/summary/run、notify/group/send-by-ticket。
  **通知域手动接口全部直 await 完成**。

### 防回归与事故

- group_push 门面类尾插桩：文件尾是模块级函数（_ticket_to_condition_fields），
  追加脚本必须锚定"类尾+模块级 def"边界插入，不能无脑 append；
- async 版 _resolve_group_route_targets 首版用位置参数传 group_config——
  该方法 keyword-only（* 后），E2E 500 TypeError 抓出；
- get_ticket_by_no_async 名字写错（实际是 get_ticket_by_no）——E2E 抓出，
  DAO 方法名不能靠记忆推断，写前必须 grep 确认；
- AI 解读桥接模式：ORM 对象（provider）在同步会话读取后直接传给 _call_model_api
  （线程池内同步 httpx），对象生命周期在桥接闭包内闭合，无跨会话问题。

### 验证

- pytest 24F/6E 与基线逐项一致（零适配）；ruff 598=598（修 I001+E501）；
- sqlite E2E：日报 skip/local 全链（totalCount=1 与 sync 版对照一致）、
  群推 skip/全链（0 成功不更新去重、不写锚点）、工单不存在报错；
  never awaited=0。

## 阶段3c-4 批9：工单日志拉取接口层异步化（2026-09-30）

### 改造内容

- TicketLogPullDao 22 个 async：add_record/get_record_by_id/get_record_meta_by_id
  （defer 列选项一致）/update_record（Core update）/配置行 5 读 3 写（save_config_row
  归一化 upsert 一致）/门店列表 3（list_store_configs_async 走 AsyncPageUtil 分页，
  条件逐行对齐含 keyword or_）/项目映射 4；
- TicketLogPullService 27 个 async：配置链（ensure_param_config_rows_async 注意
  线程池校准逻辑保留、_get_storage/_get_external_config_dict_async 含旧格式兼容
  逐分支对齐）、3 组 get/save 配置服务、选项链（vendor-store-options/resolve-env-item/
  _get_environment_options）、门店导入（分批 commit 语义一致）、项目映射 4、
  列表链（list/enrich——enrich 走 get_tickets_by_ids_async）、生命周期
  （create 完整 skip 语义 + queue_record 投递线程池不变/retry/stop）、
  _add_ticket_event_async（走 TicketDao.add_event）与 _log_chain_step_async；
- Controller 19 接口直 await（AsyncSession=async_get_db）：external/storage/
  post-process 配置 6、vendor-store-options、resolve-env-item、store-configs 列表+
  导入（file.file.read() 改 await file.read()）、项目映射 4、工单内列表+管理列表 2、
  create×2/retry/stop 4。

### 范围决策

- 后台线程池链（_run_record→_process_submit/_process_download）保留同步：
  本就运行于专用 ThreadPoolExecutor（maxWorkers 可配），不阻塞事件循环，
  内部 httpx 外发/流式下载重试/zip 解压/FTP/通知外发均为同步 IO；
- automation 链（create_log_pull_services 的 pull_source=automation 调用方
  TicketSyncAutomationService.run_sync_automation）保留同步调用同步版：
  其上游 sync_external_ticket 大编排未迁移，与 remote_sync/sync/external
  同属阻塞圈，归阶段5；
- 未迁移接口（保留 run_in_threadpool）：redownload/reextract/delete/download
  （文件 IO + FTP + 下载重试）、logs 搜索族（rg 子进程）、prepare（下载+解压）、
  content/stream（解压流式）、memory-metrics（文件解析）。

### 防回归与事故

- **defer 列 + AsyncPageUtil 的 MissingGreenlet**：E2E 有数据的管理列表 500。
  根因：AsyncPageUtil.paginate 返回前在会话内 transform_result 遍历 ORM 全部列，
  defer 的 compressed_content/exception_detail 触发同步懒加载抛 MissingGreenlet。
  修复：list_log_pull_records_async 不带 defer——同步版的懒加载同样会实际加载
  大列，不 defer 与同步版执行语义一致。**async 分页 + defer 列组合必须排查
  序列化路径是否触碰 defer 列**；
- controller 脚本化替换的教训：正则+偏移量替换在多处碎片化损坏（残留
  "essage)"），重写为 AST 定位函数行范围 + 括号配对整体替换后一次通过；
  **多接口改造脚本必须先 AST 解析定位再整块替换，输出必须立即 ast.parse 验证**；
- upload file.file.read() 是同步阻塞，切 async_db 后改 await file.read()。

### 验证

- pytest 24F/6E 与基线逐项一致（零适配）；ruff 归一化 484=484 条一致；
- sqlite E2E（sqlite+memory，真实启动 uvicorn）：external/storage/post-process
  配置 get/put 回读、vendor-store-options、resolve-env-item（分组不存在业务
  报错）、pvm save/options/by-project、store-configs、create 缺 storeId skip、
  create 完整入队落库（后台凭证缺失 exception 落库）、管理列表 enrich
  （修复后 rows=1 全字段）、log-pulls-by-ticket、stop/retry 业务语义；
  never awaited=0，greenlet 清零。

## 批10：AI Provider 管理域（module_admin）反向双态

### 改造内容

批8 曾将 AI 解读链路桥接到线程池，其依赖的 `AiProviderProtocolService`（httpx.Client）
与 AiProvider DAO 均为同步。本批在管理域完成反向双态，为后续 ticket 域 AI 链路
（light_ai/topic_stats/analysis）去桥接铺路：

- **AiProviderDao**（+7）：get_ai_provider_by_id/_by_code/_list/_options/add/edit/delete
  async 变体；列表用手动分页（rows 执行后 `select(func.count()).select_from(stmt.order_by(None).subquery())`）；
- **AiProviderModelDao**（+8）：list_provider_models/all/enabled_by_provider_code、
  get_provider_model_by_id、add、toggle、delete（`await db.delete(row)`）、
  replace_remote_models（保留 manual 项、remote 禁用语义一致）；
- **AiProviderProtocolService**（+4）：_request_async（httpx.AsyncClient，日志打点
  `[request_id] AI model ...` 与异常语义逐行对齐）、discover_models_async（openai/
  anthropic/ollama 三协议）、generate_text_async、generate_text_with_usage_async
  （openai_chat_completions/openai_responses/azure_openai_chat/anthropic_messages/
  ollama_chat 五协议分支 payload 与提取逐行对齐）；
- **AiProviderConnectionService**（+3）：build_draft_provider_async（草稿对象+
  已存密钥回读）、preview_models_async、test_connection_async；
- **AiProviderModelCatalogService**（+7）：list/all/options_by_code/refresh
  （discover→replace→commit）/add/toggle/delete_manual；
- **AiProviderService**（+7）：list/detail/options/add/update/view_secret/delete；
  build_ai_provider_model、_validate_observability、_build_observability_secret_data、
  _normalize_dict_config、AiProviderCapabilityService（纯内存）直接复用；
- **UserDao**（+1）：get_user_basic_by_id_async（view_secret 密码校验依赖）；
- **ai_provider_controller**（16 接口全部切换 AsyncSession+async_get_db，直 await；
  metadata 接口无 DB 不动）。**同步直调阻塞事件循环的 7 个接口（list/options/
  detail/secret/view/add/update/delete）在本批一并修复**——此前它们连
  run_in_threadpool 都没有。

### 范围决策

- ticket 域同步调用方（light_ai ×6、light_ai_test ×2、topic_stats ×3、
  analysis ×3、sync_notify ×2，经 AST 归属验证全部位于同步函数体内）保留同步版；
  其上游大编排未迁移，归阶段5 批次；
- AiPromptTemplateService.get_prompt_template_texts_by_codes 的调用方
  （sync_notify L5108 桥接闭包内）仍是同步会话，本批不动。

### 防回归与事故

- controller 脚本化改造二次翻车：批9 验证过的"AST 定位+括号配对整体替换"模式
  在本批新增 run_in_threadpool 双形式（直接调用/threadpool 包裹）混合场景下，
  列偏移写回逻辑出错（col_offset 按字符 vs 字节混用、段行数变化后未重算），
  半行残留污染文件。**脚本重试两次失败后果断放弃脚本，改为整体手写目标文件**
  ——16 接口机械变换手写一次通过且无残留；改造类脚本在"多种替换形式+行内
  中文注释"场景下性价比低于直接重写；
- 脚本锚点必须先断言文件尾（本批三服务尾部形态各异：`raise`/`db.commit()`/
  `raise exc`），避免 append 到错误位置。

### 验证

- AST 漏 await 扫描：批10 全部 async 方法体内无同步方法裸调用；ticket 域同步
  调用归属验证全部位于同步函数（合法保留）；
- pytest 24F/6E 与 HEAD 基线逐项 IDENTICAL（30 项；另 2 个收集错误
  test_extract_fix/test_controller 为预存在，stash 双侧确认）；ruff 归一化
  474=474 条一致（修 3 处签名 E501）；
- sqlite E2E（sqlite+memory，真实启动）：登录（种子密码 admin123）、list/options/
  metadata、add→detail→model-catalog 空查→add manual model→list→toggle→
  options-by-code（禁用后为空，语义正确）→update 改名/改级→secret view 错误密码
  601/正确密码回明文→preview/test/refresh 假地址 ConnectError 友好转译→
  delete model item→delete provider→list 复空，19 步全通过；
  never awaited=0，greenlet=0，3 条 ERROR 均为假地址预期 ConnectError 日志。

## 批11：AI 解读与通知外发桥接拆除（sync_notify 域零线程桥接）

### 改造内容

批8 遗留的两类线程池桥（AI 解读桥、MessageHandler 推送桥）在本批全部拆除，
sync_notify 域实现事件循环零线程桥接：

- **AiPromptTemplateDao**（+1）：get_prompt_template_by_code_async；
- **AiPromptTemplateService**（+1）：get_prompt_template_texts_by_codes_async
  （逐模板查库走 async DAO，归一化与排序语义复用）；
- **TicketLightAiService**（+1）：_call_model_api_async（走批10
  generate_text_with_usage_async，能力校验 require_provider_eligibility 复用）；
- **MessageHandler**（+1）：push_async（飞书机器人渠道走批4
  FeiShuHandler.push_async，payload 解析与 @ 覆盖语义一致）；
- **TicketSyncNotifyService**（+1）：send_configured_notification_async 门面
  （推送渠道走 _send_push_messages_async，飞书应用渠道走批6/7 的卡片/文本 async）；
  4 处桥接点去桥：_send_push_messages_async（MessageHandler.push→push_async）、
  _build_summary_ai_text_async（拆 _resolve_provider_and_prompt 闭包桥改直 await
  provider/prompt 查询 + _call_model_api_async）、催办 docstring 更新、
  run_in_threadpool 与 SessionLocal 死导入移除；
- **TicketStatisticsNotificationService**（+1）：send_result_async 走
  send_configured_notification_async；custom_statistics run_profiles_async 内
  L373 桥拆除；ticket_sync_controller 的 custom-statistics/run 接口从
  threadpool(同步 run_profiles) 切到直 await run_profiles_async。

### 范围决策

- scheduler_maintenance.py L472 的 run_profiles 同步调用在 celery 调度同步函数内
  （合法保留）；sync_controller 剩余 4 处 run_in_threadpool（load_sync_config、
  deferred_dispatch 等）属于未迁移大编排链路，归阶段5；
- MessageHandler/TestResultPushHandler 其余同步 push 调用方
  （ticket_notify_service L233、message_util L253）宿主均为同步函数，保留同步版。

### 防回归与事故

- 脚本重跑幂等：append 前按方法名做 SKIP 判断，避免锚点已变时二次追加或断言失败；
- BOM 陷阱：ticket_light_ai_service.py 带 UTF-8 BOM，读写必须 utf-8-sig，
  否则 ast.parse 报 U+FEFF invalid non-printable character；
- 直调验证脚本必须带 DB_TYPE=sqlite 环境变量，否则走 aiomysql 引擎
  报 read_timeout 连接错误（与代码无关的环境误判）。

### 验证

- AST 扫描：批11 全部 async 方法体内无同步方法裸调用；sync_notify 中
  run_in_threadpool 实际调用清零；ruff 归一化 471=471 一致；
  pytest 失败集与批10 基线逐项 IDENTICAL（30 项）；
- sqlite E2E（sqlite+memory，真实启动）：custom-statistics/definitions、
  run 无方案业务报错、注入方案后 send=false 预览走 run_profiles_async 直 await、
  send=true 假飞书凭证报"飞书接口调用失败: invalid param"（async 外发链贯通、
  错误转译一致）；summary/run 配置 summaryReport 启用 AI（假 provider 地址）
  后 AI 解读直 await 链捕获 ConnectError 转"工单汇总AI解读失败"告警且通知链
  正常完成；直调三分支（provider 不存在/aiEnabled=false/未配置 provider）skip
  语义与同步版一致；never awaited=0、greenlet=0。

## 批12：工单 AI 分析全链异步化（ticket_ai_analysis_service 5110行深水区）

### 改造内容

**DAO 层（+21 async）**

- ticket_ai_dao.py +16：repo-mapping CRUD（get/add+flush/update Core
  update/delete/get_repo_mapping_by_project_and_version_id）、任务读写
  （get_task_by_id/add_task/update_task/list_ticket_tasks_async 走
  AsyncPageUtil.paginate 不带 defer（批9 方法论㉜））、幂等三查
  （get_successful_task_by_request_fingerprint/get_active_task_by_request_fingerprint/
  get_last_successful_task_by_ticket）、build_repo_mapping_stmt_async（返回
  select stmt 供 service 手动分页）、is_result_replied_async；
- module_admin/dao/ai_task_execution_dao.py +3：get_by_id/add+flush/edit
  （Core update where del_flag=='0'）；
- ticket_log_pull_dao.py +1：get_latest_success_record_by_ticket_id_async
  （不带 defer）。

**Service 层（ticket_ai_analysis_service 32 个 async）**

- create/retry/cancel/resend 四个生命周期入口 _async 版：
  create 与 sync 版逐行对齐（顺序：ticket→version→mapping→version_key→
  context→prompt_layers→templates→forceRefresh/selectedCodes→provider 段→
  agent_code 覆盖→extraInstruction→promptLayers→schema_payload→
  workspace_root/task_id/workspace_dir→第一次 snapshot→_build_prompt→
  fingerprint（含 schema_payload/request/task_id）→requestFingerprint→
  force_refresh 包裹的幂等块（成功指纹/活跃任务）→agent 校验→第二次
  snapshot+requestFingerprint→audit→task 构建→try/commit/queue_task/
  IntegrityError 兜底）；
- 查改入口 4 个：list_repo_mapping_services_async（decorate 改收
  (rows, version_map) 两参数版——嵌套同步函数内不能 await，异步查询提到
  外层）、save/delete_repo_mapping_services_async、get_task_list_services_async
  （顺带修复 sync 版直接调 async _attach_task_version_labels 的既有协程泄漏）；
- 辅助 17 个：_get_config_text/int_async、_resolve_workspace_root/project_name/
  mapping/log_pull_record_async、_ensure_version_id_for_analysis_async（版本
  回填链）、_resolve/validate_agent_connected_async、_resolve_log_analysis_
  options_async、_resolve_ai_provider_async、_build_context_payload_async、
  _resolve_task_attempt_no_async（AsyncSessionLocal 独立会话查审计）、
  _record_reuse_event_async、_ensure_task_execution_record_async、
  _mark_task_status_async、_update_execution_record_async、
  _mark_repo_default_if_needed_async（Core update）；
- resend 闭包桥接保留：群推送主编排 send_ai_result_thread_reply 仍是同步域，
  经 run_in_threadpool 闭包（内用 SessionLocal 独立同步会话重查工单），
  阶段5 迁移后拆除。

**Controller（ticket_ai_controller 9 接口全切）**

- 9 接口（repo-mapping list/add/edit/delete + task list + create/retry/
  cancel/resend）全部 AsyncSession+async_get_db 直 await service _async
  方法，零 run_in_threadpool。

### E2E 揪出的 4 个真缺陷（均已修复）

1. **_build_context_payload_async 三处臆造**：返回结构写成扁平
   ticketId/ticketNo/... 自创形态（sync 版是 ticket/timeline/messages/...
   嵌套）、search_text 漏 root_cause/solution、访问不存在的 ticket.priority
   属性（ORM 是 customer_priority/internal_priority）。E2E create 直接
   AttributeError 暴露。按 sync 版 L1715-1878 逐行重写；
2. **批9 expire_all 优化的组合缺陷**：_score_embedding_pages_async 每页
   expire_all() 清空会话身份映射（内存优化），把 create 链早前加载的
   ticket/mapping 一并过期；同步会话可透明重查未暴露，异步会话后续
   transform_result 属性访问触发 MissingGreenlet。修法：search 完成后
   await db.refresh(ticket/mapping) 显式刷新（不动批9 优化本身）；
3. **requested_model_name UnboundLocalError**：定义在 if selected_provider_
   code 块内，审计段在块外引用——sync 版同样带此隐藏缺陷（真实请求总带
   provider 未暴露）。两版同步修复：初始化提到 if 块外；
4. **后台线程链调用 async-only DAO**：_get_version_key 与 sync save_repo_
   mapping 调 TicketVersionDao.get_version_by_id——该方法已只有 async 版
   （ticket_version_dao 是早期迁移文件），同步 Session 传入返回协程，
   后台线程跑任务报 "'coroutine' object has no attribute 'version_key'"。
   改调 get_version_by_id_sync 修复，并用 AST 审计脚本确认全文件再无
   同步函数调用 async-only DAO 的残留。

### 同步版保留决策（归属验证）

- sync create 的两个 service 调用方均合法：TicketService.add_message
  （controller run_in_threadpool 桥接的同步方法）、log_pull _process_download
  链（ThreadPoolExecutor(max_workers=2) 后台线程池，批9 方法论㉞）；
- _process_task/_run_task 后台线程链整体保留同步，httpx L908 归属该链不动；
- E2E 中 HEAD sync 版对照还发现既有 bug：sync save_repo_mapping_services
  已无任何调用方但内部调 async-only DAO，本身是死代码（阶段6 清理）。

### 方法论

- ㊺ AST 调用归属审计脚本化：解析 service 文件收集"DAO 方法名→
  async/sync 实现"，再遍历每个同步函数体的 XDao.yyy(db) 调用，
  报告 async-only 命中——比逐处人眼排查可靠，批13+ 继续用；
- ㊻ E2E 报错栈要追到底层帧：MissingGreenlet 表面看是 transform_result
  问题，解析日志 ANSI 后定位业务帧才发现根因在 search_tickets_async 的
  expire_all（跨批组合缺陷）；
- ㊼ 状态机时序敏感分支用直调验证：cancel created→canceled 在假 Agent
  场景下任务 1 秒内进 FAILED，HTTP 时序赶不上，把任务置回 created 后
  直调 async 方法验证（等价状态机分支）。

### 验证

- AST 扫描：批12 六文件 async 方法体内 _async 后缀调用漏 await = 0；
  同步函数调用 async-only DAO = 0（修复后）；ruff 归一化与 HEAD diff = 0；
- pytest 失败集与 HEAD 基线逐项 IDENTICAL（30 项：24F+6E）；
- sqlite E2E（真实启动 9099）：repo-mapping 新增/编辑（默认互斥 async
  链）/分页列表（decorate 两参数版，versionName 回填正确）/删除全通；
  create 六分支（无 Agent、Agent 不存在、Provider 不存在、Agent 在线
  完整链任务创建成功、版本缺失、映射缺失）语义与 sync 版一致；任务
  后台执行→失败（假 Agent 离线判定正确）→retry 重提交→cancel 终态
  拒绝+created→canceled 真实取消（直调验证）→resend 无锚点 skip 语义
  正确；幂等 create 同参数 outcome=created（新指纹因任务ID参与计算，
  与 sync 版行为一致）；never awaited=0、greenlet=0（修复后）。

## 批13：轻量AI测试工作台全链异步化（light_ai_test 17方法 + 5接口直await）

**提交**：8fe415ca（8 文件 +325/-129）。

### 范围决策（盘点→归属验证）

- **改造面**：light_ai_test 工作台 5 个 controller 接口（options/tickets/
  context/prompt-content/run）——这是用户实时交互链路，run_in_threadpool
  桥接是本批唯一真实阻塞点；service 17 个方法全部 `_async` 化（run_test
  五类任务链 sync_extract/classification/translate/title_summary/knowledge、
  _require_ticket/_resolve_provider/_resolve_prompt_content/_call_model、
  审计读写 _write/_finish_test_execution_record）；
- **保留同步**：auto_classification（L112 主分类链、L126 批量重新分类）、
  light_ai sync_notify（L3303）、topic_stats——调用宿主全部是 celery 任务/
  后台线程链（方法论㊴归属验证逐处确认），待阶段5 Celery 桥接审计统一
  处理；_read_origin_description 纯内存操作保持同步。

### 改造内容

- **service**（ticket_light_ai_test_service.py 整文件重写）：
  - 模型调用切换 `_call_model_async` → `generate_text_with_usage_async`
    （批10 协议层异步版）；
  - 审计读写改 `async with AsyncSessionLocal() as audit_db` 独立会话，
    替代 sync 版 SessionLocal 闭包，审计失败不影响测试执行语义保持；
  - Provider 解析走 `get_ai_provider_by_code_async`、提示词走
    `texts_by_codes_async`、工单查询走 `get_ticket_by_no_async`；
  - sync_extract/classification 链走 `build_ticket_comment_context_async`
    （auto_classification 新增 async 版）+ `load_sync_config` async 版；
- **controller**：5 接口 AsyncSession + async_get_db 直 await，零
  run_in_threadpool；
- **DAO/Service 缺口补齐**：ticket_dao.search_tickets_by_keyword_async
  （or_ 七字段 like，不带 defer，注释批9 方法论㉜）、
  ai_prompt_template_dao.get_prompt_template_options_async、
  ai_prompt_template_service.get_prompt_template_options_services_async、
  ai_task_execution_service.add/update _async（逐行对齐 sync 版：
  add 校验 task_type/task_name 非空+normalize+commit；update 不存在返回
  失败+空值回退原值+七字段 strip or None）。

### E2E 揪出的 1 个真缺陷（修复）+ 数据坑

1. **knowledge 测试链 timeline 契约不匹配**（HEAD 既存坏链暴露）：
   sync 版 `_run_knowledge_test` 调 `get_timeline_services`——该方法批2
   已迁 async（HEAD sync 版未 await，传协程进 `_build_knowledge_context`
   本身就是坏的），await 后真跑又暴露第二层：它返回 HTTP 响应形状的
   transform dict，而 `_build_knowledge_context` 契约是 ORM 属性访问。
   生产链口径（`generate_ticket_knowledge_case` ← `get_timeline_sync`）
   确认后改为直接 `await TicketDao.get_timeline(db, ticket_id,
   include_comments=False)`（ORM 实体版），与生产上下文构建完全一致；
2. **假 Provider 数据坑**（E2E 测试数据问题，非代码缺陷）：手工 INSERT
   的 provider_level 空串触发 AiProviderOptionModel int 校验 500（options
   接口复测时发现）；JSON 列空串导致 JSONDecodeError。均按真实取值
   修正（provider_level=0、supported_usages/`["ticket_light_text"]`、
   supported_executors/`["direct_http"]`、api_key_cipher_text 用
   ApiKeyUtil.encrypt_api_key 生成合法密文）。

### E2E 分支覆盖

- options：5 任务类型+Provider+模板结构正确（数据修正后）；
- tickets：关键字搜索命中 INC-B13-001；
- context：存在工单返回 currentFields；prompt-content：空编码拒绝；
- run 语义分支：不存在工单/不存在 Provider/坏任务类型→ ValueError
  正确转译；translate + knowledge 完整链→触达 HTTP 层，假地址
  127.0.0.1:1 连接失败正确转译 `All connection attempts failed`，
  elapsedMs≈2100 反映真实耗时（能力校验拒绝→密钥解密失败→协议
  不支持→连接失败四层递进全部验证）；
- 审计表确认：sys_ai_task_execution 记录经 AsyncSessionLocal 独立会话
  写入成功（task_type=ticket_translate_test/ticket_knowledge_extract_test、
  status=failed、error_message 转译文本、request_payload 含 systemPrompt/
  userPrompt）；日志 never awaited=0、greenlet=0。

### 方法论

- ㊾ 测试链与生产链共用上下文构建时，数据形状必须对齐生产链而非
  HTTP 响应：`get_timeline_services` 是 HTTP 响应形状（transform dict），
  DAO `get_timeline` 是 ORM 实体形状——`_build_knowledge_context` 按
  属性访问取值，测试链应取后者。判断依据：顺着生产调用方
  （generate_ticket_knowledge_case ← ticket_service L2248）看它喂的
  是 `get_timeline_sync`（ORM 版）；
- ㊿ E2E 改代码后必须确认进程加载了新代码：无 --reload 的 uvicorn
  不会热更新，重跑请求验证"修复无效"前先核对启动时间戳/重启进程，
  避免误判修复方案本身有问题；
- ㊿A 假 Provider 造数五要素：JSON 列写合法 JSON 字符串（'[]'/'{}'/
  '["usage"]'）、provider_level 写 int、api_key_cipher_text 用应用加密
  函数生成、api_protocol 取协议层实际支持的分支名（openai_chat_
  completions 而非 openai_chat）、base_url 用不可达端口触发连接层。

### 验证

- AST 扫描：同步函数调用 async-only DAO = 0（283 个 async-only 方法）；
- pytest 失败集与批12 基线 IDENTICAL（30 项）；ruff 归一化 diff=0
  IDENTICAL（注意：归一化 sed 表达式要与基线文件生成时完全一致，
  否则出现伪 diff）；
- sqlite E2E（真实启动 9099）全分支通过如上，knowledge 修复后
  systemPrompt 正常构建、审计落库正确。

## 批14：embedding 写链路与 Excel 导入全链异步化（rebuild 两模式去阻塞 + 修复批2既存 import 坏链）

**提交**：b69b5bac（6 文件 +735/-32）。

### 范围决策（盘点→归属验证）

- **改造面**：rebuild 接口（`/ticket/similarity/rebuild`）——前端在用
  （web/src config.js/ticket.js 两处）；run_in_background=True（默认）走
  FastAPI BackgroundTasks，原同步函数在**事件循环内**执行，长时间重建
  期间整进程所有请求被阻塞，是本批真实阻塞点；import_excel 接口链
  （批2 async 化时 controller 未换会话，实锤坏链，见下）；
- **保留同步**：case 索引链（`_index_executor` 专用 ThreadPoolExecutor，
  批9 方法论㉞）、`update_ticket`/`create_knowledge_from_ticket`
  （controller run_in_threadpool 桥接）、sync 大编排
  （ticket_sync_service/ticket_sync_post_process_service，阶段5 边界）；
- similarity_query sync 版补偿刷新（missing/stale 时同步 vectorize）
  走 threadpool 同步域合法（批4 已定语义：async 版不补偿）。

### 修复批2 既存坏链（import_excel）

- **根因**：批2 把 `import_excel` 改成 async 方法（内部 `await
  TicketDao.add_ticket` 等已 await 化），但 controller 注入没换——仍是
  `query_db: Session = Depends(get_db)`，同步 Session 传给 async DAO 的
  `await db.execute(...)` 必然 `TypeError: object
  ChunkedIteratorResult can't be used in 'await' expression`——该接口
  自批2 起线上必挂（sqlite 直测实锤）；
- **修复**：controller 换 `async_get_db`；service 内部遗留同步点全部
  async 化：`_resolve_import_relation_fields`（query_db.query → select
  化 await execute）、`_save_rca_async`（upsert_rca_sync → upsert_rca）、
  版本关联 `assign_detected_ticket_version` await 化（async 版已存在，
  sync 版调用是批2漏改）、`add_event_sync → add_event`、
  `vectorize_tickets_for_scene → _async`、commit/rollback await 化；
- **教训**：方法 async 化时必须同步审计 controller 的会话注入类型——
  async 方法签名注解 AsyncSession 不拦运行期，注入 Session 只在真实
  请求时炸（pytest 打桩遮蔽，E2E 未覆盖该接口所以漏到批14 才发现）。

### embedding service async 方法群（10 个，反向双态）

- `vectorize_ticket_async`：与 sync 版逐行对齐（profile upsert →
  get_metadata → 内容哈希 → 幂等跳过判定 → embed_text_async → 审计
  写入 → upsert_embedding_record → Qdrant 同步判定）；
- `vectorize_tickets_async`/`vectorize_ticket_for_scene_async`/
  `vectorize_tickets_for_scene_async`：批量与场景开关包装；
- `rebuild_ticket_embeddings_async`：分批循环逐行对齐（外部失败熔断
  abort 语义、幂等跳过计数、Qdrant 缓存同步计数全保留）；
- `rebuild_with_independent_session_async`（后台入口，async def 供
  BackgroundTasks 事件循环 await）/`rebuild_result_with_independent_
  session_async`（前台直 await 入口）——均 AsyncSessionLocal 独立会话；
- `_write_embedding_execution_record_async`：审计走 AsyncSessionLocal
  独立会话 + add_ai_task_execution_services_async；
- `_upsert_qdrant_ticket_async`：httpx.AsyncClient 外发；
- DAO 缺口 4 方法（upsert_embedding_record/upsert_ticket_similarity_
  profile/list+count_tickets_for_embedding 的 _async）、profile service
  补 `upsert_profile_async`。

### E2E 分支覆盖

- rebuild 前台模式：local_hash 1 工单 processed=1、idempotentSkipped=1
  （内容哈希幂等跳过判定正确）、qdrantSynced=False；
- rebuild 后台模式：mode=background 响应后事件循环 await 执行完成，
  trace_id 串联日志（rebuild_with_independent_session_async → 重建
  结束）；
- rebuild 外部 Embedding 模式：假地址触发 `外部Embedding生成失败，
  严格模式不回退本地哈希` 熔断（abortReason 语义正确），失败路径无
  审计记录（token_usage 为空不落审计=既有语义）；假 embeddings 服务
  成功路径 + 直调验证审计写入成功（status=success、token_usage 落库）；
- import 接口（坏链修复验证）：2 行导入→1 成功 1 重复号跳过；
  工单+RCA+2 条版本关联+128 维向量记录（quality_status=ready）+
  相似画像全部落库；embeddingCount=1（场景开关命中）。

### 已知边界（sqlite 环境特有）

- sqlite 下重建主会话持写锁未提交时，审计独立会话 INSERT 触发
  `database is locked`，被设计内的 try/except 兜住只记告警不影响主
  流程；MySQL（生产）行级锁不同表无此冲突，属 sqlite 环境特有限制，
  不作代码处理。

### 方法论

- ㊿C 方法 async 化时必须同步审计 controller 会话注入——async 方法
  的 AsyncSession 注解是装饰不拦截运行期，同步 Session 传入只在真实
  请求炸且 pytest 打桩遮蔽；判断方法：grep controller 的 Depends 注入
  与 service await 调用链交叉核对；
- ㊿D FastAPI BackgroundTasks 加同步函数 = 事件循环内阻塞执行（响应
  已返回但仍占循环）——长任务必须 async def 化或改线程池；"后台"
  不等于不阻塞，要看任务函数的执行载体；
- ㊿E DAO 方法名带不带 _async 后缀不统一（早期迁移 list_rca_by_ticket_ids
  是 async 无后缀，批13 后统一加后缀）——脚本迁移前先 grep 确认
  async 版真实名称，不能按命名规律推断（批8 方法论㉚的变体）；
- ㊿F sqlite 并发写锁：主会话写事务未提交时独立会话 INSERT 报
  database is locked——E2E 验证独立会话写入需避开主会话持锁窗口或
  直调验证，MySQL 无此限制。

### 验证

- AST 双向扫描：async 方法体内 _async 调用漏 await=1（async for 语法
  既有误报，批4 方法论⑬）；同步函数调 async-only DAO=0（310 个
  async-only 方法）；
- pytest 失败集与批13 基线 IDENTICAL（30 项）；ruff 归一化 IDENTICAL
  （再次踩 ㊿B 归一化模式不一致伪 diff，本次 sed 与基线生成对齐后通过）；
- sqlite E2E 如上全分支通过，never awaited=0。

## 批15：metrics 采集配置全链直 await + hrm 用例 hook 脚本线程池化（quickjs 不再阻塞事件循环）

**提交**：ec8c5c08（5 文件 +312/-82）。

### 范围决策（盘点→归属验证）

- **改造面一（metrics 域）**：controller 8 接口全部是 `async def` +
  `run_in_threadpool` 桥（低效模式：事件循环与线程池各跑一遍）——
  换 `async_get_db` 直 await；
- **改造面二（hrm runner hook 链）**：`run_test`/`for_debug` 是 async
  接口，TestRunner 主体（HTTP/WebSocket）已走 AsyncClient，但 hook
  脚本执行（`exec_js` 的 quickjs.Context、`exec_python` 的 compile/exec、
  用户 debugtalk 函数）是同步阻塞且直接运行在事件循环内——用例脚本
  中 `while(true)` 即可卡死整进程。10 个 hook 链方法 async 化，解释器
  执行经 `run_in_threadpool` 下放线程池；
- **合法保留**：`PushDataToServer(threading.Thread)` 采集推送线程、
  case 索引线程池、websocket 专用线程桥（`start_loop`/`send`/`receive`
  的 `run_coroutine_threadsafe` 跨线程调度模式）。

### 改造内容

- **metrics DAO** +5 async（list/get/add/update/delete profiles，
  select 化）；
- **metrics config service** +6 _async（list/get/create/update/
  update_status/delete；`record_push_result` 同步版保留——采集线程
  回调 `_on_push_result` 用 SessionLocal 短事务调用，属后台线程域）；
- **memory_snapshot service** +3（_load_config_row_async/get_config_
  async/update_config_async，ConfigDao async 版已存在）；
- **metrics controller** 8 接口直 await（`describe_runtime` 纯内存读
  改同步直调，不再进线程池）；
- **case_runner**：`__sys_case_hook`/`__custom_case_hook`/`__exec_hook_
  script`（case 级 3 个）+ `exec_hook_script`/`sys_step_hook`/`custom_
  step_hook`/`teststep_setup_handler`/`teststep_tearndown_handler`/
  `before_teststep_handler`/`after_teststep_handler`（step 级 7 个）
  全部 async 化；quickjs/exec/debugtalk 调用包 `run_in_threadpool`；
  run() 内调用点全部补 await。

### 验证

- AST 审计：sync 方法内直调 async 方法 = 0（websocket 跨线程桥 4 处
  为既有合法模式）；pytest 失败集与批14 基线 IDENTICAL（30 项）；
- ruff 全量归一化净减 1（case_runner I001 顺手 --fix），无新增（
  metrics controller 的 E501 为既有超长行长度的平移）；
- sqlite E2E：metrics 8 接口 12 步全分支（空列表→新增→详情（密码
  掩码标记）→修改（不带密码保留旧密码）→重名拒绝 601→启停→
  runtime→快照配置 get+put→列表复核→删除→删后查 601）全部通过；
  never awaited=0。

## 批16：工单协同写链路异步化（评论/消息/RCA 直 await）+ 修复快照接口 500 与事件写入坏链（b16，commit bcc5a292）

### 改造范围

深链分拣结论：`change_ticket_status` / `create_knowledge_from_ticket` / `export_tickets`
按批3方法论①保留同步域——事务边界内含 AI 分类外发、知识提炼外发、通知链路。
本批改造面收敛为三条短写链 + 一条读链：

- ticket_dao：+`upsert_ticket_similarity_case_async`（对齐 sync 版：查重→add 或
  13 字段属性覆盖→flush，保留人工确认状态语义）。
- TicketCommentCoreService：+`add_message_async`（复用 `TicketDao.add_message`，
  签名与 sync 版逐参对齐）。
- TicketSimilarityCaseService：+`upsert_draft_async`（查重/SHA256 哈希/revision
  递增/verified 保护语义逐行对齐；`build_case_payload`/`build_case_text` 为纯函数直接复用）。
- TicketService：
  - +`add_comment_async`：评论落库→消息流→事件→commit；出站同步（bitable/飞书话题）
    与 sync 版不同，改为 **主事务 commit 后用独立同步会话（SessionLocal）+ run_in_threadpool
    执行**——外发函数 `sync_local_comment_outbound` 对 DB 只读，独立会话无事务边界影响；
    先提交再外发避免 sqlite 双会话锁竞争；外发异常仅告警不影响评论已落库（与 sync 版
    吞异常语义一致）。
  - +`add_message_async`：消息流→事件→commit→可选 AI 追问走
    `create_analysis_task_services_async`（该 async 版内部自带 commit，与 sync 版语义一致）。
  - +`upsert_rca_async`：RCA upsert→工单根因/方案回写→processed_at 判定→事件→
    `create_snapshot`（async 版）→`upsert_draft_async`→commit→线程池索引投递
    （`enqueue_index_for_ticket` 线程池合法保留）。
  - +`get_messages_services_async`：读链直 await；相似工单查询用异步变体
    `search_similar_tickets_by_ticket_async`（向量 missing/stale 时不补偿刷新，
    返回状态由前端引导重建，与批15 确立的异步链路语义一致）。
- controller（ticket_crud_controller）：comments POST / messages GET+POST / rca PUT /
  snapshots POST 五接口换 `AsyncSession + async_get_db` 直 await，去 run_in_threadpool 双跳。

### 顺手修复的既存缺陷（非本批引入，E2E 暴露）

1. **快照接口 100% 500**：`add_ticket_snapshot` 用 `run_in_threadpool(TicketService.create_snapshot, ...)`
   调用的是 async 函数——线程池内调用只返回协程对象，`.is_success` 必炸 AttributeError。
   修复：换 AsyncSession 依赖直 await。教训：async 函数绝不能作为 run_in_threadpool 目标，
   这类错误静态检查不报、调用即坏。
2. **事件写入坏链**：`create_snapshot_sync` 内调用 `TicketDao.add_event_sync_sync`——
   DAO 无此方法（批2 大批量迁移时多打一个后缀），change_ticket_status 深链与 sync 版
   upsert_rca 经此路径时必炸 AttributeError。修复：改为 `add_event_sync`。
   教训：`xxx_sync_sync` 双后缀名是迁移期 sed 事故特征，可用
   `grep -oE "\.(add|update|upsert|list|get)_[a-z_]*_sync_sync"` 做全仓排查。
3. **async 版 create_snapshot 内部误用**：async 版对 AsyncSession 调同步
   `_add_message`/`add_event_sync`（sync flush 在 AsyncSession 上会炸或静默丢数据）。
   修复：改 `TicketCommentCoreService.add_message_async` + `TicketDao.add_event` 并补 await。
   该方法此前无调用方（死代码），本批 upsert_rca_async 让它复活前必须先修。

### 既存语义说明（不改动，记录备查）

RCA 深链创建的快照落库 `source_type='manual'` 而非 'rca'：`TicketSnapshotModel.source_type`
默认值是 `"manual"`（非 None），`exclude_none=True` 不剔除，`data.update(explicit)` 覆盖了
传入的 `source_type="rca"`。sync 版 `create_snapshot_sync` 行为完全相同（既存语义），
按"迁移保留业务语义"原则不改，避免本批混入行为变更。

### 验证

- ruff 归一化对比批15 基线：IDENTICAL（零新增；注意基线需 `sort -u` 去重，
  concise 输出含 `Found N errors` 统计行需过滤）。
- pytest 全量：失败集 30 项与批15 基线逐项 IDENTICAL（24F/6E/569P）。
- AST 扫描：新增 7 个 async 方法全部调用点 await 覆盖。
- sqlite E2E（五接口实测）：
  - GET messages 200：异步读链正常，相似查询返回 stale 状态与引导提示（不补偿刷新）；
  - POST comments 200：评论落库+消息流+事件；outboundSync 返回
    `{"skipped": true, "reason": "message_sync_disabled"}`——出站链真实执行了配置检查
    （sqlite 种子库未启用消息同步），不再是硬编码 skip；
  - POST messages 200：消息落库+事件，run_ai=false 不触发 AI；
  - PUT rca 200：RCA upsert+工单回写（root_cause_type/processed_at）+事件+快照 V1+
    案例草稿（draft/rca/revision=1/last_index_status=ready）；
  - POST snapshots 200（修复验证）：快照 V2 生成。
  - GET messages 复查：messages=4（评论/消息/快照V1/快照V2 消息流）、snapshots=2、
    latestSnapshot 正确。
  - never awaited=0。
- 剩余风险：出站同步改为 commit 后执行，若外发成功但进程恰在响应前崩溃，
  sync 版会回滚整单而 async 版评论已落库——语义差异极小且方向更安全（评论不丢）。

## 批17：hrm 通用提示词域全链异步化 + 相似案例状态接口直 await（b17，commit af735a09）

### 改造范围

- ModuleCommonPromptDao 8 方法 async 化（反向双态，sync 变体保留给
  `get_prompt_text` 工单分析链规划能力——当前无调用方但属规划内功能）。
  分页 count 改 `select(func.count()).select_from(stmt.subquery())` 子查询；
  update/soft_delete 改 `update()` 构造 + `result.rowcount` 对齐返回值。
- ModuleCommonPromptService 6 方法 `_async`（`_build_model_async` 是 async 版——
  内部要 await 计数 DAO，列表页逐行构建会连环 await）；IntegrityError 捕获
  与"恢复已删除配置"分支语义逐行对齐；`db.refresh` 补 await。
- controller 7 接口换 `AsyncSession + async_get_db` 直 await，去
  starlette `run_in_threadpool`（此前用了 starlette 而非 fastapi 的同名函数，行为相同）。
- TicketSimilarityCaseService +`update_status_async`/`update_status_with_event_async`
  （verified 校验/rejected 记名/AI_RECOMMENDED 事件语义对齐）；
  crud controller 的 `similarity-case/status` 接口直 await，去 3 处
  run_in_threadpool 中转（含 `await run_in_threadpool(query_db.commit)` 这种
  纯 I/O 也被线程池包一层的极端双跳写法）。

### 范围决策：剩余线程池桥的分拣结论（重要）

对全仓 controller 剩余 42 处 run_in_threadpool 逐一分拣：

- **合法线程池终态（保留，不再迁移）**：
  - log_pull 14 桥：rg 子进程搜索、zip/tar 递归解压、httpx 流式下载、
    内存指标 NDJSON 流——CPU/子进程/流式重活，线程池是正确归宿；
  - 导出 2 桥（工单导出/问题实例导出）：openpyxl 生成 Excel 同步重活；
  - 详情 bundle 桥（get_ticket_messages_bundle_sync）：相似查询的补偿刷新
    需要同步外发 Embedding/Qdrant（批4 语义），整体留同步域；
  - 工单 create/edit 2 桥：`*_with_independent_session` 深链含
    change_ticket_status 同域（事务内 AI 外发），阶段5 随大编排一起评估。
- **阶段5 范围（sync_external_ticket 大编排）**：sync_controller 5 桥、
  webhook 飞书事件深链（handle_feishu_message_event）、knowledge 提炼桥。

### 验证

- ruff：**净消除 3 项**（common_prompt controller/service 的 I001 与 service
  E501 属基线旧账，本批重写顺带修掉），零新增。
- pytest 全量：失败集 30 项 IDENTICAL（24F/6E/569P）。
- AST 扫描：新增 15 个 async 方法调用点 await 全覆盖。
- sqlite E2E：
  - common_prompt 8 步全生命周期：新增 200 → 分页 rows 顶层（PageResponseModel
    展平，无 data 包装）→ 详情 200 → options 200 → 修改 200（update_time 变化）→
    重复编码 601 → 删除 200 → 删后详情 601；
  - 案例状态接口：verified 确认 200，落库 reusable=1/verified_by=admin，
    AI_RECOMMENDED 事件写入确认；
  - never awaited=0。

## 阶段5：飞书消息 webhook 入站链全异步化 + sync_external_ticket 大编排保留定论（b18，commit cfa50c7d）

### 范围决策（本阶段核心产出）

**sync_external_ticket 大编排整体保留同步域**，理由链完整可复核：

- 事务边界内含 5 处 AI 外发（字段提取、标题摘要、描述翻译、AI 分类、自动化内
  相似检索），AI 模型调用与 DB 事务纠缠（批3方法论①）；拆解需把提交点重排为
  "先落库后补 AI"，但补 AI 失败路径的状态语义（publishState/extractState/
  automationSnapshot 三方一致性）重构风险大于收益；
- run_sync_automation 下游牵动通知外发（TicketNotifyService→MessageHandler）、
  日志拉取创建（TicketLogPullService）、向量刷新、群推送 finalize——每条支线
  又是独立编排；
- Celery 降级桥（dispatch_deferred_sync_post_process_task 无 worker 时回退
  本地线程）与 celery worker 侧任务（celery_tasks.py:714）必须保持同步会话；
  async 化 worker 侧无意义，宿主同步则编排同步。
- 整链 30+ 方法迁移需跨 8 个文件，与上述结构性收益不匹配。定论：**该链是
  sync 域合法终态**，接口层已由 run_in_threadpool 托管不阻塞事件循环。

**SessionLocal 直用点分拣**（全仓 38 处）：

- 合法保留：celery 任务体、后台专用线程（采集线程回调、websocket 线程、
  hook 执行器）、独立会话回填（审计/日志落库 run_blocking 桥）、批次脚本；
- 已有双态：日志落库 service（会话类型自适应）、批16 评论出站同步。

### 改造范围（webhook 入站链）

飞书消息事件回调是独立入口（`/ticket/webhook/feishu/message`），不在大编排
事务内，全链干净可迁移：

- ticket_group_push_anchor_dao：+`list_anchors_by_ticket_id_async`/
  `match_ticket_ids_by_message_values_async`（锚点索引匹配）。
- ticket_dao：+`get_comment_by_source_segment_key_async`/
  `get_comment_by_source_content_hash_async`/`update_comment_async`/
  `update_message_by_reference_async`。
- ticket_sync_notify_service：+`update/get_bitable_record_fields_async`
  （走批6 `_request_feishu_json_async` + 共享租户 token 缓存）+
  `resolve_feishu_auth_async`（命名对齐）。
- ticket_comment_core_service：+`upsert_synced_comment_async`——本批最重的
  方法，分段幂等键查重/内容哈希跨来源去重/覆盖更新+消息流引用回填/新建+
  external_comment 消息+事件，四分支语义逐行对齐。
- ticket_message_sync_service：+`handle_feishu_message_event_async` 主流程
  （配置门禁/chat 白名单/机器人忽略/锚点匹配）+ 4 个 async helper
  （_match 锚点索引+防跨群、_resolve_sender 飞书用户外发、_reply_anchor、
  append_comment_to_bitable 多维表格回写）。
- ticket_controller（webhook）：回调接口换 `async_get_db` 直 await。

### 验证

- ruff 相对批17 IDENTICAL（零新增零消除）。
- pytest 失败集 30 项 IDENTICAL。
- await 全链覆盖扫描：15 个新方法调用点零遗漏。
- sqlite E2E webhook 七分支：
  1. challenge 握手直通（原样返回）；
  2. 空消息体 → empty_message；
  3. messageSync 未启用 → message_sync_disabled；
  4. 启用后锚点不命中 → ticket_not_matched；
  5. 文本含工单号命中 → commentAction=created，comment/message/event 三表落库确认
    （user_name 走飞书用户解析失败兜底"飞书用户"，source_type=feishu_thread）；
  6. 同 message_id 幂等重放 → commentAction=skipped（commentId 不变）；
  7. never awaited=0。
- 注：多维表格回写分支在 E2E 中因 syncFeishuCommentToBitable 未配置而 skipped，
  其 async 外发层语义与同步版逐行对齐（假凭证行为由批6 E2E 已验证的同层
  _request_feishu_json_async 保证）。

## 阶段6：全局清理——零调用 _sync 变体与死代码删除（b19）

### 清理范围

- **删除 38 个零调用 `_sync` 变体**：ticket_dao 17（workflow 12/knowledge 2/
  delete_ticket/get_tickets_for_sync/get_existing_ticket_nos/get_user_options）、
  ticket_issue_dao 12、ticket_version_dao 6、agent_dao+agent_service 2、
  save_repo_mapping_services 1（async 版为唯一主方法）。
- **删除 utils/feishu.py 整文件**（105 行）：唯一引用是 scheduler_promo.py 里
  注释掉的 import，属零引用死代码。
- 净减 554 行。

### 盘点定论

107 个 `_sync` 定义 → **63 个有调用方保留**（宿主为同步域大编排/Celery 任务/
后台专用线程/独立会话回填，均为批17/阶段5 确立的合法终态）+ 44 个零调用
（本次删 38 个确凿项；其余 6 个是统计脚本对私有 helper 与间接引用的误报，
人工复核有调用方：_run_outbound_sync/_delete_sync/_collect_cleanup_report_ids_sync/
_add_operation_log_sync/_add_login_log_sync/get_ticket_messages_bundle_sync）。

### 清理方法论

1. 零调用判定必须三重复核：全仓 grep（含 tests/scripts/module_task）+
   私有 helper 误报排除（脚本按"定义行即声明"过滤会误杀 run_in_threadpool
   间接引用的私有 helper）+ 间接调用排查（run_blocking/run_in_threadpool
   传函数引用不出现 `name(` 形式）。
2. AST 删除法：定位方法行范围（含 @classmethod 装饰器与上方注释），从后
   往前删避免行号漂移，删后 `ast.parse` 自证合法。
3. 同名方法跨文件统计会互相污染（by_name 聚合把其他文件同名定义当调用），
   按 (文件, 方法) 对逐个验证。

### 验证

- ruff 相对阶段5 IDENTICAL（零新增）。
- pytest 失败集 30 项 IDENTICAL（24F/6E/569P）。
- E2E 冒烟 6 项：工单列表/issue 列表/version 列表/AI 仓库映射/工单详情
  （bundle 保留域）/webhook challenge（阶段5 链回归），never-awaited=0。

### 项目收尾状态

阶段 0-6 全部完成。剩余可选项：aiomysql×OceanBase 生产连通性 dev 冒烟、
前端 client 侧验证；`_sync` 变体保留 63 个为各同步域合法宿主长期共存，
不设删除时间表。

## dev 环境完整验证：aiomysql×OceanBase 真实库闭环（阶段6 收官后）

### 环境与结论

- 后端：`uv run python app.py --env=dev`（.env.dev：OceanBase 192.168.100.12:59406/
  apitest，MySQL 8.4.0 兼容模式，APP_PORT=9099，APP_ROOT_PATH=/dev-api）。
- 前端：复用 E:\xj\api-test-platform\web 的 vite dev server（80 端口，proxy
  /dev-api → localhost:9099，rewrite 去前缀），当前 async 仓库 web 无需 npm install。
- 结论：aiomysql×OceanBase 连通、读链/写链/前端全链路验证通过，
  async-migration-verification-gaps 中的 OceanBase 缺口正式闭环。

### 启动即炸缺陷修复（config/database.py）

`_build_async_engine` 的 connect_args 沿用了 pymysql 的 read_timeout/write_timeout，
而 aiomysql.connect 只接受 connect_timeout（异步驱动以 await 控制超时，无 socket
级参数），dev 启动直接 `TypeError: connect() got an unexpected keyword argument
'read_timeout'`。修复：connect_args 仅保留 connect_timeout；读写超时由
SQLALCHEMY_WARN_20/语句超时机制兜底。已用 inspect.signature 复核 aiomysql.connect
参数表佐证。

### 验证矩阵

1. 登录与读链：admin 登录成功；工单列表（total=1432）、issue 列表、version
   列表、工单详情 bundle 均正常返回。
2. 写链落库（真实 OceanBase）：评论（ticket_comment 1 条）、RCA（根因/方案写入）、
   ACR 快照 V1/V2（ticket_snapshot 2 条）、相似案例草稿+向量（ticket_similarity_case
   draft）全部确认落库。
3. 前端浏览器验证（80 端口 vite → 9099 异步后端 → OceanBase）：
   - admin/admin123 登录成功，首页统计正常；
   - 工单列表页 20 条真实数据渲染（INC00001793482 首行）；
   - 详情页概览/相似工单/AI 分析/评论/历史五区正常；评论 tab 可见 dev 写入的
     "dev环境异步化验证评论"，历史 tab 可见 RCA、ACR 快照 V1/V2、案例草稿；
   - issue/version 页面数据渲染正常。
4. never-awaited=0（后端日志无协程未 await 告警）。

### 备注

- dev/sqlite 日志中的 bcrypt/passlib Traceback 为既存无害告警（passlib 读取
  bcrypt 版本失败），与本次改造无关。
- 前端登录按钮的 Playwright 可达性点击超时为页面自身遮挡/动画问题（DOM 点击
  正常成功），非后端链路问题。
