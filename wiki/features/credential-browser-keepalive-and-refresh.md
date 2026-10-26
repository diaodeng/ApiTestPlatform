# 凭证保活与 browser_refresh 自刷新详细设计

> 状态：设计定稿，未实施。2026-10-22 三轮生产实测验证后定稿，实施时以本文为准。
> 关联：凭证域服务见 `server/modules/credential/`，配置任务运行链路见 `server/modules/configuration_task/service/task_run_service.py`。

## 1. 背景与实测结论（已验证，勿重复验证）

生产凭证 7（生产来客-HNB，browser_storage / browser_refresh / binding 7 / rta-os.com 域）的登录态有效期模型，2026-10-22 用 prod 数据实测：

1. **15 分钟滑动窗口**：核心鉴权 cookie `__token_` / `rta-os_vender` / `venderId`（域 .rta-os.com）的 expires = 最近一次会话活动时刻 + 15 分钟。无会话活动即过期（实测 13:56 回写 → 14:11:25 过期）。
2. **纯 HTTP 无法续期**（两轮验证）：携带全套 22 条有效 cookie 请求真实业务接口（nessau/rdpconfigcenter JSONP 端点），302 弹 SSO，mansso 下发的 `__token_` 在同链内被 `__token_=""` 指令清除，最终 cookie jar 为 None。服务端只在完整浏览器 SSO 交互上下文中认可 token 重发；SSO cookie（inited/updateTime，30 天有效）不能用于静默续期。**结论：http_refresh 模式对这套 SSO 无效，排除无浏览器保活路径。**
3. **浏览器活动可续期，但 headless 是生死线**（对照实验，含四层请求栈对照）：
   - headless=false 打开门店列表页 30 秒 → `__token_` expires 被推后（16:19:19 → 16:20:26），token 值不变，无 SSO 跳转，会话健康；
   - headless=true 同样操作 → token 被服务端即时清除，落到 SSO 登录页。
   - **无头运行不仅不续期，还会主动作废会话**（比不作为更糟）。与该系统"headless 白屏必须有头"的历史风控前科一致。
   - **判定层实锤（19:42 四层对照，排除请求头伪装路径）**：同一 URL（nessau/route/projectChart.js）、同一 cookie 集——httpx 全套浏览器头（UA/sec-ch-ua/sec-fetch/Accept）→ 302 弹登录；**Chromium 网络栈有头直连（无页面 JS、无页面 referrer，仅 context.request）→ 200**；Chromium 网络栈无头直连（UA 自报 `HeadlessChrome/151`）→ 302 弹登录。差异不在 TLS/JA3、不在头集合、不在 JS 挑战（首跳直接 302 无挑战页），**判定信号就是 UA 中的 HeadlessChrome 标识及同类环境特征**。302 链模式：nessau 发新 token（Max-Age=900 即 15 分钟滑动）→ 同跳内 `__token_=""` 清除 → mansso 校验失败再清 → 弹登录页。结论：请求头伪装（curl-impersonate 类）对此系统无效，因为判定的是 UA 字符串本身。
   - **纯请求模式闭环验证成功（20:00，§4.2 备选通道正式成立）**：有头 Chromium APIRequestContext（launch 有头进程但不打开任何页面）携带 storageState cookie 直连只读接口——第 1 次 GET 200、cookie jar 接住 Set-Cookie（token 值不变、expires 被服务端推后）、80 秒后再 GET 200 且 expires 继续滑动（20:04:17 → 20:07:25 = 请求时刻 +15 分钟）、第 2 次请求与会话全程 200。**即：不渲染页面也能完成续期，判定只看"有头 Chromium 网络出身"**。约束：headless=false 必须保持（该 UA 是通过网关判定的唯一已验证出身），进程有窗口弹出但不加载 JS/CSS/图片，资源占用远低于完整页面会话。
4. **回写链路已验证可用**：配置任务运行结束后自动回写最新 storageState 到凭证（`writebackCredentialEnabled=true` + 绑定 `writeback_enabled=1`），当天 13:39~13:56 四次回写成功（revision 4→7），每次回写即完成一次续期。

### 1.1 时序证据（防误判备忘）

