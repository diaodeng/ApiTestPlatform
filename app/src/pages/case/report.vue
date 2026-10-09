<template>
  <view class="report-page">
    <!-- 摘要卡（报告模式展示报告信息 + 错误统计；历史模式展示用例名） -->
    <view class="summary-card">
      <view class="summary-top">
        <text class="summary-name">{{ summaryName }}</text>
        <view v-if="summaryStatus" class="status-tag" :class="`tag-${statusColor(summaryStatus, CASE_RUN_STATUS_OPTIONS)}`">
          <text>{{ statusLabel(summaryStatus, CASE_RUN_STATUS_OPTIONS) }}</text>
        </view>
      </view>
      <view class="summary-meta">
        <text class="meta-text">用例 {{ summaryTotal }} · 成功 {{ summarySuccess }}</text>
        <text v-if="summaryDuration" class="meta-text">耗时 {{ summaryDuration }}</text>
      </view>
      <view v-if="summaryStartAt" class="summary-meta">
        <text class="meta-text">{{ summaryStartAt }}</text>
      </view>
      <!-- 错误摘要（仅报告模式，加载成功后展示） -->
      <view v-if="errorSummary" class="summary-errors">
        <text class="error-chip" :class="{ 'error-chip-warn': errorSummary.failCaseCount > 0 }">
          失败 {{ errorSummary.failCaseCount ?? 0 }} / 成功 {{ errorSummary.successCaseCount ?? 0 }} / 共 {{ errorSummary.caseTotalCount ?? 0 }}
        </text>
        <text v-if="errorSummary.assertFailCount" class="error-chip">断言失败 {{ errorSummary.assertFailCount }}</text>
        <text v-if="errorSummary.exceptionCount" class="error-chip">异常 {{ errorSummary.exceptionCount }}</text>
      </view>
    </view>

    <!-- 搜索筛选条（对齐工单列表交互）：搜索框 + 模式专属chip + 状态chip + 「更多筛选」抽屉入口；
         低频条件（明细ID/执行ID/时间范围/执行方式）默认收起在抽屉中，入口角标显示生效数 -->
    <view class="filter-bar">
      <view class="search-box">
        <input
          v-model="searchName"
          class="search-input"
          type="text"
          placeholder="按名称模糊搜索"
          placeholder-class="input-placeholder"
          confirm-type="search"
          @confirm="doSearch"
        />
        <text v-if="searchName" class="search-clear" @click="clearName">✕</text>
      </view>
      <!-- 执行方式 chip：仅用例执行历史入口提供（报告明细无此筛选） -->
      <view v-if="runId" class="filter-chip" :class="{ active: runTypePickIndex > 0 }" @click="runTypePickerVisible = true">
        <text>{{ runTypeChipText }}</text>
        <text class="chip-arrow">▾</text>
      </view>
      <view class="filter-chip" :class="{ active: statusPickIndex > 0 }" @click="statusPickerVisible = true">
        <text>{{ statusChipText }}</text>
        <text class="chip-arrow">▾</text>
      </view>
      <!-- 更多筛选入口：角标显示抽屉内已生效条件数（明细ID/执行ID/时间范围） -->
      <view class="filter-chip filter-entry" :class="{ active: drawerFilterCount > 0 }" @click="drawerVisible = true">
        <text>筛选{{ drawerFilterCount ? `·${drawerFilterCount}` : '' }}</text>
        <text class="chip-arrow">▸</text>
      </view>
    </view>

    <!-- 状态选择弹层（单选，首项"全部状态"） -->
    <view v-if="statusPickerVisible" class="popup-mask" @click="statusPickerVisible = false">
      <view class="picker-body" @click.stop>
        <view class="picker-head">
          <text class="picker-title">状态</text>
          <text class="picker-clear" @click="pickStatus(0)">全部</text>
        </view>
        <scroll-view scroll-y class="picker-scroll">
          <view
            v-for="(label, idx) in statusPickLabels"
            :key="`st${idx}`"
            class="picker-option-line"
            :class="{ selected: statusPickIndex === idx }"
            @click="pickStatus(idx)"
          >
            <text>{{ label }}</text>
          </view>
        </scroll-view>
      </view>
    </view>

    <!-- 执行方式选择弹层（单选，首项"全部方式"；仅用例执行历史入口使用） -->
    <view v-if="runTypePickerVisible" class="popup-mask" @click="runTypePickerVisible = false">
      <view class="picker-body" @click.stop>
        <view class="picker-head">
          <text class="picker-title">执行方式</text>
          <text class="picker-clear" @click="pickRunType(0)">全部</text>
        </view>
        <scroll-view scroll-y class="picker-scroll">
          <view
            v-for="(label, idx) in runTypePickLabels"
            :key="`rt${idx}`"
            class="picker-option-line"
            :class="{ selected: runTypePickIndex === idx }"
            @click="pickRunType(idx)"
          >
            <text>{{ label }}</text>
          </view>
        </scroll-view>
      </view>
    </view>

    <!-- 更多筛选抽屉：明细ID / 执行ID（报告模式）/ 时间范围（低频条件统一收口） -->
    <view v-if="drawerVisible" class="popup-mask" @click="drawerVisible = false">
      <view class="picker-body" @click.stop>
        <view class="picker-head">
          <text class="picker-title">更多筛选</text>
          <text class="picker-clear" @click="doReset">重置</text>
        </view>
        <scroll-view scroll-y class="picker-scroll">
          <view class="drawer-field">
            <text class="drawer-label">明细ID</text>
            <input
              v-model="searchDetailId"
              class="drawer-input"
              type="number"
              placeholder="执行明细的 detailId，精确匹配"
              placeholder-class="input-placeholder"
            />
          </view>
          <view v-if="reportId" class="drawer-field">
            <text class="drawer-label">执行ID</text>
            <input
              v-model="searchRunId"
              class="drawer-input"
              type="number"
              placeholder="用例/接口的 runId，精确匹配"
              placeholder-class="input-placeholder"
            />
          </view>
          <view class="drawer-field">
            <text class="drawer-label">执行开始时间</text>
            <view class="drawer-date-row">
              <picker class="drawer-date" mode="date" :value="searchBeginDate" @change="onBeginDatePick">
                <view class="drawer-date-value" :class="{ placeholder: !searchBeginDate }">
                  {{ searchBeginDate || '开始日期' }}
                </view>
              </picker>
              <text class="drawer-date-sep">~</text>
              <picker class="drawer-date" mode="date" :value="searchEndDate" @change="onEndDatePick">
                <view class="drawer-date-value" :class="{ placeholder: !searchEndDate }">
                  {{ searchEndDate || '结束日期' }}
                </view>
              </picker>
            </view>
          </view>
        </scroll-view>
        <view class="drawer-actions">
          <text class="filter-btn filter-btn-reset" @click="drawerVisible = false">取消</text>
          <text class="filter-btn filter-btn-search" @click="doSearch">查询</text>
        </view>
      </view>
    </view>

    <!-- 明细列表：点击进入结果详情 -->
    <view>
      <view v-for="item in detailList" :key="item.detailId" class="item-card" @click="goDetail(item)">
        <view class="card-top">
          <text class="item-name">{{ item.runName || `明细${item.detailId}` }}</text>
          <view class="status-tag" :class="`tag-${statusColor(item.status, CASE_RUN_STATUS_OPTIONS)}`">
            <text>{{ statusLabel(item.status, CASE_RUN_STATUS_OPTIONS) }}</text>
          </view>
        </view>
        <view class="card-meta">
          <text class="meta-text">{{ formatTime(item.runStartTime) }} ~ {{ formatTime(item.runEndTime) }}</text>
        </view>
        <view class="card-meta">
          <text class="meta-text">耗时 {{ formatDuration(item.runDuration) }}</text>
          <text class="meta-text">ID {{ item.detailId }}</text>
        </view>
      </view>

      <view v-if="!loading && detailList.length === 0" class="empty-box">
        <text class="empty-text">{{ emptyText }}</text>
      </view>
      <view v-else class="load-more-box">
        <text class="load-more-text">{{ loadMoreText }}</text>
      </view>
    </view>
  </view>
