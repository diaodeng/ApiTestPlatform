<template>
    <div class="task-tab-content">
        <el-form :inline="true" class="mb8">
            <el-form-item :label="$t('hrmViews.task.taskName')">
                <el-input
                    v-model="keyword"
                    :placeholder="$t('hrmViews.task.taskNamePlaceholder')"
                    clearable
                    style="width: 200px"
                    @keyup.enter="getList"
                />
            </el-form-item>
            <el-form-item>
                <el-button type="primary" icon="Search" @click="getList">{{ $t('hrmViews.common.search') }}</el-button>
                <el-button type="primary" icon="Plus" @click="openCreateDialog">{{ $t('hrmViews.task.addTask') }}</el-button>
                <el-button type="warning" icon="VideoCamera" @click="$emit('open-recording')">{{ $t('hrmViews.task.newRecording') }}</el-button>
            </el-form-item>
        </el-form>

        <el-table v-loading="loading" :data="taskList" border>
            <el-table-column :label="$t('hrmViews.task.taskId')" prop="taskId" width="180" show-overflow-tooltip />
            <el-table-column :label="$t('hrmViews.task.taskName')" prop="taskName" min-width="160" show-overflow-tooltip />
            <el-table-column :label="$t('hrmViews.common.description')" prop="description" min-width="160" show-overflow-tooltip />
            <el-table-column :label="$t('hrmViews.task.agent')" prop="agentCode" width="140" show-overflow-tooltip />
            <el-table-column :label="$t('hrmViews.task.currentVersion')" width="100">
                <template #default="{ row }">
                    <el-tag v-if="row.currentVersionNo" type="success">v{{ row.currentVersionNo }}</el-tag>
                    <el-tag v-else type="info">{{ $t('hrmViews.task.unpublished') }}</el-tag>
                </template>
            </el-table-column>
            <el-table-column :label="$t('hrmViews.common.status')" prop="status" width="90">
                <template #default="{ row }">
                    <el-tag :type="row.status === 'ACTIVE' ? 'success' : 'danger'">
                        {{ row.status === 'ACTIVE' ? $t('hrmViews.common.enabled') : $t('hrmViews.common.disabled') }}
                    </el-tag>
                </template>
            </el-table-column>
            <el-table-column :label="$t('hrmViews.common.updateTime')" prop="updateTime" width="160" />
            <el-table-column :label="$t('hrmViews.common.operate')" width="400" fixed="right">
                <template #default="{ row }">
                    <el-button link type="primary" icon="Edit" @click="openEditDialog(row)">{{ $t('hrmViews.common.edit') }}</el-button>
                    <el-button link type="primary" icon="Files" @click="$emit('open-versions', row)">{{ $t('hrmViews.task.version') }}</el-button>
                    <el-button link type="success" icon="VideoPlay" @click="$emit('open-run', row)">{{ $t('hrmViews.common.run') }}</el-button>
                    <el-button link type="warning" icon="Timer" @click="$emit('open-schedule', row)">{{ $t('hrmViews.task.schedule') }}</el-button>
                    <el-button link type="info" icon="MagicStick" @click="$emit('open-convert', row)">{{ $t('hrmViews.task.convertToTemplate') }}</el-button>
                    <el-button link type="primary" icon="Key" @click="openCredentialMapping(row)">{{ $t('hrmViews.task.credentialMapping') }}</el-button>
                </template>
            </el-table-column>
        </el-table>

        <!-- 系统凭证映射：任务级"系统标识 → 凭证绑定"，独立于版本快照，发布后可改 -->
        <CredentialMappingDialog v-model="mappingVisible" :task="mappingTask" />

        <!-- 新增/编辑任务 -->
        <el-dialog v-model="editVisible" :title="editForm.taskId ? $t('hrmViews.task.editTask') : $t('hrmViews.task.addTask')" width="560px" append-to-body>
            <el-form :model="editForm" label-width="100px">
                <el-form-item :label="$t('hrmViews.task.taskName')" required>
                    <el-input v-model="editForm.taskName" maxlength="128" />
                </el-form-item>
                <el-form-item :label="$t('hrmViews.common.description')">
                    <el-input v-model="editForm.description" type="textarea" :rows="2" maxlength="500" />
                </el-form-item>
                <el-form-item :label="$t('hrmViews.task.agent')" required>
                    <AgentSelect
                        v-model="editForm.agentCode"
                        value-type="agentCode"
                        :placeholder="$t('hrmViews.task.agentPlaceholder')"
                    />
                </el-form-item>
                <el-form-item :label="$t('hrmViews.task.businessVariables')">
                    <el-input
                        v-model="variablesText"
                        type="textarea"
                        :rows="4"
                        :placeholder="$t('hrmViews.task.businessVariablesPlaceholder')"
                    />
                </el-form-item>
                <el-form-item :label="$t('hrmViews.common.status')" v-if="editForm.taskId">
                    <el-radio-group v-model="editForm.status">
                        <el-radio value="ACTIVE">{{ $t('hrmViews.common.enabled') }}</el-radio>
                        <el-radio value="DISABLED">{{ $t('hrmViews.common.disabled') }}</el-radio>
                    </el-radio-group>
                </el-form-item>
                <el-form-item :label="$t('hrmViews.common.remark')">
                    <el-input v-model="editForm.remark" type="textarea" :rows="2" maxlength="2000" />
                </el-form-item>
            </el-form>
            <template #footer>
                <el-button @click="editVisible = false">{{ $t('hrmViews.common.cancel') }}</el-button>
                <el-button type="primary" :loading="saving" @click="saveTask">{{ $t('hrmViews.common.save') }}</el-button>
            </template>
        </el-dialog>
    </div>
