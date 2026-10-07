from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.service.ai.ticket_embedding_service import TicketEmbeddingService
from modules.ticket.service.ai.ticket_hybrid_similarity_service import TicketHybridSimilarityService
from modules.ticket.service.ai.ticket_vector_refresh_service import TicketVectorRefreshService


class TicketSimilarityQueryService:
    """
    工单相似查询服务，负责优先复用已保存向量查询相似工单。
    """

    @classmethod
    async def search_similar_tickets_by_ticket_async(
        cls,
        query_db: AsyncSession,
        ticket_id: int,
        limit: int = 5,
    ) -> dict[str, Any]:
        """
        优先使用当前工单已保存向量查询相似工单（异步主方法）。

        向量缺失（missing）或过期（stale）时在异步域内补偿刷新：外部 Embedding 调用已
        await 化（vectorize_ticket_async），事件循环内可直接完成刷新+查询，语义与同步版
        一致。刷新失败时回落 missing/stale 状态与提示信息，由每日兜底重建任务或下次查询
        再次补偿，不阻塞工单详情的正常访问。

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
                # 异步补偿刷新：按当前配置重生成向量（哈希幂等，内容未变零外部调用）。
                # 刷新失败（外部 Embedding 不可用/超时）时保持原状态与提示，不抛出。
                refresh_result = await TicketVectorRefreshService.refresh_ticket_vector_async(
                    query_db, ticket.ticket_id, source="similar_query_compensation"
                )
                if refresh_result.get("status") == "ready":
                    embedding_context = await TicketEmbeddingService.get_ticket_embedding_context_async(
                        query_db, ticket, config
                    )
                    if embedding_context.get("status") == "ready":
                        similar_status = "ready"
                        similar_message = "当前工单向量已刷新后完成相似工单查询。"
            if similar_status == "ready":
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
