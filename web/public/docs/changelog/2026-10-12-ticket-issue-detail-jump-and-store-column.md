# 2026-10-12 问题详情快速跳转与所属门店展示说明

## 变更内容

### 1. 工单列表「问题标题」可点击打开问题详情

工单列表页的「问题标题」列，当工单已归因到问题实例（有 `issueId`）且当前账号具备 `ticket:issue:query` 权限时，问题标题渲染为链接，点击**在当前页面就地打开**问题实例详情抽屉（含绑定工单列表、绑定表单、补充关系）。

- 未归因的工单或无权限的账号保持纯文本展示，列结构不变。
- 实现位置：`web/src/views/ticket/index.vue` 问题标题列 + 共用抽屉组件 `TicketIssueDetailDrawer.vue`。
- 抽屉为弹层不走路由，关闭后回到列表原状态（筛选、分页、滚动位置不变）；抽屉内绑定/解绑工单后列表自动刷新。

### 2. 工单详情「问题实例操作」显示问题标题并可点击

工单详情弹窗（`TicketDetailWithList.vue`）「问题实例操作」行：

- 工单已归因时，在操作按钮上方显示**问题编号标签 + 问题标题链接**，点击就地打开问题实例详情抽屉（叠在详情弹窗之上）；无 `ticket:issue:query` 权限时仅显示标题文本。
- 同步把「展开更多信息」中的「所属问题」行改为同样的可点击链接，两处口径一致。
- 已归因时原有按钮（更换问题/解除归因）不变；未归因时仍显示新建/关联按钮，不显示标题链接。
- 抽屉内更换/解除归因后，详情弹窗的"所属问题/归因确认/归因类型"字段自动同步刷新（接已有的 `refreshDetailAndNotify` 链路）。

### 3. 抽屉组件化（TicketIssueDetailDrawer）

问题实例详情抽屉从问题实例管理页（`issue/index.vue`）抽出为公共组件 `web/src/views/ticket/components/TicketIssueDetailDrawer.vue`，供三处复用：

- **问题实例管理页**：原内联抽屉删除，改为引用组件；行为不变（行点击/详情按钮/URL 带 `issueId` 直达均打开抽屉）。
- **工单列表页**：问题标题点击就地打开。
- **工单详情弹窗**：标题链接点击就地打开（抽屉叠在弹窗之上）。

组件对外接口：`v-model`（打开状态）、`v-model:issue-id`（当前问题实例ID）、`open(issueId)` 方法、`@changed` 事件（归因/关系变更后通知父页面按需刷新）。

组件化时顺带修复的隐患：

- **绑定表单定位**：原用 `document.getElementById('bind-issue-ticket-form')` 全局查 id，同页面挂载多个实例时会 id 冲突；改为组件内 `ref` 定位。
- **工作流状态配置**：组件自治加载一次，页面侧不再重复加载。
- **关闭行为**：抽屉关闭后重置绑定/关系表单与候选数据，`detail` 保留避免关闭动画闪空；再次打开按新 issueId 重新拉取。
- `useTicketList.js` 中为第一版"新标签页跳转"临时加的 `buildIssueDetailUrl`/`openIssueDetailPage` 已删除（就地打开后无调用方）。
- **首次打开误告警修复（时序问题）**：父页面同步设置 v-model 后立即调 `open()`，组件内若读 `props.issueId` 会拿到旧值（刷新后首次为空值 → 误弹"问题实例ID无效"，随后 props 更新触发 watch 再加载，表现为"告警但数据正常"）。修复：`open()`/`loadDetail()` 改为显式传参加载，不依赖 props 时序；watch 兜底路径（URL 直达、仅改 v-model 的用法）用 `lastLoadedIssueId` 去重，同一次打开只发一次详情请求。

### 4. 问题实例详情绑定工单列表新增「所属门店」列

问题实例详情抽屉的绑定工单表格新增「所属门店」列，显示口径：门店名称优先，无名称显示门店编号（org_no 空间），都没有显示 `-`。

后端配套（`server/modules/ticket/service/core/ticket_service.py`）：

- 新增 `_extract_ticket_store_info`：从工单 `extra_data` 提取门店展示字段，优先 `external_sync.source.storeName/storeId`（外部同步快照），兜底 `log_pull_hints.storeName/storeId`（日志拉取提示，兼容蛇形键名）。
- `_decorate_ticket_item` 挂载 `storeName`/`storeId` 到行数据顶层，工单列表、工单详情、问题实例绑定工单列表三处复用同一装饰函数，自动获得该字段。
- 明确不输出 `sourceStoreCode`（SAP/store_code 空间），避免与 org_no 编号空间混淆误导用户。

**覆盖范围限制**：门店数据只存在于经过外部同步或配置过日志拉取提示的工单上，手工创建、未同步的历史工单显示 `-`，不会回溯补齐。

### 4. 前端 ID 精度防护（问题实例页）

问题实例页（`issue/index.vue`）多处原先用 `Number()` 转换工单/问题实例 ID，雪花 ID 超出 JavaScript 安全整数范围（2^53-1）时会精度失真导致跳转错ID、解绑错工单等问题。本次统一改为字符串校验（`/^\d+$/`），不做数值转换，直接以字符串拼 URL / 提交 JSON，由后端 Pydantic 负责解析：

- `openIssueDetail`（详情抽屉入口）；
- `route.query.issueId` 的 watch（详情直开）；
- `detailTicketOptions`（补充关系源/目标工单选项）；
- `handleAddRelation`（新增补充关系）；
- `handleUnbindTicket`（解绑工单）。

工单列表/详情新增的跳转函数同样按字符串处理 ID。

## 涉及文件

- `server/modules/ticket/service/core/ticket_service.py`：`_extract_ticket_store_info` + `_decorate_ticket_item` 挂载门店字段
- `server/tests/test_ticket_store_display_fields.py`：新增 6 个单测（来源优先级、store_code 排除、边界、装饰函数输出）
- `web/src/views/ticket/components/TicketIssueDetailDrawer.vue`：新增公共抽屉组件（问题详情 + 绑定工单列表含门店列 + 绑定表单 + 补充关系）
- `web/src/views/ticket/index.vue`：问题标题列链接化 + 权限判断 + 挂载抽屉组件
- `web/src/views/ticket/hooks/useTicketList.js`：ID 字符串化辅助（第一版跳转函数已删除）
- `web/src/views/ticket/components/TicketDetailWithList.vue`：问题实例操作/所属问题标题链接 + 挂载抽屉组件 + changed 刷新
- `web/src/views/ticket/issue/index.vue`：内联抽屉删除改为组件引用 + ID 字符串化
- `web/public/docs/ticket/ticket-issue.md`：新增用户说明

## 验证情况

- 后端：`ruff check` 通过；`pytest tests/test_ticket_store_display_fields.py` 6 个用例全部通过。
- 前端：`npm run build:prod` 构建通过（含抽屉组件化改造）。
- 浏览器实测：待验证（三处入口就地开抽屉、关闭后状态保持、权限降级显示、门店列数据）。
