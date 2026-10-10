import request from '@/utils/request';

// 查询可查看的服务端日志日期列表
export function listServerLogDates() {
  return request({
    url: '/monitor/server-log/dates',
    method: 'get',
  });
}

// 查询指定日期的日志文件清单
export function listServerLogFiles(date) {
  return request({
    url: '/monitor/server-log/files',
    method: 'get',
    params: { date },
  });
}

// 分页读取日志（第 1 页为文件开头）
export function getServerLogPage(query) {
  return request({
    url: '/monitor/server-log/page',
    method: 'get',
    params: query,
  });
}

// 读取日志末尾若干行（默认视图），返回续读偏移
export function getServerLogTail(query) {
  return request({
    url: '/monitor/server-log/tail',
    method: 'get',
    params: query,
  });
}

// 实时增量读取：从上次字节偏移取新增完整行
export function getServerLogIncrement(query) {
  return request({
    url: '/monitor/server-log/increment',
    method: 'get',
    params: query,
  });
}

// 关键字搜索（rg 加速）
export function searchServerLogs(data) {
  return request({
    url: '/monitor/server-log/search',
    method: 'post',
    data,
  });
}

// 读取单行及上下文（搜索跳转、超大行展开）
export function getServerLogLine(query) {
  return request({
    url: '/monitor/server-log/line',
    method: 'get',
    params: query,
  });
}

// 获取指定行号字节偏移（分页视图切换实时 tail）
export function getServerLogOffsetByLine(query) {
  return request({
    url: '/monitor/server-log/offset-by-line',
    method: 'get',
    params: query,
  });
}
