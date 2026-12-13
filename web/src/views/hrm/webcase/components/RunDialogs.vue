<template>
        <el-dialog
            v-model="showRunDialog"
            :title="$t('hrmViews.runDialog.title')"
            width="80%"
            destroy-on-close
            append-to-body
            :close-on-click-modal="false"
            :close-on-press-escape="false"
        >
            <el-form :model="runForm" label-width="120px">
                <el-form-item :label="$t('hrmViews.runDialog.targetCases')">
                    <el-input
                        :model-value="runTargetLabel"
                        type="textarea"
                        :rows="2"
                        readonly
                    />
                </el-form-item>
                <el-form-item :label="$t('hrmViews.recordingAction.runAgent')">
                    <AgentSelect
                        v-model="runForm.agentId"
                        value-type="agentId"
                        :placeholder="$t('hrmViews.recordingAction.agentPlaceholder')"
                    />
                </el-form-item>
                <el-form-item :label="$t('hrmViews.webcase.browser')">
                    <el-select
                        v-model="runForm.browserName"
                        style="width: 100%"
                    >
                        <el-option
                            v-for="item in browserOptions"
                            :key="item.value"
                            :label="item.label"
                            :value="item.value"
                        />
                    </el-select>
                </el-form-item>
                <el-row>
                    <el-col :span="12">
                        <el-form-item :label="$t('hrmViews.webcase.headless')">
                            <el-switch v-model="runForm.headless" />
                        </el-form-item>
                    </el-col>
                    <el-col :span="12">
                        <el-form-item
                            class="label-nowrap"
                            :label="$t('hrmViews.runDialog.restartBrowserEach')"
                        >
                            <el-switch v-model="runForm.closeBrowserOnFinish" />
                        </el-form-item>
                    </el-col>
                </el-row>

                <el-form-item :label="$t('hrmViews.recordingAction.credentialBinding')">
                    <el-select v-model="runForm.credentialBindingId" clearable filterable style="width: 100%" :placeholder="$t('hrmViews.recordingAction.credentialPlaceholder')">
                        <el-option v-for="item in webCredentialBindingOptions" :key="item.bindingId" :label="`${item.bindingName} / ${item.credentialName}`" :value="item.bindingId" />
                    </el-select>
                    <div class="form-tip">{{ $t('hrmViews.runDialog.credentialTip') }}</div>
                </el-form-item>
                <el-row v-if="runForm.credentialBindingId">
                    <el-col :span="12">
                        <el-form-item
                            :label="$t('hrmViews.recordingAction.localBrowserCache')"
                            v-hasPermi="['hrm:webCase:persistContext']"
                        >
                            <el-switch
                                v-model="runForm.persistContextEnabled"
                            />
                        </el-form-item>
                    </el-col>
                </el-row>
                <el-collapse v-model="runAdvancedPanels" class="mb12">
                    <el-collapse-item :title="$t('hrmViews.runDialog.advanced')" name="advanced">
                        <el-row :gutter="12">
                            <el-col :span="12">
                                <el-form-item :label="$t('hrmViews.runDialog.manualLoginGate')">
                                    <el-switch
                                        v-model="runForm.manualLoginEnabled"
                                    />
                                </el-form-item>
                            </el-col>
                            <el-col :span="12">
                                <el-form-item :label="$t('hrmViews.recordingDialog.loginWait')">
                                    <el-input-number
                                        v-model="runForm.manualLoginWaitSec"
                                        :min="0"
                                        :max="3600"
                                        :step="10"
                                        controls-position="right"
                                        style="width: 100%"
                                        :disabled="
                                            !runForm.manualLoginEnabled ||
                                            runForm.manualLoginRequireConfirm
                                        "
                                    />
                                </el-form-item>
                            </el-col>
                        </el-row>
                        <el-form-item :label="$t('hrmViews.runDialog.confirmAfterLogin')">
                            <el-switch
                                v-model="runForm.manualLoginRequireConfirm"
                                :disabled="!runForm.manualLoginEnabled"
                                inline-prompt
                                :active-text="$t('hrmViews.common.enabled')"
                                :inactive-text="$t('hrmViews.common.disabled')"
                            />
                        </el-form-item>
                        <el-form-item :label="$t('hrmViews.recordingAction.immediateLocatorIndex')">
                            <el-switch
                                v-model="runForm.immediateLocatorIndexMode"
                                inline-prompt
                                :active-text="$t('hrmViews.recordingAction.switchOn')"
                                :inactive-text="$t('hrmViews.recordingAction.switchLearn')"
                            />
                        </el-form-item>
                        <el-form-item>
                            <span class="step-detail-tip">
                                {{ $t('hrmViews.runDialog.confirmAfterLoginTip') }}
                            </span>
                        </el-form-item>
                    </el-collapse-item>
                </el-collapse>
                <el-row :gutter="12">
                    <el-col :span="12">
                        <el-form-item
                            class="label-nowrap"
                            :label="$t('hrmViews.runDialog.stepTimeoutOverride')"
                        >
                            <el-input-number
                                v-model="runForm.stepTimeoutMs"
                                :min="500"
                                :step="500"
                                controls-position="right"
                                style="width: 100%"
                            />
                        </el-form-item>
                    </el-col>
                    <el-col :span="12">
                        <el-form-item
                            class="label-nowrap"
                            :label="$t('hrmViews.runDialog.stepThinkTime')"
                        >
                            <el-input-number
                                v-model="runForm.stepThinkTimeMs"
                                :min="0"
                                :step="100"
                                controls-position="right"
                                style="width: 100%"
                            />
                        </el-form-item>
                    </el-col>
                </el-row>
            </el-form>
            <template #footer>
                <el-button @click="showRunDialog = false">{{ $t('hrmViews.common.cancel') }}</el-button>
                <el-button
                    type="primary"
                    :loading="loading.run"
                    @click="submitRun"
                    >{{ $t('hrmViews.common.run') }}</el-button
                >
            </template>
        </el-dialog>

        <el-dialog
            v-model="showRunDetailDialog"
            :title="runDetailTitle"
            width="90%"
            destroy-on-close
            append-to-body
            :close-on-click-modal="false"
            :close-on-press-escape="false"
            @close="stopRunDetailPoll"
        >
            <template v-if="runDetail">
                <el-descriptions :column="4" border class="mb16">
                    <el-descriptions-item :label="$t('hrmViews.runDialog.runId')">{{
                        runDetail.webCaseRunId
                    }}</el-descriptions-item>
                    <el-descriptions-item :label="$t('hrmViews.runDialog.belongCase')">{{
                        runDetail.caseName ||
                        getCaseName(runDetail.webCaseId) ||
                        runDetail.webCaseId
                    }}</el-descriptions-item>
                    <el-descriptions-item label="Agent">{{
                        runDetail.agentCode || "-"
                    }}</el-descriptions-item>
                    <el-descriptions-item :label="$t('hrmViews.common.status')">
                        <el-tag
                            :type="getRunStatusMeta(runDetail.status).type"
                            >{{
                                getRunStatusMeta(runDetail.status).label
                            }}</el-tag
                        >
                    </el-descriptions-item>
                    <el-descriptions-item :label="$t('hrmViews.runRecord.startTime')">{{
                        formatTime(runDetail.startedAt)
                    }}</el-descriptions-item>
                    <el-descriptions-item :label="$t('hrmViews.runRecord.endTime')">{{
                        formatTime(runDetail.endedAt)
                    }}</el-descriptions-item>
                    <el-descriptions-item :label="$t('hrmViews.recordingAction.duration')">{{
                        formatDuration(runDetail.durationMs)
                    }}</el-descriptions-item>
                    <el-descriptions-item :label="$t('hrmViews.runRecord.triggerType')">{{
                        runDetail.triggerType || "-"
                    }}</el-descriptions-item>
                </el-descriptions>

                <el-alert
                    v-if="runDetailFailureMessage"
                    :title="runDetailFailureMessage"
                    type="error"
                    show-icon
                    :closable="false"
                    class="mb16"
                />
                <el-alert
                    v-if="runCookieApplySummary"
                    :title="runCookieApplySummary"
                    :type="runCookieApplySummaryType"
                    show-icon
                    :closable="false"
                    class="mb16"
                />

                <div class="recording-toolbar">
                    <el-button @click="refreshRunDetail">{{ $t('hrmViews.runDialog.refreshDetail') }}</el-button>
                    <el-button
                        v-if="canStopRun(runDetail)"
                        type="warning"
                        @click="handleStopRun(runDetail)"
                        v-hasPermi="['hrm:webCase:run']"
                    >
                        {{ $t('hrmViews.report.stopRun') }}
                    </el-button>
                    <el-button
                        v-if="canCancelPreparedRun(runDetail)"
                        type="warning"
                        plain
                        @click="handleCancelPreparedRun(runDetail)"
                        v-hasPermi="['hrm:webCase:run']"
                    >
                        {{ $t('hrmViews.runDialog.cancelPrepare') }}
                    </el-button>
                    <el-button
                        type="danger"
                        plain
                        @click="handleDeleteRunRecords(runDetail)"
                        v-hasPermi="['hrm:webCase:remove']"
                        >{{ $t('hrmViews.runDialog.deleteRecords') }}</el-button
                    >
                </div>

                <el-tabs v-model="runDetailTab">
                    <el-tab-pane :label="$t('hrmViews.runDialog.stepList')" name="steps">
                        <el-table
                            :data="runStepResults"
                            border
                            max-height="320px"
                            class="mb16"
                        >
                            <el-table-column
                                :label="$t('hrmViews.recordingAction.step')"
                                prop="stepName"
                                min-width="220"
                            />
                            <el-table-column :label="$t('hrmViews.common.status')" width="110">
                                <template #default="scope">
                                    <el-tag
                                        :type="
                                            getStepStatusTagType(
                                                scope.row.status,
                                            )
                                        "
                                        >{{ scope.row.status || "-" }}</el-tag
                                    >
                                </template>
                            </el-table-column>
                            <el-table-column :label="$t('hrmViews.recordingAction.duration')" width="110">
                                <template #default="scope">{{
                                    formatDuration(scope.row.durationMs)
                                }}</template>
                            </el-table-column>
                            <el-table-column
                                :label="$t('hrmViews.recordingAction.page')"
                                prop="pageUrl"
                                min-width="220"
                                show-overflow-tooltip
                            />
                            <el-table-column
                                :label="$t('hrmViews.recordingAction.failureReason')"
                                min-width="260"
                                show-overflow-tooltip
                            >
                                <template #default="scope">{{
                                    getStepFailureReason(scope.row)
                                }}</template>
                            </el-table-column>
                        </el-table>
                    </el-tab-pane>
                    <el-tab-pane :label="$t('hrmViews.runDialog.stepsJson')" name="stepsJson">
                        <AceEditor
                            :content="runStepsJsonText"
                            lang="json"
                            :read-only="true"
                            height="320px"
                        />
                    </el-tab-pane>
                </el-tabs>
            </template>
        </el-dialog>
</template>

<script setup>
import AceEditor from "@/components/hrm/common/ace-editor.vue";
import AgentSelect from "@/components/common/AgentSelect.vue";

const props = defineProps({
    context: {
        type: Object,
        required: true,
    },
});

const {
    showRunDialog,
    runForm,
    runTargetLabel,
    browserOptions,
    webCredentialBindingOptions,
    runAdvancedPanels,
    loading,
    submitRun,
    showRunDetailDialog,
    runDetailTitle,
    stopRunDetailPoll,
    runDetail,
    getCaseName,
    getRunStatusMeta,
    formatTime,
    formatDuration,
    runDetailFailureMessage,
    runCookieApplySummary,
    runCookieApplySummaryType,
    refreshRunDetail,
    canStopRun,
    handleStopRun,
    canCancelPreparedRun,
    handleCancelPreparedRun,
    handleDeleteRunRecords,
    runDetailTab,
    runStepResults,
    getStepStatusTagType,
    getStepFailureReason,
    runStepsJsonText,
} = props.context;
</script>

<style scoped lang="scss">
@import "../styles/dialogs.scss";
</style>
