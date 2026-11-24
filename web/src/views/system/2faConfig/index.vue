<template>
  <div class="app-container">
    <el-card v-loading="loading" class="box-card">
      <template #header>
        <div class="card-header">
          <span>二次认证配置</span>
          <div class="card-header-actions">
            <el-button icon="User" @click="openUserDialog">用户绑定列表</el-button>
            <el-button type="primary" icon="Check" :loading="saving" @click="handleSave">保存配置</el-button>
          </div>
        </div>
      </template>

      <el-alert
        v-if="!config.globalEnabled"
        title="二次认证全局开关当前为关闭状态，所有用户不可使用二次认证功能；开启后用户才能在个人中心绑定。"
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 16px"
      />

      <el-form label-width="180px" style="max-width: 720px">
        <el-divider content-position="left">基础开关</el-divider>

        <el-form-item label="二次认证全局开关">
          <el-switch v-model="config.globalEnabled" />
          <span class="form-tip">关闭后所有用户（含已绑定用户）登录均不再要求二次认证，也无法进入绑定流程</span>
        </el-form-item>

        <el-form-item label="强制所有用户启用">
          <el-switch v-model="config.enforced" :disabled="!config.globalEnabled" />
          <span class="form-tip">开启后所有用户必须绑定二次认证；宽限期内可正常登录，超期后未绑定用户将被拦截</span>
        </el-form-item>

        <el-form-item label="强制管理员启用">
          <el-switch v-model="config.enforcedForAdmin" :disabled="!config.globalEnabled" />
          <span class="form-tip">仅对持有超级管理员角色的账号生效，不受宽限期限制</span>
        </el-form-item>

        <el-form-item label="允许的认证渠道">
          <el-checkbox-group v-model="config.allowedMethods" :disabled="!config.globalEnabled">
            <el-checkbox value="totp">动态口令（TOTP）</el-checkbox>
            <el-checkbox value="email">邮箱验证码</el-checkbox>
          </el-checkbox-group>
          <span class="form-tip">用户只能在允许的渠道中选择；短信/飞书/微信渠道将在后续版本提供</span>
        </el-form-item>

        <el-form-item label="绑定宽限期（天）">
          <el-input-number v-model="config.gracePeriodDays" :min="0" :max="365" :disabled="!config.globalEnabled" />
          <span class="form-tip">强制模式开启后允许用户暂不绑定的天数；0 表示立即强制拦截未绑定用户</span>
        </el-form-item>

        <!-- 邮箱渠道配置：仅勾选 email 时展示（联动显示） -->
        <template v-if="config.allowedMethods && config.allowedMethods.includes('email')">
          <el-divider content-position="left">邮箱发信配置（SMTP）</el-divider>

          <el-form-item label="SMTP 服务器">
            <el-input v-model="emailSender.host" placeholder="例如 smtp.example.com" />
          </el-form-item>
          <el-form-item label="端口">
            <el-input-number v-model="emailSender.port" :min="1" :max="65535" />
            <span class="form-tip">SSL 直连常用 465，STARTTLS 常用 587</span>
          </el-form-item>
          <el-form-item label="连接方式">
            <el-radio-group v-model="emailSender.ssl">
              <el-radio :value="true">SSL（465）</el-radio>
              <el-radio :value="false">STARTTLS（587）</el-radio>
            </el-radio-group>
          </el-form-item>
          <el-form-item label="发信账号">
            <el-input v-model="emailSender.username" placeholder="SMTP 登录账号" />
          </el-form-item>
          <el-form-item label="发信密码/授权码">
            <el-input v-model="emailSender.password" type="password" show-password
                      :placeholder="passwordPlaceholder" />
            <span class="form-tip">{{ passwordHint }}</span>
          </el-form-item>
          <el-form-item label="发件人地址">
            <el-input v-model="emailSender.sender" placeholder="为空时使用发信账号" />
          </el-form-item>
        </template>
      </el-form>
    </el-card>

    <!-- 用户绑定列表弹窗：点击按钮后弹出，仅展示已绑定的用户；append-to-body 使遮罩覆盖顶部菜单 -->
    <el-dialog
      v-model="userDialogVisible"
      title="用户绑定列表"
      :width="userDialogWidth"
      top="8vh"
      append-to-body
      @open="get2FAUserList"
    >
      <el-form :inline="true" :model="queryParams">
        <el-form-item label="账号">
          <el-input v-model="queryParams.userName" placeholder="用户账号" clearable style="width: 160px"
                    @keyup.enter="get2FAUserList" />
        </el-form-item>
        <el-form-item label="渠道">
          <el-select v-model="queryParams.method" placeholder="全部" clearable style="width: 130px">
            <el-option label="动态口令" value="totp" />
            <el-option label="邮箱验证码" value="email" />
          </el-select>
        </el-form-item>
        <el-form-item>
          <el-button type="primary" icon="Search" @click="get2FAUserList">搜索</el-button>
        </el-form-item>
      </el-form>

      <el-table v-loading="userLoading" :data="userList">
        <el-table-column label="用户ID" prop="userId" width="80" align="center" />
        <el-table-column label="账号" align="center" prop="userName" :show-overflow-tooltip="true" />
        <el-table-column label="昵称" align="center" prop="nickName" :show-overflow-tooltip="true" />
        <el-table-column label="渠道" align="center" width="120">
          <template #default="scope">
            <span>{{ methodLabel(scope.row.method) }}</span>
          </template>
        </el-table-column>
        <el-table-column label="接收目标" align="center" prop="target" :show-overflow-tooltip="true" />
        <el-table-column label="状态" align="center" width="100">
          <template #default="scope">
            <el-tag v-if="scope.row.status === '1'" type="success" size="small">已启用</el-tag>
            <el-tag v-else type="info" size="small">未启用</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="绑定时间" align="center" prop="createTime" width="170" />
        <el-table-column label="操作" align="center" width="120">
          <template #default="scope">
            <el-button
              link
              type="danger"
              icon="DeleteKey"
              @click="handleReset(scope.row)"
            >重置绑定</el-button>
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

const methodLabels = {totp: '动态口令', email: '邮箱验证码'};

function methodLabel(m) {
  return methodLabels[m] || m;
}

const passwordPlaceholder = computed(() =>
  hasSavedPassword.value ? '已配置（输入新值可修改）' : '请输入SMTP密码或授权码'
);

const passwordHint = computed(() =>
  hasSavedPassword.value ? '保持占位不变则沿用已保存的密码' : '建议使用邮箱服务商生成的授权码'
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
    proxy.$modal.msgWarning('强制模式下允许渠道不能为空');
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
    proxy.$modal.msgSuccess('保存成功');
    getConfig();
  }).finally(() => {
    saving.value = false;
  });
}

function handleReset(row) {
  proxy.$modal.confirm(`确认重置用户「${row.userName}」的二次认证绑定？重置后该用户需重新绑定才能使用二次认证`).then(() => {
    return reset2FAUser(row.userId);
  }).then(() => {
    proxy.$modal.msgSuccess('重置成功');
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
