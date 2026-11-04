# 工单后端日志拉取（AI 取证扩展）详细设计

> **实施状态（2026-11-04）：一期+二期+独立菜单页/关键字模式已实施并提交（3c81b7f1 一期 / e1117c2c 二期 / f8cb1f6d prod 500 修复 / 7e8c3189 独立页+关键字）。**
>
> 独立菜单页与关键字模式（2026-11-04，7e8c3189）：
> - **独立菜单页**：`web/src/views/ticket/backendLogProbe/index.vue`，菜单 key `ticket.backendlog.probe`（perms.py C 菜单注册，lifespan 自动同步，权限复用 `ticket:logpull:query`）——用户诉求"后端日志查看不依赖工单，任意 tid/关键字都能查，后端是同一套"；
> - **关键字模式**：`probe_service.build_keyword_keys`（去重剔空/单键≤128/最多 5 个）→ locate/fetch 新增 `grep_keys` 参数（优先于 tid），纯固定串走既有 plain 键路径（`grep -F` `-e` 多键 OR 合并，引号保护天然安全）；fetch 落盘名用首键摘要、locate 缓存键按关键字集合；Agent 路由 `backend_log_query_service` 透传 keywords 并放宽校验（tid 与 keywords 至少其一）；
> - **服务端**：VO `keywords` 字段+归一化、编排/controller 透传（纯增量兼容）；
> - 测试：client_new 22 用例（关键字 6 例）+ 服务端探查回归 14 用例全过；`npm run build:prod` 通过。
>
> 二期（2026-11-04）落地内容：
> - **AI 取证准备（服务端）**：`server/modules/ticket/service/ai/ticket_ai_backend_log_evidence_service.py`（配置读取/tid 提取/LOG_PROBE_RUNTIME 组装/提示词段）；`ticket_ai_analysis_service.py` `_process_task` 接入（旁路语义：功能未开/未提取 tid/凭证失败 → 跳过该数据源不阻断分析），LOG_PROBE_RUNTIME 并入 providerEnv 下发，`backendLogTid` 顶层随 payload 下发。
> - **预拉取（Agent 端，方案②）**：`client_new/services/backend_log_evidence_prefetch.py`——worker 启动前在 Agent 进程内（沙箱外）执行 fetch 落 `workspace/evidence/backend_logs/`（INDEX.md 索引 + 按应用日志文件），随后立即从 providerEnv **剥离** LOG_PROBE_RUNTIME（Cookie 绝不进 worker 进程环境——claude 分支会把 providerEnv 全量并入进程环境）。AI 在沙箱内只读 evidence 文件。
> - **保存端点**：`PUT /ticket/backend-log/config`（权限 ticket:logpull:config，校验 endpoints 必填/apps 数组且 appCode 唯一；credentialBindingId 缺省沿用原值不清空）。
> - **前端**：工单详情-日志拉取页签新增"后端日志探查"折叠面板（`web/src/components/ticket/BackendLogProbePanel.vue`，tid 从工单内容快捷提取/应用范围/locate 图谱/fetch 结果）；同步自动化页"来源与拉取"页签新增配置卡（`web/src/views/ticket/syncAutomation/components/BackendLogConfigCard.vue`，主开关/端点/匹配策略/应用注册表表格编辑）；API 封装 `web/src/api/ticket/logPull.js`。`npm run build:prod` 通过。
> - 测试：Agent 端预拉取单测 8 用例（`client_new/tests/test_backend_log_evidence_prefetch.py`）+ 服务端取证准备单测 14 用例（`server/tests/test_ticket_ai_backend_log_evidence.py`）+ 一期 16 回归 + AI 分析回归 24 全过；ruff 新文件零错误。
>
> 已落地代码（一期）：
> - Agent 端执行器核心：`client_new/services/backend_log_probe/probe_service.py`（配置加载/Pod 枚举/终端 WS/locate/fetch/目录活性过滤/分级扫描）；
> - Agent 端 CLI：`client_new/services/backend_log_probe/log_probe.py`（locate/fetch/list-apps，退出码 0/2/3/4）；
> - Agent 端请求处理：`client_new/services/backend_log_query_service.py` + `agent_server.py` 路由 `RequestTypeEnum.backend_log_query = 11`；
> - 服务端编排：`server/modules/ticket/service/log_pull/ticket_backend_log_probe_service.py`（sys_config 配置读取 + 凭证解析 + `send_message_cross_process` 下发）；
> - 服务端 HTTP 入口：`server/modules/ticket/controller/ticket_backend_log_controller.py`（POST `/ticket/backend-log/probe`、GET/PUT `/ticket/backend-log/config` 脱敏，权限复用 `ticket:logpull:query`/`ticket:logpull:config`）；
> - 单测：`client_new/tests/test_backend_log_probe.py`（16 用例，命令构造/键生成/白名单/配置加载，不触网）。
>
> **实测关键修正（实施中发现，已回写 §9）**：联合键管道顺序必须"毫秒窗过滤在 head 之前"（否则 -m 名额被同设备其他请求行耗尽、过滤输出恒空）。
>
> 待实施（三期可选增强）：locate 参与图谱按 tid 跨任务缓存复用；AI result evidence 字段与 INDEX.md 引用格式对齐增强。（原三期"凭证临期提醒"已按用户要求升级为凭证域通用能力，独立实现见 `wiki/features/credential-alert.md`，提交 4f4c4ac6。）

