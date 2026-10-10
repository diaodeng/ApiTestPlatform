# 2026-10-08 App QTR 定时任务管理

## 背景

- App（uni-app 移动端）已有系统级定时任务管理（`/monitor/job/*`，owner_type=sys），但 QTR 模块的业务定时任务（owner_type=qtr）无法在手机上查看和操作；
- QTR 任务后端接口早已存在（`/qtr/job/*`，web 端「QTR-定时任务管理」同源），App 端纯前端接入即可，后端零改动；
- QTR 任务与系统级任务后端共用同一套 camelCase VO（`module_task/celery_job_vo.py`），接口形态完全一致，差异只有三点：路径前缀、权限码、数据范围（qtr 任务叠加数据权限过滤，仅本人/本部门可见）。

## 方案

**共用页面 + `scope=qtr` 页面参数**：不复制 `pages/job/list.vue`、`pages/job/log.vue` 两份 850+ 行的页面代码，而是在页面 `onLoad` 时解析 `scope` 参数，按作用域装配对应 API 集（函数签名两套完全对齐），模板与交互零改动复用。默认 `scope=sys` 行为与之前完全一致。

- uni-app 生命周期 `onLoad` 先于 `onShow`，首次 `fetchList` 时 API 集已装配完成，无时序问题；
- 作用域在页面加载后不再变化，API 集用普通变量（非响应式）即可；
- 导航栏标题用 `uni.setNavigationBarTitle` 动态改为「QTR任务」/「QTR执行日志」（pages.json 里是共用页面的静态标题「定时任务」/「执行日志」）；
- 列表页 `goLog` 跳转日志页时透传 scope 参数。

## 变更内容

- **新增 `app/src/api/qtrJob.js`**：封装 `/qtr/job/list`、`/qtr/job/{id}`、`/qtr/job/changeStatus`（PUT，body `{taskId,enabled}`）、`/qtr/job/run`（PUT，body `{taskId}`）、`/qtr/job/running`、`/qtr/job/running/cancel|terminate`（PUT，body `{celeryTaskId}`）、`/qtr/jobLog/list`，参数与返回结构与 `api/job.js` 一一同构；
- **`app/src/pages/job/list.vue`（双作用域改造）**：`onLoad` 解析 `scope=qtr` 后装配 QTR API 集（listQtrJob/changeQtrJobStatus/runQtrJob/listQtrRunningJobs/cancelQtrRunningJob/terminateQtrRunningJob），原直接调用点（fetchList/启停/执行一次/运行中取消终止）全部收敛到 `jobApi.*`；`goLog` 附带 scope 参数；空态文案区分「暂无定时任务」/「暂无QTR任务」；默认 scope=sys 行为不变；
- **`app/src/pages/job/log.vue`（双作用域改造）**：`onLoad` 解析 scope 后选择 `listQtrJobLog` 或 `listJobLog`，标题动态设置；
- **`app/src/constants/index.js`**：新增路由常量 `ROUTE_QTR_JOB_LIST = '/pages/job/list?scope=qtr'`；
- **`app/src/pages/ticket/list.vue`**：顶部菜单新增「QTR任务」项（`hasPermi('qtr:job:list')` 过滤，快照无 permissions 字段时展示、后端 403 兜底），`onHeaderMenuSelect` 增加跳转分支；
- `pages.json` 无需改动（复用既有页面注册）。

## 接口对接口径

- 权限：列表/日志 `qtr:job:list`；详情与运行中快照 `qtr:job:query`；**启停 `qtr:job:edit`**（注意与系统级 `monitor:job:changeStatus` 不同）；执行一次与运行中取消/终止 `qtr:job:run`；
- 数据范围：`/qtr/job/*` 全部端点经 `GetDataScope(CeleryPeriodicTask, user_alias='owner_user_id', dept_alias='owner_dept_id')` 过滤，普通用户仅见本人/本部门任务，且仅返回 owner_type=qtr；
- 运行中快照 `GET /qtr/job/running` 返回 `data[]`，字段与 `/monitor/job/running` 一致（celeryTaskId/taskName/taskKey/runtimeState/runtimeStateLabel/worker/startedAt/eta），且服务端已按 owner_type=qtr 过滤 Celery 运行态；
- 服务端链路：`module_hrm/controller/qtrJob_controller.py` → `module_hrm/service/job_service.py`（QTR 门面，OWNER_TYPE='qtr'）→ `module_task/celery_job_service.py`（与 monitor job 共用实现）。

## 涉及文件

- `app/src/api/qtrJob.js`（新增）
- `app/src/pages/job/list.vue`（scope 双作用域复用改造）
- `app/src/pages/job/log.vue`（scope 双作用域复用改造）
- `app/src/constants/index.js`（新增 ROUTE_QTR_JOB_LIST）
- `app/src/pages/ticket/list.vue`（菜单新增「QTR任务」入口）
- `web/public/docs/mobile_app.md`（用户说明同步更新）

## 验证

- `npm run build:h5` 构建通过；
- grep 自查 list.vue 无残留的裸 API 直接调用（全部经 `jobApi.*`）；
- 权限码、请求体字段已对照 `qtrJob_controller.py` 与 `celery_job_vo.py` 核对；
- 未做真机/后端联调：需测试账号绑定 `qtr:job:*` 权限（网页端角色管理勾选「QTR-定时任务管理」菜单）后走一遍列表/启停/执行一次/日志链路。

## 已知边界

- App 端保持只读+轻操作裁剪范围：QTR 任务的新增/编辑/删除、日志删除/清空/导出、worker 在线检查（`/qtr/job/worker-check`）仍在网页端完成；
- 「QTR任务」入口依赖角色绑定 `qtr:job:*` 权限；未绑定的账号菜单不显示（权限快照缺失时展示、后端 403 兜底）；
- 数据权限过滤是服务端行为，App 不做本地过滤与提示；用户看不到他人任务时以网页端数据权限口径解释。
