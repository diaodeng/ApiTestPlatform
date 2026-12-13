<template>
  <el-dialog
    v-model="visible"
    :title="$t('ticketMain.storeSync.dialogTitle')"
    width="960px"
    append-to-body
    destroy-on-close
    @open="loadConfig"
  >
    <div class="mb8">
      <el-alert type="info" :closable="false" show-icon>
        {{ $t('ticketMain.storeSync.alertText') }}
      </el-alert>
    </div>

    <div class="mb8">
      <el-button type="primary" icon="Plus" @click="addTarget">{{ $t('ticketMain.storeSync.addTarget') }}</el-button>
    </div>

    <el-empty v-if="!targets.length && !loading" :description="$t('ticketMain.storeSync.emptyTargets')" />

    <el-collapse v-model="expandedNames" v-loading="loading">
      <el-collapse-item v-for="(target, index) in targets" :key="index" :name="index">
        <template #title>
          <span class="target-title">
            <el-tag :type="target.enabled ? 'success' : 'info'" size="small">{{ target.enabled ? $t('ticketMain.common.enabled') : $t('ticketMain.common.disabled') }}</el-tag>
            <b>{{ target.name || $t('ticketMain.storeSync.targetNameFallback', { n: index + 1 }) }}</b>
            <el-tag size="small" type="warning">{{ target.environment }}</el-tag>
            <el-tag size="small">{{ target.sourceCode }}</el-tag>
          </span>
        </template>

        <el-form label-width="110px" class="target-form">
          <el-row :gutter="12">
            <el-col :span="8">
              <el-form-item :label="$t('ticketMain.storeSync.fieldName')" required>
                <el-input v-model="target.name" :placeholder="$t('ticketMain.storeSync.placeholderName')" maxlength="64" />
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item :label="$t('ticketMain.storeSync.fieldSource')" required>
                <el-select v-model="target.sourceCode" :placeholder="$t('ticketMain.storeSync.placeholderSource')" style="width: 100%">
                  <el-option v-for="s in sourceOptions" :key="s.code" :label="`${s.name} (${s.code})`" :value="s.code" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item :label="$t('ticketMain.storeSync.fieldEnvironment')" required>
                <el-select v-model="target.environment" :placeholder="$t('ticketMain.storeSync.placeholderEnvironment')" style="width: 100%">
                  <el-option v-for="env in environmentOptions" :key="env.key" :label="env.label" :value="env.key" />
                </el-select>
              </el-form-item>
            </el-col>
          </el-row>

          <el-form-item :label="$t('ticketMain.storeSync.fieldSql')" required>
            <el-input
              v-model="target.sql"
              type="textarea"
              :rows="5"
              placeholder="SELECT vender_id, store_id, store_code, store_name FROM dim_dm.dim_store WHERE store_life_status IN (0,1,2,3) AND vender_id IN (59108, 11)"
            />
            <div class="form-tip">{{ $t('ticketMain.storeSync.sqlTip') }}</div>
          </el-form-item>

          <el-form-item label=" ">
            <el-button :loading="target._previewing" @click="previewTarget(target)">
              {{ $t('ticketMain.storeSync.testQuery') }}
            </el-button>
            <span v-if="target._previewMessage" :class="['preview-msg', target._previewOk ? 'ok' : 'err']">
              {{ target._previewMessage }}
            </span>
          </el-form-item>

          <el-form-item v-if="target._previewColumns && target._previewColumns.length" :label="$t('ticketMain.storeSync.sampleColumns')">
            <div class="preview-box">
              <div class="preview-columns">
                <el-tag v-for="col in target._previewColumns" :key="col" size="small" class="preview-col">{{ col }}</el-tag>
              </div>
              <el-table :data="target._previewRows" size="small" max-height="160" border>
                <el-table-column v-for="col in target._previewColumns" :key="col" :prop="col" :label="col" min-width="120" show-overflow-tooltip />
              </el-table>
            </div>
          </el-form-item>

          <el-form-item :label="$t('ticketMain.storeSync.fieldColumnMapping')" required>
            <div class="mapping-list">
              <div v-for="(mapping, mIndex) in target._mappings" :key="mIndex" class="mapping-row">
                <el-input v-model="mapping.column" :placeholder="$t('ticketMain.storeSync.placeholderColumn')" style="width: 220px" />
                <span class="mapping-arrow">→</span>
                <el-select v-model="mapping.field" :placeholder="$t('ticketMain.storeSync.placeholderField')" style="width: 200px">
                  <el-option v-for="f in mappableFields" :key="f.value" :label="f.label" :value="f.value" />
                </el-select>
                <el-button type="danger" plain icon="Delete" circle size="small" @click="target._mappings.splice(mIndex, 1)" />
              </div>
              <el-button type="primary" plain icon="Plus" size="small" @click="addMapping(target)">{{ $t('ticketMain.storeSync.addMapping') }}</el-button>
              <div class="form-tip">{{ $t('ticketMain.storeSync.mappingTip') }}</div>
            </div>
          </el-form-item>

          <el-row :gutter="12">
            <el-col :span="6">
              <el-form-item :label="$t('ticketMain.storeSync.fieldMaxRows')">
                <el-input-number v-model="target.maxRows" :min="100" :max="10000" :step="1000" style="width: 100%" />
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item :label="$t('ticketMain.storeSync.fieldTimeout')">
                <el-input-number v-model="target.timeoutSeconds" :min="30" :max="600" :step="60" style="width: 100%" />
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item :label="$t('ticketMain.storeSync.fieldEngine')">
                <el-select v-model="target.engine" style="width: 100%">
                  <el-option :label="$t('ticketMain.storeSync.engineKyuubi')" value="kyuubi" />
                  <el-option label="starrocks" value="starrocks" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item :label="$t('ticketMain.common.enabled')">
                <el-switch v-model="target.enabled" />
              </el-form-item>
            </el-col>
          </el-row>

          <el-form-item :label="$t('ticketMain.storeSync.fieldRemoveMissing')">
            <div>
              <el-switch v-model="target.removeMissing" />
              <span class="form-tip" style="margin-left: 8px">
                {{ $t('ticketMain.storeSync.removeMissingTip') }}
              </span>
            </div>
          </el-form-item>

          <el-form-item :label="$t('ticketMain.index.remark')">
            <el-input v-model="target.remark" maxlength="256" :placeholder="$t('ticketMain.storeSync.placeholderRemark')" />
          </el-form-item>

          <el-form-item label=" ">
            <el-button type="danger" plain icon="Delete" @click="removeTarget(index)">{{ $t('ticketMain.storeSync.removeTarget') }}</el-button>
          </el-form-item>
        </el-form>
      </el-collapse-item>
    </el-collapse>

    <template #footer>
      <el-button @click="visible = false">{{ $t('ticketMain.common.cancel') }}</el-button>
      <el-button type="primary" :loading="saving" @click="saveConfig">{{ $t('ticketMain.storeSync.saveConfig') }}</el-button>
    </template>
  </el-dialog>
