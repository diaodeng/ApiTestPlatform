# 定时任务使用说明

系统包含两类定时任务入口：**系统监控 → 定时任务**（系统任务）和 **QTR → 定时任务**（QTR 测试任务）。两者底层同为 Celery 周期任务，区别是 QTR 页面专用于"执行用例测试"这一个任务目标，参数通过可视化组件填写；系统任务页面可以创建任意注册任务。

每个任务的参数含义都内置在系统中：在任务的新增/编辑弹窗（以及详情弹窗）里，**任务注册键**和**任务参数**旁边有一个问号图标，点击即可查看该任务的功能说明、参数表和参数示例，并支持一键复制/填入参数示例。本文档是这些说明的完整版汇总。

## 通用说明

### 任务怎么创建

1. 进入 **系统监控 → 定时任务**（或 **QTR → 定时任务**），点击"新增"。
2. 填写任务名称；选择**任务注册键**（即调用目标，决定这个任务执行什么逻辑）。下拉选项**上行显示任务中文名**（取自任务说明首行标题，一眼可看出用途），**下行灰色小字显示任务注册键**；搜索时输入中文名片段（如"清理"）或注册键片段（如 `cleanup`）均可命中。
3. 选择调度类型并配置：
   - **Cron**：5 位 Cron 表达式（分 时 日 月 周），如 `0 9 * * *` 表示每天 9:00；可用"生成表达式"按钮可视化生成。
   - **间隔**：按固定间隔重复执行，如每 30 分钟。
   - **单次**：到指定时间只执行一次，适合一次性补数。
4. 在**任务参数**里填 JSON 对象（各任务参数见下文）；执行方式、允许并发、锁超时一般保持默认。
5. 启用后即按调度自动执行；也可在列表中"执行"按钮手动触发一次。

### 任务参数怎么填

- 参数是一个 **JSON 对象**，如 `{"limit": 50}`。
- 多数任务的参数同时支持**驼峰**（`startTime`）和**下划线**（`start_time`）两种写法，效果相同。
- 不传的参数使用该任务的默认值或全局配置；参数留空 `{}` 通常可以执行。
- 系统会自动注入 `_task_id` 等内部字段，**无需也不应该**在参数里填写。
- 拿不准时，点问号复制参数示例，再按需修改。

### 运行与排查

- 任务列表显示最近执行状态/耗时/累计次数；"执行中任务"可查看实时运行态并取消/终止。
- **调度日志**记录每次执行的开始/结束/异常；日志支持按 **TID（trace_id）** 搜索，串起同一次执行链路的全部日志（详见《关于定时任务》）。
- 任务执行失败会写入异常堆栈，排查思路：先看异常信息，再按 TID 到对应服务日志（如 Agent 工作区、server/logs）追踪。

---

## 各任务使用说明

### 清理测试报告

- **调用方法**：`module_task.scheduler_maintenance.cleanup_test_reports`
- **功能**：按报告 ID 或时间范围删除测试报告，可限定用户。
- **参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| ---- | ---- | ---- | ---- | ---- |
| reportIds | 数组（报告ID） | 与时间范围二选一 | [] | 按报告 ID 清理，优先于时间范围 |
| beginTime | 日期/日期时间 | 与时间范围二选一 | 无 | 时间范围开始 |
| endTime | 日期/日期时间 | 与时间范围二选一 | 无 | 时间范围结束 |
| userId | 数字 | 否 | 无 | 只清理该用户的报告 |

- **参数示例**：

```json
{"beginTime": "2026-01-01 00:00:00", "endTime": "2026-02-01 00:00:00", "userId": 4}
```

- **注意**：删除不可恢复，建议先在报告管理页面确认范围。

### 远端工单拉取

- **调用方法**：`module_task.scheduler_maintenance.pull_public_ticket_sync`
- **功能**：从远端系统拉取待同步工单并回写确认（ack）。
- **参数**：均可选，留空使用「系统配置 → 工单同步」全局配置。

| 参数 | 类型 | 说明 |
| ---- | ---- | ---- |
| consumer | 字符串 | 同步消费者标识 |
| limit | 数字 | 单次拉取上限 |
| includeClosed | 布尔 | 是否包含已关闭工单 |
| pullUrl / ackUrl | 字符串 | 拉取/回写地址覆盖 |
| sourceSystem | 字符串 | 远端系统标识覆盖 |
| credentialBindingId | 字符串 | 凭证绑定覆盖 |
| origin | 字符串 | 非敏感 Origin 请求头覆盖 |

- **参数示例**：

```json
{"limit": 50, "includeClosed": false}
```

- **注意**：一般留空参数按 Cron 调度即可；结果计数见任务日志。

### 飞书多维表格工单拉取

- **调用方法**：`module_task.scheduler_maintenance.pull_feishu_bitable_ticket_sync`
- **功能**：从飞书多维表格主动拉取工单并同步进本系统。
- **参数**：均可选，留空使用「工单同步配置 → 飞书拉取」配置；支持 `bitablePull` 嵌套对象或平铺字段。

| 参数 | 类型 | 说明 |
| ---- | ---- | ---- |
| appId / appSecret | 字符串 | 飞书应用凭证覆盖 |
| appToken / tableId / viewId | 字符串 | 表格/表/视图覆盖 |
| pageSize | 数字 | 分页大小 |
| filterFormula | 字符串 | 飞书筛选公式覆盖 |
| ticketNoField / updatedAtField / sortField | 字符串 | 工单号/更新时间/排序字段名 |
| createdAfter / createdBefore | 日期时间 | 时间窗口覆盖（别名 startTime/endTime） |
| forceSync | 布尔 | 跳过增量判断强制同步 |
| fieldMappings | 对象 | 字段映射覆盖 |
| automation | 对象 | 同步后自动化配置覆盖 |

- **参数示例**：

```json
{"appToken": "xxx", "tableId": "tblxxx", "pageSize": 100, "forceSync": false}
```

- **注意**：全局配置已在工单同步配置维护时，任务参数建议留空。

### ServiceNow 工单拉取

- **调用方法**：`module_task.scheduler_maintenance.pull_service_now_ticket_sync`
- **功能**：从 ServiceNow 实例（Table API，只读 GET）按 `sys_updated_on` 时间窗增量拉取工单并同步进本系统，工单号以 SN `number` 为准；状态/内容变化自动更新，不重复建单。
- **参数**：均可选，留空使用「工单同步配置 → ServiceNow 拉取」配置；支持 `snowPull` 嵌套对象或平铺字段。

