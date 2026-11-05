# 2026-11-04 凭证通用提醒：临期/刷新失败按配置推送

凭证管理新增**通用提醒能力**（此前刷新失败只落状态列与审计日志，无主动通知；临期只有到期后业务报错兜底）：

## 功能

- 两类提醒事件：**凭证临期**（expire_time 进入提前量窗口，默认 48 小时，可配 1~720）与**刷新失败**（最近刷新状态 failed），可独立开关。
- 提醒位置复用推送配置管理：pushIds 多选（飞书机器人/飞书应用/邮件，取决于推送配置）或飞书应用直发（appId/appSecret + 群 chatId），也可 hybrid 同时发。
- 提醒模板可自定义（string.Template 变量：`$credential_name`/`$event_label`/`$event_detail`/`$expire_time`/`$remaining_hours`/`$refresh_message`/`$now` 等，缺失变量保留原文）。
- 节流防轰炸：同一凭证同一事件在窗口内（默认 24 小时，可配）只发一次，依据凭证操作审计（operation_type=credential_alert，message 前缀 `[事件类型]` 匹配）。

## 实现

- 服务端：`server/modules/credential/service/credential_alert_service.py`（扫描/节流/渲染/发送，渠道发送复用工单域通用通知服务 `TicketSyncNotifyService.send_configured_notification_async`）。
- 定时任务：`module_task.scheduler_maintenance.check_credential_alerts`（无业务参数；建议 1~6 小时周期，需在定时任务管理登记）。
- 配置端点：`GET/PUT /system/credentials/notify-config`（sys_config 键 `credential.notify`；appSecret 不回显、保存空值沿用原值防误清空）。
- 前端：凭证管理页新增"提醒配置"页签（`CredentialNotifyCard.vue`：开关/提前量/节流/渠道/模板+变量说明）。

## 部署提示

服务端重启生效；前端重建 dist；需在定时任务管理登记 `check_credential_alerts` 任务。无库表变更（节流依据既有凭证操作审计表）。

详见用户说明：[凭证管理](../credential_management.md)「凭证提醒」小节，任务说明：[定时任务总览](../job_tasks.md)「凭证提醒」小节。
