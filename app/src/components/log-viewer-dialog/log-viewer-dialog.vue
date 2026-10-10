<template>
  <!-- 全屏遮罩弹层：点击遮罩关闭，内容区点击阻止冒泡 -->
  <view class="lvd-mask" @click="emitClose">
    <view class="lvd-body" @click.stop>
      <view class="lvd-head">
        <text class="lvd-title">查看日志</text>
        <text class="lvd-close" @click="emitClose">关闭</text>
      </view>
      <text v-if="recordMetaText" class="lvd-record-meta" selectable>{{ recordMetaText }}</text>

      <!-- 准备阶段：解压/远程下载中，展示后端进度 -->
      <view v-if="preparing" class="lvd-preparing">
        <text class="lvd-preparing-text">{{ progressText }}</text>
        <text class="lvd-preparing-sub">首次查看需要下载并解压日志压缩包，可能耗时较长</text>
      </view>

      <template v-else>
        <!-- 准备失败：给出原因与重试入口 -->
        <view v-if="prepareError" class="lvd-notice lvd-notice-error">
          <text>{{ prepareError }}</text>
          <text class="lvd-link" @click="startPrepare">重试</text>
        </view>

        <template v-if="!prepareError">
          <!-- 搜索表单：关键字 + 文件范围 -->
          <view class="lvd-search-row">
            <input
              v-model="keyword"
              class="lvd-search-input"
              placeholder="输入关键字搜索，空格分隔多个"
              placeholder-class="lvd-input-placeholder"
              confirm-type="search"
              @confirm="doSearch"
            />
            <button class="lvd-search-btn" :disabled="searching" @click="doSearch">搜索</button>
          </view>
          <view class="lvd-file-row">
            <searchable-select
              v-model="selectedFile"
              :options="fileOptions"
              placeholder="全部文件"
              panel-title="选择搜索文件范围"
              search-placeholder="搜索文件名"
              :allow-create="false"
              :max-count="300"
              empty-text="暂无可搜索文件"
            />
          </view>
          <view class="lvd-quick-row">
            <text class="lvd-link" :class="{ loading: errorsLoading }" @click="loadErrorSummary">
              {{ errorsLoading ? '提取中…' : '异常摘要' }}
            </text>
            <text v-if="hits.length" class="lvd-link" @click="copyAllHits">复制结果</text>
            <text v-if="hitsTruncated" class="lvd-tip">已达最大返回 {{ hitLimit }} 条，请细化关键字</text>
          </view>

          <!-- 异常摘要面板：异常计数 + 样例（点击样例展开上下文） -->
          <view v-if="errorSummary" class="lvd-error-panel">
            <view class="lvd-error-head">
              <text class="lvd-error-title">异常摘要（共 {{ errorSummary.total || 0 }} 条）</text>
              <text class="lvd-link" @click="errorSummary = null">收起</text>
            </view>
            <view v-if="errorItems.length">
              <view v-for="(item, index) in errorItems" :key="`err-${index}`" class="lvd-error-item">
                <text class="lvd-error-name" selectable>{{ item.name }}</text>
                <text class="lvd-error-count">×{{ item.count }}</text>
              </view>
            </view>
            <view v-else class="lvd-empty-line">
              <text>未扫描到常见异常关键字</text>
            </view>
            <view v-if="errorSamples.length" class="lvd-error-samples">
              <text class="lvd-error-samples-title">异常样例（点击查看上下文）</text>
              <view
                v-for="(sample, index) in errorSamples"
                :key="`sample-${index}`"
                class="lvd-hit"
              >
                <text class="lvd-hit-file" selectable>{{ shortFile(sample.file) }}:{{ sample.line }}</text>
                <text class="lvd-hit-content" selectable>{{ sample.content }}</text>
                <view v-if="expandedKeys[contextKey(sample)]" class="lvd-context">
                  <text
                    v-for="line in (sample.context && sample.context.lines) || []"
                    :key="line.line"
                    class="lvd-context-line"
                    :class="{ 'lvd-context-line-hit': line.line === sample.line }"
                    selectable
                  >{{ line.line }}: {{ line.content }}</text>
                </view>
                <view class="lvd-hit-actions">
                  <text class="lvd-link" @click="toggleContext(sample)">{{ expandedKeys[contextKey(sample)] ? '收起上下文' : '上下文' }}</text>
                </view>
              </view>
            </view>
          </view>

          <!-- 搜索命中列表 -->
          <view v-if="searching" class="lvd-empty-line">
            <text>搜索中…</text>
          </view>
          <template v-else>
            <view v-if="searched && !hits.length" class="lvd-empty-line">
              <text>未搜索到命中内容</text>
            </view>
            <view v-for="hit in hits" :key="contextKey(hit)" class="lvd-hit">
              <text class="lvd-hit-file" selectable>{{ shortFile(hit.file) }}:{{ hit.line }}</text>
              <text class="lvd-hit-content" selectable>{{ hit.content }}</text>
              <view v-if="hit.matchedKeywords && hit.matchedKeywords.length" class="lvd-keywords">
                <text v-for="kw in hit.matchedKeywords" :key="kw" class="lvd-keyword">{{ kw }}</text>
              </view>
              <!-- 上下文行：搜索时已带出（withContext），展开即显示 -->
              <view v-if="expandedKeys[contextKey(hit)]" class="lvd-context">
                <text
                  v-for="line in (hit.context && hit.context.lines) || []"
                  :key="line.line"
                  class="lvd-context-line"
                  :class="{ 'lvd-context-line-hit': line.line === hit.line }"
                  selectable
                >{{ line.line }}: {{ line.content }}</text>
              </view>
              <view class="lvd-hit-actions">
                <text class="lvd-link" @click="toggleContext(hit)">{{ expandedKeys[contextKey(hit)] ? '收起上下文' : '上下文' }}</text>
                <text class="lvd-link" @click="copyText(hit.content)">复制</text>
              </view>
            </view>
            <view v-if="!searched" class="lvd-empty-line">
              <text>输入关键字后点击「搜索」查看日志内容</text>
            </view>
          </template>
        </template>
      </template>
    </view>
  </view>
