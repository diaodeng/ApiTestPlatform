# 本地文件 Mock（mitmproxy 大响应模板）

- 日期：2026-11-05
- 状态：已实施
- 域：client_new（桌面客户端 / mitmproxy 服务）

## 背景与动机

mock 响应模板存于服务端 `qtr_rule_response.body_template`（longtext）。当模板达到十几 MB（如 15MB 的套餐商品 JSON）时暴露出一系列问题：

1. **入库困难**：单包写入超过 `max_allowed_packet=16MB`（2026-11-05 更新 2068574518402048 时实测，最终靠事务内分块 CONCAT 追加写入）；
2. **链路浪费**：每次命中都要走"客户端代理 → 远程 mock 服务"探测 + 15MB 响应体网络回传；
3. **维护不便**：大 JSON 在网页表单里编辑几乎不可操作。

结论：大数据量响应模板不适合入库，改为**客户端本地文件 Mock**——规则值指向本地文件，命中后代理直接读文件构造响应，服务端零改动。

## 方案设计

### 匹配优先级（语义拍板记录）

```
流量过滤 → 本地文件 Mock → 断点 → 远程 mock 探测 → 真实请求
```

- 本地规则命中即**短路远程 mock 探测**（远程即使有同名规则也不再看）；
- 断点仍在本地 mock 之前（断点先行暂停，放行后才进入 mock 阶段）——与原"断点→远程 mock"顺序一致，仅在其间插入本地规则检查；
- 本地规则按列表顺序取**第一条命中**；
- 本地规则**未命中**落回远程探测链路，行为与改造前完全一致。

### 数据模型

`model/config.py`：

- `LocalMockRuleModel`：id/name/enabled/match_type(exact|prefix|contains|regex)/method(ANY|GET|...)/path/status_code/content_type/extra_headers/delay_ms/file_path；
- `MitmProxyConfigModel` 新增 `local_mock_enabled: bool` + `local_mock_rules: list[LocalMockRuleModel]`；
- 模型本身 `extra="allow"`，旧配置文件无新字段可正常加载（实测单测覆盖）；
- 两个新字段**均不进 `RESTART_SENSITIVE_FIELDS`**：保存后走 `_send_command("update", config=...)` 热下发，代理运行中也立即生效。

### 核心模块 `services/mitmproxy_service/local_mock.py`

- `match_local_mock_rule(rules, method, path)`：纯函数匹配。路径去 query、忽略大小写；正则编译失败记日志跳过该规则继续后续匹配（不因规则配置错误中断整体链路）；
- `LocalMockFileCache`：按 `(mtime, size)` 快照缓存文件字节。命中且快照一致直接复用，不一致（文件被编辑）自动重读——**用户直接改本地 JSON 文件，下一次请求即生效**；线程安全（事件循环 + 线程池双端访问）；模块级单例跨代理会话保留；
- `load_local_mock_content`：`asyncio.to_thread` 读盘，大文件不阻塞事件循环（项目铁律：同步 IO 禁上事件循环）；
- `build_local_mock_headers`：content-type 兜底 application/json；附加头中同名 content-type 忽略（以"响应格式"字段为准）；不设 Content-Length/Content-Encoding（与远程 mock 透传黑名单 `MOCK_RESPONSE_HEADER_SKIP` 同口径）。

### 接入点 `mock_handle.py`

`request()` 在 mock 开关 + include/exclude 之后、远程 httpx 探测之前插入本地规则检查；命中走 `_apply_local_mock`：

- 顺序：规则延迟（delay_ms）→ 读文件 → `Response.make(status, content, headers)`；
- **文件读取失败的语义**：规则已命中视为"该路径就该被 mock"，返回 500 + 错误文本，不放行真实请求也不探测远程 mock——便于发现文件被移动/删除（若放行真实请求，故障会被静默掩盖）；
- 命中后 `item.mock_source = "local-file(文件名)"`，FlowItem 新增字段随 `asdict` 全量透传到前端。

### UI（`ui_web/static/js/pages/mitm.js`）

- 设置弹窗"Mock 与请求改写"分组内新增「本地文件 Mock」区块：总开关 + 规则表格 + 新增按钮；
- 规则编辑子弹窗：匹配方式/方法/路径/状态码/响应格式（5 预设下拉）/附加头/延迟/文件选择（复用全局 `choose_file` 桥接）/启停；
- 表格行内启用/停用、编辑、删除（删除有确认弹窗）；所有改动随"保存配置"统一提交；
- 流量列表命中行显示「本地」chip（悬停显示 mock_source 全文）。

## 关键决策与坑

| 决策点 | 结论 | 原因 |
| --- | --- | --- |
| 为什么不放服务端 | 服务端读不到用户本地文件；传文件到服务器只是问题搬家 | 部署拓扑决定的 |
| 为什么不 gzip 入库 | 治标不治本，命中仍走 15MB 网络传输 | 链路延迟与内存问题不解决 |
| 文件读取失败返回 500 而非放行 | 见上 | 故障显性化 |
| mock_source 放 FlowItem 而非 metadata | asdict 全字段透传，metadata 不序列化 | 序列化链路决定的 |
| 缓存快照用 mtime+size 而非 hash | 读文件前只 stat 一次，15MB 文件 hash 成本高 | 性能 |

## 测试与验证

- `tests/test_local_mock.py` 16 用例：匹配四模式口径、query 剔除、大小写、方法过滤、正则非法跳过、停用/空路径跳过、首条命中、附加头解析、content-type 去重与兜底、缓存 mtime 失效、缺文件抛错、配置默认值与旧配置兼容；
- 契约：`MitmProxyConfigModel` 旧配置文件兼容（extra=allow）有单测锁定。

## 部署注意

- 仅客户端改动：**client_new 需重新打包**；服务端零改动；
- 存量 15MB 数据（rule_response_id=2068574518402048）迁移到本地规则后，建议在平台上把该响应模板收缩回小模板或禁用；
- 旧版客户端读新配置文件无影响（新字段被 pydantic extra=allow 静默接受，旧版不消费）。
