# 2026-10-07 App 用例执行一期（API 用例/测试套件执行与结果查看）

## 背景

- web 端用例体系分三类：API 用例（服务端 httpx 执行）、Web 用例（浏览器跑在桌面客户端 Agent）、桌面用例（桌面操作+图像比对在 Agent）；三者共用执行弹窗与报告/执行记录体系；
- App 一期只搬「移动端能闭环」的部分：**API 用例 + 测试套件的执行触发**（纯服务端执行，`POST /hrm/runner/test` 异步提交）与**执行报告/明细/逐步结果的查看**（纯 HTTP 查询）；Web/桌面用例执行依赖在线 Agent 与长阻塞请求，编辑器为桌面级重交互，均保留在 web 端；
- 菜单形态：单菜单「用例执行」内部三 Tab（API用例/测试套件/报告）。

## 变更内容

### 数据层

- **新增 `app/src/api/case.js`**：`GET /hrm/case/list`（type=3 固定）、`GET /qtr/suite/list`、`GET /hrm/project/list?isPage=false`、`GET /hrm/env/all`、`POST /hrm/runner/test`、`GET /hrm/report/list`、`GET /hrm/runner/runHistoryList`（reportId/runId 至少传一）、`GET /hrm/runner/runHistory/{detailId}`、`GET /hrm/report/{id}/errorSummary`；
- **新增 `app/src/utils/run-data.js`**：执行结果归一化工具——
  - 自带 base64 解码（App 平台 v8 无 atob）+ pako inflate，复刻 web 端 `decompressText` 链路（atob→pako.inflate→JSON.parse），处理 `step.result.response/logs` 的 gzip+base64 压缩串形态；
  - `normalizeStep`：teststeps（snake_case）→ 展示模型（name/stepType/method/url/status/success/duration/response/logs/errors），`error_events` 条目做 camel/snake 双键兼容；
- **依赖**：新增 `pako`（压缩解压，web 端同款；注意 pako ESM 无 default 导出，用 `import { inflate } from 'pako'`）；
- **constants 扩展**：`CASE_RUN_STATUS_OPTIONS`（1成功/2失败/3跳过/4取消/5标记失败/6标记成功/7警告/8错误/9执行中 + 配色）、`CASE_STATUS_OPTIONS`（qtr_case_status 位值字典）、`SUITE_STATUS_OPTIONS`、`STEP_TYPE_OPTIONS`（1HTTP/2WebSocket/3WebUI/4步骤组/5桌面UI/6AI分析）与对应 label/color 工具；路由常量 `ROUTE_CASE_INDEX/ROUTE_CASE_REPORT/ROUTE_CASE_RUN_DETAIL`。

### 页面

- **新增 `app/src/pages/case/index.vue`**（主页三 Tab）：
  - 用例 Tab：名称搜索 + 项目筛选（`hrm/project/list` 弹层单选），行内「执行」（打开共用执行弹窗）与「执行历史」（跳明细页按 runId=caseId 查询，单用例执行 runId=caseId）；
  - 套件 Tab：名称搜索，行内「执行」（runType=4）；
  - 报告 Tab：名称搜索，卡片展示状态/用例数/成功数/耗时；**存在 status=9（执行中）记录时每 3 秒静默刷新**（终态停止，onHide/切 Tab 停止轮询）；点卡片进入明细页（执行中的报告提示稍后点击）；
  - 三 Tab 独立分页/搜索/加载状态，首次切换加载，onShow 兜底首 Tab 初始加载与报告静默刷新；下拉刷新/触底翻页作用于当前 Tab；
- **新增 `app/src/components/caseops/case-run-dialog.vue`**（执行弹窗，easycom 规则 `^case-(.*)`）：
  - 环境 picker（首次打开加载 `hrm/env/all`，无环境时按钮禁用并提示权限）+ 报告名称（可选）+ 执行次数/并发数；
  - **固定异步提交**（isAsync=true，logLevel=20 与 web 默认一致），转发配置/结果通知/顺序执行/日志等级等高级参数不搬；提交成功 emit submitted，父页面切到报告 Tab；
  - 后端 `POST /hrm/runner/test` 不返回 reportId（异步返回文本"请耐心等待运行结果"），本次报告靠报告列表按时间倒序识别；
- **新增 `app/src/pages/case/report.vue`**（执行明细页，双模式）：
  - 报告模式（reportId + 摘要 query 透传）：报告摘要 + 错误统计（`errorSummary`：失败/成功/总数、断言失败/异常计数）+ 明细列表（`runHistoryList?reportId=`）；
  - 历史模式（runId=caseId）：用例维度历史执行明细；
  - 点明细进入结果详情页；
