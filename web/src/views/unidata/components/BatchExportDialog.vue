<template>
  <el-dialog v-model="visible" title="大批量导出（>1 万行）" width="75%" top="7vh" append-to-body @open="onOpen" @close="onClose">
    <el-tabs v-model="activeTab">
      <!-- 视图一：发起 -->
      <el-tab-pane label="发起导出" name="create">
        <el-form label-width="86px">
          <el-form-item label="任务名称">
            <el-input
              v-model="form.taskName"
              maxlength="64"
              show-word-limit
              placeholder="默认自动生成，可自定义；任务列表和下载 ZIP 均使用此名称"
            />
          </el-form-item>
          <el-form-item label="SQL" required>
            <SqlAceEditor
              v-model="form.sql"
              height="24vh"
              :show-save="false"
              placeholder="输入单条只读 SQL；支持 ${变量名}，建议带分区（dt）条件——每批都会重新执行基础查询"
              class="batch-sql-editor"
              @format="formatSql"
              @execute="submit"
            />
          </el-form-item>
          <el-form-item v-if="variableNames.length" label="SQL 变量">
            <div class="batch-vars">
              <span class="batch-note">识别到 {{ variableNames.length }} 个变量，填写后创建导出任务</span>
              <el-input
                v-for="name in variableNames"
                :key="name"
                v-model="variableValues[name]"
                size="small"
                class="batch-var-input"
                :placeholder="`请输入 ${name} 的值`"
                @keydown.enter="onVariableEnter"
              >
                <template #prepend>{{ name }}</template>
              </el-input>
            </div>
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
            <el-input-number v-model="form.targetRows" :min="10000" :max="100000000" :step="10000" style="width: 160px" />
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
        <el-table v-loading="tasksLoading" :data="tasks" size="small" border max-height="56vh">
          <el-table-column prop="taskId" label="任务" width="70" />
          <el-table-column label="任务名称" min-width="150" show-overflow-tooltip>
            <template #default="{ row }">
              <el-tag v-if="row.origin === 'feishu'" size="small" type="warning" effect="plain" class="origin-tag">飞书</el-tag>
              {{ row.taskName || '大数据导出' }}
            </template>
          </el-table-column>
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
          <el-table-column label="操作" width="310" fixed="right">
            <template #default="{ row }">
              <template v-if="row.origin !== 'feishu'">
                <el-button v-if="row.downloadAvailable" link type="primary" size="small" @click="download(row)">下载</el-button>
                <el-button v-if="isActive(row.status)" link type="danger" size="small" @click="cancel(row)">取消</el-button>
              </template>
              <el-button link type="primary" size="small" @click="openDetail(row)">查看</el-button>
              <el-button link type="primary" size="small" title="把本任务实际执行的最终 SQL 复制到剪贴板" @click="copyRowSql(row)">复制 SQL</el-button>
              <template v-if="row.origin !== 'feishu'">
                <el-button link type="primary" size="small" title="把本任务的 SQL 与目标行数填入「发起导出」页签，改完即可创建新任务" @click="copyToCreate(row)">复制任务</el-button>
                <el-button link type="primary" size="small" @click="apply(row)">回填 SQL</el-button>
              </template>
            </template>
          </el-table-column>
        </el-table>
        <div v-if="activeTasks.length" class="batch-poll-hint">
          {{ activeTasks.length }} 个任务进行中，本窗口打开期间每 5 秒自动刷新进度，完成后可直接下载
        </div>
        <div class="batch-poll-hint">「飞书」标记为话题 @机器人 统计发起的任务（供核对执行记录），此处只读；下载与取消请在飞书话题内操作或联系发起人。</div>
        <el-empty v-if="!tasksLoading && !tasks.length" description="暂无导出任务" :image-size="70" />
      </el-tab-pane>
    </el-tabs>
  </el-dialog>

  <!-- 任务详情弹窗：查看完整 SQL（列表列宽有限只能省略显示）与任务基础信息 -->
  <el-dialog v-model="detailVisible" title="导出任务详情" width="60%" top="8vh" append-to-body>
    <template v-if="detailTask">
      <el-descriptions :column="2" size="small" border>
        <el-descriptions-item label="任务">#{{ detailTask.taskId }} {{ detailTask.taskName || '大数据导出' }}</el-descriptions-item>
        <el-descriptions-item label="状态">
          <el-tag size="small" :type="statusTagType(detailTask.status)">{{ statusLabel(detailTask.status) }}</el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="进度">{{ detailProgressText }}</el-descriptions-item>
        <el-descriptions-item label="创建时间">{{ detailTask.createTime || '-' }}</el-descriptions-item>
        <el-descriptions-item label="结束时间">{{ detailTask.finishTime || '-' }}</el-descriptions-item>
        <el-descriptions-item label="下载文件">{{ detailTask.downloadFilename || '（完成后可下载）' }}</el-descriptions-item>
        <el-descriptions-item v-if="detailTask.errorMessage" label="失败/取消原因" :span="2">
          {{ detailTask.errorMessage }}
        </el-descriptions-item>
      </el-descriptions>
      <div class="batch-detail-sql-head">
        <span>完整 SQL（任务实际执行的最终语句，变量已替换）</span>
        <el-button link type="primary" size="small" @click="copyDetailSql">复制到剪贴板</el-button>
      </div>
      <pre class="batch-detail-sql">{{ detailTask.sql }}</pre>
    </template>
    <template #footer>
      <el-button @click="detailVisible = false">关闭</el-button>
      <el-button type="primary" @click="copyToCreate(detailTask)">复制到发起导出</el-button>
    </template>
  </el-dialog>
