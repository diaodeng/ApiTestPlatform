<template>
  <div class="app-container">
    <!-- 目标选择与操作区 -->
    <el-form :inline="true" class="target-form">
      <el-form-item label="目标机器">
        <el-select v-model="currentTarget" style="width: 320px" @change="fetchList">
          <el-option
            v-for="t in targets"
            :key="t.targetType + t.agentCode"
            :label="targetLabel(t)"
            :value="t.targetType + '|' + t.agentCode"
          >
            <span>{{ targetLabel(t) }}</span>
            <el-tag v-if="t.targetType === 'agent' && !t.online" type="danger" size="small" style="margin-left: 8px">离线</el-tag>
          </el-option>
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" plain icon="Plus" @click="handleAdd" v-hasPermi="['system:host:add']">新增</el-button>
        <el-button
          type="warning"
          plain
          icon="RefreshRight"
          :loading="applying"
          @click="handleApply"
          v-hasPermi="['system:host:apply']"
        >重新应用</el-button>
        <el-button icon="Refresh" :loading="loading" @click="fetchList">刷新</el-button>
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
      <el-table-column label="域名" prop="hostname" min-width="180" show-overflow-tooltip />
      <el-table-column label="IP" prop="ip" min-width="130" />
      <el-table-column label="状态" width="150">
        <template #default="{ row }">
          <el-tooltip v-if="row.status && row.status.status === 'conflict'" :content="row.status.message" placement="top">
            <el-tag type="danger">冲突</el-tag>
          </el-tooltip>
          <el-tag v-else-if="statusType(row) === 'applied'" type="success">已生效</el-tag>
          <el-tag v-else-if="statusType(row) === 'disabled'" type="info">已停用</el-tag>
          <el-tag v-else type="warning">{{ row.status && row.status.message ? '待生效' : '待确认' }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="备注" prop="remark" min-width="120" show-overflow-tooltip />
      <el-table-column label="启用" width="80">
        <template #default="{ row }">
          <el-switch
            :model-value="row.enabled"
            @change="val => handleToggle(row, val)"
            v-hasPermi="['system:host:edit']"
          />
        </template>
      </el-table-column>
      <el-table-column label="更新时间" width="170">
        <template #default="{ row }">{{ parseTime(row.updateTime) }}</template>
      </el-table-column>
      <el-table-column label="操作" width="190" fixed="right">
        <template #default="{ row }">
          <el-button
            v-if="row.status && row.status.status === 'conflict'"
            link
            type="warning"
            icon="CircleCheck"
            @click="handleForceApply(row)"
            v-hasPermi="['system:host:apply']"
          >仍要写入</el-button>
          <el-button
            link
            type="danger"
            icon="Delete"
            @click="handleDelete(row)"
            v-hasPermi="['system:host:remove']"
          >删除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <!-- 文件中未纳管的行（手动/孤儿内容，只读展示 + 确认删除） -->
    <el-divider content-position="left">文件中未纳管的行（非平台写入，仅供查看与显式清理）</el-divider>
    <el-table :data="unmanagedLines" border size="small">
      <el-table-column label="域名" prop="hostname" min-width="160" show-overflow-tooltip />
      <el-table-column label="IP" prop="ip" min-width="120" />
      <el-table-column label="生效状态" width="100">
        <template #default="{ row }">
          <el-tag v-if="row.enabled" type="success" size="small">生效</el-tag>
          <el-tag v-else type="info" size="small">注释</el-tag>
        </template>
      </el-table-column>
      <el-table-column label="来源" width="90">
        <template #default="{ row }">
          <el-tag :type="row.source === 'managed' ? 'warning' : 'info'" size="small">
            {{ row.source === 'managed' ? '托管区孤儿' : '手动' }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="原始行" prop="raw" min-width="200" show-overflow-tooltip />
      <el-table-column label="操作" width="120" fixed="right">
        <template #default="{ row }">
          <el-button link type="danger" icon="Delete" @click="handleDeleteFileLine(row)" v-hasPermi="['system:host:remove']">删除</el-button>
        </template>
      </el-table-column>
    </el-table>

    <!-- 新增弹窗 -->
    <el-dialog title="新增 Host 配置" v-model="addVisible" width="480px" append-to-body>
      <el-form ref="addRef" :model="addForm" :rules="addRules" label-width="90px">
        <el-form-item label="目标机器">
          <span>{{ targetLabel(currentTargetInfo) || '服务端本机' }}</span>
        </el-form-item>
        <el-form-item label="域名" prop="hostname">
          <el-input v-model="addForm.hostname" placeholder="如 pos.example.com" clearable />
        </el-form-item>
        <el-form-item label="IP" prop="ip">
          <el-input v-model="addForm.ip" placeholder="IPv4 / IPv6，如 10.1.2.3" clearable />
        </el-form-item>
        <el-form-item label="备注" prop="remark">
          <el-input v-model="addForm.remark" placeholder="选填" clearable />
        </el-form-item>
        <el-form-item label="启用">
          <el-switch v-model="addForm.enabled" />
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="addVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="submitAdd">保存并应用</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="Hostmanage">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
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

// ---------- 目标选择 ----------
const targets = ref([])
const currentTarget = ref('server|')
const currentTargetInfo = computed(() => {
  const [targetType, agentCode] = currentTarget.value.split('|')
  return targets.value.find(t => t.targetType === targetType && t.agentCode === agentCode) || { targetType, agentCode }
})
const targetLabel = t => (t.targetType === 'server' ? '服务端本机' : `Agent: ${t.agentCode}`)

// ---------- 列表数据 ----------
const loading = ref(false)
const applying = ref(false)
const saving = ref(false)
const entries = ref([])
const unmanagedLines = ref([])
const listInfo = reactive({ hostsPath: '', writable: false, reachable: true, message: '' })

const envAlertTitle = computed(() => {
  const parts = []
  if (listInfo.hostsPath) parts.push(`hosts 文件：${listInfo.hostsPath}`)
  if (!listInfo.reachable) parts.push(listInfo.message || '目标不可达')
  else if (listInfo.hostsPath && !listInfo.writable) parts.push('目标对 hosts 文件无写权限，仅可查看')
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
  hostname: [{ required: true, message: '请输入域名', trigger: 'blur' }],
  ip: [{ required: true, message: '请输入 IP', trigger: 'blur' }]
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
        ElMessage.success(data.message ? `已保存：${data.message}` : '已保存并应用')
      } else {
        ElMessage.warning(`已保存（待生效）：${data.message || '目标不可达，待其上线后自动恢复'}`)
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
  ElMessage.success('已保存')
  await fetchList()
}

// ---------- 重新应用 / 冲突放行 ----------
const handleApply = async () => {
  const [targetType, agentCode] = currentTarget.value.split('|')
  applying.value = true
  try {
    await applyHostEntries({ targetType, agentCode, forceEntryIds: [] })
    ElMessage.success('应用完成')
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
      `文件中该域名当前生效指向：${fileIps.join('、')}（非平台写入）。\n` +
        '确认后平台配置将作为新行追加（两条并存），文件已有行不会被修改。是否继续？',
      '冲突写入确认',
      { type: 'warning', confirmButtonText: '仍要写入', cancelButtonText: '取消' }
    )
  } catch (e) {
    return
  }
  const [targetType, agentCode] = currentTarget.value.split('|')
  await applyHostEntries({ targetType, agentCode, forceEntryIds: [row.entryId] })
  ElMessage.success('已写入')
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
        .map(l => `${l.ip} ${l.hostname}${l.enabled ? '' : '（注释）'}`)
        .join('\n')
      try {
        await ElMessageBox.confirm(
          `hosts 文件中存在同名"手动"配置（非平台写入）：\n${lines}\n\n确认后将把这些行一并删除。`,
          '发现同名手动配置',
          { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '保留' }
        )
      } catch (e) {
        ElMessage.info('已删除平台配置，文件中的手动行已保留')
        await fetchList()
        return
      }
      await deleteHostEntry({ entryId: row.entryId, targetType, agentCode, hostname: row.hostname, confirmManual: true })
    }
    ElMessage.success(data.message || '删除成功')
    await fetchList()
  }
  ElMessageBox.confirm(`确认删除配置 ${row.hostname} → ${row.ip}？`, '删除确认', { type: 'warning' })
    .then(() => doDelete(false))
    .catch(() => {})
}

// ---------- 文件行直接删除 ----------
const handleDeleteFileLine = row => {
  const [targetType, agentCode] = currentTarget.value.split('|')
  ElMessageBox.confirm(
    `确认从 hosts 文件中删除该行？\n${row.raw}\n\n该操作会修改目标机器的 hosts 文件，删除后不可自动恢复（可通过备份文件找回）。`,
    '删除文件行确认',
    { type: 'warning', confirmButtonText: '确认删除', cancelButtonText: '取消' }
  )
    .then(async () => {
      await deleteHostFileLine({ targetType, agentCode, ip: row.ip, hostname: row.hostname })
      ElMessage.success('已删除')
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
