<template>
    <el-drawer
        :model-value="modelValue"
        title="版本管理"
        size="70%"
        append-to-body
        @update:model-value="$emit('update:modelValue', $event)"
    >
        <div v-if="task">
            <div class="toolbar mb8">
                <el-button type="primary" icon="Plus" @click="createDraft">新建草稿</el-button>
                <el-button icon="Refresh" @click="loadVersions">刷新</el-button>
            </div>

            <el-table v-loading="loading" :data="versions" border>
                <el-table-column label="版本号" width="90">
                    <template #default="{ row }">v{{ row.versionNo }}</template>
                </el-table-column>
                <el-table-column label="状态" width="110">
                    <template #default="{ row }">
                        <el-tag :type="statusType(row.status)">{{ statusLabel(row.status) }}</el-tag>
                    </template>
                </el-table-column>
                <el-table-column label="起始URL" prop="startUrl" min-width="200" show-overflow-tooltip />
                <el-table-column label="输入绑定" min-width="160">
                    <template #default="{ row }">
                        <span v-if="bindingSummary(row)">{{ bindingSummary(row) }}</span>
                        <span v-else class="text-muted">无</span>
                    </template>
                </el-table-column>
                <el-table-column label="发布人" prop="publishBy" width="100" />
                <el-table-column label="发布时间" prop="publishTime" width="160" />
                <el-table-column label="操作" width="300" fixed="right">
                    <template #default="{ row }">
                        <el-button link type="primary" icon="View" @click="openEditor(row)">编辑</el-button>
                        <el-button
                            v-if="row.status === 'DRAFT'"
                            link
                            type="success"
                            icon="Upload"
                            @click="publish(row)"
                        >发布</el-button>
                        <el-button link type="primary" icon="CopyDocument" @click="copyVersionRow(row)">复制</el-button>
                        <el-button
                            v-if="row.status === 'PUBLISHED'"
                            link
                            type="warning"
                            icon="RefreshLeft"
                            @click="unpublish(row)"
                        >撤销发布</el-button>
                        <el-button
                            v-if="row.status === 'PUBLISHED'"
                            link
                            type="danger"
                            icon="CircleClose"
                            @click="deprecate(row)"
                        >废弃</el-button>
                        <el-button
                            v-if="row.status === 'DRAFT'"
                            link
                            type="danger"
                            icon="Delete"
                            @click="remove(row)"
                        >删除</el-button>
                        <el-button link type="warning" icon="SetUp" @click="openStages(row)">阶段</el-button>
                    </template>
                </el-table-column>
            </el-table>

            <!-- 版本编辑器：append-to-body 挂到 body，弹窗与遮罩覆盖整个窗口而非局限在抽屉内 -->
            <el-dialog
                v-model="editorVisible"
                :title="`编辑版本 v${editing?.versionNo || ''}`"
                width="72%"
                top="5vh"
                destroy-on-close
                append-to-body
                class="version-editor-dialog"
            >
                <el-alert
                    v-if="editing && editing.status !== 'DRAFT'"
                    title="当前版本已发布/已废弃，内容仅可查看且不能保存；如需修改请复制为新草稿后编辑"
                    type="info"
                    :closable="false"
                    class="mb8"
                />
                <el-form label-width="110px">
                    <el-row :gutter="16">
                        <el-col :span="12">
                            <el-form-item label="起始URL" required>
                                <el-input v-model="editorForm.startUrl" placeholder="https://..." />
                            </el-form-item>
                        </el-col>
                        <el-col :span="6">
                            <el-form-item label="浏览器">
                                <el-select v-model="editorForm.browserName">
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
                            <el-form-item label="无头模式">
                                <el-switch v-model="editorForm.headless" />
                            </el-form-item>
                        </el-col>
                    </el-row>
                    <el-form-item label="凭证绑定">
                        <el-select
                            v-model="editorForm.credentialBindingId"
                            placeholder="统一凭证的浏览器状态绑定，可留空"
                            clearable
                            filterable
                            style="width: 100%"
                        >
                            <el-option
                                v-for="item in credentialOptions"
                                :key="item.bindingId"
                                :label="`${item.bindingName}（${item.credentialName || '-'}）`"
                                :value="item.bindingId"
                            />
                        </el-select>
                    </el-form-item>
                    <el-form-item label="步骤">
                        <!-- 步骤编辑复用公共组件 WebStepEditor（可视化表格 + 高级 JSON + 步骤详情弹窗），
                             与用例管理共用同一交互与样式；版本步骤不落指纹，隐藏指纹字段。 -->
                        <WebStepEditor
                            ref="stepEditorRef"
                            :steps="editorSteps"
                            :show-fingerprint="false"
                            :table-max-height="null"
                            :upload-resource-agent-code="task?.agentCode || ''"
                        />
                    </el-form-item>
                    <el-form-item>
                        <template #label>
                            <span class="form-label-with-help">
                                输入绑定
                                <PromptButton
                                    title="输入绑定怎么填写"
                                    width="470"
                                    placement="top-start"
                                    class="field-help"
                                >
                                    <div>用于在<b>运行时</b>给步骤参数提供取值，键与步骤参数中的 <code>fileKey</code> 对应（也可用于其他运行时输入）。步骤里已直接选择文件时无需在此重复设置；两者同时存在时输入绑定优先（运行时覆盖步骤所选文件）。</div>
                                    <div>值是资源 ID 数组：在下拉中选择（已按任务执行 Agent 过滤 READY 资源），也可以手输 ID。每个键最多绑定 20 个资源，不能填写 Agent 本地绝对路径。</div>
                                    <div>注意：输入绑定只承载"运行时换文件"，普通固定参数（如 <code>venderId=1</code>）请放在「版本变量」中，步骤参数用 <code>${'{'}变量名{'}'}</code> 引用。</div>
                                    <div>资源必须已上传、状态为 READY，且属于任务执行 Agent；运行时服务端会再次校验。</div>
                                </PromptButton>
                            </span>
                        </template>
                        <template v-if="!bindingAdvanced">
                            <div
                                v-for="(rowItem, index) in bindingRows"
                                :key="index"
                                class="binding-row"
                            >
                                <el-select
                                    v-model="rowItem.key"
                                    filterable
                                    allow-create
                                    default-first-option
                                    placeholder="键（fileKey）"
                                    class="binding-key"
                                >
                                    <el-option
                                        v-for="keyOption in bindingKeyOptions"
                                        :key="keyOption"
                                        :label="keyOption"
                                        :value="keyOption"
                                    />
                                </el-select>
                                <el-select
                                    v-model="rowItem.ids"
                                    multiple
                                    filterable
                                    allow-create
                                    collapse-tags
                                    collapse-tags-tooltip
                                    placeholder="资源（下拉选择或手输 ID）"
                                    class="binding-ids"
                                    @visible-change="(visible) => visible && loadBindingResourceOptions()"
                                >
                                    <el-option
                                        v-for="item in bindingResourceOptions"
                                        :key="item.resourceId"
                                        :label="item.label"
                                        :value="item.resourceId"
                                    />
                                </el-select>
                                <el-button
                                    icon="Delete"
                                    circle
                                    text
                                    type="danger"
                                    @click="removeBindingRow(index)"
                                />
                            </div>
                            <div class="binding-toolbar">
                                <el-button icon="Plus" text type="primary" @click="addBindingRow">添加绑定</el-button>
                                <el-link
                                    type="primary"
                                    :underline="false"
                                    class="binding-mode-link"
                                    @click="toggleBindingAdvanced"
                                >高级 JSON</el-link>
                            </div>
                        </template>
                        <template v-else>
                            <el-input
                                v-model="bindingsText"
                                type="textarea"
                                :rows="4"
                                placeholder='fileKey 到资源ID数组，如 {"price_tag": ["900000000000001"]}'
                            />
                            <div class="binding-toolbar">
                                <el-link
                                    type="primary"
                                    :underline="false"
                                    class="binding-mode-link"
                                    @click="toggleBindingAdvanced"
                                >结构化编辑</el-link>
                            </div>
                        </template>
                    </el-form-item>
                    <el-form-item>
                        <template #label>
                            <span class="form-label-with-help">
                                版本变量
                                <PromptButton
                                    title="版本变量怎么使用"
                                    width="470"
                                    placement="top-start"
                                    class="field-help"
                                >
                                    <div>用于本版本运行时的变量值。步骤中的 <code>${store.id}</code> 或 <code>&#123;&#123;store.id&#125;&#125;</code> 会从运行变量中查找对应名称。</div>
                                    <div>任务变量先作为基础值，版本变量后合并；同名顶层变量以版本变量为准，适合保存本版本专用值或覆盖任务默认值。</div>
                                    <div>当前建议使用扁平键名，例如 <code>{"store.id": "2625868"}</code>，以确保与占位符名称直接匹配。已发布版本不可直接修改，修改变量请创建新草稿并重新发布。</div>
                                </PromptButton>
                            </span>
                        </template>
                        <el-input v-model="versionVariablesText" type="textarea" :rows="3" placeholder='JSON 对象，例如 {"store.id": "2625868"}' />
                    </el-form-item>
                </el-form>
                <template #footer>
                    <el-button @click="editorVisible = false">取消</el-button>
                    <!-- 调试运行：仅草稿可用；保存草稿后按当前内容直接发起一次调试运行，
                         元素定位等需要反复试跑的场景不用再复制新版本。 -->
                    <el-button
                        v-if="editing && editing.status === 'DRAFT'"
                        type="warning"
                        plain
                        icon="VideoPlay"
                        :loading="debugRunning"
                        @click="saveVersionAndDebug"
                    >保存并调试运行</el-button>
                    <el-button
                        type="primary"
                        :loading="saving"
                        :disabled="!editing || editing.status !== 'DRAFT'"
                        @click="saveVersion"
                    >保存草稿</el-button>
                </template>
            </el-dialog>

            <!-- 调试运行选项弹窗：补充运行参数（Agent/超时/登录/凭证回写等），
                 草稿有阶段切分时支持勾选部分阶段试跑 -->
            <el-dialog
                v-model="debugDialogVisible"
                title="调试运行"
                width="560px"
                append-to-body
                @closed="onDebugDialogClosed"
            >
                <el-alert
                    title="将真实执行步骤与外站操作；WRITE 阶段仍需审批。调试记录可在「运行记录」按类型筛选查看。"
                    type="warning"
                    :closable="false"
                    class="mb8"
                />
                <template v-if="debugStageOptions.length">
                    <el-form-item label="试跑范围" label-width="120px">
                        <el-radio-group v-model="debugScope">
                            <el-radio value="all">全部阶段（{{ debugStageOptions.length }} 个）</el-radio>
                            <el-radio value="selected">按阶段试跑</el-radio>
                        </el-radio-group>
                    </el-form-item>
                    <el-form-item v-if="debugScope === 'selected'" label="选择阶段" label-width="120px">
                        <el-checkbox-group v-model="debugSelectedKeys">
                            <div v-for="item in debugStageOptions" :key="item.key" class="debug-stage-row">
                                <el-checkbox :value="item.key">{{ item.label }}</el-checkbox>
                            </div>
                        </el-checkbox-group>
                    </el-form-item>
                </template>
                <el-alert
                    v-else
                    title="当前草稿未切分阶段，将执行全部步骤。如需按阶段试跑，请先点「阶段」切分阶段。"
                    type="info"
                    :closable="false"
                    class="mb8"
                />
                <el-form label-width="120px">
                    <el-form-item label="执行Agent">
                        <el-select
                            v-model="debugForm.agentCode"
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
                    <el-form-item label="浏览器">
                        <el-select v-model="debugForm.browserName" style="width: 100%">
                            <el-option
                                v-for="item in browserOverrideOptions"
                                :key="item.value"
                                :label="item.label"
                                :value="item.value"
                            />
                        </el-select>
                    </el-form-item>
                    <el-form-item label="无头模式">
                        <el-select v-model="debugForm.headlessMode" style="width: 100%">
                            <el-option label="跟随版本" value="inherit" />
                            <el-option label="有头（显示浏览器窗口）" :value="false" />
                            <el-option label="无头（不显示窗口）" :value="true" />
                        </el-select>
                    </el-form-item>
                    <el-form-item label="手动登录">
                        <el-switch v-model="debugForm.manualLoginEnabled" />
                    </el-form-item>
                    <el-form-item v-if="debugForm.manualLoginEnabled" label="登录等待(秒)">
                        <el-input-number v-model="debugForm.manualLoginWaitSec" :min="1" :max="3600" />
                    </el-form-item>
                    <el-form-item label="失败策略">
                        <el-radio-group v-model="debugForm.failureStrategy">
                            <el-radio value="continue">继续执行（推荐调试用）</el-radio>
                            <el-radio value="stop">失败后停止</el-radio>
                        </el-radio-group>
                    </el-form-item>
                    <el-form-item label="回写凭证">
                        <el-switch v-model="debugForm.writebackCredentialEnabled" />
                    </el-form-item>
                    <el-form-item label="强制刷新登录态">
                        <el-switch v-model="debugForm.forceRefreshSeedState" />
                    </el-form-item>
                    <el-form-item label="超时(秒)">
                        <el-input-number v-model="debugForm.timeoutSeconds" :min="30" :max="21600" :step="60" />
                    </el-form-item>
                </el-form>
                <template #footer>
                    <el-button @click="debugDialogVisible = false">取消</el-button>
                    <el-button
                        type="warning"
                        :loading="debugRunning"
                        :disabled="debugScope === 'selected' && !debugSelectedKeys.length"
                        @click="submitDebugRun"
                    >开始调试</el-button>
                </template>
            </el-dialog>

            <!-- 阶段切分 -->
            <StageEditor v-model="stageVisible" :version="stageVersion" />
        </div>
        <el-empty v-else description="请选择任务" />
    </el-drawer>
