/**
 * 统一请求封装。
 * - 自动拼接服务器地址（本地 storage 中保存的 SERVER_URL）
 * - 自动携带 Authorization: Bearer <token>
 * - 统一解析后端 { code, msg, data / rows / total } 响应结构
 * - 401 时清除本地凭证并跳转登录页
 * - 登录接口本身通过 skipAuth / raw 标记控制特殊行为
 */
import { RESPONSE_CODE, MSG_NO_SERVER, ROUTE_LOGIN } from '../constants'
import { getServerUrl, getToken, getPendingToken, clearAuth } from './storage'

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
 * 构造带 isAuthError 标记的错误对象。
 * 401（HTTP 或业务码）统一打标，设置页探测目标服务 token 是否有效时据此区分
 * 「凭证失效」与「地址不通」两类失败。
 * @param {string} message 错误文案
 * @returns {Error} 带 isAuthError=true 的错误
 */
function createAuthError(message) {
  const error = new Error(message)
  error.isAuthError = true
  return error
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
 * @param {boolean} [options.silent401] 为 true 时 401 不触发全局清凭证+跳登录（只 reject 带
 *   isAuthError 标记的错误），供切换服务后的凭证探测等场景使用，避免误清当前会话
 * @param {string} [options.baseUrl] 显式指定请求基址（优先于本地存储的服务器地址），
 *   供设置页探测目标服务凭证、登录页预探测目标服务验证码等场景使用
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
    silent401 = false,
    baseUrl = '',
    timeout = 30000
  } = options

  return new Promise((resolve, reject) => {
    // 显式 baseUrl 优先（探测/登录预检场景指向目标服务），否则取当前激活服务地址
    const baseUrlResolved = (baseUrl || getServerUrl()).replace(/\/+$/, '')
    if (!baseUrlResolved) {
      uni.showToast({ title: MSG_NO_SERVER, icon: 'none' })
      return reject(new Error(MSG_NO_SERVER))
    }

    // GET 请求将 data 拼接到 URL 查询串
    let fullUrl = `${baseUrlResolved}${url}`
    if (method.toUpperCase() === 'GET' && data && Object.keys(data).length) {
      const query = buildQuery(data)
      if (query) fullUrl += `?${query}`
    }

    const header = { 'Content-Type': 'application/json;charset=utf-8' }
    if (!skipAuth) {
      // 携带 token：正式登录态优先；二次认证流程中正式 token 尚未签发，
      // 回退携带中间态 token（仅可访问 /verify/2fa* 与 /logout，由后端拦截校验）
      const token = getToken() || getPendingToken()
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
        // HTTP 401：会话失效；silent401 时只上报错误不清会话（探测场景）
        if (statusCode === 401) {
          if (silent401) {
            return reject(createAuthError('登录已失效'))
          }
          redirectToLogin()
          return reject(createAuthError('登录已失效'))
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
          if (silent401) {
            return reject(createAuthError(body.msg || '登录已失效'))
          }
          redirectToLogin()
          return reject(createAuthError(body.msg || '登录已失效'))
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
