---
title: 工单→人员映射（ticketAssignments）设计
type: feature
source_type: design
status: implemented
created: 2026-11-26
updated: 2026-12-13
---

# 工单→人员映射（ticketAssignments）设计

## 背景与目标

外部工单（尤其 ServiceNow 拉取的单）不携带人员信息，需要在**模块识别完成后按规则自动补位**当前处理人/一线人员/内部负责人；分配结果可通知到飞书会话并 @ 对应人。与群推送圈人规则（mentionRules）同构但职责不同：圈人规则只管"群消息 @ 谁"，本功能**写工单的人员字段**。

## 规则形态

```
规则 = { name, condition, currentAssignee{userId,email}, firstLine{...}, internalOwner{...} }
```

- **condition**：与群推送推送条件/圈人规则同引擎（`evaluate_ticket_condition`，字段见 `ticket_condition_fields_util`，支持 module_name/status/project_name 等 + has()/contains()/and/or），留空匹配全部；保存链路 strict 校验语法（与圈人规则同口径），运行时语法错误按不命中跳过；
- **人员槽位双来源**：userId（系统人员库选择，UserSelect）或 email（手动输入）。解析顺序：userId>0 → SysUser 按主键查；否则 email → 先按邮箱反查 SysUser（命中=系统用户），未命中=**纯外部邮箱人**（ID 置空、名称取邮箱前缀、邮箱保留供圈人）；
- **首条命中即停**（同圈人规则 first 策略）；三槽位全空的规则在保存时被剔除。

## 接入点与保护

- 接在 `detect_fields` 三路人员解析与防串人兜底之后：**仅对"角色名称为空"（外部无人员信号）的角色补位**——外部载荷带人（bitable/外部推送）→ 外部赢，规则不覆盖；外部有名但解析失败 → 保留外部名、ID 置空的防串人口径优先，规则不回填 ID；
- 条件求值字段 = 同步载荷字段为基底 + 本轮识别结果覆盖（模块/项目/商家/状态以识别值为准，`_build_assignment_condition_fields`）；
- 分派审计写 `detected.ticketAssignmentResult`（matchedRule/roles/appliedEmails），随 detected 进事件与审计；分派邮箱同步写 `extra_data.external_field_mapping`（currentAssigneeEmail/reporterEmail/internalOwnerEmail 键），供圈人规则/群推送 @ 按工单字段取邮箱。

## 分派通知（notifyOnAssign）

- **独立开关**（默认关）：分派实际生效（新建工单或人员字段变化）时通知；通知失败只记日志不影响同步；
- **只圈变更后的人**（2026-12-01 调整）：主链路按"同步前后三角色 (id,name) 六元组快照"逐角色对比计算 `changed_roles` 传入通知，仅 @ 变更后的角色对应人员（不再全量圈三个角色）；新建工单=规则角色全变更；角色被外部换人（当前值≠规则映射人）时不圈规则里配置的人（`resolve_assignment_changed_roles`，误圈防护）；`changed_roles` 为空（本轮无规则角色变更）→ 跳过通知（reason=no_changed_roles）；参数传 None=兼容旧调用按全量角色圈（仅测试使用）；
- **防重**：digest = sha256(ticketNo + **被圈角色集合**) 写 `extra_data.ticket_assignments.notificationDigest`——绑定被圈集合而非全量角色，保证后续其他角色变更时仍能再次通知；
- **@ 解析**：人员邮箱 → 飞书按邮箱查 open_id（query_feishu_user_by_email）→ 文本内嵌 `<at>` 标签；消息正文只列变更后的角色行；
- **发送路径**（与 AI 回帖 noAnchorStrategy 同构）：
  1. 有话题锚点（`ticket_group_push_anchor`）→ 直接回帖话题并 @；
  2. 无锚点 + `notificationChatIds` 已配置 → 直接发文本消息到这些群，首条成功消息写为锚点（后续可回帖）；
  3. 无锚点 + `createThreadIfMissing` 开 → 复用 `send_group_message_for_ai_reply`（现有群推送路由选群，含范围/场景/仅一次判定）建话题后回帖 @；
  4. 其余（无锚点且未开建话题）→ 记日志跳过；
