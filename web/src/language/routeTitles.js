// 路由/菜单标题 i18n 映射（中文标题 -> 语言包 key 后缀）
// 背景：动态菜单标题存在数据库 sys_menu 表（中文），前端渲染时按此映射翻译；
//      未命中映射的标题优雅降级显示原文（不影响功能，只是不翻译）。
// 维护约定：新增菜单时在此登记一行；zh 与 en 两侧 key 必须同步。
export default {
  // ---- 通用/首页 ----
  '首页': 'index',
  '个人中心': 'profile',
  '工单详情': 'ticketDetail',
  '问题实例管理': 'issueManage',
  '分配角色': 'assignRole',
  '分配用户': 'assignUser',
  '字典数据': 'dictData',
  '调度日志': 'jobLog',
  '修改生成配置': 'genEdit',
  'QTR调度日志': 'qtrJobLog',
  // ---- 系统管理 ----
  '系统管理': 'systemRoot',
  '用户管理': 'systemUser',
  '角色管理': 'systemRole',
  '菜单管理': 'systemMenu',
  '部门管理': 'systemDept',
  '岗位管理': 'systemPost',
  '字典管理': 'systemDict',
  '参数设置': 'systemConfig',
  '通知公告': 'systemNotice',
  '日志管理': 'systemLog',
  // ---- 系统监控 ----
  '系统监控': 'monitorRoot',
  '在线用户': 'monitorOnline',
  '定时任务': 'monitorJob',
  '数据监控': 'monitorDruid',
  '服务监控': 'monitorServer',
  '缓存监控': 'monitorCache',
  '缓存列表': 'monitorCacheList',
  '操作日志': 'monitorOperlog',
  '登录日志': 'monitorLogininfor',
  'Logger列表': 'monitorLoggerList',
  // ---- 系统工具 ----
  '系统工具': 'toolRoot',
  '表单构建': 'toolBuild',
  '代码生成': 'toolGen',
  '系统接口': 'toolSwagger',
  // ---- 业务域（线上库菜单，按需补登记） ----
  '接口测试': 'hrmRoot',
  'Web测试': 'hrmWeb',
  '桌面测试': 'hrmDesktop',
  '测试任务': 'hrmTask',
  '测试配置': 'hrmConfig',
  '工单管理': 'ticketRoot',
  '工单同步': 'ticketSync',
  '工单统计': 'ticketStats',
  '日志拉取': 'logPull',
  '拉取记录': 'pullRecord',
  '问题分析': 'issueAnalysis',
  '诊断配置': 'diagConfig',
  'AI分析': 'aiAnalysis',
  'AI Provider': 'aiProvider',
  'AI调用链': 'aiCallChain',
  '多维表格': 'bitable',
  'unidata': 'unidata',
  'Jenkins': 'jenkins',
  '存储管理': 'storage'
}
