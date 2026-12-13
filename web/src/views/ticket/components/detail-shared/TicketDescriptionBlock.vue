<script setup name="TicketDescriptionBlock">
  import { computed, ref, watch } from 'vue';
  import { useI18n } from 'vue-i18n';

  const { t } = useI18n();

  /**
   * 工单描述与 AI 翻译共享展示块。
   * 供列表详情弹窗和独立详情页复用。
   * 原文与译文用 tab 切换展示（避免两段长文本独立折叠把区域撑得很长），
   * 内容区固定高度内部滚动，保证下方"概览/评论"等入口不被长描述顶出首屏；
   * 支持全屏阅读，全屏时占满视口便于查看超长内容。
   * "翻译"按钮为写操作（触发 AI 翻译），通过 allowTranslate 控制是否展示，权限由 v-hasPermi 控制。
   */
  const props = defineProps({
    // 展示的工单原文（翻译前的原始描述）
    originalDescription: {
      type: String,
      default: '',
    },
    // AI 翻译结果；为空时不展示翻译 tab
    aiTranslation: {
      type: String,
      default: '',
    },
    // 是否允许手动触发翻译；只读入口传 false
    allowTranslate: {
      type: Boolean,
      default: false,
    },
    // 翻译请求进行中状态
    translateLoading: {
      type: Boolean,
      default: false,
    },
    // 描述区内容封顶高度（px）：内容少时按实际高度展示，超过则内部滚动
    contentHeight: {
      type: Number,
      default: 320,
    },
  });

  const emit = defineEmits(['translate']);

  // 当前激活的 tab：原文默认选中；翻译完成后自动切到译文 tab 便于直接查看
  const activeTab = ref('original');

  // 全屏阅读状态：切换工单时退出全屏并回到原文 tab
  const fullscreen = ref(false);

  watch(
    () => [props.originalDescription, props.aiTranslation],
    () => {
      activeTab.value = 'original';
      fullscreen.value = false;
    }
  );

  // 翻译按钮触发时记住当前 tab；翻译完成后（译文出现且加载结束）自动切到译文
  watch(
    () => [props.aiTranslation, props.translateLoading],
    ([translation, loading], [prevTranslation]) => {
      if (!loading && translation && translation !== prevTranslation) {
        activeTab.value = 'translation';
      }
    }
  );

  // 是否有译文可展示：无译文时隐藏翻译 tab，只显示原文
  const hasTranslation = computed(() => Boolean(String(props.aiTranslation || '').trim()));

  // 内容区动态样式：普通态按内容自适应、封顶 contentHeight 内部滚动（短描述不留大片空白），
  // 全屏态占满视口剩余空间
  const contentStyle = computed(() => {
    if (fullscreen.value) {
      return { height: 'calc(100vh - 120px)' };
    }
    return { maxHeight: `${props.contentHeight}px` };
  });

  /**
   * 切换全屏阅读状态；进入全屏时锁定页面滚动避免背景跟着滚。
   * @returns {void}
   */
  function toggleFullscreen() {
    fullscreen.value = !fullscreen.value;
  }
</script>

<template>
  <section :class="['description-block', { 'description-block--fullscreen': fullscreen }]">
    <div class="description-label">
      <el-tabs v-model="activeTab" class="description-tabs">
        <el-tab-pane :label="$t('ticketMain.descBlock.tabOriginal')" name="original" />
        <el-tab-pane v-if="hasTranslation" :label="$t('ticketMain.descBlock.tabAiTranslation')" name="translation" />
      </el-tabs>
      <div class="description-actions">
        <el-button
          v-if="allowTranslate"
          link
          type="primary"
          :loading="translateLoading"
          @click="emit('translate')"
          v-hasPermi="['ticket:ticket:edit']"
        >
          {{ $t('ticketMain.descBlock.translate') }}
        </el-button>
        <el-button link type="primary" @click="toggleFullscreen">
          {{ fullscreen ? $t('ticketMain.descBlock.exitFullscreen') : $t('ticketMain.descBlock.fullscreen') }}
        </el-button>
      </div>
    </div>
    <div :class="['description-content', { 'description-content--fullscreen': fullscreen }]" :style="contentStyle">
      <div v-show="activeTab === 'original'" class="description-text">{{ originalDescription || '-' }}</div>
      <div v-if="hasTranslation" v-show="activeTab === 'translation'" class="description-text">{{ aiTranslation }}</div>
    </div>
  </section>
</template>

<style scoped>
  .description-block {
    display: flex;
    flex-direction: column;
  }

  /* 全屏态：脱离文档流占满视口，背景压暗聚焦阅读 */
  .description-block--fullscreen {
    position: fixed;
    inset: 16px;
    z-index: 3000;
    background: var(--el-bg-color, #fff);
    border-radius: 8px;
    padding: 12px 16px;
    box-shadow: 0 8px 32px rgba(0, 0, 0, 0.35);
  }

  .description-label {
    display: flex;
    align-items: flex-start;
    justify-content: space-between;
    gap: 12px;
    font-weight: 600;
    color: #303133;
  }

  /* tab 头去掉自带下边距，与右侧按钮行对齐 */
  .description-tabs :deep(.el-tabs__header) {
    margin-bottom: 8px;
  }

  .description-actions {
    display: flex;
    align-items: center;
    gap: 0;
    padding-top: 4px;
  }

  .description-content {
    overflow: auto;
    padding: 12px;
    border: 1px solid #ebeef5;
    border-radius: 6px;
    background: #fafafa;
  }

  .description-content--fullscreen {
    flex: 1;
    min-height: 0;
    background: var(--el-bg-color, #fff);
  }

  .description-text {
    white-space: pre-line;
    word-break: break-word;
  }
</style>
