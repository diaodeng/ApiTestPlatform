<template>
  <div class="oauth-callback">
    <div class="callback-card">
      <template v-if="state.status === 'processing'">
        <el-icon class="is-loading status-icon" :size="36"><Loading /></el-icon>
        <div class="status-text">{{ state.statusText }}</div>
      </template>
      <template v-else-if="state.status === 'success'">
        <el-icon class="status-icon success" :size="36"><CircleCheckFilled /></el-icon>
        <div class="status-text">{{ state.statusText }}</div>
        <el-button v-if="!state.autoRedirecting" type="primary" class="action-btn" @click="goNext">{{ state.successIsBind ? $t('misc.oauthCallback.backToBind') : $t('misc.oauthCallback.enterSystem') }}</el-button>
      </template>
      <template v-else>
        <el-icon class="status-icon error" :size="36"><CircleCloseFilled /></el-icon>
        <div class="status-text error-text">{{ state.statusText }}</div>
        <el-button type="primary" class="action-btn" @click="goLogin">{{ $t('misc.oauthCallback.backToLogin') }}</el-button>
      </template>
    </div>
  </div>
</template>

<script setup name="OauthCallback">
// 三方扫码登录回调页：企业微信/飞书授权后带 code/state 回跳到这里。
// 分支：
// 1. 未登录（无 token）：调 POST /oauth/login 完成登录，成功写 token 后自动跳转回跳目标
//    （后端从 state 解析的 redirect 优先 → sessionStorage 暂存兜底 → 首页；自动发起场景无需手动点击）；
// 2. 已登录（有 token）：调 POST /account/oauth/bind 完成账号绑定，成功后返回个人中心（保持手动确认）。
// 注意：本页不显示品牌壳层，仅展示处理状态；错误码 OAUTH_EMAIL_EXISTS 等以后端 msg 为准。
import { useI18n } from 'vue-i18n'
import { bindOauth, loginByOauth } from '@/api/oauth'
import { getToken, setToken } from '@/utils/auth'
import { clearAutoRedirectMark } from '@/utils/oauthAutoLogin'

const { t } = useI18n()

// 三方登录回跳暂存键：与登录页 login.vue 保持一致。
// 三方授权前登录页会把原目标页存入 sessionStorage，扫码登录成功后在这里消费续接
// （飞书 webview 跨授权域往返可能丢失 sessionStorage，此处仅作兜底，主通道是 state 内 redirect）。
const OAUTH_REDIRECT_STORAGE_KEY = 'oauth_pending_redirect'

// 读取并清除暂存的回跳目标；存储不可用或未暂存时返回空串
function consumeStashedRedirect() {
  try {
    const stashed = String(sessionStorage.getItem(OAUTH_REDIRECT_STORAGE_KEY) || '')
    sessionStorage.removeItem(OAUTH_REDIRECT_STORAGE_KEY)
    // 仅放行站内路径，防止暂存值被注入后跳到外部站点
    return stashed.startsWith('/') && !stashed.startsWith('//') ? stashed : ''
  } catch (e) {
    return ''
  }
}

// 清洗回跳目标：仅放行站内路径；自动发起场景 redirect 参数里可能裹着授权页回跳时
// 追加的 ?code=xxx 等三方参数，一并剥离，避免带着脏参数进业务页
function sanitizeRedirectTarget(target) {
  const raw = String(target || '')
  if (!raw.startsWith('/') || raw.startsWith('//')) {
    return ''
  }
  // 剥离 hash 路由内嵌的 query 中混入的 OAuth 回传参数（code/state）
  let cleaned = raw.replace(/[?&](code|state)=[^&]*/g, '').replace(/\?&/, '?').replace(/\?$/, '')
  return cleaned
}

const route = useRoute()
const router = useRouter()

const state = reactive({
  status: 'processing', // processing | success | error
  statusText: '',
  successIsBind: false,
  // 登录成功且解析到回跳目标时为 true：按钮隐藏、自动跳转
  autoRedirecting: false
})

// 初始状态文案：走 i18n（reactive 初始化时不能直接依赖 t 的响应性，先求值一次）
state.statusText = t('misc.oauthCallback.processing')

// 读取路由参数：/oauth/callback/wecom?code=xxx&state=yyy
const provider = String(route.params.provider || '')
const code = String(route.query.code || '')
const stateParam = String(route.query.state || '')

function goNext() {
  if (state.successIsBind) {
    router.replace('/user/profile')
  } else {
    // 登录成功回跳：优先消费授权前暂存的 redirect（如手机上打开的工单详情页），否则进首页
    const stashed = consumeStashedRedirect()
    if (stashed) {
      router.replace(stashed)
      return
    }
    // 无暂存时走首页；redirect 逻辑由首页/守卫兜底
    router.replace('/')
  }
}

function goLogin() {
  router.replace('/login')
}

async function handleCallback() {
  if (!provider || !code || !stateParam) {
    state.status = 'error'
    state.statusText = t('misc.oauthCallback.missingParams')
    return
  }
  try {
    if (getToken()) {
      // 已登录：执行绑定（个人中心发起的绑定流程回跳到这里）
      state.statusText = t('misc.oauthCallback.binding')
      await bindOauth({provider, code, state: stateParam})
      state.status = 'success'
      state.successIsBind = true
      state.statusText = t('misc.oauthCallback.bindSuccess')
      return
    }
    // 未登录：执行三方登录；fromUrl 传原始完整地址供服务端兜底解析回跳目标
    state.statusText = t('misc.oauthCallback.loggingIn')
    const res = await loginByOauth({provider, code, state: stateParam, fromUrl: window.location.href})
    setToken(res.token)
    // 登录成功清除自动发起标记：本会话后续 token 过期时守卫可再次自动发起授权
    clearAutoRedirectMark()
    state.status = 'success'
    state.successIsBind = false
    state.statusText = t('misc.oauthCallback.loginSuccess')
    // 回跳目标解析：state 内 redirect（后端响应透出）优先，sessionStorage 暂存兜底
    const redirectTarget = sanitizeRedirectTarget(res.redirect) || consumeStashedRedirect()
    if (redirectTarget) {
      // 有明确回跳目标（如点卡片链接进来）：自动跳转，无需手动点击
      state.autoRedirecting = true
      router.replace(redirectTarget)
      return
    }
    // 无回跳目标（登录页直接发起）：保留"进入系统"按钮由用户确认，保持原有交互
  } catch (error) {
    state.status = 'error'
    // 请求封装对 601 会 reject new Error(msg)，后端业务文案在 error.message
    state.statusText = (error && (error.message || error.msg)) || t('misc.oauthCallback.handleFailed')
  }
}

handleCallback()
</script>

<style lang="scss" scoped>
.oauth-callback {
  display: flex;
  align-items: center;
  justify-content: center;
  height: 100vh;
  background: #f5f7fa;
}

.callback-card {
  width: 360px;
  padding: 40px 32px;
  background: #fff;
  border-radius: 8px;
  box-shadow: 0 2px 12px rgba(0, 0, 0, 0.08);
  text-align: center;
}

.status-icon {
  &.success {
    color: var(--el-color-success);
  }

  &.error {
    color: var(--el-color-danger);
  }
}

.status-text {
  margin: 16px 0 20px 0;
  font-size: 14px;
  color: #303133;
  word-break: break-all;

  &.error-text {
    color: var(--el-color-danger);
  }
}

.action-btn {
  min-width: 120px;
}
</style>
