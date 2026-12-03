"""Git ref 探测服务（requestType=13，二期方案B）单元测试。

覆盖：
- action 白名单校验与失败结构；
- repoUrl 缺失失败结构；
- 成功响应结构（branches/tags/branchCount/tagCount，复用真实本地 bare 仓
  ls-remote，与生产路径行为一致）；
- 探测异常时返回 success=False 而非抛出。
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.git_ref_probe_service import GitRefProbeService


def _make_remote_with_tags(
    remote_dir: Path, branches: tuple[str, ...] = ("master",), tags: tuple[str, ...] = ()
) -> Path:
    """构造本地 bare 远端：默认 master + 一次提交，按需追加分支与 tag。"""
    seed = remote_dir / "seed"
    seed.mkdir(parents=True, exist_ok=True)

    def run(*args: str):
        return subprocess.run(["git", "-C", str(seed), *args], check=True, capture_output=True, text=True)

    run("init", "-b", "master")
    run("config", "user.email", "test@example.com")
    run("config", "user.name", "test")
    (seed / "file.txt").write_text("init", encoding="utf-8")
    run("add", ".")
    run("commit", "-m", "init")
    for branch in branches:
        if branch != "master":
            run("branch", branch)
    for tag in tags:
        run("tag", tag)
    remote = remote_dir / "origin.git"
    subprocess.run(["git", "clone", "--bare", str(seed), str(remote)], check=True, capture_output=True)
    return remote


@pytest.mark.asyncio
async def test_handle_request_rejects_unknown_action():
    """action 白名单外返回结构化失败，不抛异常。"""
    result = await GitRefProbeService.handle_request({"action": "compare", "repoUrl": "https://x/a.git"})
    assert result["success"] is False
    assert "不支持的 action" in result["message"]


@pytest.mark.asyncio
async def test_handle_request_requires_repo_url():
    """repoUrl 缺失返回结构化失败。"""
    result = await GitRefProbeService.handle_request({"action": "probe"})
    assert result["success"] is False
    assert "repoUrl" in result["message"]


@pytest.mark.asyncio
async def test_handle_request_probes_local_bare_repo(tmp_path):
    """真实 ls-remote 本地 bare 仓：分支/tag 分组返回并带计数。"""
    remote = _make_remote_with_tags(
        tmp_path, branches=("master", "release/2.1.3"), tags=("v2.1.3", "v2.2.0")
    )
    result = await GitRefProbeService.handle_request({"action": "probe", "repoUrl": f"file://{remote}"})
    assert result["success"] is True
    assert sorted(result["branches"]) == ["master", "release/2.1.3"]
    assert sorted(result["tags"]) == ["v2.1.3", "v2.2.0"]
    assert result["branchCount"] == 2
    assert result["tagCount"] == 2


@pytest.mark.asyncio
async def test_handle_request_failure_is_structured(tmp_path):
    """探测目标不可达时返回 success=False+message，不向调用方抛异常。"""
    result = await GitRefProbeService.handle_request(
        {"action": "probe", "repoUrl": f"file://{tmp_path / 'not-exists.git'}"}
    )
    assert result["success"] is False
    assert result.get("message")
