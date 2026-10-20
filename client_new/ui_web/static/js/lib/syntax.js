/**
 * 轻量语法着色与文本搜索工具（零依赖，纯逻辑，不直接操作 DOM）。
 *
 * 服务于 mitm 详情区请求/响应 Body 的展示：
 * - detectSyntaxLang(contentType, text)：按 Content-Type 与内容启发式判定语言；
 * - tokenize(text, lang)：把文本切分为带类型的分段数组（type ∈ 语法 token 类型）；
 * - findMatches(text, keyword)：大小写不敏感全文匹配，返回命中区间数组；
 * - buildSegments(text, lang, keyword)：核心管线，把 token 分段与搜索命中合并为
 *   渲染段数组，供页面层一次性生成 DOM（token span + mark 高亮）。
 *
 * 设计约束：
 * - 不追求编辑器级健壮性，只覆盖抓包场景常见的 JSON/HTML/XML/JS/CSS；
 * - 所有正则使用受限长度探测，超长文本由页面层先截断再调用，防回溯卡顿；
 * - 分段数量与文本长度同阶（O(n)），渲染由页面层控制阈值降级。
 */

/** token 类型 → CSS class 后缀（.tok-xxx，配色见 app.css） */
export const TOKEN_CLASS = {
  key: "tok-key",       // JSON 对象键 / HTML 标签名 / CSS 选择器
  string: "tok-string", // 字符串
  number: "tok-number", // 数字
  bool: "tok-bool",     // true / false / null
  comment: "tok-comment",
  tag: "tok-tag",       // HTML/XML 标签与括号
  attr: "tok-attr",     // HTML/XML 属性名
  punct: "tok-punct",   // 标点与结构符号
};

/** 单页渲染分段数上限：超过说明文本过碎（如超长 HTML），降级为纯文本防卡顿 */
export const MAX_SEGMENTS = 20000;

/**
 * 按响应 Content-Type 与内容启发式判定语法语言。
 * @param {string} contentType HTTP Content-Type 头（可空）
 * @param {string} text 已解码的 Body 文本（取前一小段判定即可）
 * @returns {"json"|"html"|"xml"|"js"|"css"|""} 空串表示纯文本，不做着色
 */
export function detectSyntaxLang(contentType, text) {
  const ct = String(contentType || "").toLowerCase();
  const head = String(text || "").slice(0, 512).trimStart();
  if (ct.includes("json")) return "json";
  if (ct.includes("html")) return "html";
  if (ct.includes("xml")) {
    // WML/SVG 等 +xml 子类型统一按 xml 着色；text/event-stream 等不在此列
    return ct.includes("event-stream") ? "" : "xml";
  }
  if (ct.includes("javascript")) return "js";
  if (ct.includes("css")) return "css";
  // Content-Type 缺失或通用（text/plain、application/octet-stream）时按内容启发：
  // 只在开头特征明显时才判定，避免误着色普通文本
  if (!head) return "";
  if (head.startsWith("{") || head.startsWith("[")) {
    // 形似 JSON：首字符 {/[ 且能解析成功才判定，防止把普通文本误判
    try { JSON.parse(String(text || "")); return "json"; } catch (e) { return ""; }
  }
  if (/^<!doctype\s+html/i.test(head) || /^<html[\s>]/i.test(head)) return "html";
  if (/^<\?xml[\s?]/.test(head)) return "xml";
  if (/^<[a-z_][\w:.-]*[\s>/]/i.test(head) && /<\/[a-z_][\w:.-]*>\s*$/i.test(String(text || "").slice(-128))) return "xml";
  return "";
}

/**
 * JSON 着色：与 JSON.parse 兼容的轻量扫描（字符串内转义安全）。
 * @returns {Array<{type:string,text:string}>} token 分段
 */
