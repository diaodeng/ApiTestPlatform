# 工单飞书话题交互能力方案（卡片按钮操作 / @应用续析 / 统计文件发话题 / 常用SQL意图识别）

> 状态：**一期（卡片回调+快捷按钮）、二期（@机器人AI续析）已提交 7a8c7870；三/四期合并（统计指令链路）2026-12-01 实施、2026-12-02 按用户拍板重构**——SQL 统计改走大数据批量导数任务（ZIP 原样发话题/失败通知/超上限提示不截断），工单统计改回飞书卡片，导数上限/保留期配置化（默认 1000 万/24h，sys_config 键 unidata.batchExport）。
> 用户说明见 `web/public/docs/ticket-sync-automation.md` 八点二点五/八点二点六/八点二点七；实施细节见 `wiki/log.md` 2026-12-01/12-02 条目。
> 剩余：改处理人按钮（2.0卡片选人组件）、按工单状态限定可操作角色、**agent 侧留一份**（requestType=10 加 persist 参数+受控资源库，TTL 跟 fileRetainHours 同源，二期）。
> 部署欠账：服务端重启 + dist + 飞书后台卡片回调长连接配置 + 开关；⚠️待确认表若已建需 ALTER 加 export_task_id 列。

## 飞书拉日志（2026-12-23 已实施）

- 消息入口完成群校验及工单匹配后进入统一意图层。无工单的消息仅允许 logpull，跳过统计目标加载及工单评论写入。AI 分开摘录用户原话和工单原文，服务端检查片段来源并按发送时间换算日期。
- 消息参数优先，缺失时只读本单提示、有效提取结果、工单原文和最近成功记录。未命中工单时禁用补全。先核对商家和子环境，再按环境分组、商家和单一编号列查询门店；用户输入默认 SAP，明示机构号和已映射内部值按机构号。机台只校验格式。
- 指令服务在线程内使用独立同步会话，写入 `ticket_feishu_log_pull_pending` 并提交后发送确认卡，回填卡片消息 ID。原消息唯一，申请过期由数据库领取条件控制。只有同群、同卡、同一发起人可以确认或取消。发卡及执行均验证飞书身份绑定、角色与新增权限。
- 确认后复核目标，按快照分天构建新任务并保存实际记录 ID。申请领取和下发分开提交，已领取请求不自动重放，跨日部分失败按已提交记录核对。终态回帖只发送状态及记录号。续析标记经内部自动化快照传递，不随外部日志请求发送。
- 入口与配置见 `web/public/docs/ticket-sync-automation.md` 八点二点九。部署依赖服务启动建表、飞书卡片回调及应用身份绑定。回归入口为 `server/tests/test_ticket_feishu_log_pull.py`。

## 需求

1. 发送到飞书话题的工单/AI 结果卡片增加可操作按钮（改工单状态、改处理人等）。
2. 话题内 @机器人 发消息，机器人按补充文案继续 AI 分析。
3. 话题内 @机器人 要求统计，统计产出文件（Excel/ZIP）回发到话题。
4. 统计 SQL 的"用户原话 → 常用 SQL"对应机制（大数据查询常用 SQL 片段）。

## 现状盘点（2026-12-01 探查结论）

- 话题消息 = 群推送锚点（`ticket_group_push_anchor`）+ `reply` 回帖，卡片为 schema 2.0（`msg_type=interactive`），现有按钮仅 `open_url`（`ticket_ai_result_reply_card_service.py`）。发送全走 httpx 直连 REST，SDK（lark-oapi>=1.6.9）只用于 ws 事件监听。
- **卡片回调（card.action.trigger）后端零链路**：ws listener 只注册消息/已读/表情事件（`ticket_feishu_event_listener_service.py`），HTTP webhook `/ticket/webhook/feishu/message` 只处理 `im.message.receive_v1` + challenge。
- 工单改状态/改处理人现成：`TicketService.change_ticket_status`（同步会话）/ `assign_ticket`（异步会话），controller 有 `POST /ticket/{id}/status|/assign`；另有 `update_ticket_with_independent_session` 可供回调链路自建会话。
- @应用消息已单向落评论（source_type=feishu_thread），评论本就进 AI 分析输入（`get_timeline_sync include_comments=True`）；分析创建已支持 `extra_instruction` + `resume`（与 Web 协同 Tab 追问同构）。
- 统计/导出现成：工单 xlsx 导出（`TicketExportService`）、unidata 只读校验 + `execute_query`、批量导出异步 ZIP（`unidata_batch_export_runner`，24h 保留）；常用 SQL = `unidata_sql_snippet` 表（`${变量}` 模板，变量替换目前在前端 `unidataSqlVariables.js`）。
- 飞书文件能力现成：`upload_feishu_file_async`（30MB 上限）+ `send_feishu_file_reply`（话题回帖文件消息），尚无"导出→上传→发话题"组合。
- encrypt_key/verification_token 配置已存在（`messageSync.feishuWsEncryptKey/feishuWsVerificationToken`）；无卡片回调通道配置项。

## 已拍板结论（用户 2026-12-01）

1. **按钮权限**：一期不限用户（群白名单即放行，群内全员可操作）；后续迭代做"按工单状态限定可操作角色"（如研发处理中→仅研发），实现时预留规则配置结构（可参照 ticketFieldRules 的条件规则形态）。
2. **回调通道**：支持双通道（ws 长连接 / HTTP 回调 URL），配置键决定走哪个，默认 ws。
3. **LLM 意图识别**：直接走现有轻量 AI 链路。
4. 实施前不写代码，本方案文档先落 wiki。

