<template>
  <el-dialog
    v-model="visible"
    :title="dialogTitle"
    fullscreen
    append-to-body
    destroy-on-close
    :close-on-click-modal="false"
    :close-on-press-escape="!hasFullscreenPanel"
    class="ticket-log-viewer-dialog"
    @closed="handleClosed"
  >
    <div
      ref="viewerContentRef"
      class="log-viewer-content"
      :class="{
        'log-viewer-split-h': memoryPanelVisible && !isSplitVertical,
        'log-viewer-split-v': memoryPanelVisible && isSplitVertical,
      }"
      :style="splitCssStyle"
    >
      <!-- 搜索工具栏 -->
      <div class="panel-header mb16 log-view-controls">
        <el-input
          v-model="form.keywords"
          class="log-keyword-input"
          type="textarea"
          :autosize="{ minRows: 1, maxRows: 2 }"
          clearable
          :placeholder="$t('ticketMain.logViewer.searchPlaceholder')"
        />
        <el-radio-group v-model="form.searchMode" size="small">
          <el-radio-button value="any">{{ $t('ticketMain.logViewer.modeAny') }}</el-radio-button>
          <el-radio-button value="all">{{ $t('ticketMain.logViewer.modeAll') }}</el-radio-button>
        </el-radio-group>
        <el-checkbox v-model="form.ignoreCase">{{ $t('ticketMain.logViewer.ignoreCase') }}</el-checkbox>
        <el-checkbox v-model="form.wordRegexp">{{ $t('ticketMain.logViewer.wordRegexp') }}</el-checkbox>
        <el-button type="primary" :loading="searching" @click="searchKeyword">{{ $t('ticketMain.logViewer.search') }}</el-button>
        <el-select
          v-model="form.files"
          class="log-file-scope-select"
          multiple
          collapse-tags
          collapse-tags-tooltip
          clearable
          filterable
          :placeholder="$t('ticketMain.logViewer.globalSearchPlaceholder')"
        >
          <el-option v-for="file in fileOptions" :key="file" :label="file" :value="file" />
        </el-select>
        <el-button v-if="form.files.length" link type="primary" @click="clearFileScope">{{ $t('ticketMain.logViewer.clearFileScope') }}</el-button>
        <el-text>{{ $t('ticketMain.logViewer.resultLimit') }}</el-text>
        <el-input-number
          v-model="form.limit"
          :min="1"
          :max="5000"
          :step="100"
          controls-position="right"
        />
        <slot name="toolbar-actions" />
        <el-button type="warning" :loading="searching" @click="loadErrors">{{ $t('ticketMain.logViewer.extractErrors') }}</el-button>
        <el-button type="success" :loading="memoryLoading" @click="toggleMemoryPanel">{{ $t('ticketMain.logViewer.memoryAnalysis') }}</el-button>
      </div>

      <!-- 内存分析面板：展示日志中 Process cpu/mem/threads 监控曲线 -->
      <div v-if="memoryPanelVisible" class="log-view-panel log-memory-panel mb16">
        <div class="panel-header mb8 log-view-panel-header">
          <span>{{ $t('ticketMain.logViewer.memoryPanelTitle') }}</span>
          <div class="panel-inline">
            <el-button link type="primary" :loading="memoryLoading" @click="loadMemoryMetrics">{{ $t('ticketMain.common.refresh') }}</el-button>
            <el-button link type="primary" @click="memoryPanelVisible = false">{{ $t('ticketMain.logViewer.collapseChart') }}</el-button>
            <el-button link type="primary" @click="memoryPanelVisible = false">{{ $t('ticketMain.common.close') }}</el-button>
          </div>
        </div>
        <div class="log-memory-panel-body">
          <!-- 解析中：实时展示扫描进度、当前文件、已提取点数、耗时与预计剩余时间 -->
          <div v-if="memoryLoading || memorySuccessVisible" class="log-memory-progress">
            <el-progress
              :percentage="memoryProgressPercent"
              :stroke-width="14"
              :status="memorySuccessVisible ? 'success' : undefined"
              :striped="!memorySuccessVisible"
              :striped-flow="!memorySuccessVisible"
            />
            <div class="log-memory-progress-text">
              <template v-if="memorySuccessVisible">
                <span>{{ $t('ticketMain.logViewer.memoryDone', { n: memoryProgress.points }) }}</span>
                <span>{{ $t('ticketMain.logViewer.memoryTotalElapsed', { time: memoryElapsedText }) }}</span>
              </template>
              <template v-else>
                <span v-if="memoryFallbackNotice">{{ memoryFallbackNotice }}</span>
                <span v-else-if="memoryProgress.fileCount">
                  {{ $t('ticketMain.logViewer.memoryParsing', { index: memoryProgress.fileIndex, count: memoryProgress.fileCount, file: memoryProgress.file }) }}
                </span>
                <span v-else>{{ $t('ticketMain.logViewer.memoryPreparing') }}</span>
                <span>{{ $t('ticketMain.logViewer.memoryExtracted', { n: memoryProgress.points }) }}</span>
                <span>{{ $t('ticketMain.logViewer.memoryElapsed', { time: memoryElapsedText }) }}</span>
                <span v-if="memoryEtaText" class="log-memory-eta">{{ memoryEtaText }}</span>
              </template>
            </div>
          </div>
          <template v-else>
            <el-alert
              v-if="memoryError"
              type="error"
              show-icon
              :closable="false"
              :title="memoryError"
            />
            <LogMemoryChartPanel
              ref="memoryChartPanelRef"
              v-else
              :metrics="memoryMetrics"
              :empty-text="memoryMetrics?.message || $t('ticketMain.logViewer.noMemoryMetrics')"
              @point-click="handleMemoryPointClick"
            />
          </template>
        </div>
      </div>

      <!-- 分栏拖拽分隔条：横向模式拖宽度、纵向模式拖高度 -->
      <div
        v-if="memoryPanelVisible"
        class="log-split-divider"
        :class="{ 'log-split-divider-vertical': isSplitVertical }"
        @mousedown.prevent="startSplitDrag"
      />

      <!-- 异常摘要 -->
      <el-alert
        v-if="errorSummary"
        type="warning"
        show-icon
        :closable="false"
        class="mb16 log-split-alert"
        :title="$t('ticketMain.logViewer.errorHitSummary', { n: errorSummary.total || 0 })"
      />

      <!-- 搜索结果面板 -->
      <div
        v-if="hits.length"
        :class="[
          'log-view-panel',
          'log-results-panel',
          'mb16',
          {
            'log-view-panel-fullscreen': resultViewMode === 'fullscreen',
            'log-view-panel-minimized': resultViewMode === 'minimized',
            'log-view-panel-fill':
              resultViewMode !== 'minimized' &&
              (!context || contextViewMode === 'minimized'),
          },
        ]"
      >
        <div class="panel-header mb8 log-view-panel-header">
          <span>{{ $t('ticketMain.logViewer.searchResultSummary', { n: hits.length, limit: form.limit }) }}</span>
          <div class="panel-inline">
            <el-button
              link
              type="primary"
              :icon="resultViewMode === 'minimized' ? 'Plus' : 'Minus'"
              @click="toggleResultMode('minimized')"
            >
              {{ resultViewMode === 'minimized' ? $t('ticketMain.common.expand') : $t('ticketMain.logViewer.minimize') }}
            </el-button>
            <el-button
              link
              type="primary"
              :icon="resultViewMode === 'fullscreen' ? 'FullScreen' : 'Rank'"
              @click="toggleResultMode('fullscreen')"
            >
              {{ resultViewMode === 'fullscreen' ? $t('ticketMain.logViewer.restore') : $t('ticketMain.logViewer.maximizeFullscreen') }}
            </el-button>
          </div>
        </div>
        <el-table-v2
          v-show="resultViewMode !== 'minimized'"
          :columns="resultTableColumns"
          :data="hits"
          row-key="hitKey"
          :width="resultTableWidth"
          :height="resultTableHeight"
          :header-height="44"
          :estimated-row-height="42"
          :row-height="42"
          :row-event-handlers="resultTableRowEventHandlers"
          row-class="log-hit-row"
        />
      </div>

      <!-- 上下文面板 -->
      <div
        v-if="context"
        :class="[
          'log-context-panel',
          'log-view-panel',
          'mb16',
          {
            'log-view-panel-fullscreen': contextViewMode === 'fullscreen',
            'log-view-panel-minimized': contextViewMode === 'minimized',
            'log-view-panel-fill':
              contextViewMode !== 'minimized' && resultViewMode === 'minimized',
          },
        ]"
      >
        <div class="panel-header mb8 log-view-panel-header">
          <span>{{ context.file }}:{{ context.line }}（{{ context.start }}-{{ context.end }}/{{ context.totalLines }}）</span>
          <div class="panel-inline">
            <el-text style="flex: none">{{ $t('ticketMain.logViewer.contextLabel') }}</el-text>
            <el-input-number
              v-model="form.contextLines"
              class="log-context-lines-input"
              :min="0"
              :max="500"
              controls-position="right"
            />
            <el-input-number
              v-model="contextJumpLine"
              class="log-context-jump-input"
              :min="1"
              :max="context.totalLines || 1"
              controls-position="right"
              @keyup.enter="jumpToContextLine"
            />
            <el-button
              icon="Position"
              link
              type="primary"
              :title="$t('ticketMain.logViewer.jumpToLine')"
              :disabled="searching"
              @click="jumpToContextLine"
            />
            <el-input
              v-model="highlightText"
              class="log-highlight-input"
              type="textarea"
              :rows="1"
              clearable
              :placeholder="$t('ticketMain.logViewer.highlightPlaceholder')"
              @input="updateHighlightKeywords(highlightText)"
            />
            <el-switch
              v-model="wrapEnabled"
              inline-prompt
              :active-text="$t('ticketMain.logViewer.wrapOn')"
              :inactive-text="$t('ticketMain.logViewer.wrapOff')"
            />
            <el-button
              icon="Delete"
              v-if="highlightSummary"
              link
              type="primary"
              @click="clearHighlight"
              :title="$t('ticketMain.logViewer.clearHighlight')"
            />
            <el-button
              link
              type="primary"
              icon="ArrowLeftBold"
              :title="$t('ticketMain.logViewer.prevPage')"
              :disabled="!context.hasPrev || searching"
              @click="pageContext(-1)"
            />
            <el-button
              link
              type="primary"
              icon="ArrowRightBold"
              :title="$t('ticketMain.logViewer.nextPage')"
              :disabled="!context.hasNext || searching"
              @click="pageContext(1)"
            />
            <el-button
              link
              type="primary"
              :icon="contextViewMode === 'minimized' ? 'Plus' : 'Minus'"
              @click="toggleContextMode('minimized')"
            />
            <el-button
              link
              type="primary"
              :icon="contextViewMode === 'fullscreen' ? 'FullScreen' : 'Rank'"
              @click="toggleContextMode('fullscreen')"
            />
          </div>
        </div>
          <div
            ref="contextBlockRef"
            v-loading="contextLoading"
            :element-loading-text="$t('ticketMain.logViewer.loadingContext')"
            v-show="contextViewMode !== 'minimized'"
            :class="['log-content-block', 'log-context-block', { 'log-content-wrap': wrapEnabled }]"
            @mouseup="handleContextSelection"
            @keyup="handleContextSelection"
          >
          <template v-for="item in contextDisplayLines" :key="`${item.file}:${item.line}`">
            <span class="log-context-line"><span class="log-context-line-no">{{ item.paddedLine }}</span><span v-if="item.lineExpandable && !isLineExpanded(item)" class="log-context-line-content"><template v-for="(part, partIndex) in item.parts" :key="partIndex"><mark v-if="part.highlight" :class="['log-context-highlight', part.highlightClass]">{{ part.text }}</mark><span v-else>{{ part.text }}</span></template> <button class="log-line-expand-btn" @click="expandLine(item)">{{ $t('ticketMain.logViewer.expandFullContent', { size: item.expandSizeLabel }) }}</button></span><span v-else-if="item.lineExpandable && isLineExpanded(item)" class="log-context-line-content log-context-line-content-ph">{{ $t('ticketMain.logViewer.expandedSeeBelow') }}</span><span v-else class="log-context-line-content"><template v-for="(part, partIndex) in item.parts" :key="partIndex"><mark v-if="part.highlight" :class="['log-context-highlight', part.highlightClass]">{{ part.text }}</mark><span v-else>{{ part.text }}</span></template></span></span>
            <div
              v-if="item.lineExpandable && isLineExpanded(item)"
              :ref="setExpandedBlockRef(item)"
              :class="['log-line-expanded-block', { 'log-line-expanded-block-fullwidth': getExpandedMode(item) === 'fullwidth', 'log-line-expanded-block-fullscreen': getExpandedMode(item) === 'fullscreen' }]"
            >
              <div class="log-line-expanded-header">
                <span class="log-line-expanded-title">{{ $t('ticketMain.logViewer.fullContentTitle', { file: item.file, line: item.line }) }}</span>
                <div class="log-line-expanded-actions">
                  <button class="log-line-action-btn" @click="copyLineContent(item)" :title="isCopySuccess(item) ? $t('ticketMain.common.copied') : $t('ticketMain.logViewer.copyContent')">
                    {{ isCopySuccess(item) ? $t('ticketMain.logViewer.copiedMark') : $t('ticketMain.common.copy') }}
                  </button>
                  <button v-if="getExpandedMode(item) !== 'fullwidth'" class="log-line-action-btn" @click="toggleExpandedMode(item, 'fullwidth')" :title="$t('ticketMain.logViewer.fullwidthRead')">{{ $t('ticketMain.logViewer.fullwidth') }}</button>
                  <button v-else class="log-line-action-btn log-line-action-btn-active" @click="toggleExpandedMode(item, 'normal')" :title="$t('ticketMain.logViewer.restoreWidth')">{{ $t('ticketMain.logViewer.restore') }}</button>
                  <button v-if="getExpandedMode(item) !== 'fullscreen'" class="log-line-action-btn" @click="toggleExpandedMode(item, 'fullscreen')" :title="$t('ticketMain.logViewer.fullscreenRead')">{{ $t('ticketMain.logViewer.fullscreen') }}</button>
                  <button v-else class="log-line-action-btn log-line-action-btn-active" @click="toggleExpandedMode(item, 'normal')" :title="$t('ticketMain.logViewer.exitFullscreen')">{{ $t('ticketMain.logViewer.exitFullscreen') }}</button>
                  <button class="log-line-collapse-btn" @click="collapseLine(item)">{{ $t('ticketMain.common.collapse') }}</button>
                </div>
              </div>
              <pre class="log-line-expanded-content">{{ getExpandedContent(item) }}</pre>
            </div>
          </template>
        </div>
      </div>

      <!-- 日志准备全屏遮罩：覆盖弹窗 body，可点击关闭按钮或 ESC 取消 -->
      <div v-if="preparing" class="log-viewer-overlay">
        <div class="log-viewer-overlay-content">
          <el-icon class="log-viewer-overlay-spinner" :size="48"><Loading /></el-icon>
          <span class="log-viewer-overlay-title">{{ $t('ticketMain.logViewer.preparingLogs') }}</span>
          <el-progress :percentage="prepareProgress" :stroke-width="8" class="log-viewer-overlay-progress" />
          <span class="log-viewer-overlay-hint">{{ $t('ticketMain.logViewer.prepareHint') }}</span>
        </div>
      </div>
    </div>
  </el-dialog>
