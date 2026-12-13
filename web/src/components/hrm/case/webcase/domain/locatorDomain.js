import { isPlainObject, cloneData } from '../utils/shared.js';
import { createDefaultTargetSnapshot } from './snapshotDomain.js';
import i18n from '@/language/i18n';

// 纯 .js 领域模块无法使用 useI18n 组合式 API，统一走 i18n 全局实例取当前语言文案
const gt = (key) => i18n.global.t(key);

// 从定位器值中提取序号/匹配元信息；模块内私有辅助，被 resolveLocatorIndex 与
// normalizeLocatorValue 共用。此前模块拆分时该函数只留在了 useCaseEditor 副本里，
// 本文件引用它却未定义，任何真实渲染（StepDetail 定位序号输入框）都会抛
// ReferenceError——共享库 StepDetail 首个真实使用方（配置任务版本步骤编辑）暴露了它。
function extractLocatorMeta(locatorValue) {
  const value = isPlainObject(locatorValue) ? locatorValue : {};
  const result = {};
  for (const key of ['nth', 'index', 'targetIndex', 'target_index']) {
    const raw = value[key];
    if (raw === undefined || raw === null || raw === '') continue;
    const parsed = Number(raw);
    if (Number.isInteger(parsed) && parsed >= 0) {
      if (key === 'target_index') result.targetIndex = parsed;
      else result[key] = parsed;
      break;
    }
  }
  const rawMatchCount = value.matchCount ?? value.match_count;
  if (rawMatchCount !== undefined && rawMatchCount !== null && rawMatchCount !== '') {
    const parsedMatchCount = Number(rawMatchCount);
    if (Number.isInteger(parsedMatchCount) && parsedMatchCount >= 0) {
      result.matchCount = parsedMatchCount;
    }
  }
  const uniqueness = `${value.uniqueness ?? ''}`.trim();
  if (uniqueness) {
    result.uniqueness = uniqueness;
  }
  return result;
}

export function normalizeLocator(locator = {}, index = 0) {
  const locatorType = locator.locatorType || locator.locator_type || 'css';
  return {
    locatorSnapshotId: locator.locatorSnapshotId || locator.locator_snapshot_id,
    locatorType,
    locatorValue: normalizeLocatorValue(locatorType, locator.locatorValue ?? locator.locator_value),
    priority: Number.isFinite(Number(locator.priority)) ? Number(locator.priority) : index,
    enabled: locator.enabled !== false,
  };
}

export function resolveLocatorIndex(locatorValue) {
  const meta = extractLocatorMeta(locatorValue);
  for (const key of ['nth', 'index', 'targetIndex']) {
    if (Number.isInteger(meta[key]) && meta[key] >= 0) {
      return meta[key];
    }
  }
  return null;
}

export function normalizeLocatorValue(locatorType, locatorValue) {
  const meta = extractLocatorMeta(locatorValue);
  if (locatorType === 'role') {
    const value = isPlainObject(locatorValue) ? locatorValue : {};
    return {
      role: value.role || '',
      name: value.name || '',
      exact: Boolean(value.exact),
      ...meta,
    };
  }
  if (['label', 'placeholder', 'text'].includes(locatorType)) {
    const value = isPlainObject(locatorValue) ? locatorValue : {};
    return {
      text: value.text || '',
      exact: Boolean(value.exact),
      ...meta,
    };
  }
  if (locatorType === 'test_id') {
    const value = isPlainObject(locatorValue) ? locatorValue : {};
    return {
      testId: value.testId || '',
      ...meta,
    };
  }
  if (locatorType === 'id') {
    const value = isPlainObject(locatorValue) ? locatorValue : {};
    return {
      id: value.id || '',
      ...meta,
    };
  }
  if (locatorType === 'name') {
    const value = isPlainObject(locatorValue) ? locatorValue : {};
    return {
      name: value.name || '',
      ...meta,
    };
  }
  if (['css', 'xpath'].includes(locatorType)) {
    if (typeof locatorValue === 'string') {
      return { selector: locatorValue, ...meta };
    }
    const value = isPlainObject(locatorValue) ? locatorValue : {};
    return {
      selector: value.selector || '',
      ...meta,
    };
  }
  return isPlainObject(locatorValue) ? cloneData(locatorValue) : {};
}

export function createDefaultLocator(locatorType = 'css') {
  return {
    locatorSnapshotId: undefined,
    locatorType,
    locatorValue: normalizeLocatorValue(locatorType, {}),
    priority: 0,
    enabled: true,
  };
}

