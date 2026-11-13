/**
 * 通用格式化工具（无副作用纯函数）。
 * 集中收敛跨页面复用的展示格式化，避免各页面散落实现导致口径漂移。
 */

/**
 * 格式化执行耗时（秒）为"时分秒"可读文本。
 * 实现过程：
 * 1. 非法输入（null/undefined/NaN）返回 '-'（allowEmpty=false 时返回空串）；
 * 2. 不足 1 秒保留一位小数（如 0.8s）；1 秒及以上取整秒；
 * 3. >=1 小时输出 h m s（如 1h2m3s）；>=1 分钟输出 m s（如 2m3s）；其余输出 s；
 * 4. 各段零值省略（如 1h0m3s → 1h3s、2m0s → 2m），但整体为 0 时输出 0s。
 * @param {number|string} seconds 耗时秒（数字或数字字符串）
 * @param {object} [options] { allowEmpty: 值为空时返回空串而非 '-'（默认 false） }
 * @returns {string} 如 "1h2m3s" / "2m3s" / "45s" / "0.8s"
 */
export function formatDurationHms(seconds, { allowEmpty = false } = {}) {
  const empty = allowEmpty ? '' : '-'
  if (seconds == null || seconds === '') return empty
  const value = Number(seconds)
  if (!Number.isFinite(value) || value < 0) return empty
  // 不足 1 秒保留一位小数；1 秒及以上按整秒展示
  if (value < 1) return `${Math.round(value * 10) / 10}s`
  const total = Math.round(value)
  const hours = Math.floor(total / 3600)
  const minutes = Math.floor((total % 3600) / 60)
  const secs = total % 60
  // 非零段拼接，零值段省略（与常见计时展示习惯一致）
  const parts = []
  if (hours > 0) parts.push(`${hours}h`)
  if (minutes > 0) parts.push(`${minutes}m`)
  if (secs > 0) parts.push(`${secs}s`)
  return parts.length ? parts.join('') : '0s'
}
