<template>
  <view class="wv-page">
    <!-- 顶部悬浮栏：webview 子视图定位在本栏下方；H5 降级时此栏同样存在 -->
    <view class="wv-toolbar" :style="{ paddingTop: statusBarHeight + 'px' }">
      <view class="toolbar-row">
        <text class="toolbar-btn" @click="onBack">‹</text>
        <text class="toolbar-btn" @click="onReload">⟳</text>
        <text class="toolbar-title">{{ currentTitle || '内网页面' }}</text>
        <view class="tab-badge" :class="{ empty: tabCount === 0 }" @click="onToggleTabPopup">
          <text class="tab-badge-icon">▣</text>
          <text v-if="tabCount > 0" class="tab-badge-num">{{ tabCount }}</text>
        </view>
      </view>
    </view>

    <!-- H5/非 App 降级：单 web-view 直接渲染（无多 Tab 能力） -->
    <!-- #ifndef APP-PLUS -->
    <web-view v-if="fallbackSrc" :src="fallbackSrc" />
    <!-- #endif -->

    <!-- Tab 切换弹层：显示期间隐藏当前原生子 webview（否则被原生视图盖住） -->
    <view v-if="tabPopupVisible" class="tab-popup-mask" @click="onToggleTabPopup">
      <view class="tab-popup" @click.stop>
        <view class="popup-header">
          <text class="popup-title">打开的网页（{{ tabs.length }}）</text>
          <text class="popup-close" @click="onToggleTabPopup">✕</text>
        </view>
        <scroll-view scroll-y class="popup-list">
          <view
            v-for="tab in tabs"
            :key="tab.id"
            class="popup-item"
            :class="{ active: tab.active }"
            @click="onSelectTab(tab)"
          >
            <text class="popup-item-title">{{ tab.title }}</text>
            <text class="popup-item-url">{{ tab.url }}</text>
            <text class="popup-item-close" @click.stop="onCloseTab(tab)">✕</text>
          </view>
          <view v-if="tabs.length === 0" class="popup-empty">
            <text>暂无打开的网页</text>
          </view>
        </scroll-view>
      </view>
    </view>
  </view>
</template>

<script setup>
/**
 * Webview 容器页（内网工具箱核心页面，仅 App 端具备完整多 Tab 能力）。
 *
 * 打开参数经事件通道传入（票据值长，不走 URL 查询串）：
 * { url, title?, siteId?, inject? {type:'cookie'|'localStorage', items:[{key,value}]} }
 *
 * 流程：创建 Tab（plus.webview 原生实例池）→ 代登录注入（首个 loaded 事件 evalJS +
 * location.reload 生效）→ 悬浮栏 Tab 计数按钮弹出切换列表（显示期间隐藏子 webview）。
 * 返回键：优先 webview 后退；无历史则关闭当前 Tab；最后一个 Tab 关闭后回上级页面。
 * H5/小程序降级：单 <web-view> 直接渲染，无多 Tab 与注入能力。
 */
import { ref, computed, getCurrentInstance } from 'vue'
import { onLoad, onReady, onBackPress, onUnload } from '@dcloudio/uni-app'
import { ROUTE_HOME } from '../../constants'
import {
  getStatusBarHeight,
  getToolbarHeight,
  isAppPlus,
  createTab,
  listTabs,
  getActiveTab,
  switchTab,
  closeTab,
  hideActiveTab,
  showActiveTab,
  backActiveTab,
  reloadActiveTab,
  evalTabJs,
  buildInjectJs,
  closeAllTabs
} from '../../utils/intranet-tab-manager'

/** 已提示过加载失败的 Tab（每个 Tab 只弹一次，避免反复打扰） */
const watchdogWarned = new Set()

/** 当前标题（悬浮栏展示，随 webview loaded 事件刷新） */
const currentTitle = ref('')
/** Tab 弹层显隐 */
const tabPopupVisible = ref(false)
/** Tab 信息列表（弹层与角标共用，由 listTabs() 快照刷新） */
const tabs = ref([])
/** 状态栏高度（悬浮栏安全区 padding） */
const statusBarHeight = ref(0)
/** H5 降级模式的单 web-view 地址 */
const fallbackSrc = ref('')
/** 代登录注入契约（首个 loaded 时消费一次） */
let pendingInject = null
/** 注入是否已执行（reload 后再次 loaded 不重复注入） */
let injectDone = false
/** 待打开参数（onLoad 时经事件通道接收，onReady 页面原生视图就绪后再创建 Tab） */
let pendingOpen = null
/** 页面原生视图是否就绪（onReady 置位） */
let pageReady = false

/** 打开的 Tab 数量（角标） */
const tabCount = computed(() => tabs.value.length)

