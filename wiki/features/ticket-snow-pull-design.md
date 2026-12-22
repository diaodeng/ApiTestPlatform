---
title: ServiceNow 工单拉取（snowPull）完整设计
type: feature
source_type: design
status: phase1-phase2-implemented
created: 2026-11-25
updated: 2026-12-17
---

# ServiceNow 工单拉取（snowPull）完整设计

## 1. 背景与目标

将 ServiceNow（`dfiretailgroup.service-now.com` 生产实例 / `dfiretailgroupdev.service-now.com` dev 实例）的工单定时拉取到内部系统流转，要求：

- 只读取，绝不写对方系统（只发 GET）；
- 不重复创建工单（同一条外部单多次拉取只对应一条内部工单）；
- 状态变更或内容变化必须能感知并更新到内部系统；
- 与既有飞书多维表格拉取（bitablePull）共存，不交叉覆盖。

对接方式：ServiceNow Table API（`/api/now/table/{incident|sc_task}`）+ Basic 认证（专用服务账号 `rta_api_service_account`，密码走系统凭证管理）。对方已有对接文档指定该账号与接口形态。

## 2. 总体链路

完全复用 bitablePull 成熟模式：定时任务 → 拉取子服务 → 显示值归一 → 字段映射 → 快照比对去重 → `sync_external_ticket` 幂等入库 → 延后后处理 → revision 交付内网消费方。

```mermaid
sequenceDiagram
  participant J as 定时任务 snow_pull_tickets
  participant S as TicketSnowPullService
  participant SN as ServiceNow Table API
  participant M as 字段映射/人员解析(复用)
  participant T as TicketSyncService.sync_external_ticket
  participant P as 延后后处理(复用)

  J->>S: 按调度周期触发
  S->>SN: GET 列表查询(sysparm_query=sys_updated_on>=窗口起点, display_value=true)
  SN-->>S: 工单列表(分页 offset)
  S->>S: 快照哈希比对(sys_id+snapshotHash)，未变化跳过
  S->>S: 来源冲突检查(sync_scene==bitable_pull 且 policy=skip 则跳过)
  S->>M: 映射外部同步字段/解析人员
  S->>T: 幂等入库(ticketNo=number)
  T->>P: 入库成功投递延后后处理
```

## 3. 唯一性与幂等设计（核心）

分层主键，ticketNo 权威、sys_id 辅助：

| 键 | 用途 | 来源 |
|---|---|---|
| `ticketNo` = `number` | 入库幂等键（`sync_external_ticket` 按 ticketNo upsert，同号必更新不新建） | incident/sc_task 的 number 前缀（INC/SCTASK）天然不撞 |
| `sys_id` | 对方系统唯一 ID，存 `extra_data.external_sync.sourceRecordId` + snow_pull 快照键 | 拉取返回 |

入库前双层查找规则：

1. **先按 ticketNo 查**：命中即更新，`sys_id` 不一致时刷新为最新值并记 debug 日志（dev/prod 双实例同号不同 sys_id 场景由此兜住，不另建新单）；
2. **ticketNo 查不到、但 sys_id（sourceRecordId）命中**：判定为"同单改号"（极端场景，管理员改号），更新原工单 ticketNo + 强告警日志，绝不新建；
3. `task_effective_number` 存入 `extra_data.external_field_mapping` 留档，与 number 不一致时只告警不切键；将来确认业务口径后可通过配置切换 ticketNo 来源字段。

快照键按"实例+表+sys_id"区分（`instanceUrl|table|sys_id`），防两实例数据互相污染哈希空间。

## 4. 变更检测

### 4.1 查询范围与更新时间窗

- 每张表的 `tables[].queryOverride` 表示该表的 ServiceNow 基础待处理条件，可包含按表维护的分组条件与该表适用的外部终态过滤；`incident` 与 `sc_task` 必须分别配置，不能把一张表的状态数字直接套到另一张表。不要在 git 管理文档中记录真实业务组、项目或字段映射值。
- 主拉取在基础条件之外追加 UTC 更新时间窗：窗口长度 = `windowMinutes × windowOverlapMultiplier`。例如配置 `120×1` 时窗口为 120 分钟，重叠窗口内重复拉取的记录由快照哈希去重。
- `queryOverride` 不再定义为“无条件替换时间窗”。调度任务可用 `overrideApplyWindow` / `override_apply_window` 控制本次覆盖条件是否叠加自动时间窗；Web 手动 SN 拉取也可按次选择是否叠加。默认自动拉取仍沿用配置的窗口行为。
- 外部终态过滤属于表级基础查询条件；需要让已进入终态的外部记录变化可被内部感知时，使用不带更新时间窗的按号对账链路。对账查询按工单号读取真实状态，不复用基础条件过滤。
- 首次同步与日常同步使用同一时间窗口径；历史补数时按本次任务放宽查询范围并按需开启 `forceSync`，完成后恢复参数。

### 4.2 快照哈希

- 存储位置：`extra_data.snow_pull`（参照 bitable_pull 的 `extra_data.bitable_pull` 模式）：`{"<snapshotKey>": {"snapshotHash": "...", "lastSyncedAt": "...", "lastUpdatedOn": "..."}}`；
- 哈希输入 = **映射后的入库载荷白名单字段**（ticketNo/title/description/state 文本/priority/assignee/group/subcategory/创建时间等），按稳定序列化（JSON sort_keys）计算；
- **不纳入** SN 内部无意义抖动字段（sys_updated_by、sys_mod_count、activity_due、approval_history 等），避免无意义 revision；
- 评论字段（comments/work_notes）一期不纳入也不同步（见第 10 节边界）。

### 4.2.1 状态复写保护（SN 状态文本变更守卫，2026-12-05 实施）

快照哈希放行的同步（任一白名单字段变化）会把映射后的状态无条件覆写到工单上——内部人工改过状态后，一次无关字段同步即造成"复写"。守卫规则（`ticket_sync_status_guard_service.py` 独立子服务）：