</template>

<script setup name="StoreSyncConfigDialog">
import { ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { useI18n } from 'vue-i18n'
import { getStoreSyncConfig, saveStoreSyncConfig, previewStoreSyncConfig } from '@/api/ticket/ticket'
import { listUnidataSources } from '@/api/unidata'

const { t } = useI18n()

const props = defineProps({
  // 环境分组选项（只到分组级，与门店存储一致），形如 [{key, label}]
  environmentOptions: {
    type: Array,
    default: () => [],
  },
})

const emit = defineEmits(['saved'])

const visible = defineModel({ type: Boolean, default: false })
const loading = ref(false)
const saving = ref(false)
const targets = ref([])
const expandedNames = ref([])
const sourceOptions = ref([])

// 列映射允许的门店字段白名单（与后端 STORE_SYNC_MAPPABLE_FIELDS 一致）；
// label 展示文案走 i18n（ticketMain.storeSync.fieldMap.*），value 是逻辑字段名保持原样
const mappableFields = [
  { value: 'org_no', label: t('ticketMain.storeSync.fieldMap.orgNo') },
  { value: 'sap_org_no', label: t('ticketMain.storeSync.fieldMap.sapOrgNo') },
  { value: 'org_name', label: t('ticketMain.storeSync.fieldMap.orgName') },
  { value: 'vender_no', label: t('ticketMain.storeSync.fieldMap.venderNo') },
  { value: 'group_no', label: t('ticketMain.storeSync.fieldMap.groupNo') },
  { value: 'region_no', label: t('ticketMain.storeSync.fieldMap.regionNo') },
  { value: 'platform_no', label: t('ticketMain.storeSync.fieldMap.platformNo') },
  { value: 'parent_org_no', label: t('ticketMain.storeSync.fieldMap.parentOrgNo') },
  { value: 'perm_node_id', label: t('ticketMain.storeSync.fieldMap.permNodeId') },
  { value: 'org_type', label: t('ticketMain.storeSync.fieldMap.orgType') },
  { value: 'company_no', label: t('ticketMain.storeSync.fieldMap.companyNo') },
  { value: 'city_no', label: t('ticketMain.storeSync.fieldMap.cityNo') },
  { value: 'biz_type_no', label: t('ticketMain.storeSync.fieldMap.bizTypeNo') },
  { value: 'status', label: t('ticketMain.storeSync.fieldMap.status') },
  { value: 'created', label: t('ticketMain.storeSync.fieldMap.created') },
  { value: 'modifid', label: t('ticketMain.storeSync.fieldMap.modifid') },
  { value: 'open_date', label: t('ticketMain.storeSync.fieldMap.openDate') },
  { value: 'language_desc', label: t('ticketMain.storeSync.fieldMap.languageDesc') },
]

function createDefaultTarget() {
  return {
    name: '',
    sourceCode: '',
    environment: '',
    sql: '',
    columnMapping: {},
    maxRows: 10000,
    timeoutSeconds: 600,
    engine: 'kyuubi',
    removeMissing: false,
    enabled: true,
    remark: '',
    // 前端辅助字段（不提交后端）：映射行数组与预览状态
    _mappings: [],
    _previewColumns: [],
    _previewRows: [],
    _previewMessage: '',
    _previewOk: false,
    _previewing: false,
  }
}

function addTarget() {
  targets.value.push(createDefaultTarget())
  expandedNames.value.push(targets.value.length - 1)
}

function removeTarget(index) {
  targets.value.splice(index, 1)
}

function addMapping(target) {
  target._mappings.push({ column: '', field: '' })
}

// 配置回显时把 columnMapping 对象展开为映射行数组；保存时反向合并
function hydrateTargets(rawTargets) {
  targets.value = (rawTargets || []).map(raw => {
    const target = { ...createDefaultTarget(), ...raw }
    target._mappings = Object.entries(raw.columnMapping || {}).map(([column, field]) => ({ column, field }))
    return target
  })
  expandedNames.value = targets.value.map((_, index) => index)
}

function collectPayload() {
  return {
    targets: targets.value.map(target => {
      const mapping = {}
      target._mappings.forEach(row => {
        const column = String(row.column || '').trim()
        const field = String(row.field || '').trim()
        if (column && field) {
          mapping[column] = field
        }
      })
      return {
        name: String(target.name || '').trim(),
        sourceCode: String(target.sourceCode || '').trim(),
        environment: String(target.environment || '').trim(),
        sql: String(target.sql || '').trim(),
        columnMapping: mapping,
        maxRows: target.maxRows,
        timeoutSeconds: target.timeoutSeconds,
        engine: String(target.engine || '').trim(),
        removeMissing: !!target.removeMissing,
        enabled: !!target.enabled,
        remark: String(target.remark || '').trim(),
      }
    }),
  }
}

async function loadConfig() {
  loading.value = true
  try {
    const [configRes, sourceRes] = await Promise.all([getStoreSyncConfig(), listUnidataSources()])
    hydrateTargets(configRes.data?.targets || [])
    sourceOptions.value = sourceRes.data || []
  } catch (e) {
    console.error(e)
  } finally {
    loading.value = false
  }
}

async function previewTarget(target) {
  if (!target.sourceCode) {
    ElMessage.warning(t('ticketMain.storeSync.msgSelectSource'))
    return
  }
  if (!String(target.sql || '').trim()) {
    ElMessage.warning(t('ticketMain.storeSync.msgFillSql'))
    return
  }
  target._previewing = true
  try {
    const response = await previewStoreSyncConfig({
      sourceCode: target.sourceCode,
      sql: target.sql,
      engine: target.engine,
    })
    const data = response.data || {}
    target._previewColumns = data.columns || []
    target._previewRows = data.rows || []
    target._previewOk = true
    target._previewMessage = t('ticketMain.storeSync.previewSuccess', { columns: target._previewColumns.length, ms: data.elapsedMs ?? '-' })
  } catch (e) {
    target._previewColumns = []
    target._previewRows = []
    target._previewOk = false
    target._previewMessage = t('ticketMain.storeSync.previewFailed', { reason: e?.message || t('ticketMain.common.unknown') })
  } finally {
    target._previewing = false
  }
}

async function saveConfig() {
  saving.value = true
  try {
    const response = await saveStoreSyncConfig(collectPayload())
    const result = response.data || {}
    const summary = t('ticketMain.storeSync.saveSummary', { total: result.total ?? 0, enabled: result.enabledCount ?? 0 })
    const warnings = Array.isArray(result.warnings) && result.warnings.length ? result.warnings : []
    ElMessage.success(warnings.length ? `${t('ticketMain.storeSync.saveSuccessPrefix')}：${summary}；${warnings.join('；')}` : `${t('ticketMain.storeSync.saveSuccessPrefix')}：${summary}`)
    visible.value = false
    emit('saved')
  } catch (e) {
    console.error(e)
  } finally {
    saving.value = false
  }
}

watch(visible, value => {
  if (value) {
    loadConfig()
  }
})
</script>

<style scoped>
.target-title {
  display: inline-flex;
  align-items: center;
  gap: 8px;
}
.target-form {
  margin-top: 8px;
}
.mapping-list {
  width: 100%;
}
.mapping-row {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 8px;
}
.mapping-arrow {
  color: #909399;
}
.preview-box {
  width: 100%;
}
.preview-columns {
  margin-bottom: 8px;
  display: flex;
  flex-wrap: wrap;
  gap: 4px;
}
.preview-col {
  font-family: monospace;
}
.preview-msg {
  margin-left: 8px;
  font-size: 12px;
}
.preview-msg.ok {
  color: #67c23a;
}
.preview-msg.err {
  color: #f56c6c;
}
.form-tip {
  color: #909399;
  font-size: 12px;
  line-height: 1.5;
}
.mb8 {
  margin-bottom: 8px;
}
</style>
