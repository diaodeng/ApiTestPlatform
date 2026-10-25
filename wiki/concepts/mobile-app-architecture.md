---
title: 移动端 App 架构
type: concept
created: 2026-10-03
updated: 2026-10-09
---

# 移动端 App 架构（uni-app）

## 定位

`app/` 目录是基于 uni-app（Vue3 + Vite）的移动端应用，一套代码编译 Android / iOS 原生 App（后续可扩展编译微信/飞书小程序与 H5）。第一版覆盖工单查看与处理，2026-10-07 起新增定时任务管理与工单同步手动操作两类运维值班能力，2026-10-08 起定时任务管理扩展为双作用域（系统级 sys + QTR 业务任务），后续规划用例执行、报告查看。

## 技术选型

| 项 | 选择 | 说明 |
| --- | --- | --- |
| 框架 | uni-app 3.x（Vue3 + Vite） | 与 web 端 Vue3 技术栈一致，零额外学习成本 |
| UI | 原生内置组件 + 自写样式 | 第一版不引入 UI 库，控制包体；列表/表单场景内置组件足够 |
| 状态 | 页面内 ref + storage 封装 | 无全局状态管理依赖，token/用户信息/服务器地址走 `utils/storage.js` |
| 网络 | `utils/request.js` 统一封装 | 基于 `uni.request`，自动拼基址、带 Bearer token、解析统一响应、401 兜底 |

## 目录结构

