# Agent 选择公共组件化与在线排序

## 背景

此前全项目没有任何公共的 Agent 选择组件，各页面（门店配置、Web 用例、桌面用例、工单、旧用例域）的"执行 Agent / 客户机"下拉全是各自实现的裸 `el-select`，共 16 处、三套数据加载逻辑（配置任务模块级 `useAgentOptions`、工单 `useOptions().loadAgentOptions`、各页面自己调 `getAllAgent`）。仅门店配置的资源上传页做了在线过滤，其余位置选了离线 Agent 只能在执行失败时才发现；且下拉内不展示在线状态或仅个别页面展示。

## 改动内容

### 新增公共组件

- `web/src/components/common/AgentSelect.vue`：统一的 Agent 选择下拉。
  - 数据来源：全局单例 `useAgentOptions`，一次请求全站共享（30 秒内复用缓存），下拉展开时自动按需刷新（超过 30 秒才重取），保证在线状态尽量新鲜。
  - 排序：在线 Agent 排前面（组内按名称中文排序），离线排后面；每个选项右侧渲染"在线/离线"状态标记（绿/红）。
  - Props：
    - `value-type`：`agentId`（默认，录制/回放/Web 用例/桌面用例链路）或 `agentCode`（配置任务/工单链路）；
    - `only-online`：离线 Agent 置灰不可选（录制、资源上传等必须在线的场景）；
    - `placeholder` / `clearable` / `disabled` / `width`：常规透传。
  - 值归一：清空时按 value-type 归一为 `undefined`，避免空串提交后端。
- `web/src/components/common/useAgentOptions.js`：全局单例 composable，导出 `useAgentOptions()`（需要列表引用时）和具名 `ensureAgentOptions(force)`（只触发刷新时，如弹窗打开）。

### 替换的 17 处下拉

门店配置（configuration-task）：
- `TaskTab.vue` 任务编辑（agentCode）
- `RunConfirmDialog.vue` 运行确认（agentCode，弹窗打开时强制刷新列表）
- `ScheduleDialog.vue` 定时配置（agentCode，同上）
- `RecordingDialog.vue` 独立录制（agentId，`only-online`，原来无在线过滤）
- `resource/index.vue` 资源查询筛选 + 上传目标（agentCode，上传保持原有"仅在线"强过滤）

Web 用例（webcase，选项经 context 对象分发，`index.vue` 的 `agentOptions` ref 与 `getAllAgent` 加载一并删除）：
- `RunDialogs.vue` 运行（agentId）
- `RecordingLiveDialogs.vue` 录制（agentId，`only-online`）
- `RecordingActionDialogs.vue` 转模板/回放（agentId）

公共 web-recording：
- `WebRecordingReplayDialog.vue` 回放弹窗（agentId；删除 `agentOptions` prop，改组件内自取）

桌面用例（desktopcase，`index.vue` 的加载逻辑一并删除）：
- 运行（agentId）、录制（agentId，`only-online`）、回放（agentId）

工单（ticket）：
- `TicketDetailWithList.vue` AI 分析弹窗（agentCode）
- `TicketDetailCollabTab.vue` 沟通页消息（agentCode）
- `LogPullConfigFields.vue` 日志拉取配置块（agentCode；删除 `agent-options` prop，5 个调用方同步清理）
- `logPullRecord/index.vue` 日志拉取记录补录弹窗（经 LogPullConfigFields，本地加载逻辑删除）
- `syncAutomation/index.vue` 同步自动化 Agent 编码配置（agentCode，本地加载逻辑删除）

旧用例域：
- `debug_component.vue` 调试转发客户机（agentId）
- `run_dialog.vue` 仅删除死代码（`getAllAgent`/`allAgent` 从未用于渲染）
- `run-config.vue` 转发配置"客户机"下拉（agentId；覆盖用例管理执行确认、测试套件执行、执行计划 qtr/job 配置页三条链路）

### 删除的旧加载逻辑

- `web/src/views/hrm/configuration-task/composables/useAgentOptions.js`：整文件删除（被全局版取代）。
- `recordingOptions.js` 的 `listAgentsForRecording()`：删除（唯一调用方已改）。
- 工单 `useOptions.js` 的 `agentOptions`/`loadAgentOptions`：删除。
- `webcase/index.vue`、`desktopcase/index.vue` 的 `getAllAgent` 加载与 `agentOptions` ref：删除。
- `webcase/utils/shared.js` 与 `components/hrm/case/webcase/utils/shared.js` 的 `normalizeAgentOption`：已无调用方，暂保留（工具集合，避免误伤后续引用）。

## 部署与验证

- 纯前端改动，部署须重建前端 dist（`cd web && npm run build:prod`）。
- 构建验证：`vite build` 通过（45.86s，无 error）。
- 后端 `/qtr/agent/list` 接口未改动，`status` 字段（1=离线、2=在线）原本就返回。

## 注意事项

- 各场景的"仅在线"策略收敛为组件 prop：录制、资源上传强制在线；运行、定时、AI Agent、回放允许选择离线（可预配置，选了离线的选项有红色"离线"标记提示）。
- 运行确认/定时配置弹窗打开时会强制刷新一次 Agent 列表，在线状态比改动前更及时。
