<template>
  <div class="db-result-grid">
    <div class="db-result-toolbar">
      <span class="db-result-meta">{{ metaText }}</span>
      <el-tag v-if="truncated" size="small" type="warning">{{ $t('ticketMain.dbViewer.resultTruncated') }}</el-tag>
      <div class="db-result-actions">
        <el-tooltip :content="$t('ticketMain.dbViewer.copyAllTooltip')" placement="top">
          <el-button link size="small" icon="CopyDocument" :disabled="!rows.length" @click="copyAll">{{ $t('ticketMain.common.copy') }}</el-button>
        </el-tooltip>
        <el-dropdown trigger="click" :disabled="!rows.length" @command="handleExport">
          <el-button link size="small" icon="Download" :disabled="!rows.length">{{ $t('ticketMain.common.export') }}</el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="xlsx">{{ $t('ticketMain.dbViewer.exportXlsx') }}</el-dropdown-item>
              <el-dropdown-item command="csv">{{ $t('ticketMain.dbViewer.exportCsv') }}</el-dropdown-item>
            </el-dropdown-menu>
          </template>
        </el-dropdown>
      </div>
    </div>
    <el-table
      v-loading="loading"
      :data="rows"
      border
      size="small"
      height="100%"
      class="db-result-table"
      :empty-text="$t('ticketMain.dbViewer.emptyTable')"
      @sort-change="handleSortChange"
      @cell-dblclick="handleCellDblClick"
    >
      <el-table-column type="index" label="#" width="56" fixed="left" />
      <el-table-column
        v-for="column in columns"
        :key="column.name"
        :prop="column.name"
        :label="column.name"
        :sortable="sortable ? 'custom' : false"
        min-width="140"
      >
        <template #header>
          <div class="db-col-header">
            <span class="db-col-name" :title="column.name">{{ column.name }}</span>
            <span v-if="column.type" class="db-col-type">{{ column.type }}</span>
          </div>
        </template>
        <template #default="{ row }">
          <span class="db-cell-text">{{ formatCell(row[column.name]) }}</span>
        </template>
      </el-table-column>
    </el-table>

    <!-- 单元格详情：双击查看完整内容，JSON 自动格式化（避免悬浮 tooltip 铺满屏幕遮挡数据） -->
    <el-dialog
      v-model="cellDialogVisible"
      :title="cellDialogTitle"
      width="820px"
      top="8vh"
      append-to-body
      destroy-on-close
      class="db-cell-dialog"
    >
      <div class="db-cell-toolbar">
        <el-radio-group v-if="cellIsJson" v-model="cellViewMode" size="small">
          <el-radio-button value="pretty">{{ $t('ticketMain.dbViewer.prettyJson') }}</el-radio-button>
          <el-radio-button value="raw">{{ $t('ticketMain.dbViewer.rawText') }}</el-radio-button>
        </el-radio-group>
        <span class="db-cell-meta">{{ cellMetaText }}</span>
        <div class="db-cell-actions">
          <el-button size="small" icon="CopyDocument" @click="copyCell">{{ $t('ticketMain.common.copy') }}</el-button>
          <el-button size="small" :icon="cellWrap ? 'Rows' : 'Sort'" @click="cellWrap = !cellWrap">
            {{ cellWrap ? $t('ticketMain.dbViewer.noWrap') : $t('ticketMain.dbViewer.autoWrap') }}
          </el-button>
        </div>
      </div>
      <el-alert
        v-if="cellDialogError"
        class="db-cell-alert"
        type="warning"
        show-icon
        :closable="false"
        :title="cellDialogError"
      />
      <pre v-loading="cellLoading" class="db-cell-content" :class="{ 'is-nowrap': !cellWrap }">{{ cellDisplayText }}</pre>
    </el-dialog>
  </div>
</template>

<script setup name="DbResultGrid">
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { fetchTicketDbCell } from '@/api/ticket/ticketDb'

const { t } = useI18n()

/**
 * 工单 DB 查看器通用结果表格。
 *
 * 只负责渲染列与行、单元格详情弹窗、复制、导出事件转发；
 * 排序通过 sort-change 交由父组件做服务端排序。
 * 单元格不再使用 show-overflow-tooltip：大 JSON 悬浮框会遮挡大片数据，改为双击弹窗查看。
 */
