<template>
  <view class="list-page">
    <!-- 顶部导航头：左菜单（工单管理/设置）+ 标题 + 右头像（个人中心） -->
    <page-header
      title="工单管理"
      :menu-items="headerMenuItems"
      @menu-select="onHeaderMenuSelect"
      @avatar-click="goMine"
    />

    <!-- 搜索栏（原生 input 实现，避免引入 uni-ui 依赖） -->
    <view class="search-bar">
      <view class="search-box">
        <text class="search-icon">🔍</text>
        <input
          v-model="keyword"
          class="search-input"
          confirm-type="search"
          placeholder="搜索工单编号/标题/描述"
          placeholder-class="input-placeholder"
          @confirm="onSearch"
        />
        <text v-if="keyword" class="search-clear" @click="onClearSearch">✕</text>
      </view>
    </view>

    <!-- 筛选/排序操作条：横向滚动，行尾固定「更多筛选」入口；筛选项增多不换行 -->
    <view class="filter-bar">
      <scroll-view class="filter-scroll" scroll-x :show-scrollbar="false">
        <view class="filter-scroll-inner">
          <view class="action-chip" :class="{ active: selectedStatuses.length }" @click="statusPickerVisible = true">
            <text>状态{{ selectedStatuses.length ? `(${selectedStatuses.length})` : '' }}</text>
            <text class="chip-arrow">▾</text>
          </view>
          <view class="action-chip" :class="{ active: selectedProcessStatuses.length }" @click="processPickerVisible = true">
            <text>日志/AI{{ selectedProcessStatuses.length ? `(${selectedProcessStatuses.length})` : '' }}</text>
            <text class="chip-arrow">▾</text>
          </view>
          <view class="action-chip" :class="{ active: selectedPriorities.length }" @click="priorityPickerVisible = true">
            <text>优先级{{ selectedPriorities.length ? `(${selectedPriorities.length})` : '' }}</text>
            <text class="chip-arrow">▾</text>
          </view>
          <view class="action-chip" :class="{ active: submitBeginDate || submitEndDate }" @click="openTimePicker">
            <text>{{ timeChipText }}</text>
            <text class="chip-arrow">▾</text>
          </view>
          <view class="action-chip" :class="{ active: sortChanged }" @click="openSortPicker">
            <text>{{ sortChipText }}</text>
            <text class="chip-arrow">▾</text>
          </view>
        </view>
      </scroll-view>
      <!-- 更多筛选入口：角标显示抽屉内已生效条件数 -->
      <view class="action-chip filter-entry" :class="{ active: drawerFilterCount > 0 }" @click="drawerVisible = true">
        <text>筛选{{ drawerFilterCount ? `·${drawerFilterCount}` : '' }}</text>
        <text class="chip-arrow">▸</text>
      </view>
      <!-- 保存默认筛选入口：把当前筛选条件存为打开页面时的默认（按账号生效，web/App 共用） -->
      <view class="action-chip filter-entry" @click="saveTicketFilterConfig">
        <text>存默认</text>
      </view>
    </view>

    <!-- 工单状态多选弹层 -->
    <view v-if="statusPickerVisible" class="popup-mask" @click="statusPickerVisible = false">
      <view class="picker-body" @click.stop>
        <view class="picker-head">
          <text class="picker-title">工单状态（可多选）</text>
          <text class="picker-clear" @click="selectedStatuses = []">清空</text>
        </view>
        <view class="picker-options">
          <view
            v-for="option in statusFilters"
            :key="option.value"
            class="picker-option"
            :class="{ selected: option.value && selectedStatuses.includes(option.value) }"
            @click="toggleMultiValue(selectedStatuses, option.value)"
          >
            <text>{{ option.label }}</text>
          </view>
        </view>
        <view class="popup-actions">
          <button class="popup-btn" @click="statusPickerVisible = false">取消</button>
          <button class="popup-btn primary" @click="applyStatusFilter">确定</button>
        </view>
      </view>
    </view>

    <!-- 日志/AI 进度多选弹层 -->
    <view v-if="processPickerVisible" class="popup-mask" @click="processPickerVisible = false">
      <view class="picker-body" @click.stop>
        <view class="picker-head">
          <text class="picker-title">日志/AI 进度（可多选）</text>
          <text class="picker-clear" @click="selectedProcessStatuses = []">清空</text>
        </view>
        <view class="picker-options">
          <view
            v-for="option in processStatusFilters"
            :key="option.value"
            class="picker-option"
            :class="{ selected: option.value && selectedProcessStatuses.includes(option.value) }"
            @click="toggleMultiValue(selectedProcessStatuses, option.value)"
          >
            <text>{{ option.label }}</text>
          </view>
        </view>
        <view class="popup-actions">
          <button class="popup-btn" @click="processPickerVisible = false">取消</button>
          <button class="popup-btn primary" @click="applyProcessFilter">确定</button>
        </view>
      </view>
    </view>

    <!-- 排序设置弹层 -->
    <view v-if="sortPickerVisible" class="popup-mask" @click="sortPickerVisible = false">
      <view class="picker-body" @click.stop>
        <view class="picker-head">
          <text class="picker-title">排序设置</text>
          <text class="picker-clear" @click="resetSort">恢复默认</text>
        </view>
        <view class="form-item">
          <text class="form-label">排序字段</text>
          <view class="picker-options">
            <view
              v-for="option in SORT_FIELD_OPTIONS"
              :key="option.value"
              class="picker-option"
              :class="{ selected: draftSortField === option.value }"
              @click="draftSortField = option.value"
            >
              <text>{{ option.label }}</text>
            </view>
          </view>
        </view>
        <view class="form-item">
          <text class="form-label">排序方式</text>
          <view class="picker-options">
            <view
              class="picker-option"
              :class="{ selected: draftSortOrder === 'desc' }"
              @click="draftSortOrder = 'desc'"
            >
              <text>降序（最新在前）</text>
            </view>
            <view
              class="picker-option"
              :class="{ selected: draftSortOrder === 'asc' }"
              @click="draftSortOrder = 'asc'"
            >
              <text>升序（最早在前）</text>
            </view>
          </view>
        </view>
        <view class="popup-actions">
          <button class="popup-btn" @click="sortPickerVisible = false">取消</button>
          <button class="popup-btn primary" @click="applySort">确定</button>
        </view>
      </view>
    </view>

    <!-- 内部优先级多选弹层 -->
    <view v-if="priorityPickerVisible" class="popup-mask" @click="priorityPickerVisible = false">
      <view class="picker-body" @click.stop>
        <view class="picker-head">
          <text class="picker-title">内部优先级（可多选）</text>
          <text class="picker-clear" @click="selectedPriorities = []">清空</text>
        </view>
        <view class="picker-options">
          <view
            v-for="option in priorityFilters"
            :key="option.value"
            class="picker-option"
            :class="{ selected: selectedPriorities.includes(option.value) }"
            @click="toggleMultiValue(selectedPriorities, option.value)"
          >
            <text>{{ option.label }}</text>
          </view>
        </view>
        <view class="popup-actions">
          <button class="popup-btn" @click="priorityPickerVisible = false">取消</button>
          <button class="popup-btn primary" @click="applyPriorityFilter">确定</button>
        </view>
      </view>
    </view>

    <!-- 提交时间范围弹层：快捷选项 + 自定义起止日期 -->
    <view v-if="timePickerVisible" class="popup-mask" @click="timePickerVisible = false">
      <view class="picker-body" @click.stop>
        <view class="picker-head">
          <text class="picker-title">提交时间范围</text>
          <text class="picker-clear" @click="clearTimeRange">清空</text>
        </view>
        <view class="form-item">
          <text class="form-label">快捷选择</text>
          <view class="picker-options">
            <view
              v-for="option in TIME_QUICK_OPTIONS"
              :key="option.key"
              class="picker-option"
              :class="{ selected: isQuickRangeSelected(option) }"
              @click="applyQuickRange(option)"
            >
              <text>{{ option.label }}</text>
            </view>
          </view>
        </view>
        <view class="form-item">
          <text class="form-label">自定义</text>
          <view class="time-range-row">
            <picker mode="date" :value="submitBeginDate" @change="onBeginDateChange">
              <view class="time-picker-box">
                <text :class="submitBeginDate ? 'time-value' : 'time-placeholder'">
                  {{ submitBeginDate || '开始日期' }}
                </text>
              </view>
            </picker>
            <text class="time-range-sep">至</text>
            <picker mode="date" :value="submitEndDate" @change="onEndDateChange">
              <view class="time-picker-box">
                <text :class="submitEndDate ? 'time-value' : 'time-placeholder'">
                  {{ submitEndDate || '结束日期' }}
                </text>
              </view>
            </picker>
          </view>
        </view>
        <view class="popup-actions">
          <button class="popup-btn" @click="timePickerVisible = false">取消</button>
          <button class="popup-btn primary" @click="applyTimeFilter">确定</button>
        </view>
      </view>
    </view>

    <!-- 更多筛选抽屉：外部工单号/项目/模块Code/人员（低频筛选统一收口） -->
    <ticket-filter-drawer
      :visible="drawerVisible"
      :initial="appliedFilters"
      @apply="onDrawerApply"
      @close="drawerVisible = false"
    />

    <!-- 工单列表：滚动到底自动加载下一页 -->
    <scroll-view
      class="ticket-scroll"
      scroll-y
      refresher-enabled
      :refresher-triggered="refreshing"
      @refresherrefresh="onRefresh"
      @scrolltolower="onLoadMore"
    >
      <view
        v-for="ticket in ticketList"
        :key="ticket.ticketId"
        class="ticket-card"
        @click="goDetail(ticket)"
      >
        <view class="card-top">
          <text class="ticket-no">{{ ticket.ticketNo }}</text>
          <view class="status-tag" :class="`tag-${statusColorType(ticket.status)}`">
            <text>{{ statusLabel(ticket.status) }}</text>
          </view>
        </view>
        <text class="ticket-title">{{ ticket.title }}</text>
        <view class="card-bottom">
          <view class="meta-left">
            <text
              v-if="ticket.internalPriority"
              class="priority-tag"
              :style="{ color: priorityColor(ticket.internalPriority) }"
            >{{ ticket.internalPriority }}</text>
            <text class="meta-text">{{ ticket.moduleName || '未分模块' }}</text>
          </view>
          <text class="meta-text">{{ ticket.currentAssigneeName || '未分配' }}</text>
        </view>
        <view class="card-bottom card-sub">
          <text class="meta-text">提交：{{ formatTime(ticket.submitTime) }}</text>
          <view class="meta-right">
            <text class="meta-text">{{ ticket.merchantName || '' }}</text>
            <view
              v-if="ticket.processStatus"
              class="status-tag process-tag"
              :class="`tag-${processColorType(ticket.processStatus)}`"
            >
              <text>{{ processLabel(ticket.processStatus) }}</text>
            </view>
          </view>
        </view>
      </view>

      <!-- 空态 / 加载态 / 没有更多 -->
      <view v-if="!loading && ticketList.length === 0" class="empty-box">
        <text class="empty-text">{{ emptyText }}</text>
      </view>
      <view v-else class="load-more-box">
        <text class="load-more-text">{{ loadMoreText }}</text>
      </view>
    </scroll-view>
  </view>
