<template>
  <el-dialog
    v-model="visible"
    title="门店大数据同步配置"
    width="960px"
    append-to-body
    destroy-on-close
    @open="loadConfig"
  >
    <div class="mb8">
      <el-alert type="info" :closable="false" show-icon>
        每条链路从大数据平台拉取门店维表并按"环境+商户+机构+SAP机构"合并进本地门店配置；
        超过单批行数会自动分页拉取。SQL 只需写基础查询，不要带分页。
      </el-alert>
    </div>

    <div class="mb8">
      <el-button type="primary" icon="Plus" @click="addTarget">新增链路</el-button>
    </div>

    <el-empty v-if="!targets.length && !loading" description="暂无同步链路，点击「新增链路」创建" />

    <el-collapse v-model="expandedNames" v-loading="loading">
      <el-collapse-item v-for="(target, index) in targets" :key="index" :name="index">
        <template #title>
          <span class="target-title">
            <el-tag :type="target.enabled ? 'success' : 'info'" size="small">{{ target.enabled ? '启用' : '停用' }}</el-tag>
            <b>{{ target.name || `链路 ${index + 1}` }}</b>
            <el-tag size="small" type="warning">{{ target.environment }}</el-tag>
            <el-tag size="small">{{ target.sourceCode }}</el-tag>
          </span>
        </template>

        <el-form label-width="110px" class="target-form">
          <el-row :gutter="12">
            <el-col :span="8">
              <el-form-item label="链路名称" required>
                <el-input v-model="target.name" placeholder="如：UAT-stable库" maxlength="64" />
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="数据源" required>
                <el-select v-model="target.sourceCode" placeholder="选择大数据数据源" style="width: 100%">
                  <el-option v-for="s in sourceOptions" :key="s.code" :label="`${s.name} (${s.code})`" :value="s.code" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="8">
              <el-form-item label="环境分组" required>
                <el-select v-model="target.environment" placeholder="同步到哪个环境" style="width: 100%">
                  <el-option v-for="env in environmentOptions" :key="env.key" :label="env.label" :value="env.key" />
                </el-select>
              </el-form-item>
            </el-col>
          </el-row>

          <el-form-item label="查询 SQL" required>
            <el-input
              v-model="target.sql"
              type="textarea"
              :rows="5"
              placeholder="SELECT vender_id, store_id, store_code, store_name FROM dim_dm.dim_store WHERE store_life_status IN (0,1,2,3) AND vender_id IN (59108, 11)"
            />
            <div class="form-tip">只写基础查询；按商家限制范围请用 vender_id IN (...)；不要写分页，系统自动分批。</div>
          </el-form-item>

          <el-form-item label=" ">
            <el-button :loading="target._previewing" @click="previewTarget(target)">
              测试查询
            </el-button>
            <span v-if="target._previewMessage" :class="['preview-msg', target._previewOk ? 'ok' : 'err']">
              {{ target._previewMessage }}
            </span>
          </el-form-item>

          <el-form-item v-if="target._previewColumns && target._previewColumns.length" label="样本列">
            <div class="preview-box">
              <div class="preview-columns">
                <el-tag v-for="col in target._previewColumns" :key="col" size="small" class="preview-col">{{ col }}</el-tag>
              </div>
              <el-table :data="target._previewRows" size="small" max-height="160" border>
                <el-table-column v-for="col in target._previewColumns" :key="col" :prop="col" :label="col" min-width="120" show-overflow-tooltip />
              </el-table>
            </div>
          </el-form-item>

          <el-form-item label="列映射" required>
            <div class="mapping-list">
              <div v-for="(mapping, mIndex) in target._mappings" :key="mIndex" class="mapping-row">
                <el-input v-model="mapping.column" placeholder="SQL 列名，如 store_id" style="width: 220px" />
                <span class="mapping-arrow">→</span>
                <el-select v-model="mapping.field" placeholder="门店字段" style="width: 200px">
                  <el-option v-for="f in mappableFields" :key="f.value" :label="f.label" :value="f.value" />
                </el-select>
                <el-button type="danger" plain icon="Delete" circle size="small" @click="target._mappings.splice(mIndex, 1)" />
              </div>
              <el-button type="primary" plain icon="Plus" size="small" @click="addMapping(target)">添加映射</el-button>
              <div class="form-tip">至少映射 org_no（机构编号）或 sap_org_no（SAP机构编码）之一；门店名称请映射 store_name（英文列）。</div>
            </div>
          </el-form-item>

          <el-row :gutter="12">
            <el-col :span="6">
              <el-form-item label="每批行数">
                <el-input-number v-model="target.maxRows" :min="100" :max="10000" :step="1000" style="width: 100%" />
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item label="查询超时(秒)">
                <el-input-number v-model="target.timeoutSeconds" :min="30" :max="600" :step="60" style="width: 100%" />
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item label="引擎">
                <el-select v-model="target.engine" style="width: 100%">
                  <el-option label="kyuubi（默认）" value="kyuubi" />
                  <el-option label="starrocks" value="starrocks" />
                </el-select>
              </el-form-item>
            </el-col>
            <el-col :span="6">
              <el-form-item label="启用">
                <el-switch v-model="target.enabled" />
              </el-form-item>
            </el-col>
          </el-row>

          <el-form-item label="缺失行清理">
            <div>
              <el-switch v-model="target.removeMissing" />
              <span class="form-tip" style="margin-left: 8px">
                开启后，大数据中已消失的门店会被<b>物理删除</b>；默认关闭仅记录日志，防止数据口径波动误删在用门店。
              </span>
            </div>
          </el-form-item>

          <el-form-item label="备注">
            <el-input v-model="target.remark" maxlength="256" placeholder="如：stable库 59108/11/8 等商家" />
          </el-form-item>

          <el-form-item label=" ">
            <el-button type="danger" plain icon="Delete" @click="removeTarget(index)">删除此链路</el-button>
          </el-form-item>
        </el-form>
      </el-collapse-item>
    </el-collapse>

    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" :loading="saving" @click="saveConfig">保存配置</el-button>
    </template>
  </el-dialog>
