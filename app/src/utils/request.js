/**
 * 统一请求封装。
 * - 自动拼接服务器地址（本地 storage 中保存的 SERVER_URL）
 * - 自动携带 Authorization: Bearer <token>
 * - 统一解析后端 { code, msg, data / rows / total } 响应结构
 * - 401 时清除本地凭证并跳转登录页
 * - 登录接口本身通过 skipAuth / raw 标记控制特殊行为
 */
import { RESPONSE_CODE, MSG_NO_SERVER, ROUTE_HOME_PANEL_SETTINGS } from '../constants'
import { getServerUrl, getToken, getPendingToken, clearAuth, markServerLoggedOut } from './storage'
import { onServerSwitchedEvent } from './server-event'
import { logDebug, logError } from './logger'

/** 防止 401 跳转重复触发 */
let isRedirectingLogin = false

// ===== 服务纪元号（epoch）：修复"错误提示跨服务泄漏" =====
// 场景：服务 A 的请求还在路上（或超时较慢），用户已切到服务 B，
// A 的失败回调若照常执行，会把 A 的错误 toast 弹到 B 的页面上；
// 更严重的是 A 的 401 回调会 clearAuth() 清掉 B 的有效会话并强制跳登录。
// 机制：模块加载时订阅服务切换事件（storage.applyServerEntry 派发，事件解耦避免循环依赖），
// 每次切换纪元自增；发起请求时快照当前纪元，回调执行时纪元已变 →
// 本次响应与当前页面无关，静默丢弃（不 toast、不清会话、仅 reject），调用方 catch 自行兜底。

/** 当前服务纪元号（每次激活服务变化时自增） */
let serverEpoch = 0

// 订阅服务切换：storage 层每次应用激活服务（切换/删除自动回退/编辑当前服务）时派发
onServerSwitchedEvent(() => {
  serverEpoch += 1
})

/**
 * 会话失效兜底（清凭证 + toast + reLaunch 宿主页设置面板）。
 * 使用 reLaunch 清空页面栈，避免返回键回到已失效的页面。
 * 落点为设置面板（服务选择是最基础页面）：用户可重新登录当前服务，
 * 也可切换到其他已登录服务使用，不再被困在登录页（2026-10-24 前落点为登录页且不可返回）。
 */
function redirectToLogin() {
  if (isRedirectingLogin) return
  isRedirectingLogin = true
  clearAuth()
  // 同步清当前服务的凭证快照：服务选择面板即时显示「未登录」，
  // 避免失效 token 残留误导切换逻辑（切到该服务走"未登录询问"分支）
  markServerLoggedOut()
  uni.showToast({ title: '登录已失效，可重新登录或切换服务', icon: 'none' })
  setTimeout(() => {
    uni.reLaunch({ url: ROUTE_HOME_PANEL_SETTINGS })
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

  // 快照发起时刻的服务纪元：回调执行时纪元已变 = 用户已切走，响应按过期静默丢弃。
  // 注意纪元快照必须是局部常量——executor 同步执行，不能引用尚未完成赋值的 promise 自身
  const epochAtStart = serverEpoch
  // 请求耗时统计起点（结束/失败时记入日志）
  const startedAt = Date.now()
  // 发起时刻的服务基址快照：多服务切换场景下用于日志归属（fullUrl 已含该域名）
  const baseUrlResolved = (baseUrl || getServerUrl()).replace(/\/+$/, '')
  const promise = new Promise((resolve, reject) => {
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

    // 发起请求：记录完整 URL（含域名），多服务切换后日志能区分请求打到哪个服务；
    // 级别随 logger 的可配置开关（默认正式包不记，避免噪音）
    logDebug('request', `${method} ${fullUrl} 发起`)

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
        // 服务已切换：响应属于旧服务，静默丢弃（不 toast、不清会话）
        if (epochAtStart !== serverEpoch) {
          return reject(new Error('已切换服务，忽略旧服务响应'))
        }
        const statusCode = res.statusCode
        // HTTP 401：会话失效；silent401 时只上报错误不清会话（探测场景）
        if (statusCode === 401) {
          logError('request', `${method} ${fullUrl} HTTP 401（${Date.now() - startedAt}ms）${silent401 ? '（silent 探测）' : '，已触发重新登录'}`)
          if (silent401) {
            return reject(createAuthError('登录已失效'))
          }
          redirectToLogin()
          return reject(createAuthError('登录已失效'))
        }
        // 非 2xx：直接报 HTTP 层错误
        if (statusCode < 200 || statusCode >= 300) {
          const msg = (res.data && res.data.msg) || `请求失败(HTTP ${statusCode})`
          logError('request', `${method} ${fullUrl} HTTP ${statusCode}（${Date.now() - startedAt}ms）${msg}`)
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
          logError('request', `${method} ${fullUrl} 业务 401（${Date.now() - startedAt}ms）${body.msg || ''}${silent401 ? '（silent 探测）' : '，已触发重新登录'}`)
          if (silent401) {
            return reject(createAuthError(body.msg || '登录已失效'))
          }
          redirectToLogin()
          return reject(createAuthError(body.msg || '登录已失效'))
        }
        logError('request', `${method} ${fullUrl} 业务失败 code=${body.code}（${Date.now() - startedAt}ms）${body.msg || ''}`)
        uni.showToast({ title: body.msg || '操作失败', icon: 'none' })
        reject(new Error(body.msg || '操作失败'))
      },
      fail: (err) => {
        // 服务已切换：旧服务的网络失败（超时/连不上）不提示，避免弹到新服务页面
        if (epochAtStart !== serverEpoch) {
          return reject(new Error('已切换服务，忽略旧服务响应'))
        }
        // 网络层失败：多为地址错误、服务未启动、跨端网络权限等
        const msg = `网络请求失败：${err.errMsg || '未知错误'}`
        logError('request', `${method} ${fullUrl} 网络失败（${Date.now() - startedAt}ms）${err.errMsg || ''}`)
        uni.showToast({ title: msg, icon: 'none' })
        reject(new Error(msg))
      }
    })
  })

  return promise
}

