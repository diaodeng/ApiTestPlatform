<template>
  <div class="app-container">
    <el-card shadow="never" class="mb8">
      <el-form :inline="true" :model="query" @submit.prevent>
        <el-form-item :label="$t('hrmViews.fragment.category')">
          <el-select v-model="query.category" clearable filterable allow-create :placeholder="$t('hrmViews.fragment.allCategories')" style="width: 160px">
            <el-option v-for="item in categoryOptions" :key="item" :label="item" :value="item" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('hrmViews.common.status')">
          <el-select v-model="query.status" clearable :placeholder="$t('hrmViews.commonPrompt.allStatus')" style="width: 130px">
            <el-option :label="$t('hrmViews.common.enabled')" value="ACTIVE" />
            <el-option :label="$t('hrmViews.common.disabled')" value="DISABLED" />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('hrmViews.commonPrompt.keyword')">
          <el-input v-model="query.keyword" clearable :placeholder="$t('hrmViews.fragment.namePlaceholder')" style="width: 200px" @keyup.enter="loadFragments" />
        </el-form-item>
        <el-form-item>
          <el-button type="primary" icon="Search" @click="loadFragments">{{ $t('hrmViews.common.search') }}</el-button>
          <el-button icon="Refresh" @click="resetQuery">{{ $t('hrmViews.common.reset') }}</el-button>
          <el-button
            v-hasPermi="['configuration_task:fragment:add']"
            type="success"
            icon="Plus"
            @click="openEditDialog(null)"
          >{{ $t('hrmViews.fragment.add') }}</el-button>
        </el-form-item>
      </el-form>
      <el-alert
        type="info"
        :closable="false"
        :title="$t('hrmViews.fragment.introTip')"
      />
    </el-card>

    <el-card shadow="never">
      <el-table v-loading="loading" :data="fragments" border stripe>
        <el-table-column :label="$t('hrmViews.fragment.name')" prop="fragmentName" min-width="160" show-overflow-tooltip />
        <el-table-column :label="$t('hrmViews.fragment.category')" width="110">
          <template #default="{ row }">
            <el-tag v-if="row.category" type="info" size="small">{{ row.category }}</el-tag>
            <span v-else class="text-muted">-</span>
          </template>
        </el-table-column>
        <el-table-column :label="$t('hrmViews.runDetail.mode')" width="120">
          <template #default="{ row }">
            <el-tag :type="modeTagType(row.mode)" size="small">{{ modeLabel(row.mode) }}</el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="$t('hrmViews.fragment.stepCount')" width="80">
          <template #default="{ row }">{{ (row.steps || []).length }}</template>
        </el-table-column>
        <el-table-column :label="$t('hrmViews.task.businessVariables')" min-width="140">
          <template #default="{ row }">
            <template v-if="Object.keys(row.variables || {}).length">
              <el-tag
                v-for="(spec, name) in row.variables"
                :key="name"
                size="small"
                class="var-tag"
                :title="`${name}（${$t('hrmViews.fragment.defaultLabel')}：${spec.default || $t('hrmViews.fragment.empty')}）${spec.remark ? ' ' + spec.remark : ''}`"
              >{{ "$" + "{" + name + "}" }}</el-tag>
            </template>
            <span v-else class="text-muted">{{ $t('hrmViews.fragment.none') }}</span>
          </template>
        </el-table-column>
        <el-table-column :label="$t('hrmViews.fragment.referenceCount')" prop="referenceCount" width="80" />
        <el-table-column :label="$t('hrmViews.runRecord.version')" prop="revision" width="70" />
        <el-table-column :label="$t('hrmViews.common.status')" width="90">
          <template #default="{ row }">
            <el-tag :type="row.status === 'ACTIVE' ? 'success' : 'danger'" size="small">
              {{ row.status === 'ACTIVE' ? $t('hrmViews.common.enabled') : $t('hrmViews.common.disabled') }}
            </el-tag>
          </template>
        </el-table-column>
        <el-table-column :label="$t('hrmViews.common.description')" prop="description" min-width="140" show-overflow-tooltip />
        <el-table-column :label="$t('hrmViews.common.updateTime')" prop="updateTime" width="160" />
        <el-table-column :label="$t('hrmViews.common.operate')" width="230" fixed="right">
          <template #default="{ row }">
            <el-button link type="primary" icon="View" @click="openDetail(row)">{{ $t('hrmViews.common.detail') }}</el-button>
            <el-button
              v-hasPermi="['configuration_task:fragment:edit']"
              link
              type="primary"
              icon="Edit"
              @click="openEditDialog(row)"
            >{{ $t('hrmViews.common.edit') }}</el-button>
            <el-button
              v-hasPermi="['configuration_task:fragment:edit']"
              link
              :type="row.status === 'ACTIVE' ? 'warning' : 'success'"
              @click="toggleStatus(row)"
            >{{ row.status === 'ACTIVE' ? $t('hrmViews.common.disabled') : $t('hrmViews.common.enabled') }}</el-button>
            <el-button
              v-hasPermi="['configuration_task:fragment:delete']"
              link
              type="danger"
              icon="Delete"
              @click="handleDelete(row)"
            >{{ $t('hrmViews.common.delete') }}</el-button>
          </template>
        </el-table-column>
      </el-table>
    </el-card>

    <!-- 编辑/新建片段对话框：步骤用 JSON 编辑（与版本步骤同构，通常从沉淀创建，手工新建较少） -->
    <el-dialog v-model="editVisible" :title="editForm.fragmentId ? $t('hrmViews.fragment.editTitle') : $t('hrmViews.fragment.addTitle')" width="680px" :close-on-click-modal="false" append-to-body>
      <el-form label-width="100px">
        <el-form-item :label="$t('hrmViews.fragment.name')" required>
          <el-input v-model="editForm.fragmentName" maxlength="128" :placeholder="$t('hrmViews.fragment.namePlaceholderLong')" />
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.fragment.category')">
              <el-select v-model="editForm.category" clearable filterable allow-create :placeholder="$t('hrmViews.fragment.categoryPlaceholder')" style="width: 100%">
                <el-option v-for="item in categoryOptions" :key="item" :label="item" :value="item" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('hrmViews.fragment.suggestedMode')">
              <el-select v-model="editForm.mode" style="width: 100%">
                <el-option v-for="item in modeOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item :label="$t('hrmViews.fragment.usage')">
          <el-input v-model="editForm.description" maxlength="500" :placeholder="$t('hrmViews.fragment.usagePlaceholder')" />
        </el-form-item>
        <el-form-item :label="$t('hrmViews.fragment.stepsJson')">
          <el-input
            v-model="editForm.stepsText"
            type="textarea"
            :rows="10"
            :placeholder="$t('hrmViews.fragment.stepsJsonPlaceholder')"
          />
          <div class="form-hint">{{ $t('hrmViews.fragment.stepsJsonHint') }}</div>
        </el-form-item>
        <el-form-item :label="$t('hrmViews.fragment.variableDeclaration')">
          <div v-for="(rowItem, index) in editForm.variableRows" :key="index" class="variable-row">
            <el-input v-model="rowItem.name" :placeholder="$t('hrmViews.fragment.varNamePlaceholder')" class="var-name" />
            <el-input v-model="rowItem.defaultValue" :placeholder="$t('hrmViews.fragment.varDefaultPlaceholder')" class="var-default" />
            <el-input v-model="rowItem.remark" :placeholder="$t('hrmViews.fragment.varRemarkPlaceholder')" class="var-remark" />
            <el-button icon="Delete" circle text type="danger" @click="editForm.variableRows.splice(index, 1)" />
          </div>
          <el-button icon="Plus" text type="primary" @click="addVariableRow">{{ $t('hrmViews.fragment.addVariable') }}</el-button>
        </el-form-item>
      </el-form>
      <template #footer>
        <el-button @click="editVisible = false">{{ $t('hrmViews.common.cancel') }}</el-button>
        <el-button type="primary" :loading="saving" @click="saveFragment">{{ $t('hrmViews.common.save') }}</el-button>
      </template>
    </el-dialog>

    <!-- 片段详情：步骤列表 + 引用位置 -->
    <el-dialog v-model="detailVisible" :title="$t('hrmViews.fragment.detailTitle')" width="760px" append-to-body>
      <template v-if="detailRow">
        <el-descriptions :column="2" border size="small" class="mb8">
          <el-descriptions-item :label="$t('hrmViews.fragment.name')">{{ detailRow.fragmentName }}</el-descriptions-item>
          <el-descriptions-item :label="$t('hrmViews.fragment.category')">{{ detailRow.category || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('hrmViews.fragment.suggestedMode')">{{ modeLabel(detailRow.mode) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('hrmViews.common.status')">
            <el-tag :type="detailRow.status === 'ACTIVE' ? 'success' : 'danger'" size="small">
              {{ detailRow.status === 'ACTIVE' ? $t('hrmViews.common.enabled') : $t('hrmViews.common.disabled') }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('hrmViews.fragment.revision')">{{ detailRow.revision }}</el-descriptions-item>
          <el-descriptions-item :label="$t('hrmViews.fragment.referenceCount')">{{ detailRow.referenceCount }}</el-descriptions-item>
          <el-descriptions-item :label="$t('hrmViews.fragment.usage')" :span="2">{{ detailRow.description || '-' }}</el-descriptions-item>
        </el-descriptions>
        <div class="section-title">{{ $t('hrmViews.fragment.stepsTitle', { count: (detailRow.steps || []).length }) }}</div>
        <el-table :data="detailRow.steps || []" border size="small" max-height="260">
          <el-table-column :label="$t('hrmViews.recordingAction.step')" prop="stepName" min-width="140" show-overflow-tooltip />
          <el-table-column :label="$t('hrmViews.runDetail.action')" prop="actionType" width="140" />
          <el-table-column :label="$t('hrmViews.fragment.locator')" min-width="180" show-overflow-tooltip>
            <template #default="{ row }">{{ locatorSummary(row) }}</template>
          </el-table-column>
        </el-table>
        <div class="section-title">{{ $t('hrmViews.fragment.referencesTitle', { count: (detailRow.references || []).length }) }}</div>
        <el-table :data="detailRow.references || []" border size="small" max-height="200">
          <el-table-column :label="$t('hrmViews.fragment.versionId')" prop="versionId" width="200" show-overflow-tooltip />
          <el-table-column :label="$t('hrmViews.runDetail.stage')" prop="stageName" min-width="120" />
          <el-table-column :label="$t('hrmViews.runDetail.mode')" width="110">
            <template #default="{ row }">{{ modeLabel(row.mode) }}</template>
          </el-table-column>
          <el-table-column :label="$t('hrmViews.fragment.syncStatus')" width="110">
            <template #default="{ row }">
              <el-tag :type="row.outdated ? 'warning' : 'success'" size="small">
                {{ row.outdated ? $t('hrmViews.fragment.outdated') : $t('hrmViews.fragment.upToDate') }}
              </el-tag>
            </template>
          </el-table-column>
        </el-table>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="ConfigurationTaskFragment">
import { computed, onMounted, reactive, ref } from 'vue'
import { ElMessage, ElMessageBox } from 'element-plus'
import { useI18n } from 'vue-i18n'
import {
  listStepFragments,
  getStepFragment,
  addStepFragment,
  updateStepFragment,
  deleteStepFragment,
  listStepFragmentCategories
} from '@/api/hrm/configuration_task'

const { t } = useI18n()

// 模式展示 label 动态取当前语言翻译
function modeLabel(mode) {
  const labels = {
    READ: t('hrmViews.fragment.modeRead'),
    PREPARE_WRITE: t('hrmViews.fragment.modePrepareWrite'),
    WRITE: t('hrmViews.fragment.modeWrite'),
    VERIFY: t('hrmViews.fragment.modeVerify')
  }
  return labels[mode] || mode
}

const modeOptions = computed(() =>
  ['READ', 'PREPARE_WRITE', 'WRITE', 'VERIFY'].map((value) => ({ value, label: modeLabel(value) }))
)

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
    ElMessage.error(e.message || t('hrmViews.fragment.loadFailed'))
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
    ElMessage.warning(t('hrmViews.fragment.nameRequired'))
    return
  }
  let steps
  try {
    steps = JSON.parse(editForm.stepsText || '[]')
  } catch {
    ElMessage.warning(t('hrmViews.fragment.stepsInvalidJson'))
    return
  }
  if (!Array.isArray(steps) || !steps.length) {
    ElMessage.warning(t('hrmViews.fragment.stepsEmpty'))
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
      ElMessage.success(t('hrmViews.fragment.updateSuccess'))
    } else {
      await addStepFragment(payload)
      ElMessage.success(t('hrmViews.fragment.createSuccess'))
    }
    editVisible.value = false
    loadFragments()
    loadCategories()
  } catch (e) {
    ElMessage.error(e.message || t('hrmViews.common.saveFailed'))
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
    ElMessage.error(e.message || t('hrmViews.fragment.loadDetailFailed'))
  }
}

