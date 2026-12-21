---
title: 工单外部同步与内网拉取流程
type: flow
source_type: code
entry_points:
  - type: http
    method: POST
    path: /ticket/sync/external
    trigger: 外部工单系统推送工单，或内网系统将拉取到的工单再次入站
  - type: http
    method: GET
    path: /ticket/sync/pending
    trigger: 内网消费方按 consumer 拉取当前未交付版本的工单
  - type: http
    method: POST
    path: /ticket/sync/ack
    trigger: 消费方可选回写处理结果
  - type: background
    method: lark_oapi.ws
    path: im.message.receive_v1
    trigger: 飞书官方 SDK 长连接接收群消息事件
  - type: http
    method: POST
    path: /ticket/sync/automation/manual-run
    trigger: 按工单号手动模拟多维表格拉取或重放本地工单快照自动化
created: 2026-05-31
updated: 2026-10-07
---

# 工单外部同步与内网拉取流程

该流程描述双环境部署下的工单同步链路：公网环境可作为外部工单入口，内网环境按消费方拉取未交付版本；是否已经被拉取不再依赖单一布尔值，而是按工单版本和消费方分别跟踪。

2026-07-31 起，字段识别后、入库 payload 构建前会读取外部接口字段执行工单类型映射。规则命中写入类型、规则 ID 和审计元数据；人工分类不覆盖，未命中才允许后续 AI 分类。

```mermaid
sequenceDiagram
  participant E as 外部工单系统
  participant G as 同步接口
  participant S as 工单同步服务
  participant DS as 同步交付服务
  participant D as 工单与同步元数据
  participant I as 内网消费系统
  participant A as 自动化链路

  E->>G: POST /ticket/sync/external
  G->>S: 按 ticketNo 创建或更新工单
  S->>D: 写入 external_sync.revision 与来源信息
  S->>A: 按配置执行识别/相似工单/日志/AI
  I->>G: GET /ticket/sync/pending?consumer=inner-system
  G->>DS: 查询当前 consumer 未交付 revision
  DS->>D: 写入 pulled 租约、batch_id、last_pulled_at
  DS-->>I: 返回当前批次工单
  I->>G: POST /ticket/sync/ack
  G->>DS: 回写处理结果
  DS->>D: 成功回执推进 delivered_revision
```

## 入口信息

| 类型 | 方法 | 路径 | 触发条件 |
|---|---|---|---|
| http | POST | `/ticket/sync/external` | 外部系统推送工单，或内部系统把拉到的工单重新入站 |
| http | GET | `/ticket/sync/pending` | 内网消费方按 `consumer` 拉取当前未交付版本 |
| http | POST | `/ticket/sync/ack` | 内网消费方需要可选回写本批次处理结果 |
| http | POST | `/ticket/sync/automation/manual-run` | 按工单号手动模拟多维表格拉取或重放本地工单快照自动化 |

## 详细步骤

