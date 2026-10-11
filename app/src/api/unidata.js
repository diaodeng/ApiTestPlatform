/**
 * 大数据查询（Unidata）相关 API。
 * 后端接口：server/modules/unidata/controller/unidata_controller.py（/unidata 前缀，仅登录校验），
 * 与 web 端「大数据查询」页面（web/src/api/unidata/index.js）同一套后端契约。
 * App 端使用：数据源下拉 / 引擎探测 / 权限库表浏览 / 只读 SQL 执行 / 常用 SQL 列表；
 * 导出（Excel/CSV/大批量任务）不在 App 端提供，统一到 web 端操作。
 */
import { get, post, put, request } from '../utils/request'

/**
 * 数据源下拉选项（系统参数 unidata.query.sources 中 enabled=true 的项）。
 * @returns {Promise<object>} data: [{ code, name, defaultEngine, ... }]
 */
export function listUnidataSources() {
  return get('/unidata/sources')
}

/**
 * 动态探测数据源可用引擎（SELECT 1 真实探测，服务端缓存 5 分钟）。
 * @param {string} sourceCode 数据源编码
 * @param {boolean} [refresh] true 强制重新探测
 * @returns {Promise<object>} data: [{ engine, available, message }]
 */
export function listUnidataEngines(sourceCode, refresh = false) {
  return get(`/unidata/sources/${sourceCode}/engines`, { refresh })
}

/**
 * 权限驱动的库清单（以当前账号表权限去重，附分层与授权信息）。
 * @param {string} sourceCode 数据源编码
 * @returns {Promise<object>} data: [{ name, layer, authTypes, wildcard }]
 */
export function listUnidataDatabases(sourceCode) {
  return get(`/unidata/sources/${sourceCode}/databases`)
}

/**
 * 库下表清单（支持表名/中文名关键字过滤与分页；分页为网关本地分页，上限 1000）。
 * @param {string} sourceCode 数据源编码
 * @param {object} query { dbName, keyword?, pageNo, pageSize }
 * @returns {Promise<object>} data: { total, rows: [{ name(db.table), tableName, chineseName, comment, owner }] }
 */
export function listUnidataTables(sourceCode, query) {
  return get(`/unidata/sources/${sourceCode}/tables`, query)
}

/**
 * 表字段清单（字段名/类型/备注）。
 * @param {string} sourceCode 数据源编码
 * @param {string} tableFullName 表全名 db.table
 * @returns {Promise<object>} data: [{ name, type, comment }]
 */
export function listUnidataTableColumns(sourceCode, tableFullName) {
  return get(`/unidata/sources/${sourceCode}/table-columns`, { tableFullName })
}

/**
 * 执行只读 SQL 查询（单条 SELECT/WITH/EXPLAIN/SHOW CREATE TABLE，服务端强校验）。
 * 查询可能长耗时（kyuubi 冷启动数十秒），timeout 显式放宽到 620 秒
 * （后端模型上限 600 秒 + 网络余量），避免慢查询被客户端提前掐断。
 * @param {string} sourceCode 数据源编码
 * @param {object} data 请求体 { sql, maxRows, timeoutSeconds, engine }
 * @returns {Promise<object>} data: { sqlType, columns, rows, rowCount, truncated, elapsedMs }
 *   columns: [{ name, type }]；rows 为对象数组（key=列名）
 */
export function executeUnidataQuery(sourceCode, data) {
  return request({
    url: `/unidata/sources/${sourceCode}/query`,
    method: 'POST',
    data,
    timeout: 620000
  })
}

/**
 * 常用 SQL 列表。
 * @param {string} [scope] 可见范围：mine（默认，仅自己）/ all（全部用户）
 * @returns {Promise<object>} data: [{ snippetId(字符串BIGINT), snippetName, sql, remark, creator, createTime, owner }]
 */
export function listUnidataSqlSnippets(scope = 'mine') {
  return get('/unidata/sql-snippets', { scope })
}

/**
 * 保存常用 SQL（归属当前登录用户）。
 * @param {object} data { snippetName, sql, remark }
 * @returns {Promise<object>} data: { snippetId }
 */
export function createUnidataSqlSnippet(data) {
  return post('/unidata/sql-snippets', data)
}

/**
 * 编辑常用 SQL（仅创建人）。
 * @param {string} snippetId 片段主键（字符串 BIGINT，透传不转 Number）
 * @param {object} data { snippetName, sql, remark }
 * @returns {Promise<object>} 统一响应体
 */
export function updateUnidataSqlSnippet(snippetId, data) {
  return put(`/unidata/sql-snippets/${snippetId}`, data)
}

/**
 * 删除常用 SQL（软删，仅创建人）。
 * @param {string} snippetId 片段主键（字符串 BIGINT）
 * @returns {Promise<object>} 统一响应体
 */
export function removeUnidataSqlSnippet(snippetId) {
  return request({ url: `/unidata/sql-snippets/${snippetId}`, method: 'DELETE' })
}
