import request from '@/utils/request';

// 查询可查看日志的在线 Agent 清单
export function listLogAgents() {
  return request({
    url: '/qtr/agent-log/agents',
    method: 'get',
  });
}

// 查询指定 Agent 的日志文件清单
export function listAgentLogFiles(agentCode) {
  return request({
    url: `/qtr/agent-log/${encodeURIComponent(agentCode)}/files`,
    method: 'get',
  });
}

// 增量读取 Agent 日志（轮询实现准实时）
export function getAgentLogIncrement(agentCode, query) {
  return request({
    url: `/qtr/agent-log/${encodeURIComponent(agentCode)}/content`,
    method: 'get',
    params: query,
  });
}

// 分页读取 Agent 日志（浏览模式：真实行号，page 传 -1 表示最后一页）
export function getAgentLogPage(agentCode, query) {
  return request({
    url: `/qtr/agent-log/${encodeURIComponent(agentCode)}/page`,
    method: 'get',
    params: query,
  });
}

// Agent 日志关键字搜索（在 Agent 本机扫描）
export function searchAgentLogs(agentCode, data) {
  return request({
    url: `/qtr/agent-log/${encodeURIComponent(agentCode)}/search`,
    method: 'post',
    data,
  });
}
