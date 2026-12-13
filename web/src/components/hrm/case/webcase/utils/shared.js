import { toRaw } from 'vue';
import i18n from '@/language/i18n';

// 纯 .js 模块无法使用 useI18n 组合式 API，统一走 i18n 全局实例取当前语言文案；
// label 用 getter 在访问时实时翻译，保证切换语言后无需刷新即可生效
const gt = (key, params) => i18n.global.t(key, params);

/**
 * 浏览器选项。
 * @type {Array<{label: string, value: string}>}
 */
export const browserOptions = [
  { label: 'Chromium', value: 'chromium' },
  { label: 'Chrome', value: 'chrome' },
  { label: 'Microsoft Edge', value: 'msedge' },
  { label: 'Firefox', value: 'firefox' },
  { label: 'WebKit', value: 'webkit' },
];

/**
 * 运行目标选项。
 * @type {Array<{label: string, value: string}>}
 */
export const runtimeTargetOptions = [
  { label: 'Web', value: 'web' },
  { label: 'API', value: 'api' },
  { label: 'Desktop', value: 'desktop' },
];

/**
 * Web 动作选项。value 为逻辑值（后端动作类型标识），禁止翻译；label 为展示名。
 * @type {Array<{label: string, value: string}>}
 */
export const actionOptions = [
  { get label() { return gt('hrmCase.options.actionGoto'); }, value: 'goto' },
  { get label() { return gt('hrmCase.options.actionWindowMaximize'); }, value: 'window_maximize' },
  { get label() { return gt('hrmCase.options.actionSetWindowSize'); }, value: 'set_window_size' },
  { get label() { return gt('hrmCase.options.actionClick'); }, value: 'click' },
  { get label() { return gt('hrmCase.options.actionDoubleClick'); }, value: 'double_click' },
  { get label() { return gt('hrmCase.options.actionHover'); }, value: 'hover' },
  { get label() { return gt('hrmCase.options.actionFill'); }, value: 'fill' },
  { get label() { return gt('hrmCase.options.actionUploadFile'); }, value: 'upload_file' },
  { get label() { return gt('hrmCase.options.actionClear'); }, value: 'clear' },
  { get label() { return gt('hrmCase.options.actionPress'); }, value: 'press' },
  { get label() { return gt('hrmCase.options.actionTypeText'); }, value: 'type_text' },
  { get label() { return gt('hrmCase.options.actionCheck'); }, value: 'check' },
  { get label() { return gt('hrmCase.options.actionUncheck'); }, value: 'uncheck' },
  { get label() { return gt('hrmCase.options.actionSelectOption'); }, value: 'select_option' },
  { get label() { return gt('hrmCase.options.actionWaitVisible'); }, value: 'wait_visible' },
  { get label() { return gt('hrmCase.options.actionWaitHidden'); }, value: 'wait_hidden' },
  { get label() { return gt('hrmCase.options.actionSleep'); }, value: 'sleep' },
  { get label() { return gt('hrmCase.options.actionCaptureScreenshot'); }, value: 'capture_screenshot' },
  { get label() { return gt('hrmCase.options.actionAssertPageContains'); }, value: 'assert_page_contains' },
  { get label() { return gt('hrmCase.options.actionAssertPageNotContains'); }, value: 'assert_page_not_contains' },
  { get label() { return gt('hrmCase.options.actionAssertTextEquals'); }, value: 'assert_text_equals' },
  { get label() { return gt('hrmCase.options.actionAssertTextContains'); }, value: 'assert_text_contains' },
  { get label() { return gt('hrmCase.options.actionAssertTitleContains'); }, value: 'assert_title_contains' },
  { get label() { return gt('hrmCase.options.actionAssertUrlContains'); }, value: 'assert_url_contains' },
];

/**
 * 动作类型说明文案：步骤详情弹窗左栏类型下拉下方展示，
 * 帮助用户不背 24 种类型的差异；缺省类型显示通用兜底文案。
 * key 为逻辑值（动作类型标识），仅 value 展示侧走 i18n。
 * @type {Record<string, string>}
 */
