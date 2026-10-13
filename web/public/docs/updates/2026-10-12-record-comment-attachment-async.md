# 2026-10-12 记录评论拉取与附件换链异步化

## 变更背景

多维表格记录评论拉取与附件临时链接换取功能此前为同步实现：手动接口用 `run_in_threadpool` 包装同步服务、定时任务用同步 `SessionLocal` 会话。工单同步主链路（master_params 分支）已完成异步化改造，本次将这两个功能对齐到异步形态。

## 变更内容

### 1. 记录评论服务改为纯异步实现

`server/modules/ticket/service/sync/ticket_bitable_record_comment_service.py` 全量异步化（同步变体已清理，无并存双形态）：

- `iter_record_comments_async`：飞书记录评论列表拉取，使用 `TicketSyncNotifyService._request_feishu_json_async` + `_get_tenant_access_token_async`；保留 404/未上线接口容错（返回空列表不中断）。
- `resolve_creator_name_async`：评论创建者姓名解析，使用 `query_feishu_user_by_open_id_async`。
- `sync_record_comments_for_ticket_async`：单工单评论同步，评论写入走 `TicketCommentCoreService.upsert_synced_comment_async`，幂等键结构与原同步版完全一致。
- `_list_tickets_with_bitable_record_async`：带 bitableRecordId 工单扫描，`select` + `scalars().all()`。
- `run_record_comment_pull_services_async`：异步编排器（配置读取 → 开关判断 → 工单扫描 → 逐单同步 → 提交）。

纯函数助手（`build_comment_segment_key`/`parse_comment_time`/`parse_comment_content`）与 `_resolve_bitable_record_id` 无外部 IO，保持同步实现共用；原 5 个同步方法（`iter_record_comments`/`resolve_creator_name`/`sync_record_comments_for_ticket`/`run_record_comment_pull_services`/`_list_tickets_with_bitable_record`）确认全仓无外部调用方与测试引用后删除。

### 2. 手动接口改异步

`server/modules/ticket/controller/ticket_sync_controller.py` 的 `run_bitable_record_comment_pull`：`Session/get_db` → `AsyncSession/async_get_db`，直接 `await run_record_comment_pull_services_async`，移除 `run_in_threadpool` 包装。

### 3. 定时任务改异步

`server/module_task/scheduler_maintenance.py` 的 `pull_feishu_bitable_record_comments`：改为 `async def`，`with SessionLocal()` → `async with AsyncSessionLocal()`，await 异步编排器；docstring 按任务契约模板补齐参数表/示例/注意事项（契约测试 `test_job_doc_contracts.py` 校验通过）。

### 4. 附件临时链接换取异步化

`server/modules/ticket/service/attachment/ticket_attachment_url_service.py` 新增 `get_tmp_download_url_async`：与同步版共用进程内缓存（30 分钟 TTL）与返回结构兼容逻辑，飞书 HTTP 外发改用 `_request_feishu_json_async`。`ticket_crud_controller.py` 的 `get_ticket_attachment_url`（302 跳转接口）改为直接 await，移除 `run_in_threadpool`。

## 不改项说明

`ticket_sync_comment_service.py`（stepReason / l1Response 字段评论同步）不做异步化：其外部同步入口 `sync_external_ticket` 在 master_params 上本身是同步函数，由控制器 `run_in_threadpool` 包装调用，保持链路一致。

## 验证结果

- `ruff check` 全部改动文件通过；
- `tests/test_ticket_comment_and_attachment_sync.py` + `tests/test_job_doc_contracts.py` 共 27 用例通过；
- 导入冒烟 + 协程形态断言（手动接口/调度任务/5 个服务异步方法/2 个换链方法均为 coroutine function）通过；
- 清理后复验：5 个同步方法已删净（hasattr 断言），纯函数助手与异步主方法齐全，17 用例回归通过。

## 关联文档

- 用户说明：`web/public/docs/ticket/ticket-attachment-comments.md`
- 任务说明：`web/public/docs/job_tasks.md` 新增「多维表格记录评论拉取」小节
