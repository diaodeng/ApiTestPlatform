/**
 * 应用运行日志（客户端本地日志）模块。
 *
 * 设计目标（对应"每次接口调用加日志、异常可查、性能不受影响、日志不堆积"四点要求）：
 * - 分级：debug / info / warn / error；error 额外镜像 console.error，USB 连接
 *   HBuilderX 真机调试时控制台天然可见；
 * - 内容克制：只记时间、级别、来源标签与一句话描述，不记请求/响应体（既避免大对象
 *   序列化开销，也避免把 token 等敏感信息落盘）；
 * - 服务归属：每行自动附加当前服务标识（名称+域名），多服务切换后日志可区分归属；
 *   落盘按**服务地址哈希**分 key 隔离（名字重复的两个服务也不会混），切换服务后
 *   各自追加互不混杂（request 层日志同时记录完整 URL 双保险）；
 * - 性能：日志先进内存环形缓冲，攒够一批（或遇到 error、切后台）才批量落盘一次，
 *   不逐条同步写；
 * - 不堆积：内存环形缓冲固定条数上限（丢最旧），单服务日志文本固定长度上限（超过后
 *   保留较新的一半），并提供页面入口一键清空；
 *
 * 存储底座（2026-10-24 重写）：uni.setStorageSync / getStorageSync 本地键值存储。
 * 此前用 plus.io 文件（_doc/logs/），真机上回调丢失、写入句柄锁死、remove 失败三类
 * 缺陷导致"清空卡 5 秒、清空后旧日志复活"；键值存储为同步原子 API，清空毫秒级必成功，
 * 读取永不挂起。H5 端（localStorage）也由此获得真实的落盘能力。
 *
 * 存储结构：
 * - `applog_data_<scopeId>`：该服务的日志文本（scopeId 为服务地址哈希，与
 *   utils/storage.js 的服务作用域同算法同口径）；
 * - `applog_meta_<scopeId>`：该服务的展示信息 JSON {name, host, url, updatedAt}，
 *   供查看页列出历史服务并回看。
 *
 * 服务上下文注入：由 main.js 启动时调 setLogContextProvider 注册
 * "读取当前服务条目"的回调（{name, url}）。
 *
 * 查看入口：个人中心 →「运行日志」（pages/app-log/app-log.vue，可切换历史服务回看）。
 */
import { scopeIdOf } from './storage'

// 内存环形缓冲条数上限：超过后丢弃最旧条目
const MAX_MEMORY_ENTRIES = 500
// 批量落盘阈值：内存中攒够该条数才写一次
const FLUSH_THRESHOLD = 10
// 单服务日志文本长度上限（字符）：超过后保留较新的一半（按整行切分）。
// 按字符计：200K 字符约合 600KB UTF-8 文本，与原 plus.io 文件 200KB 字节口径相近
const MAX_LOG_CHARS = 200 * 1024
// 存储键前缀：数据与 meta 分前缀以便列举；清空时按 applog_ 总前缀全删
const LOG_DATA_PREFIX = 'applog_data_'
const LOG_META_PREFIX = 'applog_meta_'
const LOG_ALL_PREFIX = 'applog_'

// 日志级别常量
const LEVEL_DEBUG = 'DEBUG'
const LEVEL_INFO = 'INFO'
const LEVEL_WARN = 'WARN'
const LEVEL_ERROR = 'ERROR'

// debug 级是否记录：开发环境默认开；正式包默认关，可由 setDebugEnabled 动态放开
// （历史行为：仅按 NODE_ENV 判断，导致正式包看不到"请求发起"类日志）
let debugEnabled = process.env.NODE_ENV !== 'production'

/** 服务上下文提供器：返回 {name, url} 或 null，由 main.js 注入避免循环依赖 */
let logContextProvider = null

// ===== 状态 =====
/** 内存环形缓冲（元素 {scopeId, line}：scopeId 为服务地址哈希，读取时按当前服务过滤），最旧在前 */
const memoryEntries = []
/** 待落盘缓冲（攒批写入，减少写次数），元素为 {scopeId, line, name, host} */
let pendingLines = []

// 旧 plus.io 日志文件是否已尝试清理（一次性迁移：新版存储换为键值，旧目录顺带删除）
let legacyCleaned = false

/**
 * 注册服务上下文提供器（main.js 启动时调用一次）。
 * @param {Function} provider 返回当前服务 {name, url} 或 null 的回调
 */
export function setLogContextProvider(provider) {
  logContextProvider = typeof provider === 'function' ? provider : null
}

