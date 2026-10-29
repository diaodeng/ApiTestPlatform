<template>
  <div class="query-result" :class="{ 'is-fullscreen': isFullscreen }">
    <div class="result-meta">
      <el-tag v-if="result.sqlType" size="small">{{ result.sqlType }}</el-tag>
      <span class="meta-item">行数：{{ result.rowCount }}</span>
      <span class="meta-item">耗时：{{ result.elapsedMs }} ms</span>
      <el-tag v-if="result.truncated" type="warning" size="small">结果已截断（达到 maxRows 上限）</el-tag>
      <span v-if="!result.columns.length" class="meta-item">无返回列</span>
      <!-- 宽表默认只展开前若干列，这里显式提示被折叠的列数，避免误以为字段缺失 -->
      <el-tag v-if="hiddenColumnCount > 0" size="small" type="info" class="col-folded-tag">已折叠 {{ hiddenColumnCount }} 列</el-tag>
      <!-- 结果区操作：复制/导出/全屏，与查询编辑类操作分离 -->
      <div v-if="result.columns.length" class="result-actions">
        <!-- 列设置：宽表只展示关心的列，减少横向滚动距离 -->
        <el-popover trigger="click" placement="bottom-end" :width="280" popper-class="col-setting-popper">
          <template #reference>
            <el-button link size="small" icon="SetUp">列设置</el-button>
          </template>
          <div class="col-setting">
            <div class="col-setting-head">
              <span class="col-setting-title">显示列 {{ displayColumns.length }}/{{ result.columns.length }}</span>
              <span class="col-setting-ops">
                <el-button link size="small" type="primary" @click="showAllColumns">全部</el-button>
                <el-button link size="small" type="primary" @click="showKeyColumns">前 {{ KEY_COLUMN_LIMIT }} 列</el-button>
              </span>
            </div>
            <el-scrollbar max-height="240px">
              <el-checkbox-group v-model="visibleNames" class="col-setting-list">
                <el-checkbox v-for="column in result.columns" :key="column.name" :value="column.name" class="col-setting-item">
                  {{ column.name }}
                </el-checkbox>
              </el-checkbox-group>
            </el-scrollbar>
            <div class="col-setting-tip">隐藏列只影响展示，复制与导出仍使用完整列。</div>
          </div>
        </el-popover>
        <el-tooltip content="复制全部行（TSV 格式，可直接粘贴到 Excel）" placement="top">
          <el-button link size="small" icon="CopyDocument" @click="copyAll">复制</el-button>
        </el-tooltip>
        <el-dropdown trigger="click" @command="command => emit('export', command)">
          <el-button link size="small" icon="Download" :disabled="!canExport">导出</el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="xlsx">Excel（已加载结果）</el-dropdown-item>
              <el-dropdown-item command="csv">CSV（已加载结果）</el-dropdown-item>
              <el-dropdown-item divided command="batch">大批量导出（>1 万行）…</el-dropdown-item>
              <el-dropdown-item command="tasks">导出任务…</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
        <el-tooltip :content="isFullscreen ? '退出全屏' : '结果区全屏'" placement="top">
          <el-button link size="small" :icon="isFullscreen ? 'Close' : 'FullScreen'" @click="toggleFullscreen" />
        </el-tooltip>
      </div>
    </div>
    <!-- 表格容器：flex 剩余高度 + 顶部镜像滚动条，表格高度由脚本按容器实测像素下发，避免 height:100% 与 flex:1 相互打架 -->
    <div v-if="result.columns.length" ref="tableWrapRef" class="result-table-wrap">
      <div v-show="showTopScrollbar" ref="topScrollRef" class="table-top-scrollbar" @scroll.passive="onTopScroll">
        <div class="table-top-scrollbar-inner" :style="{ width: `${scrollContentWidth}px` }" />
      </div>
      <el-table
        ref="tableRef"
        :data="tableRows"
        border
        :height="tableHeight"
        size="small"
        class="result-table"
        :tooltip-options="CELL_TOOLTIP_OPTIONS"
        @cell-dblclick="onCellDblClick"
        @header-dragend="onHeaderDragend"
      >
        <el-table-column type="index" label="#" width="56" fixed="left" />
        <el-table-column
          v-for="column in displayColumns"
          :key="column.name"
          :prop="column.name"
          :width="savedWidths[column.name]"
          :min-width="columnWidth(column)"
          sortable
          show-overflow-tooltip
        >
          <template #header>
            <div class="col-header">
              <span class="col-name" :title="column.name">{{ column.name }}</span>
              <span class="col-type">{{ column.type }}</span>
            </div>
          </template>
          <template #default="{ row }">{{ formatCell(row[column.name]) }}</template>
        </el-table-column>
      </el-table>
    </div>
  </div>
