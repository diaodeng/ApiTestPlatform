<template>
  <!-- 公用调用链明细弹窗：任何页面持有 executionId 即可打开本组件查看该次 AI 分析的调用链时间线
       （MCP 工具调用 + LLM 逐轮请求），数据自包含，不依赖父页面上下文 -->
  <el-dialog
    v-model="visible"
    :title="$t('widgets.aiCallChain.title')"
    width="820px"
    top="5vh"
    append-to-body
    destroy-on-close
    :close-on-click-modal="false"
  >
    <div v-if="executionId" class="call-chain-dialog__meta">
      <span class="call-chain-dialog__meta-label">{{ $t('widgets.aiCallChain.executionId') }}</span>
      <span class="call-chain-dialog__meta-value">{{ executionId }}</span>
    </div>

    <div v-loading="loading" class="call-chain-dialog__body">
      <el-empty
        v-if="!loading && !records.length"
        :description="$t('widgets.aiCallChain.emptyDesc')"
        :image-size="80"
      />
      <el-timeline v-else-if="records.length" class="call-chain-dialog__timeline">
        <el-timeline-item
          v-for="record in records"
          :key="record.id"
          :type="statusDotType(record.resultStatus)"
          :hollow="false"
          :timestamp="formatTime(record.calledAt)"
          placement="top"
        >
          <div class="call-card" :class="'call-card--' + record.resultStatus">
            <div class="call-card__header">
              <span class="call-card__seq">{{ record.callType === 'llm_turn' ? 'L' + record.callSeq : '#' + record.callSeq }}</span>
              <span class="call-card__tool">{{ formatTitle(record) }}</span>
              <el-tag size="small" :type="statusTagType(record.resultStatus)" effect="light" round>
                {{ formatStatus(record.resultStatus) }}
              </el-tag>
              <span v-if="record.callType === 'llm_turn'" class="call-card__tokens">
                ↑{{ formatTokenCount(record.inputTokens) }} / ↓{{ formatTokenCount(record.outputTokens) }}
              </span>
              <span v-else class="call-card__duration">{{ formatDuration(record.durationMs) }}</span>
            </div>
            <div v-if="record.rejectReason" class="call-card__reason">
              {{ $t('widgets.aiCallChain.rejectReason', { reason: record.rejectReason }) }}
            </div>
            <div v-else-if="record.errorMessage" class="call-card__reason call-card__reason--error">
              {{ record.errorMessage }}
            </div>
            <div v-if="parseSummary(record.resultSummary)" class="call-card__summary">
              <span
                v-for="(value, key) in parseSummary(record.resultSummary)"
                :key="key"
                class="call-card__metric"
              >
                <span class="call-card__metric-label">{{ key }}</span>
                <span class="call-card__metric-value">{{ value }}</span>
              </span>
            </div>
            <el-collapse class="call-card__detail">
              <el-collapse-item :title="$t('widgets.aiCallChain.digestTitle')" name="digest">
                <pre class="call-card__pre">{{ record.requestDigest || $t('widgets.aiCallChain.noParams') }}</pre>
                <pre v-if="record.resultSummary" class="call-card__pre">{{ record.resultSummary }}</pre>
              </el-collapse-item>
            </el-collapse>
          </div>
        </el-timeline-item>
      </el-timeline>
    </div>

    <template #footer>
      <el-button @click="visible = false">{{ $t('widgets.aiCallChain.close') }}</el-button>
    </template>
  </el-dialog>
</template>

<script setup name="AiCallChainDialog">
import { parseTime } from '@/utils/ruoyi'
import { getAiCallRecords } from '@/api/system/aitaskexecution'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()

const props = defineProps({
  // v-model 控制弹窗显隐
  modelValue: {
    type: Boolean,
    default: false,
  },
  // 审计执行 ID：弹窗打开时按此 ID 拉取调用链明细
  executionId: {
    type: [String, Number],
    default: '',
  },
})

const emit = defineEmits(['update:modelValue'])

const visible = computed({
  get: () => props.modelValue,
  set: value => emit('update:modelValue', value),
})

const loading = ref(false)
const records = ref([])

// 弹窗打开或 executionId 变化时自动加载明细（ID 为空不请求，展示空态）
watch(
  () => [props.modelValue, props.executionId],
  ([open, id]) => {
    if (open && id) {
      loadRecords(String(id))
    }
    // 关闭时清空数据，避免下次打开闪现上次内容
    if (!open) {
      records.value = []
    }
  },
  { immediate: true },
)

/** 拉取调用链明细；ID 为空或请求失败保持空态 */
function loadRecords(executionId) {
  loading.value = true
  getAiCallRecords(executionId)
    .then(response => {
      records.value = response.data?.rows || []
    })
    .finally(() => {
      loading.value = false
    })
}

// ===== 以下为时间线渲染的格式化工具（与明细数据结构一一对应） =====

function formatTokenCount(value) {
  return Number.isFinite(Number(value)) ? String(Number(value)) : '-'
}

// 执行时长人性化展示：毫秒入参，1秒内显示毫秒，1小时内显示秒，超过1小时显示分秒
function formatDuration(value) {
  const millis = Number(value)
  if (!Number.isFinite(millis) || millis < 0) {
    return '-'
  }
  if (millis < 1000) {
    return `${Math.round(millis)}ms`
  }
  const totalSeconds = millis / 1000
  if (totalSeconds < 60) {
    return `${totalSeconds.toFixed(1)}s`
  }
  const totalMinutes = Math.floor(totalSeconds / 60)
  const remainSeconds = Math.round(totalSeconds % 60)
  if (totalMinutes < 60) {
    return `${totalMinutes}m${remainSeconds}s`
  }
  const hours = Math.floor(totalMinutes / 60)
  return `${hours}h${totalMinutes % 60}m`
}

