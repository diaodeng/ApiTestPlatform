# 2026-10-16 工单同步统一延后后处理（remote_pull 并轨）

## 变更背景

工单四个入库场景（外部推送 `external_sync`、多维表格主动拉取 `bitable_pull`、远端拉取 `remote_pull`、手动创建 `manual_create`）此前只有 `remote_pull` 仍走 `sync_external_ticket` 的内联 AI/自动化尾部，其余三个场景均已改为"快速入库 + 延后后处理"。这导致同一组后处理步骤（AI 统一提取、标题、翻译、AI 分类、自动化、向量刷新、群推送收敛）存在两份近似复制的实现，且已出现行为漂移（延后版会刷新 `log_pull_hints`，内联版不会）。

## 变更内容

- `TicketSyncService.sync_external_ticket` 移除 `defer_post_process` 双模式参数，主链路收敛为纯数据交付语义：外部字段映射、自动化关注范围判定、外部规则工单类型分类、upsert 入库、版本校验、排查过程/远端评论入库、同步元数据落库。内联的 AI 提取/标题总结/翻译/分类/自动化/向量刷新/群推送尾部整体删除。
- `TicketRemoteSyncService.sync_remote_pending_tickets` 在远端拉取入库成功后投递延后后处理（Celery 优先，不可用降级本地后台线程），与外部推送、主动拉取链路完全同构。ack 回执只代表"数据已交付"，不再等待 AI/自动化完成。
- `TicketSyncPostProcessService` 删除仅被旧内联尾部使用的两个死方法 `resolve_translate_enabled_by_scene`、`should_run_automation_by_config`。
- 对应更新测试：主链路不再内联执行 AI 步骤的新增断言测试、remote_pull 延后投递回归测试。

## 对各链路的影响

| 链路 | 变化 |
|---|---|
| 外部推送 external_sync | 无行为变化（原本就走延后路径） |
| 多维表格主动拉取 bitable_pull | 无行为变化（原本就走延后路径） |
| 远端拉取 remote_pull | AI/自动化从"入库调用内同步执行"改为"入库后异步延后执行"；拉取批次整体耗时下降，ack 语义对齐外部推送 |
| 手动创建 manual_create | 无行为变化（本就不走 upsert 主链路） |
| 飞书表格数据拉取链路 | 不受影响 |

## 注意事项

- 远端拉取场景开关（`translateOnRemotePull`、`autoIdentifyOnRemotePull`、`autoLogPullOnRemotePull`、`autoAiAnalysisOnRemotePull`）的判定位置从主链路内联尾部移到延后编排，开关语义与取值不变。
- 远端拉取的评论入库（`stepReason` 与远端评论）仍保留在主链路同步段，属数据交付语义，幂等键不变。
