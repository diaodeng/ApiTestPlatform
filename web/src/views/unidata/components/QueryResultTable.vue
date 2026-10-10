<template>
  <div class="query-result">
    <div class="result-meta">
      <el-tag v-if="result.sqlType" size="small">{{ result.sqlType }}</el-tag>
      <span class="meta-item">行数：{{ result.rowCount }}</span>
      <span class="meta-item">耗时：{{ result.elapsedMs }} ms</span>
      <el-tag v-if="result.truncated" type="warning" size="small">结果已截断（达到 maxRows 上限）</el-tag>
      <span v-if="!result.columns.length" class="meta-item">无返回列</span>
      <span v-if="result.columns.length" class="meta-item meta-hint">双击单元格复制</span>
    </div>
    <el-table
      v-if="result.columns.length"
      :data="tableRows"
      border
      height="100%"
      size="small"
      class="result-table"
      @cell-dblclick="onCellDblClick"
      @header-dragend="onHeaderDragend"
    >
      <el-table-column type="index" label="#" width="56" fixed="left" />
      <el-table-column
        v-for="column in result.columns"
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
</template>

<script setup name="QueryResultTable">
import { ElMessage } from 'element-plus'

const props = defineProps({
  result: { type: Object, default: () => ({ columns: [], rows: [], rowCount: 0, truncated: false, elapsedMs: 0, sqlType: '' }) },
})

const tableRows = computed(() => props.result?.rows || [])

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

function columnWidth(column) {
  const nameLength = (column.name || '').length
  return Math.max(110, Math.min(280, nameLength * 12 + 50))
}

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
</script>

<style scoped>
.query-result { display: flex; flex-direction: column; gap: 8px; height: 100%; }
.result-meta { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.meta-item { color: var(--el-text-color-secondary); font-size: 13px; }
.meta-hint { margin-left: auto; color: var(--el-text-color-placeholder); font-size: 12px; }
.result-table { flex: 1; }

/* 表头两行式：列名为主、类型弱化为辅助小字，降低表头阅读负担 */
.col-header { display: flex; flex-direction: column; line-height: 1.3; }
.col-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 600; }
.col-type { color: var(--el-text-color-placeholder); font-size: 11px; font-weight: 400; }
/* 表头浅底，与结果区分层 */
.result-table :deep(th.el-table__cell) { background: var(--el-fill-color-lighter); }
</style>
