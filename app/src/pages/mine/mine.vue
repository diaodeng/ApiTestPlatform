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

    <!-- 默认页面设置组：登录后进入宿主页时默认打开的面板 -->
    <view class="menu-group">
      <view class="menu-item" @click="openDefaultPagePicker">
        <text class="menu-label">默认页面</text>
        <view class="default-page-right">
          <text class="menu-value">{{ defaultPageLabel }}</text>
          <text class="menu-arrow">›</text>
        </view>
      </view>
      <view class="menu-item-tip">
        <text class="tip-text">设置登录后默认打开的页面；在顶部菜单切换页面时头部与右侧入口保持不变。</text>
      </view>
    </view>

    <!-- 默认页面选择弹层（下拉单选，保存到云端按账号生效） -->
    <view v-if="defaultPickerVisible" class="popup-mask" @click="defaultPickerVisible = false">
      <view class="picker-body" @click.stop>
        <view class="picker-head">
          <text class="picker-title">默认页面</text>
          <text class="picker-clear" @click="resetDefaultPage">恢复默认</text>
        </view>
        <view
          v-for="option in defaultPageOptions"
          :key="option.key"
          class="picker-option-line"
          :class="{ selected: option.key === defaultPageKey }"
          @click="pickDefaultPage(option.key)"
        >
          <text>{{ option.label }}</text>
          <text v-if="option.key === defaultPageKey" class="picker-check">✓</text>
        </view>
        <view class="popup-actions">
          <button class="popup-btn" @click="defaultPickerVisible = false">取消</button>
        </view>
      </view>
    </view>

    <!-- 操作组：大数据查询 / 运行日志 / 切换账号 / 关于 -->
    <view class="menu-group">
      <view v-if="canQueryUnidata" class="menu-item" @click="openUnidataQuery">
        <text class="menu-label">大数据查询</text>
        <text class="menu-value">只读 SQL · 变量模板</text>
        <text class="menu-arrow">›</text>
      </view>
      <view class="menu-item" @click="openAppLog">
        <text class="menu-label">运行日志</text>
        <text class="menu-value">本机接口与异常记录</text>
        <text class="menu-arrow">›</text>
      </view>
      <view class="menu-item">
        <text class="menu-label">允许服务端查看运行日志</text>
        <switch
          class="log-perm-switch"
          :checked="logUploadEnabled"
          color="#3b82f6"
          @change="handleLogPermChange"
        />
      </view>
      <view class="menu-item-tip">
        <text class="tip-text">开启后可在运行日志页把本机日志上传到服务端，供管理员远程排查问题；日志不含请求体与 token。</text>
      </view>
      <view class="menu-item" @click="handleSwitchAccount">
        <text class="menu-label">切换账号</text>
        <text class="menu-arrow">›</text>
      </view>
      <view class="menu-item" @click="showAbout">
        <text class="menu-label">关于</text>
        <text class="menu-value">v1.1.0</text>
        <text class="menu-arrow">›</text>
      </view>
    </view>

    <!-- 退出登录 -->
    <button v-if="isLoggedInNow" class="logout-btn" @click="handleLogout">退出登录</button>
  </view>
</template>

<script setup>
/**
 * 个人中心页（宿主页顶部头像入口）。
 * 功能：
 * - 展示账号相关信息：用户名、昵称、所属部门、当前服务；
 * - 默认页面设置：下拉单选「登录后默认打开的面板」，保存到云端 sys_user_config
 *   （app/default_page，按账号生效）并同步本地缓存；「恢复默认」清空云端配置回工单管理；
 * - 切换账号：跳登录页登录其他账号（navigateTo 保留页面栈，可取消返回），
 *   登录成功后会更新对应服务的凭证快照；
 * - 退出登录：调后端 /logout 记录日志 + 清本地凭证，回登录页；
 * - 关于弹窗。
 * 服务的添加/切换/删除/编辑在「设置」面板（宿主页顶部菜单进入）。
 */