- 2026-10-22 16:04 用户人工登录（revision 10，token 16:19:19 到期）→ 16:05 有头探测续期至 16:20 → 16:06 无头探测会话内被清（**未回写库**，库中仍为续期后状态）。
- 探测脚本均为只读（打开列表页/GET），未执行任何数据修改；临时脚本用完即删。
- 注意：无头探测若发生在"有头会话仍活跃"期间，其引发的 token 清理会随回写污染凭证；**任何无头执行该域任务的运行都必须禁止**。

## 2. 机制定位

- `auth_mode=browser_refresh` 目前无执行体：`CredentialRefreshService.refresh_credential` 对非 http_login/http_refresh 返回 manual_required；定时刷新任务同样跳过。凭证 7 当前的事实刷新机制 = 业务运行（或保活任务）结束时的浏览器状态回写。
- 本设计两阶段：
  - **阶段一（零代码）**：人工创建只读保活配置任务 + 定时触发，即"方案 A"；
  - **阶段二（系统化）**：给 browser_refresh 接上 Agent 浏览器刷新执行器，即"凭证自刷新"。

## 3. 阶段一：只读保活任务（零代码，已可落地）

### 3.1 配置要点（硬约束）

| 项 | 值 | 原因 |
| --- | --- | --- |
| 步骤内容 | 只读：打开门店列表页（`${partner_host}/#index/dmall_oop_laike/store/storeList`），可加一次搜索/翻页 | 用户明确保活不做数据修改 |
| 凭证绑定 | binding 7（生产来客-HNB） | 目标凭证 |
| headless | **必须 false** | 实测无头即作废会话（§1.3） |
| browser | chromium | 与验证环境一致 |
| 运行间隔 | cron 每 8~10 分钟一次 | 15 分钟窗口留余量 |
| 回写 | 运行参数 `writebackCredentialEnabled=true`（绑定已开 `writeback_enabled=1`） | 运行结束即续期 |
| 超时 | 单次 ≤3 分钟封顶 | 避免长保活阻塞后续业务排队 |
| 失败策略 | continue 或 stop 均可；失败不影响凭证（旧 token 仍在窗口内） | — |

### 3.2 触发与 Agent 选择（现状机制，无代码改动）

- 定时链路：`定时任务`(module_task.scheduler_configuration.trigger_configuration_task_run) → `trigger_scheduled_run`（优先级：任务参数 agentCode > 任务定时配置 @schedule.agent_code > task.agent_code）→ `create_run_and_execute`。
- **Agent 无自动分配**：三处都为空时定时配置保存即被拒（"未指定执行 Agent"）。手动运行同理（`model.agent_code or task.agent_code`，都空报"Agent 未登记"）。
- **同 Agent 互斥已存在**：`task_run_service.py:164` `get_active_by_agent`——同一 agent_code 有 RUNNING 运行时拒绝新运行（"存在未完成的运行"）。**因此保活任务与业务任务只要共用同一台 Agent，平台天然串行，无需担心浏览器抢占**；串行等待代价 = 排队，对业务任务可接受，对保活任务靠"新鲜度跳过"兜底（§3.3）。
- headless 取值链：运行请求 `model.headless`（None=沿用版本快照 `version.headless`）→ run_params.headless → 下发消息。定时链路不传 headless，**不会覆盖**版本上的设置；定时任务本身没有"默认无头"的说法。版本创建/录制转模板链路硬编码 `headless=False`。

### 3.3 已知缺口（阶段一接受，阶段二解决）

- 保活任务起跑前不检查"凭证是否刚被业务任务续期过"（浪费一次冷启动约 2 分钟，可接受）；
- 业务任务与保活任务同 Agent 串行由平台互斥保证，但**跨 Agent 无互斥**——若给同一凭证配了第二台 Agent 的保活/业务运行，回写会出现乐观锁 conflict（后写赢，前写失败只留审计日志），单会话互踢型系统下最终凭证可能是死 token。**操作纪律：同一凭证的所有运行必须固定同一台 Agent**。
- 保活 token 到期后（如 Agent 停机超 15 分钟），保活任务会带着死 token 失败，需人工重新登录；无自动恢复。

