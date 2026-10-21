# 工单版本登记对账功能

## 概述

对比本地工单的「预计修复版本」（`ticket.planned_fix_version_id` → 版本中心 `version_key`）与飞书多维表格版本登记表（如「版本发布登记表」）中「CR# or IN# or Jira No.」字段登记的工单号，做**两层检查**：

1. **未登记**：已排期修复但登记表中查不到工单号的工单；
2. **版本不一致**（2026-10-16 起）：已登记的工单，其本地版本号与表格「发布版本」列的值是否一致（按点分段数值比较，非文本等于）。

两份清单合并进同一条消息发给配置的固定收件人。业务背景：版本登记表由研发在飞书多维表格维护，工单系统侧排了版本但研发漏登记、或登记版本与排期不一致时，需要定期提醒纠正。

## 架构与分层

| 层 | 位置 | 职责 |
| --- | --- | --- |
| 独立服务 | `modules/ticket/service/sync/ticket_version_registration_check_service.py` `TicketVersionRegistrationCheckService` | wiki 链接解析、登记索引构建、本地对比、版本一致性检查、消息发送（只对账不回写） |
| 配置 | `ticket_sync_config_service.py` 配置段 `versionRegistrationCheck`（默认值 `default_version_registration_check_config` + 归一化 `normalize_version_registration_check_config`） | 归一化方法同时服务保存链路与任务覆盖合并 |
| 编排 | `ticket_sync_notification_job_service.py` `run_version_registration_check_services_async` | 读配置 → `resolve_bitable_runtime_config` 继承公共连接 → 调对账服务 |
| 接口 | `ticket_sync_controller.py` `POST /ticket/sync/notify/version-registration-check/run`（VO `TicketSyncVersionRegistrationCheckRunModel`，权限 `ticket:sync:config:edit`） | 手动执行，支持 `dryRun` 与 `overrideRegisteredTicketNos` |
| 定时任务 | `scheduler_maintenance.py` `module_task.scheduler_maintenance.ticket_version_registration_check` | 协程任务，`AsyncSessionLocal` + `asyncio.run` 统一驱动 |

## 关键实现

### wiki 链接解析

- 配置的 `spaceUrl` 支持 `/wiki/<token>` 分享链接和 `/base/<token>` 直链。
- wiki 链接调 `GET /wiki/v2/spaces/get_node?token=<token>` 换 `obj_token` 作为 `app_token`（**不传 obj_type**：该参数仅用于云文档实际 token，误传会被当 bitable 文档查找报 131005；131006=应用无节点阅读权限，需把应用加为知识库可阅读成员）；base 直链 token 即 `app_token`。
- 解析失败不抛异常中断任务，包装为 skipReason 返回（定时任务不算失败），131005/131006 附带可操作提示。

### 登记索引构建（build_registered_index）

- **拉取强制忽略视图（2026-10-16 起）**：`pull_config` 不再传 `viewId`，视图自带的默认筛选条件会把部分登记记录滤掉（生产实测：某视图仅 29 条 vs 全表 2744 条），导致"表里有却报未登记"的误报；不传 view_id 飞书按全表原始数据返回。全表数据量由分页拉取消化（500/页），不进消息。
- 复用 `FeishuBitableUtil.normalize_record_scalar` 把字段值归一为文本（兼容文本/富文本/数组）。
- 按分隔符（逗号/分号/空格/斜杠/# 等）切分后，正则提取「字母前缀+数字」形片段（如 `INC00002105432`、`CR123`）；无字母前缀的纯数字编号也保留；不含数字的纯备注文本丢弃。
- 全部大写归一；同时构建「工单号 → 表格发布版本」索引（一行多个工单号共享该行的发布版本值）。
- **字段可配置**：`crField`（登记工单号）必填，未配置时跳过执行并记 warning；`versionField`（发布版本）选填，未配置时只做登记对比不做一致性检查并记 info。

### 本地对比（collect_missing_tickets_async）

