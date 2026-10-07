<template>
  <view class="panel">
    <!-- 表单：时间范围（可选，留空按配置默认窗口） -->
    <view class="form-item">
      <text class="form-label">开始时间（可选，格式 2026-10-07 09:00:00）</text>
      <input
        v-model="startTime"
        class="form-input"
        placeholder="留空则按通知配置的时间窗口"
        placeholder-class="input-placeholder"
      />
    </view>
    <view class="form-item">
      <text class="form-label">结束时间（可选）</text>
      <input
        v-model="endTime"
        class="form-input"
        placeholder="留空则按通知配置的时间窗口"
        placeholder-class="input-placeholder"
      />
    </view>

    <view class="btn-row">
      <button class="panel-btn primary" :disabled="running" @click="onRun">
        {{ running ? '执行中...' : '执行汇总通知' }}
      </button>
    </view>

    <!-- 执行结果 -->
    <view v-if="skipped" class="result-box warn">
      <text class="result-text">已跳过：{{ skipped }}</text>
    </view>
    <view v-if="result" class="result-box ok">
      <text class="result-text strong">汇总通知已执行：统计工单 {{ totalCount }} 条</text>
      <text v-if="result.pushSuccessCount != null" class="result-sub">推送成功渠道：{{ result.pushSuccessCount }}</text>
      <text v-if="result.dataSource" class="result-sub">数据源：{{ result.dataSource === 'local' ? '本地工单' : '多维表格' }}</text>
    </view>
  </view>
</template>

<script setup>
/**
 * 工单汇总统计通知面板。
 * - POST /ticket/sync/notify/summary/run 手动触发一次汇总统计并按配置推送；
 * - 时间范围可选（'YYYY-MM-DD HH:mm:ss'），留空按通知配置默认窗口；开始不得晚于结束；
 * - skipped 时展示跳过原因（如通知未启用、窗口内无工单等）。
 * 权限：ticket:sync:config:edit。
 */
import { ref, computed } from 'vue'
import { runSummaryReport } from '../../api/syncOps'

const startTime = ref('')
const endTime = ref('')
const running = ref(false)
const result = ref(null)
const skipped = ref('')

/** 统计工单总数（结果缺失时显示 0） */
const totalCount = computed(() => {
  const summary = result.value && result.value.statSummary
  return (summary && (summary.totalCount ?? summary.total)) ?? 0
})

/**
 * 校验时间格式（YYYY-MM-DD HH:mm:ss，可选字段）。
 * @param {string} value 输入文本
 * @returns {boolean} 是否为空或格式合法
 */
function isValidTime(value) {
  const text = String(value || '').trim()
  if (!text) return true
  return /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/.test(text)
}

/** 执行汇总通知 */
function onRun() {
  const start = String(startTime.value || '').trim()
  const end = String(endTime.value || '').trim()
  if (!isValidTime(start) || !isValidTime(end)) {
    uni.showToast({ title: '时间格式应为 2026-10-07 09:00:00', icon: 'none' })
    return
  }
  if (start && end && start > end) {
    uni.showToast({ title: '开始时间不能晚于结束时间', icon: 'none' })
    return
  }
  running.value = true
  result.value = null
  skipped.value = ''
  runSummaryReport({ startTime: start || null, endTime: end || null })
    .then((res) => {
      const data = res.data || {}
      if (data.skipped) {
        skipped.value = data.skipReason || '配置未启用'
        return
      }
      result.value = data
      uni.showToast({ title: '执行完成', icon: 'success' })
    })
    .catch(() => {})
    .finally(() => {
      running.value = false
    })
}
</script>

<style scoped>
.form-item {
  margin-bottom: 20rpx;
}
.form-label {
  display: block;
  font-size: 26rpx;
  color: #606266;
  margin-bottom: 10rpx;
}
.form-input {
  height: 72rpx;
  padding: 0 20rpx;
  background-color: #f5f6fa;
  border-radius: 10rpx;
  font-size: 28rpx;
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
  background-color: #f0f2f5;
  color: #303133;
}
.panel-btn.primary {
  background-color: #409eff;
  color: #ffffff;
}
.panel-btn[disabled] {
  opacity: 0.6;
}
.result-box {
  margin-top: 20rpx;
  padding: 20rpx;
  background-color: #f8f9fb;
  border-radius: 12rpx;
}
.result-box.ok {
  background-color: #f0f9eb;
}
.result-box.warn {
  background-color: #fdf6ec;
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