## 4. 阶段二：凭证自刷新（browser_refresh + Agent）

### 4.0 目标形态：在凭证自身刷新逻辑中闭环（不新增定时任务）

**复用现有闭环，不新建调度**。现有机制已具备全部调度要素：

- 配置面：`auth_credential.auto_refresh_enabled + refresh_interval_sec + expire_time`（字段已存在）；
- 调度面：`scheduler_maintenance.py` 的「统一凭证刷新」定时任务（`refresh_due_credentials`，已上线运行）按到期判定逐凭证处理；
- 执行面：`CredentialRefreshService.refresh_credential` 按 auth_mode 分派——当前只认 http_login/http_refresh。

改造 = 给这条既有链路补上 browser_refresh 执行分支，改动收敛在三处：

1. **`CredentialRefreshService.refresh_credential`**：auth_mode=browser_refresh 时不再返回 manual_required，改走新的 `CredentialBrowserRefreshService.execute_refresh`（§4.2）。到期判定（interval_due/expiry_due）、租约（lease_type=refresh，现成）、乐观锁（expected_revision）全部原样复用——凭证的"自动刷新开关 + 刷新间隔 + 到期时间"配置语义与 HTTP 模式完全一致，用户在凭证编辑页勾选即可，没有任何新调度实体。
2. **`CredentialSaveModel.validate_refresh_configuration`**（credential_vo.py:329）：从禁止名单中移除 browser_refresh（保留 manual/browser_login 禁止），并新增校验：browser_refresh 自动刷新必须配置 auth_config.browser_start_url（兜底页面模式用）与 refresh_request_urls（纯请求模式用，见下）。
3. **`CredentialAuthConfigModel`** 新增两个可选字段：
   - `refresh_probe_urls: list[str]`——纯请求模式的探活 URL 列表（如 nessau/rdpconfigcenter 的只读接口），必填于纯请求/混合模式；
   - `refresh_execution_mode: Literal["probe", "page", "auto"] = "auto"`——执行形态（§4.3），auto=先纯请求失败再页面兜底。

跳过检查在 refresh_due_credentials 内对 browser_refresh 凭证补两条（HTTP 模式不需要、浏览器模式特有）：**凭证忙**（该 credential_id 名下有 RUNNING 配置任务/web 运行）与**新鲜度**（最近 writeback success < interval 的一半则本轮跳过）。刷新结果（含 skip 原因）继续落 `last_refresh_*` 三列与 auth_credential_operation_log（operation_type=refresh，message 记录 agent_code 与续期前后 expires），**"统一凭证刷新"任务的日志与凭证页面状态展示零改动**。

### 4.1 Agent 选择与下发

- **下发通道复用 `send_message(agent_code, message)`**（module_qtr/service/agent_service.py:49，配置任务 run_case 同款 WebSocket 通道），新命令 `requestType=webui / command=refresh_credential`；
- **⚠️ 进程边界（2026-10-22 实锤，10-23 下沉为公共工具）**：「统一凭证刷新」定时任务由 **Celery worker 进程**执行（module_task/celery_tasks.py `_execute_job_function`），而 Agent 的 WS 连接注册表（`agents` dict）是 **web 进程内存数据**——Celery 进程里该注册表永远为空，进程内直发恒报 `WEBSOCKET_NOT_CONNECTED(5008)`。解法已下沉为公共工具 **`module_qtr/util/agent_send_gateway.py` 的 `send_message_cross_process`**：先进程内直发（web 进程场景零开销），直发报 5008 时回落本机 HTTP 网关 `http://127.0.0.1:{app_port}/qtr/agent/send/{agent_code}`（POST message+timeoutSeconds），由 web 进程代为转发并反序列化回 HandleResponse 同构结果（camelCase JSON → model_validate）。凭证自刷新（`_dispatch_to_agent`）与配置任务下发（task_run_service 全部 send_message 点）共用本工具；与工单 AI 分析（ticket_ai_analysis_service `_build_agent_gateway_url`）同一模式。注意 qtr_agent 表的 status=2 是 web 进程写的心跳，与 Celery 进程内存注册表无关，**心跳在线 ≠ 本进程可直发**；
- **Agent 来源：凭证不再配置 agent，取"最近一次成功回写/解析该凭证的运行所用 agent_code"**（查 configuration_task_run/hrm_web_case_run 最近 SUCCESS 记录，LIKE 双形态兼容紧凑/带空格 JSON），实现会话亲和（该 Agent 机器的网络出身与凭证会话一致，实测通过网关判定的出身）；查不到历史运行时 fallback 到在线 Agent 列表（AgentDao.list_online_agents，qtr_agent.status=2 且 del_flag=1）首个；均无则记 skip 原因"无可用 Agent"；
- **在线判定直接用 send_message 的 WEBSOCKET_NOT_CONNECTED 响应**，不额外维护心跳表——下发失败即视为离线，写 last_refresh_message，下轮再试；
- 同步等待结果（timeout 240s，覆盖页面兜底模式的 3min），成功/失败都落 last_refresh_* 列。

