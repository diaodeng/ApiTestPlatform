<script setup name="TicketDetailWithList">
  import { computed, getCurrentInstance, reactive, ref, toRefs, watch } from 'vue';
  import { useI18n } from 'vue-i18n';
  import TicketDetailOverviewTab from './detail-tabs/TicketDetailOverviewTab.vue';
  import TicketDetailLogPullTab from './detail-tabs/TicketDetailLogPullTab.vue';
  import TicketDetailCollabTab from './detail-tabs/TicketDetailCollabTab.vue';
  import TicketDetailCommentsTab from './detail-tabs/TicketDetailCommentsTab.vue';
  import TicketDetailHistoryTab from './detail-tabs/TicketDetailHistoryTab.vue';
  import TicketDescriptionBlock from './detail-shared/TicketDescriptionBlock.vue';
  import SuggestedReplyDialog from './detail-shared/SuggestedReplyDialog.vue';
  import {
    addTicketAiAnalysis,
    bindTicketIssue,
    createAndBindTicketIssue,
    generateTicketSuggestedReply,
    getTicketSimilarTickets,
    getTicketSummary,
    getTicketLogPullProjectVendorMap,
    listTicketAiAnalysisTasks,
    listTicketIssues,
    retryTicketAiAnalysis,
    cancelTicketAiAnalysis,
    resendTicketAiResultReply,
    saveTicketLogPullProjectVendorMap,
    translateTicketDescription,
    unbindTicketIssue,
    updateTicketSimilarityCaseStatus,
  } from '@/api/ticket/ticket';
  import { listTicketLogPulls } from '@/api/ticket/logPull';
  import {
    getLogPullStatusTagType,
    getOptionLabel,
    logPullStatusOptions,
    severityOptions,
    sourceOptions,
  } from '../constants';
  import { useAiRepoMapping } from '../hooks/useAiRepoMapping';
  import { useOptions } from '../hooks/useOptions';
  import { useWorkflow } from '../hooks/useWorkflow';
  import {
    buildTicketAiPreferenceDefaults,
    saveTicketAiPreferencePatch,
  } from '../hooks/useTicketAiPreference';
  import { useAiProviderModelOptions } from '../hooks/useAiProviderModelOptions';
  import TicketIssueDetailDrawer from './TicketIssueDetailDrawer.vue';
  import AgentSelect from '@/components/common/AgentSelect.vue';
  import AiAnalysisResultOverview from '@/components/common/AiAnalysisResultOverview.vue';
  import MarkdownView from '@/components/common/MarkdownView.vue';
  import HelpTip from './HelpTip.vue';
  import { Setting } from '@element-plus/icons-vue';

  const { t } = useI18n();

  const props = defineProps({
    open: {
      type: Boolean,
      default: false,
    },
    ticketId: {
      type: [Number, String],
      default: undefined,
    },
  });

  const emit = defineEmits(['update:open', 'changed', 'closed']);

  const { proxy } = getCurrentInstance();
  // 公用调用链明细弹窗状态（AiCallChainDialog 全局组件，本地展示不跳页）
  const callChainOpen = ref(false);
  const callChainExecutionId = ref('');
  const currentTicketId = ref();
  const detailOpen = computed({
    get: () => props.open,
    set: (value) => emit('update:open', value),
  });

  /**
   * 通知父组件详情数据已改变，父组件只需要按需刷新列表。
   * @returns {Promise<void>} 与原 getList 调用兼容的 Promise
   */
  function emitChanged() {
    emit('changed');
    return Promise.resolve();
  }

  // 问题实例详情抽屉：就地打开（叠在工单详情弹窗之上），不跳路由
  const issueDrawerOpen = ref(false);
  const currentIssueId = ref('');
  const issueDrawerRef = ref(null);

  /**
   * 就地打开当前工单归属问题实例的详情抽屉。
   * 雪花ID超JS安全整数范围时后端已转字符串透传，这里仅做字符串校验，不做 Number() 转换。
   */
  function openIssueDetailDrawer() {
    const issueId = String(detail.value.issueId ?? '').trim();
    if (!/^\d+$/.test(issueId) || issueId === '0') {
      proxy.$modal.msgWarning(t('ticketMain.detail.noIssueBound'));
      return;
    }
    currentIssueId.value = issueId;
    issueDrawerOpen.value = true;
    issueDrawerRef.value?.open(issueId);
  }

  /**
   * 抽屉内归因变更（绑定/更换/解绑）后刷新当前工单详情，
   * 保证弹窗中"所属问题/归因确认/影响工单数"等字段与抽屉内操作结果一致。
   */
  function handleIssueDrawerChanged() {
    refreshDetailAndNotify();
  }

  const {
    projectOptions,
    rootCauseTypeOptions,
    solutionTypeOptions,
    providerOptions,
    analysisPromptOptions,
    detailVersionOptions,
    loadProjectVendorMapOptions,
    loadProviderOptions,
    loadAnalysisPromptOptions,
    getTicketAutomationLogPullConfig,
    resolveAiAnalysisProviderAgent,
    resolveAiAnalysisExecutorOptions,
    resolveAiAnalysisDefaultExecutor,
    resolveDefaultAiPromptTemplateCodesFromDetail,
    loadDetailVersionOptions,
    loadProjectOptions,
    loadStatClassificationOptions,
    formatStatOption,
    formatProblemFlag,
    formatIssueType,
    formatResolution,
    formatProblemPattern,
  } = useOptions();
  const currentTicketStatus = ref('');
  const { ticketStatusOptions, getStatusTagType, loadWorkflowConfig } =
    useWorkflow(currentTicketStatus);

  const detailMainTab = ref('overview');
  const detailMoreInfoExpanded = ref(false);
  const descriptionTranslateLoading = ref(false);
  const issueCreateBindOpen = ref(false);
  const issueBindExistingOpen = ref(false);
  const issueBindExistingLoading = ref(false);
  const issueOptions = ref([]);
  const issueActionLoading = ref(false);
  const issueCreateBindForm = ref({});
  const issueBindExistingForm = ref({});
  const detail = ref({});
  const detailLoading = ref(false);
  const similarTickets = ref([]);
  const symptomTickets = ref([]);
  const caseTickets = ref([]);
  const similarLoading = ref(false);
  const similarError = ref('');
  const similarStatus = ref('idle');
  let detailRequestGeneration = 0;
  let aiPollingGeneration = 0;
  const aiAnalysisSubmitting = ref(false);
  const aiAnalysisRetryLoading = ref(false);
  const aiAnalysisCancelLoading = ref(false);
  const aiReplyResendLoading = ref(false);
  const aiAnalysisRefreshLoading = ref(false);
  const aiAnalysisOpen = ref(false);
  const aiAnalysisLogPullLoading = ref(false);
  const aiAnalysisLogPullOptions = ref([]);
  const aiTaskHistoryOpen = ref(false);
  const aiTaskDetailOpen = ref(false);
  const selectedAiTask = ref(null);
  // aiRepoMapping* 已提取到 hooks/useAiRepoMapping.js
  const {
    aiRepoMappingOpen,
    aiRepoMappingSubmitting,
    aiRepoMappingList,
    aiRepoMappingTotal,
    aiRepoMappingForm,
    aiRepoMappingRules,
    resetAiRepoMappingForm,
    openAiRepoMappingDialog,
    submitAiRepoMapping,
  } = useAiRepoMapping(detail, proxy);
  const projectVendorMapOpen = ref(false);
  const projectVendorMapLoading = ref(false);
  const projectVendorMapSubmitting = ref(false);
  const aiTaskLoading = ref(false);
  const { modelOptions: aiAnalysisModelOptions, loadModelOptions: loadAiAnalysisModelOptions } =
    useAiProviderModelOptions();
  const aiTaskList = ref([]);
  const aiTaskTotal = ref(0);
  // detailVersionOptions 已通过 useOptions() 提供
  const aiAnalysisTaskForm = ref({
    versionId: undefined,
    logPullRecordId: undefined,
    agentCode: '',
    aiProviderCode: '',
    aiModelName: '',
    executor: '',
    forceRefresh: false,
    logAnalysisMode: 'hybrid',
    logTimeMode: 'none',
    logWindowMissingStrategy: 'agent_extract',
    logBeginTime: '',
    logEndTime: '',
    logPointTime: '',
    rangeBeforeMinutes: 5,
    rangeAfterMinutes: 10,
    extraInstruction: '',
    promptTemplateCodes: [],
    // 分析完成后是否回帖 AI 结果到工单群话题：follow 跟随全局配置（默认）、on 本次回帖、off 本次不回帖。
    aiResultFollowUp: 'follow',
    // 是否启用 MCP 自助取证：开启后 AI 可通过 MCP 工具自助拉取 POS/后端日志、检索诊断知识、查询授权数据库
    mcpEnabled: false,
  });
  // 高级设置折叠状态：默认收起（Agent/Provider 等技术配置已按默认链路填好，收起仅是视觉折叠，提交不受影响）
  const aiAdvancedOpen = ref([]);

  /**
   * 构造高级设置收起时展示的默认值摘要。
   * 实现过程：从偏好/自动化配置/快照三层链路解析出的表单当前值转成可读短语，
   * 让用户不展开也能发现异常默认值；Provider 未配置等关键默认值缺失时提示展开。
   */
  const aiAdvancedSummary = computed(() => {
    const providerCode = String(aiAnalysisTaskForm.value.aiProviderCode || '').trim();
    const agentCode = String(aiAnalysisTaskForm.value.agentCode || '').trim();
    const executor = String(aiAnalysisTaskForm.value.executor || '').trim();
    const parts = [];
    parts.push(
      `${t('ticketMain.aiAnalysis.summaryProvider')}: ${
        providerCode || t('ticketMain.aiAnalysis.summaryNotSet')
      }`
    );
    parts.push(
      `${t('ticketMain.aiAnalysis.summaryAgent')}: ${
        agentCode || t('ticketMain.aiAnalysis.summaryAuto')
      }`
    );
    parts.push(
      `${t('ticketMain.aiAnalysis.summaryMcp')}: ${
        aiAnalysisTaskForm.value.mcpEnabled
          ? t('ticketMain.collab.mcpOn')
          : t('ticketMain.collab.mcpInherit')
      }`
    );
    if (executor) {
      parts.push(`${t('ticketMain.aiAnalysis.summaryExecutor')}: ${executor}`);
    }
    return parts.join(' · ');
  });

  /**
   * 核心默认值是否缺失（Provider 未配置等）：缺失时自动展开高级设置，
   * 避免用户在默认值不完整的情况下无感知提交。
   */
  const aiAdvancedDefaultsMissing = computed(() => {
    const providerCode = String(aiAnalysisTaskForm.value.aiProviderCode || '').trim();
    const agentCode = String(aiAnalysisTaskForm.value.agentCode || '').trim();
    return !providerCode && !agentCode;
  });

  /**
   * 根据 Provider 绑定关系回填 AI 分析 Agent。
   * useOptions 只负责解析选项，页面层负责写入当前分析表单。
   */
  function applyAiAnalysisProviderAgent(providerCode) {
    const providerAgentCode = resolveAiAnalysisProviderAgent(providerCode);
    if (providerAgentCode) {
      aiAnalysisTaskForm.value.agentCode = providerAgentCode;
    }
  }

  /**
   * 根据 Provider 支持列表回填 AI 分析执行器。
   * 优先取默认执行器，未配置时取首个分析执行器。
   */
  function applyAiAnalysisProviderExecutor(providerCode) {
    aiAnalysisTaskForm.value.executor = resolveAiAnalysisDefaultExecutor(providerCode) || '';
  }

  /**
   * 记录发起 AI 分析弹窗中用户手动选择的 Agent。
   */
  function handleAiAnalysisAgentChange(agentCode) {
    saveTicketAiPreferencePatch({ agentCode });
  }

  /**
   * 记录发起 AI 分析弹窗中用户手动选择的执行器。
   */
  function handleAiAnalysisExecutorChange(executor) {
    saveTicketAiPreferencePatch({ executor });
  }

  /**
   * 处理 AI 分析 Provider 变更，保持与备份分支一致的 Agent 自动带入行为。
   */
  function handleAiAnalysisProviderChange(providerCode) {
    applyAiAnalysisProviderAgent(providerCode);
    applyAiAnalysisProviderExecutor(providerCode);
    saveTicketAiPreferencePatch({
      aiProviderCode: providerCode,
      aiModelName: '',
      agentCode: aiAnalysisTaskForm.value.agentCode,
      executor: aiAnalysisTaskForm.value.executor,
    });
    // Provider切换后清理旧模型，再加载新Provider的启用模型。
    aiAnalysisTaskForm.value.aiModelName = '';
    loadAiAnalysisModelOptions(providerCode);
  }

  function handleAiAnalysisModelChange(aiModelName) {
    saveTicketAiPreferencePatch({ aiModelName });
  }

  /**
   * 记录发起 AI 分析弹窗中用户手动选择的追加提示词。
   */
  function handleAiAnalysisPromptTemplateChange(promptTemplateCodes) {
    saveTicketAiPreferencePatch({ promptTemplateCodes });
  }

  /**
   * 从当前工单详情解析默认追加提示词编码。
   */
  function resolveDefaultAiPromptTemplateCodes() {
    return resolveDefaultAiPromptTemplateCodesFromDetail(detail.value);
  }
  const projectVendorMapForm = ref({
    projectId: undefined,
    projectName: '',
    venderNo: '',
  });
  const aiTaskQuery = ref({
    pageNum: 1,
    pageSize: 10,
    status: undefined,
  });

  const aiTerminalStatuses = ['success', 'failed', 'canceled'];

  const data = reactive({
    aiAnalysisRules: {
      versionId: [],
    },
    projectVendorMapRules: {
      venderNo: [{ required: true, message: t('ticketMain.detail.ruleVendorNoRequired'), trigger: 'blur' }],
    },
  });

  const { aiAnalysisRules, projectVendorMapRules } = toRefs(data);

  const detailTitle = computed(() => `${t('ticketMain.detail.detailPrefix')}${detail.value.title || ''}`);
  // 口径约定（2026-10-03 起）：description 即原始描述，译文在 aiTranslation 独立展示
  const detailOriginalDescription = computed(() => {
    const originalText = String(detail.value.originalDescription || '').trim();
    if (originalText) {
      return originalText;
    }
    return String(detail.value.description || '').trim();
  });
  const detailAiTranslation = computed(() => {
    const raw = String(
      detail.value.aiTranslation ||
        detail.value.extraData?.aiTranslation ||
        detail.value.extraData?.ai_translation ||
        ''
    ).trim();
    // 口径约定（2026-10-03 起）：ai_translation 存的就是纯译文，直接展示
    return raw;
  });

  // SN 侧状态提示文案：守卫拦截过时提示内部状态已被保留，未拦截时仅展示 SN 原始状态
  const externalStatusTooltip = computed(() => {
    const guard = detail.value.externalStatusGuard || {};
    if (guard.kept) {
      return t('ticketMain.detail.snGuardTooltip', { text: detail.value.externalStatusText || guard.incomingStatusText || '-' });
    }
    return t('ticketMain.detail.snStatusTextTip', { text: detail.value.externalStatusText });
  });

  /**
   * 解析详情页默认版本号。
   * 优先使用工单自身版本号，其次使用当前项目版本选项中的第一个版本。
   * @returns {string} 默认版本号。
   */
  function resolveDefaultVersionId() {
    return detail.value.affectedVersionId || detailVersionOptions.value[0]?.value || undefined;
  }

  // 分析执行器下拉选项：仅当前 Provider 支持的分析执行器，附带可读标签。
  const executorLabelMap = { codex: 'Codex Worker', claude_code: 'Claude Code Worker' };
  const aiAnalysisExecutorOptions = computed(() =>
    resolveAiAnalysisExecutorOptions(aiAnalysisTaskForm.value.aiProviderCode).map((value) => ({
      value,
      label: executorLabelMap[value] || value,
    }))
  );

  function handleAiRepoMappingProjectChange(projectId) {
    aiRepoMappingForm.value.versionId = undefined;
    loadDetailVersionOptions(projectId);
  }

  const latestSnapshotSummary = computed(
    () =>
      detail.value.latestSnapshot?.summary ||
      detail.value.snapshots?.[0]?.summary ||
      detail.value.rootCause ||
      detail.value.description ||
      ''
  );
  // normalizeWorkflowStatusOptions / getStatusTagType / loadWorkflowConfig 已提取到 hooks/useWorkflow.js

  function formatIssueRelationType(value) {
    const relationType = String(value || '').trim();
    const labelMap = {
      primary: t('ticketMain.issueDrawer.relPrimary'),
      similar: t('ticketMain.issueDrawer.relSimilar'),
      manual: t('ticketMain.issueDrawer.relManual'),
      duplicate: t('ticketMain.detail.relDuplicate'),
      related: t('ticketMain.issueDrawer.relRelated'),
    };
    return labelMap[relationType] || relationType || '-';
  }
  const aiTaskDetailPayload = computed(() => selectedAiTask.value || {});
  const aiPromptLayers = computed(() => detail.value.aiPromptLayers || {});
  const aiPromptLayerItems = computed(() => [
    { key: 'project', label: t('ticketMain.aiAnalysis.layerProject'), layer: aiPromptLayers.value.project },
    { key: 'moduleCommon', label: t('ticketMain.aiAnalysis.layerModuleCommon'), layer: aiPromptLayers.value.moduleCommon },
    { key: 'moduleProject', label: t('ticketMain.aiAnalysis.layerModuleProject'), layer: aiPromptLayers.value.moduleProject },
  ]);
  const aiPromptHintTitle = computed(() => {
    const projectName =
      aiPromptLayers.value?.project?.projectName || detail.value.projectName || '';
    const moduleName =
      aiPromptLayers.value?.moduleProject?.moduleName || detail.value.moduleName || '';
    const moduleCode =
      aiPromptLayers.value?.moduleCommon?.moduleCode || detail.value.moduleCode || '';
    const parts = [t('ticketMain.aiAnalysis.promptHintBase')];
    if (projectName) parts.push(`${t('ticketMain.index.project')}：${projectName}`);
    if (moduleName) parts.push(`${t('ticketMain.index.module')}：${moduleName}`);
    if (moduleCode) parts.push(`${t('ticketMain.aiAnalysis.promptHintCode')}：${moduleCode}`);
    return parts.join('，');
  });
  const aiPromptHintDesc = computed(() => {
    const hasDefaultPrompt = Boolean(aiPromptLayers.value?.hasDefaultPrompt);
    if (!hasDefaultPrompt) {
      return t('ticketMain.aiAnalysis.promptHintNoDefault');
    }
    return t('ticketMain.aiAnalysis.promptHintWithDefault');
  });

  // ticketStatusOptions / statusTransitionOptions 已提取到 hooks/useWorkflow.js

  // 将查询栏中的单值或多选数组统一转成数组，便于后续拼接查询参数。

  // 将多选数组拼成后端约定的逗号分隔查询参数。

  // 构造工单列表查询参数，避免全局 GET 序列化把数组转成 field[0] 形式。

  function syncDetailBundle(payload) {
    detail.value = payload || {};
  }

  function isCurrentDetailRequest(ticketId, generation) {
    return (
      props.open && currentTicketId.value === ticketId && detailRequestGeneration === generation
    );
  }

  function stopAiTaskPolling() {
    aiPollingGeneration += 1;
  }

  function resetDetailLoadingState() {
    detail.value = {};
    detailLoading.value = false;
    similarTickets.value = [];
    symptomTickets.value = [];
    caseTickets.value = [];
    similarLoading.value = false;
    similarError.value = '';
    similarStatus.value = 'idle';
  }

  function loadSimilarTickets(ticketId, generation) {
    similarLoading.value = true;
    similarError.value = '';
    similarStatus.value = 'loading';
    return getTicketSimilarTickets(ticketId, { limit: 5 })
      .then((response) => {
        if (!isCurrentDetailRequest(ticketId, generation)) return;
        const payload = response?.data || {};
        similarTickets.value = payload.items || [];
        symptomTickets.value =
          payload.symptomTickets ||
          payload.items?.filter((item) => item.matchType !== 'case') ||
          [];
        caseTickets.value =
          payload.caseTickets || payload.items?.filter((item) => item.matchType === 'case') || [];
        similarStatus.value = payload.status || 'ready';
        similarError.value = payload.message || '';
      })
      .catch((error) => {
        if (!isCurrentDetailRequest(ticketId, generation)) return;
        similarTickets.value = [];
        symptomTickets.value = [];
        caseTickets.value = [];
        similarStatus.value = 'failed';
        similarError.value = error?.message || t('ticketMain.detail.msgSimilarLoadFailed');
      })
      .finally(() => {
        if (isCurrentDetailRequest(ticketId, generation)) {
          similarLoading.value = false;
        }
      });
  }

  function reloadSimilarTickets() {
    if (!currentTicketId.value || !props.open) return Promise.resolve();
    return loadSimilarTickets(currentTicketId.value, detailRequestGeneration);
  }

  /**
   * 解析外部工单详情链接，优先使用同步来源和原始字段。
   * @param {object} ticketRow 工单行或详情数据
   * @returns {string} 可打开的外部工单链接
   */
  function resolveTicketDetailUrl(ticketRow) {
    const row = ticketRow || {};
    const syncSummary = row.syncSummary || row.sync_summary || {};
    const extraData = row.extraData || row.extra_data || {};
    const externalSync = extraData.externalSync || extraData.external_sync || {};
    const source = externalSync.source || {};
    const value = String(
      row.ticketUrl ||
        row.ticket_url ||
        row.url ||
        syncSummary.ticketUrl ||
        syncSummary.ticket_url ||
        syncSummary.sourceRecordUrl ||
        syncSummary.source_record_url ||
        source.ticketUrl ||
        source.ticket_url ||
        source.recordUrl ||
        source.record_url ||
        ''
    ).trim();
    return value || '';
  }

  function refreshDetail() {
    if (!currentTicketId.value || !props.open) {
      return Promise.resolve();
    }
    const ticketId = currentTicketId.value;
    const generation = detailRequestGeneration;
    detailLoading.value = true;
    return getTicketSummary(ticketId)
      .then((response) => {
        if (!isCurrentDetailRequest(ticketId, generation)) return;
        syncDetailBundle(response.data || {});
        return loadDetailVersionOptions(detail.value.projectId);
      })
      .finally(() => {
        if (isCurrentDetailRequest(ticketId, generation)) {
          detailLoading.value = false;
        }
      });
  }

  /**
   * 子组件完成数据变更后，刷新详情基础信息并通知列表页。
   * @returns {Promise<void>} 刷新与通知完成 Promise。
   */
  function refreshDetailAndNotify() {
    return Promise.all([refreshDetail(), emitChanged()]).then(() => undefined);
  }

  // 案例状态变更请求进行中状态
  const caseActionLoading = ref(false);

  // ------- 建议回复（AI 生成草稿 → 弹窗编辑 → 插入回复编辑器人工发送） -------
  // 建议回复弹窗显示状态
  const suggestedReplyVisible = ref(false);
  // 生成请求进行中状态（面板按钮与弹窗内重新生成共用）
  const suggestedReplyLoading = ref(false);
  // 弹窗内的回复草稿文本（可编辑，插入时取当前值）
  const suggestedReplyText = ref('');
  // 引用来源列表（相似已验证案例投影）
  const suggestedReplyReferences = ref([]);
  // 生成模型名称（展示用元信息）
  const suggestedReplyModelName = ref('');
  // 弹窗内错误提示（CASE_NOT_VERIFIED / 未启用 / Provider 未配置等业务错误）
  const suggestedReplyError = ref('');
  // 待插入回复编辑器的文本；CommentsTab watch 到非空值后注入并 emit inserted 清空
  const pendingCommentInsertText = ref('');

  /**
   * 生成建议回复草稿：调后端接口（基于已验证案例），成功后弹出编辑弹窗。
   * 由相似面板"生成建议回复"按钮触发，也可从弹窗"重新生成"复用。
   * @returns {Promise<void>}
   */
  async function handleGenerateSuggestedReply() {
    if (!currentTicketId.value || suggestedReplyLoading.value) {
      return;
    }
    suggestedReplyLoading.value = true;
    suggestedReplyError.value = '';
    try {
      const response = await generateTicketSuggestedReply(currentTicketId.value);
      const payload = response?.data || {};
      if (payload.success === false) {
        suggestedReplyError.value = payload.errorMessage || t('ticketMain.detail.msgGenerateFailedRetry');
        suggestedReplyVisible.value = true;
        return;
      }
      suggestedReplyText.value = String(payload.replyText || '');
      suggestedReplyReferences.value = Array.isArray(payload.references) ? payload.references : [];
      suggestedReplyModelName.value = String(payload.modelName || '');
      suggestedReplyVisible.value = true;
    } catch (error) {
      // 兼容两种失败形态：后端 400 业务错误（msg 携带提示）与网络异常
      suggestedReplyError.value = error?.msg || error?.message || t('ticketMain.detail.msgGenerateFailedConfig');
      suggestedReplyVisible.value = true;
    } finally {
      suggestedReplyLoading.value = false;
    }
  }

  /**
   * 弹窗确认插入：切换到评论 tab 并记录待插入文本，由 CommentsTab 注入编辑器。
   * 插入后不自动发送，人工在编辑器中审核修改后再点发送。
   * @param {string} text 弹窗中（可能已编辑的）回复文本
   * @returns {void}
   */
  function handleInsertSuggestedReply(text) {
    const insertText = String(text || '').trim();
    if (!insertText) {
      return;
    }
    pendingCommentInsertText.value = insertText;
    detailMainTab.value = 'comments';
  }

  /**
   * CommentsTab 完成编辑器注入后回调，清空待插入文本避免重复插入。
   * @returns {void}
   */
  function handleCommentInsertDone() {
    pendingCommentInsertText.value = '';
  }

  // 案例状态对应的确认文案；verified 需要说明确认知情，rejected 需要填写驳回原因
  const CASE_ACTION_CONFIRM = {
    verified: {
      title: t('ticketMain.similar.verifyCase'),
      tip: t('ticketMain.detail.caseVerifyTip'),
      needRemark: false,
      remarkLabel: '',
    },
    draft: {
      title: t('ticketMain.similar.revertDraft'),
      tip: t('ticketMain.detail.caseDraftTip'),
      needRemark: false,
      remarkLabel: '',
    },
    rejected: {
      title: t('ticketMain.similar.rejectCase'),
      tip: t('ticketMain.detail.caseRejectTip'),
      needRemark: true,
      remarkLabel: t('ticketMain.detail.rejectReason'),
    },
  };

  /**
   * 变更当前工单相似处理案例状态（确认/回退草稿/驳回）。
   * 由相似面板“当前工单案例”区块触发，成功后刷新概览与相似结果缓存。
   * @param {string} status 目标状态：verified/draft/rejected
   * @returns {void}
   */
  function handleCaseAction(status) {
    const action = CASE_ACTION_CONFIRM[status];
    if (!action || !currentTicketId.value || caseActionLoading.value) {
      return;
    }
    let remarkPromise = Promise.resolve('');
    if (action.needRemark) {
      const input = window.prompt(action.remarkLabel || t('ticketMain.detail.inputRemark'), '');
      if (input === null) {
        return;
      }
      remarkPromise = Promise.resolve(String(input).trim());
    }
    remarkPromise
      .then((remark) => {
        if (action.needRemark && !remark) {
          proxy.$modal.msgWarning(`${action.remarkLabel || t('ticketMain.detail.remarkFallback')}${t('ticketMain.detail.cannotBeEmpty')}`);
          return null;
        }
        return proxy.$modal
          .confirm(action.tip)
          .then(() => {
            caseActionLoading.value = true;
            return updateTicketSimilarityCaseStatus(currentTicketId.value, { status, remark });
          })
          .then((response) => {
            proxy.$modal.msgSuccess(response?.msg || t('ticketMain.detail.msgCaseStatusUpdated'));
            // 案例状态变化影响相似召回，后端已失效相似缓存，这里同时刷新概览与相似结果
            return Promise.all([refreshDetail(), reloadSimilarTickets()]);
          })
          .finally(() => {
            caseActionLoading.value = false;
          });
      })
      .catch(() => undefined);
  }

  function buildIssueBindExistingForm() {
    return {
      issueId: detail.value.issueId || undefined,
      relationType: detail.value.issueRelationType || 'manual',
      confirmed: detail.value.issueConfirmed !== false,
      remark: '',
    };
  }

  function formatIssueOption(item) {
    return [item.issueNo || item.issueId, item.title, item.status ? `【${item.status}】` : '']
      .filter(Boolean)
      .join(' ');
  }

  function openIssueBindExistingDialog() {
    if (!detail.value.ticketId) {
      proxy.$modal.msgWarning(t('ticketMain.detail.msgOpenDetailFirst'));
      return;
    }
    issueBindExistingForm.value = buildIssueBindExistingForm();
    issueOptions.value = detail.value.issueId
      ? [
          {
            issueId: detail.value.issueId,
            issueNo: detail.value.issueNo,
            title: detail.value.issueTitle,
            status: detail.value.issueStatus,
          },
        ]
      : [];
    issueBindExistingOpen.value = true;
  }

  function searchIssuesForBind(keyword) {
    const text = String(keyword || '').trim();
    if (!text) {
      return Promise.resolve(issueOptions.value);
    }
    issueBindExistingLoading.value = true;
    return listTicketIssues({
      keyword: text,
      // 只按项目收敛：问题实例的 module_id 经常为空，等值过滤会把它们全部排除（如 ISS202608262043357173623808）
      projectId: detail.value.projectId || undefined,
      pageNum: 1,
      pageSize: 20,
    })
      .then((response) => {
        const rows = response.rows || response.data || [];
        const current = issueOptions.value.find(
          (item) => String(item.issueId) === String(detail.value.issueId)
        );
        issueOptions.value =
          current && !rows.some((item) => String(item.issueId) === String(current.issueId))
            ? [current, ...rows]
            : rows;
        return issueOptions.value;
      })
      .finally(() => {
        issueBindExistingLoading.value = false;
      });
  }

  function submitIssueBindExisting() {
    const targetIssueId = issueBindExistingForm.value.issueId;
    if (!targetIssueId) {
      proxy.$modal.msgWarning(t('ticketMain.index.msgSelectTargetIssue'));
      return;
    }
    const currentIssueId = detail.value.issueId;
    const execute = () => {
      issueActionLoading.value = true;
      return bindTicketIssue(detail.value.ticketId, {
        issueId: targetIssueId,
        relationType: issueBindExistingForm.value.relationType || 'manual',
        confirmed: issueBindExistingForm.value.confirmed !== false,
        remark: issueBindExistingForm.value.remark || '',
      })
        .then(() => {
          proxy.$modal.msgSuccess(currentIssueId ? t('ticketMain.detail.msgIssueChanged') : t('ticketMain.detail.msgIssueLinked'));
          issueBindExistingOpen.value = false;
          return Promise.all([refreshDetail(), emitChanged()]);
        })
        .finally(() => {
          issueActionLoading.value = false;
        });
    };
    if (currentIssueId && String(currentIssueId) !== String(targetIssueId)) {
      proxy.$modal.confirm(t('ticketMain.detail.confirmChangeIssue')).then(execute);
      return;
    }
    execute();
  }

  function buildIssueCreateBindForm() {
    return {
      title: detail.value.issueTitle || detail.value.title || '',
      summary:
        detail.value.rootCause || latestSnapshotSummary.value || detail.value.description || '',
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
      relationType: 'manual',
      confirmed: true,
    };
  }

  function openIssueCreateBindDialog() {
    if (!detail.value.ticketId) {
      proxy.$modal.msgWarning(t('ticketMain.detail.msgOpenDetailFirst'));
      return;
    }
    issueCreateBindForm.value = buildIssueCreateBindForm();
    issueCreateBindOpen.value = true;
  }

  function submitIssueCreateBind() {
    const titleText = String(issueCreateBindForm.value.title || '').trim();
    if (!titleText) {
      proxy.$modal.msgWarning(t('ticketMain.overview.msgIssueTitleRequired'));
      return;
    }
    issueActionLoading.value = true;
    createAndBindTicketIssue(detail.value.ticketId, {
      ...issueCreateBindForm.value,
      title: titleText,
    })
      .then(() => {
        proxy.$modal.msgSuccess(t('ticketMain.detail.msgIssueCreatedBound'));
        issueCreateBindOpen.value = false;
        return Promise.all([refreshDetail(), emitChanged()]);
      })
      .finally(() => {
        issueActionLoading.value = false;
      });
  }

  function handleUnbindIssue() {
    if (!detail.value.ticketId || !detail.value.issueId) {
      return;
    }
    proxy.$modal
      .confirm(
        t('ticketMain.detail.confirmUnbindIssue', { issueNo: detail.value.issueNo || detail.value.issueId })
      )
      .then(() => {
        issueActionLoading.value = true;
        return unbindTicketIssue(detail.value.ticketId);
      })
      .then(() => {
        proxy.$modal.msgSuccess(t('ticketMain.detail.msgUnbound'));
        return Promise.all([refreshDetail(), emitChanged()]);
      })
      .finally(() => {
        issueActionLoading.value = false;
      });
  }

  // createDefaultAiRepoMappingForm / resetAiRepoMappingForm 已提取到 hooks/useAiRepoMapping.js

  function createDefaultProjectVendorMapForm(projectId, projectName) {
    return {
      projectId,
      projectName: projectName || '',
      venderNo: '',
    };
  }

  function resetProjectVendorMapForm() {
    projectVendorMapForm.value = createDefaultProjectVendorMapForm(
      detail.value.projectId,
      detail.value.projectName || detail.value.merchantName || ''
    );
    if (proxy.$refs.projectVendorMapRef) {
      proxy.resetForm('projectVendorMapRef');
    }
  }

  function openProjectVendorMapDialog() {
    if (!detail.value.projectId) {
      proxy.$modal.msgWarning(t('ticketMain.detail.msgNoProjectForVendorMap'));
      return;
    }
    projectVendorMapLoading.value = true;
    getTicketLogPullProjectVendorMap(detail.value.projectId)
      .then((response) => {
        const row = response.data || {};
        projectVendorMapForm.value = {
          projectId: row.projectId || detail.value.projectId,
          projectName:
            row.projectName || detail.value.projectName || detail.value.merchantName || '',
          venderNo: row.venderNo || '',
        };
      })
      .catch(() => {
        resetProjectVendorMapForm();
      })
      .finally(() => {
        projectVendorMapLoading.value = false;
        projectVendorMapOpen.value = true;
      });
  }

  function submitProjectVendorMap() {
    proxy.$refs.projectVendorMapRef.validate((valid) => {
      if (!valid) return;
      projectVendorMapSubmitting.value = true;
      const payload = {
        projectId: projectVendorMapForm.value.projectId,
        projectName: projectVendorMapForm.value.projectName,
        venderNo: projectVendorMapForm.value.venderNo,
      };
      saveTicketLogPullProjectVendorMap(payload)
        .then(() => {
          proxy.$modal.msgSuccess(t('ticketMain.detail.msgVendorMapSaved'));
          projectVendorMapOpen.value = false;
          loadProjectVendorMapOptions();
        })
        .finally(() => {
          projectVendorMapSubmitting.value = false;
        });
    });
  }

  // loadAiRepoMappings 已提取到 hooks/useAiRepoMapping.js

  function loadAiAnalysisTasks(silent = false) {
    if (!currentTicketId.value) {
      return Promise.resolve([]);
    }
    if (!silent) {
      aiTaskLoading.value = true;
    }
    return listTicketAiAnalysisTasks(currentTicketId.value, aiTaskQuery.value)
      .then((response) => {
        aiTaskList.value = response.rows || [];
        aiTaskTotal.value = response.total || 0;
        return aiTaskList.value;
      })
      .finally(() => {
        if (!silent) {
          aiTaskLoading.value = false;
        }
      });
  }

  function refreshAiAnalysisData(refreshTicketList = false) {
    if (!currentTicketId.value) {
      return Promise.resolve();
    }
    aiAnalysisRefreshLoading.value = true;
    const tasks = [refreshDetail(), loadAiAnalysisTasks(true)];
    if (refreshTicketList) {
      tasks.push(emitChanged());
    }
    return Promise.all(tasks).finally(() => {
      aiAnalysisRefreshLoading.value = false;
    });
  }

  function canRetryAiTask(row) {
    return (
      Boolean(row?.taskId) &&
      ['failed', 'canceled'].includes(String(row.status || '').toLowerCase())
    );
  }

  /**
   * 判断任务是否可补发结果回帖：仅分析成功或失败的终态任务、且尚未回帖过时可用。
   * 后端对已回帖任务有任务级幂等拒绝，前端按钮显隐与之对齐，避免无效操作。
   * @param {object} row AI 任务行
   * @returns {boolean} 是否显示补发按钮
   */
  function canResendAiReply(row) {
    return (
      Boolean(row?.taskId) &&
      ['success', 'failed'].includes(String(row.status || '').toLowerCase()) &&
      !row?.resultRepliedAt
    );
  }

  /**
   * 手动补发 AI 分析结果回帖到工单群话题。
   * 适用于分析完成但结果未回帖的任务（发送失败、当时配置未开启等）；
   * 不重新执行分析，服务端直接读取任务持久化结果渲染发送。
   * @param {object} row AI 任务行
   * @returns {Promise<void>} 补发完成 Promise
   */
  function resendAiResultReply(row) {
    if (!row?.taskId) {
      return;
    }
    proxy.$modal
      .confirm(t('ticketMain.aiAnalysis.confirmResend', { taskId: row.taskId }))
      .then(() => {
        aiReplyResendLoading.value = true;
        return resendTicketAiResultReply(currentTicketId.value, row.taskId);
      })
      .then(async (response) => {
        const payload = response?.data || response || {};
        if (payload.is_success === false) {
          proxy.$modal.msgError(payload.message || t('ticketMain.aiAnalysis.msgResendFailed'));
        } else {
          proxy.$modal.msgSuccess(t('ticketMain.aiAnalysis.msgResendSuccess'));
        }
        return loadAiAnalysisTasks(true);
      })
      .catch((error) => {
        if (error !== 'cancel' && error !== 'close') {
          proxy.$modal.msgError(extractReadableError(error, t('ticketMain.aiAnalysis.msgResendReplyFailed')));
        }
      })
      .finally(() => {
        aiReplyResendLoading.value = false;
      });
  }

  /**
   * 等待指定毫秒数，供 AI 任务短轮询使用。
   * @param {number} ms 等待毫秒数
   * @returns {Promise<void>} 等待完成 Promise
   */
  function sleep(ms) {
    return new Promise((resolve) => window.setTimeout(resolve, ms));
  }

  /**
   * 从接口异常对象中提取可读错误信息，避免页面显示空对象。
   * @param {unknown} error 接口异常、字符串或响应对象
   * @param {string} fallback 无法提取时的兜底文案
   * @returns {string} 可直接提示给用户的错误文案
   */
  function extractReadableError(error, fallback = '') {
    if (!error) return fallback;
    if (typeof error === 'string') return error;
    if (error instanceof Error && error.message) return error.message;
    if (typeof error === 'object') {
      const candidates = [
        error.message,
        error.msg,
        error.errorMessage,
        error.response?.data?.msg,
        error.response?.data?.message,
        error.response?.data?.detail,
        error.data?.message,
        error.data?.msg,
      ];
      for (const candidate of candidates) {
        const text = extractReadableError(candidate, '');
        if (text) return text;
      }
      try {
        const text = JSON.stringify(error);
        return text && text !== '{}' ? text : fallback;
      } catch (_error) {
        return fallback;
      }
    }
    return String(error);
  }

  /**
   * 从 AI 分析提交接口响应中提取本次提交的任务对象。
   * @param {object} response 提交接口响应
   * @returns {object | null} AI 分析任务对象，未找到时返回 null
   */
  /**
   * 判断是否应该 resume：当前选择的 Provider 和上一次相同且上一次分析成功。
   * @returns {boolean} 是否启用 resume
   */
  function shouldResumeAiAnalysis() {
    const latest = detail.value?.latestAiAnalysis || {};
    const latestContext = latest.analysisContext || {};
    const currentProvider = aiAnalysisTaskForm.value.aiProviderCode;
    const lastProvider = latestContext.selectedAiProviderCode;
    if (!currentProvider || !lastProvider) {
      return false;
    }
    if (currentProvider !== lastProvider) {
      return false;
    }
    return latest.status === 'success' || latest.status === 'SUCCESS';
  }

  function extractSubmittedAiTask(response) {
    const payload = response?.data || response || {};
    const result = payload.result || payload.data?.result || {};
    return result?.taskId ? result : null;
  }

  /**
   * 按提交结果类型（outcome）区分提示文案，避免"复用历史结果/接管执行中任务"被误认为新提交。
   * @param {object} response 提交或重试接口响应
   * @param {string} successMessage 默认成功提示
   * @returns {void}
   */
  function showOutcomeMessage(response, successMessage) {
    const outcome = String(response?.data?.outcome || response?.outcome || '').toLowerCase();
    const outcomeMessages = {
      created: t('ticketMain.aiAnalysis.outcomeCreated'),
      retried: t('ticketMain.aiAnalysis.outcomeRetried'),
      attached: t('ticketMain.aiAnalysis.outcomeAttached'),
      reused: t('ticketMain.aiAnalysis.outcomeReused'),
    };
    const message = outcomeMessages[outcome] || successMessage;
    if (outcome === 'reused') {
      proxy.$modal.msgSuccess(message);
    } else {
      proxy.$modal.msgSuccess(message);
    }
  }

  /**
   * 短轮询指定 AI 分析任务，捕获后台快速失败或成功的终态。
   * @param {number | string} taskId AI 分析任务ID
   * @param {object} options 轮询配置，包含 maxAttempts 和 intervalMs
   * @returns {Promise<object | null>} 命中终态的任务对象，超时返回 null
   */
  async function waitForAiTaskTerminal(taskId, options = {}) {
    const maxAttempts = Number(options.maxAttempts || 6);
    const intervalMs = Number(options.intervalMs || 1500);
    const pollingGeneration = aiPollingGeneration;
    const pollingTicketId = currentTicketId.value;
    for (let index = 0; index < maxAttempts; index += 1) {
      if (
        pollingGeneration !== aiPollingGeneration ||
        !props.open ||
        currentTicketId.value !== pollingTicketId
      ) {
        return null;
      }
      if (index > 0) {
        await sleep(intervalMs);
      }
      if (
        pollingGeneration !== aiPollingGeneration ||
        !props.open ||
        currentTicketId.value !== pollingTicketId
      ) {
        return null;
      }
      const tasks = await loadAiAnalysisTasks(true);
      if (
        pollingGeneration !== aiPollingGeneration ||
        !props.open ||
        currentTicketId.value !== pollingTicketId
      ) {
        return null;
      }
      const currentTask = (tasks || []).find((item) => String(item.taskId) === String(taskId));
      const status = String(currentTask?.status || '').toLowerCase();
      if (currentTask && aiTerminalStatuses.includes(status)) {
        return currentTask;
      }
    }
    return null;
  }

  /**
   * 提示 AI 分析任务提交结果，并在后台快速失败时展示真实失败原因。
   * @param {object} response 提交或重试接口响应
   * @param {string} successMessage 提交成功提示文案
   * @returns {Promise<void>} 提示完成 Promise
   */
  async function notifyAiTaskSubmitResult(response, successMessage, useOutcomeMessage = false) {
    const submittedTask = extractSubmittedAiTask(response);
    if (useOutcomeMessage) {
      showOutcomeMessage(response, successMessage);
    } else {
      proxy.$modal.msgSuccess(successMessage);
    }
    if (!submittedTask?.taskId) {
      return;
    }
    const terminalTask = await waitForAiTaskTerminal(submittedTask.taskId);
    const status = String(terminalTask?.status || '').toLowerCase();
    if (status === 'failed' || status === 'canceled') {
      const message =
        terminalTask.errorMessage ||
        terminalTask.statusDesc ||
        t('ticketMain.aiAnalysis.msgTaskRunFailed');
      proxy.$modal.msgError(message);
      selectedAiTask.value = terminalTask;
    }
  }

  /**
   * 后台短轮询 AI 分析任务终态，不阻塞提交弹窗关闭。
   * @param {object} response 提交或重试接口响应
   * @returns {void}
   */
  function watchAiTaskSubmitResult(response) {
    const submittedTask = extractSubmittedAiTask(response);
    if (!submittedTask?.taskId) {
      return;
    }
    waitForAiTaskTerminal(submittedTask.taskId)
      .then((terminalTask) => {
        const status = String(terminalTask?.status || '').toLowerCase();
        if (status === 'failed' || status === 'canceled') {
          const message =
            terminalTask.errorMessage ||
            terminalTask.statusDesc ||
            t('ticketMain.aiAnalysis.msgTaskRunFailed');
          proxy.$modal.msgError(message);
          selectedAiTask.value = terminalTask;
        }
        if (terminalTask) {
          refreshAiAnalysisData(true);
        }
      })
      .catch(() => {
        loadAiAnalysisTasks(true);
      });
  }

  function resetAiAnalysisDialog() {
    const logPullConfig = getTicketAutomationLogPullConfig(detail.value);
    const aiDefaults = buildTicketAiPreferenceDefaults(
      detail.value,
      resolveDefaultAiPromptTemplateCodes()
    );
    aiAnalysisTaskForm.value.versionId = resolveDefaultVersionId();
    aiAnalysisTaskForm.value.logPullRecordId = detail.value.latestLogPull?.id || undefined;
    aiAnalysisTaskForm.value.agentCode = aiDefaults.agentCode;
    aiAnalysisTaskForm.value.aiProviderCode = aiDefaults.aiProviderCode;
    aiAnalysisTaskForm.value.aiModelName = aiDefaults.aiModelName || '';
    loadAiAnalysisModelOptions(aiAnalysisTaskForm.value.aiProviderCode);
    if (!aiDefaults.hasManualAgentCode) {
      applyAiAnalysisProviderAgent(aiAnalysisTaskForm.value.aiProviderCode);
    }
    aiAnalysisTaskForm.value.executor = aiDefaults.executor || '';
    if (!aiDefaults.hasManualExecutor && !aiAnalysisTaskForm.value.executor) {
      applyAiAnalysisProviderExecutor(aiAnalysisTaskForm.value.aiProviderCode);
    }
    aiAnalysisTaskForm.value.forceRefresh = false;
    aiAnalysisTaskForm.value.aiResultFollowUp = 'follow';
    // MCP 自助取证开关默认继承自动化配置 aiMcpEnabled（与自动分析同口径），
    // 不再每次重置为关；用户弹窗内仍可手动改
    aiAnalysisTaskForm.value.mcpEnabled = Boolean(aiDefaults.aiMcpEnabled);
    aiAnalysisTaskForm.value.logAnalysisMode =
      logPullConfig.logAnalysisMode || logPullConfig.log_analysis_mode || 'hybrid';
    aiAnalysisTaskForm.value.logTimeMode = 'none';
    aiAnalysisTaskForm.value.logWindowMissingStrategy =
      detail.value.latestAiAnalysis?.analysisContext?.logWindowMissingStrategy || 'agent_extract';
    aiAnalysisTaskForm.value.logBeginTime = '';
    aiAnalysisTaskForm.value.logEndTime = '';
    aiAnalysisTaskForm.value.logPointTime = '';
    aiAnalysisTaskForm.value.rangeBeforeMinutes = 5;
    aiAnalysisTaskForm.value.rangeAfterMinutes = 10;
    aiAnalysisTaskForm.value.extraInstruction =
      logPullConfig.extraInstruction || logPullConfig.extra_instruction || '';
    aiAnalysisTaskForm.value.promptTemplateCodes = aiDefaults.promptTemplateCodes;
  }

  /**
   * 加载当前工单已成功下载的日志记录，供手动 AI 分析选择。
   * @returns {Promise<void>} 日志选项加载完成 Promise。
   */
  function loadAiAnalysisLogPullOptions() {
    if (!currentTicketId.value) {
      aiAnalysisLogPullOptions.value = [];
      return Promise.resolve();
    }
    aiAnalysisLogPullLoading.value = true;
    return listTicketLogPulls(currentTicketId.value, {
      pageNum: 1,
      pageSize: 100,
      status: 'success',
    })
      .then((response) => {
        const rows = response.rows || [];
        aiAnalysisLogPullOptions.value = rows;
        const selectedRecordId = aiAnalysisTaskForm.value.logPullRecordId;
        if (!rows.some((item) => item.id === selectedRecordId)) {
          aiAnalysisTaskForm.value.logPullRecordId = rows[0]?.id;
        }
      })
      .catch(() => {
        aiAnalysisLogPullOptions.value = [];
      })
      .finally(() => {
        aiAnalysisLogPullLoading.value = false;
      });
  }

  /**
   * 生成 AI 分析日志选择框的可读标签。
   * @param {object} record 日志拉取记录。
   * @returns {string} 日志选择标签。
   */
  function formatAiAnalysisLogPullOption(record) {
    const timeText = record.modifyTime || record.finishedAt || record.createTime || t('ticketMain.aiAnalysis.noTime');
    const locationText = [record.storeId, record.posNo ? `POS${record.posNo}` : '']
      .filter(Boolean)
      .join(' / ');
    return `#${record.id} · ${timeText}${locationText ? ` · ${locationText}` : ''}`;
  }

  function openAiAnalysisDialog() {
    if (!detail.value.projectId) {
      proxy.$modal.msgWarning(t('ticketMain.aiAnalysis.msgNoProjectForAnalysis'));
      return;
    }
    resetAiAnalysisDialog();
    // 核心默认值缺失（Provider/Agent 均为空）时自动展开高级设置，
    // 让用户感知默认值不完整并手动补齐，而不是无感知提交
    aiAdvancedOpen.value = aiAdvancedDefaultsMissing.value ? ['advanced'] : [];
    aiAnalysisOpen.value = true;
    loadAiAnalysisLogPullOptions();
  }

  function openAiTaskHistory() {
    aiTaskHistoryOpen.value = true;
    loadAiAnalysisTasks();
  }

  function openAiTaskDetail(row) {
    if (!row) {
      return;
    }
    selectedAiTask.value = row;
    aiTaskDetailOpen.value = true;
  }

  /**
   * 打开公用调用链明细弹窗（AiCallChainDialog 全局组件）。
   * 实现过程：直接携带任务的审计执行 ID 打开弹窗，本地展示调用链时间线，
   * 不再跳转审计页面（原跳转交互割裂且依赖 route.query 传递）。
   * :param row: AI 任务历史行（须含 auditExecutionId）
   */
  function openAiTaskCallChain(row) {
    const executionId = row?.auditExecutionId;
    if (!executionId) {
      proxy.$modal.msgWarning(t('ticketMain.aiAnalysis.msgNoAuditExecution'));
      return;
    }
    callChainExecutionId.value = String(executionId);
    callChainOpen.value = true;
  }

  function submitAiAnalysis() {
    proxy.$refs.aiAnalysisRef.validate((valid) => {
      if (!valid) return;
      if (
        aiAnalysisTaskForm.value.logTimeMode === 'range' &&
        (!aiAnalysisTaskForm.value.logBeginTime || !aiAnalysisTaskForm.value.logEndTime)
      ) {
        proxy.$modal.msgWarning(t('ticketMain.aiAnalysis.msgFillLogRange'));
        return;
      }
      if (
        aiAnalysisTaskForm.value.logTimeMode === 'point' &&
        !aiAnalysisTaskForm.value.logPointTime
      ) {
        proxy.$modal.msgWarning(t('ticketMain.aiAnalysis.msgSelectPointTime'));
        return;
      }
      if (
        aiAnalysisTaskForm.value.logTimeMode === 'point' &&
        Number(aiAnalysisTaskForm.value.rangeBeforeMinutes || 0) === 0 &&
        Number(aiAnalysisTaskForm.value.rangeAfterMinutes || 0) === 0
      ) {
        proxy.$modal.msgWarning(t('ticketMain.aiAnalysis.msgMinutesRequired'));
        return;
      }
      aiAnalysisSubmitting.value = true;
      const payload = {
        versionId: aiAnalysisTaskForm.value.versionId || undefined,
        logPullRecordId: aiAnalysisTaskForm.value.logPullRecordId || undefined,
        agentCode: aiAnalysisTaskForm.value.agentCode || undefined,
        aiProviderCode: aiAnalysisTaskForm.value.aiProviderCode || undefined,
        aiModelName: aiAnalysisTaskForm.value.aiModelName || undefined,
        executor: aiAnalysisTaskForm.value.executor || undefined,
        forceRefresh: aiAnalysisTaskForm.value.forceRefresh,
        logAnalysisMode: aiAnalysisTaskForm.value.logAnalysisMode || 'hybrid',
        extraInstruction: aiAnalysisTaskForm.value.extraInstruction || undefined,
        promptTemplateCodes: aiAnalysisTaskForm.value.promptTemplateCodes?.length
          ? aiAnalysisTaskForm.value.promptTemplateCodes
          : undefined,
        resume: shouldResumeAiAnalysis(),
        aiResultFollowUp: aiAnalysisTaskForm.value.aiResultFollowUp || 'follow',
        mcpEnabled: Boolean(aiAnalysisTaskForm.value.mcpEnabled),
      };
      if (aiAnalysisTaskForm.value.logTimeMode !== 'none') {
        payload.logWindowMissingStrategy =
          aiAnalysisTaskForm.value.logWindowMissingStrategy || 'agent_extract';
      }
      if (aiAnalysisTaskForm.value.logTimeMode === 'range') {
        payload.logBeginTime = aiAnalysisTaskForm.value.logBeginTime;
        payload.logEndTime = aiAnalysisTaskForm.value.logEndTime;
      }
      if (aiAnalysisTaskForm.value.logTimeMode === 'point') {
        payload.logPointTime = aiAnalysisTaskForm.value.logPointTime;
        payload.rangeBeforeMinutes = aiAnalysisTaskForm.value.rangeBeforeMinutes;
        payload.rangeAfterMinutes = aiAnalysisTaskForm.value.rangeAfterMinutes;
      }
      addTicketAiAnalysis(currentTicketId.value, payload)
        .then((response) => {
          showOutcomeMessage(response, t('ticketMain.aiAnalysis.msgTaskSubmitted'));
          aiAnalysisOpen.value = false;
          refreshAiAnalysisData(true);
          watchAiTaskSubmitResult(response);
        })
        .catch((error) => {
          proxy.$modal.msgError(extractReadableError(error, t('ticketMain.aiAnalysis.msgSubmitFailed')));
        })
        .finally(() => {
          aiAnalysisSubmitting.value = false;
        });
    });
  }

  function retryAiAnalysisTask(row) {
    if (!row?.taskId) {
      return;
    }
    proxy.$modal
      .confirm(t('ticketMain.aiAnalysis.confirmRetry', { taskId: row.taskId }))
      .then(() => {
        aiAnalysisRetryLoading.value = true;
        return retryTicketAiAnalysis(currentTicketId.value, row.taskId);
      })
      .then(async (response) => {
        await notifyAiTaskSubmitResult(response, t('ticketMain.aiAnalysis.msgTaskResubmitted'), true);
        return Promise.all([loadAiAnalysisTasks(true), refreshDetail(), emitChanged()]);
      })
      .catch((error) => {
        if (error !== 'cancel' && error !== 'close') {
          proxy.$modal.msgError(extractReadableError(error, t('ticketMain.aiAnalysis.msgRetryFailed')));
        }
      })
      .finally(() => {
        aiAnalysisRetryLoading.value = false;
      });
  }

  function canCancelAiTask(row) {
    return (
      Boolean(row?.taskId) &&
      ['created', 'running', 'pending_recovery'].includes(String(row.status || '').toLowerCase())
    );
  }

  function cancelAiAnalysisTask(row) {
    if (!row?.taskId) {
      return;
    }
    proxy.$modal
      .confirm(
        t('ticketMain.aiAnalysis.confirmCancel', { taskId: row.taskId })
      )
      .then(() => {
        aiAnalysisCancelLoading.value = true;
        return cancelTicketAiAnalysis(currentTicketId.value, row.taskId);
      })
      .then(async (response) => {
        const payload = response?.data || response || {};
        if (payload.is_success === false) {
          proxy.$modal.msgError(payload.message || t('ticketMain.aiAnalysis.msgCancelFailed'));
        } else {
          proxy.$modal.msgSuccess(payload.message || t('ticketMain.aiAnalysis.msgCanceled'));
        }
        return Promise.all([loadAiAnalysisTasks(true), refreshDetail(), emitChanged()]);
      })
      .catch((error) => {
        if (error !== 'cancel' && error !== 'close') {
          proxy.$modal.msgError(extractReadableError(error, t('ticketMain.aiAnalysis.msgCancelError')));
        }
      })
      .finally(() => {
        aiAnalysisCancelLoading.value = false;
      });
  }

  function openDetail(row) {
    const ticketId = Number(row?.ticketId || row?.ticket_id || row);
    if (!Number.isFinite(ticketId) || ticketId <= 0) {
      proxy.$modal.msgWarning(t('ticketMain.detail.msgInvalidTicketId'));
      return Promise.resolve();
    }
    stopAiTaskPolling();
    detailRequestGeneration += 1;
    const generation = detailRequestGeneration;
    currentTicketId.value = ticketId;
    resetDetailLoadingState();
    detailOpen.value = true;
    detailMainTab.value = 'overview';
    detailMoreInfoExpanded.value = false;
    aiTaskHistoryOpen.value = false;
    aiTaskDetailOpen.value = false;
    aiTaskList.value = [];
    aiTaskTotal.value = 0;
    selectedAiTask.value = null;
    aiRepoMappingList.value = [];
    aiRepoMappingTotal.value = 0;
    const detailRequest = refreshDetail();
    const similarRequest = loadSimilarTickets(ticketId, generation);
    return Promise.all([detailRequest, similarRequest]);
  }

  function handleTranslateDescription() {
    if (!detail.value.ticketId || descriptionTranslateLoading.value) {
      return;
    }
    if (!detailOriginalDescription.value) {
      proxy.$modal.msgWarning(t('ticketMain.descBlock.msgEmptyDescription'));
      return;
    }
    descriptionTranslateLoading.value = true;
    translateTicketDescription(detail.value.ticketId)
      .then((response) => {
        syncDetailBundle(response.data || detail.value);
        proxy.$modal.msgSuccess(response.msg || t('ticketMain.descBlock.msgTranslateSuccess'));
        emitChanged();
      })
      .finally(() => {
        descriptionTranslateLoading.value = false;
      });
  }

  function resetDetailDialog() {
    detailRequestGeneration += 1;
    currentTicketId.value = undefined;
    detailMainTab.value = 'overview';
    detailMoreInfoExpanded.value = false;
    detail.value = {};
    detailLoading.value = false;
    similarTickets.value = [];
    symptomTickets.value = [];
    caseTickets.value = [];
    similarLoading.value = false;
    similarError.value = '';
    similarStatus.value = 'idle';
    detailVersionOptions.value = [];
    aiTaskHistoryOpen.value = false;
    aiTaskDetailOpen.value = false;
    aiTaskList.value = [];
    aiTaskTotal.value = 0;
    aiTaskQuery.value = { pageNum: 1, pageSize: 10, status: undefined };
    aiAnalysisLogPullOptions.value = [];
    selectedAiTask.value = null;
    issueCreateBindOpen.value = false;
    issueCreateBindForm.value = {};
    aiAnalysisOpen.value = false;
    aiRepoMappingOpen.value = false;
    projectVendorMapOpen.value = false;
  }

  function formatJson(value) {
    return JSON.stringify(value, null, 2);
  }

  /**
   * 格式化 Token 数量，空值时返回占位符。
   * @param {number|string|null|undefined} value Token 数值。
   * @returns {string} 展示文本。
   */
  function formatTokenCount(value) {
    return Number.isFinite(Number(value)) ? String(Number(value)) : '-';
  }

  function getAiStatusTagType(value) {
    const status = String(value || '');
    if (status === 'success') return 'success';
    if (status === 'failed') return 'danger';
    if (status === 'running') return 'warning';
    if (status === 'pending_recovery') return 'warning';
    if (status === 'created') return 'info';
    return 'info';
  }

  function getAiStatusLabel(value) {
    const status = String(value || '');
    if (status === 'success') return t('ticketMain.aiAnalysis.statusSuccess');
    if (status === 'failed') return t('ticketMain.aiAnalysis.statusFailed');
    if (status === 'running') return t('ticketMain.aiAnalysis.statusRunning');
    if (status === 'pending_recovery') return t('ticketMain.aiAnalysis.statusPendingRecovery');
    if (status === 'created') return t('ticketMain.aiAnalysis.statusCreated');
    return status || '-';
  }

  // ref 来源徽标文案：与 Agent 回传 resolvedRefSource 对应（2026-12-03 一期回传）
  function resolvedRefSourceLabel(value) {
    const source = String(value || '');
    if (source === 'explicit') return t('ticketMain.aiAnalysis.refSourceExplicit');
    if (source === 'version_branch') return t('ticketMain.aiAnalysis.refSourceVersionBranch');
    if (source === 'version_tag') return t('ticketMain.aiAnalysis.refSourceVersionTag');
    if (source === 'default') return t('ticketMain.aiAnalysis.refSourceDefault');
    return '';
  }

  function formatSeconds(seconds) {
    if (!seconds) return '-';
    const hour = Math.floor(seconds / 3600);
    const minute = Math.floor((seconds % 3600) / 60);
    const second = seconds % 60;
    return t('ticketMain.aiAnalysis.durationFormat', { h: hour, m: minute, s: second });
  }

  /**
   * 关闭详情弹窗后清理组件内部状态，并通知父组件执行独立路由收尾。
   * @returns {void}
   */
  function handleDetailClosed() {
    stopAiTaskPolling();
    detailRequestGeneration += 1;
    resetDetailDialog();
    emit('closed');
  }

  watch(
    () => [props.open, props.ticketId],
    ([openValue, ticketId]) => {
      const resolvedTicketId = Number(ticketId);
      if (!openValue || !Number.isFinite(resolvedTicketId) || resolvedTicketId <= 0) {
        return;
      }
      if (resolvedTicketId === currentTicketId.value && detail.value.ticketId) {
        return;
      }
      openDetail({ ticketId: resolvedTicketId });
    },
    { immediate: true }
  );

  loadProjectOptions();
  loadProjectVendorMapOptions();
  loadProviderOptions();
  loadAnalysisPromptOptions();
  loadWorkflowConfig();
  // 根因分类/解决方式等统计枚举选项：详情页格式化与归因表单共用，未加载时显示原值 code
  loadStatClassificationOptions();
