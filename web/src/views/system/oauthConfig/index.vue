<template>
  <div class="app-container">
    <el-card v-loading="loading" class="box-card">
      <template #header>
        <div class="card-header">
          <span>{{ $t('sysAdmin.oauth.title') }}</span>
          <div class="card-header-actions">
            <el-button type="primary" icon="Check" :loading="saving" @click="handleSave">{{ $t('sysAdmin.oauth.saveConfig') }}</el-button>
          </div>
        </div>
      </template>

      <el-alert
        v-if="!config.wecom.enabled && !config.feishu.enabled"
        :title="$t('sysAdmin.oauth.allDisabledAlert')"
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 16px"
      />

      <el-form label-width="180px" style="max-width: 760px">
        <el-divider content-position="left">{{ $t('sysAdmin.oauth.wecomSection') }}</el-divider>

        <el-form-item :label="$t('sysAdmin.oauth.wecomLogin')">
          <el-switch v-model="config.wecom.enabled" />
          <span class="form-tip">{{ $t('sysAdmin.oauth.wecomDisableTip') }}</span>
        </el-form-item>

        <template v-if="config.wecom.enabled">
          <el-form-item :label="$t('sysAdmin.oauth.corpId')">
            <el-input v-model="config.wecom.corpId" :placeholder="$t('sysAdmin.oauth.corpIdPlaceholder')" />
          </el-form-item>
          <el-form-item :label="$t('sysAdmin.oauth.agentId')">
            <el-input v-model="config.wecom.agentId" :placeholder="$t('sysAdmin.oauth.agentIdPlaceholder')" />
          </el-form-item>
          <el-form-item :label="$t('sysAdmin.oauth.appSecret')">
            <el-input v-model="config.wecom.appSecret" type="password" show-password
                      :placeholder="wecomSecretPlaceholder" />
            <span class="form-tip">{{ wecomSecretHint }}</span>
          </el-form-item>
          <el-form-item :label="$t('sysAdmin.oauth.redirectUri')">
            <el-input v-model="config.wecom.redirectUri" :placeholder="$t('sysAdmin.oauth.wecomRedirectPlaceholder')" />
            <span class="form-tip">{{ $t('sysAdmin.oauth.wecomRedirectTip') }}</span>
          </el-form-item>
        </template>

        <el-divider content-position="left">{{ $t('sysAdmin.oauth.feishuSection') }}</el-divider>

        <el-form-item :label="$t('sysAdmin.oauth.feishuLogin')">
          <el-switch v-model="config.feishu.enabled" />
          <span class="form-tip">{{ $t('sysAdmin.oauth.feishuEnableTip') }}</span>
        </el-form-item>

        <template v-if="config.feishu.enabled">
          <el-form-item :label="$t('sysAdmin.oauth.appId')">
            <el-input v-model="config.feishu.appId" :placeholder="$t('sysAdmin.oauth.feishuAppIdPlaceholder')" />
          </el-form-item>
          <el-form-item :label="$t('sysAdmin.oauth.appSecret')">
            <el-input v-model="config.feishu.appSecret" type="password" show-password
                      :placeholder="feishuSecretPlaceholder" />
            <span class="form-tip">{{ feishuSecretHint }}</span>
          </el-form-item>
          <el-form-item :label="$t('sysAdmin.oauth.redirectUri')">
            <el-input v-model="config.feishu.redirectUri" :placeholder="$t('sysAdmin.oauth.feishuRedirectPlaceholder')" />
            <span class="form-tip">{{ $t('sysAdmin.oauth.feishuRedirectTip') }}</span>
          </el-form-item>
        </template>

        <el-divider content-position="left">{{ $t('sysAdmin.oauth.firstLoginSection') }}</el-divider>

        <el-form-item :label="$t('sysAdmin.oauth.autoRegister')">
          <el-switch v-model="config.autoRegister" />
          <span class="form-tip">{{ $t('sysAdmin.oauth.autoRegisterTip') }}</span>
        </el-form-item>

        <el-alert
          type="warning"
          :closable="false"
          show-icon
          :title="$t('sysAdmin.oauth.notesTitle')"
          style="margin-top: 8px"
          :description="$t('sysAdmin.oauth.notesDescription')"
        />
      </el-form>
    </el-card>
  </div>
</template>

