import request from '@/utils/request';

// 查询有上传日志的用户清单
export function listAppLogUsers() {
  return request({
    url: '/monitor/app-log/users',
    method: 'get',
  });
}

// 查询指定用户的历次上传清单
export function listAppLogUploads(userId) {
  return request({
    url: '/monitor/app-log/uploads',
    method: 'get',
    params: { userId },
  });
}

// 读取指定上传日志内容（尾部）
export function getAppLogContent(query) {
  return request({
    url: '/monitor/app-log/content',
    method: 'get',
    params: query,
  });
}