> 2026-11-03 设计稿。背景：工单 AI 分析目前只有 POS 日志 + 版本号两类证据，
> 纯后端问题（POS 日志正常但后端服务异常）无料可析。本设计引入"后端应用日志"作为第三类
> 证据源：按 TraceID 到后端应用容器内 grep 日志。执行形态双实现（Agent 端为主、服务端为备），
> AI 分析会话内可自主调用工具现场拉取。**开源合规硬约束：代码零公司内容，全部端点/应用/路径/
> tid 正则进 sys_config 配置。**

## 1. 背景与结论演进

| 事项 | 结论 |
|---|---|
| 移植来源 | `rta-cpos-tools/tid-rdms-log-analyzer/dmall-log-puller`（Node 直连版），不移植 RDMS Playwright 版（有头浏览器+剪贴板无法无人值守） |
| 连通性 | 本机（VPN）可达；**集群 Pod 出口不通**（2026-11-03 于 cpos-test-tools Pod 实测 cmdb-api 与 symphony 443 全超时）→ 服务端直拉暂不可用，主形态走 Agent |
| 鉴权 | JWT 7 天整有效期；**纯 Bearer 头不够**（40001），必须携带完整 Cookie（至少 login_token 原文）；Symphony 终端 WS **免鉴权实锤**（101 握手+回显成功），Cookie 仅实例枚举步骤需要 |
| 应用列表 | 不每次拉 CMDB（凭证无法自动续期）；全局应用注册表（~15 个 POS 相关应用）+ 模块候选集 + 运行时 locate 探测精确定位 |
| tid 格式 | 三段=设备标识.span.毫秒（末段 13/14 位并存：设备端 14 位=毫秒+序号，后端 13 位纯毫秒）；**grep 策略 auto：完整 tid 精确（入口原样记录，零噪声）→ 兜底"第一段+毫秒窗"**；第一段单独 grep 禁用（=设备全部日志，117K 行噪声） |
| locate 语义 | **不做命中即停**：链路串行穿透（网关→订单→结算→促销），故障往往在后续应用；全候选集探测产出"参与图谱"（app→{pods,hitPods,files}），按 tid 缓存任务期复用 |

## 2. 架构总览

```
取证计划（ticket_module_data_scope，另一设计，见记忆 ticket-backend-log-pull-design）
  └─ 后端日志数据源
       ├─ AI 自主拉取（主形态）：worker 工具清单注册 CLI 工具，evidence/ 目录留痕
       ├─ 双执行器：agent（CLI 工具本体）/ server（同契约 async 方法），配置 executor 切换
       └─ Web 查询入口：工单详情页 tid+应用 → agent 任务代理（request/response，不做帧中继）
```

