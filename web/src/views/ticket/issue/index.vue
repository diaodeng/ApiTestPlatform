<template>
  <div class="app-container ticket-issue-page">
    <el-form ref="queryRef" :model="queryParams" :inline="true" v-show="showSearch" class="mb8">
      <el-form-item label="关键字" prop="keyword">
        <el-input
          v-model="queryParams.keyword"
          placeholder="编号/标题/摘要"
          clearable
          style="width: 240px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item label="问题编号" prop="issueNo">
        <el-input
          v-model="queryParams.issueNo"
          placeholder="问题实例编号"
          clearable
          style="width: 180px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item label="问题标题" prop="title">
        <el-input
          v-model="queryParams.title"
          placeholder="问题标题"
          clearable
          style="width: 220px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item label="状态" prop="status">
        <el-select v-model="queryParams.status" placeholder="全部" clearable style="width: 150px">
          <el-option v-for="item in issueStatusOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
      </el-form-item>
      <el-form-item label="项目" prop="projectId">
        <el-select v-model="queryParams.projectId" placeholder="全部" clearable filterable style="width: 180px">
          <el-option v-for="item in projectOptions" :key="item.projectId" :label="item.projectName" :value="item.projectId" />
        </el-select>
      </el-form-item>
      <el-form-item label="模块" prop="moduleId">
        <el-select v-model="queryParams.moduleId" placeholder="全部" clearable filterable style="width: 220px">
          <el-option
            v-for="item in queryModuleOptions"
            :key="item.moduleId"
            :label="buildModuleOptionLabel(item)"
            :value="item.moduleId"
          />
        </el-select>
      </el-form-item>
      <el-form-item label="负责人" prop="ownerId">
        <el-select v-model="queryParams.ownerId" placeholder="全部" clearable filterable style="width: 180px">
          <el-option v-for="item in ownerOptions" :key="item.userId" :label="item.label" :value="item.userId" />
        </el-select>
      </el-form-item>
      <el-form-item label="细分问题" prop="problemPatternCode">
        <el-select v-model="queryParams.problemPatternCode" placeholder="全部" clearable filterable style="width: 220px">
          <el-option
            v-for="item in problemPatternOptions"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">搜索</el-button>
        <el-button icon="Refresh" @click="resetQuery">重置</el-button>
      </el-form-item>
    </el-form>

    <el-row :gutter="10" class="mb8">
      <el-col :span="1.5">
        <el-button type="primary" plain icon="Plus" @click="handleAdd" v-hasPermi="['ticket:issue:add']">
          新增问题实例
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
          导出工单
        </el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button plain icon="Setting" @click="columnConfigOpen = true">列设置</el-button>
      </el-col>
      <right-toolbar v-model:showSearch="showSearch" @queryTable="getList" />
    </el-row>

    <el-table v-loading="loading" :data="issueList" row-key="issueId" @selection-change="handleIssueSelectionChange" @row-dblclick="handleDetail">
      <el-table-column type="selection" width="48" align="center" fixed="left" />
      <el-table-column v-if="isIssueColumnVisible('issueNo')" label="问题编号" prop="issueNo" width="180" show-overflow-tooltip />
      <el-table-column v-if="isIssueColumnVisible('title')" label="问题标题" prop="title" min-width="220" show-overflow-tooltip />
      <el-table-column v-if="isIssueColumnVisible('status')" label="状态" prop="status" width="100" align="center">
        <template #default="scope">
          <el-tag :type="getIssueStatusTagType(scope.row.status)">{{ formatIssueStatus(scope.row.status) }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column v-if="isIssueColumnVisible('severity')" label="严重等级" prop="severity" width="110" show-overflow-tooltip>
        <template #default="scope">{{ formatSeverity(scope.row.severity) }}</template>
      </el-table-column>
      <el-table-column v-if="isIssueColumnVisible('projectName')" label="项目" prop="projectName" min-width="160" show-overflow-tooltip />
      <el-table-column v-if="isIssueColumnVisible('moduleName')" label="模块" prop="moduleName" min-width="180" show-overflow-tooltip />
      <el-table-column v-if="isIssueColumnVisible('rootCauseType')" label="根因分类" prop="rootCauseType" min-width="150" show-overflow-tooltip>
        <template #default="scope">{{ formatRootCauseType(scope.row.rootCauseType) }}</template>
      </el-table-column>
      <el-table-column v-if="isIssueColumnVisible('problemPatternName')" label="细分问题" prop="problemPatternName" min-width="180" show-overflow-tooltip />
      <el-table-column v-if="isIssueColumnVisible('ownerName')" label="负责人" prop="ownerName" min-width="140" show-overflow-tooltip />
      <el-table-column v-if="isIssueColumnVisible('affectedTicketCount')" label="影响工单数" prop="affectedTicketCount" width="110" align="center" />
      <el-table-column v-if="isIssueColumnVisible('updateTime')" label="更新时间" prop="updateTime" width="170">
        <template #default="scope">{{ parseTime(scope.row.updateTime) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="310" fixed="right">
        <template #default="scope">
          <el-button link type="primary" icon="View" @click="handleDetail(scope.row)" v-hasPermi="['ticket:issue:query']">
            详情
          </el-button>
          <el-button link type="primary" icon="Edit" @click="handleEdit(scope.row)" v-hasPermi="['ticket:issue:edit']">
            编辑
          </el-button>
          <el-button link type="primary" icon="Connection" @click="openIssueBindTickets(scope.row)" v-hasPermi="['ticket:issue:bind']">
            绑定工单
          </el-button>
          <el-button link type="danger" icon="Delete" @click="handleDelete(scope.row)" v-hasPermi="['ticket:issue:delete']">
            删除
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
      <el-form ref="formRef" :model="form" :rules="rules" label-width="110px">
        <el-row :gutter="16">
          <el-col :span="12">
            <el-form-item label="问题编号" prop="issueNo">
              <el-input v-model="form.issueNo" placeholder="不填则自动生成" :disabled="isEdit" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="状态" prop="status">
              <el-select v-model="form.status" style="width: 100%">
                <el-option v-for="item in issueStatusOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="标题" prop="title">
              <el-input v-model="form.title" maxlength="500" show-word-limit />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="严重等级" prop="severity">
              <el-select v-model="form.severity" clearable filterable style="width: 100%">
                <el-option v-for="item in severityOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item label="摘要" prop="summary">
              <el-input v-model="form.summary" type="textarea" :rows="4" maxlength="4000" show-word-limit />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="项目" prop="projectId">
              <el-select v-model="form.projectId" placeholder="请选择项目" clearable filterable style="width: 100%" @change="handleFormProjectChange">
                <el-option v-for="item in projectOptions" :key="item.projectId" :label="item.projectName" :value="item.projectId" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="项目名称">
              <el-input v-model="form.projectName" disabled />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="模块" prop="moduleId">
              <el-select v-model="form.moduleId" placeholder="请选择模块" clearable filterable style="width: 100%" @change="handleFormModuleChange">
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
            <el-form-item label="模块名称">
              <el-input v-model="form.moduleName" disabled />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="根因分类" prop="rootCauseType">
              <el-select v-model="form.rootCauseType" clearable filterable style="width: 100%">
                <el-option v-for="item in rootCauseTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="细分问题" prop="problemPatternCode">
              <el-select v-model="form.problemPatternCode" clearable filterable style="width: 100%" @change="handlePatternChange">
                <el-option v-for="item in problemPatternOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="细分问题名称">
              <el-input v-model="form.problemPatternName" disabled />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="负责人" prop="ownerId">
              <el-select v-model="form.ownerId" placeholder="请选择负责人" clearable filterable style="width: 100%" @change="handleOwnerChange">
                <el-option v-for="item in ownerOptions" :key="item.userId" :label="item.label" :value="item.userId" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="负责人名称">
              <el-input v-model="form.ownerName" disabled />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item label="备注">
              <el-input v-model="form.remark" type="textarea" :rows="3" maxlength="1000" show-word-limit />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <el-button @click="open = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitForm">保存</el-button>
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
      :title="`绑定工单到问题实例${issueBindDialogContext.issueNo ? ' ' + issueBindDialogContext.issueNo : ''}`"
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
      title="导出问题实例关联工单"
      width="580px"
      append-to-body
    >
      <el-alert
        :title="`已选择 ${selectedIssueRows.length} 个问题实例，将导出其关联工单。`"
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
        <el-button @click="resetIssueTicketExportColumns">恢复默认（全选）</el-button>
        <el-button @click="issueTicketExportDialogOpen = false">取消</el-button>
        <el-button type="primary" :loading="issueTicketExporting" @click="doExportIssueTickets">导出</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="columnConfigOpen" title="列设置" width="520px" append-to-body>
      <el-checkbox-group v-model="visibleIssueColumnKeys">
        <el-row :gutter="12">
          <el-col v-for="item in issueColumnOptions" :key="item.key" :span="12" class="mb8">
            <el-checkbox :label="item.key" :disabled="item.required">{{ item.label }}</el-checkbox>
          </el-col>
        </el-row>
      </el-checkbox-group>
      <template #footer>
        <el-button @click="resetIssueColumnConfig">恢复默认</el-button>
        <el-button @click="columnConfigOpen = false">取消</el-button>
        <el-button type="primary" :loading="savingColumnConfig" @click="saveIssueColumnConfig">保存</el-button>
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

const { proxy } = getCurrentInstance()
const route = useRoute()
const router = useRouter()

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

const issueColumnOptions = [
  { key: 'issueNo', label: '问题编号', required: true },
  { key: 'title', label: '问题标题', required: true },
  { key: 'status', label: '状态', required: true },
  { key: 'severity', label: '严重等级' },
  { key: 'projectName', label: '项目' },
  { key: 'moduleName', label: '模块' },
  { key: 'rootCauseType', label: '根因分类' },
  { key: 'problemPatternName', label: '细分问题' },
  { key: 'ownerName', label: '负责人' },
  { key: 'affectedTicketCount', label: '影响工单数' },
  { key: 'updateTime', label: '更新时间' },
]
const defaultIssueColumnKeys = issueColumnOptions.map((item) => item.key)
const requiredIssueColumnKeys = issueColumnOptions.filter((item) => item.required).map((item) => item.key)

const issueStatusOptions = [
  { label: '未开始', value: 'open', type: 'info' },
  { label: '处理中', value: 'processing', type: 'warning' },
  { label: '已解决', value: 'resolved', type: 'success' },
  { label: '已关闭', value: 'closed', type: 'success' },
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
  title: [{ required: true, message: '问题标题不能为空', trigger: 'blur' }],
}

const queryModuleOptions = computed(() => filterModules(queryParams.value.projectId))
const formModuleOptions = computed(() => filterModules(form.value.projectId))

const dialogTitle = computed(() => (isEdit.value ? '修改问题实例' : '新增问题实例'))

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
      label: storedName || `用户${ownerId}`,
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
    remark: '问题实例列表显示列配置',
  })
    .then(() => {
      columnConfigOpen.value = false
      proxy.$modal.msgSuccess('保存成功')
    })
    .finally(() => {
      savingColumnConfig.value = false
    })
}

