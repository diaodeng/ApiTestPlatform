/**
 * mitm.js 详情刷新条件收紧 + 滚动保持 的 stub 环境真实执行验证。
 * 模拟 window.QTR / DOM / pywebview，真实 import mitmPage 并跑完整事件链路。
 */
import assert from "node:assert";

// 全局环境（必须在任何 window 引用之前）
globalThis.window = globalThis;
globalThis.localStorage = { getItem: () => null, setItem() {} };
globalThis.MutationObserver = class { observe() {} disconnect() {} };
globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 0);

// ===== 最小 DOM stub =====
class FakeNode {
  constructor(tag) {
    this.tagName = tag.toUpperCase();
    this.children = [];
    this.attributes = {};
    this.dataset = {};
    // 模拟 CSSStyleDeclaration：style.display = "none" 等赋值可正常写入
    this.style = { _map: {}, setProperty(k, v) { this._map[k] = v; } };
    this._listeners = new Map();
    this.parentNode = null;
    this.textContent = "";
    this.scrollTop = 0;
    this.nodeType = 1;
  }
  get classList() {
    const self = this;
    return {
      add: (...c) => c.forEach((x) => (self.attributes.class = ((self.attributes.class || "") + " " + x).trim())),
      remove: (...c) => {
        const cur = (self.attributes.class || "").split(/\s+/).filter(Boolean);
        self.attributes.class = cur.filter((x) => !c.includes(x)).join(" ");
      },
      toggle: (c, force) => {
        const cur = (self.attributes.class || "").split(/\s+/).filter(Boolean);
        const has = cur.includes(c);
        const want = force === undefined ? !has : force;
        self.attributes.class = (want ? cur.includes(c) ? cur : [...cur, c] : cur.filter((x) => x !== c)).join(" ");
      },
      contains: (c) => (self.attributes.class || "").split(/\s+/).includes(c),
    };
  }
  get className() { return this.attributes.class || ""; }
  set className(v) { this.attributes.class = v; }
  append(...nodes) {
    for (const n of nodes.flat()) {
      if (n == null) continue;
      let node;
      if (n.nodeType) node = n;
      else { const t = new FakeNode("#text"); t.textContent = String(n); node = t; }
      node.parentNode = this;
      this.children.push(node);
    }
  }
  appendChild(n) { this.append(n); return n; }
  prepend(...nodes) {
    for (const n of nodes.reverse()) {
      if (n == null) continue;
      n.parentNode = this;
      this.children.unshift(n);
    }
  }
  removeChild(n) { const i = this.children.indexOf(n); if (i >= 0) this.children.splice(i, 1); n.parentNode = null; return n; }
  get firstChild() { return this.children[0] || null; }
  get tHead() { return this.children.find((c) => c.tagName === "THEAD") || null; }
  get rows() { return this.children.filter((c) => c.tagName === "TR"); }
  get cells() { return this.children.filter((c) => c.tagName === "TD" || c.tagName === "TH"); }
  addEventListener(type, fn) { (this._listeners.get(type) || this._listeners.set(type, []).get(type)).push(fn); }
  removeEventListener(type, fn) { const a = this._listeners.get(type); if (a) { const i = a.indexOf(fn); if (i >= 0) a.splice(i, 1); } }
  dispatch(type, ev = {}) { (this._listeners.get(type) || []).forEach((fn) => fn({ preventDefault() {}, stopPropagation() {}, target: this, ...ev })); }
  // 模拟浏览器冒泡：target 恒为原始触发节点（dispatch 不会像冒泡那样改写 target），
  // 事件委托依赖此语义——从触发节点沿 parentNode 找带 data-flow-id 的 tr
  dispatchBubbled(type, originalTarget) {
    (this._listeners.get(type) || []).forEach((fn) => fn({
      preventDefault() {}, stopPropagation() {}, target: originalTarget || this,
    }));
  }
  querySelector(sel) {
    // 支持 "input"/"select" 等简单标签选择器（checkbox 外层 label 取内部 input 用）
    const tag = String(sel).trim().toUpperCase();
    let found = null;
    (function walk(n) { if (found) return; for (const c of n.children) { if (c.tagName === tag) { found = c; return; } walk(c); } })(this);
    return found;
  }
  querySelectorAll(sel) {
    const tag = String(sel).trim().toUpperCase();
    const out = [];
    (function walk(n) { for (const c of n.children) { if (c.tagName === tag) out.push(c); walk(c); } })(this);
    return out;
  }
  contains(n) { return n === this || this.children.includes(n); }
  getBoundingClientRect() { return { width: 100, height: 100, top: 0, left: 0 }; }
  // 事件委托读 data-flow-id 用：attributes 已在构造器初始化
  getAttribute(name) { return this.attributes[name] ?? null; }
}

const documentStub = {
  createElement: (tag) => new FakeNode(tag),
  createTextNode: (t) => Object.assign(new FakeNode("#text"), { textContent: t, nodeType: 3 }),
  body: new FakeNode("body"),
  addEventListener() {}, removeEventListener() {},
};

