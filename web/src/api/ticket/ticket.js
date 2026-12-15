import request from '@/utils/request';
import { getToken } from '@/utils/auth';
import { tansParams } from '@/utils/ruoyi';
import i18n from '@/language/i18n';

// 纯 .js 模块取当前语言文案的全局实例句柄
const gt = (key, params) => i18n.global.t(key, params);

function sanitizeQueryParams(query) {
  return Object.fromEntries(
    Object.entries(query || {}).filter(
      ([, value]) => value !== undefined && value !== null && value !== ''
    )
  );
}

// 查询工单列表
export function listTicket(query) {
  return request({
    url: '/ticket/list',
    method: 'get',
    params: query,
  });
}

// 下载工单导入模板
export function downloadTicketImportTemplate() {
  return request({
    url: '/ticket/import/template',
    method: 'get',
    responseType: 'blob',
  });
}

// 导入工单Excel
export function importTicketExcel(data) {
  return request({
    url: '/ticket/import',
    method: 'post',
    data,
    headers: {
      'Content-Type': 'multipart/form-data',
      repeatSubmit: false,
    },
  });
}

// 导出工单列表
export function exportTickets(data) {
  return request({
    url: '/ticket/export',
    method: 'post',
    data,
    responseType: 'blob',
  });
}

// 导出问题实例关联工单
export function exportIssueTickets(data) {
  return request({
    url: '/ticket/issues/export-tickets',
    method: 'post',
    data,
    responseType: 'blob',
  });
}

// 自然语言搜索工单
export function searchTicketNaturalLanguage(query) {
  return request({
    url: '/ticket/search/natural-language',
    method: 'get',
    params: query,
  });
}

// 查询相似工单检索配置
export function getTicketSimilarityConfig() {
  return request({
    url: '/ticket/similarity/config',
    method: 'get',
  });
}

// 保存相似工单检索配置
export function saveTicketSimilarityConfig(data) {
  return request({
    url: '/ticket/similarity/config',
    method: 'put',
    data,
  });
}

// 查询工单AI分析拆分配置
export function getTicketAiSliceConfig() {
  return request({
    url: '/ticket/ai/analysis/slice-config',
    method: 'get',
  });
}

// 保存工单AI分析拆分配置
export function saveTicketAiSliceConfig(data) {
  return request({
    url: '/ticket/ai/analysis/slice-config',
    method: 'put',
    data,
  });
}

// 查询 Qdrant Collection 列表
export function listTicketSimilarityQdrantCollections(data) {
  return request({
    url: '/ticket/similarity/qdrant/collections',
    method: 'post',
    data,
  });
}

// 重建相似工单向量
export function rebuildTicketSimilarity(data) {
  return request({
    url: '/ticket/similarity/rebuild',
    method: 'post',
    data,
  });
}

// 查询工单轻量详情
export function getTicketSummary(ticketId) {
  return request({
    url: `/ticket/${ticketId}/summary`,
    method: 'get',
  });
}

// 查询工单相似工单
export function getTicketSimilarTickets(ticketId, params = {}) {
  return request({
    url: `/ticket/${ticketId}/similar-tickets`,
    method: 'get',
    params: sanitizeQueryParams(params),
  });
}

// 更新相似处理案例状态
export function updateTicketSimilarityCaseStatus(ticketId, data) {
  return request({
    url: `/ticket/${ticketId}/similarity-case/status`,
    method: 'post',
    data,
  });
}

// 生成建议回复草稿（基于已验证案例，AI 生成后人工审核插入回复编辑器）
export function generateTicketSuggestedReply(ticketId) {
  return request({
    url: `/ticket/${ticketId}/suggested-reply`,
    method: 'post',
  });
}

// 查询工单编辑回填数据（轻量：仅编辑表单字段，主键为字符串，不含消息/快照/相似工单）
export function getTicketEditDetail(ticketId) {
  return request({
    url: `/ticket/${ticketId}/edit-detail`,
    method: 'get',
  });
}


// 查询工单分页协同消息（params: limit/messageTypes/beforeId，类型过滤与游标为纯增量参数）
export function getTicketMessagesPage(ticketId, params = {}) {
  return request({
    url: `/ticket/${ticketId}/messages/page`,
    method: 'get',
    params: sanitizeQueryParams(params),
  });
}

