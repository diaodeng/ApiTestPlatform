<template>
  <div class="target-list-editor">
    <div class="target-list-editor__title">
      {{ title }}
      <el-tooltip placement="top">
        <template #content>
          固定人员：填飞书邮箱（推荐，直接按邮箱推送/圈人）或姓名（需能匹配系统用户，多个用逗号分隔）。<br />
          工单字段：从工单字段取人（如 internal_owner_name），字段为空时走兜底。
        </template>
        <el-icon class="target-list-editor__help"><QuestionFilled /></el-icon>
      </el-tooltip>
    </div>
    <div v-for="(target, targetIndex) in targets" :key="`target-${targetIndex}`" class="target-list-editor__row">
      <div class="target-list-editor__row-head">
        <el-select v-model="target.type" class="target-list-editor__type">
          <el-option label="固定人员" value="fixed" />
          <el-option label="工单字段" value="field" />
        </el-select>
        <el-button type="danger" link icon="Delete" @click="removeTarget(targetIndex)" />
      </div>
      <el-select
        v-if="target.type === 'field'"
        v-model="target.value"
        multiple
        filterable
        allow-create
        default-first-option
        placeholder="选择或输入工单字段名，如 internal_owner_name"
        class="target-list-editor__value"
      >
        <el-option v-for="opt in fieldOptions" :key="opt.value" :label="opt.label" :value="opt.value" />
      </el-select>
      <el-input
        v-else
        :model-value="targetsText(target)"
        placeholder="填飞书邮箱或姓名，多个用逗号分隔，如 a@company.com,b@company.com"
        class="target-list-editor__value"
        @update:model-value="(text) => onValueText(target, text)"
      />
    </div>
    <el-button link type="primary" icon="Plus" @click="addTarget">{{ addText }}</el-button>
  </div>
</template>

<script setup>
  /**
   * 圈人目标列表编辑器（MentionRuleEditor 内部组件）。
   *
   * 目标结构 { type: fixed|field, value: [..] }：
   * - fixed：固定人员（邮箱/姓名），输入框逗号分隔；
   * - field：工单字段名，下拉（常用人员字段）+ 自由输入。
   */
  import { computed } from 'vue';

  const props = defineProps({
    modelValue: { type: Array, default: () => [] },
    title: { type: String, default: '推送人员' },
    addText: { type: String, default: '添加目标' },
    fieldOptions: { type: Array, default: () => [] },
  });

  const emit = defineEmits(['update:modelValue']);

  const targets = computed(() => props.modelValue || []);

  /** fixed 目标在输入框中的逗号分隔展示文本。 */
  function targetsText(target) {
    return (target.value || []).join(',');
  }

  /** 输入框文本解析回 value 数组（中英文逗号均支持）。 */
  function onValueText(target, text) {
    target.value = String(text || '')
      .split(/[,，]/)
      .map((item) => item.trim())
      .filter(Boolean);
  }

  function addTarget() {
    const next = [...targets.value, { type: 'fixed', value: [] }];
    emit('update:modelValue', next);
  }

  function removeTarget(index) {
    const next = targets.value.filter((_, i) => i !== index);
    emit('update:modelValue', next);
  }
</script>

<style scoped>
  .target-list-editor {
    margin-bottom: 8px;
    padding: 8px 10px;
    background: var(--el-fill-color-lighter);
    border-radius: 4px;
  }

  .target-list-editor__title {
    margin-bottom: 6px;
    font-size: 12px;
    font-weight: 600;
    color: var(--el-text-color-regular);
  }

  .target-list-editor__help {
    color: var(--el-text-color-secondary);
    cursor: help;
  }

  /* 纵向布局：类型行 + 值行，避免类型选择器挤压后面的输入框。 */
  .target-list-editor__row {
    display: flex;
    flex-direction: column;
    gap: 4px;
    margin-bottom: 8px;
    padding-bottom: 8px;
    border-bottom: 1px dashed var(--el-border-color-lighter);
  }

  .target-list-editor__row:last-of-type {
    border-bottom: none;
    margin-bottom: 4px;
  }

  .target-list-editor__row-head {
    display: flex;
    align-items: center;
    justify-content: space-between;
  }

  /* 类型选择器固定小宽度，保持紧凑。 */
  .target-list-editor__row :deep(.target-list-editor__type) {
    width: 110px;
  }

  .target-list-editor__value {
    width: 100%;
  }
</style>
