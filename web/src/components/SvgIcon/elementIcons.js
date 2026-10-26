import * as elementPlusIcons from '@element-plus/icons-vue'

/**
 * Element Plus 图标工具模块。
 *
 * 菜单图标约定：`el-icon-` 前缀 + EP 图标 kebab-case 名（如 el-icon-cpu、el-icon-document-copy），
 * 与本地 SVG 雪碧图（web/src/assets/icons/svg/*.svg）双轨并存：
 * - 带 el-icon- 前缀走 Element Plus 图标组件渲染；
 * - 其余名称走 vite-plugin-svg-icons 雪碧图渲染。
 * SvgIcon 组件与 IconSelect 选择器共用本模块，保证渲染与枚举口径一致。
 */

// 将 PascalCase 组件名转为 kebab-case 图标名（如 DocumentCopy -> document-copy）
function toKebabCase(name) {
  return name
    .replace(/([a-z0-9])([A-Z])/g, '$1-$2')
    .replace(/([A-Z])([A-Z][a-z])/g, '$1-$2')
    .toLowerCase()
}

// kebab-case 图标名 -> EP 图标组件 的映射表
export const elementIconMap = (() => {
  const map = {}
  for (const name of Object.keys(elementPlusIcons)) {
    // 仅收组件导出（PascalCase 命名），跳过非组件导出
    if (!/^[A-Z]/.test(name)) continue
    map[toKebabCase(name)] = elementPlusIcons[name]
  }
  return map
})()

// 全部 kebab-case 图标名（图标选择器枚举用，字典序稳定展示）
export const elementIconNames = Object.keys(elementIconMap).sort()

// 前缀常量：菜单图标中使用 Element Plus 图标时的固定前缀
export const ELEMENT_ICON_PREFIX = 'el-icon-'

// 判断 iconClass 是否为 el-icon- 前缀的 Element Plus 图标
export function isElementIcon(iconClass) {
  return typeof iconClass === 'string' && iconClass.startsWith(ELEMENT_ICON_PREFIX)
}

// 取 el-icon-xxx 对应的 EP 图标组件；非前缀名或未知名返回 null（由调用方回退雪碧图渲染）
export function resolveElementIcon(iconClass) {
  if (!isElementIcon(iconClass)) return null
  return elementIconMap[iconClass.slice(ELEMENT_ICON_PREFIX.length)] || null
}
