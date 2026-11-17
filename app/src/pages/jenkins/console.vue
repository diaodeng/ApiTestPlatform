<template>
  <view class="console-page">
    <!-- 头部信息条：实例/Job/构建号 + 状态标签 + 自动滚动开关 -->
    <view class="console-head">
      <view class="head-row">
        <!-- 上/下一条构建：图标按钮，切换该 Job 相邻构建的日志（基于最近构建号列表） -->
        <view class="nav-icon" :class="{ disabled: !hasPrevBuild }" @click="goPrevBuild">
          <text class="nav-icon-text">◀</text>
        </view>
        <text class="head-title">{{ jobName }} #{{ buildNumber }}</text>
        <view class="nav-icon" :class="{ disabled: !hasNextBuild }" @click="goNextBuild">
          <text class="nav-icon-text">▶</text>
        </view>
        <view class="status-tag" :class="`tag-${stateColor}`">
          <text>{{ stateLabel }}</text>
        </view>
      </view>
      <view class="head-row meta-row">
        <text class="head-meta">{{ instanceName }} · 增量拉取 · {{ totalChars }} 字</text>
        <view class="head-switch" @click="autoScroll = !autoScroll">
          <text class="switch-label">{{ autoScroll ? '自动滚动 开' : '自动滚动 关' }}</text>
        </view>
      </view>
      <view class="head-row meta-row">
        <text class="head-meta">状态：{{ stateLabel }}{{ followTip }}</text>
        <!-- 构建参数折叠开关 -->
        <text class="head-action" @click="paramsVisible = !paramsVisible">
          {{ paramsVisible ? '收起参数' : (buildParams.length ? `参数(${buildParams.length})` : '参数') }}
        </text>
        <text class="head-action" @click="togglePolling">{{ polling ? '暂停' : '继续' }}</text>
      </view>
      <!-- 历史构建参数：可折叠键值对，长按可选复制 -->
      <view v-if="paramsVisible" class="params-box">
        <view v-for="param in buildParams" :key="param.name" class="param-row">
          <text class="param-name" selectable user-select>{{ param.name }}</text>
          <text class="param-value" selectable user-select>{{ param.value }}</text>
        </view>
        <text v-if="buildParams.length === 0" class="param-empty">该构建无触发参数（或为无参任务）</text>
      </view>
    </view>

    <!-- 日志内容：scroll-view 供滚动到底自动续读，纵向文本可长按选择复制 -->
    <scroll-view
      class="console-scroll"
      :scroll-top="scrollTop"
      :scroll-anchoring="true"
      scroll-y
      @scrolltolower="onReachBottom"
    >
      <text class="console-text" selectable user-select>{{ displayText || '暂无日志输出' }}</text>
      <view v-if="loadingMore" class="tail-box">
        <text class="tail-text">加载中...</text>
      </view>
      <view v-else-if="hasMoreHistory" class="tail-box" @click="loadOlder">
        <text class="tail-action">上拉/点击加载更早日志</text>
      </view>
      <view v-else class="tail-box">
        <text class="tail-text">{{ atTail ? '已到日志末尾' : '已加载全部已产生日志' }}</text>
      </view>
    </scroll-view>
  </view>
</template>

<script setup>
/**
 * Jenkins 构建控制台日志页（独立页面栈，从构建面板/构建历史跳入）。
 * 数据链路：后端 /jenkins/.../console 是 Jenkins progressiveText 的代理——
 * - 首次进入从 start=0 拉取（后端已清洗 ANSI 与敏感噪音，单次有上限）；
 * - 之后以返回的 offset 续拉增量；构建中每 3 秒轮询一次，结束后停止；
 * - 构建仍在运行且已读到末尾（offset 持平、moreData=false）时保持轮询等待新内容。
 * 资源保护：页面隐藏（onHide）与卸载（onUnload）时立即停止轮询；
 * 全量文本超过展示上限时提示改用网页端查看（超长构建日志的兜底）。
 * 权限：jenkins:console:list（无权限由服务端提示）。
 */
import { ref, computed, nextTick } from 'vue'
import { onLoad, onUnload, onHide } from '@dcloudio/uni-app'
import { getConsole, getBuildStatus, listBuilds } from '../../api/jenkins'

