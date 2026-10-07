# 2026-10-07 工单基础信息群推送与 AI/日志状态解耦、日志拉取失败收敛

## 背景

生产工单 INC00002088727（多维表格拉取，revision=2）未发送工单基础信息群消息。排查结论：

1. 自动化链路创建日志拉取成功时把工单 `sync_state.automation.steps.ai_analysis` 标记为 `queued`（via=log_pull_auto_ai，等待日志拉取成功后由拉取链路提交 AI 任务）；但自动 AI 只在日志拉取**成功**后才真正创建任务，失败路径此前不做任何收敛。该单日志拉取于 2026-10-07 10:56 轮询外部平台超时失败，AI 任务从未创建（`ticket_ai_analysis_task` 0 条），步骤永久停在 queued。
2. 工单基础信息自动群推送复用了 `publish_ready` 闸门（"对外发布时序"设计，2026-06-10 成文：内网 pending 拉取是第一消费方，群推送是第二消费方）。`resolve_ai_pending_state` 把 queued 步骤判为"AI 处理中"→ `publish_status=processing_ai` → 推送被"AI分析处理中，暂不推送"无限期拦截；pending 拉取自愈 `can_recover_publish_state` 走同一判定同样拒绝恢复，内网拉取一并被阻塞。
3. 排除其他闸门：范围判定命中（POS-管理端）、`groupPush.enabled=true`、`sendAfterBitablePull=true`、`autoPushCondition` 状态已流转到 `processing_two`（"2. 1.5线处理"）满足白名单、`group_push_sent_once=false`。

## 变更内容

### 1. 工单基础信息自动群推送与 AI/日志状态解耦（核心）

`server/modules/ticket/service/sync/ticket_sync_group_push_service.py`：

- `finalize_publish_state_after_post_process`：AI 处理中时发布状态照旧置 `processing_ai`（内网 pending 拉取语义保留），但**删除提前 return**，继续走范围 → 场景开关 → 推送判定。入库满足条件即推送，不再等 AI 终态。
- `send_auto_group_message_once`：删除 `is_publish_ready` 闸门分支（"同步数据未发布就绪"）。`publish_ready` 从此只服务内网 pending 拉取。
- `send_group_message_for_ai_reply`：删除同语义 publish 就绪前置检查，与主链对齐。
- `finalize_sync_after_ai` 保持不变：AI 终态后的补发对新工单自然变为 no-op（入库时已发、`group_push_sent_once=true`），对历史卡住工单仍有效。

影响：推送时机从"AI 终态后"提前到"入库后处理完成时"（标题/翻译由后处理前段的同步链轻量 AI 内联完成，内容不变）；AI 终态回调多提供一次自然重试（入库时发送失败不标记去重）；AI 结果回帖的锚点更早建立。

### 2. 日志拉取失败路径收敛（四重前置条件）

新增 `server/modules/ticket/service/log_pull/ticket_log_pull_ai_convergence_service.py`（`TicketLogPullAiConvergenceService.converge_after_pull_failure`），在拉取记录到达失败终态后按四重前置条件收敛，任何条件不满足直接跳过：

1. 失败记录本身 `pull_source=automation` 且 `command_content._automation.autoAiEnabled=true`（手动拉取失败绝不收敛）；
2. 工单 `ai_analysis` 步骤为 `queued` 且 `detail.via=log_pull_auto_ai`（已提交/已终态不碰）;
3. 工单无活动 AI 任务（created/running）——自动拉取已成功并触发 AI 时不收敛；
4. 工单无其他进行中的自动化拉取记录（同工单多条自动化拉取并存时，任一条失败不收敛）。

收敛动作：`log_pull` 步骤置 failed（修复其永久卡 submitted）、`ai_analysis` 步骤置 failed（注明"日志拉取失败，自动AI未触发"）、发布状态从 `processing_ai` 恢复 ready 并清空过期 `ai_task_status=pending`。不取消任何进行中的拉取记录，也不降级触发无日志 AI（保持可手动分析）。

接入点（`server/modules/ticket/service/log_pull/ticket_log_pull_service.py`，3 处覆盖全部失败路径）：新增 `_maybe_converge_auto_ai_after_failure` 钩子，接入 `_fail_record`（自动覆盖轮询超时、外部平台失败、内容超限、重启清理等 5 个调用方及未来新增）、`_process_submit` 提交异常兜底、`_process_download` 下载/归档异常兜底；收敛自身异常只记日志回滚，绝不影响拉取主链路。

### 3. `mark_automation_step` 下沉到 util（打破循环依赖）

- 新增 `server/modules/ticket/util/sync_state_util.py`（`SyncStateUtil.mark_automation_step` + `_json_safe_value`，含 datetime/date ISO 转换语义），从 `TicketSyncAutomationService` 原样下沉；
- `ticket_sync_automation_service.py` 删除原方法，22 处调用点改为 `SyncStateUtil.mark_automation_step`。原因：log_pull 收敛链路需要复用该纯函数，而自动化服务模块级依赖 log_pull 服务，log_pull 反向导入会成环；纯 dict 变更按依赖方向落入 util。

## 验证

- 新增 `server/tests/test_ticket_sync_group_push_decouple.py` 14 用例：AI pending 时 finalize 仍推送且发布状态保持 processing_ai、publish_ready=false 时正常发送并标记去重、回帖补发不再检查 publish_ready、收敛四重前置条件逐项验证（手动来源/无自动AI意图/非 queued/非 log_pull_auto_ai via/AI 任务活动/其他存活自动记录均不收敛）、全部满足时步骤置 failed 且发布恢复 ready、钩子异常不影响 `_fail_record` 主流程、`SyncStateUtil.mark_automation_step` 语义；
- 存量测试引用同步更新：`test_ticket_sync_automation_reuse.py`（3 处 monkeypatch 目标）、`test_ticket_sync_ai_extract_safety.py`（1 处直调）改指 `SyncStateUtil`；
- 工单域全量子集回归：`pytest tests/ -k "ticket or log or sync or group_push or automation"` → 549 passed / 0 failed（test_post_async 的 6 个组合运行 sqlalchemy error 为存量基线，改动前后一致，单跑通过）；
- `uv run ruff check`：改动文件全部通过（modules/ticket 其余 36 个存量问题与本次无关）。

## 遗留

- 存量卡住工单（如 INC00002088727）：上线后在详情页手动提交一次 AI 分析即可解卡并补推，或按工单号手动补发群消息（后者不解除内网拉取阻塞）；按设计不添加运行时自愈。
- 生产 `aiResultFollowUp.noAnchorStrategy=skip` 维持不变。