### 双实现边界

| | Agent 执行器 | 服务端执行器 |
|---|---|---|
| 位置 | client_new `services/backend_log_probe/` | server `modules/ticket/service/log_pull/backend_probe/` |
| WS 客户端 | `websockets` 库 | 同库（两端各自声明依赖，不跨工程共享代码） |
| 触发 | ① AI worker 工具调用（主）② requestType=backend_log_query 任务 | ① Web 手工查询兜底 ② executor=server 强制 ③ 集群白名单批后 |
| 产物 | workspace `evidence/backend_logs/` + manifest | 服务端任务产物区 + **同构 manifest**（executor 字段区分） |
| 凭证 | 任务 env 注入即用即弃 | 服务端解析仅内存传递 |

`executor=auto`：AI 自主链路永远 Agent CLI（现场拉取无跨进程往返）；Web 手工查询 agent 优先、离线且服务端可达时回落服务端执行器、都不可用明确报错。决策写审计。

## 3. CLI 工具契约（log_probe）

```bash
log_probe locate --tid <traceId> [--apps a,b,c] [--all] [--date YYYY-MM-DD] --json
log_probe fetch  --tid <traceId> [--app <appCode>] [--date] [--max-lines N] [--context M] --json
log_probe list-apps --json
```

退出码：`0` 成功 / `2` 无命中（非错误）/ `3` 配置或凭证错误 / `4` 网络错误。

locate 输出（参与图谱，全候选集不提前退出）：

```json
{
  "action": "locate", "tid": "76e78c566b5347ff",
  "probedApps": [
    {"app": "orderman", "pods": 4, "hitPods": 2,
     "files": ["/web/logs/app/dmall-order/orderman/10.33.87.96:8080/wm_order_man.log"],
     "errors": []}
  ],
  "skippedApps": [{"app": "shopcart", "reason": "enum failed: credential 401"}],
  "cacheHit": false, "elapsedMs": 18200
}
```

fetch 输出：

```json
{
  "action": "fetch", "tid": "76e78c566b5347ff", "app": "orderman",
  "pods": [{"pod": "…-8wbgx", "file": "wm_order_man.log", "lines": 187,
            "truncated": false, "contentFile": "evidence/backend_logs/orderman/tid-76e78c56/10.33.87.96.log"}],
  "totalLines": 340, "totalBytes": 81234, "truncated": false, "elapsedMs": 6400
}
```

## 4. 运行时配置注入与凭证

- 服务端组任务时把 sys_config `ticket.logPull.backendLog` + 统一凭证 Cookie 合并成 `LOG_PROBE_RUNTIME` JSON，经既有 `workerEnv` 注入（与 Provider 密钥同一合并点）。
- 工具读取优先级：环境变量 `LOG_PROBE_RUNTIME`（AI 任务链路）> 本地配置文件（人工/开发）。
- 凭证仅环境变量；任何输出/manifest/异常对 Cookie 脱敏（前 8 位指纹）。
- JWT 过期日可通用解码预判（公开标准），探活/临期提醒复用凭证保活链路。

## 5. 证据留痕（追溯闭环）

```
<workspace>/evidence/backend_logs/
  manifest.json                     # 追加式操作台账（同构契约两端一致）
  <appCode>/tid-<traceId>/
    locate.json                     # 参与图谱缓存
    <podName>.log                   # fetch 产物（行前缀带 源文件:行号）
```

manifest 条目：`{"seq":1,"ts":"...","action":"locate","tid":"...","apps":[...],"executor":"agent","status":"ok","files":[...]}`。AI result.json 要求列出引用的 evidence 文件。

## 6. Worker 注册点