| 参数 | 类型 | 说明 |
| ---- | ---- | ---- |
| enabled | 布尔 | 是否启用本任务链路 |
| instanceUrl | 字符串 | ServiceNow 实例地址覆盖 |
| credentialBindingId | 字符串 | Basic 认证凭证绑定 ID 覆盖 |
| windowMinutes | 数字 | 增量窗口基数（分钟），实际窗口=该值×重叠倍数 |
| windowOverlapMultiplier | 数字 | 窗口重叠倍数（默认 3） |
| pageSize | 数字 | 单页条数 |
| conflictPolicy | 字符串 | 来源冲突策略：skip / overwrite |
| tables | 对象数组 | 表配置列表覆盖；可含 `table`/`enabled`/`queryOverride`/`fieldMappings`，其中 `queryOverride` 是所选表的基础待处理条件，不是默认的时间窗替换项 |
| overrideApplyWindow / override_apply_window | 布尔 | 本次是否在 `tables[].queryOverride` 基础条件上叠加自动 UTC 更新时间窗；临时任务覆盖，不保存到同步配置 |
| commentSync | 对象 | 评论同步覆盖：`{"enabled": true, "includeWorkNotes": false}` |
| forceSync | 布尔 | 跳过快照增量判断强制同步 |
| forceStatusSync | 布尔 | 一次性订正，按有效外部映射强制更新内部状态，表格仍受字段映射限制。日常关闭 |
| automation | 对象 | 同步后自动化配置覆盖 |

- **参数示例**：

```json
{"enabled": true, "windowMinutes": 30, "pageSize": 200, "forceSync": false}
```

- **注意**：每张表的 `queryOverride` 是该表基础待处理条件，主拉取按 `windowMinutes × windowOverlapMultiplier` 在条件上叠加 UTC 更新时间窗（例如 `120×1` 为 120 分钟）；表间状态值不可互换。`overrideApplyWindow` 可控制本次覆盖条件是否叠加自动时间窗，未提供时沿用自动拉取窗口行为。全量补数时可临时放宽 `tables[].queryOverride` 并传 `overrideApplyWindow: false`，跑完恢复任务参数。任务日志的 skipReasons 含 `snapshot_not_changed`（快照未变化）与 `snow_conflict_bitable_owner`（与多维表格拉取来源冲突跳过）。评论同步启用时读取 ServiceNow 工单本体备注字段（`comments`/可选 `work_notes`）幂等同步，不动工单版本；`work_notes` 默认不同步。内部进度默认只在初始化、回流或特殊规则命中时更新。强制订正可能覆盖人工进度。详见[工单同步配置](ticket-sync-automation.md)。

### ServiceNow Resolution SLA 刷新

- **调用方法**：`module_task.scheduler_maintenance.refresh_service_now_resolution_sla`
- **功能**：独立按 SN 各表基础待处理条件分页查询当前待处理全集，关联已有本地工单后读取 Resolution SLA Business time left，更新扩展字段并定向回写已有飞书表格行的文本、数字或日期列；不套主拉取更新时间窗，不与内部非终态集合并集，外部终态仍按表条件过滤。不会触发主工单入库、人员分派、内部状态、AI、附件或群通知。
- **参数**：均可选，留空使用「工单同步配置 → ServiceNow 拉取 → Resolution SLA 刷新」配置；支持 `resolutionSla` 嵌套对象或平铺字段。

| 参数 | 类型 | 说明 |
| ---- | ---- | ---- |
| enabled | 布尔 | 是否执行刷新；默认 false |
| dryRun | 布尔 | 只查询并计算差异，不写数据库/飞书；默认 true |
| batchSize | 数字 | task_sla 查询批量大小（配置 1-200，实际单批最多 50，默认 50） |
| maxTickets | 数字 | 单轮工单上限（1-5000，默认 500） |
| slaNameKeywords | 数组 | Resolution SLA 名称匹配词（默认 `["Resolution"]`） |
| bitableField | 字符串 | 目标飞书文本列名（默认 `Resolution Business Time Left`） |

- **参数示例**：

```json
{"enabled": true, "dryRun": true, "batchSize": 50, "maxTickets": 500}
```

- **注意**：先以演练模式核对任务摘要。候选完整分页校验后按上次尝试时间公平轮转，实际按 `batchSize`（最多 50）查询 SN；每批本地结果批量提交一次，成功后再访问飞书：`batch_get` 单次最多 100 条并完整分页，字段反查 `search` 的 OR 条件单次最多 40 个工单号并完整分页，更新每批最多 50 条且串行执行；字段元数据每批读取一次，只提交差异，不新建附件或发送通知。SN 候选以 sys_id 优先关联本地工单，精确 ticketNo 兜底可包含 legacy 单且不改来源；冲突或无平台单时跳过，按 `lastAttempt` 最早优先轮转再应用 `maxTickets`。只选择 Resolution SLA，不取 Response SLA；非零显示文本原样保存，零写文本 `0`。首次成功定位或定位变化时批量缓存目标 appToken/tableId/recordId，已有有效且相同的缓存不重复更新；record_id 仅使用已验证且绑定当前目标表的缓存，明确不存在时回退字段反查，legacy 缺少目标身份缓存时必须校验匹配字段。重复同号无有效缓存时若命中多条记录，冲突跳过。权限、网络、超时或解析未知不得当作无记录或无 SLA，失败保留上次成功值；缺项读回、超时读回，错误码 1254043 重新定位一次，可定位行错误有界拆分，系统错误直接失败。关闭、退出基础范围或不在本轮候选时保留旧值，只有完整成功并确认无适用 SLA 才清空。dryRun 为零数据库写入、零飞书写入、零清空；日志按阶段记录耗时与请求次数，失败总数完整统计，任务摘要最多保留 50 条失败明细。目标飞书记录不存在时跳过，不创建空行。任务配置默认关闭，需单独登记调度。
- **详细文档**：web/public/docs/ticket-sync-automation.md 的「SN Resolution SLA 剩余工作时间刷新」小节

- **批次建议**：默认 50 条即可。大窗口或接口慢时，可降到 20～30，单轮上限按业务要求调整；例如每轮最多 500 张工单，分成 10 批本地提交。需要持续覆盖所有待处理工单时应结合待处理量、执行耗时和调度间隔设置上限。

### ServiceNow 工单对账

- **调用方法**：`module_task.scheduler_maintenance.reconcile_service_now_ticket_sync`
- **功能** 外部状态模式合并 SN 在办、库内及表格任一侧客户状态非终态（含空值和未知值）的工单和待补偿单，再按编号分批反查更新外部状态、解决时间和回流记录；旧映射模式及强制订正保留历史候选。与拉取任务独立调度，建议每 30 分钟执行一次；候选通过索引分页，远端状态、数据库更新以及飞书客户状态、研发状态和解决时间回写均分批处理。
- **参数**：均可选，留空使用「工单同步配置 → ServiceNow 拉取 → SN 工单对账」配置；支持 `reconcile` 嵌套对象或平铺字段。

