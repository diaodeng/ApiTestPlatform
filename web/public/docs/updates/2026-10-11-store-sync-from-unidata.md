# 2026-10-11 门店配置支持从大数据平台定时同步

## 背景

日志拉取所需的门店信息（`ticket_log_pull_store_config`）此前只能从刷系统下载 Excel 后手工导入。门店持续新增，每次都要人工导出再导入，维护成本高。大数据平台（Unidata）已有门店维表，本次打通"定时从大数据同步进本地门店配置"的链路。

## 变更内容

### 后端

- **新增公共工具** `server/modules/ticket/service/log_pull/store_config_row_util.py`：门店行字段解析、实体构建、四元组去重键，Excel 导入与大数据同步共用（原 `ticket_log_pull_service` 内的私有实现改为委托，导入行为不变）。
- **新增同步配置服务** `ticket_store_sync_config_service.py`：系统参数 `ticket.logPull.storeSync`（targets 数组：name/sourceCode/environment/sql/columnMapping/maxRows/timeoutSeconds/engine/removeMissing/enabled），含字段白名单与默认值归一，配置行不存在时懒初始化。
- **新增同步子服务** `ticket_store_sync_service.py`：按启用链路循环——本地 SQL 只读预校验 → Unidata 网关执行查询（复用统一凭证投影）→ 列映射转换 → 按四元组 upsert（环境内隔离）→ 缺失行默认仅报告（`removeMissing=true` 才清理）→ 截断告警；单链路失败隔离，返回各链路摘要。
- **新增定时任务** `module_task.scheduler_maintenance.sync_store_from_unidata`（async 任务，参数 `targetName` 可选），docstring 按契约模板编写。
- **新增手动接口** `POST /ticket/log-pull/store-configs/sync-from-unidata`（权限 `ticket:logpull:config`），复用同一同步链路，trigger_source=manual。

### 前端

- `web/src/api/ticket/ticket.js`：新增 `syncStoreConfigsFromUnidata`。
- 门店配置弹窗工具栏新增「从大数据同步」按钮（`logPullRecord/index.vue`），完成后展示各链路计数并刷新列表。

### 文档

- `web/public/docs/job_tasks.md`：新增「门店大数据同步」任务小节。
- `web/public/docs/ticket_log_pull.md`：门店配置管理小节补充"从大数据同步"配置说明与语义。
- `wiki/features/log-pull-env-group-config.md`：补充同步链路设计与相关文件。

## 同步语义要点

- 合并键与增量导入一致：环境+商户编号+机构编号+SAP机构编号；同键重复行以后行为准。
- 缺失行（本地有、大数据无）默认**只报告不删除**，避免大数据维表口径波动误删在用门店（尤其 org_no/sap_org_no 交叉歧义场景）。
- SQL 自动分页：用户 SQL 不写分页，按累计递增 LIMIT 自动分批拉取（每批 maxRows，20 批护栏；**不用 OFFSET**——生产 kyuubi 的 Spark 引擎不支持 `LIMIT n OFFSET m` 语法会 ParseException，累计 LIMIT 任何版本都兼容），解决 prod 全商家一库超 1 万行截断。
- environment 与数据源环境同名配对：uat 数据源配 UAT，prod 数据源（将来接入）配 PROD；分组库差异在 SQL 里表达（每条链路一个库 + vender_id IN 划分商家）。

## 生产大数据探查结论（同日二轮）

- 映射链已验证：`dim_store.store_id`=org_no、`store_code`=sap_org_no、`store_name`=org_name（英文）、`vender_id`=vender_no，五样本全命中；`dmall_oop.store`（OOP 原始表，120 字段）同链成立但取英文名需解析 lang_version JSON，推荐用数仓维表 `dim_dm.dim_store`。
- "一条中文一条英文"的真身：同一 store_id 在 stable 与 gray 分组库各一行（vender=11 全重叠）；同步只取英文 = org_name 映射 store_name 列，不映射 store_name_cn。
- 本地 8662 条门店中 7094 条有源可同步；1568 条无源（58974/58954/58944/58979/58994 商家，UAT 大数据平台连 vender 表都无这些商家），维持手工导入，将来生产数据源接入再覆盖。
- 引擎：kyuubi 可用，starrocks 公司未配置（查询报"当前公司未配置可用的StarRocks资源"）。

