<template>
  <view class="detail-page">
    <!-- 用例概要 -->
    <view class="summary-card">
      <text class="summary-name">{{ caseName || `明细${detailId}` }}</text>
      <view class="summary-meta">
        <text class="meta-text">步骤 {{ steps.length }} 个</text>
        <text class="meta-text fail" v-if="failedCount">失败 {{ failedCount }}</text>
        <text class="meta-text" v-else>全部通过</text>
      </view>
    </view>

    <!-- 步骤卡片列表 -->
    <view v-for="(step, index) in steps" :key="index" class="step-card">
      <view class="card-top" @click="toggleExpand(index)">
        <view class="step-main">
          <text class="step-name">{{ step.name }}</text>
          <text class="step-url">{{ step.method ? `${step.method} ` : '' }}{{ step.url || stepTypeLabel(step.stepType) }}</text>
        </view>
        <view class="step-right">
          <text v-if="step.duration != null" class="step-duration">{{ step.duration }}s</text>
          <view class="status-tag" :class="`tag-${statusColor(step.status)}`">
            <text>{{ statusLabel(step.status) }}</text>
          </view>
          <text class="step-arrow" :class="{ expanded: isExpanded(index) }">▾</text>
        </view>
      </view>

      <!-- 展开区：断言/异常 → 响应 → 日志 -->
      <view v-if="isExpanded(index)" class="step-detail">
        <!-- 断言失败与异常（最关键信息，置顶） -->
        <view v-if="step.errors.length" class="section">
          <view class="section-title-box">
            <text class="section-title">断言 / 异常</text>
          </view>
          <view v-for="(err, errIndex) in step.errors" :key="errIndex" class="error-item">
            <view class="error-head">
              <text class="error-type" :class="{ 'error-type-exception': err.errorType === 'exception' }">
                {{ err.errorType === 'exception' ? '执行异常' : '断言失败' }}
              </text>
              <text v-if="err.assertName || err.checkKey" class="error-name">{{ err.assertName || err.checkKey }}</text>
            </view>
            <view v-if="err.errorType !== 'exception'" class="error-compare">
              <text class="compare-line">期望：{{ err.expected }}</text>
              <text class="compare-line actual">实际：{{ err.actual }}</text>
            </view>
            <text v-if="err.message" class="error-message" selectable>{{ err.message }}</text>
          </view>
        </view>

        <!-- 响应 -->
        <view v-if="step.response" class="section">
          <text class="section-title">响应{{ step.response.statusCode ? `（${step.response.statusCode}）` : '' }}</text>
          <text class="code-block" selectable>{{ step.response.body || step.response.text || '（空响应）' }}</text>
        </view>

        <!-- 日志 -->
        <view v-if="step.logs && (step.logs.before || step.logs.after || step.logs.error)" class="section">
          <text class="section-title">日志</text>
          <text class="code-block" selectable>{{ step.logs.error ? step.logs.error : (step.logs.before || '') + (step.logs.after || '') }}</text>
        </view>

        <!-- 无任何明细 -->
        <view v-if="!step.errors.length && !step.response && !(step.logs && (step.logs.before || step.logs.after || step.logs.error))" class="section">
          <text class="section-title">该步骤无执行明细（未执行或无响应数据）</text>
        </view>
      </view>
    </view>

    <!-- 空态 / 加载态 -->
    <view v-if="loading" class="empty-box">
      <text class="empty-text">加载中...</text>
    </view>
    <view v-else-if="steps.length === 0" class="empty-box">
      <text class="empty-text">未获取到步骤数据</text>
    </view>
  </view>
</template>

<script setup>
/**
 * 执行结果详情页（只读渲染）。
 * 数据：GET /hrm/runner/runHistory/{detailId} → data.request.teststeps[]（snake_case）。
 * 渲染规则（对齐 web 端 debug_result.vue）：
 * - 步骤卡片：名称 + 方法/URL（或步骤类型）+ 状态标签 + 耗时，点击展开；
 * - 展开区：断言/异常（error_events，置顶）→ 响应（body||text，gzip+base64 串自动解压）→ 日志
 *   （异常步骤展示 error，其余 before_request+after_response 拼接）；全部文本可长按选择复制。
 * 权限：hrm:history:detail。
 */
import { ref, computed } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { getRunHistoryDetail } from '../../api/case'
import { normalizeStep } from '../../utils/run-data'
import { CASE_RUN_STATUS_OPTIONS, getCaseRunStatusColor, getCaseRunStatusLabel, getStepTypeLabel } from '../../constants'

const detailId = ref(null)
const caseName = ref('')
/** 归一化后的步骤列表 */
const steps = ref([])
const loading = ref(false)
/** 当前展开的步骤下标 */
const expandedIndex = ref(null)

/** 失败步骤数（status 非 1 且有执行结果的步骤） */
const failedCount = computed(() =>
  steps.value.filter((step) => step.status != null && Number(step.status) !== 1).length
)

/** 状态标签文案（模板用） */
function statusLabel(value) {
  return getCaseRunStatusLabel(value, CASE_RUN_STATUS_OPTIONS)
}

