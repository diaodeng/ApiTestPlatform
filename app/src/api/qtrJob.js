/**
 * QTR 定时任务管理 API（QTR 业务任务，与 web 端「QTR-定时任务管理」同源接口）。
 * 后端接口：server/module_hrm/controller/qtrJob_controller.py
 * 服务层：server/module_hrm/service/job_service.py（QTR 门面，owner_type=qtr）→
 *        server/module_task/celery_job_service.py（CeleryJobService 通用实现）
 * 查询参数与请求体均为 camelCase（与 monitor job 共用 JobModel/JobPageQueryModel，alias_generator=to_camel）。
 * 与系统级 /monitor/job/* 的差异：
 * - 仅返回 owner_type=qtr 的任务，并叠加数据权限过滤（本人/本部门可见）；
 * - 权限码不同：列表/日志 qtr:job:list、详情与运行中快照 qtr:job:query、
 *   启停 qtr:job:edit、执行一次与取消/终止 qtr:job:run。
 */
import { get, put } from '../utils/request'

/**
 * 分页查询 QTR 定时任务列表。
 * @param {object} query 查询条件（camelCase，全部可选）：
 *   taskName（模糊）/ taskKey（模糊）/ scheduleType（crontab/interval/one_off）/
 *   executionMode（thread/process）/ enabled（true/false）/ lastStatus /
 *   beginTime / endTime / pageNum / pageSize
 * @returns {Promise<object>} { code, msg, rows, total }，行字段见 JobModel
 */
export function listQtrJob(query = {}) {
  return get('/qtr/job/list', query)
}

/**
 * 查询 QTR 任务详情。
 * @param {number|string} taskId 任务ID
 * @returns {Promise<object>} 统一响应体，data 为单个任务对象（字段同列表行）
 */
export function getQtrJob(taskId) {
  return get(`/qtr/job/${taskId}`)
}

/**
 * 修改 QTR 任务启用状态（启动/停止定时调度，需 qtr:job:edit 权限）。
 * @param {number} taskId 任务ID
 * @param {boolean} enabled true=启动 false=停用
 * @returns {Promise<object>} 统一响应体
 */
export function changeQtrJobStatus(taskId, enabled) {
  return put('/qtr/job/changeStatus', { taskId, enabled })
}

/**
 * 立即执行一次 QTR 任务（手动触发，不改变调度配置，需 qtr:job:run 权限）。
 * @param {number} taskId 任务ID
 * @returns {Promise<object>} 统一响应体
 */
export function runQtrJob(taskId) {
  return put('/qtr/job/run', { taskId })
}

/**
 * 查询 QTR 任务运行态快照（运行中/待执行/待调度，需 qtr:job:query 权限）。
 * @returns {Promise<object>} 统一响应体，data 为数组，每项含
 *   celeryTaskId / taskId / taskName / taskKey / queueName / executionMode /
 *   executionModeLabel / triggerType / scheduleDesc / runtimeState
 *   (active=运行中 / reserved=待执行 / scheduled=待调度) / runtimeStateLabel /
 *   worker / startedAt / eta
 */
export function listQtrRunningJobs() {
  return get('/qtr/job/running')
}

/**
 * 取消 QTR 运行态任务（撤销尚未开始执行的任务，需 qtr:job:run 权限）。
 * @param {string} celeryTaskId Celery 任务ID
 * @returns {Promise<object>} 统一响应体
 */
export function cancelQtrRunningJob(celeryTaskId) {
  return put('/qtr/job/running/cancel', { celeryTaskId })
}

/**
 * 终止 QTR 运行态任务（尝试中断已在执行的任务，需 qtr:job:run 权限）。
 * @param {string} celeryTaskId Celery 任务ID
 * @returns {Promise<object>} 统一响应体
 */
export function terminateQtrRunningJob(celeryTaskId) {
  return put('/qtr/job/running/terminate', { celeryTaskId })
}

/**
 * 分页查询 QTR 任务执行日志（与任务列表同数据权限过滤）。
 * @param {object} query 查询条件（camelCase，全部可选）：
 *   taskId / taskName（模糊）/ status（success/failed/running/skipped）/
 *   triggerType（scheduler/manual/once）/ traceId / beginTime / endTime /
 *   pageNum / pageSize
 * @returns {Promise<object>} { code, msg, rows, total }，行字段见 JobLogModel
 */
export function listQtrJobLog(query = {}) {
  return get('/qtr/jobLog/list', query)
}
