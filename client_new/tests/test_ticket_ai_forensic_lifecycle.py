"""真实 handle_request 的取证生命周期集成测试，所有外部 IO 均由本地桩隔离。"""
from __future__ import annotations

import asyncio
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from services import ticket_ai_analysis_service as analysis_module
from services.ticket_ai_analysis_service import TicketAiAnalysisService
from services.ticket_ai_forensic_result_service import TicketAiForensicResultService


_FINDINGS = {"slices": [{"sliceNo": 1, "target": "sample.log", "findings": [
    {"summary": "测试连接超时线索", "file": "sample.log", "lineStart": 4, "lineEnd": 5},
]}]}
_ACK = {"status": "ok", "findingsFile": "findings.json", "findingCount": 1}
_TURN = json.dumps({"type": "turn.completed", "usage": {
    "input_tokens": 21, "output_tokens": 7, "cached_input_tokens": 3,
}})


@pytest.fixture
def lifecycle(tmp_path, monkeypatch):
    """只允许临时目录文件 IO，不读取用户配置，不运行 CLI/git 或访问网络。"""
    root = tmp_path / "workspaces"
    repo = tmp_path / "repository"
    repo.mkdir()
    workspace = root / "ticket_42" / "task_101"
    home = tmp_path / "isolated-codex-home"
    home.mkdir()
    snapshots = SimpleNamespace(
        workspace=workspace, home=home, calls=[], events=[], spans=[], runtime_events=[],
        worker=AsyncMock(), gate_release=Mock(), prepare=Mock(return_value=home),
        env_load=Mock(return_value={"CODEX_HOME": str(home), "LOCAL_TEST_ENV": "preserved"}),
        session_copy=Mock(return_value=(False, [])),
    )

    async def resolve(mapping):
        """跳过真实仓库发现和 git 操作。"""
        return root, repo, "main"

    async def worker(command, prompt, cwd, env, timeout):
        """记录真实主链生成的参数，再执行测试自定义的 Worker 行为。"""
        snapshots.calls.append({"command": command, "prompt": prompt, "cwd": cwd, "env": env})
        return await snapshots.worker(command, prompt, cwd, env, timeout)

    class Runtime:
        """只记录主链任务生命周期；配置改写在独立 runtime 测试中验证。"""
        def __init__(self, codex_home, runtime_config):
            snapshots.runtime_events.append("init")

        def start(self):
            snapshots.runtime_events.append("start")

        def raise_if_failed(self):
            snapshots.runtime_events.append("check")

        def close(self):
            snapshots.runtime_events.append("close")

    async def clear_cancel(task_id):
        """避免任务 finally 导入或调用真实 WebSocket 客户端。"""
        return None

    fake_agent = ModuleType("server.agent_server")
    fake_agent.WebSocketClient = SimpleNamespace(clear_task_cancel_flag=clear_cancel)
    monkeypatch.setitem(sys.modules, "server.agent_server", fake_agent)
    monkeypatch.setattr(analysis_module.AgentConfig, "read_config", Mock(return_value=SimpleNamespace()))
    monkeypatch.setattr(analysis_module, "TicketAiCodexOutputRuntime", Runtime)
    monkeypatch.setattr(TicketAiAnalysisService, "_resolve_ai_repo_runtime_settings", staticmethod(resolve))
    monkeypatch.setattr(TicketAiAnalysisService, "_wait_local_concurrency_slot", AsyncMock(return_value=None))
    monkeypatch.setattr(TicketAiAnalysisService, "_release_local_concurrency_slot", snapshots.gate_release)
    monkeypatch.setattr(TicketAiAnalysisService, "_check_task_canceled", AsyncMock(return_value=False))
    monkeypatch.setattr(TicketAiAnalysisService, "_prepare_ai_home", snapshots.prepare)
    monkeypatch.setattr(TicketAiAnalysisService, "_load_worker_env", snapshots.env_load)
    monkeypatch.setattr(TicketAiAnalysisService, "_copy_session_for_resume", snapshots.session_copy)
    monkeypatch.setattr(TicketAiAnalysisService, "_resolve_provider_executable", Mock(return_value=["codex", "exec"]))
    monkeypatch.setattr(TicketAiAnalysisService, "_run_worker_process", staticmethod(worker))
    monkeypatch.setattr(TicketAiAnalysisService, "_download_archive", AsyncMock(side_effect=AssertionError("禁止真实日志下载")))
    monkeypatch.setattr(analysis_module.BackendLogEvidencePrefetchService, "extract_runtime", Mock(return_value=None))
    monkeypatch.setattr(analysis_module.TicketAiObservabilityService, "report_task_span", lambda *args, **kwargs: snapshots.spans.append(kwargs))
    monkeypatch.setattr(analysis_module.subprocess, "run", Mock(side_effect=AssertionError("禁止真实进程 IO")))
    monkeypatch.setattr(TicketAiAnalysisService, "_last_repair_failure_diag", None)
    snapshots.request = {
        "taskId": 101, "ticketId": 42, "requestType": "ticket_ai_analysis", "command": "analyze",
        "ticket": {"title": "仅本地测试"}, "mapping": {},
        "slicePlan": {"sliceRole": "forensic"},
        "context": {"selectedExecutor": "codex", "sourceLogPull": {"text": "本地测试日志"}},
        "resultSchema": {"type": "object", "properties": {"root_cause": {"type": "string"}}, "required": ["root_cause"]},
    }

    def run():
        """使用同步 pytest 驱动真实 async 入口，不依赖 pytest-asyncio。"""
        async def sender(event):
            snapshots.events.append(event)
        return asyncio.run(TicketAiAnalysisService.handle_request(snapshots.request, sender))

    snapshots.run = run
    return snapshots


