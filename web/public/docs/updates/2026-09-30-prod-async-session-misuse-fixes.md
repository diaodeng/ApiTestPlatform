# 2026-09-30 prod 环境两处异步化遗留异常修复：定时任务会话误用与手动翻译会话穿透

## 问题背景

.env.prod 环境暴露两个异步化改造（阶段 0-6）遗留的会话误用异常：

### 异常一：凭证刷新定时任务 AttributeError: `__enter__`

`module_task.scheduler_maintenance.refresh_credentials`（任务 2000009）执行即失败：

```
File "module_task/scheduler_maintenance.py", line 435, in refresh_credentials
    with AsyncSessionLocal() as db:
AttributeError: __enter__
```

根因：`AsyncSession`（`async_sessionmaker` 产物）只支持 `async with` 进入，没有同步 `__enter__`。该任务在异步化改造时把会话工厂从 `SessionLocal` 换成了 `AsyncSessionLocal`，但仍用同步 `with` 持有，函数本身也保持同步 `def`，导致任务一触发就崩溃。

**排查发现同款破损写法共 4 处**（同一次改造引入，只是其余 3 个任务尚未到期触发，属于潜伏故障）：

- `scheduler_maintenance.py` `refresh_credentials`（本次报错点）
- `scheduler_maintenance.py` `cleanup_configuration_task_resources`
- `scheduler_maintenance.py` `recover_configuration_task_runs`
- `scheduler_configuration.py` `trigger_configuration_task_run`

### 异常二：工单手动翻译 AttributeError: 'AsyncSession' object has no attribute 'query'

`POST` 手动翻译工单描述接口报错，链路：`ticket_crud_controller.translate_ticket_description` → `TicketService.translate_ticket_description_services`（async，持有 `AsyncSession`）→ `TicketLightAiService.translate_ticket_description`（同步方法）→ `TicketSyncAiConfigService.load_section` → `db.query(SysConfig)` 崩溃。

根因：异步化改造把该服务方法的签名改成了 async 并注入 `AsyncSession`，但方法体内调用的整条轻量 AI 翻译链路（配置读取 `load_section`、Provider 查询、模型 HTTP 调用）仍是同步实现，内部大量使用 `db.query(...)`。同步 `Session` API 在 `AsyncSession` 上不存在，首次读取翻译配置即崩溃。此外同步链路的 `query_db.commit()`/`rollback()` 在 `AsyncSession` 上是返回未被 await 的 coroutine（静默不生效），即便配置读取侥幸通过，后续事务语义也是错的。

**影响面确认**：轻量 AI 服务的其余调用方（外部同步、延后后处理、批量重分类、状态变更分类）全部在同步域传同步会话，不受影响；唯一破损点就是手动翻译这一个入口。

## 修复内容

### 异常一：任务注册为协程，由执行器统一驱动

任务执行器 `_execute_job_function`（`module_task/celery_tasks.py:239`）本就兼容异步任务函数：返回值是 awaitable 时自动 `asyncio.run`。因此 4 处任务函数统一改为 `async def` + `async with AsyncSessionLocal()` + `await` 调用服务，异步会话的创建、使用、关闭落在同一事件循环内：

```python
@register_job("module_task.scheduler_maintenance.refresh_credentials")
async def refresh_credentials(*args, **kwargs):
    ...
    async with AsyncSessionLocal() as db:
        result = await CredentialRefreshService.refresh_due_credentials(db)
```

顺带清理 `scheduler_configuration.py` 中因此不再使用的 `import asyncio`。

### 异常二：对齐"独立同步会话 + 线程池"既有惯例

项目对"保存链路尚未异步化"的场景已有成熟模式（`create_ticket_with_independent_session` / `update_ticket_with_independent_session`：`run_in_threadpool` + `SessionLocal`）。手动翻译方法对齐该模式：

- 对外的 `translate_ticket_description_services` 保持 async 签名（控制器契约不变），整体委托 `run_in_threadpool`；
- 新增私有方法 `_translate_ticket_description_with_independent_session`：在独立同步会话中完成读取工单（`get_ticket_by_id_sync`）、调用同步轻量 AI 翻译、更新描述（`update_ticket_sync`）、写入事件、提交、刷新详情（`get_ticket_detail_services_sync`）的完整事务，异常时回滚；
- 副作用收益：翻译的模型 HTTP 调用（同步）从事件循环移到线程池，不再阻塞其他请求。

## 验证

- **异常一**：导入任务注册表确认 4 个任务键均已注册且 `asyncio.iscoroutinefunction` 为 True；用 stub 服务替换 `refresh_due_credentials` 后经真实 `_execute_job_function` 驱动跑通（协程被 `asyncio.run` 正确执行，异步会话内 `SELECT 1` 成功）。
- **异常二**：`ruff check` 通过（仅剩 1 个既有 E501，stash 验证与本次无关）；真实工单端到端走通手动翻译链路——真实 AI 调用成功、描述替换为含【AI翻译】标记文本、原文保留、`extra_data` 写入 `ai_translation`/`ai_translation_provider_code` 等字段并落库确认。
- **回归**：`tests/test_configuration_task_schedule.py` 6 passed；`test_ticket_sync_mapping_boundary.py -k config` 5 passed；`-k ai` 中 1 个失败用例经 stash 复跑确认为既有失败，与本次改动无关。

## 注意事项

- 4 个定时任务需要等下一次真实调度周期才能完整确认生产行为；修复已覆盖注册、执行器驱动、会话生命周期三段。
- 存量代码中 `AsyncSession` 上裸调用同步 `commit()/rollback()/flush()` 仍返回未 await 的 coroutine（静默无效），本次只修了报错链路；其余 async 方法内的裸 commit（工单服务约 20 处）依赖 `async_get_db` 依赖注入的兜底 commit 才未暴露问题，属异步化阶段6清理范围，建议后续统一排查。
