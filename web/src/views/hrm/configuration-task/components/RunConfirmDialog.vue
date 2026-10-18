<template>
    <el-dialog v-model="visible" :title="isDebug ? '调试运行（草稿）' : '运行配置任务'" width="520px" append-to-body>
        <el-form label-width="120px">
            <el-form-item label="任务">
                <span>{{ task?.taskName }}</span>
            </el-form-item>
            <el-form-item label="执行Agent">
                <el-select
                    v-model="form.agentCode"
                    :placeholder="task?.agentCode ? `默认任务 Agent：${task.agentCode}` : '默认任务 Agent'"
                    clearable
                    filterable
                    :loading="agentsLoading"
                    style="width: 100%"
                >
                    <el-option
                        v-for="item in agentOptions"
                        :key="item.agentCode"
                        :label="`${item.agentName || item.agentCode} [${item.agentCode}]`"
                        :value="item.agentCode"
                    />
                </el-select>
            </el-form-item>
            <!-- 调试模式：版本固定为传入草稿，不展示版本下拉 -->
            <el-form-item v-if="isDebug" label="版本">
                <span>v{{ debugVersion?.versionNo }}（草稿）</span>
            </el-form-item>
            <el-form-item v-if="isDebug && debugStageOptions.length" label="试跑范围">
                <el-radio-group v-model="debugScope">
                    <el-radio value="all">全部阶段（{{ debugStageOptions.length }} 个）</el-radio>
                    <el-radio value="selected">按阶段试跑</el-radio>
                </el-radio-group>
            </el-form-item>
            <el-form-item v-if="isDebug && debugScope === 'selected'" label="选择阶段">
                <el-select
                    v-model="debugSelectedKeys"
                    multiple
                    filterable
                    collapse-tags
                    collapse-tags-tooltip
                    placeholder="选择要试跑的阶段（按版本阶段顺序执行）"
                    style="width: 100%"
                >
                    <el-option
                        v-for="item in debugStageOptions"
                        :key="item.key"
                        :label="item.label"
                        :value="item.key"
                    />
                </el-select>
            </el-form-item>
            <el-alert
                v-if="isDebug && !debugStageOptions.length"
                title="当前草稿未切分阶段，将执行全部步骤。如需按阶段试跑，请先在版本管理中切分阶段。"
                type="info"
                :closable="false"
                class="mb8"
            />
            <el-form-item v-if="!isDebug" label="版本号">
                <el-select
                    v-model="form.versionNo"
                    placeholder="默认当前发布版本"
                    :loading="versionsLoading"
                    style="width: 100%"
                >
                    <el-option
                        v-for="item in versionOptions"
                        :key="item.versionId"
                        :label="versionLabel(item)"
                        :value="item.versionNo"
                    />
                </el-select>
            </el-form-item>
            <el-form-item label="浏览器">
                <el-select v-model="form.browserName" style="width: 100%">
                    <el-option
                        v-for="item in browserOverrideOptions"
                        :key="item.value"
                        :label="item.label"
                        :value="item.value"
                    />
                </el-select>
                <HintIcon content="仅本次运行生效，不修改版本快照。目标机器未装系统浏览器（如 Chrome）时选 Chromium（客户端会自动下载内置内核）" />
            </el-form-item>
            <el-form-item label="无头模式">
                <el-select v-model="form.headlessMode" style="width: 100%">
                    <el-option label="跟随版本" value="inherit" />
                    <el-option label="有头（显示浏览器窗口）" :value="false" />
                    <el-option label="无头（不显示窗口）" :value="true" />
                </el-select>
                <HintIcon content="仅本次运行生效；无头模式在服务器/无人值守环境更稳，排障时建议有头" />
            </el-form-item>
            <el-form-item label="手动登录">
                <el-switch v-model="form.manualLoginEnabled" />
                <HintIcon content="需要扫码/验证码时开启，先打开浏览器等待人工登录" />
            </el-form-item>
            <el-form-item label="登录等待(秒)" v-if="form.manualLoginEnabled">
                <el-input-number v-model="form.manualLoginWaitSec" :min="1" :max="3600" />
            </el-form-item>
            <el-form-item label="步骤超时(ms)">
                <el-input-number
                    v-model="form.defaultStepTimeoutMs"
                    :min="500"
                    :max="600000"
                    :step="1000"
                    placeholder="默认 300000"
                />
                <HintIcon content="单步最长执行时间，留空用步骤自身配置" />
            </el-form-item>
            <el-form-item label="步骤等待(ms)">
                <el-input-number
                    v-model="form.defaultStepWaitMs"
                    :min="0"
                    :max="600000"
                    :step="500"
                    placeholder="默认 1000"
                />
                <HintIcon content="每步执行前/后的缓冲等待，留空用步骤自身配置" />
            </el-form-item>
            <el-form-item label="应用方式">
                <el-radio-group v-model="form.stepParamApplyMode">
                    <el-radio value="default">作为默认值</el-radio>
                    <el-radio value="force">覆盖所有步骤</el-radio>
                </el-radio-group>
                <HintIcon content="默认值仅对未单独设置的步骤生效；覆盖会忽略步骤自身配置" />
            </el-form-item>
            <el-form-item label="失败策略">
                <el-radio-group v-model="form.failureStrategy">
                    <el-radio v-if="isDebug" value="continue">继续执行（推荐调试用）</el-radio>
                    <el-radio value="stop">失败后停止</el-radio>
                    <el-radio v-if="!isDebug" value="continue">继续执行后续阶段</el-radio>
                </el-radio-group>
                <HintIcon content="继续模式下失败阶段照常标记失败，后续阶段依赖上游产出时请自行评估" />
            </el-form-item>
            <el-form-item label="回写凭证">
                <el-switch v-model="form.writebackCredentialEnabled" />
                <HintIcon content="执行结束后把浏览器最终登录态回写到版本绑定的凭证（需绑定开启允许回写）" />
            </el-form-item>
            <el-form-item label="强制刷新登录态">
                <el-switch v-model="form.forceRefreshSeedState" />
                <HintIcon content="忽略 Agent 本地缓存的浏览器状态，强制用本次凭证合并的登录态初始化（凭证更新后建议开启）" />
            </el-form-item>
            <el-form-item label="超时(秒)">
                <el-input-number v-model="form.timeoutSeconds" :min="30" :max="21600" :step="60" />
                <HintIcon content="后台执行的整体等待上限；到点未结束会按失败收敛，可按任务时长调大" />
            </el-form-item>
            <el-alert
                :title="isDebug
                    ? '调试运行将真实执行步骤与外站操作（WRITE 阶段仍需审批）；记录在「运行记录」按类型=调试筛选，删除草稿时随草稿级联删除。'
                    : '运行在后台执行，发起后可关闭弹窗；请到「运行记录」Tab 查看进度和结果。同一 Agent 同时只允许一个运行。'"
                :type="isDebug ? 'warning' : 'info'"
                :closable="false"
            />
            <el-alert
                v-if="form.manualLoginEnabled"
                title="手动登录为两阶段：本次只会打开浏览器并等待登录，完成登录后请到「运行记录」对该运行点「确认继续」执行剩余步骤。"
                type="warning"
                :closable="false"
            />
        </el-form>
        <template #footer>
            <el-button @click="visible = false">取消</el-button>
            <el-button :type="isDebug ? 'warning' : 'primary'" :loading="running" @click="startRun">
                {{ isDebug ? "开始调试" : "开始运行" }}
            </el-button>
        </template>
    </el-dialog>
