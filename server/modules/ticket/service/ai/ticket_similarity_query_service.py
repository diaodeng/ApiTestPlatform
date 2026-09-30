from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.service.ai.ticket_embedding_service import TicketEmbeddingService
from modules.ticket.service.ai.ticket_hybrid_similarity_service import TicketHybridSimilarityService


class TicketSimilarityQueryService:
    """
    工单相似查询服务，负责优先复用已保存向量查询相似工单。
    """

    @classmethod
    def search_similar_tickets_by_ticket(
        cls,
        query_db: Session,
        ticket_id: int,
        limit: int = 5,
    ) -> dict[str, Any]:
        """
        优先使用当前工单已保存向量查询相似工单；向量缺失或过期时刷新向量后再查询。
        :param query_db: 数据库会话
        :param ticket_id: 当前工单ID
        :param limit: 返回数量
        :return: 相似工单列表、向量状态和提示信息
        """
        ticket = TicketDao.get_ticket_by_id_sync(query_db, ticket_id)
        if not ticket:
            return {
                "similarTickets": [],
                "similarEmbeddingStatus": "missing",
                "similarEmbeddingMessage": "工单不存在，无法查询相似工单。",
            }
        similar_tickets = []
        symptom_tickets = []
        case_tickets = []
        similar_status = "disabled"
        similar_message = ""
        try:
            config = TicketEmbeddingService.get_similarity_config(query_db)
            embedding_context = TicketEmbeddingService.get_ticket_embedding_context(query_db, ticket, config)
            similar_status = embedding_context.get("status") or "disabled"
            similar_message = embedding_context.get("message") or ""
            if similar_status in {"missing", "stale"}:
                # 详情页要尽量给出可用相似工单；缓存不可用时按当前配置同步生成查询向量。
                rca_map = TicketDao.list_rca_by_ticket_ids_sync(query_db, [ticket.ticket_id])
                refreshed_record = TicketEmbeddingService.vectorize_ticket(
                    query_db,
                    ticket,
                    rca=rca_map.get(ticket.ticket_id),
                    config=config,
                )
                query_db.commit()
                embedding_context = {
                    "status": "ready",
                    "message": "当前工单向量已刷新后完成相似工单查询。",
                    "vector": refreshed_record.embedding,
                }
                similar_status = "ready"
                similar_message = embedding_context["message"]
            if similar_status == "ready":
                if getattr(ticket, "ticket_id", None) and hasattr(query_db, "query"):
                    symptom_tickets = TicketHybridSimilarityService.search_by_vector(
                        query_db,
                        ticket,
                        embedding_context.get("vector") or [],
                        limit,
                        config,
                        embedding_scopes=(TicketEmbeddingService.SCOPE_SYMPTOM,),
                        match_type="symptom",
                    )
                    case = TicketDao.get_ticket_similarity_case_sync(query_db, ticket_id)
                    if case and case.case_status in {"draft", "verified"}:
                        case_scopes = (
                            (TicketEmbeddingService.SCOPE_CASE_VERIFIED,)
                            if case.case_status == "verified"
                            else (TicketEmbeddingService.SCOPE_CASE_DRAFT,)
                        )
                        case_context = TicketEmbeddingService.get_ticket_embedding_context(
                            query_db, ticket, config, embedding_scope=case_scopes[0]
                        )
                        if case_context.get("status") == "ready":
                            case_tickets = TicketHybridSimilarityService.search_by_vector(
                                query_db,
                                ticket,
                                case_context.get("vector") or [],
                                limit,
                                config,
                                embedding_scopes=case_scopes,
                                match_type="case",
                                include_exact_signal_candidates=False,
                            )
                    similar_tickets = (symptom_tickets + case_tickets)[:limit]
                else:
                    similar_tickets = TicketEmbeddingService.search_tickets_by_vector(
                        query_db,
                        embedding_context.get("vector") or [],
                        limit,
                        config,
                        exclude_ticket_id=ticket_id,
                    )

        except Exception as exc:
            query_db.rollback()
            similar_status = "error"
            similar_message = f"相似工单查询失败：{exc}"
        return {
            "similarTickets": similar_tickets[:limit],
            "symptomTickets": symptom_tickets[:limit],
            "caseTickets": case_tickets[:limit],
            "similarEmbeddingStatus": similar_status,
            "similarEmbeddingMessage": similar_message,
        }

    @classmethod
    async def search_similar_tickets_by_ticket_async(
        cls,
        query_db: AsyncSession,
        ticket_id: int,
        limit: int = 5,
    ) -> dict[str, Any]:
        """
        优先使用当前工单已保存向量查询相似工单（异步主方法）。

        与同步版的差异：向量缺失（missing）或过期（stale）时不做补偿刷新——
        刷新需要同步调用外部 Embedding/Qdrant 并 commit，事件循环内禁止同步外发；
        此时返回 missing/stale 状态与提示信息，由前端引导手动重建向量。

        :param query_db: 异步数据库会话
        :param ticket_id: 当前工单ID
        :param limit: 返回数量
        :return: 相似工单列表、向量状态和提示信息
        """
        ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
        if not ticket:
            return {
                "similarTickets": [],
                "similarEmbeddingStatus": "missing",
                "similarEmbeddingMessage": "工单不存在，无法查询相似工单。",
            }
        similar_tickets = []
        symptom_tickets = []
        case_tickets = []
        similar_status = "disabled"
        similar_message = ""
        try:
            config = await TicketEmbeddingService.get_similarity_config_async(query_db)
            embedding_context = await TicketEmbeddingService.get_ticket_embedding_context_async(
                query_db, ticket, config
            )
            similar_status = embedding_context.get("status") or "disabled"
            similar_message = embedding_context.get("message") or ""
            if similar_status in {"missing", "stale"}:
                # 异步链路不做补偿刷新（外部 Embedding/Qdrant 外发须在同步域执行），
                # 直接沿用 missing/stale 状态返回提示。
                pass
            elif similar_status == "ready":
                if getattr(ticket, "ticket_id", None):
                    symptom_tickets = await TicketHybridSimilarityService.search_by_vector_async(
                        query_db,
                        ticket,
                        embedding_context.get("vector") or [],
                        limit,
                        config,
                        embedding_scopes=(TicketEmbeddingService.SCOPE_SYMPTOM,),
                        match_type="symptom",
                    )
                    case = await TicketDao.get_ticket_similarity_case(query_db, ticket_id)
                    if case and case.case_status in {"draft", "verified"}:
                        case_scopes = (
                            (TicketEmbeddingService.SCOPE_CASE_VERIFIED,)
                            if case.case_status == "verified"
                            else (TicketEmbeddingService.SCOPE_CASE_DRAFT,)
                        )
                        case_context = await TicketEmbeddingService.get_ticket_embedding_context_async(
                            query_db, ticket, config, embedding_scope=case_scopes[0]
                        )
                        if case_context.get("status") == "ready":
                            case_tickets = await TicketHybridSimilarityService.search_by_vector_async(
                                query_db,
                                ticket,
                                case_context.get("vector") or [],
                                limit,
                                config,
                                embedding_scopes=case_scopes,
                                match_type="case",
                                include_exact_signal_candidates=False,
                            )
                    similar_tickets = (symptom_tickets + case_tickets)[:limit]
        except Exception as exc:
            await query_db.rollback()
            similar_status = "error"
            similar_message = f"相似工单查询失败：{exc}"
        return {
            "similarTickets": similar_tickets[:limit],
            "symptomTickets": symptom_tickets[:limit],
            "caseTickets": case_tickets[:limit],
            "similarEmbeddingStatus": similar_status,
            "similarEmbeddingMessage": similar_message,
        }