| 参数 | 类型 | 说明 |
| ---- | ---- | ---- |
| enabled | 布尔 | 是否启用对账 |
| dryRun | 布尔 | 演练模式：只记录将对账出的动作不写库（默认开） |
| candidateStatuses | 数组 | 旧映射模式或强制订正时筛选 legacy 历史单内部状态；日常外部状态模式使用客户状态名单 |
| missingStatus | 字符串 | 仅跟随模式下历史单查不到时的兜底状态，留空跳过。直连在办单确认不可见时标记 transfered |
| batchSize | 数字 | numberIN 单批工单号数（1-200，默认 50） |
| minAgeMinutes | 数字 | 同一工单两次对账最小间隔（分钟，0 不限），不受 SLA 刷新及普通更新影响 |
| legacyEnabled | 布尔 | 无 SN 拉取标记的历史单是否参与 |
| legacyFinalStatuses | 数组 | 跟随模式下，历史单普通状态变化仅当状态映射结果落在名单内才回刷（默认 closed） |
| maxCandidates | 数字 | 每张表单轮候选上限（1-5000，默认500）；按独立核验时间轮转，历史模式保留终态配额 |
| terminalStatuses | 数组 | 旧映射模式或强制订正的内部终态码列表（默认 closed/rejected） |
| terminalRecheckHours | 数字 | 终态候选重查间隔小时（1-720，默认24），用于发现SN侧重开 |
| forceStatusSync | 布尔 | 一次性订正，按有效外部映射强制更新内部状态，表格仍受字段映射限制。日常关闭 |

- **参数示例**：

```json
{"enabled": true, "dryRun": true, "candidateStatuses": ["processing", "wait_dev"], "missingStatus": "wait_user"}
```

- **注意** `batchSize` 是单批数量，`maxCandidates` 是每张表每轮候选上限。例如两张表各 500、单批 50 时最多执行 20 批；需要缩短单轮覆盖量时可降低 `maxCandidates`，存量按核验时间继续轮转。飞书每次最多批量更新 50 行，附带字段仅实际变化或待补偿时回写；各批日志记录远端核验、数据库和飞书耗时。上线先保持 dryRun=true 观察差集，任何候选查询、批次更新或字段回写业务失败均在任务结果中体现为失败。直连和历史单共用[内部状态同步策略](ticket-sync-automation.md)。默认外部关闭和转出保留内部进度，确认回流后按配置更新。强制订正可能覆盖人工进度，勿长期启用。

SN 与 SG 均按来源的 `resolvedExternalStatuses` 识别终态，转出视为终态。按工单号匹配时逐行核验同号记录。带末尾字母的编号先查原号，再去尾字母补查，两次未命中保留原值。仅表格工单共享轮转上限，只更新客户状态。SG 纯数字单号按 `searchQueues` 限定范围反查，确认不可见时写 `transfered`，查询异常保留原值。详见[工单同步配置](ticket-sync-automation.md)。

### SG 工单拉取

存量对账随拉取执行。可用 `reconcileEnabled`（别名 `reconcile_enabled`，默认关闭）启用无窗 CSV 状态核验（已确认可见的历史来源单也参与，缺失按号确认），沿用 `dryRun`。外部状态模式合并库内和表格非终态工单向 SG 核验。直连在办单有效空结果才表示转出，异常时保留原值。`reconcileLimit`（别名 `reconcile_limit`，默认 50，可选 1–500）分别限制每轮核验和本地倒计时刷新的数量。倒计时刷新无需开启对账。

- **调用方法**：`module_task.scheduler_maintenance.pull_sg_otrs_ticket_sync`
- **功能**：从 SG helpdesk（OTRS/Znuny 前端）按更新时间窗增量抓取工单（所有状态进窗，含关闭单；关闭事件不丢失），经字段映射写入内部工单模型后走公共入库链路（模块归属/状态映射/人员映射/通知/AI 全走平台公共解析）；工单号幂等 + 快照哈希去重；邮件附件（图片/xlsx/log/word 等全类型）采集入库，详情页可查看，确认入库后才下载上传。适用 SG helpdesk 工单进平台场景。
- **参数**：均可选，留空使用「工单同步配置 → SG 工单拉取」配置；支持 `sgPull` 嵌套对象或平铺字段（驼峰/下划线均可）。

| 参数 | 类型 | 说明 |
| ---- | ---- | ---- |
| enabled | 布尔 | 是否启用本任务链路 |
| dryRun | 布尔 | 演练模式：只抓取并判定候选，不写库、不下载附件字节、不上传素材（默认开） |
| host | 字符串 | OTRS 域名覆盖（默认 helpdesk.css1983.com） |
| credentialBindingId | 字符串 | OTRS 账密凭证绑定 ID 覆盖（basic_auth 投影） |
| timeoutSec | 数字 | 单请求超时（秒，5-120） |
| maxTickets | 数字 | 单轮最多处理明细工单数（1-500，默认 50），超过上限时按游标轮转 |
| windowMinutes | 数字 | 增量窗口基数（分钟），实际窗口=该值×重叠倍数（默认 30×3） |
| windowOverlapMultiplier | 数字 | 窗口重叠倍数（覆盖调度间隔与时钟偏差） |
| disableTimeWindow | 布尔 | 关闭时间窗全量拉取（全量补数用） |
| searchStates | 字符串/数组 | 状态过滤覆盖（留空=全部状态进窗） |
| searchQueues | 字符串/数组 | 队列白名单覆盖（留空=全部队列；配置后只拉取/核验白名单内 OTRS 队列的工单，主拉取、存量核验、倒计时刷新全链路生效，队列名须与 OTRS 显示名精确一致，多队列逗号分隔） |
| maxRetries | 数字 | 瞬态错误最大尝试次数 |
| retryDelaySec | 数字 | 瞬态错误基础退避秒数（等待=该值×尝试次数） |
| conflictPolicy | 字符串 | 来源冲突策略：skip / overwrite |
| attachmentMode | 字符串 | 附件策略：auto=内嵌图直连优先其余传飞书 / always_upload=一律传飞书 |
| fieldMappings | 数组 | 字段映射覆盖（[{sourceField, targetField}]） |
| priorityMappings | 对象 | Service P 码 → 内部优先级映射覆盖 |
| forceSync | 布尔 | 跳过快照增量判断强制入库（全量补数用） |

- **参数示例**：

```json
{"enabled": true, "dryRun": false, "maxTickets": 50, "forceSync": false}
```

队列过滤示例（只处理两个队列，其余队列的工单不再拉取和核验）：

```json
{"searchQueues": "CSSVDR Dmall Support,CSS PGLS Dmall"}
```

- **注意**：上线先保持 dryRun=true 跑一轮，核对 dryRunCandidates（工单号/是否新单/附件数）及模块/状态映射后再关闭演练；演练模式不会下载附件或上传附件素材。工单号幂等 + 快照哈希去重（含附件清单签名，OTRS 侧附件增删会触发重入库），重跑不重复建单；来源冲突策略默认让位跳过。附件回写入口见[工单同步配置](ticket-sync-automation.md)「SG 工单拉取」小节，附件映射行不要求填写 `ticketField`，目标列必须是附件列；回写演练只计算差异和附件计划，不读取附件字节、不上传素材。
- **存量补附件**（2026-12-14 起）：对全部开放单跑 `{"maxTickets": 500, "disableTimeWindow": true}` 一轮（附件签名纳入哈希使全部单哈希变化自动重入库补附件）；单张单补附件跑 `{"forceSync": true, "maxTickets": 1}`（需配合窗口参数让目标单进窗，或直接 disableTimeWindow）；已关闭单不在拉取范围无法补。

