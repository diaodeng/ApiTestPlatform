# 工单AI调用明细（MCP工具调用审计）设计

> 2026-11-18 实施。用户说明见 `web/public/docs/ticket_ai_mcp_call_audit.md`。

## 背景与目标

工单深度 AI 分析通过 Codex CLI 执行，AI 可通过 MCP 自助取证工具（7 个）拉取证据。此前留痕是间接的：拉取类工具落业务表（`ticket_log_pull_record`/`ticket_backend_log_probe_record`），只读类工具（知识检索/模块上下文/字段字典/数据源）无库表留痕；且没有"按工具统计调用次数/成功率/耗时"的视图。

目标：回答"一次工单分析调用了哪些 MCP、结果如何、调了多少次、耗时分布"，并按工具维度统计。

## 方案选型（会话中拍板）

三方案对比后选定 **C：统一调用明细表**：

- A（全塞 `sys_ai_task_execution`，task_type 区分）：审计表无 tool_name/duration 列，统计靠 JSON 提取；现有防重 token 链、reused 事件判定假设"记录=模型调用"，混入工具调用回归风险大。❌
- B（MCP 单独建表）：一期够用，但二期"LLM 逐轮请求"要再动。❌
- **C（统一明细表 `ticket_ai_call_record`，审计表保持"一次分析一条"）**：审计表=trace、明细表=span 的调用链结构；`call_type` 区分 `mcp_tool`/`llm_turn`，二期零改表。✅

## 数据模型

表 `ticket_ai_call_record`（DO: `modules/ticket/entity/do/ticket_ai_call_record_do.py`，SQL: `server/sql/20261118_ticket_ai_call_record.sql`）：

- 维度列：`call_type`（mcp_tool/llm_turn）、`tool_name`、`model_name`（llm_turn 用）、`call_seq`（任务内序号）
- 状态列：`result_status`（success/failed/rejected）、`reject_reason`、`error_code/error_message`
- 量化列：`duration_ms`、`input_tokens/output_tokens`（llm_turn 用）
- 摘要列：`request_digest`/`result_summary`（截断脱敏 JSON 字符串，**不存正文**）
- 关联列：`ticket_id`、`diagnosis_task_id`（token 中的 taskId 字符串）、`audit_execution_id`（写入时按 taskId 查任务表回填，查不到允许 NULL）
- 索引：execution+called_at（调用链）、ticket、task、tool、model 五组

雪花 ID；接口响应一律字符串化（`ticket_ai_call_record_vo.py`），防前端精度丢失。

## 写入链路（一期核心）

**位置**：所有 MCP 工具调用的必经之路 = 服务端回调 `ticket_ai_mcp_controller.py`（8 个工具端点中 7 个落明细）。

**子服务**：`modules/ticket/service/ai/ticket_ai_call_audit_service.py`

- `track_call()` async contextmanager：包住端点业务，yield tracker，退出时幂等落库
- tracker 三态：`success(result)`（自动提炼摘要）/ `rejected(reason)`（预算耗尽、越权、参数校验等业务拒绝）/ `failed(msg, code)`
- **异常兜底**：contextmanager 捕获异常 → `failed("请求异常中断: ...")` 保留真实异常 → `raise` 原样传播；未标记状态时 finish 按 failed 兜底
- **独立会话**：`AsyncSessionLocal` 新开会话立即提交——审计不能随业务事务回滚丢失（拉取被预算拒绝时业务 rollback，但"被拒"正是要审计的）；写入失败只 warning 不反噬主流程
- **摘要脱敏**：`sanitize_digest` 单值 200 字符/整体 4000 字符/嵌套限深 4 层限宽 20；`summarize_result` 只留标量与 `list[n]`/`dict[n]` 计数

**轮询折叠**（关键口径）：`get_pos_log_result` 工具内部每 5 秒轮询 `/status` 接口——轮询请求**不落明细**；`/status` 到达终态时调 `update_pos_pull_outcome()` 按 recordId 匹配近期 `pull_pos_logs` 创建记录（回看 5 条），回填最终状态与失败原因（幂等）。保证"一次工具调用一条明细"。`/content` 取正文同理不落明细。

**工具名对齐**：与 `client_new/services/ticket_diag_mcp/server.py` 注册名一致（pull_pos_logs/get_pos_log_result/get_module_info/search_knowledge/get_database_schema/pull_backend_logs/list_datastore_sources/query_datastore）。注意 `/status` 与 `/content` 两个 HTTP 端点不是独立工具，是 get_pos_log_result 的内部步骤。

## 查询与统计

- DAO：`modules/ticket/dao/ticket_ai_call_record_dao.py`——`list_by_execution/list_by_task/list_by_ticket/aggregate_by_tool`（case 聚合，兼容 SQLite 测试桩）
- 服务：`modules/ticket/service/ai/ticket_ai_call_record_service.py`
- 端点（挂在 `module_admin/controller/ai_task_execution_controller.py`，复用既有鉴权）：
  - `GET /system/aitaskexecution/{execution_id}/call-records`（system:aitaskexecution:query）
  - `GET /system/aitaskexecution/tool-call-stats?ticketId=`（system:aitaskexecution:list）

