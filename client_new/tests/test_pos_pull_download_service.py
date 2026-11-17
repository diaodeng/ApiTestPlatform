"""POS 拉取下载分流执行器单测（不触网：下载打桩，验证解压落盘与 INDEX.md 索引）。"""

import io
import sys
import zipfile
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from services.pos_pull_download_service import (
    INDEX_FILE_NAME,
    POS_SUBDIR,
    PosPullDownloadService,
    _derive_archive_name,
    _mask_url,
)

# ---------- handle_request 参数校验 ----------


def test_handle_request_rejects_missing_params():
    """recordId/resultUrl/taskId 任一缺失应结构化拒绝。"""
    import asyncio

    result = asyncio.run(PosPullDownloadService.handle_request({"recordId": "1"}))
    assert result["success"] is False
    assert "resultUrl" in result["message"]
    result = asyncio.run(PosPullDownloadService.handle_request({"recordId": "", "resultUrl": "http://x", "taskId": ""}))
    assert result["success"] is False


# ---------- _run_sync（下载打桩） ----------


class _FakeStreamResponse:
    """模拟 httpx 流式响应（raise_for_status + iter_bytes）。"""

    def __init__(self, payload: bytes):
        self._payload = payload

    def raise_for_status(self):
        """模拟 2xx：不做任何事。"""

    def iter_bytes(self):
        """返回分块载荷。"""
        yield self._payload

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


@pytest.fixture()
def stub_download(monkeypatch):
    """打桩 httpx.stream：按 URL 返回预置 zip 载荷。"""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("logs/app.log", "2026-11-17 INFO line1\n2026-11-17 ERROR line2\n")
        zf.writestr("logs/db.log", "sql log line\n")
    payload = buf.getvalue()
    holder = {"payload": payload, "calls": 0}

    def _fake_stream(method, url, timeout=None, follow_redirects=False):
        holder["calls"] += 1
        holder["url"] = url
        return _FakeStreamResponse(payload)

    monkeypatch.setattr("services.pos_pull_download_service.httpx.stream", _fake_stream)
    return holder


def test_run_sync_downloads_extracts_and_writes_index(tmp_path, monkeypatch, stub_download):
    """下载→解压→INDEX.md 全链路：文件落盘、索引包含清单、摘要相对路径正确。"""
    monkeypatch.setattr(
        PosPullDownloadService,
        "_resolve_workspace_dir",
        classmethod(lambda cls, ticket_id, task_id: tmp_path / "ticket_77" / "task_1001"),
    )
    summary = PosPullDownloadService._run_sync("42", "https://ext.example.com/pkg/logs.zip?t=1", "1001", "77")

    assert summary["success"] is True
    assert summary["fileCount"] == 2
    assert summary["extractError"] == ""
    evidence_dir = tmp_path / "ticket_77" / "task_1001" / "evidence" / POS_SUBDIR / "42"
    assert (evidence_dir / "logs.zip").exists()
    assert (evidence_dir / "extracted" / "logs" / "app.log").exists()
    assert "ERROR line2" in (evidence_dir / "extracted" / "logs" / "app.log").read_text(encoding="utf-8")
    index_text = (evidence_dir / INDEX_FILE_NAME).read_text(encoding="utf-8")
    assert "`logs/app.log`" in index_text
    assert "拉取记录ID: `42`" in index_text
    assert summary["evidenceDir"] == f"evidence/{POS_SUBDIR}/42"
    assert stub_download["calls"] == 1


def test_run_sync_download_retry_then_success(tmp_path, monkeypatch):
    """下载失败重试后成功：半包被清理，最终落盘完整包。"""
    monkeypatch.setattr(
        PosPullDownloadService,
        "_resolve_workspace_dir",
        classmethod(lambda cls, ticket_id, task_id: tmp_path / "ws"),
    )
    payload = b"PK-fake-archive"
    calls = {"n": 0}

    class _FlakyResponse:
        def raise_for_status(self):
            """每次都通过（失败在流读取阶段模拟）。"""

        def iter_bytes(self):
            calls["n"] += 1
            if calls["n"] <= 1:
                raise ConnectionError("reset by peer")
            yield payload

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

    monkeypatch.setattr(
        "services.pos_pull_download_service.httpx.stream",
        lambda method, url, timeout=None, follow_redirects=False: _FlakyResponse(),
    )
    PosPullDownloadService._run_sync("43", "https://ext.example.com/a.zip", "1001", "77")
    assert calls["n"] == 2
    assert (tmp_path / "ws" / "evidence" / POS_SUBDIR / "43" / "a.zip").read_bytes() == payload


def test_run_sync_extract_failure_keeps_archive(tmp_path, monkeypatch, stub_download):
    """不支持的压缩包格式：解压失败但保留原始压缩包，索引标注 extractError。"""
    monkeypatch.setattr(
        PosPullDownloadService,
        "_resolve_workspace_dir",
        classmethod(lambda cls, ticket_id, task_id: tmp_path / "ws"),
    )
    monkeypatch.setattr(
        "services.pos_pull_download_service.httpx.stream",
        lambda method, url, timeout=None, follow_redirects=False: _FakeStreamResponse(b"not-an-archive"),
    )
    summary = PosPullDownloadService._run_sync("44", "https://ext.example.com/pkg/logs.zip", "1001", "77")

    assert summary["success"] is True
    assert summary["extractError"] != ""
    evidence_dir = tmp_path / "ws" / "evidence" / POS_SUBDIR / "44"
    assert (evidence_dir / "logs.zip").exists()
    index_text = (evidence_dir / INDEX_FILE_NAME).read_text(encoding="utf-8")
    assert "解压失败" in index_text


# ---------- _derive_archive_name / URL 脱敏 ----------


def test_derive_archive_name_defaults_zip_when_no_suffix():
    """URL 无后缀时默认 .zip（POS 拉取产物实测格式）。"""
    assert _derive_archive_name("https://x/a/download?t=1", "r1") == "download.zip"


def test_derive_archive_name_keeps_known_suffix():
    """有后缀时保留原文件名（供解压器识别格式）。"""
    assert _derive_archive_name("https://x/a/log.tar.gz?t=1", "r1") == "log.tar.gz"


def test_mask_url_strips_query():
    """日志脱敏：query（临时票据）被剥离。"""
    assert _mask_url("https://x/p/f?token=abc") == "https://x/p/f"
