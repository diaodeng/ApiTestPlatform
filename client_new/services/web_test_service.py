from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import mimetypes
import re
import shutil
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

from loguru import logger

try:
    from playwright.async_api import Frame, FrameLocator, Locator, Page
except Exception:  # pragma: no cover - optional dependency
    Frame = FrameLocator = Locator = Page = Any

from services.playwright_browser_runtime import start_playwright_browser
from services.agent_resource_storage import ManifestValidationError, ResourceManifestStore
from services.evidence_file_service import AgentEvidenceFileService
from services.upload_content_renderer import (
    SUPPORTED_UPLOAD_INTERP_SUFFIXES,
    UploadContentRenderError,
    render_upload_file_content,
)
from server.config import AgentConfig as _AgentConfig

EventSender = Callable[[dict[str, Any]], Awaitable[None]]

RECORDER_SCRIPT = """
(() => {
  if (window.__qtrRecorderInstalled__) return;
  window.__qtrRecorderInstalled__ = true;
  window.__qtrRecordActive__ = window.__qtrRecordActive__ !== false;
  const cleanText = (value) => (value || "").replace(/\\s+/g, " ").trim().slice(0, 120);
  const attr = (el, name) => cleanText(el.getAttribute(name) || "");
  const options = window.__qtrRecordOptions__ && typeof window.__qtrRecordOptions__ === "object"
    ? window.__qtrRecordOptions__
    : {};
  const captureAssertions = options.captureAssertions !== false && options.capture_assertions !== false;
  const autoAssertTextOnClick = captureAssertions
    && (options.autoAssertTextOnClick === true || options.auto_assert_text_on_click === true);
  const assertionAttachMode = String(options.assertionAttachMode || options.assertion_attach_mode || "inside_step").toLowerCase();
  const attachAssertToPreviousStep = !["parallel_step", "parallel", "separate_step"].includes(assertionAttachMode);
  const quickAssertPickEnabled = captureAssertions;
  const isQuickAssertEvent = (event) => !!(event && event.altKey);
  // 键盘输入追踪：真实键入（keydown+可打印字符）标记到元素上，change 时区分
  // type_text（用户逐键打字）与 fill（粘贴/自动填充/脚本赋值）。Chosen.js 等
  // 只监听键盘事件的控件回放必须走 type_text 逐字符触发事件链，fill 无效。
  const typedElements = new WeakSet();
  const isPrintableKey = (event) => {
    if (event.key == null) return false;
    if (event.key.length === 1) return true;
    return event.key === "Backspace" || event.key === "Delete";
  };
  document.addEventListener("keydown", (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target || !isPrintableKey(event)) return;
    const tag = (target.tagName || "").toLowerCase();
    if (tag !== "input" && tag !== "textarea") return;
    const inputType = (target.getAttribute("type") || "text").toLowerCase();
    if (["checkbox", "radio", "file", "button", "submit", "reset"].includes(inputType)) return;
    typedElements.add(target);
  }, true);
  const DYNAMIC_CLASS_TOKENS = new Set([
    "on", "off",
    "active", "hover", "focus", "focused",
    "open", "opened", "close", "closed",
    "show", "shown", "hide", "hidden",
    "selected", "current", "checked", "unchecked",
    "expanded", "collapsed",
    "enter", "leave", "entering", "leaving",
    "visible", "invisible",
    "animating", "transition"
  ]);
  const DYNAMIC_CLASS_PATTERN = /(?:^|[-_])(active|hover|focus|open|close|show|hide|selected|current|checked|expanded|collapsed|visible|hidden|enter|leave|animate|transition|motion|on|off)(?:$|[-_])/i;
  const isStableToken = (value) => {
    const text = cleanText(value);
    if (!text || text.length < 2 || text.length > 80) return false;
    // uuid / hash / long timestamp-like token is usually unstable for replay
    if (/[0-9a-f]{10,}/i.test(text) || /\\d{6,}/.test(text)) return false;
    return true;
  };
  const isDynamicClassToken = (value) => {
    const text = cleanText(value).toLowerCase();
    if (!text) return true;
    if (DYNAMIC_CLASS_TOKENS.has(text)) return true;
    return DYNAMIC_CLASS_PATTERN.test(text);
  };
  const cssEscape = (value) => {
    if (window.CSS && typeof window.CSS.escape === "function") {
      return window.CSS.escape(value);
    }
    return String(value || "").replace(/([ !"#$%&'()*+,./:;<=>?@[\\\\\\]^`{|}~])/g, "\\\\$1");
  };
  const inferRole = (el) => {
    const explicit = el.getAttribute("role");
    if (explicit) return explicit;
    const tag = (el.tagName || "").toLowerCase();
    if (tag === "button") return "button";
    if (tag === "a") return "link";
    if (tag === "input") {
      const type = (el.getAttribute("type") || "text").toLowerCase();
      if (type === "checkbox") return "checkbox";
      if (type === "radio") return "radio";
      if (["submit", "button"].includes(type)) return "button";
      return "textbox";
    }
    if (tag === "select") return "combobox";
    if (tag === "textarea") return "textbox";
    return "";
  };
  const pushLocator = (locators, locatorType, locatorValue) => {
    const key = `${locatorType}::${JSON.stringify(locatorValue || {})}`;
    if (locators.some((item) => item.__key === key)) return;
    locators.push({ locatorType, locatorValue, enabled: true, __key: key });
  };
  const collectByText = (expectedText, exact = true) => {
    const value = cleanText(expectedText);
    if (!value) return [];
    return Array.from(document.querySelectorAll("body *")).filter((node) => {
      if (!(node instanceof Element)) return false;
      const text = cleanText(node.innerText || node.textContent || "");
      if (!text) return false;
      if (exact) return text === value;
      return text.includes(value);
    });
  };
  const collectByXpath = (selector) => {
    const value = String(selector || "").trim();
    if (!value) return [];
    const matches = [];
    try {
      const result = document.evaluate(value, document, null, XPathResult.ORDERED_NODE_SNAPSHOT_TYPE, null);
      for (let i = 0; i < result.snapshotLength; i += 1) {
        const node = result.snapshotItem(i);
        if (node instanceof Element) matches.push(node);
      }
    } catch (_error) {
      return [];
    }
    return matches;
  };
  const resolveLocatorMatches = (locatorType, locatorValue = {}) => {
    const type = String(locatorType || "").toLowerCase();
    const value = locatorValue && typeof locatorValue === "object" ? locatorValue : {};
    if (type === "test_id") {
      const testId = cleanText(value.testId || "");
      if (!testId) return [];
      const safeTestId = cssEscape(testId);
      return Array.from(document.querySelectorAll(`[data-testid="${safeTestId}"], [data-test="${safeTestId}"]`));
    }
    if (type === "id") {
      const id = cleanText(value.id || "");
      if (!id) return [];
      return Array.from(document.querySelectorAll(`[id="${cssEscape(id)}"]`));
    }
    if (type === "name") {
      const name = cleanText(value.name || "");
      if (!name) return [];
      return Array.from(document.querySelectorAll(`[name="${cssEscape(name)}"]`));
    }
    if (type === "css") {
      const selector = String(value.selector || "").trim();
      if (!selector) return [];
      try {
        return Array.from(document.querySelectorAll(selector));
      } catch (_error) {
        return [];
      }
    }
    if (type === "xpath") {
      return collectByXpath(value.selector);
    }
    if (type === "placeholder") {
      const placeholder = cleanText(value.text || "");
      if (!placeholder) return [];
      return Array.from(document.querySelectorAll(`[placeholder="${cssEscape(placeholder)}"]`));
    }
    if (type === "text") {
      const textValue = cleanText(value.text || "");
      const exact = value.exact !== false;
      return collectByText(textValue, exact);
    }
    if (type === "label") {
      const expected = cleanText(value.text || "");
      if (!expected) return [];
      const exact = value.exact !== false;
      return Array.from(document.querySelectorAll("input, textarea, select, button, a, [aria-label], [role]")).filter((node) => {
        if (!(node instanceof Element)) return false;
        const aria = cleanText(node.getAttribute("aria-label") || "");
        const labelText = cleanText(node.labels?.[0]?.innerText || "");
        const text = cleanText(node.innerText || node.textContent || "");
        const name = cleanText(aria || labelText || text);
        if (!name) return false;
        if (exact) return name === expected;
        return name.includes(expected);
      });
    }
    if (type === "role") {
      const role = cleanText(value.role || "").toLowerCase();
      if (!role) return [];
      const expectedName = cleanText(value.name || "");
      const exact = value.exact !== false;
      return Array.from(document.querySelectorAll("body *")).filter((node) => {
        if (!(node instanceof Element)) return false;
        if (inferRole(node) !== role) return false;
        if (!expectedName) return true;
        const aria = cleanText(node.getAttribute("aria-label") || "");
        const labelText = cleanText(node.labels?.[0]?.innerText || "");
        const text = cleanText(node.innerText || node.textContent || "");
        const name = cleanText(aria || labelText || text);
        if (!name) return false;
        if (exact) return name === expectedName;
        return name.includes(expectedName);
      });
    }
    return [];
  };
  const locateTargetIndex = (target, matches) => {
    if (!(target instanceof Element)) return -1;
    if (!Array.isArray(matches) || !matches.length) return -1;
    const exactIndex = matches.findIndex((item) => item === target);
    if (exactIndex >= 0) return exactIndex;
    const ancestorIndex = matches.findIndex((item) => item instanceof Element && item.contains(target));
    if (ancestorIndex >= 0) return ancestorIndex;
    const descendantIndex = matches.findIndex((item) => item instanceof Element && target.contains(item));
    return descendantIndex;
  };
  const analyzeLocator = (target, locatorType, locatorValue) => {
    const value = locatorValue && typeof locatorValue === "object" ? { ...locatorValue } : {};
    // 含 :has-text 的锚点选择器：原生 querySelectorAll 解析不了（Playwright 专属
    // 伪类），走 resolveAnchorSelector 的三段拆解模拟，语义与回放端一致（子串匹配）。
    const selectorText = String((value && value.selector) || "");
    const isAnchorCss = locatorType === "css" && selectorText.includes(":has-text(");
    let matches = [];
    if (isAnchorCss) {
      const anchorParsed = parseAnchorSelector(selectorText);
      matches = anchorParsed
        ? resolveAnchorSelector(anchorParsed.baseSelector, anchorParsed.anchorText, anchorParsed.descendantSelector)
        : [];
    } else {
      matches = resolveLocatorMatches(locatorType, value);
    }
    const matchCount = matches.length;
    const targetIndex = locateTargetIndex(target, matches);
    let uniqueness = "missing";
    let indexed = false;
    if (matchCount === 1 && targetIndex >= 0) {
      uniqueness = "unique";
    } else if (matchCount > 1 && targetIndex >= 0) {
      if (value.nth === undefined && value.index === undefined) {
        value.nth = targetIndex;
        indexed = true;
      } else {
        indexed = true;
      }
      uniqueness = indexed ? "indexed" : "ambiguous";
    } else if (matchCount > 1) {
      uniqueness = "ambiguous";
    }
    const usable = targetIndex >= 0 && (matchCount === 1 || indexed);
    return {
      locatorType,
      locatorValue: value,
      matchCount,
      targetIndex,
      uniqueness,
      usable
    };
  };
  // 把 "{base}:has-text(\"{text}\") {descendant}" 拆回三段（resolveAnchorSelector
  // 的逆过程），供 analyzeLocator 对锚点选择器做录制端验证。
  const parseAnchorSelector = (selector) => {
    const text = String(selector || "");
    const hasTextIdx = text.indexOf(':has-text("');
    if (hasTextIdx < 0) return null;
    const closeIdx = text.indexOf('")', hasTextIdx);
    if (closeIdx < 0) return null;
    // base 段截到 :has-text 前；锚文本在引号内；后代段在 ") 之后的剩余部分
    let baseSelector = text.slice(0, hasTextIdx).trim();
    const anchorText = text.slice(hasTextIdx + ':has-text("'.length, closeIdx);
    let descendantSelector = text.slice(closeIdx + 2).trim();
    // base 段可能以 " 祖先记号 中间层" 组合出现，取最后一个空格前的整段
    // （构建时 base 是单记号，这里兼容将来扩展的中间层写法）
    const spaceIdx = baseSelector.lastIndexOf(" ");
    if (spaceIdx >= 0) baseSelector = baseSelector.slice(spaceIdx + 1);
    if (!baseSelector || !anchorText) return null;
    return { baseSelector, anchorText, descendantSelector: descendantSelector || "" };
  };
  const cssPath = (el) => {
    if (!(el instanceof Element)) return "";
    const id = attr(el, "id");
    if (isStableToken(id)) {
      return `#${cssEscape(id)}`;
    }
    const testId = attr(el, "data-testid") || attr(el, "data-test");
    if (isStableToken(testId)) {
      return `[data-testid="${cssEscape(testId)}"]`;
    }
    const name = attr(el, "name");
    if (isStableToken(name)) {
      return `${(el.tagName || "div").toLowerCase()}[name="${cssEscape(name)}"]`;
    }
    const parts = [];
    let current = el;
    while (current && current.nodeType === 1 && parts.length < 6) {
      let part = current.tagName.toLowerCase();
      const currentId = attr(current, "id");
      if (isStableToken(currentId)) {
        part += "#" + cssEscape(currentId);
        parts.unshift(part);
        break;
      }
      const stableClass = Array.from(current.classList || []).find((item) => isStableToken(item) && !isDynamicClassToken(item));
      if (stableClass) part += "." + cssEscape(stableClass);
      const currentName = attr(current, "name");
      if (isStableToken(currentName)) part += `[name="${cssEscape(currentName)}"]`;
      const siblings = current.parentElement ? Array.from(current.parentElement.children).filter((item) => item.tagName === current.tagName) : [];
      if (siblings.length > 1) part += `:nth-of-type(${siblings.indexOf(current) + 1})`;
      parts.unshift(part);
      current = current.parentElement;
    }
    return parts.join(" > ");
  };
  // 目标元素自身的"单层 css 记号"（不含祖先链与 nth-of-type）：
  // 锚点选择器的后半段用，范围收敛交给祖先锚点，自身层保持简短稳定。
  const cssSelfToken = (el) => {
    if (!(el instanceof Element)) return "";
    const stableId = attr(el, "id");
    if (isStableToken(stableId)) return `#${cssEscape(stableId)}`;
    const testId = attr(el, "data-testid") || attr(el, "data-test");
    if (isStableToken(testId)) return `[data-testid="${cssEscape(testId)}"]`;
    const tagName = (el.tagName || "").toLowerCase();
    if (!tagName || tagName === "body" || tagName === "html") return "";
    const stableClass = Array.from(el.classList || []).find((item) => isStableToken(item) && !isDynamicClassToken(item));
    const nameAttr = attr(el, "name");
    if (isStableToken(nameAttr)) {
      return `${tagName}[name="${cssEscape(nameAttr)}"]`;
    }
    if (stableClass) {
      return `${tagName}.${cssEscape(stableClass)}`;
    }
    return tagName;
  };
  // 锚点候选文本采集：只在祖先容器自身（含其直接 label 子元素）上找
  // "字段名"类静态短文本，不深入业务内容区，避免锚到会变化的业务数据。
  const collectAnchorTexts = (ancestor) => {
    const texts = [];
    const push = (value) => {
      const t = cleanText(value);
      if (t && t.length >= 2 && t.length <= 30 && !texts.includes(t)) texts.push(t);
    };
    push(attr(ancestor, "aria-label"));
    // 直接子级 label / 字段名元素（Ant Design 表单的 label 节点）
    Array.from(ancestor.children || []).forEach((child) => {
      if (!(child instanceof Element)) return;
      const tag = (child.tagName || "").toLowerCase();
      const cls = String(child.className || "");
      if (tag === "label" || /label/i.test(cls)) push(child.innerText || child.textContent);
    });
    // 祖先容器自身的 title 属性
    push(attr(ancestor, "title"));
    return texts;
  };
  // 录制端锚点选择器验证：原生 querySelectorAll 不认识 Playwright 专属的
  // :has-text()，这里把选择器拆成"基础祖先CSS + 锚点文本 + 后代CSS"三段，
  // 用 textContent 包含匹配模拟 :has-text 语义，保证录制端验证与回放端
  // Playwright 解析行为一致（子串匹配）。
  // 后代段在命中节点内解析：优先用节点自身 querySelectorAll（Scoped 查询），
  // 不可用时退化为全量查询后按 contains 收敛，保证无头验证环境同样可跑。
  const resolveAnchorSelector = (baseSelector, anchorText, descendantSelector) => {
    let bases = [];
    try {
      bases = Array.from(document.querySelectorAll(baseSelector));
    } catch (_error) {
      return [];
    }
    const matched = bases.filter((node) => {
      if (!(node instanceof Element)) return false;
      return cleanText(node.textContent || "").includes(anchorText);
    });
    if (!descendantSelector) return matched;
    const results = [];
    matched.forEach((node) => {
      let scoped = [];
      if (typeof node.querySelectorAll === "function") {
        try {
          scoped = Array.from(node.querySelectorAll(descendantSelector));
        } catch (_error) {
          return;
        }
      } else {
        try {
          scoped = Array.from(document.querySelectorAll(descendantSelector)).filter((item) => item instanceof Element && node.contains(item));
        } catch (_error) {
          return;
        }
      }
      scoped.forEach((item) => {
        if (item instanceof Element && !results.includes(item)) results.push(item);
      });
    });
    return results;
  };
  // 从 target 向上最多 anchorMaxDepth 层找锚点：每层尝试该层的"稳定 CSS 记号
  // + 锚点文本"组合，命中数恰好为 1 且包含 target 才采纳（宁缺毋滥，不生成
  // 会点错元素的假锚点）。
  const buildAnchorSelector = (target, selfToken) => {
    // Ant Design 等 UI 库的表单控件内部嵌套普遍 4~5 层（如
    // search-form-item > item-control > ant-select > selection > rendered > input），
    // 字段名 label 挂在最外层容器上，深度上限需要覆盖到 6 层。
    const anchorMaxDepth = 6;
    let current = target.parentElement;
    for (let depth = 1; current && current.nodeType === 1 && depth <= anchorMaxDepth; depth += 1) {
      const tag = (current.tagName || "").toLowerCase();
      if (tag && tag !== "body" && tag !== "html") {
        const stableId = attr(current, "id");
        const stableClass = Array.from(current.classList || []).find((item) => isStableToken(item) && !isDynamicClassToken(item));
        // 祖先记号：优先 id，其次首个稳定 class，退化到裸标签名
        let baseSelector = "";
        if (isStableToken(stableId)) baseSelector = `#${cssEscape(stableId)}`;
        else if (stableClass) baseSelector = `${tag}.${cssEscape(stableClass)}`;
        else baseSelector = tag;
        if (baseSelector) {
          const anchorTexts = collectAnchorTexts(current);
          // 长文本优先：更长的标签文案更不容易被子串误命中（"Store Name" 优于 "Store"）
          anchorTexts.sort((a, b) => b.length - a.length);
          for (const anchorText of anchorTexts) {
            const fullSelector = `${baseSelector}:has-text("${anchorText.replace(/"/g, '\\"')}") ${selfToken}`;
            const matches = resolveAnchorSelector(baseSelector, anchorText, selfToken);
            const unique = matches.length === 1 && matches[0] === target;
            if (unique) {
              return fullSelector;
            }
          }
        }
      }
      current = current.parentElement;
    }
    return "";
  };
  const buildLocators = (el, mode = {}) => {
    const preferStableLocators = mode && mode.preferStableLocators === true;
    const locators = [];
    const id = attr(el, "id");
    const nameAttr = attr(el, "name");
    const testId = attr(el, "data-testid") || attr(el, "data-test");
    const ariaLabel = cleanText(attr(el, "aria-label"));
    const role = inferRole(el);
    const text = cleanText(el.innerText || el.textContent || "");
    const labelText = cleanText(el.labels?.[0]?.innerText || "");
    const label = cleanText(ariaLabel || labelText || "");
    const placeholder = cleanText(el.getAttribute("placeholder") || "");
    if (isStableToken(testId)) pushLocator(locators, "test_id", { testId });
    if (isStableToken(id)) pushLocator(locators, "id", { id });
    if (isStableToken(nameAttr)) pushLocator(locators, "name", { name: nameAttr });
    if (role) {
      const roleValue = { role };
      if (preferStableLocators) {
        if (ariaLabel) roleValue.name = ariaLabel;
        else if (labelText && labelText !== text) roleValue.name = labelText;
      } else if (text) roleValue.name = text;
      else if (label) roleValue.name = label;
      pushLocator(locators, "role", roleValue);
    }
    if (label) pushLocator(locators, "label", { text: label, exact: true });
    if (placeholder) pushLocator(locators, "placeholder", { text: placeholder, exact: true });
    if (!preferStableLocators && text && text.length <= 80) pushLocator(locators, "text", { text, exact: true });
    const css = cssPath(el);
    if (css) pushLocator(locators, "css", { selector: css });
    if (preferStableLocators && !locators.length && text && text.length <= 80) {
      pushLocator(locators, "text", { text, exact: true });
    }
    let analyzed = locators.map((item, index) => ({
      ...analyzeLocator(el, item.locatorType, item.locatorValue),
      sourcePriority: index
    }));
    // 锚点定位器：仅当常规候选里没有任何"唯一命中"（回放将依赖 nth 序号兜底，
    // 页面结构一变就会点错）时，才尝试从祖先容器上找"字段名/标签"类静态文本
    // 做语义锚点，生成 "{祖先CSS}:has-text(\"{锚点文本}\") {目标自身CSS}" 形态
    // 的 css 候选，让回放按业务语义收敛范围而不是按位置序号碰运气。
    const hasUnique = analyzed.some((item) => item.usable && item.uniqueness === "unique");
    if (!hasUnique) {
      const cssSelfPart = cssSelfToken(el);
      if (cssSelfPart) {
        const anchorSelector = buildAnchorSelector(el, cssSelfPart);
        if (anchorSelector) {
          pushLocator(locators, "css", { selector: anchorSelector });
          analyzed = locators.map((item, index) => ({
            ...analyzeLocator(el, item.locatorType, item.locatorValue),
            sourcePriority: index
          }));
        }
      }
    }
    analyzed.sort((a, b) => {
      const scoreA = a.usable ? (a.uniqueness === "unique" ? 0 : 1) : 2;
      const scoreB = b.usable ? (b.uniqueness === "unique" ? 0 : 1) : 2;
      if (scoreA !== scoreB) return scoreA - scoreB;
      return a.sourcePriority - b.sourcePriority;
    });
    return analyzed.map((item, index) => ({
      locatorType: item.locatorType,
      locatorValue: item.locatorValue,
      priority: index,
      enabled: true,
      matchCount: item.matchCount,
      targetIndex: item.targetIndex,
      uniqueness: item.uniqueness
    }));
  };
  const buildSnapshot = (el, mode = {}) => ({
    elementText: cleanText(el.innerText || el.textContent || ""),
    context: { pageUrl: window.location.href, frameUrl: window.location.href, frameChain: [], shadowChain: [] },
    locators: buildLocators(el, mode)
  });
  const emit = (payload) => {
    if (window.__qtrRecordActive__ === false) {
      return;
    }
    if (typeof window.__qtrRecordEvent === "function") {
      window.__qtrRecordEvent(payload);
    }
  };
  const resolveClickTarget = (event) => {
    if (!event) return null;
    if (event.target instanceof Element) return event.target;
    const parentElement = event.target && event.target.parentElement;
    return parentElement instanceof Element ? parentElement : null;
  };
  const toPositiveInt = (value) => {
    const numberValue = Number(value);
    if (!Number.isFinite(numberValue)) return 0;
    const roundedValue = Math.round(numberValue);
    return roundedValue > 0 ? roundedValue : 0;
  };
  const readWindowMetrics = () => ({
    innerWidth: toPositiveInt(window.innerWidth),
    innerHeight: toPositiveInt(window.innerHeight),
    outerWidth: toPositiveInt(window.outerWidth),
    outerHeight: toPositiveInt(window.outerHeight),
    availWidth: toPositiveInt((window.screen && window.screen.availWidth) || 0),
    availHeight: toPositiveInt((window.screen && window.screen.availHeight) || 0),
    screenWidth: toPositiveInt((window.screen && window.screen.width) || 0),
    screenHeight: toPositiveInt((window.screen && window.screen.height) || 0)
  });
  const resolveWindowResizeDebounceMs = () => {
    const candidate = Number(options.windowResizeDebounceMs ?? options.window_resize_debounce_ms ?? 450);
    if (!Number.isFinite(candidate)) return 450;
    return Math.max(120, Math.min(Math.round(candidate), 5000));
  };
  const resolveWindowResizeIgnoreMs = () => {
    const candidate = Number(options.windowResizeIgnoreInitialMs ?? options.window_resize_ignore_initial_ms ?? 1000);
    if (!Number.isFinite(candidate)) return 1000;
    return Math.max(0, Math.min(Math.round(candidate), 10000));
  };
  const isTopLevelWindow = (() => {
    try {
      return window.top === window;
    } catch (_error) {
      return true;
    }
  })();
  const captureWindowResize = isTopLevelWindow
    && options.captureWindowResize !== false
    && options.capture_window_resize !== false;
  const windowResizeDebounceMs = resolveWindowResizeDebounceMs();
  const windowResizeIgnoreMs = resolveWindowResizeIgnoreMs();
  const windowCaptureStartedAt = Date.now();
  let windowResizeTimer = null;
  let lastWindowStepSignature = "";
  // 文件上传占位步骤的 fileKey 自增序号，仅用于生成编辑阶段可修改的占位键
  let fileKeySeq = 0;
  const isNearScreenBounds = (value, target, tolerance = 20) => {
    if (!value || !target) return false;
    return Math.abs(value - target) <= tolerance || value > target;
  };
  const isLikelyMaximized = (metrics) => {
    const targetWidth = metrics.availWidth || metrics.screenWidth || 0;
    const targetHeight = metrics.availHeight || metrics.screenHeight || 0;
    if (!targetWidth || !targetHeight) return false;
    const widthMatched = isNearScreenBounds(metrics.outerWidth, targetWidth)
      || isNearScreenBounds(metrics.innerWidth, targetWidth);
    const heightMatched = isNearScreenBounds(metrics.outerHeight, targetHeight)
      || isNearScreenBounds(metrics.innerHeight, targetHeight);
    return widthMatched && heightMatched;
  };
  const signatureFromWindowAction = (actionType, params = {}) => {
    if (actionType === "window_maximize") return "window_maximize";
    return `set_window_size:${toPositiveInt(params.width)}x${toPositiveInt(params.height)}`;
  };
  const buildWindowResizePayload = (eventType) => {
    const metrics = readWindowMetrics();
    const width = metrics.innerWidth;
    const height = metrics.innerHeight;
    if (!width || !height) return null;
    const maximized = isLikelyMaximized(metrics);
    if (maximized) {
      return {
        signature: signatureFromWindowAction("window_maximize"),
        payload: {
          stepName: "窗口最大化",
          actionType: "window_maximize",
          params: {},
          assertions: [],
          rawEvent: { eventType, windowMetrics: metrics },
          targetSnapshot: null
        }
      };
    }
    return {
      signature: signatureFromWindowAction("set_window_size", { width, height }),
      payload: {
        stepName: `设置窗口尺寸 ${width}x${height}`,
        actionType: "set_window_size",
        params: { width, height },
        assertions: [],
        rawEvent: { eventType, windowMetrics: metrics },
        targetSnapshot: null
      }
    };
  };
  const emitWindowResizeStep = (eventType) => {
    if (!captureWindowResize) return;
    if (Date.now() - windowCaptureStartedAt < windowResizeIgnoreMs) return;
    const resizeEvent = buildWindowResizePayload(eventType);
    if (!resizeEvent) return;
    if (resizeEvent.signature === lastWindowStepSignature) return;
    lastWindowStepSignature = resizeEvent.signature;
    emit(resizeEvent.payload);
  };
  const scheduleWindowResizeStep = (eventType) => {
    if (!captureWindowResize) return;
    if (windowResizeTimer !== null) {
      clearTimeout(windowResizeTimer);
    }
    windowResizeTimer = window.setTimeout(() => {
      windowResizeTimer = null;
      emitWindowResizeStep(eventType);
    }, windowResizeDebounceMs);
  };
  if (captureWindowResize) {
    const initialWindowEvent = buildWindowResizePayload("window_initial_snapshot");
    if (initialWindowEvent) {
      lastWindowStepSignature = initialWindowEvent.signature;
    }
    window.addEventListener("resize", () => {
      scheduleWindowResizeStep("window_resize");
    }, true);
  }
  document.addEventListener("click", (event) => {
    // 下拉点选去重：click 与 mouseup 待定记录指向同一结果项时，仅消费待定记录
    // （防止兜底定时器补发重复步骤），随后继续走正常 click 记录流程；
    // 定制版 Chosen click 根本不派发，此分支不执行，由 mouseup 兜底定时器补发。
    if (pendingResultClick) {
      if (isSameResultClick(event, pendingResultClick)) {
        pendingResultClick = null;
      } else if (Date.now() - pendingResultClick.at > 500) {
        // click 指向其他元素：丢弃过期待定记录，按普通点击继续
        pendingResultClick = null;
      }
    }
    const target = resolveClickTarget(event);
    if (!target) return;
    const text = cleanText(target.innerText || target.textContent || "");
    if (quickAssertPickEnabled && isQuickAssertEvent(event)) {
      event.preventDefault();
      event.stopPropagation();
        emit({
          stepName: text
            ? (attachAssertToPreviousStep ? `为上一步追加断言 文本包含 ${text}` : `断言文本包含 ${text}`)
            : (attachAssertToPreviousStep ? "为上一步追加断言 元素可见" : "断言元素可见"),
        actionType: text ? "assert_text_contains" : "wait_visible",
        params: text ? { expected: text } : {},
        assertions: [],
        rawEvent: {
          eventType: attachAssertToPreviousStep ? "assert_pick_attach_prev" : "assert_pick",
          trigger: "alt_click",
          tagName: target.tagName,
          assertionAttachMode,
          attachToPreviousStep: attachAssertToPreviousStep
        },
        targetSnapshot: buildSnapshot(target, { preferStableLocators: true })
      });
      return;
    }
    if (autoAssertTextOnClick && text) {
      emit({
        stepName: `断言文本包含 ${text}`,
        actionType: "assert_text_contains",
        params: { expected: text },
        assertions: [],
        rawEvent: { eventType: "auto_assert_before_click", tagName: target.tagName },
        targetSnapshot: buildSnapshot(target)
      });
    }
    emit({
      stepName: text ? `点击 ${text}` : "点击元素",
      actionType: "click",
      params: {},
      assertions: [],
      rawEvent: { eventType: "click", tagName: target.tagName },
      targetSnapshot: buildSnapshot(target)
    });
  }, true);
  // Chosen.js 下拉点选兼容：站点定制版 Chosen 在点选结果项（li.active-result）时，
  // mouseup 处理器会立即移除并重建结果项 DOM 且对事件 preventDefault，导致浏览器
  // 根本不派发 click（真机探针实测：mouseup 冒泡末尾 target 已 connected:false 且
  // defaultPrevented:true，click 事件序列中不存在），仅监听 click 的录制器会永久
  // 丢失"选择下拉项"步骤。标准 Chosen（click 正常派发）与定制版需要统一兼容：
  // 在 mouseup capture 阶段（此刻目标元素尚在 DOM 中）记录待定点击，click 随后
  // 正常到达则由去重窗口跳过（标准版只记一次），未到达则延迟兜底补发一条 click。
  let pendingResultClick = null;
  const findResultElement = (el) => {
    let node = el instanceof Element ? el : null;
    while (node) {
      if (node.classList && typeof node.classList.contains === "function"
        && node.classList.contains("active-result")) return node;
      node = node.parentElement;
    }
    return null;
  };
  const isSameResultClick = (event, pending) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return false;
    // click 派发时结果项可能已被 Chosen 重建（active-result 类被移除/替换），
    // 不能再用 classList 找回；直接比对 click 目标文本与 mouseup 时保存的文本。
    // 目标内部子元素（如 <em> 高亮片段）会向上取到结果项容器，用其文本或父链文本兜底。
    const pendingText = cleanText(pending.elementText);
    if (!pendingText) return false;
    let node = target;
    for (let depth = 0; node && depth < 4; depth += 1) {
      const currentText = cleanText(node.innerText || node.textContent || "");
      if (currentText === pendingText) return true;
      node = node.parentElement;
    }
    return false;
  };
  const emitResultClickStep = (pending, eventType) => {
    const text = cleanText(pending.elementText);
    emit({
      stepName: text ? `选择下拉项 ${text}` : "选择下拉项",
      actionType: "click",
      params: {},
      assertions: [],
      rawEvent: { eventType, tagName: pending.tagName, trigger: "chosen_result_pick" },
      targetSnapshot: pending.snapshot
    });
  };
  document.addEventListener("mouseup", (event) => {
    // Alt+点击是断言拾取，不属于下拉点选
    if (isQuickAssertEvent(event)) return;
    const resultEl = findResultElement(event.target instanceof Element ? event.target : null);
    if (!resultEl) return;
    pendingResultClick = {
      elementText: resultEl.innerText || resultEl.textContent || "",
      tagName: resultEl.tagName,
      snapshot: buildSnapshot(resultEl, { preferStableLocators: true }),
      at: Date.now()
    };
    // click 正常派发时该监听会消费待定记录；定时器触发时待定记录仍在，
    // 说明 click 被吞（定制版 Chosen），兜底补发一条下拉点选步骤。
    // 去重完全依赖 click 分支将 pendingResultClick 置空，此处不再做时间阈值判断，
    // 避免定时器提前触发时误拦兜底。
    window.setTimeout(() => {
      if (pendingResultClick) {
        emitResultClickStep(pendingResultClick, "mouseup");
        pendingResultClick = null;
      }
    }, 80);
  }, true);
  document.addEventListener("change", (event) => {
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    const tag = (target.tagName || "").toLowerCase();
    if (tag === "input") {
      const type = (target.getAttribute("type") || "text").toLowerCase();
      // 文件选择：浏览器原生弹窗由人工操作完成（录制不拦截），这里只记录占位步骤。
      // 定位器直接指向 input 本身，回放时由 upload_file 动作 set_input_files 赋值，
      // 编辑阶段只需绑定文件资源或 Agent 受控目录文件，无需修改定位元素。
      // 注意 file input 的 value 是 fakepath 假路径，绝不能落进 fill 分支。
      if (type === "file") {
        const pickedFiles = Array.from(target.files || []);
        const pickedNames = pickedFiles.map((item) => (item && item.name) || "").filter(Boolean);
        fileKeySeq += 1;
        emit({
          stepName: pickedNames.length ? `上传文件 ${pickedNames.join("、")}` : "上传文件",
          actionType: "upload_file",
          params: {
            fileKey: `file_${fileKeySeq}`,
            multiple: pickedFiles.length > 1,
            fileNames: pickedNames
          },
          assertions: [],
          rawEvent: { eventType: "change", tagName: target.tagName, fileCount: pickedFiles.length },
          targetSnapshot: buildSnapshot(target, { preferStableLocators: true })
        });
        return;
      }
      if (["checkbox", "radio"].includes(type)) {
        emit({
          stepName: target.checked ? "勾选元素" : "取消勾选元素",
          actionType: target.checked ? "check" : "uncheck",
          params: {},
          assertions: [],
          rawEvent: { eventType: "change", tagName: target.tagName },
          targetSnapshot: buildSnapshot(target)
        });
        return;
      }
      // 键入与赋值区分：change 前该元素有过真实 keydown 即为用户逐键输入 → type_text
      // （回放逐字符触发键盘事件链，Chosen 等控件依赖）；否则记 fill（粘贴/自动填充）。
      const typed = typedElements.has(target);
      emit({
        stepName: typed ? "逐键输入文本" : "填写输入框",
        actionType: typed ? "type_text" : "fill",
        params: typed ? { text: target.value || "" } : { value: target.value || "" },
        assertions: [],
        rawEvent: {
          eventType: "change",
          tagName: target.tagName,
          inputMode: typed ? "type_text" : "fill"
        },
        targetSnapshot: buildSnapshot(target)
      });
      return;
    }
    if (tag === "textarea") {
      const typed = typedElements.has(target);
      emit({
        stepName: typed ? "逐键输入文本" : "填写文本域",
        actionType: typed ? "type_text" : "fill",
        params: typed ? { text: target.value || "" } : { value: target.value || "" },
        assertions: [],
        rawEvent: {
          eventType: "change",
          tagName: target.tagName,
          inputMode: typed ? "type_text" : "fill"
        },
        targetSnapshot: buildSnapshot(target)
      });
      return;
    }
    if (tag === "select") {
      const values = Array.from(target.selectedOptions || []).map((item) => item.value || item.label || "");
      emit({
        stepName: "选择下拉项",
        actionType: "select_option",
        params: { values },
        assertions: [],
        rawEvent: { eventType: "change", tagName: target.tagName },
        targetSnapshot: buildSnapshot(target)
      });
    }
  }, true);
  document.addEventListener("keydown", (event) => {
    if (event.key !== "Enter") return;
    const target = event.target instanceof Element ? event.target : null;
    if (!target) return;
    emit({
      stepName: "键盘按下 Enter",
      actionType: "press",
      params: { key: "Enter" },
      assertions: [],
      rawEvent: { eventType: "keydown", key: "Enter" },
      targetSnapshot: buildSnapshot(target)
    });
  }, true);
})();
"""


