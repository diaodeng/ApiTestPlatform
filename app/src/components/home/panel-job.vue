<template>
  <view class="job-page">
    <!-- 搜索栏：按任务名称/任务注册键模糊搜索 -->
    <view class="search-bar">
      <view class="search-box">
        <text class="search-icon">🔍</text>
        <input
          v-model="keyword"
          class="search-input"
          confirm-type="search"
          placeholder="搜索任务名称/任务注册键"
          placeholder-class="input-placeholder"
          @confirm="onSearch"
        />
        <text v-if="keyword" class="search-clear" @click="onClearSearch">✕</text>
      </view>
    </view>

    <!-- 筛选操作条：启用状态 + 调度类型 + 运行中任务入口 -->
    <view class="filter-actions">
      <view class="action-chip" :class="{ active: enabledFilter !== null }" @click="enabledPickerVisible = true">
        <text>{{ enabledFilterText }}</text>
        <text class="chip-arrow">▾</text>
      </view>
      <view class="action-chip" :class="{ active: scheduleTypeFilter }" @click="schedulePickerVisible = true">
        <text>{{ scheduleTypeFilterText }}</text>
        <text class="chip-arrow">▾</text>
      </view>
      <view class="action-chip running-chip" @click="openRunningPopup">
        <text>运行中{{ runningCount ? `(${runningCount})` : '' }}</text>
      </view>
    </view>

    <!-- 启用状态筛选弹层（单选） -->
    <view v-if="enabledPickerVisible" class="popup-mask" @click="enabledPickerVisible = false" @touchmove.stop.prevent>
      <view class="picker-body" @click.stop @touchmove.stop>
        <view class="picker-head">
          <text class="picker-title">启用状态</text>
          <text class="picker-clear" @click="resetEnabledFilter">重置</text>
        </view>
        <view class="picker-options">
          <view
            v-for="option in ENABLED_FILTER_OPTIONS"
            :key="String(option.value)"
            class="picker-option"
            :class="{ selected: draftEnabledFilter === option.value }"
            @click="draftEnabledFilter = option.value"
          >
            <text>{{ option.label }}</text>
          </view>
        </view>
        <view class="popup-actions">
          <button class="popup-btn" @click="enabledPickerVisible = false">取消</button>
          <button class="popup-btn primary" @click="applyEnabledFilter">确定</button>
        </view>
      </view>
    </view>

    <!-- 调度类型筛选弹层（单选） -->
    <view v-if="schedulePickerVisible" class="popup-mask" @click="schedulePickerVisible = false" @touchmove.stop.prevent>
      <view class="picker-body" @click.stop @touchmove.stop>
        <view class="picker-head">
          <text class="picker-title">调度类型</text>
          <text class="picker-clear" @click="draftScheduleType = ''">重置</text>
        </view>
        <view class="picker-options">
          <view
            v-for="option in JOB_SCHEDULE_TYPE_OPTIONS"
            :key="option.value"
            class="picker-option"
            :class="{ selected: draftScheduleType === option.value }"
            @click="draftScheduleType = option.value"
          >
            <text>{{ option.label }}</text>
          </view>
        </view>
        <view class="popup-actions">
          <button class="popup-btn" @click="schedulePickerVisible = false">取消</button>
          <button class="popup-btn primary" @click="applyScheduleFilter">确定</button>
        </view>
      </view>
    </view>

    <!-- 运行中任务弹层：实时快照，支持取消/终止 -->
    <view v-if="runningVisible" class="popup-mask" @click="runningVisible = false" @touchmove.stop.prevent>
      <view class="picker-body" @click.stop @touchmove.stop>
        <view class="picker-head">
          <text class="picker-title">运行中任务</text>
          <text class="picker-clear" @click="loadRunningJobs">刷新</text>
        </view>
        <view v-if="runningLoading" class="empty-box">
          <text class="empty-text">加载中...</text>
        </view>
        <view v-else-if="runningJobs.length === 0" class="empty-box">
          <text class="empty-text">当前没有运行中的任务</text>
        </view>
        <view v-for="item in runningJobs" :key="item.celeryTaskId" class="running-item">
          <view class="running-main">
            <text class="running-name">{{ item.taskName || item.taskKey }}</text>
            <text class="running-meta">{{ item.runtimeStateLabel || item.runtimeState }} · {{ item.worker || 'worker 未知' }}</text>
            <text class="running-meta">开始：{{ formatTime(item.startedAt) }}{{ item.eta ? ` · 计划：${formatTime(item.eta)}` : '' }}</text>
          </view>
          <view class="running-actions">
            <text
              v-if="item.runtimeState !== 'active'"
              class="running-btn"
              @click.stop="confirmCancelRunning(item)"
            >取消</text>
            <text v-else class="running-btn danger" @click.stop="confirmTerminateRunning(item)">终止</text>
          </view>
        </view>
      </view>
    </view>

    <!-- 任务详情弹层：内容较长，内部 scroll-view 定高滚动；遮罩/内容区拦截 touchmove 防止穿透滚动下方列表页 -->
    <view v-if="detailVisible" class="popup-mask" @click="detailVisible = false" @touchmove.stop.prevent>
      <view class="picker-body detail-body" @click.stop @touchmove.stop>
        <view class="picker-head">
          <text class="picker-title">任务详情</text>
          <text class="picker-clear" @click="detailVisible = false">关闭</text>
        </view>
        <scroll-view v-if="detailJob" class="detail-scroll" scroll-y>
          <view class="detail-list">
          <view class="detail-row"><text class="detail-label">任务名称</text><text class="detail-value">{{ detailJob.taskName || '-' }}</text></view>
          <view class="detail-row"><text class="detail-label">任务注册键</text><text class="detail-value" selectable>{{ detailJob.taskKey || '-' }}</text></view>
          <view class="detail-row"><text class="detail-label">调度类型</text><text class="detail-value">{{ scheduleTypeLabel(detailJob.scheduleType) }}</text></view>
          <view class="detail-row"><text class="detail-label">调度描述</text><text class="detail-value">{{ jobScheduleDesc(detailJob) }}</text></view>
          <view class="detail-row"><text class="detail-label">执行方式</text><text class="detail-value">{{ detailJob.executionMode === 'process' ? '进程隔离' : '线程池' }}</text></view>
          <view class="detail-row"><text class="detail-label">队列</text><text class="detail-value">{{ detailJob.queueName || '-' }}</text></view>
          <view class="detail-row"><text class="detail-label">时区</text><text class="detail-value">{{ detailJob.timezone || '-' }}</text></view>
          <view class="detail-row"><text class="detail-label">允许并发</text><text class="detail-value">{{ detailJob.allowConcurrent ? '是' : '否（互斥）' }}</text></view>
          <view class="detail-row"><text class="detail-label">互斥锁TTL</text><text class="detail-value">{{ detailJob.lockTtlSeconds ? `${detailJob.lockTtlSeconds} 秒` : '-' }}</text></view>
          <view class="detail-row"><text class="detail-label">任务参数 args</text><text class="detail-value code" selectable>{{ detailJob.taskArgs || '[]' }}</text></view>
          <view class="detail-row"><text class="detail-label">任务参数 kwargs</text><text class="detail-value code" selectable>{{ detailJob.taskKwargs || '{}' }}</text></view>
          <view class="detail-row"><text class="detail-label">最近状态</text><text class="detail-value">{{ jobStatusLabel(detailJob.lastStatus) }}</text></view>
          <view class="detail-row"><text class="detail-label">最近执行</text><text class="detail-value">{{ formatTime(detailJob.lastRunAt) }}{{ detailJob.lastDurationMs != null ? `（${formatDuration(detailJob.lastDurationMs)}）` : '' }}</text></view>
          <view v-if="detailJob.lastMessage" class="detail-row"><text class="detail-label">最近消息</text><text class="detail-value">{{ detailJob.lastMessage }}</text></view>
          <view class="detail-row"><text class="detail-label">累计执行</text><text class="detail-value">{{ detailJob.runCount ?? 0 }} 次</text></view>
          <view v-if="detailJob.remark" class="detail-row"><text class="detail-label">备注</text><text class="detail-value">{{ detailJob.remark }}</text></view>
          <view class="detail-row"><text class="detail-label">创建</text><text class="detail-value">{{ detailJob.createBy || '-' }} · {{ formatTime(detailJob.createTime) }}</text></view>
          </view>
        </scroll-view>
      </view>
    </view>

    <!-- 任务列表：页面级滚动，原生下拉刷新 + 触底加载 -->
    <view>
      <view v-for="job in jobList" :key="job.taskId" class="job-card">
        <view class="card-top">
          <text class="job-name">{{ job.taskName || job.taskKey }}</text>
          <!-- 启用状态标签：启停操作放行内按钮（switch 组件取消后无法可靠回弹） -->
          <view class="status-tag enabled-tag" :class="job.enabled ? 'tag-success' : 'tag-info'">
            <text>{{ job.enabled ? '已启用' : '已停用' }}</text>
          </view>
        </view>
        <text class="job-key" selectable>{{ job.taskKey }}</text>
        <view class="card-meta">
          <text class="meta-text">{{ jobScheduleDesc(job) }}</text>
          <view class="status-tag" :class="`tag-${jobStatusColorType(job.lastStatus)}`">
            <text>{{ jobStatusLabel(job.lastStatus) }}</text>
          </view>
        </view>
        <view class="card-meta">
          <text class="meta-text">最近执行：{{ formatTime(job.lastRunAt) }}</text>
          <text v-if="job.lastDurationMs != null" class="meta-text">耗时 {{ formatDuration(job.lastDurationMs) }}</text>
        </view>
        <view v-if="job.lastMessage" class="card-message">
          <text class="message-text">{{ job.lastMessage }}</text>
        </view>
        <view class="card-actions">
          <text class="action-btn" @click="onRunOnce(job)">执行一次</text>
          <text
            class="action-btn"
            :class="{ warn: job.enabled }"
            @click="onToggleEnabled(job)"
          >{{ job.enabled ? '停用' : '启用' }}</text>
          <text class="action-btn" @click="goLog(job)">执行日志</text>
          <text class="action-btn" @click="openDetail(job)">详情</text>
        </view>
      </view>

      <!-- 空态 / 加载态 / 没有更多 -->
      <view v-if="!loading && jobList.length === 0" class="empty-box">
        <text class="empty-text">{{ emptyText }}</text>
      </view>
      <view v-else class="load-more-box">
        <text class="load-more-text">{{ loadMoreText }}</text>
      </view>
    </view>
  </view>