// 问题实例导出工单列配置（必须包含问题编号、问题名）
const issueTicketExportColumnOptions = [
  { key: 'issueNo', label: '问题编号', required: true },
  { key: 'issueTitle', label: '问题名', required: true },
  { key: 'ticketNo', label: '工单编号' },
  { key: 'title', label: '标题' },
  { key: 'ticketUrl', label: 'URL' },
  { key: 'status', label: '状态' },
  { key: 'project', label: '项目' },
  { key: 'moduleName', label: '模块' },
  { key: 'issueType', label: '工单类型' },
  { key: 'isProblem', label: '问题性质' },
  { key: 'rootCauseType', label: '根因分类' },
  { key: 'solutionType', label: '解决方式' },
  { key: 'resolution', label: '关闭结果' },
  { key: 'problemPattern', label: '细分问题' },
  { key: 'customerPriority', label: '对方优先级' },
  { key: 'internalPriority', label: '内部优先级' },
  { key: 'source', label: '来源' },
  { key: 'firstLineAssigneeName', label: '1线人员' },
  { key: 'internalOwnerName', label: '内部负责人' },
  { key: 'currentAssigneeName', label: '当前处理人' },
  { key: 'submitTime', label: '工单提交时间' },
  { key: 'firstResponseAt', label: '首次响应时间' },
  { key: 'processedAt', label: '处理完成时间' },
  { key: 'createTime', label: '创建时间' },
];

