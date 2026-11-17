<template>
  <el-dialog v-model="visible" title="大批量导出（>1 万行）" width="920px" append-to-body @open="onOpen" @close="onClose">
    <el-tabs v-model="activeTab">
      <!-- 视图一：发起 -->
      <el-tab-pane label="发起导出" name="create">
        <el-form label-width="86px">
          <el-form-item label="SQL" required>
            <el-input
              v-model="form.sql"
              type="textarea"
              :rows="7"
              maxlength="20000"
              show-word-limit
              class="batch-sql"
              placeholder="输入单条只读 SQL；建议带分区（dt）条件——每批都会重新执行基础查询"
            />
          </el-form-item>
          <el-form-item label="导出格式">
            <el-radio-group v-model="form.format">
              <el-radio-button value="csv">CSV（推荐）</el-radio-button>
            </el-radio-group>
            <span class="batch-note">ZIP 内按 10 万行/文件拆分多个 CSV，每个文件独立表头、可直接打开</span>
          </el-form-item>
          <el-form-item label="执行引擎">
            <span class="batch-engine">{{ props.engine || '数据源默认引擎' }}</span>
            <span class="batch-note">跟随页面顶部选择，UAT 下 kyuubi（Spark SQL）；StarRocks 未配置不可选</span>
          </el-form-item>
          <el-form-item v-if="props.agentCode" label="执行节点">
            <span class="batch-engine">{{ props.agentLabel || props.agentCode }}</span>
            <span class="batch-note">导出期间固定使用该节点；节点离线会导致任务失败</span>
          </el-form-item>
          <el-form-item label="目标行数">
            <el-input-number v-model="form.targetRows" :min="10000" :max="1000000" :step="10000" style="width: 160px" />
            <span class="batch-note">10,000 ~ 1,000,000（每批 1 万行 = 一次 Spark 查询）</span>
          </el-form-item>
          <el-form-item label=" ">
            <el-checkbox v-model="form.truncateWhenOver">实际行数超上限时，只导出前「目标行数」行</el-checkbox>
          </el-form-item>
          <el-form-item label=" ">
            <div class="batch-warning">
              <div>⚠ 各批独立查询、无快照：导出期间数据变化可能出现跨批重复/缺失，建议 SQL 带分区条件钉住数据。</div>
              <div>⚠ 大表无过滤条件时 COUNT/分批都可能很慢甚至超时，务必缩小范围。</div>
            </div>
          </el-form-item>
        </el-form>
        <div class="batch-footer">
          <el-button @click="visible = false">取消</el-button>
          <el-button type="primary" :loading="submitting" @click="submit">创建导出任务</el-button>
        </div>
      </el-tab-pane>

      <!-- 视图二：我的任务 -->
      <el-tab-pane label="我的任务" name="tasks">
        <el-table v-loading="tasksLoading" :data="tasks" size="small" border max-height="420">
          <el-table-column prop="taskId" label="任务" width="70" />
          <el-table-column label="状态" width="100">
            <template #default="{ row }">
              <el-tag size="small" :type="statusTagType(row.status)">{{ statusLabel(row.status) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="进度" min-width="200">
            <template #default="{ row }">
              <el-progress
                v-if="row.status === 'COUNTING'"
                :percentage="100"
                :indeterminate="true"
                :show-text="false"
                status="warning"
              />
              <el-progress
                v-else-if="row.status === 'RUNNING' && row.totalRows"
                :percentage="progressPercent(row)"
                :format="() => `${row.exportedRows} / ${row.totalRows} 行`"
              />
              <span v-else-if="row.status === 'COMPLETED'">{{ row.fileRows }} 行 · {{ row.totalBatches }} 批</span>
              <span v-else>{{ row.exportedRows || 0 }} 行</span>
            </template>
          </el-table-column>
          <el-table-column prop="sql" label="SQL" min-width="220" show-overflow-tooltip />
          <el-table-column prop="createTime" label="创建时间" width="150" />
          <el-table-column label="操作" width="170" fixed="right">
            <template #default="{ row }">
              <el-button v-if="row.downloadAvailable" link type="primary" size="small" @click="download(row)">下载</el-button>
              <el-button v-if="isActive(row.status)" link type="danger" size="small" @click="cancel(row)">取消</el-button>
              <el-button link type="primary" size="small" @click="apply(row)">回填 SQL</el-button>
            </template>
          </el-table-column>
        </el-table>
        <div v-if="activeTasks.length" class="batch-poll-hint">
          {{ activeTasks.length }} 个任务进行中，本窗口打开期间每 5 秒自动刷新进度，完成后可直接下载
        </div>
        <el-empty v-if="!tasksLoading && !tasks.length" description="暂无导出任务" :image-size="70" />
      </el-tab-pane>
    </el-tabs>
  </el-dialog>
</template>

<script setup name="BatchExportDialog">
import { ElMessage, ElMessageBox, ElNotification } from 'element-plus'
import { saveAs } from 'file-saver'
import { cancelBatchExportTask, createBatchExportTask, downloadBatchExportTask, listMyExportTasks } from '@/api/unidata'
import { describeUnidataError } from '@/utils/unidataErrorTips'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  defaultSql: { type: String, default: '' },
  sourceCode: { type: String, default: '' },
  engine: { type: String, default: '' },
  // 页面手动指定的执行节点：导出期间固定用它（空则每批自动随机选择在线节点）
  agentCode: { type: String, default: '' },
  agentLabel: { type: String, default: '' },
})
const emit = defineEmits(['update:modelValue', 'apply'])

