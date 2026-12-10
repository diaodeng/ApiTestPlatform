<template>
  <el-dialog v-model="visible" title="查询历史（本机）" width="72%" top="7vh" append-to-body>
    <div class="history-toolbar">
      <span class="history-tip">仅保存在本机浏览器，最近 {{ limit }} 条，不含查询结果数据</span>
      <el-button v-if="history.length" size="small" type="danger" link icon="Delete" @click="clearHistory">清空历史</el-button>
    </div>
    <el-table v-if="history.length" :data="history" size="small" border max-height="56vh" :tooltip-options="SQL_TOOLTIP_OPTIONS">
      <el-table-column prop="time" label="时间" width="160" />
      <el-table-column label="状态" width="70">
        <template #default="{ row }">
          <el-tag size="small" :type="row.ok ? 'success' : 'danger'">{{ row.ok ? '成功' : '失败' }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="行数" width="80">
        <template #default="{ row }">{{ row.rowCount ?? '-' }}</template>
      </el-table-column>
      <el-table-column label="耗时" width="90">
        <template #default="{ row }">{{ row.elapsedMs != null ? `${row.elapsedMs} ms` : '-' }}</template>
      </el-table-column>
      <el-table-column prop="source" label="数据源" width="90" />
      <el-table-column prop="sql" label="SQL" min-width="280" show-overflow-tooltip />
      <el-table-column label="操作" width="120" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="apply(row)">回填</el-button>
          <el-button link type="primary" size="small" @click="copy(row)">复制</el-button>
        </template>
      </el-table-column>
    </el-table>
    <el-empty v-else description="暂无查询历史，执行一次查询后自动记录" :image-size="70" />
  </el-dialog>
</template>

<script setup name="QueryHistoryDialog">
import { ElMessage, ElMessageBox } from 'element-plus'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  history: { type: Array, default: () => [] },
  limit: { type: Number, default: 200 },
})
const emit = defineEmits(['update:modelValue', 'apply', 'clear'])

/* SQL 列浮层复用结果表格样式（限宽 420px + 换行），避免超长 SQL 横穿整屏 */
const SQL_TOOLTIP_OPTIONS = { popperClass: 'unidata-cell-tooltip', showAfter: 200, offset: 6 }

const visible = computed({
  get: () => props.modelValue,
  set: value => emit('update:modelValue', value),
})

/* 回填：把历史 SQL 写回编辑器并关闭弹窗（不自动执行）。 */
function apply(row) {
  emit('apply', row.sql)
  visible.value = false
}

function copy(row) {
  navigator.clipboard
    .writeText(row.sql)
    .then(() => { ElMessage.success('已复制 SQL') })
    .catch(() => { ElMessage.error('复制失败，请手动选择复制') })
}

function clearHistory() {
  ElMessageBox.confirm('确定清空本机查询历史？', '提示', { type: 'warning' })
    .then(() => {
      emit('clear')
      ElMessage.success('已清空')
    })
    .catch(error => {
      if (error !== 'cancel' && error?.message) ElMessage.error(error.message)
    })
}
</script>

<style scoped>
.history-toolbar { display: flex; justify-content: space-between; align-items: center; margin-bottom: 10px; }
.history-tip { color: var(--el-text-color-placeholder); font-size: 12px; }
</style>