### ServiceNow 空模块工单回填

- **调用方法**：`module_task.scheduler_maintenance.backfill_service_now_module_from_bitable`
- **功能**：从飞书多维表格按工单号反查"系统模块"列，把模块文本解析成内部模块后，回填到系统内的 SN 直连单（INC/SCTASK 号段）。默认只补空（模块为空的单）；开启"覆盖已有模块"后表格模块始终覆盖系统模块（旧模块值留痕）。表格模块列留空的行两种模式都不参与；解析不出内部模块的只记日志跳过。开启"回填后发群消息"时，模块实际变化的单会尝试自动群推送（沿用现有推送条件与"发送一次"去重）。与 SN 拉取任务独立调度，建议每 10 分钟执行一次，默认回看最近 20 分钟。
- **参数**：均可选，留空使用「工单同步配置 → ServiceNow 拉取 → SN 模块回填」配置；支持 `backfill` 嵌套对象或平铺字段（驼峰/下划线均可）。

| 参数 | 类型 | 说明 |
| ---- | ---- | ---- |
| enabled | 布尔 | 是否启用本任务链路 |
| dryRun | 布尔 | 演练模式：只统计匹配结果不写库（默认开） |
| appToken | 字符串 | 数据源表 appToken 覆盖（留空回退多维表格公共配置） |
| tableId | 字符串 | 数据源表 tableId 覆盖（留空回退多维表格公共配置） |
| ticketNoField | 字符串 | 工单号反查列名（默认 (IT)SNow工单号_TICKET_NO） |
| moduleField | 字符串 | 系统模块列名（默认 系统模块） |
| lookbackMinutes / lookback_minutes | 整数 | 回看最近修改的分钟数，默认 20，范围 1～10080。按整行最后更新时间筛选，建议取调度间隔的两倍 |
| updatedAtField / updated_at_field | 字符串 | 最后更新时间列名。仅有一列该类型时自动识别，多列时请明确指定，缺失时停止读取 |
| batchSize / batch_size | 整数 | 每页和每批的最大行数，默认 50，范围 1～100。大字段较多时可降至 20 |
| maxTicketsPerRun | 数字 | 单次任务最多回填工单数（0=不限制，1-500，默认 100） |
| replayAssignment | 布尔 | 回填成功后是否重放工单→人员映射规则（补空只补空处理人；覆盖模式按新模块完整重求值，默认开） |
| overrideExisting | 布尔 | 覆盖模式：表格模块覆盖系统已有模块（旧值留痕，默认关） |
| pushAfterBackfill | 布尔 | 模块实际变化后联动自动群推送（沿用推送条件与发送一次去重，默认关） |

- **参数示例**：

```json
{"enabled": true, "dryRun": true, "lookbackMinutes": 20, "batchSize": 50, "maxTicketsPerRun": 100}
```

- **上线准备**：在飞书表中确认有自动记录行修改时间的「最后更新时间」列，并授予应用读取表结构和记录的权限。以上三个新增参数填在「系统监控 → 定时任务 → 编辑 → 任务参数」中。每 10 分钟触发可以使用 `*/10 * * * *`。任务只看窗口内的修改，时间列缺失或查询失败不会改成读取整表。
- **补跑**：遇到停机、漏调度、单次到达上限或修改映射后需要重新匹配时，临时扩大回看窗口并按需提高单次上限。例如漏跑一小时可设 `lookbackMinutes=90`。每批单独提交，后续页失败时已完成批次保留。窗口重叠时，同一模块不会重复分派或推送。
- **注意**：上线先保持 dryRun=true 观察"将回填什么"日志，确认解析准确（日志 unresolved 为 0 或可解释）后再关演练。开启覆盖模式前建议先用演练核对 planned 数量和明细，确认表格模块文本都能解析成正确的内部模块。回填只写模块三个字段，其他字段（门店/商家/状态）一概不动；补空模式带"模块为空"守卫，人工/AI 补过的模块不会被覆盖；覆盖模式按表格值覆写并留痕旧模块（`extra_data.snow_bitable_module_backfill` 的 previousModuleId/previousModuleName），同模块重复扫描幂等跳过。回填成功且补人开启时会重放人员映射规则并可能触发分派飞书通知；开启群消息联动后模块变化的单会尝试自动群推送，已发送过群推送的工单不会重复发送（沿用发送一次去重），未发送且满足推送条件的单据此建立群话题。详见[工单同步配置](ticket-sync-automation.md)的"SN 空模块工单回填"小节。

### SG 空模块工单回填

- **调用方法**：`module_task.scheduler_maintenance.backfill_sg_module_from_bitable`
- **功能**：从飞书多维表格按工单号反查"系统模块"列，把模块文本解析成内部模块后，回填到系统内的 SG 提取单（来源系统 sg_pull）。复用 SN 模块回填模式：默认只补空，开启覆盖模式后表格模块覆盖系统已有模块（旧值留痕）；表格模块列留空的行不参与；解析不出内部模块的只记日志跳过。开启"回填后发群消息"时模块实际变化的单联动自动群推送。与 SG 拉取任务独立调度，建议每 10 分钟执行一次，默认回看最近 20 分钟。
- **参数**：均可选，留空使用「工单同步配置 → SG 工单拉取 → SG 模块回填」配置；支持 `backfill` 嵌套对象或平铺字段（驼峰/下划线均可）。

| 参数 | 类型 | 说明 |
| ---- | ---- | ---- |
| enabled | 布尔 | 是否启用本任务链路 |
| dryRun | 布尔 | 演练模式：只统计匹配结果不写库（默认开） |
| appToken | 字符串 | 数据源表 appToken 覆盖（留空回退多维表格公共配置） |
| tableId | 字符串 | 数据源表 tableId 覆盖（留空回退多维表格公共配置） |
| ticketNoField | 字符串 | 工单号反查列名（SG 数据表的工单号列名，在配置页维护） |
| moduleField | 字符串 | 系统模块列名（默认 系统模块） |
| lookbackMinutes / lookback_minutes | 整数 | 回看最近修改的分钟数，默认 20，范围 1～10080。按整行最后更新时间筛选，建议取调度间隔的两倍 |
| updatedAtField / updated_at_field | 字符串 | 最后更新时间列名。仅有一列该类型时自动识别，多列时请明确指定，缺失时停止读取 |
| batchSize / batch_size | 整数 | 每页和每批的最大行数，默认 50，范围 1～100。大字段较多时可降至 20 |
| maxTicketsPerRun | 数字 | 单次任务最多回填工单数（0=不限制，1-500，默认 100） |
| replayAssignment | 布尔 | 回填成功后是否重放工单→人员映射规则（补空只补空处理人；覆盖模式按新模块完整重求值，默认开） |
| overrideExisting | 布尔 | 覆盖模式：表格模块覆盖系统已有模块（旧值留痕，默认关） |
| pushAfterBackfill | 布尔 | 模块实际变化后联动自动群推送（沿用推送条件与发送一次去重，默认关） |

