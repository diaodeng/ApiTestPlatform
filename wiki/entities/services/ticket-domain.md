---
title: 工单域
type: entity
entity_category: service
source_type: code
canonical: true
knowledge_state: stable
confidence: high
freshness: 2026-10-25
created: 2026-05-20
updated: 2026-10-25
related_files:
  - server/modules/ticket/controller/ticket_controller.py
  - server/modules/ticket/service/core/ticket_read_service.py
  - server/modules/ticket/entity/vo/ticket_read_vo.py
  - server/modules/ticket/service/core/ticket_import_service.py
  - server/modules/ticket/service/core/ticket_processing_metric_service.py
  - server/modules/ticket/service/stats/ticket_processing_stats_service.py
  - server/modules/ticket/util/ticket_statistics_time_util.py
  - server/modules/ticket/service/issue/ticket_issue_service.py
  - server/modules/ticket/service/issue/ticket_relation_service.py
  - server/modules/ticket/service/sync/ticket_sync_service.py
  - server/modules/ticket/service/sync/ticket_sync_payload_service.py
  - server/modules/ticket/service/sync/ticket_sync_post_process_service.py
  - server/modules/ticket/service/sync/ticket_sync_automation_service.py
  - server/modules/ticket/service/sync/ticket_automation_scope_service.py
  - server/modules/ticket/service/sync/ticket_sync_delivery_service.py
  - server/modules/ticket/service/sync/ticket_batch_reclassification_service.py
  - server/modules/ticket/service/sync/ticket_external_sync_request_service.py
  - server/modules/ticket/service/sync/ticket_remote_sync_service.py
  - server/modules/ticket/service/sync/ticket_bitable_pull_service.py
  - server/modules/ticket/service/sync/ticket_sync_config_service.py
  - server/modules/ticket/service/sync/ticket_sync_ai_config_service.py
  - server/modules/ticket/service/sync/ticket_sync_notification_job_service.py
  - server/modules/ticket/service/ai/ticket_auto_classification_service.py
  - server/modules/ticket/service/ai/ticket_light_ai_service.py
  - server/modules/ticket/service/ai/ticket_ai_analysis_service.py
  - server/modules/ticket/service/ai/ticket_ai_recovery_service.py
  - client_new/services/ticket_ai_analysis_service.py
  - client_new/services/ticket_ai_codex_config_service.py
  - server/modules/ticket/service/ai/ticket_embedding_service.py
  - server/modules/ticket/service/ai/ticket_similarity_query_service.py
  - server/modules/ticket/service/log_pull/ticket_log_pull_service.py
  - server/modules/ticket/service/log_pull/ticket_log_service.py
  - server/modules/ticket/service/collaboration/ticket_comment_core_service.py
  - server/modules/ticket/service/collaboration/ticket_comment_image_service.py
  - server/modules/ticket/service/collaboration/ticket_comment_segment_service.py
  - server/modules/ticket/service/collaboration/ticket_message_sync_service.py
  - server/modules/ticket/service/notification/ticket_notify_service.py
  - server/modules/ticket/service/stats/ticket_topic_stats_service.py
  - server/modules/ticket/service/stats/ticket_custom_statistics_definition_service.py
  - server/modules/ticket/service/stats/ticket_custom_statistics_service.py
  - server/modules/ticket/service/stats/ticket_statistics_notification_service.py
  - server/modules/ticket/dao/ticket_processing_stats_dao.py
  - server/modules/ticket/dao/ticket_custom_statistics_dao.py
  - server/modules/ticket/dao/ticket_issue_dao.py
  - server/modules/ticket/dao/ticket_dao.py
  - server/modules/ticket/dao/ticket_log_pull_dao.py
  - server/modules/ticket/dao/ticket_ai_dao.py
  - server/modules/ticket/entity/do/ticket_do.py
  - server/modules/ticket/entity/do/ticket_log_pull_do.py
  - server/modules/ticket/entity/vo/ticket_vo.py
  - server/modules/ticket/entity/vo/ticket_log_pull_vo.py
  - server/modules/ticket/enums/ticket_enums.py
  - server/modules/ticket/util/ticket_common_util.py
  - server/modules/ticket/perms.py
  - web/src/views/ticket/index.vue
  - web/src/views/ticket/components/TicketDetailWithList.vue
  - web/src/views/ticket/components/detail-tabs/TicketDetailOverviewTab.vue
  - web/src/views/ticket/components/detail-tabs/TicketDetailLogPullTab.vue
  - web/src/views/ticket/components/detail-tabs/TicketDetailCollabTab.vue
  - web/src/views/ticket/components/detail-tabs/TicketDetailCommentsTab.vue
  - web/src/views/ticket/components/detail-tabs/TicketDetailHistoryTab.vue
---

# 工单域

工单域负责工单生命周期、评论、事件、RCA、知识库、工作流、统计和日志拉取，是项目中的独立知识管理子系统。

## 统计口径

- `TicketProcessingStatsService` 支持 `statistics_mode=realtime/snapshot`。
- `snapshot` 口径读取冻结快照；自然日、自然周和自然月读取 `ticket_statistics_daily` 自然日快照，业务周读取 `ticket_statistics_period_snapshot` 周期快照。无筛选时读取全局行，带项目、模块、模块 Code 或工单类型筛选时聚合叶子维度行。
- `realtime` 口径继续按主表和事件表实时计算。
- 汇总通知默认走快照口径，统计页可显式切换。
- 2026-10-12 起统计链路支持「统计排除」：`ticket.statistics_excluded=true` 的工单在实时统计、快照生成、自定义统计（`TicketCustomStatisticsDao` 复用 `build_scope_filters`）中一律剔除，与 `del_flag` 软删除语义无关（被排除工单仍在列表正常流转）。排除/恢复由 `TicketStatisticsExcludeService` 提供（权限 `ticket:statistics:exclude`，单次上限 5000 张），每次操作写 `TICKET_UPDATED` 事件审计；统计接口新增 `includeExcluded` 参数（全量视角）与 `excludedCount` 响应字段（被排除且落在统计范围的工单数）。快照按生成时点的排除口径冻结，事后排除/恢复存量工单可通过每日快照任务的 `beginDate+endDate` 范围模式或 `POST /ticket/statistics/snapshot/rebuild` 重算历史快照（upsert 覆盖）。

```mermaid
graph TD
  A[工单控制器] --> B[工单服务]
  B --> C[工单与历史记录]
  B --> D[知识库与向量化]
  B --> E[日志拉取]
  B --> F[工作流与统计]
  B --> G[问题实例归因]
```

## 主要子模块

- 工单列表、状态流转、时间线、评论、RCA。
- 知识库、工作流、统计、日志拉取、导入与向量化。
- 外部字段分类映射：`TicketExternalClassificationMappingService` 按外部接口字段匹配工单类型，支持等于、包含、属于和正则；人工类型优先于外部映射，外部映射优先于 AI。同步自动化页的批量重归类已明确提供 AI、正则、映射三种策略；映射策略只重跑已保存的 `external_field_mapping/raw_payload`，不调用 AI，正则空规则也不会隐式降级到映射。
- 自动化关注范围：`TicketAutomationScopeService` 在外部字段映射得到当前系统模块后，以模块 ID 精确匹配或模块名称关键字包含判定是否允许自动化。结果写入 `ticket.extra_data.automation_scope`；范围外工单仍执行同步、普通映射和外部规则分类，跳过标题/翻译/提取/分类 AI、自动日志与 AI 分析、向量刷新和自动群推送。统计默认范围和自动群推送复用同一配置，群推送原有条件表达式保持不变。
- 可配置趋势：固定问题性质趋势已删除，工单类型趋势按 `issue_type_id/issue_type_name` 聚合；`TicketCustomMetricService` 仅按白名单字段计算管理员定义的指标，并可读取日/业务周通用快照。
- 当前系统自定义统计：`TicketCustomStatisticsService` 按 `ticket.sync.automation.customStatisticsProfiles` 的白名单字段、单一时间口径和范围过滤实时查询工单，再按字段或规则分组聚合。结果只用于本次接口响应或通知，不写入 `ticket_statistics_*`；规则中的 `hasConclusion` 由 `processed_at` 是否为空派生。方案可使用系统推送、飞书应用文本或飞书卡片通知。
- 自动化结果通知：`TicketSyncAutomationService` 读取 `ticket.sync.automation.automationNotification` 并在自动化启动时快照到 `ticket.extra_data.ticket_automation.notifyConfig` 和自动日志任务。`TicketNotifyService` 统一渲染工单、商家、门店、阶段、状态和原因变量，日志拉取与 AI 分析的成功、失败或跳过结果均可按成功/失败开关投递到既有推送配置。
- 问题实例归因：`service/issue/TicketIssueService` 承接 Issue 创建、绑定、解绑、相似工单确认和影响工单数刷新；`TicketRelationService` 只维护补充关系。
- 项目版本中心：`service/core/TicketVersionService` 承接版本主数据、候选版本、发布事实和工单版本关联；AI 仓库映射只维护仓库和分支配置。
- 状态一句话总结（2026-10-13 起）：`service/ai/TicketStatusSummaryService` 面向"给人看"场景，工单流转到 `statusSummaryConfig.statusChangeTriggerStatuses`（默认 [closed]）后用轻量 AI 基于标题/描述/根因/方案/最近 30 条评论生成一句话总结；落库 `extra_data.status_summary(+meta)` + `TicketSnapshot(source_type=status_summary)` + 消息流，**不加主表字段、不参与统计口径**。触发三入口：手动流转副作用区（与 AI 分类同点）、外部同步状态变化（延后/非延后两处）、手动接口 `POST /ticket/status-summary/generate`（单条+批量统一，单次上限 100，权限 `ticket:statussummary:generate`，手动链路跳过总开关、可覆盖 Provider/模型/提示词）。超长输入按"评论尾部→描述尾部"截断（`maxInputChars` 默认 12000）；重复生成由 `regenerateOnReTrigger` 控制，历史版本在快照回溯。默认提示词模板 `ticket_status_summary_default`。

## 问题实例关联与批量归因

问题实例管理以 `ticket_issue` 为主数据，工单通过 `ticket.issue_id/issue_relation_type/issue_confirmed` 保存主归因，`ticket_relation` 继续只承载相似、重复和相关等补充关系。

- `GET /ticket/issues/ticket-options` 按工单号或标题返回最多 20 条轻量候选，问题管理页面使用业务工单号绑定，不要求输入内部 `ticket_id`。
- `POST /ticket/issues/{issue_id}/tickets/bind` 按业务工单号绑定单张工单；原有按工单 ID 的绑定接口继续保留。
- `POST /ticket/issues/bind-batch` 只允许批量绑定到已有 Issue，不按问题类型或相似度自动强绑定。
- 批量绑定先全量校验工单、目标 Issue、项目一致性和已有归属，再在同一事务中更新；默认拒绝覆盖其他 Issue，显式允许重新归因后才转移，并刷新所有受影响 Issue 的工单数。
- 问题管理页面使用远程搜索选择器，不加载全量可关联工单列表；工单详情支持直接关联或更换已有 Issue，工单列表支持当前页多选批量关联。
- Issue 详情的 `firstTicketNo` 由 `first_ticket_id` 反查生成；绑定工单表展示四类工单版本（发生、计划修复、实际修复、实际发版），版本事实仍以工单和版本中心为准。
- 归因和解绑操作写入 `TicketEventType.ISSUE_ATTRIBUTED` 事件，保留操作人、原 Issue、目标 Issue、关系类型和备注，便于审计。

## 2026-06-16 分类统计维度

