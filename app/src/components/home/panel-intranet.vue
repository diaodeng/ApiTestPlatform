<template>
  <view class="intranet-page">
    <!-- 站点区：卡片网格，右上角新增入口 -->
    <view class="section-header">
      <text class="section-title">内网站点</text>
      <text v-if="canEdit" class="section-action" @click="goSiteEdit()">+ 新增站点</text>
    </view>
    <view v-if="sites.length" class="site-grid">
      <view
        v-for="site in sites"
        :key="site.siteId"
        class="site-card"
        @click="onOpenSite(site)"
        @longpress="onSiteLongPress(site)"
      >
        <view class="site-card-top">
          <text class="site-icon">{{ adapterIcon(site.adapter) }}</text>
          <view class="site-badges">
            <text v-if="site.ownerScope === 'shared'" class="site-shared">共享</text>
            <text v-if="site.sslIgnore" class="site-warn">⚠</text>
          </view>
        </view>
        <text class="site-name">{{ site.siteName }}</text>
        <text class="site-meta">{{ adapterLabel(site.adapter) }}{{ site.autoLogin && site.hasCredential ? ' · 自动登录' : ' · 手动登录' }}</text>
      </view>
    </view>
    <view v-else class="empty-block">
      <text class="empty-text">还没有内网站点{{ canEdit ? '，点右上角新增' : '，请联系管理员' }}</text>
    </view>

    <!-- 书签区：列表，长按出操作菜单 -->
    <view class="section-header">
      <text class="section-title">书签</text>
      <text v-if="canEdit" class="section-action" @click="goBookmarkEdit()">+ 新增书签</text>
    </view>
    <view v-if="bookmarks.length" class="bookmark-list">
      <view
        v-for="item in bookmarks"
        :key="item.bookmarkId"
        class="bookmark-item"
        @click="onOpenBookmark(item)"
        @longpress="onBookmarkLongPress(item)"
      >
        <text class="bookmark-icon">🔗</text>
        <view class="bookmark-info">
          <text class="bookmark-title">{{ item.title }}</text>
          <text class="bookmark-url">{{ item.url }}</text>
        </view>
        <text v-if="item.siteName" class="bookmark-site">{{ item.siteName }}</text>
      </view>
    </view>
    <view v-else class="empty-block">
      <text class="empty-text">还没有书签{{ canEdit ? '，点右上角新增' : '' }}</text>
    </view>

    <!-- 内嵌书签新增/编辑弹层：字段少，弹层比跳页更轻 -->
    <view v-if="bookmarkEditorVisible" class="bm-mask" @click="bookmarkEditorVisible = false">
      <view class="bm-dialog" @click.stop>
        <text class="bm-dialog-title">{{ bookmarkForm.bookmarkId ? '编辑书签' : '新增书签' }}</text>
        <view class="bm-field">
          <text class="bm-label">标题</text>
          <input v-model="bookmarkForm.title" class="bm-input" placeholder="书签名称" placeholder-class="bm-placeholder" />
        </view>
        <view class="bm-field">
          <text class="bm-label">地址</text>
          <input v-model="bookmarkForm.url" class="bm-input" placeholder="http(s):// 完整地址" placeholder-class="bm-placeholder" />
        </view>
        <view class="bm-field">
          <text class="bm-label">关联站点</text>
          <picker :range="sitePickerLabels" :value="bookmarkForm.siteIndex" @change="onSitePickerChange">
            <text class="bm-picker">{{ sitePickerLabels[bookmarkForm.siteIndex] || '不关联（纯外链）' }}</text>
          </picker>
        </view>
        <view class="bm-dialog-actions">
          <text class="bm-btn" @click="bookmarkEditorVisible = false">取消</text>
          <text class="bm-btn primary" @click="onSaveBookmark">保存</text>
        </view>
      </view>
    </view>
  </view>
</template>

<script setup>
/**
 * 内网工具箱面板（宿主页面板，懒加载 init() 拉取首屏）。
 * - 站点卡片：点击走完整打开流程（探测/SSL 提示/代登录/注入），长按编辑/删除；
 * - 书签列表：纯外链直接打开；关联站点时按站点流程打开（自动登录生效）；长按编辑/删除；
 * - 写操作按钮按 intranet:site:edit 权限显隐（后端二次鉴权兜底）。
 */
