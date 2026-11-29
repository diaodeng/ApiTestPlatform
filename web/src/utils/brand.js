/**
 * 站点品牌展示工具：统一管理可配置品牌信息（logo/文案/标签页标题/favicon/加载页文案）的
 * 默认值回退、文档应用与本地缓存。
 *
 * 数据来源：
 * - 登录页/注册页：/captchaImage 响应中的 brand* 字段（免登录下发）；
 * - 登录后内页：/getInfo 响应中的 brand* 字段（经 user store 分发）。
 * 后端未配置（空串）时一律回退本文件的内置默认资源；
 * 配置值写入 localStorage（key 见 BRAND_STORAGE_KEY），index.html 头部内联脚本
 * 在应用加载前读取缓存，提前应用标签页标题/favicon/加载页文案（首次访问无缓存显示默认值）。
 */
import defaultLoginLogo from '@/assets/images/login-logo.png'
import defaultLoginBackground from '@/assets/images/login-background.jpg'
import defaultSidebarLogo from '@/assets/images/tr-banner.png'
import defaultSidebarLogoCollapsed from '@/assets/images/trunner-banner-icon.png'
import defaultSettings from '@/settings'

/** 品牌缓存 localStorage 键（index.html 内联脚本使用同一键名，两处需保持同步） */
export const BRAND_STORAGE_KEY = 'site-brand'

/** 加载页文案节点 id（index.html 中 load_title 元素需挂此 id，两处需保持同步） */
export const LOADING_TEXT_ELEMENT_ID = 'brand-loading-text'

/** favicon link 节点 id（index.html 中 link[rel=icon] 需挂此 id，两处需保持同步） */
export const FAVICON_ELEMENT_ID = 'brand-favicon'

/**
 * 内置默认品牌值：即当前站点的原始外观，后端对应配置为空串时回退到这里。
 */
export const defaultBrand = {
  // 登录页/注册页 logo（内置打包资源）
  brandLoginLogo: defaultLoginLogo,
  // 登录页/注册页标题文案
  brandLoginTitle: 'T-Runner 自动化测试平台',
  // 登录页背景图（内置打包资源）
  brandLoginBackground: defaultLoginBackground,
  // 侧边栏展开/折叠 logo（内置打包资源）
  brandSidebarLogo: defaultSidebarLogo,
  brandSidebarLogoCollapsed: defaultSidebarLogoCollapsed,
  // 浏览器标签页标题（构建期 env 值，如 T-Runner）
  brandPageTitle: defaultSettings.title,
  // 标签页 favicon（public 静态资源）
  brandFavicon: '/favicon.ico',
  // 应用加载页提示文案
  brandLoadingText: '正在加载系统资源，请耐心等待'
}

/**
 * 将后端下发的品牌配置（可能含空串/缺省字段）与内置默认值合并为完整品牌对象。
 * @param {Object} config 后端下发的 brand* 字段集合（键与默认值对象一致）
 * @returns {Object} 完整品牌对象（每个字段必有值）
 */
export function resolveBrand(config) {
  const merged = {}
  for (const key of Object.keys(defaultBrand)) {
    const value = config && config[key] ? String(config[key]).trim() : ''
    merged[key] = value || defaultBrand[key]
  }
  return merged
}

/**
 * 解析品牌图片的最终访问地址：站内相对路径（如 /profile/upload/...）补 BASE_API 前缀，
 * 外链与内置打包资源原样返回。
 * @param {string} url 配置的图片地址
 * @param {string} [defaultValue] 该项的内置默认值；传入且与 url 相同时原样返回
 *        （内置默认资源是前端打包路径，dev 下补 BASE_API 会代理到后端导致 404）
 * @returns {string} 可直接用于 img src 的地址
 */
export function resolveBrandUrl(url, defaultValue) {
  if (!url) {
    return ''
  }
  if (defaultValue !== undefined && url === defaultValue) {
    return url
  }
  if (url.startsWith('/') && !url.startsWith('//')) {
    return (window.BASE_API || '') + url
  }
  return url
}

/**
 * 应用品牌信息到当前文档：设置标签页标题、favicon，并缓存到 localStorage
 * 供 index.html 内联脚本下次加载时提前应用。
 * @param {Object} config 后端下发的 brand* 字段集合（未配置字段回退默认值）
 * @returns {Object} 合并后的完整品牌对象（调用方可直接用于页面渲染）
 */
export function applyBrand(config) {
  const brand = resolveBrand(config)
  // 标签页标题：直接覆盖 document.title（dynamicTitle 默认关闭，不与之冲突）
  document.title = brand.brandPageTitle
  // favicon：替换 link[rel=icon] 的 href（默认 favicon 是前端静态资源，不补 BASE_API）
  const faviconLink = document.getElementById(FAVICON_ELEMENT_ID) || document.querySelector('link[rel="icon"]')
  if (faviconLink) {
    faviconLink.href = resolveBrandUrl(brand.brandFavicon, defaultBrand.brandFavicon)
  }
  // 加载页文案（若加载节点仍在文档中则同步更新）
  const loadingEl = document.getElementById(LOADING_TEXT_ELEMENT_ID)
  if (loadingEl) {
    loadingEl.textContent = brand.brandLoadingText
  }
  // 写入本地缓存：index.html 内联脚本下次加载时提前应用标题/favicon/加载文案
  try {
    const cached = {}
    for (const key of Object.keys(defaultBrand)) {
      // 仅缓存后端配置值（空串表示未配置），默认值由内联脚本与本文件各自回退，避免内置资源地址无法序列化
      cached[key] = config && config[key] ? String(config[key]).trim() : ''
    }
    localStorage.setItem(BRAND_STORAGE_KEY, JSON.stringify(cached))
  } catch (e) {
    // localStorage 不可用（隐私模式等）时降级为仅本次会话生效
    console.warn('品牌信息本地缓存写入失败', e)
  }
  return brand
}
