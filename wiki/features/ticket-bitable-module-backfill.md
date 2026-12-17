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

执行流（`ticket_snow_bitable_module_backfill_service.py`）：

1. 读配置合并任务参数覆盖 → enabled=false 跳过；运行时表配置缺失（appId/appSecret/appToken/tableId）跳过；
2. 候选前置门卫：`overrideExisting=false` 时系统内无空模块单直接跳过本轮扫表；**覆盖模式开启时不跳过**（候选含"模块非空但表格有值"的单，有无新值必须扫表判定）；
3. 一次性分页扫表（pageSize 500，`query_bitable_records` 同步封装）构建 ticketNo→模块文本映射；只保留模块列非空的行；列值兼容字符串/富文本段 `[{text}]`/单选 `{"text"}` 结构（`_read_field_text`）；
4. 查询系统内命中映射的对应来源单（500/批，ticket_id 升序）：补空模式附加 `module_id IS NULL`；覆盖模式不过滤模块空值；
5. 逐单调 `resolve_module_by_ticket_modle`（moduleMappings 关键词 + hrm_module 精确匹配链）解析；`resolved_module_id` 为空只记 warning 跳过；
6. 定向回填 `_apply_module_backfill`：SQLAlchemy `update()` 只写 module_id/module_code/module_name + extra_data 留痕键 `snow_bitable_module_backfill`（moduleText/matchedBy/resolved*/backfilledAt/mode，覆盖模式追加 previous*）：
   - 补空模式：WHERE 附加 `module_id IS NULL` 乐观守卫（rowcount≠1=conflict 跳过）；
   - 覆盖模式：按主键定位，先比对现值——同 ID 返回 `skipped_same_module` 不写库（幂等），不同才更新并留痕旧值；
7. 模块实际变化后联动编排：replayAssignment 开启时调 `replay_assignment_after_module_fill`（覆盖分支 full_recompute=True）→ commit；pushAfterBackfill 开启时调 `_push_group_message_after_backfill`（场景开关判定 + `send_auto_group_message_once`，失败/跳过仅留痕不影响回填主链路）。

定时任务 `module_task.scheduler_maintenance.backfill_service_now_module_from_bitable`（SG 同构 `backfill_sg_module_from_bitable`，参数提取复用通用 builder）：照 reconcile 任务模板（`_build_service_now_module_backfill_override` 平铺参数/驼峰下划线别名 + docstring 契约）。

## 为什么直接写库不会被 SN 同步冲掉

SN 同步按快照哈希增量：extra_data 的 external_field_mapping 快照未变化的单整条跳过（12-03 INC00002356902 排查实锤 AI 补模块不会被后续 SN 轮次清掉）。回填只动 module_* 三字段与新增留痕键，不碰快照哈希，天然幂等安全。B1 模块守卫（6e2f66f6）场景白名单 snow_pull/sg_pull 内拦截"映射未命中覆写"，与回填定向 UPDATE 无交集。

## 与负载均衡分配（需求A）的关系

回填补人走 `replay_assignment_after_module_fill`；需求 A（人员池负载均衡）落地后该重放自动走池策略（同一 `resolve_ticket_assignment` 入口），无需额外适配。

## 测试与验证

- `tests/test_ticket_snow_bitable_module_backfill.py` 29 用例（12-17 扩展后）：归一化（默认值/列名回退/上限夹取/新开关默认关）、跳过口径（关开关/配置缺失/扫表失败/无模块行/无命中单）、映射构建（空模块过滤/富文本摊平/单选摊平）、定向回填真实 ORM（只写三字段+留痕/IS NULL 守卫 conflict）、覆盖模式（覆盖成功+留痕旧值/同模块幂等跳过/补空模式对非空单仍 conflict）、整链路（覆盖模式覆盖非空单/pushAfterBackfill 触发一次推送/默认不推送）、推送助手（场景未启用跳过/已发送去重透出/推送异常隔离）；其余口径（dryRun 不写库、解析失败不写、单次上限截断、全链路写库留痕）保留回归；
- 回写侧 `tests/test_ticket_snow_bitable_writeback.py`（12-17 扩展 TestFillIfEmptyMapping）：目标列有值跳过/目标列空写入/新增路径形态不拦截/未开启映射不受影响/归一化保留布尔；
- 回归：sync 链路 234 过 + 全量 2332 过（唯一失败 test_ticket_sync_module_guard 为 HEAD 存量，与本次无关，已用 stash 基线复核）+ ruff 改动文件全净（config_service 14 处 E501 为 HEAD 存量）+ web build:prod 过。

## 部署欠账

服务端重启 + Web 重建 dist + 任务管理登记任务（建议 30min）+ 配置页开启（先 dryRun 观察）。阿里云开启覆盖模式前建议先 dryRun 核对"将覆盖什么"（overwritten 计数与 details），确认 moduleMappings 对表格 POS 文本的解析口径后关 dryRun。
