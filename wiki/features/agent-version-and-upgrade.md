---
title: Agent 版本上报与服务端控制升级方案
type: feature
source_type: design
created: 2026-10-10
updated: 2026-10-10
status: proposed
related_files:
  - client_new/version.py
  - client_new/server/agent_server.py
  - client_new/utils/common.py
  - client_new/utils/gitee_release.py
  - server/module_qtr/controller/agent_controller.py
  - server/module_hrm/entity/do/agent_do.py
  - server/module_qtr/service/agent_dispatch_service.py
  - server/modules/configuration_task/dao/task_dao.py
  - web/src/views/hrm/agent/index.vue
---

# Agent 版本上报与服务端控制升级方案（设计稿，未实施）

## 背景与目标

当前 client_new（Agent）版本号只存在于 `client_new/version.py`（`__version__ = "1.2.1.0"`），
用于本机"关于"页展示与手动检查更新，服务端 `qtr_agent` 表无版本字段，Web 端 Agent 管理页
无法看到各 Agent 版本，版本升级只能远程人工操作（taskkill → 覆盖文件 → 计划任务重启，
见 `web/public/docs/client/agent.md`）。

本方案目标：

1. Agent 版本全链路可见：Agent 定时主动上报，服务端持久化，Web 列表新增版本列；
2. 服务端控制升级：管理页发起，升级前自动检查 Agent 是否有执行中的任务
   （AI 分析、mitmproxy 代理等重启会引发数据问题的功能），有任务给出明细提示，
   人工确认后再下发升级；
3. Agent 收到指令后本机二次自检（收敛检查与执行之间的时间窗口），执行复用现有
   Gitee 下载 + PowerShell 更新脚本链路。

## 现状要点（2026-10-10 确认）

| 事项 | 现状 | 位置 |
| --- | --- | --- |
| 通信 | WebSocket 长连接，agent 主动外连 `ws://host:9099/qtr/agent/ws/{MAC}` | server/module_qtr/controller/agent_controller.py:678 |
| 心跳 | Agent 每 30s 主动发 `{"type":"pong"}`；服务端 30s ping，120s 无消息判离线 | client_new/server/agent_server.py:870；agent_controller.py:49 |
| 指令下发 | WebSocket `request_chunk` 即时推送，RequestTypeEnum 1-9 已占用 | agent_server.py:900 |
| AI 分析任务 | 服务端 Redis 租约 `agent:ai_analysis:active:{agent_code}`；任务表 ticket_ai_analysis_task 无 agent 列 | agent_dispatch_service.py |
| 配置任务 | configuration_task_run 有 agent_code+status 复合索引，现成 get_active_by_agent | server/modules/configuration_task/dao/task_dao.py:130 |
| mitmproxy | Agent 侧独立 helper 子进程（QTRClientNewMitmHelper.exe），服务端不感知其状态 | client_new/ui_web/api/mitm_api.py:323 |
| 自更新 | 已有 Gitee release 下载 + PowerShell 替换脚本（保留 storage/logs），仅"关于"页手动触发 | client_new/utils/common.py:759,893 |
| Gitee 访问 | 私有仓库匿名 API 404，需 token（检查更新/下载/发版三处同挂） | 见 web/public/docs 更新记录 |

## 方案设计

### 1. 版本上报链路

**上报时机（Agent 侧）：**

- 连接建立成功后立即发一条带 version 的注册消息（即时可见）；
- 每次心跳（pong）携带 `version` 字段（持续保活，天然满足"定时主动上报"）；
- 版本变更后（升级完成重启）第一条注册消息即带新版本。

消息形态：在既有 pong 消息与新增注册消息上加 `version` 字段，不做新消息类型：

```json
{"type": "pong", "status": "ok", "version": "1.2.1.0", "message": "..."}
{"type": "register", "version": "1.2.1.0"}
```

**服务端落库：** `qtr_agent` 新增列：

- `agent_version VARCHAR(32)`：当前上报版本；
- `agent_version_time DATETIME`：最后上报时间；
- `upgrade_status VARCHAR(32)` + `upgrade_message VARCHAR(512)`：当前升级状态冗余（列表展示用）。

写库策略：仅在版本与库中不一致时更新（避免每 30s 一次无效写），旧版 Agent 的 pong 无
version 字段时保持"未知"，不误判。

**Web 展示：** 列表新增"版本"列（显示 `agent_version`，tooltip 显示上报时间；从未上报显示
"未知"并提示需先手动升级到基线版本）。版本来源于持久化字段，离线 Agent 也能显示最后已知版本。

### 2. 升级前任务检查（两层检查）

**第一层：服务端集中检查（点击"升级"时同步执行）**

| 检查项 | 数据源 | 说明 |
| --- | --- | --- |
| AI 分析执行中 | Redis `agent:ai_analysis:active:{agent_code}` 租约 | 现成，含任务指纹 |
| 配置任务运行中 | configuration_task_run：agent_code + PENDING/RUNNING | 现成 get_active_by_agent |
| Web/Desktop 用例运行中 | 对应 run 表：agent_code + 运行中状态 | 按现有表结构扩展查询 |
| mitmproxy 运行中 | Agent 本机（服务端不感知） | 第二层查询获取 |

