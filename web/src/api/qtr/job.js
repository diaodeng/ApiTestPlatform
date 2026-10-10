import request from '@/utils/request'

// 查询定时任务调度列表
export function listJob(query) {
  return request({
    url: '/qtr/job/list',
    method: 'get',
    params: query
  });
}

export function listSchdulerJob(query) {
  return request({
    url: '/qtr/job/schedulerList',
    method: 'get',
    params: query
  });
}

// 查询任务使用说明（任务 docstring 的 Markdown 原文）
export function getTaskDoc(taskKey) {
  return request({
    url: '/qtr/job/taskDoc',
    method: 'get',
    params: { taskKey }
  });
}

// 查询定时任务调度详细
export function getJob(jobId) {
  return request({
    url: '/qtr/job/' + jobId,
    method: 'get'
  })
}

// 新增定时任务调度
export function addJob(data) {
  return request({
    url: '/qtr/job',
    method: 'post',
    data: data
  })
}


// 停止进行中的任务
export function stopJob(data) {
  return request({
    url: '/qtr/job/stop',
    method: 'post',
    data: data
  })
}

// 修改定时任务调度
export function updateJob(data) {
  return request({
    url: '/qtr/job',
    method: 'put',
    data: data
  })
}

// 删除定时任务调度
export function delJob(jobId) {
  return request({
    url: '/qtr/job/' + jobId,
    method: 'delete'
  })
}

// 任务状态修改
export function changeJobStatus(taskId, enabled) {
  const data = {
    taskId,
    enabled
  }
  return request({
    url: '/qtr/job/changeStatus',
    method: 'put',
    data: data
  })
}


// 定时任务立即执行一次
export function runJob(taskId) {
  const data = {
    taskId
  }
  return request({
    url: '/qtr/job/run',
    method: 'put',
    data: data
  })
}

// 查询运行中的任务
export function listRunningJobs() {
  return request({
    url: '/qtr/job/running',
    method: 'get'
  })
}

// 取消运行中的任务（撤销未执行任务）
export function cancelRunningJob(celeryTaskId) {
  return request({
    url: '/qtr/job/running/cancel',
    method: 'put',
    data: { celeryTaskId }
  })
}

// 终止运行中的任务（尝试中断运行中任务）
export function terminateRunningJob(celeryTaskId) {
  return request({
    url: '/qtr/job/running/terminate',
    method: 'put',
    data: { celeryTaskId }
  })
}

// 检查进程模式 Celery Worker 是否在线
export function checkWorker() {
  return request({
    url: '/qtr/job/worker-check',
    method: 'get'
  })
}
