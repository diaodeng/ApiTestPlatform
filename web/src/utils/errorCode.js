// 错误码兜底文案：按当前界面语言动态取值
// 实现过程：原为静态中文对象；现改为 getter 代理，消费方仍可用 errorCode[code] 索引取值，
//          取值时经 i18n 翻译（request.errorCode.*），语言切换后无需额外处理。
import i18n from '@/language/i18n'

const zhSource = {
  '401': '认证失败，无法访问系统资源',
  '403': '当前操作没有权限',
  '404': '访问资源不存在',
  'default': '系统未知错误，请反馈给管理员'
}

// 中文源文案 -> 语言包 key 的映射（default 是语言包保留字，用 errorCodeDefault 代替）
const keyMap = {
  '401': '401',
  '403': '403',
  '404': '404',
  'default': 'errorCodeDefault'
}

function translate(code) {
  const key = keyMap[code]
  if (!key) return zhSource[code] || code
  const translated = i18n.global.t(`request.errorCode.${key}`)
  // 未命中回退中文源文案
  return translated === `request.errorCode.${key}` ? (zhSource[code] || code) : translated
}

// 导出带 getter 的代理对象：保持 errorCode[code] 索引用法不变
const errorCode = new Proxy({}, {
  get(_, prop) {
    if (typeof prop === 'string' && prop in zhSource) {
      return translate(prop)
    }
    return undefined
  }
})

export default errorCode
