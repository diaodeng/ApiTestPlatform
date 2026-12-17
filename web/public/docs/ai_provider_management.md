# AI Provider 管理说明

## 目标
统一管理多个 AI 提供商的接入配置，让工单 AI 分析、协同消息发起 AI、日志拉取后的自动 AI 分析都可以按需选择 Provider 或 Agent。

## 配置入口
- 路径：`系统管理 -> AI Provider管理`
- 菜单权限：`system:aiprovider:list`
- 按钮权限：
  - `system:aiprovider:query`：查看详情
  - `system:aiprovider:add`：新增
  - `system:aiprovider:edit`：修改
  - `system:aiprovider:remove`：删除

## 支持的配置项
- `providerCode`：Provider 编码，作为唯一标识。
- `providerName`：Provider 显示名称。
- `platformCode`：所属平台，例如 `openai`、`openai_compatible`、`azure_openai`、`anthropic`、`ollama`、`custom`。
- `apiProtocol`：API 调用协议，例如 `openai_chat_completions`、`anthropic_messages`。
- `supportedUsages`：允许的业务用途，例如工单轻量AI、工单AI分析、工单向量化、模型目录发现。
- `supportedExecutors`：兼容的执行器，例如服务端直连、Codex Worker、Claude Code Worker。
- `preferredExecutor`：默认执行器。当 Provider 的兼容执行器同时包含多个工单分析执行器（Codex / Claude Code）时，用于确定发起工单 AI 分析时的默认执行器；留空时默认取首个兼容执行器。
- `preferredAgentCode`：首选 Agent 编码，可选，用于分析任务默认回填对应 Agent。
- `defaultModel`：默认模型名称。当使用方未指定模型时，系统自动使用此默认模型。
- `providerLevel`：Provider 等级，用于区分优先级或分层管理。
- `baseUrl`：API 基础地址。
- `apiKey`：密钥，服务端加密存储。
- `connectionConfig`：协议连接扩展配置（JSON）。从 2026-09-30 起同时承载 Worker 运行时参数（传输协议/上下文窗口/思考档位等），推荐直接使用编辑弹窗中的"运行时参数"结构化表单填写，详见下方"Worker 运行时参数"章节。
- `workerEnv`：扩展环境变量，服务端会在 Worker 执行时一并注入。
- `enabled`：是否启用。
- `observabilityEnabled`：是否启用可观测上报，默认关闭。开启后工单 AI 分析会把任务级调用上报到可观测平台。
- `observabilityEndpoint`：OTLP 上报端点基础地址，例如 `https://agents.dmall.com/observe`。
- `observabilityAuthType`：鉴权类型，`bearer`（Agent API Key）或 `basic`（Langfuse `publicKey:secretKey`）。
- `observabilityApiKey`：鉴权密钥明文，服务端加密存储，编辑时留空表示保持不变。
- `observabilityServiceName`：上报的 `service.name`，留空默认 `ticket-ai-analysis`。

## 可用模型管理

每个 Provider 可以维护多个可用模型，供使用方按需选择。一个 Provider 对应一个 API 地址和密钥，但可以选择不同的模型（如 `gpt-4o` 做分析、`gpt-4o-mini` 做翻译）。

### 模型管理入口
- 在 Provider 编辑弹窗中，**”可用模型”**表格展示了该 Provider 下所有模型，包含：
  - **模型标识**（model_id）：如 `gpt-4o`、`claude-sonnet-4-20250514`
  - **展示名称**：模型的可读名称
  - **来源**：`远端`（从 API 自动发现）或 `手动`（人工添加）
  - **状态**：启用/禁用
  - **最近发现时间**

### 模型操作
| 操作 | 说明 | 权限 |
|---|---|---|
| 添加模型 | 手动输入模型标识，添加自定义模型 | `system:aiprovider:edit` |
| 从API刷新 | 调用远端 API 拉取最新模型列表并持久化，保留手动添加的模型，标记远端已消失的模型为禁用 | `system:aiprovider:edit` |
| 启用/禁用 | 控制模型是否在使用方页面的下拉选项中可见 | `system:aiprovider:edit` |
| 删除 | 仅支持删除手动添加的模型，远端模型不可删除 | `system:aiprovider:edit` |

