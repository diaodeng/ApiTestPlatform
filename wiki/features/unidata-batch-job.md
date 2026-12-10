# 大数据导数作业（unidata_batch_job）与数据存储配置（storage）设计

## 需求与边界

审计类导数场景：多商家 × 长时间跨度 × 多类数据需要逐月逐类各执行一次统计导出（如万宁惠康 2 商家 × 12 月 × 6 类 = 144 次），人工点击不可持续。本功能把「SQL 模板 + 变量矩阵」展开为作业实例后台串行执行，产物投递本地（页面下载）或 SFTP。

边界（用户明确）：

- 数据类型不建模（用户手写 SQL，模板名称仅作展示与文件命名）；变量仅覆盖商家与时间，支持按值遍历/数值范围/日期范围步进；
- 本期不做 cron 定时循环（提交即一次性矩阵）；不做 FTP/OSS 等其他渠道实现，但存储配置按「类型可扩展」设计；
- 与既有「大批量导出」（单 SQL 单任务）并存：共享取数执行器与分批协议，不合并任务表。

## 模块与文件布局

### storage 模块（跨业务共享，新增）

- `server/modules/storage/util/sftp_provider.py`：**由 `configuration_task/util/sftp_provider.py` 整体下沉**（物理移动，旧入口已删，无 shim）；新增公开 `test_connection()` 供配置页探活。异步调用方仍必须 run_in_threadpool 包裹（paramiko 同步 IO）。
- `entity/do/data_storage_do.py`：`data_storage_config` 表——`storage_type` 判别类型（当前 sftp），非敏感字段进 `config_json`，敏感字段（密码）单独 `secret_cipher`（ApiKeyUtil 加密），新增类型无需改表。
- `service/data_storage_service.py`：CRUD/下拉/`resolve_sftp_config_by_id`（业务侧消费入口，返回运行时 SftpConfig，密码只进内存）/测试连接。
- `perms.py`：「数据存储配置」菜单暂挂 unidata.root 下（order=4），权限 `storage:config:*`；未来其他业务接入时整体迁移菜单父级即可。

### unidata 模块扩展

- `util/unidata_variable_util.py`（纯工具）：变量定义解析（list/number/date）、取值展开（日期从锚点绝对位移避免月末漂移、月末钳位）、笛卡尔积（上限 1000/单变量 200）、`${var}` 渲染、文件名清洗防穿越。
- `service/unidata_query_executor.py`：`GatewayQueryExecutor`/`AgentQueryExecutor` 从批量导出 runner 提取共享（旧 runner 直接改引用，无双命名 shim）。
- `entity/do/unidata_job_do.py`：`unidata_batch_job`（模板/变量快照 JSON、渠道、计数、ZIP 路径）+ `unidata_batch_job_item`（渲染后 SQL 快照、文件名、状态、行数、投递路径）。
- `service/unidata_batch_job_service.py`：创建（校验链：模板判重 → 变量解析展开 → 占位符完整性（内置 `template`/`seq`，禁用户占用）→ 数据源网关家族 → sftp 渠道配置可用性 → 单用户进行中 1 个 → 实例快照文件名判重 → 首实例 SQL 预校验）；取消/重试/下载/清理；启动钩子 `fail_stale_jobs`。
- `service/unidata_batch_job_runner.py`：Semaphore(1) 全局串行；**不做 COUNT**（省去 1/3 Spark 作业，分页读不足一批自然结束，100 万行上限作失败护栏）；每实例独立 try（失败隔离），SFTP 渠道上传成功即删本地文件、local 渠道作业末打包 ZIP；取消在实例边界生效；终态按实例计数归并 COMPLETED/PARTIAL/FAILED/CANCELED。
- `controller/unidata_job_controller.py`：`/unidata/batch-jobs**`，接口权限 `unidata:job:list/run/cancel/retry/download`；preview 仅登录。

## 关键决策记录

1. **实例创建时快照渲染后 SQL 与文件名**：重试/审计都用实例表里的最终 SQL，不受模板改动影响；文件名预生成保证 SFTP 幂等覆盖语义。
2. **日期锚点位移而非递推**：2025-01-31 按月步进应得 02-28、03-31（从锚点 +N 月钳位），递推会得 03-28。
3. **文件名判重在创建期**：模板变量组合可能渲染同名（不同值清洗后相同），提交即拒绝，防止 SFTP/ZIP 静默互相覆盖。
4. **存储配置不进统一凭证模块**：credential_type 枚举面向 Web 登录链路（无 sftp 语义），单独小表 + 独立页更贴合「存放渠道」概念（用户决策）。
5. **SftpProvider 下沉而非复制**：跨模块共享能力必须落到中立模块（AGENTS 工程边界），配置任务模块反向依赖 storage 的 util。
6. **.gitignore `storage/` 锚定**：原全局规则会吞掉任何层级的 storage 源码目录（新模块差点无法入库），按 `/env/` 既有先例改为锚定四个运行时位置；新增以 storage 命名的源码目录前必须先 `git check-ignore` 验证。

## 测试

- `test_unidata_variable_util.py`：三种迭代展开（含月末钳位/倒序/格式 token）、占位符渲染与缺失报错、笛卡尔积顺序与上限、文件名清洗。
- `test_unidata_batch_job_service.py`：矩阵落库快照、单用户约束、sftp 渠道校验、保留名/重名拒绝、预览。
- `test_unidata_batch_job_runner.py`：local ZIP 成功链路、失败隔离（PARTIAL）、sftp 渠道目录渲染+本地不留存、取消边界。
- `test_data_storage_service.py`：密码加解密拆分、编辑留空沿用、运行时解析、判重（内存库 + -W error::RuntimeWarning 防未 await 协程）。
- 回归：`test_configuration_task_resource_sftp.py`（provider 移动）、`test_unidata_batch_export_runner/service.py`（执行器提取）。
