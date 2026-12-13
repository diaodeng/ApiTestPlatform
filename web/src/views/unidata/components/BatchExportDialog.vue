<template>
  <el-dialog v-model="visible" :title="$t('unidata.batchExport.title')" width="75%" top="7vh" append-to-body @open="onOpen" @close="onClose">
    <el-tabs v-model="activeTab">
      <!-- 视图一：发起 -->
      <el-tab-pane :label="$t('unidata.batchExport.tabCreate')" name="create">
        <el-form label-width="86px">
          <el-form-item :label="$t('unidata.batchExport.taskName')">
            <el-input
              v-model="form.taskName"
              maxlength="64"
              show-word-limit
              :placeholder="$t('unidata.batchExport.taskNamePlaceholder')"
            />
          </el-form-item>
          <el-form-item :label="$t('unidata.batchExport.colSql')" required>
            <SqlAceEditor
              v-model="form.sql"
              height="24vh"
              :show-save="false"
              :placeholder="$t('unidata.batchExport.sqlPlaceholder')"
              class="batch-sql-editor"
              @format="formatSql"
              @execute="submit"
            />
          </el-form-item>
          <el-form-item v-if="variableNames.length" :label="$t('unidata.batchExport.sqlVars')">
            <div class="batch-vars">
              <span class="batch-note">{{ $t('unidata.batchExport.varsNote', { n: variableNames.length }) }}</span>
              <el-input
                v-for="name in variableNames"
                :key="name"
                v-model="variableValues[name]"
                size="small"
                class="batch-var-input"
                :placeholder="$t('unidata.batchExport.varPlaceholder', { name })"
                @keydown.enter="onVariableEnter"
              >
                <template #prepend>{{ name }}</template>
              </el-input>
            </div>
          </el-form-item>
          <el-form-item :label="$t('unidata.batchExport.exportFormat')">
            <el-radio-group v-model="form.format">
              <el-radio-button value="csv">{{ $t('unidata.batchExport.formatCsvRecommended') }}</el-radio-button>
            </el-radio-group>
            <span class="batch-note">{{ $t('unidata.batchExport.formatNote') }}</span>
          </el-form-item>
          <el-form-item :label="$t('unidata.batchExport.engine')">
            <span class="batch-engine">{{ props.engine || $t('unidata.batchExport.engineDefault') }}</span>
            <span class="batch-note">{{ $t('unidata.batchExport.engineNote') }}</span>
          </el-form-item>
          <el-form-item v-if="props.agentCode" :label="$t('unidata.batchExport.agent')">
            <span class="batch-engine">{{ props.agentLabel || props.agentCode }}</span>
            <span class="batch-note">{{ $t('unidata.batchExport.agentNote') }}</span>
          </el-form-item>
          <el-form-item :label="$t('unidata.batchExport.targetRows')">
            <el-input-number v-model="form.targetRows" :min="10000" :max="100000000" :step="10000" style="width: 160px" />
            <span class="batch-note">{{ $t('unidata.batchExport.targetRowsNote') }}</span>
          </el-form-item>
          <el-form-item label=" ">
            <el-checkbox v-model="form.truncateWhenOver">{{ $t('unidata.batchExport.truncateWhenOver') }}</el-checkbox>
          </el-form-item>
          <el-form-item label=" ">
            <div class="batch-warning">
              <div>{{ $t('unidata.batchExport.warningNoSnapshot') }}</div>
              <div>{{ $t('unidata.batchExport.warningSlow') }}</div>
            </div>
          </el-form-item>
        </el-form>
        <div class="batch-footer">
          <el-button @click="visible = false">{{ $t('unidata.batchExport.cancel') }}</el-button>
          <el-button type="primary" :loading="submitting" @click="submit">{{ $t('unidata.batchExport.createTask') }}</el-button>
        </div>
      </el-tab-pane>

      <!-- 视图二：我的任务 -->
      <el-tab-pane :label="$t('unidata.batchExport.tabTasks')" name="tasks">
        <el-table v-loading="tasksLoading" :data="tasks" size="small" border max-height="56vh">
          <el-table-column prop="taskId" :label="$t('unidata.batchExport.colTask')" width="70" />
          <el-table-column :label="$t('unidata.batchExport.colTaskName')" min-width="150" show-overflow-tooltip>
            <template #default="{ row }">
              <el-tag v-if="row.origin === 'feishu'" size="small" type="warning" effect="plain" class="origin-tag">{{ $t('unidata.batchExport.originFeishu') }}</el-tag>
              {{ row.taskName || $t('unidata.batchExport.defaultTaskName') }}
            </template>
          </el-table-column>
          <el-table-column :label="$t('unidata.batchExport.colStatus')" width="100">
            <template #default="{ row }">
              <el-tag size="small" :type="statusTagType(row.status)">{{ statusLabel(row.status) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="$t('unidata.batchExport.colProgress')" min-width="200">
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
                :format="() => $t('unidata.batchExport.progressRows', { exported: row.exportedRows, total: row.totalRows })"
              />
              <span v-else-if="row.status === 'COMPLETED'">{{ $t('unidata.batchExport.progressDone', { rows: row.fileRows, batches: row.totalBatches }) }}</span>
              <span v-else>{{ $t('unidata.batchExport.progressRowsOnly', { n: row.exportedRows || 0 }) }}</span>
            </template>
          </el-table-column>
          <el-table-column prop="sql" :label="$t('unidata.batchExport.colSql')" min-width="220" show-overflow-tooltip />
          <el-table-column prop="createTime" :label="$t('unidata.batchExport.colCreateTime')" width="150" />
          <el-table-column :label="$t('unidata.batchExport.colAction')" width="310" fixed="right">
            <template #default="{ row }">
              <template v-if="row.origin !== 'feishu'">
                <el-button v-if="row.downloadAvailable" link type="primary" size="small" @click="download(row)">{{ $t('unidata.batchExport.download') }}</el-button>
                <el-button v-if="isActive(row.status)" link type="danger" size="small" @click="cancel(row)">{{ $t('unidata.batchExport.cancelAction') }}</el-button>
              </template>
              <el-button link type="primary" size="small" @click="openDetail(row)">{{ $t('unidata.batchExport.view') }}</el-button>
              <el-button link type="primary" size="small" :title="$t('unidata.batchExport.copySqlTitle')" @click="copyRowSql(row)">{{ $t('unidata.batchExport.copySql') }}</el-button>
              <template v-if="row.origin !== 'feishu'">
                <el-button link type="primary" size="small" :title="$t('unidata.batchExport.copyTaskTitle')" @click="copyToCreate(row)">{{ $t('unidata.batchExport.copyTask') }}</el-button>
                <el-button link type="primary" size="small" @click="apply(row)">{{ $t('unidata.batchExport.applySql') }}</el-button>
              </template>
            </template>
          </el-table-column>
        </el-table>
        <div v-if="activeTasks.length" class="batch-poll-hint">
          {{ $t('unidata.batchExport.pollHint', { n: activeTasks.length }) }}
        </div>
        <div class="batch-poll-hint">{{ $t('unidata.batchExport.feishuHint') }}</div>
        <el-empty v-if="!tasksLoading && !tasks.length" :description="$t('unidata.batchExport.emptyTasks')" :image-size="70" />
      </el-tab-pane>
    </el-tabs>
  </el-dialog>

  <!-- 任务详情弹窗：查看完整 SQL（列表列宽有限只能省略显示）与任务基础信息 -->
  <el-dialog v-model="detailVisible" :title="$t('unidata.batchExport.detailTitle')" width="60%" top="8vh" append-to-body>
    <template v-if="detailTask">
      <el-descriptions :column="2" size="small" border>
        <el-descriptions-item :label="$t('unidata.batchExport.detailTask')">#{{ detailTask.taskId }} {{ detailTask.taskName || $t('unidata.batchExport.defaultTaskName') }}</el-descriptions-item>
        <el-descriptions-item :label="$t('unidata.batchExport.detailStatus')">
          <el-tag size="small" :type="statusTagType(detailTask.status)">{{ statusLabel(detailTask.status) }}</el-tag>
        </el-descriptions-item>
        <el-descriptions-item :label="$t('unidata.batchExport.detailProgress')">{{ detailProgressText }}</el-descriptions-item>
        <el-descriptions-item :label="$t('unidata.batchExport.detailCreateTime')">{{ detailTask.createTime || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('unidata.batchExport.detailFinishTime')">{{ detailTask.finishTime || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('unidata.batchExport.detailFile')">{{ detailTask.downloadFilename || $t('unidata.batchExport.detailFilePending') }}</el-descriptions-item>
        <el-descriptions-item v-if="detailTask.errorMessage" :label="$t('unidata.batchExport.detailFailReason')" :span="2">
          {{ detailTask.errorMessage }}
        </el-descriptions-item>
      </el-descriptions>
      <div class="batch-detail-sql-head">
        <span>{{ $t('unidata.batchExport.detailSqlHead') }}</span>
        <el-button link type="primary" size="small" @click="copyDetailSql">{{ $t('unidata.batchExport.copyToClipboard') }}</el-button>
      </div>
      <pre class="batch-detail-sql">{{ detailTask.sql }}</pre>
    </template>
    <template #footer>
      <el-button @click="detailVisible = false">{{ $t('unidata.batchExport.close') }}</el-button>
      <el-button type="primary" @click="copyToCreate(detailTask)">{{ $t('unidata.batchExport.copyToCreate') }}</el-button>
    </template>
  </el-dialog>
</template>

<script setup name="BatchExportDialog">
import { ElMessage, ElMessageBox, ElNotification } from 'element-plus'
import { saveAs } from 'file-saver'
import { format } from 'sql-formatter'
import { useI18n } from 'vue-i18n'
import { cancelBatchExportTask, createBatchExportTask, downloadBatchExportTask, listMyExportTasks } from '@/api/unidata'
import { validateReadonlySql } from '@/utils/unidataSqlGuard'
import { applySqlVariables, extractSqlVariables, validateSqlTemplate } from '@/utils/unidataSqlVariables'
import { describeUnidataError } from '@/utils/unidataErrorTips'
import SqlAceEditor from './SqlAceEditor.vue'

const props = defineProps({
  modelValue: { type: Boolean, default: false },
  defaultSql: { type: String, default: '' },
  defaultVariableValues: { type: Object, default: () => ({}) },
  sourceCode: { type: String, default: '' },
  engine: { type: String, default: '' },
  // 页面手动指定的执行节点：导出期间固定用它（空则每批自动随机选择在线节点）
  agentCode: { type: String, default: '' },
  agentLabel: { type: String, default: '' },
})
const emit = defineEmits(['update:modelValue', 'apply', 'variables-change'])
const { t } = useI18n()

/* 状态映射：状态值是后端契约（不可翻译），仅展示文案走 i18n */
const STATUS_LABELS = {
  PENDING: 'unidata.batchExport.statusPending',
  COUNTING: 'unidata.batchExport.statusCounting',
  RUNNING: 'unidata.batchExport.statusRunning',
  COMPLETED: 'unidata.batchExport.statusCompleted',
  FAILED: 'unidata.batchExport.statusFailed',
  CANCELED: 'unidata.batchExport.statusCanceled',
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
const form = ref({ taskName: '', sql: '', format: 'csv', targetRows: 100000, truncateWhenOver: false })
const variableValues = ref({})
const variableNames = computed(() => extractSqlVariables(form.value.sql))
watch(variableValues, values => emit('variables-change', { ...values }), { deep: true })
const submitting = ref(false)
const tasks = ref([])
const tasksLoading = ref(false)
let pollTimer = null

const activeTasks = computed(() => tasks.value.filter(row => ['PENDING', 'COUNTING', 'RUNNING'].includes(row.status)))

function statusLabel(status) {
  return STATUS_LABELS[status] ? t(STATUS_LABELS[status]) : status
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

/* 生成本地时间戳默认名称，用户可直接修改；任务号仍负责区分同名任务。 */
function createDefaultTaskName() {
  const now = new Date()
  const pad = value => String(value).padStart(2, '0')
  return t('unidata.batchExport.defaultTaskTimestamp', {
    date: `${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`,
  })
}

/* 打开对话框：默认保留 SQL 模板并带入当前页变量值，切到指定页签并启动轮询。 */
function open(tab = 'create') {
  if (tab === 'create') {
    form.value.taskName = createDefaultTaskName()
    form.value.sql = props.defaultSql || ''
    variableValues.value = { ...(props.defaultVariableValues || {}) }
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
    // 详情弹窗打开期间轮询会整体替换行对象：按任务号重新取最新行，避免详情停留在旧快照
    if (detailVisible.value && detailTask.value) {
      detailTask.value = tasks.value.find(row => row.taskId === detailTask.value.taskId) || detailTask.value
    }
    tasks.value.forEach(row => {
      const before = previous.get(row.taskId)
      // 任务从进行中变为结束：弹通知（失败时给出转译后的结论+建议）
      if (before && isActive(before.status) && !isActive(row.status)) {
        if (row.status === 'COMPLETED') {
          ElNotification.success({ title: t('unidata.batchExport.notifyCompletedTitle', { id: row.taskId }), message: t('unidata.batchExport.notifyCompletedMsg', { n: row.fileRows }), duration: 8000 })
        } else if (row.status === 'FAILED') {
          const errorInfo = describeUnidataError(row.errorMessage)
          ElNotification.error({
            title: t('unidata.batchExport.notifyFailedTitle', { id: row.taskId }),
            message: errorInfo.advice ? t('unidata.batchExport.notifyFailedAdvice', { summary: errorInfo.summary, advice: errorInfo.advice }) : errorInfo.summary || t('unidata.batchExport.unknownReason'),
            duration: 12000,
          })
        }
      }
    })
  } catch (error) {
    // 静默失败：轮询场景不弹错误，任务列表打开时再提示
    if (!pollTimer) ElMessage.error(error?.message || t('unidata.batchExport.loadTasksFailed'))
  }
}

/* 批量导出仅面向 Unidata 网关家族，统一按 Spark 方言格式化 SQL。 */
function formatSql() {
  if (!form.value.sql.trim()) return ElMessage.warning(t('unidata.batchExport.formatNeedSql'))
  try {
    form.value.sql = format(form.value.sql, { language: 'spark', keywordCase: 'upper', tabWidth: 2, linesBetweenQueries: 2 })
  } catch (error) {
    ElMessage.error(t('unidata.batchExport.formatFailed', { reason: error?.message || t('unidata.batchExport.formatFailedUnknown') }))
  }
}

/* 变量输入框回车创建任务；中文输入法组合期不触发提交。 */
function onVariableEnter(event) {
  if (event?.isComposing || event?.keyCode === 229) return
  submit()
}

/* 创建任务前校验模板、变量与只读规则，再向后端提交完全替换后的 SQL。 */
function submit() {
  const templateSql = String(form.value.sql || '').trim()
  if (!templateSql) return ElMessage.warning(t('unidata.batchExport.needSql'))
  if (!props.sourceCode) return ElMessage.warning(t('unidata.batchExport.needSource'))
  const templateError = validateSqlTemplate(templateSql)
  if (templateError) return ElMessage.error(templateError)
  const missing = extractSqlVariables(templateSql).filter(name => !String(variableValues.value[name] ?? '').trim())
  if (missing.length) return ElMessage.warning(t('unidata.batchExport.needVariables', { names: missing.join('、') }))
  const sql = applySqlVariables(templateSql, variableValues.value)
  const sqlError = validateReadonlySql(sql)
  if (sqlError) return ElMessage.error(sqlError)
  const taskName = String(form.value.taskName || '').trim()
  if (taskName.length > 64) return ElMessage.warning(t('unidata.batchExport.taskNameTooLong'))

  submitting.value = true
  createBatchExportTask({
    taskName,
    sql,
    sourceCode: props.sourceCode,
    engine: props.engine || null,
    agentCode: props.agentCode || '',
    format: form.value.format,
    targetRows: form.value.targetRows,
    truncateWhenOver: form.value.truncateWhenOver,
  })
    .then(() => {
      ElMessage.success(t('unidata.batchExport.createSuccess'))
      activeTab.value = 'tasks'
      refreshTasks()
    })
    .catch(error => {
      // 全局 toast 已禁用（msg 可能是整段引擎堆栈）：只弹简要结论
      const brief = describeUnidataError(error?.message || '')
      ElMessage.warning(brief.summary || t('unidata.batchExport.createFailed'))
    })
    .finally(() => { submitting.value = false })
}

function cancel(row) {
  ElMessageBox.confirm(t('unidata.batchExport.cancelConfirm', { id: row.taskId }), t('unidata.batchExport.confirmTitle'), { type: 'warning' })
    .then(() => cancelBatchExportTask(row.taskId))
    .then(() => { ElMessage.success(t('unidata.batchExport.canceled')); refreshTasks() })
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
          let message = t('unidata.batchExport.downloadFailed')
          try { message = JSON.parse(text).msg || message } catch (ignore) { /* 非 JSON 错误体保持默认提示 */ }
          throw new Error(message)
        })
      }
      // 下载名优先用后端下发的 downloadFilename（自定义任务名_任务号_创建时间.zip）；
      // 兜底也带上任务名，避免旧后端接口未返回该字段时丢失自定义名称
      saveAs(blob, row.downloadFilename || (row.taskName ? `${row.taskName}_${row.taskId}.zip` : `${t('unidata.batchExport.downloadFileName', { taskId: row.taskId })}.zip`))
    })
    .catch(error => { ElMessage.error(error?.message || t('unidata.batchExport.downloadFailed')) })
}

/* 回填 SQL 到主编辑器。 */
function apply(row) {
  emit('apply', row.sql)
  visible.value = false
}

/* 任务详情弹窗状态：列表 SQL 列只显示省略号，详情里看完整语句与任务信息。 */
const detailVisible = ref(false)
const detailTask = ref(null)

function openDetail(row) {
  detailTask.value = row
  detailVisible.value = true
}

/* 详情进度文案：与列表进度列口径一致（统计中/运行中 x/y 行/完成 x 行 n 批）。 */
const detailProgressText = computed(() => {
  const row = detailTask.value
  if (!row) return ''
  if (row.status === 'COUNTING') return t('unidata.batchExport.progressCounting')
  if (row.status === 'RUNNING' && row.totalRows) return t('unidata.batchExport.progressRunning', { exported: row.exportedRows, total: row.totalRows, batchNo: row.batchNo, totalBatches: row.totalBatches })
  if (row.status === 'COMPLETED') return t('unidata.batchExport.progressDone', { rows: row.fileRows, batches: row.totalBatches })
  return t('unidata.batchExport.progressRowsOnly', { n: row.exportedRows || 0 })
})

/* 列表「复制 SQL」：把任务实际执行的最终语句复制到剪贴板（与查询历史的「复制」同口径）。 */
function copyRowSql(row) {
  navigator.clipboard
    .writeText(row.sql || '')
    .then(() => ElMessage.success(t('unidata.batchExport.copiedSql')))
    .catch(() => ElMessage.error(t('unidata.batchExport.copyFailedRetry')))
}

/* 详情 SQL 复制到剪贴板（与查询页右键复制同一套 clipboard API）。 */
function copyDetailSql() {
  navigator.clipboard
    .writeText(detailTask.value?.sql || '')
    .then(() => ElMessage.success(t('unidata.batchExport.copiedSql')))
    .catch(() => ElMessage.error(t('unidata.batchExport.copyFailed')))
}

/* 复制任务：把该任务的 SQL 与目标行数填入「发起导出」页签（任务名重新生成时间戳默认名），
   用户可调整后创建新任务——任务里存的是变量替换后的最终 SQL，因此一般无需再填变量。 */
function copyToCreate(row) {
  if (!row) return
  activeTab.value = 'create'
  detailVisible.value = false
  form.value.taskName = createDefaultTaskName()
  form.value.sql = row.sql || ''
  if (row.targetRows) form.value.targetRows = row.targetRows
  ElMessage.success(t('unidata.batchExport.copiedToCreate'))
}

onBeforeUnmount(stopPolling)
</script>

<style scoped>
.batch-sql-editor { width: 100%; min-width: 0; }
.batch-vars { display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 8px; width: 100%; }
.batch-vars .batch-note { grid-column: 1 / -1; margin-left: 0; }
.batch-var-input { width: 100%; }
.batch-note { margin-left: 10px; color: var(--el-text-color-placeholder); font-size: 12px; }
.batch-engine { color: var(--el-text-color-primary); font-size: 13px; }
.batch-warning { color: var(--el-color-warning); font-size: 12px; line-height: 1.8; }
.batch-footer { display: flex; justify-content: flex-end; gap: 8px; }
.batch-poll-hint { margin-top: 8px; color: var(--el-text-color-placeholder); font-size: 12px; }
.origin-tag { margin-right: 4px; }
.batch-detail-sql-head { display: flex; align-items: center; justify-content: space-between; margin: 12px 0 6px; color: var(--el-text-color-secondary); font-size: 12px; }
.batch-detail-sql {
  margin: 0;
  max-height: 44vh;
  overflow: auto;
  padding: 10px 12px;
  background: var(--el-fill-color-light);
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 4px;
  font-family: Consolas, Monaco, monospace;
  font-size: 13px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-all;
}
</style>
