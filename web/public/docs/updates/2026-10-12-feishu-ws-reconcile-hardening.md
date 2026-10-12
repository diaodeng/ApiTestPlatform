# 2026-10-12 飞书长连接消息同步加固与对账兜底

## 变更背景

工单群话题消息经飞书 SDK 长连接同步入站。排查发现部分群消息很久未同步进系统，根因分析确认长连接链路存在多个静默丢失点：

1. **同步阻塞**：SDK 事件回调内直接执行 DB 写入与多次飞书 HTTP 外呼（查发送人姓名、写多维表格），阻塞 SDK 事件循环，高峰期可能拖慢心跳（ping 间隔 120s）导致飞书判定超时断链；
2. **异常被吞**：处理失败只记日志不重抛，飞书认为消息已消费、永不重推；
3. **线程静默死亡**：SDK 重连耗尽或凭证失效时 `start()` 抛出退出，监听线程死亡后无任何检测与重启机制，消息全部丢失直到进程重启；
4. **匹配失败即丢弃**：话题锚点缺失或正文无工单号的消息被 `ticket_not_matched` 跳过，无补偿；
5. **无对账能力**：纯推送模式无法回答"有没有漏消息"。

因部署环境无公网地址，无法切换 webhook 回调，本次在保持长连接通道的前提下做可靠性加固，并将链路同步阻塞改为全异步。

## 变更内容

### 1. 新增派发服务（队列 + 独立事件循环异步消费）

新文件 `server/modules/ticket/service/collaboration/ticket_feishu_event_dispatch_service.py`：

- SDK 回调只做"转事件体 + 入队"两步纯内存操作（新增 `TicketMessageSyncService.build_sdk_event_payload` 公开方法，原 `_build_payload_from_lark_sdk_event` 更名公开，供跨线程转换避免队列持有 SDK 对象）；
- 有界队列（1000），满时丢弃最旧事件并告警，跨线程入队用 `run_coroutine_threadsafe`；
- 独立常驻事件循环线程消费，逐条独立 AsyncSession 调用 `handle_feishu_message_event_async`（全异步主链路）；
- 暴露 `is_alive` / `health_snapshot`（存活、队列水位、最近收发时间、累计丢弃数）供看门狗与排查。

### 2. 监听服务加固

`ticket_feishu_event_listener_service.py` 重写：

- 回调 `_handle_message_event` 改为仅入队，无 DB/网络操作；
- 注册 SDK `on_reconnecting` / `on_reconnected` 钩子，断线与恢复落日志；
- 新增看门狗守护线程（60s 巡检）：监听线程死亡→重新 `start_from_config`；派发协程死亡→重新 `start_consumer`；长时间未收消息输出告警（每小时限一次）；主动 stop 时看门狗不拉起（`_stop_requested` 标记）。

### 3. 新增对账兜底服务与定时任务

- 新文件 `ticket_feishu_message_reconcile_service.py`：按时间窗（默认 120 分钟，5-1440 可配）调用 `im/v1/messages` 拉取对账群历史消息，与本地 `ticket_comment` 按 `source_type=feishu_thread + source_record_id=message_id` 比对，缺失消息转换为 webhook 等价事件体后走 `handle_feishu_message_event_async(inbound_channel="reconcile")` 补录；
- `TicketSyncNotifyService` 新增 `list_chat_messages_async`（异步分页拉群消息，单群上限 2000 条）；
- 消息同步服务通道门禁新增 `reconcile` 通道：只受 `messageSync.enabled` 总开关与群白名单约束，不受 ws/webhook 开关控制（同步版与异步版语义一致）；
- 新定时任务 `module_task.scheduler_maintenance.reconcile_feishu_chat_messages`（异步任务，参数 `lookbackMinutes`/`chatIds`，docstring 按契约模板编写）。

### 4. messageSync 配置新增

`ticket_sync_config_service.py`：默认值与归一化新增 `reconcileLookbackMinutes`（默认 120，钳制 5-1440）、`reconcileChatIds`（列表归一化）。

### 5. 前端配置页

`web/src/views/ticket/syncAutomation`：评论同步页签新增「对账回看窗口(分钟)」「对账群 chat_id」两个配置项及说明文案；`useSyncConfig.js` 默认值、加载映射、保存映射三处同步。

## 消息转换口径说明（对账补录）

飞书 `im/v1/messages` 列表接口的消息结构（`msg_type`/`body.content`/`create_time` 毫秒字符串）与事件订阅结构（`message_type`/`content`）命名不同，对账服务内做逐字段映射后复用既有解析与幂等入库链路；发送人 open_id 从 list 接口 `sender` 字段提取，展示名解析失败时回退"飞书用户"。

## 验证

- `ruff check` 全部改动文件通过（仅存量 E501 不在本次范围）；
- `tests/test_job_doc_contracts.py` 10 passed；
- `tests/test_ticket_sync_mapping_boundary.py` 60 passed（含既有 messageSync 门禁测试，reconcile 通道为新增分支不影响既有语义）；
- 冒烟：任务注册、配置默认值、SDK 事件体转换、跨线程入队与队列水位均验证通过。

## 剩余风险

- 对账补录依赖飞书 `im/v1/messages` 读取权限与消息在飞书侧的保存期（默认群消息保存时长内可补）；
- 队列满丢弃最旧事件的策略在极端积压下仍会丢消息，由对账兜底补录（不改变"最终一致"的设计目标）；
- `reconcile` 补录不带真实 sender 结构（仅 open_id），个别展示名可能回退为"飞书用户"；
- 需在生产配置「评论同步」页签设置对账群并启用对账定时任务后，兜底才生效。
