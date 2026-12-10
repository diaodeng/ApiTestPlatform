# 2026-12-08 大数据导数（循环导数 × SFTP 投递）与数据存储配置

## 新增功能

- **大数据导数作业**（菜单「大数据 → 大数据导数」，权限 `unidata:job:*`）：SQL 模板（一类数据一条）× 迭代变量（按值遍历/数值范围/日期范围）笛卡尔积展开为执行实例，后台串行执行；每实例分批取数产出一个 CSV（表头 + BOM），单实例失败不中断作业，支持作业级取消与「重试失败实例」（SFTP 同名幂等覆盖）。空结果也产出文件。单作业实例上限 1000、单实例行数上限 100 万、模板上限 20。
- **数据存储配置**（新模块 `server/modules/storage`，菜单「大数据 → 数据存储配置」，权限 `storage:config:*`）：通用数据存放渠道配置（存储类型 sftp，可扩展），host/port/账号/基础目录明文 + 密码 ApiKeyUtil 加密落库，支持测试连接、启停与软删；业务侧按 config_id 引用（首个消费方为大数据导数）。
- 产物渠道：local（作业末打包 ZIP，页面下载，保留 24h）/ sftp（逐文件上传 `.part` + rename 原子覆盖，服务端不留存）。
- 后端重启遗留进行中作业标记失败（可重试续跑），沿用批量导出的启动钩子模式。

## 结构性变更

- `.gitignore` 全局未锚定的 `storage/` 规则改为锚定运行时位置（`/storage/`、`/server/storage/`、`/client/storage/`、`/client_new/storage/`）：原规则会把任何层级的 `storage` 目录（包括新 storage 源码模块、前端 `web/src/{api,views}/storage`）整体排除出库，与 `/env/` 锚定修复同类问题。
- `modules/configuration_task/util/sftp_provider.py` **整体下沉**为 `modules/storage/util/sftp_provider.py`（平台通用 SFTP 读写 Provider），新增公开 `test_connection()`；configuration_task 的资源上传/下载与相关测试同步改引用，旧入口已删除、无 shim。
- `unidata_batch_export_runner.py` 内 `_GatewayQueryExecutor`/`_AgentQueryExecutor` 提取为共享模块 `unidata_query_executor.py`（`GatewayQueryExecutor`/`AgentQueryExecutor`），批量导出与导数作业共用两条取数链路。

## 数据表

- 新增 `data_storage_config`、`unidata_batch_job`、`unidata_batch_job_item`（create_all 自动建表）。

## 代码清单（关键文件）

- 后端：`server/modules/storage/**`、`server/modules/unidata/{util/unidata_variable_util.py, entity/do/unidata_job_do.py, entity/vo/unidata_job_vo.py, dao/unidata_batch_job_dao.py, service/unidata_batch_job_service.py, service/unidata_batch_job_runner.py, service/unidata_query_executor.py, controller/unidata_job_controller.py, perms.py}`、`server/server.py`
- 前端：`web/src/views/unidata/batchjob.vue`、`web/src/views/storage/index.vue`、`web/src/api/unidata/job.js`、`web/src/api/storage/index.js`
- 测试：`server/tests/test_unidata_variable_util.py`、`test_unidata_batch_job_service.py`、`test_unidata_batch_job_runner.py`、`test_data_storage_service.py`
- 文档：`web/public/docs/unidata_batch_job.md`、`wiki/features/unidata-batch-job.md`

## 顺带修复

- `tests/test_configuration_task_artifact_access.py` 中 `test_expired_agent_resource_self_heals_via_file_stat` 硬编码过期日（2026-12-01）随日期推移必然失败，改为动态「当前 UTC + 7 天」。
