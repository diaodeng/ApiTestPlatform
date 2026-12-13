import i18n from '@/language/i18n'

// 纯 .js 模块无法使用 useI18n 组合式 API，统一走 i18n 全局实例取当前语言文案；
// label 用 getter 在访问时实时翻译，保证切换语言后无需刷新即可生效
const gt = (key) => i18n.global.t(key)

export const ticketStatusOptions = [
  { get label() { return gt('ticketPages.constants.status.pending') }, value: 'pending', type: 'info' },
  { get label() { return gt('ticketPages.constants.status.processing') }, value: 'processing', type: 'warning' },
  { get label() { return gt('ticketPages.constants.status.wait_user') }, value: 'wait_user', type: 'warning' },
  { get label() { return gt('ticketPages.constants.status.wait_dev') }, value: 'wait_dev', type: 'warning' },
  { get label() { return gt('ticketPages.constants.status.wait_release') }, value: 'wait_release', type: 'warning' },
  { get label() { return gt('ticketPages.constants.status.wait_verify') }, value: 'wait_verify', type: 'primary' },
  { get label() { return gt('ticketPages.constants.status.resolved') }, value: 'resolved', type: 'success' },
  { get label() { return gt('ticketPages.constants.status.closed') }, value: 'closed', type: 'success' },
  { get label() { return gt('ticketPages.constants.status.rejected') }, value: 'rejected', type: 'danger' },
  { get label() { return gt('ticketPages.constants.status.non_problem') }, value: 'non_problem', type: 'info' },
  { get label() { return gt('ticketPages.constants.status.design_as_expected') }, value: 'design_as_expected', type: 'info' },
  { get label() { return gt('ticketPages.constants.status.user_misoperation') }, value: 'user_misoperation', type: 'info' },
  { get label() { return gt('ticketPages.constants.status.duplicated') }, value: 'duplicated', type: 'info' }
]

export const priorityOptions = [
  { label: 'P0', value: 'P0' },
  { label: 'P1', value: 'P1' },
  { label: 'P2', value: 'P2' },
  { label: 'P3', value: 'P3' },
  { label: 'P4', value: 'P4' }
]

export const severityOptions = [
  { get label() { return gt('ticketPages.constants.severity.blocker') }, value: 'blocker' },
  { get label() { return gt('ticketPages.constants.severity.critical') }, value: 'critical' },
  { get label() { return gt('ticketPages.constants.severity.major') }, value: 'major' },
  { get label() { return gt('ticketPages.constants.severity.minor') }, value: 'minor' },
  { get label() { return gt('ticketPages.constants.severity.trivial') }, value: 'trivial' }
]

export const sourceOptions = [
  { get label() { return gt('ticketPages.constants.source.customer') }, value: 'customer' },
  { get label() { return gt('ticketPages.constants.source.support') }, value: 'support' },
  { get label() { return gt('ticketPages.constants.source.test') }, value: 'test' },
  { get label() { return gt('ticketPages.constants.source.monitor') }, value: 'monitor' },
  { get label() { return gt('ticketPages.constants.source.internal') }, value: 'internal' },
  // 同步链路写入的真实来源值：外部推送/远端拉取/多维表格拉取统一写 external_sync（见 ticket_sync_payload_service.build_upsert_payload）
  { get label() { return gt('ticketPages.constants.source.externalSync') }, value: 'external_sync' }
]

export const eventTypeOptions = [
  { get label() { return gt('ticketPages.constants.eventType.analysis') }, value: 'ANALYSIS' },
  { get label() { return gt('ticketPages.constants.eventType.rca') }, value: 'RCA' },
  { get label() { return gt('ticketPages.constants.eventType.reproduced') }, value: 'REPRODUCED' },
  { get label() { return gt('ticketPages.constants.eventType.logAnalysis') }, value: 'LOG_ANALYSIS' },
  { get label() { return gt('ticketPages.constants.eventType.dbCheck') }, value: 'DB_CHECK' },
  { get label() { return gt('ticketPages.constants.eventType.fixApplied') }, value: 'FIX_APPLIED' },
  { get label() { return gt('ticketPages.constants.eventType.deployed') }, value: 'DEPLOYED' },
  { get label() { return gt('ticketPages.constants.eventType.verified') }, value: 'VERIFIED' }
]

export const logPullStatusOptions = [
  { get label() { return gt('ticketPages.logPull.status.created') }, value: 'created', type: 'info' },
  { get label() { return gt('ticketPages.logPull.status.submitting') }, value: 'submitting', type: 'warning' },
  { get label() { return gt('ticketPages.logPull.status.polling') }, value: 'polling', type: 'warning' },
  { get label() { return gt('ticketPages.logPull.status.downloading') }, value: 'downloading', type: 'warning' },
  { get label() { return gt('ticketPages.logPull.status.processing') }, value: 'processing', type: 'primary' },
  { get label() { return gt('ticketPages.logPull.status.success') }, value: 'success', type: 'success' },
  { get label() { return gt('ticketPages.logPull.status.failed') }, value: 'failed', type: 'danger' },
  { get label() { return gt('ticketPages.logPull.status.exception') }, value: 'exception', type: 'danger' },
  { get label() { return gt('ticketPages.logPull.status.cancelled') }, value: 'cancelled', type: 'info' }
]

