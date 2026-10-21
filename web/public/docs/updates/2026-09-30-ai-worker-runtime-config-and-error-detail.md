# 2026-09-30 Worker 运行时参数与失败错误透出

## 背景

工单 INC00002056334 AI 分析连续失败：claude_code 执行器报"模型不存在(404)"，实际是 ai-router 网关对 `glm-5.3-flash-zp` 渠道只放行 OpenAI Responses 协议、Anthropic Messages 协议返回 403（被 Claude Code 伪装成 404）；此前一次 codex 执行器则报"该模型始终思考，不支持关闭思考；请使用 low、high 或 max"。同时失败任务的错误信息只显示"AI Worker 返回非零退出码： 1"，真实报错只在 Agent 本地文件里，排查成本高。

## 变更内容

### 1. Worker 失败错误信息透出（仅客户端）

- `client_new/services/ticket_ai_analysis_service.py` 新增 `_extract_claude_error_payload`：解析 Claude Code `--output-format json` 失败报文（`is_error`/`api_error_status`/`result`/`terminal_reason`），按状态码映射错误码：401→`AI_PROVIDER_AUTH_FAILED`、403→`AI_PROVIDER_ACCESS_DENIED`（新）、404→`AI_PROVIDER_MODEL_NOT_FOUND`（新）、429→`AI_PROVIDER_QUOTA_EXCEEDED`，错误描述取 CLI 原文。
- 新增 `_extract_codex_turn_failed_error`：扫描 Codex JSONL 事件流的 `turn.failed.error.message`，不再依赖 `stream disconnected` 关键词碰巧命中。
- 新增 `_extract_stderr_tail`：stderr 尾部非空行摘要（≤800 字符）以 `AI_WORKER_STDERR_TAIL` 诊断并入失败信息；服务端 `_summarize_failure_diagnostics` 会把它拼进任务 error_message，零服务端改动。
- `_classify_worker_failure` 增加 `provider_type` 参数，结构化解析优先于关键词匹配。

### 2. Worker 运行时参数（服务端 + 客户端 + 前端）

配置保存在 `sys_ai_provider.connection_config`（Provider 级）与 `sys_ai_provider_model.capability_overrides`（模型级，优先），支持键：

| 键 | 含义 | 下发效果 |
| --- | --- | --- |
| `wire_protocol` | Worker 传输协议（openai_responses / openai_chat_completions / anthropic_messages） | Codex config.toml `wire_api`；未配置回退 `api_protocol` |
| `reasoning_effort` | 思考档位 off/low/medium/high/max | Codex `model_reasoning_effort`（max→xhigh、off→minimal）；Claude 经 `--settings` 传思考 token 预算 |
| `context_window` / `max_output_tokens` | 上下文窗口 / 最大输出 | Codex `model_context_window` / `model_max_output_tokens` |
| `thinking_required` | 强制携带思考参数（glm 类渠道） | 提示执行器必须显式带思考参数 |

- 服务端：新增 `server/utils/ticket_ai_runtime_config_util.py`（纯解析合并，模型级 > Provider 级 > api_protocol 推导）；任务启动同步/异步两条链路在选中 Provider 后把合并结果放入 `context_payload["workerRuntimeConfig"]` 下发；`AiProviderCapabilityService.validate_runtime_config` 在 Provider 保存（同步+异步新增/编辑）时校验结构与取值。
- 模型级能力覆盖：`sys_ai_provider_model.capability_overrides`（既有列，原先无读写）启用；DAO 新增 `update_provider_model_capability(_async)`；Service 新增 `update_model_capability_async`（保存前走运行时配置校验）；Controller 新增 `PUT /system/aiprovider/{providerId}/model-catalog/items/{modelId}/capability`（权限 `system:aiprovider:edit`）。
- 客户端：请求解析读取 `workerRuntimeConfig`；codex 链路 `_prepare_codex_home`/`_patch_codex_runtime_config` 把三件套 patch 进任务级 config.toml（在 provider 地址/密钥 patch 之后应用）；claude 链路 `_build_worker_command` 按档位映射思考预算后经 `--settings {"maxThinkingTokens": N}` 下发；补救重试（resume）路径同样生效。
- 前端：`web/src/views/system/aiprovider/index.vue` Provider 编辑弹窗新增"运行时参数"结构化区块（协议下拉/思考档位下拉/上下文与最大输出数字输入/强制思考勾选），与"协议配置"JSON 双向同步（编辑回显 `syncRuntimeDraftFromConfigText`、提交 `syncRuntimeDraftIntoConfigText`）。

## 影响面

- 存量 Provider `connection_config` 均为 null：合并结果仅含 `wire_protocol`（由 api_protocol 推导），运行时行为与历史一致。
- 服务端错误码透传无白名单，新错误码无需服务端配套改动。
- 未变更：Provider 保存契约（协议/用途/执行器组合校验）、可观测上报、日志拉取链路。

## 验证

- `pytest tests/test_ticket_ai_runtime_config_util.py` 7 用例通过（含 glm 故障场景）；
- 真实故障报文回放验证：404 → `AI_PROVIDER_MODEL_NOT_FOUND`；
- `ruff check` 全部改动文件无新增违规（基线对比）；
- 前端 `vite build` 通过。