</template>

<script setup name="ConfigTaskTab">
import { ref, reactive, onMounted } from "vue";
import { ElMessage } from "element-plus";
import { useI18n } from "vue-i18n";
import { listTasks, addTask, updateTask } from "@/api/hrm/configuration_task";
import AgentSelect from "@/components/common/AgentSelect.vue";
import CredentialMappingDialog from "./CredentialMappingDialog.vue";

const { t } = useI18n();

defineEmits(["open-versions", "open-run", "open-schedule", "open-convert", "open-recording"]);

const mappingVisible = ref(false);
const mappingTask = ref(null);

function openCredentialMapping(row) {
    mappingTask.value = row;
    mappingVisible.value = true;
}

const loading = ref(false);
const keyword = ref("");
const taskList = ref([]);
const editVisible = ref(false);
const saving = ref(false);
const variablesText = ref("{}");
const editForm = reactive({ taskId: "", taskName: "", description: "", agentCode: "", status: "ACTIVE", remark: "" });

onMounted(() => {
    getList();
});

async function getList() {
    loading.value = true;
    try {
        const res = await listTasks({ keyword: keyword.value, limit: 100 });
        taskList.value = res.data || [];
    } catch (e) {
        ElMessage.error(e.message || t('hrmViews.task.loadListFailed'));
    } finally {
        loading.value = false;
    }
}

function openCreateDialog() {
    Object.assign(editForm, { taskId: "", taskName: "", description: "", agentCode: "", status: "ACTIVE", remark: "" });
    variablesText.value = "{}";
    editVisible.value = true;
}

function openEditDialog(row) {
    Object.assign(editForm, {
        taskId: row.taskId,
        taskName: row.taskName,
        description: row.description,
        agentCode: row.agentCode,
        status: row.status,
        remark: row.remark
    });
    variablesText.value = JSON.stringify(row.variables || {}, null, 2);
    editVisible.value = true;
}

async function saveTask() {
    if (!editForm.taskName || !editForm.agentCode) {
        ElMessage.warning(t('hrmViews.task.nameAgentRequired'));
        return;
    }
    let variables = {};
    try {
        variables = JSON.parse(variablesText.value || "{}");
    } catch (e) {
        ElMessage.warning(t('hrmViews.task.variablesInvalidJson'));
        return;
    }
    saving.value = true;
    try {
        if (editForm.taskId) {
            await updateTask(editForm.taskId, { ...editForm, variables });
            ElMessage.success(t('hrmViews.task.updateSuccess'));
        } else {
            await addTask({ ...editForm, variables });
            ElMessage.success(t('hrmViews.task.createSuccess'));
        }
        editVisible.value = false;
        getList();
    } catch (e) {
        ElMessage.error(e.message || t('hrmViews.common.saveFailed'));
    } finally {
        saving.value = false;
    }
}

defineExpose({ getList });
</script>
