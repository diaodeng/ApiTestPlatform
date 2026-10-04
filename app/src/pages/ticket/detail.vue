<template>
  <view class="detail-page">
    <!-- 骨架加载态 -->
    <view v-if="loading && !ticket" class="loading-box">
      <text class="loading-text">加载中…</text>
    </view>

    <template v-if="ticket">
      <!-- 基本信息卡片 -->
      <view class="section-card">
        <view class="card-top">
          <text class="ticket-no">{{ ticket.ticketNo }}</text>
          <view class="status-tag" :class="`tag-${statusColorType(ticket.status)}`">
            <text>{{ statusLabel(ticket.status) }}</text>
          </view>
        </view>
        <text class="ticket-title">{{ ticket.title }}</text>
        <view class="info-grid">
          <view class="info-item">
            <text class="info-label">内部优先级</text>
            <text class="info-value" :style="{ color: priorityColor(ticket.internalPriority) }">
              {{ ticket.internalPriority || '-' }}
            </text>
          </view>
          <view class="info-item">
            <text class="info-label">当前处理人</text>
            <text class="info-value">{{ ticket.currentAssigneeName || '未分配' }}</text>
          </view>
          <view class="info-item">
            <text class="info-label">模块</text>
            <text class="info-value">{{ ticket.moduleName || '-' }}</text>
          </view>
          <view class="info-item">
            <text class="info-label">商家</text>
            <text class="info-value">{{ ticket.merchantName || '-' }}</text>
          </view>
          <view class="info-item">
            <text class="info-label">提单人</text>
            <text class="info-value">{{ ticket.reporterName || '-' }}</text>
          </view>
          <view class="info-item">
            <text class="info-label">提交时间</text>
            <text class="info-value">{{ formatTime(ticket.submitTime) }}</text>
          </view>
        </view>
      </view>

      <!-- 描述卡片：原文/译文双 Tab + 翻译按钮 + 可收起 -->
      <view class="section-card">
        <view class="desc-head">
          <view class="desc-tabs">
            <view
              class="desc-tab"
              :class="{ active: descTab === 'original' }"
              @click="descTab = 'original'"
            >
              <text>原文</text>
            </view>
            <view
              class="desc-tab"
              :class="{ active: descTab === 'translation' }"
              @click="descTab = 'translation'"
            >
              <text>译文{{ aiTranslationText ? '' : '（无）' }}</text>
            </view>
          </view>
          <view class="desc-actions">
            <text
              v-if="externalTicketUrl"
              class="desc-action-btn"
              @click="openExternalTicket"
            >飞书详情</text>
            <text class="desc-action-btn" :class="{ translating: translating }" @click="handleTranslate">
              {{ translating ? '翻译中…' : '翻译' }}
            </text>
            <text class="desc-action-btn" @click="descCollapsed = !descCollapsed">
              {{ descCollapsed ? '展开' : '收起' }}
            </text>
          </view>
        </view>
        <text v-if="!descCollapsed" class="desc-text">
          {{ descTab === 'original' ? (ticket.description || '（无描述）') : (aiTranslationText || '暂无译文，点击右上角“翻译”生成') }}
        </text>
        <text v-else class="desc-collapsed-tip">内容已收起</text>
      </view>

      <!-- Tab：评论 / 协同消息 / 日志拉取 / AI分析 -->
      <view class="tab-bar">
        <view
          v-for="tab in tabs"
          :key="tab.key"
          class="tab-item"
          :class="{ active: activeTab === tab.key }"
          @click="switchTab(tab.key)"
        >
          <text>{{ tab.label }}</text>
        </view>
      </view>

      <!-- 评论 Tab -->
      <view v-if="activeTab === 'comments'" class="tab-content">
        <view v-if="tabLoading.comments" class="tab-loading-box">
          <text class="tab-loading-text">加载中…</text>
        </view>
        <template v-else>
          <view v-for="(item, index) in comments" :key="index" class="comment-item">
            <view class="comment-head">
              <text class="comment-user">{{ item.userName || item.createBy || '匿名' }}</text>
              <text class="comment-time">{{ formatTime(item.createTime) }}</text>
            </view>
            <text class="comment-content">{{ item.content }}</text>
          </view>
          <view v-if="comments.length === 0" class="empty-box">
            <text class="empty-text">暂无评论</text>
          </view>
        </template>
      </view>

      <!-- 协同消息 Tab -->
      <view v-else-if="activeTab === 'messages'" class="tab-content">
        <view v-if="tabLoading.messages" class="tab-loading-box">
          <text class="tab-loading-text">加载中…</text>
        </view>
        <template v-else>
          <view v-for="(item, index) in messages" :key="index" class="comment-item">
            <view class="comment-head">
              <text class="comment-user">{{ messageRoleLabel(item.role) }}</text>
              <text class="comment-time">{{ formatTime(item.createTime) }}</text>
            </view>
            <text class="comment-content">{{ item.content }}</text>
          </view>
          <view v-if="messages.length === 0" class="empty-box">
            <text class="empty-text">暂无协同消息</text>
          </view>
          <view v-else-if="messagesHasMore" class="empty-box">
            <text class="empty-text">仅显示最近 20 条</text>
          </view>
        </template>
      </view>

      <!-- 日志拉取 Tab -->
      <view v-else-if="activeTab === 'logpull'" class="tab-content">
        <view v-if="tabLoading.logpull" class="tab-loading-box">
          <text class="tab-loading-text">加载中…</text>
        </view>
        <template v-else>
          <view v-for="item in logPulls" :key="item.id" class="record-item">
            <view class="comment-head">
              <text class="comment-user">{{ item.vendorId }} / {{ item.storeId }} / POS{{ item.posNo }}</text>
              <view class="status-tag" :class="`tag-${logPullColorType(item.status)}`">
                <text>{{ item.statusDesc || item.status }}</text>
              </view>
            </view>
            <text class="record-meta">数据类型：{{ item.commandDataType === 2 ? 'DB' : '日志' }} · {{ formatTime(item.createTime) }}</text>
            <text v-if="item.errorMessage" class="record-error">{{ item.errorMessage }}</text>
          </view>
          <view v-if="logPulls.length === 0" class="empty-box">
            <text class="empty-text">暂无日志拉取记录</text>
          </view>
          <button class="tab-action-btn" @click="openLogPullPopup">发起日志拉取</button>
        </template>
      </view>

      <!-- AI 分析 Tab -->
      <view v-else-if="activeTab === 'ai'" class="tab-content">
        <view v-if="tabLoading.ai" class="tab-loading-box">
          <text class="tab-loading-text">加载中…</text>
        </view>
        <template v-else>
          <view v-for="item in aiTasks" :key="item.id" class="record-item">
            <view class="comment-head">
              <text class="comment-user">{{ item.executor || item.agentCode || 'AI分析' }}</text>
              <view class="status-tag" :class="`tag-${aiTaskColorType(item.status)}`">
                <text>{{ item.statusDesc || item.status }}</text>
              </view>
            </view>
            <text class="record-meta">{{ formatTime(item.createTime) }}</text>
            <text v-if="item.errorMessage" class="record-error">{{ item.errorMessage }}</text>
          </view>
          <view v-if="aiTasks.length === 0" class="empty-box">
            <text class="empty-text">暂无 AI 分析任务</text>
          </view>
          <button class="tab-action-btn" @click="openAiPopup">发起 AI 分析</button>
        </template>
      </view>

      <!-- 底部占位，避免操作栏遮挡内容 -->
      <view class="bottom-placeholder" />
    </template>

    <!-- 底部操作栏 -->
    <view v-if="ticket" class="action-bar">
      <button class="action-btn" @click="openCommentInput">评论</button>
      <button class="action-btn" @click="openStatusPopup">流转</button>
      <button class="action-btn primary" @click="openAssignPopup">转派</button>
    </view>

    <!-- 状态流转弹层 -->
    <view v-if="statusPopupVisible" class="popup-mask" @click="statusPopupVisible = false">
      <view class="popup-body" @click.stop>
        <text class="popup-title">流转工单状态</text>
        <view class="status-grid">
          <view
            v-for="option in TICKET_STATUS_OPTIONS"
            :key="option.value"
            class="status-option"
            :class="{ selected: selectedStatus === option.value }"
            @click="selectedStatus = option.value"
          >
            <text>{{ option.label }}</text>
          </view>
        </view>
        <textarea
          v-model="statusComment"
          class="popup-textarea"
          placeholder="流转说明（可选）"
          :maxlength="500"
        />
        <view class="popup-actions">
          <button class="popup-btn" @click="statusPopupVisible = false">取消</button>
          <button class="popup-btn primary" :disabled="!selectedStatus || submitting" @click="submitStatus">
            确认流转
          </button>
        </view>
      </view>
    </view>

    <!-- 转派弹层 -->
    <view v-if="assignPopupVisible" class="popup-mask" @click="assignPopupVisible = false">
      <view class="popup-body" @click.stop>
        <text class="popup-title">转派工单</text>
        <view class="form-item">
          <text class="form-label">目标处理人ID</text>
          <input
            v-model="assignUserId"
            class="popup-input"
            type="number"
            placeholder="请输入目标处理人用户ID"
            placeholder-class="input-placeholder"
          />
        </view>
        <view class="form-item">
          <text class="form-label">目标处理人名称</text>
          <input
            v-model="assignUserName"
            class="popup-input"
            placeholder="请输入目标处理人名称"
            placeholder-class="input-placeholder"
          />
        </view>
        <textarea
          v-model="assignReason"
          class="popup-textarea"
          placeholder="转派原因（可选）"
          :maxlength="500"
        />
        <view class="popup-actions">
          <button class="popup-btn" @click="assignPopupVisible = false">取消</button>
          <button
            class="popup-btn primary"
            :disabled="(!assignUserId && !assignUserName) || submitting"
            @click="submitAssign"
          >
            确认转派
          </button>
        </view>
      </view>
    </view>

    <!-- 评论输入弹层 -->
    <view v-if="commentPopupVisible" class="popup-mask" @click="commentPopupVisible = false">
      <view class="popup-body" @click.stop>
        <text class="popup-title">添加评论</text>
        <textarea
          v-model="commentContent"
          class="popup-textarea tall"
          placeholder="请输入评论内容"
          :maxlength="2000"
        />
        <view class="popup-check-row" @click="commentInternal = !commentInternal">
          <view class="check-box" :class="{ checked: commentInternal }">
            <text v-if="commentInternal" class="check-mark">✓</text>
          </view>
          <text class="check-label">内部评论（仅内部人员可见）</text>
        </view>
        <view class="popup-actions">
          <button class="popup-btn" @click="commentPopupVisible = false">取消</button>
          <button class="popup-btn primary" :disabled="!commentContent.trim() || submitting" @click="submitComment">
            发布
          </button>
        </view>
      </view>
    </view>

    <!-- 发起日志拉取弹层 -->
    <view v-if="logPullPopupVisible" class="popup-mask" @click="logPullPopupVisible = false">
      <view class="popup-body" @click.stop>
        <text class="popup-title">发起日志拉取</text>
        <view class="form-item">
          <text class="form-label">商家 vendorId（必填）</text>
          <input
            v-model="logPullForm.vendorId"
            class="popup-input"
            type="number"
            placeholder="外部接口 venderNo，如 8"
            placeholder-class="input-placeholder"
          />
        </view>
        <view class="form-item">
          <text class="form-label">门店 storeId（必填，门店 org_no）</text>
          <input
            v-model="logPullForm.storeId"
            class="popup-input"
            placeholder="如 550944"
            placeholder-class="input-placeholder"
          />
        </view>
        <view class="form-item">
          <text class="form-label">POS 编号 posNo（必填）</text>
          <input
            v-model="logPullForm.posNo"
            class="popup-input"
            type="number"
            placeholder="如 1"
            placeholder-class="input-placeholder"
          />
        </view>
        <view class="form-item">
          <text class="form-label">数据类型</text>
          <view class="option-row">
            <view
              class="status-option"
              :class="{ selected: logPullForm.commandDataType === 1 }"
              @click="logPullForm.commandDataType = 1"
            >
              <text>日志</text>
            </view>
            <view
              class="status-option"
              :class="{ selected: logPullForm.commandDataType === 2 }"
              @click="logPullForm.commandDataType = 2"
            >
              <text>DB</text>
            </view>
          </view>
        </view>
        <view class="form-item">
          <text class="form-label">拉取方式</text>
          <view class="option-row">
            <view
              class="status-option"
              :class="{ selected: logPullForm.pullMethod === 'time' }"
              @click="logPullForm.pullMethod = 'time'"
            >
              <text>按时间</text>
            </view>
            <view
              class="status-option"
              :class="{ selected: logPullForm.pullMethod === 'path' }"
              @click="logPullForm.pullMethod = 'path'"
            >
              <text>按路径</text>
            </view>
          </view>
        </view>
        <view v-if="logPullForm.pullMethod === 'time'" class="form-item">
          <text class="form-label">修改日期（外部平台按此日期生成命令）</text>
          <input
            v-model="logPullForm.modifyTime"
            class="popup-input"
            placeholder="格式 YYYY-MM-DD"
            placeholder-class="input-placeholder"
          />
        </view>
        <view v-else class="form-item">
          <text class="form-label">指定路径 path</text>
          <input
            v-model="logPullForm.path"
            class="popup-input"
            placeholder="如 /home/log/app.log"
            placeholder-class="input-placeholder"
          />
        </view>
        <view class="popup-check-row" @click="logPullForm.autoAiEnabled = !logPullForm.autoAiEnabled">
          <view class="check-box" :class="{ checked: logPullForm.autoAiEnabled }">
            <text v-if="logPullForm.autoAiEnabled" class="check-mark">✓</text>
          </view>
          <text class="check-label">拉取成功后自动发起 AI 分析</text>
        </view>
        <view class="popup-actions">
          <button class="popup-btn" @click="logPullPopupVisible = false">取消</button>
          <button class="popup-btn primary" :disabled="submitting" @click="submitLogPull">提交拉取</button>
        </view>
      </view>
    </view>

    <!-- 发起 AI 分析弹层 -->
    <view v-if="aiPopupVisible" class="popup-mask" @click="aiPopupVisible = false">
      <view class="popup-body" @click.stop>
        <text class="popup-title">发起 AI 分析</text>
        <view class="popup-tip-line">不填高级选项时后端按默认配置执行（Provider/Agent 取平台默认）</view>
        <view class="form-item">
          <text class="form-label">额外说明（可选）</text>
          <textarea
            v-model="aiForm.extraInstruction"
            class="popup-textarea"
            placeholder="补充给 AI 的分析要求"
            :maxlength="500"
          />
        </view>
        <view class="popup-check-row" @click="aiForm.forceRefresh = !aiForm.forceRefresh">
          <view class="check-box" :class="{ checked: aiForm.forceRefresh }">
            <text v-if="aiForm.forceRefresh" class="check-mark">✓</text>
          </view>
          <text class="check-label">强制重新分析（忽略缓存结果）</text>
        </view>
        <view class="popup-actions">
          <button class="popup-btn" @click="aiPopupVisible = false">取消</button>
          <button class="popup-btn primary" :disabled="submitting" @click="submitAiAnalysis">提交分析</button>
        </view>
      </view>
    </view>
  </view>
