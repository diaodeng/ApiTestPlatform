# 2026-09-29 异步化阶段4：unidata 整域 + 飞书推送收口

## 变更概述

后端异步化改造阶段4第一批：unidata 大数据查询域全链路异步化（httpx.Client → AsyncClient），utils 层飞书推送新增异步变体并在配置任务报告链路启用。

## 用户可见变化

- 大数据查询页面（/unidata）后端接口不再占用线程池执行：SQL 查询最长 600 秒的请求现在完全在事件循环上异步等待，高并发查询时不再消耗线程资源。
- 配置任务报告归档时的飞书推送改为异步发送，不再阻塞事件循环。
- 接口行为、错误提示、参数格式均无变化。

## 技术细节

- `unidata_gateway_service`：httpx.Client → AsyncClient；`build_source_client` 改 async，凭证投影直接 await 异步主方法（删除对 `resolve_http_headers_sync` 的依赖）；所有请求方法 async 化；`client.close()` → `await client.aclose()`。网络异常转译、分页保护、600s+30s 超时语义不变。
- `unidata_config_service`：ConfigDao 切异步版；懒初始化 commit/refresh await 化（E2E 发现的漏改，单测桩覆盖不到）。
- `unidata_query_service` / `unidata_engine_service`：编排方法全 async；引擎探测 TTL 缓存语义不变。
- `unidata_controller`：6 接口去 run_in_threadpool，async_get_db 直接 await。
- `utils/message_util.py`：FeiShuHandler 新增 `push_async`（AsyncClient）；同步 push 保留给未迁移域，阶段6删除。
- `configuration_task/report_service._notify_feishu`：改 await push_async。
- `utils/feishu.py`：确认为死代码（无调用方），列入阶段6清理清单，本次不动。

## 验证

- pytest 全量 25F/557P/17E 与基线逐项一致（diff 为空）；unidata 13 用例全绿（转 pytest-asyncio）。
- ruff 611 条与基线逐条一致（0 增量）。
- sqlite E2E：登录 → 建凭证/绑定 → 写数据源配置 → 6 个 unidata 接口全 200；engines/query 走完整链（config → 凭证投影 → AsyncClient → 网络失败友好转译）；协程泄漏 0。

## 遗留

ticket 域 httpx（log_pull/remote_sync/sync_notify/embedding/analysis）、ai_provider_protocol、hrm case_run_utils、metrics collect 均在同步域（线程池/Celery/专用线程），随各域迁移收口。
