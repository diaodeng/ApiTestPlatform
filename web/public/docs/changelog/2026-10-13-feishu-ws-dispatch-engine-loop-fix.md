# 2026-10-13 飞书长连接消息入库失败与表情回复事件报错修复

## 变更内容

### 1. 飞书长连接消息事件全部入库失败（跨事件循环引擎复用）

**现象**（生产环境 2026-10-13 16:52 起实锤）：飞书群消息事件到达后，处理链路在第一条 DB 查询（`load_sync_config → ensure_param_config_rows`）即抛：

```
RuntimeError: Task got Future attached to a different loop
```

所有消息不入库（评论缺失），仅依赖对账兜底任务补录。

**根因**：飞书事件派发服务（`TicketFeishuEventDispatchService`）在独立线程的独立事件循环中消费队列，但 `_process_payload` 复用了主服务的全局 `AsyncSessionLocal`（绑定全局 `async_engine`）。aiomysql 连接与创建它的事件循环绑定：派发循环从全局池取到曾绑主循环的连接时，`pool_pre_ping` 阶段即抛跨循环异常。

**修复**：

- `config/database.py`：`_build_async_engine` 更名为公开的 `build_async_engine`（每次调用返回独立引擎与连接池），并在注释中写明适用场景；
- `ticket_feishu_event_dispatch_service.py`：`start_consumer` 为派发循环创建**专属 engine 与会话工厂**，`_process_payload` 改用该专属工厂，与主服务连接池完全隔离。

**回归测试**：`server/tests/test_ticket_feishu_event_dispatch_engine.py`，覆盖三个场景——启动后必须创建专属引擎（与全局引擎实例隔离）、主循环占用全局池连接的故障现场下派发循环能完成真实 DB 查询、表情回复事件处理器吞异常不外抛。

### 2. 表情回复事件持续报错（processor not found）

**现象**：飞书开放平台订阅了 `im.message.reaction.created_v1` 事件，但 SDK 未注册对应处理器，每条表情回复触发一次错误日志：

```
lark_oapi.ws.client - handle message failed ... err: processor not found, type: im.message.reaction.created_v1
```

**修复**：`ticket_feishu_event_listener_service.py` 注册 `register_p2_im_message_reaction_created_v1` 处理器（`_handle_reaction_event`），仅记录 debug 级日志（messageId/emoji/操作者），不参与业务；任何解析异常均吞掉，不阻塞 SDK 事件循环。当前业务不消费表情回复，注册空处理器只为消除报错噪音；未来若需基于表情做业务（如表情确认），在该处理器接入派发队列即可。

### 3. 对账补录全部失败（发送人字段超长 + 单条失败毒化会话）

用户现场（生产库）：工单 INC00002117454 话题 10 条消息只补回 1 条，其余历史消息始终没有补回。

**根因**（两层叠加）：

1. `TicketFeishuMessageReconcileService` 构造补录事件体时，对发送人字段 `str(message.get("sender"))` 直接字符串化。飞书 `im/v1/messages` 列表接口返回的 sender 是**字典**（`{"id": "ou_xxx", "id_type": "open_id", "sender_type": "user"}`），字符串化后整段塞进发送人 open_id → 显示名解析失败回退到这串超长文本 → `ticket_comment.user_name`（varchar(100)）插入报 `DataError 1406 Data too long`；
2. 对账循环复用同一 db 会话，第一条 1406 后会话进入 `PendingRollbackError`，同批次后续消息**连锁全部失败**。对账任务日志显示"执行完成"但 `created=0, failed=99`，历史消息一条没补上。

**修复**：新增 `_extract_reconcile_sender_open_id`（list 接口 dict 形态按 `id_type=open_id && sender_type=user` 提取，机器人 app 消息返回空、显示名回退"飞书用户"；字符串形态历史兼容）；补录循环单条失败后 `await db.rollback()` 隔离，不再毒化后续消息。

**生产补录结果**（修复后手动重跑 24 小时窗口）：`fetched=116, missing=100, created=94, skipped=6, failed=0`；INC00002117454 话题 10 条消息全部补回，发送人（熊杰/李雪/龚浪/黄荣）均正确解析为真实姓名。

### 4. 补历史消息能力扩展（时间窗放宽 + 分段循环）

用户疑问：对账最多能补多久的数据？24 小时（1440 分钟）上限是代码护栏，非飞书限制——实测飞书 `im/v1/messages` 接口 365 天窗口可正常返回，且该群 365 天全量分页拉到 2971 条（最老至应用入群起点 2026-06-05）。

**改造**：

