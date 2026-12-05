<template>
  <el-dialog
    v-model="visible"
    title="建议回复草稿"
    v-bind="dialogAttrs"
    :close-on-click-modal="false"
    append-to-body
    @closed="handleClosed"
  >
    <div v-loading="loading" class="suggested-reply-body">
      <el-alert
        v-if="errorMessage"
        type="warning"
        show-icon
        :closable="false"
        class="mb12"
        :title="errorMessage"
      />
      <template v-if="!loading">
        <el-form label-position="top">
          <el-form-item label="回复内容（可直接编辑）">
            <el-input
              v-model="replyText"
              type="textarea"
              :rows="10"
              maxlength="8000"
              show-word-limit
              placeholder="AI 生成的回复草稿，可编辑后插入回复"
            />
          </el-form-item>
        </el-form>
        <div v-if="references.length" class="reference-block">
          <div class="reference-title">引用来源（相似已验证案例）</div>
          <div v-for="ref in references" :key="ref.ticketId" class="reference-item">
            <span class="reference-no">{{ ref.ticketNo || '-' }}</span>
            <span v-if="ref.score !== null && ref.score !== undefined" class="reference-score">
              相似度 {{ formatPercent(ref.score) }}
            </span>
            <div class="reference-meta">根因：{{ ref.rootCauseSummary || '-' }}</div>
            <div class="reference-meta">方案：{{ ref.solutionSummary || '-' }}</div>
          </div>
        </div>
        <div v-if="modelName" class="generation-meta">由 {{ modelName }} 生成，插入后请人工审核再发送</div>
      </template>
    </div>
    <template #footer>
      <el-button @click="visible = false">取消</el-button>
      <el-button :loading="loading" @click="emit('regenerate')">重新生成</el-button>
      <el-button type="primary" :disabled="loading || !replyText.trim()" @click="handleInsert">
        插入到回复
      </el-button>
    </template>
  </el-dialog>
</template>

<script setup>
  import { computed } from 'vue';
  import { useIsMobile } from '../../hooks/useIsMobile';

  // 手机模式弹窗属性：手机全屏 / PC 固定 640px（该弹窗会从独立详情页链路打开，需自判宽度）
  const { isMobile } = useIsMobile();
  const dialogAttrs = computed(() => (isMobile.value ? { fullscreen: true } : { width: '640px' }));

  const props = defineProps({
    // 弹窗显示状态（v-model）
    modelValue: {
      type: Boolean,
      default: false,
    },
    // 生成请求进行中状态
    loading: {
      type: Boolean,
      default: false,
    },
    // AI 生成的回复草稿文本（可编辑）
    replyText: {
      type: String,
      default: '',
    },
    // 引用来源列表（相似已验证案例投影）
    references: {
      type: Array,
      default: () => [],
    },
    // 生成模型名称（展示用元信息）
    modelName: {
      type: String,
      default: '',
    },
    // 后端业务错误信息（CASE_NOT_VERIFIED / 未启用 / Provider 未配置等）
    errorMessage: {
      type: String,
      default: '',
    },
  });

  const emit = defineEmits(['update:modelValue', 'insert', 'regenerate', 'update:replyText']);

  const visible = computed({
    get: () => props.modelValue,
    set: (value) => emit('update:modelValue', value),
  });

  // 回复文本双向绑定：编辑结果实时回传父级（父级持有最终插入文本）
  const replyText = computed({
    get: () => props.replyText,
    set: (value) => emit('update:replyText', value),
  });

  /**
   * 相似度格式化为百分比（与相似面板同口径，一位小数）。
   * @param {number|null} score 相似度分值
   * @returns {string} 百分比文本
   */
  function formatPercent(score) {
    if (score === null || score === undefined) return '-';
    return `${(Number(score) * 100).toFixed(1)}%`;
  }

  /**
   * 确认插入：回传（可能已编辑的）文本，由父级切换到回复 tab 并注入编辑器。
   * @returns {void}
   */
  function handleInsert() {
    const text = String(replyText.value || '').trim();
    if (!text) return;
    emit('insert', text);
    visible.value = false;
  }

  /**
   * 弹窗关闭后清空错误提示（文本保留由父级决定，重开时可继续编辑）。
   * @returns {void}
   */
  function handleClosed() {
    emit('update:errorMessage', '');
  }
</script>

<style scoped>
  .suggested-reply-body {
    min-height: 120px;
  }
  .reference-block {
    margin-top: 4px;
    padding: 8px 12px;
    background: var(--el-fill-color-light);
    border-radius: 4px;
  }
  .reference-title {
    font-weight: 600;
    margin-bottom: 8px;
    font-size: 13px;
  }
  .reference-item {
    padding: 4px 0;
    border-top: 1px dashed var(--el-border-color-lighter);
    font-size: 12px;
  }
  .reference-item:first-of-type {
    border-top: none;
  }
  .reference-no {
    font-weight: 600;
    margin-right: 8px;
  }
  .reference-score {
    color: var(--el-color-primary);
  }
  .reference-meta {
    color: var(--el-text-color-secondary);
    line-height: 1.6;
  }
  .generation-meta {
    margin-top: 8px;
    font-size: 12px;
    color: var(--el-text-color-secondary);
  }
</style>