| 步骤 | 说明 |
|---|---|
| 1 | 外部系统调用 `POST /ticket/sync/external`，`TicketExternalSyncRequestService` 读取 JSON 或表单请求体并归一化字段；必填 `ticketNo`、`description`、`internalPriority`、`ticketVender`、`ticketModle`、`createTime`、`reporterName`，`title` 允许缺省。 |
| 2 | `TicketSyncService.sync_external_ticket` 以 `ticketNo` 为幂等键创建或更新工单，入库 payload 由 `TicketSyncPayloadService.build_upsert_payload` 构造，并在 `extra_data.external_sync` 中递增 `revision`。 |
| 3 | `TicketSyncPayloadService` 统一维护入库同步元数据：来源系统、来源记录 ID、远端 source revision、外部原始创建时间（`externalCreateTime`）、最近导入时间、自动化执行状态、项目/模块文本兜底和 `log_pull_hints`；外部创建时间同时归一化写入 `Ticket.submit_time`，工单列表只读取主表提交时间，不读取 JSON 时间。消费者交付状态由 `TicketSyncDeliveryService` 更新。 |
| 4 | 主链路会先完成工单入库并快速返回；入库后先写 `publish_ready=false`、`publish_status=processing_ai`（仅约束内网 pending 拉取交付时序），AI翻译、AI标题总结、自动化与群推送由 `TicketSyncPostProcessService` 投递 Celery 或回退本地后台执行，避免阻塞 `POST /ticket/sync/external` 请求。2026-10-07 起自动群推送与 AI/日志状态解耦：延后后处理完成即按范围→场景开关→推送条件判定并发送，AI 处理中不再延迟推送；AI 终态回调仍会回写发布状态，并对入库时因条件不满足未推送的工单再补发一次（去重标记防重）。 |
| 5 | 字段识别由 `TicketSyncAutomationService.detect_fields` 承接，采用可配置映射和正则规则：项目先按 `ticketVender` 命中 `projectMappings`，未命中再按 `projectCode` 业务码兜底；模块先按 `ticketModle` 命中 `moduleMappings`，未命中再按 `moduleCode` 业务码兜底；不按标题/描述全文匹配项目映射；商家按关键词包含匹配；处理人按完整名称匹配（支持 email）；门店按商家ID+`sap_org_no` 查询配置。项目或模块未匹配本地 HRM 配置时，会保留外部原始文本到工单项目/模块名称字段。已有工单再次同步时，只要本次外部数据携带项目或模块字段，就按本次解析结果覆盖旧归属；解析不到本地 ID 时清空旧 ID 并保留本次外部文本。规则统一存放在 `ticket.sync.automation`。 |
| 5.1 | 外部推送多维表格邮箱补齐由 `TicketExternalBitableEmailService` 承接，并由 `externalSyncBitable.enabled` 控制；同一工单已成功补齐过同一个 `recordId` 时，会根据 `extra_data.external_sync.bitableEmailSync` 跳过重复查询。 |
| 5.1.1 | 飞书多维表格相关配置已收敛到公共配置 `bitableCommon`；外部推送邮箱补齐、按人催办、汇总统计和主动拉取默认继承公共配置，局部配置非空时覆盖。 |
| 5.1.2 | 新增主动拉取链路 `bitablePull`：调度任务按条件查询飞书多维表格记录，由 `TicketBitablePullService` 经 `fieldMappings` 映射成外部同步字段后复用 `POST /ticket/sync/external` 入库；任务参数提供映射时优先于可视化配置；默认时间窗口在飞书 `records/search` filter 中按更新时间字段或创建时间字段大于等于当前时间前 1 小时执行，`createdAfter` 仅用于覆盖窗口下限；嵌套 filter 会在最外层 `children` 追加默认时间窗口并递归补齐内部时间字段空值，扁平 filter 只补齐已有时间字段；分页查询中 `page_size/page_token` 放在 URL 查询参数，`filter/view_id/view_type` 放在请求体，并对重复 `page_token` 熔断，避免飞书返回同一页导致循环拉取。 |
| 5.1.3 | 主动拉取会把 `recordId + snapshotHash` 记录到 `extra_data.bitable_pull`；同一记录内容未变化时跳过，避免周期任务反复制造新 revision。 |
| 5.1.4 | 飞书“查询记录”接口在当前环境中可能只返回 `record_id`；服务会继续按缺失记录的 `record_id` 调用 `records/batch_get(with_shared_url=true)` 批量补齐 `shared_url`，主动拉取和按人催办统一透传该真实详情地址，不再直接拼接页面 URL。 |
| 5.1.5 | 主动拉取配置页的字段预览优先读取飞书字段元数据，不使用运行时 `filterFormula/createdAfter`；字段元数据不可用时才回退到不带过滤条件的样例记录推断字段，避免最近时间窗口无记录导致字段下拉为空。 |
| 5.1.6 | 主动拉取定时任务没有登录用户时，会使用完整系统用户上下文投递延后后处理 Celery：`permissions=[]`、`roles=[]`、`user.userId=0`、`user.userName=system`；延后后处理入口也兼容历史只包含 `user` 的任务载荷。 |
| 5.1.7 | 主动拉取字段映射目标字段会将 `moduleName/module_name/ticketModel/ticket_model` 归一为 `ticketModle`，避免模块别名配置被外部同步必填校验误判为缺失。 |
| 5.1.8 | 主动拉取支持 `forceSync/force_sync`，开启后绕过本地 `recordId + snapshotHash` 跳过逻辑，重新执行入库与延后后处理；该参数不改变飞书查询范围，历史记录仍需通过 `createdAfter/filterFormula/viewId` 查到。 |
| 5.1.9 | 主动拉取映射出的 `ticketVender/ticketModle/internalOwner` 会保存到 `extraData.external_field_mapping`，并同步为 `projectName/moduleName/internalOwnerName` 给入库识别使用；主动拉取 `automation.autoTranslate` 优先于全局 `autoTranslateOnSync`。 |
| 5.1.10 | 主动拉取转换模型时会执行专用字段兜底：`ticketAssigneeName/assigneeName` 等别名会归一为当前处理人，并写入顶层模型和 `extraData.external_field_mapping`；优先级补齐规则已收敛为外部推送、主动拉取和远端拉取共用能力。 |
| 5.1.10.1 | 2026-07-21 起，外部推送、主动拉取和远端拉取统一使用优先级成对补齐规则：`Level 0/Level A/Level B/Level C/Level D` 分别转换为 `P0/P1/P2/P3/P4`；只有一侧为空时补齐缺失侧，双方都有值时各自保留。 |
| 5.1.11 | 主动拉取记录级必填校验直接使用“外部工单字段模型”中 `required=true` 的字段；字段不全时 `_build_bitable_pull_sync_object` 返回空，任务汇总计入 `failedCount`，不会进入 `sync_external_ticket`，因此不会入库或自动发群消息。 |
| 5.1.12 | 主动拉取识别飞书长文本富文本片段数组，按片段顺序拼接并保留 `"\n"` 为真实换行；空文本片段自然忽略，不再把换行或空片段 JSON 化为普通文本，保证描述格式和 `stepReason` 评论日期行分割不丢失。 |
| 5.1.13 | 2026-07-21 起，主动拉取人员字段转换会记录 `飞书多维表格主动拉取人员字段映射` 日志，展示 `reporterName/reporterEmail/currentAssignee/internalOwner` 等目标字段对应的多维源字段和脱敏邮箱；群推送 @ 解析会记录邮箱来源，并在候选姓名与邮箱查询到的飞书用户名不一致时输出 `群推送人员邮箱疑似错配`。2026-07-26 起，群推送邮箱解析新增从 `raw_payload.fields` 中按姓名匹配飞书人员对象提取邮箱的兜底层级，解决 bitable_pull 场景下 email 未映射到 external_field_mapping 且系统无对应用户时 @mention 为空的问题。 |
| 6 | 内网消费方调用 `GET /ticket/sync/pending` 时，控制器直接调用 `TicketSyncDeliveryService.pull_pending_tickets`，优先拿到 `external_sync.revision > consumers.{consumer}.delivered_revision` 且 `publish_ready=true` 的工单；若候选工单卡在 `processing_ai` 但没有活动 AI 任务，会先自动恢复发布状态再返回。 |
| 5.1.14 | 2026-10-05 起，外部人员（报告人/当前处理人/内部负责人）经映射或邮箱匹配到本地用户后，显示名统一取 `nick_name or user_name`（昵称优先，登录名如 panda 仅作兜底），三处解析函数（`resolve_assignee_by_external_value`/`resolve_external_person_by_mapping_or_email`/`resolve_remote_assignee_by_email_or_name`）共 9 个返回点保持一致；未命中本地用户时保留外部原始文本。 |
| 5.1.15 | 2026-10-05 起，`TicketExternalBitableEmailService.enrich_person_emails` 的幂等跳过条件从"同 recordId 已成功"升级为"同 recordId 且人员未变化"：`detect_person_change` 对比本次载荷（raw_payload 驼峰/下划线双键 + external_field_mapping）与存量工单映射快照的 `reporterName/currentAssigneeName/internalOwner` 姓名，姓名一致且本次载荷显式携带邮箱时再比邮箱；本次载荷无该人员信号时跳过该键判断，避免误触发重查。判定跳过时 `reuse_existing_emails` 把存量已补齐邮箱回填到本次载荷，保证重复拉取 `detect_fields` 邮箱匹配与首次入库同口径（修复同人员重复拉取显示名在昵称/登录名间漂移，如生产 INC00002081089 显示 panda 与 INC00002076832 显示 熊杰 的差异）；检测到人员变化时重新查询多维表格补齐新邮箱，处理人 ID 与显示名一起切换到新人员（修复"ID 是旧人、显示名是新人"错位）。 |
| 7 | 内网将远端 pending 工单转换为本地入库模型时，会优先读取 `moduleName/module_name`，并兼容 `ticketModle/ticketModel/ticket_model` 与 `extraData.external_field_mapping.ticketModle`，避免模块文本在跨环境二次同步时丢失。 |
| 7.1 | 远端拉取入库不会复用公网项目/模块/用户 ID，但已有本地工单会同步远端最新项目/模块文本并清空旧本地 ID；状态会使用内网本地 `statusMappings` 映射远端状态文本，并通过 `assigneeMappings`、邮箱或姓名解析当前处理人、报告人和内部负责人；未命中时保留远端文本。 |
| 7.1.1 | 远端拉取链路由 `TicketRemoteSyncService` 和 `remoteSync.enabled` 控制，不会再次查询公网飞书多维表格；公网补齐后的邮箱会随 pending payload 带到内网，内网只做本地人员解析。该服务负责远端请求头构造、pending payload 转 `TicketExternalSyncUpsertModel`、本地 revision/time 跳过判断和 ack 回写，定时任务不再通过 `TicketSyncService` 转发。 |
| 7.1.1.1 | 2026-09-05 起，远端拉取入库不再强制注入全 False 的任务级 automation；automation 保持 None 后与外部推送/多维表格拉取一致读取 `remote_pull` 场景开关（翻译、自动识别、自动拉日志、自动 AI）。开关默认全关，双环境部署下内网通常保持关闭，自动化结果随 pending 从公网同步；内网显式打开开关后行为与外部推送一致，仍受自动化关注范围约束。2026-10-16 起，远端拉取入库成功后与外部推送/主动拉取一致投递延后后处理执行 AI 与自动化，ack 回执只代表数据已交付。 |
| 7.2 | 外部 `stepReason` 会按 `20260616 人员：` 或 `20260616：` 拆分为同步评论；pending payload 携带同步评论，内网按 `sourceSegmentKey` 幂等写入，保留本地评论不被覆盖。 |
| 8 | pending 返回后，`TicketSyncDeliveryService` 先写入该消费方的 `status=pulled`、`last_revision`、`last_batch_id` 和 `last_pulled_at` 作为租约；成功 ack 后才推进 `delivered_revision`。 |
| 9 | 如果消费方还需要把“已处理”“处理失败”“部分成功”等结果反馈回公网环境，可调用可选接口 `POST /ticket/sync/ack`；控制器直接调用 `TicketSyncDeliveryService.ack_sync_delivery`，只有成功状态会推进 `delivered_revision`，失败状态只记录错误，保留同一 revision 下次重试。 |
| 10 | 同一工单后续只要再次从外部系统同步进入，`revision` 会继续递增，内网消费方下次仍可拉到新的版本；项目、模块、商家日志拉取提示等外部字段变化会随本次入库同步更新，不再沿用旧工单归属。 |
| 11 | 自动群推送采用”仅一次成功发送”标记：`group_push_sent_once=true` 后，即使后续是同工单更新也不会重复自动发群消息；手动发群不受此标记限制。2026-09-07 起，入库时会把本次同步场景持久化到 `extra_data.external_sync.sync_state.sync_scene`；AI 任务终态后的群推送回调（`finalize_sync_after_ai`）读取该真实场景判断场景开关（如多维表格拉取按 `sendAfterBitablePull`），历史工单无该字段时按来源系统推断（`feishu_bitable_pull`→bitable_pull、`manual_create`→manual_create、其余→external_sync），不再硬编码 external_sync；AI 终态同时把自动化步骤 `ai_analysis` 从 queued 收敛为 success/failed/canceled。2026-10-07 起，`send_auto_group_message_once` 与 `send_group_message_for_ai_reply` 不再检查 `publish_ready`（该闸门保留给内网 pending 拉取），群推送只受范围、场景开关、条件表达式、去重与并发锁约束。 |
| 11.3 | 2026-10-07 起，自动化创建的日志拉取记录到达失败终态（提交异常/外部平台失败/轮询超时/内容超限/重启清理，经 `_fail_record` 与 `_process_submit`、`_process_download` 异常兜底）后，由 `TicketLogPullAiConvergenceService.converge_after_pull_failure` 按四重前置条件收敛：记录为 automation 来源且 `_automation.autoAiEnabled=true`、工单 `ai_analysis` 步骤为 queued 且 via=log_pull_auto_ai、无活动 AI 任务、无其他进行中的自动化拉取记录；全部满足时把 `log_pull`/`ai_analysis` 步骤置 failed 并把 `processing_ai` 发布状态恢复 ready（清空过期 `ai_task_status`）。此前失败路径不收敛导致步骤永久 queued，`resolve_ai_pending_state` 判"AI 处理中"，群推送与内网拉取被无限期阻塞（生产 INC00002088727 实证）。不降级触发无日志 AI，不取消任何进行中的拉取记录。 |
| 11.1 | 2026-07-25 起，自动群推送条件改为表达式引擎：`autoPushCondition` 是唯一过滤条件，支持字段比较、成员判断、空值判断、`has()` 函数和逻辑运算；旧的 `autoPushStatuses` 和 `autoSendAfterTime` 已移除。留空表示全部推送。2026-07-27 起，`status` 表示状态编码，新增 `status_name` 表示工作流状态显示名，中文状态条件必须使用 `status_name`。 |
| 11.2 | 2026-09-07 起，`groupPush.aiResultFollowUp` 支持把 AI 分析结果回帖到工单群话题：AI 终态后先按真实场景补发工单信息群消息（未发送过则发送并记录锚点），再把分析结果回帖到锚点表对应话题（按 chatId 去重，工单信息发到几个群就回几个群）；`sendOn` 支持 none（默认不推送）/success/failed/always，取消态永不回帖；幂等判定走 `ticket_ai_analysis_task.result_replied_at` 列——2026-09-11 阶段二起为**抢占式**（发送前条件 UPDATE 占坑并提交，占坑失败即并发已处理、全部群发送失败自动释放占坑允许重试），粒度由 `oncePerTicket` 控制（false 默认任务级：一任务一回；true 工单级：工单回帖成功过一次即不再回，手动 override=on 跳过）；锚点走独立表 `ticket_group_push_anchor`；无锚点时按 `noAnchorStrategy` 处理：skip（默认）记日志跳过防止对历史工单重复发送，send_then_reply 经 `send_group_message_for_ai_reply`（复用自动群推送全套判定，已发送过不重复）补发工单信息建立话题后回帖；手动提交分析可传 `aiResultFollowUp` 三态（follow 跟随全局/on/off）覆盖本次行为；手动补发接口 `POST /ticket/{ticket_id}/ai-analysis/tasks/{task_id}/reply-resend` 对未回帖的终态任务直接读取持久化结果补发（强制 enabled+sendOn=always+override=on，拒绝已回帖任务，结果写工单事件）。迁移历史：2026-09-10 前锚点/幂等存 `sync_state` JSON 被白名单重建静默擦除（生产 INC00001934853/R 定位根因），09-10 白名单补齐止血，09-11 拆表根治（DDL `sql/20260911_ticket_group_push_anchor.sql` + 回填 `scripts/migrate_group_push_anchor.py`）。消息形态：2026-09-11 起回帖模板留空（内置默认）时按 `aiResultFollowUp.messageStyle` 决定（card 默认 / text），card 发**飞书交互卡片**（`TicketAiResultReplyCardService` 构造，成功绿头、失败红头），text 发默认纯文本模板；配置了自定义 `template` 的始终走纯文本。卡片区块由 `aiResultFollowUp.cardFields` 白名单控制（`CARD_FIELD_KEYS` 九项：ticket_info/analysis_summary/root_cause/fix_suggestion/evidence/risk_items/next_steps/confidence/ticket_link，留空全量、无效回退全量、字段配置但载荷为空不渲染、失败原因区块保留）。`send_feishu_thread_reply` 新增可选 `card` 参数按 `msg_type=interactive` 回帖，不传保持纯文本。 |
| 12 | 飞书话题评论同步由 `ticket.sync.automation.messageSync` 控制，默认关闭；公网 webhook 由 `feishuEventEnabled` 控制并继续通过 `POST /ticket/webhook/feishu/message` 接收飞书消息事件；无公网长连接由 `feishuWsEnabled` 控制，服务启动时通过 `lark_oapi` 的 `lark.ws.Client` 监听 `im.message.receive_v1`。两种入站方式都按 `message_id` 生成评论幂等键写入 `ticket_comment`，并可按配置追加写回多维表格排查过程字段；入站发送人会优先用 `sender.open_id` 查询飞书用户详情并写入用户名，避免把 `open_id/union_id` 直接展示给用户；正文中的 `@_user_1` 会按 `mentions` 替换为 `@用户名`，并在 `attachments.content_segments` 保留人员 ID，供写回多维表格或飞书群时恢复真实 @。 |
| 13 | 群推送应用发送成功后会把飞书 `messageId/rootId/threadId/chatId` 写入独立表 `ticket_group_push_anchor`（2026-09-11 拆表；此前存 `extra_data.external_sync.sync_state.group_push_message_refs`，被 build_meta 白名单重建静默擦除导致回帖丢失），单工单保留最近 20 条，`message_id` 唯一约束去重；后续飞书事件优先按这些锚点索引匹配工单（`TicketGroupPushAnchorDao.match_ticket_ids_by_message_values`，替代全表扫描），历史无锚点消息回退从文本识别工单号。 |
| 14 | 为避免“飞书评论写回多维表格后又被主动拉取”造成重复评论，评论同步会同时使用 `source_segment_key` 与 `source_content_hash` 去重；同一工单同一内容哈希已存在时跳过新增。 |
| 15 | 2026-10-12 起长连接监听改为三级架构：`TicketFeishuEventListenerService` 的 SDK 回调只做"转事件体+入队"两步纯内存操作；`TicketFeishuEventDispatchService` 在独立常驻事件循环线程里有界队列（1000，满时丢最旧并告警）异步消费，逐条独立 AsyncSession 调用 `handle_feishu_message_event_async`；看门狗守护线程（60s 巡检）检测监听线程/派发协程死亡自动拉起，并注册 SDK `on_reconnecting/on_reconnected` 钩子落日志。旧实现回调内同步执行 DB 与多次飞书外呼会阻塞 SDK 事件循环导致心跳超时断链，且线程死亡后消息静默丢失直到进程重启。新增 `reconcile` 入站通道：只受 `messageSync.enabled` 总开关与群白名单约束，不受 ws/webhook 开关控制。当前 SDK 只提供 `start()`，应用关闭时仍只标记停止。 |
| 15.1 | 2026-10-12 起，长连接漏消息由 `TicketFeishuMessageReconcileService` 对账兜底：定时任务 `reconcile_feishu_chat_messages` 按时间窗（`reconcileLookbackMinutes`，默认 120 分钟，上限 1440）调用 `im/v1/messages` 拉取 `reconcileChatIds`（留空回退 `allowedChatIds`）配置群的群历史消息，list 接口消息结构转换为事件体等价结构后按 `message_id` 幂等比对，缺失消息以 `inbound_channel="reconcile"` 走主链路补录；对账范围始终被 `allowedChatIds` 白名单二次过滤，单群单次上限 2000 条。`TicketSyncNotifyService.list_chat_messages_async` 为其提供异步分页外发。 |
| 15.2 | 2026-10-13 起，`TicketFeishuEventDispatchService` 消费循环使用**专属异步引擎与会话工厂**（`start_consumer` 内调 `config.database.build_async_engine` 创建，禁止复用全局 `async_engine`/`AsyncSessionLocal`）。背景：aiomysql 连接与创建它的事件循环绑定，派发循环复用全局池时 pre-ping 阶段抛 `Task got Future attached to a different loop`，所有消息事件入库失败（生产 2026-10-13 实锤）。凡在独立事件循环线程中访问数据库的子系统都必须创建专属引擎，回归测试 `server/tests/test_ticket_feishu_event_dispatch_engine.py` 防腐化。另：SDK 事件处理器已注册 `register_p2_im_message_reaction_created_v1`（`_handle_reaction_event` 仅记 debug 日志不参与业务），消除飞书侧订阅表情回复事件时 SDK "processor not found" 持续报错。 |
| 15.3 | 2026-10-16 起，SDK 事件处理器追加注册 `register_p2_im_message_message_read_v1`（`_handle_message_read_event` 仅记 debug 日志不参与业务），消除飞书侧订阅消息已读回执事件时 SDK "processor not found" 持续报错（与 15.2 表情回复事件同类问题：飞书侧订阅了事件但本地无处理器，SDK 按 ERROR 级刷日志，与消息评论同步无关）。 |
| 16 | 人员催办预览、人员催办执行和工单汇总统计通知由 `TicketSyncNotificationJobService` 读取同步自动化配置并调用 `TicketSyncNotifyService`，不再通过 `TicketSyncService` 转发。 |
| 17 | 2026-07-04 起，工单服务按依赖关系移动到子包：本流程涉及的同步服务统一位于 `modules.ticket.service.sync`，AI、日志拉取、核心工单、协作、通知和统计能力分别位于 `service.ai`、`service.log_pull`、`service.core`、`service.collaboration`、`service.notification`、`service.stats`；流程调用方不再引用旧的 `modules.ticket.service.ticket_*` 顶层路径。 |
| 18 | `syncSummary` 构造、消费者状态更新、pending 拉取和 ack 回执已下沉到 `TicketSyncDeliveryService`；后续交付状态规则不再回填到 `TicketSyncService`。 |
| 19 | `POST /ticket/sync/auto-category/reclassify` 和 `GET /ticket/sync/auto-category/stats` 属于手动管理链路，由 `TicketBatchReclassificationService` 编排批量筛选、正则分类、AI 分类调度和未归类统计，不参与外部入库事务主路径。 |
| 20 | `POST /ticket/sync/external` 的请求体读取、外部字段必填校验、人员字段拆分、`external_field_mapping` 与 `raw_payload` 构造已下沉到 `TicketExternalSyncRequestService`；`TicketSyncService` 只接收已通过模型校验的同步对象执行入库主编排。 |