</template>

<script setup>
/**
 * 工单日志查看弹窗（App 端，对齐 web 端 LogViewerDialog 的核心链路）。
 * 打开后自动执行：准备（POST /ticket/logs/prepare，期间轮询 prepare-progress 展示
 * 远程下载进度，若后端已有准备任务在执行则直接等待其完成）→ 文件列表 → 用户输入关键字搜索
 * （POST /ticket/logs/search，withContext 直接带出上下文，点击命中展开上下文行）。
 * 另提供「异常摘要」（POST /ticket/logs/errors）一键提取常见异常计数与样例。
 * 与 web 端差异：移动端不提供内存曲线/高亮/列宽等重交互，上下文行数固定 5/5、命中上限 200。
 * Props:
 * - ticketId {string} 工单ID（BIGINT 字符串）
 * - record {object} 日志拉取记录行（至少含 id，用于定位该条拉取的日志）
 * Events:
 * - close 关闭弹窗
 */
import { ref, computed, onMounted, onBeforeUnmount } from 'vue'
import {
  prepareTicketLogs,
  getTicketLogPrepareProgress,
  listTicketLogFiles,
  searchTicketLogs,
  getTicketLogContext,
  getTicketLogErrors
} from '../../api/ticket'
// 显式导入可搜索下拉组件（不依赖 easycom 在非页面文件中的解析，保证各端构建一致）
import SearchableSelect from '../searchable-select/searchable-select.vue'

const props = defineProps({
  ticketId: { type: String, default: '' },
  record: { type: Object, default: null }
})
const emit = defineEmits(['close'])

/** 记录ID：BIGINT，字符串使用，不做 Number 转换 */
const recordId = computed(() => String((props.record && props.record.id) || '').trim())

/** 记录摘要文案：#ID · 商家/门店/POS */
const recordMetaText = computed(() => {
  const record = props.record || {}
  if (!record.id) return ''
  const location = [record.vendorId, record.storeId, record.posNo ? `POS${record.posNo}` : '']
    .filter(Boolean)
    .join(' / ')
  return location ? `#${record.id} · ${location}` : `#${record.id}`
})

// 准备阶段状态
const preparing = ref(false)
const prepareError = ref('')
const progressInfo = ref(null)
let progressTimer = null

// 文件列表与搜索表单
const fileOptions = ref([])
const selectedFile = ref('')
const keyword = ref('')

// 搜索结果状态
const searching = ref(false)
const searched = ref(false)
const hits = ref([])
const expandedKeys = ref({})
/** 命中上限（与请求 limit 一致，达到时提示细化关键字） */
const hitLimit = 200

// 异常摘要状态
const errorsLoading = ref(false)
const errorSummary = ref(null)

/** 异常计数条目（对象转数组，按次数倒序，最多展示 20 条） */
const errorItems = computed(() => {
  const items = (errorSummary.value && errorSummary.value.items) || {}
  return Object.keys(items)
    .map((name) => ({ name, count: Number(items[name]) || 0 }))
    .sort((a, b) => b.count - a.count)
    .slice(0, 20)
})