import { ref, computed } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { logout as logoutApi } from '../../api/auth'
import { getCurrentUserConfig, saveCurrentUserConfig } from '../../api/userConfig'
import {
  getUserInfo as readStoredUser,
  getServerUrl,
  isLoggedIn,
  clearAuth,
  markServerLoggedOut
} from '../../utils/storage'
import {
  getDefaultPageOptions,
  loadRemoteDefaultPage,
  saveDefaultPage,
  setLocalDefaultPage
} from '../../utils/default-page'
import { hasPermi } from '../../utils/permission'
import { getHomePanel, ROUTE_HOME_PANEL_SETTINGS } from '../../constants'

const userName = ref('')
const userNickName = ref('')
const deptName = ref('')
const serverUrl = ref('')
const isLoggedInNow = ref(false)

/** 头像取用户名首字符 */
const avatarChar = computed(() => (userName.value ? userName.value.charAt(0).toUpperCase() : '?'))

// ===== 默认页面设置状态 =====
/** 默认页面选择弹层可见性 */
const defaultPickerVisible = ref(false)
/** 当前生效的默认面板 key（空串 = 未设置，落在工单管理） */
const defaultPageKey = ref('')
/** 下拉选项清单（HOME_PANELS 全量，含权限外面板——设置项仅为记忆值，越权面板宿主侧会回退） */
const defaultPageOptions = getDefaultPageOptions()

/** 默认页面回显文案：未设置显示「工单管理（默认）」 */
const defaultPageLabel = computed(() => {
  if (!defaultPageKey.value) return '工单管理（默认）'
  const panel = getHomePanel(defaultPageKey.value)
  return panel ? panel.label : '工单管理（默认）'
})

/** 页面每次显示时刷新账号与服务信息，并同步云端默认页面设置 */
onShow(() => {
  const info = readStoredUser()
  userName.value = info ? info.userName || info.username || '' : ''
  userNickName.value = info ? info.nickName || info.nickname || '' : ''
  deptName.value = info && info.dept ? info.dept.deptName || '' : ''
  serverUrl.value = getServerUrl()
  isLoggedInNow.value = isLoggedIn()
  // 云端读取默认页面设置（失败静默用本地缓存）
  loadRemoteDefaultPage().then((key) => {
    defaultPageKey.value = key
  })
  // 云端读取日志上传授权开关（app/log_upload_enabled，仅登录态，失败保持默认关）
  if (isLoggedInNow.value) {
    getCurrentUserConfig(CONFIG_TYPE_LOG_PERM, CONFIG_KEY_LOG_PERM)
      .then((res) => {
        const value = res && res.data ? res.data.configValue : null
        logUploadEnabled.value = !!(value && value.enabled)
      })
      .catch(() => {})
  } else {
    logUploadEnabled.value = false
  }
})

// ===== 日志上传授权开关状态 =====
/** 配置类型/键：与 Web 端共用 sys_user_config 存储约定 */
const CONFIG_TYPE_LOG_PERM = 'app'
const CONFIG_KEY_LOG_PERM = 'log_upload_enabled'
/** 是否允许上传运行日志到服务端（云端按账号存储，默认关） */
const logUploadEnabled = ref(false)

/**
 * 切换日志上传授权开关：立即保存云端，按账号生效。
 * @param {object} e switch change 事件对象
 */
async function handleLogPermChange(e) {
  const enabled = !!(e.detail && e.detail.value)
  const previous = logUploadEnabled.value
  logUploadEnabled.value = enabled
  try {
    await saveCurrentUserConfig({
      configType: CONFIG_TYPE_LOG_PERM,
      configKey: CONFIG_KEY_LOG_PERM,
      configValue: { enabled },
      remark: 'App运行日志上传授权开关'
    })
    uni.showToast({ title: enabled ? '已开启' : '已关闭', icon: 'none' })
  } catch (err) {
    // 保存失败回滚 UI，避免开关显示与云端实际不一致
    logUploadEnabled.value = previous
    uni.showToast({ title: err.message || '保存失败', icon: 'none' })
  }
}

/** 打开默认页面选择弹层 */
function openDefaultPagePicker() {
  defaultPickerVisible.value = true
}

/**
 * 选择默认页面：立即保存云端并同步本地缓存，成功后关闭弹层。
 * @param {string} key 面板 key
 */