- **判定**：本次 SN 状态原始文本（`sync_object.extra_data.external_field_mapping.ticketStatus`）与上次沉淀文本（存量工单 `extra_data.external_field_mapping.ticketStatus`）**均非空且相等 → 拦截状态写入**（其他字段照常更新）；任一侧为空（首次/老数据）保守放行；不等（SN 状态真变，如 Closed/Canceled）放行覆盖。判定必须在 `build_upsert_payload` 的 incoming extra_data 合并**之前**做（合并后只能读到本次值）。
- **接线**：① 主链路在 `build_upsert_payload` 入口判定，拦截时 merge_detected 剔除 status + `payload["status"]` 回填库内值（回填后 from==to，apply_status_time_fields 不推进时间字段），审计写 `external_sync.statusGuard`；② 对账 legacy 终态回刷同口径（`snowReconcile.lastSnState` 沉淀比较，拦截计数 `legacy_guard_keep_internal`）；③ 仅 `sync_scene=snow_pull` 生效，其他场景不受影响。
- **补偿**：详情接口透出 `externalStatusText`/`externalStatusGuard`，前端详情状态旁展示"SN: 文本"小标签，漂移可见。
- **二期候选**（未实施）：内部→SN 状态回写闭环，仅可逆映射状态开启 + 防环。

### 4.3 全量补数

- `forceSync` 参数（任务 kwargs，参照 bitablePull 5.1.8）：绕过快照哈希跳过逻辑，重新执行入库与延后后处理；不改变查询范围，历史记录须靠查询条件本身能查到；
- 全量历史拉取可通过本次 `tables[].queryOverride` 临时放宽基础条件，并用 `overrideApplyWindow=false`（别名 `override_apply_window`）不叠加自动时间窗；若仍需限定更新时间，可显式写在本次条件中。参数仅作用于本次执行，不保存到同步配置。`forceSync` 只控制哈希跳过，不代替范围设置。

## 5. 拉取形态与字段映射

### 5.1 请求形态

- `GET /api/now/table/{table}`，统一带 `sysparm_display_value=true`（返回人名/组名/状态文本/子分类显示名，原始值模式下引用字段全是 sys_id 无法直接映射）；
- `sysparm_fields` 白名单收敛载荷；
- 分页 `sysparm_offset` 循环至空页 + 重复 offset 熔断（防循环，照搬 bitablePull page_token 熔断手法）；
- 只读护栏：HTTP 客户端封装仅暴露 GET，非 GET 方法直接抛错。

### 5.2 默认字段映射（内置兜底，可配置覆盖）

| ServiceNow 字段 | 内部目标 | 说明 |
|---|---|---|
| `number` | `ticketNo` | 幂等键 |
| `short_description` | `title` | |
| `description` | `description` | 原文入库（含 PO#/Store Code 等） |
| `sys_created_on` | `createTime` | 同时归一写 `submit_time` |
| `caller_id`(display) | `reporterName` | display 模式下是邮箱/名，走既有邮箱→人员解析 |
| `priority` | `internalPriority` | SN 1-5 → 既有 Level 0/A/B/C/D ↔ P0-P4 成对补齐规则 |
| `state`(display) | 状态文本 | 走既有 `statusMappings` |
| `assigned_to`(display) | `currentAssignee` | 人员解析（邮箱/姓名） |
| `assignment_group`(display) | 处理组映射 / `internalOwner` 候选 | |
| `u_dfi_subcategory`(display) | `ticketModle` 候选 | 走既有 `moduleMappings` |
| `category`/`subcategory` | 项目识别辅助 | 走既有 `projectMappings` |
| `task_effective_number` | 留档 + 一致性告警 | |
| `sys_id` | `sourceRecordId` + 快照键 | |
| 其余字段 | `raw_payload` 留档 | |

- `ticketVender` 固定 `ServiceNow`（可配置），进既有字段识别链路（projectMappings/moduleMappings/商家关键词/门店映射全复用）；
- sc_task 差异字段：`requested_for`→`reporterName`、`request_item`→留档，映射按表配置。

## 6. 来源冲突策略（与 bitablePull 共存）

问题：飞书多维表格中部分数据源自 ServiceNow，两条拉取链路可能对同一条业务工单交叉覆盖（状态/描述互冲、revision 反复递增刷屏）。

设计（配置化，不写死）：

- 判定键：既有管线已持久化的 `extra_data.external_sync.sync_state.sync_scene`；
- snowPull 在快照检查后追加：按 ticketNo 命中已存在工单且其 `sync_scene == bitable_pull` 时：
  - `conflictPolicy=skip`（**默认**）：跳过本单，记审计日志 `snow_conflict_bitable_owner`；
  - `conflictPolicy=overwrite`：正常入库（SN 数据为准），日志可追溯；
- 二期备选：bitablePull 对称加"SN 来源单跳过"开关（一期不动生产中的 bitablePull）；
- **前提约束**：按 ticketNo 碰撞检测要求两条链路对同一业务单产出相同工单号；若 bitable 侧 ticketNo 是别的编号则检测不到，须从源头互斥两边的拉取范围（过滤条件），在过滤条件定稿时核对。

## 7. 配置结构

`ticket.sync.automation` 新增 `snowPull` 段（同步配置页"来源与拉取"分组新增卡片）：

```json
{
  "snowPull": {
    "enabled": false,
    "instanceUrl": "https://dfiretailgroupdev.service-now.com",
    "credentialBindingId": null,
    "windowMinutes": 30,
    "windowOverlapMultiplier": 3,
    "pageSize": 200,
    "conflictPolicy": "skip",
    "tables": [
      {
        "table": "incident",
        "enabled": true,
        "queryOverride": "",
        "fieldMappings": {},
        "requiredFields": ["number", "sys_created_on", "caller_id"]
      },
      {
        "table": "sc_task",
        "enabled": false,
        "queryOverride": "",
        "fieldMappings": {},
        "requiredFields": ["number", "sys_created_on"]
      }
    ]
  }
}
```

