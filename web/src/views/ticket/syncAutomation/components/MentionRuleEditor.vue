<template>
  <div class="mention-rule-editor">
    <div v-if="!rules.length" class="mention-rule-editor__empty">
      {{ emptyText }}
    </div>
    <div v-for="(rule, ruleIndex) in rules" :key="`rule-${ruleIndex}`" class="mention-rule-editor__rule">
      <div class="mention-rule-editor__rule-header">
        <span class="mention-rule-editor__rule-index">规则{{ ruleIndex + 1 }}</span>
        <el-input
          v-model="rule.name"
          placeholder="规则名（选填，用于日志与预览展示）"
          class="mention-rule-editor__rule-name"
        />
        <el-button
          type="danger"
          link
          icon="Delete"
          @click="removeRule(ruleIndex)"
        >删除</el-button>
      </div>
      <el-input
        v-model="rule.condition"
        type="textarea"
        :rows="2"
        :placeholder="conditionPlaceholder"
        class="mention-rule-editor__condition"
      />
      <div class="mention-rule-editor__hint-row">
        <span class="mention-rule-editor__hint">条件留空表示匹配所有工单（作为兜底规则时请放在列表最后）。</span>
        <slot name="condition-help" />
      </div>
      <target-list-editor
        v-model="rule.targets"
        :title="targetsTitle"
        :field-options="fieldOptions"
        add-text="添加目标"
      />
      <target-list-editor
        v-model="rule.fallbacks"
        :title="fallbacksTitle"
        :field-options="fieldOptions"
        add-text="添加兜底"
      />
    </div>
    <el-button type="primary" plain icon="Plus" @click="addRule">添加规则</el-button>
  </div>
</template>

<script setup>
  /**
   * 圈人规则编辑器（通用组件）。
   *
   * 供两处复用：
   * 1. 群推送卡片 mentionRules —— 条件满足时消息 @ 谁；
   * 2. 按人催办卡片 receiverRules —— 条件满足时催办发给谁。
   *
   * 规则结构：{ name, condition, targets: [{type, value}], fallbacks: [{type, value}] }
   * - targets 可为空：没配推送人时直接走 fallbacks 兜底；
   * - 兜底仍解析不出人时由后端回退现状行为（四角色 / person 模式）。
   */
  import { computed } from 'vue';
  import TargetListEditor from './TargetListEditor.vue';

  const props = defineProps({
    /** 规则列表（v-model），随父级 form 双向绑定。 */
    modelValue: { type: Array, default: () => [] },
    /** 目标区标题（区分群推送/催办语境）。 */
    targetsTitle: { type: String, default: '推送人员（可空，空则用兜底）' },
    fallbacksTitle: { type: String, default: '兜底人员（目标解析为空时启用）' },
    /** 无规则时的占位文案。 */
    emptyText: { type: String, default: '未配置规则：默认圈定工单四类角色（提单人/1线/当前处理人/内部负责人）。' },
    conditionPlaceholder: {
      type: String,
      default: "例: internal_priority in ['P0','P1'] and module_name == 'POS'；留空=匹配所有工单",
    },
    /** 字段目标可选项（下拉+自由输入）。 */
    fieldOptions: { type: Array, default: () => [] },
  });

  const emit = defineEmits(['update:modelValue']);

  /** 直接代理父级数组引用，规则项内部字段修改无需整组替换。 */
  const rules = computed(() => props.modelValue || []);

  function addRule() {
    const next = [
      ...rules.value,
      { name: '', condition: '', targets: [], fallbacks: [{ type: 'field', value: ['internal_owner_name'] }] },
    ];
    emit('update:modelValue', next);
  }

  function removeRule(index) {
    const next = rules.value.filter((_, i) => i !== index);
    emit('update:modelValue', next);
  }
</script>

<style scoped>
  .mention-rule-editor__empty {
    margin-bottom: 8px;
    padding: 8px 12px;
    font-size: 12px;
    color: var(--el-text-color-secondary);
    background: var(--el-fill-color-lighter);
    border-radius: 4px;
  }

  .mention-rule-editor__rule {
    margin-bottom: 12px;
    padding: 12px;
    border: 1px solid var(--el-border-color-lighter);
    border-radius: 6px;
  }

  .mention-rule-editor__rule-header {
    display: flex;
    gap: 8px;
    align-items: center;
    margin-bottom: 8px;
  }

  .mention-rule-editor__rule-index {
    flex-shrink: 0;
    font-weight: 600;
  }

  .mention-rule-editor__rule-name {
    flex: 1;
  }

  .mention-rule-editor__condition {
    margin-bottom: 4px;
  }

  .mention-rule-editor__hint-row {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 8px;
    margin-bottom: 8px;
  }

  .mention-rule-editor__hint {
    font-size: 12px;
    color: var(--el-text-color-secondary);
  }
</style>
