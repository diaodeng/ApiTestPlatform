/**
 * 用例执行结果数据归一化工具。
 * 后端 runHistory 详情里 teststeps[].result 的 response/logs 可能是两种形态：
 * 1. 对象：直接使用（response: {status_code, headers, body, text, ...}；logs: {before_request, after_response, error}）；
 * 2. 字符串：gzip 压缩 + base64 编码的 JSON（与 web 端 decompressText 同链路：atob → pako.inflate → JSON.parse）。
 * App 端运行时（App 平台 v8）没有 atob，因此自带 base64 解码实现。
 * 注意：teststeps 内部字段为 snake_case（后端 TestCase 结构），error_events 条目字段为 camelCase，
 * 读取时统一做双键兼容。
 */
import { inflate } from 'pako'

/** 标准 base64 字符表 */
const B64_CHARS = 'ABCDEFGHIJKLMNOPQRSTUVWXYZabcdefghijklmnopqrstuvwxyz0123456789+/'

/**
 * base64 解码为二进制串（替代运行时缺失的 atob，纯 JS 实现，各端一致）。
 * @param {string} input base64 文本
 * @returns {string} 每字符一个字节的二进制串
 */
function base64Decode(input) {
  const clean = String(input || '').replace(/[^A-Za-z0-9+/]/g, '')
  let output = ''
  let bits = 0
  let acc = 0
  for (let i = 0; i < clean.length; i += 1) {
    const value = B64_CHARS.indexOf(clean.charAt(i))
    if (value < 0) continue
    acc = (acc << 6) | value
    bits += 6
    if (bits >= 8) {
      bits -= 8
      output += String.fromCharCode((acc >> bits) & 0xff)
    }
  }
  return output
}

/**
 * UTF-8 手工解码（字节序列 → 字符串）。
 * pako 3.x 的 inflate 不再支持 {to:'string'} 选项（返回 Uint8Array），
 * App 端运行时不保证有 TextDecoder，因此自带纯 JS 解码，各端行为一致。
 * @param {Uint8Array} bytes 字节序列
 * @returns {string} 解码文本
 */
function utf8Decode(bytes) {
  let out = ''
  let i = 0
  while (i < bytes.length) {
    const b = bytes[i]
    if (b < 0x80) {
      out += String.fromCharCode(b)
      i += 1
    } else if (b < 0xe0) {
      out += String.fromCharCode(((b & 0x1f) << 6) | (bytes[i + 1] & 0x3f))
      i += 2
    } else if (b < 0xf0) {
      out += String.fromCharCode(((b & 0x0f) << 12) | ((bytes[i + 1] & 0x3f) << 6) | (bytes[i + 2] & 0x3f))
      i += 3
    } else {
      const codePoint = ((b & 0x07) << 18) | ((bytes[i + 1] & 0x3f) << 12) | ((bytes[i + 2] & 0x3f) << 6) | (bytes[i + 3] & 0x3f)
      const offset = codePoint - 0x10000
      out += String.fromCharCode(0xd800 + (offset >> 10), 0xdc00 + (offset & 0x3ff))
      i += 4
    }
  }
  return out
}

/**
 * gzip + base64 文本解压（web 端 decompressText 同链路；pako 3.x 返回字节序列，需手工 utf8 解码）。
 * @param {string} compressedText 压缩文本
 * @returns {string} 解压后的文本，失败返回空串
 */
export function decompressRunText(compressedText) {
  try {
    const binData = new Uint8Array(base64Decode(compressedText).split('').map((ch) => ch.charCodeAt(0)))
    return utf8Decode(inflate(binData))
  } catch (error) {
    console.error('[run-data] 解压失败', error)
    return ''
  }
}

/**
 * 从对象中按候选键取第一个非空值（空串视为空，兼容 snake_case/camelCase 双键）。
 * @param {object} source 数据对象
 * @param {Array<string>} keys 候选键列表
 * @returns {*} 第一个非空值，全部为空返回 undefined
 */
