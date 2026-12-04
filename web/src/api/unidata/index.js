import request from '@/utils/request'

// 大数据查询：数据源下拉
export function listUnidataSources() {
  return request({ url: '/unidata/sources', method: 'get' })
}

// 大数据查询：权限驱动的库清单（agentCode 仅对开启代理的数据源生效）
export function listUnidataDatabases(sourceCode, agentCode) {
  return request({ url: `/unidata/sources/${sourceCode}/databases`, method: 'get', params: { agentCode } })
}

// 大数据查询：动态探测数据源可用的查询引擎
export function listUnidataEngines(sourceCode, refresh, agentCode) {
  return request({ url: `/unidata/sources/${sourceCode}/engines`, method: 'get', params: { refresh, agentCode } })
}

// 大数据查询：库下表清单（分页 + 关键字过滤）
export function listUnidataTables(sourceCode, query, agentCode) {
  return request({ url: `/unidata/sources/${sourceCode}/tables`, method: 'get', params: { ...query, agentCode } })
}

// 大数据查询：表字段清单（字段名/类型/备注）
export function listUnidataColumns(sourceCode, tableFullName, agentCode) {
  return request({
    url: `/unidata/sources/${sourceCode}/table-columns`,
    method: 'get',
    params: { tableFullName, agentCode },
  })
}

// 大数据查询：只读 SQL 执行（agentCode 指定执行节点，留空自动选择）
// 失败时完整堆栈由页面错误面板展示，禁用全局 toast 整段透传（页面自行弹简要结论）
export function executeUnidataQuery(sourceCode, data, agentCode) {
  return request({
    url: `/unidata/sources/${sourceCode}/query`,
    method: 'post',
    data,
    params: { agentCode },
    headers: { showErrorMessage: false, showErrorNotification: false },
  })
}

// 执行节点池：当前在线的 client_new 执行节点数（开启代理的数据源徽标展示）
export function getGridOnlineCount() {
  return request({ url: '/unidata/grid/online-count', method: 'get' })
}

// 执行节点池：可派发节点清单（含主机名），供查询页手动选择执行节点
export function listGridNodes() {
  return request({ url: '/unidata/grid/nodes', method: 'get' })
}

// 大数据查询：导出当前查询结果（blob 响应，由页面负责触发保存）
export function exportUnidataResult(data) {
  return request({ url: '/unidata/export', method: 'post', data, responseType: 'blob' })
}

// 大数据查询：常用 SQL 列表（scope: mine 仅自己 / all 全部用户）
export function listUnidataSqlSnippets(scope) {
  return request({ url: '/unidata/sql-snippets', method: 'get', params: { scope } })
}

// 大数据查询：保存常用 SQL
export function createUnidataSqlSnippet(data) {
  return request({ url: '/unidata/sql-snippets', method: 'post', data })
}

// 大数据查询：编辑常用 SQL（仅创建人）
export function updateUnidataSqlSnippet(snippetId, data) {
  return request({ url: `/unidata/sql-snippets/${snippetId}`, method: 'put', data })
}

// 大数据查询：删除常用 SQL（软删，仅创建人）
export function removeUnidataSqlSnippet(snippetId) {
  return request({ url: `/unidata/sql-snippets/${snippetId}`, method: 'delete' })
}

// 大批量导出：创建任务（服务端分批执行，返回 taskId）
// SQL 在服务端执行失败时 msg 可能是整段引擎堆栈，禁用全局 toast 整段透传（弹窗内自行简要提示）
export function createBatchExportTask(data) {
  return request({
    url: '/unidata/export-tasks',
    method: 'post',
    data,
    headers: { showErrorMessage: false, showErrorNotification: false },
  })
}

// 大批量导出：我的任务列表（含进度）
export function listMyExportTasks() {
  return request({ url: '/unidata/export-tasks/mine', method: 'get' })
}

// 大批量导出：取消任务
export function cancelBatchExportTask(taskId) {
  return request({ url: `/unidata/export-tasks/${taskId}/cancel`, method: 'post' })
}

// 大批量导出：下载产物 ZIP（blob 响应）
export function downloadBatchExportTask(taskId) {
  return request({ url: `/unidata/export-tasks/${taskId}/download`, method: 'get', responseType: 'blob' })
}

// ===================== 数据查询数据源配置 =====================

// 数据源配置：分页列表（响应不含密码，仅 hasPassword 标记）
export function listDatasources(query) {
  return request({ url: '/unidata/datasources', method: 'get', params: query })
}

// 数据源配置：启用数据源下拉（查询页用，含 sourceType）
export function listDatasourceOptions() {
  return request({ url: '/unidata/datasources/options', method: 'get' })
}

// 数据源配置：新增（密码加密落库，响应不回传）
export function createDatasource(data) {
  return request({ url: '/unidata/datasources', method: 'post', data })
}

// 数据源配置：编辑（password 留空表示沿用旧密码）
export function updateDatasource(datasourceId, data) {
  return request({ url: `/unidata/datasources/${datasourceId}`, method: 'put', data })
}

// 数据源配置：删除（软删）
export function removeDatasource(datasourceId) {
  return request({ url: `/unidata/datasources/${datasourceId}`, method: 'delete' })
}

// 数据源配置：测试连通性（已保存数据源缺密码时沿用库存密文）
export function testDatasourceConnection(data) {
  return request({ url: '/unidata/datasources/test-connection', method: 'post', data })
}

// ===================== 飞书统计指令配置 =====================

// 统计指令配置：读取（默认数据源兜底；作用域仅会话统计指令链路）
export function getStatsCommandConfig() {
  return request({ url: '/unidata/datasources/stats-command-config', method: 'get' })
}

// 统计指令配置：保存（defaultSource 空串=清空兜底；编码须对应已启用数据源）
export function saveStatsCommandConfig(data) {
  return request({ url: '/unidata/datasources/stats-command-config', method: 'put', data })
}