| 21 | `POST /ticket/sync/automation/manual-run` 是指定单工单的独立手动入口：`source=bitable` 仅按工单号查询飞书多维表格，忽略主动拉取定时开关、常规筛选和时间窗口，唯一精确匹配后复用外部同步入库与 `bitable_pull` 后处理；`source=database` 从本地 `Ticket` ORM 实体构造后处理模型，不调用同步入库，不覆盖工单字段。 |
| 22 | 四种入库场景（`external_sync`/`remote_pull`/`bitable_pull`/`manual_create`）共用同一套后处理步骤：2026-10-16 起 `remote_pull` 也统一走延后编排（`execute_deferred_post_process`），四种场景全部在 `sync_external_ticket` 纯数据交付入库成功后投递延后后处理（Celery 优先，不可用降级本地后台线程）。`sync_external_ticket` 已移除 `defer_post_process` 双模式参数，主链路只保留数据交付语义（字段映射、范围判定、规则分类、upsert、版本校验、评论入库、同步元数据），不再存在与 `TicketSyncPostProcessService` 重复的内联 AI/自动化尾部。远端拉取 ack 回执只代表"数据已交付"，AI/自动化完成情况由延后编排负责。 |
| 23 | 手动创建场景（`manual_create`）由 `TicketManualCreatePostProcessService` 构造轻量同步模型（不写 `external_field_mapping`，不参与外部字段映射与邮箱补齐），表单勾选与场景开关合并为任务级 automation 快照后进入统一编排；自动 AI 需要 Agent/Provider，缺失时降级关闭并记录原因。 |

