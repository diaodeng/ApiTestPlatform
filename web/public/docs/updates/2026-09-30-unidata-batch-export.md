# 大数据查询新增大批量导出（>1 万行，CSV 分片打包 ZIP）

按 V2.1 方案（用户决策：行数上限 100 万、仅 CSV 且拆分多 CSV 打包 ZIP、全局并发 1、产物保留 24h、重启中断标失败、COUNT 前置）落地。

## 功能说明

- 入口：「导出 ▾」下拉（原「导出 Excel/CSV」两个按钮已收敛进下拉）→「大批量导出（>1 万行）…」/「导出任务…」。
- 发起：SQL 默认带入编辑器内容（可改，前后端同一套预校验）；目标行数 1 万 ~ **100 万**；可勾选「实际行数超上限时只导出前 N 行」（默认不勾——超上限任务直接失败并提示缩小范围）。
- 服务端流程：任务落库排队（全局并发 1）→ **COUNT 统计总行数**（决定批次数与真实进度分母）→ 按 **ROW_NUMBER 分批**（每批 1 万行；UAT 引擎不支持 OFFSET，已探针验证）→ 流式写 CSV 分片（10 万行/文件，独立表头+BOM）→ 打包 ZIP。
- 进度：「我的任务」实时显示状态/已导出行数/批次（本窗口打开期间 5 秒轮询，完成/失败弹通知）；完成后下载 `大数据导出_{任务号}_{时间}.zip`。
- 保护与清理：产物与记录保留 **24 小时**（创建/启动时惰性清理）；同一用户同时 1 个任务；取消在批次边界响应；服务重启把遗留任务标 FAILED。
- 探针结论（已验证）：COUNT 包装可用；引擎不支持 OFFSET/Hive 双参 LIMIT/`* EXCEPT`；`ROW_NUMBER()` 必须带 ORDER BY——分页优先 `_unidata_id` 单列排序（Unidata 同步表全局唯一列），否则全列排序（完全相同的重复行可互换，不影响完整性）；**大表无过滤条件时 COUNT/分批都可能超时**（64M 行全列排序实测 >180s），必须带 dt 等过滤条件。

## 接口

`POST /unidata/export-tasks`（创建）、`GET /unidata/export-tasks/mine`（我的任务）、`POST /unidata/export-tasks/{id}/cancel`、`GET /unidata/export-tasks/{id}/download`（ZIP）。新表 `unidata_export_task` 启动自动建表；服务启动钩子把遗留进行中任务标 FAILED。

涉及文件：`server/modules/unidata/`（`entity/do/unidata_do.py`、`dao/unidata_export_task_dao.py`、`service/unidata_batch_export_service.py`、`service/unidata_batch_export_runner.py`、`util/unidata_export_util.py` 分批 SQL 构建、`controller` 4 路由）、`server/server.py`（启动钩子）、`web/src/views/unidata/components/BatchExportDialog.vue`（新增）、`web/src/views/unidata/index.vue`（导出下拉）、`web/src/api/unidata/index.js`。

修复（同日）：首次实测任务失败——执行协程调 Unidata 时未传引擎，Unidata 落到默认 StarRocks（UAT 未配置）报 502。修复：任务记录页面选择的执行引擎（新列 `engine`，启动时对已建表环境自动补列），执行时用「任务引擎优先、缺省数据源默认引擎」；对话框显示当前执行引擎并随页面顶部选择。
