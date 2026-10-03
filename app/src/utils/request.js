/**
 * 统一请求封装。
 * - 自动拼接服务器地址（本地 storage 中保存的 SERVER_URL）
 * - 自动携带 Authorization: Bearer <token>
 * - 统一解析后端 { code, msg, data / rows / total } 响应结构
 * - 401 时清除本地凭证并跳转登录页
 * - 登录接口本身通过 skipAuth / raw 标记控制特殊行为
 */
import { RESPONSE_CODE, MSG_NO_SERVER, ROUTE_LOGIN } from '../constants'
import { getServerUrl, getToken, clearAuth } from './storage'

/** 防止 401 跳转重复触发 */
let isRedirectingLogin = false

/**
 * 跳转到登录页（清凭证 + toast + reLaunch）。
 * 使用 reLaunch 清空页面栈，避免返回键回到已失效的页面。
 */
function redirectToLogin() {
  if (isRedirectingLogin) return
  isRedirectingLogin = true
  clearAuth()
  uni.showToast({ title: '登录已失效，请重新登录', icon: 'none' })
  setTimeout(() => {
    uni.reLaunch({ url: ROUTE_LOGIN })
    isRedirectingLogin = false
  }, 600)
}

/**
 * 将参数对象拼接为查询字符串（自动过滤空值，值做 encodeURIComponent）。
 * @param {object} params 参数对象
 * @returns {string} 查询串，形如 a=1&b=2，可能为空字符串
 */
function buildQuery(params) {
  const parts = []
  for (const key of Object.keys(params || {})) {
    const value = params[key]
    if (value === undefined || value === null || value === '') continue
    parts.push(`${encodeURIComponent(key)}=${encodeURIComponent(value)}`)
  }
  return parts.join('&')
}

/**
 * 核心请求方法。
 * @param {object} options 请求配置
 * @param {string} options.url 接口路径，以 / 开头，如 /ticket/list
 * @param {string} [options.method] 请求方法，默认 GET
 * @param {object} [options.data] 请求体（POST/PUT）或查询参数（GET，自动拼接）
 * @param {boolean} [options.skipAuth] 为 true 时不携带 token（登录、验证码接口）
 * @param {boolean} [options.raw] 为 true 时不解析统一响应结构，直接返回 uni.request 的 res.data（登录接口需要读完整结构）
 * @param {number} [options.timeout] 超时毫秒数，默认 30000
 * @returns {Promise<any>} raw=true 时返回原始 data；否则返回统一结构的 data 字段值
 */
export function request(options) {
  const {
    url,
    method = 'GET',
    data = {},
    skipAuth = false,
    raw = false,
    timeout = 30000
  } = options

  return new Promise((resolve, reject) => {
    const baseUrl = getServerUrl()
    if (!baseUrl) {
      uni.showToast({ title: MSG_NO_SERVER, icon: 'none' })
      return reject(new Error(MSG_NO_SERVER))
    }

    // GET 请求将 data 拼接到 URL 查询串
    let fullUrl = `${baseUrl}${url}`
    if (method.toUpperCase() === 'GET' && data && Object.keys(data).length) {
      const query = buildQuery(data)
      if (query) fullUrl += `?${query}`
    }

    const header = { 'Content-Type': 'application/json;charset=utf-8' }
    if (!skipAuth) {
      const token = getToken()
      if (token) header['Authorization'] = `Bearer ${token}`
    }

    uni.request({
      url: fullUrl,
      method,
      data: method.toUpperCase() === 'GET' ? undefined : data,
      header,
      timeout,
      sslVerify: false,
      success: (res) => {
        const statusCode = res.statusCode
        // HTTP 401：会话失效
        if (statusCode === 401) {
          redirectToLogin()
          return reject(new Error('登录已失效'))
        }
        // 非 2xx：直接报 HTTP 层错误
        if (statusCode < 200 || statusCode >= 300) {
          const msg = (res.data && res.data.msg) || `请求失败(HTTP ${statusCode})`
          uni.showToast({ title: msg, icon: 'none' })
          return reject(new Error(msg))
        }
        // raw 模式：返回原始响应体（登录接口自行判断业务码）
        if (raw) {
          return resolve(res.data)
        }
        // 统一响应结构 { code, msg, data } 或分页 { code, msg, rows, total }
        const body = res.data || {}
        if (body.code === RESPONSE_CODE.SUCCESS) {
          return resolve(body)
        }
        if (body.code === RESPONSE_CODE.UNAUTHORIZED) {
          redirectToLogin()
          return reject(new Error(body.msg || '登录已失效'))
        }
        uni.showToast({ title: body.msg || '操作失败', icon: 'none' })
        reject(new Error(body.msg || '操作失败'))
      },
      fail: (err) => {
        // 网络层失败：多为地址错误、服务未启动、跨端网络权限等
        const msg = `网络请求失败：${err.errMsg || '未知错误'}`
        console.error('[request] fail', fullUrl, err)
        uni.showToast({ title: msg, icon: 'none' })
        reject(new Error(msg))
      }
    })
  })
}

/**
 * GET 请求快捷方法。
 * @param {string} url 接口路径
 * @param {object} [params] 查询参数
 * @returns {Promise<object>} 统一响应体 { code, msg, data?, rows?, total? }
 */
export function get(url, params = {}) {
  return request({ url, method: 'GET', data: params })
}

/**
 * POST 请求快捷方法（JSON 体）。
 * @param {string} url 接口路径
 * @param {object} [data] 请求体
 * @returns {Promise<object>} 统一响应体
 */
export function post(url, data = {}) {
  return request({ url, method: 'POST', data })
}

/**
 * PUT 请求快捷方法（JSON 体）。
 * @param {string} url 接口路径
 * @param {object} [data] 请求体
 * @returns {Promise<object>} 统一响应体
 */
export function put(url, data = {}) {
  return request({ url, method: 'PUT', data })
}
