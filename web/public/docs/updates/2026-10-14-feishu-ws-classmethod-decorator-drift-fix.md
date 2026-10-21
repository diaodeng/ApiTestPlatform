# 2026-10-14 飞书长连接消息丢失修复（@classmethod 装饰器错位）

## 现象

上午发版后生产日志持续报错，飞书群消息不再入库：

```
飞书事件体转换失败，消息被丢弃: error=TicketMessageSyncService.build_sdk_event_payload()
missing 1 required positional argument: 'sdk_event'
```

## 根因

提交 `3bb1eb68`（对账补录加固）中，`ticket_message_sync_service.py` 出现装饰器错位：

- `_normalize_sdk_mention` 方法上连续写了两行 `@classmethod`；
- 紧随其后的 `build_sdk_event_payload` 定义上反而**没有**装饰器。

该方法签名是 `def build_sdk_event_payload(cls, sdk_event)`，缺少 `@classmethod` 时它退化为实例方法。派发服务以 `TicketMessageSyncService.build_sdk_event_payload(sdk_event)` 类方式调用，`cls` 形参吃掉了 `sdk_event` 实参，Python 报"缺少 sdk_event 参数"——报错指向调用方（派发服务），而非定义处，具有误导性。

同类错位在 `_match_ticket_by_message_context` 上也存在一处（该方法一直无人以类外调用方式触发，所以没暴露）。

## 修复

- 提交 `1c678ffb`：删除两处连续重复的 `@classmethod`，并把装饰器补回 `build_sdk_event_payload` 定义上。
- 验证：构造最小 SDK 事件对象按生产调用方式（类直接调用）执行，payload 结构完整；相关测试套件中 dispatch engine 一个失败为既有失败（本地连不上 dev MySQL，socket 超时），与本修复无关。

## 影响与恢复

- 影响窗口：上午发版起至重新发版止，期间所有飞书群消息事件均被丢弃（报错日志中的 message_id 可用于核对哪些消息未入库；历史消息不在实时事件里，错过的事件无法由长连接重放）。
- 恢复方式：重新发版后新消息即恢复正常入库；窗口期错过的消息如需补录，通过既有对账补录能力处理。

## 附带说明

生产日志同期还有两类与本问题无关的报错：

1. `processor not found, type: im.message.message_read_v1`：飞书 SDK 收到"消息已读"事件但未注册对应处理器，属于噪声，不影响消息入库。
2. `Invalid weekday literal '0/1'`：任务编辑时 cron 表达式里"数字/步长"形式（如 `1/1`）Celery 不支持；web 端 Crontab 组件已同步修复为生成"起点-上限/步长"形式（该修复随前端另行发版）。
