# 2026-10-12 问题详情快速跳转与所属门店展示说明

## 变更内容

### 1. 工单列表「问题标题」可点击打开问题详情

工单列表页的「问题标题」列，当工单已归因到问题实例（有 `issueId`）且当前账号具备 `ticket:issue:query` 权限时，问题标题渲染为链接，点击在**新标签页**打开问题实例管理页并自动弹出该问题的详情抽屉（含绑定工单列表、绑定表单、补充关系）。

- 未归因的工单或无权限的账号保持纯文本展示，列结构不变。
- 实现位置：`web/src/views/ticket/index.vue` 问题标题列 + `hooks/useTicketList.js` 新增 `buildIssueDetailUrl` / `openIssueDetailPage`。
- 跳转通过 `route.query.issueId` 传递，问题实例页已有对该参数的 watch（`issue/index.vue`），本次将其从 `Number()` 转换改为字符串校验（见第 4 点）。

### 2. 工单详情「问题实例操作」显示问题标题并可点击

工单详情弹窗（`TicketDetailWithList.vue`）「问题实例操作」行：

- 工单已归因时，在操作按钮上方显示**问题编号标签 + 问题标题链接**，点击在新标签页打开问题实例详情；无 `ticket:issue:query` 权限时仅显示标题文本。
- 同步把「展开更多信息」中的「所属问题」行改为同样的可点击链接，两处口径一致。
- 已归因时原有按钮（更换问题/解除归因）不变；未归因时仍显示新建/关联按钮，不显示标题链接。

### 3. 问题实例详情绑定工单列表新增「所属门店」列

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
- `web/src/views/ticket/index.vue`：问题标题列链接化 + 权限判断
- `web/src/views/ticket/hooks/useTicketList.js`：`buildIssueDetailUrl` / `openIssueDetailPage`
- `web/src/views/ticket/components/TicketDetailWithList.vue`：问题实例操作/所属问题标题链接
- `web/src/views/ticket/issue/index.vue`：绑定工单列表门店列 + ID 字符串化
- `web/public/docs/ticket/ticket-issue.md`：新增用户说明

## 验证情况

- 后端：`ruff check` 通过；`pytest tests/test_ticket_store_display_fields.py` 6 个用例全部通过。
- 前端：`npm run build:prod` 构建通过。
- 浏览器实测：待验证（跳转链路、权限降级显示、门店列数据）。