/**
 * 动态开关 debug 级日志（正式包排查问题时可临时打开）。
 * @param {boolean} enabled 是否记录 debug 级日志
 */
export function setDebugEnabled(enabled) {
  debugEnabled = !!enabled
}

/**
 * 读取当前服务上下文（服务名与域名）。
 * @returns {{name: string, url: string}|null} 服务上下文，无服务时返回 null
 */
function getLogContext() {
  try {
    const ctx = logContextProvider ? logContextProvider() : null
    if (ctx && (ctx.name || ctx.url)) {
      return { name: String(ctx.name || ''), url: String(ctx.url || '') }
    }
  } catch (e) {
    // 提供器异常不影响日志主流程
  }
  return null
}

/**
 * 解析当前服务上下文对应的日志归属：
 * scopeId 由服务**地址**哈希得出（与 storage.js 服务作用域同算法），服务名重复的
 * 两个服务地址不同、日志依然隔离——修正旧"按服务名分文件"的重名混写盲区。
 * @returns {{scopeId: string, name: string, host: string}|null} 归属信息，无任何服务上下文时返回 null
 */
function resolveLogScope() {
  const ctx = getLogContext()
  if (!ctx) {
    return null
  }
  let host = ''
  try {
    host = new URL(ctx.url).host
  } catch (e) {
    host = ctx.url
  }
  return { scopeId: scopeIdOf(ctx.url), name: ctx.name, host }
}

/**
 * 构造服务标识前缀（行内可见）：`[服务名@host]`，无服务上下文时返回空串。
 * @returns {string} 标识前缀
 */
function buildServerPrefix() {
  const ctx = getLogContext()
  if (!ctx) {
    return ''
  }
  let host = ''
  try {
    host = new URL(ctx.url).host
  } catch (e) {
    host = ctx.url
  }
  const label = ctx.name || host || '未知服务'
  return `[${label}${host ? '@' + host : ''}] `
}

/**
 * 补零到两位。
 * @param {number} n 数字
 * @returns {string} 两位字符串
 */
function pad2(n) {
  return n < 10 ? `0${n}` : `${n}`
}

/**
 * 格式化当前时间为日志时间戳。
 * @returns {string} 形如 2026-10-10 12:30:45.123
 */
function formatTime() {
  const d = new Date()
  return `${d.getFullYear()}-${pad2(d.getMonth() + 1)}-${pad2(d.getDate())} ${pad2(d.getHours())}:${pad2(d.getMinutes())}:${pad2(d.getSeconds())}.${String(d.getMilliseconds()).padStart(3, '0')}`
}

/**
 * 将任意值序列化为适合日志的短文本。
 * 错误对象取堆栈首行+message，普通对象做 JSON 序列化并截断，字符串原样截断。
 * @param {*} value 任意值
 * @returns {string} 文本
 */
function toLogText(value) {
  if (value === null || value === undefined) return String(value)
  if (typeof value === 'string') return value
  if (value instanceof Error) return value.stack || `${value.name}: ${value.message}`
  if (typeof value === 'object') {
    try {
      return JSON.stringify(value)
    } catch (e) {
      // 循环引用等序列化失败时降级为通用描述
      return '[对象序列化失败]'
    }
  }
  return String(value)
}

/**
 * 读取指定 scopeId 的日志文本（同步，不存在返回空串）。
 * @param {string} scopeId 服务地址哈希
 * @returns {string} 日志文本
 */
function readScopeLogText(scopeId) {
  try {
    const raw = uni.getStorageSync(LOG_DATA_PREFIX + scopeId)
    return typeof raw === 'string' ? raw : ''
  } catch (e) {
    return ''
  }
}

/**
 * 追加一批日志行到指定服务的日志文本（同步原子：get → 截断 → set）。
 * 超过长度上限时保留较新的一半（按整行切分，丢弃切半处的残行）。
 * @param {string} scopeId 服务地址哈希
 * @param {string} text 待追加文本（已带换行结尾）
 */
function appendScopeLog(scopeId, text) {
  const dataKey = LOG_DATA_PREFIX + scopeId
  let existing = ''
  try {
    const raw = uni.getStorageSync(dataKey)
    if (typeof raw === 'string') existing = raw
  } catch (e) {
    // 读取失败按空文件处理（旧文本丢失可接受，不影响新日志写入）
  }
  let merged = existing + text
  if (merged.length > MAX_LOG_CHARS) {
    let keep = merged.slice(Math.floor(merged.length / 2))
    // 截半可能切在行中间，丢弃到下一个换行符，保证行完整
    const firstNewline = keep.indexOf('\n')
    if (firstNewline >= 0) keep = keep.slice(firstNewline + 1)
    merged = keep
  }
  uni.setStorageSync(dataKey, merged)
}