async function pickDefaultPage(key) {
  if (key === defaultPageKey.value) {
    defaultPickerVisible.value = false
    return
  }
  try {
    uni.showLoading({ title: '保存中…' })
    await saveDefaultPage(key)
    uni.hideLoading()
    defaultPageKey.value = key
    defaultPickerVisible.value = false
    uni.showToast({ title: '已保存，下次登录生效', icon: 'none' })
  } catch (e) {
    uni.hideLoading()
    uni.showToast({ title: e.message || '保存失败', icon: 'none' })
  }
}

/** 恢复默认（清空云端配置与本地缓存，回工单管理） */
function resetDefaultPage() {
  uni.showModal({
    title: '恢复默认',
    content: '将清除默认页面设置，登录后默认打开「工单管理」，确定吗？',
    success: async (res) => {
      if (!res.confirm) return
      try {
        uni.showLoading({ title: '保存中…' })
        // 云端保存空串语义：与保存默认一致走覆盖写，值存空对象由读取侧判空回退
        await saveDefaultPage('ticket')
        setLocalDefaultPage('')
        uni.hideLoading()
        defaultPageKey.value = ''
        defaultPickerVisible.value = false
        uni.showToast({ title: '已恢复默认', icon: 'none' })
      } catch (e) {
        uni.hideLoading()
        uni.showToast({ title: e.message || '保存失败', icon: 'none' })
      }
    }
  })
}

/** 打开运行日志页（查看本机记录的接口调用与异常日志） */
function openAppLog() {
  uni.navigateTo({ url: '/pages/app-log/app-log' })
}

/** 是否展示大数据查询入口：与 web 端菜单同权限码，前端仅控显隐、后端接口鉴权兜底 */
const canQueryUnidata = hasPermi('unidata:query:list')

/** 打开大数据查询页（只读 SQL 查询，模板变量填值执行） */
function openUnidataQuery() {
  uni.navigateTo({ url: '/pages/unidata/query' })
}

/** 关于弹窗 */
function showAbout() {
  uni.showModal({
    title: 'QTRMobile 移动端',
    content: '工单查看与处理 v1.1.0\n支持：工单管理、定时任务、同步操作、用例执行',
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

/** 退出登录：先调后端（失败忽略），本地清凭证后落宿主页设置面板（可切换其他服务或重新登录） */
function handleLogout() {
  uni.showModal({
    title: '提示',
    content: '确定退出登录吗？',
    success: async (res) => {
      if (!res.confirm) return
      await logoutApi()
      clearAuth()
      // 服务端会话已吊销：同步清该服务的凭证快照，设置面板即时显示「未登录」
      markServerLoggedOut()
      isLoggedInNow.value = false
      uni.reLaunch({ url: ROUTE_HOME_PANEL_SETTINGS })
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
/* 默认页面设置项：右侧回显值 + 箭头横向排布 */
.default-page-right {
  margin-left: auto;
  display: flex;
  align-items: center;
}
/* 设置项下方补充说明行 */
.menu-item-tip {
  padding: 0 28rpx 20rpx;
  background-color: #ffffff;
}
.tip-text {
  font-size: 22rpx;
  color: #c0c4cc;
  line-height: 1.6;
}
/* 默认页面选择弹层 */
.popup-mask {
  position: fixed;
  inset: 0;
  background-color: rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: flex-end;
  z-index: 999;
}
.picker-body {
  width: 100%;
  max-height: 70vh;
  overflow-y: auto;
  background-color: #ffffff;
  border-radius: 24rpx 24rpx 0 0;
  padding: 32rpx 32rpx calc(32rpx + env(safe-area-inset-bottom));
  box-sizing: border-box;
}
.picker-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 24rpx;
}
.picker-title {
  font-size: 32rpx;
  font-weight: 600;
  color: #303133;
}
.picker-clear {
  font-size: 26rpx;
  color: #909399;
}
.picker-option-line {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 26rpx 20rpx;
  border-bottom: 1rpx solid #f0f2f5;
  font-size: 28rpx;
  color: #303133;
}
.picker-option-line:last-of-type {
  border-bottom: none;
}
.picker-option-line.selected {
  color: #409eff;
  font-weight: 500;
}
.picker-check {
  font-size: 28rpx;
  color: #409eff;
}
.popup-actions {
  display: flex;
  margin-top: 20rpx;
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
</style>
