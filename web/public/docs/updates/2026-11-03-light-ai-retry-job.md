# 2026-11-03 轻量AI超时失败定时补偿（方案B）与审计时长列

## 背景

昨日（11-02）已交付轻量AI超时可配置化与 `AI_TIMEOUT` 错误码结构化（见 [轻量AI超时可配置化](2026-11-02-light-ai-timeout-configurable.md)）。本次实施此前确认的方案B：定时补偿超时失败的轻量AI任务；同批修复⑥AI分类统计配置保存回退问题并给AI执行审计增加执行时长列。

## 变更内容

### 1. 轻量AI超时失败补偿任务（方案B）

- **重试服务**（新增 `server/modules/ticket/service/ai/ticket_light_ai_retry_service.py`）：
  - 扫描审计表时间窗内 `status=failed` 且 `error_code=AI_TIMEOUT` 的记录，任务类型白名单：统一提取/翻译/标题总结（其余任务触发链路有独立语义，不适合无脑重放）；
  - 按 (task_type, source_ref) 聚合去重，**同一工单同任务只补最新一次失败**；
  - 多层幂等防重：①同工单同任务在该失败记录之后已有成功记录 → 跳过；②历史补偿次数达上限（默认3次，以审计中来源类型 `light_ai_retry` 的记录数为天然计数器）→ 跳过留人工；③工单最近N分钟有更新（活跃保护）→ 本轮跳过防并发写覆盖；④工单侧同源缓存命中 → 跳过；
  - **用新数据重跑**：入参从工单当前行读取，不回放审计 request_payload 旧参；
  - 只重跑 AI 调用与字段写回（extra_data + 仅覆盖为空的基础字段），**不触发**群通知/多维表格自动化等同步副作用；
  - 失败审计记录永不改写，补偿结果以新审计记录呈现（source_type=light_ai_retry，审计中可区分）。
- **定时任务**（`scheduler_maintenance.py` 注册 `retry_light_ai_timeout`）：参数 windowHours(48)/batchSize(50)/maxRetryPerTicket(3)/activeMinutes(30)/syncScene(external_sync)，docstring 按统一模板编写并通过契约测试。
- **DAO**（`ai_task_execution_dao.py`）：新增失败候选扫描（时间窗+白名单）、后继成功判定、重试来源计数三个查询方法。
- **索引 SQL**（`server/sql/20261103_ai_task_execution_retry_index.sql`）：审计表新增 `(status,error_code,create_time)` 与 `(task_type,source_ref,create_time)` 两个复合索引（幂等可重复执行）。

### 2. ⑥AI分类统计配置保存回退修复

根因：该配置段走独立归一化方法 `normalize_ai_classification_config`（逐字段白名单重建），昨日新增的 `timeoutSec` 未纳入该方法，保存时被丢弃、读回恒为默认 90。连带发现 `modelName` 同样被丢弃（此前该段选了模型也保存不下来）。已补齐两字段的归一化。

### 3. AI执行审计执行时长列

- 后端：审计响应模型新增 `durationMillis`（终态更新时间-创建时间，含HTTP等待与解析的完整耗时；时钟回拨负值不展示）；
- 前端：审计列表新增"执行时长"列（人性化展示 ms/s/m+h），详情抽屉同步展示。

## 部署

1. **先执行索引 SQL**：`server/sql/20261103_ai_task_execution_retry_index.sql`；
2. 服务端重启生效；
3. 前端重建 dist 部署；
4. 在定时任务管理中登记 `module_task.scheduler_maintenance.retry_light_ai_timeout`，建议周期 1~2 小时，windowHours 设为调度周期 2 倍以上。

## 使用指引

- 任务说明见 [定时任务使用说明](../job_tasks.md) 「轻量AI超时补偿」小节；
- 达到补偿上限或反复失败的工单，在 AI 执行审计按错误码 AI_TIMEOUT + 来源类型 light_ai_retry 排查根因（多为 Provider 稳定性问题）。