- 工单统计现在拆分为独立维度：`status` 表示流程状态，`module_id/module_name` 表示业务域，`issue_type_id/issue_type_name` 表示工单类型，`is_problem` 表示是否真实问题，`root_cause_type` 表示根因分类，`solution_type` 表示解决方式，`resolution_code/resolution_name` 表示关闭结果。
- 统计枚举配置统一保存在系统参数 `ticket.sync.automation.statClassification`，由工单同步自动化页面可视化维护；默认枚举来自 `TicketSyncConfigService.DEFAULT_TICKET_STAT_CLASSIFICATIONS`。
- 2026-07-01 起，细分问题类型也进入同一套统计枚举：`problemPatterns`，工单主表落点为 `problem_pattern_code/problem_pattern_name/problem_pattern_confidence/problem_pattern_source/problem_pattern_verified*`。该字段用于统计“内存泄露”“280开头券为纸质券规则说明”等可治理问题模式，`tags` 仅作为辅助检索，不作为领导看板主统计口径。
- 工单分类 AI 的 Provider 与提示词正文统一由系统管理中的 AI Provider / AI 提示词维护；`ticket.sync.automation.aiClassification` 只保存场景开关、Provider 编码和提示词编码选择。
- 2026-08-28 起，工单深度 AI 分析按结构化结果判定成功：Codex 必须退出码为 0，结果文件可解析且通过任务 JSON Schema，`stderr` 非空只作为诊断信息，不再单独判失败；Claude Code 继续按 `--output-format json` 的 `structured_output`、最终 `result` 文本及 `is_error` 处理。分析请求按稳定指纹幂等，已有成功结果直接返回；强制刷新会生成新指纹。每次 Agent 执行尝试使用独立网关请求 ID，避免重试复用旧失败缓存；任务工作区已有有效 `result.json` 时直接返回，不重新启动 Worker。Agent 执行时以当前任务工作区为 Codex 主项目，仅将指定 Git worktree 作为额外目录，任务级配置只信任当前工作区。
- 2026-10-10 起，修复"Worker 失败原因被递归爆栈覆盖"（生产 INC00002098632）：Worker 非零退出后客户端不再调用 `_parse_worker_output`（失败原因由 `_classify_worker_failure` 给出；此前 result 文件缺失会回退解析数 MB stdout，JSON 回溯修复器递归深度无护栏，决策预算 1024 高于 Python 递归上限 1000，1.8MB 事件流直接 RecursionError，真实 429 失败原因被外层兜底覆盖为 "maximum recursion depth exceeded"）。`utils/json_repair.py` 回溯修复 `dfs` 增加 `_MAX_RECURSION_DEPTH=200` 深度护栏，超限放弃修复返回 None（失败语义不变，正常量级修复能力不受影响）；`_parse_failure_token_usage` 通用兜底对超过 200K 字符的 stdout/stderr 跳过 JSON 修复扫描；Codex `turn.failed` 错误文本含 429/Too Many Requests/rate limit/quota exceeded 时映射为 `AI_PROVIDER_QUOTA_EXCEEDED`（与 Claude 侧 `api_error_status=429` 归类对齐），不再报笼统的"AI模型接口返回异常"。
- 2026-07-27 起，分类内联 `promptContent` 已彻底删除；`classify_ticket_statistics` 只按 `aiClassification.promptCode` 读取 `SysAiPromptTemplate`，模板不存在时使用服务内置默认提示词，不再读取同步配置中的历史正文。
- 工单列表、状态流转、RCA、外部同步入库和统计页均读取同一套枚举配置；旧 `category_name` 与 `categoryCounts` 继续保留兼容，不再承担新统计主维度。
- AI 分类统计只允许从启用的固定枚举候选中选择细分问题类型；人工确认的细分问题不会被后续 AI 分类覆盖。
- 工单列表展示工单类型时只读取 `issue_type_name` 或命中配置的 `issue_type_id`，不再回退 `category_name`，避免历史分类/模块文案误显示为新工单类型。
- 工单列表已接入根因分类、解决方式和关闭结果筛选及显示列；列表列显示配置通过当前用户配置 `ticket/ticket_list_columns` 保存。
- 工单统计页的统计块显示配置通过当前用户配置 `ticket/ticket_statistics_blocks` 保存，用户可按关注维度隐藏不需要的统计块。
- `GET /ticket/statistics/trend` 按 `day/week/month` 返回新增、关闭、净增、周期末未关闭存量、工单类型、Top 模块和 Top 细分问题；自定义指标只在请求显式传入 `metricCodes` 时计算或读取快照。
- 用户级偏好采用通用表 `sys_user_config`，以 `user_id + config_type + config_key` 唯一定位，`config_value` 保存少量 JSON 配置；后续用户级 AI prompt/provider 等零散配置优先复用该模型。
- 工单列表页和统计页的模块筛选规则统一：未选择项目时模块候选为全部有效模块，选择项目后候选收敛为所选项目下的模块；列表页新增按 `module_code` 下拉筛选，统计页新增按 `moduleCodes` 多选筛选，`GET /ticket/statistics/overview` 接收 `projectIds/moduleIds/moduleCodes` 参数，后端所有统计维度和状态流转统计都共用该过滤条件。
- 工单列表页支持服务端表头排序，默认 `submitTime desc`，实际按主表 `submit_time DESC, ticket_id DESC` 执行；点击表头会传 `sortField/sortOrder` 重新分页查询。当前可排序列覆盖列表展示字段：工单编号、标题、状态、处理状态、项目、模块、工单类型、问题性质、根因分类、解决方式、关闭结果、细分问题、优先级、来源、1线人员、内部负责人、当前处理人、提交时间和创建时间。
- 2026-07-02 起，工单列表页主要下拉筛选项支持多选：状态、处理状态、项目、模块、模块Code、工单类型、问题性质、根因分类、解决方式、关闭结果、细分问题、内部优先级和三类负责人；前端按逗号分隔提交多值参数（通过 `joinQueryList` 将数组拼成逗号分隔字符串，由 `tansParams` 序列化为 `key=val1%2Cval2` 格式），后端兼容旧单值参数并使用 `IN` 过滤。`Ticket` 模型同步声明常用筛选组合索引，数据库侧已手动创建对应索引。
- 2026-07-16 起，工单列表根因分类和解决方式筛选在 `TicketService` 层会将枚举编码扩展为“编码 + 中文标签”，兼容历史 AI 分类把中文标签写入 `ticket.root_cause_type/solution_type` 的数据；后续 `TicketLightAiService` 自动分类归一化统一回填枚举 `value`，避免继续写 label。
- 2026-10-08 起，列表 `keyword` 关键字同时匹配 `ticket_no`（含外部工单号，外部同步工单的 `ticket_no` 即外部编号）、标题、描述、根因、方案（`ticket_dao.py` 异步/同步两处 or_ 链）；`TicketQueryModel` 新增 `reporter_name` 提单人姓名模糊查询（与 `current_assignee_name`/`internal_owner_name` 对齐，此前提单人仅支持 `reporter_id` 精确查询）；`TicketSummaryModel`（`GET /ticket/{id}/summary`）补齐 `categoryId/categoryName/tags/firstResponseAt/totalProcessSeconds/createBy/createTime/updateBy/updateTime` 供 App「全部字段」视图，service 层 ID 字符串化列表已加入 `categoryId`。
- **注意**：多选查询字段在 `TicketQueryModel` 和 `TicketStatisticsQueryModel` 中的类型必须为 `str | None`（不能是 `str | list[X] | None`）。因为 FastAPI 的 `Query()` 检测到类型含 `list[...]` 时会自动将标量查询值包装成列表（如 `"3,2"` → `["3,2"]`），导致 DAO 的 `_normalize_*_list` 收到已包装的列表后不再拆分，文本字段用 `.in_(["open,closed"])` 查不到数据，整数人员字段则直接触发 Pydantic 验证错误。
- 工单编辑弹窗回填时会抑制项目监听器误清空 `module_id`，模块下拉变更和提交前会按 `module_id` 补齐 `module_name`，保证列表模块列在编辑保存后不丢失。
- 若工单的 `module_name` 来自外部同步或历史数据且无法匹配当前项目 HRM 模块，编辑弹窗会以可创建下拉项形式原样展示并保存文本；只有用户手动选择现有模块时才切换为标准 `module_id/module_name`。
- `first_line_assignee_name` 与 `internal_owner_name` 允许在对应用户 ID 为空时作为原始名称保留，编辑页通过同一个人员选择控件显示，匹配不到现有用户时不强制清空名称。

## 当前关键约束

