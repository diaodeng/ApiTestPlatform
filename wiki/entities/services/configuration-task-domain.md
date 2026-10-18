---
title: 门店配置任务域设计
type: entity
entity_category: service
source_type: design
canonical: true
knowledge_state: current
confidence: medium
freshness: 2026-10-18
created: 2026-09-18
updated: 2026-10-18
related_files:
  - server/module_hrm/controller/web_case_controller.py
  - server/module_hrm/service/web_case_service.py
  - server/module_hrm/entity/do/web_case_do.py
  - client_new/services/web_test_service.py
  - client_new/services/playwright_browser_runtime.py
  - server/module_qtr/service/agent_service.py
---

# 门店配置任务域设计

## 定位

门店配置任务用于把“按商家、门店和环境执行一组配置 SOP，并留下截图、日志和输入文件版本”的实施工作结构化。它不是普通 Web 测试用例的别名，也不是一段可以无限扩大的录制脚本。

本页是配置任务运行域的领域设计。当前第一期已上线任务定义、任务版本快照（含输入资源绑定）、运行实例创建与 Agent 执行、阶段编排与审批流、显式 `capture_screenshot` 步骤、证据类型与阶段策略字段、Agent-local 产物元数据登记和稳定 `stepId` 关联；报告归档和 artifact 级 preview/download 也已提供。证据包生成、查询和下载仍未上线。

```mermaid
graph TD
  A[门店配置任务] --> B[任务版本]
  B --> C[阶段编排]
  C --> D[Web 操作模板]
  C --> E[输入资源快照]
  C --> F[审批与证据策略]
  B --> G[配置任务运行]
  G --> H[Agent 执行器]
  H --> I[共享 Web Runtime]
  G --> J[截图/日志/报告产物]
```

## 与普通 Web 能力的关系

现有 Web 能力继续负责“如何操作网页”：

- 录制浏览器事件；
- 将录制事件重建为 `WebStepModel`；
- Playwright 浏览器启动和上下文管理；
- 元素定位器、目标快照和定位失败信息；
- `click`、`fill`、`select_option`、等待和断言；
- 运行时变量插值；
- `credentialBindingId` 对应的浏览器凭证投影；
- Agent WebSocket 传输、取消和事件上报。

配置任务负责“为什么执行以及如何留证”：

- 商家、门店、环境和地区；
- 要执行的业务阶段；
- 任务版本和参数快照；
- 输入文件资源及版本；
- 读操作、预填、写操作和验证的边界；
- 人工确认条件；
- 截图、日志和报告策略；
- 阶段重试、失败补偿和历史追溯。

不能把配置任务直接塞入 `HrmWebCase`、`HrmWebCaseRun` 或其 `result_json`。这几类实体的生命周期、权限、输入资产和运行产物不同。

## 核心对象

| 对象 | 职责 | 是否可变 |
|---|---|---|
| 操作模板 | 固定网页动作、定位器、参数占位符和成功断言 | 发布版本不可变 |
| 配置任务 | 任务名称、商家/门店范围、负责人和权限 | 可编辑 |
| 任务版本 | 某次可执行的完整阶段、参数、文件和策略快照 | 发布后不可变 |
| 配置任务阶段 | 一个业务边界，如门店查询、促销核对或系统参数验证 | 随版本冻结 |
| 配置任务运行 | 某个版本在某个 Agent 上的一次实际执行 | 运行后只追加状态和产物 |
| 输入资源 | 任务运行使用的文件资源引用和版本 | 资源版本不可覆盖 |
| 运行产物 | 截图、日志、报告和导出文件的资源引用 | 追加，不覆盖历史 |

## 阶段类型与生产闸门

阶段按实际副作用划分：

- `READ`：查询、筛选、读取和截图，不提交业务修改；
- `PREPARE_WRITE`：打开页面并填写待提交值，但不点击最终保存或导入；
- `WRITE`：在审批通过后执行保存、导入或状态变更；
- `VERIFY`：重新查询并断言最终值，生成 After 证据。

生产写操作默认采用以下状态机：

```text
DRAFT
  -> VALIDATING
  -> READY
  -> PREVIEW
  -> WAITING_APPROVAL
  -> RUNNING
  -> VERIFYING
  -> SUCCESS / PARTIAL_SUCCESS / FAILED / CANCELLED
```

`WRITE` 阶段至少需要：

