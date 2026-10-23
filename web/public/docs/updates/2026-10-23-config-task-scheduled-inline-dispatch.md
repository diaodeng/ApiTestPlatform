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

## 同日追加修复：网关桥请求契约两处缺陷（浏览器凭证刷新实测暴露）

部署网关桥后浏览器凭证自动刷新从"Agent not connected"变为"响应数据类型【None】不支持"，命令已到达 Agent 但被弹回。prod 审计实锤两个叠加缺陷：

1. **网关 POST 请求体多包了一层**：网关工具把命令包成 `{"message": {...}, "timeoutSeconds": ...}` 发给 `/qtr/agent/send/{agent_code}`，但该端点的请求体本应就是命令消息本身（requestType 平铺顶层，与 WS 直发一致）——Agent 收不到顶层 requestType，返回的响应没有 request_type，服务端 send_message 解析报"数据类型【None】不支持"（耗时 321ms 秒回也是佐证）。修复=请求体平铺为命令消息、超时改走 query 参数 `timeout_seconds`（端点同步支持该可选参数，此前网关侧根本没把超时传到位）。
2. **凭证刷新命令 requestType 用了字符串 "webui"**：客户端与服务端都按整型 `3`（TstepTypeEnum.webui）匹配分支，字符串会让客户端弹"请求类型错误"。修复=改为整型 3（与配置任务 run_case 一致）。

修复后直发/回落两条通道的请求契约完全一致：请求体=命令消息，`requestType` 必须是整型枚举值。

## 同日第三批修复：响应契约缺陷（业务数据必须放 result 内）

请求契约修好后（10:20 起生效），刷新从"数据类型不支持"变为"Agent 未返回有效浏览器状态，未回写"。prod 复盘实锤：**Agent 实际执行成功了**（有头纯请求探活 200、cookie 合并完成），但客户端把 `storageState` 放在响应**顶层**返回，而服务端 `AgentResponseWebUI` 模型只声明了 `result/data` 等固定字段——pydantic 把未声明的顶层键静默丢弃，服务端拿到的业务载荷为空，判 invalid_state。

修复=客户端（client_new）把 `storageState/expectedRevision/probeDetail` 统一收进 `result` 字段返回（与 run_case 相同的既有契约，服务端 `_extract_response_payload` 本就支持从 result 合并）。**Agent 客户端需重新打包部署**，否则服务端仍判 invalid_state。

> 教训：Agent webui 响应的顶层只允许协议字段（requestType/success/status/message/result/data 等），业务数据一律放 result——顶层自定义键会被 pydantic 静默丢弃且无任何告警。
