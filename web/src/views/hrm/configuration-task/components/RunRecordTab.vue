<template>
    <div class="run-record-tab">
        <el-form :inline="true" class="mb8">
            <el-form-item :label="$t('hrmViews.runRecord.taskId')">
                <el-input v-model="queryTaskId" :placeholder="$t('hrmViews.runRecord.taskIdPlaceholder')" clearable style="width: 220px" @keyup.enter="getList" />
            </el-form-item>
            <el-form-item :label="$t('hrmViews.common.status')">
                <el-select v-model="queryStatus" clearable :placeholder="$t('hrmViews.runRecord.all')" style="width: 140px">
                    <el-option v-for="item in statusOptions" :key="item.value" :label="item.label" :value="item.value" />
                </el-select>
            </el-form-item>
            <el-form-item :label="$t('hrmViews.runRecord.type')">
                <el-select v-model="queryTriggerType" clearable :placeholder="$t('hrmViews.runRecord.all')" style="width: 130px">
                    <el-option v-for="item in triggerTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
                </el-select>
            </el-form-item>
            <el-form-item>
                <el-button type="primary" icon="Search" @click="getList">{{ $t('hrmViews.common.search') }}</el-button>
                <el-button icon="Refresh" @click="reset">{{ $t('hrmViews.common.reset') }}</el-button>
            </el-form-item>
        </el-form>

        <el-table v-loading="loading" :data="runList" border>
            <el-table-column :label="$t('hrmViews.runRecord.runId')" prop="taskRunId" width="180" show-overflow-tooltip />
            <el-table-column :label="$t('hrmViews.runRecord.taskId')" prop="taskId" width="180" show-overflow-tooltip />
            <el-table-column :label="$t('hrmViews.runRecord.version')" width="70">
                <template #default="{ row }">v{{ row.versionNo }}</template>
            </el-table-column>
            <el-table-column label="Agent" prop="agentCode" width="130" show-overflow-tooltip />
            <el-table-column :label="$t('hrmViews.runRecord.type')" width="90">
                <template #default="{ row }">
                    <el-tag v-if="row.triggerType === 'debug'" type="warning" effect="plain">{{ $t('hrmViews.runRecord.debug') }}</el-tag>
                    <span v-else>{{ triggerTypeLabel(row.triggerType) }}</span>
                </template>
            </el-table-column>
            <el-table-column :label="$t('hrmViews.common.status')" width="110">
                <template #default="{ row }">
                    <el-tag :type="statusType(row.status)">{{ statusLabel(row.status) }}</el-tag>
                </template>
            </el-table-column>
            <el-table-column :label="$t('hrmViews.runRecord.startTime')" prop="startedAt" width="160" />
            <el-table-column :label="$t('hrmViews.runRecord.duration')" prop="durationMs" width="100" />
            <el-table-column :label="$t('hrmViews.runRecord.error')" prop="errorMessage" min-width="180" show-overflow-tooltip />
            <el-table-column :label="$t('hrmViews.common.operate')" width="260" fixed="right">
                <template #default="{ row }">
                    <el-button link type="primary" icon="View" @click="$emit('open-detail', row)">{{ $t('hrmViews.common.detail') }}</el-button>
                    <el-button
                        v-if="isAwaitingManualConfirm(row)"
                        link
                        type="success"
                        icon="Check"
                        :loading="confirmingId === row.taskRunId"
                        @click="confirmContinue(row)"
                    >{{ $t('hrmViews.runRecord.confirmContinue') }}</el-button>
                    <el-button
                        v-if="row.status === 'RUNNING'"
                        link
                        type="danger"
                        icon="VideoPause"
                        @click="stop(row)"
                    >{{ $t('hrmViews.runRecord.stop') }}</el-button>
                    <el-button
                        v-if="['SUCCESS', 'FAILED'].includes(row.status)"
                        link
                        type="warning"
                        icon="RefreshRight"
                        :loading="rerunningId === row.taskRunId"
                        @click="rerun(row)"
                    >{{ $t('hrmViews.runRecord.rerun') }}</el-button>
                </template>
            </el-table-column>
        </el-table>

        <div class="pagination-wrap">
            <el-pagination
                v-model:current-page="pageNum"
                v-model:page-size="pageSize"
                :page-sizes="[10, 20, 50, 100]"
                :total="total"
                layout="total, sizes, prev, pager, next, jumper"
                @size-change="handleSizeChange"
                @current-change="getList"
            />
        </div>
    </div>
</template>

<script setup name="ConfigRunRecordTab">
import { ref, computed, onMounted } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { useI18n } from "vue-i18n";
import { listRuns, stopRun, createRun, confirmRun } from "@/api/hrm/configuration_task";

const { t } = useI18n();

const emit = defineEmits(["open-detail"]);

const loading = ref(false);
const rerunningId = ref("");
const confirmingId = ref("");
const queryTaskId = ref("");
const queryStatus = ref("");
// 触发类型筛选：manual=手动运行，scheduler=定时调度，debug=草稿调试运行。
const queryTriggerType = ref("");
const runList = ref([]);
// 标准分页状态：isPage=true 走分页接口，响应顶层返回 rows/total。
const pageNum = ref(1);
const pageSize = ref(20);
const total = ref(0);

const statusOptions = computed(() => [
    { value: "PENDING", label: t("hrmViews.runRecord.statusPending") },
    { value: "RUNNING", label: t("hrmViews.runRecord.statusRunning") },
    { value: "SUCCESS", label: t("hrmViews.runRecord.statusSuccess") },
    { value: "FAILED", label: t("hrmViews.runRecord.statusFailed") },
    { value: "CANCELLED", label: t("hrmViews.runRecord.statusCancelled") }
]);

