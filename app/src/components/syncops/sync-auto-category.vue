<template>
  <view class="panel">
    <!-- 未归类统计（首次展开自动加载） -->
    <view class="stats-box">
      <view class="stats-head">
        <text class="form-label no-margin">未归类统计</text>
        <text class="form-link" @click="loadStats">刷新</text>
      </view>
      <view v-if="statsLoading" class="picker-tip"><text>统计中...</text></view>
      <view v-else-if="stats" class="stats-body">
        <text class="stats-line">工单总数 {{ stats.totalCount }} · 已归类 {{ stats.categorizedCount }} · 未归类 {{ stats.uncategorizedCount }}（{{ statsPercent }}）</text>
      </view>
    </view>

    <!-- 归类策略 -->
    <view class="form-item">
      <text class="form-label">归类策略</text>
      <view class="picker-options">
        <view
          v-for="option in STRATEGY_OPTIONS"
          :key="option.value"
          class="picker-option"
          :class="{ selected: strategy === option.value }"
          @click="strategy = option.value"
        >
          <text>{{ option.label }}</text>
        </view>
      </view>
    </view>

    <!-- AI 提示词（仅 ai 策略） -->
    <view v-if="strategy === 'ai'" class="form-item">
      <text class="form-label">AI 提示词（留空走系统配置）</text>
      <picker mode="selector" :range="promptLabels" @change="onPromptChange">
        <view class="form-picker">
          <text :class="{ placeholder: !selectedPromptLabel }">{{ selectedPromptLabel || '选择AI提示词模板' }}</text>
        </view>
      </picker>
    </view>

    <!-- 正则规则（仅 regex 策略） -->
    <view v-if="strategy === 'regex'" class="form-item">
      <text class="form-label">正则规则（JSON 数组，如 [{"pattern":"支付|扣款","category":"支付问题"}]）</text>
      <textarea
        v-model="regexText"
        class="form-textarea"
        :maxlength="-1"
        placeholder='[{"pattern":"支付|扣款","category":"支付问题"}]'
        placeholder-class="input-placeholder"
      />
    </view>

    <!-- 范围开关 -->
    <view class="form-item switch-row">
      <text class="form-label no-margin">仅处理未归类工单</text>
      <switch :checked="onlyUncategorized" color="#409eff" @change="onOnlyChange" />
    </view>
    <view class="form-item switch-row">
      <view class="switch-label-box">
        <text class="form-label no-margin">扫描全部工单</text>
        <text class="form-hint">忽略分页，全量扫描（建议配合强制重归类使用）</text>
      </view>
      <switch :checked="allTickets" color="#409eff" @change="onAllChange" />
    </view>
    <view class="form-item switch-row">
      <view class="switch-label-box">
        <text class="form-label no-margin">强制重归类</text>
        <text class="form-hint">覆盖已归类工单的现有分类结果</text>
      </view>
      <switch :checked="forceReclassify" color="#409eff" @change="onForceChange" />
    </view>

    <!-- 指定工单号 -->
    <view class="form-item">
      <text class="form-label">指定工单号（可选，逗号/空格分隔，填写后优先按指定工单执行）</text>
      <textarea
        v-model="ticketNosText"
        class="form-textarea short"
        :maxlength="-1"
        placeholder="INC00002081089, INC00002081090"
        placeholder-class="input-placeholder"
      />
    </view>

    <view class="btn-row">
      <button class="panel-btn primary" :disabled="running" @click="onRun">
        {{ running ? '执行中...' : '执行重归类' }}
      </button>
    </view>

    <!-- 执行结果 -->
    <view v-if="result" class="result-box ok">
      <text class="result-text strong">重归类执行完成：成功 {{ result.successCount ?? 0 }} · 跳过 {{ result.skippedCount ?? 0 }} · 失败 {{ result.failedCount ?? 0 }}</text>
      <text class="result-sub">命中 {{ result.selectedCount ?? 0 }} 条 · 策略：{{ strategyLabel(result.strategy || strategy) }}</text>
      <text class="result-sub">未归类统计已自动刷新</text>
    </view>
  </view>
</template>

<script setup>
/**
 * 自动分类管理面板（未归类统计 + 批量重归类）。
 * - 统计：GET /ticket/sync/auto-category/stats，首次展开自动加载，可手动刷新；
 * - 重归类：POST /ticket/sync/auto-category/reclassify，策略 ai/regex/external_mapping；
 *   ai 策略可选 AI 提示词（GET /system/aiprompt/options，首次展开加载，留空走系统配置）；
 *   regex 策略粘贴 JSON 规则数组；指定工单号优先；扫描全部+强制重归类为全量覆盖操作（二次确认）；
 * - 执行成功后自动刷新未归类统计。
 * 权限：统计 ticket:sync:config:list；重归类 ticket:sync:config:edit。
 */
