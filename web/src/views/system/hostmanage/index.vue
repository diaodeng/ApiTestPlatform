<template>
  <div class="app-container">
    <!-- 目标选择与操作区 -->
    <el-form :inline="true" class="target-form">
      <el-form-item :label="$t('sysAdmin.host.targetMachine')">
        <el-select v-model="currentTarget" style="width: 320px" @change="fetchList">
          <el-option
            v-for="t in targets"
            :key="t.targetType + t.agentCode"
            :label="targetLabel(t)"
            :value="t.targetType + '|' + t.agentCode"
          >
            <span>{{ targetLabel(t) }}</span>
            <el-tag v-if="t.targetType === 'agent' && !t.online" type="danger" size="small" style="margin-left: 8px">{{ $t('sysAdmin.host.offline') }}</el-tag>
          </el-option>
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" plain icon="Plus" @click="handleAdd" v-hasPermi="['system:host:add']">{{ $t('sysAdmin.common.add') }}</el-button>
        <el-button
          type="warning"
          plain
          icon="RefreshRight"
          :loading="applying"
          @click="handleApply"
          v-hasPermi="['system:host:apply']"
        >{{ $t('sysAdmin.host.reapply') }}</el-button>
        <el-button icon="Refresh" :loading="loading" @click="fetchList">{{ $t('sysAdmin.common.refresh') }}</el-button>
      </el-form-item>
    </el-form>

    <!-- 目标环境信息 -->
    <el-alert
      v-if="listInfo.hostsPath || listInfo.message"
      :title="envAlertTitle"
      :type="envAlertType"
      :closable="false"
      show-icon
      class="mb8"
    />

    <!-- 托管配置表（数据库事实源） -->
    <el-table v-loading="loading" :data="entries" border>
      <el-table-column :label="$t('sysAdmin.host.hostname')" prop="hostname" min-width="180" show-overflow-tooltip />
      <el-table-column label="IP" prop="ip" min-width="130" />
      <el-table-column :label="$t('sysAdmin.common.status')" width="150">
        <template #default="{ row }">
          <el-tooltip v-if="row.status && row.status.status === 'conflict'" :content="row.status.message" placement="top">
            <el-tag type="danger">{{ $t('sysAdmin.host.statusConflict') }}</el-tag>
          </el-tooltip>
          <el-tag v-else-if="statusType(row) === 'applied'" type="success">{{ $t('sysAdmin.host.statusApplied') }}</el-tag>
          <el-tag v-else-if="statusType(row) === 'disabled'" type="info">{{ $t('sysAdmin.host.statusDisabled') }}</el-tag>
          <el-tag v-else type="warning">{{ row.status && row.status.message ? $t('sysAdmin.host.statusPending') : $t('sysAdmin.host.statusUnconfirmed') }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="$t('sysAdmin.common.remark')" prop="remark" min-width="120" show-overflow-tooltip />
      <el-table-column :label="$t('sysAdmin.metrics.enabled')" width="80">
        <template #default="{ row }">
          <el-switch
            :model-value="row.enabled"
            @change="val => handleToggle(row, val)"
            v-hasPermi="['system:host:edit']"
          />
        </template>
      </el-table-column>
      <el-table-column :label="$t('sysAdmin.common.updateTime')" width="170">
        <template #default="{ row }">{{ parseTime(row.updateTime) }}</template>
      </el-table-column>
      <el-table-column :label="$t('sysAdmin.common.operation')" width="190" fixed="right">
        <template #default="{ row }">
          <el-button
            v-if="row.status && row.status.status === 'conflict'"
            link
            type="warning"
            icon="CircleCheck"
            @click="handleForceApply(row)"
            v-hasPermi="['system:host:apply']"
          >{{ $t('sysAdmin.host.forceWrite') }}</el-button>
          <el-button
            link
            type="danger"
            icon="Delete"
            @click="handleDelete(row)"
            v-hasPermi="['system:host:remove']"
          >{{ $t('sysAdmin.common.delete') }}</el-button>
        </template>
      </el-table-column>
    </el-table>

    <!-- 文件中未纳管的行（手动/孤儿内容，只读展示 + 确认删除） -->
    <el-divider content-position="left">{{ $t('sysAdmin.host.unmanagedSection') }}</el-divider>
    <el-table :data="unmanagedLines" border size="small">
      <el-table-column :label="$t('sysAdmin.host.hostname')" prop="hostname" min-width="160" show-overflow-tooltip />
      <el-table-column label="IP" prop="ip" min-width="120" />
      <el-table-column :label="$t('sysAdmin.host.effectiveStatus')" width="100">
        <template #default="{ row }">
          <el-tag v-if="row.enabled" type="success" size="small">{{ $t('sysAdmin.host.effective') }}</el-tag>
          <el-tag v-else type="info" size="small">{{ $t('sysAdmin.host.commented') }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="$t('sysAdmin.host.source')" width="90">
        <template #default="{ row }">
          <el-tag :type="row.source === 'managed' ? 'warning' : 'info'" size="small">
            {{ row.source === 'managed' ? $t('sysAdmin.host.managedOrphan') : $t('sysAdmin.host.manual') }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="$t('sysAdmin.host.rawLine')" prop="raw" min-width="200" show-overflow-tooltip />
      <el-table-column :label="$t('sysAdmin.common.operation')" width="120" fixed="right">
        <template #default="{ row }">
          <el-button link type="danger" icon="Delete" @click="handleDeleteFileLine(row)" v-hasPermi="['system:host:remove']">{{ $t('sysAdmin.common.delete') }}</el-button>
        </template>
      </el-table-column>
    </el-table>

    <!-- 新增弹窗 -->
    <el-dialog :title="$t('sysAdmin.host.addDialogTitle')" v-model="addVisible" width="480px" append-to-body>
      <el-form ref="addRef" :model="addForm" :rules="addRules" label-width="90px">
        <el-form-item :label="$t('sysAdmin.host.targetMachine')">
          <span>{{ targetLabel(currentTargetInfo) || $t('sysAdmin.host.serverLocal') }}</span>
        </el-form-item>
        <el-form-item :label="$t('sysAdmin.host.hostname')" prop="hostname">
          <el-input v-model="addForm.hostname" placeholder="pos.example.com" clearable />
        </el-form-item>
        <el-form-item label="IP" prop="ip">
          <el-input v-model="addForm.ip" :placeholder="$t('sysAdmin.host.ipPlaceholder')" clearable />
        </el-form-item>
        <el-form-item :label="$t('sysAdmin.common.remark')" prop="remark">
          <el-input v-model="addForm.remark" :placeholder="$t('sysAdmin.host.remarkPlaceholder')" clearable />
        </el-form-item>
        <el-form-item :label="$t('sysAdmin.metrics.enabled')">
          <el-switch v-model="addForm.enabled" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="addVisible = false">{{ $t('sysAdmin.common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="submitAdd">{{ $t('sysAdmin.host.saveAndApply') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="Hostmanage">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import {
  addHostEntry,
  applyHostEntries,
  deleteHostEntry,
  deleteHostFileLine,
  listHostEntries,
  listHostTargets,
  updateHostEntry
} from '@/api/system/hostManage'
import { parseTime } from '@/utils/ruoyi'

const { t } = useI18n()

// ---------- 目标选择 ----------
const targets = ref([])
const currentTarget = ref('server|')
const currentTargetInfo = computed(() => {
  const [targetType, agentCode] = currentTarget.value.split('|')
  return targets.value.find(t => t.targetType === targetType && t.agentCode === agentCode) || { targetType, agentCode }
})
// 目标展示标签（展示文案走 i18n）
const targetLabel = t2 => (t2.targetType === 'server' ? t('sysAdmin.host.serverLocal') : `${t('sysAdmin.host.agentPrefix')} ${t2.agentCode}`)

// ---------- 列表数据 ----------
const loading = ref(false)
const applying = ref(false)
const saving = ref(false)
const entries = ref([])
const unmanagedLines = ref([])
const listInfo = reactive({ hostsPath: '', writable: false, reachable: true, message: '' })

const envAlertTitle = computed(() => {
  const parts = []
  if (listInfo.hostsPath) parts.push(`${t('sysAdmin.host.hostsFile')}：${listInfo.hostsPath}`)
  if (!listInfo.reachable) parts.push(listInfo.message || t('sysAdmin.host.unreachable'))
  else if (listInfo.hostsPath && !listInfo.writable) parts.push(t('sysAdmin.host.notWritable'))
  return parts.join('；')
})
const envAlertType = computed(() => (!listInfo.reachable || (listInfo.hostsPath && !listInfo.writable) ? 'warning' : 'info'))

const statusType = row => (row.status ? row.status.status : 'pending')

const fetchTargets = async () => {
  const res = await listHostTargets()
  targets.value = res.data || []
}

const fetchList = async () => {
  const [targetType, agentCode] = currentTarget.value.split('|')
  loading.value = true
  try {
    const res = await listHostEntries({ targetType, agentCode })
    const data = res.data || {}
    entries.value = data.entries || []
    unmanagedLines.value = data.unmanagedLines || []
    listInfo.hostsPath = data.hostsPath || ''
    listInfo.writable = !!data.writable
    listInfo.reachable = data.reachable !== false
    listInfo.message = data.message || ''
  } finally {
    loading.value = false
  }
}

// ---------- 新增 ----------
const addVisible = ref(false)
const addRef = ref(null)
const addForm = reactive({ hostname: '', ip: '', remark: '', enabled: true })
const addRules = {
  hostname: [{ required: true, message: t('sysAdmin.host.hostnameRequired'), trigger: 'blur' }],
  ip: [{ required: true, message: t('sysAdmin.host.ipRequired'), trigger: 'blur' }]
}

const handleAdd = () => {
  addForm.hostname = ''
  addForm.ip = ''
  addForm.remark = ''
  addForm.enabled = true
  addVisible.value = true
}

const submitAdd = () => {
  addRef.value.validate(async valid => {
    if (!valid) return
    saving.value = true
    try {
      const [targetType, agentCode] = currentTarget.value.split('|')
      const res = await addHostEntry({ ...addForm, targetType, agentCode })
      const data = res.data || {}
      addVisible.value = false
      if (data.applied) {
        ElMessage.success(data.message ? `${t('sysAdmin.host.savedPrefix')}：${data.message}` : t('sysAdmin.host.savedAndApplied'))
      } else {
        ElMessage.warning(`${t('sysAdmin.host.savedPendingPrefix')}：${data.message || t('sysAdmin.host.pendingReason')}`)
      }
      await fetchList()
    } finally {
      saving.value = false
    }
  })
}

// ---------- 启停 ----------
const handleToggle = async (row, val) => {
  await updateHostEntry({ entryId: row.entryId, enabled: val, remark: row.remark })
  ElMessage.success(t('sysAdmin.host.saved'))
  await fetchList()
}

// ---------- 重新应用 / 冲突放行 ----------
const handleApply = async () => {
  const [targetType, agentCode] = currentTarget.value.split('|')
  applying.value = true
  try {
    await applyHostEntries({ targetType, agentCode, forceEntryIds: [] })
    ElMessage.success(t('sysAdmin.host.applyDone'))
    await fetchList()
  } finally {
    applying.value = false
  }
}

// 冲突条目人工放行：仍要写入（追加，不覆盖文件已有行）
const handleForceApply = async row => {
  const fileIps = (row.status && row.status.conflictFileIps) || []
  try {
    await ElMessageBox.confirm(
      `${t('sysAdmin.host.conflictCurrentLines', { ips: fileIps.join('、') })}\n` +
        t('sysAdmin.host.conflictAppendTip'),
      t('sysAdmin.host.conflictWriteTitle'),
      { type: 'warning', confirmButtonText: t('sysAdmin.host.forceWrite'), cancelButtonText: t('sysAdmin.common.cancel') }
    )
  } catch (e) {
    return
  }
  const [targetType, agentCode] = currentTarget.value.split('|')
  await applyHostEntries({ targetType, agentCode, forceEntryIds: [row.entryId] })
  ElMessage.success(t('sysAdmin.host.written'))
  await fetchList()
}

// ---------- 删除（两段式：同名手动行需二次确认） ----------
const handleDelete = row => {
  const [targetType, agentCode] = currentTarget.value.split('|')
  const doDelete = async confirmManual => {
    const res = await deleteHostEntry({ entryId: row.entryId, targetType, agentCode, hostname: row.hostname, confirmManual })
    const data = res.data || {}
    if (data.needConfirm) {
      const lines = (data.manualLines || [])
        .map(l => `${l.ip} ${l.hostname}${l.enabled ? '' : t('sysAdmin.host.commentedSuffix')}`)
        .join('\n')
      try {
        await ElMessageBox.confirm(
          `${t('sysAdmin.host.manualLinesFound', { lines: lines })}`,
          t('sysAdmin.host.manualLinesTitle'),
          { type: 'warning', confirmButtonText: t('sysAdmin.host.confirmDelete'), cancelButtonText: t('sysAdmin.host.keep') }
        )
      } catch (e) {
        ElMessage.info(t('sysAdmin.host.platformDeletedManualKept'))
        await fetchList()
        return
      }
      await deleteHostEntry({ entryId: row.entryId, targetType, agentCode, hostname: row.hostname, confirmManual: true })
    }
    ElMessage.success(data.message || t('sysAdmin.common.deleteSuccess'))
    await fetchList()
  }
  ElMessageBox.confirm(t('sysAdmin.host.deleteEntryConfirm', { hostname: row.hostname, ip: row.ip }), t('sysAdmin.host.deleteConfirmTitle'), { type: 'warning' })
    .then(() => doDelete(false))
    .catch(() => {})
}

// ---------- 文件行直接删除 ----------
const handleDeleteFileLine = row => {
  const [targetType, agentCode] = currentTarget.value.split('|')
  ElMessageBox.confirm(
    `${t('sysAdmin.host.deleteFileLineConfirm', { raw: row.raw })}`,
    t('sysAdmin.host.deleteFileLineTitle'),
    { type: 'warning', confirmButtonText: t('sysAdmin.host.confirmDelete'), cancelButtonText: t('sysAdmin.common.cancel') }
  )
    .then(async () => {
      await deleteHostFileLine({ targetType, agentCode, ip: row.ip, hostname: row.hostname })
      ElMessage.success(t('sysAdmin.host.deleted'))
      await fetchList()
    })
    .catch(() => {})
}

onMounted(async () => {
  await fetchTargets()
  await fetchList()
})
</script>

<style scoped>
.target-form {
  margin-bottom: 8px;
}
.mb8 {
  margin-bottom: 8px;
}
</style>
