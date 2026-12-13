<script setup name="TicketDetailCollabTab">
  import { computed, nextTick, onBeforeUnmount, ref, watch } from 'vue';
  import { getCurrentInstance } from 'vue';
  import { useI18n } from 'vue-i18n';
  import { Loading, Operation, Setting, VideoPause } from '@element-plus/icons-vue';
  import {
    addTicketMessage,
    addTicketSnapshot,
    cancelTicketAiAnalysis,
    extractTicketKnowledge,
    getTicketMessagesPage,
    getTicketSnapshotsPage,
    getTicketSummary,
    listTicketAiAnalysisTasks,
  } from '@/api/ticket/ticket';
  import { listTicketLogPulls } from '@/api/ticket/logPull';
  import {
    buildTicketAiPreferenceDefaults,
    saveTicketAiPreferencePatch,
  } from '../../hooks/useTicketAiPreference';
  import { useAiProviderModelOptions } from '../../hooks/useAiProviderModelOptions';
  import { useOptions } from '../../hooks/useOptions';
  import AgentSelect from '@/components/common/AgentSelect.vue';
  import AiAnalysisResultOverview from '@/components/common/AiAnalysisResultOverview.vue';
  import MarkdownView from '@/components/common/MarkdownView.vue';
  import HelpTip from '../HelpTip.vue';
  import { useIsMobile } from '../../hooks/useIsMobile';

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
    showAiHistory: {
      type: Boolean,
      default: true,
    },
    // 只读模式：隐藏追问发送、快照生成、知识库生成等写入口，仅保留记录查看
    readOnly: {
      type: Boolean,
      default: false,
    },
  });

  const emit = defineEmits(['changed', 'open-ai-history']);
  const { proxy } = getCurrentInstance();

  // 手机模式判定与弹窗属性切换：手机全屏 / PC 固定 720px（独立详情页不在 Layout 内，自判宽度）
  const { isMobile } = useIsMobile();
  const detailDialogAttrs = computed(() =>
    isMobile.value ? { fullscreen: true } : { width: '720px' }
  );

  const {
    providerOptions,
    analysisPromptOptions,
    detailVersionOptions,
    loadProviderOptions,
    loadAnalysisPromptOptions,
    loadDetailVersionOptions,
    resolveAiAnalysisProviderAgent,
    resolveDefaultAiPromptTemplateCodesFromDetail,
  } = useOptions();

  const detail = ref({});
  const loading = ref(false);
  const messageDataText = ref('');
  const messageForm = ref(createDefaultMessageForm());
  // 高级配置区域默认收起，展开后才能填写附件JSON。
  const advancedCollapse = ref([]);
  // AI 结果详情弹窗状态。
  const detailDialogVisible = ref(false);
  const detailDialogTitle = ref('');
  // 详情弹窗当前页签：overview=分析概览（结构化友好视图，默认）/ raw=原始JSON（排障保底）
  const detailDialogTab = ref('overview');
  // 当前查看详情的消息对象：概览页签消费其 attachments；无结构化结果时兜底展示正文
  const detailDialogItem = ref(null);
  // 原始JSON文本：attachments 序列化，或无附件时的正文兜底
  const detailDialogContent = ref('');
  const messageSubmitting = ref(false);
  const snapshotSaving = ref(false);
  const knowledgeGenerating = ref(false);
  const {
    modelOptions: messageModelOptions,
    loadModelOptions: loadMessageModelOptions,
  } = useAiProviderModelOptions();
  // 追问分析日志选项：当前工单已成功下载的日志拉取记录（与发起分析弹窗同源同口径）
  const messageLogPullOptions = ref([]);
  const messageLogPullLoading = ref(false);
  // AI 配置高级折叠状态：默认收起（Agent/Provider 等技术配置已按默认链路填好，收起仅是视觉折叠）
  const aiConfigAdvancedOpen = ref([]);
  const hasExternalDetail = computed(() =>
    Boolean(props.detail?.ticketId || props.detail?.ticket_id)
  );
  const resolvedTicketId = computed(() => {
    const ticketId = Number(props.ticketId || props.detail?.ticketId || props.detail?.ticket_id);
    return Number.isFinite(ticketId) && ticketId > 0 ? ticketId : undefined;
  });

  const ticketMessages = ref([]);
  const ticketSnapshots = ref([]);
  const latestSnapshot = computed(
    () => ticketSnapshots.value[0] || detail.value.latestSnapshot || null
  );
  const latestSnapshotSummary = computed(
    () => latestSnapshot.value?.summary || detail.value.rootCause || detail.value.description || ''
  );
  const messageItems = computed(() =>
    (ticketMessages.value || [])
      // 消息流只展示 AI 分析链路相关消息：用户提问、AI 分析结论、结论等；
      // 快照、同步导入、事件动作等系统类消息不在本区域重复展示。
      .filter(
        (item) =>
          (item.role === 'user' && item.messageType === 'question') ||
          (item.role === 'ai' && ['analysis', 'conclusion'].includes(item.messageType))
      )
      .map((item) => ({
        ...item,
        roleLabel: item.role || 'user',
        typeLabel: item.messageType || 'question',
        // AI 消息终态（服务端写入 attachments.taskStatus）：failed=分析失败 / canceled=已取消 / success=分析完成
        aiTaskStatus: String(item.attachments?.taskStatus || '').trim(),
      }))
  );

  /**
   * 解析 AI 消息的终态展示信息（tag 文案 + 类型）。
   * 终态由服务端写入消息 attachments.taskStatus；历史成功消息无该标记，按"分析完成"展示。
   * @param {object} item 消息对象。
   * @returns {{label: string, tagType: string}|null} 终态展示信息；非 AI 消息返回 null。
   */
  function resolveAiMessageStatus(item) {
    if (item.role !== 'ai') return null;
    const status = item.aiTaskStatus;
    if (status === 'failed') return { label: t('ticketMain.collab.aiStatusFailed'), tagType: 'danger' };
    if (status === 'canceled') return { label: t('ticketMain.collab.aiStatusCanceled'), tagType: 'info' };
    return { label: t('ticketMain.collab.aiStatusDone'), tagType: 'success' };
  }

  /**
   * 解析消息发起人展示名。
   * AI 消息：提交人名称为 system/空（自动化链路）时显示"自动分析"标识；否则"AI分析"。
   * 追问消息：显示真实发起人姓名，缺失时兜底"追问"。
   * @param {object} item 消息对象。
   * @returns {{name: string, isAuto: boolean}} 发起人展示信息。
   */
  function resolveMessageAuthor(item) {
    if (item.role === 'ai') {
      const owner = String(item.createdByName || '').trim();
      // 自动化链路任务无提交人，创建人为 system——展示"自动分析"标识
      const isAuto = !owner || owner.toLowerCase() === 'system';
      return { name: isAuto ? t('ticketMain.collab.autoAnalysis') : t('ticketMain.collab.aiAnalysis'), isAuto };
    }
    const name = String(item.createdByName || '').trim();
    return { name: name || t('ticketMain.collab.followUp'), isAuto: false };
  }

  // === 活跃AI任务状态跟踪 ===
  // AI 任务状态枚举与后端 TicketAiAnalysisStatus 对齐；终态集合用于判断轮询是否停止。
  const AI_TERMINAL_STATUSES = ['success', 'failed', 'canceled'];
  const AI_STATUS_META = {
    created: { label: t('ticketMain.collab.statusCreated'), tagType: 'info' },
    running: { label: t('ticketMain.collab.statusRunning'), tagType: 'warning' },
    pending_recovery: { label: t('ticketMain.collab.statusPendingRecovery'), tagType: 'warning' },
    success: { label: t('ticketMain.collab.statusSuccess'), tagType: 'success' },
    failed: { label: t('ticketMain.collab.statusFailed'), tagType: 'danger' },
    canceled: { label: t('ticketMain.collab.statusCanceled'), tagType: 'info' },
  };
  // 轮询间隔（毫秒）：仅存在活跃任务时轮询，终态即停
  const AI_TASK_POLL_INTERVAL = 3000;
  // 当前最新一条活跃任务（created/running/pending_recovery），无活跃任务时为 null
  const activeAiTask = ref(null);
  // 活跃任务同时可能有多条（线程池并发），占位卡只展开最新一条，其余折叠提示
  const activeAiTaskExtraCount = ref(0);
  let aiTaskPollTimer = null;
  // 轮询代次标记：切换工单/取消后旧定时器回调直接丢弃，防止串号
  let aiTaskPollGeneration = 0;
  // 取消请求进行中标记
  const cancelingAiTask = ref(false);

  /**
   * 解析任务状态的展示元信息（文案 + tag 类型）。
   * @param {string} status 任务状态编码。
   * @returns {{label: string, tagType: string}} 状态元信息。
   */
  function resolveAiStatusMeta(status) {
    return AI_STATUS_META[status] || { label: status || t('ticketMain.common.unknown'), tagType: 'info' };
  }

  /**
   * 判断任务是否处于活跃（非终态）状态。
   * @param {object} task 任务对象（驼峰字段）。
   * @returns {boolean} 是否活跃。
   */
  function isActiveAiTask(task) {
    const status = String(task?.status || '').trim();
    return Boolean(status) && !AI_TERMINAL_STATUSES.includes(status);
  }

  /**
   * 拉取最新任务列表并刷新活跃任务占位卡。
   * 只取第一页第一条活跃任务展示；全部终态时清空占位卡并停轮询。
   * @returns {Promise<void>} 加载完成 Promise。
   */
  function refreshActiveAiTask() {
    if (!resolvedTicketId.value) {
      activeAiTask.value = null;
      activeAiTaskExtraCount.value = 0;
      stopAiTaskPolling();
      return Promise.resolve();
    }
    const generation = aiTaskPollGeneration;
    return listTicketAiAnalysisTasks(resolvedTicketId.value, { pageNum: 1, pageSize: 20 })
      .then((response) => {
        // 代次不一致说明期间已切换工单，丢弃本次结果
        if (generation !== aiTaskPollGeneration) return;
        const rows = response?.rows || response?.data?.rows || response?.data?.items || [];
        const activeTasks = (rows || []).filter((task) => isActiveAiTask(task));
        activeAiTask.value = activeTasks[0] || null;
        activeAiTaskExtraCount.value = Math.max(activeTasks.length - 1, 0);
        if (activeAiTask.value) {
          startAiTaskPolling();
        } else {
          stopAiTaskPolling();
        }
      })
      .catch(() => {
        // 查询失败不打断页面，保留上一次占位卡状态
      });
  }

  /**
   * 启动活跃任务轮询（已有定时器则复用）。
   * @returns {void}
   */
  function startAiTaskPolling() {
    if (aiTaskPollTimer) return;
    aiTaskPollTimer = setInterval(() => {
      refreshActiveAiTask();
    }, AI_TASK_POLL_INTERVAL);
  }

  /**
   * 停止活跃任务轮询。
   * @returns {void}
   */
  function stopAiTaskPolling() {
    if (aiTaskPollTimer) {
      clearInterval(aiTaskPollTimer);
      aiTaskPollTimer = null;
    }
  }

  /**
   * 活跃任务到达终态后的统一处理：停轮询、刷新消息流和详情，
   * 让占位卡被真实分析记录取代。
   * @returns {void}
   */
  function handleActiveTaskFinished() {
    stopAiTaskPolling();
    refreshDetail();
    emit('changed');
  }

  /**
   * 从本页快速取消当前活跃分析任务（原任务历史弹窗同款接口，协作式取消）。
   * @returns {void}
   */
  function cancelActiveAiTask() {
    const task = activeAiTask.value;
    if (!task || cancelingAiTask.value) return;
    proxy.$modal
      .confirm(t('ticketMain.collab.confirmCancelAi'))
      .then(() => {
        cancelingAiTask.value = true;
        return cancelTicketAiAnalysis(resolvedTicketId.value, task.taskId).then(() => {
          proxy.$modal.msgSuccess(t('ticketMain.collab.msgAiStopped'));
          // 本地立即置为已取消展示，不等下一次轮询确认
          activeAiTask.value = { ...task, status: 'canceled', statusDesc: t('ticketMain.collab.canceledByUser') };
          stopAiTaskPolling();
          refreshDetail();
          emit('changed');
        });
      })
      .catch((error) => {
        if (error && error !== 'cancel' && error?.message) {
          proxy.$modal.msgError(error.message);
        }
      })
      .finally(() => {
        cancelingAiTask.value = false;
      });
  }

  // 轮询发现活跃任务消失（被其他页面终态处理）时主动刷新一次消息流。
  // 实现方式：watch activeAiTask，从有值变为 null 且非本地取消时刷新。
  const prevActiveTaskId = ref(null);
  // 占位行 DOM 引用：出现/更新时滚动到可见，保证用户看到"正在分析"状态
  const activeTaskRowRef = ref(null);
  watch(activeAiTask, (task) => {
    const prevId = prevActiveTaskId.value;
    prevActiveTaskId.value = task?.taskId || null;
    // 上一轮有活跃任务、这一轮消失：说明任务到达终态（轮询刷新所致），触发完成处理
    if (prevId && !task) {
      handleActiveTaskFinished();
      return;
    }
    // 新占位行出现时滚动到列表末尾，让用户看到分析进行中的状态
    if (task && !prevId) {
      nextTick(() => {
        activeTaskRowRef.value?.$el?.scrollIntoView?.({ behavior: 'smooth', block: 'nearest' })
          ?? activeTaskRowRef.value?.scrollIntoView?.({ behavior: 'smooth', block: 'nearest' });
      });
    }
  });

  /**
   * 创建协同消息默认表单。
   * @returns {object} 默认消息表单。
   */
  function createDefaultMessageForm() {
    return {
      role: 'user',
      messageType: 'question',
      content: '',
      // 提交消息默认触发AI追问分析（后端 runAi）。
      runAi: true,
      versionId: undefined,
      // 追问分析使用的日志拉取记录：默认取最新一次成功拉取（与发起分析弹窗同口径），无拉取记录时为 undefined
      logPullRecordId: undefined,
      agentCode: '',
      aiProviderCode: '',
      aiModelName: '',
      // 本次追问追加的提示词模板编码列表；与主分析弹窗同源（用户偏好/自动化配置）。
      // 未勾选时传空数组=明确不追加；后端仅在字段缺失（旧客户端）时兜底默认模板。
      promptTemplateCodes: [],
      // 本次分析结果是否同步回帖工单群话题：默认不同步（off），勾选后本次回帖（on）。
      // 与发起AI分析弹窗的三态下拉不同，此处只有"回帖/不回帖"两态，且默认不回帖，
      // 便于在同一话题内反复追问时不频繁向工单群发消息。
      syncResultToGroup: false,
      // MCP 自助取证开关：默认 undefined=沿用上轮快照（后端继承口径），用户显式
      // 开/关后按三态提交（true/false/undefined），满足"默认继承但用户可修改"。
      mcpEnabled: undefined,
    };
  }

  /**
   * 使用当前详情和用户偏好重置协同消息表单。
   * @returns {void}
   */
  function resetMessageForm() {
    const aiDefaults = buildTicketAiPreferenceDefaults(
      detail.value,
      resolveDefaultAiPromptTemplateCodesFromDetail(detail.value)
    );
    messageForm.value = {
      ...createDefaultMessageForm(),
      versionId: resolveDefaultMessageId(),
      agentCode: aiDefaults.agentCode,
      aiProviderCode: aiDefaults.aiProviderCode,
      aiModelName: aiDefaults.aiModelName || '',
      promptTemplateCodes: Array.isArray(aiDefaults.promptTemplateCodes)
        ? aiDefaults.promptTemplateCodes
        : [],
      // MCP 开关重置回"沿用上轮"（undefined）：继承由后端按上轮任务快照解析
      mcpEnabled: undefined,
      // 日志记录默认取最新一次成功拉取（选项已先于本方法加载），无记录时 undefined
      logPullRecordId: messageLogPullOptions.value[0]?.id,
    };
    loadMessageModelOptions(messageForm.value.aiProviderCode);
    if (!aiDefaults.hasManualAgentCode) {
      applyMessageProviderAgent(messageForm.value.aiProviderCode);
    }
    messageDataText.value = '';
  }

  /**
   * 解析协同消息的默认版本号。
   * 优先使用工单自身版本号，其次使用当前项目已加载的第一个版本选项。
   * @returns {string} 默认版本号。
   */
  function resolveDefaultMessageId() {
    return detail.value.affectedVersionId || detailVersionOptions.value[0]?.value || undefined;
  }

  /**
   * 加载当前工单已成功下载的日志记录，供追问分析选择。
   * 实现过程：与发起分析弹窗同口径（仅成功状态、最新优先），加载后把表单默认值
   * 指向最新一条成功记录；工单从未拉取过日志时保持 undefined（后端兜底最新成功日志）。
   * @returns {Promise<void>} 日志选项加载完成 Promise。
   */
  function loadMessageLogPullOptions() {
    if (!resolvedTicketId.value) {
      messageLogPullOptions.value = [];
      return Promise.resolve();
    }
    messageLogPullLoading.value = true;
    return listTicketLogPulls(resolvedTicketId.value, {
      pageNum: 1,
      pageSize: 100,
      status: 'success',
    })
      .then((response) => {
        const rows = response.rows || [];
        messageLogPullOptions.value = rows;
        const selectedRecordId = messageForm.value.logPullRecordId;
        // 当前选中值不在选项内（工单切换或记录被清理）时回退到最新一条
        if (!rows.some((item) => item.id === selectedRecordId)) {
          messageForm.value.logPullRecordId = rows[0]?.id;
        }
      })
      .catch(() => {
        messageLogPullOptions.value = [];
      })
      .finally(() => {
        messageLogPullLoading.value = false;
      });
  }

  /**
   * 生成协同消息日志选择框的可读标签（与发起分析弹窗同格式）。
   * @param {object} record 日志拉取记录。
   * @returns {string} 日志选择标签。
   */
  function formatMessageLogPullOption(record) {
    const timeText = record.modifyTime || record.finishedAt || record.createTime || t('ticketMain.aiAnalysis.noTime');
    const locationText = [record.storeId, record.posNo ? `POS${record.posNo}` : '']
      .filter(Boolean)
      .join(' / ');
    return `#${record.id} · ${timeText}${locationText ? ` · ${locationText}` : ''}`;
  }

  /**
   * 先加载当前项目的版本选项与日志选项，再重置协同消息表单。
   * @returns {Promise<void>} 加载和重置完成 Promise。
   */
  function reloadDetailVersionsAndResetMessageForm() {
    return Promise.all([
      loadDetailVersionOptions(detail.value.projectId).catch(() => {
        detailVersionOptions.value = [];
      }),
      loadMessageLogPullOptions(),
    ]).then(() => {
      resetMessageForm();
    });
  }

  /**
   * 根据 Provider 绑定关系回填协同消息 Agent。
   * @param {string} providerCode Provider 编码。
   * @returns {void}
   */
  function applyMessageProviderAgent(providerCode) {
    const providerAgentCode = resolveAiAnalysisProviderAgent(providerCode);
    if (providerAgentCode) {
      messageForm.value.agentCode = providerAgentCode;
    }
  }

  /**
   * 记录用户手动选择的 Agent。
   * @param {string} agentCode Agent 编码。
   * @returns {void}
   */
  function handleMessageAgentChange(agentCode) {
    saveTicketAiPreferencePatch({ agentCode });
  }

  /**
   * 处理 Provider 变更并保存偏好。
   * @param {string} providerCode Provider 编码。
   * @returns {void}
   */
  function handleMessageProviderChange(providerCode) {
    applyMessageProviderAgent(providerCode);
    saveTicketAiPreferencePatch({
      aiProviderCode: providerCode,
      aiModelName: '',
      agentCode: messageForm.value.agentCode,
    });
    // Provider切换后清理旧模型，再加载新Provider的启用模型。
    messageForm.value.aiModelName = '';
    loadMessageModelOptions(providerCode);
  }

  function handleMessageModelChange(aiModelName) {
    saveTicketAiPreferencePatch({ aiModelName });
  }

  /**
   * 记录追问追加提示词模板选择，与主分析弹窗共享同一份用户偏好。
   * @param {string[]} promptTemplateCodes 模板编码列表（可为空数组=不追加）。
   * @returns {void}
   */
  function handleMessagePromptTemplateChange(promptTemplateCodes) {
    saveTicketAiPreferencePatch({ promptTemplateCodes: promptTemplateCodes || [] });
  }

  // AI分析记录只拉取 AI 链路消息类型：后端按类型过滤后 limit 窗口全部留给链路消息，
  // 不再被 external_comment 飞书镜像等系统消息挤占（此前 20 条窗口会把早期追问/结果挤出可见范围）
  const AI_MESSAGE_TYPES = 'question,analysis,conclusion';
  const MESSAGE_PAGE_SIZE = 20;
  // 是否还有更早的链路消息（接口 hasMore），加载更多按钮显隐
  const messagesHasMore = ref(false);
  // 加载更早记录中标记
  const loadingEarlier = ref(false);

  /**
   * 构造消息分页查询参数（类型过滤 + 可选游标）。
   * @param {string|number} [beforeId] 向前翻页游标（上一页最早一条消息ID）
   * @returns {object} 查询参数
   */
  function buildMessageQuery(beforeId) {
    const params = { limit: MESSAGE_PAGE_SIZE, messageTypes: AI_MESSAGE_TYPES };
    if (beforeId) params.beforeId = String(beforeId);
    return params;
  }

  /**
   * 刷新协同 tab 需要的详情数据。
   * @returns {Promise<void>} 加载完成 Promise。
   */
  function refreshDetail() {
    if (hasExternalDetail.value) {
      detail.value = props.detail || {};
      // 活跃任务状态独立于消息流，每次刷新都同步一次
      refreshActiveAiTask();
      return Promise.all([
        getTicketMessagesPage(resolvedTicketId.value, buildMessageQuery()),
        getTicketSnapshotsPage(resolvedTicketId.value, { limit: 10 }),
      ]).then(([messagesResponse, snapshotsResponse]) => {
        ticketMessages.value = messagesResponse?.data?.items || [];
        messagesHasMore.value = Boolean(messagesResponse?.data?.hasMore);
        ticketSnapshots.value = snapshotsResponse?.data?.items || [];
        return reloadDetailVersionsAndResetMessageForm();
      });
    }
    if (!resolvedTicketId.value) return Promise.resolve();
    loading.value = true;
    refreshActiveAiTask();
    return getTicketSummary(resolvedTicketId.value)
      .then((response) => {
        detail.value = response.data || {};
        return reloadDetailVersionsAndResetMessageForm();
      })
      .finally(() => {
        loading.value = false;
      });
  }

  /**
   * 加载更早的 AI 链路消息（beforeId 游标向前翻页，结果追加到现有列表头部）。
   * @returns {Promise<void>} 加载完成 Promise。
   */
  function loadEarlierMessages() {
    if (loadingEarlier.value || !resolvedTicketId.value || !messagesHasMore.value) return Promise.resolve();
    const earliest = ticketMessages.value?.[0];
    if (!earliest?.id) {
      messagesHasMore.value = false;
      return Promise.resolve();
    }
    loadingEarlier.value = true;
    return getTicketMessagesPage(resolvedTicketId.value, buildMessageQuery(earliest.id))
      .then((response) => {
        const items = response?.data?.items || [];
        messagesHasMore.value = Boolean(response?.data?.hasMore);
        if (items.length) {
          // 已有列表按时间正序（旧→新），更早的一批插入头部
          ticketMessages.value = [...items, ...ticketMessages.value];
        }
      })
      .catch(() => {
        proxy.$modal.msgWarning(t('ticketMain.collab.msgLoadEarlierFailed'));
      })
      .finally(() => {
        loadingEarlier.value = false;
      });
  }

  /**
   * 数据变更后刷新协同 tab，外部已提供详情时交给详情父组件刷新。
   * @returns {Promise<void>} 刷新完成 Promise。
   */
  function refreshAfterChanged() {
    // external 宿主场景下也必须先本地刷新：refreshDetail 的 external 分支会重新拉取
    // 消息流+快照并重置表单，若只 emit('changed')，父组件仅刷详情 prop 不刷消息，
    // 会导致新提交的追问不进会话列表（需重进页面才显示）
    return refreshDetail().then(() => {
      emit('changed');
    });
  }

  /**
   * 格式化 JSON 展示内容。
   * @param {unknown} value 待格式化对象。
   * @returns {string} 缩进后的 JSON 字符串。
   */
  function formatJson(value) {
    return JSON.stringify(value, null, 2);
  }

  /**
   * 打开消息详情弹窗：默认展示结构化"分析概览"页签，原始JSON保留为第二页签兜底。
   * @param {object} item 消息对象。
   * @returns {void}
   */
  function openMessageDetail(item) {
    detailDialogTitle.value = `${t('ticketMain.collab.messageDetail')} · ${item.roleLabel} · ${item.typeLabel}`;
    detailDialogItem.value = item;
    detailDialogContent.value = item.attachments ? formatJson(item.attachments) : item.content || '-';
    // 每次打开都回到概览页签，保持入口行为一致
    detailDialogTab.value = 'overview';
    detailDialogVisible.value = true;
  }

  /**
   * 解析协同消息附件 JSON。
   * @returns {object|undefined|null} 合法附件对象、空值或错误标记。
   */
  function parseMessageAttachments() {
    if (!messageDataText.value) return undefined;
    try {
      return JSON.parse(messageDataText.value);
    } catch (error) {
      proxy.$modal.msgError(t('ticketMain.collab.msgInvalidAttachmentsJson'));
      return null;
    }
  }

  /**
   * 提交协同消息，可按表单设置触发 AI 追问。
   * @returns {void}
   */
  function submitMessage() {
    if (messageSubmitting.value) return;
    if (!resolvedTicketId.value) {
      proxy.$modal.msgWarning(t('ticketMain.collab.msgInvalidTicketForMessage'));
      return;
    }
    const content = String(messageForm.value.content || '').trim();
    if (!content) {
      proxy.$modal.msgWarning(t('ticketMain.collab.msgContentRequired'));
      return;
    }
    messageForm.value.versionId = detail.value.affectedVersionId || messageForm.value.versionId;
    const attachments = parseMessageAttachments();
    if (attachments === null) return;
    saveTicketAiPreferencePatch({ aiModelName: messageForm.value.aiModelName || '' });
    messageSubmitting.value = true;
    // MCP 开关三态透传：undefined=沿用上轮（不传字段，后端按上轮快照继承）；
    // true/false=用户显式选择，后端按显式值执行
    const mcpEnabledPayload = messageForm.value.mcpEnabled === undefined
      ? {}
      : { mcpEnabled: messageForm.value.mcpEnabled };
    addTicketMessage(resolvedTicketId.value, {
      // logPullRecordId 随表单展开透传：有值=指定日志，undefined=后端兜底最新成功日志
      ...messageForm.value,
      ...mcpEnabledPayload,
      role: 'user',
      messageType: 'question',
      runAi: true,
      content,
      attachments,
      // 勾选"同步工单群"=本次回帖(on)；默认不勾=本次不回帖(off)，避免反复追问时频繁向工单群发消息
      aiResultFollowUp: messageForm.value.syncResultToGroup ? 'on' : 'off',
    }).then((response) => {
      const payload = response.data || response || {};
      const aiResult = payload.result || {};
      if (!aiResult.aiSuccess) {
        proxy.$modal.msgWarning(
          aiResult.aiMessage || payload.message || t('ticketMain.collab.msgSavedButAiNotStarted')
        );
      } else {
        proxy.$modal.msgSuccess(payload.message || t('ticketMain.collab.msgSentAiStarted'));
      }
      resetMessageForm();
      refreshAfterChanged();
      // 提交成功触发AI追问后立即同步活跃任务，占位卡与按钮马上进入"停止分析"形态
      if (aiResult.aiSuccess) {
        refreshActiveAiTask();
      }
    }).finally(() => {
      messageSubmitting.value = false;
    });
  }

  /**
   * 基于当前详情生成快照。
   * @returns {Promise<void>} 保存完成 Promise。
   */
  function saveSnapshotFromCurrentState() {
    if (snapshotSaving.value) return Promise.resolve();
    if (!resolvedTicketId.value) {
      proxy.$modal.msgWarning(t('ticketMain.collab.msgInvalidTicketForSnapshot'));
      return Promise.resolve();
    }
    snapshotSaving.value = true;
    return addTicketSnapshot(resolvedTicketId.value, {
      summary: latestSnapshotSummary.value || detail.value.description || '',
      rootCause: detail.value.rootCause || '',
      solution: detail.value.solution || '',
      prevention: latestSnapshot.value?.prevention || '',
      risk: latestSnapshot.value?.risk || '',
      owner: detail.value.currentAssigneeName || '',
      sourceType: 'manual',
      structuredData: {
        ticketId: detail.value.ticketId,
        rootCause: detail.value.rootCause,
        solution: detail.value.solution,
      },
    }).then(() => {
      proxy.$modal.msgSuccess(t('ticketMain.collab.msgSnapshotSaved'));
      refreshAfterChanged();
    }).finally(() => {
      snapshotSaving.value = false;
    });
  }

  /**
   * 从当前工单提炼知识库案例。
   * @returns {void}
   */
  function generateKnowledgeFromTicket() {
    if (knowledgeGenerating.value) return;
    if (!resolvedTicketId.value) {
      proxy.$modal.msgWarning(t('ticketMain.collab.msgInvalidTicketForKnowledge'));
      return;
    }
    knowledgeGenerating.value = true;
    extractTicketKnowledge(resolvedTicketId.value).then(() => {
      proxy.$modal.msgSuccess(t('ticketMain.collab.msgKnowledgeGenerated'));
      refreshAfterChanged();
    }).finally(() => {
      knowledgeGenerating.value = false;
    });
  }

  watch(
    () => props.detail,
    () => {
      if (hasExternalDetail.value) {
        detail.value = props.detail || {};
        reloadDetailVersionsAndResetMessageForm();
      }
    },
    { immediate: true, deep: true }
  );

  watch(
    resolvedTicketId,
    () => {
      // 切换工单：终止旧工单的在途轮询回调，清空活跃任务占位卡
      aiTaskPollGeneration += 1;
      stopAiTaskPolling();
      activeAiTask.value = null;
      activeAiTaskExtraCount.value = 0;
      detail.value = hasExternalDetail.value ? props.detail || {} : {};
      if (props.active) {
        refreshDetail();
      } else {
        reloadDetailVersionsAndResetMessageForm();
      }
    },
    { immediate: true }
  );

  watch(
    () => props.active,
    (active) => {
      if (active) {
        refreshDetail();
      } else {
        // 切走 tab 时停止轮询，避免后台空转；回到 tab 时 refreshDetail 会重建
        stopAiTaskPolling();
      }
    }
  );

  // 组件卸载时清理轮询定时器
  onBeforeUnmount(() => {
    aiTaskPollGeneration += 1;
    stopAiTaskPolling();
  });

  loadProviderOptions();
  loadAnalysisPromptOptions();
