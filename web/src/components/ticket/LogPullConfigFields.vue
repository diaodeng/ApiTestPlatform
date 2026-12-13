<template>
  <template v-if="model">
    <el-col v-if="showEnvironment && environmentOptions.length" :span="24">
      <el-form-item :label="$t('ticketMain.logPullFields.fieldEnvironment')" :prop="getProp('environment')">
        <el-select
          :model-value="model.environment"
          :placeholder="$t('ticketMain.logPullFields.placeholderSelectEnvironment')"
          style="width: 100%"
          @update:model-value="handleEnvironmentChange"
        >
          <el-option
            v-for="item in environmentOptions"
            :key="item.key"
            :label="item.label"
            :value="item.key"
          />
        </el-select>
      </el-form-item>
    </el-col>
    <!-- 环境-商家匹配结果提示 -->
    <el-col v-if="showEnvironment && model.vendorId && model.environment" :span="24">
      <el-form-item label="" :prop="getProp('resolvedItemKey')">
        <div v-if="envResolveLoading" class="env-resolve-loading">
          <el-icon class="is-loading"><Loading /></el-icon>
          <span>{{ $t('ticketMain.logPullFields.resolvingEnv') }}</span>
        </div>
        <template v-else-if="envResolveMatchItems.length === 0">
          <el-alert
            :title="$t('ticketMain.logPullFields.envNoMatch')"
            type="warning"
            :closable="false"
            show-icon
          />
        </template>
        <template v-else-if="envResolveMatchItems.length === 1">
          <el-alert
            :title="$t('ticketMain.logPullFields.envMatched', { group: envResolveMatchItems[0].groupLabel, item: envResolveMatchItems[0].itemLabel })"
            type="success"
            :closable="false"
            show-icon
          />
        </template>
        <template v-else>
          <div class="env-resolve-multi">
            <span class="env-resolve-label">{{ $t('ticketMain.logPullFields.envMultiMatch') }}</span>
            <el-radio-group v-model="selectedEnvItemKey" @change="handleEnvItemSelect">
              <el-radio
                v-for="item in envResolveMatchItems"
                :key="item.itemKey"
                :value="item.itemKey"
              >
                {{ item.itemLabel }}
              </el-radio>
            </el-radio-group>
          </div>
        </template>
      </el-form-item>
    </el-col>
    <el-col :span="24">
      <el-form-item :label="$t('ticketMain.logPullFields.fieldVendor')" :prop="getProp('vendorId')">
        <el-select
          v-model="model.vendorId"
          :placeholder="$t('ticketMain.logPullFields.placeholderSelectVendor')"
          clearable
          filterable
          allow-create
          default-first-option
          style="width: 100%"
          @change="handleVendorChange"
        >
          <el-option
            v-for="item in vendorOptions"
            :key="item.venderNo"
            :label="item.label"
            :value="item.venderNo"
          />
        </el-select>
      </el-form-item>
    </el-col>
    <el-col :span="24">
      <el-form-item :label="$t('ticketMain.logPullFields.fieldStore')" :prop="getProp('storeId')">
        <el-select
          v-model="model.storeId"
          :placeholder="storePlaceholder"
          clearable
          filterable
          allow-create
          :filter-method="handleStoreFilter"
          default-first-option
          :disabled="!model.vendorId"
          style="width: 100%"
        >
          <el-option
            v-for="item in filteredStoreOptions"
            :key="item.storeId"
            :label="item.label"
            :value="item.storeId"
          />
        </el-select>
      </el-form-item>
    </el-col>
    <!-- 门店匹配状态提示 -->
    <el-col v-if="storeHintMessage" :span="24">
      <el-form-item label="" :prop="getProp('storeId')">
        <el-alert
          :title="storeHintMessage"
          :type="storeHintType"
          :closable="false"
          show-icon
        />
      </el-form-item>
    </el-col>
    <el-col :span="24">
      <el-form-item label="POSID" :prop="getProp('posNo')">
        <el-input-number v-model="model.posNo" :min="1" controls-position="right" style="width: 100%" />
      </el-form-item>
    </el-col>
    <el-col :span="12">
      <el-form-item :label="$t('ticketMain.logPullFields.fieldDataType')" :prop="getProp('commandDataType')">
        <el-select v-model="model.commandDataType" :placeholder="$t('ticketMain.logPullFields.placeholderSelect')" style="width: 100%">
          <el-option
            v-for="item in dataTypeOptions"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>
      </el-form-item>
    </el-col>
    <el-col :span="12">
      <el-form-item :label="$t('ticketMain.logPullFields.fieldPullMethod')">
        <el-radio-group v-model="model.pullMethod">
          <el-radio value="time">{{ $t('ticketMain.logPullFields.pullMethodTime') }}</el-radio>
          <el-radio value="path">{{ $t('ticketMain.logPullFields.pullMethodPath') }}</el-radio>
        </el-radio-group>
      </el-form-item>
    </el-col>
    <el-col v-if="model.pullMethod === 'time'" :span="12">
      <el-form-item label="modifyTime" :prop="getProp('modifyTime')">
        <el-date-picker
          v-model="model.modifyTime"
          type="date"
          value-format="YYYY-MM-DD"
          :placeholder="$t('ticketMain.logPullFields.placeholderModifyTime')"
          clearable
          style="width: 100%"
        />
      </el-form-item>
    </el-col>
    <el-col v-if="model.pullMethod === 'path'" :span="24">
      <el-form-item label="path" :prop="getProp('path')">
        <el-input v-model="model.path" :placeholder="$t('ticketMain.logPullFields.placeholderPath')" clearable />
      </el-form-item>
    </el-col>
    <el-col v-if="model.pullMethod === 'path' && parameterExampleOptions.length" :span="24">
      <el-form-item :label="$t('ticketMain.logPullFields.fieldParameterExample')">
        <el-select
          v-model="selectedParameterExample"
          :placeholder="$t('ticketMain.logPullFields.placeholderParameterExample')"
          clearable
          filterable
          style="width: 100%"
          @change="handleParameterExampleChange"
        >
          <el-option
            v-for="item in parameterExampleOptions"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>
      </el-form-item>
    </el-col>
    <el-col :span="12">
      <el-form-item :label="$t('ticketMain.logPullFields.fieldFileMaxSize')" :prop="getProp('fileMaxSize')">
        <el-input-number v-model="model.fileMaxSize" :min="1" controls-position="right" style="width: 100%" />
      </el-form-item>
    </el-col>
    <el-col :span="12">
      <el-form-item :label="$t('ticketMain.logPullFields.fieldZipMaxSize')" :prop="getProp('zipMaxSize')">
        <el-input-number v-model="model.zipMaxSize" :min="1" controls-position="right" style="width: 100%" />
      </el-form-item>
    </el-col>
    <el-col :span="12">
      <el-form-item :label="$t('ticketMain.logPullFields.fieldStorageMode')" :prop="getProp('storageMode')">
        <el-select v-model="model.storageMode" :placeholder="$t('ticketMain.logPullFields.placeholderSelect')" style="width: 100%">
          <el-option
            v-for="item in storageModeOptions"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>
      </el-form-item>
    </el-col>
    <el-col v-if="showAutoAi" :span="12">
      <el-form-item :label="$t('ticketMain.logPullFields.fieldAutoAi')" :prop="getProp('autoAiEnabled')">
        <el-switch v-model="model.autoAiEnabled" inline-prompt :active-text="$t('ticketMain.common.yes')" :inactive-text="$t('ticketMain.common.no')" />
      </el-form-item>
    </el-col>
    <el-col v-if="model.autoAiEnabled" :span="12">
      <el-form-item :label="$t('ticketMain.logPullFields.fieldAiAgent')" :prop="getProp('aiAgentCode')">
        <AgentSelect
          v-model="model.aiAgentCode"
          value-type="agentCode"
          :placeholder="$t('ticketMain.logPullFields.placeholderSelectAgent')"
          clearable
        />
      </el-form-item>
    </el-col>
    <el-col v-if="model.autoAiEnabled" :span="12">
      <el-form-item :label="$t('ticketMain.logPullFields.fieldAiProvider')" :prop="getProp('aiProviderCode')">
        <el-select
          v-model="model.aiProviderCode"
          :placeholder="$t('ticketMain.logPullFields.placeholderSelectProvider')"
          filterable
          clearable
          style="width: 100%"
          @change="handleProviderChange"
        >
          <el-option
            v-for="item in providerOptions"
            :key="item.providerCode"
            :label="formatProviderOption(item)"
            :value="item.providerCode"
          />
        </el-select>
      </el-form-item>
    </el-col>
    <el-col v-if="model.autoAiEnabled" :span="12">
      <el-form-item :label="$t('ticketMain.aiAnalysis.fieldMcp')" :prop="getProp('aiMcpEnabled')">
        <el-switch v-model="model.aiMcpEnabled" inline-prompt :active-text="$t('ticketMain.common.yes')" :inactive-text="$t('ticketMain.common.no')" />
        <div class="form-help-text">
          {{ $t('ticketMain.logPullFields.mcpHelpText') }}
        </div>
      </el-form-item>
    </el-col>
    <el-col :span="24">
      <el-form-item :label="$t('ticketMain.logPullFields.fieldCutLog')" :prop="getProp('cutLogEnabled')">
        <el-switch v-model="model.cutLogEnabled" inline-prompt :active-text="$t('ticketMain.common.yes')" :inactive-text="$t('ticketMain.common.no')" />
      </el-form-item>
    </el-col>
    <el-col v-if="model.cutLogEnabled" :span="24">
      <el-form-item :label="$t('ticketMain.logPullFields.fieldTimeMode')" :prop="getProp('timeRangeMode')">
        <el-radio-group v-model="model.timeRangeMode">
          <el-radio value="between">{{ $t('ticketMain.logPullFields.timeModeBetween') }}</el-radio>
          <el-radio value="point">{{ $t('ticketMain.logPullFields.timeModePoint') }}</el-radio>
        </el-radio-group>
      </el-form-item>
    </el-col>
    <template v-if="model.cutLogEnabled && model.timeRangeMode === 'between'">
      <el-col :span="12">
        <el-form-item :label="$t('ticketMain.aiAnalysis.fieldBeginTime')" :prop="getProp('logBeginTime')">
          <el-date-picker
            v-model="model.logBeginTime"
            type="datetime"
            value-format="YYYY-MM-DD HH:mm:ss"
            :placeholder="$t('ticketMain.logPullFields.placeholderBeginTime')"
            clearable
            style="width: 100%"
          />
        </el-form-item>
      </el-col>
      <el-col :span="12">
        <el-form-item :label="$t('ticketMain.aiAnalysis.fieldEndTime')" :prop="getProp('logEndTime')">
          <el-date-picker
            v-model="model.logEndTime"
            type="datetime"
            value-format="YYYY-MM-DD HH:mm:ss"
            :placeholder="$t('ticketMain.logPullFields.placeholderEndTime')"
            clearable
            style="width: 100%"
          />
        </el-form-item>
      </el-col>
    </template>
    <template v-else-if="model.cutLogEnabled">
      <el-col :span="12">
        <el-form-item :label="$t('ticketMain.logPullFields.fieldPointTime')" :prop="getProp('logPointTime')">
          <el-date-picker
            v-model="model.logPointTime"
            type="datetime"
            value-format="YYYY-MM-DD HH:mm:ss"
            :placeholder="$t('ticketMain.logPullFields.placeholderPointTime')"
            clearable
            style="width: 100%"
          />
        </el-form-item>
      </el-col>
      <el-col :span="12">
        <el-form-item :label="$t('ticketMain.logPullFields.fieldRangeAround')" :prop="getProp('rangeBeforeMinutes')">
          <div class="time-range-inline">
            <span>{{ $t('ticketMain.aiAnalysis.beforeSuffix') }}</span>
            <el-input-number v-model="model.rangeBeforeMinutes" :min="0" controls-position="right" />
            <span>{{ $t('ticketMain.logPullFields.minutesThenAfter') }}</span>
            <el-input-number v-model="model.rangeAfterMinutes" :min="0" controls-position="right" />
            <span>{{ $t('ticketMain.logPullFields.minutesUnit') }}</span>
          </div>
        </el-form-item>
      </el-col>
    </template>
  </template>
