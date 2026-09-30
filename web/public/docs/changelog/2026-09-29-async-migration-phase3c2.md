# 2026-09-29 异步化阶段3c-2：credential 域全链路异步化

## 变更主题

统一凭证（credential）域完成异步化改造：DAO、8 个 service、15 个 controller
接口全部切到 async/await + AsyncSession，多步认证链与 HTTP 刷新从
`httpx.Client` 迁移到 `httpx.AsyncClient`，请求生命周期内不再有线程池
DB/HTTP 调用。

## 主要改动

### 服务端（server/）

- `modules/credential/dao/credential_dao.py`：全量异步化；`get_credential`
  /`get_binding` 保留 `*_sync` 同步变体（供未迁移域过渡，阶段6统一删除）；
- `modules/credential/service/*`：credential、binding、audit、lease、resolve、
  writeback、refresh、login_chain 8 个服务全 async；租约获取用
  `select(...).with_for_update()` 锁聚合根行；多步认证链 Cookie Jar 跨步骤
  延续语义保持不变；
- `modules/credential/controller/credential_controller.py`：15 个接口全部
  去除 `run_in_threadpool`，直接 await + `async_get_db`；
- 外部调用点适配：web_case（录制凭证/回写/runtime overrides 改 async 并
  await 化）、configuration_task（线程池段切同步变体 + 回写独立异步会话桥）、
  scheduler_maintenance（凭证定时刷新整段 `asyncio.run`）、ticket 日志拉取
  /远端同步、unidata 网关（切 `resolve_http_headers_sync`）；
- 配套修复（E2E 暴露的存量问题）：
  - `config/get_db.py` 显式注册孤儿模型 `job_do`（SysJob），否则 sqlite
    初始化数据导入报缺 sys_job 表；
  - `credential_do` 自增主键 `BigInteger().with_variant(Integer, "sqlite")`，
    修复 sqlite 环境下凭证创建主键无法自增（MySQL 不受影响）。

### 测试（server/tests/）

- credential login_chain / refresh 测试的同步 mock 全部改为 async 替身，
  调用包 `asyncio.run`；httpx 替身改为捕获 `AsyncClient.request` 的
  `_FakeAsyncClient`；
- 调度测试补建凭证映射表、mock 目标改 `get_agent_by_code_sync`；
- 日志拉取重试守卫测试 mock 目标改 `resolve_http_headers_sync`。

## 验证结果

- ruff：新增告警 0（总量 530，较改造前基线 554 净减 24）；
- pytest 全量：557P/25F/17E，与基线逐项一致（差异为本批修复的 2 个用例）；
- sqlite E2E：登录 → 凭证创建（自增主键生效）→ 详情/审计日志/租约 →
  更新（乐观锁）→ 版本冲突拒绝 → 绑定创建 → 逻辑删除，全链路 200，
  协程泄漏告警 0。

## 剩余风险

- `*_sync` 同步变体与双态 DAO 为过渡桥，阶段6统一清理；
- configuration_task 的 `_merge_stage_credential_seed` 内联了过渡版
  storageState 读取（`_read_playwright_storage_state_sync`），待该域异步化
  后删除。
