<script setup>
  /** 排查手册独立步骤编辑器；只修改结构化步骤，不将用户正文拆解为分隔符文本。 */
  const props = defineProps({ modelValue: { type: Array, required: true } });
  const emit = defineEmits(['update:modelValue']);
  /** 按行更新并复制数组，避免直接更改父组件的原始内容。 */
  const updateStep = (index, key, value) => {
    const steps = props.modelValue.map((step, position) => position === index ? { ...step, [key]: value } : step);
    emit('update:modelValue', steps);
  };
  /** 新增空步骤，保存时由父级验证标题。 */
  const addStep = () => emit('update:modelValue', [...props.modelValue, { title: '', detail: '', toolHintsText: '' }]);
  /** 删除所选步骤。 */
  const removeStep = index => emit('update:modelValue', props.modelValue.filter((_, position) => position !== index));
  /** 上移或下移步骤，排序直接决定 AI 取证顺序。 */
  const moveStep = (index, offset) => {
    const steps = [...props.modelValue];
    [steps[index], steps[index + offset]] = [steps[index + offset], steps[index]];
    emit('update:modelValue', steps);
  };
</script>

<template>
  <div class="playbook-editor">
    <div v-for="(step, index) in modelValue" :key="index" class="playbook-step">
      <div class="playbook-step__heading">
        <strong>{{ $t('diagConfig.playbook.stepNo', { index: index + 1 }) }}</strong>
        <span class="playbook-step__actions">
          <el-button link type="primary" :disabled="index === 0" @click="moveStep(index, -1)">{{ $t('diagConfig.playbook.moveUp') }}</el-button>
          <el-button link type="primary" :disabled="index === modelValue.length - 1" @click="moveStep(index, 1)">{{ $t('diagConfig.playbook.moveDown') }}</el-button>
          <el-button link type="danger" @click="removeStep(index)">{{ $t('common.button.delete') }}</el-button>
        </span>
      </div>
      <el-input :model-value="step.title" maxlength="200" show-word-limit :placeholder="$t('diagConfig.playbook.titlePlaceholder')" @update:model-value="value => updateStep(index, 'title', value)" />
      <el-input :model-value="step.detail" type="textarea" :rows="2" :placeholder="$t('diagConfig.playbook.detailPlaceholder')" @update:model-value="value => updateStep(index, 'detail', value)" />
      <el-input :model-value="step.toolHintsText" :placeholder="$t('diagConfig.playbook.toolHintsPlaceholder')" @update:model-value="value => updateStep(index, 'toolHintsText', value)" />
    </div>
    <el-button type="primary" plain @click="addStep">{{ $t('diagConfig.playbook.addStep') }}</el-button>
    <div class="playbook-editor__tip">{{ $t('diagConfig.playbook.editorTip', { count: modelValue.length }) }}</div>
  </div>
</template>

<style scoped>
  .playbook-editor { width: 100%; min-width: 0; }
  .playbook-step { border: 1px solid #dcdfe6; border-radius: 4px; padding: 10px; margin-bottom: 10px; display: grid; gap: 8px; }
  .playbook-step__heading { display: flex; align-items: center; justify-content: space-between; gap: 8px; flex-wrap: wrap; }
  .playbook-step__actions { display: flex; flex-wrap: wrap; }
  .playbook-editor__tip { color: #909399; font-size: 12px; line-height: 1.5; margin-top: 8px; }
</style>
