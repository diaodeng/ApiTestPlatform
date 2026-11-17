<template>
  <view class="jenkins-page">
    <!-- 连接选择：横向滚动芯片，单选；默认项（isDefault）由 Web「Jenkins账号」页设置 -->
    <view class="filter-actions">
      <scroll-view scroll-x class="instance-scroll">
        <view class="instance-row">
          <view
            v-for="item in bindingList"
            :key="item.bindingId"
            class="action-chip"
            :class="{ active: currentBindingId === item.bindingId }"
            @click="onSelectInstance(item)"
          >
            <text>{{ item.bindingName }}</text>
            <text v-if="item.ownerScope === 'personal'" class="chip-personal">我的</text>
          </view>
        </view>
      </scroll-view>
    </view>

    <!-- 搜索栏：按 Job 名称过滤（前端过滤 + 后端 keyword 双通道） -->
    <view class="search-bar">
      <view class="search-box">
        <text class="search-icon">🔍</text>
        <input
          v-model="keyword"
          class="search-input"
          confirm-type="search"
          placeholder="搜索 Job 名称"
          placeholder-class="input-placeholder"
          @confirm="onSearch"
        />
        <text v-if="keyword" class="search-clear" @click="onClearSearch">✕</text>
      </view>
    </view>

    <!-- Job 卡片列表 -->
    <view v-for="job in jobList" :key="job.name" class="job-card">
      <view class="card-top">
        <text class="job-name">{{ job.name }}</text>
        <view class="status-tag" :class="`tag-${jobColorType(job)}`">
          <text>{{ jobStatusLabel(job) }}</text>
        </view>
      </view>
      <view class="card-meta">
        <text class="meta-text">
          最近构建：{{ job.lastBuildNumber != null ? `#${job.lastBuildNumber}` : '暂无' }}
          <text v-if="job.lastBuildTimestamp"> · {{ formatTime(job.lastBuildTimestamp) }}</text>
        </text>
      </view>
      <view class="card-actions">
        <text class="action-btn primary" @click="openBuild(job)">构建</text>
        <text class="action-btn" @click="openBuilds(job)">构建历史</text>
        <text
          v-if="job.lastBuildNumber != null"
          class="action-btn"
          @click="goConsole(job, job.lastBuildNumber)"
        >最新日志</text>
      </view>
    </view>

    <!-- 空态 / 加载态 -->
    <view v-if="!loading && jobList.length === 0" class="empty-box">
      <text class="empty-text">{{ emptyText }}</text>
    </view>
    <view v-else-if="loading" class="load-more-box">
      <text class="load-more-text">加载中...</text>
    </view>

    <!-- 构建参数弹层：按参数定义动态渲染（choice 下拉 / boolean 开关 / text 密码文本） -->
    <view v-if="buildVisible" class="popup-mask" @click="buildVisible = false" @touchmove.stop.prevent>
      <view class="picker-body" @click.stop @touchmove.stop>
        <view class="picker-head">
          <text class="picker-title">构建「{{ buildJob && buildJob.name }}」</text>
          <text class="picker-clear" @click="buildVisible = false">取消</text>
        </view>
        <scroll-view class="param-scroll" scroll-y>
          <view v-if="paramLoading" class="empty-box">
            <text class="empty-text">参数加载中...</text>
          </view>
          <view v-else class="param-list">
            <view v-for="param in buildParams" :key="param.name" class="param-item">
              <view class="param-label-row">
                <text class="param-label">{{ param.name }}</text>
                <text v-if="param.choicesMissing" class="param-warn">选项不可用，按文本填写</text>
              </view>
              <!-- choice：下拉选择（选项缺失时降级为文本输入） -->
              <picker
                v-if="param.paramType === 'choice' && param.choices.length"
                mode="selector"
                :range="param.choices"
                :value="choiceIndex(param)"
                @change="(e) => (param._value = param.choices[Number(e.detail.value)])"
              >
                <view class="param-picker">
                  <text class="param-picker-value">{{ param._value || param.defaultValue || '请选择' }}</text>
                  <text class="chip-arrow">▾</text>
                </view>
              </picker>
              <switch
                v-else-if="param.paramType === 'boolean'"
                :checked="String(param._value) === 'true'"
                @change="(e) => (param._value = e.detail.value ? 'true' : 'false')"
              />
              <input
                v-else
                v-model="param._value"
                class="param-input"
                :password="param.paramType === 'password'"
                :placeholder="param.defaultValue || `输入 ${param.name}`"
              />
            </view>
            <view v-if="!paramLoading && buildParams.length === 0" class="empty-box">
              <text class="empty-text">该 Job 无参数，直接触发构建</text>
            </view>
          </view>
        </scroll-view>
        <view class="popup-actions">
          <button class="popup-btn" @click="buildVisible = false">取消</button>
          <button class="popup-btn primary" :disabled="buildSubmitting" @click="submitBuild">
            {{ buildSubmitting ? '提交中…' : '触发构建' }}
          </button>
        </view>
      </view>
    </view>

    <!-- 构建历史弹层：最近构建列表 + 状态 + 看日志/停止 -->
    <view v-if="buildsVisible" class="popup-mask" @click="buildsVisible = false" @touchmove.stop.prevent>
      <view class="picker-body detail-body" @click.stop @touchmove.stop>
        <view class="picker-head">
          <text class="picker-title">「{{ buildsJob && buildsJob.name }}」构建历史</text>
          <text class="picker-clear" @click="buildsVisible = false">关闭</text>
        </view>
        <scroll-view class="detail-scroll" scroll-y>
          <view v-if="buildsLoading" class="empty-box"><text class="empty-text">加载中...</text></view>
          <view v-else-if="builds.length === 0" class="empty-box"><text class="empty-text">暂无构建记录</text></view>
          <view v-for="build in builds" :key="build.number" class="build-item">
            <view class="build-main">
              <text class="build-title">#{{ build.number }}</text>
              <view class="status-tag" :class="`tag-${buildResultColorType(build)}`">
                <text>{{ buildStatusLabel(build) }}</text>
              </view>
            </view>
            <text class="build-meta">
              {{ build.building ? '运行中' : '已结束' }} · {{ formatTime(build.timestamp) }}
              <text v-if="build.duration"> · 耗时 {{ formatDuration(build.duration) }}</text>
            </text>
            <view class="build-actions">
              <text class="action-btn" @click="goConsole(buildsJob, build.number)">查看日志</text>
              <text v-if="build.building" class="action-btn warn" @click="confirmStop(buildsJob, build.number)">停止</text>
            </view>
          </view>
        </scroll-view>
      </view>
    </view>
  </view>