**第二层：Agent 本机询问（新增 requestType=10 `agent_state` 查询指令）**

服务端经 WebSocket 下发查询，Agent 返回本机状态快照：

- AI worker 线程 in-flight 集合（需在 ticket_ai_analysis_service 执行前后登记/注销）；
- mitm helper 子进程是否存活；
- 录制/执行会话是否活跃。

两层结果合并后在确认弹窗中列明细（任务 ID/工单号/任务名），有任务时提示
"以下任务执行中，升级将中断它们，确认继续？"，确认后继续；无任务直接确认发起。

**Agent 收到升级指令后的最终自检（第三道防线）：** 收到 `upgrade` 指令先重查本机状态，
发现新任务（检查与下发之间启动的）则拒绝并回报原因，服务端将状态置为"被拒绝（附原因）"，
不执行下载。

### 3. 升级状态机与流程

```
idle → checking → waiting_confirm(有任务待确认) → dispatching(指令已下发)
     → agent_ack → downloading → agent_upgrading(安装重启中)
     → done(新版本心跳上报) | failed | rejected(本机自检拒绝) | timeout
```

- 状态记录：进行中的状态冗余在 `qtr_agent.upgrade_status`；历史明细新建
  `qtr_agent_upgrade_record` 表（agent_code、from_version、to_version、发起人、
  发起/确认/完成时间、结果、失败原因）。
- 完成判定：Agent 重启重连后心跳上报 `agent_version == 目标版本` → done；
  超时（建议 15 分钟）→ timeout，提示人工检查。
- 幂等：非 idle/failed/timeout/rejected 状态拒绝重复发起。
- Agent 断线处理：升级过程中断线 → 状态置 failed 并提示人工介入（复用现有远程人工
  升级流程兜底）。

**Agent 侧执行步骤（收到 upgrade 指令后）：**

1. 最终自检（见上）→ ack；
2. 从服务端下载升级包（见下"升级包分发"），带 SHA256 校验与进度事件上报；
3. 优雅停止 mitm helper（走 mitm_api.stop 的 terminate/kill 路径）；
4. 复用 `create_powershell_update_script_new` 生成更新脚本（保留 storage/logs，
   备份 `.update_backup`）→ 拉起 PowerShell → 主进程退出 → 替换文件 → 重启；
5. 重启后 `--agent-auto-connect` 自动重连，注册消息带新版本，闭环 done。

下载源优先服务端代理（服务端持 Gitee token 拉取并缓存，Agent 走
`GET /qtr/agent/upgrade/download?version=xxx`，同其他 /qtr/agent 接口免登录），
同时规避私有仓库匿名 404 问题；大包走 HTTP 流式下载而非 WebSocket 分片
（requestType=7 分片通道不适合几十 MB 的 portable zip）。

### 4. Web 交互设计（agent/index.vue）

- 版本列：见上；低于服务端配置的目标版本时可标"可升级"；
- 操作列新增"升级"按钮（仅在线可用）：
  1. 点击 → 调检查接口 → 弹窗展示当前版本/目标版本/任务检查明细；
  2. 有任务 → 明细列表 + "升级将中断以下任务"警示 + 确认按钮；
  3. 确认 → 发起升级 → 列表显示升级状态徽标（下载中/安装中/失败原因）；
  4. 完成/失败 → 状态收敛，失败可重试；
- 目标版本管理：服务端配置当前发布的最新版本号与包信息（管理端简单表单或配置项）。

### 5. 改动文件清单（实施时）

服务端：

- `server/module_hrm/entity/do/agent_do.py`：qtr_agent 加版本与升级状态列；
- 新增 `server/module_hrm/entity/do/agent_upgrade_do.py`：升级历史表；
- `server/module_qtr/controller/agent_controller.py`：pong/注册消息解析 version；
  agent_state 查询与 upgrade 指令的响应处理；
- 新增 `server/module_qtr/service/agent_upgrade_service.py`：升级编排与状态机；
- 新增 `server/module_qtr/service/agent_busy_check_service.py`：跨任务类型忙碌检查聚合；
- `server/module_hrm/controller/agent_controller.py`：检查/发起/取消升级接口（Pydantic 契约）；
- 升级包下载接口（免登录段，流式响应）。

Agent（client_new）：

- `client_new/server/agent_server.py`：心跳/注册带 version；RequestTypeEnum 新增
  `agent_state=10`、`upgrade=11`；升级指令处理与最终自检；
- 新增 `client_new/services/agent_upgrade_service.py`：编排下载/校验/停 mitm/更新重启；
- `client_new/services/ticket_ai_analysis_service.py`：worker in-flight 登记/注销。

前端：

- `web/src/views/hrm/agent/index.vue`：版本列、升级按钮、状态徽标、确认弹窗；
- `web/src/api/hrm/agent.js`：新接口封装。

文档：

