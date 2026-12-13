<template>
    <el-drawer
        :model-value="modelValue"
        :title="$t('hrmViews.versionDrawer.title')"
        size="70%"
        append-to-body
        @update:model-value="$emit('update:modelValue', $event)"
    >
        <div v-if="task">
            <div class="toolbar mb8">
                <el-button type="primary" icon="Plus" @click="createDraft">{{ $t('hrmViews.versionDrawer.createDraft') }}</el-button>
                <el-button icon="Refresh" @click="loadVersions">{{ $t('hrmViews.common.refresh') }}</el-button>
            </div>

            <el-table v-loading="loading" :data="versions" border>
                <el-table-column :label="$t('hrmViews.versionDrawer.versionNo')" width="90">
                    <template #default="{ row }">v{{ row.versionNo }}</template>
                </el-table-column>
                <el-table-column :label="$t('hrmViews.common.status')" width="110">
                    <template #default="{ row }">
                        <el-tag :type="statusType(row.status)">{{ statusLabel(row.status) }}</el-tag>
                    </template>
                </el-table-column>
                <el-table-column :label="$t('hrmViews.versionDrawer.startUrl')" prop="startUrl" min-width="200" show-overflow-tooltip />
                <el-table-column :label="$t('hrmViews.versionDrawer.inputBindings')" min-width="160">
                    <template #default="{ row }">
                        <span v-if="bindingSummary(row)">{{ bindingSummary(row) }}</span>
                        <span v-else class="text-muted">{{ $t('hrmViews.versionDrawer.none') }}</span>
                    </template>
                </el-table-column>
                <el-table-column :label="$t('hrmViews.versionDrawer.publishBy')" prop="publishBy" width="100" />
                <el-table-column :label="$t('hrmViews.versionDrawer.publishTime')" prop="publishTime" width="160" />
                <el-table-column :label="$t('hrmViews.common.operate')" width="340" fixed="right">
                    <template #default="{ row }">
                        <el-button link type="primary" icon="View" @click="openEditor(row)">{{ $t('hrmViews.common.edit') }}</el-button>
                        <el-button
                            v-if="row.status === 'DRAFT'"
                            link
                            type="success"
                            icon="Upload"
                            @click="publish(row)"
                        >{{ $t('hrmViews.versionDrawer.publish') }}</el-button>
                        <!-- 列表直接发起调试：无需打开编辑器，复用运行确认弹窗的调试模式 -->
                        <el-button
                            v-if="row.status === 'DRAFT'"
                            link
                            type="warning"
                            icon="VideoPlay"
                            @click="debugFromList(row)"
                        >{{ $t('hrmViews.versionDrawer.debug') }}</el-button>
                        <el-button link type="primary" icon="CopyDocument" @click="copyVersionRow(row)">{{ $t('hrmViews.versionDrawer.copy') }}</el-button>
                        <el-button
                            v-if="row.status === 'PUBLISHED'"
                            link
                            type="warning"
                            icon="RefreshLeft"
                            @click="unpublish(row)"
                        >{{ $t('hrmViews.versionDrawer.unpublish') }}</el-button>
                        <el-button
                            v-if="row.status === 'PUBLISHED'"
                            link
                            type="danger"
                            icon="CircleClose"
                            @click="deprecate(row)"
                        >{{ $t('hrmViews.versionDrawer.deprecate') }}</el-button>
                        <el-button
                            v-if="row.status === 'DRAFT'"
                            link
                            type="danger"
                            icon="Delete"
                            @click="remove(row)"
                        >{{ $t('hrmViews.common.delete') }}</el-button>
                        <el-button link type="warning" icon="SetUp" @click="openStages(row)">{{ $t('hrmViews.versionDrawer.stages') }}</el-button>
                    </template>
                </el-table-column>
            </el-table>

            <!-- 版本编辑器：append-to-body 挂到 body，弹窗与遮罩覆盖整个窗口而非局限在抽屉内 -->
            <el-dialog
                v-model="editorVisible"
                :title="$t('hrmViews.versionDrawer.editorTitle', { version: editing?.versionNo || '' })"
                width="72%"
                top="5vh"
                destroy-on-close
                append-to-body
                class="version-editor-dialog"
            >
                <el-alert
                    v-if="editing && editing.status !== 'DRAFT'"
                    :title="$t('hrmViews.versionDrawer.readonlyHint')"
                    type="info"
                    :closable="false"
                    class="mb8"
                />
                <!-- 片段引用状态：片段更新后不自动同步，这里提示过期引用并支持逐个刷新/解除 -->
                <el-alert v-if="outdatedFragmentRefs.length" type="warning" :closable="false" class="mb8">
                    <template #title>
                        <span>
                            {{ $t('hrmViews.versionDrawer.outdatedRefs', { count: outdatedFragmentRefs.length }) }}
                            <template v-for="(refItem, index) in outdatedFragmentRefs" :key="refItem.stageKey">
                                <span v-if="index > 0">、</span>
                                <b>{{ refItem.stageName || refItem.stageKey }}</b>
                                <el-button link type="primary" size="small" @click="handleRefreshFragmentRef(refItem)">{{ $t('hrmViews.versionDrawer.refresh') }}</el-button>
                                <el-button link type="info" size="small" @click="handleDetachFragmentRef(refItem)">{{ $t('hrmViews.versionDrawer.detachRef') }}</el-button>
                            </template>
                        </span>
                    </template>
                </el-alert>
                <el-form label-width="110px">
                    <el-row :gutter="16">
                        <el-col :span="12">
                            <el-form-item :label="$t('hrmViews.versionDrawer.startUrl')" required>
                                <el-input v-model="editorForm.startUrl" placeholder="https://..." />
                            </el-form-item>
                        </el-col>
                        <el-col :span="6">
                            <el-form-item :label="$t('hrmViews.webcase.browser')">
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
                            <el-form-item :label="$t('hrmViews.liveRecording.headless')">
                                <el-switch v-model="editorForm.headless" />
                            </el-form-item>
                        </el-col>
                    </el-row>
                    <el-form-item :label="$t('hrmViews.liveRecording.credentialBinding')">
                        <el-select
                            v-model="editorForm.credentialBindingId"
                            :placeholder="$t('hrmViews.versionDrawer.credentialBindingPlaceholder')"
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
                    <el-form-item :label="$t('hrmViews.versionDrawer.steps')">
                        <div v-if="editing && editing.status === 'DRAFT'" class="fragment-toolbar mb8">
                            <el-button type="primary" plain icon="DocumentCopy" size="small" @click="openInsertFragmentDialog">{{ $t('hrmViews.versionDrawer.insertFragment') }}</el-button>
                            <el-button type="success" plain icon="Star" size="small" @click="openCreateFragmentDialog">{{ $t('hrmViews.versionDrawer.saveAsFragment') }}</el-button>
                            <span class="fragment-toolbar-hint">{{ $t('hrmViews.versionDrawer.fragmentToolbarHint') }}</span>
                        </div>
                        <!-- 完整步骤列表（真实执行顺序）：归属阶段的步骤在其第一个成员前
                             显示可展开/收起的阶段头行（由 WebStepEditor 按 stageGroups 渲染），
                             未分组步骤按真实位置穿插显示；分组内步骤与普通步骤一样可直接编辑。
                             无阶段切分时 stageGroups 为空，显示与旧视图完全一致。 -->
                        <el-alert
                            v-if="editorStages.length"
                            :title="$t('hrmViews.versionDrawer.stageGroupedHint', { count: editorStages.length })"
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
                                {{ $t('hrmViews.versionDrawer.inputBindings') }}
                                <PromptButton
                                    :title="$t('hrmViews.versionDrawer.inputBindingsHelpTitle')"
                                    width="470"
                                    placement="top-start"
                                    class="field-help"
                                >
                                    <div v-html="$t('hrmViews.versionDrawer.inputBindingsHelp1')"></div>
                                    <div v-html="$t('hrmViews.versionDrawer.inputBindingsHelp2')"></div>
                                    <div v-html="$t('hrmViews.versionDrawer.inputBindingsHelp3')"></div>
                                    <div v-html="$t('hrmViews.versionDrawer.inputBindingsHelp4')"></div>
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
                                    :placeholder="$t('hrmViews.versionDrawer.bindingKeyPlaceholder')"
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
                                    :placeholder="$t('hrmViews.versionDrawer.bindingIdsPlaceholder')"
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
                                <el-button icon="Plus" text type="primary" @click="addBindingRow">{{ $t('hrmViews.versionDrawer.addBinding') }}</el-button>
                                <el-link
                                    type="primary"
                                    :underline="false"
                                    class="binding-mode-link"
                                    @click="toggleBindingAdvanced"
                                >{{ $t('hrmViews.versionDrawer.advancedJson') }}</el-link>
                            </div>
                        </template>
                        <template v-else>
                            <el-input
                                v-model="bindingsText"
                                type="textarea"
                                :rows="4"
                                :placeholder="$t('hrmViews.versionDrawer.bindingsTextPlaceholder')"
                            />
                            <div class="binding-toolbar">
                                <el-link
                                    type="primary"
                                    :underline="false"
                                    class="binding-mode-link"
                                    @click="toggleBindingAdvanced"
                                >{{ $t('hrmViews.versionDrawer.structuredEdit') }}</el-link>
                            </div>
                        </template>
                    </el-form-item>
                    <el-form-item>
                        <template #label>
                            <span class="form-label-with-help">
                                {{ $t('hrmViews.versionDrawer.versionVariables') }}
                                <PromptButton
                                    :title="$t('hrmViews.versionDrawer.versionVariablesHelpTitle')"
                                    width="470"
                                    placement="top-start"
                                    class="field-help"
                                >
                                    <div v-html="$t('hrmViews.versionDrawer.versionVariablesHelp1')"></div>
                                    <div v-html="$t('hrmViews.versionDrawer.versionVariablesHelp2')"></div>
                                    <div v-html="$t('hrmViews.versionDrawer.versionVariablesHelp3')"></div>
                                </PromptButton>
                            </span>
                        </template>
                        <el-input v-model="versionVariablesText" type="textarea" :rows="3" :placeholder="$t('hrmViews.versionDrawer.versionVariablesPlaceholder')" />
                    </el-form-item>
                </el-form>
                <template #footer>
                    <el-button @click="editorVisible = false">{{ $t('hrmViews.common.cancel') }}</el-button>
                    <!-- 调试运行：仅草稿可用；保存草稿后按当前内容直接发起一次调试运行，
                         元素定位等需要反复试跑的场景不用再复制新版本。 -->
                    <el-button
                        v-if="editing && editing.status === 'DRAFT'"
                        type="warning"
                        plain
                        icon="VideoPlay"
                        :loading="debugRunning"
                        @click="saveVersionAndDebug"
                    >{{ $t('hrmViews.versionDrawer.saveAndDebug') }}</el-button>
                    <el-button
                        type="primary"
                        :loading="saving"
                        :disabled="!editing || editing.status !== 'DRAFT'"
                        @click="saveVersion"
                    >{{ $t('hrmViews.versionDrawer.saveDraft') }}</el-button>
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
                :title="$t('hrmViews.versionDrawer.insertFragmentTitle')"
                width="620px"
                append-to-body
                :close-on-click-modal="false"
            >
                <el-form label-width="100px">
                    <el-form-item :label="$t('hrmViews.versionDrawer.selectFragment')" required>
                        <el-select
                            v-model="fragmentInsertForm.fragmentId"
                            filterable
                            :placeholder="$t('hrmViews.versionDrawer.selectFragmentPlaceholder')"
                            style="width: 100%"
                            @change="onInsertFragmentChange"
                        >
                            <el-option
                                v-for="item in fragmentOptions"
                                :key="item.fragmentId"
                                :label="`${item.fragmentName}（${(item.steps || []).length}${$t('hrmViews.versionDrawer.stepsUnit')} · ${modeLabel(item.mode)}）`"
                                :value="item.fragmentId"
                                :disabled="item.status !== 'ACTIVE'"
                            >
                                <span>{{ item.fragmentName }}</span>
                                <span class="fragment-option-meta">{{ (item.steps || []).length }}{{ $t('hrmViews.versionDrawer.stepsUnit') }} · {{ item.category || $t('hrmViews.versionDrawer.uncategorized') }}</span>
                            </el-option>
                        </el-select>
                    </el-form-item>
                    <el-form-item v-if="insertFragmentSelection" :label="$t('hrmViews.versionDrawer.fragmentVariables')">
                        <div v-if="insertFragmentVariableRows.length" class="fragment-variable-rows">
                            <div v-for="rowItem in insertFragmentVariableRows" :key="rowItem.name" class="fragment-variable-row">
                                <span class="fragment-variable-name">{{ "$" + "{" + rowItem.name + "}" }}</span>
                                <el-input
                                    v-model="rowItem.value"
                                    :placeholder="$t('hrmViews.versionDrawer.variableDefaultPlaceholder', { value: rowItem.defaultValue || $t('hrmViews.versionDrawer.empty') })"
                                    size="small"
                                />
                                <span v-if="rowItem.remark" class="fragment-variable-remark">{{ rowItem.remark }}</span>
                            </div>
                            <div class="fragment-variable-hint">{{ $t('hrmViews.versionDrawer.fragmentVariableHint') }}</div>
                        </div>
                        <span v-else class="text-muted">{{ $t('hrmViews.versionDrawer.noVariablesDeclared') }}</span>
                    </el-form-item>
                    <el-form-item :label="$t('hrmViews.stageEditor.stageKeyLabel')" required>
                        <el-input v-model="fragmentInsertForm.stageKey" maxlength="128" :placeholder="$t('hrmViews.stageEditor.stageKeyAppendPlaceholder')" />
                    </el-form-item>
                    <el-form-item :label="$t('hrmViews.stageEditor.stageNameLabel')">
                        <el-input v-model="fragmentInsertForm.stageName" maxlength="255" :placeholder="$t('hrmViews.versionDrawer.stageNamePlaceholder')" />
                    </el-form-item>
                    <el-form-item v-if="insertFragmentSelection && insertFragmentSelection.mode === 'WRITE'" :label="$t('hrmViews.versionDrawer.approvalNotice')">
                        <el-alert type="warning" :closable="false" :title="$t('hrmViews.versionDrawer.writeModeApprovalHint')" />
                    </el-form-item>
                </el-form>
                <template #footer>
                    <el-button @click="fragmentInsertVisible = false">{{ $t('hrmViews.common.cancel') }}</el-button>
                    <el-button type="primary" :loading="fragmentInserting" @click="submitInsertFragment">{{ $t('hrmViews.versionDrawer.insert') }}</el-button>
                </template>
            </el-dialog>

            <!-- 沉淀片段：把选中阶段保存为可复用片段 -->
            <el-dialog
                v-model="fragmentCreateVisible"
                :title="$t('hrmViews.versionDrawer.saveAsFragmentTitle')"
                width="520px"
                append-to-body
                :close-on-click-modal="false"
            >
                <el-form label-width="100px">
                    <el-form-item :label="$t('hrmViews.versionDrawer.sourceStage')">
                        <el-select v-model="fragmentCreateForm.stageKey" style="width: 100%" @change="onCreateFragmentStageChange">
                            <el-option
                                v-for="item in createFragmentStageOptions"
                                :key="item.stageKey"
                                :label="`${item.stageName || item.stageKey}（${item.stepCount}${$t('hrmViews.versionDrawer.stepsUnit')}）`"
                                :value="item.stageKey"
                            />
                        </el-select>
                    </el-form-item>
                    <el-form-item :label="$t('hrmViews.versionDrawer.fragmentName')" required>
                        <el-input v-model="fragmentCreateForm.fragmentName" maxlength="128" :placeholder="$t('hrmViews.versionDrawer.fragmentNamePlaceholder')" />
                    </el-form-item>
                    <el-form-item :label="$t('hrmViews.versionDrawer.category')">
                        <el-select v-model="fragmentCreateForm.category" clearable filterable allow-create :placeholder="$t('hrmViews.versionDrawer.categoryPlaceholder')" style="width: 100%">
                            <el-option v-for="item in fragmentCategoryOptions" :key="item" :label="item" :value="item" />
                        </el-select>
                    </el-form-item>
                    <el-form-item :label="$t('hrmViews.versionDrawer.description')">
                        <el-input v-model="fragmentCreateForm.description" maxlength="500" :placeholder="$t('hrmViews.versionDrawer.descriptionPlaceholder')" />
                    </el-form-item>
                    <el-form-item>
                        <el-alert
                            type="info"
                            :closable="false"
                            :title="$t('hrmViews.versionDrawer.saveAsFragmentHint')"
                        />
                    </el-form-item>
                </el-form>
                <template #footer>
                    <el-button @click="fragmentCreateVisible = false">{{ $t('hrmViews.common.cancel') }}</el-button>
                    <el-button type="primary" :loading="fragmentCreating" @click="submitCreateFragment">{{ $t('hrmViews.versionDrawer.saveAsFragmentAction') }}</el-button>
                </template>
            </el-dialog>
        </div>
        <el-empty v-else :description="$t('hrmViews.versionDrawer.selectTaskFirst')" />
    </el-drawer>
