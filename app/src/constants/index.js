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
  /** 二次认证中间态令牌（仅可访问 /verify/2fa* 与 /logout，验证通过后替换为正式令牌） */
  PENDING_TOKEN: 'app_pending_token',
  /** 登录用户信息（JSON 字符串） */
  USER_INFO: 'app_user_info',
  /** 服务列表（JSON 字符串，数组：[{ name, url, token, userInfo, savedAt }]） */
  SERVER_LIST: 'app_server_list',
  /** 宿主页默认面板 key（云端 sys_user_config 的本地缓存，按账号语义但跨服务共享一份） */
  APP_DEFAULT_PAGE: 'app_default_page',
  /** 详细日志开关（'1' 记录 debug 级，如"请求发起"；默认仅开发包记录） */
  LOG_DEBUG_ENABLED: 'app_log_debug_enabled'
}

// 后端统一响应码
export const RESPONSE_CODE = {
  /** 成功 */
  SUCCESS: 200,
  /** 未登录或令牌失效 */
  UNAUTHORIZED: 401
}

// 未设置服务器地址时的提示文案
export const MSG_NO_SERVER = '请先在“设置”中添加服务'

// 登录页路由路径（401 兜底跳转用）
export const ROUTE_LOGIN = '/pages/login/login'

// 宿主页面路由路径（登录成功/切换服务后的落地页，含固定头部与模块面板切换）
export const ROUTE_HOME = '/pages/index/index'

// 宿主页设置面板路由路径（服务选择）：登录失效/退出登录的统一落点——
// 会话失效后用户可重新登录当前服务，也可切换到其他已登录服务，不再被困在登录页
export const ROUTE_HOME_PANEL_SETTINGS = '/pages/index/index?panel=settings'

// 宿主页模块面板定义（菜单顺序即展示顺序；label 同时用于头部菜单与个人中心默认页下拉）。
// admin 固定显示全部；权限过滤在 home-panels.js 中按 hasPermi 处理。
export const HOME_PANELS = [
  { key: 'ticket', label: '工单管理' },
  { key: 'dashboard', label: '首页' },
  { key: 'ticketStats', label: '工单统计' },
  { key: 'job', label: '定时任务' },
  { key: 'qtrjob', label: 'QTR任务' },
  { key: 'syncops', label: '同步操作' },
  { key: 'case', label: '用例执行' },
  { key: 'jenkins', label: 'Jenkins构建' },
  { key: 'intranet', label: '内网工具箱' },
  { key: 'settings', label: '设置' }
]

/**
 * 按 key 取面板定义。
 * @param {string} key 面板 key
 * @returns {object|undefined} 面板定义，未命中返回 undefined
 */
export function getHomePanel(key) {
  return HOME_PANELS.find((item) => item.key === key)
}

// 默认页面配置（sys_user_config 的 configType/configKey，web 与 App 共用一张表但仅 App 读写）
export const APP_DEFAULT_PAGE_CONFIG_TYPE = 'app'
export const APP_DEFAULT_PAGE_CONFIG_KEY = 'default_page'

// 个人中心页路由路径（宿主页顶部头像入口）
export const ROUTE_MINE = '/pages/mine/mine'

// 定时任务管理页路由路径（旧独立页面入口，页面已迁入宿主面板；保留常量防外部脚本引用）
export const ROUTE_JOB_LIST = '/pages/job/list'

// 定时任务执行日志页路由路径（任务列表面板跳转，可携带 taskId/taskName）
export const ROUTE_JOB_LOG = '/pages/job/log'

// QTR 定时任务管理页路由路径（scope=qtr 复用定时任务页面，
// 接口走 /qtr/job/*，仅 owner_type=qtr 且数据权限内可见的任务）
export const ROUTE_QTR_JOB_LIST = '/pages/job/list?scope=qtr'

// 工单同步手动操作页路由路径（旧独立页面入口，页面已迁入宿主面板）
export const ROUTE_SYNCOPS = '/pages/syncops/index'

// 用例执行主页路由路径（旧独立页面入口，页面已迁入宿主面板）
export const ROUTE_CASE_INDEX = '/pages/case/index'

// 报告执行明细页路由路径（可携带 reportId 或 runId 两种模式）
export const ROUTE_CASE_REPORT = '/pages/case/report'

// 执行结果详情页路由路径（携带 detailId）
export const ROUTE_CASE_RUN_DETAIL = '/pages/case/run-detail'