/**
 * 把首选定位器摘要成一行可读文本，用于步骤表格"定位信息"列。
 * @param {Object} locator 定位器对象
 * @returns {string} 摘要文本
 */
export function describeLocator(locator) {
  if (!locator) return gt('hrmCase.common.noLocatorSet');
  const resolvedIndex = resolveLocatorIndex(locator.locatorValue);
  const indexSuffix = resolvedIndex === null ? '' : ` / nth=${resolvedIndex}`;
  if (locator.locatorType === 'role') {
    return `role=${locator.locatorValue?.role || '-'} / name=${locator.locatorValue?.name || '-'}${indexSuffix}`;
  }
  if (['label', 'placeholder', 'text'].includes(locator.locatorType)) {
    return `${locator.locatorType}=${locator.locatorValue?.text || '-'}${indexSuffix}`;
  }
  if (locator.locatorType === 'test_id') {
    return `testId=${locator.locatorValue?.testId || '-'}${indexSuffix}`;
  }
  if (locator.locatorType === 'id') {
    return `id=${locator.locatorValue?.id || '-'}${indexSuffix}`;
  }
  if (locator.locatorType === 'name') {
    return `name=${locator.locatorValue?.name || '-'}${indexSuffix}`;
  }
  return `${locator.locatorType}=${locator.locatorValue?.selector || '-'}${indexSuffix}`;
}

export function addLocator(step) {
  if (!step.targetSnapshot) {
    step.targetSnapshot = createDefaultTargetSnapshot();
  }
  if (!Array.isArray(step.targetSnapshot.locators)) {
    step.targetSnapshot.locators = [];
  }
  step.targetSnapshot.locators.push(createDefaultLocator());
}

/**
 * 写入生成器产出的定位器：编辑既有候选时原位替换；新增时追加。
 * @param {Object} step 步骤对象
 * @param {Object} locator 生成器构建的定位器 {locatorType, locatorValue, enabled}
 * @param {boolean} setPrimary 是否置顶为首选（编辑态替换的是首选时保持位置）
 * @param {Object|null} editing 编辑中的原定位器对象（传入则原位替换）
 */
export function insertLocator(step, locator, setPrimary = false, editing = null) {
  if (!step.targetSnapshot) {
    step.targetSnapshot = createDefaultTargetSnapshot();
  }
  if (!Array.isArray(step.targetSnapshot.locators)) {
    step.targetSnapshot.locators = [];
  }
  const locators = step.targetSnapshot.locators;
  if (editing) {
    const index = locators.indexOf(editing);
    if (index >= 0) {
      locators.splice(index, 1, locator);
      if (setPrimary && index > 0) setPrimaryLocator(step, index);
      return;
    }
  }
  locators.push(locator);
  if (setPrimary && locators.length > 1) {
    setPrimaryLocator(step, locators.length - 1);
  }
}

export function moveLocator(step, index, direction) {
  if (!step?.targetSnapshot?.locators) return;
  const targetIndex = index + direction;
  if (targetIndex < 0 || targetIndex >= step.targetSnapshot.locators.length) {
    return;
  }
  const locators = [...step.targetSnapshot.locators];
  [locators[index], locators[targetIndex]] = [locators[targetIndex], locators[index]];
  step.targetSnapshot.locators = locators;
}

export function setPrimaryLocator(step, index) {
  if (!step?.targetSnapshot?.locators) return;
  if (index <= 0 || index >= step.targetSnapshot.locators.length) return;
  const locators = [...step.targetSnapshot.locators];
  const [preferred] = locators.splice(index, 1);
  locators.unshift(preferred);
  step.targetSnapshot.locators = locators;
}

export function removeLocator(step, index) {
  if (!step?.targetSnapshot?.locators) return;
  step.targetSnapshot.locators.splice(index, 1);
}

export function updateLocatorNth(locator, rawValue) {
  if (!locator) return;
  locator.locatorValue = normalizeLocatorValue(locator.locatorType, locator.locatorValue);
  delete locator.locatorValue.index;
  delete locator.locatorValue.targetIndex;
  delete locator.locatorValue.target_index;
  if (rawValue === undefined || rawValue === null || rawValue === '') {
    delete locator.locatorValue.nth;
    return;
  }
  const parsed = Number(rawValue);
  if (Number.isInteger(parsed) && parsed >= 0) {
    locator.locatorValue.nth = parsed;
    return;
  }
  delete locator.locatorValue.nth;
}

export function handleLocatorTypeChange(locator) {
  locator.locatorValue = normalizeLocatorValue(locator.locatorType, locator.locatorValue);
}
