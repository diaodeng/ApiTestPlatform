<template>
  <view class="list-page">
    <!-- 搜索栏（原生 input 实现，避免引入 uni-ui 依赖） -->
    <view class="search-bar">
      <view class="search-box">
        <text class="search-icon">🔍</text>
        <input
          v-model="keyword"
          class="search-input"
          confirm-type="search"
          placeholder="搜索工单编号/标题/描述"
          placeholder-class="input-placeholder"
          @confirm="onSearch"
        />
        <text v-if="keyword" class="search-clear" @click="onClearSearch">✕</text>
      </view>
    </view>

    <!-- 状态筛选横滑条 -->
    <scroll-view class="filter-bar" scroll-x :show-scrollbar="false">
      <view
        v-for="item in statusFilters"
        :key="item.value"
        class="filter-item"
        :class="{ active: item.value === activeStatus }"
        @click="onStatusChange(item.value)"
      >
        <text>{{ item.label }}</text>
      </view>
    </scroll-view>

    <!-- 日志/AI 处理状态筛选横滑条 -->
    <scroll-view class="filter-bar process-filter" scroll-x :show-scrollbar="false">
      <view
        v-for="item in processStatusFilters"
        :key="item.value"
        class="filter-item"
        :class="{ active: item.value === activeProcessStatus }"
        @click="onProcessStatusChange(item.value)"
      >
        <text>{{ item.label }}</text>
      </view>
    </scroll-view>

    <!-- 工单列表：滚动到底自动加载下一页 -->
    <scroll-view
      class="ticket-scroll"
      scroll-y
      refresher-enabled
      :refresher-triggered="refreshing"
      @refresherrefresh="onRefresh"
      @scrolltolower="onLoadMore"
    >
      <view
        v-for="ticket in ticketList"
        :key="ticket.ticketId"
        class="ticket-card"
        @click="goDetail(ticket)"
      >
        <view class="card-top">
          <text class="ticket-no">{{ ticket.ticketNo }}</text>
          <view class="status-tag" :class="`tag-${statusColorType(ticket.status)}`">
            <text>{{ statusLabel(ticket.status) }}</text>
          </view>
        </view>
        <text class="ticket-title">{{ ticket.title }}</text>
        <view class="card-bottom">
          <view class="meta-left">
            <text
              v-if="ticket.internalPriority"
              class="priority-tag"
              :style="{ color: priorityColor(ticket.internalPriority) }"
            >{{ ticket.internalPriority }}</text>
            <text class="meta-text">{{ ticket.moduleName || '未分模块' }}</text>
          </view>
          <text class="meta-text">{{ ticket.currentAssigneeName || '未分配' }}</text>
        </view>
        <view class="card-bottom card-sub">
          <text class="meta-text">提交：{{ formatTime(ticket.submitTime) }}</text>
          <view class="meta-right">
            <text class="meta-text">{{ ticket.merchantName || '' }}</text>
            <view
              v-if="ticket.processStatus"
              class="status-tag process-tag"
              :class="`tag-${processColorType(ticket.processStatus)}`"
            >
              <text>{{ processLabel(ticket.processStatus) }}</text>
            </view>
          </view>
        </view>
      </view>

      <!-- 空态 / 加载态 / 没有更多 -->
      <view v-if="!loading && ticketList.length === 0" class="empty-box">
        <text class="empty-text">{{ emptyText }}</text>
      </view>
      <view v-else class="load-more-box">
        <text class="load-more-text">{{ loadMoreText }}</text>
      </view>
    </scroll-view>
  </view>
</template>

<script setup>
/**
 * 工单列表页。
 * 功能：
 * - 下拉刷新 / 上拉分页（后端 pageNum/pageSize 分页，rows + total 结构）
 * - 顶部关键字搜索（匹配编号、标题、描述等，防抖 500ms）
 * - 工单状态横滑筛选：优先使用后端 /ticket/workflow/config 动态状态（含外部同步状态，
 *   解决 dev_done 等编码直接显示的问题），加载失败回退本地默认枚举
 * - 日志/AI 处理状态横滑筛选（processStatuses，逗号拼接传后端）
 * - 卡片右上角状态标签 + 右下角日志/AI 进度标签
 * 数据接口：GET /ticket/list、GET /ticket/workflow/config
 */
import { ref, computed } from 'vue'
import { onShow, onPullDownRefresh } from '@dcloudio/uni-app'
import { listTicket, getTicketWorkflow } from '../../api/ticket'
import {
  TICKET_STATUS_OPTIONS,
  TICKET_PROCESS_STATUS_OPTIONS,
  getTicketStatusLabel,
  getTicketStatusColorType,
  getProcessStatusLabel,
  getProcessStatusColorType,
  getPriorityColor
} from '../../constants'
import { isLoggedIn, getServerUrl } from '../../utils/storage'