const triggerTypeOptions = computed(() => [
    { value: "manual", label: t("hrmViews.runRecord.triggerManual") },
    { value: "scheduler", label: t("hrmViews.runRecord.triggerScheduler") },
    { value: "debug", label: t("hrmViews.runRecord.debug") }
]);

function triggerTypeLabel(value) {
    return {
        manual: t("hrmViews.runRecord.triggerManual"),
        scheduler: t("hrmViews.runRecord.triggerScheduler"),
        debug: t("hrmViews.runRecord.debug")
    }[value] || value || "-";
}

onMounted(() => getList());

async function getList() {
    // 任务ID为可选筛选：不填时走全量查询接口，填了按任务过滤；类型/状态可选。
    // 标准分页：isPage=true，响应顶层携带 rows/total/pageNum/pageSize。
    loading.value = true;
    try {
        const params = {
            status: queryStatus.value || undefined,
            triggerType: queryTriggerType.value || undefined,
            isPage: true,
            pageNum: pageNum.value,
            pageSize: pageSize.value
        };
        const res = await listRuns(queryTaskId.value.trim() || undefined, params);
        runList.value = res.rows || [];
        total.value = res.total || 0;
    } catch (e) {
        ElMessage.error(e.message || t('hrmViews.runRecord.loadFailed'));
    } finally {
        loading.value = false;
    }
}

// 每页条数变化时回到第一页重新查询，避免停留页码超出新的总页数。
function handleSizeChange() {
    pageNum.value = 1;
    getList();
}

function reset() {
    queryTaskId.value = "";
    queryStatus.value = "";
    queryTriggerType.value = "";
    pageNum.value = 1;
    getList();
}

// 等待人工登录确认的运行：RUNNING 且结果标记 awaitingManualConfirm。
function isAwaitingManualConfirm(row) {
    return row.status === "RUNNING" && row.result?.awaitingManualConfirm === true;
}

// 手动登录两阶段第二阶段：用户在外站浏览器完成登录后，点确认继续执行剩余步骤。
async function confirmContinue(row) {
    try {
        await ElMessageBox.confirm(
            t('hrmViews.runRecord.confirmContinueMsg', { id: row.taskRunId }),
            t('hrmViews.runRecord.confirmContinue'),
            { type: "warning" }
        );
    } catch {
        return;
    }
    confirmingId.value = row.taskRunId;
    try {
        const res = await confirmRun(row.taskRunId);
        ElMessage.success(t('hrmViews.runRecord.continueDone', { status: res.data?.status || t('hrmViews.runRecord.submitted') }));
        getList();
    } catch (e) {
        ElMessage.error(e.message || t('hrmViews.runRecord.confirmContinueFailed'));
    } finally {
        confirmingId.value = "";
    }
}

async function stop(row) {
    try {
        await ElMessageBox.confirm(t('hrmViews.runRecord.stopConfirmMsg', { id: row.taskRunId }), t('hrmViews.runRecord.stopConfirmTitle'), { type: "warning" });
    } catch {
        return;
    }
    try {
        await stopRun(row.taskRunId, { reason: "用户从运行记录页停止" });
        ElMessage.success(t('hrmViews.runRecord.stopSent'));
        getList();
    } catch (e) {
        ElMessage.error(e.message || t('hrmViews.runRecord.stopFailed'));
    }
}

// 历史记录重跑：按原版本号重新创建运行（凭证/映射取最新配置，登录态回写后重跑即生效）。
// 注意：会真实执行外站操作，弹二次确认；与停止共用"同步等待执行完成"的交互。
// 调试记录不支持重跑：草稿可能已变化，调试请回版本编辑器用"保存并调试运行"。
async function rerun(row) {
    if (row.triggerType === "debug") {
        ElMessage.warning(t('hrmViews.runRecord.debugRerunUnsupported'));
        return;
    }
    try {
        await ElMessageBox.confirm(
            t('hrmViews.runRecord.rerunConfirmMsg', { version: row.versionNo }),
            t('hrmViews.runRecord.rerunConfirmTitle'),
            { type: "warning" }
        );
    } catch {
        return;
    }
    try {
        await ElMessageBox.confirm(
            t('hrmViews.runRecord.rerunSecondConfirmMsg', { taskId: row.taskId, version: row.versionNo }),
            t('hrmViews.runRecord.rerunSecondConfirmTitle'),
            { type: "warning" }
        );
    } catch {
        return;
    }
    rerunningId.value = row.taskRunId;
    try {
        const res = await createRun(row.taskId, {
            versionNo: row.versionNo,
            triggerType: "manual",
            failureStrategy: "stop"
        });
        ElMessage.success(t('hrmViews.runRecord.rerunDone', { status: res.data?.status || t('hrmViews.runRecord.submitted') }));
        getList();
    } catch (e) {
        ElMessage.error(e.message || t('hrmViews.runRecord.rerunFailed'));
    } finally {
        rerunningId.value = "";
    }
}

function statusType(status) {
    return {
        SUCCESS: "success",
        FAILED: "danger",
        CANCELLED: "info",
        RUNNING: "primary",
        PENDING: "info"
    }[status] || "info";
}

function statusLabel(status) {
    return {
        SUCCESS: t("hrmViews.runRecord.statusSuccess"),
        FAILED: t("hrmViews.runRecord.statusFailed"),
        CANCELLED: t("hrmViews.runRecord.statusCancelled"),
        RUNNING: t("hrmViews.runRecord.statusRunning"),
        PENDING: t("hrmViews.runRecord.statusPending")
    }[status] || status;
}

defineExpose({ getList });
</script>

<style scoped>
.pagination-wrap {
    display: flex;
    justify-content: flex-end;
    margin-top: 12px;
}
</style>
