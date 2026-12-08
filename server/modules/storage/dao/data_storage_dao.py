"""数据存储配置数据访问层（异步），只承担 ORM 查询与持久化。"""
from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from modules.storage.entity.do.data_storage_do import DataStorageConfig


class DataStorageDao:
    """存储配置 DAO：增删改查与下拉。"""

    @classmethod
    async def add(cls, db: AsyncSession, values: dict) -> DataStorageConfig:
        """新增存储配置（由服务层提交事务）。"""
        row = DataStorageConfig(**values)
        db.add(row)
        await db.flush()
        return row

    @classmethod
    async def get_by_id(cls, db: AsyncSession, config_id: int) -> DataStorageConfig | None:
        """按主键取未删除记录。"""
        stmt = select(DataStorageConfig).where(
            DataStorageConfig.config_id == config_id, DataStorageConfig.del_flag == "0"
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def list_page(cls, db: AsyncSession, keyword: str, storage_type: str, page_no: int, page_size: int):
        """分页查询未删除记录（关键字匹配名称/主机）。"""
        conditions = [DataStorageConfig.del_flag == "0"]
        if storage_type:
            conditions.append(DataStorageConfig.storage_type == storage_type)
        if keyword:
            like = f"%{keyword}%"
            conditions.append(
                or_(DataStorageConfig.storage_name.like(like), DataStorageConfig.config_json.like(like))
            )
        total_stmt = select(func.count()).select_from(DataStorageConfig).where(*conditions)
        total = int((await db.execute(total_stmt)).scalar() or 0)
        stmt = (
            select(DataStorageConfig)
            .where(*conditions)
            .order_by(DataStorageConfig.config_id.desc())
            .offset((page_no - 1) * page_size)
            .limit(page_size)
        )
        rows = list((await db.execute(stmt)).scalars().all())
        return total, rows

    @classmethod
    async def list_enabled(cls, db: AsyncSession, storage_type: str = "") -> list[DataStorageConfig]:
        """启用记录清单（业务下拉用，可按类型过滤）。"""
        conditions = [DataStorageConfig.del_flag == "0", DataStorageConfig.enabled == "1"]
        if storage_type:
            conditions.append(DataStorageConfig.storage_type == storage_type)
        stmt = select(DataStorageConfig).where(*conditions).order_by(DataStorageConfig.config_id.asc())
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def list_all_by_type(cls, db: AsyncSession, storage_type: str) -> list[DataStorageConfig]:
        """某类型全部未删除记录（含停用，供名称判重）。"""
        stmt = select(DataStorageConfig).where(
            DataStorageConfig.del_flag == "0", DataStorageConfig.storage_type == storage_type
        )
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def update_by_id(cls, db: AsyncSession, config_id: int, values: dict) -> bool:
        """按主键更新字段。"""
        stmt = update(DataStorageConfig).where(DataStorageConfig.config_id == config_id)
        result = await db.execute(stmt.values(**values))
        return result.rowcount == 1

    @classmethod
    async def soft_delete(cls, db: AsyncSession, config_id: int) -> bool:
        """软删除（物理数据保留）。"""
        stmt = (
            update(DataStorageConfig)
            .where(DataStorageConfig.config_id == config_id, DataStorageConfig.del_flag == "0")
            .values(del_flag="2")
        )
        result = await db.execute(stmt)
        return result.rowcount == 1
