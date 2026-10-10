from concurrent.futures import ThreadPoolExecutor
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from config.database import SessionLocal
from modules.ticket.dao.ticket_dao import TicketDao
from modules.ticket.service.ai.ticket_embedding_service import TicketEmbeddingService
from modules.ticket.service.ai.ticket_similar_result_cache_service import TicketSimilarResultCacheService
from utils.log_util import logger


class TicketVectorRefreshService:
    """
    工单向量内容变更刷新服务。

    背景：向量化文本由标题、描述、AI 摘要（ai_analysis.analysis_summary）和 AI 译文
    （extra_data.ai_translation）等字段构成，任何一处变更都会使已存向量的内容哈希过期。
    历史 AI 分析、手动翻译等内容变更落库后没有刷新向量，导致"当前工单向量已过期"提示
    无法自愈；手动保存链路则是内联同步调用外部 Embedding，保存接口被拖慢。

    本服务统一收敛"内容变更提交后刷新向量"的能力，规则如下：
    - 刷新按内容哈希幂等，内容未变化时直接复用已有向量，不产生外部 Embedding 调用；
    - 后台刷新在独立会话的线程池中执行（与相似案例索引同模式），调用方必须在事务提交后
      才投递，刷新失败不影响业务主流程；
    - 异步链路（相似查询补偿、手动翻译）提供 await 版本，在事件循环内直接完成刷新；
    - 刷新成功后失效该工单的相似结果缓存，避免读到旧结果。
    """

    _refresh_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="ticket-vector-refresh")

    @classmethod
    def submit_ticket_vector_refresh(cls, ticket_id: int, *, scene: str | None = None, source: str = "") -> bool:
        """
        事务提交后按工单投递向量刷新后台任务。
        :param ticket_id: 工单ID
        :param scene: 可选场景编码（如 manualUpdate），传入时按场景开关判断是否刷新；
            不传则视为内容变更正确性刷新，始终执行（哈希幂等兜底成本）。
        :param source: 刷新来源标识，用于日志追踪（如 manual_update/ai_analysis）。
        :return: 后台任务是否成功提交。
        """
        try:
            cls._refresh_executor.submit(
                cls.refresh_ticket_vector_with_independent_session,
                int(ticket_id),
                str(scene) if scene else None,
                str(source or ""),
            )
            logger.info(
                f"工单向量刷新任务已提交: ticket_id={ticket_id}, scene={scene or '-'}, source={source or '-'}"
            )
            return True
        except Exception as exc:
            logger.error(f"工单向量刷新任务提交失败: ticket_id={ticket_id}, scene={scene or '-'}, error={exc}")
            return False

    @classmethod
    def refresh_ticket_vector_with_independent_session(
        cls, ticket_id: int, scene: str | None = None, source: str = "", trace_id: str | None = None
    ) -> dict[str, Any]:
        """
        使用独立会话在后台线程中刷新工单向量，避免外部 Embedding 阻塞业务事务。
        :param ticket_id: 工单ID
        :param scene: 可选场景编码，传入时按场景开关判断是否刷新。
        :param source: 刷新来源标识。
        :param trace_id: 日志追踪ID，预留与业务链路串联。
        :return: 刷新结果摘要。
        """
        del trace_id
        with SessionLocal() as db:
            return cls.refresh_ticket_vector(db, ticket_id, scene=scene, source=source)

    @classmethod
    def refresh_ticket_vector(
        cls, db: Session, ticket_id: int, *, scene: str | None = None, source: str = ""
    ) -> dict[str, Any]:
        """
        在给定同步会话中刷新工单向量并失效相似结果缓存（哈希幂等）。
        刷新失败只记录告警并回滚本次刷新，不向调用方抛出异常。
        :param db: 同步数据库会话（由调用方决定会话归属，本方法提交本次刷新变更）。
        :param ticket_id: 工单ID
        :param scene: 可选场景编码，传入时按场景开关判断是否刷新。
        :param source: 刷新来源标识。
        :return: 刷新结果摘要：refreshed=向量是否可用，status=ready/skipped/failed，message=说明。
        """
        try:
            config = TicketEmbeddingService.get_similarity_config(db)
            if not config.get("enabled", True):
                return {"refreshed": False, "status": "skipped", "message": "相似工单检索未启用，跳过向量刷新"}
            ticket = TicketDao.get_ticket_by_id_sync(db, ticket_id)
            if not ticket:
                return {"refreshed": False, "status": "skipped", "message": "工单不存在，跳过向量刷新"}
            if scene:
                refreshed = TicketEmbeddingService.vectorize_ticket_for_scene(db, ticket, scene)
                if not refreshed:
                    return {
                        "refreshed": False,
                        "status": "skipped",
                        "message": f"场景 {scene} 未启用向量刷新",
                    }
            else:
                rca_map = TicketDao.list_rca_by_ticket_ids_sync(db, [ticket_id])
                TicketEmbeddingService.vectorize_ticket(db, ticket, rca=rca_map.get(ticket_id), config=config)
                # 内容变更会改变相似结果，向量刷新成功后失效该工单的相似结果缓存
                TicketSimilarResultCacheService.invalidate_ticket(ticket_id)
            db.commit()
            logger.info(
                f"工单向量刷新完成: ticket_id={ticket_id}, scene={scene or '-'}, source={source or '-'}"
            )
            return {"refreshed": True, "status": "ready", "message": ""}
        except Exception as exc:
            db.rollback()
            logger.warning(
                f"工单向量刷新失败: ticket_id={ticket_id}, scene={scene or '-'}, "
                f"source={source or '-'}, error={exc}"
            )
            return {"refreshed": False, "status": "failed", "message": str(exc)}

    @classmethod
    async def refresh_ticket_vector_async(
        cls, query_db: AsyncSession, ticket_id: int, *, source: str = ""
    ) -> dict[str, Any]:
        """
        在异步会话中刷新工单向量并失效相似结果缓存（哈希幂等）。
        外部 Embedding 调用已 await 化（vectorize_ticket_async），事件循环内可直接完成；
        刷新失败只记录告警并回滚本次刷新，不向调用方抛出异常。
        :param query_db: 异步数据库会话（本方法提交本次刷新变更）。
        :param ticket_id: 工单ID
        :param source: 刷新来源标识（如 similar_query_compensation/manual_translation）。
        :return: 刷新结果摘要：refreshed=向量是否可用，status=ready/skipped/failed，message=说明。
        """
        try:
            config = await TicketEmbeddingService.get_similarity_config_async(query_db)
            if not config.get("enabled", True):
                return {"refreshed": False, "status": "skipped", "message": "相似工单检索未启用，跳过向量刷新"}
            ticket = await TicketDao.get_ticket_by_id(query_db, ticket_id)
            if not ticket:
                return {"refreshed": False, "status": "skipped", "message": "工单不存在，跳过向量刷新"}
            rca_map = await TicketDao.list_rca_by_ticket_ids(query_db, [ticket_id])
            await TicketEmbeddingService.vectorize_ticket_async(
                query_db, ticket, rca=rca_map.get(ticket_id), config=config
            )
            # 内容变更会改变相似结果，向量刷新成功后失效该工单的相似结果缓存
            TicketSimilarResultCacheService.invalidate_ticket(ticket_id)
            await query_db.commit()
            logger.info(f"工单向量异步刷新完成: ticket_id={ticket_id}, source={source or '-'}")
            return {"refreshed": True, "status": "ready", "message": ""}
        except Exception as exc:
            await query_db.rollback()
            logger.warning(
                f"工单向量异步刷新失败: ticket_id={ticket_id}, source={source or '-'}, error={exc}"
            )
            return {"refreshed": False, "status": "failed", "message": str(exc)}