def _write_json(path, payload, *, bom=False):
    """把测试产物仅写入 pytest 临时工作区。"""
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8-sig" if bom else "utf-8")


def test_forensic_schema_is_ack_and_bom_findings_are_returned(lifecycle):
    """取证 CLI 使用独立 ack，真实 BOM 线索作为结果返回而非普通分析骨架。"""
    async def worker(command, prompt, cwd, env, timeout):
        schema_path = Path(command[command.index("--output-schema") + 1])
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        assert schema == TicketAiForensicResultService.ack_schema()
        assert "root_cause" not in schema["properties"]
        _write_json(cwd / "findings.json", _FINDINGS, bom=True)
        _write_json(cwd / "result.json", _ACK)
        return SimpleNamespace(returncode=0, stdout=_TURN, stderr="")

    lifecycle.worker.side_effect = worker
    result = lifecycle.run()
    assert result["success"] is True
    assert result["result"]["analysis_result"] == _FINDINGS
    assert result["llm_turns"][0]["outputTokens"] == 7
    assert lifecycle.runtime_events == ["init", "start", "check", "close"]
    assert not (lifecycle.workspace / "analysis.lock").exists()
    lifecycle.gate_release.assert_called_once()


def test_standard_result_skeleton_and_old_findings_are_not_completed_forensic_cache(lifecycle):
    """普通 result 骨架与上次残留线索不能被当成本次取证已完成。"""
    _write_json(lifecycle.workspace / "result.json", {"root_cause": "旧分析骨架"})
    _write_json(lifecycle.workspace / "findings.json", _FINDINGS)

    async def worker(command, prompt, cwd, env, timeout):
        assert not (cwd / "findings.json").exists()
        assert (cwd / "findings.previous.json").exists()
        _write_json(cwd / "result.json", {"root_cause": "仍然只是普通分析"})
        return SimpleNamespace(returncode=0, stdout=_TURN, stderr="")

    lifecycle.worker.side_effect = worker
    result = lifecycle.run()
    assert result["success"] is False
    assert result["error_code"] == "AI_SLICE_FINDINGS_MISSING"
    assert not result.get("cache_hit")
    assert len(lifecycle.calls) == 1
    assert result["llm_turns"][0]["inputTokens"] == 21