## 平台机制结论（通道选型依据）

- **ws 长连接**：同一 app_id 可建多条长连接，但每条事件/回调**只随机投递到其中一条连接**——多实例（如 dev 与 prod、双副本）共用同一自建应用会互相"抢"事件导致漏收。必须保证同一 app_id 同一时刻仅一条连接在线（当前 listener 单例满足；prod 为单机原生部署满足）。
- **HTTP 回调**：需飞书云可达的公网 HTTPS 地址。已有 ticket.tinkerlab.top（caddy 反代）+ 现有 webhook 路径模式，不需新增公网设施，新增回调路径 + 飞书后台配置即可；必须用 encrypt_key/verification_token 加解密与验签（配置键已有）。
- **飞书平台限制**：同一应用的同一种订阅（事件订阅、卡片回调各自独立）在平台侧只能二选一（长连接 or 回调地址），不能同类型双开；但"事件走 ws + 卡片回调走 HTTP"这类跨类型组合允许。因此"双通道"= 配置切换而非并存，处理器收敛同一 service + 回调幂等去重（飞书会重发回调）。
- ws 卡片回调需在飞书开放平台后台把"卡片交互回调"切到长连接模式（一次性控制台操作，用户执行）。

## 分能力设计

### 一期：卡片回调基建 + 低风险按钮

1. 新建回调处理 service（通道无关，按 action 分派）：action payload 带 `ticketId + action + 目标值`；校验群白名单（不限用户）→ 执行现成 service → `PATCH /im/v1/messages/{message_id}` 更新卡片（置灰按钮 + 记录"已由 xxx 执行"）。
2. ws 接入：现有 listener 注册卡片回调 handler；HTTP 分支：新增 controller 路由（challenge + 加解密），配置键 `cardCallbackChannel: ws|http` 决定启用路径（HTTP 分支依赖飞书后台配置，可稍后启用）。
3. 回调幂等：按 actionId/事件 ID 去重，防飞书重发与通道切换重复执行。
4. 首批按钮（低风险）：标记已解决 / 关闭 / 催办；改处理人用 2.0 卡片下拉选择组件（服务端构造候选列表）+ 表单提交回调，随一期或紧随实现。
5. 误触保护：两段式确认（首次点击后卡片更新为确认态，再点才执行）。
6. 审计：回调操作落操作日志，写明"来自飞书卡片"+ 点击人 open_id（含映射失败的记录）。
7. 已知坑：2.0 卡片经消息 API 有降级骨架问题（见 log 11-29 条目），卡片变更必须实发测试群验证；卡片禁用标签注意 230099 兼容性。

### 二期：@应用 + 补充文案继续分析

1. 在 `im.message.receive_v1` 落评论链路加指令解析：@机器人 且关键词（"分析/继续分析"）且 thread 匹配工单 → 调 `create_analysis_task_services_async`，@ 文本（除 @ 外）作 `extraInstruction`，可选 `resume`。
2. 立即回帖"已接续分析"；终态走现有 AI 结果卡回帖。
3. 防重：同 thread 短窗去重；指令消息避免同时落评论（否则分析输入双份，实现时择一）。
4. 安全：群白名单 + 频控。

### 三期：@应用统计 → 文件发话题

1. 指令解析同二期（"统计"关键词）。
2. 工单域统计复用 `TicketExportService`；执行参照 `unidata_batch_export_runner` 的进程内异步 + 信号量模式。
3. 完成后 `upload_feishu_file_async` + `send_feishu_file_reply` 回发话题；超 30MB 拒绝并提示；先回"统计中"占位帖；单 thread 并发 1。
4. 大数据 SQL 型统计走四期。

### 四期：常用 SQL 意图识别（用户原话 → SQL 的答案）

- **不做自由 NL→SQL**；做"常用 SQL 白名单 + LLM 选择 + 卡片确认"：
  1. 轻量 AI 调用：输入 = 片段列表（名称/备注/`${变量}` 清单）+ 用户原话，输出 = snippet_id + 变量值 + 置信度（LLM 只做选择与填空，不生成 SQL）。
  2. 命中 → 回确认卡片（SQL 摘要 + 变量值），用户点"确认执行"才跑（复用一期回调）；低置信/无命中 → 卡片退化为片段下拉 + 变量输入表单。
  3. 服务端补 `${var}` 替换 util（纯函数，移植前端 `unidataSqlVariables.js` 口径）；执行走 `unidata_query_service.execute_query`（只读校验已有），大数据量走批量导出 ZIP → 三期发话题链路。

## 分期依赖

一期（卡片回调）是四期的前置；二期/三期互相独立可并行。均不改 Agent 客户端，部署为服务端重启（+dist 若涉及前端；本方案一期~四期前端预计仅文档/配置页微调）。

## 待实施时注意

- open_id → sys_user 映射覆盖率低（邮箱匹配仅 12/58），一期不限用户故不阻塞，但审计与后续"按状态限角色"依赖映射，需先补映射来源（飞书群成员表已有软关联可参考）。
- 卡片按钮执行改状态走同步会话 service，回调 handler 侧需自建会话（勿跨链路传 AsyncSession，见 async 铁律）。
- LLM 输出必须 JSON 约束 + 解析容错（deepseek-flash 有 JSON 缺陷史，轻量 AI 路按现有 AI_TIMEOUT/重试口径）。
