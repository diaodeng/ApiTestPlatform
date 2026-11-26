---
title: 工单字段归属规则（ticketFieldRules）设计
type: feature
source_type: design
status: implemented
created: 2026-11-26
updated: 2026-11-26
---

# 工单字段归属规则（ticketFieldRules）设计

## 背景与目标

ServiceNow 工单的商家/模块/门店归属需要多字段组合判断（如 `location` 判商家 + 报告人/门店账号判地区），现有关键词映射（projectMappings/moduleMappings 按 ticketVender/ticketModle 单字段关键词匹配）表达不了组合逻辑。本功能新增**条件表达式 → 直接写归属字段**的规则段，与工单→人员映射（ticketAssignments）平行独立（一个写人、一个写归属），条件引擎相同。

## 架构：字段三层与判断时机

```
外部 SN 原始字段（location/u_site/requested_for/caller_id…）
  →① fieldMappings 搬运 → 外部同步字段（targetField 名：ticketVender/ticketStore/reporterName…）
       —— 仅搬运，值仍是 SN 显示文本
  →①.5 规则层（ticketFieldRules）：条件命中直接写归属（projectId/moduleId/ticketStore）
       —— 条件字段 = 工单模型字段 ∪ 外部字段映射快照键（targetField 名），识别结果优先
  →② 识别链（detect_fields 关键词链）：规则未命中时的兜底（存量配置零影响）
  →③ 内部字段落库（project_id/module_id/store_id）
```

- **条件字段集并入快照键**（`_build_assignment_condition_fields` 增加 `snapshot_keys`）：`external_field_mapping` 快照的 targetField 键补充进条件字段（不覆盖模型已有键，识别结果优先）——任意外部字段经 fieldMappings 搬运后即可在规则条件中引用；
- **规则优先级**：规则命中 > projectMappings/moduleMappings 关键词链 > 保留外部原始文本；规则 projectId/moduleId 按主键直查 HrmProject/HrmModule（不存在/停用记告警走原链兜底），ticketStore 覆盖门店文本供门店解析链；
- **门店双源裁决已存在**：`u_site→ticketStore` 命中门店配置则采信；未命中的单由 AI 同步提取（aiSyncExtract storeName）在延后后处理回填（`apply_extract_to_sync_object` + `select_store_id` 选择裁决 + 重跑 detect_fields），两侧都能匹配门店配置做客观裁决，无需新代码。

## SN 拉取配套（零代码配置项）

- 字段白名单补 `requested_for`/`requested_for.email`/`u_site`/`location`；
- 默认映射补 `requested_for→reporterName`（incident 无此字段空值跳过、sc_task 无 caller_id，申请人/报障人统一落报告人）；
- 零代码配置：`location → ticketVender`（商家判断源，显示值如 `Hong Kong - 7-Eleven`）+ projectMappings 关键词；`u_site → ticketStore`（门店名+编码，如 `1434 Island Lodge (SEHK-1434F)`）。

## 配置结构（ticket.sync.automation.ticketFieldRules）

```json
{
  "enabled": false,
  "rules": [
    {
      "name": "香港711",
      "condition": "contains(ticketVender, '7-Eleven') and contains(reporter_name, 'SEHK')",
      "assignments": {"projectId": 3, "moduleId": 0, "ticketStore": "SEHK-1434F"}
    }
  ]
}
```

- 保存链路 strict 校验条件语法（同圈人规则）；运行时语法错误按不命中跳过；首条命中即停；assignments 全空的规则保存时剔除。

## 关键落点

| 项 | 位置 |
| --- | --- |
| 解析 | `TicketSyncFieldMappingService.resolve_ticket_field_rules` |
| 接入 | `detect_fields` 头部（项目/模块/门店解析之前，规则短路优先） |
| 条件字段 | `_build_assignment_condition_fields`（snapshot_keys 并入） |
| 配置 | `TicketSyncConfigService.default/normalize_ticket_field_rules_config`（strict 同保存链路） |
| 前端 | 同步配置页入库流程页签「①.6 工单字段归属规则」卡片 |

## 参见

- [工单→人员映射设计](ticket-assignment-rules.md)
- [ServiceNow 工单拉取设计](ticket-snow-pull-design.md)