/** 状态标签配色（模板用） */
function statusColor(value) {
  return getCaseRunStatusColor(value, CASE_RUN_STATUS_OPTIONS)
}

/** 步骤类型中文标签（模板用） */
function stepTypeLabel(value) {
  return getStepTypeLabel(value)
}

/** 当前行是否展开 */
function isExpanded(index) {
  return expandedIndex.value === index
}

/**
 * 切换步骤展开/收起。
 * @param {number} index 步骤下标
 */
function toggleExpand(index) {
  expandedIndex.value = isExpanded(index) ? null : index
}

/**
 * 拉取并归一化执行结果。
 * data.request.teststeps 为 snake_case，response/logs 可能是 gzip+base64 压缩串，
 * 统一经 utils/run-data.js 归一化后渲染。
 */
async function fetchDetail() {
  if (!detailId.value) return
  loading.value = true
  try {
    const res = await getRunHistoryDetail(detailId.value)
    const data = res.data || {}
    caseName.value = data.caseName || (data.request && data.request.case_name) || ''
    const rawSteps = (data.request && Array.isArray(data.request.teststeps)) ? data.request.teststeps : []
    steps.value = rawSteps.map((step) => normalizeStep(step))
  } catch (error) {
    steps.value = []
  } finally {
    loading.value = false
  }
}

// 页面加载：解析明细 ID
onLoad((options) => {
  if (options && options.detailId) {
    detailId.value = options.detailId
  }
  if (options && options.runName) {
    caseName.value = decodeURIComponent(options.runName)
  }
  fetchDetail()
})
</script>

<style scoped>
.detail-page {
  min-height: 100vh;
  background-color: #f5f6fa;
  padding: 20rpx 0 40rpx;
}
/* 概要卡 */
.summary-card {
  margin: 0 24rpx 8rpx;
  padding: 24rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
}
.summary-name {
  font-size: 30rpx;
  font-weight: 600;
  color: #303133;
  word-break: break-all;
}
.summary-meta {
  display: flex;
  align-items: center;
  margin-top: 12rpx;
}
.meta-text {
  margin-right: 24rpx;
  font-size: 26rpx;
  color: #909399;
}
.meta-text.fail {
  color: #f56c6c;
}
/* 步骤卡片 */
.step-card {
  margin: 20rpx 24rpx 0;
  padding: 24rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
}
.card-top {
  display: flex;
  align-items: center;
}
.step-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.step-name {
  font-size: 28rpx;
  font-weight: 600;
  color: #303133;
  word-break: break-all;
}
.step-url {
  margin-top: 6rpx;
  font-size: 22rpx;
  color: #909399;
  word-break: break-all;
}
.step-right {
  margin-left: 16rpx;
  flex-shrink: 0;
  display: flex;
  align-items: center;
}
.step-duration {
  margin-right: 12rpx;
  font-size: 22rpx;
  color: #909399;
}
.status-tag {
  padding: 4rpx 16rpx;
  border-radius: 8rpx;
  font-size: 22rpx;
}
.step-arrow {
  margin-left: 10rpx;
  font-size: 22rpx;
  color: #909399;
  transition: transform 0.2s;
}
.step-arrow.expanded {
  transform: rotate(180deg);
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
/* 展开明细 */
.step-detail {
  margin-top: 18rpx;
  padding-top: 18rpx;
  border-top: 1rpx solid #f0f2f5;
}
.section {
  margin-bottom: 20rpx;
}
.section:last-child {
  margin-bottom: 0;
}
.section-title {
  display: block;
  margin-bottom: 10rpx;
  font-size: 24rpx;
  font-weight: 600;
  color: #606266;
}
/* 断言/异常条目 */
.error-item {
  margin-bottom: 14rpx;
  padding: 16rpx;
  background-color: #fef0f0;
  border-radius: 10rpx;
}
.error-head {
  display: flex;
  align-items: center;
}
.error-type {
  flex-shrink: 0;
  padding: 2rpx 12rpx;
  border-radius: 6rpx;
  background-color: #f56c6c;
  color: #ffffff;
  font-size: 20rpx;
}
.error-type-exception {
  background-color: #e6a23c;
}
.error-name {
  margin-left: 12rpx;
  font-size: 24rpx;
  color: #303133;
  font-weight: 600;
  word-break: break-all;
}
.error-compare {
  margin-top: 10rpx;
  display: flex;
  flex-direction: column;
}
.compare-line {
  font-size: 24rpx;
  color: #606266;
  word-break: break-all;
}
.compare-line.actual {
  color: #f56c6c;
}
.error-message {
  display: block;
  margin-top: 10rpx;
  font-size: 22rpx;
  color: #606266;
  white-space: pre-wrap;
  word-break: break-all;
  max-height: 300rpx;
  overflow-y: auto;
}
/* 响应/日志代码块 */
.code-block {
  display: block;
  padding: 16rpx;
  background-color: #f8f9fb;
  border-radius: 10rpx;
  font-family: monospace;
  font-size: 22rpx;
  color: #606266;
  white-space: pre-wrap;
  word-break: break-all;
  max-height: 480rpx;
  overflow-y: auto;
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
</style>
