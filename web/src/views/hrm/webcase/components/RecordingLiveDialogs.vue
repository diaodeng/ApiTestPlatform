<template>
        <el-dialog
            v-model="showRecordingDialog"
            :title="recordingDialogTitle"
            width="90%"
            destroy-on-close
            append-to-body
            :close-on-click-modal="false"
            :close-on-press-escape="false"
            @close="stopRecordingPoll"
        >
            <el-form :model="recordingForm" label-width="120px" class="mb12">
                <el-row :gutter="16">
                    <el-col :span="12">
                        <el-form-item :label="$t('hrmViews.liveRecording.linkedCase')">
                            <el-input
                                :model-value="recordingLinkedCaseLabel"
                                readonly
                            />
                        </el-form-item>
                    </el-col>
                    <el-col :span="12">
                        <el-form-item :label="$t('hrmViews.liveRecording.recordingName')">
                            <el-input
                                v-model="recordingForm.sessionName"
                                :placeholder="$t('hrmViews.liveRecording.recordingNamePlaceholder')"
                            />
                        </el-form-item>
                    </el-col>
                    <el-col :span="12">
                        <el-form-item :label="$t('hrmViews.liveRecording.agent')">
                            <AgentSelect
                                v-model="recordingForm.agentId"
                                value-type="agentId"
                                only-online
                                :placeholder="$t('hrmViews.liveRecording.agentPlaceholder')"
                            />
                        </el-form-item>
                    </el-col>
                    <el-col :span="6">
                        <el-form-item :label="$t('hrmViews.webcase.browser')">
                            <el-select
                                v-model="recordingForm.browserName"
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
                    </el-col>
                    <el-col :span="6">
                        <el-form-item :label="$t('hrmViews.liveRecording.headless')">
                            <el-switch v-model="recordingForm.headless" />
                        </el-form-item>
                    </el-col>
                    <el-col :span="24">
                        <el-form-item :label="$t('hrmViews.webcase.startUrl')">
                            <el-input
                                v-model="recordingForm.startUrl"
                                placeholder="https://example.com"
                            />
                        </el-form-item>
                    </el-col>
                    <el-col :span="12">
                        <el-form-item :label="$t('hrmViews.liveRecording.currentRecordingId')">
                            <el-input
                                :model-value="recordingForm.recordingId || '-'"
                                readonly
                            />
                        </el-form-item>
                    </el-col>
                    <el-col :span="12"><el-form-item :label="$t('hrmViews.liveRecording.saveCredentialAfterStop')"><el-switch v-model="recordingForm.saveCredentialAfterRecording" /></el-form-item></el-col>
                    <el-col v-if="recordingForm.saveCredentialAfterRecording" :span="24"><el-form-item :label="$t('hrmViews.liveRecording.newCredentialName')"><el-input v-model="recordingForm.credentialName" :placeholder="$t('hrmViews.liveRecording.newCredentialPlaceholder')" /></el-form-item></el-col>

                    <el-col :span="24">
                        <el-collapse v-model="recordingAdvancedPanels">
                            <el-collapse-item :title="$t('hrmViews.liveRecording.advancedSettings')" name="advanced">
                                <el-row :gutter="16">
                                    <el-col :span="24">
                                        <el-form-item :label="$t('hrmViews.liveRecording.credentialBinding')">
                                            <el-select v-model="recordingForm.credentialBindingId" clearable filterable style="width: 100%" :placeholder="$t('hrmViews.liveRecording.credentialBindingPlaceholder')">
                                                <el-option v-for="item in webCredentialBindingOptions" :key="item.bindingId" :label="`${item.bindingName} / ${item.credentialName}`" :value="item.bindingId" />
                                            </el-select>
                                        </el-form-item>
                                    </el-col>
                                    <el-col v-if="recordingForm.credentialBindingId" :span="12" v-hasPermi="['hrm:webCase:persistContext']">
                                            <el-form-item :label="$t('hrmViews.liveRecording.localBrowserCache')">
                                            <el-switch
                                                v-model="
                                                    recordingForm.persistContextEnabled
                                                "
                                            />
                                        </el-form-item>
                                    </el-col>
                                    <el-col :span="6">
                                        <el-form-item :label="$t('hrmViews.liveRecording.windowMaximize')">
                                            <el-switch
                                                v-model="
                                                    recordingForm.windowMaximize
                                                "
                                            />
                                        </el-form-item>
                                    </el-col>
                                    <el-col :span="6">
                                        <el-form-item :label="$t('hrmViews.liveRecording.windowWidth')">
                                            <el-input-number
                                                v-model="
                                                    recordingForm.windowWidth
                                                "
                                                :min="1"
                                                :step="100"
                                                controls-position="right"
                                                style="width: 100%"
                                                :disabled="
                                                    recordingForm.windowMaximize
                                                "
                                                :placeholder="$t('hrmViews.liveRecording.windowWidthPlaceholder')"
                                            />
                                        </el-form-item>
                                    </el-col>
                                    <el-col :span="6">
                                        <el-form-item :label="$t('hrmViews.liveRecording.windowHeight')">
                                            <el-input-number
                                                v-model="
                                                    recordingForm.windowHeight
                                                "
                                                :min="1"
                                                :step="100"
                                                controls-position="right"
                                                style="width: 100%"
                                                :disabled="
                                                    recordingForm.windowMaximize
                                                "
                                                :placeholder="$t('hrmViews.liveRecording.windowHeightPlaceholder')"
                                            />
                                        </el-form-item>
                                    </el-col>
                                    <el-col :span="6">
                                        <el-form-item
                                            class="label-nowrap"
                                            :label="$t('hrmViews.liveRecording.closeBrowserOnStop')"
                                        >
                                            <el-switch
                                                v-model="
                                                    recordingForm.closeBrowserOnStop
                                                "
                                            />
                                        </el-form-item>
                                    </el-col>
                                    <el-col :span="6">
                                        <el-form-item :label="$t('hrmViews.liveRecording.enableAssertionRecording')">
                                            <el-switch
                                                v-model="
                                                    recordingForm.captureAssertions
                                                "
                                            />
                                        </el-form-item>
                                    </el-col>
                                    <el-col :span="6">
                                        <el-form-item :label="$t('hrmViews.liveRecording.assertionAttachMode')">
                                            <el-switch
                                                v-model="
                                                    recordingForm.attachAssertionsToPreviousStep
                                                "
                                                :disabled="
                                                    !recordingForm.captureAssertions
                                                "
                                                inline-prompt
                                                :active-text="$t('hrmViews.liveRecording.attachModeInsideStep')"
                                                :inactive-text="$t('hrmViews.liveRecording.attachModeSameLevel')"
                                            />
                                        </el-form-item>
                                    </el-col>
                                    <el-col :span="6">
                                        <el-form-item :label="$t('hrmViews.liveRecording.autoAssertOnClick')">
                                            <el-switch
                                                v-model="
                                                    recordingForm.autoAssertTextOnClick
                                                "
                                                :disabled="
                                                    !recordingForm.captureAssertions
                                                "
                                            />
                                        </el-form-item>
                                    </el-col>
                                    <el-col :span="6">
                                        <el-form-item :label="$t('hrmViews.liveRecording.manualLoginGate')">
                                            <el-switch
                                                v-model="
                                                    recordingForm.manualLoginEnabled
                                                "
                                            />
                                        </el-form-item>
                                    </el-col>
                                    <el-col :span="6">
                                        <el-form-item :label="$t('hrmViews.liveRecording.confirmAfterLogin')">
                                            <el-switch
                                                v-model="
                                                    recordingForm.manualLoginRequireConfirm
                                                "
                                                :disabled="
                                                    !recordingForm.manualLoginEnabled
                                                "
                                                inline-prompt
                                                :active-text="$t('hrmViews.common.enabled')"
                                                :inactive-text="$t('hrmViews.common.disabled')"
                                            />
                                        </el-form-item>
                                    </el-col>
                                    <el-col :span="6">
                                        <el-form-item :label="$t('hrmViews.liveRecording.loginWaitSeconds')">
                                            <el-input-number
                                                v-model="
                                                    recordingForm.manualLoginWaitSec
                                                "
                                                :min="0"
                                                :max="3600"
                                                :step="10"
                                                controls-position="right"
                                                style="width: 100%"
                                                :disabled="
                                                    !recordingForm.manualLoginEnabled ||
                                                    recordingForm.manualLoginRequireConfirm
                                                "
                                            />
                                        </el-form-item>
                                    </el-col>
                                </el-row>
                            </el-collapse-item>
                        </el-collapse>
                    </el-col>
                </el-row>
            </el-form>

            <div class="recording-toolbar">
                <el-button
                    type="primary"
                    :loading="loading.recording"
                    @click="startRecording"
                    >{{ $t('hrmViews.liveRecording.start') }}</el-button
                >
                <el-button
                    type="warning"
                    :disabled="!recordingForm.recordingId"
                    @click="stopRecording"
                    >{{ $t('hrmViews.liveRecording.stop') }}</el-button
                >
                <el-button
                    :disabled="!recordingForm.recordingId"
                    @click="refreshRecording"
                    >{{ $t('hrmViews.liveRecording.refreshDetail') }}</el-button
                >
                <el-button
                    type="success"
                    :disabled="!recordingForm.recordingId"
                    @click="openRecordingDetail(recordingForm.recordingId)"
                    >{{ $t('hrmViews.liveRecording.viewDetail') }}</el-button
                >
                <el-button
                    type="success"
                    plain
                    :disabled="!recordingResultReady"
                    @click="
                        openRecordingActionDialog(
                            'create',
                            recordingForm.recordingId,
                        )
                    "
                    >{{ $t('hrmViews.liveRecording.saveAsCase') }}</el-button
                >
                <el-button
                    type="info"
                    plain
                    :disabled="!recordingResultReady"
                    @click="
                        openRecordingActionDialog(
                            'append',
                            recordingForm.recordingId,
                        )
                    "
                    >{{ $t('hrmViews.liveRecording.appendToCase') }}</el-button
                >
                <el-button
                    type="danger"
                    plain
                    :disabled="!recordingResultReady"
                    @click="
                        openRecordingActionDialog(
                            'replace',
                            recordingForm.recordingId,
                        )
                    "
                    >{{ $t('hrmViews.liveRecording.replaceCase') }}</el-button
                >
            </div>
            <el-alert
                :title="recordingAssertionTipText"
                type="info"
                :closable="false"
                show-icon
                class="mb12"
            />

            <el-alert
                :title="recordingLiveStatusText"
                :type="recordingLiveStatusType"
                :closable="false"
                show-icon
                class="mb16"
            />

            <el-tabs v-model="recordingLiveTab">
                <el-tab-pane :label="$t('hrmViews.liveRecording.stepsTab')" name="steps">
                    <el-alert
                        :title="$t('hrmViews.liveRecording.deleteStepHint')"
                        type="info"
                        :closable="false"
                        show-icon
                        class="mb12"
                    />
                    <el-table
                        :data="liveRecordingSteps"
                        border
                        max-height="300px"
                        class="mb16"
                    >
                        <el-table-column
                            :label="$t('hrmViews.liveRecording.stepIndex')"
                            prop="stepIndex"
                            width="80"
                        />
                        <el-table-column :label="$t('hrmViews.liveRecording.action')" width="120">
                            <template #default="scope">{{
                                getActionLabel(scope.row.actionType)
                            }}</template>
                        </el-table-column>
                        <el-table-column
                            :label="$t('hrmViews.liveRecording.stepName')"
                            prop="stepName"
                            min-width="220"
                        />
                        <el-table-column :label="$t('hrmViews.liveRecording.locatorInfo')" min-width="260">
                            <template #default="scope">{{
                                describeStepTarget(scope.row)
                            }}</template>
                        </el-table-column>
                        <el-table-column
                            :label="$t('hrmViews.liveRecording.inputParams')"
                            min-width="220"
                            show-overflow-tooltip
                        >
                            <template #default="scope">{{
                                summarizeStepParams(scope.row)
                            }}</template>
                        </el-table-column>
                        <el-table-column :label="$t('hrmViews.common.operate')" width="100" fixed="right">
                            <template #default="scope">
                                <el-button
                                    link
                                    type="danger"
                                    :icon="Delete"
                                    @click="
                                        handleDeleteLiveRecordingStep(
                                            scope.row,
                                        )
                                    "
                                >
                                    {{ $t('hrmViews.common.delete') }}
                                </el-button>
                            </template>
                        </el-table-column>
                    </el-table>
                </el-tab-pane>
                <el-tab-pane :label="$t('hrmViews.liveRecording.stepsJsonTab')" name="json">
                    <AceEditor
                        :content="recordingDetailText"
                        lang="json"
                        :read-only="true"
                        height="300px"
                    />
                </el-tab-pane>
            </el-tabs>
        </el-dialog>

        <el-dialog
            v-model="showRecordingDetailDialog"
            :title="recordingDetailTitle"
            width="90%"
            destroy-on-close
            append-to-body
            :close-on-click-modal="false"
            :close-on-press-escape="false"
            @close="stopRecordingDetailPoll"
        >
            <template v-if="recordingDetail">
                <el-descriptions :column="4" border class="mb16">
                    <el-descriptions-item :label="$t('hrmViews.liveRecording.recordingId')">{{
                        recordingDetail.recordingId
                    }}</el-descriptions-item>
                    <el-descriptions-item :label="$t('hrmViews.liveRecording.recordingName')">{{
                        recordingDetail.sessionName || "-"
                    }}</el-descriptions-item>
                    <el-descriptions-item :label="$t('hrmViews.liveRecording.belongCase')">{{
                        getCaseName(recordingDetail.webCaseId) ||
                        recordingDetail.webCaseId ||
                        $t('hrmViews.liveRecording.standalone')
                    }}</el-descriptions-item>
                    <el-descriptions-item :label="$t('hrmViews.common.status')">
                        <el-tag
                            :type="
                                getRecordingStatusMeta(recordingDetail.status)
                                    .type
                            "
                            >{{
                                getRecordingStatusMeta(recordingDetail.status)
                                    .label
                            }}</el-tag
                        >
                    </el-descriptions-item>
                    <el-descriptions-item label="Agent">{{
                        recordingDetail.agentCode || "-"
                    }}</el-descriptions-item>
                    <el-descriptions-item :label="$t('hrmViews.webcase.browser')">{{
                        recordingDetail.browserName || "-"
                    }}</el-descriptions-item>
                    <el-descriptions-item :label="$t('hrmViews.liveRecording.startTime')">{{
                        formatTime(recordingDetail.startedAt)
                    }}</el-descriptions-item>
                    <el-descriptions-item :label="$t('hrmViews.liveRecording.endTime')">{{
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
                    <el-button @click="refreshRecordingDetail"
                        >{{ $t('hrmViews.liveRecording.refreshDetail') }}</el-button
                    >
                    <el-button
                        v-if="canStopRecording(recordingDetail)"
                        type="warning"
                        icon="VideoPause"
                        @click="handleStopRecording(recordingDetail)"
                        v-hasPermi="['hrm:webCase:record']"
                    >
                        {{ $t('hrmViews.liveRecording.stop') }}
                    </el-button>
                    <el-button
                        v-if="canCancelPreparedRecording(recordingDetail)"
                        type="warning"
                        plain
                        icon="CircleClose"
                        @click="handleCancelPreparedRecording(recordingDetail)"
                        v-hasPermi="['hrm:webCase:record']"
                    >
                        {{ $t('hrmViews.liveRecording.cancelPrepare') }}
                    </el-button>
                    <el-button
                        type="danger"
                        plain
                        icon="Delete"
                        @click="handleDeleteRecordingRecords(recordingDetail)"
                        v-hasPermi="['hrm:webCase:remove']"
                        >{{ $t('hrmViews.liveRecording.deleteRecords') }}</el-button
                    >
                    <el-button
                        type="success"
                        icon="VideoPlay"
                        :disabled="
                            !canUseRecordingResult(recordingDetail.status)
                        "
                        @click="openReplayDialog(recordingDetail)"
                        v-hasPermi="['hrm:webCase:run']"
                        >{{ $t('hrmViews.liveRecording.replay') }}</el-button
                    >
                    <el-button
                        type="success"
                        plain
                        icon="Plus"
                        :disabled="
                            !canUseRecordingResult(recordingDetail.status)
                        "
                        @click="
                            openRecordingActionDialog('create', recordingDetail)
                        "
                        v-hasPermi="['hrm:webCase:add']"
                        >{{ $t('hrmViews.liveRecording.saveAsCase') }}</el-button
                    >
                    <el-button
                        type="info"
                        plain
                        icon="DocumentAdd"
                        :disabled="
                            !canUseRecordingResult(recordingDetail.status)
                        "
                        @click="
                            openRecordingActionDialog('append', recordingDetail)
                        "
                        v-hasPermi="['hrm:webCase:edit']"
                        >{{ $t('hrmViews.liveRecording.appendToCase') }}</el-button
                    >
                    <el-button
                        type="danger"
                        plain
                        icon="EditPen"
                        :disabled="
                            !canUseRecordingResult(recordingDetail.status)
                        "
                        @click="
                            openRecordingActionDialog(
                                'replace',
                                recordingDetail,
                            )
                        "
                        v-hasPermi="['hrm:webCase:edit']"
                        >{{ $t('hrmViews.liveRecording.replaceCase') }}</el-button
                    >
                </div>

                <el-tabs v-model="recordingDetailTab">
                    <el-tab-pane :label="$t('hrmViews.liveRecording.stepsPreviewTab')" name="steps">
                        <el-table
                            :data="recordingPreviewSteps"
                            border
                            max-height="380px"
                        >
                            <el-table-column
                                :label="$t('hrmViews.liveRecording.stepIndex')"
                                prop="stepIndex"
                                width="80"
                            />
                            <el-table-column :label="$t('hrmViews.liveRecording.action')" width="120">
                                <template #default="scope">{{
                                    getActionLabel(scope.row.actionType)
                                }}</template>
                            </el-table-column>
                            <el-table-column
                                :label="$t('hrmViews.liveRecording.stepName')"
                                prop="stepName"
                                min-width="220"
                            />
                            <el-table-column :label="$t('hrmViews.liveRecording.locatorInfo')" min-width="280">
                                <template #default="scope">{{
                                    describeStepTarget(scope.row)
                                }}</template>
                            </el-table-column>
                            <el-table-column
                                :label="$t('hrmViews.liveRecording.inputParams')"
                                min-width="220"
                                show-overflow-tooltip
                            >
                                <template #default="scope">{{
                                    summarizeStepParams(scope.row)
                                }}</template>
                            </el-table-column>
                        </el-table>
                    </el-tab-pane>
                    <el-tab-pane :label="$t('hrmViews.liveRecording.rawEventsTab')" name="events">
                        <el-table
                            :data="recordingEventRows"
                            border
                            max-height="380px"
                        >
                            <el-table-column
                                :label="$t('hrmViews.liveRecording.stepIndex')"
                                prop="eventIndex"
                                width="80"
                            />
                            <el-table-column
                                :label="$t('hrmViews.liveRecording.eventType')"
                                prop="eventType"
                                width="140"
                            />
                            <el-table-column :label="$t('hrmViews.liveRecording.action')" min-width="160">
                                <template #default="scope">{{
                                    scope.row.payload?.actionType || "-"
                                }}</template>
                            </el-table-column>
                            <el-table-column :label="$t('hrmViews.liveRecording.stepName')" min-width="220">
                                <template #default="scope">{{
                                    scope.row.payload?.stepName || "-"
                                }}</template>
                            </el-table-column>
                            <el-table-column :label="$t('hrmViews.liveRecording.elementText')" min-width="220">
                                <template #default="scope">{{
                                    scope.row.payload?.targetSnapshot
                                        ?.elementText || "-"
                                }}</template>
                            </el-table-column>
                        </el-table>
                    </el-tab-pane>
                    <el-tab-pane :label="$t('hrmViews.liveRecording.rawJsonTab')" name="json">
                        <AceEditor
                            :content="recordingDetailJsonText"
                            lang="json"
                            :read-only="true"
                            height="400px"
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
    showRecordingDialog,
    recordingDialogTitle,
    stopRecordingPoll,
    recordingForm,
    recordingLinkedCaseLabel,
    browserOptions,
    recordingAdvancedPanels,
    webCredentialBindingOptions,
    loading,
    startRecording,
    stopRecording,
    refreshRecording,
    openRecordingDetail,
    recordingResultReady,
    openRecordingActionDialog,
    recordingAssertionTipText,
    recordingLiveStatusText,
    recordingLiveStatusType,
    recordingLiveTab,
    liveRecordingSteps,
    handleDeleteLiveRecordingStep,
    getActionLabel,
    describeStepTarget,
    summarizeStepParams,
    recordingDetailText,
    showRecordingDetailDialog,
    recordingDetailTitle,
    stopRecordingDetailPoll,
    recordingDetail,
    getCaseName,
    getRecordingStatusMeta,
    formatTime,
    refreshRecordingDetail,
    canStopRecording,
    handleStopRecording,
    canCancelPreparedRecording,
    handleCancelPreparedRecording,
    handleDeleteRecordingRecords,
    canUseRecordingResult,
    openReplayDialog,
    recordingDetailTab,
    recordingPreviewSteps,
    recordingEventRows,
    recordingDetailJsonText,
} = props.context;
</script>

<style scoped lang="scss">
@import "../styles/dialogs.scss";
</style>
