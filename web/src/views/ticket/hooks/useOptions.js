/**
 * 工单选项加载 composable。
 *
 * 从 index.vue 提取所有选项加载和格式化函数（~30 个函数）。
 * 包括：项目/模块/版本/商家/Provider/Agent/Prompt/Push 选项加载，
 * 以及工单类型/状态/根因/解决方式等格式化辅助函数。
 */
import { ref } from 'vue';
import { listAiProviderOptions } from '@/api/system/aiprovider';
import { listAiPromptTemplateOptions } from '@/api/system/aiprompt';
import { allPushConfig as listAllPushConfig } from '@/api/hrm/push';
import i18n from '@/language/i18n';
import {
  getTicketLogPullVendorStoreOptions,
  listTicketLogPullProjectVendorMapOptions,
  getTicketStatClassificationOptions,
  listTicketProjectOptions,
  listTicketModuleOptions,
} from '@/api/ticket/ticket';
import { listTicketVersionOptions } from '@/api/ticket/version';
// 分类选项从 API 动态加载（loadStatClassificationOptions），不使用静态枚举

// 纯 .js 模块无法使用 useI18n 组合式 API，统一走 i18n 全局实例取当前语言文案
const gt = (key) => i18n.global.t(key);

export function useOptions() {
  // === 选项数据 refs ===
  const projectOptions = ref([]);
  const projectVendorMapOptions = ref([]);
  const formModuleOptions = ref([]);
  const formVersionOptions = ref([]);
  const queryModuleOptions = ref([]);
  const queryModuleCodeOptions = ref([]);
  // moduleId → projectId 映射（字符串键），供项目联动"减少项目时只剔除对应模块"使用
  const moduleProjectMap = ref(new Map());
  const issueTypeOptions = ref([]);
  const rootCauseTypeOptions = ref([]);
  const solutionTypeOptions = ref([]);
  const resolutionOptions = ref([]);
  const problemPatternOptions = ref([]);
  const providerOptions = ref([]);
  const analysisPromptOptions = ref([]);
  const vendorOptions = ref([]);
  const parameterExamples = ref([]);
  const environmentOptions = ref([]);
  const pushOptions = ref([]);
  const detailVersionOptions = ref([]);

  // === 商家/门店选项 ===
  function normalizeVendorOptions(rows = []) {
    return rows
      .map((item) => ({
        venderNo: String(item.venderNo || '').trim(),
        vendorName: String(item.vendorName || '').trim(),
        label: buildVendorOptionLabel(item),
      }))
      .filter((item) => item.venderNo && item.vendorName);
  }

  function buildVendorOptionLabel(vendor) {
    const venderNo = String(vendor.venderNo || '').trim();
    const name = String(vendor.vendorName || '').trim();
    return [venderNo, name].filter(Boolean).join(' - ');
  }

  function buildStoreOptionLabel(store) {
    const name = String(store.storeName || store.storeId || '').trim();
    const orgNo = String(store.storeCode || store.storeId || '').trim();
    const sapOrgNo = String(store.sapOrgNo || '').trim();
    return [name, orgNo ? `[${orgNo}]` : '', sapOrgNo ? `(${sapOrgNo})` : '']
      .filter(Boolean)
      .join(' ');
  }

  function loadVendorOptions() {
    return getTicketLogPullVendorStoreOptions().then((response) => {
      vendorOptions.value = normalizeVendorOptions(response.data?.vendors || []);
      environmentOptions.value = Array.isArray(response.data?.environments)
        ? response.data.environments
        : [];
      parameterExamples.value = Array.isArray(response.data?.parameterExamples)
        ? response.data.parameterExamples
        : [];
    });
  }

  function loadProjectVendorMapOptions() {
    return listTicketLogPullProjectVendorMapOptions().then((response) => {
      projectVendorMapOptions.value = Array.isArray(response.data) ? response.data : [];
    });
  }

  function getProjectVendorNo(projectId) {
    const resolvedProjectId = Number(projectId);
    if (!resolvedProjectId) return '';
    const mapping = projectVendorMapOptions.value.find(
      (item) => Number(item.projectId) === resolvedProjectId
    );
    return String(mapping?.venderNo || '').trim();
  }

  // === Provider / Agent / Prompt 选项 ===
  function loadProviderOptions() {
    // 工单 AI 分析场景不再固定 executor，后端会按分析执行器集合（codex/claude_code）过滤，
    // 使仅支持 claude_code 的 Provider 也能出现在候选列表中。
    return listAiProviderOptions({ usage: 'ticket_analysis_worker' }).then((response) => {
      providerOptions.value = response.data || [];
    });
  }

  function loadAnalysisPromptOptions() {
    return listAiPromptTemplateOptions({
      template_category: 'analysis,common',
      enabled_only: true,
    }).then((response) => {
      analysisPromptOptions.value = response.data || [];
    });
  }

  function getTicketAutomationLogPullConfig(ticketData = {}) {
    const extraData = ticketData.extraData || ticketData.extra_data || {};
    const automation = extraData.ticketAutomation || extraData.ticket_automation || {};
    return automation.logPullConfig || automation.log_pull_config || {};
  }

  function findAiProviderOption(providerCode) {
    const resolvedCode = String(providerCode || '').trim();
    if (!resolvedCode) return undefined;
    return providerOptions.value.find(
      (item) => String(item.providerCode || '').trim() === resolvedCode
    );
  }

  function resolveAiAnalysisProviderAgent(providerCode) {
    const provider = findAiProviderOption(providerCode);
    const providerAgentCode = String(provider?.preferredAgentCode || '').trim();
    return providerAgentCode || null;
  }

  /**
   * 解析工单 AI 分析场景下 Provider 的可选执行器列表。
   * 仅返回分析类执行器（codex/claude_code）且当前 Provider 已勾选支持的项。
   * @param {string} providerCode Provider 编码
   * @returns {string[]} 可选执行器编码列表
   */
  function resolveAiAnalysisExecutorOptions(providerCode) {
    const provider = findAiProviderOption(providerCode);
    const supported = Array.isArray(provider?.supportedExecutors) ? provider.supportedExecutors : [];
    const order = ['codex', 'claude_code'];
    return order.filter((executor) => supported.includes(executor));
  }

  /**
   * 解析工单 AI 分析场景下 Provider 的默认执行器。
   * 优先取 preferredExecutor，未配置时取支持列表首个分析执行器。
   * @param {string} providerCode Provider 编码
   * @returns {string|null} 默认执行器编码
   */
  function resolveAiAnalysisDefaultExecutor(providerCode) {
    const provider = findAiProviderOption(providerCode);
    const options = resolveAiAnalysisExecutorOptions(providerCode);
    if (!options.length) return null;
    const preferred = String(provider?.preferredExecutor || '').trim();
    return options.includes(preferred) ? preferred : options[0];
  }

  function resolveDefaultAiPromptTemplateCodesFromDetail(detail) {
    const contextCodes = detail?.latestAiAnalysis?.analysisContext?.selectedPromptTemplateCodes;
    if (Array.isArray(contextCodes) && contextCodes.length) return contextCodes;
    const config = getTicketAutomationLogPullConfig(detail || {});
    const rawCodes =
      config.promptTemplateCodes ||
      config.prompt_template_codes ||
      config.aiPromptTemplateCodes ||
      config.ai_prompt_template_codes;
    if (Array.isArray(rawCodes))
      return rawCodes.map((item) => String(item || '').trim()).filter(Boolean);
    if (typeof rawCodes === 'string')
      return rawCodes
        .split(',')
        .map((item) => item.trim())
        .filter(Boolean);
    return [];
  }

  // === 版本选项 ===
  function loadDetailVersionOptions(projectId) {
    if (!projectId) {
      detailVersionOptions.value = [];
      return Promise.resolve();
    }
    return listTicketVersionOptions(projectId, true).then((response) => {
      detailVersionOptions.value = (response.data || []).map((item) => {
        const status = String(item.lifecycleStatus || '').trim();
        const statusLabel = status === 'discovered' ? gt('ticketPages.options.version.discovered') : status === 'deprecated' ? gt('ticketPages.options.version.deprecated') : '';
        return {
          value: item.versionId,
          label: [item.versionName || item.versionKey, statusLabel ? `(${statusLabel})` : ''].filter(Boolean).join(' '),
          lifecycleStatus: status,
        };
      });
    });
  }

  // === Push 选项 ===
  function loadPushOptions() {
    return listAllPushConfig({ pageNum: 1, pageSize: 500 }).then((response) => {
      const rows = response.data || [];
      pushOptions.value = Array.isArray(rows) ? rows : [];
    });
  }

  // === 项目/模块选项 ===
  function loadProjectOptions() {
    return listTicketProjectOptions().then((response) => {
      projectOptions.value = response.data || [];
    });
  }

  function normalizeQueryList(value) {
    if (Array.isArray(value)) {
      return value.filter((item) => item !== undefined && item !== null && item !== '');
    }
    if (value === undefined || value === null || value === '') {
      return [];
    }
    return [value];
  }

  function buildModuleCodeOptions(moduleOptions = []) {
    const codeMap = new Map();
    (Array.isArray(moduleOptions) ? moduleOptions : []).forEach((item) => {
      const code = String(item?.moduleCode || '').trim();
      if (!code || codeMap.has(code)) {
        return;
      }
      codeMap.set(code, {
        value: code,
        label: code,
      });
    });
    return Array.from(codeMap.values());
  }

  /**
   * 列表筛选模块候选加载（带全量缓存与精细联动支持）。
   *
   * 模块候选收敛规则：
   * - 已选项目 → 只显示所选项目的模块（按项目排序，同项目模块相邻）；
   * - 未选项目但模块条件有值（默认筛选配置回填场景）→ 回退全量候选，
   *   避免把用户保存的默认筛选变成"看不到选项的孤儿值"；
   * - 未选项目且模块条件为空（纯手动操作）→ 空候选，引导先选项目。
   *
   * 模块Code 候选始终基于全量模块构建，不随项目选择收敛（模块Code 是跨项目
   * 字符串条件，与项目独立）。
   *
   * 同时维护 moduleId → projectId 映射（moduleProjectMap），供项目联动
   * "减少项目时只剔除对应项目的模块"使用；映射始终基于全量模块构建。
   * @param {Array} projectIds 当前选中的项目 ID 列表
   * @param {object} currentValues 当前已选模块条件 { moduleIds, moduleCodes }，用于空态判定
   * @returns {Promise<void>}
   */
  // 全量模块请求 Promise 缓存：缓存 Promise 而非结果，避免并发调用在响应到达前
  // 各自发起重复请求（初始化时联动 watch 与配置回填收尾会先后各调一次）
  let allQueryModulesPromise = null;
  function ensureAllQueryModules() {
    if (!allQueryModulesPromise) {
      allQueryModulesPromise = listTicketModuleOptions({}).then((response) => response.data || []);
    }
    return allQueryModulesPromise;
  }
  function loadQueryModuleOptions(projectIds, currentValues = {}) {
    const selectedProjectIds = normalizeQueryList(projectIds).map((item) => String(item));
    return ensureAllQueryModules().then((allModules) => {
      // moduleId → projectId 映射：始终基于全量构建，减少项目时据此剔除模块
      moduleProjectMap.value = new Map(
        allModules
          .filter((item) => item.moduleId !== undefined && item.moduleId !== null)
          .map((item) => [String(item.moduleId), String(item.projectId || '')])
      );
      // 模块条件是否有值：仅影响"模块"候选的空态规则，模块Code 不受影响
      const hasSelectedModuleValues = normalizeQueryList(currentValues.moduleIds).length > 0;
      // 模块候选收敛：选了项目按项目过滤；未选项目时仅在"条件已有值"时回退全量，否则为空
      queryModuleOptions.value = selectedProjectIds.length
        ? allModules
            .filter((item) => selectedProjectIds.includes(String(item.projectId)))
            .slice()
            .sort((a, b) => String(a.projectId).localeCompare(String(b.projectId), 'zh-Hans-CN'))
        : hasSelectedModuleValues
          ? allModules
          : [];
      // 模块Code 候选始终全量，与项目选择独立
      queryModuleCodeOptions.value = buildModuleCodeOptions(allModules);
    });
  }

  function loadFormModuleOptions(projectId) {
    if (!projectId) {
      formModuleOptions.value = [];
      return Promise.resolve();
    }
    return listTicketModuleOptions(projectId ? { projectId } : {}).then((response) => {
      formModuleOptions.value = response.data || [];
    });
  }

  function loadFormVersionOptions(projectId) {
    if (!projectId) {
      formVersionOptions.value = [];
      return Promise.resolve();
    }
    return listTicketVersionOptions(projectId, true).then((response) => {
      formVersionOptions.value = (response.data || []).map((item) => {
        const status = String(item.lifecycleStatus || '').trim();
        const statusLabel = status === 'discovered' ? gt('ticketPages.options.version.discovered') : status === 'deprecated' ? gt('ticketPages.options.version.deprecated') : '';
        return {
          value: item.versionId,
          label: [item.versionName || item.versionKey, statusLabel ? `(${statusLabel})` : ''].filter(Boolean).join(' '),
          lifecycleStatus: status,
        };
      });
    });
  }

  // === 格式化辅助函数 ===
  function getStatOptionLabel(options, value) {
    const text = String(value || '').trim();
    if (!text) return '-';
    const option = (options || []).find((item) => item.value === text);
    return option?.label || text;
  }

  function formatStatOption(options, value) {
    return getStatOptionLabel(options.value || options, value);
  }

  function formatProblemFlag(value) {
    if (value === true) return gt('ticketPages.options.problemFlag.true');
    if (value === false) return gt('ticketPages.options.problemFlag.false');
    return '-';
  }

  function formatIssueType(row, localIssueTypeOptions) {
    const issueTypeName = row?.issueTypeName || row?.issue_type_name || '';
    if (issueTypeName) return issueTypeName;
    const issueTypeId = row?.issueTypeId || row?.issue_type_id || '';
    if (!issueTypeId) return '-';
    const option = (localIssueTypeOptions || issueTypeOptions.value).find(
      (item) => item.value === String(issueTypeId).trim()
    );
    return option?.label || '-';
  }

  function formatResolution(row) {
    const resolutionName = row?.resolutionName || row?.resolution_name || '';
    if (resolutionName) return resolutionName;
    const resolutionCode = row?.resolutionCode || row?.resolution_code || '';
    return resolutionCode ? getStatOptionLabel(resolutionOptions.value, resolutionCode) : '-';
  }

  function formatProblemPattern(row) {
    const patternName = row?.problemPatternName || row?.problem_pattern_name || '';
    if (patternName) return patternName;
    const patternCode = row?.problemPatternCode || row?.problem_pattern_code || '';
    return patternCode ? getStatOptionLabel(problemPatternOptions.value, patternCode) : '-';
  }

  // === 统计分类选项 ===
  function normalizeStatOptions(items = []) {
    return (Array.isArray(items) ? items : [])
      .map((item) => ({
        value: String(item.value || item.code || '').trim(),
        label: String(item.label || item.name || item.value || item.code || '').trim(),
      }))
      .filter((item) => item.value);
  }

  function loadStatClassificationOptions() {
    return getTicketStatClassificationOptions()
      .then((response) => {
        const config = response.data || {};
        issueTypeOptions.value = normalizeStatOptions(config.issueTypes);
        rootCauseTypeOptions.value = normalizeStatOptions(config.rootCauseTypes);
        solutionTypeOptions.value = normalizeStatOptions(config.solutionTypes);
        resolutionOptions.value = normalizeStatOptions(config.resolutions);
        problemPatternOptions.value = normalizeStatOptions(config.problemPatterns);
      })
      .catch(() => {
        issueTypeOptions.value = [];
        rootCauseTypeOptions.value = [];
        solutionTypeOptions.value = [];
        resolutionOptions.value = [];
        problemPatternOptions.value = [];
      });
  }

  return {
    // refs
    projectOptions,
    projectVendorMapOptions,
    formModuleOptions,
    formVersionOptions,
    queryModuleOptions,
    queryModuleCodeOptions,
    moduleProjectMap,
    issueTypeOptions,
    rootCauseTypeOptions,
    solutionTypeOptions,
    resolutionOptions,
    problemPatternOptions,
    providerOptions,
    analysisPromptOptions,
    vendorOptions,
    parameterExamples,
    environmentOptions,
    pushOptions,
    detailVersionOptions,
    // vendor/store functions
    normalizeVendorOptions,
    buildVendorOptionLabel,
    buildStoreOptionLabel,
    loadVendorOptions,
    loadProjectVendorMapOptions,
    getProjectVendorNo,
    // provider/agent/prompt functions
    loadProviderOptions,
    loadAnalysisPromptOptions,
    getTicketAutomationLogPullConfig,
    findAiProviderOption,
    resolveAiAnalysisProviderAgent,
    resolveAiAnalysisExecutorOptions,
    resolveAiAnalysisDefaultExecutor,
    resolveDefaultAiPromptTemplateCodesFromDetail,
    // version functions
    loadDetailVersionOptions,
    // push functions
    loadPushOptions,
    // project/module functions
    loadProjectOptions,
    normalizeQueryList,
    buildModuleCodeOptions,
    loadQueryModuleOptions,
    loadFormModuleOptions,
    loadFormVersionOptions,
    // format helpers
    getStatOptionLabel,
    formatStatOption,
    formatProblemFlag,
    formatIssueType,
    formatResolution,
    formatProblemPattern,
    // stat classification
    normalizeStatOptions,
    loadStatClassificationOptions,
  };
}