</template>

<script setup>
/**
 * 定时任务管理面板（宿主页 pages/index/index 的模块面板之一，移动端裁剪版，双作用域复用）。
 * 作用域由 scope 属性决定（宿主按菜单面板 key 传入）：
 * - scope=sys（默认）：系统级定时任务 /monitor/job/*（web 端「系统监控-定时任务」同源）；
 * - scope=qtr：QTR 业务任务 /qtr/job/*（web 端「QTR-定时任务管理」同源，
 *   仅 owner_type=qtr 且叠加数据权限过滤，仅能看到本人/本部门的任务）。
 * 两个作用域接口形态一致（后端共用同一套 camelCase VO），模板与交互完全复用，
 * 仅 API 模块与部分文案按作用域切换。
 * 功能范围：
 * - 任务列表分页浏览（任务名/注册键搜索、启用状态与调度类型筛选）；
 * - 启用/停用（二次确认，停用会中断该任务的定时调度；sys 需 monitor:job:changeStatus，
 *   qtr 需 qtr:job:edit 权限）；
 * - 立即执行一次（手动触发一次调度）；
 * - 运行中任务查看（实时快照，未开始的可取消、运行中的可终止）；
 * - 执行日志跳转（navigateTo pages/job/log，独立页面栈）与任务详情弹层。
 * 生命周期约定：作为面板组件由宿主懒加载——宿主首次切换到本面板时调用一次 init()。
 * 刻意不做（移动端低风险边界）：任务新增/编辑/删除、日志删除/清空/导出，
 * 这些留在 web 端完成。
 * 接口：app/src/api/job.js（/monitor/job/*）、app/src/api/qtrJob.js（/qtr/job/*）。
 */