</template>

<script setup name="StoreSyncConfigDialog">
import { ref, watch } from 'vue'
import { ElMessage } from 'element-plus'
import { getStoreSyncConfig, saveStoreSyncConfig, previewStoreSyncConfig } from '@/api/ticket/ticket'
import { listUnidataSources } from '@/api/unidata'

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

// 列映射允许的门店字段白名单（与后端 STORE_SYNC_MAPPABLE_FIELDS 一致）
const mappableFields = [
  { value: 'org_no', label: 'org_no（机构编号）' },
  { value: 'sap_org_no', label: 'sap_org_no（SAP机构编码）' },
  { value: 'org_name', label: 'org_name（机构名称）' },
  { value: 'vender_no', label: 'vender_no（商户编号）' },
  { value: 'group_no', label: 'group_no（集团编号）' },
  { value: 'region_no', label: 'region_no（区域编号）' },
  { value: 'platform_no', label: 'platform_no（会员渠道编号）' },
  { value: 'parent_org_no', label: 'parent_org_no（上级机构编号）' },
  { value: 'perm_node_id', label: 'perm_node_id（权限树节点ID）' },
  { value: 'org_type', label: 'org_type（机构类型）' },
  { value: 'company_no', label: 'company_no（所属公司代码）' },
  { value: 'city_no', label: 'city_no（城市编号）' },
  { value: 'biz_type_no', label: 'biz_type_no（业态编号）' },
  { value: 'status', label: 'status（状态）' },
  { value: 'created', label: 'created（创建时间）' },
  { value: 'modifid', label: 'modifid（修改时间）' },
  { value: 'open_date', label: 'open_date（开业日期）' },
  { value: 'language_desc', label: 'language_desc（默认语言）' },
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
    ElMessage.warning('请先选择数据源')
    return
  }
  if (!String(target.sql || '').trim()) {
    ElMessage.warning('请先填写查询 SQL')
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
    target._previewMessage = `查询成功：${target._previewColumns.length} 列，耗时 ${data.elapsedMs ?? '-'}ms`
  } catch (e) {
    target._previewColumns = []
    target._previewRows = []
    target._previewOk = false
    target._previewMessage = `查询失败：${e?.message || '未知错误'}`
  } finally {
    target._previewing = false
  }
}

async function saveConfig() {
  saving.value = true
  try {
    const response = await saveStoreSyncConfig(collectPayload())
    const result = response.data || {}
    const summary = `共 ${result.total ?? 0} 条链路，启用 ${result.enabledCount ?? 0} 条`
    const warnings = Array.isArray(result.warnings) && result.warnings.length ? result.warnings : []
    ElMessage.success(warnings.length ? `保存成功：${summary}；${warnings.join('；')}` : `保存成功：${summary}`)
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