/** 异常样例（最多 3 条，展示内容并支持展开上下文） */
const errorSamples = computed(() => ((errorSummary.value && errorSummary.value.samples) || []).slice(0, 3))

/** 是否已达命中上限 */
const hitsTruncated = computed(() => hits.value.length >= hitLimit)

/** 准备阶段进度文案（后端 message 优先，其次拼接百分比） */
const progressText = computed(() => {
  const progress = progressInfo.value
  if (!progress) return '正在准备日志…'
  if (progress.message) {
    return progress.downloading ? `${progress.message} ${progress.percentage}%` : progress.message
  }
  return progress.downloading ? `正在下载日志 ${progress.percentage}%` : '正在准备日志…'
})

/** 挂载即开始准备（弹窗以 v-if 挂载，每次打开自动重置流程） */
onMounted(() => {
  startPrepare()
})

onBeforeUnmount(() => {
  stopPolling()
})

/** 关闭弹窗 */
function emitClose() {
  emit('close')
}

/** 文件名缩短展示：保留最后两级路径，避免长路径挤爆移动端行宽 */
function shortFile(file) {
  const text = String(file || '')
  const parts = text.split('/').filter(Boolean)
  return parts.length > 2 ? parts.slice(-2).join('/') : text || '-'
}

/** 命中项唯一键（同文件同行只可能有一条命中） */
function contextKey(hit) {
  return `${hit.file}:${hit.line}`
}

/**
 * 判断进度快照是否仍在准备/下载中（与 web 端 isPreparing 口径一致）。
 * @param {object} progress 进度快照
 * @returns {boolean} 是否仍在准备
 */
function isPreparing(progress) {
  return Boolean(progress && (progress.downloading || progress.stage === 'preparing'))
}

/** 启动进度轮询（1 秒一次，仅更新展示，不决定准备成败） */
function startPolling() {
  stopPolling()
  const poll = async () => {
    try {
      const result = await getTicketLogPrepareProgress(props.ticketId, recordId.value)
      progressInfo.value = result.data || null
    } catch (e) {
      // 进度查询失败不打断准备流程，下一轮重试
      console.warn('[log-viewer] 进度查询失败', e)
    }
    progressTimer = setTimeout(poll, 1000)
  }
  poll()
}

/** 停止进度轮询 */
function stopPolling() {
  if (progressTimer) {
    clearTimeout(progressTimer)
    progressTimer = null
  }
}

/**
 * 等待后端已在执行的准备任务完成（其他端已发起 prepare 的场景）。
 * 每 1 秒查询一次进度，直到不在准备态；stage=failed 视为失败。
 * @returns {Promise<void>}
 */
function waitBackendPrepare() {
  return new Promise((resolve, reject) => {
    const poll = async () => {
      try {
        const result = await getTicketLogPrepareProgress(props.ticketId, recordId.value)
        const progress = result.data || {}
        progressInfo.value = progress
        if (isPreparing(progress)) {
          setTimeout(poll, 1000)
          return
        }
        if (progress.stage === 'failed') {
          reject(new Error(progress.message || '日志准备失败'))
          return
        }
        resolve()
      } catch (e) {
        reject(e)
      }
    }
    poll()
  })
}

/**
 * 日志准备主流程：
 * 1. 先查进度快照，后端已有准备任务在执行则等待其完成（避免并发重复解压）；
 * 2. 否则本地启动进度轮询后发起 prepare（期间展示远程下载/解压进度）；
 * 3. 准备成功后加载文件列表。
 */
async function startPrepare() {
  if (preparing.value || !recordId.value) return
  preparing.value = true
  prepareError.value = ''
  progressInfo.value = null
  try {
    const snapshot = await getTicketLogPrepareProgress(props.ticketId, recordId.value)
      .then((result) => result.data || {})
      .catch(() => null)
    if (isPreparing(snapshot)) {
      progressInfo.value = snapshot
      await waitBackendPrepare()
    } else {
      startPolling()
      await prepareTicketLogs(props.ticketId, recordId.value)
    }
    await loadFiles()
  } catch (e) {
    console.warn('[log-viewer] 日志准备失败', e)
    prepareError.value = e.message || '日志准备失败'
  } finally {
    stopPolling()
    preparing.value = false
    progressInfo.value = null
  }
}

