# 2026-10-09 App 新增首页、工单统计面板与报告失败原因统计

> **2026-10-10 修复**：mini-chart 在 App 端报 `node.getContext is not a function`（App 运行时经 selectorQuery 下发的 canvas 2d node 不带 getContext）。已改平台双路径：App 走 `uni.createCanvasContext` 旧版画布 API（canvas 不带 type="2d"，绘制逻辑经 web 风格适配器共用一份 paint），H5/小程序维持 canvas 2d + node.getContext。H5 与 App 双平台构建通过、H5 回归实测一致。
>
> **2026-10-10 修复二**：App 端首版适配器漏转发 `fill()`（折线数据点 arc 后填充），报 `ctx.fill is not a function`，已补。已对照 paint 全量 ctx 调用清单核对适配器覆盖，无其他缺口。

## 变更主题

将网页端三个功能移植到移动端 App（uni-app）：

1. **首页（平台统计总览）**：新增宿主面板 `首页`，与网页端首页（dashboard）同源——项目/模块/用例/套件四张统计卡 + 近 12 日用例执行趋势图（失败/成功柱状 + 通过率折线，canvas 2d 自绘，零三方依赖）。所有登录用户可见（`/hrm/common/countInfo` 仅登录校验）。
2. **工单统计**：新增宿主面板 `工单统计`，对应网页端「工单统计」页的移动端裁剪版——概览四指标（工单总数/新增/已处理/处理率）+ 12 类汇总分布块（状态/模块/人员/问题分类/原因分类/来源/优先级/工单类型/根因分类/解决方式/关闭结果/细分问题，按显示名聚合）+ 整体趋势与处理率存量两张趋势图（固定周粒度）；筛选支持时间范围（快捷档+自定义日期）、项目多选、模块多选（随项目联动）与实时/快照口径；数据范围固定"自动化关注范围"（与网页端默认一致）。需要 `ticket:statistics:list` 权限。
3. **报告失败原因统计**：用例执行面板「报告」Tab 每张卡片新增「失败原因统计」按钮（对应网页端报告列表"异常统计"），弹层展示两行三列指标卡 + 断言失败原因分布列表；各指标卡与原因行可下钻「失败明细」弹层（错误记录分页列表，支持全部/断言失败/执行异常类型筛选与原因指纹过滤）。

## 实现要点

- **图表零依赖**：新增公共组件 `components/charts/mini-chart.vue`（canvas 2d 自绘，支持 bar-line 柱线双轴与 line 多系列折线两种图），H5 与 App 端通用，不引入 echarts（移动端包体积考量）。
- **errorSummary 响应结构坑（实测）**：`GET /hrm/report/{id}/errorSummary` 后端用 `model_content` 展开，统计字段在响应**顶层**（无 `data` 包裹），与常规接口不同；App 侧按 `res.data || res` 兼容读取。顺带修复旧详情页 `pages/case/report.vue` 同样的读取问题（此前该页错误摘要一直静默为空）。
- **宿主接入**：`HOME_PANELS` 新增 `dashboard`/`ticketStats` 两项（菜单顺序：工单管理→首页→工单统计→…），权限过滤在 `home-panels.js`（首页恒可见、工单统计要求 `ticket:statistics:list`）；两面板实现 `init()/refresh()/resetForServerSwitch()` 面板契约，切服自动重置重拉；个人中心「默认页面」下拉自动包含新面板。
- **工单统计显示名口径**：分布块行名按网页端同款规则翻译（工作流动态状态、stat-classification 枚举选项、来源编码映射），同一业务含义多行按显示标签聚合计数（对齐网页 `getStatisticsBlockRows`）。

## 变更文件

- 新增：`app/src/api/dashboard.js`、`app/src/components/charts/mini-chart.vue`、`app/src/components/home/panel-dashboard.vue`、`app/src/components/home/panel-ticket-stats.vue`
- 修改：`app/src/api/case.js`（+listReportErrorRecords）、`app/src/api/ticket.js`（+统计四接口）、`app/src/components/home/panel-case.vue`（失败原因统计/明细弹层）、`app/src/pages/case/report.vue`（errorSummary 顶层字段兼容）、`app/src/constants/index.js`、`app/src/utils/home-panels.js`、`app/src/pages/index/index.vue`、`app/src/pages.json`（easycom）

## 验证

