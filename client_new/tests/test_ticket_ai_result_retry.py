"""Agent 端补救重试（结果不可解析后 resume 纠错一轮）的回归测试。

背景：工单 INC00002000624N 分析中 deepseek-v4-flash 在字符串值内输出
未转义双引号导致解析失败（AI_WORKER_RESULT_INVALID）。除升级解析修复
算法外，Agent 端增加自动补救重试：保留首次现场后 resume 同一会话发送
纠错指令再执行一轮，成功则合并 token 走正常成功链路。
"""

from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace

import pytest

from services.ticket_ai_analysis_service import TicketAiAnalysisService


def _base_kwargs(tmp_path: Path, task_id: int = 1001) -> dict:
    """构造补救重试的最小入参集合。"""
    workspace = tmp_path / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    return {
        "event_sender": None,
        "req_data": {"taskId": task_id, "requestType": 6, "command": "run_ticket_ai_analysis"},
        "context_payload": {"selectedAiProviderCode": "openai_com"},
        "provider_type": "codex",
        "provider_env_overrides": {},
        "provider_code": "openai_com",
        "worker_model": "deepseek-v4-flash-0731",
        "workspace_dir": workspace,
        "result_file": workspace / "result.json",
        "schema_payload": {"type": "object"},
        "timeout_sec": 60,
        "task_started_ns": 0,
        "submitted_by_name": "tester",
        "selected_worker_model": "deepseek-v4-flash-0731",
        "ticket_id": 42,
    }


@pytest.mark.asyncio
async def test_retry_returns_none_when_first_result_text_empty(tmp_path):
    """首次连结果文本都没有时不做补救重试，直接放弃。"""
    kwargs = _base_kwargs(tmp_path)
    # result.json 不存在 → 结果文本为空
    outcome = await TicketAiAnalysisService._retry_worker_after_unparseable_result(**kwargs)
    assert outcome is None


@pytest.mark.asyncio
async def test_retry_preserves_first_attempt_files_and_returns_none_on_failed_retry(tmp_path, monkeypatch):
    """重试仍失败时返回 None，且首次现场被转存为 attempt1 文件。"""
    kwargs = _base_kwargs(tmp_path)
    workspace: Path = kwargs["workspace_dir"]
    result_file: Path = kwargs["result_file"]
    result_file.write_text('{"broken": "x {"k": "v"} y"}', encoding="utf-8")
    (workspace / "worker.stdout.txt").write_text("first-stdout", encoding="utf-8")
    (workspace / "worker.stderr.txt").write_text("first-stderr", encoding="utf-8")

    monkeypatch.setattr(
        TicketAiAnalysisService,
        "_copy_session_for_resume",
        classmethod(lambda cls, workspace_dir, provider_type, source: (True, ["--resume"])),
    )
    monkeypatch.setattr(
        TicketAiAnalysisService,
        "_prepare_ai_home",
        classmethod(
            lambda cls, workspace_dir, provider_type, overrides=None, runtime_config=None,
            mcp_config=None, worker_model=None: workspace_dir / ".ai_home"
        ),
    )
    monkeypatch.setattr(
        TicketAiAnalysisService,
        "_load_worker_env",
        classmethod(lambda cls, ai_home, provider_type, overrides=None: {}),
    )

    async def fake_run_worker_process(*args, **kwargs):
        return SimpleNamespace(returncode=0, stdout="retry-stdout", stderr="")

    monkeypatch.setattr(TicketAiAnalysisService, "_run_worker_process", staticmethod(fake_run_worker_process))
    # 重试后结果仍是"json-repair 也救不回"的残缺 JSON（截断无闭合花括号）
    result_file.write_text('{"still": "broken no closing brace', encoding="utf-8")

    async def fake_check_canceled(event_sender, task_id):
        return False

    monkeypatch.setattr(TicketAiAnalysisService, "_check_task_canceled", staticmethod(fake_check_canceled))

    outcome = await TicketAiAnalysisService._retry_worker_after_unparseable_result(**kwargs)
    assert outcome is None
    # 首次现场已转存（attempt1 文件在转存时生成，之后 result.json 被重写不影响）
    assert (workspace / "worker.attempt1.stdout.txt").read_text(encoding="utf-8") == "first-stdout"
    assert (workspace / "worker.attempt1.stderr.txt").read_text(encoding="utf-8") == "first-stderr"


