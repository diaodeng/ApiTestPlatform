<template>
  <view class="tstats-page">
    <!-- 筛选条：时间范围 chip + 项目 chip + 模块 chip + 统计口径 chip + 查询 -->
    <view class="filter-bar">
      <view class="filter-chip" :class="{ active: timeRangeLabel !== '默认' }" @click="openTimePicker">
        <text>{{ timeRangeLabel }}</text>
        <text class="chip-arrow">▾</text>
      </view>
      <view class="filter-chip" :class="{ active: projectIds.length > 0 }" @click="openProjectPicker">
        <text>{{ projectChipText }}</text>
        <text class="chip-arrow">▾</text>
      </view>
      <view class="filter-chip" :class="{ active: moduleIds.length > 0 }" @click="openModulePicker">
        <text>{{ moduleChipText }}</text>
        <text class="chip-arrow">▾</text>
      </view>
      <view class="filter-chip" :class="{ active: statisticsMode === 'snapshot' }" @click="toggleStatisticsMode">
        <text>{{ statisticsMode === 'snapshot' ? '快照口径' : '实时口径' }}</text>
      </view>
      <view class="filter-btn" @click="applyAndFetch">
        <text>查询</text>
      </view>
    </view>

    <!-- 默认时间范围提示（后端 time-config 下发） -->
    <view v-if="timeConfigLabel" class="time-config-tip">
      <text>默认时间范围：{{ timeConfigLabel }}</text>
    </view>

    <!-- 时间范围选择弹层：近7天/近30天/本月 三档快捷 + 自定义起止日期 -->
    <view v-if="timePickerVisible" class="popup-mask" @click="timePickerVisible = false">
      <view class="picker-body" @click.stop>
        <view class="picker-head">
          <text class="picker-title">提交时间范围</text>
          <text class="picker-clear" @click="pickTimePreset(null)">默认</text>
        </view>
        <view class="chip-select-row">
          <view
            v-for="preset in TIME_PRESETS"
            :key="preset.key"
            class="option-chip"
            :class="{ selected: timePreset === preset.key }"
            @click="pickTimePreset(preset.key)"
          >
            <text>{{ preset.label }}</text>
          </view>
        </view>
        <view class="drawer-field">
          <text class="drawer-label">自定义范围</text>
          <view class="drawer-date-row">
            <picker class="drawer-date" mode="date" :value="beginDate" @change="onBeginDatePick">
              <view class="drawer-date-value" :class="{ placeholder: !beginDate }">
                {{ beginDate || '开始日期' }}
              </view>
            </picker>
            <text class="drawer-date-sep">~</text>
            <picker class="drawer-date" mode="date" :value="endDate" @change="onEndDatePick">
              <view class="drawer-date-value" :class="{ placeholder: !endDate }">
                {{ endDate || '结束日期' }}
              </view>
            </picker>
          </view>
        </view>
        <view class="drawer-actions">
          <text class="drawer-btn drawer-btn-reset" @click="timePickerVisible = false">取消</text>
          <text class="drawer-btn drawer-btn-apply" @click="applyTimeAndFetch">查询</text>
        </view>
      </view>
    </view>

    <!-- 项目多选弹层 -->
    <view v-if="projectPickerVisible" class="popup-mask" @click="projectPickerVisible = false">
      <view class="picker-body" @click.stop>
        <view class="picker-head">
          <text class="picker-title">所属项目（可多选）</text>
          <text class="picker-clear" @click="clearProjects">全部</text>
        </view>
        <scroll-view scroll-y class="picker-scroll">
          <view
            v-for="project in projectOptions"
            :key="project.projectId"
            class="picker-option-line"
            :class="{ selected: projectIds.includes(project.projectId) }"
            @click="toggleProject(project.projectId)"
          >
            <text>{{ project.projectName || project.projectId }}</text>
          </view>
        </scroll-view>
        <view class="drawer-actions">
          <text class="drawer-btn drawer-btn-apply" @click="confirmProjects">确定</text>
        </view>
      </view>
    </view>

    <!-- 模块多选弹层（随已选项目联动；未选项目时为全量模块） -->
    <view v-if="modulePickerVisible" class="popup-mask" @click="modulePickerVisible = false">
      <view class="picker-body" @click.stop>
        <view class="picker-head">
          <text class="picker-title">所属模块（可多选）</text>
          <text class="picker-clear" @click="clearModules">全部</text>
        </view>
        <view v-if="moduleLoading" class="picker-tip"><text>模块加载中...</text></view>
        <scroll-view v-else scroll-y class="picker-scroll">
          <view
            v-for="moduleItem in moduleOptions"
            :key="`${moduleItem.projectId}-${moduleItem.moduleId}`"
            class="picker-option-line"
            :class="{ selected: moduleIds.includes(moduleItem.moduleId) }"
            @click="toggleModule(moduleItem.moduleId)"
          >
            <text>{{ moduleOptionLabel(moduleItem) }}</text>
          </view>
          <view v-if="moduleOptions.length === 0" class="picker-tip"><text>（无模块选项）</text></view>
        </scroll-view>
        <view class="drawer-actions">
          <text class="drawer-btn drawer-btn-apply" @click="confirmModules">确定</text>
        </view>
      </view>
    </view>

    <!-- 概览指标卡（2×2）：工单总数 / 新增 / 已处理 / 处理率 -->
    <view class="metric-grid">
      <view class="metric-card">
        <text class="metric-label">工单总数</text>
        <text class="metric-value">{{ overview.total || 0 }}</text>
      </view>
      <view class="metric-card">
        <text class="metric-label">新增工单</text>
        <text class="metric-value">{{ overview.newCount || 0 }}</text>
      </view>
      <view class="metric-card">
        <text class="metric-label">已处理数</text>
        <text class="metric-value">{{ overview.processedInNewCount || 0 }}</text>
      </view>
      <view class="metric-card">
        <text class="metric-label">处理率</text>
        <text class="metric-value">{{ formatPercent(overview.processRate) }}</text>
      </view>
    </view>

    <!-- 快照口径提示 -->
    <view v-if="statisticsMode === 'snapshot'" class="mode-tip">
      <text>当前为快照口径：统计来自每日冻结快照；细分问题筛选仅实时口径生效。</text>
    </view>

    <!-- 加载中 -->
    <view v-if="loading && !hasOverview" class="loading-tip"><text>加载中...</text></view>

    <!-- 汇总分布块（折叠面板，默认全部展开；对齐 web 端统计块） -->
    <view v-for="block in distributionBlocks" :key="block.key" class="dist-card">
      <view class="dist-head" @click="toggleBlock(block.key)">
        <text class="dist-title">{{ block.title }}</text>
        <text class="dist-arrow">{{ collapsedBlocks.includes(block.key) ? '▸' : '▾' }}</text>
      </view>
      <view v-if="!collapsedBlocks.includes(block.key)" class="dist-body">
        <view v-for="(row, idx) in block.rows" :key="`${block.key}-${idx}`" class="dist-row">
          <text class="dist-label">{{ row.label }}</text>
          <text class="dist-count">{{ row.count }}</text>
        </view>
        <view v-if="block.rows.length === 0" class="dist-empty"><text>暂无数据</text></view>
      </view>
    </view>

    <!-- 趋势图：整体趋势（新增/已响应/已处理/处置完成/关闭） -->
    <view class="chart-card">
      <view class="chart-card-head">
        <text class="chart-card-title">整体趋势</text>
        <text class="chart-refresh" @click="fetchTrend">刷新趋势</text>
      </view>
      <view v-if="trendLoading" class="chart-tip"><text>加载中...</text></view>
      <mini-chart
        v-else
        type="line"
        :height="240"
        :labels="trendLabels"
        :series="overallTrendSeries"
      />
    </view>

    <!-- 趋势图：处理率与存量（处理率右轴% + 未处理存量 + 未关闭存量） -->
    <view class="chart-card">
      <view class="chart-card-head">
        <text class="chart-card-title">处理率与存量趋势</text>
      </view>
      <view v-if="trendLoading" class="chart-tip"><text>加载中...</text></view>
      <mini-chart
        v-else
        type="line"
        :height="240"
        :labels="trendLabels"
        :series="processingTrendSeries"
      />
    </view>
  </view>
