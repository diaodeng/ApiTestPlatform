# 生产查询执行节点池方案（client_new 直连，已实施 2026-10-29）

> 状态：**已实施**。实现要点与本设计的差异见文末「实施记录（偏离与踩坑）」。
> 前置证据与约束排查见 `unidata-local-bridge.md` §1（测试服务器→prod 政策禁止；浏览器直连被网关 CORS 白名单拒绝；用户电脑原生程序→prod 可达；客户端用户为少数）。

## 1. 核心思路

测试服务器到生产网关被政策封死，但**客户端所在的用户电脑可达生产网关**（curl 实测）。因此把客户端（client_new，PySide6）从"纯 UI"升级为**生产查询执行节点**：

```
Web 用户（浏览器，大数据查询页选「生产（执行节点）」数据源）
   │  平台后端（测试服务器，只做编排，不碰生产网络）
   │     ├─ 任务入队（unidata_grid_job）
   │     ▼ WebSocket 推送
   ▼
在线的 client_new 执行节点（用户电脑，随机选一台）──HTTPS──▶ open-d.rta-os.com（政策允许：用户电脑→生产）
   │  执行结果原路回传（HTTP POST）
   ▼
平台后端 ──▶ Web 用户看到查询结果
```

- 连接方向只有「客户端 → 后端」（客户端本来就在调后端接口）与「客户端 → 生产网关」，两条都是政策允许的既有通路；
- **Web 用户零配置零安装**：打开大数据查询页，选新数据源即用；
- **客户端用户零配置**：客户端登录后自动成为执行节点（受权限码约束），无需任何手工设置。

## 2. 通信协议（客户端 ↔ 后端）

通道选型：**WebSocket 为主**（PySide6 自带 QWebSocket，零新依赖；FastAPI 原生支持 WS）。若部署反代不支持 WS 升级，退化为 15 秒长轮询（接口同构，实现时先验证）。

| 消息 | 方向 | 内容 |
|---|---|---|
| 注册 `register` | C→S | 登录凭证 + 客户端信息（hostname/app 版本/client_id） |
| 注册应答 `register_ack` | S→C | 是否接纳为执行节点（**后端按权限码 `unidata:query:worker` 判定**，无权限仅心跳不派单）+ 直接配置（baseUrl/workbenchCode/token，TLS 下发，仅内存缓存，会话内复用；401 时重新拉取） |
| 心跳 `heartbeat` | C→S（30s） | 在线状态维持 |
| 派单 `job` | S→C | job_id、job_type、payload（SQL/maxRows/timeout/engine 等，不含 token） |
| 受领应答 `job_ack` | C→S | 30 秒内未 ack 视为节点失联，任务转派其他在线节点 |
| 结果回传 | C→S（HTTP POST `/unidata/grid/jobs/{id}/result`） | 结果 JSON 或错误信息（网关原文错误转译由后端统一做） |

**派发策略**：在线节点中**随机**选一台（等价负载均衡；预留最少负载扩展）。**超时与重试**：执行超时 = 查询超时（≤600s）+ 60s 缓冲；失联/超时任务最多转派 1 次，再失败置 FAILED 并向请求方返回「执行节点异常」原因。**在线判定**：`last_heartbeat` 距今 < 90s。

## 3. 数据模型（启动 create_all 自动建表）

`unidata_grid_worker`（节点注册表）：worker_id(BigIntPK)、user_name、hostname、app_version、connected_at、last_heartbeat、enabled('1'/'0')。

`unidata_grid_job`（任务表）：job_id(BigIntPK)、job_type(list_databases/list_tables/list_columns/execute_query/probe_engine)、payload_json、status(PENDING/DISPATCHED/RUNNING/DONE/FAILED)、request_user、worker_id、attempt(0/1)、created_at/dispatched_at/finished_at、error_text、result_json(LONGTEXT/TEXT，行数受 maxRows≤10000 约束)。已完成任务保留 24 小时后由定时任务清理。

## 4. 后端改动（`modules/unidata/` 域内扩展）

- **数据源新类型 `unidata_grid`**（沿用既有类型扩展模式）：数据查询配置页可维护（baseUrl/workbenchCode/凭证绑定，无默认引擎——探测决定），列表类型标签「执行节点」；`get_enabled_datasource` 分流新分支；
- **编排服务 `unidata_grid_service.py`**：把查询页六个动作（sources 选项/engines/databases/tables/table-columns/query）翻译为入队 + 等待结果（异步等待，超时即报错）；无在线节点时立即返回中文错误「当前没有在线的生产查询执行节点，请稍后再试」；
- **WS 端点** `ws/unidata_grid`（注册/心跳/派单/ack）+ 结果回传 REST 端点 + 在线节点数查询（供前端徽标）；
- **审计**：每个任务落表（请求人、执行节点、耗时、状态）；直连配置下发单独记审计日志；
- **权限**：新权限码 `unidata:query:worker`（节点资格，授予可信用户）；查询侧沿用 `unidata:query:list`。

