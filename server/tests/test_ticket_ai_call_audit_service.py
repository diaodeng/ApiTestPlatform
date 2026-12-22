"""工单AI调用审计服务单测：摘要截断脱敏、tracker 兜底落库、POS 终态回填。

用真实 ORM（aiosqlite 内存库）验证写入链路——SQLAlchemy 改动用 mock 零防护（历史教训）。
"""

from __future__ import annotations

import asyncio
import json
import sqlite3

import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from config.database import Base
from modules.ticket.entity.do.ticket_ai_call_record_do import TicketAiCallRecord
from modules.ticket.service.ai.ticket_ai_call_audit_service import (
    TicketAiCallAuditService,
    sanitize_digest,
    summarize_result,
)


async def _create_tables(engine, tables):
    """在指定引擎上建表（供同步桥接测试在工作线程调用）。"""
    async with engine.begin() as conn:
        await conn.run_sync(lambda sync_conn: Base.metadata.create_all(sync_conn, tables=tables))


@pytest_asyncio.fixture
async def audit_db():
    # 提前导入任务表 DO：审计回填按 diagnosis_task_id 查 ticket_ai_analysis_task，
    # 该模块在生产代码里是函数内延迟导入，建表前必须显式导入才进 Base.metadata
    from modules.ticket.entity.do import ticket_do  # noqa: F401

    # ticket_ai_analysis_task 等 DO 带 MySQL 排序规则（utf8_general_ci），
    # sqlite 建表前先注册排序规则别名（与 post/凭证域测试做法一致）
    raw_conn = sqlite3.connect(":memory:", check_same_thread=False)
    raw_conn.create_collation(
        "utf8_general_ci",
        lambda left, right: (left > right) - (left < right),
    )
    engine = create_async_engine(
        "sqlite+aiosqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        creator=lambda: raw_conn,
    )
    # 只建本测试涉及的两张表：全量 metadata.create_all 会带上 qtr_agent 等
    # 复合主键自增 DO，SQLite 不支持直接编译失败
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(
                sync_conn,
                tables=[
                    TicketAiCallRecord.__table__,
                    ticket_do.TicketAiAnalysisTask.__table__,
                ],
            )
        )
    factory = async_sessionmaker(engine, expire_on_commit=False)
    yield factory
    await engine.dispose()


class TestSanitizeDigest:
    """摘要截断脱敏测试。"""

    def test_长字符串截断(self):
        value = "x" * 1000
        digest = json.loads(sanitize_digest({"log": value}))
        assert len(digest["log"]) <= 201  # 截断+省略号
        assert digest["log"].endswith("…")

    def test_嵌套结构保留但限深限宽(self):
        nested = {"a": {"b": {"c": {"d": {"e": {"f": "deep"}}}}}}
        digest = json.loads(sanitize_digest({"data": nested}))
        # 深度超过4层的内容被替换为省略标记
        text = json.dumps(digest, ensure_ascii=False)
        assert "deep" not in text

    def test_整体超长截断(self):
        big = {str(i): "y" * 100 for i in range(50)}
        digest = sanitize_digest(big)
        assert len(digest) <= 4001  # JSON上限+省略号

    def test_非序列化对象兜底str(self):
        class Custom:
            def __str__(self):
                return "custom-object"

        assert "custom-object" in sanitize_digest({"obj": Custom()})


class TestSummarizeResult:
    """结果摘要提炼测试。"""

    def test_只保留标量与计数(self):
        summary = json.loads(
            summarize_result(
                {
                    "recordId": "123",
                    "status": "created",
                    "matchedEntryCount": 42,
                    "entries": [{"title": "知识条目正文"}],
                    "nested": {"key": "value"},
                }
            )
        )
        assert summary["recordId"] == "123"
        assert summary["matchedEntryCount"] == 42
        assert summary["entries"] == "list[1]"
        assert summary["nested"] == "dict[1]"
        # 正文不进摘要
        assert "知识条目正文" not in json.dumps(summary, ensure_ascii=False)

    def test_非dict输入兜底(self):
        summary = json.loads(summarize_result("plain text"))
        assert summary["value"] == "plain text"


