import asyncio
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import patch

from modules.ticket.entity.do.ticket_diag_config_do import TicketDiagConfigEntry
from modules.ticket.service.ai.ticket_ai_analysis_service import TicketAiAnalysisService
from modules.ticket.service.diag_config.ticket_diag_code_repo_service import TicketDiagCodeRepoService
from modules.ticket.service.diag_config.ticket_diag_config_prompt_service import (
    PROMPT_BUDGET_CHARS,
    TicketDiagConfigPromptService,
)
from modules.ticket.util.ticket_code_repo_identity_util import normalize_git_repo_identity


def test_repo_identity_accepts_http_and_git_ssh_equivalence():
    """SSH/HTTP 地址应归于同一仓库身份，不能把含凭据地址下发 Agent。"""
    identity = normalize_git_repo_identity("git@gitlab.example.com:group/backend.git")
    assert identity == normalize_git_repo_identity("https://gitlab.example.com/group/backend")
    assert identity == normalize_git_repo_identity("ssh://git@gitlab.example.com/group/backend.git")
    assert normalize_git_repo_identity("https://user:secret@gitlab.example.com/group/backend") == ""
    assert normalize_git_repo_identity("file:///tmp/repo") == ""
    assert normalize_git_repo_identity("https://gitlab.example.com/group/../backend") == ""


def test_candidate_repos_skip_main_invalid_and_duplicate():
    """仓库清单只包含当前作用域内生效且不同于 POS 主仓的有效候选。"""
    entries = [
        {
            "entryId": "1", "resourceType": "code_repo", "title": "POS",
            "content": {"repoUrl": "git@code.example.com:pos/main.git"},
        },
        {
            "entryId": "2", "resourceType": "code_repo", "title": "后端",
            "content": {
                "repoUrl": "https://code.example.com/backend/api.git", "appCode": "api",
                "purpose": "订单查询", "defaultBranch": "main",
            },
        },
        {
            "entryId": "3", "resourceType": "code_repo", "title": "重复",
            "content": {"repoUrl": "git@code.example.com:backend/api.git"},
        },
        {"entryId": "4", "resourceType": "code_repo", "title": "旧卡", "content": {"description": "无仓库地址"}},
        {"entryId": "5", "resourceType": "backend_app", "title": "应用", "content": {"repoUrl": "https://code.example.com/other/app.git"}},
    ]
    resources = [
        TicketDiagConfigEntry(
            entry_id=int(entry["entryId"]), resource_type=entry["resourceType"],
            title=entry["title"], content=json.dumps(entry["content"], ensure_ascii=False),
        )
        for entry in entries
    ]
    candidates = TicketDiagCodeRepoService.select_candidates(
        resources, primary_repo_url="http://code.example.com/pos/main.git"
    )
    assert [item.to_agent_payload() for item in candidates] == [{
        "repoUrl": "https://code.example.com/backend/api.git",
        "appCode": "api",
        "purpose": "订单查询",
        "defaultBranch": "main",
        "title": "后端",
        "entryId": "2",
    }]


def test_candidate_repos_keep_legacy_description_and_cap_count():
    """旧仓库卡的说明可作为用途，下发数量受服务端上限保护。"""
    entries = [
        {
            "entryId": str(index),
            "resourceType": "code_repo",
            "title": f"仓库{index}",
            "content": {"repo_url": f"https://code.example.com/group/repo-{index}.git", "description": "后端服务"},
        }
        for index in range(105)
    ]
    resources = [
        TicketDiagConfigEntry(
            entry_id=int(entry["entryId"]), resource_type=entry["resourceType"],
            title=entry["title"], content=json.dumps(entry["content"], ensure_ascii=False),
        )
        for entry in entries
    ]
    candidates = TicketDiagCodeRepoService.select_candidates(resources, primary_repo_url="")
    assert len(candidates) == 100
    assert candidates[0].purpose == "后端服务"


def test_candidate_repos_are_snapshotted_and_restored_without_new_database_read():
    """任务重试沿用创建时允许的候选清单，而非重新读取变更后的资源卡。"""
    original = [{
        "repoUrl": "https://code.example.com/group/backend.git", "appCode": "backend",
        "purpose": "订单", "defaultBranch": "main", "title": "后端", "entryId": "42",
    }]
    snapshot = TicketAiAnalysisService._build_task_context_snapshot({
        "ticket": {"ticketId": "1"}, "mapping": {}, "candidateCodeRepos": original,
    })
    assert snapshot["candidateCodeRepos"] == original
    with TemporaryDirectory() as tmp_dir:
        task = SimpleNamespace(analysis_context=snapshot, ticket_id=1, source_log_pull_record_id=None)
        with patch.object(TicketAiAnalysisService, "_build_context_payload", return_value={"ticket": {}}), patch.object(
            TicketAiAnalysisService, "_resolve_log_pull_record", return_value=None
        ):
            recovered = TicketAiAnalysisService._load_workspace_context_payload(
                None, task, SimpleNamespace(ticket_id=1), SimpleNamespace(mapping_id=1), Path(tmp_dir)
            )
    assert recovered["candidateCodeRepos"] == original


def test_candidate_lookup_failure_keeps_pos_main_analysis_available():
    """后端候选配置库异常只是可选数据源失败，不阻断主仓任务创建。"""
    with patch.object(TicketDiagCodeRepoService, "list_candidates_sync", side_effect=RuntimeError("临时配置故障")):
        result = TicketDiagCodeRepoService.list_candidates_safe_sync(
            None, project_id=1, module_code="pos", primary_repo_url="https://code.example.com/pos.git"
        )
    assert result == []

    async def run_async():
        """异步创建使用相同的非阻断语义。"""
        with patch.object(TicketDiagCodeRepoService, "list_candidates_async", side_effect=RuntimeError("临时配置故障")):
            return await TicketDiagCodeRepoService.list_candidates_safe_async(
                None, project_id=1, module_code="pos", primary_repo_url="https://code.example.com/pos.git"
            )

    assert asyncio.run(run_async()) == []


def test_playbook_keeps_step_when_other_resource_facts_exceed_budget():
    """大量事实卡不得把排查手册挤出诊断 prompt，输出仍守总字符预算。"""
    resources = [
        {"resourceType": "backend_app", "title": f"应用-{index}", "content": {"description": "业务说明" * 80}}
        for index in range(45)
    ]
    resources.append({
        "resourceType": "playbook", "title": "TID跨系统排查", "content": {
            "appliesTo": "促销与礼券异常", "steps": [{"title": "提取 TID", "detail": "从日志查交易流水"}],
        },
    })
    text = TicketDiagConfigPromptService._render_resource_section(resources)
    assert "提取 TID" in text
    assert len(text) <= PROMPT_BUDGET_CHARS
