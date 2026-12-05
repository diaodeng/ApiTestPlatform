import { computed } from 'vue';
import { useWindowSize } from '@vueuse/core';

/**
 * 移动端判定 composable。
 *
 * 背景：全局 appStore.device 只在 Layout 组件内监听窗口宽度切换（layout/index.vue），
 * 独立详情页（/ticket/detail/:id）等顶层路由不在 Layout 内，device 恒为 desktop，
 * 不能依赖全局状态。本 composable 用 useWindowSize 自判窗口宽度，
 * 独立页与 Layout 内页面均可使用。
 *
 * 断点口径：768px，与项目内 @media (max-width:768px) 既有惯例一致；
 * 注意与 Layout 的 992px mobile 断点不同（992 是侧边栏抽屉化口径，768 是业务页面手机适配口径）。
 *
 * @param {number} [breakpoint=768] 宽度上限（不含），小于该值判定为手机模式
 * @returns {{ isMobile: import('vue').ComputedRef<boolean> }} isMobile 响应式判定结果
 */
export function useIsMobile(breakpoint = 768) {
  const { width } = useWindowSize();
  const isMobile = computed(() => width.value - 1 < breakpoint);
  return { isMobile };
}
