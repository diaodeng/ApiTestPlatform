/**
 * 内网工具箱打开流程编排：探测/SSL 提示 → 代登录 → 注入票据 → 进入 Webview 容器页。
 *
 * 打开决策树（与 wiki/features/intranet-toolbox.md 5.1 一致）：
 * - 纯书签（无站点关联）：直接进容器页；
 * - 站点未启用自动登录或无凭证：探测后直接进容器页（WebView 会话持久化兜底，用户手动登录一次）；
 * - 站点启用自动登录且有凭证：探测 → 代登录 → 成功则带注入契约进容器页（容器页 evalJS 注入），
 *   失败弹错误提示，用户可选择"直接打开"降级为手动登录；
 * - 探测 TLS 失败且未开启忽略：弹证书警告（本次继续 / 取消），sslIgnore=true 时跳过警告。
 */

import { loginSite, probeSite } from '../api/intranet'
import { ROUTE_INTRANET_WEBVIEW } from '../constants'

/** 代登录错误码 → 用户提示文案（credential 类提示引导去编辑页，网络类提示内网/VPN） */
const LOGIN_ERROR_TEXT = {
  credential_invalid: '站点拒绝了账号密码，请在站点编辑页检查凭证（PVE 账号需带 realm，如 root@pam）',
  site_unreachable: '站点不可达，请确认手机已连接内网或 VPN',
  ssl_error: '站点证书校验失败，可在站点设置中开启「忽略SSL错误」或为站点配置受信任证书',
  adapter_failed: '站点登录成功但响应无法解析（适配器不匹配），可关闭自动登录改为手动登录',
  adapter_not_implemented: '该站点类型不支持代登录，请在站点设置中改为手动登录'
}

/**
 * 打开内网站点（完整决策树入口，站点面板/书签面板共用）。
 * @param {object} site 站点对象（autoLogin/hasCredential/sslIgnore/siteId/siteUrl/siteName）
 * @returns {Promise<void>} 流程完成后跳转容器页；用户取消不跳转
 */
export async function openSite(site) {
  // 1. 可达性/证书探测（后端以证书校验方式请求，失败分类返回）
  let probe = { reachable: true, tlsError: false, message: '' }
  try {
    probe = await probeSite(site.siteId)
  } catch (e) {
    // 探测接口失败不阻断打开（如后端临时不可用），直接走打开流程
    probe = { reachable: true, tlsError: false, message: '' }
  }

  // 2. TLS 失败且未开启忽略：证书警告弹窗（iOS 无法跳过校验，文案给出引导）
  if (!probe.reachable && probe.tlsError && !site.sslIgnore) {
    const proceed = await new Promise((resolve) => {
      uni.showModal({
        title: '证书校验失败',
        content: `${probe.message || '站点证书无法校验'}。继续打开可能加载失败；iOS 端无法跳过证书校验，建议为站点配置受信任证书（内网 CA 或自有域名证书）。`,
        confirmText: '仍要打开',
        cancelText: '取消',
        success: (res) => resolve(!!res.confirm)
      })
    })
    if (!proceed) return
  } else if (!probe.reachable && !probe.tlsError && !site.sslIgnore) {
    // 网络不可达：明确提示后仍允许尝试（用户可能刚连上 VPN）
    const proceed = await new Promise((resolve) => {
      uni.showModal({
        title: '站点不可达',
        content: probe.message || '无法连接站点，请确认手机已连接内网或 VPN。仍要尝试打开吗？',
        confirmText: '仍要打开',
        cancelText: '取消',
        success: (res) => resolve(!!res.confirm)
      })
    })
    if (!proceed) return
  }

  // 3. 自动登录决策：未启用/无凭证 → 直接打开（手动登录，WebView 持久化兜底）
  if (!site.autoLogin || !site.hasCredential) {
    navigateToWebview({ url: site.siteUrl, title: site.siteName, siteId: site.siteId })
    return
  }

  // 4. 代登录：成功带注入契约进容器页；失败提示后可降级直接打开
  let loginResult
  try {
    loginResult = await loginSite(site.siteId)
  } catch (e) {
    loginResult = { ok: false, errorCode: '', message: e.message || '代登录请求失败' }
  }

  if (loginResult && loginResult.ok && loginResult.inject) {
    navigateToWebview({
      url: loginResult.landingUrl || site.siteUrl,
      title: site.siteName,
      siteId: site.siteId,
      inject: loginResult.inject
    })
    return
  }

  const errorCode = (loginResult && loginResult.errorCode) || ''
  const errorText =
    (loginResult && loginResult.message && errorCode === '' ? loginResult.message : '') ||
    LOGIN_ERROR_TEXT[errorCode] ||
    '代登录失败，可尝试直接打开后手动登录'
  // 附带错误码便于问题定位回报（后端日志按 error_code 归类）
  const content = errorText + (errorCode ? `（错误码：${errorCode}）` : '')
  const fallback = await new Promise((resolve) => {
    uni.showModal({
      title: '自动登录失败',
      content,
      confirmText: '直接打开',
      cancelText: '取消',
      success: (res) => resolve(!!res.confirm)
    })
  })
  if (fallback) {
    navigateToWebview({ url: site.siteUrl, title: site.siteName, siteId: site.siteId })
  }
}

/**
 * 跳转 Webview 容器页：参数经事件通道传递（票据值可能很长，不走 URL 查询串）。
 * @param {{url:string, title?:string, siteId?:string, inject?:object}} payload 打开参数
 */
function navigateToWebview(payload) {
  uni.navigateTo({
    url: ROUTE_INTRANET_WEBVIEW,
    success: (res) => {
      // 事件通道传参：容器页 onLoad 时接收
      res.eventChannel.emit('intranetOpen', payload)
    },
    fail: () => {
      uni.showToast({ title: '页面打开失败', icon: 'none' })
    }
  })
}
