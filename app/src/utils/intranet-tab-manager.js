/**
 * 内网工具箱多 Tab 管理器（plus.webview 原生实例池，仅 App 端生效）。
 *
 * 设计要点（详见 wiki/features/intranet-toolbox.md）：
 * - 一个容器页 + plus.webview.create 原生实例池：每个 Tab 是独立原生 WebView，
 *   切换显示/隐藏实例，切换零重载，页面状态/滚动位置/JS 状态全保留；
 * - Tab 数据（tabs 数组）为模块级单例：跨容器页实例共享，离开工具箱再回来不丢状态；
 * - 上限 MAX_TABS 个，超出按 LRU 自动关闭最久未激活的 Tab；
 * - 子 webview 定位在容器页悬浮栏下方（top = 状态栏 + 44px），悬浮栏由容器页渲染；
 * - Tab 切换弹层显示期间隐藏当前 webview（原生子视图盖住 uni 页面内容，
 *   隐藏后弹层才能正常交互），选择/关闭后恢复显示。
 */

import { logInfo } from './logger'

// Tab 上限：超出后 LRU 回收（重页面如 PVE 控制台内存占用高，须限制数量）
const MAX_TABS = 9
// 加载看门狗超时：创建 Tab 后超过该时长仍未 loaded 视为加载失败（内网不可达/证书被拒）
const TAB_LOAD_TIMEOUT_MS = 15000
// 悬浮栏高度换算：与容器页样式 88rpx 保持一致（rpx 随屏宽换算，不能用固定 px）
export const TOOLBAR_HEIGHT_RPX = 88

/**
 * 取悬浮栏实际高度（px）：88rpx 按当前屏宽换算，保证子 webview top 与工具栏底边对齐。
 * @returns {number} 工具栏高度 px
 */
export function getToolbarHeight() {
  try {
    return uni.upx2px(TOOLBAR_HEIGHT_RPX)
  } catch (e) {
    return 44
  }
}

/** 模块级 Tab 池：{ id, siteId, url, title, webview, lastActiveAt } */
const tabs = []
/** Tab 自增序号（作为 webview id 的一部分，保证唯一） */
let tabSeq = 1
/** 当前激活 Tab id */
let activeTabId = ''

/**
 * 是否为 App 端（plus 可用）。
 * @returns {boolean} App 端返回 true（条件编译，H5/小程序恒 false）
 */
export function isAppPlus() {
  // #ifdef APP-PLUS
  return typeof plus !== 'undefined'
  // #endif
  // #ifndef APP-PLUS
  return false
  // #endif
}

/**
 * 取状态栏高度（悬浮栏 top 偏移用；非 App 端返回 0）。
 * @returns {number} 状态栏高度 px
 */
export function getStatusBarHeight() {
  try {
    return uni.getSystemInfoSync().statusBarHeight || 0
  } catch (e) {
    return 0
  }
}

/**
 * 取当前全部 Tab 的展示信息（弹层列表渲染用）。
 * @returns {Array<{id,url,title,active}>} Tab 信息列表
 */
export function listTabs() {
  return tabs.map((tab) => ({
    id: tab.id,
    url: tab.url,
    title: tab.title || tab.url,
    active: tab.id === activeTabId
  }))
}

/**
 * 取当前激活 Tab。
 * @returns {object|null} 激活 Tab 或 null（无 Tab）
 */
export function getActiveTab() {
  return tabs.find((tab) => tab.id === activeTabId) || null
}

/**
 * 取当前激活 Tab id（容器页角标渲染用）。
 * @returns {string} 激活 Tab id，空串表示无
 */
export function getActiveTabId() {
  return activeTabId
}

/**
 * 创建并显示一个新 Tab（Tab 数达上限时先 LRU 关闭最久未激活的）。
 * 注意：必须在容器页 onReady 之后调用——onLoad 阶段页面原生视图尚未就绪，
 * 此时 append 子 webview 会挂错宿主/层级，表现为"内容加载了但整页空白"。
 * @param {string} url 目标地址
 * @param {object} [options] 可选项：siteId 关联站点ID；onTitle 更新标题回调；
 *   onFirstLoaded 首次加载完成回调；onLoadWatchdog 加载超时回调；onClosed Tab关闭回调
 * @returns {{id:string}|null} 新 Tab 信息；非 App 端返回 null（调用方降级单 web-view）
 */
