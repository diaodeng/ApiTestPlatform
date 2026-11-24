<template>
  <!--
    Markdown 编辑器公共组件：左侧 textarea 编辑 + 右侧实时预览。
    渲染复用 MarkdownView（md-it + hljs），不引入第三方编辑器库。
    适用于知识条目、提示词模板等需要编写 Markdown 正文的场景。
  -->
  <div class="md-editor" :class="{ fullscreen: isFullscreen }">
    <div class="md-editor__toolbar">
      <el-button-group size="small">
        <el-button v-for="btn in toolbarButtons" :key="btn.title" :title="btn.title" @click="applyWrap(btn)">
          <span class="md-editor__toolbar-icon">{{ btn.icon }}</span>
        </el-button>
      </el-button-group>
      <div class="md-editor__toolbar-right">
        <el-button size="small" :title="isFullscreen ? '退出全屏' : '全屏编辑'" @click="isFullscreen = !isFullscreen">
          {{ isFullscreen ? '退出全屏' : '全屏' }}
        </el-button>
      </div>
    </div>
    <div class="md-editor__body">
      <el-input
        ref="textareaRef"
        v-model="innerValue"
        type="textarea"
        class="md-editor__input"
        :placeholder="placeholder"
        :rows="isFullscreen ? 0 : rows"
        :autosize="isFullscreen ? false : autosize"
        resize="vertical"
        @keydown="handleKeydown"
      />
      <div v-show="previewVisible" class="md-editor__preview">
        <div class="md-editor__preview-title">预览</div>
        <div class="md-editor__preview-body">
          <MarkdownView :content="innerValue" />
        </div>
      </div>
    </div>
  </div>
</template>

<script setup name="MarkdownEditor">
  import { ref, computed, watch, nextTick } from 'vue';
  import MarkdownView from './MarkdownView.vue';

  const props = defineProps({
    // 双向绑定的 markdown 文本
    modelValue: {
      type: String,
      default: '',
    },
    // 占位提示
    placeholder: {
      type: String,
      default: '支持 Markdown 语法',
    },
    // textarea 固定行数
    rows: {
      type: Number,
      default: 12,
    },
    // 是否默认显示预览栏
    defaultPreview: {
      type: Boolean,
      default: true,
    },
    // 自适应高度配置（透传 el-input autosize）
    autosize: {
      type: [Boolean, Object],
      default: false,
    },
  });

  const emit = defineEmits(['update:modelValue']);

  const textareaRef = ref(null);
  const isFullscreen = ref(false);
  const previewVisible = ref(props.defaultPreview);

  // 内部镜像值：外部与内部任一侧变化都同步，避免双向绑定回环
  const innerValue = computed({
    get: () => props.modelValue,
    set: (val) => emit('update:modelValue', val ?? ''),
  });

  watch(
    () => props.defaultPreview,
    (val) => {
      previewVisible.value = val;
    }
  );

  // 工具栏按钮：wrap 模式对选区前后包裹，无选区时插入占位符
  const toolbarButtons = [
    { title: '加粗', icon: 'B', before: '**', after: '**', placeholder: '加粗文本' },
    { title: '斜体', icon: 'I', before: '*', after: '*', placeholder: '斜体文本' },
    { title: '行内代码', icon: '`', before: '`', after: '`', placeholder: 'code' },
    { title: '代码块', icon: '```', before: '\n```text\n', after: '\n```\n', placeholder: '代码内容' },
    { title: '标题', icon: 'H', before: '## ', after: '', placeholder: '标题' },
    { title: '引用', icon: '❝', before: '> ', after: '', placeholder: '引用内容' },
    { title: '无序列表', icon: '•', before: '- ', after: '', placeholder: '列表项' },
    { title: '有序列表', icon: '1.', before: '1. ', after: '', placeholder: '列表项' },
    { title: '表格', icon: '⊞', before: '\n| 列1 | 列2 |\n| --- | --- |\n| 值1 | 值2 |\n', after: '', placeholder: '' },
    { title: '链接', icon: '🔗', before: '[', after: '](url)', placeholder: '链接文字' },
  ];

  /**
   * 对 textarea 当前选区执行包裹插入。
   * @param {object} btn 工具栏按钮定义
   */
  function applyWrap(btn) {
    const el = textareaRef.value?.textarea;
    if (!el) {
      // 无 textarea 引用（如全屏切换瞬间）时退化为追加
      innerValue.value = props.modelValue + btn.before + btn.placeholder + btn.after;
      return;
    }
    const start = el.selectionStart ?? props.modelValue.length;
    const end = el.selectionEnd ?? start;
    const selected = props.modelValue.slice(start, end);
    // 已有选区则包裹选区，无选区则插入占位符
    const insert = selected || btn.placeholder;
    const next = props.modelValue.slice(0, start) + btn.before + insert + btn.after + props.modelValue.slice(end);
    innerValue.value = next;
    // 等值更新后恢复焦点与光标位置
    nextTick(() => {
      el.focus();
      const cursor = start + btn.before.length + insert.length;
      el.setSelectionRange(cursor, cursor);
    });
  }

  /**
   * Tab 键插入缩进而不是移动焦点，支持在编辑器内正常缩进。
   * @param {KeyboardEvent} event 键盘事件
   */
  function handleKeydown(event) {
    if (event.key !== 'Tab') {
      return;
    }
    event.preventDefault();
    const el = event.target;
    const start = el.selectionStart ?? 0;
    const end = el.selectionEnd ?? 0;
    const value = props.modelValue;
    innerValue.value = value.slice(0, start) + '  ' + value.slice(end);
    nextTick(() => {
      el.focus();
      const cursor = start + 2;
      el.setSelectionRange(cursor, cursor);
    });
  }

  defineExpose({
    // 暴露焦点方法供弹窗打开后调用
    focus: () => textareaRef.value?.focus?.(),
  });
