import i18n from '@/language/i18n';

// 纯 .js 模块无法使用 useI18n 组合式 API，统一走 i18n 全局实例取当前语言文案
const gt = (key, params) => i18n.global.t(key, params);

function hasText(value) {
  return String(value ?? '').trim() !== '';
}

function parseDateTime(value) {
  return hasText(value) ? new Date(value) : null;
}

export function createDefaultLogPullNotifyConfig() {
  return {
    allowPush: 0,
    pushIds: [],
    success: {
      push: true,
      reminder: 1,
    },
    failed: {
      push: true,
      reminder: 1,
    },
  };
}

/**
 * 创建日志拉取表单默认值，供新增/编辑工单和详情发起日志拉取复用。
 * @returns {object} 日志拉取表单默认值
 */
export function createDefaultLogPullForm() {
  return {
    environment: '',
    resolvedItemKey: undefined,
    vendorId: undefined,
    storeId: undefined,
    // 工单来源门店编码（store_code 空间），仅用于展示映射关系，绝不作为提交值
    sourceStoreCode: '',
    posNo: undefined,
    commandDataType: 1,
    pullMethod: 'time',
    modifyTime: undefined,
    path: '',
    cutLogEnabled: false,
    timeRangeMode: 'between',
    fileMaxSize: 500,
    zipMaxSize: 500,
    logBeginTime: undefined,
    logEndTime: undefined,
    logPointTime: undefined,
    rangeBeforeMinutes: 30,
    rangeAfterMinutes: 30,
    storageMode: 'local',
    autoAiEnabled: false,
    aiMcpEnabled: false,
    aiAgentCode: '',
    aiProviderCode: '',
    notifyConfig: createDefaultLogPullNotifyConfig(),
  };
}

export function normalizeLogPullNotifyConfig(config) {
  const source = config || {};
  const allowPush = source.allowPush ?? source.allow_push ?? 0;
  const enabled = allowPush === 1 || allowPush === '1' || allowPush === true;
  if (!enabled) {
    return createDefaultLogPullNotifyConfig();
  }
  return {
    allowPush: 1,
    pushIds: Array.isArray(source.pushIds || source.push_ids)
      ? source.pushIds || source.push_ids
      : [],
    success: {
      push: source.success?.push !== false,
      reminder: source.success?.reminder ?? 1,
    },
    failed: {
      push: source.failed?.push !== false,
      reminder: source.failed?.reminder ?? 1,
    },
  };
}

export function hasLogPullTimeRange(config) {
  return (
    hasText(config?.logBeginTime) ||
    hasText(config?.logEndTime) ||
    hasText(config?.logPointTime) ||
    config?.rangeBeforeMinutes !== undefined ||
    config?.rangeAfterMinutes !== undefined
  );
}

export function getOptionalLogPullTimeRangeError(form) {
  if (!form?.cutLogEnabled) {
    return '';
  }
  const hasBegin = hasText(form?.logBeginTime);
  const hasEnd = hasText(form?.logEndTime);
  const hasPoint = hasText(form?.logPointTime);

  if (hasBegin || hasEnd) {
    if (!hasBegin || !hasEnd) {
      return gt('ticketPages.logPull.timeRangeError.beginEndRequired');
    }
    const begin = parseDateTime(form.logBeginTime);
    const end = parseDateTime(form.logEndTime);
    if (begin && end && begin > end) {
      return gt('ticketPages.logPull.timeRangeError.beginAfterEnd');
    }
    return '';
  }

  if (hasPoint) {
    const beforeMinutes = Number(form?.rangeBeforeMinutes ?? 0);
    const afterMinutes = Number(form?.rangeAfterMinutes ?? 0);
    if (beforeMinutes < 0 || afterMinutes < 0) {
      return gt('ticketPages.logPull.timeRangeError.negativeRange');
    }
    if (!beforeMinutes && !afterMinutes) {
      return gt('ticketPages.logPull.timeRangeError.zeroRange');
    }
  }

  return '';
}

/**
 * 构造提交给后端的日志拉取配置，移除当前模式不需要的字段。
 * @param {object} source 表单中的日志拉取配置
 * @returns {object} 清洗后的日志拉取配置
 */
export function buildCleanLogPullConfig(source) {
  const config = { ...(source || {}) };
  config.notifyConfig = normalizeLogPullNotifyConfig(config.notifyConfig);
  if (config.pullMethod === 'path') {
    delete config.modifyTime;
  } else {
    delete config.path;
  }
  if (!config.cutLogEnabled) {
    delete config.timeRangeMode;
    delete config.logBeginTime;
    delete config.logEndTime;
    delete config.logPointTime;
    delete config.rangeBeforeMinutes;
    delete config.rangeAfterMinutes;
  } else if (config.timeRangeMode === 'between') {
    delete config.logPointTime;
    delete config.rangeBeforeMinutes;
    delete config.rangeAfterMinutes;
  } else if (config.timeRangeMode === 'point') {
    delete config.logBeginTime;
    delete config.logEndTime;
  }
  delete config.cutLogEnabled;
  if (!config.autoAiEnabled) {
    config.aiAgentCode = '';
    config.aiProviderCode = '';
    // 自动AI关闭时 MCP 自助取证无意义，一并清零避免脏值残留
    config.aiMcpEnabled = false;
  }
  return config;
}

