# 工单 DB 在线查看（SQLite）功能设计

> 2026-10-28 实施。目标：DB 类型日志拉取记录（`commandDataType=2`）里的 SQLite 数据库文件，
> 无需下载归档、无需本地装 SQLiteStudio，直接在 Web 端展开全部表与字段、双击表看数据、
> 执行只读 SQL、导出 xlsx/csv。

## 背景与决策

### 现状缺口

- 日志拉取早已支持「数据类型 = DB」：外部平台把门店/POS 的 SQLite 文件打成 zip 返回，
  下载落盘（`data/logs/ticket_<id>/record_<rid>/source/`）、解压（`.../extract/`）链路完整。
- 但 `TicketLogPullService._extract_archive_content` 对 DB 记录直接返回
  `"DB 拉取完成，当前版本不解析数据库文件文本内容。"`；`LogService.files` 只收
  `.log/.txt/.out` 文本文件。结果：**DB 归档"拉得下来但打不开"**，只能下压缩包到本地处理。

### 决策

1. **服务端只读打开**，不引入 sqlite CLI / 独立数据库服务：Python 标准库 `sqlite3` 足够，
   零新依赖、零额外进程。
2. **复用日志准备链路**：前端先调既有 `POST /ticket/logs/prepare`（含 Redis 下载进度）
   把归档解压到查看目录，DB 文件就从同一目录读，不新建下载/解压实现。
3. **只读产品语义**：排查场景只需要"看"，不允许改数据（避免改坏现场数据，也避免并发写归档）。
4. **目录结构单一事实源**：给 `LogService` 增加公开 `extract_dir(ticket_id, record_id)`，
   DB 子服务调用它，禁止各自拼 `BASE_DIR / ticket_x / record_y / extract`。

## 架构与代码位置

### 后端

```
server/modules/ticket/
├── controller/ticket_db_controller.py          # 路由 / 权限 / Pydantic 校验 / 线程池包装
├── entity/vo/ticket_db_vo.py                   # 文件、列、表、目录、分页、SQL、导出模型
├── service/db_browse/
│   ├── ticket_db_file_service.py               # 文件发现 + 记录归属 + 路径解析
│   ├── ticket_db_catalog_service.py            # 表/视图/字段/行数目录
│   ├── ticket_db_query_service.py              # 表数据分页 + 只读 SQL
│   └── ticket_db_export_service.py             # xlsx / csv 导出
└── util/
    ├── ticket_db_path_util.py                  # 路径归一化、后缀与文件头校验、标识符转义
    ├── ticket_db_sqlite_util.py                # 只读会话、authorizer、超时、值归一化
    └── ticket_db_sql_util.py                   # SQL 文本预校验与 PRAGMA 白名单
```

接口（前缀 `/ticket`，权限复用 `ticket:logpull:query`）：

| 方法 | 路径 | 参数 | 返回 |
|------|------|------|------|
| GET | `/db/files` | `ticketId`、`recordId` | `[{file,size,modifiedAt,tableCount}]` |
| GET | `/db/catalog` | `ticketId`、`recordId`、`file` | `{file,size,modifiedAt,tables:[{name,type,rowCount,columns:[...]}],elapsedMs}` |
| GET | `/db/rows` | `ticketId`、`recordId`、`file`、`table`、`page`、`pageSize`、`orderBy`、`order` | `{table,columns,rows,total,page,pageSize,hasNext,elapsedMs}` |
| POST | `/db/query` | `{ticketId,recordId,file,sql,maxRows,timeoutSeconds}` | `{columns,columnTypes,rows,rowCount,truncated,elapsedMs,sqlType}` |
| POST | `/db/cell` | `{ticketId,recordId,file,table,column,rowId,maxChars}` | `{column,value,length,truncated}` |
| POST | `/db/export` | `{ticketId,recordId,file,table\|sql,orderBy,order,fileFormat}` | xlsx/csv 文件流 |

说明：`/db/files`、`/db/catalog` 用 `Query(alias=...)` 接收 camelCase；
`/db/rows` 走 `@as_query` 模型（字段别名即 camelCase）；POST 体统一 camelCase。

