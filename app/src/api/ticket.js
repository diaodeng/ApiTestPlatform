/**
 * 工单相关 API。
 * 后端接口：server/modules/ticket/controller/ticket_crud_controller.py
 * 所有接口要求 Bearer token，返回统一结构 { code, msg, data? / rows?, total? }。
 * 列表查询参数为 camelCase（后端 TicketQueryModel alias_generator=to_camel）。
 */
import { get, post, request, uploadFile } from '../utils/request'
import { getServerUrl, getToken } from '../utils/storage'

/**
 * 分页查询工单列表。
 * @param {object} query 查询条件（camelCase），常用：
 *   pageNum / pageSize / status(es) / processStatus(es) / internalPriorities /
 *   projectIds / moduleCodes / ticketNo（外部工单号，模糊） /
 *   currentAssigneeId 或 currentAssigneeName（下拉命中按ID精确，否则按姓名模糊）/
 *   reporterId 或 reporterName / internalOwnerId 或 internalOwnerName /
 *   submitBeginTime / submitEndTime（提交时间范围）/
 *   keyword（匹配工单编号、标题、描述、根因、方案）/ sortField / sortOrder
 * @returns {Promise<object>} { code, msg, rows, total }
 */
export function listTicket(query = {}) {
  return get('/ticket/list', query)
}

/**
 * 查询人员选项（当前处理人/提单人/内部负责人筛选下拉数据源）。
 * 后端按用户名/昵称/手机号模糊匹配 keyword。
 * 注意：接口要求 ticket:ticket:assign 或 ticket:workflow:edit 权限；
 * 无权限调用会 403，调用方应捕获并降级为手输姓名模糊搜索（allow-create 语义）。
 * @param {string} [keyword] 搜索关键字
 * @param {number} [limit=100] 返回条数，上限 100
 * @returns {Promise<object>} data: [{ userId, userName, nickName, phonenumber, label }]
 */
export function listTicketUserOptions(keyword = '', limit = 100) {
  return get('/ticket/users/options', { keyword, limit })
}

/**
 * 查询项目选项（列表筛选下拉数据源，数据源为 hrm_project 表）。
 * @returns {Promise<object>} data: [{ projectId, projectName, label }]
 */
export function listTicketProjectOptions() {
  return get('/ticket/projects/options')
}

/**
 * 查询模块选项（列表筛选下拉数据源，可选按项目过滤）。
 * 行含模块ID、名称、业务码 moduleCode；模块Code筛选项由前端按 moduleCode 去重派生。
 * @returns {Promise<object>} data: [{ moduleId, moduleName, moduleCode, ... }]
 */