## 5. 客户端改动（client_new）

- 登录后启动后台执行节点服务：QWebSocket 连接、心跳、收单→`httpx`（client 侧引入，或用 QtNetwork 实现）调网关→回传；断线自动重连（指数退避）；
- 设置页新增状态区「生产查询执行节点：已连接（累计执行 N 次）」，不展示任务 SQL 与结果内容（避免节点用户窥视他人查询的顾虑，任务内容只在内存）；
- 节点资格由后端权限码控制：无资格的客户端正常使用其余功能，仅不承接任务。

## 6. Web 端改动（最小）

- 数据源下拉出现「生产大数据（执行节点）」类型项，旁边显示在线节点数徽标；
- 选中该源后查询/库表树/引擎探测行为与 UAT 完全一致（后端编排屏蔽差异）；常用 SQL、执行历史、xlsx/csv 结果导出照常；
- 「大批量导出」对该类型禁用并提示原因。

## 7. 能力边界（一期明确不做）

| 能力 | 说明 |
|---|---|
| 大批量导出（>1 万行 ZIP） | 一期不做：单任务结果经节点中转，体积与可靠性待评估；二期可让节点分批执行+分片上传 |
| 门店大数据同步接 prod | 一期不做：定时任务依赖"恰好有节点在线"，不可靠；若要支持需指定常驻节点机 |
| 网关其他接口族（CLI/MCP 专属能力） | 不涉及 |

## 8. 安全与合规

- 生产网关访问全部发生在用户电脑（用户本来就有该网络通路），服务器始终保持零生产网络接触——政策边界内；
- 共享 Key（统一凭证库托管）经 TLS 下发给**有节点资格的用户客户端**，仅存内存；大数据平台侧审计归属为 Key owner，需知悉；
- 节点电脑不落盘任何任务与结果；后端任务表含 SQL 全文（只读查询，便于排障），受平台现有权限体系保护。

## 9. 验收清单

1. 单节点：注册→派单→执行→回传全链路（库/表/列/查询/引擎探测/截断/错误转译）；
2. 多节点随机派发：两台以上在线时任务分布正确；
3. 异常路径：节点领单后断网→30s 无 ack 转派；执行超时→FAILED 文案；无在线节点→立即报错；
4. 权限：无 `unidata:query:worker` 的客户端不承接任务；无 `unidata:query:list` 的用户看不到该数据源；
5. Key 不出现在 WS 报文日志、客户端日志与页面响应（grep 校验）；
6. 心跳断连恢复；服务重启后节点自动重连；遗留任务标 FAILED；
7. `ruff` + unidata 域单测 + `npm run build:prod` + client_new 构建通过；文档同步（本文件 + `web/public/docs/unidata_query.md`/`unidata_datasource.md` + 更新记录）。

## 10. 实施顺序建议

1. 后端：数据模型 + WS 端点 + 编排服务 + 直连配置下发（先用 curl/脚本模拟客户端联调）；
2. client_new：节点服务 + 状态展示；
3. Web：数据源类型 + 徽标 + 禁用提示；
4. 端到端联调（本机两客户端 + 真实 prod 网关）。

## 11. 实施记录（2026-10-29，与设计的差异）

