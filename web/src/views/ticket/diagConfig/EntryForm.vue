<script setup>
  /** 条目作用域/元数据公共表单：资源与知识弹窗复用，字段值不因联动隐藏而被清空。 */
  import { computed } from 'vue';
  import { useI18n } from 'vue-i18n';
  import MarkdownEditor from '@/components/common/MarkdownEditor.vue';
  import ResourceContentFields from './ResourceContentFields.vue';

  const props = defineProps({
    form: { type: Object, required: true }, scopeOptions: { type: Array, required: true },
    resourceOptions: { type: Array, required: true }, projectOptions: { type: Array, required: true },
    moduleOptions: { type: Array, required: true }, appCodeOptions: { type: Array, required: true },
    unsupportedKeys: { type: Array, default: () => [] },
  });
  const emit = defineEmits(['scope-change', 'project-change']);
  const { t } = useI18n();
  const needProject = computed(() => ['project', 'module_project'].includes(props.form.scopeType));
  const needModule = computed(() => ['module_common', 'module_project'].includes(props.form.scopeType));
</script>

<template>
  <el-form label-width="110px" class="diag-entry-form">
    <el-row :gutter="12">
      <el-col :xs="24" :sm="12"><el-form-item :label="$t('diagConfig.entryForm.scope')" required><el-select v-model="form.scopeType" @change="emit('scope-change')"><el-option v-for="item in scopeOptions" :key="item.value" :label="item.label" :value="item.value" /></el-select></el-form-item></el-col>
      <el-col :xs="24" :sm="12"><el-form-item :label="$t('diagConfig.entryForm.entryType')"><el-tag :type="form.entryType === 'resource' ? 'primary' : 'success'">{{ form.entryType === 'resource' ? $t('diagConfig.entryType.resource') : $t('diagConfig.entryType.knowledge') }}</el-tag></el-form-item></el-col>
    </el-row>
    <el-row :gutter="12">
      <el-col v-if="needProject" :xs="24" :sm="12"><el-form-item :label="$t('diagConfig.entryForm.project')" required><el-select v-model="form.projectId" filterable @change="value => emit('project-change', value)"><el-option v-for="item in projectOptions" :key="item.projectId" :label="item.projectName" :value="item.projectId" /></el-select></el-form-item></el-col>
      <el-col v-if="needModule" :xs="24" :sm="12"><el-form-item :label="$t('diagConfig.entryForm.module')" required><el-select v-model="form.moduleCode" filterable allow-create default-first-option :placeholder="$t('diagConfig.entryForm.modulePlaceholder')"><el-option v-for="item in moduleOptions" :key="item.moduleCode" :label="`${item.moduleName || item.moduleCode} (${item.moduleCode})`" :value="item.moduleCode" /></el-select></el-form-item></el-col>
    </el-row>
    <el-row :gutter="12">
      <el-col :xs="24" :sm="12"><el-form-item :label="$t('diagConfig.entryForm.title')" required><el-input v-model="form.title" maxlength="200" :placeholder="$t('diagConfig.entryForm.titlePlaceholder')" /></el-form-item></el-col>
      <el-col v-if="form.entryType === 'resource'" :xs="24" :sm="12"><el-form-item :label="$t('diagConfig.table.resourceType')" required><el-select v-model="form.resourceType" :disabled="!!form.entryId"><el-option v-for="item in resourceOptions" :key="item.value" :label="item.label" :value="item.value" /></el-select></el-form-item></el-col>
    </el-row>
    <template v-if="form.entryType === 'resource'">
      <el-alert v-if="unsupportedKeys.length" type="info" show-icon :closable="false" :title="t('diagConfig.msg.retainedFieldsTip', { fields: unsupportedKeys.join(t('diagConfig.msg.listSeparator')) })" style="margin-bottom: 12px" />
      <ResourceContentFields :form="form" :app-code-options="appCodeOptions" />
    </template>
    <el-form-item v-else :label="$t('diagConfig.entryForm.content')" required class="knowledge-body"><MarkdownEditor v-model="form.contentMarkdown" :rows="18" :placeholder="$t('diagConfig.entryForm.contentPlaceholder')" /></el-form-item>
    <el-row :gutter="12">
      <el-col :xs="24" :sm="12"><el-form-item :label="$t('diagConfig.entryForm.tags')"><el-input v-model="form.tags" :placeholder="$t('diagConfig.entryForm.tagsPlaceholder')" /></el-form-item></el-col>
      <el-col :xs="24" :sm="12"><el-form-item :label="$t('diagConfig.entryForm.sourceUrl')"><el-input v-model="form.sourceUrl" :placeholder="$t('diagConfig.entryForm.sourceUrlPlaceholder')" /></el-form-item></el-col>
    </el-row>
    <el-row :gutter="12">
      <el-col :xs="24" :sm="12"><el-form-item :label="$t('diagConfig.entryForm.sort')"><el-input-number v-model="form.sort" :min="0" controls-position="right" /></el-form-item></el-col>
      <el-col :xs="24" :sm="12"><el-form-item :label="$t('diagConfig.dict.enabled')"><el-switch v-model="form.enabled" /></el-form-item></el-col>
    </el-row>
  </el-form>
</template>

<style scoped>
  .diag-entry-form :deep(.el-select) { width: 100%; }
  .diag-entry-form :deep(.el-form-item__content) { min-width: 0; }
  .knowledge-body :deep(.el-form-item__content) { min-width: 0; }
  @media (max-width: 600px) {
    .diag-entry-form { --el-form-label-font-size: 12px; }
    .diag-entry-form :deep(.el-form-item__label) { width: 86px !important; }
    .diag-entry-form :deep(.el-form-item__content) { margin-left: 0 !important; }
  }
</style>