const PAGE_SIZE = 20

// 动态状态选项（workflow 配置），null 表示尚未加载、使用默认枚举
const workflowStatusOptions = ref(null)
// workflow 配置是否已尝试加载过（含失败，防重复请求）
const workflowLoaded = ref(false)

// 筛选条选项：全部 + 动态状态（或默认枚举）
const statusFilters = computed(() => {
  const options = workflowStatusOptions.value || TICKET_STATUS_OPTIONS
  return [{ label: '全部', value: '' }, ...options]
})

// 日志/AI 处理状态筛选选项：全部 + 14 个处理状态
const processStatusFilters = [{ label: '全部进度', value: '' }, ...TICKET_PROCESS_STATUS_OPTIONS]

const keyword = ref('')
const activeStatus = ref('')
const activeProcessStatus = ref('')
const ticketList = ref([])
const pageNum = ref(1)
const total = ref(0)
const loading = ref(false)
const refreshing = ref(false)
const finished = ref(false) // 是否已加载完全部
const errorText = ref('')

const emptyText = computed(() => errorText.value || '暂无工单')
const loadMoreText = computed(() => {
  if (loading.value) return '加载中…'
  if (finished.value) return ticketList.value.length ? '— 没有更多了 —' : ''
  return '上拉加载更多'
})

/** 状态编码转中文标签：优先动态 workflow 配置，未命中回退默认枚举，再回退原值 */
function statusLabel(value) {
  const dynamic = workflowStatusOptions.value
  if (dynamic) {
    const found = dynamic.find((item) => item.value === value)
    if (found) return found.label
  }
  return getTicketStatusLabel(value)
}
/** 状态编码转标签配色类名：先动态配置，回退默认映射 */
function statusColorType(value) {
  const dynamic = workflowStatusOptions.value
  if (dynamic) {
    const found = dynamic.find((item) => item.value === value)
    if (found && found.type) return found.type
  }
  return getTicketStatusColorType(value)
}
/** 处理状态编码转中文标签 */
function processLabel(value) {
  return getProcessStatusLabel(value)
}
/** 处理状态编码转配色类名 */
function processColorType(value) {
  return getProcessStatusColorType(value)
}
/** 优先级取色 */
function priorityColor(value) {
  return getPriorityColor(value)
}
/** 时间格式化为 MM-DD HH:mm（列表场景不需要年份） */
function formatTime(value) {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  const pad = (n) => String(n).padStart(2, '0')
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/**
 * 加载工作流动态状态配置。
 * 成功后把后端状态节点归一化为 { label, value, type } 列表（对齐 web 端 normalizeWorkflowStatusOptions）；
 * 失败（权限不足/接口异常）保持 null，继续用本地默认枚举兜底。
 */
async function loadWorkflowStatus() {
  try {
    const result = await getTicketWorkflow()
    const statuses = result.data && result.data.statuses ? result.data.statuses : []
    const options = statuses
      .map((item) => {
        const value = String(item.code || '').trim()
        if (!value) return null
        const fallback = TICKET_STATUS_OPTIONS.find((option) => option.value === value)
        return {
          label: String(item.name || (fallback && fallback.label) || value).trim(),
          value,
          type: (fallback && fallback.type) || 'info',
          orderNum: Number(item.orderNum != null ? item.orderNum : item.order_num || 0)
        }
      })
      .filter(Boolean)
      .sort((a, b) => a.orderNum - b.orderNum)
    workflowStatusOptions.value = options.length ? options : null
  } catch (e) {
    console.warn('[list] 工作流配置加载失败，使用默认状态枚举', e)
    workflowStatusOptions.value = null
  }
}

/**
 * 拉取列表数据。
 * @param {object} opts reset=true 时回到第一页（搜索、筛选、刷新场景）
 */
async function fetchList({ reset = false } = {}) {
  if (loading.value) return
  if (!reset && finished.value) return
  if (!getServerUrl()) {
    errorText.value = '未设置服务器地址，请在“我的”页设置'
    return
  }
  loading.value = true
  errorText.value = ''
  if (reset) {
    pageNum.value = 1
    finished.value = false
  }
  try {
    const query = {
      pageNum: pageNum.value,
      pageSize: PAGE_SIZE,
      // 后端默认按提交时间倒序
      sortField: 'submitTime',
      sortOrder: 'desc'
    }
    if (keyword.value.trim()) query.keyword = keyword.value.trim()
    if (activeStatus.value) query.status = activeStatus.value
    if (activeProcessStatus.value) query.processStatuses = activeProcessStatus.value
    const result = await listTicket(query)
    const rows = result.rows || []
    total.value = result.total || 0
    if (reset) {
      ticketList.value = rows
    } else {
      ticketList.value = ticketList.value.concat(rows)
    }
    // 加载满一页但未达到总数时才有下一页
    finished.value = ticketList.value.length >= total.value || rows.length < PAGE_SIZE
    if (!finished.value) pageNum.value += 1
  } catch (e) {
    errorText.value = e.message || '加载失败，请下拉重试'
  } finally {
    loading.value = false
    refreshing.value = false
  }
}

// 搜索防抖定时器
let searchTimer = null
/** 搜索输入防抖后自动搜索 */
function onSearchInput() {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => {
    fetchList({ reset: true })
  }, 500)
}
/** 清空搜索关键字并重查 */
function onClearSearch() {
  keyword.value = ''
  clearTimeout(searchTimer)
  fetchList({ reset: true })
}

