# 工单AI分析记录实时状态与结果Markdown渲染设计

> **实施状态（2026-11-09）：已实施，前端构建通过、后端相关测试通过（49+12 subtests），待提交。**
> 2026-11-10 追加：**消息接口按类型过滤+游标翻页**（messageTypes/beforeId 纯增量）、失败/取消终态消息入流、AI 消息提交人归属修复——详见文末"五次追加"章节。
> 2026-11-09 追加：**代码骨架提示词已直接写入** Markdown 输出格式要求（第 7 条）与 JSON 字符串编码约束（第 8 条，整合自 prod 模板 `ticket_analysis_append_default` 的"最终输出格式约束"1~10 条），原重复编号"4"顺带修正为 1~10 连续；`ticket_analysis_append_default` 不再承担格式约束职责，仅保留业务经验类内容（offlineDataPush 链路、pos.log 日志格式、内存判断阈值等），prod 中该模板与骨架冲突的"最终输出格式约束"段**建议用户删除**（骨架已全覆盖，模板再写一遍会在选中时重复注入且两处维护易漂移）。
> 同日四次追加（代码块配色修复）：全局 monokai 主题 `.hljs` 深底浅字与 MarkdownView 浅底叠加 → 日志代码块淡灰不可读（prod INC00002245653B 实证，```log 不在 hljs common 语法集走纯文本路径继承浅灰）；修复 = MarkdownView 接管配色（`pre.hljs` 双类 + !important 浅底深字 #f6f8fa/#24292f，`pre code` 与行内 code 同步深字），monokai 全局主题未动（hrm 组件不受影响）。教训：**全局引入 hljs 主题 CSS 会渗入所有 .hljs 消费组件**，新组件用 hljs 时必须显式接管底色/字色或评估主题适配。

## 需求背景

用户三点诉求：

1. 工单详情页「AI分析」tab 看不到进行中分析的状态，要去概览页刷新或列表页查看——希望直接显示等待执行/执行中/成功/失败，且刷新页面后状态仍正确。
2. 发起分析后无法在页内快速停止，要去任务历史弹窗——希望按钮随状态切换（活跃时=停止分析）。
3. AI 结果是纯文本，希望 Markdown 输出并在网页与飞书消息中正确渲染（用户拍板：**支持表格**）。

## 现状结论（实施前探查）

- 任务状态完整落库 `ticket_ai_analysis_task.status`（created/running/pending_recovery/success/failed/canceled），每节点即时 commit——**刷新恢复天然成立，纯前端改造即可**。
- 取消接口已存在且按单任务设计（协作式取消 + 迟到结果防护），只藏在任务历史弹窗。
- AI分析 tab 数据源是消息流接口（非任务接口），无状态、无轮询；发送按钮 `:loading` 只覆盖 HTTP 提交瞬间。
- markdown-it + highlight.js 依赖已引入（hrm 组件在用），工单域未使用。
- 飞书卡片服务 `ticket_ai_result_reply_card_service.py` 为经典 interactive 结构，`lark_md` div 分区——**经典 markdown 组件不支持表格**。

## 方案与决策记录

| 决策点 | 用户拍板 |
|---|---|
| 占位卡位置 | 记录列表**顶部** |
| 轮询间隔 | 3 秒（仅活跃期，可接受） |
| 表格 | **用表格** → 驱动飞书卡片升级 2.0 |
| 概览页结论字段 | 同步换 markdown 渲染 |

备选方案"taskId 挂到消息上让每条记录带终态 tag"被否：消息流与任务无可靠关联字段，需后端写入补挂，收益不成比例。占位行方案零后端改动。

## 前端实现

### MarkdownView 公共组件（`web/src/components/common/MarkdownView.vue`）

- markdown-it（`html:false` 防 XSS / `linkify` / `breaks:true`）+ `highlight.js/lib/common` 按需高亮（hljs 失败退回转义纯文本）。
- `link_open` 规则统一 `target=_blank rel=noopener`。
- 纯文本旧数据基本无损渲染（`breaks:true` 保留换行语义）。

### CollabTab（`TicketDetailCollabTab.vue`）状态跟踪

- `activeAiTask`：调 `listTicketAiAnalysisTasks` 首页（pageSize 20）过滤非终态取第一条；并发多任务时占位卡只显最新一条，`activeAiTaskExtraCount` 提示余量。
- 条件轮询：`startAiTaskPolling` 仅在存在活跃任务时启动（3s interval）；代次 `aiTaskPollGeneration` 在切工单/卸载时自增，旧定时器回调按代次丢弃防串号；终态/取消/切走 tab/卸载均 `stopAiTaskPolling`。
- 终态检测：`watch(activeAiTask)` 上一轮有值→本轮 null 时 `handleActiveTaskFinished`（停轮询+refreshDetail+emit changed），真实分析消息顶替占位卡。
- 按钮状态机：活跃任务（status≠canceled）→「停止分析」（danger plain + VideoPause 图标 + `ticket:ai:analysis:cancel` 权限）；否则「发送并分析」原行为。取消走 `cancelActiveAiTask`（confirm 弹窗文案与任务历史弹窗一致），成功后本地立即置 canceled 不等轮询。
- 提交成功（`aiResult.aiSuccess`）后立即 `refreshActiveAiTask()`，占位态即时出现。
- 状态元信息表 `AI_STATUS_META`（created=等待执行/running=执行中/pending_recovery=恢复中/终态文案），与列表页 `ticketProcessStatusOptions` 口径一致。
- 语义注意：`created` 到真正 running 之间是进程内线程池排队（max_workers=2），不落库、无独立 queued 态，"等待执行"即 created。

### 渲染接入点

1. CollabTab AI 消息（`item.role==='ai'` 用 MarkdownView，用户追问保持纯文本）。
2. 任务历史弹窗（`TicketDetailWithList.vue`）："原始输出"（rawOutput）直接渲染；"分析结果"按 `analysisResultDisplayFields` 白名单（13 个结构化字段）逐块渲染，数组拼 `- item` 列表；新增"原始JSON"页签保留纯 JSON 视图。
3. 概览 tab（`TicketDetailOverviewTab.vue`）：摘要/根因/解决方案/预防建议/风险说明五个结论字段（快照来源为纯文本时同样兼容）。

## 后端实现：飞书卡片升级 schema 2.0

`ticket_ai_result_reply_card_service.py`：

- 卡片根：`{schema:"2.0", config, header, body:{direction,padding,elements}}`（原 `elements` 顶层 → `body.elements`）。
- 分区元素：`div + lark_md` → `markdown` 组件（`text_size: normal_v2`），**表格/列表/代码块语法可直接渲染**（2.0 markdown 组件支持；经典 lark_md 不支持表格）。
- 工单信息区：`div.fields` 双列 → 单 markdown 纵排（字段数量不固定，双列布局无必要）。
- 新增 `_sanitize_markdown`：剥除正文一级标题行（`^#\s+`，与区块加粗标题冲突；二级及以下保留）。代码块围栏保留。
- note 元素结构调整：置信度缺省时也附加"由 AI 自动生成，仅供参考"兜底（合并为一条 note）。
- 先例依据：`ticket_topic_stats_service.py` 的专题统计卡片已是 schema 2.0 + markdown + table 组件生产投递验证。
- 发送路径零改动：`send_feishu_thread_reply` 的 interactive content 本就是序列化卡片 JSON，2.0 结构同样走该通道。