// 用例详情页路由路径（携带 caseId，只读查看用例定义的步骤/参数，不依赖执行历史）
export const ROUTE_CASE_DETAIL = '/pages/case/detail'

// 内网工具箱 Webview 容器页路由路径（打开参数经事件通道传递，不携带业务数据）
export const ROUTE_INTRANET_WEBVIEW = '/pages/intranet/webview-container'

// 用例/报告执行状态枚举（后端 CaseRunStatus，报告与执行明细共用）
export const CASE_RUN_STATUS_OPTIONS = [
  { label: '成功', value: 1, color: 'success' },
  { label: '失败', value: 2, color: 'danger' },
  { label: '跳过', value: 3, color: 'info' },
  { label: '取消', value: 4, color: 'info' },
  { label: '标记失败', value: 5, color: 'warning' },
  { label: '标记成功', value: 6, color: 'primary' },
  { label: '警告', value: 7, color: 'warning' },
  { label: '错误', value: 8, color: 'danger' },
  { label: '执行中', value: 9, color: 'running' }
]

// 用例列表状态枚举（字典 qtr_case_status：位标记）
export const CASE_STATUS_OPTIONS = [
  { label: '停用', value: 1, color: 'danger' },
  { label: '正常', value: 2, color: 'success' },
  { label: '跳过', value: 4, color: 'info' },
  { label: '标记失败', value: 8, color: 'warning' },
  { label: '标记通过', value: 16, color: 'primary' }
]

// 套件状态枚举（字典 qtr_data_status）
export const SUITE_STATUS_OPTIONS = [
  { label: '停用', value: 1, color: 'danger' },
  { label: '正常', value: 2, color: 'success' }
]

// 执行方式枚举（后端 RunTypeEnum，与 web 端字典 hrm_run_way 同款取值；执行明细 run_type 筛选用）
export const CASE_RUN_TYPE_OPTIONS = [
  { label: 'CaseRun', value: 1 },
  { label: 'ModelRun', value: 2 },
  { label: 'SuiteRun', value: 4 },
  { label: 'ProjectRun', value: 8 },
  { label: 'Api', value: 16 },
  { label: 'CaseDebug', value: 32 }
]

// 执行步骤类型枚举（后端 TstepTypeEnum）
export const STEP_TYPE_OPTIONS = [
  { label: 'HTTP', value: 1 },
  { label: 'WebSocket', value: 2 },
  { label: 'Web UI', value: 3 },
  { label: '步骤组', value: 4 },
  { label: '桌面 UI', value: 5 },
  { label: 'AI 分析', value: 6 }
]

/**
 * 根据执行状态值取中文标签。
 * @param {number|string} value 状态值
 * @param {Array<{value:number,label:string}>} [options] 枚举集，默认执行状态枚举
 * @returns {string} 中文标签，未知返回原值
 */
export function getCaseRunStatusLabel(value, options = CASE_RUN_STATUS_OPTIONS) {
  const found = options.find((item) => item.value === Number(value))
  return found ? found.label : value ?? '-'
}

/**
 * 根据执行状态值取展示配色类型。
 * @param {number|string} value 状态值
 * @param {Array<{value:number,color:string}>} [options] 枚举集，默认执行状态枚举
 * @returns {string} success / danger / warning / info / primary / running
 */
export function getCaseRunStatusColor(value, options = CASE_RUN_STATUS_OPTIONS) {
  const found = options.find((item) => item.value === Number(value))
  return found ? found.color : 'info'
}

/**
 * 根据步骤类型编码取中文标签。
 * @param {number|string} value 步骤类型值
 * @returns {string} 中文标签，未知返回原值
 */
export function getStepTypeLabel(value) {
  const found = STEP_TYPE_OPTIONS.find((item) => item.value === Number(value))
  return found ? found.label : value ?? '-'
}

// 定时任务最近一次执行状态选项（lastStatus 取值，与后端执行日志状态一致）
export const JOB_STATUS_OPTIONS = [
  { label: '成功', value: 'success' },
  { label: '失败', value: 'failed' },
  { label: '运行中', value: 'running' },
  { label: '已跳过', value: 'skipped' }
]

// 定时任务触发方式选项（执行日志 triggerType 取值）
export const JOB_TRIGGER_TYPE_OPTIONS = [
  { label: '定时调度', value: 'scheduler' },
  { label: '手动触发', value: 'manual' },
  { label: '一次性', value: 'once' }
]

// 定时任务调度类型选项（scheduleType 取值）
export const JOB_SCHEDULE_TYPE_OPTIONS = [
  { label: 'cron 表达式', value: 'crontab' },
  { label: '固定间隔', value: 'interval' },
  { label: '一次性', value: 'one_off' }
]

