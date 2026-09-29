# 2026-09-30 阶段3c-4批8：工单日报与群消息推送全链异步化

## 变更范围

本批完成通知域最后两条手动链路的异步化：工单汇总统计通知（日报）与按工单手动群消息推送。至此通知域手动触发的接口全部直 await，仅剩 Celery 定时任务路径与 `remote_sync` 大编排保留同步实现。

## 接口行为变化

| 接口 | 变化 |
| --- | --- |
| `POST /ticket/sync/notify/summary/run` | 从线程池桥接改为直 await（统计走 async，AI 解读经桥接） |
| `POST /ticket/sync/notify/group/send-by-ticket` | 从线程池桥接改为直 await（mention 解析与飞书消息发送 async 链） |

请求与响应契约不变。

## 新增异步主方法（13 个）

### TicketGroupPushAnchorDao（2）
- `insert_anchors_async`：锚点批量写入（去重语义一致），提交仍由调用方事务边界统一处理；
- `trim_anchors_by_ticket_id_async`：按保留上限裁剪锚点（Core delete 语句）。

### TicketSyncNotifyService（8）
- `_resolve_ticket_person_email_async`：人员邮箱解析（原始载荷纯内存提取 + 用户查询 async 兜底）；
- `_resolve_group_mention_open_ids_async`：@ 人 open_id 解析（飞书用户查询走 async，含缓存）；
- `send_group_message_for_ticket_async`：群消息全链（渠道分派/模板渲染/mention/发送）；
- `_collect_ticket_summary_from_local_async` / `_collect_ticket_summary_from_bitable_async` / `_collect_ticket_summary_async`：日报统计两分支与分派；
- `_build_summary_ai_text_async`：AI 解读——Provider/Prompt 同步 DAO 与 `_call_model_api`（同步 httpx）统一经 `run_in_threadpool` 桥接，桥接内用独立同步会话读 ORM；
- `run_ticket_summary_report_async`：日报门面（skip/降级分支逐字对齐）。

### 门面（2）
- `TicketSyncGroupPushService.send_group_push_by_ticket_no_services_async`（去重状态/锚点/元数据回写走 async DAO，事务边界与同步版一致）；
- `TicketSyncNotificationJobService.run_summary_report_services_async`。

## 保留同步的链路（阶段性决策）

- Celery 定时任务（人员催办/日报/远端拉取等）继续走同步版；
- `sync/external` 外部推送入口与 `remote_sync`：依赖 `sync_external_ticket` 同步大编排，维持线程池兜底。

## 验证结果

- 全量 pytest 与基线失败集合逐项一致（24 failed / 6 errors 均为存量），测试零适配；
- ruff 598 条与改造前逐条一致（修复 I001 + E501 各 1 处），零新增；
- SQLite 端到端冒烟：日报 skip 路径、local 统计全链（totalCount=1 与 sync 版同配置对照一致）、群推 skip/全链（pushSuccessCount=0 时去重状态不更新、锚点不写入的语义符合同步版）、工单不存在报错路径；协程泄漏告警清零。

## 注意事项

- 群推/日报在假飞书凭证 + 应用渠道下发送计 0（渠道级异常捕获），与同步版行为一致；
- AI 解读仅在 `aiEnabled=true` 且配置了 Provider/Prompt 时桥接调用，失败降级为"AI处理失败"文案，不影响统计与发送主链。
