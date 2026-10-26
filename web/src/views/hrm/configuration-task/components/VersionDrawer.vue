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
                <el-table-column label="操作" width="340" fixed="right">
                    <template #default="{ row }">
                        <el-button link type="primary" icon="View" @click="openEditor(row)">编辑</el-button>
                        <el-button
                            v-if="row.status === 'DRAFT'"
                            link
                            type="success"
                            icon="Upload"
                            @click="publish(row)"
                        >发布</el-button>
                        <!-- 列表直接发起调试：无需打开编辑器，复用运行确认弹窗的调试模式 -->
                        <el-button
                            v-if="row.status === 'DRAFT'"
                            link
                            type="warning"
                            icon="VideoPlay"
                            @click="debugFromList(row)"
                        >调试</el-button>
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
                <!-- 片段引用状态：片段更新后不自动同步，这里提示过期引用并支持逐个刷新/解除 -->
                <el-alert v-if="outdatedFragmentRefs.length" type="warning" :closable="false" class="mb8">
                    <template #title>
                        <span>
                            有 {{ outdatedFragmentRefs.length }} 个片段引用已过期（片段内容更新后需手动刷新）：
                            <template v-for="(refItem, index) in outdatedFragmentRefs" :key="refItem.stageKey">
                                <span v-if="index > 0">、</span>
                                <b>{{ refItem.stageName || refItem.stageKey }}</b>
                                <el-button link type="primary" size="small" @click="handleRefreshFragmentRef(refItem)">刷新</el-button>
                                <el-button link type="info" size="small" @click="handleDetachFragmentRef(refItem)">解除引用</el-button>
                            </template>
                        </span>
                    </template>
                </el-alert>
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
                        <div v-if="editing && editing.status === 'DRAFT'" class="fragment-toolbar mb8">
                            <el-button type="primary" plain icon="DocumentCopy" size="small" @click="openInsertFragmentDialog">插入片段</el-button>
                            <el-button type="success" plain icon="Star" size="small" @click="openCreateFragmentDialog">沉淀为片段</el-button>
                            <span class="fragment-toolbar-hint">插入片段：把复用片段展开为新阶段；沉淀为片段：把当前版本的某个阶段保存为可复用片段</span>
                        </div>
                        <!-- 完整步骤列表（真实执行顺序）：归属阶段的步骤在其第一个成员前
                             显示可展开/收起的阶段头行（由 WebStepEditor 按 stageGroups 渲染），
                             未分组步骤按真实位置穿插显示；分组内步骤与普通步骤一样可直接编辑。
                             无阶段切分时 stageGroups 为空，显示与旧视图完全一致。 -->
                        <el-alert
                            v-if="editorStages.length"
                            :title="`已按阶段分组展示：${editorStages.length} 个阶段（点击阶段行可展开/收起，阶段顺序在「阶段」编辑器中调整，保存后同步调整步骤执行顺序）。表格行顺序即真实运行执行顺序。`"
                            type="info"
                            :closable="false"
                            class="mb8"
                        />
                        <!-- 步骤编辑复用公共组件 WebStepEditor（可视化表格 + 高级 JSON + 步骤详情弹窗），
                             与用例管理共用同一交互与样式；版本步骤不落指纹，隐藏指纹字段。
                             stageGroups 传入阶段归属元数据，表格内插入阶段分组头行。 -->
                        <WebStepEditor
                            ref="stepEditorRef"
                            :steps="editorSteps"
                            :stage-groups="editorStages"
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

            <!-- 调试运行弹窗：复用运行确认弹窗的调试模式（运行参数/试跑范围在同一弹窗内） -->
            <RunConfirmDialog
                v-model="debugDialogVisible"
                :task="task"
                :debug-version="debugVersion"
                @started="handleDebugStarted"
            />

            <!-- 阶段切分 -->
            <StageEditor v-model="stageVisible" :version="stageVersion" />

            <!-- 插入片段：选择片段 + 阶段标识 + 变量覆盖，提交后片段步骤展开为新阶段 -->
            <el-dialog
                v-model="fragmentInsertVisible"
                title="插入片段"
                width="620px"
                append-to-body
                :close-on-click-modal="false"
            >
                <el-form label-width="100px">
                    <el-form-item label="选择片段" required>
                        <el-select
                            v-model="fragmentInsertForm.fragmentId"
                            filterable
                            placeholder="选择要插入的片段"
                            style="width: 100%"
                            @change="onInsertFragmentChange"
                        >
                            <el-option
                                v-for="item in fragmentOptions"
                                :key="item.fragmentId"
                                :label="`${item.fragmentName}（${(item.steps || []).length}步 · ${modeLabel(item.mode)}）`"
                                :value="item.fragmentId"
                                :disabled="item.status !== 'ACTIVE'"
                            >
                                <span>{{ item.fragmentName }}</span>
                                <span class="fragment-option-meta">{{ (item.steps || []).length }}步 · {{ item.category || '未分类' }}</span>
                            </el-option>
                        </el-select>
                    </el-form-item>
                    <el-form-item v-if="insertFragmentSelection" label="片段变量">
                        <div v-if="insertFragmentVariableRows.length" class="fragment-variable-rows">
                            <div v-for="rowItem in insertFragmentVariableRows" :key="rowItem.name" class="fragment-variable-row">
                                <span class="fragment-variable-name">{{ "$" + "{" + rowItem.name + "}" }}</span>
                                <el-input
                                    v-model="rowItem.value"
                                    :placeholder="`默认：${rowItem.defaultValue || '空'}`"
                                    size="small"
                                />
                                <span v-if="rowItem.remark" class="fragment-variable-remark">{{ rowItem.remark }}</span>
                            </div>
                            <div class="fragment-variable-hint">留空使用片段默认值；同名变量若版本变量中已有值则不覆盖</div>
                        </div>
                        <span v-else class="text-muted">该片段未声明变量</span>
                    </el-form-item>
                    <el-form-item label="阶段标识" required>
                        <el-input v-model="fragmentInsertForm.stageKey" maxlength="128" placeholder="版本内唯一，如 login-stage" />
                    </el-form-item>
                    <el-form-item label="阶段名称">
                        <el-input v-model="fragmentInsertForm.stageName" maxlength="255" placeholder="留空使用片段名称" />
                    </el-form-item>
                    <el-form-item v-if="insertFragmentSelection && insertFragmentSelection.mode === 'WRITE'" label="审批提醒">
                        <el-alert type="warning" :closable="false" title="该片段建议模式为 WRITE：插入的阶段运行前需要审批通过才执行" />
                    </el-form-item>
                </el-form>
                <template #footer>
                    <el-button @click="fragmentInsertVisible = false">取消</el-button>
                    <el-button type="primary" :loading="fragmentInserting" @click="submitInsertFragment">插入</el-button>
                </template>
            </el-dialog>

            <!-- 沉淀片段：把选中阶段保存为可复用片段 -->
            <el-dialog
                v-model="fragmentCreateVisible"
                title="沉淀为片段"
                width="520px"
                append-to-body
                :close-on-click-modal="false"
            >
                <el-form label-width="100px">
                    <el-form-item label="来源阶段">
                        <el-select v-model="fragmentCreateForm.stageKey" style="width: 100%" @change="onCreateFragmentStageChange">
                            <el-option
                                v-for="item in createFragmentStageOptions"
                                :key="item.stageKey"
                                :label="`${item.stageName || item.stageKey}（${item.stepCount}步）`"
                                :value="item.stageKey"
                            />
                        </el-select>
                    </el-form-item>
                    <el-form-item label="片段名称" required>
                        <el-input v-model="fragmentCreateForm.fragmentName" maxlength="128" placeholder="如：门店登录" />
                    </el-form-item>
                    <el-form-item label="分类">
                        <el-select v-model="fragmentCreateForm.category" clearable filterable allow-create placeholder="选择或输入分类" style="width: 100%">
                            <el-option v-for="item in fragmentCategoryOptions" :key="item" :label="item" :value="item" />
                        </el-select>
                    </el-form-item>
                    <el-form-item label="用途说明">
                        <el-input v-model="fragmentCreateForm.description" maxlength="500" placeholder="片段的用途、适用场景" />
                    </el-form-item>
                    <el-form-item>
                        <el-alert
                            type="info"
                            :closable="false"
                            title="沉淀是复制语义：片段创建后与当前版本解耦；步骤中的 ${var} 占位符会保留并自动生成变量声明，可在片段管理中补充默认值"
                        />
                    </el-form-item>
                </el-form>
                <template #footer>
                    <el-button @click="fragmentCreateVisible = false">取消</el-button>
                    <el-button type="primary" :loading="fragmentCreating" @click="submitCreateFragment">沉淀</el-button>
                </template>
            </el-dialog>
        </div>
        <el-empty v-else description="请选择任务" />
    </el-drawer>
