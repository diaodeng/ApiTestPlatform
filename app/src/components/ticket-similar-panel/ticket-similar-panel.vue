<template>
  <view class="similar-panel">
    <!-- 向量状态提示条：stale/missing/failed 等非空提示不隐藏已召回候选 -->
    <view v-if="similarMessage && !loading" class="similar-hint">
      <text>{{ similarMessage }}</text>
    </view>

    <!-- 相似查询进行中 -->
    <view v-if="loading" class="similar-loading">
      <text class="similar-loading-text">加载中…</text>
    </view>

    <template v-else>
      <!-- 相似向量仍在生成：与 web 端口径一致，pending 且无候选时提示稍后刷新 -->
      <view v-if="similarStatus === 'pending' && !symptomTickets.length && !caseTickets.length" class="similar-empty">
        <text class="similar-empty-text">相似工单正在生成，请稍后刷新</text>
      </view>

      <!-- 当前工单案例摘要（只读展示，案例确认/驳回等写操作请到 web 端） -->
      <view v-if="similarityCase && similarityCase.caseStatus !== 'none'" class="similar-card current-case">
        <view class="card-head">
          <text class="card-title">当前工单案例</text>
          <view class="status-tag" :class="`tag-${caseStatusTagType(similarityCase.caseStatus)}`">
            <text>{{ caseStatusLabel(similarityCase.caseStatus) }}</text>
          </view>
        </view>
        <text class="similar-meta">{{ caseMetaLine(similarityCase) }}</text>
        <text class="similar-meta">根因：{{ similarityCase.rootCauseSummary || '-' }}</text>
        <text class="similar-meta">方案：{{ similarityCase.solutionSummary || '-' }}</text>
        <text class="similar-meta">{{ indexHint(similarityCase) }}</text>
      </view>

      <!-- 工单内容相似候选 -->
      <view class="similar-card">
        <view class="card-head">
          <text class="card-title">工单内容相似</text>
        </view>
        <view v-if="!symptomTickets.length" class="similar-empty">
          <text class="similar-empty-text">暂无内容相似工单</text>
        </view>
        <view
          v-for="item in symptomTickets"
          :key="`symptom-${item.ticketId}`"
          class="similar-item"
          @click="openSystemTicketDetail(item)"
        >
          <text class="similar-title" selectable>{{ item.ticketNo || '-' }} {{ item.title || '-' }}</text>
          <text class="similar-meta">相似度 {{ formatPercent(item.score) }} · {{ item.moduleName || '-' }} · {{ item.status || '-' }}</text>
          <text v-if="reasonText(item)" class="similar-meta" selectable>{{ reasonText(item) }}</text>
          <view v-if="resolveExternalTicketUrl(item)" class="similar-actions" @click.stop>
            <text class="similar-link" @click="openExternalTicket(item)">飞书详情</text>
          </view>
        </view>
      </view>

      <!-- 处理案例相似候选 -->
      <view class="similar-card">
        <view class="card-head">
          <text class="card-title">处理案例相似</text>
        </view>
        <view v-if="!caseTickets.length" class="similar-empty">
          <text class="similar-empty-text">暂无处理案例</text>
        </view>
        <view
          v-for="item in caseTickets"
          :key="`case-${item.ticketId}`"
          class="similar-item"
          @click="openSystemTicketDetail(item)"
        >
          <text class="similar-title" selectable>{{ item.ticketNo || '-' }} {{ item.title || '-' }}</text>
          <text class="similar-meta">相似度 {{ formatPercent(item.score) }} · {{ caseStatusLabel(item.caseStatus) }}</text>
          <text class="similar-meta" selectable>根因：{{ item.rootCause || '-' }}</text>
        </view>
      </view>
    </template>
  </view>
</template>

<script setup>
/**
 * 相似工单展示面板（App 端，对齐 web 端 TicketSimilarPanel 的只读展示部分）。
 * - 分「工单内容相似」与「处理案例相似」两个区块展示候选列表；
 * - 点击候选跳转 App 内工单详情页（BIGINT 工单ID保持字符串传递）；
 * - 候选有外部（飞书）链接时提供「飞书详情」跳转；
 * - 当前工单自身的相似处理案例摘要只读展示，案例确认/驳回等写操作仍请到 web 端。
 * Props:
 * - symptomTickets {Array} 工单内容相似候选
 * - caseTickets {Array} 处理案例相似候选
 * - similarityCase {Object|null} 当前工单自身案例摘要（caseStatus=none 表示未形成案例）
 * - similarStatus {string} 相似查询状态：idle/loading/ready/pending/failed 等
 * - similarMessage {string} 向量状态提示信息，非空时以提示条展示
 * - loading {boolean} 加载中
 */
import { resolveExternalTicketUrl, openExternalUrl } from '../../utils/ticket-link'

defineProps({
  symptomTickets: { type: Array, default: () => [] },
  caseTickets: { type: Array, default: () => [] },
  similarityCase: { type: Object, default: null },
  similarStatus: { type: String, default: 'idle' },
  similarMessage: { type: String, default: '' },
  loading: { type: Boolean, default: false }
})