- `web/public/docs/client/agent.md`（升级功能用户说明）、`web/public/docs/updates/` 更新记录、
  wiki 本文档状态更新。

## 未连接客户端的版本采集与在线探测（2026-10-10 二次分析）

### 事实确认

| 事项 | 结论 | 位置 |
| --- | --- | --- |
| 启动时上报 | **不存在**。WebSocket 连接是唯一上报通道；`auto_connect` 默认 False，且需已选服务器，两条件都满足才有启动期连接 | client_new/model/config.py:220；agent_api.py:238-268 |
| 配置同步 | 手动触发（agent 页"同步配置"按钮），非启动期 | agent_api.py:168,313 |
| 检查更新 | "关于"页手动点击触发 | about_api.py:42 |
| 本地 HTTP | webview http_server 仅给 WebView 自己加载前端资源用，非可被外部调用的管理端口 | ui_web/app.py:93 |

结论：用户启动客户端后不点"连接服务器"，则客户端整个生命周期对服务端 **零上报、零触达**，
服务端既不知道版本也不知道是否在线。这不是"漏实现"，而是当前架构下服务端只能看到
WebSocket 连接这一种事实。

### 采集与探测的可选路径分析

**A. 启动期轻量 HTTP 注册上报（推荐，根治）**

- 客户端启动（run_app 装配阶段）即向服务端发一次 HTTP 心跳注册
  （如 `POST /qtr/agent/report`，带 agent_code=MAC、version、app_type=client_new）；
  失败静默（无网/服务器不可达不弹窗不重试，日志记录），不影响本地使用；
- 之后以低频（如 5~10 分钟）定时续报，服务端按 last_report_time 维护一个独立的
  "存活（弱在线）"视图，与 WebSocket"连接（强在线）"区分展示；
- 版本随每次上报携带，未连接客户端的版本也能采集到；
- 新增 requestType 不影响 WebSocket 指令通道——HTTP 注册**只上报不接收指令**，
  服务器列表的"升级"按钮对仅 HTTP 存活的 Agent 显示不可用并提示"需客户端连接服务器"，
  避免造成"能探测到就能下发"的误解；
- 改动面：client_new 启动线程 + 定时器、服务端一个免登录上报接口 + qtr_agent 加
  last_report_time 列、列表页状态列三分（在线/存活/离线）。

**B. 服务端反向探测（不推荐作为主方案，仅作兜底说明）**

- 服务端无法主动连到客户端：客户端是内网 NAT 后的普通机器，无公网入站能力，
  WebSocket 由客户端外连正是为此；
- 若客户端本机开启管理端口供服务端探测，需要每台机器开端口 + 服务端配置各机 IP +
  处理防火墙，运维成本高且跨网段常不可达，收益远低于 A；
- 结论：**"探测按钮"实质上做不了主动探测，只能做"触发客户端自报"**——而触发的前提
  就是有一条到客户端的通道，即 WebSocket 连接。所以按钮的作用域天然限于已连接 Agent。

**C. 服务端列表按钮：探测在线 + 手动获取版本（推荐，作为 A 的补充）**

- 实现形态：列表操作列加"探测"按钮，服务端向该 agent_code 经 WebSocket 下发一条
  `requestType=10` 的 probe 请求（与 agent_state 查询合并为同一类型，返回版本+本机状态），
  Agent 立即回 ack 并顺带最新版本号；
- 效果：① 确认链路活着（比 DB status 更实时）；② 强制刷新版本（用户在客户端更新后
  无需等下一个心跳周期）；③ 为升级前检查复用同一通道（probe → upgrade 前置探针）；
- 对未连接的 Agent 按钮置灰/提示"未连接，无法探测"。

### 二次分析后的分期修订

- 第一期（版本可见）：心跳/注册带 version + qtr_agent 版本列 + 列表页版本列
  **+ A 的启动期 HTTP 上报**（合并进第一期，否则未连接客户端永远是"未知"）；
- 第二期（探测与检查）：probe 按钮与 agent_state 查询、忙碌检查聚合；
- 第三期（升级链路）：升级编排、下载分发、Agent 侧自检与执行。

## 风险与决策点

1. **鸡生蛋**：存量 Agent 没有"接收升级指令"能力，第一次必须用现有远程人工升级流程
   部署一次基线版本，此后才能服务端控制。
2. **时间窗口**：服务端检查通过与 Agent 执行之间可能新起任务，由 Agent 最终自检兜底。
3. **AI worker 中断**：被中断的任务走服务端既有 timeout/恢复机制收敛，不额外做迁移。
4. **不建议无人值守自动升级**：本期仅做人工确认触发的控制升级；自动升级需另加灰度分批。
5. **版本比较**：服务端与 Agent 统一复用四段纯数字比较规则（`_has_newer_version` 语义）。
6. **mitm helper 生命周期**：PowerShell 更新脚本只替换主程序目录，helper 进程必须在
   升级前优雅停止，不依赖脚本兜杀；若 helper 失联，脚本内追加按进程名 taskkill 兜底。
