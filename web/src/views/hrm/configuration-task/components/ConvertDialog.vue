<template>
    <el-dialog v-model="visible" title="录制转模板" width="720px" append-to-body>
        <el-form label-width="130px">
            <el-form-item label="目标任务">
                <span>{{ task?.taskName }}</span>
            </el-form-item>
            <el-form-item label="录制模式">
                <el-radio-group v-model="segmentedMode">
                    <el-radio-button value="single">单段录制</el-radio-button>
                    <el-radio-button value="segmented">分段录制</el-radio-button>
                </el-radio-group>
                <PromptButton
                    title="两种录制模式的区别"
                    width="480"
                    placement="top-start"
                    class="mode-help"
                >
                    <div><b>单段录制</b>：一次录完所有操作，转换后不自动生成阶段，可在阶段切分弹窗手工划分。</div>
                    <div><b>分段录制</b>：按阶段一段一段录制（段间可关浏览器休息），转换时按顺序拼接所有段，并<b>每段自动生成一个阶段</b>；某段录错只需重录那一段。</div>
                    <div>回放时所有段在同一个浏览器中顺序执行，上一段结束的页面状态就是下一段的起点。</div>
                </PromptButton>
            </el-form-item>

            <!-- 单段形态：与原逻辑一致 -->
            <template v-if="segmentedMode === 'single'">
                <el-form-item label="录制记录" required>
                    <el-select
                        v-model="form.recordingId"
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
                                <div>格式为“转换后步骤数组索引 → 变量名”，步骤索引从 0 开始：第 1 步写 <code>0</code>，不是页面显示的步骤序号或录制事件序号。</div>
                                <div>例如 <code>{"0": "store.id"}</code> 会把第 1 步已有的 <code>fill</code> 或 <code>select_option</code> 输入值替换为 <code>${store.id}</code> 占位符。</div>
                                <div>转换后请在版本编辑器中确认步骤和占位符，并在任务变量或版本变量中提供对应值；版本变量与任务变量同名时优先使用版本变量。</div>
                            </PromptButton>
                        </span>
                    </template>
                    <el-input
                        v-model="variablesText"
                        type="textarea"
                        :rows="4"
                        placeholder='步骤索引到变量名，如 {"0": "store.id", "2": "store.name"}；将替换 fill/select 的输入值为 ${变量} 占位符'
                    />
                </el-form-item>
                <el-form-item>
                    <template #label>
                        <span class="form-label-with-help">
                            上传fileKey标记
                            <PromptButton
                                title="上传 fileKey 标记怎么填写"
                                width="460"
                                placement="top-start"
                                class="field-help"
                            >
                                <div>格式为“转换后步骤数组索引 → fileKey”，步骤索引从 0 开始。例如 <code>{"3": "price_tag"}</code> 表示给第 4 步设置逻辑资源键 <code>price_tag</code>。</div>
                                <div>该标记只对已有的 <code>upload_file</code> 步骤生效，不会把普通输入或点击步骤自动转换成上传步骤。</div>
                                <div><code>fileKey</code> 不是 Agent 本地文件路径。转换后还要在版本编辑器的“输入绑定”中使用同名键绑定已上传且状态为 READY 的资源 ID。</div>
                            </PromptButton>
                        </span>
                    </template>
                    <el-input
                        v-model="fileKeysText"
                        type="textarea"
                        :rows="3"
                        placeholder='步骤索引到 fileKey，如 {"3": "price_tag"}；为上传步骤标注资源绑定键'
                    />
                </el-form-item>
            </template>

            <!-- 分段形态：按顺序维护多个录制段，每段一个阶段 -->
            <template v-else>
                <el-form-item>
                    <template #label>
                        <span class="form-label-with-help">
                            录制分段
                            <PromptButton
                                title="分段怎么填"
                                width="500"
                                placement="top-start"
                                class="field-help"
                            >
                                <div>从上到下就是执行顺序：先执行的段放上面。每段选择一条已完成的录制记录，并填写阶段标识（版本内唯一，如 <code>login</code>）、阶段名称和阶段模式。</div>
                                <div>变量/fileKey 标记按<b>段内</b>步骤索引填写（每段从 0 开始），只作用于本段。</div>
                                <div>段间可以关浏览器；回放时所有段在同一个浏览器里顺序执行，上一段结束的页面状态就是下一段的起点。</div>
                            </PromptButton>
                        </span>
                    </template>
                </el-form-item>
                <div v-for="(segment, index) in segments" :key="index" class="segment-card">
                    <div class="segment-row">
                        <span class="segment-order">{{ index + 1 }}</span>
                        <el-select
                            v-model="segment.recordingId"
                            placeholder="选择录制记录"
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
                        <el-input v-model="segment.stageKey" placeholder="阶段标识，如 login" style="width: 150px" />
                        <el-input v-model="segment.stageName" placeholder="阶段名称（可选）" style="width: 150px" />
                        <el-select v-model="segment.mode" style="width: 140px">
                            <el-option label="READ（查询）" value="READ" />
                            <el-option label="PREPARE_WRITE（写前准备）" value="PREPARE_WRITE" />
                            <el-option label="WRITE（写入）" value="WRITE" />
                            <el-option label="VERIFY（校验）" value="VERIFY" />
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
                            placeholder='段内变量标记，如 {"0": "store.id"}（索引从 0 开始，只作用于本段）'
                        />
                        <el-input
                            v-model="segment.fileKeysText"
                            type="textarea"
                            :rows="1"
                            placeholder='段内 fileKey 标记，如 {"3": "price_tag"}（只作用于本段上传步骤）'
                        />
                    </div>
                </div>
                <el-form-item label-width="130px">
                    <el-button icon="Plus" @click="addSegment">添加分段</el-button>
                </el-form-item>
            </template>

            <el-alert
                :title="segmentedMode === 'segmented'
                    ? '转换会把所有分段按顺序拼接成新的版本草稿（不发布），并按段边界自动生成阶段；步骤可在版本编辑器中继续调整。'
                    : '转换会生成新的版本草稿（不发布），步骤可在版本编辑器中继续调整。'"
                type="info"
                :closable="false"
            />
        </el-form>
        <template #footer>
            <el-button @click="visible = false">取消</el-button>
            <el-button type="primary" :loading="converting" @click="convert">转换</el-button>
        </template>
    </el-dialog>
