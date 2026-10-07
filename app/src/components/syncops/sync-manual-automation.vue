<template>
  <view class="panel">
    <!-- 表单：工单号必填 + 补跑来源 -->
    <view class="form-item">
      <text class="form-label">工单号（必填）</text>
      <input
        v-model="ticketNo"
        class="form-input"
        placeholder="如 INC00002081089"
        placeholder-class="input-placeholder"
      />
    </view>
    <view class="form-item">
      <text class="form-label">补跑来源</text>
      <view class="picker-options">
        <view
          v-for="option in SOURCE_OPTIONS"
          :key="option.value"
          class="picker-option"
          :class="{ selected: source === option.value }"
          @click="source = option.value"
        >
          <text>{{ option.label }}</text>
        </view>
      </view>
      <text class="form-hint">{{ sourceHint }}</text>
    </view>

    <view class="btn-row">
      <button class="panel-btn primary" :disabled="running" @click="onRun">
        {{ running ? '执行中...' : '执行补跑' }}
      </button>
    </view>

    <!-- 结果 -->
    <view v-if="result" class="result-box ok">
      <text class="result-text strong">补跑已执行完成：{{ result.ticketNo || ticketNo }}</text>
      <text v-if="result.recordId" class="result-sub">多维表格记录：{{ result.recordId }}</text>
      <text v-if="source === 'database'" class="result-sub">本地快照模式未覆盖工单字段，仅重放后处理自动化（识别/翻译/日志/AI/群推送按场景开关执行）</text>
    </view>
  </view>
</template>

<script setup>
/**
 * 补跑同步自动化面板。
 * - POST /ticket/sync/automation/manual-run 指定单工单手动补跑：
 *   source=bitable 按工单号查飞书多维表格（忽略定时开关与筛选窗口），精确匹配后
 *   复用外部同步入库与 bitable_pull 后处理；
 *   source=database 从本地工单快照重放后处理自动化，不调用同步入库、不覆盖工单字段。
 * - 补跑会真实触发识别/翻译/日志/AI/群推送等自动化动作，执行前二次确认。
 * 权限：ticket:sync:config:edit。
 */
import { ref, computed } from 'vue'
import { runManualAutomation } from '../../api/syncOps'

/** 补跑来源选项 */
const SOURCE_OPTIONS = [
  { label: '多维表格重放', value: 'bitable' },
  { label: '本地快照重放', value: 'database' }
]

const ticketNo = ref('')
const source = ref('bitable')
const running = ref(false)
const result = ref(null)

/** 来源说明文案 */
const sourceHint = computed(() =>
  source.value === 'bitable'
    ? '按工单号查询飞书多维表格并重新入库，触发完整的同步后处理链路'
    : '不查询多维表格，直接用本地已有工单数据重放后处理自动化'
)

/** 执行补跑（二次确认） */
function onRun() {
  const no = String(ticketNo.value || '').trim()
  if (!no) {
    uni.showToast({ title: '请填写工单号', icon: 'none' })
    return
  }
  const sourceText = source.value === 'bitable' ? '多维表格重放' : '本地快照重放'
  uni.showModal({
    title: '补跑自动化',
    content: `确定对工单 ${no} 执行「${sourceText}」吗？将真实触发识别/翻译/日志/AI/群推送等自动化动作。`,
    success: (res) => {
      if (!res.confirm) return
      running.value = true
      result.value = null
      runManualAutomation({ ticketNo: no, source: source.value })
        .then((response) => {
          result.value = response.data || {}
          uni.showToast({ title: '补跑完成', icon: 'success' })
        })
        .catch(() => {})
        .finally(() => {
          running.value = false
        })
    }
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
.form-hint {
  display: block;
  margin-top: 10rpx;
  font-size: 24rpx;
  color: #909399;
  line-height: 1.5;
}
.input-placeholder {
  color: #c0c4cc;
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
  line-height: 1.5;
}
</style>