export const actionTypeHints = {
  get goto() { return gt('hrmCase.hints.goto'); },
  get window_maximize() { return gt('hrmCase.hints.window_maximize'); },
  get set_window_size() { return gt('hrmCase.hints.set_window_size'); },
  get click() { return gt('hrmCase.hints.click'); },
  get double_click() { return gt('hrmCase.hints.double_click'); },
  get hover() { return gt('hrmCase.hints.hover'); },
  get fill() { return gt('hrmCase.hints.fill'); },
  get upload_file() { return gt('hrmCase.hints.upload_file'); },
  get clear() { return gt('hrmCase.hints.clear'); },
  get press() { return gt('hrmCase.hints.press'); },
  get type_text() { return gt('hrmCase.hints.type_text'); },
  get check() { return gt('hrmCase.hints.check'); },
  get uncheck() { return gt('hrmCase.hints.uncheck'); },
  get select_option() { return gt('hrmCase.hints.select_option'); },
  get wait_visible() { return gt('hrmCase.hints.wait_visible'); },
  get wait_hidden() { return gt('hrmCase.hints.wait_hidden'); },
  get sleep() { return gt('hrmCase.hints.sleep'); },
  get capture_screenshot() { return gt('hrmCase.hints.capture_screenshot'); },
  get assert_page_contains() { return gt('hrmCase.hints.assert_page_contains'); },
  get assert_page_not_contains() { return gt('hrmCase.hints.assert_page_not_contains'); },
  get assert_text_equals() { return gt('hrmCase.hints.assert_text_equals'); },
  get assert_text_contains() { return gt('hrmCase.hints.assert_text_contains'); },
  get assert_title_contains() { return gt('hrmCase.hints.assert_title_contains'); },
  get assert_url_contains() { return gt('hrmCase.hints.assert_url_contains'); },
};

/**
 * 定位器类型选项。
 * @type {Array<{label: string, value: string}>}
 */
export const locatorTypeOptions = [
  { label: 'Test ID', value: 'test_id' },
  { label: 'ID', value: 'id' },
  { label: 'Name', value: 'name' },
  { label: 'Role', value: 'role' },
  { label: 'Label', value: 'label' },
  { label: 'Placeholder', value: 'placeholder' },
  { label: 'Text', value: 'text' },
  { label: 'CSS', value: 'css' },
  { label: 'XPath', value: 'xpath' },
];

/**
 * 断言类型选项。value 为逻辑值（断言类型标识），禁止翻译；label 为展示名。
 * @type {Array<{label: string, value: string}>}
 */
export const assertionTypeOptions = [
  { get label() { return gt('hrmCase.options.assertionTextContains'); }, value: 'text_contains' },
  { get label() { return gt('hrmCase.options.assertionTextEquals'); }, value: 'text_equals' },
  { get label() { return gt('hrmCase.options.assertionVisible'); }, value: 'visible' },
  { get label() { return gt('hrmCase.options.assertionPageContains'); }, value: 'page_contains' },
  { get label() { return gt('hrmCase.options.assertionTitleContains'); }, value: 'title_contains' },
  { get label() { return gt('hrmCase.options.assertionUrlContains'); }, value: 'url_contains' },
  { get label() { return gt('hrmCase.options.assertionUrlEquals'); }, value: 'url_equals' },
];

/**
 * 键盘按键选项。
 * @type {Array<{label: string, value: string}>}
 */
