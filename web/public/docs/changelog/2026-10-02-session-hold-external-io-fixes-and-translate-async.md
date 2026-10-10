# 2026-10-02 会话连接占用治理、SFTP 事件循环阻塞修复与翻译链路异步化

## 背景

异步化改造后，HTTP 请求链路中存在一类"持会话等外部 IO"的写法：请求会话从首次查询起就 checkout 连接池连接、直到请求结束才归还，如果中间夹着 AI/Embedding/Qdrant/飞书/SFTP 等长耗时外部调用（10s～数分钟），连接会被攥住整个外部调用时长，大并发下耗尽连接池（生产 DB_POOL_SIZE=50 + MAX_OVERFLOW=10）。

全仓排查确认 10 处问题点（另发现 1 个 SFTP 阻塞事件循环缺陷和 1 个取消通知必炸 bug）。本次修复其中影响最大的四类，其余待后续批次处理。

## 本次修复内容

### 1. SFTP 同步调用阻塞事件循环（最高优先级，影响全站）

- 文件：`server/modules/configuration_task/service/resource_extended_service.py`
- 问题：`upload_sftp_resource` / `read_resource_content`（SFTP 分支）/ `_delete_provider_file` 直接在事件循环上执行 paramiko 同步网络 IO，SFTP 传输期间整个服务的事件循环冻结（所有请求、WebSocket 全部卡死）。文件头注释声称"调用方必须 run_in_threadpool 包裹"，但 controller 实际是直接 `await`，并未包裹。
- 修复：三个 SFTP 调用点统一收口到新增的 `_sftp_transfer` 纯同步辅助方法，经 `run_in_threadpool` 在线程池执行。产物访问服务（`artifact_access_service`）复用 `read_resource_content`，一并受益。

### 2. AI 分析取消通知静默失败 bug

- 文件：`server/modules/ticket/service/ai/ticket_ai_analysis_service.py`
- 问题：`_notify_agent_task_canceled` 内部用 `asyncio.run(_send())` 发送 WebSocket 取消通知。异步取消链路（`cancel_analysis_task_services_async`）在运行中的事件循环上调用它，`asyncio.run` 在有运行中循环时必抛 RuntimeError，被外层 except 吞掉，导致异步链路的取消通知永远静默失败（Agent 收不到取消，Worker 继续跑完）。
- 修复：改为双形态兼容——检测到运行中的事件循环时 `loop.create_task(_send())` 后台调度发送；无循环（后台线程同步域）时保留 `asyncio.run`。与既有测试 `test_ticket_ai_task_cancel_service` 兼容。

### 3. 相似工单检索隔离出请求会话（两处共用同一修法）

- 文件：`server/modules/ticket/service/ai/ticket_embedding_service.py`
- 问题：`search_tickets_async` 传入调用方的请求会话，内部执行外部 Embedding HTTP 调用（timeout 15–120s）+ Qdrant 检索（15s/次），之后还要继续用该会话查库装配结果——请求会话的连接被占用 30s～2.5min。
- 修复：拆成两段执行——
  - 阶段一：`_search_scored_ids_async`（新增）在 **独立异步短会话**（`AsyncSessionLocal`）内完成"读配置 + 打向量 + 相似度评分"，用完即归还连接；
  - 阶段二：外部 IO 结束后，用调用方请求会话做纯查库的结果装配。
- 涉及调用方：
  - `ticket_ai_analysis_service.py` `create_analysis_task_services_async`（AI 分析提交，P1）——调用点无需改动，自动受益；
  - `ticket_crud_controller.py` `search_ticket_natural_language`（自然语言搜索，P2）——controller 原先注入两个会话（`embedding_db` + `query_db`），现简化为一个 `query_db`。

### 4. 翻译链路异步化（手动翻译接口从线程池桥接改为真异步）

