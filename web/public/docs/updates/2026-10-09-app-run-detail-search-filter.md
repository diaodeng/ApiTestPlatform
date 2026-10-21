# 2026-10-09 App 用例执行明细搜索筛选（名称/ID/状态/时间范围 + 执行ID/执行方式）

## 变更内容

App 执行明细页（报告执行明细与用例执行历史共用 `app/src/pages/case/report.vue`）顶部新增搜索筛选卡，条件按入口模式区分：

**通用条件（两种入口均有）：**

1. **名称模糊搜索**：按用例名（runName）模糊匹配（后端 LIKE %xxx%）；
2. **明细 ID 精确搜索**：按执行明细 detailId 精确匹配；
3. **状态筛选**：下拉选择执行状态（成功/失败/跳过/取消/标记失败/标记成功/警告/错误/执行中），默认"全部状态"；
4. **时间范围**：开始/结束日期选择器，按执行开始时间（run_start_time）日闭区间过滤（开始日 00:00:00 ~ 结束日 23:59:59），支持只填单边。

**模式专属条件（同日二轮追加）：**

5. **报告执行明细专属——执行 ID**：按 runId（用例/接口 ID）精确搜索，用于在大报告中定位某个用例的全部明细；对应后端 reportId 分支已有的 run_id 筛选（**后端无需改动**）。
6. **用例执行历史专属——执行方式**：按 runType 筛选（CaseRun=1/ModelRun=2/SuiteRun=4/ProjectRun=8/Api=16/CaseDebug=32，与 web 端字典 hrm_run_way 同款取值）；对应后端 runId 分支已有的 run_type 筛选（**后端无需改动**）。报告执行明细不提供该筛选（后端 reportId 分支未实现 run_type，前端也不渲染该 chip）。
   - 实现口径：报告模式传 runId 精确条件、不传 runType；历史模式传 runType、不传 runId 条件（runId 已作为入口必传参数）。

交互：输入态与生效态分离（点「搜索/查询」才应用，避免输入过程反复触发查询）；「重置」清空全部条件并恢复查询；筛选后回到第一页，翻页（上拉加载）沿用当前生效条件；下拉刷新同样携带筛选条件。

## 交互重构（同日三轮，对齐工单列表筛选交互）

按用户反馈把平铺筛选卡改为工单列表同款 chip 交互：

- **顶部一行**：名称搜索框（圆角、带清空按钮）+「执行方式」chip +「状态」chip +「更多筛选」入口；报告与历史两种入口同构。
- **chip 单选弹层**：状态与执行方式改为底部弹层单选（对齐用例列表项目筛选弹层），未选时显示"状态"/"执行方式"文案，选中后显示所选名称并蓝色高亮，**选择即生效并关闭弹层**。
- **更多筛选抽屉（默认收起）**：低频条件统一收口——明细ID、执行ID（仅报告入口）、时间范围；入口角标显示抽屉内已生效条件数（对齐工单列表「筛选·N」）；抽屉内「查询」生效、「重置」清空。
- 交互语义变化：状态/执行方式从"点搜索才生效"改为"即选即查"；抽屉内条件保持点「查询」生效。

## 后端配套改动（必须，否则 ID/时间筛选不生效）

`/hrm/runner/runHistoryList` 的查询模型原本只有 reportId/runId/runName/status/onlySelf 参与筛选，
detailId 与时间范围字段虽在模型中存在但 DAO 未实现。本次补齐：

- `server/module_hrm/entity/vo/run_detail_vo.py`：`RunDetailQueryModel` 新增
  `detail_begin_time`/`detail_end_time`（camelCase 别名 `detailBeginTime`/`detailEndTime`，YYYY-MM-DD 字符串）；
  model_validator 归一化空字符串（detailId/时间参数空串转 None，避免误当 0 或解析报错）。
  > 命名说明：未复用通用 QueryModel 的 begin_time/end_time，避免与未来其他时间口径（如创建时间）冲突，
  > 明确语义为"明细执行开始时间"。
- `server/module_hrm/dao/run_detail_dao.py`：`_filter_handle` 补 `detail_id` 精确筛选、
  `run_start_time` 时间范围筛选（strptime 解析失败记录 warning 并忽略时间条件，不抛 500）；
  两种模式（reportId 分支 / runId 分支）均生效。

## 接口契约（GET /hrm/runner/runHistoryList 新增可选参数）

| 参数 | 类型 | 说明 |
| --- | --- | --- |
| detailId | string/int | 明细 ID 精确匹配，空串视为未传 |
| detailBeginTime | string | 开始日期 YYYY-MM-DD，按 runStartTime >= 当日 00:00:00 |
| detailEndTime | string | 结束日期 YYYY-MM-DD，按 runStartTime <= 当日 23:59:59 |

web 端如需同款筛选可直接传以上参数（模型层已生效，web 端本次未改 UI）。

## 涉及文件

- `server/module_hrm/entity/vo/run_detail_vo.py`
- `server/module_hrm/dao/run_detail_dao.py`
- `app/src/pages/case/report.vue`（筛选卡 UI + 搜索状态管理，二轮追加执行ID/执行方式）
- `app/src/constants/index.js`（新增 CASE_RUN_TYPE_OPTIONS 执行方式枚举）
- `app/src/api/case.js`（listRunHistory 注释同步）
- `web/public/docs/mobile_app.md`（用户说明 + FAQ）

## 验证结果

- `uv run ruff check`：改动文件通过（run_detail_vo.py 存在两条存量 UP035 提示，为历史代码非本次引入）。
- 离线模型验证：`RunDetailQueryModel` 空串归一化、detailId 字符串数字解析正常；
  SQLite 内存库编译 `_filter_handle` 生成 SQL，逐项确认含 `detail_id =`、`run_name LIKE`、
  `run_start_time >=`/`<=`、`status =`、`run_id =` 条件。
- App `npm run build:h5` 构建通过（chip 重构后复验通过）。
- 未做连库真跑（需 dev 环境）；时间筛选为 run_start_time 单列过滤，联合索引
  idx_report_detail/idx_case_detail 均含该列，大报告量下可走索引。

## 剩余风险

- runHistoryList 在 reportId 分支的排序是正序（run_start_time 升序，历史行为），筛选后新结果出现在列表尾部，与搜索直觉相反——本次保持原行为未动，如需改倒序建议单独确认（影响 web 端现有页面）。
- App 端为纯展示筛选，未做防抖（点击触发），输入法回车与「搜索」按钮均直接查询。