</template>

<script setup>
/**
 * 工单列表页。
 * 功能：
 * - 顶部自绘导航头（page-header 组件）：左侧菜单按钮展开「工单管理/设置」菜单，
 *   右侧头像进个人中心；替代系统导航栏
 * - 下拉刷新 / 上拉分页（后端 pageNum/pageSize 分页，rows + total 结构）
 * - 顶部关键字搜索（匹配工单编号/标题/描述/根因/方案，软键盘搜索键触发）
 * - 筛选操作条：横向滚动 chips（状态/日志AI/优先级/提交时间/排序）+ 行尾「更多筛选」入口，
 *   筛选项增多时横向滑动、不换行；入口角标显示抽屉内已生效条件数
 * - 多选筛选底部弹层：工单状态（优先用后端 workflow 动态配置）、日志AI进度、内部优先级，
 *   确定后按逗号拼接传后端（statuses / processStatuses / internalPriorities）
 * - 提交时间范围：快捷区间（今天/近7天/近30天/本月）+ 自定义起止日期（submitBeginTime/submitEndTime）
 * - 更多筛选抽屉（ticket-filter-drawer 组件）：外部工单号（ticketNo 模糊）、项目（projectIds）、
 *   模块Code（moduleCodes）、当前处理人/提单人/内部负责人（选项命中按ID精确查询，手输姓名按姓名模糊查询）
 * - 排序设置：排序字段 + 升降序，默认提交时间降序（与 web 端一致）
 * - 点击卡片进入详情页
 * 数据接口：GET /ticket/list、GET /ticket/workflow/config（选项接口见筛选抽屉组件）
 */
