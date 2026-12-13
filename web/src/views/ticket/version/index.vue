<template>
  <div class="app-container list-page ticket-version-page">
    <el-form :model="queryParams" :inline="true" class="mb16">
      <el-form-item :label="$t('ticketPages.version.filter.project')">
        <el-select v-model="queryParams.projectId" clearable filterable :placeholder="$t('ticketPages.version.filter.allProjects')" style="width: 220px">
          <el-option v-for="item in projectOptions" :key="item.projectId" :label="item.projectName" :value="item.projectId" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketPages.version.filter.lifecycleStatus')">
        <el-select v-model="queryParams.lifecycleStatus" clearable :placeholder="$t('ticketPages.version.filter.allStatus')" style="width: 140px">
          <el-option v-for="item in lifecycleStatusOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketPages.knowledge.filter.keyword')">
        <el-input v-model="queryParams.keyword" clearable :placeholder="$t('ticketPages.version.filter.keywordPlaceholder')" style="width: 220px" @keyup.enter="handleQuery" />
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">{{ $t('common.button.search') }}</el-button>
        <el-button icon="Refresh" @click="resetQuery">{{ $t('common.button.reset') }}</el-button>
        <el-button type="primary" plain icon="Plus" v-hasPermi="['ticket:version:add']" @click="openVersionForm()">{{ $t('ticketPages.version.action.addVersion') }}</el-button>
      </el-form-item>
    </el-form>

    <div class="list-page__table">
      <el-table v-loading="loading" :data="versionList" border row-key="versionId" height="100%">
      <el-table-column :label="$t('ticketPages.version.table.project')" prop="projectName" min-width="150" show-overflow-tooltip />
      <el-table-column :label="$t('ticketPages.version.table.versionKey')" prop="versionKey" min-width="140" show-overflow-tooltip />
      <el-table-column :label="$t('ticketPages.version.table.versionName')" prop="versionName" min-width="160" show-overflow-tooltip />
      <el-table-column :label="$t('ticketPages.version.table.status')" width="100" align="center">
        <template #default="scope"><el-tag :type="versionStatusType(scope.row.lifecycleStatus)">{{ versionStatusLabel(scope.row.lifecycleStatus) }}</el-tag></template>
      </el-table-column>
      <el-table-column :label="$t('ticketPages.version.table.source')" prop="source" width="120" />
      <el-table-column :label="$t('ticketPages.version.table.plannedRelease')" prop="plannedReleaseAt" width="170" />
      <el-table-column :label="$t('ticketPages.version.table.defaultBranch')" prop="defaultBranch" min-width="150" show-overflow-tooltip />
      <el-table-column :label="$t('ticketPages.version.table.releaseCount')" width="100" align="center"><template #default="scope">{{ scope.row.releaseCount || 0 }}</template></el-table-column>
      <el-table-column :label="$t('ticketPages.common.actions')" width="220" fixed="right">
        <template #default="scope">
          <el-button link type="primary" icon="Edit" v-hasPermi="['ticket:version:edit']" @click="openVersionForm(scope.row)">{{ $t('ticketPages.version.action.maintain') }}</el-button>
          <el-button link type="primary" icon="Tickets" v-hasPermi="['ticket:version:list']" @click="openReleases(scope.row)">{{ $t('ticketPages.version.action.releaseRecords') }}</el-button>
        </template>
      </el-table-column>
    </el-table>
    </div>
    <div class="list-page__pager">
      <pagination v-show="total > 0" :total="total" v-model:page="queryParams.pageNum" v-model:limit="queryParams.pageSize" @pagination="getList" />
    </div>

    <el-dialog v-model="versionOpen" :title="versionForm.versionId ? $t('ticketPages.version.dialog.maintainTitle') : $t('ticketPages.version.dialog.addTitle')" width="680px" append-to-body destroy-on-close>
      <el-form ref="versionFormRef" :model="versionForm" :rules="versionRules" :label-width="labelWidth">
        <el-row :gutter="16">
          <el-col :span="12"><el-form-item :label="$t('ticketPages.version.filter.project')" prop="projectId"><el-select v-model="versionForm.projectId" filterable style="width: 100%" :disabled="Boolean(versionForm.versionId)" @change="syncVersionProject"><el-option v-for="item in projectOptions" :key="item.projectId" :label="item.projectName" :value="item.projectId" /></el-select></el-form-item></el-col>
          <el-col :span="12"><el-form-item :label="$t('ticketPages.version.table.versionKey')" prop="versionKey"><el-input v-model="versionForm.versionKey" maxlength="100" :disabled="Boolean(versionForm.versionId)" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item :label="$t('ticketPages.version.table.versionName')"><el-input v-model="versionForm.versionName" maxlength="200" :placeholder="$t('ticketPages.version.form.versionNamePlaceholder')" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item :label="$t('ticketPages.version.filter.lifecycleStatus')"><el-select v-model="versionForm.lifecycleStatus" style="width: 100%"><el-option v-for="item in lifecycleStatusOptions" :key="item.value" :label="item.label" :value="item.value" /></el-select></el-form-item></el-col>
          <el-col :span="12"><el-form-item :label="$t('ticketPages.version.table.plannedRelease')"><el-date-picker v-model="versionForm.plannedReleaseAt" type="datetime" value-format="YYYY-MM-DD HH:mm:ss" style="width: 100%" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item :label="$t('ticketPages.version.table.defaultBranch')"><el-input v-model="versionForm.defaultBranch" maxlength="200" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item :label="$t('ticketPages.version.form.optional')"><el-switch v-model="versionForm.enabled" /></el-form-item></el-col>
          <el-col :span="24"><el-form-item :label="$t('ticketPages.common.remark')"><el-input v-model="versionForm.remark" type="textarea" :rows="3" maxlength="1000" show-word-limit /></el-form-item></el-col>
        </el-row>
      </el-form>
      <template #footer><el-button @click="versionOpen = false">{{ $t('common.button.cancel') }}</el-button><el-button type="primary" :loading="savingVersion" @click="saveVersion">{{ $t('common.button.save') }}</el-button></template>
    </el-dialog>

    <el-dialog v-model="releaseOpen" :title="$t('ticketPages.version.releaseListTitle', { version: selectedVersion?.versionKey || '' })" width="920px" append-to-body>
      <div class="release-toolbar"><el-button type="primary" plain icon="Plus" v-hasPermi="['ticket:version:release']" @click="openReleaseForm()">{{ $t('ticketPages.version.action.registerRelease') }}</el-button></div>
      <el-table v-loading="releaseLoading" :data="releaseList" border max-height="420">
        <el-table-column :label="$t('ticketPages.logPullRecord.filter.environment')" prop="environment" width="120" />
        <el-table-column :label="$t('ticketPages.version.release.batch')" prop="batchNo" width="120" />
        <el-table-column :label="$t('ticketPages.version.table.status')" width="100"><template #default="scope"><el-tag :type="releaseStatusType(scope.row.releaseStatus)">{{ releaseStatusLabel(scope.row.releaseStatus) }}</el-tag></template></el-table-column>
        <el-table-column :label="$t('ticketPages.version.release.plannedTime')" prop="plannedReleaseAt" width="170" />
        <el-table-column :label="$t('ticketPages.version.release.releasedTime')" prop="releasedAt" width="170" />
        <el-table-column :label="$t('ticketPages.version.release.releaseBy')" prop="releaseBy" width="110" />
        <el-table-column :label="$t('ticketPages.common.remark')" prop="remark" min-width="160" show-overflow-tooltip />
        <el-table-column :label="$t('ticketPages.common.actions')" width="80"><template #default="scope"><el-button link type="primary" v-hasPermi="['ticket:version:release']" @click="openReleaseForm(scope.row)">{{ $t('common.button.edit') }}</el-button></template></el-table-column>
      </el-table>
      <el-alert class="release-tip" type="info" :closable="false" show-icon :title="$t('ticketPages.version.release.tip')" />
    </el-dialog>

    <el-dialog v-model="releaseFormOpen" :title="releaseForm.releaseId ? $t('ticketPages.version.release.editTitle') : $t('ticketPages.version.action.registerRelease')" width="620px" append-to-body destroy-on-close>
      <el-form ref="releaseFormRef" :model="releaseForm" :rules="releaseRules" :label-width="labelWidth">
        <el-row :gutter="16">
          <el-col :span="12"><el-form-item :label="$t('ticketPages.logPullRecord.filter.environment')" prop="environment"><el-input v-model="releaseForm.environment" maxlength="64" placeholder="production" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item :label="$t('ticketPages.version.release.batch')"><el-input v-model="releaseForm.batchNo" maxlength="64" placeholder="default" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item :label="$t('ticketPages.version.release.releaseStatus')"><el-select v-model="releaseForm.releaseStatus" style="width: 100%"><el-option v-for="item in releaseStatusOptions" :key="item.value" :label="item.label" :value="item.value" /></el-select></el-form-item></el-col>
          <el-col :span="12"><el-form-item :label="$t('ticketPages.version.release.plannedTime')"><el-date-picker v-model="releaseForm.plannedReleaseAt" type="datetime" value-format="YYYY-MM-DD HH:mm:ss" style="width: 100%" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item :label="$t('ticketPages.version.release.releasedTime')"><el-date-picker v-model="releaseForm.releasedAt" type="datetime" value-format="YYYY-MM-DD HH:mm:ss" style="width: 100%" /></el-form-item></el-col>
          <el-col :span="12"><el-form-item :label="$t('ticketPages.version.release.rollbackTime')"><el-date-picker v-model="releaseForm.rollbackAt" type="datetime" value-format="YYYY-MM-DD HH:mm:ss" style="width: 100%" /></el-form-item></el-col>
          <el-col :span="24"><el-form-item label="CI/CD"><el-input v-model="releaseForm.ciUrl" maxlength="1000" /></el-form-item></el-col>
          <el-col :span="24"><el-form-item :label="$t('ticketPages.version.release.releaseNote')"><el-input v-model="releaseForm.remark" type="textarea" :rows="3" maxlength="1000" show-word-limit /></el-form-item></el-col>
        </el-row>
      </el-form>
      <template #footer><el-button @click="releaseFormOpen = false">{{ $t('common.button.cancel') }}</el-button><el-button type="primary" :loading="savingRelease" @click="saveRelease">{{ $t('common.button.save') }}</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup name="TicketVersion">
