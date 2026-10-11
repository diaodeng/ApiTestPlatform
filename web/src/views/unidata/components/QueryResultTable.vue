<template>
  <div class="query-result" :class="{ 'is-fullscreen': isFullscreen }">
    <div class="result-meta">
      <el-tag v-if="result.sqlType" size="small">{{ result.sqlType }}</el-tag>
      <span class="meta-item">行数：{{ result.rowCount }}</span>
      <span class="meta-item">耗时：{{ result.elapsedMs }} ms</span>
      <el-tag v-if="result.truncated" type="warning" size="small">结果已截断（达到 maxRows 上限）</el-tag>
      <span v-if="!result.columns.length" class="meta-item">无返回列</span>
      <!-- 结果区操作：复制/导出/全屏，与查询编辑类操作分离 -->
      <div v-if="result.columns.length" class="result-actions">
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

/* 复制全部行：TSV 格式（首行列名），可直接粘贴到 Excel。 */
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
</script>

<style scoped>
.query-result { display: flex; flex-direction: column; gap: 8px; height: 100%; }
.query-result.is-fullscreen { position: fixed; inset: 10px; z-index: 3000; background: var(--el-bg-color); border: 1px solid var(--el-border-color-light); border-radius: 4px; padding: 10px; box-shadow: var(--el-box-shadow-light); }
.result-meta { display: flex; align-items: center; gap: 12px; flex-wrap: wrap; }
.meta-item { color: var(--el-text-color-secondary); font-size: 13px; }
.result-actions { margin-left: auto; display: flex; align-items: center; gap: 8px; }
.result-table { flex: 1; }

/* 表头两行式：列名为主、类型弱化为辅助小字，降低表头阅读负担 */
.col-header { display: flex; flex-direction: column; line-height: 1.3; }
.col-name { overflow: hidden; text-overflow: ellipsis; white-space: nowrap; font-weight: 600; }
.col-type { color: var(--el-text-color-placeholder); font-size: 11px; font-weight: 400; }
/* 表头浅底，与结果区分层 */
.result-table :deep(th.el-table__cell) { background: var(--el-fill-color-lighter); }
</style>