/** 路由参数（onLoad 解析） */
const bindingId = ref(null)
const instanceName = ref('')
const jobName = ref('')
const buildNumber = ref(null)

/** 日志状态 */
const displayText = ref('')
const offset = ref(0)
const totalChars = ref(0)
const building = ref(false)
const result = ref(null)

/** 历史构建参数（构建状态接口返回；密码参数后端已掩码） */
const buildParams = ref([])
const paramsVisible = ref(false)
/** 该 Job 最近构建号列表（用于上/下一条切换，最多 50 条） */
const siblingNumbers = ref([])
/** 相邻构建存在性（模板按钮禁用态） */
const hasPrevBuild = computed(() => {
  const idx = siblingNumbers.value.indexOf(buildNumber.value)
  return idx >= 0 && idx < siblingNumbers.value.length - 1
})
const hasNextBuild = computed(() => {
  const idx = siblingNumbers.value.indexOf(buildNumber.value)
  return idx > 0
})

/** 轮询与加载状态 */
const polling = ref(true)
const loadingMore = ref(false)
const atTail = ref(true)
/** 历史部分是否还有更早内容（首屏超长被截断时） */
const hasMoreHistory = ref(false)

/** 自动滚动开关（用户上滑回看历史时关闭） */
const autoScroll = ref(true)
const scrollTop = ref(0)

/** 轮询定时器句柄 */
let pollTimer = null

/** 展示文本上限（字符）：超限后不再追加新内容，提示改用网页端 */
const DISPLAY_LIMIT = 500_000

/** 状态标签：构建中 / 结果 / 未知 */
const stateLabel = computed(() => {
  if (building.value) return '构建中'
  const value = result.value
  if (value === 'SUCCESS') return '成功'
  if (value === 'FAILURE') return '失败'
  if (value === 'ABORTED') return '已中止'
  if (value === 'UNSTABLE') return '不稳定'
  return value || '未知'
})

/** 状态配色（与面板 tag-* 样式一致） */
const stateColor = computed(() => {
  const label = stateLabel.value
  if (label === '构建中') return 'warning'
  if (label === '成功') return 'success'
  if (label === '失败' || label === '已中止') return 'danger'
  return 'info'
})

/** 底部跟随提示（截断/上限说明） */
const followTip = computed(() => {
  if (hasMoreHistory.value) return '（首屏已截断，可向上加载更早日志）'
  if (displayText.value.length >= DISPLAY_LIMIT) return '（日志超长，完整内容请用网页端查看）'
  return ''
})

/** 是否还有历史可加载（截断标记由后端 truncated 提供，此处由首屏长度推断） */
function markHistoryState(firstChunkTruncated) {
  hasMoreHistory.value = Boolean(firstChunkTruncated) && displayText.value.length < DISPLAY_LIMIT
}

/**
 * 拉取一次日志（增量）。
 * @param {boolean} [append] true=追加显示（轮询续读），false=重置页面（首次进入/刷新）
 */
async function fetchConsole({ append = false } = {}) {
  if (loadingMore.value) return
  loadingMore.value = true
  try {
    const res = await getConsole(bindingId.value, jobName.value, buildNumber.value, append ? offset.value : 0)
    const data = res.data || {}
    if (!append) {
      displayText.value = ''
      offset.value = 0
      totalChars.value = 0
    }
    const chunk = String(data.text || '')
    if (chunk) {
      displayText.value += chunk
      totalChars.value += chunk.length
      if (displayText.value.length >= DISPLAY_LIMIT) {
        // 超长保护：停止追加，避免移动端渲染卡死
        displayText.value = displayText.value.slice(0, DISPLAY_LIMIT)
        stopPolling()
      }
    }
    offset.value = Number(data.offset || offset.value || 0)
    building.value = Boolean(data.building)
    result.value = data.result || null
    // moreData=false 且 offset 持平说明已读到当前末尾
    atTail.value = !data.moreData
    if (append === false) markHistoryState(data.truncated)
    if (autoScroll.value) scrollToEnd()
    // 构建已结束且没有更多数据：停止轮询
    if (!building.value && !data.moreData) stopPolling()
  } catch (error) {
    // 请求封装已 toast；失败时暂停轮询，由用户点"继续"恢复
    stopPolling()
  } finally {
    loadingMore.value = false
  }
}

