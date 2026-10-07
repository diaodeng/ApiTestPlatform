# 2026-10-08 App 工单列表多维搜索与详情页全部字段查看

## 背景

- App 工单列表此前只有关键字 + 状态/日志AI 进度多选 + 排序，无法按外部工单号、人员、模块Code、优先级、项目、时间范围筛选；
- 「外部工单号」的本质是工单编号 `ticket_no`（外部同步工单直接用外部系统编号作 `ticket_no`，ticket 表无独立的 external_ticket_no 列），后端 `TicketQueryModel.ticketNo` 早已支持模糊查询，App 只是没暴露；且后端 `keyword` 原来只匹配标题/描述/根因/方案，**不匹配工单编号**，列表页 placeholder「搜索工单编号/标题/描述」与实际行为不符；
- 用户要的搜索维度后端 `GET /ticket/list` 全部已支持（projectIds/moduleCodes/internalPriorities/currentAssigneeId(s)/submitBeginTime/submitEndTime 等，web 端已在用），本次为 App 补齐入口 + 少量后端补强；
- 搜索项变多后，顶部固定换行会挤占列表空间，采用「搜索框 + 横向滚动筛选条 + 更多筛选抽屉」三段式（行数固定，高频一触直达，低频收进抽屉）；
- 详情页字段常显已合适，但想看其余字段（分类、版本、审计字段等）看不到，加「查看全部字段」弹层。

## 变更内容

### 后端（server/modules/ticket/）

- **keyword 纳入工单编号**：`dao/ticket_dao.py` 异步 `get_ticket_list` 与同步 `get_ticket_list_sync` 的 keyword `or_` 链首位追加 `Ticket.ticket_no.like`（web/app 同接口同步受益）。性能评估：原 4 个 `LIKE '%kw%'` OR 条件本身无法走索引、已按行扫描，追加 1 个短文本列 OR 为每行多评估一次，边际成本可忽略；列表分页 + 默认 `submit_time` 索引排序兜底不变。
- **新增 `reporter_name` 模糊查询**：`entity/vo/ticket_vo.py` `TicketQueryModel` 增加 `reporter_name`（提单人此前只有 `reporter_id` 精确查询，无姓名模糊兜底；与 current_assignee_name/internal_owner_name 对齐），DAO 异步/同步两处补 `Ticket.reporter_name.like` 条件。
- **summary 补齐字段**：`entity/vo/ticket_read_vo.py` `TicketSummaryModel` 新增 `categoryId`（str，ID 字符串化）、`categoryName`、`tags`（dict|list|None）、`firstResponseAt`、`totalProcessSeconds`（int）、`createBy/createTime/updateBy/updateTime`；`service/core/ticket_read_service.py` 异步/同步 `get_summary` 的 ID 字符串化列表补 `categoryId`（int 不经字符串化直接校验 str 会 ValidationError，与 edit-detail 既有口径一致）。**顺带修复 web 端潜在 bug**：`TicketDetailWithList.vue` 读取 `detail.totalProcessSeconds`，此前 summary 不返回该字段恒为 undefined。
- 选项接口零改动复用：人员 `GET /ticket/users/options`（注意权限 `ticket:ticket:assign|ticket:workflow:edit`）、项目 `GET /ticket/projects/options`、模块 `GET /ticket/modules/options`。

### App 端

- **`app/src/api/ticket.js`**：新增 `listTicketUserOptions/listTicketProjectOptions/listTicketModuleOptions` 封装；`listTicket` 注释补全常用查询参数。
- **新增 `app/src/components/ticket-filter-drawer/ticket-filter-drawer.vue`**（easycom 自动注册）：
  - 「更多筛选」半屏抽屉：外部工单号输入、项目/模块Code 多选 chips、当前处理人/提单人/内部负责人三个 searchable-select；
  - 人员语义（用户确认口径）：选项命中按 **ID 精确**（currentAssigneeId/reporterId/internalOwnerId），搜不到时手输姓名按**姓名模糊**（currentAssigneeName/reporterName/internalOwnerName），由 `resolvePerson` 在提交时判定；
  - 选项首次打开加载一次，任一失败只 `console.warn` 记录并降级（人员降级手输姓名模糊、项目/模块显示失败提示），不阻断使用；
  - 载荷与 `initial` prop 回填同构，点「查询」才 emit apply，「重置」清空并立即提交。
- **`app/src/pages/ticket/list.vue` 改造**：
  - 筛选条改为 `scroll-view scroll-x` 横向滚动（状态/日志AI/优先级/时间/排序 chips）+ 行尾固定「筛选」入口（显示抽屉内已生效条件数角标），筛选项增多不换行；
  - 新增内部优先级多选弹层（复用 `PRIORITY_OPTIONS` 常量）、提交时间范围弹层（快捷区间 今天/近7天/近30天/本月 + 自定义起止日期 picker，begin 补 `00:00:00`、end 补 `23:59:59` 传 `submitBeginTime/submitEndTime`）；
  - `fetchList` 查询组装扩展：ticketNo/internalPriorities/projectIds/moduleCodes/currentAssigneeId|Name/reporterId|Name/internalOwnerId|Name/submitBeginTime/submitEndTime；
  - 头部功能注释与 placeholder 口径更新（keyword 现已包含工单编号）。
- **新增 `app/src/components/ticket-field-viewer/ticket-field-viewer.vue`**（easycom 自动注册）：
  - 详情页「查看全部字段」半屏弹层，数据直接复用页面已持有的 summary 对象，**零额外请求**；
  - 按基础信息/相关人员/时间信息/处理结论/根因与方案五组渲染；空值默认隐藏可切换；长文本（根因/方案）3 行截断点按展开；外部链接行点击跳转（复用 utils/ticket-link）；全字段值支持长按复制。
