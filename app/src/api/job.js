/**
 * 定时任务管理 API（系统级 monitor job，与 web 端「系统监控-定时任务」同源接口）。
 * 后端接口：server/module_admin/controller/job_controller.py
 * 服务层：server/module_task/celery_job_service.py（CeleryJobService）
 * 查询参数与请求体均为 camelCase（后端 JobModel/JobPageQueryModel alias_generator=to_camel）。
 * 权限：monitor:job:list / monitor:job:query / monitor:job:changeStatus。
 */
import { get, put } from '../utils/request'

/**
 * 分页查询定时任务列表。
 * @param {object} query 查询条件（camelCase，全部可选）：
 *   taskName（模糊）/ taskKey（模糊）/ scheduleType（crontab/interval/one_off）/
 *   executionMode（thread/process）/ enabled（true/false）/ lastStatus /
 *   beginTime / endTime / pageNum / pageSize
 * @returns {Promise<object>} { code, msg, rows, total }，行字段见 JobModel
 */
export function listJob(query = {}) {
  return get('/monitor/job/list', query)
}

/**
 * 查询任务详情。
 * @param {number|string} taskId 任务ID
 * @returns {Promise<object>} 统一响应体，data 为单个任务对象（字段同列表行）
 */
export function getJob(taskId) {
  return get(`/monitor/job/${taskId}`)
}

/**
 * 修改任务启用状态（启动/停止定时调度）。
 * @param {number} taskId 任务ID
 * @param {boolean} enabled true=启动 false=停用
 * @returns {Promise<object>} 统一响应体
 */
export function changeJobStatus(taskId, enabled) {
  return put('/monitor/job/changeStatus', { taskId, enabled })
}

/**
 * 立即执行一次任务（手动触发，不改变调度配置）。
 * @param {number} taskId 任务ID
 * @returns {Promise<object>} 统一响应体
 */
export function runJob(taskId) {
  return put('/monitor/job/run', { taskId })
}

/**
 * 查询运行中的任务快照（含 Celery 运行态与 worker 信息）。
 * @returns {Promise<object>} 统一响应体，data 为数组，每项含
 *   celeryTaskId / taskId / taskName / taskKey / queueName / executionMode /
 *   executionModeLabel / triggerType / scheduleDesc / runtimeState
 *   (active=运行中 / reserved=待执行 / scheduled=待调度) / runtimeStateLabel /
 *   worker / startedAt / eta
 */
export function listRunningJobs() {
  return get('/monitor/job/running')
}

/**
 * 取消运行中的任务（撤销尚未开始执行的任务）。
 * @param {string} celeryTaskId Celery 任务ID
 * @returns {Promise<object>} 统一响应体
 */
export function cancelRunningJob(celeryTaskId) {
  return put('/monitor/job/running/cancel', { celeryTaskId })
}

/**
 * 终止运行中的任务（尝试中断已在执行的任务）。
 * @param {string} celeryTaskId Celery 任务ID
 * @returns {Promise<object>} 统一响应体
 */
export function terminateRunningJob(celeryTaskId) {
  return put('/monitor/job/running/terminate', { celeryTaskId })
}

/**
 * 分页查询任务执行日志。
 * @param {object} query 查询条件（camelCase，全部可选）：
 *   taskId / taskName（模糊）/ status（success/failed/running/skipped）/
 *   triggerType（scheduler/manual/once）/ traceId / beginTime / endTime /
 *   pageNum / pageSize
 * @returns {Promise<object>} { code, msg, rows, total }，行字段见 JobLogModel
 */
export function listJobLog(query = {}) {
  return get('/monitor/jobLog/list', query)
}