export const keyboardKeyOptions = [
  ...[
    'Enter',
    'Tab',
    'Escape',
    'Space',
    'Backspace',
    'Delete',
    'Insert',
    'Home',
    'End',
    'PageUp',
    'PageDown',
    'ArrowUp',
    'ArrowDown',
    'ArrowLeft',
    'ArrowRight',
    'Shift',
    'Control',
    'Alt',
    'Meta',
    'CapsLock',
    'NumLock',
    'ScrollLock',
    'PrintScreen',
    'Pause',
    'ContextMenu',
  ].map((value) => ({ label: value, value })),
  ...Array.from({ length: 12 }, (_, index) => {
    const value = `F${index + 1}`;
    return { label: value, value };
  }),
  ...Array.from({ length: 26 }, (_, index) => {
    const value = String.fromCharCode(65 + index);
    return { label: value, value };
  }),
  ...Array.from({ length: 10 }, (_, index) => {
    const value = `${index}`;
    return { label: value, value };
  }),
];

/**
 * 执行状态选项。value 为逻辑值（数字状态码），禁止翻译；label 为展示名。
 * @type {Array<{label: string, value: number, type: string}>}
 */
export const runStatusOptions = [
  { get label() { return gt('hrmCase.options.runStatusSuccess'); }, value: 1, type: 'success' },
  { get label() { return gt('hrmCase.options.runStatusFail'); }, value: 2, type: 'danger' },
  { get label() { return gt('hrmCase.options.runStatusSkipped'); }, value: 3, type: 'info' },
  { get label() { return gt('hrmCase.options.runStatusError'); }, value: 8, type: 'danger' },
  { get label() { return gt('hrmCase.options.runStatusRunning'); }, value: 9, type: 'warning' },
];

/**
 * 录制状态选项。value 为逻辑值（数字状态码），禁止翻译；label 为展示名。
 * @type {Array<{label: string, value: number, type: string}>}
 */
export const recordingStatusOptions = [
  { get label() { return gt('hrmCase.options.recordingDraft'); }, value: 1, type: 'info' },
  { get label() { return gt('hrmCase.options.recordingRecording'); }, value: 2, type: 'warning' },
  { get label() { return gt('hrmCase.options.recordingDone'); }, value: 3, type: 'success' },
  { get label() { return gt('hrmCase.options.recordingFail'); }, value: 4, type: 'danger' },
  { get label() { return gt('hrmCase.options.recordingStopped'); }, value: 5, type: 'info' },
];

/**
 * 判断值是否为普通对象。
 * @param {any} value 待判断值
 * @returns {boolean} 是否为普通对象
 */
export function isPlainObject(value) {
  return value !== null && typeof value === 'object' && !Array.isArray(value);
}

/**
 * 标准化主键值。
 * @param {any} value 原始值
 * @returns {string|undefined} 标准化后的主键
 */
export function normalizeIdValue(value) {
  if (value === undefined || value === null || value === '') {
    return undefined;
  }
  return `${value}`;
}

/**
 * 判断两个主键是否相同。
 * @param {any} left 左值
 * @param {any} right 右值
 * @returns {boolean} 是否相同
 */
export function isSameId(left, right) {
  const leftId = normalizeIdValue(left);
  const rightId = normalizeIdValue(right);
  return Boolean(leftId) && leftId === rightId;
}

/**
 * 深拷贝数据，优先使用 structuredClone。
 * @param {any} value 原始值
 * @returns {any} 深拷贝结果
 */
export function cloneData(value) {
  const rawValue = toRaw(value);
  if (typeof structuredClone === 'function') {
    return structuredClone(rawValue);
  }
  return JSON.parse(JSON.stringify(rawValue ?? null));
}

/**
 * 从接口响应中提取列表数据。
 * @param {Record<string, any>} response 接口响应
 * @returns {Array} 列表数据
 */
export function extractRows(response) {
  if (Array.isArray(response?.rows)) {
    return response.rows;
  }
  if (Array.isArray(response?.data)) {
    return response.data;
  }
  return [];
}

/**
 * 标准化项目选项。
 * @param {Record<string, any>} item 原始项目数据
 * @returns {Record<string, any>} 标准化后的项目数据
 */
export function normalizeProjectOption(item = {}) {
  return {
    ...item,
    projectId: normalizeIdValue(item.projectId ?? item.project_id),
    projectName: item.projectName || item.project_name || '-',
  };
}

