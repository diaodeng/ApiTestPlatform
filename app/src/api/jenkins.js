/**
 * Jenkins 构建管理 API（与后端 modules/jenkins 模块同源接口）。
 * 后端接口：server/modules/jenkins/controller/jenkins_controller.py
 * 服务层：JenkinsBindingService / JenkinsJobService / JenkinsBuildService / JenkinsConsoleService
 * 请求与响应均为 camelCase；连接统一使用后端分配的绑定 ID（bindingId，业务类型=jenkins
 * 的启用绑定即实例，shared=共享/personal=个人），App 不直接拼接 Jenkins URL。
 * 权限：jenkins:job:list / jenkins:build:list / jenkins:build:trigger / jenkins:build:stop / jenkins:console:list。
 */
import { get, post } from '../utils/request'

/**
 * 查询当前用户可见的 Jenkins 连接列表（共享 + 本人个人，标记默认项）。
 * @returns {Promise<object>} 统一响应体，data 为数组
 *   （bindingId/bindingName/baseUrl/ownerScope: 'shared'|'personal'/isDefault/enabled）
 */
export function listBindings() {
  return get('/jenkins/bindings')
}

/**
 * 查询连接下的顶层 Job 列表。
 * @param {number|string} bindingId 连接ID（绑定主键）
 * @param {string} [keyword] Job 名称过滤关键字（可选）
 * @returns {Promise<object>} data 为数组（name/color/lastBuildNumber/lastBuildResult/lastBuildTimestamp）
 */
export function listJobs(bindingId, keyword) {
  const query = keyword ? { keyword } : {}
  return get(`/jenkins/bindings/${bindingId}/jobs`, query)
}

/**
 * 查询 Job 详情与构建参数定义（供动态渲染构建表单）。
 * @param {number|string} bindingId 连接ID
 * @param {string} jobName 顶层 Job 名称
 * @returns {Promise<object>} data 含 parameters（name/paramType/defaultValue/choices/choicesMissing）
 */
export function getJobDetail(bindingId, jobName) {
  return get(`/jenkins/bindings/${bindingId}/jobs/${encodeURIComponent(jobName)}`)
}

/**
 * 触发（参数化）构建。
 * @param {number|string} bindingId 连接ID
 * @param {string} jobName 顶层 Job 名称
 * @param {object} parameters 构建参数（键=参数名，值=字符串）
 * @returns {Promise<object>} data: { queueItemId, buildNumber, resolved, message }
 */
export function triggerBuild(bindingId, jobName, parameters) {
  return post(`/jenkins/bindings/${bindingId}/jobs/${encodeURIComponent(jobName)}/build`, {
    parameters: parameters || {}
  })
}

/**
 * 查询 Job 最近构建列表。
 * @param {number|string} bindingId 连接ID
 * @param {string} jobName 顶层 Job 名称
 * @param {number} [limit] 条数（默认 20，上限 50）
 * @returns {Promise<object>} data: { inQueue, builds[] }
 */
export function listBuilds(bindingId, jobName, limit) {
  return get(`/jenkins/bindings/${bindingId}/jobs/${encodeURIComponent(jobName)}/builds`, {
    limit: limit || 20
  })
}

/**
 * 查询单次构建状态。
 * @param {number|string} bindingId 连接ID
 * @param {string} jobName 顶层 Job 名称
 * @param {number} buildNumber 构建号
 * @returns {Promise<object>} data: { number, building, result, timestamp, duration, estimatedDuration }
 */
export function getBuildStatus(bindingId, jobName, buildNumber) {
  return get(`/jenkins/bindings/${bindingId}/jobs/${encodeURIComponent(jobName)}/builds/${buildNumber}`)
}

/**
 * 停止构建（后端落操作审计）。
 * @param {number|string} bindingId 连接ID
 * @param {string} jobName 顶层 Job 名称
 * @param {number} buildNumber 构建号
 * @returns {Promise<object>} 统一响应体
 */
export function stopBuild(bindingId, jobName, buildNumber) {
  return post(
    `/jenkins/bindings/${bindingId}/jobs/${encodeURIComponent(jobName)}/builds/${buildNumber}/stop`
  )
}

/**
 * 增量获取构建控制台日志（progressiveText 代理，已清洗 ANSI）。
 * @param {number|string} bindingId 连接ID
 * @param {string} jobName 顶层 Job 名称
 * @param {number} buildNumber 构建号
 * @param {number} [start] 增量偏移（上次返回的 offset，首次传 0）
 * @returns {Promise<object>} data: { text, offset, moreData, building, result, truncated }
 */
export function getConsole(bindingId, jobName, buildNumber, start) {
  return get(
    `/jenkins/bindings/${bindingId}/jobs/${encodeURIComponent(jobName)}/builds/${buildNumber}/console`,
    { start: start || 0 }
  )
}