- `fieldMappings` 留空走内置默认（5.2 节），提供时覆盖（键 = ServiceNow 字段名，值 = 外部同步字段名或嵌套路径）；
- `queryOverride` 为每张表的 ServiceNow 基础待处理条件，包含该表适用的分组条件与外部终态过滤；两张表使用各自条件，不能跨表套用状态数字。主拉取在基础条件上追加 UTC 更新时间窗，窗口长度为 `windowMinutes × windowOverlapMultiplier`，例如 `120×1` 为 120 分钟。
- 调度任务接受 `overrideApplyWindow` / `override_apply_window`，控制本次 `tables[].queryOverride` 是否叠加自动时间窗；不提供时按常规自动拉取窗口策略执行。临时任务覆盖只影响本次运行，不写回保存配置。
- Web 手动 SN 拉取入口在「工单同步配置 → 操作」页签：选择表后可使用保存的表条件或填写本次多行条件，并选择是否叠加自动时间窗；本次条件不保存。
- 分组过滤条件不应记录真实业务组值或字段到 git 管理文档；只有确认存在对应的表级适用终态时才配置终态过滤，incident/sc_task 的状态词汇与值不可互换。
- 凭证经 `credentialBindingId` 绑定系统凭证管理（账密不落配置明文）；
- 场景开关：`场景×步骤开关总表` 新增 `snow_pull` 场景行（现有 4 场景变 5 场景），翻译/识别/AI/群推送等步骤开关复用既有读取逻辑。

## 8. 定时任务与可靠性

- 任务函数 `snow_pull_tickets`：`@register_job` 注册，按统一模板编写 docstring（参数表含全部 kwargs 别名与默认值、可解析 JSON 参数示例、注意事项、指向 `web/public/docs/job_tasks.md` 小节），契约测试 `test_job_doc_contracts.py` 防漏改；
- 调度周期建议 5~15 分钟（与凭证保活同量级），`windowMinutes` 默认 30（≥ 周期 × 3）；
- 单飞锁：同 bitablePull 模式，**锁 TTL 必须 ≥ 预估批次时长**（历史教训：bitable 拉取锁 TTL 不续租短于批次时长导致并发撞唯一键）；SN 窗口内单量小，TTL 取整批分页耗时上界再放宽一档；
- 失败语义：
  - HTTP 异常/超时：整轮记日志结束，下轮自动重试（拉取无状态，窗口重叠保证不漏）；
  - 单条必填校验失败（`requiredFields` 缺失）：计 failedCount 不入库不阻断整批（同 bitablePull 5.1.11）；
  - 认证失败（401）：记 `CREDENTIAL_EXPIRED` 类错误码并告警提示检查凭证；
- 幂等：同一轮同一 sys_id 只入库一次；重跑靠快照哈希跳过。

## 9. 只读护栏与安全

- HTTP 封装仅暴露 GET 方法，非 GET 抛错；
- Basic 头构造统一封装（`base64("user:pass")` UTF-8），密码仅存在于凭证管理，不落日志/配置/异常栈；
- 服务账号建议 SN 侧仅授 incident/sc_task 读权限角色（不给写 ACL），权限层双保险；
- 探测脚本 `scripts/test_snow_basic_auth.py`（内含真实账密）已加入 `.gitignore`，实施完成后删除。

## 10. 一期边界与二期评论同步口径

**一期不做评论同步**，原因与后续口径（✅ 二期已于 2026-11-26 实施）：

- SN 的 `comments`（客户可见备注）/`work_notes`（内部工作日志）是 journal 字段：每次追加都会推高工单 `sys_updated_on` 并改变字段内容。若纳入工单载荷哈希，RTA Support 内部日志高频追加会反复触发整单重入库、revision+1、后处理重跑——把真正的状态变更淹没在噪声里。一期评论不进工单载荷、不进哈希，工单 revision 只反映工单字段变化；
- **二期走独立评论通道**（不搭工单 revision 的车）：
  - 数据源用 `sys_journal_field` 底表逐条查询（不用工单上的拼接全文）：`GET /api/now/table/sys_journal_field?sysparm_query=element_id=<工单sys_id>^element=comments^ORDERBYsys_created_on`，每条独立记录带 `sys_id/value/sys_created_by/sys_created_on`；服务账号需对该表读 ACL（管理员授权一次）；
  - 幂等键 = `source_segment_key = snow:{journal_sys_id}`（journal sys_id 全局唯一），复用 `ticket_comment` 既有 `source_segment_key + source_content_hash` 双口径去重（飞书入站评论/stepReason 拆分同款机制），重复拉取只写一次；
  - 工单范围 = 现有 sys_updated_on 增量窗口结果直接复用，对窗口内工单查窗口内新增条目；
  - 评论写入不动工单 revision、不触发后处理链路；
  - `work_notes` 含 SN 侧内部讨论（敏感性），**开关默认关**，`comments` 默认开，均入 `snowPull` 配置；
- 增删双向：SN 侧删单不联动内部删除（内部工单生命周期独立）；
- 附件不做（SN 附件接口二期评估）。

## 11. 实施清单（待开工）

| 文件/模块 | 内容 |
|---|---|
| `server/modules/ticket/service/sync/ticket_snow_pull_service.py` | 新子服务：HTTP 封装/窗口计算/分页/归一/映射/快照/冲突检查/入库调用 |
| `server/module_task/`（工单任务模块） | `snow_pull_tickets` 任务函数 + `job_doc_util.py` 前缀归类 |
| `server/modules/ticket/service/sync/` 配置读取 | `snowPull` 配置段解析与校验（camelCase 兼容，注意 before 校验器嵌套双键兼容的历史教训） |
| `web/src/views/ticket/syncAutomation/index.vue` | "来源与拉取"分组新增 ServiceNow 拉取卡片（联动显示：只展示 enabled 需要维护的项） |
| `web/public/docs/` | 用户说明文档 + `updates/history.md` 一句话摘要 |
| 场景总表 | `snow_pull` 场景 × 步骤开关（后端配置结构 + 前端总表行） |
| 测试 | 映射归一单测 / 快照跳过 / 冲突策略 / 双层查找（ticketNo 优先、sys_id 改号分支）/ 任务 docstring 契约 |

