<template>
  <div class="db-result-grid">
    <div class="db-result-toolbar">
      <span class="db-result-meta">{{ metaText }}</span>
      <el-tag v-if="truncated" size="small" type="warning">结果已截断</el-tag>
      <div class="db-result-actions">
        <el-tooltip content="复制全部行（TSV，可直接粘贴到 Excel）" placement="top">
          <el-button link size="small" icon="CopyDocument" :disabled="!rows.length" @click="copyAll">复制</el-button>
        </el-tooltip>
        <el-dropdown trigger="click" :disabled="!rows.length" @command="handleExport">
          <el-button link size="small" icon="Download" :disabled="!rows.length">导出</el-button>
          <template #dropdown>
            <el-dropdown-menu>
              <el-dropdown-item command="xlsx">导出 Excel（xlsx）</el-dropdown-item>
              <el-dropdown-item command="csv">导出 CSV</el-dropdown-item>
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
      empty-text="暂无数据，双击左侧表名或执行 SQL"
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
        show-overflow-tooltip
      >
        <template #header>
          <div class="db-col-header">
            <span class="db-col-name" :title="column.name">{{ column.name }}</span>
            <span v-if="column.type" class="db-col-type">{{ column.type }}</span>
          </div>
        </template>
        <template #default="{ row }">{{ formatCell(row[column.name]) }}</template>
      </el-table-column>
    </el-table>
  </div>
</template>

<script setup name="DbResultGrid">
import { ElMessage } from 'element-plus'

/**
 * 工单 DB 查看器通用结果表格。
 *
 * 只负责渲染列与行、复制、导出事件转发；排序通过 sort-change 交由父组件做服务端排序。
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
  metaText: { type: String, default: '' }
})
const emit = defineEmits(['export', 'sort-change'])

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
 * 双击单元格复制原始文本，方便把单值粘贴到工单评论或聊天里。
 * @param {object} row 行数据
 * @param {object} column 列配置
 * @returns {void} 无返回值
 */
function handleCellDblClick(row, column) {
  const text = formatCell(row[column.property])
  navigator.clipboard
    .writeText(text)
    .then(() => ElMessage.success('已复制单元格内容'))
    .catch(() => ElMessage.error('复制失败，请手动选择复制'))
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
    .then(() => ElMessage.success(`已复制 ${props.rows.length} 行`))
    .catch(() => ElMessage.error('复制失败，请手动选择复制'))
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
</style>