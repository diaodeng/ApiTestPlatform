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

      <!-- 展开区：断言/异常 → 请求 → 响应 → 日志 -->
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

        <!-- 请求（执行历史保存的是变量渲染后的实际请求） -->
        <view v-if="step.request" class="section">
          <view class="section-head">
            <text class="section-title">请求</text>
          </view>
          <view class="kv-line">
            <text class="kv-label">Method</text>
            <text class="kv-value" selectable>{{ step.request.method || '-' }}</text>
          </view>
          <view class="kv-line">
            <text class="kv-label">URL</text>
            <text class="kv-value" selectable>{{ step.request.url || '-' }}</text>
          </view>
          <!-- Query 参数 / 请求头：键值对逐行展示 -->
          <template v-if="step.request.params.length">
            <text class="kv-subtitle">Query 参数</text>
            <view v-for="(pair, pairIndex) in step.request.params" :key="`p${pairIndex}`" class="kv-line">
              <text class="kv-label" selectable>{{ pair.key }}</text>
              <text class="kv-value" selectable>{{ pair.value }}</text>
            </view>
          </template>
          <template v-if="step.request.headers.length">
            <text class="kv-subtitle">请求头</text>
            <view v-for="(pair, pairIndex) in step.request.headers" :key="`h${pairIndex}`" class="kv-line">
              <text class="kv-label" selectable>{{ pair.key }}</text>
              <text class="kv-value" selectable>{{ pair.value }}</text>
            </view>
          </template>
          <!-- 请求体：JSON / Data，支持格式化切换（换行 + 缩进） -->
          <template v-if="step.request.jsonText">
            <view class="section-head">
              <text class="kv-subtitle">请求体 JSON</text>
              <text class="format-toggle" @click="toggleBodyFormat(index)">格式化：{{ isBodyFormatted(index) ? '开' : '关' }}</text>
            </view>
            <text class="code-block" :class="{ 'code-block-nowrap': !isWrapped(index) }" selectable>{{ displayBodyText(index, step.request.jsonText, step.request.dataText) }}</text>
          </template>
          <template v-if="step.request.dataText">
            <text class="kv-subtitle">请求体 Data</text>
            <text class="code-block" :class="{ 'code-block-nowrap': !isWrapped(index) }" selectable>{{ step.request.dataText }}</text>
          </template>
        </view>

        <!-- 响应：支持格式化切换 + 换行切换（不换行时左右滑动查看） -->
        <view v-if="step.response" class="section">
          <view class="section-head">
            <text class="section-title">响应{{ step.response.statusCode ? `（${step.response.statusCode}）` : '' }}</text>
            <view class="head-toggles">
              <text v-if="responseIsJson(step.response)" class="format-toggle" @click="toggleBodyFormat(index)">
                {{ isBodyFormatted(index) ? '格式化' : '原始' }}
              </text>
              <text class="format-toggle" @click="toggleWrap(index)">{{ isWrapped(index) ? '换行：开' : '换行：关' }}</text>
            </view>
          </view>
          <text class="code-block" :class="{ 'code-block-nowrap': !isWrapped(index) }" selectable>{{ responseDisplayText(index, step.response) }}</text>
        </view>

        <!-- 日志：支持换行切换（不换行时左右滑动查看） -->
        <view v-if="step.logs && (step.logs.before || step.logs.after || step.logs.error)" class="section">
          <view class="section-head">
            <text class="section-title">日志</text>
            <text class="format-toggle" @click="toggleWrap(index)">{{ isWrapped(index) ? '换行：开' : '换行：关' }}</text>
          </view>
          <text class="code-block" :class="{ 'code-block-nowrap': !isWrapped(index) }" selectable>{{ step.logs.error ? step.logs.error : (step.logs.before || '') + (step.logs.after || '') }}</text>
        </view>

        <!-- 无任何明细 -->
        <view v-if="!step.errors.length && !step.request && !step.response && !(step.logs && (step.logs.before || step.logs.after || step.logs.error))" class="section">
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
 * - 展开区：断言/异常（error_events，置顶）→ 请求（渲染后的 method/url/query/头/体）→ 响应
 *   （body||text，gzip+base64 串自动解压，JSON 可格式化）→ 日志（异常步骤展示 error，
 *   其余 before_request+after_response 拼接）；响应/日志支持"换行"切换，关闭换行时内容
 *   单行显示可左右滑动查看；全部文本可长按选择复制。
 * 权限：hrm:history:detail。
 */
import { ref, computed } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import { getRunHistoryDetail } from '../../api/case'
import { normalizeStep, prettyJsonText } from '../../utils/run-data'
import { CASE_RUN_STATUS_OPTIONS, getCaseRunStatusColor, getCaseRunStatusLabel, getStepTypeLabel } from '../../constants'

const detailId = ref(null)
const caseName = ref('')
/** 归一化后的步骤列表 */
const steps = ref([])
const loading = ref(false)
/** 当前展开的步骤下标 */
const expandedIndex = ref(null)
/** 展开态的显示开关（按步骤下标记录，收起即清理）：formatted=格式化（请求体与响应共用），wrapped=自动换行 */
const displayState = ref({})

