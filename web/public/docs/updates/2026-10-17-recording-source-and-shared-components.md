# 2026-10-17 录制来源区分与公共录制组件（一期）

## 背景

门店配置任务与 Web 用例管理共用同一套录制链路（`hrm_web_recording_session`），但录制记录列表只在「测试管理 → Web测试管理」提供，两类录制混在一个表格中且无法区分（此前只能靠 `web_case_id` 是否为空猜测，但用例录制也可以不关联用例）。配置任务侧的「录制转模板」「从录制追加阶段」下拉同样混列两类录制，容易误选。

本期按已批准的方案实施来源区分（不动表主体、不加第二张表），并把录制列表/详情/回放抽成公共组件供两个页面共用。回放记录落库（二期）本期未做。

## 变更内容

### 后端

| 文件 | 修改 |
|---|---|
| `server/module_hrm/entity/do/web_case_do.py` | `HrmWebRecordingSession` 新增 `source` 列（varchar(32)，默认 `web_case`） |
| `server/sql/20261017_web_recording_source.sql` | 迁移 SQL：补列 + `(source, status)` 索引（已有环境需手动执行一次） |
| `server/module_hrm/entity/vo/web_case_vo.py` | 启动请求模型、会话模型、查询模型加 `source` 字段 |
| `server/module_hrm/service/web_case_service.py` | 启动录制时按白名单归一 source 并落库；详情模型透出 source |
| `server/module_hrm/dao/web_case_dao.py` | 录制列表按 source 白名单筛选（非法值兜底为不过滤） |
| `server/tests/test_web_recording_source.py` | 新增 5 个回归测试（默认值/筛选/兜底） |

### 前端

| 文件 | 修改 |
|---|---|
| `web/src/components/web-recording/WebRecordingTable.vue` | **新增**公共录制列表组件：来源筛选/来源列/用例列/动作列均可按 props 开关；用例专属动作走 `extra-actions` 插槽 |
| `web/src/components/web-recording/recordingSource.js` | **新增**来源枚举与展示配置（后端白名单对齐） |
| `web/src/components/web-recording/useWebRecordingDetail.js` | **新增**公共详情加载组合函数（加载+3 秒轮询+终态收敛） |
| `web/src/components/web-recording/WebRecordingDetailDrawer.vue` | **新增**公共录制详情抽屉（步骤预览/原始事件/原始 JSON 三 Tab） |
| `web/src/components/web-recording/WebRecordingReplayDialog.vue` | **新增**公共回放弹窗（最小回放表单 + 结果展示 + 失败提示） |
| `web/src/views/hrm/webcase/components/RecordingTab.vue` | 改为薄壳：复用公共表格 + 注入用例专属动作（回放/保存新用例），对外 emit 与 expose 不变 |
| `web/src/views/hrm/webcase/composables/useRecordingManager.js` | 用例页启动录制传 `source=web_case` |
| `web/src/views/hrm/configuration-task/composables/useStandaloneRecording.js` | 配置任务启动录制传 `source=config_task` |
| `web/src/views/hrm/configuration-task/index.vue` | 新增「录制记录」Tab（公共表格，默认 `config_task`，无用例列/用例筛选，动作只留通用项+回放插槽），接入公共详情抽屉与回放弹窗 |
| `web/src/views/hrm/configuration-task/components/ConvertDialog.vue` | 录制下拉默认只列配置录制；新增「包含用例录制」开关；用例录制选项带 `[用例]` 后缀 |
| `web/src/views/hrm/configuration-task/components/StageEditor.vue` | 同上（从录制追加阶段入口） |

### 语义约定

- 来源只在**列表筛选与展示**层起作用，不影响录制/回放/转模板/凭证回写任何执行链路；后端转换接口不校验来源。
- 非法 source 值（写入与查询两端）一律兜底为 `web_case`/不过滤，避免脏参数清空列表。
- 配置任务页的转模板下拉默认收敛为配置录制是**减少误选**而非限制：勾选「包含用例录制」后可引用通用用例录制（合法场景），选项带 `[用例]` 标注。

## 验证

- 后端：新增 `test_web_recording_source.py` 5 用例通过；既有 recording_segments/run_domain/writeback 套件 25 用例无回归。
- 前端：`vite build` 通过。
- 自查：DAO 白名单过滤（含脏参数兜底）在 SQLite 上验证通过；`RecordingTab` 对外 expose 的 7 个方法与 index.vue 调用点逐一核对兼容。
- 未执行项：dev/prod 库执行迁移 SQL（dev 库 192.168.100.12 不可达；部署时需在对应环境跑 `server/sql/20261017_web_recording_source.sql`，**未执行前列表接口传 source 筛选会报 Unknown column**，不传 source 则不受影响）；浏览器端两页面的真机回归。

## 剩余风险与后续

- 存量配置期录制会被标为 `web_case`（按方案接受；在配置任务页切「全部来源」或勾选「包含用例录制」仍可见可选）。
- 回放记录落库（`hrm_web_case_run` 加 `recording_id` + 回放异步化）为二期内容，本期回放仍是同步请求。
- `useRecordingManager` 仍是 1154 行大文件，本期只做了「列表薄壳化 + 公共详情/回放组件」，未做内部拆分。
