import request from '@/utils/request'

// 查询用例列表
export function list(query) {
  return request({
    url: '/hrm/report/list',
    method: 'get',
    params: query
  })
}


export function del(data) {
  return request({
    url: '/hrm/report',
    method: 'DELETE',
    data: data
  })
}

export function detail(detailId) {
  return request({
    url: `/hrm/report/${detailId}`,
    method: 'GET'
  })
}

export function errorSummary(reportId, query) {
  return request({
    url: `/hrm/report/${reportId}/errorSummary`,
    method: 'GET',
    params: query
  })
}

export function errorRecords(reportId, query) {
  return request({
    url: `/hrm/report/${reportId}/errorRecords`,
    method: 'GET',
    params: query
  })
}

export function countInfo(days) {
  return request({
    url: `/hrm/common/countInfo`,
    method: 'GET'
  })
}

export function downloadHtml(query) {
  return request({
    url: `/hrm/report/export/html`,
    method: 'GET',
    params: query,
    responseType: 'blob'
  })
}

export function downloadPdf(query) {
  return request({
    url: `/hrm/report/export/pdf`,
    method: 'GET',
    params: query,
    responseType: 'blob'
  })
}

// 停止指定报告的手动执行（报告页停止按钮）
// reportId 为雪花 BIGINT，超出 JS 安全整数时后端要求传字符串，统一按字符串传递
export function stopRun(reportId) {
  return request({
    url: '/hrm/runner/stop',
    method: 'post',
    data: { reportId: String(reportId) }
  })
}
