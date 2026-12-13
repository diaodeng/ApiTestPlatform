<template>
  <div class="app-container">
    <el-form :model="queryParams" ref="queryRef" :inline="true" v-show="showSearch" label-width="90px">
      <el-form-item :label="$t('sysAdmin.aiTask.keyword')" prop="keyword">
        <el-input
          v-model="queryParams.keyword"
          :placeholder="$t('sysAdmin.aiTask.keywordPlaceholder')"
          clearable
          style="width: 260px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="$t('sysAdmin.aiTask.taskType')" prop="taskType">
        <el-select v-model="queryParams.taskType" :placeholder="$t('sysAdmin.aiTask.allTypes')" clearable style="width: 180px">
          <el-option v-for="item in taskTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('sysAdmin.aiTask.sourceType')" prop="sourceType">
        <el-select v-model="queryParams.sourceType" :placeholder="$t('sysAdmin.aiTask.allSources')" clearable style="width: 180px">
          <el-option v-for="item in sourceTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
      </el-form-item>
      <el-form-item label="Provider" prop="providerCode">
        <el-input v-model="queryParams.providerCode" :placeholder="$t('sysAdmin.aiProvider.providerCode')" clearable style="width: 180px" />
      </el-form-item>
      <el-form-item :label="$t('sysAdmin.common.status')" prop="status">
        <el-select v-model="queryParams.status" :placeholder="$t('sysAdmin.aiPrompt.allStatus')" clearable style="width: 160px">
          <el-option v-for="item in statusOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">{{ $t('sysAdmin.common.search') }}</el-button>
        <el-button icon="Refresh" @click="resetQuery">{{ $t('sysAdmin.common.reset') }}</el-button>
      </el-form-item>
    </el-form>

    <el-row :gutter="10" class="mb8">
      <el-col :span="1.5">
        <!-- 调用统计入口：点击弹出双维度（MCP 工具 / 模型）聚合统计弹窗，PC 宽 95%、移动端宽 100% -->
        <el-button type="info" plain icon="DataLine" @click="openToolStatsDialog">{{ $t('sysAdmin.aiTask.callStats') }}</el-button>
      </el-col>
      <right-toolbar v-model:showSearch="showSearch" @queryTable="getList" />
    </el-row>

    <el-table v-loading="loading" :data="executionList">
      <el-table-column label="ID" align="center" prop="executionId" width="100" />
      <el-table-column :label="$t('sysAdmin.aiTask.taskType')" align="center" prop="taskType" width="150">
        <template #default="scope">{{ formatTaskType(scope.row.taskType) }}</template>
      </el-table-column>
      <el-table-column :label="$t('sysAdmin.aiTask.taskName')" align="left" prop="taskName" min-width="180" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('sysAdmin.aiTask.sourceType')" align="center" prop="sourceType" width="120">
        <template #default="scope">{{ formatSourceType(scope.row.sourceType) }}</template>
      </el-table-column>
      <el-table-column :label="$t('sysAdmin.aiTask.sourceRef')" align="left" prop="sourceRef" min-width="180" :show-overflow-tooltip="true" />
      <el-table-column label="Provider" align="center" prop="providerCode" min-width="140" :show-overflow-tooltip="true" />
      <el-table-column label="Prompt" align="center" prop="promptCode" min-width="150" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('sysAdmin.aiProvider.model')" align="center" prop="modelName" min-width="140" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('sysAdmin.common.status')" align="center" width="110">
        <template #default="scope">
          <el-tag :type="statusTagType(scope.row.status)">
            {{ formatStatus(scope.row.status) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="$t('sysAdmin.aiTask.totalToken')" align="center" min-width="120">
        <template #default="scope">{{ formatTokenCount(scope.row.totalTokenCount) }}</template>
      </el-table-column>
      <el-table-column :label="$t('sysAdmin.aiTask.duration')" align="center" min-width="110">
        <template #default="scope">{{ formatDuration(scope.row.durationMillis) }}</template>
      </el-table-column>
      <el-table-column :label="$t('sysAdmin.common.createTime')" align="center" prop="createTime" min-width="180">
        <template #default="scope">{{ parseTime(scope.row.createTime) }}</template>
      </el-table-column>
      <el-table-column :label="$t('sysAdmin.aiTask.errorMessage')" align="left" prop="errorMessage" min-width="240" :show-overflow-tooltip="true" />
      <!-- 操作列：固定在表格右侧不随横向滚动；PC 平铺不换行，移动端收纳为「更多」三点下拉 -->
      <el-table-column :label="$t('sysAdmin.common.operation')" align="center" fixed="right" :width="isMobile ? 70 : 160" class-name="small-padding fixed-width op-column">
        <template #default="scope">
          <template v-if="!isMobile">
            <el-button link type="primary" icon="View" @click="handleViewDetail(scope.row)" v-hasPermi="['system:aitaskexecution:query']">
              {{ $t('sysAdmin.aiProvider.detail') }}
            </el-button>
            <!-- 调用链入口：仅工单深度 AI 分析链路会写调用明细（MCP 工具调用 / LLM 逐轮），
                 其他任务类型（向量化/轻量AI/分类等）无明细不显示，避免无效按钮 -->
            <el-button
              v-if="scope.row.taskType === 'ticket_ai_analysis'"
              link
              type="primary"
              icon="DataLine"
              @click="openCallChainDialog(scope.row.executionId)"
              v-hasPermi="['system:aitaskexecution:query']"
            >
              {{ $t('sysAdmin.aiTask.callChain') }}
            </el-button>
          </template>
          <el-dropdown
            v-else
            trigger="click"
            @command="(command) => handleRowCommand(command, scope.row)"
          >
            <el-button link type="primary" icon="MoreFilled" :title="$t('sysAdmin.aiTask.moreActions')" :aria-label="$t('sysAdmin.aiTask.moreActions')" v-hasPermi="['system:aitaskexecution:query']" />
            <template #dropdown>
              <el-dropdown-menu>
                <el-dropdown-item command="detail">
                  <el-icon><View /></el-icon>{{ $t('sysAdmin.aiProvider.detail') }}
                </el-dropdown-item>
                <el-dropdown-item v-if="scope.row.taskType === 'ticket_ai_analysis'" command="callchain">
                  <el-icon><DataLine /></el-icon>{{ $t('sysAdmin.aiTask.callChain') }}
                </el-dropdown-item>
              </el-dropdown-menu>
            </template>
          </el-dropdown>
        </template>
      </el-table-column>
    </el-table>

    <pagination
      v-show="total > 0"
      :total="total"
      v-model:page="queryParams.pageNum"
      v-model:limit="queryParams.pageSize"
      @pagination="getList"
    />

    <el-drawer v-model="detailOpen" :title="$t('sysAdmin.aiTask.detailTitle')" size="720px" direction="rtl" append-to-body destroy-on-close>
      <el-descriptions :column="1" border>
        <el-descriptions-item label="ID">{{ detailData.executionId || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('sysAdmin.aiTask.taskType')">{{ formatTaskType(detailData.taskType) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('sysAdmin.aiTask.taskName')">{{ detailData.taskName || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('sysAdmin.aiTask.sourceType')">{{ formatSourceType(detailData.sourceType) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('sysAdmin.aiTask.sourceId')">{{ detailData.sourceId ?? '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('sysAdmin.aiTask.sourceRef')">{{ detailData.sourceRef || '-' }}</el-descriptions-item>
        <el-descriptions-item label="Provider">{{ detailData.providerCode || '-' }}</el-descriptions-item>
        <el-descriptions-item label="Prompt">{{ detailData.promptCode || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('sysAdmin.aiProvider.model')">{{ detailData.modelName || '-' }}</el-descriptions-item>
        <el-descriptions-item label="Base URL">{{ detailData.baseUrl || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('sysAdmin.common.status')">
          <el-tag :type="statusTagType(detailData.status)">{{ formatStatus(detailData.status) }}</el-tag>
        </el-descriptions-item>
        <el-descriptions-item :label="$t('sysAdmin.aiTask.totalToken')">{{ formatTokenCount(detailData.totalTokenCount) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('sysAdmin.aiTask.duration')">{{ formatDuration(detailData.durationMillis) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('sysAdmin.common.createTime')">{{ detailData.createTime ? parseTime(detailData.createTime) : '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('sysAdmin.common.updateTime')">{{ detailData.updateTime ? parseTime(detailData.updateTime) : '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('sysAdmin.aiTask.errorMessage')">{{ detailData.errorMessage || '-' }}</el-descriptions-item>
      </el-descriptions>

      <div class="audit-section">
        <div class="audit-title">{{ $t('sysAdmin.aiTask.requestPayload') }}</div>
        <pre class="audit-pre">{{ formatJson(detailData.requestPayload) }}</pre>
      </div>
      <div class="audit-section">
        <div class="audit-title">{{ $t('sysAdmin.aiTask.responsePayload') }}</div>
        <pre class="audit-pre">{{ formatJson(detailData.responsePayload) }}</pre>
      </div>
      <div class="audit-section">
        <div class="audit-title">{{ $t('sysAdmin.aiTask.responseText') }}</div>
        <pre class="audit-pre">{{ detailData.responseText || '-' }}</pre>
      </div>
      <div class="audit-section">
        <div class="audit-title">{{ $t('sysAdmin.aiTask.tokenUsage') }}</div>
        <pre class="audit-pre">{{ formatJson(detailData.tokenUsage) }}</pre>
      </div>

      <!-- 调用链入口：统一使用公用 AiCallChainDialog 弹窗，避免抽屉内嵌区块与弹窗双份实现漂移 -->
      <div class="audit-section">
        <div class="audit-title call-chain-title">
          <span>{{ $t('sysAdmin.aiTask.callChainDetail') }}</span>
          <el-button
            link
            type="primary"
            size="small"
            icon="DataLine"
            @click="openCallChainDialog(detailData.executionId)"
          >
            {{ $t('sysAdmin.aiTask.viewCallChain') }}
          </el-button>
        </div>
      </div>
    </el-drawer>

    <!-- 调用统计弹窗：按 MCP 工具 / 按模型 双维度聚合（懒加载，首次打开时请求）；PC 宽 95%、移动端宽 100% -->
    <el-dialog
      v-model="toolStatsOpen"
      :title="$t('sysAdmin.aiTask.callStats')"
      :width="statsDialogWidth"
      append-to-body
      destroy-on-close
      class="tool-stats-dialog"
    >
      <template #header>
        <div class="tool-stats-dialog__header">
          <span>{{ $t('sysAdmin.aiTask.callStats') }}</span>
          <el-tag v-if="toolStats.length" size="small" type="info" effect="plain" round>
            {{ $t('sysAdmin.aiTask.toolCallCount', { n: toolStatsTotal }) }}
          </el-tag>
          <el-tag v-if="modelStats.length" size="small" type="info" effect="plain" round>
            {{ $t('sysAdmin.aiTask.llmTurnCount', { n: modelStatsTotal }) }}
          </el-tag>
        </div>
      </template>
      <div v-if="toolStatsLoading" class="call-chain-loading" v-loading="true" />
      <template v-else>
        <el-tabs v-model="statsTab" class="tool-stats-tabs">
          <el-tab-pane :label="$t('sysAdmin.aiTask.tabByTool')" name="tool">
            <el-table v-if="toolStats.length" :data="toolStats" size="small">
              <el-table-column :label="$t('sysAdmin.aiTask.tool')" align="left" min-width="160">
                <template #default="scope">
                  <span class="tool-stats__tool">{{ formatToolName(scope.row.toolName) }}</span>
                  <span class="tool-stats__tool-en">{{ scope.row.toolName }}</span>
                </template>
              </el-table-column>
              <el-table-column :label="$t('sysAdmin.aiTask.callCount')" align="center" prop="total" width="100" />
              <el-table-column :label="$t('sysAdmin.aiTask.success')" align="center" prop="success" width="90" />
              <el-table-column :label="$t('sysAdmin.aiTask.failed')" align="center" width="90">
                <template #default="scope">
                  <span :class="{ 'tool-stats__danger': scope.row.failed > 0 }">{{ scope.row.failed }}</span>
                </template>
              </el-table-column>
              <el-table-column :label="$t('sysAdmin.aiTask.rejected')" align="center" width="90">
                <template #default="scope">
                  <span :class="{ 'tool-stats__warn': scope.row.rejected > 0 }">{{ scope.row.rejected }}</span>
                </template>
              </el-table-column>
              <el-table-column :label="$t('sysAdmin.aiTask.avgDuration')" align="center" width="110">
                <template #default="scope">{{ formatDuration(scope.row.avgDurationMs) }}</template>
              </el-table-column>
              <el-table-column :label="$t('sysAdmin.aiTask.successRate')" align="left" min-width="160">
                <template #default="scope">
                  <el-progress
                    :percentage="toolSuccessRate(scope.row)"
                    :color="toolSuccessRateColor(toolSuccessRate(scope.row))"
                    :stroke-width="10"
                  />
                </template>
              </el-table-column>
            </el-table>
            <el-empty v-else :description="$t('sysAdmin.aiTask.noToolStats')" :image-size="60" />
          </el-tab-pane>
          <el-tab-pane :label="$t('sysAdmin.aiTask.tabByModel')" name="model">
            <el-table v-if="modelStats.length" :data="modelStats" size="small">
              <el-table-column :label="$t('sysAdmin.aiProvider.model')" align="left" min-width="220">
                <template #default="scope">
                  <span class="tool-stats__tool">{{ scope.row.modelName }}</span>
                </template>
              </el-table-column>
              <el-table-column :label="$t('sysAdmin.aiTask.requestTurns')" align="center" prop="turns" width="110" />
              <el-table-column :label="$t('sysAdmin.aiTask.inputToken')" align="center" min-width="130">
                <template #default="scope">{{ formatTokenCount(scope.row.inputTokens) }}</template>
              </el-table-column>
              <el-table-column :label="$t('sysAdmin.aiTask.outputToken')" align="center" min-width="130">
                <template #default="scope">{{ formatTokenCount(scope.row.outputTokens) }}</template>
              </el-table-column>
              <el-table-column :label="$t('sysAdmin.aiTask.tokenShare')" align="left" min-width="160">
                <template #default="scope">
                  <el-progress
                    :percentage="modelTokenShare(scope.row)"
                    :color="'#409eff'"
                    :stroke-width="10"
                    :format="() => formatTokenCount(modelTokenTotal(scope.row))"
                  />
                </template>
              </el-table-column>
            </el-table>
            <el-empty v-else :description="$t('sysAdmin.aiTask.noModelStats')" :image-size="60" />
          </el-tab-pane>
        </el-tabs>
      </template>
    </el-dialog>

    <!-- 公用调用链明细弹窗：列表行按钮与详情抽屉共用 -->
    <AiCallChainDialog v-model="callChainOpen" :execution-id="callChainExecutionId" />
  </div>
</template>

<script setup name="AiTaskExecution">
import { DataLine, View } from '@element-plus/icons-vue'
import { parseTime } from '@/utils/ruoyi'
import useAppStore from '@/store/modules/app'
import {
  getAiModelTurnStats,
  getAiTaskExecution,
  getAiToolCallStats,
  listAiTaskExecution,
} from '@/api/system/aitaskexecution'
import { useI18n } from 'vue-i18n'

const { t } = useI18n()
const { proxy } = getCurrentInstance()

// 设备判定：操作列在移动端收纳为「更多」下拉，统计弹窗宽度按设备切换
const appStore = useAppStore()
const isMobile = computed(() => appStore.device === 'mobile')
// 调用统计弹窗宽度：PC 95%，移动端 100%
const statsDialogWidth = computed(() => (isMobile.value ? '100%' : '95%'))

// 任务类型枚举：与后端审计写入点保持一致（ticket_light_ai_service / ticket_ai_analysis_service /
// ticket_embedding_service / ticket_topic_stats_service / 自动分类链路），未知类型由 formatTaskType 兜底显示原值。
// label 为展示文案走 i18n，value 保持原样。
const taskTypeOptions = computed(() => [
  { label: t('sysAdmin.aiTask.typeSyncExtract'), value: 'ticket_sync_extract' },
  { label: t('sysAdmin.aiPrompt.catTranslate'), value: 'ticket_translate' },
  { label: t('sysAdmin.aiTask.typeStatClassify'), value: 'ticket_stat_classify' },
  { label: t('sysAdmin.aiTask.typeAutoClassify'), value: 'ticket_category_classify' },
  { label: t('sysAdmin.aiTask.typeKnowledgeExtract'), value: 'ticket_knowledge_extract' },
  { label: t('sysAdmin.aiTask.typeTitleSummary'), value: 'ticket_title_summary' },
  { label: t('sysAdmin.aiTask.typeTopicClassify'), value: 'ticket_topic_classify' },
  { label: t('sysAdmin.aiTask.typeAiAnalysis'), value: 'ticket_ai_analysis' },
  { label: t('sysAdmin.aiTask.typeEmbedding'), value: 'ticket_embedding' },
])

// 来源类型静态枚举：来源类型多由“同步场景 + 动作”拼接生成（如 external_sync_sync_extract），
// 动态部分由 SOURCE_SCENE_LABELS / SOURCE_ACTION_LABELS 规则解析。
const sourceTypeOptions = computed(() => [
  { label: t('sysAdmin.aiTask.srcTicket'), value: 'ticket' },
  { label: t('sysAdmin.aiTask.srcAiTest'), value: 'ai_test' },
  { label: t('sysAdmin.aiTask.srcAiAnalysis'), value: 'ai_analysis' },
  { label: t('sysAdmin.aiTask.srcFeishuTopic'), value: 'feishu_topic' },
  { label: t('sysAdmin.aiTask.srcBatchReclassify'), value: 'ticket_batch_reclassify' },
  { label: t('sysAdmin.aiTask.srcManualTranslate'), value: 'ticket_manual_translate' },
  { label: t('sysAdmin.aiTask.srcExternalSyncExtract'), value: 'external_sync_sync_extract' },
  { label: t('sysAdmin.aiTask.srcExternalAutoCategory'), value: 'external_sync_auto_category' },
  { label: t('sysAdmin.aiTask.srcExternalStatusChange'), value: 'external_sync_status_change_auto_category' },
  { label: t('sysAdmin.aiTask.srcBitableSyncExtract'), value: 'bitable_pull_sync_extract' },
  { label: t('sysAdmin.aiTask.srcBitableAutoCategory'), value: 'bitable_pull_auto_category' },
  { label: t('sysAdmin.aiTask.srcBitableStatusChange'), value: 'bitable_pull_status_change_auto_category' },
  { label: t('sysAdmin.aiTask.srcRemoteSyncExtract'), value: 'remote_pull_sync_extract' },
  { label: t('sysAdmin.aiTask.srcRemoteAutoCategory'), value: 'remote_pull_auto_category' },
  { label: t('sysAdmin.aiTask.srcRemoteStatusChange'), value: 'remote_pull_status_change_auto_category' },
])

// 来源类型中同步场景前缀的展示标签。
const SOURCE_SCENE_LABELS = computed(() => ({
  external_sync: t('sysAdmin.aiTask.sceneExternalSync'),
  bitable_pull: t('sysAdmin.aiTask.sceneBitablePull'),
  remote_pull: t('sysAdmin.aiTask.sceneRemotePull'),
}))

// 来源类型中动作后缀的展示标签，长后缀必须放在前面优先匹配。
const SOURCE_ACTION_LABELS = computed(() => [
  { suffix: 'status_change_auto_category', label: t('sysAdmin.aiTask.actionStatusChangeCategory') },
  { suffix: 'auto_category', label: t('sysAdmin.aiTask.actionAutoCategory') },
  { suffix: 'sync_extract', label: t('sysAdmin.aiTask.actionSyncExtract') },
])

const statusOptions = computed(() => [
  { label: t('sysAdmin.aiTask.statusPending'), value: 'pending' },
  { label: t('sysAdmin.aiTask.statusRunning'), value: 'running' },
  { label: t('sysAdmin.aiTask.statusSuccess'), value: 'success' },
  { label: t('sysAdmin.aiTask.statusFailed'), value: 'failed' },
  { label: t('sysAdmin.aiTask.statusSkipped'), value: 'skipped' },
  { label: t('sysAdmin.aiTask.statusCanceled'), value: 'canceled' },
  { label: t('sysAdmin.aiTask.statusReused'), value: 'reused' },
])

const executionList = ref([])
const loading = ref(false)
const showSearch = ref(true)
const total = ref(0)
const detailOpen = ref(false)
const detailData = ref({})
// 公用调用链弹窗状态：列表行按钮与详情抽屉按钮共用同一弹窗实例
const callChainOpen = ref(false)
const callChainExecutionId = ref('')
// 工具调用统计状态：弹窗内双 tab（按工具 / 按模型），首次打开时懒加载
const toolStatsOpen = ref(false)
const toolStatsLoading = ref(false)
const toolStats = ref([])
const modelStats = ref([])
const statsTab = ref('tool')
const toolStatsTotal = computed(() => toolStats.value.reduce((sum, row) => sum + (row.total || 0), 0))
const modelStatsTotal = computed(() => modelStats.value.reduce((sum, row) => sum + (row.turns || 0), 0))

const data = reactive({
  queryParams: {
    pageNum: 1,
    pageSize: 10,
    keyword: undefined,
    taskType: undefined,
    sourceType: undefined,
    providerCode: undefined,
    status: undefined,
  },
})

const { queryParams } = toRefs(data)

function formatTaskType(taskType) {
  const item = taskTypeOptions.value.find(row => row.value === taskType)
  return item ? item.label : taskType || '-'
}

function formatSourceType(sourceType) {
  if (!sourceType) return '-'
  const item = sourceTypeOptions.value.find(row => row.value === sourceType)
  if (item) return item.label
  // 规则兜底：{场景}_{动作} 拼接的来源类型解析为“场景-动作”展示文案，避免新增场景后再显示英文原值
  for (const [scene, sceneLabel] of Object.entries(SOURCE_SCENE_LABELS.value)) {
    if (!sourceType.startsWith(`${scene}_`)) continue
    for (const action of SOURCE_ACTION_LABELS.value) {
      if (sourceType === `${scene}_${action.suffix}`) {
        return `${sceneLabel}-${action.label}`
      }
    }
  }
  return sourceType
}

function formatStatus(status) {
  const item = statusOptions.value.find(row => row.value === status)
  return item ? item.label : status || '-'
}

function statusTagType(status) {
  if (status === 'success') return 'success'
  if (status === 'running' || status === 'pending') return 'warning'
  if (status === 'failed') return 'danger'
  if (status === 'reused') return 'success'
  return 'info'
}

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

function formatJson(value) {
  if (value === undefined || value === null || value === '') {
    return '-'
  }
  if (typeof value === 'string') {
    try {
      return JSON.stringify(JSON.parse(value), null, 2)
    } catch {
      return value
    }
  }
  try {
    return JSON.stringify(value, null, 2)
  } catch {
    return String(value)
  }
}

function getList() {
  loading.value = true
  listAiTaskExecution(queryParams.value)
    .then(response => {
      executionList.value = response.rows || []
      total.value = response.total || 0
    })
    .finally(() => {
      loading.value = false
    })
}

function handleQuery() {
  queryParams.value.pageNum = 1
  getList()
}

function resetQuery() {
  proxy.resetForm('queryRef')
  handleQuery()
}

function handleViewDetail(row) {
  getAiTaskExecution(row.executionId).then(response => {
    detailData.value = response.data || {}
    detailOpen.value = true
  })
}

// 打开公用调用链弹窗：记录 executionId 并显示
function openCallChainDialog(executionId) {
  if (!executionId) return
  callChainExecutionId.value = String(executionId)
  callChainOpen.value = true
}

// 移动端「更多」下拉命令分发：详情 / 调用链
function handleRowCommand(command, row) {
  if (command === 'detail') {
    handleViewDetail(row)
  } else if (command === 'callchain') {
    openCallChainDialog(row.executionId)
  }
}

// 打开调用统计弹窗：首次打开时并行请求工具聚合与模型聚合数据（懒加载只拉一次）
function openToolStatsDialog() {
  toolStatsOpen.value = true
  if (!toolStats.value.length && !modelStats.value.length && !toolStatsLoading.value) {
    loadToolStats()
  }
}

// 并行拉取 MCP 工具调用聚合与 LLM 逐轮聚合数据
function loadToolStats() {
  toolStatsLoading.value = true
  Promise.all([
    getAiToolCallStats().then(response => {
      toolStats.value = response.data?.rows || []
    }),
    getAiModelTurnStats().then(response => {
      modelStats.value = response.data?.rows || []
    }),
  ]).finally(() => {
    toolStatsLoading.value = false
  })
}

// 模型 token 占比进度条：该模型总 token / 全部模型总 token（百分比），无数据时 0
function modelTokenTotal(row) {
  return (Number(row.inputTokens || 0) + Number(row.outputTokens || 0))
}

function modelTokenShare(row) {
  const grandTotal = modelStats.value.reduce((sum, item) => sum + modelTokenTotal(item), 0)
  if (!grandTotal) return 0
  return Math.round((modelTokenTotal(row) / grandTotal) * 1000) / 10
}

function toolSuccessRate(row) {
  const total = Number(row.total || 0)
  if (!total) return 0
  return Math.round(((Number(row.success || 0) + Number(row.rejected || 0)) / total) * 1000) / 10
}

// 成功率进度条颜色：>=90% 绿、>=70% 橙、其余红
function toolSuccessRateColor(rate) {
  if (rate >= 90) return '#67c23a'
  if (rate >= 70) return '#e6a23c'
  return '#f56c6c'
}

// MCP工具名展示映射（与 client_new 注册的工具一一对应），未知工具显示原值。
// 仅统计表格使用；调用链时间线的同款映射已内聚到公用弹窗组件 AiCallChainDialog
const TOOL_NAME_LABELS = computed(() => ({
  pull_pos_logs: t('sysAdmin.aiTask.toolPullPosLogs'),
  get_pos_log_result: t('sysAdmin.aiTask.toolGetPosLogResult'),
  get_module_info: t('sysAdmin.aiTask.toolGetModuleInfo'),
  search_knowledge: t('sysAdmin.aiTask.toolSearchKnowledge'),
  get_database_schema: t('sysAdmin.aiTask.toolGetDatabaseSchema'),
  pull_backend_logs: t('sysAdmin.aiTask.toolPullBackendLogs'),
  list_datastore_sources: t('sysAdmin.aiTask.toolListDatastoreSources'),
  query_datastore: t('sysAdmin.aiTask.toolQueryDatastore'),
}))

function formatToolName(toolName) {
  return TOOL_NAME_LABELS.value[toolName] || toolName || '-'
}

getList()
</script>

<style scoped>
.audit-section {
  margin-top: 16px;
}

.audit-title {
  margin-bottom: 8px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.audit-pre {
  margin: 0;
  padding: 12px;
  border-radius: 8px;
  background: var(--el-fill-color-light);
  color: var(--el-text-color-regular);
  white-space: pre-wrap;
  word-break: break-word;
  max-height: 240px;
  overflow: auto;
}

/* ===== 调用链入口（时间线卡片样式已内聚到公用弹窗组件 AiCallChainDialog） ===== */
.call-chain-title {
  display: flex;
  align-items: center;
  gap: 8px;
}

.call-chain-loading {
  height: 120px;
}

/* ===== 调用统计弹窗 ===== */
/* 弹窗头部：标题 + 汇总标签横排 */
.tool-stats-dialog__header {
  display: flex;
  align-items: center;
  gap: 8px;
  font-size: 16px;
  font-weight: 600;
  color: var(--el-text-color-primary);
}

/* 移动端弹窗占满屏宽：去掉默认外边距与圆角。
   append-to-body 后弹窗根节点脱离组件 DOM 树，必须用 :global 命中 */
@media (max-width: 768px) {
  :global(.el-dialog.tool-stats-dialog) {
    margin: 0 !important;
    width: 100% !important;
    border-radius: 0;
  }
}

.tool-stats-tabs {
  padding: 0 4px 4px;
}

.tool-stats-tabs :deep(.el-tabs__header) {
  margin-bottom: 8px;
}

/* ===== 操作列 ===== */
/* PC 端操作按钮不换行，避免「详情 / 调用链」折行挤压。
   注意不能写成 .op-column :deep(.cell)：td 由 ElTable 内部渲染、不带本组件
   的 data-v 属性，scoped 选择器命中不了；必须从带 data-v 的根节点向下 :deep。
   text-overflow 须改 clip：默认 ellipsis 会在按钮被轻微裁切时把「…」叠在图标上。 */
.app-container :deep(.op-column .cell) {
  white-space: nowrap;
  text-overflow: clip;
}

.tool-stats__tool {
  font-weight: 600;
  color: var(--el-text-color-primary);
}

.tool-stats__tool-en {
  margin-left: 8px;
  font-family: ui-monospace, SFMono-Regular, Menlo, monospace;
  font-size: 12px;
  color: var(--el-text-color-secondary);
}

.tool-stats__danger {
  color: var(--el-color-danger);
  font-weight: 600;
}

.tool-stats__warn {
  color: var(--el-color-warning);
  font-weight: 600;
}
</style>
