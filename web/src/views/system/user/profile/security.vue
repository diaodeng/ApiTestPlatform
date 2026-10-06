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
    <el-descriptions title="当前状态" :column="3" border style="margin-bottom: 24px">
      <el-descriptions-item label="二次认证">
        <el-tag v-if="status.enabled" type="success">已开启</el-tag>
        <el-tag v-else type="info">未开启</el-tag>
      </el-descriptions-item>
      <el-descriptions-item label="认证渠道">
        {{ status.enabled ? (methodLabels[status.method] || status.method) : '—' }}
      </el-descriptions-item>
      <el-descriptions-item label="绑定目标">
        {{ status.enabled ? (status.target || '—') : '—' }}
      </el-descriptions-item>
    </el-descriptions>

    <!-- 未开启：开启入口 -->
    <template v-if="!status.enabled">
      <el-alert
        v-if="!status.globalEnabled"
        title="管理员未开启二次认证功能，如需使用请联系管理员。"
        type="info"
        :closable="false"
      />
      <template v-else>
        <el-form label-width="120px" style="max-width: 460px">
          <el-form-item label="选择渠道">
            <el-radio-group v-model="setupMethod">
              <el-radio-button
                v-for="m in status.allowedMethods"
                :key="m"
                :value="m"
              >{{ methodLabels[m] || m }}</el-radio-button>
            </el-radio-group>
          </el-form-item>

          <!-- 邮箱渠道：绑定邮箱 -->
          <el-form-item v-if="setupMethod === 'email'" label="绑定邮箱">
            <el-input v-model="emailTarget" :placeholder="userEmail ? userEmail : '请输入用于接收验证码的邮箱'" />
            <div class="form-tip">{{ userEmail ? '默认使用个人资料中的邮箱，可修改' : '个人资料未填写邮箱，请在此填写' }}</div>
          </el-form-item>

          <el-form-item>
            <el-button type="primary" :loading="setupLoading" @click="handleSetup">
              {{ setupMethod === 'totp' ? '生成绑定二维码' : '发送验证码' }}
            </el-button>
          </el-form-item>
        </el-form>

        <!-- TOTP 绑定向导：二维码 + 输码确认 -->
        <el-dialog v-model="totpDialogVisible" title="绑定动态口令" width="420px" append-to-body>
          <ol class="bind-steps">
            <li>使用 Google Authenticator、飞书、微信小程序「腾讯身份验证器」等验证器 App 扫描下方二维码；</li>
            <li>输入验证器显示的 6 位验证码完成绑定。</li>
          </ol>
          <div class="qrcode-box">
            <img v-if="totpQrcodeDataUrl" :src="totpQrcodeDataUrl" alt="TOTP 二维码" />
          </div>
          <div class="secret-text">手动输入密钥：{{ totpSecret }}</div>
          <el-input v-model="totpCode" placeholder="请输入6位验证码" maxlength="6" style="margin-top: 12px" />
          <template #footer>
            <el-button @click="totpDialogVisible = false">取消</el-button>
            <el-button type="primary" :loading="confirmLoading" @click="handleConfirmTotp">确认绑定</el-button>
          </template>
        </el-dialog>

        <!-- 邮箱绑定：输码确认 -->
        <el-dialog v-model="emailDialogVisible" title="输入邮箱验证码" width="420px" append-to-body>
          <p>验证码已发送至 {{ maskedEmail }}，5分钟内有效。</p>
          <el-input v-model="emailCode" placeholder="请输入验证码" maxlength="6" />
          <template #footer>
            <el-button @click="emailDialogVisible = false">取消</el-button>
            <el-button type="primary" :loading="confirmLoading" @click="handleConfirmEmail">确认绑定</el-button>
          </template>
        </el-dialog>
      </template>
    </template>

    <!-- 已开启：管理入口 -->
    <template v-else>
      <el-space wrap>
        <el-button type="danger" plain icon="Lock" @click="disableDialogVisible = true">关闭二次认证</el-button>
        <el-button plain icon="RefreshLeft" @click="regenDialogVisible = true">重新生成恢复码</el-button>
      </el-space>
      <div class="form-tip" style="margin-top: 12px">
        剩余可用恢复码：{{ remainingRecoveryCount }} 个。关闭或重新生成恢复码均需通过当前渠道验证。
      </div>
    </template>

    <!-- 关闭二次认证：验证码确认 -->
    <el-dialog v-model="disableDialogVisible" title="关闭二次认证" width="420px" append-to-body>
      <p>为防止会话被劫持后直接关闭二次认证，请输入当前渠道（{{ methodLabels[status.method] }}）的验证码确认关闭。</p>
      <el-input
        v-model="operationCode"
        :placeholder="status.method === 'totp' ? '请输入6位动态口令' : '请输入邮箱验证码'"
      />
      <template #footer>
        <el-button @click="disableDialogVisible = false">取消</el-button>
        <el-button type="danger" :loading="operationLoading" @click="handleDisable">确认关闭</el-button>
      </template>
    </el-dialog>

    <!-- 重新生成恢复码：验证码确认 -->
    <el-dialog v-model="regenDialogVisible" title="重新生成恢复码" width="420px" append-to-body>
      <p>旧恢复码将全部作废，请输入当前渠道（{{ methodLabels[status.method] }}）的验证码确认。</p>
      <el-input
        v-model="operationCode"
        :placeholder="status.method === 'totp' ? '请输入6位动态口令' : '请输入邮箱验证码'"
      />
      <template #footer>
        <el-button @click="regenDialogVisible = false">取消</el-button>
        <el-button type="primary" :loading="operationLoading" @click="handleRegenerate">确认重新生成</el-button>
      </template>
    </el-dialog>

    <!-- 恢复码展示（仅一次） -->
    <el-dialog v-model="recoveryDialogVisible" title="请保存恢复码" width="480px" append-to-body :close-on-click-modal="false">
      <el-alert
        title="恢复码仅本次展示，请立即复制保存到安全的地方。每个恢复码只能使用一次，用于无法获取验证码时登录。"
        type="warning"
        :closable="false"
        show-icon
      />
      <div class="recovery-codes">
        <span v-for="code in recoveryCodes" :key="code" class="recovery-code">{{ code }}</span>
      </div>
      <template #footer>
        <el-button @click="copyRecoveryCodes">复制全部</el-button>
        <el-button type="primary" @click="recoveryDialogVisible = false">我已保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="ProfileSecurity">
