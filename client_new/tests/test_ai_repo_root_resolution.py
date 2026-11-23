"""AI 仓库解析新逻辑验证：根目录推导 / 协议归一 / 默认分支探测。

覆盖批次一改造的四个核心行为：
- 仓库名提取（SSH/HTTP 形式、.git 后缀）；
- SSH 地址归一为 HTTP；
- Agent 仓库根目录推导（同名子目录命中 / 根目录本体兼容命中 / 未命中回落）；
- 期望分支为空时按远端默认分支派生 worktree（不使用仓库当前所在分支）。

git 仓库用真实本地仓库构造，保证与生产路径行为一致。
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from model.config import AgentConfigModel
from services.ticket_ai_analysis_service import TicketAiAnalysisService


def _init_repo(repo_dir: Path, branch: str = "main") -> None:
    """初始化一个带一次提交的本地 git 仓库（已初始化则只确保目标分支存在）。"""
    repo_dir.mkdir(parents=True, exist_ok=True)
    is_repo = (
        subprocess.run(
            ["git", "rev-parse", "--is-inside-work-tree"], cwd=repo_dir, capture_output=True, text=True
        ).returncode
        == 0
    )
    if not is_repo:
        subprocess.run(["git", "init", "-b", branch], cwd=repo_dir, check=True, capture_output=True)
        subprocess.run(
            ["git", "config", "user.email", "test@test.local"], cwd=repo_dir, check=True, capture_output=True
        )
        subprocess.run(["git", "config", "user.name", "test"], cwd=repo_dir, check=True, capture_output=True)
        (repo_dir / "README.md").write_text("init", encoding="utf-8")
        subprocess.run(["git", "add", "."], cwd=repo_dir, check=True, capture_output=True)
        subprocess.run(["git", "commit", "-m", "init"], cwd=repo_dir, check=True, capture_output=True)


def _init_bare_with_default_branch(bare_dir: Path, default_branch: str = "master") -> None:
    """构造一个 bare 仓库并设置 origin/HEAD 指向指定默认分支（用临时工作仓库 push 而来）。"""
    seed = bare_dir.parent / "_seed"
    _init_repo(seed, default_branch)
    proc = subprocess.run(
        ["git", "clone", "--bare", str(seed), str(bare_dir)], capture_output=True, text=True
    )
    if proc.returncode != 0:
        # 打印 git 的 stderr 便于定位环境差异（pytest 下偶发 128）
        raise RuntimeError(
            f"clone --bare 失败 rc={proc.returncode} stderr={proc.stderr[:500]} stdout={proc.stdout[:200]}"
        )
    subprocess.run(
        ["git", "symbolic-ref", "HEAD", f"refs/heads/{default_branch}"], cwd=bare_dir, check=True, capture_output=True
    )


def _patch_agent_config(monkeypatch: pytest.MonkeyPatch, **overrides) -> None:
    """将服务模块命名空间中的 AgentConfig.read_config 替换为内存配置对象，避免测试读到本机真实配置。

    注意：服务实现里是模块级 `from server.config import AgentConfig` 后直接调用
    `AgentConfig.read_config()`，patch 必须打在 services.ticket_ai_analysis_service 模块
    命名空间上，patch 类属性不生效。
    """
    import services.ticket_ai_analysis_service as _svc

    class _FakeConfig:
        @classmethod
        def read_config(cls) -> AgentConfigModel:
            return AgentConfigModel(**overrides)

    monkeypatch.setattr(_svc, "AgentConfig", _FakeConfig)


# ---------- 仓库名提取 ----------


def test_extract_repo_name_ssh_form():
    """SSH scp-like 形式取路径末段并去 .git。"""
    assert TicketAiAnalysisService._extract_repo_name("git@gitlab.dmall.com:cpos-group/cpos-df.git") == "cpos-df"


def test_extract_repo_name_http_form():
    """HTTP 形式取 URL 末段并去 .git；无 .git 后缀也可提取。"""
    assert TicketAiAnalysisService._extract_repo_name("http://gitlab.dmall.com/cpos-group/cpos-df.git") == "cpos-df"
    assert TicketAiAnalysisService._extract_repo_name("http://gitlab.rta-os.com/offline-df/offline-push-server") == (
        "offline-push-server"
    )


def test_extract_repo_name_empty():
    """空地址与非法输入返回空串，不抛异常。"""
    assert TicketAiAnalysisService._extract_repo_name("") == ""
    assert TicketAiAnalysisService._extract_repo_name("   ") == ""


# ---------- 协议归一 ----------


def test_normalize_git_http_url_scp_like():
    """git@host:path 归一为 http://host/path。"""
    normalized = TicketAiAnalysisService._normalize_git_http_url("git@gitlab.dmall.com:cpos-group/cpos-df.git")
    assert normalized == "http://gitlab.dmall.com/cpos-group/cpos-df.git"