## 12. 验证方案

1. dev 实例小窗口（如 60 分钟）手动触发任务，核对入库工单与 SN 列表一致；
2. 同条件重跑一轮，确认全部哈希跳过、revision 不变；
3. 在开发环境修改测试单，确认外部原文和版本更新，内部状态符合配置的模式。
4. 构造一条 bitable 来源同 ticketNo 工单，确认 conflictPolicy=skip 生效并有审计日志；
5. 改号分支用 mock 数据验证（sys_id 命中、ticketNo 不同 → 更新原单 + 告警）。

## 13. 工单对账（reconcile，失联回刷，2026-12-01 实施）

**当前实现（2026-12-20）**：本节早期的逐票全量入库流程已切换为状态观察批处理，详见 [同步生命周期](ticket-sync-lifecycle.md)。候选按工单号索引分页并保留未知布尔状态，分批按号及责任组核验，短事务批量更新状态、解决时间、回流及核验留痕。飞书客户列独立批量比对和补偿。完整资料由主拉取维护；历史来源主查询重入可触发局部状态核验。定时任务业务失败会真实登记失败。

### 13.1 问题与实证

queryOverride 过滤（按组 + `stateNOT IN6,7,8`）+ 增量窗口意味着：工单在 SN 侧转出过滤范围（返给用户 Resolved、关闭 Closed/Canceled、改组）后，拉取链路**永远看不到它**，内部状态冻结在工作态。prod 实证：

- INC00001912630（返给用户后关闭）：SN API `number=` 反查返回 `state=Closed`、组=DFVDR JV Dmall Support、处理人=Andrew Wong (RTA)——按号反查无视一切过滤条件；
- prod 存量 INC/SCTASK 6718 条中 6701 条 `sync_scene=bitable_pull`（含 sourceSystem 推断分支），现有 `resolve_service_now_conflict` 的 skip 策略**已在保护这批单不被 snowPull 覆盖**，无需新增 external_sync 冲突分支（方案讨论中曾计划的 externalSyncConflictPolicy 不需要实施）；
- SN API state 词汇表：incident = New/In Progress/On Hold/Resolved/Closed/Canceled（6 档标准状态）；sc_task = New/Complete/Closed Incomplete 等（另一套词汇）。prod 现有工单的"10. 返回 DFI 工單"等业务化状态文本来自**多维表格链路**（桥自己的状态字典），与 SN API 词汇是两套体系，通过全局 statusMappings 等值映射互不冲突。

### 13.2 双轨回刷设计

对账任务（`reconcile_service_now_ticket_sync`）按工单号 `numberIN` 分批反查，不带 `queryOverride`、分组/状态过滤或更新时间窗；已跟踪 SN 单跨内部状态参与，不受 `candidateStatuses` 限制，legacy 才按该内部状态名单筛选，前缀与独立对账间隔等限制仍生效（使用 snowReconcile.lastCheckedAt，SLA 更新不影响）。应核对 legacy 的 `candidateStatuses` 是否覆盖 resolved 后续仍需观察的内部状态；此处仅提醒配置检查，不直接修改线上名单：

| 来源 | 判定 | 回刷策略 |
|---|---|---|
| SN 直连 | 有拉取标记 | 正常拉取和相同快照观察共用内部状态策略 |
| 历史单 | 无拉取标记 | 仅核验状态，不刷新标题和人员。跟随模式可限制普通终态映射 |
| 确认不可见 | 按号请求成功且无记录 | 直连在办单记录客户转出，历史单仅在跟随模式下使用兜底状态 |

内部进度变化、解决时间和定向回写见[直连生命周期](ticket-sync-lifecycle.md)。

### 13.3 配置（snowPull.reconcile，归一化于 normalize_service_now_reconcile_config）

`enabled`（默认 false）/ `dryRun`（默认 true，演练模式只记动作不写库）/ `candidateStatuses` 白名单 / `missingStatus` / `batchSize`（1-200，默认 50）/ `minAgeMinutes` / `legacyEnabled` / `legacyFinalStatuses`。全部配置化不写死状态枚举；对账可独立于 snowPull.enabled 运行（凭证/实例地址共用）。

### 13.4 可靠性边界

- 反查批次失败：整批 raise → 表级 catch 记失败，**缺失判定必须以"查询成功且无记录"为依据**，查询异常不判缺失（防把网络故障误判为工单删除）；
- dry-run：仅累计摘要计数与 samples（上限 20 条），零写库；
- 对账遍历所有已配置表（含停拉表：停拉后存量单仍需闭环终态）；未登记前缀映射的表跳过并告警。

### 13.5 状态策略

旧人员状态槽位与未指派事件转为统一特殊规则，人员重放不再改状态。

## 14. SN 回写多维表格（bitableWriteback，2026-12-04 实施）

### 14.1 需求与挂载点

SN 同步产生的工单变更反向回写目标飞书多维表格：按自定义字段（如工单编号列）反查记录，查到按映射更新，查不到可新增。用户拍板口径：人员字段写 open_id、失败仅告警不重试、触发范围=全部同步变更单、查询方式=自定义字段反查（工单已存记录 ID 仅作免查表优化）。

挂载点选**延后后处理**（`execute_deferred_sync_post_process` 尾部，snow_pull 场景门控）而非拉取主链路内联：后处理只在快照哈希变化时派发（天然"变更才触发"）、不阻塞拉取批次、失败只记审计不污染拉取摘要；对账回刷走 `sync_single_record` 全管线，同样会触发后处理与回写，表格与 SN 侧保持一致。

### 14.2 实现结构

