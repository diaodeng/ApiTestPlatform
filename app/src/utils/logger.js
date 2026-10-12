/**
 * 应用运行日志（客户端本地日志）模块。
 *
 * 设计目标（对应"每次接口调用加日志、异常可查、性能不受影响、日志不堆积"四点要求）：
 * - 分级：debug / info / warn / error；error 额外镜像 console.error，USB 连接
 *   HBuilderX 真机调试时控制台天然可见；
 * - 内容克制：只记时间、级别、来源标签与一句话描述，不记请求/响应体（既避免大对象
 *   序列化开销，也避免把 token 等敏感信息落盘）；
 * - 服务归属：每行自动附加当前服务标识（名称+域名），多服务切换后日志可区分归属；
 *   落盘按服务分文件（`_doc/logs/app_runtime_<服务名>.log`），切换服务后各自追加，
 *   互不混杂（request 层日志同时记录完整 URL 双保险）；
 * - 性能：日志先进内存环形缓冲，攒够一批（或遇到 error、切后台）才批量落盘一次，
 *   不逐条同步写文件；
 * - 不堆积：内存环形缓冲固定条数上限（丢最旧），每个日志文件固定大小上限（超过后
 *   保留较新的一半），并提供页面入口手动清空；
 * - 超时兜底：所有 plus.io 操作带超时（回调丢失是常态场景：切后台/webview 挂起/切服务
 *   时序窗口），落盘整批超时后重置写链丢弃当批，读取超时降级内存缓冲——
 *   保证任何 IO 异常都不会造成"运行日志一直加载中"（历史上只能重启 App 恢复）。
 *
 * 落盘位置（仅 App 端）：应用私有文档目录 `_doc/logs/`（plus.io 读写，卸载 App
 * 随之清除）；H5 端无 plus.io，仅保留内存缓冲（开发调试够用）。
 *
 * 服务上下文注入：logger 属底层模块，不能反向 import storage（循环依赖），
 * 由 main.js 启动时调 setLogContextProvider 注册"读取当前服务条目"的回调。
 *
 * 查看入口：个人中心 →「运行日志」（pages/app-log/app-log.vue，含历史服务文件）。
 */
// 内存环形缓冲条数上限：超过后丢弃最旧条目
const MAX_MEMORY_ENTRIES = 500
// 批量落盘阈值：内存中攒够该条数才写一次文件
const FLUSH_THRESHOLD = 10
// 单个日志文件大小上限（字节）：超过后旋转为保留较新的一半
const MAX_FILE_BYTES = 200 * 1024
// 单次 plus.io 操作超时上限（毫秒）：plus.io 的回调在切后台/webview 挂起/切服务等场景
// 可能永久丢失，无超时会拖死共享落盘链与日志读取（历史上表现为"运行日志一直加载中"，
// 只能重启 App 恢复）；超时按失败降级，读取回退内存缓冲，落盘丢弃当批
const IO_TIMEOUT_MS = 5000
// 单次落盘批次全程超时上限：一个批次可能跨多个文件读写+旋转，放宽到单操作的三倍
const FLUSH_TIMEOUT_MS = 15000
// 读取方等待落盘链完成的最长时间：超时后不再等，直接读文件当前内容（读旧内容好过永久转圈）
const FLUSH_WAIT_TIMEOUT_MS = 8000
// 日志子目录（位于 _doc/ 私有目录）
const LOG_DIR_NAME = 'logs'
// 默认日志文件名：无服务或服务名不可用时归入该文件
const DEFAULT_LOG_FILE_NAME = 'app_runtime_default.log'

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
/** 内存环形缓冲（已格式化的日志行，最旧在前） */
const memoryLines = []
/** 待落盘缓冲（攒批写文件，减少 IO 次数），元素为 {file, line} */
let pendingLines = []
/** 落盘写操作串行链：保证并发 flush 时文件内容顺序一致、不交错 */
let writeChain = Promise.resolve()
/** 各日志文件的当前大小（字节，估算；flush 时按实际值校正），key 为文件名 */
const fileBytesMap = {}
/** 文件大小是否已初始化（首次 flush 前需要探测一次真实大小），key 为文件名 */
const fileSizeKnownMap = {}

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
 * 解析当前日志应写入的文件名：按服务名分文件（`app_runtime_<安全名>.log`），
 * 服务名缺失（如还没添加任何服务）时归入 default 文件。
 * 服务名做文件名安全化：仅保留字母数字-_，其余转 _，超长截断，空结果回退 default。
 * @returns {string} 文件名
 */
