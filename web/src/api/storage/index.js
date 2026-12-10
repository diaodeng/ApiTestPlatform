import request from '@/utils/request'

// 数据存储配置：分页列表（响应不含密码，仅 hasPassword 标记）
export function listStorageConfigs(query) {
  return request({ url: '/storage/configs', method: 'get', params: query })
}

// 数据存储配置：启用配置下拉（业务侧选择用，可按类型过滤）
export function listStorageOptions(storageType) {
  return request({ url: '/storage/configs/options', method: 'get', params: { storageType } })
}

// 数据存储配置：新增
export function createStorageConfig(data) {
  return request({ url: '/storage/configs', method: 'post', data })
}

// 数据存储配置：编辑（密码留空沿用旧密码）
export function updateStorageConfig(configId, data) {
  return request({ url: `/storage/configs/${configId}`, method: 'put', data })
}

// 数据存储配置：删除（软删）
export function removeStorageConfig(configId) {
  return request({ url: `/storage/configs/${configId}`, method: 'delete' })
}

// 数据存储配置：测试连接
export function testStorageConnection(data) {
  return request({ url: '/storage/configs/test-connection', method: 'post', data })
}
