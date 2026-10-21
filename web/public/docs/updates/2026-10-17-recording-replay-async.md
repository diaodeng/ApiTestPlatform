# 2026-10-17 录制回放异步化：回放执行记录落库

## 变更主题

录制回放从「同步长请求」改造为「异步两段式」：提交回放只负责创建执行记录并立即返回，真正的执行由 Agent 后台进行，进度与结果通过既有 web_run_* 事件实时回流到执行记录。彻底解决多步录制回放必然超时、失败无提示、无任何执行留档的问题。

## 具体变化

1. **执行记录表扩展**（`hrm_web_case_run`）：
   - `web_case_id` 改为可空（录制回放记录可能不关联用例）；
   - 新增 `recording_id` 列 + 索引（指向来源录制会话，用例执行记录为空）；
   - 部署 SQL：`server/sql/20261017_web_case_run_recording_replay.sql`（需手动执行）。
2. **回放接口语义变化**（`POST /hrm/web-case/recording/replay`）：
   - 旧：同步等待 Agent 跑完，返回最终结果（多步必超时）；
   - 新：创建 `trigger_type=recording_replay` 的执行记录后立即返回 `webCaseRunId`；后台任务下发执行命令，下发失败直接把记录置为失败终态（独立数据库会话，不覆盖事件已写入的终态）。
3. **事件推进**：Agent 的 `web_run_step/status/finished/error` 事件按 `webCaseRunId` 回流，经既有事件路由（配置任务处理器未命中后回退 Web 用例链路）实时推进回放执行记录。
4. **前端**：
   - 回放弹窗提交后提示「回放已开始」并关闭，不再同步等待结果；
   - 执行记录列表（RunTab）：录制回放记录展示录制会话名（用例名称列）、触发方式列显示「录制回放」标签；结果载荷兼容列表行 `resultJson` 字符串与详情行 `result` 对象两种形态；
   - 公共回放弹窗（`WebRecordingReplayDialog`）新增 `replay-started` 事件供页面联动刷新。

## 顺带修复

- `web_run_error` 事件分支引用未定义变量 `run_success`（HEAD 既有 bug），error 事件到达时会抛 UnboundLocalError 导致记录无法收敛失败终态；已修为失败事件不做定位回学。
- 同步执行链路的定位回学/元素候选记录对 `detail` 判空（录制回放复用该链路时无关联用例不再报错）。

## 涉及文件

- 后端：`module_hrm/entity/do/web_case_do.py`、`module_hrm/entity/vo/web_case_vo.py`、`module_hrm/dao/web_case_dao.py`、`module_hrm/service/web_case_service.py`、`module_hrm/controller/web_case_controller.py`
- 前端：`web/src/components/web-recording/WebRecordingReplayDialog.vue`、`web/src/views/hrm/webcase/components/RunTab.vue`、`web/src/views/hrm/webcase/composables/useRecordingManager.js`、`web/src/views/hrm/webcase/index.vue`、`web/src/views/hrm/configuration-task/index.vue`
- SQL：`server/sql/20261017_web_case_run_recording_replay.sql`
- 测试：`server/tests/test_web_recording_replay_async.py`（5 用例）

## 注意事项

- 部署时需手动执行 `20261017_web_case_run_recording_replay.sql`（web_case_id 改可空 + 加 recording_id 列与索引），否则回放提交会因数据库列不存在失败。
- 回放执行记录的删除/停止/取消复用既有执行记录接口，无需额外操作。
