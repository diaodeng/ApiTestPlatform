# 大数据查询预校验升级：本地语法解析（sqlglot Spark 方言）

- 在已有「单条只读」格式预校验基础上，执行查询前平台会再对 SQL 做一次**本地语法解析**（引入 `sqlglot==30.22.0`，Spark SQL 方言，纯本地毫秒级完成，不访问大数据平台）。
- 能提前拦住的典型语法错误（报错带 `Line x, Col: y` 位置信息）：
  - 关键字拼写错误：`SELECT * FORM t`（FROM 拼成 FORM）
  - 语句不完整：`SELECT * FROM`
  - 括号不配对：`SELECT (1`
  - 悬空子句：`SELECT * FROM t WHERE`
- 边界说明：
  - **表/列是否存在、有无查询权限**属于语义校验，本地没有元数据，仍由 Unidata 执行时判定；如需提前发现，可后续加 EXPLAIN 预检。
  - 解析器对个别宽松写法（如 `SELECT id name FROM t`，被当作别名）不拦截，交由上游执行时判定，宁可漏判不误杀。
  - 解析器的报错文本自带 ANSI 高亮转义，平台已剥离并压成单行，浏览器展示无乱码。
- 校验顺序：单条只读格式校验 → 本地语法解析 → 调用 Unidata 执行。前端无需改动，报错经由统一业务错误提示展示。

涉及文件：`server/modules/unidata/util/unidata_sql_guard.py`（新增 `ensure_parseable_sql`）、`server/modules/unidata/service/unidata_query_service.py`、`server/pyproject.toml`（新增依赖 `sqlglot==30.22.0`，部署时需同步安装）、`server/tests/test_unidata_sql_guard.py`。
