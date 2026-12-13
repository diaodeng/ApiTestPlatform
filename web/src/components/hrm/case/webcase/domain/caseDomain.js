import i18n from '@/language/i18n';

// 纯 .js 领域模块无法使用 useI18n 组合式 API，统一走 i18n 全局实例取当前语言文案
const gt = (key) => i18n.global.t(key);

export function createEmptyCase() {
  return {
    webCaseId: undefined,
    caseName: gt('hrmCase.caseDefault.newCaseName'),
    projectId: undefined,
    moduleId: undefined,
    startUrl: '',
    browserName: 'chromium',
    headless: false,
    runtimeSettings: {},
    notes: '',
    status: 2,
    remark: '',
    steps: [],
  };
}

export function normalizeCase(data = {}) {
  const base = createEmptyCase();
  return {
    ...base,
    ...data,
    webCaseId: normalizeIdValue(data.webCaseId || data.web_case_id),
    caseName: data.caseName || data.case_name || base.caseName,
    projectId: normalizeIdValue(data.projectId || data.project_id),
    moduleId: normalizeIdValue(data.moduleId || data.module_id),
    startUrl: data.startUrl || data.start_url || '',
    browserName: data.browserName || data.browser_name || base.browserName,
    headless: data.headless ?? base.headless,
    runtimeSettings: isPlainObject(data.runtimeSettings || data.runtime_settings)
      ? cloneData(data.runtimeSettings || data.runtime_settings)
      : {},
    notes: data.notes || '',
    status: data.status ?? 2,
    remark: data.remark || '',
    steps: Array.isArray(data.steps)
      ? data.steps.map((step, index) => normalizeStep(step, index))
      : [],
  };
}
