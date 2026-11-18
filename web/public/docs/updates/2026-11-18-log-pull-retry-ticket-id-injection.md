# 2026-11-18 日志拉取重试参数恢复修复

## 背景

工单 INC00002283938 中自动拉取的日志拉取记录（status=failed）点击「重新拉取」时报错：**当前记录缺少可重新拉取的原始参数**（接口 `/ticket/log-pulls/{id}/retry`，code 601）。

## 根因

参数实际都已保存（`command_content` JSON 完整），真正失败点在参数恢复后的 Pydantic 模型校验：

1. 重试时 `_build_retry_payload` 从记录行 + `command_content` 恢复 payload，再经 `TicketLogPullCreateModel.model_validate` 校验，失败即报"缺少可重新拉取的原始参数"。
2. 该记录是自动化创建的（`autoAiEnabled=true`），但 `_build_retry_payload` 组装 payload 时**没有写入 `ticketId`**——原工单 ID 是在重试成功后才单独传给创建方法，校验那一刻 payload 里 `ticket_id=None`。
3. 命中模型校验器规则「未关联工单时不能启用自动AI分析」→ 校验失败 → 误报参数缺失。

首次提交链路校验时 `ticketId` 已就位所以能过，重试链路校验时还没注入，两链路校验口径不一致导致该缺陷。

## 变更

- `_build_retry_payload`：组装 payload 时注入 `record.ticket_id`，重试延续原工单，校验口径与首次提交一致；方法签名改为返回 `(payload, error_reason)` 元组。
- 同步/异步两个重试方法：校验失败时把真实原因拼进链路日志与响应消息（如"……：未关联工单时不能启用自动AI分析"），不再用笼统文案掩盖根因。
- 测试：`test_ticket_log_pull_retry_guard.py` 适配新签名，新增回归测试 `test_build_retry_payload_injects_ticket_id_for_auto_ai_record`（直接复现 INC00002283938 的数据形态）。
- 文档：`web/public/docs/ticket_log_pull.md` 补充重新拉取的行为说明。

## 涉及文件

- `server/modules/ticket/service/log_pull/ticket_log_pull_service.py`
- `server/tests/test_ticket_log_pull_retry_guard.py`
- `web/public/docs/ticket_log_pull.md`

## 验证

- `pytest tests/test_ticket_log_pull_retry_guard.py`：14 个用例全过（含新增回归）。
- `ruff check`：改动文件无告警。
- 生产数据只读复现：用 INC00002283938 记录真实字段复刻 `_build_retry_payload` 全流程，修复前 `model_validate` 抛"未关联工单时不能启用自动AI分析"，与线上行为吻合。

## 部署

仅服务端重启生效，无 SQL、无需重打包 Agent。
