<template>
  <el-card class="condition-editor" shadow="never">
    <template #header>
      <span>{{ resolvedTitle }}</span>
      <slot name="header-extra"></slot>
      <el-button
        v-if="editable"
        class="add-btn"
        type="primary"
        icon="Plus"
        @click="addCondition"
      >{{ resolvedAddButtonText }}</el-button>
    </template>

    <div v-if="conditionList.length === 0" class="empty-text">{{ resolvedEmptyText }}</div>

    <div v-for="(cond, idx) in conditionList" :key="idx" class="condition-item">
      <el-row :gutter="10">
        <el-col :span="5">
          <el-select v-model="cond.source" :disabled="!editable" :placeholder="t('hrmWidgets.mock.condition.sourcePlaceholder')">
            <el-option :label="t('hrmWidgets.mock.condition.sourceQuery')" value="query" />
            <el-option :label="t('hrmWidgets.mock.condition.sourceHeader')" value="header" />
            <el-option :label="t('hrmWidgets.mock.condition.sourceBody')" value="body" />
            <el-option :label="t('hrmWidgets.mock.condition.sourcePath')" value="path" />
          </el-select>
        </el-col>

        <el-col :span="5">
          <el-input v-model="cond.key" :disabled="!editable" :placeholder="t('hrmWidgets.mock.condition.keyPlaceholder')" />
        </el-col>

        <el-col :span="4">
          <el-select v-model="cond.operator" :disabled="!editable" :placeholder="t('hrmWidgets.mock.condition.operatorPlaceholder')">
            <el-option :label="t('hrmWidgets.mock.condition.opEqual')" value="=" />
            <el-option :label="t('hrmWidgets.mock.condition.opNotEqual')" value="!=" />
            <el-option :label="t('hrmWidgets.mock.condition.opGreaterThan')" value=">" />
            <el-option :label="t('hrmWidgets.mock.condition.opLessThan')" value="<" />
            <el-option :label="t('hrmWidgets.mock.condition.opContains')" value="contains" />
            <el-option :label="t('hrmWidgets.mock.condition.opRegex')" value="regex" />
            <el-option :label="t('hrmWidgets.mock.condition.opRegexSearch')" value="regex_search" />
            <el-option :label="t('hrmWidgets.mock.condition.opExists')" value="exists" />
          </el-select>
        </el-col>

        <el-col :span="5">
          <el-input
            v-model="cond.value"
            :disabled="!editable || cond.operator === 'exists'"
            :placeholder="t('hrmWidgets.mock.condition.valuePlaceholder')"
          />
        </el-col>

        <el-col :span="3">
          <el-select v-model="cond.data_type" :disabled="!editable" :placeholder="t('hrmWidgets.mock.condition.typePlaceholder')">
            <el-option :label="t('hrmWidgets.mock.condition.typeStr')" value="str" />
            <el-option :label="t('hrmWidgets.mock.condition.typeNumber')" value="number" />
            <el-option :label="t('hrmWidgets.mock.condition.typeBool')" value="bool" />
          </el-select>
        </el-col>

        <el-col :span="2">
          <el-button
            v-if="editable"
            type="danger"
            icon="Delete"
            @click="removeCondition(idx)"
          />
        </el-col>
      </el-row>
    </div>
  </el-card>
</template>

<script setup>
  import { computed, watchEffect } from 'vue';
  import { useI18n } from 'vue-i18n';

  const { t } = useI18n();
  const conditionList = defineModel({ type: Array, default: () => [] });

  const props = defineProps({
    title: { type: String, default: undefined },
    addButtonText: { type: String, default: undefined },
    editable: { type: Boolean, default: true },
    emptyText: { type: String, default: undefined },
  });

  // 展示默认文案走 i18n，调用方传入了自定义文案则优先使用
  const resolvedTitle = computed(() => props.title ?? t('hrmWidgets.mock.condition.conditionTitle'));
  const resolvedAddButtonText = computed(() => props.addButtonText ?? t('hrmWidgets.mock.condition.addCondition'));
  const resolvedEmptyText = computed(() => props.emptyText ?? t('hrmWidgets.mock.condition.noCondition'));

  const editable = computed(() => props.editable);

  function createCondition() {
    return {
      source: 'query',
      key: '',
      operator: '=',
      value: '',
      data_type: 'str',
    };
  }

  function addCondition() {
    if (!Array.isArray(conditionList.value)) {
      conditionList.value = [];
    }
    conditionList.value.push(createCondition());
  }

  function removeCondition(index) {
    if (!Array.isArray(conditionList.value)) {
      conditionList.value = [];
      return;
    }
    conditionList.value.splice(index, 1);
  }

  watchEffect(() => {
    if (!Array.isArray(conditionList.value)) {
      conditionList.value = [];
    }
  });
</script>

<style scoped>
  .condition-editor :deep(.el-card__header) {
    display: flex;
    align-items: center;
    gap: 10px;
  }

  .add-btn {
    margin-left: auto;
  }

  .empty-text {
    color: #909399;
    padding: 6px 2px;
  }

  .condition-item {
    margin-bottom: 12px;
    padding: 10px;
    border: 1px solid #ebeef5;
    border-radius: 4px;
  }
</style>
