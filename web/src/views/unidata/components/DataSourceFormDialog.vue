<template>
  <el-dialog
    v-model="visible"
    :title="isEdit ? '编辑数据源' : '新增数据源'"
    width="min(640px, 92vw)"
    :close-on-click-modal="false"
    @closed="resetForm"
  >
    <el-form ref="formRef" :model="form" :rules="rules" label-width="110px">
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item label="数据源类型" prop="sourceType">
            <el-select v-model="form.sourceType" style="width: 100%" :disabled="typeLocked" @change="onTypeChange">
              <el-option v-for="item in typeOptions" :key="item.value" :label="item.label" :value="item.value" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item label="状态" prop="enabled">
            <el-switch v-model="form.enabled" active-text="启用" inactive-text="停用" />
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="12">
        <el-col :span="12">
          <el-form-item label="数据源编码" prop="sourceCode">
            <el-input v-model="form.sourceCode" placeholder="唯一编码，如 uat / local_mysql" maxlength="32" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item label="显示名称" prop="sourceName">
            <el-input v-model="form.sourceName" placeholder="如 UAT 大数据 / 本地 MySQL" maxlength="64" />
          </el-form-item>
        </el-col>
      </el-row>

      <!-- Unidata 网关 / 执行节点类型：网关地址 / 工作台 / 凭证绑定（默认引擎仅服务端直连的 unidata 类型） -->
      <template v-if="isGatewayFamilyType">
        <el-form-item label="网关地址" prop="baseUrl">
          <el-input v-model="form.baseUrl" :placeholder="isGridType ? 'https://open-d.rta-os.com' : 'https://uatopen-d.rta-os.com'" maxlength="256" />
        </el-form-item>
        <el-row :gutter="12">
          <el-col :span="isUnidataType ? 12 : 24">
            <el-form-item label="工作台编码" prop="workbenchCode">
              <el-input v-model="form.workbenchCode" placeholder="如 ddw_trade / ddw_order" maxlength="64" />
            </el-form-item>
          </el-col>
          <el-col v-if="isUnidataType" :span="12">
            <el-form-item label="默认引擎" prop="defaultEngine">
              <el-select v-model="form.defaultEngine" clearable style="width: 100%" placeholder="kyuubi / starrocks">
                <el-option label="kyuubi（Spark SQL）" value="kyuubi" />
                <el-option label="starrocks" value="starrocks" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-form-item v-if="isGridType" label="">
          <div class="form-tip form-tip-block" style="margin-left: 0">
            执行节点类型：网关请求由在线的 client_new 客户端在用户电脑上代执行（服务端不直连生产网关），
            连通性以查询页引擎探测为准；大批量导出已支持（每批经在线执行节点代执行，导出期间请保持节点在线）。
          </div>
        </el-form-item>
        <!-- 是否走代理：开启后网关请求由在线 client_new 代执行（服务端不直连该网关）。
             unidata_grid 类型本身即代表走代理，此处仅展示为已开启且不可关闭 -->
        <el-form-item label="走代理">
          <el-switch
            v-model="form.useAgentProxy"
            :disabled="isGridType"
            active-text="是"
            inactive-text="否"
          />
          <div class="form-tip">
            开启后查询请求由**在线 client_new 客户端**在用户电脑上代执行（适用于部署服务器到该网关网络不可达的情况，
            如生产环境）；关闭则由平台服务端直连网关。{{ isGridType ? '执行节点类型固定走代理。' : '' }}
          </div>
        </el-form-item>
        <el-form-item label="凭证绑定" prop="credentialBindingId">
          <el-select v-model="form.credentialBindingId" filterable style="width: 100%" placeholder="选择统一凭证绑定（Authorization 头来源）">
            <el-option
              v-for="item in bindingOptions"
              :key="item.bindingId"
              :label="bindingLabel(item)"
              :title="bindingLabel(item)"
              :value="item.bindingId"
            />
          </el-select>
          <div class="form-tip">凭证明文在「系统管理 → 统一凭证管理」维护，此处仅引用绑定关系</div>
        </el-form-item>
        <!-- AI查询授权：独立于页面查询的显式授权开关。开启后工单AI诊断 Worker 可通过
             MCP query_datastore 工具对该数据源执行只读查询（SQL 只读护栏服务端强制） -->
        <el-form-item label="AI查询">
          <el-switch v-model="form.aiQueryEnabled" active-text="允许" inactive-text="禁止" />
          <div class="form-tip">
            开启后**工单AI分析**（需诊断配置登记该库的 database 资源且数据源编码=dbKey）可通过 AI 自助取证
            对本数据源执行**只读查询**（单条 SELECT，写操作被服务端拒绝）；关闭则 AI 无法查询本库。
          </div>
        </el-form-item>
      </template>

      <!-- DB 直连类型：主机 / 端口 / 库 / 账号密码 -->
      <template v-else>
        <el-row :gutter="12">
          <el-col :span="14">
            <el-form-item label="主机" prop="host">
              <el-input v-model="form.host" placeholder="IP 或主机名（需与部署服务器网络可达）" maxlength="128" />
            </el-form-item>
          </el-col>
          <el-col :span="10">
            <el-form-item label="端口" prop="port">
              <el-input-number v-model="form.port" :min="1" :max="65535" :controls="false" style="width: 100%" placeholder="3306" />
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <!-- Oracle 无字符集配置项，故库名独占整行；其余类型与字符集左右分栏 -->
          <el-col :span="isOracleType ? 24 : 14">
            <el-form-item :label="dbLabel" prop="dbName">
              <el-input v-model="form.dbName" :placeholder="isOracleType ? 'Oracle 服务名，如 orcl' : '默认库（可留空，查询时按库浏览）'" maxlength="128" />
            </el-form-item>
          </el-col>
          <!-- 字符集只对 MySQL 系连接生效（后端仅 mysql 协议分支读取 connectParams.charset），Oracle 下隐藏；
               隐藏只是不展示，form.charset 原值保留，切回 MySQL 系时自动恢复显示，不会被清空 -->
          <el-col v-if="!isOracleType" :span="10">
            <el-form-item label="字符集" prop="charset">
              <el-select v-model="form.charset" clearable style="width: 100%" placeholder="默认 utf8mb4">
                <el-option label="utf8mb4" value="utf8mb4" />
                <el-option label="utf8" value="utf8" />
                <el-option label="gbk" value="gbk" />
              </el-select>
            </el-form-item>
          </el-col>
        </el-row>
        <el-row :gutter="12">
          <el-col :span="12">
            <el-form-item label="用户名" prop="username">
              <el-input v-model="form.username" maxlength="64" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item label="密码" prop="password">
              <el-input
                v-model="form.password"
                type="password"
                show-password
                :placeholder="isEdit ? '留空表示沿用旧密码' : '数据库密码'"
                maxlength="128"
                autocomplete="new-password"
              />
            </el-form-item>
          </el-col>
        </el-row>
        <div class="form-tip form-tip-block">
          连接账号建议使用只读账号；平台侧执行前会做单条只读 SQL 校验（SELECT / WITH / EXPLAIN），密码加密存储且不回显。
        </div>
      </template>

      <el-form-item label="备注" prop="remark">
        <el-input v-model="form.remark" type="textarea" :rows="2" maxlength="256" placeholder="用途、环境说明等" />
      </el-form-item>
    </el-form>
    <template #footer>
      <!-- 测试连接仅对直连类型有意义：网关/执行节点类型连通性由查询页引擎探测覆盖 -->
      <el-button v-if="!isGatewayFamilyType" :loading="testing" @click="onTestConnection">测试连接</el-button>
      <el-button @click="visible = false">取消</el-button>
      <el-button type="primary" :loading="submitting" @click="onSubmit">保存</el-button>
    </template>
  </el-dialog>