export function createTab(url, options = {}) {
  if (!isAppPlus()) return null
  // 超上限 LRU 回收：关闭 lastActiveAt 最小的非激活 Tab
  if (tabs.length >= MAX_TABS) {
    const candidates = tabs.filter((tab) => tab.id !== activeTabId).sort((a, b) => a.lastActiveAt - b.lastActiveAt)
    if (candidates.length) closeTab(candidates[0].id)
    else closeTab(tabs[0].id) // 全部都是激活态（异常场景）：关最老的兜底
  }

  const statusHeight = getStatusBarHeight()
  const styles = {
    top: statusHeight + getToolbarHeight(),
    bottom: 0,
    // 不透明背景：transparent 在部分机型上会导致子视图内容透出父页面背景
    background: '#FFFFFF'
  }
  const id = `intranet_tab_${tabSeq++}`
  const wv = plus.webview.create(url, id, styles)
  // 首次 loaded 标记：代登录注入在首次加载完成后执行一次（注入脚本自带 location.reload 生效）；
  // 同时作为加载看门狗的完成标记
  let firstLoadedFired = false

  // 加载看门狗：超时仍未 loaded（Tab 还在池中）时回调，提示加载失败的可能原因
  if (typeof options.onLoadWatchdog === 'function') {
    setTimeout(() => {
      const tab = tabs.find((item) => item.id === id)
      if (tab && !firstLoadedFired) options.onLoadWatchdog(id)
    }, TAB_LOAD_TIMEOUT_MS)
  }

  // loaded 事件：首次触发回调 onFirstLoaded（注入时机），并刷新标题（弹层列表保持准确）
  wv.addEventListener('loaded', () => {
    const tab = tabs.find((item) => item.id === id)
    if (!tab) return
    if (!firstLoadedFired) {
      firstLoadedFired = true
      if (typeof options.onFirstLoaded === 'function') options.onFirstLoaded(id)
    }
    if (typeof options.onTitle === 'function') {
      try {
        const title = wv.getTitle()
        if (title && title !== tab.title) {
          tab.title = title
          options.onTitle(id, title)
        }
      } catch (e) {
        // getTitle 失败不影响主流程，保留原标题
      }
    }
  })
  // closed 事件：用户在 webview 内部关闭（如调用 JS close）时同步池状态
  wv.addEventListener('closed', () => {
    removeTabRecord(id)
    if (typeof options.onClosed === 'function') options.onClosed(id)
  })

  const tab = { id, siteId: options.siteId || '', url, title: url, webview: wv, lastActiveAt: Date.now() }
  tabs.push(tab)
  // 挂载宿主取当前页面栈末页的原生 webview（uni-app vue3 关键修正）：
  // plus.webview.currentWebview() 在 vue3 页面上下文返回的是隐藏的 __uniapp__service 服务层，
  // 挂上去的子视图永远不可见（内容加载、JS 执行都正常，但渲染进隐形窗口 → 整页空白）。
  // 正确宿主 = getCurrentPages() 末页的 $getAppWebview()；取不到时兜底 currentWebview。
  let parent = null
  try {
    const pages = getCurrentPages()
    const currentPage = pages[pages.length - 1]
    parent = currentPage && typeof currentPage.$getAppWebview === 'function' ? currentPage.$getAppWebview() : null
  } catch (e) {
    parent = null
  }
  if (!parent) parent = plus.webview.currentWebview()
  parent.append(wv)
  switchTab(id)
  logInfo('[intranet-tab]', `Tab已创建并显示: id=${id}，parent=${parent.id}，top=${styles.top}，url=${url}`)
  return { id }
}

/**
 * 切换显示指定 Tab（隐藏其余 Tab，切换零重载）。
 * @param {string} id 目标 Tab id
 */
export function switchTab(id) {
  const target = tabs.find((tab) => tab.id === id)
  if (!target) return
  target.lastActiveAt = Date.now()
  tabs.forEach((tab) => {
    if (tab.id !== id && tab.webview) {
      try {
        tab.webview.hide()
      } catch (e) {
        // 已关闭的 webview hide 报错可忽略
      }
    }
  })
  try {
    target.webview.show()
  } catch (e) {
    return
  }
  activeTabId = id
}

/**
 * 隐藏当前激活 Tab（弹层显示期间调用，露出 uni 页面弹层）。
 */
export function hideActiveTab() {
  const active = getActiveTab()
  if (active && active.webview) {
    try {
      active.webview.hide()
    } catch (e) {
      // 忽略
    }
  }
}