const STATUS_LABELS = {
  PENDING: '排队中',
  COUNTING: '统计行数',
  RUNNING: '导出中',
  COMPLETED: '已完成',
  FAILED: '失败',
  CANCELED: '已取消',
}
const STATUS_TAG_TYPES = {
  PENDING: 'info',
  COUNTING: 'warning',
  RUNNING: 'primary',
  COMPLETED: 'success',
  FAILED: 'danger',
  CANCELED: 'info',
}

const visible = computed({
  get: () => props.modelValue,
  set: value => emit('update:modelValue', value),
})

const activeTab = ref('create')
const form = ref({ sql: '', format: 'csv', targetRows: 100000, truncateWhenOver: false })
const submitting = ref(false)
const tasks = ref([])
const tasksLoading = ref(false)
let pollTimer = null

const activeTasks = computed(() => tasks.value.filter(row => ['PENDING', 'COUNTING', 'RUNNING'].includes(row.status)))

function statusLabel(status) {
  return STATUS_LABELS[status] || status
}

function statusTagType(status) {
  return STATUS_TAG_TYPES[status] || 'info'
}

function isActive(status) {
  return ['PENDING', 'COUNTING', 'RUNNING'].includes(status)
}

function progressPercent(row) {
  if (!row.totalRows) return 0
  return Math.min(100, Math.round((row.exportedRows / row.totalRows) * 100))
}

/* 打开对话框：默认带入编辑器当前 SQL，切到指定页签并启动轮询。 */
function open(tab = 'create') {
  if (tab === 'create') {
    form.value.sql = props.defaultSql || ''
  }
  activeTab.value = tab
  refreshTasks()
  startPolling()
}

function onOpen() {
  refreshTasks()
  startPolling()
}

function onClose() {
  stopPolling()
}

/* 轮询任务进度：对话框打开期间每 5 秒刷新；任务从进行中变为结束后弹通知。 */
function startPolling() {
  stopPolling()
  pollTimer = setInterval(refreshTasks, 5000)
}