</template>

<script setup name="ConfigRunConfirmDialog">
import { ref, reactive, computed, watch, h } from "vue";
import { ElMessage, ElTooltip, ElIcon } from "element-plus";
import { QuestionFilled } from "@element-plus/icons-vue";
import { createRun, listVersions, listVersionStages } from "@/api/hrm/configuration_task";
import { useAgentOptions } from "../composables/useAgentOptions";

const props = defineProps({
    modelValue: Boolean,
    task: Object,
    // 调试模式：传入草稿版本（含 versionId/versionNo）后按调试运行发起。
    debugVersion: Object
});
const emit = defineEmits(["update:modelValue", "started"]);

const { agentOptions, ensureAgentOptions, agentsLoading } = useAgentOptions();

// 调试模式标识：debugVersion 存在即按调试运行处理（版本固定、triggerType=debug、
// 提交 debugRun 与 onlyStageKeys）。
const isDebug = computed(() => Boolean(props.debugVersion));

// 问号提示图标：悬停显示说明，替代占用空间的行内提示文本。
// 项目未启用 Vue 运行时模板编译，用 render 函数实现。
const HintIcon = (props) =>
    h(
        ElTooltip,
        { content: props.content, placement: "top", showDelay: 100 },
        { default: () => h(ElIcon, { class: "hint-icon" }, { default: () => h(QuestionFilled) }) }
    );