```
app/src
├── App.vue              # onLaunch 启动分发（未设置服务器地址或未登录 → 登录页；已登录落宿主页）
├── pages.json           # 页面注册（宿主页 pages/index/index 为首页 + 详情类子页；无 tabBar；
│                        # easycom 自定义 sync-*/case-*/panel-*/home-panel/page-header 规则）
├── manifest.json        # 应用名/版本/Android 权限/iOS ATS 例外
├── constants/index.js   # 存储键、响应码、路由常量、HOME_PANELS 面板定义、工单状态枚举（与 web 端 constants.js 对齐）、
│                        # job 状态/触发方式/调度类型枚举与 getJobScheduleDesc（2026-10-07）
├── components
│   ├── home/                          # 宿主页模块面板（2026-10-09 单容器架构）
│   │   ├── home-panel.vue             # 面板包装：v-show 切换 + everActivated 懒挂载 + scroll/fill 两种滚动形态
│   │   ├── panel-ticket.vue           # 工单管理面板（原 pages/ticket/list.vue 迁入，fill 形态自理滚动）
│   │   ├── panel-job.vue              # 定时任务面板（原 pages/job/list.vue 迁入，scope prop 双作用域）
│   │   ├── panel-syncops.vue          # 同步操作面板（原 pages/syncops/index.vue 迁入）
│   │   ├── panel-case.vue             # 用例执行面板（原 pages/case/index.vue 迁入）
│   │   └── panel-settings.vue         # 设置面板（原 pages/settings/settings.vue 迁入，switched 事件上报）
│   ├── page-header/page-header.vue   # 顶部导航头：左菜单按钮（下拉菜单）+ 标题 + 右头像
│   ├── searchable-select/searchable-select.vue  # 弹层式搜索选择（easycom）
│   ├── ticket-filter-drawer/ticket-filter-drawer.vue  # 列表「更多筛选」抽屉（2026-10-08）：外部工单号/项目/模块Code/人员（ID精确+姓名模糊降级）
│   ├── ticket-field-viewer/ticket-field-viewer.vue  # 详情「全部字段」弹层（2026-10-08）：summary 全量字段分组展示，空值默认隐藏
│   ├── ticket-similar-panel/ticket-similar-panel.vue  # 相似工单面板（2026-10-07）：内容相似+案例相似只读展示，候选点击跳转详情
│   ├── log-viewer-dialog/log-viewer-dialog.vue        # 日志查看弹窗（2026-10-07）：准备/进度轮询/关键字搜索/上下文/异常摘要
│   └── syncops/                      # 同步手动操作面板（2026-10-07，easycom 规则 ^sync-(.*) 自动注册）
│       ├── sync-person-reminder.vue    # 按人催办：预览（people→rows 可展开）+ 执行，全空=全量催办（确认）
│       ├── sync-summary-report.vue     # 汇总统计通知手动执行
│       ├── sync-custom-statistics.vue  # 自定义统计：方案多选（读同步配置 customStatisticsProfiles）+时间范围+send 开关
│       ├── sync-group-push.vue         # 手动发群消息：工单号+forcePush（去重提示/强制确认）
│       ├── sync-manual-automation.vue  # 补跑自动化：bitable（查表重放入库）/ database（本地快照重放后处理）
│       └── sync-auto-category.vue      # 自动分类：未归类统计 + 批量重归类（ai/regex/external_mapping）
│   └── caseops/                      # 用例执行面板（2026-10-07 一期，easycom 规则 ^case-(.*) 自动注册）
│       └── case-run-dialog.vue         # 执行弹窗：环境必填（hrm/env/all）+报告名+次数/并发，固定异步提交
├── utils
│   ├── storage.js       # uni storage 封装 + 业务语义化（getServerUrl/setToken/clearAuth 等 + 多服务列表管理）
│   ├── request.js       # 请求封装：基址拼接、Bearer 头、{code,msg,data|rows,total} 解析、401 → reLaunch 登录页（错误带 isAuthError 标记）
│   ├── permission.js    # hasPermi 权限显隐（2026-10-07）：读登录快照 permissions 数组；快照无该字段视为未知放行，后端 403 兜底
│   ├── home-panels.js   # 宿主页面板清单装配（2026-10-09）：buildVisiblePanels 按 hasPermi 过滤 HOME_PANELS
│   ├── default-page.js  # 默认页面偏好（2026-10-09）：云端 sys_user_config(app/default_page) + 本地缓存读写
│   ├── ticket-link.js   # 外部（飞书）链接解析 resolveExternalTicketUrl + 打开 openExternalUrl（详情页与相似面板共用，2026-10-07）
│   ├── run-data.js      # 执行结果归一化（2026-10-07 一期）：自带 base64 解码（App v8 无 atob）+ pako inflate，
│   │                    # 解压 step.result.response/logs 的 gzip+base64 压缩串；normalizeStep 兼容 snake/camel 双键
│   └── clipboard.js     # copyText 统一复制（空文本/失败提示，成功沿用框架默认 toast；2026-10-07 抽取共用）
├── api
│   ├── auth.js          # /captchaImage、/login（OAuth2 表单）、/getInfo、/logout
│   ├── ticket.js        # /ticket/list、/ticket/{id}、assign、status、comments、日志拉取、AI、相似工单、日志查看等
│   ├── job.js           # /monitor/job/*（2026-10-07）：list/{id}/changeStatus/run/running/cancel/terminate、/monitor/jobLog/list
│   ├── qtrJob.js        # /qtr/job/*（2026-10-08）：与 job.js 函数签名一一同构（list/{id}/changeStatus/run/running/cancel/terminate、/qtr/jobLog/list），供 job 页面 scope=qtr 作用域装配
│   ├── syncOps.js       # /ticket/sync/* 手动操作（2026-10-07）：催办、汇总、自定义统计、发群、补跑、自动分类、aiprompt 选项
│   └── case.js          # 用例执行（2026-10-07 一期）：hrm/case/list(type=3)、qtr/suite/list、hrm/runner/test|runHistoryList|runHistory/{id}、hrm/report/list|errorSummary、hrm/env/all、hrm/project/list
└── pages
    ├── index/index.vue # 宿主页（2026-10-09 起为应用首页）：page-header 固定 + 六面板 v-show 原地切换 + 默认页面落地
    ├── login/login.vue  # 登录页（含服务器地址设置 + 验证码分支；登录成功快照服务条目 + permissions 并入快照）
    ├── ticket/detail.vue# 工单详情（信息卡 + 全部字段查看弹层 + 描述 + 评论/协同消息 Tab + 评论/流转/转派弹层）
    ├── job/log.vue      # 任务执行日志（2026-10-07；scope=qtr 复用）：状态/触发方式筛选，行展开详情（异常堆栈/Celery ID 可复制）
    ├── case/report.vue  # 执行明细页（2026-10-07 一期）：reportId（报告摘要+errorSummary）/runId（用例历史）双模式
    ├── case/run-detail.vue # 结果详情（2026-10-07 一期）：teststeps 只读渲染，断言/异常对照 + 响应/日志（压缩串自动解压）
    ├── mine/mine.vue    # 个人中心（账号信息、默认页面设置、切换账号、关于、退出登录）
    ├── login/verify-2fa.vue # 登录二次验证页（动态口令/邮箱验证码/恢复码；成功快照并入 permissions）
    └──（旧主页面 pages/ticket/list、pages/job/list、pages/syncops/index、pages/case/index、
        pages/settings/settings 已于 2026-10-09 迁入 components/home/ 面板并删除）
```

## 宿主页单容器架构（2026-10-09 改造）

App 导航由「工单列表首页 + navigateTo 页面覆盖」改造为**宿主页单容器**架构：

