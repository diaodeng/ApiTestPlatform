<template>
    <el-dialog
        v-model="visible"
        :title="$t('hrmViews.recordingDialog.title')"
        width="720px"
        append-to-body
        destroy-on-close
        :close-on-click-modal="false"
        @close="handleDialogClose"
    >
        <!-- 失败提示条：独立于表单展示完整错误信息，不会被列宽截断 -->
        <el-alert
            v-if="startFailed"
            :title="t('hrmViews.recordingDialog.failed', { reason: startFailedReason })"
            type="error"
            :closable="false"
            class="mb12"
            show-icon
        />

        <el-form :model="recordingForm" label-width="120px">
            <el-row :gutter="16">
                <el-col :span="12">
                    <el-form-item :label="$t('hrmViews.recordingDialog.name')">
                        <el-input
                            v-model="recordingForm.sessionName"
                            :placeholder="$t('hrmViews.recordingDialog.namePlaceholder')"
                            maxlength="128"
                        />
                    </el-form-item>
                </el-col>
                <el-col :span="12">
                    <el-form-item :label="$t('hrmViews.task.agent')" required>
                        <AgentSelect
                            v-model="recordingForm.agentId"
                            value-type="agentId"
                            only-online
                            :placeholder="$t('hrmViews.task.agentPlaceholder')"
                        />
                    </el-form-item>
                </el-col>
                <el-col :span="12">
                    <el-form-item :label="$t('hrmViews.webcase.browser')">
                        <el-select v-model="recordingForm.browserName" style="width: 100%">
                            <el-option
                                v-for="item in browserOptions"
                                :key="item.value"
                                :label="item.label"
                                :value="item.value"
                            />
                        </el-select>
                    </el-form-item>
                </el-col>
                <el-col :span="12">
                    <el-form-item :label="$t('hrmViews.webcase.headless')">
                        <el-switch v-model="recordingForm.headless" />
                    </el-form-item>
                </el-col>
                <el-col :span="24">
                    <el-form-item :label="$t('hrmViews.webcase.startUrl')" required>
                        <el-input v-model="recordingForm.startUrl" placeholder="https://example.com" />
                    </el-form-item>
                </el-col>
                <el-col :span="24">
                    <el-form-item :label="$t('hrmViews.recordingDialog.credential')">
                        <el-select
                            v-model="recordingForm.credentialBindingId"
                            :placeholder="$t('hrmViews.recordingDialog.credentialPlaceholder')"
                            clearable
                            filterable
                            style="width: 100%"
                        >
                            <el-option
                                v-for="item in credentialOptions"
                                :key="item.bindingId"
                                :label="item.bindingName || item.bindingId"
                                :value="item.bindingId"
                            />
                        </el-select>
                    </el-form-item>
                </el-col>
                <el-col :span="12">
                    <el-form-item :label="$t('hrmViews.recordingDialog.manualLogin')">
                        <el-switch v-model="recordingForm.manualLoginEnabled" />
                        <span class="hint">{{ $t('hrmViews.recordingDialog.manualLoginHint') }}</span>
                    </el-form-item>
                </el-col>
                <el-col :span="12" v-if="recordingForm.manualLoginEnabled">
                    <el-form-item :label="$t('hrmViews.recordingDialog.loginWait')">
                        <el-input-number v-model="recordingForm.manualLoginWaitSec" :min="1" :max="3600" />
                    </el-form-item>
                </el-col>
                <el-col :span="12">
                    <el-form-item :label="saveSwitchLabel">
                        <el-switch
                            v-model="recordingForm.saveCredentialAfterRecording"
                            :disabled="saveSwitchDisabled"
                        />
                        <span class="hint">{{ saveSwitchHint }}</span>
                    </el-form-item>
                </el-col>
                <el-col
                    :span="12"
                    v-if="recordingForm.saveCredentialAfterRecording && !isWritebackMode"
                >
                    <el-form-item :label="$t('hrmViews.recordingDialog.newCredentialName')">
                        <el-input
                            v-model="recordingForm.credentialName"
                            :placeholder="$t('hrmViews.recordingDialog.newCredentialNamePlaceholder')"
                            maxlength="128"
                        />
                    </el-form-item>
                </el-col>
            </el-row>
        </el-form>

        <!-- 录制中/已结束的运行态视图；失败时不展示（回到表单态允许重新开始） -->
        <template v-if="recordingForm.recordingId && !startFailed">
            <el-alert
                v-if="liveStatusText"
                :title="liveStatusText"
                :type="liveStatusType"
                :closable="false"
                class="mb12"
                show-icon
            />
            <el-descriptions :column="1" border class="mb12">
                <el-descriptions-item :label="$t('hrmViews.recordingDialog.currentRecordingId')">
                    <span class="recording-id">{{ recordingForm.recordingId }}</span>
                </el-descriptions-item>
            </el-descriptions>
            <el-alert
                :title="$t('hrmViews.recordingDialog.keepOpenTip')"
                type="warning"
                :closable="false"
                class="mb12"
            />
            <el-alert
                :title="$t('hrmViews.recordingDialog.altClickTip')"
                type="info"
                :closable="false"
                class="mb12"
                show-icon
            />
        </template>
        <el-alert
            v-if="!recordingForm.recordingId || startFailed"
            :title="$t('hrmViews.recordingDialog.startTip')"
            type="info"
            :closable="false"
            class="mb12"
        />

        <template #footer>
            <template v-if="recordingForm.recordingId && !startFailed && !finished">
                <el-button @click="visible = false">{{ $t('hrmViews.recordingDialog.closeKeepRecording') }}</el-button>
                <el-button type="danger" :loading="submitting" @click="stopRecording">{{ $t('hrmViews.recordingDialog.stop') }}</el-button>
            </template>
            <template v-else>
                <el-button v-if="finished && !startFailed" @click="visible = false">{{ $t('hrmViews.common.close') }}</el-button>
                <el-button v-else @click="visible = false">{{ startFailed ? $t('hrmViews.common.close') : $t('hrmViews.common.cancel') }}</el-button>
                <el-button type="primary" :loading="submitting" @click="startRecording">
                    {{ startFailed ? $t('hrmViews.recordingDialog.restart') : finished ? $t('hrmViews.recordingDialog.startNew') : $t('hrmViews.recordingDialog.start') }}
                </el-button>
            </template>
        </template>
    </el-dialog>
