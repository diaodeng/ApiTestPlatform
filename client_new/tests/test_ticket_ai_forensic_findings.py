"""取证产物编码、结构与 CLI 回执独立契约的回归测试。"""

import json

import pytest

from services.ticket_ai_forensic_result_service import TicketAiForensicResultService


@pytest.mark.parametrize("encoding", ["utf-8", "utf-8-sig"])
def test_valid_findings_with_or_without_bom(tmp_path, encoding):
    """真实线索包含 BOM 时也应完整读回，中文不能丢失。"""
    payload = {"slices": [{"sliceNo": 1, "target": "a.log", "findings": [
        {"summary": "连接超时", "file": "a.log", "lineStart": 10, "lineEnd": 12},
    ]}]}
    (tmp_path / "findings.json").write_text(json.dumps(payload, ensure_ascii=False), encoding=encoding)
    outcome = TicketAiForensicResultService.read_findings(tmp_path)
    assert outcome.payload == payload
    assert outcome.error_code == ""


def test_zero_findings_is_valid(tmp_path):
    """检索后零命中是合法产物，交由服务端按既有规则回落。"""
    payload = {"slices": [{"sliceNo": 1, "findings": []}]}
    (tmp_path / "findings.json").write_text(json.dumps(payload), encoding="utf-8")
    assert TicketAiForensicResultService.read_findings(tmp_path).payload == payload


@pytest.mark.parametrize("content, expected", [
    (None, "AI_SLICE_FINDINGS_MISSING"),
    (b"\xff\xfeinvalid", "AI_SLICE_FINDINGS_UNREADABLE"),
    (b'{"slices":[', "AI_SLICE_FINDINGS_JSON_INVALID"),
    (b'{"status":"ok","findingCount":9}', "AI_SLICE_FINDINGS_INVALID"),
    (b'{"slices":[null]}', "AI_SLICE_FINDINGS_INVALID"),
    (b'{"slices":[{"findings":[null]}]}', "AI_SLICE_FINDINGS_INVALID"),
    (b'{"slices":[{"findings":[{}]}]}', "AI_SLICE_FINDINGS_INVALID"),
    (b'{"slices":[{"findings":[{"summary":" "}]}]}', "AI_SLICE_FINDINGS_INVALID"),
])
def test_invalid_findings_error_classification(tmp_path, content, expected):
    """缺失、编码、JSON 与结构错误分别返回稳定错误码，不混称未落盘。"""
    if content is not None:
        (tmp_path / "findings.json").write_bytes(content)
    outcome = TicketAiForensicResultService.read_findings(tmp_path)
    assert outcome.payload is None
    assert outcome.error_code == expected
    assert outcome.message


def test_ack_schema_does_not_require_final_analysis_fields():
    """CLI 回执不应要求 root_cause 等最终分析字段。"""
    schema = TicketAiForensicResultService.ack_schema()
    assert set(schema["required"]) == {"status", "findingsFile", "findingCount"}
    assert schema["additionalProperties"] is False
    assert schema["properties"]["findingsFile"]["enum"] == ["findings.json"]