import { ref, computed } from 'vue'
import { onShow, onPullDownRefresh } from '@dcloudio/uni-app'
import { listTicket, getTicketWorkflow } from '../../api/ticket'
import { getCurrentUserConfig, saveCurrentUserConfig } from '../../api/userConfig'
import {
  TICKET_STATUS_OPTIONS,
  TICKET_PROCESS_STATUS_OPTIONS,
  PRIORITY_OPTIONS,
  getTicketStatusLabel,
  getTicketStatusColorType,
  getProcessStatusLabel,
  getProcessStatusColorType,
  getPriorityColor,
  ROUTE_MINE,
  ROUTE_SETTINGS,
  ROUTE_JOB_LIST,
  ROUTE_QTR_JOB_LIST,
  ROUTE_SYNCOPS,
  ROUTE_CASE_INDEX
} from '../../constants'
import { isLoggedIn, getServerUrl } from '../../utils/storage'
import { hasPermi } from '../../utils/permission'

const PAGE_SIZE = 20

// 顶部菜单项（page-header 菜单按钮展开后显示）。
// 按登录用户权限过滤；权限快照缺失时全部展示，由后端 403 兜底（见 utils/permission.js）。
const headerMenuItems = ref([])

/** 依据权限重建顶部菜单项（onShow 时调用，登录/切服后自动生效） */
function rebuildHeaderMenu() {
  headerMenuItems.value = [
    { key: 'ticket', label: '工单管理', visible: true },
    { key: 'job', label: '定时任务', visible: hasPermi('monitor:job:list') },
    // QTR 业务任务与系统级定时任务共用页面（scope=qtr），权限码不同（qtr:job:*）
    { key: 'qtrjob', label: 'QTR任务', visible: hasPermi('qtr:job:list') },
    { key: 'syncops', label: '同步操作', visible: hasPermi('ticket:sync:config:list') },
    {
      key: 'case',
      label: '用例执行',
      // 列表/报告/执行任一权限即可进入（页面内按能力降级），权限未知时由后端 403 兜底
      visible: hasPermi('hrm:case:run') || hasPermi('hrm:report:list') || hasPermi('hrm:history:list')
    },
    { key: 'settings', label: '设置', visible: true }
  ].filter((item) => item.visible)
}

