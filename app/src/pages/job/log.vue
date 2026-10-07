<template>
  <view class="log-page">
    <!-- 搜索栏：按任务名称模糊搜索（从任务列表进入时预填当前任务） -->
    <view class="search-bar">
      <view class="search-box">
        <text class="search-icon">🔍</text>
        <input
          v-model="keyword"
          class="search-input"
          confirm-type="search"
          placeholder="搜索任务名称"
          placeholder-class="input-placeholder"
          @confirm="onSearch"
        />
        <text v-if="keyword" class="search-clear" @click="onClearSearch">✕</text>
      </view>
    </view>

    <!-- 筛选操作条：执行状态 + 触发方式 -->
    <view class="filter-actions">
      <view class="action-chip" :class="{ active: statusFilter }" @click="statusPickerVisible = true">
        <text>{{ statusFilterText }}</text>
        <text class="chip-arrow">▾</text>
      </view>
      <view class="action-chip" :class="{ active: triggerFilter }" @click="triggerPickerVisible = true">
        <text>{{ triggerFilterText }}</text>
        <text class="chip-arrow">▾</text>
      </view>
    </view>

    <!-- 执行状态筛选弹层（单选） -->
    <view v-if="statusPickerVisible" class="popup-mask" @click="statusPickerVisible = false">
      <view class="picker-body" @click.stop>
        <view class="picker-head">
          <text class="picker-title">执行状态</text>
          <text class="picker-clear" @click="draftStatus = ''">重置</text>
        </view>
        <view class="picker-options">
          <view class="picker-option" :class="{ selected: !draftStatus }" @click="draftStatus = ''">
            <text>全部</text>
          </view>
          <view
            v-for="option in JOB_STATUS_OPTIONS"
            :key="option.value"
            class="picker-option"
            :class="{ selected: draftStatus === option.value }"
            @click="draftStatus = option.value"
          >
            <text>{{ option.label }}</text>
          </view>
        </view>
        <view class="popup-actions">
          <button class="popup-btn" @click="statusPickerVisible = false">取消</button>
          <button class="popup-btn primary" @click="applyStatusFilter">确定</button>
        </view>
      </view>
    </view>

    <!-- 触发方式筛选弹层（单选） -->
    <view v-if="triggerPickerVisible" class="popup-mask" @click="triggerPickerVisible = false">
      <view class="picker-body" @click.stop>
        <view class="picker-head">
          <text class="picker-title">触发方式</text>
          <text class="picker-clear" @click="draftTrigger = ''">重置</text>
        </view>
        <view class="picker-options">
          <view class="picker-option" :class="{ selected: !draftTrigger }" @click="draftTrigger = ''">
            <text>全部</text>
          </view>
          <view
            v-for="option in JOB_TRIGGER_TYPE_OPTIONS"
            :key="option.value"
            class="picker-option"
            :class="{ selected: draftTrigger === option.value }"
            @click="draftTrigger = option.value"
          >
            <text>{{ option.label }}</text>
          </view>
        </view>
        <view class="popup-actions">
          <button class="popup-btn" @click="triggerPickerVisible = false">取消</button>
          <button class="popup-btn primary" @click="applyTriggerFilter">确定</button>
        </view>
      </view>
    </view>

    <!-- 日志列表：点击行展开执行详情 -->
    <view>
      <view
        v-for="log in logList"
        :key="log.logId"
        class="log-card"
        @click="toggleExpand(log)"
      >
        <view class="card-top">
          <text class="log-name">{{ log.taskName || log.taskKey }}</text>
          <view class="status-tag" :class="`tag-${jobStatusColorType(log.status)}`">
            <text>{{ jobStatusLabel(log.status) }}</text>
          </view>
        </view>
        <view class="card-meta">
          <text class="meta-text">{{ triggerLabel(log.triggerType) }}</text>
          <text class="meta-text">{{ formatTime(log.startedAt) }}</text>
        </view>
        <view v-if="log.message && !isExpanded(log)" class="card-message">
          <text class="message-text">{{ log.message }}</text>
        </view>

        <!-- 展开详情：完整消息 / 异常信息 / 耗时 / Celery 任务号 / 追踪ID -->
        <view v-if="isExpanded(log)" class="detail-box">
          <view class="detail-row"><text class="detail-label">执行耗时</text><text class="detail-value">{{ formatDuration(log.durationMs) }}</text></view>
          <view class="detail-row"><text class="detail-label">结束时间</text><text class="detail-value">{{ formatTime(log.finishedAt) }}</text></view>
          <view class="detail-row"><text class="detail-label">调度描述</text><text class="detail-value">{{ log.scheduleDesc || '-' }}</text></view>
          <view class="detail-row"><text class="detail-label">Celery ID</text><text class="detail-value code" selectable>{{ log.celeryTaskId || '-' }}</text></view>
          <view class="detail-row"><text class="detail-label">追踪ID</text><text class="detail-value code" selectable>{{ log.traceId || '-' }}</text></view>
          <view v-if="log.taskArgs && log.taskArgs !== '[]'" class="detail-row"><text class="detail-label">参数 args</text><text class="detail-value code" selectable>{{ log.taskArgs }}</text></view>
          <view v-if="log.taskKwargs && log.taskKwargs !== '{}'" class="detail-row"><text class="detail-label">参数 kwargs</text><text class="detail-value code" selectable>{{ log.taskKwargs }}</text></view>
          <view v-if="log.message" class="detail-row"><text class="detail-label">消息</text><text class="detail-value pre" selectable>{{ log.message }}</text></view>
          <view v-if="log.exceptionInfo" class="detail-row"><text class="detail-label">异常信息</text><text class="detail-value pre exception" selectable>{{ log.exceptionInfo }}</text></view>
        </view>
      </view>

      <!-- 空态 / 加载态 / 没有更多 -->
      <view v-if="!loading && logList.length === 0" class="empty-box">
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
 * 定时任务执行日志页（移动端只读裁剪版，双作用域复用）。
 * 作用域由页面参数 scope 决定：scope=sys（默认）走 /monitor/jobLog/list；
 * scope=qtr 走 /qtr/jobLog/list（QTR 业务任务日志，仅本人/本部门可见）。
 * 功能范围：
 * - 执行日志分页浏览（任务名搜索、执行状态与触发方式筛选）；
 * - 支持从任务列表页携带 taskId 进入（只看该任务的日志）；
 * - 点击日志行展开执行详情（完整消息、异常堆栈、Celery 任务号、追踪 ID、任务参数）。
 * 刻意不做：日志删除/清空/导出（web 端完成）。
 * 注意：argsJson/kwargsJson 后端序列化为 taskArgs/taskKwargs（JobLogModel camelCase 别名）。
 */
