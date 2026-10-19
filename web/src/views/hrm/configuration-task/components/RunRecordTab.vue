<template>
    <div class="run-record-tab">
        <el-form :inline="true" class="mb8">
            <el-form-item label="任务ID">
                <el-input v-model="queryTaskId" placeholder="按任务ID过滤，留空查全部" clearable style="width: 220px" @keyup.enter="getList" />
            </el-form-item>
            <el-form-item label="状态">
                <el-select v-model="queryStatus" clearable placeholder="全部" style="width: 140px">
                    <el-option v-for="item in statusOptions" :key="item.value" :label="item.label" :value="item.value" />
                </el-select>
            </el-form-item>
            <el-form-item label="类型">
                <el-select v-model="queryTriggerType" clearable placeholder="全部" style="width: 130px">
                    <el-option v-for="item in triggerTypeOptions" :key="item.value" :label="item.label" :value="item.value" />
                </el-select>
            </el-form-item>
            <el-form-item>
                <el-button type="primary" icon="Search" @click="getList">查询</el-button>
                <el-button icon="Refresh" @click="reset">重置</el-button>
            </el-form-item>
        </el-form>

        <el-table v-loading="loading" :data="runList" border>
            <el-table-column label="运行ID" prop="taskRunId" width="180" show-overflow-tooltip />
            <el-table-column label="任务ID" prop="taskId" width="180" show-overflow-tooltip />
            <el-table-column label="版本" width="70">
                <template #default="{ row }">v{{ row.versionNo }}</template>
            </el-table-column>
            <el-table-column label="Agent" prop="agentCode" width="130" show-overflow-tooltip />
            <el-table-column label="类型" width="90">
                <template #default="{ row }">
                    <el-tag v-if="row.triggerType === 'debug'" type="warning" effect="plain">调试</el-tag>
                    <span v-else>{{ triggerTypeLabel(row.triggerType) }}</span>
                </template>
            </el-table-column>
            <el-table-column label="状态" width="110">
                <template #default="{ row }">
                    <el-tag :type="statusType(row.status)">{{ statusLabel(row.status) }}</el-tag>
                </template>
            </el-table-column>
            <el-table-column label="开始时间" prop="startedAt" width="160" />
            <el-table-column label="时长(ms)" prop="durationMs" width="100" />
            <el-table-column label="错误" prop="errorMessage" min-width="180" show-overflow-tooltip />
            <el-table-column label="操作" width="260" fixed="right">
                <template #default="{ row }">
                    <el-button link type="primary" icon="View" @click="$emit('open-detail', row)">详情</el-button>
                    <el-button
                        v-if="isAwaitingManualConfirm(row)"
                        link
                        type="success"
                        icon="Check"
                        :loading="confirmingId === row.taskRunId"
                        @click="confirmContinue(row)"
                    >确认继续</el-button>
                    <el-button
                        v-if="row.status === 'RUNNING'"
                        link
                        type="danger"
                        icon="VideoPause"
                        @click="stop(row)"
                    >停止</el-button>
                    <el-button
                        v-if="['SUCCESS', 'FAILED'].includes(row.status)"
                        link
                        type="warning"
                        icon="RefreshRight"
                        :loading="rerunningId === row.taskRunId"
                        @click="rerun(row)"
                    >重跑</el-button>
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
import { ref, onMounted } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { listRuns, stopRun, createRun, confirmRun } from "@/api/hrm/configuration_task";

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

const statusOptions = [
    { value: "PENDING", label: "等待中" },
    { value: "RUNNING", label: "运行中" },
    { value: "SUCCESS", label: "成功" },
    { value: "FAILED", label: "失败" },
    { value: "CANCELLED", label: "已取消" }
];

const triggerTypeOptions = [
    { value: "manual", label: "手动运行" },
    { value: "scheduler", label: "定时调度" },
    { value: "debug", label: "调试" }
];

function triggerTypeLabel(value) {
    return { manual: "手动运行", scheduler: "定时调度", debug: "调试" }[value] || value || "-";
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
        ElMessage.error(e.message || "运行记录查询失败");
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
            `确认已在浏览器完成登录并继续执行运行 ${row.taskRunId} 的剩余步骤？`,
            "确认继续",
            { type: "warning" }
        );
    } catch {
        return;
    }
    confirmingId.value = row.taskRunId;
    try {
        const res = await confirmRun(row.taskRunId);
        ElMessage.success(`继续执行完成：${res.data?.status || "已提交"}`);
        getList();
    } catch (e) {
        ElMessage.error(e.message || "确认继续失败");
    } finally {
        confirmingId.value = "";
    }
}

async function stop(row) {
    try {
        await ElMessageBox.confirm(`停止运行 ${row.taskRunId}？`, "停止确认", { type: "warning" });
    } catch {
        return;
    }
    try {
        await stopRun(row.taskRunId, { reason: "用户从运行记录页停止" });
        ElMessage.success("已发送停止命令");
        getList();
    } catch (e) {
        ElMessage.error(e.message || "停止失败");
    }
}

// 历史记录重跑：按原版本号重新创建运行（凭证/映射取最新配置，登录态回写后重跑即生效）。
// 注意：会真实执行外站操作，弹二次确认；与停止共用"同步等待执行完成"的交互。
// 调试记录不支持重跑：草稿可能已变化，调试请回版本编辑器用"保存并调试运行"。
async function rerun(row) {
    if (row.triggerType === "debug") {
        ElMessage.warning("调试记录不支持重跑；请到版本编辑器用「保存并调试运行」重新调试");
        return;
    }
    try {
        await ElMessageBox.confirm(
            `按 v${row.versionNo} 重新发起运行？将使用当前最新的凭证映射与登录态，并真实执行外站操作。`,
            "重跑确认",
            { type: "warning" }
        );
    } catch {
        return;
    }
    try {
        await ElMessageBox.confirm(
            `再次确认：对任务 ${row.taskId} 发起 v${row.versionNo} 重跑？`,
            "重跑二次确认",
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
        ElMessage.success(`重跑完成：${res.data?.status || "已提交"}`);
        getList();
    } catch (e) {
        ElMessage.error(e.message || "重跑失败");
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
        SUCCESS: "成功",
        FAILED: "失败",
        CANCELLED: "已取消",
        RUNNING: "运行中",
        PENDING: "等待中"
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