// 排序字段选项（label 供展示，value 为后端 sort_map 白名单键）
const SORT_FIELD_OPTIONS = [
  { label: '提交时间', value: 'submitTime' },
  { label: '创建时间', value: 'createTime' },
  { label: '更新时间', value: 'updateTime' },
  { label: '内部优先级', value: 'internalPriority' },
  { label: '当前处理人', value: 'currentAssigneeName' },
  { label: '解决时间', value: 'resolvedAt' },
  { label: '关闭时间', value: 'closedAt' },
  { label: '处理总耗时', value: 'totalProcessSeconds' }
]

// 动态状态选项（workflow 配置），null 表示尚未加载、使用默认枚举
const workflowStatusOptions = ref(null)
// workflow 配置是否已尝试加载过（含失败，防重复请求）
const workflowLoaded = ref(false)

// 状态筛选条选项（弹层内使用，含「全部」语义由空选集表达，故不额外加全部项）
const statusFilters = computed(() => workflowStatusOptions.value || TICKET_STATUS_OPTIONS)

// 日志/AI 处理状态筛选选项
const processStatusFilters = TICKET_PROCESS_STATUS_OPTIONS

// 内部优先级筛选选项（复用全局 PRIORITY_OPTIONS 常量，P0-P4）
const priorityFilters = PRIORITY_OPTIONS.map((value) => ({ label: value, value }))

// 提交时间快捷选项：key 用于回显命中态，days/month 标记计算规则
const TIME_QUICK_OPTIONS = [
  { key: 'today', label: '今天' },
  { key: 'week', label: '近7天' },
  { key: 'month30', label: '近30天' },
  { key: 'thisMonth', label: '本月' }
]

const keyword = ref('')
// 多选筛选：已确定生效的值集合（弹层草稿另存，确定才应用）
const selectedStatuses = ref([])
const selectedProcessStatuses = ref([])
const selectedPriorities = ref([])
// 弹层可见性
const statusPickerVisible = ref(false)
const processPickerVisible = ref(false)
const priorityPickerVisible = ref(false)
const timePickerVisible = ref(false)
const sortPickerVisible = ref(false)
// 排序：生效值 + 弹层草稿值
const sortField = ref('submitTime')
const sortOrder = ref('desc')
const draftSortField = ref('submitTime')
const draftSortOrder = ref('desc')
// 提交时间范围（YYYY-MM-DD，空串表示不限）
const submitBeginDate = ref('')
const submitEndDate = ref('')
// 更多筛选抽屉：可见性 + 已生效筛选（抽屉点查询才应用）
const drawerVisible = ref(false)
const appliedFilters = ref({
  ticketNo: '',
  projectIds: [],
  moduleCodes: [],
  assignee: null,
  reporter: null,
  internalOwner: null
})

// === 默认筛选配置（sys_user_config：ticket/ticket_list_filters，web/App 共用同一配置） ===
const FILTER_CONFIG_TYPE = 'ticket'
const FILTER_CONFIG_KEY = 'ticket_list_filters'

/**
 * 收集当前筛选条件为可保存的配置值（与 web 端 useTicketList.collectFilterConfigValue 同构）：
 * filters 存多选/单选/外部工单号/时间范围，web 端字段同名。
 * @returns {object} { filters, submitTimeRange }
 */
function collectFilterConfigValue() {
  return {
    filters: {
      statuses: [...selectedStatuses.value],
      processStatuses: [...selectedProcessStatuses.value],
      internalPriorities: [...selectedPriorities.value],
      ticketNo: appliedFilters.value.ticketNo || '',
      projectIds: [...(appliedFilters.value.projectIds || [])],
      moduleCodes: [...(appliedFilters.value.moduleCodes || [])],
      assignee: appliedFilters.value.assignee,
      reporter: appliedFilters.value.reporter,
      internalOwner: appliedFilters.value.internalOwner
    },
    submitTimeRange: [submitBeginDate.value || '', submitEndDate.value || '']
  }
}

/**
 * 应用默认筛选配置（与 web 端保存的结构互认；App 只读取自己关心的字段）。
 * @param {object} configValue { filters: {...}, submitTimeRange: [begin, end] }
 */
function applyFilterConfigValue(configValue) {
  if (!configValue || typeof configValue !== 'object') return
  const filters = configValue.filters && typeof configValue.filters === 'object' ? configValue.filters : {}
  selectedStatuses.value = Array.isArray(filters.statuses) ? [...filters.statuses] : []
  selectedProcessStatuses.value = Array.isArray(filters.processStatuses) ? [...filters.processStatuses] : []
  selectedPriorities.value = Array.isArray(filters.internalPriorities) ? [...filters.internalPriorities] : []
  appliedFilters.value = {
    ticketNo: String(filters.ticketNo || ''),
    projectIds: Array.isArray(filters.projectIds) ? [...filters.projectIds] : [],
    moduleCodes: Array.isArray(filters.moduleCodes) ? [...filters.moduleCodes] : [],
    assignee: filters.assignee && typeof filters.assignee === 'object' ? filters.assignee : null,
    reporter: filters.reporter && typeof filters.reporter === 'object' ? filters.reporter : null,
    internalOwner: filters.internalOwner && typeof filters.internalOwner === 'object' ? filters.internalOwner : null
  }
  if (Array.isArray(configValue.submitTimeRange) && configValue.submitTimeRange.length === 2) {
    submitBeginDate.value = configValue.submitTimeRange[0] || ''
    submitEndDate.value = configValue.submitTimeRange[1] || ''
  }
}

