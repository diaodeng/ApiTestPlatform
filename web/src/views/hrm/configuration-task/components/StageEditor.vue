<template>
    <el-dialog v-model="visible" :title="`阶段切分 v${version?.versionNo || ''}`" width="980px" append-to-body>
        <el-alert
            v-if="version && version.status !== 'DRAFT'"
            title="仅草稿版本可修改阶段切分"
            type="warning"
            :closable="false"
            class="mb8"
        />
        <el-alert
            title="阶段优先按稳定 stepId 关联；步骤索引仅用于兼容旧版本。保存前请确认每个步骤只属于一个阶段。"
            type="info"
            :closable="false"
            class="mb8"
        />
        <div v-for="(stage, index) in stages" :key="index" class="stage-card">
            <div class="stage-row">
                <el-input v-model="stage.stageKey" placeholder="阶段标识" style="width: 140px" :disabled="!editable" />
                <el-input v-model="stage.stageName" placeholder="阶段名称" style="width: 160px" :disabled="!editable" />
                <el-select v-model="stage.mode" style="width: 150px" :disabled="!editable">
                    <el-option label="READ（查询）" value="READ" />
                    <el-option label="PREPARE_WRITE（填写）" value="PREPARE_WRITE" />
                    <el-option label="WRITE（写入，需审批）" value="WRITE" />
                    <el-option label="VERIFY（验证）" value="VERIFY" />
                </el-select>
                <el-select
                    v-model="stage.systemKey"
                    style="width: 150px"
                    :disabled="!editable"
                    clearable
                    placeholder="目标系统"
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
                    placeholder="自动生成兼容索引"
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
                <el-form-item label="阶段步骤">
                    <el-select
                        v-model="stage.stepIds"
                        multiple
                        filterable
                        collapse-tags
                        collapse-tags-tooltip
                        style="width: 100%"
                        placeholder="请选择该阶段包含的步骤"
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
                        已保存但当前版本不存在：{{ stage.missingStepIds.join("、") }}。请删除异常项或恢复对应步骤后再保存。
                    </div>
                </el-form-item>
                <el-form-item label="证据模式">
                    <el-radio-group v-model="stage.evidencePolicy.mode" :disabled="!editable">
                        <el-radio-button label="NONE">不要求</el-radio-button>
                        <el-radio-button label="OPTIONAL">可选</el-radio-button>
                        <el-radio-button label="REQUIRED">必需</el-radio-button>
                        <el-radio-button label="BEFORE_AFTER">前后对照</el-radio-button>
                    </el-radio-group>
                </el-form-item>
                <el-row :gutter="12">
                    <el-col :span="12">
                        <el-form-item label="必需类型">
                            <el-select
                                v-model="stage.evidencePolicy.requiredTypes"
                                multiple
                                :disabled="!editable"
                                collapse-tags
                                collapse-tags-tooltip
                                style="width: 100%"
                                placeholder="选择必需的截图类型"
                            >
                                <el-option label="检查点截图" value="checkpoint_screenshot" />
                                <el-option label="修改前截图" value="before_screenshot" />
                                <el-option label="修改后截图" value="after_screenshot" />
                            </el-select>
                        </el-form-item>
                    </el-col>
                    <el-col :span="12">
                        <el-form-item label="必需证据键">
                            <el-input
                                :model-value="stage.evidenceKeysText"
                                placeholder="多个证据键用逗号分隔"
                                :disabled="!editable"
                                @update:model-value="(value) => (stage.evidenceKeysText = value)"
                            />
                        </el-form-item>
                    </el-col>
                    <el-col :span="8">
                        <el-form-item label="完整性处理">
                            <el-select v-model="stage.evidencePolicy.completenessPolicy" style="width: 100%" :disabled="!editable">
                                <el-option label="仅提示（WARN）" value="WARN" />
                                <el-option label="阻断验收" value="BLOCK_ACCEPTANCE" />
                                <el-option label="阻断运行" value="BLOCK_RUN" />
                            </el-select>
                        </el-form-item>
                    </el-col>
                    <el-col :span="8">
                        <el-form-item label="保留天数">
                            <el-input-number v-model="stage.evidencePolicy.retentionDays" :min="1" :max="3650" controls-position="right" style="width: 100%" :disabled="!editable" />
                        </el-form-item>
                    </el-col>
                    <el-col :span="8">
                        <el-form-item label="遮罩策略ID">
                            <el-input v-model="stage.evidencePolicy.maskProfileId" placeholder="可选" :disabled="!editable" />
                        </el-form-item>
                    </el-col>
                </el-row>
            </el-form>
        </div>
        <div class="stage-actions">
            <el-button icon="Plus" @click="addStage" :disabled="!editable">添加阶段</el-button>
            <el-button icon="VideoCamera" @click="appendDialogVisible = true" :disabled="!editable">从录制追加</el-button>
        </div>
        <template #footer>
            <el-button @click="visible = false">取消</el-button>
            <el-button type="primary" :loading="saving" :disabled="!editable" @click="save">保存切分</el-button>
        </template>

        <!-- 从录制追加：选一条录制会话追加为版本末尾的新阶段，立即生效无需再点保存切分 -->
        <el-dialog v-model="appendDialogVisible" title="从录制追加阶段" width="640px" append-to-body>
            <el-alert
                title="追加会把所选录制的步骤拼接到版本步骤末尾，并立即生成一个新阶段（顺序在最后）；追加成功后无需再点“保存切分”。"
                type="info"
                :closable="false"
                class="mb8"
            />
            <el-form label-width="130px">
                <el-form-item label="录制记录" required>
                    <el-select
                        v-model="appendForm.recordingId"
                        :placeholder="includeCaseRecordings ? '输入名称搜索或下拉选择录制记录（含用例录制）' : '输入名称搜索或下拉选择配置录制'"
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
                    <el-checkbox v-model="includeCaseRecordings">包含用例录制</el-checkbox>
                </el-form-item>
                <el-form-item label="阶段标识" required>
                    <el-input v-model="appendForm.stageKey" placeholder="版本内唯一，如 logout" style="width: 240px" />
                </el-form-item>
                <el-form-item label="阶段名称">
                    <el-input v-model="appendForm.stageName" placeholder="可选，默认用阶段标识" style="width: 240px" />
                </el-form-item>
                <el-form-item label="阶段模式">
                    <el-select v-model="appendForm.mode" style="width: 240px">
                        <el-option label="READ（查询）" value="READ" />
                        <el-option label="PREPARE_WRITE（写前准备）" value="PREPARE_WRITE" />
                        <el-option label="WRITE（写入，需审批）" value="WRITE" />
                        <el-option label="VERIFY（校验）" value="VERIFY" />
                    </el-select>
                </el-form-item>
                <el-form-item>
                    <template #label>
                        <span class="form-label-with-help">
                            变量标记
                            <PromptButton
                                title="变量标记怎么填写"
                                width="460"
                                placement="top-start"
                                class="field-help"
                            >
                                <div>格式为“本段步骤数组索引 → 变量名”，索引从 0 开始：第 1 步写 <code>0</code>。</div>
                                <div>例如 <code>{"0": "store.id"}</code> 会把第 1 步的 <code>fill</code> 或 <code>select_option</code> 输入值替换为 <code>${store.id}</code> 占位符。</div>
                            </PromptButton>
                        </span>
                    </template>
                    <el-input
                        v-model="appendForm.variablesText"
                        type="textarea"
                        :rows="3"
                        placeholder='段内变量标记，如 {"0": "store.id"}（索引从 0 开始，只作用于本次追加的步骤）'
                    />
                </el-form-item>
                <el-form-item label="上传fileKey标记">
                    <el-input
                        v-model="appendForm.fileKeysText"
                        type="textarea"
                        :rows="2"
                        placeholder='段内 fileKey 标记，如 {"3": "price_tag"}（只作用于本次追加的上传步骤）'
                    />
                </el-form-item>
            </el-form>
            <template #footer>
                <el-button @click="appendDialogVisible = false">取消</el-button>
                <el-button type="primary" :loading="appending" @click="appendRecording">追加</el-button>
            </template>
        </el-dialog>
    </el-dialog>
