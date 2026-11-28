import store from '@/store'
import defaultSettings from '@/settings'
import useSettingsStore from '@/store/modules/settings'
import { BRAND_STORAGE_KEY, resolveBrand } from '@/utils/brand'

/**
 * 动态修改标题。
 * 站点品牌标签页标题（sys.global.brandPageTitle）配置后以此为基准：
 * 从 localStorage 品牌缓存（utils/brand.js 写入）读取配置值，未配置回退构建默认标题，
 * 保证路由守卫每次 setTitle 不会把已应用的品牌标题重置回构建默认值。
 */
export function useDynamicTitle() {
  const settingsStore = useSettingsStore();
  // 读取品牌缓存并合并默认值（缓存不可用时 resolveBrand 内部按空配置处理）
  let cached = {};
  try {
    cached = JSON.parse(localStorage.getItem(BRAND_STORAGE_KEY) || '{}');
  } catch (e) {
    cached = {};
  }
  const brandTitle = resolveBrand(cached).brandPageTitle;
  if (settingsStore.dynamicTitle) {
    document.title = settingsStore.title + ' - ' + brandTitle;
  } else {
    document.title = brandTitle;
  }
}
