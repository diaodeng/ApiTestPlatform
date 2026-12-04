---
title: 工单建议回复（已验证案例 → AI 草稿 → 人工审核发送）
type: feature
source_type: design
status: implemented
created: 2026-12-04
updated: 2026-12-04
---

# 工单建议回复设计

## 1. 背景与定位

工单处理演进分析（`ticket-process-evolution-analysis.md` 方向 A2）确定：相似工单检索与案例生命周期（草稿→已验证→驳回）均已上线，唯一缺口是"基于已验证案例生成建议回复"。本功能补齐该环节：**AI 只生成草稿，人工审核后手动插入回复编辑器发送，全程无自动发送**。

前提依赖：当前工单存在 `verified` 状态的相似处理案例（`TicketSimilarityCase`），草稿/驳回案例不作为回复依据。

## 2. 链路

```mermaid
sequenceDiagram
  participant U as 处理人
  participant P as 相似面板(TicketSimilarPanel)
  participant D as 详情弹窗(TicketDetailWithList)
  participant C as 后端 suggested-reply 接口
  participant S as TicketSuggestedReplyService
  participant L as 轻量AI(LLM)
  participant E as 回复编辑器(CommentRichEditor)

  U->>P: 点击"生成建议回复"（仅 verified 可见）
  P->>D: emit generate-reply
  D->>C: POST /ticket/{id}/suggested-reply
  C->>S: generate_reply_async
  S->>S: 校验案例 verified + 配置开关 + Provider/模板
  S->>S: 召回相似参考案例(仅verified, 前3条)
  S->>L: 渲染模板 ticket_suggested_reply_default 调用
  L-->>S: 回复文本 + token 用量
  S-->>C: {replyText, references[], providerCode, modelName}
  C-->>D: 响应（业务错误走 success=false + errorCode）
  D->>D: SuggestedReplyDialog 弹窗（可编辑+引用来源）
  U->>D: 编辑后点"插入到回复"
  D->>E: 切到评论 tab, pendingCommentInsertText 注入
  U->>E: 人工审核修改后手动发送（既有评论链路, source_type=local）
```

## 3. 后端

### 3.1 子服务 `modules/ticket/service/ai/ticket_suggested_reply_service.py`

- `generate_reply_async(db, ticket_id, current_user_name)` 主方法，返回 dict：
  - 成功：`{success, replyText, references[], providerCode, modelName, tokenUsage}`；
  - 失败：`{success: False, errorCode, errorMessage}`，错误码：`CASE_NOT_VERIFIED` / `SUGGESTED_REPLY_DISABLED` / `SUGGESTED_REPLY_CONFIG_MISSING` / `SUGGESTED_REPLY_PROMPT_MISSING` / AI 侧错误码（`AI_TIMEOUT` 等，复用轻量 AI `_resolve_error_code`）。
- 配置解析 `_resolve_task_settings_async`：读 `suggestedReplyConfig` 段，Provider 留空时回退 `aiClassification` → `translateConfig`（与 aiStatsIntent 段同口径）。
- 参考案例召回：复用 `TicketSimilarityQueryService.search_similar_tickets_by_ticket_async(limit=5)`，从 `caseTickets` 筛 `caseStatus=verified` 排除自身、取前 3 条，投影为引用来源（主键字符串化、score 两位小数、根因/方案摘要截断 200 字）。召回失败仅告警跳过，不阻塞主链路（本单案例已是主要依据）。
- LLM 调用：复用 `TicketLightAiService._call_model_api_async`（temperature=0.3），提示词渲染 `AiPromptTemplateService.render_prompt_text`，变量：`ticketTitle` / `ticketDescription` / `caseSymptom` / `caseRootCause` / `caseSolution` / `caseVerify` / `similarCases`。
- 审计：`_write_execution_record_async`（task_type=`ticket_suggested_reply`）+ `_finish_execution_record_async` 贯穿 skipped/failed/success 全闭环；前置校验失败（开关关/Provider 缺/模板缺）写 skipped 审计留痕。
- 无结果缓存（同一工单重复生成不同措辞属预期）。