</script>

<style scoped>
  .md-editor {
    display: flex;
    flex-direction: column;
    width: 100%;
    border: 1px solid #dcdfe6;
    border-radius: 4px;
    background: #fff;
    overflow: hidden;
  }

  .md-editor__toolbar {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 4px 8px;
    background: #f5f7fa;
    border-bottom: 1px solid #e4e7ed;
  }

  .md-editor__toolbar-icon {
    font-size: 12px;
    font-weight: 600;
    min-width: 22px;
    display: inline-block;
    text-align: center;
  }

  .md-editor__body {
    display: flex;
    flex: 1;
    min-height: 0;
  }

  .md-editor__input {
    flex: 1;
    min-width: 0;
  }

  /* textarea 去掉自身边框，由外层容器统一描边 */
  .md-editor__input :deep(.el-textarea__inner) {
    border: none;
    box-shadow: none;
    height: 100%;
    min-height: 200px;
  }

  .md-editor__preview {
    flex: 1;
    min-width: 0;
    display: flex;
    flex-direction: column;
    border-left: 1px solid #e4e7ed;
    background: #fafafa;
  }

  .md-editor__preview-title {
    padding: 4px 10px;
    font-size: 12px;
    color: #909399;
    border-bottom: 1px dashed #e4e7ed;
  }

  .md-editor__preview-body {
    flex: 1;
    overflow: auto;
    padding: 10px 12px;
  }

  /* 全屏模式：覆盖视口。width/height/min-height 加 !important，
     防止页面级定高规则（如弹窗内 .md-editor 定高 56vh）特异性更高，
     导致全屏后显示区域仍被压在原高度、下半部分透明。 */
  .md-editor.fullscreen {
    position: fixed;
    inset: 0;
    width: 100vw !important;
    height: 100vh !important;
    height: 100dvh !important;
    max-height: none !important;
    min-height: 0 !important;
    z-index: 2500;
    border-radius: 0;
  }

  .md-editor.fullscreen .md-editor__body {
    height: calc(100vh - 42px);
    height: calc(100dvh - 42px);
  }

  .md-editor.fullscreen .md-editor__input :deep(.el-textarea__inner) {
    height: 100%;
  }
</style>
