<template>
  <view class="home-page">
    <!-- 固定顶部导航头：左菜单（面板清单）+ 标题 + 右头像（个人中心）。
         切换模块只换内容区与标题，头部不重建（与旧弹层覆盖式导航的区别） -->
    <page-header
      :title="activePanelLabel"
      :menu-items="menuItems"
      :user-name="userDisplay.name"
      :user-avatar="userDisplay.avatar"
      @menu-select="onMenuSelect"
      @avatar-click="goMine"
    />

    <!-- 内容区：各面板常驻挂载（首次激活才渲染），v-show 切换 -->
    <home-panel
      :active="activePanel === 'ticket'"
      variant="fill"
    >
      <panel-ticket ref="ticketRef" />
    </home-panel>

    <home-panel
      :active="activePanel === 'dashboard'"
      :refreshable="true"
      @refresh="onPanelRefresh"
    >
      <panel-dashboard ref="dashboardRef" />
    </home-panel>

    <home-panel
      :active="activePanel === 'ticketStats'"
      :refreshable="true"
      @refresh="onPanelRefresh"
    >
      <panel-ticket-stats ref="ticketStatsRef" />
    </home-panel>

    <home-panel
      :active="activePanel === 'job'"
      :refreshable="true"
      @refresh="onPanelRefresh"
      @scrolltolower="onPanelReachBottom"
    >
      <panel-job ref="jobRef" scope="sys" />
    </home-panel>

    <home-panel
      :active="activePanel === 'qtrjob'"
      :refreshable="true"
      @refresh="onPanelRefresh"
      @scrolltolower="onPanelReachBottom"
    >
      <panel-job ref="qtrJobRef" scope="qtr" />
    </home-panel>

    <home-panel
      :active="activePanel === 'syncops'"
    >
      <panel-syncops />
    </home-panel>

    <home-panel
      :active="activePanel === 'case'"
      :refreshable="true"
      @refresh="onPanelRefresh"
      @scrolltolower="onPanelReachBottom"
    >
      <panel-case ref="caseRef" :active="activePanel === 'case'" />
    </home-panel>

    <home-panel
      :active="activePanel === 'jenkins'"
      :refreshable="true"
      @refresh="onPanelRefresh"
    >
      <panel-jenkins ref="jenkinsRef" />
    </home-panel>

    <home-panel
      :active="activePanel === 'intranet'"
      :refreshable="true"
      @refresh="onPanelRefresh"
    >
      <panel-intranet ref="intranetRef" />
    </home-panel>

    <home-panel
      :active="activePanel === 'settings'"
    >
      <panel-settings ref="settingsRef" @switched="onServerSwitched" />
    </home-panel>
  </view>
</template>

<script setup>
/**
 * 宿主页（应用首页，登录后的唯一主界面）。
 * 架构（替代旧的「工单列表 + navigateTo 弹层覆盖」导航）：
 * - 顶部 page-header 固定不重建：左侧菜单按钮展开面板清单、中间标题随面板切换、
 *   右侧头像进个人中心；
 * - 内容区为各模块面板（components/home/panel-*.vue）：工单管理 / 首页 /
 *   工单统计 / 定时任务 / QTR任务 / 同步操作 / 用例执行 / 设置，
 *   v-show 原地切换，仅标题变化，头部菜单按钮与头像入口保持不变；
 * - 懒加载：面板首次激活时渲染并调用其 init() 拉取首屏数据，避免进入宿主页并发全量请求；
 *   已激活面板切换后保持挂载（v-show），切回不重新请求、不丢筛选状态；
 * - 默认页面：进入宿主页时读取用户设置的默认面板（sys_user_config app/default_page，
 *   云端优先本地缓存加速），落到对应面板；未设置时落在工单管理面板。
 * 交互约定：
 * - 定时任务 / QTR任务 / 用例执行面板由宿主 scroll-view 提供滚动与下拉刷新，
 *   刷新/触底事件转发给当前激活面板的 refresh()/loadMore()；
 * - 工单管理面板为 fill 形态（内部自带 scroll-view），滚动行为完全由面板自理；
 * - 设置面板切换服务成功（switched 事件）后宿主切回工单管理面板。
 */
