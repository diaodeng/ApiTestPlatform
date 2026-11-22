<script setup>
  /** 原始 JSON 只读详情：不通过表单支持的扩展键在此可见，便于保存前核对。 */
  import { computed } from 'vue';
  import { parseResourceContent, previewPlaybookSteps, readResourceField, unsupportedResourceKeys } from './resourceContent.js';

  const props = defineProps({ row: { type: Object, required: true } });
  const parsed = computed(() => {
    try { return parseResourceContent(props.row.content); } catch { return null; }
  });
  const raw = computed(() => typeof props.row.content === 'string' ? props.row.content : JSON.stringify(props.row.content, null, 2));
  const unsupported = computed(() => parsed.value ? unsupportedResourceKeys(props.row.resourceType, parsed.value) : []);
  const steps = computed(() => props.row.resourceType === 'playbook' && parsed.value ? previewPlaybookSteps(parsed.value) : []);
  const hints = step => {
    const value = readResourceField(step, 'toolHints', []);
    return Array.isArray(value) ? value : [];
  };
</script>

<template>
  <div class="resource-detail">
    <el-descriptions :column="1" border>
      <el-descriptions-item label="标题">{{ row.title }}</el-descriptions-item>
      <el-descriptions-item label="资源类型">{{ row.resourceType }}</el-descriptions-item>
      <el-descriptions-item label="资源键">{{ row.resourceKey || row.title }}</el-descriptions-item>
    </el-descriptions>
    <el-alert v-if="!parsed" type="error" show-icon :closable="false" title="资源内容格式错误：禁止通过表单编辑，原始内容如下" style="margin-top: 12px" />
    <el-alert v-if="unsupported.length" type="info" show-icon :closable="false" :title="`表单未支持字段：${unsupported.join('、')}；编辑时将原样保留，请保存前核对。`" style="margin-top: 12px" />
    <template v-if="parsed && row.resourceType === 'playbook'">
      <h4>排查步骤（共 {{ steps.length }} 步；AI 提示词展示前 10 步）</h4>
      <ol><li v-for="(step, index) in steps" :key="index"><strong>{{ step.title }}</strong><span v-if="step.detail">：{{ step.detail }}</span><span v-if="hints(step).length"> [手段：{{ hints(step).join('、') }}]</span></li></ol>
      <div v-if="!steps.length">暂无有效步骤标题</div>
    </template>
    <h4>原始 JSON</h4>
    <pre>{{ raw }}</pre>
  </div>
</template>

<style scoped>
  .resource-detail { max-height: 68vh; overflow: auto; }
  .resource-detail h4 { margin: 16px 0 8px; }
  .resource-detail pre { white-space: pre-wrap; overflow-wrap: anywhere; background: #f5f7fa; padding: 12px; border-radius: 4px; }
  .resource-detail ol { line-height: 1.7; overflow-wrap: anywhere; }
</style>
