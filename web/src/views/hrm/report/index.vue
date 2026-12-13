<template>
  <div class="app-container">
    <el-form :model="queryParams" ref="queryRef" :inline="true" v-show="showSearch">
      <el-form-item :label="$t('hrmViews.report.name')" prop="reportName">
        <el-input
          v-model="queryParams.reportName"
          :placeholder="$t('hrmViews.report.namePlaceholder')"
          clearable
          style="width: 200px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="$t('hrmViews.report.reportId')" prop="reportName">
        <el-input
          v-model="queryParams.reportId"
          :placeholder="$t('hrmViews.report.reportIdPlaceholder')"
          clearable
          style="width: 200px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="$t('hrmViews.common.status')" prop="status">
        <el-select
          v-model="queryParams.status"
          :placeholder="$t('hrmViews.report.statusPlaceholder')"
          clearable
          style="width: 100px"
        >
          <el-option
            v-for="dict in hrm_run_status"
            :key="dict.value"
            :label="dict.label"
            :value="dict.value"
          />
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-checkbox v-model="onlySelf" @change="getList">{{ $t('hrmViews.report.onlySelf') }}</el-checkbox>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">{{ $t('hrmViews.common.search') }}</el-button>
        <el-button type="default" icon="Refresh" @click="resetQuery">{{ $t('hrmViews.common.reset') }}</el-button>
        <el-button
          type="danger"
          icon="Delete"
          @click="handleDelete"
          v-hasPermi="['hrm:report:delete']"
          >{{ $t('hrmViews.common.delete') }}</el-button
        >
      </el-form-item>
    </el-form>

    <el-table
      v-loading="loading"
      :data="reportList"
      @selection-change="handleSelectionChange"
      border
      table-layout="fixed"
    >
      <el-table-column type="selection" width="55" align="center" />
      <el-table-column label="ID" align="center" prop="reportId" width="150" />
      <el-table-column :label="$t('hrmViews.report.reportName')" align="left" prop="reportName" min-width="200" />
      <el-table-column label="success" align="center" prop="success" width="80" />
      <el-table-column label="total" align="center" prop="total" width="70" />
      <el-table-column label="status" align="center" prop="status" width="80">
        <template #default="scope">
          <dict-tag :options="hrm_run_status" :value="scope.row.status" />
        </template>
      </el-table-column>
      <el-table-column :label="$t('hrmViews.common.creator')" align="center" prop="createBy" width="70" />
      <el-table-column
        :label="$t('hrmViews.report.startTime')"
        align="center"
        prop="createTime"
        class-name="small-padding fixed-width"
        width="150"
      >
        <template #default="scope">
          <span>{{ parseTime(scope.row.startAt) }}</span>
        </template>
      </el-table-column>
      <el-table-column
        :label="$t('hrmViews.report.duration')"
        align="center"
        prop="createTime"
        class-name="small-padding fixed-width"
        width="100"
      >
        <template #default="scope">
          <span>{{ formatDuration(scope.row.testDuration) }}</span>
        </template>
      </el-table-column>
      <el-table-column
        :label="$t('hrmViews.common.operate')"
        width="150"
        align="center"
        class-name="small-padding fixed-width"
        fixed="right"
      >
        <template #default="scope">
          <el-button
            v-if="scope.row.status === 9"
            link
            type="danger"
            icon="SwitchButton"
            @click="handleStopRun(scope.row)"
            v-hasPermi="['hrm:case:run']"
            :title="$t('hrmViews.report.stopRun')"
          >
          </el-button>
          <el-button
            link
            type="warning"
            icon="Histogram"
            @click="openErrorSummaryDialog(scope.row)"
            v-hasPermi="['hrm:report:detail']"
            :title="$t('hrmViews.report.errorSummary')"
          >
          </el-button>
          <el-button
            link
            type="primary"
            icon="View"
            @click="handleView(scope.row)"
            v-hasPermi="['hrm:report:detail']"
            :title="$t('hrmViews.common.view')"
          >
          </el-button>
          <el-button
            link
            type="danger"
            icon="Delete"
            @click="handleDelete(scope.row)"
            v-hasPermi="['hrm:report:delete']"
            :title="$t('hrmViews.common.delete')"
          >
          </el-button>
        </template>
      </el-table-column>
    </el-table>
    <pagination
      v-show="total > 0"
      :total="total"
      v-model:page="queryParams.pageNum"
      v-model:limit="queryParams.pageSize"
      @pagination="getList"
    />
    <el-dialog
      fullscreen
      v-model="showReportDetail"
      :title="t('hrmViews.report.detailTitle', { id: currentReport.reportId, name: currentReport.reportName })"
      append-to-body
      destroy-on-close
    >
      <el-container style="height: 100%">
        <!--          <el-header height="20px" border="2px" style="border-bottom-color: #97a8be;text-align: right">-->
        <!--          </el-header>-->
        <el-main style="max-height: calc(100vh - 95px)">
          <RunDetail
            :report-id="currentReportId"
            :view-type="runDetailViewTypeEnum.report"
          ></RunDetail>
        </el-main>
      </el-container>
    </el-dialog>
    <ErrorSummaryDialog
      v-model:open-error-summary-dialog="errorSummaryDialogIsOpen"
      :report-id="currentReportId"
    ></ErrorSummaryDialog>
  </div>