- **宿主页 `pages/index/index.vue`** 是登录后的唯一主界面（pages.json 首页）。顶部 `page-header` 固定不重建（左菜单/标题/右头像），点击左侧菜单在内容区原地切换模块面板，仅标题变化；头部菜单按钮与头像入口在切换中保持不变。
- **八个模块面板**（`components/home/panel-*.vue`）：panel-ticket（工单管理）、panel-dashboard（首页看板，2026-10-09 新增）、panel-ticket-stats（工单统计，2026-10-09 新增）、panel-job（定时任务，`scope` prop 区分 sys/qtr 双作用域）、panel-syncops（同步操作）、panel-case（用例执行）、panel-settings（设置）。旧独立页面文件与对应 pages.json 注册已删除（保留的独立页面：登录/2FA、工单详情、执行日志、执行明细、执行结果、个人中心——均为 navigateTo 子页面栈）。
- **懒挂载与状态保持**：`components/home/home-panel.vue` 包装组件以 v-show 切换 + `everActivated` 懒挂载（首次激活才渲染插槽），激活过的面板永久保持挂载，切换不丢筛选/列表状态；宿主在首次激活后 `await nextTick()` 再调用面板暴露的 `init()` 拉首屏数据（**同步调用拿不到刚挂载的 ref，init 会落空——实测教训**）。面板可选实现 `init()/refresh()/loadMore()/reload()` 供宿主调用。
- **两种滚动形态**：`variant="fill"`（工单面板，面板内部自带 scroll-view 自理滚动/下拉/触底）与默认 `scroll`（定时任务/用例执行等，宿主 scroll-view 承担滚动，下拉刷新与触底事件转发给当前面板的 `refresh()/loadMore()`）。同步操作/设置为纯内容面板，无数据初始化。
- **下拉刷新状态必须由 home-panel 实例自治**（2026-10-10 定稿）：scroll 形态的 `refreshing` ref 在每个 home-panel 实例内部维护——下拉时先置 true、emit `refresh` 事件携带 `done` 回调给宿主，宿主 `onPanelRefresh(done)` 只调度当前面板 `refresh()` 并在完成/异常时调 `done`（含同步抛错兜底），`done` 调用后置 false 驱动 refresher 收起；refreshing 期间重复触发直接拦截。**禁止由宿主共享状态回写 `refresher-triggered`**：各面板常驻挂载（v-show），共享 prop 翻转会广播到全部 scroll 面板的内部 watch，隐藏面板也重复 emit `refresherrefresh`，多实例事件在 App 端逻辑层/视图层跨桥异步下叠加成事件风暴（真机整页卡死实测，2026-10-10；uni scroll-view 内部 watch true 会再 emit refresherrefresh、false/restore 复位守卫，是振荡根源）。
- **默认页面**：个人中心「默认页面」下拉设置（`utils/default-page.js`），存云端 `sys_user_config`（configType=`app`、configKey=`default_page`，configValue `{panelKey,label}`，复用 `/system/user-config/current` 通用接口零后端改动），本地 `app_default_page` 键缓存加速；宿主 onShow 时云端读取（失败回退本地缓存）后落到对应面板。选择面板与权限无关（记忆值），无权限面板由宿主回退到第一个可见面板。
- **面板清单装配**：`utils/home-panels.js` 的 `buildVisiblePanels()` 按权限过滤 `HOME_PANELS` 常量（工单管理/设置/首页恒可见；工单统计 `ticket:statistics:list`、定时任务 `monitor:job:list`、QTR任务 `qtr:job:list`、同步操作 `ticket:sync:config:list`、用例执行任一 hrm 权限），onShow 时重建以响应登录/切服后的权限变化。
- **设置面板切换服务成功**不再 reLaunch 整页，emit `switched` 事件由宿主切回工单面板并触发 `refresh()`（按新服务重新拉取）。

## 多服务管理与免登录切换（2026-10-06）

- **存储模型**：新增 `app_server_list` 键保存服务数组，条目 `{ name, url, token, userInfo, savedAt }`；当前激活服务双写冗余到原单值键（`app_server_url`/`app_token`/`app_user_info`），request/login 既有读取路径零改动。
- **写入时机**：登录成功（`login.vue`）把 token+用户信息快照 `saveServerEntry` 到对应服务条目（地址已存在则更新快照，不存在则追加并按名称去重、缺省名取 host）。
- **切换**（设置页）：`switchServer` 写入目标服务快照 → `GET /getInfo` 实测凭证（`silent401 + baseUrl` 指向目标服务，失败不清当前会话）：200 免登录进工单列表；401 弹窗「去登录/取消」（取消恢复原服务）；网络不通自动恢复原服务。token 有效期不做本地推算，以后端会话实测为准。
- **登录页可取消**：设置页跳登录走 `navigateTo` 保留页面栈，登录页顶部「返回」按钮 + 物理返回键可退出（`getCurrentPages().length > 1` 判断），取消时恢复进入前的激活服务；**2026-10-24 起启动分发/401 兜底不再进登录页**（落宿主页设置面板，见下条），登录页只会从设置面板 navigateTo 进入。
- **会话失效落服务选择页（2026-10-24）**：401 兜底/退出登录/冷启动未登录统一落宿主页设置面板（`ROUTE_HOME_PANEL_SETTINGS`），当前服务条目凭证快照同步清空（`markServerLoggedOut`）即时显示「未登录」，用户可重新登录或切换其他服务，不再强制登录失效服务；宿主未登录态锁定仅显示设置面板（其余面板未登录必然 401 不展示，且不做 bootstrap 防默认页面请求 401 循环），登录成功 reLaunch 后页面实例重建走正常初始化。
- **编辑**（2026-10-07）：`updateServerEntry` 支持改名/改地址。仅改名不影响登录态（名称去重校验）；改地址时新旧地址登录态互不通用，凭证快照清空，当前服务改地址同步单值键并引导重新登录（可取消留在列表）；地址/名称与列表其他条目冲突时拒绝保存。
- **登录页返回健壮化**（2026-10-07）：`handleCancel` 在页面栈无可退页面时兜底（已登录回工单列表），避免 `navigateBack` 无页可退表现为退出应用；「切换账号」从个人中心改为 `navigateTo` 进入且不再提前清凭证，取消返回时个人中心保持原登录态。
- **删除**：删除当前服务时 `removeServerEntry` 自动把激活关系切到剩余第一项（无剩余则清空单值键）。
- **入口**：工单列表 `navigationStyle: custom`，自绘 `page-header`（左菜单按钮下拉六项：「工单管理/定时任务/QTR任务/同步操作/用例执行/设置」，定时任务按 `monitor:job:list`、QTR任务按 `qtr:job:list`、同步操作按 `ticket:sync:config:list`、用例执行按任一 hrm 相关权限过滤显示，onShow 时重建以覆盖切服后的权限变化 + 右头像进个人中心）；`--status-bar-height` 适配状态栏。原「我的」页服务器地址编辑已移除（语义由设置页多服务管理替代），「我的」改造为个人中心（账号信息/切换账号/关于/退出）。