const props = defineProps({
  /** 列定义，元素形如 { name, type } */
  columns: { type: Array, default: () => [] },
  /** 行数据，元素为 { 列名: 值 } 字典 */
  rows: { type: Array, default: () => [] },
  /** 是否加载中 */
  loading: { type: Boolean, default: false },
  /** 是否为服务端排序（表数据分页） */
  sortable: { type: Boolean, default: false },
  /** 结果是否被截断 */
  truncated: { type: Boolean, default: false },
  /** 结果摘要文本，如“共 320 行 / 耗时 12ms” */
  metaText: { type: String, default: '' },
  /**
   * 单元格补全上下文：{ ticketId, recordId, file, table, rowIdKey }。
   * table 为空（如 SQL 结果）时不请求补全，只提示内容可能被截断。
   */
  cellContext: { type: Object, default: () => ({}) }
})
const emit = defineEmits(['export', 'sort-change'])

const cellDialogVisible = ref(false)
const cellLoading = ref(false)
const cellDialogError = ref('')
const cellColumn = ref('')
const cellRawText = ref('')
const cellLength = ref(0)
const cellTruncated = ref(false)
const cellViewMode = ref('pretty')
const cellWrap = ref(true)

// 后端截断标记：normalize_cell 超长时追加的后缀
const TRUNCATED_MARK = '…（已截断，原长度'

const cellDialogTitle = computed(() => (cellColumn.value ? `${t('ticketMain.dbViewer.cellContent')} · ${cellColumn.value}` : t('ticketMain.dbViewer.cellContent')))

const cellDialogRaw = computed(() => String(cellRawText.value ?? ''))

/**
 * 判断内容是否为可格式化的 JSON（对象或数组）。
 * @returns {boolean} 可解析为 JSON 时返回 true
 */
const cellIsJson = computed(() => isJsonText(cellDialogRaw.value))

/**
 * 展示文本：JSON 默认格式化，切到原始文本则原样展示。
 * @returns {string} 用于 pre 展示的文本
 */
const cellDisplayText = computed(() => {
  const text = cellDialogRaw.value
  if (!cellIsJson.value || cellViewMode.value === 'raw') return text
  try {
    return JSON.stringify(JSON.parse(text), null, 2)
  } catch (error) {
    return text
  }
})

const cellMetaText = computed(() => {
  if (cellLoading.value) return t('ticketMain.dbViewer.loadingFullCell')
  const parts = [t('ticketMain.dbViewer.charCount', { n: cellLength.value })]
  if (cellTruncated.value) parts.push(t('ticketMain.dbViewer.truncatedDisplay'))
  if (cellIsJson.value) parts.push(t('ticketMain.dbViewer.jsonFormattable'))
  return parts.join(' · ')
})

/**
 * 单元格格式化：null 显示占位符，对象序列化，避免表格空白或 [object Object]。
 * @param {*} value 原始单元格值
 * @returns {string} 展示文本
 */
