/* 大数据查询 SQL 预校验：与后端 server/modules/unidata/util/unidata_sql_guard.py 同规则镜像。
 * 返回错误信息字符串，空串表示通过；仅用于点击查询前的即时反馈，后端仍会兜底校验。
 * 字符串字面量与注释先掩码再判断，避免 SELECT ';' 被误判多语句、'a--b' 被注释截断。
 * 文案走 i18n（utilsMsg.sqlGuard），SQL 关键字等逻辑值不参与翻译。
 */

import i18n from '@/language/i18n'

const ALLOWED_LEADING_KEYWORDS = ['SELECT', 'WITH', 'EXPLAIN']

function maskCommentsAndLiterals(sql) {
  const chars = []
  let index = 0
  const length = sql.length
  while (index < length) {
    const current = sql[index]
    const next = index + 1 < length ? sql[index + 1] : ''
    if (current === '-' && next === '-') {
      // 行注释：吞到行尾（换行符保留）
      while (index < length && sql[index] !== '\n') { chars.push(' '); index += 1 }
      continue
    }
    if (current === '/' && next === '*') {
      // 块注释：吞到 */
      chars.push(' ', ' ')
      index += 2
      while (index < length && !(sql[index] === '*' && index + 1 < length && sql[index + 1] === '/')) {
        chars.push(sql[index] === '\n' ? '\n' : ' ')
        index += 1
      }
      if (index < length) { chars.push(' ', ' '); index += 2 }
      continue
    }
    if (current === "'" || current === '"' || current === '`') {
      // 字面量：吞到配对引号（'' / "" 转义按两个连续引号处理）
      const quote = current
      chars.push(' ')
      index += 1
      while (index < length) {
        if (sql[index] === quote) {
          if ((quote === "'" || quote === '"') && index + 1 < length && sql[index + 1] === quote) {
            chars.push(' ')
            index += 2
            continue
          }
          index += 1
          break
        }
        chars.push(sql[index] === '\n' ? '\n' : ' ')
        index += 1
      }
      continue
    }
    chars.push(current)
    index += 1
  }
  return chars.join('')
}

export function validateReadonlySql(sql) {
  // 纯 js 工具：通过全局 i18n 实例取当前语言文案
  const t = i18n.global.t
  if (!sql || !sql.trim()) return t('utilsMsg.sqlGuard.emptySql')
  const masked = maskCommentsAndLiterals(sql)
  const stripped = masked.trim()
  if (!stripped) return t('utilsMsg.sqlGuard.commentOnlySql')
  // 允许一个收尾分号；掩码后内部再出现分号即视为多条语句
  const body = stripped.endsWith(';') ? stripped.slice(0, -1).trimEnd() : stripped
  if (body.includes(';')) return t('utilsMsg.sqlGuard.multiStatement')
  const tokens = body.split(/\s+/)
  const leading = tokens[0].toUpperCase()
  if (leading === 'SHOW') {
    if (tokens.length < 2 || tokens[1].toUpperCase() !== 'CREATE') return t('utilsMsg.sqlGuard.showOnlyCreateTable')
    return ''
  }
  if (!ALLOWED_LEADING_KEYWORDS.includes(leading)) {
    return t('utilsMsg.sqlGuard.readonlyOnly', { token: tokens[0].slice(0, 20) })
  }
  return ''
}
