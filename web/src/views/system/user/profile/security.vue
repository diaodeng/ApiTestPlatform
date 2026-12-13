<template>
  <div v-loading="loading">
    <el-alert
      v-if="status.enforced && !status.enabled"
      :title="enforceAlertText"
      type="warning"
      :closable="false"
      show-icon
      style="margin-bottom: 16px"
    />

    <!-- 状态卡 -->
    <el-descriptions :title="$t('sysAdmin.security.currentStatus')" :column="3" border style="margin-bottom: 24px">
      <el-descriptions-item :label="$t('sysAdmin.security.twoFactor')">
        <el-tag v-if="status.enabled" type="success">{{ $t('sysAdmin.security.enabled') }}</el-tag>
        <el-tag v-else type="info">{{ $t('sysAdmin.security.notEnabled') }}</el-tag>
      </el-descriptions-item>
      <el-descriptions-item :label="$t('sysAdmin.security.authChannel')">
        {{ status.enabled ? (methodLabels[status.method] || status.method) : '—' }}
      </el-descriptions-item>
      <el-descriptions-item :label="$t('sysAdmin.security.bindTarget')">
        {{ status.enabled ? (status.target || '—') : '—' }}
      </el-descriptions-item>
    </el-descriptions>

    <!-- 未开启：开启入口 -->
    <template v-if="!status.enabled">
      <el-alert
        v-if="!status.globalEnabled"
        :title="$t('sysAdmin.security.notGlobalEnabled')"
        type="info"
        :closable="false"
      />
      <template v-else>
        <el-form label-width="120px" style="max-width: 460px">
          <el-form-item :label="$t('sysAdmin.security.selectChannel')">
            <el-radio-group v-model="setupMethod">
              <el-radio-button
                v-for="m in status.allowedMethods"
                :key="m"
                :value="m"
              >{{ methodLabels[m] || m }}</el-radio-button>
            </el-radio-group>
          </el-form-item>

          <!-- 邮箱渠道：绑定邮箱 -->
          <el-form-item v-if="setupMethod === 'email'" :label="$t('sysAdmin.security.bindEmail')">
            <el-input v-model="emailTarget" :placeholder="userEmail ? userEmail : $t('sysAdmin.security.emailPlaceholder')" />
            <div class="form-tip">{{ userEmail ? $t('sysAdmin.security.emailFromProfile') : $t('sysAdmin.security.emailNotFilled') }}</div>
          </el-form-item>

          <el-form-item>
            <el-button type="primary" :loading="setupLoading" @click="handleSetup">
              {{ setupMethod === 'totp' ? $t('sysAdmin.security.genQrcode') : $t('sysAdmin.security.sendCode') }}
            </el-button>
          </el-form-item>
        </el-form>

        <!-- TOTP 绑定向导：二维码 + 输码确认 -->
        <el-dialog v-model="totpDialogVisible" :title="$t('sysAdmin.security.totpDialogTitle')" width="420px" append-to-body>
          <ol class="bind-steps">
            <li>{{ $t('sysAdmin.security.totpStep1') }}</li>
            <li>{{ $t('sysAdmin.security.totpStep2') }}</li>
          </ol>
          <div class="qrcode-box">
            <img v-if="totpQrcodeDataUrl" :src="totpQrcodeDataUrl" :alt="$t('sysAdmin.security.totpQrcodeAlt')" />
          </div>
          <div class="secret-text">{{ $t('sysAdmin.security.manualSecret') }}{{ totpSecret }}</div>
          <el-input v-model="totpCode" :placeholder="$t('sysAdmin.security.totpCodePlaceholder')" maxlength="6" style="margin-top: 12px" />
          <template #footer>
            <el-button @click="totpDialogVisible = false">{{ $t('sysAdmin.common.cancel') }}</el-button>
            <el-button type="primary" :loading="confirmLoading" @click="handleConfirmTotp">{{ $t('sysAdmin.security.confirmBind') }}</el-button>
          </template>
        </el-dialog>

        <!-- 邮箱绑定：输码确认 -->
        <el-dialog v-model="emailDialogVisible" :title="$t('sysAdmin.security.emailCodeDialogTitle')" width="420px" append-to-body>
          <p>{{ $t('sysAdmin.security.codeSentTo') }} {{ maskedEmail }}，{{ $t('sysAdmin.security.codeValidMinutes') }}</p>
          <el-input v-model="emailCode" :placeholder="$t('sysAdmin.security.codePlaceholder')" maxlength="6" />
          <template #footer>
            <el-button @click="emailDialogVisible = false">{{ $t('sysAdmin.common.cancel') }}</el-button>
            <el-button type="primary" :loading="confirmLoading" @click="handleConfirmEmail">{{ $t('sysAdmin.security.confirmBind') }}</el-button>
          </template>
        </el-dialog>
      </template>
    </template>

    <!-- 已开启：管理入口 -->
    <template v-else>
      <el-space wrap>
        <el-button type="danger" plain icon="Lock" @click="disableDialogVisible = true">{{ $t('sysAdmin.security.disable2FA') }}</el-button>
        <el-button plain icon="RefreshLeft" @click="regenDialogVisible = true">{{ $t('sysAdmin.security.regenerateRecovery') }}</el-button>
      </el-space>
      <div class="form-tip" style="margin-top: 12px">
        {{ $t('sysAdmin.security.remainingRecovery', { n: remainingRecoveryCount }) }}{{ $t('sysAdmin.security.recoveryVerifyTip') }}
      </div>
    </template>

    <!-- 关闭二次认证：验证码确认 -->
    <el-dialog v-model="disableDialogVisible" :title="$t('sysAdmin.security.disable2FA')" width="420px" append-to-body>
      <p>{{ $t('sysAdmin.security.disableVerifyTipPrefix') }}（{{ methodLabels[status.method] }}）{{ $t('sysAdmin.security.disableVerifyTipSuffix') }}</p>
      <el-input
        v-model="operationCode"
        :placeholder="status.method === 'totp' ? $t('sysAdmin.security.totpCodePlaceholder') : $t('sysAdmin.security.emailCodePlaceholder')"
      />
      <template #footer>
        <el-button @click="disableDialogVisible = false">{{ $t('sysAdmin.common.cancel') }}</el-button>
        <el-button type="danger" :loading="operationLoading" @click="handleDisable">{{ $t('sysAdmin.security.confirmDisable') }}</el-button>
      </template>
    </el-dialog>

    <!-- 重新生成恢复码：验证码确认 -->
    <el-dialog v-model="regenDialogVisible" :title="$t('sysAdmin.security.regenerateRecovery')" width="420px" append-to-body>
      <p>{{ $t('sysAdmin.security.regenVerifyTipPrefix') }}（{{ methodLabels[status.method] }}）{{ $t('sysAdmin.security.regenVerifyTipSuffix') }}</p>
      <el-input
        v-model="operationCode"
        :placeholder="status.method === 'totp' ? $t('sysAdmin.security.totpCodePlaceholder') : $t('sysAdmin.security.emailCodePlaceholder')"
      />
      <template #footer>
        <el-button @click="regenDialogVisible = false">{{ $t('sysAdmin.common.cancel') }}</el-button>
        <el-button type="primary" :loading="operationLoading" @click="handleRegenerate">{{ $t('sysAdmin.security.confirmRegen') }}</el-button>
      </template>
    </el-dialog>

    <!-- 恢复码展示（仅一次） -->
    <el-dialog v-model="recoveryDialogVisible" :title="$t('sysAdmin.security.saveRecoveryTitle')" width="480px" append-to-body :close-on-click-modal="false">
      <el-alert
        :title="$t('sysAdmin.security.recoveryAlert')"
        type="warning"
        :closable="false"
        show-icon
      />
      <div class="recovery-codes">
        <span v-for="code in recoveryCodes" :key="code" class="recovery-code">{{ code }}</span>
      </div>
      <template #footer>
        <el-button @click="copyRecoveryCodes">{{ $t('sysAdmin.security.copyAll') }}</el-button>
        <el-button type="primary" @click="recoveryDialogVisible = false">{{ $t('sysAdmin.security.saved') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="ProfileSecurity">
import QRCode from 'qrcode';
import { useI18n } from 'vue-i18n';
import {
  confirm2FA,
  disable2FA,
  getMy2FAStatus,
  regenerate2FARecoveryCodes,
  setup2FA
} from '@/api/2fa';

const {proxy} = getCurrentInstance();
const { t } = useI18n();
import useUserStore from '@/store/modules/user';

const userStore = useUserStore();

const methodLabels = {totp: t('sysAdmin.security.methodTotp'), email: t('sysAdmin.security.methodEmail'), sms: t('sysAdmin.security.methodSms'), feishu: t('sysAdmin.security.methodFeishu'), wechat: t('sysAdmin.security.methodWechat')};

const loading = ref(false);
const setupLoading = ref(false);
const confirmLoading = ref(false);
const operationLoading = ref(false);

const status = ref({
  enabled: false,
  method: null,
  target: null,
  globalEnabled: false,
  allowedMethods: [],
  enforced: false,
  graceRemainingDays: null
});

const setupMethod = ref('totp');
const emailTarget = ref('');
// TOTP 绑定向导状态
const totpDialogVisible = ref(false);
const totpSecret = ref('');
const totpOtpauthUri = ref('');
const totpQrcodeDataUrl = ref('');
const totpCode = ref('');
// 邮箱绑定向导状态
const emailDialogVisible = ref(false);
const emailCode = ref('');
// 关闭/重新生成共用的验证码输入
const disableDialogVisible = ref(false);
const regenDialogVisible = ref(false);
const operationCode = ref('');
// 恢复码展示
const recoveryDialogVisible = ref(false);
const recoveryCodes = ref([]);
const remainingRecoveryCount = ref(0);

const userEmail = computed(() => userStore.id ? '' : '');
// 个人资料邮箱从 profile 页传入不可行，直接从后端状态取不到原始邮箱时由用户填写
const maskedEmail = computed(() => status.value.target || emailTarget.value);

const enforceAlertText = computed(() => {
  if (status.value.graceRemainingDays !== null && status.value.graceRemainingDays !== undefined) {
    return t('sysAdmin.security.enforceGraceTip', { n: status.value.graceRemainingDays });
  }
  return t('sysAdmin.security.enforceTip');
});

function getStatus() {
  loading.value = true;
  getMy2FAStatus().then(res => {
    status.value = res.data || {};
    if (status.value.allowedMethods && status.value.allowedMethods.length > 0 && !status.value.allowedMethods.includes(setupMethod.value)) {
      setupMethod.value = status.value.allowedMethods[0];
    }
  }).finally(() => {
    loading.value = false;
  });
}

function showRecoveryCodes(codes) {
  recoveryCodes.value = codes || [];
  recoveryDialogVisible.value = true;
  refreshRecoveryCount();
}

function refreshRecoveryCount() {
  getMy2FAStatus().then(res => {
    // 关闭后状态刷新；剩余恢复码数量通过重新查询状态估算
    status.value = res.data || {};
  });
}

function handleSetup() {
  const target = setupMethod.value === 'email'
    ? (emailTarget.value.trim() || userEmail.value)
    : undefined;
  if (setupMethod.value === 'email' && !target) {
    proxy.$modal.msgWarning(t('sysAdmin.security.emailRequired'));
    return;
  }
  setupLoading.value = true;
  setup2FA({method: setupMethod.value, target: target}).then(res => {
    const data = res.data || {};
    if (setupMethod.value === 'totp') {
      totpSecret.value = data.secret || '';
      totpOtpauthUri.value = data.otpauthUri || '';
      totpCode.value = '';
      QRCode.toDataURL(totpOtpauthUri.value, {width: 220, margin: 1}).then(url => {
        totpQrcodeDataUrl.value = url;
        totpDialogVisible.value = true;
      });
    } else {
      // 邮箱渠道：记录待确认的绑定目标并弹输码框
      status.value.target = target;
      emailCode.value = '';
      emailDialogVisible.value = true;
    }
  }).finally(() => {
    setupLoading.value = false;
  });
}

function handleConfirmTotp() {
  if (!totpCode.value.trim()) {
    proxy.$modal.msgWarning(t('sysAdmin.security.codeRequired'));
    return;
  }
  confirmLoading.value = true;
  // TOTP：密钥通过 target 字段带回后端校验（绑定成功前不落库）
  confirm2FA({method: 'totp', code: totpCode.value.trim(), target: totpSecret.value}).then(res => {
    totpDialogVisible.value = false;
    proxy.$modal.msgSuccess(t('sysAdmin.security.bindSuccessSaveRecovery'));
    showRecoveryCodes(res.recoveryCodes || []);
    getStatus();
  }).finally(() => {
    confirmLoading.value = false;
  });
}

function handleConfirmEmail() {
  if (!emailCode.value.trim()) {
    proxy.$modal.msgWarning(t('sysAdmin.security.codeRequired'));
    return;
  }
  confirmLoading.value = true;
  confirm2FA({method: 'email', code: emailCode.value.trim(), target: emailTarget.value.trim()}).then(res => {
    emailDialogVisible.value = false;
    proxy.$modal.msgSuccess(t('sysAdmin.security.bindSuccessSaveRecovery'));
    showRecoveryCodes(res.recoveryCodes || []);
    getStatus();
  }).finally(() => {
    confirmLoading.value = false;
  });
}

function verifyThenOperate(apiCall) {
  if (!operationCode.value.trim()) {
    proxy.$modal.msgWarning(t('sysAdmin.security.codeRequired'));
    return;
  }
  operationLoading.value = true;
  apiCall(operationCode.value.trim()).then(res => {
    operationCode.value = '';
    return res;
  }).finally(() => {
    operationLoading.value = false;
  });
}

function handleDisable() {
  verifyThenOperate(code => disable2FA({code: code}).then(() => {
    disableDialogVisible.value = false;
    proxy.$modal.msgSuccess(t('sysAdmin.security.disabled2FA'));
    getStatus();
  }));
}

function handleRegenerate() {
  verifyThenOperate(code => regenerate2FARecoveryCodes({code: code}).then(res => {
    regenDialogVisible.value = false;
    proxy.$modal.msgSuccess(t('sysAdmin.security.regenSuccess'));
    showRecoveryCodes(res.recoveryCodes || []);
  }));
}

function copyRecoveryCodes() {
  navigator.clipboard.writeText(recoveryCodes.value.join('\n')).then(() => {
    proxy.$modal.msgSuccess(t('sysAdmin.security.copiedToClipboard'));
  });
}

onMounted(() => {
  getStatus();
});
</script>

<style scoped>
.bind-steps {
  margin: 0 0 12px 18px;
  color: #606266;
  font-size: 13px;
  line-height: 1.8;
}

.qrcode-box {
  display: flex;
  justify-content: center;
  padding: 8px 0;
}

.secret-text {
  text-align: center;
  color: #909399;
  font-size: 12px;
  word-break: break-all;
}

.recovery-codes {
  display: grid;
  grid-template-columns: repeat(2, 1fr);
  gap: 8px;
  margin-top: 12px;
}

.recovery-code {
  padding: 6px 10px;
  background: #f5f7fa;
  border-radius: 4px;
  font-family: monospace;
  font-size: 14px;
  text-align: center;
}

.form-tip {
  color: #909399;
  font-size: 12px;
}
</style>