// MCP工具名展示名映射（与 client_new 注册的工具一一对应），未知工具显示原值；
// 中文与英文展示名都放在语言包 widgets.aiCallChain.toolNames 下
function toolLabel(toolName) {
  const key = `widgets.aiCallChain.toolNames.${toolName}`
  const translated = t(key)
  // 未登记的工具名 t() 会原样返回 key，此时回退原始工具名
  return translated === key ? (toolName || '-') : translated
}

// 调用标题：llm_turn 显示模型名+轮次，mcp_tool 显示工具展示名
function formatTitle(record) {
  if (record.callType === 'llm_turn') {
    const model = record.modelName || t('widgets.aiCallChain.unknownModel')
    return t('widgets.aiCallChain.llmRequest', { model })
  }
  return toolLabel(record.toolName)
}

function formatStatus(status) {
  if (status === 'success') return t('widgets.aiCallChain.statusSuccess')
  if (status === 'failed') return t('widgets.aiCallChain.statusFailed')
  if (status === 'rejected') return t('widgets.aiCallChain.statusRejected')
  return status || '-'
}

function statusTagType(status) {
  if (status === 'success') return 'success'
  if (status === 'failed') return 'danger'
  if (status === 'rejected') return 'warning'
  return 'info'
}

function statusDotType(status) {
  if (status === 'success') return 'success'
  if (status === 'failed') return 'danger'
  if (status === 'rejected') return 'warning'
  return 'info'
}

function formatTime(value) {
  return value ? parseTime(value) : '-'
}

// 结果摘要 JSON 字符串解析为对象供指标展示；解析失败返回 null 走原文展示
function parseSummary(text) {
  if (!text) return null
  try {
    const obj = JSON.parse(text)
    if (obj && typeof obj === 'object' && !Array.isArray(obj) && Object.keys(obj).length) {
      return obj
    }
    return null
  } catch {
    return null
  }
}
</script>

<style scoped>
.call-chain-dialog__meta {
  display: flex;
  align-items: center;
  gap: 8px;
  margin-bottom: 12px;
  padding: 8px 12px;
  border-radius: 8px;
  background: var(--el-fill-color-light);
}

.call-chain-dialog__meta-label {
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.call-chain-dialog__meta-value {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 13px;
  color: var(--el-text-color-primary);
}

.call-chain-dialog__body {
  min-height: 160px;
  max-height: 62vh;
  overflow: auto;
}

.call-chain-dialog__timeline {
  padding-left: 4px;
  margin-top: 4px;
}

/* ===== 调用卡片：与审计详情抽屉原时间线同款视觉 ===== */
.call-card {
  padding: 10px 14px;
  border: 1px solid var(--el-border-color-lighter);
  border-left: 3px solid var(--el-color-info-light-5);
  border-radius: 10px;
  background: var(--el-bg-color);
  transition: box-shadow 0.2s ease;
}

.call-card:hover {
  box-shadow: var(--el-box-shadow-light);
}

.call-card--success {
  border-left-color: var(--el-color-success);
}

.call-card--failed {
  border-left-color: var(--el-color-danger);
}

.call-card--rejected {
  border-left-color: var(--el-color-warning);
}

.call-card__header {
  display: flex;
  align-items: center;
  gap: 8px;
}

.call-card__seq {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.call-card__tool {
  font-weight: 600;
  font-size: 14px;
  color: var(--el-text-color-primary);
}

.call-card__duration {
  margin-left: auto;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.call-card__tokens {
  margin-left: auto;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  color: var(--el-color-primary);
}

.call-card__reason {
  margin-top: 6px;
  padding: 6px 10px;
  border-radius: 6px;
  background: var(--el-color-warning-light-9);
  color: var(--el-color-warning-dark-2);
  font-size: 12px;
  line-height: 1.5;
  word-break: break-word;
}

.call-card__reason--error {
  background: var(--el-color-danger-light-9);
  color: var(--el-color-danger);
}

.call-card__summary {
  display: flex;
  flex-wrap: wrap;
  gap: 6px;
  margin-top: 8px;
}

.call-card__metric {
  display: inline-flex;
  align-items: center;
  gap: 4px;
  padding: 2px 8px;
  border-radius: 999px;
  background: var(--el-fill-color-light);
  font-size: 12px;
}

.call-card__metric-label {
  color: var(--el-text-color-secondary);
}

.call-card__metric-value {
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  color: var(--el-text-color-primary);
  max-width: 200px;
  overflow: hidden;
  text-overflow: ellipsis;
  white-space: nowrap;
}

.call-card__detail {
  margin-top: 6px;
}

.call-card__detail :deep(.el-collapse-item__header) {
  height: 30px;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.call-card__detail :deep(.el-collapse-item__wrap) {
  border-bottom: none;
}

.call-card__pre {
  margin: 0 0 8px;
  padding: 8px 10px;
  border-radius: 6px;
  background: var(--el-fill-color-light);
  color: var(--el-text-color-regular);
  font-size: 12px;
  line-height: 1.6;
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 200px;
  overflow: auto;
}
</style>