- **`app/src/pages/ticket/detail.vue`**：基本信息卡底部加「查看全部字段」入口按钮，挂载 ticket-field-viewer（传 ticket 与 workflowStatusOptions）。

## 变更文件

- 后端：`server/modules/ticket/dao/ticket_dao.py`、`server/modules/ticket/entity/vo/ticket_vo.py`、`server/modules/ticket/entity/vo/ticket_read_vo.py`、`server/modules/ticket/service/core/ticket_read_service.py`
- App：`app/src/api/ticket.js`、`app/src/pages/ticket/list.vue`、`app/src/pages/ticket/detail.vue`、新增 `app/src/components/ticket-filter-drawer/ticket-filter-drawer.vue`、新增 `app/src/components/ticket-field-viewer/ticket-field-viewer.vue`
- 文档：`web/public/docs/mobile_app.md`、`web/public/docs/updates/2026-10-08-app-ticket-search-and-field-view.md`、`wiki/concepts/mobile-app-architecture.md`、`wiki/entities/services/ticket-domain.md`、`wiki/log.md`

## 验证

- 后端：改动 4 文件 `ruff check` 通过（modules/ticket 存量 36 个告警均在未改动的 stats/sync 文件）；`TicketSummaryModel` 导入与 model_validate 校验通过（categoryId 字符串化后校验 OK、camelCase 序列化 OK、tags/totalProcessSeconds/createTime 形态正确）。
- App：`npm run build:h5` 构建通过（覆盖 list.vue、detail.vue、两个新组件与 api/constants 引用链）。
- 未执行：真机/H5 人工回归（需登录环境）；后端列表接口带新参数的实际查询回归（依赖数据库环境）。

## 风险与注意

- 人员选项接口权限未放宽（保持 `ticket:ticket:assign|ticket:workflow:edit`）：无权限账号在 App 走姓名模糊降级，如需 ID 精确筛选普及，可后续把权限放宽到 `ticket:ticket:query`（后端一行改动，本次未动）。
- keyword 行为变化对 web 端同样生效：关键字现在也能命中工单编号（含外部工单号），属预期增强；自然语言搜索接口（`/ticket/search/natural-language`）不受影响。
- `GET /ticket/list` 与 summary 响应均为向后兼容扩展（新增可选参数/字段），旧版 App/web 不受影响。

## 修复记录（同日）

**「查看全部字段」弹层无法向上滑动、手势穿透滚动下方详情页**：

- 根因一（核心）：`.tfv-scroll`（scroll-view）用裸 `flex: 1` 撑高，flex 子项默认 `min-height: auto` 会被内容顶开，scroll-view 自身不产生内部滚动，滑动落到页面级滚动。修复：`flex: 1; height: 0;` 强制定高（详情页内工作正常的 `ai-detail-scroll` 用 `max-height` 定高模式，同原理）。
- 根因二：详情页是页面级原生滚动（列表页为 100vh + 内部 scroll-view，故列表弹层从未暴露此问题），遮罩空白区滑动直接滚动下方页面。修复：遮罩加 `@touchmove.stop.prevent` 拦截，内容区加 `@touchmove.stop` 隔离（不影响内部 scroll-view 滚动）。
- ~~兜底：详情页模板首节点加 `<page-meta :page-style="fieldViewerVisible ? 'overflow:hidden;' : ''" />` 锁页面滚动~~ **已回退**：真机验证发现 page-meta 关闭弹层后样式不还原（page-style 置空串不清除已应用样式），导致详情页永久无法滚动。链式穿透改由弹层内部滚动器自行阻断：`.tfv-scroll :deep(.uni-scroll-view) { overscroll-behavior: contain; }`——只作用于弹层滚动器、不触碰页面样式，无「关不掉」类回归风险。
- 验证：`npm run build:h5` 重新构建通过，`uni-page-meta` 已从详情页包移除，定高与 overscroll-behavior 两条 CSS 规则确认编译正确；弹层可正常滚动（用户已确认），关闭弹层后详情页滚动恢复待用户复测。

## 同类修复（定时任务详情弹层，2026-10-08 晚）

用户复测后反馈：定时任务管理页的任务详情弹层存在同类问题——弹层内滑动实际滚动下方任务列表。

- 根因：任务详情弹层沿用 `picker-body`（`max-height: 75vh; overflow-y: auto` 的普通 view），内容超长时普通 view 的内部滚动不可靠，手势落到页面级滚动（该页为页面级原生滚动）；其余短内容弹层则因无内部滚动，滑动直接带动页面。
- 修复（`app/src/pages/job/list.vue`，与工单「全部字段」弹层同模式）：
  - 任务详情弹层：body 加 `detail-body`（固定 80vh + 纵向 flex），键值对列表包进 `<scroll-view scroll-y>`，`.detail-scroll { flex: 1; height: 0; }` 定高 + `:deep(.uni-scroll-view) { overscroll-behavior: contain; }` 阻断链式穿透；
  - 全部 4 个弹层（启用状态/调度类型/运行中/任务详情）：遮罩加 `@touchmove.stop.prevent`、内容区加 `@touchmove.stop`，滑动不再带动下方页面。
- 验证：`build:h5` 通过；产物抽查确认 `.detail-scroll` 两条 CSS 规则与 8 个 `onTouchmove` 处理器（4 遮罩 + 4 内容区）均编译到位；真机手感待用户复测。
- 备注：工单详情页 AI 任务详情弹层的三个大文本区块已用 `max-height` 定高滚动区（该场景可用），其弹层 body 本身若内容超长仍可能有轻微链式穿透，暂未接到反馈、未改动；如复测遇到可按同模式处理。