</template>

<script setup>
/**
 * 云端搜索日志查看器弹窗 — 共享组件。
 *
 * 供工单详情页和日志拉取管理页复用，提供关键字搜索、上下文查看、异常提取、高亮等功能。
 * 时间截取逻辑与此组件无关，仅用于拉取任务创建时的配置。
 */
import { computed, h, nextTick, onBeforeUnmount, onMounted, ref, watch } from 'vue'
import { useI18n } from 'vue-i18n'
import { useWindowSize } from '@vueuse/core'
import {
  prepareTicketLogs,
  listTicketLogFiles,
  searchTicketLogs,
  getTicketLogContext,
  getTicketLogErrors,
  getTicketLogLineContent,
  getTicketLogMemoryMetrics,
  streamTicketLogMemoryMetrics,
} from '@/api/ticket/ticket'
import { useLogPrepareProgress } from '@/views/ticket/hooks/useLogPrepareProgress'
import LogMemoryChartPanel from './LogMemoryChartPanel.vue'

const { t } = useI18n()

const props = defineProps({
  /** 控制弹窗可见性 */
  modelValue: { type: Boolean, default: false },
  /** 日志拉取记录对象，需包含 id, ticketId, ticketNo, title */
  record: { type: Object, default: null },
})

const emit = defineEmits(['update:modelValue'])

const { prepareWithDownloadProgress, getDownloadProgress } = useLogPrepareProgress()

// ── 弹窗可见性 ──
const visible = computed({
  get: () => props.modelValue,
  set: (val) => emit('update:modelValue', val),
})

// ── 对话框标题 ──
const dialogTitle = computed(() => {
  const ticketNo = String(props.record?.ticketNo || '').trim()
  const title = String(props.record?.title || props.record?.ticketTitle || '').trim()
  if (ticketNo && title) return `${t('ticketMain.logViewer.dialogTitle')} - ${ticketNo} - ${title}`
  if (ticketNo) return `${t('ticketMain.logViewer.dialogTitle')} - ${ticketNo}`
  if (title) return `${t('ticketMain.logViewer.dialogTitle')} - ${title}`
  return t('ticketMain.logViewer.dialogTitle')
})

// ── 准备状态 ──
const preparing = ref(false)
const prepareProgress = ref(0)
const prepareTimer = ref(null)

// ── 搜索状态 ──
const searching = ref(false)
// 上下文加载独立 loading：与全局 searching 分离，避免点击结果行时整块遮罩闪烁
const contextLoading = ref(false)
const hits = ref([])
const context = ref(null)
const errorSummary = ref(null)
const resultViewMode = ref('normal')
const contextViewMode = ref('normal')
const wrapEnabled = ref(false)
const availableFiles = ref([])
// ── 内存分析状态 ──
const memoryPanelVisible = ref(false)
const memoryChartPanelRef = ref(null)
// ── 图表-日志分栏状态 ──
// 内容根节点 ref，用于拖拽时计算比例
const viewerContentRef = ref(null)
// 窄视口（<1280px）用上下分栏，否则左右分栏
const isSplitVertical = computed(() => windowWidth.value < 1280)
// 图表区占比（会话内记忆，默认 0.4 即 40:60）
const splitRatio = ref(0.4)
const splitCssStyle = computed(() => ({ '--split-ratio': String(splitRatio.value) }))
// 内容区实测宽度：分栏模式下结果表格宽度必须按右栏实际宽度计算，否则表格会溢出被裁切
const contentWidth = ref(0)
// 内容区实测高度：结果表格高度按容器实际可用高度计算，避免固定 vh 在面板收起等
// 场景下列表超出显示区域、覆盖到日志详情收起区
const contentHeight = ref(0)
let contentResizeObserver = null
// 拖拽进行中的标记（非响应式即可）
let splitDragging = false
const memoryLoading = ref(false)
const memoryMetrics = ref(null)
const memoryError = ref('')
// ── 内存分析进度状态 ──
const memoryProgress = ref({ percent: 0, file: '', fileIndex: 0, fileCount: 0, points: 0 })
const memoryElapsedSeconds = ref(0)
const memoryElapsedTimer = ref(null)
const memoryAbortController = ref(null)
const memoryFallbackNotice = ref('')
// 解析完成后的短暂成功展示状态：进度条到 100% 并显示成功图标，停留片刻后切换为图表
const memorySuccessVisible = ref(false)
const memorySuccessTimer = ref(null)
const memoryProgressPercent = computed(() => {
  const percent = Math.round(Number(memoryProgress.value.percent) || 0)
  // 完成态固定展示 100%，成功图标由 el-progress 的 success 状态渲染
  if (memorySuccessVisible.value) return 100
  // 进行中最多展示 99%，避免中间文件解析到 100% 时过早出现成功图标
  return Math.min(99, Math.max(1, percent))
})
const memoryElapsedText = computed(() => formatMemoryDuration(memoryElapsedSeconds.value))
const memoryEtaText = computed(() => {
  const percent = Number(memoryProgress.value.percent) || 0
  if (percent < 3) return ''
  const etaSeconds = (memoryElapsedSeconds.value / percent) * (100 - percent)
  if (!Number.isFinite(etaSeconds) || etaSeconds <= 0) return ''
  return t('ticketMain.logViewer.etaPrefix', { time: formatMemoryDuration(etaSeconds) })
})

/** 将秒数格式化为“x 秒 / x 分 y 秒”的可读文案。 */
function formatMemoryDuration(seconds) {
  const value = Math.max(0, Math.round(Number(seconds) || 0))
  if (value < 60) return t('ticketMain.logViewer.durationSeconds', { n: value })
  return t('ticketMain.logViewer.durationMinutesSeconds', { m: Math.floor(value / 60), s: value % 60 })
}

/** 启动内存分析耗时计时器。 */
function startMemoryElapsedTimer() {
  stopMemoryElapsedTimer()
  const startedAt = Date.now()
  memoryElapsedSeconds.value = 0
  memoryElapsedTimer.value = window.setInterval(() => {
    memoryElapsedSeconds.value = (Date.now() - startedAt) / 1000
  }, 500)
}

/** 停止内存分析耗时计时器。 */
function stopMemoryElapsedTimer() {
  if (memoryElapsedTimer.value) {
    window.clearInterval(memoryElapsedTimer.value)
    memoryElapsedTimer.value = null
  }
}

/**
 * 展示内存分析完成状态：进度条定格 100% 并显示成功图标，短暂停留后自动切换为图表。
 * @returns {void} 无返回值
 */
function showMemorySuccess() {
  memoryProgress.value = { ...memoryProgress.value, percent: 100 }
  memoryLoading.value = false
  memorySuccessVisible.value = true
  if (memorySuccessTimer.value) {
    window.clearTimeout(memorySuccessTimer.value)
  }
  memorySuccessTimer.value = window.setTimeout(() => {
    memorySuccessVisible.value = false
    memorySuccessTimer.value = null
  }, 1500)
}

