<script setup name="ExceptionAlertConfigCard">
  /**
   * 服务端异常告警配置卡（服务端日志页"异常告警配置"折叠区）。
   *
   * 配置语义（与后端 ExceptionAlertService 同构，完整说明见 web/public/docs/exception-alert.md）：
   * - 总开关默认关；去重窗口内同指纹不重发；告警时段外静默（事件保留）；
   * - 过滤模式 blacklist=全告警但排除 / whitelist=只有白名单内的异常类型才告警；
   * - 渠道复用推送配置（pushIds）与飞书应用直发（appChatIds+凭证），与凭证提醒卡同款三件套；
   * - 电话加急为可选增强：群告警发送成功后按累计发生次数阈值对 openIds 发 urgent_phone；
   * - 保存走 PUT /monitor/exception-alert/config，appSecret 不回显（留空沿用原值）。
   */
  import { getCurrentInstance, onMounted, ref } from 'vue';
  import { useI18n } from 'vue-i18n';
  import { allPushConfig } from '@/api/hrm/push';
  import { getExceptionAlertConfig, saveExceptionAlertConfig } from '@/api/monitor/exceptionAlert';

  const { t } = useI18n();
  const { proxy } = getCurrentInstance();

  const loading = ref(false);
  const saving = ref(false);
  const pushOptions = ref([]);

  // 发送方式/过滤模式选项（label 为展示文案走 i18n，value 为后端逻辑值保持原样）
  const sendModeOptions = computed(() => [
    { label: t('monitor.exceptionAlert.sendModePush'), value: 'push_config' },
    { label: t('monitor.exceptionAlert.sendModeFeishu'), value: 'feishu_app' },
    { label: t('monitor.exceptionAlert.sendModeHybrid'), value: 'hybrid' },
  ]);
  const filterModeOptions = computed(() => [
    { label: t('monitor.exceptionAlert.filterModeBlacklist'), value: 'blacklist' },
    { label: t('monitor.exceptionAlert.filterModeWhitelist'), value: 'whitelist' },
  ]);

  const emptyForm = () => ({
    enabled: false,
    filterMode: 'blacklist',
    errorTypeBlacklist: [],
    errorTypeWhitelist: [],
    moduleBlacklist: [],
    dedupWindowMinutes: 30,
    alertStartHour: 0,
    alertEndHour: 24,
    sendMode: 'push_config',
    pushIds: [],
    appChatIds: [],
    appId: '',
    appSecret: '',
    appSecretConfigured: false,
    phoneUrgent: { enabled: false, openIds: [], occurThreshold: 1 },
  });
  const form = ref(emptyForm());

  const needPush = () => ['push_config', 'hybrid'].includes(form.value.sendMode);
  const needFeishu = () => ['feishu_app', 'hybrid'].includes(form.value.sendMode);
  const isWhitelist = () => form.value.filterMode === 'whitelist';

  const loadConfig = async () => {
    loading.value = true;
    try {
      const [cfgRes, pushRes] = await Promise.all([
        getExceptionAlertConfig(),
        allPushConfig({ pageNum: 1, pageSize: 500 }),
      ]);
      const config = cfgRes?.data?.config || {};
      const phone = { ...emptyForm().phoneUrgent, ...(config.phoneUrgent || {}) };
      form.value = { ...emptyForm(), ...config, phoneUrgent: phone };
      // appSecret 不回显，仅保留"已配置"标记（与凭证提醒卡同款）
      form.value.appSecret = '';
      form.value.appSecretConfigured = Boolean(config.appSecretConfigured);
      // /hrm/pushManager/all 返回 data 顶层数组（行字段 pushId/name）
      const pushRows = pushRes?.data || pushRes?.rows || [];
      pushOptions.value = (Array.isArray(pushRows) ? pushRows : []).map(
        row => ({ label: `${row.name || t('monitor.exceptionAlert.pushConfigName', { id: row.pushId })} [${row.pushId}]`, value: row.pushId })
      );
    } catch (e) {
      proxy.$modal.msgError(t('monitor.exceptionAlert.loadFailed'));
    } finally {
      loading.value = false;
    }
  };

  const handleSave = async () => {
    const f = form.value;
    const hourErr = t('monitor.exceptionAlert.hourRangeInvalid');
    if (!Number.isInteger(f.alertStartHour) || f.alertStartHour < 0 || f.alertStartHour > 23) {
      return proxy.$modal.msgError(hourErr);
    }
    if (!Number.isInteger(f.alertEndHour) || f.alertEndHour < 1 || f.alertEndHour > 24) {
      return proxy.$modal.msgError(hourErr);
    }
    if (f.alertStartHour >= f.alertEndHour) {
      return proxy.$modal.msgError(t('monitor.exceptionAlert.startLessThanEnd'));
    }
    if (isWhitelist() && f.enabled && !(f.errorTypeWhitelist || []).length) {
      return proxy.$modal.msgError(t('monitor.exceptionAlert.whitelistRequired'));
    }
    if (f.enabled) {
      if (needPush() && !(f.pushIds || []).length) {
        return proxy.$modal.msgError(t('monitor.exceptionAlert.pushIdsRequired'));
      }
      if (needFeishu() && (!(f.appChatIds || []).length || !f.appId?.trim())) {
        return proxy.$modal.msgError(t('monitor.exceptionAlert.feishuAppRequired'));
      }
      if (f.phoneUrgent?.enabled) {
        if (!(f.phoneUrgent.openIds || []).length) {
          return proxy.$modal.msgError(t('monitor.exceptionAlert.openIdsRequired'));
        }
        if (!needFeishu()) {
          return proxy.$modal.msgError(t('monitor.exceptionAlert.phoneUrgentNeedFeishu'));
        }
        if (!f.appSecret?.trim() && !f.appSecretConfigured) {
          return proxy.$modal.msgError(t('monitor.exceptionAlert.appSecretRequired'));
        }
      }
    }
    saving.value = true;
    try {
      await saveExceptionAlertConfig({ ...f });
      proxy.$modal.msgSuccess(t('monitor.common.saveSuccess'));
      loadConfig();
    } catch (e) {
      proxy.$modal.msgError(e?.message || t('monitor.exceptionAlert.saveFailed'));
    } finally {
      saving.value = false;
    }
  };

  onMounted(loadConfig);