</template>

<script setup name="BatchExportDialog">
import { ElMessage, ElMessageBox, ElNotification } from 'element-plus'
import { saveAs } from 'file-saver'
import { format } from 'sql-formatter'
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

/* 生成本地时间戳默认名称，用户可直接修改；任务号仍负责区分同名任务。 */
function createDefaultTaskName() {
  const now = new Date()
  const pad = value => String(value).padStart(2, '0')
  return `大数据导出_${now.getFullYear()}${pad(now.getMonth() + 1)}${pad(now.getDate())}_${pad(now.getHours())}${pad(now.getMinutes())}${pad(now.getSeconds())}`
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

/* 批量导出仅面向 Unidata 网关家族，统一按 Spark 方言格式化 SQL。 */
function formatSql() {
  if (!form.value.sql.trim()) return ElMessage.warning('请输入 SQL')
  try {
    form.value.sql = format(form.value.sql, { language: 'spark', keywordCase: 'upper', tabWidth: 2, linesBetweenQueries: 2 })
  } catch (error) {
    ElMessage.error(`格式化失败：${error?.message || '语法无法解析'}`)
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
  if (!templateSql) return ElMessage.warning('请输入 SQL')
  if (!props.sourceCode) return ElMessage.warning('请先在页面顶部选择数据源')
  const templateError = validateSqlTemplate(templateSql)
  if (templateError) return ElMessage.error(templateError)
  const missing = extractSqlVariables(templateSql).filter(name => !String(variableValues.value[name] ?? '').trim())
  if (missing.length) return ElMessage.warning(`请先填写变量：${missing.join('、')}`)
  const sql = applySqlVariables(templateSql, variableValues.value)
  const sqlError = validateReadonlySql(sql)
  if (sqlError) return ElMessage.error(sqlError)
  const taskName = String(form.value.taskName || '').trim()
  if (taskName.length > 64) return ElMessage.warning('任务名称最多 64 个字符')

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
      // 下载名优先用后端下发的 downloadFilename（自定义任务名_任务号_创建时间.zip）；
      // 兜底也带上任务名，避免旧后端接口未返回该字段时丢失自定义名称
      saveAs(blob, row.downloadFilename || (row.taskName ? `${row.taskName}_${row.taskId}.zip` : `大数据导出_${row.taskId}.zip`))
    })
    .catch(error => { ElMessage.error(error?.message || '下载失败') })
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
  if (row.status === 'COUNTING') return '统计总行数中'
  if (row.status === 'RUNNING' && row.totalRows) return `${row.exportedRows} / ${row.totalRows} 行 · 第 ${row.batchNo}/${row.totalBatches} 批`
  if (row.status === 'COMPLETED') return `${row.fileRows} 行 · ${row.totalBatches} 批`
  return `${row.exportedRows || 0} 行`
})

/* 列表「复制 SQL」：把任务实际执行的最终语句复制到剪贴板（与查询历史的「复制」同口径）。 */
function copyRowSql(row) {
  navigator.clipboard
    .writeText(row.sql || '')
    .then(() => ElMessage.success('已复制 SQL'))
    .catch(() => ElMessage.error('复制失败，可在「查看」详情里再试'))
}

/* 详情 SQL 复制到剪贴板（与查询页右键复制同一套 clipboard API）。 */
function copyDetailSql() {
  navigator.clipboard
    .writeText(detailTask.value?.sql || '')
    .then(() => ElMessage.success('已复制 SQL'))
    .catch(() => ElMessage.error('复制失败'))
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
  ElMessage.success('已复制到「发起导出」，确认 SQL 与目标行数后即可创建新任务')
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