/** 失败步骤数（status 非 1 且有执行结果的步骤） */
const failedCount = computed(() =>
  steps.value.filter((step) => step.status != null && Number(step.status) !== 1).length
)

/**
 * 读取指定步骤的显示开关（无记录时默认：格式化开、换行开）。
 * @param {number} index 步骤下标
 * @returns {object} { formatted: boolean, wrapped: boolean }
 */
function getDisplayState(index) {
  const state = displayState.value[index]
  return { formatted: true, wrapped: true, ...state }
}

/**
 * 切换指定步骤的格式化开关（作用于请求体与响应）。
 * @param {number} index 步骤下标
 */
function toggleBodyFormat(index) {
  const state = getDisplayState(index)
  displayState.value = { ...displayState.value, [index]: { ...state, formatted: !state.formatted } }
}

/**
 * 切换指定步骤的自动换行开关（关闭时内容单行、可左右滑动）。
 * @param {number} index 步骤下标
 */
function toggleWrap(index) {
  const state = getDisplayState(index)
  displayState.value = { ...displayState.value, [index]: { ...state, wrapped: !state.wrapped } }
}

/** 指定步骤是否处于格式化状态 */
function isBodyFormatted(index) {
  return getDisplayState(index).formatted
}

/** 指定步骤是否处于自动换行状态 */
function isWrapped(index) {
  return getDisplayState(index).wrapped
}

/**
 * 响应体原始文本（body 优先，其次 text）。
 * @param {object} response 归一化响应
 * @returns {string} 原始文本
 */
function responseRawText(response) {
  return response.body || response.text || '（空响应）'
}

/** 响应体是否为可格式化的 JSON（按 content-type 或内容首字符判断） */
function responseIsJson(response) {
  const contentType = String(response.contentType || '').toLowerCase()
  if (contentType.includes('json')) return true
  return /^\s*[{[]/.test(String(response.body || response.text || ''))
}

/**
 * 响应展示文本：格式化开关打开且内容为 JSON 时输出美化文本，否则原样。
 * @param {number} index 步骤下标
 * @param {object} response 归一化响应
 * @returns {string} 展示文本
 */
function responseDisplayText(index, response) {
  const raw = responseRawText(response)
  if (!getDisplayState(index).formatted) return raw
  return prettyJsonText(raw)
}

/**
 * 请求体展示文本：格式化开关打开时 JSON 请求体已按两空格缩进归一化，
 * 关闭时回退为紧凑原文（去除格式化带来的换行缩进不可逆，这里直接用原始 JSON 紧凑串）。
 * @param {number} index 步骤下标
 * @param {string} jsonText 归一化后的 JSON 文本（默认已格式化）
 * @param {string} dataText 归一化后的 Data 文本
 * @returns {string} 展示文本
 */
function displayBodyText(index, jsonText, dataText) {
  if (getDisplayState(index).formatted) return jsonText
  try {
    return JSON.stringify(JSON.parse(jsonText))
  } catch (error) {
    return jsonText
  }
}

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
 * data.request.teststeps 为 snake_case，request 为变量渲染后的实际请求，
 * response/logs 可能是 gzip+base64 压缩串，统一经 utils/run-data.js 归一化后渲染。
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
    displayState.value = {}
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
/* 区块标题行：标题 + 右侧切换按钮 */
.section-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin-bottom: 10rpx;
}
.section-head .section-title {
  margin-bottom: 0;
}
.head-toggles {
  display: flex;
  align-items: center;
}
/* 格式化/换行切换按钮 */
.format-toggle {
  flex-shrink: 0;
  margin-left: 16rpx;
  padding: 4rpx 16rpx;
  border-radius: 8rpx;
  background-color: #ecf5ff;
  color: #409eff;
  font-size: 22rpx;
}
/* 键值对行（Method/URL/Query/请求头） */
.kv-line {
  display: flex;
  align-items: flex-start;
  padding: 8rpx 16rpx;
  background-color: #f8f9fb;
  border-radius: 8rpx;
  margin-bottom: 8rpx;
}
.kv-label {
  flex-shrink: 0;
  max-width: 40%;
  margin-right: 16rpx;
  font-family: monospace;
  font-size: 22rpx;
  color: #909399;
  word-break: break-all;
}
.kv-value {
  flex: 1;
  min-width: 0;
  font-family: monospace;
  font-size: 22rpx;
  color: #606266;
  word-break: break-all;
}
.kv-subtitle {
  display: block;
  margin: 12rpx 0 8rpx;
  font-size: 22rpx;
  font-weight: 600;
  color: #909399;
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
/* 响应/日志/请求体代码块 */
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
/* 关闭自动换行：单行横向滚动，左右滑动查看长数据 */
.code-block-nowrap {
  white-space: pre;
  word-break: normal;
  overflow-x: auto;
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
