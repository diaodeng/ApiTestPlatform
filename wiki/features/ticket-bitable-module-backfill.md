# SN 空模块工单回填设计（bitableModuleBackfill）

## 背景与需求

SN 直连单（INC/SCTASK 号段）同步进系统时部分单解析不出模块（module_id 为空，阿里云实测 1813 条中 487 条）。人工在飞书多维表格"系统模块"列修正后，现有链路无法回流：bitablePull 的 `skipNumberPrefixes=["INC","SCTASK"]` 语义是**整条跳过**（防表格覆盖 SN 单，`resolve_bitable_pull_conflict` 命中前缀直接 continue），所以表格改 INC 单的模块永远不同步。

用户拍板（2026-12-09）：

1. 触发方式：定时任务（建议 30 分钟一轮），不做 SN 拉取实时内联（先跑一周看时效）；
2. 存量首轮回填的分派通知量：接受一次性噪音（另配 maxTicketsPerRun 限流）；
3. 实施顺序：先本需求（B）后负载均衡分配（A，另文）；
4. 覆盖口径：只补空不覆盖（系统已有模块含 AI 补的一律不动）；表格空模块行不参与（不清空系统值）；其他字段（门店/商家/状态/人员）一概不碰；解析不出内部模块不猜、只记日志。

用户拍板修订（2026-12-17，起因：表格是 POS 而系统非 POS 的单永远不回流）：

1. 覆盖模式可选：`overrideExisting`（默认关）开启后表格"系统模块"有值且解析成功即**始终覆盖**系统模块（含非空单，旧模块值留痕 previousModuleId/previousModuleName）；关闭保持"只补空"。
2. 覆盖后自动推送：`pushAfterBackfill`（默认关）开启后模块实际变化（补空或覆盖出不同模块）的单联动**自动群推送**——完整复用 `send_auto_group_message_once` 现有门槛（autoPushCondition/自动化范围/场景开关/发送一次去重/锚点），用户第 5 点拍板"不处理"= 不新增幂等键，沿用现有"发送一次"语义：已发过的单不会重复发，未发过且条件命中的单据此建立话题。
3. 人员重放语义分档：补空模式维持只补空处理人；覆盖模式（overwrite 分支）走 `replay_assignment_after_module_fill(full_recompute=True)` 完整重求值（跳过 assignment_origin_unknown 守卫，模块变化可能命中不同池/规则，允许复写已有处理人）。
4. 写表格模块字段（bitableWriteback 方向）：fieldMappings 新增 `fillIfEmpty` 行级开关（默认关）——开启后目标列已有值时跳过写入（系统不覆盖表格人工值），仅目标列为空时写系统值；新增路径（current_fields 仅附件空列）天然不拦截。

## 方案

配置段 `snowPull.bitableModuleBackfill`（默认关 + dryRun 开，照 bitableWriteback 灰度先例）：

| 键 | 默认 | 说明 |
|---|---|---|
| enabled | false | 总开关 |
| dryRun | true | 演练只统计不写库 |
| appToken/tableId | 空 | 独立配置优先，bitableCommon/feishuAuth 兜底合并 |
| ticketNoField | (IT)SNow工单号_TICKET_NO | 工单号反查列名（与 bitablePull.ticketNoField 同源） |
| moduleField | 系统模块 | 模块列名 |
| maxTicketsPerRun | 100 | 单次上限（0=不限制，1-500 夹取） |
| replayAssignment | true | 回填成功后重放工单→人员映射（补空只补空处理人；覆盖模式完整重求值） |
| overrideExisting | false | 覆盖模式：表格模块覆盖系统已有模块（旧值留痕） |
| pushAfterBackfill | false | 模块实际变化后联动自动群推送（沿用推送条件与发送一次去重） |

### 当前执行流（SN 和 SG 共用）