</template>

<script setup>
/**
 * 工单详情页。
 * 提速口径：与 web 端一致，主数据走轻量概览接口 GET /ticket/{id}/summary
 * （不触发消息快照相似度提示词加载），替代原全量 bundle 接口（含同步外呼 embedding，慢环境分钟级）。
 * 功能：
 * - 基本信息、描述、评论（评论接口）/ 协同消息（由 summary 附带的最新摘要不展开，消息走轻量拉取）
 * - 日志拉取 Tab：记录列表 + 发起拉取（POST /ticket/{id}/log-pulls）
 * - AI 分析 Tab：任务列表 + 发起分析（POST /ticket/{id}/ai-analysis）
 * - 评论、状态流转、转派三个底部操作
 * 注意：工单ID为后端 BIGINT，路由参数保持字符串传递，不做 Number() 转换。
 */
import { ref, computed } from 'vue'
import { onLoad } from '@dcloudio/uni-app'
import {
  getTicketSummary,
  getTicketMessagesPage,
  getTicketComments,
  addTicketComment,
  changeTicketStatus,
  assignTicket,
  listTicketLogPulls,
  addTicketLogPull,
  listTicketAiAnalysisTasks,
  addTicketAiAnalysis,
  translateTicketDescription,
  getTicketWorkflow,
  listProjectVendorMapOptions,
  pickFirstFilled
} from '../../api/ticket'
import {
  TICKET_STATUS_OPTIONS,
  getTicketStatusLabel,
  getTicketStatusColorType,
  getPriorityColor
} from '../../constants'

