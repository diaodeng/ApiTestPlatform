<template>
  <view class="wv-page">
    <!-- 官方 web-view 组件：App 端为 uni 托管的原生全屏 webview，
         标题栏（标题/返回/UA切换按钮）由原生 titleNView 渲染，永远位于网页之上 -->
    <web-view v-if="webUrl" :src="webUrl" />
  </view>
</template>

<script setup>
/**
 * Webview 容器页（内网工具箱核心页面）。
 *
 * 架构（v2，放弃手工管理 plus 子 webview）：
 * - 使用 uni 官方 <web-view> 组件 + 原生标题栏：标题、返回、UA 切换按钮全部由
 *   uni/原生 titleNView 托管，天然位于网页之上，返回=弹出页面栈，无孤儿 webview；
 * - 多网站 = 页面栈叠加：每次打开压入一个本页实例，返回键弹回上一个网站（状态保留），
 *   全部关闭后回到工具箱面板；
 * - 代登录注入：打开参数经事件通道传入 { url, title?, siteId?, inject? }，
 *   页面就绪后取本页 web-view 的原生子视图，首个 loaded 事件 evalJS 注入票据
 *   （location.replace 重载生效，不产生额外历史条目）；
 * - 加载看门狗：15 秒未 loaded 弹提示（手机不在内网/自签证书被拒等可能原因）；
 * - UA 切换：titleNView 的 💻 按钮切换桌面/手机模式（全局 UA，退出本页恢复）。
 */
import { ref } from 'vue'
import { onLoad, onReady, onUnload, onNavigationBarButtonTap } from '@dcloudio/uni-app'
import { getCurrentInstance } from 'vue'
import { ROUTE_HOME } from '../../constants'

// 桌面模式 UA：让 PVE 等按 UA 区分手机/桌面版前端的站点加载桌面版界面
const DESKTOP_UA =
  'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/130.0.0.0 Safari/537.36'

// 加载看门狗超时（毫秒）
const LOAD_WATCHDOG_MS = 15000

/** web-view 加载地址（onLoad 时从事件通道参数设置） */
const webUrl = ref('')
/** 当前站点地址与标题（UA 切换销毁重建 web-view 时复用） */
let currentUrl = ''
let currentTitleText = ''
/** 桌面模式 UA 是否生效中（按钮切换状态，卸载时恢复系统默认 UA） */
const desktopMode = ref(false)
/** 进入本页前捕获的系统默认 UA（退出时恢复） */
let originalUa = ''
/** UA 切换重建期间防连点标记 */
const uaToggling = ref(false)
/** 代登录注入契约（首个 loaded 时消费一次） */
let pendingInject = null
/** 注入是否已执行（replace 后再次 loaded 不重复注入） */
let injectDone = false
/** 本页网页是否至少 loaded 过一次（加载看门狗判断依据） */
let loadedFired = false
/** 本页 web-view 的原生子视图（onReady 后异步获取） */
let childWebview = null
/** 加载看门狗定时器 */
let watchdogTimer = null

onLoad(() => {
  // 接收打开参数（intranet-open.js 经事件通道 emit）；script setup 下须经页面实例取事件通道
  const pageInstance = getCurrentInstance().proxy
  const eventChannel = pageInstance.getOpenerEventChannel()
  eventChannel.on('intranetOpen', (payload = {}) => {
    if (!payload.url) {
      uni.showToast({ title: '缺少打开地址', icon: 'none' })
      setTimeout(() => uni.navigateBack(), 800)
      return
    }
    currentUrl = payload.url
    currentTitleText = payload.title || '内网页面'
    webUrl.value = payload.url
    pendingInject = payload.inject || null
    uni.setNavigationBarTitle({ title: currentTitleText })
  })
})

onReady(() => {
  // 启动加载看门狗：超时仍未 loaded（从未加载成功）才提示可能原因
  watchdogTimer = setTimeout(() => {
    if (!loadedFired && childWebview) {
      uni.showModal({
        title: '页面加载失败或超时',
        content:
          '可能原因：① 手机未连接内网/VPN（平台后端可达不代表手机可达）；② 站点为自签证书被 WebView 拒绝，页面内请求会失败导致白屏（如 PVE 移动版），Android 可在站点设置开启「忽略SSL证书错误」后重试，iOS 需为站点配置受信任证书。',
        showCancel: false,
        confirmText: '知道了'
      })
    }
  }, LOAD_WATCHDOG_MS)

  // 等待 web-view 组件的原生子视图就绪（组件懒创建，轮询获取）
  waitForChildWebview()
})

/**
 * 轮询获取本页 web-view 组件的原生子视图。
 * uni 的 web-view 组件在页面就绪后异步创建原生 webview，children() 可能短暂为空。
 */
function waitForChildWebview(attempt = 0) {
  const pageInstance = getCurrentInstance().proxy
  let child = null
  try {
    const pageWebview = pageInstance.$getAppWebview()
    child = pageWebview && pageWebview.children ? pageWebview.children()[0] : null
  } catch (e) {
    child = null
  }
  if (child) {
    childWebview = child
    attachLoadedListener(child)
    return
  }
  if (attempt < 25) {
    // 最多等待约 5 秒（200ms × 25）
    setTimeout(() => waitForChildWebview(attempt + 1), 200)
  }
}

/**
 * 挂载 loaded 监听：首次 loaded 执行代登录注入，并解除加载看门狗。
 * 注入脚本自带 location.replace(location.href) 重载（不产生额外历史条目）。
 */