### 模型选择规则
1. **默认模型**：Provider 编辑页可设置一个默认模型，使用方未指定模型时自动使用。
2. **使用方覆盖**：工单 AI 分析、同步自动化配置、协同消息等场景，选择 Provider 后可单独选择模型，留空则使用默认模型。
3. **模型下拉来源**：仅显示该 Provider 下已启用的模型，不跨 Provider 混用。

## 生效方式
- 工单 AI 分析弹窗可直接选择 Provider 和模型。
- 协同消息里可以指定 Provider 和模型，后续创建 AI 任务时会沿用。
- 日志拉取配置支持选择 Provider，自动 AI 启用时允许只选 Provider，不再强制只选 Agent。
- 同步自动化配置中，翻译、标题总结、知识提炼、AI 分类、同步提取、汇总通知 AI 解读等各 AI 配置段均支持独立选择 Provider 和模型。
- 如果 Provider 配置了 `agentCode`，前端会自动回填对应 Agent。
- 服务端会把 Provider 解析成 `providerEnv` 下发给 `client_new`，由 Worker 执行时注入环境变量。
- Provider 下发优先级为：当前选中 Provider 的核心连接配置（`apiKey`、`baseUrl`、`defaultModel`） > Provider 的 `workerEnv` 扩展配置 > Agent 工作区中已有的旧配置；因此切换或重试 Provider 时，旧的 Claude Code `.env` 和 Codex Provider 地址会被当前 Provider 覆盖。
- 若 Provider 里配置了模型名称，`client_new` 会把它补到 Worker 命令中作为模型覆盖值。

## 执行规则
- Provider 未启用时，提交任务会直接拒绝。
- Provider 与 Agent 都为空时，不允许启用自动 AI。
- Provider 优先级高于默认系统参数，但仍保留 Agent 兜底逻辑。
- 工单 AI 分析只使用 `ticket_analysis_worker` 用途的 Provider，执行器可选 `codex`（Codex Worker）或 `claude_code`（Claude Code Worker）；发起分析弹窗会按 Provider 的 `supportedExecutors` 收敛可选执行器，并按 `preferredExecutor` 回填默认值。
- Claude Code Worker 以 `claude -p` 非交互模式执行，采用只读权限模式（`plan`）与工具白名单（`Read,Grep,Glob,Bash(rg *)`）保证”只分析不改代码”。
- 模型名称在使用方页面选择后，会透传给协议服务，覆盖 Provider 的默认模型。如果配置段中 `modelName` 为空，则回退使用 Provider 的 `defaultModel`。

## 工单分析并发限制

- 2026-11-23 起并发由两层闸门控制，原「Agent 并发数」（配置键 `ticket.ai.agent.maxConcurrentTasks`，按单 Agent 派发槽位排队）已合并删除。
- 服务端总并发：`系统管理 -> AI 配置中心 -> 服务端并发数`（配置键 `ticket.ai.server.maxConcurrentTasks`，默认 `2`），限制所有 Agent 合计同时进入执行阶段的任务数，超出在服务端排队等待。
- Agent 本机并发：各 Agent 客户端「AI 设置 → AI 分析并发上限」（默认 `1`），限制本机同时运行的 Worker 进程数，超出在本机排队等待。
- 实际并发取两层最小值；适用范围为工单 AI 分析以及日志拉取后触发的自动工单 AI 分析。
- 调大并发数前应确认 Agent 主机、Codex/Claude CLI 和 Provider 的限流能力；若任务频繁断连或资源争抢，建议恢复为 `1`。

## Codex Worker 鉴权注意事项
- Agent 会为每次工单 AI 分析创建独立的任务级 Codex 配置目录，不直接修改本机全局 Codex 配置。
- 当执行器为 `codex` 时，Provider 的 `baseUrl` 和 `apiKey` 会同时写入任务级 `config.toml`、`.env` 与 `auth.json`；其中 `config.toml` 的 `experimental_bearer_token` 是 Codex CLI 实际请求的优先认证来源。
- 如果复制的本机 Codex 配置中残留 `experimental_bearer_token = “PROXY_MANAGED”` 或旧令牌，而 Provider 的 `baseUrl` 已切换到远端地址，Worker 可能返回 `401 Unauthorized: Invalid token`，即使同一 API Key 直接访问 Provider 的 `/models` 是正常的。Agent 会在启动 Worker 时覆盖该字段。
- 排查时查看 Agent 任务工作区的 `worker.stderr.txt` 和系统日志中的脱敏 `auth_diagnostic`：`/models` 探测返回 200 表示 API Key/基础地址可用，应继续排查 Responses 接口、模型或 CLI 配置；返回 401 才优先检查 Provider 密钥和权限。日志不会记录 API Key 明文。

