<template>
    <div class="app-container config-task-page">
        <el-tabs v-model="activeTab" class="config-task-tabs">
            <el-tab-pane label="任务管理" name="tasks">
                <TaskTab
                    ref="taskTabRef"
                    @open-versions="openVersionDialog"
                    @open-run="openRunDialog"
                    @open-schedule="openScheduleDialog"
                    @open-convert="openConvertDialog"
                    @open-recording="recordingDialogVisible = true"
                />
            </el-tab-pane>
            <el-tab-pane label="运行记录" name="runs">
                <RunRecordTab ref="runTabRef" @open-detail="openRunDetailDialog" />
            </el-tab-pane>
            <el-tab-pane label="录制记录" name="recordings">
                <!-- 公共录制记录组件：默认只看配置任务录制，可切换查看用例录制；
                     动作只保留通用项（查看/删除/停止/回放），用例专属动作不出现 -->
                <WebRecordingTable
                    ref="recordingTabRef"
                    default-source="config_task"
                    :show-case-filter="false"
                    :show-case-column="false"
                    :show-new-button="true"
                    :action-column-width="260"
                    @open-recording-dialog="recordingDialogVisible = true"
                    @open-detail="openRecordingDetail"
                    @deleted="handleRecordingsDeleted"
                >
                    <template #extra-actions="{ row }">
                        <el-button
                            link
                            type="success"
                            icon="VideoPlay"
                            :disabled="![3, 4, 5].includes(Number(row.status))"
                            @click="openRecordingReplay(row)"
                            v-hasPermi="['hrm:webCase:run']"
                            >回放</el-button
                        >
                    </template>
                </WebRecordingTable>
            </el-tab-pane>
        </el-tabs>

        <!-- 版本管理抽屉 -->
        <VersionDrawer
            v-model="versionDrawerVisible"
            :task="currentTask"
            @published="refreshTasks"
            @debug-run-started="handleDebugRunStarted"
        />

        <!-- 运行确认弹窗 -->
        <RunConfirmDialog
            v-model="runDialogVisible"
            :task="currentTask"
            @started="handleRunStarted"
        />

        <!-- 定时配置弹窗 -->
        <ScheduleDialog
            v-model="scheduleDialogVisible"
            :task="currentTask"
            @saved="refreshTasks"
        />

        <!-- 录制转模板弹窗 -->
        <ConvertDialog
            v-model="convertDialogVisible"
            :task="currentTask"
            @converted="handleConverted"
        />

        <!-- 独立录制弹窗：录制记录与 Web 测试管理共用，不关联用例 -->
        <RecordingDialog
            v-model="recordingDialogVisible"
            :agent-options="recordingAgentOptions"
            :credential-options="credentialOptions"
        />

        <!-- 录制详情抽屉：与 Web 测试管理共用同一详情接口 -->
        <WebRecordingDetailDrawer
            v-model="recordingDetailVisible"
            :recording-id="currentRecordingId"
        />

        <!-- 录制回放弹窗：与 Web 测试管理共用同一回放接口；提交成功后刷新录制记录列表 -->
        <WebRecordingReplayDialog
            v-model="recordingReplayVisible"
            :recording="currentRecording"
            :agent-options="recordingAgentOptions"
            :web-credential-binding-options="credentialOptions"
            @replay-started="handleReplayStarted"
        />

        <!-- 运行详情抽屉 -->
        <RunDetailDrawer
            v-model="runDetailVisible"
            :task-run-id="currentRunId"
        />
    </div>
</template>

<script setup name="ConfigurationTask">
import { ref, onMounted } from "vue";
import TaskTab from "./components/TaskTab.vue";
import RunRecordTab from "./components/RunRecordTab.vue";
import VersionDrawer from "./components/VersionDrawer.vue";
import RunConfirmDialog from "./components/RunConfirmDialog.vue";
import ScheduleDialog from "./components/ScheduleDialog.vue";
import ConvertDialog from "./components/ConvertDialog.vue";
import RecordingDialog from "./components/RecordingDialog.vue";
import RunDetailDrawer from "./components/RunDetailDrawer.vue";
import WebRecordingTable from "@/components/web-recording/WebRecordingTable.vue";
import WebRecordingDetailDrawer from "@/components/web-recording/WebRecordingDetailDrawer.vue";
import WebRecordingReplayDialog from "@/components/web-recording/WebRecordingReplayDialog.vue";
import { listAgentsForRecording, listWebCredentialOptions } from "./composables/recordingOptions.js";