function tokenizeJson(text) {
  const tokens = [];
  const n = text.length;
  let i = 0;
  const push = (type, start, end) => { if (end > start) tokens.push({ type, text: text.slice(start, end) }); };
  while (i < n) {
    const ch = text[i];
    if (ch === '"') {
      // 扫描完整字符串（含转义）；字符串后若紧跟冒号则为对象键
      let j = i + 1;
      while (j < n) {
        if (text[j] === "\\") j += 2;
        else if (text[j] === '"') { j += 1; break; }
        else j += 1;
      }
      let k = j;
      while (k < n && (text[k] === " " || text[k] === "\t" || text[k] === "\n" || text[k] === "\r")) k += 1;
      push(k < n && text[k] === ":" ? "key" : "string", i, j);
      i = j;
    } else if (ch === "-" || (ch >= "0" && ch <= "9")) {
      let j = i + 1;
      while (j < n && /[-+0-9.eE]/.test(text[j])) j += 1;
      push("number", i, j);
      i = j;
    } else if (/^(true|false|null)/.test(text.slice(i, i + 5)) || /^(true|false|null)/.test(text.slice(i, i + 4))) {
      const m = text.slice(i).match(/^(true|false|null)/);
      push("bool", i, i + m[1].length);
      i += m[1].length;
    } else if ("{}[],:".includes(ch)) {
      push("punct", i, i + 1);
      i += 1;
    } else {
      // 空白与其他裸字符：合并为一个普通段（type 空 = 无着色）
      let j = i + 1;
      while (j < n && !"{}[],:\"".includes(text[j]) && !(text[j] === "-" || (text[j] >= "0" && text[j] <= "9"))) j += 1;
      push("", i, j);
      i = j;
    }
  }
  return tokens;
}

/**
 * HTML / XML 着色：逐标签扫描，注释/CDATA/脚本内容整块处理。
 */
function tokenizeMarkup(text) {
  const tokens = [];
  const n = text.length;
  let i = 0;
  const push = (type, start, end) => { if (end > start) tokens.push({ type, text: text.slice(start, end) }); };
  while (i < n) {
    const lt = text.indexOf("<", i);
    if (lt < 0) { push("", i, n); break; }
    if (lt > i) push("", i, lt);
    if (text.startsWith("<!--", lt)) {
      const end = text.indexOf("-->", lt);
      const stop = end < 0 ? n : end + 3;
      push("comment", lt, stop);
      i = stop;
      continue;
    }
    if (text.startsWith("<![CDATA[", lt)) {
      const end = text.indexOf("]]>", lt);
      const stop = end < 0 ? n : end + 3;
      push("string", lt, stop);
      i = stop;
      continue;
    }
    if (text.startsWith("<!", lt) || text.startsWith("<?", lt)) {
      // DOCTYPE / 处理指令
      const end = text.indexOf(">", lt);
      const stop = end < 0 ? n : end + 1;
      push("tag", lt, stop);
      i = stop;
      continue;
    }
    const tagMatch = /^<\/?([A-Za-z_][\w:.-]*)/.exec(text.slice(lt, lt + 256));
    if (!tagMatch) { push("", lt, lt + 1); i = lt + 1; continue; }
    // 标签整体（含属性）扫描到关闭的 ">"
    let j = lt + tagMatch[0].length;
    push("tag", lt, j);
    let closed = false;
    while (j < n && j < lt + 4096) {
      // 标签内：属性名=值；引号包裹的属性值整段扫过
      const rest = text.slice(j, Math.min(j + 256, n));
      if (text[j] === ">") { push("tag", j, j + 1); j += 1; closed = true; break; }
      if (text[j] === '"' || text[j] === "'") {
        const q = text[j];
        const endQ = text.indexOf(q, j + 1);
        const stop = endQ < 0 ? Math.min(j + 1024, n) : endQ + 1;
        push("string", j, stop);
        j = stop;
        continue;
      }
      const attrM = /^([\w:.-]+)/.exec(rest);
      if (attrM && /[A-Za-z_]/.test(text[j])) {
        push("attr", j, j + attrM[1].length);
        j += attrM[1].length;
        continue;
      }
      if (text[j] === "=") { push("punct", j, j + 1); j += 1; continue; }
      push("", j, j + 1);
      j += 1;
    }
    i = j;
    if (closed && /^(script|style)$/i.test(tagMatch[1]) && !/^<\//.test(text.slice(lt, lt + 2))) {
      // script/style 内容：JSON 内容按 json 着色，其余当纯文本，直到对应结束标签
      const closeRe = new RegExp(`</${tagMatch[1]}[\\s>]`, "i");
      const closeM = closeRe.exec(text.slice(i));
      const contentEnd = closeM ? i + closeM.index : n;
      if (contentEnd > i) {
        const content = text.slice(i, contentEnd);
        const innerLang = detectSyntaxLang("", content);
        const inner = innerLang === "json" ? tokenizeJson(content) : [{ type: "", text: content }];
        for (const t of inner) tokens.push(t);
      }
      i = contentEnd;
    }
  }
  return tokens;
}

/**
 * JavaScript 着色：关键字/字符串/注释/数字/默认文本五类。
 */
const JS_KEYWORDS = new Set(("function return if else for while var let const class extends new this typeof " +
  "instanceof in of break continue switch case default try catch finally throw async await yield " +
  "import export from delete do void null true false undefined").split(" "));

