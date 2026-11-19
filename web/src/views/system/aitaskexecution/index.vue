<template>
  <div class="app-container">
    <el-form :model="queryParams" ref="queryRef" :inline="true" v-show="showSearch" label-width="90px">
      <el-form-item label="关键字" prop="keyword">
        <el-input
          v-model="queryParams.keyword"
          placeholder="任务名/来源/错误信息"
          clearable
          style="width: 260px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item label="任务类型" prop="taskType">
        <el-select v-model="queryParams.taskType" placeholder="全部类型" clearable style="width: 180px">
          <el-option v-for="item in taskTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
      </el-form-item>
      <el-form-item label="来源类型" prop="sourceType">
        <el-select v-model="queryParams.sourceType" placeholder="全部来源" clearable style="width: 180px">
          <el-option v-for="item in sourceTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
      </el-form-item>
      <el-form-item label="Provider" prop="providerCode">
        <el-input v-model="queryParams.providerCode" placeholder="Provider编码" clearable style="width: 180px" />
      </el-form-item>
      <el-form-item label="状态" prop="status">
        <el-select v-model="queryParams.status" placeholder="全部状态" clearable style="width: 160px">
          <el-option v-for="item in statusOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">搜索</el-button>
        <el-button icon="Refresh" @click="resetQuery">重置</el-button>
      </el-form-item>
    </el-form>

    <el-row :gutter="10" class="mb8">
      <right-toolbar v-model:showSearch="showSearch" @queryTable="getList" />
    </el-row>

    <!-- 调用统计：按 MCP 工具 / 按模型 双维度聚合（懒加载） -->
    <div class="tool-stats-section">
      <div class="tool-stats-header" @click="toggleToolStats">
        <span class="tool-stats-header__title">
          <el-icon><DataLine /></el-icon>
          调用统计
        </span>
        <el-tag v-if="toolStats.length" size="small" type="info" effect="plain" round>
          工具 {{ toolStatsTotal }} 次
        </el-tag>
        <el-tag v-if="modelStats.length" size="small" type="info" effect="plain" round>
          LLM {{ modelStatsTotal }} 轮
        </el-tag>
        <el-icon class="tool-stats-header__arrow" :class="{ 'is-open': toolStatsOpen }">
          <ArrowDown />
        </el-icon>
      </div>
      <template v-if="toolStatsOpen">
        <div v-if="toolStatsLoading" class="call-chain-loading" v-loading="true" />
        <template v-else>
          <el-tabs v-model="statsTab" class="tool-stats-tabs">
            <el-tab-pane label="按 MCP 工具" name="tool">
              <el-table v-if="toolStats.length" :data="toolStats" size="small">
                <el-table-column label="工具" align="left" min-width="160">
                  <template #default="scope">
                    <span class="tool-stats__tool">{{ formatToolName(scope.row.toolName) }}</span>
                    <span class="tool-stats__tool-en">{{ scope.row.toolName }}</span>
                  </template>
                </el-table-column>
                <el-table-column label="调用次数" align="center" prop="total" width="100" />
                <el-table-column label="成功" align="center" prop="success" width="90" />
                <el-table-column label="失败" align="center" width="90">
                  <template #default="scope">
                    <span :class="{ 'tool-stats__danger': scope.row.failed > 0 }">{{ scope.row.failed }}</span>
                  </template>
                </el-table-column>
                <el-table-column label="被拒" align="center" width="90">
                  <template #default="scope">
                    <span :class="{ 'tool-stats__warn': scope.row.rejected > 0 }">{{ scope.row.rejected }}</span>
                  </template>
                </el-table-column>
                <el-table-column label="平均耗时" align="center" width="110">
                  <template #default="scope">{{ formatDuration(scope.row.avgDurationMs) }}</template>
                </el-table-column>
                <el-table-column label="成功率" align="left" min-width="160">
                  <template #default="scope">
                    <el-progress
                      :percentage="toolSuccessRate(scope.row)"
                      :color="toolSuccessRateColor(toolSuccessRate(scope.row))"
                      :stroke-width="10"
                    />
                  </template>
                </el-table-column>
              </el-table>
              <el-empty v-else description="暂无 MCP 工具调用记录" :image-size="60" />
            </el-tab-pane>
            <el-tab-pane label="按模型（LLM 请求）" name="model">
              <el-table v-if="modelStats.length" :data="modelStats" size="small">
                <el-table-column label="模型" align="left" min-width="220">
                  <template #default="scope">
                    <span class="tool-stats__tool">{{ scope.row.modelName }}</span>
                  </template>
                </el-table-column>
                <el-table-column label="请求轮次" align="center" prop="turns" width="110" />
                <el-table-column label="输入 Token" align="center" min-width="130">
                  <template #default="scope">{{ formatTokenCount(scope.row.inputTokens) }}</template>
                </el-table-column>
                <el-table-column label="输出 Token" align="center" min-width="130">
                  <template #default="scope">{{ formatTokenCount(scope.row.outputTokens) }}</template>
                </el-table-column>
                <el-table-column label="Token 占比" align="left" min-width="160">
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
              <el-empty v-else description="暂无 LLM 逐轮请求记录（需 Agent 升级后新任务产生）" :image-size="60" />
            </el-tab-pane>
          </el-tabs>
        </template>
      </template>
    </div>

    <el-table v-loading="loading" :data="executionList">
      <el-table-column label="ID" align="center" prop="executionId" width="100" />
      <el-table-column label="任务类型" align="center" prop="taskType" width="150">
        <template #default="scope">{{ formatTaskType(scope.row.taskType) }}</template>
      </el-table-column>
      <el-table-column label="任务名称" align="left" prop="taskName" min-width="180" :show-overflow-tooltip="true" />
      <el-table-column label="来源类型" align="center" prop="sourceType" width="120">
        <template #default="scope">{{ formatSourceType(scope.row.sourceType) }}</template>
      </el-table-column>
      <el-table-column label="来源引用" align="left" prop="sourceRef" min-width="180" :show-overflow-tooltip="true" />
      <el-table-column label="Provider" align="center" prop="providerCode" min-width="140" :show-overflow-tooltip="true" />
      <el-table-column label="Prompt" align="center" prop="promptCode" min-width="150" :show-overflow-tooltip="true" />
      <el-table-column label="模型" align="center" prop="modelName" min-width="140" :show-overflow-tooltip="true" />
      <el-table-column label="状态" align="center" width="110">
        <template #default="scope">
          <el-tag :type="statusTagType(scope.row.status)">
            {{ formatStatus(scope.row.status) }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column label="总 Token" align="center" min-width="120">
        <template #default="scope">{{ formatTokenCount(scope.row.totalTokenCount) }}</template>
      </el-table-column>
      <el-table-column label="执行时长" align="center" min-width="110">
        <template #default="scope">{{ formatDuration(scope.row.durationMillis) }}</template>
      </el-table-column>
      <el-table-column label="创建时间" align="center" prop="createTime" min-width="180">
        <template #default="scope">{{ parseTime(scope.row.createTime) }}</template>
      </el-table-column>
      <el-table-column label="错误信息" align="left" prop="errorMessage" min-width="240" :show-overflow-tooltip="true" />
      <el-table-column label="操作" align="center" width="100" class-name="small-padding fixed-width">
        <template #default="scope">
          <el-button link type="primary" icon="View" @click="handleViewDetail(scope.row)" v-hasPermi="['system:aitaskexecution:query']">
            详情
          </el-button>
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

    <el-drawer v-model="detailOpen" title="AI 执行审计详情" size="720px" direction="rtl" append-to-body destroy-on-close>
      <el-descriptions :column="1" border>
        <el-descriptions-item label="ID">{{ detailData.executionId || '-' }}</el-descriptions-item>
        <el-descriptions-item label="任务类型">{{ formatTaskType(detailData.taskType) }}</el-descriptions-item>
        <el-descriptions-item label="任务名称">{{ detailData.taskName || '-' }}</el-descriptions-item>
        <el-descriptions-item label="来源类型">{{ formatSourceType(detailData.sourceType) }}</el-descriptions-item>
        <el-descriptions-item label="来源ID">{{ detailData.sourceId ?? '-' }}</el-descriptions-item>
        <el-descriptions-item label="来源引用">{{ detailData.sourceRef || '-' }}</el-descriptions-item>
        <el-descriptions-item label="Provider">{{ detailData.providerCode || '-' }}</el-descriptions-item>
        <el-descriptions-item label="Prompt">{{ detailData.promptCode || '-' }}</el-descriptions-item>
        <el-descriptions-item label="模型">{{ detailData.modelName || '-' }}</el-descriptions-item>
        <el-descriptions-item label="Base URL">{{ detailData.baseUrl || '-' }}</el-descriptions-item>
        <el-descriptions-item label="状态">
          <el-tag :type="statusTagType(detailData.status)">{{ formatStatus(detailData.status) }}</el-tag>
        </el-descriptions-item>
        <el-descriptions-item label="总 Token">{{ formatTokenCount(detailData.totalTokenCount) }}</el-descriptions-item>
        <el-descriptions-item label="执行时长">{{ formatDuration(detailData.durationMillis) }}</el-descriptions-item>
        <el-descriptions-item label="创建时间">{{ detailData.createTime ? parseTime(detailData.createTime) : '-' }}</el-descriptions-item>
        <el-descriptions-item label="更新时间">{{ detailData.updateTime ? parseTime(detailData.updateTime) : '-' }}</el-descriptions-item>
        <el-descriptions-item label="错误信息">{{ detailData.errorMessage || '-' }}</el-descriptions-item>
      </el-descriptions>

      <div class="audit-section">
        <div class="audit-title">请求载荷</div>
        <pre class="audit-pre">{{ formatJson(detailData.requestPayload) }}</pre>
      </div>
      <div class="audit-section">
        <div class="audit-title">响应载荷</div>
        <pre class="audit-pre">{{ formatJson(detailData.responsePayload) }}</pre>
      </div>
      <div class="audit-section">
        <div class="audit-title">原始响应文本</div>
        <pre class="audit-pre">{{ detailData.responseText || '-' }}</pre>
      </div>
      <div class="audit-section">
        <div class="audit-title">Token 用量</div>
        <pre class="audit-pre">{{ formatJson(detailData.tokenUsage) }}</pre>
      </div>

      <!-- 调用链时间线：本次分析过程中 AI 发起的全部 MCP 工具调用（按时间升序） -->
      <div class="audit-section">
        <div class="audit-title call-chain-title">
          <span>调用链明细</span>
          <el-tag v-if="callRecords.length" size="small" type="info" effect="plain" round>
            {{ callRecords.length }} 次调用
          </el-tag>
          <el-button
            link
            type="primary"
            size="small"
            :loading="callRecordsLoading"
            @click="toggleCallRecords"
          >
            {{ callRecordsOpen ? '收起' : '展开' }}
          </el-button>
        </div>
        <template v-if="callRecordsOpen">
          <div v-if="callRecordsLoading" class="call-chain-loading" v-loading="true" />
          <el-empty
            v-else-if="!callRecords.length"
            description="本次分析未产生工具调用记录"
            :image-size="64"
          />
          <el-timeline v-else class="call-chain-timeline">
            <el-timeline-item
              v-for="record in callRecords"
              :key="record.id"
              :type="callStatusDotType(record.resultStatus)"
              :hollow="false"
              :timestamp="formatCallTime(record.calledAt)"
              placement="top"
            >
              <div class="call-card" :class="'call-card--' + record.resultStatus">
                <div class="call-card__header">
                  <span class="call-card__seq">{{ record.callType === 'llm_turn' ? 'L' + record.callSeq : '#' + record.callSeq }}</span>
                  <span class="call-card__tool">{{ formatCallTitle(record) }}</span>
                  <el-tag size="small" :type="callStatusTagType(record.resultStatus)" effect="light" round>
                    {{ formatCallStatus(record.resultStatus) }}
                  </el-tag>
                  <span v-if="record.callType === 'llm_turn'" class="call-card__tokens">
                    ↑{{ formatTokenCount(record.inputTokens) }} / ↓{{ formatTokenCount(record.outputTokens) }}
                  </span>
                  <span v-else class="call-card__duration">{{ formatDuration(record.durationMs) }}</span>
                </div>
                <div v-if="record.rejectReason" class="call-card__reason">
                  拒绝原因：{{ record.rejectReason }}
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
                  <el-collapse-item title="参数 / 结果摘要" name="digest">
                    <pre class="call-card__pre">{{ record.requestDigest || '（无参数）' }}</pre>
                    <pre v-if="record.resultSummary" class="call-card__pre">{{ record.resultSummary }}</pre>
                  </el-collapse-item>
                </el-collapse>
              </div>
            </el-timeline-item>
          </el-timeline>
        </template>
      </div>
    </el-drawer>
  </div>
</template>

<script setup name="AiTaskExecution">
import { ArrowDown, DataLine } from '@element-plus/icons-vue'
import { parseTime } from '@/utils/ruoyi'
import { useRoute } from 'vue-router'
import { watch } from 'vue'
import {
  getAiCallRecords,
  getAiModelTurnStats,
  getAiTaskExecution,
  getAiToolCallStats,
  listAiTaskExecution,
} from '@/api/system/aitaskexecution'

const { proxy } = getCurrentInstance()

// 任务类型枚举：与后端审计写入点保持一致（ticket_light_ai_service / ticket_ai_analysis_service /
// ticket_embedding_service / ticket_topic_stats_service / 自动分类链路），未知类型由 formatTaskType 兜底显示原值。
const taskTypeOptions = [
  { label: '同步统一提取', value: 'ticket_sync_extract' },
  { label: '翻译', value: 'ticket_translate' },
  { label: '分类统计', value: 'ticket_stat_classify' },
  { label: '自动分类', value: 'ticket_category_classify' },
  { label: '知识提炼', value: 'ticket_knowledge_extract' },
  { label: '标题总结', value: 'ticket_title_summary' },
  { label: '专题分类批次', value: 'ticket_topic_classify' },
  { label: '工单AI分析', value: 'ticket_ai_analysis' },
  { label: '向量化Embedding', value: 'ticket_embedding' },
]

// 来源类型静态枚举：来源类型多由“同步场景 + 动作”拼接生成（如 external_sync_sync_extract），
// 动态部分由 SOURCE_SCENE_LABELS / SOURCE_ACTION_LABELS 规则解析。
const sourceTypeOptions = [
  { label: '工单', value: 'ticket' },
  { label: 'AI测试', value: 'ai_test' },
  { label: 'AI分析', value: 'ai_analysis' },
  { label: '飞书专题', value: 'feishu_topic' },
  { label: '批量重分类', value: 'ticket_batch_reclassify' },
  { label: '手动翻译', value: 'ticket_manual_translate' },
  { label: '外部同步-统一提取', value: 'external_sync_sync_extract' },
  { label: '外部同步-自动分类', value: 'external_sync_auto_category' },
  { label: '外部同步-状态变更自动分类', value: 'external_sync_status_change_auto_category' },
  { label: '多维表格同步-统一提取', value: 'bitable_pull_sync_extract' },
  { label: '多维表格同步-自动分类', value: 'bitable_pull_auto_category' },
  { label: '多维表格同步-状态变更自动分类', value: 'bitable_pull_status_change_auto_category' },
  { label: '远程同步-统一提取', value: 'remote_pull_sync_extract' },
  { label: '远程同步-自动分类', value: 'remote_pull_auto_category' },
  { label: '远程同步-状态变更自动分类', value: 'remote_pull_status_change_auto_category' },
]

// 来源类型中同步场景前缀的中文标签。
const SOURCE_SCENE_LABELS = {
  external_sync: '外部同步',
  bitable_pull: '多维表格同步',
  remote_pull: '远程同步',
}

// 来源类型中动作后缀的中文标签，长后缀必须放在前面优先匹配。
const SOURCE_ACTION_LABELS = [
  { suffix: 'status_change_auto_category', label: '状态变更自动分类' },
  { suffix: 'auto_category', label: '自动分类' },
  { suffix: 'sync_extract', label: '统一提取' },
]

const statusOptions = [
  { label: '待执行', value: 'pending' },
  { label: '执行中', value: 'running' },
  { label: '成功', value: 'success' },
  { label: '失败', value: 'failed' },
  { label: '跳过', value: 'skipped' },
  { label: '已取消（重复请求）', value: 'canceled' },
  { label: '复用历史结果', value: 'reused' },
]

const executionList = ref([])
const loading = ref(false)
const showSearch = ref(true)
const total = ref(0)
const detailOpen = ref(false)
const detailData = ref({})
// 调用链时间线状态：随详情打开懒加载，切换详情时重置
const callRecordsOpen = ref(false)
const callRecordsLoading = ref(false)
const callRecords = ref([])
// 工具调用统计状态：列表页懒加载区块（双 tab：按工具 / 按模型）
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
  const item = taskTypeOptions.find(row => row.value === taskType)
  return item ? item.label : taskType || '-'
}

