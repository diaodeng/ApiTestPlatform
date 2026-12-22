---
title: 工单→人员映射（ticketAssignments）设计
type: feature
source_type: design
status: implemented
created: 2026-11-26
updated: 2026-12-22
---

# 工单→人员映射（ticketAssignments）设计

## 目标与口径

产品仅有一个“工单→人员映射”入口，位于同步配置“入库流程”页签。规则负责当前处理人、一线人员、内部负责人，报告人独立。

SN/SG来源的外部人员字段保存为来源事实，不直接覆盖内部三槽位。规则是最终自动分派权威；首条有效人员规则命中后，实际配置且解析成功的槽位按规则写入。未配置的槽位保留；无规则命中时新单为空、存量保留内部值。其它外部来源的既有显式人员契约保持兼容。

人工字段锁和全局CAS版本列本轮暂缓。人工改人或改状态后，未来有效自动规则仍可能更新，不能把“有值”当作永久冻结标记。

## 字段与身份

| 角色 | 主表字段 | 最终身份域 |
| --- | --- | --- |
| currentAssignee | current_assignee_id/name | assignment_identity.currentAssignee |
| firstLine | first_line_assignee_id/name | assignment_identity.firstLine |
| internalOwner | internal_owner_id/name | assignment_identity.internalOwner |

最终身份为 `{userId,name,email}`，与 `external_field_mapping` 中的来源原始姓名/邮箱分开。最终ID、姓名、邮箱须成组更新；明确无ID的规则邮箱人员不能沿用旧ID。

消费者通过 `ticket_assignment_identity_util` 校验身份快照与当前主表ID/姓名一致后使用邮箱。不匹配时只按当前内部用户ID补查，或按当前姓名唯一匹配飞书群成员；不回退来源旧邮箱。内部槽位为空不恢复外部旧人。报告人与一线分别解析，不能拿报告人的open_id填一线。

## 规则处理

人员槽位支持：

- 内部系统用户ID；
- 邮箱，命中系统用户则用该身份，否则保留纯邮箱人员；
- 人员池，复用在手量、阈值、上限和兜底选人。

三个角色的人员池共用 `TicketDao.count_pending_by_assignees`，从未删除工单中按 `first_line_assignee_id` 过滤池成员并分组。转交当前处理人不转移负载，一线人员变更后下次统计按新值计算。一线 ID 缺失时不按姓名、邮箱或当前处理人补算。仅匹配 `extra_data.external_field_mapping.customerExternalStatus`，不回退外部原文或内部状态。槽位 `customerStatuses` 为空时由选人服务提供默认清单，DAO 去首尾空格并忽略大小写匹配。

SN/SG 拉取和模块回填重放都先按 `rolePolicies` 逐角色判断能否分派，默认 `fill_empty` 保留已有 ID、姓名或身份邮箱的角色，覆盖模块不会绕过该判断。只有实际池选才查询负载。统计字段不写入池配置或规则摘要，保留旧 `nonTerminalStatuses`，未指定客户清单时归一化不增加新键。升级不主动重派，显式修改清单仍属于规则变更。

条件引擎复用 `evaluate_ticket_condition`。模块/项目/商家使用识别后值，SN外部事实条件读取标准字段；不要用已经被内部规则覆盖的姓名代替SN真实assigned_to。

SN/SG 拉取链路本轮模块/商家映射未命中时，源系统原文会透传为识别值；库内已有定案模块或商家时，求值改用库内定案值替换透传原文（与模块守卫 `TicketSyncModuleGuardService` 保留口径一致，实例：AI 已归类的含 POS 定案模块的 SG 单被队列原文顶回，兜底规则每轮复写一线并发变更通知）。映射命中轮维持识别值优先。

新人员留痕保存规则语义摘要 `semanticKey`。同语义池槽位保留已分配用户；改规则显示名不重新池选，改变条件或人员配置可重评。旧留痕仍按规则名称兼容，不批量重算历史单。统一选人开关继续让同规则多个池槽位共享一次选择。

