"""大数据批量导出任务数据访问层（异步），只承担 ORM 查询与持久化。"""
from datetime import datetime

from sqlalchemy import delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from modules.unidata.entity.do.unidata_do import UnidataExportTask

# 进行中的状态集合（并发/重复任务校验、重启遗留清理共用）
ACTIVE_STATUSES = ("PENDING", "COUNTING", "RUNNING")
# 飞书统计指令链路的任务创建人前缀（owner 记 feishu:{open_id} 口径）
FEISHU_OWNER_PREFIX = "feishu:"


class UnidataExportTaskDao:
    """批量导出任务 DAO：新增、查询、进度更新、过期清理。"""

    @classmethod
    async def add_task(cls, db: AsyncSession, values: dict) -> UnidataExportTask:
        """新增任务（由服务层负责提交事务）。"""
        row = UnidataExportTask(**values)
        db.add(row)
        await db.flush()
        return row

    @classmethod
    async def get_task(cls, db: AsyncSession, task_id: int) -> UnidataExportTask | None:
        """按主键取任务。"""
        stmt = select(UnidataExportTask).where(UnidataExportTask.task_id == task_id)
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def list_tasks_by_owner(cls, db: AsyncSession, owner: str, limit: int = 50) -> list[UnidataExportTask]:
        """按创建人倒序列出任务（任务列表视图用）。"""
        stmt = (
            select(UnidataExportTask)
            .where(UnidataExportTask.create_by == owner)
            .order_by(UnidataExportTask.task_id.desc())
            .limit(limit)
        )
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def list_visible_tasks(
        cls, db: AsyncSession, owner: str, limit: int = 100
    ) -> list[UnidataExportTask]:
        """列出后台可见任务（2026-12-04 扩展）：本人任务 + 飞书统计指令链路任务。

        使用场景：飞书话题发起的统计导数任务 owner 记 feishu:{open_id}，
        与平台登录名不同源，按 owner 精确匹配在后台永远查不到——任务列表
        接口改为"本人 + feishu: 前缀"并集，让后台能查到全量执行记录；
        取消/下载仍走 _get_owned_task 严格归属校验，此处只放宽"可见"。
        :param db: 异步会话
        :param owner: 当前登录人（user_name）
        :param limit: 返回上限
        :return: 按任务号倒序的任务实体列表
        """
        stmt = (
            select(UnidataExportTask)
            .where(
                or_(
                    UnidataExportTask.create_by == owner,
                    UnidataExportTask.create_by.like(f"{FEISHU_OWNER_PREFIX}%"),
                )
            )
            .order_by(UnidataExportTask.task_id.desc())
            .limit(limit)
        )
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def count_active_by_owner(cls, db: AsyncSession, owner: str) -> int:
        """统计创建人进行中的任务数（同一用户同时只允许一个导出任务）。"""
        stmt = (
            select(func.count())
            .select_from(UnidataExportTask)
            .where(UnidataExportTask.create_by == owner, UnidataExportTask.status.in_(ACTIVE_STATUSES))
        )
        return int((await db.execute(stmt)).scalar() or 0)

    @classmethod
    async def update_task(cls, db: AsyncSession, task_id: int, values: dict) -> bool:
        """更新任务字段（执行协程的进度/状态推进）。"""
        stmt = update(UnidataExportTask).where(UnidataExportTask.task_id == task_id)
        result = await db.execute(stmt.values(**values))
        return result.rowcount == 1

    @classmethod
    async def fail_stale_running(cls, db: AsyncSession, error_message: str) -> int:
        """把遗留的进行中任务标记失败（服务重启后执行协程已丢失），返回影响行数。"""
        now = datetime.now()
        stmt = (
            update(UnidataExportTask)
            .where(UnidataExportTask.status.in_(ACTIVE_STATUSES))
            .values(status="FAILED", error_message=error_message, finish_time=now, update_time=now)
        )
        result = await db.execute(stmt)
        return result.rowcount

    @classmethod
    async def delete_expired_tasks(cls, db: AsyncSession, before_time: datetime) -> list[UnidataExportTask]:
        """删除超过保留期的已结束任务记录，返回被删任务（供调用方清理产物文件）。"""
        stmt = select(UnidataExportTask).where(
            UnidataExportTask.finish_time.is_not(None),
            UnidataExportTask.finish_time < before_time,
            UnidataExportTask.status.in_(("COMPLETED", "FAILED", "CANCELED")),
        )
        rows = list((await db.execute(stmt)).scalars().all())
        if rows:
            ids = [row.task_id for row in rows]
            await db.execute(delete(UnidataExportTask).where(UnidataExportTask.task_id.in_(ids)))
        return rows
