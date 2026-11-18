"""工单AI调用明细查询服务：调用链时间线与按工具聚合统计的编排。"""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from modules.ticket.dao.ticket_ai_call_record_dao import TicketAiCallRecordDao
from modules.ticket.entity.vo.ticket_ai_call_record_vo import (
    AiCallRecordModel,
    AiCallRecordTimelineModel,
    AiModelTurnStatModel,
    AiModelTurnStatResponseModel,
    AiToolCallStatModel,
    AiToolCallStatResponseModel,
)


class TicketAiCallRecordService:
    """工单AI调用明细查询服务。"""

    @classmethod
    def _to_record_model(cls, record) -> AiCallRecordModel:
        """实体转响应模型：雪花ID序列化为字符串（防前端精度丢失）。"""
        return AiCallRecordModel(
            id=str(record.id),
            ticket_id=str(record.ticket_id),
            diagnosis_task_id=record.diagnosis_task_id or "",
            audit_execution_id=str(record.audit_execution_id) if record.audit_execution_id else None,
            call_type=record.call_type,
            tool_name=record.tool_name or "",
            model_name=record.model_name or "",
            call_seq=record.call_seq,
            result_status=record.result_status,
            reject_reason=record.reject_reason or "",
            error_code=record.error_code,
            error_message=record.error_message,
            request_digest=record.request_digest or "",
            result_summary=record.result_summary or "",
            duration_ms=record.duration_ms,
            called_at=record.called_at,
        )

    @classmethod
    async def get_timeline_by_execution_services(
        cls, query_db: AsyncSession, audit_execution_id: int
    ) -> AiCallRecordTimelineModel | None:
        """按审计执行ID取调用链时间线（审计详情抽屉展示该次分析的全部调用）。

        :param query_db: 异步orm对象
        :param audit_execution_id: 审计执行ID
        :return: 时间线模型；审计记录存在但无明细时返回空列表
        """
        rows = await TicketAiCallRecordDao.list_by_execution(query_db, audit_execution_id)
        return AiCallRecordTimelineModel(
            audit_execution_id=str(audit_execution_id),
            diagnosis_task_id=rows[0].diagnosis_task_id if rows else "",
            total=len(rows),
            rows=[cls._to_record_model(row) for row in rows],
        )

    @classmethod
    async def get_timeline_by_task_services(
        cls, query_db: AsyncSession, diagnosis_task_id: str
    ) -> AiCallRecordTimelineModel:
        """按诊断任务ID取调用链时间线（工单详情按任务分组展示用）。"""
        rows = await TicketAiCallRecordDao.list_by_task(query_db, diagnosis_task_id)
        return AiCallRecordTimelineModel(
            audit_execution_id=str(rows[0].audit_execution_id) if rows and rows[0].audit_execution_id else None,
            diagnosis_task_id=diagnosis_task_id,
            total=len(rows),
            rows=[cls._to_record_model(row) for row in rows],
        )

    @classmethod
    async def get_tool_call_stats_services(
        cls,
        query_db: AsyncSession,
        ticket_id: int | None = None,
    ) -> AiToolCallStatResponseModel:
        """按工具聚合统计（全局或工单维度）。"""
        rows = await TicketAiCallRecordDao.aggregate_by_tool(query_db, ticket_id)
        return AiToolCallStatResponseModel(
            ticket_id=str(ticket_id) if ticket_id is not None else None,
            total_calls=sum(row["total"] for row in rows),
            rows=[
                AiToolCallStatModel(
                    tool_name=row["toolName"],
                    total=row["total"],
                    success=row["success"],
                    failed=row["failed"],
                    rejected=row["rejected"],
                    avg_duration_ms=row["avgDurationMs"],
                )
                for row in rows
            ],
        )

    @classmethod
    async def get_model_turn_stats_services(
        cls,
        query_db: AsyncSession,
        ticket_id: int | None = None,
    ) -> AiModelTurnStatResponseModel:
        """按模型聚合 LLM 逐轮请求统计（全局或工单维度）。"""
        rows = await TicketAiCallRecordDao.aggregate_by_model(query_db, ticket_id)
        return AiModelTurnStatResponseModel(
            ticket_id=str(ticket_id) if ticket_id is not None else None,
            total_turns=sum(row["turns"] for row in rows),
            total_input_tokens=sum(row["inputTokens"] for row in rows),
            total_output_tokens=sum(row["outputTokens"] for row in rows),
            rows=[
                AiModelTurnStatModel(
                    model_name=row["modelName"],
                    turns=row["turns"],
                    input_tokens=row["inputTokens"],
                    output_tokens=row["outputTokens"],
                )
                for row in rows
            ],
        )
