---
title: 系统管理域
type: entity
entity_category: service
source_type: code
canonical: true
knowledge_state: stable
confidence: high
freshness: 2026-05-20
created: 2026-05-20
updated: 2026-09-02
related_files:
  - server/module_admin/controller/user_controller.py
  - server/module_admin/controller/role_controller.py
  - server/module_admin/controller/menu_controller.py
  - server/module_admin/service/user_service.py
  - server/module_admin/service/role_service.py
  - server/module_admin/service/menu_service.py
  - server/module_admin/dao/user_dao.py
  - server/module_admin/dao/role_dao.py
  - server/module_admin/dao/menu_dao.py
  - server/module_admin/entity/do/user_do.py
  - server/module_admin/entity/do/role_do.py
  - server/module_admin/entity/vo/user_vo.py
  - server/module_admin/perms.py
---

# 系统管理域

系统管理域负责用户、角色、菜单、部门、岗位、字典、参数、公告、日志、在线用户、缓存和 API Key 管理。

```mermaid
graph TD
  A[系统管理控制器] --> B[服务层]
  B --> C[DAO 层]
  C --> D[(系统管理数据表)]
  B --> E[权限注册]
  B --> F[导入导出与日志]
```

## 主要子模块

- 用户管理、角色管理、菜单管理、部门管理、岗位管理。
- 字典管理、参数管理、通知公告、日志管理。
- 在线用户、定时任务、服务监控、缓存监控、API Key。
- AI Provider、AI 提示词、AI 配置中心、AI 执行审计（`server/module_admin/controller/ai_task_execution_controller.py`，列表权限 `system:aitaskexecution:list`、详情权限 `system:aitaskexecution:query`；权限定义在 `server/module_admin/perms.py`，启动时 `sync_registered_menus` 自动落库，新按钮需在角色管理中授权后可见）。
- AI Provider 可观测上报（2026-09-02）：Provider 支持配置 OTLP 上报端点与鉴权（`observability_*` 字段，密钥 Fernet 加密）；服务端在 `server/modules/ticket/service/ai/ticket_ai_observability_service.py` 只解析配置并经 providerEnv 下发，任务级 LLM span 由 Agent 侧 `client_new/services/ticket_ai_observability_service.py` 直连平台上报（`input.value`/`output.value`/`gen_ai.usage.*`，session=`ticket-ai-task-{taskId}`，旁路 best-effort）。本机 CLI 原生遥测（`observability_cli_enabled`：Codex config.toml `[otel]` 托管段、Claude Code OTEL 环境变量与 `TRACEPARENT`）已于 2026-09-30 下线——CLI 自身 OTEL SDK 批量导出会在平台拆出多行 trace 并重复计数 Token；`sys_ai_provider` 该列由 `server/sql/20260922_ai_provider_drop_observability_cli.sql` 清理，client_new 准备任务环境时自动清除历史工作区残留的 CLI 遥测配置。
- AI Provider Worker 运行时参数（2026-09-30）：`sys_ai_provider.connection_config` 与 `sys_ai_provider_model.capability_overrides`（模型级优先）承载 `wire_protocol`/`reasoning_effort`/`context_window`/`max_output_tokens`/`thinking_required`，纯解析逻辑在 `server/utils/ticket_ai_runtime_config_util.py`（`build_worker_runtime_config`），任务启动同步/异步链路把合并结果放入 `context_payload["workerRuntimeConfig"]` 下发；客户端 `client_new/services/ticket_ai_analysis_service.py` codex 分支 patch 任务级 config.toml（wire_api/model_context_window/model_reasoning_effort，max→xhigh）、claude 分支经 `--settings maxThinkingTokens` 传思考预算。保存校验 `AiProviderCapabilityService.validate_runtime_config`；模型级覆盖经 `PUT /system/aiprovider/{providerId}/model-catalog/items/{modelId}/capability` 维护。动机：ai-router 网关渠道存在协议不一致（glm 渠道仅 OpenAI Responses 放行、Anthropic Messages 403 且被 Claude Code 伪装成"模型 404"）与 glm 类"始终思考"渠道需显式思考档位。同日 Worker 失败错误透出：claude 失败报文（api_error_status/result）与 codex `turn.failed.error.message` 结构化解析优先于关键词分类，新增错误码 `AI_PROVIDER_ACCESS_DENIED`/`AI_PROVIDER_MODEL_NOT_FOUND`，stderr 尾部以 `AI_WORKER_STDERR_TAIL` 诊断并入任务错误信息（服务端透传无白名单，零配套改动）。
- 运行时参数快照与恢复（2026-10-13 修复）：此前 `_build_task_context_snapshot` 快照与 `_load_workspace_context_payload` 恢复均不处理 `workerRuntimeConfig`，导致 Provider 级配置从不随任务生效（Worker 按本机 Codex 模板 `minimal` 档位请求，glm"始终思考"渠道报"不支持关闭思考"，实锤任务 2060442021694464）。修复后快照保留该键、执行阶段（含重试/恢复等待）按 `user_config_keys` 从 `analysis_context` 恢复；glm 真实请求验证：不带 reasoning 或 low/high/max 均 200，minimal/medium 400。模型级能力覆盖已有页面入口：Provider 编辑弹窗"可用模型"表格"能力参数"列+弹窗（`web/src/views/system/aiprovider/index.vue`），模型目录项 VO 补返 `capability_overrides`。已知边界：`thinking_required` 客户端无实际消费方，Codex 链路靠 `reasoning_effort` 落 config.toml 生效。
- wire 协议按执行器转换（2026-10-14 修复，实锤 INC00002073584/任务 2060726885743616）：`wire_protocol` 是平台协议编码（`openai_responses` 等），而 Codex CLI `wire_api` 取值域只有 `responses`/`chat`，2026-09-30 链路上线时原样透传导致 Codex 读 config.toml 报 `unknown variant` 启动即崩（0.4s 退出，`AI_WORKER_EXIT_NONZERO`；模板原值 `responses` 反被覆盖为非法值）。修复分两层：服务端 `server/utils/ticket_ai_runtime_config_util.py` 新增 `convert_wire_protocol_for_executor()`（含 `CODEX_WIRE_API_MAP`），同步/异步任务提交链路按 `selectedExecutor` 转换后再落快照（codex 遇无映射编码剔除该键回退模板原值，claude 不消费保持透传）；客户端 `_patch_codex_runtime_config` 增加同一映射兜底（覆盖历史快照重试场景），无映射编码不写 `wire_api`。同日说明见 `web/public/docs/updates/2026-10-14-codex-wire-api-invalid-variant-fix.md`。

## 参见

- [模块全景图](../../concepts/module-landscape.md)
- [系统管理数据模型](../data-models/admin-core-models.md)

## 被引用

- [项目总览](../../overview.md)
- [模块全景图](../../concepts/module-landscape.md)