| 层 | 位置 | 动作 |
|---|---|---|
| 服务端组任务 | `ticket_ai_analysis_service.py` 上下文组装 | `evidenceTools.backendLog.enabled` 时：解析凭证→组 `LOG_PROBE_RUNTIME`→并入 `workerEnv` |
| 服务端提示词 | `_build_prompt` | 工具使用说明：何时用（疑似后端问题/POS 日志出现 traceId）、约束、要求 result 列 evidence 文件 |
| Agent worker 启动 | client_new `_prepare_codex_home` / `_prepare_claude_env` | ① CLI 放任务 workspace `.tools/` 并入 PATH；② Codex config.toml 沙箱放行；Claude 允许工具清单 |
| Web 查询 | client_new `agent_server.py` 路由新增 `requestType=backend_log_query` | elif 分支→调与 CLI 共用的核心服务→同步返回 JSON |

核心模块：client_new `services/backend_log_probe/`（枚举服务 + WS 终端客户端 + 命令模板 + 清洗），CLI 入口与 requestType 处理器共用。

## 7. 安全与限额护栏

| 层 | 约束 |
|---|---|
| 命令构造 | 工具内部模板拼命令，参数 shlex 转义；AI 只能传 tid/app/日期/行数；远程只允许 `timeout 30` 前缀 + grep/ls/find/cat 白名单模板 |
| 上限 | locate 每 Pod `head -20` 文件；fetch 每 Pod 默认 200 行（max 1000）；单任务总字节 2MB（超限截断标记，提示词指引收窄参数重拉） |
| 并发 | 全局信号量 5；单 Pod 硬超时 30s + 空闲静默 5s（`__CMD_END__` + idle 双判定） |
| 凭证 | env 即用即弃；全链路脱敏；枚举 401 → 退出码 3，提示词指引跳过该数据源继续分析 |
| 缓存 | 参与图谱按 tid 缓存任务期；Pod 列表按应用 TTL 10 分钟（服务端）；Agent 端单任务内即用即弃 |

## 8. 配置 schema（sys_config `ticket.logPull.backendLog`）

```json
{
  "enabled": true,
  "executor": "auto",
  "credentialBindingId": 0,
  "endpoints": {"enumBaseUrl": "", "terminalWsBaseUrl": ""},
  "enumParams": {"versionType": "", "zone": "", "groups": ["blue", "gray", "green"]},
  "logDirTemplate": "/web/logs/app/{projectCode}/{appCode}/{podIp}:8080",
  "logGlobs": "*.log *.log.{date}-*",
  "tidPatterns": ["\\[([0-9a-f]{8,32})\\.\\d{1,5}\\.\\d{13,14}\\]", "\"traceId\"\\s*:\\s*\"([0-9a-f]{8,32})"],
  "tidGrepMode": "auto",
  "tidTimestampWindowMs": 5000,
  "apps": [
    {"appCode": "", "name": "", "sysCode": "", "rdmsCode": "", "domain": "",
     "projectCode": "", "defaultCandidate": false, "enabled": true}
  ],
  "moduleCandidates": {"<moduleCode>": ["appA", "appB"]},
  "caps": {"locateFilesPerPod": 20, "fetchLinesPerPod": 200, "contextLines": 0,
           "totalBytesPerTask": 2097152, "podTimeoutSec": 30, "concurrency": 5,
           "podListTtlMinutes": 10}
}
```

代码零公司内容：端点/模板/应用/正则全来自配置，默认值仅占位。应用注册表配置页 = 该 JSON 可视化维护（一期裸 JSON 编辑+校验）。

## 9. 验证记录（2026-11-03，本机实测）

### 9.1 结论总表