</template>

<script setup>
/**
 * 报告执行明细页（双模式）：
 * - 报告模式（?reportId=&name=&status=&total=&success=&startAt=&duration=）：
 *   展示报告摘要 + 错误统计（GET /hrm/report/{id}/errorSummary），
 *   明细列表 GET /hrm/runner/runHistoryList?reportId=xxx（后端要求 reportId/runId 至少传一）；
 * - 历史模式（?runId=&name=）：某用例的历史执行明细（单用例执行 runId=caseId）。
 * 支持筛选：runName 模糊、detailId 精确、status 精确、runStartTime 时间范围（detailBeginTime/detailEndTime，
 * 后端按日闭区间过滤，YYYY-MM-DD）。点击明细进入结果详情页（pages/case/run-detail）。
 */
import { ref, computed } from 'vue'
import { onLoad, onPullDownRefresh, onReachBottom } from '@dcloudio/uni-app'
import { listRunHistory, getReportErrorSummary } from '../../api/case'
import {
  CASE_RUN_STATUS_OPTIONS,
  CASE_RUN_TYPE_OPTIONS,
  getCaseRunStatusColor,
  getCaseRunStatusLabel,
  ROUTE_CASE_RUN_DETAIL
} from '../../constants'

const PAGE_SIZE = 15

