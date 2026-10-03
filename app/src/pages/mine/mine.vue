<template>
  <view class="mine-page">
    <!-- 用户信息卡片 -->
    <view class="user-card">
      <view class="avatar">
        <text class="avatar-text">{{ avatarChar }}</text>
      </view>
      <view class="user-info">
        <text class="user-name">{{ userName || '未登录' }}</text>
        <text class="user-server">服务器：{{ serverUrl || '未设置' }}</text>
      </view>
    </view>

    <!-- 设置组 -->
    <view class="menu-group">
      <view class="menu-item" @click="editServerUrl">
        <text class="menu-label">服务器地址</text>
        <text class="menu-value">{{ serverUrl || '未设置' }}</text>
        <text class="menu-arrow">›</text>
      </view>
      <view class="menu-item" @click="showAbout">
        <text class="menu-label">关于</text>
        <text class="menu-value">v1.0.0</text>
        <text class="menu-arrow">›</text>
      </view>
    </view>

    <!-- 退出登录 -->
    <button v-if="isLoggedInNow" class="logout-btn" @click="handleLogout">退出登录</button>

    <!-- 服务器地址编辑弹层 -->
    <view v-if="editVisible" class="popup-mask" @click="editVisible = false">
      <view class="popup-body" @click.stop>
        <text class="popup-title">服务器地址</text>
        <input
          v-model="editUrl"
          class="popup-input"
          placeholder="如 http://192.168.1.10:8000"
          placeholder-class="input-placeholder"
        />
        <text class="popup-tip">修改后需重新登录才能生效</text>
        <view class="popup-actions">
          <button class="popup-btn" @click="editVisible = false">取消</button>
          <button class="popup-btn primary" @click="saveServerUrl">保存</button>
        </view>
      </view>
    </view>
  </view>
</template>

<script setup>
/**
 * “我的”页。
 * 功能：
 * - 展示当前登录用户与服务器地址
 * - 修改服务器地址（修改后强制重新登录，保证请求基址一致性）
 * - 退出登录（调后端 /logout 记录日志 + 清本地凭证，回登录页）
 */
import { ref, computed } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { logout as logoutApi } from '../../api/auth'
import {
  getUserInfo as readStoredUser,
  getServerUrl,
  setServerUrl,
  isLoggedIn,
  clearAuth
} from '../../utils/storage'

const userName = ref('')
const serverUrl = ref('')
const isLoggedInNow = ref(false)

// 编辑弹层状态
const editVisible = ref(false)
const editUrl = ref('')

/** 头像取用户名首字符 */
const avatarChar = computed(() => (userName.value ? userName.value.charAt(0).toUpperCase() : '?'))

onShow(() => {
  const info = readStoredUser()
  userName.value = info ? info.userName || info.username || '' : ''
  serverUrl.value = getServerUrl()
  isLoggedInNow.value = isLoggedIn()
})

/** 打开服务器地址编辑弹层 */
function editServerUrl() {
  editUrl.value = serverUrl.value
  editVisible.value = true
}

/** 保存服务器地址；地址变更时清凭证要求重新登录 */
function saveServerUrl() {
  const url = editUrl.value.trim()
  if (!url) {
    uni.showToast({ title: '地址不能为空', icon: 'none' })
    return
  }
  if (!/^https?:\/\//.test(url)) {
    uni.showToast({ title: '地址需以 http:// 或 https:// 开头', icon: 'none' })
    return
  }
  const changed = url.replace(/\/+$/, '') !== serverUrl.value
  setServerUrl(url)
  serverUrl.value = url.replace(/\/+$/, '')
  editVisible.value = false
  if (changed && isLoggedInNow.value) {
    // 基址变更后旧 token 对应的是旧环境，强制重新登录
    clearAuth()
    isLoggedInNow.value = false
    userName.value = ''
    uni.showModal({
      title: '提示',
      content: '服务器地址已变更，请重新登录',
      showCancel: false,
      success: () => {
        uni.reLaunch({ url: '/pages/login/login' })
      }
    })
  } else {
    uni.showToast({ title: '已保存', icon: 'success' })
  }
}

/** 关于弹窗 */
function showAbout() {
  uni.showModal({
    title: 'API 测试平台移动端',
    content: '工单查看与处理 v1.0.0\n后续支持：用例执行、报告查看',
    showCancel: false
  })
}

/** 退出登录：先调后端（失败忽略），本地清凭证后回登录页 */
function handleLogout() {
  uni.showModal({
    title: '提示',
    content: '确定退出登录吗？',
    success: async (res) => {
      if (!res.confirm) return
      await logoutApi()
      clearAuth()
      isLoggedInNow.value = false
      uni.reLaunch({ url: '/pages/login/login' })
    }
  })
}
</script>

<style scoped>
.mine-page {
  min-height: 100vh;
  background-color: #f5f6fa;
  padding-bottom: calc(40rpx + env(safe-area-inset-bottom));
}
.user-card {
  display: flex;
  align-items: center;
  padding: 48rpx 32rpx;
  background-color: #409eff;
}
.avatar {
  width: 110rpx;
  height: 110rpx;
  border-radius: 55rpx;
  background-color: rgba(255, 255, 255, 0.3);
  display: flex;
  align-items: center;
  justify-content: center;
}
.avatar-text {
  font-size: 48rpx;
  color: #ffffff;
  font-weight: 600;
}
.user-info {
  margin-left: 24rpx;
  display: flex;
  flex-direction: column;
}
.user-name {
  font-size: 34rpx;
  color: #ffffff;
  font-weight: 600;
}
.user-server {
  margin-top: 10rpx;
  font-size: 24rpx;
  color: rgba(255, 255, 255, 0.85);
  max-width: 540rpx;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.menu-group {
  margin: 24rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
  overflow: hidden;
}
.menu-item {
  display: flex;
  align-items: center;
  padding: 30rpx 28rpx;
  border-bottom: 1rpx solid #f0f2f5;
}
.menu-item:last-child {
  border-bottom: none;
}
.menu-label {
  font-size: 28rpx;
  color: #303133;
}
.menu-value {
  margin-left: auto;
  font-size: 26rpx;
  color: #909399;
  max-width: 420rpx;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.menu-arrow {
  margin-left: 12rpx;
  font-size: 32rpx;
  color: #c0c4cc;
}
.logout-btn {
  margin: 48rpx 24rpx 0;
  height: 88rpx;
  line-height: 88rpx;
  border-radius: 16rpx;
  background-color: #ffffff;
  color: #f56c6c;
  font-size: 30rpx;
}
/* 弹层 */
.popup-mask {
  position: fixed;
  inset: 0;
  background-color: rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: center;
  justify-content: center;
  z-index: 999;
}
.popup-body {
  width: 600rpx;
  background-color: #ffffff;
  border-radius: 24rpx;
  padding: 40rpx 32rpx 32rpx;
}
.popup-title {
  display: block;
  font-size: 32rpx;
  font-weight: 600;
  color: #303133;
  margin-bottom: 24rpx;
  text-align: center;
}
.popup-input {
  height: 84rpx;
  padding: 0 20rpx;
  background-color: #f5f6fa;
  border-radius: 12rpx;
  font-size: 28rpx;
}
.popup-tip {
  display: block;
  margin-top: 14rpx;
  font-size: 24rpx;
  color: #e6a23c;
}
.popup-actions {
  display: flex;
  margin-top: 32rpx;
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
.input-placeholder {
  color: #c0c4cc;
}
</style>
