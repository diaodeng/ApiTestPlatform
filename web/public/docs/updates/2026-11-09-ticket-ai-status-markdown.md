# 工单AI分析记录实时状态与结果Markdown渲染

## 追加：代码块配色修复（2026-11-09 同日四次追加）

用户反馈 AI 结果中日志代码块淡灰不显眼（prod 工单 INC00002245653B 实证，raw_output 代码块标注 ```log）：

- **根因（两个叠加）**：① `main.js` 全局引入 highlight.js monokai 主题（深色主题，`.hljs { background:#272822; color:#ddd }`），MarkdownView scoped 样式设浅色底 `pre { background:#f6f8fa }`，两者叠加后文字 `#ddd` 浅灰对浅底对比度极低；② `log` 语言不在 `highlight.js/lib/common` 语法集，`getLanguage('log')` 为 false 走 `escapeHtml` 纯文本路径，文字继承 `.hljs` 浅灰且无语法着色。
- **修复**：MarkdownView 接管代码块配色——`pre.hljs` / `pre code.hljs` 双类 + `!important` 强制浅底 `#f6f8fa` / 深字 `#24292f`，`pre code` 与行内 `code` 同步设深字色；hljs 语法着色的 span 不受影响（识别语言如 sql/json 仍有高亮色）。
- 纯样式改动，MarkdownView 单文件；monokai 全局主题未动（hrm 组件深色代码块场景不受影响）。

## 追加：占位行内嵌消息流 + 追问发起人显示（2026-11-09 同日三次追加）

用户反馈顶部独立占位卡显示不友好、追问全部显示"我的追问"无法区分发起人：

- **占位行内嵌消息流**：占位从记录区顶部独立卡片移入消息流末尾（紧跟最新追问之后），与普通 AI 记录同构（虚线边框 + 轻蓝底区分"尚未落定"语义）；任务终态（成功/失败/取消）后 `watch(activeAiTask)` 有值→null 触发 `refreshDetail()`，真实结果消息入流、占位行自然消失，无需额外替换判断。占位行纯展示**不含停止按钮**（停止分析仍由底部发送按钮状态切换承担，用户明确要求）。占位行出现时 `scrollIntoView` 滚动到可见。
- **追问发起人**：`role==='user'` 显示 `item.createdByName || '追问'`（接口 `TicketMessagePageItemModel.createdByName` 本就返回，此前前端硬编码未消费）。prod 实证 question 消息 92 条全有真实姓名（panda 86/jiqing.shi 5/xiong.zhou 1），无需兜底分支；飞书入站走 `external_comment` 类型不在 AI记录过滤白名单内，不受影响。
- 状态逻辑（3s 轮询/代次防串号/终态停轮询）零改动，仅模板与样式调整。
- 顺带发现（未处理）：prod AI analysis 消息 `created_by_name` 全为 system（每天数条、含当天），代码中 `_submission_user_placeholder` 注释明确"创建者应归属任务提交人"，但实际未生效——后续可单查 `submitted_by_*` 写入断链。

## 追加：同步工单群勾选项（2026-11-09 同日二次追加）

「发送并分析」按钮旁新增「同步工单群」勾选（默认不勾）：

- 默认不勾 → 本次追问任务快照 `aiResultFollowUpOverride=off`，分析结果只留 AI分析记录、不回帖工单群；勾选 → `on` 本次回帖。适合同一话题内反复追问不频繁打扰群。
- 后端接线：`TicketMessageCreateModel` 新增 `ai_result_follow_up`（follow/on/off，默认 follow）→ `ticket_service.py` 同步/异步两处 `TicketAiAnalysisRequestModel` 构造透传 → 复用既有 `aiResultFollowUpOverride` 终态回帖判定链（`finalize_sync_after_ai(override=...)`，off 明确跳过回帖）。
- 前端：`messageForm.syncResultToGroup`（默认 false，重置表单后恢复默认），提交时映射 `on/off`。
- 边界不变：发起 AI 分析弹窗的三态下拉不动；同步自动化触发链路快照无 override，仍按全局群推送配置。

## 变更概述

工单详情页「AI分析」tab 三项增强：

1. **AI分析记录实时状态**：存在进行中的分析任务时，记录区顶部显示状态占位卡（等待执行/执行中/恢复中），每 3 秒条件轮询，终态自动停轮询并加载结果；刷新页面/切换工单后状态依然正确（状态源自服务端 `ticket_ai_analysis_task.status`，非前端临时态）。
2. **页内快速停止**：「发送并分析」按钮在有活跃任务时自动切换为「停止分析」（danger plain），调用既有取消接口 `POST /ticket/{ticketId}/ai-analysis/tasks/{taskId}/cancel`，取消后立即恢复可发送状态，无需进任务历史弹窗。
3. **AI 结果 Markdown 渲染**：新增公共组件 `web/src/components/common/MarkdownView.vue`（markdown-it + hljs common 高亮 + 链接新页签 + `html:false` 防 XSS），接入四处渲染点：AI分析记录 AI 消息、任务历史弹窗"原始输出"/"分析结果"（按字段分区 + 保留"原始JSON"页签）、概览 tab 结论字段（摘要/根因/解决方案/预防/风险）。

配套后端：AI 结果飞书回帖卡片从经典结构升级为 **schema 2.0**（`ticket_ai_result_reply_card_service.py`），分区正文由 `lark_md` div 改为 2.0 `markdown` 组件——经典 markdown 组件不支持表格语法，2.0 支持（项目内先例：专题统计卡片）。新增 `_sanitize_markdown` 剥除正文中一级标题（与区块标题冲突）。卡片结构变化：`elements` → `body.elements`，工单信息区从 `div.fields` 双列改为单 markdown 纵排。

## 关键实现

- CollabTab 状态跟踪：`activeAiTask` ref + `listTicketAiAnalysisTasks` 首页查询过滤非终态（created/running/pending_recovery）；轮询代次（`aiTaskPollGeneration`）防切工单串号；`watch(activeAiTask)` 从有值变 null 时触发 `handleActiveTaskFinished`（停轮询 + 刷消息流 + emit changed）；`onBeforeUnmount` 与 tab 切走时清理定时器。
- 占位卡语义：`created`=等待执行（线程池排队不落库、无独立 queued 态）、`running`=执行中、`pending_recovery`=恢复中；本地取消立即置 canceled 不等轮询。
- 按钮状态机：活跃任务（非 canceled）→ 停止分析按钮；否则发送并分析。发送成功（`aiSuccess`）后立即 `refreshActiveAiTask()` 进占位态。
- 任务历史"分析结果"页签：`analysisResultDisplayFields` computed 按白名单键抽取字符串字段，数组字段拼 `- item` 列表后逐块 markdown 渲染。

## 提示词配套（代码骨架，2026-11-09 追加已实施）

- **骨架已改**：`_build_prompt`（`ticket_ai_analysis_service.py`）新增第 7 条【Markdown 输出格式】与第 8 条【JSON 字符串编码约束】（后者整合自 prod 模板 `ticket_analysis_append_default` 的"最终输出格式约束"段），原重复编号"4"修正为 1~10 连续。格式约束属系统级规则放骨架，无论追加哪些模板都必须满足。
- **模板职责收敛**：`ticket_analysis_append_default` 不再承担格式约束，仅保留业务经验类内容；prod 该模板尾部旧"最终输出格式约束"段（含"不得输出 Markdown"）与骨架冲突，**建议在 prod 提示词模板管理中删除该段**——不删则选中该模板时旧约束重新注入，会再次压过骨架要求。该模板非自动追加（仅请求参数/偏好记忆选中），prod 最近 10 任务仅 1 次被选中。
- prompt_text 参与请求指纹，骨架变更后新任务指纹全变，历史幂等缓存自然失效，属预期。

## 部署

- 前端重建 dist；服务端重启（卡片服务）。
- 提示词两处修改生效后，新任务请求指纹变化（prompt_text 参与指纹），历史幂等缓存自然失效，属预期。
- 无库表变更，Agent 零改动。

## 验证

- 后端：`test_ticket_ai_result_follow_up.py` 44 passed + 12 subtests（含新增 schema 2.0/markdown 元素/H1 剥除断言）；ruff 通过；全量回归中 `test_post_async` 6 errors 与 dispatch engine 超时在无改动基线上同样失败（dev 库不可达），与本次无关。
- 前端：`npm run build:prod` 构建通过。
- 待真机验证：占位卡轮询/停止交互、2.0 卡片在飞书群实际渲染效果（表格语法）。