import { ref, computed, nextTick } from 'vue'
import { onLoad, onShow, onPullDownRefresh } from '@dcloudio/uni-app'
import { isLoggedIn, getServerUrl, getUserInfo } from '../../utils/storage'
import { buildVisiblePanels } from '../../utils/home-panels'
import { loadRemoteDefaultPage } from '../../utils/default-page'
import { HOME_PANELS, ROUTE_MINE } from '../../constants'

/** 当前激活面板 key（默认工单管理，onShow 时按用户默认页面设置修正） */
const activePanel = ref('ticket')

/**
 * URL 参数指定的落地面板（onLoad 解析，首次 onShow bootstrap 时消费一次）。
 * 用于外部 reLaunch 定位：登录失效/退出登录统一落设置面板（服务选择是最基础页面）。
 */
let pendingPanel = ''

/** 上次 onShow 时的激活服务地址（服务变化检测；空值表示首次进入） */
let lastSeenServerUrl = ''

/** 面板组件引用（懒加载 init 用） */
const ticketRef = ref(null)
const dashboardRef = ref(null)
const ticketStatsRef = ref(null)
const jobRef = ref(null)
const qtrJobRef = ref(null)
const caseRef = ref(null)
const jenkinsRef = ref(null)
const intranetRef = ref(null)
const settingsRef = ref(null)

/** 面板组件引用映射：key → ref（lazyInit 按 key 取用；syncops 无数据初始化不注册） */
const panelRefs = {
  ticket: ticketRef,
  dashboard: dashboardRef,
  ticketStats: ticketStatsRef,
  job: jobRef,
  qtrjob: qtrJobRef,
  case: caseRef,
  jenkins: jenkinsRef,
  intranet: intranetRef,
  settings: settingsRef
}

/** 头部菜单项（按登录用户权限过滤的面板清单，onShow 时重建以响应登录/切服变化） */
const menuItems = ref([])

/** 头部头像展示信息（用户名首字符 + 头像图片 URL），props 传给 page-header */
const userDisplay = ref({ name: '', avatar: '' })

/**
 * 刷新头部头像展示信息（onShow/切换服务时调用）。
 * page-header 不再自己读 storage（computed 非响应式，登录/切服后不会重算，
 * 会一直显示首挂载时的值——历史问号问题根因）；由宿主在状态变化点主动刷新传入。
 * 头像 URL：后端 /getInfo 的 user.avatar 为 /profile/... 静态相对路径
 * （FastAPI StaticFiles 匿名可访问），拼当前服务基址即为完整图片地址。
 */
function refreshUserDisplay() {
  const info = getUserInfo()
  const name = info ? String(info.userName || info.username || '') : ''
  const base = getServerUrl()
  const avatar = info && info.avatar && base ? `${base}${info.avatar}` : ''
  userDisplay.value = { name, avatar }
}

/** 当前激活面板的中文名（头部标题） */
const activePanelLabel = computed(() => {
  const found = menuItems.value.find((item) => item.key === activePanel.value)
  return found ? found.label : '工单管理'
})

/** 初始化标记：首次 onShow 应用默认页面并初始化首个面板，后续 onShow 仅重建菜单 */
let bootstrapped = false

/**
 * 按 key 取当前激活面板的组件实例（存在 init/refresh/loadMore 能力时才返回）。
 * @param {string} key 面板 key
 * @returns {object|null} 面板实例
 */
function getPanelInstance(key) {
  const refGetter = panelRefs[key]
  const instance = refGetter && refGetter.value
  return instance || null
}

/**
 * 懒初始化面板：首次激活时调用面板 init()（若面板实现了该方法）。
 * @param {string} key 面板 key
 */
function lazyInitPanel(key) {
  const instance = getPanelInstance(key)
  if (instance && typeof instance.init === 'function') {
    instance.init()
  }
}

/**
 * 面板每次激活时的展示回调：调用面板 reload()（若实现）。
 * 目前仅设置面板需要（旧页面 onShow 每次刷新服务列表的语义）。
 * @param {string} key 面板 key
 */
function notifyPanelShow(key) {
  const instance = getPanelInstance(key)
  if (instance && typeof instance.reload === 'function') {
    instance.reload()
  }
}

