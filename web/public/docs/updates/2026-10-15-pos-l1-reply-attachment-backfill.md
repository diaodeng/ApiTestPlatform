# 2026-10-15 POS 工单一线回复评论与答复附件补录

## 背景

生产同步配置中字段映射已配全（`(IT) L1 Response -> l1Response`、`(RD)答复附件 -> replyAttachments`、`(IT)工单附件 -> ticketAttachments`），但存量工单同步时这些映射尚未配置，且多维表格记录快照未变化时主动拉取会按快照跳过（`snapshot_not_changed`），导致存量工单缺少一线回复评论和附件元信息。

## 为什么不走全量 forceSync

`bitable_pull` 场景在生产配置中开启了：

- `autoIdentifyOnBitablePull / autoLogPullOnBitablePull / autoAiAnalysisOnBitablePull = true`
- `groupPush.sendAfterBitablePull = true`

全量强制重拉 5500+ 条会批量触发自动日志拉取、AI 分析和群消息，风险过高。改用**定向补录脚本**：只读拉取表格数据，直接复用评论同步服务（幂等键与正式链路一致）和附件合并写入，不触发任何自动化。

## 补录口径

- 范围：多维表格"系统模块"为 POS 系列（单选选项含 POS 的 17 个选项）、登记时间 ≥ 2026-05-01 的记录（表格按"更新时间"拉取会混入近期被编辑的老工单，按登记时间字段精确过滤掉 3171 条）；
- 一线回复评论：表格 `(IT) L1 Response` 非空且本地工单无 `source_field='l1Response'` 评论时，复用 `TicketSyncCommentService.sync_step_reason_comments` 幂等入库（与正式链路同一幂等键，重复执行安全）；
- 附件元信息：`(RD)答复附件`/`(IT)工单附件` 非空且 `extra_data.bitable_attachments` 缺对应键时合并写入，不覆盖已有键；
- 不修改工单主表字段，不触发识别/日志拉取/AI分析/群推送。

## 执行结果（2026-10-15 20:00，生产库）

| 项 | 数量 |
|---|---|
| 拉取 POS 记录 | 5515 条 |
| 按登记时间过滤老工单 | 3171 条 |
| 一线回复评论补录 | 1835 条（`l1Response` 评论总数 129 → 1965） |
| 附件元信息补录 | 2167 组（答复附件/工单附件，含附件工单 315 → 1840） |
| 已存在跳过 | 评论 92、附件 190 |
| 表格 L1 为空 | 360 条 |
| 工单号为空的表格记录 | 62 条（未处理） |
| 失败 | 0 |

## 验证

- 评论正文末尾带【一线回复】标识，`attachments.sourceFieldLabel = 一线回复`；
- 附件 JSON 结构正确（`bitable_attachments.replyAttachments[].fileToken/name`）；
- 附件展示链接为实时换链机制，无需补链接。

## 注意事项

- 表格中 62 条记录工单号为空，属多维表格数据本身缺失，如需补齐请在表格侧补工单号后重跑；
- 后续新增工单由日常主动拉取（定时任务）自动覆盖，无需再次补录。