</template>

<script>
/**
 * 工单统计面板（宿主页模块面板之一）：工单处理口径统计与趋势。
 * 对应 web 端「工单统计」页（views/ticket/statistics/index.vue）的移动端裁剪版：
 * - 概览四指标：工单总数 / 新增工单 / 已处理数 / 处理率（GET /ticket/statistics/overview）；
 * - 汇总分布块：状态/模块/人员处理量/问题分类/原因分类/来源/内部优先级/工单类型/
 *   根因分类/解决方式/关闭结果/细分问题（同一 overview 接口，展示文案按显示标签聚合，
 *   与 web getStatisticsBlockRows 口径一致）；
 * - 趋势图：整体趋势（新增/已响应/已处理/处置完成/关闭）与处理率存量趋势
 *   （GET /ticket/statistics/trend，粒度固定按后端默认周粒度，移动端不提供粒度切换）；
 * - 筛选：提交时间范围（快捷档+自定义日期）、项目多选、模块多选、统计口径
 *   （实时/快照）。数据范围固定 automationScopeOnly=true（关注范围，与 web 默认一致）。
 * 裁剪项（移动端不做）：趋势明细表、自定义趋势指标、工单类型/细分问题趋势图、
 *   状态流转分布、显示块配置、模块Code/工单类型/细分问题筛选。
 * 面板契约：init()/refresh()/resetForServerSwitch()（无分页，无 loadMore）。
 */