</template>

<script setup name="ConfigVersionDrawer">
import { ref, reactive, computed, watch } from "vue";
import { ElMessage, ElMessageBox } from "element-plus";
import { useI18n } from "vue-i18n";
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

const { t } = useI18n();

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
        ElMessage.warning(t("hrmViews.versionDrawer.invalidJsonForStructured"));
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
        ElMessage.error(e.message || t("hrmViews.versionDrawer.loadVersionsFailed"));
    } finally {
        loading.value = false;
    }
}

async function createDraft() {
    try {
        await ElMessageBox.confirm(t("hrmViews.versionDrawer.createDraftConfirm"), t("hrmViews.versionDrawer.createDraft"), { type: "info" });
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
        ElMessage.success(t("hrmViews.versionDrawer.draftCreated"));
        loadVersions();
    } catch (e) {
        ElMessage.error(e.message || t("hrmViews.versionDrawer.createDraftFailed"));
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
    const keys = { DRAFT: "draft", PUBLISHED: "published", DEPRECATED: "deprecated" };
    const key = keys[status];
    return key ? t(`hrmViews.versionStatus.${key}`) : status;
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

async function saveVersion() {
    if (!editing.value) return false;
    // 版本快照不可变原则：仅草稿可保存；已发布/已废弃版本弹窗只作查看。
    if (editing.value.status !== "DRAFT") {
        ElMessage.warning(t("hrmViews.versionDrawer.onlyDraftEditable"));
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
            ElMessage.warning(t("hrmViews.versionDrawer.bindingsInvalidJson"));
            return false;
        }
    } else {
        // 结构化模式：按行动态表序列化（空键或空资源的行忽略）
        bindings = buildBindingsFromRows();
    }
    try {
        variables = JSON.parse(versionVariablesText.value || "{}");
    } catch {
        ElMessage.warning(t("hrmViews.versionDrawer.variablesInvalidJson"));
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
        ElMessage.success(t("hrmViews.versionDrawer.draftSaved"));
        loadVersions();
        return true;
    } catch (e) {
        ElMessage.error(e.message || t("hrmViews.common.saveFailed"));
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
            t("hrmViews.versionDrawer.publishConfirm", { version: row.versionNo }),
            t("hrmViews.versionDrawer.publishTitle"),
            { type: "warning" }
        );
    } catch {
        return;
    }
    try {
        await publishVersion(row.versionId);
        ElMessage.success(t("hrmViews.versionDrawer.publishSuccess"));
        loadVersions();
        emit("published");
    } catch (e) {
        ElMessage.error(e.message || t("hrmViews.versionDrawer.publishFailed"));
    }
}