### 4.2 Agent 端执行器：`refresh_credential` 命令（核心增量）

`WebTestService.handle_request` 新增命令分支，**主形态为有头 Chromium 纯请求模式**（2026-10-22 20:00 已在 prod 闭环验证）：

```
1. 接收参数：bindingId、seedStorageState、probeUrls、executionMode、timeoutSec
2. launch(chromium, headless=False)   # 硬编码有头；UA 出身是过网关的唯一已验证条件
3. context = new_context(storage_state=seed, ignore_https_errors=True)
4. for url in probeUrls:              # 顺序 GET 1~2 个只读接口，任一 200 即会话健康
      r = context.request.get(url, fail_on_status_code=False)
      if r.status == 200: break
5. merged = seed ⊕ context.cookies()  # jar 已接住服务端 Set-Cookie（expires 推后）
6. 调回写端点 POST /credential/binding/{bindingId}/writeback（expected_revision 随下发带下）
7. 关闭浏览器；总时长 <30s
8. 兜底分支：probe 全部 302/非200 且 executionMode ∈ {auto, page} 时，
   打开 browser_start_url 完整页面（wait 30s）后重新采集 storageState 再回写
```

- **与业务运行互斥**：命令处理前 try-acquire 本地文件锁（key=credential_id，进程内 asyncio 锁 + 跨进程文件锁双层）；抢不到立即返回 `status=busy`，不等待（保活让路原则）。业务任务不受影响（它们走同 Agent 单运行互斥，本命令独立于该互斥）；
- **幂等与超时**：服务端 lease 已防调度重入；客户端锁防"刷新命令与业务运行同时用同一凭证"；
- **安全边界**：命令只接受 GET probe，不执行任何页面写操作；seed 由服务端下发、不落盘（与运行链路一致）。

### 4.3 执行形态枚举（refresh_execution_mode）与语义界定

三种形态按"浏览器进程可见性 × 是否加载页面"正交区分：

| 形态 | 值 | 浏览器进程 | 是否加载页面 | 窗口可见 | 适用场景 | 风控风险 |
| --- | --- | --- | --- | --- | --- | --- |
| 有头纯请求 | probe | 有头启动 | 否（仅 network 栈请求） | 有窗口闪现（不渲染内容） | rta-os 这类按"客户端出身"判定、无 JS 挑战的系统；单次 <30s | 低（已实测过网关） |
| 有头有界面 | page | 有头启动 | 是（完整渲染+JS） | 有窗口，用户可见页面活动 | 需要页面 JS 参与的会话续期（如前端心跳、验证码、埋点活跃度）；也兼作页面可用性巡检 | 低（业务运行同款形态） |
| 无头纯请求 | 无此形态 | — | — | — | **禁止用于 rta-os**（实测清会话）；理论只对"不校验出身"的系统安全，但无法事前区分，不提供 | 高（隐性作废会话） |

**为什么不设"无头无界面"**：无头纯请求 = headless Chromium 的 network 栈请求，与"有头纯请求"的实现差异只剩 UA 字符串——而 rta-os 实测恰恰按这个标识清会话。对"允许无头"的网站，无头纯请求可以做到，但**收益只有"不弹窗口"**，风险是任何网关一旦升级 UA 校验就静默作废凭证（比失败更糟：凭证库里的 token 被覆盖成死 token）。因此一期不提供无头形态；若未来确有低风控站点需要，再加 `headless_probe` 值并在凭证级显式开启（页面加"该形态可能导致会话作废"警示），不给默认。

