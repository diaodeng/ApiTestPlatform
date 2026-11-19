import request from '@/utils/request'

function sanitizeQueryParams(query) {
  return Object.fromEntries(
    Object.entries(query || {}).filter(
      ([, value]) => value !== undefined && value !== null && value !== ''
    )
  )
}

// 查询 AI 执行审计列表
export function listAiTaskExecution(query) {
  return request({
    url: '/system/aitaskexecution/list',
    method: 'get',
    params: sanitizeQueryParams(query),
  })
}

// 查询 AI 执行审计详情
export function getAiTaskExecution(executionId) {
  return request({
    url: `/system/aitaskexecution/${executionId}`,
    method: 'get',
  })
}

// 查询一次AI分析的调用链明细（MCP工具调用等，按时间升序）
export function getAiCallRecords(executionId) {
  return request({
    url: `/system/aitaskexecution/${executionId}/call-records`,
    method: 'get',
  })
}

// 按MCP工具聚合统计（全局或工单维度）
export function getAiToolCallStats(ticketId) {
  return request({
    url: '/system/aitaskexecution/tool-call-stats',
    method: 'get',
    params: sanitizeQueryParams({ ticketId }),
  })
}

// 按模型聚合LLM逐轮请求统计（全局或工单维度）
export function getAiModelTurnStats(ticketId) {
  return request({
    url: '/system/aitaskexecution/model-turn-stats',
    method: 'get',
    params: sanitizeQueryParams({ ticketId }),
  })
}
