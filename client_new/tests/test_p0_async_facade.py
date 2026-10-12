"""P0 改造行为验证：AgentLogService 与 TicketAiAnalysisService 异步门面。

验证改造后的异步入口与原同步实现行为一致：
- AgentLogService.handle_request：log_files 清单、路径穿越拦截、未知命令；
- TicketAiAnalysisService._extract_archive：zip 解压产物一致；
- TicketAiAnalysisService._extract_window_logs：时间窗口命中与结构；
- TicketAiAnalysisService._build_log_digest：关键词命中与摘要文件落盘。
"""

import asyncio
import zipfile
from datetime import datetime
from pathlib import Path

import pytest

from services.agent_log_service import AgentLogService
from services.ticket_ai_analysis_service import TicketAiAnalysisService


@pytest.mark.asyncio
async def test_agent_log_handle_request_async_facade(tmp_path):
    """异步入口行为与原同步实现一致：清单/拦截/未知命令。"""
    # 正常清单命令（LOG_DIR 可能不存在，但结果必须为结构化成功）
    result = await AgentLogService.handle_request({"action": "log_files"})
    assert result["success"] is True
    assert "files" in result["data"]
    # 路径穿越必须被拦截
    blocked = await AgentLogService.handle_request(
        {"action": "log_read", "name": "../evil.log", "offset": 0}
    )
    assert blocked["success"] is False
    # 未知命令返回结构化失败
    unknown = await AgentLogService.handle_request({"action": "no_such_cmd"})
    assert unknown["success"] is False


@pytest.mark.asyncio
async def test_extract_archive_async_facade(tmp_path):
    """zip 解压异步门面与原同步实现产物一致。"""
    zip_path = tmp_path / "t.zip"
    with zipfile.ZipFile(zip_path, "w") as zf:
        zf.writestr("a.log", "hello line\n")
    extracted = await TicketAiAnalysisService._extract_archive(zip_path, tmp_path / "out")
    assert extracted == ["a.log"]
    assert (tmp_path / "out" / "a.log").read_text(encoding="utf-8") == "hello line\n"


@pytest.mark.asyncio
async def test_extract_window_logs_async_facade(tmp_path):
    """时间窗口截取异步门面命中逻辑与原同步实现一致。"""
    (tmp_path / "x.log").write_text(
        "2026-10-12 10:00:00,111 ERROR payment failed for store 1\n"
        "2026-10-12 10:00:01,222 INFO ok\n",
        encoding="utf-8",
    )
    payload = await TicketAiAnalysisService._extract_window_logs(
        extract_dir=tmp_path,
        extracted_files=["x.log"],
        begin_time=datetime(2026, 10, 12, 9, 0, 0),
        end_time=datetime(2026, 10, 12, 11, 0, 0),
    )
    # 两条日志行均落在窗口内且各自成段（每段一个时间戳条目）
    assert payload["matchedEntries"] == 2
    assert "ERROR payment" in payload["text"]
    assert payload["truncated"] is False


@pytest.mark.asyncio
async def test_build_log_digest_async_facade(tmp_path):
    """日志摘要异步门面与原同步实现行为一致：命中并落盘。"""
    (tmp_path / "x.log").write_text(
        "2026-10-12 10:00:00,111 ERROR payment failed for store 1\n",
        encoding="utf-8",
    )
    digest_path = tmp_path / "digest.md"
    meta = await TicketAiAnalysisService._build_log_digest(
        extract_dir=tmp_path,
        extracted_files=["x.log"],
        ticket={"ticketNo": "T1", "description": "payment 异常"},
        context_payload={},
        digest_path=digest_path,
    )
    assert meta["matchedFiles"] >= 1
    assert digest_path.exists()
    assert "payment" in digest_path.read_text(encoding="utf-8")
