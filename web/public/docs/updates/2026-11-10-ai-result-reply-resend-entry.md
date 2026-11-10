# AI结果回帖手动补发前端入口

日期：2026-11-10。服务端重启 + 前端重建 dist 生效，无库表变更。

## 背景

后端补发能力 2026-09 阶段二已建成（`resend_result_reply_services` + `POST /ticket/{id}/ai-analysis/tasks/{task_id}/reply-resend`），但前端全库无调用入口，用户无法操作。本次补齐前端接线。

2026-11-10 上午的实际场景：AI 分析成功但回帖失败（飞书卡片 2.0 不兼容元素报错 230099，见另篇记录），任务停在"已成功但未回帖"状态——正是该功能覆盖的场景。

## 改动内容

### 后端（1 处小改）

- `ticket_vo.py` `TicketAiAnalysisTaskModel` 加 `result_replied_at` 字段（datetime，camel 别名 `resultRepliedAt`）。
- 任务列表 DAO 无 defer 该列，`CamelCaseUtil.transform_result` 自动带出，服务层 `_attach_task_version_labels` 透传 dict 键，无需额外代码。

### 前端

- `ticket.js`：新增 `resendTicketAiResultReply(ticketId, taskId)` API 封装。
- `TicketDetailWithList.vue` AI任务历史弹窗：
  - 操作列加「补发回帖」按钮（`canResendAiReply`：status ∈ success/failed 且 `resultRepliedAt` 为空时显示，权限 `ticket:ai:analysis:run`）；操作列宽 180→230。
  - `resendAiResultReply`：确认弹窗（提示不重新执行分析）→ 调接口 → is_success=false 显示后端 message → 成功提示并刷新任务列表（刷新后按钮随 resultRepliedAt 消失）。
  - loading 态 `aiReplyResendLoading`（行级复用全局 ref，与重试/取消同模式）。

### 幂等语义（沿用后端既有设计）

- 任务级幂等保留：已回帖任务后端拒绝（`result_replied_at` 条件更新并发安全）。
- 补发跳过回帖总开关/sendOn 时机/工单级 oncePerTicket（明确手动意图）；保留无锚点策略判定。

## 验证

- ruff 通过；`test_ticket_ai_result_follow_up` + `test_ticket_read_service` 49 passed + 12 subtests。
- `npm run build:prod` 构建通过（49.67s）。
- 待真机验证：任务历史按钮显隐、补发成功后按钮消失、失败任务补发（失败卡片形态）。

## 文档

- 用户说明：`ticket_ai_analysis.md` 新增"AI 结果回帖补发"章节。
- history.md 已登记。
