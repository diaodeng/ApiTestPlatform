/**
 * 工单相关 API。
 * 后端接口：server/modules/ticket/controller/ticket_crud_controller.py
 * 所有接口要求 Bearer token，返回统一结构 { code, msg, data? / rows?, total? }。
 * 列表查询参数为 camelCase（后端 TicketQueryModel alias_generator=to_camel）。
 */
import { get, post, request } from '../utils/request'

/**
 * 分页查询工单列表。
 * @param {object} query 查询条件（camelCase），常用：
 *   pageNum / pageSize / status / processStatus / internalPriority /
 *   keyword / currentAssigneeName / sortField / sortOrder
 * @returns {Promise<object>} { code, msg, rows, total }
 */
export function listTicket(query = {}) {
  return get('/ticket/list', query)
}

/**
 * 查询工单详情（含协同消息、快照、相似工单）。
 * 详情接口后端 bundle 逻辑较重，慢库环境下耗时显著，超时单独放宽到 120 秒。
 * @param {number|string} ticketId 工单ID（后端 BIGINT，保持字符串传递防精度丢失）
 * @returns {Promise<object>} 统一响应体，data 为详情
 */
export function getTicketDetail(ticketId) {
  return request({ url: `/ticket/${ticketId}`, method: 'GET', timeout: 120000 })
}

/**
 * 转派工单。
 * @param {number|string} ticketId 工单ID
 * @param {object} data { toUserId?, toUserName?, reason? }
 * @returns {Promise<object>} 统一响应体
 */
export function assignTicket(ticketId, data) {
  return post(`/ticket/${ticketId}/assign`, data)
}

/**
 * 流转工单状态。
 * @param {number|string} ticketId 工单ID
 * @param {object} data { toStatus, comment?, rootCause? }
 * @returns {Promise<object>} 统一响应体
 */
export function changeTicketStatus(ticketId, data) {
  return post(`/ticket/${ticketId}/status`, data)
}

/**
 * 查询工单评论列表。
 * @param {number|string} ticketId 工单ID
 * @returns {Promise<object>} 统一响应体，data 为评论数组
 */
export function getTicketComments(ticketId) {
  return get(`/ticket/${ticketId}/comments`)
}

/**
 * 新增工单评论。
 * @param {number|string} ticketId 工单ID
 * @param {object} data 评论内容（后端 TicketCommentCreateModel：content / isInternal）
 * @returns {Promise<object>} 统一响应体
 */
export function addTicketComment(ticketId, data) {
  return post(`/ticket/${ticketId}/comments`, data)
}

/**
 * 获取工单工作流配置（动态状态节点 + 流转规则）。
 * 状态节点含 code/name/orderNum，用于列表筛选与状态标签文案；
 * 权限不足时返回失败，调用方应兜底使用本地默认状态枚举。
 * @returns {Promise<object>} 统一响应体，data: { statuses, transitions }
 */
export function getTicketWorkflow() {
  return get('/ticket/workflow/config')
}

/**
 * 查询工单轻量概览（web 端同款提速接口，不触发日志/AI/向量重逻辑）。
 * data 含基本信息 + latestLogPull / latestAiAnalysis / aiTokenSummary 等摘要。
 * @param {number|string} ticketId 工单ID
 * @returns {Promise<object>} 统一响应体
 */
export function getTicketSummary(ticketId) {
  return get(`/ticket/${ticketId}/summary`)
}

/**
 * 分页查询工单日志拉取记录。
 * @param {number|string} ticketId 工单ID
 * @param {object} [query] 分页参数 pageNum/pageSize
 * @returns {Promise<object>} { code, rows, total }，行含 id/status/statusDesc/vendorId/storeId/posNo 等
 */
export function listTicketLogPulls(ticketId, query = {}) {
  return get('/ticket/log-pulls-by-ticket', { ticketId, ...query })
}

/**
 * 提交工单日志拉取申请。
 * @param {number|string} ticketId 工单ID
 * @param {object} data 后端 TicketLogPullCreateModel（camelCase）：vendorId/storeId/posNo 必填，
 *   environment/commandDataType/modifyTime/path/autoAiEnabled 等可选
 * @returns {Promise<object>} 统一响应体
 */
export function addTicketLogPull(ticketId, data) {
  return post(`/ticket/${ticketId}/log-pulls`, data)
}

/**
 * 分页查询工单 AI 分析任务列表。
 * @param {number|string} ticketId 工单ID
 * @param {object} [query] 分页参数 pageNum/pageSize
 * @returns {Promise<object>} { code, rows, total }，行含 id/status/statusDesc/executor/createTime 等
 */
export function listTicketAiAnalysisTasks(ticketId, query = {}) {
  return get(`/ticket/${ticketId}/ai-analysis/tasks`, query)
}

/**
 * 提交工单 AI 分析任务。
 * @param {number|string} ticketId 工单ID
 * @param {object} [data] 后端 TicketAiAnalysisRequestModel，全部可选：
 *   agentCode/aiProviderCode/aiModelName/forceRefresh/logAnalysisMode/extraInstruction 等
 * @returns {Promise<object>} 统一响应体
 */
export function addTicketAiAnalysis(ticketId, data = {}) {
  return post(`/ticket/${ticketId}/ai-analysis`, data)
}

/**
 * 手动触发工单描述翻译。
 * 后端同步调用翻译服务并回写 extra_data.ai_translation，需要 ticket:ticket:edit 权限。
 * @param {number|string} ticketId 工单ID
 * @returns {Promise<object>} 统一响应体
 */
export function translateTicketDescription(ticketId) {
  return post(`/ticket/${ticketId}/translate-description`)
}