const ticketId = ref('')
const ticket = ref(null)
const comments = ref([])
const messages = ref([])
const logPulls = ref([])
const aiTasks = ref([])
const loading = ref(false)
const submitting = ref(false)
const activeTab = ref('comments')

// 工作流动态状态选项（与列表页同源）：[{ label, value, type }]，null 表示未加载/加载失败
const workflowStatusOptions = ref(null)

// 描述区块状态：原文/译文 Tab、收起标记、翻译进行中
const descTab = ref('original')
const descCollapsed = ref(false)
const translating = ref(false)

/**
 * 译文取值（与 web 端兜底链一致）。
 * 优先取顶层 aiTranslation（2026-10-03 后 summary/edit-detail 均已回填），
 * 旧后端未回填时从 extraData 的驼峰/下划线两处兜底，保证 App 连旧服务也能看到译文。
 */
const aiTranslationText = computed(() => {
  const t = ticket.value || {}
  const extra = t.extraData || t.extra_data || {}
  return String(t.aiTranslation || extra.aiTranslation || extra.ai_translation || '').trim()
})

/**
 * 外部工单（飞书）详情链接，解析顺序与 web 端 resolveTicketDetailUrl 一致：
 * 顶层 ticketUrl/url → syncSummary → extraData.externalSync.source。
 */