## 与后端的对接契约（实测口径）

- 登录：`POST /login`，`application/x-www-form-urlencoded`（OAuth2 密码表单），字段 `grant_type=password&username&password&code&uuid`。
  **实测成功响应令牌字段为 `token`**（`response_model=Token` 声明的 `access_token` 并未出现在响应体），App 端已做双字段兼容。
- 验证码：`GET /captchaImage`，返回顶层扁平 `{ code, msg, captchaEnabled, img, uuid }`，`img` 是 **base64 的 SVG**（不是 GIF），渲染用 `data:image/svg+xml;base64,`。
- token 传递：`Authorization: Bearer <jwt>`；后端 `__resolve_auth_credential` 按 scheme 分流 jwt/api_key。
- 列表：`GET /ticket/list`，camelCase 查询参数（`pageNum/pageSize/statuses/keyword/processStatuses/sortField/sortOrder`），返回 `{ code, msg, rows, pageNum, pageSize, total, hasNext }`；`statuses` / `processStatuses` 为逗号分隔多值；`sortField` 走后端 `_ticket_sort_expression_map` 白名单（App 侧提供 8 个常用字段），非法值后端回退 submitTime；`sortOrder` 取 `asc/desc`。
- **工单状态动态化**：`GET /ticket/workflow/config` 返回 `{ statuses: [{code,name,orderNum}], transitions }`，App 列表筛选与状态标签优先用动态配置，失败回退本地默认枚举；未映射编码（如外部同步的 `dev_done`、`10.xxx`）兜底显示原值。
- **详情提速**：主数据走轻量概览 `GET /ticket/{id}/summary`（只读摘要表，不触发日志/AI/向量/相似度计算，实测亚秒级；web 端同款方案），替代全量 bundle `GET /ticket/{id}`（会同步外呼 embedding，慢环境分钟级甚至 500）。协同消息用 web 端同款分页接口 `GET /ticket/{id}/messages/page?limit=20`（只查消息表，亚秒级；响应含 `items`/`hasMore`），**全量 bundle 接口在 App 中已无调用方**（10-04 增量五前消息 Tab 曾走它兜底，实测 41s vs 分页 0.38s）。
- **日志拉取**：记录列表 `GET /ticket/log-pulls-by-ticket?ticketId=`；发起 `POST /ticket/{id}/log-pulls`（`TicketLogPullCreateModel`：vendorId/storeId/posNo 必填，environment/commandDataType/modifyTime/path/autoAiEnabled 可选）。商家/门店联动 `GET /ticket/log-pull/vendor-store-options`：不带 vender_no 返回全量 vendors（App 商家下拉 label「编号 - 名称」），带 vender_no+environment 返回该商家门店（App 门店下拉 label「名称 [org_no] (sap)」，过滤后最多渲染 50 条）；**匹配只按 org_no 空间**，绝不与 sapOrgNo 跨列匹配；命中状态 matched/unmatched/empty，unmatched 提交需二次确认。记录 meta 展示拉取参数（modifyTime/path）而非创建时间。
- **AI 分析**：任务列表 `GET /ticket/{id}/ai-analysis/tasks`（行自带 promptText/rawOutput/analysisResult/analysisContext/token/仓库等明细列，详情弹层直接用行数据）；发起 `POST /ticket/{id}/ai-analysis`（App 支持 extraInstruction/forceRefresh/logAnalysisMode + 高级参数 agentCode/aiProviderCode/aiModelName，仅在填写时携带）。Provider 选项 `GET /system/aiprovider/options?usage=ticket_analysis_worker`（preferredAgentCode/defaultModel 联动带出）；Agent 列表 `GET /qtr/agent/list?isPage=false`。
- 评论：`GET/POST /ticket/{id}/comments`（`content` + `isInternal`）。
- **描述译文口径**：`summary` 接口 `description` 即原文，译文在 `aiTranslation` 字段（存 `extra_data.ai_translation`）；手动翻译触发 `POST /ticket/{id}/translate-description`（同步翻译并回写，需 `ticket:ticket:edit` 权限）。**注意**：`get_summary_async` 原先漏提取译文（顶层 `aiTranslation` 恒 null），2026-10-04 已补齐（与 `get_edit_detail_async` 同口径，一并回填 `originalDescription`）；App 端仍保留三级兜底链 `aiTranslation → extraData.aiTranslation → extraData.ai_translation`（与 web 端一致），兼容未升级后端。
- **飞书详情跳转**：链接解析顺序与 web 端 `resolveTicketUrl` 一致：顶层 `ticketUrl/ticket_url/url` → `syncSummary.ticketUrl/sourceRecordUrl`（含下划线变体）→ `extraData.externalSync.source.*`；App 端 `plus.runtime.openURL` 打开，H5 `window.open`，不支持环境降级为复制链接；无链接时按钮隐藏。
- **详情状态标签**：详情页与列表页共用 `GET /ticket/workflow/config` 动态状态配置（同一归一化逻辑 `loadWorkflowStatus`），保证右上角状态文案/配色与列表卡片一致；失败回退本地默认枚举。
- **列表多维筛选**（2026-10-08）：布局为「搜索框 + 横向滚动筛选条 + 更多筛选抽屉」三段式（筛选项增多不换行）。筛选条 chips：状态/日志AI（既有）+ 优先级（`internalPriorities` 多选）+ 时间（`submitBeginTime/submitEndTime`，快捷区间今天/近7天/近30天/本月 + 自定义起止日期，begin 补 00:00:00、end 补 23:59:59）+ 排序（既有）；行尾「筛选」入口（角标=抽屉内已生效条件数）打开 `ticket-filter-drawer` 抽屉：外部工单号（`ticketNo` 模糊，外部同步工单的 ticket_no 即外部编号）、项目（`projectIds`，`/ticket/projects/options`）、模块Code（`moduleCodes`，`/ticket/modules/options` 按 moduleCode 去重派生）、当前处理人/提单人/内部负责人（`/ticket/users/options` 选项命中传 ID 精确 `currentAssigneeId/reporterId/internalOwnerId`，搜不到手输姓名传 `currentAssigneeName/reporterName/internalOwnerName` 模糊；users/options 需 `ticket:ticket:assign|ticket:workflow:edit` 权限，403 降级为纯手输姓名模糊）。选项接口首次打开抽屉加载一次，失败 console.warn 降级不阻断。`keyword` 后端已纳入 `ticket_no` 匹配（`ticket_dao.py` 两处 or_ 链），placeholder 与行为一致。
- **详情全部字段**（2026-10-08）：基本信息卡底部「查看全部字段」入口打开 `ticket-field-viewer` 半屏弹层，数据复用已加载的 summary 对象（零额外请求），按基础/人员/时间/处理结论/根因方案五组渲染；空值默认隐藏可切换、长文本 3 行截断展开、外链行点击跳转、全字段长按复制。summary 接口已补齐 `categoryId/categoryName/tags/firstResponseAt/totalProcessSeconds/createBy/createTime/updateBy/updateTime`（`TicketSummaryModel` + service ID 字符串化列表加 `categoryId`；web 端 `TicketDetailWithList` 读 `totalProcessSeconds` 恒 undefined 的潜在 bug 顺带修复）。
- **相似工单**（2026-10-07）：详情页第 5 个 Tab「相似工单」，懒加载 `GET /ticket/{id}/similar-tickets?limit=5`（web 端同接口），响应 `data: { status, message, items, symptomTickets, caseTickets }`（status 为向量链路状态 ready/pending/missing/stale/error，message 非空展示提示条但不隐藏候选）；条目为后端白名单投影（`TicketSimilarItemModel`，ticketId 已字符串化）。当前工单案例摘要直接读 summary 附带的 `similarityCase`。面板只读：案例确认/驳回/归入同一问题等写操作仍留在 web 端；候选点击 `uni.navigateTo` 跳 `/pages/ticket/detail?ticketId=`（字符串拼接），有外部链接时展示「飞书详情」。
- **日志查看**（2026-10-07）：「日志拉取」Tab 记录行「查看日志」→ `log-viewer-dialog` 弹窗（v-if 挂载即执行），链路对齐 web `LogViewerDialog` 核心：① 准备 `POST /ticket/logs/prepare`（body camelCase，超时 180s；先查 `GET /ticket/logs/prepare-progress`，后端已有准备任务在执行则轮询等待其完成，避免并发重复解压），轮询 1s 仅展示进度、成败以 prepare 返回为准；② 文件列表 `GET /ticket/logs/files`；③ 搜索 `POST /ticket/logs/search`（keywords 多关键字任一命中 / contextBefore=5 / contextAfter=5 / limit=200 / withContext=true 内联带出上下文，可按文件收敛范围）；④ 命中展开上下文（无内联时 `GET /ticket/logs/context` 按 10/10 补拉，snake_case 查询参数）；⑤ 异常摘要 `POST /ticket/logs/errors`（items 计数 + samples 样例）。移动端差异：不做内存曲线/高亮/列宽拖拽。权限：`ticket:logpull:query`（与日志拉取记录查询同权）。
- **日志拉取回填**：发起弹窗回填链对齐 web `applyTicketDetailLogPullPrefill`：`externalSync.source` → `extraData.logPullHints/log_pull_hints` → `latestLogPull`；vendorId 兜底走 `GET /ticket/log-pull/project-vendor-maps/options` 按 `projectId` 匹配 `venderNo`。`storeId` 只接受 org_no 空间值，`log_pull_hints.sourceStoreCode`（store_code 空间）绝不回填提交字段。
- **定时任务管理**（2026-10-07）：复用系统级 `/monitor/job/*`（web 端「系统监控-定时任务」同源，工单同步的调度任务都是 owner_type=sys 在这里管理；不选 `/qtr/job/*`，那是 QTR 业务任务且带数据权限过滤）。列表 `GET /monitor/job/list`（camelCase 查询 taskName/enabled/scheduleType/pageNum/pageSize，分页 `{rows,total}`）；启停 `PUT /monitor/job/changeStatus`（body `{taskId,enabled}`）、执行一次 `PUT /monitor/job/run`（`{taskId}`），均 `monitor:job:changeStatus` 权限；运行中快照 `GET /monitor/job/running` 返回 `runtimeState(active/reserved/scheduled)`，未开始可 `PUT running/cancel`、运行中可 `PUT running/terminate`（body `{celeryTaskId}`）；执行日志 `GET /monitor/jobLog/list`（status: success/failed/running/skipped，triggerType: scheduler/manual/once）。App 范围裁剪：只读+启停+执行一次+日志，不做任务增删改与日志清理（web 端完成）。
- **QTR 定时任务管理**（2026-10-08）：复用 QTR 业务任务接口 `/qtr/job/*`（web 端「QTR-定时任务管理」同源，后端链路 `qtrJob_controller → module_hrm/service/job_service.py（OWNER_TYPE=qtr 门面）→ CeleryJobService 共用实现`），与系统级定时任务页面/交互完全同构，采用**共用页面 + `scope=qtr` 参数**复用（onLoad 装配 API 集，goLog 透传 scope，`uni.setNavigationBarTitle` 动态改标题）。差异三点：① 数据范围——全部端点经 `GetDataScope(owner_user_id/owner_dept_id)` 过滤且仅 owner_type=qtr，普通用户仅见本人/本部门任务；② 权限码——列表/日志 `qtr:job:list`、详情与运行中快照 `qtr:job:query`、**启停 `qtr:job:edit`**（与系统级 changeStatus 不同）、执行一次与取消/终止 `qtr:job:run`；③ 菜单入口「QTR任务」按 `qtr:job:list` 显隐。范围裁剪与系统级一致：不做任务增删改、日志清理与 worker-check（web 端完成）。
- **同步手动操作**（2026-10-07）：web 端同步配置页「操作」页签的移动端版，接口全在 `/ticket/sync/*`。按人催办 `POST notify/person/preview|run`（`{userId,email}` 至少其一，全空=全量执行需确认；预览返回 `people[].rows[]` 明细，执行返回 `personResults[]`，sendMode 枚举 push_config/feishu_app/hybrid）；汇总统计 `POST notify/summary/run`（`{startTime,endTime}` 可选成对）；自定义统计 `POST custom-statistics/run`（`profileCodes` 空为全部启用方案、时间范围可选成对、`send=false` 仅统计；方案列表读 `GET /ticket/sync/automation` 配置的 `customStatisticsProfiles`，读取失败降级直执）；手动发群 `POST notify/group/send-by-ticket`（`{ticketNo,forcePush}`，响应含 `alreadySent/groupPushSentOnceUpdated`）；补跑 `POST automation/manual-run`（`{ticketNo,source:bitable|database}`）；自动分类 `GET auto-category/stats` + `POST auto-category/reclassify`（strategy 枚举 ai/regex/external_mapping，`regexRules` 为 JSON 数组，全量+强制组合二次确认）；AI 提示词选项 `GET /system/aiprompt/options?template_category=translate,knowledge,classification,analysis,common&enabled_only=true`。执行类权限 `ticket:sync:config:edit`，读/预览类 `ticket:sync:config:list`（aiprompt 选项需 `system:aiprompt:list`）；无权限 HTTP 200 + 业务码 403，request 封装统一 toast。
- **前端权限显隐**（2026-10-07）：`utils/permission.js` 的 `hasPermi(perm)` 读登录快照 userInfo.permissions（`/getInfo` 顶层字段，登录/2FA 成功时并入快照与服务条目）；快照无该字段（旧版本登录）视为未知放行展示；工单列表顶部菜单按 `monitor:job:list` / `ticket:sync:config:list` 过滤「定时任务」「同步操作」入口，onShow 时重建以覆盖切换服务后的权限变化。
- **首页看板面板**（2026-10-09）：`panel-dashboard.vue`，与 web 首页（`views/dashboard` + `hrm/common/echarts.vue`）同源：`GET /hrm/common/countInfo` 一次返回 `projectCount/moduleCount/caseCount/suiteCount` + `total.pass/fail/percent`（近12日数组，旧→新，percent 为百分数值）。图表用自研 `components/charts/mini-chart.vue`（canvas 2d 自绘，`type="bar-line"` 分组柱+右轴百分比折线 / `type="line"` 多系列折线；不引 echarts 控制包体积，H5/App 通用；空数据渲染占位文案不渲染 canvas）。面板无分页，实现 `init()/refresh()/resetForServerSwitch()`，菜单恒可见（countInfo 仅登录校验）。
- **工单统计面板**（2026-10-09）：`panel-ticket-stats.vue`，web「工单统计」页（`views/ticket/statistics/index.vue`）的移动端裁剪版。接口：`GET /ticket/statistics/overview`（概览+分布）、`GET /ticket/statistics/trend`（趋势，App 固定 `granularity=week`）、`GET /ticket/statistics/time-config`（默认时间范围 rangeLabel/defaultRange）、`GET /ticket/stat-classification/options`（枚举选项，行名翻译）、`GET /ticket/workflow/config`（状态名翻译）；项目/模块选项复用 `/ticket/projects/options`、`/ticket/modules/options`。**overview 关键键名**：`total/newCount/processedInNewCount/processRate` + 12 个 `*Counts` 分布数组（statusCounts/moduleCounts/assigneeCounts/categoryCounts/rootCauseCounts/sourceCounts/priorityCounts/issueTypeCounts/rootCauseTypeCounts/solutionTypeCounts/resolutionCounts/problemPatternCounts，行字段 camelCase 如 `status/module/userName/category/rootCause/source/priority/issueTypeId+issueTypeName/resolutionCode+resolutionName/problemPatternCode+problemPatternName`）；trend series 行含 `bucket/newCount/firstRespondedCount/processedCount/processedInNewCount/processRate(0-1)/resolvedCount/closedCount/unprocessedBacklog/openBacklog` 及 `*Counts` 嵌套（行键 `name/count`）。**显示名口径对齐 web**：分布行按显示标签聚合（Map 归并 count，空值→「未填写」），来源编码映射 customer/support/test/monitor/internal → 中文，工作流状态动态配置优先本地 TICKET_STATUS_OPTIONS 兜底。筛选：时间（快捷档近7/近30/本月+自定义日期，begin+00:00:00 end+23:59:59；默认取 time-config 的 defaultRange）、项目多选（逗号拼接 projectIds）、模块多选（moduleIds，随项目联动重载并清理失效项）、实时/快照口径（statisticsMode）；固定 `automationScopeOnly=true`。裁剪项：趋势明细表、自定义指标、工单类型/细分问题趋势、状态流转分布、模块Code/工单类型/细分问题筛选、显示块配置。菜单需 `ticket:statistics:list`。
- **报告失败原因统计**（2026-10-09）：panel-case 报告 Tab 卡片「失败原因统计」按钮 → 底部弹层（指标卡两行三列 + assertReasonStats 原因分布行）→ 下钻失败明细弹层（分页错误记录，errorType 单选 chip + fingerprint 原因过滤）。接口：`GET /hrm/report/{id}/errorSummary`（**响应字段在顶层，无 data 包裹**——后端 `ResponseUtil.success(model_content=summary)` 展开，App 按 `res.data || res` 兼容；行字段 `totalCount/caseTotalCount/successCaseCount/failCaseCount/assertFailCount/exceptionCount/errorTypeStats[]/assertReasonStats[]`，原因行 `fingerprint/errorTemplate/assertName/checkKey/count/caseCount`）、`GET /hrm/report/{id}/errorRecords`（分页 `{rows,total}`，查询 `errorType/fingerprint/onlySelf`，行含 `errorId/detailId/runName/errorType/stepName/assertName/checkKey/expectedValue/actualValue/errorMessage/createTime`）。**顺带修复**：旧详情页 `pages/case/report.vue` 的错误摘要读 `res.data` 恒 null（同一顶层字段问题），兼容后正常。权限 `hrm:report:detail`（web 同款），App 不做入口显隐由后端兜底。
- **用例执行一期**（2026-10-07）：API 用例 + 测试套件执行与结果查看（服务端执行链路，app 纯 HTTP 可闭环；Web/桌面用例执行依赖在线桌面 Agent 与长阻塞请求，编辑器为桌面级重交互，均留 web 端）。契约：`GET /hrm/case/list` **必传 type=3**；`POST /hrm/runner/test`（ids 数组 + runType 1用例/4套件 + env 必填 + isAsync=true 固定异步 + logLevel=20，响应 data 只有文本消息**不返回 reportId**，本次报告靠报告列表倒序识别）；报告 `GET /hrm/report/list`（status 9=执行中，终态 1=成功 2=失败，app 每 3 秒静默轮询）；明细 `GET /hrm/runner/runHistoryList`（**reportId/runId 必须至少传一**，单用例执行 runId=caseId）；结果 `GET /hrm/runner/runHistory/{detailId}` → `data.request.teststeps[]`（snake_case，response/logs 为对象或 gzip+base64 压缩串，经 utils/run-data.js 解压；断言失败在 `result.error_events[]`，条目 camelCase）。执行弹窗环境必填（`hrm/env/all`，需 `hrm:env:list`）；权限 `hrm:case:run`/`qtr:suite:list`/`hrm:report:list`/`hrm:history:list|detail`/`hrm:project:list`，菜单入口任一权限即显示。
- BIGINT 主键（`ticketId` 等）以字符串传递，禁止 `Number()` 转换（当前实测值尚未超出 2^53，但按项目约定执行）。

