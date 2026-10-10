/**
 * 工单外部（飞书）详情链接工具。
 * 链接解析顺序与 web 端 resolveTicketDetailUrl 保持一致：
 * 顶层 ticketUrl/url → syncSummary → extraData.externalSync.source。
 * 供工单详情页与相似工单面板等场景共用。
 */

/**
 * 从工单行/相似候选对象解析外部工单详情链接。
 * 兼容 camelCase / snake_case 双键名取值。
 * @param {object} row 工单行、详情数据或相似候选
 * @returns {string} 外部链接，未解析到时返回空字符串
 */
export function resolveExternalTicketUrl(row) {
  const data = row || {}
  const syncSummary = data.syncSummary || data.sync_summary || {}
  const extra = data.extraData || data.extra_data || {}
  const externalSync = extra.externalSync || extra.external_sync || {}
  const source = externalSync.source || {}
  return String(
    data.ticketUrl ||
      data.ticket_url ||
      data.url ||
      syncSummary.ticketUrl ||
      syncSummary.ticket_url ||
      syncSummary.sourceRecordUrl ||
      syncSummary.source_record_url ||
      source.ticketUrl ||
      source.ticket_url ||
      source.recordUrl ||
      source.record_url ||
      ''
  ).trim()
}

/**
 * 打开外部链接：App 用 plus.runtime，H5 新窗口，
 * 小程序等不支持环境降级为复制到剪贴板并提示。
 * @param {string} url 外部链接
 * @returns {void}
 */
export function openExternalUrl(url) {
  const target = String(url || '').trim()
  if (!target) return
  // #ifdef H5
  window.open(target, '_blank')
  // #endif
  // #ifndef H5
  if (typeof plus !== 'undefined' && plus.runtime) {
    plus.runtime.openURL(target)
  } else {
    uni.setClipboardData({
      data: target,
      success: () => uni.showToast({ title: '链接已复制', icon: 'none' })
    })
  }
  // #endif
}
