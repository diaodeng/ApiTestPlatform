# 大数据查询批量导出支持自定义名称与 SQL 变量

- 大数据查询页的「大批量导出」窗口新增**任务名称**：默认生成带时间戳的名称，用户可自定义（最多 64 个字符）；名称会显示在「我的任务」列表，并作为下载 ZIP 文件名前缀。文件名中的路径分隔符、控制字符及系统禁用字符会安全替换。
- SQL 输入升级为 SQL 编辑器，支持关键字语法高亮、Spark SQL 格式化；SQL 长度仍限制为 20000 字符，单条只读校验与后端 Spark 语法校验保持不变。
- 弹窗支持与查询编辑器相同的 `${变量名}` 模板：自动生成变量输入框、同名变量共用一项；打开时带入查询页已记忆的变量值，弹窗内修改会继续保存在本机。创建任务前会拦截空模板、未填写变量和非只读语句，再把变量替换成最终 SQL 提交；后端仍收到普通 SQL，不新增 SQL 模板执行接口。
- 变量值按原文替换，不自动补引号或做转义。字符串变量需自行按 SQL 语法包含引号（例如 `'abc'`）；请勿把不可信输入直接拼进 SQL。
- 存量兼容：`unidata_export_task` 新增 `task_name` 字段；MySQL / SQLite 服务启动时自动补列，旧任务显示为「大数据导出」，无需手工执行 SQL。任务列表接口新增 `taskName` 与 `downloadFilename` 字段。
- 部署：服务端重启后自动完成数据库列迁移；前端需重新构建并部署 Web 静态资源。

涉及文件：`server/modules/unidata/entity/do/unidata_do.py`、`server/modules/unidata/entity/vo/unidata_vo.py`、`server/modules/unidata/service/unidata_batch_export_service.py`、`server/modules/unidata/util/unidata_export_util.py`、`server/config/get_db.py`、`web/src/views/unidata/components/BatchExportDialog.vue`、`web/src/views/unidata/components/SqlAceEditor.vue`、`web/src/views/unidata/index.vue`、`web/public/docs/unidata_query.md`。相关验证：`server/tests/test_unidata_batch_export_service.py`、`server/tests/test_unidata_export_task_name_migration.py`。

用户说明：[大数据查询](../unidata_query.md)。
