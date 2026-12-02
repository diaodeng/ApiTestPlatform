# 大数据查询大批量导出：自定义名称与变量 SQL

## 需求与边界

大批量导出弹窗需要让任务可识别、SQL 模板可复用：用户可自定义任务名称；SQL 编辑器提供 SQL 语法高亮与 Spark 格式化；`$\{变量名\}` 可在弹窗中填写并在创建前替换。导出仍由既有 `unidata/export-tasks` 后端任务链路执行，只把最终普通 SQL 发给服务端；不改变 COUNT、ROW_NUMBER 分页、CSV 分片、ZIP 打包、并发与保留期语义。

## 前端交互

- `web/src/views/unidata/components/BatchExportDialog.vue`：新增任务名称输入（默认本地时间戳，最多 64 字）；任务表显示名称；下载使用响应中的 `downloadFilename`。
- SQL 区复用 `SqlAceEditor.vue` 的 Ace SQL mode、高亮和格式化按钮，通过 `showSave=false` 隐藏「保存为常用 SQL」动作。批量导出限定为 Unidata 网关家族，格式化固定 Spark 方言。
- 变量识别与替换复用 `web/src/utils/unidataSqlVariables.js` 的 `extractSqlVariables`、`validateSqlTemplate`、`applySqlVariables`。弹窗打开时保留模板 SQL，并接收查询页本地记忆的变量值；变量值变化通过 `variables-change` 回写查询页，因此沿用 `unidata.queryVariables` localStorage。重复出现的变量只生成一个输入框。
- 创建前顺序校验：SQL 非空 → 模板无空占位符 → 所有变量已填 → 变量替换 → `validateReadonlySql` 只读预校验 → 调用 API。后端收到最终 SQL，既有 `ensure_sql_checks` 继续做单条只读与 Spark 方言语法校验。变量值不转义、不自动补引号，字符串变量的 SQL 引号由用户填写。

## 后端契约与持久化

- `UnidataBatchExportCreateModel.task_name` 映射为 `taskName`，可省略（兼容旧客户端），最大 64 字；服务层去除首尾空格，空值回退为 `大数据导出`。
- `UnidataExportTask.task_name` 是 `unidata_export_task` 的 `VARCHAR(64) NOT NULL DEFAULT ''` 字段。
- `server/config/get_db.py` 的 `_ensure_unidata_export_task_name_column` 在 `init_create_table` 的 `create_all` 后为 MySQL/SQLite 存量表幂等补列；旧任务列表名称为空时由服务层展示「大数据导出」。不要求管理员手工执行 SQL。
- 任务列表契约增加 `taskName`、`downloadFilename`。`build_batch_export_download_filename` 是无副作用纯函数：把路径分隔符、控制字符、Windows 禁用字符替换为下划线，基于创建时间构造 ZIP 文件名；任务列表与下载端点共用，确保名称一致。

## 测试

- `server/tests/test_unidata_batch_export_service.py`：创建时自定义名称去空格、空名回退、任务列表名称/下载名、下载名危险字符清理，以及既有创建/权限/类型/SQL校验路径。
- `server/tests/test_unidata_export_task_name_migration.py`：SQLite 存量任务表补列、已有行默认空串、重复执行幂等。
- 前端生产构建验证 `web/package.json` 的 `build:prod`。

## 入口调整（2026-11-18）

- 「大批量导出 / 导出任务」从结果区 `QueryResultTable` 导出下拉移出（结果区只留已加载结果 Excel/CSV），改为编辑器操作行常驻「大批量导出 ▾」下拉（`index.vue` `onBatchExportCommand`）：发起任务要求网关家族数据源+当前标签有 SQL；「我的导出任务」不校验数据源类型（任务按人展示、下载与当前数据源无关）。此前入口挂在结果区导致未执行查询时完全无法访问任务能力，属设计遗漏修正。

## 「我的任务」查看与复制（2026-11-18 追加）