// ---------- 状态/删除 ----------

async function toggleStatus(row) {
  const target = row.status === 'ACTIVE' ? 'DISABLED' : 'ACTIVE'
  const tip = target === 'DISABLED'
    ? t('hrmViews.fragment.disableConfirm', { name: row.fragmentName })
    : t('hrmViews.fragment.enableConfirm', { name: row.fragmentName })
  try {
    await ElMessageBox.confirm(tip, t('hrmViews.fragment.statusTitle'), { type: 'warning' })
  } catch {
    return
  }
  try {
    await updateStepFragment(row.fragmentId, { status: target })
    ElMessage.success(target === 'DISABLED' ? t('hrmViews.fragment.disabledMsg') : t('hrmViews.fragment.enabledMsg'))
    loadFragments()
  } catch (e) {
    ElMessage.error(e.message || t('hrmViews.agent.operateFailed', { error: e.message || e }))
  }
}

async function handleDelete(row) {
  try {
    await ElMessageBox.confirm(
      t('hrmViews.fragment.deleteConfirm', { name: row.fragmentName }),
      t('hrmViews.fragment.deleteTitle'),
      { type: 'warning' }
    )
  } catch {
    return
  }
  try {
    await deleteStepFragment(row.fragmentId)
    ElMessage.success(t('hrmViews.fragment.deleteSuccess'))
    loadFragments()
  } catch (e) {
    ElMessage.error(e.message || t('hrmViews.common.deleteFailed'))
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
