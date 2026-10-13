# 2026-10-13 工单状态一句话总结功能说明

## 变更内容

### 0. 按筛选批量生成与工具栏收纳（同日增补）

- **按筛选批量生成**：工单列表不勾选工单、设置筛选条件后点「批量生成总结」，按当前筛选条件受理后台任务（与导出接口 query 语义一致），单次受理上限 2000 张；受理即返回，后台逐张生成（Celery 可用走 Celery 任务 `module_ticket.status_summary_batch`，否则降级本地后台守护线程），生成进度通过列表/详情数据查看。勾选工单时仍走原即时生成模式（单次上限 100）。
- **工具栏收纳**：工单列表工具栏改为「常用区 + 更多下拉」两级结构——主区保留新增/导入/导出/问题实例管理/列设置，「下载模板、存为默认筛选、批量关联问题、统计排除、恢复统计、版本批量维护、批量生成总结、版本统计」8 个低频与批量操作收进「更多」下拉菜单（按权限显隐、按勾选状态禁用），宽度不再随功能增多无限膨胀。

### 0b. 内容指纹复用与强制覆盖（同日二次增补）

- **输入指纹**：每次成功生成把 标题+描述+根因+方案+评论+提示词编码 的 SHA256 存入 `status_summary_meta.sourceFingerprint`；再次生成时指纹一致直接复用已有总结（meta 标记 reused，不调模型、不写快照/消息/事件）。
- **例外保证**：从未生成、之前失败（无总结落库）、内容已变化、提示词已更换、历史记录无指纹——均不命中指纹，正常重新生成；生成后自动补上指纹。
- **批量确认弹窗**：勾选与按筛选两种批量模式均先弹确认——默认「智能跳过（推荐）」按指纹复用，可切「强制覆盖」无视指纹全部重新生成（force 参数贯穿 VO/controller/Celery 任务）。
- **单张生成**保持显式覆盖语义（详情页按钮始终 force）。
- **自动链路**：`regenerateOnReTrigger=允许` 时语义从"再次流转就重生成"升级为"内容变化才重生成"；重复生成开关关闭时仍直接跳过。
- 批量返回摘要新增 reusedCount/reusedItems，区分新生成与复用数量。

### 0c. 按筛选批量生成"没有命中"缺陷修复（同日三次增补）

用户现场（生产库）：按筛选受理报「当前筛选条件没有命中的工单」，实际页面能查出一千多条。排查确认三处缺陷，均已修复：

1. **受理段行提取不识别分页模型**（本次新代码缺陷）：`generate_by_query` 从 DAO 拿到的是 `PageResponseModel`（pydantic 模型），此前按 dict/list 处理把行全部滤掉，行数恒 0 → 误报没有命中。修复：`_extract_ticket_rows` 优先取 `.rows` 属性，命中数改用分页 `total`（不受受理页 `page_size=1` 影响）。
2. **`get_ticket_list_sync` 分页分支存量炸弹**（提交 7d2768a1 引入，影响所有调用方含导出链路）：给 `PageResponseModel` 传了未声明字段 `pages=`（被 pydantic 静默忽略）并对其属性赋值 `page_current`（pydantic v2 下必抛 ValueError）→ 同步分页查询一旦走到该分支必然 500。修复：删除无效赋值，分页语义由 page_num/page_size/has_next 完整表达。
3. **`PageResponseModel` 分页元信息静默丢失**（存量缺陷，全项目影响）：该模型开了 `alias_generator=to_camel` 但未开 `populate_by_name`，项目内 30+ 处以 snake_case 关键字构造时 `page_num/page_size/has_next` 全部被 pydantic v2 静默置 None（前端看到的 pageNum/pageSize/hasNext 一直是 null/默认值）。修复：开启 `populate_by_name`，两种拼写均可构造，`by_alias` 序列化契约不变。

修复验证（dev 库复现用户原始筛选：closed + 14 个 moduleCodes）：

- 受理段 total=2、行提取 1 行不再误报；后台 query 模式解析出与受理段一致的 ID 集合（此前因载荷按 snake_case 导出、二次构造时 `moduleCodes` 等驼峰别名字段被静默丢弃，已改为 `model_dump(by_alias=True)`）。
- `get_ticket_list_sync` 分页返回 page_num/page_size/has_next 元信息完整。
- `PageResponseModel` snake_case 与 camelCase 双构造 + `by_alias` 序列化契约断言通过；ruff 全过；`test_post_async.py` 全文件通过（`-k` 组合跑的 SQLite 建表报错为既有套件顺序问题，与本次无关）。



工单流转到指定状态（默认"关闭"，可配置多状态）后，自动用轻量 AI 基于工单标题、描述、根因、解决方案和最近 30 条评论生成一句话总结，说明"这是什么问题、怎么解决的"。同时提供手动单张/批量生成能力。

设计取向（评审确认）：

- **面向人读，不做统计维度**：不新增工单主表字段，不参与统计口径；总结存 `extra_data.status_summary` + `status_summary_meta`，每次生成写一张 `ticket_snapshot`（source_type=`status_summary`）留版本，并在协同消息流追加一条"AI状态总结"记录。
- **完整复用轻量 AI 基建**：Provider（`sys_ai_provider`）、提示词（`sys_ai_prompt_template`，新增内置模板 `ticket_status_summary_default`）、配置段（`ticket.sync.automation.statusSummaryConfig`）与执行审计（task_type=`ticket_status_summary`）全部走既有表与页面，无新表。

### 2. 配置入口