</template>

<script setup>
/**
 * Jenkins 构建管理面板（宿主页 pages/index/index 的模块面板之一）。
 * 功能范围（移动端裁剪版）：
 * - 实例切换（多实例横向芯片选择，来自后端 jenkins_instance 配置）；
 * - Job 列表浏览（名称过滤，展示最近构建状态）；
 * - 构建：按 Job 参数定义动态渲染表单（choice/boolean/text/password），
 *   Active Choices 等选项不可用的参数自动降级为文本输入（choicesMissing）；
 * - 构建历史弹层（状态/耗时/停止）与控制台日志页跳转（pages/jenkins/console）。
 * 刻意不做（移动端低风险边界）：实例维护（Web 端接口完成）、Job 配置修改、
 * 删除构建、测试报告页（当前实例未发布 JUnit 报告，接口已预留）。
 * 生命周期约定：宿主首次激活本面板时调用一次 init()；切服务时调用 resetForServerSwitch()。
 * 接口：app/src/api/jenkins.js（/jenkins/*）。
 */
import { ref, computed } from 'vue'
import { logError } from '../../utils/logger'
import {
  listBindings,
  listJobs,
  getJobDetail,
  triggerBuild,
  listBuilds,
  stopBuild
} from '../../api/jenkins'

/** 连接（绑定）与选中状态：bindingId 即实例标识（shared=共享/personal=个人） */
const bindingList = ref([])
const currentBindingId = ref(null)
const currentBindingName = ref('')

/** Job 列表状态 */
const jobList = ref([])
const keyword = ref('')
const loading = ref(false)

/** 构建参数弹层状态 */
const buildVisible = ref(false)
const buildJob = ref(null)
const buildParams = ref([])
const paramLoading = ref(false)
const buildSubmitting = ref(false)