</script>
<template>
  <el-dialog
    v-model="detailOpen"
    fullscreen
    class="ticket-detail-dialog"
    append-to-body
    destroy-on-close
    :close-on-click-modal="false"
    @closed="handleDetailClosed"
  >
    <template #header>
      <div class="ticket-detail-dialog__header">
        <span class="ticket-detail-dialog__title">{{ detailTitle }}</span>
        <el-button link type="primary" @click="detailMoreInfoExpanded = !detailMoreInfoExpanded">
          {{ detailMoreInfoExpanded ? $t('ticketMain.detail.collapseMoreInfo') : $t('ticketMain.detail.expandMoreInfo') }}
        </el-button>
      </div>
    </template>
    <template v-if="detail.ticketId">
      <div class="ticket-detail-scroll">
        <el-descriptions :column="3" border>
          <el-descriptions-item :label="$t('ticketMain.detail.fieldTicketNo')">{{ detail.ticketNo }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.index.status')">
            <el-tag :type="getStatusTagType(detail.status)">
              {{ getOptionLabel(ticketStatusOptions, detail.status) }}
            </el-tag>
            <!-- SN 侧状态补偿展示：内部改状态后 SN 未变化时守卫保留内部状态，两侧可能不一致 -->
            <el-tooltip
              v-if="detail.externalStatusText"
              :content="externalStatusTooltip"
              placement="top"
            >
              <el-tag class="external-status-tag" size="small" type="info" effect="plain">
                SN: {{ detail.externalStatusText }}
              </el-tag>
            </el-tooltip>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.detail.fieldExternalLink')">
            <el-link
              v-if="resolveTicketDetailUrl(detail)"
              :href="resolveTicketDetailUrl(detail)"
              target="_blank"
              type="primary"
            >
              {{ $t('ticketMain.detail.openExternalDetail') }}
            </el-link>
            <span v-else>-</span>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.index.customerExternalStatus')">{{ detail.customerExternalStatus || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.index.resolutionBusinessTimeLeft')">{{ detail.resolutionBusinessTimeLeft === 0 ? 0 : detail.resolutionBusinessTimeLeft || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.detail.resolutionSlaFetchedAt')">{{ detail.resolutionSlaFetchedAt || '-' }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.index.firstLineAssignee')">{{
            detail.firstLineAssigneeName || '-'
          }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.detail.fieldCurrentAssignee')">{{
            detail.currentAssigneeName || '-'
          }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.detail.fieldInternalPriority')">{{
            detail.internalPriority || '-'
          }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.index.project')">{{
            detail.projectName || detail.merchantName || '-'
          }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.index.module')">{{
            detail.moduleName || '-'
          }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.detail.fieldTicketType')">{{
            formatIssueType(detail)
          }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.detail.fieldRootCauseCategory')">{{
            formatStatOption(rootCauseTypeOptions, detail.rootCauseType)
          }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.detail.fieldSubmitTime')">{{
            parseTime(detail.submitTime) || '-'
          }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.detail.fieldCreateTime')">{{
            parseTime(detail.createTime) || '-'
          }}</el-descriptions-item>
          <el-descriptions-item :label="$t('ticketMain.detail.fieldIssueActions')" :span="3">
            <!-- 已归因时展示问题标题链接，点击在新标签页打开问题实例详情（含相关工单列表） -->
            <div v-if="detail.issueId" class="issue-summary-inline issue-detail-link-row">
              <el-tag type="primary">{{ detail.issueNo || detail.issueId }}</el-tag>
              <el-link
                v-if="proxy.$auth.hasPermi('ticket:issue:query')"
                type="primary"
                :underline="false"
                @click="openIssueDetailDrawer"
              >
                {{ detail.issueTitle || detail.issueNo || $t('ticketMain.detail.openIssueDetail') }}
              </el-link>
              <span v-else>{{ detail.issueTitle || '-' }}</span>
            </div>
            <el-button
              v-if="!detail.issueId"
              link
              type="primary"
              @click="openIssueCreateBindDialog"
              v-hasPermi="['ticket:issue:add']"
            >
              {{ $t('ticketMain.detail.createBindIssue') }}
            </el-button>
            <el-button
              v-if="!detail.issueId"
              link
              type="primary"
              @click="openIssueBindExistingDialog"
              v-hasPermi="['ticket:issue:bind']"
            >
              {{ $t('ticketMain.detail.linkExistingIssue') }}
            </el-button>
            <el-button
              v-if="detail.issueId"
              link
              type="warning"
              @click="openIssueBindExistingDialog"
              v-hasPermi="['ticket:issue:bind']"
            >
              {{ $t('ticketMain.detail.changeIssue') }}
            </el-button>
            <el-button
              v-if="detail.issueId"
              link
              type="danger"
              @click="handleUnbindIssue"
              v-hasPermi="['ticket:issue:remove']"
            >
              {{ $t('ticketMain.detail.unbindAttribution') }}
            </el-button>
          </el-descriptions-item>
          <template v-if="detailMoreInfoExpanded">
            <el-descriptions-item :label="$t('ticketMain.detail.fieldFirstLineAssignee')">{{
              detail.firstLineAssigneeName || '-'
            }}</el-descriptions-item>
            <el-descriptions-item :label="$t('ticketMain.detail.fieldInternalOwner')">{{
              detail.internalOwnerName || '-'
            }}</el-descriptions-item>

            <el-descriptions-item :label="$t('ticketMain.detail.fieldProblemNature')">{{
              formatProblemFlag(detail.isProblem)
            }}</el-descriptions-item>
            <el-descriptions-item :label="$t('ticketMain.detail.fieldSolutionType')">{{
              formatStatOption(solutionTypeOptions, detail.solutionType)
            }}</el-descriptions-item>
            <el-descriptions-item :label="$t('ticketMain.detail.fieldCloseResult')">{{
              formatResolution(detail)
            }}</el-descriptions-item>
            <el-descriptions-item :label="$t('ticketMain.detail.fieldDetailedIssue')">{{
              formatProblemPattern(detail)
            }}</el-descriptions-item>
            <el-descriptions-item :label="$t('ticketMain.detail.fieldDetailedConfirm')">
              <el-tag v-if="detail.problemPatternVerified === true" type="success">{{ $t('ticketMain.detail.confirmed') }}</el-tag>
              <el-tag v-else-if="detail.problemPatternVerified === false" type="warning"
                >{{ $t('ticketMain.detail.pendingConfirm') }}</el-tag
              >
              <span v-else>-</span>
            </el-descriptions-item>
            <el-descriptions-item :label="$t('ticketMain.detail.fieldBoundIssue')">
              <template v-if="detail.issueId">
                <div class="issue-summary-inline">
                  <el-tag type="primary">{{ detail.issueNo || detail.issueId }}</el-tag>
                  <el-link
                    v-if="proxy.$auth.hasPermi('ticket:issue:query')"
                    type="primary"
                    :underline="false"
                    @click="openIssueDetailDrawer"
                  >
                    {{ detail.issueTitle || '-' }}
                  </el-link>
                  <span v-else>{{ detail.issueTitle || '-' }}</span>
                </div>
              </template>
              <span v-else>-</span>
            </el-descriptions-item>
            <el-descriptions-item :label="$t('ticketMain.detail.fieldAttributionConfirm')">
              <el-tag v-if="detail.issueId && detail.issueConfirmed" type="success">{{ $t('ticketMain.detail.confirmed') }}</el-tag>
              <el-tag v-else-if="detail.issueId" type="warning">{{ $t('ticketMain.detail.pendingConfirm') }}</el-tag>
              <span v-else>-</span>
            </el-descriptions-item>
            <el-descriptions-item :label="$t('ticketMain.detail.fieldRelationType')">{{
              formatIssueRelationType(detail.issueRelationType)
            }}</el-descriptions-item>
            <el-descriptions-item :label="$t('ticketMain.detail.fieldAffectedVersion')">{{
              detail.affectedVersion || '-'
            }}</el-descriptions-item>
            <el-descriptions-item :label="$t('ticketMain.detail.fieldLogPullStatus')">
              <el-tag
                v-if="detail.latestLogPull?.status"
                :type="getLogPullStatusTagType(detail.latestLogPull.status)"
              >
                {{
                  detail.latestLogPull.statusDesc ||
                  getOptionLabel(logPullStatusOptions, detail.latestLogPull.status)
                }}
              </el-tag>
              <span v-else>-</span>
            </el-descriptions-item>
            <el-descriptions-item :label="$t('ticketMain.detail.fieldSource')">{{
              getOptionLabel(sourceOptions, detail.source)
            }}</el-descriptions-item>
            <el-descriptions-item :label="$t('ticketMain.detail.fieldCustomerPriority')">{{
              detail.customerPriority || '-'
            }}</el-descriptions-item>

            <el-descriptions-item :label="$t('ticketMain.detail.fieldTotalDuration')">{{
              formatSeconds(detail.totalProcessSeconds)
            }}</el-descriptions-item>
            <el-descriptions-item :label="$t('ticketMain.detail.fieldRootCause')" :span="3">{{
              detail.rootCause || '-'
            }}</el-descriptions-item>
            <el-descriptions-item :label="$t('ticketMain.detail.fieldSolution')" :span="3">{{
              detail.solution || '-'
            }}</el-descriptions-item>
          </template>
        </el-descriptions>
        <TicketDescriptionBlock
          :key="detail.ticketId"
          class="ticket-detail-description-block"
          :original-description="detailOriginalDescription"
          :ai-translation="detailAiTranslation"
          :allow-translate="true"
          :translate-loading="descriptionTranslateLoading"
          @translate="handleTranslateDescription"
        />

        <el-tabs v-model="detailMainTab" class="detail-main-tabs">
          <el-tab-pane :label="$t('ticketMain.detail.tabOverview')" name="overview" lazy>
            <TicketDetailOverviewTab
              :ticket-id="currentTicketId"
              :active="detailMainTab === 'overview'"
              :detail="detail"
              :similar-tickets="similarTickets"
              :symptom-tickets="symptomTickets"
              :case-tickets="caseTickets"
              :similar-loading="similarLoading"
              :similar-error="similarError"
              :similar-status="similarStatus"
              :similarity-case="detail.similarityCase || null"
              :case-action-loading="caseActionLoading"
              :generate-reply-loading="suggestedReplyLoading"
              @run-ai="openAiAnalysisDialog"
              @refresh-ai="refreshAiAnalysisData"
              @open-ai-history="openAiTaskHistory"
              @open-ai-repo-mapping="openAiRepoMappingDialog"
              @open-project-vendor-map="openProjectVendorMapDialog"
              @changed="refreshDetailAndNotify"
              @case-action="handleCaseAction"
              @generate-reply="handleGenerateSuggestedReply"
            />
          </el-tab-pane>

          <el-tab-pane :label="$t('ticketMain.logPull.tabTitle')" name="logPull" lazy>
            <TicketDetailLogPullTab
              :ticket-id="currentTicketId"
              :active="detailMainTab === 'logPull'"
              :detail-open="props.open"
              :detail="detail"
              @changed="refreshDetailAndNotify"
            />
          </el-tab-pane>

          <el-tab-pane :label="$t('ticketMain.detail.tabAiAnalysis')" name="collab" lazy>
            <TicketDetailCollabTab
              :ticket-id="currentTicketId"
              :active="detailMainTab === 'collab'"
              :detail="detail"
              @changed="refreshDetailAndNotify"
              @open-ai-history="openAiTaskHistory"
            />
          </el-tab-pane>

          <el-tab-pane :label="$t('ticketMain.detail.tabComments')" name="comments" lazy>
            <TicketDetailCommentsTab
              :ticket-id="currentTicketId"
              :active="detailMainTab === 'comments'"
              :insert-text="pendingCommentInsertText"
              @changed="refreshDetailAndNotify"
              @inserted="handleCommentInsertDone"
            />
          </el-tab-pane>

          <el-tab-pane :label="$t('ticketMain.detail.tabHistory')" name="history" lazy>
            <TicketDetailHistoryTab
              :ticket-id="currentTicketId"
              :active="detailMainTab === 'history'"
              :detail-open="props.open"
              @changed="refreshDetailAndNotify"
            />
          </el-tab-pane>
        </el-tabs>
      </div>
    </template>
    <div v-else v-loading="detailLoading" class="ticket-detail-loading">
      <el-empty :description="$t('ticketMain.detail.loadingDetail')" />
    </div>
  </el-dialog>

  <el-dialog
    v-model="aiAnalysisOpen"
    :title="$t('ticketMain.aiAnalysis.dialogTitle')"
    width="620px"
    append-to-body
    destroy-on-close
    :close-on-click-modal="false"
    @closed="resetAiAnalysisDialog"
  >
    <el-form
      ref="aiAnalysisRef"
      class="ai-analysis-form"
      :model="aiAnalysisTaskForm"
      :rules="aiAnalysisRules"
      label-width="110px"
    >
      <!-- 外显区：版本与分析日志是业务语义字段，用户只需要关心这两项 -->
      <el-form-item :label="$t('ticketMain.aiAnalysis.fieldVersion')" prop="versionId">
        <el-select
          v-model="aiAnalysisTaskForm.versionId"
          :placeholder="$t('ticketMain.index.placeholderSelectVersion')"
          filterable
          clearable
          style="width: 100%"
        >
          <el-option
            v-for="item in detailVersionOptions"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>
        <HelpTip :width="440">
          <p>{{ $t('ticketMain.aiAnalysis.helpVersion') }}</p>
        </HelpTip>
      </el-form-item>
      <el-form-item :label="$t('ticketMain.aiAnalysis.fieldAnalysisLog')">
        <el-select
          v-model="aiAnalysisTaskForm.logPullRecordId"
          :loading="aiAnalysisLogPullLoading"
          :placeholder="$t('ticketMain.aiAnalysis.placeholderLatestLog')"
          clearable
          filterable
          style="width: 100%"
        >
          <el-option
            v-for="item in aiAnalysisLogPullOptions"
            :key="item.id"
            :label="formatAiAnalysisLogPullOption(item)"
            :value="item.id"
          />
        </el-select>
        <HelpTip :width="440">
          <p>{{ $t('ticketMain.aiAnalysis.helpAnalysisLog') }}</p>
        </HelpTip>
      </el-form-item>
      <!-- 高级设置折叠区：Agent/Provider/模型等技术配置默认收起，表单值已按默认链路填好，收起仅是视觉折叠 -->
      <el-collapse v-model="aiAdvancedOpen" class="ai-advanced-collapse">
        <el-collapse-item name="advanced">
          <template #title>
            <span class="ai-advanced-trigger">
              <el-icon class="ai-advanced-icon"><Setting /></el-icon>
              {{ $t('ticketMain.aiAnalysis.advancedSettings') }}
              <!-- 收起时展示当前将生效的核心默认值摘要，避免用户对"黑盒默认值"不安 -->
              <span v-if="!aiAdvancedOpen.length" class="ai-advanced-summary">{{ aiAdvancedSummary }}</span>
            </span>
          </template>
      <el-form-item :label="$t('ticketMain.aiAnalysis.fieldAgent')">
        <AgentSelect
          v-model="aiAnalysisTaskForm.agentCode"
          value-type="agentCode"
          :placeholder="$t('ticketMain.aiAnalysis.placeholderAgentOptional')"
          clearable
          @change="handleAiAnalysisAgentChange"
        />
      </el-form-item>
      <el-form-item :label="$t('ticketMain.aiAnalysis.fieldProvider')">
        <el-select
          v-model="aiAnalysisTaskForm.aiProviderCode"
          :placeholder="$t('ticketMain.aiAnalysis.placeholderProviderOptional')"
          filterable
          clearable
          style="width: 100%"
          @change="handleAiAnalysisProviderChange"
        >
          <el-option
            v-for="item in providerOptions"
            :key="item.providerCode"
            :label="`${item.providerName || item.providerCode} [${item.providerCode}] ${item.defaultModel ? `- ${item.defaultModel}` : ''}`"
            :value="item.providerCode"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketMain.aiAnalysis.fieldModel')">
        <el-select
          v-model="aiAnalysisTaskForm.aiModelName"
          :placeholder="$t('ticketMain.aiAnalysis.placeholderModelDefault')"
          filterable
          clearable
          style="width: 100%"
          :disabled="!aiAnalysisTaskForm.aiProviderCode"
          @change="handleAiAnalysisModelChange"
        >
          <el-option
            v-for="item in aiAnalysisModelOptions"
            :key="item.modelId"
            :label="item.displayName || item.modelId"
            :value="item.modelId"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketMain.aiAnalysis.fieldExecutor')">
        <el-select
          v-model="aiAnalysisTaskForm.executor"
          :placeholder="$t('ticketMain.aiAnalysis.placeholderExecutorDefault')"
          filterable
          clearable
          style="width: 100%"
          @change="handleAiAnalysisExecutorChange"
        >
          <el-option
            v-for="item in aiAnalysisExecutorOptions"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>
        <HelpTip :width="440">
          <p>{{ $t('ticketMain.aiAnalysis.helpExecutor') }}</p>
        </HelpTip>
      </el-form-item>
      <el-form-item :label="$t('ticketMain.aiAnalysis.fieldForceRefresh')">
        <el-switch v-model="aiAnalysisTaskForm.forceRefresh" />
        <HelpTip :width="480">
          <p>
            {{ $t('ticketMain.aiAnalysis.helpForceRefreshOn') }}
          </p>
          <p>{{ $t('ticketMain.aiAnalysis.helpForceRefreshOff') }}</p>
        </HelpTip>
      </el-form-item>
      <el-form-item :label="$t('ticketMain.aiAnalysis.fieldMcp')">
        <el-switch v-model="aiAnalysisTaskForm.mcpEnabled" />
        <HelpTip :width="480">
          <p>
            {{ $t('ticketMain.aiAnalysis.helpMcpOn') }}
          </p>
          <p>{{ $t('ticketMain.aiAnalysis.helpMcpOff') }}</p>
        </HelpTip>
      </el-form-item>
      <el-form-item :label="$t('ticketMain.aiAnalysis.fieldResultFollowUp')">
        <el-select
          v-model="aiAnalysisTaskForm.aiResultFollowUp"
          :placeholder="$t('ticketMain.aiAnalysis.placeholderResultFollowUp')"
          style="width: 100%"
        >
          <el-option :label="$t('ticketMain.aiAnalysis.followUpFollow')" value="follow" />
          <el-option :label="$t('ticketMain.aiAnalysis.followUpOn')" value="on" />
          <el-option :label="$t('ticketMain.aiAnalysis.followUpOff')" value="off" />
        </el-select>
        <HelpTip :width="440">
          <p>
            {{ $t('ticketMain.aiAnalysis.helpResultFollowUp') }}
          </p>
        </HelpTip>
      </el-form-item>
      <el-form-item :label="$t('ticketMain.aiAnalysis.fieldLogMode')">
        <el-select
          v-model="aiAnalysisTaskForm.logAnalysisMode"
          :placeholder="$t('ticketMain.aiAnalysis.placeholderLogMode')"
          style="width: 100%"
        >
          <el-option :label="$t('ticketMain.aiAnalysis.logModeDigest')" value="digest" />
          <el-option :label="$t('ticketMain.aiAnalysis.logModeFullDirectory')" value="full_directory" />
          <el-option :label="$t('ticketMain.aiAnalysis.logModeHybrid')" value="hybrid" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketMain.aiAnalysis.fieldLogTime')">
        <el-radio-group v-model="aiAnalysisTaskForm.logTimeMode">
          <el-radio-button label="none">{{ $t('ticketMain.aiAnalysis.logTimeNone') }}</el-radio-button>
          <el-radio-button label="range">{{ $t('ticketMain.aiAnalysis.logTimeRange') }}</el-radio-button>
          <el-radio-button label="point">{{ $t('ticketMain.aiAnalysis.logTimePoint') }}</el-radio-button>
        </el-radio-group>
      </el-form-item>
      <template v-if="aiAnalysisTaskForm.logTimeMode === 'range'">
        <el-form-item :label="$t('ticketMain.aiAnalysis.fieldBeginTime')">
          <el-date-picker
            v-model="aiAnalysisTaskForm.logBeginTime"
            type="datetime"
            value-format="YYYY-MM-DD HH:mm:ss"
            :placeholder="$t('ticketMain.aiAnalysis.placeholderBeginTime')"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item :label="$t('ticketMain.aiAnalysis.fieldEndTime')">
          <el-date-picker
            v-model="aiAnalysisTaskForm.logEndTime"
            type="datetime"
            value-format="YYYY-MM-DD HH:mm:ss"
            :placeholder="$t('ticketMain.aiAnalysis.placeholderEndTime')"
            style="width: 100%"
          />
        </el-form-item>
      </template>
      <template v-if="aiAnalysisTaskForm.logTimeMode === 'point'">
        <el-form-item :label="$t('ticketMain.aiAnalysis.fieldPointTime')">
          <el-date-picker
            v-model="aiAnalysisTaskForm.logPointTime"
            type="datetime"
            value-format="YYYY-MM-DD HH:mm:ss"
            :placeholder="$t('ticketMain.aiAnalysis.placeholderPointTime')"
            style="width: 100%"
          />
        </el-form-item>
        <el-form-item :label="$t('ticketMain.aiAnalysis.fieldRangeMinutes')">
          <div class="inline-inputs">
            <el-input-number v-model="aiAnalysisTaskForm.rangeBeforeMinutes" :min="0" :step="1" />
            <span class="inline-separator">{{ $t('ticketMain.aiAnalysis.beforeSuffix') }}</span>
            <el-input-number v-model="aiAnalysisTaskForm.rangeAfterMinutes" :min="0" :step="1" />
            <span class="inline-separator">{{ $t('ticketMain.aiAnalysis.afterSuffix') }}</span>
          </div>
        </el-form-item>
      </template>
      <el-form-item v-if="aiAnalysisTaskForm.logTimeMode !== 'none'" :label="$t('ticketMain.aiAnalysis.fieldMissingStrategy')">
        <el-select
          v-model="aiAnalysisTaskForm.logWindowMissingStrategy"
          :placeholder="$t('ticketMain.aiAnalysis.placeholderMissingStrategy')"
          style="width: 100%"
        >
          <el-option :label="$t('ticketMain.aiAnalysis.missingAgentExtract')" value="agent_extract" />
          <el-option :label="$t('ticketMain.aiAnalysis.missingServerExtract')" value="server_extract" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketMain.aiAnalysis.fieldExtraInstruction')">
        <el-input
          v-model="aiAnalysisTaskForm.extraInstruction"
          type="textarea"
          :rows="4"
          maxlength="2000"
          show-word-limit
          :placeholder="$t('ticketMain.aiAnalysis.placeholderExtraInstruction')"
        />
      </el-form-item>
      <el-form-item :label="$t('ticketMain.aiAnalysis.fieldPromptTemplates')">
        <el-select
          v-model="aiAnalysisTaskForm.promptTemplateCodes"
          :placeholder="$t('ticketMain.aiAnalysis.placeholderPromptTemplates')"
          multiple
          filterable
          clearable
          style="width: 100%"
          @change="handleAiAnalysisPromptTemplateChange"
        >
          <el-option
            v-for="item in analysisPromptOptions"
            :key="item.templateCode"
            :label="`${item.templateName || item.templateCode} [${item.templateCode}]`"
            :value="item.templateCode"
          />
        </el-select>
      </el-form-item>
      <el-collapse class="ai-prompt-layer-preview" accordion>
        <el-collapse-item name="prompt-layers">
          <template #title>
            <span class="ai-prompt-layer-trigger">
              {{ $t('ticketMain.aiAnalysis.viewPromptLayers') }}
              <span class="ai-prompt-layer-help" @click.stop>
                <HelpTip :width="440">
                  <p>{{ aiPromptHintTitle }}</p>
                  <p>{{ aiPromptHintDesc }}</p>
                </HelpTip>
              </span>
            </span>
          </template>
          <div v-for="item in aiPromptLayerItems" :key="item.key" class="ai-prompt-layer-item">
            <div class="ai-prompt-layer-title">
              <span>{{ item.label }}</span>
              <el-tag v-if="item.layer?.matched" type="success" size="small">{{ $t('ticketMain.aiAnalysis.layerLoaded') }}</el-tag>
              <el-tag v-else type="info" size="small">{{ $t('ticketMain.aiAnalysis.layerNotConfigured') }}</el-tag>
            </div>
            <div v-if="item.layer?.moduleCode" class="ai-prompt-layer-meta">
              {{ $t('ticketMain.aiAnalysis.moduleCodePrefix') }}{{ item.layer.moduleCode }}
            </div>
            <pre v-if="item.layer?.promptText" class="ai-prompt-layer-content">{{
              item.layer.promptText
            }}</pre>
            <div v-else class="ai-prompt-layer-meta">
              {{ item.layer?.reason || $t('ticketMain.aiAnalysis.noLayerReason') }}
            </div>
          </div>
        </el-collapse-item>
      </el-collapse>
        </el-collapse-item>
      </el-collapse>
    </el-form>
    <template #footer>
      <el-button @click="aiAnalysisOpen = false">{{ $t('ticketMain.common.cancel') }}</el-button>
      <el-button
        type="primary"
        :loading="aiAnalysisSubmitting"
        @click="submitAiAnalysis"
        v-hasPermi="['ticket:ai:analysis:run']"
      >
        {{ $t('ticketMain.aiAnalysis.submitAnalysis') }}
      </el-button>
    </template>
  </el-dialog>

  <el-dialog
    v-model="aiTaskHistoryOpen"
    :title="$t('ticketMain.aiAnalysis.historyDialogTitle')"
    width="min(1380px, 94vw)"
    append-to-body
    destroy-on-close
    :close-on-click-modal="false"
  >
    <div class="panel-header mb16">
      <div class="panel-inline">
        <span>{{ $t('ticketMain.aiAnalysis.taskList') }}</span>
        <el-tag v-if="aiTaskTotal">{{ $t('ticketMain.aiAnalysis.taskCount', { n: aiTaskTotal }) }}</el-tag>
      </div>
      <el-button link type="primary" @click="loadAiAnalysisTasks" :loading="aiTaskLoading"
        >{{ $t('ticketMain.common.refresh') }}</el-button
      >
    </div>
    <el-table v-loading="aiTaskLoading" :data="aiTaskList" row-key="taskId">
      <el-table-column :label="$t('ticketMain.index.submitTime')" prop="createTime" width="170">
        <template #default="scope">{{ parseTime(scope.row.createTime) }}</template>
      </el-table-column>
      <el-table-column :label="$t('ticketMain.index.status')" width="110" align="center">
        <template #default="scope">
          <el-tag :type="getAiStatusTagType(scope.row.status)">{{
            getAiStatusLabel(scope.row.status)
          }}</el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="$t('ticketMain.aiAnalysis.fieldVersion')" prop="versionKey" width="120" show-overflow-tooltip />
      <el-table-column :label="$t('ticketMain.aiAnalysis.colSubmitter')" prop="submittedByName" width="120" show-overflow-tooltip />
      <el-table-column :label="$t('ticketMain.aiAnalysis.colFinishTime')" prop="finishedAt" width="170">
        <template #default="scope">{{ parseTime(scope.row.finishedAt) }}</template>
      </el-table-column>
      <el-table-column :label="$t('ticketMain.aiAnalysis.colInputToken')" width="120" align="center">
        <template #default="scope">{{ formatTokenCount(scope.row.inputTokenCount) }}</template>
      </el-table-column>
      <el-table-column :label="$t('ticketMain.aiAnalysis.colOutputToken')" width="120" align="center">
        <template #default="scope">{{ formatTokenCount(scope.row.outputTokenCount) }}</template>
      </el-table-column>
      <el-table-column :label="$t('ticketMain.aiAnalysis.colTotalToken')" width="120" align="center">
        <template #default="scope">{{ formatTokenCount(scope.row.totalTokenCount) }}</template>
      </el-table-column>
      <el-table-column :label="$t('ticketMain.index.actions')" width="290" align="center" fixed="right">
        <template #default="scope">
          <el-button link type="primary" @click="openAiTaskDetail(scope.row)">{{ $t('ticketMain.aiAnalysis.viewRaw') }}</el-button>
          <el-button
            v-if="scope.row.auditExecutionId"
            link
            type="primary"
            @click="openAiTaskCallChain(scope.row)"
          >
            {{ $t('ticketMain.aiAnalysis.callChain') }}
          </el-button>
          <el-button
            v-if="canResendAiReply(scope.row)"
            link
            type="success"
            :loading="aiReplyResendLoading"
            @click="resendAiResultReply(scope.row)"
            v-hasPermi="['ticket:ai:analysis:run']"
          >
            {{ $t('ticketMain.aiAnalysis.resendReply') }}
          </el-button>
          <el-button
            v-if="canRetryAiTask(scope.row)"
            link
            type="warning"
            :loading="aiAnalysisRetryLoading"
            @click="retryAiAnalysisTask(scope.row)"
            v-hasPermi="['ticket:ai:analysis:run']"
          >
            {{ $t('ticketMain.common.retry') }}
          </el-button>
          <el-button
            v-if="canCancelAiTask(scope.row)"
            link
            type="danger"
            :loading="aiAnalysisCancelLoading"
            @click="cancelAiAnalysisTask(scope.row)"
            v-hasPermi="['ticket:ai:analysis:run']"
          >
            {{ $t('ticketMain.common.cancel') }}
          </el-button>
        </template>
      </el-table-column>
    </el-table>
    <pagination
      v-show="aiTaskTotal > 0"
      :total="aiTaskTotal"
      v-model:page="aiTaskQuery.pageNum"
      v-model:limit="aiTaskQuery.pageSize"
      @pagination="loadAiAnalysisTasks"
    />
    <template #footer>
      <el-button @click="aiTaskHistoryOpen = false">{{ $t('ticketMain.common.close') }}</el-button>
    </template>
  </el-dialog>

  <!-- 公用调用链明细弹窗：AI 任务历史操作列"调用链"按钮的本地展示入口 -->
  <AiCallChainDialog v-model="callChainOpen" :execution-id="callChainExecutionId" />

  <el-dialog
    v-model="aiTaskDetailOpen"
    :title="$t('ticketMain.aiAnalysis.detailDialogTitle')"
    width="980px"
    top="4vh"
    append-to-body
    destroy-on-close
    :close-on-click-modal="false"
  >
    <el-descriptions :column="2" border class="mb16">
      <el-descriptions-item :label="$t('ticketMain.aiAnalysis.fieldTaskId')">{{
        aiTaskDetailPayload.taskId || '-'
      }}</el-descriptions-item>
      <el-descriptions-item :label="$t('ticketMain.index.status')">
        <el-tag
          v-if="aiTaskDetailPayload.status"
          :type="getAiStatusTagType(aiTaskDetailPayload.status)"
        >
          {{ getAiStatusLabel(aiTaskDetailPayload.status) }}
        </el-tag>
        <span v-else>-</span>
      </el-descriptions-item>
      <el-descriptions-item :label="$t('ticketMain.aiAnalysis.fieldAuditId')">{{
        aiTaskDetailPayload.auditExecutionId || '-'
      }}</el-descriptions-item>
      <el-descriptions-item :label="$t('ticketMain.aiAnalysis.fieldVersion')">{{
        aiTaskDetailPayload.versionKey || '-'
      }}</el-descriptions-item>
      <el-descriptions-item :label="$t('ticketMain.aiAnalysis.fieldAgent')">{{
        aiTaskDetailPayload.agentCode || '-'
      }}</el-descriptions-item>
      <el-descriptions-item :label="$t('ticketMain.index.submitTime')">{{
        parseTime(aiTaskDetailPayload.createTime) || '-'
      }}</el-descriptions-item>
      <el-descriptions-item :label="$t('ticketMain.aiAnalysis.colFinishTime')">{{
        parseTime(aiTaskDetailPayload.finishedAt || aiTaskDetailPayload.updateTime) || '-'
      }}</el-descriptions-item>
      <el-descriptions-item :label="$t('ticketMain.aiAnalysis.colInputToken')">{{
        formatTokenCount(aiTaskDetailPayload.inputTokenCount)
      }}</el-descriptions-item>
      <el-descriptions-item :label="$t('ticketMain.aiAnalysis.colOutputToken')">{{
        formatTokenCount(aiTaskDetailPayload.outputTokenCount)
      }}</el-descriptions-item>
      <el-descriptions-item :label="$t('ticketMain.aiAnalysis.colTotalToken')">{{
        formatTokenCount(aiTaskDetailPayload.totalTokenCount)
      }}</el-descriptions-item>
      <el-descriptions-item :label="$t('ticketMain.aiAnalysis.fieldRepoUrl')" :span="2">{{
        aiTaskDetailPayload.repoUrl || '-'
      }}</el-descriptions-item>
      <el-descriptions-item :label="$t('ticketMain.aiAnalysis.fieldBranchTag')" :span="2">
        <template v-if="aiTaskDetailPayload.resolvedBranchName">
          <span>{{ aiTaskDetailPayload.resolvedBranchName }}</span>
          <el-tag
            v-if="aiTaskDetailPayload.resolvedRefType === 'tag'"
            size="small"
            type="warning"
            style="margin-left: 8px"
            >tag</el-tag
          >
          <el-tag
            v-if="resolvedRefSourceLabel(aiTaskDetailPayload.resolvedRefSource)"
            size="small"
            type="info"
            style="margin-left: 8px"
            >{{ resolvedRefSourceLabel(aiTaskDetailPayload.resolvedRefSource) }}</el-tag
          >
        </template>
        <span v-else-if="aiTaskDetailPayload.branchName">{{ aiTaskDetailPayload.branchName }}</span>
        <span v-else>-</span>
      </el-descriptions-item>
      <el-descriptions-item
        v-if="aiTaskDetailPayload.resolvedBranchName && aiTaskDetailPayload.branchName && aiTaskDetailPayload.resolvedBranchName !== aiTaskDetailPayload.branchName"
        :label="$t('ticketMain.aiAnalysis.fieldMappedBranch')"
        :span="2"
        >{{ aiTaskDetailPayload.branchName || $t('ticketMain.aiAnalysis.autoMatchPlaceholder') }}</el-descriptions-item
      >
    </el-descriptions>
    <el-alert
      v-if="aiTaskDetailPayload.errorMessage"
      type="error"
      show-icon
      :title="aiTaskDetailPayload.errorMessage"
      class="mb16"
    />
    <el-tabs class="task-detail-tabs">
      <el-tab-pane :label="$t('ticketMain.aiAnalysis.tabPrompt')">
        <pre class="json-block task-detail-block">{{ aiTaskDetailPayload.promptText || '-' }}</pre>
      </el-tab-pane>
      <el-tab-pane :label="$t('ticketMain.aiAnalysis.tabRawOutput')">
        <MarkdownView
          class="task-detail-markdown"
          :content="aiTaskDetailPayload.rawOutput || '-'"
        />
      </el-tab-pane>
      <el-tab-pane :label="$t('ticketMain.aiAnalysis.tabResult')">
        <!-- 结构化结果复用 AI 分析记录详情的概览组件（主结论平铺+长尾折叠）；
             任务弹窗顶部 descriptions/el-alert 已展示状态与失败原因，故关元信息行、不传 errorMessage；
             纯 JSON 视图保留在"原始JSON"页签 -->
        <div v-if="aiTaskDetailPayload.analysisResult" class="task-detail-result">
          <AiAnalysisResultOverview
            :show-meta="false"
            :attachments="{
              taskStatus: aiTaskDetailPayload.status || 'success',
              result: aiTaskDetailPayload.analysisResult,
            }"
          />
        </div>
        <pre v-else class="json-block task-detail-block">-</pre>
      </el-tab-pane>
      <el-tab-pane :label="$t('ticketMain.aiAnalysis.tabRawJson')">
        <pre class="json-block task-detail-block">{{
          aiTaskDetailPayload.analysisResult ? formatJson(aiTaskDetailPayload.analysisResult) : '-'
        }}</pre>
      </el-tab-pane>
      <el-tab-pane :label="$t('ticketMain.aiAnalysis.tabContext')">
        <pre class="json-block task-detail-block">{{
          aiTaskDetailPayload.analysisContext
            ? formatJson(aiTaskDetailPayload.analysisContext)
            : '-'
        }}</pre>
      </el-tab-pane>
    </el-tabs>
    <template #footer>
      <el-button @click="aiTaskDetailOpen = false">{{ $t('ticketMain.common.close') }}</el-button>
    </template>
  </el-dialog>

  <el-dialog
    v-model="aiRepoMappingOpen"
    :title="$t('ticketMain.aiAnalysis.repoMappingDialogTitle')"
    width="760px"
    append-to-body
    destroy-on-close
    :close-on-click-modal="false"
    @closed="resetAiRepoMappingForm"
  >
    <el-form
      ref="aiRepoMappingRef"
      :model="aiRepoMappingForm"
      :rules="aiRepoMappingRules"
      label-width="110px"
    >
      <el-row :gutter="16">
        <el-col :span="12">
          <el-form-item :label="$t('ticketMain.index.project')" prop="projectId">
            <el-select
              v-model="aiRepoMappingForm.projectId"
              :placeholder="$t('ticketMain.index.placeholderSelectProject')"
              filterable
              style="width: 100%"
              @change="handleAiRepoMappingProjectChange"
            >
              <el-option
                v-for="item in projectOptions"
                :key="item.projectId"
                :label="item.projectName"
                :value="item.projectId"
              />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="$t('ticketMain.aiAnalysis.fieldRelatedVersion')" prop="versionId">
            <el-select
              v-model="aiRepoMappingForm.versionId"
              :placeholder="$t('ticketMain.index.placeholderSelectVersion')"
              filterable
              style="width: 100%"
            >
              <el-option
                v-for="item in detailVersionOptions"
                :key="item.value"
                :label="item.label"
                :value="item.value"
              />
            </el-select>
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="$t('ticketMain.aiAnalysis.fieldRepoUrl')" prop="repoUrl">
            <el-input
              v-model="aiRepoMappingForm.repoUrl"
              placeholder="git@gitlab.xxx/project.git"
            />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="$t('ticketMain.aiAnalysis.fieldBranchName')" prop="branchName">
            <el-input v-model="aiRepoMappingForm.branchName" placeholder="release/2.1.3" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="$t('ticketMain.aiAnalysis.fieldLocalRepo')" prop="localRepoPath">
            <el-input
              v-model="aiRepoMappingForm.localRepoPath"
              :placeholder="$t('ticketMain.aiAnalysis.placeholderAgentLocal')"
            />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="$t('ticketMain.aiAnalysis.fieldWorkspaceRoot')">
            <el-input
              v-model="aiRepoMappingForm.workspaceRoot"
              :placeholder="$t('ticketMain.aiAnalysis.placeholderAgentLocal')"
            />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="$t('ticketMain.aiAnalysis.fieldWorkerCommand')">
            <el-input
              v-model="aiRepoMappingForm.workerCommand"
              :placeholder="$t('ticketMain.aiAnalysis.placeholderWorkerCommand')"
            />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="$t('ticketMain.aiAnalysis.fieldDefaultMapping')">
            <el-switch v-model="aiRepoMappingForm.isDefault" />
          </el-form-item>
        </el-col>
        <el-col :span="12">
          <el-form-item :label="$t('ticketMain.index.enabled')">
            <el-switch v-model="aiRepoMappingForm.enabled" />
          </el-form-item>
        </el-col>
        <el-col :span="24">
          <el-form-item :label="$t('ticketMain.index.remark')">
            <el-input v-model="aiRepoMappingForm.remark" type="textarea" :rows="3" />
          </el-form-item>
        </el-col>
      </el-row>
    </el-form>
    <template #footer>
      <el-button @click="aiRepoMappingOpen = false">{{ $t('ticketMain.common.cancel') }}</el-button>
      <el-button type="primary" :loading="aiRepoMappingSubmitting" @click="submitAiRepoMapping">
        {{ $t('ticketMain.common.save') }}
      </el-button>
    </template>
  </el-dialog>

  <el-dialog
    v-model="projectVendorMapOpen"
    :title="$t('ticketMain.detail.vendorMapDialogTitle')"
    width="520px"
    append-to-body
    destroy-on-close
    :close-on-click-modal="false"
    @closed="resetProjectVendorMapForm"
  >
    <div v-loading="projectVendorMapLoading">
      <el-form
        ref="projectVendorMapRef"
        :model="projectVendorMapForm"
        :rules="projectVendorMapRules"
        label-width="110px"
      >
        <el-form-item :label="$t('ticketMain.index.project')">
          <el-select
            v-model="projectVendorMapForm.projectId"
            :placeholder="$t('ticketMain.index.project')"
            filterable
            style="width: 100%"
            disabled
          >
            <el-option
              v-for="item in projectOptions"
              :key="item.projectId"
              :label="item.projectName"
              :value="item.projectId"
            />
          </el-select>
        </el-form-item>
        <el-form-item :label="$t('ticketMain.detail.fieldProjectName')">
          <el-input v-model="projectVendorMapForm.projectName" disabled />
        </el-form-item>
        <el-form-item :label="$t('ticketMain.detail.fieldVenderNo')" prop="venderNo">
          <el-input
            v-model="projectVendorMapForm.venderNo"
            :placeholder="$t('ticketMain.detail.placeholderVenderNo')"
            maxlength="30"
          />
        </el-form-item>
      </el-form>
    </div>
    <template #footer>
      <el-button @click="projectVendorMapOpen = false">{{ $t('ticketMain.common.cancel') }}</el-button>
      <el-button
        type="primary"
        :loading="projectVendorMapSubmitting"
        @click="submitProjectVendorMap"
        >{{ $t('ticketMain.common.save') }}</el-button
      >
    </template>
  </el-dialog>

  <el-dialog
    v-model="issueCreateBindOpen"
    :title="$t('ticketMain.overview.dialogCreateBindTitle')"
    width="720px"
    append-to-body
    destroy-on-close
  >
    <el-form :model="issueCreateBindForm" label-width="110px">
      <el-form-item :label="$t('ticketMain.overview.issueTitle')" required>
        <el-input v-model="issueCreateBindForm.title" maxlength="500" show-word-limit />
      </el-form-item>
      <el-form-item :label="$t('ticketMain.overview.issueSummary')">
        <el-input v-model="issueCreateBindForm.summary" type="textarea" :rows="4" />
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
          <el-form-item :label="$t('ticketMain.overview.issueSeverity')">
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
          <el-form-item :label="$t('ticketMain.detail.fieldRootCauseCategory')">
            <el-select v-model="issueCreateBindForm.rootCauseType" clearable style="width: 100%">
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
          <el-form-item :label="$t('ticketMain.overview.issueOwner')">{{ issueCreateBindForm.ownerName || '-' }}</el-form-item>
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

  <el-dialog
    v-model="issueBindExistingOpen"
    :title="detail.issueId ? $t('ticketMain.overview.dialogChangeIssueTitle') : $t('ticketMain.overview.dialogLinkIssueTitle')"
    width="720px"
    append-to-body
    destroy-on-close
  >
    <el-form :model="issueBindExistingForm" label-width="110px">
      <el-form-item :label="$t('ticketMain.issueDrawer.fieldIssue')" required>
        <el-select
          v-model="issueBindExistingForm.issueId"
          filterable
          remote
          reserve-keyword
          clearable
          :placeholder="$t('ticketMain.overview.placeholderSearchIssue')"
          :remote-method="searchIssuesForBind"
          :loading="issueBindExistingLoading"
          style="width: 100%"
          @focus="searchIssuesForBind('')"
        >
          <el-option
            v-for="item in issueOptions"
            :key="item.issueId"
            :label="formatIssueOption(item)"
            :value="item.issueId"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketMain.issueDrawer.fieldRelationType')">
        <el-select v-model="issueBindExistingForm.relationType" style="width: 100%">
          <el-option :label="$t('ticketMain.issueDrawer.relManual')" value="manual" />
          <el-option :label="$t('ticketMain.issueDrawer.relPrimary')" value="primary" />
          <el-option :label="$t('ticketMain.issueDrawer.relDuplicate')" value="duplicate" />
          <el-option :label="$t('ticketMain.issueDrawer.relRelated')" value="related" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketMain.detail.confirmed')">
        <el-switch v-model="issueBindExistingForm.confirmed" />
      </el-form-item>
      <el-form-item :label="$t('ticketMain.index.remark')">
        <el-input
          v-model="issueBindExistingForm.remark"
          type="textarea"
          :rows="3"
          maxlength="500"
        />
      </el-form-item>
    </el-form>
    <template #footer>
      <el-button @click="issueBindExistingOpen = false">{{ $t('ticketMain.common.cancel') }}</el-button>
      <el-button type="primary" :loading="issueActionLoading" @click="submitIssueBindExisting">
        {{ $t('ticketMain.overview.confirmLink') }}
      </el-button>
    </template>
  </el-dialog>

  <!-- 问题实例详情抽屉：从"问题实例操作/所属问题"标题链接就地打开，叠在工单详情弹窗之上 -->
  <TicketIssueDetailDrawer
    ref="issueDrawerRef"
    v-model="issueDrawerOpen"
    v-model:issue-id="currentIssueId"
    @changed="handleIssueDrawerChanged"
  />

  <!-- 建议回复弹窗：AI 生成草稿后可编辑，确认后插入评论编辑器人工发送 -->
  <SuggestedReplyDialog
    v-model="suggestedReplyVisible"
    v-model:reply-text="suggestedReplyText"
    :loading="suggestedReplyLoading"
    :references="suggestedReplyReferences"
    :model-name="suggestedReplyModelName"
    :error-message="suggestedReplyError"
    @insert="handleInsertSuggestedReply"
    @regenerate="handleGenerateSuggestedReply"
  />
