# 2026-09-30 工单列表异步懒加载崩溃与外部同步链路三处修复

## 问题背景

生产环境（.env.prod，mysql+aiomysql 异步链路）在异步化改造（批2 `7d2768a1`、批12 `5bf4061c`）合入后，出现三个必现报错：

### 问题一：工单列表接口 MissingGreenlet

`GET /ticket/list` 分页查询带出 AI 分析摘要装饰时报错：

```
sqlalchemy.exc.MissingGreenlet: greenlet_spawn has not been called; can't call await_only() here.
[SQL: SELECT ticket_ai_analysis_task.prompt_text ... WHERE task_id = %s]
```

根因链路：

1. DAO `TicketAiDao.list_latest_tasks_by_ticket_ids` 对 `prompt_text`、`raw_output`、`analysis_context` 三个大 TEXT 列做了 `defer` 延迟加载（省内存意图正确）。
2. 序列化方法 `TicketAiAnalysisService._serialize_task_summary` 内部调用 `CamelCaseUtil.transform_result(task)`，该工具会遍历 ORM 实体的**全部列**做 `getattr`。
3. `getattr` 触及被 defer 的列时，SQLAlchemy 发起同步懒加载回表查询；在 AsyncSession/aiomysql 异步上下文中懒加载没有 greenlet 包装，直接抛 `MissingGreenlet`。

同步链路里同样的代码是"静默回表加载大字段后又 pop 丢弃"（浪费但不崩），异步链路则直接崩溃。原注释声称"序列化后 pop 掉大字段避免回表"，但 pop 发生在 transform_result 之后，懒加载在 transform_result 内部就已触发，该优化从未真正生效。

同文件 `list_ticket_tasks_async` 的注释（批9 结论）早已记录过同类问题并采用"异步方法不带 defer"的规避，批12 新增的 `list_latest_tasks_by_ticket_ids` 未沿用该结论。

### 问题二：飞书长连接消息事件 AttributeError

飞书 WebSocket 消息事件处理失败：`type object 'TicketCommentCoreService' has no attribute 'add_message_sync'`。

根因：批2 提交将本类内部调用 `cls.add_message(` 机械批量改名为 `cls.add_message_sync(`（DAO 层方法确实改名了，但本 service 自己的方法 `add_message` 并未改名），导致同步版 `upsert_synced_comment` 新建评论后写入消息流时调用不存在的方法。异步版 `upsert_synced_comment_async` 调用 `add_message_async` 正常，不受影响。

### 问题三：外部工单同步 'coroutine' object has no attribute 'get'

`TicketSyncService.sync_external_ticket`（同步方法）报错 `'coroutine' object has no attribute 'get'`，影响外部同步接口、飞书多维表格主动拉取定时任务、远端拉取和手动自动化四条链路。

根因：批2 将 `TicketService.get_ticket_detail_services` 改为 async（AsyncSession），但同步域的 `sync_external_ticket` 两处调用未同步处理，拿到的是未 await 的 coroutine，随后 `result["syncSummary"] = ...result.get("extraData")` 对 coroutine 取值崩溃。同时该方法被调用后 coroutine 从未 await，属于协程泄漏。

## 修复内容

### 修复一：`_serialize_task_summary` 只序列化已加载列

- 用 `sqlalchemy.inspect(task).unloaded` 取出未加载列集合，仅对已加载列做 `getattr` 后再交给 `transform_result`。
- 被 defer 的大字段不再出现在结果字典中（原实现靠 pop 移除），摘要输出内容不变。
- 同步链路顺带受益：不再静默回表把三个大 TEXT 字段拉进内存再丢弃，defer 的省内存意图真正生效。
- 同步 `_sync` 变体走同一个方法，自动一起修好。
- 修正方法注释，原注释描述的"pop 避免回表"与实际行为不符。

### 修复二：`cls.add_message_sync` 恢复为 `cls.add_message`

- `ticket_comment_core_service.py` 中 `upsert_synced_comment` 内部调用改回本类真实存在的 `add_message` 方法，飞书消息同步写入消息流恢复正常。

### 修复三：新增 `get_ticket_detail_services_sync` 同步变体

按项目双链路惯例补齐同步域详情方法，并替换 `sync_external_ticket` 两处调用：