工单同步配置 → 入库流程 → 新增「④b 工单状态总结」卡片：

- `enabled`（默认关）、`runOnStatusChange`（默认开）、`statusChangeTriggerStatuses`（默认 `closed`，选项来自工作流状态机）、`regenerateOnReTrigger`（默认允许）、`maxInputChars`（默认 12000，超长按"评论尾部→描述尾部"截断）、Provider/模型/提示词编码。

### 3. 触发链路（三个入口）

- **手动状态流转**：`TicketService.change_ticket_status` 副作用区新增 `_run_status_change_ai_summary`，与 AI 分类触发同点、同语义（失败不阻断流转）。
- **外部同步状态变化**：延后后处理（`execute_deferred_sync_post_process`）与非延后链路（`sync_external_ticket`）在 AI 分类之后各挂一处，由 `TicketStatusSummaryService.is_auto_summary_triggered_for_sync` 判断。
- **手动生成**：新接口 `POST /ticket/status-summary/generate`（单条与批量统一，单次上限 100，逐单独立会话失败隔离）+ `GET /ticket/{id}/status-summary`；权限 `ticket:statussummary:generate`（注册在工单菜单功能权限）。

### 4. 前端

- 工单详情 → 概览：「最新AI结论」卡新增"状态总结"描述行（总结文本 + 生成人/时间 + 生成/重新生成按钮）。
- 工单列表：工具栏新增「批量生成总结」按钮，逐单反馈成功/失败。
- 工单列表「列设置」新增「状态总结」可选列（默认隐藏，用户按需勾选；文本超长悬浮显示全文）；工单导出列选择同步提供该列。
- 跳过总开关的手动生成不依赖自动链路配置；重复生成覆盖当前值，历史在快照。

## 变更文件

后端：

- `server/modules/ticket/service/ai/ticket_status_summary_service.py`（新增子服务：触发判断、生成落库、批量、按筛选受理与后台执行）
- `server/modules/ticket/service/ai/ticket_light_ai_service.py`（新增 `summarize_ticket_status` 与上下文截断）
- `server/modules/ticket/controller/ticket_status_summary_controller.py`（新增：单条/批量生成 + 按筛选受理）
- `server/modules/ticket/entity/vo/ticket_vo.py`（`TicketStatusSummaryGenerateModel` + `TicketStatusSummaryGenerateByQueryModel`）
- `server/module_task/celery_contract.py`、`celery_tasks.py`（批量任务 `module_ticket.status_summary_batch`）
- `server/modules/ticket/service/core/ticket_service.py`（状态流转触发 + 详情透出 `statusSummary`）
- `server/modules/ticket/service/sync/ticket_sync_post_process_service.py`、`ticket_sync_service.py`（同步链路触发）
- `server/modules/ticket/service/sync/ticket_sync_ai_config_service.py`、`ticket_sync_config_service.py`（`statusSummaryConfig` 配置段）
- `server/modules/ticket/entity/vo/ticket_vo.py`（`TicketStatusSummaryGenerateModel`）
- `server/modules/ticket/perms.py`（权限注册）
- `server/module_admin/service/ai_prompt_template_service.py`（默认提示词种子）
- `server/server.py`（路由注册）

前端：

- `web/src/api/ticket/ticket.js`（API 封装）
- `web/src/views/ticket/syncAutomation/index.vue`、`hooks/useSyncConfig.js`（配置卡片）
- `web/src/views/ticket/components/detail-tabs/TicketDetailOverviewTab.vue`（详情展示与生成）
- `web/src/views/ticket/index.vue`（列表批量生成双模式 + 「状态总结」可选列 + 工具栏收纳为常用区+更多下拉）
- `web/src/views/ticket/hooks/useTicketList.js`（列选项新增 `statusSummary`，`defaultHidden` 默认隐藏机制）

后端补充：

- `server/modules/ticket/service/export/ticket_export_service.py`（导出列定义与取值分支新增 `statusSummary`；列表/导出行数据经 `_decorate_ticket_item` 已含该字段，无额外查询）
- `server/modules/ticket/dao/ticket_dao.py`（修复 `get_ticket_list_sync` 分页分支无效字段赋值）
- `server/utils/page_util.py`（`PageResponseModel` 开启 `populate_by_name`，修复分页元信息静默丢失）

文档：

- `web/public/docs/ticket-sync-automation.md`（新增 5.1 小节与配置段表行）

## 验证情况

- 后端：ruff 对全部改动文件通过（仓库既有 36 处历史告警与本次无关）；新服务/控制器导入链、路由注册验证通过；`normalize_sync_config` 含新配置段归一化验证通过；触发判断（开关/重复生成/状态命中）5 组断言通过；上下文截断（12000 字符预算、评论尾部截断）验证通过。
- 回归：`test_ticket_sync_ai_finalize_scene` / `test_ticket_sync_ai_extract_safety`（35 通过）、`test_ticket_sync_mapping_boundary`（60 通过）、config 相关 117 通过、job doc 契约与 no-defer 守护通过。
- 前端：`vite build --mode production` 成功无错误。

## 已知边界与注意事项

- 触发时机是状态到达当下，异步评论（群消息转评论、多维表格记录评论）可能晚于触发到达，总结可能漏最后几条评论；可手动重新生成。
- 生产部署需执行权限注册（`ticket:statussummary:generate`）并重启后端以加载新配置段与新模板种子。
- 重复生成策略由配置控制；快照版本唯一键防止同版本冲突，历史总结可在快照中回溯。
