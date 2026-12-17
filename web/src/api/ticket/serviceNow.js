import request from '@/utils/request';

export function runManualServiceNowPull(data) {
  return request({
    url: '/ticket/sync/automation/service-now/run',
    method: 'post',
    data,
    timeout: 600000,
  });
}
