"""POS 日志拉取下载分流派发测试（方案B，服务端侧）。

背景（2026-11-17）：AI 自助拉取（pull_source_scene=ai_self_service）在服务端
拿到一次性下载地址后，旁路派发 Agent 下载落 AI 任务工作区 evidence 目录。
验证口径：
1. 分流条件：仅 ai_self_service 场景 + diagnosis_task_id + command_result_url
   三者齐备才派发；Web 手工/自动化链路（scene 为空）跳过返回 None；
2. 消息组装：requestType=12 + 一次性 URL + 任务定位信息，不含凭证；
3. Agent 解析：任务上下文 selectedAgentCode 优先；
4. best-effort：派发网关异常全吞只返回 None，绝不影响 _process_download 主链路；
5. 关联任务缺失/ID 不可解析时跳过并留痕。

运行环境：不依赖外部 MySQL 与 Agent（内存 sqlite 真实 ORM + mock 网关）。
"""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import patch

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker

from config.database import Base
from modules.ticket.entity.do.ticket_do import TicketAiAnalysisTask
from modules.ticket.entity.do.ticket_log_pull_do import TicketLogPullRecord
from modules.ticket.service.log_pull.ticket_log_pull_agent_dispatch_service import (
    AI_SELF_SERVICE_SCENE,
    POS_PULL_DOWNLOAD_REQUEST_TYPE,
    TicketLogPullAgentDispatchService,
)


@pytest.fixture()
def db_session():
    """创建分流派发测试使用的内存数据库会话（真实 ORM 表结构）。"""
    engine = create_engine("sqlite:///:memory:", future=True)
    tables = [TicketLogPullRecord.__table__, TicketAiAnalysisTask.__table__]
    Base.metadata.create_all(engine, tables=tables)
    session = sessionmaker(bind=engine)()
    try:
        yield session
    finally:
        session.close()
        Base.metadata.drop_all(engine, tables=list(reversed(tables)))


def _add_record(
    db,
    record_id: int,
    *,
    scene: str | None = AI_SELF_SERVICE_SCENE,
    diagnosis_task_id: str | None = "1001",
    result_url: str | None = "https://external.example.com/pkg/download?token=abc",
) -> TicketLogPullRecord:
    """构造拉取记录（默认 AI 自助场景齐全，便于单字段负向用例覆盖）。"""
    record = TicketLogPullRecord(
        id=record_id,
        ticket_id=77,
        vendor_id=1,
        store_id="org_1",
        pos_no=1,
        pull_source_scene=scene,
        diagnosis_task_id=diagnosis_task_id,
        command_result_url=result_url,
    )
    db.add(record)
    db.commit()
    return record


def _add_task(db, task_id: int, agent_code: str | None = "agent-e2e") -> TicketAiAnalysisTask:
    """构造 AI 分析任务（analysis_context 带 selectedAgentCode 快照）。"""
    task = TicketAiAnalysisTask(
        task_id=task_id,
        ticket_id=77,
        project_name="测试项目",
        version_id=1,
        repo_url="",
        branch_name="",
        local_repo_path="",
        workspace_root="",
        workspace_path="",
        prompt_path="",
        result_path="",
        command_line="",
        analysis_context={"selectedAgentCode": agent_code} if agent_code else {},
    )
    db.add(task)
    db.commit()
    return task


def test_dispatch_skips_for_web_manual_scene(db_session):
    """Web 手工链路（scene 为空）不满足分流条件，直接跳过返回 None。"""
    _add_record(db_session, 1, scene=None, diagnosis_task_id=None)
    assert TicketLogPullAgentDispatchService.dispatch_download_to_agent(db_session, 1) is None


def test_dispatch_skips_without_result_url(db_session):
    """尚未拿到外部下载地址（command_result_url 为空）时跳过。"""
    _add_record(db_session, 2, result_url=None)
    assert TicketLogPullAgentDispatchService.dispatch_download_to_agent(db_session, 2) is None


def test_dispatch_skips_without_diagnosis_task_id(db_session):
    """AI 自助场景但缺任务关联（diagnosis_task_id 为空）时跳过。"""
    _add_record(db_session, 3, diagnosis_task_id=None)
    assert TicketLogPullAgentDispatchService.dispatch_download_to_agent(db_session, 3) is None


def test_dispatch_skips_when_task_missing(db_session):
    """关联的 AI 分析任务不存在（脏数据）时跳过且不抛错。"""
    _add_record(db_session, 4, diagnosis_task_id="404404404404404")
    assert TicketLogPullAgentDispatchService.dispatch_download_to_agent(db_session, 4) is None