function tokenizeJs(text) {
  const tokens = [];
  const n = text.length;
  let i = 0;
  const push = (type, start, end) => { if (end > start) tokens.push({ type, text: text.slice(start, end) }); };
  while (i < n) {
    const ch = text[i];
    if (ch === "/" && text[i + 1] === "/") {
      const end = text.indexOf("\n", i);
      const stop = end < 0 ? n : end;
      push("comment", i, stop);
      i = stop;
      continue;
    }
    if (ch === "/" && text[i + 1] === "*") {
      const end = text.indexOf("*/", i + 2);
      const stop = end < 0 ? n : end + 2;
      push("comment", i, stop);
      i = stop;
      continue;
    }
    if (ch === '"' || ch === "'" || ch === "`") {
      let j = i + 1;
      while (j < n) {
        if (text[j] === "\\") j += 2;
        else if (text[j] === ch) { j += 1; break; }
        else j += 1;
      }
      push("string", i, j);
      i = j;
      continue;
    }
    if (/[A-Za-z_$]/.test(ch)) {
      let j = i + 1;
      while (j < n && /[\w$]/.test(text[j])) j += 1;
      const word = text.slice(i, j);
      push(JS_KEYWORDS.has(word) ? "key" : "", i, j);
      i = j;
      continue;
    }
    if (ch >= "0" && ch <= "9") {
      let j = i + 1;
      while (j < n && /[0-9a-fA-FxXbBoO._-]/.test(text[j])) j += 1;
      push("number", i, j);
      i = j;
      continue;
    }
    push("", i, i + 1);
    i += 1;
  }
  return tokens;
}

/**
 * CSS 着色：选择器/属性名/值字符串/注释。
 */
function tokenizeCss(text) {
  const tokens = [];
  const n = text.length;
  let i = 0;
  let inBlock = false; // 是否处于 {} 规则体内（体内冒号前是属性名）
  const push = (type, start, end) => { if (end > start) tokens.push({ type, text: text.slice(start, end) }); };
  while (i < n) {
    if (text.startsWith("/*", i)) {
      const end = text.indexOf("*/", i + 2);
      const stop = end < 0 ? n : end + 2;
      push("comment", i, stop);
      i = stop;
      continue;
    }
    if (text[i] === "{") { push("punct", i, i + 1); inBlock = true; i += 1; continue; }
    if (text[i] === "}") { push("punct", i, i + 1); inBlock = false; i += 1; continue; }
    if (inBlock) {
      // 体内允许的注释（声明之间）：优先整块扫描，避免被并入属性名
      if (text.startsWith("/*", i)) {
        const endC = text.indexOf("*/", i + 2);
        const stop = endC < 0 ? n : endC + 2;
        push("comment", i, stop);
        i = stop;
        continue;
      }
      // 体内：属性名（到冒号）→ 冒号 → 值（到分号或 }）
      let j = i;
      while (j < n && text[j] !== ":" && text[j] !== ";" && text[j] !== "}" && !text.startsWith("/*", j)) j += 1;
      if (j > i && text[j] === ":") {
        push("attr", i, j);
        push("punct", j, j + 1);
        i = j + 1;
        while (i < n && text[i] !== ";" && text[i] !== "}") {
          // 值区内允许出现注释（如 url 前后），优先整块扫描
          if (text.startsWith("/*", i)) {
            const endC = text.indexOf("*/", i + 2);
            const stop = endC < 0 ? n : endC + 2;
            push("comment", i, stop);
            i = stop;
            continue;
          }
          if (text[i] === '"' || text[i] === "'") {
            const q = text[i];
            const endQ = text.indexOf(q, i + 1);
            const stop = endQ < 0 ? n : endQ + 1;
            push("string", i, stop);
            i = stop;
          } else i += 1;
        }
        if (i > j + 1) push("number", j + 1, i);
        if (text[i] === ";") { push("punct", i, i + 1); i += 1; }
      } else {
        push("", i, Math.max(j, i + 1));
        i = Math.max(j, i + 1);
      }
      continue;
    }
    // 选择器区：到 { 为止
    let j = i;
    while (j < n && text[j] !== "{") j += 1;
    push("key", i, j);
    i = j;
  }
  return tokens;
}

/**
 * 把文本按语言切分为 token 分段。
 * @param {string} text 文本
 * @param {string} lang detectSyntaxLang 的返回值
 * @returns {Array<{type:string,text:string}>} 空串 type 表示无着色的普通段
 */
