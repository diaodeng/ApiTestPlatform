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
 * 点击明细进入结果详情页（pages/case/run-detail）。
 */
import { ref, computed } from 'vue'
import { onLoad, onPullDownRefresh, onReachBottom } from '@dcloudio/uni-app'
import { listRunHistory, getReportErrorSummary } from '../../api/case'
import {
  CASE_RUN_STATUS_OPTIONS,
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

/** 明细分页状态 */
const detailList = ref([])
const pageNum = ref(1)
const total = ref(0)
const loading = ref(false)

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
 * 分页查询执行明细。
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

/** 拉取报告错误摘要（仅报告模式，失败静默） */
async function loadErrorSummary() {
  if (!reportId.value) return
  try {
    const res = await getReportErrorSummary(reportId.value)
    errorSummary.value = res.data || null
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
