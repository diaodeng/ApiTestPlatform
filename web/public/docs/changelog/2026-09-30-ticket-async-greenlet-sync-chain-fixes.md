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

## 注意事项

- 后续异步化改造中新增带 `defer` 的异步 DAO 查询时，序列化必须避免全列遍历工具（`CamelCaseUtil.transform_result` 直接收 ORM 对象的用法），要么显式逐字段取值，要么先过滤未加载列。
- 批9 结论重申：异步链路中 `defer` + 会话内全列 transform = MissingGreenlet。