</template>

<style scoped lang="scss">
  /* SN 侧状态小标签：紧挨内部状态标签展示，间距与左侧标签隔开 */
  .external-status-tag {
    margin-left: 8px;
  }

  :deep(.ticket-detail-dialog .el-dialog) {
    display: flex;
    flex-direction: column;
    height: 100vh;
    margin: 0;
  }

  :deep(.ticket-detail-dialog .el-dialog__header) {
    flex: 0 0 auto;
  }

  .ticket-detail-dialog__header {
    display: flex;
    align-items: center;
    gap: 12px;
    min-width: 0;
  }

  .ticket-detail-dialog__title {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-weight: 700;
  }

  :deep(.ticket-detail-dialog .el-dialog__body) {
    flex: 1 1 auto;
    min-height: 0;
    overflow: hidden;
    padding-top: 8px;
    padding-bottom: 12px;
  }

  .ticket-detail-scroll {
    height: 100%;
    overflow: auto;
    padding-right: 4px;
  }

  :deep(.detail-main-tabs) {
    height: auto;
  }

  .detail-main-tabs :deep(.el-tabs__header) {
    margin-bottom: 16px;
  }

  .mt16 {
    margin-top: 16px;
  }

  .mb16 {
    margin-bottom: 16px;
  }

  .mb12 {
    margin-bottom: 12px;
  }

  .mb8 {
    margin-bottom: 8px;
  }

  .ml12 {
    margin-left: 12px;
  }

  .mt12 {
    margin-top: 12px;
  }

  .mr8 {
    margin-right: 8px;
  }

  .import-result {
    margin-top: 16px;
  }

  .version-statistics-toolbar {
    display: flex;
    gap: 8px;
    align-items: center;
    margin-bottom: 12px;
  }

  .result-title {
    margin-bottom: 8px;
    color: #606266;
    font-weight: 600;
  }

  .json-block {
    padding: 10px;
    margin: 10px 0 0;
    overflow: auto;
    background: #f6f8fa;
    border-radius: 4px;
  }

  .issue-summary-inline {
    display: flex;
    align-items: center;
    gap: 8px;
    min-width: 0;
  }

  .issue-summary-inline span:last-child {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  /* 问题实例操作区的问题标题链接行：与按钮组留出间距，标题超长时省略 */
  .issue-detail-link-row {
    margin-bottom: 8px;
  }

  .issue-detail-link-row span:last-child {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .panel-header {
    display: flex;
    justify-content: start;
    gap: 12px;
  }

  .log-view-controls {
    flex-wrap: wrap;
    align-items: center;
  }

  /* 全屏日志查看弹窗的高度由 LogViewerDialog 内部的 flex 布局分配，
     不再覆盖 height: calc(100vh - 56px)：猜高会多出十几像素，弹窗右侧多出一条整列滚动条 */
  .ticket-page :deep(.ticket-log-viewer-dialog .el-dialog__body) {
    overflow: hidden;
  }

  .log-viewer-content {
    display: flex;
    flex-direction: column;
    height: 100%;
    min-height: 0;
  }

  .log-keyword-input {
    width: min(460px, 100%);
  }

  .log-highlight-input {
    width: min(360px, 100%);
  }

  .log-context-lines-input {
    width: 120px;
  }

  .log-highlight-summary-tag {
    max-width: min(280px, 32vw);
    min-width: 0;
  }

  .log-highlight-summary {
    display: inline-block;
    max-width: 100%;
    overflow: hidden;
    text-overflow: ellipsis;
    vertical-align: bottom;
    white-space: nowrap;
  }

  .log-view-time-picker {
    width: 220px;
  }

  .log-file-scope-select {
    width: min(360px, 100%);
  }

  .panel-inline {
    display: flex;
    align-items: center;
    gap: 8px;
    flex-wrap: nowrap;
  }

  .inline-inputs {
    display: flex;
    align-items: center;
    gap: 8px;
    width: 100%;
  }

  .inline-inputs :deep(.el-input-number) {
    flex: 1;
    min-width: 0;
  }

  .inline-separator {
    color: #606266;
    white-space: nowrap;
  }

  .log-view-panel {
    display: flex;
    flex: 0 0 auto;
    flex-direction: column;
    min-height: 0;
    padding: 10px;
    border: 1px solid #dcdfe6;
    border-radius: 6px;
    background: #ffffff;
  }

  .log-view-panel-header {
    align-items: center;
    flex-wrap: wrap;
    justify-content: space-between;
  }

  .log-view-panel-header > span {
    min-width: 180px;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }

  .log-view-panel-fullscreen {
    position: fixed;
    inset: 16px;
    z-index: 3000;
    display: flex;
    flex-direction: column;
    padding: 14px;
    overflow: hidden;
    box-shadow: 0 8px 24px rgb(0 0 0 / 18%);
  }

  .log-view-panel-fullscreen :deep(.el-table) {
    flex: 1;
  }

  .log-view-panel-fullscreen .log-content-block {
    flex: 1;
    max-height: none;
  }

  .log-view-panel-minimized {
    flex: 0 0 auto;
    padding-bottom: 6px;
  }

  .log-view-panel-fill {
    flex: 1 1 auto;
    min-height: 0;
  }

  .log-view-panel-fill :deep(.el-table) {
    flex: 1 1 auto;
    min-height: 0;
  }

  .log-view-panel-fill .log-content-block {
    flex: 1 1 auto;
    max-height: none;
  }

  .history-entry-tabs :deep(.el-tabs__header) {
    margin-bottom: 16px;
  }

  .task-detail-tabs :deep(.el-tabs__header) {
    margin-bottom: 12px;
  }

  .task-detail-block {
    max-height: 46vh;
  }

  .task-detail-markdown {
    max-height: 46vh;
    overflow-y: auto;
    padding: 4px 2px;
  }

  .task-detail-result {
    max-height: 46vh;
    overflow-y: auto;
    padding-right: 4px;
  }

  .time-range-inline {
    display: flex;
    flex-wrap: wrap;
    gap: 8px;
    align-items: center;
  }

  .log-filter-input {
    max-width: 360px;
  }

  .log-content-block {
    max-height: 52vh;
    padding: 12px;
    margin: 0;
    overflow: auto;
    white-space: pre;
    word-break: normal;
    background: #0f172a;
    color: #e2e8f0;
    border-radius: 6px;
    font-size: 12px;
    line-height: 1.55;
  }

  .log-content-wrap {
    white-space: pre-wrap;
    word-break: break-word;
  }

  .log-context-line {
    display: block;
  }

  .log-context-line-no {
    color: #94a3b8;
    user-select: none;
  }

  .log-context-line-content {
    white-space: inherit;
  }

  :global(::highlight(ticket-log-context-highlight)) {
    color: #111827;
    background: #fde047;
  }

  .log-context-highlight {
    padding: 0 1px;
    color: #111827;
    background: #fde047;
    border-radius: 2px;
  }

  .log-context-highlight-1 {
    background: #bfdbfe;
  }

  .log-context-highlight-2 {
    background: #bbf7d0;
  }

  .log-context-highlight-3 {
    background: #fecaca;
  }

  .log-context-highlight-4 {
    background: #ddd6fe;
  }

  .log-context-highlight-5 {
    background: #fed7aa;
  }

  .log-content-dialog {
    max-height: 60vh;
  }

  .log-pull-record-table :deep(.el-scrollbar__bar.is-horizontal) {
    height: 12px;
  }

  .log-pull-record-table :deep(.el-scrollbar__bar.is-horizontal .el-scrollbar__thumb) {
    min-width: 48px;
  }

  /* AI分析弹窗：问号提示与表单控件同行不换行 */
  .ai-analysis-form :deep(.el-form-item__content) {
    flex-wrap: nowrap;
  }

  /* 内容行内的全宽控件改为可收缩，给同行问号图标留出位置 */
  .ai-analysis-form :deep(.el-form-item__content) > .el-select,
  .ai-analysis-form :deep(.el-form-item__content) > .el-date-editor,
  .ai-analysis-form :deep(.el-form-item__content) > .el-input-number,
  .ai-analysis-form :deep(.el-form-item__content) > .el-switch {
    flex: 1;
    min-width: 0;
  }

  /* 日志时间三态按钮组保持内容宽度，不强制拉伸 */
  .ai-analysis-form :deep(.el-form-item__content) > .el-radio-group {
    flex: 0 0 auto;
  }

  /* 提示词层折叠区标题：问号与标题同行 */
  .ai-prompt-layer-trigger {
    display: inline-flex;
    align-items: center;
    gap: 4px;
    white-space: nowrap;
  }

  .ai-prompt-layer-help {
    display: inline-flex;
    align-items: center;
  }

  /* 折叠面板内部说明文字（原复用 form-item-tip 的裸类，改为本页自有类） */
  .ai-prompt-layer-meta {
    margin: 4px 0;
    font-size: 12px;
    line-height: 1.6;
    color: var(--el-text-color-secondary);
  }

  /* 高级设置折叠区：标题行内摘要与图标布局 */
  .ai-advanced-collapse {
    margin-bottom: 18px;
    border-top: 0;
  }

  .ai-advanced-collapse :deep(.el-collapse-item__header) {
    height: 34px;
  }

  .ai-advanced-trigger {
    display: inline-flex;
    align-items: center;
    gap: 6px;
    font-size: 13px;
    color: var(--el-text-color-regular);
  }

  .ai-advanced-icon {
    font-size: 14px;
    color: var(--el-text-color-secondary);
  }

  /* 收起时的默认值摘要：单行灰色小字，过长省略 */
  .ai-advanced-summary {
    margin-left: 10px;
    overflow: hidden;
    max-width: 360px;
    font-size: 12px;
    font-weight: 400;
    color: var(--el-text-color-secondary);
    text-overflow: ellipsis;
    white-space: nowrap;
  }
</style>