import { ref, computed, onUnmounted } from 'vue'
import { listSites, deleteSite, listBookmarks, saveBookmark, deleteBookmark } from '../../api/intranet'
import { openSite } from '../../utils/intranet-open'
import { hasPermi } from '../../utils/permission'

/** 站点列表 */
const sites = ref([])
/** 书签列表 */
const bookmarks = ref([])
/** 书签弹层显隐 */
const bookmarkEditorVisible = ref(false)
/** 书签表单（编辑时带 bookmarkId） */
const bookmarkForm = ref({ bookmarkId: '', title: '', url: '', siteIndex: 0 })

/** 是否有个人站点写权限（编辑/删除/新增入口显隐） */
const canEdit = computed(() => hasPermi('intranet:site:edit'))
/** 是否有共享站点维护权限（共享站点编辑/删除门槛，后端二次校验兜底） */
const canManageShared = computed(() => hasPermi('intranet:shared:edit'))

/**
 * 站点是否可编辑：个人站点看 site:edit；共享站点看 shared:edit。
 * @param {object} site 站点对象
 * @returns {boolean} 是否可编辑
 */
function canEditSite(site) {
  return site.ownerScope === 'shared' ? canManageShared.value : canEdit.value
}

/** 站点选择器标签（书签弹层关联站点用，首项为"不关联"） */
const sitePickerLabels = computed(() => ['不关联（纯外链）', ...sites.value.map((site) => site.siteName)])

// 适配器展示映射（图标 + 名称）
const ADAPTER_DISPLAY = {
  pve: { icon: '🖥', label: 'PVE' },
  dockge: { icon: '🐳', label: 'Dockge' },
  nginxui: { icon: '🌐', label: 'NginxUI' },
  generic: { icon: '📦', label: '通用' },
  none: { icon: '🔗', label: '浏览器' }
}

/**
 * 面板首屏初始化（宿主懒加载调用）。
 * @returns {Promise<void>}
 */
async function init() {
  await Promise.all([loadSites(), loadBookmarks()])
}

/** 拉取站点列表（失败 toast，保持已有数据） */
async function loadSites() {
  try {
    sites.value = (await listSites()) || []
  } catch (e) {
    uni.showToast({ title: e.message || '站点列表加载失败', icon: 'none' })
  }
}

/** 拉取书签列表（失败 toast） */
async function loadBookmarks() {
  try {
    bookmarks.value = (await listBookmarks()) || []
  } catch (e) {
    uni.showToast({ title: e.message || '书签加载失败', icon: 'none' })
  }
}

// 站点编辑页保存/删除后经全局事件通知刷新（面板常驻挂载，返回后不触发 onShow）
const onSiteChanged = () => {
  loadSites()
}
uni.$on('intranet-site-changed', onSiteChanged)
onUnmounted(() => {
  uni.$off('intranet-site-changed', onSiteChanged)
})

/** 宿主下拉刷新入口：站点与书签一并重载 */
function refresh() {
  return Promise.all([loadSites(), loadBookmarks()])
}

/**
 * 适配器图标。
 * @param {string} adapter 适配器编码
 * @returns {string} 图标字符
 */
function adapterIcon(adapter) {
  return (ADAPTER_DISPLAY[adapter] || ADAPTER_DISPLAY.none).icon
}

/**
 * 适配器中文名。
 * @param {string} adapter 适配器编码
 * @returns {string} 展示名
 */
function adapterLabel(adapter) {
  return (ADAPTER_DISPLAY[adapter] || ADAPTER_DISPLAY.none).label
}

/**
 * 打开站点：完整决策树（探测/SSL 提示/代登录/注入）在 intranet-open 内编排。
 * @param {object} site 站点对象
 */
function onOpenSite(site) {
  openSite(site)
}

/**
 * 打开书签：纯外链直接进容器页；关联站点按站点流程打开（可自动登录）。
 * @param {object} item 书签对象
 */
function onOpenBookmark(item) {
  if (!item.siteId) {
    // 纯外链书签：复用 openSite 的直开分支（无凭证无自动登录 → 直接打开）
    openSite({ siteId: '', siteName: item.title, siteUrl: item.url, autoLogin: false, hasCredential: false, sslIgnore: false })
    return
  }
  const site = sites.value.find((candidate) => candidate.siteId === item.siteId)
  if (site) {
    openSite(site)
  } else {
    // 站点已删除或未加载成功：降级直接打开书签地址
    openSite({ siteId: '', siteName: item.title, siteUrl: item.url, autoLogin: false, hasCredential: false, sslIgnore: false })
  }
}

