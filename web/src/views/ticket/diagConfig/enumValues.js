/** 枚举文本校验：每个非空行必须为「值=含义」，只按首个等号切分。 */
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
      throw new Error(`枚举值第 ${index + 1} 行无效，请按“值=含义”填写（两侧均不能为空）`);
    }
    items.push({ value, meaning });
  }
  return items.length ? items : null;
}
