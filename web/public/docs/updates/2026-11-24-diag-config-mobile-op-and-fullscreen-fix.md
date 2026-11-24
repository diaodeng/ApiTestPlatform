# AI诊断配置操作列移动端收纳 + 知识正文全屏修复

- 「资源配置与排查知识」列表操作列响应式收纳：PC 端「详情 / 编辑 / 删除」按钮平铺显示（列宽 180）并对 `.cell` 加 `white-space: nowrap`，不再折行挤压；移动端（`appStore.device === 'mobile'`）整列收纳为「更多」三点按钮（MoreFilled 图标，列宽 70），点击展开下拉菜单（详情 / 编辑 / 删除），菜单项口径与桌面端一致（详情仅资源条目显示），命令统一走 `handleEntryCommand` 分发到原有处理函数。与 AI 执行审计页 613e447b 同款交互。
- 修复排查知识正文编辑器「全屏」未真正全屏的问题：弹窗内页面级规则 `.diag-knowledge-dialog .knowledge-body .md-editor { height: min(56vh, 650px) }` 特异性高于组件内 `.md-editor.fullscreen`，导致全屏后编辑器虽 `position: fixed` 铺到视口，显示高度仍被压在约 650px，视口下半部分透明。已在 `MarkdownEditor.vue` 组件的全屏样式中对 `width/height/max-height/min-height` 加 `!important`（`100dvh` 优先、`100vh` 兜底），所有使用该组件的场景（含弹窗内定高）全屏均真正覆盖视口。
- 追加修复（同日）：操作列 `white-space: nowrap` 首次提交后 PC 端仍换行——`.op-column :deep(.cell)` 编译为 `.op-column[data-v-x] .cell`，而 `td` 由 ElTable 内部渲染、不带本组件 `data-v`，选择器从未命中（审计页同款写法是 160px 恰好装得下才未暴露）。改为 `.app-container :deep(.op-column .cell)` 从根节点向下 `:deep`；同时详情按钮补 View 图标、PC 列宽 180→200 防三个图标按钮溢出裁切；审计页同款失效选择器一并修正。
- 纯前端改动，无后端变更；列表数据接口、权限、编辑保存口径均不变。
- ⚠️部署：Web 重建 dist（`npm run build:prod`）后生效，无需重启服务端。
- 用户说明：[AI诊断配置](../ticket_ai_diag_config.md)。