/** 加载可搜索文件列表（准备完成后调用），失败静默保留全局搜索能力 */
async function loadFiles() {
  try {
    const result = await listTicketLogFiles(props.ticketId, recordId.value)
    const files = Array.isArray(result.data) ? result.data : []
    fileOptions.value = files.map((item) => ({
      value: String(item.file || ''),
      label: String(item.file || '')
    }))
  } catch (e) {
    console.warn('[log-viewer] 文件列表加载失败', e)
    fileOptions.value = []
  }
}

/** 执行关键字搜索（任一命中模式，固定带出 5/5 上下文，最多 200 条） */
async function doSearch() {
  const keywords = String(keyword.value || '')
    .split(/\s+/)
    .map((item) => item.trim())
    .filter(Boolean)
  if (!keywords.length) {
    uni.showToast({ title: '请输入搜索关键字', icon: 'none' })
    return
  }
  searching.value = true
  try {
    const payload = {
      ticketId: String(props.ticketId || ''),
      recordId: recordId.value,
      keywords,
      keyword: keywords[0],
      searchMode: 'any',
      contextBefore: 5,
      contextAfter: 5,
      limit: hitLimit,
      withContext: true
    }
    if (String(selectedFile.value || '').trim()) payload.file = String(selectedFile.value).trim()
    const result = await searchTicketLogs(payload)
    hits.value = Array.isArray(result.data) ? result.data : []
    searched.value = true
    expandedKeys.value = {}
  } catch (e) {
    console.warn('[log-viewer] 日志搜索失败', e)
  } finally {
    searching.value = false
  }
}

/**
 * 展开/收起命中项上下文。
 * 搜索时已带出上下文（withContext=true）直接展示；无上下文（异常样例等）时
 * 调 context 接口按 10/10 行补拉。
 * @param {object} hit 命中项
 */
async function toggleContext(hit) {
  const key = contextKey(hit)
  if (expandedKeys.value[key]) {
    expandedKeys.value = { ...expandedKeys.value, [key]: false }
    return
  }
  if (!hit.context && hit.file && hit.line) {
    try {
      const result = await getTicketLogContext({
        ticket_id: props.ticketId,
        record_id: recordId.value,
        file: hit.file,
        line: hit.line,
        before: 10,
        after: 10
      })
      hit.context = result.data || null
    } catch (e) {
      console.warn('[log-viewer] 上下文加载失败', e)
    }
  }
  expandedKeys.value = { ...expandedKeys.value, [key]: true }
}

/** 提取异常摘要（常见异常关键字计数 + 样例），已提取过时再次点击刷新 */
async function loadErrorSummary() {
  if (errorsLoading.value) return
  errorsLoading.value = true
  try {
    const result = await getTicketLogErrors({
      ticketId: String(props.ticketId || ''),
      recordId: recordId.value,
      limit: 500
    })
    errorSummary.value = result.data || null
  } catch (e) {
    console.warn('[log-viewer] 异常摘要提取失败', e)
  } finally {
    errorsLoading.value = false
  }
}

/**
 * 复制文本到剪贴板（uni.setClipboardData 成功后框架默认自动弹「内容已复制」提示，
 * 不叠加自定义 toast 避免双重提示；仅失败时反馈）。
 * @param {string} value 待复制文本
 */
function copyText(value) {
  const text = String(value ?? '').trim()
  if (!text) {
    uni.showToast({ title: '暂无内容可复制', icon: 'none' })
    return
  }
  uni.setClipboardData({
    data: text,
    fail: (e) => {
      console.warn('[log-viewer] 复制到剪贴板失败', e)
      uni.showToast({ title: '复制失败，请重试', icon: 'none' })
    }
  })
}

/** 复制全部命中结果（文件:行号 + 内容，逐行拼接） */
function copyAllHits() {
  const text = hits.value
    .map((hit) => `${hit.file}:${hit.line} ${hit.content}`)
    .join('\n')
  copyText(text)
}
</script>

