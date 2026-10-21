# 2026-09-29 异步化阶段3c-3：configuration_task 域全链路异步化

## 变更主题

配置任务域（本项目最大单一业务域）完成异步化改造：5 个 DAO、15 个 service、
3 个 controller 共约 6700 行代码全部切到 async/await + AsyncSession；
43 处 `run_in_threadpool` 清零；Agent 事件分发链与 3 个定时任务同步适配。

## 主要改动

### 数据访问层（server/modules/configuration_task/dao/）

- 5 个 DAO 全量 select 风格：`db.query(...)` → `select()/update()/delete()` 语句化；
- `update_run_stage` 等 update 返回 rowcount 判定命中。

### 服务层（server/modules/configuration_task/service/）

- 15 个 service 全 async，核心的 task_run_service（运行编排/事件处理/凭证回写）
  从"线程池同步段 + 事件循环异步段"的混合模型简化为全 async；
- 阶段3c-2 留下的 3 处过渡桥全部删除还原为直接 await；
- `execute_run_sync` 删除，定时任务统一 `asyncio.run(create_run_and_execute)` 驱动；
- report 服务改独立 AsyncSessionLocal 会话（后台归档动作与请求事务解耦）。

### 控制器与外部链路

- task/resource/agent_upload_file 3 个 controller 43 处 threadpool 全部转直接 await；
- `agent_controller._dispatch_agent_event` 改 async：配置任务域事件走独立异步会话，
  Web 用例/桌面录制等未迁移域保持同步会话，互不干扰；
- scheduler_configuration / scheduler_maintenance 3 个定时任务改异步会话驱动。

### 配套修复

- `_result_response` 对 ScheduledRunResult（无 result 字段）容错——存量 bug，
  HEAD 同样会 500，E2E 暴露后修复。

### 测试（server/tests/）

- 7 个测试文件 69 个用例全部转 pytest-asyncio：aiosqlite 异步 fixture、
  数据准备 helper async 化、`_A` 异步查询链包装、mock 全部 async 替身。

## 验证结果

- ruff：源码 0 增量（总量 535 vs 基线 530，+5 为 credential 测试存量 E501）；
- pytest 全量：25F/557P/17E 与基线逐项一致；
- sqlite E2E：Agent 登记 → 任务创建 → 版本草稿 → 发布 → 运行执行（离线 Agent
  正确落 FAILED 终态）→ 阶段快照 → 定时配置 → 版本复制 → 凭证映射 → 报告生成
  （Word 落盘+产物登记）→ 产物列表，全链路 200，协程泄漏 0。

## 剩余风险

- 阶段化凭证 seed 的域名白名单校验逻辑内联在 `_merge_stage_credential_seed` 的
  await 直调中，与 web_case 的 runtime overrides 逻辑相似，阶段6 可考虑下沉共享；
- 飞书通知仍为同步 HTTP 推送（async 方法内直调），阶段4 httpx 收口时统一处理。
