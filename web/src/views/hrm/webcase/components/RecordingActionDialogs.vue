<template>
        <el-dialog
            v-model="showRecordingActionDialog"
            :title="recordingActionDialogTitle"
            width="80%"
            destroy-on-close
            append-to-body
            :close-on-click-modal="false"
            :close-on-press-escape="false"
        >
            <el-alert
                :title="recordingActionDialogTip"
                :type="recordingActionMode === 'replace' ? 'warning' : 'info'"
                :closable="false"
                show-icon
                class="mb16"
            />
            <el-form :model="recordingActionForm" label-width="110px">
                <template v-if="recordingActionMode === 'create'">
                    <el-row :gutter="16">
                        <el-col :span="12">
                            <el-form-item :label="$t('hrmViews.webcase.caseName')">
                                <el-input
                                    v-model="recordingActionForm.caseName"
                                    :placeholder="$t('hrmViews.recordingAction.caseNamePlaceholder')"
                                />
                            </el-form-item>
                        </el-col>
                        <el-col :span="12">
                            <el-form-item :label="$t('hrmViews.webcase.browser')">
                                <el-select
                                    v-model="recordingActionForm.browserName"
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
                        <el-col :span="12">
                            <el-form-item :label="$t('hrmViews.webcase.project')">
                                <el-select
                                    v-model="recordingActionForm.projectId"
                                    clearable
                                    filterable
                                    style="width: 100%"
                                >
                                    <el-option
                                        v-for="item in projectOptions"
                                        :key="item.projectId"
                                        :label="item.projectName"
                                        :value="item.projectId"
                                    />
                                </el-select>
                            </el-form-item>
                        </el-col>
                        <el-col :span="12">
                            <el-form-item :label="$t('hrmViews.webcase.module')">
                                <el-select
                                    v-model="recordingActionForm.moduleId"
                                    clearable
                                    filterable
                                    style="width: 100%"
                                >
                                    <el-option
                                        v-for="item in filteredRecordingActionModules"
                                        :key="item.moduleId"
                                        :label="item.moduleName"
                                        :value="item.moduleId"
                                    />
                                </el-select>
                            </el-form-item>
                        </el-col>
                        <el-col :span="24">
                            <el-form-item :label="$t('hrmViews.webcase.startUrl')">
                                <el-input
                                    v-model="recordingActionForm.startUrl"
                                    placeholder="https://example.com"
                                />
                            </el-form-item>
                        </el-col>
                        <el-col :span="12">
                            <el-form-item :label="$t('hrmViews.webcase.headless')">
                                <el-switch
                                    v-model="recordingActionForm.headless"
                                />
                            </el-form-item>
                        </el-col>
                        <el-col :span="24">
                            <el-form-item :label="$t('hrmViews.webcase.notes')">
                                <el-input
                                    v-model="recordingActionForm.notes"
                                    type="textarea"
                                    :rows="3"
                                />
                            </el-form-item>
                        </el-col>
                    </el-row>
                </template>
                <template v-else>
                    <el-form-item :label="$t('hrmViews.recordingAction.targetCase')">
                        <el-select
                            v-model="recordingActionForm.webCaseId"
                            clearable
                            filterable
                            remote
                            reserve-keyword
                            style="width: 100%"
                            :placeholder="$t('hrmViews.recordingAction.targetCasePlaceholder')"
                            :remote-method="searchCaseOptions"
                            :loading="caseSelectLoading"
                            @visible-change="handleCaseSelectVisibleChange"
                        >
                            <el-option
                                v-for="item in caseSelectOptions"
                                :key="item.webCaseId"
                                :label="`${item.caseName} [${item.webCaseId}]`"
                                :value="item.webCaseId"
                            />
                        </el-select>
                    </el-form-item>
                </template>
            </el-form>
            <template #footer>
                <el-button @click="showRecordingActionDialog = false">{{ $t('hrmViews.common.cancel') }}</el-button>
                <el-button
                    type="primary"
                    :loading="loading.recordingAction"
                    @click="submitRecordingAction"
                    >{{ recordingActionSubmitText }}</el-button
                >
            </template>
        </el-dialog>

        <el-dialog
            v-model="showReplayDialog"
            :title="$t('hrmViews.recordingAction.replayTitle')"
            width="80%"
            destroy-on-close
            append-to-body
            :close-on-click-modal="false"
            :close-on-press-escape="false"
        >
            <el-form :model="replayForm" label-width="120px">
                <el-form-item :label="$t('hrmViews.recordingAction.recordingSession')">
                    <el-input :model-value="selectedReplayLabel" readonly />
                </el-form-item>
                <el-form-item :label="$t('hrmViews.recordingAction.runAgent')">
                    <AgentSelect
                        v-model="replayForm.agentId"
                        value-type="agentId"
                        :placeholder="$t('hrmViews.recordingAction.agentPlaceholder')"
                    />
                </el-form-item>
                <el-form-item :label="$t('hrmViews.webcase.browser')">
                    <el-select
                        v-model="replayForm.browserName"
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
                <el-form-item :label="$t('hrmViews.webcase.headless')">
                    <el-switch v-model="replayForm.headless" />
                </el-form-item>
                <el-form-item :label="$t('hrmViews.recordingAction.closeBrowserOnFinish')">
                    <el-switch v-model="replayForm.closeBrowserOnFinish" />
                </el-form-item>
                <el-form-item :label="$t('hrmViews.recordingAction.immediateLocatorIndex')">
                    <el-switch
                        v-model="replayForm.immediateLocatorIndexMode"
                        inline-prompt
                        :active-text="$t('hrmViews.recordingAction.switchOn')"
                        :inactive-text="$t('hrmViews.recordingAction.switchLearn')"
                    />
                </el-form-item>
                <el-form-item :label="$t('hrmViews.recordingAction.credentialBinding')">
                    <el-select v-model="replayForm.credentialBindingId" clearable filterable style="width: 100%" :placeholder="$t('hrmViews.recordingAction.credentialPlaceholder')">
                        <el-option v-for="item in webCredentialBindingOptions" :key="item.bindingId" :label="`${item.bindingName} / ${item.credentialName}`" :value="item.bindingId" />
                    </el-select>
                </el-form-item>
                <el-row v-if="replayForm.credentialBindingId">
                    <el-col :span="12">
                        <el-form-item
                            :label="$t('hrmViews.recordingAction.localBrowserCache')"
                            v-hasPermi="['hrm:webCase:persistContext']"
                        >
                            <el-switch
                                v-model="replayForm.persistContextEnabled"
                            />
                        </el-form-item>
                    </el-col>
                </el-row>
            </el-form>
            <template #footer>
                <el-button @click="showReplayDialog = false">{{ $t('hrmViews.common.cancel') }}</el-button>
                <el-button
                    type="primary"
                    :loading="loading.replay"
                    @click="submitReplay"
                    >{{ $t('hrmViews.recordingAction.startReplay') }}</el-button
                >
            </template>
        </el-dialog>

        <el-dialog
            v-model="showReplayResultDialog"
            :title="replayResultTitle"
            width="80%"
            destroy-on-close
            append-to-body
            :close-on-click-modal="false"
            :close-on-press-escape="false"
        >
            <template v-if="replayResult">
                <el-alert
                    :title="
                        replayFailureMessage ||
                        (replayResult.status === 'passed'
                            ? $t('hrmViews.recordingAction.replaySuccess')
                            : $t('hrmViews.recordingAction.replayFailed'))
                    "
                    :type="
                        replayResult.status === 'passed' ? 'success' : 'error'
                    "
                    :closable="false"
                    show-icon
                    class="mb16"
                />
                <el-table
                    :data="replayStepResults"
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
                                :type="getStepStatusTagType(scope.row.status)"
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
                <AceEditor
                    :content="replayResultJsonText"
                    lang="json"
                    :read-only="true"
                    height="260px"
                />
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
    showRecordingActionDialog,
    recordingActionDialogTitle,
    recordingActionDialogTip,
    recordingActionMode,
    recordingActionForm,
    browserOptions,
    projectOptions,
    filteredRecordingActionModules,
    searchCaseOptions,
    caseSelectLoading,
    handleCaseSelectVisibleChange,
    caseSelectOptions,
    loading,
    submitRecordingAction,
    recordingActionSubmitText,
    showReplayDialog,
    replayForm,
    selectedReplayLabel,
    webCredentialBindingOptions,
    submitReplay,
    showReplayResultDialog,
    replayResultTitle,
    replayResult,
    replayFailureMessage,
    replayStepResults,
    getStepStatusTagType,
    formatDuration,
    getStepFailureReason,
    replayResultJsonText,
} = props.context;
</script>

<style scoped lang="scss">
@import "../styles/dialogs.scss";
</style>
