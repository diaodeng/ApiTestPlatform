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

---

## 二期：任务历史回传 + 服务端探测自动回填（方案B，2026-12-03）

### A. 一期回传（任务历史显示实际分支/tag）

问题：方案A的解析结果只落在 Agent 本地 `request.snapshot.json`，任务表 `branch_name` 仍是映射原始值，任务历史看不到本次真正用了哪个分支/tag。

三段修复：
1. **Agent 回传**：成功响应顶层新增 `repoResolution` 键（仿 candidateRepoSummary 先例，空值不带键），两个响应构造点（缓存命中 + 真实执行）都回传，值取 mapping 的 resolved 审计键（截断口径：branch/note 200、type 20、source 40）——`ticket_ai_analysis_service._build_repo_resolution_payload`；
2. **服务端落库**：任务表新增三列 `resolved_branch_name/resolved_ref_type/resolved_ref_source`（迁移 SQL `server/sql/20261203_ticket_ai_resolved_ref.sql`）；提取四路兼容抽为共享方法 `_extract_repo_resolution`（主链路与恢复链路同口径），`_mark_task_status` 加三个可选参数（None 跳过，仿 token_count 模式）；**缓存命中不置空** repoResolution——解析事实属于本次任务执行（与 candidateRepoSummary 的"本次真实刷新"语义刻意区分）；审计响应载荷同样并入；
3. **前端展示**：任务详情"分支名称"改显 resolvedBranchName（tag 类型 warning 徽标 + 来源 info 徽标），原 branchName 作为"映射配置"补充，两者不一致时都显示。

⚠️ 踩坑重申：`AgentResponseWebUI` 不声明新字段 Pydantic 会静默丢弃（模型注释已警示）。

### B. 二期方案B（定时探测自动回填）

架构与职责切分：
- **Agent 只做"列引用"**：requestType=13（`RequestTypeEnum.git_ref_probe`），`services/git_ref_probe_service.py`，action 白名单当前仅 probe，复用 `branch_resolver.list_remote_refs`（60s 有界、禁交互、隐藏窗口），`asyncio.to_thread` 包裹防阻塞事件循环；
- **规则收敛在服务端**：`modules/ticket/util/ticket_ref_match_util.py` 纯函数（与 Agent 端 branch_resolver 同档位但独立实现——服务端不能 import client_new）；探测编排 `modules/ticket/service/ai/ticket_repo_ref_probe_service.py`；
- **定时任务**：`module_task.scheduler_maintenance.ticket_repo_ref_auto_probe`，参数 batchSize（默认20）/timeoutSeconds（默认60），docstring 契约齐全（test_job_doc_contracts 拦截漏改）。

回填语义（用户拍板：自动回写映射+版本、只补缺口）：
- 缺口集：映射（enabled + branch_name 空 + repo_url 非空，按 update_time 倒序）∪ 版本中心（confirmed + enabled + default_branch 空，按 first_detected_at 倒序）；版本经"该项目下任一启用映射"解析 repo_url（版本中心不存仓库地址）；
- 按 repo_url 合并去重逐仓探测，一次探测多处回填；
- 映射分支空 → 写匹配分支（tag 命中写 `tag:名`，与 Agent 端 tag: 前缀约定一致）；
- 版本 default_branch 空 → 只沉淀**分支**（tag 是快照不是分支，tag 命中跳过并记 tag_skipped）；
- 只补空不覆盖：人工已填值是防线一（DAO 缺口查询排除），防线二是查询口径单测；
- 探测失败/Agent 不在线/版本无匹配：该仓跳过计入 skipReasons，不失败不中断；
- 无可用 Agent 整轮跳过（结果 skipReasons 说明）。

跨进程通道：`send_message_cross_process`（Celery worker 直发必 5008 → 回落本机 HTTP 网关），响应归一兼容 dict/模型对象/非法结构三形态（同 backend_log_probe_service 教训）。

兼容性：老 Agent 无 requestType=13 → 返回"请求类型错误" → 该仓按失败跳过，其他仓不受影响；老服务端收 repoResolution 多余键被忽略。

### 二期测试

- server：`test_ticket_ai_resolved_ref_extraction.py`（提取四路兼容/非dict拒绝/None路径/tag落库）、`test_ticket_repo_ref_backfill.py`（匹配档位8用例 + 编排5用例 + DAO缺口口径）、`test_ticket_ai_task_status.py` 补 resolved 三字段断言；
- client_new：`test_ai_repo_branch_resolution.py` 补 repoResolution payload 3用例、`test_git_ref_probe_service.py` 新增4用例（action 白名单/repoUrl 必填/真实 bare 仓探测/失败结构）。
