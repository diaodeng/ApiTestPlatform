# 2026-10-16 工单评论：飞书已读回执事件报错消除

## 背景

生产日志持续出现：

```
ERROR | lark_oapi.ws.client:_handle_data_frame:326 - [-] handle message failed, ... err: processor not found, type: im.message.message_read_v1
```

性质与 2026-10-13 的表情回复事件（`im.message.reaction.created_v1`）完全同类：飞书开放平台侧订阅了"消息已读回执"事件，SDK 长连接收到该事件后在本地处理器映射表中找不到对应 processor，便按错误级别打日志。该事件只表示群成员读过了某条消息，与工单评论同步链路无关，不影响任何功能，也不是消息丢失——真正的消息接收事件 `im.message.receive_v1` 一直有处理器且正常工作。

## 变更内容

改动仅在 `server/modules/ticket/service/collaboration/ticket_feishu_event_listener_service.py`，处理方式与表情回复事件一致：

1. 新增 `_handle_message_read_event` 空处理器：仅解析 `event.reader`（阅读人 open_id、read_time）与 `event.message_id_list`（已读消息 ID 列表）落 DEBUG 日志，不参与业务、不抛异常回 SDK；
2. 构建事件分发器时追加 `.register_p2_im_message_message_read_v1(...)` 注册；
3. 启动日志同步列出三类已注册事件，便于排查确认。

## 验证

- `ruff check` 通过；
- 确认当前 SDK 版本存在 `register_p2_im_message_message_read_v1` 注册方法（lark_oapi `event/dispatcher_handler.py:1264`）；
- 用 SimpleNamespace 模拟正常事件、`event=None`、空对象三种形态冒烟，均只落 DEBUG 日志不抛异常。

## 剩余风险

- 该处理器只在长连接监听启动（进程重启或看门狗拉起）后生效，重启前 ERROR 日志仍会继续出现；
- 飞书侧若新增订阅事件类型（如卡片回调等），未注册处理器时仍会刷同类错误——处理模式已固化为"注册空处理器消除噪音"，后续遇到按同样方式处理即可。

## 关联文档

- 用户说明：`web/public/docs/ticket/ticket-attachment-comments.md`（已知问题修复记录）