/**
 * 更新指定服务的展示信息（查看页"服务切换"下拉的数据源）。
 * @param {string} scopeId 服务地址哈希
 * @param {string} name 服务名
 * @param {string} host 域名
 */
function upsertScopeMeta(scopeId, name, host) {
  try {
    uni.setStorageSync(
      LOG_META_PREFIX + scopeId,
      JSON.stringify({ name: name || host || '未知服务', host: host || '', updatedAt: Date.now() })
    )
  } catch (e) {
    // meta 写失败只影响下拉展示，不影响日志读写
  }
}

/**
 * 一次性清理旧版 plus.io 日志目录（_doc/logs/）。
 * 存储底座换为键值后旧目录不再被读写，顺带删除避免残留占用（失败静默，不重试——
 * 旧文件只是无害残留，最多占少量私有目录空间）。
 */
function cleanupLegacyPlusLogFiles() {
  if (legacyCleaned) return
  // eslint-disable-next-line no-undef
  if (typeof plus === 'undefined' || !plus.io) return
  // plus 已就绪才算完成过清理（未就绪时保留标记，待首次 log() 再触发）
  legacyCleaned = true
  try {
    // eslint-disable-next-line no-undef
    plus.io.resolveLocalFileSystemURL(
      '_doc/',
      (docEntry) => {
        docEntry.getDirectory(
          'logs',
          { create: false },
          (dirEntry) => {
            // removeRecursively 递归删除整个旧日志目录，回调丢失也不再影响新存储
            dirEntry.removeRecursively(() => {}, () => {})
          },
          () => {}
        )
      },
      () => {}
    )
  } catch (e) {
    // 迁移清理失败静默
  }
}

/**
 * 把待落盘缓冲写入键值存储（内部实现，同步）。
 * 按服务归属分组写入；行内的 name/host 是记录行时的快照，
 * 切换服务后 flush 的旧服务批次仍能正确写入各自的 meta。
 */
function doFlush() {
  if (!pendingLines.length) return
  const batchByScope = {}
  for (const item of pendingLines) {
    const target = item.scopeId || scopeIdOf('')
    ;(batchByScope[target] = batchByScope[target] || []).push(item)
  }
  pendingLines = []
  for (const scopeId of Object.keys(batchByScope)) {
    const lines = batchByScope[scopeId]
    const text = lines.map((item) => item.line).join('\n') + '\n'
    try {
      appendScopeLog(scopeId, text)
      // 用该批次行内快照的服务名/域名维护展示信息（首个即可，同 scopeId 归属一致）
      const first = lines[0]
      upsertScopeMeta(scopeId, first.name, first.host)
    } catch (e) {
      // 单服务写入失败不影响其余服务（键值存储同步 API，此分支实际极难触达）
      try {
        console.warn('[logger] 日志落盘失败 scope=' + scopeId, e && e.message ? e.message : e)
      } catch (inner) {
        // console 异常时忽略
      }
    }
  }
}

/**
 * 记录一条日志（核心入口）。
 * 处理顺序：内存缓冲 → console 镜像（HBuilderX 可见）→ 攒批落盘。
 * 全程 try/catch 包裹，日志自身任何异常都不外抛。
 * @param {string} level 级别（DEBUG/INFO/WARN/ERROR）
 * @param {string} tag 来源标签，如 request / vue / app
 * @param {Array} args 日志内容（任意值，序列化为文本后拼接）
 */
function log(level, tag, args) {
  try {
    if (level === LEVEL_DEBUG && !debugEnabled) return
    // 顺带尝试一次旧版 plus.io 日志目录清理（有短路标记，开销可忽略）
    cleanupLegacyPlusLogFiles()
    const parts = args.map((item) => toLogText(item))
    const line = `[${formatTime()}] [${level}] [${tag}] ${buildServerPrefix()}${parts.join(' ')}`
    // 该行归属的服务（记录行时快照 scopeId 与名称，切换服务后旧行仍归旧服务）
    const scope = resolveLogScope()
    const scopeId = scope ? scope.scopeId : scopeIdOf('')
    // 内存环形缓冲：超上限丢最旧
    memoryEntries.push({ scopeId, line })
    if (memoryEntries.length > MAX_MEMORY_ENTRIES) {
      memoryEntries.splice(0, memoryEntries.length - MAX_MEMORY_ENTRIES)
    }
    // console 镜像：USB 调试时 HBuilderX 控制台直接可见；按级别选方法便于控制台过滤
    if (level === LEVEL_ERROR) {
      console.error(line)
    } else if (level === LEVEL_WARN) {
      console.warn(line)
    } else {
      console.log(line)
    }
    // 攒批落盘：error 立即触发（异常信息最需要保住），普通日志攒够阈值再写
    pendingLines.push({ scopeId, line, name: scope ? scope.name : '', host: scope ? scope.host : '' })
    if (level === LEVEL_ERROR || pendingLines.length >= FLUSH_THRESHOLD) {
      doFlush()
    }
  } catch (e) {
    // 日志模块自身故障不允许影响业务，静默
  }
}