// ===== window.QTR stub（记录 Bus 事件与 call 调用）=====
const busListeners = new Map();
const Bus = {
  on(e, h) { if (!busListeners.has(e)) busListeners.set(e, []); busListeners.get(e).push(h); },
  off(e, h) { const a = busListeners.get(e); if (a) { const i = a.indexOf(h); if (i >= 0) a.splice(i, 1); } },
  emit(e, p) { (busListeners.get(e) || []).forEach((fn) => fn(p)); },
};
let detailRenderCount = 0; // renderDetail 执行次数（经 detailBody children 清空计数：用 clear 钩子不行，改用 detailBody 引用比较）
// 简化：直接在 detailBody 的 clear 前后计数 —— 用 MutationObserver 不可用，改为记录 detailBody scrollTop setter 与子元素变化次数
// openModal 调用记录（场景 5 断言放大弹窗用；须在 window.QTR 定义前声明）
const zoomCalls = [];
// continue_flow 调用记录（场景 7 断言行内放行用；call 在 mitm.js 顶部解构，事后覆盖无效，
// 必须由初始 stub 内部记录）
const continueCalls = [];
const state = { renderDetailCalls: 0, scrollTopAfterRender: [] };

function textInput(value, attrs = {}) {
  const node = new FakeNode("input");
  node.value = value;
  Object.assign(node, attrs);
  return node;
}
function checkbox(label, checked) {
  const input = new FakeNode("input"); input.checked = !!checked;
  const labelNode = new FakeNode("label"); labelNode.textContent = label;
  const box = new FakeNode("label"); box.append(input, labelNode);
  return box;
}
function select(options, value) {
  const node = new FakeNode("select"); node.value = value;
  for (const opt of options) { const o = new FakeNode("option"); o.value = typeof opt === "object" ? opt.value : opt; o.textContent = typeof opt === "object" ? opt.label : opt; node.append(o); }
  return node;
}

window.QTR = {
  Bus,
  call: async (name, cmd, ...args) => {
    if (name === "mitm" && cmd === "continue_flow") continueCalls.push(args);
    if (name === "mitm" && cmd === "get_state") {
      return { ok: true, state: "stopped", web_url: "", config: { flow_record_limit: 500 }, cert: { cert_path: "C:/fake.cer" } };
    }
    if (name === "mitm" && cmd === "refresh_cert_status") return { ok: true, trusted: true };
    if (name === "mitm" && cmd === "list_processes") return { ok: true, processes: [] };
    return { ok: true };
  },
  el: null, // 下面填充（依赖 document stub）
  $: (sel, root = documentStub) => null,
  clear(node) { while (node.firstChild) node.removeChild(node.firstChild); },
  toast() {},
  openModal(opts) { zoomCalls.push(opts); return { close() {}, body: null }; },
  textInput,
  checkbox,
  select,
  copyText() {},
  kvTable() { return new FakeNode("div"); },
  helpTip() { return new FakeNode("span"); },
};

// 用 document stub 填充 el
const elFactory = (tag, attrs = {}, ...children) => {
  const node = documentStub.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v === undefined || v === null) continue;
    if (k === "class") node.className = v;
    else if (k === "text") node.textContent = v;
    else if (k === "style") { for (const decl of String(v).split(";")) { const [pk, pv] = decl.split(":"); if (pk && pk.trim() && pv) node.style[pk.trim()] = pv.trim(); } }
    else if (k.startsWith("on") && typeof v === "function") node.addEventListener(k.slice(2).toLowerCase(), v);
    else node.attributes[k] = v;
  }
  for (const c of children.flat()) { if (c == null) continue; node.append(c); }
  return node;
};
window.QTR.el = elFactory;

// 全局环境补充
globalThis.document = documentStub;
window.document = documentStub;

// 渲染计数钩子：renderDetail 每次执行都会 clear(detailBody)；以 flowTableWrap 结构不可行，
// 改为包装 detailBody 的 scrollTop setter 记录重绘后的滚动位置，
// 并以「详情区子元素被重建」计数 —— 通过监听 clear 调用次数最直接：包装 window.QTR.clear？
// clear 是解构引用，包装无效。改为：每次 renderDetail 后 detailBody 中第一个卡片 title 变化次数不可靠。
// 最终方案：通过 renderFlows/renderDetail 引用是否存在于模块内无法拿到 —— 用 DOM 断言：
// 非选中流量 update 后，detailBody 的「最后重建时间戳」卡片不该变化。
// 简化且可靠的断言：detailBody.scrollTop 在每次 renderDetail 后被还原为 prevScrollTop，
// 以及 detailBody.children 被重建的次数 = renderDetail 调用次数。这里用子元素重建次数计数：
// 给 detailBody 挂一个标记 —— 在选中后记录 children.length 与内容指纹，每次事件后比较。

// ===== 导入页面模块并挂载 =====
const mod = await import("../ui_web/static/js/pages/mitm.js");
const mount = new FakeNode("div");
mod.mitmPage(mount);
await new Promise((r) => setTimeout(r, 10)); // 等 init 的 get_state

// 从 Bus 常驻订阅驱动事件；选中态经点击行设置（模拟用户点击第一行）
function rowClick(rowIndex) {
  // renderFlows 后 flowTbody.children[rowIndex] 即对应行
  // 遍历 mount 树找 tbody（FakeNode 无 querySelector，手工递归）
  let found = null;
  (function walk(n) { if (found) return; if (n.tagName === "TBODY") { found = n; return; } for (const c of n.children) walk(c); })(mount);
  assert.ok(found, "flowTbody 存在");
  const tr = found.children[rowIndex];
  assert.ok(tr, `第 ${rowIndex} 行存在`);
  // 行点击走 tbody 事件委托：FakeNode 无原生冒泡，用 dispatchBubbling 模拟
  // click 从 tr 沿 parentNode 冒泡到 tbody 的真实浏览器行为
  dispatchBubbling(tr, "click");
}

