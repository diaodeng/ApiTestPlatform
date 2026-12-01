<template>
  <div class="oauth-binding">
    <el-alert
        type="info"
        :closable="false"
        show-icon
        title="绑定后可在登录页使用企业微信扫码登录；首次扫码登录若邮箱匹配到已有账号，也需要先在此完成绑定"
    />
    <div class="bind-header">
      <span class="bind-title">已绑定身份</span>
      <div class="bind-actions">
        <el-button
            v-for="item in providers"
            :key="item.provider"
            type="primary"
            size="small"
            :disabled="hasProvider(item.provider)"
            @click="handleBind(item)"
        >
          {{ hasProvider(item.provider) ? '已绑定' : `绑定${item.name}` }}
        </el-button>
      </div>
    </div>
    <el-table :data="bindings" v-loading="loading" border>
      <el-table-column label="渠道" prop="authType" width="120">
        <template #default="scope">
          <span>{{ providerName(scope.row.authType) }}</span>
        </template>
      </el-table-column>
      <el-table-column label="三方身份" prop="nickName">
        <template #default="scope">
          <span>{{ scope.row.nickName || '-' }}</span>
        </template>
      </el-table-column>
      <el-table-column label="绑定时间" prop="createTime" width="180">
        <template #default="scope">
          <span>{{ scope.row.createTime || '-' }}</span>
        </template>
      </el-table-column>
      <el-table-column label="操作" width="100" align="center">
        <template #default="scope">
          <el-button link type="danger" size="small" @click="openUnbindDialog(scope.row)">解绑</el-button>
        </template>
      </el-table-column>
    </el-table>

    <!-- 解绑确认弹窗：需校验登录密码 -->
    <el-dialog v-model="unbindDialogVisible" title="解绑三方账号" width="420px" append-to-body>
      <el-form @submit.prevent>
        <el-form-item label="登录密码" label-width="90px">
          <el-input
              v-model="unbindPassword"
              type="password"
              show-password
              placeholder="请输入登录密码"
              @keyup.enter="handleUnbind"
          />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="unbindDialogVisible = false">取消</el-button>
        <el-button type="danger" :loading="unbindLoading" @click="handleUnbind">确认解绑</el-button>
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
    ElMessage.warning('请输入登录密码')
    return
  }
  unbindLoading.value = true
  unbindOauth({
    authId: currentUnbindRow.value.id,
    password: unbindPassword.value
  }).then(() => {
    ElMessage.success('解绑成功')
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
