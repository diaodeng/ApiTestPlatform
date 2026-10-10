# 2026-10-09 群推送圈人目标解析接入表格人员对象兜底

## 背景

上一笔提交（e86c85cc）完成圈人变量双源分离后，INC00001795624 实测发现规则3（targets=工单字段 current_assignee_name="龚浪"）仍解析不出邮箱：sys_user 无龚浪记录导致姓名换邮箱失败，进而回退四角色 @ 三个人。但该工单的表格原始数据（`raw_payload.fields.当前负责人`）里龚浪的人员对象**自带邮箱** `lang.gong@dmall.com`——四角色链路有"从 raw_payload.fields 按姓名搜人员对象提邮箱"的第三层兜底，圈人规则链路缺失这一层，属于能力不对齐。

## 本次变更

### 1. 规则目标姓名解析接入表格人员对象兜底（`ticket_group_mention_rule_service.py`）

- 新增 `_resolve_name_email_from_ticket_payload(ticket, name)`：从工单 `extra_data.raw_payload.fields` 遍历人员字段，按姓名匹配 `{"name":..., "email":...}` 人员对象提取邮箱（复用 `TicketSyncNotifyService._extract_email_from_raw_fields_by_name`）。
- 同步版 `_resolve_targets` 与异步版 `_resolve_targets_async` 的四个人名解析分支（field 姓名 / fixed 姓名）统一改为三级兜底：**表格 raw_payload 人员对象 → sys_user → 放弃**。raw_payload 命中时优先于 sys_user。
- 效果：表格来源的工单（外部推送/主动拉取入库都带 raw_payload），规则目标写"工单字段"或"固定姓名"都能解析到邮箱，**不再要求人员先有系统账号**。

### 2. 单测钉死两个行为（`tests/test_ticket_group_mention_rule_service.py`）

- raw_payload 兜底 3 个用例：field 姓名兜底、fixed 姓名兜底（含邮箱大小写归一化）、raw_payload 优先于 sys_user。
- 变量双源 2 个用例：规则命中时 `report_at/first_line_at/assignee_at/internal_owner_at` 从 legacy 四角色取、`mention_at/mention_rule_name` 从规则结果取；不传 legacy 时保持旧口径兼容。

### 单角色变量口径（上笔提交已实现，此处明确）

单角色 @ 变量**始终按修改圈人逻辑之前的逻辑独立解析**（四角色：提单人/一线/当前处理人/内部负责人），不管规则是否命中；圈人规则只影响 `${mention_at}` / `${mention_all_at}` / `${mention_names}` / `${mention_rule_name}` 这几个规则新增字段。

## 验证

- ruff 通过；圈人规则/通知服务/任务契约单测 **40 个全过**（新增 5 个）。
- 端到端真实数据验证（dev 库 INC00001795624，无任何 monkeypatch）：规则3命中（rule_hit=True），规则 open_ids 仅龚浪 1 人（邮箱来自表格 raw_payload），渲染结果"测试一下：@龚浪"单 @、"一线：@Andrew Wong"、"当前处理人：@龚浪"照常。
- 真实发送由用户在页面手动强推验证。

## 剩余风险

- 表格人员对象 email 为空（如"研发管理平台"这类应用账号）时兜底自然落到 sys_user，行为不变。
- 未提交前的工作区中 app/ 目录改动为其他会话内容，未纳入本次提交。
