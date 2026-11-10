# 工单概览表格溢出与日志搜索结果列表越界修复

日期：2026-11-10。纯前端样式与布局修复，`npm run build:prod` 构建通过，需重建 dist 部署生效。

## 问题一：概览 tab 表格太宽右侧被挡

工单详情页「概览」tab 的最新 AI 结论区域，AI 输出的 Markdown 宽表格会把整个概览撑宽，右侧被相似工单面板遮挡、内容显示不全。

**根因**：
- `el-descriptions` 内部是 `<table>` 布局，单元格宽度默认由内容撑开（auto 布局），MarkdownView 渲染的宽表格/长日志把 descriptions 表整体撑破外层容器。
- MarkdownView 表格虽有 `display: block; overflow-x: auto`，但父级容器被撑开后 `max-width` 缺失，表格按内容实际宽度展开。

**修复**：
- `TicketDetailOverviewTab.vue`：结论 descriptions 加 `overview-conclusion-desc` 类——`table-layout: fixed` 强制列宽按容器分配、单元格 `min-width: 0; max-width: 0` 收敛内容宽度（max-width:0 是 table 单元格下让内容尊重容器宽度的惯用约束，内容自身可再横向滚动）。
- `MarkdownView.vue`：表格补 `max-width: 100%`，宽表格在窄容器内不撑破父级、自身横向滚动。

## 问题二：日志搜索结果列表覆盖详情收起区

日志查看弹窗中，搜索结果很多时结果列表超出结果显示区域，覆盖到日志详情收起后显示的区域。

**根因**：结果虚拟表格（el-table-v2）高度按 `windowHeight - 250` 等固定窗口值推算，与面板实际可用高度脱节——上下文面板收起、内容区出现滚动后，表格仍按旧窗口值撑大，列表溢出面板边界盖住下方收起区。

**修复**（`LogViewerDialog.vue`）：
- ResizeObserver 监听内容区时同步记录实测高度 `contentHeight`（原先只记宽度）。
- `resultTableHeight` 改为按 `contentHeight - 92`（面板头部/内边距/间距开销）计算，容器实测值未就绪时才退回原窗口推算；收起/展开面板后高度自动跟随。
- `.log-view-panel` 加 `min-width: 0; max-width: 100%; overflow: hidden` 溢出防御，面板内容不再把面板撑出容器显示区域。

## 涉及文件

- `web/src/components/ticket/LogViewerDialog.vue`
- `web/src/views/ticket/components/detail-tabs/TicketDetailOverviewTab.vue`
- `web/src/components/common/MarkdownView.vue`

## 验证

- `npm run build:prod` 构建通过（3272 modules，45s）。
- 待真机验证：prod 工单概览宽表格横向滚动不遮挡；日志搜索大结果集 + 详情收起时列表不越界。
