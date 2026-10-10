# 2026-10-07 App 定时任务管理菜单与工单同步手动操作菜单

## 背景

- App（uni-app 移动端）此前只覆盖工单查看与处理，值班场景下无法在手机上查看/启停定时任务，也用不了网页端「工单同步配置-操作」页签里的手动操作（催办、汇总统计、发群消息、补跑自动化、自动分类等）；
- 这两类能力后端接口均已存在（`/monitor/job/*`、`/ticket/sync/*`），App 端纯前端接入即可，后端零改动。

## 变更内容

### 功能一：定时任务管理（新增独立菜单）

- **新增 `app/src/api/job.js`**：封装 `/monitor/job/list|{id}|changeStatus|run|running|running/cancel|running/terminate` 与 `/monitor/jobLog/list`，camelCase 参数与后端 `JobModel/JobPageQueryModel`（alias to_camel）对齐；
- **新增 `app/src/pages/job/list.vue`**（任务列表页，页面级滚动 + 原生下拉刷新/触底翻页）：
  - 任务名/注册键搜索，启用状态与调度类型筛选（草稿态与生效态分离，确定才应用）；
  - 任务卡片：名称、注册键、调度描述（cron/间隔/一次性三形态，constants 提供 `getJobScheduleDesc`）、最近状态彩色标签、最近执行时间与耗时、最近消息；
  - 卡片操作：执行一次（二次确认）、停用/启用（二次确认，停用中断定时调度）、执行日志跳转、详情弹层（互斥锁 TTL/任务参数 args/kwargs/累计执行等）；
  - 运行中任务弹层：实时快照（runtimeState/worker/startedAt/eta），待执行可「取消」、运行中可「终止」（均二次确认）；
  - 范围裁剪：刻意不做任务新增/编辑/删除与日志删除/清空/导出（移动端低风险边界，留在 web 端）；
- **新增 `app/src/pages/job/log.vue`**（执行日志页）：状态（success/failed/running/skipped）与触发方式（scheduler/manual/once）筛选、任务名搜索，支持从列表页携带 taskId/taskName 进入；行点击展开完整详情（耗时/Celery ID/追踪 ID/任务参数/消息/异常堆栈，可复制）；只读，不做删除/清空/导出；
- **constants 扩展**（`app/src/constants/index.js`）：`JOB_STATUS_OPTIONS`、`JOB_TRIGGER_TYPE_OPTIONS`、`JOB_SCHEDULE_TYPE_OPTIONS` 及对应 label/colorType 工具、`getJobScheduleDesc` 调度描述生成、路由常量 `ROUTE_JOB_LIST`/`ROUTE_JOB_LOG`/`ROUTE_SYNCOPS`。

### 功能二：工单同步手动操作（新增独立菜单）

- **新增 `app/src/api/syncOps.js`**：封装催办预览/执行（`/ticket/sync/notify/person/preview|run`）、汇总统计（`/ticket/sync/notify/summary/run`）、自定义统计（`/ticket/sync/custom-statistics/run`）、同步配置读取（`GET /ticket/sync/automation`，供统计方案下拉）、手动发群消息（`/ticket/sync/notify/group/send-by-ticket`）、补跑自动化（`/ticket/sync/automation/manual-run`）、自动分类统计/重归类（`/ticket/sync/auto-category/stats|reclassify`）、AI 提示词选项（`/system/aiprompt/options`）；
- **新增 `app/src/pages/syncops/index.vue`**（同步操作主页）：6 张可折叠操作卡片，v-show 保持挂载（收起不丢表单与结果），通过 `active` 属性通知面板首次展开时才拉取数据源；
- **新增 6 个面板组件**（`app/src/components/syncops/`，自定义 easycom 规则 `^sync-(.*)` 自动注册）：
  - `sync-person-reminder.vue`：按人催办预览（people→rows 可展开明细）+ 执行；全空参数弹窗确认为全量催办；`skipped/skipReason` 展示跳过原因；
  - `sync-summary-report.vue`：汇总统计通知手动执行（时间范围可选、格式与先后校验）；
  - `sync-custom-statistics.vue`：统计方案多选（首次展开读同步配置 `customStatisticsProfiles`，未启用方案禁选；配置读取失败降级为「全部启用方案」直执）；时间范围成对校验；send 开关控制是否推送；结果按方案卡片渲染（总数/未匹配/分组 chips/Top 工单）；
  - `sync-group-push.vue`：手动发群消息（工单号必填、forcePush 开关二次确认、alreadySent 去重提示）；
  - `sync-manual-automation.vue`：补跑自动化（bitable=查多维表格重放 / database=本地快照重放后处理，执行前确认）；
  - `sync-auto-category.vue`：未归类统计（进卡自动加载+可刷新）、策略三选（ai/regex/external_mapping）、AI 提示词 picker（首次展开加载，留空走系统配置）、正则规则 JSON 粘贴、仅未归类/扫描全部/强制重归类开关（全量+强制组合二次确认）、指定工单号文本解析（逗号/空格/分号/换行去重）、执行后自动刷新统计；
- **通用交互约定**：执行类全部二次确认（全量催办、强制推送、全量强制重归类、终止运行中任务）；`skipped` 响应统一展示跳过原因；请求错误由 `utils/request.js` 统一 toast。