- 2026-07-11 工单统计第一、二阶段落地：新增系统参数 `ticket.statistics.time.config` 和接口 `GET /ticket/statistics/time-config`，统计页首次进入和重置都会恢复后端返回的默认范围。默认配置按周四 18:00 的当前业务周计算，`rolling_days` 模式文案显示“最近 N 天”，不再称为“最近一周”。
- `GET /ticket/statistics/trend` 新增 `weekBucketMode=calendar_week/business_week`。实时口径周粒度可按业务周起点分桶，旧整体趋势、问题性质趋势、Top 模块、Top 细分问题和新增处理趋势共享同一分桶。快照口径在 `granularity=week&weekBucketMode=business_week` 时读取 `ticket_statistics_period_snapshot`，按周四 18:00 等业务周边界精确统计，不再返回自然日快照限制提示。
- 工单统计页新增用户配置 `ticket/ticket_statistics_detail_columns` 控制趋势明细列，`bucket` 为必选列；统计块和趋势块继续使用 `ticket_statistics_blocks`。
- 工单详情相似推荐优先复用当前工单已保存 `symptom` 向量；`TicketHybridSimilarityService` 在 MySQL 中合并精确信号候选、分批向量扫描和可解释重排，并返回匹配原因、冲突和案例状态。AI/RCA 形成结论后创建 `draft` 案例，人工确认后生成 `case_verified` 向量；生产链路不依赖 Qdrant。
- `#/ticket/detail/:ticketId` 已切到独立详情页 `web/src/views/ticket/detail/index.vue`，页面复用 `TicketDetailView` 并只请求详情、评论和时间线等详情接口，不加载 `useTicketList`，不请求 `/ticket/list`。2026-07-12 起该路由直接挂在顶层，不再进入 `Layout`，因此相似工单“系统详情”打开后不会显示左侧菜单、顶部导航或标签栏。
- 2026-07-17 起，工单管理页内的详情全屏弹窗由 `TicketDetailWithList.vue` 自闭环承接，父页只传 `ticketId/open` 并监听 `changed/closed`；详情组件内部自行加载详情、描述翻译、AI 任务、仓库映射、商家映射和问题绑定。下方 tabs 已拆为概览、日志拉取、协同、评论、历史 5 个子组件，父页不再持有 `ticketDetailContext` 或详情弹窗状态；tab 组件也不再接收详情上下文对象。概览、日志拉取、协同支持 `ticketId/detail/active` 双入口以复用父详情已加载的详情数据，未传详情时按 `ticketId` 自行拉取；评论和历史继续只按 `ticketId` 调用独立接口。
- 2026-07-08 第一阶段已落地：`Ticket.submit_time` 作为统计主时间，`Ticket.processed_at` 作为“首次形成有效排查结论时间”；`first_response_at` 继续表示首次响应/接手，不能替代 `processed_at`。`status` 继续只表达流程位置，前端 `processStatus` 文案已改为“日志/AI进度”，业务处理结论通过 `processingConclusionStatus/processedAt` 展示。方案文档见 [工单处理口径、统计与相似问题治理实施方案](../../../../web/public/docs/2026-07-07-ticket-status-statistics-and-issue-plan.md)，实现记录见 [工单提交时间、处理结论和版本治理第一阶段实现记录](../../../../web/public/docs/2026-07-08-ticket-submit-processed-stats-implementation.md)。
- 同一方案确认保留当前 `resolved_at` 终态写入逻辑，但语义明确为“工单处置完成时间”，不是只代表真实 Bug 修复完成；真实 Bug 修复统计应结合 `is_problem`、`solution_type`、`resolution_code`、`fixed_version`、`released_at` 和 `verified_at`。
- 2026-07-29 起，版本管理菜单提供项目版本与发布记录统一入口。版本发布只登记发布事实，不自动关闭工单；关联工单应在验证通过后按工作流关闭。工单自动发现版本时沉淀为待确认候选版本，AI 仓库映射必须从版本中心选择版本。
- 工单的发生、计划修复、实际修复和实际发版均只保存版本中心 ID；AI 仓库映射和 AI 分析任务同样只保存 `version_id`。版本名称和版本标识由版本中心查询展示，不能再把版本文本写入 `extra_data`。
- 版本号读取和提取统一经过 `ticket_common_util.normalize_ticket_version_key`，会过滤 `version`、`版本号`、`appVersion` 等字段名误识别结果；详情返回由发生版本 ID 派生展示文案。日志下载完成后若已有发生版本 ID 不再扫描日志，提取成功后创建或关联候选版本并写入 `affected_version_id`。
- 2026-07-20 起，工单列表新增“影响版本”列，直接展示 `affected_version/affectedVersion` 并允许在列设置中按用户控制显隐；列表装饰层不再把 `affectedVersion` 强制覆盖成历史 `versionKey`，避免主表发现问题版本和兼容字段混用。
- 2026-07-11 版本治理剩余能力已落地：`TicketReleaseService` 承接 `POST /ticket/release/batch` 和 `GET /ticket/release/statistics`，批量维护只更新版本治理字段并写 `DEPLOYED/VERIFIED` 事件；版本统计读取 `ticket` 当前态，按发生版本和修复/发版版本实时聚合。本轮不新增版本维度快照表，正式周报场景后续再新增 `ticket_version_statistics_daily`。
- 处理统计已下沉到 `service/stats/TicketProcessingStatsService`，控制器 `/ticket/statistics/overview` 和 `/ticket/statistics/trend` 直接调用该服务；DAO 层仅通过 `TicketProcessingStatsDao` 提供范围查询，不在 `TicketService` 中继续增加统计门面。
- 工单统计页趋势必须保留原有整体趋势、问题性质趋势、Top模块趋势和Top细分问题趋势；新增处理口径时只增加独立“处理率与存量趋势”图，`TicketProcessingStatsService.get_statistics_trend` 需要合并 `TicketDao.get_statistics_trend` 的旧趋势字段和新增处理字段，不能用处理口径结果覆盖旧曲线数据。历史用户的 `ticket_statistics_blocks.visibleTrendBlocks` 缺少 `processingTrend` 时，前端按 `configVersion` 自动补齐一次，之后保存为新版配置并尊重用户手动隐藏选择。
- 工单统计接口返回给前端前必须递归转小驼峰；`CamelCaseUtil.transform_result` 只转换最外层字段，不能直接用于 `/ticket/statistics/overview` 和 `/ticket/statistics/trend` 这类包含嵌套数组的响应，否则趋势桶中的 `newCount/problemCount/moduleCounts` 和统计块中的 `issueTypeName/isProblem/rootCauseType` 会被前端读成空值。
- 2026-07-10 第三阶段维度快照已补齐：每日快照任务会生成 `snapshot_scope=all` 全局行和 `snapshot_scope=leaf` 项目/模块/工单类型叶子行；统计页快照口径下项目、模块、模块 Code、工单类型筛选参与聚合，细分问题筛选仍只对实时口径生效。多维度平均耗时按事件数量加权，周/月存量取桶内最后一天各维度存量后求和。
- 2026-07-11 业务周周期快照已补齐：`TicketStatisticsPeriodSnapshot` 保存 `business_week` 周期开始/结束时间、全局行和叶子维度行；定时任务 `ticket_business_week_statistics_snapshot` 默认生成上一完整业务周，也支持 `period_start_time` 和 `begin_time/end_time` 补跑。统计页快照口径选择业务周时，overview 和 trend 都读取该周期表。
- 工单统计 overview 汇总口径优先在后端归一：`null`、空字符串、空白和 `未填写` 统一为“未填写”；`issueTypeCounts`、`resolutionCounts`、`problemPatternCounts` 等 code/name 维度按稳定 code 汇总并使用当前枚举 label 展示，code 为空的历史数据再按名称汇总。前端统计块仍按最终展示文案做兜底合并，避免“解决方式”“关闭结果”“细分问题”出现重复同名行。
- 2026-07-08 第二阶段 Issue 归因层已落地：`ticket_issue` 承载真实问题实例，`ticket.issue_id/issue_relation_type/issue_confirmed` 保存工单主归因，`ticket_relation` 只保留相似、重复、相关等补充关系。相似工单只提供人工确认入口，不根据相似度自动强绑定；本次未新增 Issue 统计看板。
- 2026-07-04 工单拆分后保留多个控制器和子服务：CRUD、同步、日志拉取、AI、配置和 Webhook 路由分别注册；`TicketSyncService` 中仅为兼容拆分前私有入口存在的门面已清理，配置、主动拉取、评论同步、发布状态收敛和 AI 分类统计均直接调用对应子服务。
- 拆分后禁止在 `TicketService`、`TicketMessageSyncService`、`TicketSyncService` 之间通过函数内导入、延迟代理或兼容门面规避依赖问题；跨链路共享能力必须下沉到无上层依赖的独立子服务或 util。当前评论幂等和消息流写入由 `TicketCommentCoreService` 承接，AI 分类统计由 `TicketAutoClassificationService` 承接，用户上下文和版本号工具由 `ticket_common_util` 承接。
- 当前工单服务已按依赖关系组织为独立子包：`service/sync` 承接同步编排、配置、主动拉取、远端拉取、同步交付、payload、延后后处理、自动化、群推送和同步通知任务；`service/ai` 承接 AI 分析、轻量 AI、提示词、自动分类统计和向量能力；`service/log_pull` 承接日志拉取和日志查看；`service/core` 承接工单 CRUD、导入、状态流转、RCA、知识库和快照；`service/collaboration` 承接评论幂等、飞书消息同步和事件监听；`service/notification` 承接通用通知；`service/stats` 承接专题统计；`service/issue` 承接问题实例归因和补充关系。旧 `modules.ticket.service.ticket_*` 顶层服务入口已删除，不保留只转发或 re-export 的兼容文件。
- 当前 `service/sync/TicketSyncService` 仍偏大，但主动拉取已拆入 `TicketBitablePullService`，人员催办和汇总统计通知任务已拆入 `TicketSyncNotificationJobService`，外部推送多维表格邮箱补齐已拆入 `TicketExternalBitableEmailService`，远端 pending 拉取与远端 ack 回写已拆入 `TicketRemoteSyncService`，消费者 pending 拉取、ack 回执、`delivered_revision` 推进和 `syncSummary` 构造已拆入 `TicketSyncDeliveryService`，批量重归类和未归类统计已拆入 `TicketBatchReclassificationService`，外部请求读取和字段归一化已拆入 `TicketExternalSyncRequestService`，外部同步入库 payload、同步 meta、外部创建时间、来源快照和自动拉日志日期解析已拆入 `TicketSyncPayloadService`，延后后处理投递与执行已拆入 `TicketSyncPostProcessService`，字段识别和同步自动化执行已拆入 `TicketSyncAutomationService`；后续继续拆分应在 `service/sync` 内按职责下沉，不恢复旧顶层路径。
- `TicketSyncService` 中已删除配置默认值、外部字段模型、统计枚举、Celery 分发模式、消费者交付、群推送锁和 AI 任务状态等已迁移常量副本；当前仅保留入库主编排实际使用的 `PUBLISH_STATUS_PROCESSING_AI`。
- 2026-07-04 起，项目实现规则已固化到根目录 `AGENTS.md` 和 `web/public/docs/2026-07-04-project-implementation-boundary-rules.md`：新增功能必须先按 controller/service/dao/util/scheduler 作用域拆分，不得继续堆大文件或新增只转发的兼容 shim；拆分后子服务对外方法必须使用公开命名，不允许以 `_` 开头。
- 工单控制器拆分后必须保持备份分支接口兼容；当前路由包含 `PUT /ticket/{ticket_id:int}/rca`，前端保存 RCA 依赖该接口。
- 工单所属维度复用 HRM 测试管理中的项目/模块，前端通过工单域选项接口拉取有效项目与模块。
- 工单新增/编辑时项目和模块联动，模块必须属于当前项目；工单号作为外部系统唯一编号手动录入，不再自动生成。
- 工单责任人拆分为三类：`current_assignee` 表示当前处理人，`first_line_assignee` 表示一线接单人员，`internal_owner` 表示内部模块/工单负责人；其中当前处理人继续承接指派、流转和时间线语义，另外两类用于真实业务分工展示和后续路由扩展。
- 工单列表页同步提供上述三类责任人的筛选和展示列，查询层按 `id` 与名称双通道过滤，便于在运维和业务排查时快速定位工单归属。
- AI 分析按“项目 + version_id”匹配仓库映射；版本文本只存在于外部输入和 AI 结果展示中，不作为持久化关联字段。
- 工单 AI 仓库映射中的本地仓库路径和工作区根目录已下沉为 Agent 本地配置优先；服务端仍保留兼容字段用于历史审计和兜底。
- 工单同步新增独立外部入口与内网拉取链路：`POST /ticket/sync/external` 负责入站创建/更新工单，`GET /ticket/sync/pending` 负责按 `consumer` 拉取未交付 revision，`POST /ticket/sync/ack` 用于可选回执处理结果。
- 公网外部推单更新已有工单时，若新 `ticketModle` 有文本但未命中有效 HRM 模块 ID，会清空旧 `module_id` 并用新模块文本覆盖 `module_name`，避免外部模块变化后仍展示旧模块；远端拉取入库也会兼容 `moduleName/module_name` 与外部字段 `ticketModle/ticketModel/ticket_model`。
- 同步状态统一写入 `ticket.extra_data.external_sync`，不再依赖单一“是否已同步”布尔值，而是按 `revision + consumers.{consumer}.delivered_revision` 判断某个消费方是否已经拿到当前版本。
- `/ticket/sync/pending` 只会返回真正带同步元数据的工单，避免把普通人工创建的工单误返回给内网同步系统。
- 外部同步后的自动化链路会统一解析项目、模块、商家、门店、POS/SCO、版本号；其中外部 `sourceStoreCode` 仅保留原始门店编码，若该值是 `sap_org_no` 等业务编码，字段识别会先按商家门店配置转换为日志接口使用的 `org_no`，自动日志运行参数优先使用映射后的 `storeId`，不会把原始编码直接提交给日志接口。若同一商家、同一外部编码匹配到多个不同 `org_no`，自动化会保留全部候选并跳过日志提交，不按修改时间静默选择。识别结果与自动化步骤状态都回写到 `extra_data.external_sync.sync_state.automation`。项目/模块识别顺序与备份分支 `master_params_ticket_back` 保持一致：先按 `ticketVender/ticketModle` 命中 `projectMappings/moduleMappings`，未命中再按 `projectCode/moduleCode` 业务码兜底，不按标题/描述全文匹配项目映射。
- 外部同步延后后处理会继承入库请求 tid：Celery 可用时随 `module_ticket.sync_deferred_post_process` 投递，Celery 不可用回退 FastAPI 本地后台任务时通过 `trace_context` 设置，保证入库、自动化、AI 和群推送日志可按同一个 tid 串联；定时任务主动拉取等非 HTTP 入口由 Celery Worker 生成 `job-xxxxxxxx`。2026-10-16 起四种入库场景（external_sync/bitable_pull/remote_pull/manual_create）统一为"主链路纯数据交付 + 延后后处理"：`sync_external_ticket` 移除 `defer_post_process` 参数与内联 AI/自动化尾部，只保留字段映射、范围判定、规则分类、upsert、版本校验、评论入库和同步元数据；remote_pull 入库成功后由 `TicketRemoteSyncService` 投递延后后处理，ack 回执只代表数据已交付。
- 外部同步识别项目失败时会保留 `ticketVender/projectName/merchantName` 原始文本到 `merchant_name`，模块识别失败时保留 `ticketModle/moduleName` 原始文本到 `module_name`，避免本地 HRM 未配置映射时入库数据丢失。
- 识别和自动化配置统一由系统参数 `ticket.sync.automation` 驱动，优先通过映射规则、正则和默认参数适配不同工单系统，避免把定制话术写死在服务代码里。
- 2026-07-27 起，`TicketSyncAiConfigService` 统一解析 `translateConfig`、`titleSummaryConfig`、`aiClassification`、`aiSyncExtract` 和 `knowledgeConfig`。旧 `ticket.ai.translate.*`、`ticket.ai.title.summary.*`、`ticket.ai.category.classify.*`、`ticket.ai.log_extract.*`、`ticket.ai.knowledge.*` 即使仍存在数据库中也已失效，代码不读取、不写入且不做数据迁移或兼容回退。
- 多维表格主动拉取的自动化优先级为“定时任务显式 `automation` > `ticket.sync.automation` 场景配置”；任务参数未提供 `automation` 时保持 `None`，不能用模型默认值遮蔽全局场景配置。全局 `bitablePull.automation` 保存时会被移除。
- 外部推送多维表格邮箱补齐由 `TicketExternalBitableEmailService` 承接，并由 `ticket.sync.automation.externalSyncBitable.enabled` 控制；成功补齐后会在 `extra_data.external_sync.bitableEmailSync` 记录 `status=success`、`recordId`、`emailKeys` 和 `syncedAt`，同一工单再次推送同一个 `recordId` 时会跳过重复查询。
- 飞书多维表格公共配置已下沉到 `ticket.sync.automation.bitableCommon`；工单汇总统计、按人催办、外部推送邮箱补全和主动拉取默认继承该配置，局部配置非空时覆盖公共配置。
- 外部字段枚举已抽成 `ticket.sync.automation.externalFieldModel`；同步配置页的必填字段下拉与主动拉取字段映射目标字段统一读取该模型。
- `externalFieldModel` 现在同时承担“字段全集”和“必填标记”职责；页面不再建议单独维护另一份必填字段配置，服务端仅保留 `externalSyncRequiredFields` 作为历史兼容输出。
- 新增主动拉取配置 `ticket.sync.automation.bitablePull` 与定时任务 `module_task.scheduler_maintenance.pull_feishu_bitable_ticket_sync`：任务按条件搜索飞书多维表格记录，由 `TicketBitablePullService` 经字段映射转换后复用外部同步入库链路；默认时间窗口会下推到飞书 `records/search` filter，按更新时间字段或创建时间字段大于等于当前时间前 1 小时查询，`createdAfter` 仅用于覆盖窗口下限。
- 主动拉取的 `filterFormula` 支持飞书嵌套 filter JSON：顶层存在 `children` 时，服务会递归补齐内部时间字段空值，并把默认时间窗口作为新的最外层 child 追加；顶层不是嵌套模式时只补齐已有时间字段，不额外追加默认时间范围。飞书 `records/search` 分页参数 `page_size/page_token` 必须放在 URL 查询参数，服务会记录每页实际条数，并在返回重复 `page_token` 时停止继续拉取，避免同一页无限循环。
- 主动拉取记录会把 `recordId/snapshotHash/fieldMappings/sourceSystem/pulledAt` 落到 `ticket.extra_data.bitable_pull`；同一记录内容未变化时直接跳过，避免定时任务反复递增同步 revision。2026-10-09 起，外部同步入库对"查重-插入"竞态具备 upsert 幂等兜底：插入撞 `ticket_no` 唯一键（并发批次同时同步同一记录）时捕获 `IntegrityError`，回滚后回查已存在工单转 update 路径重放，不再向拉取汇总抛失败；多层防线为任务锁续租（见任务调度域）→ 锁过期兜底 upsert → 拉取侧 `should_skip_bitable_pull_record` 快照去重。
- 飞书多维表格搜索结果中的 `record_id` 不能直接拼成可访问详情链接；当前环境下 `records/search` 实际可能不返回 `record_url/shared_url`，因此服务会继续按缺失记录的 `record_id` 调用 `records/batch_get(with_shared_url=true)` 批量补齐 `shared_url`，再写入 `ticket_url/source.recordUrl/detailUrl`；若补查后仍为空，则保持空字符串，不再伪造 `...?record=record_id` 假链接。
- 主动拉取映射中的“多维字段”支持按当前配置读取飞书字段元数据作为下拉选项；字段元数据读取失败时才回退到不带过滤条件的样例记录推断字段，同时保留手动输入。
- 主动拉取定时任务场景使用完整系统用户上下文执行入库和延后后处理，Celery payload 包含 `permissions/roles/userId/userName`；延后后处理入口会兼容历史只包含 `user` 且字段为 snake_case 的任务载荷，避免 `CurrentUserModel` 校验失败。
- 主动拉取字段映射目标字段兼容 `moduleName/module_name/ticketModel/ticket_model`，统一归一为 `ticketModle` 后再执行必填校验；但如果来源多维字段本身为空，仍会按缺失必填字段跳过该记录。
- 主动拉取新增 `forceSync` 运行参数和页面开关；开启后只绕过本地快照去重，是否拉到历史远端数据仍取决于 `createdAfter/filterFormula/viewId`。任务参数兼容 `forceSync` 和 `force_sync`。
- 主动拉取会把映射后的 `ticketVender/ticketModle/internalOwner` 写入 `extra_data.external_field_mapping`，并同步到 `projectName/moduleName/internalOwnerName`，避免 Pydantic 模型丢弃外部字段后导致项目、模块、内部负责人为空。
- 外部推送 `/ticket/sync/external` 的 JSON/表单读取、必填校验、人员字段拆分、`extra_data.external_field_mapping` 和 `raw_payload` 构造由 `TicketExternalSyncRequestService` 承接；控制器只做协议、鉴权、配置读取、模型校验和响应转换。
- 主动拉取不经过外部推送 controller 的入参归一化，因此 `_build_bitable_pull_sync_object` 内会补齐主动拉取专用兼容：当前处理人字段兼容 `ticketAssigneeName/assigneeName` 等别名，并同步写入顶层模型和 `extra_data.external_field_mapping`；优先级补齐已下沉到 `ticket_priority_util.complete_ticket_priority_pair`，由外部推送、主动拉取、远端拉取和入库 payload 构造共用。
- 2026-07-21 起，外部推送、主动拉取和远端拉取统一执行优先级成对补齐：`Level 0/Level A/Level B/Level C/Level D` 对应 `P0/P1/P2/P3/P4`；只有外部优先级时补内部优先级，只有内部优先级时补外部优先级，双方都有值时不互相覆盖。群消息模板变量中当前处理人为空时，`${assignee_name}`、`${currentAssigneeName}` 和 `${assignee_at}` 会回退到内部负责人。
- 2026-10-08 起，群推送与按人催办支持圈人规则：`ticket_group_mention_rule_service.TicketGroupMentionRuleService` 统一承载规则归一化、条件求值（复用 `evaluate_ticket_condition` 与 `_ticket_to_condition_fields`）、目标解析（fixed 邮箱/姓名、field 工单字段→系统用户→邮箱）与兜底管线。群推送在 `groupPush.mentionRules` 配置规则（含 `mentionRuleHitStrategy` first/all），同步与异步发送主流程经 `_resolve_group_mention_by_rules_or_legacy(_async)` 注入：规则命中且解析出人则按规则 @（role 标记 `rule:规则名`），否则回退四角色 `_resolve_group_mention_open_ids(_async)`；催办在 `personReminder` 下新增 `circleMode`（person/rule）、`receiverRules`、`receivers`（固定收件人直发，优先级最高），催办定时任务 kwargs 支持三键覆盖，rule 模式复用本地超时平铺收集器 `_collect_person_overdue_flat_rows_from_local(_async)`，第一期仅限 local 数据源。预览接口 `POST /ticket/sync/notify/mention-rule/preview`（scene=group_push/person_reminder）不发送。规则服务与配置服务存在相互依赖，`_ticket_to_condition_fields` 与规则服务在配置 normalize 处均为方法内延迟导入以打破循环。
- 2026-10-09 起，圈人规则条件语法错误改为**保存拦截**而非静默丢弃：`normalize_rules` 新增 `strict` 参数，配置保存链路（`normalize_sync_config` 中 groupPush.mentionRules 与 personReminder.receiverRules 两处）传 `strict=True`，条件语法错误抛 `ValueError`（信息含"第 N 条规则（名称）+ 语法错误位置与建议"），整次保存失败且库不被污染；任务级覆盖 `_normalize_person_override` 保持非 strict（运行期容错）。条件求值器新增 `validate_ticket_condition_syntax()`（只 Lexer+Parser 校验语法，不求值字段）。前端 `web/src/views/ticket/syncAutomation/utils/conditionSyntax.js` 保存前预校验（单等号/未闭合字符串/括号不匹配/空调用），`useSyncConfig.handleSave` 汇总错误经 `$modal.alertWarningHtml`（`plugins/modal.js` 新增）弹窗阻断，表单数据保留。
- 2026-10-09 起，修复群推送 @ 全空根因（异步化引入的 await 缺括号 P0 bug）：`TicketSyncNotifyService` 6 处 `await cls._request_feishu_json_async(...).get("data")` 会在协程对象上取 `.get` 必抛 `AttributeError` 且被 `try/except` 吞掉返回 None（位于 `iter_bitable_records_async`、`query_bitable_fields_async`、`_batch_get_bitable_record_shared_urls_async`、`query_feishu_user_by_email_async` 两处、`query_feishu_user_by_open_id_async`），导致异步链路邮箱→open_id 全部失败、手动群消息 @ 变量渲染为空，异步版多维表格拉取/汇总统计/分享链接补查同时受损；定时催办走同步版方法不受影响。全部改为 `(await ...(...)).get("data")`。同批修复圈人规则两处缺陷：① 群推送 `_resolve_group_mention_by_rules_or_legacy(_async)` 此前从不传 `status_name`，条件引用 `status_name` 的规则永不命中，现按"推送条件"同口径实时查工作流状态传入；② 规则回退判定从 `open_ids or mention_targets` 收紧为 `open_ids`——规则命中但 open_id 全解析失败时回退四角色，不再静默发出无 @ 消息。dev 库 groupPush.mentionRules"熊杰"规则邮箱笔误 `.cmom`→`.com` 已修正（配置数据）。
- 2026-10-09 起，群推送圈人变量口径改为**双源分离**：发送主方法（同步+异步）先解析四角色（`_resolve_group_mention_open_ids(_async)`），再解析规则（`_resolve_group_mention_by_rules_or_legacy(_async)` 新增 `legacy_open_ids/legacy_targets` 入参复用预解析结果、返回值追加 `rule_hit` 标记），`_build_group_mention_template_variables` 新增 `legacy_targets` 参数——`${mention_at}`/`${mention_names}`/`${mention_rule_name}` 取规则结果（未命中回退时=四角色），`${report_at}`/`${first_line_at}`/`${assignee_at}`/`${internal_owner_at}` 等单角色变量始终取四角色结果（保持圈人逻辑引入前的独立解析行为），规则命中不再清空这些行。配套给 `query_feishu_user_by_email(_async)` 加类级短 TTL 缓存 `_email_feishu_user_cache`（300 秒，同步/异步共用），一次发送内规则与四角色解析同批邮箱不重复外呼。
- 2026-10-09 起，圈人规则目标的人名解析接入表格人员对象兜底：`TicketGroupMentionRuleService._resolve_name_email_from_ticket_payload` 从工单 `extra_data.raw_payload.fields` 按姓名搜索 `{"name","email"}` 人员对象提取邮箱，同步/异步 `_resolve_targets(_async)` 的 field/fixed 姓名分支统一改为三级兜底（表格 raw_payload → sys_user → 放弃，raw_payload 优先）；表格来源工单的规则目标不依赖 sys_user 是否有账号，与四角色链路 `_resolve_ticket_person_email(_async)` 的第三层兜底对齐。
- 2026-10-23 起，新增群成员本地缓存与手动发消息 @ 人链路：`ticket_feishu_group_member_service.TicketFeishuGroupMemberService` 承接三类职责——同步（`sync_group_members_async`：按配置 `groupMemberSync.chatIds` 手动指定多个群，`im/v1/chats/{id}/members` 拉姓名+open_id 后逐个 `contact/v3/users/{open_id}` 补邮箱（列表接口不返回邮箱），`utils/name_pinyin_util.build_name_pinyin_fields` 算拼音全拼/首字母，按邮箱批量匹配 sys_user 得 `sys_user_id` 软关联，按群删旧插新全量覆盖；单群失败隔离，`groupMemberSync.enabled` 只拦定时触发）、查询（`search_members_async`：姓名包含/邮箱包含/拼音全拼前缀/拼音首字母前缀四口径 LIKE，供 @ 下拉）、发消息（`send_group_message_async`：正文 `@显示名` 占位按 mentions 顺序替换 `<at user_id="ou_xxx">显示名</at>`，未出现的 mention 追加到末尾，复用 `TicketSyncNotifyService._send_feishu_text_messages_with_details_async` 发 text）。四个接口挂在 `ticket_sync_controller`（search/status 为 config:list，refresh/send-message 为 config:edit）；定时任务 `module_task.scheduler_maintenance.sync_feishu_group_members`（chatIds 参数可临时覆盖配置）。**设计边界**：邮箱匹配不上 sys_user 只保留飞书身份不自动建账号（实测匹配率 12/58，建账号会污染登录/权限/统计体系）；`/search/v1/user` 姓名搜索接口未开权限（99991663 误导性报错），方案不依赖；新表 `ticket_feishu_group_member` 唯一键 (chat_id, open_id)，迁移 SQL `20261023_ticket_feishu_group_member.sql`。
- 主动拉取必填校验直接读取 `externalFieldModel.fields[].required`，不再优先使用历史兼容字段 `externalSyncRequiredFields`；缺少必填字段的记录只计入失败汇总和 `missing_required_fields` 日志，不调用入库，也不会触发延后后处理或自动群消息。
- 主动拉取会识别飞书长文本富文本片段数组，按片段顺序拼接并保留 `\n` 为真实换行；空文本片段不会被 JSON 化，避免描述内容挤在一起，也保证 `stepReason` 仍可按日期行拆分同步评论。
- 飞书话题评论入站同步会使用 `sender.open_id` 查询飞书通讯录用户详情，工单评论 `user_name` 和多维表格排查过程 `{user}` 都写入解析后的用户名；飞书凭证缺失或查询失败时才回退事件自带名称或 ID。
- 飞书话题正文中的 `@_user_1` 会根据 `message.mentions` 映射为 `@用户名` 保存到工单评论，评论附件保存 `mentions/content_segments`；多维表格 Text 字段富文本片段中的 `mention_user_id` 同样会归一为 `@用户名` 并保留片段，后续写回飞书群或多维表格时恢复真实 @ 人员样式。
- 主动拉取传入 `automation.autoTranslate` 时，外部同步主链路和延后后处理都会优先使用该场景开关；只有未传 automation 时才回退全局 `autoTranslateOnSync`。
- 远端拉取由 `TicketRemoteSyncService` 和 `ticket.sync.automation.remoteSync.enabled` 控制，拉取入库不会再次查询公网多维表格；它只使用远端 payload 已携带的邮箱/姓名，并按内网本地 `assigneeMappings` 或邮箱用户匹配解析人员。该服务公开方法不使用 `_` 前缀，对外提供 `build_upsert_model`、`should_apply_remote_sync_item`、`build_request_headers` 和 `sync_remote_pending_tickets`。
- 工单项目/模块选项直接复用 HRM 公共项目管理，不单独维护工单项目库；后端按 HRM 的正常状态值 `QtrDataStatusEnum.normal = 2` 过滤有效项。
- HRM 模块的 `module_code` 约束已调整为“同一项目下唯一”，不同项目允许复用同一业务 code，便于按业务域横向统计问题分布。
- 若后续需要把“工单项目”和“测试项目”显式区分，优先增加结构化 `project_type`，不建议只靠自由标签做长期筛选。
- 历史字段 `merchant_name` 仍保留，用于兼容旧数据和前端旧字段 `merchantName`，实际语义已经切换为项目名称。
- 日志拉取不再在工单详情页维护地址、Cookie 和归档参数，统一通过系统参数 `ticket.logPull.external`、`ticket.logPull.storage` 管理。
- `ticket.logPull.external` 现同时承载日志页面商家/门店联动选项：新增 `vendors` 列表，商家项包含 `vendorId/vendorCode/vendorName`，门店项包含 `storeId/storeCode/storeName`；服务端通过 ticket 域只读接口向前端下发脱敏后的选项数据，不直接暴露 Cookie 等敏感配置。
- `ticket.logPull.external` 的大体量门店基础数据已拆分到 `ticket_log_pull_store_config` 独立表，支持模板导入、增量覆盖、整表覆盖和 `org_no/sap_org_no` 搜索；同时新增 `ticket_log_pull_project_vendor_map` 保存项目 ID 到 `vender_no` 的映射，日志拉取弹窗会优先按项目自动回填商家编号。
- 门店配置增量导入的判重逻辑已经改为 `vender_no + org_no + sap_org_no` 三字段联合唯一键精确匹配，只有三者同时一致才会覆盖，不再按任意单字段命中就覆盖；导入时也会先批量加载已有配置并在内存中 upsert，减少大文件导入的查库压力。
- 日志拉取页面和工单日志拉取记录页的商家/门店联动选项已改为直接聚合 `ticket_log_pull_store_config` 表，不再依赖系统参数里的商家门店配置；接口仍返回 `vendorId/vendorCode/vendorName` 与 `storeId/storeCode/sapOrgNo/storeName` 的联动结构，其中 `storeId` 实际回填为 `org_no` 字符串，前端下拉可按 `org_no`、`sap_org_no` 和门店名称搜索。
- 工单详情的轻量概览响应显式保留 `extraData`，供日志拉取弹窗读取 `external_sync.source`、`log_pull_hints`、`ticket_automation.log_pull_config` 和历史 `external_field_mapping.ticketStore`；门店值命中配置时归一化为 `org_no` 提交，选项展示名称、`org_no` 与 `sap_org_no`，未命中则保留原始值供人工修正。
- 日志拉取查看入口改为弹窗模式，默认返回入库内容；切换为原始文档后可显示当前截取范围并按时间范围实时重截。
- 日志拉取提交入口改为弹窗，标签页默认只保留记录列表，减少页面占用；后台会先查外部列表，命中可下载结果时只比较 `modifyTime/path`，且双方参数个数必须一致，满足时会跳过重新提交申请。
- 日志拉取链路补充步骤级日志，提交、轮询、下载、解析、导入以及跳过原因都会写入系统日志和工单事件，方便定位工单号执行到哪一步。
- 日志拉取记录已拆出独立管理菜单页，支持跨工单分页查看；新增日志拉取时可以关联工单，也可以不关联工单独立创建，未关联时不允许启用自动 AI。
- 日志拉取管理页和新增弹窗中的商家/门店字段已改为联动下拉：必须先选商家才能选门店，门店候选只保留当前商家下的门店；日志拉取请求仍提交 `vendorId/storeId`，不改变后端记录结构和外部接口入参。
- 日志拉取记录的 `command_content` 保存前端原始入参，实际提交给三方平台时再按既有过滤逻辑生成请求参数；重试同样基于原始入参重新过滤，避免丢失可恢复字段。
- 日志拉取管理页的列表现在会回显 `modifyTime` 作为拉取日期，便于直接区分相同工单下的不同拉取批次。
- 日志拉取成功后会优先从日志正文直接提取版本号，命中后创建或关联版本中心记录并写入工单发生版本 ID；未提取到则发送通知并终止后续自动 AI。
- 手动发起 AI 分析可选择版本中心 ID；未选择时后端使用工单发生版本 ID，再尝试从指定日志记录或最近成功日志记录中提取版本并关联后提交分析。
- 工单自动化通知统一复用已有推送配置，页面侧可选择具体推送项和成功/失败通知开关；自动 AI 成功和失败都会发送消息，便于业务闭环确认。
- 2026-08-25 起，同步自动化结果通知支持模板变量；配置在自动化启动时冻结，后续变更不会影响已创建的日志拉取或 AI 分析任务。模板变量包含 `${ticket_no}`、`${ticket_title}`、`${merchant_name}`、`${store_name}`、`${stage_label}`、`${status_label}`、`${reason}`、`${detail}` 和 `${ticket_url}`。
- 自动 AI 提交在创建任务前被拒绝时，服务返回的 `result.message` 会同时写入 `auto-ai:failed` 工单事件和通知原因；失败事件在日志拉取线程会话中单独提交，确保时间线可追溯。
- 生产 `start.sh` 通过 Supervisor 分离 FastAPI 与 Celery Worker 进程；Agent WebSocket 的进程内连接表不会被 Celery Worker 读取，跨进程 Agent 派发仍需 Redis 消息网关或受保护的 FastAPI 内部中转接口。
- 参数配置说明改为通用提示按钮组件 `PromptButton`，后续可在其他页面复用。
- 日志拉取时间范围支持可空：有时间范围时按“开始/结束时间”或“时间点+前后分钟范围”提取入库；未填时间范围时只下载整包压缩文件，不落日志正文，供 AI 分析时由 Agent 基于 `commandResultUrl` 在本地工作区下载并解压整包。
- AI 整包日志分析支持三种模式：`digest` 允许优先读取受控大小的 `logs_ai_digest.txt`，证据不足时定点读取原始日志；`full_directory` 不生成摘要，要求直接检索 `source_logs/`；`hybrid` 会生成摘要但摘要只作为定位索引，Agent 必须查看 `source_logs_manifest.json` 或文件清单，并至少对 `source_logs/` 执行一次 `rg` 关键词检索，最终证据尽量引用原始日志文件路径和行号。
- 日志拉取管理页新增拉取日期展示，并提供日志下载和记录删除能力；删除会同步清理本地或 FTP 归档文件，未关联工单的独立记录也能直接下载。
- 日志拉取下载接口支持 `source=auto/service/original`：管理页“下载日志”使用 `auto`，优先本服务归档文件，本服务文件不存在或未下载时回退外部原始地址；工单详情页“归档地址”使用 `service` 只下载本服务归档，“原始压缩包”使用 `original` 只下载外部原始地址。工单详情页日志拉取列表展示商家、门店、POSID，便于同一工单下区分不同 POS 的拉取记录。
- 为避免大文件下载卡住 FastAPI 事件循环，工单详情页“原始压缩包”改为浏览器直接打开 `commandResultUrl`，不再由后端代理下载外部压缩包；HTTP 形式的归档地址也直接浏览器打开，本地/FTP 归档仍走后端鉴权下载。
- 工单详情页“原始压缩包”和日志拉取管理页“下载日志”均提供“复制链接”入口：原始压缩包复制外部 `commandResultUrl`，管理页按当前下载策略复制 HTTP 归档地址、原始地址或需登录态的系统下载接口地址。
- 2026-07-04 起，工单详情页和日志拉取管理页的日志拉取列表统一展示“拉取参数”，日志类型显示 `modifyTime`，数据库类型显示 `path`；归档地址和原始压缩包列改为链接文本，左键打开或下载，右键直接复制链接，不再依赖“下载/复制”双按钮组合。
- 工单日志查看器的搜索结果列表和上下文窗口支持独立全屏、还原和最小化；搜索结果上限由前端配置，默认 500、最大 5000，搜索默认只返回命中列表，点击命中后再按需读取上下文。
- 日志上下文翻页由后端按当前窗口大小返回非重叠 `prevFile/prevLine` 与 `nextFile/nextLine` 指针，前端不再自行使用边界行推算上一段/下一段，避免重复展示上一段数据。
- 日志查看中文编码兼容优先覆盖 UTF-8、UTF-8 BOM、GB18030、GBK 和 Big5；非 ASCII 关键字搜索走 Python 编码兼容路径，ASCII 关键字仍优先使用 `rg` 提升速度。
- 工单外部推送、内网 pending 拉取、ack、日志内容读取、日志列表、日志拉取提交、重新拉取、重新下载、重新截取和删除等 `async def` 接口内的同步服务调用已显式使用 `run_in_threadpool`；这样保留异步请求体/后台任务编排能力，同时避免同步数据库、`requests`、文件和 FTP 操作直接阻塞事件循环。
- 工单同步配置页的 `GET /ticket/sync/auto-category/stats` 只统计未归类数量，不执行自动归类；批量处理必须调用 `POST /ticket/sync/auto-category/reclassify`。这两个手动管理入口由 `TicketBatchReclassificationService` 承接，不再进入 `TicketSyncService`；自动归类链路已经补充入口、筛选、逐条处理、跳过原因、AI 配置、模型执行和字段回填日志，便于从服务日志判断为什么未执行。
- 自动化关注范围由 `TicketAutomationScopeService` 统一判定，支持模块 ID、模块 Code 和模块名称关键字；启用但未配置任何条件时不限制范围。统计查询会同时使用已解析模块 ID与原始模块名称关键字，兼容历史工单 `module_id` 为空的情况；范围判定审计写入 `ticket.extra_data.automation_scope`。
- 专题工单会话状态统计任务 `module_task.scheduler_maintenance.ticket_topic_stats_report` 按根消息中的“主题”文本归类促销、券、会员和印花；`主题:` 与 `主题：` 都可识别，英文专题关键词按词边界匹配，详情、回复和飞书富文本元数据不再参与专题分类，避免非券类工单被隐藏字段、人员 ID 或单词内部片段误判。
- 该任务支持通过定时任务参数补充分类和状态关键词：`couponKeywords/stampKeywords/memberKeywords/promoKeywords/closedKeywords/conclusionKeywords`，传入后会与代码内置默认关键词合并，不传则继续使用默认关键词口径。
- 工单详情页 AI分析 Tab 承载 AI 分析相关消息和用户追问：用户追问固定以 `role=user/message_type=question/run_ai=true` 提交，页面不再暴露角色、类型和发起AI开关；版本、Agent、Provider、模型和分析上下文 JSON 仍可在紧凑配置区查看和编辑。普通人工沟通统一进入评论 Tab，评论保留独立接口、内部评论、时间线和外部同步语义，不触发 AI 分析；列表详情弹窗与独立详情页均使用统一的 AI分析和评论展示组件，任务历史在具备父级任务弹窗的详情入口打开。
- 工单详情弹窗顶部基础信息表格不再直接承载“描述”，描述改为表格下方独立整行并自动展示全部内容；顶部表格灰色标签列禁止换行，避免长描述或标签换行撑高基础信息行。
- 工单描述翻译使用 `ticket.sync.automation.translateConfig` 的总开关、场景开关、Provider 和提示词：2026-10-03 起口径收敛——`description` 只存原始内容，译文独立存 `extra_data.ai_translation`，查重唯一依据是 `extra_data.ai_translation_source_hash`；不再拼接"原文+【AI翻译】+译文"进 description（旧拼接会被同步回写覆盖且污染向量哈希），`extra_data.origin_description` 已停写并完成存量清理。双语索引文本由相似工单向量化链路按 extra_data 自建。详情页用 `originalDescription`/`aiTranslation` 两字段分别展示原文与译文；手动翻译入口会在缺少翻译总开关、Provider 或提示词时直接提示，不写入空译文。
- 自动群推送条件中的 `status` 是工作流状态编码，`status_name` 是按编码查询到的工作流状态显示名。中文状态表达式必须使用 `status_name`；状态配置不存在时该字段为空字符串。
- 工单详情页描述与翻译支持独立展开/收起，默认展开，收起时保留一行内容预览；评论已从历史页二级 tab 提升为详情页一级 tab，并通过 `GET /ticket/{ticket_id}/comments` 在点击评论时按需加载。
- 前端时间线接口调用 `TicketDao.get_timeline(..., include_comments=False)`，不再为历史页捎带评论；DAO 默认仍保留评论，供 AI 分析和知识提炼内部上下文复用。
- 工单详情页新增“刷新AI数据”按钮，方便在 AI 任务完成后手动刷新当前详情与任务历史，不再依赖退出重进页面。
- 工单详情页的相似工单现在提供两个跳转入口：“系统详情”打开隐藏路由 `#/ticket/detail/:ticketId`，进入后复用现有全屏详情弹窗独立展示指定工单；“飞书详情”在相似工单携带外部详情链接时打开原飞书/外部记录 URL。
- 工单新增/编辑接口保持同步返回业务结果，但保存服务调用已放入 `run_in_threadpool`，并在线程内使用独立数据库会话执行轻量 AI 翻译、自动分类、日志拉取任务创建等同步逻辑，避免保存慢时占用 FastAPI 事件循环。
- 工单新增/编辑弹窗保存期间会锁定“确定”和“取消”按钮，接口响应前不能重复点击提交。
- 日志拉取配置与通知配置已抽成复用组件，分别用于新增工单、工单详情页拉取任务弹窗和日志拉取管理页，确保推送项选择、成功/失败通知开关和表单字段表现一致。
- 日志包解析阶段只读取文件名包含 `_pos.log` 的条目，其他文件不进入时间戳切片流程。
- 日志内容按时间范围完整入库并原样保存，不再附加文件名前缀；若超过 `maxContentChars`，任务直接失败并提示缩小时间范围。
- 日志内容传输采用压缩串，前端通过 `decompressText` 解压后展示，减少大日志查看时的传输成本。
- 2026-07-15 起，日志查看准备、关键字搜索和异常提取会读取 `ticket.logPull.storage` 中的资源保护阈值：`maxExtractSeconds/maxExtractFileCount/maxExtractTotalBytes/maxSearchSeconds/maxSearchFileCount/maxPythonSearchBytes`。这些阈值只作为后端保护，不在搜索页面额外展示文件数量；超过阈值时提示缩小日志包、指定文件范围或调整参数配置。
- 日志搜索不再一次性对整个目录执行 `rg` 并收集全部输出，而是按文件执行、按剩余命中上限截断，并由 `maxSearchSeconds` 控制总耗时；非 ASCII 关键字或无 `rg` 环境下的 Python 降级搜索会受 `maxPythonSearchBytes` 限制。
- 日志搜索接口支持 `keywords/searchMode` 多关键字契约，`searchMode=any` 表示同一行任一关键字命中，`searchMode=all` 表示同一行必须包含全部关键字；响应命中项返回 `matchedKeywords`，旧 `keyword` 入参仍兼容。
- 工单日志查看器前端支持多关键字输入、多字符串高亮和搜索/上下文面板剩余空间自适应；2026-07-15 起搜索关键字和高亮词均使用文本框输入，多个文本用英文逗号或换行分隔，高亮词输入和上下文行数配置位于日志详情区顶部。
- 2026-07-21 起，日志搜索详情选区高亮在拆分后的 `TicketDetailLogPullTab.vue` 中恢复 CSS Highlight API 主路径；选中文本会作为临时高亮候选词且保留原生选区复制能力，取消选区时仅移除本次选区临时词。
- 日志详情顶部的高亮摘要过长时单行省略，不再换行挤压清除高亮、上一段、下一段等操作；工单详情和日志拉取记录页的日志拉取表格常显横向滚动条，并移除固定操作列，减少横向拖动时的布局干扰。
- 日志内容查看默认不换行，可通过开关切换换行显示。
- 新增工单时可勾选自动拉日志和日志后自动 AI 分析，日志拉取配置与 Agent 编码会跟随工单/日志记录一起保存。
- 工单详情页的顶层入口已收敛为 `概览`、`日志拉取`、`协同/AI`、`历史` 四块；概览区的“最新AI结论”优先展示最新快照，日志拉取前置到 AI 分析前面，详情页从右侧抽屉改为全屏弹窗，任务历史和任务原文改为弹窗查看，仓库映射不再占用详情页主视图。
- AI 分析成功后只更新 `ai_analysis`、RCA 和快照，不自动覆盖工单主根因/解决方案；主结论建议由人工确认后再写回，避免多轮追问把中间结论误当最终结论。
- AI 分析提示词采用三层默认说明组装：项目默认提示词、按 `module_code` 跨项目复用的模块通用说明、当前项目模块说明；随后追加用户选择的通用模板和本次临时说明。模块通用说明维护在 HRM 的独立入口中，项目模块仍保留自身专属描述；系统固定约束和输出 schema 始终由服务端追加，不会被用户说明覆盖。
- 概览区只保留工单主信息和最新 AI 结论，不再重复展示一个独立的“工单概览”卡片；协同区默认沿用工单版本号，不允许单独改版本，避免和 AI 分析入口职责混淆。
- 工单详情页的时间线、日志拉取、RCA 和 AI 分析改为按需加载，避免打开详情页时一次性拉取过多数据。
- 工单事件的 `event_data` 写入前会做 JSON 安全转换，避免 `datetime` 等对象直接写入 JSON 列时报错。
- 日志拉取列表和详情页支持 `重新拉取`、`重新下载`、`重新截取` 三类记录级动作：重拉基于原始参数新建任务，重下恢复原始压缩包到原位置，重截按当前查看时间范围更新当前记录的入库内容。
- 重新拉取优先恢复原始时间模式参数；历史记录若缺少点位参数，允许回退到已保存的开始/结束范围继续提交；若历史记录未配置日志截取范围，不会显式传空范围字段，避免被模型误判为时间范围填写不完整。
- 重新拉取参数恢复兼容 `command_content` 为字典或 JSON 字符串，以及驼峰/下划线字段名差异；但仍要求至少能恢复 `modifyTime` 或 `path`，否则不提交不完整外部命令。
- 服务重启时日志拉取任务按状态分别处理：下载/解析中断（线程丢失）的记录清理为失败；已提交申请等待轮询（submitting/polling）和待执行（created）的记录保留，由后台周期任务接管继续探测，不再全部清成失败。AI 分析任务仍不会自动恢复。
- 日志拉取轮询已改为后台任务查询：提交申请与轮询探测解耦，`_poll_external_result` 阻塞轮询（原最长占线程 1800s）已删除。创建记录后线程池只做瞬时提交申请，提交成功写入 `poll_deadline_at`（= now + pollTimeoutSec）；轮询探测由 Celery 周期任务 `module_task.scheduler_maintenance.scan_log_pull_records` 驱动（与项目其他定时任务一致，需在「系统监控-定时任务」手动配置，建议 interval 30 秒，不在启动时自动注册）：created 兜底提交、submitting/polling 单次探测（命中可下载投递下载解析、外部失败标记失败）、超过 `poll_deadline_at` 标记「轮询外部平台超时」失败。任务提交与轮询探测不再受线程池并发数限制，仅下载/解析阶段复用线程池。
- 日志拉取停止采用协作式取消：`POST /ticket/log-pulls/{record_id}/stop` 将进行中记录置为 `CANCELLED`（保留已有进度）；周期任务跳过 CANCELLED 记录，下载/解析阶段在下载前、解析前检查 CANCELLED 则清理临时文件直接返回；停止后的记录可重新拉取。
- 手动终止 Celery 定时任务时会先保留运行态并写入停止请求，避免运行中的任务从列表中瞬间消失；任务函数需要读取停止标记后才会真正退出。
- 工单 AI 分析已接入 Codex CLI：新增仓库映射表 `ticket_ai_repo_mapping`、分析任务表 `ticket_ai_analysis_task`，分析结果写回 `ticket.ai_analysis` 并同步更新 RCA/事件。
- 工单二阶段闭环新增消息流 `ticket_message` 和 ACR 快照 `ticket_snapshot`：评论、追问、AI 回复、开发/测试补充会进入消息流；AI 分析、RCA 保存、状态闭环或手工操作会生成快照版本。
- AI 分析上下文现在包含工单消息、最近 ACR 快照和相似工单推荐，追问入口会先保存消息，再按工单版本和 Agent 配置提交新的 AI 分析任务。
- 协同/AI 追问提交时，本次追问正文会作为 AI 分析任务的 `extraInstruction` 下发；若版本号、映射或 Agent/Provider 配置导致 AI 未发起，消息仍保留，前端会展示 `aiMessage` 失败原因并避免误提示为完整成功。
- AI 分析结束后无论成功失败都会发送通知，通知内容会包含工单号、工单标题、项目名称、状态和摘要说明。
- 按人催办使用多维表格数据源时，明细链接优先读取本地工单 `ticket_url`；本地未保存链接但记录包含飞书 `recordId` 时，会按人员催办配置的 `appToken/tableId/viewId` 生成飞书多维表格记录 URL，默认行模板的 `${detail_link}` 会自动带出可点击链接。
- 2026-07-04 对照备份分支 `master_params_ticket_new` 完成拆分后逻辑审计：主动拉取 `autoAppendTimeFilter=true` 时仍忽略显式 `createdAfter/createdBefore` 并动态使用最近 1 小时窗口；多维表格时间 filter 保持备份分支的 `and` 连接和“只追加外层、不递归补值”语义；拆分 controller 路由集合为 86 个且无重复注册。
- AI 协同追问的输出契约需要满足 Codex structured output 约束，`evidence`、`risk_items`、`next_steps` 也必须出现在 `required` 中；`symptom`、`similar_cases`、`sop_suggestion`、`monitoring_suggestion` 等增强字段允许为空或缺省，由服务端归一化补默认值，避免模型未产出扩展字段时任务失败。
- 2026-08-28：工单深度 AI 分析结果 Schema 同时兼容 BIGINT 字符串序列化和实际 Agent 的文本型 `confidence`，并声明所有可选增强字段；客户端与服务端使用一致的结构校验，已有结果文件可直接复用。
- 2026-08-28：`similar_cases` 输出类型从仅 `array` 放宽为 `array/string`（与其他增强字段一致），修复 INC00001894981 分析因模型输出叙述字符串被判 `AI_WORKER_RESULT_INVALID` 的问题；服务端归一化会把字符串增强字段包装为单元素数组再写回。服务端新增 `_collect_schema_violations`、客户端新增 `_collect_json_schema_violations`（同规则），校验失败时按字段路径输出违规明细并随失败信息入库/上报，`diagnostics` 不再为空。
- AI 分析下发给 Agent 的日志正文会做中间截断，默认最多保留首尾约 80 万字符，并记录 `textTruncatedForAi` 与原始字符数，避免追问请求因超大上下文触发 Codex/OpenAI `bad_response_status_code`。
- 工单关闭时会尝试从工单、RCA、事件和消息流自动生成知识库案例，知识文章关联原工单并刷新工单向量，供下一次相似工单检索复用。
- 工单相似度检索已抽象为 `TicketEmbeddingService` 配置化 Provider：系统参数 `ticket.similarity.config` 控制 `local_hash`、`embedding` 或 `qdrant`。2026-07-05 起采用严格 Provider：配置 hash 就只用 hash，配置 embedding 就只用外部 Embedding + 数据库向量，配置 qdrant 就只用外部 Embedding + Qdrant；失败直接报错或记录日志，不再自动兜底。
- 相似工单入库文本扩展为标题、描述、AI 摘要、最终根因、解决方案和 RCA，批量重建接口 `POST /ticket/similarity/rebuild` 会按当前 Provider 刷新历史工单向量；2026-07-05 起手动指定范围优先使用业务工单号 `ticketNos/ticketNo`，旧 `ticketIds` 仅作为兼容入口保留。
- Qdrant 写入和查询前会按本次实际向量长度校验既有 collection 维度；维度不一致时默认提前返回明确错误。配置 `qdrant.recreateCollectionOnDimensionMismatch=true` 后，仅写入/重建链路会删除旧 collection 并按当前维度重建，查询链路不触发删除。Qdrant HTTP 4xx/5xx 异常会带出响应体，避免日志只剩 `400 Client Error`。
- OpenAI 兼容 Embedding 请求默认不携带 `dimensions`，仅用 `embedding.dimension` 校验返回长度、参与幂等判断并匹配 Qdrant collection；需要模型维度裁剪时可在 `embedding.requestParams` 自定义 JSON 中显式添加 `dimensions`。`provider=qdrant` 时外部 Embedding 或 Qdrant 失败会直接失败，不再回退本地 hash 写入 Qdrant，避免 collection 维度在真实模型和 hash 之间反复切换。
- 重建粒度是一条工单一次外部 Embedding 请求；批量重建只是循环多条工单。过程日志会记录配置、批次、文本长度、请求维度、返回维度和 Qdrant collection 维度；外部 Embedding 异常会熔断后续请求并返回 `abortReason/skipped`。
- 2026-07-05 起，工单向量生成支持幂等复用：同一工单的 `embedding.model/version/dimension`、向量化字段列表和最终文本未变化时，`vectorize_ticket` 会复用已有 `embedding_record`，不再调用外部 Embedding；手动重建默认按幂等跳过，`forceRebuild=true` 才强制重建。
- 幂等命中且当前 `provider=qdrant` 时，服务会用本地已保存向量写入 Qdrant，并在结果中累计 `idempotentSkipped/qdrantSyncedFromCache`。`provider=local_hash` 和 `provider=embedding` 的向量都保存在数据库 `embedding_record.embedding` JSON 字段，不写本地文件；`provider=qdrant` 查询和入库使用 Qdrant，配置页可刷新 collection 列表并显示维度，维度不一致时会提示。
- 严格 Provider 模式下，相似查询结果只来自当前向量 Provider，不再混入关键词命中分数，避免“包含同一字段文案”导致相似工单统计失真。
- 2026-10-07 向量自动刷新机制补全：新增 `TicketVectorRefreshService`（`modules/ticket/service/ai/ticket_vector_refresh_service.py`）统一收敛"内容变更提交后刷新向量"。四条触发链路：相似查询 `GET /ticket/{id}/similar-tickets` 异步域内补偿刷新（`vectorize_ticket_async`，外部 Embedding 已 await 化；补回 2026-09-30 异步化改造移除的补偿行为）；AI 分析结果落库后投递后台刷新；手动翻译提交后内联异步刷新；手动保存从事务内移除内联向量化、提交后按 `manualUpdate` 场景开关投递后台刷新（保存不再被外部 Embedding 拖慢）。刷新按内容哈希幂等，失败只告警。详情 bundle 接口不再承载相似查询（该接口已无前端调用方），同步版 `search_similar_tickets_by_ticket/get_ticket_embedding_context/get_similar_tickets/get_messages_services` 已删除。相似结果缓存只写 `ready/disabled`，`missing/stale/error` 不缓存以保证补偿可重试。每日兜底：定时任务 `module_task.scheduler_maintenance.rebuild_ticket_similarity_embeddings` 全量哈希幂等重建。
- 2026-08-31 修复：`vectorize_ticket` 构造 `EmbeddingRecord` 时必须显式赋值 `quality_status`（非空列）。原因：`TicketDao.upsert_embedding_record` 更新分支直接用新对象属性覆盖旧行，ORM 的 Python 侧 default 只对 INSERT 生效；漏赋值时所有“已有向量记录刷新”场景（详情页相似查询自动刷新、消息面板、案例索引、场景触发刷新、手动重建）都会以 UPDATE 写入 NULL 触发 MySQL 1048。回归用例：`tests/test_ticket_embedding_service.py::test_vectorize_ticket_builds_record_with_quality_status`。
- 相似工单配置已新增独立菜单 `ticket.similarity.config`，页面组件为 `ticket/similarityConfig/index`；页面可保存 Provider、Embedding、Qdrant、参与字段、阈值和 `sceneTriggers`，也可手动触发全部或指定工单号向量重建。配置页按检索 Provider 联动显示：`local_hash` 隐藏外部接口和 Qdrant 配置，`embedding` 只展示外部 Embedding 配置，`qdrant` 才展示 Qdrant 配置；隐藏项只是不显示不清空，手动重建 Provider 选项跟随当前配置收敛。2026-07-06 起外部 Embedding 配置新增 `requestParams` JSON 自定义请求参数。
- `sceneTriggers` 当前支持 `externalSync`、`bitablePull`、`remotePull`、`manualCreate`、`manualUpdate`、`import`、`closeKnowledge` 七类场景；外部同步延后后处理、多维主动拉取入库、远端拉取、手动新增/编辑、Excel 导入和关闭工单知识沉淀都会先检查开关，再调用 `vectorize_ticket_for_scene` 或 `vectorize_tickets_for_scene`。多维主动拉取入库使用独立 `bitablePull`，不再被 `externalSync` 隐式控制；旧配置缺少 `bitablePull` 时继承 `externalSync`，避免升级后重新打开已关闭链路。
- 仓库映射已单独拆分为独立菜单页面，便于维护同项目下的多分支、多版本映射记录。
- 当前执行链路改为服务端只做任务编排，真正的 `codex exec` 由本地 `client_new` agent 执行并回传结果；服务端通过 `ticket.ai.agent.code` 优先指定目标 Agent，未配置时自动选择在线 Agent。
- 日志拉取后的自动 AI 已支持跨进程派发：Celery Worker 通过 FastAPI 内部网关 `/qtr/agent/ai-analysis/send/{agent_code}` 投递请求。2026-11-23 起并发为两层闸门（原派发槽位 `ticket.ai.agent.maxConcurrentTasks` 及其 Redis 排队准入已合并删除，无外部消费方、恢复链路仅依赖结果缓存）：服务端总并发 `ticket.ai.server.maxConcurrentTasks`（默认 2，AI 配置中心「服务端并发数」，线程池改为 16 上限池 + 按配置门控的信号量，超出线程级排队）+ Agent 本机并发 `ticket_ai_max_concurrent_tasks`（默认 1，超出在本机排队等待，超预算返回 `AI_AGENT_BUSY`），实际并发取两层最小值；派发层收到请求即直接下发，Agent 离线立即失败。
- 工单 AI 分析的 Provider 下发以当前选中 Provider 的核心连接配置为准：`apiKey/baseUrl/defaultModel` 覆盖同名 `workerEnv` 扩展变量；Agent 侧 Codex 任务级 `config.toml` 和 Claude Code 工作区 `.env` 也会覆盖旧 Provider 值，避免重试或切换 Provider 时继续访问旧地址。
- AI 分析任务提交前会校验解析到的 Agent 是否已连接服务端；指定 Agent 离线时接口直接返回明确失败原因，不再创建必然失败的后台任务。提交或重试后若后台快速失败，前端会短轮询任务终态并弹出任务 `error_message`。
- AI 分析任务提交时需要先维护项目版本和仓库/分支映射；当前版本按工单项目 + 版本中心 ID 匹配映射，未命中时拒绝提交。
- 发起 AI 分析和协同/AI 表单的前端选择默认值采用“手动记忆 > 工单自动化配置 > 最近一次 AI 分析”优先级；Agent、Provider、追加提示词的手动选择保存在浏览器本地偏好中，Provider 绑定 Agent 时会在未手动指定 Agent 的情况下自动带入。
- Agent 侧解析仓库映射时按三级优先级确定本地仓库（2026-11-23 起翻转，Agent 本机配置优先）：① Agent 配置 `ticket_ai_local_repo_path` 根目录按 repoUrl 末段匹配同名仓库（命中即短路，不再看映射路径）；② 服务端映射下发的 `localRepoPath`（兼容历史存量）；③ bare clone 自动兜底。命中仓库后校验当前分支；分支不匹配时从该本地仓库创建 AI 工作区内按分支隔离的 Git worktree，复用原项目 Git 配置和凭据，避免在原项目目录中分析错误分支。
- 版本号可由日志正文自动提取并自动关联版本中心，减少人工维护版本关联的次数。
- AI 分析任务列表新增“重试”入口，基于原任务 ID 重新提交；Agent 会先检查工作区 `result.json`，存在可用历史结果时直接返回，任务仍在运行则返回“正在分析中”的提示。
- AI 分析任务入库时只保留轻量上下文快照，完整工单/时间线/日志内容由执行端工作区生成 `context.json` 和 `logs.txt`，执行阶段优先从工作区读取，避免任务表被超大日志正文撑爆。
- 服务端容器不再把 AI 分析工作区当持久化存储，任务状态只记录路径字符串和轻量快照；日志内容按“数据库压缩内容 -> 本地归档 -> FTP 归档 -> 外部下载地址”逐级回退获取，避免重启后本地文件丢失。
- Agent 侧执行 AI Worker 时改为后台线程执行，避免同步 `subprocess.run` 阻塞 WebSocket 事件循环；同时服务端会记录分片大小、请求耗时，客户端会记录关闭码与关闭原因，便于判断是超时还是执行阻塞。
- 服务端发送 AI 分析请求与回写 Future 时都必须遵守 Agent WebSocket 的事件循环归属：发送阶段需要切回 Agent 所属 loop，回写阶段需要按 Future 所属事件循环使用 `call_soon_threadsafe()`，否则会出现任务卡在“进行中”或 `got Future attached to a different loop`。
- 服务端心跳在同一 Agent 存在未完成请求时会跳过离线判定，并在完整响应分片到达时明确回写 Future，避免 AI 分析已完成但任务状态仍停留在“进行中”。
- 工单模块选项会同时返回 `moduleId/moduleName/moduleCode/projectId`；前端的模块 code 筛选下拉统一基于该接口动态生成，避免枚举写死。
- AI 分析任务的执行过程会在系统日志里按阶段输出，失败时输出异常堆栈；数据库只保留最后失败原因，避免把调试细节落到业务表。
- Windows 开发环境会优先解析 `codex` 的绝对路径再执行，避免 Agent 进程找不到 Worker 可执行文件。
- AI 分析 Worker 会为每个任务准备独立 `CODEX_HOME` 并复制当前 Codex 配置，避免 Windows 下复用用户目录临时状态导致的初始化失败。
- AI 分析整包日志按 Agent 本地 `log_cache/ticket_<ticketId>/log_pull_<recordId>/<sourceHash>/` 缓存；同一成功日志再次分析会复用原始压缩包和解压目录，Agent 阶段日志会明确记录缓存命中。手动分析可选择当前工单任一成功日志，未选择时服务端只使用最新成功日志，并拒绝跨工单或未成功记录。
- 任务级 `CODEX_HOME` 会同步复制 `config.toml` 中相对 `model_catalog_json` 引用的模型目录；绝对路径直接复用，引用缺失或越界时在启动 Worker 前明确失败，避免 Codex 仅返回不易定位的 `os error 2`。
- AI 分析 Worker 的认证环境优先从 Codex 配置目录 `.env` 读取，再回退进程环境变量，避免开发机密钥只配置在 Codex 目录时失效。
- AI 分析 Agent 会在任务工作区落盘 `worker.stdout.txt` 和 `worker.stderr.txt`，并在系统日志中记录环境快照，便于对比手工终端与后端线程的运行差异。
- Codex Worker 失败时会附带脱敏鉴权诊断：实际 Provider、模型、任务级 `config.toml` 解析的基础地址、任务级 `config.toml` 的 `experimental_bearer_token`、`auth.json` 或环境变量认证来源，以及 API Key 的存在状态、长度和 SHA-256 前 16 位；不记录 API Key 明文。仅当输出命中 401、`Unauthorized` 或 `Invalid token` 时，Agent 才异步调用同一 Provider 的 `GET /models`，不执行模型推理也不重试任务；探测 401 指向当前 key/权限问题，探测 200 则保留两个 request ID 供 Provider 排查 Responses 链路瞬态异常。
- AI 分析 Agent 通过工作区内 `analysis.lock` 规避同任务重复并发执行；锁文件存在且未过期时会直接返回运行中提示，锁文件异常或过期会自动放行重试。
- `client_new` Agent 执行工单 AI 分析时必须使用 Codex CLI；可执行文件通过 `codex --version` 校验，返回 `codex-cli` 才允许执行，即使入口位于 OpenAI Codex 安装目录也可使用；可通过本地配置 `ticket_ai_codex_cli_path` 显式指定 CLI 路径，Windows 子进程会隐藏控制台窗口。
- 工单 AI Worker 失败时只向服务端返回错误摘要和工作区日志路径；Codex 账号并发限制会归一提示 `Concurrency limit exceeded`，完整 stdout/stderr 保留在任务工作区文件中。
- 工单 AI 执行仓库现在按分支隔离：按「Agent 配置根目录 → 映射 `localRepoPath` → bare clone」优先级取得仓库后，校验其当前分支必须等于 `branchName`（映射路径场景）；若未配置任何本地路径，Agent 会按 `repoUrl + branchName` 在工作区下自动创建固定 Git worktree。执行前不会自动 checkout，分支不匹配时直接失败并提示实际路径与当前分支。
- Agent 创建分支 worktree 前会读取 `git worktree list --porcelain`；如果同一 Git 仓库已经登记了目标分支 worktree，且目录存在、分支校验通过，会直接复用该目录，避免工作区根目录调整后重复 `git worktree add` 触发 `already used by worktree`。
- AI 分析 Worker 的输出 schema 必须满足 Codex `response_format` 约束，根对象需要显式设置 `additionalProperties: false`，否则会返回 `invalid_request_error`。
- 输出 schema 不应把协同增强字段全部设为必填；核心字段用于写回 RCA 和 ACR，增强字段用于知识沉淀与经验复用，缺失时由服务端默认空数组、空字符串或人工复核标记。
- Agent 执行过程会通过 `ai_analysis_step` / `ai_analysis_status` / `ai_analysis_error` / `ai_analysis_finished` 事件把阶段日志回传服务端，服务端只记录系统日志，不把调试细节落到业务表。
- 工作流流转规则会把允许角色、默认处理人和通知预留统一压到 `workflow_transition.allowed_roles` JSON 中，避免引入额外表结构迁移。
- 工单列表页和流转弹窗的状态选项优先读取 `/ticket/workflow/config` 的动态工作流状态节点；流转弹窗只展示当前状态已配置流转规则的目标状态。新增状态节点后必须配置对应流转规则，才会出现在目标状态下拉中。
- 2026-07-04 对照备份分支 `master_params_ticket_new` 完成工单前端拆分逻辑审计：工单 API 拆分保持 80 个函数 method/url 一致；工单管理页和同步自动化页旧函数无遗漏；已恢复日志拉取表单字段、提交签名、详情预填、下载来源、日志查看器请求参数、列表查询逗号序列化、列配置结构、版本选项数据源、AI Provider 回填 Agent，以及同步自动化 JSON 校验失败即阻止保存的语义。
- 2026-08-21 起，工单列表详情弹窗使用 `TicketReadService` 的轻量读取链路：`GET /ticket/{ticket_id}/summary` 只返回基础信息、版本、Issue 和最新摘要，不读取消息、快照、相似工单或提示词层；相似工单通过 `GET /ticket/{ticket_id}/similar-tickets` 独立加载，协同/AI 标签按需读取 `/messages/page` 和 `/snapshots/page`，分别默认限制 20 和 10 条、最大 100 条。相似结果使用摘要白名单，新增读取接口的 BIGINT 主键按字符串返回，旧完整详情和旧消息接口保持兼容。
- 2026-08-27 起，工单 AI 分析任务在服务端创建审计记录后，会把 `sys_ai_task_execution.execution_id` 回填到 `TicketAiAnalysisTask.audit_execution_id`；任务成功后优先回写原始 `token_usage` JSON 到 AI 审计表，再把可聚合的 `input/output/total` Token 统计写入工单 AI 任务表，供历史列表和概览直接读取。
- 同日起，`GET /ticket/{ticket_id}/summary` 增加 `aiTokenSummary`，只在单工单维度按 `ticket_id` 进行一次 SQL 聚合，用于展示整单 AI Token 合计；该聚合不会扩散到工单列表或批量摘要接口，因此不引入列表查询性能回退。
- AI 执行审计服务保留 `tokenUsage` 原始 JSON 作为详情追溯依据；审计列表仅派生 `totalTokenCount` 展示摘要，避免在审计表和任务表双写重复统计字段。
- 2026-09-04 起，AI 分析审计的"一次真实调用对应一份 token"口径统一：重试新建尝试审计的 `source_ref` 与首次创建同口径（优先业务工单号）；Agent 命中本地工作区缓存 `result.json` 直接回传成功时（`AgentResponseWebUI.cache_hit=true`，旧版 Agent 兼容识别 result 内 `command_line == "cached:result.json"`），服务端视为复用而非新调用，不把恢复出的历史 token 写入本次任务统计与审计（真实消耗以首次尝试的失败/中断审计为准），任务状态描述提示"复用 Agent 缓存结果"；服务重启恢复迟到结果的 `_process_recovered_success` 链路同口径处理。此前重试审计的 `source_ref` 曾用系统工单ID、与首次记录的 INC 编号不一致，且缓存命中会把同一份消耗在失败审计与缓存成功审计各记一遍。
- 同一详情弹窗切换工单前会清空概览、相似工单、AI 任务和问题操作状态，并通过工单 ID、请求 generation 和弹窗打开状态校验异步响应；关闭详情时停止日志列表自动刷新、日志准备进度查询和 AI 短轮询，清理日志查看器和历史临时表单状态。前端用户说明见 `web/public/docs/ticket_detail.md`，接口契约见 `server/docs/ticket_read_api.md`。
- 2026-08-27 起工单链路执行内存治理（背景：1.4G 内存预算下 RSS 持续爬升）：
  - `TicketLogPullDao.get_record_meta_by_id` 提供轻量记录查询，defer `compressed_content` 和 `exception_detail` 两个长文本列；状态轮询、重拉、停止、删除、下载文件名、自动 AI 触发等只关心元数据的后台与控制器路径统一改用该查询，日志查看正文两条路径保留全量读取。`get_latest_success_record_by_ticket_id` 与 `list_success_records_by_pull_identity` 同样增加 defer，避免 AI 分析触发时整包加载压缩正文。
  - `TicketAiDao.list_recoverable_tasks` 增加 prompt/raw_output/analysis_context 的 defer；`_serialize_task_summary` 显式剔除 `promptText/rawOutput/analysisContext`，防止摘要序列化时延迟列逐行回表。
  - `_update_execution_record` 对审计写入集中裁剪：响应文本按 `EXECUTION_TEXT_MAX_CHARS`（20000 字符）截断；`request_payload/response_payload/token_usage` 经 `_compact_execution_payload` 把超过 20000 字符的字符串字段替换为占位文本、超 200 项的列表截断。AI 分析请求载荷中的 80 万字节日志正文不再整包写入内存和审计长文本列。
  - 成功任务的 `raw_output` 写库前截断到 5000 字符，完整内容以工作区 result 文件与分析结果结构化字段为准。
