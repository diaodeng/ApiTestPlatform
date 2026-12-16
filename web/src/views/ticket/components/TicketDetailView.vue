<template>
  <div class="ticket-detail-view" v-loading="loading">
    <div class="detail-header">
      <div class="detail-header-main">
        <div class="detail-title">{{ detail.ticketNo || '-' }} {{ detail.title || '' }}</div>
        <div class="detail-meta">
          <span>{{ detail.projectName || detail.merchantName || $t('ticketMain.detail.noProject') }}</span>
          <span>{{ detail.moduleName || $t('ticketMain.detail.noModule') }}</span>
          <el-tag :type="getStatusTagType(detail.status)">{{ formatTicketStatus(detail.status) }}</el-tag>
          <!-- SN 侧状态补偿展示：内部改状态后 SN 未变化时守卫保留内部状态，两侧可能不一致 -->
          <el-tag
            v-if="detail.externalStatusText"
            :title="$t('ticketMain.detail.snStatusTextTip', { text: detail.externalStatusText })"
            size="small"
            type="info"
            effect="plain"
          >
            SN: {{ detail.externalStatusText }}
          </el-tag>
          <el-tag v-if="detail.customerExternalStatus" size="small" type="success" effect="plain">
            {{ $t('ticketMain.index.customerExternalStatus') }}: {{ detail.customerExternalStatus }}
          </el-tag>
          <el-tag v-if="detail.resolutionBusinessTimeLeft !== '' && detail.resolutionBusinessTimeLeft != null" size="small" type="warning" effect="plain">
            {{ $t('ticketMain.index.resolutionBusinessTimeLeft') }}: {{ detail.resolutionBusinessTimeLeft }}
          </el-tag>
        </div>
      </div>
      <div class="detail-actions">
        <el-button icon="Refresh" @click="refreshDetailData">{{ $t('ticketMain.common.refresh') }}</el-button>
        <!-- 手机模式：完整信息收进弹窗（类似 App 详情页效果），点"详细信息"弹出全部字段 -->
        <el-button v-if="isMobile" icon="InfoFilled" @click="mobileInfoDialogOpen = true">{{ $t('ticketMain.detail.fullInfo') }}</el-button>
      </div>
    </div>

    <!-- 手机模式信息弹窗：展示全部基础信息字段（单列 descriptions），替代页内展开方式 -->
    <el-dialog
      v-model="mobileInfoDialogOpen"
      :title="$t('ticketMain.detail.fullInfoTitle')"
      :fullscreen="true"
      append-to-body
      class="mobile-info-dialog"
    >
      <el-descriptions :column="1" border>
        <el-descriptions-item :label="$t('ticketMain.index.ticketNo')">{{ detail.ticketNo || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('ticketMain.index.title')">
          <span class="pre-line">{{ detail.title || '-' }}</span>
        </el-descriptions-item>
        <el-descriptions-item :label="$t('ticketMain.index.ticketType')">{{ formatIssueType(detail) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('ticketMain.index.isProblem')">{{ formatProblemFlag(detail.isProblem) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('ticketMain.index.status')">{{ formatTicketStatus(detail.status) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('ticketMain.index.customerExternalStatus')">{{ detail.customerExternalStatus || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('ticketMain.index.resolutionBusinessTimeLeft')">{{ detail.resolutionBusinessTimeLeft === 0 ? 0 : detail.resolutionBusinessTimeLeft || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('ticketMain.detail.resolutionSlaFetchedAt')">{{ detail.resolutionSlaFetchedAt || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('ticketMain.index.currentAssignee')">{{ detail.currentAssigneeName || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('ticketMain.detail.firstLineLabel')">{{ detail.firstLineAssigneeName || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('ticketMain.index.internalOwner')">{{ detail.internalOwnerName || '-' }}</el-descriptions-item>
        <el-descriptions-item :label="$t('ticketMain.index.submitTime')">{{ formatDateTime(detail.submitTime) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('ticketMain.index.rootCauseType')">{{ formatStatOption(rootCauseTypeOptions, detail.rootCauseType) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('ticketMain.index.solutionType')">{{ formatStatOption(solutionTypeOptions, detail.solutionType) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('ticketMain.index.resolution')">{{ detail.resolutionName || detail.resolutionCode || '-' }}</el-descriptions-item>
      </el-descriptions>
      <template #footer>
        <el-button @click="mobileInfoDialogOpen = false">{{ $t('ticketMain.common.close') }}</el-button>
        <el-button type="primary" icon="Refresh" @click="refreshDetailData">{{ $t('ticketMain.common.refresh') }}</el-button>
      </template>
    </el-dialog>

    <el-descriptions v-if="!isMobile" :column="3" border class="detail-section">
      <el-descriptions-item :label="$t('ticketMain.index.customerExternalStatus')">{{ detail.customerExternalStatus || '-' }}</el-descriptions-item>
      <el-descriptions-item :label="$t('ticketMain.index.resolutionBusinessTimeLeft')">{{ detail.resolutionBusinessTimeLeft === 0 ? 0 : detail.resolutionBusinessTimeLeft || '-' }}</el-descriptions-item>
      <el-descriptions-item :label="$t('ticketMain.detail.resolutionSlaFetchedAt')">{{ detail.resolutionSlaFetchedAt || '-' }}</el-descriptions-item>
    </el-descriptions>
    <section class="detail-section">
      <TicketDescriptionBlock
        :key="detail.ticketId"
        :original-description="detailOriginalDescription"
        :ai-translation="detailAiTranslation"
        :allow-translate="false"
      />
    </section>

    <el-tabs v-model="activeTab" class="detail-tabs" @tab-change="handleTabChange">
      <el-tab-pane :label="$t('ticketMain.detail.tabOverview')" name="overview">
        <el-row :gutter="16">
          <el-col :xs="24" :lg="12">
            <el-card shadow="never">
              <template #header>{{ $t('ticketMain.detail.latestAiConclusion') }}</template>
              <div class="pre-line">{{ latestSummary || '-' }}</div>
            </el-card>
          </el-col>
          <el-col :xs="24" :lg="12">
            <el-card shadow="never">
              <template #header>{{ $t('ticketMain.detail.finalHandling') }}</template>
              <div class="kv-row"><span>{{ $t('ticketMain.index.rootCause') }}</span><strong>{{ detail.rootCause || '-' }}</strong></div>
              <div class="kv-row"><span>{{ $t('ticketMain.detail.solutionShort') }}</span><strong>{{ detail.solution || '-' }}</strong></div>
            </el-card>
          </el-col>
        </el-row>
      </el-tab-pane>

      <el-tab-pane :label="$t('ticketMain.detail.tabSimilar')" name="similar">
        <TicketSimilarPanel
          :symptom-tickets="symptomTickets"
          :case-tickets="caseTickets"
          :similar-loading="similarLoading"
          :similar-error="similarError"
          :similar-status="similarStatus"
          :allow-bind-issue="false"
          :similarity-case="detail.similarityCase || null"
          :allow-case-action="false"
        />
      </el-tab-pane>

      <el-tab-pane :label="$t('ticketMain.detail.tabAi')" name="collab">
        <TicketDetailCollabTab
          :ticket-id="props.ticketId"
          :active="activeTab === 'collab'"
          :detail="detail"
          :show-ai-history="false"
          read-only
          @changed="refreshDetailData"
        />
      </el-tab-pane>

      <el-tab-pane :label="$t('ticketMain.detail.tabComments')" name="comments">
        <TicketDetailCommentsTab
          :ticket-id="props.ticketId"
          :active="activeTab === 'comments'"
          read-only
          @changed="loadDetail"
        />
      </el-tab-pane>

      <el-tab-pane :label="$t('ticketMain.detail.tabHistory')" name="history">
        <el-empty v-if="!timelineRows.length" :description="$t('ticketMain.detail.noHistory')" />
        <el-timeline>
          <el-timeline-item
            v-for="item in timelineRows"
            :key="item.id || `${item.type}-${item.createTime}`"
            :timestamp="formatDateTime(item.createTime || item.startedAt)"
          >
            <div>{{ item.title || item.eventType || item.toStatus || item.type || $t('ticketMain.detail.historyRecord') }}</div>
            <div class="pre-line muted">{{ item.comment || item.content || item.description || '-' }}</div>
          </el-timeline-item>
        </el-timeline>
      </el-tab-pane>
    </el-tabs>
  </div>
</template>

<script setup>
  import { computed, ref, watch } from 'vue';
  import { useI18n } from 'vue-i18n';
  import {
    getTicketSummary,
    getTicketSimilarTickets,
    getTicketTimeline,
  } from '@/api/ticket/ticket';
  import TicketDetailCollabTab from './detail-tabs/TicketDetailCollabTab.vue';
  import TicketDetailCommentsTab from './detail-tabs/TicketDetailCommentsTab.vue';
  import TicketSimilarPanel from './detail-shared/TicketSimilarPanel.vue';
  import TicketDescriptionBlock from './detail-shared/TicketDescriptionBlock.vue';
  import { useWorkflow } from '../hooks/useWorkflow';
  import { useOptions } from '../hooks/useOptions';
  import { useIsMobile } from '../hooks/useIsMobile';

  const { t } = useI18n();

  const props = defineProps({
    ticketId: {
      type: [Number, String],
      required: true,
    },
  });

  // 手机模式判定：独立详情页不在 Layout 内，需自判窗口宽度（见 useIsMobile 说明）
  const { isMobile } = useIsMobile();
  // 手机模式信息弹窗可见性：点"详细信息"弹出全部字段（弹窗内含刷新按钮）
  const mobileInfoDialogOpen = ref(false);

  // 工单状态选项：合并自定义工作流状态节点，用于把状态 code 转成状态名称展示
  const currentTicketStatus = ref('');
  const { ticketStatusOptions, getStatusTagType, loadWorkflowConfig } = useWorkflow(currentTicketStatus);
  // 根因分类/解决方式等统计枚举选项：把存储的 code 转成中文文案展示
  const { rootCauseTypeOptions, solutionTypeOptions, loadStatClassificationOptions, formatStatOption } = useOptions();
  loadStatClassificationOptions();
  const loading = ref(false);
  const activeTab = ref('overview');
  const detail = ref({});
  const timeline = ref({});
  const timelineLoaded = ref(false);
  // 相似工单独立加载状态：与主详情解耦，慢查询不阻塞首屏
  const similarLoading = ref(false);
  const similarError = ref('');
  const similarStatus = ref('idle');
  const similarTickets = ref([]);
  // 相似工单是否已按当前工单加载完成，用于相似标签懒加载
  const similarLoadedTicketId = ref(0);
  // 请求代次保护：工单切换或刷新后丢弃旧响应，避免旧数据覆盖当前工单
  let requestGeneration = 0;

  // 口径约定（2026-10-03 起）：description 即原始描述，译文在 aiTranslation 独立展示
  const detailOriginalDescription = computed(() => {
    const originalText = String(detail.value.originalDescription || '').trim();
    return originalText || String(detail.value.description || '').trim();
  });
  const detailAiTranslation = computed(() => {
    const extraData = detail.value.extraData || {};
    const raw = String(
      detail.value.aiTranslation || extraData.aiTranslation || extraData.ai_translation || ''
    ).trim();
    // 口径约定（2026-10-03 起）：ai_translation 存的就是纯译文，直接展示
    return raw;
  });
  const latestSummary = computed(
    () =>
      detail.value.latestAiAnalysis?.analysisSummary ||
      detail.value.latestAiAnalysis?.summary ||
      ''
  );
  // 相似工单数据来源：独立相似接口结果，主概览不再携带相似数据
  const symptomTickets = ref([]);
  const caseTickets = ref([]);
  const timelineRows = computed(() => {
    const source = timeline.value || {};
    const rows = [
      ...(Array.isArray(source.events) ? source.events.map((item) => ({ ...item, type: t('ticketMain.history.eventPrefix') })) : []),
      ...(Array.isArray(source.statusHistories)
        ? source.statusHistories.map((item) => ({ ...item, type: t('ticketMain.history.transitionPrefix') }))
        : []),
      ...(Array.isArray(source.assignHistories)
        ? source.assignHistories.map((item) => ({ ...item, type: t('ticketMain.history.assignPrefix') }))
        : []),
    ];
    return rows.sort(
      (left, right) =>
        new Date(right.createTime || right.startedAt || 0).getTime() -
        new Date(left.createTime || left.startedAt || 0).getTime()
    );
  });

  /**
   * 将工单状态 code 转成状态名称。
   * 优先匹配自定义工作流状态节点名称，未匹配到时回退默认枚举，仍无结果则原样展示。
   */
  function formatTicketStatus(value) {
    const statusValue = String(value || '').trim();
    return ticketStatusOptions.value.find((item) => item.value === statusValue)?.label || statusValue || t('ticketMain.detail.noStatus');
  }

  /**
   * 加载独立详情页主概览。
   * 使用轻量 summary 接口，不读取消息、快照和相似工单，保证首屏快速展示。
   */
  function loadDetail() {
    const currentTicketId = Number(props.ticketId || 0);
    if (!currentTicketId) {
      return Promise.resolve();
    }
    const generation = requestGeneration;
    loading.value = true;
    return getTicketSummary(currentTicketId)
      .then((response) => {
        if (!isCurrentRequest(currentTicketId, generation)) return;
        detail.value = response.data || {};
        // 同步当前状态供工作流转规则计算使用
        currentTicketStatus.value = detail.value.status || '';
      })
      .finally(() => {
        if (isCurrentRequest(currentTicketId, generation)) {
          loading.value = false;
        }
      });
  }

  /**
   * 统一刷新入口：重新加载主概览，并强制重查相似工单。
   */
  function refreshDetailData() {
    const currentTicketId = Number(props.ticketId || 0);
    if (!currentTicketId) {
      return Promise.resolve();
    }
    requestGeneration += 1;
    similarLoadedTicketId.value = 0;
    return Promise.all([loadDetail(), loadSimilarTickets(currentTicketId)]);
  }

  /**
   * 判断响应是否仍属于当前工单和当前请求代次。
   * @param {number} ticketId 发起请求时的工单ID
   * @param {number} generation 发起请求时的代次
   * @returns {boolean} 是否为当前有效响应
   */
  function isCurrentRequest(ticketId, generation) {
    return Number(props.ticketId || 0) === ticketId && requestGeneration === generation;
  }

  /**
   * 按需加载相似工单。
   * 相似查询可能触发向量生成与扫描，独立于主概览请求，避免阻塞首屏。
   * @param {number} ticketId 当前工单ID
   * @returns {Promise<void>} 加载完成 Promise
   */
  function loadSimilarTickets(ticketId) {
    if (!ticketId) {
      return Promise.resolve();
    }
    const generation = requestGeneration;
    similarLoading.value = true;
    similarError.value = '';
    similarStatus.value = 'loading';
    return getTicketSimilarTickets(ticketId, { limit: 5 })
      .then((response) => {
        if (!isCurrentRequest(ticketId, generation)) return;
        const payload = response?.data || {};
        similarTickets.value = payload.items || [];
        symptomTickets.value = payload.symptomTickets || payload.items?.filter((item) => item.matchType !== 'case') || [];
        caseTickets.value = payload.caseTickets || payload.items?.filter((item) => item.matchType === 'case') || [];
        similarStatus.value = payload.status || 'ready';
        similarError.value = payload.message || '';
        similarLoadedTicketId.value = ticketId;
      })
      .catch((error) => {
        if (!isCurrentRequest(ticketId, generation)) return;
        similarTickets.value = [];
        symptomTickets.value = [];
        caseTickets.value = [];
        similarStatus.value = 'failed';
        similarError.value = error?.message || t('ticketMain.detail.msgSimilarLoadFailed');
        similarLoadedTicketId.value = ticketId;
      })
      .finally(() => {
        if (isCurrentRequest(ticketId, generation)) {
          similarLoading.value = false;
        }
      });
  }

  /**
   * 切换到相似工单标签时懒加载相似结果。
   * 首次进入或刷新后未重新加载时才发起请求，重复切换不重复查询。
   */
  function ensureSimilarLoaded() {
    const currentTicketId = Number(props.ticketId || 0);
    if (!currentTicketId) return;
    if (similarLoadedTicketId.value === currentTicketId || similarLoading.value) return;
    loadSimilarTickets(currentTicketId);
  }

  /**
   * 按需加载历史时间线，保持纯净详情页首屏轻量。
   */
  function loadTimeline() {
    if (timelineLoaded.value || !props.ticketId) {
      return;
    }
    getTicketTimeline(props.ticketId).then((response) => {
      timeline.value = response.data || {};
      timelineLoaded.value = true;
    });
  }

  /**
   * 切换详情页标签时补充加载当前标签需要的数据。
   */
  function handleTabChange(tabName) {
    if (tabName === 'history') {
      loadTimeline();
    }
    if (tabName === 'similar') {
      ensureSimilarLoaded();
    }
  }

  function formatIssueType(row) {
    return row.issueTypeName || row.issueTypeId || '-';
  }

  function formatProblemFlag(value) {
    if (value === true) return t('ticketMain.index.realProblem');
    if (value === false) return t('ticketMain.index.notProblem');
    return t('ticketMain.index.notFilled');
  }

  function formatDateTime(value) {
    if (!value) {
      return '-';
    }
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) {
      return String(value);
    }
    return date.toLocaleString('zh-CN', { hour12: false });
  }

  watch(
    () => props.ticketId,
    () => {
      requestGeneration += 1;
      activeTab.value = 'overview';
      timeline.value = {};
      timelineLoaded.value = false;
      // 切换工单时清空相似工单状态，避免展示上一张工单的相似结果
      similarTickets.value = [];
      symptomTickets.value = [];
      caseTickets.value = [];
      similarLoading.value = false;
      similarError.value = '';
      similarStatus.value = 'idle';
      similarLoadedTicketId.value = 0;
      loadDetail();
    },
    { immediate: true }
  );

  // 加载工作流状态配置，保证顶部状态显示状态名称而不是状态 code
  loadWorkflowConfig();
</script>

<style scoped>
  .ticket-detail-view {
    padding: 16px;
  }

  .detail-header {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 16px;
    margin-bottom: 16px;
  }

  .detail-header-main {
    flex: 1 1 auto;
    min-width: 0;
  }

  .detail-actions {
    display: flex;
    flex: 0 0 auto;
    align-items: center;
    gap: 0;
    white-space: nowrap;
  }

  .detail-title {
    font-size: 20px;
    font-weight: 600;
    line-height: 1.4;
    /* 标题单行省略：超长标题不换行不撑高头部；完整标题在手机信息弹窗中查看 */
    white-space: nowrap;
    overflow: hidden;
    text-overflow: ellipsis;
  }

  .detail-meta {
    display: flex;
    flex-wrap: wrap;
    gap: 8px 16px;
    margin-top: 6px;
    color: #606266;
    font-size: 13px;
    word-break: break-word;
  }

  .detail-section {
    margin-top: 16px;
  }

  .detail-tabs {
    margin-top: 16px;
  }

  .kv-row {
    display: flex;
    gap: 12px;
    margin-bottom: 10px;
  }

  .kv-row span {
    width: 48px;
    color: #606266;
    flex: 0 0 auto;
  }

  .pre-line {
    white-space: pre-line;
    word-break: break-word;
  }

  .muted {
    color: #909399;
    font-size: 12px;
  }

  /* 手机模式（飞书 WebView 等 <768px 容器）：收窄留白、标题字号降级、tab 不横向溢出 */
  @media (max-width: 768px) {
    .ticket-detail-view {
      padding: 10px;
    }

    .detail-header {
      gap: 8px;
      margin-bottom: 10px;
    }

    .detail-title {
      font-size: 16px;
    }

    .detail-actions :deep(.el-button + .el-button) {
      margin-left: 8px;
    }

    .detail-tabs :deep(.el-tabs__nav-wrap) {
      overflow-x: auto;
    }

    .detail-tabs :deep(.el-tabs__item) {
      padding: 0 10px;
    }
  }
</style>
