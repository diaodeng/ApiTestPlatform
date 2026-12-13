<template>
    <WebRecordingTable
        ref="tableRef"
        default-source=""
        :action-column-width="330"
        @open-recording-dialog="emit('open-recording-dialog')"
        @open-detail="emit('open-detail', $event)"
        @deleted="emit('deleted', $event)"
        @sync-case-options="emit('sync-case-options', $event)"
    >
        <template #extra-actions="{ row }">
            <el-button
                link
                type="success"
                icon="VideoPlay"
                :disabled="!canUseRecordingResult(row.status)"
                @click="emit('open-replay', row)"
                v-hasPermi="['hrm:webCase:run']"
                >{{ $t('hrmViews.recording.replay') }}</el-button
            >
            <el-button
                link
                type="warning"
                icon="Plus"
                :disabled="!canUseRecordingResult(row.status)"
                @click="emit('open-action', 'create', row)"
                v-hasPermi="['hrm:webCase:add']"
                >{{ $t('hrmViews.recording.saveAsCase') }}</el-button
            >
        </template>
    </WebRecordingTable>
</template>

<script setup>
import { ref } from "vue";
import WebRecordingTable from "@/components/web-recording/WebRecordingTable.vue";

/**
 * RecordingTab 组件事件定义。
 * @property {(rows: Array) => void} sync-case-options 同步父组件可复用的用例选项
 * @property {() => void} open-recording-dialog 打开新建录制弹窗
 * @property {(row: object) => void} open-detail 打开录制详情弹窗
 * @property {(row: object) => void} open-replay 打开回放弹窗
 * @property {(mode: string, row: object) => void} open-action 打开录制结果保存弹窗
 * @property {(ids: Array<string>) => void} deleted 删除记录后通知父组件清理详情状态
 */
const emit = defineEmits([
    "sync-case-options",
    "open-recording-dialog",
    "open-detail",
    "open-replay",
    "open-action",
    "deleted",
]);

const tableRef = ref(null);

/**
 * 判断录制结果是否可回放或保存。
 * @param {number|string} status 录制状态
 * @returns {boolean} 是否可用
 */
function canUseRecordingResult(status) {
    return [3, 4, 5].includes(Number(status));
}

defineExpose({
    getRecordingList: (...args) => tableRef.value?.getRecordingList(...args),
    resetRecordingQuery: (...args) =>
        tableRef.value?.resetRecordingQuery(...args),
    findRecordingById: (...args) =>
        tableRef.value?.findRecordingById(...args),
    searchCaseOptions: (...args) => tableRef.value?.searchCaseOptions(...args),
    handleStopRecording: (...args) =>
        tableRef.value?.handleStopRecording(...args),
    handleCancelPreparedRecording: (...args) =>
        tableRef.value?.handleCancelPreparedRecording(...args),
    handleDeleteRecords: (...args) =>
        tableRef.value?.handleDeleteRecords(...args),
});
</script>
