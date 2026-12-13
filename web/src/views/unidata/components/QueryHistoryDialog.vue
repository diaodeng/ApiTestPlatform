<template>
  <el-dialog v-model="visible" :title="$t('unidata.history.title')" width="72%" top="7vh" append-to-body>
    <div class="history-toolbar">
      <span class="history-tip">{{ $t('unidata.history.tip', { n: limit }) }}</span>
      <el-button v-if="history.length" size="small" type="danger" link icon="Delete" @click="clearHistory">{{ $t('unidata.history.clearHistory') }}</el-button>
    </div>
    <el-table v-if="history.length" :data="history" size="small" border max-height="56vh" :tooltip-options="SQL_TOOLTIP_OPTIONS">
      <el-table-column prop="time" :label="$t('unidata.history.colTime')" width="160" />
      <el-table-column :label="$t('unidata.history.colStatus')" width="70">
        <template #default="{ row }">
          <el-tag size="small" :type="row.ok ? 'success' : 'danger'">{{ row.ok ? $t('unidata.history.success') : $t('unidata.history.failed') }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="$t('unidata.history.colRows')" width="80">
        <template #default="{ row }">{{ row.rowCount ?? '-' }}</template>
      </el-table-column>
      <el-table-column :label="$t('unidata.history.colElapsed')" width="90">
        <template #default="{ row }">{{ row.elapsedMs != null ? `${row.elapsedMs} ms` : '-' }}</template>
      </el-table-column>
      <el-table-column prop="source" :label="$t('unidata.history.colSource')" width="90" />
      <el-table-column prop="sql" :label="$t('unidata.history.colSql')" min-width="280" show-overflow-tooltip />
      <el-table-column :label="$t('unidata.history.colAction')" width="120" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" size="small" @click="apply(row)">{{ $t('unidata.history.apply') }}</el-button>
          <el-button link type="primary" size="small" @click="copy(row)">{{ $t('unidata.history.copy') }}</el-button>
        </template>
      </el-table-column>
    </el-table>
    <el-empty v-else :description="$t('unidata.history.empty')" :image-size="70" />
  </el-dialog>
</template>

<script setup name="QueryHistoryDialog">
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  history: { type: Array, default: () => [] },
  limit: { type: Number, default: 200 },
})
const emit = defineEmits(['update:modelValue', 'apply', 'clear'])
const { t } = useI18n()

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
    .then(() => { ElMessage.success(t('unidata.history.copiedSql')) })
    .catch(() => { ElMessage.error(t('unidata.history.copyFailed')) })
}

function clearHistory() {
  ElMessageBox.confirm(t('unidata.history.clearConfirm'), t('unidata.history.confirmTitle'), { type: 'warning' })
    .then(() => {
      emit('clear')
      ElMessage.success(t('unidata.history.cleared'))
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
