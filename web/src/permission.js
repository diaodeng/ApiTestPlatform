import router from './router'
import { ElMessage } from 'element-plus'
import NProgress from 'nprogress'
import 'nprogress/nprogress.css'
import { getToken, get2FAPendingToken } from '@/utils/auth'
import { isHttp } from '@/utils/validate'
import { isRelogin } from '@/utils/request'
import useUserStore from '@/store/modules/user'
import useSettingsStore from '@/store/modules/settings'
import usePermissionStore from '@/store/modules/permission'
import { shouldAutoOauthLogin, markAutoRedirectDone } from '@/utils/oauthAutoLogin'
import { getOauthAuthUrl } from '@/api/oauth'

NProgress.configure({ showSpinner: false });

const whiteList = ['/login', '/register', '/about', '/verify2fa'];
// 三方登录回调页前缀：免登录放行（已登录时回调页内执行绑定逻辑）
const oauthCallbackPrefix = '/oauth/callback';

// 判断是否免登录白名单（含三方登录回调前缀）
function inWhiteList(path) {
  return whiteList.indexOf(path) !== -1 || path.startsWith(oauthCallbackPrefix);
}

// 飞书 webview 内未登录访问受限页时自动发起三方授权：
// 整页跳转飞书授权页（已授权过则静默带 code 回回调页），回跳目标随 state 暂存，
// 授权成功后回调页自动跳回原页面。发起前打防死循环标记，授权失败回落登录页不再自动发起。
function tryAutoOauthRedirect(to) {
  if (!shouldAutoOauthLogin()) {
    return false;
  }
  markAutoRedirectDone();
  // 原目标页随 state 暂存（主通道），sessionStorage 暂存兜底与登录页手动发起同一套
  const redirectTarget = to.fullPath && to.fullPath !== '/' ? to.fullPath : '';
  try {
    if (redirectTarget) {
      sessionStorage.setItem('oauth_pending_redirect', redirectTarget);
    }
  } catch (e) { /* 存储不可用时仅靠 state 通道 */ }
  getOauthAuthUrl('feishu', redirectTarget).then(res => {
    if (res.authUrl) {
      window.location.href = res.authUrl;
    } else {
      // 拿不到授权地址：回落登录页
      window.location.replace(`/login?redirect=${encodeURIComponent(redirectTarget || '/')}`);
    }
  }).catch(() => {
    // 渠道未启用/配置不完整等：回落登录页（标记已打，本会话不会再自动发起）
    window.location.replace(`/login?redirect=${encodeURIComponent(redirectTarget || '/')}`);
  });
  return true;
}

router.beforeEach((to, from, next) => {
  NProgress.start()
  // 持有二次认证中间态token：仅允许进入验证页，其余跳验证页重新走流程
  if (get2FAPendingToken() && to.path !== '/verify2fa') {
    next('/verify2fa')
    NProgress.done()
    return
  }
  if (getToken()) {
    to.meta.title && useSettingsStore().setTitle(to.meta.title)
    /* has token*/
    if (to.path === '/login') {
      next({ path: '/' })
      NProgress.done()
    } else if (inWhiteList(to.path)) {
      next()
    } else {
      if (useUserStore().roles.length === 0) {
        isRelogin.show = true
        // 判断当前用户是否已拉取完user_info信息
        useUserStore().getInfo().then(() => {
          isRelogin.show = false
          usePermissionStore().generateRoutes().then(accessRoutes => {
            // 根据roles权限生成可访问的路由表
            accessRoutes.forEach(route => {
              if (!isHttp(route.path)) {
                router.addRoute(route) // 动态添加可访问路由表
              }
            })
            next({ ...to, replace: true }) // hack方法 确保addRoutes已完成
          })
        }).catch(err => {
          useUserStore().logOut().then(() => {
            ElMessage.error(err)
            next({ path: '/' })
          })
        })
      } else {
        next()
      }
    }
  } else {
    // 没有token
    if (inWhiteList(to.path)) {
      // 在免登录白名单，直接进入
      next()
    } else if (tryAutoOauthRedirect(to)) {
      // 飞书 webview 内未登录：自动发起三方授权（本函数已处理跳转，守卫不再放行）
      NProgress.done()
    } else {
      next(`/login?redirect=${to.fullPath}`) // 否则全部重定向到登录页
      NProgress.done()
    }
  }
})

router.afterEach(() => {
  NProgress.done()
})