/** 隐藏内存分析完成状态并清理定时器。 */
function hideMemorySuccess() {
  if (memorySuccessTimer.value) {
    window.clearTimeout(memorySuccessTimer.value)
    memorySuccessTimer.value = null
  }
  memorySuccessVisible.value = false
}

/** 中止进行中的内存分析请求并清理计时器。 */
function abortMemoryAnalysis() {
  memoryAbortController.value?.abort()
  memoryAbortController.value = null
  stopMemoryElapsedTimer()
}
  hideMemorySuccess()
const hasFullscreenPanel = computed(
  () => resultViewMode.value === 'fullscreen' || contextViewMode.value === 'fullscreen'
    || hasExpandedFullscreen.value
)

const hasExpandedFullscreen = computed(() =>
  Object.values(expandedModeMap.value).includes('fullscreen')
)

const { width: windowWidth, height: windowHeight } = useWindowSize()

// ── 搜索表单 ──
const form = ref({
  keywords: '',
  searchMode: 'any',
  files: [],
  ignoreCase: false,
  wordRegexp: false,
  contextLines: 20,
  limit: 500,
})
const contextJumpLine = ref(1)
const resultSortOrder = ref('')

// ── 高亮状态 ──
const highlightKeywords = ref([])
const highlightText = ref('')
const highlightSummary = computed(() => highlightKeywords.value.join('、'))
const selectionHighlightKeyword = ref('')
const selectionHighlightOwned = ref(false)
const contextBlockRef = ref(null)

const highlightNamePrefix = 'ticket-log-context-highlight'
const highlightColorCount = 20
const highlightNativeNames = Array.from({ length: highlightColorCount }, (_, index) =>
  `${highlightNamePrefix}-${index}`
)
const nativeHighlightSupported = computed(() =>
  Boolean(
    window.CSS?.highlights &&
    typeof window.Highlight === 'function' &&
    typeof window.Range === 'function'
  )
)

// ── 文件选项 ──
const fileOptions = computed(() => availableFiles.value)

// ── 上下文展示行 ──
// 预展示截断阈值：后端单行上限 100KB 仍会撑出几十屏文本，导致"展开完整内容"按钮
// 被推到很远处；前端再截到约一屏高度的字符量，按钮紧跟预览尾部，完整内容仍由展开接口获取
const CONTEXT_LINE_PREVIEW_LIMIT = 2000

const contextDisplayLines = computed(() => {
  const lines = context.value?.lines || []
  return lines.map((item) => {
    const rawContent = item.content || ''
    // 展示层截断只影响预览渲染，content 保留原始值，复制与展开不受影响
    const previewTruncated = rawContent.length > CONTEXT_LINE_PREVIEW_LIMIT
    const previewContent = previewTruncated ? `${rawContent.slice(0, CONTEXT_LINE_PREVIEW_LIMIT)}…` : rawContent
    return {
      file: item.file || context.value?.file || '',
      line: item.line,
      paddedLine: `${String(item.line).padStart(6, ' ')}  `,
      content: rawContent,
      contentLength: item.contentLength || 0,
      contentTruncated: item.contentTruncated || false,
      // 是否需要走"展开完整内容"流程：后端截断行 或 前端预展示截断行
      lineExpandable: item.contentTruncated || previewTruncated,
      // 展开按钮上的大小标注：后端截断行用后端上报的原始长度，纯前端截断行用当前内容长度
      expandSizeLabel: formatFileSize(item.contentTruncated ? (item.contentLength || 0) : rawContent.length),
      parts: nativeHighlightSupported.value
        ? [{ text: previewContent, highlight: false }]
        : splitHighlightParts(previewContent),
    }
  })
})

// ── 超大行展开/收起状态 ──
const expandedLineMap = ref({})
const loadingLineSet = ref(new Set())
const expandedModeMap = ref({})
const copySuccessMap = ref({})

/**
 * 生成展开行的唯一标识键。
 * @param {{ file: string, line: number }} item 上下文行
 * @returns {string} 唯一键
 */
function expandedLineKey(item) {
  return `${item.file}:${item.line}`
}

/**
 * 判断指定行是否已展开完整内容。
 * @param {{ file: string, line: number }} item 上下文行
 * @returns {boolean} 是否已展开
 */
function isLineExpanded(item) {
  const key = expandedLineKey(item)
  return key in expandedLineMap.value
}

/**
 * 获取已展开行的完整内容。
 * @param {{ file: string, line: number }} item 上下文行
 * @returns {string} 完整内容
 */
function getExpandedContent(item) {
  const key = expandedLineKey(item)
  return expandedLineMap.value[key] || ''
}

/**
 * 格式化文件大小。
 * @param {number} bytes 字节数
 * @returns {string} 可读大小
 */
function formatFileSize(bytes) {
  const size = Number(bytes || 0)
  if (size <= 0) return '0 B'
  if (size < 1024) return `${size} B`
  if (size < 1024 * 1024) return `${(size / 1024).toFixed(1)} KB`
  return `${(size / (1024 * 1024)).toFixed(2)} MB`
}

/**
 * 展开截断行，请求后端获取完整内容。
 * 展开成功后自动滚动定位到完整内容窗口顶部，避免用户误以为内容"消失"。
 * @param {{ file: string, line: number }} item 上下文行
 * @returns {Promise<void>}
 */
async function expandLine(item) {
  const key = expandedLineKey(item)
  if (key in expandedLineMap.value || loadingLineSet.value.has(key)) return
  loadingLineSet.value.add(key)
  try {
    const ticketId = props.record?.ticketId || 0
    const recordId = props.record?.id
    const response = await getTicketLogLineContent({
      ticket_id: ticketId,
      record_id: recordId,
      file: item.file,
      line: item.line,
    })
    expandedLineMap.value = { ...expandedLineMap.value, [key]: typeof response === 'string' ? response : (response?.data || '') }
    // 等待展开块渲染完成后滚动到其顶部，让用户能直接看到完整内容窗口
    await nextTick()
    const blockEl = expandedBlockRefs.value.get(key)
    if (blockEl) {
      blockEl.scrollIntoView({ behavior: 'smooth', block: 'start' })
    }
  } catch {
    // 加载失败时静默处理，不展开
  } finally {
    loadingLineSet.value.delete(key)
  }
}

// ── 展开块元素引用：key -> DOM 元素，用于展开后滚动定位 ──
const expandedBlockRefs = ref(new Map())

/**
 * 生成展开块动态 ref 收集函数。
 * @param {{ file: string, line: number }} item 上下文行
 * @returns {Function} 挂载到 :ref 的回调
 */
function setExpandedBlockRef(item) {
  return (el) => {
    if (el) {
      expandedBlockRefs.value.set(expandedLineKey(item), el)
    } else {
      expandedBlockRefs.value.delete(expandedLineKey(item))
    }
  }
}

/**
 * 收起已展开的超大行。
 * @param {{ file: string, line: number }} item 上下文行
 */
function collapseLine(item) {
  const key = expandedLineKey(item)
  const next = { ...expandedLineMap.value }
  delete next[key]
  expandedLineMap.value = next
  const nextMode = { ...expandedModeMap.value }
  delete nextMode[key]
  expandedModeMap.value = nextMode
  const nextCopy = { ...copySuccessMap.value }
  delete nextCopy[key]
  copySuccessMap.value = nextCopy
}

/**
 * 获取当前行的展开模式。
 * @param {{ file: string, line: number }} item 上下文行
 * @returns {'normal'|'fullwidth'|'fullscreen'} 展开模式
 */
function getExpandedMode(item) {
  return expandedModeMap.value[expandedLineKey(item)] || 'normal'
}

/**
 * 切换当前行的展开模式。
 * @param {{ file: string, line: number }} item 上下文行
 * @param {'normal'|'fullwidth'|'fullscreen'} mode 目标模式
 */
function toggleExpandedMode(item, mode) {
  expandedModeMap.value = { ...expandedModeMap.value, [expandedLineKey(item)]: mode }
}

/**
 * 复制展开行的完整内容到剪贴板。
 * @param {{ file: string, line: number }} item 上下文行
 * @returns {Promise<void>}
 */
async function copyLineContent(item) {
  const key = expandedLineKey(item)
  const content = getExpandedContent(item)
  if (!content) return
  try {
    await navigator.clipboard.writeText(content)
    copySuccessMap.value = { ...copySuccessMap.value, [key]: true }
    setTimeout(() => {
      const next = { ...copySuccessMap.value }
      delete next[key]
      copySuccessMap.value = next
    }, 2000)
  } catch {
    // 复制失败静默处理
  }
}

/**
 * 判断指定行复制是否成功（用于显示"已复制"反馈）。
 * @param {{ file: string, line: number }} item 上下文行
 * @returns {boolean} 是否复制成功
 */
function isCopySuccess(item) {
  return !!copySuccessMap.value[expandedLineKey(item)]
}

/**
 * 搜索结果区改为虚拟表格，避免大结果集在普通表格下卡顿。
 * 宽高继续沿用原先布局逻辑，只是改成虚拟表格可直接使用的数值。
 */
const resultTableWidth = computed(() => {
  // 左右分栏：右栏宽度 = 内容区宽度 - 分隔条 - 图表列，再扣除面板内边距
  if (memoryPanelVisible.value && !isSplitVertical.value && contentWidth.value > 0) {
    const mainWidth = (contentWidth.value - 6) * (1 - splitRatio.value)
    return Math.max(mainWidth - 40, 480)
  }
  // 上下分栏：宽度即内容区宽度，扣除面板内边距
  if (memoryPanelVisible.value && isSplitVertical.value && contentWidth.value > 0) {
    return Math.max(contentWidth.value - 40, 480)
  }
  return Math.max((windowWidth.value || 0) - 64, 720)
})

const resultTableHeight = computed(() => {
  if (resultViewMode.value === 'fullscreen') {
    return Math.max((windowHeight.value || 0) - 170, 240)
  }
  // 结果面板实际可用高度 = 内容区实测高度 - 面板头部等开销（约 92px：头部 32 + mb16 间距 +
  // 面板内边距 20 + 表格余量 24）。按容器实测计算而不是固定 windowHeight 推算，
  // 避免上下文面板收起后（内容区出现滚动）表格高度仍按旧窗口值撑大，
  // 列表溢出覆盖到日志详情收起区。
  if (contentHeight.value > 0) {
    return Math.max(contentHeight.value - 92, 240)
  }
  // 容器尺寸未就绪（弹窗首帧）时退回窗口推算值
  if (!context.value || contextViewMode.value === 'minimized') {
    return Math.max((windowHeight.value || 0) - 250, 240)
  }
  return 320
})

const RESULT_COLUMN_DEFAULT_WIDTHS = {
  file: 140,
  line: 90,
  content: 360,
  actions: 130,
}

const RESULT_COLUMN_MIN_WIDTHS = {
  file: 120,
  line: 80,
  content: 260,
  actions: 120,
}

const resultColumnWidths = ref({ ...RESULT_COLUMN_DEFAULT_WIDTHS })
const resultColumnResizeState = ref(null)

function renderHitTextCell(className, value, style) {
  const text = String(value ?? '')
  return h('span', { class: className, style, title: text }, text)
}

