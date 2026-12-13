<template>
  <div class="app-container batchjob-page">
    <!-- 上半区：创建导数作业（SQL 模板 × 变量矩阵，提交后后台串行执行） -->
    <el-card shadow="never" class="create-card">
      <template #header>
        <div class="card-head">
          <span>{{ $t('unidata.batchjob.title') }}</span>
          <span class="card-head-hint">
            {{ $t('unidata.batchjob.headHint') }}
          </span>
        </div>
      </template>

      <el-form label-width="92px" size="default">
        <el-row :gutter="16">
          <el-col :span="6">
            <el-form-item :label="$t('unidata.batchjob.jobName')" required>
              <el-input v-model="form.jobName" maxlength="64" :placeholder="$t('unidata.batchjob.jobNamePlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="5">
            <el-form-item :label="$t('unidata.batchjob.source')" required>
              <el-select v-model="form.sourceCode" style="width: 100%" @change="onSourceChange">
                <el-option v-for="s in gatewaySources" :key="s.code" :label="s.name" :value="s.code" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="4">
            <el-form-item :label="$t('unidata.batchjob.engine')">
              <el-select v-model="form.engine" clearable :placeholder="$t('unidata.batchjob.engineDefault')" style="width: 100%">
                <el-option label="kyuubi" value="kyuubi" />
                <el-option label="starrocks" value="starrocks" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col v-if="currentSource?.useAgentProxy" :span="5">
            <el-form-item :label="$t('unidata.batchjob.agent')">
              <el-select v-model="form.agentCode" clearable :placeholder="$t('unidata.batchjob.agentAutoPlaceholder')" style="width: 100%">
                <el-option v-for="n in gridNodes" :key="n.agentCode" :label="n.hostname || n.agentCode" :value="n.agentCode" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="4">
            <el-form-item :label="$t('unidata.batchjob.channel')">
              <el-radio-group v-model="form.channel">
                <el-radio-button value="local">{{ $t('unidata.batchjob.channelLocal') }}</el-radio-button>
                <el-radio-button value="sftp">SFTP</el-radio-button>
              </el-radio-group>
            </el-form-item>
          </el-col>
        </el-row>

        <el-row v-if="form.channel === 'sftp'" :gutter="16">
          <el-col :span="7">
            <el-form-item :label="$t('unidata.batchjob.storageConfig')" required>
              <el-select v-model="form.storageConfigId" :placeholder="$t('unidata.batchjob.storageConfigPlaceholder')" style="width: 100%">
                <el-option v-for="c in sftpOptions" :key="c.configId" :label="`${c.storageName}（${c.host}）`" :value="c.configId" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="9">
            <el-form-item :label="$t('unidata.batchjob.remoteDir')">
              <el-input v-model="form.remoteDir" maxlength="256" :placeholder="$t('unidata.batchjob.remoteDirPlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="8">
            <el-form-item :label="$t('unidata.batchjob.fileNameTpl')">
              <el-input v-model="form.fileNameTpl" maxlength="128" :placeholder="$t('unidata.batchjob.fileNameTplPlaceholder')" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row v-else :gutter="16">
          <el-col :span="12">
            <el-form-item :label="$t('unidata.batchjob.fileNameTpl')">
              <el-input v-model="form.fileNameTpl" maxlength="128" :placeholder="$t('unidata.batchjob.fileNameTplPlaceholder')" />
            </el-form-item>
          </el-col>
        </el-row>

        <!-- SQL 模板：一类数据一条，名称用于文件名/分组 -->
        <div class="section-title">
          {{ $t('unidata.batchjob.sqlSectionTitle') }}
          <el-button link type="primary" icon="Plus" @click="addTemplate">{{ $t('unidata.batchjob.addTemplate') }}</el-button>
        </div>
        <div v-for="(tpl, index) in form.templates" :key="index" class="template-row">
          <div class="template-head">
            <el-input v-model="tpl.name" :placeholder="$t('unidata.batchjob.templateNamePlaceholder')" maxlength="64" style="width: 220px" />
            <el-button link type="danger" icon="Delete" :disabled="form.templates.length <= 1" @click="form.templates.splice(index, 1)">
              {{ $t('unidata.batchjob.delete') }}
            </el-button>
          </div>
          <SqlAceEditor v-model="tpl.sql" height="140px" placeholder="SELECT ... WHERE merchant_id = '${mid}' AND dt LIKE '${month}%'" />
        </div>

        <!-- 迭代变量：按值 / 数值范围 / 日期范围 -->
        <div class="section-title">
          {{ $t('unidata.batchjob.variableSectionTitle') }}
          <el-button link type="primary" icon="Plus" @click="addVariable">{{ $t('unidata.batchjob.addVariable') }}</el-button>
        </div>
        <div v-for="(v, index) in form.variables" :key="index" class="variable-row">
          <el-input v-model="v.name" :placeholder="$t('unidata.batchjob.variableNamePlaceholder')" style="width: 120px" maxlength="32" />
          <el-select v-model="v.kind" style="width: 120px">
            <el-option :label="$t('unidata.batchjob.kindList')" value="list" />
            <el-option :label="$t('unidata.batchjob.kindNumber')" value="number" />
            <el-option :label="$t('unidata.batchjob.kindDate')" value="date" />
          </el-select>
          <el-input
            v-if="v.kind === 'list'"
            v-model="v.valuesText"
            :placeholder="$t('unidata.batchjob.listValuesPlaceholder')"
            type="textarea"
            :autosize="{ minRows: 1, maxRows: 4 }"
            style="width: 260px"
          />
          <template v-if="v.kind === 'number'">
            <el-input v-model="v.start" :placeholder="$t('unidata.batchjob.start')" style="width: 100px" />
            <el-input v-model="v.end" :placeholder="$t('unidata.batchjob.end')" style="width: 100px" />
            <el-input-number v-model="v.step" :min="1" controls-position="right" style="width: 110px" />
            <span class="variable-hint">{{ $t('unidata.batchjob.step') }}</span>
          </template>
          <template v-if="v.kind === 'date'">
            <el-input v-model="v.start" placeholder="2025-01" style="width: 110px" />
            <el-input v-model="v.end" placeholder="2025-12" style="width: 110px" />
            <el-input-number v-model="v.step" :min="1" controls-position="right" style="width: 100px" />
            <el-select v-model="v.unit" style="width: 90px">
              <el-option :label="$t('unidata.batchjob.unitDay')" value="day" />
              <el-option :label="$t('unidata.batchjob.unitWeek')" value="week" />
              <el-option :label="$t('unidata.batchjob.unitMonth')" value="month" />
              <el-option :label="$t('unidata.batchjob.unitYear')" value="year" />
            </el-select>
            <el-input v-model="v.fmt" :placeholder="$t('unidata.batchjob.fmtPlaceholder')" style="width: 130px" />
          </template>
          <el-button link type="danger" icon="Delete" :disabled="form.variables.length <= 1" @click="form.variables.splice(index, 1)">
            {{ $t('unidata.batchjob.delete') }}
          </el-button>
        </div>
        <div class="variable-hint">
          {{ $t('unidata.batchjob.variableHint') }}
        </div>

        <div class="submit-bar">
          <el-button :loading="previewing" @click="onPreview">{{ $t('unidata.batchjob.preview') }}</el-button>
          <span v-if="previewText" class="preview-text">{{ previewText }}</span>
          <el-button type="primary" :loading="submitting" icon="Promotion" @click="onSubmit">{{ $t('unidata.batchjob.submit') }}</el-button>
        </div>
      </el-form>
    </el-card>

    <!-- 下半区：我的作业列表（进行中自动轮询） -->
    <el-card shadow="never" class="list-card">
      <template #header>
        <div class="card-head">
          <span>{{ $t('unidata.batchjob.listTitle') }}</span>
          <span class="card-head-hint">
            {{ activeJobs.length ? $t('unidata.batchjob.runningHint', { n: activeJobs.length }) : $t('unidata.batchjob.idleHint') }}
          </span>
          <el-button link type="primary" icon="Refresh" @click="loadJobs">{{ $t('unidata.batchjob.refresh') }}</el-button>
        </div>
      </template>
      <el-table v-loading="jobsLoading" :data="jobs" row-key="jobId" @expand-change="onExpand">
        <el-table-column type="expand">
          <template #default="{ row }">
            <div class="item-panel">
              <div class="item-toolbar">
                <el-radio-group v-model="itemFilters[row.jobId]" size="small" @change="() => loadItems(row.jobId)">
                  <el-radio-button :value="''">{{ $t('unidata.batchjob.filterAll') }}</el-radio-button>
                  <el-radio-button value="FAILED">{{ $t('unidata.batchjob.filterFailed') }}</el-radio-button>
                  <el-radio-button value="SUCCESS">{{ $t('unidata.batchjob.filterSuccess') }}</el-radio-button>
                </el-radio-group>
              </div>
              <el-table v-loading="itemLoading[row.jobId]" :data="items[row.jobId] || []" size="small" max-height="320">
                <el-table-column label="#" prop="seq" width="60" />
                <el-table-column :label="$t('unidata.batchjob.colTemplate')" prop="templateName" min-width="110" show-overflow-tooltip />
                <el-table-column :label="$t('unidata.batchjob.colVariables')" min-width="150" show-overflow-tooltip>
                  <template #default="{ row: item }">{{ variablesText(item.variables) }}</template>
                </el-table-column>
                <el-table-column :label="$t('unidata.batchjob.colFile')" prop="fileName" min-width="180" show-overflow-tooltip />
                <el-table-column :label="$t('unidata.batchjob.colStatus')" width="90">
                  <template #default="{ row: item }">
                    <el-tag size="small" :type="itemStatusTag(item.status)">{{ itemStatusLabel(item.status) }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('unidata.batchjob.colRows')" prop="exportedRows" width="90" />
                <el-table-column :label="$t('unidata.batchjob.colDelivery')" min-width="220" show-overflow-tooltip>
                  <template #default="{ row: item }">
                    <span v-if="item.status === 'FAILED'" class="text-danger">{{ item.errorMessage || '-' }}</span>
                    <span v-else>{{ item.remotePath || '-' }}</span>
                  </template>
                </el-table-column>
              </el-table>
            </div>
          </template>
        </el-table-column>
        <el-table-column :label="$t('unidata.batchjob.colJob')" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">#{{ row.jobId }} {{ row.jobName }}</template>
        </el-table-column>
        <el-table-column :label="$t('unidata.batchjob.colStatus')" width="100">
          <template #default="{ row }">
            <el-tag :type="jobStatusTag(row.status)">{{ jobStatusLabel(row.status) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="$t('unidata.batchjob.colProgress')" min-width="150">
          <template #default="{ row }">
            <span class="progress-ok">{{ row.successItems }}</span> /
            <span class="progress-bad">{{ row.failedItems }}</span> / {{ row.totalItems }}
          </template>
        </el-table-column>
        <el-table-column :label="$t('unidata.batchjob.colChannel')" width="80">
          <template #default="{ row }">{{ row.channel === 'sftp' ? 'SFTP' : $t('unidata.batchjob.channelLocalShort') }}</template>
        </el-table-column>
        <el-table-column :label="$t('unidata.batchjob.colCreateTime')" prop="createTime" width="160" />
        <el-table-column :label="$t('unidata.batchjob.colRemark')" min-width="180" show-overflow-tooltip>
          <template #default="{ row }">
            <span v-if="row.errorMessage" class="text-danger">{{ row.errorMessage }}</span>
            <span v-else class="text-muted">-</span>
          </template>
        </el-table-column>
        <el-table-column :label="$t('unidata.batchjob.colAction')" width="200" fixed="right">
          <template #default="{ row }">
            <el-button v-if="isActiveJob(row.status)" link type="danger" @click="onCancel(row)">{{ $t('unidata.batchjob.cancel') }}</el-button>
            <el-button
              v-if="!isActiveJob(row.status) && row.failedItems > 0"
              link
              type="primary"
              @click="onRetry(row)"
            >
              {{ $t('unidata.batchjob.retryFailed') }}
            </el-button>
            <el-button
              v-if="row.channel === 'local' && row.zipAvailable"
              link
              type="primary"
              icon="Download"
              @click="onDownload(row)"
            >
              {{ $t('unidata.batchjob.download') }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty v-if="!jobsLoading && !jobs.length" :description="$t('unidata.batchjob.emptyJobs')" :image-size="70" />
    </el-card>
  </div>
</template>

<script setup name="UnidataBatchJob">
import { computed, getCurrentInstance, onBeforeUnmount, reactive, ref } from 'vue'
import { saveAs } from 'file-saver'
import { useI18n } from 'vue-i18n'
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
const { t } = useI18n()

/* 作业/实例状态映射：状态值是后端契约（不可翻译），仅展示文案走 i18n */
const JOB_STATUS = {
  PENDING: ['unidata.batchjob.statusPending', 'info'],
  RUNNING: ['unidata.batchjob.statusRunning', 'primary'],
  COMPLETED: ['unidata.batchjob.statusCompleted', 'success'],
  PARTIAL: ['unidata.batchjob.statusPartial', 'warning'],
  FAILED: ['unidata.batchjob.statusFailed', 'danger'],
  CANCELED: ['unidata.batchjob.statusCanceled', 'info'],
}
const ITEM_STATUS = {
  PENDING: ['unidata.batchjob.itemStatusPending', 'info'],
  RUNNING: ['unidata.batchjob.itemStatusRunning', 'primary'],
  SUCCESS: ['unidata.batchjob.itemStatusSuccess', 'success'],
  FAILED: ['unidata.batchjob.itemStatusFailed', 'danger'],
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
  return JOB_STATUS[status] ? t(JOB_STATUS[status][0]) : status
}
function jobStatusTag(status) {
  return JOB_STATUS[status]?.[1] || 'info'
}
function itemStatusLabel(status) {
  return ITEM_STATUS[status] ? t(ITEM_STATUS[status][0]) : status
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
  return Object.entries(vars || {}).map(([k, v]) => `${k}=${v}`).join(', ')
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
  if (!form.jobName.trim()) return t('unidata.batchjob.validateJobName')
  if (!form.sourceCode) return t('unidata.batchjob.validateSource')
  if (!form.templates.length) return t('unidata.batchjob.validateTemplates')
  const names = new Set()
  for (const tpl of form.templates) {
    if (!tpl.name.trim()) return t('unidata.batchjob.validateTemplateName')
    if (names.has(tpl.name.trim())) return t('unidata.batchjob.validateTemplateNameDuplicate', { name: tpl.name.trim() })
    names.add(tpl.name.trim())
    if (!tpl.sql.trim()) return t('unidata.batchjob.validateTemplateSql', { name: tpl.name.trim() })
  }
  for (const v of form.variables) {
    if (!v.name.trim()) return t('unidata.batchjob.validateVariableName')
    if (v.kind === 'list' && !v.valuesText.trim()) return t('unidata.batchjob.validateVariableValues', { name: v.name })
    if (v.kind !== 'list' && (!String(v.start).trim() || !String(v.end).trim())) return t('unidata.batchjob.validateVariableRange', { name: v.name })
  }
  if (form.channel === 'sftp' && !form.storageConfigId) return t('unidata.batchjob.validateSftpConfig')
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
      previewText.value = t('unidata.batchjob.previewText', {
        total: data.totalItems,
        perVariable: Object.entries(data.perVariable || {}).map(([k, v]) => `${k}×${v}`).join(' × '),
        templates: form.templates.length,
      })
    })
    .catch(error => proxy.$modal.msgError(error?.message || t('unidata.batchjob.previewFailed')))
    .finally(() => (previewing.value = false))
}

function onSubmit() {
  const message = validateForm()
  if (message) return proxy.$modal.msgWarning(message)
  proxy.$modal
    .confirm(t('unidata.batchjob.submitConfirm'))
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
        proxy.$modal.msgSuccess(t('unidata.batchjob.submitSuccess', { n: data.totalItems }))
        loadJobs()
      } catch (error) {
        proxy.$modal.msgError(error?.message || t('unidata.batchjob.createFailed'))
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
    .catch(error => proxy.$modal.msgError(error?.message || t('unidata.batchjob.loadJobsFailed')))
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
    .catch(error => proxy.$modal.msgError(error?.message || t('unidata.batchjob.loadItemsFailed')))
    .finally(() => (itemLoading[jobId] = false))
}

function onCancel(row) {
  proxy.$modal
    .confirm(t('unidata.batchjob.cancelConfirm', { name: row.jobName }))
    .then(async () => {
      await cancelBatchJob(row.jobId)
      proxy.$modal.msgSuccess(t('unidata.batchjob.cancelRequested'))
      loadJobs()
    })
    .catch(() => {})
}

function onRetry(row) {
  proxy.$modal
    .confirm(t('unidata.batchjob.retryConfirm', { name: row.jobName, n: row.failedItems }))
    .then(async () => {
      await retryBatchJob(row.jobId)
      proxy.$modal.msgSuccess(t('unidata.batchjob.retryScheduled'))
      loadJobs()
    })
    .catch(() => {})
}

async function onDownload(row) {
  try {
    const blob = await downloadBatchJob(row.jobId)
    saveAs(new Blob([blob]), row.downloadFilename || t('unidata.batchjob.downloadFileName', { jobId: row.jobId }) + '.zip')
  } catch (error) {
    proxy.$modal.msgError(error?.message || t('unidata.batchjob.downloadFailed'))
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
form.jobName = t('unidata.batchjob.defaultJobName', { date: new Date().toISOString().slice(0, 10).replaceAll('-', '') })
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
