<template>
  <div class="app-container">
    <el-form :model="queryParams" ref="queryRef" :inline="true">
      <el-form-item label="提交时间范围">
        <el-date-picker
          v-model="dateRange"
          value-format="YYYY-MM-DD HH:mm:ss"
          type="datetimerange"
          range-separator="-"
          start-placeholder="开始日期"
          end-placeholder="结束日期"
          :default-time="defaultDateRangeTimes"
        />
      </el-form-item>
      <el-form-item label="项目">
        <el-select
          v-model="selectedProjectIds"
          multiple
          clearable
          collapse-tags
          collapse-tags-tooltip
          filterable
          placeholder="所属项目"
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
      <el-form-item label="模块">
        <el-select
          v-model="selectedModuleIds"
          multiple
          clearable
          collapse-tags
          collapse-tags-tooltip
          filterable
          :placeholder="selectedProjectIds.length ? '所属模块' : '请先选择项目'"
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
      <el-form-item label="模块Code">
        <el-select
          v-model="selectedModuleCodes"
          multiple
          clearable
          collapse-tags
          collapse-tags-tooltip
          filterable
          placeholder="模块Code"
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
      <el-form-item label="工单类型">
        <el-select
          v-model="selectedIssueTypeIds"
          multiple
          clearable
          collapse-tags
          collapse-tags-tooltip
          filterable
          placeholder="工单类型"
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
      <el-form-item label="细分问题">
        <el-select
          v-model="selectedProblemPatternCodes"
          multiple
          clearable
          collapse-tags
          collapse-tags-tooltip
          filterable
          placeholder="细分问题类型"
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
      <el-form-item label="趋势粒度">
        <el-segmented v-model="trendGranularity" :options="trendGranularityOptions" />
      </el-form-item>
      <el-form-item v-if="trendGranularity === 'week'" label="周分桶">
        <el-segmented v-model="weekBucketMode" :options="weekBucketModeOptions" />
      </el-form-item>
      <el-form-item label="统计口径">
        <el-segmented v-model="statisticsMode" :options="statisticsModeOptions" />
      </el-form-item>
      <el-form-item label="数据范围">
        <el-segmented v-model="automationScopeOnly" :options="automationScopeOptions" />
      </el-form-item>
      <el-form-item label="统计视角">
        <el-segmented v-model="includeExcluded" :options="includeExcludedOptions" />
      </el-form-item>
      <el-form-item v-if="metricDefinitions.metrics?.length" label="自定义趋势">
        <el-select v-model="selectedMetricCodes" multiple clearable collapse-tags placeholder="选择要查询的指标" style="width: 280px">
          <el-option v-for="item in metricDefinitions.metrics" :key="item.metricCode" :label="item.label" :value="item.metricCode" />
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">查询</el-button>
        <el-button icon="Refresh" @click="resetQuery">重置</el-button>
        <el-button icon="Setting" @click="blockConfigOpen = true">显示配置</el-button>
        <el-button icon="Timer" @click="openTimeConfigDialog" v-hasPermi="['ticket:statistics:timeConfig']">时间口径</el-button>
      </el-form-item>
    </el-form>

    <el-row :gutter="16" class="mb16">
      <el-col :span="6">
        <el-card shadow="never">
          <div class="metric-label">工单总数</div>
          <div class="metric-value">{{ overview.total || 0 }}</div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never">
          <div class="metric-label">新增工单</div>
          <div class="metric-value">{{ overview.newCount || 0 }}</div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never">
          <div class="metric-label">已处理数</div>
          <div class="metric-value">{{ overview.processedInNewCount || 0 }}</div>
        </el-card>
      </el-col>
      <el-col :span="6">
        <el-card shadow="never">
          <div class="metric-label">处理率</div>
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
      title="当前使用快照口径，统计结果来自每日冻结快照；项目、模块、模块Code和工单类型筛选参与快照聚合，细分问题筛选仅实时口径生效。"
    />

    <el-alert
      v-if="excludedCount > 0 && includeExcluded"
      type="warning"
      show-icon
      :closable="false"
      class="mb16"
    >
      <template #title>
        当前时间范围内有 {{ excludedCount }} 张工单被管理员标记为「统计排除」，本页为全量视角（包含这些工单）。
        切换统计视角为「排除后」可查看治理后的走势，
        <el-link type="primary" :underline="false" @click="openExcludedDialog">查看已排除工单</el-link>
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
        当前统计已剔除 {{ excludedCount }} 张被管理员标记为「统计排除」的工单。
        <el-link type="primary" :underline="false" @click="openExcludedDialog">查看已排除工单</el-link>
      </template>
    </el-alert>

    <el-alert
      v-if="timeConfigRangeLabel"
      type="success"
      show-icon
      :closable="false"
      class="mb16"
      :title="`当前默认时间范围：${timeConfigRangeLabel}`"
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
          <template #header>整体趋势</template>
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
          <template #header>工单类型趋势</template>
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
          <template #header>处理率与存量趋势</template>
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
          <template #header>Top模块趋势</template>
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
          <template #header>Top细分问题趋势</template>
          <div ref="problemPatternTrendChartRef" class="trend-chart" />
        </el-card>
      </el-col>
    </el-row>

    <el-card v-show="isTrendBlockVisible('trendDetail')" shadow="never" class="mt16">
      <template #header>趋势明细</template>
      <el-table v-loading="loading" :data="trend.series || []">
        <el-table-column v-if="isTrendDetailColumnVisible('bucket')" label="周期" prop="bucket" width="140" />
        <el-table-column v-if="isTrendDetailColumnVisible('newCount')" label="新增" prop="newCount" width="90" align="center" />
        <el-table-column v-if="isTrendDetailColumnVisible('firstRespondedCount')" label="已响应" prop="firstRespondedCount" width="90" align="center" />
        <el-table-column v-if="isTrendDetailColumnVisible('processedCount')" label="已处理" prop="processedCount" width="90" align="center" />
        <el-table-column v-if="isTrendDetailColumnVisible('processedInNewCount')" label="新增已处理" prop="processedInNewCount" width="110" align="center" />
        <el-table-column v-if="isTrendDetailColumnVisible('processRate')" label="处理率" width="90" align="center">
          <template #default="scope">{{ formatPercent(scope.row.processRate) }}</template>
        </el-table-column>
        <el-table-column v-if="isTrendDetailColumnVisible('resolvedCount')" label="处置完成" prop="resolvedCount" width="100" align="center" />
        <el-table-column v-if="isTrendDetailColumnVisible('closedCount')" label="关闭" prop="closedCount" width="90" align="center" />
        <el-table-column v-if="isTrendDetailColumnVisible('netIncrease')" label="净增" prop="netIncrease" width="90" align="center" />
        <el-table-column v-if="isTrendDetailColumnVisible('unprocessedBacklog')" label="未处理存量" prop="unprocessedBacklog" width="110" align="center" />
        <el-table-column v-if="isTrendDetailColumnVisible('openBacklog')" label="未关闭存量" prop="openBacklog" width="110" align="center" />
        <el-table-column v-if="isTrendDetailColumnVisible('avgFirstResponseSeconds')" label="平均响应耗时" width="130" align="center">
          <template #default="scope">{{ formatSeconds(scope.row.avgFirstResponseSeconds) }}</template>
        </el-table-column>
        <el-table-column v-if="isTrendDetailColumnVisible('avgFirstProcessSeconds')" label="平均处理耗时" width="130" align="center">
          <template #default="scope">{{ formatSeconds(scope.row.avgFirstProcessSeconds) }}</template>
        </el-table-column>
        <el-table-column v-if="isTrendDetailColumnVisible('problemPatternCounts')" label="Top细分问题" min-width="220" show-overflow-tooltip>
          <template #default="scope">{{ formatTopRows(scope.row.problemPatternCounts) }}</template>
        </el-table-column>
        <el-table-column v-if="isTrendDetailColumnVisible('moduleCounts')" label="Top模块" min-width="180" show-overflow-tooltip>
          <template #default="scope">{{ formatTopRows(scope.row.moduleCounts) }}</template>
        </el-table-column>
      </el-table>
    </el-card>

    <el-dialog title="统计块显示配置" v-model="blockConfigOpen" width="560px" append-to-body>
      <div class="config-section-title">汇总统计块</div>
      <el-checkbox-group v-model="visibleStatisticsBlockKeys" class="statistics-block-config">
        <el-checkbox v-for="item in statisticsBlockOptions" :key="item.key" :label="item.key">
          {{ item.title }}
        </el-checkbox>
      </el-checkbox-group>
      <el-divider />
      <div class="config-section-title">趋势展示</div>
      <el-checkbox-group v-model="visibleTrendBlockKeys" class="statistics-block-config">
        <el-checkbox v-for="item in trendBlockOptions" :key="item.key" :label="item.key">
          {{ item.title }}
        </el-checkbox>
      </el-checkbox-group>
      <el-divider />
      <div class="config-section-title">趋势明细列</div>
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
        <el-button @click="resetStatisticsBlockConfig">恢复默认</el-button>
        <el-button type="primary" @click="saveStatisticsBlockConfig">保存</el-button>
      </template>
    </el-dialog>

    <!-- 时间口径设置弹窗：维护统计页默认查询区间与周趋势分桶（保存后全员生效） -->
    <el-dialog title="统计时间口径" v-model="timeConfigDialogOpen" width="620px" append-to-body destroy-on-close>
      <el-form :model="timeConfigForm" label-width="130px">
        <el-form-item label="默认时间范围">
          <el-radio-group v-model="timeConfigForm.defaultRangeMode">
            <el-radio value="business_week">业务周</el-radio>
            <el-radio value="rolling_days">滚动天数</el-radio>
          </el-radio-group>
          <div class="config-tip">统计页打开时默认查询的时间范围模式</div>
        </el-form-item>
        <template v-if="timeConfigForm.defaultRangeMode === 'rolling_days'">
          <el-form-item label="滚动天数">
            <el-input-number v-model="timeConfigForm.rollingDays" :min="1" :max="366" controls-position="right" style="width: 180px" />
            <div class="config-tip">默认查询最近 N 天（1-366）</div>
          </el-form-item>
        </template>
        <template v-else>
          <el-form-item label="业务周起始">
            <el-select v-model="timeConfigForm.businessWeekStartWeekday" style="width: 120px">
              <el-option v-for="(name, idx) in ['周一', '周二', '周三', '周四', '周五', '周六', '周日']" :key="idx + 1" :label="name" :value="idx + 1" />
            </el-select>
            <el-time-picker v-model="timeConfigForm.businessWeekStartTime" format="HH:mm:ss" value-format="HH:mm:ss" placeholder="18:00:00" style="width: 130px; margin-left: 8px" />
          </el-form-item>
          <el-form-item label="默认窗口">
            <el-radio-group v-model="timeConfigForm.businessWeekDefaultWindow">
              <el-radio value="current">当前业务周</el-radio>
              <el-radio value="previous_completed">上一完整业务周</el-radio>
            </el-radio-group>
          </el-form-item>
        </template>
        <el-form-item label="周趋势分桶">
          <el-radio-group v-model="timeConfigForm.trendWeekBucketMode">
            <el-radio value="business_week">按业务周</el-radio>
            <el-radio value="calendar_week">按日历周</el-radio>
          </el-radio-group>
          <div class="config-tip">趋势图每周一个数据点的分组口径；改为日历周会改变周聚合结果</div>
        </el-form-item>
        <el-alert type="info" :closable="false" show-icon
          :title="`当前口径：${timeConfigRangeLabel || '未加载'}`" />
      </el-form>
      <template #footer>
        <el-button @click="timeConfigDialogOpen = false">取消</el-button>
        <el-button type="primary" :loading="timeConfigSaving" @click="saveTimeConfig">保存</el-button>
      </template>
    </el-dialog>

    <el-dialog v-model="excludedDialogOpen" title="已排除工单（不参与统计）" width="900px" append-to-body>
      <el-table v-loading="excludedLoading" :data="excludedRows" border max-height="480">
        <el-table-column label="工单编号" prop="ticketNo" width="190" show-overflow-tooltip />
        <el-table-column label="标题" prop="title" min-width="220" show-overflow-tooltip />
        <el-table-column label="模块" prop="moduleName" width="140" show-overflow-tooltip />
        <el-table-column label="提交时间" prop="submitTime" width="170" />
        <el-table-column label="排除时间" prop="statisticsExcludedAt" width="170" />
        <el-table-column label="操作人" prop="statisticsExcludedBy" width="120" />
      </el-table>
      <pagination
        v-show="excludedTotal > 0"
        v-model:page="excludedQuery.pageNum"
        v-model:limit="excludedQuery.pageSize"
        :total="excludedTotal"
        @pagination="loadExcludedTickets"
      />
      <template #footer>
        <el-button @click="excludedDialogOpen = false">关闭</el-button>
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

  const { proxy } = getCurrentInstance();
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
  const trendGranularityOptions = [
    { label: '日', value: 'day' },
    { label: '周', value: 'week' },
    { label: '月', value: 'month' },
  ];
  const weekBucketModeOptions = [
    { label: '自然周', value: 'calendar_week' },
    { label: '业务周', value: 'business_week' },
  ];
  const statisticsModeOptions = [
    { label: '实时口径', value: 'realtime' },
    { label: '快照口径', value: 'snapshot' },
  ];
  const automationScopeOptions = [
    { label: '关注范围', value: true },
    { label: '全部数据', value: false },
  ];
  const includeExcludedOptions = [
    { label: '排除后', value: false },
    { label: '全量', value: true },
  ];
  const trendBlockOptions = [
    { key: 'overallTrend', title: '整体趋势曲线' },
    { key: 'issueTypeTrend', title: '工单类型趋势曲线' },
    { key: 'processingTrend', title: '处理率与存量趋势曲线' },
    { key: 'moduleTrend', title: 'Top模块趋势曲线' },
    { key: 'problemPatternTrend', title: 'Top细分问题趋势曲线' },
    { key: 'trendDetail', title: '趋势明细表格' },
  ];
  const statisticsBlockConfigVersion = 2;
  const trendBlockKeysAddedInV2 = ['processingTrend'];

  const statisticsBlockOptions = [
    {
      key: 'status',
      title: '状态分布',
      dataKey: 'statusCounts',
      label: '状态',
      countLabel: '数量',
      span: 8,
      format: (row) => getOptionLabel(workflowStatusOptions.value, row.status),
    },
    {
      key: 'module',
      title: '模块分布',
      dataKey: 'moduleCounts',
      label: '模块',
      countLabel: '数量',
      span: 8,
      format: (row) => row.module || '未填写',
    },
    {
      key: 'assignee',
      title: '人员处理量',
      dataKey: 'assigneeCounts',
      label: '处理人',
      countLabel: '数量',
      span: 8,
      format: (row) => row.userName || '未分配',
    },
    {
      key: 'category',
      title: '问题分类',
      dataKey: 'categoryCounts',
      label: '分类',
      countLabel: '数量',
      span: 8,
      format: (row) => row.category || '未填写',
    },
    {
      key: 'rootCause',
      title: '原因分类',
      dataKey: 'rootCauseCounts',
      label: '原因',
      countLabel: '数量',
      span: 8,
      format: (row) => row.rootCause || '未填写',
    },
    {
      key: 'transition',
      title: '状态流转',
      dataKey: 'transitionCounts',
      label: '流转',
      countLabel: '次数',
      span: 8,
      format: (row) => formatTransition(row),
    },
    {
      key: 'source',
      title: '来源分布',
      dataKey: 'sourceCounts',
      label: '来源',
      countLabel: '数量',
      span: 12,
      format: (row) => getOptionLabel(sourceOptions, row.source),
    },
    {
      key: 'priority',
      title: '内部优先级',
      dataKey: 'priorityCounts',
      label: '优先级',
      countLabel: '数量',
      span: 12,
      format: (row) => row.priority || '未填写',
    },
    {
      key: 'issueType',
      title: '工单类型',
      dataKey: 'issueTypeCounts',
      label: '类型',
      countLabel: '数量',
      span: 8,
      format: (row) => formatIssueType(row),
    },
    {
      key: 'rootCauseType',
      title: '根因分类',
      dataKey: 'rootCauseTypeCounts',
      label: '根因',
      countLabel: '数量',
      span: 8,
      format: (row) => getStatOptionLabel(rootCauseTypeOptions, row.rootCauseType),
    },
    {
      key: 'solutionType',
      title: '解决方式',
      dataKey: 'solutionTypeCounts',
      label: '方式',
      countLabel: '数量',
      span: 12,
      format: (row) => getStatOptionLabel(solutionTypeOptions, row.solutionType),
    },
    {
      key: 'resolution',
      title: '关闭结果',
      dataKey: 'resolutionCounts',
      label: '结果',
      countLabel: '数量',
      span: 12,
      format: (row) => formatResolution(row),
    },
    {
      key: 'problemPattern',
      title: '细分问题',
      dataKey: 'problemPatternCounts',
      label: '细分问题',
      countLabel: '数量',
      span: 12,
      format: (row) => formatProblemPattern(row),
    },
  ];
  const defaultStatisticsBlockKeys = statisticsBlockOptions.map((item) => item.key);
  const defaultTrendBlockKeys = trendBlockOptions.map((item) => item.key);
  const trendDetailColumnOptions = [
    { key: 'bucket', title: '周期', required: true },
    { key: 'newCount', title: '新增' },
    { key: 'firstRespondedCount', title: '已响应' },
    { key: 'processedCount', title: '已处理' },
    { key: 'processedInNewCount', title: '新增已处理' },
    { key: 'processRate', title: '处理率' },
    { key: 'resolvedCount', title: '处置完成' },
    { key: 'closedCount', title: '关闭' },
    { key: 'netIncrease', title: '净增' },
    { key: 'unprocessedBacklog', title: '未处理存量' },
    { key: 'openBacklog', title: '未关闭存量' },
    { key: 'avgFirstResponseSeconds', title: '平均响应耗时' },
    { key: 'avgFirstProcessSeconds', title: '平均处理耗时' },
    { key: 'problemPatternCounts', title: 'Top细分问题' },
    { key: 'moduleCounts', title: 'Top模块' },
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
    return String(value || '').trim() || '未填写';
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
        remark: '工单统计页面显示块配置',
      }),
      saveCurrentUserConfig({
        configType: 'ticket',
        configKey: 'ticket_statistics_detail_columns',
        configValue: {
          visibleColumns: visibleTrendDetailColumnKeys.value,
        },
        remark: '工单统计趋势明细列配置',
      }),
    ]).then(() => {
      blockConfigOpen.value = false;
      nextTick(() => {
        renderTrendCharts();
        resizeTrendCharts();
      });
      proxy.$modal.msgSuccess('保存成功');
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
        ElMessage.success('时间口径已保存');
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
    return `${hour}小时${minute}分${second}秒`;
  }

  function formatPercent(value) {
    const numeric = Number(value || 0);
    return `${(numeric * 100).toFixed(1)}%`;
  }

  function getStatOptionLabel(options, value) {
    const text = String(value || '').trim();
    if (!text || text === '未填写') {
      return '未填写';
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
    return getStatOptionLabel(problemPatternOptions, code) || name || '未填写';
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
      row.fromStatus === '创建' ? '创建' : getOptionLabel(workflowStatusOptions.value, row.fromStatus);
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
          '未填写'
      ).trim() || '未填写'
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
              text: '暂无趋势数据',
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
          name: '新增',
          type: 'line',
          smooth: true,
          symbolSize: 6,
          data: seriesRows.map((item) => Number(item.newCount || 0)),
        },
        {
          name: '已响应',
          type: 'line',
          smooth: true,
          symbolSize: 6,
          data: seriesRows.map((item) => Number(item.firstRespondedCount || 0)),
        },
        {
          name: '已处理',
          type: 'line',
          smooth: true,
          symbolSize: 6,
          data: seriesRows.map((item) => Number(item.processedCount || 0)),
        },
        {
          name: '处置完成',
          type: 'line',
          smooth: true,
          symbolSize: 6,
          data: seriesRows.map((item) => Number(item.resolvedCount || 0)),
        },
        {
          name: '关闭',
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
            name: '处理率',
            type: 'line',
            smooth: true,
            symbolSize: 6,
            yAxisIndex: 1,
            data: seriesRows.map((item) => Number(((item.processRate || 0) * 100).toFixed(1))),
          },
          {
            name: '未处理存量',
            type: 'line',
            smooth: true,
            symbolSize: 6,
            areaStyle: { opacity: 0.12 },
            data: seriesRows.map((item) => Number(item.unprocessedBacklog || 0)),
          },
          {
            name: '未关闭存量',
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