function attachLoadedListener(child) {
  let firstLoadedFired = false
  child.addEventListener('loaded', () => {
    if (firstLoadedFired) return
    firstLoadedFired = true
    loadedFired = true
    if (watchdogTimer) {
      clearTimeout(watchdogTimer)
      watchdogTimer = null
    }
    if (pendingInject && !injectDone) {
      injectDone = true
      child.evalJS(buildInjectJs(pendingInject))
    }
  })
}

/**
 * 构造代登录注入 JS：cookie/localStorage 写入 + location.replace 重载让站点读到会话。
 * PVE 票据按其前端同款规则 encodeURIComponent 写入 cookie；票据值不进任何日志。
 * @param {{type:'cookie'|'localStorage', items:Array<{key,value}>}} inject 注入契约
 * @returns {string} 可 evalJS 的 JS 代码字符串
 */
function buildInjectJs(inject) {
  if (!inject || !Array.isArray(inject.items) || !inject.items.length) return ''
  const statements = inject.items.map((item) => {
    const key = String(item.key || '').replace(/["';]/g, '')
    const value = String(item.value || '')
    if (inject.type === 'cookie') {
      return `try{document.cookie="${key}="+encodeURIComponent(${JSON.stringify(value)})+"; path=/";}catch(e){}`
    }
    return `try{localStorage.setItem(${JSON.stringify(key)},${JSON.stringify(value)});}catch(e){}`
  })
  statements.push('try{location.replace(location.href);}catch(e){}')
  return statements.join('')
}

/**
 * titleNView 按钮（index：0=刷新 1=电脑/手机 2=退出）。
 */
onNavigationBarButtonTap((e) => {
  if (e.index === 0) {
    // 刷新：重载当前网页
    reloadChild()
    return
  }
  if (e.index === 1) {
    toggleUaMode()
    return
  }
  if (e.index === 2) {
    exitToHome()
  }
})

/** 刷新本页网页（原生子视图 reload） */
function reloadChild() {
  if (childWebview) {
    try {
      childWebview.reload()
      return
    } catch (e) {
      // 子视图未就绪时走重建兜底
    }
  }
  recreateWebview()
}

/**
 * 手机/桌面模式切换。
 * 关键点：plus.navigator.setUserAgent 仅对新创建的 webview 生效，
 * 对已有 webview 调 reload 不会应用新 UA——必须销毁并重建 web-view 组件。
 * 注意：不要动态 setStyle 修改 titleNView 按钮文案——部分基座上会导致按钮点击事件失效；
 * 按钮文案固定为「电脑」，当前模式以 toast 提示为准。
 * UA 是 plus 全局设置，多网站叠加打开时会影响其他页面的后续请求；
 * 离开本页（onUnload）恢复系统默认 UA。
 */
function toggleUaMode() {
  if (uaToggling.value) return
  if (desktopMode.value) {
    setUserAgent(originalUa)
    desktopMode.value = false
    uni.showToast({ title: '已切换手机模式', icon: 'none' })
  } else {
    if (!originalUa) originalUa = getUserAgent()
    if (!setUserAgent(DESKTOP_UA)) {
      uni.showToast({ title: '当前基座不支持UA切换', icon: 'none' })
      return
    }
    desktopMode.value = true
    uni.showToast({ title: '已切换桌面模式', icon: 'none' })
  }
  // 防连点：重建期间（约 0.8 秒）忽略再次点击
  uaToggling.value = true
  recreateWebview()
  setTimeout(() => {
    uaToggling.value = false
  }, 800)
}

/**
 * 销毁并重建 web-view 组件：切换 UA 后必须重建（新 UA 只对新创建的 webview 生效）。
 * 重建前先清空 src，确保组件真正销毁；会话（cookie/localStorage）按源持久化，重建后仍是登录态。
 */
function recreateWebview() {
  const url = currentUrl
  webUrl.value = ''
  childWebview = null
  setTimeout(() => {
    webUrl.value = url
    injectDone = true // 重建前会话已注入完成，重载无需再注入
    waitForChildWebview()
  }, 500)
}

/**
 * 退出：reLaunch 直达宿主页（工具箱面板）。
 * 不用 navigateBack(delta)：web-view 页面栈上多层 delta 存在只弹一层的基座问题；
 * reLaunch 销毁全部页面栈并重建宿主页，语义为"退出全部网页回到工具箱"，宿主页状态
 * （登录态/服务选择）在 storage 中持久化，重建后自动恢复。
 */
function exitToHome() {
  uni.reLaunch({ url: ROUTE_HOME })
}

/**
 * 取当前系统 WebView User-Agent（取不到返回空串）。
 */
function getUserAgent() {
  try {
    return plus.navigator.getUserAgent() || ''
  } catch (e) {
    return ''
  }
}

/**
 * 设置系统 WebView User-Agent（空串恢复系统默认）。
 */
function setUserAgent(ua) {
  try {
    plus.navigator.setUserAgent(ua || '')
    return true
  } catch (e) {
    return false
  }
}

/** 页面卸载：恢复 UA（桌面模式生效时），清空看门狗定时器 */
onUnload(() => {
  if (watchdogTimer) clearTimeout(watchdogTimer)
  if (desktopMode.value) setUserAgent(originalUa)
})
</script>

<style scoped>
.wv-page {
  width: 100%;
  height: 100%;
  background-color: #ffffff;
}
</style>
