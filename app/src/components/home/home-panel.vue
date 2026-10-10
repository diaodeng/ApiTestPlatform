<template>
  <!-- 页面滚动型面板：scroll-view 承担滚动，统一提供下拉刷新与触底加载事件 -->
  <scroll-view
    v-if="variant === 'scroll'"
    v-show="active"
    class="hp hp-scroll"
    scroll-y
    :refresher-enabled="refreshable"
    :refresher-triggered="refreshing"
    lower-threshold="150"
    @refresherrefresh="onRefresherRefresh"
    @scrolltolower="onScrollLower"
  >
    <view v-if="everActivated" class="hp-inner">
      <slot />
    </view>
  </scroll-view>

  <!-- 内部滚动型面板（fill）：高度定死撑满内容区，由面板内部自己的 scroll-view 滚动 -->
  <view v-else v-show="active" class="hp hp-fill">
    <slot v-if="everActivated" />
  </view>
</template>

<script setup>
/**
 * 宿主页模块面板通用包装组件（pages/index/index 使用）。
 * 职责：
 * - 懒挂载：everActivated 在首次激活时置真，之前不渲染插槽内容，避免宿主一进来
 *   就并发拉取全部面板数据；激活过则保持挂载（v-show 切换），切换不丢状态；
 * - 两种滚动形态（variant）：
 *   - 'scroll'：面板自身是 scroll-view，页面型内容在其内滚动；可开下拉刷新
 *     （refreshable + refreshing 状态在本组件实例内自治维护：下拉时先置 true，
 *     宿主 refresh() Promise 回落再置 false，true→false 跳变驱动 refresher 收起；
 *     触底时上报 scrolltolower 事件由宿主转发给当前面板加载下一页；
 *   - 'fill'：面板撑满内容区（flex:1 + min-height:0），内部自带 scroll-view
 *     自行滚动（如工单列表，保留下拉刷新/触底加载的原有实现）。
 * 面板数据初始化由宿主在首次激活时调用面板暴露的 init() 完成（见宿主页）。
 *
 * 刷新状态必须由本组件实例自治、不能由宿主用一个共享状态跨面板驱动：
 * 各面板常驻挂载（v-show），共享 prop 翻转会广播到所有 scroll 面板的
 * refresherTriggered watch，隐藏面板也会重复触发 refresherrefresh 事件，
 * 多实例事件叠加在 App 端跨层异步下放大成事件风暴（真机整页卡死，实测教训）。
 */
import { ref, watch } from 'vue'

const props = defineProps({
  /** 当前是否为激活面板（宿主控制） */
  active: { type: Boolean, default: false },
  /** 滚动形态：scroll=面板自带 scroll-view 滚动；fill=撑满由面板内部滚动 */
  variant: { type: String, default: 'scroll' },
  /** 是否启用下拉刷新（仅 scroll 形态有效） */
  refreshable: { type: Boolean, default: false }
})

const emit = defineEmits(['refresh', 'scrolltolower'])

/** 下拉刷新进行中（实例自治：下拉先置 true，refresh 完成后置 false 驱动收起） */
const refreshing = ref(false)

/** 是否激活过（激活过就永久保持挂载，v-show 切换不销毁） */
const everActivated = ref(false)

watch(
  () => props.active,
  (val) => {
    if (val) everActivated.value = true
  },
  { immediate: true }
)

/** 下拉刷新触发：上报宿主（宿主调用当前面板 refresh 并通过 done 回调收尾） */
function onRefresherRefresh() {
  if (refreshing.value) return
  refreshing.value = true
  emit('refresh', () => {
    refreshing.value = false
  })
}

/** 滚动触底：上报宿主（宿主转发给当前面板 loadMore） */
function onScrollLower() {
  emit('scrolltolower')
}
</script>

<style scoped>
.hp {
  /* 面板占满宿主头部以下的剩余内容区 */
  flex: 1;
  min-height: 0;
}
.hp-scroll {
  background-color: #f5f6fa;
}
.hp-fill {
  display: flex;
  flex-direction: column;
  background-color: #f5f6fa;
}
/* scroll 形态的内容内衬：保证短内容面板（如同步操作）背景铺满可视区 */
.hp-inner {
  min-height: 100%;
  display: flex;
  flex-direction: column;
}
</style>
