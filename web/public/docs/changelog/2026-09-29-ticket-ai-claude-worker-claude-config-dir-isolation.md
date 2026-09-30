# 2026-09-29 工单AI分析 Claude 执行器连接被拒修复（CLAUDE_CONFIG_DIR 隔离 + BASE_URL 归一化 + resume 适配）

## 问题现场

工单 INC00002037130（SG-7E）AI 分析当天连续 4 次失败，错误各不相同：

| 时间 | Worker | 错误 |
|---|---|---|
| 16:10、16:18 | codex | 403 用户额度不足（其余额为负，属费用问题，非本次修复范围） |
| 16:23、16:25 | codex | "该模型始终思考，不支持关闭思考；请使用 low、high 或 max"（glm 模型与 codex /v1/responses 参数不兼容，即"codex 不兼容 glm"的失败） |
| 16:25:53（最后一次） | claude | `API Error: Connection refused`，exit 1，`AI_WORKER_EXIT_NONZERO` |

最后一次为 Claude 执行器，即本次修复对象。

## 根因（三个叠加问题）

1. **用户级 settings.json 劫持 API 地址**：`~/.claude/settings.json`（ZCode 桌面端托管，`ANTHROPIC_AUTH_TOKEN=PROXY_MANAGED`）的 `env` 块强制 `ANTHROPIC_BASE_URL=http://127.0.0.1:15721`。Claude Code 对 settings.json env 的取值优先级**高于**任务工作区 `.env` 和进程环境变量，Worker 实际去连本机 15721 端口；该端口仅 ZCode 自身会话期间监听，独立运行的 Worker 必然 Connection refused，重试 5 次约 173 秒后退出。
2. **BASE_URL 带了 /v1 后缀**：Claude Code 会在 BASE_URL 后自行追加 `/v1/messages`。服务端下发的是 OpenAI 风格带 `/v1` 的地址，拼出 `/v1/v1/messages` 返回 404，且 Claude Code 把一切 404 报成"模型不存在"（`There's an issue with the selected model`），极具误导性。实测（隔离 settings.json 后立即暴露）+ Claude debug 日志（`url: ".../v1/v1/messages"`）确认。
3. **resume 链路三处失效**：`-p` 模式下 `--resume` 必须显式带会话 ID（无参直接报错）；会话历史实际存放在 `CLAUDE_CONFIG_DIR/projects/<cwd-slug>/` 下，而原代码复制的是工作区内从不存在的 `.claude/` 目录；换工作区后 slug 目录名不匹配，需重命名。

## 修复内容（client_new/services/ticket_ai_analysis_service.py）

1. **`_prepare_ai_home`（claude 分支）**：创建任务级 `.claude_home/` 目录并返回（原返回 None），与 codex 的 `.codex_home/` 对齐。
2. **`_load_worker_env`（claude 分支）**：注入 `CLAUDE_CONFIG_DIR` 指向 `.claude_home/`，整体隔离用户级 settings.json；对 `ANTHROPIC_BASE_URL` 做归一化，去掉尾部 `/v1`（进程环境路径）。
3. **`_prepare_claude_env`**：写入 `.env` 的 BASE_URL 同样归一化（.env 路径）。
4. **`_copy_session_for_resume`（claude 分支重写）**：复制 `.claude_home/`（原复制不存在的 `.claude/`）；把 `projects/<旧工作区slug>` 重命名为当前工作区 slug；用新辅助方法 `_claude_project_slug`（正则与 Claude Code 实测行为一致）与 `_find_latest_claude_session_id`（取最近修改的会话文件）返回显式 `["--resume", "<session-id>"]`。
5. **顺带修正存量 bug**：codex resume 复制源目录名由 `.ai_home` 改为实际创建的 `.codex_home`（原代码永远找不到源目录）。

## 验证

- **复现**：原样复刻 worker 调用（同 .env、同模型）→ 稳定复现 Connection refused；即使进程 env 显式指定正确地址仍失败 → 实锤 settings.json 覆盖。
- **隔离生效**：设 `CLAUDE_CONFIG_DIR` 后错误从 Connection refused 变为到达 ai-router 的业务响应（模型权限/404）。
- **BASE_URL 归一化**：带 `/v1` → 404 伪装成模型不存在；去掉 `/v1` → 同模型正常返回。
- **端到端 resume**：工作区 A 建会话（记住暗号）→ 复制 `.claude_home` + slug 重命名 + 显式 `--resume <SID>` 在工作区 B 执行 → 会话延续并正确回答暗号。
- **slug 正则自验**：与实测生成的目录名逐字符一致。
- **ruff**：文件现存 17 个错误全部为存量（行号均不在本次改动区段 709-830/1751-1900 内），新增代码无行宽超限；AST 语法检查通过。

## 遗留事项

- 该 key 对 `glm-5.3-flash-zp` 无访问权限（router 返回 `model_access_denied`，归一化为 glm-5.3-flash）——需要管理员在 ai-router 授权，或改用其他模型。这不是客户端问题。
- 用户 38761 额度为负：codex 链路恢复需充值。
- glm 与 codex 的思考模式参数不兼容属服务端/工具适配问题，未在本次范围内。
