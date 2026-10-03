/**
 * 本地存储封装。
 * 统一包装 uni.setStorageSync / uni.getStorageSync，提供类型安全的读写入口。
 * 所有键名统一从 constants/STORAGE_KEYS 取，避免散落字符串。
 */
import { STORAGE_KEYS } from '../constants'

/**
 * 读取字符串存储值。
 * @param {string} key 存储键
 * @returns {string} 值，不存在时返回空字符串
 */
export function getStorageString(key) {
  const value = uni.getStorageSync(key)
  return typeof value === 'string' ? value : ''
}

/**
 * 写入字符串存储值。
 * @param {string} key 存储键
 * @param {string} value 值
 */
export function setStorageString(key, value) {
  uni.setStorageSync(key, value)
}

/**
 * 读取对象存储值。
 * @param {string} key 存储键
 * @returns {object|null} 解析后的对象，解析失败或不存在时返回 null
 */
export function getStorageObject(key) {
  const raw = getStorageString(key)
  if (!raw) return null
  try {
    return JSON.parse(raw)
  } catch (e) {
    console.warn(`[storage] 解析失败 key=${key}`, e)
    return null
  }
}

/**
 * 写入对象存储值（内部序列化为 JSON 字符串）。
 * @param {string} key 存储键
 * @param {object} value 对象
 */
export function setStorageObject(key, value) {
  uni.setStorageSync(key, JSON.stringify(value))
}

/**
 * 删除指定存储键。
 * @param {string} key 存储键
 */
export function removeStorage(key) {
  uni.removeStorageSync(key)
}

// ===== 业务语义化封装 =====

/** 读取服务器地址 */
export function getServerUrl() {
  // 去除尾部斜杠，避免拼接出 //xxx 路径
  return getStorageString(STORAGE_KEYS.SERVER_URL).replace(/\/+$/, '')
}

/** 保存服务器地址 */
export function setServerUrl(url) {
  setStorageString(STORAGE_KEYS.SERVER_URL, (url || '').trim().replace(/\/+$/, ''))
}

/** 读取登录令牌 */
export function getToken() {
  return getStorageString(STORAGE_KEYS.TOKEN)
}

/** 保存登录令牌 */
export function setToken(token) {
  setStorageString(STORAGE_KEYS.TOKEN, token || '')
}

/** 读取登录用户信息对象 */
export function getUserInfo() {
  return getStorageObject(STORAGE_KEYS.USER_INFO)
}

/** 保存登录用户信息对象 */
export function setUserInfo(info) {
  setStorageObject(STORAGE_KEYS.USER_INFO, info || {})
}

/** 是否已完成登录（有令牌且未过期判断交给接口 401 兜底） */
export function isLoggedIn() {
  return !!getToken()
}

/** 退出登录：清空令牌与用户信息（保留服务器地址） */
export function clearAuth() {
  removeStorage(STORAGE_KEYS.TOKEN)
  removeStorage(STORAGE_KEYS.USER_INFO)
}
