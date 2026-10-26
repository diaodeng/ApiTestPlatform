import request from '@/utils/request'

// 查询全局系统配置（各配置项返回当前生效值，含环境变量回退口径）
export function getGlobalConfig() {
  return request({
    url: '/system/globalConfig',
    method: 'get'
  })
}

// 保存全局系统配置（null 字段不修改；保存后刷新 sys_config 缓存热生效）
export function saveGlobalConfig(data) {
  return request({
    url: '/system/globalConfig',
    method: 'put',
    data: data
  })
}
