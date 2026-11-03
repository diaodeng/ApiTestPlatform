# AI分析恢复链路修复：迟到结果空壳缓存与缓存复用Token永久丢失

## 背景（2026-11-03 生产现象）

服务端发布重启期间，一次 AI 分析任务的真实模型调用已由 Agent 完成（Worker 执行成功、Token 已真实消耗），但任务一直停在「恢复中（等待Agent补交）」；手动执行恢复扫描后任务被置败，日志报「恢复的迟到结果无法解析（响应键: []）」。手动重试后任务成功，但 Token 统计为 0——真实消耗在服务端审计中永久丢失。

## 根因

### 缺陷一：孤儿补交响应写入缓存口径错误

Agent 补交的响应是**业务裸响应**（顶层 `request_type`/`result`/`token_usage` 等键），而服务端正常链路写入 Redis 结果缓存的格式是**信封**（`{"statusCode": 200, "response": {业务载荷}, "message": "..."}`，由 `handle_response` 包装）。

服务端重启后 Agent 补交响应找不到等待方，走孤儿分片路径 `_stash_orphan_response_chunk`（`agent_controller.py`），旧实现把裸响应直接塞给 `HandleResponse.validate_transport_payload` 按信封模型校验——业务字段全部被 Pydantic 当 extra 静默丢弃，实际写入缓存的是 `response: null` 的空壳。恢复读取还原后业务载荷为空，恢复写回必然报「响应键: []」置败。

### 缺陷二：缓存复用 Token 无条件丢弃

重试时 Agent 发现工作区已有上次成功执行的 `result.json`，直接回传缓存结果（`cache_hit=true`，内含恢复出的 `token_usage`）。服务端旧逻辑对缓存命中**无条件丢弃** Token（防重复计入）。该防翻倍逻辑只在「原始审计已记录过这笔消耗」时才成立；补交超期置败等场景原始消耗从未入库，丢弃导致统计永久缺失。

## 修复内容

1. **孤儿缓存写入口径对齐信封格式**（`server/module_qtr/controller/agent_controller.py`）：`_stash_orphan_response_chunk` 攒齐分片后，按 `request_type` 装配 `AgentResponseWebUI` 内层模型，包装成与调度侧 `_store_result` 同构的信封再落缓存，`token_usage`/`cache_hit`/`result` 等字段完整保留。
2. **恢复读取识别空壳脏缓存**（`server/modules/ticket/service/ai/ticket_ai_analysis_service.py`）：`_load_recovered_agent_response` 对 `response` 缺失的缓存按无缓存处理（返回 None 交由正常流程执行），历史脏数据不再走必然置败路径。
3. **缓存命中 Token 按审计链去重判定**（同上文件）：新增 `_audit_chain_has_token_recorded`，沿重试审计链（`request_payload.prior_audit_execution_id`）回溯，带 200 层深度护栏防成环。两处缓存命中点（正常执行链 + 恢复写回链）统一改为：链上已有 Token 记录 → 丢弃（防翻倍）；链上从未记录 → 计入本次审计并在日志注明来源（防永久丢失）。

## 部署与验证

- 服务端改动，重启即生效；前端零改动、Agent 零改动、无库表变更。
- 测试：`tests/test_agent_chunk_registry.py`（孤儿信封口径回归）、`tests/test_ticket_ai_recovery_dirty_cache_and_token.py`（脏缓存按无缓存处理 / 审计链回溯 / 成环护栏 / 恢复写回 Token 计入与丢弃双分支）、既有 `test_ticket_ai_recovery_parse.py`、`test_ticket_ai_token_usage.py` 全部通过。

## 用户说明同步

- `web/public/docs/ticket_ai_analysis.md`「Token 用量统计」更新缓存复用 Token 的计入口径说明。