import { ref, computed } from 'vue'
import { onLoad, onPullDownRefresh, onReachBottom } from '@dcloudio/uni-app'
import { listJobLog } from '../../api/job'
import { listQtrJobLog } from '../../api/qtrJob'
import {
  JOB_STATUS_OPTIONS,
  JOB_TRIGGER_TYPE_OPTIONS,
  getJobStatusLabel,
  getJobStatusColorType,
  getJobTriggerTypeLabel
} from '../../constants'

const PAGE_SIZE = 20

/** 页面作用域：sys=系统级定时任务（默认）；qtr=QTR 业务任务 */
const scope = ref('sys')

/**
 * 当前作用域的日志接口（onLoad 时按 scope 装配，页面加载后不再变化）。
 * 两套 API 函数签名一致，调用方无需感知作用域差异。
 */
let logApi = listJobLog

/** 日志列表与分页状态 */
const logList = ref([])
const pageNum = ref(1)
const total = ref(0)
const loading = ref(false)
/** 任务过滤：从任务列表页进入时携带，只看该任务 */
const taskId = ref(null)
/** 搜索关键字（任务名称） */
const keyword = ref('')
/** 查询条件草稿与生效值分离：确定后才应用 */
const statusFilter = ref('')
const triggerFilter = ref('')
const statusPickerVisible = ref(false)
const triggerPickerVisible = ref(false)
const draftStatus = ref('')
const draftTrigger = ref('')
/** 当前展开详情的日志ID */
const expandedId = ref(null)

/** 执行状态筛选 chip 文案 */
const statusFilterText = computed(() => {
  if (!statusFilter.value) return '执行状态'
  return jobStatusLabel(statusFilter.value)
})