</template>

<script setup>
import { useI18n } from 'vue-i18n'
import { getTicketLogPullVendorStoreOptions, resolveLogPullEnvItem } from '@/api/ticket/ticket'
import AgentSelect from '@/components/common/AgentSelect.vue'

const { t } = useI18n()

const props = defineProps({
  dataTypeOptions: {
    type: Array,
    default: () => []
  },
  showAutoAi: {
    type: Boolean,
    default: true
  },
  showEnvironment: {
    type: Boolean,
    default: true
  },
  environmentOptions: {
    type: Array,
    default: () => []
  },
  fieldPrefix: {
    type: String,
    default: ''
  },
  storageModeOptions: {
    type: Array,
    default: () => []
  },
  providerOptions: {
    type: Array,
    default: () => []
  },
  vendorOptions: {
    type: Array,
    default: () => []
  },
  storeOptions: {
    type: Array,
    default: () => []
  },
  parameterExamples: {
    type: Array,
    default: () => []
  }
})

const model = defineModel({
  type: Object,
  default: () => ({})
})

// 门店匹配状态变化向外通报，供提交方做"未匹配 org_no 二次确认"
const emits = defineEmits(['store-match-change'])

const selectedParameterExample = ref('')
const fetchedStoreOptions = ref([])
const activeStoreVenderNo = ref('')
const storeFilterKeyword = ref('')
let storeOptionsRequestSeq = 0