## 可观测上报（OTLP）

### 功能说明

在 Provider 上开启"可观测上报"后，该 Provider 的每次工单 AI 分析都会生成一条任务级调用记录，上报到可观测平台（如水滴引擎 `https://agents.dmall.com/observe`）。平台上可以看到：

- **输入（INPUT）**：本次分析发送给 AI 的完整提示词。
- **输出（OUTPUT）**：AI 返回的分析结果 JSON。
- **Token 用量与成本**：按平台配置的模型定价自动计算。
- **会话（Sessions）**：按 `ticket-ai-task-{任务ID}` 聚合，一次分析一个会话。
- **错误与耗时**：失败任务带错误码/错误信息与执行耗时。

### 入口与配置

入口在"系统管理 → AI Provider 管理"的新增/编辑弹窗中，"可观测上报"开关默认关闭。

| 配置项 | 含义 | 默认值 | 说明 |
| --- | --- | --- | --- |
| 可观测上报 | 总开关 | 关闭 | 关闭时以下配置项隐藏但不会清空，重新开启后恢复显示 |
| OTLP端点 | 上报地址 | 无 | 填平台给出的基础地址（如 `https://agents.dmall.com/observe`），系统自动拼接 `/v1/traces`、`/v1/logs` 等子路径 |
| 鉴权类型 | 上报鉴权方式 | `bearer` | `bearer` 填平台生成的 Agent API Key；`basic` 填 Langfuse 集成页的 `publicKey:secretKey`（冒号拼接） |
| 鉴权密钥 | 上报凭据 | 无 | 加密存储，界面脱敏显示；编辑时留空表示保持不变 |
| Service名称 | 平台内的服务名 | `ticket-ai-analysis` | 建议留空使用默认值，便于统一筛选 |

### 上报内容说明

- 任务级上报始终包含：最终渲染的提示词全文、分析结果全文、Token 用量、耗时、模型名、任务/工单 ID、成功或失败状态。
- 任务级 span 由执行 Agent 的机器直连可观测平台上报（服务端只负责下发配置）：部分环境的服务端与可观测平台网络隔离（如测试服务端访问生产平台），而 Agent 机器天然可达平台。
- 失败任务同样会上报，便于在平台统计失败率与错误分布。
- 本机 CLI 原生遥测（Codex `[otel]` 托管段 / Claude Code OTEL 环境变量）已下线，平台数据仅来自任务级 span；旧工作区重试时客户端会自动清除历史残留的 CLI 遥测配置。
- 上报失败（如平台不可达）只记录服务端日志，**不会影响 AI 分析任务本身**。

### 示例

以水滴引擎为例：

1. 在平台"集成页"创建集成，得到 Agent API Key。
2. Provider 编辑弹窗中开启"可观测上报"。
3. OTLP端点填 `https://agents.dmall.com/observe`。
4. 鉴权类型选 `Bearer（Agent API Key）`，密钥填平台生成的 Key。
5. 保存后发起一次工单 AI 分析，到平台 Traces 页按 `service.name = ticket-ai-analysis` 筛选即可看到调用记录。

### 注意事项与常见问题

- **网络可达性**：任务级上报由执行 Agent 的机器发起，因此 Agent 机器必须能访问 OTLP 端点；服务端无需出网访问可观测平台（即使服务端与平台网络隔离也不影响上报）。
- **隐私**：提示词与结果全文会上报，如内容敏感请确认平台访问权限。
- **为什么看不到本机 CLI 的执行细节**：CLI 原生遥测已下线（CLI 自身 OTEL 批量导出会在平台拆出多行 trace 并重复计数 Token），平台仅保留任务级调用记录。
- **平台上 Sessions 页没有任务会话**：会话按 `ticket-ai-task-{任务ID}` 聚合，确认筛选时间范围覆盖任务执行时间。
- **Token 消耗图表为 0 但 span 有 Token**：平台的按分钟聚合图表依赖平台侧映射，任务级 Token 数值以任务详情为准。

## Worker 运行时参数（2026-09-30 新增）

