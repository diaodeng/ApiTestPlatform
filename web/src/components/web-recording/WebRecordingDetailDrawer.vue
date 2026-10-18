<template>
    <el-drawer
        :model-value="modelValue"
        title="录制详情"
        size="70%"
        destroy-on-close
        append-to-body
        @update:model-value="handleVisibleChange"
        @open="handleOpen"
    >
        <div v-loading="detailLoading">
            <template v-if="recordingDetail">
                <el-descriptions :column="4" border class="mb16">
                    <el-descriptions-item label="录制ID">{{
                        recordingDetail.recordingId
                    }}</el-descriptions-item>
                    <el-descriptions-item label="录制名称">{{
                        recordingDetail.sessionName || "-"
                    }}</el-descriptions-item>
                    <el-descriptions-item label="来源">
                        <el-tag
                            size="small"
                            :type="getRecordingSourceMeta(recordingDetail.source).type"
                            >{{
                                getRecordingSourceMeta(recordingDetail.source)
                                    .label
                            }}</el-tag
                        >
                    </el-descriptions-item>
                    <el-descriptions-item label="状态">
                        <el-tag
                            :type="getRecordingStatusMeta(recordingDetail.status).type"
                            >{{
                                getRecordingStatusMeta(recordingDetail.status)
                                    .label
                            }}</el-tag
                        >
                    </el-descriptions-item>
                    <el-descriptions-item label="Agent">{{
                        recordingDetail.agentCode || "-"
                    }}</el-descriptions-item>
                    <el-descriptions-item label="浏览器">{{
                        recordingDetail.browserName || "-"
                    }}</el-descriptions-item>
                    <el-descriptions-item label="开始时间">{{
                        formatTime(recordingDetail.startedAt)
                    }}</el-descriptions-item>
                    <el-descriptions-item label="结束时间">{{
                        formatTime(recordingDetail.endedAt)
                    }}</el-descriptions-item>
                </el-descriptions>

                <el-alert
                    v-if="recordingDetail.errorMessage"
                    :title="recordingDetail.errorMessage"
                    type="error"
                    :closable="false"
                    show-icon
                    class="mb16"
                />

                <div class="recording-toolbar mb16">
                    <el-button @click="handleRefresh">刷新详情</el-button>
                    <slot name="detail-actions" :detail="recordingDetail" />
                </div>

                <el-tabs v-model="detailTab">
                    <el-tab-pane label="步骤预览" name="steps">
                        <el-table
                            :data="previewSteps"
                            border
                            max-height="380px"
                        >
                            <el-table-column
                                label="序号"
                                prop="stepIndex"
                                width="80"
                            />
                            <el-table-column label="动作" width="120">
                                <template #default="scope">{{
                                    getActionLabel(scope.row.actionType)
                                }}</template>
                            </el-table-column>
                            <el-table-column
                                label="步骤名称"
                                prop="stepName"
                                min-width="220"
                            />
                            <el-table-column label="定位信息" min-width="280">
                                <template #default="scope">{{
                                    describeStepTarget(scope.row)
                                }}</template>
                            </el-table-column>
                            <el-table-column
                                label="输入/参数"
                                min-width="220"
                                show-overflow-tooltip
                            >
                                <template #default="scope">{{
                                    summarizeStepParams(scope.row)
                                }}</template>
                            </el-table-column>
                        </el-table>
                    </el-tab-pane>
                    <el-tab-pane label="原始事件" name="events">
                        <el-table
                            :data="eventRows"
                            border
                            max-height="380px"
                        >
                            <el-table-column
                                label="序号"
                                prop="eventIndex"
                                width="80"
                            />
                            <el-table-column
                                label="事件类型"
                                prop="eventType"
                                width="140"
                            />
                            <el-table-column label="动作" min-width="160">
                                <template #default="scope">{{
                                    scope.row.payload?.actionType || "-"
                                }}</template>
                            </el-table-column>
                            <el-table-column label="步骤名称" min-width="220">
                                <template #default="scope">{{
                                    scope.row.payload?.stepName || "-"
                                }}</template>
                            </el-table-column>
                            <el-table-column label="元素文本" min-width="220">
                                <template #default="scope">{{
                                    scope.row.payload?.targetSnapshot
                                        ?.elementText || "-"
                                }}</template>
                            </el-table-column>
                        </el-table>
                    </el-tab-pane>
                    <el-tab-pane label="原始 JSON" name="json">
                        <AceEditor
                            :content="detailJsonText"
                            lang="json"
                            :read-only="true"
                            height="400px"
                        />
                    </el-tab-pane>
                </el-tabs>
            </template>
        </div>
    </el-drawer>