- **查看**：`openDetail(row)` 打开任务详情弹窗（组件内第二个 `el-dialog`，`append-to-body`）——el-descriptions 展示任务名/状态/进度/创建结束时间/下载文件名/失败原因，`<pre>` 展示完整 SQL（列表列宽有限只能省略号）。`detailProgressText` 与列表进度列同口径（COUNTING/RUNNING x/y 行·第 n/N 批/COMPLETED x 行 n 批）。`copyDetailSql` 用 `navigator.clipboard` 复制全文。
- **复制任务**（初版按钮名「复制」，2026-11-18 改名以区分剪贴板复制）：`copyToCreate(row)` 切回「发起导出」页签并填入 `row.sql`（变量替换后的最终 SQL）与 `row.targetRows`，任务名重新生成时间戳默认名（`createDefaultTaskName`）；详情弹窗底部「复制到发起导出」同入口。用途是按原任务微调后重跑。
- **复制 SQL**（2026-11-18 追加）：`copyRowSql(row)` 把任务最终 SQL 复制到剪贴板（`navigator.clipboard`，与查询历史弹窗「复制」同口径）。操作列最终为：下载/取消/查看/复制 SQL/复制任务/回填 SQL（宽 310）。
- **下载名**：优先 `row.downloadFilename`（后端 `build_batch_export_download_filename` 下发，`任务名_任务号_创建时间.zip`）；接口未返回该字段时前端兜底也用任务名拼接。旧任务（升级前创建）`task_name` 为空回退「大数据导出」前缀属预期，文档 FAQ 已写明生效条件（前后端同时升级 + 强刷）。
- **轮询一致性**：`refreshTasks` 整体替换 `tasks` 数组后，若详情弹窗开着则按 `taskId` 重新定位最新行对象赋回 `detailTask`，避免详情停留在打开瞬间的旧快照。
- 纯前端改动，后端接口与 `UnidataExportTaskModel` 契约零变化（详情所需字段本就返回）。

## 执行节点产物留档（2026-12-02 二期）

- **需求口径**：批量导出产物除服务端 `{server}/data/unidata_export` 留存外，在实际承接数据执行的 client_new 节点也留一份最终 ZIP，保留时长与产物清理 TTL 同源（`unidata.batchExport.fileRetainHours`）。
- **实现方式（agent 零改动）**：任务 COMPLETED 后由 runner 经 `_persist_to_agent` 触发 `unidata_batch_export_persist_service.UnidataBatchExportPersistService.persist_completed_task_async`，复用 Agent 侧现成受控资源库协议（requestType=7 三段式 `file_publish_begin`/`file_chunk`/`file_publish_commit`），512KB 分片（Base64+分片 sha256）经 `AgentFileTransferService` 下发；manifest 的 `expires` 由服务端按 TTL 计算，agent 端 `cleanup_expired` 到期自动删除。resource_id 固定 `unidata-export-task-<task_id>`（同任务重复上传按「已存在且 sha256 一致」幂等）。
- **灰度与失败语义**：留档 best-effort——老客户端（无 requestType=7 分支）返回「请求类型错误」前缀 → 状态 SKIPPED；agent 离线/分片/commit 失败 → FAILED；网关直连类型不触发。任何留档结果不改任务 COMPLETED 终态、不发失败通知。
- **状态落表**：`unidata_export_task.agent_persist` JSON 列（`{status, agentCode, resourceId, resourceSize, sha256, fileName, expiresAt, summary/error, updateTime}`），`config/get_db.py` 新增 `_ensure_unidata_export_task_agent_persist_column` 启动幂等补列；任务列表契约透出 `agentPersist`。
- 测试：`server/tests/test_unidata_batch_export_persist_service.py`（6 例：非代理跳过/DONE/SKIPPED/分片失败/commit 失败/分片大小对齐）。

## 注意事项

- 此能力只对批量导出当前支持的 Unidata 网关/执行节点数据源开放；直连 MySQL/Oracle/Doris 仍不能创建服务端分批导出任务。
- SQL 变量按文本原样替换；不要把不可信内容拼进查询，字符串常量请手工包含引号。
- 修改服务端实体后必须保留启动迁移，以兼容已有任务表；`create_all` 不会给已有表自动增加字段。

用户说明：`web/public/docs/unidata_query.md`。更新记录：`web/public/docs/updates/2026-11-17-unidata-batch-export-name-and-variables.md`。