</template>

<script setup name="DataSourceFormDialog">
import { computed, reactive, ref } from 'vue'
import { createDatasource, testDatasourceConnection, updateDatasource } from '@/api/unidata'
import { listCredentialBindingOptions } from '@/api/system/credential'

const { proxy } = getCurrentInstance()

const emit = defineEmits(['saved'])

const visible = ref(false)
const isEdit = ref(false)
const submitting = ref(false)
const testing = ref(false)
const formRef = ref()
const bindingOptions = ref([])
/** 编辑已保存的 unidata 数据源时锁定类型，避免编码被其他链路引用后类型漂移 */
const typeLocked = ref(false)

const typeOptions = [
  { value: 'unidata', label: 'Unidata 网关（UAT 大数据）' },
  { value: 'unidata_grid', label: '执行节点（客户端代执行）' },
  { value: 'mysql', label: 'MySQL' },
  { value: 'oracle', label: 'Oracle' },
  { value: 'oceanbase', label: 'OceanBase（MySQL 租户）' },
  { value: 'doris', label: 'Doris' },
]

const defaultForm = () => ({
  datasourceId: '',
  sourceType: 'mysql',
  sourceCode: '',
  sourceName: '',
  baseUrl: '',
  workbenchCode: '',
  credentialBindingId: '',
  defaultEngine: '',
  useAgentProxy: false,
  aiQueryEnabled: false,
  host: '',
  port: 3306,
  dbName: '',
  charset: '',
  username: '',
  password: '',
  enabled: true,
  remark: '',
  /** 表单不展示的扩展连接参数原样保留（如 showSystemDatabases），保存时合并回去避免被覆盖丢失 */
  extraConnectParams: {},
})