- 2026-08-30 修复 `_serialize_task_summary` 结论字段键名不匹配：`analysis_result` 入库键为 snake_case（`analysis_summary/root_cause/fix_suggestion`），摘要提取曾用驼峰键导致概览 `latestAiAnalysis` 三个结论字段恒为空；现以 snake_case 优先、驼峰兼容读取。`TicketReadService.get_summary` 的 `latestAiAnalysis` 与工单列表 `get_list_services` 摘要同源受益。注意轻量概览不返回 `latestSnapshot`，概览快照字段展示依赖独立快照接口或完整详情链路。
- 2026-09-03 起工单附件与评论来源扩展：
  - 工单附件（方案A）：外部字段模型新增 `ticketAttachments`/`replyAttachments` 附件类目标字段，`FeishuBitableUtil.extract_attachment_tokens` 只持久化 `fileToken/name/size/type`（飞书 API 返回的临时 URL 约 24 小时过期，不落库）；附件元信息存 `ticket.extra_data.bitable_attachments` 并参与快照哈希（替换文件会触发重同步）。新增 `service/attachment/TicketAttachmentUrlService` 按 fileToken 实时换临时下载链接（30 分钟进程内缓存），接口 `GET /ticket/{id}/attachments` 与 `GET /ticket/{id}/attachments/{fileToken}/url`（302）挂在 CRUD 控制器，权限 `ticket:ticket:query`。
  - 一线回复评论：同步模型新增 `l1_response`（驼峰 `l1Response`）；`TicketSyncCommentService` 泛化为多字段分段评论（`SUPPORTED_SEGMENT_FIELDS`），l1Response 评论正文追加【一线回复】文案且 `attachments.sourceFieldLabel=一线回复`；幂等键 `build_step_reason_segment_key` 新增 `source_field` 参数，stepReason 保持历史键结构（不重复入库），l1Response 键拼入字段名。
  - 评论时间边界：`parse_step_reason_date` 解析日期等于本地"今天"时返回 None（评论时间落到入库时刻），非当天维持 `00:00:00`；仅影响增量，存量不回填。
  - 记录评论拉取（预留）：`service/sync/TicketBitableRecordCommentService` 扫描本地带 `bitableRecordId` 的工单同步飞书记录自带评论，幂等键 `sha256("bitable_comment|{record_id}|{comment_id}")`。**截至 2026-09 飞书 bitable 服务端 API 无"记录评论"接口**（官方 SDK 1.6.9 资源清单与概览文档确认仅 app/table/view/field/form/record/role/member/dashboard 八类资源，真实环境各路径探测均 404）；端点经 `messageSync.bitableRecordCommentApiPath` 可配置，404 记录警告并安全跳过，API 上线后配置路径即可启用。配置项 `syncBitableRecordComments`（默认 false）、`bitableRecordCommentMaxTickets`（默认 200）；手动接口 `POST /ticket/sync/automation/bitable-record-comments/run`，定时任务 `module_task.scheduler_maintenance.pull_feishu_bitable_record_comments`。
  - 前端：评论列表展示一线回复标签与评论附件（图片内联、文件下载）；概览页新增"工单附件"卡片。用户说明见 `web/public/docs/ticket/ticket-attachment-comments.md`，更新记录见 `web/public/docs/updates/2026-09-03-ticket-attachment-and-comments.md`。
