<template>
    <el-dialog v-model="visible" :title="$t('hrmViews.stageEditor.title', { version: version?.versionNo || '' })" width="980px" append-to-body>
        <el-alert
            v-if="version && version.status !== 'DRAFT'"
            :title="$t('hrmViews.stageEditor.onlyDraftEditable')"
            type="warning"
            :closable="false"
            class="mb8"
        />
        <el-alert
            :title="$t('hrmViews.stageEditor.stepRelationHint')"
            type="info"
            :closable="false"
            class="mb8"
        />
        <div v-for="(stage, index) in stages" :key="index" class="stage-card">
            <div class="stage-row">
                <el-input v-model="stage.stageKey" :placeholder="$t('hrmViews.stageEditor.stageKeyPlaceholder')" style="width: 140px" :disabled="!editable" />
                <el-input v-model="stage.stageName" :placeholder="$t('hrmViews.stageEditor.stageNamePlaceholder')" style="width: 160px" :disabled="!editable" />
                <el-select v-model="stage.mode" style="width: 150px" :disabled="!editable">
                    <el-option :label="$t('hrmViews.stageEditor.modeRead')" value="READ" />
                    <el-option :label="$t('hrmViews.stageEditor.modePrepareWrite')" value="PREPARE_WRITE" />
                    <el-option :label="$t('hrmViews.stageEditor.modeWrite')" value="WRITE" />
                    <el-option :label="$t('hrmViews.stageEditor.modeVerify')" value="VERIFY" />
                </el-select>
                <el-select
                    v-model="stage.systemKey"
                    style="width: 150px"
                    :disabled="!editable"
                    clearable
                    :placeholder="$t('hrmViews.stageEditor.targetSystemPlaceholder')"
                >
                    <el-option
                        v-for="item in systemOptions"
                        :key="item.systemKey"
                        :label="item.systemKey"
                        :value="item.systemKey"
                    />
                </el-select>
                <el-input
                    :model-value="stepIndexesText(stage)"
                    :placeholder="$t('hrmViews.stageEditor.compatIndexPlaceholder')"
                    style="width: 150px"
                    disabled
                />
                <el-button
                    link
                    icon="Top"
                    :disabled="!editable || index === 0"
                    @click="moveStage(index, -1)"
                />
                <el-button
                    link
                    icon="Bottom"
                    :disabled="!editable || index === stages.length - 1"
                    @click="moveStage(index, 1)"
                />
                <el-button
                    link
                    type="danger"
                    icon="Delete"
                    :disabled="!editable"
                    @click="removeStage(index)"
                />
            </div>
            <el-form label-width="110px" size="small" class="stage-policy-form">
                <el-form-item :label="$t('hrmViews.stageEditor.stageSteps')">
                    <el-select
                        v-model="stage.stepIds"
                        multiple
                        filterable
                        collapse-tags
                        collapse-tags-tooltip
                        style="width: 100%"
                        :placeholder="$t('hrmViews.stageEditor.selectStepsPlaceholder')"
                        :disabled="!editable"
                    >
                        <el-option
                            v-for="item in stepOptionsFor(stage)"
                            :key="item.value"
                            :label="item.label"
                            :value="item.value"
                            :disabled="item.disabled && !stage.stepIds.includes(item.value)"
                        />
                    </el-select>
                    <div v-if="stage.missingStepIds.length" class="step-selection-warning">
                        {{ $t('hrmViews.stageEditor.missingStepsWarning', { ids: stage.missingStepIds.join("、") }) }}
                    </div>
                </el-form-item>
                <el-form-item :label="$t('hrmViews.stageEditor.evidenceMode')">
                    <el-radio-group v-model="stage.evidencePolicy.mode" :disabled="!editable">
                        <el-radio-button label="NONE">{{ $t('hrmViews.stageEditor.evidenceNone') }}</el-radio-button>
                        <el-radio-button label="OPTIONAL">{{ $t('hrmViews.stageEditor.evidenceOptional') }}</el-radio-button>
                        <el-radio-button label="REQUIRED">{{ $t('hrmViews.stageEditor.evidenceRequired') }}</el-radio-button>
                        <el-radio-button label="BEFORE_AFTER">{{ $t('hrmViews.stageEditor.evidenceBeforeAfter') }}</el-radio-button>
                    </el-radio-group>
                </el-form-item>
                <el-row :gutter="12">
                    <el-col :span="12">
                        <el-form-item :label="$t('hrmViews.stageEditor.requiredTypes')">
                            <el-select
                                v-model="stage.evidencePolicy.requiredTypes"
                                multiple
                                :disabled="!editable"
                                collapse-tags
                                collapse-tags-tooltip
                                style="width: 100%"
                                :placeholder="$t('hrmViews.stageEditor.requiredTypesPlaceholder')"
                            >
                                <el-option :label="$t('hrmViews.stageEditor.evidenceTypeCheckpoint')" value="checkpoint_screenshot" />
                                <el-option :label="$t('hrmViews.stageEditor.evidenceTypeBefore')" value="before_screenshot" />
                                <el-option :label="$t('hrmViews.stageEditor.evidenceTypeAfter')" value="after_screenshot" />
                            </el-select>
                        </el-form-item>
                    </el-col>
                    <el-col :span="12">
                        <el-form-item :label="$t('hrmViews.stageEditor.evidenceKeys')">
                            <el-input
                                :model-value="stage.evidenceKeysText"
                                :placeholder="$t('hrmViews.stageEditor.evidenceKeysPlaceholder')"
                                :disabled="!editable"
                                @update:model-value="(value) => (stage.evidenceKeysText = value)"
                            />
                        </el-form-item>
                    </el-col>
                    <el-col :span="8">
                        <el-form-item :label="$t('hrmViews.stageEditor.completenessPolicy')">
                            <el-select v-model="stage.evidencePolicy.completenessPolicy" style="width: 100%" :disabled="!editable">
                                <el-option :label="$t('hrmViews.stageEditor.completenessWarn')" value="WARN" />
                                <el-option :label="$t('hrmViews.stageEditor.completenessBlockAcceptance')" value="BLOCK_ACCEPTANCE" />
                                <el-option :label="$t('hrmViews.stageEditor.completenessBlockRun')" value="BLOCK_RUN" />
                            </el-select>
                        </el-form-item>
                    </el-col>
                    <el-col :span="8">
                        <el-form-item :label="$t('hrmViews.stageEditor.retentionDays')">
                            <el-input-number v-model="stage.evidencePolicy.retentionDays" :min="1" :max="3650" controls-position="right" style="width: 100%" :disabled="!editable" />
                        </el-form-item>
                    </el-col>
                    <el-col :span="8">
                        <el-form-item :label="$t('hrmViews.stageEditor.maskProfileId')">
                            <el-input v-model="stage.evidencePolicy.maskProfileId" :placeholder="$t('hrmViews.stageEditor.optional')" :disabled="!editable" />
                        </el-form-item>
                    </el-col>
                </el-row>
            </el-form>
        </div>
        <div class="stage-actions">
            <el-button icon="Plus" @click="addStage" :disabled="!editable">{{ $t('hrmViews.stageEditor.addStage') }}</el-button>
            <el-button icon="VideoCamera" @click="appendDialogVisible = true" :disabled="!editable">{{ $t('hrmViews.stageEditor.appendFromRecording') }}</el-button>
        </div>
        <template #footer>
            <el-button @click="visible = false">{{ $t('hrmViews.common.cancel') }}</el-button>
            <el-button type="primary" :loading="saving" :disabled="!editable" @click="save">{{ $t('hrmViews.stageEditor.saveStages') }}</el-button>
        </template>

        <!-- 从录制追加：选一条录制会话追加为版本末尾的新阶段，立即生效无需再点保存切分 -->
        <el-dialog v-model="appendDialogVisible" :title="$t('hrmViews.stageEditor.appendDialogTitle')" width="640px" append-to-body>
            <el-alert
                :title="$t('hrmViews.stageEditor.appendHint')"
                type="info"
                :closable="false"
                class="mb8"
            />
            <el-form label-width="130px">
                <el-form-item :label="$t('hrmViews.stageEditor.recordingRecord')" required>
                    <el-select
                        v-model="appendForm.recordingId"
                        :placeholder="includeCaseRecordings ? $t('hrmViews.stageEditor.recordingPlaceholderWithCase') : $t('hrmViews.stageEditor.recordingPlaceholder')"
                        filterable
                        remote
                        :remote-method="searchRecordings"
                        :loading="recordingsLoading"
                        style="width: 100%"
                    >
                        <el-option
                            v-for="item in recordingOptions"
                            :key="item.recordingId"
                            :label="recordingLabel(item)"
                            :value="String(item.recordingId)"
                        >
                            <span>{{ recordingLabel(item) }}</span>
                            <span class="recording-status">{{ statusLabel(item.status) }}</span>
                        </el-option>
                    </el-select>
                </el-form-item>
                <el-form-item>
                    <el-checkbox v-model="includeCaseRecordings">{{ $t('hrmViews.stageEditor.includeCaseRecordings') }}</el-checkbox>
                </el-form-item>
                <el-form-item :label="$t('hrmViews.stageEditor.stageKeyLabel')" required>
                    <el-input v-model="appendForm.stageKey" :placeholder="$t('hrmViews.stageEditor.stageKeyAppendPlaceholder')" style="width: 240px" />
                </el-form-item>
                <el-form-item :label="$t('hrmViews.stageEditor.stageNameLabel')">
                    <el-input v-model="appendForm.stageName" :placeholder="$t('hrmViews.stageEditor.stageNameAppendPlaceholder')" style="width: 240px" />
                </el-form-item>
                <el-form-item :label="$t('hrmViews.stageEditor.stageModeLabel')">
                    <el-select v-model="appendForm.mode" style="width: 240px">
                        <el-option :label="$t('hrmViews.stageEditor.modeRead')" value="READ" />
                        <el-option :label="$t('hrmViews.stageEditor.modePrepareWriteAppend')" value="PREPARE_WRITE" />
                        <el-option :label="$t('hrmViews.stageEditor.modeWrite')" value="WRITE" />
                        <el-option :label="$t('hrmViews.stageEditor.modeVerifyAppend')" value="VERIFY" />
                    </el-select>
                </el-form-item>
                <el-form-item>
                    <template #label>
                        <span class="form-label-with-help">
                            {{ $t('hrmViews.stageEditor.variableMarks') }}
                            <PromptButton
                                :title="$t('hrmViews.stageEditor.variableMarksHelpTitle')"
                                width="460"
                                placement="top-start"
                                class="field-help"
                            >
                                <div v-html="$t('hrmViews.stageEditor.variableMarksHelp1')"></div>
                                <div v-html="$t('hrmViews.stageEditor.variableMarksHelp2')"></div>
                            </PromptButton>
                        </span>
                    </template>
                    <el-input
                        v-model="appendForm.variablesText"
                        type="textarea"
                        :rows="3"
                        :placeholder="$t('hrmViews.stageEditor.variablesPlaceholder')"
                    />
                </el-form-item>
                <el-form-item :label="$t('hrmViews.stageEditor.fileKeyMarks')">
                    <el-input
                        v-model="appendForm.fileKeysText"
                        type="textarea"
                        :rows="2"
                        :placeholder="$t('hrmViews.stageEditor.fileKeysPlaceholder')"
                    />
                </el-form-item>
            </el-form>
            <template #footer>
                <el-button @click="appendDialogVisible = false">{{ $t('hrmViews.common.cancel') }}</el-button>
                <el-button type="primary" :loading="appending" @click="appendRecording">{{ $t('hrmViews.stageEditor.append') }}</el-button>
            </template>
        </el-dialog>
    </el-dialog>
