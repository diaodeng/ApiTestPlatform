import request from '@/utils/request';

/**
 * 工单AI诊断配置接口（资源映射/排查知识 + 数据库字段字典）。
 *
 * 约定：
 * - 后端契约均为 camelCase（Pydantic alias），前端统一传/收 camelCase；
 * - 列表接口使用 @as_query 分页模型，rows/total 在响应 data 顶层。
 */

// ==================== 诊断配置条目 ====================

// 分页查询诊断配置条目
export function listDiagEntries(params) {
  return request({
    url: '/ticket/diag-config/entries',
    method: 'get',
    params,
  });
}

// 新增诊断配置条目
export function createDiagEntry(data) {
  return request({
    url: '/ticket/diag-config/entries',
    method: 'post',
    data,
  });
}

// 编辑诊断配置条目
export function editDiagEntry(data) {
  return request({
    url: '/ticket/diag-config/entries',
    method: 'put',
    data,
  });
}

// 删除诊断配置条目
export function deleteDiagEntry(entryId) {
  return request({
    url: `/ticket/diag-config/entries/${entryId}`,
    method: 'delete',
  });
}

// 解析预览：按项目+模块执行四层合并，查看配置生效结果
export function resolveDiagContext(params) {
  return request({
    url: '/ticket/diag-config/resolve-preview',
    method: 'get',
    params,
  });
}

// ==================== 数据库字段字典 ====================

// 分页查询字段字典
export function listDiagDicts(params) {
  return request({
    url: '/ticket/diag-config/db-dicts',
    method: 'get',
    params,
  });
}

// 新增字段字典行
export function createDiagDict(data) {
  return request({
    url: '/ticket/diag-config/db-dicts',
    method: 'post',
    data,
  });
}

// 编辑字段字典行
export function editDiagDict(data) {
  return request({
    url: '/ticket/diag-config/db-dicts',
    method: 'put',
    data,
  });
}

// 删除字段字典行
export function deleteDiagDict(dictId) {
  return request({
    url: `/ticket/diag-config/db-dicts/${dictId}`,
    method: 'delete',
  });
}

// DDL 解析：粘贴 CREATE TABLE 解析为字段行候选列表（不落库）
export function parseDictDdl(data) {
  return request({
    url: '/ticket/diag-config/db-dicts/parse-ddl',
    method: 'post',
    data,
  });
}

// 字段字典批量导入：确认后的字段行一次性落库
export function batchImportDicts(data) {
  return request({
    url: '/ticket/diag-config/db-dicts/batch-import',
    method: 'post',
    data,
  });
}