1. 校验环境、商家和门店；
2. 查询并记录修改前值；
3. 展示待修改参数和输入文件版本；
4. 保存 Before 截图；
5. 等待具有权限的用户确认；
6. 执行保存或导入；
7. 重新查询并验证；
8. 保存 After 截图；
9. 记录实际结果和异常。

点击按钮成功不等于业务配置成功，必须以页面重新查询结果或明确成功断言为准。

## 录制转换边界

现有 `HrmWebRecordingSession` 和 `HrmWebRecordingEvent` 继续作为人工操作采集数据。录制完成后，经过人工整理才能成为配置操作模板：

```text
录制会话/事件
  -> 事件重建 WebStep
  -> 标记变量、文件输入、断言和证据点
  -> 保存操作模板版本
  -> 被任务阶段引用
```

首期采用人工参数化，不要求系统自动识别所有变量。录制数据、操作模板、配置任务版本和运行实例分别保存，避免一次临时录制污染已发布任务。

### 录制来源区分（2026-10-17 起）

`HrmWebRecordingSession` 新增 `source` 列（`web_case`=用例录制 / `config_task`=配置任务录制），显式区分两类录制，替代此前"web_case_id 是否为空"的不可靠猜测。约束：

- source 只用于列表筛选与展示，不参与转换/回放/凭证回写任何执行链路；转换接口不校验来源；
- 写入与查询两端均按白名单归一，非法值兜底为 `web_case`/不过滤；
- 前端录制列表/详情/回放抽为公共组件（`web/src/components/web-recording/`），配置任务页新增「录制记录」Tab（默认只看配置录制），转模板与追加阶段下拉默认只列配置录制，勾选「包含用例录制」放开（引用通用用例录制是合法场景）。

迁移：已有环境需执行 `server/sql/20261017_web_recording_source.sql` 补列（未补列前列表接口传 source 筛选会报 Unknown column，不传不受影响）。

### 分段录制转换（2026-10-16 起）

长流程支持按阶段分段录制：`POST /configuration-tasks/templates/from-recording` 的请求体除单段 `recordingId` 外，支持 `recordings` 数组（最多 20 段），每段声明 `recordingId/stageKey/stageName/mode/markVariables/uploadFileKeys`（段内索引从 0 开始）。转换语义：

- 各段步骤按顺序拼接进同一个版本草稿（startUrl/browserName 取第一段）；
- 版本创建成功后按段边界调用 `save_version_stages` 自动生成阶段（每段一个阶段，稳定 stepId 关联）；单段形态不生成阶段，保持旧语义；
- 任一段不存在/无步骤或阶段标识重复时整体失败（版本创建前拦截，不产生半成品草稿）；自动阶段切分失败时版本草稿保留，可手工切分；
- 回放顺序执行：段间允许断点录制（关浏览器），上一段结束的页面状态即下一段起点。

### 录制追加为阶段与阶段排序（2026-10-17 起）

已有草稿版本支持引用新录制作为新阶段，阶段执行顺序支持调整（实现位于 `ConfigurationTaskTemplateService`）：

- `POST /configuration-tasks/versions/{versionId}/stages/append-recording`（body 为 `RecordingAppendStageModel`，字段语义与分段录制单段一致）：校验 DRAFT/录制存在/`stage_key` 版本内唯一/阶段数≤20 后，录制步骤经 `ensure_step_ids`（已有步骤保留原 stepId，新步骤生成稳定 ID）拼接到 `steps_json` 末尾，新阶段定义（`stage_order` = 现有最大+1，stepIds 用新步骤稳定 ID）与步骤在同一事务写入，失败整体回滚；
- `POST /configuration-tasks/versions/{versionId}/stages/reorder`（body：`StageReorderModel.stage_keys` 全量 key 按新顺序）：校验 key 与现有阶段一一对应后 `replace_version_stages` 全量重建，仅改 `stage_order`，步骤引用/模式/证据策略不变；
- 阶段顺序调整也可以直接复用 `save_version_stages` 全量覆盖语义（stage_order 按 rules 数组顺序 enumerate 写入，校验按 set 比较顺序无关），前端 StageEditor 上移/下移后整体保存即等效；独立 reorder 接口用于不重算步骤归属的纯排序场景；
- 录制详情读取统一走 `_load_recording_detail`（独立同步会话 `SessionLocal` + `run_in_threadpool`）：`WebCaseService.recording_detail_services` 是同步实现（内部 `db.query`），AsyncSession 传入必然 `AttributeError` 且会阻塞事件循环——异步链路禁止直调；
- 段内标记索引契约：`mark_variables`/`upload_file_keys` 的键是步骤在**本段列表中的位置**（0 开始）；录制重建步骤自带的 `stepIndex` 字段从 1 计数，两者口径不同，统一由 `_mark_segment_step` 按 enumerate 位置处理。