/** 等待渲染节流的 rAF（stub 中 = setTimeout 0）跑完：所有 emit/click 断言前调用 */
async function flushRender() {
  await new Promise((r) => setTimeout(r, 30));
}

/** 模拟浏览器事件冒泡：事件只在真正注册监听的层触发，target 恒为原始节点 */
function dispatchBubbling(node, type) {
  let cur = node;
  while (cur) {
    // 传原始节点作为 target（真浏览器冒泡中 target 不随传播层改变）
    cur.dispatchBubbled(type, node);
    cur = cur.parentNode;
  }
}

let flowCounter = 0;
function pushFlow(extra = {}) {
  flowCounter += 1;
  return {
    id: `flow-${flowCounter}`, time: "10:00:0" + flowCounter, time_full: `2026-09-23 10:00:0${flowCounter}`,
    method: "GET", url: `https://example.com/api/${flowCounter}`, path: `/api/${flowCounter}`,
    request_host: "example.com", status_code: 200, response_reason: "OK", duration_ms: 10, size: 100,
    request_headers: "A: b", request_body: "req-body-" + flowCounter, response_headers: "B: c", response_body: "resp-body-" + flowCounter,
    breakpoint_paused: false, breakpoint_matched: false, ...extra,
  };
}

// 内容指纹：递归收集 textContent
function fingerprint(n) { return n.children.length ? n.children.map(fingerprint).join("|") : n.textContent; }

// ---- 场景 1：选中 flow-1（response tab），其他流量 update 不应重绘详情 ----
Bus.emit("mitm_flow_new", { item: pushFlow() });
Bus.emit("mitm_flow_new", { item: pushFlow() });
Bus.emit("mitm_flow_new", { item: pushFlow({ status_code: null }) });
await flushRender();
rowClick(0); // 选中 flow-1
await flushRender();

// 找到 detailBody（.detail-body class 的 div：详情列内）
let detailBody = null;
(function walk(n) { if (detailBody) return; if (n.className && String(n.className).split(/\s+/).includes("detail-body") && n.tagName === "DIV") { detailBody = n; return; } for (const c of n.children) walk(c); })(mount);
assert.ok(detailBody, "detailBody 存在");
const fpBefore = fingerprint(detailBody);

// 其他流量（flow-2）收到 update：详情不应重建
Bus.emit("mitm_flow_update", { item: pushFlow.call ? { id: "flow-2", time: "10:00:02", method: "GET", path: "/api/2", request_host: "example.com", status_code: 200, duration_ms: 11, size: 101, request_body: "req-body-2", response_body: "resp-body-2-updated" } : null });
await flushRender();
const fpAfterOther = fingerprint(detailBody);
assert.strictEqual(fpAfterOther, fpBefore, "场景1: 非选中流量 update 后详情内容不应变化（滚动位置自然保持）");

// ---- 场景 2：在「响应」tab 阅读响应体时，选中流量自身 update（响应到达）：重绘 + 滚动位置保持 ----
// 切到响应 tab（先找到 tab 按钮）
let tabBtns = [];
(function walk(n) { for (const c of n.children) { if (c.tagName === "BUTTON" && ["总览", "请求", "响应"].includes(c.textContent)) tabBtns.push(c); walk(c); } })(mount);
assert.ok(tabBtns.length >= 3, "找到详情 tab 按钮");
const respBtn = tabBtns.find((b) => b.textContent === "响应");
respBtn.dispatch("click"); // 切 tab → detailKey 变化 → 回到顶部（预期行为）
await flushRender();
assert.strictEqual(detailBody.scrollTop, 0, "场景2a: 切换标签页后应回到顶部");
detailBody.scrollTop = 1234; // 模拟用户已滚动到响应体中部
Bus.emit("mitm_flow_update", { item: { id: "flow-1", time: "10:00:01", time_full: "2026-09-23 10:00:01", method: "GET", url: "https://example.com/api/1", path: "/api/1", request_host: "example.com", status_code: 200, response_reason: "OK", duration_ms: 12, size: 102, request_headers: "A: b", request_body: "req-body-1", response_headers: "B: c", response_body: "resp-body-1-final", breakpoint_paused: false, breakpoint_matched: false } });
await flushRender();
assert.strictEqual(detailBody.scrollTop, 1234, "场景2b: 选中流量自身 update 重绘后滚动位置应还原");
assert.ok(fingerprint(detailBody).includes("resp-body-1-final"), "场景2b: 重绘后应展示更新后的响应内容");

// ---- 场景 3：切换选中行：内容全新，回顶部，展示新流量信息 ----
rowClick(1); // 选中 flow-2
await flushRender();
assert.strictEqual(detailBody.scrollTop, 0, "场景3: 切换选中行后应回到顶部");
assert.ok(fingerprint(detailBody).includes("resp-body-2-updated"), "场景3: 切换后应展示新选中流量内容");