- **新增 `app/src/pages/case/run-detail.vue`**（结果详情，只读渲染）：
  - 数据 `runHistory/{detailId}` → `data.request.teststeps[]`（snake_case，经 run-data.js 归一化）；
  - 步骤卡片：名称 + 方法/URL（或步骤类型标签）+ 状态 + 耗时，点击展开：**断言/异常**（期望/实际对照 + 错误信息，失败步骤置顶展示）→ **响应**（`body||text`，压缩串自动解压）→ **日志**（异常步骤展示 error，其余 before_request+after_response 拼接，对齐 web debug_result.vue 口径）；全部长按可复制；
  - 顶部概要含失败步骤计数。

### 接线

- `pages.json`：注册 3 个新页面 + easycom 规则 `^case-(.*) → @/components/caseops/case-$1.vue`；
- `pages/ticket/list.vue`：菜单新增「用例执行」，可见性 = `hrm:case:run` / `hrm:report:list` / `hrm:history:list` 任一权限。

## 关键契约（实测口径）

- 用例列表**必传 `type=3`**（后端缺省会报参数错误）；套件状态 1=停用 2=正常；用例状态为位值（1停用/2正常/4跳过/8标记失败/16标记通过）；
- `runHistoryList` 的 reportId 与 runId **必须至少传一个**，否则 DAO 直接返回空；
- 报告/明细状态枚举 `CaseRunStatus`：9=执行中，终态 1=成功 2=失败（3/5/6/7/8 为中间/特殊态）；
- teststeps 内 snake_case；`step.result.response/logs` 为对象或 gzip+base64 压缩串（web 同链路解压）；断言失败明细在 `step.result.error_events[]`（条目 camelCase：errorType=assert_fail|exception、checkKey/assertName/expectedValue/actualValue/errorMessage）。

## 涉及文件

- `app/src/api/case.js`（新增）
- `app/src/utils/run-data.js`（新增，含 base64/gzip 解压）
- `app/src/pages/case/index.vue`、`app/src/pages/case/report.vue`、`app/src/pages/case/run-detail.vue`（新增）
- `app/src/components/caseops/case-run-dialog.vue`（新增）
- `app/src/constants/index.js`（状态枚举与路由常量）
- `app/src/pages.json`（页面注册与 easycom 规则）
- `app/src/pages/ticket/list.vue`（菜单入口）
- `app/package.json`（新增 pako 依赖）
- `web/public/docs/mobile_app.md`（用户说明同步更新）

## 验证

- `npm run build:h5` 构建通过（pako 具名导入修正后）；
- 产物核验：`pages-case-index/report/run-detail` chunk 生成，三页面均引用共享 `case.*.js` API 模块，执行弹窗经 easycom 编译进主页 chunk（grep「执行环境」）；
- 静态自查：Vue/uni-app API 导入完整性 + 模板标识符一致性通过（修复了 onShow 未触发首 Tab 初始加载的逻辑漏洞）；
- 未做真机/后端联调：需测试账号配置 `hrm:case:run`、`hrm:case:list`、`qtr:suite:list`、`hrm:report:list`、`hrm:history:list/detail`、`hrm:env:list`、`hrm:project:list` 后走通「列表→执行→报告轮询→明细→结果详情」主链路，并验证压缩响应/日志的解压渲染。

## 修复记录（2026-10-07 晚）

- **点击「用例执行」菜单无反应（无报错）**：`pages/ticket/list.vue` 的 `rebuildHeaderMenu` 加了菜单项（key=case），但 `onHeaderMenuSelect` 未增加对应跳转分支、`ROUTE_CASE_INDEX` 也未导入——菜单事件被静默吞掉。已补分支与导入，重新构建通过。教训：新增菜单项时「菜单数组 + 点击分支 + 路由常量导入」三处必须同步改动。
- **用例执行页一直"加载中"、切 Tab 才显示数据**：`pages/case/index.vue` 三个 Tab 的分页状态用 `createState()` 返回**普通对象**（非响应式），异步回调里对 `rows/loading` 的赋值不触发模板重渲染（首帧恰好渲染在 loading=true 之后，之后数据到达也不再刷新，切 Tab 改变 activeTab 才被动重渲染）。已改为 `reactive(createState())`。教训：页面内的成组状态对象必须 reactive/ref 包裹，不能裸用普通对象。
- **结果详情的响应/日志显示逗号分隔数字**：app 安装的是 **pako 3.0.2**，其 `inflate` **不再支持 `{to:'string'}` 选项**（web 端旧版 pako 支持），返回的是 `Uint8Array` 字节序列——模板隐式 `toString()` 后正是"123,34,98,..."（gzip 解压后的原始字节）。已改为 `inflate(binData)` 后用**自带纯 JS UTF-8 解码**（不依赖 TextDecoder，App/H5 各端一致），并以「中文/emoji/30 万字符大响应/JSON/换行特殊字符」5 组 gzip+base64 回环用例验证通过。教训：跨包依赖 API 行为以实测为准（web 可用 ≠ app 的依赖版本可用），压缩/编码类改动必须做回环验证。
