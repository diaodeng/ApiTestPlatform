<template>
  <div class="app-container">
    <el-form :model="queryParams" ref="queryRef" :inline="true" v-show="showSearch" label-width="80px">
      <el-form-item :label="$t('monitor.jobLog.taskName')" prop="taskName">
        <el-input
          v-model="queryParams.taskName"
          :placeholder="$t('monitor.jobLog.taskNamePlaceholder')"
          clearable
          style="width: 220px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item label="TID" prop="traceId">
        <el-input
          v-model="queryParams.traceId"
          :placeholder="$t('monitor.jobLog.tidPlaceholder')"
          clearable
          style="width: 220px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="$t('monitor.jobLog.execStatus')" prop="status">
        <el-select v-model="queryParams.status" clearable :placeholder="$t('monitor.common.pleaseSelect')" style="width: 160px">
          <el-option :label="$t('monitor.jobLog.statusSuccess')" value="success" />
          <el-option :label="$t('monitor.jobLog.statusFailed')" value="failed" />
          <el-option :label="$t('monitor.jobLog.statusRunning')" value="running" />
          <el-option :label="$t('monitor.jobLog.statusSkipped')" value="skipped" />
          <el-option :label="$t('monitor.jobLog.statusRevoked')" value="revoked" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('monitor.jobLog.triggerType')" prop="triggerType">
        <el-select v-model="queryParams.triggerType" clearable :placeholder="$t('monitor.common.pleaseSelect')" style="width: 160px">
          <el-option :label="$t('monitor.jobLog.triggerScheduler')" value="scheduler" />
          <el-option :label="$t('monitor.jobLog.triggerManual')" value="manual" />
          <el-option :label="$t('monitor.jobLog.triggerOnce')" value="once" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('monitor.jobLog.execTime')" style="width: 320px">
        <el-date-picker
          v-model="dateRange"
          value-format="YYYY-MM-DD"
          type="daterange"
          range-separator="-"
          :start-placeholder="$t('monitor.common.startDate')"
          :end-placeholder="$t('monitor.common.endDate')"
        />
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">{{ $t('monitor.common.search') }}</el-button>
        <el-button icon="Refresh" @click="resetQuery">{{ $t('monitor.common.reset') }}</el-button>
      </el-form-item>
    </el-form>

    <el-row :gutter="10" class="mb8">
      <el-col :span="1.5">
        <el-button
          type="danger"
          plain
          icon="Delete"
          :disabled="multiple"
          @click="handleDelete"
          v-hasPermi="['monitor:job:remove']"
        >
          {{ $t('monitor.common.delete') }}
        </el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button type="danger" plain icon="Delete" @click="handleClean" v-hasPermi="['monitor:job:remove']">{{ $t('monitor.logger.clear') }}</el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button type="warning" plain icon="Download" @click="handleExport" v-hasPermi="['monitor:job:export']">{{ $t('monitor.common.export') }}</el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button type="warning" plain icon="Close" @click="handleClose">{{ $t('monitor.common.close') }}</el-button>
      </el-col>
      <right-toolbar v-model:showSearch="showSearch" @queryTable="getList"></right-toolbar>
    </el-row>

    <el-table v-loading="loading" :data="jobLogList" @selection-change="handleSelectionChange">
      <el-table-column type="selection" width="55" align="center" />
      <el-table-column :label="$t('monitor.jobLog.logId')" width="90" align="center" prop="logId" />
      <el-table-column :label="$t('monitor.jobLog.taskId')" width="90" align="center" prop="taskId" />
      <el-table-column label="TID" align="center" prop="traceId" width="220" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('monitor.jobLog.taskName')" align="center" prop="taskName" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('monitor.jobLog.taskKey')" align="center" prop="taskKey" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('monitor.jobLog.triggerType')" align="center" width="110">
        <template #default="scope">
          {{ TRIGGER_LABELS[scope.row.triggerType] || scope.row.triggerType }}
        </template>
      </el-table-column>
      <el-table-column :label="$t('monitor.jobLog.execStatus')" align="center" width="100">
        <template #default="scope">
          <el-tag :type="statusTagType(scope.row.status)">
            {{ STATUS_LABELS[scope.row.status] || scope.row.status }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="$t('monitor.jobLog.logMessage')" align="center" prop="message" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('monitor.jobLog.execTime')" align="center" prop="createTime" width="180">
        <template #default="scope">
          <span>{{ parseTime(scope.row.createTime) }}</span>
        </template>
      </el-table-column>
      <el-table-column :label="$t('monitor.common.operation')" align="center" class-name="small-padding fixed-width">
        <template #default="scope">
          <el-button link type="primary" icon="View" @click="handleView(scope.row)" v-hasPermi="['monitor:job:query']">
            {{ $t('monitor.common.detail') }}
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

    <el-dialog :title="$t('monitor.jobLog.detailTitle')" v-model="open" width="760px" append-to-body>
      <div class="job-log-detail-body">
        <el-descriptions :column="2" border>
          <el-descriptions-item :label="$t('monitor.jobLog.logId')">{{ form.logId }}</el-descriptions-item>
          <el-descriptions-item :label="$t('monitor.jobLog.taskId')">{{ form.taskId }}</el-descriptions-item>
          <el-descriptions-item label="TID" :span="2">{{ form.traceId || "-" }}</el-descriptions-item>
          <el-descriptions-item :label="$t('monitor.jobLog.taskName')">{{ form.taskName }}</el-descriptions-item>
          <el-descriptions-item :label="$t('monitor.jobLog.taskKey')">{{ form.taskKey }}</el-descriptions-item>
          <el-descriptions-item :label="$t('monitor.jobLog.triggerType')">{{ TRIGGER_LABELS[form.triggerType] || form.triggerType }}</el-descriptions-item>
          <el-descriptions-item :label="$t('monitor.jobLog.execStatus')">
            <el-tag :type="statusTagType(form.status)" style="margin-right: 8px">
              {{ STATUS_LABELS[form.status] || form.status }}
            </el-tag>
          </el-descriptions-item>
          <el-descriptions-item :label="$t('monitor.jobLog.scheduleSnapshot')" :span="2">{{ form.scheduleDesc }}</el-descriptions-item>
          <el-descriptions-item :label="$t('monitor.jobLog.startTime')">{{ parseTime(form.startedAt) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('monitor.jobLog.endTime')">{{ parseTime(form.finishedAt) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('monitor.jobLog.durationMs')">{{ form.durationMs }}</el-descriptions-item>
          <el-descriptions-item :label="$t('monitor.jobLog.logTime')">{{ parseTime(form.createTime) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('monitor.jobLog.taskArgs')" :span="2">{{ form.taskArgs }}</el-descriptions-item>
          <el-descriptions-item :label="$t('monitor.jobLog.taskKwargs')" :span="2">{{ form.taskKwargs }}</el-descriptions-item>
          <el-descriptions-item :label="$t('monitor.jobLog.logMessage')" :span="2">{{ form.message }}</el-descriptions-item>
          <el-descriptions-item :label="$t('monitor.jobLog.exceptionInfo')" :span="2">{{ form.exceptionInfo }}</el-descriptions-item>
        </el-descriptions>
      </div>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="open = false">{{ $t('monitor.common.close') }}</el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="JobLog">
import { getJob } from "@/api/monitor/job";
import { cleanJobLog, delJobLog, listJobLog } from "@/api/monitor/jobLog";
import { useI18n } from 'vue-i18n';

const { t } = useI18n();
const { proxy } = getCurrentInstance();
const route = useRoute();

const jobLogList = ref([]);
const open = ref(false);
const loading = ref(true);
const showSearch = ref(true);
const ids = ref([]);
const multiple = ref(true);
const total = ref(0);
const dateRange = ref([]);

const data = reactive({
  form: {},
  queryParams: {
    pageNum: 1,
    pageSize: 10,
    taskId: undefined,
    taskName: undefined,
    status: undefined,
    triggerType: undefined,
  },
});

const { queryParams, form } = toRefs(data);

// 执行状态标签（展示用，通过 i18n 取值；后端枚举 value 保持原样）
const STATUS_LABELS = computed(() => ({
  success: t("monitor.jobLog.statusSuccess"),
  failed: t("monitor.jobLog.statusFailed"),
  running: t("monitor.jobLog.statusRunning"),
  skipped: t("monitor.jobLog.statusSkipped"),
  revoked: t("monitor.jobLog.statusRevoked"),
}));

// 触发方式标签（展示用：scheduler=定时调度 / manual=页面手动执行 / once=单次触发）
const TRIGGER_LABELS = computed(() => ({
  scheduler: t("monitor.jobLog.triggerScheduler"),
  manual: t("monitor.jobLog.triggerManual"),
  once: t("monitor.jobLog.triggerOnce"),
}));

function statusTagType(status) {
  if (status === "success") return "success";
  if (status === "failed") return "danger";
  if (status === "running") return "warning";
  if (status === "skipped") return "info";
  if (status === "revoked") return "danger";
  return "";
}

function getList() {
  loading.value = true;
  listJobLog(proxy.addDateRange(queryParams.value, dateRange.value))
    .then((response) => {
      jobLogList.value = response.rows;
      total.value = response.total;
    })
    .finally(() => {
      loading.value = false;
    });
}

function handleClose() {
  proxy.$tab.closeOpenPage({ path: "/monitor/job" });
}

function handleQuery() {
  queryParams.value.pageNum = 1;
  getList();
}

function resetQuery() {
  dateRange.value = [];
  proxy.resetForm("queryRef");
  handleQuery();
}

function handleSelectionChange(selection) {
  ids.value = selection.map((item) => item.logId);
  multiple.value = !selection.length;
}

function handleView(row) {
  form.value = row;
  open.value = true;
}

function handleDelete() {
  proxy.$modal
    .confirm(t("monitor.jobLog.deleteConfirm", { id: ids.value.join(",") }))
    .then(() => delJobLog(ids.value.join(",")))
    .then(() => {
      getList();
      proxy.$modal.msgSuccess(t("monitor.common.deleteSuccess"));
    })
    .catch(() => {});
}

function handleClean() {
  proxy.$modal
    .confirm(t("monitor.jobLog.cleanConfirm"))
    .then(() => cleanJobLog())
    .then(() => {
      getList();
      proxy.$modal.msgSuccess(t("monitor.logininfor.cleanSuccess"));
    })
    .catch(() => {});
}

function handleExport() {
  proxy.download(
    "monitor/jobLog/export",
    {
      ...queryParams.value,
    },
    `job_log_${new Date().getTime()}.xlsx`
  );
}

(() => {
  const taskId = route.params && route.params.jobId;
  const routeTaskName = typeof route.query?.taskName === "string" ? route.query.taskName.trim() : "";
  if (routeTaskName) {
    queryParams.value.taskName = routeTaskName;
  }
  if (taskId !== undefined && taskId !== "0") {
    queryParams.value.taskId = taskId;
    if (queryParams.value.taskName) {
      getList();
      return;
    }
    getJob(taskId).then((response) => {
      queryParams.value.taskName = response.data.taskName;
      queryParams.value.taskId = response.data.taskId;
      getList();
    });
  } else {
    getList();
  }
})();
</script>

<style scoped>
.job-log-detail-body {
  max-width: 100%;
  overflow-x: auto;
}

.job-log-detail-body :deep(.el-descriptions) {
  width: 100%;
}

.job-log-detail-body :deep(.el-descriptions__table) {
  width: 100%;
  table-layout: fixed;
}

.job-log-detail-body :deep(.el-descriptions__cell) {
  word-break: break-all;
  overflow-wrap: anywhere;
}
</style>