| 验证项 | 结果 | 关键数据 |
|---|---|---|
| traceId 段 grep 跨 Pod 定位 | ✅ 可行 | `76e78c566b5347ff` 在 green 组 Pod 命中 20 个日志文件（11 个活动 + 9 个当天分片），grep -rlF 全 11 Pod 81790ms 收敛（1 命中/10 确认无/0 错误） |
| **grep 键必须用 traceId 段** | ✅ 实锤 | 完整 tid `...ff.128.17936739618533` 在 pos.log **0 命中**，traceId 段 **117214 命中**——同一 trace 的 span 各服务各异（.92/.105/.158/.193…），完整 tid grep 会漏掉几乎所有日志 |
| 日志目录结构 | ✅ 与设计模板一致 | 实际为 `/web/logs/app/{projectCode=rta-cpos}/{appCode=rta-cpos-server}/{podIp}:8080`；**第一段是 projectCode 而非 sysCode**（配置模板必须独立两个字段） |
| **同组 Pod 共享日志目录** | ⚠️ 重大发现 | blue 组 5 个 Pod 的日志目录名都是同一个 podIp（10.33.87.96），green 组 5 个都是 10.33.95.186——日志挂共享存储，同组共写一份。**locate 对同组 5 个 Pod 重复 grep 是 5 倍浪费**，应按应用先取目录清单去重（`ls /web/logs/app/{project}/{app}/`）再探测 |
| 大文件 grep 耗时 | ⚠️ 必须限时 | rpc.log 1.4G 单文件 grep 全文 8s；全目录活动文件 ~85G 无 timeout 前缀会 30s 烧光（v1 实测 9/11 Pod 硬超时）。**`timeout`（GNU coreutils 8.22）镜像内有**，fetch 用 `grep -m N` 提前终止 + locate 用 `timeout` 前缀双保险 |
| WS 空闲判定误杀 | ⚠️ 设计修正 | 长命令静默执行（grep 1.6G 文件不出输出）时 idle 5s 判定提前收尾（实测只回 3 个文件结果）。idle 兜底须放宽（实测 15s 安全）且仅作 `__CMD_END__` 丢失时的兜底；宁可 hard_timeout 不可误杀 |
| 分帧重组 | ✅ | RFC6455 最小帧解析（text/close 帧）+ `__CMD_END__` 标记工作正常；握手响应与首帧数据可能同包到达（leftover 处理必须有） |
| Codex 沙箱网络 | ⚠️ 实施约束 | codex-cli 0.149.1 `workspace-write` 沙箱默认禁网；`-c sandbox_workspace_write.network_access=true` 可开（config 键存在）。实施时二选一：① worker 启动时对该任务加 `-c` 覆盖；② CLI 工具由 Agent 服务层预执行（沙箱外），结果文件放 workspace 供 AI 读取。倾向 ②（权限面更小） |
| Claude worker | 无此问题 | `claude -p` 无沙箱参数，`--allowedTools "Bash(rg *)"` 需追加工具调用模式 |

### 9.2 设计修正（依据实测）

1. `logDirTemplate` 拆为 `logRoot + projectCode + appCode + podIp` 四段独立配置（projectCode ≠ sysCode）；
2. locate 前先 `ls` 应用日志根目录去重 Pod 目录（同组共享存储场景避免重复 grep），目录清单短 TTL 缓存；**目录发现实锤（2026-11-03）**：Pod 内置 `log` 命令（`/root/.bashrc` alias → `source /logs.sh`）就是干这个的——用容器 env `AMP_PRO_CODE/AMP_APP_CODE` 推导 `/web/logs/app/{projectCode}/{appCode}/`，再按 `APP_CONTAINER_IP` 选 IP 子目录（WS 非交互会话该 env 为空，脚本退化为 `ls -t` 取最新目录，实测两 Pod 均选中本 Pod 目录）。工具实现等价逻辑一行：`cd $logBase/$({projectCode})/$({appCode}) && ls -t`，**优先匹配任务参数注入的 podIp，无匹配取 ls -t 首个**；`logDirTemplate` 降级为仅 `logBase` 根路径配置（projectCode/appCode 也可直接读容器 env，双保险）；
3. locate 命令模板固定带 `timeout {locateTimeout}`；fetch 固定带 `grep -m {maxLinesPerFile}`；
4. WS 客户端 idle 判定默认 15s（可配）且仅在 `__CMD_END__` 未出现时兜底；
5. Codex 链路工具执行位置：Agent 服务层子进程预执行（沙箱外）产出 evidence 文件 → AI 在沙箱内读文件（方案②）。

### 9.3 待实施阶段补充验证