const externalTicketUrl = computed(() => {
  const t = ticket.value || {}
  const syncSummary = t.syncSummary || t.sync_summary || {}
  const extra = t.extraData || t.extra_data || {}
  const externalSync = extra.externalSync || extra.external_sync || {}
  const source = externalSync.source || {}
  return String(
    t.ticketUrl ||
      t.ticket_url ||
      t.url ||
      syncSummary.ticketUrl ||
      syncSummary.ticket_url ||
      syncSummary.sourceRecordUrl ||
      syncSummary.source_record_url ||
      source.ticketUrl ||
      source.ticket_url ||
      source.recordUrl ||
      source.record_url ||
      ''
  ).trim()
})

/** 打开外部工单详情：App 用 plus.runtime，H5 新窗口，小程序不支持则提示 */
function openExternalTicket() {
  const url = externalTicketUrl.value
  if (!url) return
  // #ifdef H5
  window.open(url, '_blank')
  // #endif
  // #ifndef H5
  if (typeof plus !== 'undefined' && plus.runtime) {
    plus.runtime.openURL(url)
  } else {
    uni.setClipboardData({
      data: url,
      success: () => uni.showToast({ title: '链接已复制', icon: 'none' })
    })
  }
  // #endif
}

// Tab 定义
const tabs = [
  { key: 'comments', label: '评论' },
  { key: 'messages', label: '消息' },
  { key: 'logpull', label: '日志拉取' },
  { key: 'ai', label: 'AI分析' }
]

// Tab 是否已加载过（懒加载，切到才请求）
const tabLoaded = ref({ comments: false, messages: false, logpull: false, ai: false })
// Tab 数据加载中标记（内容区显示加载提示，逐 Tab 独立）
const tabLoading = ref({ comments: false, messages: false, logpull: false, ai: false })
// 协同消息是否还有更早记录（messages/page 接口 hasMore 返回）
const messagesHasMore = ref(false)

// 状态流转弹层状态
const statusPopupVisible = ref(false)
const selectedStatus = ref('')
const statusComment = ref('')

// 转派弹层状态
const assignPopupVisible = ref(false)
const assignUserId = ref('')
const assignUserName = ref('')
const assignReason = ref('')

// 评论弹层状态
const commentPopupVisible = ref(false)
const commentContent = ref('')
const commentInternal = ref(false)

// 日志拉取弹层状态
const logPullPopupVisible = ref(false)
const logPullForm = ref({
  vendorId: '',
  storeId: '',
  posNo: '',
  commandDataType: 1,
  pullMethod: 'time',
  modifyTime: '',
  path: '',
  autoAiEnabled: false
})

// AI 弹层状态
const aiPopupVisible = ref(false)
const aiForm = ref({ extraInstruction: '', forceRefresh: false })

/** 页面加载：从路由参数取工单ID，先拉轻量概览；状态标签配置并行加载 */
onLoad((options) => {
  ticketId.value = options.ticketId || ''
  fetchSummary()
  // 状态文案/配色与列表页共用同一 workflow 配置，失败静默回退本地枚举
  loadWorkflowStatus()
})

/**
 * 拉取轻量概览（提速关键）。
 * summary 接口只读已有摘要表，不触发日志/AI/向量计算，实测亚秒级返回。
 * 协同消息不在 summary 内，进入消息 Tab 时才懒加载全量详情兜底。
 */
