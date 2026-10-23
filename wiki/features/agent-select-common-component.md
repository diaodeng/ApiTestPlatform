# Agent 选择公共组件化（AgentSelect）

日期：2026-10-23

## 背景

全项目"执行 Agent / 客户机"下拉此前共 17 处、分布在门店配置（configuration-task）、Web 用例（webcase）、桌面用例（desktopcase）、工单（ticket）、旧用例域（components/hrm/common），全部是各页面手写的裸 `el-select`，存在三类问题：

1. **状态不可见**：多数下拉不展示 Agent 在线状态，选了离线 Agent 只能在执行失败时才发现；
2. **加载逻辑三套**：configuration-task 模块级 `useAgentOptions`（每页面模块单例）、工单 `useOptions().loadAgentOptions`、各页面自己 `getAllAgent`，同一页面可能重复请求 `/qtr/agent/list`；
3. **口径漂移**：label 格式三种（`名称 [code]` / 纯名称 / `code（离线）`），value 语义两种（agentId vs agentCode），仅资源上传页做了在线过滤。

## 方案

### 公共组件

- `web/src/components/common/AgentSelect.vue`：统一下拉。
  - 排序：在线（status=2）排前、离线排后，组内按显示名中文排序；选项右侧渲染"在线/离线"文字标记。
  - `value-type` prop 解决 value 语义分裂：`agentId`（录制/回放/用例链路，默认）与 `agentCode`（配置任务/工单链路）。
  - `only-online` prop 收敛"仅在线"策略：录制、资源上传强制在线（离线项置灰）；运行/定时/回放/AI Agent 允许选离线（可预配置，红色标记提示）。
  - 清空时值归一为 `undefined`（el-select 默认给空串），防止空串提交后端。
- `web/src/components/common/useAgentOptions.js`：全局模块级单例。全站共享一份列表与 loading；30 秒缓存窗，下拉展开（`visible-change`）时超过窗口才重取；具名导出 `ensureAgentOptions(force)` 供弹窗打开时强制刷新（RunConfirmDialog/ScheduleDialog 用）。

### 关键决策

- **数据加载收敛到组件内部**：调用方不再传 `agent-options` 数组。这使一批 prop 链（webcase 三弹窗的 context 分发、RecordingDialog/WebRecordingReplayDialog/LogPullConfigFields 的 agentOptions prop）整体消失，是本次清理死代码的主要来源。
- **run-config.vue 转发"客户机"同日追补纳入**：初次交付时以语义差异为由暂缓，复核后确认其数据源/交互与执行选择完全同构（同 `/qtr/agent/list`、同 agentId、可清空），已替换并统一口径；该组件被用例管理执行确认（hrm/case → run_dialog）、测试套件执行（qtr/suite → run_dialog）、执行计划配置页（qtr/job → run-config）三条链路复用，一处替换全覆盖。
- **normalizeAgentOption 保留**：两份 shared.js 里的该函数已无调用方，但属于共享工具集合，按最小改动原则暂不删除。
- 后端零改动：`/qtr/agent/list` 本就返回 `status`（1=离线/2=在线）。

## 替换清单（17 处）

| 域 | 文件 | value | only-online |
|---|---|---|---|
| 配置任务 | TaskTab / RunConfirmDialog / ScheduleDialog | agentCode | 否（弹窗开时 force 刷新） |
| 配置任务 | RecordingDialog | agentId | 是 |
| 配置任务 | resource/index.vue（筛选+上传） | agentCode | 上传是 |
| Web 用例 | RunDialogs / RecordingActionDialogs | agentId | 否 |
| Web 用例 | RecordingLiveDialogs | agentId | 是 |
| web-recording | WebRecordingReplayDialog | agentId | 否 |
| 桌面用例 | index.vue 运行/录制/回放 | agentId | 录制是 |
| 工单 | TicketDetailWithList / CollabTab / syncAutomation | agentCode | 否 |
| 工单 | LogPullConfigFields（含 logPullRecord 调用方） | agentCode | 否 |
| 旧用例域 | debug_component / run-config（转发客户机） | agentId | 否 |

## 删除的旧逻辑

- `configuration-task/composables/useAgentOptions.js`（整文件）
- `recordingOptions.js` 的 `listAgentsForRecording`
- 工单 `useOptions.js` 的 agentOptions/loadAgentOptions
- `webcase/index.vue`、`desktopcase/index.vue` 的 getAllAgent 加载链
- `syncAutomation/index.vue`、`logPullRecord/index.vue` 的本地 agent 加载
- `run_dialog.vue` 的死代码 getAllAgent/allAgent（从未用于渲染）

## 验证与部署

- `vite build` 生产构建通过。
- 纯前端改动，部署重建 dist 即可；后端无契约变更。
