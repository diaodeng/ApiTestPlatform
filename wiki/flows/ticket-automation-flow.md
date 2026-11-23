---
title: 工单自动化链路流程
type: flow
source_type: code
entry_points:
  - type: http
    method: POST
    path: /ticket
    trigger: 新增工单时可携带自动拉日志与自动AI配置
  - type: http
    method: POST
    path: /ticket/{ticket_id}/log-pulls
    trigger: 工单详情页或创建后自动提交日志拉取任务
  - type: http
    method: POST
    path: /ticket/{ticket_id}/ai-analysis
    trigger: 手工或日志拉取成功后触发AI分析任务
  - type: http
    method: POST
    path: /ticket/sync/automation/manual-run
    trigger: 在同步配置页按工单号手动补跑 bitable_pull 场景自动化
created: 2026-05-22
updated: 2026-09-18
---

# 工单自动化链路流程

该流程描述工单创建、导入、手工新增后的自动拉日志与日志后自动 AI 分析链路，以及手工日志拉取、手工 AI 分析共用的任务编排方式。当前链路支持从工单信息直接提取商家、门店、POS 和日期拉取日志，并在日志中自动提取版本号后继续分析。

```mermaid
sequenceDiagram
  participant U as 工单操作人
  participant W as 工单前端
  participant C as ticket_controller
  participant CFG as 工单同步AI配置服务
  participant S as TicketService/LogPullService/AIService
  participant GW as FastAPI内部网关
  participant R as Redis队列
  participant A as Agent
  participant X as 外部日志平台

  U->>W: 新增/导入/拉取工单，选择是否自动拉日志/自动AI
  W->>C: POST /ticket
  C->>CFG: 读取 ticket.sync.automation 场景配置
  C->>S: 创建工单并在 extra_data 中记录自动化配置
  S->>S: 映射当前系统模块并按模块 ID/Code/名称判定自动化关注范围
  alt 范围外
    S->>S: 仅保留同步与规则映射，跳过 AI、日志、向量和自动群推送
  else 范围内
  S->>S: 读取自动化结果通知配置并快照到工单和日志任务
  S->>S: 根据商家/门店/POS/日期创建日志拉取任务
  S->>X: 提交日志申请并下载/解析压缩包
  X-->>S: 返回压缩包或结果地址
  S->>S: 按快照配置推送日志拉取成功、失败或跳过结果
  S->>S: 日志成功后从文本提取版本号
  S->>S: 日志成功后检查 _automation 配置
  S->>S: 自动 AI 按快照检查历史成功记录、活动任务和内部工单状态
  alt 条件不满足
    S->>S: 记录 auto-ai skipped 原因，不提交 AI 任务
  else 条件满足
    S->>C: 提交 AI 分析任务请求（含 agentCode）
  end
  C->>GW: 通过内部网关提交 AI 分析请求
  GW->>R: 申请队列位置并检查并发租约
  GW->>A: 按 Agent 并发上限转发 AI 分析任务
  A->>A: 本地执行 Codex Worker
  A-->>C: 回传 AI 分析结果
  C->>W: 按快照配置推送AI完成或失败通知
  C->>S: 回写工单 AI 分析结果 / RCA / 事件
  S->>S: 写入AI消息与ACR快照
  S->>S: 关闭工单时自动生成知识库案例
  S-->>W: 返回工单创建与自动化结果
  end
```

## 入口信息

| 类型 | 方法 | 路径 | 触发条件 |
|---|---|---|---|
| http | POST | `/ticket` | 创建工单时可同时填写日志拉取与自动 AI 配置 |
| http | POST | `/ticket/{ticket_id}/log-pulls` | 工单详情页手工提交日志拉取，或工单创建后自动触发 |
| http | POST | `/ticket/{ticket_id}/ai-analysis` | 手工发起 AI 分析，或日志拉取成功后自动触发 |
| http | POST | `/ticket/sync/automation/manual-run` | 在同步配置页按工单号手动补跑 `bitable_pull` 场景自动化 |

## 详细步骤

