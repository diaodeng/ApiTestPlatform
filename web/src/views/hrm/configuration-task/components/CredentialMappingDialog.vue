<template>
    <el-dialog
        v-model="visible"
        :title="t('hrmViews.credentialMapping.title', { name: task?.taskName || '' })"
        width="720px"
        append-to-body
        destroy-on-close
    >
        <el-alert
            :title="$t('hrmViews.credentialMapping.tip')"
            type="info"
            :closable="false"
            class="mb8"
        />
        <el-table :data="rows" border size="small" :empty-text="$t('hrmViews.credentialMapping.emptyText')">
            <el-table-column :label="$t('hrmViews.credentialMapping.systemKey')" min-width="140">
                <template #default="{ row }">
                    <el-input v-model="row.systemKey" maxlength="64" :placeholder="$t('hrmViews.credentialMapping.systemKeyPlaceholder')" />
                </template>
            </el-table-column>
            <el-table-column :label="$t('hrmViews.credentialMapping.binding')" min-width="220">
                <template #default="{ row }">
                    <el-select
                        v-model="row.credentialBindingId"
                        clearable
                        filterable
                        :loading="bindingsLoading"
                        :placeholder="$t('hrmViews.credentialMapping.bindingPlaceholder')"
                        style="width: 100%"
                    >
                        <el-option
                            v-for="item in bindingOptions"
                            :key="item.bindingId"
                            :label="`${item.bindingName}（${item.credentialName || '-'}）`"
                            :value="String(item.bindingId)"
                        />
                    </el-select>
                </template>
            </el-table-column>
            <el-table-column :label="$t('hrmViews.credentialMapping.remark')" min-width="160">
                <template #default="{ row }">
                    <el-input v-model="row.remark" maxlength="255" :placeholder="$t('hrmViews.credentialMapping.remarkPlaceholder')" />
                </template>
            </el-table-column>
            <el-table-column :label="$t('hrmViews.common.operate')" width="70" fixed="right">
                <template #default="{ $index }">
                    <el-button link type="danger" icon="Delete" @click="rows.splice($index, 1)" />
                </template>
            </el-table-column>
        </el-table>
        <el-button class="mt8" icon="Plus" @click="addRow">{{ $t('hrmViews.credentialMapping.addMapping') }}</el-button>
        <template #footer>
            <el-button @click="visible = false">{{ $t('hrmViews.common.cancel') }}</el-button>
            <el-button type="primary" :loading="saving" @click="save">{{ $t('hrmViews.common.save') }}</el-button>
        </template>
    </el-dialog>
</template>

<script setup name="ConfigCredentialMappingDialog">
import { ref, computed, watch } from "vue";
import { ElMessage } from "element-plus";
import { useI18n } from "vue-i18n";
import { getCredentialMappings, saveCredentialMappings } from "@/api/hrm/configuration_task";
import { listWebCredentialOptions } from "../composables/recordingOptions.js";

const { t } = useI18n();

const props = defineProps({ modelValue: Boolean, task: Object });
const emit = defineEmits(["update:modelValue", "saved"]);

const visible = computed({
    get: () => props.modelValue,
    set: (value) => emit("update:modelValue", value)
});
const rows = ref([]);
const saving = ref(false);
const bindingOptions = ref([]);
const bindingsLoading = ref(false);

watch(
    () => props.modelValue,
    async (opened) => {
        if (!opened || !props.task) return;
        rows.value = [];
        bindingsLoading.value = true;
        try {
            bindingOptions.value = await listWebCredentialOptions();
        } catch {
            bindingOptions.value = [];
        } finally {
            bindingsLoading.value = false;
        }
        try {
            const res = await getCredentialMappings(props.task.taskId);
            rows.value = (res.data || []).map((item) => ({
                systemKey: item.systemKey,
                credentialBindingId: item.credentialBindingId || "",
                remark: item.remark || ""
            }));
        } catch (e) {
            ElMessage.error(e.message || t('hrmViews.credentialMapping.loadFailed'));
        }
    },
    { immediate: true }
);

function addRow() {
    rows.value.push({ systemKey: "", credentialBindingId: "", remark: "" });
}

async function save() {
    if (!props.task) return;
    const seen = new Set();
    for (const row of rows.value) {
        const key = (row.systemKey || "").trim();
        if (!key) {
            ElMessage.warning(t('hrmViews.credentialMapping.keyRequired'));
            return;
        }
        if (seen.has(key)) {
            ElMessage.warning(t('hrmViews.credentialMapping.keyDuplicated', { key }));
            return;
        }
        seen.add(key);
    }
    saving.value = true;
    try {
        await saveCredentialMappings(
            props.task.taskId,
            rows.value.map((row) => ({
                systemKey: (row.systemKey || "").trim(),
                credentialBindingId: (row.credentialBindingId || "").trim(),
                remark: (row.remark || "").trim()
            }))
        );
        ElMessage.success(t('hrmViews.credentialMapping.saveSuccess'));
        emit("saved");
        visible.value = false;
    } catch (e) {
        ElMessage.error(e.message || t('hrmViews.common.saveFailed'));
    } finally {
        saving.value = false;
    }
}
</script>

<style lang="scss" scoped>
.mt8 {
    margin-top: 8px;
}
.mb8 {
    margin-bottom: 8px;
}
</style>
