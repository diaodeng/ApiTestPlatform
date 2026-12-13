<template>
  <el-drawer
    v-model="visible"
    :title="detail.issueNo || detail.title || $t('ticketMain.issueDrawer.title')"
    size="78%"
    append-to-body
    @closed="handleClosed"
  >
    <el-skeleton :loading="detailLoading" animated :rows="8">
      <template #default>
        <el-descriptions :column="3" border>
          <el-descriptions-item :label="$t('ticketMain.index.issueNo')">{{ detail.issueNo || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.index.status')">
            <el-tag :type="getIssueStatusTagType(detail.status)">{{ formatIssueStatus(detail.status) }}</el-tag>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.issueDrawer.affectedTicketCount')">{{ detail.affectedTicketCount ?? 0 }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.index.title')" :span="2">{{ detail.title || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.index.severity')">{{ formatIssueSeverity(detail.severity) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.index.project')">{{ detail.projectName || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.index.module')">{{ detail.moduleName || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.index.rootCauseType')">{{ formatStatOption(rootCauseTypeOptions, detail.rootCauseType) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.index.problemPattern')">{{ detail.problemPatternName || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.issueDrawer.owner')">{{ detail.ownerName || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.issueDrawer.firstTicket')">
            <el-link v-if="detail.firstTicketNo" type="primary" @click="openTicketDetail(detail.firstTicketId)">
              {{ detail.firstTicketNo }}
            </el-link>
            <span v-else>-</span>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.index.createTime')">{{ parseTime(detail.createTime) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.issueDrawer.updateTime')">{{ parseTime(detail.updateTime) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.issueDrawer.summary')" :span="3">{{ detail.summary || '-' }}</el-descriptions-item>
        </el-descriptions>

        <!-- 主归因（绑定工单）与工单间辅助关系（补充关系）按操作频次分 tab 展示 -->
        <el-tabs v-model="activeTab" class="issue-detail-tabs mt16">
          <!-- Tab1 工单绑定：绑定表单在上（操作入口），已绑定列表在下（结果） -->
          <el-tab-pane :label="$t('ticketMain.issueDrawer.tabBind')" name="tickets">
            <el-card shadow="never" class="issue-panel">
              <template #header>
                <span>{{ $t('ticketMain.issueDrawer.bindExisting') }}</span>
              </template>
              <TicketIssueBindForm
                :issue-id="detail.issueId"
                :project-id="detail.projectId"
                :module-id="detail.moduleId"
                @success="handleBindSuccess"
              />
            </el-card>

            <el-card shadow="never" class="issue-panel mt16">
              <template #header>
                <span>{{ $t('ticketMain.issueDrawer.boundTickets') }}</span>
              </template>
              <el-table :data="detail.tickets || []" row-key="ticketId" :empty-text="$t('ticketMain.issueDrawer.noBoundTickets')">
                <el-table-column :label="$t('ticketMain.index.ticketNo')" prop="ticketNo" width="180" show-overflow-tooltip />
                <el-table-column :label="$t('ticketMain.index.title')" prop="title" min-width="220" show-overflow-tooltip />
                <el-table-column :label="$t('ticketMain.issueDrawer.store')" min-width="140" show-overflow-tooltip>
                  <template #default="scope">
                    <!-- 门店取自工单扩展字段（外部同步快照/日志拉取提示），手工创建或未同步的工单无此数据 -->
                    {{ scope.row.storeName || scope.row.storeId || '-' }}
                  </template>
                </el-table-column>
                <el-table-column :label="$t('ticketMain.index.status')" prop="status" width="120">
                  <template #default="scope">
                    <el-tag :type="getTicketStatusTagType(scope.row.status)">{{ formatTicketStatus(scope.row.status) }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('ticketMain.index.affectedVersion')" prop="affectedVersion" width="130" show-overflow-tooltip />
                <el-table-column :label="$t('ticketMain.index.plannedFixVersion')" prop="plannedFixVersion" width="130" show-overflow-tooltip />
                <el-table-column :label="$t('ticketMain.index.fixedVersion')" prop="fixedVersion" width="130" show-overflow-tooltip />
                <el-table-column :label="$t('ticketMain.index.releasedVersion')" prop="releasedVersion" width="130" show-overflow-tooltip />
                <el-table-column :label="$t('ticketMain.index.currentAssignee')" prop="currentAssigneeName" min-width="140" show-overflow-tooltip />
                <el-table-column :label="$t('ticketMain.index.submitTime')" prop="submitTime" width="170">
                  <template #default="scope">{{ parseTime(scope.row.submitTime) }}</template>
                </el-table-column>
                <el-table-column :label="$t('ticketMain.common.actions')" width="260" fixed="right">
                  <template #default="scope">
                    <el-button link type="primary" icon="View" @click="openTicketDetail(scope.row.ticketId)">
                      {{ $t('ticketMain.issueDrawer.openTicket') }}
                    </el-button>
                    <el-button
                      v-if="resolveTicketDetailUrl(scope.row)"
                      link
                      type="primary"
                      icon="Link"
                      @click="openExternalTicketLink(scope.row)"
                    >
                      {{ $t('ticketMain.issueDrawer.externalUrl') }}
                    </el-button>
                    <el-button
                      link
                      type="danger"
                      icon="Delete"
                      @click="handleUnbindTicket(scope.row.ticketId)"
                      v-hasPermi="['ticket:issue:remove']"
                    >
                      {{ $t('ticketMain.issueDrawer.unbind') }}
                    </el-button>
                  </template>
                </el-table-column>
              </el-table>
            </el-card>
          </el-tab-pane>

          <!-- Tab2 补充关系：关系维护表单在上，关系列表在下 -->
          <el-tab-pane :label="$t('ticketMain.issueDrawer.tabRelations')" name="relations">
            <el-card shadow="never" class="issue-panel">
              <template #header>
                <span>{{ $t('ticketMain.issueDrawer.relationMaintain') }}</span>
              </template>
              <el-alert
                v-if="(detail.tickets || []).length < 2"
                :title="$t('ticketMain.issueDrawer.relationNeedMoreTickets')"
                type="info"
                show-icon
                class="mb12"
              />
              <el-form :inline="true" :model="relationForm" label-width="90px">
                <el-form-item :label="$t('ticketMain.issueDrawer.sourceTicket')">
                  <el-select v-model="relationForm.sourceTicketId" filterable :placeholder="$t('ticketMain.index.pleaseSelect')" style="width: 220px">
                    <el-option
                      v-for="item in detailTicketOptions"
                      :key="item.ticketId"
                      :label="item.label"
                      :value="item.ticketId"
                    />
                  </el-select>
                </el-form-item>
                <el-form-item :label="$t('ticketMain.issueDrawer.targetTicket')">
                  <el-select v-model="relationForm.targetTicketId" filterable :placeholder="$t('ticketMain.index.pleaseSelect')" style="width: 220px">
                    <el-option
                      v-for="item in detailTicketOptions"
                      :key="item.ticketId"
                      :label="item.label"
                      :value="item.ticketId"
                    />
                  </el-select>
                </el-form-item>
                <el-form-item :label="$t('ticketMain.issueDrawer.relationType')">
                  <el-select v-model="relationForm.relationType" style="width: 150px">
                    <el-option v-for="item in relationTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
                  </el-select>
                </el-form-item>
                <el-form-item :label="$t('ticketMain.issueDrawer.confidence')">
                  <el-input-number v-model="relationForm.confidence" :min="0" :max="1" :step="0.05" :precision="2" style="width: 160px" />
                </el-form-item>
                <el-form-item :label="$t('ticketMain.index.source')">
                  <el-select v-model="relationForm.source" style="width: 140px">
                    <el-option v-for="item in relationSourceOptions" :key="item.value" :label="item.label" :value="item.value" />
                  </el-select>
                </el-form-item>
                <el-form-item :label="$t('ticketMain.issueDrawer.confirmSwitch')">
                  <el-switch v-model="relationForm.confirmed" />
                </el-form-item>
                <el-form-item :label="$t('ticketMain.issueDrawer.remarkLabel')">
                  <el-input v-model="relationForm.remark" :placeholder="$t('ticketMain.issueDrawer.optional')" style="width: 260px" />
                </el-form-item>
                <el-form-item>
                  <el-button type="primary" :loading="relationSaving" @click="handleAddRelation">{{ $t('ticketMain.issueDrawer.addRelation') }}</el-button>
                </el-form-item>
              </el-form>
            </el-card>

            <el-card shadow="never" class="issue-panel mt16">
              <template #header>
                <span>{{ $t('ticketMain.issueDrawer.relationList') }}</span>
              </template>
              <el-table :data="detail.relations || []" row-key="relationId" :empty-text="$t('ticketMain.issueDrawer.noRelations')">
                <el-table-column :label="$t('ticketMain.issueDrawer.relationType')" prop="relationType" width="120">
                  <template #default="scope">{{ formatRelationType(scope.row.relationType) }}</template>
                </el-table-column>
                <el-table-column :label="$t('ticketMain.issueDrawer.sourceTicket')" min-width="220">
                  <template #default="scope">{{ formatRelationTicket(scope.row.sourceTicketNo, scope.row.sourceTicketTitle) }}</template>
                </el-table-column>
                <el-table-column :label="$t('ticketMain.issueDrawer.targetTicket')" min-width="220">
                  <template #default="scope">{{ formatRelationTicket(scope.row.targetTicketNo, scope.row.targetTicketTitle) }}</template>
                </el-table-column>
                <el-table-column :label="$t('ticketMain.issueDrawer.confidence')" width="100" align="center">
                  <template #default="scope">{{ formatConfidence(scope.row.confidence) }}</template>
                </el-table-column>
                <el-table-column :label="$t('ticketMain.index.source')" width="130" align="center">
                  <template #default="scope">
                    <el-tag v-if="formatRelationSource(scope.row) === 'attribution'" type="info" size="small">{{ $t('ticketMain.issueDrawer.attributionTrace') }}</el-tag>
                    <span v-else>{{ scope.row.source || '-' }}</span>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('ticketMain.issueDrawer.confirmSwitch')" width="90" align="center">
                  <template #default="scope">
                    <el-tag :type="scope.row.confirmed ? 'success' : 'warning'">{{ scope.row.confirmed ? $t('ticketMain.index.confirmed') : $t('ticketMain.index.pendingConfirm') }}</el-tag>
                  </template>
                </el-table-column>
                <el-table-column :label="$t('ticketMain.issueDrawer.remarkLabel')" prop="remark" min-width="160" show-overflow-tooltip />
                <el-table-column :label="$t('ticketMain.common.actions')" width="170" fixed="right">
                  <template #default="scope">
                    <el-button
                      v-if="!scope.row.confirmed"
                      link
                      type="primary"
                      icon="Check"
                      @click="handleConfirmRelation(scope.row.relationId)"
                      v-hasPermi="['ticket:relation:edit']"
                    >
                      {{ $t('ticketMain.common.confirm') }}
                    </el-button>
                    <el-button
                      link
                      type="danger"
                      icon="Delete"
                      @click="handleDeleteRelation(scope.row.relationId)"
                      v-hasPermi="['ticket:relation:remove']"
                    >
                      {{ $t('ticketMain.common.delete') }}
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
  confirmTicketRelation,
  delTicketRelation,
  getTicketIssue,
  unbindTicketIssue,
} from '@/api/ticket/ticket'
import { resolveTicketDetailUrl, severityOptions } from '../constants'
import { useWorkflow } from '../hooks/useWorkflow'
import { useOptions } from '../hooks/useOptions'
import { useI18n } from 'vue-i18n'
import TicketIssueBindForm from './detail-shared/TicketIssueBindForm.vue'

const { t } = useI18n()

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
const relationSaving = ref(false)
const detail = ref({})
// 详情抽屉 tab：tickets=绑定工单（默认），relations=补充关系
const activeTab = ref('tickets')

const relationForm = ref(createDefaultRelationForm())

// 工单状态选项：合并自定义工作流状态节点，用于把绑定工单的状态 code 转成状态名称
// useWorkflow 的流转规则依赖"当前工单状态"，本组件不使用流转，仅取状态选项，传空 ref 即可
const { ticketStatusOptions, loadWorkflowConfig } = useWorkflow(ref(''))

const issueStatusOptions = [
  { label: t('ticketMain.issueDrawer.statusOpen'), value: 'open', type: 'info' },
  { label: t('ticketMain.issueDrawer.statusProcessing'), value: 'processing', type: 'warning' },
  { label: t('ticketMain.issueDrawer.statusResolved'), value: 'resolved', type: 'success' },
  { label: t('ticketMain.issueDrawer.statusClosed'), value: 'closed', type: 'success' },
]

const relationTypeOptions = [
  { label: t('ticketMain.issueDrawer.relPrimary'), value: 'primary' },
  { label: t('ticketMain.issueDrawer.relSimilar'), value: 'similar' },
  { label: t('ticketMain.issueDrawer.relDuplicate'), value: 'duplicate' },
  { label: t('ticketMain.issueDrawer.relRelated'), value: 'related' },
  { label: t('ticketMain.issueDrawer.relManual'), value: 'manual' },
]

const relationSourceOptions = [
  { label: t('ticketMain.issueDrawer.srcManual'), value: 'manual' },
  { label: t('ticketMain.issueDrawer.srcAi'), value: 'ai' },
  { label: t('ticketMain.issueDrawer.srcSystem'), value: 'system' },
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
 * 严重等级编码转名称：命中 severityOptions 显示 label，未命中回退原值（兼容历史数据）。
 * @param {string} value 严重等级编码。
 * @returns {string} 显示文本。
 */
function formatIssueSeverity(value) {
  const text = String(value || '').trim()
  if (!text) return '-'
  const option = severityOptions.find((row) => String(row.value) === text)
  return option?.label || text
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
    proxy.$modal.msgWarning(t('ticketMain.index.msgInvalidIssueId'))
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
    proxy.$modal.msgWarning(t('ticketMain.index.msgInvalidIssueId'))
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

/**
 * 绑定表单组件提交成功后刷新详情并通知父页面。
 * @returns {void}
 */
function handleBindSuccess() {
  loadDetail()
  emit('changed')
}

function handleAddRelation() {
  // 雪花ID以字符串校验后直接提交，Pydantic 端负责解析整数，避免 Number() 转换丢精度
  const sourceTicketId = String(relationForm.value.sourceTicketId || '').trim()
  const targetTicketId = String(relationForm.value.targetTicketId || '').trim()
  if (!/^\d+$/.test(sourceTicketId) || !/^\d+$/.test(targetTicketId) || sourceTicketId === '0' || targetTicketId === '0') {
    proxy.$modal.msgWarning(t('ticketMain.issueDrawer.msgInvalidSourceTarget'))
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
    proxy.$modal.msgSuccess(t('ticketMain.issueDrawer.msgRelationCreated'))
    relationForm.value = createDefaultRelationForm()
    loadDetail()
    emit('changed')
  }).finally(() => {
    relationSaving.value = false
  })
}

function handleConfirmRelation(relationId) {
  if (!relationId) {
    proxy.$modal.msgWarning(t('ticketMain.issueDrawer.msgInvalidRelationId'))
    return
  }
  confirmTicketRelation(relationId).then(() => {
    proxy.$modal.msgSuccess(t('ticketMain.issueDrawer.msgRelationConfirmed'))
    loadDetail()
    emit('changed')
  })
}

function handleDeleteRelation(relationId) {
  if (!relationId) {
    proxy.$modal.msgWarning(t('ticketMain.issueDrawer.msgInvalidRelationId'))
    return
  }
  proxy.$modal.confirm(t('ticketMain.issueDrawer.confirmDeleteRelation')).then(() => {
    return delTicketRelation(relationId)
  }).then(() => {
    proxy.$modal.msgSuccess(t('ticketMain.issueDrawer.msgRelationDeleted'))
    loadDetail()
    emit('changed')
  })
}

function handleUnbindTicket(ticketId) {
  // 雪花ID以字符串校验后直接提交，避免 Number() 转换丢精度
  const resolvedTicketId = String(ticketId || '').trim()
  if (!/^\d+$/.test(resolvedTicketId) || resolvedTicketId === '0') {
    proxy.$modal.msgWarning(t('ticketMain.index.msgInvalidTicketId'))
    return
  }
  proxy.$modal.confirm(t('ticketMain.issueDrawer.confirmUnbind')).then(() => {
    return unbindTicketIssue(resolvedTicketId)
  }).then(() => {
    proxy.$modal.msgSuccess(t('ticketMain.issueDrawer.msgUnbound'))
    loadDetail()
    emit('changed')
  })
}

function openTicketDetail(ticketId) {
  const resolvedTicketId = String(ticketId || '').trim()
  if (!/^\d+$/.test(resolvedTicketId) || resolvedTicketId === '0') {
    proxy.$modal.msgWarning(t('ticketMain.issueDrawer.msgInvalidTicketNo'))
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
    proxy.$modal.msgWarning(t('ticketMain.issueDrawer.msgNoExternalUrl'))
    return
  }
  window.open(url, '_blank', 'noopener')
}

/**
 * 抽屉关闭后重置表单与候选数据，下次打开按新 issueId 重新加载；
 * detail 保留不清空，避免关闭动画期间内容闪空；tab 回到默认的绑定工单页。
 */
function handleClosed() {
  relationForm.value = createDefaultRelationForm()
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
