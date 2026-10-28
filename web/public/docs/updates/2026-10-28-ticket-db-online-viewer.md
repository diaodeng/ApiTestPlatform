# 工单 DB 在线查看（SQLite）上线

- 日期：2026-10-28
- 类型：新增功能
- 影响端：服务端（新增接口与子服务）、Web 前端（新增弹窗与入口）
- 用户说明：[工单日志查看器使用说明](../ticket_log_viewer.md) 第六章

## 背景

工单日志拉取早已支持「数据类型 = DB」（`commandDataType=2`），外部平台会返回包含 SQLite 数据库文件的压缩包，但此前只有两条通路：

1. 下载归档压缩包到本地，用 SQLiteStudio 等工具打开——需要装工具、来回传文件；
2. 在线查看日志——但 DB 包里没有 `*.log`，查看器列表为空。

服务端 `_extract_archive_content` 对 DB 记录直接返回"当前版本不解析数据库文件文本内容"，因此 DB 记录拉得下来却"打不开"。本次补齐在线浏览层：**直接在浏览器里展开表结构、双击看数据、执行只读 SQL、导出结果**，体验对齐 SQLiteStudio 的核心操作，无需下载文件或本地装工具。

## 实现内容

### 后端

新增 `server/modules/ticket/service/db_browse/` 子服务包（按职责拆文件，避免主服务膨胀）：

| 文件 | 职责 |
|------|------|
| `ticket_db_file_service.py` | 在日志解压目录中列出 SQLite 文件、校验记录归属、把相对路径解析为安全绝对路径 |
| `ticket_db_catalog_service.py` | 读取 `sqlite_master` + `PRAGMA table_info`，返回表/视图/字段/行数目录 |
| `ticket_db_query_service.py` | 表数据分页（服务端排序）与只读 SQL 执行 |
| `ticket_db_export_service.py` | 把表数据或 SQL 结果导出为 xlsx/csv |

配套纯工具：

- `modules/ticket/util/ticket_db_path_util.py`：后缀白名单、SQLite 文件头校验、`..`/绝对路径/符号链接防护、标识符转义；
- `modules/ticket/util/ticket_db_sqlite_util.py`：只读连接（`mode=ro` + `query_only` + authorizer 白名单 + 进度回调超时）、WAL 副本兜底、异常中文化与单元格归一化；
- `modules/ticket/util/ticket_db_sql_util.py`：单条只读 SQL 文本预校验与 PRAGMA 白名单。

新增控制器 `modules/ticket/controller/ticket_db_controller.py`，权限复用 `ticket:logpull:query`：

| 方法 | 路径 | 说明 |
|------|------|------|
| GET | `/ticket/db/files` | 列出解压目录中的 SQLite 文件（含大小、对象数量） |
| GET | `/ticket/db/catalog` | 表/视图/字段/行数目录 |
| GET | `/ticket/db/rows` | 表数据分页（`page`/`pageSize`/`orderBy`/`order`） |
| POST | `/ticket/db/query` | 单条只读 SQL 执行（`maxRows`/`timeoutSeconds`） |
| POST | `/ticket/db/cell` | 按行标识（rowid）读取单元格完整内容（默认上限 20 万字符） |
| POST | `/ticket/db/export` | 按表或按 SQL 导出 xlsx/csv |

所有阻塞操作经 `run_in_threadpool` 执行，异步接口不阻塞事件循环。

### 前端

- 新增 `web/src/components/ticket/DbViewerDialog.vue`：全屏弹窗，左侧「表 → 字段」树（过滤、展开/折叠全部、行数、PK 标记），右侧「数据浏览 / SQL 查询」两个页签；打开时复用 `useLogPrepareProgress` + `POST /ticket/logs/prepare` 完成下载解压并显示进度。
- 新增 `web/src/components/ticket/DbResultGrid.vue`：动态列结果表（列名+类型双行表头、双击单元格弹出详情、整表复制 TSV、导出下拉）；单元格不再使用 `show-overflow-tooltip`（大 JSON 悬浮框会遮挡大片数据），改为双击弹窗查看完整内容，JSON 自动格式化，超 4096 字符的列表值按 rowid 自动补全。
- 新增 `web/src/api/ticket/ticketDb.js`。
- 入口：`logPullRecord/index.vue` 与 `TicketDetailLogPullTab.vue` 操作列，DB 类型记录显示 **DB** 按钮（日志记录仍显示"查看"）。