// 环境分组匹配相关状态
const envResolveLoading = ref(false)
const envResolveMatchItems = ref([])
const selectedEnvItemKey = ref('')
let envResolveRequestSeq = 0

const parameterExampleOptions = computed(() => props.parameterExamples
  .map(item => {
    const value = String(item?.value || '').trim()
    const name = String(item?.name || item?.label || '').trim()
    return value
      ? {
          label: name ? `${name}：${value}` : value,
          value
        }
      : null
  })
  .filter(Boolean)
)

const resolvedStoreOptions = computed(() => {
  const venderNo = String(model.value?.vendorId || '').trim()
  if (!venderNo) {
    return []
  }
  if (activeStoreVenderNo.value === venderNo) {
    return fetchedStoreOptions.value
  }
  if (props.storeOptions.length) {
    return props.storeOptions
  }
  return []
})

const filteredStoreOptions = computed(() => {
  const keyword = String(storeFilterKeyword.value || '').trim().toLowerCase()
  if (!keyword) return resolvedStoreOptions.value
  return resolvedStoreOptions.value.filter(item =>
    item.label.toLowerCase().includes(keyword) ||
    String(item.storeCode || '').toLowerCase().includes(keyword) ||
    String(item.sapOrgNo || '').toLowerCase().includes(keyword)
  )
})