// ---- 场景 4：响应 tab 折叠卡片默认收起（信息/Headers），点击标题展开 ----
// 回到响应 tab（场景 3 停在默认总览 tab）
respBtn.dispatch("click");
await flushRender();
function findCards(root) {
  // 收集详情区内所有 .detail-card（递归），返回 {title → {card, content}}
  const map = {};
  (function walk(n) {
    for (const c of n.children) {
      if (c.className && String(c.className).split(/\s+/).includes("detail-card")) {
        const titleNode = c.children[0] && c.children[0].children.find((x) => String(x.className || "").includes("detail-card-title"));
        if (titleNode) map[titleNode.textContent] = { head: c.children[0], content: c.children[c.children.length - 1] };
      }
      walk(c);
    }
  })(root);
  return map;
}
const respCards = findCards(detailBody);
assert.ok(respCards["响应信息"] && respCards["Headers"] && respCards["Body"], "场景4: 响应 tab 三个卡片存在");
assert.strictEqual(respCards["响应信息"].content.style.display, "none", "场景4a: 响应信息卡默认收起");
assert.strictEqual(respCards["Headers"].content.style.display, "none", "场景4b: Headers 卡默认收起");
assert.strictEqual(respCards["Body"].content.style.display, "", "场景4c: Body 卡默认展开");
assert.ok(!respCards["Headers"].head.textContent.includes("B: c") || respCards["Headers"].content.style.display === "none", "场景4d: 收起状态内容不可见");
// 点击 Headers 标题展开
respCards["Headers"].head.dispatch("click");
assert.strictEqual(respCards["Headers"].content.style.display, "", "场景4e: 点击标题后 Headers 展开");
// 折叠状态跨重绘保持（选中流量 update 触发重绘）
Bus.emit("mitm_flow_update", { item: { id: "flow-2", time: "10:00:02", time_full: "2026-09-23 10:00:02", method: "GET", url: "https://example.com/api/2", path: "/api/2", request_host: "example.com", status_code: 200, response_reason: "OK", duration_ms: 13, size: 103, request_headers: "A: b", request_body: "req-body-2", response_headers: "B: c2", response_body: "resp-body-2-final", breakpoint_paused: false, breakpoint_matched: false } });
await flushRender();
const respCards2 = findCards(detailBody);
assert.strictEqual(respCards2["Headers"].content.style.display, "", "场景4f: 重绘后 Headers 保持展开（session.collapsedCards 记忆）");
assert.strictEqual(respCards2["响应信息"].content.style.display, "none", "场景4g: 重绘后响应信息保持收起");

// ---- 场景 5：Body 卡「放大」按钮打开近全屏弹窗 ----
// openModal stub 初始即记录调用（mitm.js 顶部解构了 window.QTR，后续覆盖无效）
const bodyCard = respCards2["Body"];
const zoomBtn = bodyCard.head.children.find((c) => c.tagName === "BUTTON" && c.textContent === "放大");
assert.ok(zoomBtn, "场景5: Body 卡标题行存在「放大」按钮");
zoomBtn.dispatch("click");
assert.strictEqual(zoomCalls.length, 1, "场景5a: 点击放大打开弹窗");
assert.ok(zoomCalls[0].modalClass && zoomCalls[0].modalClass.includes("fullscreen"), "场景5b: 弹窗为 fullscreen 近全屏样式");
assert.ok(JSON.stringify(zoomCalls[0].body.textContent || fingerprint(zoomCalls[0].body)).includes("resp-body-2-final"), "场景5c: 弹窗包含完整响应内容");

// ---- 场景 6：左右分栏拖拽分割条存在 ----
let splitGrip = null;
(function walk(n) { if (splitGrip) return; if (String(n.className || "").split(/\s+/).includes("split-grip")) { splitGrip = n; return; } for (const c of n.children) walk(c); })(mount);
assert.ok(splitGrip, "场景6: 左右分栏拖拽分割条存在");

// ---- 场景 7：断点暂停流量在列表断点列显示行内「放行」按钮，点击按流量自带阶段放行且不改变选中 ----
// continueCalls 由初始 call stub 内部记录（mitm.js 顶部已解构 call，事后覆盖无效）
Bus.emit("mitm_flow_new", { item: pushFlow({ id: "flow-bp", breakpoint_paused: true, breakpoint_stage: "response", status_code: 200 }) });
await flushRender();
let bpRow = null;
(function walk(n) {
  if (bpRow) return;
  // FakeNode 的 textContent 不随子节点聚合，直接检查第 8 列（断点列）内是否有「放行」按钮
  if (n.tagName === "TR" && n.children.length === 8 && n.children[7].children.some((c) => c.tagName === "BUTTON" && c.textContent === "放行")) { bpRow = n; return; }
  for (const c of n.children) walk(c);
})(mount);
assert.ok(bpRow, "场景7: 断点暂停行的断点列存在「放行」按钮");
const bpPassBtn = bpRow.children[7].children.find((c) => c.tagName === "BUTTON");
assert.ok(bpPassBtn, "场景7: 断点列单元格内是按钮");
bpPassBtn.dispatch("click");
await flushRender();
assert.strictEqual(continueCalls.length, 1, "场景7a: 点击行内放行调用 continue_flow");
assert.strictEqual(continueCalls[0][0], "flow-bp", "场景7b: 放行的是该行流量");
assert.strictEqual(continueCalls[0][1], "response", "场景7c: 阶段取流量自带 breakpoint_stage（响应阶段）");

