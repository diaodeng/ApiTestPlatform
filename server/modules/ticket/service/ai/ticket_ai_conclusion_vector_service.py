"""历史 AI 分析结论向量化与相似检索（历史案例自动关联，阶段四）。

背景（2026-11-17）：
- 下发时的相似工单（similarTickets）基于工单症状向量（title+description），
  只能关联"症状相似"的历史工单，带不出历史任务的**分析结论**（根因/修复建议）。
- 本服务把每次 AI 分析任务成功后的结构化结论（root_cause/analysis_summary/
  symptom/fix_suggestion）向量化落库（EmbeddingRecord，object_type=ticket、
  scope=analysis_conclusion、object_id=ticket_id），后续新工单分析时按当前
  工单症状文本检索历史结论，注入 `similarAnalysis` 上下文——AI 可直接复用
  历史根因与修复建议，缩短排查路径。

行为口径：
- 向量化为 best-effort 旁路：任务成功钩子中失败只记日志，不影响任务状态；
  外部 Embedding 不可用（严格不回退）时静默跳过，下次任务成功再补。
- 幂等：内容哈希（结论文本+配置）不变时跳过外部请求（与工单向量同口径）。
- 检索为独立 scope 扫描（复用分页扫描防内存膨胀），只返回 conclusion 维度
  命中，与 symptom 维度的 similarTickets 互补不重叠。

线程模型：同步实现（DB+HTTP），任务成功钩子用 submit 后台线程执行
（参照 TicketVectorRefreshService 模式，独立会话不占请求会话）。
"""

from __future__ import annotations

import json
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from typing import Any

from loguru import logger
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.entity.do.ticket_do import EmbeddingRecord
from modules.ticket.service.ai.ticket_embedding_service import TicketEmbeddingService

# 分析结论向量用途（EmbeddingRecord.embedding_scope）
SCOPE_ANALYSIS_CONCLUSION = "analysis_conclusion"
# 单任务注入的历史结论条数上限
SIMILAR_ANALYSIS_MAX_ITEMS = 3
# 检索返回的结论文本字段截断长度（防 prompt 预算膨胀）
_CONCLUSION_TEXT_MAX_CHARS = 300