/** 构建历史弹层状态 */
const buildsVisible = ref(false)
const buildsJob = ref(null)
const buildsLoading = ref(false)
const builds = ref([])

/** 空态文案：区分"没有连接"与"没有 Job" */
const emptyText = computed(() => {
  if (bindingList.value.length === 0) return '暂无可用 Jenkins 连接，请联系管理员配置或到 Web 端「Jenkins账号」页添加个人连接'
  return keyword.value ? '没有匹配的 Job' : '该连接下暂无顶层 Job'
})

/**
 * 时间戳（毫秒）转可读时间。
 * @param {number} ts Jenkins 时间戳
 * @returns {string} 形如 2026-11-14 18:00 的文本
 */
function formatTime(ts) {
  if (!ts) return '-'
  const date = new Date(Number(ts))
  const pad = (n) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/**
 * 毫秒耗时转可读文本（秒/分秒）。
 * @param {number} ms 耗时毫秒
 * @returns {string} 可读文本
 */
function formatDuration(ms) {
  if (ms == null) return '-'
  const seconds = Math.round(ms / 100) / 10
  if (seconds < 60) return `${seconds}s`
  const minutes = Math.floor(seconds / 60)
  return `${minutes}m${Math.round(seconds % 60)}s`
}

/** Job 状态标签：building 优先，其次取最近构建结果，未构建过显示未构建 */
function jobStatusLabel(job) {
  const color = String(job.color || '')
  if (color.endsWith('_anime')) return '构建中'
  if (color === 'notbuilt') return '未构建'
  const result = job.lastBuildResult
  if (result === 'SUCCESS') return '成功'
  if (result === 'FAILURE') return '失败'
  if (result === 'ABORTED') return '已中止'
  if (result === 'UNSTABLE') return '不稳定'
  return result || '未知'
}

/** Job 状态配色（复用面板 tag-* 样式） */
function jobColorType(job) {
  const label = jobStatusLabel(job)
  if (label === '构建中') return 'warning'
  if (label === '成功') return 'success'
  if (label === '失败') return 'danger'
  return 'info'
}

/** 构建状态标签 */
function buildStatusLabel(build) {
  if (build.building) return '构建中'
  const result = build.result
  if (result === 'SUCCESS') return '成功'
  if (result === 'FAILURE') return '失败'
  if (result === 'ABORTED') return '已中止'
  if (result === 'UNSTABLE') return '不稳定'
  return result || '未知'
}

/** 构建状态配色 */
function buildResultColorType(build) {
  const label = buildStatusLabel(build)
  if (label === '构建中') return 'warning'
  if (label === '成功') return 'success'
  if (label === '失败' || label === '已中止') return 'danger'
  return 'info'
}

/** choice 参数当前选中下标（picker 组件受控回显） */
function choiceIndex(param) {
  const idx = param.choices.indexOf(param._value)
  return idx >= 0 ? idx : 0
}

/**
 * 拉取连接列表并选中默认项（isDefault）或首个可用连接。
 * 静默处理错误（请求封装已 toast），空态由 emptyText 呈现。
 */
async function fetchInstances() {
  try {
    const res = await listBindings()
    const rows = Array.isArray(res.data) ? res.data : []
    bindingList.value = rows
    // 默认项优先（用户在 Web「Jenkins账号」页设置），未设置时取第一个
    const preferred = rows.find((item) => item.isDefault) || rows.find((item) => item.enabled) || rows[0]
    if (preferred) {
      currentBindingId.value = preferred.bindingId
      currentBindingName.value = preferred.bindingName
      await fetchJobs()
    } else {
      currentBindingId.value = null
      jobList.value = []
    }
  } catch (error) {
    bindingList.value = []
    jobList.value = []
    // 状态一致性：失败时同步清空选中连接，避免"列表空但选中ID残留"的中间态
    currentBindingId.value = null
    currentBindingName.value = ''
    // 必须记录：此前静默吞错导致空态无法定位（2026-11-15 排查教训）
    logError('jenkins', `加载 Jenkins 连接列表失败: ${String((error && error.message) || error)}`)
  }
}

/**
 * 切换连接并重载 Job 列表。
 * @param {object} item 连接对象（绑定）
 */
async function onSelectInstance(item) {
  if (currentBindingId.value === item.bindingId) return
  currentBindingId.value = item.bindingId
  currentBindingName.value = item.bindingName
  jobList.value = []
  await fetchJobs()
}

/**
 * 拉取当前实例的 Job 列表（keyword 为空时后端返回全部）。
 */
async function fetchJobs() {
  if (!currentBindingId.value) return
  loading.value = true
  try {
    const res = await listJobs(currentBindingId.value, keyword.value.trim() || undefined)
    jobList.value = Array.isArray(res.data) ? res.data : []
  } catch (error) {
    jobList.value = []
    logError('jenkins', `加载 Job 列表失败: ${String((error && error.message) || error)}`)
  } finally {
    loading.value = false
  }
}

/** 搜索确认：按关键字重查 */
function onSearch() {
  fetchJobs()
}

/** 清空搜索词并重查 */
function onClearSearch() {
  keyword.value = ''
  fetchJobs()
}

/**
 * 打开构建弹层：先拉取 Job 参数定义（含 Active Choices 表单 HTML 兜底解析），
 * 参数默认值预填到 _value（picker/input 的受控值）。
 * @param {object} job Job 对象
 */
async function openBuild(job) {
  buildJob.value = job
  buildVisible.value = true
  paramLoading.value = true
  buildParams.value = []
  try {
    const res = await getJobDetail(currentBindingId.value, job.name)
    const data = res.data || {}
    buildParams.value = (data.parameters || []).map((param) => ({
      ...param,
      _value: param.defaultValue || (param.paramType === 'boolean' ? 'false' : '')
    }))
  } catch (error) {
    buildParams.value = []
  } finally {
    paramLoading.value = false
  }
}

/**
 * 提交构建：收集参数 → 二次确认（无参直接确认触发）→ 调用触发接口。
 * resolved=false（队列未及时关联构建号）时提示稍后在构建历史查看。
 */
async function submitBuild() {
  if (buildSubmitting.value) return
  const job = buildJob.value
  if (!job) return
  const parameters = {}
  for (const param of buildParams.value) {
    const value = String(param._value == null ? '' : param._value).trim()
    if (value !== '') parameters[param.name] = value
  }
  uni.showModal({
    title: '触发构建',
    content: `确定触发「${job.name}」构建吗？`,
    success: (res) => {
      if (!res.confirm) return
      doSubmit(job, parameters)
    }
  })
}

/** 实际触发请求（确认后执行） */
async function doSubmit(job, parameters) {
  buildSubmitting.value = true
  try {
    const res = await triggerBuild(currentBindingId.value, job.name, parameters)
    const data = res.data || {}
    uni.showToast({
      title: data.buildNumber ? `已触发 #${data.buildNumber}` : '已提交到 Jenkins 队列',
      icon: 'success'
    })
    buildVisible.value = false
    // 稍后刷新列表让最近构建状态可见
    setTimeout(() => fetchJobs(), 1500)
    // 已关联构建号时直接带用户去看日志，形成"触发→观察"闭环
    if (data.buildNumber) {
      setTimeout(() => goConsole(job, data.buildNumber), 800)
    }
  } catch (error) {
    // 请求封装已 toast 错误
  } finally {
    buildSubmitting.value = false
  }
}

/**
 * 打开构建历史弹层并加载最近构建。
 * @param {object} job Job 对象
 */
async function openBuilds(job) {
  buildsJob.value = job
  buildsVisible.value = true
  await loadBuilds()
}

/** 拉取构建历史列表 */
async function loadBuilds() {
  if (!buildsJob.value) return
  buildsLoading.value = true
  try {
    const res = await listBuilds(currentBindingId.value, buildsJob.value.name)
    const data = res.data || {}
    builds.value = Array.isArray(data.builds) ? data.builds : []
  } catch (error) {
    builds.value = []
  } finally {
    buildsLoading.value = false
  }
}

/**
 * 停止构建（二次确认，后端落审计）。
 * @param {object} job Job 对象
 * @param {number} buildNumber 构建号
 */
function confirmStop(job, buildNumber) {
  uni.showModal({
    title: '停止构建',
    content: `确定停止「${job.name}」#${buildNumber} 吗？正在执行的构建将被中断。`,
    success: (res) => {
      if (!res.confirm) return
      stopBuild(currentBindingId.value, job.name, buildNumber)
        .then(() => {
          uni.showToast({ title: '已提交停止请求', icon: 'success' })
          loadBuilds()
        })
        .catch(() => {})
    }
  })
}

/**
 * 跳转控制台日志页（独立页面栈）。
 * 刻意不关闭构建历史弹层：从日志页返回时弹层保持原列表与滚动位置；
 * 日志页支持上/下一条构建切换，回来看下一条无需重新打开列表。
 * @param {object} job Job 对象
 * @param {number} buildNumber 构建号
 */
function goConsole(job, buildNumber) {
  uni.navigateTo({
    url: `/pages/jenkins/console?bindingId=${currentBindingId.value}&instanceName=${encodeURIComponent(currentBindingName.value)}&jobName=${encodeURIComponent(job.name)}&buildNumber=${buildNumber}`
  })
}

// 面板初始化（宿主首次激活本面板时调用一次）
function init() {
  fetchInstances()
}

/**
 * 重置筛选与列表状态（服务切换后调用）。
 * 面板常驻挂载（v-show 切换），切服务后旧服务的实例选择与列表还留在内存，
 * 不重置会展示旧服务的 Jenkins 数据（数据串服务）。
 */
function resetForServerSwitch() {
  keyword.value = ''
  bindingList.value = []
  currentBindingId.value = null
  jobList.value = []
  buildVisible.value = false
  buildsVisible.value = false
  // 按新服务重新拉取
  init()
}

/** 面板下拉刷新（宿主下拉事件转发） */
function refresh() {
  return Promise.resolve(fetchInstances())
}

/** 供宿主调用的面板能力 */
defineExpose({ init, refresh, resetForServerSwitch })
</script>

<style scoped>
.jenkins-page {
  min-height: 100%;
  background-color: #f5f6fa;
  padding-bottom: 40rpx;
}
.filter-actions {
  background-color: #ffffff;
  border-bottom: 1rpx solid #ebeef5;
}
.instance-scroll {
  white-space: nowrap;
}
.instance-row {
  display: flex;
  flex-direction: row;
  padding: 16rpx 24rpx;
}
.action-chip {
  display: inline-flex;
  align-items: center;
  padding: 10rpx 22rpx;
  margin-right: 18rpx;
  border-radius: 30rpx;
  background-color: #f0f2f5;
  font-size: 26rpx;
  color: #606266;
  flex-shrink: 0;
}
.action-chip.active {
  background-color: #ecf5ff;
  color: #409eff;
  font-weight: 500;
}
.chip-personal {
  margin-left: 8rpx;
  font-size: 20rpx;
  color: #67c23a;
}
.chip-arrow {
  margin-left: 8rpx;
  font-size: 20rpx;
}
.search-bar {
  padding: 16rpx 24rpx;
  background-color: #ffffff;
}
.search-box {
  display: flex;
  align-items: center;
  height: 72rpx;
  padding: 0 24rpx;
  background-color: #f0f2f5;
  border-radius: 36rpx;
}
.search-icon {
  font-size: 26rpx;
  margin-right: 12rpx;
}
.search-input {
  flex: 1;
  font-size: 28rpx;
}
.search-clear {
  padding: 0 8rpx;
  font-size: 28rpx;
  color: #909399;
}
.input-placeholder {
  color: #c0c4cc;
}
/* Job 卡片（复用面板卡片视觉） */
.job-card {
  margin: 20rpx 24rpx 0;
  padding: 24rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
}
.card-top {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.job-name {
  flex: 1;
  min-width: 0;
  font-size: 30rpx;
  font-weight: 600;
  color: #303133;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.card-meta {
  display: flex;
  align-items: center;
  margin-top: 14rpx;
}
.meta-text {
  font-size: 26rpx;
  color: #909399;
}
.status-tag {
  padding: 4rpx 16rpx;
  border-radius: 8rpx;
  font-size: 22rpx;
  margin-left: 12rpx;
  flex-shrink: 0;
}
.tag-success {
  background-color: #f0f9eb;
  color: #67c23a;
}
.tag-danger {
  background-color: #fef0f0;
  color: #f56c6c;
}
.tag-warning {
  background-color: #fdf6ec;
  color: #e6a23c;
}
.tag-info {
  background-color: #f0f2f5;
  color: #909399;
}
.card-actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 18rpx;
  padding-top: 18rpx;
  border-top: 1rpx solid #f0f2f5;
}
.action-btn {
  padding: 8rpx 28rpx;
  margin-left: 16rpx;
  border-radius: 30rpx;
  background-color: #ecf5ff;
  font-size: 26rpx;
  color: #409eff;
}
.action-btn:first-child {
  margin-left: 0;
}
.action-btn.primary {
  background-color: #409eff;
  color: #ffffff;
}
.action-btn.warn {
  background-color: #fdf6ec;
  color: #e6a23c;
}
/* 弹层（与定时任务面板同模式） */
.popup-mask {
  position: fixed;
  inset: 0;
  background-color: rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: flex-end;
  z-index: 999;
}
.picker-body {
  width: 100%;
  max-height: 80vh;
  background-color: #ffffff;
  border-radius: 24rpx 24rpx 0 0;
  padding: 32rpx 32rpx calc(32rpx + env(safe-area-inset-bottom));
  box-sizing: border-box;
  display: flex;
  flex-direction: column;
  overflow-y: hidden;
}
.picker-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 24rpx;
}
.picker-title {
  font-size: 32rpx;
  font-weight: 600;
  color: #303133;
}
.picker-clear {
  font-size: 26rpx;
  color: #909399;
}
.param-scroll {
  flex: 1;
  height: 0;
}
.param-list {
  display: flex;
  flex-direction: column;
}
.param-item {
  margin-bottom: 24rpx;
}
.param-label-row {
  display: flex;
  align-items: center;
  margin-bottom: 10rpx;
}
.param-label {
  font-size: 26rpx;
  color: #606266;
  font-weight: 500;
}
.param-warn {
  margin-left: 12rpx;
  font-size: 20rpx;
  color: #e6a23c;
}
.param-picker {
  display: flex;
  align-items: center;
  justify-content: space-between;
  height: 72rpx;
  padding: 0 24rpx;
  background-color: #f0f2f5;
  border-radius: 12rpx;
  font-size: 28rpx;
  color: #303133;
}
.param-picker-value {
  font-size: 28rpx;
  color: #303133;
}
.param-input {
  height: 72rpx;
  padding: 0 24rpx;
  background-color: #f0f2f5;
  border-radius: 12rpx;
  font-size: 28rpx;
  color: #303133;
}
.popup-actions {
  display: flex;
  margin-top: 24rpx;
}
.popup-btn {
  flex: 1;
  margin: 0 12rpx;
  height: 80rpx;
  line-height: 80rpx;
  border-radius: 12rpx;
  font-size: 28rpx;
  background-color: #f0f2f5;
  color: #303133;
}
.popup-btn.primary {
  background-color: #409eff;
  color: #ffffff;
}
.popup-btn[disabled] {
  opacity: 0.6;
}
/* 构建历史弹层：底色改浅灰，与白色卡片形成明确行分界 */
.detail-body {
  height: 80vh;
  background-color: #f5f6fa;
}
.detail-scroll {
  flex: 1;
  height: 0;
}
/* 行卡片：纯白 + 更深的描边 + 轻投影，卡片间留白呼吸，分行一眼可见 */
.build-item {
  margin: 18rpx 0;
  padding: 20rpx;
  background-color: #ffffff;
  border: 1rpx solid #dcdfe6;
  border-radius: 14rpx;
  box-shadow: 0 2rpx 10rpx rgba(64, 96, 160, 0.08);
}
.build-item:first-child {
  margin-top: 0;
}
.build-main {
  display: flex;
  align-items: center;
  justify-content: space-between;
}
.build-title {
  font-size: 28rpx;
  font-weight: 600;
  color: #303133;
}
.build-meta {
  display: block;
  margin-top: 8rpx;
  font-size: 24rpx;
  color: #909399;
}
.build-actions {
  display: flex;
  justify-content: flex-end;
  margin-top: 12rpx;
}
/* 空态与加载态 */
.empty-box {
  padding: 80rpx 0;
  display: flex;
  justify-content: center;
}
.empty-text {
  font-size: 28rpx;
  color: #909399;
}
.load-more-box {
  padding: 24rpx 0;
  display: flex;
  justify-content: center;
}
.load-more-text {
  font-size: 24rpx;
  color: #c0c4cc;
}
</style>