import QRCode from 'qrcode';
import {
  confirm2FA,
  disable2FA,
  getMy2FAStatus,
  regenerate2FARecoveryCodes,
  setup2FA
} from '@/api/2fa';

const {proxy} = getCurrentInstance();
import useUserStore from '@/store/modules/user';

const userStore = useUserStore();

const methodLabels = {totp: '动态口令（TOTP）', email: '邮箱验证码', sms: '短信', feishu: '飞书', wechat: '微信'};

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
    return `管理员已强制启用二次认证，剩余宽限期约 ${status.value.graceRemainingDays} 天，超期后将无法登录，请尽快绑定。`;
  }
  return '管理员已强制启用二次认证，请尽快绑定。';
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
    proxy.$modal.msgWarning('请填写绑定邮箱');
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
    proxy.$modal.msgWarning('请输入验证码');
    return;
  }
  confirmLoading.value = true;
  // TOTP：密钥通过 target 字段带回后端校验（绑定成功前不落库）
  confirm2FA({method: 'totp', code: totpCode.value.trim(), target: totpSecret.value}).then(res => {
    totpDialogVisible.value = false;
    proxy.$modal.msgSuccess('绑定成功，请保存恢复码');
    showRecoveryCodes(res.recoveryCodes || []);
    getStatus();
  }).finally(() => {
    confirmLoading.value = false;
  });
}

function handleConfirmEmail() {
  if (!emailCode.value.trim()) {
    proxy.$modal.msgWarning('请输入验证码');
    return;
  }
  confirmLoading.value = true;
  confirm2FA({method: 'email', code: emailCode.value.trim(), target: emailTarget.value.trim()}).then(res => {
    emailDialogVisible.value = false;
    proxy.$modal.msgSuccess('绑定成功，请保存恢复码');
    showRecoveryCodes(res.recoveryCodes || []);
    getStatus();
  }).finally(() => {
    confirmLoading.value = false;
  });
}

function verifyThenOperate(apiCall) {
  if (!operationCode.value.trim()) {
    proxy.$modal.msgWarning('请输入验证码');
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
    proxy.$modal.msgSuccess('二次认证已关闭');
    getStatus();
  }));
}

function handleRegenerate() {
  verifyThenOperate(code => regenerate2FARecoveryCodes({code: code}).then(res => {
    regenDialogVisible.value = false;
    proxy.$modal.msgSuccess('恢复码已重新生成，请保存');
    showRecoveryCodes(res.recoveryCodes || []);
  }));
}

function copyRecoveryCodes() {
  navigator.clipboard.writeText(recoveryCodes.value.join('\n')).then(() => {
    proxy.$modal.msgSuccess('已复制到剪贴板');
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