import MiniChart from '../charts/mini-chart.vue'
import {
  getTicketStatistics,
  getTicketStatisticsTrend,
  getTicketStatisticsTimeConfig,
  getTicketStatClassificationOptions,
  getTicketWorkflow,
  listTicketProjectOptions,
  listTicketModuleOptions
} from '../../api/ticket'
import { TICKET_STATUS_OPTIONS } from '../../constants'

/** 时间快捷档配置 */
const TIME_PRESETS = [
  { key: 'last7', label: '近7天', days: 7 },
  { key: 'last30', label: '近30天', days: 30 },
  { key: 'thisMonth', label: '本月', mode: 'month' }
]

/** 汇总分布块定义：key=overview 响应键，title=块名；行名翻译见 buildRows */
const DISTRIBUTION_BLOCK_DEFS = [
  { key: 'statusCounts', title: '状态分布' },
  { key: 'moduleCounts', title: '模块分布' },
  { key: 'assigneeCounts', title: '人员处理量' },
  { key: 'categoryCounts', title: '问题分类' },
  { key: 'rootCauseCounts', title: '原因分类' },
  { key: 'sourceCounts', title: '来源分布' },
  { key: 'priorityCounts', title: '内部优先级' },
  { key: 'issueTypeCounts', title: '工单类型' },
  { key: 'rootCauseTypeCounts', title: '根因分类' },
  { key: 'solutionTypeCounts', title: '解决方式' },
  { key: 'resolutionCounts', title: '关闭结果' },
  { key: 'problemPatternCounts', title: '细分问题' }
]

// 来源编码 → 中文（与 web 端 sourceOptions 一致）
const SOURCE_LABELS = {
  customer: '客户反馈',
  support: '客服录入',
  test: '测试发现',
  monitor: '监控告警',
  internal: '内部巡检'
}