// ---- 场景 8：新流量进入触发列表重建时，列表滚动位置保持（不自动滚回顶部） ----
// 找到滚动容器（.table-wrap，renderFlows 记录/还原 scrollTop 的节点）
let tableWrap = null;
(function walk(n) { if (tableWrap) return; if (String(n.className || "").split(/\s+/).includes("table-wrap")) { tableWrap = n; return; } for (const c of n.children) walk(c); })(mount);
assert.ok(tableWrap, "场景8: 列表滚动容器存在");
// 先造足够多流量让内容超出视口，再模拟用户滚动到中部
for (let i = 0; i < 30; i++) {
  Bus.emit("mitm_flow_new", { item: pushFlow() });
}
await flushRender();
tableWrap.scrollTop = 800; // 模拟用户已滚动到断点暂停行
await flushRender();
Bus.emit("mitm_flow_new", { item: pushFlow() }); // 新流量进入 → renderFlows 整表重建
await flushRender();
assert.strictEqual(tableWrap.scrollTop, 800, "场景8: 新流量进入重建列表后滚动位置应还原(800)");
// 过滤输入变化（用户主动操作）时同样保持：输入框 input 事件触发的 renderFlows 也走同一路径
Bus.emit("mitm_flow_new", { item: pushFlow() });
await flushRender();
assert.strictEqual(tableWrap.scrollTop, 800, "场景8b: 后续多次重建滚动位置持续保持");

// ---- 场景 9：Body 卡内搜索——输入关键字出现 mark 高亮与 n/m 计数，↑↓按钮可点 ----
// （承接上文：detailBody 停在 flow-2 的响应 tab，Body 内容为 resp-body-2-final）
let searchInput = null;
let bodyPre = null;
(function walk(n) {
  if (n.tagName === "INPUT" && !searchInput) searchInput = n; // 详情区内唯一的 input 即搜索框
  if (n.tagName === "PRE" && String(n.className || "").includes("detail-body") && !bodyPre) bodyPre = n;
  for (const c of n.children) walk(c);
})(detailBody);
assert.ok(searchInput, "场景9: Body 卡存在搜索输入框");
assert.ok(bodyPre, "场景9: Body pre 存在");
searchInput.value = "final";
searchInput.dispatch("input");
await new Promise((r) => setTimeout(r, 500)); // 等防抖 300ms
let marks = [];
(function walk(n) { if (n.tagName === "MARK") marks.push(n); for (const c of n.children) walk(c); })(detailBody);
assert.strictEqual(marks.length, 1, "场景9a: 命中 1 处渲染 1 个 mark");
// 命中 "final" 落在纯文本 Body 里（flow-2 的响应体是纯文本无语法类型），mark 不带 tok- 前缀
// （JSON Body 场景见场景 10 后的补充断言：搜索时 mark 叠加 tok- 类型）
assert.ok(marks[0].textContent === "final", "场景9a-2: mark 文本为命中内容");
let countLabel = null;
(function walk(n) { if (countLabel) return; if (String(n.className || "").includes("body-match-count")) { countLabel = n; return; } for (const c of n.children) walk(c); })(detailBody);
assert.ok(countLabel, "场景9b: 命中计数标签存在");
assert.strictEqual(countLabel.textContent, "1/1", "场景9c: 计数显示 1/1");
// ↓ 按钮：单命中循环跳转不报错，计数保持
let downBtn = null;
(function walk(n) { if (downBtn) return; if (n.tagName === "BUTTON" && n.textContent === "↓") { downBtn = n; return; } for (const c of n.children) walk(c); })(detailBody);
assert.ok(downBtn, "场景9d: 下一个命中按钮存在");
downBtn.dispatch("click");
assert.strictEqual(countLabel.textContent, "1/1", "场景9e: 循环跳转后计数不变");
// 清空搜索：mark 消失、计数清空
searchInput.value = "";
searchInput.dispatch("input");
await new Promise((r) => setTimeout(r, 500));
marks = [];
(function walk(n) { if (n.tagName === "MARK") marks.push(n); for (const c of n.children) walk(c); })(detailBody);
assert.strictEqual(marks.length, 0, "场景9f: 清空关键字后无 mark");
assert.strictEqual(countLabel.textContent, "", "场景9g: 清空关键字后计数为空");

