# 2026-10-18 配置任务草稿调试运行（含按阶段试跑、分组视图）

## 变更背景

草稿版本此前不能发起运行（`task_run_service` 强制要求 PUBLISHED），而发布后版本不可变，导致录制转模板后的每轮调试都必须走「复制新版本 → 编辑 → 发布 → 运行」，元素定位反复调整时版本号被调试垃圾刷爆。录制回放解决不了这个问题：它回放的是原始录制事件，版本里改过的定位器、变量、断言它都感知不到。

二期（同日）补充**按阶段试跑**：流程较长时只调试某个阶段，不必跑完前面阶段。单步试跑明确不做——单步强依赖上一步的页面状态（登录、导航、前置表单），无可靠执行前提。

三期（同日）补充**阶段顺序同步重排步骤 + 编辑页分组视图 + 删阶段可选删步骤 + 试跑阶段改下拉**：修复"重排阶段只改 stage_order、执行顺序不变"的语义缺口；编辑页按"阶段块 + 未分组步骤"分组展示，步骤和阶段并存于同一条执行序列。

## 变更内容

### 草稿调试运行（trigger_type=debug）

- 运行创建模型 `TaskRunCreateModel` 新增 `debugRun` 开关：显式传入且版本为 `DRAFT` 时允许运行草稿，`trigger_type` 由模型校验器强制归一为 `debug`（防止伪造成 manual 混入正式记录）；非调试运行（manual/scheduler）仍要求 PUBLISHED，定时与重跑链路行为不变。
- 调试运行创建时把草稿当时的 `steps_json` 冻结进新列 `configuration_task_run.steps_snapshot_json`——草稿后续还会编辑，正式运行靠版本不可变保证可追溯，调试运行必须自持快照才能还原"当时到底跑了什么"。
- 运行详情响应新增 `stepsSnapshot` 字段（仅调试运行非空）；运行列表接口支持 `triggerType` 筛选。

### 草稿删除级联清理

- 删除草稿版本时，其调试运行记录、运行阶段快照（`task_run_stage`）和产物引用（`task_artifact`）一并级联删除；存在正式运行记录（manual/scheduler）的草稿仍拒绝删除，保留正式执行追溯。
- DAO 新增：`list_debug_run_ids_by_version` / `delete_runs` / `count_runs_by_version_and_trigger` / `delete_run_stages` / `delete_artifacts_by_run_ids`。

### 按阶段试跑（二期，2026-10-18 当日补充）

- `TaskRunCreateModel` 新增 `onlyStageKeys`（stage_key 数组，去空白去重，最多 20 个）：仅调试运行可用，正式运行传该字段直接拒绝；key 不存在或版本未切分阶段时报错（不静默全量）。
- `_prepare_run` 新增 `_filter_steps_and_stages_by_stage_keys`：把"步骤列表 + 阶段定义"统一裁剪为生效集合，下游环节（步骤快照冻结、运行阶段快照、凭证 seed 合并、证据计划、run_case 下发消息）全部消费生效值，一处裁剪全链路一致。
- `snapshot_run_stages` 支持外部传入生效阶段定义与步骤文本（`stage_definitions`/`steps_text`），未传时行为与既有调用方完全兼容；运行阶段的 `step_range_json` 统一按 stepId 重算到生效步骤列表的位置（阶段试跑后步骤索引口径变化，不能沿用版本全量索引）。
- 前端调试选项弹窗：草稿有阶段切分时提供"全部阶段 / 按阶段试跑"选择与阶段勾选（显示阶段名、模式、步骤数）；未切分阶段时提示全量执行。
- 已知边界：只执行选中阶段时页面状态从起始 URL 自然到达，跳过的前置阶段可能造成定位差异（用户文档已提示）。

### 调试入口复用运行确认弹窗 + 版本列表调试按钮（2026-10-18 补丁二）

- 用户反馈后重构：调试运行不再维护独立的参数表单，**复用 RunConfirmDialog**（正式运行确认弹窗），通过 `debugVersion` prop 进入调试模式——标题/提示/按钮切换为调试语义、版本固定为传入草稿、增加"试跑范围"（全部/按阶段勾选）、失败策略默认"继续执行"、提交 `debugRun` 与 `onlyStageKeys`；其余运行参数（Agent/浏览器/无头/手动登录/步骤超时/应用方式/回写凭证/强制刷新登录态/超时）与正式运行完全同源，后续新增参数自动对调试生效，消除两份表单的漂移。
- 版本管理列表 DRAFT 行新增「调试」按钮：不打开编辑器直接对草稿已保存内容发起调试；编辑器内「保存并调试运行」改为"先保存→打开同一弹窗"。
- 删除 VersionDrawer 自建的调试参数表单与阶段选项状态。

### 调试选项弹窗补充运行参数（2026-10-18 补丁）

