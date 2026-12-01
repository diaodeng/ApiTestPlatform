<template>
  <div class="app-container">
    <el-card v-loading="loading" class="box-card">
      <template #header>
        <div class="card-header">
          <span>三方登录配置</span>
          <div class="card-header-actions">
            <el-button type="primary" icon="Check" :loading="saving" @click="handleSave">保存配置</el-button>
          </div>
        </div>
      </template>

      <el-alert
        v-if="!config.wecom.enabled"
        title="企业微信扫码登录当前为关闭状态，登录页不展示入口；开启并保存后用户可使用企业微信扫码登录。"
        type="info"
        :closable="false"
        show-icon
        style="margin-bottom: 16px"
      />

      <el-form label-width="180px" style="max-width: 760px">
        <el-divider content-position="left">企业微信扫码登录</el-divider>

        <el-form-item label="企业微信扫码登录">
          <el-switch v-model="config.wecom.enabled" />
          <span class="form-tip">关闭后登录页不展示企业微信入口，/oauth 相关接口直接拒绝</span>
        </el-form-item>

        <template v-if="config.wecom.enabled">
          <el-form-item label="企业ID（CorpId）">
            <el-input v-model="config.wecom.corpId" placeholder="企业微信管理后台「我的企业」页获取" />
          </el-form-item>
          <el-form-item label="AgentId">
            <el-input v-model="config.wecom.agentId" placeholder="自建应用的 AgentId" />
          </el-form-item>
          <el-form-item label="应用 Secret">
            <el-input v-model="config.wecom.appSecret" type="password" show-password
                      :placeholder="secretPlaceholder" />
            <span class="form-tip">{{ secretHint }}</span>
          </el-form-item>
          <el-form-item label="回调地址（redirectUri）">
            <el-input v-model="config.wecom.redirectUri" placeholder="https://你的域名/oauth/callback/wecom" />
            <span class="form-tip">完整回调 URL，路径固定为 /oauth/callback/wecom；域名必须配置在企业微信应用的「可信域名」中</span>
          </el-form-item>
        </template>

        <el-divider content-position="left">首次登录策略</el-divider>

        <el-form-item label="自动注册新账号">
          <el-switch v-model="config.autoRegister" />
          <span class="form-tip">首次扫码且邮箱未匹配到已有账号时自动创建新系统账号（部门/角色沿用注册默认值配置）；邮箱匹配到已有账号时一律提示「先登录后绑定」，不会自动绑定</span>
        </el-form-item>

        <el-alert
          type="warning"
          :closable="false"
          show-icon
          title="注意事项"
          style="margin-top: 8px"
          description="1. 企业微信侧需具备自建应用并开通「企业微信授权登录」，回调域名加入可信域名；2. 通讯录读权限用于获取姓名与邮箱，邮箱缺失时无法自动匹配/注册，只能先登录后在个人中心手动绑定；3. 自动注册的账号密码为随机值，不可密码登录，需管理员或用户本人重置密码后才能使用账号密码登录。"
        />
      </el-form>
    </el-card>
  </div>
</template>

<script setup name="OauthConfig">
// 三方登录配置页（管理员）：企业微信扫码登录凭证、回调地址与首次登录自动注册开关。
// 后端 sys.login.oauth 单 JSON 键存储；Secret 回显为掩码，保持占位提交时沿用原值。
import { getOauthAdminConfig, saveOauthAdminConfig } from '@/api/oauth';

const {proxy} = getCurrentInstance();

const loading = ref(false);
const saving = ref(false);
// 原始 Secret 是否已配置（决定占位提示）
const hasSavedSecret = ref(false);

const config = ref({
  wecom: {
    enabled: false,
    corpId: '',
    agentId: '',
    appSecret: '',
    redirectUri: ''
  },
  autoRegister: false
});

const secretPlaceholder = computed(() =>
  hasSavedSecret.value ? '已配置（输入新值可修改）' : '请输入自建应用的 Secret'
);

const secretHint = computed(() =>
  hasSavedSecret.value ? '保持占位不变则沿用已保存的 Secret' : 'Secret 仅存储于服务端，页面回显为掩码'
);

function getConfig() {
  loading.value = true;
  getOauthAdminConfig().then(res => {
    const data = res.data || {};
    const wecom = data.wecom || {};
    hasSavedSecret.value = !!wecom.appSecret;
    config.value = {
      wecom: {
        enabled: !!wecom.enabled,
        corpId: wecom.corpId || '',
        agentId: wecom.agentId || '',
        appSecret: wecom.appSecret || '',
        redirectUri: wecom.redirectUri || ''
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
    proxy.$modal.msgWarning('开启企业微信扫码登录需完整填写企业ID、AgentId 与回调地址');
    return;
  }
  if (wecom.enabled && !wecom.appSecret) {
    proxy.$modal.msgWarning('开启企业微信扫码登录需填写应用 Secret');
    return;
  }
  saving.value = true;
  saveOauthAdminConfig({
    wecom: {...config.value.wecom},
    autoRegister: config.value.autoRegister
  }).then(() => {
    proxy.$modal.msgSuccess('保存成功');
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
