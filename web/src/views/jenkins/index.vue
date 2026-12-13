<template>
  <div class="app-container">
    <!-- 白名单配置卡：仅持有 jenkins:instance:edit 权限的管理员可见 -->
    <el-card v-hasPermi="['jenkins:instance:edit']" shadow="never" class="mb8">
      <template #header>
        <div class="card-header">
          <span>{{ $t('jenkins.whitelistTitle') }}</span>
          <el-button type="primary" size="small" :loading="savingHosts" @click="saveHostsConfig">
            {{ savingHosts ? $t('jenkins.saving') : $t('jenkins.save') }}
          </el-button>
        </div>
      </template>
      <el-form label-width="140px" size="small">
        <el-form-item :label="$t('jenkins.allowedHosts')">
          <el-input
            v-model="personalHosts"
            :placeholder="$t('jenkins.allowedHostsPlaceholder')"
            clearable
          />
        </el-form-item>
        <el-form-item :label="$t('jenkins.description')">
          <span class="hosts-tip">
            {{ $t('jenkins.hostsTip') }}
          </span>
        </el-form-item>
      </el-form>
    </el-card>

    <!-- 我的 Jenkins：用户自助维护的个人连接（地址 + 个人账号），可设默认 -->
    <el-card shadow="never" class="mb8">
      <template #header>
        <div class="card-header">
          <span>{{ $t('jenkins.myListTitle') }}</span>
          <el-button type="primary" plain icon="Plus" size="small" @click="openAdd">{{ $t('jenkins.addJenkins') }}</el-button>
        </div>
      </template>
      <el-table v-loading="loading" :data="personalList" size="small">
        <el-table-column :label="$t('jenkins.colName')" prop="bindingName" min-width="160" show-overflow-tooltip />
        <el-table-column :label="$t('jenkins.colUrl')" prop="baseUrl" min-width="220" show-overflow-tooltip />
        <el-table-column :label="$t('jenkins.colDefault')" width="70" align="center">
          <template #default="{ row }">
            <el-tag v-if="row.isDefault" type="success" size="small">{{ $t('jenkins.defaultTag') }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="$t('jenkins.colAction')" width="220" align="center">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="setDefault(row)">{{ $t('jenkins.setDefault') }}</el-button>
            <el-button link type="primary" size="small" @click="openEdit(row)">{{ $t('jenkins.edit') }}</el-button>
            <el-button link type="danger" size="small" @click="handleDelete(row)">{{ $t('jenkins.delete') }}</el-button>
          </template>
        </el-table-column>
      </el-table>
      <el-empty
        v-if="!loading && personalList.length === 0"
        :description="$t('jenkins.emptyList')"
        :image-size="60"
      />
    </el-card>

    <!-- 共享实例：管理员在统一凭证管理维护，只读；可设为个人默认 -->
    <el-card shadow="never">
      <template #header>
        <div class="card-header">
          <span>{{ $t('jenkins.sharedTitle') }}</span>
        </div>
      </template>
      <el-table v-loading="loading" :data="sharedList" size="small">
        <el-table-column :label="$t('jenkins.colName')" prop="bindingName" min-width="160" show-overflow-tooltip />
        <el-table-column :label="$t('jenkins.colUrl')" prop="baseUrl" min-width="220" show-overflow-tooltip />
        <el-table-column :label="$t('jenkins.colDefault')" width="70" align="center">
          <template #default="{ row }">
            <el-tag v-if="row.isDefault" type="success" size="small">{{ $t('jenkins.defaultTag') }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="$t('jenkins.colAction')" width="120" align="center">
          <template #default="{ row }">
            <el-button link type="primary" size="small" @click="setDefault(row)">{{ $t('jenkins.setDefault') }}</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <!-- 添加/编辑弹窗：保存时后端实时验证，失败回显原因 -->
    <el-dialog v-model="dialogVisible" :title="form.bindingId ? $t('jenkins.editDialogTitle') : $t('jenkins.addDialogTitle')" width="520px" append-to-body>
      <el-form ref="formRef" :model="form" :rules="rules" label-width="110px">
        <el-form-item :label="$t('jenkins.nameLabel')" prop="bindingName">
          <el-input v-model="form.bindingName" maxlength="128" :placeholder="$t('jenkins.namePlaceholder')" />
        </el-form-item>
        <el-form-item :label="$t('jenkins.urlLabel')" prop="baseUrl">
          <el-input v-model="form.baseUrl" maxlength="500" :placeholder="$t('jenkins.urlPlaceholder')" />
        </el-form-item>
        <el-form-item :label="$t('jenkins.usernameLabel')" prop="username">
          <el-input v-model="form.username" maxlength="64" :placeholder="$t('jenkins.usernamePlaceholder')" />
        </el-form-item>
        <el-form-item :label="$t('jenkins.tokenLabel')" prop="token">
          <el-input
            v-model="form.token"
            type="password"
            show-password
            autocomplete="new-password"
            :placeholder="form.bindingId ? $t('jenkins.tokenEditPlaceholder') : $t('jenkins.tokenCreatePlaceholder')"
          />
        </el-form-item>
        <el-alert
          type="info"
          :closable="false"
          :title="$t('jenkins.tokenAdvice')"
        />
      </el-form>
      <template #footer>
        <el-button @click="dialogVisible = false">{{ $t('jenkins.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="submitForm">{{ saving ? $t('jenkins.verifying') : $t('jenkins.saveAndVerify') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="Jenkins">
/**
 * Jenkins 账号设置页（Web 端，Jenkins构建 → Jenkins账号菜单，普通用户可见）。
 * 功能：
 * - 我的 Jenkins：用户自助维护的个人连接（名称 + 地址 + 用户名 + API Token），可多个；
 *   保存时后端实时验证（用新凭证调一次 Jenkins /api/json），失败整体回滚并回显原因；
 *   自填地址受系统参数 jenkins.personal.allowed_hosts 白名单约束（空=禁用，保存时后端明确提示）；
 * - 设为默认：共享实例与个人连接均可设为当前用户的默认连接（App 端进面板自动选中），
 *   按用户独立存储（sys_user_config），Web 与 App 共用；
 * - 共享实例区只读展示（由管理员在「系统管理 → 统一凭证管理」维护）；
 * - Token 只提交不回显：编辑时 Token 留空表示沿用原值。
 */
import { ref, computed, getCurrentInstance, onMounted } from 'vue'
import { useI18n } from 'vue-i18n'
import auth from '@/plugins/auth'
import {
  listJenkinsBindings,
  saveMyJenkins,
  delMyJenkins,
  saveDefaultJenkinsBinding,
  getPersonalHostsConfig,
  savePersonalHostsConfig
} from '@/api/jenkins'

const { proxy } = getCurrentInstance()
const { t } = useI18n()

const loading = ref(false)
const saving = ref(false)
/** 全量连接列表（后端已按可见性过滤：共享 + 本人个人） */
const bindingList = ref([])
/** 我的连接（ownerScope=personal） */
const personalList = computed(() => bindingList.value.filter((item) => item.ownerScope === 'personal'))
/** 共享实例（ownerScope=shared），只读 */
const sharedList = computed(() => bindingList.value.filter((item) => item.ownerScope !== 'personal'))

/** 个人地址白名单（管理员配置卡；共享实例地址始终豁免白名单） */
const personalHosts = ref('')
const savingHosts = ref(false)

async function fetchHostsConfig() {
  const res = await getPersonalHostsConfig()
  personalHosts.value = ((res.data && res.data.patterns) || []).join(',')
}

function saveHostsConfig() {
  savingHosts.value = true
  savePersonalHostsConfig(personalHosts.value)
    .then((res) => {
      personalHosts.value = ((res.data && res.data.patterns) || []).join(',')
      proxy.$modal.msgSuccess(t('jenkins.whitelistSaved'))
    })
    .finally(() => {
      savingHosts.value = false
    })
}

const dialogVisible = ref(false)
const formRef = ref(null)
const form = ref({ bindingId: null, bindingName: '', baseUrl: '', username: '', token: '' })
const rules = {
  bindingName: [{ required: true, message: t('jenkins.ruleName'), trigger: 'blur' }],
  baseUrl: [
    { required: true, message: t('jenkins.ruleUrl'), trigger: 'blur' },
    { pattern: /^https?:\/\/.+/, message: t('jenkins.ruleUrlFormat'), trigger: 'blur' },
  ],
  username: [{ required: true, message: t('jenkins.ruleUsername'), trigger: 'blur' }],
  token: [
    {
      // 新增时 Token 必填；编辑时留空表示沿用原值
      validator: (rule, value, callback) => {
        if (!form.value.bindingId && !String(value || '').trim()) {
          callback(new Error(t('jenkins.ruleToken')))
        } else {
          callback()
        }
      },
      trigger: 'blur',
    },
  ],
}

/** 拉取连接列表（我的 + 共享） */
async function fetchList() {
  loading.value = true
  try {
    const res = await listJenkinsBindings()
    bindingList.value = res.data || []
  } finally {
    loading.value = false
  }
}

/** 打开添加弹窗：地址预填第一个共享实例地址（共享地址豁免白名单，未开放自填也能添加个人账号） */
function openAdd() {
  const sharedBaseUrl = sharedList.value.length ? sharedList.value[0].baseUrl : ''
  form.value = { bindingId: null, bindingName: '', baseUrl: sharedBaseUrl, username: '', token: '' }
  dialogVisible.value = true
}

/** 打开编辑弹窗（Token 留空沿用原值） */
function openEdit(row) {
  form.value = { bindingId: row.bindingId, bindingName: row.bindingName, baseUrl: row.baseUrl, username: '', token: '' }
  dialogVisible.value = true
}

/** 提交添加/编辑（后端实时验证，失败弹回显原因） */
function submitForm() {
  formRef.value.validate(async (valid) => {
    if (!valid) return
    saving.value = true
    try {
      await saveMyJenkins({
        bindingId: form.value.bindingId || undefined,
        bindingName: form.value.bindingName.trim(),
        baseUrl: form.value.baseUrl.trim(),
        username: form.value.username.trim(),
        token: form.value.token || '',
      })
      proxy.$modal.msgSuccess(t('jenkins.saveSuccess'))
      dialogVisible.value = false
      await fetchList()
    } finally {
      saving.value = false
    }
  })
}

/** 设为默认（共享/个人均可，按用户独立生效） */
function setDefault(row) {
  saveDefaultJenkinsBinding(row.bindingId).then(() => {
    proxy.$modal.msgSuccess(t('jenkins.defaultUpdated'))
    fetchList()
  })
}

/** 删除个人连接（二次确认；共享实例不提供删除） */
function handleDelete(row) {
  proxy.$modal
    .confirm(t('jenkins.deleteConfirm', { name: row.bindingName }))
    .then(() => delMyJenkins(row.bindingId))
    .then(() => {
      proxy.$modal.msgSuccess(t('jenkins.deleteSuccess'))
      fetchList()
    })
    .catch(() => {})
}

/** 是否管理员（持有 jenkins:instance:edit）：决定是否拉取白名单配置（无权限不发请求避免 403） */
const isAdmin = auth.hasPermi('jenkins:instance:edit')

onMounted(() => {
  fetchList()
  if (isAdmin) {
    fetchHostsConfig()
  }
})
</script>

<style scoped>
.card-header {
  display: flex;
  justify-content: space-between;
  align-items: center;
}
.mb8 {
  margin-bottom: 8px;
}
.hosts-tip {
  font-size: 12px;
  color: #909399;
  line-height: 1.6;
}
</style>