const activeTab = ref("tasks");
const taskTabRef = ref();
const runTabRef = ref();
const recordingTabRef = ref();

const versionDrawerVisible = ref(false);
const runDialogVisible = ref(false);
const scheduleDialogVisible = ref(false);
const convertDialogVisible = ref(false);
const recordingDialogVisible = ref(false);
const runDetailVisible = ref(false);
const currentTask = ref(null);
const currentRunId = ref("");

// 录制弹窗数据：Agent 选项（带 agentId，录制接口按 agentId 下发）与 Web 凭证投影绑定选项。
const recordingAgentOptions = ref([]);
const credentialOptions = ref([]);

// 录制详情抽屉与回放弹窗状态（配置任务页录制记录 Tab 专用）。
const recordingDetailVisible = ref(false);
const currentRecordingId = ref(undefined);
const recordingReplayVisible = ref(false);
const currentRecording = ref(null);

onMounted(() => {
    listAgentsForRecording()
        .then((rows) => (recordingAgentOptions.value = rows))
        .catch(() => (recordingAgentOptions.value = []));
    listWebCredentialOptions()
        .then((rows) => (credentialOptions.value = rows))
        .catch(() => (credentialOptions.value = []));
});

/**
 * 打开录制详情抽屉。
 * @param {Record<string, any>} row 录制记录行
 * @returns {void}
 */
function openRecordingDetail(row) {
    currentRecordingId.value = row?.recordingId;
    recordingDetailVisible.value = true;
}

/**
 * 打开录制回放弹窗。
 * @param {Record<string, any>} row 录制记录行
 * @returns {void}
 */
function openRecordingReplay(row) {
    currentRecording.value = row;
    recordingReplayVisible.value = true;
}

/**
 * 回放提交成功后刷新录制记录列表（回放本身异步执行，执行记录在 Web 测试管理页查看）。
 * @returns {void}
 */
function handleReplayStarted() {
    recordingTabRef.value?.getRecordingList?.();
}

/**
 * 录制记录删除后无需额外联动；预留给详情/回放状态清理。
 * @param {Array<string>} ids 被删除的录制 ID
 * @returns {void}
 */
function handleRecordingsDeleted(ids) {
    if (
        currentRecordingId.value &&
        ids?.includes(`${currentRecordingId.value}`)
    ) {
        recordingDetailVisible.value = false;
        currentRecordingId.value = undefined;
    }
}

function openVersionDialog(task) {
    currentTask.value = task;
    versionDrawerVisible.value = true;
}

function openRunDialog(task) {
    currentTask.value = task;
    runDialogVisible.value = true;
}

function openScheduleDialog(task) {
    currentTask.value = task;
    scheduleDialogVisible.value = true;
}

function openConvertDialog(task) {
    currentTask.value = task;
    convertDialogVisible.value = true;
}

function openRunDetailDialog(run) {
    currentRunId.value = run.taskRunId;
    runDetailVisible.value = true;
}

function refreshTasks() {
    taskTabRef.value?.getList?.();
}

function handleRunStarted() {
    runDialogVisible.value = false;
    activeTab.value = "runs";
    runTabRef.value?.getList?.();
}

/**
 * 草稿调试运行提交成功：切到运行记录 Tab 刷新，便于立即查看调试进度与失败步骤。
 * @returns {void}
 */
function handleDebugRunStarted() {
    activeTab.value = "runs";
    runTabRef.value?.getList?.();
}

function handleConverted() {
    convertDialogVisible.value = false;
    const task = currentTask.value;
    if (task) {
        openVersionDialog(task);
    }
}
</script>

<style lang="scss" scoped>
.config-task-tabs {
    :deep(.el-tabs__content) {
        overflow: visible;
    }
}
</style>
