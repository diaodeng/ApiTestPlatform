"""
录制脚本 type_text/fill 自动区分的 stub 环境真跑验证。

覆盖三个场景：
1. 逐键输入（keydown 可打印字符 + change）→ 记录 type_text；
2. 程序赋值/粘贴（无 keydown + change）→ 记录 fill；
3. checkbox/radio/file 不受追踪影响，仍按原分支记录。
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
  setTimeout: (fn) => 0,
  clearTimeout: () => {},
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

console.log("ALL PASS");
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
