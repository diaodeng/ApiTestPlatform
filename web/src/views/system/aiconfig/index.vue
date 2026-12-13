<template>
  <div class="app-container ai-config-center-page" v-loading="loading">
    <section class="page-intro">
      <div class="page-intro__eyebrow">{{ $t('sysAdmin.aiConfig.center') }}</div>
      <h2 class="page-intro__title">{{ $t('sysAdmin.aiConfig.title') }}</h2>
      <p class="page-intro__desc">
        {{ $t('sysAdmin.aiConfig.desc') }}
      </p>
    </section>

    <el-card class="config-card" shadow="never">
      <template #header>
        <div class="card-header">
          <span>{{ $t('sysAdmin.aiConfig.workerSection') }}</span>
          <el-tag type="warning" effect="plain">{{ $t('sysAdmin.aiConfig.workerTag') }}</el-tag>
        </div>
      </template>

      <el-form ref="workerFormRef" :model="form" :rules="rules" label-width="170px">
        <el-row :gutter="16">
          <el-col :span="24">
            <el-form-item :label="$t('sysAdmin.aiConfig.workerCommand')" prop="analysisWorkerCommand">
              <el-input v-model="form.analysisWorkerCommand" :placeholder="$t('sysAdmin.aiConfig.workerCommandPlaceholder')" clearable />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="12">
            <el-form-item :label="$t('sysAdmin.aiConfig.workerModel')" prop="analysisWorkerModel">
              <el-input v-model="form.analysisWorkerModel" :placeholder="$t('sysAdmin.aiConfig.workerModelPlaceholder')" clearable />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="12">
            <el-form-item :label="$t('sysAdmin.aiConfig.workerSandbox')" prop="analysisWorkerSandbox">
              <el-input v-model="form.analysisWorkerSandbox" :placeholder="$t('sysAdmin.aiConfig.workerSandboxPlaceholder')" clearable />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="12">
            <el-form-item :label="$t('sysAdmin.aiConfig.timeoutSec')" prop="analysisWorkerTimeoutSec">
              <el-input-number v-model="form.analysisWorkerTimeoutSec" :min="60" :step="60" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="12">
            <el-form-item :label="$t('sysAdmin.aiConfig.agentCode')" prop="analysisAgentCode">
              <el-input v-model="form.analysisAgentCode" :placeholder="$t('sysAdmin.aiConfig.agentCodePlaceholder')" clearable />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="12">
            <el-form-item :label="$t('sysAdmin.aiConfig.serverConcurrency')" prop="analysisServerMaxConcurrentTasks">
              <el-input-number v-model="form.analysisServerMaxConcurrentTasks" :min="1" :step="1" style="width: 100%" />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="12">
            <el-form-item :label="$t('sysAdmin.aiConfig.logMode')" prop="analysisLogMode">
              <el-select v-model="form.analysisLogMode" :placeholder="$t('sysAdmin.aiConfig.logModePlaceholder')">
                <el-option :label="$t('sysAdmin.aiConfig.logModeDigest')" value="digest" />
                <el-option :label="$t('sysAdmin.aiConfig.logModeFullDirectory')" value="full_directory" />
                <el-option :label="$t('sysAdmin.aiConfig.logModeHybrid')" value="hybrid" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :xs="24" :md="12">
            <el-form-item :label="$t('sysAdmin.aiConfig.windowMissingStrategy')" prop="analysisLogWindowMissingStrategy">
              <el-select v-model="form.analysisLogWindowMissingStrategy" :placeholder="$t('sysAdmin.aiConfig.windowMissingPlaceholder')">
                <el-option :label="$t('sysAdmin.aiConfig.strategyAgentExtract')" value="agent_extract" />
                <el-option :label="$t('sysAdmin.aiConfig.strategyServerExtract')" value="server_extract" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item :label="$t('sysAdmin.aiConfig.workspaceRoot')" prop="analysisWorkspaceRoot">
              <el-input v-model="form.analysisWorkspaceRoot" :placeholder="$t('sysAdmin.aiConfig.workspaceRootPlaceholder')" clearable />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
    </el-card>

    <el-row :gutter="16" class="mt16">
      <el-col :xs="24" :lg="12">
        <el-card class="config-card" shadow="never">
          <template #header>
            <div class="card-header">
              <span>{{ $t('sysAdmin.aiConfig.quickLinks') }}</span>
              <el-tag effect="plain">{{ $t('sysAdmin.aiConfig.quickLinksTag') }}</el-tag>
            </div>
          </template>

          <div class="quick-links">
            <div v-for="item in quickLinks" :key="item.path" class="quick-link-item">
              <div class="quick-link-title">{{ item.label }}</div>
              <div class="quick-link-desc">{{ item.description }}</div>
              <el-button type="primary" plain size="small" @click="goToPath(item.path)">{{ $t('sysAdmin.aiConfig.open') }}</el-button>
            </div>
          </div>
        </el-card>
      </el-col>

      <el-col :xs="24" :lg="12">
        <el-card class="config-card" shadow="never">
          <template #header>
            <div class="card-header">
              <span>{{ $t('sysAdmin.aiConfig.configList') }}</span>
              <el-tag effect="plain">{{ $t('sysAdmin.aiConfig.configListTag') }}</el-tag>
            </div>
          </template>

          <el-table :data="configRows" border size="small" style="width: 100%">
            <el-table-column :label="$t('sysAdmin.aiConfig.configName')" prop="configName" min-width="160" show-overflow-tooltip />
            <el-table-column :label="$t('sysAdmin.aiConfig.configKey')" prop="configKey" min-width="200" show-overflow-tooltip />
            <el-table-column :label="$t('sysAdmin.aiConfig.currentValue')" prop="currentValue" min-width="180" show-overflow-tooltip />
            <el-table-column :label="$t('sysAdmin.aiConfig.defaultValue')" prop="defaultValue" min-width="180" show-overflow-tooltip />
          </el-table>
        </el-card>
      </el-col>
    </el-row>

    <div class="action-bar">
      <el-button type="primary" :loading="saving" @click="handleSave" v-hasPermi="['system:aiconfig:edit']">{{ $t('sysAdmin.aiConfig.saveConfig') }}</el-button>
      <el-button @click="loadSummary">{{ $t('sysAdmin.common.refresh') }}</el-button>
    </div>
  </div>
