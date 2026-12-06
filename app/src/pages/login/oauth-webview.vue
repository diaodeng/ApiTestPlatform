<template>
  <view class="oauth-page">
    <!-- 三方授权页：加载飞书授权地址，拦截回调 URL 提取 code/state 换 token -->
    <web-view v-if="webUrl" :src="webUrl" @message="onWebviewMessage" />
    <!-- 处理状态遮罩：授权回调被拦截后展示登录进度，web-view 此刻已不再加载新页 -->
    <view v-if="statusText" class="oauth-mask">
      <text class="oauth-status">{{ statusText }}</text>
    </view>
  </view>
</template>

<script setup>
/**
 * 三方授权 webview 页（uni-app 端飞书登录）。
 *
 * 流程：
 * 1. onLoad 接收事件通道参数 { authUrl, provider }（登录页取好授权地址后跳入本页）；
 * 2. App 端通过 overrideUrlLoading 拦截所有导航：URL 命中 /oauth/callback/:provider?code=...
 *    时阻止加载并提取 code/state 调 POST /oauth/login 换正式 token；
 * 3. 登录成功走与账密登录完全一致的落库链路（token/用户信息/服务条目快照），进工单列表；
 *    失败回登录页并 toast 原因。
 *
 * 设计取舍：
 * - 不复用 intranet/webview-container：内网页面需要标题栏/UA切换/代登录注入等重能力，
 *   授权页需要的是导航拦截（overrideUrlLoading），职责不同，独立页面更简单；
 * - H5 端无 plus API，退化为定时轮询 web-view 当前地址（H5 下 iframe 无法拦截导航，
 *   轮询 + 跨域限制可能取不到回调地址，此时提示用户改用账密登录兜底）；
 * - state 一次性 5 分钟有效，授权中途用户返回登录页不产生副作用（state 自然过期）。
 */
import { ref } from 'vue'
import { onLoad, onReady, onUnload } from '@dcloudio/uni-app'
import { getCurrentInstance } from 'vue'
import { loginByOauth } from '../../api/oauth'
import { getUserInfo } from '../../api/auth'
import {
  setToken,
  setUserInfo,
  setServerUrl,
  saveServerEntry,
  removePendingToken
} from '../../utils/storage'

/** web-view 加载地址（授权页 URL） */
const webUrl = ref('')
/** 处理状态文案（非空时展示遮罩：正在登录/登录成功/失败提示） */
const statusText = ref('')
/** 渠道（登录页传入，当前固定 feishu） */
let provider = ''
/** 是否已消费回调（防重复触发：一次授权只允许换一次 token） */
let callbackConsumed = false
/** 页面是否已卸载（异步落库回来时不再跳转） */
let pageUnloaded = false
/** H5 轮询定时器（App 端不用） */
let pollTimer = null
/** App 端 web-view 原生子视图（overrideUrlLoading 挂载目标） */
let childWebview = null

onLoad(() => {
  const pageInstance = getCurrentInstance().proxy
  const eventChannel = pageInstance.getOpenerEventChannel()
  eventChannel.on('oauthOpen', (payload = {}) => {
    if (!payload.authUrl || !payload.provider) {
      uni.showToast({ title: '授权参数缺失', icon: 'none' })
      setTimeout(() => uni.navigateBack(), 800)
      return
    }
    provider = payload.provider
    webUrl.value = payload.authUrl
  })
})

onReady(() => {
  // App 端：等 web-view 原生子视图就绪后挂导航拦截
  // #ifdef APP-PLUS
  waitForChildWebview()
  // #endif
  // #ifdef H5
  startH5Polling()
  // #endif
})

onUnload(() => {
  pageUnloaded = true
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
})

/**
 * 轮询获取本页 web-view 组件的原生子视图（组件懒创建，children() 可能短暂为空）。
 * 就绪后调用 overrideUrlLoading 挂导航拦截。
 */
function waitForChildWebview(attempt = 0) {
  let child = null
  try {
    const pageWebview = getCurrentInstance().proxy.$getAppWebview()
    child = pageWebview && pageWebview.children ? pageWebview.children()[0] : null
  } catch (e) {
    child = null
  }
  if (child) {
    childWebview = child
    attachNavigationInterceptor(child)
    return
  }
  if (attempt < 25) {
    // 最多等待约 5 秒（200ms × 25），与内网 webview 容器页同参数
    setTimeout(() => waitForChildWebview(attempt + 1), 200)
  }
}

/**
 * 挂载导航拦截（App 端核心）：
 * overrideUrlLoading 拦截 web-view 内一切新页面加载请求。
 * 命中回调路径时 preventDefault 阻止加载并提取 code/state 换 token；
 * 其余 URL 放行（授权页内部跳转：二维码页/确认页/静态资源）。
 */