/** 查询模式与过滤条件 */
const reportId = ref(null)
const runId = ref(null)
/** 摘要信息（报告模式由列表页 query 带入；历史模式只展示名称） */
const summaryName = ref('')
const summaryStatus = ref(null)
const summaryTotal = ref('-')
const summarySuccess = ref('-')
const summaryStartAt = ref('')
const summaryDuration = ref('')
/** 错误摘要（仅报告模式） */
const errorSummary = ref(null)

/** 搜索条件（输入态，点「搜索/查询」后同步到 applied 生效，避免输入过程反复触发查询） */
const searchName = ref('')
const searchDetailId = ref('')
/** 报告模式专属：按执行ID（runId）精确搜索（更多筛选抽屉内） */
const searchRunId = ref('')
/** 执行方式筛选：index 绑定，0 为"全部方式"（顶部 chip 单选弹层） */
const runTypePickIndex = ref(0)
/** 状态筛选：index 绑定，0 为"全部状态"，其余对应 CASE_RUN_STATUS_OPTIONS（顶部 chip 单选弹层） */
const statusPickIndex = ref(0)
const searchBeginDate = ref('')
const searchEndDate = ref('')
/** 已生效的搜索条件（fetchList 实际使用） */
const applied = ref({ name: '', detailId: '', runId: '', runType: null, status: null, beginDate: '', endDate: '' })

/** 弹层/抽屉可见性：状态、执行方式单选弹层与更多筛选抽屉 */
const statusPickerVisible = ref(false)
const runTypePickerVisible = ref(false)
const drawerVisible = ref(false)

/** 明细分页状态 */
const detailList = ref([])
const pageNum = ref(1)
const total = ref(0)
const loading = ref(false)

/** 状态选项文案（首项为"全部状态"） */
const statusPickLabels = computed(() => ['全部状态', ...CASE_RUN_STATUS_OPTIONS.map((item) => item.label)])

/** 执行方式选项文案（首项为"全部方式"） */
const runTypePickLabels = computed(() => ['全部方式', ...CASE_RUN_TYPE_OPTIONS.map((item) => item.label)])

/** 状态 chip 文案：未选显示"状态"，已选显示所选状态名（对齐项目 chip 交互） */
const statusChipText = computed(() => (statusPickIndex.value > 0 ? statusPickLabels.value[statusPickIndex.value] : '状态'))

