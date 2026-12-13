<template>
  <div class="app-container">
    <el-form :model="queryParams" ref="queryRef" :inline="true">
      <el-form-item :label="$t('ticketPages.statistics.filter.submitTimeRange')">
        <el-date-picker
          v-model="dateRange"
          value-format="YYYY-MM-DD HH:mm:ss"
          type="datetimerange"
          range-separator="-"
          :start-placeholder="$t('ticketPages.statistics.filter.startDate')"
          :end-placeholder="$t('ticketPages.statistics.filter.endDate')"
          :default-time="defaultDateRangeTimes"
        />
      </el-form-item>
      <el-form-item :label="$t('ticketPages.statistics.filter.project')">
        <el-select
          v-model="selectedProjectIds"
          multiple
          clearable
          collapse-tags
          collapse-tags-tooltip
          filterable
          :placeholder="$t('ticketPages.statistics.filter.projectPlaceholder')"
          style="width: 260px"
          @change="handleProjectChange"
        >
          <el-option
            v-for="item in projectOptions"
            :key="item.projectId"
            :label="item.projectName"
            :value="item.projectId"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketPages.statistics.filter.module')">
        <el-select
          v-model="selectedModuleIds"
          multiple
          clearable
          collapse-tags
          collapse-tags-tooltip
          filterable
          :placeholder="selectedProjectIds.length ? $t('ticketPages.statistics.filter.modulePlaceholder') : $t('ticketPages.statistics.filter.selectProjectFirst')"
          style="width: 280px"
        >
          <el-option
            v-for="item in moduleOptions"
            :key="`${item.projectId}-${item.moduleId}`"
            :label="formatModuleOptionLabel(item)"
            :value="item.moduleId"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketPages.statistics.filter.moduleCode')">
        <el-select
          v-model="selectedModuleCodes"
          multiple
          clearable
          collapse-tags
          collapse-tags-tooltip
          filterable
          :placeholder="$t('ticketPages.statistics.filter.moduleCodePlaceholder')"
          style="width: 240px"
        >
          <el-option
            v-for="item in moduleCodeOptions"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketPages.statistics.filter.issueType')">
        <el-select
          v-model="selectedIssueTypeIds"
          multiple
          clearable
          collapse-tags
          collapse-tags-tooltip
          filterable
          :placeholder="$t('ticketPages.statistics.filter.issueTypePlaceholder')"
          style="width: 240px"
        >
          <el-option
            v-for="item in issueTypeOptions"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketPages.statistics.filter.problemPattern')">
        <el-select
          v-model="selectedProblemPatternCodes"
          multiple
          clearable
          collapse-tags
          collapse-tags-tooltip
          filterable
          :placeholder="$t('ticketPages.statistics.filter.problemPatternPlaceholder')"
          style="width: 260px"
        >
          <el-option
            v-for="item in problemPatternOptions"
            :key="item.value"
            :label="item.label"
            :value="item.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('ticketPages.statistics.filter.granularity')">
        <el-segmented v-model="trendGranularity" :options="trendGranularityOptions" />
      </el-form-item>
      <el-form-item v-if="trendGranularity === 'week'" :label="$t('ticketPages.statistics.filter.weekBucket')">
        <el-segmented v-model="weekBucketMode" :options="weekBucketModeOptions" />
      </el-form-item>
      <el-form-item :label="$t('ticketPages.statistics.filter.statisticsMode')">
        <el-segmented v-model="statisticsMode" :options="statisticsModeOptions" />
      </el-form-item>
      <el-form-item :label="$t('ticketPages.statistics.filter.dataScope')">
        <el-segmented v-model="automationScopeOnly" :options="automationScopeOptions" />
      </el-form-item>
      <el-form-item :label="$t('ticketPages.statistics.filter.statView')">
        <el-segmented v-model="includeExcluded" :options="includeExcludedOptions" />
      </el-form-item>
      <el-form-item v-if="metricDefinitions.metrics?.length" :label="$t('ticketPages.statistics.filter.customTrend')">
        <el-select v-model="selectedMetricCodes" multiple clearable collapse-tags :placeholder="$t('ticketPages.statistics.filter.selectMetrics')" style="width: 280px">
          <el-option v-for="item in metricDefinitions.metrics" :key="item.metricCode" :label="item.label" :value="item.metricCode" />
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">{{ $t('common.button.search') }}</el-button>
        <el-button icon="Refresh" @click="resetQuery">{{ $t('common.button.reset') }}</el-button>
        <el-button icon="Setting" @click="blockConfigOpen = true">{{ $t('ticketPages.statistics.action.displayConfig') }}</el-button>
        <el-button icon="Timer" @click="openTimeConfigDialog" v-hasPermi="['ticket:statistics:timeConfig']">{{ $t('ticketPages.statistics.action.timeConfig') }}</el-button>
      </el-form-item>
    </el-form>

    <el-row :gutter="16" class="mb16">
      <el-col :span="6">
        <el-card shadow="never">
          <div class="metric-label">{{ $t('ticketPages.statistics.metric.total') }}</div>
          <div class="metric-value">{{ overview.total || 0 }}</div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never">
          <div class="metric-label">{{ $t('ticketPages.statistics.metric.newCount') }}</div>
          <div class="metric-value">{{ overview.newCount || 0 }}</div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never">
          <div class="metric-label">{{ $t('ticketPages.statistics.metric.processedInNew') }}</div>
          <div class="metric-value">{{ overview.processedInNewCount || 0 }}</div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never">
          <div class="metric-label">{{ $t('ticketPages.statistics.metric.processRate') }}</div>
          <div class="metric-value">{{ formatPercent(overview.processRate) }}</div>
        </el-card>
      </el-col>
    </el-row>

    <el-alert
      v-if="statisticsMode === 'snapshot'"
      type="info"
      show-icon
      :closable="false"
      class="mb16"
      :title="$t('ticketPages.statistics.alert.snapshotMode')"
    />

    <el-alert
      v-if="excludedCount > 0 && includeExcluded"
      type="warning"
      show-icon
      :closable="false"
      class="mb16"
    >
      <template #title>
        {{ $t('ticketPages.statistics.alert.excludedFullViewPrefix', { count: excludedCount }) }}
        {{ $t('ticketPages.statistics.alert.excludedFullViewHint') }}
        <el-link type="primary" :underline="false" @click="openExcludedDialog">{{ $t('ticketPages.statistics.action.viewExcluded') }}</el-link>
      </template>
    </el-alert>

    <el-alert
      v-if="excludedCount > 0 && !includeExcluded"
      type="info"
      show-icon
      :closable="false"
      class="mb16"
    >
      <template #title>
        {{ $t('ticketPages.statistics.alert.excludedNotice', { count: excludedCount }) }}
        <el-link type="primary" :underline="false" @click="openExcludedDialog">{{ $t('ticketPages.statistics.action.viewExcluded') }}</el-link>
      </template>
    </el-alert>

    <el-alert
      v-if="timeConfigRangeLabel"
      type="success"
      show-icon
      :closable="false"
      class="mb16"
      :title="$t('ticketPages.statistics.alert.currentTimeRange', { range: timeConfigRangeLabel })"
    />

    <el-alert
      v-for="warning in trendWarnings"
      :key="warning.code || warning.message"
      type="warning"
      show-icon
      :closable="false"
      class="mb16"
      :title="warning.message"
    />

    <el-row :gutter="16" class="stats-block-grid">
      <el-col
        v-for="block in visibleStatisticsBlocks"
        :key="block.key"
        :span="block.span"
        class="stats-block-col"
      >
        <el-card shadow="never">
          <template #header>{{ block.title }}</template>
          <el-table v-loading="loading" :data="getStatisticsBlockRows(block)">
            <el-table-column :label="block.label">
              <template #default="scope">{{ scope.row.__statLabel }}</template>
            </el-table-column>
            <el-table-column :label="block.countLabel" prop="count" width="100" align="center" />
          </el-table>
        </el-card>
      </el-col>
    </el-row>

    <el-row v-show="hasVisibleTrendCharts" :gutter="16" class="trend-chart-grid mt16">
      <el-col
        v-show="isTrendBlockVisible('overallTrend')"
        :xs="24"
        :lg="12"
        class="trend-chart-col"
      >
        <el-card shadow="never">
          <template #header>{{ $t('ticketPages.statistics.trend.overall') }}</template>
          <div ref="overallTrendChartRef" class="trend-chart" />
        </el-card>
      </el-col>
      <el-col
        v-show="isTrendBlockVisible('issueTypeTrend')"
        :xs="24"
        :lg="12"
        class="trend-chart-col"
      >
        <el-card shadow="never">
          <template #header>{{ $t('ticketPages.statistics.trend.issueType') }}</template>
          <div ref="issueTypeTrendChartRef" class="trend-chart" />
        </el-card>
      </el-col>
      <el-col
        v-show="isTrendBlockVisible('processingTrend')"
        :xs="24"
        :lg="12"
        class="trend-chart-col"
      >
        <el-card shadow="never">
          <template #header>{{ $t('ticketPages.statistics.trend.processing') }}</template>
          <div ref="processingTrendChartRef" class="trend-chart" />
        </el-card>
      </el-col>
      <el-col v-for="metric in selectedCustomMetrics" :key="metric.metricCode" :xs="24" :lg="12" class="trend-chart-col">
        <el-card shadow="never">
          <template #header>{{ metric.label }}</template>
          <div :ref="(element) => setCustomMetricChartRef(metric.metricCode, element)" class="trend-chart" />
        </el-card>
      </el-col>
      <el-col v-show="isTrendBlockVisible('moduleTrend')" :xs="24" :lg="12" class="trend-chart-col">
        <el-card shadow="never">
          <template #header>{{ $t('ticketPages.statistics.trend.module') }}</template>
          <div ref="moduleTrendChartRef" class="trend-chart" />
        </el-card>
      </el-col>
      <el-col
        v-show="isTrendBlockVisible('problemPatternTrend')"
        :xs="24"
        :lg="12"
        class="trend-chart-col"
      >
        <el-card shadow="never">
          <template #header>{{ $t('ticketPages.statistics.trend.problemPattern') }}</template>
          <div ref="problemPatternTrendChartRef" class="trend-chart" />
        </el-card>
      </el-col>
    </el-row>

    <el-card v-show="isTrendBlockVisible('trendDetail')" shadow="never" class="mt16">
      <template #header>{{ $t('ticketPages.statistics.trend.detail') }}</template>
      <el-table v-loading="loading" :data="trend.series || []">
        <el-table-column v-if="isTrendDetailColumnVisible('bucket')" :label="$t('ticketPages.statistics.detail.bucket')" prop="bucket" width="140" />
        <el-table-column v-if="isTrendDetailColumnVisible('newCount')" :label="$t('ticketPages.statistics.detail.newCount')" prop="newCount" width="90" align="center" />
        <el-table-column v-if="isTrendDetailColumnVisible('firstRespondedCount')" :label="$t('ticketPages.statistics.detail.firstResponded')" prop="firstRespondedCount" width="90" align="center" />
        <el-table-column v-if="isTrendDetailColumnVisible('processedCount')" :label="$t('ticketPages.statistics.detail.processed')" prop="processedCount" width="90" align="center" />
        <el-table-column v-if="isTrendDetailColumnVisible('processedInNewCount')" :label="$t('ticketPages.statistics.detail.processedInNew')" prop="processedInNewCount" width="110" align="center" />
        <el-table-column v-if="isTrendDetailColumnVisible('processRate')" :label="$t('ticketPages.statistics.metric.processRate')" width="90" align="center">
          <template #default="scope">{{ formatPercent(scope.row.processRate) }}</template>
        </el-table-column>
        <el-table-column v-if="isTrendDetailColumnVisible('resolvedCount')" :label="$t('ticketPages.statistics.detail.resolved')" prop="resolvedCount" width="100" align="center" />
        <el-table-column v-if="isTrendDetailColumnVisible('closedCount')" :label="$t('ticketPages.statistics.detail.closed')" prop="closedCount" width="90" align="center" />
        <el-table-column v-if="isTrendDetailColumnVisible('netIncrease')" :label="$t('ticketPages.statistics.detail.netIncrease')" prop="netIncrease" width="90" align="center" />
        <el-table-column v-if="isTrendDetailColumnVisible('unprocessedBacklog')" :label="$t('ticketPages.statistics.detail.unprocessedBacklog')" prop="unprocessedBacklog" width="110" align="center" />
        <el-table-column v-if="isTrendDetailColumnVisible('openBacklog')" :label="$t('ticketPages.statistics.detail.openBacklog')" prop="openBacklog" width="110" align="center" />
        <el-table-column v-if="isTrendDetailColumnVisible('avgFirstResponseSeconds')" :label="$t('ticketPages.statistics.detail.avgFirstResponse')" width="130" align="center">
          <template #default="scope">{{ formatSeconds(scope.row.avgFirstResponseSeconds) }}</template>
        </el-table-column>
        <el-table-column v-if="isTrendDetailColumnVisible('avgFirstProcessSeconds')" :label="$t('ticketPages.statistics.detail.avgFirstProcess')" width="130" align="center">
          <template #default="scope">{{ formatSeconds(scope.row.avgFirstProcessSeconds) }}</template>
        </el-table-column>
        <el-table-column v-if="isTrendDetailColumnVisible('problemPatternCounts')" :label="$t('ticketPages.statistics.detail.topProblemPattern')" min-width="220" show-overflow-tooltip>
          <template #default="scope">{{ formatTopRows(scope.row.problemPatternCounts) }}</template>
        </el-table-column>
        <el-table-column v-if="isTrendDetailColumnVisible('moduleCounts')" :label="$t('ticketPages.statistics.detail.topModule')" min-width="180" show-overflow-tooltip>
          <template #default="scope">{{ formatTopRows(scope.row.moduleCounts) }}</template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog :title="$t('ticketPages.statistics.blockConfig.title')" v-model="blockConfigOpen" width="560px" append-to-body>
      <div class="config-section-title">{{ $t('ticketPages.statistics.blockConfig.summarySection') }}</div>
      <el-checkbox-group v-model="visibleStatisticsBlockKeys" class="statistics-block-config">
        <el-checkbox v-for="item in statisticsBlockOptions" :key="item.key" :label="item.key">
          {{ item.title }}
        </el-checkbox>
      </el-checkbox-group>
      <el-divider />
      <div class="config-section-title">{{ $t('ticketPages.statistics.blockConfig.trendSection') }}</div>
      <el-checkbox-group v-model="visibleTrendBlockKeys" class="statistics-block-config">
        <el-checkbox v-for="item in trendBlockOptions" :key="item.key" :label="item.key">
          {{ item.title }}
        </el-checkbox>
      </el-checkbox-group>
      <el-divider />
      <div class="config-section-title">{{ $t('ticketPages.statistics.blockConfig.detailSection') }}</div>
      <el-checkbox-group v-model="visibleTrendDetailColumnKeys" class="statistics-block-config">
        <el-checkbox
          v-for="item in trendDetailColumnOptions"
          :key="item.key"
          :label="item.key"
          :disabled="item.required"
        >
          {{ item.title }}
        </el-checkbox>
      </el-checkbox-group>
      <template #footer>
        <el-button @click="resetStatisticsBlockConfig">{{ $t('ticketPages.statistics.blockConfig.resetDefault') }}</el-button>
        <el-button type="primary" @click="saveStatisticsBlockConfig">{{ $t('common.button.save') }}</el-button>
      </template>
    </el-dialog>

    <!-- 时间口径设置弹窗：维护统计页默认查询区间与周趋势分桶（保存后全员生效） -->
    <el-dialog :title="$t('ticketPages.statistics.timeConfig.title')" v-model="timeConfigDialogOpen" width="620px" append-to-body destroy-on-close>
      <el-form :model="timeConfigForm" :label-width="labelWidth">
        <el-form-item :label="$t('ticketPages.statistics.timeConfig.defaultRange')">
          <el-radio-group v-model="timeConfigForm.defaultRangeMode">
            <el-radio value="business_week">{{ $t('ticketPages.statistics.timeConfig.businessWeek') }}</el-radio>
            <el-radio value="rolling_days">{{ $t('ticketPages.statistics.timeConfig.rollingDays') }}</el-radio>
          </el-radio-group>
          <div class="config-tip">{{ $t('ticketPages.statistics.timeConfig.defaultRangeTip') }}</div>
        </el-form-item>
        <template v-if="timeConfigForm.defaultRangeMode === 'rolling_days'">
          <el-form-item :label="$t('ticketPages.statistics.timeConfig.rollingDays')">
            <el-input-number v-model="timeConfigForm.rollingDays" :min="1" :max="366" controls-position="right" style="width: 180px" />
            <div class="config-tip">{{ $t('ticketPages.statistics.timeConfig.rollingDaysTip') }}</div>
          </el-form-item>
        </template>
        <template v-else>
          <el-form-item :label="$t('ticketPages.statistics.timeConfig.weekStart')">
            <el-select v-model="timeConfigForm.businessWeekStartWeekday" style="width: 120px">
              <el-option v-for="(name, idx) in weekdayNames" :key="idx + 1" :label="name" :value="idx + 1" />
            </el-select>
            <el-time-picker v-model="timeConfigForm.businessWeekStartTime" format="HH:mm:ss" value-format="HH:mm:ss" placeholder="18:00:00" style="width: 130px; margin-left: 8px" />
          </el-form-item>
          <el-form-item :label="$t('ticketPages.statistics.timeConfig.defaultWindow')">
            <el-radio-group v-model="timeConfigForm.businessWeekDefaultWindow">
              <el-radio value="current">{{ $t('ticketPages.statistics.timeConfig.currentWeek') }}</el-radio>
              <el-radio value="previous_completed">{{ $t('ticketPages.statistics.timeConfig.previousCompletedWeek') }}</el-radio>
            </el-radio-group>
          </el-form-item>
        </template>
        <el-form-item :label="$t('ticketPages.statistics.filter.weekBucket')">
          <el-radio-group v-model="timeConfigForm.trendWeekBucketMode">
            <el-radio value="business_week">{{ $t('ticketPages.statistics.timeConfig.byBusinessWeek') }}</el-radio>
            <el-radio value="calendar_week">{{ $t('ticketPages.statistics.timeConfig.byCalendarWeek') }}</el-radio>
          </el-radio-group>
          <div class="config-tip">{{ $t('ticketPages.statistics.timeConfig.weekBucketTip') }}</div>
        </el-form-item>
        <el-alert type="info" :closable="false" show-icon
          :title="$t('ticketPages.statistics.timeConfig.currentRange', { range: timeConfigRangeLabel || $t('ticketPages.statistics.timeConfig.notLoaded') })" />
      </el-form>
      <template #footer>
        <el-button @click="timeConfigDialogOpen = false">{{ $t('common.button.cancel') }}</el-button>
        <el-button type="primary" :loading="timeConfigSaving" @click="saveTimeConfig">{{ $t('common.button.save') }}</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="excludedDialogOpen" :title="$t('ticketPages.statistics.excluded.title')" width="900px" append-to-body>
      <el-table v-loading="excludedLoading" :data="excludedRows" border max-height="480">
        <el-table-column :label="$t('ticketPages.columns.ticketNo')" prop="ticketNo" width="190" show-overflow-tooltip />
        <el-table-column :label="$t('ticketPages.columns.title')" prop="title" min-width="220" show-overflow-tooltip />
        <el-table-column :label="$t('ticketPages.columns.moduleName')" prop="moduleName" width="140" show-overflow-tooltip />
        <el-table-column :label="$t('ticketPages.columns.submitTime')" prop="submitTime" width="170" />
        <el-table-column :label="$t('ticketPages.statistics.excluded.excludedAt')" prop="statisticsExcludedAt" width="170" />
        <el-table-column :label="$t('ticketPages.statistics.excluded.operator')" prop="statisticsExcludedBy" width="120" />
      </el-table>
      <pagination
        v-show="excludedTotal > 0"
        v-model:page="excludedQuery.pageNum"
        v-model:limit="excludedQuery.pageSize"
        :total="excludedTotal"
        @pagination="loadExcludedTickets"
      />
      <template #footer>
        <el-button @click="excludedDialogOpen = false">{{ $t('common.button.close') }}</el-button>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="TicketStatistics">
  import { ElMessage } from 'element-plus';
  import {
    getTicketStatClassificationOptions,
    getTicketStatistics,
    getTicketStatisticMetricDefinitions,
    getTicketStatisticsTimeConfig,
    getTicketStatisticsTrend,
    getTicketWorkflow,
    listStatisticsExcludedTickets,
    listTicketModuleOptions,
    saveTicketStatisticsTimeConfig,
    listTicketProjectOptions,
  } from '@/api/ticket/ticket';
  import { getOptionLabel, sourceOptions } from '../constants';
  import { getCurrentUserConfig, saveCurrentUserConfig } from '@/api/system/userConfig';
  import * as echarts from 'echarts';
  import { useI18n } from 'vue-i18n';

  const { proxy } = getCurrentInstance();
  const { t } = useI18n();
  // 表单标签宽度：中文较宽、英文较窄，按语言自适应（响应式跟随 locale 切换）
  const labelWidth = computed(() => (proxy?.$i18n?.locale === 'en' ? '160px' : '130px'));
  // 业务周起始星期选项（跟随语言）
  const weekdayNames = computed(() => [
    t('ticketPages.statistics.weekday.mon'),
    t('ticketPages.statistics.weekday.tue'),
    t('ticketPages.statistics.weekday.wed'),
    t('ticketPages.statistics.weekday.thu'),
    t('ticketPages.statistics.weekday.fri'),
    t('ticketPages.statistics.weekday.sat'),
    t('ticketPages.statistics.weekday.sun'),
  ]);
  const loading = ref(false);
  const dateRange = ref([]);
  const defaultDateRangeTimes = [new Date(2000, 0, 1, 0, 0, 0), new Date(2000, 0, 1, 23, 59, 59)];
  const overview = ref({});
  const trend = ref({ series: [] });
  const projectOptions = ref([]);
  const moduleOptions = ref([]);
  const moduleCodeOptions = ref([]);
  const selectedProjectIds = ref([]);
  // 上一次项目选中集合的快照：项目变更时据此做增/减 diff（减少项目时只剔除对应模块）
  const selectedProjectIdsBeforeChange = ref([]);
  const selectedModuleIds = ref([]);
  const selectedModuleCodes = ref([]);
  const selectedIssueTypeIds = ref([]);
  const selectedProblemPatternCodes = ref([]);
  const trendGranularity = ref('week');
  const weekBucketMode = ref('calendar_week');
  const statisticsMode = ref('realtime');
  const automationScopeOnly = ref(true);
  // 统计视角：false=排除后（默认，剔除管理员标记的统计排除工单），true=全量（包含）
  const includeExcluded = ref(false);
  const excludedCount = ref(0);
  const excludedDialogOpen = ref(false);
  const excludedLoading = ref(false);
  const excludedRows = ref([]);
  const excludedTotal = ref(0);
  const excludedQuery = ref({ pageNum: 1, pageSize: 20 });
  const timeConfigPayload = ref(null);
  const timeConfigRangeLabel = ref('');
  // 时间口径设置弹窗状态（需 ticket:statistics:timeConfig 权限）
  const timeConfigDialogOpen = ref(false);
  const timeConfigSaving = ref(false);
  const timeConfigForm = ref(createTimeConfigForm());
  const issueTypeOptions = ref([]);
  const workflowStatusOptions = ref([]);
  const rootCauseTypeOptions = ref([]);
  const solutionTypeOptions = ref([]);
  const resolutionOptions = ref([]);
  const problemPatternOptions = ref([]);
  const blockConfigOpen = ref(false);
  const overallTrendChartRef = ref(null);
  const issueTypeTrendChartRef = ref(null);
  const metricDefinitions = ref({ metrics: [] });
  const selectedMetricCodes = ref([]);
  const customMetricChartRefs = {};
  const processingTrendChartRef = ref(null);
  const moduleTrendChartRef = ref(null);
  const problemPatternTrendChartRef = ref(null);
  const trendChartInstances = {};
  const queryParams = ref({
    beginTime: undefined,
    endTime: undefined,
  });
  // label/title 用 getter 在访问时实时翻译，保证切换语言后无需刷新即可生效
  const trendGranularityOptions = [
    { get label() { return t('ticketPages.statistics.granularity.day'); }, value: 'day' },
    { get label() { return t('ticketPages.statistics.granularity.week'); }, value: 'week' },
    { get label() { return t('ticketPages.statistics.granularity.month'); }, value: 'month' },
  ];
  const weekBucketModeOptions = [
    { get label() { return t('ticketPages.statistics.weekBucket.calendar'); }, value: 'calendar_week' },
    { get label() { return t('ticketPages.statistics.weekBucket.business'); }, value: 'business_week' },
  ];
  const statisticsModeOptions = [
    { get label() { return t('ticketPages.statistics.mode.realtime'); }, value: 'realtime' },
    { get label() { return t('ticketPages.statistics.mode.snapshot'); }, value: 'snapshot' },
  ];
  const automationScopeOptions = [
    { get label() { return t('ticketPages.statistics.scope.focused'); }, value: true },
    { get label() { return t('ticketPages.statistics.scope.all'); }, value: false },
  ];
  const includeExcludedOptions = [
    { get label() { return t('ticketPages.statistics.view.excluded'); }, value: false },
    { get label() { return t('ticketPages.statistics.view.full'); }, value: true },
  ];
  const trendBlockOptions = [
    { key: 'overallTrend', get title() { return t('ticketPages.statistics.trendBlock.overall'); } },
    { key: 'issueTypeTrend', get title() { return t('ticketPages.statistics.trendBlock.issueType'); } },
    { key: 'processingTrend', get title() { return t('ticketPages.statistics.trendBlock.processing'); } },
    { key: 'moduleTrend', get title() { return t('ticketPages.statistics.trendBlock.module'); } },
    { key: 'problemPatternTrend', get title() { return t('ticketPages.statistics.trendBlock.problemPattern'); } },
    { key: 'trendDetail', get title() { return t('ticketPages.statistics.trendBlock.detail'); } },
  ];
  const statisticsBlockConfigVersion = 2;
  const trendBlockKeysAddedInV2 = ['processingTrend'];

  const statisticsBlockOptions = [
    {
      key: 'status',
      get title() { return t('ticketPages.statistics.block.status'); },
      dataKey: 'statusCounts',
      get label() { return t('ticketPages.statistics.block.statusLabel'); },
      get countLabel() { return t('ticketPages.statistics.block.countLabel'); },
      span: 8,
      format: (row) => getOptionLabel(workflowStatusOptions.value, row.status),
    },
    {
      key: 'module',
      get title() { return t('ticketPages.statistics.block.module'); },
      dataKey: 'moduleCounts',
      get label() { return t('ticketPages.statistics.block.moduleLabel'); },
      get countLabel() { return t('ticketPages.statistics.block.countLabel'); },
      span: 8,
      format: (row) => row.module || t('ticketPages.statistics.notFilled'),
    },
    {
      key: 'assignee',
      get title() { return t('ticketPages.statistics.block.assignee'); },
      dataKey: 'assigneeCounts',
      get label() { return t('ticketPages.statistics.block.assigneeLabel'); },
      get countLabel() { return t('ticketPages.statistics.block.countLabel'); },
      span: 8,
      format: (row) => row.userName || t('ticketPages.statistics.unassigned'),
    },
    {
      key: 'category',
      get title() { return t('ticketPages.statistics.block.category'); },
      dataKey: 'categoryCounts',
      get label() { return t('ticketPages.statistics.block.categoryLabel'); },
      get countLabel() { return t('ticketPages.statistics.block.countLabel'); },
      span: 8,
      format: (row) => row.category || t('ticketPages.statistics.notFilled'),
    },
    {
      key: 'rootCause',
      get title() { return t('ticketPages.statistics.block.rootCause'); },
      dataKey: 'rootCauseCounts',
      get label() { return t('ticketPages.statistics.block.rootCauseLabel'); },
      get countLabel() { return t('ticketPages.statistics.block.countLabel'); },
      span: 8,
      format: (row) => row.rootCause || t('ticketPages.statistics.notFilled'),
    },
    {
      key: 'transition',
      get title() { return t('ticketPages.statistics.block.transition'); },
      dataKey: 'transitionCounts',
      get label() { return t('ticketPages.statistics.block.transitionLabel'); },
      get countLabel() { return t('ticketPages.statistics.block.timesLabel'); },
      span: 8,
      format: (row) => formatTransition(row),
    },
    {
      key: 'source',
      get title() { return t('ticketPages.statistics.block.source'); },
      dataKey: 'sourceCounts',
      get label() { return t('ticketPages.statistics.block.sourceLabel'); },
      get countLabel() { return t('ticketPages.statistics.block.countLabel'); },
      span: 12,
      format: (row) => getOptionLabel(sourceOptions, row.source),
    },
    {
      key: 'priority',
      get title() { return t('ticketPages.statistics.block.priority'); },
      dataKey: 'priorityCounts',
      get label() { return t('ticketPages.statistics.block.priorityLabel'); },
      get countLabel() { return t('ticketPages.statistics.block.countLabel'); },
      span: 12,
      format: (row) => row.priority || t('ticketPages.statistics.notFilled'),
    },
    {
      key: 'issueType',
      get title() { return t('ticketPages.statistics.block.issueType'); },
      dataKey: 'issueTypeCounts',
      get label() { return t('ticketPages.statistics.block.issueTypeLabel'); },
      get countLabel() { return t('ticketPages.statistics.block.countLabel'); },
      span: 8,
      format: (row) => formatIssueType(row),
    },
    {
      key: 'rootCauseType',
      get title() { return t('ticketPages.statistics.block.rootCauseType'); },
      dataKey: 'rootCauseTypeCounts',
      get label() { return t('ticketPages.statistics.block.rootCauseTypeLabel'); },
      get countLabel() { return t('ticketPages.statistics.block.countLabel'); },
      span: 8,
      format: (row) => getStatOptionLabel(rootCauseTypeOptions, row.rootCauseType),
    },
    {
      key: 'solutionType',
      get title() { return t('ticketPages.statistics.block.solutionType'); },
      dataKey: 'solutionTypeCounts',
      get label() { return t('ticketPages.statistics.block.solutionTypeLabel'); },
      get countLabel() { return t('ticketPages.statistics.block.countLabel'); },
      span: 12,
      format: (row) => getStatOptionLabel(solutionTypeOptions, row.solutionType),
    },
    {
      key: 'resolution',
      get title() { return t('ticketPages.statistics.block.resolution'); },
      dataKey: 'resolutionCounts',
      get label() { return t('ticketPages.statistics.block.resolutionLabel'); },
      get countLabel() { return t('ticketPages.statistics.block.countLabel'); },
      span: 12,
      format: (row) => formatResolution(row),
    },
    {
      key: 'problemPattern',
      get title() { return t('ticketPages.statistics.block.problemPattern'); },
      dataKey: 'problemPatternCounts',
      get label() { return t('ticketPages.statistics.block.problemPatternLabel'); },
      get countLabel() { return t('ticketPages.statistics.block.countLabel'); },
      span: 12,
      format: (row) => formatProblemPattern(row),
    },
  ];
  const defaultStatisticsBlockKeys = statisticsBlockOptions.map((item) => item.key);
  const defaultTrendBlockKeys = trendBlockOptions.map((item) => item.key);
  const trendDetailColumnOptions = [
    { key: 'bucket', get title() { return t('ticketPages.statistics.detail.bucket'); }, required: true },
    { key: 'newCount', get title() { return t('ticketPages.statistics.detail.newCount'); } },
    { key: 'firstRespondedCount', get title() { return t('ticketPages.statistics.detail.firstResponded'); } },
    { key: 'processedCount', get title() { return t('ticketPages.statistics.detail.processed'); } },
    { key: 'processedInNewCount', get title() { return t('ticketPages.statistics.detail.processedInNew'); } },
    { key: 'processRate', get title() { return t('ticketPages.statistics.metric.processRate'); } },
    { key: 'resolvedCount', get title() { return t('ticketPages.statistics.detail.resolved'); } },
    { key: 'closedCount', get title() { return t('ticketPages.statistics.detail.closed'); } },
    { key: 'netIncrease', get title() { return t('ticketPages.statistics.detail.netIncrease'); } },
    { key: 'unprocessedBacklog', get title() { return t('ticketPages.statistics.detail.unprocessedBacklog'); } },
    { key: 'openBacklog', get title() { return t('ticketPages.statistics.detail.openBacklog'); } },
    { key: 'avgFirstResponseSeconds', get title() { return t('ticketPages.statistics.detail.avgFirstResponse'); } },
    { key: 'avgFirstProcessSeconds', get title() { return t('ticketPages.statistics.detail.avgFirstProcess'); } },
    { key: 'problemPatternCounts', get title() { return t('ticketPages.statistics.detail.topProblemPattern'); } },
    { key: 'moduleCounts', get title() { return t('ticketPages.statistics.detail.topModule'); } },
  ];
  const defaultTrendDetailColumnKeys = trendDetailColumnOptions.map((item) => item.key);
  const visibleStatisticsBlockKeys = ref([...defaultStatisticsBlockKeys]);
  const visibleTrendBlockKeys = ref([...defaultTrendBlockKeys]);
  const visibleTrendDetailColumnKeys = ref([...defaultTrendDetailColumnKeys]);
  const visibleStatisticsBlocks = computed(() => {
    const visibleKeys = new Set(visibleStatisticsBlockKeys.value);
    return statisticsBlockOptions.filter((item) => visibleKeys.has(item.key));
  });
  const visibleTrendBlockKeySet = computed(() => new Set(visibleTrendBlockKeys.value));
  const visibleTrendDetailColumnKeySet = computed(
    () => new Set(normalizeTrendDetailColumnKeys(visibleTrendDetailColumnKeys.value))
  );
  const trendWarnings = computed(() =>
    Array.isArray(trend.value?.warnings) ? trend.value.warnings.filter((item) => item?.message) : []
  );
  const hasVisibleTrendCharts = computed(
    () =>
      isTrendBlockVisible('overallTrend') ||
      isTrendBlockVisible('issueTypeTrend') ||
      isTrendBlockVisible('processingTrend') ||
      isTrendBlockVisible('moduleTrend') ||
      isTrendBlockVisible('problemPatternTrend') ||
      selectedCustomMetrics.value.length > 0
  );

  function getStatistics() {
    loading.value = true;
    const params = buildQueryParams();
    Promise.all([getTicketStatistics(params), getTicketStatisticsTrend(params)])
      .then(([overviewResponse, trendResponse]) => {
        overview.value = overviewResponse.data || {};
        trend.value = trendResponse.data || { series: [] };
        // excludedCount 两接口同口径返回，overview 优先；全量视角下后端返回 0
        excludedCount.value = Number(overview.value.excludedCount || 0);
        nextTick(() => renderTrendCharts());
      })
      .finally(() => {
        loading.value = false;
      });
  }

  /** 打开已排除工单弹窗并加载第一页。 */
  function openExcludedDialog() {
    excludedDialogOpen.value = true;
    excludedQuery.value.pageNum = 1;
    loadExcludedTickets();
  }

  /** 分页加载被统计排除的工单列表。 */
  function loadExcludedTickets() {
    excludedLoading.value = true;
    const params = {
      pageNum: excludedQuery.value.pageNum,
      pageSize: excludedQuery.value.pageSize,
    };
    if (dateRange.value && dateRange.value.length === 2) {
      params.beginTime = dateRange.value[0];
      params.endTime = dateRange.value[1];
    }
    listStatisticsExcludedTickets(params)
      .then((response) => {
        const data = response.data || {};
        excludedRows.value = Array.isArray(data.rows) ? data.rows : [];
        excludedTotal.value = Number(data.total || 0);
      })
      .finally(() => {
        excludedLoading.value = false;
      });
  }

  /**
   * 获取统计汇总块表格行，并按最终展示文案合并数量。
   * 后端同一业务含义可能因空值、占位值或 code/name 混用拆成多行，
   * 这里以用户看到的标签为准聚合，避免“未填写”“POS客户端支付”等重复展示。
   * @param {object} block 汇总块配置，包含 dataKey 和 format 方法
   * @returns {Array<object>} 合并后的统计行
   */
  function getStatisticsBlockRows(block) {
    const rows = Array.isArray(overview.value?.[block.dataKey]) ? overview.value[block.dataKey] : [];
    const rowMap = new Map();
    rows.forEach((row) => {
      const statLabel = normalizeStatisticsBlockLabel(block.format(row));
      const existing = rowMap.get(statLabel);
      if (existing) {
        existing.count = Number(existing.count || 0) + Number(row.count || 0);
        return;
      }
      rowMap.set(statLabel, {
        ...row,
        __statLabel: statLabel,
        count: Number(row.count || 0),
      });
    });
    return Array.from(rowMap.values());
  }

  /**
   * 归一化统计汇总块的展示标签。
   * @param {string} value 原始展示文案
   * @returns {string} 去空白后的展示文案，空值统一为未填写
   */
  function normalizeStatisticsBlockLabel(value) {
    return String(value || '').trim() || t('ticketPages.statistics.notFilled');
  }

  function buildQueryParams() {
    return {
      ...queryParams.value,
      granularity: trendGranularity.value,
      statisticsMode: statisticsMode.value,
      automationScopeOnly: automationScopeOnly.value,
      includeExcluded: includeExcluded.value,
      weekBucketMode: trendGranularity.value === 'week' ? weekBucketMode.value : undefined,
      projectIds: selectedProjectIds.value.length ? selectedProjectIds.value.join(',') : undefined,
      moduleIds: selectedModuleIds.value.length ? selectedModuleIds.value.join(',') : undefined,
      moduleCodes: selectedModuleCodes.value.length
        ? selectedModuleCodes.value.join(',')
        : undefined,
      issueTypeIds: selectedIssueTypeIds.value.length
        ? selectedIssueTypeIds.value.join(',')
        : undefined,
      problemPatternCodes: selectedProblemPatternCodes.value.length
        ? selectedProblemPatternCodes.value.join(',')
        : undefined,
      metricCodes: selectedMetricCodes.value.length ? selectedMetricCodes.value.join(',') : undefined,
    };
  }

  function normalizeStatOptions(items = []) {
    return (Array.isArray(items) ? items : [])
      .map((item) => ({
        value: String(item.value || item.code || '').trim(),
        label: String(item.label || item.name || item.value || item.code || '').trim(),
      }))
      .filter((item) => item.value);
  }

  function loadStatClassificationOptions() {
    getTicketStatClassificationOptions().then((response) => {
      const config = response.data || {};
      issueTypeOptions.value = normalizeStatOptions(config.issueTypes);
      rootCauseTypeOptions.value = normalizeStatOptions(config.rootCauseTypes);
      solutionTypeOptions.value = normalizeStatOptions(config.solutionTypes);
      resolutionOptions.value = normalizeStatOptions(config.resolutions);
      problemPatternOptions.value = normalizeStatOptions(config.problemPatterns);
    });
  }

  function normalizeStatisticsBlockKeys(value) {
    const rawKeys = Array.isArray(value?.visibleBlocks) ? value.visibleBlocks : value;
    const validKeys = new Set(statisticsBlockOptions.map((item) => item.key));
    const normalized = (Array.isArray(rawKeys) ? rawKeys : defaultStatisticsBlockKeys)
      .map((item) => String(item || '').trim())
      .filter((item) => validKeys.has(item));
    return normalized.length ? normalized : [...defaultStatisticsBlockKeys];
  }

  function normalizeTrendBlockKeys(value) {
    const rawKeys = Array.isArray(value?.visibleTrendBlocks) ? value.visibleTrendBlocks : value;
    const validKeys = new Set(trendBlockOptions.map((item) => item.key));
    const normalized = (Array.isArray(rawKeys) ? rawKeys : defaultTrendBlockKeys)
      .map((item) => String(item || '').trim())
      .filter((item) => validKeys.has(item));
    const result = normalized.length ? normalized : [...defaultTrendBlockKeys];
    const configVersion = Number(value?.configVersion || 1);
    if (!Array.isArray(value) && configVersion >= statisticsBlockConfigVersion) {
      return result;
    }
    // 兼容历史用户显示配置：旧配置保存时不存在新增趋势项，需要默认补齐一次。
    trendBlockKeysAddedInV2.forEach((key) => {
      if (validKeys.has(key) && !result.includes(key)) {
        result.push(key);
      }
    });
    return result;
  }

  function loadStatisticsBlockConfig() {
    return getCurrentUserConfig('ticket', 'ticket_statistics_blocks')
      .then((response) => {
        const configValue = response.data?.configValue;
        visibleStatisticsBlockKeys.value = normalizeStatisticsBlockKeys(configValue);
        visibleTrendBlockKeys.value = normalizeTrendBlockKeys(configValue);
      })
      .catch(() => {
        visibleStatisticsBlockKeys.value = [...defaultStatisticsBlockKeys];
        visibleTrendBlockKeys.value = [...defaultTrendBlockKeys];
      });
  }

  function normalizeTrendDetailColumnKeys(value) {
    const validKeys = new Set(trendDetailColumnOptions.map((item) => item.key));
    const rawKeys = Array.isArray(value?.visibleColumns) ? value.visibleColumns : value;
    const normalized = (Array.isArray(rawKeys) ? rawKeys : defaultTrendDetailColumnKeys)
      .map((item) => String(item || '').trim())
      .filter((item) => validKeys.has(item));
    const result = normalized.length ? normalized : [...defaultTrendDetailColumnKeys];
    if (!result.includes('bucket')) {
      result.unshift('bucket');
    }
    return result;
  }

  function loadTrendDetailColumnConfig() {
    return getCurrentUserConfig('ticket', 'ticket_statistics_detail_columns')
      .then((response) => {
        visibleTrendDetailColumnKeys.value = normalizeTrendDetailColumnKeys(response.data?.configValue);
      })
      .catch(() => {
        visibleTrendDetailColumnKeys.value = [...defaultTrendDetailColumnKeys];
      });
  }

  function saveStatisticsBlockConfig() {
    visibleStatisticsBlockKeys.value = normalizeStatisticsBlockKeys(
      visibleStatisticsBlockKeys.value
    );
    visibleTrendBlockKeys.value = normalizeTrendBlockKeys(visibleTrendBlockKeys.value);
    visibleTrendDetailColumnKeys.value = normalizeTrendDetailColumnKeys(
      visibleTrendDetailColumnKeys.value
    );
    Promise.all([
      saveCurrentUserConfig({
        configType: 'ticket',
        configKey: 'ticket_statistics_blocks',
        configValue: {
          configVersion: statisticsBlockConfigVersion,
          visibleBlocks: visibleStatisticsBlockKeys.value,
          visibleTrendBlocks: visibleTrendBlockKeys.value,
        },
        remark: t('ticketPages.statistics.configRemarkBlocks'),
      }),
      saveCurrentUserConfig({
        configType: 'ticket',
        configKey: 'ticket_statistics_detail_columns',
        configValue: {
          visibleColumns: visibleTrendDetailColumnKeys.value,
        },
        remark: t('ticketPages.statistics.configRemarkDetailColumns'),
      }),
    ]).then(() => {
      blockConfigOpen.value = false;
      nextTick(() => {
        renderTrendCharts();
        resizeTrendCharts();
      });
      proxy.$modal.msgSuccess(t('ticketPages.statistics.saveSuccess'));
    });
  }

  function resetStatisticsBlockConfig() {
    visibleStatisticsBlockKeys.value = [...defaultStatisticsBlockKeys];
    visibleTrendBlockKeys.value = [...defaultTrendBlockKeys];
    visibleTrendDetailColumnKeys.value = [...defaultTrendDetailColumnKeys];
    nextTick(() => {
      renderTrendCharts();
      resizeTrendCharts();
    });
  }

  function loadProjectOptions() {
    return listTicketProjectOptions().then((response) => {
      projectOptions.value = response.data || [];
    });
  }

  // 全量模块缓存：模块Code 候选始终基于全量构建（与项目选择独立），避免重复请求
  let allModulesCache = null;
  async function ensureAllModules() {
    if (!allModulesCache) {
      const response = await listTicketModuleOptions({});
      allModulesCache = response.data || [];
    }
    return allModulesCache;
  }

  async function loadModuleOptions(projectIds = [], currentValues = {}) {
    const ids = Array.isArray(projectIds) ? projectIds.filter(Boolean) : [];
    // 全量列表只拉一次（模块Code 候选恒定全量）；按项目收敛的模块候选按需并发拉取
    const [allModules, responses] = await Promise.all([
      ensureAllModules(),
      Promise.all(
        ids.length
          ? ids.map((projectId) => listTicketModuleOptions({ projectId }))
          : [Promise.resolve({ data: allModulesCache || (await ensureAllModules()) })]
      ),
    ]);
    const moduleMap = new Map();
    responses.forEach((response) => {
      (response.data || []).forEach((item) => {
        const key = `${item.projectId || ''}-${item.moduleId}`;
        if (item.moduleId && !moduleMap.has(key)) {
          moduleMap.set(key, item);
        }
      });
    });
    let options = Array.from(moduleMap.values());
    // 空态规则（与工单列表页一致）：未选项目且模块条件为空时不展示候选，引导先选项目；
    // 未选项目但条件有值（如先选条件后清空项目）时回退全量候选，避免已选项变成孤儿值
    const hasSelectedValues = Array.isArray(currentValues.moduleIds) && currentValues.moduleIds.length > 0;
    if (ids.length === 0 && !hasSelectedValues) {
      options = [];
    }
    moduleOptions.value = options;
    // 模块Code 候选始终基于全量模块构建，不随项目选择收敛（跨项目字符串条件，与项目独立）
    moduleCodeOptions.value = buildModuleCodeOptions(allModules);
    const validModuleIds = new Set(moduleOptions.value.map((item) => item.moduleId));
    selectedModuleIds.value = selectedModuleIds.value.filter((moduleId) =>
      validModuleIds.has(moduleId)
    );
  }

  /**
   * 项目筛选变化（与工单列表页同一联动语义）：
   * - 清空项目：系统模块全清，模块Code 保留（跨项目字符串条件）；
   * - 减少项目：仅剔除属于被移除项目的模块；
   * - 增加项目：不自动增删模块，仅重载候选。
   * 有效性收敛放在候选重载完成之后执行（依赖新的候选范围）。
   * @param {Array} projectIds 新的项目 ID 列表
   */
  function handleProjectChange(projectIds) {
    const oldList = (selectedProjectIdsBeforeChange.value || []).map(String);
    const newList = (Array.isArray(projectIds) ? projectIds : []).map(String);
    const oldSet = new Set(oldList);
    const newSet = new Set(newList);
    const removed = oldList.filter((id) => !newSet.has(id));
    if (newList.length === 0) {
      // 清空项目：系统模块全清；模块Code 为跨项目字符串条件，保留不删
      selectedModuleIds.value = [];
    } else if (removed.length > 0) {
      // 减少项目：仅剔除属于被移除项目的模块
      const removedSet = new Set(removed);
      const projectMap = new Map(
        moduleOptions.value.map((item) => [String(item.moduleId), String(item.projectId || '')])
      );
      selectedModuleIds.value = selectedModuleIds.value.filter(
        (moduleId) => !removedSet.has(projectMap.get(String(moduleId)) || '')
      );
    }
    // 记录本次项目集合，供下次变更做增减 diff
    selectedProjectIdsBeforeChange.value = [...newList];
    loadModuleOptions(projectIds, {
      moduleIds: selectedModuleIds.value,
      moduleCodes: selectedModuleCodes.value,
    });
  }

  function handleQuery() {
    queryParams.value.beginTime = dateRange.value?.[0];
    queryParams.value.endTime = dateRange.value?.[1];
    getStatistics();
  }

  function resetQuery() {
    applyDefaultTimeConfig();
    selectedProjectIds.value = [];
    selectedModuleIds.value = [];
    selectedModuleCodes.value = [];
    selectedIssueTypeIds.value = [];
    selectedProblemPatternCodes.value = [];
    trendGranularity.value = 'week';
    weekBucketMode.value = normalizeWeekBucketMode(
      timeConfigPayload.value?.config?.trendWeekBucketMode || 'business_week'
    );
    statisticsMode.value = 'realtime';
    automationScopeOnly.value = true;
    selectedProjectIdsBeforeChange.value = [];
    loadModuleOptions([]);
    getStatistics();
  }

  function loadTimeConfig() {
    return getTicketStatisticsTimeConfig()
      .then((response) => {
        timeConfigPayload.value = response.data || {};
        timeConfigRangeLabel.value = timeConfigPayload.value.rangeLabel || '';
        applyDefaultTimeConfig();
        weekBucketMode.value = normalizeWeekBucketMode(
          timeConfigPayload.value?.config?.trendWeekBucketMode || 'business_week'
        );
      })
      .catch(() => {
        timeConfigPayload.value = null;
        timeConfigRangeLabel.value = '';
        applyFallbackDefaultDateRange();
      });
  }

  /** 时间口径表单初值（与后端 ticket.statistics.time.config 的 camelCase 字段一致） */
  function createTimeConfigForm(source = {}) {
    return {
      defaultRangeMode: source?.defaultRangeMode || 'business_week',
      rollingDays: source?.rollingDays ?? 7,
      businessWeekStartWeekday: source?.businessWeekStartWeekday ?? 4,
      businessWeekStartTime: source?.businessWeekStartTime || '18:00:00',
      businessWeekDefaultWindow: source?.businessWeekDefaultWindow || 'current',
      trendWeekBucketMode: source?.trendWeekBucketMode || 'business_week'
    };
  }

  /** 打开时间口径弹窗：用当前生效配置回填表单 */
  function openTimeConfigDialog() {
    timeConfigForm.value = createTimeConfigForm(timeConfigPayload.value?.config || {});
    timeConfigDialogOpen.value = true;
  }

  /**
   * 保存时间口径：成功后重拉口径并按新口径重置默认区间、刷新统计数据
   * （口径影响默认查询区间与周趋势分桶，全员生效）。
   */
  function saveTimeConfig() {
    timeConfigSaving.value = true;
    saveTicketStatisticsTimeConfig({ ...timeConfigForm.value })
      .then(() => {
        ElMessage.success(t('ticketPages.statistics.timeConfig.saved'));
        timeConfigDialogOpen.value = false;
        loadTimeConfig().finally(() => {
          handleQuery();
        });
      })
      .finally(() => {
        timeConfigSaving.value = false;
      });
  }

  function applyDefaultTimeConfig() {
    const defaultRange = timeConfigPayload.value?.defaultRange || {};
    if (defaultRange.beginTime && defaultRange.endTime) {
      dateRange.value = [defaultRange.beginTime, defaultRange.endTime];
      queryParams.value = {
        beginTime: defaultRange.beginTime,
        endTime: defaultRange.endTime,
      };
      return;
    }
    applyFallbackDefaultDateRange();
  }

  function applyFallbackDefaultDateRange() {
    const endDate = new Date();
    const beginDate = new Date();
    beginDate.setDate(endDate.getDate() - 6);
    const beginTime = formatDate(beginDate);
    const endTime = formatDate(endDate);
    dateRange.value = [beginTime, endTime];
    queryParams.value = { beginTime, endTime };
  }

  function formatDate(value) {
    const year = value.getFullYear();
    const month = String(value.getMonth() + 1).padStart(2, '0');
    const day = String(value.getDate()).padStart(2, '0');
    return `${year}-${month}-${day}`;
  }

  function normalizeWeekBucketMode(value) {
    return ['calendar_week', 'business_week'].includes(value) ? value : 'calendar_week';
  }

  function formatSeconds(seconds) {
    if (!seconds) return '-';
    const hour = Math.floor(seconds / 3600);
    const minute = Math.floor((seconds % 3600) / 60);
    const second = seconds % 60;
    return t('ticketPages.statistics.duration', { hour, minute, second });
  }

  function formatPercent(value) {
    const numeric = Number(value || 0);
    return `${(numeric * 100).toFixed(1)}%`;
  }

  function getStatOptionLabel(options, value) {
    const text = String(value || '').trim();
    if (!text || text === '未填写') {
      return t('ticketPages.statistics.notFilled');
    }
    const rows = Array.isArray(options) ? options : options.value || [];
    return rows.find((item) => item.value === text)?.label || text;
  }

  function formatIssueType(row) {
    if (row.issueTypeName) {
      return row.issueTypeName;
    }
    return getStatOptionLabel(issueTypeOptions, row.issueTypeId);
  }

  function formatResolution(row) {
    if (row.resolutionName) {
      return row.resolutionName;
    }
    return getStatOptionLabel(resolutionOptions, row.resolutionCode);
  }

  function formatProblemPattern(row) {
    const code = row.problemPatternCode || row.problem_pattern_code || '';
    const name = row.problemPatternName || row.problem_pattern_name || code;
    return getStatOptionLabel(problemPatternOptions, code) || name || t('ticketPages.statistics.notFilled');
  }

  function formatTopRows(rows = []) {
    return (
      (Array.isArray(rows) ? rows : [])
        .slice(0, 3)
        .map(
          (item) =>
            `${item.name || item.problemPatternName || item.module || '-'} ${item.count || 0}`
        )
        .join('，') || '-'
    );
  }

  function formatModuleOptionLabel(item) {
    const project = projectOptions.value.find(
      (projectItem) => projectItem.projectId === item.projectId
    );
    return project?.projectName ? `${project.projectName} / ${item.moduleName}` : item.moduleName;
  }

  function buildModuleCodeOptions(moduleItems = []) {
    const codeMap = new Map();
    (Array.isArray(moduleItems) ? moduleItems : []).forEach((item) => {
      const code = String(item?.moduleCode || '').trim();
      if (!code || codeMap.has(code)) {
        return;
      }
      codeMap.set(code, {
        value: code,
        label: code,
      });
    });
    return Array.from(codeMap.values());
  }

  function formatTransition(row) {
    const fromStatus =
      row.fromStatus === '创建' ? t('ticketPages.statistics.createdStatus') : getOptionLabel(workflowStatusOptions.value, row.fromStatus);
    return `${fromStatus} -> ${getOptionLabel(workflowStatusOptions.value, row.toStatus)}`;
  }

  function isTrendBlockVisible(key) {
    return visibleTrendBlockKeySet.value.has(key);
  }

  function isTrendDetailColumnVisible(key) {
    return visibleTrendDetailColumnKeySet.value.has(key);
  }

  function getTrendSeries() {
    return Array.isArray(trend.value?.series) ? trend.value.series : [];
  }

  function getTrendBuckets() {
    return getTrendSeries().map((item) => item.bucket || item.bucketStart || '-');
  }

  function getCounterRowName(item = {}) {
    return (
      String(
        item.name ||
          item.problemPatternName ||
          item.module ||
          item.issueTypeName ||
          item.rootCauseType ||
          item.resolutionName ||
          t('ticketPages.statistics.notFilled')
      ).trim() || t('ticketPages.statistics.notFilled')
    );
  }

  function getTopCounterNames(dataKey, limit = 6) {
    const totals = new Map();
    getTrendSeries().forEach((bucket) => {
      (Array.isArray(bucket[dataKey]) ? bucket[dataKey] : []).forEach((item) => {
        const name = getCounterRowName(item);
        totals.set(name, Number(totals.get(name) || 0) + Number(item.count || 0));
      });
    });
    return Array.from(totals.entries())
      .sort((left, right) => right[1] - left[1])
      .slice(0, limit)
      .map(([name]) => name);
  }

  function buildCounterTrendSeries(dataKey, names) {
    return names.map((name) => ({
      name,
      type: 'line',
      smooth: true,
      symbolSize: 6,
      data: getTrendSeries().map((bucket) => {
        const rows = Array.isArray(bucket[dataKey]) ? bucket[dataKey] : [];
        const matched = rows.find((item) => getCounterRowName(item) === name);
        return Number(matched?.count || 0);
      }),
    }));
  }

  function buildLineChartOption(series, options = {}) {
    const buckets = getTrendBuckets();
    const hasData =
      buckets.length > 0 &&
      series.some((item) => item.data.some((value) => Number(value || 0) !== 0));
    return {
      color: [
        '#2563eb',
        '#16a34a',
        '#f59e0b',
        '#dc2626',
        '#0891b2',
        '#7c3aed',
        '#db2777',
        '#65a30d',
      ],
      tooltip: {
        trigger: 'axis',
      },
      legend: {
        type: 'scroll',
        top: 0,
      },
      grid: {
        left: 44,
        right: 24,
        top: 54,
        bottom: 36,
      },
      xAxis: {
        type: 'category',
        boundaryGap: false,
        data: buckets,
      },
      yAxis: {
        type: 'value',
        minInterval: 1,
      },
      series,
      graphic: hasData
        ? undefined
        : {
            type: 'text',
            left: 'center',
            top: 'middle',
            style: {
              text: t('ticketPages.statistics.noTrendData'),
              fill: '#909399',
              fontSize: 14,
            },
          },
      ...options,
    };
  }

  function getTrendChart(key, chartRef) {
    if (!chartRef.value) {
      return null;
    }
    if (!trendChartInstances[key]) {
      trendChartInstances[key] = echarts.init(chartRef.value);
    }
    return trendChartInstances[key];
  }

  function renderTrendCharts() {
    const overallChart = getTrendChart('overall', overallTrendChartRef);
    const issueTypeChart = getTrendChart('issueType', issueTypeTrendChartRef);
    const processingChart = getTrendChart('processing', processingTrendChartRef);
    const moduleChart = getTrendChart('module', moduleTrendChartRef);
    const problemPatternChart = getTrendChart('problemPattern', problemPatternTrendChartRef);
    const seriesRows = getTrendSeries();
    const moduleNames = getTopCounterNames('moduleCounts');
    const problemPatternNames = getTopCounterNames('problemPatternCounts');
    const issueTypeNames = getTopCounterNames('issueTypeCounts');

    overallChart?.setOption(
      buildLineChartOption([
        {
          name: t('ticketPages.statistics.series.newCount'),
          type: 'line',
          smooth: true,
          symbolSize: 6,
          data: seriesRows.map((item) => Number(item.newCount || 0)),
        },
        {
          name: t('ticketPages.statistics.series.firstResponded'),
          type: 'line',
          smooth: true,
          symbolSize: 6,
          data: seriesRows.map((item) => Number(item.firstRespondedCount || 0)),
        },
        {
          name: t('ticketPages.statistics.series.processed'),
          type: 'line',
          smooth: true,
          symbolSize: 6,
          data: seriesRows.map((item) => Number(item.processedCount || 0)),
        },
        {
          name: t('ticketPages.statistics.series.resolved'),
          type: 'line',
          smooth: true,
          symbolSize: 6,
          data: seriesRows.map((item) => Number(item.resolvedCount || 0)),
        },
        {
          name: t('ticketPages.statistics.series.closed'),
          type: 'line',
          smooth: true,
          symbolSize: 6,
          data: seriesRows.map((item) => Number(item.closedCount || 0)),
        },
      ]),
      true
    );
    issueTypeChart?.setOption(buildLineChartOption(buildCounterTrendSeries('issueTypeCounts', issueTypeNames)), true);
    processingChart?.setOption(
      buildLineChartOption(
        [
          {
            name: t('ticketPages.statistics.metric.processRate'),
            type: 'line',
            smooth: true,
            symbolSize: 6,
            yAxisIndex: 1,
            data: seriesRows.map((item) => Number(((item.processRate || 0) * 100).toFixed(1))),
          },
          {
            name: t('ticketPages.statistics.series.unprocessedBacklog'),
            type: 'line',
            smooth: true,
            symbolSize: 6,
            areaStyle: { opacity: 0.12 },
            data: seriesRows.map((item) => Number(item.unprocessedBacklog || 0)),
          },
          {
            name: t('ticketPages.statistics.series.openBacklog'),
            type: 'line',
            smooth: true,
            symbolSize: 6,
            data: seriesRows.map((item) => Number(item.openBacklog || 0)),
          },
        ],
        {
          yAxis: [
            { type: 'value', minInterval: 1 },
            {
              type: 'value',
              min: 0,
              max: 100,
              axisLabel: { formatter: '{value}%' },
            },
          ],
        }
      ),
      true
    );
    moduleChart?.setOption(
      buildLineChartOption(buildCounterTrendSeries('moduleCounts', moduleNames)),
      true
    );
    problemPatternChart?.setOption(
      buildLineChartOption(buildCounterTrendSeries('problemPatternCounts', problemPatternNames)),
      true
    );
    selectedCustomMetrics.value.forEach((metric) => {
      const chart = getTrendChart(`metric:${metric.metricCode}`, customMetricChartRefs[metric.metricCode]);
      const resultMetric = (trend.value.customMetrics || []).find((item) => item.metricCode === metric.metricCode);
      const metricSeries = (resultMetric?.groups || []).map((group) => ({
        name: group.groupLabel,
        type: 'line', smooth: true, symbolSize: 6,
        data: seriesRows.map((bucket) => Number(group.countsByBucket?.[bucket.bucket] || 0)),
      }));
      chart?.setOption(buildLineChartOption(metricSeries), true);
    });
  }

  const selectedCustomMetrics = computed(() => (metricDefinitions.value.metrics || []).filter((item) => selectedMetricCodes.value.includes(item.metricCode)));

  function setCustomMetricChartRef(metricCode, element) {
    if (element) customMetricChartRefs[metricCode] = { value: element };
  }

  function loadMetricDefinitions() {
    return getTicketStatisticMetricDefinitions().then((response) => {
      metricDefinitions.value = response.data || { metrics: [] };
      const enabledMetricCodes = (metricDefinitions.value.metrics || [])
        .map((item) => item.metricCode)
        .filter(Boolean);
      const retainedMetricCodes = selectedMetricCodes.value.filter((code) => enabledMetricCodes.includes(code));
      selectedMetricCodes.value = retainedMetricCodes.length ? retainedMetricCodes : enabledMetricCodes;
    });
  }

  function resizeTrendCharts() {
    Object.values(trendChartInstances).forEach((instance) => instance?.resize());
  }

  function disposeTrendCharts() {
    Object.values(trendChartInstances).forEach((instance) => instance?.dispose());
  }

  loadProjectOptions().then(() => loadModuleOptions([]));
  loadStatClassificationOptions();
  Promise.all([loadStatisticsBlockConfig(), loadTrendDetailColumnConfig(), loadTimeConfig(), loadMetricDefinitions()]);

  watch(
    visibleTrendBlockKeys,
    () => {
      nextTick(() => {
        renderTrendCharts();
        resizeTrendCharts();
      });
    },
    { deep: true }
  );

  // 加载工作流状态配置，用于状态分布显示
  function loadWorkflowStatuses() {
    getTicketWorkflow().then((response) => {
      const statuses = response.data?.statuses || [];
      workflowStatusOptions.value = statuses.map((item) => ({
        label: item.name,
        value: item.code,
      }));
    });
  }

  onMounted(() => {
    loadWorkflowStatuses();
    window.addEventListener('resize', resizeTrendCharts);
    nextTick(() => renderTrendCharts());
  });

  onBeforeUnmount(() => {
    window.removeEventListener('resize', resizeTrendCharts);
    disposeTrendCharts();
  });