</template>

<script setup name="AiConfigCenter">
import { getAiConfigSummary, updateAiConfig } from '@/api/system/aiconfig'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
const { proxy } = getCurrentInstance()

const loading = ref(false)
const saving = ref(false)
const configRows = ref([])
const quickLinks = ref([])

const defaultForm = () => ({
  analysisWorkerCommand: '',
  analysisWorkerModel: '',
  analysisWorkerSandbox: '',
  analysisWorkerTimeoutSec: 3600,
  analysisWorkspaceRoot: '',
  analysisAgentCode: '',
  analysisServerMaxConcurrentTasks: 2,
  analysisLogMode: 'digest',
  analysisLogWindowMissingStrategy: 'agent_extract'
})

const form = reactive(defaultForm())

const rules = {
  analysisWorkerTimeoutSec: [{ required: true, message: t('sysAdmin.aiConfig.timeoutRequired'), trigger: 'change' }],
  analysisServerMaxConcurrentTasks: [{ required: true, message: t('sysAdmin.aiConfig.concurrencyRequired'), trigger: 'change' }]
}

function normalizePayload(payload) {
  return payload || {}
}

function applyFormData(payload) {
  form.analysisWorkerCommand = payload.analysisWorkerCommand ?? payload.analysis_worker_command ?? ''
  form.analysisWorkerModel = payload.analysisWorkerModel ?? payload.analysis_worker_model ?? ''
  form.analysisWorkerSandbox = payload.analysisWorkerSandbox ?? payload.analysis_worker_sandbox ?? ''
  const timeoutValue = payload.analysisWorkerTimeoutSec ?? payload.analysis_worker_timeout_sec ?? 3600
  form.analysisWorkerTimeoutSec = Number(timeoutValue) || 3600
  form.analysisWorkspaceRoot = payload.analysisWorkspaceRoot ?? payload.analysis_workspace_root ?? ''
  form.analysisAgentCode = payload.analysisAgentCode ?? payload.analysis_agent_code ?? ''
  form.analysisServerMaxConcurrentTasks = Number(
    payload.analysisServerMaxConcurrentTasks ?? payload.analysis_server_max_concurrent_tasks ?? 2
  ) || 2
  form.analysisLogMode = payload.analysisLogMode ?? payload.analysis_log_mode ?? 'digest'
  form.analysisLogWindowMissingStrategy = payload.analysisLogWindowMissingStrategy
    ?? payload.analysis_log_window_missing_strategy
    ?? 'agent_extract'

  configRows.value = payload.configRows ?? payload.config_rows ?? []
  quickLinks.value = payload.quickLinks ?? payload.quick_links ?? []
}

