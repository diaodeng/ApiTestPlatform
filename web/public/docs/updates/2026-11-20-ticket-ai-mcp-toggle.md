# 2026-11-20 工单AI分析MCP自助取证开关上线（此前无任何启用入口）

## 变更背景

排查 prod 当日三单（INC00002243885 / INC00002295541 / INC00002295468）发现调用链只有 `llm_turn` 明细、0 条 `mcp_tool` 记录。实锤根因：**MCP 启用入口根本不存在**——`mcpEnabled` 只是 API 请求模型字段（默认 false），前端提交 payload 不含它、自动同步链路不传它，prod 全库历史任务 `analysis_context` 带 `mcpEnabled` 键的数量为 0。MCP 能力自 2026-11-16 上线以来只在 dev 用 API 直传验证过。

## 本次变更

1. **启用入口补齐**（单开关方案，不按 8 个工具逐个开关——POS 拉取预算、后端探查白名单、数据源级 AI 查询授权等危险面各自已有独立闸门）：
   - 同步自动化配置页「日志拉取默认值」新增 `aiMcpEnabled` 开关（跟随「自动 AI 分析」联动显示）；
   - 手工日志拉取表单（工单详情页 + 拉取记录管理页）自动 AI 开启时新增「MCP 自助取证」开关；
   - 「发起 AI 分析」弹窗新增「MCP 自助取证」开关，payload 透传 `mcpEnabled`。
2. **自动链路透传**：`logPullDefaults.aiMcpEnabled` → 拉取记录自动化快照 → `_trigger_auto_ai_analysis` 读取 → `TicketAiAnalysisRequestModel(mcp_enabled=...)` → 签发 diagMcp 任务 token。复用他人记录时以场景覆盖值为准（`mcp_enabled_override`，与 `force_enabled` 同语义）。
3. **悬空引用防御**：MCP 未启用时，诊断配置注入段落中引用 `search_knowledge`/`get_database_schema`/`list_datastore_sources`/`query_datastore` 等工具的指引尾注自动剔除（此前 AI 会看到"正文通过 search_knowledge 工具检索"但工具根本不存在）。
4. 恢复链路：重试/恢复从任务快照恢复 `mcpEnabled`，重建 prompt 时按同一口径剔除尾注；token 不落快照由派发时重新签发（既有设计）。

## 使用说明

- 手动分析：`web/public/docs/ticket_ai_analysis.md` 新增「MCP 自助取证」章节。
- 自动分析：`web/public/docs/ticket-sync-automation.md` `logPullDefaults` 表新增 `aiMcpEnabled` 行与说明段。

## 部署

服务端重启 + Web 重建 dist。Agent 已是含 MCP 的最新包（llm_turn 审计链路已在 prod 验证），无需重打包。存量配置缺 `aiMcpEnabled` 键归一化为 false，行为与历史一致。
