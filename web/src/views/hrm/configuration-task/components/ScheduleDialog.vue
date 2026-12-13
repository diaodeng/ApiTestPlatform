<template>
    <el-dialog v-model="visible" :title="$t('hrmViews.schedule.title')" width="520px" append-to-body>
        <el-form label-width="130px">
            <el-form-item :label="$t('hrmViews.schedule.task')">
                <span>{{ task?.taskName }}</span>
            </el-form-item>
            <el-form-item :label="$t('hrmViews.schedule.enableCron')">
                <el-switch v-model="form.enabled" />
            </el-form-item>
            <template v-if="form.enabled">
                <el-form-item :label="$t('hrmViews.schedule.cronExpr')" required>
                    <el-input v-model="form.cron" :placeholder="$t('hrmViews.schedule.cronPlaceholder')" />
                    <div class="hint">{{ $t('hrmViews.schedule.cronHint') }}</div>
                </el-form-item>
                <el-form-item :label="$t('hrmViews.schedule.versionNo')">
                    <el-input-number v-model="form.versionNo" :min="1" :placeholder="$t('hrmViews.schedule.versionPlaceholder')" />
                </el-form-item>
                <el-form-item :label="$t('hrmViews.schedule.agent')">
                    <AgentSelect
                        v-model="form.agentCode"
                        value-type="agentCode"
                        :placeholder="task?.agentCode ? t('hrmViews.schedule.agentDefaultWith', { code: task.agentCode }) : t('hrmViews.schedule.agentDefault')"
                        clearable
                    />
                </el-form-item>
                <el-alert
                    :title="scheduleHint"
                    type="warning"
                    :closable="false"
                />
            </template>
        </el-form>
        <template #footer>
            <el-button @click="visible = false">{{ $t('hrmViews.common.cancel') }}</el-button>
            <el-button type="primary" :loading="saving" @click="save">{{ $t('hrmViews.common.save') }}</el-button>
        </template>
    </el-dialog>
</template>

<script setup name="ConfigScheduleDialog">
import { ref, reactive, computed, watch } from "vue";
import { ElMessage } from "element-plus";
import { useI18n } from "vue-i18n";
import { getTaskSchedule, saveTaskSchedule } from "@/api/hrm/configuration_task";
import AgentSelect from "@/components/common/AgentSelect.vue";
import { ensureAgentOptions } from "@/components/common/useAgentOptions";

const { t } = useI18n();

const props = defineProps({ modelValue: Boolean, task: Object });
const emit = defineEmits(["update:modelValue", "saved"]);

const visible = computed({
    get: () => props.modelValue,
    set: (value) => emit("update:modelValue", value)
});
const saving = ref(false);
const form = reactive({ enabled: false, cron: "", versionNo: undefined, agentCode: "" });
// 提示用户：这里的保存只是记录偏好，不会自动创建调度任务，必须去定时任务页手工创建。
const scheduleHint = t('hrmViews.schedule.hint');

watch(
    () => [props.modelValue, props.task?.taskId],
    async ([opened]) => {
        if (!opened || !props.task) return;
        ensureAgentOptions().catch(() => {});
        try {
            const res = await getTaskSchedule(props.task.taskId);
            const data = res.data || {};
            Object.assign(form, {
                enabled: !!data.enabled,
                cron: data.cron || "",
                versionNo: data.versionNo || undefined,
                agentCode: data.agentCode || ""
            });
        } catch {
            Object.assign(form, { enabled: false, cron: "", versionNo: undefined, agentCode: "" });
        }
    },
    { immediate: true }
);

async function save() {
    if (!props.task) return;
    if (form.enabled && !form.cron.trim()) {
        ElMessage.warning(t('hrmViews.schedule.cronRequired'));
        return;
    }
    saving.value = true;
    try {
        await saveTaskSchedule(props.task.taskId, {
            enabled: form.enabled,
            cron: form.cron.trim(),
            versionNo: form.versionNo || undefined,
            agentCode: form.agentCode || undefined
        });
        ElMessage.success(t('hrmViews.schedule.saveSuccess'));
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
.hint {
    color: var(--el-text-color-secondary);
    font-size: 12px;
    line-height: 1.6;
}
</style>
