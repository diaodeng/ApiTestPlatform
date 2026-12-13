<template>
  <div class="app-container">
    <el-form :model="queryParams" ref="queryRef" :inline="true" v-show="showSearch">
      <el-form-item :label="$t('qtr.job.taskName')" prop="taskName">
        <el-input
          v-model="queryParams.taskName"
          :placeholder="$t('qtr.job.taskNamePlaceholder')"
          clearable
          style="width: 220px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="$t('qtr.job.scheduleType')" prop="scheduleType">
        <el-select v-model="queryParams.scheduleType" clearable :placeholder="$t('qtr.job.selectPlaceholder')" style="width: 160px">
          <el-option v-for="item in scheduleTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('qtr.job.executionMode')" prop="executionMode">
        <el-select v-model="queryParams.executionMode" clearable :placeholder="$t('qtr.job.selectPlaceholder')" style="width: 160px">
          <el-option v-for="item in executionModeOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('qtr.job.enabledStatus')" prop="enabled">
        <el-select v-model="queryParams.enabled" clearable :placeholder="$t('qtr.job.selectPlaceholder')" style="width: 160px">
          <el-option :label="$t('qtr.job.enabled')" :value="true" />
          <el-option :label="$t('qtr.job.disabled')" :value="false" />
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">{{ $t('qtr.job.search') }}</el-button>
        <el-button icon="Refresh" @click="resetQuery">{{ $t('qtr.job.reset') }}</el-button>
      </el-form-item>
    </el-form>

    <el-row :gutter="10" class="mb8">
      <el-col :span="1.5">
        <el-button type="primary" plain icon="Plus" @click="handleAdd" v-hasPermi="['qtr:job:add']">{{ $t('qtr.job.add') }}</el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button type="success" plain icon="Edit" :disabled="single" @click="handleUpdate" v-hasPermi="['qtr:job:edit']">
          {{ $t('qtr.job.edit') }}
        </el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button
          type="danger"
          plain
          icon="Delete"
          :disabled="multiple"
          @click="handleDelete"
          v-hasPermi="['qtr:job:remove']"
        >
          {{ $t('qtr.job.delete') }}
        </el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button type="warning" plain icon="Download" @click="handleExport" v-hasPermi="['qtr:job:export']">{{ $t('qtr.job.export') }}</el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button type="info" plain icon="Operation" @click="handleJobLog" v-hasPermi="['qtr:job:query']">{{ $t('qtr.job.viewLog') }}</el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button type="primary" plain icon="VideoPlay" @click="handleOpenRunningJobs" v-hasPermi="['qtr:job:query']">
          {{ $t('qtr.job.running') }}
        </el-button>
      </el-col>
      <right-toolbar v-model:showSearch="showSearch" @queryTable="getList"></right-toolbar>
    </el-row>

    <el-table v-loading="loading" :data="jobList" @selection-change="handleSelectionChange">
      <el-table-column type="selection" width="55" align="center" />
      <el-table-column :label="$t('qtr.job.colTaskId')" width="110" align="center" prop="taskId" />
      <el-table-column :label="$t('qtr.job.colTaskName')" align="center" prop="taskName" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('qtr.job.executionMode')" align="center" width="100">
        <template #default="scope">
          {{ executionModeLabel(scope.row.executionMode) }}
        </template>
      </el-table-column>
      <el-table-column :label="$t('qtr.job.scheduleType')" align="center" width="110">
        <template #default="scope">
          {{ scheduleTypeLabel(scope.row.scheduleType) }}
        </template>
      </el-table-column>
      <el-table-column :label="$t('qtr.job.colScheduleExpression')" align="center" min-width="220" :show-overflow-tooltip="true">
        <template #default="scope">
          {{ scheduleDisplay(scope.row) }}
        </template>
      </el-table-column>
      <el-table-column :label="$t('qtr.job.colLastStatus')" align="center" width="100">
        <template #default="scope">
          <el-tag :type="statusTagType(scope.row.lastStatus)">
            {{ scope.row.lastStatus || $t("qtr.job.notRunYet") }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="$t('qtr.job.colEnabled')" align="center" width="90">
        <template #default="scope">
          <el-switch v-model="scope.row.enabled" @change="handleStatusChange(scope.row)" />
        </template>
      </el-table-column>
      <el-table-column :label="$t('qtr.job.colAction')" align="center" width="270" class-name="small-padding fixed-width">
        <template #default="scope">
          <el-tooltip :content="$t('qtr.job.tooltipEdit')" placement="top">
            <el-button link type="primary" icon="Edit" @click="handleUpdate(scope.row)" v-hasPermi="['qtr:job:edit']" />
          </el-tooltip>
          <el-tooltip :content="$t('qtr.job.tooltipDelete')" placement="top">
            <el-button link type="primary" icon="Delete" @click="handleDelete(scope.row)" v-hasPermi="['qtr:job:remove']" />
          </el-tooltip>
          <el-tooltip :content="$t('qtr.job.tooltipRunOnce')" placement="top">
            <el-button link type="primary" icon="CaretRight" @click="handleRun(scope.row)" v-hasPermi="['qtr:job:run']" />
          </el-tooltip>
          <el-tooltip :content="$t('qtr.job.tooltipDetail')" placement="top">
            <el-button link type="primary" icon="View" @click="handleView(scope.row)" v-hasPermi="['qtr:job:query']" />
          </el-tooltip>
          <el-tooltip :content="$t('qtr.job.tooltipViewLog')" placement="top">
            <el-button link type="primary" icon="Operation" @click="handleJobLog(scope.row)" v-hasPermi="['qtr:job:query']" />
          </el-tooltip>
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

    <el-dialog :title="title" v-model="open" width="860px" append-to-body>
      <el-form ref="jobRef" :model="form" :rules="rules" label-width="120px">
        <el-row>
          <el-col :span="24">
            <el-form-item :label="$t('qtr.job.taskName')" prop="taskName">
              <el-input v-model="form.taskName" :placeholder="$t('qtr.job.taskNamePlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item :label="$t('qtr.job.testData')" prop="testData">
              <template #label>
                {{ $t('qtr.job.testData') }}
                <JobDocHelp :task-key="QTR_TASK_KEY" owner="qtr" @fill-example="handleFillExample" />
              </template>
              <RunDataConfig v-model:run-ids="runIds" v-model:run-type="runType"></RunDataConfig>
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <RunConfig label-width="120px" v-model:config-data="runConfigDataRef" @update="updateRunConfigData"></RunConfig>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('qtr.job.executionMode')" prop="executionMode">
              <el-select v-model="form.executionMode" :placeholder="$t('qtr.job.selectPlaceholder')">
                <el-option v-for="item in executionModeOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
            <el-alert
              v-if="form.executionMode === 'process' && processWorkerAvailable === false"
              :title="$t('qtr.job.processWorkerMissing')"
              type="warning"
              :closable="false"
              show-icon
              style="margin-bottom: 18px"
            />
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('qtr.job.scheduleType')" prop="scheduleType">
              <el-select v-model="form.scheduleType" :placeholder="$t('qtr.job.selectPlaceholder')">
                <el-option v-for="item in scheduleTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="24" v-if="form.scheduleType === 'crontab'">
            <el-form-item :label="$t('qtr.job.cronExpression')" prop="cronExpression">
              <el-input v-model="form.cronExpression" :placeholder="$t('qtr.job.cronPlaceholder')">
                <template #append>
                  <el-button type="primary" @click="handleShowCron">{{ $t('qtr.job.generateExpression') }}</el-button>
                </template>
              </el-input>
            </el-form-item>
          </el-col>
          <el-col :span="12" v-if="form.scheduleType === 'interval'">
            <el-form-item :label="$t('qtr.job.intervalEvery')" prop="intervalEvery">
              <el-input-number v-model="form.intervalEvery" :min="1" controls-position="right" />
            </el-form-item>
          </el-col>
          <el-col :span="12" v-if="form.scheduleType === 'interval'">
            <el-form-item :label="$t('qtr.job.intervalPeriod')" prop="intervalPeriod">
              <el-select v-model="form.intervalPeriod" :placeholder="$t('qtr.job.selectPlaceholder')">
                <el-option v-for="item in intervalPeriodOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="24" v-if="form.scheduleType === 'once'">
            <el-form-item :label="$t('qtr.job.triggerTime')" prop="oneOffEta">
              <el-date-picker
                v-model="form.oneOffEta"
                type="datetime"
                value-format="YYYY-MM-DD HH:mm:ss"
                :placeholder="$t('qtr.job.triggerTimePlaceholder')"
              />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('qtr.job.allowConcurrent')" prop="allowConcurrent">
              <el-switch v-model="form.allowConcurrent" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('qtr.job.lockTtl')" prop="lockTtlSeconds">
              <el-input-number v-model="form.lockTtlSeconds" :min="30" controls-position="right" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('qtr.job.enabledStatus')" prop="enabled">
              <el-switch v-model="form.enabled" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item :label="$t('qtr.job.remark')" prop="remark">
              <el-input v-model="form.remark" type="textarea" :rows="2" />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button type="primary" @click="submitForm">{{ $t('qtr.job.confirm') }}</el-button>
          <el-button @click="cancel">{{ $t('qtr.job.cancel') }}</el-button>
        </div>
      </template>
    </el-dialog>

    <el-dialog :title="$t('qtr.job.cronDialogTitle')" v-model="openCron" append-to-body destroy-on-close>
      <crontab ref="crontabRef" @hide="openCron = false" @fill="crontabFill" :expression="expression" />
    </el-dialog>

    <el-dialog :title="$t('qtr.job.runningDialogTitle')" v-model="runningOpen" width="980px" append-to-body>
      <el-button type="primary" plain icon="Refresh" @click="getRunningJobs" :loading="runningLoading" style="margin-bottom: 12px">
        {{ $t('qtr.job.refresh') }}
      </el-button>
      <el-table :data="runningTasks" v-loading="runningLoading" max-height="460">
        <el-table-column :label="$t('qtr.job.colCeleryTaskId')" prop="celeryTaskId" min-width="260" :show-overflow-tooltip="true" />
        <el-table-column :label="$t('qtr.job.colTaskId')" prop="taskId" width="90" />
        <el-table-column :label="$t('qtr.job.colTaskName')" prop="taskName" min-width="160" :show-overflow-tooltip="true" />
        <el-table-column :label="$t('qtr.job.executionMode')" width="100">
          <template #default="scope">
            {{ executionModeLabel(scope.row.executionMode) }}
          </template>
        </el-table-column>
        <el-table-column :label="$t('qtr.job.colQueue')" prop="queueName" min-width="120" :show-overflow-tooltip="true" />
        <el-table-column :label="$t('qtr.job.colStatus')" prop="runtimeStateLabel" width="100" />
        <el-table-column :label="$t('qtr.job.colWorker')" prop="worker" min-width="170" :show-overflow-tooltip="true" />
        <el-table-column :label="$t('qtr.job.colStartTime')" prop="startedAt" min-width="150" />
        <el-table-column :label="$t('qtr.job.colAction')" width="170" fixed="right">
          <template #default="scope">
            <el-button link type="warning" @click="handleCancelRunningJob(scope.row)" v-hasPermi="['qtr:job:run']">
              {{ $t('qtr.job.cancelAction') }}
            </el-button>
            <el-button link type="danger" @click="handleTerminateRunningJob(scope.row)" v-hasPermi="['qtr:job:run']">
              {{ $t('qtr.job.terminateAction') }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="runningOpen = false">{{ $t('qtr.job.close') }}</el-button>
        </div>
      </template>
    </el-dialog>

    <el-dialog :title="$t('qtr.job.detailDialogTitle')" v-model="openView" width="760px" append-to-body>
      <el-descriptions :column="2" border>
        <el-descriptions-item :label="$t('qtr.job.colTaskId')">{{ form.taskId }}</el-descriptions-item>
        <el-descriptions-item :label="$t('qtr.job.colTaskName')">
          {{ form.taskName }}
          <JobDocHelp :task-key="form.taskKey || QTR_TASK_KEY" owner="qtr" />
        </el-descriptions-item>
        <el-descriptions-item :label="$t('qtr.job.executionMode')">{{ executionModeLabel(form.executionMode) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('qtr.job.colQueue')">{{ form.queueName }}</el-descriptions-item>
        <el-descriptions-item :label="$t('qtr.job.scheduleType')">{{ scheduleTypeLabel(form.scheduleType) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('qtr.job.colScheduleExpression')">{{ scheduleDisplay(form) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('qtr.job.colLastStatus')">{{ form.lastStatus || $t("qtr.job.notRunYet") }}</el-descriptions-item>
        <el-descriptions-item :label="$t('qtr.job.detailLastRun')">{{ parseTime(form.lastRunAt) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('qtr.job.detailRunCount')">{{ form.runCount }}</el-descriptions-item>
        <el-descriptions-item :label="$t('qtr.job.detailEnabled')">{{ form.enabled ? $t("qtr.job.enabled") : $t("qtr.job.disabled") }}</el-descriptions-item>
        <el-descriptions-item :label="$t('qtr.job.detailConcurrent')">{{ form.allowConcurrent ? $t("qtr.job.yes") : $t("qtr.job.no") }}</el-descriptions-item>
        <el-descriptions-item :label="$t('qtr.job.lockTtl')">{{ form.lockTtlSeconds }}</el-descriptions-item>
      </el-descriptions>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="openView = false">{{ $t('qtr.job.close') }}</el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="QtrJob">
import { useI18n } from "vue-i18n";
import RunConfig from "@/components/hrm/common/run/run-config.vue";
import RunDataConfig from "@/components/hrm/common/run/run-data-config.vue";
import JobDocHelp from "@/components/hrm/common/job-doc-help.vue";
import { initRunConfig } from "@/components/hrm/data-template.js";
import {
  addJob,
  cancelRunningJob,
  changeJobStatus,
  checkWorker,
  delJob,
  getJob,
  listJob,
  listRunningJobs,
  runJob,
  terminateRunningJob,
  updateJob,
} from "@/api/qtr/job.js";
import Crontab from "@/components/Crontab/index.vue";

const router = useRouter();
const { proxy } = getCurrentInstance();
const { t } = useI18n();

const QTR_TASK_KEY = "module_task.scheduler_qtr.job_run_test";
const QTR_QUEUE = "qtr";

const jobList = ref([]);
const open = ref(false);
const loading = ref(true);
const showSearch = ref(true);
const ids = ref([]);
const single = ref(true);
const multiple = ref(true);
const total = ref(0);
const title = ref("");
const openView = ref(false);
const openCron = ref(false);
const expression = ref("");
const runningOpen = ref(false);
const runningLoading = ref(false);
const runningTasks = ref([]);

const scheduleTypeOptions = computed(() => [
  { label: t("qtr.job.scheduleCron"), value: "crontab" },
  { label: t("qtr.job.scheduleInterval"), value: "interval" },
  { label: t("qtr.job.scheduleOnce"), value: "once" },
]);
const executionModeOptions = computed(() => [
  { label: t("qtr.job.modeThread"), value: "thread" },
  { label: t("qtr.job.modeProcess"), value: "process" },
]);
const intervalPeriodOptions = computed(() => [
  { label: t("qtr.job.periodSeconds"), value: "seconds" },
  { label: t("qtr.job.periodMinutes"), value: "minutes" },
  { label: t("qtr.job.periodHours"), value: "hours" },
  { label: t("qtr.job.periodDays"), value: "days" },
]);

function deepCopyInitRunConfig() {
  return JSON.parse(JSON.stringify(initRunConfig));
}

function parseRunConfigFromForm() {
  try {
    const parsed = JSON.parse(form.value.taskKwargs || "{}");
    if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
      return { ...deepCopyInitRunConfig(), ...parsed };
    }
    return deepCopyInitRunConfig();
  } catch (error) {
    return deepCopyInitRunConfig();
  }
}

function setRunConfigField(field, value) {
  const config = parseRunConfigFromForm();
  config[field] = value;
  form.value.taskKwargs = JSON.stringify(config);
}

/**
 * 把问号帮助中的参数示例填入任务参数。
 * 示例为 job_run_test 的完整参数对象，直接整体覆盖当前参数。
 */
function handleFillExample(exampleJson) {
  if (!exampleJson) return;
  form.value.taskKwargs = exampleJson;
}

const runConfigDataRef = computed(() => {
  return parseRunConfigFromForm();
});

const runType = computed({
  get() {
    return parseRunConfigFromForm().runType;
  },
  set(newValue) {
    setRunConfigField("runType", newValue);
  },
});

const runIds = computed({
  get() {
    return parseRunConfigFromForm().ids || [];
  },
  set(newValue) {
    setRunConfigField("ids", newValue);
  },
});

const validateTestData = (rule, value, callback) => {
  if (!runType.value || !runIds.value || runIds.value.length <= 0) {
    callback(new Error(t("qtr.job.ruleTestData")));
    return;
  }
  callback();
};

const validateSchedule = (rule, value, callback) => {
  if (form.value.scheduleType === "crontab" && !form.value.cronExpression) {
    callback(new Error(t("qtr.job.ruleCronEmpty")));
    return;
  }
  if (form.value.scheduleType === "interval" && !form.value.intervalEvery) {
    callback(new Error(t("qtr.job.ruleIntervalEveryEmpty")));
    return;
  }
  if (form.value.scheduleType === "interval" && !form.value.intervalPeriod) {
    callback(new Error(t("qtr.job.ruleIntervalPeriodEmpty")));
    return;
  }
  if (form.value.scheduleType === "once" && !form.value.oneOffEta) {
    callback(new Error(t("qtr.job.ruleTriggerTimeEmpty")));
    return;
  }
  callback();
};

const data = reactive({
  form: {},
  queryParams: {
    pageNum: 1,
    pageSize: 10,
    taskName: undefined,
    scheduleType: undefined,
    executionMode: undefined,
    enabled: undefined,
  },
  rules: {
    taskName: [{ required: true, message: t("qtr.job.ruleTaskName"), trigger: "blur" }],
    testData: [{ required: true, message: t("qtr.job.ruleTestDataEmpty"), trigger: "change", validator: validateTestData }],
    executionMode: [{ required: true, message: t("qtr.job.ruleExecutionMode"), trigger: "change" }],
    scheduleType: [{ required: true, message: t("qtr.job.ruleScheduleType"), trigger: "change" }],
    cronExpression: [{ validator: validateSchedule, trigger: "blur" }],
    intervalEvery: [{ validator: validateSchedule, trigger: "change" }],
    intervalPeriod: [{ validator: validateSchedule, trigger: "change" }],
    oneOffEta: [{ validator: validateSchedule, trigger: "change" }],
  },
});

const { queryParams, form, rules } = toRefs(data);

/** 进程模式 Worker 是否在线（null=尚未检测） */
const processWorkerAvailable = ref(null);
/** 是否正在检测 Worker */
const checkingWorker = ref(false);

/**
 * 检查进程模式 Celery Worker 是否在线。
 */
async function doCheckWorker() {
  if (form.value.executionMode !== "process") {
    processWorkerAvailable.value = null;
    return;
  }
  checkingWorker.value = true;
  try {
    const res = await checkWorker();
    processWorkerAvailable.value = res?.data?.available ?? false;
  } catch {
    processWorkerAvailable.value = false;
  } finally {
    checkingWorker.value = false;
  }
}

// 当用户切换执行方式为"进程"时，自动检测 Worker 状态
watch(() => form.value.executionMode, () => {
  doCheckWorker();
});

function defaultForm() {
  return {
    taskId: undefined,
    taskName: undefined,
    taskKey: QTR_TASK_KEY,
    queueName: QTR_QUEUE,
    executionMode: "thread",
    scheduleType: "crontab",
    cronExpression: "0 0 * * *",
    intervalEvery: 1,
    intervalPeriod: "minutes",
    oneOffEta: undefined,
    taskArgs: "[]",
    taskKwargs: JSON.stringify(deepCopyInitRunConfig()),
    enabled: true,
    allowConcurrent: false,
    lockTtlSeconds: 3600,
    remark: "",
  };
}

function normalizeFormData(data) {
  return {
    ...defaultForm(),
    ...data,
    taskKey: QTR_TASK_KEY,
    queueName: QTR_QUEUE,
    executionMode: data?.executionMode || "thread",
    taskArgs: "[]",
    taskKwargs: data?.taskKwargs || JSON.stringify(deepCopyInitRunConfig()),
  };
}

function updateRunConfigData(configData) {
  const config = configData || deepCopyInitRunConfig();
  form.value.taskKwargs = JSON.stringify(config);
}

function scheduleTypeLabel(value) {
  const found = scheduleTypeOptions.find((item) => item.value === value);
  return found ? found.label : value || "-";
}

function executionModeLabel(value) {
  const found = executionModeOptions.find((item) => item.value === value);
  return found ? found.label : value || "-";
}

function scheduleDisplay(row) {
  if (!row) return "-";
  if (row.scheduleType === "interval") {
    return `every ${row.intervalEvery} ${row.intervalPeriod}`;
  }
  if (row.scheduleType === "once") {
    return row.oneOffEta || "-";
  }
  return row.cronExpression || "-";
}

function statusTagType(status) {
  if (status === "success") return "success";
  if (status === "failed") return "danger";
  if (status === "running") return "warning";
  if (status === "skipped") return "info";
  return "";
}

function getList() {
  loading.value = true;
  listJob(queryParams.value)
    .then((response) => {
      jobList.value = response.rows;
      total.value = response.total;
    })
    .finally(() => {
      loading.value = false;
    });
}

function cancel() {
  open.value = false;
  reset();
}

function reset() {
  form.value = defaultForm();
  proxy.resetForm("jobRef");
}

function handleQuery() {
  queryParams.value.pageNum = 1;
  getList();
}

function resetQuery() {
  proxy.resetForm("queryRef");
  handleQuery();
}

function handleSelectionChange(selection) {
  ids.value = selection.map((item) => item.taskId);
  single.value = selection.length !== 1;
  multiple.value = !selection.length;
}

function handleStatusChange(row) {
  const enableConfirmKey = row.enabled ? "qtr.job.enableConfirm" : "qtr.job.disableConfirm";
  const enableSuccessKey = row.enabled ? "qtr.job.enableSuccess" : "qtr.job.disableSuccess";
  proxy.$modal
    .confirm(t(enableConfirmKey, { name: row.taskName }))
    .then(() => changeJobStatus(row.taskId, row.enabled))
    .then(() => {
      proxy.$modal.msgSuccess(t(enableSuccessKey));
    })
    .catch(() => {
      row.enabled = !row.enabled;
    });
}

function handleRun(row) {
  proxy.$modal
    .confirm(t("qtr.job.runConfirm", { name: row.taskName }))
    .then(() => runJob(row.taskId))
    .then(() => {
      proxy.$modal.msgSuccess(t("qtr.job.runSubmitted"));
    })
    .catch(() => {});
}

function handleView(row) {
  getJob(row.taskId).then((response) => {
    form.value = normalizeFormData(response.data);
    openView.value = true;
  });
}

function handleShowCron() {
  expression.value = form.value.cronExpression;
  openCron.value = true;
}

function crontabFill(value) {
  form.value.cronExpression = value;
}

function handleJobLog(row) {
  const taskId = row?.taskId || 0;
  const taskName = row?.taskName;
  router.push({
    path: "/qtr/qtr-job-log/index/" + taskId,
    query: taskName ? { taskName } : undefined,
  });
}

function handleOpenRunningJobs() {
  runningOpen.value = true;
  getRunningJobs();
}

function getRunningJobs() {
  runningLoading.value = true;
  listRunningJobs()
    .then((response) => {
      runningTasks.value = response.data || [];
    })
    .finally(() => {
      runningLoading.value = false;
    });
}

function handleCancelRunningJob(row) {
  if (!row?.celeryTaskId) return;
  proxy.$modal
    .confirm(t("qtr.job.cancelConfirm", { name: row.taskName || row.taskId || row.celeryTaskId }))
    .then(() => cancelRunningJob(row.celeryTaskId))
    .then(() => {
      proxy.$modal.msgSuccess(t("qtr.job.cancelSent"));
      getRunningJobs();
    })
    .catch(() => {});
}

function handleTerminateRunningJob(row) {
  if (!row?.celeryTaskId) return;
  proxy.$modal
    .confirm(t("qtr.job.terminateConfirm", { name: row.taskName || row.taskId || row.celeryTaskId }))
    .then(() => terminateRunningJob(row.celeryTaskId))
    .then(() => {
      proxy.$modal.msgSuccess(t("qtr.job.terminateSent"));
      getRunningJobs();
    })
    .catch(() => {});
}

function handleAdd() {
  reset();
  open.value = true;
  title.value = t("qtr.job.addTitle");
}

function handleUpdate(row) {
  reset();
  const taskId = row?.taskId || ids.value[0];
  getJob(taskId).then((response) => {
    form.value = normalizeFormData(response.data);
    open.value = true;
    title.value = t("qtr.job.updateTitle");
  });
}

function submitForm() {
  proxy.$refs["jobRef"].validate(async (valid) => {
    if (!valid) return;

    const doSave = () => {
      const payload = { ...form.value };
      payload.taskKey = QTR_TASK_KEY;
      payload.queueName = undefined;
      payload.taskArgs = "[]";
      payload.taskKwargs = form.value.taskKwargs || JSON.stringify(deepCopyInitRunConfig());
      if (payload.scheduleType !== "crontab") payload.cronExpression = undefined;
      if (payload.scheduleType !== "interval") {
        payload.intervalEvery = undefined;
        payload.intervalPeriod = undefined;
      }
      if (payload.scheduleType !== "once") payload.oneOffEta = undefined;

      if (payload.taskId !== undefined) {
        updateJob(payload).then(() => {
          proxy.$modal.msgSuccess(t("qtr.job.updateSuccess"));
          open.value = false;
          getList();
        });
      } else {
        addJob(payload).then(() => {
          proxy.$modal.msgSuccess(t("qtr.job.addSuccess"));
          open.value = false;
          getList();
        });
      }
    };

    // 如果选择了进程模式，但 Worker 不可用，弹框警告
    if (form.value.executionMode === "process" && processWorkerAvailable.value === false) {
      proxy.$modal
        .confirm(
          t("qtr.job.workerMissingConfirm"),
          t("qtr.job.workerMissingTitle"),
          { confirmButtonText: t("qtr.job.workerMissingConfirmOk"), cancelButtonText: t("qtr.job.cancel"), type: "warning", dangerouslyUseHTMLString: true }
        )
        .then(() => {
          doSave();
        })
        .catch(() => {});
      return;
    }

    doSave();
  });
}

function handleDelete(row) {
  const taskIds = row?.taskId || ids.value.join(",");
  proxy.$modal
    .confirm(t("qtr.job.deleteConfirm", { ids: taskIds }))
    .then(() => delJob(taskIds))
    .then(() => {
      getList();
      proxy.$modal.msgSuccess(t("qtr.job.deleteSuccess"));
    })
    .catch(() => {});
}

function handleExport() {
  proxy.download(
    "qtr/job/export",
    {
      ...queryParams.value,
    },
    `job_${new Date().getTime()}.xlsx`
  );
}

reset();
getList();
</script>