import { useI18n } from 'vue-i18n'
import { listTicketProjectOptions } from '@/api/ticket/ticket'
import { addTicketVersion, addTicketVersionRelease, listTicketVersionReleases, listTicketVersions, updateTicketVersion, updateTicketVersionRelease } from '@/api/ticket/version'

const { proxy } = getCurrentInstance()
const { t } = useI18n()
// 表单 label 宽度：英文文案比中文长，按当前语言动态调整
const labelWidth = computed(() => (proxy?.$i18n?.locale === 'en' ? '150px' : '100px'))
const loading = ref(false)
const savingVersion = ref(false)
const savingRelease = ref(false)
const releaseLoading = ref(false)
const versionOpen = ref(false)
const releaseOpen = ref(false)
const releaseFormOpen = ref(false)
const versionList = ref([])
const releaseList = ref([])
const projectOptions = ref([])
const total = ref(0)
const selectedVersion = ref(null)
const queryParams = ref({ pageNum: 1, pageSize: 10, projectId: undefined, lifecycleStatus: undefined, keyword: '' })
const versionForm = ref(createVersionForm())
const releaseForm = ref(createReleaseForm())
const versionRules = { projectId: [{ required: true, message: () => t('ticketPages.version.rule.projectRequired'), trigger: 'change' }], versionKey: [{ required: true, message: () => t('ticketPages.version.rule.versionKeyRequired'), trigger: 'blur' }] }
const releaseRules = { environment: [{ required: true, message: () => t('ticketPages.version.rule.environmentRequired'), trigger: 'blur' }] }

