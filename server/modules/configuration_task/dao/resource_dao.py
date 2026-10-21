"""配置任务资源数据访问层，只封装 ORM 查询与持久化。"""

from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from modules.configuration_task.entity.do.resource_object_do import ResourceObject


class ResourceDao:
    """资源对象 DAO。"""

    @classmethod
    async def list_expired_resources(cls, db: AsyncSession, limit: int = 200) -> list[ResourceObject]:
        """查询已到期但仍处于活动状态的资源，供过期清理任务收敛。"""
        stmt = (
            select(ResourceObject)
            .where(
                ResourceObject.expires_at.isnot(None),
                ResourceObject.expires_at <= datetime.now(),
                ResourceObject.status.in_(["PENDING", "UPLOADING", "READY"]),
            )
            .limit(limit)
        )
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def get_resource(cls, db: AsyncSession, resource_id: int) -> ResourceObject | None:
        """按资源 ID 查询资源实体。"""
        stmt = select(ResourceObject).where(ResourceObject.resource_id == resource_id)
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def get_resources(cls, db: AsyncSession, resource_ids: list[int]) -> list[ResourceObject]:
        """按资源 ID 批量查询资源实体，供产物列表组装过期时间等展示字段。"""
        if not resource_ids:
            return []
        stmt = select(ResourceObject).where(ResourceObject.resource_id.in_(resource_ids))
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def get_by_identity(
        cls, db: AsyncSession, agent_code: str, object_key: str, version: int
    ) -> ResourceObject | None:
        """按 Agent、受控 key 和版本精确查询资源身份。"""
        stmt = select(ResourceObject).where(
            ResourceObject.agent_code == agent_code,
            ResourceObject.object_key == object_key,
            ResourceObject.version == version,
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def get_visible_resource(
        cls, db: AsyncSession, resource_id: int, operator: str | None, is_admin: bool
    ) -> ResourceObject | None:
        """按当前用户范围查询资源；管理员可查看全部资源。"""
        stmt = select(ResourceObject).where(ResourceObject.resource_id == resource_id)
        if not is_admin:
            stmt = stmt.where(ResourceObject.create_by == (operator or ""))
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def list_resources(
        cls,
        db: AsyncSession,
        resource_id: int | None = None,
        agent_code: str | None = None,
        status: str | None = None,
        keyword: str | None = None,
        limit: int = 50,
        operator: str | None = None,
        is_admin: bool = False,
    ) -> list[ResourceObject]:
        """按查询条件和用户范围返回资源实体。"""
        stmt = select(ResourceObject)
        if resource_id is not None:
            stmt = stmt.where(ResourceObject.resource_id == resource_id)
        if agent_code:
            stmt = stmt.where(ResourceObject.agent_code == agent_code)
        if status:
            stmt = stmt.where(ResourceObject.status == status)
        if keyword:
            stmt = stmt.where(ResourceObject.original_file_name.like(f"%{keyword}%"))
        if not is_admin:
            stmt = stmt.where(ResourceObject.create_by == (operator or ""))
        stmt = stmt.order_by(ResourceObject.resource_id.desc()).limit(limit)
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def add_resource(cls, db: AsyncSession, values: dict) -> ResourceObject:
        """新增资源实体并刷新 Snowflake 主键。"""
        row = ResourceObject(**values)
        db.add(row)
        await db.flush()
        return row

    @classmethod
    async def update_resource(cls, db: AsyncSession, resource_id: int, values: dict) -> bool:
        """按资源 ID 更新资源元数据，返回是否命中记录。"""
        values = {**values, "update_time": datetime.now()}
        stmt = update(ResourceObject).where(ResourceObject.resource_id == resource_id).values(**values)
        return (await db.execute(stmt)).rowcount == 1
