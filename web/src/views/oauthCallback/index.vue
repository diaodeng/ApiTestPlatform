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
        <el-button type="primary" class="action-btn" @click="goNext">{{ state.successIsBind ? '返回账号绑定' : '进入系统' }}</el-button>
      </template>
      <template v-else>
        <el-icon class="status-icon error" :size="36"><CircleCloseFilled /></el-icon>
        <div class="status-text error-text">{{ state.statusText }}</div>
        <el-button type="primary" class="action-btn" @click="goLogin">返回登录页</el-button>
      </template>
    </div>
  </div>
</template>

<script setup name="OauthCallback">
// 三方扫码登录回调页：企业微信授权后带 code/state 回跳到这里。
// 分支：
// 1. 未登录（无 token）：调 POST /oauth/login 完成登录，成功写 token 后进入系统；
// 2. 已登录（有 token）：调 POST /account/oauth/bind 完成账号绑定，成功后返回个人中心。
// 注意：本页不显示品牌壳层，仅展示处理状态；错误码 OAUTH_EMAIL_EXISTS 等以后端 msg 为准。
import { bindOauth, loginByOauth } from '@/api/oauth'
import { getToken, setToken } from '@/utils/auth'

// 三方登录回跳暂存键：与登录页 login.vue 保持一致。
// 三方授权前登录页会把原目标页存入 sessionStorage，扫码登录成功后在这里消费续接。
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

const route = useRoute()
const router = useRouter()

const state = reactive({
  status: 'processing', // processing | success | error
  statusText: '正在处理登录信息...',
  successIsBind: false
})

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
    state.statusText = '回调参数缺失（code/state），请返回登录页重新扫码'
    return
  }
  try {
    if (getToken()) {
      // 已登录：执行绑定（个人中心发起的绑定流程回跳到这里）
      state.statusText = '正在绑定账号...'
      await bindOauth({provider, code, state: stateParam})
      state.status = 'success'
      state.successIsBind = true
      state.statusText = '绑定成功'
      return
    }
    // 未登录：执行三方登录
    state.statusText = '正在登录...'
    const res = await loginByOauth({provider, code, state: stateParam})
    setToken(res.token)
    state.status = 'success'
    state.successIsBind = false
    state.statusText = '登录成功'
  } catch (error) {
    state.status = 'error'
    // 请求封装对 601 会 reject new Error(msg)，后端业务文案在 error.message
    state.statusText = (error && (error.message || error.msg)) || '处理失败，请返回登录页重试'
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