/**
 * 门店匹配状态：用于提交前二次确认。storeId 为空视为 empty（由必填校验拦截）；
 * 选项未加载或按 org_no 匹配不到时视为 unmatched（提交时需要用户二次确认）。
 */
const storeMatchState = computed(() => {
  const storeId = String(model.value?.storeId || '').trim()
  if (!storeId) return 'empty'
  if (!resolvedStoreOptions.value.length) return 'unmatched'
  const matched = resolvedStoreOptions.value.some(
    item =>
      String(item.storeId || '').trim() === storeId ||
      String(item.storeCode || '').trim() === storeId
  )
  return matched ? 'matched' : 'unmatched'
})

watch(storeMatchState, value => {
  emits('store-match-change', value)
}, { immediate: true })

/**
 * 门店提示文案与类型：
 * 1. 携带来源门店编码（sourceStoreCode，store_code 空间）时优先展示映射关系——
 *    已匹配且 sap 一致时给 info 提示；已匹配但 sap 与来源编码不一致时警告串店风险；
 *    未匹配时警告并引导手动输入 org_no（来源编码绝不回填进 storeId 提交）。
 * 2. 无来源编码时维持原提示逻辑（按 org_no 匹配）。
 */
const storeHintMessage = computed(() => {
  const vendorId = String(model.value?.vendorId || '').trim()
  if (!vendorId) return null
  const storeId = String(model.value?.storeId || '').trim()
  const sourceCode = String(model.value?.sourceStoreCode || '').trim()
  if (sourceCode) {
    const sourceMatches = resolvedStoreOptions.value.filter(
      item => String(item.sapOrgNo || '').trim() === sourceCode
    )
    if (!storeId) {
      if (!resolvedStoreOptions.value.length) {
        return t('ticketMain.logPullFields.storeHintSourceNoOptions', { code: sourceCode })
      }
      if (sourceMatches.length === 1) {
        return t('ticketMain.logPullFields.storeHintSourceMatched', { code: sourceCode, orgNo: sourceMatches[0].storeId })
      }
      return t('ticketMain.logPullFields.storeHintSourceUnmatched', { code: sourceCode })
    }
    const matchedStore = resolvedStoreOptions.value.find(
      item =>
        String(item.storeId || '').trim() === storeId ||
        String(item.storeCode || '').trim() === storeId
    )
    if (matchedStore) {
      const matchedSap = String(matchedStore.sapOrgNo || '').trim()
      if (matchedSap === sourceCode) {
        return t('ticketMain.logPullFields.storeHintSourceStoreMatched', { code: sourceCode, store: matchedStore.storeName || matchedStore.storeId, orgNo: matchedStore.storeId })
      }
      return t('ticketMain.logPullFields.storeHintSourceStoreMismatch', { code: sourceCode, sap: matchedSap || t('ticketMain.common.none') })
    }
    return t('ticketMain.logPullFields.storeHintInputNotFound', { store: storeId })
  }
  // 商家已选但门店列表为空（当前商家下无匹配门店）
  if (!resolvedStoreOptions.value.length) {
    return storeId
      ? t('ticketMain.logPullFields.storeHintNoMatchInvalid', { store: storeId })
      : t('ticketMain.logPullFields.storeHintNoMatchManual')
  }
  // 门店列表不为空，但用户输入的值不在列表中
  if (storeId) {
    const matched = resolvedStoreOptions.value.some(
      item =>
        String(item.storeId || '').trim() === storeId ||
        String(item.storeCode || '').trim() === storeId
    )
    if (!matched) {
      return t('ticketMain.logPullFields.storeHintInputNotFound', { store: storeId })
    }
  }
  return null
})