/** 滚动到底部（跟随最新输出） */
function scrollToEnd() {
  nextTick(() => {
    scrollTop.value = displayText.value.length * 24
  })
}

/** 启动轮询（3 秒间隔增量拉取） */
function startPolling() {
  if (pollTimer) return
  polling.value = true
  pollTimer = setTimeout(async function tick() {
    await fetchConsole({ append: true })
    if (polling.value) pollTimer = setTimeout(tick, 3000)
  }, 0)
}

/** 停止轮询（暂停/页面隐藏/构建结束/超长保护时调用） */
function stopPolling() {
  polling.value = false
  if (pollTimer) {
    clearTimeout(pollTimer)
    pollTimer = null
  }
}

/**
 * 拉取本次构建的触发参数（含密码掩码），失败静默（参数区展示空态即可）。
 */
async function fetchParams() {
  try {
    const res = await getBuildStatus(bindingId.value, jobName.value, buildNumber.value)
    const data = res.data || {}
    buildParams.value = Array.isArray(data.parameters) ? data.parameters : []
  } catch (error) {
    buildParams.value = []
  }
}

/**
 * 拉取该 Job 最近构建号列表（上/下一条切换的依据；取 50 条足够日常回看）。
 * 当前构建号可能不在列表（更早的历史构建），此时上/下一条退化为 ±1 兜底。
 */
async function fetchSiblingBuilds() {
  try {
    const res = await listBuilds(bindingId.value, jobName.value, 50)
    const data = res.data || {}
    const numbers = (data.builds || []).map((b) => Number(b.number)).filter((n) => n > 0)
    numbers.sort((a, b) => b - a)
    if (!numbers.includes(buildNumber.value)) {
      numbers.push(buildNumber.value)
      numbers.sort((a, b) => b - a)
    }
    siblingNumbers.value = numbers
  } catch (error) {
    siblingNumbers.value = [buildNumber.value]
  }
}

/** 上/下一条构建的相邻构建号（列表缺失时退化为 ±1） */
function adjacentBuildNumber(offset) {
  const idx = siblingNumbers.value.indexOf(buildNumber.value)
  if (idx < 0) return buildNumber.value + offset
  const target = siblingNumbers.value[idx + offset]
  return target || buildNumber.value + offset
}

/** 切换到上一条（更早的）构建日志 */
function goPrevBuild() {
  if (!hasPrevBuild.value) return
  switchBuild(adjacentBuildNumber(1))
}

/** 切换到下一条（更新的）构建日志 */
function goNextBuild() {
  if (!hasNextBuild.value) return
  switchBuild(adjacentBuildNumber(-1))
}

/**
 * 切换构建号：重置日志状态重新拉取，并刷新参数与导航栏标题；
 * 切换前停掉当前轮询，拉取完成后按构建状态决定是否重启。
 */
function switchBuild(number) {
  if (number === buildNumber.value) return
  stopPolling()
  buildNumber.value = Number(number)
  displayText.value = ''
  offset.value = 0
  totalChars.value = 0
  atTail.value = true
  hasMoreHistory.value = false
  loadingMore.value = false
  uni.setNavigationBarTitle({ title: `${jobName.value} #${buildNumber.value}` })
  fetchConsole({ append: false }).then(() => {
    if (building.value) startPolling()
  })
  fetchParams()
  fetchSiblingBuilds()
}

/** 用户手动切换轮询状态 */
function togglePolling() {
  if (polling.value) {
    stopPolling()
  } else {
    startPolling()
  }
}

/** 触底：读到末尾且构建进行中 → 立即拉一次增量；有历史截断 → 提示已无法上翻（增量协议只向后） */
function onReachBottom() {
  if (hasMoreHistory.value) {
    // 增量协议只支持向后拉取，历史补读不做（避免内存膨胀），明确提示
    return
  }
  if (building.value && atTail.value) {
    fetchConsole({ append: true })
  }
}