/**
 * 标准化模块选项。
 * @param {Record<string, any>} item 原始模块数据
 * @returns {Record<string, any>} 标准化后的模块数据
 */
export function normalizeModuleOption(item = {}) {
  return {
    ...item,
    moduleId: normalizeIdValue(item.moduleId ?? item.module_id),
    projectId: normalizeIdValue(item.projectId ?? item.project_id),
    moduleName: item.moduleName || item.module_name || '-',
  };
}



/**
 * 标准化用例选项。
 * @param {Record<string, any>} item 原始用例数据
 * @returns {Record<string, any>|null} 标准化后的用例
 */
export function normalizeCaseOption(item = {}) {
  const webCaseId = normalizeIdValue(item.webCaseId ?? item.web_case_id);
  if (!webCaseId) {
    return null;
  }
  return {
    ...item,
    webCaseId,
    projectId: normalizeIdValue(item.projectId ?? item.project_id),
    moduleId: normalizeIdValue(item.moduleId ?? item.module_id),
    caseName: item.caseName || item.case_name || '',
    startUrl: item.startUrl || item.start_url || '',
    browserName: item.browserName || item.browser_name || 'chromium',
    headless: item.headless ?? false,
    notes: item.notes || '',
  };
}

/**
 * 合并多个来源的用例选项并去重。
 * @param {...Array} collections 多个数据集合
 * @returns {Array} 合并后的用例列表
 */
export function mergeCaseOptions(...collections) {
  const optionMap = new Map();
  collections.flat().forEach((item) => {
    const normalized = normalizeCaseOption(item);
    if (!normalized?.webCaseId) {
      return;
    }
    const existing = optionMap.get(normalized.webCaseId) || {};
    optionMap.set(normalized.webCaseId, {
      ...existing,
      ...normalized,
      caseName: normalized.caseName || existing.caseName || normalized.webCaseId,
      projectId: normalized.projectId || existing.projectId,
      moduleId: normalized.moduleId || existing.moduleId,
    });
  });
  return Array.from(optionMap.values());
}

/**
 * 安全序列化 JSON。
 * @param {any} value 待序列化值
 * @returns {string} JSON 文本
 */
export function safeJsonStringify(value) {
  try {
    return JSON.stringify(value ?? {}, null, 2);
  } catch (error) {
    return '{}';
  }
}

/**
 * 解析可选 JSON 对象。
 * @param {string} text JSON 文本
 * @param {string} label 字段名称
 * @returns {Record<string, any>|undefined} 解析结果
 */
export function parseOptionalJsonObject(text, label) {
  const raw = `${text ?? ''}`.trim();
  if (!raw) return undefined;
  let parsed;
  try {
    parsed = JSON.parse(raw);
  } catch (error) {
    throw new Error(gt('hrmCase.parse.jsonFailed', { label, error: error.message }));
  }
  if (!isPlainObject(parsed)) {
    throw new Error(gt('hrmCase.parse.mustBeObject', { label }));
  }
  return parsed;
}

/**
 * 解析可选 JSON 数组。
 * @param {string} text JSON 文本
 * @param {string} label 字段名称
 * @returns {Array|undefined} 解析结果
 */
export function parseOptionalJsonArray(text, label) {
  const raw = `${text ?? ''}`.trim();
  if (!raw) return undefined;
  let parsed;
  try {
    parsed = JSON.parse(raw);
  } catch (error) {
    throw new Error(gt('hrmCase.parse.jsonFailed', { label, error: error.message }));
  }
  if (!Array.isArray(parsed)) {
    throw new Error(gt('hrmCase.parse.mustBeArray', { label }));
  }
  return parsed;
}

export function normalizeThinkTimeMs(value) {
  const parsed = Number(value);
  if (!Number.isFinite(parsed) || parsed < 0) return 0;
  return Math.round(parsed);
}