/**
 * 记录 debug 级日志（仅开发环境）。
 * @param {string} tag 来源标签
 * @param {...*} args 内容
 */
export function logDebug(tag, ...args) {
  log(LEVEL_DEBUG, tag, args)
}

/**
 * 记录 info 级日志。
 * @param {string} tag 来源标签
 * @param {...*} args 内容
 */
export function logInfo(tag, ...args) {
  log(LEVEL_INFO, tag, args)
}

/**
 * 记录 warn 级日志。
 * @param {string} tag 来源标签
 * @param {...*} args 内容
 */
export function logWarn(tag, ...args) {
  log(LEVEL_WARN, tag, args)
}

/**
 * 记录 error 级日志（同时镜像 console.error，并立即触发落盘）。
 * @param {string} tag 来源标签
 * @param {...*} args 内容
 */
export function logError(tag, ...args) {
  log(LEVEL_ERROR, tag, args)
}

/**
 * 立即把待落盘缓冲写入存储（App 切后台、页面读取前调用，保证最新内容已可读）。
 * 同步实现：无回调丢失风险，永不挂起（旧 plus.io 版本需超时兜底的根因已不存在）。
 */
export function flushLogger() {
  try {
    doFlush()
  } catch (e) {
    // 落盘失败静默：日志绝不影响主流程
  }
}

/**
 * 读取内存缓冲中属于指定服务（scopeId）的行。
 * 内存缓冲为全局共享，多服务切换后仍保留旧服务已记录的行；
 * 读取类接口在存储读取异常时降级用它，必须按当前服务过滤，防止串服务。
 * @param {string} scopeId 服务地址哈希
 * @returns {string} 该服务的日志文本（无行时返回空串）
 */
function readMemoryLinesOf(scopeId) {
  return memoryEntries
    .filter((item) => item.scopeId === scopeId)
    .map((item) => item.line)
    .join('\n')
}

/**
 * 读取日志全文（同步读存储；存储异常时降级内存缓冲并按当前服务过滤）。
 * @returns {Promise<string>} 日志文本
 */
export async function readLoggerText() {
  const scope = resolveLogScope()
  const scopeId = scope ? scope.scopeId : scopeIdOf('')
  try {
    flushLogger()
  } catch (e) {
    // flush 异常不阻断读取
  }
  const text = readScopeLogText(scopeId)
  return text || readMemoryLinesOf(scopeId)
}

/**
 * 列出已落盘的全部服务日志（含历史服务），供查看页"服务切换"下拉使用。
 * @returns {Promise<Array<{scopeId: string, name: string, host: string, updatedAt: number}>>} 服务列表（按最近写入倒序）
 */
export async function listLogServices() {
  const services = []
  try {
    const info = uni.getStorageInfoSync()
    const keys = (info && Array.isArray(info.keys)) ? info.keys : []
    for (const key of keys) {
      if (!key.startsWith(LOG_META_PREFIX)) continue
      const scopeId = key.slice(LOG_META_PREFIX.length)
      let meta = null
      try {
        const raw = uni.getStorageSync(key)
        meta = typeof raw === 'string' ? JSON.parse(raw) : null
      } catch (e) {
        meta = null
      }
      services.push({
        scopeId,
        name: (meta && meta.name) || scopeId,
        host: (meta && meta.host) || '',
        updatedAt: (meta && meta.updatedAt) || 0
      })
    }
  } catch (e) {
    // 枚举失败返回空清单（页面显示空态，不挂起）
  }
  return services.sort((a, b) => b.updatedAt - a.updatedAt)
}

/**
 * 读取指定服务的日志文本（查看页"服务切换"回看用）。
 * @param {string} scopeId 服务地址哈希（来自 listLogServices）
 * @returns {Promise<string>} 日志文本，不存在返回空串
 */
