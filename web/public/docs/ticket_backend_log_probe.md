# 后端日志探查（工单 AI 取证扩展）

## 功能简介

后端日志探查用于在工单排查时，按 TraceID（tid）到**后端应用容器**内检索应用日志，作为 POS 门店日志之外的第二类日志证据。典型场景：

- POS 门店日志看不出问题（POS 端正常），需要确认请求在后端各服务（交易端、订单、结算、促销等）的处理情况；
- 已从 POS 日志/报文中提取到 tid，想快速定位该请求在后端哪些应用出现过、拉回具体日志行；
- 纯后端问题工单（无 POS 日志），人工拿到 tid 后直接查询。

功能由**服务端下发、Agent（桌面客户端）执行**：Agent 所在机器需能访问实例枚举接口与终端网关（通常为办公网/VPN 环境）。

## 入口与接口

当前一期提供后端接口（前端页面后续版本接入，可先用 API 工具或后续页面调用）：

| 接口 | 说明 |
|---|---|
| `POST /ticket/backend-log/probe` | 执行探查（需登录，权限 `ticket:logpull:query`） |
| `GET /ticket/backend-log/config` | 查看配置（脱敏，不含凭证） |

`probe` 请求体（JSON）：

| 参数 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `agentCode` | string | 是 | 执行探查的 Agent 编码（该 Agent 需在线且网络可达目标端点） |
| `action` | string | 是 | `locate`=探测哪些应用有该 tid 日志（参与图谱）；`fetch`=拉取日志内容；`list-apps`=列出可用应用 |
| `tid` | string | locate/fetch 必填 | 三段式 trace 标识，如 `abcdef0123456789.128.1793673961853`（三段：设备标识.span.毫秒时间戳） |
| `apps` | string[] | 否 | 限定探测的应用编码列表；缺省使用配置里标记为默认候选的应用 |
| `all` | bool | 否 | `true` 时探测注册表全部应用 |
| `maxLines` | int | 否 | fetch 每应用最大拉取行数（上限 1000，默认 200） |
| `includeLarge` | bool | 否 | fetch 是否追加扫描大文件当天分片（2G 级文件，分钟级耗时；默认关闭） |

## 使用前提（管理员配置）

功能依赖 sys_config 配置键 `ticket.logPull.backendLog`（JSON），需管理员预先配置。字段与影响：

| 字段 | 默认 | 说明 |
|---|---|---|
| `enabled` | `true` | 总开关，关闭时 probe 接口直接拒绝 |
| `endpoints.enumBaseUrl` | 无 | 实例枚举接口完整 URL（Pod 列表查询） |
| `endpoints.terminalWsBaseUrl` | 无 | 终端 WebSocket 网关基础地址（`wss://` 前缀） |
| `credentialBindingId` | 无 | **统一凭证绑定 ID**（http_cookie 投影类型）；服务端每次探查时解析出 Cookie 随任务下发 Agent，仅内存使用、不落盘、不写日志 |
| `enumParams.versionType` / `zone` / `groups` | 环境相关 | 实例枚举的版本类型、机房、分组（通常 blue/gray/green） |
| `logBase` | `/web/logs/app` | 容器内日志根目录（目录发现起点；实际目录=根目录/{projectCode}/{appCode}/，按"最近 60 分钟有写入"过滤活跃目录） |
| `tidGrepMode` | `auto` | tid 匹配策略：`full`=完整三段精确匹配（推荐，零噪声）；`segment`=仅按第一段（设备标识，噪声大，仅特殊场景）；`auto`=先完整匹配、无命中再用"第一段+毫秒时间窗（±5 秒，`tidTimestampWindowMs` 可调）"兜底 |
| `apps` | `[]` | 应用注册表：每个应用含 `appCode`（应用编码）、`name`（显示名）、`sysCode`/`rdmsCode`/`domain`/`projectCode`（实例枚举与日志目录推导参数）、`defaultCandidate`（是否默认候选）、`enabled` |
| `caps.*` | 见下 | 限额：`locateFilesPerPod`（locate 每应用最多列出文件数，20）、`fetchLinesPerPod`（fetch 每应用行数，200）、`smallFileMaxBytes`（小文件阈值 200M——小于它的文件才会被默认扫描，实测大于它的 2G 级文件 grep 一遍需 8-40 秒）、`activeDirMinutes`（活跃目录判定窗口 60 分钟）、`podTimeoutSec`（单 Pod 命令超时 30 秒）、`podListTtlMinutes`（Pod 列表缓存 10 分钟） |

> **凭证有效性**：实例枚举接口要求登录态（完整 Cookie），有效期通常较短（如 7 天），过期后探查会返回"实例枚举请求失败"并附凭证指纹。需要到凭证管理中更新对应凭证内容。

## 工作原理（简要）

1. 服务端读取配置、解析凭证，组装运行时参数随请求下发 Agent（凭证仅内存传递）；
2. Agent 枚举目标应用的全部实例（Pod），发现活跃日志目录（等价于在容器里执行 `log` 命令的目录定位逻辑，并按"最近有写入"过滤掉已销毁实例的残留空目录）；
3. 在容器内执行**只读**命令（`grep/ls/find/head` 白名单，含 `timeout` 保护）：locate 用 `grep -rlF` 列出命中文件，fetch 用 `grep -m N -nHF` 拉取命中行（带文件名与行号）；
4. Agent 把结果 JSON 回传服务端；fetch 可选把日志文本落到本地证据目录（`evidenceDir` 参数，供 AI 分析链路留痕）。

## 注意事项与常见问题

- **"未发现活跃日志目录"**：该应用近 60 分钟内没有任何日志写入（服务全停或目录被清理），可调大 `caps.activeDirMinutes` 或确认应用状态。
- **locate 有命中但 fetch 为空**：命中行在大文件当天分片里（如入口拦截层日志，单文件 2G+），默认 fetch 不扫大文件；带 `includeLarge: true` 重试（分钟级耗时），或接受 locate 的文件清单作为结论。
- **日志已滚动清理**：实例滚动重启后旧 IP 目录可能被清理，过期 tid 的日志可能已物理删除，探查无结果属正常——排查要趁日志还在。
- **tid 三段式校验失败**：tid 必须是 `十六进制.数字.13~14位数字` 形态；POS 设备日志里的 tid 末段通常是 14 位（毫秒+序号），后端日志里是 13 位（纯毫秒），两种都支持。
- **凭证过期**：报"实例枚举请求失败"且带 401/凭证指纹时，更新统一凭证里的 Cookie。
- **安全边界**：Agent 端远程命令白名单校验（只读探查命令），参数（tid/应用/日期/行数）全部经转义拼接，不接受任意 shell。
- **Agent 需要重打包部署**：本功能涉及客户端新增代码，老版本 Agent 不支持（服务端下发会得到"请求类型错误"）。