## 关键设计决策

1. **服务器地址运行时可配 + 多服务快照**：服务列表存本地 storage（`app_server_list`），登录页与设置页均可设置；登录成功自动快照凭证到服务条目，切换服务实测 token 后免登录或跳登录（2026-10-06 起，原「修改地址强制清凭证重登」语义由多服务管理替代）。
2. **401 双通道兜底**：HTTP 401 与业务码 `code=401` 都走 `redirectToLogin`（清凭证 + 同步 `markServerLoggedOut` 清服务条目快照 + reLaunch 宿主页设置面板），并用 `isRedirectingLogin` 防重复跳转；落点为服务选择页（2026-10-24 起不再落登录页），用户可重新登录或切换其他服务。
3. **明文 HTTP 支持**：Android 已声明 `INTERNET` 权限；iOS Plist 配置 `NSAllowsArbitraryLoads=true`，内网 `http://` 地址可用。
4. **超时口径**：登录 90 秒、详情 120 秒（后端 bundle 中相似工单查询在向量 missing/stale 时会**同步外呼 embedding 刷新**，慢环境下耗时可达分钟级）、日志查看准备 180 秒（可能先远程下载再解压）/日志搜索与异常摘要 60 秒（后端搜索自身有 30 秒资源保护上限），其余默认 30 秒。
5. **列表筛选交互**：多选均为底部弹层（确定才应用，草稿态与生效态分离），多值逗号拼接传后端；2026-10-08 起布局为「搜索框 + 横向滚动筛选条（高频筛选）+ 更多筛选抽屉（低频筛选）」三段式，筛选条行数恒定不随筛选项增多换行，抽屉入口以角标汇总已生效条件数；人员筛选语义为「选项命中按 ID 精确、手输姓名按姓名模糊」双轨。

