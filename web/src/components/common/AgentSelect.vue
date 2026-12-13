<template>
    <el-select
        :model-value="modelValue"
        :placeholder="placeholderText"
        :clearable="clearable"
        :disabled="disabled"
        :filterable="true"
        :loading="agentsLoading"
        :style="{ width: width }"
        @update:model-value="onChange"
        @visible-change="onVisibleChange"
    >
        <el-option
            v-for="item in sortedOptions"
            :key="optionValue(item)"
            :label="optionLabel(item)"
            :value="optionValue(item)"
            :disabled="onlyOnline && !isOnline(item)"
        >
            <span class="agent-option-name">{{ optionLabel(item) }}</span>
            <span class="agent-option-status" :class="isOnline(item) ? 'is-online' : 'is-offline'">
                {{ isOnline(item) ? $t("commonWidgets.agentSelect.online") : $t("commonWidgets.agentSelect.offline") }}
            </span>
        </el-option>
    </el-select>
</template>

<script setup>
/**
 * 公共 Agent 选择组件（执行 Agent / 客户机选择统一入口）。
 *
 * 数据来源：全局单例 useAgentOptions（一次请求全站共享，30 秒内复用缓存）。
 * 排序规则：在线 Agent 排前面（组内按名称排序），离线排后面；
 *           选项右侧渲染"在线/离线"状态标记。
 *
 * 使用方式：
 * - value-type="agentId"（默认）：value 为 agentId，适合录制/回放/Web 用例/桌面用例链路；
 * - value-type="agentCode"：value 为 agentCode，适合配置任务/工单链路；
 * - only-online：开启后离线 Agent 置灰不可选（录制、资源上传等必须在线的场景）。
 *
 * 展开下拉时会按需刷新列表（超过 30 秒缓存才重取），保证在线状态尽量新鲜；
 * 需要立即刷新的场景（如打开弹窗时）可调用 ensureAgentOptions(true)。
 */
import { computed, onMounted } from "vue";
import { useI18n } from "vue-i18n";
import { useAgentOptions } from "./useAgentOptions";

const { t } = useI18n();

const props = defineProps({
    /** 绑定值（agentId 或 agentCode，取决于 value-type） */
    modelValue: { type: [String, Number], default: undefined },
    /** value 语义：agentId（默认）或 agentCode */
    valueType: {
        type: String,
        default: "agentId",
        validator: (value) => ["agentId", "agentCode"].includes(value),
    },
    /** 离线 Agent 是否置灰不可选（录制/资源上传等必须在线的场景开启） */
    onlyOnline: { type: Boolean, default: false },
    /** 占位文案；默认走 i18n（空串表示使用默认 i18n 文案） */
    placeholder: { type: String, default: "" },
    clearable: { type: Boolean, default: false },
    disabled: { type: Boolean, default: false },
    width: { type: String, default: "100%" },
});

// 展示用占位文案：未传入时取 i18n 默认值
const placeholderText = computed(() => props.placeholder || t("commonWidgets.agentSelect.placeholder"));

const emit = defineEmits(["update:modelValue", "change"]);

const { agentOptions, ensureAgentOptions, agentsLoading } = useAgentOptions();

// 在线排前面、离线排后面，组内按显示名排序；status=2 为在线（AgentStatusEnum）。
const sortedOptions = computed(() => {
    const items = [...agentOptions.value];
    items.sort((a, b) => {
        const onlineDiff = Number(b.status === 2) - Number(a.status === 2);
        if (onlineDiff !== 0) return onlineDiff;
        return displayName(a).localeCompare(displayName(b), "zh-CN");
    });
    return items;
});

function isOnline(item) {
    return Number(item?.status) === 2;
}

function displayName(item) {
    return String(item?.agentName || item?.agentCode || "");
}

/** 下拉框回显文本：多数场景用"名称 [code]"，与既有页面格式保持一致 */
function optionLabel(item) {
    const name = displayName(item);
    const code = String(item?.agentCode || "");
    return code && name !== code ? `${name} [${code}]` : name;
}

function optionValue(item) {
    return props.valueType === "agentCode" ? item?.agentCode : item?.agentId;
}

/**
 * 值变更：清空时 el-select 传空串，按 valueType 归一为 undefined，
 * 避免把空串当 agentId/agentCode 提交到后端。
 */
function onChange(value) {
    const normalized = value === "" || value === null ? undefined : value;
    emit("update:modelValue", normalized);
    emit("change", normalized);
}

/** 展开下拉时刷新列表（内部有 30 秒缓存，避免频繁请求） */
function onVisibleChange(visible) {
    if (visible) {
        ensureAgentOptions();
    }
}

onMounted(() => {
    ensureAgentOptions();
});
</script>

<style scoped>
.agent-option-status {
    float: right;
    font-size: 12px;
}

.agent-option-status.is-online {
    color: var(--el-color-success);
}

.agent-option-status.is-offline {
    color: var(--el-color-danger);
}
</style>
