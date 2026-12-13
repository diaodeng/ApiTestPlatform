<template>
  <div class="app-container">
    <el-card shadow="never" class="mb8">
      <el-form :inline="true" :model="query" @submit.prevent>
        <el-form-item label="Agent">
          <AgentSelect
            v-model="query.agentCode"
            value-type="agentCode"
            clearable
            :placeholder="$t('hrmViews.resource.allAgents')"
            width="200px"
          />
        </el-form-item>
        <el-form-item :label="$t('hrmViews.common.status')">
          <el-select v-model="query.status" clearable :placeholder="$t('hrmViews.commonPrompt.allStatus')" style="width: 140px">
            <el-option v-for="item in statusOptions" :key="item" :label="item" :value="item" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('hrmViews.commonPrompt.keyword')">
          <el-input v-model="query.keyword" clearable :placeholder="$t('hrmViews.resource.keywordPlaceholder')" style="width: 200px" @keyup.enter="loadResources" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" icon="Search" @click="loadResources">{{ $t('hrmViews.common.search') }}</el-button>
          <el-button icon="Refresh" @click="resetQuery">{{ $t('hrmViews.common.reset') }}</el-button>
          <el-button v-hasPermi="['configuration_task:resource:add']" type="success" icon="Upload" @click="openUploadDialog">{{ $t('hrmViews.resource.upload') }}</el-button>
        </el-form-item>
      </el-form>
    </el-card>

    <el-card shadow="never">
      <el-table v-loading="loading" :data="resources" border stripe>
        <el-table-column :label="$t('hrmViews.resource.resourceId')" prop="resourceId" width="200" show-overflow-tooltip />
        <el-table-column label="Agent" prop="agentCode" width="150" show-overflow-tooltip />
        <el-table-column :label="$t('hrmViews.resource.fileName')" prop="originalFileName" min-width="180" show-overflow-tooltip />
        <el-table-column :label="$t('hrmViews.resource.size')" width="110">
          <template #default="{ row }">{{ formatBytes(row.fileSize) }}</template>
        </el-table-column>
        <el-table-column label="SHA-256" width="140">
          <template #default="{ row }">
            <el-tooltip :content="row.sha256" placement="top">
              <span class="mono-text">{{ shortSha(row.sha256) }}</span>
            </el-tooltip>
          </template>
        </el-table-column>
        <el-table-column :label="$t('hrmViews.runRecord.version')" prop="version" width="70" />
        <el-table-column :label="$t('hrmViews.common.status')" width="110">
          <template #default="{ row }">
            <el-tag :type="statusTagType(row.status)">{{ row.status }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="$t('hrmViews.common.createTime')" prop="createTime" width="170">
          <template #default="{ row }">{{ formatTime(row.createTime) }}</template>
        </el-table-column>
        <el-table-column :label="$t('hrmViews.common.operate')" width="160" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" icon="View" @click="openDetail(row)">{{ $t('hrmViews.common.detail') }}</el-button>
            <el-button
              v-hasPermi="['configuration_task:resource:delete']"
              link
              type="danger"
              icon="Delete"
              :disabled="row.status === 'DELETING' || row.status === 'DELETED'"
              @click="handleDelete(row)"
            >{{ $t('hrmViews.common.delete') }}</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <!-- 上传资源对话框：登记元数据后走 begin/chunk/commit 分片推送到 Agent 落盘 -->
    <el-dialog v-model="uploadVisible" :title="$t('hrmViews.resource.uploadTitle')" width="520px" :close-on-click-modal="false">
      <el-form label-width="100px">
        <el-form-item :label="$t('hrmViews.resource.targetAgent')" required>
          <AgentSelect
            v-model="uploadForm.agentCode"
            value-type="agentCode"
            only-online
            :placeholder="$t('hrmViews.resource.selectOnlineAgent')"
          />
        </el-form-item>
        <el-form-item :label="$t('hrmViews.resource.localFile')" required>
          <input ref="fileInputRef" type="file" style="display: none" @change="onFilePicked" />
          <el-button icon="FolderOpened" @click="triggerFilePick">{{ uploadForm.file ? uploadForm.file.name : $t('hrmViews.resource.chooseFile') }}</el-button>
          <span v-if="uploadForm.file" class="file-size">{{ formatBytes(uploadForm.file.size) }}</span>
        </el-form-item>
        <el-form-item :label="$t('hrmViews.common.remark')">
          <el-input v-model="uploadForm.remark" type="textarea" :rows="2" maxlength="500" :placeholder="$t('hrmViews.resource.remarkPlaceholder')" />
        </el-form-item>
        <el-form-item v-if="uploadProgress.total > 0">
          <el-progress
            :percentage="uploadProgress.percentage"
            :status="uploadProgress.failed ? 'exception' : uploadProgress.percentage >= 100 ? 'success' : undefined"
            style="width: 100%"
          />
          <span class="upload-hint">{{ uploadProgress.hint }}</span>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="uploadVisible = false">{{ $t('hrmViews.common.cancel') }}</el-button>
        <el-button type="primary" :loading="uploading" :disabled="!canUpload" @click="handleUpload">{{ $t('hrmViews.resource.startUpload') }}</el-button>
      </template>
    </el-dialog>

    <!-- 资源详情对话框 -->
    <el-dialog v-model="detailVisible" :title="$t('hrmViews.resource.detailTitle')" width="620px">
      <el-descriptions v-if="detailRow" :column="1" border>
        <el-descriptions-item :label="$t('hrmViews.resource.resourceId')">{{ detailRow.resourceId }}</el-descriptions-item>
        <el-descriptions-item label="Agent">{{ detailRow.agentCode }}</el-descriptions-item>
        <el-descriptions-item :label="$t('hrmViews.resource.fileName')">{{ detailRow.originalFileName }}</el-descriptions-item>
        <el-descriptions-item :label="$t('hrmViews.resource.size')">{{ formatBytes(detailRow.fileSize) }}（{{ detailRow.fileSize }} {{ $t('hrmViews.resource.bytesUnit') }}）</el-descriptions-item>
        <el-descriptions-item label="SHA-256"><span class="mono-text">{{ detailRow.sha256 }}</span></el-descriptions-item>
        <el-descriptions-item label="MIME">{{ detailRow.mimeType }}</el-descriptions-item>
        <el-descriptions-item :label="$t('hrmViews.resource.objectKey')">{{ detailRow.objectKey }}</el-descriptions-item>
        <el-descriptions-item :label="$t('hrmViews.runRecord.version')">{{ detailRow.version }}</el-descriptions-item>
        <el-descriptions-item :label="$t('hrmViews.common.status')"><el-tag :type="statusTagType(detailRow.status)">{{ detailRow.status }}</el-tag></el-descriptions-item>
        <el-descriptions-item :label="$t('hrmViews.resource.creatorTime')">{{ detailRow.createBy }} / {{ formatTime(detailRow.createTime) }}</el-descriptions-item>
        <el-descriptions-item v-if="detailRow.errorMessage" :label="$t('hrmViews.resource.lastError')">{{ detailRow.errorMessage }}</el-descriptions-item>
        <el-descriptions-item v-if="detailRow.remark" :label="$t('hrmViews.common.remark')">{{ detailRow.remark }}</el-descriptions-item>
      </el-descriptions>
    </el-dialog>
  </div>
</template>

<script setup name="ConfigurationTaskResource">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import {
  addResource,
  beginResourceTransfer,
  commitResourceTransfer,
  deleteResource,
  getResource,
  listResources,
  sendResourceTransferChunk
} from '@/api/hrm/configuration_task'
import AgentSelect from '@/components/common/AgentSelect.vue'
import { bytesToBase64, formatBytes, guessMimeType, sha256Hex } from '@/utils/fileDigest'

const { t } = useI18n()

// 分片大小必须与服务端/Agent 协议限制一致（单块 512KiB，单文件 100MiB）
const CHUNK_SIZE = 512 * 1024
const MAX_FILE_SIZE = 100 * 1024 * 1024

const loading = ref(false)
const resources = ref([])
const statusOptions = ['PENDING', 'UPLOADING', 'READY', 'FAILED', 'EXPIRED', 'DELETING', 'DELETED']
const query = reactive({ agentCode: '', status: '', keyword: '' })

const uploadVisible = ref(false)
const uploading = ref(false)
const fileInputRef = ref(null)
const uploadForm = reactive({ agentCode: '', file: null, remark: '' })
const uploadProgress = reactive({ total: 0, done: 0, percentage: 0, hint: '', failed: false })

const detailVisible = ref(false)
const detailRow = ref(null)

const canUpload = computed(() => Boolean(uploadForm.agentCode && uploadForm.file && !uploading.value))

function shortSha(value) {
  const text = String(value || '')
  return text.length > 16 ? `${text.slice(0, 8)}…${text.slice(-8)}` : text
}

function statusTagType(status) {
  if (status === 'READY') return 'success'
  if (status === 'FAILED' || status === 'EXPIRED' || status === 'DELETED') return 'danger'
  if (status === 'UPLOADING' || status === 'DELETING') return 'warning'
  return 'info'
}

function formatTime(value) {
  if (!value) return '-'
  return String(value).replace('T', ' ').slice(0, 19)
}

async function loadResources() {
  loading.value = true
  try {
    const params = { limit: 200 }
    if (query.agentCode) params.agentCode = query.agentCode
    if (query.status) params.status = query.status
    if (query.keyword) params.keyword = query.keyword
    const response = await listResources(params)
    resources.value = Array.isArray(response.data) ? response.data : []
  } finally {
    loading.value = false
  }
}

function resetQuery() {
  query.agentCode = ''
  query.status = ''
  query.keyword = ''
  loadResources()
}

function openUploadDialog() {
  uploadForm.agentCode = ''
  uploadForm.file = null
  uploadForm.remark = ''
  uploadProgress.total = 0
  uploadProgress.done = 0
  uploadProgress.percentage = 0
  uploadProgress.hint = ''
  uploadProgress.failed = false
  uploadVisible.value = true
}

function triggerFilePick() {
  if (!uploading.value && fileInputRef.value) {
    fileInputRef.value.value = ''
    fileInputRef.value.click()
  }
}

function onFilePicked(event) {
  const file = event.target.files && event.target.files[0]
  if (!file) return
  if (file.size > MAX_FILE_SIZE) {
    ElMessage.error(t('hrmViews.resource.fileTooLarge'))
    return
  }
  uploadForm.file = file
}

async function handleUpload() {
  const file = uploadForm.file
  const agentCode = uploadForm.agentCode
  if (!file || !agentCode) return
  uploading.value = true
  uploadProgress.failed = false
  uploadProgress.total = file.size
  uploadProgress.done = 0
  uploadProgress.percentage = 0
  uploadProgress.hint = t('hrmViews.resource.computingSha')
  try {
    // 1. 登记元数据（服务端生成 resourceId）。objectKey 用「摘要前缀 + 摘要命名」：
    //    服务端校验只允许 ASCII 安全字符，中文等非 ASCII 文件名不能拼进 key，
    //    原始文件名保存在 originalFileName（详情展示与运行时注入副本命名都用它）；
    //    同一文件 SHA-256 相同 → objectKey 相同 → 重复上传幂等命中。
    const sha256 = await sha256Hex(await file.arrayBuffer())
    const extMatch = /\.([A-Za-z0-9]{1,16})$/.exec(file.name)
    const safeExt = extMatch ? `.${extMatch[1]}` : ''
    const objectKey = `manual/${sha256.slice(0, 16)}/${sha256.slice(0, 16)}${safeExt}`
    const createResponse = await addResource({
      providerType: 'agent_local',
      providerExecutionSide: 'agent',
      agentCode,
      objectKey,
      originalFileName: file.name,
      mimeType: guessMimeType(file.name),
      fileSize: file.size,
      sha256,
      remark: uploadForm.remark
    })
    const resourceId = createResponse.data && createResponse.data.resourceId
    if (!resourceId) throw new Error(t('hrmViews.resource.registerFailed'))

    // 2. 开始传输，拿到传输标识
    uploadProgress.hint = t('hrmViews.resource.notifyingAgent')
    const beginResponse = await beginResourceTransfer(resourceId, {})
    const transferId = beginResponse.data && beginResponse.data.transferId
    if (!transferId) throw new Error(t('hrmViews.resource.transferStartFailed'))

    // 3. 按 offset 分片推送，逐块校验 SHA-256
    let index = 0
    for (let offset = 0; offset < file.size; offset += CHUNK_SIZE) {
      const slice = file.slice(offset, offset + CHUNK_SIZE)
      const bytes = new Uint8Array(await slice.arrayBuffer())
      const chunkSha256 = await sha256Hex(bytes)
      const data = bytesToBase64(bytes)
      await sendResourceTransferChunk(resourceId, transferId, {
        index,
        offset,
        totalBytes: file.size,
        chunkBytes: bytes.length,
        chunkSha256,
        data
      })
      index += 1
      uploadProgress.done = offset + bytes.length
      uploadProgress.percentage = Math.floor((uploadProgress.done / file.size) * 100)
      uploadProgress.hint = t('hrmViews.resource.transferred', { done: formatBytes(uploadProgress.done), total: formatBytes(file.size) })
    }

    // 4. 提交传输，Agent 校验完整大小与摘要后原子落盘为 READY
    uploadProgress.hint = t('hrmViews.resource.committing')
    await commitResourceTransfer(resourceId, transferId, {})
    uploadProgress.percentage = 100
    uploadProgress.hint = t('hrmViews.resource.uploadDone')
    ElMessage.success(t('hrmViews.resource.uploadDone'))
    uploadVisible.value = false
    loadResources()
  } catch (error) {
    uploadProgress.failed = true
    uploadProgress.hint = error && error.message ? error.message : t('hrmViews.resource.uploadFailed')
    ElMessage.error(uploadProgress.hint)
  } finally {
    uploading.value = false
  }
}

function openDetail(row) {
  getResource(row.resourceId)
    .then((response) => {
      detailRow.value = response.data || row
      detailVisible.value = true
    })
    .catch(() => {
      detailRow.value = row
      detailVisible.value = true
    })
}

async function handleDelete(row) {
  const confirmed = await ElMessageBox.confirm(
    t('hrmViews.resource.deleteConfirm', { name: row.originalFileName, agent: row.agentCode }),
    t('hrmViews.resource.deleteConfirmTitle'),
    { type: 'warning' }
  ).catch(() => false)
  if (!confirmed) return
  await deleteResource(row.resourceId, { force: false, reason: '资源管理页面手动删除' })
  ElMessage.success(t('hrmViews.resource.deleteSubmitted'))
  loadResources()
}

onMounted(() => {
  loadResources()
})
</script>

<style scoped>
.mb8 {
  margin-bottom: 8px;
}
.mono-text {
  font-family: 'JetBrains Mono', Consolas, monospace;
  font-size: 12px;
}
.file-size {
  margin-left: 8px;
  color: #909399;
}
.upload-hint {
  display: block;
  margin-top: 4px;
  font-size: 12px;
  color: #909399;
}
</style>
