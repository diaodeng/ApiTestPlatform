# 2026-09-30 阶段3c-4批6：飞书开放平台外发核心层与同步页查询接口异步化

## 变更范围

本批将工单同步域中飞书开放平台外发的**核心工具层**切为异步主方法，并让直接依赖该层的两个同步页查询接口改为 AsyncSession 直 await。这是通知发送链全面异步化的前置工程。

## 新增异步主方法

### 飞书外发核心层（TicketSyncNotifyService）

| 方法 | 说明 |
| --- | --- |
| `_request_feishu_json_async` | 飞书开放平台通用请求（httpx.AsyncClient），异常语义与同步版一致 |
| `_get_tenant_access_token_async` | 租户令牌获取，内存缓存与同步版共享 |
| `query_bitable_records_async` / `iter_bitable_records_async` | 多维表格记录查询，async 生成器逐页外发，保留分页令牌防环逻辑 |
| `query_bitable_fields_async` | 多维表格字段元数据查询 |
| `_hydrate_bitable_record_shared_urls_async` / `_batch_get_bitable_record_shared_urls_async` | 记录分享链接批量补齐 |

### 业务编排层

- `TicketBitablePullService.preview_bitable_pull_fields_services_async`：字段预览走 async 配置链与 async 飞书查询；
- `TicketBatchReclassificationService.get_uncategorized_ticket_statistics_services_async`：未归类统计（`select + func.count`，过滤条件与同步版逐行对齐）。

## 接口行为变化

| 接口 | 变化 |
| --- | --- |
| `POST /ticket/sync/automation/bitable-pull/fields-preview` | 从线程池桥接改为事件循环内直 await（含飞书外发），字段预览不再占用线程池 |
| `GET /ticket/sync/auto-category/stats` | 从线程池桥接改为直 await，两次 count 合并走 `func.count` |

请求与响应契约均不变。

## 保留同步的链路（阶段性决策）

- `remote_sync`（远端工单拉取）：唯一入口是定时任务（同步会话 + Celery 语境），且入库编排 `sync_external_ticket` 是含后处理/通知/群推的同步大编排，整链迁移超出单批边界；
- 通知发送链其余部分（文本/卡片消息、群推）、`sync/external` 外部推送入口：依赖上述大编排或含推送渠道同步外发，保持线程池兜底。

## 验证结果

- 全量 pytest 与基线失败集合逐项一致（24 failed / 6 errors 均为存量），测试零适配；
- ruff 598 条与改造前逐条一致，零新增；
- SQLite 端到端冒烟：auto-category stats 200 且统计口径正确；fields-preview 三条路径（缺凭证 → 友好报错、假凭证 → 真实外发后异常被捕获转译、批5 接口回归）全部符合预期；真实飞书 HTTP 外发已验证走 async 链（请求实际到达飞书服务器并返回 invalid param，链路贯通）；协程泄漏告警清零。

## 注意事项

- fields-preview 接口在未配置飞书凭证时会返回 500 与"飞书应用 appId/appSecret 未配置"文案，此为既有行为（配置校验前置报错），非本批引入。
- 下一步可将消息发送链（`_send_feishu_text_messages`、`send_feishu_card_messages`）切到 `_request_feishu_json_async`，从而让通知发送全链脱离线程池。