/** 执行方式 chip 文案：未选显示"执行方式"，已选显示所选方式名 */
const runTypeChipText = computed(() => (runTypePickIndex.value > 0 ? runTypePickLabels.value[runTypePickIndex.value] : '执行方式'))

/** 更多筛选抽屉内已生效条件数（明细ID/执行ID/时间范围，用于入口角标） */
const drawerFilterCount = computed(() => {
  let count = 0
  if (applied.value.detailId) count += 1
  if (applied.value.runId) count += 1
  if (applied.value.beginDate || applied.value.endDate) count += 1
  return count
})

/** 摘要标题：历史模式加前缀区分 */
const summaryTitle = computed(() => summaryName.value || (reportId.value ? `报告${reportId.value}` : `用例${runId.value}`))

/** 空态文案 */
const emptyText = computed(() => '暂无执行明细')

/** 加载更多文案 */
const loadMoreText = computed(() => {
  if (loading.value) return '加载中...'
  if (detailList.value.length >= total.value && total.value > 0) return '没有更多了'
  return '上拉加载更多'
})

/**
 * 格式化时间显示。
 * @param {string} value 时间字符串
 * @returns {string} 可读文本
 */
function formatTime(value) {
  if (!value) return '-'
  return String(value).replace('T', ' ').slice(0, 19)
}

/**
 * 格式化耗时（秒）。
 * @param {number} seconds 耗时秒
 * @returns {string} 可读文本
 */
function formatDuration(seconds) {
  if (seconds == null) return '-'
  const value = Number(seconds)
  if (!Number.isFinite(value)) return '-'
  if (value < 60) return `${Math.round(value * 10) / 10}s`
  return `${Math.floor(value / 60)}m${Math.round(value % 60)}s`
}

/** 状态标签文案（模板用） */
function statusLabel(value, options) {
  return getCaseRunStatusLabel(value, options)
}

/** 状态标签配色（模板用） */
function statusColor(value, options) {
  return getCaseRunStatusColor(value, options)
}

/**
 * 执行方式弹层单选回调（index 0 为全部；选择后立即应用查询并关闭弹层）。
 * @param {number} idx 选项下标
 */
function pickRunType(idx) {
  runTypePickIndex.value = idx
  runTypePickerVisible.value = false
  doSearch()
}

/**
 * 状态弹层单选回调（index 0 为全部；选择后立即应用查询并关闭弹层）。
 * @param {number} idx 选项下标
 */
function pickStatus(idx) {
  statusPickIndex.value = idx
  statusPickerVisible.value = false
  doSearch()
}

/** 清空名称搜索框并立即应用 */
function clearName() {
  searchName.value = ''
  doSearch()
}

/** 开始日期 picker 回调（抽屉内，点查询才生效） */
function onBeginDatePick(e) {
  searchBeginDate.value = e.detail.value || ''
}

/** 结束日期 picker 回调（抽屉内，点查询才生效） */
function onEndDatePick(e) {
  searchEndDate.value = e.detail.value || ''
}

/**
 * 应用搜索：把输入态条件同步到 applied 并回到第一页重新查询，同时关闭抽屉。
 * 名称与弹层选择（状态/执行方式）改动即生效；抽屉内条件（明细ID/执行ID/时间范围）点「查询」生效。
 */
function doSearch() {
  applied.value = {
    name: searchName.value.trim(),
    detailId: searchDetailId.value.trim(),
    // 报告模式专属：执行ID（runId）精确筛选；仅报告模式生效（历史模式抽屉不渲染该输入框）
    runId: reportId.value ? searchRunId.value.trim() : '',
    // 执行方式（runType）筛选：仅用例执行历史入口生效（报告明细不渲染该 chip，不传该条件）
    runType: (runId.value && runTypePickIndex.value > 0)
      ? CASE_RUN_TYPE_OPTIONS[runTypePickIndex.value - 1].value
      : null,
    status: statusPickIndex.value > 0 ? CASE_RUN_STATUS_OPTIONS[statusPickIndex.value - 1].value : null,
    beginDate: searchBeginDate.value,
    endDate: searchEndDate.value
  }
  drawerVisible.value = false
  fetchList({ reset: true })
}

