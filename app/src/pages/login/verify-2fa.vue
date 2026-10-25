<template>
  <view class="verify-page">
    <view class="verify-header">
      <text class="verify-title">二次身份验证</text>
      <text class="verify-desc">{{ descText }}</text>
    </view>

    <view class="verify-form">
      <!-- 未绑定且允许多渠道时展示渠道选择 -->
      <view v-if="!challenge.boundMethod && selectableMethods.length > 1" class="form-item">
        <text class="form-label">验证方式</text>
        <view class="method-row">
          <view
            v-for="m in selectableMethods"
            :key="m"
            class="method-tag"
            :class="{ 'method-tag-active': method === m }"
            @click="method = m"
          >
            <text class="method-tag-text">{{ methodLabel(m) }}</text>
          </view>
        </view>
      </view>

      <view class="form-item">
        <text class="form-label">{{ useRecovery ? '恢复码' : '验证码' }}</text>
        <input
          v-model="code"
          class="form-input"
          :placeholder="useRecovery ? '请输入未使用过的恢复码' : codePlaceholder"
          placeholder-class="input-placeholder"
          :disabled="loading"
          maxlength="12"
        />
      </view>

      <button class="verify-btn" :loading="loading" :disabled="loading" @click="handleVerify">
        {{ loading ? '验证中…' : '验证并登录' }}
      </button>

      <view class="verify-actions">
        <!-- 邮箱渠道：重发验证码（60秒节流） -->
        <text
          v-if="currentMethod === 'email' && !useRecovery"
          class="action-link"
          :class="{ 'action-link-disabled': resendCooldown > 0 }"
          @click="handleResend"
        >
          {{ resendCooldown > 0 ? `${resendCooldown}秒后可重发` : '重新发送验证码' }}
        </text>
        <text class="action-link" @click="toggleRecovery">
          {{ useRecovery ? '使用验证码验证' : '使用恢复码验证' }}
        </text>
        <text class="action-link" @click="backToLogin">取消并返回</text>
      </view>
    </view>

    <view class="verify-footer">
      <text class="footer-tip">验证码 5 分钟内有效，错误 5 次将锁定 10 分钟</text>
    </view>
  </view>
</template>

<script setup>
/**
 * 登录二次验证页。
 * 流程：
 * 1. onLoad 时读取挑战信息（已绑定渠道/脱敏目标/允许渠道），请求自动携带中间态令牌；
 * 2. 用户输入动态口令（TOTP）或邮箱验证码，或切换为恢复码验证；
 * 3. 验证通过后响应携带正式 token：写入正式登录态、清除中间态令牌，
 *    拉取用户信息并快照到服务列表，进入工单列表。
 * 恢复码说明：验证器丢失时的备用凭证，每个恢复码仅可使用一次。
 */
import { ref, computed } from 'vue'
import { onLoad, onUnload } from '@dcloudio/uni-app'
import { get2FAChallenge, verify2FALogin, resend2FACode, getUserInfo } from '../../api/auth'
import {
  getServerUrl,
  setToken,
  setUserInfo,
  removePendingToken,
  saveServerEntry,
  switchServer,
  getToken
} from '../../utils/storage'

const challenge = ref({ boundMethod: null, targetMasked: null, allowedMethods: [], enforced: false })
const method = ref('')
const code = ref('')
const useRecovery = ref(false)
const loading = ref(false)
const resendCooldown = ref(0)
/** 登录尝试开始前是否已有会话（切换账号场景=true，由登录页通过 URL 参数传入）：
 * 决定取消验证时是否恢复原账号会话 */
const restoreSession = ref(false)
let resendTimer = null

const methodLabels = { totp: '动态口令', email: '邮箱验证码', sms: '短信', feishu: '飞书', wechat: '微信' }

function methodLabel(m) {
  return methodLabels[m] || m
}

