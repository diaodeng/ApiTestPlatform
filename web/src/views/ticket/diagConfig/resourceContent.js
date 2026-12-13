// 资源卡 content 的表单投影与无损合并：只改当前类型可编辑的键，保留其他扩展键。
import i18n from '@/language/i18n';

// 纯 .js 模块无法使用 useI18n 组合式 API，统一走 i18n 全局实例取当前语言文案
const gt = (key, params) => i18n.global.t(key, params);

const aliases = {
  appCode: 'app_code', dbKey: 'db_key', dbKind: 'db_kind', defaultLogPaths: 'default_log_paths',
  commandDataType: 'command_data_type', defaultWindowMinutes: 'default_window_minutes',
  extractHints: 'extract_hints', accessDesc: 'access_desc', repoUrl: 'repo_url',
  defaultBranch: 'default_branch', appliesTo: 'applies_to', toolHints: 'tool_hints',
};

const commonFields = ['description'];
const typeFields = {
  backend_app: ['appCode', 'defaultLogPaths', 'accessDesc'],
  database: ['dbKey', 'dbKind', 'accessDesc'],
  sqlite: ['dbKey', 'dbKind', 'accessDesc'],
  pos_log_profile: ['commandDataType', 'defaultWindowMinutes', 'extractHints'],
  code_repo: ['appCode', 'repoUrl', 'defaultBranch', 'purpose'],
  identifier: ['name'],
  playbook: ['appliesTo', 'steps'],
};

/** 读取已知字段：兼容蛇形及驼峰，明确的空值不回退到另一别名。 */
export function readResourceField(content, key, fallback = '') {
  if (Object.hasOwn(content, key)) return content[key] ?? fallback;
  const snake = aliases[key];
  if (snake && Object.hasOwn(content, snake)) return content[snake] ?? fallback;
  return fallback;
}

/** 兼容存量 JSON 字符串与新对象响应；非法内容必须拦截，禁止空表单覆盖原文。 */
export function parseResourceContent(content) {
  let parsed = content;
  if (typeof content === 'string') {
    try {
      parsed = JSON.parse(content);
    } catch {
      throw new Error(gt('diagConfig.resource.invalidJson'));
    }
  }
  if (!parsed || typeof parsed !== 'object' || Array.isArray(parsed) || parsed._parseError === true) {
    throw new Error(gt('diagConfig.resource.notJsonObject'));
  }
  // 服务端返回 JSON 数据；深拷贝使预览/编辑不修改列表原始行。
  return JSON.parse(JSON.stringify(parsed));
}

/** 每次打开表单使用全新默认值，隐藏字段不在切换类型时主动清空。 */
export function emptyResourceFields() {
  return {
    appCode: '', dbKey: '', dbKind: 'sqlite_snapshot', name: '', description: '',
    defaultLogPathsText: '', defaultWindowMinutes: undefined, commandDataType: 1,
    extractHintsText: '', accessDesc: '', repoUrl: '', defaultBranch: '', purpose: '',
    appliesTo: '', steps: [],
  };
}

/** 投影已有配置；结构异常的步骤不允许被表单静默丢弃。 */
export function resourceFieldsFromContent(content) {
  const fields = emptyResourceFields();
  for (const key of ['appCode', 'dbKey', 'dbKind', 'name', 'description', 'defaultWindowMinutes',
    'commandDataType', 'accessDesc', 'repoUrl', 'defaultBranch', 'purpose', 'appliesTo']) {
    const value = readResourceField(content, key, fields[key]);
    if (value != null && !['string', 'number'].includes(typeof value)) {
      throw new Error(gt('diagConfig.resource.fieldTypeError', { key }));
    }
    fields[key] = value;
  }
  for (const [key, target] of [['defaultLogPaths', 'defaultLogPathsText'], ['extractHints', 'extractHintsText']]) {
    const value = readResourceField(content, key, []);
    if (!Array.isArray(value)) {
      throw new Error(gt('diagConfig.resource.fieldNotArrayError', { key }));
    }
    fields[target] = value.join('\n');
  }
  if (Object.hasOwn(content, 'steps')) {
    const steps = content.steps;
    if (!Array.isArray(steps) || steps.some(step => !step || typeof step !== 'object' || Array.isArray(step))) {
      throw new Error(gt('diagConfig.resource.stepsNotArray'));
    }
    fields.steps = steps.map(step => {
      const hints = readResourceField(step, 'toolHints', []);
      if (!Array.isArray(hints)) throw new Error(gt('diagConfig.resource.hintsNotArray'));
      if (step.title != null && typeof step.title !== 'string' || step.detail != null && typeof step.detail !== 'string') {
        throw new Error(gt('diagConfig.resource.stepFieldTypeError'));
      }
      return { ...step, title: step.title ?? '', toolHintsText: hints.join(', ') };
    });
  }
  return fields;
}

