/**
 * 本地存储封装。
 * 统一包装 uni.setStorageSync / uni.getStorageSync，提供类型安全的读写入口。
 * 所有键名统一从 constants/STORAGE_KEYS 取，避免散落字符串。
 */
import { STORAGE_KEYS } from '../constants'
// 服务切换事件：applyServerEntry 切换激活服务后广播，request 层订阅后自增
// 服务纪元号（旧服务在途回调静默失效）。事件解耦避免 storage ↔ request 循环依赖。
import { emitServerSwitchedEvent } from './server-event'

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

/** 读取二次认证中间态令牌（仅可用于 /verify/2fa* 与 /logout） */
export function getPendingToken() {
  return getStorageString(STORAGE_KEYS.PENDING_TOKEN)
}

/** 保存二次认证中间态令牌（登录响应 requires2fa=true 时写入） */
export function setPendingToken(token) {
  setStorageString(STORAGE_KEYS.PENDING_TOKEN, token || '')
}

/** 删除二次认证中间态令牌（验证成功换取正式令牌或返回登录页时调用） */
export function removePendingToken() {
  removeStorage(STORAGE_KEYS.PENDING_TOKEN)
}

/** 退出登录：清空令牌与用户信息（保留服务器地址与服务列表） */
export function clearAuth() {
  removeStorage(STORAGE_KEYS.TOKEN)
  removeStorage(STORAGE_KEYS.USER_INFO)
  removeStorage(STORAGE_KEYS.PENDING_TOKEN)
}

/**
 * 标记当前服务登录失效：清空服务列表条目中的凭证快照（token/userInfo）。
 * 401 兜底时调用：会话凭证已被 clearAuth 清除，条目快照同步清空，
 * 服务选择面板即时显示「未登录」（条目账号文案已有空值兜底），
 * 避免失效 token 残留误导切换逻辑（切到该服务走"未登录询问"分支）。
 */
export function markServerLoggedOut() {
  const url = getServerUrl()
  if (!url) return
  const list = getServerList()
  const entry = list.find((item) => item.url === url)
  if (!entry) return
  entry.token = ''
  entry.userInfo = null
  entry.savedAt = Date.now()
  setServerList(list)
}

// ===== 多服务列表管理 =====
// 服务列表条目结构：{ name, url, token, userInfo, savedAt }
// - name/url：用户在设置页添加的服务标识与地址；
// - token/userInfo：该服务下登录成功时快照的凭证与用户信息；
// - savedAt：添加/更新时间戳，仅作展示参考。
// 当前激活服务的 url 与其 token/userInfo 同时冗余写入
// SERVER_URL / TOKEN / USER_INFO 三个单值键，保证 request/login 等既有读取路径零改动。

/**
 * 读取服务列表。
 * @returns {Array<{name: string, url: string, token: string, userInfo: object, savedAt: number}>} 列表，无则返回空数组
 */
export function getServerList() {
  const list = getStorageObject(STORAGE_KEYS.SERVER_LIST)
  return Array.isArray(list) ? list : []
}

/**
 * 保存服务列表。
 * @param {Array} list 服务列表数组
 */
export function setServerList(list) {
  setStorageObject(STORAGE_KEYS.SERVER_LIST, Array.isArray(list) ? list : [])
}

/**
 * 按地址（忽略尾部斜杠差异）查找服务条目。
 * @param {string} url 服务地址
 * @returns {object|null} 命中的条目，未命中返回 null
 */
export function findServerByUrl(url) {
  const target = String(url || '').replace(/\/+$/, '')
  if (!target) return null
  return getServerList().find((item) => item.url === target) || null
}

// ===== 服务作用域键（按服务隔离的业务本地数据） =====
// 背景：多服务切换后，"默认筛选缓存"这类业务数据不能跨服务共用，
// 否则 A 服务配置的 moduleCodes 等条件会出现在 B 服务的页面上（数据串服务）。
// 机制：
// - 作用域键实际落盘为 `app_scope_<md5(url)>_<原键>`，同一键不同服务各存一份；
// - 读写统一走 getScopedStorage/setScopedStorage，自动带上当前激活服务维度；
// - 服务切换（applyServerEntry）时更新内存中的当前作用域标识，读取自动落到新服务的数据；
// - 未设置任何服务时作用域为 `default`，此时读写退化为无服务维度的独立键。

/** 服务作用域键统一前缀 */
const SCOPED_KEY_PREFIX = 'app_scope_'
/** 默认作用域（未设置任何服务时） */
const SCOPED_DEFAULT = 'default'
/** 当前服务作用域标识（内存态；applyServerEntry 切换服务时更新） */
let currentScopeId = ''

/**
 * 由服务地址计算作用域标识（导出供 logger 等需要按服务隔离的模块复用，
 * 保证各模块对"同一服务"的判定口径一致）。
 * 使用简单哈希而非原文，避免长地址直接做键名（也与凭证解耦：地址变更=新作用域）。
 * @param {string} url 服务地址
 * @returns {string} 作用域标识（djb2 哈希十六进制）
 */