### 卡片兼容性注意

- 2.0 卡片要求飞书客户端版本支持；项目内专题统计卡片已生产使用，风险可控。
- 回帖场景（im/v1/messages/{id}/reply，msg_type=interactive）传 2.0 卡 JSON 与发群场景一致。

## 测试与验证

- `tests/test_ticket_ai_result_follow_up.py`：适配 `_card_text`（body.elements + markdown content + note elements）、新增 `test_card_is_schema_2_0_with_markdown_elements`（schema 断言 + 表格语法保留）、`test_sanitize_removes_h1_titles`；44 passed + 12 subtests。
- ruff 通过；`npm run build:prod` 通过。
- 全量回归中 `test_post_async` 6 errors 与 `test_ticket_feishu_event_dispatch_engine` 1 超时失败已做**基线对照**（git stash 后同样失败，dev 库不可达所致），与本次无关。

## 配套提示词（2026-11-09 追加：骨架已改入代码）

1. **代码骨架已改** `_build_prompt`（`ticket_ai_analysis_service.py`）：
   - 第 7 条【Markdown 输出格式】：root_cause 二级标题分节 / analysis_summary 结论段+有序列表 / fix_suggestion 有序步骤 / 对比用表格 / 日志代码块保留完整行且不翻译 / 禁一级标题与 HTML / JSON 内 `\n` 换行。
   - 第 8 条【JSON 字符串编码约束】：整合自 prod 模板 `ticket_analysis_append_default` 的"最终输出格式约束"段（引号/反斜杠/裸换行/制表符转义、json.loads 可解析、中文引号豁免、除原始日志外简体中文）——格式约束属系统级规则，放骨架后无论追加哪些模板都必须满足，不会被模板内容对抗。
   - 原编号 bug（两个"4"）顺带修正，现为 1~10 连续。
   - ⚠️ prompt_text 参与请求指纹，骨架变更后新任务指纹全变（幂等缓存自然失效，预期行为）。
