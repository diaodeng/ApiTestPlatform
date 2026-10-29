"""生产查询执行节点池任务审计 DAO（异步），只承担 ORM 查询与持久化。

任务派发/等待由 Agent WebSocket 通道同步完成，本表仅作审计与排障记录：
派发前写入 RUNNING 行，结束后回写 DONE/FAILED；已结束记录保留 24 小时惰性清理。
"""
from datetime import datetime

from sqlalchemy import delete, update
from sqlalchemy.ext.asyncio import AsyncSession

from modules.unidata.entity.do.unidata_do import UnidataGridJob

# 已结束状态集合（惰性清理范围）
FINISHED_STATUSES = ("DONE", "FAILED")


class UnidataGridJobDao:
    """执行节点任务审计 DAO：新增、收尾更新、过期清理。"""

    @classmethod
    async def add_job(cls, db: AsyncSession, values: dict) -> UnidataGridJob:
        """新增审计行（RUNNING 态，由服务层负责提交事务）。"""
        row = UnidataGridJob(**values)
        db.add(row)
        await db.flush()
        return row

    @classmethod
    async def finish_job(cls, db: AsyncSession, job_id: int, values: dict) -> None:
        """回写任务收尾字段（状态/耗时/错误/实际节点）。"""
        values = {**values, "update_time": datetime.now()}
        stmt = update(UnidataGridJob).where(UnidataGridJob.job_id == job_id).values(**values)
        await db.execute(stmt)

    @classmethod
    async def delete_expired_jobs(cls, db: AsyncSession, before_time: datetime) -> int:
        """删除超过保留期的已结束审计记录，返回删除行数。"""
        stmt = delete(UnidataGridJob).where(
            UnidataGridJob.status.in_(FINISHED_STATUSES),
            UnidataGridJob.create_time < before_time,
        )
        result = await db.execute(stmt)
        return result.rowcount