- Claude worker 的 `--allowedTools` 对自定义 CLI 的放行方式；
- 服务端宿主机（prod FastAPI 所在机器）对 cmdb/symphony 的连通性（部署服务端执行器前测）；
- 同组共享存储下"去重后的目录清单"与 Pod 存活状态的映射关系（Pod 重启后 IP 目录是否会残留旧目录）。

### 9.4 tid 语义重测（2026-11-03 深夜，修正 §9.1 的错误结论）

§9.1 中"grep 键必须用 traceId 段，117214 命中"的结论**是错的**，重测后实锤：

**tid 三段的真实语义**（`76e78c566b5347ff.128.17936739618533`）：

| 段 | 语义 | 跨服务行为 |
|---|---|---|
| 第一段 `76e78c566b5347ff` | **POS 设备/实例标识**（恒定前缀） | 跨服务传播但**噪声极大**：该设备全部请求日志都带它（pos.log 采样 20MB 内 14673 个不同完整 trace 共享此段，117214 命中=该设备全部日志） |
| 第二段 span `.128` | 单次请求 span | **入口服务原样记录**；后续服务内部会新起自己的 span（pos.log 同设备前缀下见 .100/.235/.194 等几十种） |
| 第三段毫秒 `17936739618533` | 请求时间戳（13位毫秒+1位序号=14位，POS 设备端；后端服务日志为纯 13 位） | 同请求内原样不变 |

**决定性证据**：完整 tid 在 http.log 当天分片**精确命中**用户日志 10:45:49 那次请求的入口记录（`PosTokenInterceptor 解析token` + `/hytrade/info` 请求，毫秒与设备日志仅差 12 秒时钟偏差）——完整 tid 跨服务原样传播于入口/拦截层日志。

**grep 策略修正（两级）**：
1. **首选完整三段 tid 精确 grep**（`grep -F "完整tid"`）：命中入口/拦截层原样记录的日志，零噪声；
2. **兜底"第一段+毫秒窗"联合 grep**（`grep -E "第一段.*毫秒前缀(±窗口)"`）：捕捉后续服务内部新起 span 的日志行（span 已变，完整 tid 匹配不到，但第一段+时间毫秒仍可关联）；
3. ~~第一段单独 grep~~：**禁止**作为默认策略（噪声=该设备全部日志，117K 行对 AI 不可用）。

**配置化**（响应用户"支持配置全段匹配还是分段匹配"）：`tidGrepMode: full | segment | auto`——`full`=完整三段精确；`segment`=第一段（仅限用户明确知道该前缀唯一时）；`auto`（默认）=先 full 后"第一段+毫秒窗"兜底。`tidTimestampWindowMs`（默认 ±5000）控制毫秒窗宽度。

**tid 提取正则同步修正**：末段位数为 `{13,14}`（POS 设备端 14 位=毫秒+序号，后端 13 位），三段校验正则 `\[(?:[0-9a-f]{8,32})\.(\d{1,5})\.(\d{13,14})\]`；"候选集排序"逻辑新增一条：**14 位末段=设备端生成**（入口 tid），优先级高于后端日志里捞到的 13 位 tid。

- Claude worker 的 `--allowedTools` 对自定义 CLI 的放行方式；
- 服务端宿主机（prod FastAPI 所在机器）对 cmdb/symphony 的连通性（部署服务端执行器前测）；
- 同组共享存储下"去重后的目录清单"与 Pod 存活状态的映射关系（Pod 重启后 IP 目录是否会残留旧目录）。

## 10. 实施顺序

1. Agent 端执行器核心 + CLI 工具（本机 Cookie 单机验证 locate/fetch）；
2. 服务端双实现接入（requestType + 网关下发 + Web 查询入口）；
3. 凭证接入统一凭证体系 + 探活提醒（JWT 解码预判到期，临期通知）；
4. AI 分析 worker 工具注册 + 提示词 + evidence 留痕；
5. 模块候选集/应用注册表配置页 + tid 提取 util 接入取证计划。

前置验证门禁：服务端宿主机网络可达性（部署第 2 步前测）；`timeout` 命令在目标镜像可用性（busybox 镜像可能缺失，缺失用工具侧硬超时兜底）。