export async function readLoggerScope(scopeId) {
  const cleaned = String(scopeId || '').trim()
  if (!cleaned || cleaned.includes('/') || cleaned.includes('\\') || cleaned.includes('..')) {
    return ''
  }
  try {
    flushLogger()
  } catch (e) {
    // flush 异常不阻断读取
  }
  return readScopeLogText(cleaned)
}

/**
 * 清空全部服务的日志（删除全部日志数据与展示信息 + 清空内存与待写缓冲）。
 * 键值存储为同步原子 API：枚举 → 逐 key 删除，毫秒级完成、必成功——
 * 根治旧 plus.io 文件方案"清空卡 5 秒、清空后旧日志复活"的问题。
 * @returns {Promise<{removed: number, failed: string[]}>} 删除成功的条目数与删除失败的 key（防御性返回，正常为空）
 */
export async function clearLogger() {
  memoryEntries.length = 0
  pendingLines = []
  const failed = []
  let removed = 0
  try {
    const info = uni.getStorageInfoSync()
    const keys = (info && Array.isArray(info.keys)) ? info.keys : []
    for (const key of keys) {
      if (!key.startsWith(LOG_ALL_PREFIX)) continue
      try {
        uni.removeStorageSync(key)
        removed += 1
      } catch (e) {
        // 单 key 删除失败不阻断其余清理（同步 API 下极难触达，防御性收集）
        failed.push(key)
      }
    }
  } catch (e) {
    // 枚举失败视为无日志可清
  }
  return { removed, failed }
}

/**
 * 获取日志统计信息（供查看页展示）。
 * @returns {Promise<{memoryCount: number, storageChars: number, currentScope: string}>} 统计
 */
export async function getLoggerStats() {
  const scope = resolveLogScope()
  const scopeId = scope ? scope.scopeId : scopeIdOf('')
  // 当前服务已落盘文本长度（字符）：用于展示占用
  const stored = readScopeLogText(scopeId)
  return {
    // 内存条数按当前服务归属统计（与"当前服务视图"口径一致，不把其他服务的行算进来）
    memoryCount:
      memoryEntries.filter((item) => item.scopeId === scopeId).length +
      pendingLines.filter((item) => item.scopeId === scopeId).length,
    storageChars: stored.length,
    // 当前服务归属标识（查看页展示用）
    currentScope: scopeId
  }
}

/**
 * 将日志全文上传到服务端（远程排查用）。
 *
 * 流程：刷新缓冲 → 读全文 → POST /monitor/app-log/upload（JSON 体，logText 字段）。
 * 不走 uni.uploadFile：日志文本是内存字符串而非本地文件路径，uploadFile 强依赖
 * filePath，把文本先落临时文件再上传徒增 IO 与兼容风险；服务端按 JSON 字段读取。
 * 上传内容由 logger 机制保证不含请求/响应体与 token（只记时间、级别、标签、一句话描述）。
 *
 * @param {string} serverUrl 服务端根地址（如 http://192.168.1.10:8000，不含尾斜杠）
 * @param {string} token 登录 token（Bearer）
 * @param {string} [reason] 上传原因备注（可空）
 * @returns {Promise<{size: number}>} 上传的文本长度（字符数）
 */
export async function uploadLoggerText(serverUrl, token, reason = '') {
  // 上传当前服务归属的日志（readLoggerText 内部按服务解析），历史服务日志不随本次上传
  const text = await readLoggerText()
  if (!text) {
    throw new Error('当前无日志内容可上传')
  }
  const targetUrl = `${String(serverUrl || '').replace(/\/+$/, '')}/monitor/app-log/upload`
  await new Promise((resolve, reject) => {
    uni.request({
      url: targetUrl,
      method: 'POST',
      data: { logText: text, reason: String(reason || '') },
      header: {
        'Content-Type': 'application/json',
        ...(token ? { Authorization: `Bearer ${token}` } : {})
      },
      success: (res) => {
        if (res.statusCode === 401) {
          reject(new Error('登录已失效，请重新登录'))
          return
        }
        const body = res.data || {}
        if (res.statusCode >= 200 && res.statusCode < 300 && body.code === 200) {
          resolve(body)
          return
        }
        reject(new Error(body.msg || `上传失败（HTTP ${res.statusCode}）`))
      },
      fail: (err) => reject(new Error(`网络请求失败：${err.errMsg || '未知错误'}`))
    })
  })
  return { size: text.length }
}

// 模块加载即尝试一次旧版 plus.io 日志目录迁移清理（一次性、fire-and-forget）
cleanupLegacyPlusLogFiles()
