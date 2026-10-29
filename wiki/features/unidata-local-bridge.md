# 大数据本机桥接直连方案（prod 接入，提案待评审）

> 状态：**已由执行节点池方案替代**（见 `unidata-grid-worker.md`），本文保留作为网络约束排查证据与备选设计，不再实施。
> 关联：`wiki/features/unidata-datasource-management.md`（现有数据源体系）、`web/public/docs/unidata_query.md`（现有查询页）。

## 1. 背景与约束（2026-10-29 实测）

平台部署在测试环境（`https://testautotest.rta-os.com`），需要接入生产大数据网关 `https://open-d.rta-os.com`（工作台 `ddw_order`）。网络/政策约束如下：

| 链路 | 状态 | 证据 |
|---|---|---|
| 测试服务器 → prod | **政策禁止**（运维代理、hosts 均不允许配置） | 运维明确答复；UAT 靠 hosts 已通 |
| 测试服务器 → UAT | 通（hosts 映射） | 现网使用中 |
| 用户电脑浏览器 → prod | **网络可达，但被网关 CORS 白名单拒绝** | 页面 fetch 报 `No 'Access-Control-Allow-Origin'` |
| 用户电脑原生程序 → prod | **可达** | curl 实测：`OPTIONS` 403（CORS 层拒 Origin）、`GET /api/v1/assets/*` 401（到鉴权层）、UAT 同模式 |
| 生产网关接口契约 | 与 UAT 一致 | `/api/v1/assets/databases`、`/table-privileges/my`、`/query/execute` 均存在（401 而非 404） |
| 网关 CORS 机制 | 存在白名单（Spring 风格 `Vary: Origin`），未放行平台域名 | 预检 403；加白名单属对方配置变更，**方案不依赖** |

排除项：服务器侧任何通路（代理/hosts/跳板）——政策不允许；浏览器直连——CORS 死锁，除非对方加白名单；浏览器扩展（Tampermonkey）——每用户安装、密钥进浏览器，不作为正式形态。

## 2. 方案：本机桥接直连

核心思想：**政策允许「用户电脑 → 生产」（用户本来就在用大数据平台页面），禁止「测试服务器 → 生产」**。因此把网关访问从服务器搬到用户电脑上的一个小型本地服务（桥），平台页面通过回环地址与桥通信，桥负责注入鉴权并转发网关。

```
浏览器（testautotest.rta-os.com 大数据查询页）
   │  fetch http://127.0.0.1:8765/...        ← 跨到本机回环，由「桥」返回我们自控的 CORS 头
   ▼
本机桥接服务（用户电脑，server venv 运行，约 300 行单文件）
   │  注入 Authorization: Bearer <token> + workbenchCode
   ▼
https://open-d.rta-os.com/api/v1/assets/*   ← curl 已实测可达
```

合规口径：数据流 = 用户已授权电脑 ↔ 生产网关，与用户直接使用大数据平台 Web 页面等价；**API Key、SQL、查询结果均不经过测试服务器、不落平台数据库、不进浏览器 JS 变量**（Key 只在本机配置文件里）。

## 3. 本地运行形态（Phase 0，平台代码零改动）

### 3.1 文件与依赖

- 新增 `tools/unidata_bridge.py`（单文件，FastAPI + uvicorn + httpx）；
- 用 **server 现有 venv** 运行，零新依赖：`server\.venv\Scripts\python.exe tools\unidata_bridge.py`；
- 通过 `sys.path` 复用平台纯函数工具（不 import DAO/service，无 DB/配置依赖）：
  - `modules/unidata/util/unidata_format_util.py`（`extract_payload_rows` / `strip_highlight`）；
  - `modules/unidata/util/unidata_sql_guard.py`（只读预校验 + sqlglot Spark 方言解析，本地 fail-fast）。

### 3.2 配置与启停

```text
# 一次性：生成配置模板后手工填 token（不走命令行参数，避免进 shell 历史）
server\.venv\Scripts\python.exe tools\unidata_bridge.py --init

# 配置文件：%USERPROFILE%\.unidata-bridge\config.json
{
  "base_url": "https://open-d.rta-os.com",
  "workbench_code": "ddw_order",
  "token": "unid****（完整 API Key，仅存本机）",
  "port": 8765,
  "allowed_origins": ["https://testautotest.rta-os.com"]
}

# 日常启动（保持窗口开启；Ctrl+C 停止）
server\.venv\Scripts\python.exe tools\unidata_bridge.py
```

- 监听 **`127.0.0.1` only**；端口占用则启动失败并提示改 `port`；
- 启动后浏览器打开 `http://127.0.0.1:8765/` 即 Phase 0 自带极简查询页（引擎下拉、库/表选择、SQL 编辑、结果表、复制/CSV 导出、本机历史）——目标是「今天能查 prod」，不追求与平台页功能对齐。

### 3.3 桥的接口契约（镜像平台后端 API 形状，为 Phase 1 复用铺路）

