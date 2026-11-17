"""后端日志探查拉取记录 DAO：只封装查询与持久化，不处理业务状态机。

写入：fetch（registerContent=true）成功/部分成功后落一条记录；
查询：历史拉取页签分页列表（按创建时间倒序，可按工单/Agent/查询模式过滤）。
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from modules.ticket.entity.do.ticket_backend_log_probe_record_do import TicketBackendLogProbeRecord


class TicketBackendLogProbeRecordDao:
    """探查拉取记录数据访问。"""

    @classmethod
    async def insert_record(cls, db: AsyncSession, record: TicketBackendLogProbeRecord) -> None:
        """写入一条拉取记录（不提交——由调用方控制事务边界）。"""
        db.add(record)
        await db.flush()

    @classmethod
    async def get_record_by_id(cls, db: AsyncSession, record_id: int) -> TicketBackendLogProbeRecord | None:
        """按主键查记录（重拉回填参数用）。"""
        result = await db.execute(
            select(TicketBackendLogProbeRecord).where(TicketBackendLogProbeRecord.id == record_id)
        )
        return result.scalars().first()

    @classmethod
    async def list_records(
        cls,
        db: AsyncSession,
        page_current: int = 1,
        page_size: int = 20,
        ticket_id: int | None = None,
        agent_code: str | None = None,
        query_mode: str | None = None,
        status: str | None = None,
        only_valid: bool = False,
    ) -> tuple[list[TicketBackendLogProbeRecord], int]:
        """分页查询记录（create_time 倒序）。

        :param only_valid: True 时只返回产物未过期的记录（resource_expires_at > now 或为空）
        :return: (记录列表, 总数)
        """
        conditions = []
        if ticket_id is not None:
            conditions.append(TicketBackendLogProbeRecord.ticket_id == ticket_id)
        if agent_code:
            conditions.append(TicketBackendLogProbeRecord.agent_code == agent_code)
        if query_mode:
            conditions.append(TicketBackendLogProbeRecord.query_mode == query_mode)
        if status:
            conditions.append(TicketBackendLogProbeRecord.status == status)
        if only_valid:
            now = datetime.now()
            conditions.append(
                (TicketBackendLogProbeRecord.resource_expires_at.is_(None))
                | (TicketBackendLogProbeRecord.resource_expires_at > now)
            )

        count_stmt = select(func.count()).select_from(TicketBackendLogProbeRecord)
        if conditions:
            count_stmt = count_stmt.where(*conditions)
        total = (await db.execute(count_stmt)).scalar() or 0

        stmt = (
            select(TicketBackendLogProbeRecord)
            .order_by(TicketBackendLogProbeRecord.create_time.desc(), TicketBackendLogProbeRecord.id.desc())
            .offset((max(1, page_current) - 1) * max(1, page_size))
            .limit(max(1, page_size))
        )
        if conditions:
            stmt = stmt.where(*conditions)
        rows = list((await db.execute(stmt)).scalars().all())
        return rows, int(total)