function resolveLogFileName() {
  const ctx = getLogContext()
  if (!ctx || !ctx.name) {
    return DEFAULT_LOG_FILE_NAME
  }
  const safeName = String(ctx.name)
    .replace(/[^A-Za-z0-9\-_]/g, '_')
    .slice(0, 32)
    .replace(/^_+|_+$/g, '')
  if (!safeName) {
    return DEFAULT_LOG_FILE_NAME
  }
  return `app_runtime_${safeName}.log`
}

/**
 * 构造服务标识前缀（行内可见）：`[服务名@host]`，无服务上下文时返回空串。
 * host 取域名部分（协议后的主机[:端口]），避免整段 URL 太长。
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
 * 是否在 App 端（plus 可用）。
 * @returns {boolean} App 端返回 true
 */
function isPlusAvailable() {
  // eslint-disable-next-line no-undef
  return typeof plus !== 'undefined' && !!plus.io
}

/**
 * 给 Promise 加超时保护（logger 内所有 plus.io 操作必须经过此包装）。
 * plus.io 的回调一旦丢失，未包装的 Promise 会永久 pending：
 * - 落盘链上挂一次 = 之后所有 flush/读取全部死等，只能重启 App；
 * - 页面 loadLogs 等在读取上 = "加载中"永远不消失。
 * 超时不 reject 原任务语义（原任务可能仍在后台），仅让调用方按失败降级。
 * @param {Promise} promise 原始 Promise
 * @param {number} timeoutMs 超时毫秒数
 * @param {string} label 超时时的日志标识（便于真机排查哪类 IO 卡住）
 * @returns {Promise} 超时后 reject（Error.message 带 [logger IO 超时] 前缀）的 Promise
 */
function withIoTimeout(promise, timeoutMs, label) {
  let timer = null
  const timeoutPromise = new Promise((resolve, reject) => {
    timer = setTimeout(() => {
      reject(new Error(`[logger IO 超时] ${label}（${timeoutMs}ms）`))
    }, timeoutMs)
  })
  return Promise.race([promise, timeoutPromise]).finally(() => {
    if (timer) clearTimeout(timer)
  })
}

/**
 * 解析日志子目录句柄（_doc/logs/，不存在时按需创建）。
 * @param {boolean} create 不存在时是否创建
 * @returns {Promise<object>} 目录 DirectoryEntry
 */
function resolveLogDir(create) {
  const task = new Promise((resolve, reject) => {
    // eslint-disable-next-line no-undef
    plus.io.resolveLocalFileSystemURL(
      '_doc/',
      (docEntry) => {
        docEntry.getDirectory(
          LOG_DIR_NAME,
          { create: !!create },
          (dirEntry) => resolve(dirEntry),
          (err) => reject(new Error(toLogText(err)))
        )
      },
      (err) => reject(new Error(toLogText(err)))
    )
  })
  return withIoTimeout(task, IO_TIMEOUT_MS, 'resolveLogDir')
}

/**
 * 获取（或创建）指定日志文件句柄（位于 _doc/logs/ 子目录内）。
 * @param {object} dirEntry _doc/logs 目录句柄
 * @param {string} fileName 日志文件名
 * @param {boolean} create 不存在时是否创建
 * @returns {Promise<object>} 文件 FileEntry
 */
function getFileEntry(dirEntry, fileName, create) {
  const task = new Promise((resolve, reject) => {
    dirEntry.getFile(fileName, { create: !!create }, (entry) => resolve(entry), (err) =>
      reject(new Error(toLogText(err)))
    )
  })
  return withIoTimeout(task, IO_TIMEOUT_MS, 'getFileEntry')
}

/**
 * 以追加方式写入文本到日志文件（调用方需保证串行）。
 * @param {object} entry 文件句柄
 * @param {string} text 待追加文本
 * @returns {Promise<number>} 追加的字符数
 */
