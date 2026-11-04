# 凭证通用提醒（临期/刷新失败）设计

> 2026-11-04 已实施。背景：凭证刷新失败此前只落 `last_refresh_status` 列与操作审计，无主动通知；临期只有"业务解析时报凭证已到期"的事后兜底。后端日志探查三期原计划的"凭证临期提醒"升级为**凭证域通用能力**（不绑定探查业务），由用户配置是否提醒、提醒到哪、模板内容。

## 1. 设计决策

| 决策点 | 结论 | 理由 |
|---|---|---|
| 归属域 | 凭证域通用能力（`modules/credential/service/credential_alert_service.py`），不进探查服务 | 临期/刷新失败是凭证自身生命周期事件，与消费方（探查/同步/用例）无关；用户明确要求做成通用功能 |
| 判定源 | 临期= `auth_credential.expire_time` 进入提前量窗口；失败= `last_refresh_status == "failed"` | 两字段既有链路已维护（编辑页手填/刷新链路回写），零表变更；已过期（remaining<0）不提醒（属"已失效"非"临期"） |
| JWT exp 自动解析 | 未实施（三期可选增强） | 部分凭证（会话型 Cookie）无 exp；以 expire_time 为唯一判定源口径简单 |
| 发送渠道 | 复用 `TicketSyncNotifyService.send_configured_notification_async`（pushIds 走 qtr_push_target + MessageHandler；feishu_app 直发；hybrid） | "提醒到哪个位置=推送配置中的数据选择"正是用户要求的语义；跨域 import 已有先例（scheduler_maintenance 直接引 ticket 域服务） |
| 模板 | `string.Template.safe_substitute`，8 变量，缺失保留原文 | 与工单通知同范式；safe_substitute 防变量缺失炸发送 |
| 节流 | 同凭证同事件 throttleHours 窗口内只发一次；依据 `auth_credential_operation_log`（operation_type=credential_alert，message 前缀 `[事件]` like 匹配） | 复用 `_log_auto_refresh_off_once` 每日一条的审计节流范式；审计同时是追溯依据 |
| 配置存储 | sys_config `credential.notify`（JSON） | 与工单域推送配置（ticket.sync.automation）同范式；前端复用 pushIds 多选组件范式 |
| 权限 | GET/PUT notify-config 用 `system:credential:list` | 与查看凭证列表同权限，不新增权限码 |
| appSecret 安全 | GET 不回显（仅回 appSecretConfigured 布尔）；PUT 空值沿用原配置 | 与凭证密文同等对待，防误清空与明文出网 |

## 2. 配置 schema（sys_config `credential.notify`）

```json
{
  "enabled": false,
  "expiringEnabled": true,
  "refreshFailedEnabled": true,
  "expiringAheadHours": 48,
  "throttleHours": 24,
  "sendMode": "push_config",
  "pushIds": [],
  "appChatIds": [],
  "appId": "",
  "appSecret": "",
  "messageTemplate": "【凭证提醒】$event_label\n凭证：$credential_name\n事件：$event_detail\n时间：$now\n请及时到凭证管理处理。"
}
```

保存校验：提前量/节流 1~720 整数；enabled 时按 sendMode 校验渠道齐备（push_config 需 pushIds；feishu_app 需 chatIds+appId+appSecret；模板非空）。

## 3. 关键文件

| 文件 | 职责 |
|---|---|
| `server/modules/credential/service/credential_alert_service.py` | 扫描（_collect_alert_events）→ 节流（_throttled）→ 渲染（_render_template）→ 发送（send_via_channels→TicketSyncNotifyService）→ 审计留痕（_record_alert_log） |
| `server/module_task/scheduler_maintenance.py` | `check_credential_alerts` 任务（@register_job，job_doc 契约测试覆盖） |
| `server/modules/credential/controller/credential_controller.py` | GET/PUT `/system/credentials/notify-config`（固定路径注册在 `/{credential_id}` 之前，防 422） |
| `web/src/views/system/credential/components/CredentialNotifyCard.vue` | 提醒配置页签（pushIds 多选选项来自 `allPushConfig`） |
| `server/tests/test_credential_alert_service.py` | 13 用例（事件收集/模板/校验/编排打桩），全打桩不触网 |

## 4. 边界与已知限制

- 全部凭证共用一套提醒配置（不做按凭证配置）——当前凭证量级（几十）下按凭证配置是过度设计，量大后再演进。
- 提醒事件不触发刷新重试（只通知），失败凭证的恢复仍走既有刷新任务/人工。
- `_throttled` 的 like 前缀匹配依赖 message 以 `[事件类型]` 开头的写约定，`_record_alert_log` 是唯一写入点（AGENTS.md 提交规范之外需注意的内部契约）。
- 已过期凭证不提醒（remaining<0 时临期事件不命中）；过期兜底是业务解析报"凭证已到期"。