/**
 * 重新显示当前激活 Tab（弹层关闭后调用）。
 */
export function showActiveTab() {
  const active = getActiveTab()
  if (active && active.webview) {
    try {
      active.webview.show()
    } catch (e) {
      // 忽略
    }
  }
}

/**
 * 激活 Tab 后退一页（返回键优先走 webview 历史）。
 * 关键健壮性：canBack 回调在页面加载失败等场景可能永不触发，
 * 必须带超时兜底，否则返回键被 onBackPress 拦截后整页卡死（只能重启 App）。
 * @returns {Promise<boolean>} 是否执行了后退（false = 无历史可退或回调超时）
 */
export function backActiveTab() {
  return new Promise((resolve) => {
    const active = getActiveTab()
    if (!active || !active.webview) return resolve(false)
    let settled = false
    const finish = (value) => {
      if (!settled) {
        settled = true
        resolve(value)
      }
    }
    try {
      active.webview.canBack((event) => finish(!!(event && event.canBack)))
      // 回调超时兜底：1.2 秒未触发按"无历史"处理，保证返回键永远有出路
      setTimeout(() => finish(false), 1200)
    } catch (e) {
      finish(false)
    }
  })
}

/**
 * 激活 Tab 刷新（下拉/按钮触发）。
 */
export function reloadActiveTab() {
  const active = getActiveTab()
  if (active && active.webview) {
    try {
      active.webview.reload()
    } catch (e) {
      // 忽略
    }
  }
}

/**
 * 关闭指定 Tab（销毁原生 webview 实例并同步池状态）。
 * @param {string} id 目标 Tab id
 */
export function closeTab(id) {
  const tab = tabs.find((item) => item.id === id)
  if (!tab) return
  if (tab.webview) {
    try {
      tab.webview.close('none')
    } catch (e) {
      // close 事件会再触发 removeTabRecord，这里容错
    }
  }
  removeTabRecord(id)
  // 关闭的是激活 Tab：激活切换到最新一个（保持容器不为空白）
  if (activeTabId === id) {
    activeTabId = ''
    const latest = tabs.length ? tabs[tabs.length - 1] : null
    if (latest) switchTab(latest.id)
  }
}

/**
 * 清空全部 Tab（离开工具箱/页面卸载时由调用方决定是否调用）。
 */
export function closeAllTabs() {
  const ids = tabs.map((tab) => tab.id)
  ids.forEach((id) => closeTab(id))
}

/**
 * 在指定 Tab 的 webview 内执行 JS（代登录票据注入入口）。
 * @param {string} id Tab id
 * @param {string} jsCode JS 代码字符串
 * @returns {boolean} 是否执行成功
 */
export function evalTabJs(id, jsCode) {
  const tab = tabs.find((item) => item.id === id)
  if (!tab || !tab.webview) return false
  try {
    tab.webview.evalJS(jsCode)
    return true
  } catch (e) {
    return false
  }
}

/**
 * 从池中移除 Tab 记录（不销毁 webview，供 closed 事件同步用）。
 * @param {string} id Tab id
 */
function removeTabRecord(id) {
  const index = tabs.findIndex((item) => item.id === id)
  if (index >= 0) tabs.splice(index, 1)
}

/**
 * 构造代登录注入 JS：cookie/localStorage 注入 + 一次 reload 让站点脚本读取会话。
 * PVE 票据按其前端同款规则 encodeURIComponent 写入 cookie；票据值不进任何日志。
 * @param {{type:'cookie'|'localStorage', items:Array<{key,value}>}} inject 注入契约
 * @returns {string} 可 evalJS 的 JS 代码字符串
 */
export function buildInjectJs(inject) {
  if (!inject || !Array.isArray(inject.items) || !inject.items.length) return ''
  const statements = inject.items.map((item) => {
    const key = String(item.key || '').replace(/["';]/g, '')
    const value = String(item.value || '')
    if (inject.type === 'cookie') {
      return `try{document.cookie="${key}="+encodeURIComponent(${JSON.stringify(value)})+"; path=/";}catch(e){}`
    }
    return `try{localStorage.setItem(${JSON.stringify(key)},${JSON.stringify(value)});}catch(e){}`
  })
  // 注入后统一 reload 一次：保证站点初始化脚本读到会话（cookie 对已加载页面同样需要刷新生效）
  statements.push('try{location.reload();}catch(e){}')
  return statements.join('')
}