import { ref, computed } from 'vue'
import {
  listJob,
  changeJobStatus,
  runJob,
  listRunningJobs,
  cancelRunningJob,
  terminateRunningJob
} from '../../api/job'
import {
  listQtrJob,
  changeQtrJobStatus,
  runQtrJob,
  listQtrRunningJobs,
  cancelQtrRunningJob,
  terminateQtrRunningJob
} from '../../api/qtrJob'
import {
  JOB_SCHEDULE_TYPE_OPTIONS,
  getJobStatusLabel,
  getJobStatusColorType,
  getJobScheduleDesc
} from '../../constants'

const PAGE_SIZE = 20

// 面板作用域属性：sys=系统级定时任务（默认）；qtr=QTR 业务任务（宿主按面板 key 传入）
const props = defineProps({
  scope: { type: String, default: 'sys' }
})

/** 页面作用域：sys=系统级定时任务（默认）；qtr=QTR 业务任务 */
const scope = ref('sys')

/**
 * 当前作用域的任务接口集合（onLoad 时按 scope 装配，页面加载后不再变化）。
 * 两套 API 函数签名完全对齐，调用方无需感知作用域差异。
 */
let jobApi = {
  listJob,
  changeJobStatus,
  runJob,
  listRunningJobs,
  cancelRunningJob,
  terminateRunningJob
}