## 错误处理

| 场景 | 处理方式 |
|---|---|
| 外部同步缺少必填字段（`ticketNo`、`description`、`internalPriority`、`ticketVender`、`ticketModle`、`createTime`、`reporterName`） | 直接参数校验失败并记录日志，拒绝入站 |
| 自动识别无法确定项目/模块归属 | 保留原始项目/模块文本与同步元数据，识别步骤状态照常落库，不阻断同步主流程 |
| 自动拉日志或自动 AI 异常 | 在 `extra_data.external_sync.sync_state.automation` 中记录失败步骤和错误信息；AI 任务终态（成功/失败/取消）都会将 `publish_ready` 置为 `true`，不阻断入库数据最终发布 |
| 自动化日志拉取失败（自动 AI 未触发） | 2026-10-07 起按四重前置条件把 `log_pull`/`ai_analysis` 步骤收敛为 failed 并恢复 `processing_ai` 发布状态（见步骤 11.3），群推送与内网拉取不再被排队标记阻塞；手动拉取失败、AI 任务已在执行、存在其他进行中自动化拉取时不收敛 |
| 消费方拉取后自身处理失败 | failed 回执不会推进 `delivered_revision`，仅记录失败状态、失败 revision 和错误信息；下一次 pending 拉取仍可返回同一 revision 重试 |
| 飞书事件重复投递 | 使用飞书 `message_id` 构造 `source_segment_key`，重复事件只会命中已存在评论并跳过 |
| 飞书写回多维后被主动拉取 | 同一工单相同 `source_content_hash` 的评论不再重复新增 |
| 历史工单未记录话题锚点 | 飞书入站会回退按文本工单号匹配；系统评论回发话题会跳过并返回 `missing_group_message_anchor` |