function handleIssueSelectionChange(selection) {
  selectedIssueRows.value = selection || [];
}

function resetIssueTicketExportColumns() {
  issueTicketExportColumnKeys.value = issueTicketExportColumnOptions.map((item) => item.key);
}

function openIssueTicketExportDialog() {
  if (!selectedIssueRows.value.length) {
    proxy.$modal.msgWarning('请先选择问题实例');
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
      throw new Error(errorBody.msg || '导出失败');
    }
    const filename = '问题实例关联工单导出.xlsx';
    saveAs(blob, filename);
    proxy.$modal.msgSuccess('导出成功');
    issueTicketExportDialogOpen.value = false;
  } catch (error) {
    const msg = error?.response?.data?.msg || error?.message || '导出失败';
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
    ? `该实例已绑定 ${affectedCount} 张工单，删除后将自动解除这些工单的归因（工单本身不受影响）。`
    : '该实例暂未绑定工单。'
  proxy.$modal
    .confirm(`是否确认删除问题实例【${row.issueNo || row.issueId}】${row.title || ''}？${boundHint}删除后不可恢复。`)
    .then(() => {
      loading.value = true
      return deleteTicketIssue(row.issueId).then((response) => {
        proxy.$modal.msgSuccess(response.msg || '删除成功')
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
    proxy.$modal.msgWarning('问题实例ID无效')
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
    proxy.$modal.msgWarning('问题标题不能为空')
    return
  }
  const payload = Object.fromEntries(
    Object.entries(form.value).filter(([, value]) => value !== '' && value !== undefined && value !== null)
  )
  saving.value = true
  const request = isEdit.value ? updateTicketIssue(payload) : addTicketIssue(payload)
  request.then((response) => {
    proxy.$modal.msgSuccess(isEdit.value ? '问题实例更新成功' : '问题实例创建成功')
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