| 步骤 | 说明 |
|---|---|
| 1 | 新增、导入或远端拉取工单时，前端可勾选是否需要拉取日志，并在同一表单里填写日志拉取参数。 |
| 2 | 日志拉取参数支持商家、门店、POS 和日期组合；页面会先从系统配置拉取可选商家/门店，再按选择联动约束门店候选。 |
| 3 | 若勾选“日志后自动 AI”，前端同时要求选择 Agent；后端会把 Agent 编码与通知配置一并写入日志拉取记录的内部自动化配置。 |
| 4 | `TicketService.create_ticket` 在保存工单后可同步创建日志拉取任务，并把自动化配置写入工单 `extra_data.ticket_automation` 便于追溯；日志拉取服务先查外部列表，已可下载时直接进入下载流程，否则提交申请后由后台周期任务批量探测（提交申请与轮询探测解耦，不再阻塞后台线程）。 |
| 5 | 日志拉取下载解析阶段（`TicketLogPullService._process_download`）成功后读取记录中的 `_automation` 配置；该字段仅用于内部自动化联动，不参与外部平台轮询匹配。 |
| 6 | 自动拉日志正式创建记录前，走同参数决策矩阵（`TicketLogPullAutomationDecisionService.decide`）：按工单、环境、商家、门店、POS、数据类型和实际日志范围等关键参数，取同参数**最新一条记录**（不限状态，`list_recent_records_by_pull_identity` + 签名比对）按状态决策——不存在或已取消则创建新拉取；进行中（created/submitting/polling/downloading/processing）则不创建并等待完成，场景要求 AI 而记录快照缺 `autoAiEnabled` 时只补缺失键合并 AI 配置到该记录；成功则复用，且按该记录的 `source_log_pull_record_id` 查最新 AI 任务，无任务才触发分析、已有成功/执行中任务或最近一次失败均跳过；失败（failed/exception）则静默跳过——不创建、不触发 AI、不发通知，仅写工单事件与自动化 meta 留痕（此前只查成功记录，失败记录永远匹配不到导致每次同步重复创建并重复通知）。失败静默靠人工解锁：修正参数后重新拉取产生的新记录成为最新决策依据。 |
| 6.1 | 自动拉日志运行参数由 `TicketSyncAutomationInputService.resolve_runtime_config` 按"默认值 → 字段识别 → hints → 任务级 logPullConfig → AI 统一提取 → 任务级覆盖"优先级合并。AI 统一提取的门店是外部门店编码，2026-09-18 起在合并前会先按门店配置（`ticket_log_pull_store_config` 的 `sap_org_no → org_no`，商家取字段识别/hints/任务级配置，环境取"拉日志默认值"环境分组部分，仅唯一候选时映射成功）转换为内部 org_no 再参与合并，映射成功写入 `aiStoreMappedFrom` 供审计（回归场景 INC00001988278：此前 AI 的外部编码 8555 会覆盖字段识别已映射好的 org_no 558464，提交前门店校验失败导致自动拉日志被跳过）；映射失败保留原值，交由提交前门店校验拦截；`db=None` 的纯单元场景保持历史行为。 |
| 7 | 自动拉日志创建前还会检查 `logPullDefaults.autoLogPullStopCondition`；该配置使用内部工作流状态编码多选，命中任一状态时，本次自动拉日志直接记为 `skipped`，不再创建新的自动日志任务，也不会继续发送无意义的“拉不动日志”失败通知。 |
| 8 | 日志拉取成功后，服务端会先尝试从日志正文中直接提取版本号；提取正则来自日志拉取存储配置 `versionExtractPatterns`（可视化位置：同步自动化页「来源与拉取」→「存储与资源限制」），默认锚定 `ms_h/ms_l/ls_h/ls_l` 特征行，只取 `x.y.z` 起步版本号，避免误提取 `launcher_version`（启动器版本）与 OpenGL 解析版本；配置为空或全部非法时回退内置默认正则。若未找到版本号则发送通知并跳过后续 AI 分析。 |
| 9 | 若自动化配置开启 AI 且存在 Agent 编码，服务端优先复用本轮成功日志；若本轮没有新建日志但工单下已有最近一次成功日志，也会直接复用该记录继续触发分析任务。复用触发时以本次自动化的场景级开关、分析条件与 Agent/Provider 为准覆盖被复用记录自身的快照（`trigger_auto_ai_analysis` 覆盖参数），避免复用他人手工创建且未勾选自动AI的成功记录时被记录快照误跳过（回归场景 INC00001939452）。自动拉日志复用成功记录时还会按记录级 `source_log_pull_record_id` 检查是否已有 AI 任务，已有成功/执行中任务或最近一次失败时跳过重复分析。若自动拉日志因为停止条件被跳过，则同链路自动 AI 也一并跳过。 |
| 10 | `TicketAiAnalysisService.create_analysis_task_services` 将请求里的 `agentCode` 写入任务上下文，后续由服务端编排到对应 agent；日志拉取后的自动 AI 先经过 FastAPI 内部网关 `/qtr/agent/ai-analysis/send/{agent_code}`，再按 Redis 队列和 `ticket.ai.agent.maxConcurrentTasks` 控制单 Agent 并发。2026-11-23 起并发为两层闸门（原派发槽位 `ticket.ai.agent.maxConcurrentTasks` 及其 Redis 排队准入已合并删除）：服务端总并发 `ticket.ai.server.maxConcurrentTasks`（默认 2，`_run_task` 线程级信号量门控，超出排队）+ Agent 本机并发 `ticket_ai_max_concurrent_tasks`（默认 1，本机排队等待，超预算返回 `AI_AGENT_BUSY`）；派发层收到请求即直接下发，Agent 离线立即失败。Agent 离线快速失败（2026-09-14 起）：提交时 Agent 不在连接表立即返回失败（错误信息"当前离线"），排队期间 Agent 掉线同样立即失败，连续 3 次 `WEBSOCKET_NOT_CONNECTED` 转发失败判定连接不可用直接失败——不再空等到总超时（回归场景 INC00001967826 曾排队等待约一小时）。Provider 下发时服务端先合并 `workerEnv` 扩展项，再写入当前 Provider 的密钥、地址和模型；Codex/Claude Worker 初始化任务级配置时覆盖旧工作区值。任务成功或失败结束时都会按通知配置发送消息。若提交在创建任务前被拒绝，返回的 `result.message` 会同时写入 `auto-ai:failed` 工单事件和通知的“原因”变量。 |
| 11 | 同步自动化从 `ticket.sync.automation.automationNotification` 读取结果通知配置，并在开始时快照写入 `ticket.extra_data.ticket_automation.notifyConfig`；自动创建的日志拉取任务同时保存该快照，避免后续配置改动影响已启动任务。 |
| 12 | `TicketNotifyService` 以 `${ticket_no}`、`${merchant_name}`、`${store_name}`、`${stage_label}`、`${status_label}`、`${reason}` 等变量渲染通知模板；日志拉取和 AI 分析的成功、失败与因前置条件跳过都会投递到选定的推送配置。 |
| 13 | agent 端收到任务后执行本地 Codex Worker，结果再经 WebSocket 回传服务端入库；Worker 由后台线程执行，避免阻塞 WebSocket 事件循环。整包日志按工单、日志记录和来源指纹缓存到 Agent 本地 `log_cache`，相同成功日志再次分析直接复用已下载解压目录；手动分析可选择该工单的成功日志，未选择时使用最新成功记录。任务级 Codex Home 会复制基础配置及 `config.toml` 中相对 `model_catalog_json` 引用的模型目录，避免隔离配置缺文件导致 Worker 启动即失败。Worker 失败时会回传脱敏的 Provider、模型、实际基础地址、认证来源和 API Key 指纹；仅当 Codex 输出命中 401/Unauthorized/Invalid token 时，才以同一认证信息异步调用 `GET /models`，不调用模型推理，用于区分 token 无效与 Responses 链路异常。服务端在完整响应分片到达后回写 Future；如果重试同一任务 ID，agent 会先检查工作区历史结果，存在可用结果则直接返回（回传 `cache_hit=true`，result 内 command_line 为 `cached:result.json`），任务仍在运行则提示稍后重试；服务端识别缓存命中后按"复用"处理，不把恢复出的历史 token 写入本次任务与审计，任务状态提示"复用 Agent 缓存结果"。AI 结果 schema 只强制核心分析字段，协同增强字段缺省时由服务端补默认值。 |
| 13.2 | Agent 连接中断自动恢复（2026-09-14 起）：Agent WebSocket 中途断开时，服务端端点 finally 取消等待 Future，网关返回专用错误码 `AGENT_CONNECTION_LOST`，工单任务进入非终态 `pending_recovery`（状态描述"连接中断，等待Agent补交结果"），不发失败通知——网络闪断不是真实失败。客户端 Worker 在后台线程继续执行，结果回传失败时写入本地待补交清单文件（持久化），重连成功后补交；服务端对无等待者的迟到响应分片攒齐后写入 Redis 结果缓存（key=原 request_id，TTL 24 小时）。恢复扫描定时任务 `module_task.scheduler_maintenance.scan_pending_recovery_ai_tasks`（种子 SQL `server/sql/20260914_ticket_ai_recovery_scan_task.sql`，默认 60 秒间隔）周期扫描 `pending_recovery` 任务：缓存命中即重新排队，执行入口 `_load_recovered_agent_response` 直接写回成功（不重复消耗 token）；超过恢复期限（任务超时 + 15 分钟缓冲，存任务上下文 `pendingRecoveryDeadline`）仍无结果则置败并发送失败通知。`pending_recovery` 期间：用户可取消（取消后迟到结果不写回）、不可重试；自动 AI 前置条件将其视为活动任务；服务重启恢复不置败，交由扫描任务按期限兜底。**2026-09-24 补齐**：网关 `CancelledError` 分支原返回 `TASK_CANCELLED(418)`，工单侧不识别导致连接中断被误判为终态失败（`AI_AGENT_TRANSPORT_ERROR`，错误消息渲染为 `()`），迟到结果缓存作废；现改为无条件返回 `AGENT_CONNECTION_LOST(5009)`（该分支只可能由连接级清理触发，用户取消任务走 cancel_task 消息通道不取消 Future），并修复空 args 异常消息回退类型名、`asyncio.TimeoutError` 显式捕获（Python 3.10 下与内置 TimeoutError 未合并）；客户端新增独立周期心跳（每 30 秒主动发 pong，不再仅依赖服务端 ping 被动响应），防 server→client 单向断时客户端沉默导致服务端误判离线（详见 `web/public/docs/changelog/2026-09-24-ticket-ai-agent-connection-lost-5009-fix.md`）。 |
| 13.1 | Token 用量由 Agent 客户端本地统计后仅回传最终汇总值，过程事件流不上传服务端。Codex 以 `--json` JSONL 事件流执行，客户端逐行解析 `turn.completed` 事件并累加所有回合的 `usage`（input/output/cached），得到整个任务总消耗而非最后一次的值；Claude 从 `type=result` 报文的 `modelUsage` 按模型累加（覆盖辅助小模型），无 `modelUsage` 时回退顶层 `usage` 近似值；两者按报文特征双向隔离避免误判。`token_usage` 汇总随成功响应经网关 `AgentResponseWebUI.token_usage` 字段透传，服务端归一化后写入任务记录的 `input_token_count/output_token_count/total_token_count` 和审计执行记录的 `token_usage`。结果本体仍从 `result.json` 读取，用量解析失败不影响任务成功，Token 字段置空。缓存命中直接返回的响应同样会尽力恢复历史 token 用于追溯，但服务端按复用处理不重复入库（见步骤 13）。 |
| 14 | 手工发起日志拉取、手工补录工单和工单详情页中的重新拉取入口仍保留；这些入口复用同一套日志拉取与 AI 分析服务，避免前后端出现两套流程。日志拉取记录自 2026-09-09 起新增 `pull_source`（manual/automation）与 `pull_source_scene` 字段区分拉取来源，`create_log_pull_services` 增加 keyword-only 参数写入；列表接口在 `_to_record_list_item` 出口归一化为 `puller` 展示值（自动化显示「自动」、人工显示 create_by、存量数据按 `command_content._automation.autoCreated` 兜底），迁移 SQL 见 `server/sql/20260909_ticket_log_pull_source.sql`。`_update_status` 同时增加终态写入防护：记录已处于 success/failed/exception/cancelled 时非终态更新被拒绝，下载解析写 SUCCESS 改为条件写入，防止人工停止后后台线程覆盖状态。 |
| 15 | 工单详情页的日志拉取、工单新增页的日志拉取、独立日志拉取管理页是三个前端页面，但共用同一套后端日志拉取模型、选项接口和重试逻辑。 |
| 16 | 工单详情页中商家和门店已切换为联动下拉，不再要求手工输入纯文本或数字。 |
| 13 | 日志拉取记录的重新拉取会从历史 `command_content` 反向恢复提交参数，补齐通知配置与自动化字段，降低“缺少对应参数”问题。 |
| 14 | AI 结果通知在分析成功和失败两种情况下都会发送，方便业务侧闭环确认。 |
| 15 | AI 结果 schema 只强制核心分析字段，协同增强字段缺省时由服务端补默认值。 |
| 16 | 翻译、标题总结、分类、参数提取和知识提炼统一由 `TicketSyncAiConfigService` 从 `ticket.sync.automation` 读取开关、Provider 和提示词；旧 `ticket.ai.*` 配置不再参与运行。同步前会先由 `TicketAutomationScopeService` 对已映射系统模块判定关注范围，范围外只保留基础同步和规则映射，跳过所有自动 AI、日志、向量和自动群推送。 |
| 17 | 多维表格主动拉取任务显式提供 `automation` 时使用任务级配置；未提供时按 `ticket.sync.automation` 的 `bitable_pull` 场景开关执行。 |
| 8 | 工单详情页中的时间线、评论、日志拉取和 AI 分析改为按需加载，评论作为详情一级 tab 独立请求，避免打开详情或历史页时一次性拉取所有数据。 |
| 9 | 协同追问会先写入 `ticket_message`，再复用 AI 分析任务入口读取消息流、快照和相似历史工单做增量分析；相似工单由 `ticket.similarity.config` 选择 `local_hash`、`embedding` 或 `qdrant` Provider，严格按配置查询，失败直接报错或记录日志，不再回退其他 Provider；下发给 Agent 的日志正文会按首尾保留策略截断，避免超大上下文导致上游模型接口失败。数据库向量比对（2026-09-07 起）走 `_score_embedding_pages`：检索文本可提取错误码/Trace ID/Request ID 时先按 `ticket_similarity_signal` 信号索引预筛候选（配置 `signalPrescreenEnabled` 可关），再对候选或全量按 500 条/页分页扫描（`TicketDao.iter_ticket_embedding_pages`）并逐页释放会话实体，替代旧 `yield_per` 全量迭代。 |
| 10 | AI 分析成功后写回 `ticket.ai_analysis`、RCA、AI 消息和 `ticket_snapshot`；工单关闭时自动提炼 `knowledge_article` 供后续相似工单检索。 |
| 11 | 历史工单可通过 `POST /ticket/similarity/rebuild` 批量重建向量，重建文本包含标题、描述、AI 摘要和 RCA；手动指定范围使用 `ticketNos` 传业务工单号，服务端解析为系统 `ticket_id` 后复用重建流程。当前是一条工单一次外部 Embedding 请求，不合并多工单请求。`provider=local_hash` 只写数据库 `embedding_record` 的本地 hash，`provider=embedding` 只写数据库 `embedding_record` 的外部向量，`provider=qdrant` 只同步 Qdrant。同步 Qdrant 前会校验本次实际向量维度与 collection 维度，失败日志会带 Qdrant 响应体；开启 `recreateCollectionOnDimensionMismatch` 时，写入链路会删除旧 collection 并重建。外部异常会熔断后续批量请求。默认 `forceRebuild=false`，同一模型、版本、维度、字段列表和最终文本未变化时会复用本地向量；只有手动开启强制重建才重新请求外部接口。 |
| 12 | 相似工单配置页面可保存 `sceneTriggers`；外部同步、远端拉取、手动新增、手动编辑、Excel 导入和关闭知识沉淀链路会按开关决定是否自动调用向量化。 |
| 13 | 工单详情页相似推荐优先读取当前工单已保存向量并查询库内向量或 Qdrant；当前工单向量缺失或过期时，会按当前 Provider 配置同步刷新向量后再查询相似工单。 |

