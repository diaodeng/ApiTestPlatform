/** 枚举文本校验：每个非空行必须为「值=含义」，只按首个等号切分。 */
import i18n from '@/language/i18n';

// 纯 .js 模块无法使用 useI18n 组合式 API，统一走 i18n 全局实例取当前语言文案
const gt = (key, params) => i18n.global.t(key, params);

export function parseEnumValues(text) {
  const rows = String(text ?? '').split(/\r?\n/);
  const items = [];
  for (let index = 0; index < rows.length; index++) {
    const line = rows[index].trim();
    if (!line) continue;
    const separator = line.indexOf('=');
    const value = line.slice(0, separator).trim();
    const meaning = line.slice(separator + 1).trim();
    if (separator < 0 || !value || !meaning) {
      throw new Error(gt('diagConfig.enumValues.invalidLine', { line: index + 1 }));
    }
    items.push({ value, meaning });
  }
  return items.length ? items : null;
}
