<template>
    <el-drawer :model-value="modelValue" :title="$t('hrmViews.runDetail.title')" size="60%" append-to-body @update:model-value="$emit('update:modelValue', $event)">
        <div v-loading="loading">
            <template v-if="run">
                <el-descriptions :column="2" border size="small" class="mb8">
                    <el-descriptions-item :label="$t('hrmViews.runDetail.businessStatus')">
                        <el-tag :type="statusType(run.businessStatus || run.status)">{{ run.businessStatus || run.status }}</el-tag>
                    </el-descriptions-item>
                    <el-descriptions-item :label="$t('hrmViews.runDetail.evidenceStatus')">
                        <el-tag :type="evidenceStatusType(run.evidenceStatus)">{{ run.evidenceStatus || "NOT_REQUIRED" }}</el-tag>
                    </el-descriptions-item>
                    <el-descriptions-item :label="$t('hrmViews.runRecord.runId')">{{ run.taskRunId }}</el-descriptions-item>
                    <el-descriptions-item :label="$t('hrmViews.runRecord.version')">v{{ run.versionNo }}</el-descriptions-item>
                    <el-descriptions-item label="Agent">{{ run.agentCode }}</el-descriptions-item>
                    <el-descriptions-item :label="$t('hrmViews.runRecord.triggerType')">
                        <el-tag v-if="run.triggerType === 'debug'" type="warning" effect="plain" size="small">{{ $t('hrmViews.runConfirm.debugTitle') }}</el-tag>
                        <span v-else>{{ run.triggerType }}</span>
                    </el-descriptions-item>
                    <el-descriptions-item :label="$t('hrmViews.runDetail.duration')">{{ run.durationMs }} ms</el-descriptions-item>
                    <el-descriptions-item :label="$t('hrmViews.runRecord.startTime')">{{ run.startedAt || "-" }}</el-descriptions-item>
                    <el-descriptions-item :label="$t('hrmViews.runRecord.endTime')">{{ run.endedAt || "-" }}</el-descriptions-item>
                </el-descriptions>
                <el-alert
                    v-if="run.evidenceMissing?.length"
                    :title="$t('hrmViews.runDetail.evidenceMissingTip')"
                    type="warning"
                    :closable="false"
                    class="mb8"
                >
                    <ul class="missing-list">
                        <li v-for="(item, index) in run.evidenceMissing" :key="`${item.evidenceKey || item.evidenceType}-${index}`">
                            {{ item.evidenceType || $t('hrmViews.runDetail.evidence') }}{{ item.evidenceKey ? ` / ${item.evidenceKey}` : "" }}：{{ item.reason || $t('hrmViews.runDetail.notSatisfied') }}
                        </li>
                    </ul>
                </el-alert>
                <el-alert
                    v-if="run.errorMessage"
                    :title="run.errorMessage"
                    type="error"
                    :closable="false"
                    class="mb8"
                />

                <el-tabs>
                    <el-tab-pane :label="$t('hrmViews.runDetail.stages')">
                        <el-table :data="stages" border size="small">
                            <el-table-column :label="$t('hrmViews.runDetail.order')" prop="stageOrder" width="60" />
                            <el-table-column :label="$t('hrmViews.runDetail.stage')" prop="stageName" min-width="120" />
                            <el-table-column :label="$t('hrmViews.runDetail.mode')" prop="mode" width="140" />
                                    <el-table-column :label="$t('hrmViews.common.status')" width="150">
                                <template #default="{ row }">
                                    <el-tag :type="stageStatusType(row.status)" size="small">{{ row.status }}</el-tag>
                                    <el-tag :type="evidenceStatusType(row.evidenceStatus)" size="small" class="ml4">{{ $t('hrmViews.runDetail.evidence') }} {{ row.evidenceStatus || "NOT_REQUIRED" }}</el-tag>
                                </template>
                            </el-table-column>
                            <el-table-column :label="$t('hrmViews.runDetail.approver')" prop="approvedBy" width="90" />
                            <el-table-column :label="$t('hrmViews.runDetail.retry')" prop="retryCount" width="60" />
                            <el-table-column :label="$t('hrmViews.common.operate')" width="140">
                                <template #default="{ row }">
                                    <el-button
                                        v-if="row.status === 'WAITING_APPROVAL' && row.mode === 'WRITE'"
                                        link
                                        type="success"
                                        @click="approve(row, true)"
                                    >{{ $t('hrmViews.runDetail.approve') }}</el-button>
                                    <el-button
                                        v-if="row.status === 'WAITING_APPROVAL' && row.mode === 'WRITE'"
                                        link
                                        type="danger"
                                        @click="approve(row, false)"
                                    >{{ $t('hrmViews.runDetail.reject') }}</el-button>
                                    <el-button
                                        v-if="row.status === 'FAILED'"
                                        link
                                        type="warning"
                                        @click="retry(row)"
                                    >{{ $t('hrmViews.runDetail.retryAction') }}</el-button>
                                </template>
                            </el-table-column>
                        </el-table>
                    </el-tab-pane>
                    <el-tab-pane :label="$t('hrmViews.runDetail.stepResults')">
                        <!-- 上传文件步骤：展开行展示实际注入的文件摘要（留存于执行 Agent，SHA-256 供核对插值结果） -->
                        <el-table :data="stepResults" border size="small" row-key="stepIndex">
                            <el-table-column type="expand">
                                <template #default="{ row }">
                                    <div v-if="(row.uploadFiles || []).length" class="upload-files-expand">
                                        <div v-for="file in row.uploadFiles" :key="file.historyPath" class="upload-file-item">
                                            <span class="upload-file-name">{{ file.fileName }}</span>
                                            <el-tag size="small" :type="file.interpolated ? 'warning' : 'info'">
                                                {{ file.interpolated ? $t('hrmViews.runDetail.interpolated') : $t('hrmViews.runDetail.originalContent') }}
                                            </el-tag>
                                            <span class="upload-file-meta">{{ formatFileSize(file.fileSize) }} · SHA-256 {{ String(file.sha256 || '').slice(0, 8) }}…</span>
                                        </div>
                                        <div class="upload-file-tip">{{ $t('hrmViews.runDetail.uploadFileTip') }}</div>
                                    </div>
                                    <span v-else class="upload-file-none">{{ $t('hrmViews.runDetail.noUploadFiles') }}</span>
                                </template>
                            </el-table-column>
                            <el-table-column :label="$t('hrmViews.runDetail.index')" prop="stepIndex" width="60" />
                            <el-table-column :label="$t('hrmViews.recordingAction.step')" prop="stepName" min-width="140" />
                            <el-table-column :label="$t('hrmViews.common.status')" prop="status" width="90" />
                            <el-table-column :label="$t('hrmViews.runDetail.durationMs')" prop="durationMs" width="90" />
                            <el-table-column :label="$t('hrmViews.runDetail.message')" prop="message" min-width="180" show-overflow-tooltip />
                        </el-table>
                    </el-tab-pane>
                    <el-tab-pane v-if="run.triggerType === 'debug' && (run.stepsSnapshot?.length || 0) > 0" :label="$t('hrmViews.runDetail.stepsSnapshot')">
                        <!-- 调试运行专属：运行创建时冻结的草稿步骤，草稿后续被编辑也能还原当时执行内容 -->
                        <el-alert
                            :title="$t('hrmViews.runDetail.snapshotTip')"
                            type="info"
                            :closable="false"
                            class="mb8"
                        />
                        <el-table :data="run.stepsSnapshot" border size="small">
                            <el-table-column :label="$t('hrmViews.runDetail.index')" width="60">
                                <template #default="{ $index }">{{ $index + 1 }}</template>
                            </el-table-column>
                            <el-table-column :label="$t('hrmViews.runDetail.action')" prop="actionType" width="130" />
                            <el-table-column :label="$t('hrmViews.runDetail.stepName')" min-width="140">
                                <template #default="{ row }">{{ row.stepName || row.stepKey || row.stepId || "-" }}</template>
                            </el-table-column>
                            <el-table-column :label="$t('hrmViews.runDetail.params')" min-width="260" show-overflow-tooltip>
                                <template #default="{ row }">{{ JSON.stringify(row.params || {}) }}</template>
                            </el-table-column>
                        </el-table>
                    </el-tab-pane>
                    <el-tab-pane :label="$t('hrmViews.runDetail.artifacts')">
                        <el-table :data="artifacts" border size="small">
                            <el-table-column :label="$t('hrmViews.runDetail.type')" prop="artifactType" width="150" />
                            <el-table-column :label="$t('hrmViews.runDetail.evidenceKey')" prop="evidenceKey" min-width="140" show-overflow-tooltip />
                            <el-table-column :label="$t('hrmViews.runDetail.stepId')" prop="stepId" min-width="150" show-overflow-tooltip />
                            <el-table-column :label="$t('hrmViews.runDetail.availability')" prop="availabilityStatus" width="130" />
                            <el-table-column :label="$t('hrmViews.runDetail.expiresAt')" width="160">
                                <template #default="{ row }">
                                    <span>{{ formatExpires(row.expiresAt) }}</span>
                                </template>
                            </el-table-column>
                            <el-table-column :label="$t('hrmViews.resource.fileName')" prop="originalFileName" min-width="160" />
                            <el-table-column :label="$t('hrmViews.resource.resourceId')" prop="resourceId" width="180" />
                            <el-table-column :label="$t('hrmViews.resource.size')" prop="fileSize" width="90" />
                            <el-table-column :label="$t('hrmViews.common.operate')" width="130" fixed="right">
                                <template #default="{ row }">
                                    <el-button
                                        v-if="canPreview(row)"
                                        link
                                        type="primary"
                                        icon="View"
                                        :loading="busyId === row.artifactId"
                                        @click="previewArtifactRow(row)"
                                    >{{ $t('hrmViews.runDetail.preview') }}</el-button>
                                    <el-button
                                        link
                                        type="primary"
                                        icon="Download"
                                        :loading="busyId === row.artifactId"
                                        @click="downloadArtifactRow(row)"
                                    >{{ $t('hrmViews.runDetail.download') }}</el-button>
                                </template>
                            </el-table-column>
                        </el-table>
                        <el-alert
                            :title="$t('hrmViews.runDetail.artifactStorageTip')"
                            type="info"
                            :closable="false"
                            class="mt8"
                        />
                        <div class="mt8">
                            <el-button type="primary" size="small" :loading="reporting" @click="generateReport(false)">
                                {{ $t('hrmViews.runDetail.generateReport') }}
                            </el-button>
                            <el-button type="success" size="small" :loading="reporting" @click="generateReport(true)">
                                {{ $t('hrmViews.runDetail.generateReportNotify') }}
                            </el-button>
                        </div>
                    </el-tab-pane>
                </el-tabs>
            </template>
            <el-empty v-else-if="!loading" :description="$t('hrmViews.runDetail.notExist')" />
        </div>
    </el-drawer>
