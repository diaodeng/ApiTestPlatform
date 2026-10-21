# 2026-10-20 客户端 mitmproxy Body 语法高亮与卡内搜索

## 变更主题

mitmproxy 页面请求 / 响应 Body 展示升级：新增**零依赖语法着色**（JSON / HTML / XML / JavaScript / CSS）与**卡片内搜索**（命中计数、循环跳转），主界面 Body 卡与「放大」弹窗均支持。

## 背景

此前 Body 仅以纯文本 `<pre>` 展示，只有 JSON 格式化切换，大响应难以定位关键字；pywebview（WebView2）不支持浏览器原生 Ctrl+F，需要自绘搜索。

## 实现

- 新增 `client_new/ui_web/static/js/lib/syntax.js`：零依赖轻量 tokenizer + 渲染管线。纯逻辑不碰 DOM，便于单测：
  - `detectSyntaxLang(contentType, text)`：Content-Type 优先 + 内容启发式（JSON 需 parse 成功、HTML/XML 需开头标签特征）判定语言；
  - `tokenize(text, lang)`：JSON（字符串转义安全、键/值区分）、HTML/XML（注释/CDATA/DOCTYPE/script 内 JSON 二次着色）、JS（关键字/注释/字符串/数字）、CSS（选择器/属性/值/注释）；
  - `buildSegments(text, lang, keyword)`：token 分段与搜索命中区间合并，输出段数组，命中段 `match=true` 渲染为 `<mark>`，语法段渲染为 `.tok-xxx` span；段数超 `MAX_SEGMENTS`(20000) 降级为纯文本+命中标记。
- `mitm.js` 新增 `createBodyViewer`：pre + 搜索行（输入框 300ms 防抖 / n+m 计数 / ↑↓ 按钮 / Enter、Shift+Enter 跳转 / 当前命中加深）+ 按语言着色渲染。主界面卡（inline，截断 20000 字符）与放大弹窗（全文）复用；JSON 格式化切换后整体重建查看器。搜索关键字按 `session.searchKeywords[formatKey]` 记忆（切页不丢，主界面与弹窗共用）。
- 防卡顿降级：文本 > 20 万字符放弃着色仅搜索；渲染命中 > 2000 处时尾部提示仅高亮前 2000 处。
- `app.css` 追加 `.tok-*` 双主题配色（浅色低饱和 / 深色 Dark+ 风格，含 auto 深色媒体查询）、`mark.body-match` 命中样式、`.body-search-row` / `.body-content-wrap` 布局。
- 后端零改动；无新第三方依赖（此前分析过 Monaco/CodeMirror/Prism，均因体积或打包器约束放弃，自写 tokenizer 约 300 行）。

## 测试

- 新增 `client_new/tests/test_ui_syntax.mjs`：语言判定 / 四语言分词 / 分段无损 / 搜索区间 / 段数降级，全过。
- 扩展 `client_new/tests/stub_mitm_detail_scroll.mjs`：场景 9（搜索 mark + 1/1 计数 + 循环跳转 + 清空复位）、场景 10（JSON 着色 tok-key/tok-number + 内容无损），既有场景 1–8 回归全过。
- `node --check` mitm.js / syntax.js / app.js 通过；`test_mitm_body_encoding.py` 11 用例回归通过。

## 注意

- 需重打包部署客户端（spec 打包按 ui_web/static 整目录递归收集，新增 js/lib/syntax.js 自动随包，无需改 spec）。
- Headers 卡保持纯文本（结构化 k: v 行无着色收益）；Form/Cookies 同理。

## 追加修复（同日二批）

首版部署后反馈两个缺陷，已修复：

1. **Body 分段各占一行（key 一行、冒号一行、值一行、命中高亮独立成行）**：根因是 `.detail-body` 这个 class 同时用于详情容器 div 与 Body 的 `pre`，容器规则的 `display: flex; flex-direction: column` 一并作用到 pre——旧版纯文本渲染只有一个文本节点看不出问题，分段着色后每个 token span / mark 成了独立 flex 子项被逐个换行。修复：`pre.detail-body` 显式 `display: block` 恢复 pre 原生块级排版，命中高亮只加颜色不改布局。
2. **点击 JSON 格式化报 "Unterminated string"**：首版误用「截断到 2 万字符后的文本」做 JSON.parse，超长 Body 必然解析失败。修复：回归旧版口径——用**完整原文**解析、只对格式化后的展示结果截断。新增 stub 场景 11（3 万字符 Body 格式化）防回归。

## 追加修复（同日三批）

**搜索高亮时语法高亮失效**：首版实现按"段起点"查询 token 类型，起点落在空白/标点上的段整段丢色甚至串色，命中段则完全不带语法色。已重写合并算法为「token × 命中区间求交」（双指针一趟 O(token数+命中数)）：每个 token 与覆盖它的命中区间切分，子段继承所属 token 的语法类型，命中子段同时带 match 标记——搜索高亮与语法着色现在完全共存，mark 元素叠加所属 `.tok-xxx` 类、只改底色不改字色。布局不受影响。

