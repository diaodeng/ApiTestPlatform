# 大数据查询常用 SQL 片段（个人收藏库）

## 需求

大数据查询页支持保存常用 SQL：点击后出列表、可自定义名称和备注、默认只看自己保存的、可切换查看所有用户的。

## 设计决策

- **存储**：新表 `unidata_sql_snippet`（`Base.metadata.create_all` 启动自动建表）：`snippet_id`（BigIntPK，sqlite variant 沿用 credential 模块模式）、`snippet_name`(64)、`sql_text`(Text)、`remark`(500)、`create_by`(64，存 `sys_user.user_name`)、`create_time`/`update_time`、`del_flag`（软删）。片段不绑定数据源/引擎，跨环境通用。
- **归属与可见性**：`create_by` 是唯一归属依据。列表 `scope=mine`（默认）按 `create_by` 过滤；`scope=all` 返回全员片段并在 VO 打 `owner` 标记，前端据此只对自己的行显示编辑/删除。**归属校验在后端强制**：update/remove 先查行再比对 `create_by`，越权返回明确 ValueError（转业务提示），不是仅靠前端隐藏按钮。
- **契约**（延续模块约定，非法枚举在服务层归一而非 Pydantic Literal，避免依赖解析阶段 500）：
  - `GET /unidata/sql-snippets?scope=mine|all`（scope 非法值按 mine 处理）
  - `POST /unidata/sql-snippets`（`UnidataSqlSnippetSaveModel`：snippetName≤64 / sql≤20000 / remark≤256）
  - `PUT /unidata/sql-snippets/{snippet_id}` / `DELETE`（仅创建人）
  - `snippet_id` 按 BIGINT 主键规范序列化为字符串（VO `snippet_id: str`，前端不 `Number()`）
- **分层**：`dao/unidata_snippet_dao.py`（异步 ORM 查询/持久化，软删 + flush 不 commit）→ `service/unidata_snippet_service.py`（归属校验、scope 归一、时间格式化、日志、commit）→ `controller`（4 路由，current_user 解出 `user_name` 作 owner 传参）。unidata 域已全异步，服务直接 `async`。
- **前端**：独立组件 `SqlSnippetDialog.vue`（列表弹窗 + 内层新增/编辑表单弹窗，append-to-body），页面仅挂载并传 `@apply` 回写编辑器；`openCreate(prefillSql)` 供「保存常用」按钮把当前编辑器 SQL 预填进表单。「使用」只回填不执行。
- **表单编辑器与变量模板（2026-11-18）**：内层表单的 SQL 输入复用 `SqlAceEditor.vue`（语法高亮、20000 截断、标题栏格式化、Ctrl+Enter=保存；`showSave=false` 隐藏保存常用按钮），格式化方言由 `index.vue` 以 `formatLanguage` prop 传入（跟随当前数据源类型）。片段 SQL 支持 `${变量名}` 占位符且**原样入库**（`sql_text` 存模板，不做替换）：表单用 `extractSqlVariables` 展示识别到的变量提示，保存前用 `validateSqlTemplate` 拦空占位符 `${}`；「使用」写回主编辑器后由主编辑器既有变量面板填值执行。保存不强制只读/语法校验——执行时才按 SQL 约束兜底，与片段"跨环境模板"定位一致。后端与接口零改动。
- **权限**：沿用模块现状（路由级登录鉴权，页面本身在菜单权限 `unidata:query:list` 之后），未新增按钮级权限定义，编辑/删除由后端归属校验兜底。

## 测试

`server/tests/test_unidata_snippet_service.py` 12 用例：mine 过滤、all 全量 + owner 标记、scope 非法归一、空 owner 拒绝、create 归属/提交、update/remove 越权与缺失拒绝、owner 正常路径。