class TicketAiConclusionVectorService:
    """AI 分析结论向量服务：成功任务结论向量化 + 历史结论相似检索。"""

    # 后台向量化线程池（独立于业务线程池，与工单向量刷新同模式）
    _vectorize_executor = ThreadPoolExecutor(max_workers=1, thread_name_prefix="ai-conclusion-vector")

    @classmethod
    def build_conclusion_text(cls, analysis_result: dict[str, Any]) -> str:
        """把结构化分析结论拼为向量化文本（缺失字段跳过，全空返回空串）。

        文本组成（按信息量排序）：症状 → 根因 → 分析摘要 → 修复建议 → 风险项。
        :param analysis_result: AI 分析结构化结果
        :return: 拼接文本，无有效内容时为空串
        """
        if not isinstance(analysis_result, dict):
            return ""
        parts: list[str] = []
        for key in ("symptom", "root_cause", "analysis_summary", "fix_suggestion"):
            value = str(analysis_result.get(key) or "").strip()
            if value:
                parts.append(value)
        risk_items = analysis_result.get("risk_items")
        if isinstance(risk_items, list):
            for item in risk_items[:3]:
                text = str(item.get("description") or item.get("risk") or item or "").strip()
                if text:
                    parts.append(text)
                    break
        return "\n".join(parts).strip()

    @classmethod
    def vectorize_conclusion(
        cls,
        db: Session,
        ticket_id: int,
        analysis_result: dict[str, Any],
        config: dict[str, Any] | None = None,
        force_rebuild: bool = False,
    ) -> EmbeddingRecord | None:
        """把一次成功分析的结构化结论向量化落库（幂等，异常上抛由调用方兜底）。

        :param db: 同步数据库会话（独立会话，调用方负责 commit）
        :param ticket_id: 工单ID（object_id=ticket_id，object_type=ticket）
        :param analysis_result: 结构化分析结果
        :param config: 相似度配置（None 时读取当前配置）
        :param force_rebuild: 是否强制重建（默认按内容哈希幂等跳过）
        :return: 向量记录；结论无可向量化文本时返回 None
        """
        text = cls.build_conclusion_text(analysis_result)
        if not text:
            logger.info(f"分析结论无可向量化文本，跳过: ticket_id={ticket_id}")
            return None
        active_config = config or TicketEmbeddingService.get_similarity_config(db)
        if not active_config.get("enabled", True):
            logger.info(f"相似度配置未启用，跳过结论向量化: ticket_id={ticket_id}")
            return None
        embedding_config = (
            active_config.get("embedding") if isinstance(active_config.get("embedding"), dict) else {}
        )
        model = str(embedding_config.get("model") or TicketEmbeddingService.MODEL)
        version = str(embedding_config.get("version") or TicketEmbeddingService.VERSION)
        content_hash = TicketEmbeddingService._embedding_content_hash(
            text, {**active_config, "embeddingScope": SCOPE_ANALYSIS_CONCLUSION}
        )
        existing = TicketDao.get_embedding_record(
            db, "ticket", ticket_id, model, version, embedding_scope=SCOPE_ANALYSIS_CONCLUSION
        )
        if TicketEmbeddingService._can_reuse_embedding_record(
            existing, content_hash, len(existing.embedding) if existing else 0, force_rebuild
        ):
            logger.info(f"分析结论向量未变化，跳过重建: ticket_id={ticket_id}")
            return existing
        vector = TicketEmbeddingService.embed_text(text, active_config)
        record = EmbeddingRecord(
            object_type="ticket",
            object_id=ticket_id,
            embedding_scope=SCOPE_ANALYSIS_CONCLUSION,
            embedding_model=model,
            embedding_version=version,
            embedding_dimension=len(vector),
            embedding=vector,
            content_hash=content_hash,
            metadata_snapshot={
                "source": "ai_analysis_task",
                "conclusionChars": len(text),
                "confidence": analysis_result.get("confidence"),
            },
            quality_status="ready",
            create_time=datetime.now(),
        )
        saved = TicketDao.upsert_embedding_record(db, record)
        logger.info(
            f"分析结论向量已落库: ticket_id={ticket_id}, dimension={len(vector)}, "
            f"hash={content_hash[:12]}"
        )
        return saved

    @classmethod
    def submit_vectorize_conclusion(
        cls,
        ticket_id: int,
        analysis_result: dict[str, Any],
    ) -> bool:
        """后台线程执行结论向量化（fire-and-forget，失败只记日志）。

        任务成功主链路调用：独立 DB 会话（不占请求/任务会话），任何异常
        （外部 Embedding 不可用/DB 异常）只告警，不影响任务成功状态。
        调用方必须在事务提交后才投递（与工单向量刷新同口径）。
        :param ticket_id: 工单ID
        :param analysis_result: 结构化分析结果
        :return: 后台任务是否成功提交
        """
        try:
            snapshot = json.loads(json.dumps(analysis_result, ensure_ascii=False, default=str))
            cls._vectorize_executor.submit(cls._vectorize_in_background, ticket_id, snapshot)
            logger.info(f"分析结论向量化任务已提交: ticket_id={ticket_id}")
            return True
        except Exception as exc:
            logger.error(f"分析结论向量化任务提交失败: ticket_id={ticket_id}, error={exc}")
            return False

    @classmethod
    def _vectorize_in_background(cls, ticket_id: int, analysis_result: dict[str, Any]) -> None:
        """后台向量化实现体（独立会话，异常全吞）。"""
        from config.database import SessionLocal

        db = SessionLocal()
        try:
            cls.vectorize_conclusion(db, ticket_id, analysis_result)
            db.commit()
        except Exception as exc:
            db.rollback()
            logger.warning(
                f"分析结论向量化失败（跳过，不影响任务）: ticket_id={ticket_id}, "
                f"error={type(exc).__name__}: {exc}"
            )
        finally:
            db.close()

    @classmethod
    def search_similar_conclusions(
        cls,
        db: Session,
        search_text: str,
        limit: int = SIMILAR_ANALYSIS_MAX_ITEMS,
        exclude_ticket_id: int | None = None,
        config: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """按文本检索历史分析结论（scope=analysis_conclusion 独立扫描）。

        相似度配置未启用/Provider 不支持时返回空列表（旁路语义，不抛错）。
        :param db: 同步数据库会话
        :param search_text: 检索文本（当前工单症状）
        :param limit: 返回条数上限
        :param exclude_ticket_id: 排除的工单ID（当前工单自身）
        :param config: 相似度配置
        :return: 结论列表（ticketId/ticketNo/rootCause/summary/fixSuggestion/score）
        """
        if not str(search_text or "").strip():
            return []
        active_config = config or TicketEmbeddingService.get_similarity_config(db)
        if not active_config.get("enabled", True):
            return []
        embedding_config = (
            active_config.get("embedding") if isinstance(active_config.get("embedding"), dict) else {}
        )
        model = str(embedding_config.get("model") or TicketEmbeddingService.MODEL)
        version = str(embedding_config.get("version") or TicketEmbeddingService.VERSION)
        try:
            query_vector = TicketEmbeddingService.embed_text(search_text, active_config)
        except TicketEmbeddingService.ExternalEmbeddingUnavailableError as exc:
            logger.warning(f"历史结论检索 Embedding 不可用，跳过: error={exc}")
            return []
        scored = cls._score_conclusion_records(db, query_vector, model, version, active_config, exclude_ticket_id)
        if not scored:
            return []
        ranked = sorted(scored.items(), key=lambda item: item[1], reverse=True)[: max(int(limit or 3), 1)]
        results: list[dict[str, Any]] = []
        for ticket_id, score in ranked:
            entry = cls._load_conclusion_entry(db, ticket_id, score)
            if entry:
                results.append(entry)
        return results

    @classmethod
    def _score_conclusion_records(
        cls,
        db: Session,
        query_vector: list[float],
        model: str,
        version: str,
        config: dict[str, Any],
        exclude_ticket_id: int | None,
    ) -> dict[int, float]:
        """扫描 conclusion scope 向量记录计算余弦相似度（复用工单向量分页扫描）。

        借道 iter_ticket_embedding_pages 的 scope 参数只扫 conclusion 记录，
        分页防内存膨胀口径与工单向量检索一致。
        """
        threshold = TicketEmbeddingService._safe_float(config.get("threshold"), 0.05, -1.0, 1.0)
        scored: dict[int, float] = {}
        for page in TicketDao.iter_ticket_embedding_pages(
            db,
            model,
            version,
            embedding_scope=SCOPE_ANALYSIS_CONCLUSION,
            page_size=TicketEmbeddingService.EMBEDDING_SCAN_PAGE_SIZE,
        ):
            for record in page:
                if not isinstance(record.embedding, list) or not record.embedding:
                    continue
                if exclude_ticket_id and record.object_id == exclude_ticket_id:
                    continue
                score = TicketEmbeddingService._cosine(query_vector, record.embedding)
                if score >= threshold:
                    scored[record.object_id] = score
        return scored

    @classmethod
    def _load_conclusion_entry(cls, db: Session, ticket_id: int, score: float) -> dict[str, Any] | None:
        """加载结论关联的工单与最近一次成功分析结果（文本字段截断防预算膨胀）。"""
        # 同步链路使用过渡变体 get_ticket_by_id_sync（get_ticket_by_id 为异步方法）
        ticket = TicketDao.get_ticket_by_id_sync(db, ticket_id)
        if ticket is None:
            return None
        analysis_result: dict[str, Any] = {}
        raw = getattr(ticket, "ai_analysis", None)
        if isinstance(raw, dict):
            analysis_result = raw
        elif isinstance(raw, str) and raw.strip():
            try:
                analysis_result = json.loads(raw)
            except (TypeError, ValueError):
                analysis_result = {}

        def _cut(key: str) -> str:
            value = str(analysis_result.get(key) or "").strip()
            return value[:_CONCLUSION_TEXT_MAX_CHARS]

        return {
            "ticketId": str(ticket.ticket_id),
            "ticketNo": str(ticket.ticket_no or ""),
            "title": str(ticket.title or "")[:120],
            "rootCause": _cut("root_cause"),
            "analysisSummary": _cut("analysis_summary"),
            "fixSuggestion": _cut("fix_suggestion"),
            "confidence": analysis_result.get("confidence"),
            "score": round(float(score), 4),
        }

    @classmethod
    async def search_similar_conclusions_async(
        cls,
        db: AsyncSession,
        search_text: str,
        limit: int = SIMILAR_ANALYSIS_MAX_ITEMS,
        exclude_ticket_id: int | None = None,
        config: dict[str, Any] | None = None,
    ) -> list[dict[str, Any]]:
        """按文本检索历史分析结论（异步主方法，语义与同步版一致）。

        异步链路（如 AI 分析上下文构建）直接 await 调用，禁止再把 AsyncSession
        包进 run_in_threadpool 调同步版——同步版内部 db.query 会直接抛
        'AsyncSession' object has no attribute 'query'（2026-11-17 prod 复现）。
        相似度配置未启用/Embedding 不可用时返回空列表（旁路语义，不抛错）。
        :param db: 异步数据库会话
        :param search_text: 检索文本（当前工单症状）
        :param limit: 返回条数上限
        :param exclude_ticket_id: 排除的工单ID（当前工单自身）
        :param config: 相似度配置（None 时异步读取当前配置）
        :return: 结论列表（ticketId/ticketNo/rootCause/summary/fixSuggestion/score）
        """
        if not str(search_text or "").strip():
            return []
        active_config = config or await TicketEmbeddingService.get_similarity_config_async(db)
        if not active_config.get("enabled", True):
            return []
        embedding_config = (
            active_config.get("embedding") if isinstance(active_config.get("embedding"), dict) else {}
        )
        model = str(embedding_config.get("model") or TicketEmbeddingService.MODEL)
        version = str(embedding_config.get("version") or TicketEmbeddingService.VERSION)
        try:
            query_vector = await TicketEmbeddingService.embed_text_async(search_text, active_config)
        except TicketEmbeddingService.ExternalEmbeddingUnavailableError as exc:
            logger.warning(f"历史结论检索 Embedding 不可用，跳过: error={exc}")
            return []
        scored = await cls._score_conclusion_records_async(
            db, query_vector, model, version, active_config, exclude_ticket_id
        )
        if not scored:
            return []
        ranked = sorted(scored.items(), key=lambda item: item[1], reverse=True)[: max(int(limit or 3), 1)]
        results: list[dict[str, Any]] = []
        for ticket_id, score in ranked:
            entry = await cls._load_conclusion_entry_async(db, ticket_id, score)
            if entry:
                results.append(entry)
        return results

    @classmethod
    async def _score_conclusion_records_async(
        cls,
        db: AsyncSession,
        query_vector: list[float],
        model: str,
        version: str,
        config: dict[str, Any],
        exclude_ticket_id: int | None,
    ) -> dict[int, float]:
        """异步扫描 conclusion scope 向量记录计算余弦相似度（语义与同步版一致）。

        借道 iter_ticket_embedding_pages_async 的 scope 参数只扫 conclusion 记录，
        分页防内存膨胀口径与工单向量检索一致；页处理完毕把页内向量记录
        expunge 出会话身份映射，防止跨页累积（异步链路禁止 expire_all）。
        """
        threshold = TicketEmbeddingService._safe_float(config.get("threshold"), 0.05, -1.0, 1.0)
        scored: dict[int, float] = {}
        async for page in TicketDao.iter_ticket_embedding_pages_async(
            db,
            model,
            version,
            embedding_scope=SCOPE_ANALYSIS_CONCLUSION,
            page_size=TicketEmbeddingService.EMBEDDING_SCAN_PAGE_SIZE,
        ):
            for record in page:
                if not isinstance(record.embedding, list) or not record.embedding:
                    continue
                if exclude_ticket_id and record.object_id == exclude_ticket_id:
                    continue
                score = TicketEmbeddingService._cosine(query_vector, record.embedding)
                if score >= threshold:
                    scored[record.object_id] = score
            # 页处理完毕立即把页内向量实体移出会话身份映射，防止跨页累积
            # （口径与工单向量检索 _expunge_page_records_async 一致）
            TicketEmbeddingService._expunge_page_records_async(db, page)
        return scored

    @classmethod
    async def _load_conclusion_entry_async(
        cls, db: AsyncSession, ticket_id: int, score: float
    ) -> dict[str, Any] | None:
        """加载结论关联的工单与最近一次成功分析结果（异步版，语义与同步版一致）。"""
        ticket = await TicketDao.get_ticket_by_id(db, ticket_id)
        if ticket is None:
            return None
        analysis_result: dict[str, Any] = {}
        raw = getattr(ticket, "ai_analysis", None)
        if isinstance(raw, dict):
            analysis_result = raw
        elif isinstance(raw, str) and raw.strip():
            try:
                analysis_result = json.loads(raw)
            except (TypeError, ValueError):
                analysis_result = {}

        def _cut(key: str) -> str:
            value = str(analysis_result.get(key) or "").strip()
            return value[:_CONCLUSION_TEXT_MAX_CHARS]

        return {
            "ticketId": str(ticket.ticket_id),
            "ticketNo": str(ticket.ticket_no or ""),
            "title": str(ticket.title or "")[:120],
            "rootCause": _cut("root_cause"),
            "analysisSummary": _cut("analysis_summary"),
            "fixSuggestion": _cut("fix_suggestion"),
            "confidence": analysis_result.get("confidence"),
            "score": round(float(score), 4),
        }
