# 2026-09-29 异步化阶段3c-4批1：ticket issue/version/release 核心子域异步化

## 变更内容

本次将工单（ticket）域的核心 CRUD 子域整体迁移到异步栈，对应提交 `a9ef4795`。

### 涉及范围

| 层 | 文件 | 说明 |
|---|---|---|
| DAO | `ticket_issue_dao.py`（17 方法）、`ticket_version_dao.py`（8 方法） | 全 async，另附 `_sync` 变体供未迁移域过渡 |
| DAO | `ticket_dao.py` | 仅 `get_ticket_by_no`/`list_tickets_by_nos`/`add_event` 3 方法 async + `_sync` 变体 |
| Service | `ticket_issue_service`（19 方法）、`ticket_relation_service`、`ticket_version_service`、`ticket_release_service` | 全 async |
| Controller | issue 15 接口、version 6 接口、release 2 接口 | 去 `run_in_threadpool`，`async_get_db` 直接 await |

### 对使用者的可见影响

- **接口行为不变**：issue/version/release 的全部接口路径、参数、响应结构保持一致；
  异步化只改变服务端执行模型，前端无需任何调整。
- **响应性能**：这些接口不再占用线程池等待数据库，高并发下吞吐提升、尾延迟下降。
- **大数据量 ID**：versionId/issueId 等 BIGINT 主键继续以字符串回传（前端不要用 `Number()` 转换）。

## 验证结果

- pytest 全量 24 失败（迁移前基线 25 失败，唯一差异是顺带修复的存量坏用例），零新增失败；
- ruff 606 条（基线 611 条，全部为减项），零新增；
- sqlite 端到端 16 项：issue 列表/详情/创建/更新、version 列表/选项/创建/更新、
  release 登记/历史/批量维护/统计全部 200，协程泄漏 0。

## 注意事项

- 未迁移的 15 个同步 service 对批1三个 DAO 方法的调用已统一切到 `_sync` 变体；
  后续批次迁移对应域时再改回 async 主方法。
- `_sync` 变体为过渡产物，阶段6 全局清理时删除。