function formatSourceType(sourceType) {
  if (!sourceType) return '-'
  const item = sourceTypeOptions.find(row => row.value === sourceType)
  if (item) return item.label
  // 规则兜底：{场景}_{动作} 拼接的来源类型解析为“场景-动作”中文，避免新增场景后再显示英文原值
  for (const [scene, sceneLabel] of Object.entries(SOURCE_SCENE_LABELS)) {
    if (!sourceType.startsWith(`${scene}_`)) continue
    for (const action of SOURCE_ACTION_LABELS) {
      if (sourceType === `${scene}_${action.suffix}`) {
        return `${sceneLabel}-${action.label}`
      }
    }
  }
  return sourceType
}

function formatStatus(status) {
  const item = statusOptions.find(row => row.value === status)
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
  // 重置调用链状态：默认收起，展开时再懒加载
  callRecordsOpen.value = false
  callRecords.value = []
  getAiTaskExecution(row.executionId).then(response => {
    detailData.value = response.data || {}
    detailOpen.value = true
  })
}

// 展开/收起调用链时间线：首次展开时请求明细
function toggleCallRecords() {
  callRecordsOpen.value = !callRecordsOpen.value
  if (callRecordsOpen.value && !callRecords.value.length) {
    loadCallRecords()
  }
}

