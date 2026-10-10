# 大数据查询新增常用 SQL 保存功能

- 大数据查询页新增「常用 SQL」个人片段库：把常用的只读查询语句保存起来（自定义**名称**、**备注**），下次从列表一键「使用」写回 SQL 编辑器（不自动执行）。
- 入口：
  - 「常用 SQL」按钮：打开列表弹窗，可新增/编辑/删除；
  - 「保存常用」按钮：把当前编辑器里的 SQL 直接带入新增表单。
- 可见性：默认**只显示自己保存的**；列表内可切换「全部用户」查看所有人的片段（显示创建人与保存时间），但**编辑/删除只对自己的片段开放**。
- 字段与上限：名称 ≤64 字、备注 ≤256 字、SQL ≤20000 字符（与查询编辑器同一上限）。
- 存储：新增表 `unidata_sql_snippet`（后端启动时自动建表），按创建人账号归属，删除为软删除；列表接口 `GET /unidata/sql-snippets?scope=mine|all`，新增/编辑/删除为 `POST/PUT/DELETE /unidata/sql-snippets[/{id}]`，归属校验在后端强制（越权操作返回明确错误）。

涉及文件：`server/modules/unidata/`（`entity/do/unidata_do.py`、`dao/unidata_snippet_dao.py`、`service/unidata_snippet_service.py`、`entity/vo/unidata_vo.py`、`controller/unidata_controller.py`）、`web/src/api/unidata/index.js`、`web/src/views/unidata/components/SqlSnippetDialog.vue`（新增）、`web/src/views/unidata/index.vue`。