### 安全与资源边界

- 只读四层防护：`mode=ro` 连接、`PRAGMA query_only=1`、SQLite authorizer 只放行 SELECT/READ/FUNCTION/RECURSIVE 与白名单 PRAGMA、SQL 文本首关键字预校验；
- 路径防护：只允许解压目录内的文件，拒绝绝对路径、`..`、符号链接、非 `.db/.sqlite/.sqlite3` 后缀与非 SQLite 文件头；
- 记录归属校验：带 `recordId` 时校验记录属于当前工单，防止跨工单读数据；
- 资源上限：单文件 2GB、单库 500 个对象、单表行数统计 3 秒超时降级为"未知"、SQL 默认 500 行/15 秒（可调 1~5000 行 / 1~60 秒）、导出 5000 行、单单元格文本 4096 字符截断。

## 使用方式

1. 在工单详情「日志拉取」Tab 或「日志拉取记录」页，找到数据类型为 DB 且状态为成功的记录；
2. 点击操作列 **DB**，等待准备完成；
3. 顶部下拉选择数据库文件（压缩包内有多个时），左侧表树默认折叠只列表名，点箭头展开字段；双击表名看数据，右侧写只读 SQL；
4. 数据页与 SQL 页均可导出 xlsx/csv。

## 验证

- 新增 `server/tests/test_ticket_db_browse.py`：11 个用例覆盖文件识别、伪 `.db` 过滤、目录与行数、分页排序、排序字段注入拒绝、只读 SELECT、写语句与 CTE 写语句拒绝、危险 PRAGMA 拒绝、xlsx/csv 导出、路径穿越与非数据库后缀拒绝、跨工单记录拒绝；`pytest` 11 passed，与既有 `test_ticket_log_service.py` 合跑 22 passed。
- `ruff check` 对新增/改动 Python 文件全部通过。
- `npm run build:prod`（输出到临时目录后清理）构建通过，`DbViewerDialog` 已进入 `logPull.shared` 分包。

## 同日修正

- **表树默认折叠**：打开弹窗时左列表树只展示表/视图名称与行数，字段按需点箭头展开（「展开」按钮仍可一键全展开），关闭重开保持折叠，避免几百张表时左栏一次铺满。
- **宽表横向滚动收敛到表格内部**：此前列很多的表（如 `sale` 30+ 列）会把弹窗内容撑宽，横向滚动条落到浏览器窗口底部、整页左右滚动；现补全 `min-width: 0` 约束链（弹窗内容 → 网格列 → 主区域 → 页签 → 表格容器）并覆盖全屏弹窗 `.el-dialog__body` 的 `overflow`，横向滚动只出现在表格底部，左侧序号列固定、表头保持可读。
- **单元格改为双击弹窗查看**：去掉 `show-overflow-tooltip`（大内容悬浮框会盖住十几行数据），单元格保持单行省略；双击打开详情弹窗，JSON 自动缩进格式化、可切回原始文本、可复制、可切自动换行/不换行。列表值超过 4096 字符被截断时，弹窗按 `rowid` 调 `POST /ticket/db/cell` 自动补全完整值（上限 20 万字符）；视图/`WITHOUT ROWID` 表与 SQL 结果无法定位来源行，会提示原因而不是静默展示截断值。

## 已知限制

- 仅支持标准 SQLite 单文件；SQLCipher 等加密库、损坏文件无法打开（会提示文件头不匹配）；
- 不支持写入/修改数据（只读产品决策，避免改坏现场数据）；
- `.sql` 文本 dump 不属于本功能，应按日志/文本查看；
- 移动端（uni-app）与桌面客户端本期未接入。