# 大数据查询执行前增加 SQL 格式预校验

- 点击「执行查询」（含 `Ctrl+Enter`）时，平台会**先本地校验 SQL 格式**，不合法立即报错、不发请求，不用再等 Unidata 返回慢速报错。
- 校验规则（与 Unidata 服务端约束一致）：
  - 必须是**单条**语句：允许收尾带一个分号；内部再出现分号视为多条语句报「仅支持单条 SQL」；
  - 首关键字白名单：`SELECT` / `WITH` / `EXPLAIN` / `SHOW CREATE TABLE`（`SHOW TABLES` 等会提示仅支持 SHOW CREATE TABLE）；`INSERT`/`UPDATE`/`DELETE`/`DROP`/`SET`/`USE` 等一律拒绝；
  - 只有注释没有语句会提示「SQL 不能为空（只有注释）」。
- 误报规避：字符串字面量与注释会先掩码再判断——`SELECT ';'`、`SELECT 'a--b'`、`SELECT /*+ hint */ ...` 都是合法的，字符串里的分号/注释符不会触发误判。
- 后端同样接入了该校验（`POST /unidata/sources/{code}/query` 处理前置校验），API 直调也受保护；前端为同规则镜像（`web/src/utils/unidataSqlGuard.js`），仅用于即时反馈。

涉及文件：`server/modules/unidata/util/unidata_sql_guard.py`（新增）、`server/modules/unidata/service/unidata_query_service.py`、`server/tests/test_unidata_sql_guard.py`（新增）、`web/src/utils/unidataSqlGuard.js`（新增）、`web/src/views/unidata/index.vue`。
