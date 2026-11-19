# MCP 工具调用审计能力上线（调用链明细 + 按工具/按模型统计）

- 工单 AI 分析过程中 AI 通过 MCP 发起的每一次自助取证工具调用，现在都会落明细表 `ticket_ai_call_record`：工具名、参数摘要（截断脱敏）、结果状态（成功/失败/被拒）、拒绝原因、耗时、任务内调用序号，并回填关联的 AI 审计执行 ID。
- 二期新增 **LLM 逐轮请求明细**：Agent（Codex 链路）解析 stdout JSONL 的 `turn.completed` 事件，任务结束随结果回传批量上报，服务端落 `call_type=llm_turn` 行（每轮输入/输出 Token，模型名取任务级配置；失败/补救重试轮同样记录，缓存命中丢弃防翻倍）；Claude 链路无逐轮事件暂不产生。
- 覆盖 7 个 MCP 工具：pull_pos_logs / get_pos_log_result / get_module_info / search_knowledge / get_database_schema / pull_backend_logs / list_datastore_sources / query_datastore（轮询接口 status/content 不逐次落明细，POS 拉取终态时回填最终结果到创建记录，保持一次工具调用一条明细）。
- AI 执行审计列表页新增「调用统计」折叠区块（双标签页）：按工具聚合调用次数/成功/失败/被拒/平均耗时/成功率进度条；按模型聚合 LLM 请求轮次/输入输出 Token/Token 占比（全局维度，懒加载）。
- 审计详情抽屉新增「调用链明细」时间线：本次分析的全部调用（MCP 工具 + LLM 轮次）按时间排序展示，卡片含序号（工具 `#n` / LLM 轮次 `Ln`）/标题（工具中文名或「LLM 请求·模型名」）/状态标签/耗时或 Token（`↑输入/↓输出`）/拒绝原因/结果指标胶囊，可折叠展开参数与结果摘要 JSON。
- 新增接口：`GET /system/aitaskexecution/{executionId}/call-records`（调用链）、`GET /system/aitaskexecution/tool-call-stats`（按工具聚合）、`GET /system/aitaskexecution/model-turn-stats`（按模型聚合）；响应雪花 ID 一律字符串化。
- 表结构：`ticket_ai_call_record`（一期建表时已预留 llm_turn 列，二期零改表接入）；建表 SQL `server/sql/20261118_ticket_ai_call_record.sql` 需手动执行后重启服务端。
- 审计写入为独立会话旁路：失败只告警不影响工具调用主流程；异常中断按 failed 兜底落库并保留真实异常信息；LLM 逐轮落库走同步桥接（AI 分析链路为后台线程无事件循环）。
- ⚠️部署：服务端重启 + 建表 SQL + Web 重建 dist + **客户端重打包**（逐轮回传在 Agent 侧，旧 Agent 不回传 llmTurns 仅少 LLM 明细，不影响主链路）。
- 2026-11-19 E2E 验证修复两个接口缺陷：统计接口路由被 `/{executionId}` 动态路径吞掉导致 404/422（已调整注册顺序）；工单维度参数 `ticketId` 未映射导致过滤不生效（已按 camelCase 契约修正）。
- 2026-11-19 补充：详情抽屉 `parseTime` 未导入导致展开调用链控制台报错白屏（已补 import）；工单详情「AI任务历史」操作列新增「调用链」按钮（任务有关联审计记录时显示）。
- 2026-11-19 重构：调用链明细改为**公用弹窗组件**（全局注册 `AiCallChainDialog`），三个入口统一打开同一弹窗、本地展示不跳页——审计列表操作列「调用链」按钮（仅「工单AI分析」类型任务显示）、详情抽屉「查看调用链」按钮、工单任务历史操作列「调用链」按钮；移除原先"工单页跳转审计页 + route.query 自动展开"的交互与兼容逻辑。
- 用户说明：[MCP 工具调用审计](../ticket_ai_mcp_call_audit.md)。
