<template>
  <div class="app-container credential-page">
    <el-tabs v-model="activeTab" class="credential-tabs">
      <el-tab-pane name="credentials">
        <template #label><span>{{ $t('sysAdmin.credential.tabCredentials') }}</span></template>
        <el-form :model="credentialQueryParams" ref="credentialQueryRef" :inline="true" label-width="68px" class="query-form">
          <el-form-item :label="$t('sysAdmin.aiPrompt.keyword')" prop="keyword">
            <el-input v-model="credentialQueryParams.keyword" :placeholder="$t('sysAdmin.credential.namePlaceholder')" clearable style="width: 180px" @keyup.enter="handleCredentialQuery" />
          </el-form-item>
          <el-form-item :label="$t('sysAdmin.credential.authMode')" prop="authMode">
            <el-select v-model="credentialQueryParams.authMode" :placeholder="$t('sysAdmin.common.all')" clearable style="width: 150px">
              <el-option v-for="item in authModes" :key="item.value" :label="item.label" :value="item.value" />
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('sysAdmin.credential.refreshStatus')" prop="lastRefreshStatus">
            <el-select v-model="credentialQueryParams.lastRefreshStatus" :placeholder="$t('sysAdmin.common.all')" clearable style="width: 130px">
              <el-option v-for="item in refreshStatuses" :key="item.value" :label="item.label" :value="item.value" />
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('sysAdmin.common.enabled')" prop="enabled">
            <el-select v-model="credentialQueryParams.enabled" :placeholder="$t('sysAdmin.common.all')" clearable style="width: 100px">
              <el-option :label="$t('sysAdmin.common.yes')" :value="true" /><el-option :label="$t('sysAdmin.common.no')" :value="false" />
            </el-select>
          </el-form-item>
          <el-form-item>
            <el-button type="primary" icon="Search" @click="handleCredentialQuery">{{ $t('sysAdmin.common.search') }}</el-button>
            <el-button icon="Refresh" @click="resetCredentialQuery">{{ $t('sysAdmin.common.reset') }}</el-button>
          </el-form-item>
        </el-form>
        <div class="table-toolbar">
          <el-button v-hasPermi="['system:credential:add']" type="primary" icon="Plus" @click="openCredential()">{{ $t('sysAdmin.credential.addCredential') }}</el-button>
        </div>
        <el-table v-loading="credentialLoading" :data="credentials" border>
          <el-table-column prop="credentialId" label="ID" width="100" />
          <el-table-column prop="credentialName" :label="$t('sysAdmin.credential.credentialName')" min-width="160" show-overflow-tooltip />
          <el-table-column :label="$t('sysAdmin.credential.type')" width="140"><template #default="{ row }">{{ credentialTypeLabel(row.credentialType) }}</template></el-table-column>
          <el-table-column :label="$t('sysAdmin.credential.authMode')" width="140"><template #default="{ row }">{{ authModeLabel(row.authMode) }}</template></el-table-column>
          <el-table-column prop="secretMask" :label="$t('sysAdmin.credential.secretField')" min-width="140" show-overflow-tooltip />
          <el-table-column :label="$t('sysAdmin.credential.refreshStatus')" width="110">
            <template #default="{ row }">
              <el-tag :type="refreshStatusTagType(row.lastRefreshStatus)">{{ refreshStatusLabel(row.lastRefreshStatus) }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="$t('sysAdmin.credential.failReason')" min-width="200" show-overflow-tooltip>
            <template #default="{ row }">{{ row.lastRefreshStatus === 'failed' ? row.lastRefreshMessage || '-' : '' }}</template>
          </el-table-column>
          <el-table-column :label="$t('sysAdmin.credential.autoRefresh')" width="170">
            <template #default="{ row }">
              <el-tag v-if="row.autoRefreshEnabled" type="success">{{ $t('sysAdmin.credential.everyNSeconds', { n: row.refreshIntervalSec }) }}</el-tag>
              <el-tag v-else :type="supportsAutoRefreshMode(row.authMode) ? 'warning' : 'info'">{{ supportsAutoRefreshMode(row.authMode) ? $t('sysAdmin.credential.notEnabled') : $t('sysAdmin.credential.notSupported') }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="$t('sysAdmin.credential.lastRefresh')" width="160">
            <template #default="{ row }">
              <span v-if="row.lastRefreshTime">{{ formatTime(row.lastRefreshTime) }}</span>
              <span v-else>-</span>
            </template>
          </el-table-column>
          <el-table-column :label="$t('sysAdmin.common.enabled')" width="80"><template #default="{ row }"><el-tag :type="row.enabled ? 'success' : 'info'">{{ row.enabled ? $t('sysAdmin.common.yes') : $t('sysAdmin.common.no') }}</el-tag></template></el-table-column>
          <el-table-column :label="$t('sysAdmin.common.operation')" width="190" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" @click="openCredential(row)">{{ $t('sysAdmin.common.edit') }}</el-button>
              <el-button v-if="row.authMode.startsWith('http_')" link type="primary" @click="refresh(row)">{{ $t('sysAdmin.common.refresh') }}</el-button>
              <el-button v-if="row.authMode === 'browser_refresh'" link type="primary" :loading="browserRefreshingId === row.credentialId" @click="refreshBrowser(row)">{{ $t('sysAdmin.common.refresh') }}</el-button>
              <el-button link type="danger" @click="removeCredential(row)">{{ $t('sysAdmin.common.delete') }}</el-button>
            </template>
          </el-table-column>
        </el-table>
        <pagination v-show="credentialTotal > 0" :total="credentialTotal" v-model:page="credentialQueryParams.pageNum" v-model:limit="credentialQueryParams.pageSize" @pagination="loadCredentials" />
      </el-tab-pane>

      <el-tab-pane name="bindings" lazy>
        <template #label><span>{{ $t('sysAdmin.credential.tabBindings') }}</span></template>
        <el-form :model="bindingQueryParams" ref="bindingQueryRef" :inline="true" label-width="68px" class="query-form">
          <el-form-item :label="$t('sysAdmin.aiPrompt.keyword')" prop="keyword">
            <el-input v-model="bindingQueryParams.keyword" :placeholder="$t('sysAdmin.credential.bindingNamePlaceholder')" clearable style="width: 180px" @keyup.enter="handleBindingQuery" />
          </el-form-item>
          <el-form-item :label="$t('sysAdmin.credential.businessType')" prop="businessType">
            <el-select v-model="bindingQueryParams.businessType" :placeholder="$t('sysAdmin.common.all')" clearable style="width: 150px">
              <el-option v-for="item in businessTypes" :key="item.value" :label="item.label" :value="item.value" />
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('sysAdmin.credential.projectionType')" prop="projectionType">
            <el-select v-model="bindingQueryParams.projectionType" :placeholder="$t('sysAdmin.common.all')" clearable style="width: 180px">
              <el-option v-for="item in projectionOptions" :key="item.value" :label="item.label" :value="item.value" />
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('sysAdmin.common.enabled')" prop="enabled">
            <el-select v-model="bindingQueryParams.enabled" :placeholder="$t('sysAdmin.common.all')" clearable style="width: 100px">
              <el-option :label="$t('sysAdmin.common.yes')" :value="true" /><el-option :label="$t('sysAdmin.common.no')" :value="false" />
            </el-select>
          </el-form-item>
          <el-form-item>
            <el-button type="primary" icon="Search" @click="handleBindingQuery">{{ $t('sysAdmin.common.search') }}</el-button>
            <el-button icon="Refresh" @click="resetBindingQuery">{{ $t('sysAdmin.common.reset') }}</el-button>
          </el-form-item>
        </el-form>
        <div class="table-toolbar">
          <el-button v-hasPermi="['system:credential:add']" type="primary" icon="Plus" @click="openBinding()">{{ $t('sysAdmin.credential.addBinding') }}</el-button>
        </div>
        <el-table v-loading="bindingLoading" :data="bindings" border>
          <el-table-column prop="bindingId" label="ID" width="100" />
          <el-table-column prop="bindingName" :label="$t('sysAdmin.credential.bindingName')" min-width="180" show-overflow-tooltip />
          <el-table-column :label="$t('sysAdmin.credential.businessType')" width="140"><template #default="{ row }">{{ businessTypeLabel(row.businessType) }}</template></el-table-column>
          <el-table-column prop="credentialName" :label="$t('sysAdmin.credential.credential')" min-width="180" show-overflow-tooltip />
          <el-table-column :label="$t('sysAdmin.credential.projectionType')" width="150"><template #default="{ row }">{{ projectionTypeLabel(row.projectionType) }}</template></el-table-column>
          <el-table-column :label="$t('sysAdmin.credential.writeback')" width="80"><template #default="{ row }"><el-tag :type="row.writebackEnabled ? 'warning' : 'info'">{{ row.writebackEnabled ? $t('sysAdmin.credential.writebackAllowed') : $t('sysAdmin.credential.writebackClosed') }}</el-tag></template></el-table-column>
          <el-table-column :label="$t('sysAdmin.common.enabled')" width="80"><template #default="{ row }"><el-tag :type="row.enabled ? 'success' : 'info'">{{ row.enabled ? $t('sysAdmin.common.yes') : $t('sysAdmin.common.no') }}</el-tag></template></el-table-column>
          <el-table-column :label="$t('sysAdmin.common.operation')" width="150" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" @click="openBinding(row)">{{ $t('sysAdmin.common.edit') }}</el-button>
              <el-button link type="danger" @click="removeBinding(row)">{{ $t('sysAdmin.common.delete') }}</el-button>
            </template>
          </el-table-column>
        </el-table>
        <pagination v-show="bindingTotal > 0" :total="bindingTotal" v-model:page="bindingQueryParams.pageNum" v-model:limit="bindingQueryParams.pageSize" @pagination="loadBindings" />
      </el-tab-pane>

      <el-tab-pane name="notify" lazy>
        <template #label><span>{{ $t('sysAdmin.credential.tabNotify') }}</span></template>
        <CredentialNotifyCard />
      </el-tab-pane>
    </el-tabs>

    <CredentialDialog ref="credentialDialogRef" @saved="loadAll" />

    <el-dialog v-model="bindingOpen" :title="bindingForm.bindingId ? $t('sysAdmin.credential.editBinding') : $t('sysAdmin.credential.addBinding')" width="680px" append-to-body>
      <el-form :model="bindingForm" label-width="120px">
        <el-form-item :label="$t('sysAdmin.credential.bindingName')" required><el-input v-model="bindingForm.bindingName" /></el-form-item>
        <el-form-item :label="$t('sysAdmin.credential.credential')" required><el-select v-model="bindingForm.credentialId" filterable style="width: 100%"><el-option v-for="item in credentialOptions" :key="item.credentialId" :label="`${item.credentialName}（${credentialTypeLabel(item.credentialType)}）`" :value="item.credentialId" /></el-select></el-form-item>
        <el-row :gutter="16">
          <el-col :span="12"><el-form-item :label="$t('sysAdmin.credential.businessType')"><el-select v-model="bindingForm.businessType" style="width: 100%" @change="resetProjection"><el-option v-for="item in businessTypes" :key="item.value" :label="item.label" :value="item.value" /></el-select></el-form-item></el-col>
          <el-col :span="12"><el-form-item :label="$t('sysAdmin.credential.projectionType')"><el-select v-model="bindingForm.projectionType" style="width: 100%"><el-option v-for="item in bindingProjections" :key="item.value" :label="item.label" :value="item.value" /></el-select></el-form-item></el-col>
        </el-row>
        <el-form-item :label="$t('sysAdmin.credential.targetUrl')"><el-input v-model="bindingForm.targetUrl" /></el-form-item>
        <el-form-item :label="$t('sysAdmin.credential.allowedHosts')"><el-input v-model="targetHostPatternsText" :placeholder="$t('sysAdmin.credential.allowedHostsPlaceholder')" /></el-form-item>
        <el-form-item :label="$t('sysAdmin.credential.sharingMode')"><el-select v-model="bindingForm.sharingMode" style="width: 100%"><el-option v-for="item in sharingModes" :key="item.value" :label="item.label" :value="item.value" /></el-select></el-form-item>
        <el-form-item v-if="bindingForm.businessType === 'web_case'" :label="$t('sysAdmin.credential.allowWriteback')"><el-switch v-model="bindingForm.writebackEnabled" /><span class="ml8 unit-text">{{ $t('sysAdmin.credential.writebackTip') }}</span></el-form-item>
        <el-form-item :label="$t('sysAdmin.common.enabled')"><el-switch v-model="bindingForm.enabled" /></el-form-item>
        <el-form-item :label="$t('sysAdmin.common.remark')"><el-input v-model="bindingForm.remark" /></el-form-item>
      </el-form>
      <template #footer><el-button @click="bindingOpen = false">{{ $t('sysAdmin.common.cancel') }}</el-button><el-button type="primary" @click="saveBinding">{{ $t('sysAdmin.common.save') }}</el-button></template>
    </el-dialog>
  </div>
</template>

<script setup name="Credential">
import {
  addCredentialBinding,
  delCredential,
  delCredentialBinding,
  listCredentialBindings,
  listCredentials,
  refreshBrowserCredential,
  refreshCredential,
  updateCredentialBinding,
} from '@/api/system/credential'
import CredentialDialog from './components/CredentialDialog.vue'
import CredentialNotifyCard from './components/CredentialNotifyCard.vue'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
const { proxy } = getCurrentInstance()
const activeTab = ref('credentials')
const credentialLoading = ref(false)
const bindingLoading = ref(false)
const credentials = ref([])
const bindings = ref([])
const credentialTotal = ref(0)
const bindingTotal = ref(0)
const credentialDialogRef = ref()
const bindingOpen = ref(false)
const targetHostPatternsText = ref('')
const credentialQueryRef = ref()
const bindingQueryRef = ref()

const credentialQueryParams = ref({ pageNum: 1, pageSize: 10, keyword: '', authMode: undefined, lastRefreshStatus: undefined, enabled: undefined })
const bindingQueryParams = ref({ pageNum: 1, pageSize: 10, keyword: '', businessType: undefined, projectionType: undefined, enabled: undefined })

// 选项数组的 label 为展示文案走 i18n（computed 保持响应式），value 为后端枚举保持原样
const credentialTypes = computed(() => [
  { value: 'browser_storage', label: t('sysAdmin.credential.typeBrowserStorage') }, { value: 'http_cookie', label: t('sysAdmin.credential.typeHttpCookie') },
  { value: 'http_token', label: t('sysAdmin.credential.typeHttpToken') }, { value: 'http_api_key', label: t('sysAdmin.credential.typeApiKey') }, { value: 'http_header', label: t('sysAdmin.credential.typeHttpHeader') },
  { value: 'basic_auth', label: t('sysAdmin.credential.typeBasicAuth') },
])
const authModes = computed(() => [
  { value: 'manual', label: t('sysAdmin.credential.modeManual') }, { value: 'http_login', label: t('sysAdmin.credential.modeHttpLogin') }, { value: 'http_refresh', label: t('sysAdmin.credential.modeHttpRefresh') },
  { value: 'browser_login', label: t('sysAdmin.credential.modeBrowserLogin') }, { value: 'browser_refresh', label: t('sysAdmin.credential.modeBrowserRefresh') },
])
const refreshStatuses = computed(() => [
  { value: 'never', label: t('sysAdmin.credential.refreshNever') }, { value: 'success', label: t('sysAdmin.credential.refreshSuccess') },
  { value: 'failed', label: t('sysAdmin.credential.refreshFailed') }, { value: 'conflict', label: t('sysAdmin.credential.refreshConflict') },
])
const projectionOptions = computed(() => [
  { value: 'playwright_storage', label: t('sysAdmin.credential.projPlaywright') },
  { value: 'http_header', label: t('sysAdmin.credential.typeHttpHeader') }, { value: 'http_cookie', label: t('sysAdmin.credential.typeHttpCookie') },
  { value: 'basic_auth', label: t('sysAdmin.credential.typeBasicAuth') },
])
const sharingModes = computed(() => [
  { value: 'shared_read', label: t('sysAdmin.credential.shareSharedRead') }, { value: 'exclusive_refresh', label: t('sysAdmin.credential.shareExclusiveRefresh') }, { value: 'exclusive_use', label: t('sysAdmin.credential.shareExclusiveUse') },
])
const businessTypes = computed(() => [
  { value: 'ticket_remote_sync', label: t('sysAdmin.credential.bizRemoteSync') }, { value: 'ticket_log_pull', label: t('sysAdmin.credential.bizLogPull') }, { value: 'web_case', label: t('sysAdmin.credential.bizWebCase') },
  { value: 'external_data_query', label: t('sysAdmin.credential.bizDataQuery') }, { value: 'ticket_backend_log_probe', label: t('sysAdmin.credential.bizLogProbe') },
  { value: 'jenkins', label: t('sysAdmin.credential.bizJenkins') },
])
const bindingProjections = computed(() => bindingForm.businessType === 'web_case'
  ? [{ value: 'playwright_storage', label: t('sysAdmin.credential.projPlaywright') }]
  : [{ value: 'http_header', label: t('sysAdmin.credential.typeHttpHeader') }, { value: 'http_cookie', label: t('sysAdmin.credential.typeHttpCookie') }, { value: 'basic_auth', label: t('sysAdmin.credential.typeBasicAuth') }])
const emptyBinding = () => ({ bindingId: '', bindingName: '', credentialId: '', businessType: 'ticket_remote_sync', projectionType: 'http_header', targetUrl: '', targetHostPatterns: [], sharingMode: 'shared_read', writebackEnabled: false, enabled: true, remark: '' })
const bindingForm = reactive(emptyBinding())

const credentialTypeLabel = value => credentialTypes.value.find(item => item.value === value)?.label || value || '-'
const authModeLabel = value => authModes.value.find(item => item.value === value)?.label || value || '-'
const businessTypeLabel = value => businessTypes.value.find(item => item.value === value)?.label || value || '-'
const projectionTypeLabel = value => ({ playwright_storage: t('sysAdmin.credential.projPlaywright'), http_header: t('sysAdmin.credential.typeHttpHeader'), http_cookie: t('sysAdmin.credential.typeHttpCookie'), basic_auth: t('sysAdmin.credential.typeBasicAuth') })[value] || value || '-'
const refreshStatusLabel = value => ({ never: t('sysAdmin.credential.refreshNever'), success: t('sysAdmin.credential.refreshSuccess'), failed: t('sysAdmin.credential.refreshFailed'), conflict: t('sysAdmin.credential.refreshConflict') })[value] || value || '-'
const refreshStatusTagType = value => ({ success: 'success', failed: 'danger', conflict: 'warning' })[value] || 'info'
const supportsAutoRefreshMode = mode => ['http_login', 'http_refresh'].includes(mode)
// 绑定编辑弹窗的凭证下拉：全量拉取（不分页），避免搜索关键字影响候选列表
const credentialOptions = ref([])
function formatTime(value) {
  if (!value) return '-'
  return String(value).replace('T', ' ').slice(0, 19)
}

function buildQueryParams(params) {
  // 清除空值筛选：undefined/null/'' 都不传，避免后端把空串当精确条件
  const query = { pageNum: params.pageNum, pageSize: params.pageSize }
  Object.entries(params).forEach(([key, value]) => {
    if (key === 'pageNum' || key === 'pageSize') return
    if (value !== undefined && value !== null && value !== '') query[key] = value
  })
  return query
}
function loadCredentials() {
  credentialLoading.value = true
  return listCredentials(buildQueryParams(credentialQueryParams.value))
    .then(response => {
      credentials.value = response.rows || []
      credentialTotal.value = response.total || 0
    })
    .finally(() => { credentialLoading.value = false })
}
function loadBindings() {
  bindingLoading.value = true
  return listCredentialBindings(buildQueryParams(bindingQueryParams.value))
    .then(response => {
      bindings.value = response.rows || []
      bindingTotal.value = response.total || 0
    })
    .finally(() => { bindingLoading.value = false })
}
// 绑定编辑弹窗的凭证候选：单独全量拉取（pageSize 足够大），不受当前查询条件影响
function loadCredentialOptions() {
  return listCredentials({ pageNum: 1, pageSize: 500 }).then(response => { credentialOptions.value = response.rows || [] })
}
function handleCredentialQuery() {
  credentialQueryParams.value.pageNum = 1
  loadCredentials()
}
function resetCredentialQuery() {
  proxy.resetForm('credentialQueryRef')
  credentialQueryParams.value.pageNum = 1
  loadCredentials()
}
function handleBindingQuery() {
  bindingQueryParams.value.pageNum = 1
  loadBindings()
}
function resetBindingQuery() {
  proxy.resetForm('bindingQueryRef')
  bindingQueryParams.value.pageNum = 1
  loadBindings()
}
function loadAll() { return Promise.all([loadCredentials(), loadBindings(), loadCredentialOptions()]) }
function openCredential(row) {
  credentialDialogRef.value?.open(row)
}
function removeCredential(row) {
  proxy.$modal.confirm(t('sysAdmin.credential.deleteCredentialConfirm', { name: row.credentialName })).then(() => delCredential(row.credentialId)).then(() => { proxy.$modal.msgSuccess(t('sysAdmin.common.deleteSuccess')); loadAll() }).catch(() => {})
}
function refresh(row) {
  const otpType = row.authConfig?.otpType || 'none'
  if (row.authMode === 'http_login' && ['sms', 'email', 'manual'].includes(otpType)) {
    proxy.$prompt(otpType === 'manual' ? t('sysAdmin.credential.inputManualConfirm') : t('sysAdmin.credential.inputOtpCode'), t('sysAdmin.credential.manualRefreshTitle'), {
      confirmButtonText: t('sysAdmin.common.refresh'), cancelButtonText: t('sysAdmin.common.cancel'), inputPattern: /^.{1,32}$/, inputErrorMessage: t('sysAdmin.credential.inputLengthLimit'),
    }).then(({ value }) => refreshCredential(row.credentialId, { expectedRevision: row.revision, otpCode: value }))
      .then(() => { proxy.$modal.msgSuccess(t('sysAdmin.credential.refreshDone')); loadAll() }).catch(() => {})
    return
  }
  refreshCredential(row.credentialId, { expectedRevision: row.revision }).then(() => { proxy.$modal.msgSuccess(t('sysAdmin.credential.refreshDone')); loadAll() })
}
// 浏览器凭证手动刷新：调度 Agent 有头续期+回写，全程约 30 秒，按钮转圈防止重复点击
const browserRefreshingId = ref(null)
function refreshBrowser(row) {
  if (browserRefreshingId.value) return
  browserRefreshingId.value = row.credentialId
  proxy.$modal.confirm(t('sysAdmin.credential.browserRefreshConfirm', { name: row.credentialName })).then(() => refreshBrowserCredential(row.credentialId))
    .then(() => { proxy.$modal.msgSuccess(t('sysAdmin.credential.browserRefreshDone')); loadAll() })
    .catch(() => {})
    .finally(() => { browserRefreshingId.value = null })
}
function openBinding(row) {
  Object.assign(bindingForm, emptyBinding(), row || {})
  targetHostPatternsText.value = (bindingForm.targetHostPatterns || []).join(', ')
  bindingOpen.value = true
}
function resetProjection() {
  bindingForm.projectionType = bindingForm.businessType === 'web_case' ? 'playwright_storage' : 'http_header'
  if (bindingForm.businessType !== 'web_case') bindingForm.writebackEnabled = false
}
function saveBinding() {
  const data = { ...bindingForm, targetHostPatterns: targetHostPatternsText.value.split(',').map(item => item.trim()).filter(Boolean) }
  const request = bindingForm.bindingId ? updateCredentialBinding(bindingForm.bindingId, data) : addCredentialBinding(data)
  request.then(() => { proxy.$modal.msgSuccess(t('sysAdmin.common.saveSuccess')); bindingOpen.value = false; loadBindings() })
}
function removeBinding(row) {
  proxy.$modal.confirm(t('sysAdmin.credential.deleteBindingConfirm', { name: row.bindingName })).then(() => delCredentialBinding(row.bindingId)).then(() => { proxy.$modal.msgSuccess(t('sysAdmin.common.saveSuccess')); loadBindings(); loadCredentialOptions() }).catch(() => {})
}

loadAll()
</script>

<style scoped>
.table-toolbar { display: flex; justify-content: flex-end; margin-bottom: 12px; }
.credential-tabs :deep(.el-tabs__header) { margin-bottom: 16px; }
.query-form { margin-bottom: 4px; }
.unit-text { color: var(--el-text-color-secondary); font-size: 13px; }
</style>