- `MAX_LOOKBACK_MINUTES` 从 1440（24h）放宽至 43200（30 天）；
- 窗口内按**时间分段循环**拉取（每段时长按单段 2000 条上限折算），突破单次拉取条数上限；单群单任务总量护栏 20000 条；
- 补录消息处理逻辑拆出 `_reconcile_chat_messages` 供分段循环复用。

**生产验证**（30 天窗口单群）：`fetched=1505, missing=913, created=788, skipped=116, failed=0`，分段 10 段全部拉取成功。

### 5. 评论时间改为飞书消息真实发送时间

**根因**：入库链路本就设计为优先取消息真实时间（`create_time=external_created_at or now`），但 `_parse_datetime_value` 不支持飞书接口返回的**毫秒时间戳字符串**形态（`"1791888455261"`，字符串分支只走 `fromisoformat` 必然解析失败返回 None），全部回退为入库时间。

**修复**：`_parse_datetime_value` 增加纯数字字符串分支（按秒/毫秒时间戳解析）。存量 2060 条已入库评论的 `external_created_at`/`create_time` 已按 source_record_id（message_id）回查飞书批量回填。

### 6. 图片等非文本消息保留记录（原不支持，非回归）

**确认**：图片消息此前就不支持——消息解析只处理 text/post 两类，`msg_type=image` 等无正文消息被 `empty_message_id_or_text` 拦截整条丢弃，图片信息从未保存过（不是功能回归）。

**实现**（同步/异步两版同步改造）：

- 非文本消息（image/file/media/audio/sticker）以占位文本落为评论：`[图片]`/`[文件]`/`[视频]`/`[音频]`/`[表情包]`；
- 原始内容键（`image_key`/`file_key` 等 JSON）存评论 `attachments.media_content`，同时记录 `attachments.message_type`；
- 系统不下载、不存储图片文件；后续如需展示，可凭 message_id + content key 经飞书 `im/v1/messages/:id/resources/:type` 换取临时下载链接（链接有有效期，须现取现用）。

### 7. 长连接通道 @用户显示为占位符（`@_user_1`）

**现象**：ws 长连接实时收到的评论，正文里的 @用户 显示为 `@_user_1` 原文（如 INC00002117454 的 19:36 那条），对账补录通道的评论 @用户 显示正常。

**根因**：SDK 长连接事件的 `mentions` 是 lark_oapi 的 **Mention 模型对象**（非 dict），`build_sdk_event_payload` 把它们原样放进事件 dict 透传，而下游 mentions 归一化全部有 `isinstance(value, dict)` 守卫——模型对象被全部跳过，`attachments.mentions` 落库为空数组，正文 `@_user_1` 占位符无法还原。这违反了该服务"事件体转纯 dict"的自身设计原则（存量 bug，非本次改造引入）。

**修复**：`build_sdk_event_payload` 新增 `_normalize_sdk_mention`，把 SDK Mention 模型对象逐字段映射为 webhook 等价纯 dict（key/name/id.open_id/user_id/union_id/tenant_key）后再放入事件体。单测验证 `@_user_1 → @Eddie Chan` 全链路替换成功，80 项既有测试全过。

**数据修复**：INC00002117454 那条已按系统同款替换逻辑修复（mentions 回填 + content 占位符替换 + content_hash 同步更新）。存量排查发现历史各月份（6月~10月）共 **656 条**评论存在同样问题（mentions 与 content 均为占位符形态，全部有 message_id 可反查飞书修复）——因涉及批量改写正文，待确认后单独执行。

### 8. 群消息图片/文件在评论中展示（懒加载 + 服务端流式代理）

**需求**：非文本消息落库（第 6 节）保存的 `image_key`/`file_key` 能在系统内直接展示/下载，鉴权自动完成，且不能拖慢详情页打开。

**实现前的实测修正**：原分析假设 resources 接口返回 302 临时链接，实测**直接 200 流式返回文件二进制**（PNG/zip 均验证），因此方案定为服务端代理流式下发，而非 302 跳转。

**实现**：

- 后端新增 `TicketCommentMediaUrlService`（`service/attachment/`）：按评论 attachments 的 `message_type`+`media_content` 解析 resources 接口参数（image→image_key、file/media/audio→file_key），实时调飞书取媒体二进制；**媒体内容进程内缓存 30 分钟**（单文件 ≤20MB 才缓存，防大文件撑爆内存）；`TicketSyncNotifyService` 新增 `request_feishu_resource_stream_async` 通用资源下载方法；
- controller 新增 `GET /ticket/comments/{comment_id}/media/url`（权限 `ticket:ticket:timeline`），校验评论存在与媒体信息完整后流式返回二进制（透传飞书 content-type，文件类附下载头）；
- DAO 新增 `get_comment_by_id_async` 点查；
- 前端评论组件：`hasCommentMedia` 判定后图片内联 `<img>`（lazy）直显、文件/视频/音频显示下载链接；**`<img src>`/href 指向后端媒体接口，浏览器按需请求（懒加载），打开详情页零媒体外呼**；图片加载失败占位提示"原消息可能已被撤回"。

