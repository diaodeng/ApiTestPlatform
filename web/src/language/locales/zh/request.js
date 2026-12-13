// 全局请求拦截器语言包（中文）
export default {
  request: {
    duplicateSubmit: '数据正在处理，请勿重复提交',
    sessionExpired: '登录状态已过期，您可以继续留在该页面，或者重新登录',
    systemTip: '系统提示',
    relogin: '重新登录',
    invalidSession: '无效的会话，或者会话已过期，请重新登录。',
    networkError: '后端接口连接异常',
    timeout: '系统接口请求超时',
    apiAbnormal: '系统接口{code}异常',
    apiStatusAbnormal: '系统接口{code}异常',
    validationFailed: '请求参数校验失败',
    downloading: '正在下载数据，请稍候',
    downloadFailed: '下载文件出现错误，请联系管理员！'
  },
  errorCode: {
    '401': '认证失败，无法访问系统资源',
    '403': '当前操作没有权限',
    '404': '访问资源不存在',
    errorCodeDefault: '系统未知错误，请反馈给管理员'
  }
}
