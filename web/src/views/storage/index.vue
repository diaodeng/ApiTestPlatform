<template>
  <div class="app-container list-page">
    <el-card shadow="never" class="toolbar-card">
      <div class="toolbar">
        <el-input
          v-model="query.keyword"
          :placeholder="$t('storage.searchPlaceholder')"
          clearable
          style="width: 240px"
          @keyup.enter="loadPage(1)"
        />
        <el-button type="primary" icon="Search" @click="loadPage(1)">{{ $t('storage.search') }}</el-button>
        <el-button icon="Refresh" @click="onReset">{{ $t('storage.reset') }}</el-button>
        <el-button type="primary" icon="Plus" class="add-btn" @click="openCreate">{{ $t('storage.add') }}</el-button>
        <span class="toolbar-hint">
          {{ $t('storage.toolbarHint') }}
        </span>
      </div>
    </el-card>

    <el-card shadow="never" class="table-card">
      <div class="table-wrap">
        <el-table v-loading="loading" :data="rows" stripe height="100%">
          <el-table-column :label="$t('storage.colName')" prop="storageName" min-width="140" show-overflow-tooltip />
          <el-table-column :label="$t('storage.colType')" width="100">
            <template #default="{ row }">
              <el-tag effect="plain">{{ (row.storageType || '').toUpperCase() }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="$t('storage.colConnection')" min-width="240" show-overflow-tooltip>
            <template #default="{ row }">{{ row.host }}:{{ row.port }}{{ row.baseDir ? ` · ${row.baseDir}` : '' }}</template>
          </el-table-column>
          <el-table-column :label="$t('storage.colAccount')" min-width="130" show-overflow-tooltip>
            <template #default="{ row }">{{ row.username }}{{ row.hasPassword ? $t('storage.passwordSet') : '' }}</template>
          </el-table-column>
          <el-table-column :label="$t('storage.colStatus')" width="90" align="center">
            <template #default="{ row }">
              <el-tag :type="row.enabled ? 'success' : 'danger'" effect="light">{{ row.enabled ? $t('storage.enabled') : $t('storage.disabled') }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column :label="$t('storage.colRemark')" prop="remark" min-width="140" show-overflow-tooltip />
          <el-table-column :label="$t('storage.colUpdateTime')" prop="updateTime" width="160" />
          <el-table-column :label="$t('storage.colAction')" width="200" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" icon="Connection" @click="onTestRow(row)">{{ $t('storage.test') }}</el-button>
              <el-button link type="primary" icon="Edit" @click="openEdit(row)">{{ $t('storage.edit') }}</el-button>
              <el-button link type="danger" icon="Delete" @click="onRemove(row)">{{ $t('storage.delete') }}</el-button>
            </template>
          </el-table-column>
        </el-table>
      </div>
      <div class="pager-bar">
        <pagination
          v-show="total > 0"
          v-model:page="query.pageNo"
          v-model:limit="query.pageSize"
          :total="total"
          @pagination="loadPage()"
        />
      </div>
    </el-card>

    <!-- 新增/编辑弹窗：编辑时密码留空表示沿用旧密码 -->
    <el-dialog v-model="formVisible" :title="form.configId ? $t('storage.editTitle') : $t('storage.createTitle')" width="520px">
      <el-form ref="formRef" :model="form" :rules="formRules" label-width="100px">
        <el-form-item :label="$t('storage.nameLabel')" prop="storageName">
          <el-input v-model="form.storageName" :placeholder="$t('storage.namePlaceholder')" maxlength="64" />
        </el-form-item>
        <el-form-item :label="$t('storage.storageType')" prop="storageType">
          <el-select v-model="form.storageType" style="width: 100%">
            <el-option label="SFTP" value="sftp" />
          </el-select>
        </el-form-item>
        <template v-if="form.storageType === 'sftp'">
          <el-form-item :label="$t('storage.host')" prop="host">
            <el-input v-model="form.host" :placeholder="$t('storage.hostPlaceholder')" maxlength="128" />
          </el-form-item>
          <el-form-item :label="$t('storage.port')" prop="port">
            <el-input-number v-model="form.port" :min="1" :max="65535" controls-position="right" style="width: 100%" />
          </el-form-item>
          <el-form-item :label="$t('storage.username')" prop="username">
            <el-input v-model="form.username" maxlength="64" />
          </el-form-item>
          <el-form-item :label="$t('storage.password')" :prop="form.configId ? '' : 'password'">
            <el-input
              v-model="form.password"
              type="password"
              show-password
              :placeholder="form.configId ? $t('storage.passwordKeepPlaceholder') : $t('storage.passwordPlaceholder')"
              maxlength="256"
            />
          </el-form-item>
          <el-form-item :label="$t('storage.baseDir')">
            <el-input v-model="form.baseDir" :placeholder="$t('storage.baseDirPlaceholder')" maxlength="256" />
          </el-form-item>
        </template>
        <el-form-item :label="$t('storage.enabledLabel')">
          <el-switch v-model="form.enabled" />
        </el-form-item>
        <el-form-item :label="$t('storage.remarkLabel')">
          <el-input v-model="form.remark" type="textarea" :rows="2" maxlength="256" show-word-limit />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="formVisible = false">{{ $t('storage.cancel') }}</el-button>
        <el-button :loading="testing" @click="onTestForm">{{ $t('storage.testConnection') }}</el-button>
        <el-button type="primary" :loading="saving" @click="onSave">{{ $t('storage.save') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="DataStorageConfig">
import { getCurrentInstance, reactive, ref } from 'vue'
import { useI18n } from 'vue-i18n'
import {
  createStorageConfig,
  listStorageConfigs,
  removeStorageConfig,
  testStorageConnection,
  updateStorageConfig,
} from '@/api/storage'

const { proxy } = getCurrentInstance()
const { t } = useI18n()

const loading = ref(false)
const saving = ref(false)
const testing = ref(false)
const rows = ref([])
const total = ref(0)
const query = reactive({ keyword: '', pageNo: 1, pageSize: 20 })

const formVisible = ref(false)
const formRef = ref()
const form = reactive(createForm())
const formRules = {
  storageName: [{ required: true, message: t('storage.ruleName'), trigger: 'blur' }],
  host: [{ required: true, message: t('storage.ruleHost'), trigger: 'blur' }],
  username: [{ required: true, message: t('storage.ruleUsername'), trigger: 'blur' }],
  password: [{ required: true, message: t('storage.rulePassword'), trigger: 'blur' }],
}

function createForm() {
  return {
    configId: '',
    storageName: '',
    storageType: 'sftp',
    host: '',
    port: 22,
    username: '',
    password: '',
    baseDir: '',
    enabled: true,
    remark: '',
  }
}

function loadPage(pageNo) {
  if (pageNo) query.pageNo = pageNo
  loading.value = true
  listStorageConfigs({ keyword: query.keyword, pageNo: query.pageNo, pageSize: query.pageSize })
    .then(response => {
      rows.value = response.data?.rows || []
      total.value = response.data?.total || 0
    })
    .catch(error => proxy.$modal.msgError(error?.message || t('storage.loadFailed')))
    .finally(() => {
      loading.value = false
    })
}

function onReset() {
  query.keyword = ''
  loadPage(1)
}

function openCreate() {
  Object.assign(form, createForm())
  formVisible.value = true
}

function openEdit(row) {
  Object.assign(form, createForm(), {
    configId: row.configId,
    storageName: row.storageName,
    storageType: row.storageType,
    host: row.host,
    port: row.port,
    username: row.username,
    password: '',
    baseDir: row.baseDir,
    enabled: row.enabled,
    remark: row.remark,
  })
  formVisible.value = true
}

/* 表单载荷：SFTP 字段收纳进 sftp 对象，与后端契约一致 */
function buildPayload() {
  return {
    storageName: form.storageName,
    storageType: form.storageType,
    sftp: { host: form.host, port: form.port, username: form.username, password: form.password, baseDir: form.baseDir },
    enabled: form.enabled,
    remark: form.remark,
    configId: form.configId || undefined,
  }
}

function onTestForm() {
  formRef.value?.validate(async valid => {
    if (!valid) return
    testing.value = true
    try {
      const response = await testStorageConnection(buildPayload())
      const data = response.data || {}
      data.success ? proxy.$modal.msgSuccess(t('storage.connectSuccess')) : proxy.$modal.msgError(t('storage.connectFailed', { reason: data.message || t('storage.connectFailedUnknown') }))
    } catch (error) {
      proxy.$modal.msgError(error?.message || t('storage.testFailed'))
    } finally {
      testing.value = false
    }
  })
}

function onTestRow(row) {
  proxy.$modal
    .confirm(t('storage.testRowConfirm', { name: row.storageName }))
    .then(async () => {
      const response = await testStorageConnection({
        storageName: row.storageName,
        storageType: row.storageType,
        sftp: { host: row.host, port: row.port, username: row.username, password: '', baseDir: row.baseDir },
        enabled: row.enabled,
        configId: row.configId,
      })
      const data = response.data || {}
      data.success ? proxy.$modal.msgSuccess(t('storage.connectSuccess')) : proxy.$modal.msgError(t('storage.connectFailed', { reason: data.message || t('storage.connectFailedUnknown') }))
    })
    .catch(() => {})
}

async function onSave() {
  const valid = await formRef.value?.validate().catch(() => false)
  if (!valid) return
  saving.value = true
  try {
    if (form.configId) {
      await updateStorageConfig(form.configId, buildPayload())
    } else {
      await createStorageConfig(buildPayload())
    }
    proxy.$modal.msgSuccess(t('storage.saveSuccess'))
    formVisible.value = false
    loadPage()
  } catch (error) {
    proxy.$modal.msgError(error?.message || t('storage.saveFailed'))
  } finally {
    saving.value = false
  }
}

function onRemove(row) {
  proxy.$modal
    .confirm(t('storage.deleteConfirm', { name: row.storageName }))
    .then(async () => {
      await removeStorageConfig(row.configId)
      proxy.$modal.msgSuccess(t('storage.deleteSuccess'))
      loadPage()
    })
    .catch(() => {})
}

loadPage()
</script>

<style scoped>
/* 满高布局约定与数据查询配置页一致：工具栏固定 + 表格内部滚动 + 分页钉底 */
.toolbar-card { flex: 0 0 auto; }
.toolbar-card :deep(.el-card__body) { padding: 14px 16px; }
.toolbar { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; }
.add-btn { margin-left: 12px; }
.toolbar-hint { color: var(--el-text-color-placeholder); font-size: 12px; margin-left: auto; }

.table-card { flex: 1 1 auto; min-height: 0; display: flex; flex-direction: column; }
.table-card :deep(.el-card__body) { flex: 1 1 auto; min-height: 0; display: flex; flex-direction: column; padding: 12px 16px 0; }
.table-wrap { flex: 1 1 auto; min-height: 0; overflow: hidden; }
.pager-bar { flex: 0 0 auto; }
.pager-bar :deep(.pagination-container) { margin: 4px 0 6px; padding: 4px 0 !important; height: auto; }
</style>