// 启用状态筛选选项（null=全部）
const ENABLED_FILTER_OPTIONS = [
  { label: '全部', value: null },
  { label: '已启用', value: true },
  { label: '已停用', value: false }
]

/** 任务列表与分页状态 */
const jobList = ref([])
const pageNum = ref(1)
const total = ref(0)
const loading = ref(false)
/** 搜索关键字（任务名称/注册键共用一个搜索词） */
const keyword = ref('')
/** 查询条件草稿与生效值分离：确定后才应用（与工单列表筛选交互一致） */
const enabledFilter = ref(null)
const scheduleTypeFilter = ref('')
const enabledPickerVisible = ref(false)
const schedulePickerVisible = ref(false)
const draftEnabledFilter = ref(null)
const draftScheduleType = ref('')

/** 运行中任务弹层状态 */
const runningVisible = ref(false)
const runningLoading = ref(false)
const runningJobs = ref([])
const runningCount = ref(0)

/** 详情弹层状态 */
const detailVisible = ref(false)
const detailJob = ref(null)

/** 启用状态筛选 chip 文案 */
const enabledFilterText = computed(() => {
  const found = ENABLED_FILTER_OPTIONS.find((item) => item.value === enabledFilter.value)
  return found ? found.label : '状态'
})

/** 调度类型筛选 chip 文案 */
const scheduleTypeFilterText = computed(() => {
  if (!scheduleTypeFilter.value) return '调度类型'
  const found = JOB_SCHEDULE_TYPE_OPTIONS.find((item) => item.value === scheduleTypeFilter.value)
  return found ? found.label : '调度类型'
})

/** 空态文案：区分"无任务"与"无匹配结果"（按作用域区分任务类型名称） */
const emptyText = computed(() => {
  const empty = scope.value === 'qtr' ? '暂无QTR任务' : '暂无定时任务'
  return keyword.value || enabledFilter.value !== null || scheduleTypeFilter.value
    ? '没有符合条件的任务'
    : empty
})

/** 加载更多文案 */
const loadMoreText = computed(() => {
  if (loading.value) return '加载中...'
  if (jobList.value.length >= total.value && total.value > 0) return '没有更多了'
  return '上拉加载更多'
})

/**
 * 格式化时间显示（后端 datetime 字符串直接截取到分钟）。
 * @param {string} value 时间字符串
 * @returns {string} 形如 2026-10-07 12:30 的文本，空值返回 '-'
 */
function formatTime(value) {
  if (!value) return '-'
  return String(value).replace('T', ' ').slice(0, 16)
}

/**
 * 格式化执行耗时。
 * @param {number} ms 耗时毫秒
 * @returns {string} 可读文本（秒/分秒）
 */
function formatDuration(ms) {
  if (ms == null) return '-'
  if (ms < 1000) return `${ms}ms`
  const seconds = Math.round(ms / 100) / 10
  if (seconds < 60) return `${seconds}s`
  const minutes = Math.floor(seconds / 60)
  return `${minutes}m${Math.round(seconds % 60)}s`
}