</template>

<script setup name="ConfigConvertDialog">
import { ref, reactive, computed, watch } from "vue";
import { ElMessage } from "element-plus";
import { convertRecordingToTemplate } from "@/api/hrm/configuration_task";
import { listWebRecording } from "@/api/hrm/web_case.js";
import PromptButton from "@/components/PromptButton/index.vue";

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
const RECORDING_STATUS = {
    1: "草稿",
    2: "录制中",
    3: "已完成",
    4: "失败",
    5: "已停止"
};

function statusLabel(status) {
    return RECORDING_STATUS[status] || `状态${status ?? "-"}`;
}

// 下拉展示文案：名称优先，带 ID 和起始地址，方便在多条同名记录间区分。
function recordingLabel(item) {
    const name = item.sessionName || `录制记录 ${item.recordingId}`;
    // 包含用例录制时在选项文本上标注来源，避免混选时误判
    const sourceTag = `${item.source || "web_case"}` === "config_task" ? "" : " [用例]";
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
        ElMessage.error(e.message || "录制记录查询失败");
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
            ElMessage.warning(`${label}必须是 JSON 对象`);
            return null;
        }
        return parsed;
    } catch {
        ElMessage.warning(`${label}必须是合法 JSON 对象`);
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
        ElMessage.warning("请选择录制记录");
        return;
    }
    const markVariables = parseMarks(variablesText.value, "变量标记");
    if (markVariables === null) return;
    const uploadFileKeys = parseMarks(fileKeysText.value, "fileKey 标记");
    if (uploadFileKeys === null) return;
    converting.value = true;
    try {
        await convertRecordingToTemplate({
            taskId: props.task.taskId,
            recordingId: form.recordingId,
            markVariables,
            uploadFileKeys
        });
        ElMessage.success("转换成功，已生成版本草稿");
        emit("converted");
    } catch (e) {
        ElMessage.error(e.message || "转换失败");
    } finally {
        converting.value = false;
    }
}

// 分段转换：按顺序上传 recordings，每段携带段内标记。
async function convertSegmented() {
    if (!segments.value.length) {
        ElMessage.warning("请至少添加一个分段");
        return;
    }
    const recordings = [];
    for (const [index, segment] of segments.value.entries()) {
        if (!segment.recordingId) {
            ElMessage.warning(`第 ${index + 1} 段还未选择录制记录`);
            return;
        }
        if (!segment.stageKey.trim()) {
            ElMessage.warning(`第 ${index + 1} 段还未填写阶段标识`);
            return;
        }
        const markVariables = parseMarks(segment.variablesText, `第 ${index + 1} 段变量标记`);
        if (markVariables === null) return;
        const uploadFileKeys = parseMarks(segment.fileKeysText, `第 ${index + 1} 段 fileKey 标记`);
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
        ElMessage.success(`转换成功，已生成版本草稿并按 ${recordings.length} 个分段自动生成阶段`);
        emit("converted");
    } catch (e) {
        ElMessage.error(e.message || "转换失败");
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