@pytest.mark.asyncio
async def test_retry_success_returns_success_payload_with_merged_token(tmp_path, monkeypatch):
    """重试解析成功时返回成功响应，命令行含 resume 标志并携带 token。"""
    kwargs = _base_kwargs(tmp_path)
    workspace: Path = kwargs["workspace_dir"]
    result_file: Path = kwargs["result_file"]
    result_file.write_text('{"broken": true}', encoding="utf-8")
    good_result = json.dumps(
        {"ticket_id": 42, "root_cause": "修复成功", "analysis_summary": "ok"},
        ensure_ascii=False,
    )

    monkeypatch.setattr(
        TicketAiAnalysisService,
        "_copy_session_for_resume",
        classmethod(lambda cls, workspace_dir, provider_type, source: (True, ["--resume"])),
    )
    monkeypatch.setattr(
        TicketAiAnalysisService,
        "_prepare_ai_home",
        classmethod(
            lambda cls, workspace_dir, provider_type, overrides=None, runtime_config=None,
            mcp_config=None, worker_model=None: workspace_dir / ".ai_home"
        ),
    )
    monkeypatch.setattr(
        TicketAiAnalysisService,
        "_load_worker_env",
        classmethod(lambda cls, ai_home, provider_type, overrides=None: {}),
    )
    captured_command: dict[str, list[str]] = {}

    def fake_build_worker_command(cls, **kwargs):
        captured_command["value"] = ["codex", "exec"]
        return ["codex", "exec"]

    monkeypatch.setattr(TicketAiAnalysisService, "_build_worker_command", classmethod(fake_build_worker_command))

    async def fake_run_worker_process(command, prompt, cwd, env, timeout):
        captured_command["value"] = command
        # 验证纠错指令包含转义要求
        assert "转义" in prompt
        result_file.write_text(good_result, encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout="retry-ok", stderr="")

    monkeypatch.setattr(TicketAiAnalysisService, "_run_worker_process", staticmethod(fake_run_worker_process))

    async def fake_check_canceled(event_sender, task_id):
        return False

    monkeypatch.setattr(TicketAiAnalysisService, "_check_task_canceled", staticmethod(fake_check_canceled))
    monkeypatch.setattr(
        TicketAiAnalysisService,
        "_parse_failure_token_usage",
        classmethod(lambda cls, **kwargs: {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}),
    )
    monkeypatch.setattr(
        "services.ticket_ai_analysis_service.TicketAiObservabilityService",
        SimpleNamespace(report_task_span=lambda *a, **k: None),
    )

    outcome = await TicketAiAnalysisService._retry_worker_after_unparseable_result(**kwargs)
    assert outcome is not None
    assert outcome["success"] is True
    assert outcome["status"] == "success"
    assert outcome["repaired_retry"] is True
    assert outcome["token_usage"] == {"input_tokens": 10, "output_tokens": 5, "total_tokens": 15}
    assert outcome["result"]["analysis_result"]["root_cause"] == "修复成功"
    assert "--resume" in outcome["result"]["command_line"]


@pytest.mark.asyncio
async def test_retry_returns_none_when_provider_not_support_resume(tmp_path, monkeypatch):
    """Provider 不支持 resume（resume_flag 缺失）时跳过补救，不做任何执行。"""
    kwargs = _base_kwargs(tmp_path)
    kwargs["provider_type"] = "unknown_provider"
    workspace: Path = kwargs["workspace_dir"]
    (workspace / "result.json").write_text('{"broken": true}', encoding="utf-8")

    def fail_copy(*args, **kwargs):
        raise AssertionError("不应触发 resume 复制")

    monkeypatch.setattr(TicketAiAnalysisService, "_copy_session_for_resume", classmethod(fail_copy))
    outcome = await TicketAiAnalysisService._retry_worker_after_unparseable_result(**kwargs)
    assert outcome is None


@pytest.mark.asyncio
async def test_codex_resume_uses_subcommand_position(tmp_path, monkeypatch):
    """codex 0.149+ resume 为子命令形态：`resume <id>` 必须插在 exec 之后，
    不能追加到命令尾部（旧版 --resume 旗标会报 unexpected argument 秒退，
    工单 INC00002281389 补救重试失效的根因）。"""
    kwargs = _base_kwargs(tmp_path)
    kwargs["provider_type"] = "codex"
    result_file: Path = kwargs["result_file"]
    result_file.write_text('{"broken": true}', encoding="utf-8")
    good_result = json.dumps({"ticket_id": 42, "root_cause": "ok"}, ensure_ascii=False)

    # codex 分支返回子命令形态 resume 参数（resume_flag + session_id）
    monkeypatch.setattr(
        TicketAiAnalysisService,
        "_copy_session_for_resume",
        classmethod(lambda cls, workspace_dir, provider_type, source: (True, ["resume", "abc-123"])),
    )
    monkeypatch.setattr(
        TicketAiAnalysisService,
        "_prepare_ai_home",
        classmethod(
            lambda cls, workspace_dir, provider_type, overrides=None, runtime_config=None,
            mcp_config=None, worker_model=None: workspace_dir / ".ai_home"
        ),
    )
    monkeypatch.setattr(
        TicketAiAnalysisService,
        "_load_worker_env",
        classmethod(lambda cls, ai_home, provider_type, overrides=None: {}),
    )
    captured: dict[str, list[str]] = {}

    def fake_build_worker_command(cls, **kwargs):
        # 模拟真实构建结果：exec 之后还有一堆参数
        return ["codex", "exec", "-C", "ws", "--output-schema", "s.json"]

    monkeypatch.setattr(TicketAiAnalysisService, "_build_worker_command", classmethod(fake_build_worker_command))

    async def fake_run_worker_process(command, prompt, cwd, env, timeout):
        captured["command"] = command
        result_file.write_text(good_result, encoding="utf-8")
        return SimpleNamespace(returncode=0, stdout="retry-ok", stderr="")

    monkeypatch.setattr(TicketAiAnalysisService, "_run_worker_process", staticmethod(fake_run_worker_process))

    async def fake_check_canceled(event_sender, task_id):
        return False

    monkeypatch.setattr(TicketAiAnalysisService, "_check_task_canceled", staticmethod(fake_check_canceled))
    monkeypatch.setattr(
        TicketAiAnalysisService,
        "_parse_failure_token_usage",
        classmethod(lambda cls, **kwargs: {"input_tokens": 1, "output_tokens": 1, "total_tokens": 2}),
    )
    monkeypatch.setattr(
        "services.ticket_ai_analysis_service.TicketAiObservabilityService",
        SimpleNamespace(report_task_span=lambda *a, **k: None),
    )

    outcome = await TicketAiAnalysisService._retry_worker_after_unparseable_result(**kwargs)
    assert outcome is not None and outcome["success"] is True
    command = captured["command"]
    # resume 子命令紧跟 exec 之后，session_id 随后，其余参数保持相对顺序
    assert command[0:3] == ["codex", "exec", "resume"]
    assert command[3] == "abc-123"
    assert command[4:6] == ["-C", "ws"]


