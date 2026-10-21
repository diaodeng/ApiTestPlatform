<template>
    <el-dialog
        :model-value="modelValue"
        title="录制回放"
        width="60%"
        destroy-on-close
        append-to-body
        :close-on-click-modal="false"
        :close-on-press-escape="false"
        @update:model-value="emit('update:modelValue', $event)"
    >
        <el-form :model="form" label-width="120px">
            <el-form-item label="录制会话">
                <el-input :model-value="recordingLabel" readonly />
            </el-form-item>
            <el-form-item label="执行 Agent">
                <el-select
                    v-model="form.agentId"
                    filterable
                    style="width: 100%"
                >
                    <el-option
                        v-for="item in agentOptions"
                        :key="item.agentId"
                        :label="`${item.agentName || item.agentCode} [${item.agentCode}]`"
                        :value="item.agentId"
                    />
                </el-select>
            </el-form-item>
            <el-form-item label="浏览器">
                <el-select v-model="form.browserName" style="width: 100%">
                    <el-option
                        v-for="item in browserOptions"
                        :key="item.value"
                        :label="item.label"
                        :value="item.value"
                    />
                </el-select>
            </el-form-item>
            <el-form-item label="无头模式">
                <el-switch v-model="form.headless" />
            </el-form-item>
            <el-form-item label="结束后关闭浏览器">
                <el-switch v-model="form.closeBrowserOnFinish" />
            </el-form-item>
            <el-form-item label="凭证绑定">
                <el-select
                    v-model="form.credentialBindingId"
                    clearable
                    filterable
                    style="width: 100%"
                    placeholder="可选：选择 Web 浏览器凭证绑定"
                >
                    <el-option
                        v-for="item in webCredentialBindingOptions"
                        :key="item.bindingId"
                        :label="`${item.bindingName} / ${item.credentialName}`"
                        :value="item.bindingId"
                    />
                </el-select>
            </el-form-item>
        </el-form>
        <el-alert
            title="回放采用异步执行：提交后立即返回，执行进度与结果请到「执行记录」中查看。"
            type="info"
            :closable="false"
            show-icon
            class="mb16"
        />
        <template #footer>
            <el-button @click="emit('update:modelValue', false)">取消</el-button>
            <el-button
                type="primary"
                :loading="submitting"
                @click="submitReplay"
                >开始回放</el-button
            >
        </template>
    </el-dialog>
</template>

<script setup>
import { computed, ref, watch } from "vue";
import { ElMessage } from "element-plus";
import { replayWebRecording } from "@/api/hrm/web_case.js";
import { browserOptions } from "../../views/hrm/webcase/utils/shared.js";

/**
 * WebRecordingReplayDialog 公共录制回放弹窗。
 *
 * 回放为异步两段式：提交只负责创建执行记录（后端立即返回），Agent 事件
 * 推进执行进度，结果在执行记录中查看，因此本弹窗不再展示同步结果。
 *
 * @property {boolean} modelValue 弹窗显隐
 * @property {Object} recording 录制记录（列表行或详情）
 * @property {Array} agentOptions 执行 Agent 选项
 * @property {Array} webCredentialBindingOptions Web 凭证绑定选项
 * @emits replay-started 回放提交成功（payload 为接口返回 result）
 */
const props = defineProps({
    modelValue: { type: Boolean, default: false },
    recording: { type: Object, default: null },
    agentOptions: { type: Array, default: () => [] },
    webCredentialBindingOptions: { type: Array, default: () => [] },
});

const emit = defineEmits(["update:modelValue", "replay-started"]);

const submitting = ref(false);
const form = ref({
    agentId: undefined,
    browserName: "chromium",
    headless: false,
    closeBrowserOnFinish: true,
    credentialBindingId: undefined,
});

const recordingLabel = computed(
    () =>
        `${props.recording?.recordingId || "-"}（${
            props.recording?.sessionName || "未命名录制"
        }）`,
);

// 弹窗打开时用录制记录初始化表单（浏览器/无头取录制原值，Agent 需用户选择）
watch(
    () => props.modelValue,
    (visible) => {
        if (visible) {
            form.value = {
                agentId: undefined,
                browserName: props.recording?.browserName || "chromium",
                headless: Boolean(props.recording?.headless),
                closeBrowserOnFinish: true,
                credentialBindingId: undefined,
            };
        }
    },
);

/**
 * 提交回放：接口创建执行记录后立即返回（异步执行），成功后关闭弹窗并
 * 通知父级刷新执行记录；提交失败必须自己提示（本链路已关闭全局错误弹窗）。
 * @returns {void}
 */
function submitReplay() {
    if (!props.recording?.recordingId) {
        ElMessage.error("缺少录制会话ID");
        return;
    }
    if (!form.value.agentId) {
        ElMessage.error("请选择执行 Agent");
        return;
    }
    submitting.value = true;
    replayWebRecording({
        recordingId: props.recording.recordingId,
        agentId: form.value.agentId,
        browserName: form.value.browserName,
        headless: form.value.headless,
        closeBrowserOnFinish: form.value.closeBrowserOnFinish,
        credentialBindingId: form.value.credentialBindingId || undefined,
    })
        .then((response) => {
            emit("update:modelValue", false);
            emit("replay-started", response.data || null);
            ElMessage.success(response.msg || "回放已开始，请到执行记录中查看进度与结果");
        })
        .catch((error) => {
            const message =
                error?.message ||
                error?.msg ||
                "回放提交失败，请检查 Agent 连接后重试";
            ElMessage.error(message);
        })
        .finally(() => {
            submitting.value = false;
        });
}
</script>
