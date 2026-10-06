# 2026-10-06 App 文本长按选择复制与关键内容一键复制

## 背景

- App 各页面文本此前均以默认 `<text>` 渲染，uni-app 的 `text` 组件 `selectable` 默认 false，且全工程未开启过该属性、也没有任何 `@longpress` 处理，导致长按文本无任何反应，无法选择/复制工单编号、描述、评论、AI 分析结果等内容，需要把信息转发给他人时只能手动抄写。

## 变更内容

### 原生文本选择（`selectable` 属性，零 JS 逻辑）

- 以下文本块开启 `selectable`，App 端长按唤起系统选择菜单（Android：复制/全选/分享；iOS：放大镜+复制菜单），H5 端映射为 `user-select: text` 支持触屏/鼠标选择：
  - 工单详情页（`app/src/pages/ticket/detail.vue`）：工单编号、工单标题、问题描述（原文/译文）、评论内容、协同消息内容、日志拉取记录的参数与错误信息、AI 任务 Tab 的错误信息、AI 任务详情的提示词/原始输出/分析结果三个大文本区块；
  - 个人中心（`app/src/pages/mine/mine.vue`）：顶部服务器地址、「当前服务」值；
  - 设置页（`app/src/pages/settings/settings.vue`）：服务地址、服务账号。

### 一键整块复制（长段落补充）

- 通用方法 `copyText`（detail.vue 内）：`uni.setClipboardData` 复制到剪贴板；空文本提示「暂无内容可复制」不执行；失败记 `console.warn` 并提示重试。成功提示依赖框架自带「内容已复制」系统 toast（uni-app 框架 `setClipboardData` 的 `showToast` 默认 true，App/H5 实现均已确认），不再叠加自定义 toast，避免双重提示。
- 描述区块（detail.vue）：描述操作区新增「复制」按钮（`copyDescription`），复制当前 Tab 内容——原文 Tab 复制工单描述、译文 Tab 复制 AI 译文；内容为空时提示「暂无描述/暂无译文」，不复制占位文案。
- AI 任务详情（detail.vue）：提示词/原始输出/分析结果三个区块标题行改为「标题 + 复制按钮」布局（新增 `.ai-detail-sec-head` / `.ai-detail-copy-btn` 样式），点「复制」一键复制整块内容（分析结果复制格式化后的 JSON 文本）；区块内文本仍支持长按部分选择。

## 实现口径

- 只用 uni-app 官方 `text selectable` 能力，未引入三方组件；已验证两端落地方式：H5 端为组件 prop（`userSelect || selectable` 均生效），App 端编译为 `uni-text[selectable]{cursor:auto;-webkit-user-select:text;user-select:text}` 框架样式，长按走 WebView 原生选择。
- 长按选择与现有手势无冲突：详情页内容文本块均未绑定 `@click`；AI 任务列表行有整行 `@click`，长按选择与点击是不同手势，长按选择后松开不会触发行点击。
- 弹层内的 `input`/`textarea` 本身原生支持长按复制，未做改动。

## 涉及文件

- `app/src/pages/ticket/detail.vue`（selectable 共 10 处、复制按钮 4 处、copyText/copyDescription 方法、AI 详情标题行样式）
- `app/src/pages/mine/mine.vue`（selectable 2 处）
- `app/src/pages/settings/settings.vue`（selectable 2 处）
- 用户说明：`web/public/docs/mobile_app.md`（新增「文本选择与复制」章节，工单详情/AI 分析/版本范围相应更新）

## 验证

- `npm run build:app` 构建通过；编译产物 `app-service.js` 中确认 `selectable:""` 已落入工单编号/标题/描述等 vnode、4 个复制按钮 onClick 已接线、`setClipboardData` 调用 2 处（新增 copyText + 原有链接复制兜底）。
- H5 端组件实现（`@dcloudio/uni-h5`）与 App 端框架样式（`uni-text[selectable]`）均已源码级确认支持。
- 真机长按选择、复制按钮的实际交互待发版后人工验收（本机无 Android/iOS 运行环境）。

## 风险与后续

- iOS App-vue 长按选择的系统菜单 UI 随 iOS 版本略有差异，如个别版本体验不佳，「复制」按钮已是整块复制的兜底路径；
- 后续若发布微信小程序端，`text` 需补 `user-select` 属性（当前 App/H5 无需）。
