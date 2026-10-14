---
title: Codex wire_api 非法取值导致 Worker 启动即崩修复
---

# Codex wire_api 非法取值导致 Worker 启动即崩修复（2026-10-14）

## 问题现象

工单 INC00002073584 使用 Provider `shuidi`（水滴-agent）+ 模型 `qwen3.8-flash-ali` + 执行器 `codex` 发起 AI 分析，Worker 启动 0.42 秒即退出，返回码 1，任务失败：

> AI Worker 返回非零退出码: 1
> Error loading config.toml: unknown variant `openai_responses`, expected `responses` in `model_providers.custom.wire_api`

2026-09-30 之前发起的分析任务不受影响（当时运行时配置链路尚未上线）。

## 根因

2026-09-30 提交 `6257723e`（运行时参数链路上线）引入：

1. 服务端按 Provider 的 API 协议（`openai_responses`）推导出运行时参数 `wire_protocol: "openai_responses"` 随任务下发；
2. Agent 客户端把它**原样透传**写入任务级 `config.toml` 的 `wire_api` 键；
3. Codex CLI 的 `wire_api` 取值域只有 `responses` / `chat`，不认识平台协议编码 `openai_responses`，读配置直接报错退出。

此前任务级 config.toml 从 `~/.codex` 复制的模板中 `wire_api = "responses"` 本来是正确的，运行时参数 patch 反而把正确值覆盖成了非法值。同批上线的思考档位有 `CODEX_REASONING_EFFORT_MAP` 映射（max→xhigh 等），wire 协议漏了同样的映射，属于同一改造的遗留缺口。

## 修复方案（服务端转换 + 客户端兜底）

- **服务端**（下发前转换，快照落库即为目标值）：`server/utils/ticket_ai_runtime_config_util.py` 新增 `convert_wire_protocol_for_executor()`，在同步/异步两条任务提交链路构建运行时配置后按本次执行器（`selectedExecutor`）转换：`openai_responses → responses`、`openai_chat_completions → chat`；codex 执行器遇到无映射规则的编码（如 `anthropic_messages`）直接去掉 `wire_protocol`，宁可回退模板原值也不写非法变体；claude 执行器不消费 wire 协议，保持平台编码透传。
- **客户端**（兜底，覆盖历史任务快照重试场景）：`client_new/services/ticket_ai_analysis_service.py` 的 `_patch_codex_runtime_config()` 增加同一份 `CODEX_WIRE_API_MAP` 映射，未转换的 `openai_responses`/`openai_chat_completions` 写入前转换；无映射规则的编码不写 `wire_api`，保留 config.toml 模板原值。

## 验证

- 服务端：`tests/test_ticket_ai_runtime_config_util.py` 新增 `TestConvertWireProtocolForExecutor` 6 个用例（编码转换/原生值保留/未知编码剔除/claude 透传/空执行器/空配置），连同既有快照测试 16 个全部通过。
- 客户端：模拟模板 config.toml 被运行时配置 patch 的 4 个场景验证通过（含 `anthropic_messages` 不写入、服务端已转换值原样写入），既有 `test_ticket_ai_codex_config_service.py`、`test_p0_async_facade.py` 回归通过。
