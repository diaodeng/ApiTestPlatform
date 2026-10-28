"""
录制脚本 type_text/fill 自动区分 + Chosen 下拉点选兼容的 stub 环境真跑验证。

覆盖八个场景：
1. 逐键输入（keydown 可打印字符 + change）→ 记录 type_text；
2. 程序赋值/粘贴（无 keydown + change）→ 记录 fill；
3. checkbox/radio/file 不受追踪影响，仍按原分支记录；
4. Enter keydown（不可打印）不标记 typed，但触发 press 步骤；
5. 定制版 Chosen（mouseup 后 click 不派发）→ 兜底补发一条"选择下拉项"点击；
6. 标准版 Chosen（mouseup + click 均派发）→ 去重后只记一次普通点击；
7. Alt+点击结果项是断言拾取，不触发下拉点选兜底。
"""

import io
import re
import subprocess
import sys
import tempfile
import os

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from services.web_test_service import RECORDER_SCRIPT

HARNESS = """
const events = [];
const listeners = {};
class FakeElement {
  constructor(tag, attrs = {}) {
    this.tagName = tag.toUpperCase();
    this.attributes = attrs;
    this.value = attrs.value || "";
    this.checked = false;
    this.files = [];
    this.selectedOptions = [];
    this.classList = { [Symbol.iterator]: function* () {} };
    this.innerText = "";
    this.textContent = "";
    this.labels = [];
  }
  getAttribute(name) { return this.attributes[name] ?? null; }
}
const documentObj = {
  addEventListener: (type, fn) => { (listeners[type] ||= []).push(fn); },
  querySelectorAll: () => [],
  evaluate: () => ({ snapshotLength: 0, snapshotItem: () => null }),
};
const windowObj = {
  location: { href: "https://example.com/page" },
  addEventListener: () => {},
  // 兜底定时器需要真实调度（Chosen 兼容场景依赖 setTimeout 实际触发）
  setTimeout: (fn, delay) => setTimeout(fn, Math.min(delay || 0, 5)),
  clearTimeout: (id) => clearTimeout(id),
  screen: {},
  CSS: { escape: (v) => v },
  __qtrRecordEvent: (payload) => events.push(payload),
};
globalThis.window = windowObj;
globalThis.document = documentObj;
globalThis.XPathResult = { ORDERED_NODE_SNAPSHOT_TYPE: 7 };
globalThis.Element = FakeElement;
globalThis.WeakSet = WeakSet;
window.Element = FakeElement;

<SCRIPT>

// ---- 场景断言 ----
const dispatch = (type, event) => { (listeners[type] || []).forEach((fn) => fn(event)); };
const fireKeydown = (target, key) => dispatch("keydown", { key, target, altKey: false });
const fireChange = (target) => dispatch("change", { target });
const sleep = (ms) => new Promise((resolve) => setTimeout(resolve, ms));

// 场景使用 await（兜底定时器是真实 setTimeout），整体包在 async IIFE 中
await (async () => {

const assert = (cond, msg) => { if (!cond) { console.error("FAIL: " + msg); process.exit(1); } };

// 场景1：逐键输入 7581 → type_text
const input1 = new FakeElement("input", { type: "text" });
"7581".split("").forEach((ch) => fireKeydown(input1, ch));
input1.value = "7581";
fireChange(input1);
let last = events[events.length - 1];
assert(last.actionType === "type_text", "场景1 应记 type_text，实际 " + last.actionType);
assert(last.params.text === "7581", "场景1 params.text 应为 7581");
assert(last.stepName === "逐键输入文本", "场景1 步骤名应为 逐键输入文本");
assert(last.rawEvent.inputMode === "type_text", "场景1 rawEvent.inputMode");

// 场景2：程序赋值（无 keydown）→ fill
const input2 = new FakeElement("input", { type: "text" });
input2.value = "hello";
fireChange(input2);
last = events[events.length - 1];
assert(last.actionType === "fill", "场景2 应记 fill，实际 " + last.actionType);
assert(last.params.value === "hello", "场景2 params.value");

// 场景3：textarea 逐键输入 → type_text
const ta = new FakeElement("textarea", {});
fireKeydown(ta, "a");
fireKeydown(ta, "b");
ta.value = "ab";
fireChange(ta);
last = events[events.length - 1];
assert(last.actionType === "type_text", "场景3 应记 type_text，实际 " + last.actionType);

// 场景4：checkbox 不受 keydown 追踪影响（勾选快捷键空格也应保持原分支）
const cb = new FakeElement("input", { type: "checkbox" });
fireKeydown(cb, " ");
cb.checked = true;
fireChange(cb);
last = events[events.length - 1];
assert(last.actionType === "check", "场景4 应记 check，实际 " + last.actionType);

// 场景5：Enter keydown（不可打印）不标记 typed，但触发 press 步骤
const input5 = new FakeElement("input", { type: "text" });
fireKeydown(input5, "Enter");
input5.value = "x";
fireChange(input5);
const steps = events.slice(-2);
assert(steps[0].actionType === "press" && steps[0].params.key === "Enter", "场景5 Enter 应记 press");
assert(steps[1].actionType === "fill", "场景5 仅 Enter 应记 fill，实际 " + steps[1].actionType);

// ---- Chosen 下拉点选兼容场景 ----
// FakeElement 需要支持 classList.contains 与 parentElement 供 findResultElement 使用
const makeResult = (text) => {
  const el = new FakeElement("li", {});
  el.innerText = text;
  el.textContent = text;
  el.classList = { contains: (c) => c === "active-result" };
  return el;
};
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

// 场景6：定制版 Chosen——mouseup 后 click 不派发（DOM 被重建），兜底补发一条点击步骤
const before6 = events.length;
const result6 = makeResult("S001-Centrepoint Basement");
dispatch("mouseup", { target: result6, altKey: false });
await sleep(120);
const mid6 = events.slice(before6);
assert(mid6.length === 1, "场景6 兜底应只补发 1 条，实际 " + mid6.length);
assert(mid6[0].actionType === "click", "场景6 兜底应为 click");
assert(mid6[0].stepName === "选择下拉项 S001-Centrepoint Basement", "场景6 步骤名应为 选择下拉项 <文本>，实际 " + mid6[0].stepName);
assert(mid6[0].rawEvent.trigger === "chosen_result_pick", "场景6 rawEvent.trigger 应为 chosen_result_pick");

// 场景7：标准版 Chosen——mouseup 后 click 正常到达同一结果项，只记一次不双发
const before7 = events.length;
const result7 = makeResult("7565-Guardian Horizon Mall Johor");
dispatch("mouseup", { target: result7, altKey: false });
dispatch("click", { target: result7, altKey: false });
await sleep(120);
const mid7 = events.slice(before7);
assert(mid7.length === 1, "场景7 标准版应只记 1 条（去重），实际 " + mid7.length);
assert(mid7[0].stepName === "点击 7565-Guardian Horizon Mall Johor", "场景7 应由 click 分支记录，实际 " + mid7[0].stepName);

// 场景8：Alt+点击结果项是断言拾取，不应触发下拉点选兜底
const before8 = events.length;
const result8 = makeResult("S002-Test Mall");
dispatch("mouseup", { target: result8, altKey: true });
await sleep(120);
assert(events.length === before8, "场景8 Alt+点击不应补发下拉点选步骤");

console.log("ALL PASS");
})();
"""

script_body = RECORDER_SCRIPT.replace("\\\\", "\\")
harness = HARNESS.replace("<SCRIPT>", script_body)
with tempfile.NamedTemporaryFile("w", suffix=".mjs", delete=False, encoding="utf-8") as f:
    f.write(harness)
    path = f.name
try:
    result = subprocess.run(["node", path], capture_output=True, text=True, timeout=30)
finally:
    os.unlink(path)


def test_recorder_type_text_distinction():
    """录制脚本 stub 环境真跑：逐键输入记 type_text，赋值/粘贴记 fill，原分支不受影响。"""
    assert result.returncode == 0, f"stdout={result.stdout}\nstderr={result.stderr}"
    assert "ALL PASS" in result.stdout
