# 2026-10-13 工单状态一句话总结功能说明

## 变更内容

### 1. 新增"工单状态总结"能力（给人看的一句话总结）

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

- `server/modules/ticket/service/ai/ticket_status_summary_service.py`（新增子服务：触发判断、生成落库、批量）
- `server/modules/ticket/service/ai/ticket_light_ai_service.py`（新增 `summarize_ticket_status` 与上下文截断）
- `server/modules/ticket/controller/ticket_status_summary_controller.py`（新增）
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
- `web/src/views/ticket/index.vue`（列表批量生成 + 「状态总结」可选列）
- `web/src/views/ticket/hooks/useTicketList.js`（列选项新增 `statusSummary`，`defaultHidden` 默认隐藏机制）

后端补充：

- `server/modules/ticket/service/export/ticket_export_service.py`（导出列定义与取值分支新增 `statusSummary`；列表/导出行数据经 `_decorate_ticket_item` 已含该字段，无额外查询）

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