def _as_dict(data: Any) -> dict[str, Any]:
    if isinstance(data, dict):
        return data
    return {}


def _as_list(data: Any) -> list[Any]:
    if isinstance(data, list):
        return data
    return []


def _as_int(value: Any, default: int = 0) -> int:
    try:
        return int(value)
    except Exception:
        return default


def _as_bool(value: Any, default: bool = False) -> bool:
    if value is None:
        return default
    if isinstance(value, bool):
        return value
    if isinstance(value, (int, float)):
        return value != 0
    normalized = str(value).strip().lower()
    if normalized in {"1", "true", "yes", "on", "enabled"}:
        return True
    if normalized in {"0", "false", "no", "off", "disabled"}:
        return False
    return default


def _resolve_manual_login_gate(runtime_options: dict[str, Any]) -> tuple[bool, int]:
    """解析手动登录闸门配置，统一支持驼峰/下划线命名。"""
    enabled_candidates = [
        runtime_options.get("manualLoginEnabled"),
        runtime_options.get("manual_login_enabled"),
        runtime_options.get("manualLoginGate"),
        runtime_options.get("manual_login_gate"),
        runtime_options.get("waitForManualLogin"),
        runtime_options.get("wait_for_manual_login"),
    ]
    enabled = False
    for candidate in enabled_candidates:
        if candidate not in (None, ""):
            enabled = _as_bool(candidate, False)
            break

    wait_candidates = [
        runtime_options.get("manualLoginWaitSec"),
        runtime_options.get("manual_login_wait_sec"),
        runtime_options.get("manualLoginTimeoutSec"),
        runtime_options.get("manual_login_timeout_sec"),
        runtime_options.get("manualLoginWaitSeconds"),
        runtime_options.get("manual_login_wait_seconds"),
    ]
    wait_sec = 120
    for candidate in wait_candidates:
        if candidate not in (None, ""):
            wait_sec = _as_int(candidate, 120)
            break
    wait_sec = max(0, min(wait_sec, 3600))
    return enabled, wait_sec


def _resolve_manual_login_require_confirm(runtime_options: dict[str, Any]) -> bool:
    """解析手动登录是否需要显式确认继续。"""
    candidates = [
        runtime_options.get("manualLoginRequireConfirm"),
        runtime_options.get("manual_login_require_confirm"),
        runtime_options.get("manualLoginNeedConfirm"),
        runtime_options.get("manual_login_need_confirm"),
    ]
    for candidate in candidates:
        if candidate not in (None, ""):
            return _as_bool(candidate, False)
    return False


async def _wait_manual_login_if_needed(
    page: Any,
    runtime_options: dict[str, Any],
    *,
    stage: str,
) -> dict[str, Any]:
    """在执行/录制前为手动登录预留等待窗口。"""
    enabled, wait_sec = _resolve_manual_login_gate(runtime_options)
    gate_result: dict[str, Any] = {
        "enabled": enabled,
        "waitSec": wait_sec,
        "stage": stage,
        "waitedSec": 0,
    }
    try:
        gate_result["pageUrl"] = str(getattr(page, "url", "") or "")
    except Exception:
        gate_result["pageUrl"] = ""
    if not enabled or wait_sec <= 0:
        return gate_result

    logger.info(
        f"[manual-login-gate] stage={stage}, wait_sec={wait_sec}, page={gate_result.get('pageUrl')}"
    )
    started_at = time.time()
    await asyncio.sleep(wait_sec)
    gate_result["waitedSec"] = max(0, int(round(time.time() - started_at)))
    return gate_result


def _resolve_runtime_settings(
    case_data: dict[str, Any], runtime_options: dict[str, Any]
) -> dict[str, Any]:
    """合并用例运行时配置，并按状态来源策略清理 session/cookie 相关字段。"""
    runtime_overrides = _as_dict(
        runtime_options.get("runtimeOverrides")
        or runtime_options.get("runtime_overrides")
    )
    case_runtime_settings = _as_dict(
        case_data.get("runtimeSettings") or case_data.get("runtime_settings")
    )
    merged = {
        **case_runtime_settings,
        **runtime_overrides,
        **runtime_options,
    }
    return _apply_state_source_runtime_policy(merged, runtime_options)


_LEGACY_STATE_ID_KEYS = (
    "browserSessionId",
    "browser_session_id",
    "persistContextSessionId",
    "persist_context_session_id",
    "sessionProfileId",
    "session_profile_id",
    "runtimeProfileId",
    "runtime_profile_id",
    "cookieProfileId",
    "cookie_profile_id",
)


def _drop_runtime_keys(runtime_settings: dict[str, Any], keys: tuple[str, ...]) -> None:
    """从运行时配置中移除指定字段。"""
    for key in keys:
        runtime_settings.pop(key, None)


def _normalize_state_source_type(value: Any) -> str:
    """标准化状态来源类型，仅保留 credential/none。"""
    normalized = str(value or "").strip().lower()
    if normalized == "credential":
        return normalized
    return "none"


def _resolve_state_source_type(
    runtime_options: dict[str, Any],
    *,
    fallback_runtime: dict[str, Any] | None = None,
) -> str:
    """解析状态来源类型，仅接受统一凭证绑定。"""
    for source in (runtime_options, fallback_runtime or {}):
        normalized = _normalize_state_source_type(
            source.get("stateSourceType") or source.get("state_source_type")
        )
        if normalized == "credential":
            return normalized
        if str(source.get("credentialBindingId") or source.get("credential_binding_id") or "").strip():
            return "credential"
    return "none"


def _apply_state_source_runtime_policy(
    merged_runtime: dict[str, Any],
    runtime_options: dict[str, Any],
) -> dict[str, Any]:
    """移除旧 Session/Profile 字段，保留统一凭证和独立本地缓存配置。"""
    runtime_settings = dict(merged_runtime or {})
    state_source_type = _resolve_state_source_type(
        runtime_options, fallback_runtime=runtime_settings
    )
    _drop_runtime_keys(runtime_settings, _LEGACY_STATE_ID_KEYS)
    runtime_settings["stateSourceType"] = state_source_type
    return runtime_settings


def _resolve_persist_context_settings(
    runtime_options: dict[str, Any],
) -> tuple[bool, str]:
    """解析是否启用浏览器状态保留，以及状态作用域键。"""
    enabled_candidates = [
        runtime_options.get("persistContextEnabled"),
        runtime_options.get("persist_context_enabled"),
        runtime_options.get("preserveBrowserContext"),
        runtime_options.get("preserve_browser_context"),
        runtime_options.get("keepBrowserCache"),
        runtime_options.get("keep_browser_cache"),
    ]
    enabled = False
    for candidate in enabled_candidates:
        if candidate not in (None, ""):
            enabled = _as_bool(candidate, False)
            break

    key_candidates = [
        runtime_options.get("persistContextKey"),
        runtime_options.get("persist_context_key"),
        runtime_options.get("preserveContextKey"),
        runtime_options.get("preserve_context_key"),
    ]
    scope_key = ""
    for candidate in key_candidates:
        text = str(candidate or "").strip()
        if text:
            scope_key = text
            break
    return enabled, scope_key


def _attach_runtime_persist_debug(
    runtime_debug: dict[str, Any],
    runtime_options: dict[str, Any],
    *,
    browser_name: str,
    persist_enabled: bool,
    context_state_path: Path | None = None,
) -> None:
    """补齐 runtimeDebug 中与浏览器状态同步相关的字段。"""
    runtime_debug["stateSourceType"] = _resolve_state_source_type(runtime_options)
    _, persist_context_key = _resolve_persist_context_settings(runtime_options)
    runtime_debug["credentialBindingId"] = str(runtime_options.get("credentialBindingId") or runtime_options.get("credential_binding_id") or "").strip()
    runtime_debug["persistContextKey"] = persist_context_key
    runtime_debug["persistContextEnabled"] = bool(persist_enabled)
    runtime_debug["persistContextHosts"] = _resolve_persist_context_hosts(
        runtime_options
    )
    runtime_debug["browserName"] = str(browser_name or "").strip().lower()
    if context_state_path is not None:
        runtime_debug["persistContextPath"] = str(context_state_path)
    else:
        runtime_debug.setdefault("persistContextPath", "")


async def _append_persist_final_state_for_sync(
    runtime_debug: dict[str, Any],
    context: Any,
    runtime_options: dict[str, Any],
    *,
    persist_enabled: bool,
) -> None:
    """在结束事件前附加最终 storage_state，供显式创建统一凭证使用。"""
    if context is None:
        return
    try:
        storage_state = await _capture_storage_state_payload(context)
        persist_hosts = _resolve_persist_context_hosts(runtime_options)
        final_state = (
            _filter_storage_state_payload(storage_state, persist_hosts)
            if persist_hosts
            else storage_state
        )
        runtime_debug["persistContextFinalState"] = final_state
    except Exception as exc:
        logger.debug(f"采集最终浏览器状态失败: {exc}")


def _normalize_persist_context_hosts(raw_value: Any) -> list[str]:
    """标准化保留浏览器状态的域名匹配列表。"""
    values: list[str] = []
    if isinstance(raw_value, list):
        values = [str(item or "").strip().lower() for item in raw_value]
    elif isinstance(raw_value, str):
        values = [item.strip().lower() for item in re.split(r"[,\n;]+", raw_value)]
    elif raw_value not in (None, ""):
        values = [str(raw_value).strip().lower()]
    result: list[str] = []
    seen: set[str] = set()
    for item in values:
        if not item:
            continue
        normalized = item
        if "://" in normalized:
            normalized = _host_from_url(normalized)
        normalized = normalized.strip().lstrip(".")
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return result


def _resolve_persist_context_hosts(runtime_options: dict[str, Any]) -> list[str]:
    """解析本次持久化需要保留的域名列表；空列表表示全域持久化。"""
    for key in (
        "persistContextHosts",
        "persist_context_hosts",
        "persistContextHostPatterns",
        "persist_context_host_patterns",
    ):
        value = runtime_options.get(key)
        hosts = _normalize_persist_context_hosts(value)
        if hosts:
            return hosts

    _, scope_key = _resolve_persist_context_settings(runtime_options)
    if not scope_key:
        return []
    scope_key_lower = scope_key.lower()
    raw_scopes = runtime_options.get("persistContextScopes")
    if raw_scopes is None:
        raw_scopes = runtime_options.get("persist_context_scopes")
    for raw_item in _as_list(raw_scopes):
        item = _as_dict(raw_item)
        if not item:
            continue
        item_key = str(
            item.get("key")
            or item.get("scopeKey")
            or item.get("scope_key")
            or item.get("persistContextKey")
            or item.get("persist_context_key")
            or ""
        ).strip()
        if not item_key or item_key.lower() != scope_key_lower:
            continue
        if item.get("enabled") is False:
            return []
        hosts = _normalize_persist_context_hosts(
            item.get("hostPatterns")
            if item.get("hostPatterns") is not None
            else item.get("host_patterns")
        )
        if hosts:
            return hosts
        return _normalize_persist_context_hosts(item.get("host") or item.get("domain"))
    return []


def _host_matches_persist_hosts(host: str, hosts: list[str]) -> bool:
    if not hosts:
        return True
    host_text = str(host or "").strip().lower().lstrip(".")
    if not host_text:
        return False
    for raw_pattern in hosts:
        pattern = str(raw_pattern or "").strip().lower().lstrip(".")
        if not pattern:
            continue
        if pattern in {"*", "all"}:
            return True
        if pattern.startswith("*."):
            suffix = pattern[2:]
            if suffix and (host_text == suffix or host_text.endswith(f".{suffix}")):
                return True
            continue
        if "*" in pattern:
            regex = "^" + re.escape(pattern).replace(r"\*", ".*") + "$"
            if re.match(regex, host_text):
                return True
            continue
        # 兼容父域 cookie：规则为子域时，允许匹配其父域（例如 pattern=test.a.com, host=a.com）。
        if pattern.endswith(f".{host_text}"):
            return True
        if host_text == pattern or host_text.endswith(f".{pattern}"):
            return True
    return False


def _extract_cookie_host(cookie_item: dict[str, Any]) -> str:
    """提取 cookie 的有效 host，优先 domain，其次 url。"""
    domain = str(cookie_item.get("domain") or "").strip().lower().lstrip(".")
    if domain:
        if "://" in domain:
            parsed = _host_from_url(domain)
            if parsed:
                return parsed
        return domain.split(":")[0]
    cookie_url = str(cookie_item.get("url") or "").strip()
    return _host_from_url(cookie_url)


async def _capture_storage_state_payload(context: Any) -> dict[str, Any]:
    """抓取完整 storage_state，优先包含 indexedDB。"""
    try:
        return await context.storage_state(indexed_db=True)
    except TypeError:
        return await context.storage_state()


async def _save_storage_state_payload(context: Any, state_path: Path) -> None:
    """保存完整 storage_state 到目标文件，优先包含 indexedDB。"""
    try:
        await context.storage_state(path=str(state_path), indexed_db=True)
    except TypeError:
        await context.storage_state(path=str(state_path))


def _filter_storage_state_payload(
    storage_state: dict[str, Any], hosts: list[str]
) -> dict[str, Any]:
    """按域名过滤 storage_state（cookies + origins）。"""
    if not hosts:
        return storage_state
    cookies = []
    for raw_cookie in _as_list(storage_state.get("cookies")):
        cookie_item = _as_dict(raw_cookie)
        if not cookie_item:
            continue
        if _host_matches_persist_hosts(_extract_cookie_host(cookie_item), hosts):
            cookies.append(cookie_item)

    origins = []
    for raw_origin in _as_list(storage_state.get("origins")):
        origin_item = _as_dict(raw_origin)
        if not origin_item:
            continue
        origin = str(origin_item.get("origin") or "").strip()
        if _host_matches_persist_hosts(_host_from_url(origin), hosts):
            origins.append(origin_item)
    return {"cookies": cookies, "origins": origins}


def _resolve_reuse_retained_session_id(runtime_options: dict[str, Any]) -> str:
    """解析跨用例复用浏览器会话ID。"""
    candidates = [
        runtime_options.get("reuseRetainedSessionId"),
        runtime_options.get("reuse_retained_session_id"),
        runtime_options.get("retainedSessionId"),
        runtime_options.get("retained_session_id"),
    ]
    for candidate in candidates:
        session_id = str(candidate or "").strip()
        if session_id:
            return session_id
    return ""


def _build_context_state_path(
    runtime_options: dict[str, Any],
    *,
    browser_name: str,
    start_url: str,
    default_scope: str = "",
) -> Path | None:
    """生成上下文状态文件路径，用于跨次执行保留 Cookie/LocalStorage。"""
    persist_enabled, scope_key = _resolve_persist_context_settings(runtime_options)
    if not persist_enabled:
        return None

    credential_binding_id = str(runtime_options.get("credentialBindingId") or runtime_options.get("credential_binding_id") or "").strip()
    target_host = _host_from_url(start_url)
    raw_scope = (
        scope_key or credential_binding_id or default_scope or target_host or "default"
    )
    safe_scope = re.sub(r"[^a-zA-Z0-9_.-]+", "_", raw_scope).strip("._-")
    if not safe_scope:
        safe_scope = "default"

    safe_browser = (
        re.sub(r"[^a-zA-Z0-9_.-]+", "_", str(browser_name or "chromium")).strip("._-")
        or "chromium"
    )
    storage_dir = (
        Path(__file__).resolve().parents[1]
        / "storage"
        / "runtime"
        / "web-context-state"
    )
    return storage_dir / f"{safe_scope}.{safe_browser}.json"


def _normalize_seed_storage_state(raw_state: Any) -> dict[str, Any]:
    """标准化外部注入的storage_state，仅保留 cookies/origins。"""
    state_value = raw_state
    if isinstance(raw_state, str):
        text = raw_state.strip()
        if text:
            try:
                state_value = json.loads(text)
            except Exception:
                state_value = {}
    state = _as_dict(state_value)
    cookies = []
    for item in _as_list(state.get("cookies")):
        cookie_item = _as_dict(item)
        if cookie_item:
            cookies.append(cookie_item)
    origins = []
    for item in _as_list(state.get("origins")):
        origin_item = _as_dict(item)
        if origin_item:
            origins.append(origin_item)
    return {
        "cookies": cookies,
        "origins": origins,
    }


def _resolve_seed_storage_state(runtime_options: dict[str, Any]) -> dict[str, Any]:
    """解析本次执行用于初始化上下文的storage_state。"""
    candidates = (
        runtime_options.get("persistContextSeedState"),
        runtime_options.get("persist_context_seed_state"),
        runtime_options.get("persistContextSeedStorageState"),
        runtime_options.get("persist_context_seed_storage_state"),
    )
    for candidate in candidates:
        if candidate in (None, ""):
            continue
        normalized = _normalize_seed_storage_state(candidate)
        if normalized.get("cookies") or normalized.get("origins"):
            return normalized
    return {}


