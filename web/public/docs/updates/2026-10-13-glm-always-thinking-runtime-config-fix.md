---
title: GLM始终思考渠道运行时参数丢失修复与模型级能力参数页面
---

# GLM"始终思考"渠道运行时参数丢失修复与模型级能力参数页面（2026-10-13）

## 问题现象

Provider `shuidi`（水滴-agent，1000008）使用模型 `glm-5.3-flash-zp` 分析工单失败，报错：

> stream disconnected before completion: 该模型始终思考，不支持关闭思考；请使用 low、high 或 max。[2026101314231045a1c66793194819]

而 Provider 编辑弹窗的"运行时参数"里已经配置了"思考档位=high、强制携带思考参数"，配置看起来没有生效。

## 根因

两条链路缺口叠加：

1. **任务快照不含运行时参数**：`_build_task_context_snapshot` 构建写入 `ticket_ai_analysis_task.analysis_context` 的轻量快照时，没有保留 `workerRuntimeConfig` 键。排查实锤：3 条失败任务的 `analysis_context` 全部没有 `workerRuntimeConfig`（`JSON_KEYS` 可见全部键），且全表历史 0 条任务带过该键。
2. **执行阶段不恢复运行时参数**：`_load_workspace_context_payload` 从任务快照合并用户配置时，`user_config_keys` 列表缺 `workerRuntimeConfig`。

最终效果：Worker 拿不到服务端下发的思考档位，按本机 Codex 模板默认 `model_reasoning_effort = "minimal"` 请求，被 glm 网关拒绝（该渠道仅接受 low/high/max）。

## 真实请求验证结论（glm-5.3-flash-zp @ ai-router.dmall.com）

| 请求 reasoning.effort | 结果 |
| --- | --- |
| 不带 reasoning 参数 | 200 成功 |
| low / high / max | 200 成功 |
| minimal / medium | 400 "该模型始终思考，不支持关闭思考" |

结论：本机 Codex 模板的 `minimal` 正是报错来源；配置 `high` 是正确方案。

## 修复内容

### 服务端（server/）

- `ticket_ai_analysis_service.py`：
  - `_build_task_context_snapshot`：快照保留 `workerRuntimeConfig`（有配置时）；
  - `_load_workspace_context_payload`：`user_config_keys` 增加 `workerRuntimeConfig`，执行阶段（含重试/恢复）从快照恢复运行时参数。
- 新增回归测试 `tests/test_ticket_ai_runtime_config_snapshot.py`（快照保留/空值省略/执行恢复三用例）。

### 数据配置（生产库）

- `sys_ai_provider_model` 中 `glm-5.3-flash-zp` 写入模型级能力覆盖 `{"wire_protocol": "openai_responses", "reasoning_effort": "high"}`，经服务端 `validate_runtime_config` 校验后落库。
- 合并链路验证：模型级覆盖 > Provider 级 `connectionConfig`（`reasoning_effort=high`、`thinking_required=true`）正确合成；其他模型（deepseek/qwen）不受影响。

### 前端（web/）

- Provider 编辑弹窗"可用模型"表格新增"能力参数"列（已配置/跟随Provider）与"能力参数"按钮；
- 新增"模型能力参数"弹窗：按模型单独设置传输协议/思考档位/上下文窗口/最大输出/强制思考（`thinking_required` 三态：勾选=强制开启、半选=跟随Provider、不勾=显式关闭）；
- 调用既有接口 `PUT /system/aiprovider/{providerId}/model-catalog/items/{modelId}/capability`，未设置的键回退 Provider 级；
- `ai_provider_vo.py` 模型目录项 VO 补充返回 `capability_overrides` 字段。

## 遗留说明

- `thinking_required` 键在客户端（client_new）无实际消费方：Codex 链路靠 `reasoning_effort` 落 `config.toml` 的 `model_reasoning_effort` 生效，`thinking_required=true` 仅作为服务端合并语义保留；后续如需执行器显式携带思考参数需客户端补实现。
- 生产服务端需重新部署本次服务端修复后，失败任务重试才会带上运行时参数。
