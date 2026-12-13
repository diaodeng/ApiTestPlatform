<template>
    <el-dialog v-model="visible" :title="$t('hrmViews.convert.title')" width="720px" append-to-body>
        <el-form label-width="130px">
            <el-form-item :label="$t('hrmViews.convert.targetTask')">
                <span>{{ task?.taskName }}</span>
            </el-form-item>
            <el-form-item :label="$t('hrmViews.convert.recordingMode')">
                <el-radio-group v-model="segmentedMode">
                    <el-radio-button value="single">{{ $t('hrmViews.convert.singleMode') }}</el-radio-button>
                    <el-radio-button value="segmented">{{ $t('hrmViews.convert.segmentedMode') }}</el-radio-button>
                </el-radio-group>
                <PromptButton
                    :title="$t('hrmViews.convert.modeHelpTitle')"
                    width="480"
                    placement="top-start"
                    class="mode-help"
                >
                    <div v-html="$t('hrmViews.convert.singleModeHelp')"></div>
                    <div v-html="$t('hrmViews.convert.segmentedModeHelp')"></div>
                    <div>{{ $t('hrmViews.convert.replayOrderHelp') }}</div>
                </PromptButton>
            </el-form-item>

            <!-- 单段形态：与原逻辑一致 -->
            <template v-if="segmentedMode === 'single'">
                <el-form-item :label="$t('hrmViews.convert.recordingRecord')" required>
                    <el-select
                        v-model="form.recordingId"
                        :placeholder="includeCaseRecordings ? $t('hrmViews.convert.recordingPlaceholderWithCase') : $t('hrmViews.convert.recordingPlaceholder')"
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
                    <el-checkbox v-model="includeCaseRecordings">{{ $t('hrmViews.convert.includeCaseRecordings') }}</el-checkbox>
                </el-form-item>
                <el-form-item>
                    <template #label>
                        <span class="form-label-with-help">
                            {{ $t('hrmViews.convert.variablesMark') }}
                            <PromptButton
                                :title="$t('hrmViews.convert.variablesMarkHelpTitle')"
                                width="460"
                                placement="top-start"
                                class="field-help"
                            >
                                <div>{{ $t('hrmViews.convert.variablesMarkHelp1') }}</div>
                                <div>{{ $t('hrmViews.convert.variablesMarkHelp2') }}</div>
                                <div>{{ $t('hrmViews.convert.variablesMarkHelp3') }}</div>
                            </PromptButton>
                        </span>
                    </template>
                    <el-input
                        v-model="variablesText"
                        type="textarea"
                        :rows="4"
                        :placeholder="$t('hrmViews.convert.variablesPlaceholder')"
                    />
                </el-form-item>
                <el-form-item>
                    <template #label>
                        <span class="form-label-with-help">
                            {{ $t('hrmViews.convert.fileKeysMark') }}
                            <PromptButton
                                :title="$t('hrmViews.convert.fileKeysMarkHelpTitle')"
                                width="460"
                                placement="top-start"
                                class="field-help"
                            >
                                <div>{{ $t('hrmViews.convert.fileKeysMarkHelp1') }}</div>
                                <div>{{ $t('hrmViews.convert.fileKeysMarkHelp2') }}</div>
                                <div>{{ $t('hrmViews.convert.fileKeysMarkHelp3') }}</div>
                            </PromptButton>
                        </span>
                    </template>
                    <el-input
                        v-model="fileKeysText"
                        type="textarea"
                        :rows="3"
                        :placeholder="$t('hrmViews.convert.fileKeysPlaceholder')"
                    />
                </el-form-item>
            </template>

            <!-- 分段形态：按顺序维护多个录制段，每段一个阶段 -->
            <template v-else>
                <el-form-item>
                    <template #label>
                        <span class="form-label-with-help">
                            {{ $t('hrmViews.convert.recordingSegments') }}
                            <PromptButton
                                :title="$t('hrmViews.convert.segmentsHelpTitle')"
                                width="500"
                                placement="top-start"
                                class="field-help"
                            >
                                <div>{{ $t('hrmViews.convert.segmentsHelp1') }}</div>
                                <div>{{ $t('hrmViews.convert.segmentsHelp2') }}</div>
                                <div>{{ $t('hrmViews.convert.segmentsHelp3') }}</div>
                            </PromptButton>
                        </span>
                    </template>
                </el-form-item>
                <div v-for="(segment, index) in segments" :key="index" class="segment-card">
                    <div class="segment-row">
                        <span class="segment-order">{{ index + 1 }}</span>
                        <el-select
                            v-model="segment.recordingId"
                            :placeholder="$t('hrmViews.convert.selectRecording')"
                            filterable
                            remote
                            :remote-method="searchRecordings"
                            :loading="recordingsLoading"
                            style="width: 220px"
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
                        <el-input v-model="segment.stageKey" :placeholder="$t('hrmViews.convert.stageKeyPlaceholder')" style="width: 150px" />
                        <el-input v-model="segment.stageName" :placeholder="$t('hrmViews.convert.stageNamePlaceholder')" style="width: 150px" />
                        <el-select v-model="segment.mode" style="width: 140px">
                            <el-option label="READ（{{ $t('hrmViews.convert.modeRead') }}）" value="READ" />
                            <el-option label="PREPARE_WRITE（{{ $t('hrmViews.convert.modePrepareWrite') }}）" value="PREPARE_WRITE" />
                            <el-option label="WRITE（{{ $t('hrmViews.convert.modeWrite') }}）" value="WRITE" />
                            <el-option label="VERIFY（{{ $t('hrmViews.convert.modeVerify') }}）" value="VERIFY" />
                        </el-select>
                        <el-button
                            link
                            type="danger"
                            icon="Delete"
                            :disabled="segments.length <= 1"
                            @click="segments.splice(index, 1)"
                        />
                        <el-button
                            link
                            icon="Top"
                            :disabled="index === 0"
                            @click="moveSegment(index, -1)"
                        />
                        <el-button
                            link
                            icon="Bottom"
                            :disabled="index === segments.length - 1"
                            @click="moveSegment(index, 1)"
                        />
                    </div>
                    <div class="segment-marks">
                        <el-input
                            v-model="segment.variablesText"
                            type="textarea"
                            :rows="1"
                            :placeholder="$t('hrmViews.convert.segmentVariablesPlaceholder')"
                        />
                        <el-input
                            v-model="segment.fileKeysText"
                            type="textarea"
                            :rows="1"
                            :placeholder="$t('hrmViews.convert.segmentFileKeysPlaceholder')"
                        />
                    </div>
                </div>
                <el-form-item label-width="130px">
                    <el-button icon="Plus" @click="addSegment">{{ $t('hrmViews.convert.addSegment') }}</el-button>
                </el-form-item>
            </template>

            <el-alert
                :title="segmentedMode === 'segmented'
                    ? $t('hrmViews.convert.segmentedConvertTip')
                    : $t('hrmViews.convert.singleConvertTip')"
                type="info"
                :closable="false"
            />
        </el-form>
        <template #footer>
            <el-button @click="visible = false">{{ $t('hrmViews.common.cancel') }}</el-button>
            <el-button type="primary" :loading="converting" @click="convert">{{ $t('hrmViews.convert.convert') }}</el-button>
        </template>
    </el-dialog>
