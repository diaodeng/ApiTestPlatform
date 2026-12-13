<script setup name="TicketDetailOverviewTab">
  import { computed, getCurrentInstance, ref, watch } from 'vue';
  import {
    bindTicketIssueFromSimilar,
    createAndBindTicketIssue,
    getTicketStatusSummary,
    getTicketSummary,
    generateTicketStatusSummary,
  } from '@/api/ticket/ticket';
  import TicketSimilarPanel from '../detail-shared/TicketSimilarPanel.vue';
  import MarkdownView from '@/components/common/MarkdownView.vue';
  import { useI18n } from 'vue-i18n';
  import { severityOptions } from '../../constants';
  import { useOptions } from '../../hooks/useOptions';

  const { t } = useI18n();

  const props = defineProps({
    ticketId: {
      type: [Number, String],
      default: undefined,
    },
    active: {
      type: Boolean,
      default: false,
    },
    detail: {
      type: Object,
      default: null,
    },
    similarTickets: {
      type: Array,
      default: () => [],
    },
    symptomTickets: {
      type: Array,
      default: () => [],
    },
    caseTickets: {
      type: Array,
      default: () => [],
    },
    similarLoading: {
      type: Boolean,
      default: false,
    },
    similarError: {
      type: String,
      default: '',
    },
    similarStatus: {
      type: String,
      default: 'idle',
    },
    // 当前工单自身的相似处理案例摘要
    similarityCase: {
      type: Object,
      default: null,
    },
    // 案例状态变更请求进行中
    caseActionLoading: {
      type: Boolean,
      default: false,
    },
  });

  const emit = defineEmits([
    'run-ai',
    'refresh-ai',
    'open-ai-history',
    'open-ai-repo-mapping',
    'open-project-vendor-map',
    'changed',
    'case-action',
  ]);
  const { proxy } = getCurrentInstance();

  const loading = ref(false);
  const detail = ref({});
  const issueActionLoading = ref(false);
  // 相似工单归因：新建问题实例弹窗状态（双方均未绑定问题实例时由用户确认后创建）
  const issueCreateBindOpen = ref(false);
  const issueCreateBindForm = ref({});
  // 待归因的相似工单（新建实例成功后需一并绑定到新实例）
  const pendingSimilarTicket = ref(null);
  const { rootCauseTypeOptions, loadStatClassificationOptions } = useOptions();
  loadStatClassificationOptions();
  // 状态一句话总结（给人看）：优先取详情透出字段，缺失时单独调接口兜底
  const statusSummaryLoading = ref(false);
  const statusSummaryText = ref('');
  const statusSummaryMeta = ref(null);
  const hasExternalDetail = computed(() =>
    Boolean(props.detail?.ticketId || props.detail?.ticket_id)
  );
  const resolvedTicketId = computed(() => {
    const ticketId = Number(props.ticketId || props.detail?.ticketId || props.detail?.ticket_id);
    return Number.isFinite(ticketId) && ticketId > 0 ? ticketId : undefined;
  });
  const latestAiAnalysisTask = computed(() => detail.value.latestAiAnalysis || null);
  const aiTokenSummary = computed(() => detail.value.aiTokenSummary || null);
  const latestSnapshot = computed(
    () => detail.value.latestSnapshot || detail.value.snapshots?.[0] || null
  );
  const latestConclusion = computed(() => ({
    summary: latestSnapshot.value?.summary || latestAiAnalysisTask.value?.analysisSummary || '',
    rootCause: latestSnapshot.value?.rootCause || latestAiAnalysisTask.value?.rootCause || '',
    solution:
      latestSnapshot.value?.solution || latestAiAnalysisTask.value?.fixSuggestion || '',
    prevention: latestSnapshot.value?.prevention || '',
    risk: latestSnapshot.value?.risk || '',
    owner: latestSnapshot.value?.owner || '',
  }));
  const latestSimilarTickets = computed(() => (props.similarTickets || []).slice(0, 5));

  /**
   * 同步状态总结数据：详情已有则直接取，否则调查询接口兜底。
   * @returns {void}
   */
  function syncStatusSummary() {
    const fromDetail = String(props.detail?.statusSummary || '').trim();
    const fromDetailMeta = props.detail?.statusSummaryMeta || null;
    if (fromDetail || fromDetailMeta) {
      statusSummaryText.value = fromDetail;
      statusSummaryMeta.value = fromDetailMeta;
      return;
    }
    const ticketId = resolvedTicketId.value;
    if (!ticketId) return;
    getTicketStatusSummary(ticketId)
      .then((response) => {
        const data = response?.data || null;
        statusSummaryText.value = String(data?.summaryText || '');
        statusSummaryMeta.value = data || null;
      })
      .catch(() => {
        statusSummaryText.value = '';
        statusSummaryMeta.value = null;
      });
  }

  /**
   * 手动生成/重新生成一句话总结。
   * @returns {void}
   */
  function handleGenerateStatusSummary() {
    const ticketId = resolvedTicketId.value;
    if (!ticketId) {
      proxy.$modal.msgWarning(t('ticketMain.overview.msgInvalidTicketForSummary'));
      return;
    }
    if (statusSummaryLoading.value) return;
    const confirmText = statusSummaryText.value
      ? t('ticketMain.overview.confirmRegenerateSummary')
      : t('ticketMain.overview.confirmGenerateSummary');
    proxy.$modal
      .confirm(confirmText)
      .then(() => {
        statusSummaryLoading.value = true;
        // 单张生成是用户显式的重新总结意图，强制覆盖（跳过内容指纹复用判断）
        return generateTicketStatusSummary([String(ticketId)], { force: true });
      })
      .then((response) => {
        const result = response?.data || {};
        const failedItems = result.failedItems || [];
        if (failedItems.length) {
          proxy.$modal.msgWarning(failedItems[0]?.message || t('ticketMain.overview.msgGenerateFailed'));
          return;
        }
        const item = (result.successItems || [])[0];
        proxy.$modal.msgSuccess(t('ticketMain.overview.msgSummaryGenerated'));
        if (item?.summaryText) {
          statusSummaryText.value = String(item.summaryText);
          statusSummaryMeta.value = {
            ...(statusSummaryMeta.value || {}),
            summaryText: String(item.summaryText),
            generatedAt: new Date().toLocaleString(),
          };
        }
        emit('changed');
      })
      .catch((error) => {
        if (error !== 'cancel' && error?.message) {
          proxy.$modal.msgError(error.message);
        }
      })
      .finally(() => {
        statusSummaryLoading.value = false;
      });
  }
  const symptomSimilarTickets = computed(() =>
    (props.symptomTickets?.length ? props.symptomTickets : latestSimilarTickets.value.filter((item) => item.matchType !== 'case')).slice(0, 5)
  );
  const caseSimilarTickets = computed(() =>
    (props.caseTickets?.length ? props.caseTickets : latestSimilarTickets.value.filter((item) => item.matchType === 'case')).slice(0, 5)
  );

  /**
   * 加载概览 tab 需要的工单快照、AI 任务和相似工单数据。
   * @returns {Promise<void>} 数据加载完成 Promise。
   */
  function loadOverview() {
    if (hasExternalDetail.value) {
      detail.value = props.detail || {};
      return Promise.resolve();
    }
    if (!resolvedTicketId.value) return Promise.resolve();
    loading.value = true;
    return getTicketSummary(resolvedTicketId.value)
      .then((response) => {
        detail.value = response.data || {};
      })
      .finally(() => {
        loading.value = false;
      });
  }

  /**
   * 刷新父详情 AI 数据并重新加载概览数据。
   * @returns {void}
   */
  function refreshAiData() {
    emit('refresh-ai');
    loadOverview();
  }

  /**
   * 数据变更后刷新当前 tab，外部已提供详情时交给详情父组件刷新。
   * @returns {Promise<void>} 刷新完成 Promise。
   */
  function refreshOverviewAfterChanged() {
    if (hasExternalDetail.value) {
      emit('changed');
      return Promise.resolve();
    }
    return loadOverview().then(() => {
      emit('changed');
    });
  }

  /**
   * 获取 AI 任务状态标签类型。
   * @param {string} value AI 任务状态。
   * @returns {string} Element Plus 标签类型。
   */
  function getAiStatusTagType(value) {
    const status = String(value || '');
    if (status === 'success') return 'success';
    if (status === 'failed') return 'danger';
    if (status === 'running') return 'warning';
    if (status === 'pending_recovery') return 'warning';
    if (status === 'created') return 'info';
    return 'info';
  }

  /**
   * 获取 AI 任务状态展示文案。
   * @param {string} value AI 任务状态。
   * @returns {string} 状态文案。
   */
  function getAiStatusLabel(value) {
    const status = String(value || '');
    if (status === 'success') return t('ticketMain.overview.aiStatusSuccess');
    if (status === 'failed') return t('ticketMain.overview.aiStatusFailed');
    if (status === 'running') return t('ticketMain.overview.aiStatusRunning');
    if (status === 'pending_recovery') return t('ticketMain.overview.aiStatusPendingRecovery');
    if (status === 'created') return t('ticketMain.overview.aiStatusCreated');
    return status || '-';
  }

  /**
   * 格式化 Token 数量。
   * @param {number|string|null|undefined} value Token 数值。
   * @returns {string} 展示文本。
   */
  function formatTokenCount(value) {
    return Number.isFinite(Number(value)) ? String(Number(value)) : '-';
  }

  /**
   * 判断相似工单是否与当前工单已属于同一问题实例。
   * 相似候选来自工单实体序列化，含 issueId 字段；同实例时无需再归因。
   * @param {object} item 相似工单候选。
   * @returns {boolean} 是否已同实例。
   */
  function isSameIssue(item) {
    const currentIssueId = detail.value?.issueId || detail.value?.issue_id;
    const itemIssueId = item?.issueId || item?.issue_id;
    if (!currentIssueId || !itemIssueId) return false;
    return String(currentIssueId) === String(itemIssueId);
  }

  /**
   * 将当前工单与相似工单归入同一问题（共享相似面板回传事件）。
   * 归因语义以当前工单为中心：
   * 1. 双方均未绑实例：弹"新建问题实例并绑定"弹窗（用户选否则不处理）；
   * 2. 当前工单已绑实例：提示问题名称与ID，确认后把相似工单归入当前工单的实例（后端执行）；
   * 3. 当前工单未绑、相似工单已绑：复用相似工单的实例（后端执行，前端确认文案）。
   * @param {object} item 相似工单。
   * @returns {void}
   */
  function bindSimilarIssue(item) {
    const similarTicketId = Number(item?.ticketId || item?.ticket_id);
    if (!resolvedTicketId.value || !similarTicketId) {
      proxy.$modal.msgWarning(t('ticketMain.overview.msgInvalidSimilarTicket'));
      return;
    }
    if (isSameIssue(item)) {
      proxy.$modal.msgInfo(t('ticketMain.overview.msgAlreadySameIssue'));
      return;
    }
    // 双方均未绑定问题实例：不请求后端（后端已禁止自动创建），直接弹新建实例弹窗
    const currentIssueId = detail.value?.issueId || detail.value?.issue_id;
    const itemIssueId = item?.issueId || item?.issue_id;
    if (!currentIssueId && !itemIssueId) {
      pendingSimilarTicket.value = { ...item, ticketId: similarTicketId };
      openIssueCreateBindDialog();
      return;
    }
    // 当前工单已绑实例：提示语中展示问题名称与ID，确认后把相似工单归入该实例
    const currentIssueTitle = detail.value?.issueTitle || detail.value?.issue_title || '';
    const confirmText = currentIssueId
      ? t('ticketMain.overview.confirmBindToCurrentIssue', { ticketNo: item.ticketNo || similarTicketId, title: currentIssueTitle || currentIssueId, id: currentIssueId })
      : t('ticketMain.overview.confirmBindToSimilarIssue', { ticketNo: item.ticketNo || similarTicketId });
    proxy.$modal
      .confirm(confirmText)
      .then(() => {
        issueActionLoading.value = true;
        return bindTicketIssueFromSimilar(resolvedTicketId.value, {
          similarTicketId,
          confidence: item.score,
          relationType: 'similar',
        }).then(() => {
          proxy.$modal.msgSuccess(t('ticketMain.overview.msgSimilarBound'));
          return refreshOverviewAfterChanged();
        });
      })
      .catch((error) => {
        // 后端兜底（如本地数据陈旧：前端以为已绑、后端判定双方均未绑）时引导走新建实例弹窗
        if (error?.message && String(error.message).includes('均未关联问题实例')) {
          pendingSimilarTicket.value = { ...item, ticketId: similarTicketId };
          openIssueCreateBindDialog();
          return;
        }
        if (error !== 'cancel' && error?.message) {
          proxy.$modal.msgError(error.message);
        }
      })
      .finally(() => {
        issueActionLoading.value = false;
      });
  }

  /**
   * 按当前工单信息预填新建问题实例表单（与详情页"新建问题实例并绑定"字段一致）。
   * @returns {void}
   */
  function openIssueCreateBindDialog() {
    issueCreateBindForm.value = {
      title: detail.value.issueTitle || detail.value.title || '',
      summary: detail.value.rootCause || detail.value.description || '',
      status: 'open',
      severity: detail.value.severity || detail.value.internalPriority || '',
      projectId: detail.value.projectId || undefined,
      projectName: detail.value.projectName || detail.value.merchantName || '',
      moduleId: detail.value.moduleId || undefined,
      moduleName: detail.value.moduleName || '',
      rootCauseType: detail.value.rootCauseType || '',
      problemPatternCode: detail.value.problemPatternCode || '',
      problemPatternName: detail.value.problemPatternName || '',
      ownerId: detail.value.internalOwnerId || detail.value.currentAssigneeId || undefined,
      ownerName: detail.value.internalOwnerName || detail.value.currentAssigneeName || '',
      relationType: 'similar',
      confirmed: true,
    };
    issueCreateBindOpen.value = true;
  }

  /**
   * 提交新建问题实例并绑定：先建实例绑当前工单，再把相似工单归入同一实例。
   * @returns {void}
   */
  function submitIssueCreateBind() {
    const titleText = String(issueCreateBindForm.value.title || '').trim();
    if (!titleText) {
      proxy.$modal.msgWarning(t('ticketMain.overview.msgIssueTitleRequired'));
      return;
    }
    const similarTicketId = Number(pendingSimilarTicket.value?.ticketId || 0);
    issueActionLoading.value = true;
    createAndBindTicketIssue(resolvedTicketId.value, {
      ...issueCreateBindForm.value,
      title: titleText,
    })
      .then(() => {
        // 新实例已绑定当前工单；相似工单再走一次归因接口即可复用该实例
        if (!similarTicketId) {
          return undefined;
        }
        return bindTicketIssueFromSimilar(resolvedTicketId.value, {
          similarTicketId,
          confidence: pendingSimilarTicket.value?.score,
          relationType: 'similar',
        });
      })
      .then(() => {
        proxy.$modal.msgSuccess(t('ticketMain.overview.msgIssueCreatedAndBound'));
        issueCreateBindOpen.value = false;
        pendingSimilarTicket.value = null;
        return refreshOverviewAfterChanged();
      })
      .catch((error) => {
        if (error !== 'cancel' && error?.message) {
          proxy.$modal.msgError(error.message);
        }
      })
      .finally(() => {
        issueActionLoading.value = false;
      });
  }

  watch(
    () => [props.ticketId, props.detail],
    () => {
      if (hasExternalDetail.value) {
        detail.value = props.detail || {};
        return;
      }
      detail.value = {};
      if (props.active) loadOverview();
    },
    { immediate: true, deep: true }
  );

  watch(
    () => props.active,
    (active) => {
      if (active) {
        loadOverview();
        syncStatusSummary();
      }
    },
    { immediate: true }
  );
