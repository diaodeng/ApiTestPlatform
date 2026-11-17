/**
 * 宿主页模块面板清单装配。
 * 从全局 HOME_PANELS 定义出发，按登录用户权限过滤出当前可见的面板集合；
 * 权限快照缺失时全部放行，由后端 403 兜底（与工单列表菜单历史行为一致）。
 */
import { HOME_PANELS } from '../constants'
import { hasPermi } from './permission'

// 各面板的展示权限码（任一命中即可见；空权限码 = 恒可见）
const PANEL_PERMISSIONS = {
  ticket: '',
  // 首页看板：countInfo 仅登录校验（无独立权限注解），恒可见
  dashboard: '',
  // 工单统计：后端统计接口要求 ticket:statistics:list
  ticketStats: 'ticket:statistics:list',
  // 定时任务与 QTR 任务同页面不同作用域，权限码不同
  job: 'monitor:job:list',
  qtrjob: 'qtr:job:list',
  syncops: 'ticket:sync:config:list',
  // 列表/报告/执行任一权限即可进入（页面内按能力降级）
  case: 'hrm:case:run || hrm:report:list || hrm:history:list',
  // Jenkins构建：Job 查看或构建查看任一权限即可进入（页面内按能力降级）
  jenkins: 'jenkins:job:list || jenkins:build:list || jenkins:instance:list',
  // 内网工具箱：站点/书签查看即可进入（写操作按 intranet:site:edit 页面内降级）
  intranet: 'intranet:site:list',
  settings: ''
}

/**
 * 装配当前用户可见的面板清单（保持 HOME_PANELS 定义顺序）。
 * @returns {Array<{key,label}>} 可见面板集合，至少包含工单管理与设置两个恒可见面板
 */
export function buildVisiblePanels() {
  return HOME_PANELS.filter((panel) => {
    const rule = PANEL_PERMISSIONS[panel.key] || ''
    if (!rule) return true
    // "a || b" 形式表示任一权限命中即可见（用例执行面板）
    return rule.split('||').some((perm) => hasPermi(perm.trim()))
  })
}