</template>

<script setup>
import { computed, getCurrentInstance, ref, watch } from "vue";
import AceEditor from "@/components/hrm/common/ace-editor.vue";
import {
    describeStepTarget,
    getActionLabel,
    summarizeStepParams,
} from "@/components/hrm/case/webcase/domain/stepDomain.js";
import { getRecordingSourceMeta } from "./recordingSource.js";
import {
    recordingStatusOptions,
    safeJsonStringify,
} from "../../views/hrm/webcase/utils/shared.js";
import { useWebRecordingDetail } from "./useWebRecordingDetail.js";

/**
 * WebRecordingDetailDrawer 公共录制详情抽屉。
 *
 * 与 Web 测试管理页的录制详情弹窗同数据源（录制详情接口 + 3 秒轮询），
 * 供配置任务页等轻量场景复用；用例专属动作（保存为新用例/追加/覆盖）
 * 与本地隐藏步骤能力不在此组件内，由页面通过插槽注入自己的动作。
 *
 * @property {boolean} modelValue 抽屉显隐
 * @property {string|number} recordingId 录制会话 ID
 */
const props = defineProps({
    modelValue: { type: Boolean, default: false },
    recordingId: { type: [String, Number], default: undefined },
});

const emit = defineEmits(["update:modelValue", "replay"]);

const { proxy } = getCurrentInstance();
const detailTab = ref("steps");

const {
    recordingDetail,
    detailLoading,
    loadDetail,
    refreshDetail,
    startDetailPoll,
    stopDetailPoll,
} = useWebRecordingDetail();

const previewSteps = computed(() =>
    Array.isArray(recordingDetail.value?.steps)
        ? recordingDetail.value.steps
        : [],
);

const eventRows = computed(() =>
    Array.isArray(recordingDetail.value?.events)
        ? recordingDetail.value.events
        : [],
);

const detailJsonText = computed(() =>
    safeJsonStringify(recordingDetail.value || {}),
);

/**
 * 格式化时间。
 * @param {string|number|Date} value 时间值
 * @returns {string} 格式化文本
 */
function formatTime(value) {
    return value ? proxy.parseTime(value) : "-";
}

/**
 * 获取录制状态标签配置。
 * @param {number|string} status 状态值
 * @returns {{label: string, type: string}} 状态配置
 */
function getRecordingStatusMeta(status) {
    return (
        recordingStatusOptions.find((item) => item.value === status) || {
            label: `${status ?? "-"}`,
            type: "info",
        }
    );
}

/**
 * 抽屉显隐变化：关闭时停止轮询。
 * @param {boolean} visible 是否可见
 * @returns {void}
 */
function handleVisibleChange(visible) {
    if (!visible) {
        stopDetailPoll();
    }
    emit("update:modelValue", visible);
}

/**
 * 抽屉打开时加载详情；录制未到终态则启动轮询。
 * @returns {void}
 */
function handleOpen() {
    if (!props.recordingId) return;
    detailTab.value = "steps";
    loadDetail(props.recordingId).then((detail) => {
        if (detail && ![3, 4, 5].includes(Number(detail.status))) {
            startDetailPoll();
        }
    });
}

/**
 * 手动刷新；刷新后按终态收敛轮询。
 * @returns {void}
 */
function handleRefresh() {
    refreshDetail();
}

watch(
    () => props.modelValue,
    (visible) => {
        if (visible) {
            handleOpen();
        } else {
            stopDetailPoll();
        }
    },
);
</script>

<style scoped lang="scss">
.recording-toolbar {
    display: flex;
    gap: 8px;
    flex-wrap: wrap;
}
</style>