**"有头无界面"与"有头有界面"的区别**（回答核心疑问）：
- 有头纯请求：**进程有头**（满足网关对客户端出身的校验），**不加载页面**——`context.request` 走 HTTP 层，无 DOM、无 JS、无渲染。成本：进程启动约 1~2s，内存 ~100MB，单次请求秒级；窗口一闪而过（Chromium 进程必然创建窗口，可通过 `--window-position=-32000,-32000` 挪到屏幕外使其不可见，属可选优化）；
- 有头有界面：进程有头 + `page.goto` 完整加载，JS 执行、渲染、图片加载全参与。成本：单次 30s+（页面加载 2 分钟的站点更久），内存 300MB+；
- 功能差异只有一处：**页面 JS 的会话行为**。若目标系统的续期由前端 JS 心跳驱动（如埋点上报、前端定时器调接口），纯请求模式触发不到，必须 page 形态。rta-os 已实测纯请求足够（续期由网关层 Set-Cookie 完成，与页面 JS 无关）。

### 4.4 服务端/前端配套改动清单

| # | 位置 | 改动 |
| --- | --- | --- |
| 1 | `credential_refresh_service.py` | browser_refresh 分支调用浏览器刷新执行器；跳过检查补凭证忙/新鲜度 |
| 2 | `credential_browser_refresh_service.py`（新文件） | 选 Agent（最近回写亲和）、组消息（seed/probeUrls/mode/revision）、send_message、解析响应、落 last_refresh_* 与审计 |
| 3 | `credential_vo.py` | validate 移除 browser_refresh 禁止 + 新字段 refresh_probe_urls/refresh_execution_mode |
| 4 | `credential_writeback_service.py` | 回写校验允许 browser_refresh 发起源（现仅 web_case 业务类型） |
| 5 | 前端凭证编辑页 | browser_refresh 模式展示：自动刷新开关/间隔/到期时间（复用现有控件）+ 探活 URL 列表 + 执行形态下拉（auto/probe/page） |
| 6 | 前端凭证详情 | 刷新状态展示复用 last_refresh_* 列，零新增 |
| 7 | `web/public/docs/credential_management.md` | 用户说明同步：browser_refresh 自动刷新用法、三种形态语义与选择指引 |

### 4.5 边界与不做项

- 不做持久化目录（launch_persistent_context）：方案 C 仅为加载速度优化，与保活正交，另行评估；
- 不做纯 HTTP（httpx）保活（实测排除：网关判定客户端出身，httpx 全套浏览器头仍被拒）；
- 不做无头形态（§4.3，隐性作废会话风险不给默认）；
- 不新增定时任务（§4.0，复用「统一凭证刷新」）；凭证 7 这类共享账号的"业务运行即保活"效应继续存在，调度的新鲜度检查会自动跳过多余刷新。

## 5. 操作纪律（现状即可执行）

1. 同一凭证（如凭证 7）的所有运行（业务/保活/手动）固定同一台 Agent；
2. 该域任务（rta-os.com）任何运行禁止无头；
3. 保活任务与业务任务共用 Agent 时无需额外协调（平台互斥串行）；给保活任务设 ≤3 分钟超时；
4. 凭证过期兜底：Agent 停机 >15 分钟后，保活任务失败信息会含"疑似登录失效"，人工登录一次即可恢复。

## 6. 验证清单（实施后）

- [ ] 保活任务连续 2 小时每 10 分钟运行，凭证 7 每次回写后 `__token_` expires = 运行结束时刻 + 15 分钟；
- [ ] 业务任务运行中触发保活调度 → 保活被互斥拒绝/跳过，业务正常完成且回写；
- [ ] 无头运行该域任务 → 平台拒绝或客户端拒绝（阶段二后）；
- [ ] 凭证 7 停止一切运行 20 分钟 → token 过期 → 保活任务失败信息含登录失效提示 → 人工登录后保活自动恢复续期。
