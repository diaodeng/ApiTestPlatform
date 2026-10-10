<template>
  <view class="panel">
    <!-- 统计方案多选（来自同步配置 customStatisticsProfiles） -->
    <view class="form-item">
      <view class="label-row">
        <text class="form-label">统计方案（不选=全部启用方案）</text>
        <text class="form-link" @click="loadProfiles">{{ profilesLoaded ? '刷新' : '加载方案' }}</text>
      </view>
      <view v-if="profilesLoading" class="picker-tip"><text>加载中...</text></view>
      <view v-else-if="profileOptions.length === 0" class="picker-tip">
        <text>暂无方案数据：点击右上「加载方案」读取同步配置；无权限或无方案时可直接执行（默认全部启用方案）</text>
      </view>
      <view v-else class="picker-options">
        <view
          v-for="option in profileOptions"
          :key="option.value"
          class="picker-option"
          :class="{ selected: isSelected(option.value), disabled: !option.enabled }"
          @click="toggleProfile(option)"
        >
          <text>{{ option.label }}</text>
        </view>
      </view>
    </view>

    <!-- 时间范围（可选，成对） -->
    <view class="form-item">
      <text class="form-label">时间范围（可选，成对填写）</text>
      <view class="time-row">
        <input
          v-model="startTime"
          class="form-input half"
          placeholder="开始 2026-10-07 09:00:00"
          placeholder-class="input-placeholder"
        />
        <text class="time-sep">至</text>
        <input
          v-model="endTime"
          class="form-input half"
          placeholder="结束 2026-10-07 18:00:00"
          placeholder-class="input-placeholder"
        />
      </view>
    </view>

    <!-- 是否同时发送通知 -->
    <view class="form-item switch-row">
      <text class="form-label no-margin">执行后发送通知</text>
      <switch :checked="send" color="#409eff" @change="onSendChange" />
    </view>

    <view class="btn-row">
      <button class="panel-btn primary" :disabled="running" @click="onRun">
        {{ running ? '执行中...' : (send ? '执行并发送' : '仅统计（不发送）') }}
      </button>
    </view>

    <!-- 结果卡片列表 -->
    <view v-for="(item, index) in results" :key="index" class="result-box">
      <text class="result-text strong">{{ item.profileLabel || item.profileCode }}：共 {{ item.totalCount }} 条</text>
      <text v-if="item.unmatchedCount != null" class="result-sub">未匹配分组：{{ item.unmatchedCount }} 条</text>
      <view v-if="item.groups && item.groups.length" class="group-chips">
        <view v-for="(group, gIndex) in item.groups" :key="gIndex" class="group-chip">
          <text>{{ group.label || group.code }} × {{ group.count }}</text>
        </view>
      </view>
      <view v-if="item.topTickets && item.topTickets.length" class="top-tickets">
        <view v-for="(ticket, tIndex) in item.topTickets" :key="tIndex" class="ticket-row">
          <text class="ticket-no">{{ ticket.ticketNo }}</text>
          <text class="ticket-title">{{ ticket.title || '' }}</text>
        </view>
      </view>
    </view>
  </view>
</template>

<script setup>
/**
 * 自定义统计执行面板。
 * - 方案列表读取同步配置 GET /ticket/sync/automation 的 customStatisticsProfiles
 *   （首次展开时加载，失败可手输场景降级：不选方案直接执行=按全部启用方案统计）；
 * - POST /ticket/sync/custom-statistics/run 执行：profileCodes 空为全部启用方案；
 *   时间范围可选但必须成对；send=false 仅统计不发送；
 * - 结果按方案渲染卡片（总数/未匹配数/分组计数/Top 工单）。
 * 权限：执行 ticket:sync:config:edit；读方案需要 ticket:sync:config:list。
 */
import { ref, computed, watch } from 'vue'
import { getSyncAutomationConfig, runCustomStatistics } from '../../api/syncOps'

const props = defineProps({
  /** 是否处于展开状态（首次展开时加载方案列表） */
  active: { type: Boolean, default: false }
})

/** 方案选项与加载状态 */
const profileOptions = ref([])
const profilesLoading = ref(false)
const profilesLoaded = ref(false)
/** 已选方案编码集合 */
const selectedCodes = ref([])
const startTime = ref('')
const endTime = ref('')
const send = ref(true)
const running = ref(false)
/** 执行结果数组（每方案一项） */
const results = ref([])

/** 时间输入是否已填（用于成对校验提示） */
const hasTimeInput = computed(() => !!(String(startTime.value).trim() || String(endTime.value).trim()))

