import request from '@/utils/request'

// 大数据导数：创建作业（模板×变量矩阵展开后落库排队执行）
export function createBatchJob(data) {
  return request({ url: '/unidata/batch-jobs', method: 'post', data })
}

// 大数据导数：实例数预览（纯计算，表单实时提示「将执行 N 次」）
export function previewBatchJob(data) {
  return request({ url: '/unidata/batch-jobs/preview', method: 'post', data })
}

// 大数据导数：我的作业列表（最近 50 条，含进度计数）
export function listMyBatchJobs() {
  return request({ url: '/unidata/batch-jobs/mine', method: 'get' })
}

// 大数据导数：作业实例明细（可按状态/关键字过滤）
export function listBatchJobItems(jobId, query) {
  return request({ url: `/unidata/batch-jobs/${jobId}/items`, method: 'get', params: query })
}

// 大数据导数：取消作业（实例边界退出，已完成实例保留）
export function cancelBatchJob(jobId) {
  return request({ url: `/unidata/batch-jobs/${jobId}/cancel`, method: 'post' })
}

// 大数据导数：重试失败实例（成功实例跳过）
export function retryBatchJob(jobId) {
  return request({ url: `/unidata/batch-jobs/${jobId}/retry`, method: 'post' })
}

// 大数据导数：下载 local 渠道产物 ZIP（blob）
export function downloadBatchJob(jobId) {
  return request({ url: `/unidata/batch-jobs/${jobId}/download`, method: 'get', responseType: 'blob' })
}
