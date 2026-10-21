# 2026-10-20 查看密钥 AsyncSession 同步调用崩溃修复与同类隐患排查

## 变更主题

修复「API Key 管理 → 查看密钥」报错 `'AsyncSession' object has no attribute 'query'`；对全服务做 AST 级同类隐患扫描，一并修复工单服务 3 个方法与 2 个控制器共 11 处同族缺陷（同步 DAO 调用、commit/rollback 未 await）。

## 事故根因

- `api_key_service.view_api_key_services` 是异步方法（持有 `AsyncSession`），但密码校验时调用了同步版 `UserDao.get_user_basic_by_id`，其内部使用 `db.query(...)` —— `AsyncSession` 没有 `query` 属性，接口直接 500。DAO 层早已有语义一致的异步版 `get_user_basic_by_id_async`，只是这里漏改。
- 同族隐患：异步方法里裸调同步 flush/commit/rollback 或同步 DAO 变体，在请求到达对应分支时才爆炸，静态不容易发现。

## 变更内容

### 后端

- `module_admin/service/api_key_service.py`：`view_api_key_services` 改调 `UserDao.get_user_basic_by_id_async`。
- `modules/ticket/service/core/ticket_service.py`（3 个异步方法）：
  - `delete_ticket` / `assign_ticket` / `add_event`：`TicketDao.add_event_sync`（内部同步 `db.flush()`）改为 `await TicketDao.add_event`；`add_event` 内写开发者消息由同步 `cls._add_message` 改为 `await TicketCommentCoreService.add_message_async`；配套 `query_db.commit()/rollback()` 补 `await`。
  - `save_workflow_status` / `delete_workflow_status` / `save_workflow_transition` / `delete_workflow_transition` / `create_knowledge` / `update_knowledge` / `delete_knowledge`：commit/rollback 补 `await`。
- `modules/ticket/controller/ticket_config_controller.py`：相似度配置查询/保存 2 处 `query_db.rollback()` 补 `await`。
- `modules/ticket/controller/ticket_log_pull_controller.py`：日志拉取创建/管理创建 2 处 `query_db.rollback()` 补 `await`（IntegrityError 分支，撞唯一键时必经）。

## 排查方法与结论

用 Python AST 脚本全量扫描 `server/`：找出所有持有 `AsyncSession` 参数的异步函数，检查函数体内

1. 在会话参数上直接调用 `query/add/merge/commit/rollback/flush` 且未 await；
2. 调用 `*Dao` 方法传入了会话参数且未 await。

扫描命中 85 处，逐一核实后真问题即上述 11 处已修；其余为三类误报：`db.add()` 在 AsyncSession 上本身合法、`credential_dao` 等双模式方法内部有 `isinstance(db, AsyncSession)` 自适应分支、独立同步会话（`SessionLocal()` 桥接闭包）。`api_provider_service` 的同步版 `view_ai_provider_secret_services` 虽也调了同步 `UserDao.get_user_basic_by_id`，但其控制器走异步版，同步版已无任何调用方，未改动。

## 测试

- `test_ticket_comment_and_attachment_sync.py` + `test_ticket_ai_reply_resend.py` 共 30 用例通过（覆盖 `add_message_async` 链路与桥接闭包）。
- `test_no_defer_in_async_dao.py` 8 用例通过。
- ruff 检查 4 个修改文件全过（`ticket_config_controller.py` 的 I001 导入排序为存量问题，与本此改动无关，未触碰）。
- 复扫 AST 归零：剩余命中均为已核实的误报。

## 剩余风险

- 同步版遗留方法（`*_sync`、`TicketService.create_ticket`、`add_comment` 等）仍存在，供未迁移域过渡使用；本次只修异步链路上的误用，未做删除（超出最小改动范围）。
- AST 扫描脚本为一次性排查工具，未入库；后续如需防腐可考虑加入 CI（本次未做）。