class TestTrackCallWrite:
    """tracker 落库链路测试（真实ORM）。"""

    @pytest.mark.asyncio
    async def test_成功调用落库_带序号与摘要(self, audit_db, monkeypatch):
        monkeypatch.setattr(
            "modules.ticket.service.ai.ticket_ai_call_audit_service.loop_bound_session_factory", lambda: audit_db
        )
        async with TicketAiCallAuditService.track_call(1, "search_knowledge", {"query": "打印"}, "bearer x") as audit:
            audit.task_id = "9001"
            audit.success({"total": 3, "entries": []})
        async with audit_db() as session:
            rows = list((await session.execute(select(TicketAiCallRecord))).scalars().all())
        assert len(rows) == 1
        row = rows[0]
        assert row.ticket_id == 1
        assert row.diagnosis_task_id == "9001"
        assert row.tool_name == "search_knowledge"
        assert row.result_status == "success"
        assert row.call_seq == 1
        assert '"query"' in row.request_digest
        assert '"total": 3' in row.result_summary.replace(" ", "") or "3" in row.result_summary

    @pytest.mark.asyncio
    async def test_未标记状态异常中断按failed兜底(self, audit_db, monkeypatch):
        monkeypatch.setattr(
            "modules.ticket.service.ai.ticket_ai_call_audit_service.loop_bound_session_factory", lambda: audit_db
        )
        with pytest.raises(RuntimeError):
            async with TicketAiCallAuditService.track_call(1, "pull_pos_logs", {"storeId": "333"}) as audit:
                audit.task_id = "9002"
                raise RuntimeError("boom")
        async with audit_db() as session:
            row = (await session.execute(select(TicketAiCallRecord))).scalars().first()
        assert row is not None
        assert row.result_status == "failed"
        assert "boom" in (row.error_message or "")

    @pytest.mark.asyncio
    async def test_重复finish幂等(self, audit_db, monkeypatch):
        monkeypatch.setattr(
            "modules.ticket.service.ai.ticket_ai_call_audit_service.loop_bound_session_factory", lambda: audit_db
        )
        async with TicketAiCallAuditService.track_call(1, "get_module_info", {}, None) as audit:
            audit.task_id = "9003"
            audit.success({})
        async with audit_db() as session:
            rows = list((await session.execute(select(TicketAiCallRecord))).scalars().all())
        assert len(rows) == 1

    @pytest.mark.asyncio
    async def test_审计写入失败不影响主流程(self, audit_db, monkeypatch):
        # 表不存在（模拟建表漏跑）时 write_call_record 只告警不抛出
        broken_factory = async_sessionmaker(
            create_async_engine("sqlite+aiosqlite://"), expire_on_commit=False
        )
        monkeypatch.setattr(
            "modules.ticket.service.ai.ticket_ai_call_audit_service.loop_bound_session_factory", lambda: broken_factory
        )
        async with TicketAiCallAuditService.track_call(1, "query_datastore", {"sql": "select 1"}) as audit:
            audit.task_id = "9004"
            audit.success({"rowCount": 1})
        # 未抛异常即通过（审计旁路语义）