/**
 * 切换面板：更新激活 key + 标题，等待懒挂载完成后再初始化数据。
 * 必须先 await nextTick：home-panel 首次激活时才渲染插槽内容，
 * 同步调用拿不到面板 ref，init 会落空（实测教训）。
 * @param {string} key 面板 key
 */
async function switchPanel(key) {
  if (activePanel.value === key) {
    notifyPanelShow(key)
    return
  }
  activePanel.value = key
  await nextTick()
  lazyInitPanel(key)
  notifyPanelShow(key)
}

/**
 * 头部菜单项点击：原地切换面板（替代旧 navigateTo 页面覆盖）。
 * @param {string} key 面板 key
 */
function onMenuSelect(key) {
  switchPanel(key)
}

/** 顶部头像点击：进个人中心（navigateTo 独立页面，可返回宿主页） */
function goMine() {
  uni.navigateTo({ url: ROUTE_MINE })
}

/**
 * 全面重置各面板数据（激活服务变化时调用）。
 * 面板常驻挂载（v-show），旧服务的筛选条件（含 moduleCodes 等抽屉条件）、
 * 列表数据、首屏加载标记都留在内存，不重置会串到新服务页面（数据串服务）。
 * 逐个调用已挂载面板的 resetForServerSwitch()（面板内部自驱动重新加载）：
 * - 工单面板：重置筛选 → 重新加载新服务的默认筛选配置（sys_user_config）→ 拉首屏；
 * - 用例/任务面板：重置筛选与列表 → 按新服务拉首屏；
 * - 未挂载过的面板无需处理（首次激活时 init 本来就会拉新服务数据）。
 */
function resetAllPanelsForServerSwitch() {
  Object.keys(panelRefs).forEach((key) => {
    const instance = getPanelInstance(key)
    if (instance && typeof instance.resetForServerSwitch === 'function') {
      instance.resetForServerSwitch()
    }
  })
}

/**
 * 设置面板切换服务成功：切回工单管理面板并全面重置各面板数据。
 * 菜单必须同步重建：未登录锁定态下免登录切换服务（目标服务凭证有效）也会走到这里，
 * 此时菜单还是锁定时的"仅设置"，不重建则左上角菜单缺失全部功能入口。
 */
function onServerSwitched() {
  menuItems.value = buildVisiblePanels()
  // 切服后用户与头像随服务变化，头部展示同步刷新
  refreshUserDisplay()
  switchPanel('ticket').then(() => {
    resetAllPanelsForServerSwitch()
  })
}

/**
 * scroll 形态面板的下拉刷新：转发给当前激活面板的 refresh()。
 * 刷新进行中的 refresher 状态由 home-panel 实例自治维护（事件携带 done 回调），
 * 宿主不持有任何刷新状态：面板未实现 refresh（如同步操作）时立即收尾。
 * 注意不能由宿主回写共享的 refresher-triggered 状态：各面板常驻挂载（v-show），
 * 共享状态翻转会广播到全部 scroll 面板的 refresherTriggered watch，隐藏面板
 * 也会重复 emit refresherrefresh，多实例事件在 App 端跨层异步下叠加成事件风暴
 * （真机整页卡死，实测 2026-10-10）。
 * @param {Function} done home-panel 传入的刷新收尾回调（调用后 refresher 收起）
 */
function onPanelRefresh(done) {
  const finish = () => {
    if (typeof done === 'function') done()
  }
  const instance = getPanelInstance(activePanel.value)
  if (!instance || typeof instance.refresh !== 'function') {
    finish()
    return
  }
  try {
    Promise.resolve(instance.refresh())
      .catch(() => {})
      .finally(finish)
  } catch (e) {
    // refresh() 同步抛错也必须收尾，否则 refresher 转圈卡住不收起
    finish()
  }
}

/**
 * scroll 形态面板的触底加载：转发给当前激活面板的 loadMore()。
 */
function onPanelReachBottom() {
  const instance = getPanelInstance(activePanel.value)
  if (instance && typeof instance.loadMore === 'function') {
    instance.loadMore()
  }
}