- `server/modules/ticket/service/sync/ticket_sync_ai_config_service.py`：新增 `load_section_async` / `is_enabled_async` / `resolve_task_settings_async`（语义与同步版一致）。
- `server/modules/ticket/service/ai/ticket_light_ai_service.py`：
  - 新增 `translate_ticket_description_async`：配置/Provider/提示词全走异步 DAO，LLM 调用走已有 `_call_model_api_async`（httpx.AsyncClient），审计记录走新增 `_write_execution_record_async` / `_finish_execution_record_async`（独立异步短会话，失败仅告警）；
  - 同步版 `translate_ticket_description` 保留不动（供同步域调用方使用）。
- `server/modules/ticket/service/core/ticket_service.py`：
  - `translate_ticket_description_services` 改为真异步直 await：用请求会话读工单 → await 异步翻译 → 异步写回工单与事件 → commit → 返回详情；删除了线程池独立同步会话变体 `_translate_ticket_description_with_independent_session`（唯一调用方是本方法）。
- 说明：`create_ticket` / `update_ticket`（在线程池独立同步会话中运行）与外部同步后处理（`ticket_sync_post_process_service`）仍为同步域，继续调用同步版翻译，不在本次范围内。

## 已排查但本次不处理（待后续批次）

- P3 凭证 HTTP 刷新（会话跨登录链 30s×N）、P4 工单汇总统计通知（AI+飞书 1–2.5min）、P5 手动群推送、P6 AI 结果回帖补发、P7 凭证认证链测试、P8 Unidata 网关查询（最长 600s）、P10 轻量 AI 测试接口——均为同族"持会话等外部 IO"，修法同本次（配置读齐→短会话关闭→会话外外发→短会话写回）。
- S1 外部同步非 defer 场景持同步连接调 LLM、S2 日志准备接口长下载占同步连接。

## 注意事项（新增铁律）

1. **异步请求链路禁止在请求会话上跨越长耗时外部 IO**：外部调用前用独立短会话查齐所需数据，外部调用放在会话作用域之外（或独立短会话内），之后再用请求会话写回。
2. **paramiko 等同步网络 IO 禁止直接运行在事件循环上**：必须 `run_in_threadpool` 包裹，否则阻塞期间全站无响应。
3. **运行中的事件循环上禁止 `asyncio.run`**：必抛 RuntimeError；需要 fire-and-forget 时用 `loop.create_task`。

## 验证

- `uv run ruff check`（全部改动文件）：通过。
- 相关测试：defer 防线、取消服务、向量服务、SFTP 资源、工单读取/同步等 100+ 用例通过。
- 全量测试：与改动前基线逐条对比，24 个失败全部为存量失败（`test_python_assert_ast` 5 个、`test_ticket_sync_mapping_boundary` 12 个等），**0 个新增失败**。
- 行为验证脚本：SFTP 三操作线程池化后参数透传正确；取消通知循环内/无循环/离线三分支正确；检索拆分后评分阶段用短会话、装配阶段用请求会话且顺序正确。

## 追加修复（同日 22:30）：自动 AI 分析失败群通知不显示真实原因

- 现象：日志拉取成功但自动 AI 分析被跳过/失败时，飞书群通知的"原因"字段只显示 `record_id=2056664303631360` 这类占位符，真实原因（如"工单缺少发生版本"）只能去翻服务端日志。
- 根因：通知模板 `${reason}` 取自 `detail` 参数（`ticket_notify_service.build_template_variables` 的 `"reason": str(detail or message or "-")`），而 `_trigger_auto_ai_analysis` 三处通知调用传的 `detail` 是 `record_id=...` 占位文本；同时用户自定义模板（`【${status_label}】${stage_label}…原因：${reason}…标题…`）不含 `${message}`，message 里的详细描述被丢弃。
- 修复（`ticket_log_pull_service.py` 三处 `detail`）：
  1. 未配置 Provider/Agent 跳过 → `未填写Provider或Agent（record_id=…），请在工单自动化配置中补充 Provider 与 Agent`
  2. 缺少发生版本跳过 → `工单缺少发生版本（record_id=…），请确认日志中包含版本号或先在工单上维护发生版本`
  3. 触发异常 → `{异常信息}（record_id=…）`
