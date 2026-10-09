# 2026-10-08 工单通知圈人规则：群推送 @ 指定人 + 催办按条件圈收件人

## 变更主题

工单群推送与按人催办新增"圈人规则"：可配置"满足什么条件圈什么人"（指定邮箱/姓名 或 工单人员字段），并支持兜底人员。解决"两个内部负责人需按不同条件圈不同人、且负责人可能不在工单数据中"的场景。

## 群推送圈人规则（groupPush.mentionRules）

- 新配置键：`groupPush.mentionRules`（规则列表）、`groupPush.mentionRuleHitStrategy`（first/all，默认 first）。
- 规则结构：`{ name, condition, targets, fallbacks }`；条件为工单条件表达式（与 autoPushCondition 同引擎），留空=匹配所有工单（兜底规则放最后）。
- targets/fallbacks 每项 `{ type: fixed|field, value: [...] }`：fixed=邮箱/姓名；field=工单字段名（不限于四角色）。
- targets 可为空：没配推送人时直接走兜底；兜底也解析不出人时回退四角色行为。
- 未配置/未命中时行为与历史完全一致（零行为变化）。
- 新模板变量：`${mention_rule_name}`、`${mention_names}`。
- 命中后只影响 `@` 谁，不影响发送闸门/群/模板。

## 催办收件人圈定（personReminder）

- 新配置键：`personReminder.circleMode`（person/rule，默认 person）、`personReminder.receiverRules`（规则结构同上）、`personReminder.receivers`（固定收件人列表）。
- `receivers` 非空时催办清单整单直发固定收件人，优先级最高。
- `circleMode=rule` 时逐条超时工单求值规则（第一条命中），按解析出的收件人邮箱聚合后发送；第一期仅支持本地数据源。
- 定时任务 kwargs 级覆盖新增 `receivers`、`circleMode`、`receiverRules`，可建多任务实现"不同数据范围通知不同人"。

## 预览接口

- `POST /ticket/sync/notify/mention-rule/preview`：传 `ticketNo` + `scene`（group_push/person_reminder），返回命中规则、目标解析明细、最终收件人，不发送。

## 主要变更文件

| 文件 | 变更 |
|---|---|
| `server/modules/ticket/service/sync/ticket_group_mention_rule_service.py` | 新增：圈人规则子服务（归一化/条件求值/人员解析/兜底/群消息@解析/预览，sync+async） |
| `server/modules/ticket/service/sync/ticket_sync_notify_service.py` | 群消息圈人注入点（sync/async）替换为规则优先+回退；催办新增 receivers 直发与 rule 模式分支（sync/async）；本地超时平铺收集器（sync/async）；模板变量扩展 |
| `server/modules/ticket/service/sync/ticket_sync_config_service.py` | groupPush/personReminder 默认配置与 normalize 新增圈人键 |
| `server/modules/ticket/service/sync/ticket_sync_notification_job_service.py` | 任务级覆盖归一化 `_normalize_person_override`；预览服务方法 |
| `server/module_task/scheduler_maintenance.py` | 催办任务 kwargs 支持 receivers/circleMode/receiverRules 覆盖 |
| `server/modules/ticket/controller/ticket_sync_controller.py`、`entity/vo/ticket_vo.py` | 预览接口与请求模型 |
| `web/src/views/ticket/syncAutomation/components/MentionRuleEditor.vue`、`TargetListEditor.vue` | 新增：圈人规则编辑器组件 |
| `web/src/views/ticket/syncAutomation/index.vue`、`hooks/useSyncConfig.js` | 群推送卡片"圈人规则"块、催办卡片"收件人圈定/固定收件人/催办圈人规则"块、表单载入与保存归一化 |

## 验证

- 后端单测 `tests/test_ticket_group_mention_rule_service.py` 20/20 通过；全量 641 passed（6 errors 为存量环境问题，stash 验证与改动无关）。
- ruff：所有新增文件 0 错误。
- 前端 `npm run build:prod` 构建通过。
- 待生产/联调验证：真实飞书邮箱→open_id 解析、催办 rule 模式真实发送、预览接口在真实工单上的命中核对。

## 2026-10-09 增补：条件语法错误改为保存拦截（不再静默丢弃）

上线后发现缺陷：用户在规则条件里误写单个 `=`（如 `merchant_name = 'xxx'`）时，后端保存链路把该规则静默剔除、整体仍返回"保存成功"，用户误以为保存成功但 GET 回来规则为空。改为双层拦截：

- 后端 `normalize_rules` 新增 `strict` 参数：保存链路（groupPush.mentionRules / personReminder.receiverRules 两处 normalize）传 `strict=True`，条件语法错误抛 `ValueError`，错误信息指明"第 N 条规则（名称）+ 具体语法错误（含位置与修正建议）"，整次保存失败、库中配置不被污染；任务级覆盖归一化（`_normalize_person_override`）保持非 strict（运行期容错语义不变）。
- 条件求值器新增 `validate_ticket_condition_syntax()`：只做语法校验不字段求值。
- 前端保存前预校验（`web/src/views/ticket/syncAutomation/utils/conditionSyntax.js`）：检查单等号、未闭合字符串/括号、括号类型不匹配、空调用等常见错误，逐条列出错误并阻断保存，弹窗关闭后表单数据原样保留；`plugins/modal.js` 新增 `alertWarningHtml`（HTML 换行渲染）。漏检的语法错误由后端 strict 硬失败兜底，接口返回具体错误。

### 增补涉及文件

| 文件 | 变更 |
|---|---|
| `server/modules/ticket/service/sync/ticket_sync_condition_evaluator.py` | 新增 `validate_ticket_condition_syntax` |
| `server/modules/ticket/service/sync/ticket_group_mention_rule_service.py` | `normalize_rules` 新增 strict 参数 |
| `server/modules/ticket/service/sync/ticket_sync_config_service.py` | 两处保存链路 normalize 传 strict=True |
| `server/tests/test_ticket_group_mention_rule_service.py` | 新增 3 个 strict 行为用例（23/23 通过） |
| `web/src/views/ticket/syncAutomation/utils/conditionSyntax.js` | 新增：条件语法前端预校验 |
| `web/src/views/ticket/syncAutomation/hooks/useSyncConfig.js` | handleSave 保存前拦截并弹窗列错 |
| `web/src/plugins/modal.js` | 新增 alertWarningHtml |

### 增补验证

- 后端单测 23/23 通过；ruff 0 新增错误（config_service 11 个错误经 stash 对比确认为存量）。
- 浏览器实测（81 端口 dev 环境）：错误条件点保存被前端拦截并提示"位置 18 用了单个 '='…"，关闭弹窗后输入内容保留；绕过前端直发 PUT 时后端返回"第 2 条圈人规则（坏规则X）的条件表达式语法错误…"且库中配置未被改动；改回正确条件后保存成功。