def test_find_latest_codex_session_id_from_rollout_filename(tmp_path):
    """从 .codex_home/sessions 的 rollout 文件提取最新会话 UUID
    （优先读首行 session_meta.session_id）。"""
    import json as _json
    import time

    sessions_dir = tmp_path / ".codex_home" / "sessions" / "2026" / "11" / "17"
    sessions_dir.mkdir(parents=True)
    expected_id = "aaaa1111-7ce3-7893-ba45-80f4913ade6e"
    old_file = sessions_dir / "rollout-2026-11-17T10-00-00-11111111-2222-3333-4444-555555555555.jsonl"
    new_file = sessions_dir / f"rollout-2026-11-17T16-41-55-{expected_id}.jsonl"
    old_file.write_text("{}", encoding="utf-8")
    # 首行写 session_meta，与 codex 真实 rollout 文件一致
    new_file.write_text(
        _json.dumps(
            {"timestamp": "2026-11-17T08:41:55.750Z", "type": "session_meta",
             "payload": {"session_id": expected_id}},
            ensure_ascii=False,
        )
        + "\n",
        encoding="utf-8",
    )
    # 保证 mtime 有差异
    import os

    os.utime(old_file, (time.time() - 3600, time.time() - 3600))

    session_id = TicketAiAnalysisService._find_latest_codex_session_id(tmp_path / ".codex_home")
    assert session_id == expected_id


def test_find_latest_codex_session_id_falls_back_to_filename_uuid(tmp_path):
    """首行损坏时退化为文件名尾部 5 段拼合提取 UUID。"""
    sessions_dir = tmp_path / ".codex_home" / "sessions" / "2026" / "11" / "17"
    sessions_dir.mkdir(parents=True)
    rollout = sessions_dir / "rollout-2026-11-17T16-41-55-01a1e8ab-7ce3-7893-ba45-80f4913ade6e.jsonl"
    rollout.write_text("not-json-at-all", encoding="utf-8")

    session_id = TicketAiAnalysisService._find_latest_codex_session_id(tmp_path / ".codex_home")
    assert session_id == "01a1e8ab-7ce3-7893-ba45-80f4913ade6e"


def test_find_latest_codex_session_id_missing_dir_returns_none(tmp_path):
    """无 sessions 目录时返回 None（触发跳过 resume 而非执行残缺命令）。"""
    assert TicketAiAnalysisService._find_latest_codex_session_id(tmp_path / ".codex_home") is None


def test_build_repair_prompt_schema_violation_lists_fields():
    """schema 违规场景：纠错指令应包含具体违规字段清单与数组修正要求。"""
    schema = {
        "type": "object",
        "properties": {
            "risk_items": {"type": "array", "items": {"type": "string"}},
            "next_steps": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["risk_items", "next_steps"],
    }
    # 模拟 INC00002281389 现场：两个字段都是 string
    result_text = json.dumps(
        {"risk_items": "1. 风险一 2. 风险二", "next_steps": "1. 步骤一 2. 步骤二"},
        ensure_ascii=False,
    )

    prompt = TicketAiAnalysisService._build_worker_repair_prompt(result_text, schema)

    # 指令包含违规清单和 array 修正处方
    assert "risk_items" in prompt and "next_steps" in prompt
    assert "array" in prompt
    assert "schema" in prompt
    # 不再是写死的双引号话术开头
    assert not prompt.startswith("你上一轮的最终输出不是合法 JSON")


def test_build_repair_prompt_unparseable_keeps_escape_guidance():
    """解析层失败（JSON 语法坏）场景：沿用转义约束文案。"""
    prompt = TicketAiAnalysisService._build_worker_repair_prompt('{"broken": ', None)

    assert "未转义的英文双引号" in prompt
    assert "schema" in prompt
