"""后端日志证据预拉取单测（不触网：参数提取/索引生成/摘要落盘，探查调用打桩）。"""

import json
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.backend_log_evidence_prefetch import (
    BackendLogEvidencePrefetchService,
    EVIDENCE_ROOT,
    INDEX_FILE_NAME,
)

_RUNTIME = {
    "endpoints": {"enumBaseUrl": "https://enum.example.com/api", "terminalWsBaseUrl": "wss://term.example.com"},
    "credential": {"cookie": "c=1"},
    "enumParams": {"versionType": "V1", "groups": ["g1"]},
    "logBase": "/logs",
    "apps": [{"appCode": "app-a", "defaultCandidate": True}],
}


# ---------- extract_runtime ----------

def test_extract_runtime_full_payload():
    req = {
        "backendLogTid": " abc.1.17936739618533 ",
        "providerEnv": {"LOG_PROBE_RUNTIME": json.dumps(_RUNTIME)},
    }
    params = BackendLogEvidencePrefetchService.extract_runtime(req)
    assert params["tid"] == "abc.1.17936739618533"
    assert params["runtime"]["logBase"] == "/logs"


def test_extract_runtime_missing_tid():
    req = {"providerEnv": {"LOG_PROBE_RUNTIME": json.dumps(_RUNTIME)}}
    assert BackendLogEvidencePrefetchService.extract_runtime(req) is None


def test_extract_runtime_missing_env():
    req = {"backendLogTid": "abc.1.17936739618533"}
    assert BackendLogEvidencePrefetchService.extract_runtime(req) is None


def test_extract_runtime_bad_json():
    req = {"backendLogTid": "abc.1.17936739618533", "providerEnv": {"LOG_PROBE_RUNTIME": "{bad"}}
    assert BackendLogEvidencePrefetchService.extract_runtime(req) is None


# ---------- run_prefetch（探查打桩） ----------

class _FakeResult:
    def __init__(self, ok, pods, skipped=None, total_lines=0, total_bytes=0, elapsed=1):
        self.ok = ok
        self.pods = pods
        self.skippedApps = skipped or []
        self.totalLines = total_lines
        self.totalBytes = total_bytes
        self.truncated = False
        self.elapsedMs = elapsed


def test_run_prefetch_success_writes_index(tmp_path, monkeypatch):
    from services.backend_log_probe import probe_service as ps

    pods = [{"app": "app-a", "lines": 12, "bytes": 100, "contentFile": "evidence\\backend_logs\\app-a\\tid-x.log"}]
    monkeypatch.setattr(
        ps.BackendLogProbeService, "fetch",
        classmethod(lambda cls, tid, evidence_dir=None: _FakeResult(True, pods, total_lines=12, total_bytes=100)),
    )
    runtime = json.loads(json.dumps(_RUNTIME))
    summary = BackendLogEvidencePrefetchService.run_prefetch(tmp_path, "abc.1.17936739618533", runtime)
    assert summary is not None
    assert summary["apps"] == ["app-a"]
    assert summary["totalLines"] == 12
    # 凭证用后即弃：runtime 中 credential 被清空
    assert "credential" not in runtime
    index_file = tmp_path / EVIDENCE_ROOT / "backend_logs" / INDEX_FILE_NAME
    assert index_file.exists()
    content = index_file.read_text(encoding="utf-8")
    assert "abc.1.17936739618533" in content
    assert "tid-x.log" in content


def test_run_prefetch_no_hit_returns_none(tmp_path, monkeypatch):
    from services.backend_log_probe import probe_service as ps

    monkeypatch.setattr(
        ps.BackendLogProbeService, "fetch",
        classmethod(lambda cls, tid, evidence_dir=None: _FakeResult(False, [])),
    )
    summary = BackendLogEvidencePrefetchService.run_prefetch(tmp_path, "abc.1.17936739618533", dict(_RUNTIME))
    assert summary is None


def test_run_prefetch_failure_is_bypass(tmp_path, monkeypatch):
    from services.backend_log_probe import probe_service as ps

    def _boom(cls, tid, evidence_dir=None):
        raise ps.BackendLogProbeNetworkError("network down")

    monkeypatch.setattr(ps.BackendLogProbeService, "fetch", classmethod(_boom))
    summary = BackendLogEvidencePrefetchService.run_prefetch(tmp_path, "abc.1.17936739618533", dict(_RUNTIME))
    assert summary is None  # 旁路：不抛异常，返回 None


def test_run_prefetch_index_lists_skipped_apps(tmp_path, monkeypatch):
    from services.backend_log_probe import probe_service as ps

    pods = [{"app": "app-a", "lines": 5, "bytes": 50, "contentFile": "evidence/backend_logs/app-a/tid-x.log"}]
    skipped = [{"app": "app-b", "reason": "enum failed: credential 401"}]
    monkeypatch.setattr(
        ps.BackendLogProbeService, "fetch",
        classmethod(lambda cls, tid, evidence_dir=None: _FakeResult(True, pods, skipped=skipped,
                                                                   total_lines=5, total_bytes=50)),
    )
    summary = BackendLogEvidencePrefetchService.run_prefetch(tmp_path, "abc.1.17936739618533", dict(_RUNTIME))
    assert summary is not None
    content = (tmp_path / EVIDENCE_ROOT / "backend_logs" / INDEX_FILE_NAME).read_text(encoding="utf-8")
    assert "app-b" in content and "401" in content
    assert "请勿臆断" in content
