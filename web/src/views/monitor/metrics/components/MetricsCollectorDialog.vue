<template>
  <el-dialog
    v-model="open"
    :title="form.profileId ? $t('monitor.metrics.editCollector') : $t('monitor.metrics.addCollector')"
    width="80%"
    append-to-body
  >
    <el-form :model="form" label-width="130px">
      <el-form-item :label="$t('monitor.metrics.profileName')" required>
        <el-input v-model="form.profileName" :placeholder="$t('monitor.metrics.profileNamePlaceholder')" maxlength="64" />
      </el-form-item>
      <el-form-item :label="$t('monitor.metrics.enabledPush')">
        <el-switch v-model="form.enabled" />
        <span class="unit-text">{{ $t('monitor.metrics.enabledPushTip') }}</span>
      </el-form-item>
      <el-form-item :label="$t('monitor.metrics.pushUrl')" :required="form.enabled">
        <el-input
          v-model="form.pushUrl"
          :placeholder="$t('monitor.metrics.pushUrlPlaceholder')"
        />
      </el-form-item>
      <el-form-item :label="$t('monitor.metrics.authUser')">
        <el-input v-model="form.authUser" :placeholder="$t('monitor.metrics.authUserPlaceholder')" />
      </el-form-item>
      <el-form-item :label="$t('monitor.metrics.authPassword')">
        <el-input
          v-model="form.authPassword"
          type="password"
          show-password
          :placeholder="passwordPlaceholder"
          autocomplete="new-password"
        />
        <span class="unit-text">{{ $t('monitor.metrics.passwordTip') }}</span>
      </el-form-item>
      <el-row :gutter="16">
        <el-col :span="8">
          <el-form-item :label="$t('monitor.metrics.jobLabel')">
            <el-input v-model="form.jobLabel" placeholder="QTR" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="$t('monitor.metrics.instanceLabel')">
            <el-input v-model="form.instanceLabel" placeholder="TEST_ENV" />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="$t('monitor.metrics.machineLabel')">
            <el-input v-model="form.machineLabel" :placeholder="$t('monitor.metrics.machineLabelPlaceholder')" />
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="16">
        <el-col :span="8">
          <el-form-item :label="$t('monitor.metrics.intervalSeconds')">
            <el-input-number
              v-model="form.intervalSeconds"
              :min="1"
              :max="3600"
              controls-position="right"
              style="width: 100%"
            />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="$t('monitor.metrics.batchSize')">
            <el-input-number
              v-model="form.batchSize"
              :min="1"
              :max="10000"
              controls-position="right"
              style="width: 100%"
            />
          </el-form-item>
        </el-col>
        <el-col :span="8">
          <el-form-item :label="$t('monitor.metrics.timeoutSeconds')">
            <el-input-number
              v-model="form.timeoutSeconds"
              :min="1"
              :max="60"
              controls-position="right"
              style="width: 100%"
            />
          </el-form-item>
        </el-col>
      </el-row>
      <el-form-item :label="$t('monitor.metrics.extendedMetrics')">
        <el-switch v-model="form.extendedEnabled" />
        <span class="unit-text">{{ $t('monitor.metrics.extendedMetricsTip') }}</span>
      </el-form-item>
      <el-form-item :label="$t('monitor.common.remark')">
        <el-input v-model="form.remark" type="textarea" :rows="2" maxlength="500" />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="open = false">{{ $t('monitor.common.cancel') }}</el-button>
      <el-button type="primary" :loading="saving" @click="save">{{ $t('monitor.common.save') }}</el-button>
    </template>
  </el-dialog>
</template>

<script setup name="MetricsCollectorDialog">
  import { addMetricsCollector, updateMetricsCollector } from '@/api/system/metricsCollector';
  import { useI18n } from 'vue-i18n';

  const { t } = useI18n();
  const { proxy } = getCurrentInstance();
  const emit = defineEmits(['saved']);
  const open = ref(false);
  const saving = ref(false);
  // 密码占位为展示文案走 i18n，打开弹窗时按回显状态覆盖
  const passwordPlaceholder = ref(t('monitor.metrics.passwordNotSet'));

  const emptyForm = () => ({
    profileId: '',
    profileName: '',
    enabled: false,
    pushUrl: '',
    authUser: '',
    authPassword: '',
    jobLabel: 'QTR',
    instanceLabel: 'TEST_ENV',
    machineLabel: '',
    intervalSeconds: 5,
    batchSize: 100,
    timeoutSeconds: 10,
    extendedEnabled: false,
    remark: '',
  });
  const form = reactive(emptyForm());

  function openDialog(row) {
    Object.assign(form, emptyForm(), row || {});
    // 密码不回显，只在用户主动输入时修改
    form.authPassword = '';
    passwordPlaceholder.value = row?.authPasswordSet ? t('monitor.metrics.passwordSet') : t('monitor.metrics.passwordNotSet');
    open.value = true;
  }

  function save() {
    if (!form.profileName?.trim()) {
      proxy.$modal.msgError(t('monitor.metrics.profileNameRequired'));
      return;
    }
    if (form.enabled && !form.pushUrl?.trim()) {
      proxy.$modal.msgError(t('monitor.metrics.pushUrlRequired'));
      return;
    }
    saving.value = true;
    const request = form.profileId
      ? updateMetricsCollector(form.profileId, form)
      : addMetricsCollector(form);
    request
      .then(() => {
        proxy.$modal.msgSuccess(t('monitor.metrics.saveSuccessHotReload'));
        open.value = false;
        emit('saved');
      })
      .finally(() => {
        saving.value = false;
      });
  }

  defineExpose({ open: openDialog });
</script>

<style scoped>
  .unit-text {
    color: var(--el-text-color-secondary);
    font-size: 12px;
    margin-left: 8px;
  }
</style>