| 11 | `POST /ticket/sync/automation/manual-run` 按精确工单号手动重放 `bitable_pull` 场景：飞书模式忽略定时开关、常规筛选和时间窗口，仅查询唯一精确匹配的多维表格记录后入库并执行后处理；数据库模式从现有 ORM 工单构造同步模型，只执行后处理，不重新入库或覆盖工单字段。两种模式仍受自动化关注范围和各自动化子开关约束。 |
| 12 | 手动创建工单（`POST /ticket`）保存成功后由 `TicketManualCreatePostProcessService` 桥接到统一后处理编排（`execute_deferred_sync_post_process`，场景 `manual_create`）：表单勾选与 `manual_create` 场景开关取"或"后固化为任务级 automation 快照，再依次执行 AI 同步提取、翻译、AI 分类、同步后自动化（相似工单/自动拉日志/自动 AI）、向量刷新与发布状态收敛。分发优先投递 Celery，Worker 不可用时降级本地后台线程。表单日志拉取参数写入任务级 `log_pull_config`，优先于 AI 提取结果；已内联翻译的工单携带 `origin_description` 原文参与查重，避免二次翻译。 |
| 13 | `manual_create` 场景分类匹配同时识别 `manual_create_auto_category`（统一编排）与 `ticket_manual_create_auto_category`（旧内联路径）两种 source_type 前缀；延后后处理的向量场景映射包含 `manual_create → manualCreate`。当前处理人别名对补齐规则（`ticketAssignee` ↔ `currentAssigneeName`）由 `ticket_person_alias_util.complete_assignee_alias_pair` 统一提供，外部推送与多维表格拉取共用。 |
| 14 | 远端拉取（`remote_pull`）入库后 automation 保持 None，`run_sync_automation` 与翻译开关解析统一读取 `remote_pull` 场景开关；`autoLogPullOnRemotePull`/`autoAiAnalysisOnRemotePull`/`translateOnRemotePull` 打开后内网即按既有链路自动执行（含成功记录复用、停止条件、自动 AI 前置条件检查），未打开时维持"自动化结果随 pending 从公网同步"的双环境默认语义。 |

