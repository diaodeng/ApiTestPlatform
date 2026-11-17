"""历史 AI 分析结论向量服务测试（历史案例自动关联，阶段四）。

验证口径：
1. 结论文本组装：字段缺失跳过/全空返回空串/非 dict 返回空串；
2. 向量化幂等：内容哈希未变化复用旧记录（不触发外部 Embedding）；
3. 无可向量化文本 / 配置未启用时静默跳过（返回 None）；
4. 相似检索：配置未启用/检索文本为空返回空列表；余弦打分+排除自身；
5. 结论条目加载：文本字段截断防预算膨胀。

运行环境：aiosqlite 内存库真实异步 ORM + mock embed（不触外部 Embedding）。
"""

from __future__ import annotations

from unittest.mock import patch

import pytest
import pytest_asyncio
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from sqlalchemy.pool import StaticPool

from config.database import Base
from modules.ticket.entity.do.ticket_do import EmbeddingRecord, Ticket, TicketAiAnalysisTask
from modules.ticket.service.ai import ticket_ai_conclusion_vector_service as conclusion_module
from modules.ticket.service.ai.ticket_ai_conclusion_vector_service import (
    SCOPE_ANALYSIS_CONCLUSION,
    TicketAiConclusionVectorService,
)


@pytest_asyncio.fixture
async def db_session():
    """结论向量测试使用的异步内存库会话。"""
    engine = create_async_engine(
        "sqlite+aiosqlite:///:memory:",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
    )
    async with engine.begin() as conn:
        await conn.run_sync(
            lambda sync_conn: Base.metadata.create_all(
                sync_conn,
                tables=[EmbeddingRecord.__table__, Ticket.__table__, TicketAiAnalysisTask.__table__],
            )
        )
    maker = async_sessionmaker(bind=engine, expire_on_commit=False, autoflush=False)
    async with maker() as session:
        yield session
    await engine.dispose()


# ---------- build_conclusion_text ----------


def test_build_conclusion_text_joins_available_fields():
    """字段按序拼接，缺失字段跳过。"""
    text = TicketAiConclusionVectorService.build_conclusion_text(
        {"symptom": "支付超时", "root_cause": "网关超时过短", "fix_suggestion": "调大超时"}
    )
    assert "支付超时" in text and "网关超时过短" in text and "调大超时" in text
    assert text.index("支付超时") < text.index("网关超时过短") < text.index("调大超时")


def test_build_conclusion_text_empty_and_non_dict():
    """全空/非 dict 返回空串（无可向量化内容）。"""
    assert TicketAiConclusionVectorService.build_conclusion_text({}) == ""
    assert TicketAiConclusionVectorService.build_conclusion_text("not-dict") == ""


# ---------- vectorize_conclusion ----------


@pytest.mark.asyncio
async def test_vectorize_conclusion_skips_when_no_text(db_session):
    """结论无可向量化文本时静默返回 None。"""
    result = TicketAiConclusionVectorService.vectorize_conclusion(db_session, 1, {"confidence": 0.9})
    assert result is None


@pytest.mark.asyncio
async def test_vectorize_conclusion_skips_when_disabled(db_session):
    """相似度配置未启用时静默返回 None。"""
    result = TicketAiConclusionVectorService.vectorize_conclusion(
        db_session, 1, {"root_cause": "x"}, config={"enabled": False}
    )
    assert result is None


