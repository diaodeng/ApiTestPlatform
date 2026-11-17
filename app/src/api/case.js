/**
 * 用例执行相关 API（一期：API 用例 + 测试套件执行与结果查看）。
 * 后端接口：server/module_hrm/controller/（case/suite/runner/report/env/project）、
 *           server/module_hrm/controller/suite_controller.py（/qtr/suite/*）。
 * 查询参数与请求体均为 camelCase；teststeps 内部结构为 snake_case（由 utils/run-data.js 归一化）。
 * 权限：hrm:case:list / hrm:case:run / hrm:history:list / hrm:history:detail /
 *       hrm:report:list / qtr:suite:list / hrm:env:list / hrm:project:list。
 */
import { get, post } from '../utils/request'

/**
 * 分页查询 API 用例列表（type=3 固定为"用例"类型，web 端同款必传）。
 * @param {object} query 查询条件（camelCase）：pageNum/pageSize/caseName(模糊)/projectId/moduleId/
 *   caseId(精确)/status/onlySelf(仅自己的数据，web 端默认 true)
 * @returns {Promise<object>} { code, rows, total }，行含 caseId/caseName/projectName/moduleName/status/updateTime
 */
export function listCase(query = {}) {
  return get('/hrm/case/list', { type: 3, ...query })
}

/**
 * 分页查询测试套件列表。
 * @param {object} query 查询条件：pageNum/pageSize/suiteName(模糊)/status
 * @returns {Promise<object>} { code, rows, total }，行含 suiteId/suiteName/orderNum/simpleDesc/status
 */
export function listSuite(query = {}) {
  return get('/qtr/suite/list', query)
}

/**
 * 分页查询测试套件内容清单（套件下挂的用例/项目/模块条目，按 orderNum 排序）。
 * 后端 /qtr/suite/detailList 行 = QtrSuiteDetail + 联表补齐 dataId/dataName/dataStatus
 * （data_type：1=项目 2=模块 3=用例 4=config 5=套件）。
 * @param {object} query 查询条件：suiteId(必填，精确)/pageNum/pageSize/dataType?(可选，按条目类型过滤)
 * @returns {Promise<object>} { code, rows, total }，行含 suiteDetailId/suiteId/dataId/dataType/
 *   dataName/dataStatus/orderNum/simpleDesc
 */
export function listSuiteDetail(query = {}) {
  return get('/qtr/suite/detailList', query)
}

/**
 * 查询单条用例详情（只读展示用例定义）。
 * @param {number|string} caseId 用例 ID
 * @returns {Promise<object>} data: CaseModelForApi（by_alias）：{ caseId, caseName, type,
 *   projectId, moduleId, status, include, request: TestCase（snake_case：
 *   case_name/config{base_url,headers,variables}/teststeps[{name,step_type,enable,request}]）}，
 *   teststeps 的 request.params/headers 为 dict2list 列表形态（run-data.js 已双形态兼容）
 */
export function getCaseDetail(caseId) {
  return get(`/hrm/case/${caseId}`)
}

/**
 * 查询项目下拉选项（不分页）。
 * @returns {Promise<object>} data: [{ projectId, projectName }]
 */
export function listProjectOptions() {
  return get('/hrm/project/list', { isPage: false })
}

/**
 * 查询模块下拉选项（不分页，随项目联动；web 端 selectModulList 同款接口）。
 * @param {object} query 查询条件：projectId（项目 ID，用于过滤该项目下模块）
 * @returns {Promise<object>} data: [{ moduleId, moduleName }]
 */
export function listModuleOptions(query = {}) {
  return get('/hrm/module/selectModuleList', query)
}

/**
 * 查询环境下拉选项（执行弹窗用，后端已按 isSelf 优先排序）。
 * @returns {Promise<object>} data: [{ envId, envName, envUrl }]
 */
export function listEnvAll() {
  return get('/hrm/env/all')
}

/**
 * 执行 API 用例/测试套件（移动端固定异步提交）。
 * @param {object} data CaseRunModel（camelCase）：ids(数组，用例ID或套件ID)、
 *   runType(1=用例 4=套件)、env(envId 必填)、reportName?、repeatNum?、concurrent?、
 *   logLevel?(默认 20=INFO)、isAsync(true=异步提交)
 * @returns {Promise<object>} data 为文本消息（异步="请耐心等待运行结果"），不含 reportId，
 *   需轮询报告列表获取本次报告
 */