在 Provider 编辑弹窗的"运行时参数"区块可以为工单 AI 分析 Worker 配置模型运行时行为。参数保存在 `connectionConfig` 中，随分析任务下发到本地 Agent，按执行器落到对应 CLI 配置。**全部留空时 Worker 保持默认行为，与历史任务一致。**

### 参数含义

| 参数 | 保存键 | 含义 | 默认（留空）行为 |
| --- | --- | --- | --- |
| Worker传输协议 | `wire_protocol` | Worker CLI 与模型网关之间的传输协议。可选 `openai_responses` / `openai_chat_completions` / `anthropic_messages` | 与 Provider 的 API 协议一致 |
| 思考档位 | `reasoning_effort` | 模型思考力度：`off` / `low` / `medium` / `high` / `max` | 由 Worker CLI 默认值决定 |
| 上下文窗口 | `context_window` | 模型上下文 token 数（如 262144），写入 Codex `model_context_window` | 沿用本机 Codex 模板 |
| 最大输出 | `max_output_tokens` | 单次输出上限 token 数 | 由 CLI 默认值决定 |
| 强制携带思考参数 | `thinking_required` | 勾选后执行器显式带上思考参数。glm 等"始终思考、不支持关闭思考"的渠道必须开启 | 不携带，由 CLI 决定 |

### 生效方式

- **Codex Worker**：Agent 把 `wire_protocol`、`context_window` 和思考档位写入任务级 `config.toml`（`wire_api`、`model_context_window`、`model_reasoning_effort` 等键），覆盖从本机 `~/.codex` 复制的模板值。`max_output_tokens` 不写入 Codex 未支持的配置键；当执行器为 Codex、实际协议为 OpenAI Responses 且配置了正整数上限时，Agent 会为本次任务启动仅 loopback 可访问的临时代理，把 `max_output_tokens` 注入真实 Responses 请求体，并在任务结束后恢复原 Provider 地址。Chat 协议、未配置上限的任务不启用该代理；代理启动或转发失败会明确失败，不静默直连。`max` 档位映射为 Codex 的 `xhigh`，`off` 映射为 `minimal`。`wire_protocol` 使用平台协议编码，服务端下发前会按本次执行器自动转换为 Codex 的 `wire_api` 原生取值（`openai_responses` → `responses`、`openai_chat_completions` → `chat`）。
- **Claude Code Worker**：思考档位通过命令行 `--settings` 传入思考 token 预算（`off`≈0 / `low`≈4k / `medium`≈10k / `high`≈24k / `max`≈60k）；`max_output_tokens` 当前不由 Claude CLI 消费，仅保留在任务快照中。
- 参数下发的完整快照记录在任务工作区 `context.json` 的 `workerRuntimeConfig` 字段，排查时可直接查看。

### Codex Responses 最大输出配置

1. 在 Provider「运行时参数」设置最大输出，或在具体模型的「能力参数」里覆盖；模型级优先。例如设置 `32768`，表示每次 Responses 请求最多使用该输出预算。
2. Worker 选择 Codex，并确认当前活动 Provider 使用 OpenAI Responses；未配置上限时不启用本机代理，仍由网关默认值决定。
3. 发起新任务后可在任务步骤/Agent 日志确认代理启动。代理只写入 `max_output_tokens`，原有工具调用与 SSE 流仍走同一上游，任务结束后自动释放本机端口。

```json
{"wire_protocol":"openai_responses","max_output_tokens":32768}
```

这是**单次响应上限**，不是整个任务的累计 token 配额；思考 token 也可能占用该预算。上限不是要求模型必须输出这么多，取值过低仍可能出现 `max_output_tokens` 截断。最终可接受范围由网关和模型决定，网关拒绝时会保留原 HTTP 错误。当前代理仅处理 Codex Responses；Chat 与 Claude 的这个配置不承诺透传生效。出现 `AI_OUTPUT_LIMIT_PROXY_ERROR` 表示本机输出参数代理启动、配置或传输失败，不会静默绕过限制直连，可检查 Agent 日志后重试。

### 典型场景：网关渠道协议不一致

部分网关渠道（如智谱 glm 系列）**只对 OpenAI Responses 协议放行，Anthropic Messages 协议返回 403**（Claude Code 会把它伪装成"模型不存在/404"）。此时应：

1. 该 Provider 的执行器选择 `codex`（Codex Worker），不要选 `claude_code`；
2. 运行时参数中"Worker传输协议"选 `OpenAI Responses`；
3. "思考档位"选 `max`（或 high/low），并勾选"强制携带思考参数"——否则任务会报"该模型始终思考，不支持关闭思考；请使用 low、high 或 max"。

