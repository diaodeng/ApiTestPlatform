// 飞书 webview 自动登录工具：供路由守卫与登录页共用
//
// 背景：飞书 webview 只对应用配置的主页 URL 注入免登码，卡片里发出的普通链接
// （如 /#/ticket/detail/123）不带 code，未登录时守卫只能跳登录页。本模块提供
// "飞书 UA 下自动发起三方授权"的判断与防死循环标记，配合 state 内 redirect
// 让授权成功后自动回到原目标页（详情见回调页 oauthCallback/index.vue）。

// 防死循环标记的 sessionStorage 键：授权链路失败回落登录页时写入，
// 同一会话内不再自动发起，避免"授权失败→登录页→再自动发起"无限循环
const OAUTH_AUTO_REDIRECT_MARK_KEY = 'oauth_auto_redirect_done'

// 判断当前环境是否为飞书客户端内 webview（UA 含 lark/Lark，不区分大小写）
export function isLarkWebview() {
  try {
    return /lark/i.test(navigator.userAgent || '')
  } catch (e) {
    return false
  }
}

// 是否已打过防死循环标记（打过=本会话不再自动发起授权）
export function hasAutoRedirectMark() {
  try {
    return sessionStorage.getItem(OAUTH_AUTO_REDIRECT_MARK_KEY) === '1'
  } catch (e) {
    return false
  }
}

// 打防死循环标记（授权发起前写入：整页跳转后 sessionStorage 在同源会话内存活）
export function markAutoRedirectDone() {
  try {
    sessionStorage.setItem(OAUTH_AUTO_REDIRECT_MARK_KEY, '1')
  } catch (e) { /* 存储不可用时放弃标记，宁可少自动也不死循环 */ }
}

// 清除防死循环标记（登录成功/用户手动登录后调用，让下次会话恢复自动发起）
export function clearAutoRedirectMark() {
  try {
    sessionStorage.removeItem(OAUTH_AUTO_REDIRECT_MARK_KEY)
  } catch (e) { /* 忽略 */ }
}

// 综合判断：当前是否应自动发起三方授权
// 条件：飞书 webview 内 + 已打标记则不再发起（防死循环）
export function shouldAutoOauthLogin() {
  return isLarkWebview() && !hasAutoRedirectMark()
}