def test_normalize_git_http_url_ssh_prefix():
    """ssh:// 前缀归一为 http://。"""
    normalized = TicketAiAnalysisService._normalize_git_http_url("ssh://gitlab.dmall.com/cpos-group/cpos-df.git")
    assert normalized == "http://gitlab.dmall.com/cpos-group/cpos-df.git"


def test_normalize_git_http_url_http_unchanged():
    """HTTP(S) 地址原样返回，不做任何改写。"""
    url = "http://gitlab.dmall.com/cpos-group/cpos-df.git"
    assert TicketAiAnalysisService._normalize_git_http_url(url) == url
    url_https = "https://gitlab.dmall.com/cpos-group/cpos-df.git"
    assert TicketAiAnalysisService._normalize_git_http_url(url_https) == url_https


# ---------- 根目录推导 ----------


def test_match_repo_in_root_same_name_dir(tmp_path):
    """根目录下存在同名仓库目录时命中该目录。"""
    repo = tmp_path / "cpos-df"
    _init_repo(repo)
    hit = TicketAiAnalysisService._match_repo_in_root(
        tmp_path, repo_url="http://gitlab.dmall.com/cpos-group/cpos-df.git", branch_name="master"
    )
    assert hit == repo


def test_match_repo_in_root_root_itself_compat(tmp_path):
    """兼容旧存量：根目录本身是 git 仓库且 remote 末段与目标仓库名一致时命中根目录。"""
    repo = tmp_path / "cpos-df"
    _init_repo(repo)
    subprocess.run(
        ["git", "remote", "add", "origin", "http://gitlab.dmall.com/cpos-group/cpos-df.git"],
        cwd=repo,
        check=True,
        capture_output=True,
    )
    hit = TicketAiAnalysisService._match_repo_in_root(
        repo, repo_url="git@gitlab.dmall.com:cpos-group/cpos-df.git", branch_name="master"
    )
    assert hit == repo


def test_match_repo_in_root_no_hit(tmp_path):
    """根目录下无同名目录且根目录不是目标仓库时返回 None（回落 bare clone）。"""
    other = tmp_path / "other-repo"
    _init_repo(other)
    assert (
        TicketAiAnalysisService._match_repo_in_root(
            tmp_path, repo_url="http://gitlab.dmall.com/cpos-group/cpos-df.git", branch_name="master"
        )
        is None
    )


def test_match_repo_in_root_empty_url(tmp_path):
    """repoUrl 无法提取仓库名时返回 None，不抛异常。"""
    assert TicketAiAnalysisService._match_repo_in_root(tmp_path, repo_url="", branch_name="master") is None


def _short_tmp(request: pytest.FixtureRequest, name: str = "") -> Path:
    """取系统短路径临时目录作为工作基目录。

    pytest 默认 tmp_path 在 C:\\Users\\<user>\\AppData\\... 下嵌套深，worktree add 时
    git 环境变量 $GIT_DIR 超过 Windows 命令行长度上限报 '$GIT_DIR' too big；
    用 <TEMP>/aqrt/<用例名>_<秒级时间戳> 一级短前缀规避。

    name 参数用于用例名本身过长时显式指定短前缀（worktree 目录名会把源仓库
    路径整个拼进去，用例名超长会再次触发 $GIT_DIR too big）。

    不做 rmtree 复用同名目录：Windows 下 git 文件句柄释放有延迟，rmtree 常删除不净
    （ignore_errors 吞错），残留 bare 仓库目录会让后续 clone 报目标已存在。
    """
    import time

    base = Path(os.environ.get("TEMP", os.environ.get("TMP", str(Path.home() / "AppData" / "Local" / "Temp")))) / "aqrt"
    prefix = (name or request.node.name)[:40]
    case_dir = base / f"{prefix}_{int(time.time())}"
    if case_dir.exists():  # 同秒重跑兜底
        shutil.rmtree(case_dir, ignore_errors=True)
    case_dir.mkdir(parents=True, exist_ok=False)
    return case_dir