- 配置段：`snowPull.bitableWriteback`（默认值 `default_service_now_bitable_writeback_config`、归一化 `normalize_service_now_bitable_writeback_config`，均在 TicketSyncConfigService）；
- 回写子服务：`ticket_snow_bitable_writeback_service.py`（`TicketSnowBitableWritebackService`），同步门面 `writeback_for_ticket` 双模式驱动协程（无循环 asyncio.run / 有循环借线程，参照 AI 分析服务手法），异步主方法 `writeback_for_ticket_async`；
- 飞书封装：新增 `create_bitable_record(_async)`（POST records，此前只有 update/get/search）；查找用现成 `iter_bitable_records_async` + filter 公式 `CurrentValue.[字段]="值"`；
- 留痕：结果写工单 `extra_data.snow_bitable_writeback`（recordId 缓存 + 最近回写摘要）。

### 14.3 类型感知写入与防环

- text 直写；single_select 走 `valueMap`（内部值→选项文本），映射文本不在目标表选项集合（字段元数据校验）时跳过该字段并告警；user 解析顺序 = emailField 邮箱 → `query_feishu_user_by_email`（短 TTL 缓存）→ 姓名匹配群成员缓存（同步 DAO + `match_members_for_names` 纯函数，executor 包装防阻塞），都失败跳过该字段；date 转毫秒时间戳（datetime/数字/常见文本格式）；**url（2026-12-22 新增）转对象 `{"link", "text"}`**——`_convert_url` 读内部链接字段（如 `ticket_url`），显示文本按 `linkText` 指定的内部字段取值（空/取不到回退链接本身），非 http/https 值跳过留痕；目标列元数据 `ui_type=Url` 时 text 映射自动升级 url（与数字列 type=2 自动升级同款）；diff 比较对超链对象按 link+text 双键（`_bitable_value_equal` 专用分支，防"链接变了文本没变"被标量归一化误判相等）；
- 更新前先读记录现值逐字段 diff，**无差异不写**（防环硬规则）：目标表若同时是 bitablePull 源表，INC/SCTASK 号段在 bitablePull 的 `skipNumberPrefixes` 内（即这些行本就约定由 SN 数据填充），不会形成回环；
- dryRun：只算差异记 `wouldUpdate`/`wouldCreate`，零外发写请求；
- 失败：仅告警进摘要，`condition` 表达式解析失败按不命中处理（防错误表达式放大写入面）。

### 14.4 前端配置

同步配置页「来源拉取 → ServiceNow」分组新增"SN 回写多维表格"配置块（启用/演练/独立飞书应用凭证/目标表/查找模式/反查字段/对应内部字段/查不到新增/触发条件表达式/回写字段映射表）。查找字段值读取口径：内部工单字段名（ORM 列名优先，extra_data 顶层键次之）。映射行 valueMap 前端以 `内部值=选项文本` 逗号分隔文本编辑，保存时解析为对象；回填时反向生成。

### 14.6 独立飞书应用凭证（2026-12-13 追加）

- **动机**：回写需要目标表**可编辑**权限，而拉取/统计等链路的公共凭证（bitableCommon）通常只有只读——12-13 阿里云实测 `cli_a9523b9e7f389cb0` 对调试表 GET 全通、POST/PUT 报 91403 Forbidden，且页面没有 bitableCommon 的 appId/appSecret 输入框（数据模型有键、UI 未渲染），换应用只能 SQL。故给回写段补独立凭证，页面可直接为回写单独指定应用，不动公共凭证影响其他链路。
- **改动**：`default_service_now_bitable_writeback_config` + `normalize_service_now_bitable_writeback_config` 增加 `appId/appSecret` 两键（strip 归一化）；`resolve_writeback_runtime_config` 无需改（writeback 段本身就在其解析链第一位，键出现即生效）。前端 `useSyncConfig.js` SN/SG 两段默认对象/保存 payload/回显解析三处同步，`TabSourcePull.vue` 回写卡新增「独立飞书应用 / 独立应用 appSecret」输入框（disabled 联动 enabled，占位文案说明兜底链）。SG 复用同构回写段一并支持。
- **凭证解析优先级（不变）**：`writeback.appId/appSecret` → `bitableCommon` → `feishuAuth`。

### 14.7 验证（14.6 追加）

回写+选项 42 单测过 + sync_config 相关 9 过 + ruff 无新增问题（该文件 15 个 E501 均为存量）+ build:prod 过。部署 = 服务端重启 + dist，无 SQL。

### 14.5 验证

26 个单测（`tests/test_ticket_snow_bitable_writeback.py`：配置归一化/跳过口径/条件判定/值转换/diff 防环/记录定位/dryRun/更新/新增/失败告警）+ SN 拉取/对账回归 48 过 + 通知/契约 19 过 + 同步链路 34 过 + 前端 build:prod 过。部署 = 服务端重启 + dist，无 SQL；需在飞书后台核对应用对目标表的可编辑权限（现有链路只读）。

## 15. 接单回写（ackWrite，2026-12-10 实施）

### 15.1 需求与口径

SN 拉取到新工单后把 `assigned_to` 写回 SN，表示平台已知晓该工单（接单确权，替代旧 Java 链路同职责）。触发口径（拍板 2026-12-10）：

- **仅本轮"新建且同步成功"的工单**（双层查找未命中 + `sync_external_ticket` 成功）回写一次；存量单不补写，同步失败的新单下轮仍是"新单"自然自愈；
- **仅 assigned_to 为空时写**：SN 记录显示值已有指派人的单跳过（`skippedAssignToNotEmpty`），零额外 API 调用（字段本在拉取白名单）；
- 防重复：PATCH 成功后工单 `extra_data.service_now_pull` 写 `ackState=written` 标记（`ackAssignedTo`/`ackAt`/`ackNote`），配合快照哈希双保险（PATCH 推高 `sys_updated_on` 后下轮快照未变跳过）。

### 15.2 实现结构

