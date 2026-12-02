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

/** 列选项定义：key 为存储标识，required 为必选列（不可取消），defaultHidden 为默认不显示 */
const ticketColumnOptions = [
  { key: 'index', label: '序号' },
  { key: 'ticketNo', label: '工单编号', required: true },
  { key: 'title', label: '标题', required: true },
  { key: 'similarityScore', label: '相似度' },
  { key: 'issueNo', label: '问题编号' },
  { key: 'issueConfirmed', label: '归因确认' },
  { key: 'issueTitle', label: '问题标题' },
  { key: 'issueRelationType', label: '归因类型' },
  { key: 'status', label: '状态' },
  { key: 'processStatus', label: '日志/AI进度' },
  { key: 'processingConclusionStatus', label: '处理结论' },
  { key: 'project', label: '项目' },
  { key: 'moduleName', label: '模块' },
  // 旧分类为可选列，默认不显示（旧分类体系与工单类型/根因分类并存，用量弱），列设置中按需勾选
  { key: 'categoryName', label: '问题分类', defaultHidden: true },
  { key: 'issueType', label: '工单类型' },
  { key: 'isProblem', label: '问题性质' },
  { key: 'rootCauseType', label: '根因分类' },
  { key: 'solutionType', label: '解决方式' },
  { key: 'resolution', label: '关闭结果' },
  { key: 'problemPattern', label: '细分问题' },
  // 状态总结为长文本可选列，默认不显示，用户在列设置中按需勾选
  { key: 'statusSummary', label: '状态总结', defaultHidden: true },
  { key: 'customerPriority', label: '对方优先级' },
  { key: 'internalPriority', label: '内部优先级' },
  { key: 'source', label: '来源' },
  { key: 'reporterName', label: '报告人' },
  { key: 'firstLineAssigneeName', label: '1线人员' },
  { key: 'internalOwnerName', label: '内部负责人' },
  { key: 'currentAssigneeName', label: '当前处理人' },
  { key: 'submitTime', label: '工单提交时间' },
  { key: 'firstResponseAt', label: '首次响应时间' },
  { key: 'processedAt', label: '处理完成时间' },
  { key: 'affectedVersion', label: '影响版本' },
  { key: 'plannedFixVersion', label: '计划修复版本' },
  { key: 'fixedVersion', label: '实际修复版本' },
  { key: 'releasedVersion', label: '实际发版版本' },
  { key: 'createTime', label: '创建时间' }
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
    remark: '工单列表显示列与顺序配置'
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