export function scopeIdOf(url) {
  const text = String(url || '').replace(/\/+$/, '')
  if (!text) return SCOPED_DEFAULT
  // djb2：轻量、跨端一致，仅用于区分作用域不涉及安全
  let hash = 5381
  for (let i = 0; i < text.length; i += 1) {
    hash = ((hash << 5) + hash + text.charCodeAt(i)) | 0
  }
  return (hash >>> 0).toString(16)
}

/**
 * 取当前服务作用域标识（懒计算：首次调用时按当前 SERVER_URL 推导并缓存）。
 * @returns {string} 作用域标识
 */
function getCurrentScopeId() {
  if (!currentScopeId) {
    currentScopeId = scopeIdOf(getStorageString(STORAGE_KEYS.SERVER_URL))
  }
  return currentScopeId
}

/**
 * 读取服务作用域键的值（字符串）。
 * @param {string} key 业务键名（无需带前缀）
 * @returns {string} 值，不存在时返回空字符串
 */
export function getScopedStorageString(key) {
  return getStorageString(SCOPED_KEY_PREFIX + getCurrentScopeId() + '_' + key)
}

/**
 * 写入服务作用域键的值（字符串）。
 * @param {string} key 业务键名（无需带前缀）
 * @param {string} value 值
 */
export function setScopedStorageString(key, value) {
  setStorageString(SCOPED_KEY_PREFIX + getCurrentScopeId() + '_' + key, value)
}

/**
 * 读取服务作用域键的值（JSON 对象）。
 * @param {string} key 业务键名（无需带前缀）
 * @returns {object|null} 解析后的对象，解析失败或不存在时返回 null
 */
export function getScopedStorageObject(key) {
  const raw = getScopedStorageString(key)
  if (!raw) return null
  try {
    return JSON.parse(raw)
  } catch (e) {
    console.warn(`[storage] 作用域键解析失败 key=${key}`, e)
    return null
  }
}

/**
 * 写入服务作用域键的值（JSON 对象）。
 * @param {string} key 业务键名（无需带前缀）
 * @param {object} value 对象
 */
export function setScopedStorageObject(key, value) {
  setScopedStorageString(key, JSON.stringify(value))
}

/**
 * 删除服务作用域键。
 * @param {string} key 业务键名（无需带前缀）
 */
export function removeScopedStorage(key) {
  removeStorage(SCOPED_KEY_PREFIX + getCurrentScopeId() + '_' + key)
}

/**
 * 删除指定服务的全部作用域数据（删除服务条目时调用，避免残留脏数据）。
 * @param {string} url 服务地址
 */
export function clearScopedStorageOf(url) {
  const scopeId = scopeIdOf(url)
  const prefix = SCOPED_KEY_PREFIX + scopeId + '_'
  try {
    const info = uni.getStorageInfoSync()
    const keys = (info && Array.isArray(info.keys)) ? info.keys : []
    keys.filter((item) => item.startsWith(prefix)).forEach((item) => removeStorage(item))
  } catch (e) {
    // 个别端 getStorageInfoSync 异常时忽略（残留数据无害，仅占少量存储）
    console.warn('[storage] 清理服务作用域数据失败', e)
  }
}

/**
 * 保存（新增或更新）服务条目。
 * 地址已存在时更新该条目的名称与当前凭证快照，否则追加新条目并按名称去重。
 * @param {object} entry { name, url, token?, userInfo? }
 * @returns {object} 保存后的完整条目
 */
export function saveServerEntry({ name, url, token = '', userInfo = null }) {
  const normalizedUrl = String(url || '').trim().replace(/\/+$/, '')
  const list = getServerList()
  let entry = list.find((item) => item.url === normalizedUrl)
  if (entry) {
    // 地址已存在：更新名称与凭证快照
    if (name) entry.name = name
    if (token) entry.token = token
    if (userInfo) entry.userInfo = userInfo
    entry.savedAt = Date.now()
  } else {
    // 新增：名称为空时取地址主机部分，重名时追加序号
    let finalName = String(name || '').trim()
    if (!finalName) {
      try {
        finalName = new URL(normalizedUrl).host
      } catch (e) {
        finalName = normalizedUrl
      }
    }
    if (list.some((item) => item.name === finalName)) {
      let seq = 2
      while (list.some((item) => item.name === `${finalName}${seq}`)) seq += 1
      finalName = `${finalName}${seq}`
    }
    entry = { name: finalName, url: normalizedUrl, token: token || '', userInfo: userInfo || null, savedAt: Date.now() }
    list.push(entry)
  }
  setServerList(list)
  return entry
}