池满兜底无人向下流（2026-12-18）：命中规则的全部已配置人员槽位解析失败（池满 cap 剔除光且未配兜底、兜底人或静态人解析失败）时，本规则视作未产出人员，级联继续向下求值后续规则，只向下不回头；任一槽位成功仍按命中处理（部分成功不级联）。配套留痕规则优先：留痕规则条件仍命中时其前面**含池槽位**的规则让位（池重选不确定，防级联落定单被洗回池里），前置纯静态规则不让位（模块回填等纠错仍可切到更精确的前置规则）；留痕规则条件不再命中或 semanticKey 失配不让位，纯状态规则留痕不触发让位。主链路与 replay 共用 `resolve_ticket_assignment`，语义自动一致。

人员所有权守卫（2026-12-18）：留痕同时作为"当前人员由人员规则写入"的所有权凭证。人工编辑/指派/流转自动指派变更人员槽位时清留痕并重建身份快照（值无变化不清，保护池粘性；纯外部人同名沿用旧邮箱、异名置空）；解析层对"槽位持有系统用户(id>0)且无有效留痕"的槽位跳过不写，空槽位照常补位，纯姓名值不拦截（邮箱兜底纠错保留）。主链路留痕仅在真实落人（roles 非空）时写入，纯状态命中不留痕，与 replay 写入口径一致。

旧规则状态与 SN 未指派事件归一化为独立的内部状态策略。人员规则只解析人员，纯状态条目不占匹配顺序。原人员留痕摘要含旧状态输入，归一化后通过 identitySalt 固定这部分摘要，防止部署后首次拉取误判人员规则已变更。

## 服务边界与调用

| 职责 | 模块 |
| --- | --- |
| 外部事实、客户状态派生 | ticket_external_facts_service.py |
| 当前表处理组只读核验 | ticket_external_group_scope_service.py |
| 规则人员身份解析 | ticket_assignment_identity_service.py |
| 人员规则/池粘性 | ticket_assignment_rule_service.py |
| 合并人员与人员留痕 | ticket_assignment_decision_service.py |
| 模块变化后重评 | ticket_assignment_replay_service.py |
| 内部身份只读校验 | util/ticket_assignment_identity_util.py |
| 主同步字段组装 | ticket_sync_automation_service.py / ticket_sync_payload_service.py |

不保留旧 `TicketSyncFieldMappingService.resolve_ticket_assignment*` 或 `replay_assignment_after_module_fill` 的转发入口；调用方和测试使用新服务。

### 主同步

状态由[直连生命周期](ticket-sync-lifecycle.md)中的统一决策维护，人员映射只提交人员字段和留痕。

主同步对 `service_now_pull` 只更新来源快照白名单，保留独立ack字段；外部字段映射保留独立SLA值/采集时间含显式None。本轮缺失分组范围和指派字段按未知处理，不使用旧值冒充新事实。

### 模块回填重放

AI或表格回填改变模块条件后调用独立重放服务，显式传配置；锁定刷新最新ORM，再按最新模块和来源事实重评，避免旧JSON覆盖并行ACK/SLA。SN/SG新建空人员单即使没有规则留痕，也允许首次分派；来源不明且已有人员的历史单保守保留。

重放不自行实现第二套人员条件或池规则。只更新人员身份和规则留痕，并向调用方返回实际 `changedRoles`。通知在提交后按这些角色发送。

## 分派通知

- `notifyOnAssign` 控制开关，通知失败不回滚已提交人员。
- 只圈实际变化后的角色；角色未变化不发换人通知。
- 有话题锚点回帖；无锚点按独立通知群或现有建话题配置执行。
- 邮箱解析为飞书open_id，同人去重。
- `mentionRules` 继续用于特殊圈人场景，不决定工单人员。

## 验证与边界

覆盖规则解析、池粘性、语义改名、主同步/重放一致性、原文快照与最终邮箱分离、纯状态规则不截断、事件连续观察、终态重开、未知组范围、ACK/SLA保留及新建空槽首次分派。

SQLite与mock验证业务和数据合并；未执行生产SN/飞书写入或生产数据库锁测试。字段锁、历史人工来源补齐、全入口CAS不在本轮交付范围。

## 参见

- [统一实施状态与待办](ticket-status-personnel-unification-plan.md)
- [工单外部同步流程](../flows/ticket-external-sync-flow.md)
- [ServiceNow拉取设计](ticket-snow-pull-design.md)
- [用户配置说明](../../web/public/docs/ticket-sync-automation.md)
