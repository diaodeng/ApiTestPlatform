<template>
    <el-dialog v-model="visible" :title="isDebug ? $t('hrmViews.runConfirm.debugTitle') : $t('hrmViews.runConfirm.title')" width="520px" append-to-body>
        <el-form label-width="120px">
            <el-form-item :label="$t('hrmViews.schedule.task')">
                <span>{{ task?.taskName }}</span>
            </el-form-item>
            <el-form-item :label="$t('hrmViews.task.agent')">
                <AgentSelect
                    v-model="form.agentCode"
                    value-type="agentCode"
                    :placeholder="task?.agentCode ? t('hrmViews.schedule.agentDefaultWith', { code: task.agentCode }) : t('hrmViews.schedule.agentDefault')"
                    clearable
                />
            </el-form-item>
            <!-- 调试模式：版本固定为传入草稿，不展示版本下拉 -->
            <el-form-item v-if="isDebug" :label="$t('hrmViews.runConfirm.version')">
                <span>v{{ debugVersion?.versionNo }}（{{ $t('hrmViews.runConfirm.draft') }}）</span>
            </el-form-item>
            <el-form-item v-if="isDebug && debugStageOptions.length" :label="$t('hrmViews.runConfirm.testScope')">
                <el-radio-group v-model="debugScope">
                    <el-radio value="all">{{ $t('hrmViews.runConfirm.allStages') }}（{{ debugStageOptions.length }} {{ $t('hrmViews.runConfirm.stagesUnit') }}）</el-radio>
                    <el-radio value="selected">{{ $t('hrmViews.runConfirm.byStage') }}</el-radio>
                </el-radio-group>
            </el-form-item>
            <el-form-item v-if="isDebug && debugScope === 'selected'" :label="$t('hrmViews.runConfirm.selectStages')">
                <el-select
                    v-model="debugSelectedKeys"
                    multiple
                    filterable
                    collapse-tags
                    collapse-tags-tooltip
                    :placeholder="$t('hrmViews.runConfirm.selectStagesPlaceholder')"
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
                :title="$t('hrmViews.runConfirm.noStagesTip')"
                type="info"
                :closable="false"
                class="mb8"
            />
            <el-form-item v-if="!isDebug" :label="$t('hrmViews.runConfirm.versionNo')">
                <el-select
                    v-model="form.versionNo"
                    :placeholder="$t('hrmViews.schedule.versionPlaceholder')"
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
            <el-form-item :label="$t('hrmViews.webcase.browser')">
                <el-select v-model="form.browserName" style="width: 100%">
                    <el-option
                        v-for="item in browserOverrideOptions"
                        :key="item.value"
                        :label="item.label"
                        :value="item.value"
                    />
                </el-select>
                <HintIcon :content="$t('hrmViews.runConfirm.browserHint')" />
            </el-form-item>
            <el-form-item :label="$t('hrmViews.webcase.headless')">
                <el-select v-model="form.headlessMode" style="width: 100%">
                    <el-option :label="$t('hrmViews.runConfirm.followVersion')" value="inherit" />
                    <el-option :label="$t('hrmViews.runConfirm.headed')" :value="false" />
                    <el-option :label="$t('hrmViews.runConfirm.headless')" :value="true" />
                </el-select>
                <HintIcon :content="$t('hrmViews.runConfirm.headlessHint')" />
            </el-form-item>
            <el-form-item :label="$t('hrmViews.recordingDialog.manualLogin')">
                <el-switch v-model="form.manualLoginEnabled" />
                <HintIcon :content="$t('hrmViews.recordingDialog.manualLoginHint')" />
            </el-form-item>
            <el-form-item :label="$t('hrmViews.recordingDialog.loginWait')" v-if="form.manualLoginEnabled">
                <el-input-number v-model="form.manualLoginWaitSec" :min="1" :max="3600" />
            </el-form-item>
            <el-form-item :label="$t('hrmViews.runConfirm.stepTimeoutMs')">
                <el-input-number
                    v-model="form.defaultStepTimeoutMs"
                    :min="500"
                    :max="600000"
                    :step="1000"
                    :placeholder="$t('hrmViews.runConfirm.stepTimeoutDefault')"
                />
                <HintIcon :content="$t('hrmViews.runConfirm.stepTimeoutHint')" />
            </el-form-item>
            <el-form-item :label="$t('hrmViews.runConfirm.stepWaitMs')">
                <el-input-number
                    v-model="form.defaultStepWaitMs"
                    :min="0"
                    :max="600000"
                    :step="500"
                    :placeholder="$t('hrmViews.runConfirm.stepWaitDefault')"
                />
                <HintIcon :content="$t('hrmViews.runConfirm.stepWaitHint')" />
            </el-form-item>
            <el-form-item :label="$t('hrmViews.runConfirm.applyMode')">
                <el-radio-group v-model="form.stepParamApplyMode">
                    <el-radio value="default">{{ $t('hrmViews.runConfirm.asDefault') }}</el-radio>
                    <el-radio value="force">{{ $t('hrmViews.runConfirm.forceOverride') }}</el-radio>
                </el-radio-group>
                <HintIcon :content="$t('hrmViews.runConfirm.applyModeHint')" />
            </el-form-item>
            <el-form-item :label="$t('hrmViews.runConfirm.failureStrategy')">
                <el-radio-group v-model="form.failureStrategy">
                    <el-radio v-if="isDebug" value="continue">{{ $t('hrmViews.runConfirm.continueDebug') }}</el-radio>
                    <el-radio value="stop">{{ $t('hrmViews.runConfirm.stopOnFailure') }}</el-radio>
                    <el-radio v-if="!isDebug" value="continue">{{ $t('hrmViews.runConfirm.continueStages') }}</el-radio>
                </el-radio-group>
                <HintIcon :content="$t('hrmViews.runConfirm.failureStrategyHint')" />
            </el-form-item>
            <el-form-item :label="$t('hrmViews.runConfirm.writebackCredential')">
                <el-switch v-model="form.writebackCredentialEnabled" />
                <HintIcon :content="$t('hrmViews.runConfirm.writebackCredentialHint')" />
            </el-form-item>
            <el-form-item :label="$t('hrmViews.runConfirm.forceRefreshState')">
                <el-switch v-model="form.forceRefreshSeedState" />
                <HintIcon :content="$t('hrmViews.runConfirm.forceRefreshHint')" />
            </el-form-item>
            <el-form-item :label="$t('hrmViews.runConfirm.timeoutSeconds')">
                <el-input-number v-model="form.timeoutSeconds" :min="30" :max="21600" :step="60" />
                <HintIcon :content="$t('hrmViews.runConfirm.timeoutHint')" />
            </el-form-item>
            <el-alert
                :title="isDebug
                    ? $t('hrmViews.runConfirm.debugTip')
                    : $t('hrmViews.runConfirm.runTip')"
                :type="isDebug ? 'warning' : 'info'"
                :closable="false"
            />
            <el-alert
                v-if="form.manualLoginEnabled"
                :title="$t('hrmViews.runConfirm.manualLoginTip')"
                type="warning"
                :closable="false"
            />
        </el-form>
        <template #footer>
            <el-button @click="visible = false">{{ $t('hrmViews.common.cancel') }}</el-button>
            <el-button :type="isDebug ? 'warning' : 'primary'" :loading="running" @click="startRun">
                {{ isDebug ? $t('hrmViews.runConfirm.startDebug') : $t('hrmViews.runConfirm.startRun') }}
            </el-button>
        </template>
    </el-dialog>
