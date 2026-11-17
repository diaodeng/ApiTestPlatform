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
  import { severityOptions } from '../../constants';
  import { useOptions } from '../../hooks/useOptions';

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
      proxy.$modal.msgWarning('工单ID无效，无法生成总结');
      return;
    }
    if (statusSummaryLoading.value) return;
    const confirmText = statusSummaryText.value
      ? '确认重新生成一句话总结？将覆盖当前总结（历史版本保留在快照中）'
      : '确认生成一句话总结？';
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
          proxy.$modal.msgWarning(failedItems[0]?.message || '生成失败');
          return;
        }
        const item = (result.successItems || [])[0];
        proxy.$modal.msgSuccess('一句话总结已生成');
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
    if (status === 'success') return '成功';
    if (status === 'failed') return '失败';
    if (status === 'running') return '执行中';
    if (status === 'pending_recovery') return '恢复中（等待Agent补交）';
    if (status === 'created') return '待执行';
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
      proxy.$modal.msgWarning('相似工单ID无效，无法归因');
      return;
    }
    if (isSameIssue(item)) {
      proxy.$modal.msgInfo('当前工单与该相似工单已属于同一问题实例');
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
      ? `将相似工单 ${item.ticketNo || similarTicketId} 归入当前工单所属问题【${currentIssueTitle || currentIssueId}】（ID: ${currentIssueId}）？确认后该工单将绑定到同一问题实例。`
      : `当前工单未关联问题实例，将归入相似工单 ${item.ticketNo || similarTicketId} 所属的问题实例，是否确认？`;
    proxy.$modal
      .confirm(confirmText)
      .then(() => {
        issueActionLoading.value = true;
        return bindTicketIssueFromSimilar(resolvedTicketId.value, {
          similarTicketId,
          confidence: item.score,
          relationType: 'similar',
        }).then(() => {
          proxy.$modal.msgSuccess('相似工单归因已确认');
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
      proxy.$modal.msgWarning('问题标题不能为空');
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
        proxy.$modal.msgSuccess('问题实例已创建，两张工单已归入同一问题');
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
            <span>最新AI结论</span>
            <el-button-group>
              <el-button
                type="primary"
                @click="emit('run-ai')"
                v-hasPermi="['ticket:ai:analysis:run']"
              >
                发起AI分析
              </el-button>
              <el-button
                type="info"
                plain
                @click="refreshAiData"
                v-hasPermi="['ticket:ai:analysis:list']"
              >
                刷新AI数据
              </el-button>
              <el-button @click="emit('open-ai-history')" v-hasPermi="['ticket:ai:analysis:list']">
                查看任务历史
              </el-button>
              <el-button
                type="warning"
                plain
                @click="emit('open-ai-repo-mapping')"
                v-hasPermi="['ticket:ai:mapping:add']"
              >
                管理映射
              </el-button>
              <el-button
                type="success"
                plain
                @click="emit('open-project-vendor-map')"
                v-hasPermi="['ticket:logpull:config']"
              >
                商家映射
              </el-button>
            </el-button-group>
          </div>
        </template>
        <el-descriptions :column="3" border class="overview-conclusion-desc">
          <el-descriptions-item label="最新执行状态">
            <el-tag
              v-if="latestAiAnalysisTask?.status"
              :type="getAiStatusTagType(latestAiAnalysisTask.status)"
            >
              {{ getAiStatusLabel(latestAiAnalysisTask.status) }}
            </el-tag>
            <span v-else>-</span>
          </el-descriptions-item>
          <el-descriptions-item label="快照版本">
            {{ latestSnapshot?.version || '-' }}
          </el-descriptions-item>
          <el-descriptions-item label="快照时间">
            {{ parseTime(latestSnapshot?.createTime) || '-' }}
          </el-descriptions-item>
          <el-descriptions-item label="创建人">
            {{ latestSnapshot?.createdByName || '-' }}
          </el-descriptions-item>
          <el-descriptions-item label="AI任务数">
            {{ aiTokenSummary ? formatTokenCount(aiTokenSummary.taskCount) : '-' }}
          </el-descriptions-item>
          <el-descriptions-item label="成功任务数">
            {{ aiTokenSummary ? formatTokenCount(aiTokenSummary.successTaskCount) : '-' }}
          </el-descriptions-item>
          <el-descriptions-item label="输入 Token">
            {{ aiTokenSummary ? formatTokenCount(aiTokenSummary.inputTokenCount) : '-' }}
          </el-descriptions-item>
          <el-descriptions-item label="输出 Token">
            {{ aiTokenSummary ? formatTokenCount(aiTokenSummary.outputTokenCount) : '-' }}
          </el-descriptions-item>
          <el-descriptions-item label="总 Token">
            {{ aiTokenSummary ? formatTokenCount(aiTokenSummary.totalTokenCount) : '-' }}
          </el-descriptions-item>
          <el-descriptions-item label="摘要" :span="3">
            <!-- AI 结论字段按 Markdown 渲染（快照来源为纯文本时同样兼容） -->
            <MarkdownView v-if="latestConclusion.summary" :content="latestConclusion.summary" />
            <div v-else class="pre-wrap-text">-</div>
          </el-descriptions-item>
          <el-descriptions-item label="根因" :span="3">
            <MarkdownView v-if="latestConclusion.rootCause" :content="latestConclusion.rootCause" />
            <div v-else class="pre-wrap-text">-</div>
          </el-descriptions-item>
          <el-descriptions-item label="解决方案" :span="3">
            <MarkdownView v-if="latestConclusion.solution" :content="latestConclusion.solution" />
            <div v-else class="pre-wrap-text">-</div>
          </el-descriptions-item>
          <el-descriptions-item label="预防建议" :span="3">
            <MarkdownView v-if="latestConclusion.prevention" :content="latestConclusion.prevention" />
            <div v-else class="pre-wrap-text">-</div>
          </el-descriptions-item>
          <el-descriptions-item label="风险说明" :span="3">
            <MarkdownView v-if="latestConclusion.risk" :content="latestConclusion.risk" />
            <div v-else class="pre-wrap-text">-</div>
          </el-descriptions-item>
          <el-descriptions-item label="负责人" :span="3">{{
            latestConclusion.owner || '-'
          }}</el-descriptions-item>
          <el-descriptions-item label="状态总结" :span="3">
            <div class="status-summary-line">
              <div class="pre-wrap-text">
                <template v-if="statusSummaryText">{{ statusSummaryText }}</template>
                <span v-else class="status-summary-empty">尚未生成</span>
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
                  {{ statusSummaryText ? '重新生成' : '生成总结' }}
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
    title="新建问题实例并绑定"
    width="640px"
    append-to-body
    destroy-on-close
  >
    <el-alert
      type="info"
      show-icon
      :closable="false"
      class="mb12"
      :title="`将为当前工单创建问题实例，并把相似工单 ${pendingSimilarTicket?.ticketNo || '-'} 一并归入该问题`"
    />
    <el-form :model="issueCreateBindForm" label-width="100px">
      <el-form-item label="问题标题" required>
        <el-input v-model="issueCreateBindForm.title" maxlength="500" show-word-limit />
      </el-form-item>
      <el-form-item label="问题摘要">
        <el-input v-model="issueCreateBindForm.summary" type="textarea" :rows="3" />
      </el-form-item>
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item label="状态">
            <el-select v-model="issueCreateBindForm.status" style="width: 100%">
              <el-option label="待处理" value="open" />
              <el-option label="处理中" value="processing" />
              <el-option label="已解决" value="resolved" />
              <el-option label="已关闭" value="closed" />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item label="严重等级">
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
          <el-form-item label="项目">{{ issueCreateBindForm.projectName || '-' }}</el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item label="模块">{{ issueCreateBindForm.moduleName || '-' }}</el-form-item>
        </el-col>
      </el-row>
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item label="根因分类">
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
          <el-form-item label="负责人">{{ issueCreateBindForm.ownerName || '-' }}</el-form-item>
        </el-col>
      </el-row>
    </el-form>
    <template #footer>
      <el-button @click="issueCreateBindOpen = false">取消</el-button>
      <el-button type="primary" :loading="issueActionLoading" @click="submitIssueCreateBind">
        确认创建并绑定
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