- 查询条件：`del_flag=0`、`planned_fix_version_id` 非空、关联版本 `enabled=true`。
- **状态过滤默认关闭**（2026-10-16 起）：`excludedStatuses` 留空=不过滤任何状态（含已关闭工单都检查），显式配置后才 `notin_` 过滤。
- `versionKeys` 白名单非空时只对比指定版本键（大写匹配）。
- **版本号范围过滤**（2026-10-16 起）：`minVersion`/`maxVersion` 闭区间，按点分段数字比较（`_normalize_version_boundary` 解析边界、`_version_key_in_range` 判断）；版本键无数字段无法比较时视为不在范围内并记 warning。
- 结果按（版本键，工单号）稳定排序。

### 版本一致性检查（_is_version_text_consistent）

- 两侧各提取点分段数字元组（`_parse_version_key_segments`），逐段数值比较、缺失段补 0（`_compare_version_segments`）：`1.1.1.1` 与 `v1.1.1.1`、`1.1.1.1.0` 一致，与 `1.1.1.2` 不一致。
- 任一侧无数字段时退化为忽略大小写的原文比较。
- 表格发布版本为空的登记记录不参与检查。

### 消息发送

- 复用 `TicketSyncNotifyService` 现有能力：`_render_template`（`${var}` 语法）、`_send_feishu_text_messages_with_details_async`（email 私聊）、`_send_push_messages_async`、`_resolve_sys_user_by_name_async`。
- 收件人口径与人员催办 `receivers` 直发模式一致：邮箱直发、姓名查 `sys_user`。
- **两份清单都为空时不发送任何消息**（避免噪音）。
- 消息行数上限 `maxRowsInMessage`，每份清单独立截断并提示总数。

## 配置段结构（versionRegistrationCheck）

| 键 | 默认 | 说明 |
| --- | --- | --- |
| enabled | false | 总开关 |
| sendMode | feishu_app | push_config / feishu_app / hybrid |
| pushIds | [] | 推送配置渠道 |
| appId/appSecret | "" | 留空经 `resolve_bitable_runtime_config` 继承 bitableCommon → feishuAuth |
| spaceUrl | "" | wiki 分享链接或 base 直链 |
| tableId | "" | 数据表 ID；**拉取强制忽略视图**（viewId 已废弃：视图筛选会滤掉登记记录造成误报，不传 view_id 飞书按全表原始数据返回） |
| crField | "" | 登记工单号字段名，需与列名完全一致；未配置跳过并记日志 |
| versionField | "" | 表格发布版本字段名，选填；未配置不做一致性检查并记日志 |
| versionKeys | [] | 版本键白名单，空=全部启用版本 |
| excludedStatuses | [] | 排除状态，**空=不过滤**（2026-10-16 起不再默认 closed） |
| minVersion/maxVersion | "" | 版本号范围闭区间（含两端），空=不限制 |
| pageSize | 500 | 拉取分页（1-500） |
| receivers | [] | 固定收件人（邮箱/姓名） |
| messageTemplate/rowTemplate/mismatchRowTemplate | "" | 消息/未登记行/不一致行模板，空用内置默认 |
| maxRowsInMessage | 100 | 每份清单行数上限 |

消息模板变量：`${now_time} ${version_keys} ${missing_count} ${rows_text} ${mismatch_count} ${mismatch_rows_text}`；行模板变量：`${index} ${ticket_no} ${title} ${version_key} ${version_name} ${registered_version} ${status} ${assignee} ${ticket_url}`。

## 返回结构摘要

- 跳过：`{skipped: true, skipReason, triggerSource}`。
- 试运行：`{skipped: false, dryRun: true, registeredTicketNoCount, missingCount, missingTickets[], mismatchCount, mismatchTickets[], messagePreview, receiverResults[]}`。
- 正式执行：同上但 `dryRun: false`，无 `messagePreview`，receiverResults 含 pushSuccessCount/privateSuccessCount。
- mismatchTickets 每项在 missingTickets 基础上多 `registeredVersion`（表格发布版本文本）。

## 注意事项

- 飞书应用需要表格读权限 + im 发消息权限。
- 该链路不回写多维表格，也不改本地工单，是纯只读对账 + 通知。
- 收件人解析不到邮箱时私聊跳过并记日志，不影响推送渠道。
- 定时任务第一期不支持参数级覆盖（kwargs 全部读全局配置），后续有需求可参照催办 `_build_person_reminder_config_override` 扩展。