// ---- 场景 10：JSON Body 语法着色——tok-key 等 token span 出现在 pre 中 ----
Bus.emit("mitm_flow_new", {
  item: {
    id: "flow-json", time: "11:00:01", time_full: "2026-09-23 11:00:01", method: "GET",
    url: "https://example.com/api/json", path: "/api/json", request_host: "example.com",
    status_code: 200, response_reason: "OK", duration_ms: 5, size: 64,
    request_headers: "A: b", request_body: "", response_headers: "Content-Type: application/json",
    response_content_type: "application/json",
    response_body: '{"code":0,"msg":"ok"}',
    breakpoint_paused: false, breakpoint_matched: false,
  },
});
await flushRender();
// 按路径定位 flow-json 的行（场景 8 已造了 30+ 条流量，固定下标不可靠）
let jsonRow = null;
(function walk(n) {
  if (jsonRow) return;
  if (n.tagName === "TR" && n.children.length === 8) {
    // FakeNode 的 text 属性直接落在节点 textContent 上（无子文本节点），td.textContent 即 path
    if (n.children[3].textContent === "/api/json") { jsonRow = n; return; }
  }
  for (const c of n.children) walk(c);
})(mount);
assert.ok(jsonRow, "场景10: 找到 flow-json 行");
dispatchBubbling(jsonRow, "click"); // 选中 flow-json（走 tbody 委托冒泡）
await flushRender();
// 重绘后旧 pre 引用失效，重新定位 Body pre：
// Headers 卡也是 pre.detail-body（textContent 直接在节点上无子节点），
// Body 卡着色渲染必然有子节点（token span / 文本节点），取有子节点的那个
bodyPre = null;
(function walk(n) {
  if (bodyPre) return;
  if (n.tagName === "PRE" && String(n.className || "").includes("detail-body") && n.children.length) { bodyPre = n; return; }
  for (const c of n.children) walk(c);
})(detailBody);
assert.ok(bodyPre, "场景10: 重新定位 Body pre");
await flushRender();
// 当前已在响应 tab（detailTab 保持 response），Body 卡应有着色 token
let tokSpans = [];
(function walk(n) { if (n.tagName === "SPAN" && String(n.className || "").startsWith("tok-")) tokSpans.push(n); for (const c of n.children) walk(c); })(detailBody);
const tokClasses = new Set(tokSpans.map((s) => s.className));
assert.ok(tokClasses.has("tok-key"), "场景10a: JSON 键着色 tok-key");
assert.ok(tokClasses.has("tok-number"), "场景10b: JSON 数字着色 tok-number");
// 着色后 pre 文本拼接仍完整（FakeNode textContent 不聚合，用子节点文本拼接）
let joined = "";
(function walk(n) { if (!n.children.length) { joined += n.textContent || ""; return; } for (const c of n.children) walk(c); })(bodyPre);
assert.ok(joined.includes('"code"') && joined.includes('"msg"'), "场景10c: 着色分段内容完整");

// ---- 场景 10 补充：JSON Body 内搜索时 mark 叠加 tok- 类型（搜索高亮保留语法色）----
let jsonSearchInput = null;
(function walk(n) {
  if (jsonSearchInput) return;
  if (n.tagName === "INPUT") { jsonSearchInput = n; return; }
  for (const c of n.children) walk(c);
})(detailBody);
assert.ok(jsonSearchInput, "场景10补充: 找到搜索输入框");
jsonSearchInput.value = "code";
jsonSearchInput.dispatch("input");
await new Promise((r) => setTimeout(r, 500));
let tokMarks = [];
(function walk(n) { if (n.tagName === "MARK" && String(n.className || "").includes("tok-key")) tokMarks.push(n); for (const c of n.children) walk(c); })(detailBody);
assert.strictEqual(tokMarks.length, 1, "场景10d: 搜索 code 时键 code 的 mark 带 tok-key（语法色保留）");
assert.strictEqual(tokMarks[0].textContent, "code", "场景10e: mark 文本正确");
// 清空搜索恢复
jsonSearchInput.value = "";
jsonSearchInput.dispatch("input");
await new Promise((r) => setTimeout(r, 500));

// ---- 场景 11：inline 截断下 JSON 格式化用完整原文解析（截断文本 parse 必失败的历史 bug）----
// 构造一个格式化后超过 20000 字符的合法 JSON：原文短于展示截断线，parse 必须成功
const bigJson = JSON.stringify({ data: "x".repeat(30000), ok: true });
Bus.emit("mitm_flow_new", {
  item: {
    id: "flow-big", time: "12:00:01", time_full: "2026-09-23 12:00:01", method: "GET",
    url: "https://example.com/api/big", path: "/api/big", request_host: "example.com",
    status_code: 200, response_reason: "OK", duration_ms: 5, size: bigJson.length,
    request_headers: "A: b", request_body: "", response_headers: "Content-Type: application/json",
    response_content_type: "application/json",
    response_body: bigJson,
    breakpoint_paused: false, breakpoint_matched: false,
  },
});
await flushRender();
// 选中 flow-big（按 path 定位，同场景 10 做法）
let bigRow = null;
(function walk(n) {
  if (bigRow) return;
  if (n.tagName === "TR" && n.children.length === 8 && n.children[3].textContent === "/api/big") { bigRow = n; return; }
  for (const c of n.children) walk(c);
})(mount);
assert.ok(bigRow, "场景11: 找到 flow-big 行");
dispatchBubbling(bigRow, "click"); // 选中 flow-big（走 tbody 委托冒泡）
await flushRender();
// 点 Body 卡标题行的「JSON」按钮切到格式化（formatKey=response 记忆切为 json）
let jsonFmtBtn = null;
(function walk(n) {
  if (jsonFmtBtn) return;
  if (n.tagName === "BUTTON" && (n.textContent === "JSON" || n.textContent === "文本")) { jsonFmtBtn = n; return; }
  for (const c of n.children) walk(c);
})(detailBody);
assert.ok(jsonFmtBtn, "场景11: 找到 JSON 格式化切换按钮");
jsonFmtBtn.dispatch("click");
await flushRender();
let bigPre = null;
(function walk(n) {
  if (bigPre) return;
  if (n.tagName === "PRE" && String(n.className || "").includes("detail-body") && n.children.length) { bigPre = n; return; }
  for (const c of n.children) walk(c);
})(detailBody);
assert.ok(bigPre, "场景11: 格式化后 Body pre 存在");
let bigJoined = "";
(function walk(n) { if (!n.children.length) { bigJoined += n.textContent || ""; return; } for (const c of n.children) walk(c); })(bigPre);
assert.ok(!bigJoined.includes("JSON 格式化失败"), "场景11a: 截断展示下格式化不报 Unterminated string");
assert.ok(bigJoined.includes('"data"') && bigJoined.includes('"ok"'), "场景11b: 格式化结果正常着色展示");

