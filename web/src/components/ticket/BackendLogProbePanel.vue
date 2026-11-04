<script setup name="BackendLogProbePanel">
  /**
   * 后端日志探查面板（工单详情-日志拉取页签内）——薄壳组件。
   *
   * 探查逻辑全部在公共核心 BackendLogProbeCore（独立页 backendLogProbe/index.vue
   * 与本面板共用）；本组件只负责注入工单上下文（compact 紧凑布局 + 从工单提取 tid）。
   */
  import BackendLogProbeCore from '@/components/ticket/BackendLogProbeCore.vue';

  const props = defineProps({
    ticket: {
      type: Object,
      default: null,
    },
  });
</script>

<template>
  <BackendLogProbeCore compact :ticket="ticket" />
</template>