</template>

<script setup name="RunDetail">
  import * as ReportApi from '@/api/hrm/report.js';
  import { runDetailViewTypeEnum } from '@/components/hrm/enum.js';
  import DictTag from '@/components/DictTag/index.vue';
  import RunDetail from '@/components/hrm/common/run/run-detail.vue';
  import ErrorSummaryDialog from '@/components/hrm/common/run/run-error-report.vue';
  import { useI18n } from 'vue-i18n';

  const { t } = useI18n();

  const { proxy } = getCurrentInstance();
  const { hrm_run_status } = proxy.useDict('hrm_run_status');
  const { hrm_data_type } = proxy.useDict('hrm_data_type');
  const { qtr_case_status } = proxy.useDict('qtr_case_status');

  provide('hrm_data_type', hrm_data_type);
  provide('qtr_case_status', qtr_case_status);

  const reportList = ref([]);
  const loading = ref(true);
  const showSearch = ref(true);
  const ids = ref([]);
  const single = ref(true);
  const multiple = ref(true);
  const total = ref(0);
  const showReportDetail = ref(false);
  const currentReportId = ref(null);
  const currentReport = ref({});
  const onlySelf = ref(true);
  const errorSummaryDialogIsOpen = ref(false);

  const data = reactive({
    // form: {},
    queryParams: {
      pageNum: 1,
      pageSize: 10,
      reportId: undefined,
      reportName: undefined,
      projectId: undefined,
      moduleId: undefined,
      status: undefined,
      onlySelf: onlySelf,
    },
  });

  const { queryParams } = toRefs(data);

  /**
   * 格式化执行时长（秒）为"时分秒"可读文本（如 1h2m3s / 2m3s / 45s）。
   * 与 App 端 utils/format.js 的 formatDurationHms 同口径：非零段拼接、零值段省略、
   * 不足 1 秒保留一位小数；原始值非法（空/非数字）时原样显示 '-'。
   * @param {number|string} seconds 耗时秒
   * @returns {string} 格式化文本
   */
  function formatDuration(seconds) {
    if (seconds == null || seconds === '') return '-';
    const value = Number(seconds);
    if (!Number.isFinite(value) || value < 0) return '-';
    if (value < 1) return `${Math.round(value * 10) / 10}s`;
    const total = Math.round(value);
    const hours = Math.floor(total / 3600);
    const minutes = Math.floor((total % 3600) / 60);
    const secs = total % 60;
    const parts = [];
    if (hours > 0) parts.push(`${hours}h`);
    if (minutes > 0) parts.push(`${minutes}m`);
    if (secs > 0) parts.push(`${secs}s`);
    return parts.length ? parts.join('') : '0s';
  }

  /** 查询用例列表 */
  function getList() {
    loading.value = true;
    ReportApi.list(queryParams.value).then((response) => {
      reportList.value = response.rows;
      total.value = response.total;
      loading.value = false;
    });
  }

  /** 搜索按钮操作 */
  function handleQuery() {
    queryParams.value.pageNum = 1;
    getList();
  }

  /** 重置按钮操作 */
  function resetQuery() {
    proxy.resetForm('queryRef');
    handleQuery();
  }

  /** 多选框选中数据 */
  function handleSelectionChange(selection) {
    ids.value = selection.map((item) => item.reportId);
    single.value = selection.length != 1;
    multiple.value = !selection.length;
  }

  /** 删除按钮操作 */
  function handleDelete(row) {
    let detailIds = [];
    if (row.reportId) {
      detailIds = [row.reportId];
    } else {
      detailIds = ids.value;
    }
    proxy.$modal
      .confirm(t('hrmViews.report.deleteConfirm', { ids: detailIds }))
      .then(function () {
        return ReportApi.del({ reportIds: detailIds });
      })
      .then(() => {
        getList();
        proxy.$modal.msgSuccess(t('hrmViews.common.deleteSuccess'));
      })
      .catch(() => {});
  }

  /** 停止执行按钮操作（仅执行中报告显示）：发送停止指令，当前用例执行完成后中断 */
  function handleStopRun(row) {
    proxy.$modal
      .confirm(t('hrmViews.report.stopConfirm', { name: row.reportName || row.reportId }))
      .then(function () {
        // reportId 为雪花 BIGINT，统一按字符串传递避免精度丢失
        return ReportApi.stopRun(String(row.reportId));
      })
      .then((response) => {
        proxy.$modal.msgSuccess(response.msg || t('hrmViews.report.stopSent'));
        getList();
      })
      .catch(() => {});
  }

  function handleView(row) {
    let detailIds = row.reportId;
    currentReport.value = {};
    currentReport.value = row;
    currentReportId.value = detailIds;
    showReportDetail.value = true;
    // ReportApi.detail(detailIds).then(response => {
    //   alert(JSON.stringify(response, null, 4));
    // });
  }

  function openErrorSummaryDialog(row) {
    currentReportId.value = row.reportId;
    errorSummaryDialogIsOpen.value = true;
  }

  getList();
</script>