async function fetchSummary() {
  if (!ticketId.value) return
  loading.value = true
  try {
    const result = await getTicketSummary(ticketId.value)
    ticket.value = result.data || result
    tabLoaded.value.comments = false
    tabLoaded.value.messages = false
    tabLoaded.value.logpull = false
    tabLoaded.value.ai = false
    // 默认 Tab：评论
    loadTabData('comments')
  } catch (e) {
    uni.showToast({ title: e.message || '详情加载失败', icon: 'none' })
  } finally {
    loading.value = false
  }
}

/**
 * 按需加载 Tab 数据。
 * @param {string} key Tab 键
 */
function loadTabData(key) {
  if (tabLoaded.value[key]) return
  tabLoaded.value[key] = true
  if (key === 'comments') fetchComments()
  else if (key === 'messages') fetchMessages()
  else if (key === 'logpull') fetchLogPulls()
  else if (key === 'ai') fetchAiTasks()
}

/** 切换 Tab（懒加载对应数据） */
function switchTab(key) {
  if (activeTab.value === key) return
  activeTab.value = key
  loadTabData(key)
}

/** 拉取评论列表 */
async function fetchComments() {
  tabLoading.value.comments = true
  try {
    const result = await getTicketComments(ticketId.value)
    const data = result.data
    comments.value = Array.isArray(data) ? data : data && data.rows ? data.rows : []
  } catch (e) {
    console.warn('[detail] 评论加载失败', e)
  } finally {
    tabLoading.value.comments = false
  }
}

/**
 * 拉取协同消息（web 端同款轻量分页接口，只查消息表，亚秒级返回）。
 * 仅在该 Tab 首次进入时调用一次；加载中在 Tab 内容区显示提示。
 */
async function fetchMessages() {
  tabLoading.value.messages = true
  try {
    const result = await getTicketMessagesPage(ticketId.value, 20)
    const data = result.data || {}
    messages.value = data.items || []
    messagesHasMore.value = !!data.hasMore
  } catch (e) {
    console.warn('[detail] 协同消息加载失败', e)
    uni.showToast({ title: e.message || '消息加载失败', icon: 'none' })
  } finally {
    tabLoading.value.messages = false
  }
}

/** 拉取日志拉取记录列表 */
async function fetchLogPulls() {
  tabLoading.value.logpull = true
  try {
    const result = await listTicketLogPulls(ticketId.value, { pageNum: 1, pageSize: 20 })
    logPulls.value = result.rows || []
  } catch (e) {
    console.warn('[detail] 日志拉取记录加载失败', e)
  } finally {
    tabLoading.value.logpull = false
  }
}

/** 拉取 AI 分析任务列表 */
async function fetchAiTasks() {
  tabLoading.value.ai = true
  try {
    const result = await listTicketAiAnalysisTasks(ticketId.value, { pageNum: 1, pageSize: 20 })
    aiTasks.value = result.rows || []
  } catch (e) {
    console.warn('[detail] AI 任务加载失败', e)
  } finally {
    tabLoading.value.ai = false
  }
}

/**
 * 加载工作流动态状态配置（与列表页 loadWorkflowStatus 同一归一化逻辑）。
 * 详情页右上角状态标签与列表共用同一数据源，保证两边文案/配色一致；
 * 失败时保持 null，回退本地默认枚举。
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
    console.warn('[detail] 工作流配置加载失败，使用默认状态枚举', e)
    workflowStatusOptions.value = null
  }
}

/**
 * 状态编码转中文标签：优先动态 workflow 配置（与列表页同源），
 * 未命中回退默认枚举，仍无则显示原值兜底。
 */