</script>

<template>
  <el-card v-loading="loading" shadow="never">
    <template #header>
      <div class="card-header">
        <span>{{ $t('monitor.exceptionAlert.title') }}</span>
        <el-tag effect="plain" size="small">{{ $t('monitor.exceptionAlert.headerTag') }}</el-tag>
      </div>
    </template>

    <el-form label-width="170px">
      <el-row :gutter="24">
        <el-col :xs="24" :lg="12">
          <el-form-item :label="$t('monitor.exceptionAlert.masterSwitch')">
            <el-switch v-model="form.enabled" inline-prompt :active-text="$t('monitor.metrics.on')" :inactive-text="$t('monitor.metrics.off')" />
            <span class="form-tip">{{ $t('monitor.exceptionAlert.masterSwitchTip') }}</span>
          </el-form-item>
        </el-col>
        <el-col :xs="24" :lg="12">
          <el-form-item :label="$t('monitor.exceptionAlert.sendMode')">
            <el-select v-model="form.sendMode" class="w100">
              <el-option v-for="opt in sendModeOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
            </el-select>
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="24">
        <el-col :xs="24" :lg="12">
          <el-form-item :label="$t('monitor.exceptionAlert.dedupWindow')">
            <el-input-number v-model="form.dedupWindowMinutes" :min="1" :max="1440" :step="10" />
            <span class="form-tip">{{ $t('monitor.exceptionAlert.dedupWindowTip') }}</span>
          </el-form-item>
        </el-col>
        <el-col :xs="24" :lg="12">
          <el-form-item :label="$t('monitor.exceptionAlert.alertHours')">
            <div class="hour-range">
              <el-input-number v-model="form.alertStartHour" :min="0" :max="23" :step="1" controls-position="right" />
              <span class="hour-sep">{{ $t('monitor.exceptionAlert.to') }}</span>
              <el-input-number v-model="form.alertEndHour" :min="1" :max="24" :step="1" controls-position="right" />
              <span class="form-tip">{{ $t('monitor.exceptionAlert.alertHoursTip') }}</span>
            </div>
          </el-form-item>
        </el-col>
      </el-row>
      <el-form-item :label="$t('monitor.exceptionAlert.filterMode')">
        <el-radio-group v-model="form.filterMode">
          <el-radio-button v-for="opt in filterModeOptions" :key="opt.value" :value="opt.value">{{ opt.label }}</el-radio-button>
        </el-radio-group>
      </el-form-item>
      <el-form-item v-if="isWhitelist()" :label="$t('monitor.exceptionAlert.typeWhitelist')">
        <el-select
          v-model="form.errorTypeWhitelist"
          multiple
          filterable
          allow-create
          default-first-option
          :placeholder="$t('monitor.exceptionAlert.typeWhitelistPlaceholder')"
          class="w100"
        >
          <el-option v-for="item in form.errorTypeWhitelist" :key="item" :label="item" :value="item" />
        </el-select>
        <span class="form-tip">{{ $t('monitor.exceptionAlert.typeWhitelistTip') }}</span>
      </el-form-item>
      <template v-else>
        <el-form-item :label="$t('monitor.exceptionAlert.typeBlacklist')">
          <el-select
            v-model="form.errorTypeBlacklist"
            multiple
            filterable
            allow-create
            default-first-option
            :placeholder="$t('monitor.exceptionAlert.typeBlacklistPlaceholder')"
            class="w100"
          >
            <el-option v-for="item in form.errorTypeBlacklist" :key="item" :label="item" :value="item" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('monitor.exceptionAlert.moduleBlacklist')">
          <el-select
            v-model="form.moduleBlacklist"
            multiple
            filterable
            allow-create
            default-first-option
            :placeholder="$t('monitor.exceptionAlert.moduleBlacklistPlaceholder')"
            class="w100"
          >
            <el-option v-for="item in form.moduleBlacklist" :key="item" :label="item" :value="item" />
          </el-select>
          <span class="form-tip">{{ $t('monitor.exceptionAlert.moduleBlacklistTip') }}</span>
        </el-form-item>
      </template>
      <el-form-item v-if="needPush()" :label="$t('monitor.exceptionAlert.pushTargets')">
        <el-select v-model="form.pushIds" multiple filterable :placeholder="$t('monitor.exceptionAlert.pushTargetsPlaceholder')" class="w100">
          <el-option v-for="opt in pushOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
        </el-select>
      </el-form-item>
      <template v-if="needFeishu()">
        <el-row :gutter="24">
          <el-col :xs="24" :lg="12">
            <el-form-item :label="$t('monitor.exceptionAlert.feishuAppId')">
              <el-input v-model="form.appId" :placeholder="$t('monitor.exceptionAlert.appIdPlaceholder')" clearable />
            </el-form-item>
          </el-col>
          <el-col :xs="24" :lg="12">
            <el-form-item :label="$t('monitor.exceptionAlert.feishuAppSecret')">
              <el-input
                v-model="form.appSecret"
                type="password"
                :placeholder="form.appSecretConfigured ? $t('monitor.exceptionAlert.appSecretConfigured') : $t('monitor.exceptionAlert.appSecretPlaceholder')"
                clearable
              />
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item :label="$t('monitor.exceptionAlert.chatIds')">
          <el-select
            v-model="form.appChatIds"
            multiple
            filterable
            allow-create
            default-first-option
            :placeholder="$t('monitor.exceptionAlert.chatIdsPlaceholder')"
            class="w100"
          >
            <el-option v-for="id in form.appChatIds" :key="id" :label="id" :value="id" />
          </el-select>
        </el-form-item>
      </template>
      <el-form-item :label="$t('monitor.exceptionAlert.phoneUrgent')">
        <el-switch v-model="form.phoneUrgent.enabled" :disabled="!needFeishu()" />
        <span class="form-tip">
          {{ $t('monitor.exceptionAlert.phoneUrgentTip') }}
        </span>
      </el-form-item>
      <template v-if="form.phoneUrgent.enabled">
        <el-form-item :label="$t('monitor.exceptionAlert.urgentTargets')">
          <el-select
            v-model="form.phoneUrgent.openIds"
            multiple
            filterable
            allow-create
            default-first-option
            :placeholder="$t('monitor.exceptionAlert.urgentTargetsPlaceholder')"
            class="w100"
          >
            <el-option v-for="id in form.phoneUrgent.openIds" :key="id" :label="id" :value="id" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('monitor.exceptionAlert.urgentThreshold')">
          <el-input-number v-model="form.phoneUrgent.occurThreshold" :min="1" :max="100000" :step="1" />
          <span class="form-tip">{{ $t('monitor.exceptionAlert.urgentThresholdTip') }}</span>
        </el-form-item>
      </template>
      <el-form-item>
        <el-button type="success" :loading="saving" @click="handleSave">{{ $t('monitor.exceptionAlert.saveConfig') }}</el-button>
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
  .hour-range {
    width: 100%;
    display: flex;
    align-items: center;
    flex-wrap: wrap;
    gap: 4px;
  }
  .hour-sep {
    margin: 0 4px;
  }
</style>