export function buildOptionalLogPullTimeRangePayload(form) {
  const payload = {};
  if (!form?.cutLogEnabled) {
    return payload;
  }
  const hasBegin = hasText(form?.logBeginTime);
  const hasEnd = hasText(form?.logEndTime);
  const hasPoint = hasText(form?.logPointTime);

  if (hasBegin || hasEnd) {
    payload.timeRangeMode = 'between';
    payload.logBeginTime = form.logBeginTime;
    payload.logEndTime = form.logEndTime;
    return payload;
  }

  if (hasPoint) {
    payload.timeRangeMode = 'point';
    payload.logPointTime = form.logPointTime;
    payload.rangeBeforeMinutes = Number(form.rangeBeforeMinutes ?? 0);
    payload.rangeAfterMinutes = Number(form.rangeAfterMinutes ?? 0);
  }

  return payload;
}

export function isHttpDownloadUrl(url) {
  return /^https?:\/\//i.test(String(url || '').trim());
}

export function buildLogPullApiDownloadUrl(recordId, source = 'auto') {
  if (!recordId) {
    return '';
  }
  const baseApi = String(
    window.__APP_CONFIG__?.BASE_API || import.meta.env.VITE_APP_BASE_API || ''
  ).replace(/\/$/, '');
  const path = `/ticket/log-pulls/${recordId}/download?source=${encodeURIComponent(source)}`;
  return baseApi ? `${baseApi}${path}` : path;
}

export function formatLogPullParameter(row) {
  const pullMethod = row?.pullMethod || (String(row?.path || '').trim() ? 'path' : 'time');
  if (pullMethod === 'path') {
    const path = String(row?.path || '').trim();
    return path ? `${gt('ticketPages.logPull.param.path')}${path}` : '-';
  }
  const modifyTime = String(row?.modifyTime || '').trim();
  return modifyTime ? `${gt('ticketPages.logPull.param.time')}${modifyTime}` : '-';
}

/**
 * 将日志拉取记录的数据回填到表单对象，用于复制已有记录的拉取参数。
 * @param {object} form 目标表单对象，会被直接修改
 * @param {object} row 日志拉取记录行数据
 * @returns {void}
 */
export function applyLogPullRecordToForm(form, row) {
  if (!form || !row) return;
  // 数据库存储格式为 groupKey:itemKey（如 "PROD:PROD"），下拉框只需要 groupKey 部分
  const rawEnv = String(row.environment || '').trim();
  form.environment = rawEnv.includes(':') ? rawEnv.split(':')[0] : rawEnv;
  form.vendorId = row.vendorId !== undefined ? row.vendorId : undefined;
  form.storeId = row.storeId || undefined;
  // 复制参数来自历史记录（org_no 空间），没有来源门店编码，清空展示位避免残留误导
  form.sourceStoreCode = '';
  form.posNo = row.posNo !== undefined ? row.posNo : undefined;
  form.commandDataType = row.commandDataType !== undefined ? row.commandDataType : 1;
  const pullMethod = row.pullMethod || (String(row.path || '').trim() ? 'path' : 'time');
  form.pullMethod = pullMethod;
  if (pullMethod === 'path') {
    form.path = String(row.path || '').trim();
    form.modifyTime = undefined;
  } else {
    form.modifyTime = String(row.modifyTime || '').trim();
    form.path = '';
  }
  // 从 commandContent 中提取切日志和时间范围参数
  const commandContent = row.commandContent || {};
  form.fileMaxSize = row.fileMaxSize ?? commandContent.fileMaxSize ?? 500;
  form.zipMaxSize = row.zipMaxSize ?? commandContent.zipMaxSize ?? 500;
  form.storageMode = row.storageMode || commandContent.storageMode || 'local';
  form.cutLogEnabled = !!(commandContent.logBeginTime || commandContent.logEndTime || commandContent.logPointTime);
  form.timeRangeMode = commandContent.timeRangeMode || 'between';
  form.logBeginTime = commandContent.logBeginTime || '';
  form.logEndTime = commandContent.logEndTime || '';
  form.logPointTime = commandContent.logPointTime || '';
  form.rangeBeforeMinutes = commandContent.rangeBeforeMinutes ?? 30;
  form.rangeAfterMinutes = commandContent.rangeAfterMinutes ?? 30;
  form.autoAiEnabled = !!(commandContent.autoAiEnabled || commandContent.auto_ai_enabled);
  form.aiMcpEnabled = !!(commandContent.aiMcpEnabled || commandContent.ai_mcp_enabled);
  form.aiAgentCode = commandContent.aiAgentCode || '';
  form.aiProviderCode = commandContent.aiProviderCode || '';
  // 通知配置保留默认值
}

export function resolveLogPullArchiveLink(row, source = 'service') {
  const storagePath = String(row?.storagePath || '').trim();
  if (!storagePath) {
    return { url: '', text: '', needLogin: false };
  }
  if (isHttpDownloadUrl(storagePath)) {
    return { url: storagePath, text: storagePath, needLogin: false };
  }
  return {
    url: buildLogPullApiDownloadUrl(row?.id, source),
    text: storagePath,
    needLogin: true,
  };
}

export function resolveLogPullOriginalLink(row) {
  const commandResultUrl = String(row?.commandResultUrl || '').trim();
  return { url: commandResultUrl, text: commandResultUrl, needLogin: false };
}