- `TicketService.get_ticket_detail_services_sync`：流程与异步主方法逐行对齐（transform → 装饰 → 版本标签 → Issue 摘要 → 关联码 → 日志拉取摘要 → AI 摘要 → 提示词分层），不含协同消息 bundle（与异步主方法一致，由详情接口另行经线程池组装）。
- 配套新增同步辅助：`TicketService._attach_issue_summary_sync`、`TicketService._attach_relation_codes_sync`、`TicketIssueDao.list_issue_summary_by_ids_sync`（该 DAO 方法此前只有 async 版）。
- 替换 `ticket_sync_service.py` 两处调用（defer_post_process 分支与完整后处理分支）。

## 涉及文件

- `server/modules/ticket/service/ai/ticket_ai_analysis_service.py` — 修复一：`_serialize_task_summary` 跳过未加载列。
- `server/modules/ticket/service/collaboration/ticket_comment_core_service.py` — 修复二：`cls.add_message_sync` 改回 `cls.add_message`。
- `server/modules/ticket/service/core/ticket_service.py` — 修复三：新增 `get_ticket_detail_services_sync`、`_attach_issue_summary_sync`、`_attach_relation_codes_sync`。
- `server/modules/ticket/dao/ticket_issue_dao.py` — 修复三：新增 `list_issue_summary_by_ids_sync`。
- `server/modules/ticket/service/sync/ticket_sync_service.py` — 修复三：两处详情调用切到同步变体。

## 追加修复（同日 17:51）：日志拉取列表接口同类崩溃

工单日志拉取记录列表接口 `GET /ticket/log/pull/list`（按工单查询）报同类 `MissingGreenlet`，SQL 为 `SELECT ticket_log_pull_record.exception_detail ...`。

根因与修复一完全相同：`TicketLogPullDao.list_ticket_records_async` 对 `compressed_content`、`exception_detail` 两个大列做了 defer，而 `AsyncPageUtil.paginate` 在会话内用 `CamelCaseUtil.transform_result` 全列遍历，触碰被 defer 的列触发同步懒加载崩溃。

处理：

- `list_ticket_records_async` 去掉 defer（照同文件 `list_log_pull_records_async` 已注释的批9 结论），与同步版执行语义一致。
- AST 全仓扫描确认含 defer 的异步方法共 4 处，逐一核判下游：
  - `TicketAiDao.list_latest_tasks_by_ticket_ids` — 已由修复一修好（序列化过滤未加载列）；
  - `TicketLogPullDao.list_latest_records_by_ticket_ids` — 安全，下游 `_to_record_summary` 显式逐字段取值；
  - `TicketLogPullDao.get_record_meta_by_id_async` — 安全，retry/stop 链路只读元数据字段，不触碰延迟列；
  - `TicketLogPullDao.list_ticket_records_async` — 本次炸点，已修。
- 新增回归防线测试 `server/tests/test_no_defer_in_async_dao.py`：AST 扫描断言异步方法体内不新增 defer 调用（白名单三个有意保留且下游安全的存量方法），防止后续批次第五次踩雷。

## 验证结果

- 异步链路复现验证：sqlite+aiosqlite 内存库中，defer 列 + `_serialize_task_summary` 序列化正常，defer 列值为 None、摘要字段提取正确；反证修复前写法（直接 `transform_result(task)`）在同一环境必抛 `MissingGreenlet`。
- 修复二端到端：内存库中 `upsert_synced_comment` 新建评论并成功写入 `external_comment` 消息流记录。
- 修复三端到端：`get_ticket_detail_services_sync` 走完整装饰链返回真实 dict（非 coroutine），装饰键齐全。
- 追加修复端到端：内存库中 `list_ticket_records_async` 异步分页（含大字段记录）正常返回全列数据，无懒加载崩溃；回归防线测试通过。
- ruff：改动文件零错误；`modules/ticket/ + utils/common_util.py` 范围错误数与基线完全一致（43 个，均为存量）。
- pytest：`test_ticket_sync_mapping_boundary.py` 修复前后失败集合逐项一致（13 个存量失败，与本次改动无关）；`test_ticket_export_service.py` 3 通过；`test_ticket_list_stat_filter.py`、`test_ticket_list_submit_time.py`、`test_ticket_read_service.py` 共 10 通过；`test_ticket_ai_token_usage.py` 1 个失败为基线已有；`test_no_defer_in_async_dao.py` 通过。
- 未执行：生产环境 mysql 实测（需发版后观察工单列表页、日志拉取列表页与多维表格拉取定时任务日志）。

## 追加修复二（同日 18:05）：AI 分析提交接口同类崩溃（expire_all 形态）

