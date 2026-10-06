<template>
  <view class="settings-page">
    <!-- 服务列表 -->
    <view class="section-title">服务列表</view>
    <view v-if="serverList.length === 0" class="empty-box">
      <text class="empty-text">暂无服务，点击下方「添加服务」</text>
    </view>
    <view
      v-for="item in serverList"
      :key="item.url"
      class="server-card"
      :class="{ current: item.url === currentUrl }"
      @click="handleSwitch(item)"
    >
      <view class="server-main">
        <view class="server-name-row">
          <text class="server-name">{{ item.name }}</text>
          <text v-if="item.url === currentUrl" class="current-tag">当前</text>
        </view>
        <text class="server-url" selectable>{{ item.url }}</text>
        <text class="server-user" selectable>账号：{{ entryUser(item) }}</text>
      </view>
      <text
        v-if="item.url !== currentUrl"
        class="server-delete"
        @click.stop="handleDelete(item)"
      >删除</text>
    </view>

    <!-- 添加服务按钮 -->
    <button class="add-btn" @click="openAdd">＋ 添加服务</button>

    <view class="section-tip">
      <text class="tip-text">提示：每个服务独立保存登录凭证；切换服务时若已保存的登录状态未过期则无需重新登录，未登录或已过期的服务会引导登录，可随时取消返回。</text>
    </view>

    <!-- 添加/编辑服务弹层 -->
    <view v-if="addVisible" class="popup-mask" @click="addVisible = false">
      <view class="popup-body" @click.stop>
        <text class="popup-title">添加服务</text>
        <view class="form-item">
          <text class="form-label">服务名称（可选，便于识别）</text>
          <input
            v-model="formName"
            class="form-input"
            placeholder="如 生产环境"
            placeholder-class="input-placeholder"
          />
        </view>
        <view class="form-item">
          <text class="form-label">服务器地址</text>
          <input
            v-model="formUrl"
            class="form-input"
            placeholder="如 http://192.168.1.10:8000"
            placeholder-class="input-placeholder"
          />
        </view>
        <text class="popup-tip">新服务添加后需登录一次；此后切换无需重复登录（登录态未过期时）。登录页可返回或取消，取消不影响原服务。</text>
        <view class="popup-actions">
          <button class="popup-btn" @click="addVisible = false">取消</button>
          <button class="popup-btn primary" @click="confirmAdd">保存</button>
        </view>
      </view>
    </view>
  </view>
</template>

<script setup>
/**
 * 设置页：服务管理。
 * 功能：
 * - 服务列表展示（名称/地址/已存账号），当前服务高亮「当前」标记；
 * - 添加服务（名称可选、地址必填）：新地址直接切换过去并跳登录页完成登录，
 *   登录成功后该服务的凭证（token + 用户信息）会随服务一起保存；
 *   跳登录页走 navigateTo（保留页面栈），登录页可返回/取消，取消后恢复原服务；
 * - 切换服务：点击任意服务卡片即切换为当前服务；
 *   切换后自动探测已存凭证是否有效（GET /getInfo，silent401 + 目标基址）：
 *   有效 → 直接回工单列表（免登录）；失效（401）→ 弹窗可选「去登录」或「取消」，
 *   取消则恢复进入前的服务；地址不可达 → 提示网络失败，停留在设置页；
 *   尚未登录过的服务 → 询问是否去登录，可取消（取消则恢复原服务）；
 * - 删除服务：非当前服务可删，删当前服务时自动切到剩余第一项；
 *   同步维护「当前服务地址」与各服务凭证快照，保证工单链路请求基址正确。
 * 数据接口：GET /getInfo（token 有效性探测，失败不清当前会话）。
 */
import { ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { getUserInfo as getUserInfoApi } from '../../api/auth'
import {
  getServerList,
  saveServerEntry,
  removeServerEntry,
  switchServer,
  getServerUrl
} from '../../utils/storage'
import { ROUTE_LOGIN } from '../../constants'

/** 服务列表（含每项已保存的账号信息） */
const serverList = ref([])
/** 当前激活服务地址 */
const currentUrl = ref('')

// 添加服务弹层状态
const addVisible = ref(false)
const formName = ref('')
const formUrl = ref('')

/** 页面每次显示时刷新列表与当前地址（登录成功返回后快照已更新） */
onShow(() => {
  serverList.value = getServerList()
  currentUrl.value = getServerUrl()
})

/**
 * 服务条目的账号展示文案：取已快照的用户名，未登录过显示「未登录」。
 * @param {object} entry 服务条目
 * @returns {string} 账号名
 */
function entryUser(entry) {
  const info = entry && entry.userInfo
  return (info && (info.userName || info.username)) || '未登录'
}

/** 打开添加服务弹层并清空表单 */
function openAdd() {
  formName.value = ''
  formUrl.value = ''
  addVisible.value = true
}

/**
 * 保存新服务：
 * - 地址合法性校验（http/https 开头）；
 * - 新地址：保存条目 → 切换为当前服务 → navigateTo 跳登录页完成首次登录
 *   （保留页面栈，登录页可返回/取消，取消后登录页负责恢复原服务）；
 * - 已存在地址：提示可直接在列表中点击切换。
 */
function confirmAdd() {
  const url = formUrl.value.trim()
  if (!url) {
    uni.showToast({ title: '请输入服务器地址', icon: 'none' })
    return
  }
  if (!/^https?:\/\//.test(url)) {
    uni.showToast({ title: '地址需以 http:// 或 https:// 开头', icon: 'none' })
    return
  }
  const normalized = url.replace(/\/+$/, '')
  const exists = serverList.value.some((item) => item.url === normalized)
  saveServerEntry({ name: formName.value.trim(), url: normalized })
  addVisible.value = false
  if (exists) {
    // 地址已在列表：不重复走首次登录，直接激活（token 有效即可用）
    switchServer(normalized)
    uni.showToast({ title: '该地址已存在，已切换为当前服务', icon: 'none' })
    refreshList()
    return
  }
  // 新服务：切换过去并跳登录页完成首次登录（navigateTo 保留页面栈，可返回）
  switchServer(normalized)
  uni.showToast({ title: '已添加，请登录该服务', icon: 'none' })
  refreshList()
  setTimeout(() => {
    uni.navigateTo({ url: ROUTE_LOGIN })
  }, 400)
}

/**
 * 恢复到指定的服务（取消切换/取消登录时回滚激活关系）。
 * @param {string} url 要恢复为当前服务的地址；空值表示恢复为切换前记录的服务
 */
function restoreServer(url) {
  const target = url || previousUrl.value
  if (target && switchServer(target)) {
    currentUrl.value = getServerUrl()
  }
}

/** 上一次激活的服务地址（切换探测前记录，取消时恢复用） */
const previousUrl = ref('')

/**
 * 切换当前服务：
 * 1. 记录切换前的服务地址（取消时回滚用）；
 * 2. 写入激活关系（地址 + 该服务的凭证快照）；
 * 3. 探测凭证有效性（GET /getInfo，silent401：失败只上报错误，不清当前会话）：
 *    - 成功：免登录直接回工单列表；
 *    - 401：该服务保存的登录态已过期，弹窗让用户选择「去登录」或「取消」，
 *      取消则恢复切换前的服务；
 *    - 无凭证（未登录过）：询问是否去登录，可取消（恢复原服务）；
 *    - 其他错误（网络不通等）：切回原服务并提示，留在设置页可重试。
 * @param {object} item 目标服务条目
 */
async function handleSwitch(item) {
  if (item.url === currentUrl.value) return
  previousUrl.value = currentUrl.value
  const switched = switchServer(item.url)
  if (!switched) {
    uni.showToast({ title: '切换失败，请重试', icon: 'none' })
    return
  }
  currentUrl.value = item.url
  const hasToken = !!item.token
  if (!hasToken) {
    // 该服务尚未登录过：询问是否去登录（navigateTo，可返回）
    uni.showModal({
      title: '提示',
      content: `「${item.name}」尚未登录，是否现在去登录？`,
      confirmText: '去登录',
      success: (res) => {
        if (res.confirm) {
          uni.navigateTo({ url: ROUTE_LOGIN })
        } else {
          restoreServer()
        }
      }
    })
    return
  }
  uni.showLoading({ title: '正在切换…' })
  try {
    // silent401 + 显式目标基址：探测目标服务凭证，401 不触发全局清会话跳登录
    await getUserInfoApi({ silent401: true, baseUrl: item.url })
    // token 未过期：免登录直接进入工单列表
    uni.hideLoading()
    uni.showToast({ title: `已切换到 ${item.name}`, icon: 'none' })
    setTimeout(() => {
      uni.reLaunch({ url: '/pages/ticket/list' })
    }, 600)
  } catch (e) {
    uni.hideLoading()
    if (e && e.isAuthError) {
      // 该服务保存的登录态已过期：用户可选去登录或取消（取消恢复原服务）
      uni.showModal({
        title: '提示',
        content: `「${item.name}」的登录状态已过期，是否重新登录？`,
        confirmText: '去登录',
        success: (res) => {
          if (res.confirm) {
            uni.navigateTo({ url: ROUTE_LOGIN })
          } else {
            restoreServer()
          }
        }
      })
    } else {
      // 地址不可达等原因：恢复原服务，留在设置页可重试
      restoreServer()
      uni.showToast({ title: e.message || '连接失败，请检查服务地址', icon: 'none' })
    }
  }
}

/**
 * 删除服务（非当前服务显示删除入口；当前服务的删除走删除后的自动切换逻辑）。
 * 删除的是当前服务时，storage 层会自动把激活关系切到剩余第一项。
 * @param {object} item 目标服务条目
 */
function handleDelete(item) {
  uni.showModal({
    title: '删除服务',
    content: `确定删除「${item.name}」吗？将同时清除其保存的登录状态。`,
    success: (res) => {
      if (!res.confirm) return
      removeServerEntry(item.url)
      serverList.value = getServerList()
      currentUrl.value = getServerUrl()
      uni.showToast({ title: '已删除', icon: 'success' })
    }
  })
}

/** 重新读取本地服务列表（添加/删除后刷新视图） */
function refreshList() {
  serverList.value = getServerList()
  currentUrl.value = getServerUrl()
}
</script>

<style scoped>
.settings-page {
  min-height: 100vh;
  background-color: #f5f6fa;
  padding: 24rpx 24rpx calc(60rpx + env(safe-area-inset-bottom));
  box-sizing: border-box;
}
.section-title {
  font-size: 26rpx;
  color: #909399;
  margin-bottom: 16rpx;
}
.empty-box {
  background-color: #ffffff;
  border-radius: 16rpx;
  padding: 80rpx 0;
  display: flex;
  justify-content: center;
}
.empty-text {
  font-size: 28rpx;
  color: #909399;
}
/* 服务卡片 */
.server-card {
  display: flex;
  align-items: center;
  background-color: #ffffff;
  border-radius: 16rpx;
  padding: 28rpx;
  margin-bottom: 20rpx;
  border: 2rpx solid transparent;
}
.server-card.current {
  border-color: #409eff;
}
.server-main {
  flex: 1;
  display: flex;
  flex-direction: column;
  min-width: 0;
}
.server-name-row {
  display: flex;
  align-items: center;
}
.server-name {
  font-size: 30rpx;
  font-weight: 600;
  color: #303133;
}
.current-tag {
  margin-left: 12rpx;
  padding: 2rpx 14rpx;
  border-radius: 8rpx;
  background-color: #ecf5ff;
  color: #409eff;
  font-size: 22rpx;
}
.server-url {
  margin-top: 8rpx;
  font-size: 24rpx;
  color: #909399;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.server-user {
  margin-top: 6rpx;
  font-size: 24rpx;
  color: #67c23a;
}
.server-delete {
  margin-left: 20rpx;
  font-size: 26rpx;
  color: #f56c6c;
  padding: 10rpx 0 10rpx 20rpx;
}
/* 添加按钮 */
.add-btn {
  margin-top: 16rpx;
  height: 88rpx;
  line-height: 88rpx;
  border-radius: 16rpx;
  background-color: #ffffff;
  color: #409eff;
  font-size: 30rpx;
}
.section-tip {
  margin-top: 24rpx;
  padding: 0 8rpx;
}
.tip-text {
  font-size: 24rpx;
  color: #c0c4cc;
  line-height: 1.6;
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
  width: 620rpx;
  background-color: #ffffff;
  border-radius: 24rpx;
  padding: 40rpx 32rpx 32rpx;
}
.popup-title {
  display: block;
  font-size: 32rpx;
  font-weight: 600;
  color: #303133;
  margin-bottom: 28rpx;
  text-align: center;
}
.form-item {
  margin-bottom: 24rpx;
}
.form-label {
  display: block;
  font-size: 26rpx;
  color: #606266;
  margin-bottom: 12rpx;
}
.form-input {
  height: 84rpx;
  padding: 0 20rpx;
  background-color: #f5f6fa;
  border-radius: 12rpx;
  font-size: 28rpx;
}
.input-placeholder {
  color: #c0c4cc;
}
.popup-tip {
  display: block;
  margin-top: 4rpx;
  font-size: 24rpx;
  color: #e6a23c;
  line-height: 1.5;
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
</style>