1. **通道复用而非自建 WS**：设计阶段未发现平台已有完整 Agent WebSocket 通道（`module_qtr/service/agent_service.py` 的 `agents` 在线注册表 + `send_message` 分块派发/等待）。实施时**完全复用**该通道（新增 `UNIDATA_GRID_REQUEST_TYPE=10` 与响应映射分支），心跳/注册/重连/分块传输全部继承现有机制；原设计的 `unidata_grid_worker` 注册表与 WS 端点、心跳/ack 协议均不再需要。
2. **无持久化任务队列**：`send_message` 为同步等待语义，无需 PENDING/DISPATCHED 队列表；仅保留 `unidata_grid_job` **审计表**（RUNNING→DONE/FAILED，转派次数落 attempt，DONE/FAILED 保留 24h 惰性清理）。
3. **Key 下发方式**：从"节点注册时拉取"改为**随派发载荷下发**（凭证投影 `resolve_http_headers` 每任务解析，TLS 传输、节点仅内存使用）——无状态、免缓存失效问题。
4. **节点资格**：Agent 通道以 agent_code 标识、无用户绑定，worker 权限码（`unidata:query:worker`）暂不落地；任何在线 client_new 均为节点，密钥下发范围已在用户文档明示（后续如需收紧，可在客户端注册消息中带登录态并由后端校验）。
5. **派发等待超时** = 查询超时（≤600s）+ 60s 缓冲，直接使用 `send_message(timeout_seconds=...)`；超时不重试（查询可能已在网关执行），仅节点掉线（5008）换节点重试一次。
6. **踩坑沉淀**：`HandleResponse` 是 camelCase 别名契约（`statusCode`），测试直接 `HandleResponse(status_code=...)` 传 snake 字段会被 pydantic **静默忽略**并落到默认值 200——测试必须用生产构造器 `handle_response((code, response, message))`。
7. **客户端状态展示**：一期仅实现进程内累计执行计数与日志脱敏，设置页「已连接（累计执行 N 次）」卡片留待后续（client UI 为独立前端工程）。
8. **验证**：新增服务端 14 用例 + 客户端 5 用例；unidata 域回归 91 passed；门店同步回归 52 passed；ruff 通过；`npm run build:prod` 通过；整应用导入冒烟确认路由注册。**待办**：真实生产网关端到端联调（需在环境内选执行节点数据源实测，依赖至少一台在线客户端）。
9. **执行节点能力注册（同日补充）**：用户指出旧版本 client_new 在线时会被随机选中，但其无 `requestType=10` 分支，转发必然失败。补齐能力注册机制——新版 client_new 连接后自动上报 `{"type":"grid_register","version":...}`，服务端在 `agent_service` 维护 `grid_capable_agents` 集合（Agent WS 端点收消息时登记，断开/被接管时移除——`owns_connection` 守卫防止误删新会话的注册），派发与在线徽标都只统计「在线 ∩ 已注册」；无节点错误文案区分「未启动客户端」与「在线但需升级」两种情况。新增 2 个测试用例（在线未注册不派发 / 混合在线只选已注册）。
10. **结果显示执行节点（同日补充）**：`grid_capable_agents` 由 set 升级为 dict（code → 主机名，随 grid_register 上报）；派发元信息（agent_code/attempts）从派发链路透出，`execute_query` 返回 (data, meta)，查询结果 VO 新增 `executor_agent` 字段（网关/直连类型为空），前端结果摘要区展示「执行节点：主机名（编码）」标签；审计表 DONE 行同步记录 agent_code。
11. **「走代理」开关 + 手动选择节点（同日补充，最终形态）**：用户要求按数据源决定是否走代理（UAT 不走、PROD 走），并要求查询时可手动选节点。落地方式：
    - **不再需要专门的 `unidata_grid` 类型**——`unidata_datasource` 新增 `use_agent_proxy` 列（`config/get_db.py` 幂等补列），`uses_agent_proxy(ds)` 纯函数按「类型=unidata_grid 或 (类型=unidata 且开关=1)」双条件判定，存量配置零迁移；`unidata_grid` 类型保留兼容（表单里固定开启、不可关闭）。
    - 编排层（查询/引擎/库/表/字段）一律用 `uses_agent_proxy` 分流，DB 直连类型恒 false。
    - 节点选择：`_resolve_agent(excluded, prefer_agent)` —— 指定节点必须在「在线 ∩ 已注册」内否则报错（**不做静默改派**，与自动模式的掉线转派刻意区分）；手动指定时只尝试一次、不转派；引擎探测在指定节点时**不读也不写缓存**（各节点网关可达性不同，缓存会掩盖真实结果）。
    - 接口：5 个查询相关接口新增可选 `agentCode`（GET 用查询参数、POST query 用 `?agentCode=`），新增 `GET /unidata/grid/nodes` 返回 `[{agentCode, hostname, label}]`。
    - 前端：数据源表单「走代理」开关 + 列表「走代理」列；查询页对开代理的数据源展示「执行节点」下拉（自动选择/具体节点），切换节点重建库树并强制重探引擎；结果区仍展示实际执行的节点。
12. **踩坑修复：断开清理用错集合方法（线上报错）**：`grid_capable_agents` 从 set 升级 dict（code→主机名）后，注册侧改为下标赋值，但端点 `finally` 里的清理仍是 `grid_capable_agents.discard(...)` → `AttributeError`。因该行位于 `owns_connection` 分支最前面，抛错使后续 `manager.disconnect` 与 Agent 离线状态回写全部跳过，`agents` 残留死连接、节点在线状态失真（用户表现为「客户端在线但网站没有可用执行节点」）。修复：抽出 `register_grid_capability` / `unregister_grid_capability`（pop + try/except，幂等、异常安全），controller 不再直接操作注册字典。**规则沉淀：共享可变注册表结构变更必须同步改所有读写点；`finally` 清理链每条语句必须异常安全。**