/**
 * 从日志命中行提取可显示、可排序的时间；没有标准时间时保留为空。
 * @param {string} content 日志命中行内容
 * @returns {{ text: string, value: number|null }} 日志时间文本与时间戳
 */
function extractLogTime(content) {
  const text = String(content || '')
  const dateTimeMatch = text.match(/\b(20\d{2}[-/]\d{1,2}[-/]\d{1,2}[ T]\d{1,2}:\d{2}:\d{2}(?:[,.]\d{1,6})?)/)
  const timeMatch = text.match(/\b(\d{1,2}:\d{2}:\d{2}(?:[,.]\d{1,6})?)/)
  const matched = dateTimeMatch?.[1] || timeMatch?.[1] || ''
  if (!matched) return { text: '', value: null }
  const normalized = dateTimeMatch
    ? matched.replace(/\//g, '-').replace(',', '.').replace(' ', 'T')
    : `1970-01-01T${matched.replace(',', '.')}`
  const value = Date.parse(normalized)
  return { text: matched, value: Number.isFinite(value) ? value : null }
}

/**
 * 获取当前结果列宽，并在缺省时回退到默认值。
 * @param {keyof typeof RESULT_COLUMN_DEFAULT_WIDTHS} columnKey 列键
 * @returns {number} 当前列宽
 */
function getResultColumnWidth(columnKey) {
  return Number(resultColumnWidths.value[columnKey] || RESULT_COLUMN_DEFAULT_WIDTHS[columnKey] || 0)
}

/**
 * 将列宽限制在安全范围内，避免拖拽后列完全消失。
 * @param {keyof typeof RESULT_COLUMN_DEFAULT_WIDTHS} columnKey 列键
 * @param {number} width 目标宽度
 * @returns {number} 修正后的列宽
 */
function clampResultColumnWidth(columnKey, width) {
  const minWidth = Number(RESULT_COLUMN_MIN_WIDTHS[columnKey] || 80)
  return Math.max(Math.round(Number(width) || minWidth), minWidth)
}

/**
 * 返回当前时间排序箭头，未排序时显示中性箭头。
 * @returns {string} 排序箭头
 */
function getResultSortIndicator() {
  if (resultSortOrder.value === 'asc') return '▲'
  if (resultSortOrder.value === 'desc') return '▼'
  return '↕'
}

/**
 * 开始拖动结果表列宽，仅更新当前列宽状态，不改动命中数据。
 * @param {PointerEvent} event 指针按下事件
 * @param {keyof typeof RESULT_COLUMN_DEFAULT_WIDTHS} columnKey 列键
 * @returns {void}
 */
function startResultColumnResize(event, columnKey) {
  // Pointer Events 同时覆盖鼠标、触控板和触摸屏；只允许鼠标左键开始调整。
  if (!columnKey || (event.pointerType === 'mouse' && event.button !== 0)) return
  event.preventDefault()
  event.stopPropagation()
  resultColumnResizeState.value = {
    columnKey,
    startX: Number(event.clientX || 0),
    startWidth: getResultColumnWidth(columnKey),
  }

  // 捕获指针，防止拖动过快离开手柄后丢失 move / up 事件。
  event.currentTarget?.setPointerCapture?.(event.pointerId)
  document.body.classList.add('log-viewer-column-resizing')
  window.addEventListener('pointermove', handleResultColumnResize)
  window.addEventListener('pointerup', stopResultColumnResize)
  window.addEventListener('pointercancel', stopResultColumnResize)
}

/**
 * 在拖拽过程中实时更新列宽；虚拟表格仅重算列配置，性能影响有限。
 * @param {PointerEvent} event 指针移动事件
 * @returns {void}
 */
function handleResultColumnResize(event) {
  const state = resultColumnResizeState.value
  if (!state) return
  const deltaX = Number(event.clientX || 0) - state.startX
  const nextWidth = clampResultColumnWidth(state.columnKey, state.startWidth + deltaX)
  resultColumnWidths.value = {
    ...resultColumnWidths.value,
    [state.columnKey]: nextWidth,
  }
}

/** 停止列宽拖拽并清理全局事件。 */
function stopResultColumnResize() {
  if (!resultColumnResizeState.value) return
  resultColumnResizeState.value = null
  document.body.classList.remove('log-viewer-column-resizing')
  window.removeEventListener('pointermove', handleResultColumnResize)
  window.removeEventListener('pointerup', stopResultColumnResize)
  window.removeEventListener('pointercancel', stopResultColumnResize)
}

/**
 * 渲染带可选排序入口和列宽拖拽手柄的表头。
 * @param {{ title: string, columnKey: keyof typeof RESULT_COLUMN_DEFAULT_WIDTHS, sortable?: boolean }} options 表头配置
 * @returns {import('vue').VNode} 表头节点
 */
function renderResultHeader(options) {
  const { title, columnKey, sortable = false } = options
  const titleNode = sortable
    ? h(
        'span',
        {
          class: 'log-hit-sort-header',
          role: 'button',
          tabindex: 0,
          title: t('ticketMain.logViewer.sortTimeTip'),
          'aria-label': t('ticketMain.logViewer.sortTimeAria'),
          onClick: toggleLogTimeSort,
          onKeydown: (event) => {
            if (event.key !== 'Enter' && event.key !== ' ') return
            event.preventDefault()
            toggleLogTimeSort()
          },
        },
        [
          h('span', title),
          h('span', { class: 'log-hit-sort-indicator' }, getResultSortIndicator()),
        ]
      )
    : h('span', { class: 'log-hit-header-title', title }, title)
  const resizeHandle =
    columnKey === 'actions'
      ? null
      : h('span', {
          class: 'log-hit-resize-handle',
          role: 'separator',
          title: t('ticketMain.logViewer.resizeColumnTip'),
          'aria-label': t('ticketMain.logViewer.resizeColumnAria', { title }),
          onPointerdown: (event) => startResultColumnResize(event, columnKey),
        })
  return h('div', { class: 'log-hit-header-cell' }, [titleNode, resizeHandle])
}

const resultTableColumns = computed(() => [
  {
    key: 'file',
    dataKey: 'file',
    title: t('ticketMain.logViewer.colFile'),
    width: getResultColumnWidth('file'),
    minWidth: RESULT_COLUMN_MIN_WIDTHS.file,
    headerCellRenderer: () => renderResultHeader({ title: t('ticketMain.logViewer.colFile'), columnKey: 'file' }),
    cellRenderer: ({ rowData }) => renderHitTextCell('log-hit-cell log-hit-cell-file', rowData.file),
  },
  {
    key: 'line',
    dataKey: 'line',
    title: t('ticketMain.logViewer.colLine'),
    width: getResultColumnWidth('line'),
    minWidth: RESULT_COLUMN_MIN_WIDTHS.line,
    align: 'center',
    headerCellRenderer: () => renderResultHeader({ title: t('ticketMain.logViewer.colLine'), columnKey: 'line' }),
    cellRenderer: ({ rowData }) => renderHitTextCell('log-hit-cell log-hit-cell-line', rowData.line),
  },
  {
    key: 'content',
    dataKey: 'content',
    title: t('ticketMain.logViewer.colContent'),
    width: getResultColumnWidth('content'),
    minWidth: RESULT_COLUMN_MIN_WIDTHS.content,
    flexGrow: 1,
    headerCellRenderer: () =>
      renderResultHeader({ title: t('ticketMain.logViewer.colContent'), columnKey: 'content', sortable: true }),
    cellRenderer: ({ rowData }) =>
      renderHitTextCell(
        'log-hit-cell log-hit-cell-content',
        `${String(rowData.content ?? '')}${rowData.contentTruncated ? '...' : ''}`,
        {
          display: 'inline-block',
          maxWidth: '100%',
          overflow: 'hidden',
          textOverflow: 'ellipsis',
          whiteSpace: 'nowrap',
          verticalAlign: 'top',
        }
      ),
  },
  {
    key: 'actions',
    title: t('ticketMain.index.actions'),
    width: getResultColumnWidth('actions'),
    minWidth: RESULT_COLUMN_MIN_WIDTHS.actions,
    fixed: 'right',
    align: 'center',
    headerCellRenderer: () => renderResultHeader({ title: t('ticketMain.index.actions'), columnKey: 'actions' }),
    cellRenderer: ({ rowData }) =>
      h(
        'el-button',
        {
          type: 'button',
          class: 'log-hit-action-btn',
          title: t('ticketMain.logViewer.searchInFile'),
          onClick: (event) => {
            event.stopPropagation()
            searchInFile(rowData.file)
          },
        },
        t('ticketMain.logViewer.searchInFile')
      ),
  },
])
const resultTableRowEventHandlers = {
  onClick: ({ rowData }) => {
    selectHit(rowData)
  },
}

// ── 打开弹窗时准备日志 ──
watch(
  () => props.modelValue,
  (open) => {
    if (!open) return
    const ticketId = props.record?.ticketId || 0
    const recordId = props.record?.id
    if (!recordId) return
    preparing.value = true
    prepareProgress.value = 0
    startPrepareProgressPolling(ticketId, recordId)
    // 弹窗内容此刻才渲染完成，补挂内容区尺寸监听
    nextTick(() => attachContentObserver())
    prepareWithDownloadProgress(ticketId, recordId, () => prepareTicketLogs(ticketId, recordId))
      .then(() => {
        if (!visible.value || props.record?.id !== recordId) return
        // 日志准备完成，重置查看器状态
        resetViewerState()
        return loadFileOptions(ticketId, recordId)
      })
      .finally(() => {
        stopPrepareProgressPolling()
        preparing.value = false
        prepareProgress.value = 0
      })
  }
)

function resetViewerState() {
  hits.value = []
  context.value = null
  contextLoading.value = false
  errorSummary.value = null
  availableFiles.value = []
  form.value.keywords = ''
  form.value.files = []
  form.value.ignoreCase = false
  form.value.wordRegexp = false
  contextJumpLine.value = 1
  resultSortOrder.value = ''
  resultColumnWidths.value = { ...RESULT_COLUMN_DEFAULT_WIDTHS }
  stopResultColumnResize()
  clearHighlight()
  resultViewMode.value = 'normal'
  contextViewMode.value = 'normal'
  wrapEnabled.value = false
  expandedLineMap.value = {}
  loadingLineSet.value.clear()
  expandedModeMap.value = {}
  copySuccessMap.value = {}
  memoryPanelVisible.value = false
  memoryLoading.value = false
  memoryMetrics.value = null
  memoryError.value = ''
  memoryFallbackNotice.value = ''
  abortMemoryAnalysis()
}

/**
 * 加载当前日志拉取记录的全部可搜索文件，并保留后端返回顺序。
 * @param {number|string} ticketId 工单ID
 * @param {number|string} recordId 日志拉取记录ID
 * @returns {Promise<void>} 文件列表加载完成后的 Promise
 */
function loadFileOptions(ticketId, recordId) {
  return listTicketLogFiles(ticketId, recordId)
    .then((response) => {
      if (!visible.value || props.record?.id !== recordId) return
      const files = []
      const seen = new Set()
      const responseFiles = response?.data || []
      responseFiles.forEach((item) => {
        const file = String(item?.file || item || '').trim()
        if (file && !seen.has(file)) {
          seen.add(file)
          files.push(file)
        }
      })
      availableFiles.value = files
    })
    .catch(() => {
      if (visible.value && props.record?.id === recordId) {
        availableFiles.value = []
      }
    })
}

/**
 * 切换内存分析面板显示，首次展开时自动加载当前记录的监控数据。
 * @returns {void} 无返回值
 */
function toggleMemoryPanel() {
  memoryPanelVisible.value = !memoryPanelVisible.value
  if (memoryPanelVisible.value) {
    // 重新展开图表时保持上次拖拽的栏比，图表容器尺寸变化后需重绘
    nextTick(() => memoryChartPanelRef.value?.resizeCharts())
    if (!memoryMetrics.value) {
      loadMemoryMetrics()
    }
  } else {
    abortMemoryAnalysis()
  }
}

/**
 * 加载当前日志拉取记录的进程资源监控数据，用于内存分析图表。
 * @returns {void} 无返回值
 */
function loadMemoryMetrics() {
  const ticketId = props.record?.ticketId || 0
  const recordId = props.record?.id
  if (!recordId) return
  // 中止上一次未完成的分析，避免旧事件写入新一轮进度
  abortMemoryAnalysis()
  const controller = new AbortController()
  memoryAbortController.value = controller
  memoryLoading.value = true
  memoryError.value = ''
  memoryMetrics.value = null
  memoryProgress.value = { percent: 0, file: '', fileIndex: 0, fileCount: 0, points: 0 }
  memoryFallbackNotice.value = ''
  startMemoryElapsedTimer()
  const finishLoading = () => {
    if (memoryAbortController.value === controller) {
      memoryAbortController.value = null
    }
    stopMemoryElapsedTimer()
    memoryLoading.value = false
    hideMemorySuccess()
  }
  streamTicketLogMemoryMetrics(
    { ticketId, recordId, maxPoints: 2000, files: (form.files || []).join(',') },
    {
      signal: controller.signal,
      onStart: (event) => {
        memoryProgress.value = {
          ...memoryProgress.value,
          fileCount: Number(event?.fileCount) || 0,
        }
      },
      onProgress: (event) => {
        memoryProgress.value = {
          percent: Number(event?.percent) || 0,
          file: String(event?.file || ''),
          fileIndex: Number(event?.fileIndex) || 0,
          fileCount: Number(event?.fileCount) || memoryProgress.value.fileCount,
          points: Number(event?.points) || 0,
        }
      },
      onResult: (data) => {
        memoryMetrics.value = data
        // 结果已就绪：进度条定格 100% 并显示成功图标，短暂停留后切换图表
        showMemorySuccess()
      },
    }
  )
    .catch(async (error) => {
      // 用户主动中止（关闭面板/刷新）不算错误
      if (error?.name === 'AbortError') return
      // 流式通道不可用（404 旧后端 / 613 等网关自定义码 / 网络错误）时，
      // 降级为一次性接口，保证图表功能不被网关阻断
      if (Number(error?.status) === 404 || Number(error?.status) === 613 || !Number(error?.status)) {
        memoryFallbackNotice.value = t('ticketMain.logViewer.memoryFallbackNotice')
        try {
          const response = await getTicketLogMemoryMetrics({ ticketId, recordId, maxPoints: 2000, files: [...(form.files || [])] })
          memoryMetrics.value = response?.data || null
          showMemorySuccess()
        } catch (fallbackError) {
          memoryError.value = String(
            fallbackError?.message || fallbackError || t('ticketMain.logViewer.msgMemoryLoadFailed')
          )
          memoryMetrics.value = null
        }
        memoryFallbackNotice.value = ''
        finishLoading()
        return
      }
      memoryError.value = String(error?.message || error || t('ticketMain.logViewer.msgMemoryLoadFailed'))
      memoryMetrics.value = null
      finishLoading()
    })
    .finally(() => {
      if (memoryLoading.value) {
        finishLoading()
      }
    })
}

/**
 * 启动日志准备下载进度轮询，从 useLogPrepareProgress 获取后端下载进度并更新弹窗进度条。
 * @param {number|string} ticketId 工单ID
 * @param {number|string} recordId 日志拉取记录ID
 */
function startPrepareProgressPolling(ticketId, recordId) {
  stopPrepareProgressPolling()
  const poll = () => {
    const progress = getDownloadProgress(ticketId, recordId)
    if (progress) {
      prepareProgress.value = progress.percentage
    }
    prepareTimer.value = window.setTimeout(poll, 400)
  }
  poll()
}

/** 停止日志准备进度轮询。 */
function stopPrepareProgressPolling() {
  if (prepareTimer.value) {
    window.clearTimeout(prepareTimer.value)
    prepareTimer.value = null
  }
}

function handleClosed() {
  stopPrepareProgressPolling()
  preparing.value = false
  prepareProgress.value = 0
  resetViewerState()
}

// ── 关键字归一化 ──
/**
 * 归一化日志搜索关键字，并将搜索关键字上限提升到 20 个。
 * @param {unknown} value 搜索关键字输入
 * @returns {string[]} 去重后的搜索关键字列表
 */
function normalizeSearchKeywords(value) {
  const rawItems = Array.isArray(value) ? value : String(value || '').split(/[\n,，;；]+/)
  const keywords = []
  rawItems.forEach((item) => {
    const keyword = String(item || '').trim()
    if (keyword && !keywords.includes(keyword)) {
      keywords.push(keyword.slice(0, 200))
    }
  })
  return keywords.slice(0, 20)
}

/**
 * 归一化高亮关键字，最多保留 20 个，避免一次性高亮过多关键词影响阅读与渲染。
 * @param {unknown} value 高亮关键字输入
 * @returns {string[]} 去重后的高亮关键字列表
 */
function normalizeHighlightKeywords(value) {
  const rawItems = Array.isArray(value) ? value : String(value || '').split(/[\n,，;；]+/)
  const keywords = []
  rawItems.forEach((item) => {
    const keyword = String(item || '').trim()
    if (keyword && !keywords.includes(keyword)) {
      keywords.push(keyword.slice(0, 200))
    }
  })
  return keywords.slice(0, 20)
}

/**
 * 归一化上下文高亮关键字，保留输入顺序但会在渲染前按长度降序匹配。
 * @returns {{ keyword: string, keywordIndex: number }[]} 可用于高亮渲染的关键字条目
 */
function getHighlightKeywordEntries() {
  return Array.from(new Set(highlightKeywords.value || []))
    .map((item, keywordIndex) => ({
      keyword: String(item || '').trim(),
      keywordIndex,
    }))
    .filter((item) => item.keyword)
    .sort(
      (left, right) =>
        right.keyword.length - left.keyword.length || left.keywordIndex - right.keywordIndex
    )
}
/**
 * 归一化已选搜索文件，保留选择顺序并去除空项。
 * @param {unknown} value 文件选择值
 * @returns {string[]} 可安全提交的相对文件路径列表
 */
function normalizeSelectedFiles(value) {
  const files = []
  const rawFiles = Array.isArray(value) ? value : [value]
  rawFiles.forEach((item) => {
    const file = String(item || '').trim()
    if (file && !files.includes(file)) files.push(file)
  })
  return files
}

// ── 搜索 ──
function searchKeyword() {
  const keywords = normalizeSearchKeywords(form.value.keywords)
  const files = normalizeSelectedFiles(form.value.files)
  if (!keywords.length) {
    if (files.length) {
      hits.value = []
      context.value = null
      errorSummary.value = null
      contextJumpLine.value = 1
      resultSortOrder.value = ''
      loadContext(files[0], 1)
    }
    return
  }
  form.value.keywords = keywords.join('\n')
  syncHighlightKeywords(keywords)
  searching.value = true
  const contextLines = Number(form.value.contextLines || 0)
  const limit = Math.min(Math.max(Number(form.value.limit || 500), 1), 5000)
  const payload = {
    ticketId: props.record?.ticketId || 0,
    recordId: props.record?.id,
    keywords,
    searchMode: String(form.value.searchMode || 'any').trim().toLowerCase() === 'all' ? 'all' : 'any',
    files,
    ignoreCase: Boolean(form.value.ignoreCase),
    wordRegexp: Boolean(form.value.wordRegexp),
    contextBefore: contextLines,
    contextAfter: contextLines,
    limit,
    withContext: false,
  }
  searchTicketLogs(payload)
    .then((response) => {
      setHits(response?.data || [])
    })
    .finally(() => {
      searching.value = false
    })
}

function setHits(rows = []) {
  hits.value = rows.map((item, index) => {
    const logTime = extractLogTime(item.content)
    return {
      ...item,
      hitKey: `${item.file || ''}:${item.line || 0}:${index}`,
      hitSortIndex: index,
      logTime: logTime.text,
      logTimeValue: logTime.value,
    }
  })
  context.value = null
  contextJumpLine.value = 1
  resultSortOrder.value = ''
  if (hits.value.length === 1) {
    selectHit(hits.value[0])
  }
}

function selectHit(row) {
  if (!row) return
  ensureSearchKeywordsHighlighted()
  loadContext(row.file, row.line)
  // 反向联动：分栏图表可见时在曲线上按时间就近画标记线（logTimeValue 为毫秒 epoch）
  if (memoryPanelVisible.value) {
    memoryChartPanelRef.value?.highlightTime(row.logTimeValue)
  }
}

/**
 * 曲线点点击联动：跳转到数据点对应的日志行上下文（分栏模式下图表保持可见）。
 * @param {{ file: string, line: number }} payload 曲线点携带的文件与行号
 * @returns {void} 无返回值
 */
function handleMemoryPointClick(payload) {
  const file = String(payload?.file || '')
  const line = Number(payload?.line) || 0
  if (!file || !line) return
  loadContext(file, line)
}

/**
 * 分栏拖拽：按下分隔条后跟随鼠标更新图表区占比。
 * 横向模式按 X 计算宽度占比，纵向模式按 Y 计算高度占比（扣除工具栏高度）。
 * @param {MouseEvent} event mousedown 事件
 * @returns {void} 无返回值
 */
function startSplitDrag(event) {
  const contentEl = viewerContentRef.value
  if (!contentEl) return
  splitDragging = true
  document.body.style.cursor = isSplitVertical.value ? 'row-resize' : 'col-resize'
  document.body.style.userSelect = 'none'
  const move = (e) => {
    if (!splitDragging) return
    const rect = contentEl.getBoundingClientRect()
    if (isSplitVertical.value) {
      const controlsEl = contentEl.querySelector('.log-view-controls')
      const controlsHeight = controlsEl ? controlsEl.offsetHeight : 0
      const usable = rect.height - controlsHeight - 6
      if (usable > 100) {
        splitRatio.value = Math.min(0.7, Math.max(0.15, (e.clientY - rect.top - controlsHeight) / usable))
      }
    } else {
      const usable = rect.width - 6
      if (usable > 100) {
        splitRatio.value = Math.min(0.7, Math.max(0.2, (e.clientX - rect.left) / usable))
      }
    }
  }
  const stop = () => {
    splitDragging = false
    document.body.style.cursor = ''
    document.body.style.userSelect = ''
    window.removeEventListener('mousemove', move)
    window.removeEventListener('mouseup', stop)
    // 拖拽结束后重绘曲线，适配容器尺寸变化
    memoryChartPanelRef.value?.resizeCharts()
  }
  window.addEventListener('mousemove', move)
  window.addEventListener('mouseup', stop)
}

function loadContext(file, line) {
  const ticketId = props.record?.ticketId || 0
  if (!file || !line) return
  const contextLines = Number(form.value.contextLines || 0)
  // 上下文加载使用独立 loading 标记：不触发全局 v-loading 遮罩与结果面板
  // 高度类切换（log-view-panel-fill 依赖 context 是否存在），避免点击结果行时页面闪烁
  contextLoading.value = true
  getTicketLogContext({
    ticketId,
    record_id: props.record?.id,
    file,
    line,
    before: contextLines,
    after: contextLines,
  })
    .then((response) => {
      context.value = response?.data || null
      contextJumpLine.value = Number(context.value?.line || line || 1)
      expandedLineMap.value = {}
      loadingLineSet.value.clear()
      expandedModeMap.value = {}
      copySuccessMap.value = {}
      scrollToContextLine()
    })
    .finally(() => {
      contextLoading.value = false
    })
}

/**
 * 跳转当前上下文文件的指定行，并沿用当前上下文行数设置。
 * @returns {void}
 */
function jumpToContextLine() {
  const file = String(context.value?.file || '').trim()
  const line = Math.max(Math.floor(Number(contextJumpLine.value || 1)), 1)
  if (!file) return
  loadContext(file, line)
}

/**
 * 加载完成后把上下文块滚动到目标行可见位置。
 * 通过目标行号最接近的行元素定位，找不到时回退到块的 1/3 高度处，
 * 保证目标行大致出现在视口上部而不被头部遮挡。
 * @returns {void}
 */
function scrollToContextLine() {
  nextTick(() => {
    const block = contextBlockRef.value
    if (!block) return
    const targetLine = Math.floor(Number(context.value?.line || contextJumpLine.value || 0))
    let targetEl = null
    if (targetLine > 0) {
      // 行号元素文本为 6 位补零格式，trim 后 Number 解析；
      // 找不到精确行号时退化为最后一个行号小于目标的行做近似定位
      const lineEls = block.querySelectorAll('.log-context-line')
      for (const el of lineEls) {
        const lineNoEl = el.querySelector('.log-context-line-no')
        const lineNo = Number(String(lineNoEl?.textContent || '').trim())
        if (Number.isFinite(lineNo) && lineNo === targetLine) {
          targetEl = el
          break
        }
        // 目标行可能不在当前上下文范围（上下文被压缩），
        // 记录最后一个行号小于目标的行作为近似定位点
        if (Number.isFinite(lineNo) && lineNo < targetLine) {
          targetEl = el
        }
        if (Number.isFinite(lineNo) && lineNo > targetLine) {
          break
        }
      }
    }
    if (targetEl) {
      targetEl.scrollIntoView({ block: 'center', behavior: 'auto' })
    } else {
      block.scrollTop = block.scrollHeight / 3
    }
  })
}

/**
 * 合并当前搜索词到高亮输入框，保留已有的手工或选区高亮词。
 * @returns {void}
 */
function ensureSearchKeywordsHighlighted() {
  const searchKeywords = normalizeSearchKeywords(form.value.keywords)
  const missingKeywords = searchKeywords.filter((keyword) => !highlightKeywords.value.includes(keyword))
  if (!missingKeywords.length) return
  syncHighlightKeywords([...highlightKeywords.value, ...missingKeywords])
}

/**
 * 切换当前已加载日志结果的时间排序方向，不触发新的日志搜索。
 * @returns {void}
 */
function toggleLogTimeSort() {
  resultSortOrder.value = resultSortOrder.value === 'asc' ? 'desc' : 'asc'
  const direction = resultSortOrder.value === 'asc' ? 1 : -1
  hits.value = [...hits.value].sort((left, right) => {
    const leftValue = left.logTimeValue
    const rightValue = right.logTimeValue
    if (!Number.isFinite(leftValue) && !Number.isFinite(rightValue)) return left.hitSortIndex - right.hitSortIndex
    if (!Number.isFinite(leftValue)) return 1
    if (!Number.isFinite(rightValue)) return -1
    return (leftValue - rightValue) * direction || left.hitSortIndex - right.hitSortIndex
  })
}

function pageContext(direction) {
  if (!context.value) return
  if (direction > 0) {
    loadContext(context.value.nextFile, context.value.nextLine)
  } else {
    loadContext(context.value.prevFile, context.value.prevLine)
  }
}

// ── 异常提取 ──
function loadErrors() {
  const ticketId = props.record?.ticketId || 0
  const limit = Math.min(Math.max(Number(form.value.limit || 500), 1), 5000)
  searching.value = true
  getTicketLogErrors({ ticketId, recordId: props.record?.id, limit })
    .then((response) => {
      errorSummary.value = response?.data || null
      setHits(errorSummary.value?.samples || [])
    })
    .finally(() => {
      searching.value = false
    })
}

// ── 文件范围 ──
function searchInFile(file) {
  form.value.files = normalizeSelectedFiles([file])
  searchKeyword()
}
function clearFileScope() {
  form.value.files = []
}

// ── 高亮 ──
function syncHighlightKeywords(value) {
  const keywords = normalizeHighlightKeywords(value)
  highlightKeywords.value = keywords
  highlightText.value = keywords.join('\n')
}

function updateHighlightKeywords(value) {
  // 用户输入触发：只更新高亮关键词数组，不回写 highlightText
  // 避免 normalizeHighlightKeywords 去掉尾部换行导致光标跳转，使回车换行失效
  const keywords = normalizeHighlightKeywords(value)
  const selectedKw = selectionHighlightKeyword.value
  if (selectedKw && !keywords.includes(selectedKw)) {
    keywords.push(selectedKw)
    syncHighlightKeywords(keywords)
    return
  }
  highlightKeywords.value = keywords
}

function clearHighlight() {
  highlightText.value = ''
  highlightKeywords.value = []
  selectionHighlightKeyword.value = ''
  selectionHighlightOwned.value = false
}

function removeSelectionOwnedKeyword() {
  const selectedKw = selectionHighlightKeyword.value
  if (!selectedKw || !selectionHighlightOwned.value) {
    return normalizeHighlightKeywords(highlightKeywords.value)
  }
  return normalizeHighlightKeywords(highlightKeywords.value).filter((kw) => kw !== selectedKw)
}

function captureHighlight(text) {
  const selected = normalizeSelectedText(text)
  if (!selected) return
  const keywords = removeSelectionOwnedKeyword()
  const existed = keywords.includes(selected)
  if (!existed) keywords.push(selected)
  selectionHighlightKeyword.value = selected
  selectionHighlightOwned.value = !existed
  syncHighlightKeywords(keywords)
}

function clearSelectionHighlight() {
  if (!selectionHighlightKeyword.value) return
  const keywords = removeSelectionOwnedKeyword()
  selectionHighlightKeyword.value = ''
  selectionHighlightOwned.value = false
  syncHighlightKeywords(keywords)
}

function normalizeSelectedText(text) {
  const selected = String(text || '').replace(/\r/g, '').trim()
  if (!selected || selected.includes('\n')) return ''
  return selected.length > 200 ? selected.slice(0, 200) : selected
}

// ── 原生 CSS Highlight API 高亮 ──
function clearNativeHighlights() {
  if (!nativeHighlightSupported.value) return
  highlightNativeNames.forEach((highlightName) => {
    window.CSS.highlights.delete(highlightName)
  })
}

function buildHighlightRanges(textNode, keywordEntries, rangesByKeywordIndex) {
  const text = textNode.textContent || ''
  let cursor = 0
  let hasMatch = false
  while (cursor < text.length) {
    let nextMatch = null
    keywordEntries.forEach((entry) => {
      const index = text.indexOf(entry.keyword, cursor)
      if (index < 0) return
      if (
        !nextMatch ||
        index < nextMatch.index ||
        (index === nextMatch.index && entry.keyword.length > nextMatch.keyword.length)
      ) {
        nextMatch = {
          index,
          keyword: entry.keyword,
          keywordIndex: entry.keywordIndex,
        }
      }
    })
    if (!nextMatch) break
    const range = new window.Range()
    range.setStart(textNode, nextMatch.index)
    range.setEnd(textNode, nextMatch.index + nextMatch.keyword.length)
    rangesByKeywordIndex[nextMatch.keywordIndex].push(range)
    hasMatch = true
    cursor = nextMatch.index + nextMatch.keyword.length
  }
  return hasMatch
}

function refreshNativeHighlights() {
  if (!nativeHighlightSupported.value) return
  const block = contextBlockRef.value
  const keywordEntries = getHighlightKeywordEntries()
  if (!block || !keywordEntries.length || contextViewMode.value === 'minimized') {
    clearNativeHighlights()
    return
  }
  const rangesByKeywordIndex = Array.from({ length: highlightColorCount }, () => [])
  let hasRanges = false
  block.querySelectorAll('.log-context-line-content').forEach((contentNode) => {
    const walker = document.createTreeWalker(contentNode, window.NodeFilter.SHOW_TEXT)
    let textNode = walker.nextNode()
    while (textNode) {
      if (buildHighlightRanges(textNode, keywordEntries, rangesByKeywordIndex)) {
        hasRanges = true
      }
      textNode = walker.nextNode()
    }
  })
  if (!hasRanges) {
    clearNativeHighlights()
    return
  }
  clearNativeHighlights()
  rangesByKeywordIndex.forEach((ranges, index) => {
    if (!ranges.length) return
    window.CSS.highlights.set(
      highlightNativeNames[index],
      new window.Highlight(...ranges)
    )
  })
}

// ── 回退 DOM mark 高亮 ──
function splitHighlightParts(content) {
  const text = String(content || '')
  const keywords = getHighlightKeywordEntries()
  if (!keywords.length) return [{ text, highlight: false }]
  const parts = []
  let cursor = 0
  while (cursor < text.length) {
    let nextMatch = null
    keywords.forEach((entry) => {
      const index = text.indexOf(entry.keyword, cursor)
      if (index < 0) return
      if (
        !nextMatch ||
        index < nextMatch.index ||
        (index === nextMatch.index && entry.keyword.length > nextMatch.keyword.length)
      ) {
        nextMatch = {
          index,
          keyword: entry.keyword,
          keywordIndex: entry.keywordIndex,
        }
      }
    })
    if (!nextMatch) {
      parts.push({ text: text.slice(cursor), highlight: false })
      break
    }
    if (nextMatch.index > cursor) {
      parts.push({ text: text.slice(cursor, nextMatch.index), highlight: false })
    }
    parts.push({
      text: text.slice(nextMatch.index, nextMatch.index + nextMatch.keyword.length),
      highlight: true,
      highlightClass: `log-context-highlight-${nextMatch.keywordIndex % highlightColorCount}`,
    })
    cursor = nextMatch.index + nextMatch.keyword.length
  }
  return parts.length ? parts : [{ text, highlight: false }]
}

// ── 选区高亮 ──
function getContextSelectionText() {
  const block = contextBlockRef.value
  const selection = window.getSelection?.()
  if (!block || !selection || selection.rangeCount === 0 || selection.isCollapsed) return ''
  if (!block.contains(selection.anchorNode) || !block.contains(selection.focusNode)) return ''
  return selection.toString()
}

function handleContextSelection() {
  const selectedText = getContextSelectionText()
  if (!selectedText) return
  captureHighlight(selectedText)
}

function handleDocumentSelectionChange() {
  const block = contextBlockRef.value
  const selection = window.getSelection?.()
  if (!selection || selection.rangeCount === 0 || selection.isCollapsed) {
    clearSelectionHighlight()
    return
  }
  if (block && block.contains(selection.anchorNode) && block.contains(selection.focusNode)) return
  clearSelectionHighlight()
}

// ── 面板模式切换 ──
function toggleResultMode(mode) {
  resultViewMode.value = resultViewMode.value === mode ? 'normal' : mode
}
function toggleContextMode(mode) {
  contextViewMode.value = contextViewMode.value === mode ? 'normal' : mode
}

/**
 * 优先处理日志子区域全屏状态，避免 Esc 直接关闭日志查看弹窗。
 * @param {KeyboardEvent} event 键盘事件
 */
function handleEscapeKey(event) {
  if (!visible.value || event.key !== 'Escape' || !hasFullscreenPanel.value) return
  event.preventDefault()
  event.stopImmediatePropagation()
  if (resultViewMode.value === 'fullscreen') {
    resultViewMode.value = 'normal'
    return
  }
  if (contextViewMode.value === 'fullscreen') {
    contextViewMode.value = 'normal'
    return
  }
  // 退出展开块的全屏模式
  const fullscreenKey = Object.entries(expandedModeMap.value).find(([, v]) => v === 'fullscreen')
  if (fullscreenKey) {
    expandedModeMap.value = { ...expandedModeMap.value, [fullscreenKey[0]]: 'normal' }
  }
}

// ── 高亮刷新 ──
// context 为整体替换、highlightKeywords 为整体赋值，引用级监听即可感知变化；
// 去掉 deep:true 避免点击结果行加载上下文时对整个 context 对象做深度对比
watch(
  [context, highlightKeywords, contextViewMode],
  () => {
    nextTick(() => refreshNativeHighlights())
  }
)

/**
 * 挂载内容区尺寸监听（幂等）。
 * destroy-on-close 下弹窗内容首次打开才渲染，需要在弹窗打开后再挂载监听。
 * @returns {void} 无返回值
 */
function attachContentObserver() {
  if (!viewerContentRef.value || typeof ResizeObserver === 'undefined') return
  if (contentResizeObserver) {
    contentWidth.value = viewerContentRef.value.clientWidth || 0
    contentHeight.value = viewerContentRef.value.clientHeight || 0
    return
  }
  contentResizeObserver = new ResizeObserver((entries) => {
    const entry = entries[0]
    if (entry) {
      contentWidth.value = entry.contentRect.width
      contentHeight.value = entry.contentRect.height
    }
  })
  contentResizeObserver.observe(viewerContentRef.value)
  contentWidth.value = viewerContentRef.value.clientWidth || 0
  contentHeight.value = viewerContentRef.value.clientHeight || 0
}

onMounted(() => {
  document.addEventListener('selectionchange', handleDocumentSelectionChange)
  document.addEventListener('keydown', handleEscapeKey, true)
  attachContentObserver()
})

onBeforeUnmount(() => {
  contentResizeObserver?.disconnect()
  contentResizeObserver = null
  document.removeEventListener('selectionchange', handleDocumentSelectionChange)
  document.removeEventListener('keydown', handleEscapeKey, true)
  clearNativeHighlights()
  stopResultColumnResize()
  stopPrepareProgressPolling()
})

// 供外部（如资源曲线弹窗）直接跳转到指定日志行上下文
defineExpose({
  jumpToContext(file, line) {
    const targetFile = String(file || '')
    const targetLine = Number(line) || 0
    if (!targetFile || !targetLine) return
    loadContext(targetFile, targetLine)
  },
})
</script>

<style scoped>
.panel-header {
  display: flex;
  justify-content: start;
  gap: 12px;
}

.panel-inline {
  display: flex;
  align-items: center;
  gap: 8px;
  flex-wrap: nowrap;
}

.mb16 { margin-bottom: 16px; }
.mb8 { margin-bottom: 8px; }

.log-view-controls {
  flex-wrap: wrap;
  align-items: center;
  /* 内容区滚动时工具栏吸顶，保证搜索入口始终可用 */
  position: sticky;
  top: 0;
  z-index: 10;
  padding: 4px 0;
  background: var(--el-bg-color, #ffffff);
}

/* 内容区默认（图表收起）为纵向滚动单栏 */
.log-viewer-content {
  display: flex;
  flex-direction: column;
  height: 100%;
  min-height: 0;
  overflow-y: auto;
}

/* ── 图表-日志分栏布局 ──
   左右分栏（>=1280px）：图表列占 --split-ratio，右侧为结果+日志明细；
   网格行：工具栏 / 异常摘要 / 结果（自适应）/ 明细（占满剩余） */
.log-viewer-split-h {
  display: grid;
  grid-template-columns:
    minmax(300px, calc((100% - 6px) * var(--split-ratio, 0.4)))
    6px
    minmax(0, 1fr);
  grid-template-rows: auto auto auto minmax(0, 1fr);
  grid-template-areas:
    'controls controls controls'
    'chart divider alert'
    'chart divider results'
    'chart divider context';
  overflow: hidden;
}

.log-viewer-split-h .log-view-controls { grid-area: controls; }
.log-viewer-split-h .log-memory-panel {
  grid-area: chart;
  min-height: 0;
  overflow-y: auto;
}
.log-viewer-split-h .log-split-divider { grid-area: divider; }
.log-viewer-split-h .log-split-alert { grid-area: alert; }
.log-viewer-split-h .log-results-panel { grid-area: results; }
.log-viewer-split-h .log-context-panel {
  grid-area: context;
  min-height: 0;
}

/* 上下分栏（<1280px）：图表行占 --split-ratio 高度，下方结果+明细 */
.log-viewer-split-v {
  display: grid;
  grid-template-columns: minmax(0, 1fr);
  grid-template-rows:
    auto
    minmax(160px, calc((100% - 6px) * var(--split-ratio, 0.4)))
    6px
    auto
    auto
    minmax(0, 1fr);
  grid-template-areas:
    'controls'
    'chart'
    'divider'
    'alert'
    'results'
    'context';
  overflow: hidden;
}

.log-viewer-split-v .log-view-controls { grid-area: controls; }
.log-viewer-split-v .log-memory-panel {
  grid-area: chart;
  min-height: 0;
  overflow-y: auto;
}
.log-viewer-split-v .log-split-divider { grid-area: divider; }
.log-viewer-split-v .log-split-alert { grid-area: alert; }
.log-viewer-split-v .log-results-panel { grid-area: results; }
.log-viewer-split-v .log-context-panel {
  grid-area: context;
  min-height: 0;
}

/* 拖拽分隔条：横向为竖条（列光标），纵向为横条（行光标） */
.log-split-divider {
  background: transparent;
  border-left: 1px dashed #dcdfe6;
  cursor: col-resize;
  transition: background 0.15s;
}

.log-split-divider:hover {
  background: rgb(64 158 255 / 12%);
  border-left-color: #409eff;
}

.log-split-divider-vertical {
  border-left: none;
  border-top: 1px dashed #dcdfe6;
  cursor: row-resize;
}

.log-split-divider-vertical:hover {
  background: rgb(64 158 255 / 12%);
  border-top-color: #409eff;
}

/* 分栏下明细内容块用满网格剩余高度 */
.log-viewer-split-h .log-context-panel .log-content-block,
.log-viewer-split-v .log-context-panel .log-content-block {
  max-height: none;
  height: 100%;
}

.log-keyword-input {
  width: min(460px, 100%);
}

.log-highlight-input {
  width: min(360px, 100%);
}

.log-context-lines-input {
  width: 120px;
}

.log-context-jump-input {
  width: 132px;
}

.log-file-scope-select {
  width: min(360px, 100%);
}

.log-view-panel {
  display: flex;
  flex: 0 0 auto;
  flex-direction: column;
  min-height: 0;
  /* 防御：面板内容（虚拟表格固定宽度）不得把面板撑出容器显示区域 */
  min-width: 0;
  max-width: 100%;
  overflow: hidden;
  padding: 10px;
  border: 1px solid #dcdfe6;
  border-radius: 6px;
  background: #ffffff;
}

.log-view-panel-header {
  align-items: center;
  flex-wrap: wrap;
  justify-content: space-between;
}

.log-view-panel-header > span {
  min-width: 180px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.log-view-panel-fullscreen {
  position: fixed;
  inset: 16px;
  z-index: 3000;
  display: flex;
  flex-direction: column;
  padding: 14px;
  overflow: hidden;
  box-shadow: 0 8px 24px rgb(0 0 0 / 18%);
}

.log-view-panel-fullscreen .log-content-block { flex: 1; max-height: none; }

.log-view-panel-minimized {
  flex: 0 0 auto;
  padding-bottom: 6px;
}

.log-view-panel-fill {
  flex: 1 1 auto;
  min-height: 0;
}

.log-view-panel-fill .log-content-block {
  flex: 1 1 auto;
  max-height: none;
}

.log-content-block {
  max-height: 52vh;
  padding: 12px;
  margin: 0;
  overflow: auto;
  background: #0f172a;
  color: #e2e8f0;
  border-radius: 6px;
  font-size: 12px;
  line-height: 1.55;
}

.log-content-wrap {
  /* 换行开关由子元素 .log-context-line-content 控制，见下方 */
}

.log-context-line {
  display: block;
  white-space: nowrap;
  overflow: visible;
  line-height: 1.55;
  min-height: 0;
  margin: 0;
  padding: 0;
}

.log-content-wrap .log-context-line {
  white-space: normal;
  overflow: visible;
}

.log-context-line-no {
  display: inline-block;
  user-select: none;
  color: #64748b;
  vertical-align: baseline;
  min-width: 6ch;
}

.log-context-line-content {
  display: inline;
  vertical-align: baseline;
  white-space: pre;
}

.log-content-wrap .log-context-line-content {
  white-space: pre-wrap;
  word-break: break-word;
}

.log-context-line-content-ph {
  color: #94a3b8;
  font-style: italic;
  font-size: 11px;
}

/* 超大行展开按钮：行内 sticky 固定，横向滚动长预览时按钮始终停留在可视区内，
   保证用户不需要横向滑屏也能点击展开 */
.log-line-expand-btn {
  display: inline-block;
  position: sticky;
  left: 0;
  margin-left: 6px;
  padding: 1px 8px;
  border: 1px solid #f59e0b;
  border-radius: 3px;
  background: #fef3c7;
  color: #92400e;
  font-size: 11px;
  font-family: inherit;
  cursor: pointer;
  user-select: none;
  white-space: nowrap;
  vertical-align: middle;
  line-height: 1.4;
}

.log-line-expand-btn:hover {
  background: #fde68a;
  border-color: #d97706;
}

.log-line-expanded-block {
  display: flex;
  flex-direction: column;
  gap: 10px;
  margin-left: 6ch;
  max-width: calc(100% - 6ch);
  padding: 12px 14px;
  border: 1px solid #f59e0b;
  border-radius: 8px;
  background: #1e293b;
  box-sizing: border-box;
  max-height: 58vh;
  overflow: auto;
  contain: content;
}

.log-line-expanded-block-fullwidth {
  margin-left: 0;
  max-width: 100%;
}

.log-line-expanded-block-fullscreen {
  position: fixed;
  inset: 16px;
  z-index: 3500;
  margin-left: 0;
  max-width: none;
  max-height: none;
  box-shadow: 0 8px 32px rgba(0, 0, 0, 0.35);
}

.log-line-expanded-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  flex: none;
  /* 按钮栏钉在展开块滚动容器顶部，滚动查看长内容时始终可见 */
  position: sticky;
  top: 0;
  z-index: 1;
  /* 深色实底遮住从下方滚过的内容，避免文字与按钮重叠 */
  background: #1e293b;
  /* 与展开块内边距对齐，保证 sticky 静止时内容起始位置不变 */
  margin: -12px -14px 0;
  padding: 12px 14px;
  border-bottom: 1px solid #334155;
}

.log-line-expanded-title {
  color: #fbbf24;
  font-size: 13px;
  font-weight: 600;
  line-height: 1.4;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
  flex: 1 1 auto;
  min-width: 0;
}

.log-line-expanded-actions {
  display: flex;
  align-items: center;
  gap: 6px;
  flex: none;
}

.log-line-action-btn {
  padding: 2px 10px;
  border: 1px solid #475569;
  border-radius: 4px;
  background: #334155;
  color: #cbd5e1;
  font-size: 11px;
  font-family: inherit;
  cursor: pointer;
  user-select: none;
  white-space: nowrap;
  line-height: 1.5;
  transition: background 0.15s, border-color 0.15s;
}

.log-line-action-btn:hover {
  background: #475569;
  border-color: #94a3b8;
  color: #f1f5f9;
}

.log-line-action-btn-active {
  background: #1e40af;
  border-color: #3b82f6;
  color: #bfdbfe;
}

.log-line-action-btn-active:hover {
  background: #1e3a8a;
  border-color: #60a5fa;
  color: #dbeafe;
}

.log-line-expanded-content {
  margin: 0;
  padding: 10px 12px;
  min-width: 100%;
  box-sizing: border-box;
  white-space: pre-wrap;
  word-break: break-word;
  font-size: 14px;
  line-height: 1.7;
  color: #e2e8f0;
  background: #0f172a;
  border-radius: 6px;
  font-family: inherit;
}

.log-line-collapse-btn {
  display: inline-block;
  flex: none;
  padding: 1px 8px;
  border: 1px solid #64748b;
  border-radius: 3px;
  background: #334155;
  color: #cbd5e1;
  font-size: 11px;
  font-family: inherit;
  cursor: pointer;
  user-select: none;
}

.log-line-collapse-btn:hover {
  background: #475569;
  color: #f1f5f9;
}

.log-context-highlight {
  padding: 0 1px;
  color: #111827;
  border-radius: 2px;
}

.log-context-highlight-0 { background: #fde68a; }
.log-context-highlight-1 { background: #bfdbfe; }
.log-context-highlight-2 { background: #bbf7d0; }
.log-context-highlight-3 { background: #fecaca; }
.log-context-highlight-4 { background: #ddd6fe; }
.log-context-highlight-5 { background: #fed7aa; }

.log-highlight-input :deep(.el-textarea__inner) {
  height: 32px;
  min-height: 32px !important;
  max-height: 32px;
  overflow: auto;
  resize: none;
  white-space: pre;
}

.log-viewer-overlay {
  position: absolute;
  inset: 0;
  z-index: 100;
  display: flex;
  align-items: center;
  justify-content: center;
  background: rgba(255, 255, 255, 0.85);
  backdrop-filter: blur(2px);
}

.log-viewer-overlay-content {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 16px;
  padding: 48px 64px;
  background: #ffffff;
  border-radius: 12px;
  box-shadow: 0 4px 24px rgba(0, 0, 0, 0.12);
}

.log-viewer-overlay-spinner {
  color: #409eff;
  animation: log-viewer-spin 1s linear infinite;
}

@keyframes log-viewer-spin {
  from { transform: rotate(0deg); }
  to { transform: rotate(360deg); }
}

.log-viewer-overlay-title {
  font-size: 16px;
  font-weight: 600;
  color: #303133;
}

.log-viewer-overlay-progress {
  width: 360px;
}

.log-viewer-overlay-hint {
  font-size: 13px;
  color: #909399;
}

.log-viewer-preparing {
  display: flex;
  flex-direction: column;
  align-items: center;
  gap: 12px;
  padding: 48px 0;
}

.preparing-text {
  color: #606266;
  font-size: 14px;
}
</style>

<style>
/*
 * el-table-v2 在 Element Plus 子组件内部调用 headerCellRenderer/cellRenderer。
 * 这类回调生成的 VNode 不会稳定携带本组件的 scoped 标记，拖动手柄样式若写在
 * <style scoped> 中会失效，最终表现为没有竖向分隔条、鼠标没有 col-resize 光标。
 * 因此这里使用弹窗类名作为作用域，既确保样式能命中动态单元格，也不影响其他表格。
 */
.ticket-log-viewer-dialog .log-hit-row {
  cursor: pointer;
}

.ticket-log-viewer-dialog .log-hit-cell {
  display: block;
  width: 100%;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ticket-log-viewer-dialog .log-hit-cell-line {
  text-align: center;
}

.ticket-log-viewer-dialog .log-hit-header-cell {
  position: relative;
  display: flex;
  align-items: center;
  justify-content: space-between;
  box-sizing: border-box;
  width: 100%;
  min-width: 0;
  height: 24px;
  padding-right: 10px;
  gap: 4px;
}

.ticket-log-viewer-dialog .log-hit-header-title {
  flex: 1 1 auto;
  min-width: 0;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.ticket-log-viewer-dialog .log-hit-sort-header {
  display: inline-flex;
  flex: 1 1 auto;
  align-items: center;
  gap: 4px;
  min-width: 0;
  height: 24px;
  cursor: pointer;
  user-select: none;
}

.ticket-log-viewer-dialog .log-hit-sort-header:focus-visible {
  outline: 2px solid #409eff;
  outline-offset: -2px;
}

.ticket-log-viewer-dialog .log-hit-sort-indicator {
  color: #909399;
  font-size: 11px;
}

/* 手柄脱离表头 Flex 布局，避免最小高度把虚拟表格表头撑高。 */
.ticket-log-viewer-dialog .log-hit-resize-handle {
  position: absolute;
  top: 50%;
  right: 0;
  width: 12px;
  height: 22px;
  min-height: 0;
  cursor: col-resize !important;
  touch-action: none;
  user-select: none;
  transform: translateY(-50%);
}

/* 仅保留紧凑的 1px、16px 高分隔线；12px 宽的透明区域仍可稳定拖动。 */
.ticket-log-viewer-dialog .log-hit-resize-handle::before {
  position: absolute;
  top: 3px;
  bottom: 3px;
  left: 50%;
  width: 1px;
  content: '';
  pointer-events: none;
  background: #d0d5dd;
  border-radius: 1px;
  transform: translateX(-50%);
  transition: background-color 0.16s ease, width 0.16s ease;
}

.ticket-log-viewer-dialog .log-hit-resize-handle:hover::before,
.ticket-log-viewer-dialog .log-hit-resize-handle:focus-visible::before {
  width: 2px;
  background: #409eff;
}

body.log-viewer-column-resizing,
body.log-viewer-column-resizing * {
  cursor: col-resize !important;
  user-select: none !important;
}

.ticket-log-viewer-dialog .log-hit-action-btn {
  padding: 0;
  border: 0;
  background: transparent;
  color: #409eff;
  cursor: pointer;
  font: inherit;
}

.ticket-log-viewer-dialog .log-hit-action-btn:hover {
  text-decoration: underline;
}

/* 全局样式：CSS Highlight API 伪元素 */
::highlight(ticket-log-context-highlight-0) { color: #111827; background: #fde68a; }
::highlight(ticket-log-context-highlight-1) { color: #111827; background: #bfdbfe; }
::highlight(ticket-log-context-highlight-2) { color: #111827; background: #bbf7d0; }
::highlight(ticket-log-context-highlight-3) { color: #111827; background: #fecaca; }
::highlight(ticket-log-context-highlight-4) { color: #111827; background: #ddd6fe; }
::highlight(ticket-log-context-highlight-5) { color: #111827; background: #fed7aa; }
::highlight(ticket-log-context-highlight-6) { color: #111827; background: #a7f3d0; }
::highlight(ticket-log-context-highlight-7) { color: #111827; background: #bae6fd; }
::highlight(ticket-log-context-highlight-8) { color: #111827; background: #fbcfe8; }
::highlight(ticket-log-context-highlight-9) { color: #111827; background: #c7d2fe; }
::highlight(ticket-log-context-highlight-10) { color: #111827; background: #fcd34d; }
::highlight(ticket-log-context-highlight-11) { color: #111827; background: #93c5fd; }
::highlight(ticket-log-context-highlight-12) { color: #111827; background: #86efac; }
::highlight(ticket-log-context-highlight-13) { color: #111827; background: #fda4af; }
::highlight(ticket-log-context-highlight-14) { color: #111827; background: #d8b4fe; }
::highlight(ticket-log-context-highlight-15) { color: #111827; background: #fdba74; }
::highlight(ticket-log-context-highlight-16) { color: #111827; background: #6ee7b7; }
::highlight(ticket-log-context-highlight-17) { color: #111827; background: #7dd3fc; }
::highlight(ticket-log-context-highlight-18) { color: #111827; background: #f9a8d4; }
::highlight(ticket-log-context-highlight-19) { color: #111827; background: #ecfccb; }
/*
 * LogViewerDialog 弹窗全屏高度适配：头部固定 + body 由 flex 撑满剩余高度。
 * 原先写 height: calc(100vh - 56px) 比真实可用高度多约 16px（.el-dialog 上下内边距 + 头部），
 * 会让全屏弹窗右侧多出一条只能滚十几像素的整列滚动条；改由 flex 分配后不再需要估算。
 */
.el-dialog.is-fullscreen.ticket-log-viewer-dialog {
  display: flex;
  flex-direction: column;
  overflow: hidden;
}
.el-dialog.is-fullscreen.ticket-log-viewer-dialog .el-dialog__header {
  flex: none;
}
.el-dialog.is-fullscreen.ticket-log-viewer-dialog .el-dialog__body {
  position: relative;
  flex: 1 1 auto;
  min-height: 0;
  overflow: hidden;
}

/* 内存分析面板：实时进度区 */
.ticket-log-viewer-dialog .log-memory-progress {
  display: flex;
  flex-direction: column;
  gap: 8px;
  padding: 8px 0;
}

.ticket-log-viewer-dialog .log-memory-progress-text {
  display: flex;
  align-items: center;
  gap: 16px;
  flex-wrap: wrap;
  color: #606266;
  font-size: 13px;
}

.ticket-log-viewer-dialog .log-memory-eta {
  color: #409eff;
}
</style>