export function listTicketModuleOptions() {
  return get('/ticket/modules/options')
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
 * 查询工单附件分组（多维表格附件字段，fileToken 结构）。
 * 权限 ticket:ticket:query；响应 data.attachments 形如 { 来源字段: [{fileToken,name,size,type}] }。
 * @param {number|string} ticketId 工单ID
 * @returns {Promise<object>} 统一响应体
 */
export function getTicketAttachments(ticketId) {
  return get(`/ticket/${ticketId}/attachments`)
}

/**
 * 构建媒体直链公共地址：服务器地址去尾斜杠 + 拼当前登录 token 到 query。
 * App 内媒体走原生组件/下载器请求，无法自定义请求头，与 web 端同方案：
 * 后端鉴权在无 Authorization 头时回退读 query 参数 authorization（同一套 JWT 校验链）。
 * path 可能已带 query（如 ?mediaIndex=0），此时用 & 追加，避免双 ? 导致后端解析不到 token
 * （web 端 2026-10-14 双问号缺陷同款问题，App 侧直接规避）。
 * @param {string} path 接口路径（可含 query）
 * @returns {string} 完整媒体直链地址
 */
export function buildTicketMediaUrl(path) {
  const base = getServerUrl()
  const token = getToken()
  if (!token) return `${base}${path}`
  const separator = path.includes('?') ? '&' : '?'
  return `${base}${path}${separator}authorization=${encodeURIComponent(token)}`
}

/**
 * 构建工单附件临时下载直链（后端 302 跳转飞书临时链接）。
 * @param {number|string} ticketId 工单ID
 * @param {string} fileToken 附件 fileToken
 * @returns {string} 直链地址（带 query token）
 */
export function buildTicketAttachmentUrl(ticketId, fileToken) {
  return buildTicketMediaUrl(`/ticket/${ticketId}/attachments/${fileToken}/url`)
}

/**
 * 构建评论媒体（群消息图片/文件）直链；mediaIndex 用于 post 富文本多内嵌媒体选择。
 * @param {number|string} commentId 评论ID
 * @param {number} [mediaIndex] 多内嵌媒体序号
 * @returns {string} 直链地址（带 query token）
 */
export function buildTicketCommentMediaUrl(commentId, mediaIndex) {
  const path = mediaIndex !== undefined
    ? `/ticket/comments/${commentId}/media/url?mediaIndex=${mediaIndex}`
    : `/ticket/comments/${commentId}/media/url`
  return buildTicketMediaUrl(path)
}

/**
 * 新增工单评论。
 * @param {number|string} ticketId 工单ID
 * @param {object} data 评论内容（后端 TicketCommentCreateModel：content / isInternal，
 *   发图时附 attachments.comment_images=[{image_key}]）
 * @returns {Promise<object>} 统一响应体
 */
export function addTicketComment(ticketId, data) {
  return post(`/ticket/${ticketId}/comments`, data)
}

/**
 * 上传评论图片（评论弹层选图后即时转传飞书换 image_key，平台不落地文件）。
 * @param {string} filePath 本地图片临时路径（uni.chooseImage 返回）
 * @returns {Promise<object>} 统一响应体，data 为 { imageKey: 'img_v3_...' }
 */
export function uploadTicketCommentImage(filePath) {
  return uploadFile({ url: '/ticket/comments/image', filePath, name: 'file' })
}

/**
 * 上传评论文件（评论弹层选文件后即时转传飞书换 file_key，平台不落地文件）。
 * 任意类型文件（csv/excel/word/pdf/txt/zip 等），单文件 ≤30MB、文件名不能为空；
 * 类型/大小应先在本地预校验（避免不支持的文件白传飞书），与 web 端同规则。
 * @param {string} filePath 本地文件路径（uni.chooseFile/chooseMessageFile 等返回）
 * @returns {Promise<object>} 统一响应体，data 为 { fileKey, fileName, fileType }
 */
export function uploadTicketCommentFile(filePath) {
  return uploadFile({ url: '/ticket/comments/file', filePath, name: 'file', timeout: 120000 })
}

/**
 * 群成员本地缓存模糊搜索（评论 @ 人下拉数据源，与 web 端同接口）。
 * 匹配口径：姓名包含、邮箱包含、拼音全拼前缀、拼音首字母前缀，命中任一即返回。
 * 权限 ticket:sync:config:list；数据来自飞书群成员同步定时任务，未同步时返回空列表。
 * @param {string} keyword 搜索关键字
 * @param {object} [options] 可选项
 * @param {number} [options.limit=20] 返回条数上限（最大 100）
 * @param {number|string} [options.ticketId] 工单ID；提供时每个成员附加 inAnchorChat
 *   标识（是否在该工单最新锚点群，null=无锚点），供 @ 候选展示"不在本群"提示
 * @returns {Promise<object>} 统一响应体，data.rows 为成员数组（name/email/chats/inAnchorChat 等）
 */
export function searchTicketGroupMembers(keyword, options = {}) {
  const limit = options.limit === undefined ? 20 : options.limit
  let url = `/ticket/sync/group-members/search?keyword=${encodeURIComponent(String(keyword || ''))}&limit=${limit}`
  if (options.ticketId !== undefined && options.ticketId !== null && options.ticketId !== '') {
    url += `&ticketId=${encodeURIComponent(String(options.ticketId))}`
  }
  return get(url)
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
 * 从对象中按候选键顺序取第一个非空值（空串视为空）。
 * 兼容 camelCase / snake_case 双键名的取值场景。
 * @param {Array<*>} candidates 候选值列表
 * @returns {*|undefined} 第一个非空值，全部为空时返回 undefined
 */
export function pickFirstFilled(candidates = []) {
  for (const candidate of candidates) {
    if (candidate === null || candidate === undefined) continue
    if (typeof candidate === 'string' && !candidate.trim()) continue
    return candidate
  }
  return undefined
}

/**
 * 按需查询工单最近协同消息（web 端同款轻量分页接口，只查消息表，亚秒级返回）。
 * @param {number|string} ticketId 工单ID
 * @param {number} [limit=20] 返回最近消息数量，最大 100
 * @returns {Promise<object>} 统一响应体，data: { items, limit, hasMore }
 */
export function getTicketMessagesPage(ticketId, limit = 20) {
  return get(`/ticket/${ticketId}/messages/page`, { limit })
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
 * 查询工单相似工单（web 端同款接口，内容相似 + 处理案例相似一次返回）。
 * 响应 data: { status, message, items, symptomTickets, caseTickets }，
 * symptomTickets/caseTickets 条目含 ticketId(字符串)/ticketNo/title/score/status/moduleName/
 * matchReasons/conflicts/ticketUrl/caseStatus/rootCause 等投影字段。
 * @param {number|string} ticketId 工单ID（后端 BIGINT，保持字符串传递防精度丢失）
 * @param {number} [limit=5] 返回候选数量，最大 100
 * @returns {Promise<object>} 统一响应体
 */
export function getTicketSimilarTickets(ticketId, limit = 5) {
  return get(`/ticket/${ticketId}/similar-tickets`, { limit })
}

/**
 * 准备工单日志查看目录（解压已下载的日志压缩包；未下载时后端先远程下载再解压，耗时较长）。
 * 后端 TicketLogPrepareRequestModel（alias to_camel，camelCase 可解析）。
 * @param {number|string} ticketId 工单ID
 * @param {number|string} recordId 日志拉取记录ID
 * @returns {Promise<object>} 统一响应体，data: { prepared, fileCount, message, ... }
 */
export function prepareTicketLogs(ticketId, recordId) {
  return request({ url: '/ticket/logs/prepare', method: 'POST', data: { ticketId, recordId }, timeout: 180000 })
}

/**
 * 查询工单日志准备阶段的远程下载进度（GET 查询参数为后端显式声明的 snake_case）。
 * data: { stage, downloading, percentage, downloaded, total, source, message }。
 * @param {number|string} ticketId 工单ID
 * @param {number|string} recordId 日志拉取记录ID
 * @returns {Promise<object>} 统一响应体
 */
export function getTicketLogPrepareProgress(ticketId, recordId) {
  return get('/ticket/logs/prepare-progress', { ticket_id: ticketId, record_id: recordId })
}

/**
 * 查询工单已准备日志文件列表（GET 查询参数为 snake_case）。
 * data: [{ file, size, modifiedAt }]
 * @param {number|string} ticketId 工单ID
 * @param {number|string} recordId 日志拉取记录ID
 * @returns {Promise<object>} 统一响应体
 */
export function listTicketLogFiles(ticketId, recordId) {
  return get('/ticket/logs/files', { ticket_id: ticketId, record_id: recordId })
}

/**
 * 搜索工单日志关键字（POST body camelCase，后端 TicketLogSearchRequestModel 可解析）。
 * data: { ticketId, recordId, keywords, keyword?, searchMode, file?, contextBefore, contextAfter, limit, withContext }
 * 响应 data 为命中列表：[{ file, line, content, contentTruncated, matchedKeywords, context }]
 * @param {object} data 搜索请求
 * @returns {Promise<object>} 统一响应体
 */
export function searchTicketLogs(data) {
  return request({ url: '/ticket/logs/search', method: 'POST', data, timeout: 60000 })
}

/**
 * 获取日志命中上下文（GET 查询参数为 snake_case）。
 * data: { file, line, start, end, hasPrev, hasNext, totalLines, lines: [{ file, line, content }] }
 * @param {object} params { ticket_id, record_id, file, line, before, after }
 * @returns {Promise<object>} 统一响应体
 */
export function getTicketLogContext(params) {
  return get('/ticket/logs/context', params)
}

/**
 * 提取工单日志异常摘要（POST body camelCase）。
 * data: { ticketId, total, items: {异常内容: 次数}, samples: [命中项] }
 * @param {object} data { ticketId, recordId, limit }
 * @returns {Promise<object>} 统一响应体
 */
export function getTicketLogErrors(data) {
  return request({ url: '/ticket/logs/errors', method: 'POST', data, timeout: 60000 })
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

/**
 * 查询项目商家映射选项（项目 → 日志拉取 vendorId）。
 * 用于发起日志拉取时按工单所属项目预填商家编号（web 端同款兜底）。
 * @returns {Promise<object>} 统一响应体，data: [{ projectId, venderNo, ... }]
 */
export function listProjectVendorMapOptions() {
  return get('/ticket/log-pull/project-vendor-maps/options')
}

/**
 * 查询日志拉取商家/门店联动选项。
 * @param {string} venderNo 商户编号（必传时只返回该商户门店）
 * @param {string} [environment] 环境分组 key（如 PROD），传入后只返回该环境门店
 * @returns {Promise<object>} data: { environments, vendors, stores, parameterExamples }
 *   store 行含 storeId(org_no)/storeCode/sapOrgNo/storeName
 */
export function getLogPullVendorStoreOptions(venderNo, environment) {
  const query = { vender_no: venderNo }
  if (environment) query.environment = environment
  return get('/ticket/log-pull/vendor-store-options', query)
}

/**
 * 查询 AI Provider 选项（工单分析执行器用途）。
 * @returns {Promise<object>} data: [{ providerCode, providerName, preferredAgentCode, defaultModel, ... }]
 */
export function listAiProviderOptions() {
  return get('/system/aiprovider/options', { usage: 'ticket_analysis_worker' })
}

/**
 * 查询 Agent 列表（qtr 平台）。
 * isPage=false 时数据在响应 data 字段（web 端 useOptions 同款读取方式）。
 * @returns {Promise<object>} data: [{ agentCode, agentName, ... }]
 */
export function listAgentAll() {
  return get('/qtr/agent/list', { isPage: false })
}

/**
 * 按 Provider 编码查询已启用模型下拉选项（工单分析选模型用）。
 * @param {string} providerCode Provider 编码
 * @returns {Promise<object>} data: [{ modelId, displayName }]
 */
export function listAiProviderModelOptions(providerCode) {
  return get(`/system/aiprovider/options/${providerCode}/models`)
}

/**
 * 查询工单统计枚举选项（工单类型/根因分类/解决方式/关闭结果/细分问题，统计分布行名称翻译用）。
 * 后端：modules/ticket/controller/ticket_config_controller.py（/ticket/stat-classification/options），
 * 权限 ticket:ticket:list。
 * @returns {Promise<object>} data: { issueTypes, rootCauseTypes, solutionTypes,
 *   resolutions, problemPatterns }，各为数组 [{ value, label }]（后端原始字段 code/name 已由 web 端同款归一化）
 */
export function getTicketStatClassificationOptions() {
  return get('/ticket/stat-classification/options')
}

/**
 * 查询工单统计页默认时间配置（后端维护的默认统计时间范围）。
 * @returns {Promise<object>} data: { rangeLabel, defaultRange: { beginTime, endTime }, config }
 */
export function getTicketStatisticsTimeConfig() {
  return get('/ticket/statistics/time-config')
}

/**
 * 查询工单统计概览（总量/新增/处理率 + 状态/模块/人员/分类/根因等分布计数）。
 * 权限 ticket:statistics:list。
 * @param {object} query 查询条件（camelCase）：beginTime?/endTime?(提交时间范围)/
 *   statisticsMode?('realtime'|'snapshot')/projectIds?/moduleIds?/moduleCodes?/
 *   issueTypeIds?(逗号分隔)/automationScopeOnly?(bool，默认 true)
 * @returns {Promise<object>} data: { total, avgProcessSeconds, newCount, processedInNewCount,
 *   processRate, statusCounts, moduleCounts, assigneeCounts, categoryCounts, rootCauseCounts,
 *   transitionCounts, sourceCounts, priorityCounts, issueTypeCounts, rootCauseTypeCounts,
 *   solutionTypeCounts, resolutionCounts, problemPatternCounts, ... }
 */
export function getTicketStatistics(query = {}) {
  return get('/ticket/statistics/overview', query)
}

/**
 * 查询工单趋势统计（按日/周/月分桶的新增、关闭、存量与分类趋势）。
 * 权限 ticket:statistics:list。
 * @param {object} query 查询条件：getTicketStatistics 同款 + granularity?('day'|'week'|'month')/
 *   weekBucketMode?('calendar_week'|'business_week')/problemPatternCodes?/metricCodes?
 * @returns {Promise<object>} data: { granularity, series: [{ bucket, newCount, firstRespondedCount,
 *   processedCount, processedInNewCount, processRate, resolvedCount, closedCount, netIncrease,
 *   unprocessedBacklog, openBacklog, moduleCounts, issueTypeCounts, problemPatternCounts, ... }],
 *   customMetrics? }
 */
export function getTicketStatisticsTrend(query = {}) {
  return get('/ticket/statistics/trend', query)
}