def _seed_context_state_file_if_needed(
    runtime_options: dict[str, Any], state_path: Path | None
) -> None:
    """使用运行时下发的seed state初始化本地状态文件。

    默认仅当本地状态文件不存在时写入（保留历史登录态）；运行参数
    forceRefreshSeedState=true 时强制覆写，用于多凭证合并登录态或
    凭证更新后让新 seed 生效。
    """
    if state_path is None:
        return
    force_refresh = bool(
        runtime_options.get("forceRefreshSeedState")
        or runtime_options.get("force_refresh_seed_state")
    )
    if not force_refresh and state_path.exists():
        return
    seed_state = _resolve_seed_storage_state(runtime_options)
    if not seed_state:
        return
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        state_path.write_text(
            json.dumps(seed_state, ensure_ascii=False), encoding="utf-8"
        )
    except Exception as exc:
        logger.debug(f"写入浏览器上下文seed state失败: {exc}")


async def _create_browser_context(
    browser: Any,
    *,
    runtime_options: dict[str, Any],
    browser_name: str,
    start_url: str,
    default_scope: str = "",
) -> tuple[Any, Path | None]:
    """根据运行配置创建 BrowserContext（可选恢复历史状态）。"""
    state_path = _build_context_state_path(
        runtime_options,
        browser_name=browser_name,
        start_url=start_url,
        default_scope=default_scope,
    )
    context_kwargs: dict[str, Any] = {"ignore_https_errors": True}
    # 关闭固定 viewport，避免用户手动调整窗口后页面内容尺寸不变。
    context_kwargs["no_viewport"] = True
    seed_state = _resolve_seed_storage_state(runtime_options)
    _seed_context_state_file_if_needed(runtime_options, state_path)
    if state_path is not None and state_path.exists():
        context_kwargs["storage_state"] = str(state_path)
    elif seed_state:
        # 当未启用“保留浏览器状态”时，仍允许使用一次性 session/cookie 初始状态。
        context_kwargs["storage_state"] = seed_state
    context = await browser.new_context(**context_kwargs)
    return context, state_path


async def _save_context_state_if_needed(
    context: Any,
    state_path: Path | None,
    runtime_options: dict[str, Any] | None = None,
) -> None:
    """在关闭上下文前落盘状态，便于下次恢复登录态。"""
    if context is None or state_path is None:
        return
    try:
        state_path.parent.mkdir(parents=True, exist_ok=True)
        effective_runtime = runtime_options if isinstance(runtime_options, dict) else {}
        persist_hosts = _resolve_persist_context_hosts(effective_runtime)
        if persist_hosts:
            storage_state = await _capture_storage_state_payload(context)
            filtered_state = _filter_storage_state_payload(storage_state, persist_hosts)
            state_path.write_text(
                json.dumps(filtered_state, ensure_ascii=False), encoding="utf-8"
            )
        else:
            await _save_storage_state_payload(context, state_path)
    except Exception as exc:
        logger.debug(f"保存浏览器上下文状态失败: {exc}")


def _step_timeout_ms(
    step: dict[str, Any], runtime_options: dict[str, Any], case_data: dict[str, Any]
) -> int:
    params = _as_dict(step.get("params"))
    case_runtime = _as_dict(
        case_data.get("runtimeSettings") or case_data.get("runtime_settings")
    )
    candidates = [
        # 运行级强制覆盖（stepParamApplyMode=force 时由服务端下发），优先于步骤自身配置。
        runtime_options.get("stepTimeoutOverride"),
        runtime_options.get("step_timeout_override"),
        step.get("timeoutMs"),
        step.get("timeout_ms"),
        params.get("timeoutMs"),
        params.get("timeout_ms"),
        runtime_options.get("stepTimeoutMs"),
        runtime_options.get("step_timeout_ms"),
        runtime_options.get("timeoutMs"),
        runtime_options.get("timeout_ms"),
        case_runtime.get("stepTimeoutMs"),
        case_runtime.get("step_timeout_ms"),
        case_runtime.get("timeoutMs"),
        case_runtime.get("timeout_ms"),
        10000,
    ]
    for candidate in candidates:
        if candidate not in (None, ""):
            return max(_as_int(candidate, 10000), 500)
    return 10000


def _step_think_time_ms(
    step: dict[str, Any], runtime_options: dict[str, Any], case_data: dict[str, Any]
) -> int:
    params = _as_dict(step.get("params"))
    case_runtime = _as_dict(
        case_data.get("runtimeSettings") or case_data.get("runtime_settings")
    )
    candidates = [
        # 运行级强制覆盖（stepParamApplyMode=force 时由服务端下发），优先于步骤自身配置。
        runtime_options.get("stepThinkTimeOverride"),
        runtime_options.get("step_think_time_override"),
        step.get("thinkTimeMs"),
        step.get("think_time_ms"),
        params.get("thinkTimeMs"),
        params.get("think_time_ms"),
        runtime_options.get("stepThinkTimeMs"),
        runtime_options.get("step_think_time_ms"),
        runtime_options.get("thinkTimeMs"),
        runtime_options.get("think_time_ms"),
        case_runtime.get("stepThinkTimeMs"),
        case_runtime.get("step_think_time_ms"),
        case_runtime.get("thinkTimeMs"),
        case_runtime.get("think_time_ms"),
        0,
    ]
    for candidate in candidates:
        if candidate not in (None, ""):
            return max(_as_int(candidate, 0), 0)
    return 0


def _continue_on_failure(step: dict[str, Any], runtime_options: dict[str, Any]) -> bool:
    if step.get("continueOnFailure") is not None:
        return bool(step.get("continueOnFailure"))
    if step.get("continue_on_failure") is not None:
        return bool(step.get("continue_on_failure"))
    return bool(runtime_options.get("continueOnFailure", False))


def _has_following_enabled_step(steps: list[Any], current_index: int) -> bool:
    for idx in range(current_index + 1, len(steps)):
        candidate = _as_dict(steps[idx])
        if bool(candidate.get("enabled", True)):
            return True
    return False


_TEXT_SPACE_PATTERN = re.compile(r"\s+")


def _normalize_assert_text(value: Any) -> str:
    return _TEXT_SPACE_PATTERN.sub(" ", str(value or "")).strip()


def _compact_assert_text(value: str) -> str:
    return _TEXT_SPACE_PATTERN.sub("", value or "")


def _text_contains(actual: str, expected: str) -> bool:
    if expected in actual:
        return True
    expected_compact = _compact_assert_text(expected)
    if not expected_compact:
        return False
    return expected_compact in _compact_assert_text(actual)


def _text_equals(actual: str, expected: str) -> bool:
    if actual == expected:
        return True
    expected_compact = _compact_assert_text(expected)
    if not expected_compact:
        return False
    return _compact_assert_text(actual) == expected_compact


async def _read_locator_text(locator: Any, *, timeout_ms: int | None = None) -> str:
    kwargs: dict[str, Any] = {}
    if timeout_ms and timeout_ms > 0:
        kwargs["timeout"] = timeout_ms
    try:
        text = await locator.inner_text(**kwargs)
    except Exception:
        text = await locator.text_content(**kwargs)
    return _normalize_assert_text(text)


def _normalize_window_dimension(
    value: Any,
    *,
    default: int,
    minimum: int = 200,
    maximum: int = 10000,
) -> int:
    """标准化窗口宽高，避免非法尺寸导致浏览器动作异常。"""
    resolved = _as_int(value, default)
    if resolved <= 0:
        resolved = default
    return max(minimum, min(resolved, maximum))


async def _collect_page_window_metrics(page: Any) -> dict[str, int]:
    """采集页面可用窗口尺寸信息，用于窗口最大化/调整尺寸。"""
    payload: dict[str, Any] = {}
    try:
        raw = await page.evaluate(
            "() => ({"
            "innerWidth: window.innerWidth || 0,"
            "innerHeight: window.innerHeight || 0,"
            "availWidth: (window.screen && window.screen.availWidth) || 0,"
            "availHeight: (window.screen && window.screen.availHeight) || 0"
            "})"
        )
        if isinstance(raw, dict):
            payload = raw
    except Exception:
        payload = {}

    viewport = getattr(page, "viewport_size", None)
    if isinstance(viewport, dict):
        payload.setdefault("innerWidth", viewport.get("width") or 0)
        payload.setdefault("innerHeight", viewport.get("height") or 0)

    inner_width = _normalize_window_dimension(
        payload.get("innerWidth"),
        default=1280,
    )
    inner_height = _normalize_window_dimension(
        payload.get("innerHeight"),
        default=720,
    )
    avail_width = _normalize_window_dimension(
        payload.get("availWidth"),
        default=inner_width,
    )
    avail_height = _normalize_window_dimension(
        payload.get("availHeight"),
        default=inner_height,
    )
    return {
        "innerWidth": inner_width,
        "innerHeight": inner_height,
        "availWidth": avail_width,
        "availHeight": avail_height,
    }


async def _set_page_viewport_size_if_possible(page: Any, *, width: int, height: int) -> None:
    """尽力同步页面 viewport 尺寸，保证可视内容尺寸与窗口动作一致。"""
    try:
        await page.set_viewport_size({"width": int(width), "height": int(height)})
    except Exception as exc:
        logger.debug(f"同步页面 viewport 失败: {exc}")


async def _set_chromium_window_bounds(
    page: Any,
    *,
    width: int,
    height: int,
    maximize: bool = False,
) -> bool:
    """
    通过 CDP 调整 Chromium 窗口大小；非 Chromium 内核会自动跳过。

    :param page: 当前页面对象。
    :param width: 目标窗口宽度（maximize=False 时生效）。
    :param height: 目标窗口高度（maximize=False 时生效）。
    :param maximize: 是否执行窗口最大化。
    :return: 是否已通过 CDP 成功设置窗口尺寸/状态。
    """
    context_ref = getattr(page, "context", None)
    context = None
    if callable(context_ref):
        try:
            context = context_ref()
        except Exception as exc:
            logger.debug(f"读取 page.context() 失败，跳过 CDP 窗口调整: {exc}")
            return False
    else:
        context = context_ref
    if context is None:
        logger.debug("当前 page 未提供 context，跳过 CDP 窗口调整")
        return False

    new_cdp_session = getattr(context, "new_cdp_session", None)
    if not callable(new_cdp_session):
        logger.debug("当前 context 不支持 new_cdp_session，跳过 CDP 窗口调整")
        return False

    session = None
    try:
        session = await new_cdp_session(page)
    except Exception as exc:
        logger.debug(f"创建 CDP 会话失败，跳过 CDP 窗口调整: {exc}")
        return False

    try:
        window_id = 0
        try:
            target_info = await session.send("Browser.getWindowForTarget")
            if isinstance(target_info, dict):
                window_id = _as_int(target_info.get("windowId"), 0)
        except Exception as exc:
            logger.debug(f"获取 CDP windowId 失败: {exc}")

        if window_id <= 0:
            target_id = ""
            try:
                target_meta = await session.send("Target.getTargetInfo")
                if isinstance(target_meta, dict):
                    target_info = target_meta.get("targetInfo")
                    if isinstance(target_info, dict):
                        target_id = str(target_info.get("targetId") or "").strip()
            except Exception as exc:
                logger.debug(f"读取 CDP targetId 失败: {exc}")

            if target_id:
                try:
                    target_info = await session.send(
                        "Browser.getWindowForTarget",
                        {"targetId": target_id},
                    )
                    if isinstance(target_info, dict):
                        window_id = _as_int(target_info.get("windowId"), 0)
                except Exception as exc:
                    logger.debug(f"通过 targetId 获取 CDP windowId 失败: {exc}")

        if window_id <= 0:
            logger.debug("未获取到可用 CDP windowId，跳过窗口调整")
            return False

        bounds: dict[str, Any]
        if maximize:
            # 某些环境需要先恢复 normal，再切换 maximized 才生效。
            try:
                await session.send(
                    "Browser.setWindowBounds",
                    {"windowId": window_id, "bounds": {"windowState": "normal"}},
                )
            except Exception:
                pass
            bounds = {"windowState": "maximized"}
        else:
            bounds = {
                "windowState": "normal",
                "width": int(width),
                "height": int(height),
            }
        await session.send(
            "Browser.setWindowBounds",
            {"windowId": window_id, "bounds": bounds},
        )
        return True
    except Exception as exc:
        logger.debug(f"通过 CDP 调整窗口失败: {exc}")
        return False
    finally:
        if session is not None:
            detach = getattr(session, "detach", None)
            if callable(detach):
                try:
                    await detach()
                except Exception:
                    pass


def _resolve_window_size_from_params(
    params: dict[str, Any],
    *,
    default_width: int,
    default_height: int,
) -> tuple[int, int]:
    """从步骤参数中解析窗口尺寸，支持 width/height 与别名字段。"""
    width = _normalize_window_dimension(
        params.get("width")
        or params.get("windowWidth")
        or params.get("window_width")
        or params.get("viewportWidth")
        or params.get("viewport_width"),
        default=default_width,
    )
    height = _normalize_window_dimension(
        params.get("height")
        or params.get("windowHeight")
        or params.get("window_height")
        or params.get("viewportHeight")
        or params.get("viewport_height"),
        default=default_height,
    )
    return width, height


async def _maximize_or_resize_window(
    page: Any,
    *,
    params: dict[str, Any],
    maximize: bool,
) -> None:
    """
    调整浏览器窗口大小，并同步页面 viewport。

    :param page: 当前页面对象。
    :param params: 步骤参数（仅在 set_window_size 时读取 width/height）。
    :param maximize: True 表示最大化窗口；False 表示按指定尺寸调整。
    """
    metrics = await _collect_page_window_metrics(page)
    if maximize:
        target_width = metrics["availWidth"]
        target_height = metrics["availHeight"]
    else:
        target_width, target_height = _resolve_window_size_from_params(
            params,
            default_width=metrics["innerWidth"],
            default_height=metrics["innerHeight"],
        )

    resized_by_cdp = await _set_chromium_window_bounds(
        page,
        width=target_width,
        height=target_height,
        maximize=maximize,
    )
    if resized_by_cdp:
        return

    if maximize:
        logger.debug("当前浏览器不支持 CDP 最大化，回退为调整页面 viewport")
    else:
        logger.debug("当前浏览器不支持 CDP 调整窗口尺寸，回退为调整页面 viewport")

    await _set_page_viewport_size_if_possible(
        page,
        width=target_width,
        height=target_height,
    )


async def _apply_recording_window_preferences(
    page: Any,
    options: dict[str, Any] | None,
) -> dict[str, Any] | None:
    """
    在录制开始前应用窗口偏好（最大化或指定尺寸）。

    :param page: 当前录制页面对象。
    :param options: 录制配置（recordingOptions）。
    """
    if page is None:
        return None
    option_data = _as_dict(options)
    maximize = _as_bool(
        option_data.get("windowMaximize")
        if option_data.get("windowMaximize") is not None
        else option_data.get("window_maximize"),
        False,
    )
    if maximize:
        await _maximize_or_resize_window(
            page,
            params={},
            maximize=True,
        )
        return {
            "stepName": "窗口最大化",
            "actionType": "window_maximize",
            "params": {},
            "assertions": [],
            "rawEvent": {"eventType": "recording_option_window_maximize"},
            "targetSnapshot": None,
        }

    width = _as_int(
        option_data.get("windowWidth")
        if option_data.get("windowWidth") is not None
        else option_data.get("window_width"),
        0,
    )
    height = _as_int(
        option_data.get("windowHeight")
        if option_data.get("windowHeight") is not None
        else option_data.get("window_height"),
        0,
    )
    if width <= 0 or height <= 0:
        return None

    await _maximize_or_resize_window(
        page,
        params={"width": width, "height": height},
        maximize=False,
    )
    return {
        "stepName": f"设置窗口尺寸 {width}x{height}",
        "actionType": "set_window_size",
        "params": {"width": width, "height": height},
        "assertions": [],
        "rawEvent": {"eventType": "recording_option_set_window_size"},
        "targetSnapshot": None,
    }


_ACTIONS_WITHOUT_TARGET = {
    "goto",
    "window_maximize",
    "set_window_size",
    "sleep",
    "wait",
    "capture_screenshot",
    "assert_page_contains",
    "assert_page_not_contains",
    "assert_title_contains",
    "assert_url_contains",
}

# 单个 upload_file 步骤允许的最大文件数；即使运行参数被篡改也不能无限制注入文件。
_MAX_UPLOAD_FILE_COUNT = 20


class UploadFileResolutionError(RuntimeError):
    """上传资源解析失败，错误消息只包含资源标识，不包含本地绝对路径。"""


UploadResourceResolver = Callable[[list[str], dict[str, Any]], Any]


def _normalize_upload_resource_ids(value: Any) -> list[str]:
    """将 resourceId/resourceIds 归一化为去重后的非空字符串列表。"""
    values = value if isinstance(value, list) else [value]
    result: list[str] = []
    seen: set[str] = set()
    for item in values:
        if isinstance(item, dict):
            item = item.get("resourceId") or item.get("resource_id") or item.get("id")
        normalized = str(item or "").strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        result.append(normalized)
    return result


def _upload_resource_binding_ids(binding: Any) -> list[str]:
    """从 fileKey 绑定值中提取资源 ID，不把绑定值中的路径当作资源路径。"""
    if isinstance(binding, dict):
        for key in ("resourceIds", "resource_ids", "resourceId", "resource_id", "id"):
            ids = _normalize_upload_resource_ids(binding.get(key))
            if ids:
                return ids
        return []
    return _normalize_upload_resource_ids(binding)


def _is_path_inside_root(candidate: Path, root: Path) -> bool:
    """判断解析后的路径是否仍位于 Agent 受控资源根目录内。"""
    try:
        candidate.relative_to(root)
        return True
    except ValueError:
        return False


def _validate_manifest_path(raw_path: Any, root: Path | None, resource_id: str) -> Path:
    """校验 manifest 返回的文件路径，拒绝越级、目录和不存在文件。"""
    path_text = str(raw_path or "").strip()
    if not path_text or root is None:
        raise UploadFileResolutionError(f"资源 {resource_id} 未绑定受控文件")
    candidate = Path(path_text)
    try:
        resolved_root = root.expanduser().resolve(strict=True)
        resolved_candidate = candidate.resolve(strict=True)
    except (OSError, RuntimeError):
        raise UploadFileResolutionError(f"资源 {resource_id} 不可用") from None
    if not _is_path_inside_root(resolved_candidate, resolved_root):
        raise UploadFileResolutionError(f"资源 {resource_id} 不在受控目录内")
    if not resolved_candidate.is_file():
        raise UploadFileResolutionError(f"资源 {resource_id} 不是可上传文件")
    return resolved_candidate


def _manifest_items(manifest: Any) -> dict[str, Any]:
    """读取 manifest 的常见映射/列表形态，避免业务层依赖具体资源模型。"""
    if isinstance(manifest, dict):
        entries = manifest.get("resources") or manifest.get("entries")
        if isinstance(entries, (dict, list)):
            manifest = entries
        else:
            return manifest
    if isinstance(manifest, list):
        result: dict[str, Any] = {}
        for item in manifest:
            if not isinstance(item, dict):
                continue
            resource_id = str(
                item.get("resourceId") or item.get("resource_id") or item.get("id") or ""
            ).strip()
            if resource_id:
                result[resource_id] = item
        return result
    return {}


def _resolve_manifest_upload_paths(
    resource_ids: list[str], runtime_options: dict[str, Any]
) -> list[Path]:
    """通过 Agent manifest 解析资源路径（旧签名，仅供兼容调用）。"""
    return [path for path, _name in _resolve_manifest_upload_entries(resource_ids, runtime_options)]


def _resolve_manifest_upload_entries(
    resource_ids: list[str], runtime_options: dict[str, Any]
) -> list[tuple[Path, str | None]]:
    """通过 Agent manifest 解析资源，返回 (受控路径, 原始文件名) 列表。

    原始文件名取自 manifest 的 original_file_name；注入 manifest 形态尽力读取
    originalFileName/original_file_name 字段，读不到时返回 None（回退受控路径名）。
    只接受受控根目录下的路径。
    """
    manifest = runtime_options.get("resourceManifest")
    if manifest is None:
        manifest = runtime_options.get("resource_manifest")
    application_root_value = (
        runtime_options.get("resourceApplicationRoot")
        or runtime_options.get("resource_application_root")
    )
    if manifest is None:
        # Web 执行和文件协议运行在同一 Agent 进程时，默认读取同一份受控 manifest。
        # 运行参数只传资源 ID，不需要携带本地绝对路径或 Python callable。
        try:
            store = ResourceManifestStore(
                str(application_root_value).strip()
                if str(application_root_value or "").strip()
                else None
            )
            result: list[tuple[Path, str | None]] = []
            for resource_id in resource_ids:
                item = store.get(resource_id)
                if item is None:
                    raise UploadFileResolutionError(f"资源 {resource_id} 未绑定或不存在")
                try:
                    path = store.resolve_locator(item.locator, item.resource_id)
                except ManifestValidationError:
                    raise UploadFileResolutionError(f"资源 {resource_id} 不可用") from None
                if not path.is_file() or path.is_symlink():
                    raise UploadFileResolutionError(f"资源 {resource_id} 不是可上传文件")
                result.append((path, str(item.original_file_name or "").strip() or None))
            return result
        except UploadFileResolutionError:
            raise
        except (ManifestValidationError, OSError, RuntimeError):
            raise UploadFileResolutionError("Agent 资源 manifest 不可用") from None

    items = _manifest_items(manifest)
    root_value = (
        runtime_options.get("resourceRoot")
        or runtime_options.get("resource_root")
        or runtime_options.get("resourceStorageRoot")
        or runtime_options.get("resource_storage_root")
        or runtime_options.get("resourceTempRoot")
        or runtime_options.get("resource_temp_root")
    )
    root = Path(str(root_value).strip()) if str(root_value or "").strip() else None
    result = []
    for resource_id in resource_ids:
        entry = items.get(resource_id)
        if entry is None:
            raise UploadFileResolutionError(f"资源 {resource_id} 未绑定或不存在")
        original_name: str | None = None
        if isinstance(entry, str):
            raw_path = entry
        else:
            entry_dict = _as_dict(entry)
            raw_path = (
                entry_dict.get("relativePath")
                or entry_dict.get("relative_path")
                or entry_dict.get("path")
                or entry_dict.get("localPath")
                or entry_dict.get("local_path")
                or entry_dict.get("locator")
            )
            original_name = str(
                entry_dict.get("originalFileName") or entry_dict.get("original_file_name") or ""
            ).strip() or None
        result.append((_validate_manifest_path(raw_path, root, resource_id), original_name))
    return result


def _suppress_replay_file_chooser(page: Any) -> None:
    """回放会话抑制原生文件选择弹窗。

    录制步骤序列是"点击上传按钮 + upload_file"：回放执行 click 时若未开启
    CDP file chooser 拦截，Agent 机器会弹出原生文件选择框并挂起等待人工操作。
    Playwright 只在页面存在 filechooser 监听者时才开启拦截，因此注册空监听
    即可吞掉弹窗，input 保持为空，随后由 upload_file 步骤通过 set_input_files
    直接赋值并触发 change。录制会话不得调用本函数（录制依赖原生弹窗人工选文件）。
    """
    if page is None:
        return
    try:
        if getattr(page, "_qtr_file_chooser_suppressed", False):
            return
        page.on("filechooser", lambda _chooser: None)
        page._qtr_file_chooser_suppressed = True
    except Exception as error:
        # 防御：个别 Page 实现可能禁止动态属性或重复注册；抑制失败只影响弹窗体验，
        # 不应中断整次回放，记录日志便于排查。
        logger.warning(f"注册回放 filechooser 抑制监听失败: {error}")


def _resolve_agent_upload_path(agent_path: str, runtime_options: dict[str, Any]) -> list[Path]:
    """解析"Agent 目录文件"模式的受控相对路径，只接受受控上传根目录内的文件。

    agentPath 由编辑器/服务端下发，是受控相对路径而非任意绝对路径：拒绝反斜杠、
    盘符、绝对路径与 .. 逃逸。文件存在性由使用方保证（用户自行放置文件到
    Agent 受控上传目录），回放前仍做存在性与文件类型校验。
    """
    if not agent_path or "\\" in agent_path or ":" in agent_path or agent_path.startswith("/"):
        raise UploadFileResolutionError("Agent 目录文件路径不合法")
    normalized = agent_path.strip("/")
    parts = [part for part in normalized.split("/") if part and part != "."]
    if not parts or any(part == ".." for part in parts):
        raise UploadFileResolutionError("Agent 目录文件路径不合法")
    root_override = str(
        runtime_options.get("agentUploadRoot") or runtime_options.get("agent_upload_root") or ""
    ).strip()
    try:
        if root_override:
            upload_root = Path(root_override).expanduser().resolve(strict=True)
        else:
            # 与资源 manifest 同一应用根，上传目录与其平级，独立于资源生命周期管理
            store = ResourceManifestStore(None)
            upload_root = store.storage_root / "upload_inputs"
            upload_root.mkdir(parents=True, exist_ok=True)
            upload_root = upload_root.resolve(strict=True)
        candidate = upload_root.joinpath(*parts).resolve(strict=True)
    except (OSError, RuntimeError, ManifestValidationError):
        raise UploadFileResolutionError("Agent 目录文件不存在或不可用") from None
    if candidate == upload_root or not _is_path_inside_root(candidate, upload_root):
        raise UploadFileResolutionError("Agent 目录文件路径越界")
    if candidate.is_symlink() or not candidate.is_file():
        raise UploadFileResolutionError("Agent 目录文件不是可上传文件")
    return [candidate]


def _stage_upload_files(
    entries: list[tuple[Path, str | None]],
    *,
    interpolate: bool = False,
    variables: dict[str, Any] | None = None,
) -> list[Path]:
    """把受控文件准备成保留原始文件名的上传路径，返回实际注入页面的路径列表。

    manifest 落盘文件名是 resourceId，而被测页面常按文件名/扩展名处理上传文件，
    因此 manifest 模式需要以 original_file_name 命名临时副本后再注入；文件名已经
    一致（agentPath 模式、拿不到原始名）时直接使用原路径。副本放在系统临时目录，
    注入完成且浏览器读取后由调用方清理（清理失败不阻断步骤，交由系统回收）。

    :param interpolate: 开启内容插值时，副本中的 `${var}`/`{{var}}` 占位符按
        variables 渲染（xlsx 逐单元格 / csv 文本替换）；受控原件绝不修改，
        渲染失败抛 UploadContentRenderError 使步骤失败并给出可读提示。
    :param variables: 运行时变量字典（任务/版本/运行级合并结果）。
    """
    staged: list[Path] = []
    staging_dir: Path | None = None
    for path, upload_name in entries:
        name = str(upload_name or "").strip()
        needs_copy = interpolate or bool(
            name and name != path.name and "/" not in name and "\\" not in name and name not in {".", ".."}
        )
        if not needs_copy:
            staged.append(path)
            continue
        if staging_dir is None:
            staging_dir = Path(tempfile.mkdtemp(prefix="qtr-upload-"))
        target = staging_dir / (name or path.name)
        if interpolate:
            # 类型判断用注入文件名：manifest 落盘名是资源 ID（无扩展名），
            # 真实扩展名在 original_file_name 上，按受控路径判断会误判
            render_upload_file_content(
                path, target, dict(variables or {}), type_name=name or path.name
            )
        else:
            shutil.copyfile(path, target)
        staged.append(target)
    return staged


