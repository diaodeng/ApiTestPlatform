# 2026-10-07 相似工单向量自动刷新机制补全

## 背景

工单详情页曾长期提示"当前工单向量已过期，等待自动刷新或手动重建后可查看相似工单"。排查确认生产库 3321 条有效工单中 316 条向量过期、125 条从未生成向量，且没有任何自愈路径。

根因有三处叠加：

1. **异步改造留下的缺口**：2026-09-30 异步化改造（阶段3c-4批4）把相似工单接口切到异步链路时，因当时 `vectorize_ticket_async` 尚未落地，移除了向量缺失/过期时的补偿刷新，只返回提示。改造后期异步零件补齐后，补偿刷新没有接回；同时唯一的同步补偿链路（详情 bundle 接口）已无任何前端调用方，成为死代码。
2. **内容变更写入点漏刷向量**：AI 分析完成（写入 `ai_analysis.analysis_summary`）、手动翻译描述（写入 `extra_data.ai_translation`）都会改变向量文本构成，但落库后均未刷新向量。自动分析的工单入库后向量必然过期一次。
3. **手动保存内联调用外部接口**：手动保存工单在保存事务内同步调用外部 Embedding 刷新向量，保存接口被拖慢。

## 变更内容

### 补全异步补偿刷新

- 新增 `TicketVectorRefreshService`（`modules/ticket/service/ai/ticket_vector_refresh_service.py`），统一收敛"内容变更提交后刷新向量"能力：哈希幂等（内容未变零外部调用）、失败只告警不抛出。
- 相似工单接口 `GET /ticket/{id}/similar-tickets` 在向量缺失/过期时，现在会在异步域内补偿刷新（await 外部 Embedding）后完成本次查询，提示变为"当前工单向量已刷新后完成相似工单查询"；外部服务不可用时回落原提示，下次查询自动重试。

### 内容变更写入点补齐刷新

- AI 分析结果落库后（正常执行与迟到结果恢复两条链路）自动投递向量刷新（后台独立会话，与案例索引同模式）。
- 手动翻译描述提交后内联刷新向量（翻译本身是慢接口）。
- 手动保存工单不再内联刷新向量，保存事务提交后投递后台刷新（按 `manualUpdate` 场景开关判断），保存接口不再被外部 Embedding 拖慢。

### 死代码清理

- 详情 bundle 接口（`GET /ticket/{id}`）移除相似工单查询部分（该接口已无前端调用方，相似能力由 `/similar-tickets` 接口承担）；删除无调用方的 `get_messages_services`（同步版）、`TicketReadService.get_similar_tickets`（同步版）、`search_similar_tickets_by_ticket`（同步版）、`get_ticket_embedding_context`（同步版）。
- 删除前端无引用的详情 bundle API 函数（web `getTicket`、app `getTicketDetail`）。
- 相似结果缓存策略修正：`missing/stale/error` 状态不写缓存（此前代码实际会缓存 missing/stale，与其注释矛盾，会挡住补偿重试），仅 `ready/disabled` 写缓存。

### 每日兜底重建

- 新增定时任务 `module_task.scheduler_maintenance.rebuild_ticket_similarity_embeddings`（参数 `pageSize` 默认 200、`forceRebuild` 默认 false），全量幂等重建过期/缺失向量，兜底收敛各链路漏刷与配置变更导致的全量过期。需在定时任务管理页面自行添加并配置执行时间（建议每日低峰）。

## 影响范围

- 相似工单查询：过期向量首次打开会多一次外部 Embedding 调用（正常百毫秒级），随后自愈；手动保存更快（不再等待外部接口）。
- `GET /ticket/{id}` 响应中不再包含 `similarTickets/similarEmbeddingStatus/similarEmbeddingMessage` 字段（该接口已无前端调用方，前端相似面板使用 `/similar-tickets` 接口）。

## 验证

- `pytest tests/ -k "ticket"`：441 通过（含移植到异步链路的补偿刷新与缓存策略测试）。
- `ruff check .`：592 错误，与改动前基线一致，零新增。
- 全库 grep 确认被删同步方法无残留引用。

## 注意事项

- 存量过期向量无需手动处理：首次查询/每日兜底任务均会自愈；若希望立即收敛，可在相似度配置页面手动执行一次全量后台重建。
- 每日兜底任务依赖定时任务管理页面配置，未配置前仅靠查询补偿刷新。
