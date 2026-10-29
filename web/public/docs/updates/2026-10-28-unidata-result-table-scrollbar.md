# 大数据查询结果区：双层横向滚动条修复 + 宽表显示优化

> **后续调整（2026-10-29）**：
> 1. 列设置的**默认值改为勾选全部列**（原方案是宽表默认只展开前 12 列）。原因：默认折叠会让用户误以为"查询结果缺字段"，折叠应作为用户主动选择——需要时在「列设置」点「前 12 列」或逐列取消勾选即可，「已折叠 N 列」提示只在确实有列被隐藏时出现。
> 2. **移除表头上方的镜像横向滚动条**：上线后用户反馈"顶部一条 + 底部一条 = 又是两个滚动条"。按用户选择只保留表格底部原生横向滚动条（已加粗 12px、滑块最小 48px），横向滚动的唯一入口回到传统位置。

本次处理「大数据查询」结果区在列多（宽表）时的显示问题：页面底部**同时出现两条横向滚动条**，且长文本浮层会横穿整屏遮住结果行。

## 一、双层横向滚动条

### 现象

`SELECT *` 出十几列后：
1. 表格内部一条横向滚动条（正常，宽表必需）；
2. 窗口底部又冒出**第二条几乎占满整宽**的横向滚动条（多余），且它只能拖动十几像素——说明外层容器只溢出一点点。

### 根因

两个独立问题叠加：

**1）页面高度用固定值猜出来，外溢即产生外层滚动条**

`web/src/views/unidata/index.vue` 的页面根节点写死 `height: calc(100vh - 120px)`，而 `AppMain.vue` 的 `.app-main` 是 `overflow: auto`。`120px` 是按「顶栏 + 标签栏 + 内边距」估算的常量，实际值随标签栏开关、浏览器 UI、缩放变化；一旦真实可用高度与之不符，页面就比可用区高/宽一点，`.app-main` 立即出现整页滚动条。

**2）`height="100%"` 与 `flex: 1` 打架，表格高度算多**

`QueryResultTable.vue` 里 `el-table` 同时用了 `height="100%"` 和 `.result-table { flex: 1 }`。Element Plus 把 `height` 写成 `.el-table` 的行内样式 `height: 100%`，解析基准是**整个** `.query-result` 高度，没有扣掉上方 `.result-meta`（行数/耗时/操作按钮）那一行。于是表格实际高度 > 可用高度，多出的部分被卡片 `overflow: hidden` 裁掉——表格自带的横向滚动条正好卡在裁切边缘，视觉上就像"被挤出来第二条"。

### 修复

- 页面根节点不再写死高度：删掉 `calc(100vh - 120px)`，改为依赖 `.app-main`（grid `1fr` + `display: flex`）的 **`align-items: stretch`** 自动撑满（`.app-container` 自带 `flex: 1`），并补 `min-height: 0 / min-width: 0`；
- 横向溢出用 **`overflow-x: clip`** 裁掉（`clip` 不产生滚动容器，不会出现新的滚动条，也不会像 `hidden` 那样把纵向溢出一起吃掉）；
- `min-width: 0` 沿高度链下沉：`.main-layout`、`.sql-card :deep(.el-card__body)`、`.result-container` 全部补齐，任一级漏掉就会把内容顶出页面；
- 结果表新增 `.result-table-wrap`（`flex: 1; min-height: 0; overflow: hidden`），**表格高度改为脚本实测容器像素**（`ResizeObserver` + `clientHeight`），不再用 `height: 100%`。

## 二、宽表显示优化（列多时可读性）

- **列设置**：列数 > 12 时默认只展开**前 12 列**，行数统计旁显示「已折叠 N 列」；结果区右上角新增「列设置」Popover，可逐列勾选，含「全部」「前 12 列」快捷操作。**隐藏列只影响展示**，复制（TSV）与导出仍用完整列。切换新结果时按默认规则重置，避免沿用上一份结果的列选择。
- **顶部镜像横向滚动条**：表头之上常显一条横向滚动条，与表身双向联动（`scrollLeft` 同步 + `rAF` 锁避免回环），宽表不用滚到底部就能左右拖；仅在确实有横向溢出时显示。
- **滚动条加粗**：表格横向滚动条 12px、滑块最小长度 48px（与 `ticket/logPullRecord` 页写法对齐）。
- **列宽收敛**：原算法是 `列名字符数 × 12 + 50`（下限 110、上限 280），长列名一律吃满 280，12 列就 2000px+。改为分档：长文本列（`description/title/content/message/remark/...`）固定 220，短列（`id/status/type/code/time/...`）120，其余按列名长度夹在 130~180。用户手动拖动的列宽仍按列名记忆在 `localStorage`，优先级不变。
- **单元格浮层限宽**：`show-overflow-tooltip` 的浮层原本没有最大宽度，超长 `description` 会拉成一条横穿整屏的黑条并盖住结果行。通过 `el-table` 的 `tooltip-options` 注入 `popperClass: 'unidata-cell-tooltip'`，全局样式限制 `max-width: 420px` + `pre-wrap` + `break-all`。

## 影响范围

- 仅前端：`web/src/views/unidata/index.vue`（样式）、`web/src/views/unidata/components/QueryResultTable.vue`（结构 + 交互）；
- 接口、后端、数据口径均不变；
- 其他页面不受影响：`.list-page` 的 `calc(100vh - 120px)` 约定保持原样（见 `wiki/features/list-page-pagination-layout.md`）。

## 验证

- `cd web && npx vite build --logLevel info`：构建通过（exit 0），SFC 模板/脚本无编译错误；
- 代码走查：列数 > 12 默认折叠、`visibleNames` 在结果变化时重置、顶部滚动条双向同步有 `syncing` 锁、`ResizeObserver` 在组件卸载时 `disconnect`；
- 未执行：浏览器实操回归（本地无 headless 浏览器、页面需登录态与真实数据源），需在 UAT 页面按「执行 `SELECT *` 宽表 → 观察是否只剩一条横向滚动条 → 拖分隔条/全屏/缩放窗口 → 勾选列设置」的顺序回归。

## 用户说明

见 [大数据查询](../unidata_query.md)。