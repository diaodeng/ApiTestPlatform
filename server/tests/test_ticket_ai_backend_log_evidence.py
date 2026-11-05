"""后端日志取证准备服务单测（不触网：tid 提取/配置读取/提示词段/旁路语义）。"""

import json
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[0]))

from modules.ticket.service.ai.ticket_ai_backend_log_evidence_service import (
    TicketAiBackendLogEvidenceService,
)

# ---------- extract_tid ----------


def test_extract_tid_from_title():
    ticket = SimpleNamespace(title="POS 报错 tid=abcdef0123456789.128.17936739618533 无法支付", description="")
    tid = TicketAiBackendLogEvidenceService.extract_tid(ticket, {})
    assert tid == "abcdef0123456789.128.17936739618533"


def test_extract_tid_from_description_traceid_json():
    ticket = SimpleNamespace(title="支付失败", description='后端返回 {"traceId":"76e78c566b5347ff.128.17936739618533"}')
    tid = TicketAiBackendLogEvidenceService.extract_tid(ticket, {})
    assert tid == "76e78c566b5347ff.128.17936739618533"


def test_extract_tid_14_digit_tail():
    # 设备端末段 14 位（毫秒+序号）
    ticket = SimpleNamespace(title="tid abcdef01.12.17936739618533", description="")
    assert TicketAiBackendLogEvidenceService.extract_tid(ticket, {}) == "abcdef01.12.17936739618533"


def test_extract_tid_from_log_pull_hints():
    ticket = SimpleNamespace(
        title="POS 异常",
        description="",
        extra_data={"log_pull_hints": {"traceId": "aa11bb22.5.17936739618533"}},
    )
    assert TicketAiBackendLogEvidenceService.extract_tid(ticket, {}) == "aa11bb22.5.17936739618533"


def test_extract_tid_no_match():
    ticket = SimpleNamespace(title="普通工单，无 trace 标识", description="")
    assert TicketAiBackendLogEvidenceService.extract_tid(ticket, {}) == ""


def test_extract_tid_custom_patterns_override():
    ticket = SimpleNamespace(title="任意文本 TID=xx12.3.17936739618533", description="")
    config = {"tidPatterns": ["TID=([a-z0-9]+\\.\\d+\\.\\d{13,14})"]}
    assert TicketAiBackendLogEvidenceService.extract_tid(ticket, config) == "xx12.3.17936739618533"


# ---------- prepare_evidence_context 旁路语义 ----------


def test_prepare_disabled_returns_none(monkeypatch):
    monkeypatch.setattr(
        TicketAiBackendLogEvidenceService, "get_probe_config",
        classmethod(lambda cls, db: {"enabled": False}),
    )
    assert TicketAiBackendLogEvidenceService.prepare_evidence_context(None, SimpleNamespace(title="")) is None


def test_prepare_no_tid_returns_none(monkeypatch):
    monkeypatch.setattr(
        TicketAiBackendLogEvidenceService, "get_probe_config",
        classmethod(lambda cls, db: {"enabled": True}),
    )
    assert TicketAiBackendLogEvidenceService.prepare_evidence_context(
        None, SimpleNamespace(title="无 tid", description="")
    ) is None


def test_prepare_credential_failure_bypass(monkeypatch):
    monkeypatch.setattr(
        TicketAiBackendLogEvidenceService, "get_probe_config",
        classmethod(lambda cls, db: {"enabled": True}),
    )
    monkeypatch.setattr(
        TicketAiBackendLogEvidenceService, "build_evidence_runtime",
        classmethod(lambda cls, db, config: (_ for _ in ()).throw(ValueError("凭证未解析出 Cookie"))),
    )
    ticket = SimpleNamespace(title="tid abcdef01.12.17936739618533", description="")
    assert TicketAiBackendLogEvidenceService.prepare_evidence_context(None, ticket) is None


def test_prepare_success(monkeypatch):
    monkeypatch.setattr(
        TicketAiBackendLogEvidenceService, "get_probe_config",
        classmethod(lambda cls, db: {"enabled": True}),
    )
    monkeypatch.setattr(
        TicketAiBackendLogEvidenceService, "build_evidence_runtime",
        classmethod(lambda cls, db, config: {"logBase": "/logs", "apps": [{"appCode": "a"}]}),
    )
    ticket = SimpleNamespace(title="tid abcdef01.12.17936739618533", description="")
    ctx = TicketAiBackendLogEvidenceService.prepare_evidence_context(None, ticket)
    assert ctx == {"logProbeRuntime": {"logBase": "/logs", "apps": [{"appCode": "a"}]},
                   "tid": "abcdef01.12.17936739618533"}


# ---------- build_prompt_block ----------


def test_prompt_block_disabled_empty():
    assert TicketAiBackendLogEvidenceService.build_prompt_block(False) == ""


def test_prompt_block_contains_index_path():
    block = TicketAiBackendLogEvidenceService.build_prompt_block(True, "{workspace_path}")
    assert "evidence/backend_logs/INDEX.md" in block
    assert "{workspace_path}" in block
    assert "只读" in block


# ---------- get_probe_config 容错 ----------


class _FakeDb:
    def query(self, _model):
        raise RuntimeError("db unavailable")


def test_get_probe_config_db_error_returns_empty(monkeypatch):
    from modules.ticket.dao import ticket_log_pull_dao as dao_mod

    monkeypatch.setattr(
        dao_mod.TicketLogPullDao, "get_config_row",
        classmethod(lambda cls, db, key: (_ for _ in ()).throw(RuntimeError("db unavailable"))),
    )
    assert TicketAiBackendLogEvidenceService.get_probe_config(_FakeDb()) == {}


def test_get_probe_config_bad_json_returns_empty(monkeypatch):
    from modules.ticket.dao import ticket_log_pull_dao as dao_mod

    monkeypatch.setattr(
        dao_mod.TicketLogPullDao, "get_config_row",
        classmethod(lambda cls, db, key: SimpleNamespace(config_value="{bad json")),
    )
    assert TicketAiBackendLogEvidenceService.get_probe_config(_FakeDb()) == {}
