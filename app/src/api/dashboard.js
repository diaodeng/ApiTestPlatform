/**
 * 首页看板相关 API。
 * 后端接口：server/module_hrm/controller/common_controller.py（/hrm/common/countInfo），
 * 与 web 端首页（views/dashboard + components/hrm/common/echarts.vue）同一数据源。
 */
import { get } from '../utils/request'

/**
 * 查询首页统计数据：项目/模块/套件/用例总数 + 近12日用例执行趋势。
 * 接口无额外权限注解（仅登录校验），统计范围为全库（web 首页同口径）。
 * @returns {Promise<object>} data: {
 *   projectCount: 项目总数,
 *   moduleCount: 模块总数,
 *   suiteCount: 套件总数,
 *   caseCount: 用例总数,
 *   total: {
 *     pass: number[12],    // 近12天每日成功用例数（旧→新）
 *     fail: number[12],    // 近12天每日失败用例数（旧→新）
 *     percent: number[12]  // 近12天每日通过率（百分数值，如 90.55，旧→新）
 *   }
 * }
 */
export function getCountInfo() {
  return get('/hrm/common/countInfo')
}
