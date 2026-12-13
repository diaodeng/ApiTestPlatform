/**
 * 大数据查询 SQL 模板变量：${变量} 识别与替换。
 *
 * 与 App 端 app/src/utils/unidata-sql.js 同规则镜像：
 * 编辑器里写 `${buid}`、`${dt}` 形式的占位符，执行前按用户填写的变量值全量替换成普通 SQL，
 * 再提交后端——后端收到的始终是替换完的普通只读 SQL，零后端改动。
 * 变量值不做引号/转义加工：数字、带引号字符串均由用户按 SQL 语法原样填写，
 * 替换结果仍会经 unidataSqlGuard 的只读校验兜底。
 */

import i18n from '@/language/i18n'

/** ${变量} 占位符正则：变量名允许中文、字母、数字、下划线、连字符与点 */
const VAR_PATTERN = /\$\{([^{}]+)\}/g

/**
 * 从 SQL 文本中提取全部变量名（按出现顺序去重、去首尾空格）。
 * 空变量名（如 `${}`、`${  }`）不收录，由 validateSqlTemplate 单独报错。
 * @param {string} sql SQL 模板文本
 * @returns {string[]} 变量名列表（可能为空）
 */
export function extractSqlVariables(sql) {
  const text = String(sql || '')
  const names = []
  let match
  // 每次调用重建正则，避免 lastIndex 全局态串扰
  const pattern = new RegExp(VAR_PATTERN.source, 'g')
  while ((match = pattern.exec(text)) !== null) {
    const name = String(match[1] || '').trim()
    if (name && !names.includes(name)) {
      names.push(name)
    }
  }
  return names
}

/**
 * 模板校验：检查变量占位符是否合法（空变量名视为无效）。
 * @param {string} sql SQL 模板文本
 * @returns {string} 错误信息，空串表示通过
 */
export function validateSqlTemplate(sql) {
  const text = String(sql || '')
  const pattern = /\$\{([^{}]*)\}/g
  let match
  while ((match = pattern.exec(text)) !== null) {
    if (!String(match[1] || '').trim()) {
      // 纯 js 工具：通过全局 i18n 实例取当前语言文案
      return i18n.global.t('utilsMsg.sqlVariables.emptyPlaceholder')
    }
  }
  return ''
}

/**
 * 用变量值替换模板中的全部占位符（同一变量出现多次全替换）。
 * 仅替换「已填写」的变量；未填写的变量原样保留（由调用方先拦截校验）。
 * @param {string} sql SQL 模板文本
 * @param {object} values 变量值映射 { 变量名: 值字符串 }
 * @returns {string} 替换后的 SQL
 */
export function applySqlVariables(sql, values) {
  const text = String(sql || '')
  const map = values || {}
  return text.replace(/\$\{([^{}]+)\}/g, (raw, name) => {
    const key = String(name || '').trim()
    const value = map[key]
    return value === undefined || value === null ? raw : String(value)
  })
}