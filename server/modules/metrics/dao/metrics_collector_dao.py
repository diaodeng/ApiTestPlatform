"""资源采集服务配置数据访问层，只承担 ORM 查询与持久化。"""

from datetime import datetime

from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from modules.metrics.entity.do.metrics_do import MetricsCollectorProfile


class MetricsCollectorDao:
    """采集服务配置 DAO。"""

    @classmethod
    def list_profiles(cls, db: Session) -> list[MetricsCollectorProfile]:
        """查询全部采集服务，按创建时间倒序。"""
        return db.query(MetricsCollectorProfile).order_by(MetricsCollectorProfile.profile_id.desc()).all()

    @classmethod
    def get_profile(cls, db: Session, profile_id: int) -> MetricsCollectorProfile | None:
        """按主键查询单个采集服务。"""
        return db.query(MetricsCollectorProfile).filter(MetricsCollectorProfile.profile_id == profile_id).first()

    @classmethod
    def add_profile(cls, db: Session, values: dict) -> MetricsCollectorProfile:
        """新增采集服务并返回带主键的 ORM 实体。"""
        row = MetricsCollectorProfile(**values)
        db.add(row)
        db.flush()
        return row

    @classmethod
    def update_profile(cls, db: Session, profile_id: int, values: dict) -> bool:
        """按主键更新采集服务字段，返回是否命中行。"""
        values = {**values, "update_time": datetime.now()}
        return db.query(MetricsCollectorProfile).filter(MetricsCollectorProfile.profile_id == profile_id).update(values) == 1

    @classmethod
    def delete_profile(cls, db: Session, profile_id: int) -> bool:
        """按主键删除采集服务，返回是否命中行。"""
        return db.query(MetricsCollectorProfile).filter(MetricsCollectorProfile.profile_id == profile_id).delete() == 1

    @classmethod
    def count_profiles(cls, db: Session) -> int:
        """统计采集服务总数。"""
        return db.query(MetricsCollectorProfile).count()

    @classmethod
    async def list_profiles_async(cls, db: AsyncSession) -> list[MetricsCollectorProfile]:
        """查询全部采集服务，按创建时间倒序（异步主方法，语义与同步版一致）。"""
        stmt = select(MetricsCollectorProfile).order_by(MetricsCollectorProfile.profile_id.desc())
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def get_profile_async(cls, db: AsyncSession, profile_id: int) -> MetricsCollectorProfile | None:
        """按主键查询单个采集服务（异步主方法，语义与同步版一致）。"""
        stmt = select(MetricsCollectorProfile).where(MetricsCollectorProfile.profile_id == profile_id).limit(1)
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def add_profile_async(cls, db: AsyncSession, values: dict) -> MetricsCollectorProfile:
        """新增采集服务并返回带主键的 ORM 实体（异步主方法，语义与同步版一致）。"""
        row = MetricsCollectorProfile(**values)
        db.add(row)
        await db.flush()
        return row

    @classmethod
    async def update_profile_async(cls, db: AsyncSession, profile_id: int, values: dict) -> bool:
        """按主键更新采集服务字段，返回是否命中行（异步主方法，语义与同步版一致）。"""
        values = {**values, "update_time": datetime.now()}
        stmt = (
            update(MetricsCollectorProfile)
            .where(MetricsCollectorProfile.profile_id == profile_id)
            .values(**values)
        )
        return (await db.execute(stmt)).rowcount == 1

    @classmethod
    async def delete_profile_async(cls, db: AsyncSession, profile_id: int) -> bool:
        """按主键删除采集服务，返回是否命中行（异步主方法，语义与同步版一致）。"""
        stmt = delete(MetricsCollectorProfile).where(MetricsCollectorProfile.profile_id == profile_id)
        return (await db.execute(stmt)).rowcount == 1