/** 可选渠道：已绑定则固定；未绑定从管理员允许渠道中选择 */
const selectableMethods = computed(() => {
  if (challenge.value.boundMethod) return [challenge.value.boundMethod]
  return challenge.value.allowedMethods || []
})

/** 当前生效渠道（单渠道时无需用户选择） */
const currentMethod = computed(() => {
  if (challenge.value.boundMethod) return challenge.value.boundMethod
  if (selectableMethods.value.length === 1) return selectableMethods.value[0]
  return method.value
})

const descText = computed(() => {
  if (useRecovery.value) return '请输入一个未使用过的恢复码完成验证'
  if (challenge.value.boundMethod === 'email') {
    return `验证码已发送至 ${challenge.value.targetMasked || '绑定邮箱'}`
  }
  if (challenge.value.boundMethod === 'totp') return '请输入验证器应用中的 6 位动态口令'
  if (challenge.value.boundMethod) return '请输入验证码完成验证'
  return '该账号已启用二次认证，请选择验证方式（可稍后个人中心管理绑定）'
})

const codePlaceholder = computed(() => {
  if (currentMethod.value === 'totp') return '请输入 6 位动态口令'
  if (currentMethod.value === 'email') return '请输入邮箱验证码'
  return '请输入验证码'
})

/** 加载挑战信息：失败（中间态过期等）直接回登录页 */
async function loadChallenge() {
  try {
    const res = await get2FAChallenge()
    challenge.value = res.data || {}
    const methods = selectableMethods.value
    if (methods.length === 1) {
      method.value = methods[0]
    }
  } catch (e) {
    uni.showToast({ title: '登录会话已过期，请重新登录', icon: 'none' })
    setTimeout(() => backToLogin(), 800)
  }
}

function toggleRecovery() {
  useRecovery.value = !useRecovery.value
  code.value = ''
}

function backToLogin() {
  removePendingToken()
  // 取消二次验证：仅当登录尝试开始前已有会话（切换账号场景）时，
  // 恢复当前服务条目快照的登录态回到原账号；退出登录/首次登录/401 兜底场景
  // 本就无会话（或用户已明确退出），返回登录页。
  if (restoreSession.value) {
    switchServer(getServerUrl())
  }
  if (getToken()) {
    // 恢复出有效登录态：清空页面栈回宿主页（避免返回键回到验证页残留中间态）
    uni.reLaunch({ url: '/pages/index/index' })
  } else {
    // 返回上一页（登录页）：登录页由设置面板 navigateTo 进入、自身返回按钮可用，
    // 取消后用户仍可回到服务选择面板切换其他服务，不会被困在登录页
    uni.navigateBack()
  }
}

/**
 * 提交二次验证。
 * 成功：响应顶层 token 为正式令牌 → 写入正式登录态、清中间态，
 *       拉取用户信息并快照服务列表（与登录页成功路径一致），进入工单列表。
 */
async function handleVerify() {
  const m = currentMethod.value
  if (!m) {
    uni.showToast({ title: '请选择验证方式', icon: 'none' })
    return
  }
  if (!code.value.trim()) {
    uni.showToast({ title: useRecovery.value ? '请输入恢复码' : '请输入验证码', icon: 'none' })
    return
  }
  loading.value = true
  try {
    const res = await verify2FALogin({ method: m, code: code.value.trim(), recovery: useRecovery.value })
    const token = res.token
    if (!token) {
      throw new Error('验证响应异常，请重试')
    }
    // 换取正式令牌：清中间态 → 写正式登录态
    removePendingToken()
    setToken(token)
    // 拉取并保存用户信息，同步快照到服务列表（与登录页成功路径一致）
    const url = getServerUrl()
    try {
      const info = await getUserInfo()
      const user = info.user || info.data || {}
      // permissions 是 /getInfo 顶层字段（不在 user 内），并入快照供前端按钮级权限显隐
      const userWithPerms = {
        ...user,
        permissions: Array.isArray(info.permissions) ? info.permissions : []
      }
      setUserInfo(userWithPerms)
      saveServerEntry({ url, token, userInfo: userWithPerms })
    } catch (e) {
      console.warn('[verify2fa] 用户信息获取失败', e)
      saveServerEntry({ url, token })
    }
    uni.showToast({ title: '验证成功', icon: 'success' })
    setTimeout(() => {
      uni.reLaunch({ url: '/pages/index/index' })
    }, 500)
  } catch (e) {
    uni.showToast({ title: e.message || '验证失败', icon: 'none' })
  } finally {
    loading.value = false
  }
}