## 前端

`web/src/views/system/aitaskexecution/index.vue`：

- 列表页「MCP 工具调用统计」折叠区块：按工具聚合表格（中文工具名+英文原值、次数/成功/失败标红/被拒标黄/平均耗时/成功率进度条），懒加载
- 详情抽屉「调用链明细」：el-timeline 卡片式（`#序号` + 中文工具名 + 状态标签 + 耗时 + 拒绝原因/错误信息 + 结果指标胶囊 + 参数/结果摘要折叠），按结果状态着左边框强调色，默认收起懒加载
- API：`web/src/api/system/aitaskexecution.js` 增加 `getAiCallRecords`/`getAiToolCallStats`

## 测试

`server/tests/test_ticket_ai_call_audit_service.py`（13 个用例，aiosqlite 真实 ORM——SQLAlchemy 改动 mock 零防护）：摘要截断/限深/兜底、结果摘要只留标量、tracker 成功落库+序号、异常中断 failed 兜底含真实异常、finish 幂等、审计写入失败不抛出、POS 终态回填失败/成功/recordId 不匹配不误伤。

**测试坑**：审计回填按 taskId 查 `ticket_ai_analysis_task`，生产代码函数内延迟导入该 DO，内存库建表前必须显式 `from modules.ticket.entity.do import ticket_do` 否则 no such table。

## 二期（2026-11-18 已实施）：LLM 逐轮请求明细

探查确认的落点与实现（探查结论见会话记录）：

- **事件结构**（`client_new/tests/test_ticket_ai_codex_token_usage.py` L13-17 实证）：Codex JSONL 每轮一个 `turn.completed`，usage 路径 `input_tokens/cached_input_tokens/output_tokens`；`thread.completed` 为全任务累计不算一轮。**逐轮无 model 字段、无时间戳**——模型名用任务级 `selectedWorkerModel` 回填，duration 置 0。
- **客户端**：新增 `_collect_codex_llm_turns`（与 `_parse_codex_jsonl_token_usage` 同一事件循环语义）；成功/失败（Worker 失败+结果无效）/补救重试三路径回传 `llm_turns`（列表为空不带键，减少回传体积）；Claude 链路单行 result 无逐轮事件，不产生。
- **契约**：`AgentResponseWebUI` 加 `llm_turns: list[dict] | None`（agent_service.py），恢复链路（orphan chunk 装配）自动透传。
- **服务端落库**：`write_llm_turn_records`（call_seq=轮次号，attempt_offset 供重试续接）+ `write_call_record` 加可选 `call_seq` 参数；三个消费点：
  1. `_process_task` 成功路径（db.commit 后，cache_hit 丢弃）
  2. `_process_task` 外层 except（locals().get("failure_llm_turns")，Agent 结构化失败分支提取）
  3. `_process_recovered_success`（recovered_cache_hit 丢弃）
- **⚠️关键坑：同步桥接**：`_process_task`/`_process_recovered_success` 跑在 ThreadPoolExecutor 的**同步上下文（无事件循环）**，不能 await 也不能 create_task——新增 `write_llm_turn_records_sync`（线程内 asyncio.run 驱动异步写入，异步化铁律的例外：仅限无循环后台线程）。pytest 的 async 测试环境有 running loop，测 sync 版必须开新线程。
- **按模型统计**：DAO `aggregate_by_model`（GROUP BY model_name，llm_turn 行）+ `GET /model-turn-stats` 接口 + 前端统计区双 tab（按工具/按模型，模型占比进度条）。
- **防翻倍口径**：与 token 一致——cache_hit（Agent 回传工作区历史 result.json）时逐轮明细丢弃。

## 部署

1. 手动执行 `server/sql/20261118_ticket_ai_call_record.sql` 建表
2. 服务端重启
3. Web 重建 dist
4. **客户端重打包**（二期 llmTurns 回传在 Agent 侧；旧 Agent 不回传仅少 LLM 明细，不影响主链路）

## E2E 实锤（2026-11-19 prod水滴 provider + dev 数据验证）

验证链路：dev 服务端 + dev 库 + prod 只读抄来的水滴 provider 配置（qwen3.8-flash-ali，openai_responses 协议）发起真实工单 AI 分析（taskId=2073350833802240，约 7 分钟）。

