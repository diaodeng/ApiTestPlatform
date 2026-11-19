"""工单AI调用明细 DAO：只封装查询与持久化，不处理业务状态机。

写入：MCP 回调链路埋点落一行调用事件（不提交——事务边界由调用方控制）；
查询：按审计执行ID/任务取调用链时间线、按工具维度聚合统计。
"""

from __future__ import annotations

from sqlalchemy import case, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from modules.ticket.entity.do.ticket_ai_call_record_do import TicketAiCallRecord


class TicketAiCallRecordDao:
    """工单AI调用明细数据访问。"""

    @classmethod
    async def insert_record(cls, db: AsyncSession, record: TicketAiCallRecord) -> None:
        """写入一条调用明细（不提交——由调用方控制事务边界）。"""
        db.add(record)
        await db.flush()

    @classmethod
    async def count_by_task(cls, db: AsyncSession, diagnosis_task_id: str) -> int:
        """统计任务已落库的明细条数（用于计算 call_seq 序号）。"""
        stmt = (
            select(func.count())
            .select_from(TicketAiCallRecord)
            .where(TicketAiCallRecord.diagnosis_task_id == str(diagnosis_task_id or ""))
        )
        return int((await db.execute(stmt)).scalar() or 0)

    @classmethod
    async def list_by_task(
        cls,
        db: AsyncSession,
        diagnosis_task_id: str,
        limit: int = 500,
    ) -> list[TicketAiCallRecord]:
        """按诊断任务取全部调用明细（called_at 升序，即调用链时间线）。"""
        stmt = (
            select(TicketAiCallRecord)
            .where(TicketAiCallRecord.diagnosis_task_id == str(diagnosis_task_id or ""))
            .order_by(TicketAiCallRecord.called_at.asc(), TicketAiCallRecord.id.asc())
            .limit(max(1, limit))
        )
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def list_by_execution(
        cls,
        db: AsyncSession,
        audit_execution_id: int,
        limit: int = 500,
    ) -> list[TicketAiCallRecord]:
        """按审计执行ID取调用明细（审计详情页展示该次分析的全部调用链）。"""
        stmt = (
            select(TicketAiCallRecord)
            .where(TicketAiCallRecord.audit_execution_id == int(audit_execution_id))
            .order_by(TicketAiCallRecord.called_at.asc(), TicketAiCallRecord.id.asc())
            .limit(max(1, limit))
        )
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def list_by_ticket(
        cls,
        db: AsyncSession,
        ticket_id: int,
        limit: int = 500,
    ) -> list[TicketAiCallRecord]:
        """按工单取调用明细（工单详情弹窗按任务分组展示）。"""
        stmt = (
            select(TicketAiCallRecord)
            .where(TicketAiCallRecord.ticket_id == int(ticket_id))
            .order_by(TicketAiCallRecord.called_at.desc(), TicketAiCallRecord.id.desc())
            .limit(max(1, limit))
        )
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def aggregate_by_tool(
        cls,
        db: AsyncSession,
        ticket_id: int | None = None,
    ) -> list[dict]:
        """按工具维度聚合：次数/成功/失败/被拒/平均耗时。

        :param ticket_id: 提供时只统计该工单，否则全局统计
        :return: [{tool_name, total, success, failed, rejected, avg_duration_ms}]
        """
        conditions = [TicketAiCallRecord.call_type == "mcp_tool"]
        if ticket_id is not None:
            conditions.append(TicketAiCallRecord.ticket_id == int(ticket_id))
        stmt = select(
            TicketAiCallRecord.tool_name,
            func.count().label("total"),
            func.sum(
                case((TicketAiCallRecord.result_status == "success", 1), else_=0)
            ).label("success"),
            func.sum(
                case((TicketAiCallRecord.result_status == "failed", 1), else_=0)
            ).label("failed"),
            func.sum(
                case((TicketAiCallRecord.result_status == "rejected", 1), else_=0)
            ).label("rejected"),
            func.avg(TicketAiCallRecord.duration_ms).label("avg_duration_ms"),
        ).where(*conditions)
        stmt = stmt.group_by(TicketAiCallRecord.tool_name).order_by(func.count().desc())
        rows = (await db.execute(stmt)).all()
        return [
            {
                "toolName": row.tool_name,
                "total": int(row.total or 0),
                "success": int(row.success or 0),
                "failed": int(row.failed or 0),
                "rejected": int(row.rejected or 0),
                "avgDurationMs": int(row.avg_duration_ms or 0),
            }
            for row in rows
        ]

    @classmethod
    async def aggregate_by_model(
        cls,
        db: AsyncSession,
        ticket_id: int | None = None,
    ) -> list[dict]:
        """按模型维度聚合 llm_turn 行：轮次数与 token 总量。

        :param ticket_id: 提供时只统计该工单，否则全局统计
        :return: [{modelName, turns, inputTokens, outputTokens, cachedInputTokens}]
        """
        conditions = [TicketAiCallRecord.call_type == "llm_turn"]
        if ticket_id is not None:
            conditions.append(TicketAiCallRecord.ticket_id == int(ticket_id))
        stmt = select(
            TicketAiCallRecord.model_name,
            func.count().label("turns"),
            func.sum(TicketAiCallRecord.input_tokens).label("input_tokens"),
            func.sum(TicketAiCallRecord.output_tokens).label("output_tokens"),
        ).where(*conditions)
        stmt = stmt.group_by(TicketAiCallRecord.model_name).order_by(func.count().desc())
        rows = (await db.execute(stmt)).all()
        # 缓存命中计入在 input 内（客户端口径：inputTokens 含缓存），不单列求和
        return [
            {
                "modelName": row.model_name or "(未知)",
                "turns": int(row.turns or 0),
                "inputTokens": int(row.input_tokens or 0),
                "outputTokens": int(row.output_tokens or 0),
            }
            for row in rows
        ]
