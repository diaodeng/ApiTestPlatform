---
title: 工单状态、人员与客户侧同步统一方案
type: feature
source_type: design
status: implemented
created: 2026-12-16
updated: 2026-12-17
---

# 工单状态、人员与客户侧同步统一方案

## 当前交付范围

2026-12-17 已完成本地代码、配置页面与测试；未部署、未修改线上账号、未启用任务，也未补数或向外部系统实际写入。

用户最新决定：暂缓人工字段锁、解锁界面、全局版本字段/CAS迁移。人工编辑仍可操作，但后续有效自动规则可以再次更新；不承诺人工修改永久保留，也不使用“字段非空即永久冻结”。

## 待办与状态

| 编号 | 工作项 | 本地状态 | 上线动作 |
| --- | --- | --- | --- |
| T01 | SN 接单回写及受控恢复 | 已实施 | 校验并修正独立接单账号配置；先演练，后人工授权真实验证 |
| T02 | Resolution SLA 独立刷新 | 已实施；目标文本列已由用户创建 | 登记独立任务、配置目标表、演练后启用 |
| T03 | 客户外部状态统一 | 已实施 | SN/SG 客户列显式映射 `customerExternalStatus` |
| T04 | 人员规则、内部身份、回放与通知统一 | 已实施 | 后端/worker与Web同批更新；核对规则配置 |
| T05 | 处理组未指派状态事件 | 已实施，默认关闭 | 在配置页启用，复用当前表过滤条件 |
| T06 | 对账事务、演练、候选轮转 | 已实施 | 更新后端及任务参数配置 |
| T07 | 人工编辑未传字段保护 | 已实施 | 随后端生效；全量陈旧表单的并发覆盖仍属边界 |
| T08 | 人工字段锁/全入口版本控制 | 用户决定暂缓 | 后续单独评审，不自动推断存量人工锁 |

## 数据职责

| 数据 | 存储 | 语义 |
| --- | --- | --- |
| 内部状态 | `ticket.status` | 内部流转状态码 |
| 外部状态原文 | `extra_data.external_field_mapping.ticketStatus` | 来源显示文本，不被 `transfered` 或规则状态覆盖 |
| 客户状态 | `extra_data.external_field_mapping.customerExternalStatus` | 通常为外部原文，incident转出时可为 `transfered` |
| 外部处理组/指派人 | `externalAssignmentGroup` / `externalAssignedTo` | 同一外部映射快照中的标准事实，缺失不等于空 |
| 范围确认 | `externalGroupInScope` | true/false/未知，本轮未知不能复用旧bool冒充本轮事实 |
| 最终内部人员身份 | `extra_data.assignment_identity` | 每角色 `{userId,name,email}`；外部原始邮箱与内部邮箱分开 |
| 人员规则留痕 | `assignment_rule_mark` | 规则名称、语义摘要及应用时间 |
| 规则状态留痕 | `rule_status_state` | 独立于人员留痕的进入/语义变化判定 |
| SN状态事件 | `statusEvent` | 处理组未指派事件指纹及活动态 |
| SLA显示文本 | `external_field_mapping.resolutionBusinessTimeLeft` | 非零显示字符串，零为字符串 `0` |
| SLA采集时间 | `external_field_mapping.resolutionSlaFetchedAt` | 最近成功刷新时间 |
| SLA审计 | `extra_data.service_now_sla` | 所选SLA、阶段、尝试时间、失败原因 |

## 统一业务链路

```text
来源适配层
  -> 外部原文/明确空值/分组范围事实
  -> 客户状态派生
  -> 统一人员规则决策 + 独立规则状态决策 + SN状态事件
  -> 最终内部字段与身份落库
  -> 提交后按实际角色变化通知/按配置回写
```

### 人员

产品仍只有一个“工单→人员映射”入口。SN/SG 外部处理人和处理组只留档与提供条件，不直接占用内部三槽位。首条人员规则负责其配置且解析成功的槽位；未配置槽位保留，未命中时新单为空、存量保留。

实现拆分：

- `ticket_assignment_identity_service.py`：规则人员身份解析；
- `ticket_assignment_rule_service.py`：条件规则、池选择和语义粘性；
- `ticket_assignment_decision_service.py`：人员与状态决策；
- `ticket_assignment_replay_service.py`：模块更新后使用最新工单重评；
- `ticket_assignment_identity_util.py`：最终身份只读校验，供通知/回写共用。

人员池有语义留痕后，改显示名不重新选人；实际规则条件/分配配置改变可重评，普通外部无关字段或SLA刷新不洗牌。旧的规则名留痕兼容读取。纯状态规则不再截断后续人员规则。

通知、圈人、飞书人员回写只使用与当前内部ID/姓名匹配的身份邮箱。没有可靠身份时按当前内部ID查人员库或当前姓名唯一匹配；不能回退来源旧邮箱。报告人与一线独立，不能用报告人open_id填一线。

### 内部状态

优先级：新进入的处理组未指派事件 > 新进入/语义变更的规则状态槽位 > 外部原文变化的普通状态映射 > 保留现状。

规则状态与人员规则共用条件但有独立留痕；持续命中不重置内部状态，离开再进入或状态语义变化时可再次应用。普通外部状态未变守卫继续保护普通映射，但不能阻止合法新事件。