HintIcon.props = { content: String };

watch(
    () => props.modelValue,
    (opened) => {
        if (!opened) return;
        ensureAgentOptions().catch(() => {});
        if (isDebug.value) {
            // 调试模式：版本固定为草稿，拉取阶段定义供试跑范围选择；重置上次勾选；
            // 失败策略默认"继续执行"（一轮看全失败点），不覆盖用户在本次会话中的手动调整。
            debugScope.value = "all";
            debugSelectedKeys.value = [];
            form.failureStrategy = "continue";
            loadDebugStages();
        } else {
            loadVersions();
        }
    },
    { immediate: true }
);

const visible = computed({
    get: () => props.modelValue,
    set: (value) => emit("update:modelValue", value)
});
const running = ref(false);
const versionsLoading = ref(false);
const versionOptions = ref([]);
// 调试模式状态：阶段选项/试跑范围/勾选的 stage_key 列表。
const debugStageOptions = ref([]);
const debugScope = ref("all");
const debugSelectedKeys = ref([]);
const form = reactive({
    agentCode: "",
    versionNo: undefined,
    // 浏览器/无头运行级覆盖："inherit" 表示沿用版本快照值（不传给后端）。
    browserName: "inherit",
    headlessMode: "inherit",
    manualLoginEnabled: false,
    manualLoginWaitSec: 120,
    timeoutSeconds: 1800,
    defaultStepTimeoutMs: 300000,
    defaultStepWaitMs: 1000,
    stepParamApplyMode: "default",
    failureStrategy: "stop",
    writebackCredentialEnabled: false,
    forceRefreshSeedState: false
});

// 浏览器覆盖选项：与录制弹窗的 browserOptions 同源语义；首项"跟随版本"不传值。
const browserOverrideOptions = [
    { label: "跟随版本", value: "inherit" },
    { label: "Chromium（内置内核）", value: "chromium" },
    { label: "Chrome（需系统已装）", value: "chrome" },
    { label: "Microsoft Edge（需系统已装）", value: "msedge" },
    { label: "Firefox（内置内核）", value: "firefox" }
];

// 版本下拉：列出该任务的已发布版本供选择（草稿不可运行）。
async function loadVersions() {
    if (!props.task?.taskId) return;
    versionsLoading.value = true;
    try {
        const res = await listVersions(props.task.taskId, 50);
        versionOptions.value = (res.data || []).filter((item) => item.status === "PUBLISHED");
    } catch {
        versionOptions.value = [];
    } finally {
        versionsLoading.value = false;
    }
}

function versionLabel(item) {
    const base = `v${item.versionNo}`;
    const current = item.versionId === props.task?.currentVersionId ? "（当前）" : "";
    return `${base}${current}  ${item.publishTime ? String(item.publishTime).slice(0, 16).replace("T", " ") : ""}`;
}

// 调试模式拉取草稿的阶段定义，决定是否提供"按阶段试跑"；拉取失败按无阶段处理。
async function loadDebugStages() {
    debugStageOptions.value = [];
    if (!props.debugVersion?.versionId) return;
    try {
        const res = await listVersionStages(props.debugVersion.versionId);
        debugStageOptions.value = (res.data || []).map((item) => ({
            key: item.stageKey || item.stage_key,
            label: `${item.stageName || item.stage_key}（${item.mode}，${(item.stepIds || item.step_ids || []).length} 步）`
        }));
    } catch {
        debugStageOptions.value = [];
    }
}