- 初版调试弹窗只有阶段勾选，缺少运行参数（Agent/浏览器/无头/手动登录/失败策略/回写凭证/强制刷新登录态/超时），导致换 Agent 调试或需要重新登录的场景无法执行。已补齐，字段与正式运行确认弹窗（RunConfirmDialog）对齐；失败策略默认"继续执行"（调试心智），其余默认值与正式运行一致。
- 运行参数在弹窗关闭后保留上次输入，便于连续调试；Agent 选项复用模块级单例 useAgentOptions。

### 前端

- 版本编辑弹窗（VersionDrawer）底部新增「保存并调试运行」按钮（仅草稿显示）：保存草稿 → 二次确认（提示真实执行、WRITE 仍需审批）→ 发起 `debugRun` 运行（默认失败继续策略），成功后切到运行记录 Tab。
- 运行记录 Tab 新增"类型"筛选（手动运行/定时调度/调试），类型列调试记录显示"调试"标签；调试记录不支持"重跑"（草稿可能已变化，提示回编辑器重新调试）。
- 运行详情抽屉触发方式对调试运行显示标签，并新增「运行步骤快照」Tab（仅调试运行显示）。

### 阶段顺序同步重排步骤 + 分组视图（三期，2026-10-18 当日）

- **语义修复**：此前重排阶段只写 `stage_order`，`steps_json` 顺序不动，而实际执行顺序就是 steps 数组顺序——阶段重排实际没生效。现保存阶段切分与重排阶段（`reorderSteps=true`）都会同步重排 steps_json。
- 重排算法（`_reorder_steps_by_stages`，两遍"单元切分"法）：序列切成 头部未分组步骤 + 交替的 [阶段块, 尾随未分组步骤] 单元；块移动时尾随间隙跟随其前方块。例：`s1|A(s2)|s3|B(s4,s5)` 重排 B,A → `s1,s4,s5,s2,s3`；原顺序不变时输出恒等（幂等）。
- `StageSplitRuleModel` 新增 `removed_step_ids`：删除阶段时可选连带删除阶段内步骤（前端删阶段确认框"仅解除归属/同时删除步骤"二选一，仍被其他阶段引用的步骤前端排除不误删，后端再校验存在性）；保存切分时统一从 steps_json 移除并按新阶段顺序重排。
- 编辑页分组视图（VersionDrawer）：编辑弹窗步骤区顶部按阶段顺序显示阶段块（阶段名/模式/步骤数/动作概要），下方"未分组步骤"表格（WebStepEditor）只编辑阶段之外的步骤；保存时前端把阶段内步骤拼回提交完整 steps_json（顺序以后端重排为准，前端保证不丢步骤）。无阶段切分的版本显示与旧视图一致。
- 调试弹窗"选择阶段"从平铺 checkbox 改为多选下拉（filterable + collapse-tags）。

### 数据库

- 新增迁移脚本 `server/sql/20261018_configuration_task_run_steps_snapshot.sql`：`configuration_task_run` 补 `steps_snapshot_json` 列（存量无需回填，已有环境需执行一次）。

## 关键决策

- WRITE 阶段审批闸门在调试运行中照常生效：定位 WRITE 步骤的元素同样需要调试，但绝不能因为调试绕过审批。
- 调试运行默认失败策略为 continue：一轮试跑能看到所有定位失败点，符合调试心智；正式运行默认 stop 不变。
- 调试记录落库保留（而非不落库）：落库才能看清上次调试失败在哪一步；通过标签 + 筛选 + 随草稿级联删除控制其生命周期。
- 单步试跑不做：单步强依赖上一步的页面状态（登录、导航、前置表单），"只跑第 N 步"在无头浏览器里没有可靠前提；"失败继续"策略已能达到同等调试效果。

## 涉及文件

- `server/modules/configuration_task/entity/do/task_run_do.py`（steps_snapshot_json 列）
- `server/modules/configuration_task/entity/vo/task_vo.py`（debugRun/stepsSnapshot/triggerType 筛选/onlyStageKeys）
- `server/modules/configuration_task/service/task_run_service.py`（DRAFT 放行 + 快照冻结 + 列表筛选 + 按阶段裁剪）
- `server/modules/configuration_task/service/stage_service.py`（snapshot_run_stages 生效入参 + step_range 重算）
- `server/modules/configuration_task/service/version_lifecycle_service.py`（草稿删除级联调试运行）
- `server/modules/configuration_task/dao/task_dao.py`、`dao/stage_artifact_dao.py`（级联删除 DAO）
- `server/modules/configuration_task/controller/task_controller.py`（triggerType 筛选透传）
- `web/src/views/hrm/configuration-task/components/VersionDrawer.vue`（保存并调试运行）
- `web/src/views/hrm/configuration-task/components/RunRecordTab.vue`（类型筛选/标签/重跑限制）
- `web/src/views/hrm/configuration-task/components/RunDetailDrawer.vue`（调试标签 + 步骤快照 Tab）
- `web/src/views/hrm/configuration-task/index.vue`（debug-run-started 联动）
- 用户说明：`web/public/docs/configuration-task.md`