</template>

<script setup name="ConfigStageEditor">
import { ref, reactive, watch, computed } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import {
    listVersionStages,
    saveVersionStages,
    getCredentialMappings,
    appendRecordingStage,
    getVersion
} from "@/api/hrm/configuration_task";
import { listWebRecording } from "@/api/hrm/web_case.js";
import PromptButton from "@/components/PromptButton/index.vue";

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

const ACTION_LABELS = {
    goto: "打开页面",
    click: "点击",
    fill: "填写",
    select_option: "下拉选择",
    upload_file: "上传文件",
    capture_screenshot: "截图",
    wait: "等待",
    sleep: "等待",
    assert_page_contains: "页面断言",
    assert_element: "元素断言",
    press: "按键"
};

const versionSteps = computed(() => (Array.isArray(props.version?.steps) ? props.version.steps : []));

const stepOptions = computed(() =>
    versionSteps.value
        .map((step, index) => {
            const value = stepIdOf(step);
            if (!value) return null;
            const actionType = String(step.actionType || step.action_type || "").trim();
            const actionLabel = ACTION_LABELS[actionType] || actionType || "未知动作";
            const stepName = String(step.stepName || step.step_name || "").trim() || "未命名步骤";
            return {
                value,
                label: `第${index + 1}步 · ${actionLabel} · ${stepName}`,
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
            label: `已保存但当前版本不存在：${id}`,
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
    const stageName = stage.stageName || stage.stageKey || `第${index + 1}个阶段`;
    let removeSteps = false;
    try {
        await ElMessageBox.confirm(
            `确定删除阶段「${stageName}」？默认仅解除步骤归属（${stepCount} 个步骤保留为未分组）。`,
            "删除阶段",
            {
                type: "warning",
                showCancelButton: true,
                distinguishCancelAndClose: true,
                confirmButtonText: "仅解除归属",
                cancelButtonText: "同时删除步骤",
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

// 录制状态枚举：与 Web 用例录制页一致（1 草稿 / 2 录制中 / 3 已完成 / 4 失败 / 5 已停止）。
const RECORDING_STATUS = { 1: "草稿", 2: "录制中", 3: "已完成", 4: "失败", 5: "已停止" };

function statusLabel(status) {
    return RECORDING_STATUS[status] || `状态${status ?? "-"}`;
}

function recordingLabel(item) {
    const name = item.sessionName || `录制记录 ${item.recordingId}`;
    // 包含用例录制时在选项文本上标注来源，避免混选时误判
    const sourceTag = `${item.source || "web_case"}` === "config_task" ? "" : " [用例]";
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
        ElMessage.error(e.message || "录制记录查询失败");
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
            ElMessage.warning(`${label}必须是 JSON 对象`);
            return null;
        }
        return parsed;
    } catch {
        ElMessage.warning(`${label}必须是合法 JSON 对象`);
        return null;
    }
}

async function appendRecording() {
    if (!props.version) return;
    if (!appendForm.recordingId) {
        ElMessage.warning("请选择录制记录");
        return;
    }
    if (!appendForm.stageKey.trim()) {
        ElMessage.warning("请填写阶段标识");
        return;
    }
    const markVariables = parseMarks(appendForm.variablesText, "变量标记");
    if (markVariables === null) return;
    const uploadFileKeys = parseMarks(appendForm.fileKeysText, "fileKey 标记");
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
        ElMessage.success("录制已追加为新阶段");
        appendDialogVisible.value = false;
        // 追加已直接落库（步骤+阶段一个事务），重新拉取阶段与版本详情保持本地状态一致。
        Object.assign(appendForm, { recordingId: "", stageKey: "", stageName: "", mode: "READ", variablesText: "", fileKeysText: "" });
        const [stageRes] = await Promise.all([
            listVersionStages(props.version.versionId),
            refreshVersionSteps()
        ]);
        stages.value = (stageRes.data || []).map(stageFromResponse);
    } catch (e) {
        ElMessage.error(e.message || "追加失败");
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
        const name = stage.stageName || stage.stageKey || `第${i + 1}个阶段`;
        const mode = stage.evidencePolicy.mode;
        const types = screenshotTypesByStage[i];
        if (mode === "NONE" && stage.evidencePolicy.requiredTypes.length) {
            return `阶段「${name}」证据模式为“不要求”，不能声明必需类型，请清空必需类型或调整模式`;
        }
        if (mode === "REQUIRED" && !types.size) {
            return `阶段「${name}」要求证据，请在该阶段包含的步骤中添加“截图 / 采集证据”步骤`;
        }
        if (mode === "BEFORE_AFTER" && !(types.has("before_screenshot") && types.has("after_screenshot"))) {
            return `阶段「${name}」为前后对照模式，必须同时包含修改前（before_screenshot）和修改后（after_screenshot）两类截图步骤`;
        }
        const missingTypes = stage.evidencePolicy.requiredTypes.filter((item) => !types.has(item));
        if (missingTypes.length) {
            return `阶段「${name}」缺少证据类型：${missingTypes.join("、")}`;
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
        ElMessage.warning(`阶段包含当前版本不存在的步骤：${[...invalidStepIds].join("、")}`);
        return;
    }
    if (emptyStageIndex >= 0) {
        ElMessage.warning(`第${emptyStageIndex + 1}个阶段至少选择一个步骤`);
        return;
    }
    const payload = stages.value.map((stage) => {
        const stepIds = normalizeStringArray(stage.stepIds);
        const stepIndexes = stepIds.map((id) => indexById.get(id));
        return {
            stageKey: stage.stageKey,
            stageName: stage.stageName,
            systemKey: (stage.systemKey || "").trim(),
            mode: stage.mode,
            stepIndexes,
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
        // 后端保存时先把被删步骤从版本步骤列表剔除，再按"剔除后的列表"校验
        // stepIds 与 stepIndexes 映射一致——前端索引必须按同一口径计算：
        // 从完整列表索引中扣掉排在自己之前的被删步骤数，否则被删步骤之后的
        // 步骤索引全部错位，保存报"stepIds 与 stepIndexes 不一致"。
        const removedSet = new Set(removedStepIds);
        payload.forEach((stage) => {
            stage.stepIndexes = stage.stepIds
                .map((id) => indexById.get(id))
                .filter((index) => Number.isInteger(index))
                .map((fullIndex) => {
                    let adjusted = fullIndex;
                    for (const removedId of removedStepIds) {
                        const removedIndex = indexById.get(removedId);
                        if (Number.isInteger(removedIndex) && removedIndex < fullIndex) {
                            adjusted -= 1;
                        }
                    }
                    return adjusted;
                });
        });
    }
    saving.value = true;
    try {
        await saveVersionStages(props.version.versionId, payload);
        ElMessage.success("阶段切分已保存");
        removeStepStageKeys.value = new Set();
        deletedStagesSnapshot.value = [];
        // 后端保存时已按阶段顺序重排 steps_json，同步刷新本地的步骤快照，
        // 保证列表行与后续编辑器打开时拿到重排后的顺序。
        await refreshVersionSteps();
        visible.value = false;
    } catch (e) {
        ElMessage.error(e.message || "保存失败");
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