// 复制任意版本为新草稿：步骤/绑定/变量/阶段切分一并复制，新版本号自动递增。
async function copyVersionRow(row) {
    try {
        const res = await copyVersion(row.versionId);
        ElMessage.success(res?.msg || t("hrmViews.versionDrawer.copiedAsDraft", { version: row.versionNo }));
        loadVersions();
    } catch (e) {
        ElMessage.error(e.message || t("hrmViews.versionDrawer.copyFailed"));
    }
}

// 删除草稿：仅草稿可删，后端校验无运行记录引用。
async function remove(row) {
    try {
        await ElMessageBox.confirm(
            t("hrmViews.versionDrawer.deleteDraftConfirm", { version: row.versionNo }),
            t("hrmViews.versionDrawer.deleteDraftTitle"),
            { type: "warning" }
        );
    } catch {
        return;
    }
    try {
        await deleteVersion(row.versionId);
        ElMessage.success(t("hrmViews.versionDrawer.draftDeleted"));
        loadVersions();
    } catch (e) {
        ElMessage.error(e.message || t("hrmViews.common.deleteFailed"));
    }
}

// 废弃已发布版本：下架不可再运行，历史运行保留追溯；当前版本指针自动回退。
async function deprecate(row) {
    try {
        await ElMessageBox.confirm(
            t("hrmViews.versionDrawer.deprecateConfirm", { version: row.versionNo }),
            t("hrmViews.versionDrawer.deprecateTitle"),
            { type: "warning" }
        );
    } catch {
        return;
    }
    try {
        await deprecateVersion(row.versionId);
        ElMessage.success(t("hrmViews.versionDrawer.deprecated"));
        loadVersions();
    } catch (e) {
        ElMessage.error(e.message || t("hrmViews.versionDrawer.deprecateFailed"));
    }
}