const form = reactive(defaultForm())

/** 网关协议家族：unidata（服务端直连网关）与 unidata_grid（执行节点代执行），表单字段同构 */
const isGatewayFamilyType = computed(() => ['unidata', 'unidata_grid'].includes(form.sourceType))
const isUnidataType = computed(() => form.sourceType === 'unidata')
const isGridType = computed(() => form.sourceType === 'unidata_grid')
const isOracleType = computed(() => form.sourceType === 'oracle')
const dbLabel = computed(() => (isOracleType.value ? '服务名' : '默认库'))

/** 与数据源类型无关的固定必填规则 */
const baseRules = {
  sourceCode: [{ required: true, message: '请输入数据源编码', trigger: 'blur' }],
  sourceName: [{ required: true, message: '请输入显示名称', trigger: 'blur' }],
  baseUrl: [{ required: true, message: '请输入 Unidata 网关地址', trigger: 'blur' }],
  workbenchCode: [{ required: true, message: '请输入工作台编码', trigger: 'blur' }],
  credentialBindingId: [{ required: true, message: '请选择统一凭证绑定', trigger: 'change' }],
  host: [{ required: true, message: '请输入数据库主机', trigger: 'blur' }],
  port: [{ required: true, message: '请输入端口', trigger: 'blur' }],
  username: [{ required: true, message: '请输入用户名', trigger: 'blur' }],
}

/**
 * 表单校验规则：仅 Oracle 的服务名（dbName）必填，MySQL 系的默认库可留空（查询时按库浏览）。
 * 注意：ElForm 的 rules 会与 FormItem 的 rules 合并（item 传 [] 无法抵消表单级规则），
 * 因此 dbName 的必填必须在这里按类型动态收敛，不能只在 FormItem 上做判断。
 */
const rules = computed(() => {
  const merged = { ...baseRules }
  if (isOracleType.value) {
    merged.dbName = [{ required: true, message: '请输入 Oracle 服务名', trigger: 'blur' }]
  }
  return merged
})

function onTypeChange() {
  // 切换类型时联动默认端口，减少手输成本；不影响其他已填字段
  // OceanBase 为 MySQL 协议但默认端口是 2881（非 3306），与用户说明中的类型默认端口保持一致；
  // 网关家族（unidata/unidata_grid）无端口字段，不参与端口联动
  if (form.sourceType === 'oracle') form.port = 1521
  else if (form.sourceType === 'doris') form.port = 9030
  else if (form.sourceType === 'oceanbase') form.port = 2881
  else if (!isGatewayFamilyType.value) form.port = 3306
  // 规则随类型变化：清掉库名/服务名上残留的校验结果，避免 MySQL 下仍展示“请输入 Oracle 服务名”
  formRef.value?.clearValidate?.(['dbName'])
  // 新建时从直连类型切到网关家族类型，需要即时拉取凭证绑定下拉（否则绑定列表为空无法选择）
  if (isGatewayFamilyType.value) loadBindingOptions()
}

async function loadBindingOptions() {
  // 仅网关家族类型需要凭证绑定下拉；失败不阻塞表单，只是下拉为空
  if (!isGatewayFamilyType.value) return
  try {
    // businessType 必填：大数据查询场景对应 external_data_query（后端 Literal 校验，漏传会报“参数或数据异常: businessType”）
    const response = await listCredentialBindingOptions('external_data_query')
    bindingOptions.value = response.data || []
  } catch (error) {
    bindingOptions.value = []
    proxy.$modal.msgWarning(error?.message || '凭证绑定列表加载失败，请检查凭证管理配置')
  }
}