export function tokenize(text, lang) {
  if (!text) return [];
  switch (lang) {
    case "json": return tokenizeJson(text);
    case "html":
    case "xml": return tokenizeMarkup(text);
    case "js": return tokenizeJs(text);
    case "css": return tokenizeCss(text);
    default: return [{ type: "", text }];
  }
}

/**
 * 大小写不敏感全文搜索。
 * @param {string} text 全文
 * @param {string} keyword 关键字（空串/空白返回空数组）
 * @returns {Array<[number,number]>} 命中区间（前闭后开）
 */
export function findMatches(text, keyword) {
  const kw = String(keyword || "").toLowerCase();
  if (!kw) return [];
  const lower = String(text || "").toLowerCase();
  const ranges = [];
  let from = 0;
  while (from <= lower.length - kw.length) {
    const idx = lower.indexOf(kw, from);
    if (idx < 0) break;
    ranges.push([idx, idx + kw.length]);
    from = idx + kw.length;
  }
  return ranges;
}

/**
 * 核心渲染管线：合并 token 分段与搜索命中区间。
 * 输出段按顺序拼接恰为原文；match=true 的段渲染为 <mark>，
 * type 非空的段渲染为带 .tok-xxx 的 span，两者可叠加（命中处保留语法色）。
 * 实现为「token × 命中区间」求交：每个 token 与覆盖它的命中区间切分，
 * 交出的子段继承所属 token 的类型，命中子段同时带 match=true——
 * 因此搜索高亮时语法着色完整保留（此前按段起点查类型会整段串色/丢色）。
 * @param {string} text 全文（页面层负责截断）
 * @param {string} lang detectSyntaxLang 的返回值（"" = 纯文本）
 * @param {string} keyword 搜索关键字（"" = 不搜索）
 * @returns {Array<{text:string, type:string, match:boolean}>}
 */
export function buildSegments(text, lang, keyword) {
  const tokens = tokenize(text, lang);
  const ranges = findMatches(text, keyword);
  if (!ranges.length) {
    // 无搜索（或无命中）：token 原样输出
    return tokens.map((t) => ({ text: t.text, type: t.type, match: false }));
  }
  // 有命中：按 token 顺序扫描，与命中区间求交。token 都是原文上的有序不重叠区间，
  // 命中区间也有序，双指针一趟完成，整体 O(token数 + 命中数)。
  const out = [];
  // 单遍预计算每个 token 的起始偏移（tokenize 输出按序拼接恰为原文）
  const starts = new Array(tokens.length);
  let acc = 0;
  for (let i = 0; i < tokens.length; i++) { starts[i] = acc; acc += tokens[i].text.length; }
  let ri = 0;
  for (let ti = 0; ti < tokens.length; ti++) {
    const t = tokens[ti];
    const tStart = starts[ti];
    const tEnd = tStart + t.text.length;
    let cursor = tStart;
    while (cursor < tEnd) {
      // 推进 ri 到第一个与当前 token 相交的命中区间
      while (ri < ranges.length && ranges[ri][1] <= cursor) ri++;
      if (ri >= ranges.length || ranges[ri][0] >= tEnd) {
        // 剩余部分无命中覆盖：整段按 token 类型输出
        emitSeg(out, text, cursor, tEnd, t.type, false);
        cursor = tEnd;
        break;
      }
      const [ms, me] = ranges[ri];
      if (ms > cursor) emitSeg(out, text, cursor, Math.min(ms, tEnd), t.type, false);
      // 命中与 token 的交集：保留 token 类型 + match 标记
      const hitStart = Math.max(cursor, ms);
      const hitEnd = Math.min(tEnd, me);
      if (hitEnd > hitStart) emitSeg(out, text, hitStart, hitEnd, t.type, true);
      cursor = Math.max(cursor, hitEnd);
    }
  }
  // 命中切割可能产生大量小段：限制总量，超限降级为无着色（保留命中标记）
  if (out.length > MAX_SEGMENTS) {
    const fallback = [];
    let c = 0;
    for (const [s, e] of ranges) {
      if (s > c) fallback.push({ text: text.slice(c, s), type: "", match: false });
      fallback.push({ text: text.slice(s, e), type: "", match: true });
      c = e;
    }
    if (c < text.length) fallback.push({ text: text.slice(c), type: "", match: false });
    return fallback;
  }
  return out;
}

/** 段输出辅助：命中段与非命中段都保留 token 类型（mark 内继承语法色） */
function emitSeg(out, text, start, end, type, match) {
  if (end <= start) return;
  out.push({ text: text.slice(start, end), type, match });
}
