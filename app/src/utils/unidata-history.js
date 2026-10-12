/**
 * 大数据查询执行历史（本机存储，与 web 端 localStorage 语义一致但按服务作用域隔离）。
 *
 * - 记录每次执行的：时间、成功/失败、SQL（执行前的最终文本）、数据源、引擎、
 *   行数、耗时、错误摘要——不含查询结果数据；
 * - 上限 200 条（新的在前，超出丢最旧），可一键清空；
 * - 存储走服务作用域键（getScopedStorageObject）：多服务切换后历史互不混杂；
 * - 供查询页「执行历史」抽屉回填 SQL 到编辑器（回填不自动执行）。
 */
import { getScopedStorageObject, setScopedStorageObject, removeScopedStorage } from './storage'

/** 本地存储键（服务作用域） */
const HISTORY_KEY = 'unidata_query_history'
/** 历史条数上限（与 web 端 HISTORY_LIMIT 一致） */
const HISTORY_LIMIT = 200

/**
 * 读取全部执行历史（新的在前）。
 * @returns {Array<object>} 历史条目数组，读取失败返回空数组
 */
export function loadQueryHistory() {
  const raw = getScopedStorageObject(HISTORY_KEY)
  return Array.isArray(raw) ? raw : []
}

/**
 * 追加一条执行记录（新记录插到最前，超上限丢最旧）。
 * 全程 try/catch：历史记录失败绝不允许影响查询主流程。
 * @param {object} entry 记录内容
 * @param {boolean} entry.ok 是否执行成功
 * @param {string} entry.sql 最终执行的 SQL（已替换变量）
 * @param {string} entry.source 数据源编码
 * @param {string} entry.engine 引擎标识（可为空串）
 * @param {number|null} entry.rowCount 结果行数（失败时传 null）
 * @param {number|null} entry.elapsedMs 耗时毫秒（失败时传 null）
 * @param {string} [entry.error] 失败错误摘要（成功时不传）
 * @returns {void}
 */
export function pushQueryHistory(entry) {
  try {
    const list = loadQueryHistory()
    list.unshift({
      // 本地记录用可读时间；无需时区换算与排序比较（数组顺序即时序）
      time: new Date().toLocaleString('zh-CN', { hour12: false }),
      ok: !!entry.ok,
      sql: String(entry.sql || ''),
      source: String(entry.source || ''),
      engine: String(entry.engine || ''),
      rowCount: entry.rowCount === undefined ? null : entry.rowCount,
      elapsedMs: entry.elapsedMs === undefined ? null : entry.elapsedMs,
      error: entry.error ? String(entry.error).slice(0, 200) : ''
    })
    setScopedStorageObject(HISTORY_KEY, list.slice(0, HISTORY_LIMIT))
  } catch (err) {
    // 存储失败静默：历史是辅助能力
  }
}

/**
 * 清空全部执行历史。
 * @returns {void}
 */
export function clearQueryHistory() {
  try {
    removeScopedStorage(HISTORY_KEY)
  } catch (err) {
    // 清理失败静默
  }
}