/**
 * 文件上传统一封装（multipart/form-data，基于 uni.uploadFile）。
 * - 与 request() 同语义：自动拼接服务器地址、携带 Bearer token、
 *   401（HTTP/业务码）清凭证跳设置面板、服务纪元快照（切服后旧响应静默丢弃）、
 *   网络与业务失败 toast 并 reject；
 * - 注意 uni.uploadFile 的 res.data 是 JSON 字符串，此处统一 parse 后按
 *   { code, msg, data } 结构 resolve（resolve 条件与 request 一致：业务成功码）。
 * @param {object} options 上传参数
 * @param {string} options.url 接口路径，以 / 开头，如 /ticket/comments/image
 * @param {string} options.filePath 本地文件路径（uni.chooseImage 等返回的临时路径）
 * @param {string} [options.name] 表单文件字段名，默认 file
 * @param {object} [options.formData] 附加表单字段
 * @param {number} [options.timeout] 超时毫秒数，默认 60000（图片上传比普通接口宽松）
 * @returns {Promise<object>} 统一响应体 { code, msg, data? }
 */
export function uploadFile(options) {
  const { url, filePath, name = 'file', formData = {}, timeout = 60000 } = options || {}
  // 快照发起时刻的服务纪元：回调执行时纪元已变 = 用户已切走，响应按过期静默丢弃
  const epochAtStart = serverEpoch
  const startedAt = Date.now()
  const baseUrlResolved = getServerUrl().replace(/\/+$/, '')
  const promise = new Promise((resolve, reject) => {
    if (!baseUrlResolved) {
      uni.showToast({ title: MSG_NO_SERVER, icon: 'none' })
      return reject(new Error(MSG_NO_SERVER))
    }
    const fullUrl = `${baseUrlResolved}${url}`
    logDebug('request', `UPLOAD ${fullUrl} 发起`)
    const header = { 'Content-Type': 'multipart/form-data' }
    const token = getToken()
    if (token) header.Authorization = `Bearer ${token}`
    uni.uploadFile({
      url: fullUrl,
      filePath,
      name,
      formData,
      header,
      timeout,
      sslVerify: false,
      success: (res) => {
        // 服务已切换：响应属于旧服务，静默丢弃（不 toast、不清会话）
        if (epochAtStart !== serverEpoch) {
          return reject(new Error('已切换服务，忽略旧服务响应'))
        }
        const statusCode = res.statusCode
        // HTTP 401：会话失效，与 request() 同链路清凭证跳设置面板
        if (statusCode === 401) {
          logError('request', `UPLOAD ${fullUrl} HTTP 401（${Date.now() - startedAt}ms），已触发重新登录`)
          redirectToLogin()
          return reject(createAuthError('登录已失效'))
        }
        // 非 2xx：直接报 HTTP 层错误
        if (statusCode < 200 || statusCode >= 300) {
          const msg = `上传失败(HTTP ${statusCode})`
          logError('request', `UPLOAD ${fullUrl} HTTP ${statusCode}（${Date.now() - startedAt}ms）`)
          uni.showToast({ title: msg, icon: 'none' })
          return reject(new Error(msg))
        }
        // uni.uploadFile 成功回调的 data 是 JSON 字符串，统一 parse
        let body = {}
        try {
          body = typeof res.data === 'string' ? JSON.parse(res.data) : res.data || {}
        } catch (e) {
          logError('request', `UPLOAD ${fullUrl} 响应解析失败（${Date.now() - startedAt}ms）${e && e.message}`)
          uni.showToast({ title: '上传响应解析失败', icon: 'none' })
          return reject(new Error('上传响应解析失败'))
        }
        if (body.code === RESPONSE_CODE.SUCCESS) {
          return resolve(body)
        }
        if (body.code === RESPONSE_CODE.UNAUTHORIZED) {
          logError('request', `UPLOAD ${fullUrl} 业务 401（${Date.now() - startedAt}ms）${body.msg || ''}，已触发重新登录`)
          redirectToLogin()
          return reject(createAuthError(body.msg || '登录已失效'))
        }
        logError('request', `UPLOAD ${fullUrl} 业务失败 code=${body.code}（${Date.now() - startedAt}ms）${body.msg || ''}`)
        uni.showToast({ title: body.msg || '上传失败', icon: 'none' })
        reject(new Error(body.msg || '上传失败'))
      },
      fail: (err) => {
        // 服务已切换：旧服务的网络失败不提示，避免弹到新服务页面
        if (epochAtStart !== serverEpoch) {
          return reject(new Error('已切换服务，忽略旧服务响应'))
        }
        const msg = `上传失败：${err.errMsg || '未知错误'}`
        logError('request', `UPLOAD ${fullUrl} 网络失败（${Date.now() - startedAt}ms）${err.errMsg || ''}`)
        uni.showToast({ title: msg, icon: 'none' })
        reject(new Error(msg))
      }
    })
  })

  return promise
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