## 错误处理

| 场景 | 处理方式 |
|---|---|
| 自动拉日志但缺少日志参数 | 创建工单前直接校验并返回失败，阻止生成不完整任务。 |
| 自动 AI 但未选择 Agent | 前端与后端都拒绝提交，避免任务落到默认 Agent。 |
| 日志拉取成功后自动 AI 提交失败 | 保留日志拉取成功结果，并把 `result.message` 同时写入 `auto-ai:failed` 工单事件和通知的“原因”字段；事件会单独提交，避免线程会话关闭时回滚。 |
| 日志正文未提取到版本号 | 发送通知并停止后续 AI 分析，避免把无版本号任务误投递到仓库映射。 |
| Agent 不在线 | AI 分析任务快速失败（2026-09-14 起）：提交时与排队期间检测到 Agent 离线立即返回明确失败原因，不再空等到总超时。 |
| Agent 执行中连接中断 | 任务进入 `pending_recovery` 恢复等待（非失败，不发失败通知），Agent 重连补交后由恢复扫描任务自动写回成功；超恢复期限未补交才置败并通知。网关等待 Future 被连接级清理取消时（2026-09-24 起）统一返回 5009 而非 418，确保该场景可靠进入恢复等待。 |
| 指定 Agent 未连接 | 提交 AI 分析前直接校验在线连接，未连接时接口返回明确原因；若提交后连接异常导致后台快速失败，前端短轮询任务终态并弹出 `errorMessage`。 |
| AI 分析成功或失败 | 分别发送成功/失败通知，通知渠道由页面保存的推送配置决定。 |
| AI 分析结果字段超出快照列长度 | “建议负责人”展示字段按 `ticket_snapshot.owner` 的 100 字符上限截断，完整 AI 结果仍保存在工单分析结果和快照结构化数据中；持久化异常先回滚事务，再将任务标记为失败，避免任务长期停留在执行中。 |
| 自动日志拉取参数不完整、任务创建失败或自动 AI 前置条件不满足 | 记录自动化步骤并按失败通知开关推送工单号、商家、门店和具体原因。 |
| 工单状态命中自动拉日志停止条件 | 自动日志步骤记为 `skipped`，不再创建新的自动日志任务；若已开启“停止运行中自动任务”，系统会在状态变更后和后台扫描时自动取消仍在运行中的自动任务，手工日志任务不受影响。 |
| Codex/OpenAI 返回 `bad_response_status_code` | Agent 返回更明确的上游异常摘要；服务端通过日志截断和放宽增强字段必填约束降低重试失败概率。 |
| Codex 启动返回 `os error 2` | Agent 在启动 Worker 前校验并复制任务级 Codex Home 引用的模型目录文件；引用缺失时返回包含 `model_catalog_json` 路径的明确错误。 |
| Codex 返回 401/Unauthorized/Invalid token | Agent 记录脱敏认证指纹并执行一次无推理的 `/models` 鉴权探测；任务级 `config.toml` 的 `experimental_bearer_token` 优先于 `auth.json`，启动 Worker 时会由 Provider key 覆盖；若探测 401 则优先检查 Provider key，若探测 200 则携带 Worker 与探测 request ID 排查 Provider Responses 链路。 |