</template>

<script setup name="ConfigRunConfirmDialog">
import { ref, reactive, computed, watch, h } from "vue";
import { ElMessage, ElTooltip, ElIcon } from "element-plus";
import { QuestionFilled } from "@element-plus/icons-vue";
import { useI18n } from "vue-i18n";
import { createRun, listVersions, listVersionStages } from "@/api/hrm/configuration_task";
import AgentSelect from "@/components/common/AgentSelect.vue";
import { ensureAgentOptions } from "@/components/common/useAgentOptions";

const { t } = useI18n();

const props = defineProps({
    modelValue: Boolean,
    task: Object,
    // 调试模式：传入草稿版本（含 versionId/versionNo）后按调试运行发起。
    debugVersion: Object
});
const emit = defineEmits(["update:modelValue", "started"]);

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
const browserOverrideOptions = computed(() => [
    { label: t("hrmViews.runConfirm.followVersion"), value: "inherit" },
    { label: t("hrmViews.runConfirm.browserChromium"), value: "chromium" },
    { label: t("hrmViews.runConfirm.browserChrome"), value: "chrome" },
    { label: t("hrmViews.runConfirm.browserEdge"), value: "msedge" },
    { label: t("hrmViews.runConfirm.browserFirefox"), value: "firefox" }
]);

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
    const current = item.versionId === props.task?.currentVersionId ? t("hrmViews.runConfirm.current") : "";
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
            label: `${item.stageName || item.stage_key}（${item.mode}，${(item.stepIds || item.step_ids || []).length} ${t("hrmViews.runConfirm.stepsUnit")}）`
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
            ElMessage.success(t("hrmViews.runConfirm.browserReady"));
        } else {
            ElMessage.success(t("hrmViews.runConfirm.runStarted"));
        }
        emit("started", res.data);
    } catch (e) {
        ElMessage.error(e.message || t("hrmViews.runConfirm.runFailed"));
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
            ElMessage.success(t("hrmViews.runConfirm.browserReady"));
        } else {
            ElMessage.success(t("hrmViews.runConfirm.debugStarted"));
        }
        emit("started", res.data);
    } catch (e) {
        ElMessage.error(e.message || t("hrmViews.runConfirm.debugStartFailed"));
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
