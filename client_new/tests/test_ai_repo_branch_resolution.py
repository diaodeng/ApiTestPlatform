"""AI 仓库分支智能解析 + tag 支持验证（方案A，2026-12-03）。

覆盖内容：
- BranchResolver 纯函数：ref 规格解析（tag: 前缀/显式分支/留空）、版本号归一、
  分支/tag 匹配档位（分支精确 > tag 精确 > 分支包含 > tag 包含 > 默认分支）；
- list_remote_refs：本地 bare 仓的真实 ls-remote 解析（分支/tag 分组、peel 行剔除）；
- 端到端解析链路：branchName 留空 + versionKey 命中分支/tag、全无命中回退默认分支、
  显式 tag: 前缀生成 detached HEAD worktree 且校验通过、显式分支行为不变；
- 审计回写：resolvedRefType/resolvedRefSource 随 mapping 回写。

git 仓库用真实本地仓库构造（与 test_ai_repo_root_resolution.py 同模式），保证
与生产路径行为一致。
"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from model.config import AgentConfigModel
from services.ticket_ai_repos.branch_resolver import (
    RemoteRefs,
    list_remote_refs,
    match_version_ref,
    normalize_version_token,
    parse_ref_spec,
    resolve_ref_for_version,
)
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
    """构造一个 bare 仓库并设置 HEAD 指向指定默认分支（用临时工作仓库 clone 而来）。"""
    seed = bare_dir.parent / "_seed"
    _init_repo(seed, default_branch)
    proc = subprocess.run(
        ["git", "clone", "--bare", str(seed), str(bare_dir)], capture_output=True, text=True
    )
    if proc.returncode != 0:
        raise RuntimeError(f"clone --bare 失败 rc={proc.returncode} stderr={proc.stderr[:500]}")
    subprocess.run(
        ["git", "symbolic-ref", "HEAD", f"refs/heads/{default_branch}"], cwd=bare_dir, check=True, capture_output=True
    )


def _make_remote_with_refs(bare_dir: Path, extra_branches: tuple[str, ...] = (), extra_tags: tuple[str, ...] = ("",)) -> None:
    """构造带多分支/tag 的 bare 远端。extra_tags 传空元组表示不打 tag。"""
    _init_bare_with_default_branch(bare_dir, "master")
    seed = bare_dir.parent / "_seed"
    for branch in extra_branches:
        subprocess.run(["git", "branch", branch], cwd=seed, check=True, capture_output=True)
    for tag in extra_tags:
        if tag:
            subprocess.run(["git", "tag", tag], cwd=seed, check=True, capture_output=True)
    if extra_branches or [t for t in extra_tags if t]:
        subprocess.run(["git", "push", "--all", str(bare_dir)], cwd=seed, check=True, capture_output=True)
        subprocess.run(["git", "push", "--tags", str(bare_dir)], cwd=seed, check=True, capture_output=True)


def _patch_agent_config(monkeypatch: pytest.MonkeyPatch, **overrides) -> None:
    """替换服务模块命名空间中的 AgentConfig 为内存配置对象。"""
    import services.ticket_ai_analysis_service as _svc

    class _FakeConfig:
        @classmethod
        def read_config(cls) -> AgentConfigModel:
            return AgentConfigModel(**overrides)

    monkeypatch.setattr(_svc, "AgentConfig", _FakeConfig)


def _short_tmp(request: pytest.FixtureRequest, name: str = "") -> Path:
    """短路径临时目录（规避 Windows worktree $GIT_DIR too big），同 test_ai_repo_root_resolution。"""
    import time

    base = Path(os.environ.get("TEMP", os.environ.get("TMP", str(Path.home() / "AppData" / "Local" / "Temp")))) / "aqrt"
    prefix = (name or request.node.name)[:40]
    case_dir = base / f"{prefix}_{int(time.time())}"
    if case_dir.exists():
        shutil.rmtree(case_dir, ignore_errors=True)
    case_dir.mkdir(parents=True, exist_ok=False)
    return case_dir


# ---------- parse_ref_spec / normalize_version_token / match_version_ref（纯函数） ----------


def test_parse_ref_spec_empty_means_auto():
    """留空返回 (None, '') 表示需要智能解析。"""
    assert parse_ref_spec("") == (None, "")
    assert parse_ref_spec(None) == (None, "")
    assert parse_ref_spec("   ") == (None, "")


def test_parse_ref_spec_tag_prefix():
    """tag: 前缀（大小写不敏感）解析为 tag 类型。"""
    assert parse_ref_spec("tag:v2.1.3") == ("tag", "v2.1.3")
    assert parse_ref_spec("TAG:V2.1.3") == ("tag", "V2.1.3")
    assert parse_ref_spec("tag: release/2.1.3") == ("tag", "release/2.1.3")


def test_parse_ref_spec_branch():
    """普通值解析为分支类型，原样保留。"""
    assert parse_ref_spec("release/2.1.3") == ("branch", "release/2.1.3")
    assert parse_ref_spec("master") == ("branch", "master")


def test_normalize_version_token():
    """版本号归一：去 v 前缀（后随数字才去）、转小写。"""
    assert normalize_version_token("V2.1.3") == "2.1.3"
    assert normalize_version_token("v2.1.3") == "2.1.3"
    assert normalize_version_token("2.1.3") == "2.1.3"
    # verify 不是版本前缀，v 后无数字不剥离
    assert normalize_version_token("verify") == "verify"
    assert normalize_version_token(" Release/2.1.3 ") == "release/2.1.3"
    assert normalize_version_token("") == ""


def test_match_version_ref_branch_exact_wins():
    """档位1：分支末段精确匹配优先于 tag。"""
    refs = RemoteRefs(branches=("master", "release/2.1.3"), tags=("v2.1.3", "v2.1.2"))
    result = match_version_ref(refs, "2.1.3")
    assert (result.ref_type, result.name, result.source) == ("branch", "release/2.1.3", "version_branch")


def test_match_version_ref_tag_fallback():
    """档位2：无版本分支时命中 tag（tag v2.1.3 归一后等于 2.1.3）。"""
    refs = RemoteRefs(branches=("master", "develop"), tags=("v2.1.3", "v2.1.2"))
    result = match_version_ref(refs, "2.1.3")
    assert (result.ref_type, result.name, result.source) == ("tag", "v2.1.3", "version_tag")


def test_match_version_ref_branch_contains():
    """档位3：无精确匹配时分支末段包含版本（rc/beta 后缀）可命中。"""
    refs = RemoteRefs(branches=("master", "release/2.1.3-rc1"), tags=())
    result = match_version_ref(refs, "2.1.3")
    assert (result.ref_type, result.name) == ("branch", "release/2.1.3-rc1")


def test_match_version_ref_default_when_no_hit():
    """档位5：全无命中回退默认分支。"""
    refs = RemoteRefs(branches=("master",), tags=("v9.9.9",))
    result = match_version_ref(refs, "2.1.3")
    assert (result.ref_type, result.name, result.source) == ("branch", "", "default")


def test_match_version_ref_empty_version():
    """版本号为空/异常直接回退默认分支，不做匹配。"""
    refs = RemoteRefs(branches=("master",), tags=())
    for bad in ("", None, "非版本"):
        result = match_version_ref(refs, bad)
        assert result.source == "default"


def test_match_version_ref_multiple_hits_latest():
    """同级多命中取字典序最大（近似最新版本）。"""
    refs = RemoteRefs(branches=("master", "release/2.1.3", "release/2.1.3-rc1"), tags=())
    result = match_version_ref(refs, "2.1.3")
    # 精确档只有 release/2.1.3；包含档 2.1.3-rc1 档位更低不会反超
    assert result.name == "release/2.1.3"
    # 纯包含档多命中时取字典序最大
    refs2 = RemoteRefs(branches=("master", "release/2.1.3-rc1", "release/2.1.3-rc2"), tags=())
    result2 = match_version_ref(refs2, "2.1.3")
    assert result2.name == "release/2.1.3-rc2"


# ---------- list_remote_refs（真实 ls-remote） ----------


def test_list_remote_refs_groups_branches_and_tags(tmp_path):
    """ls-remote 输出按分支/tag 分组，peel 行剔除。"""
    remote = tmp_path / "remote.git"
    _make_remote_with_refs(
        remote,
        extra_branches=("release/2.1.3",),
        extra_tags=("v2.1.3", "v2.1.2"),
    )
    # annotated tag 会产生 ^{} peel 行，验证剔除
    seed = remote.parent / "_seed"
    subprocess.run(["git", "tag", "-a", "v1.0.0", "-m", "rel"], cwd=seed, check=True, capture_output=True)
    subprocess.run(["git", "push", "--tags", str(remote)], cwd=seed, check=True, capture_output=True)
    refs = list_remote_refs(remote)
    assert "master" in refs.branches
    assert "release/2.1.3" in refs.branches
    assert "v2.1.3" in refs.tags
    assert "v1.0.0" in refs.tags
    assert not any(name.endswith("^{}") for name in refs.tags + refs.branches)


def test_resolve_ref_for_version_explicit_passthrough():
    """显式分支/tag 原样返回 explicit，不做任何 ls-remote。"""
    result = resolve_ref_for_version(branch_name_raw="release/9.9.9", version_key="2.1.3", ls_remote_target=None)
    assert (result.ref_type, result.name, result.source) == ("branch", "release/9.9.9", "explicit")
    result = resolve_ref_for_version(branch_name_raw="tag:v1.0.0", version_key="2.1.3", ls_remote_target=None)
    assert (result.ref_type, result.name, result.source) == ("tag", "v1.0.0", "explicit")


def test_resolve_ref_for_version_ls_remote_failure_degrades():
    """ls-remote 目标不存在时降级默认分支，不抛异常。"""
    result = resolve_ref_for_version(
        branch_name_raw="", version_key="2.1.3", ls_remote_target="/nonexistent/repo/does/not/exist"
    )
    assert (result.ref_type, result.name, result.source) == ("branch", "", "default")
    assert "降级" in result.note or "失败" in result.note


# ---------- 端到端：解析链路（真实 worktree） ----------


@pytest.mark.asyncio
async def test_resolve_auto_matches_version_branch(request: pytest.FixtureRequest, monkeypatch):
    """端到端：分支留空 + versionKey 命中版本分支 → 自动选中并派生 worktree。"""
    tmp_path = _short_tmp(request, name="autobr")
    remote = tmp_path / "_remote" / "cpos-df.git"
    _make_remote_with_refs(remote, extra_branches=("release/2.1.3",))
    root_dir = tmp_path / "code"
    root_dir.mkdir(parents=True)
    _patch_agent_config(monkeypatch, ticket_ai_local_repo_path=str(root_dir))
    mapping = {
        "repoUrl": f"file://{remote}",
        "branchName": "",
        "versionKey": "2.1.3",
        "workspaceRoot": str(tmp_path / "ws"),
    }
    _root, path, branch = await TicketAiAnalysisService._resolve_ai_repo_runtime_settings(mapping)
    assert branch == "release/2.1.3"
    assert mapping["resolvedBranchName"] == "release/2.1.3"
    assert mapping["resolvedRefType"] == "branch"
    assert mapping["resolvedRefSource"] == "version_branch"
    assert path.exists()


@pytest.mark.asyncio
async def test_resolve_auto_matches_version_tag(request: pytest.FixtureRequest, monkeypatch):
    """端到端：无版本分支但有版本 tag → 自动命中 tag 并生成 detached HEAD worktree。"""
    tmp_path = _short_tmp(request, name="autotag")
    remote = tmp_path / "_remote" / "cpos-df.git"
    _make_remote_with_refs(remote, extra_branches=(), extra_tags=("v2.1.3",))
    root_dir = tmp_path / "code"
    root_dir.mkdir(parents=True)
    _patch_agent_config(monkeypatch, ticket_ai_local_repo_path=str(root_dir))
    mapping = {
        "repoUrl": f"file://{remote}",
        "branchName": "",
        "versionKey": "2.1.3",
        "workspaceRoot": str(tmp_path / "ws"),
    }
    _root, path, branch = await TicketAiAnalysisService._resolve_ai_repo_runtime_settings(mapping)
    # tag 场景：返回 tag:<名>，ref 审计为 tag/version_tag
    assert branch == "tag:v2.1.3"
    assert mapping["resolvedBranchName"] == "tag:v2.1.3"
    assert mapping["resolvedRefType"] == "tag"
    assert mapping["resolvedRefSource"] == "version_tag"
    # detached HEAD 校验：HEAD 与 tag 指向一致
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, capture_output=True, text=True).stdout.strip()
    tag = subprocess.run(
        ["git", "rev-parse", "refs/tags/v2.1.3^{commit}"], cwd=path, capture_output=True, text=True
    ).stdout.strip()
    assert head == tag


@pytest.mark.asyncio
async def test_resolve_auto_falls_back_to_default(request: pytest.FixtureRequest, monkeypatch):
    """端到端：远端无版本号相关分支/tag → 回退默认分支 master，审计 source=default。"""
    tmp_path = _short_tmp(request, name="autofb")
    remote = tmp_path / "_remote" / "cpos-df.git"
    _make_remote_with_refs(remote, extra_branches=(), extra_tags=())
    root_dir = tmp_path / "code"
    root_dir.mkdir(parents=True)
    _patch_agent_config(monkeypatch, ticket_ai_local_repo_path=str(root_dir))
    mapping = {
        "repoUrl": f"file://{remote}",
        "branchName": "",
        "versionKey": "9.9.9",
        "workspaceRoot": str(tmp_path / "ws"),
    }
    _root, path, branch = await TicketAiAnalysisService._resolve_ai_repo_runtime_settings(mapping)
    assert branch == "master"
    assert mapping["resolvedRefSource"] == "default"
    assert path.exists()


@pytest.mark.asyncio
async def test_resolve_explicit_tag_worktree(request: pytest.FixtureRequest, monkeypatch):
    """端到端：显式 tag:v2.1.3 → detached HEAD worktree，行为与显式分支一致地被尊重。"""
    tmp_path = _short_tmp(request, name="extag")
    remote = tmp_path / "_remote" / "cpos-df.git"
    _make_remote_with_refs(remote, extra_branches=("release/2.1.3",), extra_tags=("v2.1.3",))
    root_dir = tmp_path / "code"
    root_repo = root_dir / "cpos-df"
    _init_repo(root_repo, "master")
    subprocess.run(
        ["git", "remote", "add", "origin", f"file://{remote}"], cwd=root_repo, check=True, capture_output=True
    )
    subprocess.run(["git", "fetch", "origin"], cwd=root_repo, check=True, capture_output=True)
    _patch_agent_config(monkeypatch, ticket_ai_local_repo_path=str(root_dir))
    mapping = {
        "repoUrl": f"file://{remote}",
        "branchName": "tag:v2.1.3",
        "versionKey": "",
        "workspaceRoot": str(tmp_path / "ws"),
    }
    _root, path, branch = await TicketAiAnalysisService._resolve_ai_repo_runtime_settings(mapping)
    assert branch == "tag:v2.1.3"
    assert mapping["resolvedRefType"] == "tag"
    assert mapping["resolvedRefSource"] == "explicit"
    # worktree 目录带 tag_ 前缀，与分支 worktree 空间隔离
    assert "tag_v2.1.3" in str(path)
    head = subprocess.run(["git", "rev-parse", "HEAD"], cwd=path, capture_output=True, text=True).stdout.strip()
    tag = subprocess.run(
        ["git", "rev-parse", "refs/tags/v2.1.3^{commit}"], cwd=path, capture_output=True, text=True
    ).stdout.strip()
    assert head == tag


@pytest.mark.asyncio
async def test_resolve_explicit_branch_unchanged(request: pytest.FixtureRequest, monkeypatch):
    """回归自证：显式分支路径行为不变（source=explicit，正常分支 worktree）。"""
    tmp_path = _short_tmp(request, name="exbr")
    remote = tmp_path / "_remote" / "cpos-df.git"
    _make_remote_with_refs(remote, extra_branches=("release/2.1.3",), extra_tags=("v2.1.3",))
    root_dir = tmp_path / "code"
    root_repo = root_dir / "cpos-df"
    _init_repo(root_repo, "master")
    subprocess.run(
        ["git", "remote", "add", "origin", f"file://{remote}"], cwd=root_repo, check=True, capture_output=True
    )
    subprocess.run(["git", "fetch", "origin"], cwd=root_repo, check=True, capture_output=True)
    _patch_agent_config(monkeypatch, ticket_ai_local_repo_path=str(root_dir))
    mapping = {
        "repoUrl": f"file://{remote}",
        "branchName": "release/2.1.3",
        "versionKey": "2.1.3",
        "workspaceRoot": str(tmp_path / "ws"),
    }
    _root, path, branch = await TicketAiAnalysisService._resolve_ai_repo_runtime_settings(mapping)
    assert branch == "release/2.1.3"
    assert mapping["resolvedRefType"] == "branch"
    assert mapping["resolvedRefSource"] == "explicit"
    # 分支 worktree 目录名不含 tag_ 前缀（存量路径不变）
    assert "tag_" not in Path(path).name


# ---------- 一期回传：repoResolution 响应摘要 ----------


def test_build_repo_resolution_payload_roundtrip():
    """mapping 审计键 → 回传 payload：四字段齐全且按口径截断。"""
    mapping = {
        "resolvedBranchName": "tag:v2.1.3",
        "resolvedRefType": "tag",
        "resolvedRefSource": "version_tag",
        "resolvedRefNote": "按版本匹配tag",
    }
    payload = TicketAiAnalysisService._build_repo_resolution_payload(mapping)
    assert payload == {
        "resolvedBranchName": "tag:v2.1.3",
        "resolvedRefType": "tag",
        "resolvedRefSource": "version_tag",
        "resolvedRefNote": "按版本匹配tag",
    }


def test_build_repo_resolution_payload_truncates_and_defaults():
    """超长字段截断（branch/note 200、type 20、source 40）；缺省键置空串。"""
    mapping = {
        "resolvedBranchName": "b" * 500,
        "resolvedRefNote": "n" * 500,
    }
    payload = TicketAiAnalysisService._build_repo_resolution_payload(mapping)
    assert payload["resolvedBranchName"] == "b" * 200
    assert payload["resolvedRefNote"] == "n" * 200
    assert payload["resolvedRefType"] == ""
    assert payload["resolvedRefSource"] == ""


def test_build_repo_resolution_payload_empty_branch_returns_none():
    """实际分支为空（解析链路未执行到回写点）→ None，响应不带 repoResolution 键。"""
    for mapping in ({}, {"resolvedBranchName": ""}, {"resolvedBranchName": "   "}):
        assert TicketAiAnalysisService._build_repo_resolution_payload(mapping) is None