def _cleanup_upload_staging(staged: list[Path]) -> None:
    """清理 upload_file 注入使用的临时副本目录；文件被占用时忽略，交由系统回收。"""
    for directory in {path.parent for path in staged if "qtr-upload-" in path.parent.name}:
        try:
            shutil.rmtree(directory, ignore_errors=True)
        except OSError as error:
            logger.warning(f"清理上传临时副本失败（忽略）: {directory}, error={error}")


def _guess_upload_mime_type(file_name: str) -> str:
    """按文件名推断 MIME 类型；推断不出时回退通用二进制流类型。"""
    guessed = mimetypes.guess_type(file_name)[0]
    return guessed or "application/octet-stream"


def _persist_upload_history(
    staged_paths: list[tuple[Path, str | None]],
    *,
    run_id: int,
    step_index: int,
    interpolate: bool,
) -> list[dict[str, Any]]:
    """把本次实际注入页面的上传文件留存到 storage/upload_history/，供事后核对。

    留存动机：buffer 注入后磁盘临时副本即刻清理，且页面网络层读盘失败
    （net::ERR_FILE_NOT_FOUND）在步骤结果里不可见，需要一份"实际传了什么"
    的持久凭证。插值场景留存的是渲染后文件，直接打开即可核对变量替换结果。

    目录形态：upload_history/{run_id}/step-{step_index}/{序号}_{注入文件名}；
    同时返回每个文件的摘要（名称/大小/SHA-256/是否插值）写入步骤结果，
    运行记录前端无需读 Agent 磁盘即可核对内容指纹。留存失败只记日志，
    不阻断上传主流程。
    """
    summaries: list[dict[str, Any]] = []
    if not staged_paths:
        return summaries
    store = ResourceManifestStore(None)
    history_dir = store.storage_root / "upload_history" / str(run_id) / f"step-{step_index}"
    try:
        history_dir.mkdir(parents=True, exist_ok=True)
    except OSError as error:
        logger.warning(f"创建上传文件留存目录失败（跳过留存）: error={error}")
        return summaries
    for order, (path, upload_name) in enumerate(staged_paths, start=1):
        name = str(upload_name or "").strip() or path.name
        try:
            content = path.read_bytes()
            target = history_dir / f"{order:02d}_{name}"
            # 序号前缀避免同一步骤内同名文件互相覆盖；写失败不影响下一个文件
            target.write_bytes(content)
            summaries.append(
                {
                    "fileName": name,
                    "fileSize": len(content),
                    "sha256": hashlib.sha256(content).hexdigest(),
                    "interpolated": interpolate,
                    "historyPath": f"upload_history/{run_id}/step-{step_index}/{target.name}",
                }
            )
            logger.info(
                f"上传文件已留存: run_id={run_id}, step={step_index}, file={target.name}, "
                f"size={len(content)}, interpolated={interpolate}"
            )
        except OSError as error:
            logger.warning(f"上传文件留存失败（忽略单文件）: file={name}, error={error}")
    return summaries


def _resolve_upload_file_paths(
    params: dict[str, Any],
    runtime_options: dict[str, Any],
    resolver: UploadResourceResolver | None = None,
) -> list[Path]:
    """解析 upload_file 的受控文件路径（旧签名，仅供兼容调用）。"""
    return [path for path, _name in _resolve_upload_file_entries(params, runtime_options, resolver)]


def _resolve_upload_file_entries(
    params: dict[str, Any],
    runtime_options: dict[str, Any],
    resolver: UploadResourceResolver | None = None,
) -> list[tuple[Path, str | None]]:
    """解析 upload_file 的受控文件与建议上传文件名，绝不读取 params.filePath。

    返回 (受控路径, 原始文件名) 列表。来源优先级（显式选择优先）：
    1. 步骤参数 resourceIds（编辑器"资源绑定"模式）；
    2. 步骤参数 agentPath（编辑器"Agent 目录文件"模式，天然真实文件名）；
    3. 输入绑定 fileKey -> resourceIds（仅当步骤未显式选择来源时兜底，
       对应"暂不指定"模式只填资源键的老用法）。
    """
    nested_runtime = _as_dict(params.get("runtimeOptions") or params.get("runtime_options"))
    effective_runtime = {**nested_runtime, **_as_dict(runtime_options)}
    resource_ids = _normalize_upload_resource_ids(
        params.get("resourceIds") or params.get("resource_ids")
    )
    if not resource_ids:
        # 显式"Agent 目录文件"来源优先于输入绑定
        agent_path = str(params.get("agentPath") or params.get("agent_path") or "").strip()
        if agent_path:
            # agentPath 的末段就是真实文件名，无需改名
            return [(path, path.name) for path in _resolve_agent_upload_path(agent_path, effective_runtime)]
    if not resource_ids:
        # 兜底：仅配置资源键（fileKey）时走运行时输入绑定
        file_key = str(params.get("fileKey") or params.get("file_key") or "").strip()
        bindings = effective_runtime.get("resourceBindings") or effective_runtime.get("resource_bindings")
        if not isinstance(bindings, dict):
            bindings = params.get("resourceBindings") or params.get("resource_bindings")
        resource_ids = _upload_resource_binding_ids(bindings.get(file_key)) if file_key and isinstance(bindings, dict) else []
    if not resource_ids:
        identifier = str(params.get("fileKey") or params.get("file_key") or "").strip() or "resourceIds"
        raise UploadFileResolutionError(f"文件资源 {identifier} 未绑定")
    if len(resource_ids) > _MAX_UPLOAD_FILE_COUNT:
        raise UploadFileResolutionError(f"文件资源 {params.get('fileKey') or resource_ids[0]} 数量超过限制")

    active_resolver = resolver
    if active_resolver is None:
        candidate_resolver = effective_runtime.get("resourceResolver") or effective_runtime.get("resource_resolver")
        if callable(candidate_resolver):
            active_resolver = candidate_resolver
    if callable(active_resolver):
        try:
            resolved = active_resolver(resource_ids, effective_runtime)
        except TypeError:
            resolved = active_resolver(resource_ids)
        raw_paths = resolved.values() if isinstance(resolved, dict) else resolved
        raw_paths = raw_paths if isinstance(raw_paths, (list, tuple, set)) else [raw_paths]
        paths = [Path(str(item).strip()) for item in raw_paths if str(item or "").strip()]
        if len(paths) != len(resource_ids):
            raise UploadFileResolutionError(f"文件资源 {params.get('fileKey') or resource_ids[0]} 不可用")
        for path in paths:
            try:
                if not path.is_absolute() or not path.resolve(strict=True).is_file():
                    raise OSError
            except (OSError, RuntimeError):
                raise UploadFileResolutionError(f"文件资源 {params.get('fileKey') or resource_ids[0]} 不可用") from None
        return [(path.resolve(), None) for path in paths]
    return _resolve_manifest_upload_entries(resource_ids, effective_runtime)


_LOCATOR_TYPE_WEIGHT = {
    "test_id": 0,
    "id": 1,
    "name": 2,
    "role": 3,
    "label": 4,
    "placeholder": 5,
    "text": 6,
    "css": 7,
    "xpath": 8,
}


def _action_requires_locator(action_type: str) -> bool:
    return str(action_type or "").strip().lower() not in _ACTIONS_WITHOUT_TARGET


_VAR_PATTERN = re.compile(r"\$\{([a-zA-Z0-9_.-]+)\}|\{\{([a-zA-Z0-9_.-]+)\}\}")


def _interpolate_string(value: str, variables: dict[str, Any]) -> str:
    if not value:
        return value

    def _replace(match: re.Match[str]) -> str:
        key = match.group(1) or match.group(2) or ""
        if key in variables:
            matched = variables.get(key)
            return "" if matched is None else str(matched)
        return match.group(0)

    return _VAR_PATTERN.sub(_replace, str(value))


def _interpolate_runtime_value(value: Any, variables: dict[str, Any]) -> Any:
    """
    递归插值运行时参数，支持 dict/list/string 结构，其它类型保持不变。

    :param value: 待插值的数据对象。
    :param variables: 运行时变量字典，支持 `${var}` 与 `{{var}}` 两种语法。
    :return: 插值后的新对象。
    """
    if isinstance(value, str):
        return _interpolate_string(value, variables)
    if isinstance(value, list):
        return [_interpolate_runtime_value(item, variables) for item in value]
    if isinstance(value, dict):
        return {
            key: _interpolate_runtime_value(item, variables)
            for key, item in value.items()
        }
    return value


def _resolve_runtime_variables(runtime_options: dict[str, Any]) -> dict[str, Any]:
    variables: dict[str, Any] = {}
    for key in (
        "variables",
        "runtimeVariables",
        "runtime_variables",
        "cookieVariables",
        "cookie_variables",
    ):
        value = runtime_options.get(key)
        if isinstance(value, dict):
            variables.update(value)
    return variables


def _normalize_cookie_rules(runtime_options: dict[str, Any]) -> list[dict[str, Any]]:
    rules: list[dict[str, Any]] = []
    for key in (
        "cookieRules",
        "cookie_rules",
        "cookieScopes",
        "cookie_scopes",
        "cookieProfiles",
        "cookie_profiles",
    ):
        for item in _as_list(runtime_options.get(key)):
            if not isinstance(item, dict):
                continue
            cookies = _as_list(item.get("cookies"))
            if not cookies:
                continue
            match = _as_dict(item.get("match"))
            for match_key in (
                "host",
                "domain",
                "urlContains",
                "url_contains",
                "urlRegex",
                "url_regex",
            ):
                if item.get(match_key) not in (None, "") and match_key not in match:
                    match[match_key] = item.get(match_key)
            apply_on = _as_list(item.get("applyOn") or item.get("apply_on"))
            normalized_apply_on = {
                str(entry).strip().lower() for entry in apply_on if str(entry).strip()
            }
            if not normalized_apply_on:
                normalized_apply_on = {"before_start", "before_step", "before_goto"}
            rules.append(
                {
                    "name": str(item.get("name") or f"rule_{len(rules) + 1}"),
                    "match": match,
                    "applyOn": normalized_apply_on,
                    "cookies": cookies,
                }
            )
    global_cookies = _as_list(runtime_options.get("cookies"))
    if global_cookies:
        rules.append(
            {
                "name": "global_cookies",
                "match": {},
                "applyOn": {"before_start", "before_step", "before_goto"},
                "cookies": global_cookies,
            }
        )
    return rules


def _host_from_url(url: str) -> str:
    try:
        return (urlparse(url).hostname or "").lower()
    except Exception:
        return ""


def _ensure_list(value: Any) -> list[str]:
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    if value in (None, ""):
        return []
    return [str(value)]


def _rule_matches_url(
    rule: dict[str, Any], *, url: str, host: str, variables: dict[str, Any]
) -> bool:
    match = _as_dict(rule.get("match"))
    if not match:
        return True

    host_values = _ensure_list(match.get("host")) + _ensure_list(match.get("domain"))
    if host_values:
        normalized = [
            _interpolate_string(item.lower(), variables) for item in host_values
        ]
        if not host:
            return False
        if not any(
            host == item or host.endswith(f".{item}") for item in normalized if item
        ):
            return False

    contains_values = _ensure_list(
        match.get("urlContains") or match.get("url_contains")
    )
    if contains_values:
        normalized = [_interpolate_string(item, variables) for item in contains_values]
        if not any(item and item in url for item in normalized):
            return False

    regex_values = _ensure_list(match.get("urlRegex") or match.get("url_regex"))
    if regex_values:
        matched = False
        for item in regex_values:
            pattern = _interpolate_string(item, variables)
            if not pattern:
                continue
            try:
                if re.search(pattern, url):
                    matched = True
                    break
            except re.error:
                continue
        if not matched:
            return False

    return True


def _normalize_cookie_item(
    cookie_item: dict[str, Any],
    *,
    variables: dict[str, Any],
    target_url: str,
    target_host: str,
    default_domain: str = "",
) -> dict[str, Any] | None:
    name = _interpolate_string(str(cookie_item.get("name") or ""), variables).strip()
    if not name:
        return None
    value = _interpolate_string(str(cookie_item.get("value") or ""), variables)
    if value == "":
        return None

    cookie_payload: dict[str, Any] = {"name": name, "value": value}

    explicit_url = cookie_item.get("url")
    explicit_domain = cookie_item.get("domain")
    explicit_path = cookie_item.get("path")
    default_domain_value = (
        _interpolate_string(str(default_domain or ""), variables).strip().lstrip(".")
    )

    if explicit_url:
        cookie_payload["url"] = _interpolate_string(str(explicit_url), variables)
    elif explicit_domain:
        cookie_payload["domain"] = _interpolate_string(str(explicit_domain), variables)
        cookie_payload["path"] = _interpolate_string(
            str(explicit_path or "/"), variables
        )
    elif default_domain_value:
        cookie_payload["domain"] = default_domain_value
        cookie_payload["path"] = _interpolate_string(
            str(explicit_path or "/"), variables
        )
    elif target_url:
        cookie_payload["url"] = target_url
    elif target_host:
        cookie_payload["domain"] = target_host
        cookie_payload["path"] = "/"
    else:
        return None

    if cookie_item.get("httpOnly") is not None:
        cookie_payload["httpOnly"] = bool(cookie_item.get("httpOnly"))
    if cookie_item.get("secure") is not None:
        cookie_payload["secure"] = bool(cookie_item.get("secure"))
    if cookie_item.get("sameSite") is not None:
        same_site = str(cookie_item.get("sameSite") or "").strip().lower()
        if same_site in {"lax", "strict", "none"}:
            cookie_payload["sameSite"] = same_site.capitalize()
    if cookie_item.get("expires") not in (None, ""):
        cookie_payload["expires"] = _as_int(cookie_item.get("expires"))
    return cookie_payload


def _summarize_cookie_for_debug(cookie_item: dict[str, Any]) -> dict[str, Any]:
    return {
        "name": str(cookie_item.get("name") or ""),
        "domain": cookie_item.get("domain"),
        "path": cookie_item.get("path"),
        "url": cookie_item.get("url"),
        "httpOnly": bool(cookie_item.get("httpOnly"))
        if cookie_item.get("httpOnly") is not None
        else None,
        "secure": bool(cookie_item.get("secure"))
        if cookie_item.get("secure") is not None
        else None,
        "sameSite": cookie_item.get("sameSite"),
        "expires": cookie_item.get("expires"),
    }


async def _capture_context_cookies_for_debug(
    context: Any, *, target_url: str
) -> list[dict[str, Any]]:
    if context is None:
        return []
    try:
        if target_url:
            cookies = await context.cookies([target_url])
        else:
            cookies = await context.cookies()
    except Exception:
        return []
    result: list[dict[str, Any]] = []
    for item in _as_list(cookies):
        cookie_item = _as_dict(item)
        if not cookie_item:
            continue
        result.append(
            {
                "name": str(cookie_item.get("name") or ""),
                "domain": cookie_item.get("domain"),
                "path": cookie_item.get("path"),
                "httpOnly": bool(cookie_item.get("httpOnly"))
                if cookie_item.get("httpOnly") is not None
                else None,
                "secure": bool(cookie_item.get("secure"))
                if cookie_item.get("secure") is not None
                else None,
                "sameSite": cookie_item.get("sameSite"),
                "expires": cookie_item.get("expires"),
            }
        )
    return result


async def _apply_cookie_rules(
    context: Any,
    *,
    target_url: str,
    stage: str,
    cookie_rules: list[dict[str, Any]],
    variables: dict[str, Any],
) -> dict[str, Any] | None:
    if context is None or not cookie_rules:
        return None

    stage_name = str(stage or "").strip().lower()
    host = _host_from_url(target_url)
    cookies_to_apply: list[dict[str, Any]] = []
    applied_rule_names: list[str] = []

    for rule in cookie_rules:
        apply_on = set(rule.get("applyOn") or set())
        if stage_name and apply_on and stage_name not in apply_on:
            continue
        if not _rule_matches_url(rule, url=target_url, host=host, variables=variables):
            continue

        rule_match = _as_dict(rule.get("match"))
        default_domain_candidates = _ensure_list(
            rule_match.get("domain")
        ) + _ensure_list(rule_match.get("host"))
        default_domain = ""
        for candidate in default_domain_candidates:
            normalized_candidate = (
                _interpolate_string(str(candidate or ""), variables)
                .strip()
                .lstrip(".")
                .lower()
            )
            if normalized_candidate:
                default_domain = normalized_candidate
                break

        applied_rule_names.append(str(rule.get("name") or "rule"))
        for raw_cookie in _as_list(rule.get("cookies")):
            cookie_def = _as_dict(raw_cookie)
            if not cookie_def:
                continue
            normalized_cookie = _normalize_cookie_item(
                cookie_def,
                variables=variables,
                target_url=target_url,
                target_host=host,
                default_domain=default_domain,
            )
            if normalized_cookie is not None:
                cookies_to_apply.append(normalized_cookie)

    if not cookies_to_apply:
        return None

    deduped: dict[tuple[str, str, str], dict[str, Any]] = {}
    for item in cookies_to_apply:
        domain_or_url = str(item.get("domain") or item.get("url") or "")
        path = str(item.get("path") or "/")
        deduped[(str(item.get("name")), domain_or_url, path)] = item

    final_payload = list(deduped.values())
    if not final_payload:
        return None
    await context.add_cookies(final_payload)
    return {
        "stage": stage_name,
        "targetUrl": target_url,
        "targetHost": host,
        "appliedCount": len(final_payload),
        "rules": applied_rule_names,
        "appliedCookies": [_summarize_cookie_for_debug(item) for item in final_payload],
    }


async def _close_playwright_objects(
    page: Any,
    context: Any,
    browser: Any,
    playwright: Any,
) -> None:
    if page is not None:
        try:
            await page.close()
        except Exception as exc:
            logger.debug(f"关闭 page 失败: {exc}")
    if context is not None:
        try:
            await context.close()
        except Exception as exc:
            logger.debug(f"关闭 context 失败: {exc}")
    if browser is not None:
        try:
            await browser.close()
        except Exception as exc:
            logger.debug(f"关闭 browser 失败: {exc}")
    if playwright is not None:
        try:
            await playwright.stop()
        except Exception as exc:
            logger.debug(f"关闭 playwright 失败: {exc}")


@dataclass
class RecorderSession:
    recording_id: int
    agent_code: str
    sender: EventSender
    browser_name: str
    headless: bool
    start_url: str
    options: dict[str, Any]
    runtime_options: dict[str, Any] = field(default_factory=dict)
    playwright: Any = None
    browser: Any = None
    context: Any = None
    page: Any = None
    context_state_path: Path | None = None
    persist_context_runtime: dict[str, Any] = field(default_factory=dict)
    event_index: int = 0
    events: list[dict[str, Any]] = field(default_factory=list)
    active: bool = True
    capture_enabled: bool = False
    manual_login_pending: bool = False

    async def emit(
        self, payload: dict[str, Any], event_type: str = "record_event"
    ) -> None:
        if not self.active:
            return
        self.event_index += 1
        self.events.append(payload)
        await self.sender(
            {
                "type": event_type,
                "recording_id": self.recording_id,
                "event_index": self.event_index,
                "payload": payload,
            }
        )

    async def disable_recording(self) -> None:
        self.active = False
        if self.context is not None:
            try:
                await self.context.add_init_script(
                    "window.__qtrRecordActive__ = false;"
                )
            except Exception as exc:
                logger.debug(f"禁用后续页面录制脚本失败: {exc}")
        if self.page is not None:
            try:
                await self.page.evaluate(
                    "() => { window.__qtrRecordActive__ = false; }"
                )
            except Exception as exc:
                logger.debug(f"禁用当前页面录制脚本失败: {exc}")

    async def close(self) -> None:
        self.active = False
        page = self.page
        context = self.context
        browser = self.browser
        playwright = self.playwright
        context_state_path = self.context_state_path
        self.page = None
        self.context = None
        self.browser = None
        self.playwright = None
        self.context_state_path = None
        await _save_context_state_if_needed(
            context, context_state_path, self.persist_context_runtime
        )
        await _close_playwright_objects(page, context, browser, playwright)


@dataclass
class RetainedRunSession:
    session_id: str
    playwright: Any = None
    browser: Any = None
    context: Any = None
    page: Any = None
    context_state_path: Path | None = None
    persist_context_runtime: dict[str, Any] = field(default_factory=dict)

    async def close(self) -> None:
        page = self.page
        context = self.context
        browser = self.browser
        playwright = self.playwright
        context_state_path = self.context_state_path
        self.page = None
        self.context = None
        self.browser = None
        self.playwright = None
        self.context_state_path = None
        await _save_context_state_if_needed(
            context, context_state_path, self.persist_context_runtime
        )
        await _close_playwright_objects(page, context, browser, playwright)


@dataclass
class PreparedRunSession:
    run_id: int
    case_data: dict[str, Any]
    runtime_options: dict[str, Any]
    effective_runtime: dict[str, Any]
    steps: list[dict[str, Any]]
    start_url: str
    close_browser_on_finish: bool
    playwright: Any = None
    browser: Any = None
    context: Any = None
    page: Any = None
    context_state_path: Path | None = None
    cookie_variables: dict[str, Any] = field(default_factory=dict)
    cookie_rules: list[dict[str, Any]] = field(default_factory=list)
    runtime_debug: dict[str, Any] = field(default_factory=dict)
    persist_context_runtime: dict[str, Any] = field(default_factory=dict)

    async def close(self) -> None:
        page = self.page
        context = self.context
        browser = self.browser
        playwright = self.playwright
        context_state_path = self.context_state_path
        self.page = None
        self.context = None
        self.browser = None
        self.playwright = None
        self.context_state_path = None
        await _save_context_state_if_needed(
            context, context_state_path, self.persist_context_runtime
        )
        await _close_playwright_objects(page, context, browser, playwright)


@dataclass
class ActiveRunSession:
    run_id: int
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    page: Any = None
    context: Any = None
    browser: Any = None
    playwright: Any = None
    context_state_path: Path | None = None
    persist_context_runtime: dict[str, Any] = field(default_factory=dict)

    async def request_cancel(self) -> None:
        self.cancel_event.set()
        page = self.page
        context = self.context
        browser = self.browser
        playwright = self.playwright
        context_state_path = self.context_state_path
        self.page = None
        self.context = None
        self.browser = None
        self.playwright = None
        self.context_state_path = None
        await _save_context_state_if_needed(
            context, context_state_path, self.persist_context_runtime
        )
        await _close_playwright_objects(page, context, browser, playwright)

    async def close(self) -> None:
        await self.request_cancel()


