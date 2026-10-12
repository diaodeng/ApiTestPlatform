# 2026-10-12 工单统计排除功能

## 背景

工单统计的每日新增走势偶发被"意外批量新增"干扰（外部系统故障批量上报、误操作批量导入等）。这些工单真实存在、需要处理，不能删除，但用户希望在看走势时能剔除它们，观察治理后的变化趋势。此前统计唯一的排除手段是软删除（`del_flag=2`），会把工单从列表隐藏，无法满足"保留流转、仅剔除统计"的需求。

## 变更内容

### 数据模型

- `ticket` 表新增三列（`config/get_db.py` `_ensure_ticket_statistics_exclude_columns` 自动补齐，兼容旧库）：
  - `statistics_excluded`：统计排除标记（0/1）；
  - `statistics_excluded_at`：标记时间；
  - `statistics_excluded_by`：标记操作人。
- 语义边界：统计排除 ≠ 软删除。被排除工单仍在列表正常展示和流转，仅不参与统计取数。

### 后端

- **新增服务** `modules/ticket/service/stats/ticket_statistics_exclude_service.py`：
  - `set_statistics_excluded`：批量排除/恢复（去重、上限 5000、跳过已处于目标状态的工单），写 `TICKET_UPDATED` 事件（event_data 带 action/reason/操作前后状态）供审计；
  - `list_excluded_tickets`：分页查询被排除工单，供统计页弹窗展示。
- **DAO**（`ticket_dao.py`、`ticket_processing_stats_dao.py`）：
  - `build_scope_filters` / `_build_scope_filters_async` 默认追加 `statistics_excluded IS NOT true`，自定义统计 DAO（`TicketCustomStatisticsDao`）复用该过滤器自动跟随；
  - `get_ticket_statistics` / `get_statistics_trend`（含 sync 变体）同步加过滤，新参 `include_statistics_excluded`；
  - 新增 `count_excluded_tickets_async/sync`：统计范围内被排除工单数（与趋势同口径按 `submit_time`）。
- **统计服务**（`ticket_processing_stats_service.py`）：`get_statistics_async` / `get_statistics_trend_async`（含 sync 变体）新增 `include_excluded` 参数并透传；响应新增 `excludedCount`（全量视角下为 0）。
- **快照**：每日/业务周快照生成走 `list_trend_tickets`（默认排除口径），新快照自动应用排除；新增 `rebuild_daily_snapshots` / `rebuild_business_week_snapshots` 支持按范围重算历史快照（upsert 覆盖、单日/周失败隔离）。
- **接口**（`ticket_config_controller.py`，前缀 `/ticket`）：
  - `POST /ticket/statistics/exclude`：批量统计排除（权限 `ticket:statistics:exclude`）；
  - `POST /ticket/statistics/include`：批量恢复统计（同权限）；
  - `GET /ticket/statistics/excluded`：分页查被排除工单（权限 `ticket:statistics:list`）；
  - `POST /ticket/statistics/snapshot/rebuild`：重算历史快照（权限 `ticket:statistics:exclude`；重算为同步重链路，`run_in_threadpool` 包装避免阻塞事件循环）；
  - `/statistics/overview` 与 `/statistics/trend` 新增 `includeExcluded` 查询参数。
- **权限**：`modules/ticket/perms.py` 注册 `ticket:statistics:exclude`（统计排除管理，挂在工单统计菜单下）。
- **定时任务**：`ticket_daily_statistics_snapshot` docstring 补充"快照按排除口径生成、范围模式可重算历史"的说明。

### 前端

- `api/ticket/ticket.js`：新增 `excludeTicketsFromStatistics` / `includeTicketsInStatistics` / `listStatisticsExcludedTickets` / `rebuildTicketStatisticsSnapshots`；工单 ID 一律以字符串传递（BIGINT 安全）。
- 统计页（`views/ticket/statistics/index.vue`）：
  - 筛选区新增「统计视角」分段器（排除后/全量），查询参数透传 `includeExcluded`；
  - 存在被排除工单时展示提示条（含数量与「查看已排除工单」链接），口径变化可见可解释；
  - 新增已排除工单弹窗（工单号/标题/模块/提交时间/排除时间/操作人，分页）。
- 工单列表页（`views/ticket/index.vue`）：
  - 工具栏新增「统计排除」/「恢复统计」批量按钮（`v-hasPermi` 控制，选中工单后可用，操作前二次确认）；
  - 状态列对被排除工单追加「统计排除」角标。

### 测试

- 新增 `server/tests/test_ticket_statistics_exclude_service.py`：ID 归一化（字符串 BIGINT/去重）、原因截断、批量上限、操作人解析，5 例通过。
- 既有统计测试（`test_ticket_processing_metrics.py` 等 4 个文件 25 例）全部通过。

## 口径联动说明

- 群推送/汇总通知默认走快照口径，快照生成已应用排除，通知自然继承同一口径，无需单独配置。
- 历史快照在重算前保持生成时点的口径（含当时未排除的意外工单）；跨重算时间点的趋势对比需注意两段口径差异，统计页的全量/排除后切换可用于核对。
- 相似工单检索、向量化不受统计排除影响（排除只是统计语义，工单本身仍参与检索与 AI 分析）。

## 注意事项

- 单次批量排除上限 5000 张；更大的事故范围建议按列表筛选条件分批操作。
- 重算历史快照单次不超过 366 天（每日）或 160 周（业务周）。
- 排除/恢复操作均写工单事件，可在工单时间线中追溯操作人与原因。