处理组未指派事件只处理启用的SN表：分组确认在范围内、assigned_to明确为空、该表状态非终态时进入配置状态（默认 `handle_one`）。连续观察不重复，离组/明确指派/终态解除活动态；未知观察保留上次活动态，不能伪造离开后再进入。incident与sc_task终态词汇分别处理。接单填充账号不会把刚进入的一线状态立即退回旧映射。

### 客户状态

SN incident确认转出当前过滤分组，且不是Resolved/Closed/Canceled时写 `transfered`；SN sc_task、SG和其它情况写外部原文。`transfered` 绝不成为内部状态候选或SN写入值。

分组范围继续使用每张表 `queryOverride`，保留连续OR的 `assignment_group.nameLIKE` / `assignment_groupDYNAMIC`，交SN只读确认。复杂AND/NQ、混合OR、不支持运算符、查询失败/截断返回未知，不能误判范围外。

## 独立通道

### SN接单回写

账号仅来自 `snowPull.ackWrite.assignTo`，与内部人员无关。创建成功取得真实ticketId，持久化首次意图；目标唯一/启用预检，PATCH前确认字段存在且为空，PATCH后回读核实最终sys_id。重试0保持0；pending只恢复已有首次意图，批量/次数/间隔有界，永久失败停止。演练仅统计候选，无PATCH或成功标记。

`TicketServiceNowAckRecoveryService`和专用DAO负责意图/恢复，短事务读取最新JSON，仅更新ack子域。主同步保留这些ack字段，不能用来源快照把它们删除。具体线上账号和修正值只记录在忽略目录，不进入开源文档。

### Resolution SLA

独立注册任务 `module_task.scheduler_maintenance.refresh_service_now_resolution_sla`，入口 `TicketServiceNowSlaService.run_refresh_services`；独立开关，不要求主拉取开启。

刷新先按 SN 每张表的 `tables[].queryOverride` 基础待处理条件分页查询当前待处理全集，包含该表的分组与外部终态过滤；不套主拉取的 UTC 更新时间窗，也不与内部非终态集合并集。incident/sc_task 分别使用自己的状态语义，不能把 incident 的状态数字套到 sc_task；真实业务映射不得写入 git。

SN 候选按 sys_id 优先关联已有本地工单，精确 ticketNo 兜底可关联 legacy 单但来源保持不变；关联冲突、无平台单的候选跳过。按 `lastAttempt` 最早优先公平轮转，再应用 `maxTickets` 上限。

对选中的候选批量查询 `task_sla`，完整分页后选择 Resolution SLA，排除 Response 与取消记录，按活动态/时间/ID确定顺序。非零原文、零字符串；关闭、退出基础范围或不再成为候选均保留已有值，只有明确查询成功且无适用 SLA 才清空。权限/结构/网络失败保留成功值；单个无效候选单独留痕，不阻塞其它工单。`dryRun` 只查询与计算，不落库、不回写或清空。

只调用 `writeback_existing_field_async` 更新已有行的指定文本列，支持显式清空；不建空壳行、不处理附件/人员/AI/群/链接消息。SN主同步保留独立SLA映射键，包括显式None。

## 各入口边界

| 入口 | 收口方式 |
| --- | --- |
| SN/SG主同步 | 外部事实留档，统一人员/状态决策，独立客户状态 |
| SN完整对账 | 同一主链；演练不进入同步/后处理 |
| legacy/missing对账 | 显式提交/回滚、局部JSON合并；客户事实独立刷新；missing不能证明transfered |
| AI/表格模块回填 | 最新行锁内重评人员，保留ACK/SLA域；按实际变更角色通知 |
| 手动bitable replay | 自动来源身份，不因“手动触发”取得跨来源覆盖权限 |
| 人工edit/assign/status | 保留人工操作；普通edit按明确提交字段写入，支持显式清空；不新增永久锁 |
| Excel导入 | 保留原创建语义，本轮不批量重构 |
| 飞书回写/通知 | 消费最终内部身份和客户派生字段，不再重做人员分派 |

短事务行锁用于本轮改造的独立任务、回放和JSON合并保护；不宣称所有历史写JSON入口已完成全局并发版本化。SQLite测试验证最新行和字段保留，不证明生产数据库锁行为。

## 验证与部署

本轮本地验证记录见[操作日志](../log.md)。未运行生产写验证；未增加SQL字段迁移。

上线顺序：

1. 后端、Celery worker/beat与Web同批更新；
2. 核对接单账号的唯一有效SN sys_id与写权限，先演练；
3. 客户列显式映射 `customerExternalStatus`，保留内部RD列的 `status` 映射；不静默改变旧 `ticketStatus` 的原文语义；
4. 确认 `Resolution Business Time Left` 为文本列，配置目标表；登记SLA任务先演练；
5. 开启所需状态事件/对账配置；本轮没有自动登记或启用线上任务；
6. 如需历史补数或存量人员纠正，另做范围预览并由用户明确执行。

用户说明见[工单同步配置](../../web/public/docs/ticket-sync-automation.md)与[定时任务](../../web/public/docs/job_tasks.md)。
