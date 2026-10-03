<template>
  <view class="detail-page">
    <!-- 骨架加载态 -->
    <view v-if="loading && !ticket" class="loading-box">
      <text class="loading-text">加载中…</text>
    </view>

    <template v-if="ticket">
      <!-- 基本信息卡片 -->
      <view class="section-card">
        <view class="card-top">
          <text class="ticket-no">{{ ticket.ticketNo }}</text>
          <view class="status-tag" :class="`tag-${statusColorType(ticket.status)}`">
            <text>{{ statusLabel(ticket.status) }}</text>
          </view>
        </view>
        <text class="ticket-title">{{ ticket.title }}</text>
        <view class="info-grid">
          <view class="info-item">
            <text class="info-label">内部优先级</text>
            <text class="info-value" :style="{ color: priorityColor(ticket.internalPriority) }">
              {{ ticket.internalPriority || '-' }}
            </text>
          </view>
          <view class="info-item">
            <text class="info-label">当前处理人</text>
            <text class="info-value">{{ ticket.currentAssigneeName || '未分配' }}</text>
          </view>
          <view class="info-item">
            <text class="info-label">模块</text>
            <text class="info-value">{{ ticket.moduleName || '-' }}</text>
          </view>
          <view class="info-item">
            <text class="info-label">商家</text>
            <text class="info-value">{{ ticket.merchantName || '-' }}</text>
          </view>
          <view class="info-item">
            <text class="info-label">提单人</text>
            <text class="info-value">{{ ticket.reporterName || '-' }}</text>
          </view>
          <view class="info-item">
            <text class="info-label">提交时间</text>
            <text class="info-value">{{ formatTime(ticket.submitTime) }}</text>
          </view>
        </view>
      </view>

      <!-- 描述卡片 -->
      <view class="section-card">
        <text class="section-title">问题描述</text>
        <text class="desc-text">{{ ticket.description || '（无描述）' }}</text>
      </view>

      <!-- Tab：处理记录 / 评论 -->
      <view class="tab-bar">
        <view
          class="tab-item"
          :class="{ active: activeTab === 'comments' }"
          @click="activeTab = 'comments'"
        >
          <text>评论 ({{ comments.length }})</text>
        </view>
        <view
          class="tab-item"
          :class="{ active: activeTab === 'messages' }"
          @click="activeTab = 'messages'"
        >
          <text>协同消息 ({{ messages.length }})</text>
        </view>
      </view>

      <view v-if="activeTab === 'comments'" class="tab-content">
        <view v-for="(item, index) in comments" :key="index" class="comment-item">
          <view class="comment-head">
            <text class="comment-user">{{ item.userName || item.createBy || '匿名' }}</text>
            <text class="comment-time">{{ formatTime(item.createTime) }}</text>
          </view>
          <text class="comment-content">{{ item.content }}</text>
        </view>
        <view v-if="comments.length === 0" class="empty-box">
          <text class="empty-text">暂无评论</text>
        </view>
      </view>

      <view v-else class="tab-content">
        <view v-for="(item, index) in messages" :key="index" class="comment-item">
          <view class="comment-head">
            <text class="comment-user">{{ messageRoleLabel(item.role) }}</text>
            <text class="comment-time">{{ formatTime(item.createTime) }}</text>
          </view>
          <text class="comment-content">{{ item.content }}</text>
        </view>
        <view v-if="messages.length === 0" class="empty-box">
          <text class="empty-text">暂无协同消息</text>
        </view>
      </view>

      <!-- 底部占位，避免操作栏遮挡内容 -->
      <view class="bottom-placeholder" />
    </template>

    <!-- 底部操作栏 -->
    <view v-if="ticket" class="action-bar">
      <button class="action-btn" @click="openCommentInput">评论</button>
      <button class="action-btn" @click="openStatusPopup">流转</button>
      <button class="action-btn primary" @click="openAssignPopup">转派</button>
    </view>

    <!-- 状态流转弹层 -->
    <view v-if="statusPopupVisible" class="popup-mask" @click="statusPopupVisible = false">
      <view class="popup-body" @click.stop>
        <text class="popup-title">流转工单状态</text>
        <view class="status-grid">
          <view
            v-for="option in TICKET_STATUS_OPTIONS"
            :key="option.value"
            class="status-option"
            :class="{ selected: selectedStatus === option.value }"
            @click="selectedStatus = option.value"
          >
            <text>{{ option.label }}</text>
          </view>
        </view>
        <textarea
          v-model="statusComment"
          class="popup-textarea"
          placeholder="流转说明（可选）"
          :maxlength="500"
        />
        <view class="popup-actions">
          <button class="popup-btn" @click="statusPopupVisible = false">取消</button>
          <button class="popup-btn primary" :disabled="!selectedStatus || submitting" @click="submitStatus">
            确认流转
          </button>
        </view>
      </view>
    </view>

    <!-- 转派弹层 -->
    <view v-if="assignPopupVisible" class="popup-mask" @click="assignPopupVisible = false">
      <view class="popup-body" @click.stop>
        <text class="popup-title">转派工单</text>
        <view class="form-item">
          <text class="form-label">目标处理人ID</text>
          <input
            v-model="assignUserId"
            class="popup-input"
            type="number"
            placeholder="请输入目标处理人用户ID"
            placeholder-class="input-placeholder"
          />
        </view>
        <view class="form-item">
          <text class="form-label">目标处理人名称</text>
          <input
            v-model="assignUserName"
            class="popup-input"
            placeholder="请输入目标处理人名称"
            placeholder-class="input-placeholder"
          />
        </view>
        <textarea
          v-model="assignReason"
          class="popup-textarea"
          placeholder="转派原因（可选）"
          :maxlength="500"
        />
        <view class="popup-actions">
          <button class="popup-btn" @click="assignPopupVisible = false">取消</button>
          <button
            class="popup-btn primary"
            :disabled="(!assignUserId && !assignUserName) || submitting"
            @click="submitAssign"
          >
            确认转派
          </button>
        </view>
      </view>
    </view>

    <!-- 评论输入弹层 -->
    <view v-if="commentPopupVisible" class="popup-mask" @click="commentPopupVisible = false">
      <view class="popup-body" @click.stop>
        <text class="popup-title">添加评论</text>
        <textarea
          v-model="commentContent"
          class="popup-textarea tall"
          placeholder="请输入评论内容"
          :maxlength="2000"
        />
        <view class="popup-check-row" @click="commentInternal = !commentInternal">
          <view class="check-box" :class="{ checked: commentInternal }">
            <text v-if="commentInternal" class="check-mark">✓</text>
          </view>
          <text class="check-label">内部评论（仅内部人员可见）</text>
        </view>
        <view class="popup-actions">
          <button class="popup-btn" @click="commentPopupVisible = false">取消</button>
          <button class="popup-btn primary" :disabled="!commentContent.trim() || submitting" @click="submitComment">
            发布
          </button>
        </view>
      </view>
    </view>
  </view>