</template>

<script setup name="ConfigRunDetailDrawer">
import { ref, computed, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { saveAs } from "file-saver";
import { useI18n } from "vue-i18n";
import {
    getRun,
    listRunStages,
    listRunArtifacts,
    approveRunStage,
    retryRunStage,
    generateRunReport,
    downloadArtifact,
    previewArtifact
} from "@/api/hrm/configuration_task";

const { t } = useI18n();

const props = defineProps({ modelValue: Boolean, taskRunId: String });
const emit = defineEmits(["update:modelValue"]);

const visible = computed({
    get: () => props.modelValue,
    set: (value) => emit("update:modelValue", value)
});
const loading = ref(false);
const reporting = ref(false);
const busyId = ref("");
const run = ref(null);
const stages = ref([]);
const artifacts = ref([]);

// 服务端白名单内可安全预览的 MIME：png/jpeg/webp/text/json。
const SAFE_PREVIEW_MIMES = ["image/png", "image/jpeg", "image/webp", "text/plain", "application/json"];

function canPreview(row) {
    return SAFE_PREVIEW_MIMES.includes((row.mimeType || "").toLowerCase());
}

function safeFileName(row) {
    const name = (row.originalFileName || "").trim();
    return name || `${row.artifactType || "artifact"}-${row.artifactId}`;
}

// 资源过期时间展示：Agent 本地保留时长到期后截图会被自动清理，空值（报告类/旧数据）显示"—"
function formatExpires(value) {
    if (!value) return "—";
    const date = new Date(value);
    if (Number.isNaN(date.getTime())) return "—";
    const pad = (n) => String(n).padStart(2, "0");
    return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())} ${pad(date.getHours())}:${pad(date.getMinutes())}`;
}

function triggerSave(blob, row) {
    saveAs(new Blob([blob]), safeFileName(row));
}

async function downloadArtifactRow(row) {
    if (row.availabilityStatus && row.availabilityStatus !== "ONLINE") {
        ElMessage.warning(t('hrmViews.runDetail.artifactUnavailable', { status: row.availabilityStatus }));
        return;
    }
    busyId.value = row.artifactId;
    try {
        const blob = await downloadArtifact(row.artifactId);
        triggerSave(blob, row);
    } catch (e) {
        ElMessage.error(e.message || t('hrmViews.runDetail.downloadFailed'));
    } finally {
        busyId.value = "";
    }
}

async function previewArtifactRow(row) {
    busyId.value = row.artifactId;
    try {
        const blob = await previewArtifact(row.artifactId);
        const url = URL.createObjectURL(new Blob([blob], { type: row.mimeType }));
        window.open(url, "_blank");
        // 稍后回收对象 URL，给新窗口留出加载时间。
        setTimeout(() => URL.revokeObjectURL(url), 60000);
    } catch (e) {
        ElMessage.error(e.message || t('hrmViews.runDetail.previewFailed'));
    } finally {
        busyId.value = "";
    }
}

const stepResults = computed(() => {
    const steps = run.value?.result?.steps;
    return Array.isArray(steps) ? steps : [];
});

// 上传文件大小格式化（摘要里存的是字节数）
function formatFileSize(size) {
    const bytes = Number(size);
    if (!Number.isFinite(bytes) || bytes < 0) return "-";
    if (bytes < 1024) return `${bytes} B`;
    if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
    return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
}

watch(
    () => [props.modelValue, props.taskRunId],
    async ([opened]) => {
        if (!opened || !props.taskRunId) return;
        await loadAll();
    },
    { immediate: true }
);

async function loadAll() {
    loading.value = true;
    try {
        const [runRes, stageRes, artifactRes] = await Promise.all([
            getRun(props.taskRunId),
            listRunStages(props.taskRunId),
            listRunArtifacts(props.taskRunId)
        ]);
        run.value = runRes.data || null;
        stages.value = stageRes.data || [];
        artifacts.value = artifactRes.data || [];
    } catch (e) {
        ElMessage.error(e.message || t('hrmViews.runDetail.loadFailed'));
    } finally {
        loading.value = false;
    }
}

async function approve(row, approved) {
    let comment = "";
    if (!approved) {
        try {
            const res = await ElMessageBox.prompt(t('hrmViews.runDetail.rejectReasonPlaceholder'), t('hrmViews.runDetail.rejectTitle'), { type: "warning" });
            comment = res.value || "";
        } catch {
            return;
        }
    } else {
        try {
            await ElMessageBox.confirm(
                t('hrmViews.runDetail.approveConfirmMsg', { name: row.stageName }),
                t('hrmViews.runDetail.approveConfirmTitle'),
                { type: "warning" }
            );
        } catch {
            return;
        }
    }
    try {
        await approveRunStage(row.runStageId, { approved, comment });
        ElMessage.success(approved ? t('hrmViews.runDetail.approved') : t('hrmViews.runDetail.rejected'));
        loadAll();
    } catch (e) {
        ElMessage.error(e.message || t('hrmViews.runDetail.approveFailed'));
    }
}

async function retry(row) {
    try {
        await ElMessageBox.confirm(t('hrmViews.runDetail.retryConfirmMsg', { name: row.stageName }), t('hrmViews.runDetail.retryConfirmTitle'), {
            type: "warning"
        });
    } catch {
        return;
    }
    try {
        await retryRunStage(row.runStageId);
        ElMessage.success(t('hrmViews.runDetail.stageReset'));
        loadAll();
    } catch (e) {
        ElMessage.error(e.message || t('hrmViews.runDetail.retryFailed'));
    }
}

async function generateReport(notifyFeishu) {
    reporting.value = true;
    try {
        const res = await generateRunReport(props.taskRunId, notifyFeishu);
        ElMessage.success(t('hrmViews.runDetail.reportArchived'));
        // 报告登记为 report 产物后可直接用返回的 artifactId 下载。
        const artifactId = res?.data?.artifactId || res?.artifactId;
        if (artifactId) {
            const blob = await downloadArtifact(artifactId);
            triggerSave(blob, { artifactId, artifactType: "report", originalFileName: res?.data?.fileName || res?.fileName });
        }
        loadAll();
    } catch (e) {
        ElMessage.error(e.message || t('hrmViews.runDetail.reportFailed'));
    } finally {
        reporting.value = false;
    }
}

function evidenceStatusType(status) {
    return {
        NOT_REQUIRED: "info",
        PENDING: "warning",
        COMPLETE: "success",
        INCOMPLETE: "warning",
        FAILED: "danger"
    }[status] || "info";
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

function stageStatusType(status) {
    return {
        SUCCESS: "success",
        FAILED: "danger",
        CANCELLED: "info",
        SKIPPED: "info",
        WAITING_APPROVAL: "warning",
        RUNNING: "primary",
        PENDING: "info"
    }[status] || "info";
}
</script>

<style scoped>
.missing-list {
    margin: 0;
    padding-left: 18px;
}
.ml4 {
    margin-left: 4px;
}
.mt8 {
    margin-top: 8px;
}
.upload-files-expand {
    padding: 4px 12px;
}
.upload-file-item {
    display: flex;
    align-items: center;
    gap: 8px;
    padding: 2px 0;
}
.upload-file-name {
    font-weight: 600;
}
.upload-file-meta {
    color: #909399;
    font-size: 12px;
}
.upload-file-tip {
    margin-top: 6px;
    color: #909399;
    font-size: 12px;
}
.upload-file-none {
    color: #c0c4cc;
    font-size: 12px;
    padding-left: 12px;
}
</style>
