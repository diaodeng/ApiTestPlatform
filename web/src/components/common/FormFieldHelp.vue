<template>
  <span class="form-field-help">
    <span v-if="label" class="form-field-help__label">{{ label }}</span>
    <el-tooltip
      v-model:visible="visible"
      :content="content"
      :placement="placement"
      :popper-class="'form-field-help-popper'"
      trigger="click"
    >
      <span class="form-field-help__icon-wrap" @click.stop="visible = !visible">
        <el-icon class="form-field-help__icon"><QuestionFilled /></el-icon>
      </span>
    </el-tooltip>
  </span>
</template>

<script setup name="FormFieldHelp">
  /**
   * 表单字段帮助提示通用组件（问号图标 + 点击显示气泡）。
   *
   * 使用场景：配置页字段旁需要解释"数据来源/维护入口/取值影响"时使用，
   * 替代纯悬停 tooltip——点击才显示，不会因鼠标划过误触，触屏也可用。
   * 点击组件外部自动关闭（document 级监听，组件卸载时移除）。
   *
   * 用法：
   *   <FormFieldHelp label="数据源=探查配置应用注册表" content="气泡正文…" />
   *   <FormFieldHelp content="只有气泡、无前置灰字" />
   */
  import { getCurrentInstance, onBeforeUnmount, onMounted, ref } from 'vue';
  import { QuestionFilled } from '@element-plus/icons-vue';

  const props = defineProps({
    // 问号前置的可选灰字说明（短文案，长文案放 content 气泡）
    label: { type: String, default: '' },
    // 气泡正文（点击问号后显示）
    content: { type: String, required: true },
    // 气泡弹出位置，默认上方
    placement: { type: String, default: 'top' },
  });

  const { proxy } = getCurrentInstance();
  const visible = ref(false);

  // 点击组件外部关闭气泡（mousedown 阶段判定，避免与内部 click.stop 冲突）
  const handleOutsideClick = event => {
    if (!visible.value) return;
    const el = proxy.$el;
    if (el && !el.contains(event.target)) {
      // 气泡 popper 挂在 body 下，点击气泡正文本身也不应关闭
      const popper = document.querySelector('.form-field-help-popper');
      if (popper && popper.contains(event.target)) return;
      visible.value = false;
    }
  };

  onMounted(() => document.addEventListener('mousedown', handleOutsideClick));
  onBeforeUnmount(() => document.removeEventListener('mousedown', handleOutsideClick));
</script>

<style scoped>
  .form-field-help {
    display: inline-flex;
    align-items: center;
    /* 与后端日志探查配置卡 form-tip 同款口径：内联灰字，与控件同行不换行 */
    margin-left: 8px;
    color: var(--el-text-color-secondary);
    font-size: 12px;
  }

  .form-field-help__icon-wrap {
    display: inline-flex;
    align-items: center;
    margin-left: 4px;
    cursor: pointer;
  }

  .form-field-help__icon {
    color: var(--el-text-color-secondary);
    cursor: help;
  }
</style>

<style>
  /* 气泡 popper 挂在 body 下，scoped 样式覆盖不到，用全局类控制宽度与换行 */
  .form-field-help-popper {
    max-width: 360px;
    line-height: 1.6;
  }
</style>
