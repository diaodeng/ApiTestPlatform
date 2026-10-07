<template>
  <view class="mine-page">
    <!-- 用户信息卡片 -->
    <view class="user-card">
      <view class="avatar">
        <text class="avatar-text">{{ avatarChar }}</text>
      </view>
      <view class="user-info">
        <text class="user-name">{{ userName || '未登录' }}</text>
        <text class="user-server" selectable>服务器：{{ serverUrl || '未设置' }}</text>
      </view>
    </view>

    <!-- 账号信息组 -->
    <view class="menu-group">
      <view class="menu-item">
        <text class="menu-label">用户名</text>
        <text class="menu-value">{{ userName || '-' }}</text>
      </view>
      <view class="menu-item">
        <text class="menu-label">用户昵称</text>
        <text class="menu-value">{{ userNickName || '-' }}</text>
      </view>
      <view class="menu-item">
        <text class="menu-label">所属部门</text>
        <text class="menu-value">{{ deptName || '-' }}</text>
      </view>
      <view class="menu-item">
        <text class="menu-label">当前服务</text>
        <text class="menu-value" selectable>{{ serverUrl || '未设置' }}</text>
      </view>
    </view>

    <!-- 操作组：切换账号 / 关于 -->
    <view class="menu-group">
      <view class="menu-item" @click="handleSwitchAccount">
        <text class="menu-label">切换账号</text>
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
  </view>
</template>

<script setup>
/**
 * 个人中心页（顶部头像入口）。
 * 功能：
 * - 展示账号相关信息：用户名、昵称、所属部门、当前服务；
 * - 切换账号：跳登录页登录其他账号（navigateTo 保留页面栈，可取消返回），
 *   登录成功后会更新对应服务的凭证快照；
 * - 退出登录：调后端 /logout 记录日志 + 清本地凭证，回登录页；
 * - 关于弹窗。
 * 服务的添加/切换/删除/编辑已迁移至「设置」页（工单列表左上角菜单进入）。
 */
import { ref, computed } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { logout as logoutApi } from '../../api/auth'
import {
  getUserInfo as readStoredUser,
  getServerUrl,
  isLoggedIn,
  clearAuth
} from '../../utils/storage'

const userName = ref('')
const userNickName = ref('')
const deptName = ref('')
const serverUrl = ref('')
const isLoggedInNow = ref(false)

/** 头像取用户名首字符 */
const avatarChar = computed(() => (userName.value ? userName.value.charAt(0).toUpperCase() : '?'))

/** 页面每次显示时刷新账号与服务信息 */
onShow(() => {
  const info = readStoredUser()
  userName.value = info ? info.userName || info.username || '' : ''
  userNickName.value = info ? info.nickName || info.nickname || '' : ''
  deptName.value = info && info.dept ? info.dept.deptName || '' : ''
  serverUrl.value = getServerUrl()
  isLoggedInNow.value = isLoggedIn()
})

/** 关于弹窗 */
function showAbout() {
  uni.showModal({
    title: 'QTRMobile 移动端',
    content: '工单查看与处理 v1.0.0\n后续支持：用例执行、报告查看',
    showCancel: false
  })
}

/**
 * 切换账号：跳转登录页登录其他账号（navigateTo 保留页面栈）。
 * 不提前清凭证：取消登录返回时个人中心保持原登录态不变；
 * 登录成功后新账号凭证会覆盖当前服务条目的快照，完成切换。
 */
function handleSwitchAccount() {
  uni.showModal({
    title: '切换账号',
    content: '将前往登录页登录其他账号，取消登录可返回本页且当前登录状态不变，确定继续吗？',
    success: (res) => {
      if (!res.confirm) return
      uni.navigateTo({ url: '/pages/login/login' })
    }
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
</style>
