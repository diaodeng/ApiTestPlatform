import request from '@/utils/request';

// 查询服务端异常告警配置（默认值 merge 后返回；appSecret 不回显，仅回显 appSecretConfigured）
export function getExceptionAlertConfig() {
  return request({
    url: '/monitor/exception-alert/config',
    method: 'get',
  });
}

// 保存服务端异常告警配置（appSecret 空值沿用原配置防误清空）
export function saveExceptionAlertConfig(config) {
  return request({
    url: '/monitor/exception-alert/config',
    method: 'put',
    data: config,
  });
}