</template>

<script setup name="ConfigStageEditor">
import { ref, reactive, watch, computed } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { useI18n } from "vue-i18n";
import {
    listVersionStages,
    saveVersionStages,
    getCredentialMappings,
    appendRecordingStage,
    getVersion
} from "@/api/hrm/configuration_task";
import { listWebRecording } from "@/api/hrm/web_case.js";
import PromptButton from "@/components/PromptButton/index.vue";

const { t } = useI18n();

const props = defineProps({ modelValue: Boolean, version: Object });
const emit = defineEmits(["update:modelValue"]);

const visible = computed({
    get: () => props.modelValue,
    set: (value) => emit("update:modelValue", value)
});
const saving = ref(false);
const stages = ref([]);
// 删除阶段时勾选"同时删除阶段内步骤"的 stage_key 集合；
// 保存切分时这些阶段的步骤通过 removedStepIds 从版本步骤中移除。
const removeStepStageKeys = ref(new Set());
// 弹窗打开时的阶段步骤归属快照：判断被删阶段包含哪些步骤的依据。
const deletedStagesSnapshot = ref([]);
// 任务级系统凭证映射的 systemKey 清单：阶段"目标系统"下拉的选项来源。
const systemOptions = ref([]);

const editable = computed(() => props.version?.status === "DRAFT");