/** 触发方式筛选 chip 文案 */
const triggerFilterText = computed(() => {
  if (!triggerFilter.value) return '触发方式'
  return triggerLabel(triggerFilter.value)
})

/** 空态文案 */
const emptyText = computed(() =>
  keyword.value || statusFilter.value || triggerFilter.value
    ? '没有符合条件的日志'
    : '暂无执行日志'
)

/** 加载更多文案 */
const loadMoreText = computed(() => {
  if (loading.value) return '加载中...'
  if (logList.value.length >= total.value && total.value > 0) return '没有更多了'
  return '上拉加载更多'
})

/**
 * 格式化时间显示（datetime 字符串截取到秒）。
 * @param {string} value 时间字符串
 * @returns {string} 形如 2026-10-07 12:30:00 的文本，空值返回 '-'
 */
function formatTime(value) {
  if (!value) return '-'
  return String(value).replace('T', ' ').slice(0, 19)
}

/**
 * 格式化执行耗时。
 * @param {number} ms 耗时毫秒
 * @returns {string} 可读文本
 */
function formatDuration(ms) {
  if (ms == null) return '-'
  if (ms < 1000) return `${ms}ms`
  const seconds = Math.round(ms / 100) / 10
  if (seconds < 60) return `${seconds}s`
  const minutes = Math.floor(seconds / 60)
  return `${minutes}m${Math.round(seconds % 60)}s`
}

/** 执行状态标签 */
function jobStatusLabel(value) {
  return getJobStatusLabel(value)
}

/** 执行状态配色类型 */
function jobStatusColorType(value) {
  return getJobStatusColorType(value)
}

/** 触发方式标签 */
function triggerLabel(value) {
  return getJobTriggerTypeLabel(value)
}

/** 当前行是否展开 */
function isExpanded(log) {
  return expandedId.value !== null && expandedId.value === log.logId
}

/**
 * 切换行展开/收起。
 * @param {object} log 日志行
 */
function toggleExpand(log) {
  expandedId.value = isExpanded(log) ? null : log.logId
}

/**
 * 拉取日志列表（首页重置或追加分页）。
 * @param {object} [options] { reset: true 时回到第一页 }
 */
async function fetchList({ reset = false } = {}) {
  if (loading.value) return
  if (reset) pageNum.value = 1
  loading.value = true
  try {
    const query = {
      pageNum: pageNum.value,
      pageSize: PAGE_SIZE
    }
    if (taskId.value) query.taskId = taskId.value
    if (keyword.value.trim()) query.taskName = keyword.value.trim()
    if (statusFilter.value) query.status = statusFilter.value
    if (triggerFilter.value) query.triggerType = triggerFilter.value
    const res = await logApi(query)
    const rows = res.rows || []
    total.value = Number(res.total || 0)
    logList.value = reset ? rows : logList.value.concat(rows)
    pageNum.value += 1
  } catch (error) {
    // 请求封装已统一 toast 错误，这里保留空态兜底
    if (reset) logList.value = []
  } finally {
    loading.value = false
  }
}

/** 搜索确认：回到第一页重新查询 */
function onSearch() {
  fetchList({ reset: true })
}

/** 清空搜索词并重查 */
function onClearSearch() {
  keyword.value = ''
  fetchList({ reset: true })
}

/** 应用执行状态筛选 */
function applyStatusFilter() {
  statusFilter.value = draftStatus.value
  statusPickerVisible.value = false
  fetchList({ reset: true })
}

/** 应用触发方式筛选 */
function applyTriggerFilter() {
  triggerFilter.value = draftTrigger.value
  triggerPickerVisible.value = false
  fetchList({ reset: true })
}

// 页面加载：解析任务列表页带入的过滤参数与作用域参数
onLoad((options) => {
  if (options && options.taskId) {
    taskId.value = options.taskId
  }
  if (options && options.taskName) {
    keyword.value = decodeURIComponent(options.taskName)
  }
  if (options && options.scope === 'qtr') {
    scope.value = 'qtr'
    logApi = listQtrJobLog
    // 共用页面按作用域动态修正导航栏标题
    uni.setNavigationBarTitle({ title: 'QTR执行日志' })
  }
  fetchList({ reset: true })
})