// 查询工单分页快照
export function getTicketSnapshotsPage(ticketId, params = {}) {
  return request({
    url: `/ticket/${ticketId}/snapshots/page`,
    method: 'get',
    params: sanitizeQueryParams(params),
  });
}
// 查询问题实例列表
export function listTicketIssues(query) {
  return request({
    url: '/ticket/issues/list',
    method: 'get',
    params: query,
  });
}

// 查询问题实例可绑定的工单号/标题选项
export function searchTicketIssueTicketOptions(query) {
  return request({
    url: '/ticket/issues/ticket-options',
    method: 'get',
    params: query,
  });
}

// 按工单号绑定工单到问题实例
export function bindTicketIssueByNo(issueId, data) {
  return request({
    url: `/ticket/issues/${issueId}/tickets/bind`,
    method: 'post',
    data,
  });
}

// 批量绑定工单到问题实例
export function batchBindTicketIssues(data) {
  return request({
    url: '/ticket/issues/bind-batch',
    method: 'post',
    data,
  });
}

// 查询问题实例详情
export function getTicketIssue(issueId) {
  return request({
    url: `/ticket/issues/${issueId}`,
    method: 'get',
  });
}

// 新增问题实例
export function addTicketIssue(data) {
  return request({
    url: '/ticket/issues',
    method: 'post',
    data,
  });
}

// 修改问题实例
export function updateTicketIssue(data) {
  return request({
    url: '/ticket/issues',
    method: 'put',
    data,
  });
}

// 删除问题实例（软删除，自动解除已绑定工单的归因）
export function deleteTicketIssue(issueId) {
  return request({
    url: `/ticket/issues/${issueId}`,
    method: 'delete',
  });
}

// 绑定工单到已有问题实例
export function bindTicketIssue(ticketId, data) {
  return request({
    url: `/ticket/${ticketId}/issue/bind`,
    method: 'post',
    data,
  });
}

// 新建问题实例并绑定当前工单
export function createAndBindTicketIssue(ticketId, data) {
  return request({
    url: `/ticket/${ticketId}/issue/create-and-bind`,
    method: 'post',
    data,
  });
}

// 从相似工单确认归入同一问题
export function bindTicketIssueFromSimilar(ticketId, data) {
  return request({
    url: `/ticket/${ticketId}/issue/bind-from-similar`,
    method: 'post',
    data,
  });
}

// 解除工单问题归因
export function unbindTicketIssue(ticketId) {
  return request({
    url: `/ticket/${ticketId}/issue/unbind`,
    method: 'post',
  });
}

// 新增工单补充关系
export function addTicketRelation(data) {
  return request({
    url: '/ticket/relations',
    method: 'post',
    data,
  });
}

// 确认工单补充关系
export function confirmTicketRelation(relationId) {
  return request({
    url: `/ticket/relations/${relationId}/confirm`,
    method: 'put',
  });
}

// 删除工单补充关系
export function delTicketRelation(relationId) {
  return request({
    url: `/ticket/relations/${relationId}`,
    method: 'delete',
  });
}

// 查询日志拉取存储配置
export function getTicketLogPullStorageConfig() {
  return request({
    url: '/ticket/log-pull/storage-config',
    method: 'get',
  });
}