// 撤销发布：回退为草稿继续编辑；已有运行记录的版本会被后端拒绝（改用废弃+复制）。
async function unpublish(row) {
    try {
        await ElMessageBox.confirm(
            t("hrmViews.versionDrawer.unpublishConfirm", { version: row.versionNo }),
            t("hrmViews.versionDrawer.unpublishTitle"),
            { type: "warning" }
        );
    } catch {
        return;
    }
    try {
        await unpublishVersion(row.versionId);
        ElMessage.success(t("hrmViews.versionDrawer.unpublished"));
        loadVersions();
    } catch (e) {
        ElMessage.error(e.message || t("hrmViews.versionDrawer.unpublishFailed"));
    }
}

function openStages(row) {
    stageVersion.value = row;
    stageVisible.value = true;
}

// ---------- 步骤片段：插入 / 沉淀 / 同步提示 ----------

// 片段模式展示名映射：key 是模式枚举值（逻辑值，保留原样），value 走 i18n。
const FRAGMENT_MODE_LABEL_KEYS = {
    READ: "hrmViews.fragment.modeRead",
    PREPARE_WRITE: "hrmViews.fragment.modePrepareWrite",
    WRITE: "hrmViews.fragment.modeWrite",
    VERIFY: "hrmViews.fragment.modeVerify"
};