</template>

<script setup name="ConfigRecordingDialog">
import { computed, watch } from "vue";
import { useI18n } from "vue-i18n";
import { browserOptions } from "@/components/hrm/case/webcase/utils/shared.js";
import AgentSelect from "@/components/common/AgentSelect.vue";
import {
    useStandaloneRecording
} from "../composables/useStandaloneRecording.js";

const { t } = useI18n();

const props = defineProps({
    modelValue: Boolean,
    credentialOptions: { type: Array, default: () => [] }
});
const emit = defineEmits(["update:modelValue"]);

const visible = computed({
    get: () => props.modelValue,
    set: (value) => emit("update:modelValue", value)
});

// 登录凭证选项：与 Web 用例录制共用统一凭证的 Web 投影绑定（playwright_storage 类型）。
// 注意：必须先于 useStandaloneRecording 声明——组合函数的停止逻辑要按选中绑定分派保存/回写。
const credentialOptions = computed(() => props.credentialOptions || []);

const {
    submitting,
    recordingForm,
    liveStatusText,
    liveStatusType,
    startFailed,
    startFailedReason,
    finished,
    resetRecordingState,
    startRecording,
    stopRecording,
    handleDialogClose
} = useStandaloneRecording({ credentialBindingOptions: credentialOptions });

// 开关语义随凭证选择切换：
// - 未选凭证 → 保存为新凭证；
// - 已选凭证 → 回写到该凭证（仅当绑定开启"允许回写"时可用）。
const selectedBinding = computed(() =>
    credentialOptions.value.find(
        (item) => String(item.bindingId) === String(recordingForm.value.credentialBindingId || "")
    )
);
const isWritebackMode = computed(() => Boolean(selectedBinding.value));
const writebackAllowed = computed(() => Boolean(selectedBinding.value?.writebackEnabled));
const saveSwitchLabel = computed(() =>
    isWritebackMode.value ? t('hrmViews.recordingDialog.writebackSelected') : t('hrmViews.recordingDialog.saveAsNew')
);
const saveSwitchDisabled = computed(() => isWritebackMode.value && !writebackAllowed.value);
const saveSwitchHint = computed(() => {
    if (!isWritebackMode.value) return t('hrmViews.recordingDialog.saveAsNewHint');
    if (writebackAllowed.value) return t('hrmViews.recordingDialog.writebackHint', { name: selectedBinding.value.bindingName });
    return t('hrmViews.recordingDialog.writebackDisabledHint');
});

// 每次打开弹窗都复位到全新状态：el-dialog 关闭不会销毁组合函数里的表单状态，
// 不复位会残留上一次的录制数据（表单值、录制 ID、失败提示等）。
watch(visible, (opened) => {
    if (opened) resetRecordingState();
});
</script>

<style lang="scss" scoped>
.hint {
    margin-left: 8px;
    color: var(--el-text-color-secondary);
    font-size: 12px;
}

.mb12 {
    margin-bottom: 12px;
}

.recording-id {
    word-break: break-all;
}
</style>
