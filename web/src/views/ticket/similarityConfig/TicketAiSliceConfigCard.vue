<template>
  <el-card shadow="never" class="config-card slice-config-card">
    <template #header>
      <div class="card-header">
        <span>{{ $t('ticketPages.sliceConfig.title') }}</span>
        <el-tag :type="sliceForm.enabled ? 'success' : 'info'" effect="plain">
          {{ sliceForm.enabled ? $t('ticketPages.common.enabled') : $t('ticketPages.common.disabled') }}
        </el-tag>
      </div>
    </template>
    <!-- 摘要卡形态：只显示启用状态与关键阈值摘要，完整配置点「设置」在弹窗内维护 -->
    <div class="slice-summary">
      <div class="slice-summary__item">
        <span class="slice-summary__label">{{ $t('ticketPages.sliceConfig.summary.maxSlices') }}</span>
        <span class="slice-summary__value">{{ sliceForm.maxSlices }}</span>
      </div>
      <div class="slice-summary__item">
        <span class="slice-summary__label">{{ $t('ticketPages.sliceConfig.summary.minBytes') }}</span>
        <span class="slice-summary__value">{{ formatBytes(sliceForm.minBytesToSlice) }}</span>
      </div>
      <div class="slice-summary__item">
        <span class="slice-summary__label">{{ $t('ticketPages.sliceConfig.summary.singleFileMax') }}</span>
        <span class="slice-summary__value">{{ formatBytes(sliceForm.singleFileMaxBytes) }}</span>
      </div>
      <el-button type="primary" plain size="small" @click="openSettings">
        {{ $t('ticketPages.sliceConfig.settings') }}
      </el-button>
    </div>

    <el-dialog
      v-model="dialogVisible"
      :title="$t('ticketPages.sliceConfig.dialogTitle')"
      width="520px"
      destroy-on-close
      append-to-body
    >
      <el-form :model="sliceForm" label-width="auto">
        <el-form-item :label="$t('ticketPages.sliceConfig.enable')">
          <el-switch v-model="sliceForm.enabled" />
          <HelpTip>{{ $t('ticketPages.sliceConfig.help.enable') }}</HelpTip>
        </el-form-item>
        <el-form-item :label="$t('ticketPages.sliceConfig.maxSlices')">
          <el-input-number v-model="sliceForm.maxSlices" :min="2" :max="6" style="width: 180px" />
          <HelpTip>{{ $t('ticketPages.sliceConfig.help.maxSlices') }}</HelpTip>
        </el-form-item>
        <el-form-item :label="$t('ticketPages.sliceConfig.minBytes')">
          <el-input-number v-model="sliceForm.minBytesToSlice" :min="1024" :step="10240" style="width: 180px" />
          <HelpTip>{{ $t('ticketPages.sliceConfig.help.minBytes') }}</HelpTip>
        </el-form-item>
        <el-form-item :label="$t('ticketPages.sliceConfig.singleFileMax')">
          <el-input-number v-model="sliceForm.singleFileMaxBytes" :min="1024" :step="10240" style="width: 180px" />
          <HelpTip>{{ $t('ticketPages.sliceConfig.help.singleFileMax') }}</HelpTip>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">{{ $t('ticketPages.common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="handleSave">
          {{ $t('ticketPages.common.save') }}
        </el-button>
      </template>
    </el-dialog>
  </el-card>
</template>

<script setup name="TicketAiSliceConfigCard">
  import { getTicketAiSliceConfig, saveTicketAiSliceConfig } from '@/api/ticket/ticket';
  import HelpTip from '@/views/ticket/components/HelpTip.vue';
  import { useI18n } from 'vue-i18n';

  const { t } = useI18n();
  const { proxy } = getCurrentInstance();

  const loading = ref(false);
  const saving = ref(false);
  const dialogVisible = ref(false);

  // 拆分配置表单：四个字段与后端 sys_config 独立键一一对应
  const sliceForm = ref({
    enabled: false,
    maxSlices: 4,
    minBytesToSlice: 61440,
    singleFileMaxBytes: 153600,
  });

  // 字节数人性化显示（KB/MB），保留一位小数
  function formatBytes(bytes) {
    const value = Number(bytes) || 0;
    if (value >= 1024 * 1024) {
      return `${(value / 1024 / 1024).toFixed(1)} MB`;
    }
    if (value >= 1024) {
      return `${(value / 1024).toFixed(0)} KB`;
    }
    return `${value} B`;
  }

  function assignConfig(config) {
    sliceForm.value = {
      enabled: Boolean(config.enabled),
      maxSlices: Number(config.maxSlices) || 4,
      minBytesToSlice: Number(config.minBytesToSlice) || 61440,
      singleFileMaxBytes: Number(config.singleFileMaxBytes) || 153600,
    };
  }

  function loadConfig() {
    loading.value = true;
    getTicketAiSliceConfig()
      .then((response) => {
        assignConfig(response.data || {});
      })
      .finally(() => {
        loading.value = false;
      });
  }

  function openSettings() {
    dialogVisible.value = true;
  }

  function handleSave() {
    if (sliceForm.value.minBytesToSlice <= 0 || sliceForm.value.singleFileMaxBytes <= 0) {
      proxy.$modal.msgWarning(t('ticketPages.sliceConfig.positiveWarning'));
      return;
    }
    saving.value = true;
    saveTicketAiSliceConfig({ ...sliceForm.value })
      .then((response) => {
        assignConfig(response.data || {});
        dialogVisible.value = false;
        proxy.$modal.msgSuccess(t('ticketPages.common.saveSuccess'));
      })
      .finally(() => {
        saving.value = false;
      });
  }

  onMounted(() => {
    loadConfig();
  });
</script>

<style scoped>
  .slice-summary {
    display: flex;
    align-items: center;
    gap: 32px;
    flex-wrap: wrap;
  }

  .slice-summary__item {
    display: flex;
    align-items: baseline;
    gap: 8px;
  }

  .slice-summary__label {
    color: var(--el-text-color-secondary);
    font-size: 13px;
  }

  .slice-summary__value {
    font-weight: 600;
    font-size: 14px;
  }
</style>