function attachNavigationInterceptor(child) {
  // eslint-disable-next-line no-undef
  const plus = window.plus
  if (!plus || !child.overrideUrlLoading) return
  child.overrideUrlLoading(
    { mode: 'reject', match: '.*' },
    (event) => {
      const targetUrl = String(event && event.url ? event.url : '')
      if (!targetUrl) return
      // 命中平台回调：拦截并消费
      if (isOAuthCallbackUrl(targetUrl)) {
        handleCallbackUrl(targetUrl)
        return
      }
      // 非回调 URL：放行加载（授权页自身的二维码/确认页跳转）
      try {
        // eslint-disable-next-line no-undef
        const pageWebview = getCurrentInstance().proxy.$getAppWebview()
        // 放行 = 用 loadUrl 让当前 webview 加载目标地址（reject 模式默认全部拦截，须显式放行）
        if (childWebview && childWebview.loadUrl) {
          childWebview.loadUrl(targetUrl)
        }
      } catch (e) { /* 放行失败不阻塞流程 */ }
    }
  )
}

/**
 * 判断 URL 是否为平台三方登录回调地址。
 * 兼容 hash 形式（https://host/#/oauth/callback/feishu?code=..&state=..）与
 * history 形式（https://host/oauth/callback/feishu?code=..），两者后端回调落地实际为 history，
 * 但拦截判断两种都覆盖更稳。
 * @param {string} url 待判断 URL
 * @returns {boolean} 是否回调地址
 */
function isOAuthCallbackUrl(url) {
  return /oauth\/callback\/[a-z]+(\?|#)/.test(url) && /[?&]code=/.test(url)
}

/**
 * 从回调 URL 提取 code/state 并触发登录。
 * @param {string} url 回调完整 URL
 */
function handleCallbackUrl(url) {
  if (callbackConsumed) return
  callbackConsumed = true
  const code = getQueryParam(url, 'code')
  const state = getQueryParam(url, 'state')
  if (!code || !state) {
    failBack('回调参数缺失（code/state），请重新发起登录')
    return
  }
  statusText.value = '正在登录...'
  loginByOauth({ provider, code, state })
    .then((result) => {
      if (pageUnloaded) return
      return finishLogin(result.token)
    })
    .catch((e) => {
      if (!pageUnloaded) failBack(e.message || '三方登录失败，请重试或改用账号密码登录')
    })
}

/**
 * 提取 URL 指定 query 参数值（自动 decodeURIComponent）。
 * @param {string} url 完整 URL
 * @param {string} key 参数名
 * @returns {string} 参数值（无则空串）
 */
function getQueryParam(url, key) {
  const match = url.match(new RegExp(`[?&]${key}=([^&#]+)`))
  if (!match) return ''
  try {
    return decodeURIComponent(match[1])
  } catch (e) {
    return match[1]
  }
}

/**
 * 登录成功落库：与账密登录一致（token/用户信息/服务条目快照），进工单列表。
 * 服务器地址以当前 storage 中的激活服务为准（登录页进入本页前已 setServerUrl）。
 * @param {string} token 正式 JWT
 */
async function finishLogin(token) {
  statusText.value = '登录成功，正在进入...'
  removePendingToken()
  setToken(token)
  const serverUrl = uni.getStorageSync('app_server_url') || ''
  try {
    const info = await getUserInfo()
    const user = (info && (info.user || info.data)) || {}
    const userWithPerms = {
      ...user,
      permissions: Array.isArray(info && info.permissions) ? info.permissions : []
    }
    setUserInfo(userWithPerms)
    saveServerEntry({ url: serverUrl, token, userInfo: userWithPerms })
  } catch (e) {
    // 用户信息拉取失败不阻塞登录；token 先落到单值键，服务快照仍记录 token
    console.warn('[oauth] 用户信息获取失败', e)
    saveServerEntry({ url: serverUrl, token })
  }
  if (pageUnloaded) return
  // 先弹回登录页再 reLaunch 进首页，避免本授权页残留在页面栈
  uni.reLaunch({ url: '/pages/index/index' })
}

/**
 * 登录失败：toast 原因并回登录页。
 * @param {string} message 失败文案
 */
function failBack(message) {
  statusText.value = ''
  uni.showToast({ title: message, icon: 'none', duration: 3000 })
  setTimeout(() => {
    if (!pageUnloaded) uni.navigateBack()
  }, 600)
}

/**
 * H5 端兜底：轮询 web-view 内 iframe 地址。
 * 跨域限制下通常取不到（授权页域名与回调域名不同源），取到即处理，取不到由用户手动返回。
 */
function startH5Polling() {
  pollTimer = setInterval(() => {
    try {
      // #ifdef H5
      const frames = document.querySelectorAll('uni-web-view iframe')
      for (const frame of frames) {
        try {
          const href = frame.contentWindow && frame.contentWindow.location.href
          if (href && isOAuthCallbackUrl(href)) {
            clearInterval(pollTimer)
            pollTimer = null
            handleCallbackUrl(href)
            return
          }
        } catch (e) { /* 跨域 iframe 读取抛错属预期，忽略 */ }
      }
      // #endif
    } catch (e) { /* 忽略轮询异常 */ }
  }, 800)
}
</script>

<style scoped>
.oauth-page {
  display: flex;
  flex-direction: column;
  min-height: 100vh;
  background-color: #f5f6fa;
}
/* 处理状态遮罩：拦截回调后 web-view 已停止导航，遮罩盖住白屏展示进度 */
.oauth-mask {
  position: fixed;
  inset: 0;
  display: flex;
  align-items: center;
  justify-content: center;
  background-color: rgba(245, 246, 250, 0.96);
  z-index: 999;
}
.oauth-status {
  font-size: 30rpx;
  color: #303133;
}
</style>
