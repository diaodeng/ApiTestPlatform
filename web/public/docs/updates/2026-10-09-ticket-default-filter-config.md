# 2026-10-09 工单列表默认筛选配置（web/App 共用，按用户隔离）

## 功能说明

工单列表新增「默认筛选」配置：用户把当前筛选条件保存为个人默认项，之后**打开工单列表时自动按该配置设置好筛选项，再拉取列表数据**。

- **配置入口**：
  - **web 端**：工单列表工具栏「存为默认筛选」按钮（列设置旁），点击后 ElMessageBox 二次确认；
  - **App 端**：工单列表筛选条行尾「存默认」chip，点击后 uni.showModal 二次确认。
- **按用户隔离**：配置存储在 `sys_user_config` 表（user_id + config_type + config_key 唯一），每个登录账号独立一份。
- **两端共用**：web 与 App 使用同一接口（`/system/user-config/current`）与同一配置键（`ticket` / `ticket_list_filters`），任一端保存后另一端打开工单列表同样生效。
- **保存范围**：状态 statuses、日志/AI 进度 processStatuses、内部优先级 internalPriorities、外部工单号 ticketNo、项目 projectIds、模块Code moduleCodes、人员三类（web 为 currentAssigneeIds/firstLineAssigneeIds/internalOwnerIds 多选 ID；App 为 assignee/reporter/internalOwner 对象——ID 精确或姓名模糊）、处理结论（web）、提交时间范围 submitTimeRange、（web 另含处理时间/其余多选分类字段）；排序 sortField/sortOrder 也保存。
- **不保存**：关键字 keyword、自然语言搜索词、分页位置（pageNum/pageSize）。
- **加载时机**：
  - web：`loadWorkflowConfig()` 完成后先 `loadTicketFilterConfig()` 再 `getList()`；
  - App：首次 onShow 且列表未加载时，先 `loadTicketFilterConfig()` 再 `fetchList({reset})`（仅加载一次）。
- **恢复内置默认**：清空全部筛选条件后重新点「存默认」保存一次即可（覆盖语义）。
- **兼容回退**：配置不存在/接口失败/字段校验失败时保持内置默认（全部为空），不阻塞列表加载；web 端配置含"更多筛选区"字段时自动展开该区域以便用户看到已生效条件。

## 实现说明

- **无后端改动**：完全复用既有 `sys_user_config` 链路（`/system/user-config/current` GET/PUT，`UserConfigService` 覆盖保存）。web 工单列表"显示列配置"（`ticket_list_columns`）已在用同一机制，本次仅新增一个 config_key。
- **web**：`useTicketList.js` 新增 `loadTicketFilterConfig/saveTicketFilterConfig`（白名单字段收集/应用，数组字段强制回填数组类型）；`index.vue` 加「存为默认筛选」按钮（带 tooltip 说明）与 `handleSaveDefaultFilters`（ElMessageBox.confirm 二次确认）。
- **App**：新增 `app/src/api/userConfig.js`（getCurrentUserConfig/saveCurrentUserConfig 封装，put 方法 request.js 已有）；`pages/ticket/list.vue` 新增「存默认」chip、collect/apply/load/save 四个函数（与 web schema 互认：filters 对象 + submitTimeRange 二元组）。
- **App 人员字段兼容说明**：web 存的是 ID 数组，App 存的是 {value,text} 对象；App 应用配置时按对象解析（value→ID 精确，text→姓名模糊），web 保存的纯 ID 数组在 App 侧人员类字段不会自动回显（App 人员筛选依赖选项接口回显），仅 statuses/processStatuses/internalPriorities/ticketNo/projectIds/moduleCodes/时间范围做双向同步，人员条件以保存端为准。文档已注明。

## 涉及文件

- `web/src/views/ticket/hooks/useTicketList.js`（+loadTicketFilterConfig/saveTicketFilterConfig/字段白名单）
- `web/src/views/ticket/index.vue`（存为默认筛选按钮 + 二次确认 + 初始化先应用配置再查询）
- `app/src/api/userConfig.js`（新增）
- `app/src/pages/ticket/list.vue`（存默认入口 + 加载应用/保存 + onShow 初始化改造）
- `app/src/components/ticket-filter-drawer/ticket-filter-drawer.vue`（同日五轮：新增排序设置区与「存默认」按钮）
- `web/public/docs/mobile_app.md`（App 使用说明补「存默认」）

## 同日五轮：App 筛选条瘦身（排序/存默认挪入抽屉）

用户反馈筛选条一行放不下（状态/日志AI/优先级/时间/排序/筛选/存默认 7 个 chip）：

- **排序设置挪入「更多筛选」抽屉**：字段点选 + 方向点选，点「查询」才生效（与抽屉其他条件一致）；偏离默认时「筛选」入口高亮；抽屉右上角可一键恢复默认排序。筛选条只剩 状态/日志AI/优先级/时间/筛选 5 个 chip。
- **「存默认」挪到抽屉底部**：与「重置」「查询」并列；点击时先应用抽屉草稿（含排序）再走二次确认保存，保证保存内容与用户在抽屉里看到的完全一致。
- **默认配置含排序**：collectFilterConfigValue 增加 sortField/sortOrder（与 web 同名键，两端互通），applyFilterConfigValue 回填排序。
- 技术细节：原独立排序弹层删除（sortPickerVisible/draftSort 草稿态清理）；抽屉组件新增 `sortFieldOptions` prop（选项口径仍由页面持有）、`save-default` 事件、apply 载荷带 sortField/sortOrder。

## 同日补充：web 端默认 moduleCodes 回填失效修复

用户反馈：web 端设置了含模块（moduleCodes）的默认筛选后刷新页面，接口能取到配置与列表数据，但页面筛选条件没有回填，导致筛选不生效（App 端正常）。

- **根因**：`web/src/views/ticket/index.vue` 存在「项目→模块」联动 `watch(projectIds, deep)`，回填配置中的 projectIds 时被触发，无条件执行 `moduleIds = []; moduleCodes = []`，把刚回填的模块条件清空；App 端无该联动 watch 所以不受影响。
- **修复**：hook（useTicketList.js）新增 `suppressProjectLinkage` 抑制标记（`ref(false)`，保证页面解构后仍响应式读到最新值），`loadTicketFilterConfig` 应用配置期间置 true，页面 watch 据此跳过「清空模块条件」，模块选项仍按新项目范围重载；`finally` 中等 `nextTick`（联动 watch flush 完成后）再恢复 false。
- 首版该标记误用普通 `let` 布尔，页面解构拿到的是值快照，`.value` 恒为 undefined、抑制不生效，已改为 `ref` 根治。

## 验证结果

- web `npm run build:prod` 构建通过（首版 ✓ built in 46s；ref 修复后 ✓ built in 50s）；
- app `npm run build:h5` 构建通过；
- 后端零改动（接口与存储均为既有能力）；
- 未做双端真机/浏览器联调实测：建议实际验证一轮「web 保存 → App 打开生效」「App 保存 → web 打开生效」闭环。

## 剩余风险

- App 人员类筛选与 web 的保存格式不完全互通（见上），其余字段双向一致；
- 配置加载在列表请求前串行（App 首屏多一次配置请求，接口轻量实测毫秒级，web 端与既有列配置加载并行不阻塞）；
- 若后续工单新增筛选项，需同步维护两端字段白名单（web `FILTER_CONFIG_FIELDS` / App `collectFilterConfigValue`）。