- 子服务 `ticket_service_now_ack_write_service.py`（`TicketServiceNowAckWriteService`）：`run_ack_write_for_records` 段入口 + `_patch_assigned_to` PATCH 通道 + `_probe_read_access` 403 读探测 + 标记读写；挂载点在 `_pull_single_table` 拉取循环后、评论同步段前（与评论段同构的 try/except 隔离后置段）；候选收集在 `sync_single_record` 成功分支（`ack_write_candidates` 参数）。
- 结果三态（沿用旧 Java `AssigneeOutcome` 语义）：`written`（2xx）/ `pending`（网络异常/5xx/429，当轮立即重试 `retryAttempts` 次，耗尽打 pending 标记）/ `failed`（其他 4xx）；401 与"403 且 GET 探测也失败"归 `auth_failed`（写凭据失效），"403 且 GET 探测成功"= 工单级 ACL 拒绝（如已解决只读）归 `failed` 仅告警。
- HTTP 护栏边界：拉取服务只读护栏（仅 GET）不变；PATCH 只在本子服务发生，body 字段白名单 `ALLOWED_FIELDS = ("assigned_to",)`，配置无法注入其他字段。

### 15.3 配置（snowPull.ackWrite）

`enabled`（默认关）/ `dryRun`（默认 true）/ `writeCredentialBindingId`（选配，留空复用读凭据）/ `assignTo`（写入值）/ `assignToIsDisplayValue`（false=sys_id 直写；true=显示名，PATCH 带 `sysparm_input_display_value=true`）/ `retryAttempts`（0~5 默认 2）。归一化 `normalize_service_now_ack_write_config`；写凭据业务类型 `ticket_servicenow_write`（basic_auth 投影强制）。

### 15.4 前端配置

SN 拉取卡片摘要行新增"接单回写"开关；设置弹窗新增"SN 接单回写（assigned_to）"段（启用/演练/指派值/指派值形态/写凭据绑定/失败重试次数）。指派值 sys_id 获取方式已写入表单帮助文案。`useSyncConfig.js` 默认对象/保存 payload/回显解析三处显式键列表同步。

### 15.5 验证

23 个单测（`tests/test_ticket_service_now_ack_write.py`：归一化夹取/无候选/未启用/缺 assignTo/assigned_to 非空跳过/已接单跳过/演练模式/三态分类矩阵/403 探测分支/值形态参数/写凭据回退与失败/标记读写）+ SN 拉取/对账回归 49 过 + 前端 vite build 过 + ruff 新文件零问题。部署 = 服务端重启 + dist，无 SQL 无新定时任务。

## 16. 评论换源 + 附件同步（2026-12-14 实施；16.4 落库可靠性修复 2026-12-18）

### 16.1 评论数据源换源（journal 底表 → 工单本体字段）

**根因定案（2026-12-10/12-14 两次实测）**：`sys_journal_field` 表级 ACL 无权限时静默返回空（不报错，连全表对照也 0 条），journal 底表方案永久不可用；而工单本体 Table API 读 `comments`/`work_notes` 字段在 `sysparm_display_value=true` 时有值（journal 字段级 ACL 放行聚合读，SCTASK000000672796 实锤 2 条评论完整拿到）。**无需等 SN 管理员授权**。

- 换源实现：`_sync_table_comments` 改为 `sys_idIN<本批>` 批查本体字段（`COMMENT_RECORD_FIELDS = "sys_id,comments,work_notes"`，includeWorkNotes=false 时只查 comments），聚合文本经 `TicketSnowCommentTextUtil.parse_comment_aggregate_text`（新 util，纯函数）按头部行正则 `^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}) - (.+?) \(([^()]*)\)$` 拆条；整块无头部行降级单条入库（不丢数据）；
- 幂等键 v2：`snow_comment_v2|{工单sys_id}|{条目内容哈希}`（哈希=时间戳+作者+类型+正文 sha256）。旧键 `snow_comment|...|{journal_sys_id}` 依赖拿不到的 journal sys_id 且从未产出过数据，无迁移负担；SN 侧编辑评论 → 条目哈希变化 → 新键 created（历史保留）；
- includeWorkNotes 双保险：关闭时查询不带 work_notes 字段 + 聚合文本里拆出的 Work notes 类型条目也过滤；
- 注意：本体字段不进主拉取白名单（否则评论追加推高工单哈希误触发后处理）；dv=false 时 comments 返回空串，必须 display_value=true。

### 16.2 附件同步段（attachmentSync，新独立通道）

**实锤依据（2026-12-14）**：`sys_attachment` 列表查询（table_sys_idIN，display_value=false）+ `GET /api/now/attachment/{附件sys_id}/file` 二进制下载，现有凭证全链路可用（SCTASK000000672796 4 张同名 png 下载成功 MD5 全等；坑：下载必须用附件自身 sys_id，文件名当 sys_id 会 404）。

