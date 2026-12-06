/**
 * 三方登录相关 API（飞书授权登录）。
 * 后端接口：server/module_admin/controller/oauth_login_controller.py
 * - GET  /oauth/authUrl   渠道授权跳转地址（后端生成一次性 state；redirect 可选回跳目标）
 * - POST /oauth/login     授权码换正式 token（{ provider, code, state }）
 * App 端不做 sessionStorage 暂存与自动发起：原生 webview 拦截回调后直接换 token 落库，
 * 无"回到原页面"诉求（登录后固定进工单列表）。
 */
import { buildServerUrl } from './auth'

/**
 * 获取三方授权跳转地址。
 * @param {string} provider 渠道（当前仅支持 feishu）
 * @param {string} [redirect] 登录成功后的回跳目标（App 端不使用，透传为空）
 * @returns {Promise<object>} { authUrl, state, redirect }
 */
export function getOauthAuthUrl(provider, redirect = '') {
  const query = `provider=${encodeURIComponent(provider)}` +
    (redirect ? `&redirect=${encodeURIComponent(redirect)}` : '')
  return new Promise((resolve, reject) => {
    uni.request({
      url: buildServerUrl() + `/oauth/authUrl?${query}`,
      method: 'GET',
      sslVerify: false,
      success: (res) => {
        const body = res.data || {}
        if (res.statusCode === 200 && body.code === 200 && body.authUrl) {
          return resolve(body)
        }
        reject(new Error(body.msg || `获取授权地址失败(HTTP ${res.statusCode})`))
      },
      fail: (err) => reject(new Error(`网络请求失败：${err.errMsg || '未知错误'}`))
    })
  })
}

/**
 * 三方授权码登录（回调拦截后调用）。
 * 后端校验 state（一次性 5 分钟）与授权码，绑定命中直接签发正式 JWT。
 * @param {object} param0 登录参数
 * @param {string} param0.provider 渠道
 * @param {string} param0.code 授权码
 * @param {string} param0.state 一次性状态码（发起授权时后端下发、随回调带回）
 * @returns {Promise<object>} { token } 正式 JWT
 */
export function loginByOauth({ provider, code, state }) {
  return new Promise((resolve, reject) => {
    uni.request({
      url: buildServerUrl() + '/oauth/login',
      method: 'POST',
      header: { 'Content-Type': 'application/json' },
      data: { provider, code, state },
      sslVerify: false,
      timeout: 90000,
      success: (res) => {
        const body = res.data || {}
        if (res.statusCode === 200 && body.code === 200 && body.token) {
          return resolve(body)
        }
        reject(new Error(body.msg || `三方登录失败(HTTP ${res.statusCode})`))
      },
      fail: (err) => reject(new Error(`网络请求失败：${err.errMsg || '未知错误'}`))
    })
  })
}