function pickValue(source, keys) {
  if (!source || typeof source !== 'object') return undefined
  for (const key of keys) {
    const value = source[key]
    if (value === null || value === undefined) continue
    if (typeof value === 'string' && !value.trim()) continue
    return value
  }
  return undefined
}

/**
 * 键值数据归一为数组：兼容两种落库形态——
 * 1. {k1: v1, ...} 普通对象（执行历史 run 版 dump 常见）；
 * 2. [{key, value, ...}] 列表（用例详情 TRequest 的 dict2list 产物，字段为 snake/camel 双态）。
 * 统一输出 [{key, value}] 展示数组（保持原始键序），非对象/数组返回空数组。
 * @param {*} source 键值数据（对象或列表）
 * @returns {Array<{key: string, value: string}>} 键值对数组
 */
function normalizeKeyValueList(source) {
  if (!source) return []
  if (Array.isArray(source)) {
    return source
      .filter((item) => item && typeof item === 'object' && item.key != null && item.key !== '')
      .map((item) => ({ key: String(item.key), value: normalizeEntryValue(item.value) }))
  }
  if (typeof source === 'object') {
    return objectToEntries(source)
  }
  return []
}

/**
 * 将 {k1: v1, ...} 形式的对象转为 [{key, value}] 展示数组（保持原始键序）。
 * 值统一转为字符串：对象/数组用 JSON 紧凑串，null/undefined 显示空串，其余 String()。
 * @param {*} source 数据对象
 * @returns {Array<{key: string, value: string}>} 键值对数组，非对象返回空数组
 */
function objectToEntries(source) {
  if (!source || typeof source !== 'object' || Array.isArray(source)) return []
  return Object.keys(source).map((key) => ({ key, value: normalizeEntryValue(source[key]) }))
}

/**
 * 键值对单值转字符串：对象/数组紧凑 JSON 串，null/undefined 空串，其余 String()。
 * @param {*} value 原始值
 * @returns {string} 字符串值
 */
function normalizeEntryValue(value) {
  if (value === null || value === undefined) return ''
  if (typeof value === 'object') return JSON.stringify(value)
  return String(value)
}

/**
 * JSON 美化：内容可解析为对象/数组时返回两空格缩进的格式化文本，否则原样返回。
 * 用于响应体/请求体的"格式化"切换展示。
 * @param {*} text 任意文本
 * @returns {string} 美化后的文本（或原文）
 */