</template>

<script setup name="ConfigConvertDialog">
import { ref, reactive, computed, watch } from "vue";
import { ElMessage } from "element-plus";
import { useI18n } from "vue-i18n";
import { convertRecordingToTemplate } from "@/api/hrm/configuration_task";
import { listWebRecording } from "@/api/hrm/web_case.js";
import PromptButton from "@/components/PromptButton/index.vue";

const { t } = useI18n();

const props = defineProps({ modelValue: Boolean, task: Object });
const emit = defineEmits(["update:modelValue", "converted"]);

const visible = computed({
    get: () => props.modelValue,
    set: (value) => emit("update:modelValue", value)
});
const converting = ref(false);
// 是否在录制下拉中包含用例录制：默认关闭（只看配置任务录制）。
const includeCaseRecordings = ref(false);
// 录制模式：single 沿用旧的单段形态；segmented 为分段拼接 + 自动阶段。
const segmentedMode = ref("single");
const form = reactive({ recordingId: "" });
const variablesText = ref("{}");
const fileKeysText = ref("{}");
// 分段列表：每段对应一条录制记录，转换后按顺序拼接并各成一个阶段。
const segments = ref([createSegment()]);
const recordingOptions = ref([]);
const recordingsLoading = ref(false);

// 录制状态枚举：与 Web 用例录制页保持一致（1 草稿 / 2 录制中 / 3 已完成 / 4 失败 / 5 已停止）。
// 展示 label 动态取当前语言翻译。
function statusLabel(status) {
    const labelMap = {
        1: t("hrmViews.convert.statusDraft"),
        2: t("hrmViews.convert.statusRecording"),
        3: t("hrmViews.convert.statusFinished"),
        4: t("hrmViews.convert.statusFailed"),
        5: t("hrmViews.convert.statusStopped")
    };
    return labelMap[status] || `${t("hrmViews.convert.statusPrefix")}${status ?? "-"}`;
}

// 下拉展示文案：名称优先，带 ID 和起始地址，方便在多条同名记录间区分。
function recordingLabel(item) {
    const name = item.sessionName || t('hrmViews.convert.recordingFallback', { id: item.recordingId });
    // 包含用例录制时在选项文本上标注来源，避免混选时误判
    const sourceTag = `${item.source || "web_case"}` === "config_task" ? "" : ` ${t('hrmViews.convert.caseSourceTag')}`;
    return `${name} (#${item.recordingId})${sourceTag}`;
}

function createSegment() {
    return {
        recordingId: "",
        stageKey: "",
        stageName: "",
        mode: "READ",
        variablesText: "",
        fileKeysText: ""
    };
}

function addSegment() {
    segments.value.push(createSegment());
}

// 上移/下移分段：直接交换数组元素，序号由渲染顺序决定。
function moveSegment(index, delta) {
    const target = index + delta;
    if (target < 0 || target >= segments.value.length) return;
    const list = segments.value;
    [list[index], list[target]] = [list[target], list[index]];
}

