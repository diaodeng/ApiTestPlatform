# 数据查询数据源管理（网关 + DB 直连）

## 背景

大数据查询原先仅支持 Unidata HTTP 网关（UAT），数据源配置冗余在 sys_config 的 `unidata.query.sources` JSON 中（参数设置页面手工维护，难找易错）。本次将配置独立为「大数据 → 数据查询配置」菜单（`unidata_datasource` 业务表），并扩展支持直连 MySQL / Oracle / OceanBase（MySQL 租户）/ Doris 数据源。

用户说明：`web/public/docs/unidata_datasource.md`；更新记录：`web/public/docs/updates/2026-10-13-unidata-datasource-config.md`。

## 数据模型

`unidata_datasource`（启动 `create_all` 自动建表；DO 属性名与列名解耦，`code/name` 短属性映射 `source_code/source_name` 列）：

| 字段组 | 字段 |
|---|---|
| 通用 | datasource_id(BigIntPK)、code(唯一)、name、source_type(unidata/mysql/oracle/oceanbase/doris)、enabled('1'/'0')、remark、create_by、create_time/update_time/del_flag |
| unidata 网关 | base_url、workbench_code、credential_binding_id、default_engine(kyuubi/starrocks) |
| DB 直连 | host、port、db_name(MySQL 系默认库/Oracle 服务名)、username、password_cipher(ApiKeyUtil Fernet 加密)、connect_params_json(charset/showSystemDatabases) |

存量迁移：`UnidataDatasourceService.ensure_migrated_from_sys_config` 在表为空时把 sys_config JSON 幂等导入（code 去重、create_by=system）；`UnidataConfigService` 已删除，职责并入 datasource service。

## 模块结构与调用链

```
modules/unidata/
├─ entity/vo/unidata_datasource_vo.py      # Save/Query/Model/Option/Page/Test 契约（密码仅入参）
├─ dao/unidata_datasource_dao.py           # get_by_id/code、has_any、list_page/enabled、add/update/soft_delete
├─ util/unidata_dialect_util.py            # 类型常量、sqlglot 方言映射(spark/mysql/oracle)、allow_show_create_of
├─ util/unidata_sql_guard.py               # 单条只读 + 方言语法解析（新增 dialect/allow_show_create 参数，默认值向后兼容）
├─ service/unidata_datasource_service.py   # CRUD、类型化校验、密码加密、迁移、测试连接编排
├─ service/unidata_db_adapter.py           # DBAPI 直连（同步实现，调用方 run_in_threadpool）
├─ service/unidata_query_service.py        # 编排入口：按 source_type 分流
├─ service/unidata_gateway_service.py      # build_source_client(按 code)/build_client_for_source(按实体)
├─ controller/unidata_datasource_controller.py  # /unidata/datasources CRUD + test-connection
└─ perms.py                                # 新增「数据查询配置」C 菜单（unidata:datasource:list）
```

查询编排分流（`UnidataQueryService`）：

- `list_source_options` → datasource service（含 sourceType）；
- `list_databases/list_tables/list_columns/execute_query` → 先 `get_enabled_datasource`（停用/未配置报中文错误）→ unidata 走网关（`build_client_for_source` 复用已加载实体），直连走 `UnidataDbAdapter`（工作线程）；
- `execute_query` 直连分支：`ensure_single_readonly_statement(sql, allow_show_create=方言画像)` + `ensure_parseable_sql(sql, sqlglot 方言)` 后进线程执行，结果统一 `UnidataQueryResultModel`。

DB 直连适配器（`UnidataDbAdapter`，同步 DBAPI）：