</template>

<script setup name="QueryResultTable">
import { ElMessage } from 'element-plus'

const props = defineProps({
  result: { type: Object, default: () => ({ columns: [], rows: [], rowCount: 0, truncated: false, elapsedMs: 0, sqlType: '' }) },
  canExport: { type: Boolean, default: false },
})
const emit = defineEmits(['export'])

const tableRows = computed(() => props.result?.rows || [])

/* 结果区全屏：fixed 覆盖视口（折叠编辑器/结果区分隔不受影响，Esc 或点关闭退出）。 */
const isFullscreen = ref(false)

function toggleFullscreen() {
  isFullscreen.value = !isFullscreen.value
}

/* 列宽拖动持久化：el-table 表头边框可拖拽调宽，header-dragend 记录宽度，按列名记忆在本地。 */
const WIDTHS_KEY = 'unidata.resultColWidths'
const savedWidths = ref(loadLocalWidths())

function loadLocalWidths() {
  try {
    return JSON.parse(localStorage.getItem(WIDTHS_KEY)) || {}
  } catch (error) {
    return {}
  }
}

function onHeaderDragend(newWidth, oldWidth, column) {
  if (!column?.property) return
  savedWidths.value = { ...savedWidths.value, [column.property]: Math.round(newWidth) }
  localStorage.setItem(WIDTHS_KEY, JSON.stringify(savedWidths.value))
  // 拖宽会改变内容总宽，重新量一次滚动条与表格高度
  nextTick(() => measure())
}

/* 长文本列：这些字段最容易把表格撑到两三千像素，给固定中等宽度，全文靠浮层查看 */
const LONG_TEXT_COLUMN = /(^|_)(description|desc|title|content|message|msg|remark|comment|reason|detail|address|url|path|sql|payload|result|response)(_|$)/i
/* 短列：id/状态/类型/编码/时间等，最窄宽度即可，避免宽表被无意义列吃掉空间 */
const SHORT_COLUMN = /(^|_)(id|no|code|status|state|type|level|flag|count|qty|num|amount|price|rate|time|date)(_|$)/i

function columnWidth(column) {
  const name = column.name || ''
  if (LONG_TEXT_COLUMN.test(name)) return 220
  if (SHORT_COLUMN.test(name)) return 120
  return Math.max(130, Math.min(180, name.length * 10 + 60))
}

/* 单元格超长内容的浮层：限制最大宽度并允许换行，避免长文本横穿整屏盖住结果行 */
const CELL_TOOLTIP_OPTIONS = { popperClass: 'unidata-cell-tooltip', showAfter: 200, offset: 6 }

