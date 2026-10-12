/**
 * 大数据查询 SQL 工具：${变量} 提取/替换 + 只读预校验。
 *
 * - 变量机制为 App 端客户端能力：编辑器里写 `${dt}`、`${store}` 形式的占位符，
 *   执行前按用户填写的变量值全量替换成普通 SQL，再提交后端——后端收到的始终是
 *   替换完的普通只读 SQL，零后端改动。
 * - 只读预校验与 web 端 `web/src/utils/unidataSqlGuard.js` 同规则镜像
 *   （注释/字符串字面量先掩码再判断），仅做点击查询前的即时反馈，
 *   后端 `unidata_sql_guard.py` 仍会兜底校验。
 */

/** 允许的 SQL 起始关键字（与 web/后端白名单一致） */
const ALLOWED_LEADING_KEYWORDS = ['SELECT', 'WITH', 'EXPLAIN']

/** ${变量} 占位符正则：变量名允许中文、字母、数字、下划线、连字符与点 */
const VAR_PATTERN = /\$\{([^{}]+)\}/g

/**
 * 从 SQL 文本中提取全部变量名（按出现顺序去重、去首尾空格）。
 * 空变量名（如 `${}`、`${  }`）不收录，由校验函数单独报错。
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
      return '存在空的变量占位符（${}），请补变量名或删除该占位符'
    }
  }
  return ''
}

/**
 * 用变量值替换模板中的全部占位符（同一变量出现多次全替换）。
 * 仅替换「已填写」的变量；未填写的变量原样保留（由调用方先拦截校验）。
 * 值不做引号/转义加工——数字、带引号字符串均由用户按 SQL 语法原样填写，
 * 替换结果仍会过只读校验兜底。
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

/**
 * 掩码注释与字符串字面量（与 web 端同实现）：避免 SELECT ';' 被误判多语句、
 * 'a--b' 被注释截断。掩码后内容全部替换为空格，换行符保留。
 * @param {string} sql 原始 SQL
 * @returns {string} 掩码后的 SQL
 */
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

/**
 * 只读 SQL 预校验（与 web 端 validateReadonlySql 同规则）。
 * @param {string} sql 已替换变量后的最终 SQL
 * @returns {string} 错误信息，空串表示通过
 */
export function validateReadonlySql(sql) {
  if (!sql || !sql.trim()) return 'SQL 不能为空'
  const masked = maskCommentsAndLiterals(sql)
  const stripped = masked.trim()
  if (!stripped) return 'SQL 不能为空（只有注释）'
  // 允许一个收尾分号；掩码后内部再出现分号即视为多条语句
  const body = stripped.endsWith(';') ? stripped.slice(0, -1).trimEnd() : stripped
  if (body.includes(';')) return '仅支持单条 SQL，请去掉多余分号或拆成多次查询'
  const tokens = body.split(/\s+/)
  const leading = tokens[0].toUpperCase()
  if (leading === 'SHOW') {
    if (tokens.length < 2 || tokens[1].toUpperCase() !== 'CREATE') return 'SHOW 仅支持 SHOW CREATE TABLE'
    return ''
  }
  if (!ALLOWED_LEADING_KEYWORDS.includes(leading)) {
    return `仅支持单条只读查询（SELECT / WITH / EXPLAIN / SHOW CREATE TABLE），当前语句以「${tokens[0].slice(0, 20)}」开头`
  }
  return ''
}