/**
 * 站点长按菜单：编辑 / 删除（共享站点需共享维护权限，删除需二次确认）。
 * @param {object} site 站点对象
 */
function onSiteLongPress(site) {
  if (!canEditSite(site)) return
  uni.showActionSheet({
    itemList: ['编辑站点', '删除站点'],
    success: (res) => {
      if (res.tapIndex === 0) goSiteEdit(site)
      if (res.tapIndex === 1) confirmDeleteSite(site)
    }
  })
}

/**
 * 书签长按菜单：编辑 / 删除。
 * @param {object} item 书签对象
 */
function onBookmarkLongPress(item) {
  if (!canEdit.value) return
  uni.showActionSheet({
    itemList: ['编辑书签', '删除书签'],
    success: (res) => {
      if (res.tapIndex === 0) openBookmarkEditor(item)
      if (res.tapIndex === 1) confirmDeleteBookmark(item)
    }
  })
}

/**
 * 跳转站点编辑页（带 siteId 为编辑模式）。
 * @param {object} [site] 站点对象
 */
function goSiteEdit(site) {
  const query = site ? `?siteId=${site.siteId}` : ''
  uni.navigateTo({ url: `/pages/intranet/site-edit${query}` })
}

/**
 * 删除站点二次确认。
 * @param {object} site 站点对象
 */
function confirmDeleteSite(site) {
  uni.showModal({
    title: '删除站点',
    content: `确定删除「${site.siteName}」吗？关联的凭证将一并停用。`,
    success: async (res) => {
      if (!res.confirm) return
      try {
        await deleteSite(site.siteId)
        uni.showToast({ title: '已删除', icon: 'success' })
        loadSites()
        loadBookmarks()
      } catch (e) {
        uni.showToast({ title: e.message || '删除失败', icon: 'none' })
      }
    }
  })
}

/**
 * 打开书签弹层（新增或编辑预填）。
 * @param {object} [item] 书签对象
 */
function openBookmarkEditor(item) {
  const siteIndex = item && item.siteId ? sites.value.findIndex((site) => site.siteId === item.siteId) + 1 : 0
  bookmarkForm.value = {
    bookmarkId: item ? item.bookmarkId : '',
    title: item ? item.title : '',
    url: item ? item.url : '',
    siteIndex: siteIndex >= 0 ? siteIndex : 0
  }
  bookmarkEditorVisible.value = true
}

/** 新增书签入口（无参编辑） */
function goBookmarkEdit() {
  openBookmarkEditor()
}

/**
 * 关联站点选择器变化。
 * @param {object} event picker change 事件
 */
function onSitePickerChange(event) {
  bookmarkForm.value.siteIndex = Number(event.detail.value)
}

/** 保存书签（弹层提交） */
async function onSaveBookmark() {
  const form = bookmarkForm.value
  if (!form.title || !form.url) {
    uni.showToast({ title: '请填写标题和地址', icon: 'none' })
    return
  }
  const site = form.siteIndex > 0 ? sites.value[form.siteIndex - 1] : null
  try {
    await saveBookmark({
      bookmarkId: form.bookmarkId || undefined,
      title: form.title,
      url: form.url,
      siteId: site ? site.siteId : undefined
    })
    bookmarkEditorVisible.value = false
    uni.showToast({ title: '保存成功', icon: 'success' })
    loadBookmarks()
  } catch (e) {
    uni.showToast({ title: e.message || '保存失败', icon: 'none' })
  }
}

/**
 * 删除书签确认。
 * @param {object} item 书签对象
 */
function confirmDeleteBookmark(item) {
  uni.showModal({
    title: '删除书签',
    content: `确定删除「${item.title}」吗？`,
    success: async (res) => {
      if (!res.confirm) return
      try {
        await deleteBookmark(item.bookmarkId)
        uni.showToast({ title: '已删除', icon: 'success' })
        loadBookmarks()
      } catch (e) {
        uni.showToast({ title: e.message || '删除失败', icon: 'none' })
      }
    }
  })
}