function appendToFile(entry, text) {
  const task = new Promise((resolve, reject) => {
    entry.createWriter(
      (writer) => {
        writer.onwrite = () => resolve(text.length)
        writer.onerror = (e) => reject(new Error(toLogText(e)))
        // seek 到当前文件长度实现追加（writer.length 即文件当前长度）
        writer.seek(writer.length)
        writer.write(text)
      },
      (e) => reject(new Error(toLogText(e)))
    )
  })
  return withIoTimeout(task, IO_TIMEOUT_MS, 'appendToFile')
}

/**
 * 读取日志文件全部文本。
 * @param {object} entry 文件句柄
 * @returns {Promise<string>} 文件内容，空文件返回空串
 */
function readFromFile(entry) {
  const task = new Promise((resolve, reject) => {
    entry.file(
      (fileInfo) => {
        if (!fileInfo || !fileInfo.size) {
          resolve('')
          return
        }
        // eslint-disable-next-line no-undef
        const reader = new plus.io.FileReader()
        reader.onloadend = () => resolve(reader.result || '')
        reader.onerror = (e) => reject(new Error(toLogText(e)))
        reader.readAsText(fileInfo, 'utf-8')
      },
      (e) => reject(new Error(toLogText(e)))
    )
  })
  return withIoTimeout(task, IO_TIMEOUT_MS, 'readFromFile')
}

/**
 * 文件旋转：读出全文，丢弃较旧的一半（按整行切分），重写回文件。
 * 让"最近日志"始终可查，同时限制文件体积不无限增长。
 * @param {object} entry 文件句柄
 * @returns {Promise<number>} 旋转后的文件大小（字符数估算）
 */
async function rotateLogFile(entry) {
  const full = await readFromFile(entry)
  if (!full) return 0
  let keep = full.slice(Math.floor(full.length / 2))
  // 从一半处截断可能切在行中间，丢弃到下一个换行符，保证行完整
  const firstNewline = keep.indexOf('\n')
  if (firstNewline >= 0) keep = keep.slice(firstNewline + 1)
  const truncateTask = new Promise((resolve, reject) => {
    entry.createWriter(
      (writer) => {
        writer.onwrite = () => resolve()
        writer.onerror = (e) => reject(new Error(toLogText(e)))
        // 先截断整个文件再从头写入，避免残留旧内容尾巴
        writer.truncate(0)
      },
      (e) => reject(new Error(toLogText(e)))
    )
  })
  await withIoTimeout(truncateTask, IO_TIMEOUT_MS, 'rotateTruncate')
  if (keep) await appendToFile(entry, keep)
  return keep.length
}

/**
 * 把待落盘缓冲写入文件（内部实现）。
 * 首次写入前探测真实文件大小；写入后超上限触发旋转。
 * 整体带超时：任何文件卡死都不允许拖死共享落盘链（超时由 scheduleFlush 统一处理）。
 * @returns {Promise<void>}
 */
async function doFlush() {
  if (!pendingLines.length || !isPlusAvailable()) return
  // 按目标文件名分组：一次 flush 内可能混有切换服务前后两批日志，
  // 各自追加到对应服务文件，保证服务归属不串
  const batchByFile = {}
  for (const item of pendingLines) {
    const target = item.file || DEFAULT_LOG_FILE_NAME
    ;(batchByFile[target] = batchByFile[target] || []).push(item.line)
  }
  pendingLines = []
  const dirEntry = await resolveLogDir(true)
  for (const fileName of Object.keys(batchByFile)) {
    const text = batchByFile[fileName].join('\n') + '\n'
    let entry
    try {
      // 不创建：仅探测已有文件大小
      entry = await getFileEntry(dirEntry, fileName, false)
      if (!fileSizeKnownMap[fileName]) {
        const statTask = new Promise((resolve, reject) =>
          entry.file((f) => resolve(f), (e) => reject(new Error(toLogText(e))))
        )
        const fileInfo = await withIoTimeout(statTask, IO_TIMEOUT_MS, 'statFileSize')
        fileBytesMap[fileName] = fileInfo ? fileInfo.size : 0
        fileSizeKnownMap[fileName] = true
      }
    } catch (e) {
      // 文件尚不存在：从零开始创建
      entry = await getFileEntry(dirEntry, fileName, true)
      fileBytesMap[fileName] = 0
      fileSizeKnownMap[fileName] = true
    }
    fileBytesMap[fileName] += await appendToFile(entry, text)
    if (fileBytesMap[fileName] > MAX_FILE_BYTES) {
      fileBytesMap[fileName] = await rotateLogFile(entry)
    }
  }
}

