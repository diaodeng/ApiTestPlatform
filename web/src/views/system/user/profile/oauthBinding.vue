<template>
  <div class="oauth-binding">
    <el-alert
        type="info"
        :closable="false"
        show-icon
        :title="$t('sysAdmin.oauthBinding.alertTitle')"
    />
    <div class="bind-header">
      <span class="bind-title">{{ $t('sysAdmin.oauthBinding.boundIdentity') }}</span>
      <div class="bind-actions">
        <el-button
            v-for="item in providers"
            :key="item.provider"
            type="primary"
            size="small"
            :disabled="hasProvider(item.provider)"
            @click="handleBind(item)"
        >
          {{ hasProvider(item.provider) ? $t('sysAdmin.oauthBinding.bound') : $t('sysAdmin.oauthBinding.bindWithName', { name: item.name }) }}
        </el-button>
      </div>
    </div>
    <el-table :data="bindings" v-loading="loading" border>
      <el-table-column :label="$t('sysAdmin.oauthBinding.channel')" prop="authType" width="120">
        <template #default="scope">
          <span>{{ providerName(scope.row.authType) }}</span>
        </template>
      </el-table-column>
      <el-table-column :label="$t('sysAdmin.oauthBinding.thirdIdentity')" prop="nickName">
        <template #default="scope">
          <span>{{ scope.row.nickName || '-' }}</span>
        </template>
      </el-table-column>
      <el-table-column :label="$t('sysAdmin.oauthBinding.bindTime')" prop="createTime" width="180">
        <template #default="scope">
          <span>{{ scope.row.createTime || '-' }}</span>
        </template>
      </el-table-column>
      <el-table-column :label="$t('sysAdmin.common.operation')" width="100" align="center">
        <template #default="scope">
          <el-button link type="danger" size="small" @click="openUnbindDialog(scope.row)">{{ $t('sysAdmin.oauthBinding.unbind') }}</el-button>
        </template>
      </el-table-column>
    </el-table>

    <!-- 解绑确认弹窗：需校验登录密码 -->
    <el-dialog v-model="unbindDialogVisible" :title="$t('sysAdmin.oauthBinding.unbindDialogTitle')" width="420px" append-to-body>
      <el-form @submit.prevent>
        <el-form-item :label="$t('sysAdmin.oauthBinding.loginPassword')" label-width="90px">
          <el-input
              v-model="unbindPassword"
              type="password"
              show-password
              :placeholder="$t('sysAdmin.oauthBinding.loginPasswordPlaceholder')"
              @keyup.enter="handleUnbind"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="unbindDialogVisible = false">{{ $t('sysAdmin.common.cancel') }}</el-button>
        <el-button type="danger" :loading="unbindLoading" @click="handleUnbind">{{ $t('sysAdmin.oauthBinding.confirmUnbind') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="ProfileOauthBinding">
// 个人中心-账号绑定：展示三方绑定列表、发起绑定（整页跳转扫码）、解绑（校验登录密码）。
// 绑定流程：调 /oauth/authUrl 取授权跳转地址后整页跳转，企业微信回调 /oauth/callback/:provider，
// 回调页检测到登录态后调绑定接口完成绑定并跳回本页。
import { getMyOauthBindings, getOauthAuthUrl, unbindOauth } from '@/api/oauth'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
const loading = ref(false)
const bindings = ref([])
const providers = ref([])

const unbindDialogVisible = ref(false)
const unbindPassword = ref('')
const unbindLoading = ref(false)
const currentUnbindRow = ref(null)

// 渠道展示名（providers 列表兜底 + 内置映射）
const providerLabelMap = {wecom: '企业微信', wechat: '微信', feishu: '飞书'};
function providerName(authType) {
  const matched = providers.value.find(item => item.provider === authType)
  return (matched && matched.name) || providerLabelMap[authType] || authType
}

function hasProvider(provider) {
  return bindings.value.some(item => item.authType === provider)
}

function loadBindings() {
  loading.value = true
  getMyOauthBindings().then(res => {
    bindings.value = res.bindings || []
    providers.value = res.providers || []
  }).finally(() => {
    loading.value = false
  })
}

// 发起绑定：取授权地址后整页跳转扫码授权
function handleBind(item) {
  getOauthAuthUrl(item.provider).then(res => {
    if (res.authUrl) {
      window.location.href = res.authUrl
    }
  }).catch(() => {})
}

function openUnbindDialog(row) {
  currentUnbindRow.value = row
  unbindPassword.value = ''
  unbindDialogVisible.value = true
}

function handleUnbind() {
  if (!unbindPassword.value) {
    ElMessage.warning(t('sysAdmin.oauthBinding.loginPasswordRequired'))
    return
  }
  unbindLoading.value = true
  unbindOauth({
    authId: currentUnbindRow.value.id,
    password: unbindPassword.value
  }).then(() => {
    ElMessage.success(t('sysAdmin.oauthBinding.unbindSuccess'))
    unbindDialogVisible.value = false
    loadBindings()
  }).finally(() => {
    unbindLoading.value = false
  })
}

onMounted(() => {
  loadBindings()
})
</script>

<style lang="scss" scoped>
.oauth-binding {
  .bind-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    margin: 16px 0 12px 0;
  }

  .bind-title {
    font-size: 14px;
    font-weight: bold;
    color: #303133;
  }

  .bind-actions {
    display: flex;
    gap: 8px;
  }
}
</style>
