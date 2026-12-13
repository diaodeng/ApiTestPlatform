<template>
  <div class="app-container ticket-issue-page">
    <el-form ref="queryRef" :model="queryParams" :inline="true" v-show="showSearch" class="mb8">
      <el-form-item :label="$t('ticketPages.issue.filter.keyword')" prop="keyword">
        <el-input
          v-model="queryParams.keyword"
          :placeholder="$t('ticketPages.issue.filter.keywordPlaceholder')"
          clearable
          style="width: 240px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="$t('ticketPages.issue.filter.issueNo')" prop="issueNo">
        <el-input
          v-model="queryParams.issueNo"
          :placeholder="$t('ticketPages.issue.filter.issueNoPlaceholder')"
          clearable
          style="width: 180px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="$t('ticketPages.issue.filter.title')" prop="title">
        <el-input
          v-model="queryParams.title"
          :placeholder="$t('ticketPages.issue.filter.titlePlaceholder')"
          clearable
          style="width: 220px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="$t('ticketPages.issue.filter.status')" prop="status">
        <el-select v-model="queryParams.status" :placeholder="$t('ticketPages.issue.filter.all')" clearable style="width: 150px">
          <el-option v-for="item in issueStatusOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketPages.issue.filter.project')" prop="projectId">
        <el-select v-model="queryParams.projectId" :placeholder="$t('ticketPages.issue.filter.all')" clearable filterable style="width: 180px">
          <el-option v-for="item in projectOptions" :key="item.projectId" :label="item.projectName" :value="item.projectId" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketPages.issue.filter.module')" prop="moduleId">
        <el-select v-model="queryParams.moduleId" :placeholder="$t('ticketPages.issue.filter.all')" clearable filterable style="width: 220px">
          <el-option
            v-for="item in queryModuleOptions"
            :key="item.moduleId"
            :label="buildModuleOptionLabel(item)"
            :value="item.moduleId"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketPages.issue.filter.owner')" prop="ownerId">
        <el-select v-model="queryParams.ownerId" :placeholder="$t('ticketPages.issue.filter.all')" clearable filterable style="width: 180px">
          <el-option v-for="item in ownerOptions" :key="item.userId" :label="item.label" :value="item.userId" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketPages.issue.filter.problemPattern')" prop="problemPatternCode">
        <el-select v-model="queryParams.problemPatternCode" :placeholder="$t('ticketPages.issue.filter.all')" clearable filterable style="width: 220px">
          <el-option
            v-for="item in problemPatternOptions"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">{{ $t('common.button.search') }}</el-button>
        <el-button icon="Refresh" @click="resetQuery">{{ $t('common.button.reset') }}</el-button>
      </el-form-item>
    </el-form>

    <el-row :gutter="10" class="mb8">
      <el-col :span="1.5">
        <el-button type="primary" plain icon="Plus" @click="handleAdd" v-hasPermi="['ticket:issue:add']">
          {{ $t('ticketPages.issue.action.addIssue') }}
        </el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button
          type="warning"
          plain
          icon="Download"
          :disabled="selectedIssueRows.length === 0"
          @click="openIssueTicketExportDialog"
          v-hasPermi="['ticket:issue:export']"
        >
          {{ $t('ticketPages.issue.action.exportTickets') }}
        </el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button plain icon="Setting" @click="columnConfigOpen = true">{{ $t('ticketPages.common.columnSettings') }}</el-button>
      </el-col>
      <right-toolbar v-model:showSearch="showSearch" @queryTable="getList" />
    </el-row>

    <el-table v-loading="loading" :data="issueList" row-key="issueId" @selection-change="handleIssueSelectionChange" @row-dblclick="handleDetail">
      <el-table-column type="selection" width="48" align="center" fixed="left" />
      <el-table-column v-if="isIssueColumnVisible('issueNo')" :label="$t('ticketPages.issue.columns.issueNo')" prop="issueNo" width="180" show-overflow-tooltip />
      <el-table-column v-if="isIssueColumnVisible('title')" :label="$t('ticketPages.issue.columns.title')" prop="title" min-width="220" show-overflow-tooltip />
      <el-table-column v-if="isIssueColumnVisible('status')" :label="$t('ticketPages.issue.filter.status')" prop="status" width="100" align="center">
        <template #default="scope">
          <el-tag :type="getIssueStatusTagType(scope.row.status)">{{ formatIssueStatus(scope.row.status) }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column v-if="isIssueColumnVisible('severity')" :label="$t('ticketPages.issue.columns.severity')" prop="severity" width="110" show-overflow-tooltip>
        <template #default="scope">{{ formatSeverity(scope.row.severity) }}</template>
      </el-table-column>
      <el-table-column v-if="isIssueColumnVisible('projectName')" :label="$t('ticketPages.issue.filter.project')" prop="projectName" min-width="160" show-overflow-tooltip />
      <el-table-column v-if="isIssueColumnVisible('moduleName')" :label="$t('ticketPages.issue.filter.module')" prop="moduleName" min-width="180" show-overflow-tooltip />
      <el-table-column v-if="isIssueColumnVisible('rootCauseType')" :label="$t('ticketPages.issue.columns.rootCauseType')" prop="rootCauseType" min-width="150" show-overflow-tooltip>
        <template #default="scope">{{ formatRootCauseType(scope.row.rootCauseType) }}</template>
      </el-table-column>
      <el-table-column v-if="isIssueColumnVisible('problemPatternName')" :label="$t('ticketPages.issue.filter.problemPattern')" prop="problemPatternName" min-width="180" show-overflow-tooltip />
      <el-table-column v-if="isIssueColumnVisible('ownerName')" :label="$t('ticketPages.issue.filter.owner')" prop="ownerName" min-width="140" show-overflow-tooltip />
      <el-table-column v-if="isIssueColumnVisible('affectedTicketCount')" :label="$t('ticketPages.issue.columns.affectedTicketCount')" prop="affectedTicketCount" width="110" align="center" />
      <el-table-column v-if="isIssueColumnVisible('updateTime')" :label="$t('ticketPages.issue.columns.updateTime')" prop="updateTime" width="170">
        <template #default="scope">{{ parseTime(scope.row.updateTime) }}</template>
      </el-table-column>
      <el-table-column :label="$t('ticketPages.common.actions')" width="310" fixed="right">
        <template #default="scope">
          <el-button link type="primary" icon="View" @click="handleDetail(scope.row)" v-hasPermi="['ticket:issue:query']">
            {{ $t('ticketPages.common.detail') }}
          </el-button>
          <el-button link type="primary" icon="Edit" @click="handleEdit(scope.row)" v-hasPermi="['ticket:issue:edit']">
            {{ $t('common.button.edit') }}
          </el-button>
          <el-button link type="primary" icon="Connection" @click="openIssueBindTickets(scope.row)" v-hasPermi="['ticket:issue:bind']">
            {{ $t('ticketPages.issue.action.bindTickets') }}
          </el-button>
          <el-button link type="danger" icon="Delete" @click="handleDelete(scope.row)" v-hasPermi="['ticket:issue:delete']">
            {{ $t('common.button.delete') }}
          </el-button>
        </template>
      </el-table-column>
    </el-table>

    <pagination
      v-show="total > 0"
      :total="total"
      v-model:page="queryParams.pageNum"
      v-model:limit="queryParams.pageSize"
      @pagination="getList"
    />

    <el-dialog
      v-model="open"
      :title="dialogTitle"
      width="860px"
      append-to-body
      destroy-on-close
      :close-on-click-modal="false"
      @closed="resetForm"
    >
      <el-form ref="formRef" :model="form" :rules="rules" :label-width="labelWidth">
        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.issue.filter.issueNo')" prop="issueNo">
              <el-input v-model="form.issueNo" :placeholder="$t('ticketPages.issue.form.issueNoPlaceholder')" :disabled="isEdit" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.issue.filter.status')" prop="status">
              <el-select v-model="form.status" style="width: 100%">
                <el-option v-for="item in issueStatusOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.issue.form.titleLabel')" prop="title">
              <el-input v-model="form.title" maxlength="500" show-word-limit />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.issue.columns.severity')" prop="severity">
              <el-select v-model="form.severity" clearable filterable style="width: 100%">
                <el-option v-for="item in severityOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item :label="$t('ticketPages.issue.form.summary')" prop="summary">
              <el-input v-model="form.summary" type="textarea" :rows="4" maxlength="4000" show-word-limit />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.issue.filter.project')" prop="projectId">
              <el-select v-model="form.projectId" :placeholder="$t('ticketPages.issue.form.selectProject')" clearable filterable style="width: 100%" @change="handleFormProjectChange">
                <el-option v-for="item in projectOptions" :key="item.projectId" :label="item.projectName" :value="item.projectId" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.issue.form.projectName')">
              <el-input v-model="form.projectName" disabled />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.issue.filter.module')" prop="moduleId">
              <el-select v-model="form.moduleId" :placeholder="$t('ticketPages.issue.form.selectModule')" clearable filterable style="width: 100%" @change="handleFormModuleChange">
                <el-option
                  v-for="item in formModuleOptions"
                  :key="item.moduleId"
                  :label="buildModuleOptionLabel(item)"
                  :value="item.moduleId"
                />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.issue.form.moduleName')">
              <el-input v-model="form.moduleName" disabled />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.issue.columns.rootCauseType')" prop="rootCauseType">
              <el-select v-model="form.rootCauseType" clearable filterable style="width: 100%">
                <el-option v-for="item in rootCauseTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.issue.filter.problemPattern')" prop="problemPatternCode">
              <el-select v-model="form.problemPatternCode" clearable filterable style="width: 100%" @change="handlePatternChange">
                <el-option v-for="item in problemPatternOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.issue.form.problemPatternName')">
              <el-input v-model="form.problemPatternName" disabled />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.issue.filter.owner')" prop="ownerId">
              <el-select v-model="form.ownerId" :placeholder="$t('ticketPages.issue.form.selectOwner')" clearable filterable style="width: 100%" @change="handleOwnerChange">
                <el-option v-for="item in ownerOptions" :key="item.userId" :label="item.label" :value="item.userId" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('ticketPages.issue.form.ownerName')">
              <el-input v-model="form.ownerName" disabled />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item :label="$t('ticketPages.common.remark')">
              <el-input v-model="form.remark" type="textarea" :rows="3" maxlength="1000" show-word-limit />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <el-button @click="open = false">{{ $t('common.button.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="submitForm">{{ $t('common.button.save') }}</el-button>
      </template>
    </el-dialog>

    <TicketIssueDetailDrawer
      ref="issueDrawerRef"
      v-model="issueDrawerOpen"
      v-model:issue-id="currentIssueId"
      @changed="handleIssueDrawerChanged"
    />

    <!-- 绑定工单独立弹窗：列表操作列"绑定工单"入口，复用 TicketIssueBindForm 公共组件 -->
    <el-dialog
      v-model="issueBindDialogOpen"
      :title="$t('ticketPages.issue.bind.title', { issueNo: issueBindDialogContext.issueNo ? ' ' + issueBindDialogContext.issueNo : '' })"
      width="720px"
      append-to-body
    >
      <TicketIssueBindForm
        :issue-id="issueBindDialogContext.issueId"
        :project-id="issueBindDialogContext.projectId"
        :module-id="issueBindDialogContext.moduleId"
        @success="handleIssueBindDialogSuccess"
      />
    </el-dialog>

    <el-dialog
      v-model="issueTicketExportDialogOpen"
      :title="$t('ticketPages.issue.export.title')"
      width="580px"
      append-to-body
    >
      <el-alert
        :title="$t('ticketPages.issue.export.alert', { count: selectedIssueRows.length })"
        type="info"
        :closable="false"
        show-icon
        class="mb12"
      />
      <el-checkbox-group v-model="issueTicketExportColumnKeys" class="issue-ticket-export-column-config">
        <el-checkbox
          v-for="item in issueTicketExportColumnOptions"
          :key="item.key"
          :label="item.key"
          :disabled="item.required"
        >
          {{ item.label }}
        </el-checkbox>
      </el-checkbox-group>
      <template #footer>
        <el-button @click="resetIssueTicketExportColumns">{{ $t('ticketPages.common.resetDefault') }}</el-button>
        <el-button @click="issueTicketExportDialogOpen = false">{{ $t('common.button.cancel') }}</el-button>
        <el-button type="primary" :loading="issueTicketExporting" @click="doExportIssueTickets">{{ $t('common.button.export') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="columnConfigOpen" :title="$t('ticketPages.common.columnSettings')" width="520px" append-to-body>
      <el-checkbox-group v-model="visibleIssueColumnKeys">
        <el-row :gutter="12">
          <el-col v-for="item in issueColumnOptions" :key="item.key" :span="12" class="mb8">
            <el-checkbox :label="item.key" :disabled="item.required">{{ item.label }}</el-checkbox>
          </el-col>
        </el-row>
      </el-checkbox-group>
      <template #footer>
        <el-button @click="resetIssueColumnConfig">{{ $t('ticketPages.common.resetDefault') }}</el-button>
        <el-button @click="columnConfigOpen = false">{{ $t('common.button.cancel') }}</el-button>
        <el-button type="primary" :loading="savingColumnConfig" @click="saveIssueColumnConfig">{{ $t('common.button.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="TicketIssue">
import TicketIssueDetailDrawer from '../components/TicketIssueDetailDrawer.vue'
import TicketIssueBindForm from '../components/detail-shared/TicketIssueBindForm.vue'
import {
  addTicketIssue,
  exportIssueTickets,
  getTicketIssue,
  getTicketStatClassificationOptions,
  listTicketIssues,
  listTicketModuleOptions,
  listTicketProjectOptions,
  listTicketUserOptions,
  updateTicketIssue,
  deleteTicketIssue,
} from '@/api/ticket/ticket'
import { getCurrentUserConfig, saveCurrentUserConfig } from '@/api/system/userConfig'
import { saveAs } from 'file-saver'
import { severityOptions } from '../constants'
import { useRoute, useRouter } from 'vue-router'
import { useI18n } from 'vue-i18n'

const { proxy } = getCurrentInstance()
const route = useRoute()
const router = useRouter()
const { t } = useI18n()
// 表单标签宽度：中文较宽、英文较窄，按语言自适应（响应式跟随 locale 切换）
const labelWidth = computed(() => (proxy?.$i18n?.locale === 'en' ? '150px' : '110px'))

const loading = ref(false)
const saving = ref(false)
const detailLoading = ref(false)
const open = ref(false)
const isEdit = ref(false)
const showSearch = ref(true)
// 问题实例详情抽屉状态：就地打开，不跳路由，关闭后保持页面原有状态
const issueDrawerOpen = ref(false)
const currentIssueId = ref('')
const issueDrawerRef = ref(null)

const issueList = ref([])
const total = ref(0)
const projectOptions = ref([])
const allModuleOptions = ref([])
const ownerOptions = ref([])
const problemPatternOptions = ref([])
const rootCauseTypeOptions = ref([])
const columnConfigOpen = ref(false)
const selectedIssueRows = ref([])
const issueTicketExportDialogOpen = ref(false)
const issueTicketExporting = ref(false)
const issueTicketExportColumnKeys = ref([])
const savingColumnConfig = ref(false)
const visibleIssueColumnKeys = ref([
  'issueNo',
  'title',
  'status',
  'severity',
  'projectName',
  'moduleName',
  'rootCauseType',
  'problemPatternName',
  'ownerName',
  'affectedTicketCount',
  'updateTime',
])

// 列 label 用 getter 在访问时实时翻译，保证切换语言后无需刷新即可生效
const issueColumnOptions = [
  { key: 'issueNo', get label() { return t('ticketPages.issue.columns.issueNo') }, required: true },
  { key: 'title', get label() { return t('ticketPages.issue.columns.title') }, required: true },
  { key: 'status', get label() { return t('ticketPages.issue.filter.status') }, required: true },
  { key: 'severity', get label() { return t('ticketPages.issue.columns.severity') } },
  { key: 'projectName', get label() { return t('ticketPages.issue.filter.project') } },
  { key: 'moduleName', get label() { return t('ticketPages.issue.filter.module') } },
  { key: 'rootCauseType', get label() { return t('ticketPages.issue.columns.rootCauseType') } },
  { key: 'problemPatternName', get label() { return t('ticketPages.issue.filter.problemPattern') } },
  { key: 'ownerName', get label() { return t('ticketPages.issue.filter.owner') } },
  { key: 'affectedTicketCount', get label() { return t('ticketPages.issue.columns.affectedTicketCount') } },
  { key: 'updateTime', get label() { return t('ticketPages.issue.columns.updateTime') } },
]
const defaultIssueColumnKeys = issueColumnOptions.map((item) => item.key)
const requiredIssueColumnKeys = issueColumnOptions.filter((item) => item.required).map((item) => item.key)

const issueStatusOptions = [
  { get label() { return t('ticketPages.issue.status.open') }, value: 'open', type: 'info' },
  { get label() { return t('ticketPages.issue.status.processing') }, value: 'processing', type: 'warning' },
  { get label() { return t('ticketPages.issue.status.resolved') }, value: 'resolved', type: 'success' },
  { get label() { return t('ticketPages.issue.status.closed') }, value: 'closed', type: 'success' },
]

const queryParams = ref({
  pageNum: 1,
  pageSize: 20,
  keyword: '',
  issueNo: '',
  title: '',
  status: '',
  projectId: '',
  moduleId: '',
  ownerId: '',
  problemPatternCode: '',
})

const form = ref(createDefaultForm())

const rules = {
  title: [{ required: true, message: t('ticketPages.issue.rule.titleRequired'), trigger: 'blur' }],
}

const queryModuleOptions = computed(() => filterModules(queryParams.value.projectId))
const formModuleOptions = computed(() => filterModules(form.value.projectId))

const dialogTitle = computed(() => (isEdit.value ? t('ticketPages.issue.dialog.editTitle') : t('ticketPages.issue.dialog.addTitle')))

function createDefaultForm() {
  return {
    issueId: undefined,
    issueNo: '',
    title: '',
    summary: '',
    status: 'open',
    severity: '',
    projectId: '',
    projectName: '',
    moduleId: '',
    moduleName: '',
    rootCauseType: '',
    problemPatternCode: '',
    problemPatternName: '',
    ownerId: '',
    ownerName: '',
    remark: '',
  }
}

function normalizeOptionRows(rows = []) {
  return (Array.isArray(rows) ? rows : [])
    .map((item) => ({
      ...item,
      value: item.value ?? item.code ?? item.userId ?? item.id,
      label: String(item.label || item.name || item.userName || item.nickName || item.projectName || item.moduleName || '').trim(),
    }))
    .filter((item) => item.value !== undefined && item.value !== null && String(item.value).trim() !== '')
}

function normalizeIssueColumnKeys(value) {
  const rawKeys = Array.isArray(value?.visibleColumns) ? value.visibleColumns : value
  const validKeys = new Set(issueColumnOptions.map((item) => item.key))
  const normalized = (Array.isArray(rawKeys) ? rawKeys : defaultIssueColumnKeys)
    .map((item) => String(item || '').trim())
    .filter((item) => validKeys.has(item))
  requiredIssueColumnKeys.forEach((key) => {
    if (!normalized.includes(key)) {
      normalized.push(key)
    }
  })
  return normalized.length ? normalized : [...defaultIssueColumnKeys]
}

function isIssueColumnVisible(key) {
  return visibleIssueColumnKeys.value.includes(key)
}

function buildModuleOptionLabel(item) {
  const moduleName = String(item.moduleName || '').trim()
  const moduleCode = String(item.moduleCode || '').trim()
  return [moduleName, moduleCode ? `[${moduleCode}]` : ''].filter(Boolean).join(' ')
}

function filterModules(projectId) {
  const resolvedProjectId = Number(projectId)
  return resolvedProjectId
    ? allModuleOptions.value.filter((item) => Number(item.projectId) === resolvedProjectId)
    : allModuleOptions.value
}

function getIssueStatusTagType(value) {
  const item = issueStatusOptions.find((row) => row.value === String(value || '').trim())
  return item?.type || 'info'
}

function formatIssueStatus(value) {
  const item = issueStatusOptions.find((row) => row.value === String(value || '').trim())
  return item?.label || value || '-'
}

function loadProjectOptions() {
  return listTicketProjectOptions().then((response) => {
    projectOptions.value = Array.isArray(response.data) ? response.data : []
  })
}

function loadModuleOptions() {
  return listTicketModuleOptions({}).then((response) => {
    allModuleOptions.value = Array.isArray(response.data) ? response.data : []
  })
}

function loadOwnerOptions() {
  // 用户选项接口默认只返回 20 条（按 user_id 升序），存量负责人可能不在其中导致回显数字，放宽到上限 100
  return listTicketUserOptions({ limit: 100 }).then((response) => {
    ownerOptions.value = normalizeOptionRows(response.data)
  })
}

/**
 * 确保编辑弹窗负责人下拉能解析当前值：当前 ownerId 不在已加载选项中时，
 * 用存量负责人名称补一条兜底选项，避免 el-select 回显原始数字ID。
 * @param {string|number} ownerId 存量负责人ID。
 * @param {string} ownerName 存量负责人名称。
 * @returns {void}
 */
function ensureOwnerOptionVisible(ownerId, ownerName) {
  if (ownerId === '' || ownerId === undefined || ownerId === null) return
  const exists = ownerOptions.value.some((item) => Number(item.userId) === Number(ownerId))
  if (exists) return
  const storedName = String(ownerName || '').trim()
  ownerOptions.value = [
    {
      userId: ownerId,
      userName: '',
      nickName: storedName,
      label: storedName || t('ticketPages.issue.fallbackUser', { id: ownerId }),
    },
    ...ownerOptions.value,
  ]
}

function loadProblemPatternOptions() {
  return getTicketStatClassificationOptions().then((response) => {
    const config = response.data || {}
    problemPatternOptions.value = normalizeOptionRows(config.problemPatterns)
    // 根因分类选项与细分问题同源（统计分类配置接口），一并加载供编辑下拉与列表名称显示
    rootCauseTypeOptions.value = normalizeOptionRows(config.rootCauseTypes)
  }).catch(() => {
    problemPatternOptions.value = []
    rootCauseTypeOptions.value = []
  })
}

/**
 * 根因分类编码转名称：命中选项显示 label，未命中回退原值（兼容历史数据）。
 * @param {string} value 根因分类编码。
 * @returns {string} 显示文本。
 */
function formatRootCauseType(value) {
  const text = String(value || '').trim()
  if (!text) return '-'
  const option = rootCauseTypeOptions.value.find((item) => String(item.value) === text)
  return option?.label || text
}

/**
 * 严重等级编码转名称：命中 severityOptions 显示 label，未命中回退原值。
 * @param {string} value 严重等级编码。
 * @returns {string} 显示文本。
 */
function formatSeverity(value) {
  const text = String(value || '').trim()
  if (!text) return '-'
  const option = severityOptions.find((item) => String(item.value) === text)
  return option?.label || text
}

function loadBaseOptions() {
  return Promise.all([
    loadProjectOptions(),
    loadModuleOptions(),
    loadOwnerOptions(),
    loadProblemPatternOptions(),
    loadIssueColumnConfig(),
  ])
}

function loadIssueColumnConfig() {
  return getCurrentUserConfig('ticket', 'ticket_issue_list_columns')
    .then((response) => {
      visibleIssueColumnKeys.value = normalizeIssueColumnKeys(response.data?.configValue)
    })
    .catch(() => {
      visibleIssueColumnKeys.value = [...defaultIssueColumnKeys]
    })
}

function saveIssueColumnConfig() {
  savingColumnConfig.value = true
  visibleIssueColumnKeys.value = normalizeIssueColumnKeys(visibleIssueColumnKeys.value)
  return saveCurrentUserConfig({
    configType: 'ticket',
    configKey: 'ticket_issue_list_columns',
    configValue: {
      visibleColumns: visibleIssueColumnKeys.value,
    },
    remark: t('ticketPages.issue.configRemarkColumns'),
  })
    .then(() => {
      columnConfigOpen.value = false
      proxy.$modal.msgSuccess(t('ticketPages.common.saveSuccess'))
    })
    .finally(() => {
      savingColumnConfig.value = false
    })
}

// 问题实例导出工单列配置（必须包含问题编号、问题名）
const issueTicketExportColumnOptions = [
  { key: 'issueNo', get label() { return t('ticketPages.issue.columns.issueNo') }, required: true },
  { key: 'issueTitle', get label() { return t('ticketPages.issue.export.issueTitle') }, required: true },
  { key: 'ticketNo', get label() { return t('ticketPages.columns.ticketNo') } },
  { key: 'title', get label() { return t('ticketPages.columns.title') } },
  { key: 'ticketUrl', label: 'URL' },
  { key: 'status', get label() { return t('ticketPages.issue.filter.status') } },
  { key: 'project', get label() { return t('ticketPages.issue.filter.project') } },
  { key: 'moduleName', get label() { return t('ticketPages.issue.filter.module') } },
  { key: 'issueType', get label() { return t('ticketPages.columns.issueType') } },
  { key: 'isProblem', get label() { return t('ticketPages.columns.isProblem') } },
  { key: 'rootCauseType', get label() { return t('ticketPages.columns.rootCauseType') } },
  { key: 'solutionType', get label() { return t('ticketPages.columns.solutionType') } },
  { key: 'resolution', get label() { return t('ticketPages.columns.resolution') } },
  { key: 'problemPattern', get label() { return t('ticketPages.columns.problemPattern') } },
  { key: 'customerPriority', get label() { return t('ticketPages.columns.customerPriority') } },
  { key: 'internalPriority', get label() { return t('ticketPages.columns.internalPriority') } },
  { key: 'source', get label() { return t('ticketPages.columns.source') } },
  { key: 'firstLineAssigneeName', get label() { return t('ticketPages.columns.firstLineAssigneeName') } },
  { key: 'internalOwnerName', get label() { return t('ticketPages.columns.internalOwnerName') } },
  { key: 'currentAssigneeName', get label() { return t('ticketPages.columns.currentAssigneeName') } },
  { key: 'submitTime', get label() { return t('ticketPages.columns.submitTime') } },
  { key: 'firstResponseAt', get label() { return t('ticketPages.columns.firstResponseAt') } },
  { key: 'processedAt', get label() { return t('ticketPages.columns.processedAt') } },
  { key: 'createTime', get label() { return t('ticketPages.columns.createTime') } },
];

function handleIssueSelectionChange(selection) {
  selectedIssueRows.value = selection || [];
}

function resetIssueTicketExportColumns() {
  issueTicketExportColumnKeys.value = issueTicketExportColumnOptions.map((item) => item.key);
}

function openIssueTicketExportDialog() {
  if (!selectedIssueRows.value.length) {
    proxy.$modal.msgWarning(t('ticketPages.issue.export.selectFirst'));
    return;
  }
  resetIssueTicketExportColumns();
  issueTicketExportDialogOpen.value = true;
}

async function doExportIssueTickets() {
  issueTicketExporting.value = true;
  try {
    const selectedIds = selectedIssueRows.value
      .map((row) => row.issueId || row.issue_id)
      .filter((issueId) => issueId !== undefined && issueId !== null && issueId !== '')
      .map((issueId) => String(issueId));
    const payload = {
      selectedIssueIds: selectedIds,
      columns: issueTicketExportColumnKeys.value || [],
    };
    const response = await exportIssueTickets(payload);
    // request.js 对 Blob 响应会直接返回 Blob，不再是 Axios response。
    const blob = response instanceof Blob
      ? response
      : new Blob([response], { type: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet' });
    // 后端异常响应在 Blob 请求下也会被封装成 Blob，需要先解析 JSON 错误再下载。
    if (blob.type === 'application/json' || blob.type.startsWith('text/')) {
      const errorBody = JSON.parse(await blob.text());
      throw new Error(errorBody.msg || t('ticketPages.issue.export.failed'));
    }
    const filename = t('ticketPages.issue.export.fileName');
    saveAs(blob, filename);
    proxy.$modal.msgSuccess(t('ticketPages.issue.export.success'));
    issueTicketExportDialogOpen.value = false;
  } catch (error) {
    const msg = error?.response?.data?.msg || error?.message || t('ticketPages.issue.export.failed');
    proxy.$modal.msgError(msg);
  } finally {
    issueTicketExporting.value = false;
  }
}

function resetIssueColumnConfig() {
  visibleIssueColumnKeys.value = [...defaultIssueColumnKeys]
}

function buildQueryParams() {
  return Object.fromEntries(
    Object.entries(queryParams.value).filter(([, value]) => value !== undefined && value !== null && value !== '')
  )
}

function getList() {
  loading.value = true
  return listTicketIssues(buildQueryParams()).then((response) => {
    issueList.value = response.rows || []
    total.value = response.total || 0
  }).finally(() => {
    loading.value = false
  })
}

function resetQuery() {
  proxy.resetForm('queryRef')
  queryParams.value = {
    pageNum: 1,
    pageSize: 20,
    keyword: '',
    issueNo: '',
    title: '',
    status: '',
    projectId: '',
    moduleId: '',
    ownerId: '',
    problemPatternCode: '',
  }
  handleQuery()
}

function handleQuery() {
  queryParams.value.pageNum = 1
  getList()
}

function handleAdd() {
  isEdit.value = false
  form.value = createDefaultForm()
  open.value = true
}

function handleEdit(row) {
  isEdit.value = true
  detailLoading.value = true
  getTicketIssue(row.issueId).then((response) => {
    form.value = buildFormFromIssue(response.data || row)
    open.value = true
  }).finally(() => {
    detailLoading.value = false
  })
}

function handleDetail(row) {
  openIssueDetail(row.issueId)
}

/**
 * 删除问题实例：确认弹窗提示影响（已绑定工单会自动解除归因），确认后调用软删除接口。
 * @param {object} row 问题实例行。
 * @returns {void}
 */
function handleDelete(row) {
  const affectedCount = Number(row.affectedTicketCount || 0)
  const boundHint = affectedCount > 0
    ? t('ticketPages.issue.delete.boundHint', { count: affectedCount })
    : t('ticketPages.issue.delete.noBoundHint')
  proxy.$modal
    .confirm(t('ticketPages.issue.delete.confirm', { issue: row.issueNo || row.issueId, title: row.title || '', hint: boundHint }))
    .then(() => {
      loading.value = true
      return deleteTicketIssue(row.issueId).then((response) => {
        proxy.$modal.msgSuccess(response.msg || t('ticketPages.common.deleteSuccess'))
        getList()
      })
    })
    .catch((error) => {
      if (error !== 'cancel' && error?.message) {
        proxy.$modal.msgError(error.message)
      }
    })
    .finally(() => {
      loading.value = false
    })
}

function buildFormFromIssue(issue) {
  const data = issue || {}
  const resolvedOwnerId = data.ownerId || data.owner_id || ''
  const resolvedOwnerName = data.ownerName || data.owner_name || ''
  // 存量负责人可能不在已加载的用户选项中，补兜底选项避免下拉回显数字ID
  ensureOwnerOptionVisible(resolvedOwnerId, resolvedOwnerName)
  return {
    issueId: data.issueId || data.issue_id,
    issueNo: data.issueNo || data.issue_no || '',
    title: data.title || '',
    summary: data.summary || '',
    status: data.status || 'open',
    severity: data.severity || '',
    projectId: data.projectId || data.project_id || '',
    projectName: data.projectName || data.project_name || '',
    moduleId: data.moduleId || data.module_id || '',
    moduleName: data.moduleName || data.module_name || '',
    rootCauseType: data.rootCauseType || data.root_cause_type || '',
    problemPatternCode: data.problemPatternCode || data.problem_pattern_code || '',
    problemPatternName: data.problemPatternName || data.problem_pattern_name || '',
    ownerId: resolvedOwnerId,
    ownerName: resolvedOwnerName,
    remark: data.remark || '',
  }
}

/**
 * 就地打开问题实例详情抽屉（不跳路由，关闭后保持页面状态）。
 * @param {string|number} issueId 问题实例ID
 */
function openIssueDetail(issueId) {
  const resolvedIssueId = String(issueId || '').trim()
  if (!/^\d+$/.test(resolvedIssueId) || resolvedIssueId === '0') {
    proxy.$modal.msgWarning(t('ticketPages.issue.invalidIssueId'))
    return
  }
  currentIssueId.value = resolvedIssueId
  issueDrawerOpen.value = true
  issueDrawerRef.value?.open(resolvedIssueId)
}

/**
 * 抽屉内归因/关系变更后刷新列表（影响工单数、状态等可能变化）。
 */
function handleIssueDrawerChanged() {
  getList()
}

// 绑定工单独立弹窗状态：记录目标问题实例上下文（雪花ID保持字符串不转 Number）
const issueBindDialogOpen = ref(false)
const issueBindDialogContext = ref({ issueId: '', issueNo: '', projectId: undefined, moduleId: undefined })

/**
 * 打开绑定工单弹窗：从列表操作列进入，直接弹出绑定表单（不再绕道详情抽屉）。
 * @param {object} row 问题实例行。
 * @returns {void}
 */
function openIssueBindTickets(row) {
  issueBindDialogContext.value = {
    issueId: String(row.issueId || ''),
    issueNo: row.issueNo || '',
    projectId: row.projectId || undefined,
    moduleId: row.moduleId || undefined,
  }
  issueBindDialogOpen.value = true
}

/**
 * 绑定弹窗提交成功后关闭弹窗并刷新列表（影响工单数等字段会变化）。
 * @returns {void}
 */
function handleIssueBindDialogSuccess() {
  issueBindDialogOpen.value = false
  getList()
}

function submitForm() {
  if (!form.value.title?.trim()) {
    proxy.$modal.msgWarning(t('ticketPages.issue.rule.titleRequired'))
    return
  }
  const payload = Object.fromEntries(
    Object.entries(form.value).filter(([, value]) => value !== '' && value !== undefined && value !== null)
  )
  saving.value = true
  const request = isEdit.value ? updateTicketIssue(payload) : addTicketIssue(payload)
  request.then((response) => {
    proxy.$modal.msgSuccess(isEdit.value ? t('ticketPages.issue.updateSuccess') : t('ticketPages.issue.createSuccess'))
    open.value = false
    getList()
    const issueId = response?.data?.issueId || response?.data?.issue_id || payload.issueId
    if (!isEdit.value && issueId) {
      openIssueDetail(issueId)
    }
  }).finally(() => {
    saving.value = false
  })
}

function resetForm() {
  form.value = createDefaultForm()
  proxy.resetForm('formRef')
}

function handleFormProjectChange(value) {
  const option = projectOptions.value.find((item) => Number(item.projectId) === Number(value))
  form.value.projectName = option?.projectName || ''
  form.value.moduleId = ''
  form.value.moduleName = ''
}

function handleFormModuleChange(value) {
  const option = formModuleOptions.value.find((item) => Number(item.moduleId) === Number(value))
  form.value.moduleName = option ? buildModuleOptionLabel(option) : ''
}

function handleOwnerChange(value) {
  const option = ownerOptions.value.find((item) => Number(item.userId) === Number(value))
  form.value.ownerName = option?.label || ''
}

function handlePatternChange(value) {
  const option = problemPatternOptions.value.find((item) => String(item.value) === String(value || '').trim())
  form.value.problemPatternName = option?.label || ''
}

watch(
  () => route.query.issueId,
  (value) => {
    // 雪花ID超出JS安全整数范围时后端以字符串透传，这里只做字符串校验，不做 Number() 转换避免精度丢失
    const issueId = String(value || '').trim()
    if (/^\d+$/.test(issueId) && issueId !== '0') {
      openIssueDetail(issueId)
    }
  },
  { immediate: true }
)

onMounted(() => {
  loadBaseOptions()
  getList()
})
</script>

<style scoped>
.ticket-issue-page {
  padding-bottom: 16px;
}

.issue-ticket-export-column-config {
  display: grid;
  grid-template-columns: repeat(2, minmax(0, 1fr));
  gap: 10px 16px;
}
</style>