async function startRun() {
    if (!props.task) return;
    if (isDebug.value) {
        await startDebugRun();
        return;
    }
    running.value = true;
    try {
        const payload = {
            agentCode: form.agentCode || undefined,
            versionNo: form.versionNo || undefined,
            // 浏览器/无头覆盖：跟随版本时不传，后端沿用版本快照值。
            browserName: form.browserName !== "inherit" ? form.browserName : undefined,
            headless: form.headlessMode !== "inherit" ? form.headlessMode : undefined,
            manualLoginEnabled: form.manualLoginEnabled,
            manualLoginWaitSec: form.manualLoginWaitSec,
            timeoutSeconds: form.timeoutSeconds,
            // 运行级步骤参数覆盖：留空表示完全沿用步骤自身配置。
            defaultStepTimeoutMs: form.defaultStepTimeoutMs || undefined,
            defaultStepWaitMs: form.defaultStepWaitMs || undefined,
            stepParamApplyMode: form.stepParamApplyMode,
            failureStrategy: form.failureStrategy,
            writebackCredentialEnabled: form.writebackCredentialEnabled,
            forceRefreshSeedState: form.forceRefreshSeedState,
            triggerType: "manual"
        };
        const res = await createRun(props.task.taskId, payload);
        if (res.data?.result?.awaitingManualConfirm === true) {
            ElMessage.success("浏览器已就绪，请在运行记录中完成登录后点「确认继续」");
        } else {
            ElMessage.success("运行已发起，后台执行中；请到「运行记录」查看进度和结果");
        }
        emit("started", res.data);
    } catch (e) {
        ElMessage.error(e.message || "运行失败");
    } finally {
        running.value = false;
    }
}

// 调试运行提交：版本固定为传入草稿；按阶段试跑时携带 onlyStageKeys。
async function startDebugRun() {
    if (!props.task || !props.debugVersion) return;
    const onlyStageKeys = debugScope.value === "selected" ? [...debugSelectedKeys.value] : [];
    running.value = true;
    try {
        const payload = {
            versionNo: props.debugVersion.versionNo,
            triggerType: "debug",
            debugRun: true,
            agentCode: form.agentCode || undefined,
            // 浏览器/无头覆盖：跟随版本时不传，后端沿用版本快照值。
            browserName: form.browserName !== "inherit" ? form.browserName : undefined,
            headless: form.headlessMode !== "inherit" ? form.headlessMode : undefined,
            manualLoginEnabled: form.manualLoginEnabled,
            manualLoginWaitSec: form.manualLoginWaitSec,
            timeoutSeconds: form.timeoutSeconds,
            defaultStepTimeoutMs: form.defaultStepTimeoutMs || undefined,
            defaultStepWaitMs: form.defaultStepWaitMs || undefined,
            stepParamApplyMode: form.stepParamApplyMode,
            failureStrategy: form.failureStrategy,
            writebackCredentialEnabled: form.writebackCredentialEnabled,
            forceRefreshSeedState: form.forceRefreshSeedState,
            ...(onlyStageKeys.length ? { onlyStageKeys } : {})
        };
        const res = await createRun(props.task.taskId, payload);
        if (res.data?.result?.awaitingManualConfirm === true) {
            ElMessage.success("浏览器已就绪，请在运行记录中完成登录后点「确认继续」");
        } else {
            ElMessage.success("调试运行已发起，后台执行中；请到「运行记录」按类型=调试查看进度和结果");
        }
        emit("started", res.data);
    } catch (e) {
        ElMessage.error(e.message || "调试运行发起失败");
    } finally {
        running.value = false;
    }
}
</script>

<style lang="scss" scoped>
.hint-icon {
    margin-left: 6px;
    color: var(--el-text-color-secondary);
    cursor: help;
    font-size: 14px;
    vertical-align: middle;
}
</style>