function modeLabel(mode) {
    const key = FRAGMENT_MODE_LABEL_KEYS[mode];
    return key ? t(key) : mode;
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
        ElMessage.warning(t("hrmViews.versionDrawer.onlyDraftInsertFragment"));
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
        ElMessage.warning(t("hrmViews.versionDrawer.selectFragmentRequired"));
        return;
    }
    if (!`${fragmentInsertForm.stageKey || ""}`.trim()) {
        ElMessage.warning(t("hrmViews.versionDrawer.stageKeyRequired"));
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
        ElMessage.success(t("hrmViews.versionDrawer.fragmentInserted"));
        fragmentInsertVisible.value = false;
        await reloadEditingVersion();
    } catch (e) {
        ElMessage.error(e.message || t("hrmViews.versionDrawer.insertFragmentFailed"));
    } finally {
        fragmentInserting.value = false;
    }
}

// ---------- 沉淀片段 ----------

function openCreateFragmentDialog() {
    if (!editing.value || editing.value.status !== "DRAFT") {
        ElMessage.warning(t("hrmViews.versionDrawer.onlyDraftSaveFragment"));
        return;
    }
    if (!createFragmentStageOptions.value.length) {
        ElMessage.warning(t("hrmViews.versionDrawer.noStagesForFragment"));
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
        ElMessage.warning(t("hrmViews.versionDrawer.selectStageRequired"));
        return;
    }
    if (!`${fragmentCreateForm.fragmentName || ""}`.trim()) {
        ElMessage.warning(t("hrmViews.versionDrawer.fragmentNameRequired"));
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
        ElMessage.success(t("hrmViews.versionDrawer.fragmentCreated"));
        fragmentCreateVisible.value = false;
        loadFragmentOptions();
    } catch (e) {
        ElMessage.error(e.message || t("hrmViews.versionDrawer.saveFragmentFailed"));
    } finally {
        fragmentCreating.value = false;
    }
}

