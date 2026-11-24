# 2026-11-24 Agent AI 分析弹窗闪现修复与工作区清理

## 问题现象

AI 分析执行期间（任务派发、候选仓准备、重试时刻），桌面频繁闪现 git 相关黑色控制台窗口，一闪而过。实测工单 INC00002305787 的 11:02 / 11:10 两波弹窗与 Agent 日志中候选仓 git 操作时刻完全吻合。

## 根因

Agent 是 GUI 进程（QTRClientNew.exe），spawn 控制台程序（git）时会创建可见 conhost 窗口。主分析服务 `ticket_ai_analysis_service.py` 的 `_run_git_command` / `_run_worker_process` 均已带 `_build_hidden_subprocess_kwargs()`（`CREATE_NO_WINDOW + SW_HIDE`）隐藏窗口，但候选仓子服务 `candidate_repo_service.py` 的三处 git 调用（只读 `_git`、`git fetch`、`git archive` Popen）漏带该参数，导致闪窗。注意这不是凭据弹窗：候选仓 fetch 已通过 `GIT_TERMINAL_PROMPT=0`、`GIT_ASKPASS=echo`、`credential.interactive=false` 封死交互式凭证路径。

## 修复内容

- 新增 `client_new/utils/subprocess_util.py`，提供 `build_hidden_subprocess_kwargs()` 纯工具函数。
- `ticket_ai_analysis_service.py` 删除类内 `_build_hidden_subprocess_kwargs` 方法，全部调用点改用 utils 函数；同时补齐系统 7z 兜底解压 `_extract_by_system_7z` 的隐藏窗口参数（同一问题类别）。
- `ticket_ai_repos/candidate_repo_service.py` 三处 subprocess 调用（`_git`、fetch、archive）接入隐藏窗口参数。

## 附带清理（与代码无关，属本地工作区维护）

- 删除 `E:\xj\dmall\ticket_ai_analysis\repo_worktrees` 下 3 个优先级③ bare clone 遗留目录（历史兜底克隆，约 5.5G 空间大头），当前仓库解析优先级①（Agent 根目录）已稳定命中，不再依赖。
- 清除 `repo_worktrees\local` 下 106 个 pytest 临时 worktree 目录（历史测试运行污染，单个约 2KB）。
- prod 库 `ticket_ai_repo_mapping` 表 43 行 `local_repo_path`（均为旧盘符 `D:\xj\dmall\code\rta\*` 存量值）已置空：Agent 配置仓库根目录后优先级①命中即短路，映射路径仅作兜底，置空可避免根目录未命中时回退到旧 D 盘路径。

## AI 分析代码目录机制说明（防误解）

- 主仓库不按工单复制：按「源仓库完整路径 + 分支」派生固定 worktree（`workspace_root/repo_worktrees/local/<路径编码>/<分支>`），跨工单复用；根目录仓库本体只做分支校验与 worktree 派生，不被 checkout 污染。
- 候选仓按 ticket/task 隔离快照（`_candidate_code_repos/ticket_x/task_y/<hash>/code`），固定 commit，属设计内的任务级隔离。
- Worker（codex/claude）只接收任务工作区 + 派生 worktree + 候选隔离快照三类目录（`--add-dir`）；Agent 配置的仓库根目录有意不注入 Worker。

## 验证

- 相关测试 38 个全部通过（`test_ticket_ai_candidate_repos.py` / `test_ai_repo_root_resolution.py` / `test_p0_resolve_settings_threaded.py`）。
- prod 置空后复核剩余非空行数为 0。

## 注意事项

- 修复生效需重打包 Agent（QTRClientNew.exe），否则运行中的旧版仍会闪窗。
- 测试运行会在 `client_new/storage/ticket_ai_analysis/repo_worktrees/local` 下残留 pytest 临时 worktree（当前测试的兜底工作区指向 dev 源码根），属测试卫生问题，建议后续将测试工作区改指 `tmp_path`。