/** 重发邮箱验证码（60秒节流） */
async function handleResend() {
  if (resendCooldown.value > 0) return
  try {
    await resend2FACode()
    uni.showToast({ title: '验证码已重新发送', icon: 'none' })
    resendCooldown.value = 60
    resendTimer = setInterval(() => {
      resendCooldown.value -= 1
      if (resendCooldown.value <= 0) {
        clearInterval(resendTimer)
        resendTimer = null
      }
    }, 1000)
  } catch (e) {
    // 失败提示由 request 封装统一 toast
  }
}

onLoad((options) => {
  // restore=1 表示登录尝试开始前已有会话（切换账号场景），取消验证时恢复原账号
  restoreSession.value = options && options.restore === '1'
  loadChallenge()
})

onUnload(() => {
  if (resendTimer) clearInterval(resendTimer)
})
</script>

<style scoped>
/* 页面结构与登录页保持一致的视觉风格 */
.verify-page {
  display: flex;
  flex-direction: column;
  min-height: 100vh;
  padding: 0 60rpx;
  background-color: #f5f6fa;
}
.verify-header {
  margin-top: 140rpx;
  margin-bottom: 70rpx;
  display: flex;
  flex-direction: column;
  align-items: center;
}
.verify-title {
  font-size: 48rpx;
  font-weight: 600;
  color: #303133;
}
.verify-desc {
  margin-top: 16rpx;
  font-size: 26rpx;
  color: #909399;
  text-align: center;
  line-height: 1.6;
}
.form-item {
  margin-bottom: 36rpx;
  display: flex;
  flex-direction: column;
}
.form-label {
  font-size: 26rpx;
  color: #606266;
  margin-bottom: 12rpx;
}
.form-input {
  height: 88rpx;
  padding: 0 24rpx;
  background-color: #ffffff;
  border-radius: 12rpx;
  border: 1rpx solid #dcdfe6;
  font-size: 28rpx;
}
.input-placeholder {
  color: #c0c4cc;
}
.method-row {
  display: flex;
  flex-direction: row;
}
.method-tag {
  padding: 16rpx 32rpx;
  margin-right: 20rpx;
  background-color: #ffffff;
  border: 1rpx solid #dcdfe6;
  border-radius: 12rpx;
}
.method-tag-active {
  background-color: #409eff;
  border-color: #409eff;
}
.method-tag-text {
  font-size: 26rpx;
  color: #606266;
}
.method-tag-active .method-tag-text {
  color: #ffffff;
}
.verify-btn {
  margin-top: 20rpx;
  height: 88rpx;
  line-height: 88rpx;
  border-radius: 12rpx;
  background-color: #409eff;
  color: #ffffff;
  font-size: 32rpx;
}
.verify-actions {
  margin-top: 40rpx;
  display: flex;
  flex-direction: row;
  justify-content: space-between;
  flex-wrap: wrap;
}
.action-link {
  font-size: 26rpx;
  color: #409eff;
  margin-bottom: 16rpx;
}
.action-link-disabled {
  color: #c0c4cc;
}
.verify-footer {
  margin-top: 60rpx;
  display: flex;
  justify-content: center;
}
.footer-tip {
  font-size: 24rpx;
  color: #c0c4cc;
}
</style>
