import request from '@/utils/request'

// 查询某目标的 Host 配置列表（含与 hosts 文件的实时一致性状态与未纳管行）
export function listHostEntries(query) {
  return request({
    url: '/system/hosts/list',
    method: 'get',
    params: query
  })
}

// 目标选择器数据（服务端本机 + 在线/已配置 Agent）
export function listHostTargets() {
  return request({
    url: '/system/hosts/targets',
    method: 'get'
  })
}

// 新增 Host 条目（先落库，后对目标增量应用）
export function addHostEntry(data) {
  return request({
    url: '/system/hosts',
    method: 'post',
    data: data
  })
}

// 编辑 Host 条目（备注 / 启停状态）
export function updateHostEntry(data) {
  return request({
    url: '/system/hosts',
    method: 'put',
    data: data
  })
}

// 删除 Host 条目（同名手动行存在时返回 needConfirm，确认后携带 confirmManual 重发）
export function deleteHostEntry(data) {
  return request({
    url: '/system/hosts',
    method: 'delete',
    data: data
  })
}

// 重新应用（增量恢复）：把数据库中该目标的条目合并到 hosts 文件
export function applyHostEntries(data) {
  return request({
    url: '/system/hosts/apply',
    method: 'post',
    data: data
  })
}

// 直接删除 hosts 文件中的某一行（未纳管行/手动行，页面确认后调用）
export function deleteHostFileLine(data) {
  return request({
    url: '/system/hosts/file-line/delete',
    method: 'post',
    data: data
  })
}