def test_dispatch_skips_on_unparsable_task_id(db_session):
    """diagnosis_task_id 非整型（历史脏数据）时跳过且不抛错。"""
    _add_record(db_session, 5, diagnosis_task_id="not-a-number")
    assert TicketLogPullAgentDispatchService.dispatch_download_to_agent(db_session, 5) is None


def test_dispatch_sends_message_with_selected_agent(db_session):
    """条件齐备时按任务快照 Agent 派发，消息含 requestType=12 与一次性 URL、不含凭证。"""
    _add_record(db_session, 6)
    _add_task(db_session, 1001, agent_code="agent-e2e")
    captured: dict = {}

    def _fake_send(agent_code, message, timeout_seconds=None):
        captured["agent_code"] = agent_code
        captured["message"] = dict(message)
        captured["timeout"] = timeout_seconds
        return SimpleNamespace(status_code=200, response=None, message="ok")

    with patch(
        "modules.ticket.service.log_pull.ticket_log_pull_agent_dispatch_service.send_message_cross_process",
        side_effect=_fake_send,
    ):
        summary = TicketLogPullAgentDispatchService.dispatch_download_to_agent(db_session, 6)

    assert summary is not None
    assert summary["dispatched"] is True
    assert summary["agentCode"] == "agent-e2e"
    assert captured["agent_code"] == "agent-e2e"
    message = captured["message"]
    assert message["requestType"] == POS_PULL_DOWNLOAD_REQUEST_TYPE == 12
    assert message["recordId"] == 6
    assert message["taskId"] == 1001
    assert message["ticketId"] == 77
    assert message["resultUrl"].startswith("https://external.example.com/")
    # 凭证不下发：消息键集合里不允许出现 credential/token 类字段
    assert not any("credential" in key.lower() or "token" in key.lower() for key in message)


def test_dispatch_success_false_when_agent_offline(db_session):
    """Agent 未连接（网关返回非成功状态码）时派发摘要如实标记 dispatched=False。"""
    _add_record(db_session, 7)
    _add_task(db_session, 1001, agent_code="agent-e2e")

    def _fake_send(agent_code, message, timeout_seconds=None):
        return SimpleNamespace(status_code=5008, response=None, message="Agent not connected")

    with patch(
        "modules.ticket.service.log_pull.ticket_log_pull_agent_dispatch_service.send_message_cross_process",
        side_effect=_fake_send,
    ):
        summary = TicketLogPullAgentDispatchService.dispatch_download_to_agent(db_session, 7)

    assert summary is not None
    assert summary["dispatched"] is False
    assert "not connected" in summary["message"]


def test_dispatch_swallows_gateway_exception(db_session):
    """网关抛异常（Agent 进程崩溃等）必须全吞返回 None，不影响 _process_download 主链路。"""
    _add_record(db_session, 8)
    _add_task(db_session, 1001, agent_code="agent-e2e")

    with patch(
        "modules.ticket.service.log_pull.ticket_log_pull_agent_dispatch_service.send_message_cross_process",
        side_effect=RuntimeError("gateway boom"),
    ):
        summary = TicketLogPullAgentDispatchService.dispatch_download_to_agent(db_session, 8)
    assert summary is None


def test_dispatch_falls_back_to_default_agent_resolution(db_session):
    """任务快照无 selectedAgentCode 时回退 TicketAiAnalysisService._resolve_agent_code。"""
    _add_record(db_session, 9)
    _add_task(db_session, 1001, agent_code=None)

    def _fake_send(agent_code, message, timeout_seconds=None):
        return SimpleNamespace(status_code=200, response=None, message="ok")

    with patch(
        "modules.ticket.service.log_pull.ticket_log_pull_agent_dispatch_service.send_message_cross_process",
        side_effect=_fake_send,
    ), patch(
        "modules.ticket.service.ai.ticket_ai_analysis_service.TicketAiAnalysisService._resolve_agent_code",
        return_value="agent-fallback",
    ):
        summary = TicketLogPullAgentDispatchService.dispatch_download_to_agent(db_session, 9)

    assert summary is not None
    assert summary["agentCode"] == "agent-fallback"


def test_url_mask_keeps_path_only():
    """日志脱敏：URL 只保留 scheme/host/path，query（临时票据）被剥离。"""
    masked = TicketLogPullAgentDispatchService._mask_url(
        "https://external.example.com/pkg/download?token=abc"
    )
    assert masked == "https://external.example.com/pkg/download"
    assert "token" not in masked