- H5 构建（`npx uni build`）通过；条件编译警告为已知误报（pako 内嵌注释，见 2026-10-09 记录）。
- H5 dev 实测（420×860 手机视口）：首页四卡有值、趋势图空态正常；工单统计默认业务周范围为 0 属预期（dev 库最新工单 2026-07-30），切自定义范围 07-24~07-31 后概览/分布/趋势图数据与分桶（W30/W31）正确，canvas 柱线图绘制正常；报告 Tab 失败原因统计弹层指标正确（用例总数 1/成功 1）、明细弹层类型筛选与关闭流程正常（dev 库近 100 条报告全部成功，无真实失败数据可下钻，明细列表空态验证）。

## 注意事项

- 工单统计默认时间范围跟随平台配置（通常是当前业务周）：范围内没有新提交工单时统计为 0，不是缺陷；用户说明已补充该 FAQ。
- `errorSummary`/`errorRecords` 需要 `hrm:report:detail` 权限（网页端同款），App 未单独控制入口显隐，无权限时由服务端提示。

## 2026-10-10 追加修复：下拉刷新 loading 不消失（已回改，见下一段）

**现象**：scroll 形态面板（首页/工单统计/定时任务/QTR任务/用例执行）下拉刷新时顶部转圈一直不消失，仅工单管理（fill 形态，面板内部自理刷新状态）正常。

**根因**：宿主 `onPanelRefresh` 只在 finally 里把 `panelRefreshing` 置 false、从不先置 true——`refresher-triggered` 全程为 false，uni scroll-view 的刷新指示器依赖 true→false 跳变驱动收起，收不到停止信号就一直转。

**修复**：`pages/index/index.vue` 的 `onPanelRefresh` 先置 `panelRefreshing=true`，`refresh()` Promise 回落后 finally 置 false。H5 实测定时任务/首页/工单统计三面板刷新状态均为 during=true→after=false。

> **该方案已在同日回改**：共享 `panelRefreshing` 在真机上引发整页卡死，最终方案见下一段。

## 2026-10-10 第二次修复：下拉刷新真机整页卡死（刷新状态改为面板实例自治）

**现象**：上一修复（先置 true 再 finally 置 false）部署真机后，下拉刷新时整个应用卡死，点任何元素都无响应。

**根因**（对 uni-app 运行时源码取证，H5 与 App 视图层状态机同构）：
- uni scroll-view 内部对 `refresherTriggered` prop 有 watch：true 走 refreshing（并再次 emit `refresherrefresh` 事件，靠内部守卫防重）、false 走 restore（守卫复位）。
- 旧实现里 5 个 scroll 形态面板**常驻挂载（v-show 切换）且共享宿主同一个 `panelRefreshing` prop**。宿主置 true 时该 prop 广播到全部 5 个 scroll-view，隐藏面板的 watch 也各自触发 refreshing 并重复 emit `refresherrefresh` → 宿主 `onPanelRefresh` 被多实例反复调用；加上 App 端逻辑层/视图层跨桥异步，事件在多实例上叠加振荡成事件风暴，主线程被占满导致整页卡死。唯一正常的工单面板恰是"面板内部自治 refreshing"模式，反向印证了方向。

**修复**（最终方案）：
- `components/home/home-panel.vue`：删除 `refreshing` prop，刷新状态改为**每个 home-panel 实例内部自治**（`refreshing` ref）；下拉时先置 true、emit `refresh` 事件携带 `done` 回调，`done` 被调用后置 false 驱动 refresher 收起；`refreshing=true` 期间重复触发直接拦截（连发守卫）。
- `pages/index/index.vue`：删除共享 `panelRefreshing` 状态与 `:refreshing` 绑定；`onPanelRefresh(done)` 只负责调度当前面板 `refresh()` 并在完成/异常时调用 `done` 收尾（含 `refresh()` 同步抛错兜底），不再持有任何刷新状态。

**验证**：H5 真实链路实测（组件实例驱动）：首页/工单统计/定时任务/用例执行四面板刷新均为"触发→refreshing=true→refresh 完成→done→false→refresher 高度收回 0"；连发三次触发只走一轮（守卫生效）；刷新期间其余面板实例 refreshing 恒 false（互不影响）；刷新后菜单展开与面板切换正常（UI 未卡死）；`build:h5`/`build:app` 双平台构建通过。