// 动作类型展示名映射：key 是动作标识（逻辑值，保留原样），value 走 i18n。
function actionLabelOf(actionType) {
    const labelKeys = {
        goto: "hrmViews.stageEditor.actionGoto",
        click: "hrmViews.stageEditor.actionClick",
        fill: "hrmViews.stageEditor.actionFill",
        select_option: "hrmViews.stageEditor.actionSelectOption",
        upload_file: "hrmViews.stageEditor.actionUploadFile",
        capture_screenshot: "hrmViews.stageEditor.actionCaptureScreenshot",
        wait: "hrmViews.stageEditor.actionWait",
        sleep: "hrmViews.stageEditor.actionWait",
        assert_page_contains: "hrmViews.stageEditor.actionAssertPage",
        assert_element: "hrmViews.stageEditor.actionAssertElement",
        press: "hrmViews.stageEditor.actionPress"
    };
    const key = labelKeys[actionType];
    return key ? t(key) : actionType;
}

const versionSteps = computed(() => (Array.isArray(props.version?.steps) ? props.version.steps : []));

const stepOptions = computed(() =>
    versionSteps.value
        .map((step, index) => {
            const value = stepIdOf(step);
            if (!value) return null;
            const actionType = String(step.actionType || step.action_type || "").trim();
            const actionLabel = actionLabelOf(actionType) || actionType || t("hrmViews.stageEditor.unknownAction");
            const stepName = String(step.stepName || step.step_name || "").trim() || t("hrmViews.stageEditor.unnamedStep");
            return {
                value,
                label: t("hrmViews.stageEditor.stepOptionLabel", { index: index + 1, action: actionLabel, name: stepName }),
                stepIndex: index,
                disabled: false
            };
        })
        .filter(Boolean)
);

