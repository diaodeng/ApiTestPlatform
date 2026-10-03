<template>
  <view class="login-page">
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
 * 3. 登录按 OAuth2 表单提交，成功后保存 token + 用户信息，跳转工单列表。
 */
import { ref } from 'vue'
import { onShow } from '@dcloudio/uni-app'
import { getCaptcha, login, getUserInfo } from '../../api/auth'
import {
  getServerUrl,
  setServerUrl,
  setToken,
  setUserInfo
} from '../../utils/storage'

const serverUrl = ref('')
const username = ref('')
const password = ref('')
const captchaCode = ref('')
const captchaEnabled = ref(false)
const captchaImg = ref('')
const captchaUuid = ref('')
const loading = ref(false)

/** 页面显示时初始化：带回已存地址、用户名，并探测验证码开关 */
onShow(async () => {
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

/** 校验输入并执行登录 */
async function handleLogin() {
  const url = serverUrl.value.trim()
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
    // 保存令牌
    setToken(result.access_token)
    // 拉取并保存用户信息（用户名、权限等）
    try {
      const info = await getUserInfo()
      setUserInfo(info.user || info.data || {})
    } catch (e) {
      // 用户信息拉取失败不阻塞登录
      console.warn('[login] 用户信息获取失败', e)
    }
    uni.reLaunch({ url: '/pages/ticket/list' })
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
.login-header {
  margin-top: 160rpx;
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
