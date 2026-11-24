# AI 执行审计调用统计弹窗化 + 操作列移动端收纳

- AI 执行审计页（`/system/aitaskexecution`）的「调用统计」由列表上方折叠区块改为**弹窗**：工具栏新增「调用统计」按钮（DataLine 图标，info plain 样式），点击弹出双标签页统计弹窗（按 MCP 工具 / 按模型），弹窗头部汇总展示工具调用总次数与 LLM 请求总轮次；懒加载口径不变——首次打开才并行请求 `tool-call-stats` 与 `model-turn-stats`，之后复用缓存不再重复请求。
- 弹窗宽度按设备自适应：PC 下 95% 屏宽；移动端（`appStore.device === 'mobile'`，跟随布局响应式断点）下 100% 占满整屏，并通过 `:global` 样式去掉默认外边距与圆角（弹窗 `append-to-body` 后根节点脱离组件 DOM 树，scoped 选择器命中不了 `.el-dialog` 根元素，必须用 `:global`）。
- 操作列响应式收纳：PC 端「详情 / 调用链」按钮平铺显示、列宽放宽到 160 并对 `.cell` 加 `white-space: nowrap`，不再折行挤压；操作列同时 `fixed="right"` 固定在表格右侧，横向滚动时保持可见；移动端整列收纳为一个「更多」三点按钮（MoreFilled 图标），点击展开下拉菜单（详情 / 调用链），菜单项沿用原有 `v-hasPermi` 与仅「工单AI分析」类型显示「调用链」的口径，命令统一走 `handleRowCommand` 分发到原有处理函数。
- 纯前端改动，无后端变更；数据接口、权限、统计口径均不变。
- ⚠️部署：Web 重建 dist（`npm run build:prod`）后生效，无需重启服务端。
- 用户说明：[MCP 工具调用审计](../ticket_ai_mcp_call_audit.md)。
