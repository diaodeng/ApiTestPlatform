<template>
  <el-card shadow="never" class="sync-config-card mt16">
    <template #header>
      <div class="sync-card-header">
        <span>{{ t('ticketSyncPanels.operations.serviceNowManualPull') }}</span>
        <HelpTip :width="460">
          <p>{{ t('ticketSyncPanels.operations.serviceNowManualPullTip1') }}</p>
          <p>{{ t('ticketSyncPanels.operations.serviceNowManualPullTip2') }}</p>
        </HelpTip>
        <el-button
          v-hasPermi="['ticket:sync:config:edit']"
          :loading="configLoading"
          @click="openDialog"
        >{{ t('ticketSyncPanels.common.settings') }}</el-button>
      </div>
    </template>
    <el-tag effect="plain">{{ t('ticketSyncPanels.operations.serviceNowTemporary') }}</el-tag>
    <el-alert
      v-if="result"
      class="mt16"
      :type="result.failedCount || result.skipped ? 'warning' : 'success'"
      :closable="false"
      :title="result.skipped ? result.skipReason : t('ticketSyncPanels.operations.serviceNowResult', {
        queried: result.recordCount, synced: result.syncedCount, skipped: result.skippedCount, failed: result.failedCount,
      })"
    />
    <el-dialog
      v-model="dialogVisible"
      :title="t('ticketSyncPanels.operations.serviceNowManualPull')"
      width="760px"
      append-to-body
      destroy-on-close
      :close-on-click-modal="!running"
      :close-on-press-escape="!running"
      :show-close="!running"
    >
      <el-form label-position="top" :disabled="running">
        <el-form-item>
          <template #label>
            {{ t('ticketSyncPanels.operations.serviceNowApplyWindow') }}
            <HelpTip :width="420"><p>{{ t('ticketSyncPanels.operations.serviceNowWindowTip') }}</p></HelpTip>
          </template>
          <el-switch v-model="applyWindow" />
        </el-form-item>
        <div v-for="row in tables" :key="row.table" class="manual-snow-table">
          <el-checkbox v-model="row.selected">{{ row.table }}</el-checkbox>
          <template v-if="row.selected">
            <el-form-item :label="t('ticketSyncPanels.operations.serviceNowQueryMode')">
              <el-radio-group v-model="row.mode">
                <el-radio value="saved">{{ t('ticketSyncPanels.operations.serviceNowSavedQuery') }}</el-radio>
                <el-radio value="custom">{{ t('ticketSyncPanels.operations.serviceNowCustomQuery') }}</el-radio>
              </el-radio-group>
            </el-form-item>
            <el-form-item v-if="row.mode === 'saved'" :label="t('ticketSyncPanels.operations.serviceNowSavedQuery')">
              <el-input
                :model-value="row.savedQuery"
                type="textarea"
                :rows="3"
                readonly
                :placeholder="t('ticketSyncPanels.operations.serviceNowDefaultWindow')"
              />
            </el-form-item>
            <el-form-item v-else :label="t('ticketSyncPanels.operations.serviceNowQueryOverride')" required>
              <el-input
                v-model="row.customQuery"
                type="textarea"
                :rows="4"
                :placeholder="t('ticketSyncPanels.operations.serviceNowQueryPlaceholder')"
              />
            </el-form-item>
          </template>
        </div>
      </el-form>
      <template #footer>
        <el-button :disabled="running" @click="dialogVisible = false">{{ t('ticketSyncPanels.common.cancel') }}</el-button>
        <el-button type="primary" :loading="running" @click="runPull">{{ t('ticketSyncPanels.operations.serviceNowRun') }}</el-button>
      </template>
    </el-dialog>
  </el-card>
</template>

<script setup>
import { ref } from 'vue';
import { useI18n } from 'vue-i18n';
import { ElMessage } from 'element-plus';
import { getTicketSyncAutomationConfig } from '@/api/ticket/sync';
import { runManualServiceNowPull } from '@/api/ticket/serviceNow';
import HelpTip from '@/views/ticket/components/HelpTip.vue';

const { t } = useI18n();
const dialogVisible = ref(false);
const configLoading = ref(false);
const running = ref(false);
const tables = ref([]);
const applyWindow = ref(true);
const result = ref(null);

/** 每次打开读取已保存配置；本次输入独立保存，不与页面主配置共享引用。 */
async function openDialog() {
  configLoading.value = true;
  try {
    const response = await getTicketSyncAutomationConfig();
    const config = response.data?.configValue || response.data || {};
    const snow = config.snowPull || {};
    applyWindow.value = snow.overrideApplyWindow !== false;
    tables.value = (snow.tables || []).map((row) => ({
      table: row.table,
      selected: Boolean(row.enabled),
      mode: 'saved',
      savedQuery: Array.isArray(row.queryOverride) ? row.queryOverride.join('\n') : (row.queryOverride || ''),
      customQuery: '',
    }));
    dialogVisible.value = true;
  } finally {
    configLoading.value = false;
  }
}

/** 仅发送选中表的临时查询和窗口开关，不调用保存配置接口。 */
async function runPull() {
  const selected = tables.value.filter((row) => row.selected);
  if (!selected.length) {
    ElMessage.warning(t('ticketSyncPanels.operations.serviceNowSelectTableRequired'));
    return;
  }
  if (selected.some((row) => row.mode === 'custom' && !row.customQuery.trim())) {
    ElMessage.warning(t('ticketSyncPanels.operations.serviceNowCustomQueryRequired'));
    return;
  }
  running.value = true;
  result.value = null;
  try {
    const response = await runManualServiceNowPull({
      tables: selected.map((row) => ({
        table: row.table,
        ...(row.mode === 'custom' ? { queryOverride: row.customQuery.split(/\r?\n/).map((line) => line.trim()).filter(Boolean) } : {}),
      })),
      overrideApplyWindow: applyWindow.value,
    });
    result.value = response.data;
    dialogVisible.value = false;
    if (!result.value?.skipped && !result.value?.failedCount) {
      ElMessage.success(t('ticketSyncPanels.operations.serviceNowRunSuccess'));
    }
  } finally {
    running.value = false;
  }
}
</script>

<style scoped>
.manual-snow-table {
  border-top: 1px solid var(--el-border-color-lighter);
  padding-top: 12px;
  margin-top: 12px;
}
</style>
