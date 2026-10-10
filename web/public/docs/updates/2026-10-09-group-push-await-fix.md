# 2026-10-09 群推送 @ 人全空修复（异步飞书查询 await 缺括号）

## 现象

手动发送工单群消息时，消息里所有 @ 变量（一线 / 当前处理人 / `${mention_at}` 等）全部渲染为空，消息正文其余字段（工单号、主题、商家、门店、详情链接）正常。示例工单：INC00001793482、INC00001796392。

同时段**定时任务的人维度催办每天正常**——两条链路共用同一套飞书查询逻辑，表现却完全不同。

## 根因

服务端 `TicketSyncNotifyService` 的异步飞书请求方法 `_request_feishu_json_async` 在 2026-09-30 全链异步化改造（阶段3c-4批7）时被机械加 `await` 但少加了一对括号，形成 6 处同模式错误写法：

```python
# 错误写法（6 处）：Python 先对"协程对象"取 .get 属性，必然抛 AttributeError
await cls._request_feishu_json_async(...).get("data")

# 正确写法：先 await 拿到响应字典，再取 .get
(await cls._request_feishu_json_async(...)).get("data")
```

该异常被方法内的 `try/except` 捕获后仅记一条 warning 日志（`飞书用户查询失败 ... error='coroutine' object has no attribute 'get'`）并返回 None，链路继续执行——于是邮箱永远换不到飞书 open_id，所有 @ 变量渲染为空。

### 为什么定时催办不受影响

定时任务链路（`scheduler_maintenance` → `run_person_reminder_services` → 同步版 `run_person_overdue_reminder`）调用的是**同步版** `query_feishu_user_by_email` / `query_bitable_records`，这两个方法没有此 bug，所以定时催办一直正常。只有走 `await` 异步链的路径（手动发送群消息、群消息入站 open_id 转姓名、异步版多维表格拉取预览、异步版汇总统计等）会踩中。

### 受影响的 6 处位置

| 位置（修复前行号） | 方法 | 影响 |
|---|---|---|
| 4195 | `iter_bitable_records_async` | 多维表格数据源的异步催办/日报统计/拉取预览全链断 |
| 4259 | `query_bitable_fields_async` | 多维表格字段元数据读取失败 |
| 4355 | `_batch_get_bitable_record_shared_urls_async` | 记录分享链接批量补查失败 |
| 4481 | `query_feishu_user_by_email_async` | 邮箱→open_id 全失败（群推送 @ 全空的直接根因） |
| 4499 | 同上方法内第二处调用 | 用户详情查询失败 |
| 4529 | `query_feishu_user_by_open_id_async` | open_id→姓名/详情失败 |

### 顺带发现并修复的圈人规则缺陷（2026-10-08 功能上线时遗留）

1. **群推送圈人链路取不到 `status_name`**：规则条件引用 `status_name` 时，群推送链路从不传该参数（恒为空串），导致条件含 `status_name` 的规则永远不命中。已修复：群推送规则解析前实时查工单工作流状态，与"推送条件"取值口径一致（同步 + 异步两条链路）。
2. **规则命中但人员解析不出 @ 时不再静默发空 @ 消息**：此前规则 targets/fallbacks 解析出"人员明细"但 open_id 全失败时不会回退四角色，消息一个 @ 都没有。现在改为只要解析不出任何 open_id 就回退四角色解析。
3. **dev 配置邮箱笔误**：圈人规则"熊杰"的 targets 邮箱 `jie.xiong@dmall.cmom`（.cmom 查不到飞书用户）已修正为 `jie.xiong@dmall.com`（仅 dev 环境配置数据，非代码）。

## 变更文件

- `server/modules/ticket/service/sync/ticket_sync_notify_service.py`：6 处 `await ...(...).get(...)` 补括号；群推送圈人统一入口（同步/异步）传入 `status_name`；规则 open_id 全失败回退四角色（同步/异步两处）。
- dev 库 `sys_config.ticket.sync.automation`：圈人规则邮箱笔误修正（配置数据）。
- `web/public/docs/ticket-sync-automation.md`：同步更新"群推送圈人规则"行为要点。

## 验证

- `uv run ruff check` 通过；`tests/test_ticket_group_mention_rule_service.py` + `tests/test_ticket_notify_service.py` 共 25 个用例全部通过。
- 修复前后端到端对比：修复前模拟渲染 @ 全空且日志每步报 `coroutine object has no attribute 'get'`；修复后两条工单 @ 标签全部正常。
- dev 环境真实发送 INC00001793482 / INC00001796392（force_push）成功，群里收到带 @ 的完整消息。
