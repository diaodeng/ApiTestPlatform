# AI 仓库分支智能匹配与 tag 支持（方案A）

- 日期：2026-12-03
- 状态：已实施，待部署（服务端重启 + Agent 重打包 + Web 重建 dist）
- 关联：`wiki/features/ticket-ai-diag-config-and-mcp.md`（候选仓体系）、版本中心设计

## 1. 背景与目标

仓库映射（`ticket_ai_repo_mapping`：项目+版本 → 仓库+分支）此前完全人工维护，每个版本都要手填分支；且两条拉代码链路只认分支（候选仓 fetch 显式 `--no-tags`，POS 主仓 worktree 强校验分支名），不支持 tag。

目标（用户拍板）：
1. **方案A（Agent 运行时智能解析）**：映射分支留空时按下发版本号自动匹配远端分支/tag，无匹配回退 master/main（既有行为）。
2. **tag 支持**：映射可显式 `tag:` 前缀指定 tag；自动匹配也能命中 tag。
3. 方案B（服务端定时探测自动生成映射）二期再做。

定案口径：
- 智能匹配**仅在分支留空时触发**，显式指定（含 tag:）完全按手填走，存量映射零变化；
- 自动匹配**分支优先、tag 兜底**；
- 显式 tag 用 **`tag:` 前缀约定**，映射表不加字段、无迁移 SQL。

## 2. 关键前置问题：versionKey 从未下发

实施前探查发现：服务端发给 Agent 的 mapping 由 ORM 直接 transform，**不含 versionKey**；Agent prompt 的"版本:"行（`_build_prompt`）一直读空，任务快照 `snapshot.versionKey`（`_build_task_context_snapshot` 读 `context.mapping.versionKey`）恒为 None（死字段）。方案A的第一步是修这个下发链路。

## 3. 实现结构

### 服务端（server/）

`modules/ticket/service/ai/ticket_ai_analysis_service.py`：
- `_build_context_payload`（同步）与 `_build_context_payload_async`：return 前把 mapping transform 为 dict 后注入 `versionKey`（`_get_version_key` / `_get_version_key_async` 按映射 version_id 查版本中心；查不到不注入，保持无键）。
- `_build_agent_request_payload`：顶层 mapping 同样注入（从 context.mapping.versionKey 取，同源）。
- 服务端 prompt 分支行：`branch_name` 为空时显示"按版本号 xxx 自动匹配"。

### Agent（client_new/）

- 新文件 `services/ticket_ai_repos/branch_resolver.py`（独立职责，纯函数与 git 只读命令分离）：
  - `parse_ref_spec`：空→智能解析 / `tag:`前缀→tag / 其余→branch；
  - `normalize_version_token`：去 v 前缀（后随数字才去）、lower；
  - `match_version_ref`：四级档位（分支末段精确 == → tag 归一 == → 分支末段包含 → tag 包含 → default），同级多命中取字典序最大；
  - `list_remote_refs`：`git ls-remote --heads --tags`（60s 超时、禁交互凭证、保留既有凭证管理器配置），peel 行（`^{}`）剔除；
  - `resolve_ref_for_version`：入口编排，**解析失败一律降级 default 不抛异常**。
- `services/ticket_ai_analysis_service.py` 主解析链路（`_resolve_ai_repo_runtime_settings_sync`）：
  - ref 解析前置，回写审计字段 `resolvedRefType` / `resolvedRefSource` / `resolvedRefNote`；
  - tag 路径走独立编排 `_resolve_tag_runtime_settings`（同样三级优先级：Agent根目录仓→映射localRepoPath→bare clone）：
    - worktree：`worktree add --detach <path> refs/tags/<name>`（tag 必然 detached HEAD）；
    - fetch 适配：本地仓 `fetch origin tag <name>`；bare 缓存 `fetch origin refs/tags/<n>:refs/tags/<n>`；
    - 目录隔离：tag worktree 路径段加 `tag_` 前缀（分支路径完全不变，存量 worktree 复用不受影响）；
    - 校验：`_ensure_repo_tag_matches`（HEAD commit == tag^{} commit）；不调用 `_get_repo_current_branch`（detached HEAD 会抛错）；
    - 返回值 `current_branch` 实际为 `tag:<名>`。
- prompt 仓库信息段：分支行显示 resolvedBranchName + 分支来源中文标签；
- `request.snapshot.json` 落盘补 `resolvedRefType/resolvedRefSource/resolvedRefNote`。

### 前端（web/）

`src/views/ticket/aiRepoMapping/index.vue`：分支字段改选填（required→max 200）、字段名改"分支/tag"、placeholder 说明三种填法、列表空值显示"按版本号自动匹配"。

## 4. 匹配算法细节

```
token = normalize(version_key)          # V2.1.3 → 2.1.3
1. 分支末段归一 == token               # release/2.1.3 ↔ 2.1.3
2. tag 归一 == token                   # v2.1.3 ↔ 2.1.3（去 v）
3. token ∈ 分支末段归一                 # release/2.1.3-rc1 ⊃ 2.1.3
4. token ∈ tag 归一
5. default（回退既有默认分支探测）
```
- 末段匹配：`release/2.1.3` 只看 `2.1.3`，前缀 `release/` 不参与；
- v 前缀剥离条件：v/V 后必须跟数字（`verify` 不受影响）；
- 同档多命中 sorted()[-1]（字典序最大≈最新）；
- 分支优先于 tag（活跃分支比发版快照更适合根因分析）。

## 5. 降级与失败语义

| 场景 | 行为 |
| --- | --- |
| ls-remote 超时/网络/凭证失败 | warning 日志 + 降级 default，任务继续 |
| versionKey 为空/格式异常 | 跳过匹配，直接 default |
| 远端无任何版本号引用 | default（与既有"分支留空回退默认分支"语义一致） |
| tag 不存在（显式写错） | fetch 失败抛错（显式指定失败应暴露，不静默） |

## 6. 兼容性

- 新服务端 + 旧 Agent：Agent 忽略 mapping 多余的 versionKey 键，行为同现状；
- 旧服务端 + 新 Agent：versionKey 缺失 → 匹配跳过 → default 分支，不失败；
- 存量显式分支映射：source=explicit，路径与校验逻辑逐行未动（回归测试自证）。

## 7. 审计与可观测

- `request.snapshot.json`：resolvedBranchName/ResolvedRefType/ResolvedRefSource/ResolvedRefNote；
- Agent 日志：智能选分支的命中结果与候选数量；
- prompt：AI 与排障人员都能看到实际 ref 及来源。

## 8. 测试

- server：`tests/test_ticket_ai_context_version_key_injection.py`（4 用例：同步/异步注入与无版本不注入）；
- client_new：`tests/test_ai_repo_branch_resolution.py`（18 用例：纯函数档位、ls-remote 解析、端到端分支/tag/回退/显式、显式分支回归）；
- 回归：`test_ai_repo_root_resolution.py`、`test_p0_resolve_settings_threaded.py`、`test_ticket_ai_candidate_repos.py` 全绿。

## 9. 边界与二期

- 候选仓（后端仓库，`candidate_repo_service.py`）本次未支持 tag 与智能匹配（defaultBranch 白名单无 versionKey），二期随方案B补；
- 方案B（服务端定时探测自动生成映射、版本中心 default_branch 利用）待拍板后另起设计。
