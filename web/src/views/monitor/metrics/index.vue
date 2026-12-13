<template>
  <div class="app-container metrics-collector-page">
    <div class="table-toolbar">
      <el-button v-hasPermi="['monitor:metrics_collector:add']" type="primary" icon="Plus" @click="openDialog()">{{ $t('monitor.metrics.addCollector') }}</el-button>
      <el-button icon="Refresh" @click="loadAll">{{ $t('monitor.metrics.refreshStatus') }}</el-button>
    </div>

    <el-table v-loading="loading" :data="collectors" border>
      <el-table-column prop="profileId" label="ID" width="70" />
      <el-table-column prop="profileName" :label="$t('monitor.metrics.profileName')" min-width="140" show-overflow-tooltip />
      <el-table-column :label="$t('monitor.metrics.pushUrl')" min-width="220" show-overflow-tooltip>
        <template #default="{ row }">{{ row.pushUrl || '-' }}</template>
      </el-table-column>
      <el-table-column :label="$t('monitor.metrics.labelsJobInstance')" min-width="150" show-overflow-tooltip>
        <template #default="{ row }">{{ row.jobLabel }} / {{ row.instanceLabel }}</template>
      </el-table-column>
      <el-table-column :label="$t('monitor.metrics.interval')" width="90" align="center">
        <template #default="{ row }">{{ row.intervalSeconds }}s</template>
      </el-table-column>
      <el-table-column :label="$t('monitor.metrics.extendedMetrics')" width="90" align="center">
        <template #default="{ row }">
          <el-tag :type="row.extendedEnabled ? 'success' : 'info'" size="small">{{ row.extendedEnabled ? $t('monitor.metrics.on') : $t('monitor.metrics.off') }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="$t('monitor.metrics.lastPush')" width="170">
        <template #default="{ row }">
          <el-tag v-if="row.lastPushStatus === 'success'" type="success" size="small">{{ $t('monitor.metrics.pushSuccess') }}</el-tag>
          <el-tag v-else-if="row.lastPushStatus === 'failed'" type="danger" size="small">
            {{ $t('monitor.metrics.pushFailed', { n: row.pushFailureCount || 0 }) }}
          </el-tag>
          <el-tag v-else type="info" size="small">{{ $t('monitor.metrics.notPushed') }}</el-tag>
          <span class="push-time">{{ formatTime(row.lastPushTime) }}</span>
        </template>
      </el-table-column>
      <el-table-column :label="$t('monitor.metrics.enabled')" width="90" align="center">
        <template #default="{ row }">
          <el-switch
            v-model="row.enabled"
            v-hasPermi="['monitor:metrics_collector:edit']"
            :disabled="statusChanging[row.profileId]"
            @change="value => changeStatus(row, value)"
          />
        </template>
      </el-table-column>
      <el-table-column :label="$t('monitor.common.operation')" width="130" fixed="right">
        <template #default="{ row }">
          <el-button link type="primary" @click="openDialog(row)">{{ $t('monitor.common.edit') }}</el-button>
          <el-button v-hasPermi="['monitor:metrics_collector:remove']" link type="danger" @click="remove(row)">{{ $t('monitor.common.delete') }}</el-button>
        </template>
      </el-table-column>
    </el-table>

    <el-divider content-position="left">{{ $t('monitor.metrics.runtimeStatus') }}</el-divider>
    <el-descriptions :column="2" border size="small" class="runtime-desc">
      <el-descriptions-item v-for="item in runtime" :key="item.role" :label="roleLabel(item.role)">
        <el-tag :type="item.running ? 'success' : 'info'" size="small">{{ item.running ? $t('monitor.metrics.collecting') : $t('monitor.metrics.notRunning') }}</el-tag>
        <span class="unit-text">{{ $t('monitor.metrics.pidChannels', { pid: item.pid, n: (item.activeProfileIds || []).length }) }}</span>
      </el-descriptions-item>
    </el-descriptions>

    <el-divider content-position="left">{{ $t('monitor.metrics.snapshotSection') }}</el-divider>
    <el-form label-width="150px" size="small" class="snapshot-form">
      <el-form-item :label="$t('monitor.metrics.snapshotEnabled')">
        <el-switch v-model="snapshotConfig.enabled" />
        <span class="unit-text">{{ $t('monitor.metrics.snapshotEnabledTip') }}</span>
      </el-form-item>
      <el-form-item :label="$t('monitor.metrics.rssThreshold')">
        <el-input-number v-model="snapshotConfig.rssThresholdMb" :min="128" :max="65536" :step="50" />
        <span class="unit-text">{{ $t('monitor.metrics.rssThresholdTip') }}</span>
      </el-form-item>
      <el-form-item :label="$t('monitor.metrics.topLines')">
        <el-input-number v-model="snapshotConfig.topLines" :min="10" :max="500" :step="10" />
        <span class="unit-text">{{ $t('monitor.metrics.topLinesTip') }}</span>
      </el-form-item>
      <el-form-item :label="$t('monitor.metrics.cooldownSeconds')">
        <el-input-number v-model="snapshotConfig.cooldownSeconds" :min="60" :max="86400" :step="60" />
        <span class="unit-text">{{ $t('monitor.metrics.cooldownSecondsTip') }}</span>
      </el-form-item>
      <el-form-item>
        <el-button v-hasPermi="['monitor:metrics_collector:edit']" type="primary" :loading="snapshotSaving" @click="saveSnapshotConfig">
          {{ $t('monitor.metrics.saveSnapshotConfig') }}
        </el-button>
        <span v-if="snapshotConfig.updateTime" class="unit-text">
          {{ $t('monitor.metrics.lastUpdated') }}{{ formatTime(snapshotConfig.updateTime) }}{{ snapshotConfig.updateBy ? ` (${snapshotConfig.updateBy})` : '' }}
        </span>
      </el-form-item>
    </el-form>
    <el-alert
      type="info"
      :closable="false"
      show-icon
      :title="$t('monitor.metrics.snapshotAlert')"
    />

    <MetricsCollectorDialog ref="dialogRef" @saved="loadAll" />
  </div>
</template>

<script setup name="MetricsCollector">
import {
  changeMetricsCollectorStatus,
  delMetricsCollector,
  getMemorySnapshotConfig,
  getMetricsCollectorRuntime,
  listMetricsCollectors,
  updateMemorySnapshotConfig,
} from '@/api/system/metricsCollector'
import MetricsCollectorDialog from './components/MetricsCollectorDialog.vue'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
const { proxy } = getCurrentInstance()
const loading = ref(false)
const collectors = ref([])
const runtime = ref([])
const dialogRef = ref()
const statusChanging = reactive({})
const snapshotConfig = reactive({
  enabled: false,
  rssThresholdMb: 900,
  topLines: 50,
  cooldownSeconds: 3600,
  updateTime: null,
  updateBy: '',
})
const snapshotSaving = ref(false)
let statusTimer = null

const roleLabels = { api: 'API Server', celery_worker: 'Celery Worker', celery_beat: 'Celery Beat' }
const roleLabel = role => roleLabels[role] || role

function formatTime(value) {
  if (!value) return ''
  return String(value).replace('T', ' ').slice(5, 16)
}

function loadCollectors() {
  loading.value = true
  return listMetricsCollectors().then(response => { collectors.value = response.data || [] }).finally(() => { loading.value = false })
}

function loadRuntime() {
  return getMetricsCollectorRuntime().then(response => { runtime.value = response.data?.processes || [] }).catch(() => {})
}

function loadAll() {
  return Promise.all([loadCollectors(), loadRuntime(), loadSnapshotConfig()])
}

function loadSnapshotConfig() {
  return getMemorySnapshotConfig()
    .then(response => {
      const data = response.data || {}
      snapshotConfig.enabled = !!data.enabled
      snapshotConfig.rssThresholdMb = data.rssThresholdMb ?? 900
      snapshotConfig.topLines = data.topLines ?? 50
      snapshotConfig.cooldownSeconds = data.cooldownSeconds ?? 3600
      snapshotConfig.updateTime = data.updateTime || null
      snapshotConfig.updateBy = data.updateBy || ''
    })
    .catch(() => {})
}

function saveSnapshotConfig() {
  snapshotSaving.value = true
  updateMemorySnapshotConfig({
    enabled: snapshotConfig.enabled,
    rssThresholdMb: snapshotConfig.rssThresholdMb,
    topLines: snapshotConfig.topLines,
    cooldownSeconds: snapshotConfig.cooldownSeconds,
  })
    .then(response => {
      proxy.$modal.msgSuccess(response.msg || t('monitor.common.saveSuccess'))
      return loadSnapshotConfig()
    })
    .catch(() => {})
    .finally(() => { snapshotSaving.value = false })
}

function openDialog(row) {
  dialogRef.value?.open(row)
}

function changeStatus(row, enabled) {
  statusChanging[row.profileId] = true
  changeMetricsCollectorStatus(row.profileId, { enabled })
    .then(() => {
      proxy.$modal.msgSuccess(enabled ? t('monitor.metrics.startedEffect') : t('monitor.metrics.stoppedPush'))
      return loadRuntime()
    })
    .catch(() => { row.enabled = !enabled })
    .finally(() => { statusChanging[row.profileId] = false })
}

function remove(row) {
  proxy.$modal.confirm(t('monitor.metrics.removeConfirm', { name: row.profileName }))
    .then(() => delMetricsCollector(row.profileId))
    .then(() => { proxy.$modal.msgSuccess(t('monitor.common.deleteSuccess')); loadAll() })
    .catch(() => {})
}

loadAll()
// 运行状态与最近推送情况定时刷新
statusTimer = setInterval(loadRuntime, 15000)
onBeforeUnmount(() => { if (statusTimer) clearInterval(statusTimer) })
</script>

<style scoped>
.table-toolbar { display: flex; justify-content: flex-end; margin-bottom: 12px; gap: 8px; }
.push-time { margin-left: 6px; color: var(--el-text-color-secondary); font-size: 12px; }
.runtime-desc { margin-top: 4px; }
.unit-text { color: var(--el-text-color-secondary); font-size: 12px; margin-left: 8px; }
.snapshot-form { max-width: 720px; margin-top: 4px; }
</style>