/** 任务最近状态标签（透传 constants 工具，模板内使用） */
function jobStatusLabel(value) {
  return getJobStatusLabel(value)
}

/** 任务最近状态配色类型 */
function jobStatusColorType(value) {
  return getJobStatusColorType(value)
}

/** 调度描述文本 */
function jobScheduleDesc(job) {
  return getJobScheduleDesc(job)
}

/** 调度类型中文标签 */
function scheduleTypeLabel(value) {
  const found = JOB_SCHEDULE_TYPE_OPTIONS.find((item) => item.value === value)
  return found ? found.label : value || '-'
}

/**
 * 拉取任务列表（首页重置或追加分页）。
 * @param {object} [options] { reset: true 时回到第一页 }
 */
async function fetchList({ reset = false } = {}) {
  if (loading.value) return
  if (reset) pageNum.value = 1
  loading.value = true
  try {
    const query = {
      pageNum: pageNum.value,
      pageSize: PAGE_SIZE
    }
    if (keyword.value.trim()) query.taskName = keyword.value.trim()
    if (enabledFilter.value !== null) query.enabled = enabledFilter.value
    if (scheduleTypeFilter.value) query.scheduleType = scheduleTypeFilter.value
    const res = await jobApi.listJob(query)
    const rows = res.rows || []
    total.value = Number(res.total || 0)
    jobList.value = reset ? rows : jobList.value.concat(rows)
    pageNum.value += 1
  } catch (error) {
    // 请求封装已统一 toast 错误，这里保留空态兜底
    if (reset) jobList.value = []
  } finally {
    loading.value = false
  }
}

/** 搜索确认：回到第一页重新查询 */
function onSearch() {
  fetchList({ reset: true })
}

/** 清空搜索词并重查 */
function onClearSearch() {
  keyword.value = ''
  fetchList({ reset: true })
}

/** 应用启用状态筛选 */
function applyEnabledFilter() {
  enabledFilter.value = draftEnabledFilter.value
  enabledPickerVisible.value = false
  fetchList({ reset: true })
}

/** 重置启用状态筛选草稿 */
function resetEnabledFilter() {
  draftEnabledFilter.value = null
}

/** 应用调度类型筛选 */
function applyScheduleFilter() {
  scheduleTypeFilter.value = draftScheduleType.value
  schedulePickerVisible.value = false
  fetchList({ reset: true })
}

/** 上拉加载下一页 */
function onLoadMore() {
  if (jobList.value.length >= total.value && total.value > 0) return
  fetchList()
}

/**
 * 启用/停用切换：先二次确认再提交（停用会中断定时调度，属于敏感操作）。
 * @param {object} job 任务对象
 */
function onToggleEnabled(job) {
  const nextEnabled = !job.enabled
  const actionText = nextEnabled ? '启动' : '停用'
  uni.showModal({
    title: `${actionText}任务`,
    content: `确定${actionText}「${job.taskName || job.taskKey}」吗？${nextEnabled ? '' : '停用后该任务不再定时调度。'}`,
    success: (res) => {
      if (!res.confirm) {
        // 用户取消：回弹开关状态（重新赋值触发视图刷新）
        job.enabled = !nextEnabled
        return
      }
      jobApi.changeJobStatus(job.taskId, nextEnabled)
        .then(() => {
          uni.showToast({ title: `${actionText}成功`, icon: 'success' })
          job.enabled = nextEnabled
        })
        .catch(() => {
          job.enabled = !nextEnabled
        })
    }
  })
}

/**
 * 立即执行一次任务。
 * @param {object} job 任务对象
 */
function onRunOnce(job) {
  uni.showModal({
    title: '执行一次',
    content: `确定立即执行「${job.taskName || job.taskKey}」吗？`,
    success: (res) => {
      if (!res.confirm) return
      uni.showLoading({ title: '提交中', mask: true })
      jobApi.runJob(job.taskId)
        .then(() => {
          uni.hideLoading()
          uni.showToast({ title: '已提交执行', icon: 'success' })
          // 稍后刷新列表让最近状态可见（任务执行需要时间）
          setTimeout(() => fetchList({ reset: true }), 1500)
        })
        .catch(() => {
          uni.hideLoading()
        })
    }
  })
}