| 手动多维表格补跑找不到记录 | 返回失败；检查工单号、飞书连接、工单号字段映射及 `viewId` 的视图筛选。 |
| 手动多维表格补跑出现重复工单号 | 返回失败，不会从多条精确匹配记录中任意选择一条。 |
| 手动数据库快照补跑找不到工单 | 返回失败，不执行任何入库或后处理。 |

## 进程边界注意事项

生产 `start.sh` 由 Supervisor 分别启动 FastAPI、Celery Worker 和 Celery Beat。日志扫描与下载后的自动 AI 触发运行在 Celery Worker；Agent WebSocket 连接及 `connected_agents` 注册表运行在 FastAPI 进程内，普通 Python 内存字典不会跨进程共享。当前实现已通过受保护的 FastAPI 内部网关 `/qtr/agent/ai-analysis/send/{agent_code}` 做跨进程投递，并由 Redis 共享队列和运行中租约控制单 Agent 并发数；Worker 不再直接依赖进程内连接表。该内部直连地址不拼接外部代理前缀（例如 `/prod-api`），外部前缀只由反向代理处理。

## 参见

- [工单域](../entities/services/ticket-domain.md)
- [工单核心数据模型](../entities/data-models/ticket-core-models.md)
- [工单流转路由流程](ticket-workflow-routing.md)