</script>

<template>
  <div v-loading="loading" class="ai-analysis-tab">
    <section class="ai-records-panel">
      <div class="ai-section-heading">
        <div>
          <div class="ai-section-title">{{ $t('ticketMain.collab.recordsTitle') }}</div>
          <div class="ai-section-caption">{{ $t('ticketMain.collab.recordsCaption') }}</div>
        </div>
      </div>

      <el-card shadow="never" class="ai-records-card">
        <!-- 消息流内嵌活跃任务占位行：紧跟最新追问之后，任务终态（含失败/取消）后被真实结果消息替换 -->
        <el-empty v-if="!messageItems.length && !activeAiTask" :description="$t('ticketMain.collab.noRecords')" />
        <div v-else class="ai-record-list">
          <!-- 加载更早记录：hasMore 时显示，beforeId 游标向前翻页 -->
          <div v-if="messagesHasMore" class="ai-record-load-more">
            <el-button link type="primary" size="small" :loading="loadingEarlier" @click="loadEarlierMessages">
              {{ $t('ticketMain.collab.loadEarlier') }}
            </el-button>
          </div>
          <article
            v-for="item in messageItems"
            :key="item.id"
            :class="['ai-record', item.role === 'ai' ? 'ai-record--assistant' : 'ai-record--user']"
          >
            <div class="record-head">
              <!-- 追问显示真实发起人；AI 消息区分人工发起与自动化（自动分析标识） -->
              <span class="record-author">{{ resolveMessageAuthor(item).name }}</span>
              <el-tag v-if="resolveMessageAuthor(item).isAuto" size="small" type="info" effect="plain">
                {{ $t('ticketMain.collab.systemTag') }}
              </el-tag>
              <el-tag
                v-if="resolveAiMessageStatus(item)"
                size="small"
                :type="resolveAiMessageStatus(item).tagType"
                effect="light"
              >
                {{ resolveAiMessageStatus(item).label }}
              </el-tag>
              <el-tag
                v-else-if="item.role === 'user'"
                size="small"
                type="primary"
                effect="plain"
              >
                {{ $t('ticketMain.collab.followUpTag') }}
              </el-tag>
              <span class="record-time">{{ parseTime(item.createTime) }}</span>
              <el-button
                v-if="item.attachments"
                link
                type="primary"
                size="small"
                @click="openMessageDetail(item)"
              >
                {{ $t('ticketMain.collab.viewDetail') }}
              </el-button>
            </div>
            <!-- AI 结论按 Markdown 渲染；用户追问保持纯文本 -->
            <MarkdownView v-if="item.role === 'ai'" class="record-content" :content="item.content" />
            <div v-else class="record-content">{{ item.content || '-' }}</div>
          </article>
          <!-- 活跃任务占位行：作为最新一条 AI 消息的占位展示在流末尾，纯展示不承载停止操作 -->
          <article v-if="activeAiTask" ref="activeTaskRowRef" class="ai-record ai-record--assistant ai-record--pending">
            <div class="record-head">
              <span class="record-author">{{ $t('ticketMain.collab.aiAnalysis') }}</span>
              <el-tag size="small" :type="resolveAiStatusMeta(activeAiTask.status).tagType" effect="light">
                {{ resolveAiStatusMeta(activeAiTask.status).label }}
              </el-tag>
              <span v-if="activeAiTask.versionKey" class="record-time">{{ activeAiTask.versionKey }}</span>
              <span class="record-time">{{ parseTime(activeAiTask.createTime) }}</span>
              <el-icon v-if="activeAiTask.status === 'running'" class="is-loading ai-active-task-spinner">
                <Loading />
              </el-icon>
            </div>
            <div class="ai-active-task-desc">
              <template v-if="activeAiTask.status === 'created'">{{ $t('ticketMain.collab.taskCreatedHint') }}</template>
              <template v-else-if="activeAiTask.status === 'running'">{{ $t('ticketMain.collab.taskRunningHint') }}</template>
              <template v-else-if="activeAiTask.status === 'pending_recovery'">{{ $t('ticketMain.collab.taskRecoveringHint') }}</template>
            </div>
            <div v-if="activeAiTaskExtraCount > 0" class="ai-active-task-extra">
              {{ $t('ticketMain.collab.extraRunningHint', { n: activeAiTaskExtraCount }) }}
            </div>
          </article>
        </div>
      </el-card>
    </section>

    <section v-if="!readOnly" class="ai-composer" :aria-label="$t('ticketMain.collab.composerAria')">
      <div class="ai-config-bar">
        <div class="ai-config-heading">
          <el-icon><Setting /></el-icon>
          <span>{{ $t('ticketMain.collab.aiConfig') }}</span>
          <!-- 提示文案改小问号：原整段 hint 平铺挤压左侧表单，改为 HelpTip 弹层承载 -->
          <HelpTip :width="420" class="ai-config-help">
            <p>{{ $t('ticketMain.collab.aiConfigHint') }}</p>
            <p>{{ $t('ticketMain.collab.aiConfigAdvancedHint') }}</p>
          </HelpTip>
        </div>
        <el-form :model="messageForm" class="ai-config-form" @submit.prevent>
          <!-- 外显区：版本与分析日志是业务语义字段，其余技术配置收进高级折叠 -->
          <el-form-item :label="$t('ticketMain.collab.version')">
            <el-select
              v-model="messageForm.versionId"
              size="small"
              :placeholder="$t('ticketMain.index.selectVersion')"
              filterable
              clearable
              class="ai-config-select ai-config-select--version"
            >
              <el-option
                v-for="item in detailVersionOptions"
                :key="item.value"
                :label="item.label"
                :value="item.value"
              />
            </el-select>
          </el-form-item>
          <el-form-item :label="$t('ticketMain.collab.analysisLog')">
            <el-select
              v-model="messageForm.logPullRecordId"
              size="small"
              :loading="messageLogPullLoading"
              :placeholder="$t('ticketMain.collab.latestLogPlaceholder')"
              clearable
              filterable
              class="ai-config-select"
            >
              <el-option
                v-for="item in messageLogPullOptions"
                :key="item.id"
                :label="formatMessageLogPullOption(item)"
                :value="item.id"
              />
            </el-select>
          </el-form-item>
        </el-form>
        <!-- 高级配置折叠：Agent/Provider/模型/追加提示词/MCP 默认收起，表单值已按默认链路填好 -->
        <el-collapse v-model="aiConfigAdvancedOpen" class="ai-config-advanced">
          <el-collapse-item name="advanced">
            <template #title>
              <span class="ai-config-advanced-trigger">{{ $t('ticketMain.collab.advancedSettings') }}</span>
            </template>
            <el-form :model="messageForm" class="ai-config-form ai-config-form--advanced" @submit.prevent>
              <el-form-item :label="$t('ticketMain.collab.agent')">
                <AgentSelect
                  v-model="messageForm.agentCode"
                  value-type="agentCode"
                  :placeholder="$t('ticketMain.collab.optional')"
                  clearable
                  class="ai-config-select"
                  @change="handleMessageAgentChange"
                />
              </el-form-item>
              <el-form-item :label="$t('ticketMain.collab.provider')">
                <el-select
                  v-model="messageForm.aiProviderCode"
                  size="small"
                  :placeholder="$t('ticketMain.collab.optional')"
                  filterable
                  clearable
                  class="ai-config-select"
                  @change="handleMessageProviderChange"
                >
                  <el-option
                    v-for="item in providerOptions"
                    :key="item.providerCode"
                    :label="`${item.providerName || item.providerCode} [${item.providerCode}] ${item.defaultModel ? `- ${item.defaultModel}` : ''}`"
                    :value="item.providerCode"
                  />
                </el-select>
              </el-form-item>
              <el-form-item :label="$t('ticketMain.collab.model')">
                <el-select
                  v-model="messageForm.aiModelName"
                  size="small"
                  :placeholder="$t('ticketMain.collab.defaultModel')"
                  filterable
                  clearable
                  class="ai-config-select"
                  :disabled="!messageForm.aiProviderCode"
                  @change="handleMessageModelChange"
                >
                  <el-option
                    v-for="item in (messageModelOptions || [])"
                    :key="item.modelId"
                    :label="item.displayName || item.modelId"
                    :value="item.modelId"
                  />
                </el-select>
              </el-form-item>
              <el-form-item :label="$t('ticketMain.collab.extraPrompts')">
                <el-select
                  v-model="messageForm.promptTemplateCodes"
                  size="small"
                  :placeholder="$t('ticketMain.collab.extraPromptsPlaceholder')"
                  multiple
                  filterable
                  clearable
                  class="ai-config-select ai-config-select-wide"
                  @change="handleMessagePromptTemplateChange"
                >
                  <el-option
                    v-for="item in (analysisPromptOptions || [])"
                    :key="item.templateCode"
                    :label="`${item.templateName || item.templateCode} [${item.templateCode}]`"
                    :value="item.templateCode"
                  />
                </el-select>
              </el-form-item>
              <el-form-item :label="$t('ticketMain.collab.mcpSelfService')">
                <el-select
                  v-model="messageForm.mcpEnabled"
                  size="small"
                  class="ai-config-select"
                >
                  <el-option :label="$t('ticketMain.collab.mcpInherit')" :value="undefined" />
                  <el-option :label="$t('ticketMain.collab.mcpOn')" :value="true" />
                  <el-option :label="$t('ticketMain.collab.mcpOff')" :value="false" />
                </el-select>
              </el-form-item>
            </el-form>
          </el-collapse-item>
        </el-collapse>
      </div>

      <div class="ai-composer-body">
        <el-input
          v-model="messageForm.content"
          type="textarea"
          :rows="3"
          resize="none"
          maxlength="4000"
          show-word-limit
          :placeholder="$t('ticketMain.collab.composerPlaceholder')"
          class="ai-composer-input"
          @keydown.meta.enter.prevent="submitMessage"
          @keydown.ctrl.enter.prevent="submitMessage"
        />
        <el-collapse v-model="advancedCollapse" class="collab-advanced">
          <el-collapse-item name="advanced" :title="$t('ticketMain.collab.contextJson')">
            <el-input
              v-model="messageDataText"
              type="textarea"
              :rows="3"
              resize="none"
              :placeholder="$t('ticketMain.collab.contextJsonPlaceholder')"
            />
          </el-collapse-item>
        </el-collapse>
        <div class="ai-composer-footer">
          <span class="ai-composer-tip">
            {{ activeAiTask && activeAiTask.status !== 'canceled' ? $t('ticketMain.collab.tipAnalyzing') : $t('ticketMain.collab.tipEnterToSend') }}
          </span>
          <div class="ai-composer-actions">
            <!-- 默认不勾选：反复追问时不向工单群回帖；勾选后仅本次分析结果回帖工单群话题 -->
            <el-tooltip
              :content="$t('ticketMain.collab.syncGroupTip')"
              placement="top"
            >
              <el-checkbox
                v-model="messageForm.syncResultToGroup"
                :disabled="messageSubmitting"
                class="sync-group-checkbox"
              >
                {{ $t('ticketMain.collab.syncToGroup') }}
              </el-checkbox>
            </el-tooltip>
            <el-button link :disabled="messageSubmitting" @click="resetMessageForm">{{ $t('ticketMain.common.reset') }}</el-button>
            <!-- 有活跃分析任务时主按钮切换为"停止分析"，避免同一任务重复提交 -->
            <el-button
              v-if="activeAiTask && activeAiTask.status !== 'canceled'"
              type="danger"
              plain
              :icon="VideoPause"
              :loading="cancelingAiTask"
              @click="cancelActiveAiTask"
              v-hasPermi="['ticket:ai:analysis:cancel']"
            >
              {{ $t('ticketMain.collab.stopAnalysis') }}
            </el-button>
            <el-button
              v-else
              type="primary"
              :icon="Promotion"
              :loading="messageSubmitting"
              :disabled="messageSubmitting || !String(messageForm.content || '').trim()"
              @click="submitMessage"
              v-hasPermi="['ticket:message:add']"
            >
              {{ $t('ticketMain.collab.sendAndAnalyze') }}
            </el-button>
          </div>
        </div>
      </div>
    </section>

    <section v-if="!readOnly" class="ai-actions-bar">
      <div class="ai-actions-title">
        <el-icon><Operation /></el-icon>
        <span>{{ $t('ticketMain.collab.resultActions') }}</span>
      </div>
      <div class="ai-actions-buttons">
        <el-button
          type="success"
          plain
          :icon="Document"
          :loading="snapshotSaving"
          :disabled="snapshotSaving || knowledgeGenerating"
          @click="saveSnapshotFromCurrentState"
          v-hasPermi="['ticket:snapshot:add']"
        >
          {{ $t('ticketMain.collab.generateSnapshot') }}
        </el-button>
        <el-button
          type="warning"
          plain
          :icon="Collection"
          :loading="knowledgeGenerating"
          :disabled="snapshotSaving || knowledgeGenerating"
          @click="generateKnowledgeFromTicket"
          v-hasPermi="['ticket:knowledge:add']"
        >
          {{ $t('ticketMain.collab.generateKnowledge') }}
        </el-button>
        <el-button
          v-if="showAiHistory"
          link
          type="primary"
          :icon="Clock"
          @click="emit('open-ai-history')"
          v-hasPermi="['ticket:ai:analysis:list']"
        >
          {{ $t('ticketMain.collab.taskHistory') }}
        </el-button>
      </div>
    </section>

    <!-- 详情弹窗：手机模式全屏（<768px WebView 内 720px 固定宽必超屏），PC 保持 720px；
         双页签：分析概览=结构化友好视图（默认），原始JSON=排障保底视图 -->
    <el-dialog
      v-model="detailDialogVisible"
      :title="detailDialogTitle"
      v-bind="detailDialogAttrs"
      append-to-body
    >
      <el-tabs v-model="detailDialogTab">
        <el-tab-pane :label="$t('ticketMain.collab.dialogTabOverview')" name="overview">
          <!-- 结构化概览：状态 + 摘要/根因/方案平铺 + 长尾字段折叠；无结构化结果时组件内提示 -->
          <div v-if="detailDialogItem?.attachments" class="dialog-overview-wrap">
            <AiAnalysisResultOverview :attachments="detailDialogItem.attachments" />
          </div>
          <!-- 无附件的消息（老数据兜底）：直接展示消息正文 -->
          <div v-else class="dialog-content-plain">{{ detailDialogContent }}</div>
        </el-tab-pane>
        <el-tab-pane :label="$t('ticketMain.collab.dialogTabRaw')" name="raw">
          <pre class="json-block">{{ detailDialogContent }}</pre>
        </el-tab-pane>
      </el-tabs>
      <template #footer>
        <el-button @click="detailDialogVisible = false">{{ $t('ticketMain.common.close') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<style scoped>
  .ai-analysis-tab {
    display: flex;
    flex-direction: column;
    gap: 14px;
  }

  .ai-records-panel,
  .ai-composer,
  .ai-actions-bar {
    border: 1px solid #e4e7ed;
    border-radius: 10px;
    background: #fff;
  }

  .ai-section-heading {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
    padding: 14px 16px 10px;
  }

  .ai-section-title {
    color: #303133;
    font-size: 15px;
    font-weight: 600;
  }

  .ai-section-caption {
    margin-top: 4px;
    color: #909399;
    font-size: 12px;
  }

  .ai-records-card {
    border: 0;
    border-top: 1px solid #f0f2f5;
    border-radius: 0 0 10px 10px;
  }

  /* 活跃任务占位行：内嵌消息流末尾，与普通 AI 记录同构，虚线边框区分"尚未落定"的占位语义 */
  .ai-record-load-more {
    display: flex;
    justify-content: center;
    padding-bottom: 4px;
  }

  .ai-record--pending {
    border: 1px dashed #c6e2ff;
    background: #f0f7ff;
  }

  .ai-record--pending.ai-record--pending {
    max-width: 88%;
  }

  .ai-record--pending .record-head {
    margin-bottom: 4px;
  }

  .ai-active-task-spinner {
    color: #e6a23c;
    font-size: 14px;
  }

  .ai-active-task-desc {
    color: #606266;
    font-size: 13px;
    line-height: 1.5;
    word-break: break-word;
  }

  .ai-active-task-extra {
    margin-top: 4px;
    color: #a8abb2;
    font-size: 12px;
  }

  .ai-record-list {
    display: flex;
    flex-direction: column;
    gap: 12px;
    max-height: 420px;
    padding: 2px 4px 4px;
    overflow-y: auto;
  }

  .ai-record {
    max-width: 88%;
    padding: 11px 13px;
    border: 1px solid #ebeef5;
    border-radius: 8px;
  }

  .ai-record--user {
    align-self: flex-end;
    background: #f0f7ff;
    border-color: #c6e2ff;
  }

  .ai-record--assistant {
    align-self: flex-start;
    background: #f8fafc;
  }

  .record-head {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 7px;
    color: #909399;
    font-size: 12px;
  }

  .record-author {
    color: #606266;
    font-weight: 600;
  }

  .record-time {
    margin-left: auto;
    white-space: nowrap;
  }

  .record-content {
    color: #303133;
    line-height: 1.65;
    white-space: pre-wrap;
    word-break: break-word;
  }

  .ai-composer {
    padding: 12px;
    background: #fbfcfe;
  }

  .ai-config-bar {
    display: flex;
    align-items: center;
    gap: 14px;
    padding: 8px 10px;
    border: 1px solid #ebeef5;
    border-radius: 8px;
    background: #fff;
  }

  .ai-config-heading {
    display: flex;
    flex: 0 0 auto;
    align-items: center;
    gap: 5px;
    color: #303133;
    font-size: 13px;
    font-weight: 600;
  }

  /* AI 配置标题旁的小问号提示（原整段 hint 平铺改为 HelpTip 弹层） */
  .ai-config-help {
    display: inline-flex;
    align-items: center;
  }

  .ai-config-form {
    display: grid;
    flex: 1;
    grid-template-columns: repeat(4, minmax(120px, 1fr));
    gap: 8px;
  }

  /* 高级折叠区内表单：独占整行宽度，避免与外显区共用四列网格导致控件过窄 */
  .ai-config-form--advanced {
    grid-template-columns: repeat(4, minmax(150px, 1fr));
    padding-top: 4px;
  }

  /* AI 配置高级折叠区标题：灰色小字，与上下文 JSON 折叠区风格一致 */
  .ai-config-advanced {
    margin-top: 6px;
    border-top: 1px solid #f0f2f5;
    border-bottom: 0;
  }

  .ai-config-advanced :deep(.el-collapse-item__header) {
    height: 30px;
    color: #909399;
    font-size: 12px;
  }

  .ai-config-advanced :deep(.el-collapse-item__wrap) {
    border-bottom: 0;
  }

  .ai-config-advanced-trigger {
    font-size: 12px;
  }

  .ai-config-form :deep(.el-form-item) {
    display: flex;
    align-items: center;
    min-width: 0;
    margin: 0;
  }

  .ai-config-form :deep(.el-form-item__label) {
    padding-right: 5px;
    color: #909399;
    font-size: 12px;
    line-height: 28px;
  }

  .ai-config-form :deep(.el-form-item__content) {
    min-width: 0;
    flex: 1;
  }

  .ai-config-select {
    width: 100%;
  }

  /* 多选提示词选择器：多标签模式下给足最小宽度，避免标签被压缩成省略号 */
  .ai-config-select-wide {
    min-width: 220px;
  }

  .ai-composer-body {
    margin-top: 10px;
    padding: 10px;
    border: 1px solid #dcdfe6;
    border-radius: 8px;
    background: #fff;
    transition: border-color 0.2s ease, box-shadow 0.2s ease;
  }

  .ai-composer-body:focus-within {
    border-color: #409eff;
    box-shadow: 0 0 0 2px rgb(64 158 255 / 12%);
  }

  .ai-composer-input :deep(.el-textarea__inner) {
    padding: 4px 2px;
    border: 0;
    box-shadow: none;
    line-height: 1.6;
  }

  .collab-advanced {
    border-top: 1px solid #f0f2f5;
    border-bottom: 0;
  }

  .collab-advanced :deep(.el-collapse-item__header) {
    height: 32px;
    color: #909399;
    font-size: 12px;
  }

  .collab-advanced :deep(.el-collapse-item__wrap) {
    border-bottom: 0;
  }

  .ai-composer-footer {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 12px;
    padding-top: 8px;
  }

  .ai-composer-tip {
    color: #a8abb2;
    font-size: 12px;
  }

  .ai-composer-actions {
    display: flex;
    align-items: center;
    gap: 4px;
  }

  .sync-group-checkbox {
    margin-right: 10px;
  }

  .sync-group-checkbox :deep(.el-checkbox__label) {
    font-size: 13px;
  }

  .ai-actions-bar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 14px;
    padding: 10px 14px;
    background: #fbfcfe;
  }

  .ai-actions-title {
    display: flex;
    align-items: center;
    gap: 6px;
    color: #606266;
    font-size: 13px;
    font-weight: 600;
  }

  .ai-actions-buttons {
    display: flex;
    align-items: center;
    gap: 6px;
  }

  .json-block {
    padding: 10px;
    margin: 0;
    overflow: auto;
    max-height: 60vh;
    background: #f6f8fa;
    border-radius: 4px;
  }

  /* 详情弹窗概览页签：限制最大高度内部滚动，避免长结论把弹窗撑出全屏 */
  .dialog-overview-wrap {
    max-height: 60vh;
    overflow-y: auto;
  }

  /* 无附件消息的正文兜底展示：保持与消息流一致的 pre-wrap 阅读形态 */
  .dialog-content-plain {
    color: #303133;
    line-height: 1.65;
    white-space: pre-wrap;
    word-break: break-word;
  }

  @media (max-width: 900px) {
    .ai-config-bar {
      align-items: flex-start;
      flex-direction: column;
      gap: 8px;
    }

    .ai-config-form {
      width: 100%;
      grid-template-columns: repeat(2, minmax(0, 1fr));
    }
  }

  @media (max-width: 600px) {
    .ai-record {
      max-width: 100%;
    }

    .ai-config-form {
      grid-template-columns: 1fr;
    }

    .ai-composer-footer,
    .ai-actions-bar {
      align-items: flex-start;
      flex-direction: column;
    }

    .ai-actions-buttons {
      flex-wrap: wrap;
    }
  }
</style>