测试：syntax 单测补命中段保类型断言（含缩进 JSON、跨 token 边界命中）；stub 场景 10 补"搜索 code 时键的 mark 带 tok-key"断言。

## 追加修复（同日四批）

**超长响应 JSON 格式化必报错（/pos/init 实测）**：`decode_body` 的 20 万字节解码采样（`DECODE_SAMPLE_LIMIT`）把截断文本当完整结果返回——超长 JSON 从中间被切断，前端格式化报 `Unterminated string` / `Expected ',' or '}'`（position 恒紧贴 20 万）。代理转发的原始数据完整，应用能正常解析，仅抓包展示缺尾。修复：采样只用于编码推断与命中判定，确定编码后对**完整字节**一次解码；全文解码罕见失败时按 utf-8+replace 兜底展示。新增 3 个超长 Body 回归测试（JSON/GBK HTML/端到端 `_format_content`），编码链 14 用例全过。

## 追加修复（同日五批）

**高频抓包时流量列表点击间歇性失效**：列表每条流量事件都整表重建（上限 500 行全量推倒重来），高频抓包时一秒内重建几十次，用户点击的行在 mousedown 与 click 之间被替换，click 目标脱离 DOM 导致点击静默丢失。两项修复：

1. **行点击改事件委托**：监听只绑在 tbody 上一次（行重建不影响监听），行节点带 `data-flow-id`，点击时从目标向上找 tr、按 id 从 flows 解析选中项——点击不再依赖行节点存活。
2. **渲染节流**：流量事件先置 dirty 标记，用 requestAnimationFrame 合并到下一帧只刷一次列表——同一帧内多条流量只重建一次表，高频抓包时重建次数从"每秒几十次"降到"每帧至多一次"，CPU 占用同步下降。

stub 新增场景 12（20 条流量风暴中点击仍生效），12 场景全过。方案 3（增量行更新）经评估暂不做：500 条上限 + 过滤重绘/断点状态列变更等场景仍需全量重建兜底，双渲染路径维护成本大于收益，节流后每帧一次的整表重建（约 1~3ms）已无感知卡顿。

## 追加修复（同日六批）

**列表点击失效在上一轮修复后仍存在（真实环境）**：上一轮的前端节流只合并了"渲染"，但真正的瓶颈在**后端推送**——每条流量事件都是一次独立的 `evaluate_js`（pywebview 同步等待 WebView2 UI 线程执行完 JS 才返回），高频抓包时几十条/秒的脚本任务把 WebView2 UI 线程任务队列灌满，用户点击等 input 事件被洪流延后甚至错过处理时机。修复：**后端按 50ms 窗口批量推送**——同窗口内所有 flow 事件合并为一次 `mitm_flow_batch` 事件（`{items: [{event, item}...]}`）下发，`evaluate_js` 调用次数从"每条一次"降到"每窗口一次"（实测 20 条合并为 1 次）；前端 Bus 订阅 `mitm_flow_batch` 按序应用（同 id 后到覆盖），批内含选中流量更新时合并重绘一次详情。保留 `mitm_flow_new` / `mitm_flow_update` 单条事件兼容。

**超长内容语法高亮的阈值说明**：放大弹窗超过 20 万字符不高亮是**刻意的防卡顿降级**（`SYNTAX_MAX_CHARS`，超限后仍保留卡内搜索），90K 能高亮、600K 不能正是该阈值的表现。如需调整阈值可后续反馈。

## 追加修复（同日七批）

批量推送后点击失效明显减少但仍偶发"点击无反应需重新点击"，两步收敛：

1. **详情渲染降载**：选中流量被自动更新（如响应到达）触发的详情重绘改为 rAF 调度 + 轻量模式（Body 卡跳过 tokenize 分段着色，纯文本展示）——用户主动点击行/切 tab/切格式仍是完整渲染。UI 线程不再在事件风暴中执行几十毫秒级的同步分段渲染任务（这类任务是输入事件被丢弃的残余根因）。
2. **实时刷新开关**（工具栏，默认开）：关闭后新流量只入内存不上屏，顶栏显示「+N 待显示」，点击该 chip 或重新勾选一次性渲染积压流量。看包分析时暂停后界面完全静止、点击 100% 可靠——Charles/Fiddler 暂停按钮的标准做法。

方案 A（增量行更新）经用户确认暂不做：收益不覆盖"事件被丢弃"型失效，双渲染路径一致性维护成本高、隐蔽 bug 风险大。stub 新增场景 13（暂停不渲染仅计数/恢复一次性上屏），13 场景全过。

## 追加功能（同日八批）

**Body 换行开关**：主界面 Body 卡搜索行与放大弹窗标题行新增「换行」勾选，**默认不换行**（`white-space: pre` + 横向滚动，长行保持原始形态、列对齐可读）；勾选后按窗口宽度自动换行（pre-wrap）。状态按「请求 / 响应 / 放大弹窗」分别记忆在 `session.bodyWrap`，切页不丢；主界面与放大弹窗各自独立切换。stub 新增场景 14（默认不换行 / 勾选切换 / 取消恢复），14 场景全过。