## 构建与运行

```bash
cd app
npm install
npm run dev:h5      # H5 开发调试（浏览器移动模拟）
npm run build:h5    # H5 构建
npm run dev:app     # App 平台开发构建（生成 dist/dev/app）
npm run build:app   # App 平台构建（生成 dist/build/app）
npm run build:app-android / build:app-ios   # 指定子平台
```

**出 APK/IPA 包的完整流程**（CLI 只负责产出 JS bundle，不直接生成安装包）：

1. `npm run build:app` 生成 `dist/build/app` 目录。
2. 用 HBuilderX 「文件 → 导入 → 从本地目录导入」选择 `app/dist/build/app`。
3. HBuilderX 中「发行 → 原生 App-云打包」（需 DCloud 账号 + 证书/公共测试证书），或「运行 → 运行到手机」真机调试。
4. 打包配置（应用名、版本、Android 权限、iOS ATS）已在 `src/manifest.json` 维护，构建时自动带入。

H5 本地联调注意：后端 CORS 白名单需包含 dev server 来源（`server/.env.dev` 的 `APP_ORIGINS` 已追加 `http://localhost:5173` 与 `http://127.0.0.1:5173`）。

## 已知问题与后续规划

- **详情页消息 Tab 慢的问题已根治**（2026-10-04 增量五）：已改走 web 端同款分页接口 `GET /ticket/{id}/messages/page`，全量 bundle 兜底路径已删除。
- **详情 bundle 同步外呼问题（后端既有）**：`get_ticket_messages_bundle_sync` → `TicketSimilarityQueryService` 向量缺失时同步外呼 embedding 刷新；同步会话（`get_db`）在外部超时后连接失效触发 `PendingRollbackError` 500。属于后端问题，web 端同样受影响。
- **日志查看的移动端裁剪**（2026-10-07）：上下文行数固定（搜索内联 5/5、补拉 10/10）、无内存曲线/高亮/列宽等重交互；完整深分析仍以网页端日志查看器为准。
- V1.5 规划：用例执行触发 + 轮询进度（日志查看、定时任务管理、同步手动操作、用例执行一期已于 2026-10-07 落地；QTR 定时任务管理（双作用域复用）已于 2026-10-08 落地；首页看板/工单统计/报告失败原因统计已于 2026-10-09 落地）。
- 用例执行二期（规划）：Web 用例/桌面用例执行触发（依赖在线 Agent；Web 用例有 run/{id} 3 秒进度轮询可复用，桌面执行接口同步阻塞到 Agent 跑完需处理长超时）、执行记录截图预览、报告导出。
- 工单统计增强（规划）：趋势明细表、自定义趋势指标、工单类型/细分问题趋势图、粒度切换（日/周/月）、显示块配置（web 端已有，移动端按需再上）。
- 权限依赖：定时任务菜单需角色绑定 `monitor:job:*`（系统监控-定时任务），QTR任务菜单需 `qtr:job:*`（QTR-定时任务管理，注意启停是 edit、执行是 run），同步操作需 `ticket:sync:config:list/edit`，用例执行需 `hrm:case:run`、`hrm:case:list`、`qtr:suite:list`、`hrm:report:list`、`hrm:history:list/detail`、`hrm:env:list`、`hrm:project:list`（角色绑定需管理员在角色管理手动勾选）；App 端菜单/按钮仅做显隐（快照无 permissions 字段时全展示），实际拦截由后端 403 兜底。
- 推送：unipush 2.0（厂商通道）；版本更新：Android 应用内 APK 走自家 server 下载（勿用 Gitee 私有仓库，有 404 前科）。