</template>

<script setup>
/**
 * 工单详情页。
 * 功能：
 * - 加载工单详情（GET /ticket/{id}）并展示基本信息、描述
 * - Tab 展示评论（详情接口附带 messages；评论走 GET /ticket/{id}/comments）
 * - 三个处理操作：评论、状态流转、转派（分别对应 comments / status / assign 接口）
 * 注意：工单ID为后端 BIGINT，路由参数保持字符串传递，不做 Number() 转换。
 */
import { ref } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import {
  getTicketDetail,
  getTicketComments,
  addTicketComment,
  changeTicketStatus,
  assignTicket
} from '../../api/ticket'
import {
  TICKET_STATUS_OPTIONS,
  getTicketStatusLabel,
  getTicketStatusColorType,
  getPriorityColor
} from '../../constants'

const ticketId = ref('')
const ticket = ref(null)
const comments = ref([])
const messages = ref([])
const loading = ref(false)
const submitting = ref(false)
const activeTab = ref('comments')

// 状态流转弹层状态
const statusPopupVisible = ref(false)
const selectedStatus = ref('')
const statusComment = ref('')

// 转派弹层状态
const assignPopupVisible = ref(false)
const assignUserId = ref('')
const assignUserName = ref('')
const assignReason = ref('')

// 评论弹层状态
const commentPopupVisible = ref(false)
const commentContent = ref('')
const commentInternal = ref(false)

/** 页面加载：从路由参数取工单ID */
onLoad((options) => {
  ticketId.value = options.ticketId || ''
  fetchDetail()
})

