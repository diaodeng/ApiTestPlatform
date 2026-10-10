/**
 * 应用运行日志（客户端本地日志）模块。
 *
 * 设计目标（对应"每次接口调用加日志、异常可查、性能不受影响、日志不堆积"四点要求）：
 * - 分级：debug（仅开发环境记录）/ info / warn / error；error 额外镜像 console.error，
 *   USB 连接 HBuilderX 真机调试时控制台天然可见；
 * - 内容克制：只记时间、级别、来源标签与一句话描述，不记请求/响应体（既避免大对象
 *   序列化开销，也避免把 token 等敏感信息落盘）；
 * - 性能：日志先进内存环形缓冲，攒够一批（或遇到 error、切后台）才批量落盘一次，
 *   不逐条同步写文件；
 * - 不堆积：内存环形缓冲固定条数上限（丢最旧），日志文件固定大小上限（超过后保留
 *   较新的一半），并提供页面入口手动清空。
 *
 * 落盘位置（仅 App 端）：应用私有文档目录 `_doc/app_runtime.log`（plus.io 读写，
 * 卸载 App 随之清除）；H5 端无 plus.io，仅保留内存缓冲（开发调试够用）。
 *
 * 查看入口：个人中心 →「运行日志」（pages/app-log/app-log.vue）。
 */
// 内存环形缓冲条数上限：超过后丢弃最旧条目
const MAX_MEMORY_ENTRIES = 500
// 批量落盘阈值：内存中攒够该条数才写一次文件
const FLUSH_THRESHOLD = 10
// 日志文件大小上限（字节）：超过后旋转为保留较新的一半
const MAX_FILE_BYTES = 200 * 1024
// 日志文件名（位于 _doc/ 私有目录）
const LOG_FILE_NAME = 'app_runtime.log'

// 日志级别常量
const LEVEL_DEBUG = 'DEBUG'
const LEVEL_INFO = 'INFO'
const LEVEL_WARN = 'WARN'
const LEVEL_ERROR = 'ERROR'

/** 是否为开发环境（debug 级日志仅开发环境记录，避免正式包噪音） */
const DEBUG_ENABLED = process.env.NODE_ENV !== 'production'

// ===== 状态 =====
/** 内存环形缓冲（已格式化的日志行，最旧在前） */
const memoryLines = []
/** 待落盘缓冲（攒批写文件，减少 IO 次数） */
let pendingLines = []
/** 落盘写操作串行链：保证并发 flush 时文件内容顺序一致、不交错 */
let writeChain = Promise.resolve()
/** 当前记录的日志文件大小（字节，估算；flush 时按实际值校正） */
let fileBytes = 0
/** 文件大小是否已初始化（首次 flush 前需要探测一次真实大小） */
let fileSizeKnown = false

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
 * 解析 _doc/ 目录句柄。
 * @returns {Promise<object>} 目录 DirectoryEntry
 */
function resolveDocsDir() {
  return new Promise((resolve, reject) => {
    // eslint-disable-next-line no-undef
    plus.io.resolveLocalFileSystemURL(
      '_doc/',
      (dirEntry) => resolve(dirEntry),
      (err) => reject(new Error(toLogText(err)))
    )
  })
}

/**
 * 获取（或创建）日志文件句柄。
 * @param {object} dirEntry _doc 目录句柄
 * @param {boolean} create 不存在时是否创建
 * @returns {Promise<object>} 文件 FileEntry
 */
function getFileEntry(dirEntry, create) {
  return new Promise((resolve, reject) => {
    dirEntry.getFile(LOG_FILE_NAME, { create: !!create }, (entry) => resolve(entry), (err) =>
      reject(new Error(toLogText(err)))
    )
  })
}

/**
 * 以追加方式写入文本到日志文件（调用方需保证串行）。
 * @param {object} entry 文件句柄
 * @param {string} text 待追加文本
 * @returns {Promise<number>} 追加的字符数
 */
