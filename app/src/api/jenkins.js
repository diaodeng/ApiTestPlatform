/**
 * Jenkins 构建管理 API（与后端 modules/jenkins 模块同源接口）。
 * 后端接口：server/modules/jenkins/controller/jenkins_controller.py
 * 服务层：JenkinsInstanceService / JenkinsJobService / JenkinsBuildService / JenkinsConsoleService
 * 请求与响应均为 camelCase；实例/Job/构建一律使用后端分配的 ID 或名称，App 不直接拼接 Jenkins URL。
 * 权限：jenkins:instance:list / jenkins:job:list / jenkins:build:list /
 *       jenkins:build:trigger / jenkins:build:stop / jenkins:console:list。
 */
import { get, post } from '../utils/request'

/**
 * 查询 Jenkins 实例列表。
 * @returns {Promise<object>} 统一响应体，data 为数组（instanceId/instanceName/baseUrl/enabled 等）
 */
export function listInstances() {
  return get('/jenkins/instances')
}

/**
 * 验证实例连通性与凭证可用性。
 * @param {number|string} instanceId 实例ID
 * @returns {Promise<object>} data: { success, message }
 */
export function testInstance(instanceId) {
  return post(`/jenkins/instances/${instanceId}/test`)
}

/**
 * 查询实例下的顶层 Job 列表。
 * @param {number|string} instanceId 实例ID
 * @param {string} [keyword] Job 名称过滤关键字（可选）
 * @returns {Promise<object>} data 为数组（name/color/lastBuildNumber/lastBuildResult/lastBuildTimestamp）
 */
export function listJobs(instanceId, keyword) {
  const query = keyword ? { keyword } : {}
  return get(`/jenkins/instances/${instanceId}/jobs`, query)
}

/**
 * 查询 Job 详情与构建参数定义（供动态渲染构建表单）。
 * @param {number|string} instanceId 实例ID
 * @param {string} jobName 顶层 Job 名称
 * @returns {Promise<object>} data 含 parameters（name/paramType/defaultValue/choices/choicesMissing）
 */
export function getJobDetail(instanceId, jobName) {
  return get(`/jenkins/instances/${instanceId}/jobs/${encodeURIComponent(jobName)}`)
}

/**
 * 触发（参数化）构建。
 * @param {number|string} instanceId 实例ID
 * @param {string} jobName 顶层 Job 名称
 * @param {object} parameters 构建参数（键=参数名，值=字符串）
 * @returns {Promise<object>} data: { queueItemId, buildNumber, resolved, message }
 */
export function triggerBuild(instanceId, jobName, parameters) {
  return post(`/jenkins/instances/${instanceId}/jobs/${encodeURIComponent(jobName)}/build`, {
    parameters: parameters || {}
  })
}

/**
 * 查询 Job 最近构建列表。
 * @param {number|string} instanceId 实例ID
 * @param {string} jobName 顶层 Job 名称
 * @param {number} [limit] 条数（默认 20，上限 50）
 * @returns {Promise<object>} data: { inQueue, builds[] }
 */
export function listBuilds(instanceId, jobName, limit) {
  return get(`/jenkins/instances/${instanceId}/jobs/${encodeURIComponent(jobName)}/builds`, {
    limit: limit || 20
  })
}

/**
 * 查询单次构建状态。
 * @param {number|string} instanceId 实例ID
 * @param {string} jobName 顶层 Job 名称
 * @param {number} buildNumber 构建号
 * @returns {Promise<object>} data: { number, building, result, timestamp, duration, estimatedDuration }
 */
export function getBuildStatus(instanceId, jobName, buildNumber) {
  return get(
    `/jenkins/instances/${instanceId}/jobs/${encodeURIComponent(jobName)}/builds/${buildNumber}`
  )
}

/**
 * 停止构建（后端落操作审计）。
 * @param {number|string} instanceId 实例ID
 * @param {string} jobName 顶层 Job 名称
 * @param {number} buildNumber 构建号
 * @returns {Promise<object>} 统一响应体
 */
export function stopBuild(instanceId, jobName, buildNumber) {
  return post(
    `/jenkins/instances/${instanceId}/jobs/${encodeURIComponent(jobName)}/builds/${buildNumber}/stop`
  )
}

/**
 * 增量获取构建控制台日志（progressiveText 代理，已清洗 ANSI）。
 * @param {number|string} instanceId 实例ID
 * @param {string} jobName 顶层 Job 名称
 * @param {number} buildNumber 构建号
 * @param {number} [start] 增量偏移（上次返回的 offset，首次传 0）
 * @returns {Promise<object>} data: { text, offset, moreData, building, result, truncated }
 */
export function getConsole(instanceId, jobName, buildNumber, start) {
  return get(
    `/jenkins/instances/${instanceId}/jobs/${encodeURIComponent(jobName)}/builds/${buildNumber}/console`,
    { start: start || 0 }
  )
}