手动创建工单 AI 分析任务接口 `create_analysis_task_services_async` 报同类 `MissingGreenlet`，但形态不同：SQL 是对 `ticket_log_pull_record` 的**整行重查**（非延迟列回表）。

根因：批9 内存优化让向量相似度检索的分页扫描在每页处理完后调用 `expire_all()` 清空会话身份映射（防止 2664 条 × 1024 维向量对象跨页累积，约 85MB）。`expire_all()` 是会话级操作，把调用方 `_build_context_payload_async` 已载入的 `log_record`（日志拉取记录实体）也一并置为过期；该方法只显式 refresh 了 `ticket` 与 `mapping` 两个实体，随后访问 `log_record.id` 触发同步属性刷新，在异步会话中炸 `MissingGreenlet`。日志记录实体的过期还可能来自方法链中其他 commit（如日志版本号回填）。

处理：

- 异步向量扫描 `_scan_embedding_pages_async` 的页内清理从 `expire_all()` 改为 `expunge` 页内向量记录：向量记录扫描完即弃，逐页移出会话身份映射与原内存目标一致，且不再波及调用方已载入的其他实体。同步链路 `_scan_embedding_pages` 保持 `expire_all()` 不变（同步会话可透明重查）。
- `_build_context_payload_async` 补 `log_record` 防御刷新（refresh 失败静默跳过，记录被删除时按缺省值降级），防御方法链中任何 commit 导致的实体过期。

## 验证结果（追加修复二）

- 端到端对比：异步会话中 `expire_all()` 后访问实体属性复现 `MissingGreenlet`；改 expunge 后同场景实体属性正常可读。
- 完整路径验证：真实向量分页迭代器扫描（含 expunge）后，调用方已载入的日志记录实体属性可正常访问。
- `tests/test_ticket_embedding_service.py` 34 个用例全部通过（与基线一致，无新增失败）。
- ruff：改动文件零错误。

## 涉及文件（追加修复二）

- `server/modules/ticket/service/ai/ticket_embedding_service.py` — 异步向量扫描页内清理改 expunge。
- `server/modules/ticket/service/ai/ticket_ai_analysis_service.py` — `_build_context_payload_async` 补 log_record 防御刷新。

## 追加修复三（2026-10-01 01:00）：AI 分析提交接口同步 DAO 收到异步会话

手动创建工单 AI 分析任务接口（与追加修复二同接口）报 `'AsyncSession' object has no attribute 'query'`。

根因：`_build_worker_runtime_config_context` 是同步/异步两条任务启动链路共用的方法，内部无条件调用同步 DAO `AiProviderModelDao.get_provider_model_by_id`（`db.query(...)`）。异步链路传入的是 AsyncSession，`.query` 属性不存在直接 AttributeError。这是批2"同步 DAO 加 `_async` 变体、调用方分拣"改造的漏网点——共享工具方法没有按会话类型分派。

处理：

- `_build_worker_runtime_config_context` 改为 async 方法，内部按 `isinstance(db, AsyncSession)` 分派：异步会话走 `get_provider_model_by_id_async`，同步会话走原同步 DAO。
- 同步链路调用点（`create_analysis_task_services`，后台线程同步域）：不引入 async 依赖，改为内联同步实现（`get_provider_model_by_id` + `build_worker_runtime_config`），行为与原方法完全一致。
- 异步链路调用点（`create_analysis_task_services_async`）：加 `await`。
- 全仓扫描确认 `_build_worker_runtime_config_context` 仅这两个调用点；`AiProviderCapabilityService` 的两个方法（`resolve_preferred_executor`/`require_provider_eligibility`）为纯内存逻辑，无会话访问，安全。

## 验证结果（追加修复三）

- 同步 DAO 真库验证：`get_provider_model_by_id` 在同步 sqlite 会话正常返回模型行与 overrides。
- 异步分派验证：AsyncSession 实例分派走 `get_provider_model_by_id_async`（stub 断言），配置合并结果正确；空模型名短路路径返回空 dict。
- ruff 零错误；`test_ticket_ai_token_usage`（1 失败为基线已有）、`test_ticket_export_service`、`test_no_defer_in_async_dao`、`test_ticket_embedding_service` 共 46 通过。

## 涉及文件（追加修复三）

- `server/modules/ticket/service/ai/ticket_ai_analysis_service.py` — `_build_worker_runtime_config_context` async 化并按会话分派；同步调用点内联同步实现。

## 追加修复四（2026-10-01 06:28 报错，定时任务事件循环亲和缺陷）

