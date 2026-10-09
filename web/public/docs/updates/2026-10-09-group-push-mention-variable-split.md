# 2026-10-09 群推送圈人变量口径修复（规则命中后单角色 @ 变量保持工单四角色）

## 背景

配置圈人规则后（如 INC00001795624 的第三条兜底规则 targets=工单字段 current_assignee_name），规则命中时消息里单角色变量（`一线：${report_at}`、`当前处理人：${assignee_at}`）渲染为**空行**——此前实现里规则命中后模板变量只注入规则结果（role 标记为 `rule:规则名`），不带 reporter/assignee 等角色信息，单角色变量找不到对应 open_id 就渲染为空。

## 本次变更（服务端 `modules/ticket/service/sync/ticket_sync_notify_service.py`）

1. **单角色 @ 变量与 `${mention_at}` 分离双源**：
   - 发送主方法（同步 `send_group_message_for_ticket` + 异步 `send_group_message_for_ticket_async`）先解析**四角色**（提单人/一线/当前处理人/内部负责人），再解析圈人规则；两份结果分别传入 `_build_group_mention_template_variables`。
   - `${mention_at}` / `${mention_all_at}` / `${mention_names}` / `${mention_rule_name}` 取**规则结果**（命中时=规则圈的人；未命中回退时=四角色，与历史一致）。
   - `${report_at}` / `${first_line_at}` / `${assignee_at}` / `${internal_owner_at}` 等单角色变量**始终取四角色结果**，规则命中不再清空这些行。
   - `_resolve_group_mention_by_rules_or_legacy(_async)` 增加 `legacy_open_ids/legacy_targets` 参数（未命中时复用调用方预解析结果，不重复查询），返回值增加第三个元素 `rule_hit`。
2. **邮箱→飞书用户查询加短 TTL 缓存**（`_email_feishu_user_cache`，同步/异步共用，TTL 300 秒）：一次发送内规则与四角色先后解析同批邮箱不重复外呼飞书；人员邮箱变更最多延迟 5 分钟生效。

### 附带排查结论（非代码问题）

- 群推送异步链路的规则解析传入的是异步版 `_resolve_sys_user_by_name_async`（用拦截法实测确认），不存在"同步函数进异步会话"崩溃；此前模拟脚本报 `AsyncSession object has no attribute query` 是脚本自身调用了同步入口所致。
- 规则3"工单字段 current_assignee_name"解析不出龚浪的真因：dev 库 `sys_user` 表无龚浪记录（工单字段值是人名时按系统用户换邮箱，查不到即解析失败→回退四角色 @ 一串人）。**处理方式：在系统管理补龚浪的系统账号（邮箱 lang.gong@dmall.com）后，规则3即可自动解析并单独 @ 龚浪。**

## 验证

- `ruff check` 本次改动文件全过；圈人规则/通知服务/任务文档契约单测 35 个全过。
- 端到端模拟（monkeypatch 龚浪的 sys_user 解析）：规则3命中时 `${mention_at}`=龚浪 1 人，`一线`@Andrew Wong、`当前处理人`@龚浪 照常渲染，完全符合预期。
- 真实发送未执行（用户选择先补系统用户数据后自行验证）；发送链路代码与模拟复刻段完全一致。

## 剩余风险

- 邮箱缓存 TTL 内（≤5 分钟）飞书侧人员邮箱变更不会立即反映；可重启服务或等待过期。
- 全仓 ruff 存量 593 个告警与本此改动无关（分布在 scripts/、hrm、credential 等文件）。