// 保存日志拉取存储配置
export function saveTicketLogPullStorageConfig(data) {
  return request({
    url: '/ticket/log-pull/storage-config',
    method: 'put',
    data,
  });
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

// 预览 SN 回写目标多维表格字段（含飞书字段类型与写入类型建议；sectionKey 区分回写段/模块回填段）
export function previewTicketSyncSnowWritebackFields(data) {
  return request({
    url: '/ticket/sync/automation/snow-writeback/fields-preview',
    method: 'post',
    data,
  });
}

// 获取 SN 回写内部工单字段选项（全量 ORM 列反射 + SN 扩展键，按语义分组）
export function getTicketSyncSnowWritebackTicketFields() {
  return request({
    url: '/ticket/sync/automation/snow-writeback/ticket-fields',
    method: 'get',
  });
}

// 按指定工单手动执行同步自动化
export function runTicketManualAutomation(data) {
  return request({
    url: '/ticket/sync/automation/manual-run',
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

// 手动执行工单版本登记对账通知（dryRun=true 时只对比不发送）
export function runTicketSyncVersionRegistrationCheck(data) {
  return request({
    url: '/ticket/sync/notify/version-registration-check/run',
    method: 'post',
    data,
  });
}

// 查询自定义工单统计支持的字段和时间口径
export function getTicketCustomStatisticsDefinitions() {
  return request({
    url: '/ticket/sync/custom-statistics/definitions',
    method: 'get',
  });
}

// 手动执行当前系统工单自定义统计
export function runTicketCustomStatistics(data) {
  return request({
    url: '/ticket/sync/custom-statistics/run',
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

// 查询工单分类统计枚举选项
export function getTicketStatClassificationOptions() {
  return request({
    url: '/ticket/stat-classification/options',
    method: 'get',
  });
}

// 新增工单
export function addTicket(data) {
  return request({
    url: '/ticket',
    method: 'post',
    data,
  });
}

// 修改工单
export function updateTicket(data) {
  return request({
    url: '/ticket',
    method: 'put',
    data,
  });
}

// 删除工单
export function delTicket(ticketId) {
  return request({
    url: `/ticket/${ticketId}`,
    method: 'delete',
  });
}

// 指派工单
export function assignTicket(ticketId, data) {
  return request({
    url: `/ticket/${ticketId}/assign`,
    method: 'post',
    data,
  });
}

// 流转工单状态
export function changeTicketStatus(ticketId, data) {
  return request({
    url: `/ticket/${ticketId}/status`,
    method: 'post',
    data,
  });
}

// 批量维护工单版本治理字段
export function batchUpdateTicketRelease(data) {
  return request({
    url: '/ticket/release/batch',
    method: 'post',
    data,
  });
}

// 查询工单版本统计
export function getTicketVersionStatistics(query) {
  return request({
    url: '/ticket/release/statistics',
    method: 'get',
    params: sanitizeQueryParams(query),
  });
}

// 手动翻译工单描述
export function translateTicketDescription(ticketId) {
  return request({
    url: `/ticket/${ticketId}/translate-description`,
    method: 'post',
  });
}

// 新增工单评论
export function addTicketComment(ticketId, data) {
  return request({
    url: `/ticket/${ticketId}/comments`,
    method: 'post',
    data,
  });
}

// 查询工单评论列表
export function getTicketComments(ticketId) {
  return request({
    url: `/ticket/${ticketId}/comments`,
    method: 'get',
  });
}

// 查询工单附件元信息列表（多维表格附件字段，含 fileToken/name/size/type）
export function getTicketAttachments(ticketId) {
  return request({
    url: `/ticket/${ticketId}/attachments`,
    method: 'get',
  });
}

// 上传评论图片（即时转传飞书换 image_key，评论输入区选择/粘贴/拖拽共用）
export function uploadTicketCommentImage(file) {
  const formData = new FormData();
  formData.append('file', file);
  return request({
    url: '/ticket/comments/image',
    method: 'post',
    data: formData,
    headers: { 'Content-Type': 'multipart/form-data' },
  });
}

// 上传评论文件（任意类型即时转传飞书换 file_key，单文件 ≤30MB；类型/大小前端预校验通过后再调，避免无效文件白白传飞书）
export function uploadTicketCommentFile(file) {
  const formData = new FormData();
  formData.append('file', file);
  return request({
    url: '/ticket/comments/file',
    method: 'post',
    data: formData,
    headers: { 'Content-Type': 'multipart/form-data' },
  });
}

// 构建媒体直链公共参数：去 BASE_API 尾部斜杠 + 拼当前登录 token。
// 浏览器原生请求（<img src>、<a download>、el-image 预览）不会携带 Authorization 请求头，
// 后端鉴权在无请求头时回退读 query 参数 authorization（同一套 JWT 校验链）。
// path 可能已带 query（如 ?mediaIndex=0），此时用 & 追加避免出现双 ? 导致后端解析不到 token。
function buildMediaUrl(path) {
  const baseURL = String(
    window.__APP_CONFIG__?.BASE_API || import.meta.env.VITE_APP_BASE_API || ''
  ).replace(/\/+$/, '');
  const token = getToken();
  if (!token) return `${baseURL}${path}`;
  const separator = path.includes('?') ? '&' : '?';
  return `${baseURL}${path}${separator}authorization=${encodeURIComponent(token)}`;
}

// 构建附件临时下载链接地址（由后端 302 跳转到飞书临时链接，可直接用于 <img> 或下载）
// 注意：BASE_API 生产配置尾部带 /，必须先去掉，避免 //ticket 双斜杠 404（与日志流式接口同理）
export function buildTicketAttachmentUrl(ticketId, fileToken) {
  return buildMediaUrl(`/ticket/${ticketId}/attachments/${fileToken}/url`);
}

// 构建 SG（OTRS）拉取附件查看地址：mediaKey 形态后端流式代理回源字节、url 形态后端 302 直链
export function buildTicketSgAttachmentUrl(ticketId, index) {
  return buildMediaUrl(`/ticket/${ticketId}/sg-attachments/${index}`);
}

// 构建评论媒体（群消息图片/文件）直链地址；mediaIndex 用于 post 富文本多内嵌媒体选择
export function buildTicketCommentMediaUrl(commentId, mediaIndex) {
  const path = mediaIndex !== undefined
    ? `/ticket/comments/${commentId}/media/url?mediaIndex=${mediaIndex}`
    : `/ticket/comments/${commentId}/media/url`;
  return buildMediaUrl(path);
}

// 手动执行多维表格记录评论拉取
export function runBitableRecordCommentPull() {
  return request({
    url: '/ticket/sync/automation/bitable-record-comments/run',
    method: 'post',
  });
}

// 查询工单协同消息
export function getTicketMessages(ticketId) {
  return request({
    url: `/ticket/${ticketId}/messages`,
    method: 'get',
  });
}

// 新增工单协同消息
export function addTicketMessage(ticketId, data) {
  return request({
    url: `/ticket/${ticketId}/messages`,
    method: 'post',
    data,
  });
}

// 新增工单 ACR 快照
export function addTicketSnapshot(ticketId, data) {
  return request({
    url: `/ticket/${ticketId}/snapshots`,
    method: 'post',
    data,
  });
}

// 自动生成工单知识库案例
export function extractTicketKnowledge(ticketId) {
  return request({
    url: `/ticket/${ticketId}/knowledge/extract`,
    method: 'post',
  });
}

// 新增工单事件
export function addTicketEvent(ticketId, data) {
  return request({
    url: `/ticket/${ticketId}/events`,
    method: 'post',
    data,
  });
}

// 查询工单时间线
export function getTicketTimeline(ticketId) {
  return request({
    url: `/ticket/${ticketId}/timeline`,
    method: 'get',
  });
}

// 查询工单日志拉取记录
export function listTicketLogPulls(ticketId, query) {
  query['ticketId'] = ticketId;
  return request({
    url: `/ticket/log-pulls-by-ticket`,
    method: 'get',
    params: sanitizeQueryParams(query),
  });
}

// 查询日志拉取管理记录
export function listTicketLogPullRecords(query) {
  return request({
    url: '/ticket/log-pulls',
    method: 'get',
    params: sanitizeQueryParams(query),
  });
}

// 查询日志拉取商家/门店联动选项
export function getTicketLogPullVendorStoreOptions(venderNo, environment) {
  const params = {};
  if (venderNo) params.vender_no = venderNo;
  if (environment) params.environment = environment;
  return request({
    url: '/ticket/log-pull/vendor-store-options',
    method: 'get',
    params: Object.keys(params).length ? params : undefined,
  });
}

// 根据环境分组和商家编号解析匹配的子环境列表
export function resolveLogPullEnvItem(groupKey, venderNo) {
  return request({
    url: '/ticket/log-pull/resolve-env-item',
    method: 'get',
    params: { group_key: groupKey, vender_no: venderNo },
  });
}

// 下载门店配置导入模板
export function downloadTicketLogPullStoreConfigTemplate() {
  return request({
    url: '/ticket/log-pull/store-config/template',
    method: 'get',
    responseType: 'blob',
  });
}

// 查询门店配置列表
export function listTicketLogPullStoreConfigs(query) {
  return request({
    url: '/ticket/log-pull/store-configs',
    method: 'get',
    params: sanitizeQueryParams(query),
  });
}

// 导入门店配置
export function importTicketLogPullStoreConfigs(data) {
  return request({
    url: '/ticket/log-pull/store-configs/import',
    method: 'post',
    data,
    headers: {
      'Content-Type': 'multipart/form-data',
      repeatSubmit: false,
    },
  });
}

// 手动触发门店大数据同步（从 Unidata 拉取门店维表合并进本地配置）
export function syncStoreConfigsFromUnidata() {
  return request({
    url: '/ticket/log-pull/store-configs/sync-from-unidata',
    method: 'post',
    headers: {
      repeatSubmit: false,
    },
  });
}

// 读取门店大数据同步配置（可视化配置页回显）
export function getStoreSyncConfig() {
  return request({ url: '/ticket/log-pull/store-sync-config', method: 'get' });
}

// 保存门店大数据同步配置（覆盖式）
export function saveStoreSyncConfig(data) {
  return request({
    url: '/ticket/log-pull/store-sync-config',
    method: 'put',
    data,
    headers: { repeatSubmit: false },
  });
}

// 门店同步配置"测试查询"：执行 SQL LIMIT 5 返回样本列名与行
export function previewStoreSyncConfig(data) {
  return request({
    url: '/ticket/log-pull/store-sync-config/preview',
    method: 'post',
    data,
    headers: { repeatSubmit: false },
  });
}

// 查询项目商家映射列表
export function listTicketLogPullProjectVendorMaps(query) {
  return request({
    url: '/ticket/log-pull/project-vendor-maps',
    method: 'get',
    params: sanitizeQueryParams(query),
  });
}

// 查询项目商家映射选项
export function listTicketLogPullProjectVendorMapOptions() {
  return request({
    url: '/ticket/log-pull/project-vendor-maps/options',
    method: 'get',
  });
}

// 根据项目ID查询项目商家映射
export function getTicketLogPullProjectVendorMap(projectId) {
  return request({
    url: `/ticket/log-pull/project-vendor-maps/${projectId}`,
    method: 'get',
  });
}

// 保存项目商家映射
export function saveTicketLogPullProjectVendorMap(data) {
  return request({
    url: '/ticket/log-pull/project-vendor-maps',
    method: 'post',
    data,
  });
}

// 新增工单日志拉取任务
export function addTicketLogPull(ticketId, data) {
  return request({
    url: `/ticket/${ticketId}/log-pulls`,
    method: 'post',
    data,
  });
}

// 新增日志拉取管理记录
export function createTicketLogPullRecord(data) {
  return request({
    url: '/ticket/log-pulls',
    method: 'post',
    data,
  });
}

// 下载日志拉取压缩包
export function downloadTicketLogPull(recordId, source) {
  return request({
    url: `/ticket/log-pulls/${recordId}/download`,
    method: 'get',
    params: source ? { source } : undefined,
    responseType: 'blob',
  });
}

// 重新拉取日志任务
export function retryTicketLogPull(recordId) {
  return request({
    url: `/ticket/log-pulls/${recordId}/retry`,
    method: 'post',
  });
}

// 删除日志拉取记录
export function delTicketLogPull(recordId) {
  return request({
    url: `/ticket/log-pulls/${recordId}`,
    method: 'delete',
  });
}

export function stopTicketLogPull(recordId) {
  return request({
    url: `/ticket/log-pulls/${recordId}/stop`,
    method: 'post',
  });
}

// 重新下载日志压缩包
export function redownloadTicketLogPull(recordId) {
  return request({
    url: `/ticket/log-pulls/${recordId}/redownload`,
    method: 'post',
  });
}

// 查询工单AI仓库映射
export function listTicketAiRepoMappings(query) {
  return request({
    url: '/ticket/ai/repo-mappings',
    method: 'get',
    params: query,
  });
}

// 新增工单AI仓库映射
export function addTicketAiRepoMapping(data) {
  return request({
    url: '/ticket/ai/repo-mappings',
    method: 'post',
    data,
  });
}

// 修改工单AI仓库映射
export function updateTicketAiRepoMapping(data) {
  return request({
    url: '/ticket/ai/repo-mappings',
    method: 'put',
    data,
  });
}

// 删除工单AI仓库映射
export function delTicketAiRepoMapping(mappingId) {
  return request({
    url: `/ticket/ai/repo-mappings/${mappingId}`,
    method: 'delete',
  });
}

// 查询工单AI分析任务
export function listTicketAiAnalysisTasks(ticketId, query) {
  return request({
    url: `/ticket/${ticketId}/ai-analysis/tasks`,
    method: 'get',
    params: query,
  });
}

// 提交工单AI分析任务
export function addTicketAiAnalysis(ticketId, data) {
  return request({
    url: `/ticket/${ticketId}/ai-analysis`,
    method: 'post',
    data,
    showErrorMessage: false,
  });
}

// 重试工单AI分析任务
export function retryTicketAiAnalysis(ticketId, taskId) {
  return request({
    url: `/ticket/${ticketId}/ai-analysis/tasks/${taskId}/retry`,
    method: 'post',
    showErrorMessage: false,
  });
}

// 取消工单AI分析任务（协作式：服务端置取消态并通知Agent停止Worker）
export function cancelTicketAiAnalysis(ticketId, taskId) {
  return request({
    url: `/ticket/${ticketId}/ai-analysis/tasks/${taskId}/cancel`,
    method: 'post',
    showErrorMessage: false,
  });
}

// 手动补发AI分析结果回帖到工单群话题（分析已完成但结果未回帖的任务）
export function resendTicketAiResultReply(ticketId, taskId) {
  return request({
    url: `/ticket/${ticketId}/ai-analysis/tasks/${taskId}/reply-resend`,
    method: 'post',
    showErrorMessage: false,
  });
}

// 查询日志拉取文本内容
export function getTicketLogPullContent(recordId, query) {
  return request({
    url: `/ticket/log-pulls/${recordId}/content`,
    method: 'get',
    params: query,
  });
}

// 流式查询日志拉取文本内容，按 NDJSON 事件逐块回调
export async function streamTicketLogPullContent(recordId, query, handlers = {}) {
  // 手写 fetch 不会像 axios 一样归一化斜杠，必须先去掉 base 尾部的 /，避免 //ticket 双斜杠 404
  const baseURL = String(
    window.__APP_CONFIG__?.BASE_API || import.meta.env.VITE_APP_BASE_API || ''
  ).replace(/\/+$/, '');
  const queryText = tansParams(sanitizeQueryParams(query || {})).replace(/&$/, '');
  const url = `${baseURL}/ticket/log-pulls/${recordId}/content/stream${queryText ? `?${queryText}` : ''}`;
  const headers = {};
  if (getToken()) {
    headers.Authorization = `Bearer ${getToken()}`;
  }
  const response = await fetch(url, { method: 'GET', headers });
  if (!response.ok || !response.body) {
    throw new Error(`${gt('ticketPages.api.streamReadFailed')}: ${response.status}`);
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';
  const handleLine = rawLine => {
    const line = String(rawLine || '').trim();
    if (!line) return;
    const event = JSON.parse(line);
    const data = event.data || {};
    if (event.type === 'meta') {
      handlers.onMeta?.(data);
    } else if (event.type === 'chunk') {
      handlers.onChunk?.(data.text || '');
    } else if (event.type === 'done') {
      handlers.onDone?.(data);
    } else if (event.type === 'error') {
      throw new Error(data.message || gt('ticketPages.api.streamReadFailed'));
    }
  };
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split('\n');
    buffer = lines.pop() || '';
    lines.forEach(handleLine);
  }
  buffer += decoder.decode();
  if (buffer.trim()) {
    handleLine(buffer);
  }
}

// 流式提取工单日志内存分析数据，按 NDJSON 事件回调解析进度与结果
export async function streamTicketLogMemoryMetrics(query, handlers = {}) {
  // 手写 fetch 不会像 axios 一样归一化斜杠，必须先去掉 base 尾部的 /，避免 //ticket 双斜杠 404
  const baseURL = String(
    window.__APP_CONFIG__?.BASE_API || import.meta.env.VITE_APP_BASE_API || ''
  ).replace(/\/+$/, '');
  const queryText = tansParams(sanitizeQueryParams(query || {})).replace(/&$/, '');
  const url = `${baseURL}/ticket/logs/memory-metrics/stream${queryText ? `?${queryText}` : ''}`;
  const headers = {};
  if (getToken()) {
    headers.Authorization = `Bearer ${getToken()}`;
  }
  const response = await fetch(url, { method: 'GET', headers, signal: handlers.signal });
  if (!response.ok || !response.body) {
    // 携带状态码，便于调用方针对 404（旧后端无流式接口）做降级处理
    const error = new Error(`${gt('ticketPages.api.memoryMetricsStreamReadFailed')}: ${response.status}`);
    error.status = response.status;
    throw error;
  }
  const reader = response.body.getReader();
  const decoder = new TextDecoder('utf-8');
  let buffer = '';
  const handleLine = rawLine => {
    const line = String(rawLine || '').trim();
    if (!line) return;
    const event = JSON.parse(line);
    if (event.type === 'start') {
      handlers.onStart?.(event);
    } else if (event.type === 'progress') {
      handlers.onProgress?.(event);
    } else if (event.type === 'result') {
      handlers.onResult?.(event.data || null);
    } else if (event.type === 'error') {
      throw new Error(event.message || gt('ticketPages.api.memoryMetricsFailed'));
    }
  };
  while (true) {
    const { value, done } = await reader.read();
    if (done) break;
    buffer += decoder.decode(value, { stream: true });
    const lines = buffer.split('\n');
    buffer = lines.pop() || '';
    lines.forEach(handleLine);
  }
  buffer += decoder.decode();
  if (buffer.trim()) {
    handleLine(buffer);
  }
}

// 准备工单日志查看目录
export function prepareTicketLogs(ticketId, recordId) {
  return request({
    url: '/ticket/logs/prepare',
    method: 'post',
    data: { ticketId, recordId },
  });
}

// 查询工单日志准备阶段的远程下载进度
export function getTicketLogPrepareProgress(ticketId, recordId) {
  return request({
    url: '/ticket/logs/prepare-progress',
    method: 'get',
    params: { ticket_id: ticketId, record_id: recordId },
    showErrorMessage: false,
  });
}

// 查询工单日志文件列表
export function listTicketLogFiles(ticketId, recordId) {
  return request({
    url: '/ticket/logs/files',
    method: 'get',
    // GET 查询参数需要使用后端显式声明的 snake_case 字段名。
    params: { ticket_id: ticketId, record_id: recordId },
  });
}

// 搜索工单日志关键字
export function searchTicketLogs(data) {
  return request({
    url: '/ticket/logs/search',
    method: 'post',
    data,
  });
}

// 查询工单日志上下文
export function getTicketLogContext(query) {
  const params = { ...(query || {}) };
  // 上下文接口的 ticket_id 不是 Pydantic body，前端这里统一做一次兼容转换。
  if (params.ticketId !== undefined && params.ticket_id === undefined) {
    params.ticket_id = params.ticketId;
    delete params.ticketId;
  }
  return request({
    url: '/ticket/logs/context',
    method: 'get',
    params,
  });
}

// 提取工单日志异常摘要
export function getTicketLogErrors(data) {
  return request({
    url: '/ticket/logs/errors',
    method: 'post',
    data,
  });
}

// 获取工单日志单行完整原始内容（纯文本，不做截断，用于前端展开超大行）
export function getTicketLogLineContent(query) {
  return request({
    url: '/ticket/logs/line-content',
    method: 'get',
    params: query,
    responseType: 'text',
  });
}

// 提取工单日志进程资源监控数据（内存/CPU/线程分析图表）
export function getTicketLogMemoryMetrics(data) {
  return request({
    url: '/ticket/logs/memory-metrics',
    method: 'post',
    data,
  });
}

// 保存工单RCA
export function saveTicketRca(ticketId, data) {
  return request({
    url: `/ticket/${ticketId}/rca`,
    method: 'put',
    data,
  });
}

// 查询工作流配置
export function getTicketWorkflow() {
  return request({
    url: '/ticket/workflow/config',
    method: 'get',
  });
}

// 保存工作流状态节点
export function saveWorkflowStatus(data) {
  return request({
    url: '/ticket/workflow/status',
    method: 'post',
    data,
  });
}

// 删除工作流状态节点
export function delWorkflowStatus(statusId) {
  return request({
    url: `/ticket/workflow/status/${statusId}`,
    method: 'delete',
  });
}

// 保存工作流流转规则
export function saveWorkflowTransition(data) {
  return request({
    url: '/ticket/workflow/transition',
    method: 'post',
    data,
  });
}

// 删除工作流流转规则
export function delWorkflowTransition(transitionId) {
  return request({
    url: `/ticket/workflow/transition/${transitionId}`,
    method: 'delete',
  });
}

// 查询工单指派用户选项
export function listTicketUserOptions(query) {
  return request({
    url: '/ticket/users/options',
    method: 'get',
    params: query,
  });
}

// 查询工单项目选项
export function listTicketProjectOptions() {
  return request({
    url: '/ticket/projects/options',
    method: 'get',
  });
}

// 查询工单模块选项
export function listTicketModuleOptions(query) {
  return request({
    url: '/ticket/modules/options',
    method: 'get',
    params: query,
  });
}

// 查询工单统计默认时间口径（统计页初始化用）
export function getTicketStatisticsTimeConfig() {
  return request({
    url: '/ticket/statistics/time-config',
    method: 'get',
  });
}

// 保存工单统计默认时间口径（「时间口径」弹窗，需 ticket:statistics:timeConfig 权限）
export function saveTicketStatisticsTimeConfig(data) {
  return request({
    url: '/ticket/statistics/time-config',
    method: 'put',
    data,
  });
}

// 查询工单统计
export function getTicketStatistics(query) {
  return request({
    url: '/ticket/statistics/overview',
    method: 'get',
    params: query,
  });
}

// 查询工单趋势统计
export function getTicketStatisticsTrend(query) {
  return request({
    url: '/ticket/statistics/trend',
    method: 'get',
    params: query,
  });
}

// 获取可配置趋势指标定义，趋势数据仅在查询时按选择项请求。
export function getTicketStatisticMetricDefinitions() {
  return request({ url: '/ticket/statistics/metric-definitions', method: 'get' });
}

// 批量统计排除工单（管理员权限 ticket:statistics:exclude），ticketIds 必须以字符串传递避免 BIGINT 精度丢失
export function excludeTicketsFromStatistics(ticketIds, reason) {
  return request({
    url: '/ticket/statistics/exclude',
    method: 'post',
    data: { ticketIds, reason },
  });
}

// 批量恢复工单参与统计（管理员权限 ticket:statistics:exclude）
export function includeTicketsInStatistics(ticketIds, reason) {
  return request({
    url: '/ticket/statistics/include',
    method: 'post',
    data: { ticketIds, reason },
  });
}

// 分页查询被统计排除的工单列表
export function listStatisticsExcludedTickets(query) {
  return request({
    url: '/ticket/statistics/excluded',
    method: 'get',
    params: query,
  });
}

// 重算历史统计快照（管理员权限 ticket:statistics:exclude），mode: daily/business_week
export function rebuildTicketStatisticsSnapshots(data) {
  return request({
    url: '/ticket/statistics/snapshot/rebuild',
    method: 'post',
    data,
  });
}

// 查询知识库列表
export function listKnowledge(query) {
  return request({
    url: '/ticket/knowledge/list',
    method: 'get',
    params: query,
  });
}

// 查询知识库详情
export function getKnowledge(articleId) {
  return request({
    url: `/ticket/knowledge/${articleId}`,
    method: 'get',
  });
}

// 新增知识库
export function addKnowledge(data) {
  return request({
    url: '/ticket/knowledge',
    method: 'post',
    data,
  });
}

// 修改知识库
export function updateKnowledge(data) {
  return request({
    url: '/ticket/knowledge',
    method: 'put',
    data,
  });
}

// 删除知识库
export function delKnowledge(articleId) {
  return request({
    url: `/ticket/knowledge/${articleId}`,
    method: 'delete',
  });
}

// 获取工单当前一句话总结（状态总结），未生成时 data 为 null
export function getTicketStatusSummary(ticketId) {
  return request({
    url: `/ticket/${ticketId}/status-summary`,
    method: 'get',
  });
}

// 手动生成工单一句话总结（单条与批量统一入口；ticketId 以字符串传递避免 BIGINT 精度丢失）
// force=true 时强制覆盖（无视内容指纹全部重新生成），默认按指纹智能跳过内容未变化的工单
export function generateTicketStatusSummary(ticketIds, overrides = {}) {
  return request({
    url: '/ticket/status-summary/generate',
    method: 'post',
    data: {
      ticketIds,
      providerCode: overrides.providerCode || '',
      modelName: overrides.modelName || '',
      promptCode: overrides.promptCode || '',
      force: Boolean(overrides.force),
    },
  });
}

// 按当前列表筛选条件批量生成一句话总结（受理模式，后台逐张执行）
// force=true 时后台强制覆盖全部工单，默认按指纹智能跳过内容未变化的工单
export function generateTicketStatusSummaryByQuery(query, overrides = {}) {
  return request({
    url: '/ticket/status-summary/generate-by-query',
    method: 'post',
    data: {
      query,
      providerCode: overrides.providerCode || '',
      modelName: overrides.modelName || '',
      promptCode: overrides.promptCode || '',
      force: Boolean(overrides.force),
    },
  });
}
