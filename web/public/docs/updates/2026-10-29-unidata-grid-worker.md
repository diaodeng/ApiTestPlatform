- 2026-10-29：大数据查询新增「执行节点」（`unidata_grid`）数据源类型，接入生产大数据网关（`https://open-d.rta-os.com`，工作台 `ddw_order`）。

## 背景

平台部署在测试环境，测试服务器到生产网关被网络政策禁止（运维代理/hosts 均不允许），浏览器直连又被生产网关的 CORS 白名单拦截（实测预检 403、无 `Access-Control-Allow-Origin`）。唯一政策允许且技术可行的通路：**用户电脑上的 client_new 客户端与生产网关网络可达**（与用户直接访问大数据平台页面同一网络区）。因此把 client_new 升级为「生产查询执行节点」，网关请求经在线客户端代执行。

实测依据（2026-10-29）：用户电脑 `curl` 到生产/UAT 网关均可达；生产网关 `/api/v1/assets/databases`、`/table-privileges/my`、`/query/execute` 均存在（401 鉴权拦截而非 404），契约与 UAT 一致。

## 工作方式

1. 管理员在「大数据 → 数据查询配置」新增**执行节点**（`unidata_grid`）类型数据源：网关地址 / 工作台编码 / 凭证绑定（与网关类型字段一致，无默认引擎）；
2. 用户打开大数据查询页选中该数据源即用：库/表/字段树、引擎探测、SQL 执行与网关类型体验一致，下拉旁显示「执行节点在线 N」徽标（30 秒刷新）；
3. 每次请求由后端**随机派发给一台在线 client_new**（复用现有 Agent WebSocket 通道，`requestType=10`）执行并回传；节点恰好掉线自动换一台重试一次；无在线节点立即报中文提示；
4. API Key 从统一凭证库解密后随派发经加密通道下发到节点**内存**（不落盘、不写客户端日志、不进浏览器），每次代执行落服务端审计记录（请求人/节点/耗时/状态）。

## 使用前提与限制

- 查询时需有在线的 client_new（任一用户开着即可）；
- **大批量导出（>1 万行）不支持**执行节点类型（分批执行器在服务端，服务端无法直连生产网关）；结果导出 xlsx/csv、常用 SQL、执行历史不受影响；
- 门店大数据同步等服务器侧能力对生产数据源不可用（同因）；
- 网关类型（`unidata`）数据源行为完全不变，本变更对其零影响。

## 涉及改动

- 后端：`modules/unidata/` 新增 `unidata_grid_agent_service.py`（节点池编排）与 `unidata_grid_dao.py` + `unidata_grid_job` 审计表；查询编排/引擎探测按 `unidata_grid` 类型分流（映射代码与网关链路共享）；Agent 通道（`module_qtr/service/agent_service.py`）新增 `UNIDATA_GRID_REQUEST_TYPE=10` 响应类型；新增 `GET /unidata/grid/online-count`。
- 客户端：`client_new/services/unidata_grid_service.py`（网关请求代执行器，仅允许 `/api/v1/` 前缀）+ `agent_server.py` 命令分发接入。
- 前端：数据源类型/表单/列表支持执行节点类型；查询页在线徽标与大批量导出禁用提示。
- 设计文档：`wiki/features/unidata-grid-worker.md`（含备选方案 `unidata-local-bridge.md` 的排查证据）。

## 后续调整（同日）

- **执行节点能力注册**（用户反馈：旧版本 client_new 在线时会被随机选中，但其没有 `requestType=10` 处理分支，转发必然失败）：新版客户端连接建立后自动上报 `grid_register`（携带版本号），服务端维护 `grid_capable_agents` 集合，派发只在「在线 ∩ 已注册」内选择，断开/被新连接接管时移除；旧版本客户端不上报、永不被选中。无节点错误文案区分「未启动客户端」与「在线但需升级」两种情况；查询页「执行节点在线 N」徽标同步改为统计「在线且已注册能力」的节点。
- **结果显示执行节点**（用户提问「本次查询由哪台节点执行，界面看得到吗」）：客户端注册时同步上报主机名，执行节点类型的查询结果摘要区新增「执行节点：主机名（编码）」绿色标签（结果模型新增 `executorAgent` 字段，网关/直连类型为空不显示）；审计表同步记录 agent_code。
- **「走代理」开关 + 手动选择执行节点**（用户提出：配置页应能按数据源决定是否走代理，如 UAT 不走、PROD 走；且查询时能手动选哪台 agent）：
  - 数据源表新增 `use_agent_proxy` 列（启动幂等补列，存量 `unidata_grid` 类型按「类型或开关」双条件判定，无需数据迁移）；数据源表单新增「走代理」开关（仅网关家族展示，`unidata_grid` 固定开启不可改），列表新增「走代理」列。
  - 查询页对开代理的数据源展示「执行节点」下拉：可选「自动选择（随机可用节点）」或指定某台在线客户端（主机名+编码）；选择会透传到库表树、引擎探测、SQL 执行的每一步（查询参数 `agentCode`），**指定节点离线时明确报错、不改派到其他电脑**；切换节点会强制重新探测引擎（不同节点网关可达性可能不同，单节点结果不入缓存）。
  - 新增接口 `GET /unidata/grid/nodes`（可派发节点清单）；查询/库表/引擎等 5 个接口新增可选 `agentCode` 参数。
- **修复：客户端断开报 AttributeError（`'dict' object has no attribute 'discard'`）**：`grid_capable_agents` 由 set 升级为 dict 时，断开清理仍在调 set 的 `discard`；该行位于 WebSocket 端点 finally 清理链最前面，抛错后 `manager.disconnect` 与在线状态回写被跳过，导致 `agents` 残留死连接、节点在线状态不准（表现为「客户端在线但网站没有可用执行节点」）。修复为幂等且异常安全的 `register_grid_capability` / `unregister_grid_capability` 服务函数，清理链不再直接操作字典。