function appendToFile(entry, text) {
  return new Promise((resolve, reject) => {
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
}

/**
 * 读取日志文件全部文本。
 * @param {object} entry 文件句柄
 * @returns {Promise<string>} 文件内容，空文件返回空串
 */
function readFromFile(entry) {
  return new Promise((resolve, reject) => {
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
  await new Promise((resolve, reject) => {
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
  if (keep) await appendToFile(entry, keep)
  return keep.length
}

/**
 * 把待落盘缓冲写入文件（内部实现）。
 * 首次写入前探测真实文件大小；写入后超上限触发旋转。
 * @returns {Promise<void>}
 */
async function doFlush() {
  if (!pendingLines.length || !isPlusAvailable()) return
  const text = pendingLines.join('\n') + '\n'
  pendingLines = []
  const dirEntry = await resolveDocsDir()
  let entry
  try {
    // 不创建：仅探测已有文件大小
    entry = await getFileEntry(dirEntry, false)
    if (!fileSizeKnown) {
      const fileInfo = await new Promise((resolve, reject) =>
        entry.file((f) => resolve(f), (e) => reject(new Error(toLogText(e))))
      )
      fileBytes = fileInfo ? fileInfo.size : 0
      fileSizeKnown = true
    }
  } catch (e) {
    // 文件尚不存在：从零开始创建
    entry = await getFileEntry(dirEntry, true)
    fileBytes = 0
    fileSizeKnown = true
  }
  fileBytes += await appendToFile(entry, text)
  if (fileBytes > MAX_FILE_BYTES) {
    fileBytes = await rotateLogFile(entry)
  }
}

/**
 * 请求一次落盘（串行排队，失败静默——日志绝不影响主流程）。
 */
function scheduleFlush() {
  writeChain = writeChain
    .then(doFlush)
    .catch(() => {
      // 落盘失败时清空待写缓冲防止无限膨胀，下次再攒新批次
      pendingLines = []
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
    if (level === LEVEL_DEBUG && !DEBUG_ENABLED) return
    const parts = args.map((item) => toLogText(item))
    const line = `[${formatTime()}] [${level}] [${tag}] ${parts.join(' ')}`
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
      pendingLines.push(line)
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
 * @returns {Promise<void>}
 */
export function flushLogger() {
  if (pendingLines.length) scheduleFlush()
  return writeChain
}

/**
 * 读取日志全文（优先文件，H5 端回退内存缓冲）。
 * @returns {Promise<string>} 日志文本
 */
export async function readLoggerText() {
  if (isPlusAvailable()) {
    try {
      await flushLogger()
      const dirEntry = await resolveDocsDir()
      let entry
      try {
        entry = await getFileEntry(dirEntry, false)
      } catch (e) {
        // 文件不存在：返回内存缓冲内容
        return memoryLines.join('\n')
      }
      const text = await readFromFile(entry)
      return text || memoryLines.join('\n')
    } catch (e) {
      // 文件读取异常时降级内存缓冲
      return memoryLines.join('\n')
    }
  }
  return memoryLines.join('\n')
}

/**
 * 清空日志（删除文件 + 清空内存与待写缓冲）。
 * @returns {Promise<void>}
 */
export async function clearLogger() {
  memoryLines.length = 0
  pendingLines = []
  if (!isPlusAvailable()) return
  await flushLogger().catch(() => {})
  const dirEntry = await resolveDocsDir()
  let entry
  try {
    entry = await getFileEntry(dirEntry, false)
  } catch (e) {
    // 文件不存在即视为已清空
    fileBytes = 0
    fileSizeKnown = true
    return
  }
  await new Promise((resolve, reject) => {
    entry.remove(
      () => resolve(),
      (e) => reject(new Error(toLogText(e)))
    )
  })
  fileBytes = 0
  fileSizeKnown = true
}

/**
 * 获取日志统计信息（供查看页展示）。
 * @returns {Promise<{memoryCount: number, fileBytes: number}>} 统计
 */
export async function getLoggerStats() {
  let size = fileBytes
  if (isPlusAvailable() && !fileSizeKnown) {
    try {
      const dirEntry = await resolveDocsDir()
      const entry = await getFileEntry(dirEntry, false)
      const fileInfo = await new Promise((resolve) => entry.file((f) => resolve(f), () => resolve(null)))
      size = fileInfo ? fileInfo.size : 0
      fileBytes = size
      fileSizeKnown = true
    } catch (e) {
      size = 0
    }
  }
  return {
    memoryCount: memoryLines.length + pendingLines.length,
    fileBytes: size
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
