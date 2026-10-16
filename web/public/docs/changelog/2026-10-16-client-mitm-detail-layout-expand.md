# 2026-10-16 抓包页详情区布局优化：Body 放大、分栏拖拽、卡片折叠、断点行内放行

## 变更主题

针对"抓包页响应 Body 显示区域太小、查看结果费劲"的问题，对流量详情区做四项布局优化：Body 放大弹窗、左右分栏拖拽、信息/Headers 卡片默认收起、Body 卡占满详情区；另将断点放行入口前移到列表行内。

## 变更内容

- **Body 放大弹窗**：请求/响应 Body 卡片标题行新增「放大」按钮，点击弹出近全屏窗口（94vw × 92vh）查看完整内容；弹窗内支持「JSON / 文本」切换（与主界面共用格式记忆，双向同步）与「复制」。
- **左右分栏拖拽**：流量列表与详情列之间新增竖向拖拽分割条，按住拖动调整两列宽度（详情列最小 260px），宽度持久化 localStorage；双击恢复默认弹性比例；「隐藏详情」时分割条随详情列一并隐藏。
- **卡片折叠**：请求/响应 tab 的信息卡、Form Data、Cookies、Headers 卡默认收起，点击标题行展开/收起（▸/▾ 指示）；折叠状态记忆在 session（跨流量、跨重绘保持），Body 卡默认展开。信息/Headers 收起后 Body 自然占据详情区主要空间。
- **Body 卡占满**：Body 卡（`.body-card`）纵向 flex 拉伸占满详情区剩余高度，内部 `pre` 放开原 300px 限高，在卡片内滚动查看。
- **断点行内放行**：流量列表「断点」列在流量暂停时直接显示「放行」按钮（原「已暂停」徽章位置），点击即按该流量自带阶段（`breakpoint_stage`）原样放行，不需要先选中该行再点详情区顶部按钮；点击不改变当前选中行；编辑放行仍在详情区「编辑并放行」。
- **列表滚动位置保持**：新流量进入触发列表整表重建时，先记录滚动容器 scrollTop、重建后立即还原，修复高频流量下视口被钳回顶部、正在查看的断点行被顶出屏幕的问题（配合行内放行按钮，不再需要"滚一下点一下"）。
- 公共组件：`core.js` 的 `openModal` 新增可选 `modalClass` 参数，支持自定义弹窗样式类（本页 fullscreen 弹窗使用，不影响既有调用方）。

## 涉及文件

- `client_new/ui_web/static/js/pages/mitm.js`：分割条与拖拽逻辑、textCard/metaCard 折叠与放大参数、renderDetail 卡片参数接入、openTextZoomModal、passFlow 支持指定流量与行内放行。
- `client_new/ui_web/static/js/core.js`：openModal 增加 modalClass。
- `client_new/ui_web/static/css/app.css`：split-grip、detail-card 折叠/弹性样式、fullscreen 弹窗样式。
- `client_new/tests/stub_mitm_detail_scroll.mjs`：新增场景 4-7（折叠默认收起/展开/记忆、放大弹窗、分割条存在、行内放行）；补齐 FakeNode `prepend`/`querySelector`/`stopPropagation` 能力（10-14 断点外移后 stub 缺失，此前该文件实际已无法运行）。
- `web/public/docs/client/mitm-proxy.md`：流量列表/流量详情章节同步更新。

## 验证

- `node --check` 两份 JS 语法检查通过；
- `node tests/stub_mitm_detail_scroll.mjs` 全部 6 个场景通过（含原有滚动保持回归）；
- 未做真实客户端 GUI 实测（需运行 `client_new` 桌面端），剩余风险：拖拽手柄在 pywebview WebView2 中的实际手感、折叠动画无（直接显隐）、放大弹窗在小屏窗口下的表现需实际确认。