export default {
  name: 'PanelTicketStats',
  components: { MiniChart },
  data() {
    return {
      loading: false,
      loaded: false,
      trendLoading: false,
      /** 概览数据（overview 接口原样响应，camelCase） */
      overview: {},
      /** 趋势 series（trend 接口） */
      trendSeriesRows: [],
      /** 枚举选项（工单类型/根因/解决方式/关闭结果/细分问题，行名翻译用） */
      statOptions: { issueTypes: [], rootCauseTypes: [], solutionTypes: [], resolutions: [], problemPatterns: [] },
      /** 工作流状态选项（状态分布行名翻译用；加载失败回退本地枚举） */
      workflowStatuses: [],
      /** 筛选条件（已生效） */
      beginDate: '',
      endDate: '',
      projectIds: [],
      moduleIds: [],
      statisticsMode: 'realtime',
      /** 后端默认时间范围提示文案 */
      timeConfigLabel: '',
      /** 弹层状态 */
      timePickerVisible: false,
      projectPickerVisible: false,
      modulePickerVisible: false,
      /** 时间快捷档（null=默认=后端 time-config） */
      timePreset: null,
      /** 选项数据 */
      projectOptions: [],
      moduleOptions: [],
      moduleLoading: false,
      /** 分布块折叠状态 */
      collapsedBlocks: []
    }
  },
  computed: {
    /** 时间筛选 chip 文案 */
    timeRangeLabel() {
      if (this.timePreset) {
        const preset = TIME_PRESETS.find((item) => item.key === this.timePreset)
        return preset ? preset.label : '时间'
      }
      if (this.beginDate || this.endDate) return '自定义'
      return '默认'
    },
    /** 项目 chip 文案 */
    projectChipText() {
      if (this.projectIds.length === 0) return '项目'
      return `项目·${this.projectIds.length}`
    },
    /** 模块 chip 文案 */
    moduleChipText() {
      if (this.moduleIds.length === 0) return '模块'
      return `模块·${this.moduleIds.length}`
    },
    /** 是否已有概览数据（决定首屏 loading 文案位置） */
    hasOverview() {
      return Object.keys(this.overview).length > 0
    },
    /** 汇总分布块渲染数据：按显示标签聚合计数（对齐 web getStatisticsBlockRows） */
    distributionBlocks() {
      return DISTRIBUTION_BLOCK_DEFS.map((def) => ({
        key: def.key,
        title: def.title,
        rows: this.buildBlockRows(def.key)
      }))
    },
    /** 趋势图类目轴（bucket 标签） */
    trendLabels() {
      return this.trendSeriesRows.map((row) => row.bucket || row.bucketStart || '-')
    },
    /** 整体趋势系列 */
    overallTrendSeries() {
      const pick = (key) => this.trendSeriesRows.map((row) => Number(row[key] || 0))
      return [
        { name: '新增', data: pick('newCount') },
        { name: '已响应', data: pick('firstRespondedCount') },
        { name: '已处理', data: pick('processedCount') },
        { name: '处置完成', data: pick('resolvedCount') },
        { name: '关闭', data: pick('closedCount') }
      ]
    },
    /** 处理率与存量趋势系列（处理率右轴百分比） */
    processingTrendSeries() {
      return [
        { name: '处理率%', data: this.trendSeriesRows.map((row) => Number(((row.processRate || 0) * 100).toFixed(1))), axis: 'right' },
        { name: '未处理存量', data: this.trendSeriesRows.map((row) => Number(row.unprocessedBacklog || 0)) },
        { name: '未关闭存量', data: this.trendSeriesRows.map((row) => Number(row.openBacklog || 0)) }
      ]
    }
  },
  methods: {
    /**
     * 面板初始化（宿主首次激活调用）：加载默认时间配置与枚举选项后拉首屏。
     */
    async init() {
      if (this.loaded) return
      await this.loadBaseOptions()
      await this.fetchOverview()
      this.fetchTrend()
      this.loaded = true
    },
    /**
     * 下拉刷新（宿主转发）：概览与趋势全部重查。
     */
    refresh() {
      return Promise.all([this.fetchOverview(), this.fetchTrend()])
    },
    /**
     * 服务切换重置：清空筛选与数据后重新初始化（自驱动，对齐其他面板语义）。
     */
    resetForServerSwitch() {
      this.loaded = false
      this.overview = {}
      this.trendSeriesRows = []
      this.beginDate = ''
      this.endDate = ''
      this.timePreset = null
      this.projectIds = []
      this.moduleIds = []
      this.statisticsMode = 'realtime'
      this.timeConfigLabel = ''
      this.projectOptions = []
      this.moduleOptions = []
      this.collapsedBlocks = []
      this.init()
    },
    /**
     * 加载基础选项：默认时间配置 + 枚举选项 + 工作流状态 + 项目/模块选项。
     * 各请求独立容错：单项失败不阻塞统计主请求。
     */
    async loadBaseOptions() {
      // 默认时间配置（失败回退近7天）
      try {
        const res = await getTicketStatisticsTimeConfig()
        const config = (res && res.data) || {}
        this.timeConfigLabel = config.rangeLabel || ''
        const range = config.defaultRange || {}
        if (range.beginTime && range.endTime) {
          this.beginDate = String(range.beginTime).slice(0, 10)
          this.endDate = String(range.endTime).slice(0, 10)
        } else {
          this.applyPresetRange('last7')
        }
      } catch (error) {
        this.applyPresetRange('last7')
      }
      // 枚举选项与工作流状态（失败静默，行名回退原值）
      getTicketStatClassificationOptions()
        .then((res) => {
          const config = (res && res.data) || {}
          this.statOptions = {
            issueTypes: this.normalizeOptions(config.issueTypes),
            rootCauseTypes: this.normalizeOptions(config.rootCauseTypes),
            solutionTypes: this.normalizeOptions(config.solutionTypes),
            resolutions: this.normalizeOptions(config.resolutions),
            problemPatterns: this.normalizeOptions(config.problemPatterns)
          }
        })
        .catch(() => {})
      this.loadWorkflowStatuses()
      // 项目选项（失败静默）
      listTicketProjectOptions()
        .then((res) => {
          this.projectOptions = Array.isArray(res && res.data) ? res.data : []
        })
        .catch(() => {})
      this.loadModuleOptions()
    },
    /**
     * 归一化枚举选项为 [{ value, label }]（对齐 web normalizeStatOptions）。
     * @param {Array} items 后端原始选项
     * @returns {Array<{value,label}>} 归一化结果
     */
    normalizeOptions(items) {
      return (Array.isArray(items) ? items : [])
        .map((item) => ({
          value: String(item.value || item.code || '').trim(),
          label: String(item.label || item.name || item.value || item.code || '').trim()
        }))
        .filter((item) => item.value)
    },
    /**
     * 加载工作流状态配置（状态分布行名翻译；失败回退本地枚举）。
     */
    loadWorkflowStatuses() {
      return getTicketWorkflow()
        .then((res) => {
          const statuses = ((res && res.data && res.data.statuses) || []).map((item) => ({
            label: item.name,
            value: item.code
          }))
          if (statuses.length) this.workflowStatuses = statuses
        })
        .catch(() => {
          // 静默：回退本地枚举（由 getStatusLabel 兜底）
        })
    },
    /**
     * 拉取工单统计概览。
     */
    async fetchOverview() {
      if (this.loading) return
      this.loading = true
      try {
        const res = await getTicketStatistics(this.buildQueryParams())
        this.overview = (res && res.data) || {}
      } catch (error) {
        // 请求层已 toast
      } finally {
        this.loading = false
      }
    },
    /**
     * 拉取工单趋势（粒度固定 week）。
     */
    async fetchTrend() {
      if (this.trendLoading) return
      this.trendLoading = true
      try {
        const res = await getTicketStatisticsTrend({ ...this.buildQueryParams(), granularity: 'week' })
        const data = (res && res.data) || {}
        this.trendSeriesRows = Array.isArray(data.series) ? data.series : []
      } catch (error) {
        // 请求层已 toast
      } finally {
        this.trendLoading = false
      }
    },
    /**
     * 组装统计查询参数（camelCase，多选逗号拼接）。
     * @returns {object} 查询参数
     */
    buildQueryParams() {
      const params = {
        statisticsMode: this.statisticsMode,
        automationScopeOnly: true
      }
      if (this.beginDate) {
        params.beginTime = `${this.beginDate} 00:00:00`
      }
      if (this.endDate) {
        params.endTime = `${this.endDate} 23:59:59`
      }
      if (this.projectIds.length) params.projectIds = this.projectIds.join(',')
      if (this.moduleIds.length) params.moduleIds = this.moduleIds.join(',')
      return params
    },
    /**
     * 构建单个分布块的数据行：按显示标签聚合计数。
     * @param {string} dataKey overview 响应键
     * @returns {Array<{label,count}>} 聚合后的行（按数量倒序）
     */
    buildBlockRows(dataKey) {
      const rows = Array.isArray(this.overview[dataKey]) ? this.overview[dataKey] : []
      const rowMap = new Map()
      rows.forEach((row) => {
        const label = String(this.blockRowLabel(dataKey, row) || '').trim() || '未填写'
        const existing = rowMap.get(label)
        if (existing) {
          existing.count += Number(row.count || 0)
          return
        }
        rowMap.set(label, { label, count: Number(row.count || 0) })
      })
      return Array.from(rowMap.values()).sort((left, right) => right.count - left.count)
    },
    /**
     * 单行显示标签翻译（各分布块字段不同，对齐 web 端各 format 函数）。
     * @param {string} dataKey 分布块键
     * @param {object} row 统计行
     * @returns {string} 显示标签
     */
    blockRowLabel(dataKey, row) {
      switch (dataKey) {
        case 'statusCounts':
          return this.getStatusLabel(row.status)
        case 'moduleCounts':
          return row.module || '未填写'
        case 'assigneeCounts':
          return row.userName || '未分配'
        case 'categoryCounts':
          return row.category || '未分类'
        case 'rootCauseCounts':
          return row.rootCause || '未填写'
        case 'sourceCounts':
          return SOURCE_LABELS[row.source] || row.source || '未填写'
        case 'priorityCounts':
          return row.priority || '未填写'
        case 'issueTypeCounts':
          return row.issueTypeName || this.findOptionLabel(this.statOptions.issueTypes, row.issueTypeId)
        case 'rootCauseTypeCounts':
          return this.findOptionLabel(this.statOptions.rootCauseTypes, row.rootCauseType)
        case 'solutionTypeCounts':
          return this.findOptionLabel(this.statOptions.solutionTypes, row.solutionType)
        case 'resolutionCounts':
          return row.resolutionName || this.findOptionLabel(this.statOptions.resolutions, row.resolutionCode)
        case 'problemPatternCounts':
          return (
            this.findOptionLabel(this.statOptions.problemPatterns, row.problemPatternCode) ||
            row.problemPatternName ||
            row.problem_pattern_name ||
            '未填写'
          )
        default:
          return ''
      }
    },
    /**
     * 工作流状态编码 → 显示名（动态配置优先，回退本地枚举）。
     * @param {string} code 状态编码
     * @returns {string} 显示名
     */
    getStatusLabel(code) {
      const found = this.workflowStatuses.find((item) => item.value === code)
      if (found) return found.label
      const local = (TICKET_STATUS_OPTIONS || []).find((item) => item.value === code)
      return local ? local.label : code || '未填写'
    },
    /**
     * 从归一化选项中查标签，未命中返回原值（空值返回空串）。
     * @param {Array<{value,label}>} options 选项集
     * @param {string} value 原值
     * @returns {string} 标签
     */
    findOptionLabel(options, value) {
      const text = String(value || '').trim()
      if (!text || text === '未填写') return '未填写'
      const found = (options || []).find((item) => item.value === text)
      return found ? found.label : text
    },
    /**
     * 应用时间快捷档到 beginDate/endDate。
     * @param {string|null} key 快捷档 key，null 表示应用默认（近7天兜底）
     */
    applyPresetRange(key) {
      const preset = TIME_PRESETS.find((item) => item.key === key)
      const today = new Date()
      if (!preset) {
        // 无快捷档：近7天兜底
        const begin = new Date(today.getTime() - 6 * 24 * 3600 * 1000)
        this.beginDate = this.formatDate(begin)
        this.endDate = this.formatDate(today)
        return
      }
      if (preset.mode === 'month') {
        const begin = new Date(today.getFullYear(), today.getMonth(), 1)
        this.beginDate = this.formatDate(begin)
        this.endDate = this.formatDate(today)
        return
      }
      const begin = new Date(today.getTime() - (preset.days - 1) * 24 * 3600 * 1000)
      this.beginDate = this.formatDate(begin)
      this.endDate = this.formatDate(today)
    },
    /**
     * 日期格式化（YYYY-MM-DD）。
     * @param {Date} date 日期对象
     * @returns {string} 格式化结果
     */
    formatDate(date) {
      const year = date.getFullYear()
      const month = String(date.getMonth() + 1).padStart(2, '0')
      const day = String(date.getDate()).padStart(2, '0')
      return `${year}-${month}-${day}`
    },
    /**
     * 打开时间选择弹层。
     */
    openTimePicker() {
      this.timePickerVisible = true
    },
    /**
     * 选择时间快捷档（立即应用到草稿日期，点弹层「查询」后生效并重查）。
     * @param {string|null} key 快捷档 key，null=恢复默认（清空自定义）
     */
    pickTimePreset(key) {
      this.timePreset = key
      if (!key) {
        // 恢复默认：优先后端配置范围，否则近7天
        this.applyDefaultRange()
        return
      }
      this.applyPresetRange(key)
    },
    /**
     * 应用默认时间范围（后端 time-config 优先，近7天兜底）。
     */
    applyDefaultRange() {
      if (this.timeConfigLabel) {
        // 有配置提示时说明云端配置已在 init 拉取成功，beginDate/endDate 已是配置值，保持不动
        return
      }
      this.applyPresetRange('last7')
    },
    /**
     * 时间弹层内选择自定义开始日期。
     * @param {object} e picker change 事件
     */
    onBeginDatePick(e) {
      this.beginDate = (e.detail && e.detail.value) || ''
      this.timePreset = 'custom'
    },
    /**
     * 时间弹层内选择自定义结束日期。
     * @param {object} e picker change 事件
     */
    onEndDatePick(e) {
      this.endDate = (e.detail && e.detail.value) || ''
      this.timePreset = 'custom'
    },
    /**
     * 时间弹层「查询」：关闭弹层并重查统计与趋势。
     */
    applyTimeAndFetch() {
      this.timePickerVisible = false
      this.fetchOverview()
      this.fetchTrend()
    },
    /**
     * 筛选条「查询」按钮：重查统计与趋势。
     */
    applyAndFetch() {
      this.fetchOverview()
      this.fetchTrend()
    },
    /**
     * 切换统计口径（实时 ↔ 快照），切换即重查。
     */
    toggleStatisticsMode() {
      this.statisticsMode = this.statisticsMode === 'realtime' ? 'snapshot' : 'realtime'
      this.fetchOverview()
      this.fetchTrend()
    },
    /**
     * 打开项目多选弹层。
     */
    openProjectPicker() {
      this.projectPickerVisible = true
    },
    /**
     * 切换项目选中态。
     * @param {number} projectId 项目 ID
     */
    toggleProject(projectId) {
      const index = this.projectIds.indexOf(projectId)
      if (index >= 0) this.projectIds.splice(index, 1)
      else this.projectIds.push(projectId)
    },
    /**
     * 清空已选项目（联动清空模块）。
     */
    clearProjects() {
      this.projectIds = []
      this.moduleIds = []
      this.loadModuleOptions()
      this.projectPickerVisible = false
      this.fetchOverview()
      this.fetchTrend()
    },
    /**
     * 确认项目选择：关闭弹层、联动重载模块选项并重查。
     */
    confirmProjects() {
      this.projectPickerVisible = false
      this.loadModuleOptions()
      this.fetchOverview()
      this.fetchTrend()
    },
    /**
     * 打开模块多选弹层（打开时按已选项目联动拉取模块选项）。
     */
    openModulePicker() {
      this.modulePickerVisible = true
      this.loadModuleOptions()
    },
    /**
     * 拉取模块选项（按已选项目过滤；多项目时合并去重，对齐 web loadModuleOptions）。
     */
    async loadModuleOptions() {
      this.moduleLoading = true
      try {
        const ids = this.projectIds.filter(Boolean)
        if (!ids.length) {
          const res = await listTicketModuleOptions()
          this.moduleOptions = Array.isArray(res && res.data) ? res.data : []
        } else {
          const responses = await Promise.all(ids.map((projectId) => listTicketModuleOptions({ projectId })))
          const moduleMap = new Map()
          responses.forEach((res) => {
            ((res && res.data) || []).forEach((item) => {
              const key = `${item.projectId || ''}-${item.moduleId}`
              if (item.moduleId && !moduleMap.has(key)) moduleMap.set(key, item)
            })
          })
          this.moduleOptions = Array.from(moduleMap.values())
        }
        // 过滤已失效的模块选择
        const validIds = new Set(this.moduleOptions.map((item) => item.moduleId))
        this.moduleIds = this.moduleIds.filter((id) => validIds.has(id))
      } catch (error) {
        this.moduleOptions = []
      } finally {
        this.moduleLoading = false
      }
    },
    /**
     * 模块选项显示标签（多项目时带项目名前缀，对齐 web formatModuleOptionLabel）。
     * @param {object} item 模块选项行
     * @returns {string} 显示标签
     */
    moduleOptionLabel(item) {
      if (this.projectIds.length <= 1) return item.moduleName || item.moduleId
      const project = this.projectOptions.find((p) => p.projectId === item.projectId)
      return project && project.projectName
        ? `${project.projectName} / ${item.moduleName}`
        : item.moduleName || item.moduleId
    },
    /**
     * 切换模块选中态。
     * @param {number} moduleId 模块 ID
     */
    toggleModule(moduleId) {
      const index = this.moduleIds.indexOf(moduleId)
      if (index >= 0) this.moduleIds.splice(index, 1)
      else this.moduleIds.push(moduleId)
    },
    /**
     * 清空已选模块并重查。
     */
    clearModules() {
      this.moduleIds = []
      this.modulePickerVisible = false
      this.fetchOverview()
      this.fetchTrend()
    },
    /**
     * 确认模块选择并重查。
     */
    confirmModules() {
      this.modulePickerVisible = false
      this.fetchOverview()
      this.fetchTrend()
    },
    /**
     * 切换分布块折叠状态。
     * @param {string} key 分布块键
     */
    toggleBlock(key) {
      const index = this.collapsedBlocks.indexOf(key)
      if (index >= 0) this.collapsedBlocks.splice(index, 1)
      else this.collapsedBlocks.push(key)
    },
    /**
     * 处理率格式化（0-1 小数 → 百分比文本）。
     * @param {number} value 比例值
     * @returns {string} 百分比文本
     */
    formatPercent(value) {
      const numeric = Number(value || 0)
      return `${(numeric * 100).toFixed(1)}%`
    }
  }
}
</script>