// 暴露宿主懒加载入口与下拉刷新方法
defineExpose({ init, refresh, loadSites, loadBookmarks })
</script>

<style scoped>
.intranet-page {
  padding: 24rpx;
}

.section-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  margin: 16rpx 0 20rpx;
}

.section-title {
  font-size: 30rpx;
  font-weight: bold;
  color: #303133;
}

.section-action {
  font-size: 26rpx;
  color: #409eff;
  padding: 8rpx 16rpx;
}

.site-grid {
  display: flex;
  flex-wrap: wrap;
  gap: 20rpx;
}

.site-card {
  width: calc(50% - 10rpx);
  box-sizing: border-box;
  background-color: #ffffff;
  border-radius: 16rpx;
  padding: 24rpx;
  box-shadow: 0 2rpx 8rpx rgba(0, 0, 0, 0.04);
}

.site-card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
}

.site-icon {
  font-size: 44rpx;
}

.site-badges {
  display: flex;
  align-items: center;
  gap: 8rpx;
}

.site-shared {
  font-size: 20rpx;
  color: #409eff;
  border: 1rpx solid #409eff;
  border-radius: 6rpx;
  padding: 2rpx 8rpx;
}

.site-warn {
  font-size: 28rpx;
  color: #e6a23c;
}

.site-name {
  display: block;
  margin-top: 12rpx;
  font-size: 30rpx;
  color: #303133;
  font-weight: 500;
}

.site-meta {
  display: block;
  margin-top: 6rpx;
  font-size: 22rpx;
  color: #909399;
}

.bookmark-list {
  background-color: #ffffff;
  border-radius: 16rpx;
  overflow: hidden;
}

.bookmark-item {
  display: flex;
  align-items: center;
  padding: 22rpx 24rpx;
  border-bottom: 1rpx solid #f2f3f5;
}

.bookmark-item:last-child {
  border-bottom: none;
}

.bookmark-icon {
  font-size: 30rpx;
  margin-right: 16rpx;
}

.bookmark-info {
  flex: 1;
  overflow: hidden;
}

.bookmark-title {
  display: block;
  font-size: 28rpx;
  color: #303133;
}

.bookmark-url {
  display: block;
  margin-top: 4rpx;
  font-size: 22rpx;
  color: #909399;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.bookmark-site {
  margin-left: 12rpx;
  font-size: 22rpx;
  color: #409eff;
  flex-shrink: 0;
}

.empty-block {
  padding: 40rpx 0;
  text-align: center;
}

.empty-text {
  font-size: 26rpx;
  color: #909399;
}

.bm-mask {
  position: fixed;
  top: 0;
  left: 0;
  right: 0;
  bottom: 0;
  z-index: 998;
  background-color: rgba(0, 0, 0, 0.4);
  display: flex;
  align-items: center;
  justify-content: center;
}

.bm-dialog {
  width: 86%;
  background-color: #ffffff;
  border-radius: 16rpx;
  padding: 32rpx;
}

.bm-dialog-title {
  display: block;
  font-size: 32rpx;
  font-weight: bold;
  color: #303133;
  margin-bottom: 24rpx;
}

.bm-field {
  margin-bottom: 20rpx;
}

.bm-label {
  display: block;
  font-size: 24rpx;
  color: #606266;
  margin-bottom: 8rpx;
}

.bm-input {
  height: 72rpx;
  padding: 0 16rpx;
  border: 1rpx solid #dcdfe6;
  border-radius: 8rpx;
  font-size: 26rpx;
}

.bm-placeholder {
  color: #c0c4cc;
}

.bm-picker {
  display: block;
  height: 72rpx;
  line-height: 72rpx;
  padding: 0 16rpx;
  border: 1rpx solid #dcdfe6;
  border-radius: 8rpx;
  font-size: 26rpx;
  color: #303133;
}

.bm-dialog-actions {
  display: flex;
  justify-content: flex-end;
  gap: 24rpx;
  margin-top: 12rpx;
}

.bm-btn {
  padding: 12rpx 36rpx;
  font-size: 28rpx;
  color: #606266;
  border-radius: 8rpx;
  border: 1rpx solid #dcdfe6;
}

.bm-btn.primary {
  color: #ffffff;
  background-color: #409eff;
  border-color: #409eff;
}
</style>
