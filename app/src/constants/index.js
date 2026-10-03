/**
 * 应用全局常量定义。
 * 集中管理本地存储键名、默认值和响应码，避免各页面散落魔法字符串。
 */

// 本地存储键名（uni-app storage 在各端均持久化）
export const STORAGE_KEYS = {
  /** 服务器地址，例如 http://192.168.1.10:8000 */
  SERVER_URL: 'app_server_url',
  /** 登录令牌 */
  TOKEN: 'app_token',
  /** 登录用户信息（JSON 字符串） */
  USER_INFO: 'app_user_info'
}

// 后端统一响应码
export const RESPONSE_CODE = {
  /** 成功 */
  SUCCESS: 200,
  /** 未登录或令牌失效 */
  UNAUTHORIZED: 401
}

// 未设置服务器地址时的提示文案
export const MSG_NO_SERVER = '请先在“我的”页设置服务器地址'

// 登录页路由路径（401 兜底跳转用）
export const ROUTE_LOGIN = '/pages/login/login'

// 工单状态选项（与 web 端 web/src/views/ticket/constants.js 保持一致）
export const TICKET_STATUS_OPTIONS = [
  { label: '待受理', value: 'pending' },
  { label: '处理中', value: 'processing' },
  { label: '待用户反馈', value: 'wait_user' },
  { label: '待开发', value: 'wait_dev' },
  { label: '待上线', value: 'wait_release' },
  { label: '待验证', value: 'wait_verify' },
  { label: '已解决', value: 'resolved' },
  { label: '已关闭', value: 'closed' },
  { label: '已驳回', value: 'rejected' },
  { label: '非问题', value: 'non_problem' },
  { label: '设计如此', value: 'design_as_expected' },
  { label: '用户误操作', value: 'user_misoperation' },
  { label: '重复工单', value: 'duplicated' }
]

// 内部优先级选项
export const PRIORITY_OPTIONS = ['P0', 'P1', 'P2', 'P3', 'P4']

/**
 * 根据工单状态编码取中文标签。
 * @param {string} value 状态编码
 * @returns {string} 中文标签，未知时返回原值
 */
export function getTicketStatusLabel(value) {
  const found = TICKET_STATUS_OPTIONS.find((item) => item.value === value)
  return found ? found.label : value || '-'
}

/**
 * 根据工单状态编码取展示用色彩类型（用于状态标签配色）。
 * pending 系 info、处理中系 warning、完成系 success、异常系 danger。
 * @param {string} value 状态编码
 * @returns {string} info / warning / success / danger
 */
export function getTicketStatusColorType(value) {
  const mapping = {
    pending: 'info',
    processing: 'warning',
    wait_user: 'warning',
    wait_dev: 'warning',
    wait_release: 'warning',
    wait_verify: 'primary',
    resolved: 'success',
    closed: 'success',
    rejected: 'danger',
    non_problem: 'info',
    design_as_expected: 'info',
    user_misoperation: 'info',
    duplicated: 'info'
  }
  return mapping[value] || 'info'
}

/**
 * 根据内部优先级取标签颜色（P0/P1 红、P2 橙、P3/P4 灰）。
 * @param {string} value 优先级编码
 * @returns {string} 颜色值
 */
export function getPriorityColor(value) {
  const mapping = { P0: '#f56c6c', P1: '#f56c6c', P2: '#e6a23c', P3: '#909399', P4: '#909399' }
  return mapping[value] || '#909399'
}
