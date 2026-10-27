# 2026-10-13 数据查询数据源配置独立菜单与多类型数据源直连

## 变更概述

大数据查询的数据源配置从「系统管理 → 参数设置」的 JSON（`unidata.query.sources`）独立为「大数据 → 数据查询配置」可视化菜单，并新增直连数据源支持：MySQL、Oracle、OceanBase（MySQL 租户）、Doris。查询页在保持原交互不变的前提下兼容两类数据源。

## 面向用户的变化

- 新增菜单「大数据 → 数据查询配置」：数据源列表（搜索/分页）、按类型联动的新增/编辑表单、测试连接（真实建连探活）、启用停用、软删除。
- 直连数据源密码使用与统一凭证相同的 Fernet 体系加密落库，接口任何响应不回显；编辑留空即沿用旧密码。
- 存量 sys_config 数据源配置在首次访问时幂等自动迁移进新表，旧参数键保留只读不再需要维护。
- 查询页：数据源下拉带类型标注；Unidata 专属 UI（引擎探测、大批量导出）仅对网关类型显示；直连类型库表树来自 information_schema / ALL_* 视图；SQL 格式化与方言校验按数据源类型自动切换（spark/mysql/oracle）。

## 技术实现要点（供后续维护）

- 新表 `unidata_datasource`（启动 `create_all` 自动建表）：编码唯一约束，密码密文字段，类型字段区分网关/直连。
- 后端分层：`unidata_datasource_vo/dao/service`（CRUD、加密、迁移、测试连接）、`unidata_db_adapter`（同步 DBAPI 直连：MySQL 系 pymysql、Oracle python-oracledb thin；元数据与查询归一为既有 VO），`unidata_query_service` 按 `source_type` 分流网关/直连；`unidata_gateway_service` 改为从新配置服务取网关数据源（`build_client_for_source` 复用避免重复查库）。
- SQL 防护：`unidata_sql_guard` 增加方言参数（`ensure_parseable_sql(sql, dialect)`、`ensure_single_readonly_statement(sql, allow_show_create)`），Oracle 类型不允许 SHOW。
- 大批量导出仅支持网关类型：`create_task` 前置校验数据源类型并给中文指引。
- 新依赖：`oracledb==2.5.1`（Oracle thin 模式，免 Oracle Client，支持 Python 3.9~3.13）；未安装时仅 Oracle 类型不可用并给安装指引。
- 同步阻塞的 DBAPI 调用全部经 `run_in_threadpool` 包装，不阻塞事件循环。
- 依赖环境备注：2026-10-13 清华镜像 TLS 证书过期导致 `uv sync` 报 certificate expired，已在 pyproject `[tool.uv]` 增加 `allow-insecure-host` 临时豁免（镜像续期后移除）；oracledb 首选 2.4.4 因无 Python 3.13 兼容包解析失败，调整为 2.5.1。

## 涉及文件

- 后端：`server/modules/unidata/{entity/do/unidata_do.py, entity/vo/unidata_datasource_vo.py, dao/unidata_datasource_dao.py, util/unidata_dialect_util.py, util/unidata_sql_guard.py, service/unidata_datasource_service.py, service/unidata_db_adapter.py, service/unidata_query_service.py, service/unidata_gateway_service.py, service/unidata_batch_export_service.py, controller/unidata_datasource_controller.py, perms.py}`、`server/server.py`、`server/pyproject.toml`；删除 `service/unidata_config_service.py`（职责并入 datasource service）。
- 前端：`web/src/api/unidata/index.js`、新增 `web/src/views/unidata/datasource.vue` 与 `web/src/views/unidata/components/DataSourceFormDialog.vue`、改造 `web/src/views/unidata/index.vue`。
- 测试：新增 `tests/test_unidata_datasource_service.py`、`tests/test_unidata_db_adapter.py`，更新 `test_unidata_query_service.py`（分流打桩点）与 `test_unidata_batch_export_service.py`（类型校验打桩）。
- 文档：`web/public/docs/unidata_datasource.md`（新增）、`web/public/docs/unidata_query.md`（前置配置与 FAQ 更新）。

## 已知限制

- 直连数据源暂不支持大批量导出任务（需要为 DBAPI 实现独立的流式分批执行器）。
- OceanBase 当前仅支持 MySQL 租户模式；Oracle 租户模式如需支持可复用 oracledb 适配器扩展。
- 直连查询为每次短连接（无连接池），适合测试查询频率；高频场景如需优化可按数据源加连接池。

## 缺陷修复（2026-10-26 自查）

功能上线后做了一轮代码自查，修复以下问题：

1. **删除后同编码无法重建**：编码有唯一约束，软删记录仍占位，新增时应用层只查未删记录导致漏判、插入直接抛唯一约束错误（对外表现为 500）。现在新增/编辑前会检查含软删记录：新增时物理清理同编码软删行（留日志），编辑时提示编码被占用（含已删除记录）。
2. **直连查询运行期报错返回 500**：表不存在、字段不存在、权限不足、SQL 语法错误等 DBAPI 异常未转译，控制器捕获不到 → 500。现在统一转成中文业务错误（表或视图不存在 / 字段不存在 / 账号权限不足 / SQL 语法错误 / 数据库执行失败），与网关链路口径一致。
3. **大结果集可能打爆内存**：pymysql 默认游标在 execute 时会把整个结果集读入内存，无 LIMIT 的大表查询有 OOM 风险。查询已改用流式游标（SSCursor），只按 `maxRows` 拉取。
4. **测试连接失败分类过于笼统**：所有失败都提示"连接失败"，现在按认证失败、网络不通、库/服务名不存在、对象不存在、权限不足、语法错误分别给指引。
5. **编辑保存会丢字符集等扩展参数**：编辑数据源时扩展连接参数（`charset`、`showSystemDatabases`）未回填表单，保存后被重置为默认。现在打开编辑会回填并保留表单未展示的参数键。
6. **首次操作若为"新增"会跳过历史配置迁移**：迁移只在列表/查询读取时触发，改为新增/编辑前也先做一次迁移检查，避免历史 sys_config 配置被悄悄忽略。
7. **列表"更新时间"列展示的是创建时间**：后端补充返回 `updateTime`，列表改为展示真实更新时间；Unidata 网关类型行不再显示"测试"按钮（该类型不支持直连连通性测试，点了只会报错）。
8. **网关类型改成直连类型时密码校验缺失**：未填新密码且库存无密码时会落库成不可用的直连配置，现在直接拒绝并提示。

## 缺陷修复（2026-10-27 环境验证）

9. **编辑数据源弹窗报「参数或数据异常: businessType」**：凭证绑定下拉接口的 `businessType` 是必填枚举，前端调用漏传导致校验失败、下拉为空（只能看到原始绑定 ID）。已改为传 `external_data_query`（大数据查询场景），并在加载失败时给出明确提示；同时新建时从直连类型切到网关类型会即时拉取绑定下拉。弹窗内网关类型不再显示「测试连接」按钮（该类型不支持直连连通性测试）。