function formatCell(value) {
  if (value === null || value === undefined) return '-'
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

/**
 * 判断文本是否为对象/数组形式的合法 JSON。
 * @param {string} text 原始文本
 * @returns {boolean} 是合法 JSON 时返回 true
 */
function isJsonText(text) {
  const value = String(text || '').trim()
  if (!value) return false
  if (!(value.startsWith('{') || value.startsWith('['))) return false
  try {
    JSON.parse(value)
    return true
  } catch (error) {
    return false
  }
}

/**
 * 双击单元格打开详情弹窗；若展示值被后端截断，则按行标识拉取完整内容。
 * @param {object} row 行数据
 * @param {object} column 列配置
 * @returns {Promise<void>} 完成后的 Promise
 */
async function handleCellDblClick(row, column) {
  const name = column?.property
  if (!name) return
  const displayText = formatCell(row?.[name])
  cellColumn.value = name
  cellRawText.value = displayText
  cellLength.value = displayText.length
  cellTruncated.value = displayText.includes(TRUNCATED_MARK)
  cellDialogError.value = ''
  cellViewMode.value = 'pretty'
  cellDialogVisible.value = true
  if (cellTruncated.value) {
    await loadFullCell(row, name)
  }
}

/**
 * 按行标识拉取单元格完整内容；无 rowid 的表/视图或 SQL 结果直接提示原因。
 * @param {object} row 行数据
 * @param {string} columnName 字段名
 * @returns {Promise<void>} 完成后的 Promise
 */
async function loadFullCell(row, columnName) {
  const context = props.cellContext || {}
  const rowIdKey = String(context.rowIdKey || '')
  const rowId = rowIdKey ? row?.[rowIdKey] : null
  if (!context.table) {
    cellDialogError.value = t('ticketMain.dbViewer.msgSqlNoCellFetch')
    return
  }
  if (!rowIdKey || rowId === null || rowId === undefined) {
    cellDialogError.value = t('ticketMain.dbViewer.msgNoRowId')
    return
  }
  cellLoading.value = true
  try {
    const response = await fetchTicketDbCell({
      ticketId: Number(context.ticketId || 0),
      recordId: context.recordId,
      file: context.file,
      table: context.table,
      column: columnName,
      rowId,
      maxChars: 200000
    })
    const data = response?.data || {}
    if (typeof data.value === 'string') {
      cellRawText.value = data.value
      cellLength.value = data.length || data.value.length
      cellTruncated.value = Boolean(data.truncated)
    }
  } catch (error) {
    cellDialogError.value = error?.message || t('ticketMain.dbViewer.msgLoadFullCellFailed')
  } finally {
    cellLoading.value = false
  }
}

/**
 * 复制弹窗中当前展示的内容（格式化后的文本）。
 * @returns {void} 无返回值
 */
function copyCell() {
  navigator.clipboard
    .writeText(cellDisplayText.value)
    .then(() => ElMessage.success(t('ticketMain.dbViewer.msgCellCopied')))
    .catch(() => ElMessage.error(t('ticketMain.dbViewer.msgCopyFailed')))
}

/**
 * 复制全部行（TSV，首行列名），可直接粘贴到 Excel。
 * @returns {void} 无返回值
 */
function copyAll() {
  const lines = [props.columns.map(column => column.name).join('\t')]
  props.rows.forEach(row => {
    lines.push(props.columns.map(column => formatCell(row[column.name])).join('\t'))
  })
  navigator.clipboard
    .writeText(lines.join('\n'))
    .then(() => ElMessage.success(t('ticketMain.dbViewer.msgRowsCopied', { n: props.rows.length })))
    .catch(() => ElMessage.error(t('ticketMain.dbViewer.msgCopyFailed')))
}

/**
 * 透传导出格式（xlsx/csv）给父组件生成文件。
 * @param {string} command 导出格式
 * @returns {void} 无返回值
 */
function handleExport(command) {
  emit('export', command)
}

/**
 * 透传服务端排序变更。
 * @param {object} payload Element Plus 排序事件参数
 * @returns {void} 无返回值
 */
function handleSortChange(payload) {
  emit('sort-change', payload)
}
</script>

<style scoped>
.db-result-grid {
  display: flex;
  flex-direction: column;
  gap: 8px;
  height: 100%;
  min-height: 0;
  /* 宽表必须由表格自身横向滚动，容器宽度不能被内容撑开 */
  min-width: 0;
  overflow: hidden;
}
.db-result-toolbar {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  min-width: 0;
}
.db-result-meta {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.db-result-actions {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 8px;
}
.db-result-table {
  flex: 1;
  min-height: 0;
  min-width: 0;
}
.db-result-table :deep(th.el-table__cell) {
  background: var(--el-fill-color-lighter);
}
/* 单元格单行省略：完整内容交给双击弹窗，避免悬浮框遮挡数据 */
.db-cell-text {
  display: block;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}
.db-col-header {
  display: flex;
  flex-direction: column;
  line-height: 1.3;
}
.db-col-name {
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
  font-weight: 600;
}
.db-col-type {
  color: var(--el-text-color-placeholder);
  font-size: 11px;
  font-weight: 400;
}
.db-cell-toolbar {
  display: flex;
  align-items: center;
  gap: 12px;
  flex-wrap: wrap;
  margin-bottom: 8px;
}
.db-cell-meta {
  color: var(--el-text-color-secondary);
  font-size: 12px;
}
.db-cell-actions {
  margin-left: auto;
  display: flex;
  align-items: center;
  gap: 8px;
}
.db-cell-alert {
  margin-bottom: 8px;
}
.db-cell-content {
  margin: 0;
  max-height: 60vh;
  overflow: auto;
  padding: 10px 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 4px;
  background: var(--el-fill-color-lighter);
  font-family: Consolas, 'Courier New', monospace;
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
}
.db-cell-content.is-nowrap {
  white-space: pre;
  word-break: normal;
}
</style>