const storeHintType = computed(() => {
  const message = storeHintMessage.value || ''
  return message.includes(t('ticketMain.logPullFields.matchedKeyword')) && !message.includes(t('ticketMain.logPullFields.mismatchKeyword')) ? 'info' : 'warning'
})

/**
 * 门店选择器 placeholder：根据是否有匹配门店动态调整。
 */
const storePlaceholder = computed(() => {
  if (!model.value?.vendorId) return t('ticketMain.logPullFields.placeholderStoreNoVendor')
  if (!resolvedStoreOptions.value.length) return t('ticketMain.logPullFields.placeholderStoreNoMatch')
  return t('ticketMain.logPullFields.placeholderSelectStore')
})

function getProp(name) {
  return props.fieldPrefix ? `${props.fieldPrefix}.${name}` : name
}

function normalizeStoreOptions(responseData) {
  const stores = Array.isArray(responseData?.stores) ? responseData.stores : []
  return stores.map(store => ({
      storeId: String(store.storeId || '').trim(),
      storeCode: String(store.storeCode || '').trim(),
      sapOrgNo: String(store.sapOrgNo || '').trim(),
      storeName: String(store.storeName || store.storeId || '').trim(),
      label: buildStoreOptionLabel(store)
    }))
}

function loadStoreOptions(venderNo) {
  const resolvedVenderNo = String(venderNo || '').trim()
  activeStoreVenderNo.value = resolvedVenderNo
  if (!resolvedVenderNo) {
    fetchedStoreOptions.value = []
    return Promise.resolve()
  }
  const requestSeq = ++storeOptionsRequestSeq
  fetchedStoreOptions.value = []
  // 门店配置按环境隔离，加载时带上当前选择的环境分组 key。
  const currentEnvironment = String(model.value?.environment || '').trim()
  return getTicketLogPullVendorStoreOptions(resolvedVenderNo, currentEnvironment).then(response => {
    if (requestSeq !== storeOptionsRequestSeq) {
      return
    }
    fetchedStoreOptions.value = normalizeStoreOptions(response.data)
  }).catch(() => {
    if (requestSeq !== storeOptionsRequestSeq) {
      return
    }
    fetchedStoreOptions.value = []
  })
}

