/**
 * 工单同步手动操作 API（web 端同步配置页「操作」页签同源接口）。
 * 后端接口：server/modules/ticket/controller/ticket_sync_controller.py
 * 请求体均为 JSON camelCase（后端 VO alias_generator=to_camel）。
 * 权限：读/预览类 ticket:sync:config:list；执行类 ticket:sync:config:edit。
 */
import { get, post } from '../utils/request'

/**
 * 按人催办预览（统计指定用户的超时工单，不发送消息）。
 * @param {object} data { userId?, email? } 二者至少填一个
 * @returns {Promise<object>} data: { dataSource, thresholdMinutes, totalRecordCount,
 *   overdueRecordCount, personCount, people: [{ email, personName?, nickName?,
 *   overdueCount, rows: [{ ticketNo, title, status, createdAt, overdueMinutes,
 *   detailUrl, recordId }] }] }
 *   配置缺失时 data: { skipped: true, skipReason, configErrors }
 */
export function previewPersonReminder(data) {
  return post('/ticket/sync/notify/person/preview', data)
}

/**
 * 按人催办执行（按 personReminder 配置的渠道发送提醒；userId/email 均留空为全量执行）。
 * @param {object} data { userId?, email? }
 * @returns {Promise<object>} data: { triggerSource, skipped?, skipReason?, sendMode,
 *   personCount, sentPeople, sentPushCount, sentPrivateCount, skippedPeople,
 *   skippedPrivateCount, statSummary, personResults: [{ personName, email,
 *   overdueCount, pushSuccessCount, privateSuccessCount, atOpenId }] }
 */
export function runPersonReminder(data) {
  return post('/ticket/sync/notify/person/run', data)
}

/**
 * 手动执行工单汇总统计通知。
 * @param {object} data { startTime?, endTime? } 'YYYY-MM-DD HH:mm:ss'，可选但 start 不得晚于 end
 * @returns {Promise<object>} data: { triggerSource, skipped?, skipReason?,
 *   pushSuccessCount, statSummary: { totalCount, ... } }
 */
export function runSummaryReport(data) {
  return post('/ticket/sync/notify/summary/run', data)
}

/**
 * 手动执行自定义统计方案。
 * @param {object} data { profileCodes?: string[]（空=全部启用方案）,
 *   startTime?, endTime?（可选但必须成对）, send?: boolean（默认 true，false=仅统计不发送） }
 * @returns {Promise<object>} data 为数组：[{ profileCode, profileLabel, totalCount,
 *   unmatchedCount, groups: [{ code, label, count }], topTickets, executedAt }]
 */
export function runCustomStatistics(data) {
  return post('/ticket/sync/custom-statistics/run', data)
}

/**
 * 查询工单同步自动化配置全量（读 customStatisticsProfiles 供统计方案下拉）。
 * 需要 ticket:sync:config:list 权限；失败时统计方案下拉降级为手输方案编码。
 * @returns {Promise<object>} data 为配置对象，含 customStatisticsProfiles 等字段
 */
export function getSyncAutomationConfig() {
  return get('/ticket/sync/automation')
}

/**
 * 按工单号手动发送群消息。
 * @param {object} data { ticketNo（必填）, forcePush?: boolean, pushIds?, messageTemplate? }
 * @returns {Promise<object>} data: { skipped?, skipReason?, scene, ticketNo,
 *   alreadySent?, forcePush, pushSuccessCount, chatSuccessCount }
 */
export function sendGroupPushByTicket(data) {
  return post('/ticket/sync/notify/group/send-by-ticket', data)
}

/**
 * 按工单号手动补跑同步自动化。
 * @param {object} data { ticketNo（必填）, source: 'bitable'（查多维表格重放）| 'database'（本地快照重放后处理） }
 * @returns {Promise<object>} data: { ticketNo, source, recordId? }
 */
export function runManualAutomation(data) {
  return post('/ticket/sync/automation/manual-run', data)
}

/**
 * 查询自动分类未归类统计。
 * @returns {Promise<object>} data: { totalCount, categorizedCount, uncategorizedCount, uncategorizedRatio }
 */
export function getAutoCategoryStats() {
  return get('/ticket/sync/auto-category/stats')
}

/**
 * 按当前配置批量重归类工单（策略：ai/regex/external_mapping）。
 * @param {object} data { ticketNos?: string[]（指定工单号，优先）, strategy: string,
 *   aiPromptCode?: string（仅 ai 策略）, onlyUncategorized?: boolean, allTickets?: boolean,
 *   forceReclassify?: boolean, pageNum?: number, pageSize?: number(1-500),
 *   regexRules?: Array<{ pattern, category, flags? }>?（仅 regex 策略） }
 * @returns {Promise<object>} data: { total, selectedCount, successCount, skippedCount,
 *   failedCount, strategy, details }
 */
export function reclassifyAutoCategory(data) {
  return post('/ticket/sync/auto-category/reclassify', data)
}

/**
 * 查询 AI 提示词模板选项（自动分类 ai 策略的提示词下拉）。
 * @param {string} [templateCategory] 逗号分隔的模板分类，默认覆盖工单分类常用分类
 * @returns {Promise<object>} data: [{ templateCode, promptCode, templateName, promptName }]
 */
export function listAiPromptOptions(templateCategory = 'translate,knowledge,classification,analysis,common') {
  return get('/system/aiprompt/options', { template_category: templateCategory, enabled_only: true })
}
