/**
 * 大数据查询错误转译：把 Unidata/Kyuubi 原始报错翻译成「结论 + 建议」。
 * 与 web 端 `web/src/utils/unidataErrorTips.js` 同实现移植（App 端 toast/面板双用）。
 * 已知模式来自真实踩坑：分区扫描超限、StarRocks 未配置、超时、权限不足、引擎语法不支持。
 * 返回 { summary, advice }，advice 可为空串；未命中模式时 summary 为原错误首行。
 */

/**
 * 转译大数据查询错误。
 * @param {string} message 原始错误文本
 * @returns {{summary: string, advice: string}} 中文结论与建议（advice 可为空串）
 */
export function describeUnidataError(message) {
  const raw = String(message || '')
  if (!raw.trim()) return { summary: '', advice: '' }

  // 0) 鉴权失败（网关 UNAUTHORIZED）：密钥被吊销/无效/未启用是最常见原因，必须优先于其他模式判断
  if (/api key has been revoked|invalid api key|missing api key|UNAUTHORIZED/i.test(raw)) {
    if (/revoked/i.test(raw)) {
      return {
        summary: 'API Key 已被吊销（网关拒绝鉴权）',
        advice: '请到大数据平台重新生成 API Key，再到「系统管理 → 统一凭证管理」更新凭证的 Authorization 值（Bearer <新Key>），保存后重试'
      }
    }
    if (/missing/i.test(raw)) {
      return {
        summary: '请求未携带 API Key（凭证未生效）',
        advice: '请检查「大数据 → 数据查询配置」里该数据源是否绑定了统一凭证，且凭证值为 Bearer <API Key>'
      }
    }
    return {
      summary: 'API Key 无效（可能不是当前环境的密钥）',
      advice: 'UAT 与生产的 API Key 互不通用，请确认凭证绑定的是目标环境签发的 Key，必要时重新生成'
    }
  }

  // 1) 扫描分区数超限（kyuubi watchdog MaxPartitionExceedException）：提示加分区过滤
  const scan = /scan data source partition:\s*(\d+)/i.exec(raw)
  const maxPartition = /scan max partition\s*(\d+)/i.exec(raw)
  const tableMatch = /\bTable:\s*([\w.]+)/i.exec(raw)
  const partitionCol = /Partition Structure:\s*([\w, ]+)/i.exec(raw)
  if (scan && maxPartition) {
    const table = tableMatch ? tableMatch[1] : ''
    const column = partitionCol ? partitionCol[1].trim() : 'dt'
    return {
      summary: `扫描分区数超限：本次扫描 ${scan[1]} 个分区，超过引擎上限 ${maxPartition[1]} 个`,
      advice:
        `请用分区列加过滤条件缩小扫描范围（如 WHERE ${column} = 'yyyyMMdd' 或 >= 起始日期）` +
        (table ? `；表：${table}` : '')
    }
  }

  // 2) StarRocks 未配置（UAT 现状）
  if (/StarRocks/i.test(raw)) {
    return {
      summary: 'StarRocks 引擎在当前环境未配置，无法执行',
      advice: '请在顶部「引擎」切换为 kyuubi（Spark SQL）后重试'
    }
  }

  // 3) 查询超时
  if (/timeout|timed out/i.test(raw)) {
    return {
      summary: '查询执行超时',
      advice: '缩小扫描范围（加分区/过滤条件或 LIMIT），或调大「超时秒数」后重试'
    }
  }

  // 4) 权限不足
  if (/权限|permission denied|privilege/i.test(raw)) {
    return {
      summary: '没有该对象的查询权限',
      advice: '请联系表 Owner 或管理员在数据平台申请授权后重试'
    }
  }

  // 5) 引擎不支持的语法（ParseException 等）
  if (/ParseException|AnalysisException/i.test(raw)) {
    return {
      summary: 'SQL 语法/写法不被引擎接受',
      advice: '检查语法是否为引擎支持的方言；引擎版本较老不支持新语法（如 OFFSET），可改写为等价写法'
    }
  }

  // 6) 网络不通
  if (/ConnectTimeout|ConnectError|NetworkError/i.test(raw)) {
    return {
      summary: '无法连接大数据网关（网络问题）',
      advice: '请联系运维检查部署服务器到大数据网关的网络连通性'
    }
  }

  // 未命中已知模式：取第一行做摘要
  const firstLine = raw.split('\n').find((line) => line.trim()) || raw
  return { summary: firstLine.trim().slice(0, 200), advice: '' }
}