export const logPullDataTypeOptions = [
  { get label() { return gt('ticketPages.logPull.dataType.log') }, value: 1 },
  { get label() { return gt('ticketPages.logPull.dataType.db') }, value: 2 }
]

export const logPullStorageModeOptions = [
  { get label() { return gt('ticketPages.logPull.storageMode.local') }, value: 'local' },
  { get label() { return gt('ticketPages.logPull.storageMode.ftp') }, value: 'ftp' }
]

export const ticketProcessStatusOptions = [
  { get label() { return gt('ticketPages.constants.processStatus.no_log_pull') }, value: 'no_log_pull' },
  { get label() { return gt('ticketPages.constants.processStatus.log_pull_created') }, value: 'log_pull_created' },
  { get label() { return gt('ticketPages.constants.processStatus.log_pull_running') }, value: 'log_pull_running' },
  { get label() { return gt('ticketPages.constants.processStatus.log_pull_submitting') }, value: 'log_pull_submitting' },
  { get label() { return gt('ticketPages.constants.processStatus.log_pull_polling') }, value: 'log_pull_polling' },
  { get label() { return gt('ticketPages.constants.processStatus.log_pull_downloading') }, value: 'log_pull_downloading' },
  { get label() { return gt('ticketPages.constants.processStatus.log_pull_processing') }, value: 'log_pull_processing' },
  { get label() { return gt('ticketPages.constants.processStatus.log_pull_success') }, value: 'log_pull_success' },
  { get label() { return gt('ticketPages.constants.processStatus.log_pull_failed') }, value: 'log_pull_failed' },
  { get label() { return gt('ticketPages.constants.processStatus.ai_not_analyzed') }, value: 'ai_not_analyzed' },
  { get label() { return gt('ticketPages.constants.processStatus.ai_running') }, value: 'ai_running' },
  { get label() { return gt('ticketPages.constants.processStatus.ai_pending_recovery') }, value: 'ai_pending_recovery' },
  { get label() { return gt('ticketPages.constants.processStatus.ai_success') }, value: 'ai_success' },
  { get label() { return gt('ticketPages.constants.processStatus.ai_failed') }, value: 'ai_failed' }
]

export function getOptionLabel(options, value) {
  return options.find(item => item.value === value)?.label || value || '-'
}

/**
 * 自动日志拉取触发场景选项，用于"拉取人"列 tooltip 展示。
 */
export const logPullSourceSceneOptions = [
  { get label() { return gt('ticketPages.constants.source.externalSync') }, value: 'external_sync' },
  { get label() { return gt('ticketPages.constants.scene.remote_pull') }, value: 'remote_pull' },
  { get label() { return gt('ticketPages.constants.scene.bitable_pull') }, value: 'bitable_pull' },
  { get label() { return gt('ticketPages.constants.scene.manual_create') }, value: 'manual_create' }
]

/**
 * 获取自动拉取场景的展示标签（跟随界面语言）。
 * @param {string} value 场景编码（external_sync 等）
 * @returns {string} 展示标签，未知或为空时返回原值或"未知场景"
 */
export function getLogPullSourceSceneLabel(value) {
  if (!value) return gt('ticketPages.constants.unknownScene')
  return logPullSourceSceneOptions.find(item => item.value === value)?.label || value
}

export function getStatusTagType(value) {
  return ticketStatusOptions.find(item => item.value === value)?.type || 'info'
}

export function getLogPullStatusTagType(value) {
  return logPullStatusOptions.find(item => item.value === value)?.type || 'info'
}

/**
 * 解析工单的外部详情链接。
 *
 * 多级兜底取值，与后端 `_decorate_ticket_item` 的同步摘要兜底互补：
 * ticketUrl（含后端装饰后的兜底值）→ syncSummary → extraData.externalSync.source。
 * @param {object} ticketRow 工单行数据（兼容 camelCase / snake_case）
 * @returns {string} 外部链接，无链接时返回空字符串
 */
export function resolveTicketDetailUrl(ticketRow) {
  const row = ticketRow || {}
  const syncSummary = row.syncSummary || row.sync_summary || {}
  const extraData = row.extraData || row.extra_data || {}
  const externalSync = extraData.externalSync || extraData.external_sync || {}
  const source = externalSync.source || {}
  const value = String(
    row.ticketUrl
      || row.ticket_url
      || row.url
      || syncSummary.ticketUrl
      || syncSummary.ticket_url
      || syncSummary.sourceRecordUrl
      || syncSummary.source_record_url
      || source.ticketUrl
      || source.ticket_url
      || source.recordUrl
      || source.record_url
      || ''
  ).trim()
  return value || ''
}
