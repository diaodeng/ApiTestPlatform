import request from '@/utils/request'

// 三方登录相关接口
// 公开接口（providers/authUrl/login）免鉴权；绑定/解绑为登录态接口

// 获取登录页可展示的三方登录渠道（免鉴权，仅开关与展示名）
export function getOauthProviders() {
  return request({
    url: '/oauth/providers',
    headers: {
      isToken: false
    },
    method: 'get'
  })
}

// 获取渠道授权跳转地址（免鉴权，后端生成一次性 state 并拼接授权 URL）
// redirect：登录成功后的站内回跳目标（如 /ticket/detail/123），后端随 state 一起暂存
export function getOauthAuthUrl(provider, redirect) {
  return request({
    url: '/oauth/authUrl',
    headers: {
      isToken: false
    },
    method: 'get',
    params: {provider, redirect: redirect || undefined}
  })
}

// 三方扫码登录（回调页携带授权码与状态码调用）
// showErrorMessage:false：失败信息由回调页自行展示，不走全局 toast
export function loginByOauth(data) {
  return request({
    url: '/oauth/login',
    headers: {
      isToken: false,
      repeatSubmit: false,
      showErrorMessage: false
    },
    method: 'post',
    data: data
  })
}

// 飞书客户端内免登（webview 打开平台时携带免登码调用，无 state）
// showErrorMessage:false：免登失败静默降级为账号登录，不弹全局错误
export function loginByLark(data) {
  return request({
    url: '/oauth/larkLogin',
    headers: {
      isToken: false,
      repeatSubmit: false,
      showErrorMessage: false
    },
    method: 'post',
    data: data
  })
}

// 查询当前用户三方绑定列表与可用渠道（个人中心-账号绑定）
export function getMyOauthBindings() {
  return request({
    url: '/account/oauth/bindings',
    method: 'get'
  })
}

// 登录态绑定三方账号（回调页携带授权码调用）
// showErrorMessage:false：失败信息由回调页自行展示，不走全局 toast
export function bindOauth(data) {
  return request({
    url: '/account/oauth/bind',
    headers: {
      showErrorMessage: false
    },
    method: 'post',
    data: data
  })
}

// 解除三方绑定（需校验登录密码）
export function unbindOauth(data) {
  return request({
    url: '/account/oauth/bindings/unbind',
    method: 'post',
    data: data
  })
}

// 获取三方登录管理配置（appSecret 回显为掩码，管理员）
export function getOauthAdminConfig() {
  return request({
    url: '/system/oauth/config',
    method: 'get'
  })
}

// 保存三方登录管理配置（管理员）
export function saveOauthAdminConfig(data) {
  return request({
    url: '/system/oauth/config',
    method: 'put',
    data: data
  })
}
