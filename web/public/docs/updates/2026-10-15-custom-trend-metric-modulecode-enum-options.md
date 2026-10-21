# 2026-10-15 自定义趋势指标支持模块业务码与条件枚举选择

## 变更内容

工单同步自动化 → 统计与分类 → 自定义趋势指标：

1. **新增统计字段“模块业务码”（moduleCode）**：后端字段白名单（`TicketCustomMetricService.FIELD_REGISTRY`）与配置归一化白名单、`statisticFieldKeys` 合法 key 集合同步加入，取值为工单主表 `module_code` 列（已有索引，统计查询走索引）。
2. **条件匹配值枚举联动**：配置指标条件时，选择带枚举来源的字段（项目、模块、模块业务码、工单状态、内部优先级、来源），匹配值输入框自动切换为可搜索多选下拉，直接勾选枚举项，不再需要手工输入并猜测内部 ID。
   - 项目/模块下拉选项来自已有项目/模块选项接口，匹配值存储内部 ID（项目改名不影响命中，显示自动跟随新名称）；
   - 模块业务码下拉为“模块名 (code)”；状态/优先级/来源来自前端本地枚举常量；
   - 下拉仍支持手工输入（allow-create），无枚举来源的文本字段（根因分类等）行为不变。

## 影响范围

- 后端：`modules/ticket/service/stats/ticket_custom_metric_service.py`（FIELD_REGISTRY + moduleCode）、`modules/ticket/service/sync/ticket_sync_config_service.py`（两处白名单加 moduleCode）。
- 前端：`web/src/views/ticket/syncAutomation/index.vue`（字段选项加模块业务码；条件枚举选项懒加载与联动）。
- 匹配引擎、快照链路、通知链路零改动；存量配置不受影响。

## 使用提示

- 勾选字段需在“统计字段”复选框中选中后才出现在指标条件字段下拉里。
- 修改指标定义保存后，系统按 definitionRevision 自动补跑快照。
- 文档：`web/public/docs/ticket-sync-automation.md` § 7.4。
