/**
 * 用户配置相关 API（按登录用户隔离的页面偏好存储，sys_user_config 表）。
 * 与 web 端 /system/user-config/current 同一套接口：同一 configType/configKey 下
 * web 与 App 共用同一份配置（如工单列表默认筛选）。
 * 权限：仅需登录态，无额外菜单权限。
 */
import { get, put } from '../utils/request'

/**
 * 查询当前用户的单个配置。
 * @param {string} configType 配置类型（功能域，如 ticket）
 * @param {string} configKey 配置键名（如 ticket_list_filters）
 * @returns {Promise<object>} data: { configId, configType, configKey, configValue, ... }，不存在时 data 为 null
 */
export function getCurrentUserConfig(configType, configKey) {
  return get(`/system/user-config/current/${configType}/${configKey}`)
}

/**
 * 保存当前用户的配置（同 type+key 覆盖保存）。
 * @param {object} data { configType, configKey, configValue, remark? }
 * @returns {Promise<object>} data: 保存后的配置
 */
export function saveCurrentUserConfig(data) {
  return put('/system/user-config/current', data)
}
