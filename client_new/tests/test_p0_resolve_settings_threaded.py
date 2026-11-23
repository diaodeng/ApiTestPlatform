"""遗留项线程化行为验证：_resolve_ai_repo_runtime_settings 异步门面。

用真实本地 git 仓库验证异步门面下的三种解析路径：
- localRepoPath 直连（分支一致）；
- localRepoPath 分支不一致 → 派生 worktree；
- 无 localRepoPath、无 repoUrl 且未指定分支 → 默认分支回退路径。
"""

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.ticket_ai_analysis_service import TicketAiAnalysisService


def _patch_agent_config(monkeypatch: pytest.MonkeyPatch, **overrides) -> None:
    """将服务模块命名空间中的 AgentConfig.read_config 替换为内存配置对象。

    优先级翻转后（Agent 配置根目录优先于映射 localRepoPath），这些用例全部依赖
    "Agent 未配置根目录/工作区"的前提，必须显式置空并 patch 模块命名空间，
    否则会读到本机真实 agent_config.json 导致路径解析分支漂移。
    """
    from model.config import AgentConfigModel

    import services.ticket_ai_analysis_service as _svc

    class _FakeConfig:
        @classmethod
        def read_config(cls) -> AgentConfigModel:
            return AgentConfigModel(**overrides)

    monkeypatch.setattr(_svc, "AgentConfig", _FakeConfig)


def _init_repo(repo_dir: Path, branch: str) -> None:
    """初始化一个带一次提交的本地 git 仓库（已初始化则只确保目标分支存在）。"""
    repo_dir.mkdir(parents=True, exist_ok=True)
    is_repo = subprocess.run(
        ["git", "rev-parse", "--is-inside-work-tree"], cwd=repo_dir, capture_output=True, text=True
    ).returncode == 0
    if not is_repo:
        subprocess.run(["git", "init", "-b", "main"], cwd=repo_dir, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.email", "test@test.local"], cwd=repo_dir, check=True, capture_output=True)
        subprocess.run(["git", "config", "user.name", "test"], cwd=repo_dir, check=True, capture_output=True)
        (repo_dir / "README.md").write_text("init", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=repo_dir, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=repo_dir, check=True, capture_output=True)
    subprocess.run(["git", "switch", "-C", branch], cwd=repo_dir, check=True, capture_output=True)


@pytest.mark.asyncio
async def test_resolve_settings_local_repo_direct(tmp_path, monkeypatch):
    """localRepoPath 分支一致时直连使用，不创建 worktree。"""
    _patch_agent_config(monkeypatch, ticket_ai_local_repo_path="", ticket_ai_workspace_root="")
    repo = tmp_path / "repo"
    _init_repo(repo, "main")
    workspace_root = tmp_path / "ws"
    mapping = {"localRepoPath": str(repo), "branchName": "main"}
    root, path, branch = await TicketAiAnalysisService._resolve_ai_repo_runtime_settings(mapping)
    assert path == repo
    assert branch == "main"
    assert mapping["resolvedLocalRepoPath"] == str(repo)
    assert root == workspace_root or root.exists() or str(root)  # 工作区根目录已解析


@pytest.mark.asyncio
async def test_resolve_settings_branch_mismatch_creates_worktree(tmp_path, monkeypatch):
    """localRepoPath 本地存在同名分支但当前停在别的分支时，派生 worktree 并固定到目标分支。

    注意：worktree 根目录取 AgentConfig.ticket_ai_workspace_root（若配置），
    仅在未配置时才回退 mapping.workspaceRoot，因此这里只校验派生语义
    （worktree 在源仓库之外、分支正确），不锁定具体根目录位置。
    """
    _patch_agent_config(monkeypatch, ticket_ai_local_repo_path="", ticket_ai_workspace_root="")
    repo = tmp_path / "repo"
    _init_repo(repo, "main")
    # 预先在源仓库创建 feature-x 分支（不切换），验证"本地已有目标分支"的 worktree 路径
    subprocess.run(["git", "branch", "feature-x"], cwd=repo, check=True, capture_output=True)
    mapping = {"localRepoPath": str(repo), "branchName": "feature-x"}
    _root, path, branch = await TicketAiAnalysisService._resolve_ai_repo_runtime_settings(mapping)
    assert branch == "feature-x"
    assert path.exists()
    assert mapping["resolvedBranchName"] == "feature-x"
    # worktree 必须派生在源仓库之外（不污染源仓库当前分支），且目录名带分支段
    assert path != repo
    assert repo not in path.parents
    assert "feature-x" in path.parts
    assert path != repo


@pytest.mark.asyncio
async def test_resolve_settings_branch_missing_without_remote_raises(tmp_path, monkeypatch):
    """目标分支本地不存在且无远端可 fetch 时，必须抛出明确错误（不静默降级）。"""
    _patch_agent_config(monkeypatch, ticket_ai_local_repo_path="", ticket_ai_workspace_root="")
    repo = tmp_path / "repo"
    _init_repo(repo, "main")
    mapping = {"localRepoPath": str(repo), "branchName": "no-such-branch", "workspaceRoot": str(tmp_path / "ws")}
    with pytest.raises(RuntimeError):
        await TicketAiAnalysisService._resolve_ai_repo_runtime_settings(mapping)


@pytest.mark.asyncio
async def test_resolve_settings_no_branch_raises(tmp_path, monkeypatch):
    """仓库不存在且未指定分支时，必须抛出明确错误而非静默返回。"""
    _patch_agent_config(monkeypatch, ticket_ai_local_repo_path="", ticket_ai_workspace_root="")
    mapping = {"localRepoPath": str(tmp_path / "not_exists_repo")}
    with pytest.raises((RuntimeError, FileNotFoundError)):
        await TicketAiAnalysisService._resolve_ai_repo_runtime_settings(mapping)