/**
 * 尝试打开 Tab：事件参数与页面就绪两个条件都满足才执行。
 * onReady 可能早于事件通道参数送达触发（竞态），任一先到都只置位等待另一个。
 */
function tryOpen() {
  if (!pageReady || !pendingOpen) return
  const payload = pendingOpen
  pendingOpen = null
  if (!payload.url) {
    uni.showToast({ title: '缺少打开地址', icon: 'none' })
    setTimeout(() => uni.navigateBack(), 800)
    return
  }
  currentTitle.value = payload.title || ''
  pendingInject = payload.inject || null
  openTab(payload.url, payload.siteId || '')
}

onLoad(() => {
  statusBarHeight.value = isAppPlus() ? getStatusBarHeight() : (uni.getSystemInfoSync().statusBarHeight || 0)
  // 接收打开参数（intranet-open.js 经事件通道 emit）；script setup 下须经页面实例取事件通道。
  // 此处只暂存参数：onLoad 阶段页面原生视图未就绪，createTab 的 append 会挂错宿主导致整页空白
  const pageInstance = getCurrentInstance().proxy
  const eventChannel = pageInstance.getOpenerEventChannel()
  eventChannel.on('intranetOpen', (payload = {}) => {
    pendingOpen = payload
    tryOpen()
  })
})

onReady(() => {
  // 页面原生视图就绪后置位；若参数已先到则此处触发实际打开（关键时序修正）
  pageReady = true
  tryOpen()
})

/**
 * 创建 Tab 并处理注入/H5 降级。
 * @param {string} url 目标地址
 * @param {string} siteId 关联站点ID
 */
function openTab(url, siteId) {
  if (!isAppPlus()) {
    fallbackSrc.value = url
    return
  }
  createTab(url, {
    siteId,
    // 标题变化同步悬浮栏与弹层
    onTitle: (id, title) => {
      currentTitle.value = title
      refreshTabs()
    },
    // 首个 loaded：执行代登录注入（脚本自带 location.reload 生效，且不重复注入）
    onFirstLoaded: (id) => {
      if (pendingInject && !injectDone) {
        injectDone = true
        evalTabJs(id, buildInjectJs(pendingInject))
      }
    },
    // 加载看门狗：超时未 loaded 提示可能原因（每个 Tab 只提示一次）
    onLoadWatchdog: (id) => {
      if (watchdogWarned.has(id)) return
      watchdogWarned.add(id)
      uni.showModal({
        title: '页面加载失败或超时',
        content:
          '可能原因：① 手机未连接内网/VPN（平台后端可达不代表手机可达）；② 站点为自签证书被 WebView 拒绝，Android 可在站点设置开启「忽略SSL证书错误」后重试（iOS 需为站点配置受信任证书）。',
        showCancel: false,
        confirmText: '知道了'
      })
    },
    // Tab 被外部关闭（closed 事件）时同步弹层与角标
    onClosed: () => {
      refreshTabs()
      const active = getActiveTab()
      if (!active) {
        exitContainer()
      }
    }
  })
  refreshTabs()
}

/** 刷新 Tab 快照（角标数量与弹层列表） */
function refreshTabs() {
  tabs.value = listTabs()
}

/**
 * 统一返回处理（系统返回键）：弹层开着先关弹层；否则 webview 有历史先后退；
 * 无历史关闭当前 Tab，最后一个 Tab 关闭后回上级页面。
 * backActiveTab 内部带超时兜底：页面加载失败回调不触发时也能落到关闭/返回路径。
 * @returns {boolean} true = 已接管返回（阻止系统默认行为）
 */
function handleBack() {
  if (tabPopupVisible.value) {
    tabPopupVisible.value = false
    showActiveTab()
    return true
  }
  if (!isAppPlus()) return false
  backActiveTab().then((wentBack) => {
    if (!wentBack) {
      const active = getActiveTab()
      if (active) {
        closeTab(active.id)
        refreshTabs()
      } else {
        exitContainer()
      }
    }
  })
  return true
}

/** 系统返回键：走统一返回处理 */
onBackPress(() => handleBack())

/** 页面卸载：容器页退出时清空 Tab 池并清扫孤儿 webview（重新进入工具箱为全新会话） */
onUnload(() => {
  if (isAppPlus()) {
    closeAllTabs()
    sweepStrayWebviews()
  }
})

/**
 * 无条件退出容器页（所有退出路径的最终兜底）：
 * 1. 关闭 Tab 池中全部子 webview（按直接引用，不依赖宿主关系）；
 * 2. 扫描 plus 全部 webview 实例，凡 intranet_tab_ 前缀的一律关闭——
 *    历史挂载竞态等原因产生的孤儿 webview 也会被清扫，杜绝"退出后原生子视图仍全屏盖住 App"；
 * 3. navigateBack 失败时 reLaunch 回宿主页，保证任何场景下都能退出。
 */