/** 综合相似度百分比文案（与 web 端 formatPercent 一致） */
function formatPercent(value) {
  const numeric = Number(value || 0)
  return `${(numeric * 100).toFixed(1)}%`
}

/** 案例状态转中文（与 web 端 formatCaseStatus 一致） */
function caseStatusLabel(value) {
  const labels = { draft: '案例草稿', verified: '已验证案例', rejected: '已驳回', none: '未形成案例' }
  return labels[String(value || '')] || String(value || '')
}

/** 案例状态配色：已验证绿、已驳回红、草稿橙、其余灰 */
function caseStatusTagType(value) {
  const status = String(value || '')
  if (status === 'verified') return 'success'
  if (status === 'rejected') return 'danger'
  if (status === 'draft') return 'warning'
  return 'info'
}

/**
 * 当前案例元信息行（原生端 <text> 内不做 <template v-if> 嵌套，统一方法拼接保证跨端一致）。
 * 形如「第 2 版 · 确认人：张三」/「第 1 版 · 驳回人：李四」。
 */
function caseMetaLine(caseData) {
  const data = caseData || {}
  const parts = [`第 ${data.caseRevision || 1} 版`]
  if (data.verifiedBy) parts.push(`确认人：${data.verifiedBy}`)
  else if (data.rejectedBy) parts.push(`驳回人：${data.rejectedBy}`)
  return parts.join(' · ')
}

/** 案例向量索引状态说明（与 web 端 formatIndexHint 一致） */
function indexHint(caseData) {
  const status = String((caseData && caseData.lastIndexStatus) || '')
  if (status === 'ready') return '案例向量已生成，可被其他工单以"处理案例相似"召回'
  if (status === 'failed') return `案例向量生成失败，暂不参与相似检索：${caseData.lastIndexError || '未知原因'}`
  if (status === 'skipped') return '案例状态当前不参与相似索引'
  return '案例向量生成中，稍后可被"处理案例相似"召回'
}

/** 命中/冲突原因合并文案（web 端两段相似元信息在 App 合并为一行） */
function reasonText(item) {
  const parts = []
  if (item && Array.isArray(item.matchReasons) && item.matchReasons.length) {
    parts.push(`命中：${item.matchReasons.join('、')}`)
  }
  if (item && Array.isArray(item.conflicts) && item.conflicts.length) {
    parts.push(`冲突：${item.conflicts.join('、')}`)
  }
  return parts.join('　')
}

/**
 * 跳转 App 内工单详情页。
 * ticketId 由后端投影为字符串（BIGINT 防精度丢失），保持字符串拼进路由，不做 Number 转换。
 */
function openSystemTicketDetail(item) {
  const ticketId = String((item && item.ticketId) || '').trim()
  if (!ticketId || ticketId === '0') return
  uni.navigateTo({ url: `/pages/ticket/detail?ticketId=${ticketId}` })
}

/** 打开外部（飞书）工单详情：App 内直接复用详情页同款链接解析与打开逻辑 */
function openExternalTicket(item) {
  const url = resolveExternalTicketUrl(item)
  if (url) openExternalUrl(url)
}
</script>

<style scoped>
.similar-panel {
  padding: 0;
}
.similar-hint {
  margin-bottom: 16rpx;
  padding: 12rpx 16rpx;
  border-radius: 8rpx;
  background-color: #fdf6ec;
  color: #e6a23c;
  font-size: 24rpx;
  word-break: break-all;
}
.similar-loading {
  padding: 60rpx 0;
  display: flex;
  justify-content: center;
}
.similar-loading-text {
  font-size: 26rpx;
  color: #909399;
}
.similar-card {
  border: 1rpx solid #ebeef5;
  border-radius: 12rpx;
  padding: 20rpx;
  margin-bottom: 20rpx;
}
.current-case {
  background-color: #f8f9fc;
}
.card-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12rpx;
}
.card-title {
  font-size: 28rpx;
  font-weight: 600;
  color: #303133;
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
.similar-item {
  padding: 16rpx 0;
  border-bottom: 1rpx solid #f0f2f5;
}
.similar-item:last-child {
  border-bottom: none;
}
.similar-title {
  display: block;
  font-size: 26rpx;
  font-weight: 600;
  color: #303133;
  line-height: 1.5;
}
.similar-meta {
  display: block;
  margin-top: 6rpx;
  font-size: 22rpx;
  color: #909399;
  line-height: 1.5;
  word-break: break-all;
}
.similar-actions {
  margin-top: 8rpx;
  display: flex;
}
.similar-link {
  font-size: 24rpx;
  color: #409eff;
  padding: 4rpx 12rpx 4rpx 0;
}
.similar-empty {
  padding: 24rpx 0;
  display: flex;
  justify-content: center;
}
.similar-empty-text {
  font-size: 24rpx;
  color: #909399;
}
</style>