@pytest.mark.parametrize("content, expected", [
    (None, "AI_SLICE_FINDINGS_MISSING"),
    (b"\xff\xfe", "AI_SLICE_FINDINGS_UNREADABLE"),
    (b'{"slices":[', "AI_SLICE_FINDINGS_JSON_INVALID"),
    (b'{"slices":[{"findings":[{}]}]}', "AI_SLICE_FINDINGS_INVALID"),
])
def test_findings_failure_keeps_actual_error_code_and_llm_turns(lifecycle, content, expected):
    """主链不把缺失、编码、截断和结构错误混成普通 schema 错误，也保留消耗。"""
    async def worker(command, prompt, cwd, env, timeout):
        _write_json(cwd / "result.json", _ACK)
        if content is not None:
            (cwd / "findings.json").write_bytes(content)
        return SimpleNamespace(returncode=0, stdout=_TURN, stderr="")

    lifecycle.worker.side_effect = worker
    result = lifecycle.run()
    assert result["success"] is False
    assert result["error_code"] == expected
    assert result["diagnostics"][0]["code"] == expected
    assert result["llm_turns"] == [{"turnIndex": 1, "inputTokens": 21, "cachedInputTokens": 3, "outputTokens": 7}]
    assert result["token_usage"]["output_tokens"] == 7
    assert lifecycle.spans[-1]["error_code"] == expected
    lifecycle.gate_release.assert_called_once()


def test_worker_provider_failure_takes_priority_over_missing_findings(lifecycle):
    """Worker 非零退出按真实 Provider 错误报告，不误报缺少取证文件。"""
    lifecycle.worker.return_value = SimpleNamespace(
        returncode=1, stdout=_TURN + '\n{"type":"turn.failed","error":{"message":"429 Too Many Requests"}}', stderr="",
    )
    result = lifecycle.run()
    assert result["success"] is False
    assert result["error_code"] == "AI_PROVIDER_QUOTA_EXCEEDED"
    assert result["llm_turns"][0]["outputTokens"] == 7
    assert result["worker_exit_code"] == 1


def test_ack_and_bom_findings_restore_completed_cache_without_worker(lifecycle):
    """完成缓存必须同时具有 ack 与有效线索，并恢复历史 token 而不新增轮次。"""
    _write_json(lifecycle.workspace / "result.json", _ACK)
    _write_json(lifecycle.workspace / "findings.json", _FINDINGS, bom=True)
    (lifecycle.workspace / "worker.stdout.txt").write_text(_TURN, encoding="utf-8")
    result = lifecycle.run()
    assert result["success"] is True
    assert result["cache_hit"] is True
    assert result["result"]["analysis_result"] == _FINDINGS
    assert result["result"]["command_line"] == "cached:findings.json"
    assert Path(result["result"]["result_path"]).name == "findings.json"
    assert result["token_usage"]["output_tokens"] == 7
    assert "llm_turns" not in result
    lifecycle.worker.assert_not_awaited()
    lifecycle.prepare.assert_not_called()
    assert lifecycle.runtime_events == []
    lifecycle.gate_release.assert_called_once()


def test_forensic_repair_resumes_with_existing_env_and_runtime(lifecycle):
    """真实补救编排复用首轮环境和代理，不重新 prepare，也不要求普通分析结果。"""
    lifecycle.session_copy.return_value = (True, ["resume", "local-session"])

    async def worker(command, prompt, cwd, env, timeout):
        if len(lifecycle.calls) == 1:
            # 取证轮首轮可以只写 findings；ack 缺失时仍应进入 forensic resume 修复。
            return SimpleNamespace(returncode=0, stdout=_TURN, stderr="")
        else:
            assert command[-2:] == ["resume", "local-session"]
            assert env is lifecycle.calls[0]["env"]
            assert "findings.json" in prompt and "取证" in prompt
            assert '"findingCount"' in prompt
            _write_json(cwd / "findings.json", _FINDINGS, bom=True)
            _write_json(cwd / "result.json", _ACK)
        return SimpleNamespace(returncode=0, stdout=_TURN, stderr="")

    lifecycle.worker.side_effect = worker
    result = lifecycle.run()
    assert result["success"] is True
    assert result["result"]["analysis_result"] == _FINDINGS
    assert len(lifecycle.calls) == 2
    assert lifecycle.prepare.call_count == 1
    assert lifecycle.env_load.call_count == 1
    assert lifecycle.runtime_events == ["init", "start", "check", "check", "close"]
    assert (lifecycle.workspace / "worker.attempt1.stdout.txt").read_text(encoding="utf-8") == _TURN
    lifecycle.session_copy.assert_called_once_with(lifecycle.workspace, "codex", str(lifecycle.workspace))


