<script setup>
  /** 条目作用域/元数据公共表单：资源与知识弹窗复用，字段值不因联动隐藏而被清空。 */
  import { computed } from 'vue';
  import MarkdownEditor from '@/components/common/MarkdownEditor.vue';
  import ResourceContentFields from './ResourceContentFields.vue';

  const props = defineProps({
    form: { type: Object, required: true }, scopeOptions: { type: Array, required: true },
    resourceOptions: { type: Array, required: true }, projectOptions: { type: Array, required: true },
    moduleOptions: { type: Array, required: true }, appCodeOptions: { type: Array, required: true },
    unsupportedKeys: { type: Array, default: () => [] },
  });
  const emit = defineEmits(['scope-change', 'project-change']);
  const needProject = computed(() => ['project', 'module_project'].includes(props.form.scopeType));
  const needModule = computed(() => ['module_common', 'module_project'].includes(props.form.scopeType));
</script>

<template>
  <el-form label-width="110px" class="diag-entry-form">
    <el-row :gutter="12">
      <el-col :xs="24" :sm="12"><el-form-item label="作用域" required><el-select v-model="form.scopeType" @change="emit('scope-change')"><el-option v-for="item in scopeOptions" :key="item.value" :label="item.label" :value="item.value" /></el-select></el-form-item></el-col>
      <el-col :xs="24" :sm="12"><el-form-item label="条目类型"><el-tag :type="form.entryType === 'resource' ? 'primary' : 'success'">{{ form.entryType === 'resource' ? '资源映射' : '排查知识' }}</el-tag></el-form-item></el-col>
    </el-row>
    <el-row :gutter="12">
      <el-col v-if="needProject" :xs="24" :sm="12"><el-form-item label="项目" required><el-select v-model="form.projectId" filterable @change="value => emit('project-change', value)"><el-option v-for="item in projectOptions" :key="item.projectId" :label="item.projectName" :value="item.projectId" /></el-select></el-form-item></el-col>
      <el-col v-if="needModule" :xs="24" :sm="12"><el-form-item label="模块" required><el-select v-model="form.moduleCode" filterable allow-create default-first-option placeholder="选择或输入模块编码"><el-option v-for="item in moduleOptions" :key="item.moduleCode" :label="`${item.moduleName || item.moduleCode} (${item.moduleCode})`" :value="item.moduleCode" /></el-select></el-form-item></el-col>
    </el-row>
    <el-row :gutter="12">
      <el-col :xs="24" :sm="12"><el-form-item label="标题" required><el-input v-model="form.title" maxlength="200" placeholder="列表展示与关键词匹配" /></el-form-item></el-col>
      <el-col v-if="form.entryType === 'resource'" :xs="24" :sm="12"><el-form-item label="资源类型" required><el-select v-model="form.resourceType" :disabled="!!form.entryId"><el-option v-for="item in resourceOptions" :key="item.value" :label="item.label" :value="item.value" /></el-select></el-form-item></el-col>
    </el-row>
    <template v-if="form.entryType === 'resource'">
      <el-alert v-if="unsupportedKeys.length" type="info" show-icon :closable="false" :title="`未支持字段：${unsupportedKeys.join('、')}；保存时原样保留，请核对资源详情的原始 JSON。`" style="margin-bottom: 12px" />
      <ResourceContentFields :form="form" :app-code-options="appCodeOptions" />
    </template>
    <el-form-item v-else label="知识正文" required class="knowledge-body"><MarkdownEditor v-model="form.contentMarkdown" :rows="18" placeholder="排查经验正文，支持 Markdown" /></el-form-item>
    <el-row :gutter="12">
      <el-col :xs="24" :sm="12"><el-form-item label="标签"><el-input v-model="form.tags" placeholder="逗号分隔，如：支付,超时,tid" /></el-form-item></el-col>
      <el-col :xs="24" :sm="12"><el-form-item label="原文链接"><el-input v-model="form.sourceUrl" placeholder="飞书等文档链接（备查）" /></el-form-item></el-col>
    </el-row>
    <el-row :gutter="12">
      <el-col :xs="24" :sm="12"><el-form-item label="排序"><el-input-number v-model="form.sort" :min="0" controls-position="right" /></el-form-item></el-col>
      <el-col :xs="24" :sm="12"><el-form-item label="启用"><el-switch v-model="form.enabled" /></el-form-item></el-col>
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
