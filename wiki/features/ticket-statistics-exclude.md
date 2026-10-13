# 工单统计排除功能

## 概述

允许管理员把指定工单标记为「统计排除」：工单仍在列表正常展示和流转，但从所有统计链路中剔除。用于应对"意外批量新增"（外部系统故障批量上报、误操作批量导入等）对工单走势统计的干扰——这些工单真实存在需要处理，但不能删除。

## 核心语义

| 维度 | 说明 |
| --- | --- |
| 数据落点 | `ticket.statistics_excluded`（0/1）+ `statistics_excluded_at` + `statistics_excluded_by`，`config/get_db.py` 启动时自动补列 |
| 与软删除的区别 | `del_flag=2` 是数据删除（列表不可见）；统计排除只是口径调整，工单一切流转、AI 分析、相似检索均不受影响 |
| 排除范围 | 实时统计、快照生成、自定义统计、群推送汇总通知（走快照自然继承）全链路一致 |
| 审计 | 每次操作写 `TICKET_UPDATED` 事件，event_data 带 action=statistics_excluded/statistics_included、reason、操作前后状态 |
| 权限 | `ticket:statistics:exclude`（排除/恢复/重算快照）；查看已排除清单仅需 `ticket:statistics:list` |

## 服务与接口

- 服务：`TicketStatisticsExcludeService`（`modules/ticket/service/stats/ticket_statistics_exclude_service.py`）
  - `set_statistics_excluded(db, ticket_ids, excluded, current_user, reason)`：批量设置，ID 去重去空、单次上限 5000、跳过已处于目标状态的工单，返回 requested/updated/skipped/missing 摘要。
  - `list_excluded_tickets(db, begin_time, end_time, page_num, page_size)`：以主表标记为事实源分页查询。
- 接口（`ticket_config_controller.py`）：
  - `POST /ticket/statistics/exclude`、`POST /ticket/statistics/include`
  - `GET /ticket/statistics/excluded`
  - `POST /ticket/statistics/snapshot/rebuild`（mode=daily/business_week，重算历史快照，`run_in_threadpool` 包装）
- 统计查询参数：`includeExcluded=true` 为全量视角（包含被排除工单）；响应新增 `excludedCount`（默认口径下为被排除且 `submit_time` 落在统计范围的工单数）。

## 过滤器实现要点

- 统计取数统一走 `TicketProcessingStatsDao.build_scope_filters` / `_build_scope_filters_async`，默认追加 `Ticket.statistics_excluded.is_not(True)`；`include_statistics_excluded=True` 时放开（全量视角）。
- `TicketCustomStatisticsDao`（自定义统计）复用同一过滤器，自动跟随。
- `TicketDao.get_ticket_statistics` / `get_statistics_trend`（含 sync 变体）独立构建过滤条件，已同步加入并支持 `include_statistics_excluded`。
- 注意：相似工单检索、向量化、工单详情等非统计链路**不加**该过滤。

## 快照与历史重算

- 快照生成（每日/业务周）读取 `list_trend_tickets`（默认排除口径），新快照自动应用。
- 历史快照冻结生成时点口径；事后排除/恢复存量工单后重算方式：
  1. 每日快照定时任务传 `beginDate+endDate` 范围模式（单次 ≤366 天）；
  2. 业务周快照任务传 `beginTime+endTime`（单次 ≤160 周）；
  3. `POST /ticket/statistics/snapshot/rebuild` 接口（管理员）。
- 重算为 upsert 覆盖，单日/周失败隔离（失败清单见返回 failedDays/failedWeeks）。

## 前端入口

- 工单列表页：勾选工单 → 工具栏「统计排除」/「恢复统计」（二次确认，ticketId 以字符串传避免 BIGINT 精度丢失）；状态列带「统计排除」角标。
- 工单统计页：「统计视角」分段器（排除后/全量）；被排除工单提示条（excludedCount>0 时显示）+「查看已排除工单」弹窗。

## 用户文档

- 使用说明：`web/public/docs/ticket_statistics.md` 第 3.3 节
- 更新记录：`web/public/docs/updates/2026-10-12-ticket-statistics-exclude.md`
- 定时任务：`web/public/docs/job_tasks.md` 每日/业务周快照小节