/* 单元格格式化：null 显示占位符，对象/数组序列化，避免表格渲染空白或 [object Object]。 */
function formatCell(value) {
  if (value === null || value === undefined) return '-'
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

/* 双击单元格复制原始文本（与展示格式一致），失败时提示。 */
function onCellDblClick(row, column) {
  const text = formatCell(row[column.property])
  navigator.clipboard
    .writeText(text)
    .then(() => { ElMessage.success('已复制单元格内容') })
    .catch(() => { ElMessage.error('复制失败，请手动选择复制') })
}

/* 复制全部行：TSV 格式（首行列名），可直接粘贴到 Excel。始终复制完整列，不受列设置影响。 */
function copyAll() {
  const lines = [props.result.columns.map(column => column.name).join('\t')]
  tableRows.value.forEach(row => {
    lines.push(props.result.columns.map(column => formatCell(row[column.name])).join('\t'))
  })
  navigator.clipboard
    .writeText(lines.join('\n'))
    .then(() => { ElMessage.success(`已复制 ${tableRows.value.length} 行（TSV，可粘贴到 Excel）`) })
    .catch(() => { ElMessage.error('复制失败，请手动选择复制') })
}

/* ---------------- 列设置（宽表折叠） ---------------- */

/* 列数超过该阈值时默认只展开前 N 列，其余进「列设置」，先给一眼看得完的信息 */
const KEY_COLUMN_LIMIT = 12
const visibleNames = ref([])

const displayColumns = computed(() => {
  const names = new Set(visibleNames.value)
  return (props.result?.columns || []).filter(column => names.has(column.name))
})
const hiddenColumnCount = computed(() => (props.result?.columns?.length || 0) - displayColumns.value.length)

/* 默认可见列：列数不多则全展开，宽表只展开前 KEY_COLUMN_LIMIT 列 */
function resetVisibleColumns() {
  const columns = props.result?.columns || []
  const names = columns.length > KEY_COLUMN_LIMIT
    ? columns.slice(0, KEY_COLUMN_LIMIT).map(column => column.name)
    : columns.map(column => column.name)
  visibleNames.value = names
}
function showAllColumns() {
  visibleNames.value = (props.result?.columns || []).map(column => column.name)
}
function showKeyColumns() {
  visibleNames.value = (props.result?.columns || []).slice(0, KEY_COLUMN_LIMIT).map(column => column.name)
}

/* ---------------- 顶部镜像横向滚动条 + 表格高度实测 ---------------- */

/* 顶部滚动条高度（与全局 ::-webkit-scrollbar 高度对齐） */
const TOP_SCROLLBAR_HEIGHT = 12

const tableRef = ref(null)
const tableWrapRef = ref(null)
const topScrollRef = ref(null)
const tableHeight = ref(240)
const scrollContentWidth = ref(0)
const showTopScrollbar = ref(false)

let scrollWrap = null
let resizeObserver = null
let observedEl = null
let syncing = false

/* 找到 el-table 内部真正承载横向滚动的容器（固定表头时由 el-scrollbar 承载） */
function resolveScrollWrap() {
  const root = tableRef.value?.$el
  if (!root?.querySelector) return null
  return root.querySelector('.el-scrollbar__wrap') || root.querySelector('.el-table__body-wrapper')
}

/* 绑定内部滚动容器的 scroll 事件，用于和顶部滚动条双向同步 */
function bindScrollWrap() {
  const wrap = resolveScrollWrap()
  if (wrap === scrollWrap) return scrollWrap
  if (scrollWrap) {
    scrollWrap.removeEventListener('scroll', onBodyScroll)
    // 解绑上一次容器时重置标记，避免旧容器残留 scrollLeft 同步
    syncing = false
  }
  scrollWrap = wrap
  if (scrollWrap) scrollWrap.addEventListener('scroll', onBodyScroll, { passive: true })
  return scrollWrap
}

/* 实测容器尺寸：算出表格可用高度 + 是否需要顶部滚动条 + 内容总宽 */
function measure(retry = true) {
  const wrapEl = tableWrapRef.value
  if (!wrapEl) return
  // 高度为 0 说明还在过渡动画/隐藏态，此时不量，等 ResizeObserver 再次触发
  if (wrapEl.clientHeight <= 0) return
  const wrap = bindScrollWrap()
  if (!wrap) return
  const needBar = wrap.scrollWidth - wrap.clientWidth > 4
  const barToggled = showTopScrollbar.value !== needBar
  showTopScrollbar.value = needBar
  scrollContentWidth.value = wrap.scrollWidth
  // 表格高度按容器实测像素下发，顶部滚动条占位要扣掉，避免表格底部被裁
  tableHeight.value = Math.max(0, wrapEl.clientHeight - (needBar ? TOP_SCROLLBAR_HEIGHT : 0))
  syncTopScroll()
  // 滚动条显隐会改变表格可用宽/高，可能反过来影响是否需要滚动条，因此再量一次（只重试一次，避免抖动）
  if (barToggled && retry) requestAnimationFrame(() => measure(false))
}

function syncTopScroll() {
  if (!topScrollRef.value || !scrollWrap) return
  syncing = true
  topScrollRef.value.scrollLeft = scrollWrap.scrollLeft
  requestAnimationFrame(() => { syncing = false })
}

/* 顶部滚动条 -> 表身 */
function onTopScroll() {
  if (syncing || !scrollWrap || !topScrollRef.value) return
  syncing = true
  scrollWrap.scrollLeft = topScrollRef.value.scrollLeft
  requestAnimationFrame(() => { syncing = false })
}

/* 表身 -> 顶部滚动条（纵向滚动也会触发，值相同无副作用） */
function onBodyScroll() {
  if (syncing || !topScrollRef.value || !scrollWrap) return
  syncing = true
  topScrollRef.value.scrollLeft = scrollWrap.scrollLeft
  requestAnimationFrame(() => { syncing = false })
}

/* 表格容器尺寸变化（窗口缩放、分隔条拖动、全屏切换）时重新实测 */
function bindResizeObserver() {
  const el = tableWrapRef.value
  if (!el || !resizeObserver || observedEl === el) return
  if (observedEl) resizeObserver.unobserve(observedEl)
  observedEl = el
  resizeObserver.observe(el)
}

onMounted(() => {
  if (typeof ResizeObserver !== 'undefined') {
    resizeObserver = new ResizeObserver(() => measure())
  }
  resetVisibleColumns()
  bindResizeObserver()
  nextTick(() => measure())
})

onBeforeUnmount(() => {
  if (resizeObserver) resizeObserver.disconnect()
  resizeObserver = null
  observedEl = null
  if (scrollWrap) scrollWrap.removeEventListener('scroll', onBodyScroll)
  scrollWrap = null
})

/* 每次新结果都按默认规则重置可见列，避免沿用上一份结果的列选择 */
watch(() => props.result?.columns, () => {
  resetVisibleColumns()
  nextTick(() => {
    bindResizeObserver()
    measure()
  })
})

/* 勾选/取消列后表头表体都会重排，重新实测内容宽度 */
watch(displayColumns, () => nextTick(() => measure()))
</script>

<style scoped>
.query-result { display: flex; flex-direction: column; gap: 8px; height: 100%; min-height: 0; min-width: 0; }
.query-result.is-fullscreen { position: fixed; inset: 10px; z-index: 3000; background: var(--el-bg-color); border: 1px solid var(--el-border-color-light); border-radius: 4px; padding: 10px; box-shadow: var(--el-box-shadow-light); }
.result-meta { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; flex: 0 0 auto; }
.meta-item { color: var(--el-text-color-secondary); font-size: 13px; }
.result-actions { margin-left: auto; display: flex; align-items: center; gap: 8px; }

/* 表格容器：占满剩余高度，超出的部分一律裁剪，绝不允许把页面撑宽 */
.result-table-wrap { flex: 1 1 auto; min-height: 0; min-width: 0; overflow: hidden; display: flex; flex-direction: column; }
.result-table { width: 100%; flex: 0 0 auto; }

/* 顶部镜像横向滚动条：表头之上常显，宽表不用滚到最底下就能左右拖 */
.table-top-scrollbar { flex: 0 0 auto; height: 12px; overflow-x: auto; overflow-y: hidden; border-bottom: 1px solid var(--el-border-color-lighter); }
.table-top-scrollbar-inner { height: 1px; }

/* 表头两行式：列名为主、类型弱化为辅助小字，降低表头阅读负担 */
.col-header { display: flex; flex-direction: column; line-height: 1.3; }
.col-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 600; }
.col-type { color: var(--el-text-color-placeholder); font-size: 11px; font-weight: 400; }
/* 表头浅底，与结果区分层 */
.result-table :deep(th.el-table__cell) { background: var(--el-fill-color-lighter); }

