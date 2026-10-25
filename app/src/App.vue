<script>
/**
 * 应用根组件。
 * 启动分发逻辑（onLaunch）：
 * 1. 已登录 → 宿主页 pages/index/index（pages.json 首页，进入后按用户默认页面设置落面板）
 * 2. 未设置服务器地址或未登录 → 宿主页设置面板（服务选择是最基础页面：可添加/切换
 *    服务或去登录；宿主在未登录态会锁定只显示设置面板，其余面板请求必然 401 不展示）
 *
 * 全局日志兜底：
 * - onError：捕获页面/组件内未处理 JS 异常，写入运行日志（个人中心「运行日志」可查）；
 * - onUnhandledRejection：捕获未处理的 Promise 拒绝，同样落日志；
 * - onHide：切后台时强制落盘一次，避免最后一批日志丢失。
 */
import { getServerUrl, isLoggedIn } from './utils/storage'
import { ROUTE_HOME_PANEL_SETTINGS } from './constants'
import { logInfo, logError, logDebug, flushLogger } from './utils/logger'

export default {
  onLaunch: function () {
    logDebug('app', '启动', { hasServer: !!getServerUrl(), loggedIn: isLoggedIn() })
    logInfo('app', '应用启动', { hasServer: !!getServerUrl(), loggedIn: isLoggedIn() })
    if (!getServerUrl() || !isLoggedIn()) {
      // 未登录：落设置面板而非登录页，不再强制登录某个服务
      uni.reLaunch({ url: ROUTE_HOME_PANEL_SETTINGS })
    }
  },
  onShow: function () {},
  onHide: function () {
    // 切后台时把内存中攒着的待落盘日志写入文件，防止进程被回收丢日志
    flushLogger()
  },
  /**
   * 全局 JS 异常兜底：页面/组件内未被捕获的错误都会进入这里。
   * 记录错误堆栈到运行日志，供"个人中心 → 运行日志"查看（白屏/无响应时定位问题）。
   * @param {Error|string} error 抛出的错误对象或错误文本
   */
  onError: function (error) {
    logError('vue', '未捕获异常', error)
  },
  /**
   * 全局未处理 Promise 拒绝兜底：记录拒绝原因到运行日志。
   * @param {object} params { reason: 拒绝原因, promise: 被拒绝的 Promise 实例 }
   */
  onUnhandledRejection: function ({ reason } = {}) {
    logError('vue', '未处理的 Promise 拒绝', reason)
  },
}
</script>

<style>
/* 全局公共样式 */
page {
  background-color: #f5f6fa;
  font-size: 28rpx;
  color: #303133;
}
</style>