function exitContainer() {
  if (isAppPlus()) {
    closeAllTabs()
    sweepStrayWebviews()
  }
  uni.navigateBack({
    fail: () => uni.reLaunch({ url: ROUTE_HOME })
  })
}

/**
 * 扫描并关闭全部本模块创建的孤儿 webview（id 以 intranet_tab_ 前缀标识）。
 * 防御场景：Tab 池引用丢失（创建中途异常/页面重建）导致 closeAllTabs 关不到的残留实例。
 */
function sweepStrayWebviews() {
  try {
    plus.webview.all().forEach((wv) => {
      const id = (wv && wv.id) || ''
      if (id.startsWith('intranet_tab_')) {
        try {
          wv.close('none')
        } catch (e) {
          // 已关闭的实例 close 会抛错，忽略
        }
      }
    })
  } catch (e) {
    // plus.webview.all 异常时放弃清扫（极端场景），不影响退出主流程
  }
}

/**
 * 返回按钮（可靠出口）：无条件退出容器页。
 * 与系统返回键（优先 webview 后退）职责分离：任何加载失败场景下都能退出。
 */
function onBack() {
  exitContainer()
}

/** 刷新按钮 */
function onReload() {
  if (isAppPlus()) reloadActiveTab()
}

/** 切换 Tab 弹层显隐（打开时隐藏子 webview 让弹层可交互，关闭时恢复） */
function onToggleTabPopup() {
  tabPopupVisible.value = !tabPopupVisible.value
  if (tabPopupVisible.value) {
    refreshTabs()
    hideActiveTab()
  } else {
    showActiveTab()
  }
}

/** 弹层选择 Tab：切换激活并关闭弹层 */
function onSelectTab(tab) {
  switchTab(tab.id)
  tabPopupVisible.value = false
  showActiveTab()
}

/** 弹层关闭单个 Tab（关闭激活 Tab 时 tab-manager 会自动切到最新 Tab） */
function onCloseTab(tab) {
  closeTab(tab.id)
  refreshTabs()
  const active = getActiveTab()
  if (!active) {
    tabPopupVisible.value = false
    exitContainer()
  }
}
</script>

<style scoped>
.wv-page {
  width: 100%;
  height: 100vh;
  background-color: #f5f6f8;
}

.wv-toolbar {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  z-index: 999;
  background-color: #ffffff;
  border-bottom: 1rpx solid #e4e7ed;
}

.toolbar-row {
  height: 88rpx;
  display: flex;
  align-items: center;
  padding: 0 16rpx;
}

.toolbar-btn {
  width: 64rpx;
  height: 64rpx;
  line-height: 64rpx;
  text-align: center;
  font-size: 40rpx;
  color: #303133;
}

.toolbar-title {
  flex: 1;
  margin: 0 8rpx;
  font-size: 28rpx;
  color: #303133;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.tab-badge {
  display: flex;
  align-items: center;
  height: 56rpx;
  padding: 0 16rpx;
  border-radius: 28rpx;
  background-color: #409eff;
}

.tab-badge.empty {
  background-color: #c0c4cc;
}

.tab-badge-icon {
  font-size: 26rpx;
  color: #ffffff;
}

.tab-badge-num {
  margin-left: 6rpx;
  font-size: 24rpx;
  color: #ffffff;
}

.tab-popup-mask {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 1000;
  background-color: rgba(0, 0, 0, 0.4);
  display: flex;
  align-items: flex-start;
  justify-content: center;
}

.tab-popup {
  width: 92%;
  max-height: 70vh;
  margin-top: 200rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
  overflow: hidden;
}

.popup-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 24rpx 28rpx;
  border-bottom: 1rpx solid #ebeef5;
}

.popup-title {
  font-size: 30rpx;
  font-weight: bold;
  color: #303133;
}

.popup-close {
  font-size: 30rpx;
  color: #909399;
  padding: 8rpx;
}

.popup-list {
  max-height: 55vh;
}

.popup-item {
  position: relative;
  padding: 20rpx 28rpx;
  border-bottom: 1rpx solid #f2f3f5;
}

.popup-item.active {
  background-color: #ecf5ff;
}

.popup-item-title {
  display: block;
  font-size: 28rpx;
  color: #303133;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.popup-item-url {
  display: block;
  margin-top: 6rpx;
  font-size: 22rpx;
  color: #909399;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.popup-item-close {
  position: absolute;
  right: 24rpx;
  top: 28rpx;
  padding: 8rpx;
  font-size: 26rpx;
  color: #909399;
}

.popup-empty {
  padding: 60rpx 0;
  text-align: center;
  font-size: 26rpx;
  color: #909399;
}
</style>
