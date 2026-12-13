<template>
  <div class="app-container">
    <el-form :model="queryParams" ref="queryRef" :inline="true" v-show="showSearch">
      <el-form-item :label="$t('monitor.job.taskName')" prop="taskName">
        <el-input
          v-model="queryParams.taskName"
          :placeholder="$t('monitor.job.taskNamePlaceholder')"
          clearable
          style="width: 220px"
          @keyup.enter="handleQuery"
        />
      </el-form-item>
      <el-form-item :label="$t('monitor.job.scheduleType')" prop="scheduleType">
        <el-select v-model="queryParams.scheduleType" clearable :placeholder="$t('monitor.common.pleaseSelect')" style="width: 160px">
          <el-option v-for="item in scheduleTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('monitor.job.executionMode')" prop="executionMode">
        <el-select v-model="queryParams.executionMode" clearable :placeholder="$t('monitor.common.pleaseSelect')" style="width: 160px">
          <el-option v-for="item in executionModeOptions" :key="item.value" :label="item.label" :value="item.value" />
        </el-select>
      </el-form-item>
      <el-form-item :label="$t('monitor.job.enabledStatus')" prop="enabled">
        <el-select v-model="queryParams.enabled" clearable :placeholder="$t('monitor.common.pleaseSelect')" style="width: 160px">
          <el-option :label="$t('monitor.common.enable')" :value="true" />
          <el-option :label="$t('monitor.common.disable')" :value="false" />
        </el-select>
      </el-form-item>
      <el-form-item>
        <el-button type="primary" icon="Search" @click="handleQuery">{{ $t('monitor.common.search') }}</el-button>
        <el-button icon="Refresh" @click="resetQuery">{{ $t('monitor.common.reset') }}</el-button>
      </el-form-item>
    </el-form>

    <el-row :gutter="10" class="mb8">
      <el-col :span="1.5">
        <el-button type="primary" plain icon="Plus" @click="handleAdd" v-hasPermi="['monitor:job:add']">{{ $t('monitor.common.add') }}</el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button
          type="success"
          plain
          icon="Edit"
          :disabled="single"
          @click="handleUpdate"
          v-hasPermi="['monitor:job:edit']"
        >
          {{ $t('monitor.common.edit') }}
        </el-button>
      </el-col>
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
        <el-button type="warning" plain icon="Download" @click="handleExport" v-hasPermi="['monitor:job:export']">
          {{ $t('monitor.common.export') }}
        </el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button type="info" plain icon="Operation" @click="handleJobLog" v-hasPermi="['monitor:job:query']">
          {{ $t('monitor.job.logs') }}
        </el-button>
      </el-col>
      <el-col :span="1.5">
        <el-button type="primary" plain icon="VideoPlay" @click="handleOpenRunningJobs" v-hasPermi="['monitor:job:query']">
          {{ $t('monitor.job.running') }}
        </el-button>
      </el-col>
      <right-toolbar v-model:showSearch="showSearch" @queryTable="getList"></right-toolbar>
    </el-row>

    <el-table v-loading="loading" :data="jobList" @selection-change="handleSelectionChange">
      <el-table-column type="selection" width="55" align="center" />
      <el-table-column :label="$t('monitor.jobLog.taskId')" width="90" align="center" prop="taskId" />
      <el-table-column :label="$t('monitor.job.taskName')" align="center" prop="taskName" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('monitor.jobLog.taskKey')" align="center" prop="taskKey" :show-overflow-tooltip="true" />
      <el-table-column :label="$t('monitor.job.executionMode')" align="center" width="100">
        <template #default="scope">
          {{ executionModeLabel(scope.row.executionMode) }}
        </template>
      </el-table-column>
      <el-table-column :label="$t('monitor.job.scheduleType')" align="center" width="110">
        <template #default="scope">
          {{ scheduleTypeLabel(scope.row.scheduleType) }}
        </template>
      </el-table-column>
      <el-table-column :label="$t('monitor.job.cronExpression')" align="center" min-width="220" :show-overflow-tooltip="true">
        <template #default="scope">
          {{ scheduleDisplay(scope.row) }}
        </template>
      </el-table-column>
      <el-table-column :label="$t('monitor.job.lastStatus')" align="center" width="100">
        <template #default="scope">
          <el-tag :type="statusTagType(scope.row.lastStatus)">
            {{ STATUS_LABELS[scope.row.lastStatus] || scope.row.lastStatus || $t('monitor.jobLog.statusNotRun') }}
          </el-tag>
        </template>
      </el-table-column>
      <el-table-column :label="$t('monitor.metrics.enabled')" align="center" width="90">
        <template #default="scope">
          <el-switch v-model="scope.row.enabled" @change="handleStatusChange(scope.row)" />
        </template>
      </el-table-column>
      <el-table-column :label="$t('monitor.common.operation')" align="center" width="270" class-name="small-padding fixed-width">
        <template #default="scope">
          <el-tooltip :content="$t('monitor.common.edit')" placement="top">
            <el-button link type="primary" icon="Edit" @click="handleUpdate(scope.row)" v-hasPermi="['monitor:job:edit']" />
          </el-tooltip>
          <el-tooltip :content="$t('monitor.common.delete')" placement="top">
            <el-button link type="primary" icon="Delete" @click="handleDelete(scope.row)" v-hasPermi="['monitor:job:remove']" />
          </el-tooltip>
          <el-tooltip :content="$t('monitor.job.runOnce')" placement="top">
            <el-button
              link
              type="primary"
              icon="CaretRight"
              @click="handleRun(scope.row)"
              v-hasPermi="['monitor:job:changeStatus']"
            />
          </el-tooltip>
          <el-tooltip :content="$t('monitor.job.taskDetail')" placement="top">
            <el-button link type="primary" icon="View" @click="handleView(scope.row)" v-hasPermi="['monitor:job:query']" />
          </el-tooltip>
          <el-tooltip :content="$t('monitor.job.viewLogs')" placement="top">
            <el-button link type="primary" icon="Operation" @click="handleJobLog(scope.row)" v-hasPermi="['monitor:job:query']" />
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
          <el-col :span="12">
            <el-form-item :label="$t('monitor.job.taskName')" prop="taskName">
              <el-input v-model="form.taskName" :placeholder="$t('monitor.job.taskNamePlaceholder')" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('monitor.job.taskKey')" prop="taskKey">
              <div class="taskkey-with-help">
                <el-select
                  v-model="form.taskKey"
                  filterable
                  :filter-method="filterTaskKeyOption"
                  @visible-change="handleTaskKeyDropdownToggle"
                  popper-class="taskkey-select-dropdown"
                  :placeholder="$t('monitor.job.taskKeyPlaceholder')"
                >
                  <el-option
                    v-for="item in filteredTaskKeyOptions"
                    :key="item.value"
                    :label="item.label"
                    :value="item.value"
                  >
                    <div class="taskkey-option">
                      <div class="taskkey-option-label">{{ item.label }}</div>
                      <div class="taskkey-option-key">{{ item.value }}</div>
                    </div>
                  </el-option>
                </el-select>
                <JobDocHelp :task-key="form.taskKey" @fill-example="handleFillExample" />
              </div>
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('monitor.job.executionMode')" prop="executionMode">
              <el-select v-model="form.executionMode" :placeholder="$t('monitor.common.pleaseSelect')">
                <el-option v-for="item in executionModeOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
            <el-alert
              v-if="form.executionMode === 'process' && processWorkerAvailable === false"
              :title="$t('monitor.job.processWorkerMissing')"
              type="warning"
              :closable="false"
              show-icon
              style="margin-bottom: 18px"
            />
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('monitor.job.scheduleType')" prop="scheduleType">
              <el-select v-model="form.scheduleType" :placeholder="$t('monitor.common.pleaseSelect')">
                <el-option v-for="item in scheduleTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="24" v-if="form.scheduleType === 'crontab'">
            <el-form-item :label="$t('monitor.job.cronExpression')" prop="cronExpression">
              <el-input v-model="form.cronExpression" :placeholder="$t('monitor.job.cronPlaceholder')">
                <template #append>
                  <el-button type="primary" @click="handleShowCron">{{ $t('monitor.job.genExpression') }}</el-button>
                </template>
              </el-input>
            </el-form-item>
          </el-col>
          <el-col :span="12" v-if="form.scheduleType === 'interval'">
            <el-form-item :label="$t('monitor.job.intervalEvery')" prop="intervalEvery">
              <el-input-number v-model="form.intervalEvery" :min="1" controls-position="right" />
            </el-form-item>
          </el-col>
          <el-col :span="12" v-if="form.scheduleType === 'interval'">
            <el-form-item :label="$t('monitor.job.intervalPeriod')" prop="intervalPeriod">
              <el-select v-model="form.intervalPeriod" :placeholder="$t('monitor.common.pleaseSelect')">
                <el-option v-for="item in intervalPeriodOptions" :key="item.value" :label="item.label" :value="item.value" />
              </el-select>
            </el-form-item>
          </el-col>
          <el-col :span="24" v-if="form.scheduleType === 'once'">
            <el-form-item :label="$t('monitor.job.oneOffEta')" prop="oneOffEta">
              <el-date-picker
                v-model="form.oneOffEta"
                type="datetime"
                value-format="YYYY-MM-DD HH:mm:ss"
                :placeholder="$t('monitor.job.oneOffEtaPlaceholder')"
              />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item prop="taskKwargs">
              <template #label>
                {{ $t('monitor.job.taskKwargs') }}
                <JobDocHelp :task-key="form.taskKey" @fill-example="handleFillExample" />
              </template>
              <AceEditor
                v-model:content="form.taskKwargs"
                lang="json"
                themes="monokai"
                height="220px"
                width="700px"
                :placeholder="$t('monitor.job.taskKwargsPlaceholder')"
              />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('monitor.job.allowConcurrent')" prop="allowConcurrent">
              <el-switch v-model="form.allowConcurrent" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('monitor.job.lockTtlSeconds')" prop="lockTtlSeconds">
              <el-input-number v-model="form.lockTtlSeconds" :min="30" controls-position="right" />
            </el-form-item>
          </el-col>
          <el-col :span="12">
            <el-form-item :label="$t('monitor.job.enabledStatus')" prop="enabled">
              <el-switch v-model="form.enabled" />
            </el-form-item>
          </el-col>
          <el-col :span="24">
            <el-form-item :label="$t('monitor.common.remark')" prop="remark">
              <el-input v-model="form.remark" type="textarea" :rows="2" />
            </el-form-item>
          </el-col>
        </el-row>
      </el-form>
      <template #footer>
        <div class="dialog-footer">
          <el-button type="primary" @click="submitForm">{{ $t('monitor.common.confirm') }}</el-button>
          <el-button @click="cancel">{{ $t('monitor.common.cancel') }}</el-button>
        </div>
      </template>
    </el-dialog>

    <el-dialog :title="$t('monitor.job.cronGenTitle')" v-model="openCron" append-to-body destroy-on-close>
      <crontab ref="crontabRef" @hide="openCron = false" @fill="crontabFill" :expression="expression" />
    </el-dialog>

    <el-dialog :title="$t('monitor.job.runningJobsTitle')" v-model="runningOpen" width="980px" append-to-body>
      <el-button type="primary" plain icon="Refresh" @click="getRunningJobs" :loading="runningLoading" style="margin-bottom: 12px">
        {{ $t('monitor.common.refresh') }}
      </el-button>
      <el-table :data="runningTasks" v-loading="runningLoading" max-height="460">
        <el-table-column :label="$t('monitor.job.celeryTaskId')" prop="celeryTaskId" min-width="260" :show-overflow-tooltip="true" />
        <el-table-column :label="$t('monitor.jobLog.taskId')" prop="taskId" width="90" />
        <el-table-column :label="$t('monitor.job.taskName')" prop="taskName" min-width="160" :show-overflow-tooltip="true" />
        <el-table-column :label="$t('monitor.job.executionMode')" width="100">
          <template #default="scope">
            {{ executionModeLabel(scope.row.executionMode) }}
          </template>
        </el-table-column>
        <el-table-column :label="$t('monitor.job.queue')" prop="queueName" min-width="120" :show-overflow-tooltip="true" />
        <el-table-column :label="$t('monitor.common.status')" prop="runtimeStateLabel" width="100" />
        <el-table-column label="Worker" prop="worker" min-width="170" :show-overflow-tooltip="true" />
        <el-table-column :label="$t('monitor.job.startTime')" prop="startedAt" min-width="150" />
        <el-table-column :label="$t('monitor.common.operation')" width="170" fixed="right">
          <template #default="scope">
            <el-button link type="warning" @click="handleCancelRunningJob(scope.row)" v-hasPermi="['monitor:job:changeStatus']">
              {{ $t('monitor.job.cancel') }}
            </el-button>
            <el-button link type="danger" @click="handleTerminateRunningJob(scope.row)" v-hasPermi="['monitor:job:changeStatus']">
              {{ $t('monitor.job.terminate') }}
            </el-button>
          </template>
        </el-table-column>
      </el-table>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="runningOpen = false">{{ $t('monitor.common.close') }}</el-button>
        </div>
      </template>
    </el-dialog>

    <el-dialog :title="$t('monitor.job.taskDetail')" v-model="openView" width="760px" append-to-body>
      <el-descriptions :column="2" border>
        <el-descriptions-item :label="$t('monitor.jobLog.taskId')">{{ form.taskId }}</el-descriptions-item>
        <el-descriptions-item :label="$t('monitor.job.taskName')">{{ form.taskName }}</el-descriptions-item>
        <el-descriptions-item :label="$t('monitor.jobLog.taskKey')">
          {{ form.taskKey }}
          <JobDocHelp :task-key="form.taskKey" />
        </el-descriptions-item>
        <el-descriptions-item :label="$t('monitor.job.executionMode')">{{ executionModeLabel(form.executionMode) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('monitor.job.queue')">{{ form.queueName }}</el-descriptions-item>
        <el-descriptions-item :label="$t('monitor.job.scheduleType')">{{ scheduleTypeLabel(form.scheduleType) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('monitor.job.cronExpression')">{{ scheduleDisplay(form) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('monitor.job.lastStatus')">{{ STATUS_LABELS[form.lastStatus] || form.lastStatus || $t('monitor.jobLog.statusNotRun') }}</el-descriptions-item>
        <el-descriptions-item :label="$t('monitor.job.lastRunAt')">{{ parseTime(form.lastRunAt) }}</el-descriptions-item>
        <el-descriptions-item :label="$t('monitor.job.runCount')">{{ form.runCount }}</el-descriptions-item>
        <el-descriptions-item :label="$t('monitor.job.isEnabled')">{{ form.enabled ? $t('monitor.common.enable') : $t('monitor.common.disable') }}</el-descriptions-item>
        <el-descriptions-item :label="$t('monitor.job.allowConcurrent')">{{ form.allowConcurrent ? $t('monitor.common.yes') : $t('monitor.common.no') }}</el-descriptions-item>
        <el-descriptions-item :label="$t('monitor.job.lockTtlSeconds')">{{ form.lockTtlSeconds }}</el-descriptions-item>
        <el-descriptions-item :label="$t('monitor.job.taskKwargs')" :span="2">{{ form.taskKwargs }}</el-descriptions-item>
      </el-descriptions>
      <template #footer>
        <div class="dialog-footer">
          <el-button @click="openView = false">{{ $t('monitor.common.close') }}</el-button>
        </div>
      </template>
    </el-dialog>
  </div>
</template>

<script setup name="Job">
import {
  addJob,
  cancelRunningJob,
  changeJobStatus,
  checkWorker,
  delJob,
  getJob,
  listJob,
  listRunningJobs,
  listTaskKeyOptions,
  runJob,
  terminateRunningJob,
  updateJob,
} from "@/api/monitor/job";
import Crontab from "@/components/Crontab";
import AceEditor from "@/components/hrm/common/ace-editor.vue";
import JobDocHelp from "@/components/hrm/common/job-doc-help.vue";
import { useI18n } from 'vue-i18n';

const { t } = useI18n();
const router = useRouter();
const { proxy } = getCurrentInstance();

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
const taskKeyOptions = ref([]);
const runningOpen = ref(false);
const runningLoading = ref(false);
const runningTasks = ref([]);

// 调度类型/执行方式选项（label 为展示文案走 i18n，value 为逻辑值保持原样）
const scheduleTypeOptions = computed(() => [
  { label: "Cron", value: "crontab" },
  { label: t("monitor.job.interval"), value: "interval" },
  { label: t("monitor.job.once"), value: "once" },
]);
const executionModeOptions = computed(() => [
  { label: t("monitor.job.thread"), value: "thread" },
  { label: t("monitor.job.process"), value: "process" },
]);
const intervalPeriodOptions = computed(() => [
  { label: t("monitor.job.seconds"), value: "seconds" },
  { label: t("monitor.job.minutes"), value: "minutes" },
  { label: t("monitor.job.hours"), value: "hours" },
  { label: t("monitor.job.days"), value: "days" },
]);

const validateJsonObject = (rule, value, callback) => {
  try {
    const parsed = JSON.parse(value || "{}");
    if (parsed === null || Array.isArray(parsed) || typeof parsed !== "object") {
      callback(new Error(t("monitor.job.mustBeJsonObject")));
      return;
    }
    callback();
  } catch (error) {
    callback(new Error(t("monitor.job.jsonInvalid")));
  }
};

const validateSchedule = (rule, value, callback) => {
  if (form.value.scheduleType === "crontab" && !form.value.cronExpression) {
    callback(new Error(t("monitor.job.cronRequired")));
    return;
  }
  if (form.value.scheduleType === "interval" && !form.value.intervalEvery) {
    callback(new Error(t("monitor.job.intervalEveryRequired")));
    return;
  }
  if (form.value.scheduleType === "interval" && !form.value.intervalPeriod) {
    callback(new Error(t("monitor.job.intervalPeriodRequired")));
    return;
  }
  if (form.value.scheduleType === "once" && !form.value.oneOffEta) {
    callback(new Error(t("monitor.job.oneOffEtaRequired")));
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
    taskName: [{ required: true, message: t("monitor.job.taskNameRequired"), trigger: "blur" }],
    taskKey: [{ required: true, message: t("monitor.job.taskKeyRequired"), trigger: "change" }],
    executionMode: [{ required: true, message: t("monitor.job.executionModeRequired"), trigger: "change" }],
    scheduleType: [{ required: true, message: t("monitor.job.scheduleTypeRequired"), trigger: "change" }],
    cronExpression: [{ validator: validateSchedule, trigger: "blur" }],
    intervalEvery: [{ validator: validateSchedule, trigger: "change" }],
    intervalPeriod: [{ validator: validateSchedule, trigger: "change" }],
    oneOffEta: [{ validator: validateSchedule, trigger: "change" }],
    taskKwargs: [{ validator: validateJsonObject, trigger: "blur" }],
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

function defaultTaskKey() {
  return taskKeyOptions.value?.[0]?.value || "module_task.scheduler_test.job";
}

function defaultForm() {
  return {
    taskId: undefined,
    taskName: undefined,
    taskKey: defaultTaskKey(),
    queueName: "sys",
    executionMode: "thread",
    scheduleType: "crontab",
    cronExpression: "0 0 * * *",
    intervalEvery: 1,
    intervalPeriod: "minutes",
    oneOffEta: undefined,
    taskArgs: "[]",
    taskKwargs: "{}",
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
    taskArgs: "[]",
    taskKwargs: data?.taskKwargs || "{}",
    queueName: "sys",
    executionMode: data?.executionMode || "thread",
    taskKey: data?.taskKey || defaultTaskKey(),
  };
}

function executionModeLabel(value) {
  const found = executionModeOptions.value.find((item) => item.value === value);
  return found ? found.label : value || "-";
}

function scheduleTypeLabel(value) {
  const found = scheduleTypeOptions.value.find((item) => item.value === value);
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

// 最近状态标签（展示用走 i18n，与调度日志页 log.vue 的 STATUS_LABELS 同口径；后端枚举 value 保持原样）
const STATUS_LABELS = computed(() => ({
  success: t("monitor.jobLog.statusSuccess"),
  failed: t("monitor.jobLog.statusFailed"),
  running: t("monitor.jobLog.statusRunning"),
  skipped: t("monitor.jobLog.statusSkipped"),
  revoked: t("monitor.jobLog.statusRevoked"),
}));

function statusTagType(status) {
  if (status === "success") return "success";
  if (status === "failed") return "danger";
  if (status === "running") return "warning";
  if (status === "skipped") return "info";
  if (status === "revoked") return "danger";
  return "";
}

function getTaskKeyOptions() {
  listTaskKeyOptions().then((response) => {
    taskKeyOptions.value = response.data || [];
    filteredTaskKeyOptions.value = taskKeyOptions.value;
    if (!form.value.taskId && !form.value.taskKey) {
      form.value.taskKey = defaultTaskKey();
    }
  });
}

/** 任务下拉当前展示的选项（受关键字过滤） */
const filteredTaskKeyOptions = ref([]);

/**
 * 任务下拉自定义过滤：同时匹配中文名与任务注册键（不区分大小写）。
 * 输入"清理"或"cleanup"都能命中同一个任务。
 * 说明：element-plus 传入 filter-method 后不再做内置过滤，
 * 必须自行维护渲染列表（filteredTaskKeyOptions）。
 */
function filterTaskKeyOption(query) {
  const keyword = (query || "").trim().toLowerCase();
  const source = taskKeyOptions.value || [];
  filteredTaskKeyOptions.value = keyword
    ? source.filter(
        (item) =>
          (item.label || "").toLowerCase().includes(keyword) ||
          (item.value || "").toLowerCase().includes(keyword)
      )
    : source;
}

/**
 * 下拉展开/收起回调：展开时重置为全量列表，
 * 避免上次输入的过滤条件残留导致选项缺失。
 */
function handleTaskKeyDropdownToggle(visible) {
  if (visible) {
    filteredTaskKeyOptions.value = taskKeyOptions.value || [];
  }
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

/**
 * 把问号帮助中的参数示例填入任务参数编辑框。
 * 仅在新增/编辑弹窗中生效，示例始终以 JSON 对象覆盖当前参数（填入前会提示）。
 */
function handleFillExample(exampleJson) {
  if (!exampleJson) return;
  form.value.taskKwargs = exampleJson;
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
  const text = row.enabled ? t("monitor.common.enable") : t("monitor.common.disable");
  proxy.$modal
    .confirm(t("monitor.job.statusChangeConfirm", { text: text, name: row.taskName }))
    .then(() => changeJobStatus(row.taskId, row.enabled))
    .then(() => {
      proxy.$modal.msgSuccess(t("monitor.job.statusChangeSuccess", { text: text }));
    })
    .catch(() => {
      row.enabled = !row.enabled;
    });
}

function handleRun(row) {
  proxy.$modal
    .confirm(t("monitor.job.runOnceConfirm", { name: row.taskName }))
    .then(() => runJob(row.taskId))
    .then(() => {
      proxy.$modal.msgSuccess(t("monitor.job.taskSubmitted"));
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
    path: "/monitor/job-log/index/" + taskId,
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
    .confirm(t("monitor.job.cancelRunningConfirm", { name: row.taskName || row.taskId || row.celeryTaskId }))
    .then(() => cancelRunningJob(row.celeryTaskId))
    .then(() => {
      proxy.$modal.msgSuccess(t("monitor.job.cancelSent"));
      getRunningJobs();
    })
    .catch(() => {});
}

function handleTerminateRunningJob(row) {
  if (!row?.celeryTaskId) return;
  proxy.$modal
    .confirm(t("monitor.job.terminateRunningConfirm", { name: row.taskName || row.taskId || row.celeryTaskId }))
    .then(() => terminateRunningJob(row.celeryTaskId))
    .then(() => {
      proxy.$modal.msgSuccess(t("monitor.job.terminateSent"));
      getRunningJobs();
    })
    .catch(() => {});
}

function handleAdd() {
  reset();
  open.value = true;
  title.value = t("monitor.job.addTitle");
}

function handleUpdate(row) {
  reset();
  const taskId = row?.taskId || ids.value[0];
  getJob(taskId).then((response) => {
    form.value = normalizeFormData(response.data);
    open.value = true;
    title.value = t("monitor.job.editTitle");
  });
}

function submitForm() {
  proxy.$refs["jobRef"].validate(async (valid) => {
    if (!valid) return;

    const doSave = () => {
      const payload = { ...form.value };
      payload.queueName = undefined;
      payload.taskArgs = "[]";
      if (payload.scheduleType !== "crontab") payload.cronExpression = undefined;
      if (payload.scheduleType !== "interval") {
        payload.intervalEvery = undefined;
        payload.intervalPeriod = undefined;
      }
      if (payload.scheduleType !== "once") payload.oneOffEta = undefined;

      if (payload.taskId !== undefined) {
        updateJob(payload).then(() => {
          proxy.$modal.msgSuccess(t("monitor.common.modifySuccess"));
          open.value = false;
          getList();
        });
      } else {
        addJob(payload).then(() => {
          proxy.$modal.msgSuccess(t("monitor.common.addSuccess"));
          open.value = false;
          getList();
        });
      }
    };

    // 如果选择了进程模式，但 Worker 不可用，弹框警告
    if (form.value.executionMode === "process" && processWorkerAvailable.value === false) {
      proxy.$modal
        .confirm(
          t("monitor.job.processWorkerMissingConfirm"),
          t("monitor.job.processWorkerMissingTitle"),
          { confirmButtonText: t("monitor.job.saveAnyway"), cancelButtonText: t("monitor.common.cancel"), type: "warning", dangerouslyUseHTMLString: true }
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
    .confirm(t("monitor.job.deleteConfirm", { id: taskIds }))
    .then(() => delJob(taskIds))
    .then(() => {
      getList();
      proxy.$modal.msgSuccess(t("monitor.common.deleteSuccess"));
    })
    .catch(() => {});
}

function handleExport() {
  proxy.download(
    "monitor/job/export",
    {
      ...queryParams.value,
    },
    `job_${new Date().getTime()}.xlsx`
  );
}

reset();
getTaskKeyOptions();
getList();
</script>

<style scoped>
/* 任务注册键下拉与问号帮助同行排布：下拉占满剩余宽度，问号固定在行尾 */
.taskkey-with-help {
  display: flex;
  align-items: center;
  width: 100%;
  gap: 6px;
}

.taskkey-with-help :deep(.el-select) {
  flex: 1;
  min-width: 0;
}

/* 任务下拉选项双行展示：上行中文名，下行灰色注册键 */
.taskkey-option {
  line-height: 1.4;
  padding: 2px 0;
}

.taskkey-option-label {
  font-size: 14px;
  color: #303133;
}

.taskkey-option-key {
  font-size: 12px;
  color: #909399;
  word-break: break-all;
}
</style>

<style>
/* 下拉菜单挂载在 body 下，scoped 样式覆盖不到，须用 popper-class 全局样式修正：
   默认 .el-select-dropdown__item 固定 34px 高且 overflow 裁切，双行内容下半截会被切掉 */
.taskkey-select-dropdown .el-select-dropdown__item {
  height: auto;
  overflow: visible;
  padding-top: 4px;
  padding-bottom: 4px;
}
</style>
