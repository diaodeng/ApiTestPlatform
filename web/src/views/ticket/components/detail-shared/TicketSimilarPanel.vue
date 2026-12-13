<script setup name="TicketSimilarPanel">
  import { useRouter } from 'vue-router';
  import { useI18n } from 'vue-i18n';

  const { t } = useI18n();

  /**
   * 相似工单共享展示面板。
   * 工单内容相似与处理案例相似的统一展示区域，供列表详情弹窗和独立详情页复用。
   * 写操作通过 allowBindIssue 控制是否展示“归入同一问题”入口；系统详情、飞书详情为只读跳转，始终展示。
   */
  const props = defineProps({
    // 工单内容相似（symptom scope）候选
    symptomTickets: {
      type: Array,
      default: () => [],
    },
    // 处理案例相似（case scope）候选
    caseTickets: {
      type: Array,
      default: () => [],
    },
    similarLoading: {
      type: Boolean,
      default: false,
    },
    // 相似接口返回的向量状态信息，非空时以警告条展示
    similarError: {
      type: String,
      default: '',
    },
    // 相似查询状态：idle/loading/ready/pending/failed 等
    similarStatus: {
      type: String,
      default: 'idle',
    },
    // 是否允许“归入同一问题”写操作；只读入口传 false
    allowBindIssue: {
      type: Boolean,
      default: false,
    },
    // 同实例判断函数：入参相似候选，返回 true 时隐藏“归入同一问题”按钮（已属同一问题无需归因）
    sameIssueCheck: {
      type: Function,
      default: null,
    },
    // 归因请求进行中状态，用于按钮 loading
    issueActionLoading: {
      type: Boolean,
      default: false,
    },
    // 当前工单自身的相似处理案例摘要；caseStatus 为 none 时表示尚未形成案例
    similarityCase: {
      type: Object,
      default: null,
    },
    // 是否允许案例状态写操作（确认案例/驳回案例/回退草稿）；只读入口传 false
    allowCaseAction: {
      type: Boolean,
      default: false,
    },
    // 案例状态变更请求进行中状态，用于按钮 loading
    caseActionLoading: {
      type: Boolean,
      default: false,
    },
    // 建议回复生成请求进行中状态，用于按钮 loading
    generateReplyLoading: {
      type: Boolean,
      default: false,
    },
  });

  const emit = defineEmits(['bind-issue', 'case-action', 'generate-reply']);
  const router = useRouter();

  /**
   * 解析外部工单详情链接，优先工单链接字段并按同步摘要兜底。
   * @param {object} ticketRow 工单行或相似候选
   * @returns {string} 外部链接
   */
  function resolveTicketDetailUrl(ticketRow) {
    const row = ticketRow || {};
    const syncSummary = row.syncSummary || row.sync_summary || {};
    const extraData = row.extraData || row.extra_data || {};
    const externalSync = extraData.externalSync || extraData.external_sync || {};
    const source = externalSync.source || {};
    return String(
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
  }

  /**
   * 打开外部系统工单详情链接。
   * @param {object} item 相似候选
   */
  function openExternalTicket(item) {
    const url = resolveTicketDetailUrl(item);
    if (url) {
      window.open(url, '_blank', 'noopener');
    }
  }

  /**
   * 打开系统内独立工单详情页。
   * @param {object} item 相似候选
   */
  function openSystemTicketDetail(item) {
    const ticketId = Number(item?.ticketId || item?.ticket_id || 0);
    if (!Number.isFinite(ticketId) || ticketId <= 0) return;
    const resolved = router.resolve({ name: 'TicketDetail', params: { ticketId } });
    window.open(resolved.href || `/ticket/detail/${ticketId}`, '_blank');
  }

  /**
   * 综合相似度百分比文案。
   * @param {number|string} value 相似度分数
   * @returns {string} 百分比文案
   */
  function formatPercent(value) {
    const numeric = Number(value || 0);
    return `${(numeric * 100).toFixed(1)}%`;
  }

  /**
   * 处理案例状态文案。
   * @param {string} value 案例状态编码
   * @returns {string} 状态文案
   */
  function formatCaseStatus(value) {
    const labels = {
      draft: t('ticketMain.similar.caseDraft'),
      verified: t('ticketMain.similar.caseVerified'),
      rejected: t('ticketMain.similar.caseRejected'),
      none: t('ticketMain.similar.caseNone'),
    };
    return labels[String(value || '')] || String(value || '');
  }

  /**
   * 获取当前案例状态对应的标签类型。
   * @param {string} value 案例状态编码
   * @returns {string} Element Plus 标签类型
   */
  function getCaseStatusTagType(value) {
    const status = String(value || '');
    if (status === 'verified') return 'success';
    if (status === 'rejected') return 'danger';
    if (status === 'draft') return 'warning';
    return 'info';
  }

  /**
   * 案例向量索引状态说明文案；索引失败时提示用户案例暂不参与相似检索。
   * @param {object} caseData 案例摘要对象
   * @returns {string} 状态说明
   */
  function formatIndexHint(caseData) {
    const status = String(caseData?.lastIndexStatus || '');
    if (status === 'ready') return t('ticketMain.similar.indexReady');
    if (status === 'failed') return t('ticketMain.similar.indexFailed', { reason: caseData?.lastIndexError || t('ticketMain.common.unknown') });
    if (status === 'skipped') return t('ticketMain.similar.indexSkipped');
    return t('ticketMain.similar.indexGenerating');
  }

  /**
   * 判断当前案例是否允许确认为已验证：需要根因、解决方案，以及证据或验证方式。
   * @param {object} caseData 案例摘要对象
   * @returns {boolean} 是否可确认
   */
  function canVerifyCase(caseData) {
    return Boolean(
      caseData?.rootCauseSummary && caseData?.solutionSummary && (caseData?.evidenceSummary || caseData?.verifySummary)
    );
  }

  /**
   * 向父组件透传案例状态变更事件。
   * @param {string} status 目标状态：draft/verified/rejected
   * @returns {void}
   */
  function emitCaseAction(status) {
    emit('case-action', status);
  }

  /**
   * 向父组件透传"生成建议回复"事件（仅已验证案例可见入口，API 调用与弹窗由父级编排）。
   * @returns {void}
   */
  function emitGenerateReply() {
    emit('generate-reply');
  }
</script>

<template>
  <div v-loading="similarLoading" class="similar-panel">
    <el-alert
      v-if="similarError && !similarLoading"
      type="warning"
      show-icon
      :closable="false"
      class="mb12"
      :title="similarError"
    />
    <!-- 有状态提示时仍渲染结果区：向量 stale/missing 等提示不应隐藏已召回的候选 -->
    <template v-if="!similarLoading">
      <el-card shadow="never" class="similar-card">
        <template #header>{{ $t('ticketMain.similar.symptomScope') }}</template>
        <el-empty
          v-if="similarStatus === 'pending' && !symptomTickets.length"
          :description="$t('ticketMain.similar.generating')"
        />
        <el-empty v-else-if="!symptomTickets.length" :description="$t('ticketMain.similar.noSymptom')" />
        <div v-for="item in symptomTickets" :key="`symptom-${item.ticketId}`" class="similar-item">
          <div class="similar-item-body">
            <div class="similar-title">{{ item.ticketNo || '-' }} {{ item.title || '-' }}</div>
            <div class="similar-meta">
              <span>{{ $t('ticketMain.suggestedReply.similarity', { score: formatPercent(item.score) }) }}</span>
              <span>{{ item.moduleName || '-' }}</span>
              <span>{{ item.status || '-' }}</span>
            </div>
            <div v-if="item.matchReasons?.length || item.conflicts?.length" class="similar-meta">
              <span v-if="item.matchReasons?.length">{{ $t('ticketMain.similar.matched', { reasons: item.matchReasons.join('、') }) }}</span>
              <span v-if="item.conflicts?.length">{{ $t('ticketMain.similar.conflicts', { conflicts: item.conflicts.join('、') }) }}</span>
            </div>
            <!-- 操作按钮放在内容下方独占一行，避免右侧竖排按钮在窄屏下挤压标题 -->
            <div class="similar-actions">
              <el-button link type="primary" @click="openSystemTicketDetail(item)">{{ $t('ticketMain.similar.systemDetail') }}</el-button>
              <el-button
                v-if="resolveTicketDetailUrl(item)"
                link
                type="primary"
                @click="openExternalTicket(item)"
              >
                {{ $t('ticketMain.similar.externalDetail') }}
              </el-button>
              <el-button
                v-if="allowBindIssue && !(sameIssueCheck && sameIssueCheck(item))"
                link
                type="success"
                :loading="issueActionLoading"
                @click="emit('bind-issue', item)"
                v-hasPermi="['ticket:issue:bind']"
              >
                {{ $t('ticketMain.similar.bindSameIssue') }}
              </el-button>
            </div>
          </div>
        </div>
      </el-card>

      <el-card shadow="never" class="similar-card similar-card--case">
        <template #header>{{ $t('ticketMain.similar.caseScope') }}</template>
        <!-- 当前工单自身案例：展示案例状态并提供人工确认/驳回/回退入口 -->
        <div v-if="similarityCase" class="current-case">
          <div class="current-case-header">
            <span class="similar-title">{{ $t('ticketMain.similar.currentCase') }}</span>
            <el-tag :type="getCaseStatusTagType(similarityCase.caseStatus)" size="small">
              {{ formatCaseStatus(similarityCase.caseStatus) }}
            </el-tag>
          </div>
          <div class="similar-meta">
            <span>{{ $t('ticketMain.similar.revision', { n: similarityCase.caseRevision || 1 }) }}</span>
            <span v-if="similarityCase.verifiedBy">{{ $t('ticketMain.similar.verifiedBy', { name: similarityCase.verifiedBy }) }}</span>
            <span v-if="similarityCase.rejectedBy">{{ $t('ticketMain.similar.rejectedBy', { name: similarityCase.rejectedBy }) }}</span>
          </div>
          <div class="similar-meta">{{ $t('ticketMain.index.rootCause') }}：{{ similarityCase.rootCauseSummary || '-' }}</div>
          <div class="similar-meta">{{ $t('ticketMain.detail.solutionShort') }}：{{ similarityCase.solutionSummary || '-' }}</div>
          <div class="similar-meta">{{ formatIndexHint(similarityCase) }}</div>
          <div v-if="allowCaseAction" class="similar-actions">
            <el-button
              v-if="similarityCase.caseStatus !== 'verified'"
              link
              type="success"
              :disabled="!canVerifyCase(similarityCase)"
              :loading="caseActionLoading"
              @click="emitCaseAction('verified')"
              v-hasPermi="['ticket:similarity:case']"
            >
              {{ $t('ticketMain.similar.verifyCase') }}
            </el-button>
            <el-button
              v-if="similarityCase.caseStatus === 'verified'"
              link
              type="warning"
              :loading="caseActionLoading"
              @click="emitCaseAction('draft')"
              v-hasPermi="['ticket:similarity:case']"
            >
              {{ $t('ticketMain.similar.revertDraft') }}
            </el-button>
            <el-button
              v-if="similarityCase.caseStatus !== 'rejected'"
              link
              type="danger"
              :loading="caseActionLoading"
              @click="emitCaseAction('rejected')"
              v-hasPermi="['ticket:similarity:case']"
            >
              {{ $t('ticketMain.similar.rejectCase') }}
            </el-button>
            <el-button
              v-if="similarityCase.caseStatus === 'verified'"
              link
              type="primary"
              :loading="generateReplyLoading"
              @click="emitGenerateReply"
              v-hasPermi="['ticket:similarity:case']"
            >
              {{ $t('ticketMain.similar.generateReply') }}
            </el-button>
            <span v-if="!canVerifyCase(similarityCase) && similarityCase.caseStatus !== 'verified'" class="similar-meta">
              {{ $t('ticketMain.similar.verifyCaseHint') }}
            </span>
          </div>
        </div>
        <el-empty v-if="!caseTickets.length" :description="$t('ticketMain.similar.noCases')" />
        <div v-for="item in caseTickets" :key="`case-${item.ticketId}`" class="similar-item">
          <div class="similar-item-body">
            <div class="similar-title">{{ item.ticketNo || '-' }} {{ item.title || '-' }}</div>
            <div class="similar-meta">
              <span>{{ $t('ticketMain.suggestedReply.similarity', { score: formatPercent(item.score) }) }}</span>
              <span>{{ formatCaseStatus(item.caseStatus) }}</span>
            </div>
            <div class="similar-meta">{{ $t('ticketMain.index.rootCause') }}：{{ item.rootCause || '-' }}</div>
            <div class="similar-actions">
              <el-button link type="primary" @click="openSystemTicketDetail(item)">{{ $t('ticketMain.similar.systemDetail') }}</el-button>
            </div>
          </div>
        </div>
      </el-card>
    </template>
  </div>
</template>

<style scoped>
  .similar-panel {
    min-height: 160px;
  }

  .similar-card--case {
    margin-top: 16px;
  }

  .similar-item {
    padding: 10px 0;
    border-bottom: 1px solid #ebeef5;
  }

  .similar-item:last-child {
    border-bottom: 0;
  }

  .similar-title {
    font-weight: 600;
    color: #303133;
  }

  .similar-meta {
    display: flex;
    flex-wrap: wrap;
    gap: 4px 16px;
    margin-top: 4px;
    color: #909399;
    font-size: 12px;
  }

  /* 操作按钮独占一行，跟随内容左对齐，窄屏下不再与标题争抢横向空间 */
  .similar-actions {
    display: flex;
    flex-wrap: wrap;
    align-items: center;
    gap: 0;
    margin-top: 4px;
  }

  /* 当前工单案例区块：与下方相似候选用分隔线区分 */
  .current-case {
    padding-bottom: 12px;
    margin-bottom: 4px;
    border-bottom: 1px solid #ebeef5;
  }

  .current-case-header {
    display: flex;
    align-items: center;
    gap: 8px;
  }
</style>