class WebTestService:
    _recorders: dict[int, RecorderSession] = {}
    _retained_sessions: dict[int, RecorderSession] = {}
    _retained_runs: dict[str, RetainedRunSession] = {}
    _prepared_runs: dict[int, PreparedRunSession] = {}
    _active_runs: dict[int, ActiveRunSession] = {}
    _locator_learning_hints: dict[str, dict[str, Any]] = {}
    _locator_disable_threshold = 3
    _lock = asyncio.Lock()

    @classmethod
    async def handle_request(
        cls, req_data: dict[str, Any], event_sender: EventSender | None = None
    ) -> dict[str, Any]:
        command = req_data.get("command") or "run_case"
        if command == "run_case":
            return await cls._run_case(req_data, event_sender)
        if command == "prepare_run_case":
            return await cls._prepare_run_case(req_data, event_sender)
        if command == "continue_run_case":
            return await cls._continue_run_case(req_data, event_sender)
        if command == "stop_run_case":
            return await cls._stop_run_case(req_data)
        if command == "cancel_run_case":
            return await cls._cancel_run_case(req_data)
        if command == "refresh_credential":
            # 浏览器凭证自刷新（browser_refresh 调度）：有头 Chromium 纯请求探活，
            # 续期后的 cookie 合并回 storage_state 并由服务端回写；与业务运行凭证互斥。
            return await cls._refresh_credential(req_data)
        if command == "locator_probe":
            # 定位器探针（编辑器"验证"按钮）：临时浏览器解析选择器返回命中摘要，
            # 只读不落快照不进录制事件流；支持可选登录态会话复用。
            return await cls._locator_probe(req_data)
        if command == "start_recording":
            return await cls._start_recording(req_data, event_sender)
        if command == "continue_recording":
            return await cls._continue_recording(req_data)
        if command == "cancel_recording_prepare":
            return await cls._cancel_recording_prepare(req_data)
        if command == "stop_recording":
            return await cls._stop_recording(req_data)
        return {
            "request_type": 3,
            "command": command,
            "success": False,
            "status": "failed",
            "message": f"unsupported webui command: {command}",
        }

    # ---- 浏览器凭证自刷新（browser_refresh 调度）----

    # 同凭证刷新互斥锁：刷新命令与业务运行/另一次刷新不并发使用同一凭证
    # （回写乐观锁与目标系统单会话语义都要求串行）。按 credentialId 分键。
    _credential_refresh_locks: dict[str, asyncio.Lock] = {}

    @classmethod
    async def _refresh_credential(cls, req_data: dict[str, Any]) -> dict[str, Any]:
        """执行浏览器凭证刷新（服务端 browser_refresh 调度下发）。

        实现过程（wiki/features/credential-browser-keepalive-and-refresh.md §4.2）：
        1. 校验参数：bindingId、seedStorageState、probeUrls 必备；
        2. 同凭证 try-acquire 互斥锁：抢不到立即返回 busy，不排队（保活让路原则）；
        3. 主形态 probe：有头 launch Chromium（headless 强制 False，UA 出身是过网关
           的唯一已验证条件），`context.request` 顺序 GET 探活 URL，任一 200 即会话
           健康；cookie jar 自动接住服务端 Set-Cookie（expires 被推后）；
        4. 兜底形态 page（executionMode=auto 且 probe 全失败 / executionMode=page）：
           打开 browserStartUrl 完整页面停留 30s 后采集；
        5. 合并 seed 与最新 cookies 为完整 storage_state，直接回传服务端
           （响应内带回写所需全部数据，服务端在处理响应时执行回写）；
        6. 浏览器对象全量清理，总时长 <60s。
        """
        binding_id = str(req_data.get("bindingId") or "").strip()
        seed_state = _as_dict(req_data.get("seedStorageState"))
        probe_urls = [str(u or "").strip() for u in _as_list(req_data.get("probeUrls")) if str(u or "").strip()]
        execution_mode = str(req_data.get("executionMode") or "auto").strip().lower()
        browser_start_url = str(req_data.get("browserStartUrl") or "").strip()
        lock_key = binding_id or "default"

        if not binding_id or not seed_state or (not probe_urls and execution_mode != "page"):
            return {
                "request_type": 3,
                "command": "refresh_credential",
                "success": False,
                "status": "failed",
                "message": "参数不完整：bindingId、seedStorageState、probeUrls（page 模式除外）必填",
            }

        lock = cls._credential_refresh_locks.setdefault(lock_key, asyncio.Lock())
        if lock.locked():
            # 凭证忙（业务运行或另一次刷新持有）：立即放弃本次刷新，不等待。
            logger.info(f"凭证刷新跳过（凭证忙）: binding_id={binding_id}")
            return {
                "request_type": 3,
                "command": "refresh_credential",
                "success": False,
                "status": "busy",
                "message": "凭证正在被业务运行或另一次刷新使用",
            }
        async with lock:
            playwright = browser = context = page = None
            try:
                # headless 强制 False：无头 UA 会触发 rta-os 网关即时作废会话（实测），不接受覆盖。
                playwright, browser = await start_playwright_browser("chromium", headless=False)
                context = await browser.new_context(
                    storage_state=_normalize_seed_storage_state(seed_state),
                    ignore_https_errors=True,
                )
                probe_ok = False
                probe_detail: list[dict[str, Any]] = []
                if execution_mode in {"auto", "probe"}:
                    for url in probe_urls:
                        try:
                            response = await context.request.get(url, fail_on_status_code=False)
                            status = response.status
                            # 采集完整响应摘要回传服务端：探活有效性断言由服务端执行
                            # （客户端只回传原始摘要，避免断言语义双端各一份产生漂移）。
                            # set-cookie 用 headers_array 保留多条原始值；jsonBody 只在
                            # 可解析时保留且截断，防止大响应拖长回传。
                            summary: dict[str, Any] = {
                                "url": url,
                                "status": status,
                                "setCookies": {},
                                "headers": {},
                            }
                            try:
                                for header in await response.headers_array():
                                    name = str(header.get("name") or "").strip()
                                    value = str(header.get("value") or "")
                                    if name.lower() == "set-cookie":
                                        parsed_name = value.split("=", 1)[0].strip()
                                        parsed_value = (
                                            value.split("=", 1)[1].split(";", 1)[0].strip()
                                            if "=" in value
                                            else ""
                                        )
                                        if parsed_name:
                                            summary["setCookies"][parsed_name] = parsed_value
                                    elif name:
                                        summary["headers"][name] = value[:200]
                            except Exception as header_exc:
                                logger.warning(
                                    f"凭证刷新探活响应头解析异常（继续）: binding_id={binding_id}, "
                                    f"url={url}, error={header_exc}"
                                )
                            try:
                                body_text = await response.text()
                                try:
                                    parsed_body = json.loads(body_text)
                                    if isinstance(parsed_body, dict):
                                        summary["jsonBody"] = parsed_body
                                    else:
                                        summary["bodyText"] = body_text[:500]
                                except ValueError:
                                    summary["bodyText"] = body_text[:500]
                            except Exception as body_exc:
                                logger.warning(
                                    f"凭证刷新探活响应体读取异常（继续）: binding_id={binding_id}, "
                                    f"url={url}, error={body_exc}"
                                )
                            probe_detail.append(summary)
                            logger.info(
                                f"凭证刷新探活: binding_id={binding_id}, url={url}, status={status}, "
                                f"set_cookies={list(summary['setCookies'].keys())}"
                            )
                            if status == 200:
                                probe_ok = True
                                # 200 即停止探活：后续 URL 不必再访问（断言由服务端判定，
                                # 摘要随响应回传，探活失败时服务端可转页面兜底）。
                                break
                        except Exception as exc:
                            probe_detail.append({"url": url, "error": str(exc)[:120]})
                            logger.warning(f"凭证刷新探活异常: binding_id={binding_id}, url={url}, error={exc}")

                if not probe_ok and execution_mode in {"auto", "page"}:
                    if not browser_start_url:
                        return {
                            "request_type": 3,
                            "command": "refresh_credential",
                            "success": False,
                            "status": "failed",
                            "message": f"纯请求探活失败且未配置页面起始地址，无法兜底。探活明细: {probe_detail}",
                        }
                    page = await context.new_page()
                    try:
                        await page.goto(browser_start_url, wait_until="domcontentloaded", timeout=90_000)
                        # 停留 30s：让页面内会话请求充分发生（有头页面模式实测该时长足够续期）。
                        await page.wait_for_timeout(30_000)
                    except Exception as exc:
                        logger.warning(f"凭证刷新页面兜底加载异常（继续采集状态）: binding_id={binding_id}, error={exc}")
                    probe_ok = True  # 页面模式只要会话未中断即视为活动完成
                    logger.info(f"凭证刷新页面兜底完成: binding_id={binding_id}, final_url={page.url[:120]}")

                if not probe_ok:
                    return {
                        "request_type": 3,
                        "command": "refresh_credential",
                        "success": False,
                        "status": "session_invalid",
                        "message": "探活全部失败且执行形态不允许页面兜底，凭证疑似已过期需人工登录",
                        "result": {"probeDetail": probe_detail},
                    }

                # 合并 seed 与最新 cookie jar：jar 中 cookie 已被服务端 Set-Cookie 续期。
                merged = _normalize_seed_storage_state(
                    await _capture_storage_state_payload(context)
                )
                if not (merged.get("cookies") or merged.get("origins")):
                    # jar 空 = 会话被清（探活假阳性），视为失败不回写。
                    return {
                        "request_type": 3,
                        "command": "refresh_credential",
                        "success": False,
                        "status": "session_invalid",
                        "message": "会话 cookie 为空，疑似被服务端清除，不回写",
                        "result": {"probeDetail": probe_detail},
                    }
                logger.info(
                    f"凭证刷新完成: binding_id={binding_id}, cookies={len(merged.get('cookies') or [])}, "
                    f"origins={len(merged.get('origins') or [])}, probe_detail={probe_detail}"
                )
                return {
                    "request_type": 3,
                    "command": "refresh_credential",
                    "success": True,
                    "status": "success",
                    "message": "浏览器凭证刷新完成，状态已随响应返回",
                    # 业务数据必须放 result 内：服务端 AgentResponseWebUI 模型只保留
                    # 声明字段（result/data 等），顶层自定义键会被 pydantic 静默丢弃，
                    # 导致服务端判"未返回有效浏览器状态"（run_case 同款契约）。
                    "result": {
                        "bindingId": binding_id,
                        "expectedRevision": req_data.get("expectedRevision"),
                        "storageState": merged,
                        "probeDetail": probe_detail,
                    },
                }
            except Exception as exc:
                logger.exception(f"凭证刷新异常: binding_id={binding_id}, error={exc}")
                return {
                    "request_type": 3,
                    "command": "refresh_credential",
                    "success": False,
                    "status": "failed",
                    "message": str(exc) or type(exc).__name__,
                }
            finally:
                await _close_playwright_objects(page, context, browser, playwright)

    @classmethod
    async def _locator_probe(cls, req_data: dict[str, Any]) -> dict[str, Any]:
        """执行定位器探针（编辑器生成器"验证"按钮下发）。

        实现过程（wiki/features/web-locator-health-and-builder.md §3.1）：
        1. 校验参数：selectors 非空（单次 ≤10 个）、timeout_ms 合法；
        2. 可选复用浏览器会话（browserSessionId 有登录态）或临时开无头 Chromium
           （无登录态，仅适合免登录页面）；可选先导航到 url；
        3. 逐个选择器用 _build_locator 构建 Playwright Locator（与回放同款解析，
           :has-text 等 Playwright 专属伪类原生支持），收集 count 与前 5 个元素摘要
           （innerText 截断 60 字 + 可见性）；解析异常以 error 字段逐条回传不中断；
        4. 探针 page 用完即关，不进录制事件流、不落步骤快照；
        5. 业务数据放 result 内（服务端 AgentResponseWebUI 契约，顶层自定义键
           会被 pydantic 静默丢弃）。
        :param req_data: 服务端下发的命令消息，selectors 必备。
        :return: webui 响应 dict，result 内含逐选择器命中结果与实际 pageUrl。
        """
        raw_selectors = req_data.get("selectors")
        selectors = raw_selectors if isinstance(raw_selectors, list) else []
        selectors = [item for item in selectors if isinstance(item, dict)][:10]
        timeout_ms = req_data.get("timeoutMs") or req_data.get("timeout_ms") or 3000
        try:
            timeout_ms = max(500, min(int(timeout_ms), 10000))
        except (TypeError, ValueError):
            timeout_ms = 3000
        url = str(req_data.get("url") or "").strip()
        browser_session_id = str(req_data.get("browserSessionId") or req_data.get("browser_session_id") or "").strip()

        if not selectors:
            return {
                "request_type": 3,
                "command": "locator_probe",
                "success": False,
                "status": "failed",
                "message": "参数不完整：selectors 不能为空",
            }

        playwright = browser = context = page = None
        reused_session = False
        try:
            session = cls._get_browser_session(browser_session_id) if browser_session_id else None
            if session is not None:
                # 复用已有浏览器会话（有登录态）：直接在会话当前页上探。
                page = session.page
                reused_session = True
            else:
                # 无会话：临时无头 Chromium（探针只读页面，无头不影响解析结果；
                # 与凭证刷新强制有头的场景不同——那是要向网关发请求续期）。
                playwright, browser = await start_playwright_browser("chromium", headless=True)
                context = await browser.new_context(ignore_https_errors=True)
                page = await context.new_page()

            if url:
                await page.goto(url, wait_until="domcontentloaded", timeout=15000)

            results: list[dict[str, Any]] = []
            for item in selectors:
                locator_type = str(item.get("locatorType") or item.get("locator_type") or "").strip()
                locator_value = _as_dict(item.get("locatorValue") or item.get("locator_value"))
                entry: dict[str, Any] = {"locatorType": locator_type, "locatorValue": locator_value}
                try:
                    locator = cls._build_locator(page, locator_type, locator_value, apply_index=False)
                    count = await locator.count()
                    samples: list[dict[str, Any]] = []
                    if count > 0:
                        for index in range(min(count, 5)):
                            target = locator.nth(index)
                            text = ""
                            visible = False
                            try:
                                text = await target.inner_text(timeout=timeout_ms)
                            except Exception:
                                # 元素不可见/已销毁时 inner_text 可能超时，降级取 textContent
                                try:
                                    text = await target.text_content(timeout=timeout_ms) or ""
                                except Exception:
                                    text = ""
                            try:
                                visible = await target.is_visible()
                            except Exception:
                                visible = False
                            samples.append(
                                {
                                    "index": index,
                                    "text": (text or "").replace("\n", " ").strip()[:60],
                                    "visible": visible,
                                }
                            )
                    entry.update({"count": count, "samples": samples, "error": None})
                except Exception as exc:
                    # 单个选择器解析失败不影响其余候选（如语法错误/不支持类型）
                    entry.update({"count": None, "samples": [], "error": str(exc) or type(exc).__name__})
                results.append(entry)

            page_url = ""
            try:
                page_url = page.url or ""
            except Exception:
                page_url = ""
            logger.info(
                f"定位器探针完成: selectors={len(results)}, page_url={page_url}, reused_session={reused_session}"
            )
            return {
                "request_type": 3,
                "command": "locator_probe",
                "success": True,
                "status": "success",
                "message": "探针完成",
                "result": {
                    "probeId": req_data.get("probeId") or req_data.get("probe_id") or "",
                    "pageUrl": page_url,
                    "reusedSession": reused_session,
                    "results": results,
                },
            }
        except Exception as exc:
            logger.exception(f"定位器探针异常: error={exc}")
            return {
                "request_type": 3,
                "command": "locator_probe",
                "success": False,
                "status": "failed",
                "message": str(exc) or type(exc).__name__,
            }
        finally:
            # 只清理自建的浏览器对象；复用的会话页归会话管理，探针不碰
            if not reused_session:
                await _close_playwright_objects(page, context, browser, playwright)

    @classmethod
    def _get_browser_session(cls, session_id: str):
        """按会话 ID 查找活跃浏览器会话（复用其页面做探针，拿到登录态）。

        复用对象限定为仍活跃且页面存活的录制会话；已结束/已禁用采集的会话
        页面可能正在关闭，复用会造成探针与关闭流程竞争，视为不可用。
        """
        candidates = list(cls._recorders.values()) + list(cls._retained_sessions.values())
        for session in candidates:
            if str(getattr(session, "recording_id", "")) != session_id:
                continue
            if not getattr(session, "active", False):
                return None
            page = getattr(session, "page", None)
            if page is not None and not page.is_closed():
                return session
        return None

    @classmethod
    async def _emit_run_event(
        cls,
        event_sender: EventSender | None,
        *,
        event_type: str,
        run_id: int,
        payload: dict[str, Any] | None = None,
        message: str | None = None,
    ) -> None:
        """发送执行中间态事件，发送失败不影响主流程。"""
        if event_sender is None or run_id <= 0:
            return
        event_payload = {
            "type": event_type,
            "web_case_run_id": run_id,
            "payload": payload if isinstance(payload, dict) else {},
        }
        if message:
            event_payload["message"] = message
        try:
            await event_sender(event_payload)
        except Exception as exc:
            logger.debug(
                f"发送执行中间态事件失败: run_id={run_id}, type={event_type}, error={exc}"
            )

    @staticmethod
    def _count_enabled_steps(steps: list[Any]) -> int:
        """统计启用步骤数，用于实时进度展示。"""
        return sum(1 for item in steps if bool(_as_dict(item).get("enabled", True)))

    @staticmethod
    def _build_step_start_payload(
        step: dict[str, Any],
        *,
        step_index: int,
        total_steps: int,
        finished_steps: int,
        page_url: str,
    ) -> dict[str, Any]:
        """构造步骤开始事件的载荷。"""
        return {
            "phase": "step_started",
            "step": {
                "stepId": step.get("stepId") or step.get("step_id"),
                "stepIndex": step_index,
                "stepName": step.get("stepName")
                or step.get("step_name")
                or f"step-{step_index}",
                "status": "running",
                "durationMs": 0,
                "pageUrl": page_url,
                "message": "执行中",
            },
            "currentStep": {
                "stepId": step.get("stepId") or step.get("step_id"),
                "stepIndex": step_index,
                "stepName": step.get("stepName")
                or step.get("step_name")
                or f"step-{step_index}",
                "status": "running",
            },
            "progress": {
                "totalSteps": total_steps,
                "finishedSteps": finished_steps,
                "runningStepIndex": step_index,
            },
            "pageUrl": page_url,
        }

    @staticmethod
    def _build_step_finished_payload(
        step_result: dict[str, Any],
        *,
        step_index: int,
        total_steps: int,
        finished_steps: int,
    ) -> dict[str, Any]:
        """构造步骤完成事件的载荷。"""
        payload: dict[str, Any] = {
            "phase": "step_finished",
            "step": step_result,
            "progress": {
                "totalSteps": total_steps,
                "finishedSteps": finished_steps,
                "runningStepIndex": None,
            },
            "pageUrl": step_result.get("pageUrl"),
        }
        payload["currentStep"] = {
            "stepId": step_result.get("stepId") or step_result.get("step_id"),
            "stepIndex": step_result.get("stepIndex")
            or step_result.get("step_index")
            or step_index,
            "stepName": step_result.get("stepName")
            or step_result.get("step_name")
            or f"step-{step_index}",
            "status": step_result.get("status"),
        }
        return payload

    @classmethod
    async def _start_recording(
        cls, req_data: dict[str, Any], event_sender: EventSender | None
    ) -> dict[str, Any]:
        if event_sender is None:
            return {
                "request_type": 3,
                "command": "start_recording",
                "success": False,
                "status": "failed",
                "message": "缺少事件发送器，无法实时推送录制结果",
            }
        recording_id = int(req_data.get("recordingId") or 0)
        if not recording_id:
            return {
                "request_type": 3,
                "command": "start_recording",
                "success": False,
                "status": "failed",
                "message": "recordingId 不能为空",
            }

        async with cls._lock:
            if recording_id in cls._recorders:
                return {
                    "request_type": 3,
                    "command": "start_recording",
                    "success": True,
                    "status": "accepted",
                    "recording_id": recording_id,
                    "message": "录制已在进行中",
                }

            session = RecorderSession(
                recording_id=recording_id,
                agent_code=str(req_data.get("agentCode") or ""),
                sender=event_sender,
                browser_name=str(req_data.get("browserName") or "chromium"),
                headless=bool(req_data.get("headless", False)),
                start_url=str(req_data.get("startUrl") or ""),
                options=_as_dict(req_data.get("recordingOptions")),
                runtime_options=_as_dict(req_data.get("runtimeOptions")),
            )
            cls._recorders[recording_id] = session

        try:
            runtime_overrides = _as_dict(
                session.runtime_options.get("runtimeOverrides")
                or session.runtime_options.get("runtime_overrides")
            )
            effective_runtime = {
                **runtime_overrides,
                **session.runtime_options,
            }
            session.persist_context_runtime = effective_runtime
            browser_request_options = {
                **session.options,
                **effective_runtime,
            }
            session.playwright, session.browser = await start_playwright_browser(
                session.browser_name,
                headless=session.headless,
                request_options=browser_request_options,
            )
            session.context, session.context_state_path = await _create_browser_context(
                session.browser,
                runtime_options=effective_runtime,
                browser_name=session.browser_name,
                start_url=session.start_url,
                default_scope=f"recording-{recording_id}",
            )
            session.page = await session.context.new_page()
            window_step = await _apply_recording_window_preferences(
                session.page,
                session.options,
            )
            if window_step:
                await session.emit(window_step)
            cookie_variables = _resolve_runtime_variables(effective_runtime)
            cookie_rules = _normalize_cookie_rules(effective_runtime)
            if session.start_url:
                await _apply_cookie_rules(
                    session.context,
                    target_url=session.start_url,
                    stage="before_start",
                    cookie_rules=cookie_rules,
                    variables=cookie_variables,
                )
            if session.start_url:
                await session.page.goto(session.start_url)

            manual_login_enabled, manual_login_wait_sec = _resolve_manual_login_gate(
                effective_runtime
            )
            manual_login_require_confirm = _resolve_manual_login_require_confirm(
                effective_runtime
            )
            manual_gate_result: dict[str, Any] = {
                "enabled": manual_login_enabled,
                "waitSec": manual_login_wait_sec,
                "requireConfirm": manual_login_require_confirm,
                "waitingConfirm": False,
                "stage": "before_recording",
                "pageUrl": session.page.url if session.page else session.start_url,
            }
            if manual_login_enabled and manual_login_require_confirm:
                session.manual_login_pending = True
                manual_gate_result["waitingConfirm"] = True
                await session.sender(
                    {
                        "type": "record_status",
                        "recording_id": recording_id,
                        "payload": {
                            "status": "waiting_manual_login",
                            "message": "浏览器已启动，请手动登录后点击继续录制",
                            "manualLoginGate": manual_gate_result,
                        },
                    }
                )
            else:
                manual_gate_result = await _wait_manual_login_if_needed(
                    session.page,
                    effective_runtime,
                    stage="before_recording",
                )
                manual_gate_result["requireConfirm"] = False
                if manual_gate_result.get("enabled"):
                    await session.sender(
                        {
                            "type": "record_status",
                            "recording_id": recording_id,
                            "payload": {
                                "status": "manual_login_ready",
                                "message": "手动登录等待结束，开始录制",
                                "manualLoginGate": manual_gate_result,
                            },
                        }
                    )
                await cls._enable_recording_capture(session)
            return {
                "request_type": 3,
                "command": "start_recording",
                "success": True,
                "status": "accepted",
                "recording_id": recording_id,
                "data": {
                    "manualLoginGate": manual_gate_result,
                },
            }
        except Exception as exc:
            logger.exception(exc)
            async with cls._lock:
                cls._recorders.pop(recording_id, None)
            try:
                await session.sender(
                    {
                        "type": "record_error",
                        "recording_id": recording_id,
                        "message": str(exc),
                        "payload": {"message": str(exc)},
                    }
                )
                await session.close()
            except Exception:
                pass
            return {
                "request_type": 3,
                "command": "start_recording",
                "success": False,
                "status": "failed",
                "message": str(exc),
            }

    @classmethod
    async def _enable_recording_capture(cls, session: RecorderSession) -> None:
        """给录制会话注入录制脚本并开始捕获事件。"""
        if session.capture_enabled:
            return
        if session.context is None:
            raise RuntimeError("录制上下文不存在，无法继续录制")
        if session.page is None:
            raise RuntimeError("录制页面不存在，无法继续录制")

        async def _event_binding(source: Any, payload: Any) -> None:
            payload_dict = _as_dict(payload)
            if not payload_dict:
                return
            await session.emit(payload_dict)

        await session.context.expose_binding("__qtrRecordEvent", _event_binding)
        options_json = json.dumps(session.options, ensure_ascii=False)
        await session.context.add_init_script(
            f"window.__qtrRecordOptions__ = {options_json};"
        )
        await session.context.add_init_script(RECORDER_SCRIPT)
        try:
            await session.page.evaluate(
                "opts => { window.__qtrRecordOptions__ = opts; }", session.options
            )
            await session.page.evaluate(RECORDER_SCRIPT)
        except Exception as exc:
            logger.debug(f"注入当前页面录制脚本失败: {exc}")
        session.page.on(
            "framenavigated",
            lambda frame: asyncio.create_task(cls._handle_navigation(frame, session)),
        )
        await session.emit(
            {
                "stepName": "打开页面",
                "actionType": "goto",
                "params": {"url": session.start_url},
                "assertions": [],
                "rawEvent": {"eventType": "goto"},
                "targetSnapshot": None,
            }
        )
        session.capture_enabled = True

    @classmethod
    async def _continue_recording(cls, req_data: dict[str, Any]) -> dict[str, Any]:
        recording_id = int(req_data.get("recordingId") or 0)
        if not recording_id:
            return {
                "request_type": 3,
                "command": "continue_recording",
                "success": False,
                "status": "failed",
                "message": "recordingId 不能为空",
            }
        async with cls._lock:
            session = cls._recorders.get(recording_id)
        if session is None:
            return {
                "request_type": 3,
                "command": "continue_recording",
                "success": False,
                "status": "failed",
                "message": "录制会话不存在",
            }
        if not session.manual_login_pending:
            return {
                "request_type": 3,
                "command": "continue_recording",
                "success": True,
                "status": "accepted",
                "recording_id": recording_id,
                "message": "当前录制无需继续确认",
            }
        try:
            session.manual_login_pending = False
            await cls._enable_recording_capture(session)
            await session.sender(
                {
                    "type": "record_status",
                    "recording_id": recording_id,
                    "payload": {
                        "status": "manual_login_ready",
                        "message": "已确认继续，开始录制",
                        "manualLoginGate": {
                            "enabled": True,
                            "requireConfirm": True,
                            "waitingConfirm": False,
                            "stage": "before_recording",
                            "pageUrl": session.page.url
                            if session.page
                            else session.start_url,
                        },
                    },
                }
            )
            return {
                "request_type": 3,
                "command": "continue_recording",
                "success": True,
                "status": "accepted",
                "recording_id": recording_id,
            }
        except Exception as exc:
            logger.exception(exc)
            return {
                "request_type": 3,
                "command": "continue_recording",
                "success": False,
                "status": "failed",
                "recording_id": recording_id,
                "message": str(exc),
            }

    @classmethod
    async def _handle_navigation(cls, frame: Any, session: RecorderSession) -> None:
        if (
            not session.active
            or session.page is None
            or frame != session.page.main_frame
        ):
            return
        await session.emit(
            {
                "stepName": "页面跳转",
                "actionType": "goto",
                "params": {"url": frame.url},
                "assertions": [],
                "rawEvent": {"eventType": "framenavigated"},
                "targetSnapshot": None,
            },
            event_type="record_status",
        )

    @classmethod
    async def _stop_recording(cls, req_data: dict[str, Any]) -> dict[str, Any]:
        recording_id = int(req_data.get("recordingId") or 0)
        async with cls._lock:
            session = cls._recorders.pop(recording_id, None)
        if session is None:
            return {
                "request_type": 3,
                "command": "stop_recording",
                "success": False,
                "status": "failed",
                "message": "录制会话不存在",
            }
        close_browser_on_stop = req_data.get("closeBrowserOnStop")
        if close_browser_on_stop is None:
            close_browser_on_stop = session.options.get("closeBrowserOnStop")
        if close_browser_on_stop is None:
            close_browser_on_stop = session.headless
        else:
            close_browser_on_stop = bool(close_browser_on_stop)

        await session.disable_recording()
        runtime_debug: dict[str, Any] = {}
        persist_runtime = _as_dict(session.persist_context_runtime)
        persist_enabled = session.context_state_path is not None
        _attach_runtime_persist_debug(
            runtime_debug,
            persist_runtime,
            browser_name=session.browser_name,
            persist_enabled=persist_enabled,
            context_state_path=session.context_state_path,
        )
        await _append_persist_final_state_for_sync(
            runtime_debug,
            session.context,
            persist_runtime,
            persist_enabled=persist_enabled,
        )
        await session.sender(
            {
                "type": "record_finished",
                "recording_id": recording_id,
                "payload": {
                    "eventCount": len(session.events),
                    "lastUrl": session.page.url if session.page else "",
                    "runtimeDebug": runtime_debug,
                },
            }
        )
        if close_browser_on_stop:
            await session.close()
        else:
            async with cls._lock:
                cls._retained_sessions[recording_id] = session
        return {
            "request_type": 3,
            "command": "stop_recording",
            "success": True,
            "status": "stopped",
            "recording_id": recording_id,
            "data": {
                "eventCount": len(session.events),
                "browserRetained": not close_browser_on_stop,
            },
        }

    @classmethod
    async def shutdown_all_sessions(cls) -> None:
        async with cls._lock:
            sessions = (
                list(cls._recorders.values())
                + list(cls._retained_sessions.values())
                + list(cls._retained_runs.values())
                + list(cls._prepared_runs.values())
                + list(cls._active_runs.values())
            )
            cls._recorders.clear()
            cls._retained_sessions.clear()
            cls._retained_runs.clear()
            cls._prepared_runs.clear()
            cls._active_runs.clear()

        for session in sessions:
            try:
                await session.close()
            except Exception as exc:
                logger.exception(exc)

    @classmethod
    async def _prepare_run_case(
        cls,
        req_data: dict[str, Any],
        event_sender: EventSender | None = None,
    ) -> dict[str, Any]:
        run_id = _as_int(
            req_data.get("webCaseRunId") or req_data.get("web_case_run_id"), 0
        )
        if run_id <= 0:
            return {
                "request_type": 3,
                "command": "prepare_run_case",
                "success": False,
                "status": "failed",
                "message": "webCaseRunId 不能为空",
            }

        async with cls._lock:
            existing = cls._prepared_runs.get(run_id)
        if existing is not None:
            return {
                "request_type": 3,
                "command": "prepare_run_case",
                "success": True,
                "status": "waiting_manual_login",
                "result": {
                    "webCaseRunId": run_id,
                    "pageUrl": existing.page.url
                    if existing.page
                    else existing.start_url,
                    "runtimeDebug": existing.runtime_debug or {},
                    "awaitingManualConfirm": True,
                },
            }

        case_data = _as_dict(req_data.get("caseData"))
        runtime_options = _as_dict(req_data.get("runtimeOptions"))
        effective_runtime = _resolve_runtime_settings(case_data, runtime_options)
        browser_name = str(
            effective_runtime.get("browserName")
            or case_data.get("browserName")
            or "chromium"
        )
        headless = bool(
            effective_runtime.get("headless", case_data.get("headless", True))
        )
        close_browser_on_finish = effective_runtime.get("closeBrowserOnFinish")
        if close_browser_on_finish is None:
            close_browser_on_finish = True
        else:
            close_browser_on_finish = bool(close_browser_on_finish)
        runtime_variables = _resolve_runtime_variables(effective_runtime)
        start_url = str(
            effective_runtime.get("startUrl") or case_data.get("startUrl") or ""
        )
        start_url = _interpolate_string(start_url, runtime_variables)
        steps = case_data.get("steps") or []
        if not isinstance(steps, list):
            steps = []

        prepared = PreparedRunSession(
            run_id=run_id,
            case_data=case_data,
            runtime_options=runtime_options,
            effective_runtime=effective_runtime,
            steps=[_as_dict(step) for step in steps],
            start_url=start_url,
            close_browser_on_finish=close_browser_on_finish,
            persist_context_runtime=effective_runtime,
        )
        try:
            prepared.playwright, prepared.browser = await start_playwright_browser(
                browser_name,
                headless=headless,
                request_options=effective_runtime,
            )
            (
                prepared.context,
                prepared.context_state_path,
            ) = await _create_browser_context(
                prepared.browser,
                runtime_options=effective_runtime,
                browser_name=browser_name,
                start_url=start_url,
                default_scope=f"run-{run_id}",
            )
            prepared.page = await prepared.context.new_page()
            # 回放会话抑制原生文件选择弹窗，文件由 upload_file 步骤自动注入
            _suppress_replay_file_chooser(prepared.page)
            prepared.cookie_variables = runtime_variables
            prepared.cookie_rules = _normalize_cookie_rules(effective_runtime)
            prepared.runtime_debug = {
                "stateSourceType": _resolve_state_source_type(effective_runtime),
                "credentialBindingId": str(effective_runtime.get("credentialBindingId") or "").strip(),
                "cookieRuleCount": len(prepared.cookie_rules),
                "cookieVariableKeys": sorted(prepared.cookie_variables.keys()),
                "runtimeVariableKeys": sorted(prepared.cookie_variables.keys()),
            }
            _attach_runtime_persist_debug(
                prepared.runtime_debug,
                effective_runtime,
                browser_name=browser_name,
                persist_enabled=prepared.context_state_path is not None,
                context_state_path=prepared.context_state_path,
            )
            if start_url:
                before_start_cookie_apply = await _apply_cookie_rules(
                    prepared.context,
                    target_url=start_url,
                    stage="before_start",
                    cookie_rules=prepared.cookie_rules,
                    variables=prepared.cookie_variables,
                )
                prepared.runtime_debug["beforeStartCookieApply"] = (
                    before_start_cookie_apply
                    or {
                        "stage": "before_start",
                        "targetUrl": start_url,
                        "targetHost": _host_from_url(start_url),
                        "appliedCount": 0,
                        "rules": [],
                        "appliedCookies": [],
                    }
                )
                prepared.runtime_debug[
                    "contextCookiesBeforeGoto"
                ] = await _capture_context_cookies_for_debug(
                    prepared.context,
                    target_url=start_url,
                )
                await prepared.page.goto(
                    start_url,
                    timeout=_step_timeout_ms({}, effective_runtime, case_data),
                )
                prepared.runtime_debug[
                    "contextCookiesAfterGoto"
                ] = await _capture_context_cookies_for_debug(
                    prepared.context,
                    target_url=start_url,
                )
            manual_login_enabled, manual_login_wait_sec = _resolve_manual_login_gate(
                effective_runtime
            )
            prepared.runtime_debug["manualLoginGate"] = {
                "enabled": manual_login_enabled,
                "waitSec": manual_login_wait_sec,
                "requireConfirm": True,
                "waitingConfirm": True,
                "stage": "before_case_steps",
                "pageUrl": prepared.page.url if prepared.page else start_url,
            }
            prepared.runtime_debug.setdefault(
                "beforeStartCookieApply",
                {
                    "stage": "before_start",
                    "targetUrl": start_url,
                    "targetHost": _host_from_url(start_url),
                    "appliedCount": 0,
                    "rules": [],
                    "appliedCookies": [],
                },
            )
            async with cls._lock:
                cls._prepared_runs[run_id] = prepared
            await cls._emit_run_event(
                event_sender,
                event_type="web_run_status",
                run_id=run_id,
                payload={
                    "phase": "waiting_manual_confirm",
                    "awaitingManualConfirm": True,
                    "manualLoginStatus": "waiting_manual_login",
                    "pageUrl": prepared.page.url if prepared.page else start_url,
                    "runtimeDebug": prepared.runtime_debug,
                    "resultPatch": {
                        "awaitingManualConfirm": True,
                        "manualLoginStatus": "waiting_manual_login",
                    },
                },
                message="浏览器已就绪，等待手动登录确认",
            )
            return {
                "request_type": 3,
                "command": "prepare_run_case",
                "success": True,
                "status": "waiting_manual_login",
                "result": {
                    "webCaseRunId": run_id,
                    "pageUrl": prepared.page.url if prepared.page else start_url,
                    "runtimeDebug": prepared.runtime_debug,
                    "awaitingManualConfirm": True,
                },
                "message": "浏览器已就绪，请手动登录后继续执行",
            }
        except Exception as exc:
            logger.exception(exc)
            async with cls._lock:
                cls._prepared_runs.pop(run_id, None)
            await prepared.close()
            await cls._emit_run_event(
                event_sender,
                event_type="web_run_error",
                run_id=run_id,
                payload={
                    "phase": "prepare_failed",
                    "awaitingManualConfirm": False,
                    "manualLoginStatus": "prepare_failed",
                },
                message=str(exc),
            )
            return {
                "request_type": 3,
                "command": "prepare_run_case",
                "success": False,
                "status": "failed",
                "message": str(exc),
            }

    @classmethod
    async def _continue_run_case(
        cls,
        req_data: dict[str, Any],
        event_sender: EventSender | None = None,
    ) -> dict[str, Any]:
        run_id = _as_int(
            req_data.get("webCaseRunId") or req_data.get("web_case_run_id"), 0
        )
        if run_id <= 0:
            return {
                "request_type": 3,
                "command": "continue_run_case",
                "success": False,
                "status": "failed",
                "message": "webCaseRunId 不能为空",
            }
        async with cls._lock:
            prepared = cls._prepared_runs.pop(run_id, None)
        if prepared is None:
            return {
                "request_type": 3,
                "command": "continue_run_case",
                "success": False,
                "status": "failed",
                "message": "未找到等待继续的执行会话",
                "result": {"webCaseRunId": run_id},
            }

        page = prepared.page
        context = prepared.context
        browser = prepared.browser
        playwright = prepared.playwright
        context_state_path = prepared.context_state_path
        case_data = prepared.case_data
        effective_runtime = prepared.effective_runtime
        steps = prepared.steps
        start_url = prepared.start_url
        cookie_rules = prepared.cookie_rules
        cookie_variables = prepared.cookie_variables
        runtime_debug = (
            prepared.runtime_debug if isinstance(prepared.runtime_debug, dict) else {}
        )
        runtime_debug.setdefault(
            "manualLoginGate",
            {
                "enabled": True,
                "requireConfirm": True,
                "waitingConfirm": False,
                "stage": "before_case_steps",
            },
        )
        runtime_debug["manualLoginGate"]["waitingConfirm"] = False
        runtime_debug["manualLoginGate"]["confirmed"] = True
        runtime_debug["manualLoginGate"]["confirmedAt"] = int(time.time())
        _attach_runtime_persist_debug(
            runtime_debug,
            effective_runtime,
            browser_name=str(
                effective_runtime.get("browserName")
                or case_data.get("browserName")
                or ""
            ),
            persist_enabled=context_state_path is not None,
            context_state_path=context_state_path,
        )

        active_session = ActiveRunSession(
            run_id=run_id,
            page=page,
            context=context,
            browser=browser,
            playwright=playwright,
            context_state_path=context_state_path,
            persist_context_runtime=effective_runtime,
        )
        async with cls._lock:
            cls._active_runs[run_id] = active_session

        result_steps: list[dict[str, Any]] = []
        total_steps = len(steps)
        finished_steps = 0
        await cls._emit_run_event(
            event_sender,
            event_type="web_run_status",
            run_id=run_id,
            payload={
                "phase": "running",
                "awaitingManualConfirm": False,
                "manualLoginStatus": "confirmed",
                "pageUrl": page.url if page else start_url,
                "runtimeDebug": runtime_debug,
                "progress": {
                    "totalSteps": total_steps,
                    "finishedSteps": finished_steps,
                    "runningStepIndex": None,
                },
            },
            message="已确认继续执行",
        )
        response_payload: dict[str, Any]
        retained_session_id: str | None = None
        try:
            overall_success = True
            for step_index, raw_step in enumerate(steps):
                if active_session.cancel_event.is_set():
                    raise RuntimeError("执行已取消")
                step = _as_dict(raw_step)
                step_display_index = step_index + 1
                if not bool(step.get("enabled", True)):
                    skipped_result = {
                        "stepId": step.get("stepId") or step.get("step_id"),
                        "stepIndex": step_display_index,
                        "stepName": step.get("stepName")
                        or step.get("step_name")
                        or "step",
                        "status": "skipped",
                        "durationMs": 0,
                        "message": "步骤已禁用",
                        "pageUrl": page.url if page else start_url,
                    }
                    result_steps.append(skipped_result)
                    finished_steps += 1
                    await cls._emit_run_event(
                        event_sender,
                        event_type="web_run_step",
                        run_id=run_id,
                        payload=cls._build_step_finished_payload(
                            skipped_result,
                            step_index=step_display_index,
                            total_steps=total_steps,
                            finished_steps=finished_steps,
                        ),
                    )
                    continue

                await cls._emit_run_event(
                    event_sender,
                    event_type="web_run_step",
                    run_id=run_id,
                    payload=cls._build_step_start_payload(
                        step,
                        step_index=step_display_index,
                        total_steps=total_steps,
                        finished_steps=finished_steps,
                        page_url=page.url if page else start_url,
                    ),
                )
                step_result = await cls._run_single_step(
                    page,
                    context,
                    step,
                    runtime_options=effective_runtime,
                    case_data=case_data,
                    cookie_rules=cookie_rules,
                    cookie_variables=cookie_variables,
                    run_id=run_id,
                    event_sender=event_sender,
                )
                step_result["stepIndex"] = step_display_index
                if active_session.cancel_event.is_set():
                    step_result["message"] = "执行已取消"
                    step_result["error"] = "执行已取消"
                    step_result["errorMessage"] = "执行已取消"
                    step_result["status"] = "failed"
                result_steps.append(step_result)
                finished_steps += 1
                await cls._emit_run_event(
                    event_sender,
                    event_type="web_run_step",
                    run_id=run_id,
                    payload=cls._build_step_finished_payload(
                        step_result,
                        step_index=step_display_index,
                        total_steps=total_steps,
                        finished_steps=finished_steps,
                    ),
                )
                # 失败步骤自动截图上报（配置任务产物链路；截图失败不影响主流程）。
                if step_result["status"] == "failed" and page is not None:
                    shot_b64 = await _capture_step_screenshot_b64(page)
                    artifact_event = _build_step_screenshot_event(run_id, step_result, shot_b64)
                    if artifact_event and event_sender is not None:
                        try:
                            await event_sender(artifact_event)
                        except Exception as exc:
                            logger.debug(f"发送步骤截图事件失败（忽略）: error={exc}")
                if active_session.cancel_event.is_set():
                    overall_success = False
                    break
                if step_result["status"] != "passed":
                    overall_success = False
                    if not _continue_on_failure(step, effective_runtime):
                        break
                think_time_ms = _step_think_time_ms(step, effective_runtime, case_data)
                if think_time_ms > 0 and _has_following_enabled_step(steps, step_index):
                    await asyncio.sleep(think_time_ms / 1000.0)
                    step_result["thinkTimeMs"] = think_time_ms

            runtime_debug.setdefault(
                "beforeStartCookieApply",
                {
                    "stage": "before_start",
                    "targetUrl": start_url,
                    "targetHost": _host_from_url(start_url),
                    "appliedCount": 0,
                    "rules": [],
                    "appliedCookies": [],
                },
            )
            await _append_persist_final_state_for_sync(
                runtime_debug,
                context,
                effective_runtime,
                persist_enabled=context_state_path is not None,
            )
            response_payload = {
                "request_type": 3,
                "command": "continue_run_case",
                "success": overall_success,
                "status": "success" if overall_success else "failed",
                "result": {
                    "steps": result_steps,
                    "pageUrl": page.url if page else start_url,
                    "runtimeDebug": runtime_debug,
                },
            }
            await cls._emit_run_event(
                event_sender,
                event_type="web_run_finished",
                run_id=run_id,
                payload={
                    "phase": "finished",
                    "success": overall_success,
                    "steps": result_steps,
                    "pageUrl": page.url if page else start_url,
                    "runtimeDebug": runtime_debug,
                    "progress": {
                        "totalSteps": total_steps,
                        "finishedSteps": finished_steps,
                        "runningStepIndex": None,
                    },
                },
                message="执行完成" if overall_success else "执行失败",
            )
        except Exception as exc:
            logger.exception(exc)
            runtime_debug.setdefault(
                "beforeStartCookieApply",
                {
                    "stage": "before_start",
                    "targetUrl": start_url,
                    "targetHost": _host_from_url(start_url),
                    "appliedCount": 0,
                    "rules": [],
                    "appliedCookies": [],
                },
            )
            await _append_persist_final_state_for_sync(
                runtime_debug,
                context,
                effective_runtime,
                persist_enabled=context_state_path is not None,
            )
            response_payload = {
                "request_type": 3,
                "command": "continue_run_case",
                "success": False,
                "status": "failed",
                "message": "执行已取消"
                if active_session.cancel_event.is_set()
                else str(exc),
                "result": {
                    "steps": result_steps,
                    "pageUrl": page.url if page else start_url,
                    "runtimeDebug": runtime_debug,
                },
            }
            await cls._emit_run_event(
                event_sender,
                event_type="web_run_error",
                run_id=run_id,
                payload={
                    "phase": "failed",
                    "success": False,
                    "steps": result_steps,
                    "pageUrl": page.url if page else start_url,
                    "runtimeDebug": runtime_debug,
                    "progress": {
                        "totalSteps": total_steps,
                        "finishedSteps": finished_steps,
                        "runningStepIndex": None,
                    },
                },
                message=response_payload.get("message") or str(exc),
            )
        finally:
            async with cls._lock:
                cls._active_runs.pop(run_id, None)
            cancelled = active_session.cancel_event.is_set()
            if (
                cancelled
                or prepared.close_browser_on_finish
                or browser is None
                or playwright is None
            ):
                await _save_context_state_if_needed(
                    context, context_state_path, effective_runtime
                )
                await _close_playwright_objects(page, context, browser, playwright)
            else:
                retained_session_id = uuid.uuid4().hex
                retained_session = RetainedRunSession(
                    session_id=retained_session_id,
                    playwright=playwright,
                    browser=browser,
                    context=context,
                    page=page,
                    context_state_path=context_state_path,
                    persist_context_runtime=effective_runtime,
                )
                async with cls._lock:
                    cls._retained_runs[retained_session_id] = retained_session

        if isinstance(response_payload.get("result"), dict):
            response_payload["result"]["browserRetained"] = (
                retained_session_id is not None
            )
            if retained_session_id is not None:
                response_payload["result"]["retainedSessionId"] = retained_session_id
        return response_payload

    @classmethod
    async def _stop_run_case(cls, req_data: dict[str, Any]) -> dict[str, Any]:
        run_id = _as_int(
            req_data.get("webCaseRunId") or req_data.get("web_case_run_id"), 0
        )
        if run_id <= 0:
            return {
                "request_type": 3,
                "command": "stop_run_case",
                "success": False,
                "status": "failed",
                "message": "webCaseRunId 不能为空",
            }
        reason = (
            str(req_data.get("reason") or "已手动停止执行").strip() or "已手动停止执行"
        )

        async with cls._lock:
            active_session = cls._active_runs.pop(run_id, None)
            prepared_session = cls._prepared_runs.pop(run_id, None)

        released = False
        if active_session is not None:
            released = True
            try:
                await active_session.request_cancel()
            except Exception as exc:
                logger.exception(exc)
        if prepared_session is not None:
            released = True
            try:
                await prepared_session.close()
            except Exception as exc:
                logger.exception(exc)

        return {
            "request_type": 3,
            "command": "stop_run_case",
            "success": True,
            "status": "stopped",
            "message": reason if released else "执行会话已结束，无需停止",
            "result": {
                "webCaseRunId": run_id,
                "released": released,
                "reason": reason,
            },
        }

    @classmethod
    async def _cancel_run_case(cls, req_data: dict[str, Any]) -> dict[str, Any]:
        run_id = _as_int(
            req_data.get("webCaseRunId") or req_data.get("web_case_run_id"), 0
        )
        if run_id <= 0:
            return {
                "request_type": 3,
                "command": "cancel_run_case",
                "success": False,
                "status": "failed",
                "message": "webCaseRunId 不能为空",
            }
        reason = (
            str(req_data.get("reason") or "已取消执行准备").strip() or "已取消执行准备"
        )

        async with cls._lock:
            prepared_session = cls._prepared_runs.pop(run_id, None)
            active_session = cls._active_runs.pop(run_id, None)

        released = False
        if prepared_session is not None:
            released = True
            try:
                await prepared_session.close()
            except Exception as exc:
                logger.exception(exc)
        elif active_session is not None:
            # 并发场景下可能已经从“准备态”切到“执行中”，这里兜底中断，避免资源泄漏。
            released = True
            try:
                await active_session.request_cancel()
            except Exception as exc:
                logger.exception(exc)

        return {
            "request_type": 3,
            "command": "cancel_run_case",
            "success": True,
            "status": "cancelled",
            "message": reason if released else "执行准备会话已结束",
            "result": {
                "webCaseRunId": run_id,
                "released": released,
                "reason": reason,
            },
        }

    @classmethod
    async def _cancel_recording_prepare(
        cls, req_data: dict[str, Any]
    ) -> dict[str, Any]:
        recording_id = _as_int(req_data.get("recordingId"), 0)
        if recording_id <= 0:
            return {
                "request_type": 3,
                "command": "cancel_recording_prepare",
                "success": False,
                "status": "failed",
                "message": "recordingId 不能为空",
            }
        reason = (
            str(req_data.get("reason") or "已取消录制准备").strip() or "已取消录制准备"
        )

        async with cls._lock:
            session = cls._recorders.pop(recording_id, None)
            retained_session = cls._retained_sessions.pop(recording_id, None)

        released = False
        if session is not None:
            released = True
            try:
                await session.disable_recording()
            except Exception as exc:
                logger.debug(f"取消录制准备时停用录制失败: {exc}")
            try:
                await session.close()
            except Exception as exc:
                logger.exception(exc)
        if retained_session is not None:
            released = True
            try:
                await retained_session.close()
            except Exception as exc:
                logger.exception(exc)

        return {
            "request_type": 3,
            "command": "cancel_recording_prepare",
            "success": True,
            "status": "cancelled",
            "message": reason if released else "录制准备会话已结束",
            "result": {
                "recordingId": recording_id,
                "released": released,
                "reason": reason,
            },
        }

    @classmethod
    async def _run_case(
        cls,
        req_data: dict[str, Any],
        event_sender: EventSender | None = None,
    ) -> dict[str, Any]:
        run_id = _as_int(
            req_data.get("webCaseRunId") or req_data.get("web_case_run_id"), 0
        )
        case_data = _as_dict(req_data.get("caseData"))
        runtime_options = _as_dict(req_data.get("runtimeOptions"))
        effective_runtime = _resolve_runtime_settings(case_data, runtime_options)
        browser_name = str(
            effective_runtime.get("browserName")
            or case_data.get("browserName")
            or "chromium"
        )
        headless = bool(
            effective_runtime.get("headless", case_data.get("headless", True))
        )
        close_browser_on_finish = effective_runtime.get("closeBrowserOnFinish")
        if close_browser_on_finish is None:
            close_browser_on_finish = True
        else:
            close_browser_on_finish = bool(close_browser_on_finish)
        runtime_variables = _resolve_runtime_variables(effective_runtime)
        start_url = str(
            effective_runtime.get("startUrl") or case_data.get("startUrl") or ""
        )
        start_url = _interpolate_string(start_url, runtime_variables)
        reuse_retained_session_id = _resolve_reuse_retained_session_id(
            effective_runtime
        )
        steps = case_data.get("steps") or []
        if not isinstance(steps, list):
            steps = []

        result_steps: list[dict[str, Any]] = []
        total_steps = len(steps)
        finished_steps = 0
        playwright = None
        browser = None
        context = None
        page = None
        response_payload: dict[str, Any]
        retained_session_id: str | None = None
        context_state_path: Path | None = None
        cookie_variables: dict[str, Any] = {}
        cookie_rules: list[dict[str, Any]] = []
        runtime_debug: dict[str, Any] = {}
        active_session = (
            ActiveRunSession(run_id=run_id, persist_context_runtime=effective_runtime)
            if run_id > 0
            else None
        )
        try:
            reused_session: RetainedRunSession | None = None
            if reuse_retained_session_id:
                async with cls._lock:
                    reused_session = cls._retained_runs.pop(
                        reuse_retained_session_id, None
                    )
            if (
                reused_session is not None
                and reused_session.playwright is not None
                and reused_session.browser is not None
                and reused_session.context is not None
                and reused_session.page is not None
            ):
                playwright = reused_session.playwright
                browser = reused_session.browser
                context = reused_session.context
                page = reused_session.page
                # 复用的保留页面同样补挂抑制监听（函数内幂等），避免旧会话创建的页面缺监听
                _suppress_replay_file_chooser(page)
                context_state_path = reused_session.context_state_path
                runtime_debug["reusedRetainedSession"] = True
                runtime_debug["reuseRetainedSessionId"] = reuse_retained_session_id
            else:
                if reused_session is not None:
                    await reused_session.close()
                playwright, browser = await start_playwright_browser(
                    browser_name,
                    headless=headless,
                    request_options=effective_runtime,
                )
                context, context_state_path = await _create_browser_context(
                    browser,
                    runtime_options=effective_runtime,
                    browser_name=browser_name,
                    start_url=start_url,
                    default_scope=f"run-{run_id}" if run_id > 0 else "run-default",
                )
                page = await context.new_page()
                # 回放会话抑制原生文件选择弹窗，文件由 upload_file 步骤自动注入
                _suppress_replay_file_chooser(page)
                runtime_debug["reusedRetainedSession"] = False
                if reuse_retained_session_id:
                    runtime_debug["reuseRetainedSessionId"] = reuse_retained_session_id
                    runtime_debug["reuseRetainedSessionMiss"] = True

            if active_session is not None:
                active_session.page = page
                active_session.context = context
                active_session.browser = browser
                active_session.playwright = playwright
                active_session.context_state_path = context_state_path
                async with cls._lock:
                    cls._active_runs[run_id] = active_session

            cookie_variables = runtime_variables
            cookie_rules = _normalize_cookie_rules(effective_runtime)
            runtime_debug = {
                **runtime_debug,
                "stateSourceType": _resolve_state_source_type(effective_runtime),
                "credentialBindingId": str(effective_runtime.get("credentialBindingId") or "").strip(),
                "cookieRuleCount": len(cookie_rules),
                "cookieVariableKeys": sorted(cookie_variables.keys()),
                "runtimeVariableKeys": sorted(cookie_variables.keys()),
            }
            _attach_runtime_persist_debug(
                runtime_debug,
                effective_runtime,
                browser_name=browser_name,
                persist_enabled=context_state_path is not None,
                context_state_path=context_state_path,
            )
            if start_url:
                before_start_cookie_apply = await _apply_cookie_rules(
                    context,
                    target_url=start_url,
                    stage="before_start",
                    cookie_rules=cookie_rules,
                    variables=cookie_variables,
                )
                runtime_debug["beforeStartCookieApply"] = before_start_cookie_apply or {
                    "stage": "before_start",
                    "targetUrl": start_url,
                    "targetHost": _host_from_url(start_url),
                    "appliedCount": 0,
                    "rules": [],
                    "appliedCookies": [],
                }
                runtime_debug[
                    "contextCookiesBeforeGoto"
                ] = await _capture_context_cookies_for_debug(
                    context,
                    target_url=start_url,
                )
            if start_url:
                await page.goto(
                    start_url,
                    timeout=_step_timeout_ms({}, effective_runtime, case_data),
                )
                runtime_debug[
                    "contextCookiesAfterGoto"
                ] = await _capture_context_cookies_for_debug(
                    context,
                    target_url=start_url,
                )
            runtime_debug["manualLoginGate"] = await _wait_manual_login_if_needed(
                page,
                effective_runtime,
                stage="before_case_steps",
            )
            await cls._emit_run_event(
                event_sender,
                event_type="web_run_status",
                run_id=run_id,
                payload={
                    "phase": "running",
                    "awaitingManualConfirm": False,
                    "manualLoginStatus": "running",
                    "pageUrl": page.url if page else start_url,
                    "runtimeDebug": runtime_debug,
                    "progress": {
                        "totalSteps": total_steps,
                        "finishedSteps": finished_steps,
                        "runningStepIndex": None,
                    },
                },
            )
            overall_success = True
            for step_index, raw_step in enumerate(steps):
                if active_session is not None and active_session.cancel_event.is_set():
                    raise RuntimeError("执行已取消")
                step = _as_dict(raw_step)
                step_display_index = step_index + 1
                if not bool(step.get("enabled", True)):
                    skipped_result = {
                        "stepId": step.get("stepId") or step.get("step_id"),
                        "stepIndex": step_display_index,
                        "stepName": step.get("stepName")
                        or step.get("step_name")
                        or "step",
                        "status": "skipped",
                        "durationMs": 0,
                        "message": "步骤已禁用",
                        "pageUrl": page.url if page else start_url,
                    }
                    result_steps.append(skipped_result)
                    finished_steps += 1
                    await cls._emit_run_event(
                        event_sender,
                        event_type="web_run_step",
                        run_id=run_id,
                        payload=cls._build_step_finished_payload(
                            skipped_result,
                            step_index=step_display_index,
                            total_steps=total_steps,
                            finished_steps=finished_steps,
                        ),
                    )
                    continue

                await cls._emit_run_event(
                    event_sender,
                    event_type="web_run_step",
                    run_id=run_id,
                    payload=cls._build_step_start_payload(
                        step,
                        step_index=step_display_index,
                        total_steps=total_steps,
                        finished_steps=finished_steps,
                        page_url=page.url if page else start_url,
                    ),
                )
                step_result = await cls._run_single_step(
                    page,
                    context,
                    step,
                    runtime_options=effective_runtime,
                    case_data=case_data,
                    cookie_rules=cookie_rules,
                    cookie_variables=cookie_variables,
                    run_id=run_id,
                    event_sender=event_sender,
                )
                step_result["stepIndex"] = step_display_index
                if active_session is not None and active_session.cancel_event.is_set():
                    step_result["message"] = "执行已取消"
                    step_result["error"] = "执行已取消"
                    step_result["errorMessage"] = "执行已取消"
                    step_result["status"] = "failed"
                result_steps.append(step_result)
                finished_steps += 1
                await cls._emit_run_event(
                    event_sender,
                    event_type="web_run_step",
                    run_id=run_id,
                    payload=cls._build_step_finished_payload(
                        step_result,
                        step_index=step_display_index,
                        total_steps=total_steps,
                        finished_steps=finished_steps,
                    ),
                )
                # 失败步骤自动截图上报（配置任务产物链路；截图失败不影响主流程）。
                if step_result["status"] == "failed" and page is not None:
                    shot_b64 = await _capture_step_screenshot_b64(page)
                    artifact_event = _build_step_screenshot_event(run_id, step_result, shot_b64)
                    if artifact_event and event_sender is not None:
                        try:
                            await event_sender(artifact_event)
                        except Exception as exc:
                            logger.debug(f"发送步骤截图事件失败（忽略）: error={exc}")
                if active_session is not None and active_session.cancel_event.is_set():
                    overall_success = False
                    break
                if step_result["status"] != "passed":
                    overall_success = False
                    if not _continue_on_failure(step, effective_runtime):
                        break
                think_time_ms = _step_think_time_ms(step, effective_runtime, case_data)
                if think_time_ms > 0 and _has_following_enabled_step(steps, step_index):
                    await asyncio.sleep(think_time_ms / 1000.0)
                    step_result["thinkTimeMs"] = think_time_ms
            runtime_debug.setdefault(
                "beforeStartCookieApply",
                {
                    "stage": "before_start",
                    "targetUrl": start_url,
                    "targetHost": _host_from_url(start_url),
                    "appliedCount": 0,
                    "rules": [],
                    "appliedCookies": [],
                },
            )
            runtime_debug.setdefault(
                "manualLoginGate",
                {
                    "enabled": False,
                    "waitSec": 0,
                    "waitedSec": 0,
                    "stage": "before_case_steps",
                },
            )
            await _append_persist_final_state_for_sync(
                runtime_debug,
                context,
                effective_runtime,
                persist_enabled=context_state_path is not None,
            )
            response_payload = {
                "request_type": 3,
                "command": "run_case",
                "success": overall_success,
                "status": "success" if overall_success else "failed",
                "result": {
                    "steps": result_steps,
                    "pageUrl": page.url if page else start_url,
                    "runtimeDebug": runtime_debug,
                },
            }
            await cls._emit_run_event(
                event_sender,
                event_type="web_run_finished",
                run_id=run_id,
                payload={
                    "phase": "finished",
                    "success": overall_success,
                    "steps": result_steps,
                    "pageUrl": page.url if page else start_url,
                    "runtimeDebug": runtime_debug,
                    "progress": {
                        "totalSteps": total_steps,
                        "finishedSteps": finished_steps,
                        "runningStepIndex": None,
                    },
                },
                message="执行完成" if overall_success else "执行失败",
            )
        except Exception as exc:
            logger.exception(exc)
            runtime_debug.setdefault(
                "beforeStartCookieApply",
                {
                    "stage": "before_start",
                    "targetUrl": start_url,
                    "targetHost": _host_from_url(start_url),
                    "appliedCount": 0,
                    "rules": [],
                    "appliedCookies": [],
                },
            )
            runtime_debug.setdefault(
                "manualLoginGate",
                {
                    "enabled": False,
                    "waitSec": 0,
                    "waitedSec": 0,
                    "stage": "before_case_steps",
                },
            )
            await _append_persist_final_state_for_sync(
                runtime_debug,
                context,
                effective_runtime,
                persist_enabled=context_state_path is not None,
            )
            response_payload = {
                "request_type": 3,
                "command": "run_case",
                "success": False,
                "status": "failed",
                "message": "执行已取消"
                if active_session is not None and active_session.cancel_event.is_set()
                else str(exc),
                "result": {
                    "steps": result_steps,
                    "pageUrl": page.url if page else start_url,
                    "runtimeDebug": runtime_debug,
                },
            }
            await cls._emit_run_event(
                event_sender,
                event_type="web_run_error",
                run_id=run_id,
                payload={
                    "phase": "failed",
                    "success": False,
                    "steps": result_steps,
                    "pageUrl": page.url if page else start_url,
                    "runtimeDebug": runtime_debug,
                    "progress": {
                        "totalSteps": total_steps,
                        "finishedSteps": finished_steps,
                        "runningStepIndex": None,
                    },
                },
                message=response_payload.get("message") or str(exc),
            )
        finally:
            cancelled = (
                active_session.cancel_event.is_set()
                if active_session is not None
                else False
            )
            if run_id > 0:
                async with cls._lock:
                    cls._active_runs.pop(run_id, None)
            if (
                cancelled
                or close_browser_on_finish
                or browser is None
                or playwright is None
            ):
                await _save_context_state_if_needed(
                    context, context_state_path, effective_runtime
                )
                await _close_playwright_objects(page, context, browser, playwright)
            else:
                retained_session_id = uuid.uuid4().hex
                retained_session = RetainedRunSession(
                    session_id=retained_session_id,
                    playwright=playwright,
                    browser=browser,
                    context=context,
                    page=page,
                    context_state_path=context_state_path,
                    persist_context_runtime=effective_runtime,
                )
                page = None
                context = None
                browser = None
                playwright = None
                async with cls._lock:
                    cls._retained_runs[retained_session_id] = retained_session

        if isinstance(response_payload.get("result"), dict):
            response_payload["result"]["browserRetained"] = (
                retained_session_id is not None
            )
            if retained_session_id is not None:
                response_payload["result"]["retainedSessionId"] = retained_session_id
        return response_payload

    @classmethod
    async def _run_single_step(
        cls,
        page: Any,
        context: Any,
        step: dict[str, Any],
        *,
        runtime_options: dict[str, Any],
        case_data: dict[str, Any],
        cookie_rules: list[dict[str, Any]],
        cookie_variables: dict[str, Any],
        run_id: int = 0,
        event_sender: EventSender | None = None,
    ) -> dict[str, Any]:
        action_type = (
            str(step.get("actionType") or step.get("action_type") or "").strip().lower()
        )
        step_id = step.get("stepId") or step.get("step_id")
        step_name = (
            step.get("stepName") or step.get("step_name") or action_type or "step"
        )
        params = _interpolate_runtime_value(
            _as_dict(step.get("params")), cookie_variables
        )
        if not isinstance(params, dict):
            params = _as_dict(step.get("params"))
        assertions = _interpolate_runtime_value(
            _as_list(step.get("assertions")), cookie_variables
        )
        if not isinstance(assertions, list):
            assertions = _as_list(step.get("assertions"))
        timeout_ms = _step_timeout_ms(step, runtime_options, case_data)
        started_at = time.perf_counter()
        step_deadline = started_at + (max(timeout_ms, 500) / 1000.0)
        attempts: list[dict[str, Any]] = []
        cookie_apply: dict[str, Any] | None = None
        try:
            if action_type == "goto":
                cookie_apply = await _apply_cookie_rules(
                    context,
                    target_url=str(params.get("url") or ""),
                    stage="before_goto",
                    cookie_rules=cookie_rules,
                    variables=cookie_variables,
                )
            else:
                cookie_apply = await _apply_cookie_rules(
                    context,
                    target_url=str(page.url or ""),
                    stage="before_step",
                    cookie_rules=cookie_rules,
                    variables=cookie_variables,
                )
            locator = None
            if _action_requires_locator(action_type):
                locator, attempts = await cls._resolve_locator(
                    page,
                    step,
                    timeout_ms,
                    runtime_options=runtime_options,
                )
            action_result = await asyncio.wait_for(
                cls._capture_explicit_screenshot(
                    page,
                    step,
                    params,
                    runtime_options=runtime_options,
                    run_id=run_id,
                    event_sender=event_sender,
                    timeout_ms=timeout_ms,
                )
                if action_type == "capture_screenshot"
                else cls._execute_action(
                    page,
                    locator,
                    action_type,
                    params,
                    timeout_ms=timeout_ms,
                    runtime_options=runtime_options,
                    step=step,
                    run_id=run_id,
                    event_sender=event_sender,
                ),
                timeout=timeout_ms / 1000.0,
            )
            await cls._execute_assertions(
                page,
                locator,
                assertions,
                timeout_ms=timeout_ms,
                step_deadline=step_deadline,
                runtime_options=runtime_options,
            )
            result_payload = {
                "stepId": step_id,
                "stepName": step_name,
                "status": "passed",
                "durationMs": int((time.perf_counter() - started_at) * 1000),
                "attempts": attempts,
                "cookieApply": cookie_apply,
                "pageUrl": page.url,
            }
            if isinstance(action_result, dict) and action_type == "capture_screenshot":
                # 步骤结果只保留索引元数据，不携带截图正文。
                result_payload["evidence"] = {
                    key: action_result.get(key)
                    for key in (
                        "resourceId",
                        "objectKey",
                        "fileName",
                        "mimeType",
                        "fileSize",
                        "sha256",
                        "taskRunId",
                        "stageKey",
                        "stepId",
                        "evidenceType",
                        "evidenceKey",
                        "sequenceNo",
                        "capturedAt",
                        "maskApplied",
                        "expires",
                    )
                    if action_result.get(key) is not None
                }
            if isinstance(action_result, dict) and action_type == "upload_file":
                # 上传文件留存摘要（名称/大小/SHA-256/是否插值/留存相对路径），
                # 供运行记录核对"实际注入了什么文件"与插值替换结果。
                result_payload["uploadFiles"] = action_result.get("uploadFiles") or []
            return result_payload
        except Exception as exc:
            logger.exception(exc)
            error_message = str(exc or "").strip()
            if not error_message:
                if isinstance(exc, asyncio.TimeoutError):
                    error_message = f"步骤执行超时（>{timeout_ms}ms）"
                else:
                    error_message = f"{exc.__class__.__name__}"
            return {
                "stepId": step_id,
                "stepName": step_name,
                "status": "failed",
                "durationMs": int((time.perf_counter() - started_at) * 1000),
                "attempts": attempts,
                "cookieApply": cookie_apply,
                "pageUrl": page.url,
                "error": error_message,
                "errorMessage": error_message,
                "message": error_message,
                "errorType": exc.__class__.__name__,
            }

    @staticmethod
    def _build_locator_signature(locator_type: str, locator_value: dict[str, Any]) -> str:
        """
        构建定位器签名。

        :param locator_type: 定位器类型，如 css/text/role。
        :param locator_value: 定位器参数。
        :return: 可稳定比较的签名字符串。
        """
        normalized_type = str(locator_type or "").strip().lower()
        normalized_value = WebTestService._strip_locator_learning_meta(locator_value)
        try:
            payload = json.dumps(normalized_value or {}, sort_keys=True, ensure_ascii=False)
        except Exception:
            payload = json.dumps(_as_dict(normalized_value), sort_keys=True, ensure_ascii=False)
        return f"{normalized_type}:{payload}"

    @staticmethod
    def _strip_locator_learning_meta(locator_value: Any) -> dict[str, Any]:
        """
        移除定位器参数中的学习元信息，保证签名与哈希稳定。

        :param locator_value: 原始定位器参数。
        :return: 去除学习字段后的定位器参数副本。
        """
        value = _as_dict(locator_value)
        if not value:
            return {}
        sanitized = dict(value)
        sanitized.pop("__qtrLearning", None)
        sanitized.pop("__qtr_learning", None)
        return sanitized

    @staticmethod
    def _extract_persisted_locator_learning_meta(locator_value: Any) -> dict[str, Any]:
        """
        提取定位器参数中的持久化学习元信息。

        :param locator_value: 原始定位器参数。
        :return: 标准化后的学习元信息，包含 failCount/successCount/preferred/disabled。
        """
        value = _as_dict(locator_value)
        raw_meta = value.get("__qtrLearning")
        if raw_meta is None:
            raw_meta = value.get("__qtr_learning")
        meta = _as_dict(raw_meta)
        return {
            "failCount": max(_as_int(meta.get("failCount"), 0), 0),
            "successCount": max(_as_int(meta.get("successCount"), 0), 0),
            "preferred": _as_bool(meta.get("preferred"), False),
            "disabled": _as_bool(meta.get("disabled"), False),
        }

    @classmethod
    def _build_locator_learning_key(
        cls,
        step: dict[str, Any],
        target_snapshot: dict[str, Any],
        candidates: list[dict[str, Any]],
    ) -> str:
        """
        生成定位器学习键。

        :param step: 当前步骤对象。
        :param target_snapshot: 当前步骤快照对象。
        :param candidates: 归一化后的候选定位器列表。
        :return: 用于跨执行复用学习结果的键。
        """
        step_id = str(step.get("stepId") or step.get("step_id") or "").strip()
        if step_id:
            return f"step:{step_id}"

        fingerprint = str(
            target_snapshot.get("fingerprint")
            or target_snapshot.get("targetFingerprint")
            or ""
        ).strip()
        if fingerprint:
            return f"fp:{fingerprint}"

        action_type = str(step.get("actionType") or step.get("action_type") or "").strip().lower()
        stable_payload = [
            {
                "type": item.get("locatorType"),
                "value": cls._strip_locator_learning_meta(item.get("locatorValue")),
            }
            for item in candidates
        ]
        raw = json.dumps(
            {"actionType": action_type, "locators": stable_payload},
            sort_keys=True,
            ensure_ascii=False,
        )
        return f"anon:{hashlib.sha1(raw.encode('utf-8')).hexdigest()}"

    @classmethod
    def _resolve_locator_learning_hint(cls, learning_key: str) -> dict[str, Any]:
        """
        获取定位器学习提示（不存在则初始化）。

        :param learning_key: 步骤学习键。
        :return: 学习提示结构，包含 preferred/failCounts/successCounts/disabled。
        """
        if not learning_key:
            return {"preferred": "", "failCounts": {}, "successCounts": {}, "disabled": []}
        hint = cls._locator_learning_hints.get(learning_key)
        if not isinstance(hint, dict):
            hint = {"preferred": "", "failCounts": {}, "successCounts": {}, "disabled": []}
            cls._locator_learning_hints[learning_key] = hint
        hint.setdefault("preferred", "")
        hint.setdefault("failCounts", {})
        hint.setdefault("successCounts", {})
        hint.setdefault("disabled", [])
        if not isinstance(hint["failCounts"], dict):
            hint["failCounts"] = {}
        if not isinstance(hint["successCounts"], dict):
            hint["successCounts"] = {}
        if not isinstance(hint["disabled"], list):
            hint["disabled"] = []
        return hint

    @classmethod
    def _record_locator_learning_result(
        cls,
        learning_key: str,
        attempts: list[dict[str, Any]],
        success_signature: str,
    ) -> None:
        """
        记录定位器学习结果：成功定位器前置，反复失败定位器停用。

        :param learning_key: 步骤学习键。
        :param attempts: 本次定位尝试记录。
        :param success_signature: 本次成功命中的定位器签名。
        """
        success_signature = str(success_signature or "").strip()
        if not learning_key or not success_signature:
            return

        hint = cls._resolve_locator_learning_hint(learning_key)
        fail_counts = _as_dict(hint.get("failCounts"))
        success_counts = _as_dict(hint.get("successCounts"))
        disabled_set = {str(item or "") for item in _as_list(hint.get("disabled")) if str(item or "").strip()}

        success_counts[success_signature] = _as_int(success_counts.get(success_signature), 0) + 1
        fail_counts[success_signature] = max(_as_int(fail_counts.get(success_signature), 0) - 1, 0)
        disabled_set.discard(success_signature)

        for attempt in attempts:
            signature = str(attempt.get("signature") or "").strip()
            if not signature or signature == success_signature:
                continue
            if _as_int(attempt.get("tries"), 0) <= 0:
                continue
            raw_count = _as_int(attempt.get("rawCount"), -1)
            failed_this_round = bool(attempt.get("error")) or raw_count != 1
            if not failed_this_round:
                continue
            fail_counts[signature] = _as_int(fail_counts.get(signature), 0) + 1
            success_count = _as_int(success_counts.get(signature), 0)
            if success_count <= 0 and fail_counts[signature] >= cls._locator_disable_threshold:
                disabled_set.add(signature)

        hint["preferred"] = success_signature
        hint["failCounts"] = fail_counts
        hint["successCounts"] = success_counts
        hint["disabled"] = sorted(disabled_set)

    @classmethod
    async def _resolve_locator(
        cls,
        page: Any,
        step: dict[str, Any],
        timeout_ms: int,
        *,
        runtime_options: dict[str, Any] | None = None,
    ) -> tuple[Any, list[dict[str, Any]]]:
        """解析步骤定位器，优先真实唯一命中，其次可见唯一，最后才使用显式索引兜底。"""
        runtime_options = _as_dict(runtime_options)
        # 定位器值支持运行时变量插值（${var} / {{var}}），与 params 同源同语法，
        # 用于按变量过滤文本定位（如 li.active-result:has-text("${storeId}")）
        locator_variables = _resolve_runtime_variables(runtime_options)
        target_snapshot = _as_dict(
            _interpolate_runtime_value(
                step.get("targetSnapshot") or step.get("target_snapshot"),
                locator_variables,
            )
        )
        target_text = _normalize_assert_text(
            target_snapshot.get("elementText") or target_snapshot.get("element_text")
        )
        raw_locators = target_snapshot.get("locators") or []
        if not raw_locators:
            raise RuntimeError("当前步骤缺少定位器配置")

        normalized_candidates: list[dict[str, Any]] = []
        for index, raw_locator in enumerate(raw_locators):
            locator_def = _as_dict(raw_locator)
            if locator_def.get("enabled") is False:
                continue
            locator_type = (
                str(
                    locator_def.get("locatorType")
                    or locator_def.get("locator_type")
                    or ""
                )
                .strip()
                .lower()
            )
            if not locator_type:
                continue
            locator_value_source = locator_def.get("locatorValue")
            if locator_value_source is None:
                locator_value_source = locator_def.get("locator_value")
            if isinstance(locator_value_source, dict):
                locator_value = _as_dict(locator_value_source)
            elif locator_type in {"css", "xpath"} and locator_value_source not in (
                None,
                "",
            ):
                locator_value = {"selector": str(locator_value_source)}
            else:
                locator_value = {}
            persisted_learning_meta = cls._extract_persisted_locator_learning_meta(
                locator_value
            )
            normalized_candidates.append(
                {
                    "locatorSnapshotId": _as_int(
                        locator_def.get("locatorSnapshotId")
                        if locator_def.get("locatorSnapshotId") is not None
                        else locator_def.get("locator_snapshot_id"),
                        0,
                    ) or None,
                    "locatorType": locator_type,
                    "locatorValue": locator_value,
                    "signature": cls._build_locator_signature(locator_type, locator_value),
                    "persistedLearning": persisted_learning_meta,
                    "priority": _as_int(locator_def.get("priority"), index),
                    "index": index,
                    "uniqueness": str(locator_def.get("uniqueness") or "")
                    .strip()
                    .lower(),
                    "targetIndex": locator_def.get(
                        "targetIndex", locator_def.get("target_index")
                    ),
                    "matchCount": locator_def.get(
                        "matchCount", locator_def.get("match_count")
                    ),
                }
            )

        if not normalized_candidates:
            raise RuntimeError("当前步骤没有可用(启用)定位器")

        learning_key = cls._build_locator_learning_key(step, target_snapshot, normalized_candidates)
        learning_hint = cls._resolve_locator_learning_hint(learning_key)
        preferred_signature = str(learning_hint.get("preferred") or "").strip()
        fail_counts = _as_dict(learning_hint.get("failCounts"))
        disabled_signatures = {
            str(item or "").strip()
            for item in _as_list(learning_hint.get("disabled"))
            if str(item or "").strip()
        }

        for item in normalized_candidates:
            signature = str(item.get("signature") or "").strip()
            persisted_learning = _as_dict(item.get("persistedLearning"))
            memory_preferred = bool(signature and signature == preferred_signature)
            persisted_preferred = _as_bool(
                persisted_learning.get("preferred"), False
            )
            item["hintPreferRank"] = 0 if memory_preferred else (1 if persisted_preferred else 2)
            item["hintPreferred"] = bool(item["hintPreferRank"] < 2)
            item["hintFailCount"] = max(
                _as_int(fail_counts.get(signature), 0),
                _as_int(persisted_learning.get("failCount"), 0),
            )
            item["hintDisabled"] = bool(
                signature
                and (
                    signature in disabled_signatures
                    or _as_bool(persisted_learning.get("disabled"), False)
                )
                and signature != preferred_signature
                and item["hintPreferRank"] > 0
            )

        active_candidates = [
            item for item in normalized_candidates if not bool(item.get("hintDisabled"))
        ]
        candidates_for_run = active_candidates or normalized_candidates
        candidates_for_run.sort(
            key=lambda item: (
                _as_int(item.get("hintPreferRank"), 2),
                _as_int(item.get("hintFailCount"), 0),
                _as_int(item.get("priority"), 999),
                _LOCATOR_TYPE_WEIGHT.get(str(item.get("locatorType") or ""), 99),
                _as_int(item.get("index"), 0),
            )
        )

        attempts: list[dict[str, Any]] = [
            {
                "locatorSnapshotId": item.get("locatorSnapshotId"),
                "locatorType": item.get("locatorType"),
                "locatorValue": item.get("locatorValue"),
                "signature": item.get("signature"),
                "priority": item.get("priority"),
                "uniqueness": item.get("uniqueness"),
                "targetIndex": item.get("targetIndex"),
                "matchCount": item.get("matchCount"),
                "learningPreferred": bool(item.get("hintPreferred")),
                "learningFailCount": _as_int(item.get("hintFailCount"), 0),
                "learningDisabled": bool(item.get("hintDisabled")),
                "persistedLearning": item.get("persistedLearning"),
                "tries": 0,
            }
            for item in candidates_for_run
        ]

        started_at = time.perf_counter()
        deadline = started_at + (max(timeout_ms, 500) / 1000.0)
        indexed_fallback: Any | None = None
        indexed_fallback_hint = ""
        indexed_fallback_signature = ""
        index_mode = cls._resolve_locator_index_mode(runtime_options)
        while time.perf_counter() < deadline:
            for attempt in attempts:
                locator_type = str(attempt.get("locatorType") or "")
                locator_value = _as_dict(attempt.get("locatorValue"))
                attempt["tries"] = _as_int(attempt.get("tries"), 0) + 1
                remaining_ms = int((deadline - time.perf_counter()) * 1000)
                if remaining_ms <= 0:
                    break
                probe_timeout = max(min(remaining_ms, 350), 50)
                try:
                    # 先按“基础定位器（不带nth/index）”判断真实命中数量，避免误把索引后的单条当成唯一元素。
                    locator = cls._build_locator(
                        page, locator_type, locator_value, apply_index=False
                    )
                    await locator.first.wait_for(
                        state="attached", timeout=probe_timeout
                    )
                    raw_count = await locator.count()
                    attempt["rawCount"] = raw_count
                    if raw_count == 1:
                        attempt["selected"] = True
                        attempt["selectedBy"] = "unique"
                        cls._record_locator_learning_result(
                            learning_key, attempts, str(attempt.get("signature") or "")
                        )
                        return locator.first, attempts

                    if raw_count > 1:
                        try:
                            visible_locator = locator.locator(":visible")
                            visible_count = await visible_locator.count()
                            attempt["visibleCount"] = visible_count
                            if visible_count == 1:
                                await visible_locator.first.wait_for(
                                    state="visible", timeout=probe_timeout
                                )
                                attempt["message"] = (
                                    f"匹配到多个元素({raw_count})，已收敛到唯一可见元素"
                                )
                                attempt["selected"] = True
                                attempt["selectedBy"] = "visible_unique"
                                cls._record_locator_learning_result(
                                    learning_key, attempts, str(attempt.get("signature") or "")
                                )
                                return visible_locator.first, attempts
                        except Exception as visible_exc:
                            attempt["visibleError"] = str(visible_exc)

                        if target_text:
                            try:
                                text_locator = locator.filter(has_text=target_text)
                                text_count = await text_locator.count()
                                attempt["textCount"] = text_count
                                if text_count == 1:
                                    await text_locator.first.wait_for(
                                        state="attached", timeout=probe_timeout
                                    )
                                    attempt["message"] = (
                                        f"匹配到多个元素({raw_count})，已通过录制文本收敛"
                                    )
                                    attempt["selected"] = True
                                    attempt["selectedBy"] = "text_unique"
                                    cls._record_locator_learning_result(
                                        learning_key, attempts, str(attempt.get("signature") or "")
                                    )
                                    return text_locator.first, attempts

                                visible_text_locator = text_locator.locator(":visible")
                                visible_text_count = await visible_text_locator.count()
                                attempt["visibleTextCount"] = visible_text_count
                                if visible_text_count == 1:
                                    await visible_text_locator.first.wait_for(
                                        state="visible", timeout=probe_timeout
                                    )
                                    attempt["message"] = (
                                        f"匹配到多个元素({raw_count})，已通过可见文本收敛"
                                    )
                                    attempt["selected"] = True
                                    attempt["selectedBy"] = "visible_text_unique"
                                    cls._record_locator_learning_result(
                                        learning_key, attempts, str(attempt.get("signature") or "")
                                    )
                                    return visible_text_locator.first, attempts
                            except Exception as text_exc:
                                attempt["textError"] = str(text_exc)

                        locator_index = cls._resolve_locator_index(locator_value)
                        if locator_index is not None and 0 <= locator_index < raw_count:
                            try:
                                indexed_candidate = locator.nth(locator_index)
                                await indexed_candidate.wait_for(
                                    state="attached", timeout=probe_timeout
                                )
                                allow_immediate_index = bool(
                                    index_mode == "always"
                                    or (
                                        index_mode == "auto"
                                        and bool(attempt.get("learningPreferred"))
                                    )
                                )
                                if allow_immediate_index:
                                    attempt["fallbackIndex"] = locator_index
                                    attempt["message"] = (
                                        f"匹配到多个元素({raw_count})，按索引策略直接命中 nth={locator_index}"
                                    )
                                    attempt["selected"] = True
                                    attempt["selectedBy"] = "index_immediate"
                                    cls._record_locator_learning_result(
                                        learning_key,
                                        attempts,
                                        str(attempt.get("signature") or ""),
                                    )
                                    return indexed_candidate, attempts
                                attempt["fallbackIndex"] = locator_index
                                attempt["message"] = (
                                    f"匹配到多个元素({raw_count})，记录了索引兜底 nth={locator_index}"
                                )
                                if indexed_fallback is None:
                                    indexed_fallback = indexed_candidate
                                    indexed_fallback_hint = (
                                        f"{locator_type}#nth={locator_index}"
                                    )
                                    indexed_fallback_signature = str(
                                        attempt.get("signature") or ""
                                    )
                            except Exception as index_exc:
                                attempt["indexError"] = str(index_exc)
                        else:
                            attempt["message"] = f"匹配到多个元素({raw_count})"
                        continue
                    attempt["message"] = "未匹配到元素"
                except Exception as exc:
                    attempt["error"] = str(exc)
            await asyncio.sleep(0.05)

        elapsed_ms = int((time.perf_counter() - started_at) * 1000)
        if indexed_fallback is not None:
            # 防御：所有候选都解析到了元素但可见元素数全为 0 时，目标必然不可见
            #（典型场景：Ant Design 搜索下拉已关闭，搜索框隐藏但仍留在 DOM 里）。
            # 此时索引兜底会把内容敲进/点到隐藏元素上——无效动作却报 passed，
            # 还要硬等满步超时（实测 300s）。这里直接按定位失败抛错，
            # 让 fail_before/continue_on_failure 语义接管，日志给出真实原因。
            if cls._all_candidates_invisible(attempts):
                raise RuntimeError(
                    "步骤元素全部候选均无可见元素（元素在 DOM 中但处于隐藏状态，"
                    f"常见于下拉已关闭/页面结构变化），不做索引兜底: {json.dumps(attempts, ensure_ascii=False)}"
                )
            for item in attempts:
                if item.get("fallbackIndex") is not None:
                    item["message"] = (
                        item.get("message")
                        or "基础定位器存在多匹配，已启用录制索引兜底"
                    )
                    if not item.get("selected"):
                        item["selected"] = True
                        item["selectedBy"] = "index_fallback"
                        break
            logger.warning(
                f"步骤定位在 {elapsed_ms}ms 内未收敛唯一元素，使用索引兜底: {indexed_fallback_hint}"
            )
            cls._record_locator_learning_result(
                learning_key, attempts, indexed_fallback_signature
            )
            return indexed_fallback, attempts

        if any(_as_int(item.get("rawCount"), 0) > 1 for item in attempts):
            raise RuntimeError(
                f"未在 {elapsed_ms}ms 内唯一定位到步骤元素(存在多元素歧义): {json.dumps(attempts, ensure_ascii=False)}"
            )
        raise RuntimeError(
            f"未在 {elapsed_ms}ms 内定位到步骤元素: {json.dumps(attempts, ensure_ascii=False)}"
        )

    @classmethod
    def _build_locator(
        cls,
        page: Any,
        locator_type: str,
        locator_value: dict[str, Any],
        *,
        apply_index: bool = True,
    ) -> Any:
        """根据定位器类型构建 Playwright Locator，并应用可选 nth/index 精准索引。"""
        locator: Any
        if locator_type == "role":
            locator = page.get_by_role(
                locator_value.get("role", ""),
                name=locator_value.get("name"),
                exact=locator_value.get("exact", False),
            )
        elif locator_type == "label":
            locator = page.get_by_label(
                locator_value.get("text", ""), exact=locator_value.get("exact", False)
            )
        elif locator_type == "placeholder":
            locator = page.get_by_placeholder(
                locator_value.get("text", ""), exact=locator_value.get("exact", False)
            )
        elif locator_type == "text":
            locator = page.get_by_text(
                locator_value.get("text", ""), exact=locator_value.get("exact", False)
            )
        elif locator_type == "test_id":
            locator = page.get_by_test_id(locator_value.get("testId", ""))
        elif locator_type == "id":
            element_id = str(locator_value.get("id") or "").strip()
            if not element_id:
                raise RuntimeError("id 定位器缺少 id 参数")
            safe_id = element_id.replace('"', '\\"')
            locator = page.locator(f'[id="{safe_id}"]')
        elif locator_type == "name":
            element_name = str(locator_value.get("name") or "").strip()
            if not element_name:
                raise RuntimeError("name 定位器缺少 name 参数")
            safe_name = element_name.replace('"', '\\"')
            locator = page.locator(f'[name="{safe_name}"]')
        else:
            selector = locator_value.get("selector", "")
            selector = str(selector or "").strip()
            if not selector:
                raise RuntimeError(f"{locator_type} 定位器缺少 selector 参数")
            if locator_type == "xpath":
                locator = page.locator(f"xpath={selector}")
            else:
                locator = page.locator(selector)
        if not apply_index:
            return locator
        locator_index = cls._resolve_locator_index(locator_value)
        if locator_index is not None:
            return locator.nth(locator_index)
        return locator

    @staticmethod
    def _resolve_locator_index(locator_value: dict[str, Any]) -> int | None:
        """从定位器参数中提取显式索引，支持 nth/index/targetIndex。"""
        for key in ("nth", "index", "targetIndex", "target_index"):
            if key not in locator_value:
                continue
            candidate = locator_value.get(key)
            if candidate in (None, ""):
                continue
            index = _as_int(candidate, -1)
            if index >= 0:
                return index
        return None

    @staticmethod
    def _all_candidates_invisible(attempts: list[dict[str, Any]]) -> bool:
        """判断本轮全部候选是否"解析到元素但可见数为 0"。

        判定口径：至少存在一个候选产生过 rawCount（说明选择器语义有效、
        元素在 DOM 中），且所有产生了 rawCount 的候选 visibleCount 均为 0。
        visibleCount 只在 raw_count>1 时统计（唯一命中早 return 了），
        rawCount==1 的候选说明已唯一命中不可能走到兜底，因此不参与判定、
        也不影响"全隐藏"结论。没有 rawCount 的候选（attached 等待超时，
        元素根本不存在）视为无信息，不阻断判定。
        """
        has_resolved = False
        for item in attempts:
            raw_count = _as_int(item.get("rawCount"), 0)
            if raw_count <= 0:
                continue
            has_resolved = True
            if item.get("visibleCount") is None:
                # rawCount==1 的候选在唯一命中分支已返回；走到这里的候选
                # 都做过 :visible 统计，缺失说明该轮被异常打断，信息不足
                # 时保守放行（维持既有索引兜底行为）。
                return False
            if _as_int(item.get("visibleCount"), 0) > 0:
                return False
        return has_resolved

    @staticmethod
    def _resolve_locator_index_mode(runtime_options: dict[str, Any] | None) -> str:
        """
        解析索引定位策略模式。

        :param runtime_options: 运行时配置（支持顶层与 runtimeOverrides）。
        :return:
            - always: 多匹配且有 nth/index 时直接按索引命中；
            - auto: 仅学习为 preferred 的定位器在多匹配时直接按索引命中；
            - delayed: 始终先等待收敛唯一，超时后才索引兜底。
        """
        source = _as_dict(runtime_options)
        overrides = _as_dict(
            source.get("runtimeOverrides") or source.get("runtime_overrides")
        )
        candidates = [
            source.get("locatorIndexMode"),
            source.get("locator_index_mode"),
            source.get("locatorIndexStrategy"),
            source.get("locator_index_strategy"),
            source.get("locatorImmediateIndex"),
            source.get("locator_immediate_index"),
            overrides.get("locatorIndexMode"),
            overrides.get("locator_index_mode"),
            overrides.get("locatorIndexStrategy"),
            overrides.get("locator_index_strategy"),
            overrides.get("locatorImmediateIndex"),
            overrides.get("locator_immediate_index"),
        ]
        for candidate in candidates:
            if isinstance(candidate, bool):
                return "always" if candidate else "auto"
            normalized = str(candidate or "").strip().lower()
            if not normalized:
                continue
            if normalized in {"always", "immediate", "force", "on", "enabled"}:
                return "always"
            if normalized in {
                "delayed",
                "legacy",
                "wait",
                "off",
                "disabled",
                "false",
                "0",
            }:
                return "delayed"
            if normalized in {"auto", "learned", "preferred", "default", "true", "1"}:
                return "auto"
        return "auto"

    @classmethod
    async def _capture_explicit_screenshot(
        cls,
        page: Any,
        step: dict[str, Any],
        params: dict[str, Any],
        *,
        runtime_options: dict[str, Any],
        run_id: int,
        event_sender: EventSender | None,
        timeout_ms: int,
    ) -> dict[str, Any]:
        """执行显式截图步骤，正文只落 Agent 受控目录并上报元数据。"""
        wait_ms = max(
            _as_int(
                params.get("waitMs")
                or params.get("wait_ms")
                or params.get("durationMs")
                or params.get("duration_ms"),
                0,
            ),
            0,
        )
        if wait_ms:
            await asyncio.sleep(wait_ms / 1000.0)

        full_page = _as_bool(params.get("fullPage") or params.get("full_page"), False)
        raw_masks = params.get("maskSelectors") or params.get("mask_selectors") or []
        if isinstance(raw_masks, str):
            raw_masks = [raw_masks]
        mask_selectors = [str(item or "").strip() for item in raw_masks if str(item or "").strip()]
        mask_locators = [page.locator(selector) for selector in mask_selectors]
        screenshot_kwargs: dict[str, Any] = {
            "type": "png",
            "full_page": full_page,
            "timeout": timeout_ms,
        }
        if mask_locators:
            screenshot_kwargs["mask"] = mask_locators
        content = await page.screenshot(**screenshot_kwargs)

        step_id = str(step.get("stepId") or step.get("step_id") or "").strip()
        evidence_plan = _as_dict(runtime_options.get("evidencePlan"))
        plan_steps = _as_dict(evidence_plan.get("steps"))
        plan_item = _as_dict(plan_steps.get(step_id))
        evidence_type = str(
            params.get("evidenceType")
            or params.get("evidence_type")
            or plan_item.get("evidenceType")
            or "checkpoint_screenshot"
        ).strip()
        evidence_key = str(
            params.get("evidenceKey")
            or params.get("evidence_key")
            or plan_item.get("evidenceKey")
            or step_id
        ).strip()
        stage_key = str(
            plan_item.get("stageKey")
            or step.get("stageKey")
            or step.get("stage_key")
            or ""
        ).strip()
        sequence_no = max(_as_int(params.get("sequenceNo") or plan_item.get("sequenceNo"), 1), 1)
        captured_at = datetime.now(timezone.utc).isoformat(timespec="milliseconds").replace("+00:00", "Z")
        file_name = str(params.get("fileName") or f"{evidence_key or step_id or 'screenshot'}.png")
        root_value = (
            runtime_options.get("resourceApplicationRoot")
            or runtime_options.get("resource_application_root")
        )
        store = ResourceManifestStore(str(root_value).strip()) if str(root_value or "").strip() else ResourceManifestStore()
        # 证据保留时长从 Agent 可视化配置读取（默认 30 天），每次截图现构造即读到最新配置
        try:
            evidence_ttl_seconds = int(getattr(_AgentConfig.read_config(), "evidence_ttl_days", 30) or 30) * 86400
        except Exception:
            evidence_ttl_seconds = 30 * 86400
        metadata = AgentEvidenceFileService(store, manifest_ttl_seconds=evidence_ttl_seconds).save_screenshot(
            content,
            original_file_name=file_name,
            mime_type="image/png",
        )
        metadata.update(
            {
                "taskRunId": str(run_id),
                "stageKey": stage_key,
                "stepId": step_id,
                "evidenceType": evidence_type,
                "evidenceKey": evidence_key,
                "sequenceNo": sequence_no,
                "capturedAt": captured_at,
                "maskApplied": bool(mask_locators),
                "pageUrl": str(page.url or ""),
            }
        )
        if event_sender is not None and run_id > 0:
            event_payload = {
                "type": "web_run_artifact",
                "web_case_run_id": run_id,
                "taskRunId": str(run_id),
                "payload": {
                    "artifactType": "step_screenshot",
                    "providerType": "agent_local",
                    "agentCode": str(runtime_options.get("agentCode") or ""),
                    **metadata,
                },
            }
            try:
                await event_sender(event_payload)
            except Exception as exc:
                # 事件上报失败只导致服务端暂时缺少索引，不覆盖截图步骤本身的成功结果。
                logger.warning(f"显式截图元数据上报失败（不影响步骤）: run_id={run_id}, error={exc}")
        return metadata

    @classmethod
    async def _execute_action(
        cls,
        page: Any,
        locator: Any,
        action_type: str,
        params: dict[str, Any],
        *,
        timeout_ms: int,
        runtime_options: dict[str, Any] | None = None,
        step: dict[str, Any] | None = None,
        run_id: int = 0,
        event_sender: EventSender | None = None,
    ) -> None:
        if action_type == "goto":
            await page.goto(str(params.get("url") or ""), timeout=timeout_ms)
            return
        if action_type == "window_maximize":
            await _maximize_or_resize_window(
                page,
                params=params,
                maximize=True,
            )
            return
        if action_type == "set_window_size":
            await _maximize_or_resize_window(
                page,
                params=params,
                maximize=False,
            )
            return
        if action_type == "upload_file":
            upload_entries = _resolve_upload_file_entries(params, _as_dict(runtime_options))
            upload_paths = [path for path, _name in upload_entries]
            multiple = _as_bool(params.get("multiple"), False)
            if not multiple and len(upload_paths) > 1:
                raise UploadFileResolutionError("上传动作未启用多文件")
            # 内容插值：步骤配置 interpolateContent=true 时对副本做占位符渲染，
            # 变量与步骤参数插值同源（任务/版本/运行级合并）；受控原件不变。
            interpolate = _as_bool(params.get("interpolateContent"), False)
            if interpolate:
                for path, upload_name in upload_entries:
                    # 扩展名按"注入文件名"判断：manifest 落盘文件名是资源 ID
                    # （如 storage/resources/2065489922399232，无扩展名），
                    # 真实扩展名在 original_file_name 上；按受控路径判断会把
                    # 合法 xlsx 误判为不支持插值。没有原始名时才回退受控路径名。
                    interp_name = str(upload_name or "").strip() or path.name
                    if Path(interp_name).suffix.lower() not in SUPPORTED_UPLOAD_INTERP_SUFFIXES:
                        raise UploadContentRenderError(
                            f"文件 {interp_name} 不支持内容插值，仅支持 "
                            f"{'、'.join(sorted(SUPPORTED_UPLOAD_INTERP_SUFFIXES))}；"
                            "如无需替换内容请关闭「内容插值」开关"
                        )
            staged_paths = _stage_upload_files(
                upload_entries,
                interpolate=interpolate,
                variables=_resolve_runtime_variables(_as_dict(runtime_options)),
            )
            try:
                # buffer 形态注入：Chromium 直接内嵌文件字节，与磁盘临时副本的
                # 生命周期彻底解耦。此前按路径注入后 finally 毫秒级清理副本，
                # 而页面 fileUpload 请求构建请求体时才真正读盘，读到的文件已被
                # 删除 → net::ERR_FILE_NOT_FOUND（步骤 passed 但实际没传上去）。
                # _stage_upload_files 对"无需复制"的条目直接返回受控原件路径，
                # 此时同样读成 buffer，保证任意来源都不依赖注入后的磁盘状态。
                files_payload = []
                for staged_path, staged_name in zip(
                    staged_paths,
                    [name for _path, name in upload_entries],
                ):
                    file_name = str(staged_name or "").strip() or staged_path.name
                    files_payload.append(
                        {
                            "name": file_name,
                            "mimeType": _guess_upload_mime_type(file_name),
                            "buffer": staged_path.read_bytes(),
                        }
                    )
                await locator.set_input_files(files_payload, timeout=timeout_ms)
                # 留存实际注入的文件（含插值渲染结果）供事后核对，失败不阻断。
                upload_history = _persist_upload_history(
                    list(zip(staged_paths, [name for _path, name in upload_entries])),
                    run_id=run_id,
                    step_index=max(_as_int((step or {}).get("stepIndex"), 0), 0),
                    interpolate=interpolate,
                )
                # 摘要随步骤结果上报：运行记录里可直接核对每个文件的
                # SHA-256 与是否经过插值；buffer 注入下磁盘副本已无必要。
                if upload_history:
                    return {"uploadFiles": upload_history}
                return None
            finally:
                _cleanup_upload_staging(staged_paths)
        if action_type in {"sleep", "wait"}:
            wait_ms = _as_int(
                params.get("waitMs")
                or params.get("wait_ms")
                or params.get("durationMs")
                or params.get("duration_ms"),
                0,
            )
            if wait_ms > 0:
                await asyncio.sleep(wait_ms / 1000.0)
            return
        if action_type in {"assert_page_contains", "assert_page_not_contains"}:
            expected = str(params.get("text") or params.get("expected") or "").strip()
            if not expected:
                raise AssertionError(f"{action_type} 需要 text/expected 参数")
            page_text = (
                await page.locator("body").inner_text(timeout=timeout_ms) or ""
            ).strip()
            if action_type == "assert_page_contains" and expected not in page_text:
                raise AssertionError(
                    f"assert_page_contains failed: expected={expected}"
                )
            if action_type == "assert_page_not_contains" and expected in page_text:
                raise AssertionError(
                    f"assert_page_not_contains failed: expected_not_contains={expected}"
                )
            return
        if action_type == "assert_title_contains":
            expected = str(
                params.get("title")
                or params.get("text")
                or params.get("expected")
                or ""
            ).strip()
            if not expected:
                raise AssertionError(
                    "assert_title_contains 需要 title/text/expected 参数"
                )
            actual_title = await page.title()
            if expected not in str(actual_title or ""):
                raise AssertionError(
                    f"assert_title_contains failed: expected={expected}, actual={actual_title}"
                )
            return
        if action_type == "assert_url_contains":
            expected = str(
                params.get("urlPart")
                or params.get("url_part")
                or params.get("text")
                or params.get("expected")
                or ""
            ).strip()
            if not expected:
                raise AssertionError(
                    "assert_url_contains 需要 urlPart/text/expected 参数"
                )
            if expected not in str(page.url or ""):
                raise AssertionError(
                    f"assert_url_contains failed: expected={expected}, actual={page.url}"
                )
            return

        if locator is None:
            raise RuntimeError(f"动作 {action_type} 需要有效定位器")
        if action_type == "click":
            await locator.click(timeout=timeout_ms)
            return
        if action_type == "double_click":
            await locator.dblclick(timeout=timeout_ms)
            return
        if action_type == "hover":
            await locator.hover(timeout=timeout_ms)
            return
        if action_type == "clear":
            await locator.fill("", timeout=timeout_ms)
            return
        if action_type == "fill":
            await locator.fill(str(params.get("value") or ""), timeout=timeout_ms)
            return
        if action_type == "press":
            await locator.press(str(params.get("key") or "Enter"), timeout=timeout_ms)
            return
        if action_type == "type_text":
            # 逐字符真实键盘输入（触发每个字符的 keydown/keypress/keyup/input 事件链），
            # 适配 Chosen.js 等监听键盘事件的控件；fill 只赋值不触发事件链对这类控件无效。
            text = str(params.get("text") if params.get("text") is not None else params.get("value") or "")
            if not text:
                raise RuntimeError("type_text 需要 text/value 参数")
            await locator.press_sequentially(text, timeout=timeout_ms)
            return
        if action_type == "check":
            await locator.check(timeout=timeout_ms)
            return
        if action_type == "uncheck":
            await locator.uncheck(timeout=timeout_ms)
            return
        if action_type == "select_option":
            values = params.get("values") or []
            if not isinstance(values, list):
                values = [values]
            await locator.select_option(values, timeout=timeout_ms)
            return
        if action_type == "wait_visible":
            await locator.wait_for(state="visible", timeout=timeout_ms)
            return
        if action_type == "wait_hidden":
            await locator.wait_for(state="hidden", timeout=timeout_ms)
            return
        if action_type == "assert_text_equals":
            text = await _read_locator_text(locator, timeout_ms=timeout_ms)
            expected = _normalize_assert_text(
                params.get("expected") or params.get("text") or ""
            )
            if not _text_equals(text, expected):
                raise AssertionError(
                    f"assert_text_equals failed: expected={expected}, actual={text}"
                )
            return
        if action_type == "assert_text_contains":
            text = await _read_locator_text(locator, timeout_ms=timeout_ms)
            expected = _normalize_assert_text(
                params.get("expected") or params.get("text") or ""
            )
            if not _text_contains(text, expected):
                raise AssertionError(
                    f"assert_text_contains failed: expected={expected}, actual={text}"
                )
            return
        raise RuntimeError(f"unsupported action type: {action_type}")

    @classmethod
    def _assertion_wait_ms(cls, assertion: dict[str, Any], step_timeout_ms: int) -> int:
        candidates = [
            assertion.get("waitMs"),
            assertion.get("wait_ms"),
            assertion.get("timeoutMs"),
            assertion.get("timeout_ms"),
        ]
        for candidate in candidates:
            if candidate not in (None, ""):
                configured = _as_int(candidate, 0)
                if configured > 0:
                    return max(configured, 500)
        return max(_as_int(step_timeout_ms, 10000), 500)

    @classmethod
    async def _resolve_assertion_locator(
        cls,
        page: Any,
        step_locator: Any,
        assertion: dict[str, Any],
        timeout_ms: int,
        *,
        runtime_options: dict[str, Any] | None = None,
    ) -> Any:
        target_snapshot = _as_dict(
            assertion.get("targetSnapshot") or assertion.get("target_snapshot")
        )
        if target_snapshot.get("locators"):
            resolved_locator, _ = await cls._resolve_locator(
                page,
                {"targetSnapshot": target_snapshot},
                timeout_ms=max(timeout_ms, 500),
                runtime_options=runtime_options,
            )
            return resolved_locator
        return step_locator

    @classmethod
    async def _check_assertion_once(
        cls,
        page: Any,
        step_locator: Any,
        assertion: dict[str, Any],
        *,
        assert_type: str,
        expected: Any,
        timeout_ms: int,
        runtime_options: dict[str, Any] | None = None,
    ) -> None:
        current_locator = step_locator
        if assert_type in {"text_contains", "text_equals", "visible"}:
            current_locator = await cls._resolve_assertion_locator(
                page,
                step_locator,
                assertion,
                timeout_ms,
                runtime_options=runtime_options,
            )
            if current_locator is None:
                raise AssertionError(f"{assert_type} 断言需要有效定位器")

        if assert_type == "text_contains":
            text = await _read_locator_text(
                current_locator, timeout_ms=max(min(timeout_ms, 1200), 120)
            )
            expected_text = _normalize_assert_text(expected)
            if not _text_contains(text, expected_text):
                raise AssertionError(
                    f"text_contains failed: expected={expected}, actual={text}"
                )
            return
        if assert_type == "text_equals":
            text = await _read_locator_text(
                current_locator, timeout_ms=max(min(timeout_ms, 1200), 120)
            )
            expected_text = _normalize_assert_text(expected)
            if not _text_equals(text, expected_text):
                raise AssertionError(
                    f"text_equals failed: expected={expected}, actual={text}"
                )
            return
        if assert_type == "visible":
            await current_locator.wait_for(
                state="visible", timeout=max(min(timeout_ms, 1500), 120)
            )
            return
        if assert_type == "url_contains":
            if str(expected or "") not in page.url:
                raise AssertionError(
                    f"url_contains failed: expected={expected}, actual={page.url}"
                )
            return
        if assert_type == "page_contains":
            page_text = (
                await page.locator("body").inner_text(
                    timeout=max(min(timeout_ms, 1200), 120)
                )
                or ""
            ).strip()
            if str(expected or "") not in page_text:
                raise AssertionError(f"page_contains failed: expected={expected}")
            return
        if assert_type == "title_contains":
            title = await page.title()
            if str(expected or "") not in str(title or ""):
                raise AssertionError(
                    f"title_contains failed: expected={expected}, actual={title}"
                )
            return
        if assert_type == "url_equals":
            if str(page.url or "") != str(expected or ""):
                raise AssertionError(
                    f"url_equals failed: expected={expected}, actual={page.url}"
                )
            return
        raise AssertionError(f"unsupported assertion type: {assert_type}")

    @classmethod
    def _format_assertion_label(
        cls,
        index: int,
        assert_type: str,
        expected: Any,
        assertion: dict[str, Any],
    ) -> str:
        """格式化断言标签，便于在失败信息中快速定位具体断言。"""
        title = str(assertion.get("title") or assertion.get("name") or "").strip()
        type_label = title or assert_type
        expected_text = _normalize_assert_text(expected)
        if expected_text and len(expected_text) > 64:
            expected_text = f"{expected_text[:61]}..."
        if expected_text:
            return f"断言#{index}[{type_label}] expected={expected_text}"
        return f"断言#{index}[{type_label}]"

    @classmethod
    async def _execute_assertions(
        cls,
        page: Any,
        locator: Any,
        assertions: list[Any],
        *,
        timeout_ms: int,
        step_deadline: float | None = None,
        runtime_options: dict[str, Any] | None = None,
    ) -> None:
        supported_types = {
            "text_contains",
            "text_equals",
            "visible",
            "url_contains",
            "page_contains",
            "title_contains",
            "url_equals",
        }
        for index, raw_assertion in enumerate(assertions, start=1):
            assertion = _as_dict(raw_assertion)
            if assertion.get("enabled") is False:
                continue
            assert_type = (
                str(assertion.get("assertType") or assertion.get("assert_type") or "")
                .strip()
                .lower()
            )
            if not assert_type:
                continue
            if assert_type not in supported_types:
                raise AssertionError(f"unsupported assertion type: {assert_type}")

            expected = assertion.get("expected")
            assertion_wait_ms = cls._assertion_wait_ms(assertion, timeout_ms)
            assertion_label = cls._format_assertion_label(
                index, assert_type, expected, assertion
            )
            if step_deadline is not None:
                step_remaining_ms = int((step_deadline - time.perf_counter()) * 1000)
                if step_remaining_ms <= 0:
                    raise AssertionError(
                        f"{assertion_label}未开始执行：步骤总超时（>{timeout_ms}ms）"
                    )
                assertion_wait_ms = max(min(assertion_wait_ms, step_remaining_ms), 120)
            deadline = time.perf_counter() + (assertion_wait_ms / 1000.0)
            last_error: Exception | None = None
            passed = False
            while True:
                now = time.perf_counter()
                if now >= deadline:
                    break
                if step_deadline is not None and now >= step_deadline:
                    break
                remaining_ms = int((deadline - time.perf_counter()) * 1000)
                probe_timeout = max(min(remaining_ms, 1200), 120)
                try:
                    await cls._check_assertion_once(
                        page,
                        locator,
                        assertion,
                        assert_type=assert_type,
                        expected=expected,
                        timeout_ms=probe_timeout,
                        runtime_options=runtime_options,
                    )
                    last_error = None
                    passed = True
                    break
                except Exception as exc:
                    last_error = exc
                await asyncio.sleep(0.1)

            if passed:
                continue
            if step_deadline is not None and time.perf_counter() >= step_deadline:
                last_message = (
                    str(last_error or "").strip() or f"{assert_type} assertion failed"
                )
                raise AssertionError(
                    f"{assertion_label}超时：步骤总超时（>{timeout_ms}ms），最后错误：{last_message}"
                ) from last_error
            if last_error is not None:
                last_message = (
                    str(last_error or "").strip() or f"{assert_type} assertion failed"
                )
                raise AssertionError(
                    f"{assertion_label}超时（{assertion_wait_ms}ms），最后错误：{last_message}"
                ) from last_error
            raise AssertionError(f"{assertion_label}超时（{assertion_wait_ms}ms）")