// ---------- 刷新 / 解除引用 ----------

async function handleRefreshFragmentRef(refItem) {
    if (!editing.value) return;
    try {
        await ElMessageBox.confirm(
            t("hrmViews.versionDrawer.refreshRefConfirm", { stage: refItem.stageName || refItem.stageKey, fragment: refItem.fragmentName }),
            t("hrmViews.versionDrawer.refreshRefTitle"),
            { type: "warning" }
        );
    } catch {
        return;
    }
    try {
        await refreshFragmentRef(editing.value.versionId, refItem.stageKey, {});
        ElMessage.success(t("hrmViews.versionDrawer.refRefreshed"));
        await reloadEditingVersion();
    } catch (e) {
        ElMessage.error(e.message || t("hrmViews.versionDrawer.refreshFailed"));
    }
}

async function handleDetachFragmentRef(refItem) {
    if (!editing.value) return;
    try {
        await ElMessageBox.confirm(
            t("hrmViews.versionDrawer.detachRefConfirm", { stage: refItem.stageName || refItem.stageKey }),
            t("hrmViews.versionDrawer.detachRefTitle"),
            { type: "warning" }
        );
    } catch {
        return;
    }
    try {
        await detachFragmentRef(editing.value.versionId, refItem.stageKey);
        ElMessage.success(t("hrmViews.versionDrawer.refDetached"));
        await reloadEditingVersion();
    } catch (e) {
        ElMessage.error(e.message || t("hrmViews.versionDrawer.detachRefFailed"));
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
