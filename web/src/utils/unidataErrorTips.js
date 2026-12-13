/* 大数据查询错误转译：把 Unidata/Kyuubi 的原始报错翻译成「结论 + 建议」。
 * 已知模式来自真实踩坑：分区扫描超限、StarRocks 未配置、超时、权限不足、引擎语法不支持。
 * 返回 { summary, advice }，advice 可为空串；未命中模式时 summary 为原错误首行。
 * 文案走 i18n（utilsMsg.errorTips），正则匹配的是后端原始报错（逻辑值），不参与翻译。
 */

import i18n from '@/language/i18n'

export function describeUnidataError(message) {
  const raw = String(message || '')
  if (!raw.trim()) return { summary: '', advice: '' }

  // 纯 js 工具：通过全局 i18n 实例取当前语言文案
  const t = i18n.global.t

  // 0) 鉴权失败（网关 UNAUTHORIZED）：密钥被吊销/无效/未启用是最常见原因，必须优先于其他模式判断
  //    （实测：生产返回 api key has been revoked、UAT 对不同环境的 Key 返回 invalid api key）
  if (/api key has been revoked|invalid api key|missing api key|UNAUTHORIZED/i.test(raw)) {
    if (/revoked/i.test(raw)) {
      return {
        summary: t('utilsMsg.errorTips.keyRevokedSummary'),
        advice: t('utilsMsg.errorTips.keyRevokedAdvice'),
      }
    }
    if (/missing/i.test(raw)) {
      return {
        summary: t('utilsMsg.errorTips.keyMissingSummary'),
        advice: t('utilsMsg.errorTips.keyMissingAdvice'),
      }
    }
    return {
      summary: t('utilsMsg.errorTips.keyInvalidSummary'),
      advice: t('utilsMsg.errorTips.keyInvalidAdvice'),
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
      summary: t('utilsMsg.errorTips.partitionExceedSummary', { scan: scan[1], max: maxPartition[1] }),
      advice:
        t('utilsMsg.errorTips.partitionExceedAdvice', { column }) +
        (table ? t('utilsMsg.errorTips.partitionExceedTable', { table }) : ''),
    }
  }

  // 2) StarRocks 未配置（UAT 现状）
  if (/StarRocks/i.test(raw)) {
    return {
      summary: t('utilsMsg.errorTips.starrocksSummary'),
      advice: t('utilsMsg.errorTips.starrocksAdvice'),
    }
  }

  // 3) 查询超时
  if (/timeout|timed out/i.test(raw)) {
    return {
      summary: t('utilsMsg.errorTips.timeoutSummary'),
      advice: t('utilsMsg.errorTips.timeoutAdvice'),
    }
  }

  // 4) 权限不足
  if (/权限|permission denied|privilege/i.test(raw)) {
    return {
      summary: t('utilsMsg.errorTips.permissionSummary'),
      advice: t('utilsMsg.errorTips.permissionAdvice'),
    }
  }

  // 5) 引擎不支持的语法（ParseException 等）
  if (/ParseException|AnalysisException/i.test(raw)) {
    return {
      summary: t('utilsMsg.errorTips.parseErrorSummary'),
      advice: t('utilsMsg.errorTips.parseErrorAdvice'),
    }
  }

  // 6) 网络不通
  if (/ConnectTimeout|ConnectError|NetworkError/i.test(raw)) {
    return {
      summary: t('utilsMsg.errorTips.networkSummary'),
      advice: t('utilsMsg.errorTips.networkAdvice'),
    }
  }

  // 未命中已知模式：取第一行做摘要
  const firstLine = raw.split('\n').find(line => line.trim()) || raw
  return { summary: firstLine.trim().slice(0, 200), advice: '' }
}