- 2026-10-12 起记录评论拉取与附件换链异步化（master_params）：`TicketBitableRecordCommentService` 全量异步化并清理同步变体（异步主方法 `iter_record_comments_async`/`resolve_creator_name_async`/`sync_record_comments_for_ticket_async`/`_list_tickets_with_bitable_record_async`/`run_record_comment_pull_services_async`，飞书请求走 `_request_feishu_json_async`、评论入库走 `upsert_synced_comment_async`；纯函数助手 `build_comment_segment_key`/`parse_comment_time`/`parse_comment_content` 与 `_resolve_bitable_record_id` 保持同步共用，原 5 个同步方法确认无调用方后删除），手动接口 `POST /ticket/sync/automation/bitable-record-comments/run` 改 `AsyncSession` 直接 await（移除 `run_in_threadpool`），定时任务 `pull_feishu_bitable_record_comments` 改 `async def` + `AsyncSessionLocal`；`TicketAttachmentUrlService.get_tmp_download_url_async`（共用 30 分钟进程内缓存）供 `GET /ticket/{id}/attachments/{fileToken}/url` 302 接口直接 await。`TicketSyncCommentService`（stepReason/l1Response 字段评论）不改：外部同步入口 `sync_external_ticket` 本身同步（控制器 threadpool 包装），保持链路一致。更新记录见 `web/public/docs/updates/2026-10-12-record-comment-attachment-async.md`。
- 2026-10-15 修复 post 富文本内嵌媒体消息被整条丢弃（生产实锤 INC00002131964 话题内纯图片回复未入库）：飞书 post 消息的图片/文件/视频/音频是嵌在正文 `content[i]` 段落中的元素而非独立消息，`_parse_post_text` 此前只提取 text/at/a 标签，纯媒体 post 正文为空在 `empty_message_id_or_text` 处静默跳过，WS 实时与对账兜底（同一处理函数）均无法入库。现 `_parse_post_text` 对内嵌 `img/file/media/audio` 元素渲染 `[图片]/[文件]/[视频]/[音频]` 占位符，`_extract_post_embedded_media` 补齐 media/audio 收集（复用 2026-10-14 建好的 `post_media` 换链与前端展示链路，评论内联展示与独立媒体消息一致）；幂等键不变（`sha256("feishu_thread|{message_id}")`），存量丢弃消息靠对账兜底按窗口补录。更新记录见 `web/public/docs/updates/2026-10-15-post-embedded-media-comment-fix.md`。