/**
 * 重置搜索：清空输入态与已生效条件并重新查询，同时关闭抽屉。
 */
function doReset() {
  searchName.value = ''
  searchDetailId.value = ''
  searchRunId.value = ''
  runTypePickIndex.value = 0
  statusPickIndex.value = 0
  searchBeginDate.value = ''
  searchEndDate.value = ''
  applied.value = { name: '', detailId: '', runId: '', runType: null, status: null, beginDate: '', endDate: '' }
  drawerVisible.value = false
  fetchList({ reset: true })
}

/**
 * 分页查询执行明细（附加搜索条件；reportId 与 runId 必传由 onLoad 保证）。
 * @param {object} [options] { reset: 回到第一页 }
 */
async function fetchList({ reset = false } = {}) {
  if (loading.value) return
  if (reset) pageNum.value = 1
  loading.value = true
  try {
    const query = { pageNum: pageNum.value, pageSize: PAGE_SIZE }
    if (reportId.value) query.reportId = reportId.value
    if (runId.value) query.runId = runId.value
    // 搜索条件（后端 camelCase 别名：runName 模糊 / detailId 精确 / runId 精确 /
    // runType 精确 / status 精确 / 时间范围按日闭区间）
    if (applied.value.name) query.runName = applied.value.name
    if (applied.value.detailId) query.detailId = applied.value.detailId
    if (applied.value.runId) query.runId = applied.value.runId
    if (applied.value.runType != null) query.runType = applied.value.runType
    if (applied.value.status != null) query.status = applied.value.status
    if (applied.value.beginDate) query.detailBeginTime = applied.value.beginDate
    if (applied.value.endDate) query.detailEndTime = applied.value.endDate
    const res = await listRunHistory(query)
    const rows = res.rows || []
    total.value = Number(res.total || 0)
    detailList.value = reset ? rows : detailList.value.concat(rows)
    pageNum.value += 1
  } catch (error) {
    if (reset) detailList.value = []
  } finally {
    loading.value = false
  }
}

/** 拉取报告错误摘要（仅报告模式，失败静默）。
 *  注意：该接口后端用 model_content 展开，统计字段在响应顶层（无 data 包裹），兼容两种读取。 */
async function loadErrorSummary() {
  if (!reportId.value) return
  try {
    const res = await getReportErrorSummary(reportId.value)
    errorSummary.value = (res && (res.data || res)) || null
  } catch (error) {
    errorSummary.value = null
  }
}

/**
 * 进入结果详情页。
 * @param {object} item 明细行
 */
function goDetail(item) {
  uni.navigateTo({
    url: `${ROUTE_CASE_RUN_DETAIL}?detailId=${item.detailId}&runName=${encodeURIComponent(item.runName || '')}`
  })
}

// 页面加载：解析路由参数（reportId 与 runId 二选一）
onLoad((options) => {
  if (options && options.reportId) {
    reportId.value = options.reportId
    summaryName.value = decodeURIComponent(options.name || '')
    summaryStatus.value = options.status ? Number(options.status) : null
    summaryTotal.value = options.total || '-'
    summarySuccess.value = options.success || '-'
    summaryStartAt.value = decodeURIComponent(options.startAt || '')
    summaryDuration.value = decodeURIComponent(options.duration || '')
    loadErrorSummary()
  } else if (options && options.runId) {
    runId.value = options.runId
    summaryName.value = decodeURIComponent(options.name || '')
  }
  fetchList({ reset: true })
})

// 原生下拉刷新
onPullDownRefresh(() => {
  Promise.all([fetchList({ reset: true }), loadErrorSummary()]).finally(() => uni.stopPullDownRefresh())
})

// 触底翻页
onReachBottom(() => {
  if (detailList.value.length >= total.value && total.value > 0) return
  fetchList()
})
</script>