function statusLabel(value) {
  const dynamic = workflowStatusOptions.value
  if (dynamic) {
    const found = dynamic.find((item) => item.value === value)
    if (found) return found.label
  }
  return getTicketStatusLabel(value)
}
/** 状态配色类名：先动态配置，回退默认映射 */
function statusColorType(value) {
  const dynamic = workflowStatusOptions.value
  if (dynamic) {
    const found = dynamic.find((item) => item.value === value)
    if (found && found.type) return found.type
  }
  return getTicketStatusColorType(value)
}
/** 优先级取色 */
function priorityColor(value) {
  return getPriorityColor(value)
}
/** 日志拉取状态配色：成功绿、失败红、中间态橙、其余灰 */
function logPullColorType(status) {
  const mapping = {
    success: 'success',
    failed: 'danger',
    exception: 'danger',
    cancelled: 'info'
  }
  return mapping[status] || 'warning'
}
/** AI 任务状态配色：完成绿、失败红、进行中橙、其余灰 */
function aiTaskColorType(status) {
  const mapping = {
    success: 'success',
    completed: 'success',
    failed: 'danger',
    cancelled: 'info'
  }
  return mapping[status] || 'warning'
}
/** 协同消息角色转中文 */
function messageRoleLabel(role) {
  const mapping = { user: '用户', ai: 'AI', developer: '开发', tester: '测试', system: '系统' }
  return mapping[role] || role || '未知'
}
/** 时间格式化为 YYYY-MM-DD HH:mm */
function formatTime(value) {
  if (!value) return '-'
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return String(value)
  const pad = (n) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`
}

/** 打开评论弹层 */
function openCommentInput() {
  commentContent.value = ''
  commentInternal.value = false
  commentPopupVisible.value = true
}

/**
 * 手动翻译工单描述。
 * 后端同步翻译并回写译文；成功后刷新 summary 拿最新译文，自动切到译文 Tab。
 */
async function handleTranslate() {
  if (translating.value) return
  translating.value = true
  try {
    await translateTicketDescription(ticketId.value)
    // 翻译成功后重新拉概览拿译文（只刷数据不重置 Tab 状态）
    const result = await getTicketSummary(ticketId.value)
    ticket.value = result.data || result
    descTab.value = 'translation'
    descCollapsed.value = false
    uni.showToast({ title: '翻译完成', icon: 'success' })
  } catch (e) {
    uni.showToast({ title: e.message || '翻译失败', icon: 'none' })
  } finally {
    translating.value = false
  }
}

/** 提交评论 */
async function submitComment() {
  submitting.value = true
  try {
    await addTicketComment(ticketId.value, {
      content: commentContent.value.trim(),
      isInternal: commentInternal.value
    })
    uni.showToast({ title: '评论成功', icon: 'success' })
    commentPopupVisible.value = false
    tabLoaded.value.comments = false
    fetchComments()
  } catch (e) {
    uni.showToast({ title: e.message || '评论失败', icon: 'none' })
  } finally {
    submitting.value = false
  }
}

/** 打开状态流转弹层 */
function openStatusPopup() {
  selectedStatus.value = ''
  statusComment.value = ''
  statusPopupVisible.value = true
}

/** 提交状态流转 */
async function submitStatus() {
  submitting.value = true
  try {
    await changeTicketStatus(ticketId.value, {
      toStatus: selectedStatus.value,
      comment: statusComment.value.trim() || undefined
    })
    uni.showToast({ title: '流转成功', icon: 'success' })
    statusPopupVisible.value = false
    // 流转后刷新概览状态
    fetchSummary()
  } catch (e) {
    uni.showToast({ title: e.message || '流转失败', icon: 'none' })
  } finally {
    submitting.value = false
  }
}

/** 打开转派弹层 */
function openAssignPopup() {
  assignUserId.value = ''
  assignUserName.value = ''
  assignReason.value = ''
  assignPopupVisible.value = true
}

/** 提交转派 */
async function submitAssign() {
  submitting.value = true
  try {
    // 后端 TicketAssignModel：toUserId / toUserName / reason（camelCase）
    const payload = {}
    if (assignUserId.value) payload.toUserId = assignUserId.value
    if (assignUserName.value.trim()) payload.toUserName = assignUserName.value.trim()
    if (assignReason.value.trim()) payload.reason = assignReason.value.trim()
    await assignTicket(ticketId.value, payload)
    uni.showToast({ title: '转派成功', icon: 'success' })
    assignPopupVisible.value = false
    fetchSummary()
  } catch (e) {
    uni.showToast({ title: e.message || '转派失败', icon: 'none' })
  } finally {
    submitting.value = false
  }
}

/**
 * 打开日志拉取弹层并回填参数（回填优先级对齐 web 端 applyTicketDetailLogPullPrefill）：
 * 1. 全量详情扩展上下文 externalSync.source / extraData.log_pull_hints
 * 2. 概览 latestLogPull（最近一次拉取记录）
 * 3. vendorId 兜底：项目商家映射（GET /ticket/log-pull/project-vendor-maps/options）
 * 修改日期无回填来源时默认今天；projectId 为 BIGINT，字符串传递不做 Number 转换。
 */
async function openLogPullPopup() {
  const now = new Date()
  const pad = (n) => String(n).padStart(2, '0')
  logPullForm.value.modifyTime = `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`
  logPullPopupVisible.value = true
  await applyLogPullPrefill()
}

/**
 * 按来源优先级回填日志拉取表单。
 * storeId 只接受 org_no 空间的值；log_pull_hints.sourceStoreCode 是 store_code 空间
 * （仅展示映射关系），绝不回填进 storeId 提交字段（web 端同规则）。
 * @returns {Promise<void>}
 */
async function applyLogPullPrefill() {
  const detail = ticket.value || {}
  const extraData = detail.extraData || detail.extra_data || {}
  const externalSync = extraData.externalSync || extraData.external_sync || {}
  const source = externalSync.source || {}
  const logPullHints = extraData.logPullHints || extraData.log_pull_hints || {}
  const latestLogPull = detail.latestLogPull || detail.latest_log_pull || {}

  const form = logPullForm.value
  const vendorId = pickFirstFilled([
    source.vendorId, source.vendor_id,
    logPullHints.vendorId, logPullHints.vendor_id,
    latestLogPull.vendorId, latestLogPull.vendor_id
  ])
  const storeId = pickFirstFilled([
    source.storeId, source.store_id,
    logPullHints.storeId, logPullHints.store_id,
    latestLogPull.storeId, latestLogPull.store_id
  ])
  const posNo = pickFirstFilled([
    source.posNo, source.pos_no, source.posId, source.pos_id, source.scoNo, source.sco_no,
    logPullHints.posNo, logPullHints.pos_no,
    latestLogPull.posNo, latestLogPull.pos_no
  ])
  const modifyTime = pickFirstFilled([
    source.modifyTime, source.modify_time, source.logDate, source.log_date,
    logPullHints.modifyTime, logPullHints.modify_time,
    latestLogPull.modifyTime, latestLogPull.modify_time
  ])

  // 有值才覆盖，避免把用户已填内容清掉；modifyTime 截到日期（YYYY-MM-DD）
  if (vendorId !== undefined) form.vendorId = String(vendorId).trim()
  if (storeId !== undefined) form.storeId = String(storeId).trim()
  if (posNo !== undefined && Number(posNo) > 0) form.posNo = String(posNo).trim()
  if (modifyTime !== undefined) form.modifyTime = String(modifyTime).trim().slice(0, 10)

  // 各来源都未取到 vendorId 时，按工单项目查商家映射兜底（web 端 applyProjectVendorMapping 同款）
  if (vendorId === undefined && !String(form.vendorId).trim()) {
    try {
      const mapResult = await listProjectVendorMapOptions()
      const options = Array.isArray(mapResult.data) ? mapResult.data : []
      const projectId = Number(detail.projectId)
      if (projectId) {
        const mapping = options.find((item) => Number(item.projectId) === projectId)
        const venderNo = String((mapping && mapping.venderNo) || '').trim()
        if (venderNo) form.vendorId = venderNo
      }
    } catch (e) {
      console.warn('[detail] 项目商家映射加载失败，跳过 vendor 兜底', e)
    }
  }
}

/** 提交日志拉取申请 */
async function submitLogPull() {
  const form = logPullForm.value
  if (!String(form.vendorId).trim()) {
    uni.showToast({ title: 'vendorId 不能为空', icon: 'none' })
    return
  }
  if (!String(form.storeId).trim()) {
    uni.showToast({ title: '门店 org_no 不能为空', icon: 'none' })
    return
  }
  if (!String(form.posNo).trim()) {
    uni.showToast({ title: 'POS 编号不能为空', icon: 'none' })
    return
  }
  if (form.pullMethod !== 'path' && !String(form.modifyTime).trim()) {
    uni.showToast({ title: '修改日期不能为空', icon: 'none' })
    return
  }
  if (form.pullMethod === 'path' && !String(form.path).trim()) {
    uni.showToast({ title: 'path 不能为空', icon: 'none' })
    return
  }
  submitting.value = true
  try {
    // 后端 TicketLogPullCreateModel（camelCase）
    const payload = {
      vendorId: Number(form.vendorId),
      storeId: String(form.storeId).trim(),
      posNo: Number(form.posNo),
      commandDataType: form.commandDataType,
      autoAiEnabled: form.autoAiEnabled
    }
    if (form.pullMethod === 'path') {
      payload.path = String(form.path).trim()
    } else {
      payload.modifyTime = String(form.modifyTime).trim()
    }
    await addTicketLogPull(ticketId.value, payload)
    uni.showToast({ title: '日志拉取任务已提交', icon: 'success' })
    logPullPopupVisible.value = false
    // 刷新记录列表与概览（processStatus 可能变化）
    tabLoaded.value.logpull = false
    fetchLogPulls()
    fetchSummary()
  } catch (e) {
    uni.showToast({ title: e.message || '提交失败', icon: 'none' })
  } finally {
    submitting.value = false
  }
}

/** 打开发起 AI 弹层 */
function openAiPopup() {
  aiForm.value = { extraInstruction: '', forceRefresh: false }
  aiPopupVisible.value = true
}

/** 提交 AI 分析任务 */
async function submitAiAnalysis() {
  submitting.value = true
  try {
    const payload = {
      forceRefresh: aiForm.value.forceRefresh,
      logAnalysisMode: 'hybrid'
    }
    if (aiForm.value.extraInstruction.trim()) {
      payload.extraInstruction = aiForm.value.extraInstruction.trim()
    }
    await addTicketAiAnalysis(ticketId.value, payload)
    uni.showToast({ title: 'AI 分析任务已提交', icon: 'success' })
    aiPopupVisible.value = false
    tabLoaded.value.ai = false
    fetchAiTasks()
    fetchSummary()
  } catch (e) {
    uni.showToast({ title: e.message || '提交失败', icon: 'none' })
  } finally {
    submitting.value = false
  }
}
</script>

<style scoped>
.detail-page {
  min-height: 100vh;
  background-color: #f5f6fa;
}
.loading-box {
  padding: 200rpx 0;
  display: flex;
  justify-content: center;
}
.loading-text {
  font-size: 28rpx;
  color: #909399;
}
.section-card {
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
  font-size: 32rpx;
  color: #303133;
  font-weight: 600;
  line-height: 1.5;
}
.info-grid {
  display: flex;
  flex-wrap: wrap;
  margin-top: 20rpx;
}
.info-item {
  width: 50%;
  margin-bottom: 16rpx;
  display: flex;
  flex-direction: column;
}
.info-label {
  font-size: 22rpx;
  color: #909399;
}
.info-value {
  margin-top: 4rpx;
  font-size: 26rpx;
  color: #303133;
}
.section-title {
  font-size: 28rpx;
  font-weight: 600;
  color: #303133;
}
/* 描述区块：Tab 头 + 操作按钮 */
.desc-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.desc-tabs {
  display: flex;
}
.desc-tab {
  padding: 8rpx 24rpx;
  font-size: 26rpx;
  color: #606266;
  border-radius: 8rpx;
  margin-right: 12rpx;
  background-color: #f0f2f5;
}
.desc-tab.active {
  background-color: #ecf5ff;
  color: #409eff;
  font-weight: 600;
}
.desc-actions {
  display: flex;
  align-items: center;
}
.desc-action-btn {
  font-size: 24rpx;
  color: #409eff;
  padding: 8rpx 16rpx;
}
.desc-action-btn.translating {
  color: #909399;
}
.desc-collapsed-tip {
  display: block;
  margin-top: 8rpx;
  font-size: 24rpx;
  color: #c0c4cc;
}
.desc-text {
  display: block;
  margin-top: 12rpx;
  font-size: 26rpx;
  color: #606266;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
}
.tab-bar {
  display: flex;
  margin: 20rpx 24rpx 0;
  background-color: #ffffff;
  border-radius: 16rpx 16rpx 0 0;
  border-bottom: 1rpx solid #ebeef5;
}
.tab-item {
  flex: 1;
  padding: 24rpx 0;
  text-align: center;
  font-size: 26rpx;
  color: #606266;
}
.tab-item.active {
  color: #409eff;
  font-weight: 600;
  border-bottom: 4rpx solid #409eff;
}
.tab-content {
  margin: 0 24rpx;
  padding: 8rpx 24rpx 24rpx;
  background-color: #ffffff;
  border-radius: 0 0 16rpx 16rpx;
}
.comment-item {
  padding: 20rpx 0;
  border-bottom: 1rpx solid #f0f2f5;
}
.comment-item:last-child {
  border-bottom: none;
}
.comment-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 8rpx;
}
.comment-user {
  font-size: 26rpx;
  color: #303133;
  font-weight: 500;
}
.comment-time {
  font-size: 22rpx;
  color: #c0c4cc;
}
.comment-content {
  font-size: 26rpx;
  color: #606266;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
}
.record-item {
  padding: 20rpx 0;
  border-bottom: 1rpx solid #f0f2f5;
}
.record-meta {
  display: block;
  margin-top: 6rpx;
  font-size: 22rpx;
  color: #909399;
}
.record-error {
  display: block;
  margin-top: 6rpx;
  font-size: 22rpx;
  color: #f56c6c;
  word-break: break-all;
}
.tab-action-btn {
  margin-top: 24rpx;
  height: 76rpx;
  line-height: 76rpx;
  border-radius: 12rpx;
  background-color: #409eff;
  color: #ffffff;
  font-size: 28rpx;
}
.empty-box {
  padding: 60rpx 0;
  display: flex;
  justify-content: center;
}
.empty-text {
  font-size: 26rpx;
  color: #909399;
}
/* Tab 内容区加载中提示（消息/评论/日志拉取/AI 共用） */
.tab-loading-box {
  padding: 80rpx 0;
  display: flex;
  justify-content: center;
}
.tab-loading-text {
  font-size: 26rpx;
  color: #909399;
}
.bottom-placeholder {
  height: 140rpx;
}
/* 底部操作栏 */
.action-bar {
  position: fixed;
  left: 0;
  right: 0;
  bottom: 0;
  display: flex;
  padding: 16rpx 24rpx;
  padding-bottom: calc(16rpx + env(safe-area-inset-bottom));
  background-color: #ffffff;
  border-top: 1rpx solid #ebeef5;
}
.action-btn {
  flex: 1;
  margin: 0 12rpx;
  height: 76rpx;
  line-height: 76rpx;
  font-size: 28rpx;
  background-color: #f0f2f5;
  color: #303133;
  border-radius: 12rpx;
}
.action-btn.primary {
  background-color: #409eff;
  color: #ffffff;
}
/* 弹层 */
.popup-mask {
  position: fixed;
  inset: 0;
  background-color: rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: flex-end;
  z-index: 999;
}
.popup-body {
  width: 100%;
  max-height: 80vh;
  overflow-y: auto;
  background-color: #ffffff;
  border-radius: 24rpx 24rpx 0 0;
  padding: 32rpx 32rpx calc(32rpx + env(safe-area-inset-bottom));
}
.popup-title {
  display: block;
  font-size: 32rpx;
  font-weight: 600;
  color: #303133;
  margin-bottom: 24rpx;
}
.popup-tip-line {
  font-size: 24rpx;
  color: #909399;
  margin-bottom: 20rpx;
}
.status-grid {
  display: flex;
  flex-wrap: wrap;
}
.status-option {
  padding: 12rpx 24rpx;
  margin: 0 16rpx 16rpx 0;
  border-radius: 8rpx;
  background-color: #f0f2f5;
  font-size: 26rpx;
  color: #606266;
}
.status-option.selected {
  background-color: #409eff;
  color: #ffffff;
}
.option-row {
  display: flex;
  flex-wrap: wrap;
}
.popup-textarea {
  width: 100%;
  box-sizing: border-box;
  min-height: 140rpx;
  padding: 20rpx;
  background-color: #f5f6fa;
  border-radius: 12rpx;
  font-size: 28rpx;
}
.popup-textarea.tall {
  min-height: 240rpx;
}
.popup-check-row {
  display: flex;
  align-items: center;
  margin-top: 16rpx;
}
.check-box {
  width: 36rpx;
  height: 36rpx;
  border: 2rpx solid #c0c4cc;
  border-radius: 6rpx;
  display: flex;
  align-items: center;
  justify-content: center;
}
.check-box.checked {
  background-color: #409eff;
  border-color: #409eff;
}
.check-mark {
  color: #ffffff;
  font-size: 24rpx;
}
.check-label {
  margin-left: 12rpx;
  font-size: 26rpx;
  color: #606266;
}
.popup-actions {
  display: flex;
  margin-top: 28rpx;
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
  opacity: 0.5;
}
.form-item {
  margin-bottom: 24rpx;
}
.form-label {
  display: block;
  font-size: 26rpx;
  color: #606266;
  margin-bottom: 10rpx;
}
.popup-input {
  height: 80rpx;
  padding: 0 20rpx;
  background-color: #f5f6fa;
  border-radius: 12rpx;
  font-size: 28rpx;
}
.input-placeholder {
  color: #c0c4cc;
}
</style>