- **参数示例**：

```json
{"enabled": true, "dryRun": true, "lookbackMinutes": 20, "batchSize": 50, "maxTicketsPerRun": 100}
```

- **上线准备**：在飞书表中确认有自动记录行修改时间的「最后更新时间」列，并授予应用读取表结构和记录的权限。以上三个新增参数填在「系统监控 → 定时任务 → 编辑 → 任务参数」中。每 10 分钟触发可以使用 `*/10 * * * *`。任务只看窗口内的修改，时间列缺失或查询失败不会改成读取整表。
- **补跑**：遇到停机、漏调度、单次到达上限或修改映射后需要重新匹配时，临时扩大回看窗口并按需提高单次上限。例如漏跑一小时可设 `lookbackMinutes=90`。每批单独提交，后续页失败时已完成批次保留。窗口重叠时，同一模块不会重复分派或推送。
- **注意**：上线先保持 dryRun=true 观察"将回填什么"日志，确认解析准确后再关演练。只命中来源系统为 sg_pull 的工单，不会误回填其他来源同名号；只写模块三个字段，补空模式带"模块为空"守卫，覆盖模式按表格值覆写并留痕旧模块；回填成功且补人开启时会重放人员映射规则并可能触发分派飞书通知；开启群消息联动后模块变化的单会尝试自动群推送（已发送过的单不会重复发）。回填结果在 `extra_data.snow_bitable_module_backfill` 留档。详见[工单同步配置](ticket-sync-automation.md)的"SG 工单拉取"小节。

### 多维表格记录评论拉取

- **调用方法**：`module_task.scheduler_maintenance.pull_feishu_bitable_record_comments`
- **功能**：扫描本地带 bitableRecordId 的工单，把飞书多维表格记录自带的评论幂等同步为系统工单评论。
- **参数**：均可选。

| 参数 | 类型 | 说明 |
| ---- | ---- | ---- |
| maxTickets | 数字 | 单次最大处理工单数，默认 200 |

- **参数示例**：

```json
{"maxTickets": 200}
```

- **注意**：需在「工单同步配置 → 消息同步」开启 `syncBitableRecordComments`，否则任务直接跳过；任务以异步方式执行（asyncio 驱动），配置读取与飞书外发均为非阻塞。详见[工单附件与评论说明](ticket/ticket-attachment-comments.md)。

### 飞书群消息对账兜底

- **调用方法**：`module_task.scheduler_maintenance.reconcile_feishu_chat_messages`
- **功能**：按时间窗拉取配置群的飞书历史消息，与本地工单评论比对，自动补录飞书长连接漏收的群话题消息。长连接存在固有的静默丢失风险（断线重连耗尽、服务重启、处理异常等），飞书不会重推已消费事件，本任务是唯一能发现并自动修复漏消息的机制。
- **参数**：均可选。

| 参数 | 类型 | 说明 |
| ---- | ---- | ---- |
| lookbackMinutes | 数字 | 回看时间窗（分钟），默认取工单同步配置值（默认 120），范围 5-1440 |
| chatIds | 数组 | 对账群 chat_id 列表覆盖，留空使用工单同步配置（`reconcileChatIds`，再回退 `allowedChatIds`） |

- **参数示例**：

```json
{"lookbackMinutes": 120, "chatIds": ["oc_xxx"]}
```

- **注意**：
  - 需在「工单同步配置 → 评论同步」开启总开关，且能解析出飞书应用凭证，否则直接跳过；
  - 对账群必须在「允许群 chat_id」白名单内，白名单外的群会被过滤；
  - 补录复用 `message_id` 幂等键，已入库消息零成本跳过，不会产生重复评论，可放心高频执行；
  - 建议执行频率不低于长连接断链恢复的最坏时长（如每 30 分钟一次）；
  - 单群单次最多拉取 2000 条消息，超出部分由下一轮时间窗覆盖；
  - 任务以异步方式执行，飞书 API 调用均为非阻塞。配置项见[工单同步自动化说明](ticket-sync-automation.md)。

### 工单飞书群成员同步

- **调用方法**：`module_task.scheduler_maintenance.sync_feishu_group_members`
- **功能**：按配置的群列表拉取飞书群成员（姓名+open_id），逐个补齐邮箱、计算姓名拼音、按邮箱匹配系统用户软关联，按群全量覆盖本地缓存表 `ticket_feishu_group_member`。作为手动发消息 @ 人下拉的本地联系人数据源。
- **参数**：均可选。

| 参数 | 类型 | 说明 |
| ---- | ---- | ---- |
| chatIds | 数组 | 手动指定待同步群 chat_id 列表；留空读工单同步配置 `groupMemberSync.chatIds`，配置也为空时回退「群推送 → 优先级路由」中配置的所有群（去重合并） |

- **参数示例**：

```json
{"chatIds": ["oc_15203ab07d26c830240fdb9caa8de501"]}
```

- **注意**：
  - 群列表三级来源：任务参数 chatIds > 配置 `groupMemberSync.chatIds` > 群推送优先级路由群并集；均为空时任务跳过并记日志；
  - `groupMemberSync.enabled` 关闭时定时触发跳过（任务参数显式传 `chatIds` 或页面手动刷新不受限制）；
  - 邮箱详情逐个查询（每次约 50ms 间隔），群越大耗时越长（58 人约 5 秒），建议每天一次；
  - 单群失败不影响其他群，结果摘要的 `failedChats` 记录失败群与原因；
  - 配置项详见[工单同步自动化说明](ticket-sync-automation.md)的「7.6 群成员同步」小节。

### 工单人维度催办

- **调用方法**：`module_task.scheduler_maintenance.ticket_person_overdue_reminder`
- **功能**：按数据行人员字段聚合超期工单并催办相关人员；支持全员或指定用户。
- **参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| ---- | ---- | ---- | ---- | ---- |
| isAll | 布尔 | 否 | false | true 全员催办，忽略 userId/email |
| userId | 数字 | 否 | 无 | 只催办该用户 |
| email | 字符串/数组 | 否 | 无 | 只催办该邮箱对应用户 |
| appToken / tableId / viewId / filterFormula / personField / timeField / dataSource / pageSize | 同全局配置 | 否 | 全局配置 | 任务级覆盖 |
| receivers | 数组/逗号分隔字符串 | 否 | 按圈人规则 | 固定收件人整单直发（邮箱或姓名） |
| circleMode | 字符串 | 否 | 全局配置 | person=按人员字段聚合；rule=按 receiverRules 圈人 |
| personReminder | 对象 | 否 | 无 | 嵌套写法，上述配置项整体传入 |

- **参数示例**：

```json
{"isAll": true}
```

- **注意**：不传 isAll/userId/email 时任务跳过（不算失败）。圈人规则详见《工单通知圈人规则》。

### 工单汇总统计通知