function stepIdOf(step) {
    return String(step?.stepId ?? step?.step_id ?? "").trim();
}

function normalizeStringArray(value) {
    const values = Array.isArray(value) ? value : value ? [value] : [];
    return [...new Set(values.map((item) => String(item ?? "").trim()).filter(Boolean))];
}

function normalizeIndexArray(value) {
    const values = Array.isArray(value) ? value : value ? [value] : [];
    return [...new Set(values.map((item) => Number(item)).filter((item) => Number.isInteger(item) && item >= 0))];
}

function stepOptionsFor(stage) {
    const knownIds = new Set(stepOptions.value.map((item) => item.value));
    const missingIds = normalizeStringArray(stage.missingStepIds).filter((id) => !knownIds.has(id));
    return [
        ...stepOptions.value,
        ...missingIds.map((id) => ({
            value: id,
            label: t("hrmViews.stageEditor.missingStepLabel", { id }),
            disabled: true
        }))
    ];
}

function stepIndexesFor(stage) {
    const indexById = new Map(stepOptions.value.map((item) => [item.value, item.stepIndex]));
    return normalizeStringArray(stage.stepIds)
        .map((id) => indexById.get(id))
        .filter((index) => Number.isInteger(index));
}

function stepIndexesText(stage) {
    return stepIndexesFor(stage).join(",");
}