- 提交失败分支（detail=提交返回的真实 message）与 log_pull 阶段五处通知（detail 均含真实 error）盘点后无需修改。
- 验证：ruff 通过；模板渲染前后对比确认 reason 输出真实原因；全量测试失败集合与基线一致（24 个存量，0 新增）。

## 追加修复（同日 23:10）：日志提取版本号未回写工单（coroutine 逃逸，INC00002057941）

- 现象：INC00002057941 拉取成功后日志里明确打出"版本提取成功 version_key=1.1.6.8"，但 1 秒后自动 AI 又报"工单缺少发生版本"，最终版本只能由用户手动选择设置。
- 根因：同步链路（Celery 日志拉取后处理）调用了 **async 版** `TicketVersionService.assign_detected_ticket_version` 且未 `await`——Python 不会报错，只是创建一个从未执行的 coroutine，`setattr(ticket, "affected_version_id", ...)` 从未发生，版本回写**静默失效**。这正是批2 期间总结过的"coroutine 逃逸"回归模式在版本域的残留。
- 日志证据链：22:12:50 提取成功（但 assign 是 coroutine 未执行）→ 22:12:51 `version-backfill:skipped`（重查工单仍无版本，且 `storageMode=local` 下 `compressed_content=None`，从入库正文提取也拿不到）→ 22:14:50 第二次拉取同样"提取成功"（同因）→ 22:25 用户手动设置版本。
- 修复（7 处同步域调用改调 `_sync` 版 + 补 1 个同步方法）：
  - `ticket_log_post_process_service.py`：`assign_detected_ticket_version` → `_sync`；`get_version_name_map` → 新增 `get_version_name_map_sync`（原调用在"已有版本"分支返回空字符串假象）。
  - `ticket_log_pull_service.py` `_update_ticket_version_id`：`assign_detected_ticket_version` → `_sync`（此路径返回值还会被取 `.version_id`，理论上有 AttributeError 风险）。
  - `ticket_sync_service.py` `sync_external_ticket`：`validate_ticket_version_ids` / `assign_detected_ticket_version` → `_sync`（外部同步主链路的版本校验与回写同样静默失效）。
  - `ticket_export_service.py`：`attach_ticket_version_labels` → `_sync` ×3（导出文件版本标签列会缺失）。
- 验证：ruff 通过；正则扫描确认 4 个文件无残留非同步调用；全量测试失败集合与基线一致（24 存量，0 新增）。
- 教训：批量 async 化时同步变体必须配套存在，同步调用方必须显式改调 `_sync` 版；"未 await 的 coroutine 被赋值给变量/丢弃"在运行期零报错，只能靠 AST 扫描或行为比对发现。

## 热修（同日 23:30）：相似工单检索 config 漏传导致手动提交分析报错

- 现象：发布本日修复后，手动提交 AI 分析报 `TypeError: _build_ticket_search_result_async() missing 1 required positional argument: 'config'`。
- 根因：本次"检索拆分短会话"改造中，`_search_scored_ids_async` 内部读取了相似度配置 `config`，但拆分后 `search_tickets_async` 调装配方法 `_build_ticket_search_result_async(query_db, scored, safe_limit)` 时漏传第四参 `config`（装配阶段用它做阈值过滤）。行为验证脚本当时 mock 掉了装配方法，没暴露签名不匹配。
- 修复：`_search_scored_ids_async` 返回值改为 `(scored, config)` 元组，`search_tickets_async` 将同一份配置透传给装配阶段（保证评分与阈值过滤使用一致配置）；未启用相似度时返回 `({}, config)`，装配阶段自然返回空列表。
- 影响：AI 分析提交与自然语言搜索两个入口的相似工单检索在拆分后一直处于报错状态（发布即触发）。
- 验证：ruff 通过；mock 行为验证 config 正确透传；向量相关 41 用例通过；全量测试失败集合与基线一致（0 新增）。
- 教训：拆方法时若把"读配置"移入新方法，其返回值必须把配置一并带出；行为验证脚本只验证了调用顺序、没有验证真实签名与参数流转，应至少跑一次不 mock 装配阶段的集成路径。