/** 只对表单覆盖的字段归一为 camelCase；新增空字段不写入，已有字段允许显式清空。 */
function put(content, key, value, optional = false) {
  const snake = aliases[key];
  const existed = Object.hasOwn(content, key) || (snake && Object.hasOwn(content, snake));
  if (snake) delete content[snake];
  if (optional && (value == null || value === '' || Array.isArray(value) && !value.length) && !existed) return;
  content[key] = value;
}

function lines(text) {
  return String(text ?? '').split('\n').map(line => line.trim()).filter(Boolean);
}

/** 原值未改时复用原数组，避免格式化换行时丢弃扩展数据或空条目。 */
function mergedLines(content, key, text) {
  const original = readResourceField(content, key, []);
  return Array.isArray(original) && original.join('\n') === text ? original : lines(text);
}

/** 以存量对象为底稿合并当前类型字段；步骤按原对象合并以保留未来扩展属性。 */
export function buildResourceContent(type, fields, original = {}) {
  if (!typeFields[type]) throw new Error(gt('diagConfig.resource.unsupportedType'));
  const content = parseResourceContent(original);
  const originalDescription = readResourceField(content, 'description');
  const description = fields.description === originalDescription ? originalDescription : String(fields.description ?? '').trim();
  put(content, 'description', description, true);
  if (type === 'backend_app') {
    put(content, 'appCode', String(fields.appCode ?? '').trim());
    put(content, 'defaultLogPaths', mergedLines(content, 'defaultLogPaths', fields.defaultLogPathsText), true);
    put(content, 'accessDesc', String(fields.accessDesc ?? '').trim(), true);
  } else if (type === 'database' || type === 'sqlite') {
    put(content, 'dbKey', String(fields.dbKey ?? '').trim());
    // database 历史卡若未设 dbKind，表单默认值不应悄悄写回；显式选择后才写入。
    if (type === 'sqlite' || Object.hasOwn(content, 'dbKind') || Object.hasOwn(content, 'db_kind') || fields.dbKind !== 'sqlite_snapshot') {
      put(content, 'dbKind', type === 'sqlite' ? 'sqlite_snapshot' : fields.dbKind);
    }
    put(content, 'accessDesc', String(fields.accessDesc ?? '').trim(), true);
  } else if (type === 'pos_log_profile') {
    put(content, 'commandDataType', fields.commandDataType, true);
    put(content, 'defaultWindowMinutes', fields.defaultWindowMinutes, true);
    put(content, 'extractHints', mergedLines(content, 'extractHints', fields.extractHintsText), true);
  } else if (type === 'code_repo') {
    for (const key of ['appCode', 'repoUrl', 'defaultBranch', 'purpose']) {
      put(content, key, String(fields[key] ?? '').trim(), true);
    }
  } else if (type === 'identifier') {
    put(content, 'name', String(fields.name ?? '').trim());
  } else if (type === 'playbook') {
    put(content, 'appliesTo', String(fields.appliesTo ?? '').trim(), true);
    const steps = fields.steps.map(step => {
      const result = { ...step, title: String(step.title ?? '').trim() };
      delete result.toolHintsText;
      // 存量 title-only 步骤不强行增加空 detail/toolHints。
      if (step.detail || Object.hasOwn(step, 'detail')) result.detail = String(step.detail ?? '').trim();
      const originalHints = readResourceField(step, 'toolHints', []);
      const inputHints = String(step.toolHintsText ?? '');
      const hints = inputHints === originalHints.join(', ')
        ? originalHints
        : inputHints.split(/[，,]/).map(hint => hint.trim()).filter(Boolean);
      put(result, 'toolHints', hints, true);
      return result;
    });
    put(content, 'steps', steps);
  }
  return content;
}

/** 明示未被表单支持的键，以及保存前顶层键的差异。 */
export function unsupportedResourceKeys(type, content) {
  const supported = new Set([...commonFields, ...(typeFields[type] || [])].flatMap(key => [key, aliases[key]].filter(Boolean)));
  return Object.keys(content).filter(key => !supported.has(key));
}

export function changedResourceKeys(before, after) {
  return [...new Set([...Object.keys(before), ...Object.keys(after)])]
    .filter(key => JSON.stringify(before[key]) !== JSON.stringify(after[key]));
}

/** 步骤预览沿用服务端最多 10 步的注入口径，编辑页仍保留全部步骤。 */
export function previewPlaybookSteps(content) {
  const steps = readResourceField(content, 'steps', []);
  return Array.isArray(steps) ? steps.filter(step => step && typeof step === 'object' && !Array.isArray(step) && String(step.title || '').trim()) : [];
}