</script>

<template>
  <el-row v-loading="loading" :gutter="16">
    <el-col :span="16">
      <el-card shadow="never" class="mb16">
        <template #header>
          <div class="panel-header">
            <span>{{ $t('ticketMain.overview.latestAiConclusion') }}</span>
            <el-button-group>
              <el-button
                type="primary"
                @click="emit('run-ai')"
                v-hasPermi="['ticket:ai:analysis:run']"
              >
                {{ $t('ticketMain.overview.runAi') }}
              </el-button>
              <el-button
                type="info"
                plain
                @click="refreshAiData"
                v-hasPermi="['ticket:ai:analysis:list']"
              >
                {{ $t('ticketMain.overview.refreshAiData') }}
              </el-button>
              <el-button @click="emit('open-ai-history')" v-hasPermi="['ticket:ai:analysis:list']">
                {{ $t('ticketMain.overview.viewAiHistory') }}
              </el-button>
              <el-button
                type="warning"
                plain
                @click="emit('open-ai-repo-mapping')"
                v-hasPermi="['ticket:ai:mapping:add']"
              >
                {{ $t('ticketMain.overview.manageMapping') }}
              </el-button>
              <el-button
                type="success"
                plain
                @click="emit('open-project-vendor-map')"
                v-hasPermi="['ticket:logpull:config']"
              >
                {{ $t('ticketMain.overview.merchantMapping') }}
              </el-button>
            </el-button-group>
          </div>
        </template>
        <el-descriptions :column="3" border class="overview-conclusion-desc">
          <el-descriptions-item :label="$t('ticketMain.overview.latestStatus')">
            <el-tag
              v-if="latestAiAnalysisTask?.status"
              :type="getAiStatusTagType(latestAiAnalysisTask.status)"
            >
              {{ getAiStatusLabel(latestAiAnalysisTask.status) }}
            </el-tag>
            <span v-else>-</span>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.overview.snapshotVersion')">
            {{ latestSnapshot?.version || '-' }}
          </el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.overview.snapshotTime')">
            {{ parseTime(latestSnapshot?.createTime) || '-' }}
          </el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.overview.createdBy')">
            {{ latestSnapshot?.createdByName || '-' }}
          </el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.overview.aiTaskCount')">
            {{ aiTokenSummary ? formatTokenCount(aiTokenSummary.taskCount) : '-' }}
          </el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.overview.successTaskCount')">
            {{ aiTokenSummary ? formatTokenCount(aiTokenSummary.successTaskCount) : '-' }}
          </el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.overview.inputToken')">
            {{ aiTokenSummary ? formatTokenCount(aiTokenSummary.inputTokenCount) : '-' }}
          </el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.overview.outputToken')">
            {{ aiTokenSummary ? formatTokenCount(aiTokenSummary.outputTokenCount) : '-' }}
          </el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.overview.totalToken')">
            {{ aiTokenSummary ? formatTokenCount(aiTokenSummary.totalTokenCount) : '-' }}
          </el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.overview.summary')" :span="3">
            <!-- AI 结论字段按 Markdown 渲染（快照来源为纯文本时同样兼容） -->
            <MarkdownView v-if="latestConclusion.summary" :content="latestConclusion.summary" />
            <div v-else class="pre-wrap-text">-</div>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.index.rootCause')" :span="3">
            <MarkdownView v-if="latestConclusion.rootCause" :content="latestConclusion.rootCause" />
            <div v-else class="pre-wrap-text">-</div>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.index.solution')" :span="3">
            <MarkdownView v-if="latestConclusion.solution" :content="latestConclusion.solution" />
            <div v-else class="pre-wrap-text">-</div>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.overview.prevention')" :span="3">
            <MarkdownView v-if="latestConclusion.prevention" :content="latestConclusion.prevention" />
            <div v-else class="pre-wrap-text">-</div>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.overview.riskNote')" :span="3">
            <MarkdownView v-if="latestConclusion.risk" :content="latestConclusion.risk" />
            <div v-else class="pre-wrap-text">-</div>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.issueDrawer.owner')" :span="3">{{
            latestConclusion.owner || '-'
          }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.index.statusSummary')" :span="3">
            <div class="status-summary-line">
              <div class="pre-wrap-text">
                <template v-if="statusSummaryText">{{ statusSummaryText }}</template>
                <span v-else class="status-summary-empty">{{ $t('ticketMain.overview.notGenerated') }}</span>
              </div>
              <div v-if="statusSummaryMeta?.generatedBy || statusSummaryMeta?.generatedAt" class="status-summary-meta">
                {{ statusSummaryMeta?.generatedBy || '-' }} · {{ statusSummaryMeta?.generatedAt || '-' }}
              </div>
              <div>
                <el-button
                  link
                  type="primary"
                  size="small"
                  :loading="statusSummaryLoading"
                  @click="handleGenerateStatusSummary"
                  v-hasPermi="['ticket:statussummary:generate']"
                >
                  {{ statusSummaryText ? $t('ticketMain.overview.regenerate') : $t('ticketMain.overview.generateSummary') }}
                </el-button>
              </div>
            </div>
          </el-descriptions-item>
        </el-descriptions>
        <el-alert
          v-if="latestAiAnalysisTask?.errorMessage"
          type="error"
          show-icon
          :title="latestAiAnalysisTask.errorMessage"
          class="mt16"
        />
      </el-card>
    </el-col>
    <el-col :span="8">
      <TicketSimilarPanel
        :symptom-tickets="symptomSimilarTickets"
        :case-tickets="caseSimilarTickets"
        :similar-loading="similarLoading"
        :similar-error="similarError"
        :similar-status="similarStatus"
        :allow-bind-issue="true"
        :issue-action-loading="issueActionLoading"
        :similarity-case="similarityCase"
        :allow-case-action="true"
        :case-action-loading="caseActionLoading"
        :same-issue-check="isSameIssue"
        @bind-issue="bindSimilarIssue"
        @case-action="(status) => emit('case-action', status)"
      />
    </el-col>
  </el-row>

  <!-- 新建问题实例并绑定：双方均未绑定时从"归入同一问题"入口进入，创建后两张工单一并归入 -->
  <el-dialog
    v-model="issueCreateBindOpen"
    :title="$t('ticketMain.overview.createIssueTitle')"
    width="640px"
    append-to-body
    destroy-on-close
  >
    <el-alert
      type="info"
      show-icon
      :closable="false"
      class="mb12"
      :title="$t('ticketMain.overview.createIssueTip', { ticketNo: pendingSimilarTicket?.ticketNo || '-' })"
    />
    <el-form :model="issueCreateBindForm" label-width="100px">
      <el-form-item :label="$t('ticketMain.overview.issueTitle')" required>
        <el-input v-model="issueCreateBindForm.title" maxlength="500" show-word-limit />
      </el-form-item>
      <el-form-item :label="$t('ticketMain.overview.issueSummary')">
        <el-input v-model="issueCreateBindForm.summary" type="textarea" :rows="3" />
      </el-form-item>
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item :label="$t('ticketMain.index.status')">
            <el-select v-model="issueCreateBindForm.status" style="width: 100%">
              <el-option :label="$t('ticketMain.overview.issueStatusOpen')" value="open" />
              <el-option :label="$t('ticketMain.overview.issueStatusProcessing')" value="processing" />
              <el-option :label="$t('ticketMain.overview.issueStatusResolved')" value="resolved" />
              <el-option :label="$t('ticketMain.overview.issueStatusClosed')" value="closed" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="$t('ticketMain.index.severity')">
            <el-select v-model="issueCreateBindForm.severity" clearable style="width: 100%">
              <el-option
                v-for="item in severityOptions"
                :key="item.value"
                :label="item.label"
                :value="item.value"
              />
            </el-select>
          </el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item :label="$t('ticketMain.index.project')">{{ issueCreateBindForm.projectName || '-' }}</el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="$t('ticketMain.index.module')">{{ issueCreateBindForm.moduleName || '-' }}</el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item :label="$t('ticketMain.index.rootCauseType')">
            <el-select v-model="issueCreateBindForm.rootCauseType" clearable filterable style="width: 100%">
              <el-option
                v-for="item in rootCauseTypeOptions"
                :key="item.value"
                :label="item.label"
                :value="item.value"
              />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="$t('ticketMain.issueDrawer.owner')">{{ issueCreateBindForm.ownerName || '-' }}</el-form-item>
        </el-col>
      </el-row>
    </el-form>
    <template #footer>
      <el-button @click="issueCreateBindOpen = false">{{ $t('ticketMain.common.cancel') }}</el-button>
      <el-button type="primary" :loading="issueActionLoading" @click="submitIssueCreateBind">
        {{ $t('ticketMain.overview.confirmCreateAndBind') }}
      </el-button>
    </template>
  </el-dialog>
</template>

<style scoped>
  /*
   * el-descriptions 内嵌 Markdown 渲染的 AI 结论，宽表格/长日志会把
   * descriptions 的 table 布局撑破（右侧被相似工单面板遮挡）。
   * 对所有单元格内容容器做 min-width:0 约束，让内部内容按容器宽度收敛、
   * MarkdownView 表格自身横向滚动。
   */
  .overview-conclusion-desc :deep(.el-descriptions__cell) {
    min-width: 0;
    max-width: 0;
  }

  .overview-conclusion-desc :deep(.el-descriptions__body) {
    table-layout: fixed;
  }

  /* AI 结论类文本保留换行与空格，避免多段文案挤成一行 */
  .pre-wrap-text {
    white-space: pre-wrap;
    word-break: break-word;
    line-height: 1.65;
  }

  .status-summary-line {
    display: flex;
    flex-direction: column;
    gap: 4px;
  }

  .status-summary-empty {
    color: #909399;
  }

  .status-summary-meta {
    color: #909399;
    font-size: 12px;
  }

  .panel-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
  }
</style>
