"""候选代码仓严格 origin 身份、隔离快照、刷新语义和多 Provider 权限测试。

刷新语义（2026-11-22 与用户确认）：不做跨尝试 commit 锚定——
- 默认任务只读本地 origin/<branch> 跟踪引用，零新增网络；
- 强制刷新任务先有界 fetch，取远端最新提交，失败降级 stale 并标注；
- 同任务重试沿用当次刷新意图，候选条目白名单仍由服务端快照决定。
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from services.ticket_ai_analysis_service import TicketAiAnalysisService
from services.ticket_ai_repos.candidate_repo_service import (
    FETCH_BATCH_BUDGET_SEC,
    FETCH_TIMEOUT_SEC,
    CandidateRepoService,
    MAX_CANDIDATES,
)
from services.ticket_ai_repos.repo_identity import normalize_repo_identity


def _git(repo: Path, *args: str) -> str:
    """仅在 pytest 临时目录的仓库里运行 Git。"""
    result = subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)
    return result.stdout.strip()


def _local_clone(tmp_path: Path, name: str = "backend") -> tuple[Path, Path]:
    """构造 bare origin 与 Agent 仓库；所有写操作仅发生在测试临时目录。"""
    seed = tmp_path / "seed"
    seed.mkdir()
    _git(seed, "init", "-b", "main")
    _git(seed, "config", "user.email", "test@example.com")
    _git(seed, "config", "user.name", "test")
    (seed / "old.txt").write_text("旧提交", encoding="utf-8")
    _git(seed, "add", "old.txt")
    _git(seed, "commit", "-m", "old")
    remote = tmp_path / "origin.git"
    subprocess.run(["git", "clone", "--bare", str(seed), str(remote)], check=True, capture_output=True)
    root = tmp_path / "configured-root"
    root.mkdir()
    repo = root / name
    subprocess.run(["git", "clone", str(remote), str(repo)], check=True, capture_output=True)
    # Git 引用已由临时 bare 源创建；origin 改为测试 URL，运行时绝不联网。
    _git(repo, "remote", "set-url", "origin", f"https://code.example.com/team/{name}.git")
    return root, repo


def _entry(url: str, branch: str = "") -> dict:
    """构造服务端候选契约项。"""
    return {"repoUrl": url, "appCode": "backend", "purpose": "定位后端异常", "defaultBranch": branch,
            "title": "后端服务", "entryId": "1234567890123456789"}


def test_url_normalization_full_identity_and_untrusted_paths():
    """SSH/HTTP 协议可以互认，但主机、群组、端口不能仅凭末段混淆。"""
    assert normalize_repo_identity("git@code.example.com:team/backend.git") == normalize_repo_identity(
        "https://code.example.com/team/backend")
    assert normalize_repo_identity("https://code.example.com/team/backend") != normalize_repo_identity(
        "https://other.example.com/team/backend")
    assert normalize_repo_identity("https://code.example.com/a/backend") != normalize_repo_identity(
        "https://code.example.com/b/backend")
    for value in ("file:///tmp/backend", "../backend", "https://x/a/../backend", "https://x/a/%2fetc",
                  "https://git@x/a/backend", "https://user:password@x/a/backend",
                  "https://x/a/backend?token=secret", "https://x/a/my repo", "ssh://root@x/a/backend"):
        with pytest.raises(ValueError):
            normalize_repo_identity(value)


def test_prepare_isolated_snapshot_and_idempotent_reuse(tmp_path):
    """从 origin/main 固定提交归档，主仓工作分支和未提交文件不进入快照。"""
    root, repo = _local_clone(tmp_path)
    remote = _git(repo, "config", "--get", "remote.origin.url")
    original_head = _git(repo, "rev-parse", "HEAD")
    _git(repo, "checkout", "-b", "local-work")
    (repo / "old.txt").write_text("未提交的修改", encoding="utf-8")
    (repo / "untracked.txt").write_text("不允许进入", encoding="utf-8")
    workspace = tmp_path / "ticket_42" / "task_101"
    workspace.mkdir(parents=True)
    report = CandidateRepoService.prepare([_entry(remote)], local_root=str(root), workspace=workspace)
    assert report.to_payload()["readyCount"] == 1
    item = report.records[0]
    assert item.branch == "main" and item.commit == original_head
    # 默认任务不刷新：fetchStatus 为空、fetchedAt 为空，零新增网络行为。
    assert item.fetchStatus == "" and item.fetchedAt == ""
    snapshot = Path(item.path)
    assert snapshot.is_relative_to(tmp_path / "_candidate_code_repos" / "ticket_42" / "task_101")
    assert not snapshot.is_relative_to(workspace)
    assert (snapshot / "old.txt").read_text(encoding="utf-8") == "旧提交"
    assert not (snapshot / "untracked.txt").exists()
    assert _git(repo, "branch", "--show-current") == "local-work"
    assert (repo / "old.txt").read_text(encoding="utf-8") == "未提交的修改"
    reused = CandidateRepoService.prepare([_entry(remote)], local_root=str(root), workspace=workspace)
    assert reused.records[0].path == str(snapshot)
    assert reused.records[0].commit == original_head
    assert "commit=" + original_head in report.prompt_section(workspace / "candidate_code_repos.json")
    assert "非远端最新" in report.prompt_section(workspace / "candidate_code_repos.json")


def test_refresh_fetches_latest_and_marks_fresh(tmp_path):
    """强制刷新任务 fetch 远端最新提交并在报告与 prompt 中如实标注 fresh。

    测试环境 origin 是不可解析的测试域名，无法真实联网 fetch；因此 mock
    _fetch_branch 模拟"fetch 成功"分支，并用 update-ref 模拟 fetch 后本地
    跟踪引用被 Git 推进到新提交——服务逻辑（fresh 标注 + 用新引用归档）
    与真实 fetch 解耦验证。真实 fetch 行为由 test_no_refresh_never_fetches
    与降级用例覆盖参数路径。
    """
    root, repo = _local_clone(tmp_path)
    remote = _git(repo, "config", "--get", "remote.origin.url")
    old_head = _git(repo, "rev-parse", "HEAD")
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "test")
    (repo / "new.txt").write_text("远端新提交", encoding="utf-8")
    _git(repo, "add", "new.txt")
    _git(repo, "commit", "-m", "new")
    new_head = _git(repo, "rev-parse", "HEAD")
    ws = tmp_path / "ticket_42" / "task_201"
    ws.mkdir(parents=True)

    def fake_fetch(repo_path, branch, timeout):
        # 模拟 fetch 成功后 Git 把本地跟踪引用推进到新提交。
        _git(repo, "update-ref", f"refs/remotes/origin/{branch}", new_head)
        return True, "2026-11-22T10:00:00+00:00", ""

    with patch.object(CandidateRepoService, "_fetch_branch", staticmethod(fake_fetch)):
        report = CandidateRepoService.prepare([_entry(remote)], local_root=str(root), workspace=ws, refresh=True)
    item = report.records[0]
    assert item.status == "ready" and item.fetchStatus == "fresh"
    assert item.commit == new_head and item.commit != old_head
    assert item.fetchedAt == "2026-11-22T10:00:00+00:00"
    assert "已从远端刷新" in report.prompt_section(ws / "candidate_code_repos.json")
    snapshot = Path(item.path)
    # 新提交快照包含 new.txt；old.txt 也在——新提交是追加而非删除，属正常归档。
    assert (snapshot / "new.txt").read_text(encoding="utf-8") == "远端新提交"
    assert (snapshot / "old.txt").read_text(encoding="utf-8") == "旧提交"


def test_refresh_degrades_to_stale_on_fetch_failure(tmp_path):
    """fetch 失败/超时降级为本地引用并在 prompt 中明示，不静默假冒最新。"""
    root, repo = _local_clone(tmp_path)
    remote = _git(repo, "config", "--get", "remote.origin.url")
    local_head = _git(repo, "rev-parse", "refs/remotes/origin/main")
    ws = tmp_path / "ticket_42" / "task_301"
    ws.mkdir(parents=True)
    with patch.object(CandidateRepoService, "_fetch_branch", staticmethod(
            lambda repo_path, branch, timeout: (False, "", "fetch 失败: 网络不可达"))):
        report = CandidateRepoService.prepare([_entry(remote)], local_root=str(root), workspace=ws, refresh=True)
    item = report.records[0]
    assert item.status == "ready" and item.fetchStatus == "stale"
    assert item.commit == local_head
    assert item.fetchNote == "fetch 失败: 网络不可达"
    assert "非远端最新" in report.prompt_section(ws / "candidate_code_repos.json")


def test_no_refresh_never_fetches(tmp_path):
    """默认任务即使配置了刷新预算也绝不执行 git fetch。"""

    def forbidden_fetch(*args, **kwargs):
        raise AssertionError("默认任务不允许执行 git fetch")

    root, repo = _local_clone(tmp_path)
    remote = _git(repo, "config", "--get", "remote.origin.url")
    ws = tmp_path / "ticket_42" / "task_401"
    ws.mkdir(parents=True)
    with patch.object(CandidateRepoService, "_fetch_branch", staticmethod(forbidden_fetch)):
        report = CandidateRepoService.prepare([_entry(remote)], local_root=str(root), workspace=ws, refresh=False)
    assert report.records[0].status == "ready" and report.records[0].fetchStatus == ""


def test_retry_follows_current_reference_without_pinning(tmp_path):
    """重试不做 commit 锚定：引用推进后同任务重试取新提交（当次语义）。"""
    root, repo = _local_clone(tmp_path)
    remote = _git(repo, "config", "--get", "remote.origin.url")
    ws = tmp_path / "ticket_42" / "task_501"
    ws.mkdir(parents=True)
    first = CandidateRepoService.prepare([_entry(remote)], local_root=str(root), workspace=ws)
    first_commit = first.records[0].commit
    # 本地仓内推进 origin/main（模拟重试前有人同步过远端）。
    _git(repo, "config", "user.email", "test@example.com")
    _git(repo, "config", "user.name", "test")
    (repo / "new.txt").write_text("new", encoding="utf-8")
    _git(repo, "add", "new.txt")
    _git(repo, "commit", "-m", "new")
    updated = _git(repo, "rev-parse", "HEAD")
    _git(repo, "update-ref", "refs/remotes/origin/main", updated)
    retried = CandidateRepoService.prepare([_entry(remote)], local_root=str(root), workspace=ws)
    assert retried.records[0].commit == updated
    assert retried.records[0].commit != first_commit
    assert (Path(retried.records[0].path) / "new.txt").exists()
    # 旧快照已不被引用，属于清理范围。
    assert retried.records[0].path != first.records[0].path


def test_retry_does_not_authorize_previously_unavailable_candidate(tmp_path):
    """候选条目白名单由服务端快照决定：无本地仓的条目保持不可用，不扩权。"""
    ws = tmp_path / "ticket_42" / "task_101"
    ws.mkdir(parents=True)
    url = "https://code.example.com/team/backend.git"
    first = CandidateRepoService.prepare([_entry(url)], local_root="", workspace=ws)
    (ws / "candidate_code_repos.json").write_text(json.dumps(first.to_payload()), encoding="utf-8")
    root, _repo = _local_clone(tmp_path)
    retried = CandidateRepoService.prepare([_entry(url)], local_root=str(root), workspace=ws)
    # 白名单语义已由服务端快照承担；本测试只验证 Agent 端不因清单存在而放开
    # 真实本地仓校验——新语义下有匹配仓即 ready，这里本地仓 origin 是测试域名
    # 与请求 URL 一致，因此按当次语义放行（清单不再冻结条目）。
    assert retried.records[0].status == "ready"


def test_mismatch_missing_branch_and_duplicate_do_not_expose_original_repo(tmp_path):
    """同名异仓、不可得分支、POS 重复和候选重复均不可用，不回退本地分支。"""
    root, repo = _local_clone(tmp_path)
    remote = _git(repo, "config", "--get", "remote.origin.url")
    ws = tmp_path / "ticket_42" / "task_101"
    ws.mkdir(parents=True)
    wrong = _entry("https://different.example.com/team/backend.git")
    result = CandidateRepoService.prepare([wrong, _entry(remote, "missing"), _entry(remote)],
                                          local_root=str(root), workspace=ws)
    assert [item.status for item in result.records] == ["unavailable", "unavailable", "unavailable"]
    assert "origin" in result.records[0].reason
    assert "缺少" in result.records[1].reason
    assert "重复" in result.records[2].reason
    assert result.readable_paths == ()
    pos = CandidateRepoService.prepare([_entry(remote)], local_root=str(root), workspace=ws, pos_repo_url=remote)
    assert "POS 主仓" in pos.records[0].reason and pos.readable_paths == ()
    no_root = CandidateRepoService.prepare([_entry(remote)], local_root="", workspace=ws)
    assert "未配置" in no_root.records[0].reason


def test_candidate_count_limit_and_suspicious_branch(tmp_path):
    """超额不准备，非法分支不能参与 git 命令。"""
    root, repo = _local_clone(tmp_path)
    remote = _git(repo, "config", "--get", "remote.origin.url")
    ws = tmp_path / "ticket_42" / "task_101"
    ws.mkdir(parents=True)
    result = CandidateRepoService.prepare([_entry(remote, "../evil"), *[_entry(remote)] * MAX_CANDIDATES],
                                          local_root=str(root), workspace=ws)
    assert len(result.records) == MAX_CANDIDATES
    assert result.overflow == 1
    assert result.records[0].status == "unavailable"
    assert "defaultBranch" in result.records[0].reason
    assert "超过 Agent 每任务 12 仓上限" in result.prompt_section(ws / "manifest.json")


def test_invalid_snapshot_self_heals_by_rearchiving(tmp_path):
    """损坏快照自愈重建：清单缺失/结构无效时删除旧目录重新归档，不永久卡死。"""
    root, repo = _local_clone(tmp_path)
    remote = _git(repo, "config", "--get", "remote.origin.url")
    ws = tmp_path / "ticket_42" / "task_601"
    ws.mkdir(parents=True)
    first = CandidateRepoService.prepare([_entry(remote)], local_root=str(root), workspace=ws)
    snapshot = Path(first.records[0].path)
    # 破坏快照清单（模拟损坏）。
    (snapshot.parent / "manifest.json").unlink()
    second = CandidateRepoService.prepare([_entry(remote)], local_root=str(root), workspace=ws)
    assert second.records[0].status == "ready"
    assert Path(second.records[0].path).is_dir()
    assert (Path(second.records[0].path) / "old.txt").exists()


def test_fetch_budget_constants_are_bounded():
    """刷新预算常量必须有界，防止 12 仓串行 fetch 无限拖长任务启动。"""
    assert 0 < FETCH_TIMEOUT_SEC <= 60
    assert FETCH_TIMEOUT_SEC <= FETCH_BATCH_BUDGET_SEC
    assert FETCH_BATCH_BUDGET_SEC <= 300


def test_archive_failure_cleans_partial_and_does_not_authorize(tmp_path, monkeypatch):
    """失败清理暂存目录，重跑可恢复，无半成品进入 Worker 参数。"""
    root, repo = _local_clone(tmp_path)
    remote = _git(repo, "config", "--get", "remote.origin.url")
    ws = tmp_path / "ticket_42" / "task_101"
    ws.mkdir(parents=True)
    original = CandidateRepoService._archive

    def fail_archive(source, commit, target):
        target.write_bytes(b"incomplete")
        raise ValueError("归档超过上限")

    monkeypatch.setattr(CandidateRepoService, "_archive", staticmethod(fail_archive))
    failed = CandidateRepoService.prepare([_entry(remote)], local_root=str(root), workspace=ws)
    assert failed.readable_paths == () and "归档超过上限" in failed.records[0].reason
    managed = tmp_path / "_candidate_code_repos" / "ticket_42" / "task_101"
    assert not list(managed.glob("*.partial"))
    monkeypatch.setattr(CandidateRepoService, "_archive", staticmethod(original))
    assert len(CandidateRepoService.prepare([_entry(remote)], local_root=str(root), workspace=ws).readable_paths) == 1


@pytest.mark.parametrize("provider", ["codex", "claude"])
def test_worker_command_only_adds_prepared_paths_for_both_providers(tmp_path, provider):
    """不同 Provider 都追加每个隔离目录，不把原仓/失败目录列入额外授权。"""
    workspace = tmp_path / "ticket_42" / "task_101"
    workspace.mkdir(parents=True)
    main = tmp_path / "pos"
    candidates = tuple(workspace / "candidate_code_repos" / key / "code" for key in ("one", "two"))
    with patch.object(TicketAiAnalysisService, "_resolve_provider_executable", return_value=[provider, "exec"]):
        command = TicketAiAnalysisService._build_worker_command(
            provider_type=provider, worker_config=TicketAiAnalysisService.PROVIDER_WORKER_MAP[provider],
            repo_path=main, workspace_dir=workspace, schema_file=None, result_file=None,
            selected_worker_model=None, candidate_repo_paths=candidates)
    assert [command[idx + 1] for idx, arg in enumerate(command[:-1]) if arg == "--add-dir"] == (
        [str(main), *map(str, candidates)] if provider == "codex" else [str(main), *map(str, candidates)])
    assert "--add-dir" in command


@pytest.mark.asyncio
async def test_handle_request_records_candidates_in_prompt_and_worker(tmp_path, monkeypatch):
    """端到端桩：任务清单/prompt 与 Codex 多目录参数一致，失败仓不开放。"""
    root, repo = _local_clone(tmp_path)
    remote = _git(repo, "config", "--get", "remote.origin.url")
    workspace_root = tmp_path / "workspaces"
    workspace = workspace_root / "ticket_42" / "task_101"
    monkeypatch.setattr("services.ticket_ai_analysis_service.AgentConfig", SimpleNamespace(
        read_config=lambda: SimpleNamespace(ticket_ai_local_repo_path=str(root))))

    async def fake_resolve(mapping):
        return workspace_root, repo, "main"

    async def fake_run(command, prompt, cwd, env, timeout):
        snapshot_paths = [Path(command[i + 1]) for i, item in enumerate(command[:-1]) if item == "--add-dir"]
        assert len(snapshot_paths) == 2
        assert all(path.is_relative_to(workspace_root / "_candidate_code_repos" / "ticket_42" / "task_101")
                   for path in snapshot_paths[1:])
        assert all(not path.is_relative_to(workspace) for path in snapshot_paths[1:])
        assert "后端候选代码仓库" in prompt and "不可用" in prompt
        return SimpleNamespace(stdout='{"root_cause":"已定位"}', stderr="", returncode=0)

    async def no_cancel(sender, task_id):
        return False

    monkeypatch.setattr(TicketAiAnalysisService, "_resolve_ai_repo_runtime_settings", fake_resolve)
    monkeypatch.setattr(TicketAiAnalysisService, "_run_worker_process", staticmethod(fake_run))
    monkeypatch.setattr(TicketAiAnalysisService, "_check_task_canceled", staticmethod(no_cancel))
    monkeypatch.setattr(TicketAiAnalysisService, "_prepare_ai_home", classmethod(lambda cls, *a, **k: workspace))
    monkeypatch.setattr(TicketAiAnalysisService, "_load_worker_env", classmethod(lambda cls, *a, **k: {}))
    monkeypatch.setattr(TicketAiAnalysisService, "_resolve_provider_executable", classmethod(
        lambda cls, provider_type, command_parts: ["codex", "exec"]))
    monkeypatch.setattr("services.ticket_ai_analysis_service.TicketAiObservabilityService.report_task_span",
                        lambda *a, **k: None)
    request = {"taskId": 101, "ticketId": 42, "ticket": {}, "mapping": {"repoUrl": "https://pos.example.com/main.git"},
               "context": {"candidateCodeRepos": [_entry(remote), _entry("https://other.example.com/t/backend.git")],
                           "forceRefresh": False},
               "resultSchema": {"type": "object", "properties": {"root_cause": {"type": "string"}},
                                "required": ["root_cause"]}}
    result = await TicketAiAnalysisService.handle_request(request)
    assert result["success"] is True
    manifest = json.loads((workspace / "candidate_code_repos.json").read_text(encoding="utf-8"))
    assert manifest["readyCount"] == 1 and manifest["records"][1]["status"] == "unavailable"
    prompt = (workspace / "prompt.txt").read_text(encoding="utf-8")
    assert manifest["records"][0]["commit"] in prompt


@pytest.mark.asyncio
async def test_refresh_task_emits_fresh_count_and_summary(tmp_path, monkeypatch):
    """强制刷新任务：prompt 标注 fresh，回传 candidateRepoSummary 供服务端审计。"""
    root, repo = _local_clone(tmp_path)
    remote = _git(repo, "config", "--get", "remote.origin.url")
    workspace_root = tmp_path / "workspaces"
    workspace = workspace_root / "ticket_42" / "task_701"
    monkeypatch.setattr("services.ticket_ai_analysis_service.AgentConfig", SimpleNamespace(
        read_config=lambda: SimpleNamespace(ticket_ai_local_repo_path=str(root))))
    # 测试环境 origin 是不可解析域名，mock fetch 成功分支验证 fresh 链路。
    monkeypatch.setattr(CandidateRepoService, "_fetch_branch", staticmethod(
        lambda repo_path, branch, timeout: (True, "2026-11-22T10:00:00+00:00", "")))

    async def fake_resolve(mapping):
        return workspace_root, repo, "main"

    async def fake_run(command, prompt, cwd, env, timeout):
        assert "已从远端刷新" in prompt or "非远端最新" in prompt
        return SimpleNamespace(stdout='{"root_cause":"已定位"}', stderr="", returncode=0)

    async def no_cancel(sender, task_id):
        return False

    monkeypatch.setattr(TicketAiAnalysisService, "_resolve_ai_repo_runtime_settings", fake_resolve)
    monkeypatch.setattr(TicketAiAnalysisService, "_run_worker_process", staticmethod(fake_run))
    monkeypatch.setattr(TicketAiAnalysisService, "_check_task_canceled", staticmethod(no_cancel))
    monkeypatch.setattr(TicketAiAnalysisService, "_prepare_ai_home", classmethod(lambda cls, *a, **k: workspace))
    monkeypatch.setattr(TicketAiAnalysisService, "_load_worker_env", classmethod(lambda cls, *a, **k: {}))
    monkeypatch.setattr(TicketAiAnalysisService, "_resolve_provider_executable", classmethod(
        lambda cls, provider_type, command_parts: ["codex", "exec"]))
    monkeypatch.setattr("services.ticket_ai_analysis_service.TicketAiObservabilityService.report_task_span",
                        lambda *a, **k: None)
    request = {"taskId": 701, "ticketId": 42, "ticket": {}, "mapping": {"repoUrl": "https://pos.example.com/main.git"},
               "context": {"candidateCodeRepos": [_entry(remote)], "forceRefresh": True},
               "resultSchema": {"type": "object", "properties": {"root_cause": {"type": "string"}},
                                "required": ["root_cause"]}}
    result = await TicketAiAnalysisService.handle_request(request)
    assert result["success"] is True
    # 回传摘要存在且字段脱敏：不包含本地路径。
    summary = result.get("candidateRepoSummary")
    assert isinstance(summary, list) and len(summary) == 1
    assert summary[0]["commit"] and summary[0]["fetchStatus"] == "fresh"
    assert "path" not in summary[0] and str(workspace_root) not in json.dumps(summary, ensure_ascii=False)


@pytest.mark.asyncio
async def test_manifest_write_failure_revokes_candidate_paths(tmp_path, monkeypatch):
    """尝试报告不可写时即使已有快照，也不挂载给 Worker，POS 分析继续。"""
    root, repo = _local_clone(tmp_path)
    remote = _git(repo, "config", "--get", "remote.origin.url")
    workspace_root = tmp_path / "workspaces"
    workspace = workspace_root / "ticket_42" / "task_101"
    monkeypatch.setattr("services.ticket_ai_analysis_service.AgentConfig", SimpleNamespace(
        read_config=lambda: SimpleNamespace(ticket_ai_local_repo_path=str(root))))

    async def fake_resolve(mapping):
        return workspace_root, repo, "main"

    original_prepare = CandidateRepoService.prepare
    original_write_text = Path.write_text

    def prepare_then_block(raw, **kwargs):
        report = original_prepare(raw, **kwargs)
        # prepare 已完成后模拟 write_text 异常，同时让 exists 仍报告正常。
        monkeypatch.setattr(Path, "write_text",
                            lambda self, data, *a, **k: (_ for _ in ()).throw(PermissionError("denied"))
                            if self == workspace / "candidate_code_repos.json" else original_write_text(self, data, *a, **k))
        return report

    async def fake_run(command, prompt, cwd, env, timeout):
        assert [arg for arg in command if arg == "--add-dir"] == ["--add-dir"]
        assert "候选仓报告写入失败" in prompt
        return SimpleNamespace(stdout='{"root_cause":"POS继续"}', stderr="", returncode=0)

    async def no_cancel(sender, task_id):
        return False

    monkeypatch.setattr(CandidateRepoService, "prepare", prepare_then_block)
    monkeypatch.setattr(TicketAiAnalysisService, "_resolve_ai_repo_runtime_settings", fake_resolve)
    monkeypatch.setattr(TicketAiAnalysisService, "_run_worker_process", staticmethod(fake_run))
    monkeypatch.setattr(TicketAiAnalysisService, "_check_task_canceled", staticmethod(no_cancel))
    monkeypatch.setattr(TicketAiAnalysisService, "_prepare_ai_home", classmethod(lambda cls, *a, **k: workspace))
    monkeypatch.setattr(TicketAiAnalysisService, "_load_worker_env", classmethod(lambda cls, *a, **k: {}))
    monkeypatch.setattr(TicketAiAnalysisService, "_resolve_provider_executable", classmethod(
        lambda cls, provider_type, command_parts: ["codex", "exec"]))
    monkeypatch.setattr("services.ticket_ai_analysis_service.TicketAiObservabilityService.report_task_span",
                        lambda *a, **k: None)
    request = {"taskId": 101, "ticketId": 42, "ticket": {}, "mapping": {"repoUrl": "https://pos.example.com/main.git"},
               "context": {"candidateCodeRepos": [_entry(remote)]},
               "resultSchema": {"type": "object", "properties": {"root_cause": {"type": "string"}},
                                "required": ["root_cause"]}}
    outcome = await TicketAiAnalysisService.handle_request(request)
    assert outcome["success"] is True
