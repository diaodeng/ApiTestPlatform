<script>
/**
 * 应用根组件。
 * 启动分发逻辑（onLaunch）：
 * 1. 未设置服务器地址 → 登录页（登录页内含地址设置）
 * 2. 已设置地址但未登录 → 登录页
 * 3. 已登录 → 工单列表页（首页）
 * pages.json 首页即 pages/ticket/list，故已登录场景无需跳转。
 */
import { getServerUrl, isLoggedIn } from './utils/storage'
import { ROUTE_LOGIN } from './constants'

export default {
  onLaunch: function () {
    console.log('[app] 启动', { hasServer: !!getServerUrl(), loggedIn: isLoggedIn() })
    if (!getServerUrl() || !isLoggedIn()) {
      uni.reLaunch({ url: ROUTE_LOGIN })
    }
  },
  onShow: function () {},
  onHide: function () {},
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
