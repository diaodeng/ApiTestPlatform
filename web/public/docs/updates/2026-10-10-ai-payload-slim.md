# 2026-10-10 - AI 分析下发 payload 瘦身 + ai_sync_extract 停存执行痕迹

## 背景

客户端日志大行卡死排查发现：AI 分析任务下发（requestType=6）的单条"请求数据"日志行达 337~347KB，远超客户端增量读取的 256KB 窗口（该卡死已另行修复）。进一步拆解发现 payload 冗余严重：相似工单整包透传 ORM 行（含 30KB/条的 extraData 同步元数据）、顶层 ticket 与 context.ticket 字节级完全相同（41.5KB×2）、ai_sync_extract.meta 携带 22KB/条的提取输入快照。

## 变更内容（server 侧组装，DB 未动）

### 1. AI 下发 payload 裁剪（`ticket_ai_analysis_service.py`）

- 新增 `AI_TICKET_EXTRA_DATA_KEYS` / `AI_SIMILAR_TICKET_EXTRA_DATA_KEYS` 白名单常量与 `_slim_extra_data_for_ai` / `_slim_similar_tickets_for_ai` 辅助方法；
- `_build_agent_request_payload`：顶层 `ticket.extraData` 白名单裁剪（保留 `log_pull_hints`/`ai_sync_extract`/`ai_classification`；`ai_sync_extract` 只带 `result/applied/executedAt`，丢弃执行痕迹 meta）；下发 `context` 副本移除 `ticket` 键（与顶层完全重复，客户端零读取，服务端轻量快照/指纹组装读原始 context 不受影响）；
- `_build_context_payload` 与 `_build_context_payload_async`（同步/异步两份）：`similarTickets` 改走 `_slim_similar_tickets_for_ai`——只保留 `ticketId/ticketNo/title/description/categoryName/moduleName/score/ticketUrl` + 轻量 `extraData.ai_sync_extract.result`；
- 消费链路依据：客户端对 `extraData` 的程序化读取仅 `log_pull_hints`（日志摘要关键词）；Worker prompt 只引导读 messages/snapshots/similarTickets 的业务内容；`raw_payload`/`external_sync` 等同步元数据对 AI 无任何消费点。
- 实测：337KB → 约 56KB（**-80%**），已低于 256KB 增量读窗，此类"请求数据"大行从日志中消失。

### 2. `ai_sync_extract.meta` 停存执行痕迹（`ticket_light_ai_service.py`）

- `extract_ticket_sync_fields` 三个返回分支（缓存命中/新提取/失败）的 meta 不再携带 `sourceSnapshot`（提取输入快照，与同行 `extra_data.raw_payload` 33/33 字段完全重复，全代码库无读取方——更新对比由 `meta.sourceHash` 承担，每次用新鲜输入重算哈希比对，快照本体不参与判定）与 `raw_text`（与 result 重复的调试输出）；
- 不受影响：缓存判定（只读 `sourceHash/promptHash/success`）、提示词渲染（进程内变量）、执行审计链（`ai_task_execution` 表独立记录 token_usage 与响应）、字段回填（`apply_extract_to_sync_object` 只用 result）。

### 3. 附带修复

- `_build_agent_request_payload` 恢复 `@staticmethod`（签名全 keyword-only 且无 cls 形参，误改 classmethod 会因 CPython 隐式 cls 注入占第一个位置参数直接 TypeError），方法内改用显式类名调用辅助方法。

## 验证

- 真实大行 payload 直测：裁剪后结构断言全部通过（context 无 ticket、extraData 白名单、ai_sync_extract 无 meta、相似工单字段收敛），-80%；
- 端到端调用 `_build_agent_request_payload`（假 ORM mapping）验证下发副本裁剪生效；
- 相关测试套件 `test_ticket_sync_extract_state.py` / `test_ticket_ai_analysis_prompt.py` / `test_ticket_sync_mapping_boundary.py` 共 77 用例全部通过；
- server 全量测试 686 passed + 6 errors，stash 对照确认 6 errors 为存量顺序问题（不带本次改动同样出现）；
- `uv run ruff check` 两个改动文件全部通过。

## 明确不做

- 工单表 `extra_data` 存量数据清理（用户指定暂不执行；后续可评估 `JSON_REMOVE` 清理存量 sourceSnapshot，估算 87.1MB→约 68MB）；
- `raw_payload` 具体列精简（外部分类规则匹配与相似度画像在用，规则兼容风险中，收益不成比例）。

## 影响范围

- server：`modules/ticket/service/ai/ticket_ai_analysis_service.py`、`modules/ticket/service/ai/ticket_light_ai_service.py`，需后端发版生效。
- 客户端/前端无改动；AI 分析结果质量不受影响（下发内容均为 Worker 实际消费或 prompt 引导读取的业务字段）。
