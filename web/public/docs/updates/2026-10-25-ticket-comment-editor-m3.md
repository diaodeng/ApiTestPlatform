# 2026-10-25 工单评论 web 编辑器升级（M3：Tiptap 行内图文）

## 背景

M1/M2（`2026-10-25-ticket-comment-mention-segments.md`）交付后，评论的 @人/图片已是结构化片段（`attachments.segments`），但 web 编辑端仍是"纯文本框 + 图片条"：图片只能追加在文末，编辑时无法在光标处插图、无法行内 @人。M3 按 `wiki/features/ticket-comment-interleave-mention.md` 路线交付 web 编辑器（App 编辑端维持选图模式，契约天然兼容）。

## 方案与改动

**编辑器组件** `web/src/views/ticket/components/detail-tabs/CommentRichEditor.vue`（新增，基于 `@tiptap/vue-3 + starter-kit + extension-mention` 2.27.3）：

- 仅保留段落/文本/撤销重做（禁用标题/加粗/列表/硬换行等富文本标记），评论语义保持纯文本；
- **图片节点**（自定义 `commentImage` 行内原子节点）：插入即上传飞书（复用 `/ticket/comments/image`），本地预览占位 → 上传完成原位回填 imageKey → 失败自动删除节点；**粘贴截图/拖拽图片由编辑器原生接管**（仅接管"纯图无文本"剪贴板，防富文本复制误传）；
- **@人节点**（官方 mention 扩展 + 自绘联想弹层）：`@` 触发、300ms 防抖接群成员缓存搜索、↑↓/Enter/Escape 键盘导航，选中插入携带 openId 的 mention 节点；
- Ctrl/Cmd+Enter 提交、字数 4000 上限提交时校验、占位文案、内部评论勾选移除图片节点（watch + 提交兜底）；
- 序列化：按文档序导出 `content`（mention→"@姓名"、image→"[图片]" 占位）+ `comment_images` + `mentions`，**提交契约与 M1 完全一致**（后端位置感知构建 segments），编辑器行内位置由 content 占位符精确保留。

**后端（既有服务的增量升级）**：
- `TicketCommentSegmentService.build_comment_segments` 重写为**位置感知**：mention 封闭集合与 `[图片]` 占位符在正文原位穿插消费 image_keys；占位符多于图片保留文本兜底；图片多于占位符（App/旧数据）尾部追加（M1 行为兼容）；
- `_build_post_rows_from_segments` 图片改为**当前行内插入** img 元素（飞书 post 单行 text/at/img 混排）→ 群话题真行内图文（M1 的"每图独立成行"升级）；相邻文本元素合并避免碎片化；
- `_build_bitable_comment_text`：正文已含 `[图片]` 占位时原样保留（编辑器行内位置），无占位符形态仍尾部追加。

**composer 替换**：`TicketDetailCommentsTab.vue` 移除 el-mention/图片条/粘贴拖拽处理（全部由编辑器接管），发布按钮禁用条件改由编辑器状态驱动（空内容/图片上传中）。

## 实测修复（上线当日反馈）

1. **web 无法输入评论（编辑器渲染崩溃）**：`CommentRichEditor.vue` 模板第 4 行误引用了父组件才有的 `editorState.imageCount`（组件内部应为本地 `imageCount` ref），渲染即抛 `Cannot read properties of undefined (reading 'imageCount')`，导致整个评论 Tab 渲染失败（编辑器/评论列表全空、页签切换失效）。已修正引用；本地浏览器复测编辑器挂载。
2. **图文换行变一行**：M3 一版把列表展示图片渲染为与文字同行、飞书回帖图片也混排在文字行内，与"图文换行"预期不符（App 端块级交替为正确形态）。已统一为**图片块级独立成行**：编辑器图片节点改块级（插图即独立一行）、列表展示图片块级显示、飞书回帖图片恢复独立一行（回帖图片尺寸更大）；多维表格占位符位置不变。
3. **登录按钮颜色**：登录按钮误用 `type="info"`（灰色，可点击但观感似禁用），改为 `type="primary"` 主题蓝。

## 验证

- `pytest`：M1 测试同步更新（位置感知构建用例、"@zhang test" 用例、行内混排 post 用例）+ 全部回归共 **71 passed**；`ruff` 全过；
- `npm run build:prod` 构建通过；
- 待人工冒烟：web 编辑器内光标处插图（图片按原位穿插显示）、粘贴截图、拖拽图片、@联想键盘导航、发布后评论列表穿插、群话题收到真行内图文回帖、bitable 占位原位、内部评论勾选移除图片、纯图评论、Ctrl+Enter。

## 已知边界

- App 编辑端不变（选图模式，图片追加文末）；App 展示端按 M2 块级交替渲染 web 发的行内图文；
- 编辑器禁用加粗/标题等标记：粘贴带格式文本会退化为纯文本（marks 不保留）；
- 同名成员 @ 区分仍依赖姓名（mention 节点已携带 openId，飞书侧真实 @ 已精确；展示层同名仍同色，属可接受边界）。