| 手动多维表格补跑未找到记录或存在重复精确匹配 | 请求失败；系统不会同步相似工单号，也不会在重复记录中随机选择。 |
| 手动数据库快照补跑未找到工单 | 请求失败；不会触发入库覆盖或后处理。 |

## 配置页面分组（2026-09-04 起）

工单同步配置页（`web/src/views/ticket/syncAutomation/index.vue`）按职责重组为 6 个页签，仅前端展示重组，`ticket.sync.automation` 配置存储结构与后端读取逻辑零变化：

- **入库流程**：卡片按延后后处理真实执行顺序编号——⓪ 自动化关注范围（总闸门）→ 场景×步骤开关总表（新增）→ ① 字段识别与映射（弹窗设置）→ ② 外部工单字段模型 → ③ AI 提取 → ④ 标题总结 → ⑤ 翻译 → ⑥ AI 分类 → ⑦ 同步后自动化（含日志拉取设置弹窗）→ ⑧ 群推送 → 旁路·知识提炼。
- **来源与拉取**：飞书统一凭证、`bitableCommon` 公共配置、只读"连接解析预览"（模拟 `resolve_bitable_runtime_config` 的继承顺序：模块自身 → bitableCommon → feishuAuth）、远端同步链接（含 `credentialBindingId/origin`）、主动拉取、外部推送邮箱补全；各模块连接字段收入"连接与凭证覆盖"折叠区，留空继承、填写覆盖。
- **评论同步 / 通知任务 / 统计与分类 / 操作**：按旁路、定时通知任务、统计口径、手动入口归组。
- 4 场景（外部推送/远端拉取/多维表格拉取/手动创建）× 7 步骤共 31 个场景开关全部集中在"场景 × 步骤 开关总表"，通过 `form[section][field]` 动态绑定回原配置键；翻译/AI 分类/群推送三行带与后端一致的总开关（`translateConfig.enabled`/`aiClassification.enabled`/`groupPush.enabled`），各步骤卡片中不再重复出现场景开关。
- **弹窗收敛（二轮）**：① 字段识别与映射卡片只显示摘要，6 组映射与正则收在「设置」弹窗（跟随主保存）；原"日志拉取配置"页签删除，三块配置收在"⑦ 同步后自动化"卡片的「日志拉取设置」弹窗——拉日志默认值跟随主保存，存储与资源限制、日志拉取外部接口配置保留各自独立保存按钮立即生效。
- **自适应约束**：页签容器块级化 + 全链路 `min-width:0` + 表格 `width:100%!important`（超宽列在表格内部滚动），页面根 `overflow-x:clip`；新增同类卡片或表格时不得引入固定像素宽度容器。注意页面根不能用 `overflow-x:hidden`——hidden 会把 overflow-y 连带变为 auto，使页面根自身变成滚动容器，底部"保存配置"按钮的 `position:sticky` 吸底随之失效（按钮悬在内容末尾）；`clip` 只裁剪不产生滚动容器，横向防护与 sticky 吸底兼容。