## 可视化配置（同日增补）

- 入口：门店配置弹窗 →「同步配置」按钮。链路列表（折叠面板）+ 编辑表单；数据源下拉读 `unidata.sources`；环境下拉只到分组级（与门店存储一致，分组/商家映射仍以 `ticket.logPull.external` 为准）。
- 列映射用键值对编辑器（SQL列名 → 门店字段下拉，18 个白名单字段）；"测试查询"按钮执行 `SQL LIMIT 5` 回显样本列名与行，辅助填映射。
- 保存强校验：链路名重复、缺唯一键字段映射（org_no/sap_org_no 至少其一）、非只读 SQL 均被拦截。
- 新增接口：`GET/PUT /ticket/log-pull/store-sync-config`（读/覆盖式保存）、`POST .../store-sync-config/preview`（测试查询），权限均为 `ticket:logpull:config`。

## 测试

- `server/tests/test_ticket_store_sync_service.py` 13 例：列映射、去重键归一、无链路跳过、指定链路不存在报错、upsert 计数与同键覆盖、缺失行默认不删/开启清理、跨环境隔离、单链路失败隔离、配置校验、配置键常量、分页包装 SQL 结构、分页拉取至短批停止、配置保存校验（重名/唯一键映射/只读 SQL）。
- 回归通过：门店导入环境归属 5 例、商家门店选项 3 例、任务 docstring 契约 13 例、门店 hints 编号空间 5 例；改动文件 ruff 全部通过；前端 `vite build --mode production` 通过（两轮）。

## 遗留事项

- 配置 `ticket.logPull.storeSync` 时按探查结论填 SQL（dim_dm / gray06_dim_dm，按 vender_id 划分商家）；建议用「同步配置」页的测试查询先验证。
- 58974/58954 等无源商家等待生产数据源接入；gray08_dim_dm 库当前账号无 SELECT 权限（ranger 拒绝），如需从该库同步要先申请权限。
- 生产启用需先在参数设置维护配置，再创建定时任务。

## 超长脏数据拦截与错误反馈（同日四轮）

现场同步报 `PendingRollbackError` 堆栈，根因是大数据里存在测试脏数据（某测试门店 `sap_org_no` 49 字符，超过本地列 `String(30)` 上限），超长行在第 100 行批次提交 flush 阶段才抛 pymysql 1406，会话进入 pending-rollback 状态，同会话后续所有操作都报堆栈级错误。三层修复：

- **行级预校验**（`store_config_row_util.py`）：新增 `STORE_CONFIG_COLUMN_LENGTHS` 列长映射表与 `validate_store_config_lengths`，`build_store_config_entity` 构建实体前校验字符列长度，超长行直接计为失败行并给出 `字段(字段名) 长度 N 超出本地上限 M` 原因——Excel 导入与大数据同步同时受益；
- **提交失败回滚隔离**（`ticket_store_sync_service.py`）：每批提交包 `_commit_with_rollback_guard`，flush 阶段数据库错误（1406、唯一键冲突等）自动回滚本批，不再污染会话，后续批次与其他链路继续；链路级异常也先 `_safe_rollback` 再记摘要；
- **错误可读化**：`_readable_error` 优先取 `exc.orig`（pymysql 驱动原始原因），剥掉 `Original exception was:` 包装、`[SQL: ...]` 语句回显与 `(Background on ...)` 文档链接，收敛为单行 ≤300 字符；手动同步接口异常统一走该方法返回，不再泼堆栈。前端失败提示展示后端可读 msg 与失败行示例。

测试增至 19 例（新增超长拦截、实体构建入口校验、提交失败回滚隔离、PendingRollbackError 转译 4 例）。
