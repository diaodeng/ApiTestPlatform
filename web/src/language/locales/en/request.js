// 全局请求拦截器语言包（英文）：与 zh/request.js 的 key 完全同构
export default {
  request: {
    duplicateSubmit: 'Data is being processed, please do not submit repeatedly',
    sessionExpired: 'Your session has expired. You can stay on this page or log in again',
    systemTip: 'System Notice',
    relogin: 'Log In Again',
    invalidSession: 'Invalid session or session expired, please log in again.',
    networkError: 'Backend API connection error',
    timeout: 'API request timed out',
    apiAbnormal: 'API {code} error',
    apiStatusAbnormal: 'API {code} error',
    validationFailed: 'Request validation failed',
    downloading: 'Downloading data, please wait',
    downloadFailed: 'Error downloading file, please contact the administrator!'
  },
  errorCode: {
    '401': 'Authentication failed, unable to access system resources',
    '403': 'You do not have permission for this operation',
    '404': 'The requested resource does not exist',
    errorCodeDefault: 'Unknown system error, please report it to the administrator'
  }
}