/** 绑定下拉文案：绑定名与凭证名相同时不重复拼接（避免过长被截断），完整内容由 title 悬浮展示 */
function bindingLabel(item) {
  const name = item?.bindingName || ''
  const credential = item?.credentialName || ''
  if (!credential || credential === name) return name || `绑定 #${item?.bindingId || ''}`
  return `${name}（${credential}）`
}

function open(record) {
  visible.value = true
  isEdit.value = Boolean(record?.datasourceId)
  // 编辑已保存的网关家族数据源时锁定类型，避免编码被其他链路引用后类型漂移
  typeLocked.value = isEdit.value && ['unidata', 'unidata_grid'].includes(record?.sourceType)
  Object.assign(form, defaultForm(), record || {})
  // 响应不含密码，编辑态固定为空（占位文案提示沿用旧密码）
  form.password = ''
  // 扩展参数回填：charset 回到表单字段，其余键原样保留（否则编辑保存会把未展示参数清空）
  const params = { ...(record?.connectParams || {}) }
  form.charset = params.charset || ''
  delete params.charset
  form.extraConnectParams = params
  loadBindingOptions()
}

function resetForm() {
  Object.assign(form, defaultForm())
  formRef.value?.clearValidate?.()
}

/** 组装提交/测试连接载荷：扩展参数保留既有键，字符集按当前表单值覆盖 */
function buildPayload() {
  const connectParams = isGatewayFamilyType.value ? {} : { ...(form.extraConnectParams || {}) }
  if (!isGatewayFamilyType.value) {
    if (form.charset) connectParams.charset = form.charset
    else delete connectParams.charset
  }
  return {
    sourceCode: form.sourceCode,
    sourceName: form.sourceName,
    sourceType: form.sourceType,
    baseUrl: form.baseUrl,
    workbenchCode: form.workbenchCode,
    credentialBindingId: form.credentialBindingId,
    defaultEngine: isUnidataType.value ? form.defaultEngine || null : null,
    // 走代理开关只对网关家族类型生效；执行节点类型恒为开启（由类型本身表达）
    useAgentProxy: isGatewayFamilyType.value ? (isGridType.value ? true : Boolean(form.useAgentProxy)) : false,
    // AI查询授权与数据源类型无关（网关/直连都可开放），原样提交
    aiQueryEnabled: Boolean(form.aiQueryEnabled),
    host: form.host,
    port: form.port,
    dbName: form.dbName,
    username: form.username,
    password: form.password,
    connectParams,
    enabled: form.enabled,
    remark: form.remark,
    datasourceId: form.datasourceId || '',
  }
}

async function validateForm() {
  await formRef.value?.validate?.()
}

async function onTestConnection() {
  await validateForm()
  testing.value = true
  try {
    const response = await testDatasourceConnection(buildPayload())
    const data = response.data || {}
    if (data.success) {
      proxy.$modal.msgSuccess(`连接成功（${data.elapsedMs ?? '-'} ms）`)
    } else {
      proxy.$modal.msgError(`连接失败：${data.message || '未知原因'}`)
    }
  } catch (error) {
    proxy.$modal.msgError(error?.message || '测试连接失败')
  } finally {
    testing.value = false
  }
}

async function onSubmit() {
  await validateForm()
  if (!isUnidataType.value && !isEdit.value && !form.password) {
    return proxy.$modal.msgWarning('新增直连数据源必须设置数据库密码')
  }
  submitting.value = true
  try {
    if (isEdit.value) {
      await updateDatasource(form.datasourceId, buildPayload())
      proxy.$modal.msgSuccess('更新成功')
    } else {
      await createDatasource(buildPayload())
      proxy.$modal.msgSuccess('保存成功')
    }
    visible.value = false
    emit('saved')
  } catch (error) {
    proxy.$modal.msgError(error?.message || '保存失败')
  } finally {
    submitting.value = false
  }
}

defineExpose({ open })
</script>

<style scoped>
/* 表单项内的说明文字：占满整行、紧贴控件下方（原负外边距会与下拉框重叠导致显示不全） */
.form-tip {
  width: 100%;
  margin: 4px 0 0;
  color: var(--el-text-color-placeholder);
  font-size: 12px;
  line-height: 1.5;
}
/* 非表单项内的整段说明：左侧让出 label 宽度 */
.form-tip-block {
  margin: -2px 0 10px 110px;
  width: auto;
}
</style>