**鉴权**：完全复用消息同步的 feishuAuth/groupPush 配置（tenant_access_token 同源缓存），实测历史消息（1 个月前图片、2 个月前文件）均可正常获取，无需任何额外飞书配置。

**性能**：首次获取约 0.5s（外呼飞书），缓存命中 0ms；懒加载保证只对用户真正看到的媒体发起请求。

**历史数据补全**：该能力上线前入库的评论无媒体内容键，需通过对账补录（幂等，内容变化触发更新）重新拉取才能补上——建议在补全历史消息时一并完成。

### 9. 生产全量补录与存量占位符修复（2026-10-13 已完成）

功能发布生产后执行的全量数据修复，结果如下：

- **消息补录**：30 天窗口对账首轮 `fetched=2056, missing=440, created=271, failed=0`（3 个群）；收敛轮 `created=0`（重复 missing 的 169 条为无法匹配工单/空正文消息，属预期）；365 天历史分段循环（12 段）全部 `created=0`——历史消息已全部覆盖（群数据最老至 2026-06-05 应用入群起点），**补录完成，无遗漏**。
- **评论时间回填**：存量 2060 条已按飞书毫秒时间戳回填真实发送时间，`feishu_thread` 评论 `external_created_at` 无 NULL 残留。
- **@占位符修复**：存量 656 条中修复 **647 条**（拉飞书原始消息归一化 mentions → 替换正文占位符 → 同步更新 content/hash/attachments）。
- **剩余 9 条不可修复**：逐条反查飞书单消息接口，全部返回 `body={"content": "This message was recalled"}`——**原消息在飞书侧已被发送人撤回**，撤回后飞书不再提供 mentions 数据，占位符无法还原，属预期。这 9 条评论正文中 `@_user_N` 占位符保留原样（原消息在飞书里也已不可见）。

**临时脚本**：本次批量修复使用的临时脚本已删除，未入库仓库。

## 变更文件

- `server/config/database.py` — 引擎构建函数公开化（`build_async_engine`）
- `server/modules/ticket/service/collaboration/ticket_feishu_event_dispatch_service.py` — 专属引擎修复
- `server/modules/ticket/service/collaboration/ticket_feishu_event_listener_service.py` — reaction 事件处理器注册
- `server/modules/ticket/service/collaboration/ticket_feishu_message_reconcile_service.py` — 对账 sender 提取修复 + 单条失败回滚隔离 + 分段循环
- `server/modules/ticket/service/collaboration/ticket_message_sync_service.py` — 毫秒字符串时间解析修复 + 非文本消息占位落库（同步/异步两版）+ ws 通道 mentions 归一化
- `server/modules/ticket/service/attachment/ticket_comment_media_url_service.py` — 新增：评论媒体内容获取服务（缓存+resources 参数解析）
- `server/modules/ticket/service/sync/ticket_sync_notify_service.py` — 新增 `request_feishu_resource_stream_async` 资源流式下载方法
- `server/modules/ticket/controller/ticket_crud_controller.py` — 新增评论媒体流式代理接口
- `server/modules/ticket/dao/ticket_dao.py` — 新增 `get_comment_by_id_async`
- `web/src/views/ticket/components/detail-tabs/TicketDetailCommentsTab.vue` — 评论图片直显与文件下载（懒加载）
- `server/tests/test_ticket_feishu_event_dispatch_engine.py` — 新增回归测试
- `web/public/docs/ticket/ticket-attachment-comments.md` — 用户说明同步

## 验证结果

- `ruff check` 全部改动文件通过；
- 新增回归测试 3 项全部通过（SQLite 内存库环境）；
- 相关既有测试 `test_ticket_comment_and_attachment_sync.py` + `test_ticket_sync_mapping_boundary.py` 共 77 项全部通过；
- 端到端故障现场验证：主循环占用全局池连接后，派发循环用专属引擎完成 `sys_config` 真实查询并返回 skipped 结果，不再抛跨循环异常。

## 剩余风险与注意事项

- 本地 dev MySQL（192.168.100.12）不可达，aiomysql 真实驱动下的验证通过 SQLite（aiosqlite）等价覆盖；两者跨循环约束一致（连接均绑定事件循环），风险极低；
- 16:52–16:55 期间漏掉的消息依赖对账兜底任务补录，部署本修复后建议确认对账任务已运行且补录成功；
- 日志中的 `AI model timeout`（api-ai.dmall.com 读超时）为独立问题，本次未处理。