import { ref, computed, watch } from 'vue'
import { getAutoCategoryStats, reclassifyAutoCategory, listAiPromptOptions } from '../../api/syncOps'

const props = defineProps({
  /** 是否处于展开状态（首次展开时加载统计与提示词选项） */
  active: { type: Boolean, default: false }
})

/** 归类策略选项（与后端约定枚举一致） */
const STRATEGY_OPTIONS = [
  { label: 'AI归类', value: 'ai' },
  { label: '正则归类', value: 'regex' },
  { label: '映射归类', value: 'external_mapping' }
]

/** 统计状态 */
const stats = ref(null)
const statsLoading = ref(false)
/** 表单状态 */
const strategy = ref('ai')
const promptOptions = ref([])
const promptCode = ref('')
const regexText = ref('')
const onlyUncategorized = ref(true)
const allTickets = ref(false)
const forceReclassify = ref(false)
const ticketNosText = ref('')
const running = ref(false)
const result = ref(null)

/** 未归类占比文本 */
const statsPercent = computed(() => {
  if (!stats.value || !stats.value.totalCount) return '0%'
  const ratio = Number(stats.value.uncategorizedRatio)
  return Number.isFinite(ratio) ? `${Math.round(ratio * 100)}%` : '-'
})

/** AI 提示词下拉文案列表（picker 选择器需要字符串数组） */
const promptLabels = computed(() =>
  promptOptions.value.map(
    (item) => `${item.promptName || item.templateName || item.promptCode || item.templateCode}`
  )
)

/** 当前选中提示词的展示文案 */
const selectedPromptLabel = computed(() => {
  if (!promptCode.value) return ''
  const found = promptOptions.value.find((item) => item.promptCode === promptCode.value)
  return found ? found.promptName || found.promptCode : promptCode.value
})

// 首次展开时加载统计与提示词选项
watch(
  () => props.active,
  (val) => {
    if (val) {
      if (!stats.value && !statsLoading.value) loadStats()
      if (promptOptions.value.length === 0) loadPrompts()
    }
  },
  { immediate: true }
)

/** 拉取未归类统计 */
async function loadStats() {
  statsLoading.value = true
  try {
    const res = await getAutoCategoryStats()
    stats.value = res.data || null
  } catch (error) {
    stats.value = null
  } finally {
    statsLoading.value = false
  }
}

/** 拉取 AI 提示词选项（失败静默，留空走系统配置） */
async function loadPrompts() {
  try {
    const res = await listAiPromptOptions()
    promptOptions.value = Array.isArray(res.data) ? res.data : []
  } catch (error) {
    promptOptions.value = []
  }
}

/**
 * AI 提示词下拉选择回调。
 * @param {object} event picker change 事件，e.detail.value 为选中下标
 */
function onPromptChange(event) {
  const index = Number(event.detail.value)
  const option = promptOptions.value[index]
  promptCode.value = option ? option.promptCode || option.templateCode || '' : ''
}

/** 切换「仅未归类」 */
function onOnlyChange(event) {
  onlyUncategorized.value = !!event.detail.value
}

/** 切换「扫描全部」 */
function onAllChange(event) {
  allTickets.value = !!event.detail.value
}

/** 切换「强制重归类」 */
function onForceChange(event) {
  forceReclassify.value = !!event.detail.value
}

/**
 * 策略编码转中文文案。
 * @param {string} value 策略编码
 * @returns {string} 中文文案
 */
function strategyLabel(value) {
  const found = STRATEGY_OPTIONS.find((item) => item.value === value)
  return found ? found.label : value || '-'
}

/**
 * 解析指定工单号文本（逗号/空格/分号/换行分隔，去重去空）。
 * @returns {string[]|null} 工单号数组，未填写返回 null
 */
function parseTicketNos() {
  const text = String(ticketNosText.value || '').trim()
  if (!text) return null
  const nos = Array.from(
    new Set(
      text
        .split(/[\s,，;；]+/)
        .map((item) => item.trim())
        .filter((item) => item.length > 0)
    )
  )
  if (!nos.length) {
    throw new Error('指定工单号格式错误')
  }
  return nos
}

/**
 * 解析正则规则 JSON 文本（仅 regex 策略）。
 * @returns {Array|null} 规则数组，未填写返回 null
 */
function parseRegexRules() {
  if (strategy.value !== 'regex') return null
  const text = String(regexText.value || '').trim()
  if (!text) return null
  const parsed = JSON.parse(text)
  if (!Array.isArray(parsed)) {
    throw new Error('正则规则必须是 JSON 数组')
  }
  return parsed
}

