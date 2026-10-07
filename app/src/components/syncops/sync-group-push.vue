<template>
  <view class="panel">
    <!-- 表单：工单号必填 + 强制推送开关 -->
    <view class="form-item">
      <text class="form-label">工单号（必填）</text>
      <input
        v-model="ticketNo"
        class="form-input"
        placeholder="如 INC00002081089"
        placeholder-class="input-placeholder"
      />
    </view>
    <view class="form-item switch-row">
      <view class="switch-label-box">
        <text class="form-label no-margin">强制推送</text>
        <text class="form-hint">绕过「仅一次成功发送」去重标记重新发送</text>
      </view>
      <switch :checked="forcePush" color="#409eff" @change="onForceChange" />
    </view>

    <view class="btn-row">
      <button class="panel-btn primary" :disabled="running" @click="onSend">
        {{ running ? '发送中...' : '发送群消息' }}
      </button>
    </view>

    <!-- 结果 -->
    <view v-if="skipped" class="result-box warn">
      <text class="result-text">已跳过：{{ skipped }}</text>
    </view>
    <view v-if="result" class="result-box ok">
      <text v-if="result.alreadySent && !result.forcePush" class="result-text">该工单此前已成功推送过群消息（去重标记生效，未重复发送）</text>
      <text v-else class="result-text strong">发送完成：推送渠道成功 {{ result.pushSuccessCount ?? 0 }} 个，群成功 {{ result.chatSuccessCount ?? 0 }} 个</text>
      <text v-if="result.groupPushSentOnceUpdated" class="result-sub">已更新该工单的自动推送去重标记</text>
      <text v-if="result.scene" class="result-sub">触发场景：{{ result.scene === 'manual_force' ? '手动强制' : '手动' }}</text>
    </view>
  </view>
</template>

<script setup>
/**
 * 手动发群消息面板。
 * - POST /ticket/sync/notify/group/send-by-ticket 按工单号推送工单信息到配置的飞书群；
 * - 强制推送（forcePush）绕过「仅一次成功发送」去重标记，发送前二次确认；
 * - skipped 时展示跳过原因（如群推送未启用、条件不满足等）。
 * 权限：ticket:sync:config:edit。
 */
import { ref } from 'vue'
import { sendGroupPushByTicket } from '../../api/syncOps'

const ticketNo = ref('')
const forcePush = ref(false)
const running = ref(false)
const result = ref(null)
const skipped = ref('')

/** 切换强制推送 */
function onForceChange(event) {
  forcePush.value = !!event.detail.value
}

/** 发送群消息（强制推送时二次确认） */
function onSend() {
  const no = String(ticketNo.value || '').trim()
  if (!no) {
    uni.showToast({ title: '请填写工单号', icon: 'none' })
    return
  }
  const doSend = () => {
    running.value = true
    result.value = null
    skipped.value = ''
    sendGroupPushByTicket({ ticketNo: no, forcePush: forcePush.value })
      .then((res) => {
        const data = res.data || {}
        if (data.skipped) {
          skipped.value = data.skipReason || '不满足发送条件'
          return
        }
        result.value = data
        uni.showToast({ title: '发送完成', icon: 'success' })
      })
      .catch(() => {})
      .finally(() => {
        running.value = false
      })
  }
  if (forcePush.value) {
    uni.showModal({
      title: '强制推送',
      content: `确定对工单 ${no} 强制推送群消息吗？该工单此前已推送过也会再次发送。`,
      success: (res) => {
        if (res.confirm) doSend()
      }
    })
    return
  }
  doSend()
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
.form-label.no-margin {
  margin-bottom: 0;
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