/**
 * 请求一次落盘（串行排队）。
 * 整批带全程超时；任何失败（含超时）都重置落盘链并丢弃当批缓冲，
 * 保证 writeChain 永不因单次 IO 卡死而永久挂起——日志绝不影响主流程。
 */
function scheduleFlush() {
  writeChain = writeChain
    .then(() => withIoTimeout(doFlush(), FLUSH_TIMEOUT_MS, 'doFlush 整批'))
    .catch((e) => {
      // 落盘失败/超时：清空待写缓冲防止无限膨胀，下次再攒新批次。
      // 重置为已决议链：即使 doFlush 内部还有悬挂任务也与之脱钩，
      // 后续 flush 和读取不再排队等它（这是"日志一直加载中"的根治点）。
      writeChain = Promise.resolve()
      pendingLines = []
      // 静默降级但留痕到控制台（真机 USB 调试可见），不上屏不打扰用户
      try {
        console.warn('[logger] 落盘失败已丢弃当批', e && e.message ? e.message : e)
      } catch (inner) {
        // console 异常时忽略
      }
    })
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
    const parts = args.map((item) => toLogText(item))
    const line = `[${formatTime()}] [${level}] [${tag}] ${buildServerPrefix()}${parts.join(' ')}`
    // 该行归属的日志文件：按当前服务分文件（记录行时快照，切换服务后旧行仍归旧文件）
    const targetFile = isPlusAvailable() ? resolveLogFileName() : ''
    // 内存环形缓冲：超上限丢最旧
    memoryLines.push(line)
    if (memoryLines.length > MAX_MEMORY_ENTRIES) {
      memoryLines.splice(0, memoryLines.length - MAX_MEMORY_ENTRIES)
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
    if (isPlusAvailable()) {
      pendingLines.push({ file: targetFile, line })
      if (level === LEVEL_ERROR || pendingLines.length >= FLUSH_THRESHOLD) {
        scheduleFlush()
      }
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
 * 立即把待落盘缓冲写入文件（App 切后台时调用，防丢最后一批发日志）。
 * @returns {Promise<void>} 限时等待的落盘结果：超时/失败不抛出（调用方多为 onHide 兜底）
 */
export function flushLogger() {
  if (pendingLines.length) scheduleFlush()
  // 限时等待：读取方（readLoggerText 等）要在 flush 完成后才读文件，
  // 若无超时，落盘链一旦卡死会连带所有读取一起挂起（历史 bug 根因）
  return withIoTimeout(writeChain, FLUSH_WAIT_TIMEOUT_MS, 'flushLogger 等待落盘链').catch(() => {})
}

/**
 * 读取日志全文（优先文件，H5 端回退内存缓冲）。
 * 读取链路全部分步超时：任何一步失败/超时都降级返回内存缓冲，页面永不永久转圈。
 * @returns {Promise<string>} 日志文本
 */
export async function readLoggerText() {
  if (isPlusAvailable()) {
    try {
      await flushLogger()
      const dirEntry = await resolveLogDir(false)
      let entry
      try {
        entry = await getFileEntry(dirEntry, resolveLogFileName(), false)
      } catch (e) {
        // 当前服务文件不存在：返回内存缓冲内容
        return memoryLines.join('\n')
      }
      const text = await readFromFile(entry)
      return text || memoryLines.join('\n')
    } catch (e) {
      // 目录/文件读取异常或超时：降级内存缓冲（读到已记录的行好过读到一无所有）
      return memoryLines.join('\n')
    }
  }
  return memoryLines.join('\n')
}

/**
 * 列出日志子目录内全部日志文件（含历史服务文件），供查看页分文件浏览。
 * 每个文件的信息读取带单文件级超时：个别条目卡住只跳过该条目，不拖死整个清单。
 * @returns {Promise<Array<{name: string, size: number, mtime: number}>>} 文件列表（按修改时间倒序）
 */
export async function listLoggerFiles() {
  if (!isPlusAvailable()) {
    return []
  }
  try {
    const dirEntry = await resolveLogDir(false)
    const reader = dirEntry.createReader()
    const entries = await withIoTimeout(
      new Promise((resolve, reject) => {
        const collected = []
        // readEntries 每次最多返回一批，需循环读到空数组为止
        const readBatch = () =>
          reader.readEntries(
            (batch) => {
              if (!batch.length) {
                resolve(collected)
                return
              }
              collected.push(...batch)
              readBatch()
            },
            (e) => reject(new Error(toLogText(e)))
          )
        readBatch()
      }),
      IO_TIMEOUT_MS,
      'listEntries'
    )
    const files = []
    for (const entry of entries) {
      if (!entry.isFile || !String(entry.name).endsWith('.log')) {
        continue
      }
      // 单文件超时只跳过该文件：清单完整性优先于单条目
      const info = await withIoTimeout(
        new Promise((resolve) => entry.file((f) => resolve(f), () => resolve(null))),
        IO_TIMEOUT_MS,
        'statFile'
      ).catch(() => null)
      if (info) {
        files.push({ name: entry.name, size: info.size, mtime: info.lastModified || 0 })
      }
    }
    return files.sort((a, b) => b.mtime - a.mtime)
  } catch (e) {
    return []
  }
}

/**
 * 读取指定日志文件内容（查看页分文件浏览用）。
 * @param {string} fileName 日志文件名（须为本模块产物命名）
 * @returns {Promise<string>} 文件文本，不存在返回空串
 */
export async function readLoggerFile(fileName) {
  const cleaned = String(fileName || '').trim()
  if (!cleaned || cleaned.includes('/') || cleaned.includes('\\') || cleaned.includes('..')) {
    return ''
  }
  if (!isPlusAvailable()) {
    return ''
  }
  try {
    await flushLogger()
    const dirEntry = await resolveLogDir(false)
    const entry = await getFileEntry(dirEntry, cleaned, false)
    return (await readFromFile(entry)) || ''
  } catch (e) {
    return ''
  }
}

/**
 * 清空日志（删除文件 + 清空内存与待写缓冲）。
 * 单文件删除带超时：个别文件删除失败不影响其余文件清理。
 * @returns {Promise<void>}
 */
export async function clearLogger() {
  memoryLines.length = 0
  pendingLines = []
  if (!isPlusAvailable()) return
  await flushLogger().catch(() => {})
  let dirEntry
  try {
    dirEntry = await resolveLogDir(false)
  } catch (e) {
    // 目录不存在即视为已清空
    Object.keys(fileBytesMap).forEach((key) => delete fileBytesMap[key])
    return
  }
  // 清空目录内全部日志文件（含历史服务文件），保持"清空"语义直观
  const files = await listLoggerFiles()
  for (const item of files) {
    try {
      const entry = await getFileEntry(dirEntry, item.name, false)
      const removeTask = new Promise((resolve, reject) => {
        entry.remove(
          () => resolve(),
          (e) => reject(new Error(toLogText(e)))
        )
      })
      await withIoTimeout(removeTask, IO_TIMEOUT_MS, 'removeFile')
    } catch (e) {
      // 单个文件删除失败/超时不影响其余文件清理
    }
  }
  Object.keys(fileBytesMap).forEach((key) => delete fileBytesMap[key])
}

/**
 * 获取日志统计信息（供查看页展示）。
 * @returns {Promise<{memoryCount: number, fileBytes: number}>} 统计
 */
export async function getLoggerStats() {
  let size = 0
  const currentFile = resolveLogFileName()
  if (isPlusAvailable() && !fileSizeKnownMap[currentFile]) {
    try {
      const dirEntry = await resolveLogDir(false)
      const entry = await getFileEntry(dirEntry, currentFile, false)
      const statTask = new Promise((resolve) => entry.file((f) => resolve(f), () => resolve(null)))
      const fileInfo = await withIoTimeout(statTask, IO_TIMEOUT_MS, 'statFileSize').catch(() => null)
      size = fileInfo ? fileInfo.size : 0
      fileBytesMap[currentFile] = size
      fileSizeKnownMap[currentFile] = true
    } catch (e) {
      size = 0
    }
  } else {
    size = fileBytesMap[currentFile] || 0
  }
  return {
    memoryCount: memoryLines.length + pendingLines.length,
    fileBytes: size,
    // 当前服务归属的日志文件名（查看页展示"本服务文件"用）
    currentFile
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
  // 上传当前服务归属的日志文件（readLoggerText 内部按服务解析文件名），
  // 历史服务文件不随本次上传（避免混入无关服务的日志）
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