/** 页面加载：解析参数并首屏拉取、启动轮询 */
onLoad((options) => {
  bindingId.value = options.bindingId
  instanceName.value = decodeURIComponent(options.instanceName || '')
  jobName.value = decodeURIComponent(options.jobName || '')
  buildNumber.value = Number(options.buildNumber || 0)
  uni.setNavigationBarTitle({ title: `${jobName.value} #${buildNumber.value}` })
  fetchConsole({ append: false }).then(() => {
    if (building.value) startPolling()
  })
  fetchParams()
  fetchSiblingBuilds()
})

// 页面隐藏/卸载：立即停止轮询（离开日志页不占用轮询资源）
onHide(() => stopPolling())
onUnload(() => stopPolling())
</script>

<style scoped>
.console-page {
  display: flex;
  flex-direction: column;
  height: 100vh;
  background-color: #1e1e28;
}
.console-head {
  padding: 20rpx 24rpx;
  background-color: #2a2a35;
}
/* 上/下一条构建图标按钮 */
.nav-icon {
  width: 56rpx;
  height: 56rpx;
  display: flex;
  align-items: center;
  justify-content: center;
  border-radius: 12rpx;
  background-color: #3a3a48;
  margin-right: 16rpx;
}
.nav-icon + .head-title {
  flex: 1;
}
.nav-icon:last-of-type {
  margin-left: 16rpx;
  margin-right: 0;
}
.nav-icon-text {
  font-size: 24rpx;
  color: #d4d4dc;
}
.nav-icon.disabled {
  opacity: 0.35;
}
/* 构建参数折叠区 */
.params-box {
  margin-top: 14rpx;
  padding: 14rpx 18rpx;
  background-color: #32323f;
  border-radius: 10rpx;
}
.param-row {
  display: flex;
  margin-bottom: 8rpx;
}
.param-row:last-child {
  margin-bottom: 0;
}
.param-name {
  width: 220rpx;
  flex-shrink: 0;
  font-size: 22rpx;
  color: #9a9ab0;
  word-break: break-all;
}
.param-value {
  flex: 1;
  min-width: 0;
  font-size: 22rpx;
  color: #d4d4dc;
  word-break: break-all;
}
.param-empty {
  font-size: 22rpx;
  color: #9a9ab0;
}
.head-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.head-title {
  font-size: 30rpx;
  font-weight: 600;
  color: #e8e8ef;
}
.head-meta {
  font-size: 22rpx;
  color: #9a9ab0;
}
.meta-row {
  margin-top: 10rpx;
}
.head-switch {
  padding: 6rpx 18rpx;
  border-radius: 24rpx;
  background-color: #3a3a48;
}
.switch-label {
  font-size: 22rpx;
  color: #c8c8dc;
}
.head-action {
  font-size: 24rpx;
  color: #409eff;
  padding: 6rpx 18rpx;
  border-radius: 24rpx;
  background-color: rgba(64, 158, 255, 0.16);
}
.status-tag {
  padding: 4rpx 16rpx;
  border-radius: 8rpx;
  font-size: 22rpx;
  flex-shrink: 0;
}
.tag-success {
  background-color: rgba(103, 194, 58, 0.2);
  color: #67c23a;
}
.tag-danger {
  background-color: rgba(245, 108, 108, 0.2);
  color: #f56c6c;
}
.tag-warning {
  background-color: rgba(230, 162, 60, 0.2);
  color: #e6a23c;
}
.tag-info {
  background-color: rgba(154, 154, 176, 0.2);
  color: #9a9ab0;
}
.console-scroll {
  flex: 1;
  height: 0;
  padding: 20rpx 24rpx calc(20rpx + env(safe-area-inset-bottom));
  box-sizing: border-box;
}
.console-text {
  font-family: monospace;
  font-size: 22rpx;
  line-height: 1.6;
  color: #d4d4dc;
  word-break: break-all;
  white-space: pre-wrap;
}
.tail-box {
  padding: 24rpx 0;
  display: flex;
  justify-content: center;
}
.tail-text {
  font-size: 22rpx;
  color: #9a9ab0;
}
.tail-action {
  font-size: 22rpx;
  color: #409eff;
}
</style>
