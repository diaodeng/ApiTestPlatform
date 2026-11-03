# 群推送条件路由与 contains 条件函数 - 2026-11-03

## 变更主题

工单群消息推送的「优先级路由」升级为支持条件表达式路由：每条路由可填条件表达式（如按模块、严重等级、商家关键字路由），与既有优先级路由并存；同批给条件引擎新增 `contains(field, keyword)` 函数，**自动推送条件、圈人规则、路由条件三处通用**。

## 背景与决策

- 原优先级路由只能按工单优先级（P1~P4）路由群目标，无法表达"POS 模块的工单推到 A 群、S1 严重等级推到 B 群"这类诉求。
- 项目已有条件表达式引擎（自动推送条件、圈人规则在用），路由复用同一引擎零新增依赖。
- 用户确认：命中即停（多条命中不叠加发送）；新增 contains 且适用于所有 condition 位置。

## 实现要点

1. **条件引擎新增 contains**（`ticket_sync_condition_evaluator.py`）：`contains(module_name, 'POS')`，大小写不敏感子串匹配；字段无值返回 False；第二参数必须为字符串字面量；自动推送条件与圈人规则无需任何改动即获得该函数。
2. **路由匹配支持 condition**（`ticket_sync_notify_service.py _resolve_group_route_targets`）：路由结构从 `{priorities, pushIds, chatIds}` 扩展为 `{condition, priorities, pushIds, chatIds}`；condition 非空走表达式求值（表达式优先，priorities 不参与该条路由），为空回退存量 priorities 匹配；首条命中即停；表达式语法错误按不命中处理并告警，不阻断推送主链路；运行期实时查工作流补 `status_name` 字段（与推送条件口径一致）。
3. **保存链路语法校验**（`ticket_sync_config_service.py`）：condition 非空时保存前调用 `validate_ticket_condition_syntax`，语法错误直接抛错（与圈人规则 strict=True 同口径），不静默丢弃；条件路由允许不配 priorities；无 condition 的存量路由仍须有 priorities 才保留。
4. **字段转换函数下沉 util**（新文件 `modules/ticket/util/ticket_condition_fields_util.py`）：原 `_ticket_to_condition_fields` 位于群推送服务（上层编排），通知服务（下层）条件路由需要它，按依赖方向规则下沉为 `ticket_to_condition_fields`；getattr 防御式取值；三个调用方（群推送、圈人规则的延迟导入、通知服务）已全部切换，旧私有函数已删除。
5. **前端**（`syncAutomation/index.vue` + `hooks/useSyncConfig.js`）：路由卡片每条增加条件表达式输入框（autosize 单行）+「可用字段」PromptButton 语法速查；新增「添加条件路由」按钮（存量路由此前无新增入口）；加载/保存链路透传 condition，保存时过滤全空路由。

## 兼容性

- 存量只配优先级的路由行为完全不变（含"优先级留空的路由仅在工单优先级无法解析时兜底命中"的既有语义）。
- 未命中任何路由仍回退默认推送目标并记告警日志；手动发消息的"同步群列表留空回退路由所有群"取并集口径不变。
- 配置存 JSON 键，无 SQL 迁移；Agent 零改动。

## 测试

- 新增 `server/tests/test_ticket_group_push_condition_route.py` 19 用例：contains 求值语义（命中/不命中/空值/非字符串/组合/语法错误）、条件路由匹配（命中/首命中即停/不命中回退优先级/存量兼容/兜底语义/语法错误不阻断/缺工单防御）、保存校验（条件路由免 priorities/错误抛错/存量须有 priorities）、util 回归（datetime ISO 转换/status_name 注入）。
- 相关回归 114 用例全过（condition/notify/group_push/mention/sync_config 过滤）。
- 前端 `npm run build:prod` 构建通过。

## 部署

服务端重启 + 前端重建 dist 部署；无库表变更、Agent 零改动、无需登记定时任务。
