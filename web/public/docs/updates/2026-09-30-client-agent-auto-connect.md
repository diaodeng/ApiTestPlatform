---
title: 客户端Agent启动自动连接与命令行开关
---

# 客户端 Agent 启动自动连接与命令行开关（2026-09-30）

## 变更概述

client_new 桌面客户端新增 Agent「启动时自动连接服务器」能力：配置开启后，客户端启动即自动对当前所选服务器发起 WebSocket 连接，无需有人在页面上点「连接服务器」。同时新增 `--agent-auto-connect on|off` 命令行参数，可在不打开界面的情况下直接改写该开关，面向无人值守远程机（只能通过远程终端执行命令、无 RDP）的覆盖更新与重启自愈场景。

## 变更内容

- **client_new/model/config.py**：`AgentConfigModel` 新增 `auto_connect: bool = False` 字段（默认关闭，保持原有手动连接行为；旧配置文件无该字段时按默认值加载，不影响启动）。
- **client_new/ui_web/api/agent_api.py**：`AgentApi` 新增 `try_auto_connect_on_startup()`——读取配置并逐项校验（配置读取失败 / 开关未开 / 未选服务器均只记日志跳过，绝不抛异常阻断窗口启动），条件满足时复用 `start()` 完整连接链路（MAC 解析与连接准备仍在后台线程）。
- **client_new/ui_web/app.py**：`run_app()` 在 Bridge 装配完成后、窗口创建前用后台线程调度自动连接（连接准备为后台线程，不阻塞窗口渲染；此阶段 event_bus 未绑定窗口，状态推送静默丢弃属预期，前端打开页面经 `get_state` 拉到实时状态）。
- **client_new/main.py**：新增 `--agent-auto-connect` 参数处理（`_handle_agent_auto_connect_arg`）——`on`/`off` 直接改写 `agent_config.json` 的开关后退出（exit 0），不带参数查看当前状态；仅读写配置、不加载 UI 与业务模块，执行结果写入 `logs/` 当天日志。
- **client_new/ui_web/static/js/pages/agent.js**：「连接设置」弹窗首行新增「启动时自动连接服务器」开关，随配置整体保存。
- **client_new/tests/test_agent_auto_connect.py**（新增）：7 个用例覆盖字段默认值、旧配置兼容、各跳过分支、正常发起、配置异常不阻断启动、远程配置同步合并保留本地开关。

## 设计要点

- **默认关闭**：不改变现有部署的行为，只有显式开启（页面开关或命令行）才生效。
- **远程配置同步兼容**：`RemoteConfigServer.sync_agent_config` 按字段合并远端配置，远端不下发 `auto_connect` 时保留本地值，同步不会意外打开/关闭自动连接。
- **远程运维完整链路**（文档已同步至用户说明）：`taskkill` 杀旧实例 → 覆盖程序文件（保留 `storage/` 与 `logs/`）→ `schtasks /create ... /it` 注册计划任务（GUI 程序不能在远程终端会话直接启动，须经计划任务投到已登录控制台会话）→ `schtasks /run` 启动 → 查日志确认自动连接。

## 影响

- 开启开关的客户端每次启动都会自动连接所选服务器，重启、覆盖更新后自动恢复连接，配合既有重试/永续重连参数实现无人值守自愈。
- 命令行参数执行后进程立即退出（exit 0），不会重复弹窗或与运行中实例冲突（不触发单实例互斥体逻辑）。
- 无服务端、数据库改动。

## 验证

- `uv run python -m pytest tests/test_agent_auto_connect.py`：7 passed。
- 真实冒烟：`--agent-auto-connect`（查看，初始无字段→off）/ `on`（写入 `true` 并记录所选服务器）/ `off`（写回 `false`）均正确落盘，日志输出符合预期；测试后已恢复原始配置文件。
- `uv run ruff check`：新增代码仅引入与周边一致的 BLE001 宽捕获告警（刻意设计：任何异常只记日志不阻断启动），无其他新增问题。