1. 任务参数支持 `lookbackMinutes`（默认 20，1～10080）、`batchSize`（默认 50，1～100）和 `updatedAtField`（默认自动发现唯一的 1002 类型列），平铺或嵌套均可。建议每 10 分钟调度。补空模式先按来源查一张空模块单，覆盖模式跳过前置判断。
2. `TicketModuleWindowService` 固定起止毫秒。飞书 records/search 的 ExactDate 可能按自然日截断，过滤条件取起始日期及其后，按修改时间降序，只投影工单号、模块和时间，不补查共享链接。本地严格取闭区间，早于起点即停止迭代。时间列不明确、时间值异常、翻页异常均禁止全量回退。
3. 每批按最新非空模块建映射，跨批仅保留工单号去重集合。相同时间按返回顺序取首个非空值。飞书分页保护为 200 页，超限或重复令牌需检查报错。补空、覆盖共用来源条件。候选在批内按主键排序，按批读取启用模块字典，沿用关键词和 ID、编码、名称优先级。
4. `TicketModuleBackfillDao` 按工单号批查，正式运行锁内读取最新行，单条 CASE UPDATE 写入三字段与留痕。补空额外守卫 IS NULL，覆盖记录旧值。受影响行数不符整批回滚。每批提交后仅对变化工单按原有锁和去重语义重放分派、尝试群推送。人员重放失败继续同批其余单，随后报错，失败单需单独补偿。
5. `maxTicketsPerRun` 按计划变更跨批累计，不消耗在未解析、同模块的重复记录上。达到上限停止，不为统计总数继续翻页。capped 仅统计当前批已看到的超额项，limitReached 标识触顶。演练不写库，结果明细最多 50 条。已提交批次不会因后页失败回滚，固定窗口不提供持久游标，超时或触顶需扩大窗口补跑。

定时任务 `module_task.scheduler_maintenance.backfill_service_now_module_from_bitable`（SG 同构 `backfill_sg_module_from_bitable`，参数提取复用通用 builder）：照 reconcile 任务模板（`_build_service_now_module_backfill_override` 平铺参数/驼峰下划线别名 + docstring 契约）。

## 为什么直接写库不会被 SN 同步冲掉

SN 同步按快照哈希增量：extra_data 的 external_field_mapping 快照未变化的单整条跳过（12-03 INC00002356902 排查实锤 AI 补模块不会被后续 SN 轮次清掉）。回填只动 module_* 三字段与新增留痕键，不碰快照哈希，天然幂等安全。B1 模块守卫（6e2f66f6）场景白名单 snow_pull/sg_pull 内拦截"映射未命中覆写"，与回填定向 UPDATE 无交集。

## 与负载均衡分配（需求A）的关系

回填补人走 `replay_assignment_after_module_fill`；需求 A（人员池负载均衡）落地后该重放自动走池策略（同一 `resolve_ticket_assignment` 入口），无需额外适配。

## 测试与验证

- `tests/test_ticket_snow_bitable_module_backfill.py` 覆盖增量时间和分页边界、真实 SQL 次数、幂等和回滚，以及原有行为：归一化（默认值/列名回退/上限夹取/新开关默认关）、跳过口径（关开关/配置缺失/扫表失败/无模块行/无命中单）、映射构建（空模块过滤/富文本摊平/单选摊平）、定向回填真实 ORM（只写三字段+留痕/IS NULL 守卫 conflict）、覆盖模式（覆盖成功+留痕旧值/同模块幂等跳过/补空模式对非空单仍 conflict）、整链路（覆盖模式覆盖非空单/pushAfterBackfill 触发一次推送/默认不推送）、推送助手（场景未启用跳过/已发送去重透出/推送异常隔离）；其余口径（dryRun 不写库、解析失败不写、单次上限截断、全链路写库留痕）保留回归；
- 回写侧 `tests/test_ticket_snow_bitable_writeback.py`（12-17 扩展 TestFillIfEmptyMapping）：目标列有值跳过/目标列空写入/新增路径形态不拦截/未开启映射不受影响/归一化保留布尔；
- 回归：sync 链路 234 过 + 全量 2332 过（唯一失败 test_ticket_sync_module_guard 为 HEAD 存量，与本次无关，已用 stash 基线复核）+ ruff 改动文件全净（config_service 14 处 E501 为 HEAD 存量）+ web build:prod 过。

## 部署

先确认数据源有可读的最后更新时间列。部署服务端及任务进程，更新前端文档。无数据库迁移。新旧窗口语义不同，先用演练核对 planned 与明细，必要时显式扩大回看窗口。