// ---- 场景 12：高频流量事件下点击仍生效 + rAF 渲染合并 ----
// 连发 20 条流量事件（同一批帧内）：只应触发一次列表重建（节流合并），点击仍能选中
// 记录重建次数：renderFlows 每次执行都会重置 tbody 子节点，监听 tbody 变化不可行，
// 改用 countChip.textContent 赋值次数 —— 简化方案：emit 20 条后立刻（rAF 前旧表仍在）
// 点击第一行，再 flush 等渲染完成，断言选中生效
let clickTargetRow = null;
for (let i = 0; i < 20; i++) {
  Bus.emit('mitm_flow_new', { item: pushFlow({ id: 'flow-burst-' + i, path: '/burst/' + i }) });
}
// 不等待，直接在事件风暴中点第一行（模拟用户在高频抓包时点击）
let burstTbody = null; (function walk(n) { if (burstTbody) return; if (n.tagName === 'TBODY' && n.children.length) { burstTbody = n; return; } for (const c of n.children) walk(c); })(mount);
assert.ok(burstTbody && burstTbody.children.length, '场景12: 流量 tbody 存在且有行');
dispatchBubbling(burstTbody.children[0], 'click');
await flushRender();
let selRow = null; (function walk(n) { if (selRow) return; if (n.tagName === 'TR' && String(n.className || '').split(/\s+/).includes('selected')) { selRow = n; return; } for (const c of n.children) walk(c); })(mount);
assert.ok(selRow, '场景12a: 高频事件中点击后选中生效（存在 selected 行）');
// 风暴 emit 同步发生但渲染在下一帧，点击时表中仍是最早一行 flow-1 —— 选中它即验证
  assert.strictEqual(selRow.getAttribute('data-flow-id'), 'flow-1', '场景12b: 选中的是所点行对应流量（flow-1）');

// ---- 场景 13：实时刷新开关——关闭时不渲染列表仅计数，恢复时一次性渲染 ----
// 找工具栏的实时刷新 checkbox（第一个 checkbox 即实时刷新，断点拦截在后面）
let liveBox = null;
// FakeNode 的 textContent 不聚合子节点：checkbox 结构是 label > input + span(文本)，
// 按「label 内 input + span 文本=实时刷新」识别
(function walk(n) {
  if (liveBox) return;
  if (n.tagName === 'LABEL' && n.children[0] && n.children[0].tagName === 'INPUT'
      && n.children[1] && n.children[1].textContent === '实时刷新') { liveBox = n.children[0]; return; }
  for (const c of n.children) walk(c);
})(mount);
assert.ok(liveBox, '场景13: 工具栏存在实时刷新开关');

// 关闭实时刷新（change 事件）
liveBox.checked = false;
liveBox.parentNode.dispatch('change'); // change 绑在外层 label（checkbox 返回值），FakeNode 无冒泡手动派发到父层
const rowsBefore = (function () { let t = null; (function w(n) { if (t) return; if (n.tagName === 'TBODY' && n.children.length) { t = n; return; } for (const c of n.children) w(c); })(mount); return t.children.length; })();
Bus.emit('mitm_flow_new', { item: pushFlow({ id: 'flow-paused-1', path: '/paused/1' }) });
Bus.emit('mitm_flow_new', { item: pushFlow({ id: 'flow-paused-2', path: '/paused/2' }) });
await flushRender();
const rowsAfter = (function () { let t = null; (function w(n) { if (t) return; if (n.tagName === 'TBODY' && n.children.length) { t = n; return; } for (const c of n.children) w(c); })(mount); return t.children.length; })();
assert.strictEqual(rowsAfter, rowsBefore, '场景13a: 暂停期间新流量不上屏（行数不变）');
// 待显示 chip 显示 +2
let pendingChipNode = null;
(function walk(n) { if (pendingChipNode) return; if (String(n.className || '').includes('chip') && String(n.textContent || '').includes('待显示')) { pendingChipNode = n; return; } for (const c of n.children) walk(c); })(mount);
assert.ok(pendingChipNode && pendingChipNode.textContent.includes('+2'), '场景13b: 待显示计数显示 +2');

// 恢复实时刷新：勾选开关 → 一次性渲染积压流量
liveBox.checked = true;
liveBox.parentNode.dispatch('change');
await flushRender();
const rowsRestored = (function () { let t = null; (function w(n) { if (t) return; if (n.tagName === 'TBODY' && n.children.length) { t = n; return; } for (const c of n.children) w(c); })(mount); return t.children.length; })();
assert.strictEqual(rowsRestored, rowsBefore + 2, '场景13c: 恢复后积压流量一次性上屏');
let chipAfter = null;
(function walk(n) { if (chipAfter) return; if (String(n.className || '').includes('chip') && String(n.textContent || '').includes('待显示')) { chipAfter = n; return; } for (const c of n.children) walk(c); })(mount);
assert.ok(!chipAfter || chipAfter.style.display === 'none' || !String(chipAfter.textContent || '').includes('+'), '场景13d: 恢复后待显示计数隐藏');

