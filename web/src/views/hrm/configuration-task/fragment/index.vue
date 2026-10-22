<template>
  <div class="app-container">
    <el-card shadow="never" class="mb8">
      <el-form :inline="true" :model="query" @submit.prevent>
        <el-form-item label="分类">
          <el-select v-model="query.category" clearable filterable allow-create placeholder="全部分类" style="width: 160px">
            <el-option v-for="item in categoryOptions" :key="item" :label="item" :value="item" />
          </el-select>
        </el-form-item>
        <el-form-item label="状态">
          <el-select v-model="query.status" clearable placeholder="全部状态" style="width: 130px">
            <el-option label="启用" value="ACTIVE" />
            <el-option label="停用" value="DISABLED" />
          </el-select>
        </el-form-item>
        <el-form-item label="关键字">
          <el-input v-model="query.keyword" clearable placeholder="片段名称" style="width: 200px" @keyup.enter="loadFragments" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" icon="Search" @click="loadFragments">查询</el-button>
          <el-button icon="Refresh" @click="resetQuery">重置</el-button>
          <el-button
            v-hasPermi="['configuration_task:fragment:add']"
            type="success"
            icon="Plus"
            @click="openEditDialog(null)"
          >新建片段</el-button>
        </el-form-item>
      </el-form>
      <el-alert
        type="info"
        :closable="false"
        title="步骤片段是跨任务复用的阶段级步骤模板：在任务版本中把调整好的阶段「沉淀为片段」，其他任务「插入片段」即可引用。片段更新后，引用它的草稿版本会在编辑器中收到更新提示，显式刷新才同步；已发布版本不受片段更新影响。"
      />
    </el-card>

    <el-card shadow="never">
      <el-table v-loading="loading" :data="fragments" border stripe>
        <el-table-column label="片段名称" prop="fragmentName" min-width="160" show-overflow-tooltip />
        <el-table-column label="分类" width="110">
          <template #default="{ row }">
            <el-tag v-if="row.category" type="info" size="small">{{ row.category }}</el-tag>
            <span v-else class="text-muted">-</span>
          </template>
        </el-table-column>
        <el-table-column label="模式" width="120">
          <template #default="{ row }">
            <el-tag :type="modeTagType(row.mode)" size="small">{{ modeLabel(row.mode) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column label="步骤数" width="80">
          <template #default="{ row }">{{ (row.steps || []).length }}</template>
        </el-table-column>
        <el-table-column label="变量" min-width="140">
          <template #default="{ row }">
            <template v-if="Object.keys(row.variables || {}).length">
              <el-tag
                v-for="(spec, name) in row.variables"
                :key="name"
                size="small"
                class="var-tag"
                :title="`${name}（默认：${spec.default || '空'}）${spec.remark ? ' ' + spec.remark : ''}`"
              >{{ "$" + "{" + name + "}" }}</el-tag>
            </template>
            <span v-else class="text-muted">无</span>
          </template>
        </el-table-column>
        <el-table-column label="引用数" prop="referenceCount" width="80" />
        <el-table-column label="版本" prop="revision" width="70" />
        <el-table-column label="状态" width="90">
          <template #default="{ row }">
            <el-tag :type="row.status === 'ACTIVE' ? 'success' : 'danger'" size="small">
              {{ row.status === 'ACTIVE' ? '启用' : '停用' }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column label="说明" prop="description" min-width="140" show-overflow-tooltip />
        <el-table-column label="更新时间" prop="updateTime" width="160" />
        <el-table-column label="操作" width="230" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" icon="View" @click="openDetail(row)">详情</el-button>
            <el-button
              v-hasPermi="['configuration_task:fragment:edit']"
              link
              type="primary"
              icon="Edit"
              @click="openEditDialog(row)"
            >编辑</el-button>
            <el-button
              v-hasPermi="['configuration_task:fragment:edit']"
              link
              :type="row.status === 'ACTIVE' ? 'warning' : 'success'"
              @click="toggleStatus(row)"
            >{{ row.status === 'ACTIVE' ? '停用' : '启用' }}</el-button>
            <el-button
              v-hasPermi="['configuration_task:fragment:delete']"
              link
              type="danger"
              icon="Delete"
              @click="handleDelete(row)"
            >删除</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <!-- 编辑/新建片段对话框：步骤用 JSON 编辑（与版本步骤同构，通常从沉淀创建，手工新建较少） -->
    <el-dialog v-model="editVisible" :title="editForm.fragmentId ? '编辑片段' : '新建片段'" width="680px" :close-on-click-modal="false" append-to-body>
      <el-form label-width="100px">
        <el-form-item label="片段名称" required>
          <el-input v-model="editForm.fragmentName" maxlength="128" placeholder="如：门店登录" />
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="分类">
              <el-select v-model="editForm.category" clearable filterable allow-create placeholder="选择或输入分类" style="width: 100%">
                <el-option v-for="item in categoryOptions" :key="item" :label="item" :value="item" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="建议模式">
              <el-select v-model="editForm.mode" style="width: 100%">
                <el-option v-for="item in modeOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item label="用途说明">
          <el-input v-model="editForm.description" maxlength="500" placeholder="片段的用途、适用场景，便于他人复用" />
        </el-form-item>
        <el-form-item label="步骤 JSON">
          <el-input
            v-model="editForm.stepsText"
            type="textarea"
            :rows="10"
            placeholder='步骤数组，与版本步骤同构；值可用 ${store.id} 形式引用变量'
          />
          <div class="form-hint">通常建议在任务版本中「沉淀为片段」自动生成，而不是在这里手工编写 JSON。变量在下方声明后，引用方可覆盖取值。</div>
        </el-form-item>
        <el-form-item label="变量声明">
          <div v-for="(rowItem, index) in editForm.variableRows" :key="index" class="variable-row">
            <el-input v-model="rowItem.name" placeholder="变量名，如 store.id" class="var-name" />
            <el-input v-model="rowItem.defaultValue" placeholder="默认值（可空）" class="var-default" />
            <el-input v-model="rowItem.remark" placeholder="说明（可空）" class="var-remark" />
            <el-button icon="Delete" circle text type="danger" @click="editForm.variableRows.splice(index, 1)" />
          </div>
          <el-button icon="Plus" text type="primary" @click="addVariableRow">添加变量</el-button>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editVisible = false">取消</el-button>
        <el-button type="primary" :loading="saving" @click="saveFragment">保存</el-button>
      </template>
    </el-dialog>

    <!-- 片段详情：步骤列表 + 引用位置 -->
    <el-dialog v-model="detailVisible" title="片段详情" width="760px" append-to-body>
      <template v-if="detailRow">
        <el-descriptions :column="2" border size="small" class="mb8">
          <el-descriptions-item label="片段名称">{{ detailRow.fragmentName }}</el-descriptions-item>
          <el-descriptions-item label="分类">{{ detailRow.category || '-' }}</el-descriptions-item>
          <el-descriptions-item label="建议模式">{{ modeLabel(detailRow.mode) }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="detailRow.status === 'ACTIVE' ? 'success' : 'danger'" size="small">
              {{ detailRow.status === 'ACTIVE' ? '启用' : '停用' }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="版本号">{{ detailRow.revision }}</el-descriptions-item>
          <el-descriptions-item label="引用数">{{ detailRow.referenceCount }}</el-descriptions-item>
          <el-descriptions-item label="用途说明" :span="2">{{ detailRow.description || '-' }}</el-descriptions-item>
        </el-descriptions>
        <div class="section-title">步骤（{{ (detailRow.steps || []).length }}）</div>
        <el-table :data="detailRow.steps || []" border size="small" max-height="260">
          <el-table-column label="步骤" prop="stepName" min-width="140" show-overflow-tooltip />
          <el-table-column label="动作" prop="actionType" width="140" />
          <el-table-column label="定位器" min-width="180" show-overflow-tooltip>
            <template #default="{ row }">{{ locatorSummary(row) }}</template>
          </el-table-column>
        </el-table>
        <div class="section-title">引用位置（{{ (detailRow.references || []).length }}）</div>
        <el-table :data="detailRow.references || []" border size="small" max-height="200">
          <el-table-column label="版本ID" prop="versionId" width="200" show-overflow-tooltip />
          <el-table-column label="阶段" prop="stageName" min-width="120" />
          <el-table-column label="模式" width="110">
            <template #default="{ row }">{{ modeLabel(row.mode) }}</template>
          </el-table-column>
          <el-table-column label="同步状态" width="110">
            <template #default="{ row }">
              <el-tag :type="row.outdated ? 'warning' : 'success'" size="small">
                {{ row.outdated ? '待刷新' : '最新' }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="ConfigurationTaskFragment">
import { onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import {
  listStepFragments,
  getStepFragment,
  addStepFragment,
  updateStepFragment,
  deleteStepFragment,
  listStepFragmentCategories
} from '@/api/hrm/configuration_task'

const MODE_LABELS = {
  READ: '读取',
  PREPARE_WRITE: '写前准备',
  WRITE: '写入（需审批）',
  VERIFY: '验证'
}

const modeOptions = Object.entries(MODE_LABELS).map(([value, label]) => ({ value, label }))

const loading = ref(false)
const saving = ref(false)
const fragments = ref([])
const categoryOptions = ref([])
const query = reactive({ keyword: '', category: '', status: '' })

const editVisible = ref(false)
const editForm = reactive({
  fragmentId: '',
  fragmentName: '',
  category: '',
  mode: 'READ',
  description: '',
  stepsText: '[]',
  variableRows: []
})
const detailVisible = ref(false)
const detailRow = ref(null)

onMounted(() => {
  loadFragments()
  loadCategories()
})

async function loadFragments() {
  loading.value = true
  try {
    const res = await listStepFragments({ ...query, limit: 200 })
    fragments.value = res.data || []
  } catch (e) {
    ElMessage.error(e.message || '片段列表查询失败')
  } finally {
    loading.value = false
  }
}

async function loadCategories() {
  try {
    const res = await listStepFragmentCategories()
    categoryOptions.value = res.data || []
  } catch {
    categoryOptions.value = []
  }
}

function resetQuery() {
  query.keyword = ''
  query.category = ''
  query.status = ''
  loadFragments()
}

function modeLabel(mode) {
  return MODE_LABELS[mode] || mode
}

function modeTagType(mode) {
  return { READ: 'info', PREPARE_WRITE: 'warning', WRITE: 'danger', VERIFY: 'success' }[mode] || 'info'
}

function locatorSummary(step) {
  const target = step?.targetSnapshot || {}
  const locators = target.locators || []
  const first = locators[0] || {}
  return first.expression || first.value || ''
}

// ---------- 编辑/新建 ----------

function openEditDialog(row) {
  if (row) {
    editForm.fragmentId = row.fragmentId
    editForm.fragmentName = row.fragmentName
    editForm.category = row.category || ''
    editForm.mode = row.mode || 'READ'
    editForm.description = row.description || ''
    editForm.stepsText = JSON.stringify(row.steps || [], null, 2)
    editForm.variableRows = Object.entries(row.variables || {}).map(([name, spec]) => ({
      name,
      defaultValue: spec?.default || '',
      remark: spec?.remark || ''
    }))
  } else {
    editForm.fragmentId = ''
    editForm.fragmentName = ''
    editForm.category = ''
    editForm.mode = 'READ'
    editForm.description = ''
    editForm.stepsText = '[]'
    editForm.variableRows = []
  }
  editVisible.value = true
}

function addVariableRow() {
  editForm.variableRows.push({ name: '', defaultValue: '', remark: '' })
}

async function saveFragment() {
  const name = `${editForm.fragmentName || ''}`.trim()
  if (!name) {
    ElMessage.warning('片段名称不能为空')
    return
  }
  let steps
  try {
    steps = JSON.parse(editForm.stepsText || '[]')
  } catch {
    ElMessage.warning('步骤 JSON 不是合法数组')
    return
  }
  if (!Array.isArray(steps) || !steps.length) {
    ElMessage.warning('片段至少需要一个步骤')
    return
  }
  const variables = {}
  for (const rowItem of editForm.variableRows) {
    const varName = `${rowItem.name || ''}`.trim()
    if (!varName) continue
    variables[varName] = { default: rowItem.defaultValue || '', remark: rowItem.remark || '' }
  }
  saving.value = true
  try {
    const payload = {
      fragmentName: name,
      category: editForm.category || '',
      mode: editForm.mode,
      description: editForm.description || '',
      steps,
      variables
    }
    if (editForm.fragmentId) {
      await updateStepFragment(editForm.fragmentId, payload)
      ElMessage.success('片段已更新；引用它的草稿版本将在编辑时提示刷新')
    } else {
      await addStepFragment(payload)
      ElMessage.success('片段已创建')
    }
    editVisible.value = false
    loadFragments()
    loadCategories()
  } catch (e) {
    ElMessage.error(e.message || '保存失败')
  } finally {
    saving.value = false
  }
}

// ---------- 详情 ----------

async function openDetail(row) {
  try {
    const res = await getStepFragment(row.fragmentId)
    detailRow.value = res.data
    detailVisible.value = true
  } catch (e) {
    ElMessage.error(e.message || '片段详情查询失败')
  }
}

// ---------- 状态/删除 ----------

async function toggleStatus(row) {
  const target = row.status === 'ACTIVE' ? 'DISABLED' : 'ACTIVE'
  const tip = target === 'DISABLED'
    ? `停用后「${row.fragmentName}」不可被新引用，已有引用不受影响。确定停用？`
    : `启用后「${row.fragmentName}」可被任务版本重新引用。确定启用？`
  try {
    await ElMessageBox.confirm(tip, '片段状态', { type: 'warning' })
  } catch {
    return
  }
  try {
    await updateStepFragment(row.fragmentId, { status: target })
    ElMessage.success(target === 'DISABLED' ? '已停用' : '已启用')
    loadFragments()
  } catch (e) {
    ElMessage.error(e.message || '操作失败')
  }
}

async function handleDelete(row) {
  try {
    await ElMessageBox.confirm(
      `确定删除片段「${row.fragmentName}」？仍被引用的片段会被拒绝删除。`,
      '删除片段',
      { type: 'warning' }
    )
  } catch {
    return
  }
  try {
    await deleteStepFragment(row.fragmentId)
    ElMessage.success('片段已删除')
    loadFragments()
  } catch (e) {
    ElMessage.error(e.message || '删除失败')
  }
}
</script>

<style lang="scss" scoped>
.text-muted {
  color: var(--el-text-color-placeholder);
}

.var-tag {
  margin-right: 4px;
}

.form-hint {
  width: 100%;
  font-size: 12px;
  color: var(--el-text-color-secondary);
  line-height: 1.5;
  margin-top: 4px;
}

.variable-row {
  display: flex;
  align-items: center;
  gap: 8px;
  width: 100%;
  margin-bottom: 8px;

  .var-name {
    width: 200px;
    flex-shrink: 0;
  }

  .var-default {
    width: 180px;
    flex-shrink: 0;
  }

  .var-remark {
    flex: 1;
    min-width: 0;
  }
}

.section-title {
  font-weight: 600;
  margin: 12px 0 6px;
}
</style>