/** 拉取详情与评论 */
async function fetchDetail() {
  if (!ticketId.value) return
  loading.value = true
  try {
    const result = await getTicketDetail(ticketId.value)
    // 详情接口 data 内含基本信息、messages、snapshots、similarTickets 等
    ticket.value = result.data || result
    messages.value = ticket.value.messages || []
    // 并行拉评论，失败不阻塞详情展示
    fetchComments()
  } catch (e) {
    uni.showToast({ title: e.message || '详情加载失败', icon: 'none' })
  } finally {
    loading.value = false
  }
}

/** 拉取评论列表 */
async function fetchComments() {
  try {
    const result = await getTicketComments(ticketId.value)
    // 兼容 data 为数组或 { rows } 两种返回
    const data = result.data
    comments.value = Array.isArray(data) ? data : data && data.rows ? data.rows : []
  } catch (e) {
    console.warn('[detail] 评论加载失败', e)
  }
}

/** 状态标签 */
function statusLabel(value) {
  return getTicketStatusLabel(value)
}
/** 状态配色类名 */
function statusColorType(value) {
  return getTicketStatusColorType(value)
}
/** 优先级取色 */
function priorityColor(value) {
  return getPriorityColor(value)
}
/** 协同消息角色转中文 */
function messageRoleLabel(role) {
  const mapping = { user: '用户', ai: 'AI', developer: '开发', tester: '测试', system: '系统' }
  return mapping[role] || role || '未知'
}
/** 时间格式化为 YYYY-MM-DD HH:mm */
function formatTime(value) {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  const pad = (n) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/** 打开评论弹层 */
function openCommentInput() {
  commentContent.value = ''
  commentInternal.value = false
  commentPopupVisible.value = true
}

/** 提交评论 */
async function submitComment() {
  submitting.value = true
  try {
    await addTicketComment(ticketId.value, {
      content: commentContent.value.trim(),
      isInternal: commentInternal.value
    })
    uni.showToast({ title: '评论成功', icon: 'success' })
    commentPopupVisible.value = false
    fetchComments()
  } catch (e) {
    uni.showToast({ title: e.message || '评论失败', icon: 'none' })
  } finally {
    submitting.value = false
  }
}

/** 打开状态流转弹层 */
function openStatusPopup() {
  selectedStatus.value = ''
  statusComment.value = ''
  statusPopupVisible.value = true
}

/** 提交状态流转 */
async function submitStatus() {
  submitting.value = true
  try {
    await changeTicketStatus(ticketId.value, {
      toStatus: selectedStatus.value,
      comment: statusComment.value.trim() || undefined
    })
    uni.showToast({ title: '流转成功', icon: 'success' })
    statusPopupVisible.value = false
    // 流转后刷新详情状态
    fetchDetail()
  } catch (e) {
    uni.showToast({ title: e.message || '流转失败', icon: 'none' })
  } finally {
    submitting.value = false
  }
}

/** 打开转派弹层 */
function openAssignPopup() {
  assignUserId.value = ''
  assignUserName.value = ''
  assignReason.value = ''
  assignPopupVisible.value = true
}

/** 提交转派 */
async function submitAssign() {
  submitting.value = true
  try {
    // 后端 TicketAssignModel：toUserId / toUserName / reason（camelCase）
    const payload = {}
    if (assignUserId.value) payload.toUserId = assignUserId.value
    if (assignUserName.value.trim()) payload.toUserName = assignUserName.value.trim()
    if (assignReason.value.trim()) payload.reason = assignReason.value.trim()
    await assignTicket(ticketId.value, payload)
    uni.showToast({ title: '转派成功', icon: 'success' })
    assignPopupVisible.value = false
    fetchDetail()
  } catch (e) {
    uni.showToast({ title: e.message || '转派失败', icon: 'none' })
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.detail-page {
  min-height: 100vh;
  background-color: #f5f6fa;
}
.loading-box {
  padding: 200rpx 0;
  display: flex;
  justify-content: center;
}
.loading-text {
  font-size: 28rpx;
  color: #909399;
}
.section-card {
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
  font-size: 32rpx;
  color: #303133;
  font-weight: 600;
  line-height: 1.5;
}
.info-grid {
  display: flex;
  flex-wrap: wrap;
  margin-top: 20rpx;
}
.info-item {
  width: 50%;
  margin-bottom: 16rpx;
  display: flex;
  flex-direction: column;
}
.info-label {
  font-size: 22rpx;
  color: #909399;
}
.info-value {
  margin-top: 4rpx;
  font-size: 26rpx;
  color: #303133;
}
.section-title {
  font-size: 28rpx;
  font-weight: 600;
  color: #303133;
}
.desc-text {
  display: block;
  margin-top: 12rpx;
  font-size: 26rpx;
  color: #606266;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
}
.tab-bar {
  display: flex;
  margin: 20rpx 24rpx 0;
  background-color: #ffffff;
  border-radius: 16rpx 16rpx 0 0;
  border-bottom: 1rpx solid #ebeef5;
}
.tab-item {
  flex: 1;
  padding: 24rpx 0;
  text-align: center;
  font-size: 28rpx;
  color: #606266;
}
.tab-item.active {
  color: #409eff;
  font-weight: 600;
  border-bottom: 4rpx solid #409eff;
}
.tab-content {
  margin: 0 24rpx;
  padding: 8rpx 24rpx 24rpx;
  background-color: #ffffff;
  border-radius: 0 0 16rpx 16rpx;
}
.comment-item {
  padding: 20rpx 0;
  border-bottom: 1rpx solid #f0f2f5;
}
.comment-item:last-child {
  border-bottom: none;
}
.comment-head {
  display: flex;
  justify-content: space-between;
  margin-bottom: 8rpx;
}
.comment-user {
  font-size: 26rpx;
  color: #303133;
  font-weight: 500;
}
.comment-time {
  font-size: 22rpx;
  color: #c0c4cc;
}
.comment-content {
  font-size: 26rpx;
  color: #606266;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
}
.empty-box {
  padding: 60rpx 0;
  display: flex;
  justify-content: center;
}
.empty-text {
  font-size: 26rpx;
  color: #909399;
}
.bottom-placeholder {
  height: 140rpx;
}
/* 底部操作栏 */
.action-bar {
  position: fixed;
  left: 0;
  right: 0;
  bottom: 0;
  display: flex;
  padding: 16rpx 24rpx;
  padding-bottom: calc(16rpx + env(safe-area-inset-bottom));
  background-color: #ffffff;
  border-top: 1rpx solid #ebeef5;
}
.action-btn {
  flex: 1;
  margin: 0 12rpx;
  height: 76rpx;
  line-height: 76rpx;
  font-size: 28rpx;
  background-color: #f0f2f5;
  color: #303133;
  border-radius: 12rpx;
}
.action-btn.primary {
  background-color: #409eff;
  color: #ffffff;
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
.popup-body {
  width: 100%;
  background-color: #ffffff;
  border-radius: 24rpx 24rpx 0 0;
  padding: 32rpx 32rpx calc(32rpx + env(safe-area-inset-bottom));
}
.popup-title {
  display: block;
  font-size: 32rpx;
  font-weight: 600;
  color: #303133;
  margin-bottom: 24rpx;
}
.status-grid {
  display: flex;
  flex-wrap: wrap;
}
.status-option {
  padding: 12rpx 24rpx;
  margin: 0 16rpx 16rpx 0;
  border-radius: 8rpx;
  background-color: #f0f2f5;
  font-size: 26rpx;
  color: #606266;
}
.status-option.selected {
  background-color: #409eff;
  color: #ffffff;
}
.popup-textarea {
  width: 100%;
  box-sizing: border-box;
  min-height: 140rpx;
  padding: 20rpx;
  background-color: #f5f6fa;
  border-radius: 12rpx;
  font-size: 28rpx;
}
.popup-textarea.tall {
  min-height: 240rpx;
}
.popup-check-row {
  display: flex;
  align-items: center;
  margin-top: 16rpx;
}
.check-box {
  width: 36rpx;
  height: 36rpx;
  border: 2rpx solid #c0c4cc;
  border-radius: 6rpx;
  display: flex;
  align-items: center;
  justify-content: center;
}
.check-box.checked {
  background-color: #409eff;
  border-color: #409eff;
}
.check-mark {
  color: #ffffff;
  font-size: 24rpx;
}
.check-label {
  margin-left: 12rpx;
  font-size: 26rpx;
  color: #606266;
}
.popup-actions {
  display: flex;
  margin-top: 28rpx;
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
.popup-btn[disabled] {
  opacity: 0.5;
}
.form-item {
  margin-bottom: 24rpx;
}
.form-label {
  display: block;
  font-size: 26rpx;
  color: #606266;
  margin-bottom: 10rpx;
}
.popup-input {
  height: 80rpx;
  padding: 0 20rpx;
  background-color: #f5f6fa;
  border-radius: 12rpx;
  font-size: 28rpx;
}
.input-placeholder {
  color: #c0c4cc;
}
</style>