export function submitCaseRun(data) {
  return post('/hrm/runner/test', data)
}

/**
 * 调试运行单条用例（与 Web 端 DebugComponent 同一后端接口，同步返回各步骤调试结果）。
 * 不落运行记录/报告，结果按 step_id 键控返回，供页面直接回填展示。
 * @param {object} data CaseRunModel（camelCase）：
 *   caseData(必填，完整用例数据 { caseId, caseName, type, request })、
 *   env(envId 必填)、runType(默认 32=用例调试)、
 *   forwardConfig?(默认 { forward: true }，客户机/转发规则 App 端一期不选，走服务端默认)
 * @returns {Promise<object>} data 为 { [step_id]: 步骤调试结果 } 键控对象，
 *   结果结构与 runHistory 的 teststeps[].result 同构（可用 run-data.js 归一化）
 */
export function debugCaseRun(data) {
  return post('/hrm/runner/debug', data)
}

/**
 * 分页查询执行报告列表。
 * @param {object} query 查询条件：pageNum/pageSize/reportName(模糊)/reportId/status/onlySelf(仅自己的数据，web 端默认 true)
 * @returns {Promise<object>} { code, rows, total }，行含 reportId/reportName/status/
 *   total/success/startAt/testDuration/createBy；status=9 执行中，1=成功 2=失败
 */
export function listReport(query = {}) {
  return get('/hrm/report/list', query)
}

/**
 * 分页查询执行明细（reportId 与 runId 必须至少传一个，否则后端返回空）。
 * @param {object} query 查询条件：reportId?/runId?/pageNum/pageSize/runName?(模糊)/status?/
 *   detailId?(精确)/runType?(执行方式精确：1用例 2模型 4套件 8项目 16接口 32用例调试)/
 *   detailBeginTime?+detailEndTime?(YYYY-MM-DD，按 runStartTime 日闭区间过滤)
 * @returns {Promise<object>} { code, rows, total }，行含 detailId/runId/reportId/
 *   runName/runType/status/runStartTime/runEndTime/runDuration
 */
export function listRunHistory(query = {}) {
  return get('/hrm/runner/runHistoryList', query)
}

/**
 * 查询单条执行明细的完整用例结构（只读渲染数据源）。
 * @param {number|string} detailId 执行明细 ID
 * @returns {Promise<object>} data: { caseId, caseName, projectId, moduleId, ...,
 *   request: { case_name, config, teststeps: [{ name, step_type, enable, request,
 *   result: { success, status, duration, response, logs, error_events } }] } }
 *   teststeps 内部为 snake_case，response/logs 可能为 gzip+base64 压缩串（用 run-data.js 归一化）
 */
export function getRunHistoryDetail(detailId) {
  return get(`/hrm/runner/runHistory/${detailId}`)
}

/**
 * 查询报告错误摘要（断言失败/异常统计）。
 * @param {number|string} reportId 报告 ID
 * @returns {Promise<object>} data: { totalCount, caseTotalCount, successCaseCount,
 *   failCaseCount, assertFailCount, exceptionCount, errorTypeStats, assertReasonStats }
 */
export function getReportErrorSummary(reportId) {
  return get(`/hrm/report/${reportId}/errorSummary`, { onlySelf: false })
}

/**
 * 分页查询报告错误明细（失败原因统计的「查看明细」下钻数据源）。
 * @param {number|string} reportId 报告 ID
 * @param {object} query 查询条件：pageNum/pageSize/errorType?(assert_fail|exception)/
 *   fingerprint?(断言失败原因分组指纹，精确)/onlySelf
 * @returns {Promise<object>} { code, rows, total }，行含 errorId/detailId/runId/runName/
 *   errorType/errorSource/errorName/errorTemplate/fingerprint/stepName/checkKey/
 *   assertName/expectedValue/actualValue/errorMessage/createTime
 */
export function listReportErrorRecords(reportId, query = {}) {
  return get(`/hrm/report/${reportId}/errorRecords`, { onlySelf: false, ...query })
}
