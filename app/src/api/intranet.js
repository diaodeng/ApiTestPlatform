/**
 * 内网工具箱 API（站点 / 书签 / 代登录 / 探测）。
 * 后端接口：server/modules/intranet/controller/intranet_controller.py（/intranet/*）。
 * 契约：camelCase 字段；BIGINT ID 后端已字符串化，前端按字符串透传，不做 Number() 转换。
 * 权限：intranet:site:list（查询/打开）/ intranet:site:edit（增删改）。
 */
import { get, post, put, request } from '../utils/request'

/**
 * 查询当前用户的内网站点列表。
 * @returns {Promise<Array>} 站点数组（siteId/siteName/siteUrl/adapter/autoLogin/hasCredential/sslIgnore/ownerScope...）
 */
export async function listSites() {
  // 统一封装 resolve 的是完整响应体 { code, msg, data }，此处解包出业务数据
  const res = await get('/intranet/sites')
  return res.data || []
}

/**
 * 新增或更新内网站点（siteId 存在走更新）。
 * password 留空表示沿用原凭证；sslIgnore 置位时必须带 confirmSslIgnore=true（前端已完成风险确认）。
 * @param {object} data 站点表单
 * @returns {Promise<object>} 统一响应体（msg 为结果文案）
 */
export function saveSite(data) {
  return data.siteId ? put(`/intranet/sites/${data.siteId}`, data) : post('/intranet/sites', data)
}

/**
 * 删除内网站点（后端联动停用本人凭证与绑定）。
 * @param {string} siteId 站点ID（字符串形态）
 * @returns {Promise<object>} 统一响应
 */
export function deleteSite(siteId) {
  return request({ url: `/intranet/sites/${siteId}`, method: 'DELETE' })
}

/**
 * 站点可达性/证书探测（打开站点前预检）。
 * @param {string} siteId 站点ID
 * @returns {Promise<object>} { reachable, status, tlsError, message }
 */
export async function probeSite(siteId) {
  const res = await get(`/intranet/sites/${siteId}/probe`)
  return res.data || { reachable: false, tlsError: false, message: '' }
}

/**
 * 代登录：后端调站点登录接口换取票据。
 * @param {string} siteId 站点ID
 * @returns {Promise<object>} { ok, errorCode?, inject? {type, items[]}, landingUrl }
 */
export async function loginSite(siteId) {
  const res = await post(`/intranet/sites/${siteId}/login`)
  return res.data || { ok: false, errorCode: '', message: '代登录响应为空' }
}

/**
 * 查询当前用户的内网书签列表。
 * @returns {Promise<Array>} 书签数组（bookmarkId/siteId/siteName/title/url...）
 */
export async function listBookmarks() {
  const res = await get('/intranet/bookmarks')
  return res.data || []
}

/**
 * 新增或更新书签（bookmarkId 存在走更新）。
 * @param {object} data 书签表单
 * @returns {Promise<object>} 统一响应
 */
export function saveBookmark(data) {
  return data.bookmarkId ? put(`/intranet/bookmarks/${data.bookmarkId}`, data) : post('/intranet/bookmarks', data)
}

/**
 * 删除书签。
 * @param {string} bookmarkId 书签ID
 * @returns {Promise<object>} 统一响应
 */
export function deleteBookmark(bookmarkId) {
  return request({ url: `/intranet/bookmarks/${bookmarkId}`, method: 'DELETE' })
}