function normalizePolicy(policy = {}) {
    return {
        mode: policy.mode || "NONE",
        requiredTypes: Array.isArray(policy.requiredTypes || policy.required_types)
            ? [...(policy.requiredTypes || policy.required_types)]
            : [],
        requiredEvidenceKeys: Array.isArray(policy.requiredEvidenceKeys || policy.required_evidence_keys)
            ? [...(policy.requiredEvidenceKeys || policy.required_evidence_keys)]
            : [],
        completenessPolicy: policy.completenessPolicy || policy.completeness_policy || "WARN",
        retentionDays: Number(policy.retentionDays || policy.retention_days || 90),
        maskProfileId: policy.maskProfileId || policy.mask_profile_id || ""
    };
}

function stageFromResponse(item) {
    const policy = normalizePolicy(item.evidencePolicy || item.evidence_policy);
    const stepIndexes = normalizeIndexArray(item.stepIndexes || item.step_indexes);
    const responseStepIds = normalizeStringArray(item.stepIds || item.step_ids);
    const stepIds = responseStepIds.length
        ? responseStepIds
        : stepIndexes.map((index) => stepIdOf(versionSteps.value[index])).filter(Boolean);
    const knownIds = new Set(stepOptions.value.map((option) => option.value));
    const missingStepIds = stepIds.filter((id) => !knownIds.has(id));
    return {
        stageKey: item.stageKey || item.stage_key || "",
        systemKey: item.systemKey || item.system_key || "",
        stageName: item.stageName || item.stage_name || "",
        mode: item.mode || "READ",
        stepIds,
        missingStepIds,
        evidenceKeysText: policy.requiredEvidenceKeys.join(","),
        evidencePolicy: policy
    };
}

watch(
    () => [props.modelValue, props.version?.versionId],
    async ([opened]) => {
        if (!opened || !props.version) return;
        // 加载任务系统凭证映射清单，作为"目标系统"下拉选项。
        try {
            const mappingRes = await getCredentialMappings(props.version.taskId);
            systemOptions.value = mappingRes.data || [];
        } catch {
            systemOptions.value = [];
        }
        // 先刷新版本步骤快照：抽屉列表行的 steps 可能落后于库内 steps_json
        // （阶段重排/编辑器保存都会重排步骤序列），旧快照算出的 stepIndexes
        // 与库内 stepId 位置对不上，保存会报"stepIds 与 stepIndexes 不一致"。
        // 步骤下拉（stepOptions）与 stageFromResponse 都依赖 props.version.steps。
        await refreshVersionSteps();
        try {
            const res = await listVersionStages(props.version.versionId);
            stages.value = (res.data || []).map(stageFromResponse);
            // 快照加载时的阶段步骤归属：删除阶段"同时删除步骤"以本快照为准。
            deletedStagesSnapshot.value = stages.value.map((stage) => ({
                stageKey: stage.stageKey,
                stepIds: [...normalizeStringArray(stage.stepIds)]
            }));
        } catch (e) {
            stages.value = [];
            deletedStagesSnapshot.value = [];
        }
    },
    { immediate: true }
);

function addStage() {
    stages.value.push({
        stageKey: "",
        stageName: "",
        systemKey: "",
        mode: "READ",
        stepIds: [],
        missingStepIds: [],
        evidenceKeysText: "",
        evidencePolicy: normalizePolicy()
    });
}

// 上移/下移阶段：交换数组元素即可，保存时按当前数组顺序提交 stageOrder，
// 并带 reorderSteps=true 让后端同步重排步骤序列（阶段顺序 = 执行顺序）。
function moveStage(index, delta) {
    const target = index + delta;
    if (target < 0 || target >= stages.value.length) return;
    const list = stages.value;
    [list[index], list[target]] = [list[target], list[index]];
}