// ---- 场景 14：Body 换行开关——默认不换行，勾选后切换 nowrap class ----
// 当前详情区（响应 tab 的 Body 卡）搜索行内应有「换行」checkbox
let wrapBox = null;
(function walk(n) {
  if (wrapBox) return;
  if (n.tagName === 'LABEL' && n.children[0] && n.children[0].tagName === 'INPUT'
      && n.children[1] && n.children[1].textContent === '换行') { wrapBox = n; return; }
  for (const c of n.children) walk(c);
})(detailBody);
assert.ok(wrapBox, '场景14: 搜索行内存在换行开关');
// 默认不换行：pre 带 body-nowrap
let wrapPre = null;
(function walk(n) { if (wrapPre) return; if (n.tagName === 'PRE' && String(n.className || '').includes('detail-body') && n.children.length) { wrapPre = n; return; } for (const c of n.children) walk(c); })(detailBody);
assert.ok(wrapPre, '场景14: Body pre 存在');
assert.ok(String(wrapPre.className || '').includes('body-nowrap'), '场景14a: 默认不换行（body-nowrap）');
// 勾选换行：change 派发到外层 label（checkbox change 绑在返回的 label 上）
wrapBox.children[0].checked = true;
wrapBox.dispatch('change');
assert.ok(!String(wrapPre.className || '').includes('body-nowrap'), '场景14b: 勾选后移除 body-nowrap（换行）');
// 取消勾选恢复不换行
wrapBox.children[0].checked = false;
wrapBox.dispatch('change');
assert.ok(String(wrapPre.className || '').includes('body-nowrap'), '场景14c: 取消后恢复不换行');

// ---- 场景 15：自动滚动开关——默认开启跟随最新流量；取消后保持位置 ----
// FakeNode 不模拟布局，这里显式给列表滚动容器一个可视视口（内容 2000 / 视口 600）
tableWrap.scrollHeight = 2000;
tableWrap.clientHeight = 600;
// 默认勾选：视口在底部（1400 + 600 >= 2000）时，新流量进入后应跟随到新的底部
tableWrap.scrollTop = 1400;
Bus.emit("mitm_flow_new", { item: pushFlow() });
await flushRender();
assert.strictEqual(tableWrap.scrollTop, 2000, "场景15a: 自动滚动开启且视口在底部时应跟随到底部");
// 用户向上翻看：即使自动滚动开启，也不强行拽回底部
tableWrap.scrollTop = 800;
Bus.emit("mitm_flow_new", { item: pushFlow() });
await flushRender();
assert.strictEqual(tableWrap.scrollTop, 800, "场景15b: 用户向上翻看时保持当前位置");
// 工具栏找到「自动滚动」开关，默认应为勾选
let autoScrollBox = null;
(function walk(n) {
  if (autoScrollBox) return;
  if (n.tagName === 'LABEL' && n.children[0] && n.children[0].tagName === 'INPUT'
      && n.children[1] && n.children[1].textContent === '自动滚动') { autoScrollBox = n; return; }
  for (const c of n.children) walk(c);
})(mount);
assert.ok(autoScrollBox, "场景15c: 工具栏存在自动滚动开关");
assert.strictEqual(autoScrollBox.children[0].checked, true, "场景15d: 自动滚动默认勾选");
// 取消勾选：即使视口在底部，也不跟随
autoScrollBox.children[0].checked = false;
autoScrollBox.dispatch('change');
tableWrap.scrollTop = 1400;
Bus.emit("mitm_flow_new", { item: pushFlow() });
await flushRender();
assert.strictEqual(tableWrap.scrollTop, 1400, "场景15e: 取消自动滚动后即使视口在底部也不跟随");
// 重新勾选：立即滚到底部
autoScrollBox.children[0].checked = true;
autoScrollBox.dispatch('change');
assert.strictEqual(tableWrap.scrollTop, 2000, "场景15f: 重新勾选自动滚动立即滚到底部");

console.log("ALL PASS");
console.log(" - 场景1 非选中流量 update：详情内容未变化 ✔");
console.log(" - 场景2a 切换响应 tab：滚动回到顶部 ✔");
console.log(" - 场景2b 选中流量自身 update：内容更新 + 滚动位置还原(1234) ✔");
console.log(" - 场景3 切换选中行：回顶部且展示新流量 ✔");
console.log(" - 场景4 折叠卡片：默认收起/点击展开/跨重绘保持 ✔");
console.log(" - 场景5 Body 放大按钮打开 fullscreen 弹窗 ✔");
console.log(" - 场景6 左右分栏拖拽分割条存在 ✔");
console.log(" - 场景7 断点行内放行按钮：按流量阶段放行、不依赖选中 ✔");
console.log(" - 场景8 新流量进入重建列表：滚动位置保持不回顶 ✔");
console.log(" - 场景9 Body 卡内搜索：mark 高亮 + 1/1 计数 + 循环跳转 + 清空复位 ✔");
console.log(" - 场景10 JSON Body 语法着色：tok-key/tok-number + 内容无损 ✔");
console.log(" - 场景11 inline截断下JSON格式化：完整原文解析不报Unterminated string + 格式化结果着色 ✔");
console.log(" - 场景12 高频流量事件中行点击仍生效（tbody委托+rAF节流合并） ✔");
console.log(" - 场景13 实时刷新开关：暂停不渲染仅计数、恢复一次性上屏 ✔");
console.log(" - 场景14 Body 换行开关：默认不换行、勾选换行/取消恢复 ✔");
console.log(" - 场景15 自动滚动开关：默认勾选跟随底部、取消后保持位置 ✔");
