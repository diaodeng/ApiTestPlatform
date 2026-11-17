<template>
  <el-drawer
    v-model="visible"
    :title="detail.issueNo || detail.title || '问题实例详情'"
    size="78%"
    append-to-body
    @closed="handleClosed"
  >
    <el-skeleton :loading="detailLoading" animated :rows="8">
      <template #default>
        <el-descriptions :column="3" border>
          <el-descriptions-item label="问题编号">{{ detail.issueNo || '-' }}</el-descriptions-item>
          <el-descriptions-item label="状态">
            <el-tag :type="getIssueStatusTagType(detail.status)">{{ formatIssueStatus(detail.status) }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item label="影响工单数">{{ detail.affectedTicketCount ?? 0 }}</el-descriptions-item>
          <el-descriptions-item label="标题" :span="2">{{ detail.title || '-' }}</el-descriptions-item>
          <el-descriptions-item label="严重等级">{{ detail.severity || '-' }}</el-descriptions-item>
          <el-descriptions-item label="项目">{{ detail.projectName || '-' }}</el-descriptions-item>
          <el-descriptions-item label="模块">{{ detail.moduleName || '-' }}</el-descriptions-item>
          <el-descriptions-item label="根因分类">{{ formatStatOption(rootCauseTypeOptions, detail.rootCauseType) }}</el-descriptions-item>
          <el-descriptions-item label="细分问题">{{ detail.problemPatternName || '-' }}</el-descriptions-item>
          <el-descriptions-item label="负责人">{{ detail.ownerName || '-' }}</el-descriptions-item>
          <el-descriptions-item label="首张工单">
            <el-link v-if="detail.firstTicketNo" type="primary" @click="openTicketDetail(detail.firstTicketId)">
              {{ detail.firstTicketNo }}
            </el-link>
            <span v-else>-</span>
          </el-descriptions-item>
          <el-descriptions-item label="创建时间">{{ parseTime(detail.createTime) }}</el-descriptions-item>
          <el-descriptions-item label="更新时间">{{ parseTime(detail.updateTime) }}</el-descriptions-item>
          <el-descriptions-item label="摘要" :span="3">{{ detail.summary || '-' }}</el-descriptions-item>
        </el-descriptions>

        <!-- 主归因（绑定工单）与工单间辅助关系（补充关系）按操作频次分 tab 展示 -->
        <el-tabs v-model="activeTab" class="issue-detail-tabs mt16">
          <!-- Tab1 工单绑定：绑定表单在上（操作入口），已绑定列表在下（结果） -->
          <el-tab-pane label="绑定工单" name="tickets">
            <el-card shadow="never" class="issue-panel">
              <template #header>
                <span>绑定已有工单</span>
              </template>
              <el-form :inline="true" :model="bindForm" label-width="90px">
                <el-form-item label="工单号">
                  <el-select
                    v-model="bindForm.ticketNos"
                    multiple
                    filterable
                    remote
                    reserve-keyword
                    clearable
                    collapse-tags
                    collapse-tags-tooltip
                    placeholder="输入工单号或标题搜索（可多选）"
                    :remote-method="searchBindTickets"
                    :loading="ticketOptionLoading"
                    style="width: 340px"
                    @focus="searchBindTickets(bindForm.ticketNos?.[0] || '')"
                  >
                    <el-option
                      v-for="item in ticketOptions"
                      :key="item.ticketId"
                      :label="formatTicketOption(item)"
                      :value="item.ticketNo"
                    />
                  </el-select>
                </el-form-item>
                <el-form-item label="归因类型">
                  <el-select v-model="bindForm.relationType" style="width: 160px">
                    <el-option v-for="item in relationTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
                  </el-select>
                </el-form-item>
                <el-form-item label="已确认">
                  <el-switch v-model="bindForm.confirmed" />
                </el-form-item>
                <el-form-item label="备注">
                  <el-input v-model="bindForm.remark" placeholder="可选" style="width: 260px" />
                </el-form-item>
                <el-form-item>
                  <el-button type="primary" :loading="binding" @click="handleBindTicket">绑定到当前问题</el-button>
                </el-form-item>
              </el-form>
            </el-card>

            <el-card shadow="never" class="issue-panel mt16">
              <template #header>
                <span>绑定工单</span>
              </template>
              <el-table :data="detail.tickets || []" row-key="ticketId" empty-text="暂无绑定工单">
                <el-table-column label="工单编号" prop="ticketNo" width="180" show-overflow-tooltip />
                <el-table-column label="标题" prop="title" min-width="220" show-overflow-tooltip />
                <el-table-column label="所属门店" min-width="140" show-overflow-tooltip>
                  <template #default="scope">
                    <!-- 门店取自工单扩展字段（外部同步快照/日志拉取提示），手工创建或未同步的工单无此数据 -->
                    {{ scope.row.storeName || scope.row.storeId || '-' }}
                  </template>
                </el-table-column>
                <el-table-column label="状态" prop="status" width="120">
                  <template #default="scope">
                    <el-tag :type="getTicketStatusTagType(scope.row.status)">{{ formatTicketStatus(scope.row.status) }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="发生版本" prop="affectedVersion" width="130" show-overflow-tooltip />
                <el-table-column label="计划修复版本" prop="plannedFixVersion" width="130" show-overflow-tooltip />
                <el-table-column label="实际修复版本" prop="fixedVersion" width="130" show-overflow-tooltip />
                <el-table-column label="实际发版版本" prop="releasedVersion" width="130" show-overflow-tooltip />
                <el-table-column label="当前处理人" prop="currentAssigneeName" min-width="140" show-overflow-tooltip />
                <el-table-column label="提交时间" prop="submitTime" width="170">
                  <template #default="scope">{{ parseTime(scope.row.submitTime) }}</template>
                </el-table-column>
                <el-table-column label="操作" width="260" fixed="right">
                  <template #default="scope">
                    <el-button link type="primary" icon="View" @click="openTicketDetail(scope.row.ticketId)">
                      打开工单
                    </el-button>
                    <el-button
                      v-if="resolveTicketDetailUrl(scope.row)"
                      link
                      type="primary"
                      icon="Link"
                      @click="openExternalTicketLink(scope.row)"
                    >
                      外部地址
                    </el-button>
                    <el-button
                      link
                      type="danger"
                      icon="Delete"
                      @click="handleUnbindTicket(scope.row.ticketId)"
                      v-hasPermi="['ticket:issue:remove']"
                    >
                      解绑
                    </el-button>
                  </template>
                </el-table-column>
              </el-table>
            </el-card>
          </el-tab-pane>

          <!-- Tab2 补充关系：关系维护表单在上，关系列表在下 -->
          <el-tab-pane label="补充关系" name="relations">
            <el-card shadow="never" class="issue-panel">
              <template #header>
                <span>补充关系维护</span>
              </template>
              <el-alert
                v-if="(detail.tickets || []).length < 2"
                title="当前问题实例下的工单少于 2 个，建议先绑定更多工单后再维护补充关系。"
                type="info"
                show-icon
                class="mb12"
              />
              <el-form :inline="true" :model="relationForm" label-width="90px">
                <el-form-item label="源工单">
                  <el-select v-model="relationForm.sourceTicketId" filterable placeholder="请选择" style="width: 220px">
                    <el-option
                      v-for="item in detailTicketOptions"
                      :key="item.ticketId"
                      :label="item.label"
                      :value="item.ticketId"
                    />
                  </el-select>
                </el-form-item>
                <el-form-item label="目标工单">
                  <el-select v-model="relationForm.targetTicketId" filterable placeholder="请选择" style="width: 220px">
                    <el-option
                      v-for="item in detailTicketOptions"
                      :key="item.ticketId"
                      :label="item.label"
                      :value="item.ticketId"
                    />
                  </el-select>
                </el-form-item>
                <el-form-item label="关系类型">
                  <el-select v-model="relationForm.relationType" style="width: 150px">
                    <el-option v-for="item in relationTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
                  </el-select>
                </el-form-item>
                <el-form-item label="置信度">
                  <el-input-number v-model="relationForm.confidence" :min="0" :max="1" :step="0.05" :precision="2" style="width: 160px" />
                </el-form-item>
                <el-form-item label="来源">
                  <el-select v-model="relationForm.source" style="width: 140px">
                    <el-option v-for="item in relationSourceOptions" :key="item.value" :label="item.label" :value="item.value" />
                  </el-select>
                </el-form-item>
                <el-form-item label="确认">
                  <el-switch v-model="relationForm.confirmed" />
                </el-form-item>
                <el-form-item label="备注">
                  <el-input v-model="relationForm.remark" placeholder="可选" style="width: 260px" />
                </el-form-item>
                <el-form-item>
                  <el-button type="primary" :loading="relationSaving" @click="handleAddRelation">新增关系</el-button>
                </el-form-item>
              </el-form>
            </el-card>

            <el-card shadow="never" class="issue-panel mt16">
              <template #header>
                <span>补充关系列表</span>
              </template>
              <el-table :data="detail.relations || []" row-key="relationId" empty-text="暂无补充关系">
                <el-table-column label="关系类型" prop="relationType" width="120">
                  <template #default="scope">{{ formatRelationType(scope.row.relationType) }}</template>
                </el-table-column>
                <el-table-column label="源工单" min-width="220">
                  <template #default="scope">{{ formatRelationTicket(scope.row.sourceTicketNo, scope.row.sourceTicketTitle) }}</template>
                </el-table-column>
                <el-table-column label="目标工单" min-width="220">
                  <template #default="scope">{{ formatRelationTicket(scope.row.targetTicketNo, scope.row.targetTicketTitle) }}</template>
                </el-table-column>
                <el-table-column label="置信度" width="100" align="center">
                  <template #default="scope">{{ formatConfidence(scope.row.confidence) }}</template>
                </el-table-column>
                <el-table-column label="来源" width="130" align="center">
                  <template #default="scope">
                    <el-tag v-if="formatRelationSource(scope.row) === 'attribution'" type="info" size="small">归因留痕</el-tag>
                    <span v-else>{{ scope.row.source || '-' }}</span>
                  </template>
                </el-table-column>
                <el-table-column label="确认" width="90" align="center">
                  <template #default="scope">
                    <el-tag :type="scope.row.confirmed ? 'success' : 'warning'">{{ scope.row.confirmed ? '已确认' : '待确认' }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column label="备注" prop="remark" min-width="160" show-overflow-tooltip />
                <el-table-column label="操作" width="170" fixed="right">
                  <template #default="scope">
                    <el-button
                      v-if="!scope.row.confirmed"
                      link
                      type="primary"
                      icon="Check"
                      @click="handleConfirmRelation(scope.row.relationId)"
                      v-hasPermi="['ticket:relation:edit']"
                    >
                      确认
                    </el-button>
                    <el-button
                      link
                      type="danger"
                      icon="Delete"
                      @click="handleDeleteRelation(scope.row.relationId)"
                      v-hasPermi="['ticket:relation:remove']"
                    >
                      删除
                    </el-button>
                  </template>
                </el-table-column>
              </el-table>
            </el-card>
          </el-tab-pane>
        </el-tabs>
      </template>
    </el-skeleton>
  </el-drawer>
</template>

<script setup name="TicketIssueDetailDrawer">
import {
  addTicketRelation,
  batchBindTicketIssues,
  confirmTicketRelation,
  delTicketRelation,
  getTicketIssue,
  searchTicketIssueTicketOptions,
  unbindTicketIssue,
} from '@/api/ticket/ticket'
import { resolveTicketDetailUrl } from '../constants'
import { useWorkflow } from '../hooks/useWorkflow'
import { useOptions } from '../hooks/useOptions'

const props = defineProps({
  // 是否打开抽屉（v-model）
  modelValue: {
    type: Boolean,
    default: false,
  },
  // 要展示的问题实例ID；雪花ID超出JS安全整数范围时后端以字符串透传，保持字符串不做 Number() 转换
  issueId: {
    type: [String, Number],
    default: '',
  },
})

const emit = defineEmits(['update:modelValue', 'update:issueId', 'changed'])

const { proxy } = getCurrentInstance()
// 根因分类统计枚举选项：把存储的 code 转成中文文案展示
const { rootCauseTypeOptions, loadStatClassificationOptions, formatStatOption } = useOptions()
loadStatClassificationOptions()

const detailLoading = ref(false)
const binding = ref(false)
const ticketOptionLoading = ref(false)
const ticketOptions = ref([])
const relationSaving = ref(false)
const detail = ref({})
// 详情抽屉 tab：tickets=绑定工单（默认），relations=补充关系
const activeTab = ref('tickets')

const bindForm = ref(createDefaultBindForm())
const relationForm = ref(createDefaultRelationForm())

// 工单状态选项：合并自定义工作流状态节点，用于把绑定工单的状态 code 转成状态名称
// useWorkflow 的流转规则依赖"当前工单状态"，本组件不使用流转，仅取状态选项，传空 ref 即可
const { ticketStatusOptions, loadWorkflowConfig } = useWorkflow(ref(''))

const issueStatusOptions = [
  { label: '未开始', value: 'open', type: 'info' },
  { label: '处理中', value: 'processing', type: 'warning' },
  { label: '已解决', value: 'resolved', type: 'success' },
  { label: '已关闭', value: 'closed', type: 'success' },
]

const relationTypeOptions = [
  { label: '主归因', value: 'primary' },
  { label: '相似确认', value: 'similar' },
  { label: '重复工单', value: 'duplicate' },
  { label: '相关工单', value: 'related' },
  { label: '手工归因', value: 'manual' },
]

const relationSourceOptions = [
  { label: '手工', value: 'manual' },
  { label: 'AI', value: 'ai' },
  { label: '系统', value: 'system' },
]

const visible = computed({
  get: () => props.modelValue,
  set: (value) => emit('update:modelValue', value),
})

const detailTicketOptions = computed(() =>
  (detail.value.tickets || []).map((item) => ({
    // 雪花ID以字符串形式参与比较与提交，避免 Number() 转换丢精度
    ticketId: String(item.ticketId || item.ticket_id || '').trim(),
    label: `${item.ticketNo || item.ticket_no || item.ticketId} ${item.title || ''}`.trim(),
  }))
)

function createDefaultBindForm() {
  return {
    // 多选工单号列表：搜索结果已排除当前问题实例下已绑定的工单
    ticketNos: [],
    relationType: 'manual',
    confirmed: true,
    remark: '',
  }
}

function createDefaultRelationForm() {
  return {
    sourceTicketId: undefined,
    targetTicketId: undefined,
    relationType: 'related',
    confidence: 0.8,
    source: 'manual',
    confirmed: false,
    remark: '',
  }
}

function getIssueStatusTagType(value) {
  const item = issueStatusOptions.find((row) => row.value === String(value || '').trim())
  return item?.type || 'info'
}

function formatIssueStatus(value) {
  const item = issueStatusOptions.find((row) => row.value === String(value || '').trim())
  return item?.label || value || '-'
}

/**
 * 将绑定工单的状态 code 转成状态名称。
 * 优先匹配自定义工作流状态节点名称，未匹配到时回退默认枚举，仍无结果则原样展示。
 */
function formatTicketStatus(value) {
  const statusValue = String(value || '').trim()
  return ticketStatusOptions.value.find((row) => row.value === statusValue)?.label || statusValue || '-'
}

/**
 * 获取绑定工单状态标签的颜色类型，与工单列表页保持一致。
 */
function getTicketStatusTagType(value) {
  const statusValue = String(value || '').trim()
  return ticketStatusOptions.value.find((row) => row.value === statusValue)?.type || 'info'
}

function formatRelationType(value) {
  const item = relationTypeOptions.find((row) => row.value === String(value || '').trim())
  return item?.label || value || '-'
}

function formatRelationTicket(ticketNo, title) {
  const no = String(ticketNo || '').trim()
  const text = String(title || '').trim()
  return [no, text].filter(Boolean).join(' ') || '-'
}

/**
 * 判断补充关系是否为"归为同一问题"动作的自动留痕：
 * 该类关系 source=manual 且 confirmed=true 且 relation_type=similar，
 * 与人工在关系表单手工维护的 similar 关系（来源可能为 manual/ai/system）无法仅靠 source 区分，
 * 结合"已确认 + similar 类型 + 手工来源"组合判定为归因留痕，前端标灰展示。
 * @param {object} row 补充关系行。
 * @returns {string} attribution=归因留痕；manual=人工维护。
 */
function formatRelationSource(row) {
  const source = String(row?.source || '').trim()
  const relationType = String(row?.relationType || row?.relation_type || '').trim()
  if (source === 'manual' && relationType === 'similar' && row?.confirmed === true) {
    return 'attribution'
  }
  return 'manual'
}

function formatConfidence(value) {
  if (value === undefined || value === null || value === '') {
    return '-'
  }
  const numeric = Number(value)
  return Number.isFinite(numeric) ? numeric.toFixed(2) : String(value)
}

function formatTicketOption(item) {
  return [item.ticketNo, item.title, item.status ? `【${item.status}】` : ''].filter(Boolean).join(' ')
}

/**
 * 加载问题实例详情并渲染绑定工单/补充关系。
 * @param {string|number} [targetIssueId] 要加载的问题实例ID；不传时回退 props.issueId。
 * 必须显式传参的场景：父页面同步设置 v-model 后立即调 open()，此时 props 尚未随渲染刷新，
 * 读 props 会拿到上一次的旧值（首次为空值，导致误告警"问题实例ID无效"甚至错加载旧问题）。
 */
function loadDetail(targetIssueId) {
  // 雪花ID超出JS安全整数范围时后端以字符串透传，这里只做字符串校验，不做 Number() 转换避免精度丢失
  const resolvedIssueId = String(targetIssueId ?? props.issueId ?? '').trim()
  if (!/^\d+$/.test(resolvedIssueId) || resolvedIssueId === '0') {
    proxy.$modal.msgWarning('问题实例ID无效')
    return
  }
  lastLoadedIssueId = resolvedIssueId
  detailLoading.value = true
  getTicketIssue(resolvedIssueId).then((response) => {
    detail.value = response.data || {}
  }).finally(() => {
    detailLoading.value = false
  })
}

/**
 * 记录最近一次加载的问题ID，供 watch 去重：open() 已用入参显式加载后，
 * 父页面 props 随渲染更新触发的 watch 不再重复请求。
 */
let lastLoadedIssueId = ''

/**
 * 组件对外暴露的打开方法：设置 issueId 并打开抽屉。
 * 供父页面通过 ref 调用，替代原先的 openIssueDetail(issueId)。
 * 注意：加载必须用入参而不是 props.issueId——props 在父页面同步赋值后要等渲染才更新，
 * 此刻读到的是旧值（首次为空）。
 * @param {string|number} targetIssueId 问题实例ID
 */
function open(targetIssueId) {
  const resolvedIssueId = String(targetIssueId || '').trim()
  if (!/^\d+$/.test(resolvedIssueId) || resolvedIssueId === '0') {
    proxy.$modal.msgWarning('问题实例ID无效')
    return
  }
  emit('update:issueId', resolvedIssueId)
  emit('update:modelValue', true)
  loadDetail(resolvedIssueId)
}

defineExpose({ open })

// 监听 props 变化兜底两条路径（immediate 覆盖挂载时抽屉已打开的场景）：
// 1. 问题实例页 URL 直达：父页面 setup 阶段 route.query 的 immediate watch 触发时组件 ref 未挂载，
//    open() 被跳过，只能靠本 watch 在挂载后按 props 加载；
// 2. 父页面只改 v-model/issue-id 而未调 open() 的用法。
// 与 open() 双触发时靠 lastLoadedIssueId 去重，保证同一次打开只发一次详情请求。
watch(
  () => [props.issueId, props.modelValue],
  ([newIssueId, newVisible]) => {
    if (!newVisible) {
      return
    }
    const resolvedIssueId = String(newIssueId || '').trim()
    if (/^\d+$/.test(resolvedIssueId) && resolvedIssueId !== '0' && resolvedIssueId !== lastLoadedIssueId) {
      loadDetail(resolvedIssueId)
    }
  },
  { immediate: true }
)

onMounted(() => {
  // 加载工作流状态配置，保证绑定工单列表能显示状态名称而不是状态 code
  loadWorkflowConfig()
})

function searchBindTickets(keyword) {
  const text = String(keyword || '').trim()
  if (!text) {
    ticketOptions.value = []
    return Promise.resolve([])
  }
  ticketOptionLoading.value = true
  // 排除当前问题实例下已绑定的工单，避免搜索结果出现重复绑定候选
  return searchTicketIssueTicketOptions({
    keyword: text,
    projectId: detail.value.projectId || undefined,
    moduleId: detail.value.moduleId || undefined,
    limit: 20,
    excludeIssueId: detail.value.issueId || undefined,
  }).then((response) => {
    ticketOptions.value = Array.isArray(response.data) ? response.data : []
    return ticketOptions.value
  }).finally(() => {
    ticketOptionLoading.value = false
  })
}

function handleBindTicket() {
  const ticketNos = (Array.isArray(bindForm.value.ticketNos) ? bindForm.value.ticketNos : [bindForm.value.ticketNos])
    .map((item) => String(item || '').trim())
    .filter(Boolean)
  if (!ticketNos.length) {
    proxy.$modal.msgWarning('请选择有效工单号')
    return
  }
  if (!detail.value.issueId) {
    proxy.$modal.msgWarning('当前问题实例不存在')
    return
  }
  binding.value = true
  // 统一走批量绑定：单选与多选共用同一接口，返回成功/失败明细
  batchBindTicketIssues({
    issueId: detail.value.issueId,
    ticketNos,
    relationType: bindForm.value.relationType || 'manual',
    confirmed: bindForm.value.confirmed !== false,
    allowReassign: false,
    remark: bindForm.value.remark || '',
  }).then((response) => {
    const result = response?.data || {}
    const failedItems = result.validationErrors || result.conflicts || result.projectConflicts || []
    if (Number(result.failedCount) > 0 && failedItems.length) {
      proxy.$modal.msgWarning(`绑定完成：成功 ${result.successCount ?? 0} 张，失败 ${result.failedCount} 张（${failedItems[0]?.reason || '原因见明细'}）`)
    } else {
      proxy.$modal.msgSuccess(ticketNos.length > 1 ? `已绑定 ${ticketNos.length} 张工单` : '工单绑定成功')
    }
    bindForm.value = createDefaultBindForm()
    ticketOptions.value = []
    loadDetail()
    emit('changed')
  }).finally(() => {
    binding.value = false
  })
}

function handleAddRelation() {
  // 雪花ID以字符串校验后直接提交，Pydantic 端负责解析整数，避免 Number() 转换丢精度
  const sourceTicketId = String(relationForm.value.sourceTicketId || '').trim()
  const targetTicketId = String(relationForm.value.targetTicketId || '').trim()
  if (!/^\d+$/.test(sourceTicketId) || !/^\d+$/.test(targetTicketId) || sourceTicketId === '0' || targetTicketId === '0') {
    proxy.$modal.msgWarning('请选择有效的源工单和目标工单')
    return
  }
  relationSaving.value = true
  addTicketRelation({
    sourceTicketId,
    targetTicketId,
    relationType: relationForm.value.relationType || 'related',
    confidence: relationForm.value.confidence,
    source: relationForm.value.source || 'manual',
    confirmed: relationForm.value.confirmed === true,
    remark: relationForm.value.remark || '',
  }).then(() => {
    proxy.$modal.msgSuccess('补充关系创建成功')
    relationForm.value = createDefaultRelationForm()
    loadDetail()
    emit('changed')
  }).finally(() => {
    relationSaving.value = false
  })
}

function handleConfirmRelation(relationId) {
  if (!relationId) {
    proxy.$modal.msgWarning('关系ID无效')
    return
  }
  confirmTicketRelation(relationId).then(() => {
    proxy.$modal.msgSuccess('关系已确认')
    loadDetail()
    emit('changed')
  })
}

function handleDeleteRelation(relationId) {
  if (!relationId) {
    proxy.$modal.msgWarning('关系ID无效')
    return
  }
  proxy.$modal.confirm('是否确认删除该补充关系？').then(() => {
    return delTicketRelation(relationId)
  }).then(() => {
    proxy.$modal.msgSuccess('关系已删除')
    loadDetail()
    emit('changed')
  })
}

function handleUnbindTicket(ticketId) {
  // 雪花ID以字符串校验后直接提交，避免 Number() 转换丢精度
  const resolvedTicketId = String(ticketId || '').trim()
  if (!/^\d+$/.test(resolvedTicketId) || resolvedTicketId === '0') {
    proxy.$modal.msgWarning('工单ID无效')
    return
  }
  proxy.$modal.confirm('是否确认解除该工单与当前问题实例的归因？').then(() => {
    return unbindTicketIssue(resolvedTicketId)
  }).then(() => {
    proxy.$modal.msgSuccess('工单已解绑')
    loadDetail()
    emit('changed')
  })
}

function openTicketDetail(ticketId) {
  const resolvedTicketId = String(ticketId || '').trim()
  if (!/^\d+$/.test(resolvedTicketId) || resolvedTicketId === '0') {
    proxy.$modal.msgWarning('工单号无效')
    return
  }
  // 项目使用 hash 路由，直接拼 hash 地址在新标签页打开工单详情，避免组件内再注入 router
  window.open(`#/ticket/detail/${resolvedTicketId}`, '_blank', 'noopener')
}

/**
 * 打开绑定工单的外部详情链接（新标签页）。
 * 链接解析复用 constants.js 的 resolveTicketDetailUrl 多级兜底逻辑。
 * @param {object} ticketRow 绑定工单行数据
 */
function openExternalTicketLink(ticketRow) {
  const url = resolveTicketDetailUrl(ticketRow)
  if (!url) {
    proxy.$modal.msgWarning('当前工单未配置外部详情链接')
    return
  }
  window.open(url, '_blank', 'noopener')
}

/**
 * 抽屉关闭后重置表单与候选数据，下次打开按新 issueId 重新加载；
 * detail 保留不清空，避免关闭动画期间内容闪空；tab 回到默认的绑定工单页。
 */
function handleClosed() {
  bindForm.value = createDefaultBindForm()
  relationForm.value = createDefaultRelationForm()
  ticketOptions.value = []
  activeTab.value = 'tickets'
}
</script>

<style scoped>
.issue-panel {
  margin-top: 16px;
}

.issue-panel:first-child {
  margin-top: 0;
}

.mb12 {
  margin-bottom: 12px;
}

.mt16 {
  margin-top: 16px;
}
</style>