### 前端

- `web/src/components/ticket/DbViewerDialog.vue`：全屏弹窗。左侧 `el-tree` 展示
  「表/视图 → 字段」（表名 + 行数、视图标记、字段类型与 PK、过滤框、展开/折叠全部）；
  右侧两个页签：数据浏览（分页 + 表头点击服务端排序 + 双击单元格复制）与 SQL 查询
  （textarea + `Ctrl+Enter` + 生成模板 + 结果区）。
- `web/src/components/ticket/DbResultGrid.vue`：动态列结果表（列名/类型双行表头、
  复制 TSV、导出下拉、行数/耗时/截断摘要）。
- `web/src/api/ticket/ticketDb.js`：5 个接口封装，导出用 `responseType: 'blob'`。
- 入口：`views/ticket/logPullRecord/index.vue`、`components/detail-tabs/TicketDetailLogPullTab.vue`
  操作列按 `commandDataType === 2` 显示 **DB** 按钮；日志记录仍显示"查看"。

## 关键设计点

### 只读四层防护

| 层 | 实现 | 拦截目标 |
|----|------|----------|
| 连接 | `sqlite3.connect(f"{uri}?mode=ro", uri=True)` | 任何写事务 |
| 会话 | `PRAGMA query_only = 1`（必须在装 authorizer 之前设置） | 绕过白名单的写语句 |
| 语句 | `set_authorizer` 仅放行 `SELECT/READ/FUNCTION/RECURSIVE` + 白名单 PRAGMA | ATTACH / DDL / 写 PRAGMA |
| 文本 | 首关键字白名单 + PRAGMA 名称白名单 | 给用户可读的错误提示（快速失败） |

> 为什么四层都要：文本校验只是为了"错误提示友好"，真正兜底是 authorizer；
> `query_only` 保证 even if authorizer 漏配也不会写；`mode=ro` 保证连临时库都不会建。

### 超时与资源上限

- `set_progress_handler(callback, 2000)` + `ReadonlySqliteSession.arm(seconds)` 设截止时间，
  超时回调返回非 0 中断语句，异常统一翻译为"查询超时（超过 N 秒已自动中断）"。
- **每个语句前必须重新 arm**：目录构建是多条短查询，共用一次性截止时间会把后半个库误杀。
- 上限：单文件 2GB、单库 500 个对象、COUNT 3 秒超时（降级 `rowCount=None` 显示"行数未知"）、
  分页 1~200 行/页、SQL 500 行/15 秒（可调到 5000 行 / 60 秒）、导出 5000 行、
  单元格文本 4096 字符截断。

### WAL 兜底

`mode=ro` 打开 WAL 模式数据库时，若目录里没有可写 `-shm`，可能在 connect 阶段成功、
读取 schema 阶段报 `unable to open database file`。因此：

1. 打开后立即 `SELECT name FROM sqlite_master LIMIT 1` 试探真实可读；
2. 失败则把 `.db + -wal + -shm + -journal` 复制到 `tempfile.mkdtemp()`，按 `mode=rw`
   打开但设置 `query_only`，请求结束（`session.close()`）时删除临时目录；
3. 代价：WAL 库首次打开会多一次整文件复制，日志里可看到"路径解析成功 + size"。

### 路径与文件头校验

- 只允许解压目录内的相对路径：拒绝绝对路径、`..`、`resolve()` 后不在根内、符号链接；
- 只允许 `.db/.sqlite/.sqlite3/.db3/.s3db/.sl3` 后缀，且文件头必须是 `SQLite format 3\0`；
- 文件列表阶段用同样的校验过滤"伪装 `.db` 的文本"，避免用户点到打不开的条目（会记 warning 日志）。

### 记录归属校验

带 `recordId` 时用 `TicketLogPullDao.get_record_meta_by_id` 取记录，`record.ticket_id > 0`
且与请求 `ticketId` 不一致直接拒绝"日志拉取记录不属于当前工单"，防止跨工单读取他人 DB。

### 值归一化