// 远程搜索录制记录：按会话名称模糊匹配；关键字为空时拉取最近记录。
// 只回传已完成/已停止/失败的历史会话，草稿和录制中的会话没有可转换的完整步骤。
// 来源收敛：默认只看配置任务录制，勾选"包含用例录制"后放开全部来源——
// 引用一段通用的用例录制做模板是合法场景，默认收敛只是减少误选。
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
        ElMessage.error(e.message || t("hrmViews.convert.loadRecordingsFailed"));
    } finally {
        recordingsLoading.value = false;
    }
}

// 切换来源范围后重新搜索，已选项不在新范围内时保留值不强制清空（提交时后端仍会校验）。
watch(includeCaseRecordings, () => searchRecordings(""));

watch(
    () => props.modelValue,
    (opened) => {
        if (opened) searchRecordings("");
    },
    { immediate: true }
);

// 解析段内 JSON 标记文本；失败时弹出提示并返回 null。
function parseMarks(text, label) {
    if (!text || !text.trim()) return {};
    try {
        const parsed = JSON.parse(text);
        if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
            ElMessage.warning(t("hrmViews.convert.marksMustBeObject", { label }));
            return null;
        }
        return parsed;
    } catch {
        ElMessage.warning(t("hrmViews.convert.marksInvalidJson", { label }));
        return null;
    }
}

async function convert() {
    if (!props.task) return;
    if (segmentedMode.value === "single") {
        await convertSingle();
        return;
    }
    await convertSegmented();
}

// 单段转换：沿用原有契约。
async function convertSingle() {
    if (!form.recordingId) {
        ElMessage.warning(t("hrmViews.convert.selectRecordingRequired"));
        return;
    }
    const markVariables = parseMarks(variablesText.value, t("hrmViews.convert.variablesMark"));
    if (markVariables === null) return;
    const uploadFileKeys = parseMarks(fileKeysText.value, t("hrmViews.convert.fileKeysMark"));
    if (uploadFileKeys === null) return;
    converting.value = true;
    try {
        await convertRecordingToTemplate({
            taskId: props.task.taskId,
            recordingId: form.recordingId,
            markVariables,
            uploadFileKeys
        });
        ElMessage.success(t("hrmViews.convert.convertSuccess"));
        emit("converted");
    } catch (e) {
        ElMessage.error(e.message || t("hrmViews.convert.convertFailed"));
    } finally {
        converting.value = false;
    }
}

// 分段转换：按顺序上传 recordings，每段携带段内标记。
async function convertSegmented() {
    if (!segments.value.length) {
        ElMessage.warning(t("hrmViews.convert.atLeastOneSegment"));
        return;
    }
    const recordings = [];
    for (const [index, segment] of segments.value.entries()) {
        if (!segment.recordingId) {
            ElMessage.warning(t("hrmViews.convert.segmentMissingRecording", { index: index + 1 }));
            return;
        }
        if (!segment.stageKey.trim()) {
            ElMessage.warning(t("hrmViews.convert.segmentMissingStageKey", { index: index + 1 }));
            return;
        }
        const markVariables = parseMarks(segment.variablesText, t("hrmViews.convert.segmentVariablesLabel", { index: index + 1 }));
        if (markVariables === null) return;
        const uploadFileKeys = parseMarks(segment.fileKeysText, t("hrmViews.convert.segmentFileKeysLabel", { index: index + 1 }));
        if (uploadFileKeys === null) return;
        recordings.push({
            recordingId: segment.recordingId,
            stageKey: segment.stageKey.trim(),
            stageName: segment.stageName.trim(),
            mode: segment.mode,
            markVariables,
            uploadFileKeys
        });
    }
    converting.value = true;
    try {
        await convertRecordingToTemplate({
            taskId: props.task.taskId,
            recordings
        });
        ElMessage.success(t("hrmViews.convert.segmentedConvertSuccess", { count: recordings.length }));
        emit("converted");
    } catch (e) {
        ElMessage.error(e.message || t("hrmViews.convert.convertFailed"));
    } finally {
        converting.value = false;
    }
}
</script>

<style lang="scss" scoped>
.form-label-with-help {
    display: inline-flex;
    align-items: center;
    gap: 4px;
}

.field-help {
    vertical-align: middle;
}

.mode-help {
    margin-left: 8px;
    vertical-align: middle;
}

.segment-card {
    margin: 0 0 12px 130px;
    padding: 10px 12px;
    border: 1px solid var(--el-border-color-lighter);
    border-radius: 6px;
    background: var(--el-fill-color-extra-light);
}

.segment-row {
    display: flex;
    align-items: center;
    gap: 8px;
}

.segment-order {
    width: 22px;
    height: 22px;
    line-height: 22px;
    text-align: center;
    border-radius: 50%;
    background: var(--el-color-primary);
    color: #fff;
    font-size: 12px;
    flex-shrink: 0;
}

.segment-marks {
    margin-top: 8px;
    display: flex;
    flex-direction: column;
    gap: 6px;
}
</style>
