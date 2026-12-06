<template>
  <view class="login-page">
    <!-- 顶部返回栏：仅从设置页（服务管理）进入时显示，取消登录回设置页并恢复原服务 -->
    <view v-if="canBack" class="nav-back-bar">
      <view class="nav-back-btn" @click="handleCancel">
        <text class="nav-back-arrow">‹</text>
        <text class="nav-back-text">返回</text>
      </view>
    </view>

    <view class="login-header">
      <text class="login-title">API 测试平台</text>
      <text class="login-subtitle">工单移动端</text>
    </view>

    <view class="login-form">
      <!-- 服务器地址：首次使用必填，之后默认带出可修改 -->
      <view class="form-item">
        <text class="form-label">服务器地址</text>
        <input
          v-model="serverUrl"
          class="form-input"
          placeholder="如 http://192.168.1.10:8000"
          placeholder-class="input-placeholder"
          :disabled="loading"
        />
      </view>

      <view class="form-item">
        <text class="form-label">用户名</text>
        <input
          v-model="username"
          class="form-input"
          placeholder="请输入用户名"
          placeholder-class="input-placeholder"
          :disabled="loading"
        />
      </view>

      <view class="form-item">
        <text class="form-label">密码</text>
        <input
          v-model="password"
          class="form-input"
          password
          placeholder="请输入密码"
          placeholder-class="input-placeholder"
          :disabled="loading"
        />
      </view>

      <!-- 验证码行：仅当后端开启验证码时显示 -->
      <view v-if="captchaEnabled" class="form-item">
        <text class="form-label">验证码</text>
        <view class="captcha-row">
          <input
            v-model="captchaCode"
            class="form-input captcha-input"
            placeholder="请输入验证码"
            placeholder-class="input-placeholder"
            :disabled="loading"
          />
          <image
            class="captcha-image"
            :src="captchaImg"
            mode="scaleToFill"
            @click="loadCaptcha"
          />
        </view>
      </view>

      <button class="login-btn" :loading="loading" :disabled="loading" @click="handleLogin">
        {{ loading ? '登录中…' : '登 录' }}
      </button>

      <!-- 三方登录：飞书授权（地址校验通过后可点，走 webview 授权页换 token） -->
      <button class="oauth-btn" :disabled="oauthLoading || loading" @click="handleFeishuLogin">
        {{ oauthLoading ? '正在跳转授权…' : '飞书登录' }}
      </button>
    </view>

    <view class="login-footer">
      <text class="footer-tip">登录前请确认服务器地址正确，地址保存在本机</text>
    </view>
  </view>
</template>

<script setup>
/**
 * 登录页。
 * 流程：
 * 1. onShow 时读取本地已保存的服务器地址与用户名，减少重复输入；
 * 2. 预请求 /captchaImage 判断系统是否开启验证码，开启则展示验证码图（点击刷新）；
 * 3. 登录按 OAuth2 表单提交，成功后保存 token + 用户信息，并同步快照到
 *    设置页服务列表中对应服务条目（多服务切换免重复登录的基础），跳转工单列表。
 * 可取消能力：
 * - 从设置页（服务管理）进入时页面栈有上一页，顶部显示「返回」按钮，
 *   App 物理返回键/手势同样可退出；取消时恢复进入前的服务为当前服务；
 * - 启动分发/401 兜底进入时无上一页，不显示返回（必须完成登录才能使用）。
 */
import { ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { getCaptcha, login, getUserInfo } from '../../api/auth'
import { getOauthAuthUrl } from '../../api/oauth'
import {
  getServerUrl,
  setServerUrl,
  setToken,
  setPendingToken,
  removePendingToken,
  setUserInfo,
  saveServerEntry,
  getServerList,
  getToken,
  switchServer
} from '../../utils/storage'

const serverUrl = ref('')
const username = ref('')
const password = ref('')
const captchaCode = ref('')
const captchaEnabled = ref(false)
const captchaImg = ref('')
const captchaUuid = ref('')
const loading = ref(false)
/** 三方授权跳转中标记（防连点；不影响账密按钮） */
const oauthLoading = ref(false)

/** 页面栈是否有上一页（设置页进入 = true，启动分发/401 兜底 = false） */
const canBack = ref(false)

/** 进入登录页前的激活服务地址（取消登录时恢复用；启动兜底进入时为空） */
let previousServerUrl = ''

/**
 * 页面显示时初始化：
 * - 记录进入前的激活服务地址（仅第一次进入时记录，取消恢复用它）；
 * - 带回已存地址、用户名，并探测验证码开关。
 */
onShow(async () => {
  canBack.value = getCurrentPages().length > 1
  if (!previousServerUrl) {
    previousServerUrl = getServerUrl()
  }
  serverUrl.value = getServerUrl()
  try {
    const captcha = await getCaptcha()
    // 验证码接口返回 { captchaEnabled, img, uuid }（后端 img 为 base64 的 SVG 图）
    captchaEnabled.value = !!captcha.captchaEnabled
    if (captchaEnabled.value) {
      captchaImg.value = `data:image/svg+xml;base64,${captcha.img}`
      captchaUuid.value = captcha.uuid
    }
  } catch (e) {
    // 验证码探测失败不阻塞登录（可能地址还没填），登录时再校验
    console.warn('[login] 验证码探测失败', e)
  }
})

/**
 * 取消登录（返回按钮/物理返回键）：
 * 把激活服务恢复为进入前的服务（新增未登录的服务仅保留在列表中，不影响原服务），
 * 再返回上一页（设置页/个人中心）。
 * 页面栈异常（无可退页面）时兜底：已登录回工单列表，未登录留在登录页，
 * 避免 navigateBack 无页可退表现为退出应用。
 */
function handleCancel() {
  // 清理可能残留的中间态令牌（二次验证页物理返回键回退时不会主动清理）
  removePendingToken()
  if (previousServerUrl) {
    const exists = getServerList().some((item) => item.url === previousServerUrl)
    if (exists) {
      switchServer(previousServerUrl)
    }
  }
  if (getCurrentPages().length > 1) {
    uni.navigateBack()
  } else if (getToken()) {
    uni.reLaunch({ url: '/pages/index/index' })
  }
}

/** 刷新验证码图 */
async function loadCaptcha() {
  try {
    const captcha = await getCaptcha()
    captchaImg.value = `data:image/svg+xml;base64,${captcha.img}`
    captchaUuid.value = captcha.uuid
    captchaCode.value = ''
  } catch (e) {
    uni.showToast({ title: '验证码获取失败', icon: 'none' })
  }
}

/**
 * 飞书三方登录：校验服务器地址 → 取授权地址 → 跳授权 webview 页。
 * 落库在 oauth-webview 页完成（拦截回调后与账密登录同链路），本函数只负责发起。
 */
async function handleFeishuLogin() {
  const url = serverUrl.value.trim()
  if (!url) {
    uni.showToast({ title: '请先填写服务器地址', icon: 'none' })
    return
  }
  if (!/^https?:\/\//.test(url)) {
    uni.showToast({ title: '地址需以 http:// 或 https:// 开头', icon: 'none' })
    return
  }
  oauthLoading.value = true
  try {
    // 先持久化服务器地址：授权回调与后续请求都从 storage 取地址
    setServerUrl(url)
    const result = await getOauthAuthUrl('feishu')
    if (!result.authUrl) {
      uni.showToast({ title: '获取授权地址失败', icon: 'none' })
      return
    }
    // 跳授权页：事件通道传 authUrl/provider，webview 加载授权地址并拦截回调换 token
    uni.navigateTo({
      url: '/pages/login/oauth-webview',
      success: (page) => {
        page.eventChannel.emit('oauthOpen', { authUrl: result.authUrl, provider: 'feishu' })
      },
      fail: () => {
        uni.showToast({ title: '打开授权页失败', icon: 'none' })
      }
    })
  } catch (e) {
    // 渠道未启用/配置不完整等：原样透出后端文案
    uni.showToast({ title: e.message || '飞书登录不可用', icon: 'none', duration: 3000 })
  } finally {
    oauthLoading.value = false
  }
}

/** 校验输入并执行登录 */
async function handleLogin() {  const url = serverUrl.value.trim()
  if (!url) {
    uni.showToast({ title: '请输入服务器地址', icon: 'none' })
    return
  }
  if (!/^https?:\/\//.test(url)) {
    uni.showToast({ title: '地址需以 http:// 或 https:// 开头', icon: 'none' })
    return
  }
  if (!username.value.trim()) {
    uni.showToast({ title: '请输入用户名', icon: 'none' })
    return
  }
  if (!password.value) {
    uni.showToast({ title: '请输入密码', icon: 'none' })
    return
  }
  if (captchaEnabled.value && !captchaCode.value.trim()) {
    uni.showToast({ title: '请输入验证码', icon: 'none' })
    return
  }

  loading.value = true
  try {
    // 先持久化服务器地址，登录后所有请求都从这里取
    setServerUrl(url)
    const result = await login({
      username: username.value.trim(),
      password: password.value,
      code: captchaCode.value.trim(),
      uuid: captchaUuid.value
    })
    // 二次认证：登录响应携带 requires2fa=true 时，token 为中间态令牌（仅可访问二次验证接口）。
    // 必须先清当前正式登录态：切换账号场景下旧账号 token 仍在，请求封装"正式优先"会把
    // 旧 token 带给二次验证接口，后端解析不到中间态标记直接判会话过期（Web 端同款处理）。
    // 服务条目快照不受影响；restore 参数告知验证页取消时是否恢复原会话
    // （切换账号=恢复原账号；退出登录/首次登录/401兜底=无会话可恢复，留在登录页）。
    if (result.requires2fa) {
      const hadSession = !!getToken()
      setToken('')
      setUserInfo({})
      setPendingToken(result.access_token)
      uni.navigateTo({ url: `/pages/login/verify-2fa?restore=${hadSession ? 1 : 0}` })
      return
    }
    // 保存令牌（清除可能残留的中间态令牌，与 Web 端登录成功路径一致）
    removePendingToken()
    setToken(result.access_token)
    // 拉取并保存用户信息（用户名、权限等），同步快照到服务列表条目
    try {
      const info = await getUserInfo()
      const user = info.user || info.data || {}
      // permissions 是 /getInfo 顶层字段（不在 user 内），并入快照供前端按钮级权限显隐
      const userWithPerms = {
        ...user,
        permissions: Array.isArray(info.permissions) ? info.permissions : []
      }
      setUserInfo(userWithPerms)
      // 服务列表快照：该服务的登录态与账号信息，供设置页切换服务时免登录复用
      saveServerEntry({ url, token: result.access_token, userInfo: userWithPerms })
    } catch (e) {
      // 用户信息拉取失败不阻塞登录；token 先落到单值键，服务快照仍记录 token
      console.warn('[login] 用户信息获取失败', e)
      saveServerEntry({ url, token: result.access_token })
    }
    uni.reLaunch({ url: '/pages/index/index' })
  } catch (e) {
    uni.showToast({ title: e.message || '登录失败', icon: 'none' })
    // 登录失败后刷新验证码，避免旧验证码已消费
    if (captchaEnabled.value) await loadCaptcha()
  } finally {
    loading.value = false
  }
}
</script>

<style scoped>
.login-page {
  display: flex;
  flex-direction: column;
  min-height: 100vh;
  padding: 0 60rpx;
  background-color: #f5f6fa;
}
/* 顶部返回栏（仅服务管理场景进入时显示） */
.nav-back-bar {
  margin: 0 -60rpx;
  padding: calc(var(--status-bar-height, 0px) + 12rpx) 20rpx 12rpx;
}
.nav-back-btn {
  display: flex;
  align-items: center;
  padding: 12rpx 20rpx 12rpx 0;
}
.nav-back-arrow {
  font-size: 48rpx;
  color: #606266;
  line-height: 1;
  margin-right: 6rpx;
}
.nav-back-text {
  font-size: 28rpx;
  color: #606266;
}
.login-header {
  margin-top: 120rpx;
  margin-bottom: 80rpx;
  display: flex;
  flex-direction: column;
  align-items: center;
}
.login-title {
  font-size: 48rpx;
  font-weight: 600;
  color: #303133;
}
.login-subtitle {
  margin-top: 16rpx;
  font-size: 28rpx;
  color: #909399;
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
.captcha-row {
  display: flex;
  align-items: center;
}
.captcha-input {
  flex: 1;
}
.captcha-image {
  width: 220rpx;
  height: 88rpx;
  margin-left: 20rpx;
  border-radius: 12rpx;
  background-color: #ffffff;
}
.login-btn {
  margin-top: 20rpx;
  height: 88rpx;
  line-height: 88rpx;
  border-radius: 12rpx;
  background-color: #409eff;
  color: #ffffff;
  font-size: 32rpx;
}
/* 三方登录按钮：次级样式（描边），与账密主按钮区分 */
.oauth-btn {
  margin-top: 24rpx;
  height: 88rpx;
  line-height: 88rpx;
  border-radius: 12rpx;
  background-color: #ffffff;
  color: #303133;
  font-size: 32rpx;
  border: 1rpx solid #dcdfe6;
}
.login-footer {
  margin-top: 60rpx;
  display: flex;
  justify-content: center;
}
.footer-tip {
  font-size: 24rpx;
  color: #c0c4cc;
}
</style>