function loadCallRecords() {
  if (!detailData.value.executionId) return
  callRecordsLoading.value = true
  getAiCallRecords(detailData.value.executionId)
    .then(response => {
      callRecords.value = response.data?.rows || []
    })
    .finally(() => {
      callRecordsLoading.value = false
    })
}

// 展开/收起调用统计：首次展开时并行请求工具聚合与模型聚合数据
function toggleToolStats() {
  toolStatsOpen.value = !toolStatsOpen.value
  if (toolStatsOpen.value && !toolStats.value.length && !modelStats.value.length && !toolStatsLoading.value) {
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

// MCP工具名中文映射（与 client_new 注册的工具一一对应），未知工具显示原值
const TOOL_NAME_LABELS = {
  pull_pos_logs: '拉取POS日志',
  get_pos_log_result: '获取POS拉取结果',
  get_module_info: '获取模块上下文',
  search_knowledge: '检索排查知识',
  get_database_schema: '查询字段字典',
  pull_backend_logs: '后端日志探查',
  list_datastore_sources: '数据源清单',
  query_datastore: '数据库只读查询',
}

function formatToolName(toolName) {
  return TOOL_NAME_LABELS[toolName] || toolName || '-'
}

// 调用标题：llm_turn 显示模型名+轮次，mcp_tool 显示工具中文名
function formatCallTitle(record) {
  if (record.callType === 'llm_turn') {
    const model = record.modelName || '未知模型'
    return `LLM 请求 · ${model}`
  }
  return formatToolName(record.toolName)
}

function formatCallStatus(status) {
  if (status === 'success') return '成功'
  if (status === 'failed') return '失败'
  if (status === 'rejected') return '被拒'
  return status || '-'
}

function callStatusTagType(status) {
  if (status === 'success') return 'success'
  if (status === 'failed') return 'danger'
  if (status === 'rejected') return 'warning'
  return 'info'
}

function callStatusDotType(status) {
  if (status === 'success') return 'success'
  if (status === 'failed') return 'danger'
  if (status === 'rejected') return 'warning'
  return 'info'
}

function formatCallTime(value) {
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

getList()

// 支持外部入口跳转：工单详情 AI 任务历史"调用链"按钮携带 executionId 进入时自动展开详情与调用链时间线。
// 用 watch 而非 setup 一次性读取：页面在 tagsView keep-alive 下被缓存后再次进入不会重新执行 setup，
// watch 才能响应第二次及以后的跳转（executionId 变化时重新展开对应记录）。
const route = useRoute()
function openDetailFromQuery(executionId) {
  if (!executionId) return
  getAiTaskExecution(String(executionId)).then(response => {
    callRecordsOpen.value = true
    detailData.value = response.data || {}
    detailOpen.value = true
    // 详情就绪后加载调用链明细（展开态下直接拉取）
    loadCallRecords()
  })
}
// 立即处理一次（首次进入，含刷新场景）
openDetailFromQuery(route.query.executionId)
// keep-alive 缓存期间 query 变化时再次处理
watch(
  () => route.query.executionId,
  value => openDetailFromQuery(value),
)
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

/* ===== 调用链时间线 ===== */
.call-chain-title {
  display: flex;
  align-items: center;
  gap: 8px;
}

.call-chain-loading {
  height: 120px;
}

.call-chain-timeline {
  padding-left: 4px;
  margin-top: 4px;
}

/* 调用卡片：圆角浅底卡片，按结果状态着左边框强调色 */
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

/* 指标条：结果摘要的标量键值平铺为小胶囊 */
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
/* ===== 工具调用统计 ===== */
.tool-stats-section {
  margin-bottom: 12px;
  border: 1px solid var(--el-border-color-lighter);
  border-radius: 10px;
  background: var(--el-bg-color);
  overflow: hidden;
}

.tool-stats-header {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 10px 16px;
  cursor: pointer;
  user-select: none;
  background: var(--el-fill-color-light);
  transition: background 0.2s ease;
}

.tool-stats-header:hover {
  background: var(--el-fill-color);
}

.tool-stats-header__title {
  display: inline-flex;
  align-items: center;
  gap: 6px;
  font-weight: 600;
  font-size: 14px;
  color: var(--el-text-color-primary);
}

.tool-stats-header__arrow {
  margin-left: auto;
  transition: transform 0.2s ease;
  color: var(--el-text-color-secondary);
}

.tool-stats-header__arrow.is-open {
  transform: rotate(180deg);
}

.tool-stats-tabs {
  padding: 0 16px 8px;
}

.tool-stats-tabs :deep(.el-tabs__header) {
  margin-bottom: 8px;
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