/**
 * 跳转执行日志页（携带任务过滤条件与作用域参数）。
 * @param {object} job 任务对象
 */
function goLog(job) {
  const scopePart = scope.value === 'qtr' ? '&scope=qtr' : ''
  uni.navigateTo({
    url: `/pages/job/log?taskId=${job.taskId}&taskName=${encodeURIComponent(job.taskName || '')}${scopePart}`
  })
}

/**
 * 打开任务详情弹层（列表行数据足够展示，不再单独请求详情接口）。
 * @param {object} job 任务对象
 */
function openDetail(job) {
  detailJob.value = job
  detailVisible.value = true
}

/** 打开运行中任务弹层并加载数据 */
function openRunningPopup() {
  runningVisible.value = true
  loadRunningJobs()
}

/** 拉取运行中任务快照 */
async function loadRunningJobs() {
  runningLoading.value = true
  try {
    const res = await jobApi.listRunningJobs()
    const items = Array.isArray(res.data) ? res.data : []
    runningJobs.value = items
    runningCount.value = items.length
  } catch (error) {
    runningJobs.value = []
  } finally {
    runningLoading.value = false
  }
}

/**
 * 取消尚未开始执行的任务。
 * @param {object} item 运行中任务条目
 */
function confirmCancelRunning(item) {
  uni.showModal({
    title: '取消任务',
    content: `确定取消「${item.taskName || item.taskKey}」的待执行计划吗？`,
    success: (res) => {
      if (!res.confirm) return
      jobApi.cancelRunningJob(item.celeryTaskId).then(() => {
        uni.showToast({ title: '已取消', icon: 'success' })
        loadRunningJobs()
      })
    }
  })
}

/**
 * 终止已在运行的任务（写入停止标记并 revoke，任务入口会自行清理运行态）。
 * @param {object} item 运行中任务条目
 */
function confirmTerminateRunning(item) {
  uni.showModal({
    title: '终止任务',
    content: `确定终止「${item.taskName || item.taskKey}」吗？正在执行的任务将被中断。`,
    success: (res) => {
      if (!res.confirm) return
      jobApi.terminateRunningJob(item.celeryTaskId).then(() => {
        uni.showToast({ title: '已提交终止', icon: 'success' })
        loadRunningJobs()
      })
    }
  })
}

// 面板初始化（宿主首次激活本面板时调用一次）：按作用域装配接口并拉取首屏
function init() {
  if (props.scope === 'qtr' && scope.value !== 'qtr') {
    scope.value = 'qtr'
    jobApi = {
      listJob: listQtrJob,
      changeJobStatus: changeQtrJobStatus,
      runJob: runQtrJob,
      listRunningJobs: listQtrRunningJobs,
      cancelRunningJob: cancelQtrRunningJob,
      terminateRunningJob: terminateQtrRunningJob
    }
  }
  fetchList({ reset: true })
}

/**
 * 重置筛选与列表状态（服务切换后调用）。
 * 面板常驻挂载（v-show 切换），切服务后旧服务的搜索词与筛选条件还留在内存，
 * 不重置会带着旧条件查新服务的列表（数据串服务）。
 */
function resetForServerSwitch() {
  keyword.value = ''
  enabledFilter.value = null
  scheduleTypeFilter.value = ''
  draftEnabledFilter.value = null
  draftScheduleType.value = ''
  jobList.value = []
  pageNum.value = 1
  total.value = 0
  // 按新服务重新拉首屏（init 内含作用域装配，幂等）
  init()
}

/** 面板下拉刷新（宿主下拉事件转发） */
function refresh() {
  return Promise.resolve(fetchList({ reset: true }))
}

/** 面板触底加载下一页（宿主触底事件转发） */
function loadMore() {
  onLoadMore()
}

/** 供宿主调用的面板能力 */
defineExpose({ init, refresh, loadMore, resetForServerSwitch })
</script>