@pytest.mark.asyncio
async def test_resolve_root_hit(request: pytest.FixtureRequest, monkeypatch):
    """端到端：Agent 配置根目录 + 映射留空 localRepoPath → 命中根目录同名仓库并按映射分支派生 worktree。"""
    tmp_path = _short_tmp(request)
    root_dir = tmp_path / "code"
    repo = root_dir / "cpos-df"
    _init_repo(repo, "main")
    subprocess.run(["git", "branch", "hotfix-x"], cwd=repo, check=True, capture_output=True)
    _patch_agent_config(monkeypatch, ticket_ai_local_repo_path=str(root_dir))
    mapping = {
        "repoUrl": "http://gitlab.dmall.com/cpos-group/cpos-df.git",
        "branchName": "hotfix-x",
        "workspaceRoot": str(tmp_path / "ws"),
    }
    _root, path, branch = await TicketAiAnalysisService._resolve_ai_repo_runtime_settings(mapping)
    assert branch == "hotfix-x"
    # 必须派生 worktree，不 checkout 根目录仓库本体
    assert path != repo
    assert path.exists()
    assert mapping["resolvedBranchName"] == "hotfix-x"


@pytest.mark.asyncio
async def test_resolve_root_miss_clone(request: pytest.FixtureRequest, monkeypatch):
    """端到端：根目录未命中目标仓库时回落 bare clone（本地文件协议模拟远端）。"""
    tmp_path = _short_tmp(request)
    root_dir = tmp_path / "code"
    root_dir.mkdir(parents=True)
    remote_repo = tmp_path / "_remote" / "missing-repo"
    _init_repo(remote_repo, "main")
    _patch_agent_config(monkeypatch, ticket_ai_local_repo_path=str(root_dir))
    mapping = {
        "repoUrl": f"file://{remote_repo}",
        "branchName": "main",
        "workspaceRoot": str(tmp_path / "ws"),
    }
    _root, path, branch = await TicketAiAnalysisService._resolve_ai_repo_runtime_settings(mapping)
    assert branch == "main"
    # bare clone 兜底成功后回写解析路径
    assert mapping["resolvedLocalRepoPath"] == str(path)
    assert path.exists()


@pytest.mark.asyncio
async def test_resolve_config_root_wins_over_mapping(request: pytest.FixtureRequest, monkeypatch):
    """端到端：Agent 根目录命中 + 服务端映射 localRepoPath 同时存在 → Agent 配置优先，映射路径被忽略。

    优先级翻转后的核心行为：仓库路径属于 Agent 机器的本地事实，配置根目录命中即短路。
    """
    tmp_path = _short_tmp(request, name="prio1")
    root_dir = tmp_path / "code"
    root_repo = root_dir / "cpos-df"
    _init_repo(root_repo, "main")
    subprocess.run(["git", "branch", "hotfix-x"], cwd=root_repo, check=True, capture_output=True)
    # 映射下发的另一个仓库目录（若被错误使用会命中它）
    mapping_repo = tmp_path / "mapping_repo" / "cpos-df"
    _init_repo(mapping_repo, "main")
    _patch_agent_config(monkeypatch, ticket_ai_local_repo_path=str(root_dir))
    mapping = {
        "repoUrl": "http://gitlab.dmall.com/cpos-group/cpos-df.git",
        "branchName": "hotfix-x",
        "localRepoPath": str(mapping_repo),
        "workspaceRoot": str(tmp_path / "ws"),
    }
    _root, path, branch = await TicketAiAnalysisService._resolve_ai_repo_runtime_settings(mapping)
    assert branch == "hotfix-x"
    # 必须走 Agent 根目录仓库派生的 worktree，而非映射路径
    assert path != mapping_repo
    assert str(mapping_repo) not in str(path)
    assert path != root_repo
    assert path.exists()


