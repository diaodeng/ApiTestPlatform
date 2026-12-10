<template>
  <div class="app-container list-page">
    <el-card shadow="never" class="toolbar-card">
      <div class="toolbar">
        <el-input
          v-model="query.keyword"
          placeholder="搜索名称 / 主机"
          clearable
          style="width: 240px"
          @keyup.enter="loadPage(1)"
        />
        <el-button type="primary" icon="Search" @click="loadPage(1)">查询</el-button>
        <el-button icon="Refresh" @click="onReset">重置</el-button>
        <el-button type="primary" icon="Plus" class="add-btn" @click="openCreate">新增存储配置</el-button>
        <span class="toolbar-hint">
          通用数据存放渠道（当前支持 SFTP）：导数等业务的投递目标在此维护，业务页面只做选择
        </span>
      </div>
    </el-card>

    <el-card shadow="never" class="table-card">
      <div class="table-wrap">
        <el-table v-loading="loading" :data="rows" stripe height="100%">
          <el-table-column label="名称" prop="storageName" min-width="140" show-overflow-tooltip />
          <el-table-column label="类型" width="100">
            <template #default="{ row }">
              <el-tag effect="plain">{{ (row.storageType || '').toUpperCase() }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="连接信息" min-width="240" show-overflow-tooltip>
            <template #default="{ row }">{{ row.host }}:{{ row.port }}{{ row.baseDir ? ` · ${row.baseDir}` : '' }}</template>
          </el-table-column>
          <el-table-column label="账号" min-width="130" show-overflow-tooltip>
            <template #default="{ row }">{{ row.username }}{{ row.hasPassword ? '（已设密码）' : '' }}</template>
          </el-table-column>
          <el-table-column label="状态" width="90" align="center">
            <template #default="{ row }">
              <el-tag :type="row.enabled ? 'success' : 'danger'" effect="light">{{ row.enabled ? '启用' : '停用' }}</el-tag>
            </template>
          </el-table-column>
          <el-table-column label="备注" prop="remark" min-width="140" show-overflow-tooltip />
          <el-table-column label="更新时间" prop="updateTime" width="160" />
          <el-table-column label="操作" width="200" fixed="right">
            <template #default="{ row }">
              <el-button link type="primary" icon="Connection" @click="onTestRow(row)">测试</el-button>
              <el-button link type="primary" icon="Edit" @click="openEdit(row)">编辑</el-button>
              <el-button link type="danger" icon="Delete" @click="onRemove(row)">删除</el-button>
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
    <el-dialog v-model="formVisible" :title="form.configId ? '编辑存储配置' : '新增存储配置'" width="520px">
      <el-form ref="formRef" :model="form" :rules="formRules" label-width="100px">
        <el-form-item label="名称" prop="storageName">
          <el-input v-model="form.storageName" placeholder="如：审计数据SFTP" maxlength="64" />
        </el-form-item>
        <el-form-item label="存储类型" prop="storageType">
          <el-select v-model="form.storageType" style="width: 100%">
            <el-option label="SFTP" value="sftp" />
          </el-select>
        </el-form-item>
        <template v-if="form.storageType === 'sftp'">
          <el-form-item label="主机地址" prop="host">
            <el-input v-model="form.host" placeholder="IP 或域名" maxlength="128" />
          </el-form-item>
          <el-form-item label="端口" prop="port">
            <el-input-number v-model="form.port" :min="1" :max="65535" controls-position="right" style="width: 100%" />
          </el-form-item>
          <el-form-item label="登录账号" prop="username">
            <el-input v-model="form.username" maxlength="64" />
          </el-form-item>
          <el-form-item label="登录密码" :prop="form.configId ? '' : 'password'">
            <el-input
              v-model="form.password"
              type="password"
              show-password
              :placeholder="form.configId ? '留空表示不修改密码' : '请输入密码'"
              maxlength="256"
            />
          </el-form-item>
          <el-form-item label="基础目录">
            <el-input v-model="form.baseDir" placeholder="如 /data/audit（业务上传路径的根前缀，留空为登录用户目录）" maxlength="256" />
          </el-form-item>
        </template>
        <el-form-item label="启用">
          <el-switch v-model="form.enabled" />
        </el-form-item>
        <el-form-item label="备注">
          <el-input v-model="form.remark" type="textarea" :rows="2" maxlength="256" show-word-limit />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="formVisible = false">取消</el-button>
        <el-button :loading="testing" @click="onTestForm">测试连接</el-button>
        <el-button type="primary" :loading="saving" @click="onSave">保存</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="DataStorageConfig">
import { getCurrentInstance, reactive, ref } from 'vue'
import {
  createStorageConfig,
  listStorageConfigs,
  removeStorageConfig,
  testStorageConnection,
  updateStorageConfig,
} from '@/api/storage'

const { proxy } = getCurrentInstance()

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
  storageName: [{ required: true, message: '请输入名称', trigger: 'blur' }],
  host: [{ required: true, message: '请输入主机地址', trigger: 'blur' }],
  username: [{ required: true, message: '请输入登录账号', trigger: 'blur' }],
  password: [{ required: true, message: '请输入密码', trigger: 'blur' }],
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
    .catch(error => proxy.$modal.msgError(error?.message || '加载存储配置失败'))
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
      data.success ? proxy.$modal.msgSuccess('连接成功') : proxy.$modal.msgError(`连接失败：${data.message || '未知原因'}`)
    } catch (error) {
      proxy.$modal.msgError(error?.message || '测试连接失败')
    } finally {
      testing.value = false
    }
  })
}

function onTestRow(row) {
  proxy.$modal
    .confirm(`测试「${row.storageName}」连通性（编辑态密码留空时沿用库存密码）？`)
    .then(async () => {
      const response = await testStorageConnection({
        storageName: row.storageName,
        storageType: row.storageType,
        sftp: { host: row.host, port: row.port, username: row.username, password: '', baseDir: row.baseDir },
        enabled: row.enabled,
        configId: row.configId,
      })
      const data = response.data || {}
      data.success ? proxy.$modal.msgSuccess('连接成功') : proxy.$modal.msgError(`连接失败：${data.message || '未知原因'}`)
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
    proxy.$modal.msgSuccess('保存成功')
    formVisible.value = false
    loadPage()
  } catch (error) {
    proxy.$modal.msgError(error?.message || '保存失败')
  } finally {
    saving.value = false
  }
}

function onRemove(row) {
  proxy.$modal
    .confirm(`确认删除存储配置「${row.storageName}」？引用它的导数作业将无法投递。`)
    .then(async () => {
      await removeStorageConfig(row.configId)
      proxy.$modal.msgSuccess('删除成功')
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