SQLite 可能返回 `bytes`（BLOB），不能直接 JSON 序列化：先按 UTF-8 解码，失败转 `0x<hex>`；
超过 4096 字符的文本截断并标注原长度。列类型不来自 `cursor.description`（sqlite3 不给类型），
按首行非空值推断 `INTEGER/REAL/TEXT`，仅用于表头展示。

## 前端交互决策

- **表树默认折叠**：只列「表/视图 + 行数」，字段按需点箭头展开（`expandAll=false` + `treeKey` 递增重渲染实现一键展开/折叠），几百张表时不会一次性铺满左栏；过滤框仍会同时匹配表名与字段名。
- **双击表才加载数据**：表树一次拿到全量目录（含字段），单击只高亮；避免用户翻树时误触发大表查询。
- **宽表横向滚动收敛在表格内部**：弹窗内容 → 网格 `1fr` 列 → 主区域 → 页签内容 → 表格容器全链路补 `min-width: 0`（否则 `1fr` 列按内容撑开），并覆盖全屏弹窗 `.ticket-db-viewer-dialog .el-dialog__body { overflow: hidden }`；横向滚动条只出现在 `el-table` 底部、序号列 `fixed="left"`，不再出现整页/弹窗级横向滚动。
- **单元格不挂悬浮 tooltip**：`show-overflow-tooltip` 在大 JSON 场景会铺满十几行遮挡数据，改为单元格单行省略 + 双击弹窗；弹窗内 JSON 自动缩进、可切原始文本、可复制、可切自动换行。
- **超长值按 rowid 补全**：列表接口按 4096 字符截断控制响应体积，`rows` 接口同时下发 `rowIdKey`（表有 rowid 时为 `__rowid__`），双击截断单元格时调 `POST /db/cell` 取全文（上限 20 万字符）；视图/`WITHOUT ROWID` 表与 SQL 结果没有来源行，弹窗提示原因而不是静默给截断值。
- **服务端排序**：表头 `sortable="custom"` → `orderBy/order` 传后端，避免"只排当前页"的假排序。
- **总数未知也能翻页**：COUNT 超时返回 `total=None`，前端按"当前页 + hasNext"估算分页总数。
- **准备进度复用**：`useLogPrepareProgress().prepareWithDownloadProgress` + 400ms 轮询
  `getDownloadProgress`，与日志查看器完全一致（同一 Redis 进度键，重复打开不重复下载）。
- **导出的错误解析**：blob 请求下业务错误也是 blob，按 `blob.type.includes('json')` 解析 `msg`。

## 验证

- `server/tests/test_ticket_db_browse.py`（11 用例）：文件识别与表数量、伪 `.db` 过滤、
  目录/字段/行数、分页+倒序、非法排序字段拒绝、只读 SELECT、`DELETE` 与 `WITH ... DELETE`
  拒绝、`PRAGMA writable_schema` 拒绝、xlsx/csv 导出、路径穿越与非 DB 后缀拒绝、
  跨工单记录拒绝。
- `ruff check` 新增/改动 Python 文件通过；`pytest tests/test_ticket_db_browse.py tests/test_ticket_log_service.py`
  22 passed / 2 skipped。
- `npm run build:prod`（临时 outDir）通过，`DbViewerDialog` 进入 `logPull.shared` 分包。

## 已知限制与后续

- 仅标准 SQLite 单文件；SQLCipher 等加密库打不开（会提示文件头不匹配），需要密码与
  第三方驱动才能支持，暂不排期；
- `.sql` 文本 dump 不是数据库文件，应按日志文本查看；
- 表数据页暂不做关键字过滤（SQL 页可覆盖），后续可在 `/db/rows` 增加 `keyword` 参数；
- 视图与 `WITHOUT ROWID` 表没有 rowid，单元格完整内容无法按行补全（列表值上限 4096 字符），SQL 结果同理；
- 移动端（uni-app）与桌面客户端未接入；若接入，建议只保留"表列表 + 分页 + 单表查看"，
  不做 SQL 编辑；
- 只读语义下不提供"改数据/保存"，如后续要做必须在副本上操作并显式标注"副本"。