/** 执行重归类（高风险组合二次确认） */
function onRun() {
  let ticketNos = null
  let regexRules = null
  try {
    ticketNos = parseTicketNos()
    regexRules = parseRegexRules()
  } catch (error) {
    uni.showToast({ title: error.message || '参数格式错误', icon: 'none' })
    return
  }
  if (strategy.value === 'regex' && !regexRules) {
    uni.showToast({ title: '正则策略需要填写规则 JSON', icon: 'none' })
    return
  }
  const payload = {
    ticketNos,
    strategy: strategy.value,
    aiPromptCode:
      strategy.value === 'ai' ? String(promptCode.value || '').trim() || null : null,
    onlyUncategorized: onlyUncategorized.value,
    allTickets: allTickets.value,
    forceReclassify: forceReclassify.value,
    pageNum: 1,
    pageSize: 100,
    regexRules
  }
  const dangerous = allTickets.value && forceReclassify.value
  const doRun = () => {
    running.value = true
    result.value = null
    reclassifyAutoCategory(payload)
      .then((res) => {
        result.value = res.data || {}
        uni.showToast({
          title: `成功 ${result.value.successCount ?? 0} 条`,
          icon: 'success'
        })
        // 执行完成后自动刷新未归类统计
        loadStats()
      })
      .catch(() => {})
      .finally(() => {
        running.value = false
      })
  }
  if (dangerous) {
    uni.showModal({
      title: '全量强制重归类',
      content: '将扫描全部工单并覆盖已归类工单的现有分类，确认执行吗？',
      success: (res) => {
        if (res.confirm) doRun()
      }
    })
    return
  }
  doRun()
}
</script>

<style scoped>
.stats-box {
  margin-bottom: 20rpx;
  padding: 18rpx 20rpx;
  background-color: #f8f9fb;
  border-radius: 12rpx;
}
.stats-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8rpx;
}
.stats-body {
  display: flex;
}
.stats-line {
  font-size: 26rpx;
  color: #606266;
  line-height: 1.6;
}
.form-item {
  margin-bottom: 20rpx;
}
.form-label {
  display: block;
  font-size: 26rpx;
  color: #606266;
  margin-bottom: 10rpx;
}
.form-label.no-margin {
  margin-bottom: 0;
}
.form-link {
  font-size: 24rpx;
  color: #409eff;
}
.picker-tip {
  font-size: 24rpx;
  color: #909399;
}
.picker-options {
  display: flex;
  flex-wrap: wrap;
}
.picker-option {
  padding: 10rpx 22rpx;
  margin: 0 14rpx 0 0;
  border-radius: 28rpx;
  background-color: #f0f2f5;
  font-size: 26rpx;
  color: #606266;
}
.picker-option.selected {
  background-color: #409eff;
  color: #ffffff;
}
.form-picker {
  height: 72rpx;
  padding: 0 20rpx;
  background-color: #f5f6fa;
  border-radius: 10rpx;
  font-size: 28rpx;
  color: #303133;
  display: flex;
  align-items: center;
}
.form-picker .placeholder {
  color: #c0c4cc;
}
.form-textarea {
  width: 100%;
  box-sizing: border-box;
  min-height: 140rpx;
  padding: 16rpx 20rpx;
  background-color: #f5f6fa;
  border-radius: 10rpx;
  font-size: 26rpx;
  line-height: 1.5;
}
.form-textarea.short {
  min-height: 90rpx;
}
.form-hint {
  display: block;
  margin-top: 4rpx;
  font-size: 22rpx;
  color: #909399;
}
.switch-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.switch-label-box {
  flex: 1;
  min-width: 0;
  margin-right: 16rpx;
}
.input-placeholder {
  color: #c0c4cc;
}
.btn-row {
  display: flex;
  margin-bottom: 8rpx;
}
.panel-btn {
  flex: 1;
  height: 76rpx;
  line-height: 76rpx;
  border-radius: 12rpx;
  font-size: 28rpx;
  background-color: #409eff;
  color: #ffffff;
}
.panel-btn[disabled] {
  opacity: 0.6;
}
.result-box {
  margin-top: 20rpx;
  padding: 20rpx;
  background-color: #f0f9eb;
  border-radius: 12rpx;
}
.result-text {
  font-size: 26rpx;
  color: #606266;
  line-height: 1.6;
}
.result-text.strong {
  font-weight: 600;
  color: #303133;
}
.result-sub {
  display: block;
  margin-top: 6rpx;
  font-size: 24rpx;
  color: #909399;
}
</style>