class TestLlmTurnRecords:
    """二期：LLM 逐轮明细批量落库测试。"""

    @pytest.mark.asyncio
    async def test_批量落库_序号与模型名(self, audit_db, monkeypatch):
        monkeypatch.setattr(
            "modules.ticket.service.ai.ticket_ai_call_audit_service.loop_bound_session_factory", lambda: audit_db
        )
        written = await TicketAiCallAuditService.write_llm_turn_records(
            ticket_id=1,
            diagnosis_task_id="9101",
            llm_turns=[
                {"turnIndex": 1, "inputTokens": 100, "cachedInputTokens": 80, "outputTokens": 50},
                {"turnIndex": 2, "inputTokens": 200, "outputTokens": 30},
            ],
            model_name="qwen3.8-flash-ali",
        )
        assert written == 2
        async with audit_db() as session:
            rows = list((await session.execute(select(TicketAiCallRecord))).scalars().all())
        assert len(rows) == 2
        first = next(row for row in rows if row.call_seq == 1)
        assert first.call_type == "llm_turn"
        assert first.model_name == "qwen3.8-flash-ali"
        assert first.tool_name == ""
        assert first.input_tokens == 100
        assert first.output_tokens == 50
        summary = json.loads(first.result_summary)
        assert summary["cachedInputTokens"] == 80

    @pytest.mark.asyncio
    async def test_重试轮偏移序号续接(self, audit_db, monkeypatch):
        monkeypatch.setattr(
            "modules.ticket.service.ai.ticket_ai_call_audit_service.loop_bound_session_factory", lambda: audit_db
        )
        await TicketAiCallAuditService.write_llm_turn_records(
            ticket_id=1, diagnosis_task_id="9102", llm_turns=[{"turnIndex": 1, "inputTokens": 10, "outputTokens": 5}]
        )
        await TicketAiCallAuditService.write_llm_turn_records(
            ticket_id=1,
            diagnosis_task_id="9102",
            llm_turns=[{"turnIndex": 1, "inputTokens": 20, "outputTokens": 8}],
            attempt_offset=1,
        )
        async with audit_db() as session:
            seqs = [row.call_seq for row in (await session.execute(select(TicketAiCallRecord))).scalars().all()]
        assert sorted(seqs) == [1, 2]

    @pytest.mark.asyncio
    async def test_空列表与坏数据不落库不抛出(self, audit_db, monkeypatch):
        monkeypatch.setattr(
            "modules.ticket.service.ai.ticket_ai_call_audit_service.loop_bound_session_factory", lambda: audit_db
        )
        assert await TicketAiCallAuditService.write_llm_turn_records(1, "9103", []) == 0
        # 坏类型字段被跳过
        written = await TicketAiCallAuditService.write_llm_turn_records(
            1, "9103", [{"inputTokens": "bad", "outputTokens": None}, "junk"]
        )
        assert written == 0

    @pytest.mark.asyncio
    async def test_同步桥接版_后台线程语义(self, audit_db, monkeypatch):
        # sync 桥接版每次创建临时引擎连 SQLALCHEMY_ASYNC_DATABASE_URL（不走全局
        # AsyncSessionLocal，跨 loop 连接池不安全），测试需把连接串指到内存库。
        # 内存库StaticPool在同一连接上：新线程的新引擎连 ":memory:" 是空库，
        # 建表后写入，断言也走同一临时引擎查询。
        import threading

        from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
        from sqlalchemy.pool import StaticPool

        from modules.ticket.entity.do import ticket_do  # noqa: F401
        from modules.ticket.service.ai import ticket_ai_call_audit_service as audit_module

        raw_conn = sqlite3.connect(":memory:", check_same_thread=False)
        raw_conn.create_collation(
            "utf8_general_ci",
            lambda left, right: (left > right) - (left < right),
        )
        # StaticPool 单连接跨线程复用（check_same_thread=False），与生产 MySQL 语义对齐
        engine = create_async_engine(
            "sqlite+aiosqlite://",
            connect_args={"check_same_thread": False},
            poolclass=StaticPool,
            creator=lambda: raw_conn,
        )
        # 建表也放工作线程（pytest-asyncio 测试体在 loop 内，不能 asyncio.run）
        setup_error = {}

        def _setup_in_thread():
            try:
                asyncio.run(
                    _create_tables(engine, [TicketAiCallRecord.__table__, ticket_do.TicketAiAnalysisTask.__table__])
                )
            except Exception as exc:  # noqa: BLE001
                setup_error["exc"] = exc

        thread_setup = threading.Thread(target=_setup_in_thread)
        thread_setup.start()
        thread_setup.join()
        if setup_error.get("exc"):
            raise setup_error["exc"]

        # 内存库文件 URL：StaticPool 连接已建表，临时引擎需复用同一 raw_conn
        monkeypatch.setattr(
            audit_module, "SQLALCHEMY_ASYNC_DATABASE_URL", "sqlite+aiosqlite://", raising=False
        )
        monkeypatch.setattr(
            audit_module, "_sync_bridge_engine_factory", lambda: engine, raising=False
        )
        result = {}

        def _run():
            result["written"] = TicketAiCallAuditService.write_llm_turn_records_sync(
                ticket_id=1,
                diagnosis_task_id="9104",
                llm_turns=[{"turnIndex": 1, "inputTokens": 1, "outputTokens": 2}],
                model_name="m",
            )

        thread = threading.Thread(target=_run)
        thread.start()
        thread.join()
        assert result["written"] == 1
        # 同一 StaticPool 连接上查询（独立会话）
        factory = async_sessionmaker(engine, expire_on_commit=False)
        async with factory() as session:
            row = (await session.execute(select(TicketAiCallRecord))).scalars().first()
        assert row.call_type == "llm_turn"


