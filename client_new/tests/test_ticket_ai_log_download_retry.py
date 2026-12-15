"""
整包日志下载重试逻辑测试。

背景（2026-12-15 任务 2082841035029504）：CDN 瞬时 TLS 握手超时
（_ssl.c:1059 handshake operation timed out）无重试一票否决整个 AI 分析任务，
下载链路对齐服务端日志拉取下载口径（连接/超时/传输层/5xx 重试，4xx 不重试）。
"""

from unittest import mock

import httpx
import pytest

from services.ticket_ai_analysis_service import TicketAiAnalysisService


def test_connect_error_is_retryable():
    """连接类错误（含 TLS 握手超时包装的 ConnectError）可重试。"""
    assert TicketAiAnalysisService._is_retryable_download_error(
        httpx.ConnectError("_ssl.c:1059: The handshake operation timed out")
    )


def test_timeout_and_transport_errors_are_retryable():
    """超时类与传输层错误可重试。"""
    assert TicketAiAnalysisService._is_retryable_download_error(httpx.ReadTimeout("read timed out"))
    assert TicketAiAnalysisService._is_retryable_download_error(httpx.TransportError("connection broken"))


def test_http_5xx_is_retryable_4xx_is_not():
    """HTTP 5xx 可重试，4xx（地址/权限类）不重试。"""
    request = httpx.Request("GET", "https://example.com/pkg.7z")
    resp_502 = httpx.Response(502, request=request)
    resp_404 = httpx.Response(404, request=request)
    assert TicketAiAnalysisService._is_retryable_download_error(
        httpx.HTTPStatusError("server error", request=request, response=resp_502)
    )
    assert not TicketAiAnalysisService._is_retryable_download_error(
        httpx.HTTPStatusError("not found", request=request, response=resp_404)
    )


def test_unknown_error_is_not_retryable():
    """未知异常不重试（避免对确定性故障空转）。"""
    assert not TicketAiAnalysisService._is_retryable_download_error(ValueError("bad url"))


def test_download_success_first_attempt_no_retry(monkeypatch):
    """首次成功不触发重试与退避。"""
    sleeps = []

    def fake_stream(method, url, timeout=None):
        ctx = mock.MagicMock()
        ctx.__enter__ = mock.MagicMock(return_value=ctx)
        ctx.__exit__ = mock.MagicMock(return_value=False)
        ctx.iter_bytes = mock.MagicMock(return_value=iter([b"data"]))
        ctx.raise_for_status = mock.MagicMock()
        return ctx

    monkeypatch.setattr(httpx, "stream", fake_stream)
    monkeypatch.setattr("services.ticket_ai_analysis_service.time.sleep", lambda s: sleeps.append(s))
    result = TicketAiAnalysisService._download_archive_sync(
        "https://example.com/pkg.7z", __import__("pathlib").Path(__import__("tempfile").gettempdir()) / "dl_test_ok.zip"
    )
    assert result is not None
    assert result.suffix == ".7z"  # URL 后缀校正落盘扩展名
    assert sleeps == []


def test_download_retries_then_succeeds(monkeypatch):
    """前两次握手超时、第三次成功：应重试 2 次且按退避序列休眠。"""
    import pathlib
    import tempfile

    sleeps = []
    call_count = {"n": 0}

    def fake_stream(method, url, timeout=None):
        call_count["n"] += 1
        if call_count["n"] < 3:
            raise httpx.ConnectError("_ssl.c:1059: The handshake operation timed out")
        ctx = mock.MagicMock()
        ctx.__enter__ = mock.MagicMock(return_value=ctx)
        ctx.__exit__ = mock.MagicMock(return_value=False)
        ctx.iter_bytes = mock.MagicMock(return_value=iter([b"ok"]))
        ctx.raise_for_status = mock.MagicMock()
        return ctx

    monkeypatch.setattr(httpx, "stream", fake_stream)
    monkeypatch.setattr("services.ticket_ai_analysis_service.time.sleep", lambda s: sleeps.append(s))
    target = pathlib.Path(tempfile.gettempdir()) / "dl_test_retry.zip"
    result = TicketAiAnalysisService._download_archive_sync("https://example.com/pkg.7z", target)
    assert result is not None
    assert call_count["n"] == 3
    assert sleeps == [2.0, 5.0]


def test_download_exhausts_retries_then_raises_with_context(monkeypatch):
    """重试耗尽后抛 RuntimeError，消息含 URL 与尝试次数，原异常链保留。"""
    import pathlib
    import tempfile

    sleeps = []
    call_count = {"n": 0}

    def fake_stream(method, url, timeout=None):
        call_count["n"] += 1
        raise httpx.ConnectError("_ssl.c:1059: The handshake operation timed out")

    monkeypatch.setattr(httpx, "stream", fake_stream)
    monkeypatch.setattr("services.ticket_ai_analysis_service.time.sleep", lambda s: sleeps.append(s))
    target = pathlib.Path(tempfile.gettempdir()) / "dl_test_exhaust.zip"
    with pytest.raises(RuntimeError) as exc_info:
        TicketAiAnalysisService._download_archive_sync("https://example.com/pkg.7z", target)
    message = str(exc_info.value)
    assert "https://example.com/pkg.7z" in message
    assert f"{TicketAiAnalysisService.DOWNLOAD_MAX_RETRIES + 1}" in message
    assert call_count["n"] == TicketAiAnalysisService.DOWNLOAD_MAX_RETRIES + 1
    assert sleeps == list(TicketAiAnalysisService.DOWNLOAD_RETRY_BACKOFF_SECONDS)
    assert isinstance(exc_info.value.__cause__, httpx.ConnectError)
    # 半成品文件应已被清理
    assert not target.exists()


def test_download_4xx_raises_immediately_without_retry(monkeypatch):
    """404 类非可重试错误立即抛出，不触发重试与休眠。"""
    import pathlib
    import tempfile

    sleeps = []
    request = httpx.Request("GET", "https://example.com/pkg.7z")

    def fake_stream(method, url, timeout=None):
        ctx = mock.MagicMock()
        ctx.__enter__ = mock.MagicMock(return_value=ctx)
        ctx.__exit__ = mock.MagicMock(return_value=False)
        ctx.raise_for_status = mock.MagicMock(
            side_effect=httpx.HTTPStatusError(
                "not found", request=request, response=httpx.Response(404, request=request)
            )
        )
        return ctx

    monkeypatch.setattr(httpx, "stream", fake_stream)
    monkeypatch.setattr("services.ticket_ai_analysis_service.time.sleep", lambda s: sleeps.append(s))
    target = pathlib.Path(tempfile.gettempdir()) / "dl_test_404.zip"
    with pytest.raises(RuntimeError) as exc_info:
        TicketAiAnalysisService._download_archive_sync("https://example.com/pkg.7z", target)
    assert "1/1" in str(exc_info.value) or "第 1/" in str(exc_info.value)
    assert sleeps == []


def test_download_empty_url_returns_none():
    """空 URL 保持原契约返回 None。"""
    import pathlib
    import tempfile

    assert (
        TicketAiAnalysisService._download_archive_sync(
            "  ", pathlib.Path(tempfile.gettempdir()) / "dl_test_empty.zip"
        )
        is None
    )