</template>

<script setup name="ConfigVersionDrawer">
import { ref, reactive, computed, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import StageEditor from "./StageEditor.vue";
import RunConfirmDialog from "./RunConfirmDialog.vue";
import WebStepEditor from "@/components/hrm/case/webcase/components/WebStepEditor.vue";
import PromptButton from "@/components/PromptButton/index.vue";
import { browserOptions } from "@/components/hrm/case/webcase/utils/shared.js";
import { listWebCredentialOptions } from "../composables/recordingOptions.js";
import {
    listVersions,
    listVersionStages,
    getVersion,
    createVersion,
    updateVersion,
    publishVersion,
    copyVersion,
    deleteVersion,
    deprecateVersion,
    unpublishVersion,
    listResources,
    listStepFragments,
    listStepFragmentCategories,
    createStepFragmentFromVersion,
    listVersionFragmentRefs,
    insertFragmentRef,
    refreshFragmentRef,
    detachFragmentRef
} from "@/api/hrm/configuration_task";

const props = defineProps({ modelValue: Boolean, task: Object });
const emit = defineEmits(["update:modelValue", "published", "debug-run-started"]);

const loading = ref(false);
const saving = ref(false);
// 调试运行弹窗（复用 RunConfirmDialog 调试模式）：debugVersion 决定当前调试的草稿。
const debugDialogVisible = ref(false);
const debugVersion = ref(null);
const versions = ref([]);
// 凭证绑定选项：统一凭证的 web_case + playwright_storage 投影，弹窗打开时加载。
const credentialOptions = ref([]);
const editorVisible = ref(false);
const stageVisible = ref(false);
const stageVersion = ref(null);
const editing = ref(null);
const editorForm = reactive({ startUrl: "", browserName: "chromium", headless: false, credentialBindingId: "" });
const bindingsText = ref("{}");
// 分组元数据：编辑弹窗中的阶段定义（阶段顺序 = 执行顺序），传给 WebStepEditor
// 渲染阶段分组头行；editorSteps 始终持有完整步骤列表（真实执行顺序）。
const editorStages = ref([]);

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

async function openEditor(row) {
    editing.value = row;
    Object.assign(editorForm, {
        startUrl: row.startUrl,
        browserName: row.browserName,
        headless: row.headless,
        credentialBindingId: row.credentialBindingId
    });
    // 可视化表格用独立数组持有步骤（WebStepEditor 打开时自动初始化 JSON 文本与选中行）。
    // 始终持有完整步骤列表（真实执行顺序），阶段归属只作为分组元数据传入
    // WebStepEditor 渲染分组头行，分组内步骤与普通步骤一样可编辑。
    editorSteps.value = Array.isArray(row.steps) ? [...row.steps] : [];
    bindingsText.value = JSON.stringify(row.inputBindings || {}, null, 2);
    syncRowsFromBindings(row.inputBindings);
    bindingAdvanced.value = false;
    versionVariablesText.value = JSON.stringify(row.variables || {}, null, 2);
    editorVisible.value = true;
    // 分组元数据：拉取版本阶段定义（按 stageOrder 排列），交给 WebStepEditor
    // 在每个阶段的第一个成员前插入可展开/收起的阶段头行。
    editorStages.value = [];
    if (row.status === "DRAFT" && row.versionId) {
        try {
            const res = await listVersionStages(row.versionId);
            const stageDefs = res.data || [];
            editorStages.value = stageDefs.map((item) => ({
                stageKey: item.stageKey || item.stage_key,
                stageName: item.stageName || item.stage_name || "",
                mode: item.mode || "READ",
                stageOrder: item.stageOrder || item.stage_order || 0,
                stepIds: (item.stepIds || item.step_ids || []).map(String)
            }));
        } catch {
            // 阶段拉取失败时退化为纯步骤列表（不分组），保证编辑能力不丢失。
            editorStages.value = [];
        }
        // 片段引用状态：有过期引用时在编辑器顶部提示刷新/解除。
        loadFragmentRefs(row.versionId);
    }
}

const ACTION_TYPE_LABELS = {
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
            // 完整步骤列表（真实执行顺序）：阶段归属只是分组展示，步骤数据
            // 始终是 editorSteps 全量数组；步骤被删除后后端自动清理阶段幽灵引用。
            // 注意 editorSteps 是 ref，script 中必须 .value 取数组。
            steps: editorSteps.value.map((step) => step),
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

// 编辑器内调试：先保存草稿（保证试的是刚改过的内容），再打开调试运行弹窗。
// 弹窗复用 RunConfirmDialog 调试模式（运行参数 + 按阶段试跑范围）。
async function saveVersionAndDebug() {
    if (!editing.value) return;
    const saved = await saveVersion();
    if (!saved) return;
    debugVersion.value = editing.value;
    debugDialogVisible.value = true;
}

// 列表直接调试：不经过编辑器，直接对草稿当前已保存内容发起调试。
function debugFromList(row) {
    debugVersion.value = row;
    debugDialogVisible.value = true;
}

// 调试运行提交成功：关闭编辑器并通知外层切到运行记录。
function handleDebugStarted() {
    debugDialogVisible.value = false;
    editorVisible.value = false;
    emit("debug-run-started", null);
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

// ---------- 步骤片段：插入 / 沉淀 / 同步提示 ----------

const FRAGMENT_MODE_LABELS = {
    READ: "读取",
    PREPARE_WRITE: "写前准备",
    WRITE: "写入",
    VERIFY: "验证"
};

function modeLabel(mode) {
    return FRAGMENT_MODE_LABELS[mode] || mode;
}

// 版本的片段引用状态（编辑器打开时加载），outdated 项在编辑器顶部提示刷新。
const fragmentRefs = ref([]);
const outdatedFragmentRefs = computed(() => (fragmentRefs.value || []).filter((item) => item.outdated));
const fragmentOptions = ref([]);
const fragmentCategoryOptions = ref([]);

const fragmentInsertVisible = ref(false);
const fragmentInserting = ref(false);
const fragmentInsertForm = reactive({ fragmentId: "", stageKey: "", stageName: "" });
const insertFragmentVariableRows = ref([]);
const insertFragmentSelection = computed(() =>
    fragmentOptions.value.find((item) => item.fragmentId === fragmentInsertForm.fragmentId) || null
);

const fragmentCreateVisible = ref(false);
const fragmentCreating = ref(false);
const fragmentCreateForm = reactive({ stageKey: "", fragmentName: "", category: "", description: "" });

// 可沉淀的阶段选项：来自编辑器当前的阶段分组元数据（含步骤数）。
const createFragmentStageOptions = computed(() =>
    (editorStages.value || []).map((item) => ({
        stageKey: item.stageKey,
        stageName: item.stageName,
        stepCount: (item.stepIds || []).length
    }))
);

async function loadFragmentRefs(versionId) {
    fragmentRefs.value = [];
    if (!versionId) return;
    try {
        const res = await listVersionFragmentRefs(versionId);
        fragmentRefs.value = res.data || [];
    } catch {
        fragmentRefs.value = [];
    }
}

async function loadFragmentOptions() {
    try {
        const res = await listStepFragments({ limit: 200 });
        fragmentOptions.value = res.data || [];
    } catch {
        fragmentOptions.value = [];
    }
    if (!fragmentCategoryOptions.value.length) {
        try {
            const res = await listStepFragmentCategories();
            fragmentCategoryOptions.value = res.data || [];
        } catch {
            fragmentCategoryOptions.value = [];
        }
    }
}

// ---------- 插入片段 ----------

function openInsertFragmentDialog() {
    if (!editing.value || editing.value.status !== "DRAFT") {
        ElMessage.warning("仅草稿版本可插入片段");
        return;
    }
    fragmentInsertForm.fragmentId = "";
    fragmentInsertForm.stageKey = "";
    fragmentInsertForm.stageName = "";
    insertFragmentVariableRows.value = [];
    fragmentInsertVisible.value = true;
    loadFragmentOptions();
}

function onInsertFragmentChange(fragmentId) {
    const selection = fragmentOptions.value.find((item) => item.fragmentId === fragmentId) || null;
    // 默认阶段标识：用片段名生成 slug，冲突时由后端校验拦截
    fragmentInsertForm.stageKey = selection ? `frag-${Date.now().toString(36)}` : "";
    fragmentInsertForm.stageName = selection?.fragmentName || "";
    insertFragmentVariableRows.value = Object.entries(selection?.variables || {}).map(([name, spec]) => ({
        name,
        defaultValue: spec?.default || "",
        remark: spec?.remark || "",
        value: ""
    }));
}

async function submitInsertFragment() {
    if (!editing.value) return;
    if (!fragmentInsertForm.fragmentId) {
        ElMessage.warning("请选择要插入的片段");
        return;
    }
    if (!`${fragmentInsertForm.stageKey || ""}`.trim()) {
        ElMessage.warning("阶段标识不能为空");
        return;
    }
    const variablesOverride = {};
    for (const rowItem of insertFragmentVariableRows.value) {
        const value = `${rowItem.value ?? ""}`.trim();
        if (value) variablesOverride[rowItem.name] = value;
    }
    fragmentInserting.value = true;
    try {
        await insertFragmentRef(editing.value.versionId, {
            fragmentId: fragmentInsertForm.fragmentId,
            stageKey: `${fragmentInsertForm.stageKey}`.trim(),
            stageName: `${fragmentInsertForm.stageName || ""}`.trim(),
            variablesOverride
        });
        ElMessage.success("片段已插入为新阶段（步骤已展开到版本末尾）");
        fragmentInsertVisible.value = false;
        await reloadEditingVersion();
    } catch (e) {
        ElMessage.error(e.message || "插入片段失败");
    } finally {
        fragmentInserting.value = false;
    }
}

// ---------- 沉淀片段 ----------

function openCreateFragmentDialog() {
    if (!editing.value || editing.value.status !== "DRAFT") {
        ElMessage.warning("仅草稿版本的阶段可沉淀为片段");
        return;
    }
    if (!createFragmentStageOptions.value.length) {
        ElMessage.warning("当前版本还没有阶段切分，请先在「阶段」编辑器中切分阶段");
        return;
    }
    fragmentCreateForm.stageKey = "";
    fragmentCreateForm.fragmentName = "";
    fragmentCreateForm.category = "";
    fragmentCreateForm.description = "";
    fragmentCreateVisible.value = true;
    loadFragmentOptions();
}

function onCreateFragmentStageChange(stageKey) {
    const selection = createFragmentStageOptions.value.find((item) => item.stageKey === stageKey);
    if (selection && !fragmentCreateForm.fragmentName) {
        fragmentCreateForm.fragmentName = selection.stageName || selection.stageKey;
    }
}

async function submitCreateFragment() {
    if (!editing.value) return;
    if (!fragmentCreateForm.stageKey) {
        ElMessage.warning("请选择要沉淀的阶段");
        return;
    }
    if (!`${fragmentCreateForm.fragmentName || ""}`.trim()) {
        ElMessage.warning("片段名称不能为空");
        return;
    }
    fragmentCreating.value = true;
    try {
        await createStepFragmentFromVersion({
            versionId: editing.value.versionId,
            fragmentName: `${fragmentCreateForm.fragmentName}`.trim(),
            stageKey: fragmentCreateForm.stageKey,
            category: `${fragmentCreateForm.category || ""}`.trim(),
            description: `${fragmentCreateForm.description || ""}`.trim()
        });
        ElMessage.success("片段已沉淀，可在其他任务版本中「插入片段」引用");
        fragmentCreateVisible.value = false;
        loadFragmentOptions();
    } catch (e) {
        ElMessage.error(e.message || "沉淀片段失败");
    } finally {
        fragmentCreating.value = false;
    }
}

// ---------- 刷新 / 解除引用 ----------

async function handleRefreshFragmentRef(refItem) {
    if (!editing.value) return;
    try {
        await ElMessageBox.confirm(
            `把阶段「${refItem.stageName || refItem.stageKey}」的步骤刷新为片段「${refItem.fragmentName}」当前内容？该阶段的手工修改会被覆盖。`,
            "刷新片段引用",
            { type: "warning" }
        );
    } catch {
        return;
    }
    try {
        await refreshFragmentRef(editing.value.versionId, refItem.stageKey, {});
        ElMessage.success("片段引用已刷新到最新内容");
        await reloadEditingVersion();
    } catch (e) {
        ElMessage.error(e.message || "刷新失败");
    }
}

async function handleDetachFragmentRef(refItem) {
    if (!editing.value) return;
    try {
        await ElMessageBox.confirm(
            `解除后阶段「${refItem.stageName || refItem.stageKey}」不再随片段更新同步（步骤保留为独立内容）。确定解除？`,
            "解除片段引用",
            { type: "warning" }
        );
    } catch {
        return;
    }
    try {
        await detachFragmentRef(editing.value.versionId, refItem.stageKey);
        ElMessage.success("已解除引用，该阶段步骤现为独立内容");
        await reloadEditingVersion();
    } catch (e) {
        ElMessage.error(e.message || "解除引用失败");
    }
}

// 片段操作后重载版本与阶段：重新拉版本行（步骤/变量已变）+ 阶段定义 + 引用状态。
async function reloadEditingVersion() {
    if (!editing.value) return;
    try {
        const res = await getVersion(editing.value.versionId);
        if (res.data) {
            editing.value = res.data;
            editorSteps.value = Array.isArray(res.data.steps) ? [...res.data.steps] : [];
        }
    } catch {
        // 版本重载失败时保留当前编辑态，仅刷新引用状态
    }
    await loadFragmentRefs(editing.value.versionId);
    // 重新拉阶段定义（阶段 stepIds 可能已变）
    try {
        const stageRes = await listVersionStages(editing.value.versionId);
        editorStages.value = (stageRes.data || []).map((item) => ({
            stageKey: item.stageKey || item.stage_key,
            stageName: item.stageName || item.stage_name || "",
            mode: item.mode || "READ",
            stageOrder: item.stageOrder || item.stage_order || 0,
            stepIds: (item.stepIds || item.step_ids || []).map(String),
            fragmentId: item.fragmentId || "",
            fragmentRevision: item.fragmentRevision || 0
        }));
    } catch {
        editorStages.value = [];
    }
    loadVersions();
}

</script>

<style lang="scss" scoped>
.form-label-with-help {
    display: inline-flex;
    align-items: center;
    gap: 4px;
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

/* 片段工具行：插入/沉淀按钮 + 说明文字 */
.fragment-toolbar {
    display: flex;
    align-items: center;
    gap: 8px;
    width: 100%;

    .fragment-toolbar-hint {
        font-size: 12px;
        color: var(--el-text-color-secondary);
    }
}

/* 插入片段弹窗：片段下拉元信息与变量行 */
.fragment-option-meta {
    float: right;
    font-size: 12px;
    color: var(--el-text-color-secondary);
}

.fragment-variable-rows {
    width: 100%;
}

.fragment-variable-row {
    display: flex;
    align-items: center;
    gap: 8px;
    margin-bottom: 6px;

    .fragment-variable-name {
        width: 150px;
        flex-shrink: 0;
        font-family: monospace;
        font-size: 12px;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
    }

    .el-input {
        flex: 1;
        min-width: 0;
    }

    .fragment-variable-remark {
        font-size: 12px;
        color: var(--el-text-color-secondary);
        flex-shrink: 0;
        max-width: 140px;
        overflow: hidden;
        text-overflow: ellipsis;
        white-space: nowrap;
    }
}

.fragment-variable-hint {
    font-size: 12px;
    color: var(--el-text-color-secondary);
}

.text-muted {
    color: var(--el-text-color-placeholder);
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
