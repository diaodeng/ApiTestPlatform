<template>
  <span ref="rootRef" class="form-field-help" @click.stop="toggle">
    <el-icon class="form-field-help__icon"><QuestionFilled /></el-icon>
  </span>
</template>

<script setup name="FormFieldHelp">
  /**
   * 表单字段帮助提示通用组件（纯问号图标 + 点击显示气泡）。
   *
   * 交互与样式对齐后端日志探查执行参数弹窗（BackendLogProbeCore tip-icon）：
   * - 纯问号，行内元素，跟随控件同行显示（不换行不独立成行）；
   *   由父级用 flex 容器（display:flex + align-items:center）包裹即可与控件同行；
   * - 点击问号显示气泡，再次点击或点击组件外部关闭（无悬停误触，触屏可用）；
   * - 气泡用 Teleport 浮层实现（不用 el-tooltip，规避其 hidden 延迟与
   *   外部点击关闭互相干扰导致的"闪现即消失"）。
   *
   * 用法一（label 旁）：
   *   <el-form-item>
   *     <template #label>应用编码 <FormFieldHelp content="…" /></template>
   *   </el-form-item>
   * 用法二（控件后，同一行）：
   *   <div style="display:flex;align-items:center;gap:4px;width:100%">
   *     <el-select … style="flex:1;min-width:0" />
   *     <FormFieldHelp content="…" />
   *   </div>
   */
  import { onBeforeUnmount, onMounted, ref } from 'vue';
  import { QuestionFilled } from '@element-plus/icons-vue';
  import { createHelpPopper } from './formFieldHelpTeleport';

  const props = defineProps({
    // 气泡正文（点击问号后显示）
    content: { type: String, required: true },
    // 气泡弹出位置：top/bottom
    placement: { type: String, default: 'top' },
  });

  const rootRef = ref(null);
  const visible = ref(false);
  // 浮层句柄（打开时创建，关闭时销毁）
  let popperHandle = null;

  const toggle = () => {
    if (visible.value) {
      close();
      return;
    }
    popperHandle = createHelpPopper({
      anchorEl: rootRef.value,
      content: props.content,
      placement: props.placement,
    });
    visible.value = true;
  };

  const close = () => {
    visible.value = false;
    if (popperHandle) {
      popperHandle.destroy();
      popperHandle = null;
    }
  };

  // 点击组件外部（气泡外）关闭；气泡内部点击已 stopPropagation 不会到达这里
  const handleOutsideMousedown = event => {
    if (visible.value && !rootRef.value?.contains(event.target)) {
      close();
    }
  };

  onMounted(() => document.addEventListener('mousedown', handleOutsideMousedown));
  onBeforeUnmount(() => {
    document.removeEventListener('mousedown', handleOutsideMousedown);
    close();
  });

  defineExpose({ close });
</script>

<style scoped>
  /* 纯问号，行内元素：跟随控件或 label 同行（探查页 tip-icon 同款口径） */
  .form-field-help {
    display: inline-flex;
    align-items: center;
    margin-left: 4px;
    flex: none;
  }

  .form-field-help__icon {
    color: var(--el-text-color-placeholder);
    cursor: help;
    vertical-align: middle;
    font-size: 14px;
  }

  .form-field-help:hover .form-field-help__icon {
    color: var(--el-color-primary);
  }
</style>