// 页面加载：解析 URL 参数指定的落地面板（仅接受已定义的面板 key，防注入随意值）
onLoad((options) => {
  const requested = options && String(options.panel || '').trim()
  if (requested && HOME_PANELS.some((item) => item.key === requested)) {
    pendingPanel = requested
  }
})

// 页面显示：未登录锁定设置面板（服务选择）；首次进入应用默认页面（或 URL 参数指定面板）
onShow(() => {
  if (!isLoggedIn()) {
    // 未登录：锁定设置面板（服务选择是最基础页面）。其余面板未登录时请求必然 401，
    // 不展示；菜单同步收敛为仅"设置"。不做 bootstrap（默认页面逻辑需请求后端），
    // 登录成功 reLaunch 宿主页后会走正常初始化。
    refreshUserDisplay()
    menuItems.value = [{ key: 'settings', label: '设置' }]
    activePanel.value = 'settings'
    // 时序要点：onShow 早于页面首次渲染，此时设置面板尚未挂载、组件引用为空；
    // 若直接调 switchPanel('settings') 会因 activePanel 已等于目标 key 走早退分支
    // （跳过 await nextTick），reload 拿不到实例被跳过 → 服务列表空白
    // （表现为"初始进入是一个没有服务的服务切换页"，点菜单再选设置后才出数据）。
    // 因此等渲染批次完成后再刷新面板数据；reload 为纯读本地存储、幂等无害，
    // 二次延迟补一拍兜底个别端渲染批次更晚的情况。
    nextTick(() => {
      notifyPanelShow('settings')
      setTimeout(() => notifyPanelShow('settings'), 80)
    })
    return
  }
  // 重建菜单（登录/切服后权限变化时自动生效）
  menuItems.value = buildVisiblePanels()
  // 刷新头部头像展示（登录成功快照更新/切服后用户与头像都可能变化）
  refreshUserDisplay()
  // 激活面板可能不在可见清单内（权限收缩/默认页无权限），回退到第一个可见面板
  if (!menuItems.value.some((item) => item.key === activePanel.value)) {
    activePanel.value = menuItems.value.length ? menuItems.value[0].key : 'ticket'
  }
  // 服务变化检测（兜底）：离开宿主页期间的激活服务变化也要重置面板数据。
  // 覆盖设置面板事件覆盖不到的路径：登录页切换/添加服务后登录成功、
  // 登录页取消登录恢复原服务、个人中心切换账号等。
  const currentUrl = getServerUrl()
  const serverChanged = lastSeenServerUrl !== '' && currentUrl !== lastSeenServerUrl
  lastSeenServerUrl = currentUrl
  if (bootstrapped) {
    if (serverChanged) {
      resetAllPanelsForServerSwitch()
    }
    return
  }
  bootstrapped = true
  // 首次进入：URL 参数指定的面板优先（如登录失效/退出登录落设置面板），
  // 未指定时云端读取默认页面设置（本地缓存加速），落到对应面板后懒初始化
  const requestedPanel = pendingPanel
  pendingPanel = ''
  if (requestedPanel && menuItems.value.some((item) => item.key === requestedPanel)) {
    activePanel.value = requestedPanel
    nextTick(() => lazyInitPanel(activePanel.value))
    return
  }
  loadRemoteDefaultPage().then((key) => {
    if (key && menuItems.value.some((item) => item.key === key)) {
      activePanel.value = key
    }
    nextTick(() => lazyInitPanel(activePanel.value))
  })
})

// 原生下拉刷新兜底（pages.json 未开全局下拉时不会触发，保留容错；
// onPanelRefresh 的 done 由 home-panel 事件链传入，此处无 refresher 状态可收）
onPullDownRefresh(() => {
  onPanelRefresh()
  setTimeout(() => uni.stopPullDownRefresh(), 600)
})
</script>

<style scoped>
.home-page {
  /* 宿主页纵向布局：头部固定高度，内容区占满剩余空间 */
  display: flex;
  flex-direction: column;
  height: 100vh;
  background-color: #f5f6fa;
  overflow: hidden;
}
/* page-header 下方的面板容器区域：由 home-panel 的 flex:1 撑满（样式在组件内） */
</style>
