<template>
  <div class="query-result" :class="{ 'is-fullscreen': isFullscreen }">
    <div class="result-meta">
      <el-tag v-if="result.sqlType" size="small">{{ result.sqlType }}</el-tag>
      <span class="meta-item">{{ $t('unidata.resultTable.rowCount', { n: result.rowCount }) }}</span>
      <span class="meta-item">{{ $t('unidata.resultTable.elapsed', { ms: result.elapsedMs }) }}</span>
      <!-- 执行节点（仅执行节点类型数据源返回）：显示本次代执行查询的客户端主机名与编码 -->
      <el-tooltip v-if="result.executorAgent" :content="$t('unidata.resultTable.executorTooltip')" placement="top">
        <el-tag size="small" type="success" effect="plain">{{ $t('unidata.resultTable.executorTag', { name: result.executorAgent }) }}</el-tag>
      </el-tooltip>
      <el-tag v-if="result.truncated" type="warning" size="small">{{ $t('unidata.resultTable.truncated') }}</el-tag>
      <span v-if="!result.columns.length" class="meta-item">{{ $t('unidata.resultTable.noColumns') }}</span>
      <!-- 列设置取消勾选后提示被折叠的列数，避免误以为字段缺失 -->
      <el-tag v-if="hiddenColumnCount > 0" size="small" type="info" class="col-folded-tag">{{ $t('unidata.resultTable.foldedColumns', { n: hiddenColumnCount }) }}</el-tag>
      <!-- 结果区操作：复制/导出/全屏，与查询编辑类操作分离 -->
      <div v-if="result.columns.length" class="result-actions">
        <!-- 列设置：宽表只展示关心的列，减少横向滚动距离 -->
        <el-popover trigger="click" placement="bottom-end" :width="280" popper-class="col-setting-popper">
          <template #reference>
            <el-button link size="small" icon="SetUp">{{ $t('unidata.resultTable.columnSetting') }}</el-button>
          </template>
          <div class="col-setting">
            <div class="col-setting-head">
              <span class="col-setting-title">{{ $t('unidata.resultTable.visibleColumns', { shown: displayColumns.length, total: result.columns.length }) }}</span>
              <span class="col-setting-ops">
                <el-button link size="small" type="primary" @click="showAllColumns">{{ $t('unidata.resultTable.all') }}</el-button>
                <el-button link size="small" type="primary" @click="showKeyColumns">{{ $t('unidata.resultTable.firstNColumns', { n: KEY_COLUMN_LIMIT }) }}</el-button>
              </span>
            </div>
            <el-scrollbar max-height="240px">
              <el-checkbox-group v-model="visibleNames" class="col-setting-list">
                <el-checkbox v-for="column in result.columns" :key="column.name" :value="column.name" class="col-setting-item">
                  {{ column.name }}
                </el-checkbox>
              </el-checkbox-group>
            </el-scrollbar>
            <div class="col-setting-tip">{{ $t('unidata.resultTable.columnSettingTip') }}</div>
          </div>
        </el-popover>
        <el-tooltip :content="$t('unidata.resultTable.copyTooltip')" placement="top">
          <el-button link size="small" icon="CopyDocument" @click="copyAll">{{ $t('unidata.resultTable.copy') }}</el-button>
        </el-tooltip>
        <el-dropdown trigger="click" @command="command => emit('export', command)">
          <el-button link size="small" icon="Download" :disabled="!canExport">{{ $t('unidata.resultTable.export') }}</el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <!-- 只保留与已加载结果相关的导出；大批量导出/任务列表入口在编辑器操作行（不查询也能用） -->
              <el-dropdown-item command="xlsx">{{ $t('unidata.resultTable.exportXlsx') }}</el-dropdown-item>
              <el-dropdown-item command="csv">{{ $t('unidata.resultTable.exportCsv') }}</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
        <el-tooltip :content="isFullscreen ? $t('unidata.resultTable.exitFullscreen') : $t('unidata.resultTable.fullscreen')" placement="top">
          <el-button link size="small" :icon="isFullscreen ? 'Close' : 'FullScreen'" @click="toggleFullscreen" />
        </el-tooltip>
      </div>
    </div>
    <!-- 表格容器：占满剩余高度，表格高度由脚本按容器实测像素下发，避免 height:100% 与 flex:1 相互打架 -->
    <div v-if="result.columns.length" ref="tableWrapRef" class="result-table-wrap">
      <el-table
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
        <!-- 行级操作：单行详情（宽表横向滚动时固定在右侧可见） -->
        <el-table-column :label="$t('unidata.resultTable.colAction')" width="70" fixed="right">
          <template #default="{ row, $index }">
            <el-button link type="primary" size="small" @click="openRowDetail(row, $index)">{{ $t('unidata.resultTable.rowDetailAction') }}</el-button>
          </template>
        </el-table-column>
      </el-table>
    </div>

    <!-- 单行详情：字段名+类型+完整值逐行展示（完整列，不受列设置影响），支持单字段复制与整行复制 -->
    <el-dialog v-model="rowDetailVisible" :title="$t('unidata.resultTable.rowDetailTitle', { n: rowDetailIndex + 1 })" width="min(680px, 92vw)" top="8vh" append-to-body>
      <div class="row-detail-head">
        <span>{{ $t('unidata.resultTable.rowDetailColumnCount', { n: rowDetailFields.length }) }}</span>
        <el-button link type="primary" size="small" @click="copyRowDetail">{{ $t('unidata.resultTable.copyRowTsv') }}</el-button>
      </div>
      <el-table :data="rowDetailFields" size="small" border max-height="62vh">
        <el-table-column :label="$t('unidata.resultTable.colField')" width="220">
          <template #default="{ row }">
            <div class="col-header">
              <span class="col-name" :title="row.name">{{ row.name }}</span>
              <span class="col-type">{{ row.type }}</span>
            </div>
          </template>
        </el-table-column>
        <el-table-column :label="$t('unidata.resultTable.colValue')" min-width="300">
          <template #default="{ row }"><div class="row-detail-value">{{ row.value }}</div></template>
        </el-table-column>
        <el-table-column :label="$t('unidata.resultTable.colAction')" width="70">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="copyField(row)">{{ $t('unidata.resultTable.copy') }}</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-dialog>
  </div>