<style scoped>
.tstats-page {
  min-height: 100%;
  background-color: #f5f6fa;
  padding: 20rpx 24rpx 40rpx;
  box-sizing: border-box;
}
/* 筛选条 */
.filter-bar {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  gap: 12rpx;
  padding: 16rpx 20rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
}
.filter-chip {
  display: flex;
  align-items: center;
  padding: 10rpx 20rpx;
  border-radius: 30rpx;
  background-color: #f0f2f5;
  font-size: 24rpx;
  color: #606266;
}
.filter-chip.active {
  background-color: #ecf5ff;
  color: #409eff;
}
.chip-arrow {
  margin-left: 6rpx;
  font-size: 20rpx;
}
.filter-btn {
  margin-left: auto;
  padding: 10rpx 32rpx;
  border-radius: 30rpx;
  background-color: #409eff;
  font-size: 24rpx;
  color: #ffffff;
}
.time-config-tip {
  margin-top: 16rpx;
  padding: 14rpx 20rpx;
  border-radius: 12rpx;
  background-color: #f0f9eb;
  font-size: 24rpx;
  color: #67c23a;
}
/* 弹层 */
.popup-mask {
  position: fixed;
  inset: 0;
  background-color: rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: flex-end;
  z-index: 999;
}
.picker-body {
  width: 100%;
  max-height: 70vh;
  background-color: #ffffff;
  border-radius: 24rpx 24rpx 0 0;
  padding: 32rpx 32rpx calc(32rpx + env(safe-area-inset-bottom));
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
}
.picker-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 20rpx;
}
.picker-title {
  font-size: 32rpx;
  font-weight: 600;
  color: #303133;
}
.picker-clear {
  font-size: 26rpx;
  color: #909399;
}
.picker-tip {
  padding: 30rpx 0;
  text-align: center;
  font-size: 26rpx;
  color: #909399;
}
.picker-scroll {
  max-height: 50vh;
}
.picker-option-line {
  padding: 22rpx 8rpx;
  border-bottom: 1rpx solid #f0f2f5;
  font-size: 28rpx;
  color: #303133;
}
.picker-option-line.selected {
  color: #409eff;
  font-weight: 600;
}
.chip-select-row {
  display: flex;
  flex-wrap: wrap;
  margin-bottom: 20rpx;
}
.option-chip {
  padding: 10rpx 24rpx;
  margin: 0 16rpx 16rpx 0;
  border-radius: 28rpx;
  background-color: #f0f2f5;
  font-size: 24rpx;
  color: #606266;
}
.option-chip.selected {
  background-color: #ecf5ff;
  color: #409eff;
  font-weight: 600;
}
.drawer-field {
  margin-bottom: 24rpx;
}
.drawer-label {
  display: block;
  margin-bottom: 12rpx;
  font-size: 26rpx;
  font-weight: 600;
  color: #606266;
}
.drawer-date-row {
  display: flex;
  align-items: center;
}
.drawer-date {
  flex: 1;
  min-width: 0;
}
.drawer-date-value {
  height: 68rpx;
  line-height: 68rpx;
  padding: 0 20rpx;
  background-color: #f5f6fa;
  border-radius: 10rpx;
  font-size: 26rpx;
  color: #303133;
  text-align: center;
}
.drawer-date-value.placeholder {
  color: #c0c4cc;
}
.drawer-date-sep {
  flex-shrink: 0;
  margin: 0 12rpx;
  color: #c0c4cc;
  font-size: 26rpx;
}
.drawer-actions {
  display: flex;
  align-items: center;
  justify-content: flex-end;
  margin-top: 12rpx;
}
.drawer-btn {
  padding: 12rpx 40rpx;
  margin-left: 20rpx;
  border-radius: 10rpx;
  font-size: 26rpx;
}
.drawer-btn-reset {
  background-color: #f0f2f5;
  color: #606266;
}
.drawer-btn-apply {
  background-color: #409eff;
  color: #ffffff;
}
/* 概览指标 2×2 */
.metric-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 20rpx;
  margin-top: 20rpx;
}
.metric-card {
  width: calc((100% - 20rpx) / 2);
  box-sizing: border-box;
  padding: 24rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
  display: flex;
  flex-direction: column;
}
.metric-label {
  font-size: 24rpx;
  color: #606266;
}
.metric-value {
  margin-top: 10rpx;
  font-size: 40rpx;
  font-weight: 700;
  color: #303133;
}
.mode-tip {
  margin-top: 16rpx;
  padding: 14rpx 20rpx;
  border-radius: 12rpx;
  background-color: #ecf5ff;
  font-size: 24rpx;
  color: #409eff;
}
.loading-tip {
  display: flex;
  justify-content: center;
  padding: 80rpx 0;
  font-size: 26rpx;
  color: #909399;
}
/* 分布块 */
.dist-card {
  margin-top: 20rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
  overflow: hidden;
}
.dist-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 24rpx;
}
.dist-title {
  font-size: 28rpx;
  font-weight: 600;
  color: #303133;
}
.dist-arrow {
  font-size: 24rpx;
  color: #909399;
}
.dist-body {
  padding: 0 24rpx 20rpx;
}
.dist-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 14rpx 0;
  border-bottom: 1rpx solid #f5f6fa;
}
.dist-row:last-child {
  border-bottom: none;
}
.dist-label {
  flex: 1;
  min-width: 0;
  font-size: 26rpx;
  color: #606266;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  margin-right: 20rpx;
}
.dist-count {
  flex-shrink: 0;
  font-size: 26rpx;
  font-weight: 600;
  color: #303133;
}
.dist-empty {
  padding: 24rpx 0;
  text-align: center;
  font-size: 24rpx;
  color: #c0c4cc;
}
/* 趋势图卡片 */
.chart-card {
  margin-top: 20rpx;
  padding: 24rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
}
.chart-card-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 16rpx;
}
.chart-card-title {
  font-size: 28rpx;
  font-weight: 600;
  color: #303133;
}
.chart-refresh {
  font-size: 24rpx;
  color: #409eff;
}
.chart-tip {
  display: flex;
  justify-content: center;
  padding: 80rpx 0;
  font-size: 26rpx;
  color: #909399;
}
</style>