/**
 * 删除服务条目。
 * 若删除的是当前激活服务：激活关系切回剩余列表的第一项（可能为空），
 * 其凭证一并写入单值键（切过去时 token 未过期即可直接使用）。
 * @param {string} url 要删除的服务地址
 * @returns {boolean} 是否发生删除
 */
export function removeServerEntry(url) {
  const target = String(url || '').replace(/\/+$/, '')
  const list = getServerList()
  const index = list.findIndex((item) => item.url === target)
  if (index < 0) return false
  const removedIsCurrent = target === getServerUrl()
  list.splice(index, 1)
  setServerList(list)
  // 删除服务的同时清掉其作用域业务数据（筛选缓存等），避免残留
  clearScopedStorageOf(target)
  if (removedIsCurrent) {
    const next = list[0] || null
    applyServerEntry(next)
  }
  return true
}

/**
 * 将服务条目应用为当前激活服务（切换/删除后的联动核心）。
 * 把条目的 url/token/userInfo 写入单值键，条目为空时清空凭证类单值键；
 * 同时更新服务作用域标识，此后 getScopedStorage/setScopedStorage 读写自动落到新服务。
 * @param {object|null} entry 服务条目，null 表示无任何服务
 */
export function applyServerEntry(entry) {
  if (!entry) {
    removeStorage(STORAGE_KEYS.SERVER_URL)
    removeStorage(STORAGE_KEYS.TOKEN)
    removeStorage(STORAGE_KEYS.USER_INFO)
    currentScopeId = SCOPED_DEFAULT
  } else {
    setServerUrl(entry.url)
    setToken(entry.token || '')
    setUserInfo(entry.userInfo || {})
    // 服务切换核心：作用域标识随地址更新，业务键读写自动切到新服务的命名空间
    currentScopeId = scopeIdOf(entry.url)
  }
  // 广播切换事件：request 层自增纪元，旧服务在途请求的回调静默失效
  // （错误提示/401 清会话都不再作用于切换后的页面与会话）
  emitServerSwitchedEvent()
}

/**
 * 编辑服务条目（改名/改地址）。
 * 规则：
 * - 改名：列表内名称去重校验，重复时拒绝；
 * - 改地址：新旧地址的登录凭证互不通用，凭证快照清空（调用前应由界面确认），
 *   新地址与列表中其他条目重复时拒绝；若编辑的是当前激活服务，单值键同步更新
 *   （地址变更时 token/userInfo 一并清空，需重新登录）。
 * @param {string} oldUrl 原服务地址（条目标识）
 * @param {object} changes 待修改字段 { name?, url? }
 * @returns {object} 结果 { ok, reason?, entry?, urlChanged?, wasCurrent? }
 *   reason: 'not_found' | 'url_conflict' | 'name_conflict' | 'invalid_url'
 */
export function updateServerEntry(oldUrl, { name, url } = {}) {
  const target = String(oldUrl || '').replace(/\/+$/, '')
  const list = getServerList()
  const entry = list.find((item) => item.url === target)
  if (!entry) {
    return { ok: false, reason: 'not_found' }
  }
  const newUrl = String(url || '').trim().replace(/\/+$/, '')
  if (url !== undefined && !/^https?:\/\//.test(newUrl)) {
    return { ok: false, reason: 'invalid_url' }
  }
  const urlChanged = url !== undefined && newUrl !== entry.url
  if (urlChanged && list.some((item) => item !== entry && item.url === newUrl)) {
    return { ok: false, reason: 'url_conflict' }
  }
  const newName = String(name || '').trim()
  if (name !== undefined && newName && newName !== entry.name) {
    if (list.some((item) => item !== entry && item.name === newName)) {
      return { ok: false, reason: 'name_conflict' }
    }
    entry.name = newName
  }
  const wasCurrent = entry.url === getServerUrl()
  if (urlChanged) {
    // 地址变更：旧地址的登录态对新地址无效，清空凭证快照，需重新登录；
    // 旧地址的作用域业务数据一并清理（地址已不属于任何服务）
    clearScopedStorageOf(entry.url)
    entry.url = newUrl
    entry.token = ''
    entry.userInfo = null
  }
  entry.savedAt = Date.now()
  setServerList(list)
  if (wasCurrent) {
    // 当前激活服务的变更同步到单值键，保证工单链路请求基址正确
    setServerUrl(entry.url)
    if (urlChanged) {
      setToken('')
      setUserInfo({})
      // 作用域随新地址更新（新地址尚未有任何业务数据，读侧自然回退默认值）
      currentScopeId = scopeIdOf(entry.url)
    }
  }
  return { ok: true, entry, urlChanged, wasCurrent }
}

/**
 * 切换激活服务（按地址）。
 * 条目存在时写入单值键并返回 true；未命中返回 false（由调用方提示）。
 * @param {string} url 目标服务地址
 * @returns {boolean} 是否切换成功
 */
export function switchServer(url) {
  const entry = findServerByUrl(url)
  if (!entry) return false
  applyServerEntry(entry)
  return true
}