## 被引用

- [内容目录](../index.md)
- [工单域](../entities/services/ticket-domain.md)
- [工单核心数据模型](../entities/data-models/ticket-core-models.md)

## 自动 AI 前置条件

日志拉取记录会保存创建时的 `autoAiAnalysisCondition` 快照。后台自动触发 AI 前，先读取工单 ORM 的内部 `status`，再按配置检查状态允许列表、历史成功分析记录和 `created/running` 活动任务；这些条件全部满足后才创建 AI 任务。失败或取消的历史任务不视为成功，可继续自动重试。手动 AI 分析入口不经过该过滤。 条件归一化和检查由 `TicketAutoAiAnalysisConditionService` 统一提供，日志拉取成功后的自动触发与未拉日志的同步自动化直提路径共用该能力。

## 自动拉日志停止条件

同步自动化配置页的 `logPullDefaults.autoLogPullStopCondition` 用于声明“哪些内部工作流状态命中后，不再继续自动拉日志”。

- `enabled`：总开关，关闭时不生效。
- `statusCodes`：内部工作流状态编码，多选；命中任一状态即停止，不是“某状态之后全部停止”。
- `cancelActiveRecords`：是否自动取消当前工单下仍在执行中的自动日志任务；只会处理 `_automation.autoCreated=true` 的记录，避免误伤手工日志任务。

该配置只影响自动拉日志及其同链路自动 AI 跳过逻辑，不影响手工拉日志、手工 AI 分析和手工重试。