2. **prod 模板 `sys_ai_prompt_template.ticket_analysis_append_default`**：定位收敛为"业务经验追加模板"（offlineDataPush dataType 语义、pos.log 日志格式、挂单 uuid 链路、32 位内存 1.3G 判断等）。其尾部的"最终输出格式约束"整段与骨架第 7/8 条重复且旧文本含"不得输出 Markdown"直接冲突——**建议用户在 prod 删除该段**（不删则选中该模板时旧约束重新注入，会再次压过骨架的 Markdown 要求）。模板非自动追加（`selectedPromptTemplateCodes` 仅来自请求参数/偏好记忆），prod 最近 10 任务仅 1 次选中。

## 部署清单

- 前端重建 dist；服务端重启（骨架提示词 + 卡片服务）。无库表变更、Agent 零改动、无新接口。
- prod 模板 `ticket_analysis_append_default` 尾部"最终输出格式约束"段建议删除（页面操作即可，无部署成本）；不删则选中该模板时旧"禁 Markdown"约束会重新注入。

## 追加：占位行内嵌消息流 + 追问发起人显示（2026-11-09 同日三次追加）

用户反馈两点：顶部独立占位卡视觉割裂；追问消息全显示"我的追问"。

- **占位行内嵌**：模板位置从记录区顶部移入 `messageItems` 渲染流末尾（`v-if="activeAiTask"` 独立 article，与普通记录同构 + `ai-record--pending` 虚线样式）；终态替换复用既有 `watch(activeAiTask)` 有值→null → `handleActiveTaskFinished` 链路，零新增判断；**停止按钮按用户要求从占位行移除**（`cancelActiveAiTask` 仍由底部主按钮承担）；占位行出现时 `nextTick + scrollIntoView`（`activeTaskRowRef`，article 原生元素直接调用）。多条活跃任务仍只显最新一条 + extraCount 附注。
- **追问发起人**：`role==='user'` 显示 `createdByName || '追问'`。数据链路核实：接口已返回（`ticket_read_vo.py` TicketMessagePageItemModel），写入点两处均带真实登录人（`ticket_service._add_message` 走 current_user；AI 服务 3457/6461 走请求上下文），prod 实证 92 条 question 全有姓名；飞书入站写 `external_comment` 类型（不在白名单）不影响。
- 状态机/轮询逻辑零改动。

## 追加：同步工单群勾选项（2026-11-09 同日二次追加）

需求：用户在 AI分析tab 反复追问但不想频繁向工单群发消息；"发起AI分析"弹窗已有三态下拉但消息链路没透传。

- **后端接线（能力本已存在，只补链路）**：`TicketMessageCreateModel` 新增 `ai_result_follow_up`（follow/on/off，默认 follow，非法值由 `TicketAiAnalysisRequestModel` 的 validator 归一）→ `ticket_service.py` `add_comment`/`add_comment_async` 两处 `ai_request` 构造透传 `aiResultFollowUp` → 既有 `aiResultFollowUpOverride` 任务快照 → `finalize_sync_after_ai(override=...)`，`off` 时明确跳过回帖（`send_ai_result_thread_reply` 既有语义）。
- **前端**：`messageForm.syncResultToGroup` checkbox（默认 false）放按钮旁，tooltip 说明用途；提交时映射 `syncResultToGroup ? 'on' : 'off'`（方案 A：不勾=off 而非 follow，按用户"默认不发群"意图拍板）。重置表单恢复默认不勾。
- **边界**：发起弹窗三态下拉不动；同步自动化链路快照无 override 按 follow 全局处理（`ticket_ai_analysis_service.py` 终态回帖注释明确）；`forceRefresh=True` 是消息链路既有语义，本次未动。

## 追加：飞书卡片 2.0 不兼容元素修复（2026-11-10 六次追加）

prod 报错：AI 分析完成后回帖失败，飞书 400（code 230099）"cards of schema V2 no longer support this capability; unsupported tag note"，elements[8] 即置信度 note。

- **根因**：11-09 升级 2.0 时只迁移了正文区块，`note` 元素与 `action` 容器（含经典 `button.url` 写法）未迁移——**2.0 卡片均不再支持**；飞书逐元素校验，先报 note，修掉后又暴露 elements[10] 的 action（测试群实发验证时发现）。
- **修复**（`ticket_ai_result_reply_card_service.py`）：
  - `_build_note_element`：`note` → `markdown` 组件（`<font color='grey'>` 灰字 + `text_size: "indicator"` 小号，视觉与原 note 一致）；
  - "查看工单"按钮：`action` 容器 → 独立 `button` 元素 + `behaviors: [{"type": "open_url", "default_url": ...}]`（2.0 打开链接的正确写法）。