<style scoped>
.job-page {
  /* 面板高度由宿主内容区约束；内容超出走页面级滚动（宿主页滚动容器） */
  min-height: 100%;
  background-color: #f5f6fa;
  padding-bottom: 40rpx;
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
.filter-actions {
  display: flex;
  align-items: center;
  padding: 14rpx 24rpx;
  background-color: #ffffff;
  border-bottom: 1rpx solid #ebeef5;
}
.action-chip {
  display: flex;
  align-items: center;
  padding: 10rpx 22rpx;
  margin-right: 18rpx;
  border-radius: 30rpx;
  background-color: #f0f2f5;
  font-size: 26rpx;
  color: #606266;
}
.action-chip.active {
  background-color: #ecf5ff;
  color: #409eff;
  font-weight: 500;
}
.chip-arrow {
  margin-left: 8rpx;
  font-size: 20rpx;
}
.running-chip {
  margin-left: auto;
  margin-right: 0;
  background-color: #fdf6ec;
  color: #e6a23c;
}
/* 筛选/运行中/详情弹层（底部抽屉样式，与工单列表页一致） */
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
  max-height: 75vh;
  overflow-y: auto;
  background-color: #ffffff;
  border-radius: 24rpx 24rpx 0 0;
  padding: 32rpx 32rpx calc(32rpx + env(safe-area-inset-bottom));
  box-sizing: border-box;
}
/* 任务详情弹层专用：固定高度 + 纵向 flex，内部 scroll-view 定高滚动（与工单全部字段弹层同模式） */
.detail-body {
  height: 80vh;
  display: flex;
  flex-direction: column;
  overflow-y: hidden;
}
/* 滚动区 flex:1 + height:0 定高；overscroll-behavior 阻断滚动到顶/底后链式带动下方页面 */
.detail-scroll {
  flex: 1;
  height: 0;
}
.detail-scroll :deep(.uni-scroll-view) {
  overscroll-behavior: contain;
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
.picker-options {
  display: flex;
  flex-wrap: wrap;
}
.picker-option {
  padding: 12rpx 24rpx;
  margin: 0 16rpx 16rpx 0;
  border-radius: 8rpx;
  background-color: #f0f2f5;
  font-size: 26rpx;
  color: #606266;
}
.picker-option.selected {
  background-color: #409eff;
  color: #ffffff;
}
.popup-actions {
  display: flex;
  margin-top: 20rpx;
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
/* 运行中任务条目 */
.running-item {
  display: flex;
  align-items: center;
  padding: 20rpx 0;
  border-bottom: 1rpx solid #f0f2f5;
}
.running-main {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
}
.running-name {
  font-size: 28rpx;
  color: #303133;
  font-weight: 500;
}
.running-meta {
  margin-top: 6rpx;
  font-size: 24rpx;
  color: #909399;
}
.running-actions {
  margin-left: 16rpx;
}
.running-btn {
  padding: 10rpx 26rpx;
  border-radius: 30rpx;
  background-color: #f0f2f5;
  font-size: 26rpx;
  color: #606266;
}
.running-btn.danger {
  background-color: #fef0f0;
  color: #f56c6c;
}
/* 详情键值对 */
.detail-list {
  display: flex;
  flex-direction: column;
}
.detail-row {
  display: flex;
  margin-bottom: 18rpx;
}
.detail-label {
  width: 190rpx;
  flex-shrink: 0;
  font-size: 26rpx;
  color: #909399;
}
.detail-value {
  flex: 1;
  min-width: 0;
  font-size: 26rpx;
  color: #303133;
  word-break: break-all;
}
.detail-value.code {
  font-family: monospace;
  font-size: 24rpx;
  color: #606266;
}
/* 任务卡片 */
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
.job-key {
  display: block;
  margin-top: 8rpx;
  font-size: 24rpx;
  color: #909399;
  word-break: break-all;
}
.card-meta {
  display: flex;
  align-items: center;
  justify-content: space-between;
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
}
.enabled-tag {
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
.card-message {
  margin-top: 12rpx;
  padding: 12rpx 16rpx;
  background-color: #f8f9fb;
  border-radius: 8rpx;
}
.message-text {
  font-size: 24rpx;
  color: #606266;
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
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
.action-btn.warn {
  background-color: #fdf6ec;
  color: #e6a23c;
}
.empty-box {
  padding: 120rpx 0;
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