- **调用方法**：`module_task.scheduler_maintenance.ticket_summary_report`
- **功能**：按时间范围汇总工单处理数据并推送汇总卡片到配置的飞书群/机器人。
- **参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| ---- | ---- | ---- | ---- | ---- |
| startTime | 日期时间 | 否 | 服务默认口径 | 统计开始时间 |
| endTime | 日期时间 | 否 | 服务默认口径 | 统计结束时间 |

- **参数示例**：

```json
{"startTime": "2026-10-01 00:00:00", "endTime": "2026-10-02 00:00:00"}
```

- **注意**：通知渠道在「工单同步配置」维护，未配置时任务自动跳过；定时调度建议留空参数。

### 工单版本登记对账

- **调用方法**：`module_task.scheduler_maintenance.ticket_version_registration_check`
- **功能**：对比本地工单「预计修复版本」与飞书多维表格版本登记表「CR# or IN# or Jira No.」字段做两层检查——①未登记工单清单；②已登记工单的本地版本号与表格发布版本是否一致（按点分段数值比较）。结果发给配置的收件人（飞书私聊/推送配置）。
- **参数**：无业务参数，示例 `{}`；表格链接、字段名、版本范围、收件人、发送模式等全部在「工单同步自动化 → 通知任务 → 工单版本登记对账」中维护。
- **参数示例**：

```json
{}
```

- **注意**：配置未启用、收件人为空或表格链接/登记工单号字段名不完整时任务跳过（日志给出 skipReason），不算失败；工单状态默认不过滤（含已关闭都检查），配置了「排除工单状态」才过滤；发布版本字段未配置时只做登记对比不做版本一致性检查（日志说明）；两份清单都为空时不发送消息。

### 工单仓库分支自动探测回填

- **调用方法**：`module_task.scheduler_maintenance.ticket_repo_ref_auto_probe`
- **功能**：对「分支留空的启用仓库映射」与「默认分支为空的已确认版本中心记录」，经 Agent 对仓库执行只读远端探测（git ls-remote），服务端按版本号档位规则（分支末段精确=版本 > tag 精确 > 分支包含 > tag 包含 > 默认分支）匹配后自动回填：映射分支补全（tag 命中写 `tag:名称` 格式），版本中心沉淀匹配到的分支（tag 不沉淀——tag 是代码快照不是分支）。全程**只补空不覆盖**，人工填写永远优先。
- **参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| ---- | ---- | ---- | ---- | ---- |
| batchSize | 数字 | 否 | 20 | 单轮最多处理的映射/版本缺口数量 |
| timeoutSeconds | 数字 | 否 | 60 | 单仓探测等待 Agent 响应上限（秒） |

- **参数示例**：

```json
{"batchSize": 20, "timeoutSeconds": 60}
```

- **注意**：
  - 探测走 Agent 本机网络与凭证（与 AI 分析 bare clone 同要求）；无可用 Agent（AI 分析配置与在线列表均为空）时整轮跳过，不算失败；
  - 探测失败的仓库跳过并计入 skipReasons，不影响其他仓库；Agent 版本过旧（无 requestType=13 分支）时同样按失败跳过，升级 Agent 后自动恢复；
  - 版本号无匹配分支/tag 时不回写（AI 分析时该场景会回退默认分支）；
  - 版本中心的默认分支只沉淀分支不沉淀 tag，tag 命中在结果 details 中说明（tag_skipped）；
  - 回填结果有 details 审计（每仓 mappingUpdates/versionUpdates 明细），填错了人工改回来即可（自动回填不碰人工已填值）；
  - 相关配置与手动回填入口见[AI仓库映射说明](ticket_ai_repo_mapping.md)。

### 统一凭证刷新

- **调用方法**：`module_task.scheduler_maintenance.refresh_credentials`
- **功能**：刷新所有开启自动刷新的 HTTP 凭证（登录链或刷新链）并回写新凭证。
- **参数**：无业务参数，示例 `{}`。
- **注意**：单凭证失败不影响其他凭证；http_refresh 模式未配置 refresh_response_mapping 必然失败，见《凭证管理》。任务日志中"凭证定时刷新完成"行的 failed 计数才是业务刷新失败；如遇任务终态异常可重跑，不影响凭证数据。

### 凭证提醒

- **调用方法**：`module_task.scheduler_maintenance.check_credential_alerts`
- **功能**：扫描凭证临期与刷新失败并按配置推送提醒。临期=凭证的 `expire_time` 进入提前量窗口（默认 48 小时）；刷新失败=最近刷新状态为 `failed`。提醒内容按模板渲染（变量：`$credential_name`/`$event_label`/`$event_detail`/`$expire_time`/`$remaining_hours`/`$refresh_message`/`$now` 等），发送到凭证管理页"提醒配置"卡选择的渠道（推送配置多选或飞书应用直发）。
- **参数**：无业务参数，示例 `{}`。扫描范围与提醒行为全部来自系统参数 `credential.notify`（凭证管理页 → 提醒配置页签维护）。
- **注意**：
  - 需先在凭证管理页开启提醒总开关并选择推送渠道，否则任务空跑（日志提示"凭证提醒未开启"）。
  - 同一凭证同一事件在节流窗口（默认 24 小时）内只发一次，不会重复轰炸；提醒发送留痕在凭证操作审计（operation_type=credential_alert）。
  - 建议执行周期 1~6 小时；临期判定以 `expire_time` 字段为准（手动填写或刷新链路回写），无该字段的凭证不会触发临期提醒。

### 门店大数据同步

- **调用方法**：`module_task.scheduler_maintenance.sync_store_from_unidata`
- **功能**：从大数据平台（Unidata）按同步链路拉取门店维表，增量合并进本地门店配置表（日志拉取弹窗与门店配置管理页使用的数据）。同步链路在 **系统参数 `ticket.logPull.storeSync`** 中维护，每条链路包含：数据源编码（引用大数据查询数据源）、环境分组（prod/uat 等）、只读 SQL、列映射（SQL 结果列 → 门店字段）、行数与超时上限。
- **参数**：

  | 参数 | 类型 | 必填 | 默认值 | 说明 |
  | ---- | ---- | ---- | ---- | ---- |
  | targetName | 字符串 | 否 | 全部启用链路 | 只执行指定名称的链路（平铺写法 `targetName` / `target_name` 均可） |

  示例：`{"targetName": "生产门店同步"}` 或 `{}`。
- **注意**：
  - 合并语义为按四元组（环境+商户编号+机构编号+SAP机构编号）新增/更新；大数据中已消失的门店默认**只记录日志不删除**，链路配置 `removeMissing=true` 才会物理清理。
  - 未配置参数或无启用链路时任务直接跳过；单链路失败不影响其他链路，各链路新增/更新/移除/失败计数见任务日志。
  - 查询结果被截断（超过 maxRows，上限 10000）时日志告警，需调大上限或改 SQL 分批。
  - 手动触发也可在门店配置管理页点"从大数据同步"按钮（等价于不带参数执行本任务）。

### 自定义统计方案执行

