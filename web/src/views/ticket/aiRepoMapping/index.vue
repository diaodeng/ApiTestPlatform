<template>
  <div class="app-container list-page ticket-ai-repo-mapping-page">
    <el-form ref="queryRef" :model="queryParams" :inline="true" :label-width="labelWidth" class="mb16">
      <el-form-item :label="$t('ticketPages.version.filter.project')" prop="projectId">
        <el-select v-model="queryParams.projectId" :placeholder="$t('ticketPages.version.rule.projectRequired')" clearable filterable style="width: 220px" @change="handleQueryProjectChange">
          <el-option
            v-for="item in projectOptions"
            :key="item.projectId"
            :label="item.projectName"
            :value="item.projectId"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketPages.aiRepoMapping.version')" prop="versionId">
        <el-select v-model="queryParams.versionId" :placeholder="$t('ticketPages.aiRepoMapping.selectVersion')" clearable filterable style="width: 220px" :disabled="!queryParams.projectId">
          <el-option v-for="item in versionOptions" :key="item.versionId" :label="item.label" :value="item.versionId" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketPages.knowledge.filter.keyword')" prop="keyword">
        <el-input v-model="queryParams.keyword" :placeholder="$t('ticketPages.aiRepoMapping.keywordPlaceholder')" clearable style="width: 220px" />
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">{{ $t('common.button.search') }}</el-button>
        <el-button icon="Refresh" @click="resetQuery">{{ $t('common.button.reset') }}</el-button>
        <el-button type="primary" plain icon="Plus" @click="handleAdd" v-hasPermi="['ticket:ai:mapping:add']">{{ $t('ticketPages.aiRepoMapping.addMapping') }}</el-button>
      </el-form-item>
    </el-form>

    <div class="list-page__table">
      <el-table v-loading="loading" :data="mappingList" row-key="mappingId" height="100%">
      <el-table-column :label="$t('ticketPages.version.filter.project')" prop="projectName" min-width="180" show-overflow-tooltip />
      <el-table-column :label="$t('ticketPages.version.table.versionKey')" prop="versionKey" width="150" show-overflow-tooltip />
      <el-table-column :label="$t('ticketPages.aiRepoMapping.repoUrl')" prop="repoUrl" min-width="240" show-overflow-tooltip />
      <el-table-column :label="$t('ticketPages.aiRepoMapping.branchTag')" width="180" show-overflow-tooltip>
        <template #default="scope">{{ scope.row.branchName || $t('ticketPages.aiRepoMapping.autoMatchByVersion') }}</template>
      </el-table-column>
      <el-table-column :label="$t('ticketPages.aiRepoMapping.localRepo')" prop="localRepoPath" min-width="180" show-overflow-tooltip />
      <el-table-column :label="$t('ticketPages.aiRepoMapping.isDefault')" width="90" align="center">
        <template #default="scope">
          <el-tag v-if="scope.row.isDefault" type="success">{{ $t('ticketPages.aiRepoMapping.defaultTag') }}</el-tag>
          <span v-else>-</span>
        </template>
      </el-table-column>
      <el-table-column :label="$t('ticketPages.version.table.status')" width="90" align="center">
        <template #default="scope">
          <el-tag :type="scope.row.enabled ? 'success' : 'info'">{{ scope.row.enabled ? $t('ticketPages.common.enabled') : $t('ticketPages.common.disabled') }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="$t('ticketPages.common.remark')" prop="remark" min-width="180" show-overflow-tooltip />
      <el-table-column :label="$t('ticketPages.common.actions')" width="220" fixed="right">
        <template #default="scope">
          <el-button link type="primary" icon="Edit" @click="handleEdit(scope.row)" v-hasPermi="['ticket:ai:mapping:edit']">
            {{ $t('common.button.edit') }}
          </el-button>
          <el-button link type="danger" icon="Delete" @click="handleDelete(scope.row)" v-hasPermi="['ticket:ai:mapping:remove']">
            {{ $t('common.button.delete') }}
          </el-button>
        </template>
      </el-table-column>
    </el-table>
    </div>

    <div class="list-page__pager">
      <pagination
        v-show="total > 0"
        :total="total"
        v-model:page="queryParams.pageNum"
        v-model:limit="queryParams.pageSize"
        @pagination="getList"
      />
    </div>

    <el-dialog
      v-model="open"
      :title="dialogTitle"
      width="760px"
      append-to-body
      destroy-on-close
      :close-on-click-modal="false"
      @closed="resetForm"
    >
      <el-form ref="formRef" :model="form" :rules="rules" :label-width="formLabelWidth">
        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.version.filter.project')" prop="projectId">
              <el-select v-model="form.projectId" :placeholder="$t('ticketPages.version.rule.projectRequired')" filterable style="width: 100%" @change="handleProjectChange">
                <el-option
                  v-for="item in projectOptions"
                  :key="item.projectId"
                  :label="item.projectName"
                  :value="item.projectId"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.aiRepoMapping.projectName')" prop="projectName">
              <el-input v-model="form.projectName" :placeholder="$t('ticketPages.aiRepoMapping.autoFilled')" disabled />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.aiRepoMapping.relatedVersion')" prop="versionId">
              <el-select v-model="form.versionId" :placeholder="$t('ticketPages.aiRepoMapping.selectVersionCenterVersion')" filterable style="width: 100%" :disabled="!form.projectId">
                <el-option
                  v-for="item in versionOptions"
                  :key="item.versionId"
                  :label="item.label"
                  :value="item.versionId"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.aiRepoMapping.branchTag')" prop="branchName">
              <el-input v-model="form.branchName" :placeholder="$t('ticketPages.aiRepoMapping.branchTagPlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item :label="$t('ticketPages.aiRepoMapping.repoUrl')" prop="repoUrl">
              <el-input v-model="form.repoUrl" placeholder="git@gitlab.xxx/project.git" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item :label="$t('ticketPages.aiRepoMapping.localRepo')" prop="localRepoPath">
              <el-input v-model="form.localRepoPath" :placeholder="$t('ticketPages.aiRepoMapping.agentLocalPlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.aiRepoMapping.workspaceRoot')">
              <el-input v-model="form.workspaceRoot" :placeholder="$t('ticketPages.aiRepoMapping.agentLocalPlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.aiRepoMapping.workerCommand')">
              <el-input v-model="form.workerCommand" :placeholder="$t('ticketPages.aiRepoMapping.workerCommandPlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.aiRepoMapping.isDefault')">
              <el-switch v-model="form.isDefault" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.aiRepoMapping.enabledStatus')">
              <el-switch v-model="form.enabled" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item :label="$t('ticketPages.common.remark')">
              <el-input v-model="form.remark" type="textarea" :rows="3" />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <el-button @click="open = false">{{ $t('common.button.cancel') }}</el-button>
        <el-button type="primary" :loading="submitting" @click="submitForm">{{ $t('common.button.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="TicketAiRepoMapping">
import { useI18n } from 'vue-i18n'
import {
  addTicketAiRepoMapping,
  delTicketAiRepoMapping,
  listTicketAiRepoMappings,
  listTicketProjectOptions,
  updateTicketAiRepoMapping
} from '@/api/ticket/ticket'
import { listTicketVersionOptions } from '@/api/ticket/version'

const { proxy } = getCurrentInstance()
const { t } = useI18n()
// 表单 label 宽度：英文文案比中文长，按当前语言动态调整
const labelWidth = computed(() => (proxy?.$i18n?.locale === 'en' ? '110px' : '90px'))
const formLabelWidth = computed(() => (proxy?.$i18n?.locale === 'en' ? '170px' : '110px'))

const loading = ref(false)
const submitting = ref(false)
const open = ref(false)
const isEdit = ref(false)
const mappingList = ref([])
const total = ref(0)
const projectOptions = ref([])
const versionOptions = ref([])

const queryParams = ref({
  pageNum: 1,
  pageSize: 10,
  projectId: undefined,
  versionId: undefined,
  keyword: ''
})

const form = ref(createDefaultForm())

const rules = {
  projectId: [{ required: true, message: () => t('ticketPages.version.rule.projectRequired'), trigger: 'change' }],
  versionId: [{ required: true, message: () => t('ticketPages.aiRepoMapping.rule.versionRequired'), trigger: 'change' }],
  repoUrl: [{ required: true, message: () => t('ticketPages.aiRepoMapping.rule.repoUrlRequired'), trigger: 'blur' }],
  branchName: [{ max: 200, message: () => t('ticketPages.aiRepoMapping.rule.branchMaxLen'), trigger: 'blur' }]
}

const dialogTitle = computed(() => (isEdit.value ? t('ticketPages.aiRepoMapping.dialog.editTitle') : t('ticketPages.aiRepoMapping.dialog.addTitle')))

function createDefaultForm() {
  return {
    mappingId: undefined,
    projectId: undefined,
    projectName: '',
    versionId: undefined,
    repoUrl: '',
    branchName: '',
    localRepoPath: '',
    workspaceRoot: '',
    workerCommand: '',
    isDefault: false,
    enabled: true,
    remark: ''
  }
}

function loadProjectOptions() {
  return listTicketProjectOptions().then(response => {
    projectOptions.value = response.data || []
  })
}

function loadVersionOptions(projectId) {
  if (!projectId) {
    versionOptions.value = []
    return Promise.resolve()
  }
  return listTicketVersionOptions(projectId, true).then(response => {
    versionOptions.value = (response.data || []).map(item => ({
      ...item,
      // label 用 getter 实时翻译，「待确认」后缀随语言切换
      get label() { return `${item.versionName || item.versionKey}${item.lifecycleStatus === 'discovered' ? t('ticketPages.version.status.discoveredSuffix') : ''}` }
    }))
  })
}

function handleQueryProjectChange(projectId) {
  queryParams.value.versionId = undefined
  loadVersionOptions(projectId)
}

function getList() {
  loading.value = true
  listTicketAiRepoMappings(queryParams.value)
    .then(response => {
      mappingList.value = response.rows || []
      total.value = response.total || 0
    })
    .finally(() => {
      loading.value = false
    })
}

function handleQuery() {
  queryParams.value.pageNum = 1
  getList()
}

function resetQuery() {
  queryParams.value = {
    pageNum: 1,
    pageSize: 10,
    projectId: undefined,
    versionId: undefined,
    keyword: ''
  }
  handleQuery()
}

function resetForm() {
  form.value = createDefaultForm()
  isEdit.value = false
  if (proxy.$refs.formRef) {
    proxy.resetForm('formRef')
  }
}

function handleAdd() {
  resetForm()
  open.value = true
}

function handleProjectChange(projectId) {
  const project = projectOptions.value.find(item => item.projectId === projectId)
  form.value.projectName = project?.projectName || ''
  form.value.versionId = undefined
  loadVersionOptions(projectId)
}

function handleEdit(row) {
  form.value = {
    mappingId: row.mappingId,
    projectId: row.projectId,
    projectName: row.projectName || '',
    versionId: row.versionId,
    repoUrl: row.repoUrl || '',
    branchName: row.branchName || '',
    localRepoPath: row.localRepoPath || '',
    workspaceRoot: row.workspaceRoot || '',
    workerCommand: row.workerCommand || '',
    isDefault: Boolean(row.isDefault),
    enabled: row.enabled !== false,
    remark: row.remark || ''
  }
  isEdit.value = true
  open.value = true
  loadVersionOptions(row.projectId)
}

function submitForm() {
  proxy.$refs.formRef.validate(valid => {
    if (!valid) return
    submitting.value = true
    const payload = { ...form.value }
    const request = payload.mappingId ? updateTicketAiRepoMapping(payload) : addTicketAiRepoMapping(payload)
    request
      .then(() => {
        proxy.$modal.msgSuccess(payload.mappingId ? t('ticketPages.aiRepoMapping.msg.updateSuccess') : t('ticketPages.aiRepoMapping.msg.addSuccess'))
        open.value = false
        getList()
      })
      .finally(() => {
        submitting.value = false
      })
  })
}

function handleDelete(row) {
  if (!row?.mappingId) {
    return
  }
  proxy.$modal
    .confirm(t('ticketPages.aiRepoMapping.deleteConfirm', { name: row.versionName || row.versionKey || row.versionId }))
    .then(() => {
      loading.value = true
      return delTicketAiRepoMapping(row.mappingId)
    })
    .then(() => {
      proxy.$modal.msgSuccess(t('ticketPages.common.deleteSuccess'))
      getList()
    })
    .catch(() => {})
    .finally(() => {
      loading.value = false
    })
}

loadProjectOptions()
getList()
</script>

<style scoped>
.mb16 {
  margin-bottom: 16px;
}
</style>
