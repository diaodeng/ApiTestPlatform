# 工单人员字段一致性修复（串人治理 + 为空筛选）

- 日期：2026-11-18
- 状态：已实施（代码 + prod 存量修复）
- 关联：`ticket-sync-automation.md`（同步链路）

## 背景与根因

同步链路历史缺陷导致 `ticket` 表人员字段（当前处理人/1线人员/内部负责人）出现"串人"数据：
ID 是上一个人的、名称是新人的。典型样本：工单 00009476 `current_assignee_id=4`（熊杰）但
`current_assignee_name='许梦轲'`。

根因链（三处叠加）：

1. 拉取字段映射只映射了姓名键，没映射邮箱键，邮箱没进匹配输入；
2. 人员解析失败（按名称查 sys_user 未命中）返回 `(None, 外部名)`；
3. automation 层与 payload 层把**旧工单/旧载荷的历史 ID 兜底回填**，而名称无条件写新值 → 串人成型。

## 修复口径（用户拍板）

- **名称永远使用外部系统原样名称**，禁止用内部昵称覆盖（内部昵称可自定义漂移）；
  仅当外部名称为空且邮箱匹配成功时才用内部昵称补名称。
- **人员匹配以邮箱为准**，名称不作为匹配依据（外部名称与内部名称可能不同）。
- 解析失败 → **ID 置空 NULL、名称保留外部原样**；禁止回填历史 ID。
- 本轮同步完全未携带人员信息 → 保留库中现值（人员未变化）。
- "显示漂移"（ID 正确但名称是历史外部名，与 sys_user 当前昵称不符）**不修**，是合法状态。
- "为空"口径 = `ID IS NULL`（名称空串与 NULL 都视为无名称）。

## 代码变更

| 文件 | 变更 |
|---|---|
| `ticket_sync_field_mapping_service.py` | `resolve_external_person_by_mapping_or_email` / `resolve_remote_assignee_by_email_or_name` 名称口径改为外部名优先（匹配成功也返回外部原始名称） |
| `ticket_sync_automation_service.py` | 删除三处解析失败后的旧 ID 回填（assignee/first_line/internal_owner） |
| `ticket_sync_payload_service.py` | ID 三分支口径（解析成功写/失败置空/未携带保留）+ `merge_external_text_fields` ID 与名称更新条件对称化（同轮同源）+ 落库防线（有名称无 ID → 强制置空，推广到 external 场景） |
| `ticket_dao.py` | 新增 `PERSON_EMPTY_SENTINEL`（"none"）+ `_person_id_filter`：人员筛选支持 `none` 哨兵值，可与 ID 混用（`none,4` = 为空或为熊杰） |
| `web/src/views/ticket/components/UserSelect.vue` | 新增 `emptyOption` 开关，注入"（未指定）"伪选项（值=none） |
| `web/src/views/ticket/index.vue` | 三个人员筛选（当前处理人/1线人员/内部负责人）开启 `empty-option` |

测试：`tests/test_ticket_sync_mapping_boundary.py` 新增 4 个回归用例（邮箱命中保持外部名/解析失败置空/未携带保留现值/解析失败名称外部原样）；
`tests/test_ticket_person_filter_sentinel.py` 新增 10 个哨兵值单测。

## prod 存量修复（2026-11-18 已执行）

两轮共修复 **474 条**（399 + 75，第一轮候选 SQL 只按 current_assignee 选行漏掉 first_line/internal_owner 单独串人的工单，第二轮补修）：

- 邮箱命中 sys_user → 只更 ID，名称更新为报文实际外部名称；
- 邮箱未命中/无邮箱 → ID 置空，名称保留/更新为报文外部名称；
- 修复后复检：三字段"真串人"（报文邮箱指向他人）= **0**；
- 残留约 222 条"名称与 sys_user 昵称不符"均为显示漂移（邮箱印证 ID 正确），按口径保留；
- `ticket_issue.owner_id` 随工单修复链路兜底，无需单独修复。

## 注意事项

- 新同步链路解析失败会置空 ID：按人员 ID 统计的工单数可能下降（部分工单转入"未指定"）。
- 查询"人员为空"使用哨兵值 `none`：前端选项显示为"（未指定）"。
- 历史上已按旧 ID 发出的催办/统计不可追溯修正。