- **调用方法**：`module_task.scheduler_maintenance.ticket_custom_statistics_report`
- **功能**：执行自定义统计方案并按方案配置发送通知。
- **参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| ---- | ---- | ---- | ---- | ---- |
| profileCodes | 数组/逗号分隔字符串 | 否 | 全部启用方案 | 统计方案编码 |
| startTime / endTime | 日期时间 | 否 | 方案自身口径 | 统一覆盖时间，必须成对传入 |

- **参数示例**：

```json
{"profileCodes": ["P001", "P002"]}
```

- **注意**：方案在「自定义统计方案」页面维护；时间覆盖只影响本次执行。

### 每日统计快照

- **调用方法**：`module_task.scheduler_maintenance.ticket_daily_statistics_snapshot`
- **功能**：生成工单每日统计快照，支持默认（昨天）/单日/范围三种模式。
- **参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| ---- | ---- | ---- | ---- | ---- |
| statisticsDate | YYYY-MM-DD | 否 | 无 | 单日模式目标日期，与范围模式互斥 |
| beginDate / endDate | YYYY-MM-DD | 否 | 无 | 范围模式逐日补跑（含首尾） |

- **参数示例**：

```json
{"statisticsDate": "2026-10-08"}
```

- **注意**：定时调度留空（统计昨天）；范围模式某天失败不影响其他天（见返回 failedDays）。
- **统计排除口径**：快照按生成时点的统计排除口径生成，被标记「统计排除」的工单不参与快照。事后对存量工单做排除/恢复后，可传 `beginDate + endDate` 范围模式重算受影响日期的历史快照（每日 upsert 覆盖，单次不超过 366 天）。

### 业务周统计快照

- **调用方法**：`module_task.scheduler_maintenance.ticket_business_week_statistics_snapshot`
- **功能**：生成业务周统计快照，支持上一完整业务周/单个业务周/范围补跑。
- **参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| ---- | ---- | ---- | ---- | ---- |
| periodStartTime | 日期或日期时间 | 否 | 上一完整业务周 | 单个业务周开始时间（别名 businessWeekStart） |
| beginTime / endTime | 日期或日期时间 | 否 | 无 | 范围补跑，按 7 天步进 |

- **参数示例**：

```json
{"periodStartTime": "2026-09-28"}
```

- **注意**：只传日期时时刻自动取业务周开始时刻；范围模式某周失败不影响其他周；同样按统计排除口径生成，`beginTime + endTime` 范围模式可用于排除标记变化后重算历史业务周快照（单次不超过 160 周）。

### 专题工单会话统计

- **调用方法**：`module_task.scheduler_maintenance.ticket_topic_stats_report`
- **功能**：拉取飞书群消息统计专题工单会话状态/分类，发送统计卡片。
- **参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| ---- | ---- | ---- | ---- | ---- |
| sources | 数组 | 是（首次） | 无 | 群来源列表，每项含 name、chatId、priority |
| appId / appSecret | 字符串 | 是（首次） | 无 | 飞书应用凭证 |
| startDate / endDate | YYYY-MM-DD | 否 | 上海时区当天 | 统计日期范围 |
| receiveChatIds | 数组/逗号分隔 | 否 | sources 群 | 卡片接收群（别名 appChatIds） |
| send | 布尔 | 否 | false | 是否发送卡片 |
| keyword | 字符串 | 否 | TRunner | 卡片副标题关键字 |
| categoryMode | 字符串 | 否 | keywords | keywords=关键词分类；ai=AI 自动分类 |
| aiProviderCode / aiPromptCode / aiPromptContent | 字符串 | 否 | 配置中心 | AI 分类配置 |
| couponKeywords / stampKeywords / memberKeywords / promoKeywords / closedKeywords / conclusionKeywords | 数组 | 否 | 内置词表 | 各分类补充关键词 |
| pageSize | 数字 | 否 | 50 | 单页拉取消息数 |

- **参数示例**：

```json
{"sources": [{"name": "券登记群", "chatId": "oc_xxx", "priority": 1}], "appId": "cli_xxx", "send": true}
```

- **注意**：sources/appId/appSecret 固定后建议存为任务参数；AI 分类配置在 AI 配置中心维护。

### 日志拉取后台扫描

- **调用方法**：`module_task.scheduler_maintenance.scan_log_pull_records`
- **功能**：周期扫描日志拉取记录：提交待提交申请、探测外部结果、标记超时失败。
- **参数**：无业务参数，示例 `{}`。
- **注意**：建议每 1-5 分钟调度一次。

### AI分析恢复扫描

- **调用方法**：`module_task.scheduler_maintenance.scan_pending_recovery_ai_tasks`
- **功能**：扫描连接中断等待补交（pending_recovery）的 AI 分析任务，恢复写回或置失败并通知；同时补偿拆分子任务已终态但父任务未收尾、或汇总已完成但尚未回填父任务的情况。每轮最多检查 100 个符合补偿条件的拆分父任务，普通分析任务不参与这项补偿。
- **参数**：无业务参数，示例 `{}`。
- **注意**：恢复期限由 AI 分析服务内部配置决定；只有 Agent 补交的**成功**结果才会自动写回，补交为失败契约（如 Agent 执行报错、连接中断污染响应）时不会反复排队，等待到恢复期限后任务置为失败并发送通知——此时 Agent 侧任务可能已实际执行完成，可在 Agent 工作区对应任务目录下查看 result.json 取回结果，或重新发起分析。

### 服务端异常告警扫描

- **调用方法**：`module_task.scheduler_maintenance.scan_exception_alerts`
- **功能**：扫描异常事件表中自上次告警后有新增发生的指纹，按 `system.exceptionAlert` 配置完成黑白名单过滤、去重窗口、告警时段判定后发送告警（推送配置/飞书应用直发群），达到阈值时发起飞书电话加急。
- **参数**：无业务参数，示例 `{}`。行为全部由 `system.exceptionAlert` 配置驱动。
- **注意**：告警默认关闭（`enabled=false` 整轮跳过）；告警时段外静默（事件保留、时段恢复后统一发送）；告警链路自身异常固定不告警（防自激）；发送失败下轮自动重试。配置说明见 [服务端异常监控与告警](exception-alert.md)。

### 轻量AI超时补偿

- **调用方法**：`module_task.scheduler_maintenance.retry_light_ai_timeout`
- **功能**：扫描最近时间窗内 AI 执行审计中错误码为 `AI_TIMEOUT` 的轻量 AI 失败记录（统一提取/翻译/标题总结三类），按工单聚合去重后用工单当前数据重新执行。多层防重：已有更晚成功记录跳过、工单侧缓存命中跳过、近期活跃工单跳过、补偿次数达上限跳过；只重跑 AI 与字段写回，不触发群通知/自动化等同步副作用。
- **参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| ---- | ---- | ---- | ---- | ---- |
| windowHours | 数字 | 否 | 48 | 失败扫描时间窗（小时） |
| batchSize | 数字 | 否 | 50 | 单轮最大补偿工单数（上限200） |
| maxRetryPerTicket | 数字 | 否 | 3 | 单工单单任务最大补偿次数，超限留人工处理 |
| activeMinutes | 数字 | 否 | 30 | 活跃保护窗口（分钟），近期更新过的工单本轮跳过 |
| syncScene | 字符串 | 否 | external_sync | 统一提取重跑使用的同步场景语义，场景开关按当前配置判定 |