同批修复两个存量 bug：`task_controller.save_version_stages` 对 `get_version` 缺 `await`（接口恒返回"版本不存在"）；录制转模板异步链路传 AsyncSession 给同步 DAO（见上条）。

### 阶段幽灵引用清理（2026-10-17 补丁）

生产实锤的时序坑：`update_version` 允许携带 `steps_json` 全量覆盖（版本编辑器持有打开时的旧快照），若覆盖发生在「从录制追加」之后，追加步骤被旧快照删除，阶段定义残留幽灵 stepId，发布校验报"包含不存在的 stepId"。修复：

- `stage_service.prune_stage_refs_for_version`：剔除各阶段 `step_ids_json` 中不存在的引用并重算 `step_range_json`，引用全失效的阶段整阶段移除；
- `task_service.update_version` 保存 `steps_json` 后同事务调用 prune；发布校验保持兜底不变；
- 该清理只保证阶段引用与步骤集合一致，**不保证阶段仍覆盖全部步骤**（追加内容被覆盖删除后无法凭空恢复），用户文档已提示"追加后先关编辑弹窗再重开"。

### 运行级浏览器/无头覆盖（2026-10-17 起）

发布版本快照不可变原则保留（浏览器/步骤不可直接改已发布版本），但"内容没变、只想换浏览器或换机器跑"的场景补了运行级覆盖口子：

- `TaskRunCreateModel` 新增可选 `browser_name`（枚举校验 chromium/chrome/msedge/firefox/webkit，归一化小写）与 `headless`；不传沿用版本值，定时任务等既有链路行为不变；
- `_prepare_run` 计算生效值冻结进 `run_params`（并保留 `versionBrowserName`/`versionHeadless` 原值对照留痕）；`_build_run_case_message` 的 caseData/runtimeOptions 改从 run_params 生效值读取，保证下发载荷与运行记录一致——**下发链路不允许再直读 version.browser_name**，这是本次唯一的行为改动点；
- 触发背景：chrome channel 由 Playwright 按 LOCALAPPDATA→PROGRAMFILES→PROGRAMFILES(X86) 顺序找系统浏览器，目标 Agent 机器没装 Chrome 时报 `Chromium distribution 'chrome' is not found`；运行时覆盖为 chromium（内置内核自动下载）即可绕开，无需复制新版本。

### 草稿调试运行（2026-10-18 起）

录制转模板后每轮调试不再需要"复制新版本→发布→运行"：

- `TaskRunCreateModel` 新增 `debug_run` 开关；显式传入且版本为 `DRAFT` 时 `_prepare_run` 放行草稿运行，模型校验器强制 `trigger_type="debug"`（防伪造 manual 混入正式记录）；正式触发类型（manual/scheduler）仍要求 PUBLISHED，定时与重跑链路不变；
- 调试运行创建时把草稿 `steps_json` 冻结进 `configuration_task_run.steps_snapshot_json`（新列，迁移 SQL `20261018_configuration_task_run_steps_snapshot.sql`）：草稿后续还会编辑，正式运行靠版本不可变保证可追溯，调试运行必须自持快照才能还原"当时到底跑了什么"；运行详情响应经 `stepsSnapshot` 透出；
- WRITE 审批闸门调试运行照常生效（定位 WRITE 元素也需要调试，但不绕过审批）；资源 READY/Agent 归属/并发租约校验与正式运行一致；调试默认失败策略 continue（一轮看全失败点），由前端入口预设，协议本身不强制；
- 草稿删除级联清理调试运行（`version_lifecycle_service.delete_version`）：运行记录、运行阶段快照（`task_run_stage`）、产物引用（`task_artifact`）一并删除；正式运行记录（manual/scheduler）存在时仍拒绝删除；
- 前端入口：版本编辑弹窗「保存并调试运行」（仅草稿，草稿有阶段切分时弹出调试选项支持按阶段试跑）；运行列表加 trigger_type 筛选与调试标签；调试记录不支持重跑（草稿可能已变化）；
- 按阶段试跑（`onlyStageKeys`，2026-10-18 二期）：仅调试运行可用（正式运行传该字段拒绝），`_filter_steps_and_stages_by_stage_keys` 把步骤列表与阶段定义统一裁剪为生效集合，步骤快照/运行阶段快照/凭证 seed/证据计划/run_case 下发全部消费生效值；运行阶段 `step_range_json` 按 stepId 重算到生效步骤位置（裁剪后索引口径变化，不能沿用版本全量索引）；key 不存在或版本未切分阶段时报错不静默；
- 明确不做单步试跑：单步强依赖上一步的页面状态（登录、导航、前置表单），无可靠执行前提，"失败继续"+ 按阶段试跑等效。