</template>

<script setup name="QueryResultTable">
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'

const props = defineProps({
  result: { type: Object, default: () => ({ columns: [], rows: [], rowCount: 0, truncated: false, elapsedMs: 0, sqlType: '', executorAgent: '' }) },
  canExport: { type: Boolean, default: false },
})
const emit = defineEmits(['export'])
const { t } = useI18n()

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
    .then(() => { ElMessage.success(t('unidata.resultTable.copiedCell')) })
    .catch(() => { ElMessage.error(t('unidata.resultTable.copyFailed')) })
}

/* 复制全部行：TSV 格式（首行列名），可直接粘贴到 Excel。始终复制完整列，不受列设置影响。 */
function copyAll() {
  const lines = [props.result.columns.map(column => column.name).join('\t')]
  tableRows.value.forEach(row => {
    lines.push(props.result.columns.map(column => formatCell(row[column.name])).join('\t'))
  })
  navigator.clipboard
    .writeText(lines.join('\n'))
    .then(() => { ElMessage.success(t('unidata.resultTable.copiedRows', { n: tableRows.value.length })) })
    .catch(() => { ElMessage.error(t('unidata.resultTable.copyFailed')) })
}

/* ---------------- 单行详情 ---------------- */

const rowDetailVisible = ref(false)
const rowDetailIndex = ref(-1)
const rowDetailFields = ref([])
const rowDetailRaw = ref(null)

/* 打开行详情：按完整列（不受列设置影响）逐字段生成 名称/类型/展示值，长值自动换行可滚动 */
function openRowDetail(row, index) {
  rowDetailRaw.value = row
  rowDetailIndex.value = index
  rowDetailFields.value = (props.result?.columns || []).map(column => ({
    name: column.name,
    type: column.type || '',
    value: formatCell(row[column.name]),
  }))
  rowDetailVisible.value = true
}

/* 单字段复制：与双击单元格同口径（复制展示格式文本） */
function copyField(field) {
  navigator.clipboard
    .writeText(field.value)
    .then(() => { ElMessage.success(t('unidata.resultTable.copiedField', { name: field.name })) })
    .catch(() => { ElMessage.error(t('unidata.resultTable.copyFailed')) })
}

/* 复制整行：TSV 表头行+数据行，与「复制」全部行同口径，可直接粘贴 Excel */
function copyRowDetail() {
  const columns = props.result?.columns || []
  const lines = [
    columns.map(column => column.name).join('\t'),
    columns.map(column => formatCell(rowDetailRaw.value?.[column.name])).join('\t'),
  ]
  navigator.clipboard
    .writeText(lines.join('\n'))
    .then(() => { ElMessage.success(t('unidata.resultTable.copiedRow')) })
    .catch(() => { ElMessage.error(t('unidata.resultTable.copyFailed')) })
}

/* ---------------- 列设置（宽表折叠） ---------------- */

/* 快捷操作阈值：「前 N 列」一键只看前 N 列；默认仍勾选全部列，折叠只作为用户主动选择 */
const KEY_COLUMN_LIMIT = 12
const visibleNames = ref([])

const displayColumns = computed(() => {
  const names = new Set(visibleNames.value)
  return (props.result?.columns || []).filter(column => names.has(column.name))
})
const hiddenColumnCount = computed(() => (props.result?.columns?.length || 0) - displayColumns.value.length)

/* 默认可见列：勾选全部列，避免默认丢列造成"查询结果缺字段"的误读 */
function resetVisibleColumns() {
  visibleNames.value = (props.result?.columns || []).map(column => column.name)
}
function showAllColumns() {
  visibleNames.value = (props.result?.columns || []).map(column => column.name)
}
function showKeyColumns() {
  visibleNames.value = (props.result?.columns || []).slice(0, KEY_COLUMN_LIMIT).map(column => column.name)
}

/* ---------------- 表格高度实测 ---------------- */

const tableWrapRef = ref(null)
const tableHeight = ref(240)

let resizeObserver = null
let observedEl = null

/* 实测容器高度：表格高度按容器像素下发（横向滚动只保留表格底部原生条，无顶部滚动条占位扣减） */
function measure() {
  const wrapEl = tableWrapRef.value
  if (!wrapEl) return
  // 高度为 0 说明还在过渡动画/隐藏态，此时不量，等 ResizeObserver 再次触发
  if (wrapEl.clientHeight <= 0) return
  tableHeight.value = wrapEl.clientHeight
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
})

/* 每次新结果都按默认规则重置可见列，避免沿用上一份结果的列选择 */
watch(() => props.result?.columns, () => {
  resetVisibleColumns()
  nextTick(() => {
    bindResizeObserver()
    measure()
  })
})

/* 勾选/取消列后表头表体重排，重新实测一次高度兜底 */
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

/* 单行详情弹窗：头部说明+整行复制；值列长文本换行滚动，避免撑爆弹窗 */
.row-detail-head { display: flex; align-items: center; justify-content: space-between; margin-bottom: 8px; font-size: 12px; color: var(--el-text-color-secondary); }
.row-detail-value { white-space: pre-wrap; word-break: break-all; line-height: 1.5; }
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