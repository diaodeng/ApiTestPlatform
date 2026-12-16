/**
 * 工单列表列配置共享状态（模块级单例）。
 *
 * 为什么单独成文件：列设置弹窗组件（TicketColumnConfigDialog.vue）与列表页
 * （index.vue → useTicketList）需要读写同一份列状态。若把状态放在
 * useTicketList() 内部，弹窗再调用一次 useTicketList 会得到独立副本，
 * 读写互相脱节；因此列选项与列状态提取为模块级单例，两个消费方 import 同一实例。
 *
 * 状态语义：
 * - visibleTicketColumnKeys：当前显示列的 key 数组，数组顺序即表格列渲染顺序；
 * - ticketColumnOrder：全列顺序（含未勾选的隐藏列），勾选/取消勾选不影响彼此位置。
 * - 持久化键 sys_user_config('ticket', 'ticket_list_columns')，
 *   configValue = { visibleColumns: string[], columnOrder: string[] }；
 *   旧配置仅存 visibleColumns，columnOrder 缺失时按默认选项顺序兜底。
 */
import { ref } from 'vue'
import { getCurrentUserConfig, saveCurrentUserConfig } from '@/api/system/userConfig'
import i18n from '@/language/i18n'

// 纯 .js 模块无法使用 useI18n 组合式 API，统一走 i18n 全局实例取当前语言文案；
// label 用 getter 在访问时实时翻译，保证切换语言后无需刷新即可生效
const gt = (key) => i18n.global.t(key)

/** 列选项定义：key 为存储标识，required 为必选列（不可取消），defaultHidden 为默认不显示 */
const ticketColumnOptions = [
  { key: 'index', get label() { return gt('ticketPages.columns.index') } },
  { key: 'ticketNo', get label() { return gt('ticketPages.columns.ticketNo') }, required: true },
  { key: 'title', get label() { return gt('ticketPages.columns.title') }, required: true },
  { key: 'similarityScore', get label() { return gt('ticketPages.columns.similarityScore') } },
  { key: 'issueNo', get label() { return gt('ticketPages.columns.issueNo') } },
  { key: 'issueConfirmed', get label() { return gt('ticketPages.columns.issueConfirmed') } },
  { key: 'issueTitle', get label() { return gt('ticketPages.columns.issueTitle') } },
  { key: 'issueRelationType', get label() { return gt('ticketPages.columns.issueRelationType') } },
  { key: 'status', get label() { return gt('ticketPages.columns.status') } },
  { key: 'customerExternalStatus', get label() { return gt('ticketPages.columns.customerExternalStatus') }, defaultHidden: true },
  { key: 'resolutionBusinessTimeLeft', get label() { return gt('ticketPages.columns.resolutionBusinessTimeLeft') }, defaultHidden: true },
  { key: 'processStatus', get label() { return gt('ticketPages.columns.processStatus') } },
  { key: 'processingConclusionStatus', get label() { return gt('ticketPages.columns.processingConclusionStatus') } },
  { key: 'project', get label() { return gt('ticketPages.columns.project') } },
  { key: 'moduleName', get label() { return gt('ticketPages.columns.moduleName') } },
  // 旧分类为可选列，默认不显示（旧分类体系与工单类型/根因分类并存，用量弱），列设置中按需勾选
  { key: 'categoryName', get label() { return gt('ticketPages.columns.categoryName') }, defaultHidden: true },
  { key: 'issueType', get label() { return gt('ticketPages.columns.issueType') } },
  { key: 'isProblem', get label() { return gt('ticketPages.columns.isProblem') } },
  { key: 'rootCauseType', get label() { return gt('ticketPages.columns.rootCauseType') } },
  { key: 'solutionType', get label() { return gt('ticketPages.columns.solutionType') } },
  { key: 'resolution', get label() { return gt('ticketPages.columns.resolution') } },
  { key: 'problemPattern', get label() { return gt('ticketPages.columns.problemPattern') } },
  // 状态总结为长文本可选列，默认不显示，用户在列设置中按需勾选
  { key: 'statusSummary', get label() { return gt('ticketPages.columns.statusSummary') }, defaultHidden: true },
  { key: 'customerPriority', get label() { return gt('ticketPages.columns.customerPriority') } },
  { key: 'internalPriority', get label() { return gt('ticketPages.columns.internalPriority') } },
  { key: 'source', get label() { return gt('ticketPages.columns.source') } },
  { key: 'reporterName', get label() { return gt('ticketPages.columns.reporterName') } },
  { key: 'firstLineAssigneeName', get label() { return gt('ticketPages.columns.firstLineAssigneeName') } },
  { key: 'internalOwnerName', get label() { return gt('ticketPages.columns.internalOwnerName') } },
  { key: 'currentAssigneeName', get label() { return gt('ticketPages.columns.currentAssigneeName') } },
  { key: 'submitTime', get label() { return gt('ticketPages.columns.submitTime') } },
  { key: 'firstResponseAt', get label() { return gt('ticketPages.columns.firstResponseAt') } },
  { key: 'processedAt', get label() { return gt('ticketPages.columns.processedAt') } },
  { key: 'affectedVersion', get label() { return gt('ticketPages.columns.affectedVersion') } },
  { key: 'plannedFixVersion', get label() { return gt('ticketPages.columns.plannedFixVersion') } },
  { key: 'fixedVersion', get label() { return gt('ticketPages.columns.fixedVersion') } },
  { key: 'releasedVersion', get label() { return gt('ticketPages.columns.releasedVersion') } },
  { key: 'createTime', get label() { return gt('ticketPages.columns.createTime') } }
]