# ---------------------------------------------------------------------------
# 配置任务产物上报：失败步骤自动截图并通过事件推送 Base64，
# 服务端事件接入点转存为 Agent 本地资源 + task_artifact 引用。
# ---------------------------------------------------------------------------


async def _capture_step_screenshot_b64(page: Any) -> str:
    """抓取当前页面截图并返回 Base64；失败返回空串，不影响主流程。"""
    try:
        raw = await page.screenshot(type="png", timeout=10000)
        return base64.b64encode(raw).decode("ascii")
    except Exception as exc:
        logger.debug(f"步骤截图抓取失败（忽略）: error={exc}")
        return ""


def _build_step_screenshot_event(
    run_id: int,
    step_result: dict[str, Any],
    screenshot_b64: str,
) -> dict[str, Any]:
    """构造步骤截图事件载荷；无截图时返回空 dict 表示跳过。"""
    if not screenshot_b64:
        return {}
    return {
        "type": "web_run_artifact",
        "web_case_run_id": run_id,
        "payload": {
            "artifactType": "failure_screenshot"
            if step_result.get("status") == "failed"
            else "step_screenshot",
            "stepIndex": step_result.get("stepIndex") or 0,
            "stepName": step_result.get("stepName") or "",
            "fileName": f"step-{step_result.get('stepIndex') or 0}.png",
            "mimeType": "image/png",
            "data": screenshot_b64,
        },
    }