function loadSummary() {
  loading.value = true
  getAiConfigSummary()
    .then(response => {
      applyFormData(normalizePayload(response.data))
    })
    .finally(() => {
      loading.value = false
    })
}

function validateElForm(refName) {
  return new Promise(resolve => {
    const formRef = proxy.$refs[refName]
    if (!formRef || typeof formRef.validate !== 'function') {
      resolve(true)
      return
    }
    formRef.validate(valid => {
      resolve(valid)
    })
  })
}

function goToPath(path) {
  if (!path) {
    return
  }
  proxy.$router.push(path)
}

async function handleSave() {
  const workerValid = await validateElForm('workerFormRef')
  if (!workerValid) {
    return
  }
  saving.value = true
  const payload = { ...form }
  updateAiConfig(payload)
    .then(() => {
      proxy.$modal.msgSuccess(t('sysAdmin.common.saveSuccess'))
      loadSummary()
    })
    .finally(() => {
      saving.value = false
    })
}

onMounted(() => {
  loadSummary()
})
</script>

<style scoped>
.ai-config-center-page {
  background: linear-gradient(180deg, rgba(245, 247, 250, 0.96), rgba(255, 255, 255, 1));
  display: block;
  width: 100%;
  align-self: stretch;
  box-sizing: border-box;
}

.ai-config-center-page :deep(.el-form),
.ai-config-center-page :deep(.el-row),
.ai-config-center-page :deep(.el-col),
.ai-config-center-page :deep(.el-card),
.ai-config-center-page :deep(.el-card__body) {
  width: 100%;
  min-width: 0;
  box-sizing: border-box;
}

.ai-config-center-page :deep(.el-form-item) {
  width: 100%;
  margin-bottom: 18px;
}

.ai-config-center-page :deep(.el-form-item__content) {
  min-width: 0;
  width: 100%;
}

.ai-config-center-page :deep(.el-input),
.ai-config-center-page :deep(.el-select),
.ai-config-center-page :deep(.el-input-number),
.ai-config-center-page :deep(.el-date-editor),
.ai-config-center-page :deep(.el-textarea) {
  width: 100%;
}

.page-intro {
  border: 1px solid rgba(148, 163, 184, 0.35);
  border-radius: 16px;
  background: linear-gradient(135deg, rgba(255, 255, 255, 0.96), rgba(241, 245, 249, 0.92));
  padding: 18px 20px;
  margin-bottom: 16px;
  box-shadow: 0 10px 30px rgba(15, 23, 42, 0.04);
}

.page-intro__eyebrow {
  font-size: 12px;
  letter-spacing: 0.12em;
  text-transform: uppercase;
  color: var(--el-color-primary);
  margin-bottom: 8px;
  font-weight: 700;
}

.page-intro__title {
  margin: 0;
  font-size: 22px;
  line-height: 1.35;
  color: var(--el-text-color-primary);
}

.page-intro__desc {
  margin: 10px 0 0;
  font-size: 14px;
  line-height: 1.8;
  color: var(--el-text-color-secondary);
  max-width: 100%;
}

.config-card {
  border-radius: 12px;
  width: 100%;
}

.card-header {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  font-weight: 600;
}

.action-bar {
  display: flex;
  gap: 12px;
  justify-content: flex-end;
  margin-top: 16px;
}

.quick-links {
  display: grid;
  grid-template-columns: 1fr;
  gap: 12px;
}

.quick-link-item {
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 10px;
  padding: 14px 16px;
  background: linear-gradient(180deg, rgba(248, 250, 252, 0.92), rgba(255, 255, 255, 1));
}

.quick-link-title {
  font-size: 15px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.quick-link-desc {
  margin: 8px 0 12px;
  color: var(--el-text-color-secondary);
  line-height: 1.6;
}

.mt16 {
  margin-top: 16px;
}
</style>