/** 搜索确认（软键盘搜索键） */
function onSearch() {
  clearTimeout(searchTimer)
  fetchList({ reset: true })
}

/** 切换状态筛选 */
function onStatusChange(value) {
  if (activeStatus.value === value) return
  activeStatus.value = value
  fetchList({ reset: true })
}

/** 切换日志/AI 处理状态筛选 */
function onProcessStatusChange(value) {
  if (activeProcessStatus.value === value) return
  activeProcessStatus.value = value
  fetchList({ reset: true })
}

/** 下拉刷新 */
function onRefresh() {
  refreshing.value = true
  fetchList({ reset: true })
}

/** 上拉加载下一页 */
function onLoadMore() {
  fetchList()
}

/** 进入工单详情页 */
function goDetail(ticket) {
  uni.navigateTo({
    url: `/pages/ticket/detail?ticketId=${ticket.ticketId}`
  })
}

// 每次显示页面时未加载过则加载（从详情返回时如果列表已有数据不重复请求）
onShow(() => {
  // 未登录直接跳登录页（App.vue 已处理主链路，这里兜底）
  if (!isLoggedIn()) {
    uni.reLaunch({ url: '/pages/login/login' })
    return
  }
  // 动态状态配置只拉一次（失败不重试，回退默认枚举）
  if (workflowStatusOptions.value === null && !workflowLoaded.value) {
    workflowLoaded.value = true
    loadWorkflowStatus()
  }
  if (ticketList.value.length === 0 && !loading.value) {
    fetchList({ reset: true })
  }
})
</script>

<style scoped>
.list-page {
  display: flex;
  flex-direction: column;
  height: 100vh;
  background-color: #f5f6fa;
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
.filter-bar {
  white-space: nowrap;
  background-color: #ffffff;
  padding: 12rpx 16rpx 16rpx;
  border-bottom: 1rpx solid #ebeef5;
}
.process-filter {
  padding: 8rpx 16rpx 14rpx;
  border-bottom: 1rpx solid #ebeef5;
}
.filter-item {
  display: inline-block;
  padding: 8rpx 28rpx;
  margin-right: 16rpx;
  border-radius: 32rpx;
  background-color: #f0f2f5;
  font-size: 26rpx;
  color: #606266;
}
.filter-item.active {
  background-color: #409eff;
  color: #ffffff;
}
.ticket-scroll {
  flex: 1;
  overflow: hidden;
}
.ticket-card {
  margin: 20rpx 24rpx 0;
  padding: 24rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
}
.card-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.ticket-no {
  font-size: 24rpx;
  color: #909399;
}
.status-tag {
  padding: 4rpx 16rpx;
  border-radius: 8rpx;
  font-size: 22rpx;
}
.tag-info {
  background-color: #f0f2f5;
  color: #909399;
}
.tag-warning {
  background-color: #fdf6ec;
  color: #e6a23c;
}
.tag-success {
  background-color: #f0f9eb;
  color: #67c23a;
}
.tag-danger {
  background-color: #fef0f0;
  color: #f56c6c;
}
.tag-primary {
  background-color: #ecf5ff;
  color: #409eff;
}
.ticket-title {
  display: block;
  margin-top: 16rpx;
  font-size: 30rpx;
  color: #303133;
  font-weight: 500;
  /* 标题最多两行，超出省略 */
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
}
.card-bottom {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: 16rpx;
}
.card-sub {
  margin-top: 10rpx;
}
.meta-right {
  display: flex;
  align-items: center;
}
.process-tag {
  margin-left: 12rpx;
  font-size: 20rpx;
  padding: 2rpx 12rpx;
}
.meta-left {
  display: flex;
  align-items: center;
}
.priority-tag {
  font-size: 24rpx;
  font-weight: 600;
  margin-right: 16rpx;
}
.meta-text {
  font-size: 24rpx;
  color: #909399;
}
.empty-box {
  padding: 160rpx 0;
  display: flex;
  justify-content: center;
}
.empty-text {
  font-size: 28rpx;
  color: #909399;
}
.load-more-box {
  padding: 24rpx 0 40rpx;
  display: flex;
  justify-content: center;
}
.load-more-text {
  font-size: 24rpx;
  color: #c0c4cc;
}
</style>