const defaultTicketColumnKeys = ticketColumnOptions
  .filter(item => !item.defaultHidden)
  .map(item => item.key)
const requiredTicketColumnKeys = ticketColumnOptions.filter(item => item.required).map(item => item.key)

const visibleTicketColumnKeys = ref([...defaultTicketColumnKeys])
const ticketColumnOrder = ref(ticketColumnOptions.map(item => item.key))
/** 列设置弹窗开关（弹窗组件通过 defineModel 与页面共享同一开关） */
const columnConfigOpen = ref(false)

/**
 * 归一化显示列：过滤无效键、去重、必选列保底、空值回退默认列。
 * @param {object|Array} value 后端 configValue 或直接的 key 数组
 * @returns {string[]} 归一化后的显示列 key 数组（顺序即渲染顺序）
 */
function normalizeTicketColumnKeys(value) {
  const rawKeys = Array.isArray(value?.visibleColumns) ? value.visibleColumns : value
  const validKeys = new Set(ticketColumnOptions.map(item => item.key))
  const normalized = (Array.isArray(rawKeys) ? rawKeys : defaultTicketColumnKeys)
    .map(item => String(item || '').trim())
    .filter(item => validKeys.has(item))
  // 去重（拖动/编号输入可能产生重复项），保留首次出现位置
  const deduped = [...new Set(normalized)]
  // 必选列保底（旧配置可能缺失）
  requiredTicketColumnKeys.forEach(key => {
    if (!deduped.includes(key)) {
      deduped.push(key)
    }
  })
  return deduped.length ? deduped : [...defaultTicketColumnKeys]
}

/** 从用户配置加载列显示与顺序，失败时回退默认值 */
function loadTicketColumnConfig() {
  return getCurrentUserConfig('ticket', 'ticket_list_columns').then(response => {
    const configValue = response.data?.configValue || {}
    visibleTicketColumnKeys.value = normalizeTicketColumnKeys(configValue)
    // 全列顺序：优先取配置中的 columnOrder，缺失（旧配置）时合并默认顺序兜底
    const savedOrder = Array.isArray(configValue?.columnOrder) ? configValue.columnOrder : []
    const validOrder = savedOrder
      .map(item => String(item || '').trim())
      .filter(item => ticketColumnOptions.some(option => option.key === item))
    ticketColumnOrder.value = [...new Set([...validOrder, ...visibleTicketColumnKeys.value, ...ticketColumnOptions.map(item => item.key)])]
  }).catch(() => {
    visibleTicketColumnKeys.value = [...defaultTicketColumnKeys]
    ticketColumnOrder.value = ticketColumnOptions.map(item => item.key)
  })
}

/**
 * 保存列显示与顺序到用户配置（列设置弹窗确认时调用）。
 * 保存前对两个数组都做归一化，保证存储结构完整有效。
 * @returns {Promise} 保存请求 Promise；成功后关闭弹窗并提示
 */
function saveTicketColumnConfig() {
  visibleTicketColumnKeys.value = normalizeTicketColumnKeys(visibleTicketColumnKeys.value)
  const validKeys = new Set(ticketColumnOptions.map(item => item.key))
  const normalizedOrder = [...new Set(
    ticketColumnOrder.value
      .map(item => String(item || '').trim())
      .filter(item => validKeys.has(item))
  )]
  defaultTicketColumnKeys.forEach(key => {
    if (!normalizedOrder.includes(key)) {
      normalizedOrder.push(key)
    }
  })
  ticketColumnOrder.value = normalizedOrder
  return saveCurrentUserConfig({
    configType: 'ticket',
    configKey: 'ticket_list_columns',
    configValue: {
      visibleColumns: visibleTicketColumnKeys.value,
      columnOrder: ticketColumnOrder.value
    },
    remark: gt('ticketPages.columns.configRemark')
  }).then(() => {
    columnConfigOpen.value = false
  })
}

/** 恢复默认：显示列回默认勾选、顺序回选项定义顺序 */
function resetTicketColumnConfig() {
  visibleTicketColumnKeys.value = ticketColumnOptions
    .filter(item => !item.defaultHidden)
    .map(item => item.key)
  ticketColumnOrder.value = ticketColumnOptions.map(item => item.key)
}

/** 判断列当前是否显示 */
function isTicketColumnVisible(key) { return visibleTicketColumnKeys.value.includes(key) }

/** 按当前配置顺序返回应渲染的列 key 数组（不含固定的 selection/操作列） */
function orderedVisibleColumnKeys() {
  return ticketColumnOrder.value.filter(key => visibleTicketColumnKeys.value.includes(key))
}

export {
  ticketColumnOptions,
  defaultTicketColumnKeys,
  requiredTicketColumnKeys,
  visibleTicketColumnKeys,
  ticketColumnOrder,
  columnConfigOpen,
  normalizeTicketColumnKeys,
  loadTicketColumnConfig,
  saveTicketColumnConfig,
  resetTicketColumnConfig,
  isTicketColumnVisible,
  orderedVisibleColumnKeys
}
