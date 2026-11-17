# 2026-11-14 App 用例执行面板筛选条件按 Tab 隔离

## 问题描述

App「用例执行」面板（三个 Tab：API用例 / 测试套件 / 报告）共用同一份"更多筛选"状态。在报告 Tab 设置筛选项（如状态=执行中）后切换到用例 Tab：

- 用例 Tab 顶部「筛选」入口显示角标「筛选·1」，但打开抽屉看不到任何已设置的条件；
- 用例列表查询把报告 Tab 的"执行中"状态值（运行状态枚举，如 9）当作用例状态（正常/停用/跳过…）去过滤，两个枚举取值空间完全不同，导致查询结果为空。

## 根因

`app/src/components/home/panel-case.vue` 中 `filterDraft`（抽屉草稿）与 `appliedFilters`（已生效条件）是单一对象，三个 Tab 的查询函数（`fetchCases`/`fetchSuites`/`fetchReports`）都读取同一份 `appliedFilters`：

- 状态字段虽然各 Tab 语义不同（用例状态 / 套件状态 / 执行状态），但共用一个 `status` 键，A Tab 设置的值直接串到 B Tab 的查询参数；
- 角标 `drawerFilterCount` 统计全量字段，不区分 Tab；
- 抽屉字段按 `activeTab` 条件渲染（用例 Tab 不渲染报告ID输入框），草稿里的值无处显示，形成"看不到设置内容"的现象。

## 修复方案

筛选状态按 Tab 隔离，每个 Tab 一份独立的草稿与已生效条件：

- `filterDrafts` / `appliedFilters` 改为按 Tab 键分组的 reactive 对象（`case` / `suite` / `report`），各自只保留本 Tab 支持的字段：
  - `case`：`caseId` / `moduleId` / `status`
  - `suite`：`status`
  - `report`：`reportId` / `status`
- 新增 `currentDraft` / `currentApplied` 计算属性，模板与抽屉逻辑绑定当前 Tab 自己的条件；
- 三个查询函数只读取各自 Tab 的条件对象，互不干扰；
- `applyFilters` / `resetFilters` 只写当前 Tab 的条件；打开抽屉时把当前 Tab 的已生效条件回填到该 Tab 的草稿（保留原"打开回显已生效条件"语义，且各 Tab 草稿互不覆盖，切 Tab 后重开抽屉仍能回显本 Tab 填过的未生效草稿）；
- 角标 `drawerFilterCount` 只统计当前 Tab 的已生效条件数；
- 项目切换清空模块筛选、切换服务重置（`resetForServerSwitch`）同步改为按 Tab 分组重置。

## 变更文件

- `app/src/components/home/panel-case.vue`：筛选状态按 Tab 隔离（唯一代码变更）。
- `web/public/docs/mobile_app.md`：用例执行说明补充"三个 Tab 的筛选条件相互独立"。
- `web/public/docs/updates/2026-11-14-app-case-filter-tab-isolation.md`：本变更记录。
- `web/public/docs/updates/history.md`：同步更新记录索引。

## 验证

- `npm run build:h5` 构建通过（App H5 产物编译无错误）。
- 逻辑核对：报告 Tab 设筛选 → 切用例 Tab，角标为 0、抽屉为空、查询不带报告 Tab 条件；反向同理。

## 部署

- ⚠️ App 重新打包生效（uni-app 全端产物）。
