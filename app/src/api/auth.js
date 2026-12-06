/**
 * 认证相关 API（登录 / 验证码 / 用户信息）。
 * 后端接口：server/module_admin/controller/login_controller.py、captcha_controller.py
 * - GET  /captchaImage 图形验证码（返回 captchaEnabled 开关 + base64 图 + uuid）
 * - POST /login        OAuth2 密码表单（form-urlencoded），返回 { access_token, token_type }
 * - GET  /getInfo      当前登录用户信息
 * - POST /logout       退出登录
 */
import { request } from '../utils/request'

/**
 * 获取图形验证码。
 * @returns {Promise<object>} { captchaEnabled, img?, uuid? } captchaEnabled=false 表示系统关闭了验证码
 */
export function getCaptcha() {
  // skipAuth：登录前无 token；raw：验证码接口响应体即业务结构
  return request({ url: '/captchaImage', method: 'GET', skipAuth: true, raw: true })
}

/**
 * 用户名密码登录。
 * 后端 CustomOAuth2PasswordRequestForm 要求 form-urlencoded 提交，
 * 这里绕过统一 request 封装直接用 uni.request 发表单。
 * 实测成功响应：{ code:200, msg:'登录成功', token:'eyJ...' }（token 即 JWT）。
 * @param {object} param0 登录参数
 * @param {string} param0.username 用户名
 * @param {string} param0.password 密码
 * @param {string} [param0.code] 验证码字符（开启验证码时必填）
 * @param {string} [param0.uuid] 验证码会话编号（开启验证码时必填）
 * @returns {Promise<object>} 响应体，access_token 字段保证可用
 */
export function login({ username, password, code = '', uuid = '' }) {
  // 按后端 OAuth2 表单要求组装 form 字段
  const form =
    `grant_type=password&username=${encodeURIComponent(username)}` +
    `&password=${encodeURIComponent(password)}&scope=` +
    `&code=${encodeURIComponent(code)}&uuid=${encodeURIComponent(uuid)}`
  return new Promise((resolve, reject) => {
    uni.request({
      url: buildServerUrl() + '/login',
      method: 'POST',
      header: { 'Content-Type': 'application/x-www-form-urlencoded' },
      data: form,
      sslVerify: false,
      // 登录接口涉及用户信息落库与 Redis 会话写入，慢库环境下实测可达 60 秒以上，
      // 超时放宽到 90 秒，避免慢环境误报网络失败
      timeout: 90000,
      success: (res) => {
        const body = res.data || {}
        // 实测后端 ResponseUtil.success 输出 { code, msg, token }；
        // response_model 声明的是 access_token，为稳妥两者都兼容
        const token = body.token || body.access_token
        if (res.statusCode === 200 && body.code === 200 && token) {
          return resolve({ ...body, access_token: token })
        }
        // 后端 ResponseUtil.failure 结构 { code, msg }
        reject(new Error(body.msg || `登录失败(HTTP ${res.statusCode})`))
      },
      fail: (err) => {
        reject(new Error(`网络请求失败：${err.errMsg || '未知错误'}`))
      }
    })
  })
}

/**
 * 读取本地保存的服务器地址（登录场景下直接读 storage，避免依赖请求封装的 toast 流程）。
 * 导出供三方登录等模块复用同一地址口径（尾部斜杠归一）。
 * @returns {string} 服务器地址（无尾部斜杠）
 */
export function buildServerUrl() {
  const url = uni.getStorageSync('app_server_url')
  return typeof url === 'string' ? url.replace(/\/+$/, '') : ''
}

/**
 * 获取当前登录用户信息。
 * @param {object} [options] 附加请求配置
 * @param {boolean} [options.silent401] 为 true 时 401 不触发全局清凭证+跳登录
 *   （仅 reject 带 isAuthError 标记的错误），供设置页探测服务凭证有效性使用
 * @returns {Promise<object>} 统一响应体，user 字段为用户信息（含 userId / userName / permissions 等）
 */
export function getUserInfo(options = {}) {
  return request({ url: '/getInfo', ...options })
}

// ===== 二次认证（2FA）登录验证 =====
// 后端接口：server/module_admin/controller/verify_2fa_controller.py
// 调用这些接口时 request 封装会回退携带中间态令牌（storage.getPendingToken），
// 后端仅允许中间态令牌访问 /verify/2fa* 与 /logout。

/**
 * 获取登录二次验证挑战信息。
 * @returns {Promise<object>} data：{ boundMethod, targetMasked, allowedMethods, enforced }
 */
export function get2FAChallenge() {
  return request({ url: '/verify/2fa/challenge', method: 'GET' })
}

/**
 * 提交登录二次验证。通过后响应顶层携带正式 token（dict_content 平铺）。
 * @param {object} param0 验证参数
 * @param {string} param0.method 认证渠道（totp/email，恢复码时传已绑定渠道）
 * @param {string} param0.code 验证码或恢复码
 * @param {boolean} [param0.recovery] 为 true 时按恢复码校验（一次性消费）
 * @returns {Promise<object>} 统一响应体，token 字段为换取的正式 JWT
 */
export function verify2FALogin({ method, code, recovery = false }) {
  return request({ url: '/verify/2fa', method: 'POST', data: { method, code, recovery } })
}

/**
 * 重发登录验证码（仅邮箱渠道，后端 60 秒节流）。
 * @returns {Promise<object>} 统一响应体
 */
export function resend2FACode() {
  return request({ url: '/verify/2fa/resend', method: 'POST' })
}

/**
 * 退出登录（后端记录登出日志）。失败不抛出，以本地清理为准。
 * @returns {Promise<void>}
 */
export function logout() {
  return request({ url: '/logout', method: 'POST' })
    .catch(() => {}) // 退出登录不关心后端结果
    .then(() => {})
}
