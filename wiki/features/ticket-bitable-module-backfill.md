# SN 空模块工单回填设计（bitableModuleBackfill）

## 背景与需求

SN 直连单（INC/SCTASK 号段）同步进系统时部分单解析不出模块（module_id 为空，阿里云实测 1813 条中 487 条）。人工在飞书多维表格"系统模块"列修正后，现有链路无法回流：bitablePull 的 `skipNumberPrefixes=["INC","SCTASK"]` 语义是**整条跳过**（防表格覆盖 SN 单，`resolve_bitable_pull_conflict` 命中前缀直接 continue），所以表格改 INC 单的模块永远不同步。

用户拍板（2026-12-09）：

1. 触发方式：定时任务（建议 30 分钟一轮），不做 SN 拉取实时内联（先跑一周看时效）；
2. 存量首轮回填的分派通知量：接受一次性噪音（另配 maxTicketsPerRun 限流）；
3. 实施顺序：先本需求（B）后负载均衡分配（A，另文）；
4. 覆盖口径：只补空不覆盖（系统已有模块含 AI 补的一律不动）；表格空模块行不参与（不清空系统值）；其他字段（门店/商家/状态/人员）一概不碰；解析不出内部模块不猜、只记日志。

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
| replayAssignment | true | 回填成功后重放工单→人员映射（只补空处理人） |

执行流（`ticket_snow_bitable_module_backfill_service.py`）：

1. 读配置合并任务参数覆盖 → enabled=false 跳过；运行时表配置缺失（appId/appSecret/appToken/tableId）跳过；
2. 一次性分页扫表（pageSize 500，`query_bitable_records` 同步封装）构建 ticketNo→模块文本映射；只保留模块列非空的行；列值兼容字符串/富文本段 `[{text}]`/单选 `{"text"}` 结构（`_read_field_text`）；
3. 查询系统内 `del_flag=0 AND module_id IS NULL AND ticket_no IN (...)` 的候选（按 ticket_id 升序保证截断语义稳定；工单号 500/批拆分查询）；
4. 逐单调 `resolve_module_by_ticket_modle`（moduleMappings 关键词 + hrm_module 精确匹配链）解析；`resolved_module_id` 为空只记 warning 跳过；
5. 定向回填 `_apply_module_backfill`：SQLAlchemy `update()` 语句只写 module_id/module_code/module_name + extra_data 留痕键 `snow_bitable_module_backfill`（moduleText/matchedBy/resolved*/backfilledAt），**WHERE 附加 `module_id IS NULL` 乐观守卫**（rowcount≠1 视为 conflict 跳过——并发/人工已补时不覆盖）；成功后同步内存实体供后续重放读新值；
6. replayAssignment 开启时调 `replay_assignment_after_module_fill`（AI 补模块重放先例，只补"当前处理人 id 为空"的纯邮箱兜底角色），复写则 commit。

定时任务 `module_task.scheduler_maintenance.backfill_service_now_module_from_bitable`：照 reconcile 任务模板（`_build_service_now_module_backfill_override` 平铺参数/驼峰下划线别名 + docstring 契约）。

## 为什么直接写库不会被 SN 同步冲掉

SN 同步按快照哈希增量：extra_data 的 external_field_mapping 快照未变化的单整条跳过（12-03 INC00002356902 排查实锤 AI 补模块不会被后续 SN 轮次清掉）。回填只动 module_* 三字段与新增留痕键，不碰快照哈希，天然幂等安全。

## 与负载均衡分配（需求A）的关系

回填补人走 `replay_assignment_after_module_fill`；需求 A（人员池负载均衡）落地后该重放自动走池策略（同一 `resolve_ticket_assignment` 入口），无需额外适配。

## 测试与验证

- `tests/test_ticket_snow_bitable_module_backfill.py` 17 用例：归一化（默认值/列名回退/上限夹取/总段挂载）、跳过口径（关开关/配置缺失/扫表失败/无模块行/无命中单）、映射构建（空模块过滤/富文本摊平/单选摊平）、定向回填真实 ORM（只写三字段+留痕/IS NULL 守卫 conflict）、dryRun 不写库、解析失败不写、单次上限截断、全链路写库留痕；
- 回归：test_ticket_service_now_pull + test_ticket_sync_automation_reuse + test_ticket_snow_bitable_writeback 63 过；job doc 契约 17 过；ruff 新文件全过（config_service 13 处 E501 为 HEAD 存量，行号核对新段外）；web build:prod 过。

## 部署欠账

服务端重启 + Web 重建 dist + 任务管理登记任务（建议 30min）+ 配置页开启（先 dryRun 观察）。
