import request from '@/utils/request';

/**
 * 工单 DB 在线查看接口。
 *
 * 约定：
 * - 文件列表与目录接口同时接受 camelCase 查询参数（后端显式 alias）；
 * - 分页接口使用 @as_query 模型，参数名由后端 alias 生成，前端统一传 camelCase；
 * - 导出接口返回 Blob，业务错误时返回 JSON，需要调用方二次解析。
 */

// 查询解压目录中的 SQLite 数据库文件
export function listTicketDbFiles(ticketId, recordId) {
  return request({
    url: '/ticket/db/files',
    method: 'get',
    params: { ticketId, recordId },
  });
}

// 读取数据库的表/视图/字段/行数目录
export function getTicketDbCatalog(params) {
  return request({
    url: '/ticket/db/catalog',
    method: 'get',
    params,
  });
}

// 分页读取表数据
export function listTicketDbRows(params) {
  return request({
    url: '/ticket/db/rows',
    method: 'get',
    params,
  });
}

// 执行单条只读 SQL
export function queryTicketDb(data) {
  return request({
    url: '/ticket/db/query',
    method: 'post',
    data,
  });
}

// 按行读取单元格完整内容（列表按 4096 字符截断，双击查看时补全）
export function fetchTicketDbCell(data) {
  return request({
    url: '/ticket/db/cell',
    method: 'post',
    data,
  });
}

// 导出表数据或 SQL 结果为 xlsx/csv
export function exportTicketDb(data) {
  return request({
    url: '/ticket/db/export',
    method: 'post',
    data,
    responseType: 'blob',
  });
}