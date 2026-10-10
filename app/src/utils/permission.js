/**
 * 前端权限判断工具（仅用于按钮/菜单显隐，真正的鉴权以后端接口为准）。
 * 数据来源：登录成功时把 /getInfo 返回的顶层 permissions 数组并入本地用户信息快照
 * （见 login.vue）。旧版本登录快照可能没有 permissions 字段，此时视为「权限未知」，
 * 统一返回 true 放行展示，由后端 403 兜底提示。
 */
import { getUserInfo } from './storage'

/** 全权限通配符（admin 角色固定拥有） */
const ALL_PERMISSION = '*:*:*'

/**
 * 判断当前登录用户是否拥有指定权限标识。
 * @param {string} perm 权限标识，如 monitor:job:list
 * @returns {boolean} 是否放行展示（权限未知时也返回 true）
 */
export function hasPermi(perm) {
  if (!perm) return true
  const info = getUserInfo()
  if (!info) return true
  const perms = info.permissions
  if (!Array.isArray(perms)) return true
  if (perms.includes(ALL_PERMISSION)) return true
  return perms.includes(perm)
}