<script setup name="OauthConfig">
// 三方登录配置页（管理员）：企业微信/飞书扫码登录凭证、回调地址与首次登录自动注册开关。
// 后端 sys.login.oauth 单 JSON 键存储；Secret 回显为掩码，保持占位提交时沿用原值。
import { getOauthAdminConfig, saveOauthAdminConfig } from '@/api/oauth';
import { useI18n } from 'vue-i18n';

const { t } = useI18n();
const {proxy} = getCurrentInstance();

const loading = ref(false);
const saving = ref(false);
// 两个渠道的原始 Secret 是否已配置（决定占位提示）
const hasSavedWecomSecret = ref(false);
const hasSavedFeishuSecret = ref(false);

const config = ref({
  wecom: {
    enabled: false,
    corpId: '',
    agentId: '',
    appSecret: '',
    redirectUri: ''
  },
  feishu: {
    enabled: false,
    appId: '',
    appSecret: '',
    redirectUri: ''
  },
  autoRegister: false
});

const wecomSecretPlaceholder = computed(() =>
  hasSavedWecomSecret.value ? t('sysAdmin.oauth.secretConfigured') : t('sysAdmin.oauth.wecomSecretPlaceholder')
);

const wecomSecretHint = computed(() =>
  hasSavedWecomSecret.value ? t('sysAdmin.oauth.secretKeepPlaceholder') : t('sysAdmin.oauth.secretMaskHint')
);

const feishuSecretPlaceholder = computed(() =>
  hasSavedFeishuSecret.value ? t('sysAdmin.oauth.secretConfigured') : t('sysAdmin.oauth.feishuSecretPlaceholder')
);

const feishuSecretHint = computed(() =>
  hasSavedFeishuSecret.value ? t('sysAdmin.oauth.secretKeepPlaceholder') : t('sysAdmin.oauth.secretMaskHint')
);

function getConfig() {
  loading.value = true;
  getOauthAdminConfig().then(res => {
    const data = res.data || {};
    const wecom = data.wecom || {};
    const feishu = data.feishu || {};
    hasSavedWecomSecret.value = !!wecom.appSecret;
    hasSavedFeishuSecret.value = !!feishu.appSecret;
    config.value = {
      wecom: {
        enabled: !!wecom.enabled,
        corpId: wecom.corpId || '',
        agentId: wecom.agentId || '',
        appSecret: wecom.appSecret || '',
        redirectUri: wecom.redirectUri || ''
      },
      feishu: {
        enabled: !!feishu.enabled,
        appId: feishu.appId || '',
        appSecret: feishu.appSecret || '',
        redirectUri: feishu.redirectUri || ''
      },
      autoRegister: !!data.autoRegister
    };
  }).finally(() => {
    loading.value = false;
  });
}

function handleSave() {
  const wecom = config.value.wecom;
  if (wecom.enabled && (!wecom.corpId || !wecom.agentId || !wecom.redirectUri)) {
    proxy.$modal.msgWarning(t('sysAdmin.oauth.wecomFieldsRequired'));
    return;
  }
  if (wecom.enabled && !wecom.appSecret) {
    proxy.$modal.msgWarning(t('sysAdmin.oauth.wecomSecretRequired'));
    return;
  }
  const feishu = config.value.feishu;
  if (feishu.enabled && (!feishu.appId || !feishu.redirectUri)) {
    proxy.$modal.msgWarning(t('sysAdmin.oauth.feishuFieldsRequired'));
    return;
  }
  if (feishu.enabled && !feishu.appSecret) {
    proxy.$modal.msgWarning(t('sysAdmin.oauth.feishuSecretRequired'));
    return;
  }
  saving.value = true;
  saveOauthAdminConfig({
    wecom: {...config.value.wecom},
    feishu: {...config.value.feishu},
    autoRegister: config.value.autoRegister
  }).then(() => {
    proxy.$modal.msgSuccess(t('sysAdmin.common.saveSuccess'));
    getConfig();
  }).finally(() => {
    saving.value = false;
  });
}

getConfig();
</script>

<style scoped>
.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}

.card-header-actions {
  display: flex;
  gap: 12px;
}

.form-tip {
  display: block;
  margin-top: 4px;
  color: #909399;
  font-size: 12px;
  line-height: 1.5;
}
</style>