// 删除阶段：确认框可选"同时删除阶段内步骤"。默认仅解除归属（步骤保留为
// 未分组），勾选后保存切分时把这些步骤从版本步骤中一并移除。
async function removeStage(index) {
    const stage = stages.value[index];
    if (!stage) return;
    const stepCount = normalizeStringArray(stage.stepIds).length;
    const stageName = stage.stageName || stage.stageKey || t("hrmViews.stageEditor.stageOrdinal", { index: index + 1 });
    let removeSteps = false;
    try {
        await ElMessageBox.confirm(
            t("hrmViews.stageEditor.removeStageConfirm", { name: stageName, count: stepCount }),
            t("hrmViews.stageEditor.removeStageTitle"),
            {
                type: "warning",
                showCancelButton: true,
                distinguishCancelAndClose: true,
                confirmButtonText: t("hrmViews.stageEditor.onlyUnassign"),
                cancelButtonText: t("hrmViews.stageEditor.removeStepsToo"),
            }
        );
    } catch (action) {
        if (action === "cancel") {
            // 用户点"同时删除步骤"：标记该阶段，保存时把其步骤一并移除。
            removeSteps = true;
        } else {
            return; // 关闭弹窗放弃删除
        }
    }
    if (removeSteps) {
        removeStepStageKeys.value.add(stage.stageKey);
    } else {
        removeStepStageKeys.value.delete(stage.stageKey);
    }
    stages.value.splice(index, 1);
}

// ---------- 从录制追加阶段 ----------
const appendDialogVisible = ref(false);
const appending = ref(false);
const appendForm = reactive({ recordingId: "", stageKey: "", stageName: "", mode: "READ", variablesText: "", fileKeysText: "" });
const recordingOptions = ref([]);
const recordingsLoading = ref(false);

// 录制状态展示名映射：key 是状态枚举值（逻辑值，保留原样），value 走 i18n。
const RECORDING_STATUS_KEYS = { 1: "draft", 2: "running", 3: "done", 4: "failed", 5: "stopped" };

function statusLabel(status) {
    const key = RECORDING_STATUS_KEYS[status];
    return key ? t(`hrmViews.recordingStatus.${key}`) : t("hrmViews.stageEditor.unknownStatus", { status: status ?? "-" });
}

function recordingLabel(item) {
    const name = item.sessionName || t("hrmViews.stageEditor.recordingFallbackName", { id: item.recordingId });
    // 包含用例录制时在选项文本上标注来源，避免混选时误判
    const sourceTag = `${item.source || "web_case"}` === "config_task" ? "" : ` ${t("hrmViews.stageEditor.caseSourceTag")}`;
    return `${name} (#${item.recordingId})${sourceTag}`;
}

// 是否在录制下拉中包含用例录制：默认关闭（只看配置任务录制）。
const includeCaseRecordings = ref(false);

// 远程搜索录制记录：只回传已结束的会话（草稿/录制中没有可转换的完整步骤）。
// 来源收敛：默认只看配置任务录制，勾选"包含用例录制"后放开全部来源。
async function searchRecordings(keyword) {
    recordingsLoading.value = true;
    try {
        const res = await listWebRecording({
            sessionName: keyword || undefined,
            source: includeCaseRecordings.value ? undefined : "config_task",
            pageNum: 1,
            pageSize: 50,
            isPage: false
        });
        const rows = Array.isArray(res.data) ? res.data : res.rows || [];
        recordingOptions.value = rows.filter((row) => row.status !== 1 && row.status !== 2);
    } catch (e) {
        recordingOptions.value = [];
        ElMessage.error(e.message || t("hrmViews.stageEditor.recordingQueryFailed"));
    } finally {
        recordingsLoading.value = false;
    }
}

// 切换来源范围后重新搜索，已选项不在新范围内时保留值不强制清空（提交时后端仍会校验）。
watch(includeCaseRecordings, () => searchRecordings(""));

watch(appendDialogVisible, (opened) => {
    if (opened) searchRecordings("");
});

// 与 ConvertDialog 相同的标记 JSON 解析；失败提示并返回 null。
function parseMarks(text, label) {
    if (!text || !text.trim()) return {};
    try {
        const parsed = JSON.parse(text);
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
            ElMessage.warning(t("hrmViews.stageEditor.marksMustBeObject", { label }));
            return null;
        }
        return parsed;
    } catch {
        ElMessage.warning(t("hrmViews.stageEditor.marksMustBeValidJson", { label }));
        return null;
    }
}