- 2026-10-28 新增工单 DB 在线查看（SQLite）：DB 类型拉取记录（`commandDataType=2`）解压目录中的 `.db/.sqlite/.sqlite3` 文件支持在线展开表/字段、双击表分页看数据、执行只读 SQL、导出 xlsx/csv。服务端新增 `service/db_browse/`（file/catalog/query/export）与 `util/ticket_db_{path,sqlite,sql}_util.py`，控制器 `ticket_db_controller.py` 暴露 `/ticket/db/{files,catalog,rows,query,export}`（权限复用 `ticket:logpull:query`）；`LogService.extract_dir()` 成为解压目录唯一公开入口。只读四层：`mode=ro` + `query_only` + SQLite authorizer 白名单 + SQL 文本预校验；WAL 库走副本兜底，COUNT 超时降级"行数未知"。设计见 `wiki/features/ticket-db-online-viewer.md`，用户说明见 `web/public/docs/ticket_log_viewer.md` 第六章。

## 参见

- [模块全景图](../../concepts/module-landscape.md)
- [工单核心数据模型](../data-models/ticket-core-models.md)
- [工单枚举集](../enums/ticket-enums.md)
- [工单流转路由流程](../../flows/ticket-workflow-routing.md)
- [工单外部同步与内网拉取流程](../../flows/ticket-external-sync-flow.md)
- [工单AI分析最终方案落地记录](../../../../docs/2026-05-22-ticket-ai-analysis-final-solution.md)
- [工单表单与 AI 流程更新记录](../../../../docs/2026-05-22-ticket-form-and-ai-flow-update.md)
- [工单自动化链路流程](../../flows/ticket-automation-flow.md)
- [工单自定义统计通知流程](../../flows/ticket-custom-statistics-notification.md)
- [工单自定义统计接口与配置契约](../../contracts/ticket-custom-statistics.md)
- [工单项目版本中心](../../concepts/ticket-version-center.md)

## 被引用

- [项目总览](../../overview.md)
- [模块全景图](../../concepts/module-landscape.md)
- [工单流转路由流程](../../flows/ticket-workflow-routing.md)
- [工单外部同步与内网拉取流程](../../flows/ticket-external-sync-flow.md)
- [工单自定义实时统计服务](ticket-custom-statistics.md)