凭证自动刷新定时任务（`refresh_credentials`）执行报 `RuntimeError: Task got Future attached to a different loop`，任务状态 failed（任务ID 2000009）。

该问题与工单域此前六处崩溃无关，属于异步化改造的另一独立缺陷：

- 根因：异步注册任务由执行器 `_execute_job_function` 统一 `asyncio.run(result)` 驱动，而 `asyncio.run` **每次调用都新建临时事件循环并在结束后销毁**；异步引擎的连接池（`pool_pre_ping=True`）是**引擎级、跨任务长驻**的。上一个任务循环建立的 aiomysql 连接归还池中后，下一次任务在新循环里从池中取到旧连接，pre_ping 发 ping 时底层 Future 仍绑定在已销毁的旧循环上，抛出上述错误。定时任务每次换循环 × 连接池跨循环存活 = 必现。
- 修复（方案1，执行器统一处理）：`_execute_job_function` 对 async 任务改为先 `await async_engine.dispose()` 销毁异步连接池再执行任务协程，让每个临时循环都使用全新连接。改动集中在执行器一处，三个 async 注册任务（凭证刷新、配置任务资源清理、运行恢复）全部覆盖；dispose 幂等可重复执行，定时任务频次低下建连开销可接受。
- 顺带修复：测试报告清理任务（`cleanup_test_reports`）此前是同步会话 `SessionLocal()` 传给 async 方法 `ReportService.delete_reports` 再 `asyncio.run` 包装——asyncio 协程内持同步 Session 且同样有循环亲和隐患。新增 `ReportService.delete_reports_sync` 同步变体（实际删除逻辑 `_collect_cleanup_report_ids_sync`/`_delete_sync` 本就是纯同步 DB 操作，异步版只是 run_in_threadpool 包装），任务函数退回纯同步调用链，不再经过协程。

## 验证结果（追加修复四）

- 执行器路径验证：async 注册任务经 `_execute_job_function` 完整执行并返回结果，连续两轮执行验证 dispose 幂等；同步任务路径行为不变。
- 对照实验：跨 `asyncio.run` 循环复用引擎时，dispose 前取旧连接异常（症状因驱动而异，aiomysql 为 different loop）、dispose 后连续多轮正常。
- ruff：改动文件零错误（`scheduler_maintenance.py` 剩余 1 个 E501 为基线已有）。
- pytest：`report/celery/scheduler` 相关用例修复前后失败集合一致（3 个失败均为 `test_python_assert_ast` 存量，与本次无关）。
- 未执行：生产 mysql+aiomysql 实测（需发版后观察凭证刷新定时任务下次执行日志）。

## 涉及文件（追加修复四）

- `server/module_task/celery_tasks.py` — `_execute_job_function` async 任务统一 dispose 后执行。
- `server/module_hrm/service/report_service.py` — 新增 `delete_reports_sync` 同步变体。
- `server/module_task/scheduler_maintenance.py` — 报告清理任务改用同步变体，移除无用 asyncio 导入。

## 注意事项

- 后续异步化改造中新增带 `defer` 的异步 DAO 查询时，序列化必须避免全列遍历工具（`CamelCaseUtil.transform_result` 直接收 ORM 对象的用法），要么显式逐字段取值，要么先过滤未加载列。
- 批9 结论重申：异步链路中 `defer` + 会话内全列 transform = MissingGreenlet。
- 异步会话中禁止 `expire_all()`：会把调用方已载入的全部实体置为过期，后续属性访问触发同步刷新崩溃。需要逐页/逐批释放实体时用 `expunge` 只摘除自己产出的对象。
- 同步/异步双链路共用的工具方法内禁止无条件调用同步 DAO：必须按会话类型分派（`isinstance(db, AsyncSession)`）或拆成两个方法。`AsyncSession` 没有 `.query`/`.execute` 同步语义，传给同步 DAO 要么 AttributeError 要么隐性阻塞。
- 定时任务事件循环铁律：`asyncio.run` 每次新建临时循环，禁止在临时循环内使用跨循环存活的资源（异步连接池）；async 注册任务统一由执行器在执行前 dispose 异步引擎连接池。定时任务里的业务逻辑若本质是同步 DB 操作，直接写同步任务函数，不要为包装成 async 而引入协程。
- 回归防线 `server/tests/test_no_defer_in_async_dao.py` 拦截 defer 类；expire_all、会话分派、循环亲和类目前靠本记录与代码注释约束，新增会话级清理、共享工具方法或定时任务前先对照本记录铁律。