</script>

<style scoped>
  .app-container {
    /*
     * 统计页包含多组图表和明细表，需要按内容自然撑高，
     * 避免继承全局 flex: 1 后只能占满一屏导致底部内容无法继续滚动显示。
     */
    display: block;
    flex: 0 0 auto;
    min-height: auto;
  }

  .mb16 {
    margin-bottom: 16px;
  }

  .mt16 {
    margin-top: 16px;
  }

  .stats-block-grid {
    row-gap: 16px;
  }

  .stats-block-col {
    margin-bottom: 16px;
  }

  .trend-chart-grid {
    row-gap: 16px;
  }

  .trend-chart-col {
    margin-bottom: 16px;
  }

  .trend-chart {
    width: 100%;
    height: 360px;
  }

  .statistics-block-config {
    display: grid;
    grid-template-columns: repeat(3, minmax(0, 1fr));
    gap: 10px 16px;
  }

  .config-section-title {
    margin-bottom: 12px;
    color: #303133;
    font-size: 14px;
    font-weight: 600;
  }

  .metric-label {
    color: #606266;
    font-size: 14px;
  }

  .metric-value {
    margin-top: 10px;
    color: #303133;
    font-size: 28px;
    font-weight: 700;
  }

  .config-tip {
    width: 100%;
    font-size: 12px;
    line-height: 1.5;
    color: #909399;
    margin-top: 4px;
  }
</style>