function stopPolling() {
  if (pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

async function refreshTasks() {
  try {
    const response = await listMyExportTasks()
    const previous = new Map(tasks.value.map(row => [row.taskId, row]))
    tasks.value = response.data || []
    tasks.value.forEach(row => {
      const before = previous.get(row.taskId)
      // 任务从进行中变为结束：弹通知（失败时给出转译后的结论+建议）
      if (before && isActive(before.status) && !isActive(row.status)) {
        if (row.status === 'COMPLETED') {
          ElNotification.success({ title: `导出任务 #${row.taskId} 已完成`, message: `共 ${row.fileRows} 行，可到「我的任务」下载`, duration: 8000 })
        } else if (row.status === 'FAILED') {
          const errorInfo = describeUnidataError(row.errorMessage)
          ElNotification.error({
            title: `导出任务 #${row.taskId} 失败`,
            message: errorInfo.advice ? `${errorInfo.summary}。建议：${errorInfo.advice}` : errorInfo.summary || '未知原因',
            duration: 12000,
          })
        }
      }
    })
  } catch (error) {
    // 静默失败：轮询场景不弹错误，任务列表打开时再提示
    if (!pollTimer) ElMessage.error(error?.message || '加载导出任务失败')
  }
}

/* 创建任务：前端先做与后端一致的预校验提示（后端仍会兜底校验）。 */
function submit() {
  if (!form.value.sql.trim()) return ElMessage.warning('请输入 SQL')
  if (!props.sourceCode) return ElMessage.warning('请先在页面顶部选择数据源')
  submitting.value = true
  createBatchExportTask({
    sql: form.value.sql,
    sourceCode: props.sourceCode,
    engine: props.engine || null,
    agentCode: props.agentCode || '',
    format: form.value.format,
    targetRows: form.value.targetRows,
    truncateWhenOver: form.value.truncateWhenOver,
  })
    .then(() => {
      ElMessage.success('导出任务已创建，开始统计总行数并分批执行')
      activeTab.value = 'tasks'
      refreshTasks()
    })
    .catch(error => {
      // 全局 toast 已禁用（msg 可能是整段引擎堆栈）：只弹简要结论
      const brief = describeUnidataError(error?.message || '')
      ElMessage.warning(brief.summary || '创建导出任务失败')
    })
    .finally(() => { submitting.value = false })
}

function cancel(row) {
  ElMessageBox.confirm(`确定取消导出任务 #${row.taskId}？已生成的文件将丢弃。`, '提示', { type: 'warning' })
    .then(() => cancelBatchExportTask(row.taskId))
    .then(() => { ElMessage.success('已取消'); refreshTasks() })
    .catch(error => {
      if (error !== 'cancel' && error?.message) ElMessage.error(error.message)
    })
}

/* 下载产物 ZIP：blob 响应，错误响应（JSON）先解析提示。 */
function download(row) {
  downloadBatchExportTask(row.taskId)
    .then(response => {
      const blob = response instanceof Blob ? response : new Blob([response], { type: 'application/zip' })
      if (blob.type.includes('application/json')) {
        return blob.text().then(text => {
          let message = '下载失败'
          try { message = JSON.parse(text).msg || message } catch (ignore) { /* 非 JSON 错误体保持默认提示 */ }
          throw new Error(message)
        })
      }
      saveAs(blob, `大数据导出_${row.taskId}.zip`)
    })
    .catch(error => { ElMessage.error(error?.message || '下载失败') })
}

/* 回填 SQL 到主编辑器。 */
function apply(row) {
  emit('apply', row.sql)
  visible.value = false
}

onBeforeUnmount(stopPolling)
</script>

<style scoped>
.batch-sql :deep(textarea) { font-family: Consolas, Monaco, monospace; }
.batch-note { margin-left: 10px; color: var(--el-text-color-placeholder); font-size: 12px; }
.batch-engine { color: var(--el-text-color-primary); font-size: 13px; }
.batch-warning { color: var(--el-color-warning); font-size: 12px; line-height: 1.8; }
.batch-footer { display: flex; justify-content: flex-end; gap: 8px; }
.batch-poll-hint { margin-top: 8px; color: var(--el-text-color-placeholder); font-size: 12px; }
</style>
