# 2026-11-02 轻量AI超时时间可配置化与超时错误码结构化

## 背景

生产环境轻量 AI（统一提取、翻译、标题总结、状态总结、AI 分类统计、知识提炼）审计数据显示：约 7 万条记录中有 7 千余条失败，且基本都是超时。此前超时时间写死为 60 秒（`TicketLightAiService.DEFAULT_TIMEOUT_SEC = 60`），无任何配置化入口，无法按任务或环境调整。

## 变更内容

### 1. 超时时间可配置化

- **配置服务**（`ticket_sync_ai_config_service.py`）：6 个轻量 AI 配置段（`aiSyncExtract` / `translateConfig` / `titleSummaryConfig` / `statusSummaryConfig` / `aiClassification` / `knowledgeConfig`）各新增 `timeoutSec` 字段；新增 `normalize_timeout_sec` 归一化（非法值回退默认，边界 10~600 秒），默认值 **90 秒**（原 60 秒）。
- **解析链路**：`resolve_task_settings` / `resolve_task_settings_async` 返回值从三元组扩展为四元组（provider, model, prompt, timeout），已排查全部调用方无遗漏。
- **轻量 AI 服务**（`ticket_light_ai_service.py`）：6 个任务方法全部把配置中的超时秒数透传到 `_call_model_api` / `_call_model_api_async`，覆盖同步与异步两条链路。
- **前端**（工单同步自动化配置页）：6 个配置段各新增"调用超时(秒)"数字输入框（10~600，步长 10），读写与提交归一化均已接线。

### 2. 超时错误码结构化

- 审计表 `sys_ai_task_execution` 已有 `error_code` 列但从未写入。本次新增 `_resolve_error_code` 判定：沿异常链逐层解包，命中 httpx 超时异常（`TimeoutException` / `ConnectTimeout` / `ReadTimeout` / `WriteTimeout` / `PoolTimeout`）时写入 `AI_TIMEOUT`。
- 7 处失败审计落库点（6 同步 + 1 异步）全部接入；成功/跳过态显式置空错误码防残留。
- AI 执行审计查询模型与 DAO 支持 `errorCode` 精确筛选，供后续补偿任务与页面筛选使用。

### 3. 说明

- 本次仅实施"超时可配置化 + 错误码结构化"（方案A）；**定时补偿任务（方案B）尚未实施**，已确认设计要点：按工单聚合去重只取最新失败、用当前工单数据重跑（非旧参回放）、执行前二次校验 + 剔除活跃工单防并发覆盖。
- 配置存储在既有 `ticket.sync.automation` JSON 配置中，无需迁移 SQL；未配置 `timeoutSec` 的存量配置自动按 90 秒生效。

## 部署

- 服务端重启生效；前端需重新构建部署。
- 无数据库变更。

## 使用指引

- 配置入口与各任务默认值见 [工单轻量 AI 使用说明](../ai_ticket_light_ai.md) 第 7.3 节。
- 建议先在 AI 执行审计按错误码 `AI_TIMEOUT` 筛选观察失败量，再决定是否调大对应任务的超时时间。
