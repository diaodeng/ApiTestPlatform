# mitmproxy 直通域名（TLS 层 ignore_hosts）与设置链路化改版

- 日期：2026-11-06
- 状态：已实施
- 域：client_new（桌面客户端 / mitmproxy 服务）

## 背景与动机

链路能力边界分析确认：证书固定（pinning）、mTLS、自带证书库（JVM/Firefox）应用经 MITM 代理必然握手失败，属密码学上无法解密的流量；业界标准解法是**按域名直通**——代理不解密不缓冲，TCP 原样转发，让真实客户端与真实服务端直接完成 TLS 握手。mitmproxy 原生支持 `ignore_hosts` 选项，客户端此前未暴露。

同时用户反馈设置弹窗按功能罗列难以理解各配置的**作用域/优先级/条件**（过滤、包含、排除、透传、直通分别作用在链路哪一段），需链路化重组。

## 源码核实（mitmproxy 12.2.3，addons/next_layer.py）

- `ignore_hosts` 匹配候选串**固定为 `host:port` 形式**（服务器地址 IP、HTTP Host 头、TLS SNI）；
- 使用 `re.search(rex, host, re.IGNORECASE)` 子串匹配；
- 匹配发生在 **TLS 握手之前**，唯一判定依据是域名（SNI）或 IP——按数据类型判断原理上不可能（内容还是密文）；
- 因此用户输入 `example.com` 必须转换为 `(^|\.)example\.com(?:\d+)?$`：`(^|\.)` 保证域边界（不误伤 `notexample.com`）且天然含全部子域；`(?::\d+)?$` 兼容候选串端口后缀；
- local 模式下 SNI 与目标 IP 均作为候选，域名与 IP 字面量都可命中。

## 方案设计

### 配置与转换

- `MitmProxyConfigModel` 新增 `passthrough_enabled: bool = False` / `passthrough_domains: str = ""`；
- 纯函数模块 `services/mitmproxy_service/passthrough_domains.py`：`normalize_domain_token`（去空白/小写/剥 `*.` 与前导点/协议头/路径/尾部端口）+ `build_ignore_hosts`（`*` 段通配转 `[^.]*`、其余转义、域边界前缀 + 端口锚定、去重保序）；
- `helper_process._build_master`：启用时把正则列表传入 `Options(ignore_hosts=...)`；
- **重启敏感字段**（Options 构建时传入）：`mitm_api.RESTART_SENSITIVE_FIELDS` 登记两项，保存后走现有自动重启链路。

### 设置弹窗链路化改版（交互设计）

1. **首屏「处理链路与优先级」表**（chain-table，紧凑样式）：6 行 = 环节顺序（0~5）/ 环节与作用层 / 配置位置 / 命中后效果——一眼看清"先命中先生效，命中后哪些环节不再执行"；
2. **分组按链路顺序重排**，组名标注作用层：基础配置 → 直通域名（TLS 层）→ 流量过滤（观察层）→ Mock 链路（启用/包含/排除/本地规则/附加头/Body 统一归组）→ 流式透传（Body 层）→ WebSocket 监控 → 延迟设置；
3. **include/exclude 从"过滤与拦截"移入"Mock 链路"组**：它们本就是 Mock 链路的作用域筛选，原位置易误解为也影响记录/断点；
4. 直通域开关联清单显隐（隐藏不清空），tip 说明典型场景与重启语义。

## 关键决策与坑

| 决策点 | 结论 | 原因 |
| --- | --- | --- |
| 域名匹配口径 | 域名自动含全部子域，`*.a.com` 归一化后与裸域等价 | 简单可预测；用户极少需要"恰好一层子域" |
| `*` 通配 | 段内通配转 `[^.]*`（如 `10.1.2.*`） | 覆盖 IP 网段的常见诉求，转义后正则必然合法 |
| 热生效还是重启 | 重启敏感（自动重启） | ignore_hosts 在 master 构建时传入；mitmproxy 选项虽支持热更，但保持与 port 等同套语义，避免两套生效机制 |
| 直通流量是否显示 | 不显示（无可解密内容） | "直通占位行"需挂连接层钩子，列为可选二期 |
| 数据类型判断 | 不支持（TLS 层无内容） | 按内容类型放行 body 是流式透传的职责，层级分工 |

## 测试与验证

- `tests/test_passthrough_domains.py` 8 用例：裸域/子域/端口后缀兼容/IP 字面量/通配/归一化变体/去重保序/空清单/正则可编译；
- 相关回归 67/67 全过（含流式透传/LRU/ws/本地 mock/编码链）；`mitm.js` node 语法检查通过；helper master 装配含 ignore_hosts 断言冒烟通过。

## 部署注意

- 仅客户端改动：**client_new 需重新打包**；服务端零改动、无库表变更；
- 旧配置无新字段（extra=allow 默认关闭），行为不变；
- 用户说明：`web/public/docs/client/mitm-proxy.md` 新增「直通域名」专节 + 链路总览加入 TLS 层环节 + FAQ 证书固定条目更新；更新记录 `updates/2026-11-06-mitm-passthrough-domains.md`。