/* 横向滚动条加粗并保证最小拖动长度，宽表拖动更省力 */
.result-table :deep(.el-scrollbar__bar.is-horizontal) { height: 12px; }
.result-table :deep(.el-scrollbar__bar.is-horizontal .el-scrollbar__thumb) { min-width: 48px; }

/* 列设置弹层内部排版 */
.col-setting-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 6px; }
.col-setting-title { font-size: 13px; color: var(--el-text-color-primary); }
.col-setting-ops { display: flex; align-items: center; gap: 8px; }
.col-setting-list { display: flex; flex-direction: column; gap: 2px; }
.col-setting-item { height: 26px; margin-right: 0; }
.col-setting-tip { margin-top: 6px; font-size: 12px; color: var(--el-text-color-placeholder); line-height: 1.5; }
</style>

<style>
/* 单元格浮层挂在表格容器内，需全局样式才能生效：限制最大宽度 + 换行，避免超长文本横穿整屏 */
.unidata-cell-tooltip.el-popper {
  max-width: 420px;
  line-height: 1.5;
  white-space: pre-wrap;
  word-break: break-all;
}
/* 兼容 popover 型内容包装层，保证换行规则不被内部元素覆盖 */
.unidata-cell-tooltip.el-popper .el-popper__content {
  max-width: 420px;
  white-space: pre-wrap;
  word-break: break-all;
}
</style>