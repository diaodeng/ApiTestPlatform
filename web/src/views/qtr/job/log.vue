<template>
  <div class="app-container">
    <el-form :model="queryParams" ref="queryRef" :inline="true" v-show="showSearch" label-width="80px">
      <el-form-item :label="$t('qtr.job.colTaskName')" prop="taskName">
        <el-input
          v-model="queryParams.taskName"
          :placeholder="$t('qtr.job.taskNamePlaceholder')"
          clearable
          style="width: 220px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item label="TID" prop="traceId">
        <el-input
          v-model="queryParams.traceId"
          :placeholder="$t('qtr.job.log.tidPlaceholder')"
          clearable
          style="width: 220px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="$t('qtr.job.log.execStatus')" prop="status">
        <el-select v-model="queryParams.status" clearable :placeholder="$t('qtr.job.selectPlaceholder')" style="width: 160px">
          <el-option :label="$t('qtr.job.log.statusSuccess')" value="success" />
          <el-option :label="$t('qtr.job.log.statusFailed')" value="failed" />
          <el-option :label="$t('qtr.job.log.statusRunning')" value="running" />
          <el-option :label="$t('qtr.job.log.statusSkipped')" value="skipped" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('qtr.job.log.triggerType')" prop="triggerType">
        <el-select v-model="queryParams.triggerType" clearable :placeholder="$t('qtr.job.selectPlaceholder')" style="width: 160px">
          <el-option :label="$t('qtr.job.log.triggerScheduler')" value="scheduler" />
          <el-option :label="$t('qtr.job.log.triggerManual')" value="manual" />
          <el-option :label="$t('qtr.job.log.triggerOnce')" value="once" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('qtr.job.log.execTime')" style="width: 320px">
        <el-date-picker
          v-model="dateRange"
          value-format="YYYY-MM-DD"
          type="daterange"
          range-separator="-"
          :start-placeholder="$t('qtr.job.log.startDate')"
          :end-placeholder="$t('qtr.job.log.endDate')"
        />
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">{{ $t('qtr.job.search') }}</el-button>
        <el-button icon="Refresh" @click="resetQuery">{{ $t('qtr.job.reset') }}</el-button>
      </el-form-item>
    </el-form>

    <el-row :gutter="10" class="mb8">
      <el-col :span="1.5">
        <el-button type="danger" plain icon="Delete" :disabled="multiple" @click="handleDelete" v-hasPermi="['qtr:job:remove']">
          {{ $t('qtr.job.delete') }}
        </el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button type="danger" plain icon="Delete" @click="handleClean" v-hasPermi="['qtr:job:remove']">{{ $t('qtr.job.log.clean') }}</el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button type="warning" plain icon="Download" @click="handleExport" v-hasPermi="['qtr:job:export']">{{ $t('qtr.job.export') }}</el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button type="warning" plain icon="Close" @click="handleClose">{{ $t('qtr.job.log.close') }}</el-button>
      </el-col>
      <right-toolbar v-model:showSearch="showSearch" @queryTable="getList"></right-toolbar>
    </el-row>

    <el-table v-loading="loading" :data="jobLogList" @selection-change="handleSelectionChange">
      <el-table-column type="selection" width="55" align="center" />
      <el-table-column :label="$t('qtr.job.log.colLogId')" width="90" align="center" prop="logId" />
      <el-table-column :label="$t('qtr.job.colTaskId')" width="90" align="center" prop="taskId" />
      <el-table-column label="TID" align="center" prop="traceId" width="220" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('qtr.job.colTaskName')" align="center" prop="taskName" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('qtr.job.log.colTaskKey')" align="center" prop="taskKey" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('qtr.job.log.triggerType')" align="center" prop="triggerType" width="110" />
      <el-table-column :label="$t('qtr.job.log.execStatus')" align="center" width="100">
        <template #default="scope">
          <el-tag :type="statusTagType(scope.row.status)">
            {{ scope.row.status }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="$t('qtr.job.log.colMessage')" align="center" prop="message" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('qtr.job.log.execTime')" align="center" prop="createTime" width="180">
        <template #default="scope">
          <span>{{ parseTime(scope.row.createTime) }}</span>
        </template>
      </el-table-column>
      <el-table-column :label="$t('qtr.job.colAction')" align="center" class-name="small-padding fixed-width">
        <template #default="scope">
          <el-button link type="primary" icon="View" @click="handleView(scope.row)" v-hasPermi="['qtr:job:query']">{{ $t('qtr.job.log.detailAction') }}</el-button>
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

    <el-dialog :title="$t('qtr.job.log.detailTitle')" v-model="open" width="760px" append-to-body>
      <div class="job-log-detail-body">
        <el-descriptions :column="2" border>
          <el-descriptions-item :label="$t('qtr.job.log.colLogId')">{{ form.logId }}</el-descriptions-item>
          <el-descriptions-item :label="$t('qtr.job.colTaskId')">{{ form.taskId }}</el-descriptions-item>
          <el-descriptions-item label="TID" :span="2">{{ form.traceId || "-" }}</el-descriptions-item>
          <el-descriptions-item :label="$t('qtr.job.colTaskName')">{{ form.taskName }}</el-descriptions-item>
          <el-descriptions-item :label="$t('qtr.job.log.colTaskKey')">{{ form.taskKey }}</el-descriptions-item>
          <el-descriptions-item :label="$t('qtr.job.log.triggerType')">{{ form.triggerType }}</el-descriptions-item>
          <el-descriptions-item :label="$t('qtr.job.log.execStatus')">{{ form.status }}</el-descriptions-item>
          <el-descriptions-item :label="$t('qtr.job.log.detailScheduleSnapshot')" :span="2">{{ form.scheduleDesc }}</el-descriptions-item>
          <el-descriptions-item :label="$t('qtr.job.log.detailStartedAt')">{{ parseTime(form.startedAt) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('qtr.job.log.detailFinishedAt')">{{ parseTime(form.finishedAt) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('qtr.job.log.detailDuration')">{{ form.durationMs }}</el-descriptions-item>
          <el-descriptions-item :label="$t('qtr.job.log.detailLogTime')">{{ parseTime(form.createTime) }}</el-descriptions-item>
          <el-descriptions-item :label="$t('qtr.job.log.detailTaskArgs')" :span="2">{{ form.taskArgs }}</el-descriptions-item>
          <el-descriptions-item :label="$t('qtr.job.log.detailTaskKwargs')" :span="2">{{ form.taskKwargs }}</el-descriptions-item>
          <el-descriptions-item :label="$t('qtr.job.log.colMessage')" :span="2">{{ form.message }}</el-descriptions-item>
          <el-descriptions-item :label="$t('qtr.job.log.detailException')" :span="2">{{ form.exceptionInfo }}</el-descriptions-item>
        </el-descriptions>
      </div>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="open = false">{{ $t('qtr.job.close') }}</el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="QtrJobLog">
import { useI18n } from "vue-i18n";
import { getJob } from "@/api/qtr/job.js";
import { cleanJobLog, delJobLog, listJobLog } from "@/api/qtr/jobLog.js";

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

function statusTagType(status) {
  if (status === "success") return "success";
  if (status === "failed") return "danger";
  if (status === "running") return "warning";
  if (status === "skipped") return "info";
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
  proxy.$tab.closeOpenPage({ path: "/hrm/qtr/qtr/job" });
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
    .confirm(t("qtr.job.log.deleteConfirm", { ids: ids.value.join(",") }))
    .then(() => delJobLog(ids.value.join(",")))
    .then(() => {
      getList();
      proxy.$modal.msgSuccess(t("qtr.job.log.deleteSuccess"));
    })
    .catch(() => {});
}

function handleClean() {
  proxy.$modal
    .confirm(t("qtr.job.log.cleanConfirm"))
    .then(() => cleanJobLog())
    .then(() => {
      getList();
      proxy.$modal.msgSuccess(t("qtr.job.log.cleanSuccess"));
    })
    .catch(() => {});
}

function handleExport() {
  proxy.download(
    "qtr/jobLog/export",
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