/**
 * 加载用户默认筛选配置并应用（仅在首次进入且列表未加载时调用一次）。
 * 配置不存在或接口失败时保持内置默认，不阻塞列表加载。
 */
async function loadTicketFilterConfig() {
  try {
    const res = await getCurrentUserConfig(FILTER_CONFIG_TYPE, FILTER_CONFIG_KEY)
    if (res && res.data && res.data.configValue) {
      applyFilterConfigValue(res.data.configValue)
    }
  } catch (e) {
    console.warn('[list] 默认筛选配置加载失败，使用内置默认', e)
  }
}

/**
 * 保存当前筛选条件为默认配置：二次确认后覆盖保存（按账号生效，web/App 共用）。
 */
function saveTicketFilterConfig() {
  uni.showModal({
    title: '保存默认筛选',
    content: '将把当前筛选条件保存为您打开工单列表时的默认筛选（按账号生效，App 与网页端共用）。已有默认筛选会被覆盖，是否继续？',
    confirmText: '保存',
    success: async (res) => {
      if (!res.confirm) return
      try {
        await saveCurrentUserConfig({
          configType: FILTER_CONFIG_TYPE,
          configKey: FILTER_CONFIG_KEY,
          configValue: collectFilterConfigValue(),
          remark: '工单列表默认筛选配置（web/app 共用）'
        })
        uni.showToast({ title: '已保存，下次打开生效', icon: 'none' })
      } catch (e) {
        uni.showToast({ title: e.message || '保存失败', icon: 'none' })
      }
    }
  })
}

const ticketList = ref([])
const pageNum = ref(1)
const total = ref(0)
const loading = ref(false)
const refreshing = ref(false)
const finished = ref(false) // 是否已加载完全部
const errorText = ref('')

const emptyText = computed(() => errorText.value || '暂无工单')
/** 排序是否偏离默认（用于筛选条高亮） */
const sortChanged = computed(() => sortField.value !== 'submitTime' || sortOrder.value !== 'desc')
/** 排序 chip 文案：字段 + 方向 */
const sortChipText = computed(() => {
  const field = SORT_FIELD_OPTIONS.find((item) => item.value === sortField.value)
  return `${field ? field.label : sortField.value}${sortOrder.value === 'asc' ? '↑' : '↓'}`
})
const loadMoreText = computed(() => {
  if (loading.value) return '加载中…'
  if (finished.value) return ticketList.value.length ? '— 没有更多了 —' : ''
  return '上拉加载更多'
})
/** 更多筛选抽屉已生效条件数（用于入口角标） */
const drawerFilterCount = computed(() => {
  const filters = appliedFilters.value
  let count = 0
  if (String(filters.ticketNo || '').trim()) count += 1
  count += (filters.projectIds || []).length
  count += (filters.moduleCodes || []).length
  if (filters.assignee) count += 1
  if (filters.reporter) count += 1
  if (filters.internalOwner) count += 1
  return count
})
/** 时间筛选 chip 文案：未选显示「时间」，已选显示 MM-DD~MM-DD */
const timeChipText = computed(() => {
  if (!submitBeginDate.value && !submitEndDate.value) return '时间'
  return `${shortDate(submitBeginDate.value) || '…'}~${shortDate(submitEndDate.value) || '…'}`
})

/** 日期补零：YYYY-MM-DD 生成 */
function pad2(n) {
  return String(n).padStart(2, '0')
}
/** Date 转本地 YYYY-MM-DD 字符串 */
function toDateStr(date) {
  return `${date.getFullYear()}-${pad2(date.getMonth() + 1)}-${pad2(date.getDate())}`
}
/** YYYY-MM-DD 转 MM-DD（用于 chip 摘要，异常值原样返回） */
function shortDate(value) {
  if (!value) return ''
  const matched = String(value).match(/^\d{4}-(\d{2}-\d{2})$/)
  return matched ? matched[1] : String(value)
}
/** 今天（本地时区）YYYY-MM-DD */
function todayStr() {
  return toDateStr(new Date())
}
/** N 天前的 YYYY-MM-DD（含今天为第 0 天） */
function daysAgoStr(days) {
  const date = new Date()
  date.setDate(date.getDate() - days)
  return toDateStr(date)
}
/** 本月第一天 YYYY-MM-DD */
function monthStartStr() {
  const now = new Date()
  return `${now.getFullYear()}-${pad2(now.getMonth() + 1)}-01`
}

/**
 * 多选切换：值存在则移除，不存在则追加。
 * 模板中传入的 selectedStatuses 已被自动解包为普通数组，直接操作该数组即可。
 * @param {string[]} list 解包后的响应式数组
 * @param {string} value 选项值（空值选项不处理）
 */
function toggleMultiValue(list, value) {
  if (!value || !Array.isArray(list)) return
  const index = list.indexOf(value)
  if (index >= 0) {
    list.splice(index, 1)
  } else {
    list.push(value)
  }
}