// 首次展开时自动加载方案列表
watch(
  () => props.active,
  (val) => {
    if (val && !profilesLoaded.value && !profilesLoading.value) {
      loadProfiles()
    }
  },
  { immediate: true }
)

/** 从同步配置读取统计方案列表（失败静默，保留"全部方案"降级路径） */
async function loadProfiles() {
  profilesLoading.value = true
  try {
    const res = await getSyncAutomationConfig()
    const data = res.data || {}
    const profiles = Array.isArray(data.customStatisticsProfiles) ? data.customStatisticsProfiles : []
    profileOptions.value = profiles.map((profile) => ({
      value: String(profile.profileCode || ''),
      label: `${profile.label || profile.profileCode}${profile.enabled === false ? '（未启用）' : ''}`,
      enabled: profile.enabled !== false
    }))
    profilesLoaded.value = true
  } catch (error) {
    // 无权限或配置读取失败：清空选项，允许直接按全部方案执行
    profileOptions.value = []
    profilesLoaded.value = true
  } finally {
    profilesLoading.value = false
  }
}

/**
 * 判断方案是否已选。
 * @param {string} value 方案编码
 * @returns {boolean} 是否已选
 */
function isSelected(value) {
  return selectedCodes.value.includes(value)
}

/**
 * 切换方案选择（未启用方案不可选）。
 * @param {object} option 方案选项 { value, label, enabled }
 */
function toggleProfile(option) {
  if (!option.enabled) return
  if (isSelected(option.value)) {
    selectedCodes.value = selectedCodes.value.filter((code) => code !== option.value)
  } else {
    selectedCodes.value = selectedCodes.value.concat(option.value)
  }
}

/** 切换是否发送通知 */
function onSendChange(event) {
  send.value = !!event.detail.value
}

/** 执行统计 */
function onRun() {
  const start = String(startTime.value || '').trim()
  const end = String(endTime.value || '').trim()
  const timePattern = /^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}$/
  if ((start && !timePattern.test(start)) || (end && !timePattern.test(end))) {
    uni.showToast({ title: '时间格式应为 2026-10-07 09:00:00', icon: 'none' })
    return
  }
  if (hasTimeInput.value && (!start || !end)) {
    uni.showToast({ title: '时间范围需要成对填写', icon: 'none' })
    return
  }
  if (start && end && start > end) {
    uni.showToast({ title: '开始时间不能晚于结束时间', icon: 'none' })
    return
  }
  running.value = true
  results.value = []
  runCustomStatistics({
    profileCodes: selectedCodes.value.length ? selectedCodes.value : null,
    startTime: start || null,
    endTime: end || null,
    send: send.value
  })
    .then((res) => {
      const data = Array.isArray(res.data) ? res.data : []
      results.value = data
      uni.showToast({ title: `统计完成（${data.length} 个方案）`, icon: 'success' })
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
.label-row {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 10rpx;
}
.form-label {
  font-size: 26rpx;
  color: #606266;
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
  line-height: 1.6;
}
.picker-options {
  display: flex;
  flex-wrap: wrap;
}
.picker-option {
  padding: 10rpx 22rpx;
  margin: 0 14rpx 14rpx 0;
  border-radius: 28rpx;
  background-color: #f0f2f5;
  font-size: 26rpx;
  color: #606266;
}
.picker-option.selected {
  background-color: #409eff;
  color: #ffffff;
}
.picker-option.disabled {
  opacity: 0.45;
}
.time-row {
  display: flex;
  align-items: center;
}
.form-input {
  height: 72rpx;
  padding: 0 16rpx;
  background-color: #f5f6fa;
  border-radius: 10rpx;
  font-size: 26rpx;
}
.form-input.half {
  flex: 1;
  min-width: 0;
}
.time-sep {
  padding: 0 12rpx;
  font-size: 26rpx;
  color: #909399;
}
.input-placeholder {
  color: #c0c4cc;
}
.switch-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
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
  background-color: #f8f9fb;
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
.group-chips {
  display: flex;
  flex-wrap: wrap;
  margin-top: 12rpx;
}
.group-chip {
  padding: 6rpx 16rpx;
  margin: 0 12rpx 12rpx 0;
  border-radius: 8rpx;
  background-color: #ecf5ff;
  font-size: 24rpx;
  color: #409eff;
}
.top-tickets {
  margin-top: 8rpx;
}
.ticket-row {
  display: flex;
  padding: 8rpx 0;
  border-top: 1rpx solid #f0f2f5;
}
.ticket-no {
  width: 220rpx;
  flex-shrink: 0;
  font-size: 24rpx;
  color: #409eff;
}
.ticket-title {
  flex: 1;
  min-width: 0;
  font-size: 24rpx;
  color: #606266;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
</style>
