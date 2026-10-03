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
          <text class="meta-text">{{ ticket.merchantName || '' }}</text>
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
 * - 状态横滑筛选（全部 + 13 个工单状态，与 web 端 constants 保持一致）
 * - 点击卡片进入详情页
 * 数据接口：GET /ticket/list（camelCase 查询参数）
 */
import { ref, computed } from 'vue'
import { onShow, onPullDownRefresh } from '@dcloudio/uni-app'
import { listTicket } from '../../api/ticket'
import {
  TICKET_STATUS_OPTIONS,
  getTicketStatusLabel,
  getTicketStatusColorType,
  getPriorityColor
} from '../../constants'
import { isLoggedIn, getServerUrl } from '../../utils/storage'

const PAGE_SIZE = 20

// 筛选条选项：全部 + 后端各状态
const statusFilters = [{ label: '全部', value: '' }, ...TICKET_STATUS_OPTIONS]

const keyword = ref('')
const activeStatus = ref('')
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

/** 状态编码转中文标签 */
function statusLabel(value) {
  return getTicketStatusLabel(value)
}
/** 状态编码转标签配色类名 */
function statusColorType(value) {
  return getTicketStatusColorType(value)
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