- **参数示例**：

```json
{"windowHours": 48, "batchSize": 50, "maxRetryPerTicket": 3, "activeMinutes": 30, "syncScene": "external_sync"}
```

- **注意**：补偿结果以新审计记录呈现（来源类型 light_ai_retry），失败审计保持历史不变；建议调度周期 1~2 小时，windowHours 设为调度周期 2 倍以上；持续超时的工单达上限后需在 AI 执行审计排查根因（多为 Provider 稳定性问题）。

### 配置任务资源清理

- **调用方法**：`module_task.scheduler_maintenance.cleanup_configuration_task_resources`
- **功能**：把超过保留期的配置任务资源、超过 TTL 的活动传输收敛为 EXPIRED。
- **参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| ---- | ---- | ---- | ---- | ---- |
| limit | 数字 | 否 | 200 | 单次每类最多清理记录数 |

- **参数示例**：

```json
{"limit": 200}
```

- **注意**：只收敛状态不物理删除文件。

### 配置任务运行恢复

- **调用方法**：`module_task.scheduler_maintenance.recover_configuration_task_runs`
- **功能**：把超过阈值无进展的 RUNNING 运行收敛为 FAILED（服务重启/Agent 断线孤儿状态），供用户重试。
- **参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| ---- | ---- | ---- | ---- | ---- |
| timeoutMinutes | 数字 | 否 | 60 | 无进展阈值（分钟） |

- **参数示例**：

```json
{"timeoutMinutes": 60}
```

### 相似度向量兜底重建

- **调用方法**：`module_task.scheduler_maintenance.rebuild_ticket_similarity_embeddings`
- **功能**：全量扫描有效工单，按内容哈希幂等重建过期/缺失的相似度向量；兜底收敛各链路漏刷的向量和相似度配置变更导致的全量过期。重建完成后会自动执行**孤儿向量清扫**：识别工单已不存在的残留向量（数据迁移整表替换、历史清理未联动等场景产生），先删 Qdrant 死点再删本地向量记录行，防止死点挤占相似检索前排窗口导致相似工单结果骤减。
- **参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| ---- | ---- | ---- | ---- | ---- |
| pageSize | 数字（1-500） | 否 | 200 | 每批处理数量 |
| forceRebuild | 布尔 | 否 | false | true 强制重建全部向量 |

- **参数示例**：

```json
{"pageSize": 200, "forceRebuild": false}
```

- **注意**：建议每日低峰执行；相似度配置调整后首次执行会产生较多 Embedding 调用。任务日志与结果中的 `orphanCleanup` 字段为孤儿清扫摘要（孤儿总数、已删 Qdrant 点数、已删本地行数），孤儿为 0 时零操作。

### 配置任务定时触发

- **调用方法**：`module_task.scheduler_configuration.trigger_configuration_task_run`
- **功能**：按参数触发指定配置任务运行一次；可单独建定时任务来驱动配置任务。
- **参数**：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| ---- | ---- | ---- | ---- | ---- |
| taskId | 数字 | 是 | 无 | 配置任务 ID |
| agentCode | 字符串 | 否 | 定时配置默认值 | 覆盖本次执行 Agent |
| versionNo | 数字 | 否 | 定时配置默认值 | 覆盖本次执行版本号 |

- **参数示例**：

```json
{"taskId": 123, "agentCode": "agent-xxx", "versionNo": 3}
```

- **注意**：taskId 缺失或非数字时任务失败；覆盖仅对本次运行生效。
- **执行模型（2026-10-23 修复）**：定时触发为**同步内联执行**——任务协程会一直等到本次运行结束（成功/失败/取消）才返回，任务锁 TTL 必须大于运行超时（默认 1800 秒），建议 ≥3600 秒。此前版本建完运行记录即返回，后台下发协程随 Celery 临时事件循环关闭被取消，导致运行记录永久卡在"执行中"。
- **Agent 下发通道**：定时任务进程（Celery worker）内没有 Agent 的 WebSocket 连接，下发命令会自动经本机 HTTP 网关由 web 进程代为转发（对用户透明）；若 web 进程也未连接该 Agent，运行会以"Agent 未连接"失败落库。

### 执行用例测试

- **调用方法**：`module_task.scheduler_qtr.job_run_test`
- **功能**：按 ID 集合执行接口/模块/套件/项目测试，生成报告并可选推送飞书。QTR 定时任务页专用的调用目标，参数由页面组件可视化填写。
- **参数**（与 CaseRunModel 字段一致，均为驼峰别名）：

| 参数 | 类型 | 必填 | 默认值 | 说明 |
| ---- | ---- | ---- | ---- | ---- |
| userName | 字符串 | 是 | 无 | 执行人用户名 |
| runner | 数字 | 是 | 无 | 执行人用户ID（旧文档写 userId 实际映射到此字段） |
| deptId | 数字 | 否 | 无 | 执行人部门ID |
| ids | 数组 | 是 | 无 | 执行的数据源 ID 列表 |
| runType | 数字 | 否 | 1 | 1=用例 2=模块 4=套件 8=项目 16=API 32=调试用例 |
| env | 数字 | 是 | 无 | 环境 ID |
| reportName | 字符串 | 否 | 定时执行 | 报告名称（自动追加时间后缀） |
| repeatNum | 数字 | 否 | 1 | 重复执行次数 |
| concurrent | 数字 | 否 | 1 | 并发数 |
| runBySort | 布尔 | 否 | false | 按顺序执行，true 时建议 concurrent=1 |
| push | 布尔 | 否 | false | 推送总开关 |
| feishuRobot | 对象 | 否 | 不推送 | url（机器人 token 最后一段）、secret、keywords、atUserId、push |
| forwardConfig | 对象 | 否 | 不转发 | forward、agentId、forwardRuleIds |

- **参数示例**：

```json
{"userName": "panda", "runner": 4, "ids": [1791140478180352], "runType": 1, "env": 20, "reportName": "定时执行", "push": false, "feishuRobot": {"url": "xxxxxxxx", "push": true}}
```

- **注意**：仅 feishuRobot.push=true 时才推送报告；`_task_id` 由系统自动注入，无需填写。

### 测试桩任务

以下任务仅用于验证调度链路，不产生业务数据，参数任意（示例 `{}`）：

- `module_task.scheduler_test.job`：调度链路最小测试，参数原样打印日志。
- `module_task.scheduler_qtr.job`：调度链路测试，延时 1 秒打印参数。
- `module_task.scheduler_qtr.job_sys_info`：调用一次系统统计采集。
- `module_task.scheduler_qtr.test_error` / `test_error2`：内部抛出并捕获异常，验证失败状态记录。