async function appendRecording() {
    if (!props.version) return;
    if (!appendForm.recordingId) {
        ElMessage.warning(t("hrmViews.stageEditor.selectRecordingRequired"));
        return;
    }
    if (!appendForm.stageKey.trim()) {
        ElMessage.warning(t("hrmViews.stageEditor.stageKeyRequired"));
        return;
    }
    const markVariables = parseMarks(appendForm.variablesText, t("hrmViews.stageEditor.variableMarks"));
    if (markVariables === null) return;
    const uploadFileKeys = parseMarks(appendForm.fileKeysText, t("hrmViews.stageEditor.fileKeyMarks"));
    if (uploadFileKeys === null) return;
    appending.value = true;
    try {
        await appendRecordingStage(props.version.versionId, {
            recordingId: appendForm.recordingId,
            stageKey: appendForm.stageKey.trim(),
            stageName: appendForm.stageName.trim(),
            mode: appendForm.mode,
            markVariables,
            uploadFileKeys
        });
        ElMessage.success(t("hrmViews.stageEditor.appendSuccess"));
        appendDialogVisible.value = false;
        // 追加已直接落库（步骤+阶段一个事务），重新拉取阶段与版本详情保持本地状态一致。
        Object.assign(appendForm, { recordingId: "", stageKey: "", stageName: "", mode: "READ", variablesText: "", fileKeysText: "" });
        const [stageRes] = await Promise.all([
            listVersionStages(props.version.versionId),
            refreshVersionSteps()
        ]);
        stages.value = (stageRes.data || []).map(stageFromResponse);
    } catch (e) {
        ElMessage.error(e.message || t("hrmViews.stageEditor.appendFailed"));
    } finally {
        appending.value = false;
    }
}

// 追加会改变版本步骤列表，重新拉取版本详情并原位更新 props.version 的 steps，
// 保证步骤下拉与索引展示跟落库结果一致（不触发父组件整表刷新）。
async function refreshVersionSteps() {
    try {
        const res = await getVersion(props.version.versionId);
        if (props.version && res.data) {
            props.version.steps = Array.isArray(res.data.steps) ? res.data.steps : [];
        }
    } catch {
        // 步骤刷新失败不影响阶段列表刷新；下一次打开弹窗会拿到最新版本数据。
    }
}

function parseStrings(text) {
    return normalizeStringArray((text || "").split(","));
}

// 与后端发布校验（stage_service.validate_version_stages_for_publish）同口径的
// 证据预校验：阶段声明的证据模式必须能被阶段内显式 capture_screenshot 步骤满足，
// 提前在保存阶段时提示，避免拖到发布才失败。
function validateEvidencePolicy() {
    const screenshotTypesByStage = stages.value.map((stage) => {
        const types = new Set();
        normalizeStringArray(stage.stepIds).forEach((id) => {
            const step = versionSteps.value.find((item) => stepIdOf(item) === id);
            if (!step || String(step.actionType || step.action_type || "") !== "capture_screenshot") return;
            const params = step.params && typeof step.params === "object" ? step.params : {};
            types.add(String(params.evidenceType || params.evidence_type || "checkpoint_screenshot"));
        });
        return types;
    });
    for (let i = 0; i < stages.value.length; i += 1) {
        const stage = stages.value[i];
        const name = stage.stageName || stage.stageKey || t("hrmViews.stageEditor.stageOrdinal", { index: i + 1 });
        const mode = stage.evidencePolicy.mode;
        const types = screenshotTypesByStage[i];
        if (mode === "NONE" && stage.evidencePolicy.requiredTypes.length) {
            return t("hrmViews.stageEditor.evidenceNoneWithTypes", { name });
        }
        if (mode === "REQUIRED" && !types.size) {
            return t("hrmViews.stageEditor.evidenceRequiredMissing", { name });
        }
        if (mode === "BEFORE_AFTER" && !(types.has("before_screenshot") && types.has("after_screenshot"))) {
            return t("hrmViews.stageEditor.evidenceBeforeAfterMissing", { name });
        }
        const missingTypes = stage.evidencePolicy.requiredTypes.filter((item) => !types.has(item));
        if (missingTypes.length) {
            return t("hrmViews.stageEditor.evidenceTypesMissing", { name, types: missingTypes.join("、") });
        }
    }
    return "";
}

