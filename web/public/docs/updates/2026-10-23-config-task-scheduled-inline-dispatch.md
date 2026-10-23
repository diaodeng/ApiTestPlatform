# 2026-10-23 配置任务定时执行卡"执行中"修复 + Agent 派发网关下沉

## 变更主题

修复门店配置任务（配置任务定时触发）在定时执行时永久卡在"执行中"的问题；同时把上一日的"Agent 跨进程派发 HTTP 网关桥"从凭证刷新服务下沉为公共工具，配置任务与凭证刷新两条链路共用。

## 问题现象与根因

- **现象**：定时触发的配置任务运行记录一直停在"执行中"，直到人工从运行记录页停止；手动触发的同任务全部正常。
- **根因（两层，都在 Celery worker 进程）**：
  1. **后台下发协程被腰斩**：`create_run_and_execute` 为 web 场景设计——请求返回后事件循环仍存活，`asyncio.create_task` 的后台下发协程能跑完。但 Celery worker 的执行模型是 `asyncio.run(临时循环)`，任务函数一返回就关循环并**取消所有未完成任务**——后台协程刚建完 RUNNING 记录就被取消，没有任何代码落终态（其异常处理只捕 `Exception`，取消异常穿透），运行记录永远卡 RUNNING，而 Celery 任务日志还显示"任务执行成功"。
  2. **WS 注册表进程隔离**：即使协程没被取消，`send_message` 直查的 Agent 连接注册表是 web 进程内存数据，Celery 进程里恒为空，必然报 not connected。

## 修复内容

1. **定时路径内联等待**：`create_run_and_execute` 新增 `inline_dispatch` 参数；定时触发（`trigger_scheduled_run`）传 `True`，在当前协程内联等待下发与终态落库后任务才返回（终态在 `asyncio.run` 关循环前落库）。web 手动触发保持后台模式，行为不变。
2. **派发网关下沉公共工具**：新增 `module_qtr/util/agent_send_gateway.py` 的 `send_message_cross_process`——进程内直发优先，报 5008（未连接）回落本机 HTTP 网关 `127.0.0.1:{app_port}/qtr/agent/send/{agent_code}` 由 web 进程代为转发。配置任务的下发/确认继续/停止运行三处、凭证刷新的 `_dispatch_to_agent` 全部改调本工具（消除昨日凭证刷新服务内的私有实现）。非 5008 响应（超时/执行失败）原样透传，不二次转发避免重复执行命令。
3. **部署注意**：定时任务锁 TTL 必须大于运行超时（默认 1800 秒），建议 ≥3600 秒（页面已有默认值满足）。

## 涉及文件

- 新增：`module_qtr/util/agent_send_gateway.py`、`tests/test_agent_send_gateway.py`（5 用例）
- 修改：`modules/configuration_task/service/task_run_service.py`（inline_dispatch + 下发通道）、`task_schedule_service.py`（定时传内联）、`modules/credential/service/credential_browser_refresh_service.py`（改调公共工具）
- 测试：`test_configuration_task_run_domain.py`、`test_configuration_task_schedule.py`、`test_credential_browser_refresh_service.py`（patch 点迁移）
- 文档：`web/public/docs/job_tasks.md`（执行模型与下发通道说明）、wiki 凭证保活 §4.1

## 验证

- 相关回归 68 用例全部通过（网关 5 + 凭证刷新 23 + 配置任务调度/运行域/回写 40）。
- ruff 对本次改动文件零新增错误（存量 103 处与本次无关）。
