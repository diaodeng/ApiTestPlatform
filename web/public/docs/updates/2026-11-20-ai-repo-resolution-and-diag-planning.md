# 2026-11-20 工单 AI 仓库解析改造与跨系统诊断铺垫

## 变更主题

工单 AI 分析的仓库解析链路改造：Agent 新增"本地仓库根目录"推导、仓库地址协议归一、分支留空按远端默认分支派生、克隆失败指引化报错；服务端修复本地 Worker 路径兜底缺陷、映射保存时 repoUrl 自动归一 HTTP、`local_repo_path` 剔出请求指纹；诊断配置"代码仓库"资源卡新增机器可读字段（repoUrl/defaultBranch/purpose）与渲染增强；AI 分析 prompt 新增"诊断规划前置（先规划后执行）"约定，结果 schema 新增 `suspected_systems`/`diagnostic_plan`/`evidence_chain` 三个结构化字段。

## 背景

prod 工单 SCTASK000000653857 分析失败：映射未填 `localRepoPath` 时 Agent 走 bare clone 兜底，而映射 repoUrl 是 SSH 形式（`git@gitlab.dmall.com:...`），本机 SSH key 未在 GitLab 侧登记（Permission denied publickey），但本机 Windows 凭据管理器有该域的 HTTP 凭证且 9 个本地仓库 remote 全是 HTTP——SSH/HTTP 协议错位导致"有凭证却报无权限"。同时 Agent 配置的 `ticket_ai_local_repo_path` 是死字段（全库无消费方），UI 文案与实际行为不符误导配置人。

## 主要改动

### Agent 端（client_new）

- `ticket_ai_local_repo_path` 语义升级为**本地仓库根目录**：按 repoUrl 末段（如 `cpos-df`）在根目录下匹配同名仓库目录；兼容旧存量单仓库路径值（其 remote 末段与目标一致即命中）。
- 仓库解析优先级：映射 `localRepoPath` 显式覆盖 → Agent 根目录推导 → bare clone 兜底。
- 协议归一：`git@host:path` / `ssh://host/path` 自动转 HTTP 执行克隆（本机凭据管理器只存 HTTP 域凭证）。
- 分支保障：期望分支非空时分支不符走既有本地 worktree 派生（不动仓库本体当前分支）；分支留空（后端仓库场景）按远端默认分支（`origin/HEAD` → bare 仓库 `HEAD` → `master`/`main` 远端存在性）派生。
- bare clone 失败报错指引化：提示预先 clone 到仓库根目录 + 检查凭据管理器，不再裸抛 git 错误。
- Agent 配置页文案更正（旧文案"留空则回退到工单映射配置"与实际行为不符）。

### 服务端（server）

- 服务端本地 Worker 路径为空时不再静默兜底到服务端程序目录，改为明确报错（原兜底会把服务端代码目录当分析目录）。
- 映射保存时 repoUrl SSH 形式自动归一为 HTTP 落库。
- `local_repo_path` 从请求指纹 material 剔除：同仓库换路径/Agent 回写口径变化不再误判为新请求触发重跑。

### 诊断配置（code_repo 卡）

- content 校验模型新增可选字段 `repo_url`/`default_branch`/`purpose`（extra=allow 保持兼容）。
- prompt 渲染追加 `[仓库=...，默认分支=...]` 事实段，purpose 优先于 description 展示。

### 诊断规划前置（先规划后执行）

- prompt 第 11 条新增约定：先明确业务场景/候选排查范围/初始诊断计划再执行，防锚定效应；执行中证据指向新系统时修订计划并记录证据链。
- 结果 schema 新增三个数组字段（均为可选，额外字段清洗白名单自动放行）：
  - `suspected_systems`：候选系统 + 优先级 + 理由；
  - `diagnostic_plan`：初始诊断计划（步骤/目标/目标系统/所需证据）；
  - `evidence_chain`：证据链（来源系统/证据类型/结论/引用定位）。
- 结果归一化对三字段补空数组 + 字符串包装兜底。

## ⚠️ 部署欠账

1. **Agent（client_new）重打包**（批次一核心改动）；
2. **服务端重启**（批次二/三/四改动）；
3. Web dist：本轮未改前端页面（文档在 web/public/docs 随构建同步），如需让 docs 更新可见则重建 dist；
4. 配置操作（暂缓，等拍板）：Agent 配置页将 `ticket_ai_local_repo_path` 从单仓库路径改为仓库根目录（如 `E:\xj\dmall\code\rta`）；诊断配置页登记 9 个仓库 code_repo 卡（含 repoUrl/defaultBranch/purpose）并调整作用域。

## 验证记录

- 单测：`client_new/tests/test_ai_repo_root_resolution.py` 15 项 + 既有 `test_p0_resolve_settings_threaded.py` 4 项全过；服务端 job 契约 17 项、AI prompt/schema 相关 24 项回归全过。
- 真实环境实测（本机）：场景1 = SCTASK 同款映射（SSH repoUrl + 旧存量单仓库配置）→ 归一 HTTP → 根目录命中 → master worktree 派生成功且源仓库分支未被污染；场景2 = trade-df 分支留空 → bare clone（HTTP 凭证）→ 默认分支 master worktree 派生成功。
- ruff：改动文件全过（VO 文件 345 行 E501 为本轮之前已存在的未提交改动，未处理）。

## 关联文档

- 用户说明：[Agent 配置](../client/agent.md)、[工单 AI 分析](../ticket_ai_analysis.md)
- 设计讨论：跨系统诊断四层架构（资源注册/业务知识/诊断规划/诊断执行），本期落地"资源注册增强 + 诊断规划前置"，业务知识中心（业务场景/系统能力表）与独立规划 Agent 后置评估。