<style scoped>
.lvd-mask {
  position: fixed;
  inset: 0;
  background-color: rgba(0, 0, 0, 0.5);
  display: flex;
  align-items: flex-end;
  z-index: 999;
}
.lvd-body {
  width: 100%;
  max-height: 90vh;
  overflow-y: auto;
  background-color: #ffffff;
  border-radius: 24rpx 24rpx 0 0;
  padding: 32rpx 32rpx calc(32rpx + env(safe-area-inset-bottom));
  box-sizing: border-box;
}
.lvd-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 16rpx;
}
.lvd-title {
  font-size: 32rpx;
  font-weight: 600;
  color: #303133;
}
.lvd-close {
  font-size: 26rpx;
  color: #909399;
  padding: 8rpx 0 8rpx 24rpx;
}
.lvd-record-meta {
  display: block;
  font-size: 22rpx;
  color: #909399;
  margin-bottom: 20rpx;
  word-break: break-all;
}
.lvd-preparing {
  padding: 60rpx 0;
  display: flex;
  flex-direction: column;
  align-items: center;
}
.lvd-preparing-text {
  font-size: 28rpx;
  color: #409eff;
}
.lvd-preparing-sub {
  margin-top: 12rpx;
  font-size: 22rpx;
  color: #c0c4cc;
  text-align: center;
}
.lvd-notice {
  padding: 16rpx;
  border-radius: 8rpx;
  font-size: 24rpx;
  margin-bottom: 20rpx;
  word-break: break-all;
}
.lvd-notice-error {
  background-color: #fef0f0;
  color: #f56c6c;
}
.lvd-search-row {
  display: flex;
  align-items: center;
  margin-bottom: 16rpx;
}
.lvd-search-input {
  flex: 1;
  height: 72rpx;
  padding: 0 20rpx;
  background-color: #f5f6fa;
  border-radius: 12rpx;
  font-size: 26rpx;
}
.lvd-input-placeholder {
  color: #c0c4cc;
}
.lvd-search-btn {
  margin-left: 16rpx;
  height: 72rpx;
  line-height: 72rpx;
  padding: 0 32rpx;
  border-radius: 12rpx;
  background-color: #409eff;
  color: #ffffff;
  font-size: 26rpx;
}
.lvd-search-btn[disabled] {
  opacity: 0.5;
}
.lvd-file-row {
  margin-bottom: 12rpx;
}
.lvd-quick-row {
  display: flex;
  align-items: center;
  flex-wrap: wrap;
  margin-bottom: 20rpx;
}
.lvd-link {
  font-size: 24rpx;
  color: #409eff;
  padding: 8rpx 20rpx 8rpx 0;
}
.lvd-link.loading {
  color: #909399;
}
.lvd-tip {
  font-size: 22rpx;
  color: #e6a23c;
}
.lvd-error-panel {
  border: 1rpx solid #fde2e2;
  background-color: #fefaf9;
  border-radius: 12rpx;
  padding: 20rpx;
  margin-bottom: 20rpx;
}
.lvd-error-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  margin-bottom: 12rpx;
}
.lvd-error-title {
  font-size: 26rpx;
  font-weight: 600;
  color: #303133;
}
.lvd-error-item {
  display: flex;
  justify-content: space-between;
  padding: 8rpx 0;
  border-bottom: 1rpx solid #f5f5f5;
}
.lvd-error-name {
  flex: 1;
  font-size: 22rpx;
  color: #606266;
  word-break: break-all;
  margin-right: 16rpx;
}
.lvd-error-count {
  font-size: 22rpx;
  color: #f56c6c;
  flex-shrink: 0;
}
.lvd-error-samples {
  margin-top: 16rpx;
}
.lvd-error-samples-title {
  display: block;
  font-size: 24rpx;
  color: #909399;
  margin-bottom: 8rpx;
}
.lvd-hit {
  padding: 16rpx 0;
  border-bottom: 1rpx solid #f0f2f5;
}
.lvd-hit:last-child {
  border-bottom: none;
}
.lvd-hit-file {
  display: block;
  font-size: 22rpx;
  color: #409eff;
  word-break: break-all;
}
.lvd-hit-content {
  display: block;
  margin-top: 8rpx;
  font-size: 24rpx;
  color: #303133;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-all;
}
.lvd-keywords {
  display: flex;
  flex-wrap: wrap;
  margin-top: 8rpx;
}
.lvd-keyword {
  font-size: 20rpx;
  color: #e6a23c;
  background-color: #fdf6ec;
  border-radius: 6rpx;
  padding: 2rpx 12rpx;
  margin: 0 8rpx 8rpx 0;
}
.lvd-context {
  margin-top: 8rpx;
  padding: 12rpx 16rpx;
  background-color: #fafafa;
  border: 1rpx solid #ebeef5;
  border-radius: 8rpx;
}
.lvd-context-line {
  display: block;
  font-size: 22rpx;
  color: #606266;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-all;
}
.lvd-context-line-hit {
  color: #409eff;
  font-weight: 600;
}
.lvd-hit-actions {
  display: flex;
  margin-top: 8rpx;
}
.lvd-empty-line {
  padding: 40rpx 0;
  display: flex;
  justify-content: center;
  font-size: 26rpx;
  color: #909399;
}
</style>