## 服务边界（当前实现）

当前已按职责拆分到独立文件：

- `modules/configuration_task/controller/task_controller.py`：任务/版本/运行路由、Pydantic 契约、鉴权和线程池包装；
- `modules/configuration_task/service/task_service.py`：任务 CRUD、版本草稿、发布校验（步骤非空、资源 READY、资源归属执行 Agent）；
- `modules/configuration_task/service/task_run_service.py`：运行创建、输入快照冻结、`run_case` 下发和终态落库，以及取消（`stop_run_case`）、手动登录两阶段执行、同 Agent 并发租约、`web_run_*` 事件接入和孤儿运行恢复；步骤事件按稳定 `stepId` 优先关联，阶段按全部步骤结果收敛，孤儿恢复同步更新运行阶段；
- `modules/configuration_task/service/stage_service.py`：版本阶段切分、运行阶段快照、WRITE 审批闸门和阶段重试；阶段终态具备幂等保护，WRITE 重试重新进入审批等待并清理上一轮执行字段；
- `modules/configuration_task/service/artifact_service.py`：Agent 截图/日志产物登记（资源 + task_artifact 引用）；
- `modules/configuration_task/service/report_service.py`：运行报告归档（Word 兼容 HTML，零依赖）与飞书通知；
- `modules/configuration_task/service/task_maintenance_service.py`：资源/传输过期清理与孤儿恢复的周期维护入口；
- `module_task/scheduler_maintenance.py` 的 `cleanup_configuration_task_resources` / `recover_configuration_task_runs` 定时任务；
- `modules/configuration_task/dao/task_dao.py`：任务、版本、运行的纯数据访问；
- 运行执行复用 `WebCaseService._extract_webui_run_response` 和 `module_qtr` 的 `send_message`，不复制浏览器执行逻辑。

阶段审批闸门（WRITE 强制审批）、失败步骤截图产物、显式取证步骤的契约字段、阶段证据策略元数据、Word 报告归档和 artifact 级 preview/download 已实现；运行事件支持稳定步骤身份 `stepId`，旧 `stepIndex`/Base64 事件保留兼容。阶段级独立下发执行、evidence package 和飞书在线文档产物仍未上线。

## 文件和凭证原则

- 首期文件真实内容可以只保存在执行 Agent 的受控目录；服务端保存资源 ID、Agent 归属、文件大小、哈希、版本和状态，不把 Agent 绝对路径作为业务契约；
- SFTP 作为独立 Provider，不与 Agent 本地 Provider 混用路径语义；
- 任务版本只引用 `resource_id`，运行开始时固定资源版本；
- Web 登录继续使用统一凭证的 `credentialBindingId`，不在任务 JSON 或录制步骤中保存账号密码；
- 截图可能包含敏感信息，需按任务策略遮罩、限制访问和设置保留期。

## 首期范围和明确不做

首期建议先覆盖只读查询、截图、资源登记和 Web 文件上传动作的底层协议验证。以下内容不作为首期默认能力：

- 自动新增门店；
- 全量无人值守生产写入；
- 未审批的批量导入；
- 自动识别全部变量；
- 直接公开 Agent 本地路径；
- 把截图或文件二进制塞入普通 Web 运行 JSON；
- 直接生成并发送飞书文档。

Word/飞书归档应在任务阶段、资源和产物模型稳定后实现，报告只读取任务运行数据和产物引用。

## 参见

- [配置任务资源与运行数据模型](../data-models/configuration-task-resource-models.md)
- [配置任务文件协议](../../contracts/configuration-task-file-protocol.md)
- [配置任务复用 Web 录制与执行](../../flows/configuration-task-web-reuse.md)
- [门店配置文件存储流程](../../flows/configuration-task-file-storage.md)
- [Web 录制流程](../../flows/ticket-recording-flow.md)
- [QTR 执行域](qtr-domain.md)

## 被引用

- [内容目录](../../index.md)
- [配置任务资源与运行数据模型](../data-models/configuration-task-resource-models.md)
- [门店配置文件存储流程](../../flows/configuration-task-file-storage.md)
