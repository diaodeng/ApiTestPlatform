---
title: CLI原生遥测下线
---

# AI Provider 本机 CLI 原生遥测下线（2026-09-30）

## 变更概述

下线 AI Provider 的"CLI原生遥测"（`observability_cli_enabled`）能力。CLI 自身 OTEL SDK 的批量导出会在可观测平台按 POST 拆成多行 trace 并重复计数 Token；任务粒度的上报（输入/输出/Token/耗时）已由 Agent 侧任务级 span 承担，CLI 原生遥测不再提供额外价值反而污染平台数据，因此整体移除。

## 变更内容

- **前端**（`web/src/views/system/aiprovider/index.vue`）：移除 Provider 新增/编辑弹窗中的"CLI原生遥测"开关表单项与表单默认值。
- **服务端**：
  - `server/module_admin/entity/do/ai_provider_do.py`：删除 `observability_cli_enabled` 列定义。
  - `server/module_admin/entity/vo/ai_provider_vo.py`：删除对应 VO 字段与归一化逻辑。
  - `server/module_admin/service/ai_provider_service.py`：可观测配置校验不再读写该开关。
  - `server/config/get_db.py`：启动自动补列列表移除该列。
  - `server/modules/ticket/service/ai/ticket_ai_analysis_service.py`：`providerEnv` 不再下发 `CODEX_OTEL_ENABLED`、`CLAUDE_CODE_ENABLE_TELEMETRY`、`OTEL_*_EXPORTER` 与 `TRACEPARENT` 等 CLI 遥测变量；基础 OTLP 配置（供 Agent 任务级 span 上报）保持不变。
- **客户端**（client_new）：
  - `ticket_ai_codex_config_service.py`：`apply_otel_config` 改为 `remove_otel_config`，仅用于清除历史任务级 `config.toml` 中的 `[otel]` 托管残留块。
  - `ticket_ai_analysis_service.py`：Codex 任务目录准备时清除历史 `[otel]` 残留；Claude Code `.env` 不再写入 OTEL/TRACEPARENT，并主动清除历史遗留遥测变量。
  - `ticket_ai_observability_service.py`：任务级 span 上报超时由 5s 放宽到 15s，避免公网网关"已摄取但响应慢"导致整条任务数据在平台丢失。
- **数据库**：新增清理脚本 `server/sql/20260922_ai_provider_drop_observability_cli.sql`（删除 `sys_ai_provider.observability_cli_enabled` 列）。历史迁移脚本 `20260902_ai_provider_observability.sql` 保持原样，新库按顺序执行先加后删，最终结构一致；未执行清理脚本也不影响运行（列保留为死列，代码不再读写）。

## 影响

- 平台可观测数据只保留任务级 span；本机 Codex / Claude Code 的细粒度执行 span 不再上报。
- 旧工作区重试时，客户端会自动清除残留的 CLI 遥测配置（`[otel]` 段与 `.env` 遥测变量），不会再向平台重复上报。
- AI Provider 配置界面不再显示"CLI原生遥测"开关。