- 凭证：groupPush appId/appSecret 优先，回退 feishuAuth；
- 模板：`{ticketNo}/{title}/{ruleName}/{mentions}` 变量，留空用内置默认（未带 @ 时自动追加 @ 到末尾）。

## 与圈人规则（mentionRules）的关系

**保留不删**。统一映射后工单人员字段就位，群推送 @ 走"四角色兜底"自然生效，通常无需再配圈人规则；mentionRules 继续覆盖特殊场景（如 @ 一个不在任何角色上的人）。

## 配置结构（ticket.sync.automation.ticketAssignments）

```json
{
  "enabled": false,
  "notifyOnAssign": false,
  "createThreadIfMissing": false,
  "notificationChatIds": [],
  "template": "",
  "rules": [
    {
      "name": "支付模块",
      "condition": "module_name == '支付'",
      "currentAssignee": {"userId": 12, "email": ""},
      "firstLine": {"userId": 0, "email": "l1@x.com"},
      "internalOwner": {"userId": 0, "email": ""}
    }
  ]
}
```

## 关键落点

| 项 | 位置 |
| --- | --- |
| 解析 | `TicketSyncFieldMappingService.resolve_ticket_assignment / resolve_ticket_assignment_person` |
| 接入 | `TicketSyncAutomationService.detect_fields` 尾部（`_build_assignment_condition_fields`） |
| AI 补模块重放 | `TicketSyncFieldMappingService.replay_assignment_after_module_fill`（`TicketAutoClassificationService._execute_classification` 模块回填后调用，异常隔离） |
| 邮箱快照 | `TicketSyncService.sync_external_ticket` payload 构建后 |
| 通知 | `TicketSyncGroupPushService.notify_ticket_assignment / resolve_assignment_changed_roles`（sync 主链路 commit 后调用，异常隔离） |
| 配置 | `TicketSyncConfigService.default/normalize_ticket_assignments_config`（strict 同保存链路） |
| 前端 | 同步配置页入库流程页签「①.5 工单→人员映射」卡片 |

## AI 补模块后重放（2026-12-03 INC00002356902 竞态修复）

**背景**：规则在同步入库时求值，SN 原始单不带模块（module_mapping.matched=false）→ 条件含 `module_name` 的规则不命中 → 落到条件为空的兜底规则（纯邮箱人）；AI 分类稍后补出模块但此前的链路不重放规则，后续 SN 轮次 snapshotHash 未变化跳过，错误归属固化（阿里云实锤 12 条 POS 单落给兜底人，另有 7 条因恰逢 SN 快照变化被自然治愈）。

**机制**：AI 分类模块名实际回填后调用 `replay_assignment_after_module_fill`：
- 补位口径（与主链路"外部带人→外部赢"对齐的变体）：只复写"当前处理人 id 为空"的纯邮箱兜底角色；id 有值（真实外部人员/已正确命中）一律不动；
- 首条命中即停，条件字段以 AI 补后的工单字段构建（module_name 为识别值）；命中规则 currentAssignee 解析出系统用户（userId>0）才复写，纯邮箱人槽位不覆盖（保持外部原文口径）；
- 复写生效时走 `notify_ticket_assignment` 分派通知（changed_roles=[currentAssignee] 只圈当前处理人；notifyOnAssign 开关控制；防重 digest/锚点复用既有实现；sync_scene 从 meta 解析工单真实场景，AI 补模块不是独立场景）；
- 整段异常隔离，重放/通知失败不影响分类结果。

存量修复：一次性脚本按同口径回刷（SN 直连 + classification_source='ai' + 处理人 id 空 + 规则命中 userId>0），阿里云 12 条已执行并验证。

## 池槽位粘性守卫与库内条件字段（2026-12-13 用户拍板）

**背景**：池选人是负载分层随机的**不确定结果**——同一条规则在工单后续更新（状态推进/描述修订/reopen 后 Assigned to 清空）时反复命中反复池选，会导致 reopen/无关更新换人；且静态规则的反复复写虽幂等，池形态槽位无任何防重机制（快照跳过是唯一闸门，任一字段变化即重算）。

