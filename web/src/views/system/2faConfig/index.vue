<template>
  <div class="app-container">
    <el-card v-loading="loading" class="box-card">
      <template #header>
        <div class="card-header">
          <span>{{ $t('sysAdmin.twofa.title') }}</span>
          <div class="card-header-actions">
            <el-button icon="User" @click="openUserDialog">{{ $t('sysAdmin.twofa.userBindList') }}</el-button>
            <el-button type="primary" icon="Check" :loading="saving" @click="handleSave">{{ $t('sysAdmin.oauth.saveConfig') }}</el-button>
          </div>
        </div>
      </template>

      <el-alert
        v-if="!config.globalEnabled"
        :title="$t('sysAdmin.twofa.globalDisabledAlert')"
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 16px"
      />

      <el-form label-width="180px" style="max-width: 720px">
        <el-divider content-position="left">{{ $t('sysAdmin.twofa.basicSection') }}</el-divider>

        <el-form-item :label="$t('sysAdmin.twofa.globalSwitch')">
          <el-switch v-model="config.globalEnabled" />
          <span class="form-tip">{{ $t('sysAdmin.twofa.globalSwitchTip') }}</span>
        </el-form-item>

        <el-form-item :label="$t('sysAdmin.twofa.enforceAll')">
          <el-switch v-model="config.enforced" :disabled="!config.globalEnabled" />
          <span class="form-tip">{{ $t('sysAdmin.twofa.enforceAllTip') }}</span>
        </el-form-item>

        <el-form-item :label="$t('sysAdmin.twofa.enforceAdmin')">
          <el-switch v-model="config.enforcedForAdmin" :disabled="!config.globalEnabled" />
          <span class="form-tip">{{ $t('sysAdmin.twofa.enforceAdminTip') }}</span>
        </el-form-item>

        <el-form-item :label="$t('sysAdmin.twofa.allowedMethods')">
          <el-checkbox-group v-model="config.allowedMethods" :disabled="!config.globalEnabled">
            <el-checkbox value="totp">{{ $t('sysAdmin.security.methodTotp') }}</el-checkbox>
            <el-checkbox value="email">{{ $t('sysAdmin.security.methodEmail') }}</el-checkbox>
          </el-checkbox-group>
          <span class="form-tip">{{ $t('sysAdmin.twofa.allowedMethodsTip') }}</span>
        </el-form-item>

        <el-form-item :label="$t('sysAdmin.twofa.gracePeriod')">
          <el-input-number v-model="config.gracePeriodDays" :min="0" :max="365" :disabled="!config.globalEnabled" />
          <span class="form-tip">{{ $t('sysAdmin.twofa.gracePeriodTip') }}</span>
        </el-form-item>

        <!-- 邮箱渠道配置：仅勾选 email 时展示（联动显示） -->
        <template v-if="config.allowedMethods && config.allowedMethods.includes('email')">
          <el-divider content-position="left">{{ $t('sysAdmin.twofa.smtpSection') }}</el-divider>

          <el-form-item :label="$t('sysAdmin.twofa.smtpHost')">
            <el-input v-model="emailSender.host" :placeholder="$t('sysAdmin.twofa.smtpHostPlaceholder')" />
          </el-form-item>
          <el-form-item :label="$t('sysAdmin.twofa.smtpPort')">
            <el-input-number v-model="emailSender.port" :min="1" :max="65535" />
            <span class="form-tip">{{ $t('sysAdmin.twofa.smtpPortTip') }}</span>
          </el-form-item>
          <el-form-item :label="$t('sysAdmin.twofa.connectionMode')">
            <el-radio-group v-model="emailSender.ssl">
              <el-radio :value="true">{{ $t('sysAdmin.twofa.modeSsl') }}</el-radio>
              <el-radio :value="false">{{ $t('sysAdmin.twofa.modeStarttls') }}</el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item :label="$t('sysAdmin.twofa.smtpUser')">
            <el-input v-model="emailSender.username" :placeholder="$t('sysAdmin.twofa.smtpUserPlaceholder')" />
          </el-form-item>
          <el-form-item :label="$t('sysAdmin.twofa.smtpPassword')">
            <el-input v-model="emailSender.password" type="password" show-password
                      :placeholder="passwordPlaceholder" />
            <span class="form-tip">{{ passwordHint }}</span>
          </el-form-item>
          <el-form-item :label="$t('sysAdmin.twofa.senderAddress')">
            <el-input v-model="emailSender.sender" :placeholder="$t('sysAdmin.twofa.senderPlaceholder')" />
          </el-form-item>
        </template>
      </el-form>
    </el-card>

    <!-- 用户绑定列表弹窗：点击按钮后弹出，仅展示已绑定的用户；append-to-body 使遮罩覆盖顶部菜单 -->
    <el-dialog
      v-model="userDialogVisible"
      :title="$t('sysAdmin.twofa.userBindList')"
      :width="userDialogWidth"
      top="8vh"
      append-to-body
      @open="get2FAUserList"
    >
      <el-form :inline="true" :model="queryParams">
        <el-form-item :label="$t('sysAdmin.twofa.account')">
          <el-input v-model="queryParams.userName" :placeholder="$t('sysAdmin.twofa.accountPlaceholder')" clearable style="width: 160px"
                    @keyup.enter="get2FAUserList" />
        </el-form-item>
        <el-form-item :label="$t('sysAdmin.twofa.channel')">
          <el-select v-model="queryParams.method" :placeholder="$t('sysAdmin.common.all')" clearable style="width: 130px">
            <el-option :label="$t('sysAdmin.security.methodTotpShort')" value="totp" />
            <el-option :label="$t('sysAdmin.security.methodEmail')" value="email" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" icon="Search" @click="get2FAUserList">{{ $t('sysAdmin.common.search') }}</el-button>
        </el-form-item>
      </el-form>

      <el-table v-loading="userLoading" :data="userList">
        <el-table-column :label="$t('sysAdmin.user.userId')" prop="userId" width="80" align="center" />
        <el-table-column :label="$t('sysAdmin.twofa.account')" align="center" prop="userName" :show-overflow-tooltip="true" />
        <el-table-column :label="$t('sysAdmin.user.nickname')" align="center" prop="nickName" :show-overflow-tooltip="true" />
        <el-table-column :label="$t('sysAdmin.twofa.channel')" align="center" width="120">
          <template #default="scope">
            <span>{{ methodLabel(scope.row.method) }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="$t('sysAdmin.twofa.target')" align="center" prop="target" :show-overflow-tooltip="true" />
        <el-table-column :label="$t('sysAdmin.common.status')" align="center" width="100">
          <template #default="scope">
            <el-tag v-if="scope.row.status === '1'" type="success" size="small">{{ $t('sysAdmin.security.enabled') }}</el-tag>
            <el-tag v-else type="info" size="small">{{ $t('sysAdmin.security.notEnabled') }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="$t('sysAdmin.oauthBinding.bindTime')" align="center" prop="createTime" width="170" />
        <el-table-column :label="$t('sysAdmin.common.operation')" align="center" width="120">
          <template #default="scope">
            <el-button
              link
              type="danger"
              icon="DeleteKey"
              @click="handleReset(scope.row)"
            >{{ $t('sysAdmin.twofa.resetBind') }}</el-button>
          </template>
        </el-table-column>
      </el-table>
      <pagination
        v-show="total > 0"
        v-model:page="queryParams.pageNum"
        v-model:limit="queryParams.pageSize"
        :total="total"
        @pagination="get2FAUserList"
      />
    </el-dialog>
  </div>
</template>

<script setup name="TwofaConfig">
import { get2FAAdminConfig, list2FAUsers, reset2FAUser, save2FAAdminConfig } from '@/api/2fa';
import useAppStore from '@/store/modules/app';
import { useI18n } from 'vue-i18n';

const { t } = useI18n();
const {proxy} = getCurrentInstance();
const appStore = useAppStore();

// 弹窗宽度：PC 90%，手机 100%
const isMobile = computed(() => appStore.device === 'mobile');
const userDialogWidth = computed(() => (isMobile.value ? '100%' : '90%'));

const loading = ref(false);
const saving = ref(false);
// 用户绑定列表弹窗可见性
const userDialogVisible = ref(false);
const userLoading = ref(false);
const userList = ref([]);
const total = ref(0);
// 原始SMTP密码是否已配置（决定密码框占位提示）
const hasSavedPassword = ref(false);

const config = ref({
  globalEnabled: false,
  enforced: false,
  enforcedForAdmin: false,
  allowedMethods: [],
  gracePeriodDays: 3
});

const emailSender = ref({
  host: '',
  port: 465,
  ssl: true,
  username: '',
  password: '',
  sender: ''
});

const queryParams = ref({
  pageNum: 1,
  pageSize: 10,
  userName: undefined,
  method: undefined
});

// 渠道展示标签（展示用走 i18n，后端枚举 value 保持原样）
const methodLabels = computed(() => ({totp: t('sysAdmin.security.methodTotpShort'), email: t('sysAdmin.security.methodEmail')}));

function methodLabel(m) {
  return methodLabels.value[m] || m;
}

const passwordPlaceholder = computed(() =>
  hasSavedPassword.value ? t('sysAdmin.oauth.secretConfigured') : t('sysAdmin.twofa.passwordPlaceholder')
);

const passwordHint = computed(() =>
  hasSavedPassword.value ? t('sysAdmin.oauth.secretKeepPlaceholder') : t('sysAdmin.twofa.passwordHint')
);

function getConfig() {
  loading.value = true;
  get2FAAdminConfig().then(res => {
    const data = res.data || {};
    config.value = {
      globalEnabled: !!data.globalEnabled,
      enforced: !!data.enforced,
      enforcedForAdmin: !!data.enforcedForAdmin,
      allowedMethods: data.allowedMethods || [],
      gracePeriodDays: data.gracePeriodDays ?? 3
    };
    if (data.emailSender) {
      hasSavedPassword.value = !!data.emailSender.password;
      emailSender.value = {...data.emailSender};
    }
  }).finally(() => {
    loading.value = false;
  });
}

// 打开用户绑定列表弹窗：重置到第一页再加载
function openUserDialog() {
  queryParams.value.pageNum = 1;
  userDialogVisible.value = true;
}

// 查询已绑定用户的绑定列表（bound=true 由后端只返回已绑定用户）
function get2FAUserList() {
  userLoading.value = true;
  list2FAUsers({bound: true, ...queryParams.value}).then(res => {
    userList.value = res.rows || [];
    total.value = res.total || 0;
  }).finally(() => {
    userLoading.value = false;
  });
}

function handleSave() {
  if (config.value.enforced && config.value.allowedMethods.length === 0) {
    proxy.$modal.msgWarning(t('sysAdmin.twofa.methodsRequired'));
    return;
  }
  saving.value = true;
  const payload = {
    globalEnabled: config.value.globalEnabled,
    enforced: config.value.enforced,
    enforcedForAdmin: config.value.enforcedForAdmin,
    allowedMethods: config.value.allowedMethods,
    gracePeriodDays: config.value.gracePeriodDays
  };
  // 仅在勾选了邮箱渠道时提交发信配置
  if (config.value.allowedMethods.includes('email') && emailSender.value.host) {
    payload.emailSender = {...emailSender.value};
  }
  save2FAAdminConfig(payload).then(() => {
    proxy.$modal.msgSuccess(t('sysAdmin.common.saveSuccess'));
    getConfig();
  }).finally(() => {
    saving.value = false;
  });
}

function handleReset(row) {
  proxy.$modal.confirm(t('sysAdmin.twofa.resetConfirm', { name: row.userName })).then(() => {
    return reset2FAUser(row.userId);
  }).then(() => {
    proxy.$modal.msgSuccess(t('sysAdmin.twofa.resetSuccess'));
    get2FAUserList();
  }).catch(() => {});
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
  display: inline-block;
  margin-left: 12px;
  color: #909399;
  font-size: 12px;
}
</style>