<style scoped>
.report-page {
  min-height: 100vh;
  background-color: #f5f6fa;
  padding: 20rpx 0 40rpx;
}
/* 摘要卡 */
.summary-card {
  margin: 0 24rpx 8rpx;
  padding: 24rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
}
.summary-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.summary-name {
  flex: 1;
  min-width: 0;
  font-size: 30rpx;
  font-weight: 600;
  color: #303133;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.summary-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 12rpx;
}
.meta-text {
  font-size: 26rpx;
  color: #909399;
}
.summary-errors {
  display: flex;
  flex-wrap: wrap;
  margin-top: 14rpx;
}
.error-chip {
  padding: 6rpx 16rpx;
  margin: 0 12rpx 12rpx 0;
  border-radius: 8rpx;
  background-color: #f0f2f5;
  font-size: 22rpx;
  color: #606266;
}
.error-chip-warn {
  background-color: #fef0f0;
  color: #f56c6c;
}
/* 搜索筛选条（对齐工单列表/用例列表 chip 交互） */
.filter-bar {
  display: flex;
  align-items: center;
  margin: 20rpx 24rpx 0;
  padding: 16rpx 20rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
}
.search-box {
  flex: 1;
  min-width: 0;
  display: flex;
  align-items: center;
  height: 64rpx;
  padding: 0 20rpx;
  background-color: #f0f2f5;
  border-radius: 32rpx;
}
.search-input {
  flex: 1;
  min-width: 0;
  font-size: 26rpx;
  color: #303133;
}
.input-placeholder {
  color: #c0c4cc;
}
.search-clear {
  padding: 0 4rpx 0 8rpx;
  font-size: 26rpx;
  color: #909399;
}
/* 筛选 chip：未选中灰底，选中蓝底（对齐项目 chip） */
.filter-chip {
  flex-shrink: 0;
  margin-left: 16rpx;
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
/* 弹层（状态/执行方式单选 + 更多筛选抽屉，样式对齐用例页项目弹层） */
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
/* 更多筛选抽屉字段 */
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
.drawer-input {
  height: 68rpx;
  padding: 0 20rpx;
  background-color: #f5f6fa;
  border-radius: 10rpx;
  font-size: 26rpx;
  color: #303133;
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
/* 搜索/查询按钮（弹层与抽屉共用） */
.filter-btn {
  padding: 12rpx 40rpx;
  margin-left: 20rpx;
  border-radius: 10rpx;
  font-size: 26rpx;
}
.filter-btn-reset {
  background-color: #f0f2f5;
  color: #606266;
}
.filter-btn-search {
  background-color: #409eff;
  color: #ffffff;
}
/* 明细卡片 */
.item-card {
  margin: 20rpx 24rpx 0;
  padding: 24rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
}
.card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.item-name {
  flex: 1;
  min-width: 0;
  font-size: 28rpx;
  font-weight: 600;
  color: #303133;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.card-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-top: 12rpx;
}
.status-tag {
  padding: 4rpx 16rpx;
  border-radius: 8rpx;
  font-size: 22rpx;
  flex-shrink: 0;
  margin-left: 12rpx;
}
.tag-success {
  background-color: #f0f9eb;
  color: #67c23a;
}
.tag-danger {
  background-color: #fef0f0;
  color: #f56c6c;
}
.tag-warning {
  background-color: #fdf6ec;
  color: #e6a23c;
}
.tag-info {
  background-color: #f0f2f5;
  color: #909399;
}
.tag-primary {
  background-color: #ecf5ff;
  color: #409eff;
}
.tag-running {
  background-color: #ecf5ff;
  color: #409eff;
}
.empty-box {
  padding: 120rpx 0;
  display: flex;
  justify-content: center;
}
.empty-text {
  font-size: 28rpx;
  color: #909399;
}
.load-more-box {
  padding: 24rpx 0;
  display: flex;
  justify-content: center;
}
.load-more-text {
  font-size: 24rpx;
  color: #c0c4cc;
}
</style>
