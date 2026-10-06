import Cookies from 'js-cookie'

const TokenKey = 'Admin-Token'
// 二次认证中间态token独立存储，避免与正式token混淆
const TwoFaPendingTokenKey = 'TwoFa-Pending-Token'

export function getToken() {
  return Cookies.get(TokenKey)
}

export function setToken(token) {
  return Cookies.set(TokenKey, token)
}

export function removeToken() {
  return Cookies.remove(TokenKey)
}

// 二次认证中间态token读写
export function get2FAPendingToken() {
  return Cookies.get(TwoFaPendingTokenKey)
}

export function set2FAPendingToken(token) {
  return Cookies.set(TwoFaPendingTokenKey, token)
}

export function remove2FAPendingToken() {
  return Cookies.remove(TwoFaPendingTokenKey)
}
