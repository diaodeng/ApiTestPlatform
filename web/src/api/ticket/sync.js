import request from '@/utils/request';

function sanitizeQueryParams(query) {
  return Object.fromEntries(
    Object.entries(query || {}).filter(
      ([, value]) => value !== undefined && value !== null && value !== ''
    )
  );
}

// 鏌ヨ宸ュ崟鍚屾鑷姩鍖栭厤缃?
export function getTicketSyncAutomationConfig() {
  return request({
    url: '/ticket/sync/automation',
    method: 'get',
  });
}

// 淇濆瓨宸ュ崟鍚屾鑷姩鍖栭厤缃?
export function saveTicketSyncAutomationConfig(data) {
  return request({
    url: '/ticket/sync/automation',
    method: 'put',
    data,
  });
}

// 预览主动拉取多维表格字段
export function previewTicketSyncBitablePullFields(data) {
  return request({
    url: '/ticket/sync/automation/bitable-pull/fields-preview',
    method: 'post',
    data,
  });
}

// 查询同步通知推送配置选项
export function listTicketSyncNotifyPushOptions() {
  return request({
    url: '/ticket/sync/notify/push-options',
    method: 'get',
  });
}

// 预览按人催办统计
export function previewTicketSyncPersonReminder(data) {
  return request({
    url: '/ticket/sync/notify/person/preview',
    method: 'post',
    data,
  });
}

// 执行按人催办通知
export function runTicketSyncPersonReminder(data) {
  return request({
    url: '/ticket/sync/notify/person/run',
    method: 'post',
    data,
  });
}

// 执行工单汇总统计通知
export function runTicketSyncSummaryReport(data) {
  return request({
    url: '/ticket/sync/notify/summary/run',
    method: 'post',
    data,
  });
}

// 按工单号手动发送群消息
export function sendTicketSyncGroupPushByTicket(data) {
  return request({
    url: '/ticket/sync/notify/group/send-by-ticket',
    method: 'post',
    data,
  });
}

// 批量重跑工单自动分类
export function batchReclassifyTicketSync(data) {
  return request({
    url: '/ticket/sync/auto-category/reclassify',
    method: 'post',
    data,
  });
}

// 获取自动分类统计（未归类数量）
export function getTicketSyncAutoCategoryStats() {
  return request({
    url: '/ticket/sync/auto-category/stats',
    method: 'get',
  });
}


// 群成员本地缓存模糊搜索（@ 人下拉数据源）
// query 可含 ticketId：服务端按该工单最新锚点群为每个成员附加 inAnchorChat 标识（不在本群提示）
export function searchTicketGroupMembers(query) {
  return request({
    url: '/ticket/sync/group-members/search',
    method: 'get',
    params: sanitizeQueryParams(query),
  });
}

// 查询群成员缓存状态
export function getTicketGroupMembersStatus() {
  return request({
    url: '/ticket/sync/group-members/status',
    method: 'get',
  });
}

// 手动触发群成员同步（chatIds 留空读配置）
export function refreshTicketGroupMembers(data) {
  return request({
    url: '/ticket/sync/group-members/refresh',
    method: 'post',
    data,
  });
}

// 工单群手动发消息（自由文本 + @ 人）
export function sendTicketGroupMessage(data) {
  return request({
    url: '/ticket/sync/group-members/send-message',
    method: 'post',
    data,
  });
}
