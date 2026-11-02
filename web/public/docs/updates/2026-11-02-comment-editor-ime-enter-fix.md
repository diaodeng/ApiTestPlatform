# 2026-11-02 工单评论编辑器 IME 退格重复与 @人回车选中修复

## 变更背景

用户实测两个输入缺陷（工单 web 评论输入框，M3 Tiptap 行内图文编辑器）：

1. **中文拼音组合期退格重复输入**：输入法拼音还没打完（候选词窗口打开），按退格想删拼音，结果拼音反而重复打进输入框。
2. **@人回车不选中**：输入 @ 弹出候选人列表，上下键能移动高亮，但按回车不选中，必须用鼠标点。

## 根因与修复

### 问题一：prosemirror-view 1.42.8 组合期按键穿透（升级至 1.42.9）

- `web/package.json`：`prosemirror-view` 1.42.8 → **1.42.9**（`--save-exact`，在 `@tiptap/pm@2.27.3` 的 `^1.42.3` 范围内，全树 dedupe 一致，无残留 1.42.8）。
- 1.42.9（2026-10-31 发布）新增 `dispatchKey` 守卫：`view.composing`（IME 组合期）或同一次按键已分发过时，不再把按键分发到 keymap 插件链。组合期退格由此只由输入法/浏览器组合机制处理，不再被 ProseMirror 当真实编辑重复执行。

### 问题二：@tiptap/suggestion onKeyDown 约定误用（CommentRichEditor.vue）

- `onKeyDown` 收到的 props 约定只有 `{view, event, range}`，**不含 `command`**；`command` 只在 `onStart`/`onUpdate` 的 props 里。原代码 `props.command(items[selectedIndex])` 恒抛 TypeError，事件链中断——回车选中自 M3 上线以来从未生效。
- 修复：`onStart`/`onUpdate` 缓存 `props.command` 到闭包 `currentCommand`，`onKeyDown` 用缓存值调用；`currentCommand` 缺失时返回 false 放行。
- 双保险：`onKeyDown` 首行加 `event.isComposing || event.keyCode === 229` 守卫，拼音组合期（回车=确认拼音）统一放行给输入法，不参与联想导航。

## 验证

- harness 独立页（importmap 引生产同款 node_modules）+ 合成 KeyboardEvent：
  - 非组合期 Enter：`@张` → `@张三 `，mention 节点插入，弹层关闭 ✓
  - 组合期 Enter（isComposing=true）：不误选、不插入 mention ✓
  - 组合期 Backspace：`view.input.lastKeyDispatched` 守卫存在，文本不重复 ✓
- `npm run build:prod` 通过。
- IME 真实组合路径无法用合成事件完全复现（ProseMirror 依赖 MutationObserver 读真实 DOM 变更），组合期退格以 1.42.9 官方守卫代码为依据，待用户真机复测。

## 部署

重建前端 dist 即可（本次仅前端改动，无服务端/Agent 变更）。