def test_explicit_forensic_resume_uses_ack_contract_and_current_task_workspace(lifecycle):
    """显式续跑先恢复指定会话，仍写当前任务线索且不要求标准分析字段。"""
    lifecycle.request.update({"resume": True, "resumeFromWorkspacePath": str(lifecycle.home)})
    lifecycle.session_copy.return_value = (True, ["resume", "previous-local-session"])

    async def worker(command, prompt, cwd, env, timeout):
        assert command[-2:] == ["resume", "previous-local-session"]
        assert cwd == lifecycle.workspace
        schema = json.loads((cwd / "result.schema.json").read_text(encoding="utf-8"))
        assert schema == TicketAiForensicResultService.ack_schema()
        _write_json(cwd / "findings.json", _FINDINGS, bom=True)
        _write_json(cwd / "result.json", _ACK)
        return SimpleNamespace(returncode=0, stdout=_TURN, stderr="")

    lifecycle.worker.side_effect = worker
    result = lifecycle.run()
    assert result["success"] is True
    assert result["result"]["analysis_result"] == _FINDINGS
    lifecycle.session_copy.assert_called_once_with(lifecycle.workspace, "codex", str(lifecycle.home))
    assert lifecycle.runtime_events[-1] == "close"


@pytest.mark.parametrize("phase", ["first", "resume", "close"])
def test_proxy_failure_keeps_audit_and_always_releases_task_lock(lifecycle, monkeypatch, phase):
    """代理传输或配置恢复失败不能丢轮次、跳过心跳/锁及并发槽位清理。"""
    class FailingRuntime:
        """模拟首轮、补救轮或最后关闭时才发生的代理错误。"""

        def __init__(self, *args):
            self.checks = 0

        def start(self):
            """无需真实网络。"""

        def raise_if_failed(self):
            """指定轮次产生传输失败。"""
            self.checks += 1
            if (phase == "first" and self.checks == 1) or (phase == "resume" and self.checks == 2):
                raise analysis_module.TicketAiOutputProxyError("本地测试代理传输失败")

        def close(self):
            """模拟配置恢复失败，主链仍必须清理锁。"""
            if phase == "close":
                raise analysis_module.TicketAiOutputProxyError("本地测试配置恢复失败")

    monkeypatch.setattr(analysis_module, "TicketAiCodexOutputRuntime", FailingRuntime)
    lifecycle.session_copy.return_value = (True, ["resume", "local-session"])

    async def worker(command, prompt, cwd, env, timeout):
        """resume 用不同的用量事件证明第二轮已先落盘再报告失败。"""
        if phase != "resume":
            _write_json(cwd / "findings.json", _FINDINGS)
        event = _TURN if len(lifecycle.calls) == 1 else json.dumps({
            "type": "turn.completed", "usage": {"input_tokens": 32, "output_tokens": 11},
        })
        return SimpleNamespace(returncode=0, stdout=event, stderr="")

    lifecycle.worker.side_effect = worker
    result = lifecycle.run()
    assert result["success"] is False
    assert result["error_code"] == "AI_OUTPUT_LIMIT_PROXY_ERROR"
    assert result["llm_turns"][0]["outputTokens"] == 7
    if phase == "resume":
        assert len(result["llm_turns"]) == 2
        assert result["llm_turns"][1]["outputTokens"] == 11
        assert result["token_usage"]["output_tokens"] == 18
        assert '"output_tokens": 11' in (lifecycle.workspace / "worker.stdout.txt").read_text(encoding="utf-8")
    assert not (lifecycle.workspace / "analysis.lock").exists()
    lifecycle.gate_release.assert_called_once()