// 生命周期状态/发布状态选项：value 为逻辑值保持不变，label 用 getter 实时翻译
const lifecycleStatusOptions = [
  { value: 'discovered', get label() { return t('ticketPages.version.status.discovered') } },
  { value: 'confirmed', get label() { return t('ticketPages.version.status.confirmed') } },
  { value: 'deprecated', get label() { return t('ticketPages.version.status.deprecated') } },
];
const releaseStatusOptions = [
  { value: 'planned', get label() { return t('ticketPages.version.releaseStatus.planned') } },
  { value: 'released', get label() { return t('ticketPages.version.releaseStatus.released') } },
  { value: 'rolled_back', get label() { return t('ticketPages.version.releaseStatus.rolled_back') } },
];
// 标签映射同样走 getter，保证切换语言即时生效
const lifecycleStatusMap = new Proxy({}, { get: (target, key) => lifecycleStatusOptions.find(item => item.value === key)?.label });
const releaseStatusMap = new Proxy({}, { get: (target, key) => releaseStatusOptions.find(item => item.value === key)?.label });

function createVersionForm() { return { versionId: undefined, projectId: undefined, projectName: '', versionKey: '', versionName: '', lifecycleStatus: 'confirmed', plannedReleaseAt: undefined, defaultBranch: '', enabled: true, remark: '' } }
function createReleaseForm() { return { releaseId: undefined, versionId: selectedVersion.value?.versionId, environment: 'production', batchNo: 'default', releaseStatus: 'planned', plannedReleaseAt: undefined, releasedAt: undefined, rollbackAt: undefined, ciUrl: '', remark: '' } }
function versionStatusLabel(value) { return lifecycleStatusMap[value] || value || '-' }
function versionStatusType(value) { return value === 'confirmed' ? 'success' : value === 'deprecated' ? 'info' : 'warning' }
function releaseStatusLabel(value) { return releaseStatusMap[value] || value || '-' }
function releaseStatusType(value) { return value === 'released' ? 'success' : value === 'rolled_back' ? 'danger' : 'warning' }
function loadProjects() { return listTicketProjectOptions().then(response => { projectOptions.value = response.data || [] }) }
function getList() { loading.value = true; listTicketVersions(queryParams.value).then(response => { versionList.value = response.rows || []; total.value = response.total || 0 }).finally(() => { loading.value = false }) }
function handleQuery() { queryParams.value.pageNum = 1; getList() }
function resetQuery() { queryParams.value = { pageNum: 1, pageSize: 10, projectId: undefined, lifecycleStatus: undefined, keyword: '' }; handleQuery() }
function syncVersionProject(projectId) { const project = projectOptions.value.find(item => item.projectId === projectId); versionForm.value.projectName = project?.projectName || '' }
function openVersionForm(row) { versionForm.value = row ? { ...createVersionForm(), ...row } : createVersionForm(); versionOpen.value = true }
function saveVersion() { proxy.$refs.versionFormRef.validate(valid => { if (!valid) return; savingVersion.value = true; const request = versionForm.value.versionId ? updateTicketVersion(versionForm.value) : addTicketVersion(versionForm.value); request.then(() => { proxy.$modal.msgSuccess(t('ticketPages.version.msg.saved')); versionOpen.value = false; getList() }).finally(() => { savingVersion.value = false }) }) }
function openReleases(row) { selectedVersion.value = row; releaseOpen.value = true; loadReleases() }
function loadReleases() { if (!selectedVersion.value?.versionId) return; releaseLoading.value = true; listTicketVersionReleases(selectedVersion.value.versionId).then(response => { releaseList.value = response.data || [] }).finally(() => { releaseLoading.value = false }) }
function openReleaseForm(row) { releaseForm.value = row ? { ...createReleaseForm(), ...row, versionId: selectedVersion.value.versionId } : createReleaseForm(); releaseFormOpen.value = true }
function saveRelease() { proxy.$refs.releaseFormRef.validate(valid => { if (!valid) return; savingRelease.value = true; const request = releaseForm.value.releaseId ? updateTicketVersionRelease(releaseForm.value) : addTicketVersionRelease(releaseForm.value); request.then(() => { proxy.$modal.msgSuccess(t('ticketPages.version.msg.releaseSaved')); releaseFormOpen.value = false; loadReleases(); getList() }).finally(() => { savingRelease.value = false }) }) }

loadProjects()
getList()
</script>

<style scoped>
.mb16 { margin-bottom: 16px; }
.release-toolbar { margin-bottom: 12px; }
.release-tip { margin-top: 12px; }
</style>
