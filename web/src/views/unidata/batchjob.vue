<template>
  <div class="app-container batchjob-page">
    <!-- 上半区：创建导数作业（SQL 模板 × 变量矩阵，提交后后台串行执行） -->
    <el-card shadow="never" class="create-card">
      <template #header>
        <div class="card-head">
          <span>创建导数作业</span>
          <span class="card-head-hint">
            例：万宁惠康 6 类数据 × 2 商家 × 12 个月 = 一次提交 144 个执行实例，跑完来看结果即可
          </span>
        </div>
      </template>

      <el-form label-width="92px" size="default">
        <el-row :gutter="16">
          <el-col :span="6">
            <el-form-item label="作业名称" required>
              <el-input v-model="form.jobName" maxlength="64" placeholder="如：万宁惠康2025审计导数" />
            </el-form-item>
          </el-col>
          <el-col :span="5">
            <el-form-item label="数据源" required>
              <el-select v-model="form.sourceCode" style="width: 100%" @change="onSourceChange">
                <el-option v-for="s in gatewaySources" :key="s.code" :label="s.name" :value="s.code" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="4">
            <el-form-item label="引擎">
              <el-select v-model="form.engine" clearable placeholder="数据源默认" style="width: 100%">
                <el-option label="kyuubi" value="kyuubi" />
                <el-option label="starrocks" value="starrocks" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col v-if="currentSource?.useAgentProxy" :span="5">
            <el-form-item label="执行节点">
              <el-select v-model="form.agentCode" clearable placeholder="自动选择在线节点" style="width: 100%">
                <el-option v-for="n in gridNodes" :key="n.agentCode" :label="n.hostname || n.agentCode" :value="n.agentCode" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="4">
            <el-form-item label="存放位置">
              <el-radio-group v-model="form.channel">
                <el-radio-button value="local">本地下载</el-radio-button>
                <el-radio-button value="sftp">SFTP</el-radio-button>
              </el-radio-group>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row v-if="form.channel === 'sftp'" :gutter="16">
          <el-col :span="7">
            <el-form-item label="存储配置" required>
              <el-select v-model="form.storageConfigId" placeholder="在「数据存储配置」页维护" style="width: 100%">
                <el-option v-for="c in sftpOptions" :key="c.configId" :label="`${c.storageName}（${c.host}）`" :value="c.configId" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="9">
            <el-form-item label="目标子目录">
              <el-input v-model="form.remoteDir" maxlength="256" placeholder="相对基础目录，可含变量，如 audit/${mid}/2025" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item label="文件名模板">
              <el-input v-model="form.fileNameTpl" maxlength="128" placeholder="空=自动命名，如 ${template}_${mid}_${month}" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row v-else :gutter="16">
          <el-col :span="12">
            <el-form-item label="文件名模板">
              <el-input v-model="form.fileNameTpl" maxlength="128" placeholder="空=自动命名，如 ${template}_${mid}_${month}" />
            </el-form-item>
          </el-col>
        </el-row>

        <!-- SQL 模板：一类数据一条，名称用于文件名/分组 -->
        <div class="section-title">
          SQL 模板（每条 = 一类数据，SQL 中用 ${变量名} 占位）
          <el-button link type="primary" icon="Plus" @click="addTemplate">添加模板</el-button>
        </div>
        <div v-for="(tpl, index) in form.templates" :key="index" class="template-row">
          <div class="template-head">
            <el-input v-model="tpl.name" placeholder="模板名称（如 销售）" maxlength="64" style="width: 220px" />
            <el-button link type="danger" icon="Delete" :disabled="form.templates.length <= 1" @click="form.templates.splice(index, 1)">
              删除
            </el-button>
          </div>
          <SqlAceEditor v-model="tpl.sql" height="140px" placeholder="SELECT ... WHERE merchant_id = '${mid}' AND dt LIKE '${month}%'" />
        </div>

        <!-- 迭代变量：按值 / 数值范围 / 日期范围 -->
        <div class="section-title">
          迭代变量（实例数 = 模板数 × 各变量取值数的笛卡尔积）
          <el-button link type="primary" icon="Plus" @click="addVariable">添加变量</el-button>
        </div>
        <div v-for="(v, index) in form.variables" :key="index" class="variable-row">
          <el-input v-model="v.name" placeholder="变量名" style="width: 120px" maxlength="32" />
          <el-select v-model="v.kind" style="width: 120px">
            <el-option label="按值遍历" value="list" />
            <el-option label="数值范围" value="number" />
            <el-option label="日期范围" value="date" />
          </el-select>
          <el-input
            v-if="v.kind === 'list'"
            v-model="v.valuesText"
            placeholder="每行一个值，如商家编码"
            type="textarea"
            :autosize="{ minRows: 1, maxRows: 4 }"
            style="width: 260px"
          />
          <template v-if="v.kind === 'number'">
            <el-input v-model="v.start" placeholder="起" style="width: 100px" />
            <el-input v-model="v.end" placeholder="止" style="width: 100px" />
            <el-input-number v-model="v.step" :min="1" controls-position="right" style="width: 110px" />
            <span class="variable-hint">步长</span>
          </template>
          <template v-if="v.kind === 'date'">
            <el-input v-model="v.start" placeholder="2025-01" style="width: 110px" />
            <el-input v-model="v.end" placeholder="2025-12" style="width: 110px" />
            <el-input-number v-model="v.step" :min="1" controls-position="right" style="width: 100px" />
            <el-select v-model="v.unit" style="width: 90px">
              <el-option label="天" value="day" />
              <el-option label="周" value="week" />
              <el-option label="月" value="month" />
              <el-option label="年" value="year" />
            </el-select>
            <el-input v-model="v.fmt" placeholder="格式 yyyy-MM" style="width: 130px" />
          </template>
          <el-button link type="danger" icon="Delete" :disabled="form.variables.length <= 1" @click="form.variables.splice(index, 1)">
            删除
          </el-button>
        </div>
        <div class="variable-hint">
          日期起止支持 yyyy、yyyy-MM、yyyy-MM-dd；格式 token：yyyy 年、MM 月、dd 日（如 yyyyMMdd、yyyy-MM-dd）
        </div>

        <div class="submit-bar">
          <el-button :loading="previewing" @click="onPreview">预览实例数</el-button>
          <span v-if="previewText" class="preview-text">{{ previewText }}</span>
          <el-button type="primary" :loading="submitting" icon="Promotion" @click="onSubmit">提交导数作业</el-button>
        </div>
      </el-form>
    </el-card>

    <!-- 下半区：我的作业列表（进行中自动轮询） -->
    <el-card shadow="never" class="list-card">
      <template #header>
        <div class="card-head">
          <span>我的导数作业</span>
          <span class="card-head-hint">
            {{ activeJobs.length ? `${activeJobs.length} 个作业进行中，每 5 秒自动刷新` : '串行执行：单实例失败不中断，可一键重试失败实例' }}
          </span>
          <el-button link type="primary" icon="Refresh" @click="loadJobs">刷新</el-button>
        </div>
      </template>
      <el-table v-loading="jobsLoading" :data="jobs" row-key="jobId" @expand-change="onExpand">
        <el-table-column type="expand">
          <template #default="{ row }">
            <div class="item-panel">
              <div class="item-toolbar">
                <el-radio-group v-model="itemFilters[row.jobId]" size="small" @change="() => loadItems(row.jobId)">
                  <el-radio-button :value="''">全部</el-radio-button>
                  <el-radio-button value="FAILED">仅失败</el-radio-button>
                  <el-radio-button value="SUCCESS">仅成功</el-radio-button>
                </el-radio-group>
              </div>
              <el-table v-loading="itemLoading[row.jobId]" :data="items[row.jobId] || []" size="small" max-height="320">
                <el-table-column label="#" prop="seq" width="60" />
                <el-table-column label="模板" prop="templateName" min-width="110" show-overflow-tooltip />
                <el-table-column label="变量值" min-width="150" show-overflow-tooltip>
                  <template #default="{ row: item }">{{ variablesText(item.variables) }}</template>
                </el-table-column>
                <el-table-column label="文件" prop="fileName" min-width="180" show-overflow-tooltip />
                <el-table-column label="状态" width="90">
                  <template #default="{ row: item }">
                    <el-tag size="small" :type="itemStatusTag(item.status)">{{ itemStatusLabel(item.status) }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="行数" prop="exportedRows" width="90" />
                <el-table-column label="投递路径 / 错误" min-width="220" show-overflow-tooltip>
                  <template #default="{ row: item }">
                    <span v-if="item.status === 'FAILED'" class="text-danger">{{ item.errorMessage || '-' }}</span>
                    <span v-else>{{ item.remotePath || '-' }}</span>
                  </template>
                </el-table-column>
              </el-table>
            </div>
          </template>
        </el-table-column>
        <el-table-column label="作业" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">#{{ row.jobId }} {{ row.jobName }}</template>
        </el-table-column>
        <el-table-column label="状态" width="100">
          <template #default="{ row }">
            <el-tag :type="jobStatusTag(row.status)">{{ jobStatusLabel(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="进度" min-width="150">
          <template #default="{ row }">
            <span class="progress-ok">{{ row.successItems }}</span> /
            <span class="progress-bad">{{ row.failedItems }}</span> / {{ row.totalItems }}
          </template>
        </el-table-column>
        <el-table-column label="渠道" width="80">
          <template #default="{ row }">{{ row.channel === 'sftp' ? 'SFTP' : '本地' }}</template>
        </el-table-column>
        <el-table-column label="创建时间" prop="createTime" width="160" />
        <el-table-column label="说明 / 错误" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="row.errorMessage" class="text-danger">{{ row.errorMessage }}</span>
            <span v-else class="text-muted">-</span>
          </template>
        </el-table-column>
        <el-table-column label="操作" width="200" fixed="right">
          <template #default="{ row }">
            <el-button v-if="isActiveJob(row.status)" link type="danger" @click="onCancel(row)">取消</el-button>
            <el-button
              v-if="!isActiveJob(row.status) && row.failedItems > 0"
              link
              type="primary"
              @click="onRetry(row)"
            >
              重试失败
            </el-button>
            <el-button
              v-if="row.channel === 'local' && row.zipAvailable"
              link
              type="primary"
              icon="Download"
              @click="onDownload(row)"
            >
              下载
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!jobsLoading && !jobs.length" description="暂无导数作业" :image-size="70" />
    </el-card>
  </div>
</template>

<script setup name="UnidataBatchJob">
import { computed, getCurrentInstance, onBeforeUnmount, reactive, ref } from 'vue'
import { saveAs } from 'file-saver'
import { listDatasourceOptions, listGridNodes } from '@/api/unidata'
import { listStorageOptions } from '@/api/storage'
import {
  cancelBatchJob,
  createBatchJob,
  downloadBatchJob,
  listBatchJobItems,
  listMyBatchJobs,
  previewBatchJob,
  retryBatchJob,
} from '@/api/unidata/job'
import SqlAceEditor from './components/SqlAceEditor.vue'

const { proxy } = getCurrentInstance()

const JOB_STATUS = {
  PENDING: ['排队中', 'info'],
  RUNNING: ['执行中', 'primary'],
  COMPLETED: ['已完成', 'success'],
  PARTIAL: ['部分失败', 'warning'],
  FAILED: ['失败', 'danger'],
  CANCELED: ['已取消', 'info'],
}
const ITEM_STATUS = {
  PENDING: ['待执行', 'info'],
  RUNNING: ['执行中', 'primary'],
  SUCCESS: ['成功', 'success'],
  FAILED: ['失败', 'danger'],
}

const sources = ref([])
const gridNodes = ref([])
const sftpOptions = ref([])
const submitting = ref(false)
const previewing = ref(false)
const previewText = ref('')

const form = reactive({
  jobName: '',
  sourceCode: '',
  engine: '',
  agentCode: '',
  channel: 'local',
  storageConfigId: '',
  remoteDir: '',
  fileNameTpl: '',
  templates: [{ name: '销售', sql: '' }],
  variables: [createVariable()],
})

const jobs = ref([])
const jobsLoading = ref(false)
const items = reactive({})
const itemLoading = reactive({})
const itemFilters = reactive({})
let pollTimer = null

/* 导数仅支持 Unidata 网关家族（服务端直连 + 执行节点代理） */
const gatewaySources = computed(() => sources.value.filter(s => ['unidata', 'unidata_grid'].includes(s.sourceType)))
const currentSource = computed(() => sources.value.find(s => s.code === form.sourceCode))
const activeJobs = computed(() => jobs.value.filter(j => isActiveJob(j.status)))

function isActiveJob(status) {
  return ['PENDING', 'RUNNING'].includes(status)
}
function jobStatusLabel(status) {
  return JOB_STATUS[status]?.[0] || status
}
function jobStatusTag(status) {
  return JOB_STATUS[status]?.[1] || 'info'
}
function itemStatusLabel(status) {
  return ITEM_STATUS[status]?.[0] || status
}
function itemStatusTag(status) {
  return ITEM_STATUS[status]?.[1] || 'info'
}

function createVariable() {
  return { name: 'mid', kind: 'list', valuesText: '', start: '', end: '', step: 1, unit: 'month', fmt: '' }
}
function addTemplate() {
  form.templates.push({ name: '', sql: '' })
}
function addVariable() {
  form.variables.push(createVariable())
}

function variablesText(vars) {
  return Object.entries(vars || {}).map(([k, v]) => `${k}=${v}`).join('，')
}

function onSourceChange() {
  form.agentCode = ''
  if (currentSource.value?.useAgentProxy && !gridNodes.value.length) {
    listGridNodes()
      .then(response => (gridNodes.value = response.data || []))
      .catch(() => {})
  }
}

/* 变量行 -> 后端契约：list 型把多行文本拆成 values 数组 */
function buildVariables() {
  return form.variables.map(v => ({
    name: v.name.trim(),
    kind: v.kind,
    values: v.kind === 'list' ? v.valuesText.split('\n').map(s => s.trim()).filter(Boolean) : [],
    start: String(v.start || '').trim(),
    end: String(v.end || '').trim(),
    step: Number(v.step) || 1,
    unit: v.unit,
    fmt: v.fmt.trim(),
  }))
}

function validateForm() {
  if (!form.jobName.trim()) return '请填写作业名称'
  if (!form.sourceCode) return '请选择数据源'
  if (!form.templates.length) return '至少一条 SQL 模板'
  const names = new Set()
  for (const tpl of form.templates) {
    if (!tpl.name.trim()) return 'SQL 模板名称不能为空'
    if (names.has(tpl.name.trim())) return `模板名称重复：${tpl.name.trim()}`
    names.add(tpl.name.trim())
    if (!tpl.sql.trim()) return `模板「${tpl.name.trim()}」未填写 SQL`
  }
  for (const v of form.variables) {
    if (!v.name.trim()) return '变量名不能为空'
    if (v.kind === 'list' && !v.valuesText.trim()) return `变量 ${v.name} 未填写取值`
    if (v.kind !== 'list' && (!String(v.start).trim() || !String(v.end).trim())) return `变量 ${v.name} 需填写起止值`
  }
  if (form.channel === 'sftp' && !form.storageConfigId) return 'SFTP 渠道请选择数据存储配置'
  return ''
}

/* 提交前的全部模板 + 目录/文件名占位符自动补变量提示 */
function onPreview() {
  const message = validateForm()
  if (message) return proxy.$modal.msgWarning(message)
  previewing.value = true
  previewBatchJob({ templateCount: form.templates.length, variables: buildVariables() })
    .then(response => {
      const data = response.data || {}
      previewText.value = `将执行 ${data.totalItems} 次：${Object.entries(data.perVariable || {})
        .map(([k, v]) => `${k}×${v}`)
        .join(' × ')} × ${form.templates.length} 类数据`
    })
    .catch(error => proxy.$modal.msgError(error?.message || '预览失败'))
    .finally(() => (previewing.value = false))
}

function onSubmit() {
  const message = validateForm()
  if (message) return proxy.$modal.msgWarning(message)
  proxy.$modal
    .confirm('确认提交导数作业？后台将按顺序串行执行全部实例（可能需要数小时）。')
    .then(async () => {
      submitting.value = true
      try {
        const response = await createBatchJob({
          jobName: form.jobName.trim(),
          sourceCode: form.sourceCode,
          engine: form.engine || undefined,
          agentCode: form.agentCode,
          channel: form.channel,
          storageConfigId: form.storageConfigId,
          remoteDir: form.remoteDir.trim(),
          fileNameTpl: form.fileNameTpl.trim(),
          templates: form.templates.map(t => ({ name: t.name.trim(), sql: t.sql })),
          variables: buildVariables(),
        })
        const data = response.data || {}
        proxy.$modal.msgSuccess(`作业已创建（${data.totalItems} 个实例），排队执行中`)
        loadJobs()
      } catch (error) {
        proxy.$modal.msgError(error?.message || '创建失败')
      } finally {
        submitting.value = false
      }
    })
    .catch(() => {})
}

function loadJobs() {
  jobsLoading.value = true
  listMyBatchJobs()
    .then(response => {
      jobs.value = response.data || []
      syncPolling()
      // 已展开作业随列表刷新同步实例
      Object.keys(items).forEach(jobId => loadItems(jobId))
    })
    .catch(error => proxy.$modal.msgError(error?.message || '加载作业列表失败'))
    .finally(() => (jobsLoading.value = false))
}

function syncPolling() {
  const shouldPoll = activeJobs.value.length > 0
  if (shouldPoll && !pollTimer) {
    pollTimer = setInterval(() => listMyBatchJobs().then(r => (jobs.value = r.data || [])).catch(() => {}), 5000)
  } else if (!shouldPoll && pollTimer) {
    clearInterval(pollTimer)
    pollTimer = null
  }
}

function onExpand(row, expandedRows) {
  if (expandedRows.some(r => r.jobId === row.jobId)) loadItems(row.jobId)
}

function loadItems(jobId) {
  itemLoading[jobId] = true
  listBatchJobItems(jobId, { status: itemFilters[jobId] || '' })
    .then(response => (items[jobId] = response.data || []))
    .catch(error => proxy.$modal.msgError(error?.message || '加载实例明细失败'))
    .finally(() => (itemLoading[jobId] = false))
}

function onCancel(row) {
  proxy.$modal
    .confirm(`取消作业「${row.jobName}」？已完成实例保留，剩余实例不再执行。`)
    .then(async () => {
      await cancelBatchJob(row.jobId)
      proxy.$modal.msgSuccess('已请求取消')
      loadJobs()
    })
    .catch(() => {})
}

function onRetry(row) {
  proxy.$modal
    .confirm(`重试作业「${row.jobName}」的 ${row.failedItems} 个失败实例？成功实例将跳过。`)
    .then(async () => {
      await retryBatchJob(row.jobId)
      proxy.$modal.msgSuccess('已重新调度失败实例')
      loadJobs()
    })
    .catch(() => {})
}

async function onDownload(row) {
  try {
    const blob = await downloadBatchJob(row.jobId)
    saveAs(new Blob([blob]), row.downloadFilename || `大数据导数_${row.jobId}.zip`)
  } catch (error) {
    proxy.$modal.msgError(error?.message || '下载失败')
  }
}

onBeforeUnmount(() => pollTimer && clearInterval(pollTimer))

/* 初始化：数据源下拉 + 存储配置下拉 + 作业列表 */
listDatasourceOptions().then(r => {
  sources.value = r.data || []
  if (!form.sourceCode && gatewaySources.value.length) {
    form.sourceCode = gatewaySources.value[0].code
    onSourceChange()
  }
}).catch(() => {})
listStorageOptions('sftp').then(r => (sftpOptions.value = r.data || [])).catch(() => {})
form.jobName = `大数据导数_${new Date().toISOString().slice(0, 10).replaceAll('-', '')}`
loadJobs()
</script>

<style scoped>
.batchjob-page { display: flex; flex-direction: column; gap: 12px; }
.card-head { display: flex; align-items: center; gap: 12px; }
.card-head-hint { color: var(--el-text-color-placeholder); font-size: 12px; }
.card-head .el-button { margin-left: auto; }

.section-title {
  display: flex;
  align-items: center;
  gap: 12px;
  margin: 8px 0 8px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}
.template-row { margin-bottom: 10px; }
.template-head { display: flex; align-items: center; gap: 10px; margin-bottom: 4px; }
.variable-row { display: flex; align-items: flex-start; gap: 8px; margin-bottom: 8px; flex-wrap: wrap; }
.variable-hint { color: var(--el-text-color-placeholder); font-size: 12px; }

.submit-bar { display: flex; align-items: center; gap: 14px; margin-top: 10px; }
.preview-text { color: var(--el-color-primary); font-size: 13px; }

.item-panel { padding: 4px 12px; }
.item-toolbar { margin-bottom: 6px; }
.progress-ok { color: var(--el-color-success); font-weight: 600; }
.progress-bad { color: var(--el-color-danger); font-weight: 600; }
.text-danger { color: var(--el-color-danger); }
.text-muted { color: var(--el-text-color-placeholder); }
</style>