- 驱动：mysql/doris/oceanbase → pymysql（MySQL 协议兼容，information_schema 元数据）；oracle → python-oracledb thin（ALL_* 视图，OFFSET/FETCH 分页要求 12c+），模块顶部 try-import，未安装仅 Oracle 不可用并给安装指引（依赖版本 oracledb==2.5.1：2.4.4 无 Python 3.13 wheel 会导致 requires-python>=3.10 的多分支解析失败）；
- 查询执行：短连接（connect→execute→fetchmany(max_rows+1) 判截断→close），MySQL 系 best-effort `SET SESSION TRANSACTION READ ONLY=1`；值归一（bytes/datetime/Decimal→字符串）；列类型归一（pymysql FIELD_TYPE 反查、oracledb DbType.name）；
- 错误转译：Access denied/ORA-01017→认证失败、Can't connect/超时/ORA-12170→网络不通、ORA-12514→服务名等中文指引；
- 连接超时：pymysql connect_timeout=10s + read_timeout 按请求；oracledb call_timeout=秒*1000。

网关与批量导出约束：

- `get_enabled_unidata_source`：引擎探测（`UnidataEngineService` 经 `build_source_client`）与批量导出（`create_task` 前置校验）仅接受 unidata 类型，直连给明确指引；
- 权限：新控制器与 unidata 控制器一致仅登录校验，菜单级 perm 控制可见性。

## 前端结构

- `web/src/api/unidata/index.js`：新增 datasource CRUD / options / test-connection；
- `web/src/views/unidata/datasource.vue`：列表页（搜索、类型 tag、连接信息列、行内测试/编辑/删除、分页）；
- `web/src/views/unidata/components/DataSourceFormDialog.vue`：表单弹窗，按 sourceType 联动展示（网关：地址/工作台/凭证下拉/引擎；直连：主机/端口/库/字符集/账号密码），编辑态密码留空沿用旧密码，弹窗内可测试连接；
- `web/src/views/unidata/index.vue`：数据源下拉带类型标注；引擎区 `v-if` unidata；批量导出入口对直连类型提示不支持；SQL 格式化语言按类型切换；空配置提示指向新菜单。

## 验证

- `ruff check modules/unidata/ server.py 相关测试` 全部通过（存量其他文件的历史问题未触碰）；
- 单测：`test_unidata_datasource_service.py`（CRUD/加密保密/迁移幂等/软删后同编码重建/切类型密码校验/停用与缺失报错/测试连接沿用库存密文）、`test_unidata_db_adapter.py`（结果归一/截断/流式游标/系统库过滤/分页 SQL/错误分类与转译/oracle 依赖缺失与元数据）、`test_unidata_query_service.py`（网关/直连分流、Oracle SHOW 拒绝、多条语句拒绝）、既有 unidata 与票务门店同步测试回归，合计 77 + 42 passed；
- 前端 `npm run build:prod` 构建通过。

## 自查修复记录（2026-10-26）

上线后自查发现并修复 8 处问题，供后续维护注意：

1. 编码唯一约束 + 软删占位：新增前必须用 `get_by_code_including_deleted` 检查，软删行要 `hard_delete` 让位，否则插入抛 IntegrityError（500）；
2. DBAPI 运行期异常未转译导致 500：`_error_translation` 上下文管理器统一包住 list/execute 四个同步入口，转成 ValueError；
3. pymysql 默认游标全量缓冲 → 改 `_query_cursor` 走 `SSCursor` 流式游标（`SET SESSION ... READ ONLY` 必须在该游标之前用独立游标执行）；
4. 错误分类细化：认证/网络/库服务名/对象不存在/权限不足/语法错误/其他；
5. 编辑态扩展参数丢失：`extraConnectParams` 保留表单未展示的键，`charset` 回填；
6. 迁移触发面扩大：新增/编辑前也调用 `ensure_migrated_from_sys_config`；
7. 响应补 `update_time`，列表展示真实更新时间；网关类型行隐藏「测试」按钮；
8. 网关→直连切换必须校验密码来源（新填或库存密文存在二者其一）。

## 已知限制

- 直连不支持大批量导出（需为 DBAPI 实现独立流式分批执行器）；
- OceanBase 仅 MySQL 租户模式；
- 直连为短连接无连接池（测试查询频率下无问题，高频场景可按数据源加池）；
- Oracle 元数据分页使用 OFFSET/FETCH（12c+），更老版本需改 ROWNUM 写法。