| 桥端点 | 行为 | 转发到网关 |
|---|---|---|
| `GET /health` | 存活探测；返回 `{status, baseUrl, workbenchCode, token 掩码}`，**永不回传完整 token** | — |
| `GET /unidata/sources` | 合成 1 条虚拟源 `local_bridge`（本机直连 · prod） | — |
| `GET /unidata/sources/local_bridge/engines` | 逐引擎 `SELECT 1` 真实探测（kyuubi/starrocks） | `POST /api/v1/assets/query/execute` |
| `GET /unidata/sources/local_bridge/databases` | 分页拉全量（pageNo/pageSize≤100，翻页保护 ≤20 页） | `GET /api/v1/assets/databases` |
| `GET /unidata/sources/local_bridge/tables` | `keyword`+`searchScope=库名`，剥高亮后按精确库名过滤 | `GET /api/v1/assets/tables` |
| `GET /unidata/sources/local_bridge/table-columns` | 表详情（字段名/类型/备注） | `GET /api/v1/assets/table-detail` |
| `POST /unidata/sources/local_bridge/query` | 本地只读预校验（guard）→ 转发；响应映射为平台查询结果结构（含截断标记/耗时） | `POST /api/v1/assets/query/execute` |

统一响应包装与平台一致（`code=200` 风格，以 `web/src/utils/request.js` 解析为准），转发遵循网关契约：除 `GET /api/v1/tools` 外显式携带 `workbenchCode`；`X-User-Account` 由 Open 按 Key owner 自动补齐，无需配置。

### 3.4 跨域与预检处理（桥自控，不依赖框架默认值）

- 桥对**所有请求**校验 `Origin`：在 `allowed_origins` 白名单内放行；`Origin` 缺失（curl / 同源 mini 页）放行；其余一律 `403` 拒绝——防止任意网页对回环地址的驱动式请求；
- `OPTIONS` 预检手工应答，头集合：
  `Access-Control-Allow-Origin: <白名单源>`、`Access-Control-Allow-Methods: GET, POST, OPTIONS`、`Access-Control-Allow-Headers: <回显请求>`、
  **`Access-Control-Allow-Private-Network: true`**（Chrome/Edge 公网页面 → 本机回环的 PNA 预检必需）、`Access-Control-Max-Age: 600`、`Vary: Origin, Access-Control-Request-Method, Access-Control-Request-Headers`；
- 实际响应统一补 `Access-Control-Allow-Origin`。

## 4. 平台集成（Phase 1，仅前端，后端零改动）

- `web/src/api/unidata/index.js`：新增 `bridgeRequest()` 封装（baseURL 指向 `http://127.0.0.1:8765`，超时与错误转译对齐现有 request）；
- `web/src/views/unidata/index.vue`：
  - 页面加载时探测 `GET /health`（800ms 超时）；在线则在数据源下拉追加虚拟项「本机直连（prod · 桥接）」，离线置灰 + tooltip「未检测到本机桥接服务，请启动 unidata_bridge」；
  - 选中虚拟源时，sources/engines/databases/tables/table-columns/query 六类调用切换到桥地址；其余能力（常用 SQL、执行历史、xlsx/csv 结果导出）**天然照常工作**（不依赖网关路径）；
  - 「大批量导出」对虚拟源禁用并提示原因（见 §6）；
- 后端 `unidata_datasource` 表、数据查询配置页**均不动**（虚拟源不落库，属本机形态）。

## 5. 安全设计

1. Key 仅存 `%USERPROFILE%\.unidata-bridge\config.json`（用户目录，按用户隔离）；任何接口/日志只出现掩码；
2. 桥仅绑定回环地址 + Origin 白名单双重约束；
3. SQL 与结果不落盘（除用户主动导出）、不上送测试服务器；日志只记端点/状态码/耗时/trace-id，不记 SQL 全文与 token；
4. 桥是只读透传，网关侧本就仅支持单条只读语句，桥端 guard 预校验做第二道防线；
5. 同机信任模型：桥开启期间本机进程可直接调用（与你电脑上已安装使用的 `unidata-cli` 等价，无额外放大）。

## 6. 能力边界（明确不支持）

| 能力 | prod 桥接 | 原因 |
|---|---|---|
| 交互式查询/库表浏览/结果导出 xlsx/csv/常用 SQL/历史 | ✅ | 走桥 |
| 大批量导出（>1 万行 ZIP） | ❌ | 服务端分批执行器在测试服务器，无法触达网关（政策） |
| 门店大数据同步（定时任务/手动同步）对 prod | ❌ | 同上；UAT 链路不受影响 |
| 引擎选择 | 跟随探测结果 | 生产未确认 StarRocks，探测为准 |

## 7. 验收清单

1. `curl`（无 Origin）调 `/health`、`/databases` → 200 / 网关原文透传；
2. `curl -H "Origin: https://evil.com"` → 403；
3. 平台页面预检 → §3.4 头集合齐全（含 PNA）；
4. 全链路：引擎探测 → 库 → 表 → 字段 → 查询（含截断、超时、权限错误转译）；
5. token 不出现在任何响应体与日志（输出全文 grep 校验）；
6. 桥未启动时页面虚拟源置灰，平台原有 UAT 数据源完全不受影响；
7. `npm run build:prod` 通过；Phase 0 手工冒烟记录进更新日志。

## 8. 后续正路（方案不依赖）

实测表明网关具备 CORS 白名单机制（预检 403 + `Vary: Origin`）。若大数据平台团队日后将 `https://testautotest.rta-os.com` 加入白名单，平台页面可原生直连，桥与虚拟源即刻退役；届时密钥下发方式需单独评审（建议维持「Key 不进浏览器」，改为网关侧放行 + 平台后端签发短时效直连票据的形态，另行设计）。
