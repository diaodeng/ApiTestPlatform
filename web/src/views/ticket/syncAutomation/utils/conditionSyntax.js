/**
 * 圈人规则条件表达式前端预校验。
 *
 * 与后端 ticket_sync_condition_evaluator 的语法保持一致（同一套 DSL），
 * 在保存前拦截明显语法错误（单等号、未闭合字符串/括号、非法字符等），
 * 避免提交后端被 strict 归一化拒绝后才报错。这里不复制完整 Parser，
 * 只做高 confidence 的常见错误检查；漏检项由后端硬失败兜底并提示具体位置。
 */

/** 从表达式中提取字符串字面量与括号结构，跳过字符串内部内容。 */
function scanExpression(condition) {
  const issues = []
  let i = 0
  const stack = []
  while (i < condition.length) {
    const ch = condition[i]
    // 字符串字面量：'...' 或 "..."，检查闭合
    if (ch === "'" || ch === '"') {
      const end = condition.indexOf(ch, i + 1)
      if (end < 0) {
        issues.push(`未闭合的字符串（${ch} 开头），起始位置 ${i}`)
        i = condition.length
        break
      }
      i = end + 1
      continue
    }
    // 括号配对
    if (ch === '(' || ch === '[') {
      stack.push({ ch, pos: i })
    } else if (ch === ')' || ch === ']') {
      const open = stack.pop()
      const expectOpen = ch === ')' ? '(' : '['
      if (!open) {
        issues.push(`多余的闭合括号 '${ch}'，位置 ${i}`)
      } else if (open.ch !== expectOpen) {
        issues.push(`括号类型不匹配：'${open.ch}'（位置 ${open.pos}）被 '${ch}'（位置 ${i}）闭合`)
      }
    }
    i += 1
  }
  for (const open of stack) {
    issues.push(`括号 '${open.ch}'（位置 ${open.pos}）未闭合`)
  }
  return issues
}

/** 检查比较运算符：抓最常见的"单等号"错误，并提示应写 '=='。 */
function checkComparisonOperators(condition) {
  const issues = []
  // 跳过字符串字面量后扫描 = 与 ! 的使用
  let i = 0
  let prevSignificant = ''
  while (i < condition.length) {
    const ch = condition[i]
    if (ch === "'" || ch === '"') {
      const end = condition.indexOf(ch, i + 1)
      if (end < 0) break
      i = end + 1
      prevSignificant = ch
      continue
    }
    if (ch === '=') {
      // 区分 ==、!=、>=、<= 与单等号
      const prev = condition[i - 1]
      const next = condition[i + 1]
      const isPartOfDouble = next === '=' || prev === '=' || prev === '!' || prev === '>' || prev === '<'
      if (!isPartOfDouble) {
        issues.push(`位置 ${i} 用了单个 '='，比较应写 '=='（赋值判断示例：merchant_name == 'POS'）`)
      }
    }
    if (!/\s/.test(ch)) prevSignificant = ch
    i += 1
  }
  return issues
}

/**
 * 校验一条条件表达式，返回错误列表（空数组表示通过）。
 *
 * @param {string} condition 条件表达式（允许空串/空白，空视为合法）。
 * @returns {string[]} 错误信息列表。
 */
export function validateConditionSyntax(condition) {
  const text = String(condition || '').trim()
  if (!text) return []
  const issues = []
  issues.push(...scanExpression(text))
  issues.push(...checkComparisonOperators(text))
  // 空括号 / 空调用检查：has() 缺参数
  if (/\(\s*\)/.test(text)) {
    issues.push("存在空括号 '()'：函数调用需要参数（如 has(module_id)），或括号多余")
  }
  return issues
}

/**
 * 校验规则列表（MentionRuleEditor 的 modelValue），返回可读的错误汇总。
 *
 * @param {Array<{name?: string, condition?: string}>} rules 规则列表。
 * @param {string} ruleLabel 规则称谓（如"圈人规则"/"收件人规则"），用于错误提示。
 * @returns {string[]} 每条错误一行，含规则序号与名称。
 */
export function validateRulesSyntax(rules, ruleLabel = '圈人规则') {
  const errors = []
  const list = Array.isArray(rules) ? rules : []
  list.forEach((rule, index) => {
    const condition = String(rule?.condition || '').trim()
    if (!condition) return
    const issues = validateConditionSyntax(condition)
    if (issues.length === 0) return
    const name = String(rule?.name || '').trim()
    const label = name ? `${ruleLabel}第 ${index + 1} 条（${name}）` : `${ruleLabel}第 ${index + 1} 条`
    errors.push(`${label}条件表达式有误：${issues.join('；')}`)
  })
  return errors
}