**同规则粘性口径（拍板语义："命中的是同一条规则就不重算池人员，不同规则才重算"）**：
- 判定三条件取交集：① 库内留痕 `extra_data.assignment_rule_mark.rule` 与本次命中规则**同名**；② 库内该槽位有系统用户（id>0 且名称非空）；③ 该槽位在规则里配置为**池形态**（`mode=pool`；静态槽位不守卫——解析幂等且改配置需生效；纯状态规则无人员槽位，粘性集合为空 → 人员零改动且不写 mark）；
- 生效时池选人**不执行**（守卫在 `resolve_ticket_assignment` 内、池统计查询之前判定），槽位值 = 库内现值（`source=pool_sticky_kept`），审计 `stickyKept/stickySlots`；
- 不粘（重选）的分支：无留痕/留痕异名（规则切换纠错语义，覆盖 AI 补模块场景）、库内槽位无人（人工清空=显式要求重新分配）、新建单（existing_ticket=None）；
- 规则改名 → 留痕按名匹配失效一次 → 重选一次后按新名粘住（不引入规则 ID 体系）；
- 状态槽位不受粘性影响：每次命中照常应用（受 SN 状态守卫管辖：SN 状态文本未变时拦截，保护人工状态）；
- 附带收益：内部人工改派的工单在同规则命中时也保留人工指派（现状下会被池重选打回）。

**库内条件字段（支撑 reopen"只改状态"规则）**：`_build_assignment_condition_fields` 新增 `internal_current_assignee_id` / `internal_first_line_assignee_id` / `internal_internal_owner_id` 三键（库内人员槽位现值，无人=None；新建单不注入）。典型 reopen 规则（R1，置于规则列表最前）：`sourceSystem == 'snow_pull' and current_assignee_name == '' and internal_current_assignee_id > 0` → 仅配 status 槽位（如 handle_one）。纯状态规则 roles 为空 → 主链路 assignment_result 置 None → 人员不动、mark 不写（不打穿池规则留痕）。

**接入点**：
| 链路 | 改动 |
|---|---|
| `resolve_ticket_assignment`（field_mapping_service） | 新增 `existing_ticket` 参数 + `_resolve_pool_sticky_slots`（主链路/replay 共用守卫）；槽位解析跳过"归一化占位空槽位"（userId=0/email=''），纯状态规则不解析人员 |
| `detect_fields`（automation_service） | 新增 `existing_ticket` 可选参数；条件字段注入 internal_* 三键（`ticket_sync_automation_service.py`） |
| 主链路 `sync_external_ticket`（sync_service） | 查出的存量工单传入 detect_fields |
| replay `replay_assignment_after_module_fill` | `existing_ticket=ticket` 传入；条件字段补 internal_* 三键；粘性保留的槽位在复写循环里与现值相同自然跳过写库、仅刷 mark |

**mark 写入语义不变**：主链路仅"人员槽位实际生效"时写 `assignment_rule_mark`（纯状态规则不写）；sticky 保留时 roles 含现值人员 → mark 照常刷新（rule 名不变、appliedAt 更新），语义="人员仍是该规则的产物"。

**验证**：`tests/test_ticket_assignments.py` TestPoolStickyKeep 8 用例（同规则保留/异规则重选/无留痕/库内无人/新建单/纯状态规则/库内条件字段注入+reopen 求值）37 过；回归池 26 + SN 拉取/对账/ack 69 + 同步自动化/群推送/提取/SG 52 + 回写 32 全过；ruff 零新增问题。部署=服务端重启，无 SQL 无 dist。

## 已确认的口径决策（2026-11-26 用户拍板）

1. 纯邮箱人：ID 置空、名称取邮箱前缀；
2. 条件表达式与群推送推送条件同引擎；
3. 无话题时默认不建话题（createThreadIfMissing 默认关）；通知目标群默认走现有路由规则，notificationChatIds 可独立覆盖；
4. mentionRules 保留不删。

## 参见

- [工单外部同步与内网拉取流程](../flows/ticket-external-sync-flow.md)
- [ServiceNow 工单拉取设计](ticket-snow-pull-design.md)