- **sync 桥接跨 loop 连接池 bug（第一轮 E2E 落库 0 行实锤）**：`_process_task` 在 ThreadPoolExecutor 同步上下文里 `asyncio.run` 新建 loop，但 `write_llm_turn_records` 用全局 `AsyncSessionLocal`——其引擎连接池绑定主线程 loop，报 "Task got Future attached to a different loop"。修复：`write_llm_turn_records_sync` 改用临时 NullPool 引擎（用完 dispose），核心写入抽为 `write_llm_turn_records_with_engine`，`_sync_bridge_engine_factory` 模块级钩子供测试注入。
- **修复后第二轮实锤**：llm_turn 1 行落库（model=qwen3.8-flash-ali，call_seq=1，input=6925266 / cached=6750720 / output=44880，audit_execution_id 自动回填）；时间线接口 camelCase 全字段 + ID 字符串化验证通过。
- **AI 未主动调 MCP**：stdout 事件 162 command_execution / 70 reasoning / 1 turn.completed，无 mcp tool call——与历史结论一致（rg 够用属预期），mcp_tool 明细 0 行非缺陷。
- **路由顺序 bug**：`/tool-call-stats` 与 `/model-turn-stats` 注册在 `/{execution_id}` 之后，FastAPI 按定义顺序匹配把 `model-turn-stats` 当 execution_id 解析报 422。修复：静态路径段路由必须注册在路径参数路由之前（controller 内已加注释说明）。
- **ticketId alias bug**：统计端点裸参数 `ticket_id` 只认 `?ticket_id=`，前端契约传 camelCase `?ticketId=` 被静默忽略（工单维度过滤不生效且回显 null）。修复：`Query(default=None, alias="ticketId")`——呼应"裸参数须 Query(alias)"既有规范。
- 统计链路验证：全局/工单维度聚合均与明细行一致；工单维度传错 ID 返回空列表（过滤真实生效）。

## 体验修复与工单侧入口（2026-11-19）

- **parseTime 报错（用户实报，prod 工单 00011510）**：`<script setup>` 中模板使用 `parseTime`（main.js 只挂了 globalProperties，setup 模板作用域取不到），展开调用链时间线渲染 `calledAt` 时 ReferenceError。修复：页面显式 `import { parseTime } from '@/utils/ruoyi'`。
- **工单侧快捷入口**：`TicketDetailWithList.vue` AI 任务历史弹窗操作列新增「调用链」按钮（行含 `auditExecutionId` 才显示，任务表实体自带该列、DAO 全列返回 camelCase 后前端直接可用），`router.push('/system/aitaskexecution?executionId=...')`。
- **审计页 query 自动展开**：`?executionId=` 进入时自动打开详情抽屉并加载调用链。⚠️用 watch 而非 setup 一次性读——tagsView keep-alive 缓存组件后二次进入不重跑 setup，watch 才能响应第二次跳转（executionId 变化重新展开）。
- **验证环境坑（非本次代码缺陷）**：dev 环境 Vue `transition(out-in)+keep-alive` 在特定导航序列后视图切换卡死（route 已变、DOM 不换、纯菜单切换同样卡），reload 恢复——对照实验实锤与功能代码无关，关注后续是否在 prod dist 复现。

## 调用链公用弹窗重构（2026-11-19 方案1）

用户反馈"工单页跳审计页"交互割裂，拍板公用弹窗方案：

- **单实现组件**：`web/src/components/AiCallChainDialog/index.vue`（main.js 全局注册 `AiCallChainDialog`）——props `v-model`(显隐) + `executionId`，watch [open, id] 变化自动拉明细，关闭清数据防闪现；时间线卡片/格式化函数/样式从审计页整体平移（audit 页只保留统计区用的 `formatToolName`/`TOOL_NAME_LABELS`）。
- **三入口**：①审计列表操作列「调用链」按钮（**显示口径 A**：`taskType==='ticket_ai_analysis'`——只有该链路写明细，零后端改动；缓存命中无明细时弹窗空态兜底）；②详情抽屉「调用链明细」区块改「查看调用链」按钮（移除内嵌时间线避免双份 UI 漂移）；③工单任务历史操作列「调用链」按钮改本地弹窗（`openAiTaskCallChain` 不再 router.push）。
- **退役逻辑**：审计页 `?executionId=` route.query 自动展开 + keep-alive watch hack 整体删除（该 hack 是为跳转交互服务的，改本地弹窗后无存在必要）；`useRoute/watch/getAiCallRecords` 导入与 `call-card` 系列样式同步清理。
- **改动期实锤 bug**：删状态变量时漏改 `handleViewDetail` 内 `callRecordsOpen.value=false` 残留引用——点击详情按钮 ReferenceError 抽屉打不开；浏览器错误监听（window error 事件）定位，删两行修复。教训：**删除响应式状态必须全库 grep 模板+函数体引用，不能只看声明处**。
- **验证环境坑补充**：dev 出现"81/82 双 dev server 并存"（旧实例占 81 无新代码），页面行为与源码不一致时先确认端口对应实例再怀疑代码。

## 二期遗留（未实施）

- Claude 链路逐轮明细：需启用 `--output-format stream-json` 并验证事件结构
- Codex 逐轮模型名/精确耗时：事件本身不带，需 CLI 升级观测
