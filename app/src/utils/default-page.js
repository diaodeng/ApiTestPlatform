/**
 * 宿主页默认页面偏好（个人中心可设置，登录后进入宿主页时应用）。
 * 存储策略：
 * - 云端：sys_user_config（configType=app / configKey=default_page），按登录账号生效，
 *   与 web 端工单默认筛选同一套接口（/system/user-config/*），零后端改动；
 * - 本地：uni storage 服务作用域键缓存最近一次云端取回的结果（按服务隔离，
 *   服务 A 的缓存不会在切到服务 B 后被误用），宿主页首屏可先用本地值渲染，
 *   云端取回后再修正（云端优先，本地仅作加速与离线兜底）。
 */
import { getCurrentUserConfig, saveCurrentUserConfig } from '../api/userConfig'
import {
  APP_DEFAULT_PAGE_CONFIG_TYPE,
  APP_DEFAULT_PAGE_CONFIG_KEY,
  getHomePanel,
  HOME_PANELS,
  STORAGE_KEYS
} from '../constants'
import { getScopedStorageString, setScopedStorageString } from './storage'

/**
 * 读取本地缓存的默认面板 key（服务作用域：仅读当前激活服务的数据）。
 * @returns {string} 面板 key，未设置或值非法时返回空串（调用方回退第一个面板）
 */
export function getLocalDefaultPage() {
  const key = getScopedStorageString(STORAGE_KEYS.APP_DEFAULT_PAGE)
  // 本地值必须是当前面板清单内的合法 key，防止面板下线后残留脏值
  return getHomePanel(key) ? key : ''
}

/**
 * 写入本地缓存的默认面板 key（设置成功后同步本地，下次启动秒生效）。
 * 写入当前激活服务的作用域，不影响其他服务各自的缓存。
 * @param {string} key 面板 key
 */
export function setLocalDefaultPage(key) {
  setScopedStorageString(STORAGE_KEYS.APP_DEFAULT_PAGE, key || '')
}

/**
 * 从云端读取当前账号的默认页面配置并写入本地缓存。
 * 接口失败（离线/未登录态切换等）静默返回空串，不影响宿主页正常打开。
 * @returns {Promise<string>} 默认面板 key，未配置或失败返回空串
 */
export async function loadRemoteDefaultPage() {
  try {
    const res = await getCurrentUserConfig(APP_DEFAULT_PAGE_CONFIG_TYPE, APP_DEFAULT_PAGE_CONFIG_KEY)
    const value = res && res.data && res.data.configValue
    const key = value && typeof value === 'object' ? String(value.panelKey || '') : ''
    const validKey = getHomePanel(key) ? key : ''
    setLocalDefaultPage(validKey)
    return validKey
  } catch (e) {
    console.warn('[home] 默认页面云端配置读取失败，使用本地缓存', e)
    return getLocalDefaultPage()
  }
}

/**
 * 保存默认页面设置：先写云端（按账号生效），成功后同步本地缓存。
 * @param {string} key 面板 key（HOME_PANELS 内的合法值）
 * @throws {Error} 云端保存失败时抛出，由调用方提示
 */
export async function saveDefaultPage(key) {
  const panel = getHomePanel(key)
  if (!panel) {
    throw new Error(`未知的默认页面：${key}`)
  }
  await saveCurrentUserConfig({
    configType: APP_DEFAULT_PAGE_CONFIG_TYPE,
    configKey: APP_DEFAULT_PAGE_CONFIG_KEY,
    configValue: { panelKey: key, label: panel.label },
    remark: 'App 宿主页默认页面设置'
  })
  setLocalDefaultPage(key)
}

/**
 * 默认页面下拉选项（个人中心设置项用）。
 * @returns {Array<{key,label}>} 面板 key 与中文名清单
 */
export function getDefaultPageOptions() {
  return HOME_PANELS.map((item) => ({ key: item.key, label: item.label }))
}