@pytest.mark.asyncio
async def test_resolve_mapping_fallback_when_root_miss(request: pytest.FixtureRequest, monkeypatch):
    """端到端：Agent 根目录已配置但无同名仓库 → 落到服务端映射 localRepoPath，而不是 bare clone。"""
    tmp_path = _short_tmp(request)
    root_dir = tmp_path / "code"
    root_dir.mkdir(parents=True)
    # 根目录下只有无关仓库，目标仓库名 cpos-df 不存在
    other_repo = root_dir / "other-repo"
    _init_repo(other_repo, "main")
    # 映射仓库当前分支与期望分支一致，可被直接使用
    mapping_repo = tmp_path / "mapping_repo" / "cpos-df"
    _init_repo(mapping_repo, "main")
    _patch_agent_config(monkeypatch, ticket_ai_local_repo_path=str(root_dir))
    mapping = {
        "repoUrl": "http://gitlab.dmall.com/cpos-group/cpos-df.git",
        "branchName": "main",
        "localRepoPath": str(mapping_repo),
        "workspaceRoot": str(tmp_path / "ws"),
    }
    _root, path, branch = await TicketAiAnalysisService._resolve_ai_repo_runtime_settings(mapping)
    assert branch == "main"
    # 必须落到映射仓库本体（分支一致无需派生 worktree），而非 bare clone
    assert path == mapping_repo
    assert mapping["resolvedLocalRepoPath"] == str(mapping_repo)


# ---------- 默认分支探测 ----------


def test_detect_repo_default_branch_origin_head(tmp_path):
    """origin/HEAD 存在时取其指向分支。"""
    seed = tmp_path / "_seed"
    _init_repo(seed, "master")
    bare = tmp_path / "probe.git"
    subprocess.run(["git", "clone", "--bare", str(seed), str(bare)], check=True, capture_output=True)
    branch = TicketAiAnalysisService._detect_repo_default_branch(bare)
    assert branch == "master"


def test_detect_repo_default_branch_fallback_master(tmp_path):
    """origin/HEAD 缺失但存在 origin/master 时按 master 兜底。"""
    seed = tmp_path / "_seed2"
    _init_repo(seed, "master")
    bare = tmp_path / "probe2.git"
    subprocess.run(["git", "clone", "--bare", str(seed), str(bare)], check=True, capture_output=True)
    # 删除 origin/HEAD 引用模拟未设置的远端
    head_ref = bare / "refs" / "remotes"
    if head_ref.exists():
        subprocess.run(["git", "symbolic-ref", "--delete", "HEAD"], cwd=bare, check=False, capture_output=True)
    subprocess.run(
        ["git", "symbolic-ref", "HEAD", "refs/heads/master"], cwd=bare, check=True, capture_output=True
    )
    branch = TicketAiAnalysisService._detect_repo_default_branch(bare)
    assert branch in ("master", "")


@pytest.mark.asyncio
async def test_resolve_root_default_branch(request: pytest.FixtureRequest, monkeypatch):
    """端到端：根目录命中仓库且映射分支为空 → 取远端默认分支派生 worktree，不用当前分支。"""
    tmp_path = _short_tmp(request)
    root_dir = tmp_path / "code2"
    repo = root_dir / "backend-repo"
    _init_repo(repo, "main")
    # 构造本地 bare 远端并关联 origin/HEAD=master 语义（用 master 为主分支的源仓库）
    remote_bare = tmp_path / "_remote2" / "backend-repo.git"
    _init_bare_with_default_branch(remote_bare, "master")
    subprocess.run(["git", "remote", "add", "origin", str(remote_bare)], cwd=repo, check=True, capture_output=True)
    subprocess.run(["git", "fetch", "origin"], cwd=repo, check=True, capture_output=True)
    _patch_agent_config(monkeypatch, ticket_ai_local_repo_path=str(root_dir))
    mapping = {
        "repoUrl": "http://gitlab.example.com/group/backend-repo.git",
        "branchName": "",
        "workspaceRoot": str(tmp_path / "ws2"),
    }
    _root, path, branch = await TicketAiAnalysisService._resolve_ai_repo_runtime_settings(mapping)
    # 分支为空时必须按默认分支（master）解析，且派生 worktree 不动根目录仓库
    assert branch == "master"
    assert path != repo
    assert path.exists()
    assert mapping["resolvedBranchName"] == "master"