async function save() {
    if (!props.version) return;
    const evidenceError = validateEvidencePolicy();
    if (evidenceError) {
        ElMessage.warning(evidenceError);
        return;
    }
    const indexById = new Map(stepOptions.value.map((item) => [item.value, item.stepIndex]));
    const invalidStepIds = new Set();
    const emptyStageIndex = stages.value.findIndex((stage) => {
        const stepIds = normalizeStringArray(stage.stepIds);
        stepIds.forEach((id) => {
            if (!indexById.has(id)) invalidStepIds.add(id);
        });
        return stepIds.length === 0;
    });
    if (invalidStepIds.size) {
        ElMessage.warning(t("hrmViews.stageEditor.invalidStepIds", { ids: [...invalidStepIds].join("、") }));
        return;
    }
    if (emptyStageIndex >= 0) {
        ElMessage.warning(t("hrmViews.stageEditor.emptyStage", { index: emptyStageIndex + 1 }));
        return;
    }
    // stepIndexes 不再由前端提交：后端按 stepIds 在剔除被删步骤后的列表上
    // 自动推导索引（stepIds 为空才回退用索引）。前端自己算索引需要复刻后端
    // "先删后算"的口径，历史上已多次错位报"stepIds 与 stepIndexes 不一致"，
    // 直接不传让后端单源推导。
    const payload = stages.value.map((stage) => {
        const stepIds = normalizeStringArray(stage.stepIds);
        return {
            stageKey: stage.stageKey,
            stageName: stage.stageName,
            systemKey: (stage.systemKey || "").trim(),
            mode: stage.mode,
            stepIds,
            evidencePolicy: {
                ...stage.evidencePolicy,
                requiredEvidenceKeys: parseStrings(stage.evidenceKeysText)
            },
            removedStepIds: []
        };
    });
    // "删除阶段时同时删除步骤"：收集被删除阶段标记的步骤 ID；
    // 排除仍被现存阶段引用的步骤（同一步骤被挪到别的阶段时不误删）。
    const referencedIds = new Set(payload.flatMap((stage) => stage.stepIds));
    const removedStepIds = [];
    removeStepStageKeys.value.forEach((stageKey) => {
        const removedStage = deletedStagesSnapshot.value.find((item) => item.stageKey === stageKey);
        (removedStage?.stepIds || []).forEach((id) => {
            if (!referencedIds.has(id) && !removedStepIds.includes(id)) {
                removedStepIds.push(id);
            }
        });
    });
    if (removedStepIds.length) {
        payload.forEach((stage) => {
            stage.removedStepIds = [...removedStepIds];
        });
        // 索引一致性由后端按 stepIds 单源推导（见上方 payload 构造），
        // 这里不再调整 stepIndexes。
    }
    saving.value = true;
    try {
        await saveVersionStages(props.version.versionId, payload);
        ElMessage.success(t("hrmViews.stageEditor.saveSuccess"));
        removeStepStageKeys.value = new Set();
        deletedStagesSnapshot.value = [];
        // 后端保存时已按阶段顺序重排 steps_json，同步刷新本地的步骤快照，
        // 保证列表行与后续编辑器打开时拿到重排后的顺序。
        await refreshVersionSteps();
        visible.value = false;
    } catch (e) {
        ElMessage.error(e.message || t("hrmViews.common.saveFailed"));
    } finally {
        saving.value = false;
    }
}
</script>

<style lang="scss" scoped>
.stage-card {
    padding: 10px;
    margin-bottom: 12px;
    border: 1px solid var(--el-border-color-light);
    border-radius: 4px;
}
.stage-actions {
    display: flex;
    gap: 8px;
}
.stage-row {
    display: flex;
    gap: 8px;
    align-items: center;
    margin-bottom: 8px;
}
.stage-policy-form {
    margin-top: 8px;
}
.step-selection-warning {
    margin-top: 6px;
    color: var(--el-color-warning);
    line-height: 1.5;
    font-size: 12px;
}
.form-label-with-help {
    display: inline-flex;
    align-items: center;
    gap: 4px;
}
.field-help {
    vertical-align: middle;
}
.recording-status {
    float: right;
    color: var(--el-text-color-secondary);
    font-size: 12px;
}
.mb8 {
    margin-bottom: 8px;
}
</style>
