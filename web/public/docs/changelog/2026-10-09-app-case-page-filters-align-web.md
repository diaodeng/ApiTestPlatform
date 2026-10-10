# 2026-10-09 App 用例执行页列表筛选对齐 web 端（默认收起）

## 变更内容

App 用例执行页（`app/src/pages/case/index.vue`）三个 Tab 的筛选项对齐 web 端对应列表，低频项默认收起在「筛选」抽屉中（交互沿用本日已落地的工单列表同款 chip 交互）：

| Tab | 搜索框（常驻） | chip（常驻） | 抽屉内（默认收起） | 后端支持 |
| --- | --- | --- | --- | --- |
| API用例 | 用例名称模糊 | 项目（原有，保留在外）、仅自己（**默认选中**，点按切换） | 用例ID（精确）、所属模块（项目联动）、状态 | `/hrm/case/list`：caseId/caseName(like)/projectId/moduleId/status/onlySelf 均支持（case_dao.get_case_list） |
| 测试套件 | 套件名称模糊 | — | 状态 | `/qtr/suite/list`：suiteName(like)/status 支持（suite_dao） |
| 报告 | 报告名称模糊 | 仅自己（**默认选中**，点按切换） | 报告ID（精确）、状态 | `/hrm/report/list`：reportId/reportName(like)/status/onlySelf 支持（report_dao.get_list） |

- web 端对照：用例列表 `case-table-query.vue`（项目/模块/ID/名称/状态/仅自己，onlySelf 默认 true）、套件列表（名称/状态，无仅自己选项）、报告列表 `report/index.vue`（报告名称/报告ID/状态/仅自己，onlySelf 默认 true）；报告查询模型虽有 projectId/moduleId 字段，但 `report_dao.get_list` 未实现该筛选，App 不提供（与 web 实际生效能力一致）。
- "仅自己"口径：与 web 端 `onlySelf = ref(true)` 一致默认选中，即点即生效；套件列表 web 端无此选项，App 不提供（套件本身按数据权限过滤）。
- 交互：抽屉内字段点选式（状态/模块 chip 点选，再点取消）；「查询」应用草稿并回第一页、「重置」清空并立即重查；入口「筛选·N」角标显示已生效条件数；翻页/下拉刷新沿用已生效条件。
- 模块联动：用例 Tab 打开抽屉且已选项目时调 `GET /hrm/module/selectModuleList?projectId=`（与 web selectModulList 同接口，权限 `hrm:project:list`，与项目下拉一致）；切换项目时清空已选模块，避免残留失效条件。
- 空态文案：任一筛选生效后空列表显示"没有符合条件的数据"。

## 涉及文件

- `app/src/pages/case/index.vue`（筛选 chip + 抽屉 + 草稿/生效状态 + 三个 fetch 接入）
- `app/src/api/case.js`（新增 `listModuleOptions`）
- `web/public/docs/mobile_app.md`（用例/套件/报告 Tab 筛选说明）

## 验证结果

- 后端筛选字段逐一核对源码确认支持（case_dao/suite_dao/report_dao），**无后端改动**。
- App `npm run build:h5` 构建通过。
- 未做浏览器/真机实测；模块下拉在未选项目时不下发（web 同款行为：模块选项依赖项目）。

## 剩余风险

- 用例 Tab 未选项目时抽屉不显示模块字段下拉数据（当前实现：仅已选项目才拉模块选项；未选项目时模块区显示"该项目下无模块"提示）——web 端是可选项目后按项目过滤，若需要"不选项目也能看全部模块"需要后端支持空 projectId 查询，本次未做。
- 报告 Tab 轮询静默刷新沿用筛选条件（fetchReports 内已携带），行为一致。