- **验证**：44 passed + 12 subtests；修复后卡片经临时脚本（prod 库只读取统一凭证，dev/prod 同一飞书应用）**实发测试群 oc_d37081f585ef471b96db595cf29b39d5 成功（HTTP 200）**，未向任何 prod 群发送；临时脚本用完即删。
- **教训：2.0 卡片不是经典结构的超集**——迁移时须逐元素对照官方"卡片组件 2.0 支持列表"，note/action/button.url 均在弃用清单中；专题统计卡片（纯 markdown/table/plain_text）没踩坑是因为根本没用这些元素。实发验证比单测更早暴露平台侧约束，卡片结构变更必须实发一次测试群再交付。

## 追加：完整展示所有人追问与结果 + 按类型分页（2026-11-10 五次追加）

用户反馈 AI分析tab 只能看到自己的提问与结果（prod INC00002245653B 实证）。

- **根因**：消息接口无类型过滤，`limit=20` 时间倒序窗口被 `external_comment`（飞书双向同步镜像）挤占——该工单 31 条消息中镜像占 17 条，早期 question/analysis 被挤出窗口。**并非按用户过滤**，所有人的消息都在同一窗口，只是空间不够。
- **接口扩展（纯增量兼容，App 端零影响）**：`GET /ticket/{id}/messages/page` 新增两个可选参数：
  - `messageTypes`（逗号分隔类型白名单）：VO `TicketMessagesPageQueryModel` 加字段 + `normalize_message_page_filters` validator（小写去重）；DAO 抽出共用 `_build_messages_page_stmt`（类型 IN 过滤 + `id < before_id` 游标 + limit 倒序/全量正序双模式），`list_messages`/`list_messages_sync` 同步加参。
  - `beforeId`（向前翻页游标）：字符串主键形态传 VO（BIGINT 超 JS 安全整数），isdigit 校验后转 int。
  - Controller 解析 query 透传服务层；不传参数时行为与旧版完全一致。
- **失败/取消终态消息入流**：此前 catch 块只更新任务表不写消息流，失败/取消在前端"看不到任何痕迹"。新增 `_write_terminal_ai_message`（统一封装，attachments 含 taskStatus/taskId/errorMessage，异常只告警不影响终态主流程）+ `_resolve_message_owner`（任务提交人 ID/名称 > 仅名称兜底 > (None,"system")）；调用点：`_process_task` 失败 catch 块（rollback 之后 commit 之前）、`cancel_analysis_task_services` 同步版与异步版。`_persist_success_result` AI 消息创建人同步改用 owner resolver——修复 prod AI 消息 `created_by_name` 全为 system 的遗留问题（自动化任务 `submitted_by_id` 为 None，占位模型短路）。
- **前端 CollabTab**：
  - 按 `messageTypes=question,analysis,conclusion` 拉取，窗口全留给链路消息；
  - `hasMore` 时列表顶部显示「加载更早记录」按钮，`loadEarlierMessages()` 用 `beforeId`（当前最旧一条 ID）游标追加头部；
  - AI 消息按 `attachments.taskStatus` 显示状态 tag（failed=分析失败 danger / canceled=已取消 info / 其余=分析完成 success，历史成功消息无 taskStatus 按完成展示）；
  - `resolveMessageAuthor`：AI 消息 owner 为 system/空 → "自动分析" + 「系统」tag；追问显示 `createdByName || '追问'`。
- **边界**：评论 tab 与 AI分析 tab 数据源本就分离（评论表 / 消息流表两个接口），本次只改 AI分析 tab 拉取方式，评论 tab 行为不变；`status_summary` 等其他消息类型不进 AI 记录白名单。
- 测试：`test_ticket_read_service` stub 适配新签名（`fake_list_messages_sync(db, tid, limit, message_types=None, before_id=None)`）并补透传断言；消息域+AI域 49 passed + 12 subtests；ruff、build:prod 通过。

## 遗留与后续可选

- 真机验证项：占位卡轮询/停止交互体验；2.0 卡片表格在飞书群实际渲染。
- 独立详情页 `TicketDetailView.vue` 概览的 `analysisSummary` 纯文本展示未接入 MarkdownView（只读页面，低优先级）。
- 轮询为 tab 内聚实现；若未来多处需要任务状态订阅，可考虑下沉共享 composable（当前单一消费方不做）。
