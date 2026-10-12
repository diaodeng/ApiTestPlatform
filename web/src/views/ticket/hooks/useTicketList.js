/**
 * 工单列表查询 composable。
 *
 * 从 index.vue 提取（23 个函数）：
 * - 列表查询、分页、排序、筛选
 * - 列配置（显隐、持久化）
 * - 外部链接跳转
 * - 自然语言搜索
 */
import { ref, nextTick } from 'vue'
import { listTicket, searchTicketNaturalLanguage } from '@/api/ticket/ticket'
import { getCurrentUserConfig, saveCurrentUserConfig } from '@/api/system/userConfig'
import { resolveTicketDetailUrl } from '../constants'

export function useTicketList(proxy, standaloneDetailMode, router) {
  // === 列表状态 ===
  const loading = ref(false)
  const showSearch = ref(true)
  const showMoreSearchFilters = ref(false)
  const ticketList = ref([])
  const total = ref(0)
  const naturalKeyword = ref('')
  const submitTimeRange = ref([])
  const processedTimeRange = ref([])

  // === 查询参数 ===
  const queryParams = ref({
    pageNum: 1, pageSize: 20, keyword: '', ticketNo: '',
    statuses: [], processStatuses: [], projectIds: [], moduleIds: [],
    moduleCodes: [], issueTypeIds: [], rootCauseTypes: [], solutionTypes: [],
    resolutionCodes: [], problemPatternCodes: [], isProblems: [],
    internalPriorities: [], sources: [], reporterNames: [],
    processingConclusionStatus: '',
    currentAssigneeIds: [], firstLineAssigneeIds: [],
    internalOwnerIds: [], sortField: 'submitTime', sortOrder: 'desc'
  })

  const queryCurrentAssigneeOption = ref([])
  const queryFirstLineAssigneeOption = ref([])
  const queryInternalOwnerOption = ref([])

  // === 列配置 ===
  const columnConfigOpen = ref(false)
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
    { key: 'issueType', label: '工单类型' },
    { key: 'isProblem', label: '问题性质' },
    { key: 'rootCauseType', label: '根因分类' },
    { key: 'solutionType', label: '解决方式' },
    { key: 'resolution', label: '关闭结果' },
    { key: 'problemPattern', label: '细分问题' },
    { key: 'customerPriority', label: '对方优先级' },
    { key: 'internalPriority', label: '内部优先级' },
    { key: 'source', label: '来源' },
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
  const defaultTicketColumnKeys = ticketColumnOptions.map(item => item.key)
  const requiredTicketColumnKeys = ticketColumnOptions.filter(item => item.required).map(item => item.key)
  const visibleTicketColumnKeys = ref([...defaultTicketColumnKeys])

  // 工单导出列配置：在显示列基础上插入 URL 导出项（URL 仅用于导出，不在表格列设置中展示）
  const ticketExportColumnOptions = ticketColumnOptions.map(item => ({ ...item }))
  ticketExportColumnOptions.splice(
    ticketExportColumnOptions.findIndex(item => item.key === 'title') + 1,
    0,
    { key: 'ticketUrl', label: 'URL' }
  )

  // === 默认筛选配置（sys_user_config，按用户隔离；web/app 共用同一配置） ===
  // configValue 结构：{ filters: {仅存筛选类字段}, submitTimeRange: [begin,end], processedTimeRange: [begin,end] }
  // 不保存 keyword/naturalKeyword/pageNum/pageSize/sortField/sortOrder（临时性/分页/排序不属默认筛选）
  const FILTER_CONFIG_TYPE = 'ticket'
  const FILTER_CONFIG_KEY = 'ticket_list_filters'
  /** 参与默认筛选配置的查询字段白名单（与 queryParams 键一致，数组多选/字符串单值均允许） */
  const FILTER_CONFIG_FIELDS = [
    'ticketNo', 'statuses', 'processStatuses', 'projectIds', 'moduleIds',
    'moduleCodes', 'issueTypeIds', 'rootCauseTypes', 'solutionTypes',
    'resolutionCodes', 'problemPatternCodes', 'isProblems',
    'internalPriorities', 'sources', 'reporterNames', 'processingConclusionStatus',
    'currentAssigneeIds', 'firstLineAssigneeIds', 'internalOwnerIds'
  ]
  /**
   * 项目联动抑制标记（ref 保证页面解构后仍能响应式读到最新值）：
   * 应用默认筛选配置期间置 true，页面的 watch(projectIds) 据此跳过
   * "清空 moduleIds/moduleCodes"（清空会吞掉配置回填的模块条件）；
   * 联动的模块选项重载仍由页面 watch 内执行（按新 projectIds 收敛候选）。
   */
  const suppressProjectLinkage = ref(false)

  /**
   * 从 queryParams 中提取白名单内字段，归一化为可保存结构（数组空选存空数组）。
   * @returns {object} 筛选字段键值对象
   */
  function collectFilterConfigValue() {
    const filters = {}
    FILTER_CONFIG_FIELDS.forEach((key) => {
      const value = queryParams.value[key]
      if (Array.isArray(value)) {
        filters[key] = value.filter(item => item !== undefined && item !== null && item !== '')
      } else if (value === undefined || value === null) {
        filters[key] = ''
      } else {
        filters[key] = value
      }
    })
    return filters
  }

  /**
   * 把配置值应用到当前查询参数（仅覆盖白名单字段与两个时间范围，不动分页/关键字/排序）。
   * @param {object} configValue { filters, submitTimeRange, processedTimeRange }
   */
  function applyFilterConfigValue(configValue) {
    if (!configValue || typeof configValue !== 'object') return
    const filters = configValue.filters && typeof configValue.filters === 'object' ? configValue.filters : {}
    FILTER_CONFIG_FIELDS.forEach((key) => {
      if (!(key in filters)) return
      const value = filters[key]
      // 按字段原始类型回填：原数组字段强制数组，其余透传
      queryParams.value[key] = Array.isArray(queryParams.value[key])
        ? (Array.isArray(value) ? value : (value === undefined || value === null || value === '' ? [] : [value]))
        : (value === undefined || value === null ? '' : value)
    })
    if (Array.isArray(configValue.submitTimeRange) && configValue.submitTimeRange.length === 2) {
      submitTimeRange.value = [configValue.submitTimeRange[0] || '', configValue.submitTimeRange[1] || '']
    }
    if (Array.isArray(configValue.processedTimeRange) && configValue.processedTimeRange.length === 2) {
      processedTimeRange.value = [configValue.processedTimeRange[0] || '', configValue.processedTimeRange[1] || '']
    }
  }

  /**
   * 加载用户默认筛选配置并应用（页面初始化时在 getList 之前调用）。
   * 配置不存在或加载失败时保持内置默认（全部为空），不阻塞列表加载。
   * 注意：应用 projectIds 会触发页面上的项目联动 watch（清空模块条件并重载模块选项），
   * 因此这里通过 suppressProjectLinkage 标记跳过清空，模块选项仍随新项目范围重载。
   * @returns {Promise<void>}
   */
  function loadTicketFilterConfig() {
    if (standaloneDetailMode?.value) return Promise.resolve()
    suppressProjectLinkage.value = true
    return getCurrentUserConfig(FILTER_CONFIG_TYPE, FILTER_CONFIG_KEY).then(response => {
      applyFilterConfigValue(response.data?.configValue)
      // 配置中含筛选条件时默认展开更多筛选区，保证用户能看到已生效条件
      const hasMore = ['projectIds', 'moduleIds', 'moduleCodes', 'issueTypeIds', 'rootCauseTypes',
        'solutionTypes', 'resolutionCodes', 'problemPatternCodes', 'isProblems', 'internalPriorities',
        'sources', 'reporterNames', 'currentAssigneeIds', 'firstLineAssigneeIds', 'internalOwnerIds']
        .some(key => Array.isArray(queryParams.value[key]) ? queryParams.value[key].length : !!queryParams.value[key])
      if (hasMore) showMoreSearchFilters.value = true
    }).catch(() => { /* 配置缺失/接口异常按内置默认处理 */ }).finally(() => {
      // 等项目联动 watch（flush 后触发）跑完再恢复联动，避免恢复过早导致 moduleCodes 被清空
      nextTick(() => { suppressProjectLinkage.value = false })
    })
  }

  /**
   * 保存当前筛选条件为用户默认配置（覆盖保存；筛选字段 + 两个时间范围）。
   * @returns {Promise<object>} 保存结果
   */
  function saveTicketFilterConfig() {
    return saveCurrentUserConfig({
      configType: FILTER_CONFIG_TYPE,
      configKey: FILTER_CONFIG_KEY,
      configValue: {
        filters: collectFilterConfigValue(),
        submitTimeRange: Array.isArray(submitTimeRange.value) ? submitTimeRange.value : [],
        processedTimeRange: Array.isArray(processedTimeRange.value) ? processedTimeRange.value : []
      },
      remark: '工单列表默认筛选配置（web/app 共用）'
    })
  }

  // === 列配置方法 ===
  function normalizeTicketColumnKeys(value) {
    const rawKeys = Array.isArray(value?.visibleColumns) ? value.visibleColumns : value
    const validKeys = new Set(ticketColumnOptions.map(item => item.key))
    const normalized = (Array.isArray(rawKeys) ? rawKeys : defaultTicketColumnKeys)
      .map(item => String(item || '').trim())
      .filter(item => validKeys.has(item))
    requiredTicketColumnKeys.forEach(key => {
      if (!normalized.includes(key)) {
        normalized.push(key)
      }
    })
    return normalized.length ? normalized : [...defaultTicketColumnKeys]
  }

  function loadTicketColumnConfig() {
    return getCurrentUserConfig('ticket', 'ticket_list_columns').then(response => {
      visibleTicketColumnKeys.value = normalizeTicketColumnKeys(response.data?.configValue)
    }).catch(() => { visibleTicketColumnKeys.value = [...defaultTicketColumnKeys] })
  }

  function saveTicketColumnConfig() {
    visibleTicketColumnKeys.value = normalizeTicketColumnKeys(visibleTicketColumnKeys.value)
    return saveCurrentUserConfig({
      configType: 'ticket',
      configKey: 'ticket_list_columns',
      configValue: {
        visibleColumns: visibleTicketColumnKeys.value
      },
      remark: '工单列表显示列配置'
    }).then(() => {
      columnConfigOpen.value = false
      proxy.$modal.msgSuccess('保存成功')
    })
  }

  function resetTicketColumnConfig() { visibleTicketColumnKeys.value = [...defaultTicketColumnKeys] }
  function isTicketColumnVisible(key) { return visibleTicketColumnKeys.value.includes(key) }

  // === 查询方法 ===
  function normalizeQueryList(value) {
    if (Array.isArray(value)) {
      return value.filter(item => item !== undefined && item !== null && item !== '')
    }
    if (value === undefined || value === null || value === '') {
      return []
    }
    return [value]
  }

  function joinQueryList(value) {
    const items = normalizeQueryList(value)
    return items.length ? items.join(',') : undefined
  }

  function buildTicketListQueryParams() {
    const params = {
      ...queryParams.value,
      statuses: joinQueryList(queryParams.value.statuses),
      processStatuses: joinQueryList(queryParams.value.processStatuses),
      projectIds: joinQueryList(queryParams.value.projectIds),
      moduleIds: joinQueryList(queryParams.value.moduleIds),
      moduleCodes: joinQueryList(queryParams.value.moduleCodes),
      issueTypeIds: joinQueryList(queryParams.value.issueTypeIds),
      isProblems: joinQueryList(queryParams.value.isProblems),
      rootCauseTypes: joinQueryList(queryParams.value.rootCauseTypes),
      solutionTypes: joinQueryList(queryParams.value.solutionTypes),
      resolutionCodes: joinQueryList(queryParams.value.resolutionCodes),
      problemPatternCodes: joinQueryList(queryParams.value.problemPatternCodes),
      internalPriorities: joinQueryList(queryParams.value.internalPriorities),
      currentAssigneeIds: joinQueryList(queryParams.value.currentAssigneeIds),
      firstLineAssigneeIds: joinQueryList(queryParams.value.firstLineAssigneeIds),
      internalOwnerIds: joinQueryList(queryParams.value.internalOwnerIds)
    }
    return Object.fromEntries(
      Object.entries(params).filter(([, value]) => value !== undefined && value !== null && value !== '')
    )
  }

  function getList() {
    if (standaloneDetailMode?.value) return Promise.resolve()
    const rangeValues = Array.isArray(submitTimeRange.value) ? submitTimeRange.value : []
    const [submitBeginTime, submitEndTime] = rangeValues
    queryParams.value.submitBeginTime = submitBeginTime || undefined
    queryParams.value.submitEndTime = submitEndTime || undefined
    const processedRangeValues = Array.isArray(processedTimeRange.value) ? processedTimeRange.value : []
    const [processedBeginTime, processedEndTime] = processedRangeValues
    queryParams.value.processedBeginTime = processedBeginTime || undefined
    queryParams.value.processedEndTime = processedEndTime || undefined
    loading.value = true
    return listTicket(buildTicketListQueryParams()).then(response => {
      ticketList.value = response.rows || []
      total.value = response.total || 0
    }).finally(() => { loading.value = false })
  }

  function toElementSortOrder(sortOrder) {
    const value = String(sortOrder || '').trim().toLowerCase()
    if (value === 'asc' || value === 'ascending') {
      return 'ascending'
    }
    return 'descending'
  }

  function normalizeTicketSortOrder(sortOrder) {
    const value = String(sortOrder || '').trim().toLowerCase()
    if (value === 'ascending' || value === 'asc') {
      return 'asc'
    }
    if (value === 'descending' || value === 'desc') {
      return 'desc'
    }
    return 'desc'
  }

  function handleTicketSortChange({ prop, order }) {
    queryParams.value.sortField = order ? (prop || 'submitTime') : 'submitTime'
    queryParams.value.sortOrder = order ? normalizeTicketSortOrder(order) : 'desc'
    queryParams.value.pageNum = 1
    getList()
  }

  // === 外部链接 ===
  // 链接解析逻辑已下沉到 ../constants.js 的 resolveTicketDetailUrl，供工单列表与问题实例页共用。
  function openTicketLink(ticketRow) {
    const url = resolveTicketDetailUrl(ticketRow)
    if (!url) { proxy.$modal.msgWarning('当前工单未配置详情链接'); return }
    window.open(url, '_blank', 'noopener')
  }

  function buildSystemTicketDetailUrl(ticketRow) {
    const ticketId = Number(ticketRow?.ticketId || ticketRow?.ticket_id)
    if (!Number.isFinite(ticketId) || ticketId <= 0) {
      return ''
    }
    if (router?.resolve) {
      const resolved = router.resolve({
        name: 'TicketDetail',
        params: { ticketId }
      })
      return resolved.href
    }
    return `/ticket/detail/${ticketId}`
  }

  function openSystemTicketDetail(ticketRow) {
    const url = buildSystemTicketDetailUrl(ticketRow)
    if (url) window.open(url, '_blank')
  }

  /**
   * 打开工单归属问题实例的详情页（新标签页）。
   * 目标页（TicketIssue）监听 route.query.issueId 后自动弹出详情抽屉，
   * 抽屉内含问题字段与绑定工单（相关工单）列表。
   * @param {object|string} ticketRowOrIssueId 工单行数据（需含 issueId）或直接的 issueId
   * @returns {string} 解析出的页面地址，无法解析时返回空字符串
   */
  function buildIssueDetailUrl(ticketRowOrIssueId) {
    const rawIssueId = typeof ticketRowOrIssueId === 'object'
      ? (ticketRowOrIssueId?.issueId ?? ticketRowOrIssueId?.issue_id)
      : ticketRowOrIssueId
    // 雪花ID超出JS安全整数范围时后端已转字符串透传，这里只做字符串规范化，不再 Number() 转换
    const issueId = String(rawIssueId ?? '').trim()
    if (!/^\d+$/.test(issueId) || issueId === '0') {
      return ''
    }
    if (router?.resolve) {
      return router.resolve({
        name: 'TicketIssue',
        query: { issueId }
      }).href
    }
    return `/ticket/issue?issueId=${issueId}`
  }

  /**
   * 在新标签页打开问题实例详情；解析失败时给出提示。
   * @param {object|string} ticketRowOrIssueId 工单行数据（需含 issueId）或直接的 issueId
   */
  function openIssueDetailPage(ticketRowOrIssueId) {
    const url = buildIssueDetailUrl(ticketRowOrIssueId)
    if (!url) {
      proxy.$modal.msgWarning('当前工单未归属问题实例')
      return
    }
    window.open(url, '_blank', 'noopener')
  }

  // === 搜索 ===
  function handleQuery() { queryParams.value.pageNum = 1; getList() }
  function handleSearch() {
    if (naturalKeyword.value) {
      handleNaturalSearch()
      return
    }
    handleQuery()
  }
  function resetQuery() {
    proxy.resetForm('queryRef')
    submitTimeRange.value = []
    processedTimeRange.value = []
    naturalKeyword.value = ''
    showMoreSearchFilters.value = false
    queryParams.value.submitBeginTime = undefined
    queryParams.value.submitEndTime = undefined
    queryParams.value.processedBeginTime = undefined
    queryParams.value.processedEndTime = undefined
    queryCurrentAssigneeOption.value = []
    queryFirstLineAssigneeOption.value = []
    queryInternalOwnerOption.value = []
    handleQuery()
  }

  function handleNaturalSearch() {
    if (!naturalKeyword.value) { handleQuery(); return }
    loading.value = true
    const rangeValues = Array.isArray(submitTimeRange.value) ? submitTimeRange.value : []
    const [submitBeginTime, submitEndTime] = rangeValues
    queryParams.value.submitBeginTime = submitBeginTime || undefined
    queryParams.value.submitEndTime = submitEndTime || undefined
    const params = {
      ...buildTicketListQueryParams(),
      limit: queryParams.value.pageSize
    }
    // 清除普通关键字和排序字段，避免与自然语言搜索冲突
    delete params.keyword
    delete params.sortField
    delete params.sortOrder
    // 自然语言关键字作为独立参数传递
    params.keyword = naturalKeyword.value
    return searchTicketNaturalLanguage(params).then(response => {
      ticketList.value = response.rows || response.data || []
      total.value = response.total || ticketList.value.length
    }).finally(() => { loading.value = false })
  }

  // === 人员筛选 ===
  function handleQueryCurrentAssigneeChange(user) { queryCurrentAssigneeOption.value = Array.isArray(user) ? user : (user ? [user] : []) }
  function handleQueryFirstLineAssigneeChange(user) { queryFirstLineAssigneeOption.value = Array.isArray(user) ? user : (user ? [user] : []) }
  function handleQueryInternalOwnerChange(user) { queryInternalOwnerOption.value = Array.isArray(user) ? user : (user ? [user] : []) }

  return {
    // state
    loading, showSearch, ticketList, total, naturalKeyword, submitTimeRange, processedTimeRange,
    queryParams, queryCurrentAssigneeOption, queryFirstLineAssigneeOption, queryInternalOwnerOption,
    showMoreSearchFilters,
    // column config
    columnConfigOpen, ticketColumnOptions, defaultTicketColumnKeys,
    requiredTicketColumnKeys, visibleTicketColumnKeys,
    ticketExportColumnOptions,
    normalizeTicketColumnKeys, loadTicketColumnConfig, saveTicketColumnConfig,
    resetTicketColumnConfig, isTicketColumnVisible,
    // filter config（默认筛选配置：加载/保存）
    loadTicketFilterConfig, saveTicketFilterConfig, suppressProjectLinkage,
    // query
    normalizeQueryList, joinQueryList, buildTicketListQueryParams, getList,
    toElementSortOrder, normalizeTicketSortOrder, handleTicketSortChange,
    // external links
    resolveTicketDetailUrl, openTicketLink, buildSystemTicketDetailUrl, openSystemTicketDetail,
    buildIssueDetailUrl, openIssueDetailPage,
    // search
    handleQuery, handleSearch, resetQuery, handleNaturalSearch,
    // person filters
    handleQueryCurrentAssigneeChange, handleQueryFirstLineAssigneeChange, handleQueryInternalOwnerChange
  }
}