## 参见

- [工单域](../entities/services/ticket-domain.md)
- [工单自动化链路流程](ticket-automation-flow.md)
- [HTTP API 入口流程](http-api-entrypoint.md)

## 被引用

- [内容目录](../index.md)
- [工单域](../entities/services/ticket-domain.md)


## 外部状态对账（2026-12-21）

- SN 独立调度，SG 随拉取运行。外部模式通过 TicketExternalReconcileSheetService 读取目标表两列，按来源识别编号、映射后的终态与转出。任一侧客户状态为空、未知或非终态均进入轮转，保留外部回流和失败补偿。研发状态仍由状态策略决定。
- sheet_only_numbers 按有效原号排除已入库记录，避免绕过本地候选限额和锁内版本检查。TicketPullRotationService 按来源隔离游标，表格独有记录有积压时预留约五分之一名额，限额为一时交替。只向现有行提交已确认的客户状态，不走建单链路。
- SN 以 numberIN 反查并按实际编号确认组范围。SG 优先无窗 CSV，缺失时按号读取状态，必要时校验详情。人工后缀仅在原号确定未命中时去掉一次，保留前导零，仍未命中不向客户列传播历史值。
- 对账按工单号匹配时逐行计算差异，单行缓存不作为唯一性证据。客户列与附带字段独立处理，全部目标成功或无差异才消费内部状态授权。普通拉取、附件和 SLA 等其它调用方仍沿用原有唯一定位规则。