@pytest.mark.asyncio
async def test_vectorize_conclusion_idempotent_by_hash(db_session):
    """内容哈希未变化时复用旧记录，不触发外部 Embedding（embed 调用计数=1）。"""
    calls = {"n": 0}

    def _fake_embed(text, config=None, token_usage_out=None):
        calls["n"] += 1
        return [0.1] * 8

    analysis = {"symptom": "支付超时", "root_cause": "网关超时过短", "analysis_summary": "配置问题"}
    # 测试会话为 AsyncSession，显式传 config 避免服务走同步 SysConfig 查询
    test_config = {"enabled": True, "threshold": 0.05, "embedding": {"model": "local-hash", "version": "v1"}}
    saved: list = []  # 模拟落库状态，供第二次调用幂等查询

    def _fake_get_record(db_, object_type, object_id, model, version, embedding_scope="symptom"):
        return saved[0] if saved else None

    def _fake_upsert(db_, record):
        saved.append(record)
        return record

    with patch_embed(_fake_embed), \
         patch.object(conclusion_module.TicketDao, "get_embedding_record", side_effect=_fake_get_record), \
         patch.object(conclusion_module.TicketDao, "upsert_embedding_record", side_effect=_fake_upsert):
        first = TicketAiConclusionVectorService.vectorize_conclusion(db_session, 42, analysis, config=test_config)
        second = TicketAiConclusionVectorService.vectorize_conclusion(db_session, 42, analysis, config=test_config)

    assert calls["n"] == 1  # 第二次哈希命中复用，不再调用 embed
    assert first is not None and second is not None
    assert second is first  # 幂等复用返回同一条记录
    assert second.embedding_scope == SCOPE_ANALYSIS_CONCLUSION


def patch_embed(fake):
    """patch 仲裁服务命名空间下的 embed_text（服务经类引用调用）。"""
    from unittest.mock import patch

    return patch.object(
        conclusion_module.TicketEmbeddingService, "embed_text", side_effect=fake
    )


# ---------- search_similar_conclusions ----------


@pytest.mark.asyncio
async def test_search_returns_empty_when_disabled_or_blank(db_session):
    """配置未启用/检索文本为空返回空列表（旁路语义）。"""
    assert await run_search(db_session, "", config={"enabled": True}) == []
    assert await run_search(db_session, "支付超时", config={"enabled": False}) == []


async def run_search(db, text, **kwargs):
    """检索桥接（服务为同步实现，测试内直接调用）。"""
    return TicketAiConclusionVectorService.search_similar_conclusions(db, text, **kwargs)


@pytest.mark.asyncio
async def test_search_scores_and_excludes_self(db_session):
    """余弦打分排序 + 排除当前工单自身 + 文本截断。"""
    from unittest.mock import patch

    # 两个历史结论向量 + 当前工单自身结论
    vectors = {
        100: [1.0, 0.0, 0.0],
        200: [0.0, 1.0, 0.0],
        300: [0.9, 0.1, 0.0],  # 当前工单自身，应被排除
    }

    def _fake_embed(text, config=None, token_usage_out=None):
        return [1.0, 0.0, 0.0]  # 查询向量与工单100结论同向

    def _fake_get_ticket(db_, ticket_id):
        if ticket_id == 100:
            return SimpleTicket(100, "INC-100", "支付超时工单", {"root_cause": "网关超时过短" * 50, "confidence": 0.9})
        if ticket_id == 200:
            return SimpleTicket(200, "INC-200", "库存同步工单", {"root_cause": "库存接口超时"})
        return None

    with patch.object(conclusion_module.TicketEmbeddingService, "embed_text", side_effect=_fake_embed), \
         patch.object(conclusion_module.TicketDao, "get_ticket_by_id_sync", side_effect=_fake_get_ticket), \
         patch.object(
             conclusion_module.TicketDao,
             "iter_ticket_embedding_pages",
             side_effect=_fake_iter_pages(vectors),
         ):
        results = TicketAiConclusionVectorService.search_similar_conclusions(
            db_session,
            "支付超时",
            exclude_ticket_id=300,
            # 测试会话为 AsyncSession，显式传 config 避免服务走同步 SysConfig 查询
            config={"enabled": True, "threshold": 0.05, "embedding": {"model": "local-hash", "version": "v1"}},
        )

    assert [r["ticketId"] for r in results] == ["100"]  # 200 正交被低分过滤（threshold=0.05），300 被排除
    entry = results[0]
    assert len(entry["rootCause"]) <= 300  # 文本截断防预算膨胀
    assert entry["ticketNo"] == "INC-100" and entry["confidence"] == 0.9


class SimpleTicket:
    """轻量工单桩（仅检索条目加载所需字段）。"""

    def __init__(self, ticket_id, ticket_no, title, ai_analysis):
        self.ticket_id = ticket_id
        self.ticket_no = ticket_no
        self.title = title
        self.ai_analysis = ai_analysis


