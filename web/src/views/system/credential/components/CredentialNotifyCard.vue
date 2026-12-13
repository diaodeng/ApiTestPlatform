<script setup name="CredentialNotifyCard">
  /**
   * 凭证提醒配置卡（凭证管理页"提醒配置"页签）。
   *
   * 通用凭证提醒：临期（expire_time 进入提前量窗口）/刷新失败（last_refresh_status=failed）
   * 两类事件，提醒位置复用推送配置管理中的渠道（pushIds 多选）或飞书应用直发，
   * 模板 string.Template 变量渲染；保存走 PUT /system/credentials/notify-config。
   */
  import { getCurrentInstance, onMounted, ref } from 'vue';
  import { allPushConfig } from '@/api/hrm/push';
  import { getCredentialNotifyConfig, saveCredentialNotifyConfig } from '@/api/system/credential';
  import { useI18n } from 'vue-i18n';

  const { t } = useI18n();
  const { proxy } = getCurrentInstance();

  const loading = ref(false);
  const saving = ref(false);
  const templateVariables = ref({});
  const pushOptions = ref([]);

  // 发送方式选项（label 为展示文案走 i18n，value 保持原样）
  const sendModeOptions = computed(() => [
    { label: t('sysAdmin.credentialNotify.sendModePushConfig'), value: 'push_config' },
    { label: t('sysAdmin.credentialNotify.sendModeFeishuApp'), value: 'feishu_app' },
    { label: t('sysAdmin.credentialNotify.sendModeHybrid'), value: 'hybrid' },
  ]);

  const emptyForm = () => ({
    enabled: false,
    expiringEnabled: true,
    refreshFailedEnabled: true,
    expiringAheadHours: 48,
    throttleHours: 24,
    sendMode: 'push_config',
    pushIds: [],
    appChatIds: [],
    appId: '',
    appSecret: '',
    appSecretConfigured: false,
    messageTemplate: '',
  });
  const form = ref(emptyForm());

  // 默认提醒模板为展示文案，走 i18n（含 $ 变量占位符）
  const DEFAULT_TEMPLATE = computed(() =>
    t('sysAdmin.credentialNotify.defaultTemplate')
  );

  const needPush = () => ['push_config', 'hybrid'].includes(form.value.sendMode);
  const needFeishu = () => ['feishu_app', 'hybrid'].includes(form.value.sendMode);

  const loadConfig = async () => {
    loading.value = true;
    try {
      const [cfgRes, pushRes] = await Promise.all([
        getCredentialNotifyConfig(),
        allPushConfig({ pageNum: 1, pageSize: 500 }),
      ]);
      const payload = cfgRes?.data || {};
      templateVariables.value = payload.templateVariables || {};
      const config = payload.config || {};
      form.value = { ...emptyForm(), ...config };
      // appSecret 不回显，仅保留"已配置"标记
      form.value.appSecret = '';
      form.value.appSecretConfigured = Boolean(config.appSecretConfigured);
      // /hrm/pushManager/all 返回 data 顶层数组（行字段 pushId/name，与工单日志拉取通知配置同款解析）
      const pushRows = pushRes?.data || pushRes?.rows || [];
      pushOptions.value = (Array.isArray(pushRows) ? pushRows : []).map(
        row => ({ label: `${row.name || t('sysAdmin.credentialNotify.pushConfigFallback', { id: row.pushId })} [${row.pushId}]`, value: row.pushId })
      );
    } catch (e) {
      proxy.$modal.msgError(t('sysAdmin.credentialNotify.loadFailed'));
    } finally {
      loading.value = false;
    }
  };

  const handleSave = async () => {
    if (form.value.enabled) {
      if (needPush() && !(form.value.pushIds || []).length) {
        return proxy.$modal.msgError(t('sysAdmin.credentialNotify.pushIdsRequired'));
      }
      if (needFeishu() && (!(form.value.appChatIds || []).length || !form.value.appId?.trim()
        || (!form.value.appSecret?.trim() && !form.value.appSecretConfigured))) {
        return proxy.$modal.msgError(t('sysAdmin.credentialNotify.feishuFieldsRequired'));
      }
      if (!form.value.messageTemplate?.trim()) {
        return proxy.$modal.msgError(t('sysAdmin.credentialNotify.templateRequired'));
      }
    }
    saving.value = true;
    try {
      await saveCredentialNotifyConfig({ ...form.value });
      proxy.$modal.msgSuccess(t('sysAdmin.common.saveSuccess'));
      loadConfig();
    } catch (e) {
      proxy.$modal.msgError(e?.message || t('sysAdmin.credentialNotify.saveFailed'));
    } finally {
      saving.value = false;
    }
  };

  const resetTemplate = () => {
    form.value.messageTemplate = DEFAULT_TEMPLATE.value;
  };

  onMounted(loadConfig);
</script>

