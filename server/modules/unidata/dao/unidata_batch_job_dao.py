"""大数据导数作业数据访问层（异步），只承担 ORM 查询与持久化。"""
from datetime import datetime

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from modules.unidata.entity.do.unidata_job_do import UnidataBatchJob, UnidataBatchJobItem

# 进行中的作业状态集合（并发校验、重启遗留清理共用）
ACTIVE_JOB_STATUSES = ("PENDING", "RUNNING")
# 待执行/可重跑的实例状态（runner 每轮按此取工）
PENDING_ITEM_STATUSES = ("PENDING", "FAILED")


class UnidataBatchJobDao:
    """导数作业与实例 DAO。"""

    # ---------- 作业 ----------

    @classmethod
    async def add_job(cls, db: AsyncSession, values: dict) -> UnidataBatchJob:
        """新增作业（由服务层提交事务）。"""
        row = UnidataBatchJob(**values)
        db.add(row)
        await db.flush()
        return row

    @classmethod
    async def add_items(cls, db: AsyncSession, items: list[dict]) -> None:
        """批量新增实例。"""
        for values in items:
            db.add(UnidataBatchJobItem(**values))
        await db.flush()

    @classmethod
    async def get_job(cls, db: AsyncSession, job_id: int) -> UnidataBatchJob | None:
        """按主键取作业。"""
        return (await db.execute(select(UnidataBatchJob).where(UnidataBatchJob.job_id == job_id))).scalars().first()

    @classmethod
    async def list_jobs_by_owner(cls, db: AsyncSession, owner: str, limit: int = 50) -> list[UnidataBatchJob]:
        """按创建人倒序列出作业。"""
        stmt = (
            select(UnidataBatchJob)
            .where(UnidataBatchJob.create_by == owner)
            .order_by(UnidataBatchJob.job_id.desc())
            .limit(limit)
        )
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def count_active_by_owner(cls, db: AsyncSession, owner: str) -> int:
        """统计创建人进行中的作业数（同一用户同时只允许一个导数作业）。"""
        stmt = (
            select(func.count())
            .select_from(UnidataBatchJob)
            .where(UnidataBatchJob.create_by == owner, UnidataBatchJob.status.in_(ACTIVE_JOB_STATUSES))
        )
        return int((await db.execute(stmt)).scalar() or 0)

    @classmethod
    async def update_job(cls, db: AsyncSession, job_id: int, values: dict) -> bool:
        """更新作业字段。"""
        result = await db.execute(update(UnidataBatchJob).where(UnidataBatchJob.job_id == job_id).values(**values))
        return result.rowcount == 1

    @classmethod
    async def fail_stale_running(cls, db: AsyncSession, error_message: str) -> int:
        """把遗留的进行中作业标记失败、进行中实例标记失败（服务重启后执行协程已丢失）。"""
        now = datetime.now()
        await db.execute(
            update(UnidataBatchJobItem)
            .where(UnidataBatchJobItem.status == "RUNNING")
            .values(status="FAILED", error_message=error_message, finish_time=now, update_time=now)
        )
        result = await db.execute(
            update(UnidataBatchJob)
            .where(UnidataBatchJob.status.in_(ACTIVE_JOB_STATUSES))
            .values(status="FAILED", error_message=error_message, finish_time=now, update_time=now)
        )
        return result.rowcount

    @classmethod
    async def delete_expired_jobs(cls, db: AsyncSession, before_time: datetime) -> list[UnidataBatchJob]:
        """删除超过保留期的已结束作业与实例记录，返回被删作业（供清理产物目录）。"""
        stmt = select(UnidataBatchJob).where(
            UnidataBatchJob.finish_time.is_not(None),
            UnidataBatchJob.finish_time < before_time,
            UnidataBatchJob.status.notin_(ACTIVE_JOB_STATUSES),
        )
        rows = list((await db.execute(stmt)).scalars().all())
        if rows:
            ids = [row.job_id for row in rows]
            await db.execute(delete(UnidataBatchJobItem).where(UnidataBatchJobItem.job_id.in_(ids)))
            await db.execute(delete(UnidataBatchJob).where(UnidataBatchJob.job_id.in_(ids)))
        return rows

    # ---------- 实例 ----------

    @classmethod
    async def list_items(
        cls,
        db: AsyncSession,
        job_id: int,
        statuses: tuple[str, ...] | None = None,
        keyword: str = "",
        limit: int = 0,
    ) -> list[UnidataBatchJobItem]:
        """按作业取实例清单（可选状态过滤与关键字过滤，seq 升序）。"""
        conditions = [UnidataBatchJobItem.job_id == job_id]
        if statuses:
            conditions.append(UnidataBatchJobItem.status.in_(statuses))
        if keyword:
            like = f"%{keyword}%"
            conditions.append(
                or_(UnidataBatchJobItem.template_name.like(like), UnidataBatchJobItem.file_name.like(like))
            )
        stmt = select(UnidataBatchJobItem).where(*conditions).order_by(UnidataBatchJobItem.seq.asc())
        if limit:
            stmt = stmt.limit(limit)
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def count_items_by_status(cls, db: AsyncSession, job_id: int) -> dict[str, int]:
        """按状态统计作业实例数（作业收尾计数）。"""
        stmt = (
            select(UnidataBatchJobItem.status, func.count())
            .where(UnidataBatchJobItem.job_id == job_id)
            .group_by(UnidataBatchJobItem.status)
        )
        return {status: int(count) for status, count in (await db.execute(stmt)).all()}

    @classmethod
    async def update_item(cls, db: AsyncSession, item_id: int, values: dict) -> bool:
        """更新实例字段（执行协程的进度/状态推进）。"""
        result = await db.execute(
            update(UnidataBatchJobItem).where(UnidataBatchJobItem.item_id == item_id).values(**values)
        )
        return result.rowcount == 1

    @classmethod
    async def reset_failed_items(cls, db: AsyncSession, job_id: int) -> int:
        """重试入口：把 FAILED 实例重置为 PENDING（清空错误与产物路径），返回重置数。"""
        result = await db.execute(
            update(UnidataBatchJobItem)
            .where(UnidataBatchJobItem.job_id == job_id, UnidataBatchJobItem.status == "FAILED")
            .values(status="PENDING", error_message="", exported_rows=0, update_time=datetime.now())
        )
        return result.rowcount