### 3.2 配置段 `suggestedReplyConfig`

`ticket_sync_ai_config_service.py` 的 `SECTION_DEFAULTS`：`enabled=False`（默认关）、`providerCode=""`、`modelName=""`、`promptCode=ticket_suggested_reply_default`、`timeoutSec=90`。前端配置卡**未做**（一期跟随回退链即可用），后续需要精细化时再补配置卡。

### 3.3 提示词模板种子

`module_admin/service/ai_prompt_template_service.py` 的 `DEFAULT_PROMPT_TEMPLATES` 追加 `ticket_suggested_reply_default`（category=`reply`），随 AUTO_SEED 幂等导入，无手工 SQL。模板要求：中文、客户口径、保留错误码/版本号、不编造、不过度承诺、输出纯正文。

### 3.4 接口

- `POST /ticket/{ticket_id:int}/suggested-reply`，权限沿用 `ticket:similarity:case`（建议回复是相似案例能力的消费端，不新增权限点、无菜单 SQL）。
- 响应 VO：`TicketSuggestedReplyModel` / `TicketSuggestedReplyReferenceModel`（ticket_read_vo.py，to_camel alias、主键字符串化）。
- 业务失败：`ResponseUtil.failure(msg=errorMessage, data={errorCode})`。

## 4. 前端

| 文件 | 改动 |
|---|---|
| `api/ticket/ticket.js` | `generateTicketSuggestedReply(ticketId)` |
| `detail-shared/TicketSimilarPanel.vue` | 案例区块加"生成建议回复"按钮（仅 `caseStatus==='verified'` 可见，`v-hasPermi ticket:similarity:case`），emit `generate-reply`；新增 `generateReplyLoading` prop |
| `detail-shared/SuggestedReplyDialog.vue`（新建） | 弹窗：可编辑 textarea（v-model:replyText）+ 引用来源列表 + 模型元信息 + 错误提示；按钮：取消/重新生成/插入到回复 |
| `TicketDetailWithList.vue` | 编排：`handleGenerateSuggestedReply`（调 API → 弹窗）、`handleInsertSuggestedReply`（记录 `pendingCommentInsertText` + 切 comments tab）、`handleCommentInsertDone`（清空） |
| `detail-tabs/TicketDetailCommentsTab.vue` | 新 prop `insertText` + watch 注入（nextTick 等编辑器挂载）+ emit `inserted` |
| `detail-tabs/CommentRichEditor.vue` | 新 expose `insertTextAtCursor(text)`：按换行拆段落 `insertContent` 注入 + `emitState` |

发送复用既有 `submitComment → addTicketComment` 链路，**不改评论 source_type**（保持 local，建议回复只是草稿来源）。

## 5. 边界与不做

- **无自动发送**：插入后必须人工点发送；自动应答是远期 A3（需引用准确率数据支撑）。
- **无结果缓存**：每次点击实时生成。
- **不做配置卡**：一期配置直接改 sys_config 的 `suggestedReplyConfig` 段或依赖 Provider 回退链。
- **同步版服务方法未提供**：相似查询链只有异步版，且无同步消费方（AGENTS.md 禁止无调用方的 shim）。

## 6. 测试与部署

- `server/tests/test_ticket_suggested_reply.py` 7 用例：案例缺失/非 verified 拒绝、开关关闭拒绝、Provider 缺失写 skipped 审计、成功路径结构（主键字符串化/只取 verified/审计闭环）、参考案例上限与排除自身、LLM 失败写 failed 审计。
- 部署：服务端重启 + dist 重建；提示词种子随 AUTO_SEED 自动导入；无建表、无菜单 SQL。
- 使用前配置：`suggestedReplyConfig.enabled=true`（或留空 Provider 依赖 aiClassification/translateConfig 回退）。