### 模型级能力覆盖

Provider 级参数对该 Provider 下所有模型生效。由于**每个模型支持的传输协议、上下文窗口、思考档位可能不同**（如 glm 系列始终思考不支持 `minimal`/`medium`，其他模型可能只支持 Chat Completions 协议），同一 Provider 下可以为**每个模型单独设置**运行时参数：

**页面入口**：Provider 编辑弹窗 →"可用模型"表格 → 对应模型行的"能力参数"按钮，在弹窗中按模型配置传输协议/思考档位/上下文窗口/最大输出/强制思考。表格"能力参数"列显示该模型是"已配置"还是"跟随Provider"。保存后未设置的项自动回退 Provider 级"运行时参数"，模型级取值始终优先于 Provider 级。

**配置合并优先级**：模型级 `capability_overrides` > Provider 级 `connectionConfig` > 按 API 协议推导的默认值。合并结果随任务下发并记录在任务工作区 `context.json` 的 `workerRuntimeConfig` 字段。

**接口方式**（等价）：`PUT /system/aiprovider/{providerId}/model-catalog/items/{modelId}/capability`（权限 `system:aiprovider:edit`），请求体 `{"capabilityOverrides": {"reasoning_effort": "high"}}`，传 `null` 或空对象表示清空该模型的全部覆盖。

**注意事项**：
- glm 等"始终思考"渠道的思考档位只能配 `low`/`high`/`max`，配 `medium` 会被网关拒绝（与关闭思考同报错）；本机 Codex 模板默认档位是 `minimal`，因此该渠道**必须**显式配置模型级或 Provider 级思考档位。
- `thinking_required` 为三态：勾选=强制开启、半选（默认）=跟随 Provider 级、不勾=对该模型显式关闭。
- 重试与恢复等待的任务会沿用提交时刻的运行时参数快照，修改配置后需重试才会按新配置执行（对失败任务重试即可生效）。

### 失败错误信息透出（同日改进）

Worker 失败时，任务详情的错误信息现在直接展示 CLI 的具体报错，不再只显示"返回非零退出码： 1"：

- Claude Worker 失败：解析其结构化错误报文，按网关状态码给出明确错误码——`AI_PROVIDER_AUTH_FAILED`（401 密钥无效）、`AI_PROVIDER_ACCESS_DENIED`（403 无模型权限）、`AI_PROVIDER_MODEL_NOT_FOUND`（404 模型不存在或无权限）、`AI_PROVIDER_QUOTA_EXCEEDED`（429 配额），错误描述取自 CLI 原文；
- Codex Worker 失败：优先提取事件流 `turn.failed` 中的错误描述（如"该模型始终思考…"）；
- 两类 Worker 的 stderr 尾部告警（如 `strict mode` 参数提示、`unrecognized_model` 警告）会以诊断明细一并落到任务错误信息中，便于判断是否为配置告警而非致命错误。

## 变更说明
- 该能力已经接入工单 AI 分析、消息发起 AI、日志拉取自动 AI 三条链路。
- 后续如果新增流程节点，需要复用同一套 Provider 选择和下发逻辑。
- AI Provider 的角色权限现在已补齐目录和按钮级权限，启动时会自动同步到系统菜单表，角色权限设置页面可以直接勾选对应权限码。
- 支持一个 Provider 配置多个可用模型，使用方可按场景选择不同模型，实现”同一 API Key 不同模型”的灵活配置。
- 新增 Provider 级可观测上报配置（OTLP）：工单 AI 分析任务级调用（输入/输出/Token/耗时）上报可观测平台。详见”可观测上报（OTLP）”章节。
- 下线本机 CLI 原生遥测：移除”CLI原生遥测”开关与 CLI 侧 OTEL 注入，平台仅保留任务级上报，避免 CLI 批量导出拆分 trace 重复计数 Token。
- 2026-09-30：新增 Worker 运行时参数（传输协议/上下文窗口/思考档位/强制思考），支持网关渠道协议不一致场景（如 glm 渠道仅 Responses 协议可用）；模型目录支持模型级能力覆盖；Worker 失败时错误信息透出 CLI 具体报错与 stderr 告警，不再只显示退出码。详见”Worker 运行时参数”章节。