/**
 * 归一化门店选择：storeId 只承载 org_no 空间的提交值，匹配只按 org_no（storeId/storeCode）
 * 进行，绝不与 sapOrgNo 跨列匹配（同一数字可能既是 A 店 org_no 又是 B 店 sap_org_no，
 * 跨列匹配会把回显值改写到错误门店，如 INC00002013662 的 333 → 550944）。
 * storeId 为空且表单携带来源门店编码（sourceStoreCode）时，才允许按 sapOrgNo 唯一
 * 兜底匹配并回填 org_no；匹配不到时保留为空，由提示区引导用户手动输入。
 */
function syncStoreSelection() {
  const storeId = String(model.value?.storeId || '').trim()
  if (!storeId) {
    const sourceCode = String(model.value?.sourceStoreCode || '').trim()
    if (!sourceCode || !resolvedStoreOptions.value.length) {
      return
    }
    const sapMatches = resolvedStoreOptions.value.filter(
      item => String(item.sapOrgNo || '').trim() === sourceCode
    )
    if (sapMatches.length === 1) {
      model.value.storeId = sapMatches[0].storeId
    }
    return
  }
  if (!resolvedStoreOptions.value.length) {
    return
  }
  // org_no 空间精确匹配：命中则归一为选项的 storeId；未命中保留原值，由提示区告警。
  const matchedStore = resolvedStoreOptions.value.find(item => {
    return (
      String(item.storeId || '').trim() === storeId ||
      String(item.storeCode || '').trim() === storeId
    )
  })
  if (matchedStore) {
    model.value.storeId = matchedStore.storeId
  }
}

function handleEnvironmentChange(value) {
  // 确保 environment 始终为字符串，避免 element-plus 回传对象导致 [object Object]
  model.value.environment = typeof value === 'object' ? String(value?.key || '') : String(value || '')
  envResolveMatchItems.value = []
  selectedEnvItemKey.value = ''
  model.value.resolvedItemKey = undefined
  if (model.value.vendorId) {
    resolveEnvItemForVendor()
  }
}

function handleStoreFilter(keyword) {
  storeFilterKeyword.value = keyword || ''
}

function handleVendorChange() {
  model.value.storeId = undefined
  // 来源门店编码归属于工单原商家，切换商家后不再适用，一并清空避免误导匹配
  model.value.sourceStoreCode = undefined
  storeFilterKeyword.value = ''
  // 清空匹配状态
  envResolveMatchItems.value = []
  selectedEnvItemKey.value = ''
  model.value.resolvedItemKey = undefined
  // 如果有环境分组，重新匹配
  if (model.value.environment && model.value.vendorId) {
    resolveEnvItemForVendor()
  }
}

/**
 * 根据当前环境和商家编号，调用后端接口解析匹配的子环境列表。
 */
function resolveEnvItemForVendor() {
  const groupKey = String(model.value.environment || '').trim()
  const venderNo = String(model.value.vendorId || '').trim()
  if (!groupKey || !venderNo) {
    return
  }
  const requestSeq = ++envResolveRequestSeq
  envResolveLoading.value = true
  envResolveMatchItems.value = []
  selectedEnvItemKey.value = ''
  model.value.resolvedItemKey = undefined
  resolveLogPullEnvItem(groupKey, venderNo).then(response => {
    if (requestSeq !== envResolveRequestSeq) {
      return
    }
    const items = Array.isArray(response?.data) ? response.data : []
    envResolveMatchItems.value = items
    if (items.length === 1) {
      // 单匹配：自动选中
      selectedEnvItemKey.value = items[0].itemKey
      model.value.resolvedItemKey = items[0].itemKey
    } else if (items.length > 1) {
      // 多匹配：需要用户手动选择
      // 保持 selectedEnvItemKey 为空，等待用户选择
    }
  }).catch(() => {
    if (requestSeq !== envResolveRequestSeq) {
      return
    }
    envResolveMatchItems.value = []
  }).finally(() => {
    if (requestSeq === envResolveRequestSeq) {
      envResolveLoading.value = false
    }
  })
}

/**
 * 用户在多匹配时手动选择子环境。
 */
function handleEnvItemSelect(itemKey) {
  model.value.resolvedItemKey = itemKey
}

function handleParameterExampleChange(value) {
  const resolvedValue = String(value || '').trim()
  if (!resolvedValue) {
    return
  }
  // 参数示例仅在路径模式下可见，直接填充 path
  model.value.path = resolvedValue
}