<template>
  <el-card v-loading="loading" shadow="never">
    <template #header>
      <div class="card-header">
        <span>{{ $t('sysAdmin.credentialNotify.title') }}</span>
        <el-tag effect="plain">{{ $t('sysAdmin.credentialNotify.headerTag') }}</el-tag>
      </div>
    </template>

    <el-form label-width="150px">
      <el-row :gutter="24">
        <el-col :xs="24" :lg="12">
          <el-form-item :label="$t('sysAdmin.credentialNotify.masterSwitch')">
            <el-switch v-model="form.enabled" inline-prompt :active-text="$t('sysAdmin.common.on')" :inactive-text="$t('sysAdmin.common.off')" />
            <span class="form-tip">{{ $t('sysAdmin.credentialNotify.masterSwitchTip') }}</span>
          </el-form-item>
        </el-col>
        <el-col :xs="24" :lg="12">
          <el-form-item :label="$t('sysAdmin.credentialNotify.sendMode')">
            <el-select v-model="form.sendMode" class="w100">
              <el-option v-for="opt in sendModeOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
            </el-select>
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="24">
        <el-col :xs="24" :lg="12">
          <el-form-item :label="$t('sysAdmin.credentialNotify.expiringSwitch')">
            <el-switch v-model="form.expiringEnabled" />
            <span class="form-tip">{{ $t('sysAdmin.credentialNotify.expiringTip') }}</span>
          </el-form-item>
        </el-col>
        <el-col :xs="24" :lg="12">
          <el-form-item :label="$t('sysAdmin.credentialNotify.expiringAhead')">
            <el-input-number v-model="form.expiringAheadHours" :min="1" :max="720" :step="12" />
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="24">
        <el-col :xs="24" :lg="12">
          <el-form-item :label="$t('sysAdmin.credentialNotify.refreshFailedSwitch')">
            <el-switch v-model="form.refreshFailedEnabled" />
            <span class="form-tip">{{ $t('sysAdmin.credentialNotify.refreshFailedTip') }}</span>
          </el-form-item>
        </el-col>
        <el-col :xs="24" :lg="12">
          <el-form-item :label="$t('sysAdmin.credentialNotify.throttleWindow')">
            <el-input-number v-model="form.throttleHours" :min="1" :max="720" :step="6" />
            <span class="form-tip">{{ $t('sysAdmin.credentialNotify.throttleTip') }}</span>
          </el-form-item>
        </el-col>
      </el-row>
      <el-form-item v-if="needPush()" :label="$t('sysAdmin.credentialNotify.pushTargets')">
        <el-select v-model="form.pushIds" multiple filterable :placeholder="$t('sysAdmin.credentialNotify.pushTargetsPlaceholder')" class="w100">
          <el-option v-for="opt in pushOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
        </el-select>
      </el-form-item>
      <template v-if="needFeishu()">
        <el-row :gutter="24">
          <el-col :xs="24" :lg="12">
            <el-form-item :label="$t('sysAdmin.credentialNotify.feishuAppId')">
              <el-input v-model="form.appId" :placeholder="$t('sysAdmin.credentialNotify.appIdPlaceholder')" clearable />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :lg="12">
            <el-form-item :label="$t('sysAdmin.credentialNotify.feishuAppSecret')">
              <el-input
                v-model="form.appSecret"
                type="password"
                :placeholder="form.appSecretConfigured ? $t('sysAdmin.oauth.secretConfigured') : $t('sysAdmin.credentialNotify.appSecretPlaceholder')"
                clearable
              />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item :label="$t('sysAdmin.credentialNotify.chatIds')">
          <el-select
            v-model="form.appChatIds"
            multiple
            filterable
            allow-create
            default-first-option
            :placeholder="$t('sysAdmin.credentialNotify.chatIdsPlaceholder')"
            class="w100"
          >
            <el-option v-for="id in form.appChatIds" :key="id" :label="id" :value="id" />
          </el-select>
        </el-form-item>
      </template>
      <el-form-item :label="$t('sysAdmin.credentialNotify.template')">
        <el-input
          v-model="form.messageTemplate"
          type="textarea"
          :rows="5"
          :placeholder="DEFAULT_TEMPLATE"
        />
        <div class="template-actions">
          <el-button link type="primary" size="small" @click="resetTemplate">{{ $t('sysAdmin.credentialNotify.resetTemplate') }}</el-button>
        </div>
        <div class="variable-help">
          {{ $t('sysAdmin.credentialNotify.availableVariables') }}
          <el-tag v-for="(desc, name) in templateVariables" :key="name" size="small" type="info" class="var-tag">
            ${{ name }}
          </el-tag>
          <span class="form-tip">{{ $t('sysAdmin.credentialNotify.templateTip') }}</span>
        </div>
      </el-form-item>
      <el-form-item>
        <el-button type="success" :loading="saving" @click="handleSave">{{ $t('sysAdmin.credentialNotify.saveNotifyConfig') }}</el-button>
      </el-form-item>
    </el-form>
  </el-card>
</template>

<style scoped>
  .card-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
  }
  .form-tip {
    margin-left: 8px;
    color: var(--el-text-color-secondary);
    font-size: 12px;
  }
  .w100 {
    width: 100%;
  }
  .template-actions {
    width: 100%;
    margin-top: 4px;
    text-align: right;
  }
  .variable-help {
    width: 100%;
    margin-top: 4px;
    line-height: 1.8;
  }
  .var-tag {
    margin-right: 6px;
  }
</style>