def _fake_iter_pages(vectors):
    """构造 iter_ticket_embedding_pages 的分页桩（单页返回全部记录）。"""

    def _iter(db, model, version, embedding_scope=None, page_size=None, object_ids=None):
        records = []
        for ticket_id, vec in vectors.items():
            records.append(
                EmbeddingRecord(
                    object_type="ticket",
                    object_id=ticket_id,
                    embedding_scope=SCOPE_ANALYSIS_CONCLUSION,
                    embedding_model=model,
                    embedding_version=version,
                    embedding_dimension=len(vec),
                    embedding=vec,
                    content_hash="x",
                    quality_status="ready",
                )
            )
        yield records

    return _iter


# ---------- search_similar_conclusions_async（异步链路回归，2026-11-17）----------

@pytest.mark.asyncio
async def test_search_async_returns_empty_when_disabled_or_blank(db_session):
    """异步版：配置未启用/检索文本为空返回空列表（旁路语义）。"""
    assert await TicketAiConclusionVectorService.search_similar_conclusions_async(
        db_session, "", config={"enabled": True}
    ) == []
    assert await TicketAiConclusionVectorService.search_similar_conclusions_async(
        db_session, "支付超时", config={"enabled": False}
    ) == []


@pytest.mark.asyncio
async def test_search_async_scores_and_excludes_self(db_session):
    """异步版：余弦打分排序 + 排除当前工单自身 + 文本截断（真实异步 ORM + mock embed）。

    回归背景：异步链路曾用 run_in_threadpool 把 AsyncSession 传进同步版导致
    'AsyncSession' object has no attribute 'query'（2026-11-17 prod 复现），
    本用例验证异步版在真实 AsyncSession 上可正常执行。
    """
    from unittest.mock import patch

    vectors = {
        100: [1.0, 0.0, 0.0],
        200: [0.0, 1.0, 0.0],
        300: [0.9, 0.1, 0.0],  # 当前工单自身，应被排除
    }

    async def _fake_embed_async(text, config=None, token_usage_out=None):
        return [1.0, 0.0, 0.0]  # 查询向量与工单100结论同向

    async def _fake_get_ticket(db_, ticket_id):
        if ticket_id == 100:
            return SimpleTicket(100, "INC-100", "支付超时工单", {"root_cause": "网关超时过短" * 50, "confidence": 0.9})
        if ticket_id == 200:
            return SimpleTicket(200, "INC-200", "库存同步工单", {"root_cause": "库存接口超时"})
        return None

    def _fake_iter_pages_async(vectors_):
        async def _iter(db, model, version, embedding_scope=None, page_size=None, object_ids=None):
            records = []
            for ticket_id, vec in vectors_.items():
                records.append(
                    EmbeddingRecord(
                        object_type="ticket",
                        object_id=ticket_id,
                        embedding_scope=SCOPE_ANALYSIS_CONCLUSION,
                        embedding_model=model,
                        embedding_version=version,
                        embedding_dimension=len(vec),
                        embedding=vec,
                        content_hash="x",
                        quality_status="ready",
                    )
                )
            yield records

        return _iter

    with patch.object(conclusion_module.TicketEmbeddingService, "embed_text_async", side_effect=_fake_embed_async), \
         patch.object(conclusion_module.TicketDao, "get_ticket_by_id", side_effect=_fake_get_ticket), \
         patch.object(
             conclusion_module.TicketDao,
             "iter_ticket_embedding_pages_async",
             side_effect=_fake_iter_pages_async(vectors),
         ):
        results = await TicketAiConclusionVectorService.search_similar_conclusions_async(
            db_session,
            "支付超时",
            exclude_ticket_id=300,
            config={"enabled": True, "threshold": 0.05, "embedding": {"model": "local-hash", "version": "v1"}},
        )

    assert [r["ticketId"] for r in results] == ["100"]  # 200 正交被低分过滤，300 被排除
    entry = results[0]
    assert len(entry["rootCause"]) <= 300
    assert entry["ticketNo"] == "INC-100" and entry["confidence"] == 0.9