export function prettyJsonText(text) {
  if (text === null || text === undefined) return ''
  const raw = String(text)
  const trimmed = raw.trim()
  // 快速排除：JSON 对象/数组只会以 { 或 [ 开头
  if (!trimmed || !/^[{[]/.test(trimmed)) return raw
  try {
    const parsed = JSON.parse(trimmed)
    if (parsed && typeof parsed === 'object') {
      return JSON.stringify(parsed, null, 2)
    }
    return raw
  } catch (error) {
    return raw
  }
}

/**
 * 响应体字段归一：body 在后端 ResponseData 中类型为 Union[str, bytes, List, Dict]，
 * JSON 响应经项目 hook/断言链路后可能以 dict/list 对象形态落库（web 端 beautifulJson
 * 对对象直接 stringify 展示正常，App 此前原样插值导致显示 [object Object]）。
 * 对象/数组统一序列化为两空格缩进的格式化 JSON 文本，其余转字符串。
 * @param {*} value body/text 原始值
 * @returns {string} 可直接展示的文本
 */
function normalizeBodyText(value) {
  if (value === null || value === undefined) return ''
  if (typeof value === 'object') {
    try {
      return JSON.stringify(value, null, 2)
    } catch (error) {
      console.error('[run-data] 响应体对象序列化失败', error)
      return String(value)
    }
  }
  return String(value)
}

/**
 * 归一化步骤响应：返回 { statusCode, headers, contentType, body, text }；对象直接取，字符串先解压再 JSON.parse。
 * @param {*} response 原始 response（对象或压缩字符串）
 * @returns {object|null} { statusCode, headers, contentType, body, text, raw }，无法解析返回 null
 */
export function normalizeStepResponse(response) {
  if (response === null || response === undefined || response === '') return null
  let data = response
  if (typeof data === 'string') {
    const text = decompressRunText(data)
    if (!text) return null
    try {
      data = JSON.parse(text)
    } catch (error) {
      // 解压成功但不是 JSON：当作纯文本展示
      return { statusCode: '', headers: [], contentType: '', body: text, text: '', raw: null }
    }
  }
  if (typeof data !== 'object') return null
  return {
    statusCode: pickValue(data, ['status_code', 'statusCode']) ?? '',
    headers: objectToEntries(pickValue(data, ['headers'])),
    contentType: pickValue(data, ['content_type', 'contentType']) ?? '',
    body: normalizeBodyText(pickValue(data, ['body'])),
    text: normalizeBodyText(pickValue(data, ['text'])),
    raw: data
  }
}

/**
 * 归一化步骤请求（执行历史里保存的是变量渲染后的实际请求：url 已拼接 base_url、变量已替换）。
 * run 版 TRequest/TWebsocket dump 出的 params/headers/data/cookies 已是 {k: v} 普通对象，
 * json 字段（req_json 的 by_alias 输出）可能为对象/数组/字符串，统一转格式化文本展示。
 * @param {*} request 步骤 request 原始数据
 * @returns {object|null} { method, url, params, headers, jsonText, dataText }，无请求数据返回 null
 */
export function normalizeStepRequest(request) {
  if (!request || typeof request !== 'object') return null
  // 请求体 JSON：对象/数组直接格式化，字符串尝试解析美化（失败原样展示）
  const jsonRaw = pickValue(request, ['json', 'req_json'])
  let jsonText = ''
  if (jsonRaw !== undefined && jsonRaw !== null) {
    jsonText = typeof jsonRaw === 'string' ? prettyJsonText(jsonRaw) : JSON.stringify(jsonRaw, null, 2)
  }
  // 请求体 Data：form/text 等数据，对象转格式化 JSON，其余转字符串
  const dataRaw = pickValue(request, ['data'])
  let dataText = ''
  if (dataRaw !== undefined && dataRaw !== null && dataRaw !== '') {
    dataText = typeof dataRaw === 'object' ? JSON.stringify(dataRaw, null, 2) : String(dataRaw)
  }
  return {
    method: pickValue(request, ['method']) || '',
    url: pickValue(request, ['url']) || '',
    params: normalizeKeyValueList(pickValue(request, ['params'])),
    headers: normalizeKeyValueList(pickValue(request, ['headers'])),
    jsonText,
    dataText
  }
}

/**
 * 归一化用例详情页的步骤定义（未执行的原始步骤，无 result）。
 * 与 normalizeStep 同构，但 request/response/logs/errors 直接置空——
 * 用例详情只展示步骤的静态定义（名称/类型/方法/URL/参数），不含执行结果。
 * @param {object} step 用例详情 teststeps 数组项（snake_case，TRequest 形态：params/headers 为列表）
 * @returns {object} 展示模型（与 normalizeStep 同构）
 */
export function normalizeCaseStep(step) {
  return {
    name: pickValue(step, ['name']) || '未命名步骤',
    stepType: pickValue(step, ['step_type', 'stepType']) ?? '',
    enable: step?.enable !== false,
    request: normalizeStepRequest(pickValue(step, ['request'])),
    method: pickValue(step?.request || {}, ['method']) || '',
    url: pickValue(step?.request || {}, ['url']) || '',
    status: null,
    success: null,
    duration: null,
    response: null,
    logs: null,
    errors: []
  }
}

/**
 * 归一化用例详情的用例级配置（TConfig）：基础地址/公共请求头/公共变量。
 * variables 为 dict2list 列表或对象双形态，统一转键值数组；空配置返回空结构。
 * @param {*} config 用例 request.config 原始数据
 * @returns {object} { baseUrl, headers, variables }
 */
export function normalizeCaseConfig(config) {
  if (!config || typeof config !== 'object') return { baseUrl: '', headers: [], variables: [] }
  return {
    baseUrl: pickValue(config, ['base_url', 'baseUrl']) || '',
    headers: normalizeKeyValueList(pickValue(config, ['headers'])),
    variables: normalizeKeyValueList(pickValue(config, ['variables']))
  }
}

/**
 * 归一化步骤日志：返回 { before, after, error, full }。
 * 对象直接取，字符串先解压再 JSON.parse；full 为三段按"请求前→响应后→异常"顺序拼接的全量文本
 * （执行结果页"日志"区块默认展示全量，不再只显示异常日志）。
 * @param {*} logs 原始 logs（对象或压缩字符串）
 * @returns {object|null} { before, after, error, full }，无法解析返回 null
 */
export function normalizeStepLogs(logs) {
  if (logs === null || logs === undefined || logs === '') return null
  let data = logs
  if (typeof data === 'string') {
    const text = decompressRunText(data)
    if (!text) return null
    try {
      data = JSON.parse(text)
    } catch (error) {
      return { before: text, after: '', error: '', full: text }
    }
  }
  if (typeof data !== 'object') return null
  const before = normalizeBodyText(pickValue(data, ['before_request', 'beforeRequest']) ?? '')
  const after = normalizeBodyText(pickValue(data, ['after_response', 'afterResponse']) ?? '')
  const error = normalizeBodyText(pickValue(data, ['error']) ?? '')
  // 全量日志：按发生顺序拼接（请求前日志 + 响应后日志 + 异常信息），段落间空行分隔，空段跳过
  const segments = []
  if (before) segments.push(before)
  if (after) segments.push(after)
  if (error) segments.push(error)
  return { before, after, error, full: segments.join('\n\n') }
}

/**
 * 归一化步骤错误事件列表（断言失败/执行异常），键名做 snake/camel 双兼容。
 * @param {*} events 原始 error_events
 * @returns {Array<object>} [{ errorType, checkKey, assertName, expected, actual, message }]
 */
export function normalizeStepErrors(events) {
  const list = Array.isArray(events) ? events : []
  return list.map((item) => ({
    errorType: pickValue(item, ['errorType', 'error_type']) || '',
    checkKey: pickValue(item, ['checkKey', 'check_key']) || '',
    assertName: pickValue(item, ['assertName', 'assert_name']) || '',
    expected: pickValue(item, ['expectedValue', 'expected_value']) ?? '',
    actual: pickValue(item, ['actualValue', 'actual_value']) ?? '',
    message: pickValue(item, ['errorMessage', 'error_message']) || ''
  }))
}

/**
 * 步骤展示模型：name/stepType/enable/status/success/duration + 归一化后的 request/response/logs/errors。
 * @param {object} step teststeps 数组项（snake_case）
 * @returns {object} 展示模型
 */
export function normalizeStep(step) {
  const result = (step && step.result) || {}
  const response = normalizeStepResponse(pickValue(result, ['response']))
  const logs = normalizeStepLogs(pickValue(result, ['logs']))
  return {
    name: pickValue(step, ['name']) || '未命名步骤',
    stepType: pickValue(step, ['step_type', 'stepType']) ?? '',
    enable: step?.enable !== false,
    request: normalizeStepRequest(pickValue(step, ['request'])),
    method: pickValue(step?.request || {}, ['method']) || '',
    url: pickValue(step?.request || {}, ['url']) || '',
    status: pickValue(result, ['status']) ?? null,
    success: pickValue(result, ['success']) ?? null,
    duration: pickValue(result, ['duration']) ?? null,
    response,
    logs,
    errors: normalizeStepErrors(pickValue(result, ['error_events', 'errorEvents']) || [])
  }
}
