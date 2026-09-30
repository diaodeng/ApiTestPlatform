# 2026-09-30 阶段3c-4批7：人员催办通知全链异步化

## 变更范围

本批将人员催办通知的完整链路（数据收集 → 飞书用户查询 → 消息发送）切为异步主方法，手动执行的预览与发送接口改为 AsyncSession 直 await，飞书文本/卡片消息外发首次进入事件循环。定时任务（Celery）路径继续使用同步版，行为不变。

## 接口行为变化

| 接口 | 变化 |
| --- | --- |
| `POST /ticket/sync/notify/person/preview` | 从线程池桥接改为直 await（含飞书用户查询 async 外发） |
| `POST /ticket/sync/notify/person/run` | 从线程池桥接改为直 await（飞书文本消息 async 外发；推送渠道内部仍为同步实现经桥接） |

请求与响应契约不变。

## 新增异步主方法（TicketSyncNotifyService 15 个）

- **helper 层**：`_resolve_target_user_async`（用户 ID/邮箱解析）、`_resolve_sys_user_by_name_async`（姓名三字段 or 匹配）、`_resolve_ticket_detail_url_by_ticket_no_async`（工单 URL 缓存语义对齐）、`_send_push_messages_async`（推送配置查询走 async DAO，MessageHandler 同步外发经 run_in_threadpool 桥接）；
- **发送层**：`send_feishu_card_messages_async`、`_send_feishu_text_messages_async`、`_send_feishu_text_messages_with_details_async`（message_id 缺失防御层逐行对齐）、`send_feishu_thread_reply_async`；
- **用户查询**：`query_feishu_user_by_email_async`、`query_feishu_user_by_open_id_async`（异常捕获返回 None 语义一致）；
- **collect 层**：`_collect_person_overdue_data_async`（飞书数据源走批6 async 查询链）、`_collect_person_overdue_data_from_local_async`（工单全量与用户查询 select 化）、`_resolve_bitable_reminder_detail_url_async`；
- **门面层**：`preview_person_overdue_statistics_async`、`run_person_overdue_reminder_async`（skip/降级分支与同步版逐字对齐）。

另有 `TicketSyncNotificationJobService` 门面 2 个 async 方法（`preview_person_reminder_services_async`、`run_person_reminder_services_async`）。

## 保留同步的链路（阶段性决策）

- `run_ticket_summary_report`（工单日报）：其 `_collect_ticket_summary` 树尚未迁移，留待下批，接口仍走线程池；
- Celery 定时任务的人维度催办：继续用同步版，行为不变；
- 群推手动发送、`sync/external` 外部推送入口：依赖同步大编排，维持线程池兜底。

## 验证结果

- 全量 pytest 与基线失败集合逐项一致（24 failed / 6 errors 均为存量），测试零适配；
- ruff 598 条与改造前逐条一致（修复 1 处新增 E501），零新增；
- SQLite 端到端冒烟 8 项：preview/run 参数校验路径、未启用 skip、飞书凭证缺失 skip、推送渠道缺失 skip、local 数据源统计（含超时阈值语义确认：配置保存链将 0 归一化为默认 30 分钟，既有行为）、推送配置不存在分支、假凭证下飞书用户查询异常捕获与文本消息发送抛错——**并与同步版同配置做了行为对照，500 异常语义完全一致，确认为既有行为而非本批引入**；协程泄漏告警清零。

## 注意事项

- 假飞书凭证 + `feishu_app` 发送模式下，人员催办执行会在发送阶段报"飞书接口调用失败"（HTTP 500 转译），与改造前同步版行为一致；配置真实凭证后即正常。
- 人员催办配置的 `thresholdMinutes` 保存时 0 会被归一化为默认值 30，为配置保存链既有行为。