- 子服务 `ticket_service_now_attachment_sync_service.py`（`TicketServiceNowAttachmentSyncService`）：挂载点在 `_pull_single_table` 评论同步段之后（try/except 隔离同级段）；对窗口内 processed_records（snow_pull 门控）执行"sys_attachment 批查元数据 → 与 extra_data.uploadedSysIds 差集 → 定位飞书记录 → 现取现传 → 现值 token 合并 PUT → 留痕立即 commit"；
- 配置 `snowPull.attachmentSync`：`enabled`（默认关）+ `bitableField`（目标附件列名，默认 `(IT)工单附件`，可配；列类型守卫 type=17 误配告警跳过）；目标表/凭证/记录定位复用 `bitableWriteback` 段（`resolve_writeback_runtime_config` + `_locate_record_async`），不新增独立目标表配置；
- 幂等口径：**按附件 sys_id 不按文件名**，同名但不同 sys_id 的附件分别保留；按本轮实际定位记录读取附件列现值，合并全部原 token 后追加写入，现值读取失败不得按空列覆盖。**2026-12-17 校正**：多维表格素材上传使用 `POST /open-apis/drive/v1/medias/upload_all`（`parent_type=bitable_file`）；公共 `upload_bitable_attachment` 通过独立 parent service 使用当前回写应用凭证查询应用信息，取响应中的 canonical `app_token` 作为 `parent_node` 后才上传。记录 API 可接受的兼容别名不等同于素材父节点；保留现有回写配置 `appToken`，无需新增配置，解析应用信息失败则停止上传，不得盲传配置值。单文件限制 **20 MiB（20 × 1024 × 1024 字节）**，超限结合 `skippedOversize`、`failed` 与日志判断具体拦截环节。异步链路的配置读取须匹配 `AsyncSession` 与异步 DAO，不能混用同步会话或遗漏 `await`；共享素材上传为同步调用，异步外层通过线程池执行上传。
- **父节点实测（2026-12-17）**：同一租户、同一应用凭证下，`GET /open-apis/bitable/v1/apps/{configured_alias}` 的 `data.app.app_token` 与配置别名不同；旧别名可读 v1 records，但作为素材 `parent_node` 返回 `1061044`，改用 canonical token 上传成功。SN/SG 通过同一公共上传入口自动解析，不增加目标表或父节点配置；日志区分应用信息解析与素材上传失败。
- 循环导入收口：Table API 通用 GET 下沉 `modules/ticket/util/ticket_service_now_table_api_util.py`（`ServiceNowTableApiUtil.request_list`），拉取服务原方法改薄委托（保测试桩位置），附件子服务引 util 不引拉取服务；
- 留痕：`extra_data.service_now_attachments` = {attachments 快照, uploadedSysIds, lastSyncedAt}；非 ORM 对象（测试替身）跳过 flag_modified。**2026-12-17 校正**：留痕前必须 rollback 清旧读快照，再按主键 `with_for_update` 行锁重读最新行，在锁内合并 extra_data（不覆盖 external_sync 等并发写入块）后短事务立即 commit——上传/下载耗时分钟级，直接基于旧快照 UPDATE 会在 MariaDB RR 下撞 1020 行版本冲突（与 AI 分析回写 1020 同族）；1020/1213 幂等重试一次，仍失败只告警（缺失留痕下轮差集重传，幂等由飞书现值同名复用兜底）；单工单流程异常处统一 rollback 清场，防 PendingRollback 拖垮同会话后续评论/附件段。

### 16.3 验证与部署

60 个单测过（解析 util 11 + SN 拉取 39 + 附件同步 10）+ ruff 新文件零问题（config service 存量超长行非本次引入）+ 前端 vite build 过 + i18n zh/en 键齐全。前端 SN 拉取卡片摘要行第 4 开关 + 设置弹窗附件两配置项；`useSyncConfig.js` 默认/回显/保存 payload 三处 attachmentSync 键同步。部署 = 服务端重启（fastapi+celery）+ dist 重建；存量补数 = 任务参数加大窗口 `{"snowPull": {"windowMinutes": <覆盖存量跨度的值>}}`（⚠️ 2026-12-18 勘误：SN 拉取任务不支持 `maxTickets`/`disableTimeWindow`，原句参数属 SG 拉取任务别名表，两任务别名表已分别核实）。

### 16.4 评论段落库可靠性修复（2026-12-18）

**现象（生产实锤）**：SN 工单有备注但平台评论列表为空；任务日志"评论同步完成"每轮 `created=N` 重复出现，DB 对应时段零行——评论"写入即蒸发"。

**根因**：`_sync_table_comments` 插入评论全程只 flush 不 commit（upsert→`add_comment_sync` 仅 flush），落库依赖同会话后续环节：①附件留痕段 `_persist_attachment_state` 为防 1020 **先 `db.rollback()` 清整个会话**再行锁重读——同轮全部评论插入被连带回滚，随后只 commit 附件留痕；②无附件上传且后续无任何 commit（sc_task 记录段无新增）的轮次，任务结束 `with SessionLocal()` close 时未提交事务静默回滚。评论行只在"同轮后续恰好有其他环节 commit"时侥幸落库，凡"同轮有附件上传成功"的批次评论全灭（实测 290 张 snow_pull 单仅 73 张落过评论，56 张有附件留痕但 0 条评论）。窗口过期（SN 记录 `sys_updated_on` 冻结即滑出 120 分钟窗口）使丢失永久化。

**修复（最小改动）**：`_sync_table_comments` 处理循环结束后、返回 summary 前 `db.commit()`——评论是独立数据，段末立即提交，与附件留痕/SN回写留痕"分步落库"先例一致；记录循环此前已按单 commit，此处不连带半截数据。此后附件留痕的 rollback 与任务收尾 close 均不再波及已落库评论。附件留痕 rollback 会话级清场的设计风险另行评估（其自身所需数据已随段内 commit 落库，不受影响）。

**验证**：SN 拉取测试 40 过（含新增"段末必须独立 commit"断言，5 例 None 桩换 commit 记录桩）+ 附件同步 16 过；ruff 改动文件净。部署 = 服务端重启（fastapi+celery）；补数 = 修复部署后按 16.3 勘误后的大窗口参数跑一轮，评论段对窗口内全部 snow_pull 单幂等补齐。

## 17. Resolution SLA 候选范围与刷新保留策略

- SLA 任务按每张 SN 表保存的 `tables[].queryOverride` 基础条件查询候选，不叠加主拉取的 `sys_updated_on` 时间窗，也不与内部非终态工单集合做并集；实际范围完全由该表配置决定，任务不会自动删除或改写 `assigned_to` 条件。若基础条件不限定 `assigned_to`，则在其他已配置条件（如分组与外部终态过滤）范围内覆盖组内全员；若有限定则按该条件收敛。
- 候选 SN 记录关联本地工单时优先按 `sys_id` 匹配；没有可用 sys_id 关联时，允许按精确 `ticketNo` 兜底，包括历史 legacy 来源，但不改写或重新声明其来源。关联冲突或找不到平台工单的候选跳过。
- `maxTickets` 上限按 `lastAttempt` 最早优先轮转，避免固定排序导致候选长期饥饿。
- 工单关闭、退出基础条件或当前不在候选范围时保留已有 SLA 值；只有确认查询成功且不存在适用 Resolution SLA 时才清空。网络、权限、解析等失败保留成功值并记录失败；`dryRun` 只计算候选和差异，不清空、不写库或回写。
- 对账候选的 `candidateStatuses` 仅用于 legacy 历史单；已跟踪 SN 来源单跨内部状态参与，不因该名单缺少 resolved 对应内部状态而漏查。需核对 legacy 名单是否覆盖 resolved 后续状态变化所需的观察范围；此提示不代表改动线上配置。