/**
 * 根据任务最近执行状态编码取中文标签。
 * @param {string} value 状态编码
 * @returns {string} 中文标签，未知时返回原值
 */
export function getJobStatusLabel(value) {
  const found = JOB_STATUS_OPTIONS.find((item) => item.value === value)
  return found ? found.label : value || '-'
}

/**
 * 根据任务最近执行状态编码取展示配色类型。
 * @param {string} value 状态编码
 * @returns {string} success / danger / warning / info
 */
export function getJobStatusColorType(value) {
  const mapping = {
    success: 'success',
    failed: 'danger',
    running: 'warning',
    skipped: 'info'
  }
  return mapping[value] || 'info'
}

/**
 * 根据触发方式编码取中文标签。
 * @param {string} value 触发方式编码
 * @returns {string} 中文标签，未知时返回原值
 */
export function getJobTriggerTypeLabel(value) {
  const found = JOB_TRIGGER_TYPE_OPTIONS.find((item) => item.value === value)
  return found ? found.label : value || '-'
}

/**
 * 根据任务调度配置生成可读的调度描述。
 * @param {object} job 任务对象（含 scheduleType/cronExpression/intervalEvery/intervalPeriod/oneOffEta）
 * @returns {string} 调度描述文本
 */
export function getJobScheduleDesc(job = {}) {
  if (job.scheduleType === 'crontab') {
    return job.cronExpression || '-'
  }
  if (job.scheduleType === 'interval') {
    const periodMap = { seconds: '秒', minutes: '分钟', hours: '小时', days: '天' }
    const unit = periodMap[job.intervalPeriod] || job.intervalPeriod || ''
    return `每 ${job.intervalEvery ?? '-'} ${unit}`
  }
  if (job.scheduleType === 'one_off') {
    return `一次性：${job.oneOffEta || '-'}`
  }
  return '-'
}

// 工单状态选项（默认枚举，与 web 端 web/src/views/ticket/constants.js 保持一致；
// 运行时会用 GET /ticket/workflow/config 的动态状态配置覆盖/合并，未映射的编码直接显示原值）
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

// 日志/AI 处理状态选项（与 web 端 ticketProcessStatusOptions 保持一致，用于列表筛选与标签文案）
export const TICKET_PROCESS_STATUS_OPTIONS = [
  { label: '未拉取', value: 'no_log_pull' },
  { label: '日志待执行', value: 'log_pull_created' },
  { label: '日志拉取中', value: 'log_pull_running' },
  { label: '提交申请中', value: 'log_pull_submitting' },
  { label: '轮询处理中', value: 'log_pull_polling' },
  { label: '下载中', value: 'log_pull_downloading' },
  { label: '解析中', value: 'log_pull_processing' },
  { label: '日志拉取成功', value: 'log_pull_success' },
  { label: '拉取失败', value: 'log_pull_failed' },
  { label: 'AI未分析', value: 'ai_not_analyzed' },
  { label: 'AI分析中', value: 'ai_running' },
  { label: 'AI恢复中', value: 'ai_pending_recovery' },
  { label: 'AI分析完成', value: 'ai_success' },
  { label: 'AI分析失败', value: 'ai_failed' }
]

/**
 * 根据日志/AI 处理状态编码取中文标签。
 * @param {string} value 处理状态编码
 * @returns {string} 中文标签，未知时返回原值
 */
export function getProcessStatusLabel(value) {
  const found = TICKET_PROCESS_STATUS_OPTIONS.find((item) => item.value === value)
  return found ? found.label : value || '-'
}

/**
 * 根据处理状态编码取展示配色类型。
 * 拉取/AI 进行中为 warning、成功为 success、失败为 danger、未拉取为 info。
 * @param {string} value 处理状态编码
 * @returns {string} info / warning / success / danger
 */
export function getProcessStatusColorType(value) {
  const mapping = {
    no_log_pull: 'info',
    log_pull_created: 'warning',
    log_pull_running: 'warning',
    log_pull_submitting: 'warning',
    log_pull_polling: 'warning',
    log_pull_downloading: 'warning',
    log_pull_processing: 'primary',
    log_pull_success: 'success',
    log_pull_failed: 'danger',
    ai_not_analyzed: 'info',
    ai_running: 'warning',
    ai_pending_recovery: 'warning',
    ai_success: 'success',
    ai_failed: 'danger'
  }
  return mapping[value] || 'info'
}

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