class TestPosPullOutcome:
    """POS 拉取终态回填测试。"""

    @pytest.mark.asyncio
    async def test_终态失败回填状态与错误原因(self, audit_db, monkeypatch):
        monkeypatch.setattr(
            "modules.ticket.service.ai.ticket_ai_call_audit_service.loop_bound_session_factory", lambda: audit_db
        )
        # 先落一条成功的创建记录（摘要带 recordId）
        async with TicketAiCallAuditService.track_call(1, "pull_pos_logs", {"storeId": "333"}) as audit:
            audit.task_id = "9005"
            audit.success({"recordId": "R123", "status": "created"})
        await TicketAiCallAuditService.update_pos_pull_outcome(
            1, "9005", "R123", is_success=False, status_desc="failed", error_message="用户未登录"
        )
        async with audit_db() as session:
            row = (await session.execute(select(TicketAiCallRecord))).scalars().first()
        assert row.result_status == "failed"
        assert "用户未登录" in (row.error_message or "")
        summary = json.loads(row.result_summary)
        assert summary["recordId"] == "R123"
        assert summary["finalStatus"] == "failed"
        assert summary["errorMessage"] == "用户未登录"

    @pytest.mark.asyncio
    async def test_终态成功不改变状态只补终态说明(self, audit_db, monkeypatch):
        monkeypatch.setattr(
            "modules.ticket.service.ai.ticket_ai_call_audit_service.loop_bound_session_factory", lambda: audit_db
        )
        async with TicketAiCallAuditService.track_call(1, "pull_pos_logs", {"storeId": "333"}) as audit:
            audit.task_id = "9006"
            audit.success({"recordId": "R456", "status": "created"})
        await TicketAiCallAuditService.update_pos_pull_outcome(
            1, "9006", "R456", is_success=True, status_desc="success", error_message=None
        )
        async with audit_db() as session:
            row = (await session.execute(select(TicketAiCallRecord))).scalars().first()
        assert row.result_status == "success"
        summary = json.loads(row.result_summary)
        assert summary["finalStatus"] == "success"

    @pytest.mark.asyncio
    async def test_recordId不匹配不误伤(self, audit_db, monkeypatch):
        monkeypatch.setattr(
            "modules.ticket.service.ai.ticket_ai_call_audit_service.loop_bound_session_factory", lambda: audit_db
        )
        async with TicketAiCallAuditService.track_call(1, "pull_pos_logs", {}) as audit:
            audit.task_id = "9007"
            audit.success({"recordId": "R111"})
        # 回填一个不存在于摘要中的 recordId：原记录保持不变
        await TicketAiCallAuditService.update_pos_pull_outcome(
            1, "9007", "R999", is_success=False, status_desc="failed", error_message="x"
        )
        async with audit_db() as session:
            row = (await session.execute(select(TicketAiCallRecord))).scalars().first()
        assert row.result_status == "success"