function clearLogTimeRange() {
  model.value.logBeginTime = undefined
  model.value.logEndTime = undefined
  model.value.logPointTime = undefined
  model.value.rangeBeforeMinutes = 30
  model.value.rangeAfterMinutes = 30
}

function buildStoreOptionLabel(store) {
  const name = String(store.storeName || '').trim()
  const orgNo = String(store.storeCode || store.storeId || '').trim()
  const sapOrgNo = String(store.sapOrgNo || '').trim()
  return [name, orgNo ? `[${orgNo}]` : '', sapOrgNo ? `(${sapOrgNo})` : '']
    .filter(Boolean)
    .join(' ')
}

function formatProviderOption(item) {
  const name = String(item.providerName || item.providerCode || '').trim()
  const code = String(item.providerCode || '').trim()
  const type = String(item.providerType || '').trim()
  const model = String(item.modelName || '').trim()
  const level = item.providerLevel ?? ''
  return [name, code ? `[${code}]` : '', type ? `(${type})` : '', model ? `- ${model}` : '', level !== '' ? `#${level}` : '']
    .filter(Boolean)
    .join(' ')
}

function handleProviderChange(providerCode) {
  if (!providerCode) {
    return
  }
  const provider = props.providerOptions.find(item => item.providerCode === providerCode)
  if (!provider) {
    return
  }
  if (provider.agentCode) {
    model.value.aiAgentCode = provider.agentCode
  }
}

watch(
  () => model.value?.vendorId,
  vendorId => {
    loadStoreOptions(vendorId).then(() => {
      syncStoreSelection()
    })
    // 商家变化后重新匹配子环境
    if (model.value?.environment && vendorId) {
      resolveEnvItemForVendor()
    }
  },
  { immediate: true }
)

watch(
  () => model.value?.environment,
  (environment, oldEnvironment) => {
    // 环境切换后门店列表按新环境过滤；已选门店若不属于新环境，syncStoreSelection 不会改写，
    // 由门店匹配提示（storeHintMessage）警示用户重新选择。
    if (String(environment || '').trim() !== String(oldEnvironment || '').trim()) {
      loadStoreOptions(model.value?.vendorId).then(() => {
        syncStoreSelection()
      })
    }
  }
)

watch(
  () => [props.environmentOptions, model.value?.environment],
  ([envOptions, currentEnv]) => {
    if (Array.isArray(envOptions) && envOptions.length && !currentEnv) {
      // environmentOptions 现在是 {key, label} 对象数组
      model.value.environment = envOptions[0].key
      // 环境自动填充后，如果已有商家，立即触发匹配，避免 vendorId watch 先于 environment 设置导致跳过匹配
      if (model.value?.vendorId) {
        resolveEnvItemForVendor()
      }
    }
  },
  { immediate: true }
)

watch(
  () => model.value?.aiProviderCode,
  providerCode => {
    if (!providerCode) {
      return
    }
    handleProviderChange(providerCode)
  }
)

watch(
  () => model.value?.commandDataType,
  commandDataType => {
    selectedParameterExample.value = ''
    // 切换数据类型时自动联动拉取方式默认值，日志→时间，DB→路径
    model.value.pullMethod = Number(commandDataType) === 2 ? 'path' : 'time'
  }
)

watch(
  () => model.value?.autoAiEnabled,
  enabled => {
    if (!enabled) {
      model.value.aiAgentCode = ''
      model.value.aiProviderCode = ''
    }
  }
)

watch(
  () => model.value?.cutLogEnabled,
  enabled => {
    if (!enabled) {
      clearLogTimeRange()
    } else if (!model.value.timeRangeMode) {
      model.value.timeRangeMode = 'between'
    }
  }
)
</script>

<style scoped>
.time-range-inline {
  display: flex;
  align-items: center;
  gap: 8px;
}

.time-range-inline :deep(.el-input-number) {
  width: 140px;
}

.env-resolve-loading {
  display: flex;
  align-items: center;
  gap: 8px;
  color: #909399;
  font-size: 13px;
}

.env-resolve-multi {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.env-resolve-label {
  font-size: 13px;
  color: #606266;
}
</style>
