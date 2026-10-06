import request from '@/utils/request'

// ==================== 登录二次验证（中间态） ====================

// 获取登录二次验证挑战信息（绑定渠道/脱敏目标/允许渠道），需携带中间态token
export function get2FALoginChallenge() {
  return request({
    url: '/verify/2fa/challenge',
    method: 'get'
  })
}

// 提交登录二次验证（渠道+验证码/恢复码），通过后返回正式token
export function verify2FALogin(data) {
  return request({
    url: '/verify/2fa',
    method: 'post',
    data: data
  })
}

// 重发登录验证码（邮箱渠道，60秒节流）
export function resend2FALoginCode() {
  return request({
    url: '/verify/2fa/resend',
    method: 'post'
  })
}

// ==================== 个人中心安全设置（正式登录态） ====================

// 查询当前用户二次认证状态与可用渠道
export function getMy2FAStatus() {
  return request({
    url: '/profile/2fa/status',
    method: 'get'
  })
}

// 开始绑定二次认证（TOTP返回二维码素材；邮箱发送验证码）
export function setup2FA(data) {
  return request({
    url: '/profile/2fa/setup',
    method: 'post',
    data: data
  })
}

// 确认绑定二次认证（提交验证码），返回一次性恢复码
export function confirm2FA(data) {
  return request({
    url: '/profile/2fa/confirm',
    method: 'post',
    data: data
  })
}

// 关闭二次认证（必须携带当前渠道验证码）
export function disable2FA(data) {
  return request({
    url: '/profile/2fa/disable',
    method: 'post',
    data: data
  })
}

// 重新生成恢复码（需当前渠道验证码）
export function regenerate2FARecoveryCodes(data) {
  return request({
    url: '/profile/2fa/recovery/regenerate',
    method: 'post',
    data: data
  })
}

// ==================== 管理员配置（system:2faConfig 权限） ====================

// 读取管理员二次认证配置
export function get2FAAdminConfig() {
  return request({
    url: '/system/2fa/config',
    method: 'get'
  })
}

// 保存管理员二次认证配置
export function save2FAAdminConfig(data) {
  return request({
    url: '/system/2fa/config',
    method: 'put',
    data: data
  })
}

// 分页查询用户二次认证绑定列表
export function list2FAUsers(query) {
  return request({
    url: '/system/2fa/users',
    method: 'get',
    params: query
  })
}

// 管理员重置指定用户二次认证绑定
export function reset2FAUser(userId) {
  return request({
    url: '/system/2fa/reset',
    method: 'post',
    data: { userId: userId }
  })
}