</template>

<script setup name="ConfigVersionDrawer">
import { ref, reactive, computed, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import StageEditor from "./StageEditor.vue";
import WebStepEditor from "@/components/hrm/case/webcase/components/WebStepEditor.vue";
import PromptButton from "@/components/PromptButton/index.vue";
import { browserOptions } from "@/components/hrm/case/webcase/utils/shared.js";
import { listWebCredentialOptions } from "../composables/recordingOptions.js";
import { useAgentOptions } from "../composables/useAgentOptions";
import {
    listVersions,
    createVersion,
    updateVersion,
    publishVersion,
    copyVersion,
    deleteVersion,
    deprecateVersion,
    unpublishVersion,
    listResources,
    createRun,
    listVersionStages
} from "@/api/hrm/configuration_task";

const props = defineProps({ modelValue: Boolean, task: Object });
const emit = defineEmits(["update:modelValue", "published", "debug-run-started"]);

const loading = ref(false);
const saving = ref(false);
// 调试运行提交中状态：保存草稿成功后按当前草稿内容发起 debug 运行。
const debugRunning = ref(false);
// 调试运行选项弹窗：阶段选项/试跑范围/勾选的 stage_key 列表。
const debugDialogVisible = ref(false);
const debugStageOptions = ref([]);
const debugScope = ref("all");
const debugSelectedKeys = ref([]);
// 调试运行的运行级参数：与正式运行确认弹窗（RunConfirmDialog）字段对齐，
// Agent/浏览器/无头/手动登录/失败策略/回写凭证/超时等均可按本次调试覆盖。
const debugForm = reactive({
    agentCode: "",
    browserName: "inherit",
    headlessMode: "inherit",
    manualLoginEnabled: false,
    manualLoginWaitSec: 120,
    failureStrategy: "continue",
    writebackCredentialEnabled: false,
    forceRefreshSeedState: false,
    timeoutSeconds: 1800
});
// 浏览器覆盖选项：与运行确认弹窗同源语义；首项"跟随版本"不传值。
const browserOverrideOptions = [
    { label: "跟随版本", value: "inherit" },
    { label: "Chromium（内置内核）", value: "chromium" },
    { label: "Chrome（需系统已装）", value: "chrome" },
    { label: "Microsoft Edge（需系统已装）", value: "msedge" },
    { label: "Firefox（内置内核）", value: "firefox" }
];
// Agent 选项：模块级单例，与任务/运行/定时弹窗共享同一份列表。
const { agentOptions, ensureAgentOptions, agentsLoading } = useAgentOptions();
const versions = ref([]);
// 凭证绑定选项：统一凭证的 web_case + playwright_storage 投影，弹窗打开时加载。
const credentialOptions = ref([]);
const editorVisible = ref(false);
const stageVisible = ref(false);
const stageVersion = ref(null);
const editing = ref(null);
const editorForm = reactive({ startUrl: "", browserName: "chromium", headless: false, credentialBindingId: "" });
const bindingsText = ref("{}");

// ---------- 输入绑定结构化编辑 ----------
// 结构化模式按行动维护"键(fileKey) → 资源ID数组"，保存时序列化为 inputBindings JSON；
// 高级 JSON 模式保留手写能力，两种模式共享 bindingsText 作为数据源。
const bindingRows = ref([]);
const bindingAdvanced = ref(false);
const bindingResourceOptions = ref([]);

// 键建议：自动收集当前版本步骤里所有 upload_file 的 fileKey，允许自定义键
const bindingKeyOptions = computed(() => {
    const keys = new Set();
    for (const step of editorSteps.value || []) {
        if (step?.actionType !== "upload_file") continue;
        const key = `${step.params?.fileKey ?? ""}`.trim();
        if (key) keys.add(key);
    }
    return Array.from(keys);
});

function addBindingRow() {
    bindingRows.value.push({ key: "", ids: [] });
}

function removeBindingRow(index) {
    bindingRows.value.splice(index, 1);
}

function toggleBindingAdvanced() {
    if (!bindingAdvanced.value) {
        // 结构化 → 高级 JSON：以当前行为准序列化
        bindingsText.value = JSON.stringify(buildBindingsFromRows(), null, 2);
        bindingAdvanced.value = true;
        return;
    }
    // 高级 JSON → 结构化：解析当前文本，非法则留在高级模式
    try {
        syncRowsFromBindings(JSON.parse(bindingsText.value || "{}"));
        bindingAdvanced.value = false;
    } catch {
        ElMessage.warning("当前 JSON 不是合法对象，无法切换到结构化编辑");
    }
}

function syncRowsFromBindings(bindings) {
    const source = bindings && typeof bindings === "object" && !Array.isArray(bindings) ? bindings : {};
    bindingRows.value = Object.entries(source).map(([key, ids]) => ({
        key: `${key ?? ""}`.trim(),
        ids: Array.isArray(ids) ? ids.map((item) => `${item ?? ""}`.trim()).filter(Boolean) : []
    }));
}

function buildBindingsFromRows() {
    const result = {};
    for (const rowItem of bindingRows.value) {
        const key = `${rowItem.key || ""}`.trim();
        const ids = (rowItem.ids || []).map((item) => `${item ?? ""}`.trim()).filter(Boolean);
        if (!key || !ids.length) continue;
        result[key] = ids;
    }
    return result;
}

async function loadBindingResourceOptions() {
    const agentCode = `${props.task?.agentCode || ""}`.trim();
    if (!agentCode || bindingResourceOptions.value.length) return;
    try {
        const response = await listResources({ agentCode, status: "READY", limit: 200 });
        const rows = Array.isArray(response.data) ? response.data : [];
        bindingResourceOptions.value = rows.map((item) => ({
            resourceId: item.resourceId,
            label: `${item.originalFileName} · ${formatBindingSize(item.fileSize)} · ${shortBindingId(item.resourceId)}`
        }));
    } catch (e) {
        bindingResourceOptions.value = [];
    }
}

function shortBindingId(value) {
    const text = String(value || "");
    return text.length > 10 ? `${text.slice(0, 6)}…${text.slice(-4)}` : text;
}

function formatBindingSize(size) {
    const value = Number(size) || 0;
    if (value < 1024) return `${value}B`;
    if (value < 1024 * 1024) return `${(value / 1024).toFixed(1)}KB`;
    return `${(value / 1024 / 1024).toFixed(2)}MB`;
}
const versionVariablesText = ref("{}");
// 步骤编辑交给公共组件 WebStepEditor：可视化表格与 JSON 双模式都在组件内部，
// 保存前调用其 flush() 应用 JSON 编辑，步骤数据始终以 editorSteps 数组为准。
const editorSteps = ref([]);
const stepEditorRef = ref(null);

watch(
    () => [props.modelValue, props.task?.taskId],
    ([visible]) => {
        if (visible && props.task) {
            loadVersions();
            listWebCredentialOptions()
                .then((rows) => (credentialOptions.value = rows))
                .catch(() => (credentialOptions.value = []));
        }
    },
    { immediate: true }
);

async function loadVersions() {
    if (!props.task) return;
    loading.value = true;
    try {
        const res = await listVersions(props.task.taskId);
        versions.value = res.data || [];
    } catch (e) {
        ElMessage.error(e.message || "版本列表查询失败");
    } finally {
        loading.value = false;
    }
}

async function createDraft() {
    try {
        await ElMessageBox.confirm("以空步骤创建新的版本草稿？", "新建草稿", { type: "info" });
    } catch {
        return;
    }
    try {
        await createVersion(props.task.taskId, {
            startUrl: "https://example.invalid/",
            browserName: "chromium",
            headless: true,
            steps: [],
            inputBindings: {}
        });
        ElMessage.success("草稿已创建，请编辑后发布");
        loadVersions();
    } catch (e) {
        ElMessage.error(e.message || "创建草稿失败");
    }
}

function bindingSummary(row) {
    const entries = Object.entries(row.inputBindings || {});
    if (!entries.length) return "";
    return entries.map(([key, ids]) => `${key}(${ids.length})`).join(", ");
}

function statusType(status) {
    return { DRAFT: "info", PUBLISHED: "success", DEPRECATED: "danger" }[status] || "info";
}

function statusLabel(status) {
    return { DRAFT: "草稿", PUBLISHED: "已发布", DEPRECATED: "已废弃" }[status] || status;
}

function openEditor(row) {
    editing.value = row;
    Object.assign(editorForm, {
        startUrl: row.startUrl,
        browserName: row.browserName,
        headless: row.headless,
        credentialBindingId: row.credentialBindingId
    });
    // 可视化表格用独立数组持有步骤（WebStepEditor 打开时自动初始化 JSON 文本与选中行）。
    editorSteps.value = Array.isArray(row.steps) ? [...row.steps] : [];
    bindingsText.value = JSON.stringify(row.inputBindings || {}, null, 2);
    syncRowsFromBindings(row.inputBindings);
    bindingAdvanced.value = false;
    versionVariablesText.value = JSON.stringify(row.variables || {}, null, 2);
    editorVisible.value = true;
}

async function saveVersion() {
    if (!editing.value) return false;
    // 版本快照不可变原则：仅草稿可保存；已发布/已废弃版本弹窗只作查看。
    if (editing.value.status !== "DRAFT") {
        ElMessage.warning("仅草稿版本可编辑保存；如需修改请复制为新草稿");
        return false;
    }
    // 保存前应用 JSON Tab 的编辑（不在 JSON Tab 时直接通过），失败则中止保存。
    if (!stepEditorRef.value?.flush()) {
        return false;
    }
    let bindings, variables;
    if (bindingAdvanced.value) {
        // 高级 JSON 模式：直接解析文本
        try {
            bindings = JSON.parse(bindingsText.value || "{}");
        } catch {
            ElMessage.warning("输入绑定必须是合法 JSON 对象");
            return false;
        }
    } else {
        // 结构化模式：按行动态表序列化（空键或空资源的行忽略）
        bindings = buildBindingsFromRows();
    }
    try {
        variables = JSON.parse(versionVariablesText.value || "{}");
    } catch {
        ElMessage.warning("版本变量必须是合法 JSON 对象");
        return false;
    }
    saving.value = true;
    try {
        await updateVersion(editing.value.versionId, {
            startUrl: editorForm.startUrl,
            browserName: editorForm.browserName,
            headless: editorForm.headless,
            // clearable 清空后为空串，后端 normalize 为空即"未绑定凭证"。
            credentialBindingId: editorForm.credentialBindingId || "",
            steps: editorSteps.value,
            inputBindings: bindings,
            variables
        });
        ElMessage.success("草稿已保存");
        loadVersions();
        return true;
    } catch (e) {
        ElMessage.error(e.message || "保存失败");
        return false;
    } finally {
        saving.value = false;
    }
}

// 保存草稿后打开调试运行选项：草稿有阶段切分时可勾选部分阶段试跑，否则全量执行。
// 调试运行 trigger_type=debug，与正式运行区分，记录保留在运行列表（可筛选），
// 草稿删除时随草稿级联删除。
async function saveVersionAndDebug() {
    if (!editing.value) return;
    const saved = await saveVersion();
    if (!saved) return;
    // Agent 选项预加载（模块级单例，失败静默由提交时报错兜底）。
    ensureAgentOptions().catch(() => {});
    // 拉取版本阶段定义，决定是否提供"按阶段试跑"选项；拉取失败按无阶段处理（全量执行）。
    let stageOptions = [];
    try {
        const res = await listVersionStages(editing.value.versionId);
        stageOptions = (res.data || []).map((item) => ({
            key: item.stageKey || item.stage_key,
            label: `${item.stageName || item.stage_key}（${item.mode}，${(item.stepIds || item.step_ids || []).length} 步）`
        }));
    } catch {
        stageOptions = [];
    }
    debugStageOptions.value = stageOptions;
    debugScope.value = "all";
    debugSelectedKeys.value = [];
    debugDialogVisible.value = true;
}

// 确认发起调试运行：携带运行级参数（Agent/浏览器/无头/登录/回写/超时），
// 全部阶段或勾选阶段（onlyStageKeys 仅调试运行可用）。
async function submitDebugRun() {
    if (!editing.value) return;
    const onlyStageKeys = debugScope.value === "selected" ? [...debugSelectedKeys.value] : [];
    const scopeText = onlyStageKeys.length
        ? `阶段：${onlyStageKeys.join("、")}`
        : "全部步骤";
    try {
        await ElMessageBox.confirm(
            `按草稿 v${editing.value.versionNo} 当前保存的内容发起调试运行（${scopeText}）？将真实执行外站操作（WRITE 阶段仍需审批）。`,
            "调试运行",
            { type: "warning" }
        );
    } catch {
        return;
    }
    debugRunning.value = true;
    try {
        const res = await createRun(props.task.taskId, {
            versionNo: editing.value.versionNo,
            triggerType: "debug",
            debugRun: true,
            // 运行级参数：Agent 留空走任务默认；浏览器/无头"跟随版本"时不传。
            agentCode: debugForm.agentCode || undefined,
            browserName: debugForm.browserName !== "inherit" ? debugForm.browserName : undefined,
            headless: debugForm.headlessMode !== "inherit" ? debugForm.headlessMode : undefined,
            manualLoginEnabled: debugForm.manualLoginEnabled,
            manualLoginWaitSec: debugForm.manualLoginWaitSec,
            failureStrategy: debugForm.failureStrategy,
            writebackCredentialEnabled: debugForm.writebackCredentialEnabled,
            forceRefreshSeedState: debugForm.forceRefreshSeedState,
            timeoutSeconds: debugForm.timeoutSeconds,
            ...(onlyStageKeys.length ? { onlyStageKeys } : {})
        });
        ElMessage.success(res?.msg || "调试运行已创建，执行中；请到运行记录查看进度和结果");
        debugDialogVisible.value = false;
        editorVisible.value = false;
        emit("debug-run-started", res.data || null);
    } catch (e) {
        ElMessage.error(e.message || "调试运行发起失败");
    } finally {
        debugRunning.value = false;
    }
}

function onDebugDialogClosed() {
    // 关闭弹窗后清理勾选状态，下次打开默认全量；运行参数保留上次输入便于连续调试。
    debugSelectedKeys.value = [];
    debugScope.value = "all";
}

async function publish(row) {
    try {
        await ElMessageBox.confirm(
            `发布 v${row.versionNo} 后不可修改，且将成为任务当前版本。确认发布？`,
            "发布版本",
            { type: "warning" }
        );
    } catch {
        return;
    }
    try {
        await publishVersion(row.versionId);
        ElMessage.success("版本发布成功");
        loadVersions();
        emit("published");
    } catch (e) {
        ElMessage.error(e.message || "发布失败");
    }
}

// 复制任意版本为新草稿：步骤/绑定/变量/阶段切分一并复制，新版本号自动递增。
async function copyVersionRow(row) {
    try {
        const res = await copyVersion(row.versionId);
        ElMessage.success(res?.msg || `已复制为新草稿 v${row.versionNo}`);
        loadVersions();
    } catch (e) {
        ElMessage.error(e.message || "复制失败");
    }
}

// 删除草稿：仅草稿可删，后端校验无运行记录引用。
async function remove(row) {
    try {
        await ElMessageBox.confirm(
            `确定删除草稿 v${row.versionNo}？删除后不可恢复。`,
            "删除草稿",
            { type: "warning" }
        );
    } catch {
        return;
    }
    try {
        await deleteVersion(row.versionId);
        ElMessage.success("草稿已删除");
        loadVersions();
    } catch (e) {
        ElMessage.error(e.message || "删除失败");
    }
}

// 废弃已发布版本：下架不可再运行，历史运行保留追溯；当前版本指针自动回退。
async function deprecate(row) {
    try {
        await ElMessageBox.confirm(
            `废弃后 v${row.versionNo} 不可再发起运行，历史运行记录保留可追溯。确定废弃？`,
            "废弃版本",
            { type: "warning" }
        );
    } catch {
        return;
    }
    try {
        await deprecateVersion(row.versionId);
        ElMessage.success("版本已废弃");
        loadVersions();
    } catch (e) {
        ElMessage.error(e.message || "废弃失败");
    }
}

// 撤销发布：回退为草稿继续编辑；已有运行记录的版本会被后端拒绝（改用废弃+复制）。
async function unpublish(row) {
    try {
        await ElMessageBox.confirm(
            `撤销发布后 v${row.versionNo} 将回到草稿状态并可以继续编辑。确定撤销发布？`,
            "撤销发布",
            { type: "warning" }
        );
    } catch {
        return;
    }
    try {
        await unpublishVersion(row.versionId);
        ElMessage.success("已撤销发布，可继续编辑");
        loadVersions();
    } catch (e) {
        ElMessage.error(e.message || "撤销发布失败");
    }
}

function openStages(row) {
    stageVersion.value = row;
    stageVisible.value = true;
}
</script>

<style lang="scss" scoped>
.form-label-with-help {
    display: inline-flex;
    align-items: center;
    gap: 4px;
}

/* 调试运行弹窗：阶段勾选行纵向排列 */
.debug-stage-row {
    display: block;
    margin-bottom: 4px;
}

/* 输入绑定结构化编辑：键 + 资源多选 + 删除按钮 一行 */
.binding-row {
    display: flex;
    align-items: center;
    gap: 8px;
    width: 100%;
    margin-bottom: 8px;

    .binding-key {
        width: 220px;
        flex-shrink: 0;
    }

    .binding-ids {
        flex: 1;
        min-width: 0;
    }
}

.binding-toolbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    width: 100%;
    margin-top: 2px;
}

.binding-mode-link {
    font-size: 12px;
}

.field-help {
    vertical-align: middle;
}


.toolbar {
    display: flex;
    gap: 8px;
}
/* 步骤编辑区：公共组件 WebStepEditor 占满表单宽度。 */
:deep(.web-step-editor) {
    width: 100%;
}
</style>

<style lang="scss">
/* 版本编辑弹窗（append-to-body 后 scoped 样式无法命中）：
   dialog body 作为唯一的竖向滚动容器（footer 固定在外），滚动可达全部内容，
   避免与表格内部滚动条叠加出现两个竖向滚动条。 */
.version-editor-dialog .el-dialog__body {
    max-height: calc(100vh - 180px);
    overflow-y: auto;
}
</style>