### 前端权限显隐（配套）

- **新增 `app/src/utils/permission.js`**：`hasPermi(perm)` 读取登录快照中的 permissions 数组判断（含 `*:*:*` 通配）；快照无 permissions 字段（旧版本登录）时视为权限未知返回 true，由后端 403 兜底；
- **登录快照补齐**（`app/src/pages/login/login.vue`、`verify-2fa.vue`）：`permissions` 是 `/getInfo` 顶层字段（不在 user 内），登录成功/二次验证成功时并入 userInfo 快照并同步到服务列表条目，供菜单/按钮级显隐使用；
- **菜单按权限过滤**（`app/src/pages/ticket/list.vue`）：`headerMenuItems` 改为 onShow 时按权限重建——「定时任务」需要 `monitor:job:list`，「同步操作」需要 `ticket:sync:config:list`，权限未知时全部展示。

### 页面注册与构建

- `app/src/pages.json`：注册 `pages/job/list`（含下拉刷新）、`pages/job/log`（含下拉刷新）、`pages/syncops/index`；新增 easycom 自定义规则 `^sync-(.*) → @/components/syncops/sync-$1.vue`；
- `app/src/constants/index.js`：新增 3 个路由常量。

## 接口对接口径（实测后端契约）

- 任务列表/日志列表均为分页结构 `{ code, msg, rows, total }`；`lastStatus/log.status` 取值 success/failed/running/skipped；`triggerType` 取值 scheduler/manual/once；
- 运行中任务 `GET /monitor/job/running` 返回 `data[]`：`celeryTaskId/taskName/taskKey/runtimeState(active/reserved/scheduled)/runtimeStateLabel/worker/startedAt/eta`；
- 催办预览 `people[].rows[]`：`ticketNo/title/status/createdAt/overdueMinutes/detailUrl`；执行返回 `personResults[]`：`personName/email/overdueCount/pushSuccessCount/privateSuccessCount`；sendMode 枚举 push_config/feishu_app/hybrid；
- 群推送手动发送返回 `alreadySent/pushSuccessCount/chatSuccessCount/groupPushSentOnceUpdated/scene`；
- 批量重归类请求模型 `TicketBatchReclassifyRequestModel`：`ticketNos/strategy(ai|regex|external_mapping)/aiPromptCode/onlyUncategorized/allTickets/forceReclassify/pageNum/pageSize(1-500)/regexRules`；
- 权限：job 读 `monitor:job:list/query`、写 `monitor:job:changeStatus`（run 同权）；同步操作读 `ticket:sync:config:list`、写 `ticket:sync:config:edit`；AI 提示词选项需 `system:aiprompt:list`。无权限时 HTTP 200 + 业务码 403，由 request 封装统一 toast。

## 涉及文件

- `app/src/api/job.js`（新增）
- `app/src/api/syncOps.js`（新增）
- `app/src/pages/job/list.vue`（新增）
- `app/src/pages/job/log.vue`（新增）
- `app/src/pages/syncops/index.vue`（新增）
- `app/src/components/syncops/sync-person-reminder.vue`（新增）
- `app/src/components/syncops/sync-summary-report.vue`（新增）
- `app/src/components/syncops/sync-custom-statistics.vue`（新增）
- `app/src/components/syncops/sync-group-push.vue`（新增）
- `app/src/components/syncops/sync-manual-automation.vue`（新增）
- `app/src/components/syncops/sync-auto-category.vue`（新增）
- `app/src/utils/permission.js`（新增）
- `app/src/pages.json`（注册新页面与 easycom 规则）
- `app/src/constants/index.js`（job 枚举/工具与路由常量）
- `app/src/pages/ticket/list.vue`（菜单按权限过滤与新入口跳转）
- `app/src/pages/login/login.vue`、`app/src/pages/login/verify-2fa.vue`（登录快照并入 permissions）
- `web/public/docs/mobile_app.md`（用户说明同步更新）

## 验证

- `npm run build:h5` 构建通过；
- 构建产物核验：`pages-job-list`/`pages-job-log`/`pages-syncops-index` chunk 均生成，6 个 sync- 面板经 easycom 解析进产物（grep 到各面板 API 路径）；
- 模板标识符与脚本定义一致性脚本自查通过（未定义引用为零）；
- 未做真机/后端联调：需测试账号配置 `monitor:job:*`、`ticket:sync:config:*` 权限后走一遍主链路。

## 修复记录（2026-10-07 晚）

- **同步操作页进页白屏报错 `ReferenceError: ref is not defined`**：`pages/syncops/index.vue` 的 `<script setup>` 使用了 `ref` 但漏写 `import { ref } from 'vue'`，setup 抛错导致整页渲染失败（连带 `$setup.isOpen is not a function`）。已补导入；H5 重新构建通过。其余新增文件经静态自查（Vue/uni-app API 使用 vs 导入）均无同类问题。
- 教训：构建不会捕获「使用未导入」这类运行期错误（模板引用有运行时告警、脚本裸标识符直接抛 ReferenceError），新增文件后需要用导入完整性自查或真机走一遍再交付。