## 18. 回写定位缓存与 SLA 批处理边界（2026-12-17）

### 18.1 SN/SG 多维表格记录定位

- `field_match` 优先批量验证缓存记录，并验证记录的反查字段与当前工单匹配；查找回执还需按状态区分成功无记录与请求失败。权限、网络及其他未知状态不得转为“无记录”，不得触发新增。
- `record_id` 仅可使用已验证存在且缓存目标身份与当前 `appToken/tableId` 一致的记录。确认缓存记录不存在时回退字段反查；其他验证错误应失败关闭。旧缓存若没有目标表身份，必须重新验证反查字段后才可使用。
- 成功定位后保存目标 `appToken`、`tableId`、`recordId`，即便字段无差异、没有发出写请求也要保存，避免后续重复查询。工单号比较统一使用首尾空白剥除后的值，不再枚举四种空白变体。
- 同一工单号反查得到多条记录且没有可唯一确认的有效缓存时，按冲突跳过，不任选记录或新增。SN/SG 既有一票一后处理时序不变，共享缓存只优化记录定位；不引入跨任务聚合队列。

### 18.2 Resolution SLA 批处理与确认

- 每个原始 `batchSize` 形成一批 SN 工单查询；该批结果在本地短事务内保存后再进入飞书阶段，避免长时间网络操作持有数据库事务。
- 飞书 `batch_get` 每次最多 100 条；字段反查 `search` 的 OR 条件每次最多 40 个工单号，两者完整分页。字段元数据每批读取一次；只提交实际差异，更新每批最多 50 条，批次串行执行。
- 每项写入独立确认成功回执。缺项需读回确认，超时需读回判断实际结果；错误码 `1254043` 只重新定位一次。可定位的行级错误以有界拆分处理，系统级错误直接失败。
- 权限、网络、超时、解析或其他未知结果不能视为无记录/无 SLA；只有完整成功查询并确认不存在适用 SLA 才清空旧值。候选离开范围、关闭或本轮未出现均保留已有值。
- `dryRun` 零数据库写入、零飞书写入且不清空。此任务只更新 SLA 文本数据，不创建记录、附件或通知；日志应分阶段记录耗时与请求次数。

## 参见

- [工单外部同步与内网拉取流程](../flows/ticket-external-sync-flow.md)
- [工单域](../entities/services/ticket-domain.md)


## Resolution SLA 刷新批量处理（2026-12-21）

- 候选仍读取 SN 启用表的完整基础范围，保留 sys_id、number、state 轻量事实，并验证所有查询、分页、重复与冲突。SLA 动态变化不依赖主表更新时间，不能套主拉取时间窗。
- `TicketServiceNowSlaCandidateService` 每 200 张候选关联一次，DAO 用 JSON 路径投影旧版和现版来源标识与 lastAttemptAt，仅返回 `SlaTicketReference`；批内索引和跨批主键集合识别冲突，排序只保留 `SlaRefreshCandidate`。完整排序后应用 maxTickets，保留原有公平轮转。
- task_sla 仍按 taskIN 分页，校验所有页并逐行选优，每个 task 只保留当前最佳 SLA，重复 ID、截断及缺字段一律不进入清空逻辑；有效的空集合仍表示无适用 SLA。
- `TicketServiceNowSlaPersistenceService` 按主键顺序批锁本轮工单，重读最新 JSON 并验证来源与编号，只合并 SLA 域和展示映射。成功组通过 ORM flush executemany 一次提交。单工单身份冲突隔离，整批提交失败回滚，失败项统一短事务留痕。演练无锁读最新值且结束读事务，仅生成预览。外部请求期间没有数据库事务。
- 飞书保持逐映射列校验、批量定位和差异写回。已验证 recordId 缓存按批在网络写之前保存，重复缓存不更新，确认缺失时先批量清除再定位一次。缓存保存失败保留远端回执。失败总数按项统计，明细最多 50 条。
- 仍使用默认 batchSize=50（运行时最多 50，兼容旧配置 1～200）及 maxTickets=500。回归验证真实 ORM 的 120 张工单分 50/50/20 三次成功提交、批量失败回滚、来源变化隔离、日期及零值口径、查询完整性。

## 状态对账附带字段批量回写（2026-12-21）

- `batchSize` 控制一次 numberIN 反查和事务观察，`maxCandidates` 控制每张表单轮候选，不能将两者混为单轮总量。已跟踪工单跨内部状态参与，活动与终态候选继续轮转，待补偿字段参与优先核验。
- 原客户状态已经批量定位和回写，解决时间、研发状态仍使用逐张回写，造成每张重复读取配置、定位、字段元数据、差异提交，历史时间首次补齐时尤其明显。
- `TicketSnowReconcileWritebackService` 独立批量处理本轮变化的 `status`、`resolved_at`，复用公共映射构造、条件校验、类型转换、仅填空/清空、研发状态授权及差异判断；已确定定位后按 API 上限分批提交，拒绝共享记录及不确定定位。客户状态继续独立提交，避免附带字段转换失败牵连客户列。状态决策成功或无差异才消费，留痕由 DAO 批量锁内合并。
- `extra_data.snowReconcile.additionalWritebackPendingFields` 与观察结果同事务保存，失败或中断后由候选轮转补偿，并重新遵守当前字段映射与内部状态授权；无差异/成功及明确跳过移除待补偿字段，版本不符时保留新观察结果。上层汇总补充字段失败，批次日志记录 SN 核验、DB 更新和飞书回写分段耗时。
- 无新增表、配置键或任务；需更新 API/任务进程。原有历史单、无记录、人工状态保护、演练和终态降频逻辑继续适用。
