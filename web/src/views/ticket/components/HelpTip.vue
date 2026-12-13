<template>
  <!-- 通用问号提示：点击弹出富文本说明（表格/多段落均可放进默认插槽），替代页面内大段 alert/说明文字 -->
  <el-popover
    placement="top-start"
    :width="width"
    trigger="click"
    :persistent="false"
    popper-class="help-tip-popover"
  >
    <template #reference>
      <el-icon class="help-tip__icon" :title="$t('ticketMain.helpTip.clickToView')"><QuestionFilled /></el-icon>
    </template>
    <div class="help-tip__content">
      <slot />
    </div>
  </el-popover>
</template>

<script setup name="TicketHelpTip">
  import { QuestionFilled } from '@element-plus/icons-vue';

  defineProps({
    // 弹出层宽度（px），长表格说明可调大
    width: {
      type: Number,
      default: 420,
    },
  });
</script>

<style scoped>
  .help-tip__icon {
    font-size: 14px;
    color: var(--el-color-primary);
    cursor: pointer;
    vertical-align: -2px;
    margin-left: 4px;
    outline: none;
  }

  .help-tip__icon:hover {
    color: var(--el-color-primary-light-3);
  }
</style>

<style>
  /* 弹出层挂在 body 下（append-to-body 场景），内容样式需全局定义 */
  .help-tip-popover {
    padding: 10px 12px;
  }

  .help-tip-popover .help-tip__content {
    font-size: 12px;
    line-height: 1.7;
    color: var(--el-text-color-regular);
    max-height: 420px;
    overflow-y: auto;
  }

  .help-tip-popover .help-tip__content p {
    margin: 4px 0;
  }

  .help-tip-popover .help-tip__content code {
    background: var(--el-fill-color-light);
    padding: 0 4px;
    border-radius: 3px;
    font-size: 12px;
  }
</style>
