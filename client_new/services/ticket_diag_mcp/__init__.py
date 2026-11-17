"""工单 AI 诊断 MCP Server（Codex stdio 子进程）。

由 Codex CLI 按 config.toml 中 ``[mcp_servers.ticket_diag]`` 配置拉起的
stdio 子进程，为 AI 分析 Worker 提供自助取证工具。安全模型：

- 所有回调请求携带 ``DIAG_TASK_TOKEN`` 环境变量中的任务 token（绑定 taskId、
  2 小时有效），由服务端 ``/ticket/ai-diagnosis/mcp/*`` 接口校验；
- 服务端地址从 ``DIAG_SERVER_BASE_URL`` 环境变量读取（客户端按 WS 连接地址
  推导后写入子进程环境）；
- 所有日志走 stderr（stdout 是 MCP 的 JSON-RPC 通道，禁止污染）。
"""