/** 状态编码转中文标签：优先动态 workflow 配置，未命中回退默认枚举，再回退原值 */
function statusLabel(value) {
  const dynamic = workflowStatusOptions.value
  if (dynamic) {
    const found = dynamic.find((item) => item.value === value)
    if (found) return found.label
  }
  return getTicketStatusLabel(value)
}
/** 状态编码转标签配色类名：先动态配置，回退默认映射 */
function statusColorType(value) {
  const dynamic = workflowStatusOptions.value
  if (dynamic) {
    const found = dynamic.find((item) => item.value === value)
    if (found && found.type) return found.type
  }
  return getTicketStatusColorType(value)
}
/** 处理状态编码转中文标签 */
function processLabel(value) {
  return getProcessStatusLabel(value)
}
/** 处理状态编码转配色类名 */
function processColorType(value) {
  return getProcessStatusColorType(value)
}
/** 优先级取色 */
function priorityColor(value) {
  return getPriorityColor(value)
}
/** 时间格式化为 MM-DD HH:mm（列表场景不需要年份） */
function formatTime(value) {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  const pad = (n) => String(n).padStart(2, '0')
  return `${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/**
 * 加载工作流动态状态配置。
 * 成功后把后端状态节点归一化为 { label, value, type } 列表（对齐 web 端 normalizeWorkflowStatusOptions）；
 * 失败（权限不足/接口异常）保持 null，继续用本地默认枚举兜底。
 */
async function loadWorkflowStatus() {
  try {
    const result = await getTicketWorkflow()
    const statuses = result.data && result.data.statuses ? result.data.statuses : []
    const options = statuses
      .map((item) => {
        const value = String(item.code || '').trim()
        if (!value) return null
        const fallback = TICKET_STATUS_OPTIONS.find((option) => option.value === value)
        return {
          label: String(item.name || (fallback && fallback.label) || value).trim(),
          value,
          type: (fallback && fallback.type) || 'info',
          orderNum: Number(item.orderNum != null ? item.orderNum : item.order_num || 0)
        }
      })
      .filter(Boolean)
      .sort((a, b) => a.orderNum - b.orderNum)
    workflowStatusOptions.value = options.length ? options : null
  } catch (e) {
    console.warn('[list] 工作流配置加载失败，使用默认状态枚举', e)
    workflowStatusOptions.value = null
  }
}

/**
 * 拉取列表数据。
 * @param {object} opts reset=true 时回到第一页（搜索、筛选、刷新场景）
 */
async function fetchList({ reset = false } = {}) {
  if (loading.value) return
  if (!reset && finished.value) return
  if (!getServerUrl()) {
    errorText.value = '未设置服务器地址，请在“我的”页设置'
    return
  }
  loading.value = true
  errorText.value = ''
  if (reset) {
    pageNum.value = 1
    finished.value = false
  }
  try {
    const query = {
      pageNum: pageNum.value,
      pageSize: PAGE_SIZE,
      sortField: sortField.value,
      sortOrder: sortOrder.value
    }
    if (keyword.value.trim()) query.keyword = keyword.value.trim()
    // 多选筛选按后端约定逗号拼接（statuses / processStatuses / internalPriorities 等）
    if (selectedStatuses.value.length) query.statuses = selectedStatuses.value.join(',')
    if (selectedProcessStatuses.value.length) query.processStatuses = selectedProcessStatuses.value.join(',')
    if (selectedPriorities.value.length) query.internalPriorities = selectedPriorities.value.join(',')
    // 提交时间范围：日期补全为整天（后端 submit_begin_time/submit_end_time 为 datetime）
    if (submitBeginDate.value) query.submitBeginTime = `${submitBeginDate.value} 00:00:00`
    if (submitEndDate.value) query.submitEndTime = `${submitEndDate.value} 23:59:59`
    // 更多筛选（抽屉）：外部工单号 / 项目 / 模块Code / 人员
    const filters = appliedFilters.value
    if (String(filters.ticketNo || '').trim()) query.ticketNo = String(filters.ticketNo).trim()
    if (filters.projectIds && filters.projectIds.length) query.projectIds = filters.projectIds.join(',')
    if (filters.moduleCodes && filters.moduleCodes.length) query.moduleCodes = filters.moduleCodes.join(',')
    // 人员：选项命中按 ID 精确查询，手输姓名按姓名模糊查询（与抽屉组件解析结果保持一致）
    if (filters.assignee) {
      if (filters.assignee.value) query.currentAssigneeId = filters.assignee.value
      else if (filters.assignee.text) query.currentAssigneeName = filters.assignee.text
    }
    if (filters.reporter) {
      if (filters.reporter.value) query.reporterId = filters.reporter.value
      else if (filters.reporter.text) query.reporterName = filters.reporter.text
    }
    if (filters.internalOwner) {
      if (filters.internalOwner.value) query.internalOwnerId = filters.internalOwner.value
      else if (filters.internalOwner.text) query.internalOwnerName = filters.internalOwner.text
    }
    const result = await listTicket(query)
    const rows = result.rows || []
    total.value = result.total || 0
    if (reset) {
      ticketList.value = rows
    } else {
      ticketList.value = ticketList.value.concat(rows)
    }
    // 加载满一页但未达到总数时才有下一页
    finished.value = ticketList.value.length >= total.value || rows.length < PAGE_SIZE
    if (!finished.value) pageNum.value += 1
  } catch (e) {
    errorText.value = e.message || '加载失败，请下拉重试'
  } finally {
    loading.value = false
    refreshing.value = false
  }
}

// 搜索防抖定时器
let searchTimer = null
/** 搜索输入防抖后自动搜索 */
function onSearchInput() {
  clearTimeout(searchTimer)
  searchTimer = setTimeout(() => {
    fetchList({ reset: true })
  }, 500)
}
/** 清空搜索关键字并重查 */
function onClearSearch() {
  keyword.value = ''
  clearTimeout(searchTimer)
  fetchList({ reset: true })
}

/** 搜索确认（软键盘搜索键） */
function onSearch() {
  clearTimeout(searchTimer)
  fetchList({ reset: true })
}

/** 应用工单状态多选筛选（弹层确定） */
function applyStatusFilter() {
  statusPickerVisible.value = false
  fetchList({ reset: true })
}

/** 应用日志/AI 进度多选筛选（弹层确定） */
function applyProcessFilter() {
  processPickerVisible.value = false
  fetchList({ reset: true })
}

/** 应用内部优先级多选筛选（弹层确定） */
function applyPriorityFilter() {
  priorityPickerVisible.value = false
  fetchList({ reset: true })
}

/** 打开提交时间范围弹层 */
function openTimePicker() {
  timePickerVisible.value = true
}

/** 清空提交时间范围（弹层内清空按钮，立即生效于草稿） */
function clearTimeRange() {
  submitBeginDate.value = ''
  submitEndDate.value = ''
}

/** 判断快捷选项是否与当前草稿区间完全一致（用于高亮） */
function isQuickRangeSelected(option) {
  const range = quickRangeDates(option)
  return !!range && range.begin === submitBeginDate.value && range.end === submitEndDate.value
}

/** 计算快捷选项对应区间：不在枚举内的 key 返回 null */
function quickRangeDates(option) {
  const today = todayStr()
  switch (option.key) {
    case 'today':
      return { begin: today, end: today }
    case 'week':
      return { begin: daysAgoStr(6), end: today }
    case 'month30':
      return { begin: daysAgoStr(29), end: today }
    case 'thisMonth':
      return { begin: monthStartStr(), end: today }
    default:
      return null
  }
}

/** 应用快捷时间区间：填充起止日期草稿（点确定才查询） */
function applyQuickRange(option) {
  const range = quickRangeDates(option)
  if (!range) return
  submitBeginDate.value = range.begin
  submitEndDate.value = range.end
}

/** 开始日期选择回调（picker 返回 e.detail.value = YYYY-MM-DD） */
function onBeginDateChange(e) {
  submitBeginDate.value = e.detail.value || ''
}

/** 结束日期选择回调 */
function onEndDateChange(e) {
  submitEndDate.value = e.detail.value || ''
}

/** 应用提交时间范围（弹层确定） */
function applyTimeFilter() {
  timePickerVisible.value = false
  fetchList({ reset: true })
}

/** 应用更多筛选抽屉：保存已生效筛选并重新查询 */
function onDrawerApply(payload) {
  appliedFilters.value = {
    ticketNo: payload.ticketNo || '',
    projectIds: payload.projectIds || [],
    moduleCodes: payload.moduleCodes || [],
    assignee: payload.assignee || null,
    reporter: payload.reporter || null,
    internalOwner: payload.internalOwner || null
  }
  drawerVisible.value = false
  fetchList({ reset: true })
}

/** 应用排序设置（弹层确定） */
function applySort() {
  sortField.value = draftSortField.value
  sortOrder.value = draftSortOrder.value
  sortPickerVisible.value = false
  fetchList({ reset: true })
}

/** 恢复默认排序（提交时间降序） */
function resetSort() {
  draftSortField.value = 'submitTime'
  draftSortOrder.value = 'desc'
}

/** 打开排序弹层时同步草稿值为当前生效值 */
function openSortPicker() {
  draftSortField.value = sortField.value
  draftSortOrder.value = sortOrder.value
  sortPickerVisible.value = true
}

/** 下拉刷新 */
function onRefresh() {
  refreshing.value = true
  fetchList({ reset: true })
}

/** 上拉加载下一页 */
function onLoadMore() {
  fetchList()
}

/** 进入工单详情页 */
function goDetail(ticket) {
  uni.navigateTo({
    url: `/pages/ticket/detail?ticketId=${ticket.ticketId}`
  })
}

/**
 * 顶部菜单项点击。
 * 工单管理为本页（收起菜单即可）；定时任务/同步操作/用例执行/设置分别跳对应页面。
 * @param {string} key 菜单项 key
 */
function onHeaderMenuSelect(key) {
  if (key === 'settings') {
    uni.navigateTo({ url: ROUTE_SETTINGS })
  } else if (key === 'job') {
    uni.navigateTo({ url: ROUTE_JOB_LIST })
  } else if (key === 'qtrjob') {
    uni.navigateTo({ url: ROUTE_QTR_JOB_LIST })
  } else if (key === 'syncops') {
    uni.navigateTo({ url: ROUTE_SYNCOPS })
  } else if (key === 'case') {
    uni.navigateTo({ url: ROUTE_CASE_INDEX })
  }
}

/** 顶部头像点击：进个人中心 */
function goMine() {
  uni.navigateTo({ url: ROUTE_MINE })
}

// 默认筛选配置加载标记：仅首次进入加载一次（应用后按配置拉首屏列表）
let filterConfigLoaded = false

// 每次显示页面时未加载过则加载（从详情返回时如果列表已有数据不重复请求）
onShow(() => {
  // 未登录直接跳登录页（App.vue 已处理主链路，这里兜底）
  if (!isLoggedIn()) {
    uni.reLaunch({ url: '/pages/login/login' })
    return
  }
  // 重建顶部菜单（登录/切服后权限变化时自动生效）
  rebuildHeaderMenu()
  // 动态状态配置只拉一次（失败不重试，回退默认枚举）
  if (workflowStatusOptions.value === null && !workflowLoaded.value) {
    workflowLoaded.value = true
    loadWorkflowStatus()
  }
  if (ticketList.value.length === 0 && !loading.value) {
    // 首次进入：先应用用户默认筛选配置（失败/缺失用内置默认），再拉首屏列表
    const firstLoad = filterConfigLoaded ? Promise.resolve() : loadTicketFilterConfig().finally(() => { filterConfigLoaded = true })
    firstLoad.then(() => fetchList({ reset: true }))
  }
})
</script>

<style scoped>
.list-page {
  display: flex;
  flex-direction: column;
  height: 100vh;
  background-color: #f5f6fa;
}
/* 自绘导航头下方内容自然排布；H5 端补偿状态栏高度由组件内处理 */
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
/* 筛选/排序操作条：横向滚动区 + 行尾固定「更多筛选」入口，筛选项增多不换行 */
.filter-bar {
  display: flex;
  align-items: center;
  padding: 14rpx 24rpx;
  background-color: #ffffff;
  border-bottom: 1rpx solid #ebeef5;
}
.filter-scroll {
  flex: 1;
  white-space: nowrap;
}
.filter-scroll-inner {
  display: inline-flex;
  align-items: center;
}
.action-chip {
  display: inline-flex;
  align-items: center;
  flex-shrink: 0;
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
/* 行尾固定筛选入口：不参与横向滚动 */
.filter-entry {
  margin-right: 0;
}
.chip-arrow {
  margin-left: 8rpx;
  font-size: 20rpx;
}
/* 时间范围弹层：起止日期选择行 */
.time-range-row {
  display: flex;
  align-items: center;
}
.time-picker-box {
  min-width: 200rpx;
  height: 76rpx;
  padding: 0 20rpx;
  display: flex;
  align-items: center;
  background-color: #f5f6fa;
  border-radius: 12rpx;
  font-size: 26rpx;
}
.time-value {
  color: #303133;
}
.time-placeholder {
  color: #c0c4cc;
}
.time-range-sep {
  margin: 0 16rpx;
  font-size: 26rpx;
  color: #909399;
}
/* 多选/排序弹层 */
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
.form-item {
  margin-bottom: 24rpx;
}
.form-label {
  display: block;
  font-size: 26rpx;
  color: #606266;
  margin-bottom: 12rpx;
}
.ticket-scroll {
  flex: 1;
  overflow: hidden;
}
.ticket-card {
  margin: 20rpx 24rpx 0;
  padding: 24rpx;
  background-color: #ffffff;
  border-radius: 16rpx;
}
.card-top {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.ticket-no {
  font-size: 24rpx;
  color: #909399;
}
.status-tag {
  padding: 4rpx 16rpx;
  border-radius: 8rpx;
  font-size: 22rpx;
}
.tag-info {
  background-color: #f0f2f5;
  color: #909399;
}
.tag-warning {
  background-color: #fdf6ec;
  color: #e6a23c;
}
.tag-success {
  background-color: #f0f9eb;
  color: #67c23a;
}
.tag-danger {
  background-color: #fef0f0;
  color: #f56c6c;
}
.tag-primary {
  background-color: #ecf5ff;
  color: #409eff;
}
.ticket-title {
  display: block;
  margin-top: 16rpx;
  font-size: 30rpx;
  color: #303133;
  font-weight: 500;
  /* 标题最多两行，超出省略 */
  display: -webkit-box;
  -webkit-box-orient: vertical;
  -webkit-line-clamp: 2;
  overflow: hidden;
}
.card-bottom {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-top: 16rpx;
}
.card-sub {
  margin-top: 10rpx;
}
.meta-right {
  display: flex;
  align-items: center;
}
.process-tag {
  margin-left: 12rpx;
  font-size: 20rpx;
  padding: 2rpx 12rpx;
}
.meta-left {
  display: flex;
  align-items: center;
}
.priority-tag {
  font-size: 24rpx;
  font-weight: 600;
  margin-right: 16rpx;
}
.meta-text {
  font-size: 24rpx;
  color: #909399;
}
.empty-box {
  padding: 160rpx 0;
  display: flex;
  justify-content: center;
}
.empty-text {
  font-size: 28rpx;
  color: #909399;
}
.load-more-box {
  padding: 24rpx 0 40rpx;
  display: flex;
  justify-content: center;
}
.load-more-text {
  font-size: 24rpx;
  color: #c0c4cc;
}
</style>