// 原生页下拉刷新
onPullDownRefresh(() => {
  fetchList({ reset: true }).finally(() => uni.stopPullDownRefresh())
})

// 页面滚动到底加载下一页
onReachBottom(() => {
  if (logList.value.length >= total.value && total.value > 0) return
  fetchList()
})
</script>

<style scoped>
.log-page {
  min-height: 100vh;
  background-color: #f5f6fa;
  padding-bottom: 40rpx;
}
.search-bar {
  padding: 16rpx 24rpx;
  background-color: #ffffff;
}
.search-box {
  display: flex;
  align-items: center;
  height: 72rpx;
  padding: 0 24rpx;
  background-color: #f0f2f5;
  border-radius: 36rpx;
}
.search-icon {
  font-size: 26rpx;
  margin-right: 12rpx;
}
.search-input {
  flex: 1;
  font-size: 28rpx;
}
.search-clear {
  padding: 0 8rpx;
  font-size: 28rpx;
  color: #909399;
}
.input-placeholder {
  color: #c0c4cc;
}
.filter-actions {
  display: flex;
  align-items: center;
  padding: 14rpx 24rpx;
  background-color: #ffffff;
  border-bottom: 1rpx solid #ebeef5;
}
.action-chip {
  display: flex;
  align-items: center;
  padding: 10rpx 22rpx;
  margin-right: 18rpx;
  border-radius: 30rpx;
  background-color: #f0f2f5;
  font-size: 26rpx;
  color: #606266;
}
.action-chip.active {
  background-color: #ecf5ff;
  color: #409eff;
  font-weight: 500;
}
.chip-arrow {
  margin-left: 8rpx;
  font-size: 20rpx;
}
/* 筛选弹层（底部抽屉样式，与任务列表页一致） */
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
  max-height: 75vh;
  overflow-y: auto;
  background-color: #ffffff;
  border-radius: 24rpx 24rpx 0 0;
  padding: 32rpx 32rpx calc(32rpx + env(safe-area-inset-bottom));
  box-sizing: border-box;
}
.picker-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 24rpx;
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
.picker-options {
  display: flex;
  flex-wrap: wrap;
}
.picker-option {
  padding: 12rpx 24rpx;
  margin: 0 16rpx 16rpx 0;
  border-radius: 8rpx;
  background-color: #f0f2f5;
  font-size: 26rpx;
  color: #606266;
}
.picker-option.selected {
  background-color: #409eff;
  color: #ffffff;
}
.popup-actions {
  display: flex;
  margin-top: 20rpx;
}
.popup-btn {
  flex: 1;
  margin: 0 12rpx;
  height: 80rpx;
  line-height: 80rpx;
  border-radius: 12rpx;
  font-size: 28rpx;
  background-color: #f0f2f5;
  color: #303133;
}
.popup-btn.primary {
  background-color: #409eff;
  color: #ffffff;
}
/* 日志卡片 */
.log-card {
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
.log-name {
  flex: 1;
  min-width: 0;
  font-size: 30rpx;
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
  margin-top: 14rpx;
}
.meta-text {
  font-size: 26rpx;
  color: #909399;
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
.card-message {
  margin-top: 12rpx;
  padding: 12rpx 16rpx;
  background-color: #f8f9fb;
  border-radius: 8rpx;
}
.message-text {
  font-size: 24rpx;
  color: #606266;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
}
/* 展开详情 */
.detail-box {
  margin-top: 14rpx;
  padding-top: 14rpx;
  border-top: 1rpx solid #f0f2f5;
}
.detail-row {
  display: flex;
  margin-bottom: 16rpx;
}
.detail-label {
  width: 170rpx;
  flex-shrink: 0;
  font-size: 26rpx;
  color: #909399;
}
.detail-value {
  flex: 1;
  min-width: 0;
  font-size: 26rpx;
  color: #303133;
  word-break: break-all;
}
.detail-value.code {
  font-family: monospace;
  font-size: 24rpx;
  color: #606266;
}
.detail-value.pre {
  white-space: pre-wrap;
  font-size: 24rpx;
  color: #606266;
}
.detail-value.exception {
  color: #f56c6c;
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
