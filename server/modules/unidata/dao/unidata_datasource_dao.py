"""数据查询数据源配置数据访问层（异步），只承担 ORM 查询与持久化。"""
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from modules.unidata.entity.do.unidata_do import UnidataDatasource


class UnidataDatasourceDao:
    """unidata_datasource 表的数据访问封装，不做业务校验。"""

    @classmethod
    async def get_by_id(cls, db: AsyncSession, datasource_id: int) -> UnidataDatasource | None:
        """按主键取未软删的数据源行。"""
        stmt = (
            select(UnidataDatasource)
            .where(
                UnidataDatasource.datasource_id == datasource_id,
                UnidataDatasource.del_flag == "0",
            )
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    @classmethod
    async def get_by_code(cls, db: AsyncSession, code: str) -> UnidataDatasource | None:
        """按编码取未软删的数据源行（唯一约束兜底，编码即查询链路引用键）。"""
        stmt = select(UnidataDatasource).where(
            UnidataDatasource.code == code,
            UnidataDatasource.del_flag == "0",
        )
        return (await db.execute(stmt)).scalar_one_or_none()

    @classmethod
    async def get_by_code_including_deleted(cls, db: AsyncSession, code: str) -> UnidataDatasource | None:
        """按编码取数据源行（**含已软删**）。

        用于新增前的编码占用检查：source_code 有唯一约束，软删行仍占位，
        只查未软删会漏判，进而插入时抛 IntegrityError。
        """
        stmt = select(UnidataDatasource).where(UnidataDatasource.code == code)
        return (await db.execute(stmt)).scalar_one_or_none()

    @classmethod
    async def has_any(cls, db: AsyncSession) -> bool:
        """判断表中是否已存在任何未软删数据（迁移幂等检查用，走 LIMIT 1 轻查询）。"""
        stmt = select(UnidataDatasource.datasource_id).where(UnidataDatasource.del_flag == "0").limit(1)
        return (await db.execute(stmt)).scalar_one_or_none() is not None

    @classmethod
    async def list_page(
        cls, db: AsyncSession, keyword: str, page_no: int, page_size: int
    ) -> tuple[int, list[UnidataDatasource]]:
        """分页查询数据源列表；keyword 模糊匹配编码/名称/主机，按创建时间倒序。"""
        stmt = select(UnidataDatasource).where(UnidataDatasource.del_flag == "0")
        if keyword:
            like = f"%{keyword}%"
            stmt = stmt.where(
                UnidataDatasource.code.like(like)
                | UnidataDatasource.name.like(like)
                | UnidataDatasource.host.like(like)
            )
        count_stmt = select(func.count()).select_from(stmt.subquery())
        total = (await db.execute(count_stmt)).scalar_one()
        rows_stmt = (
            stmt.order_by(UnidataDatasource.datasource_id.desc())
            .offset((page_no - 1) * page_size)
            .limit(page_size)
        )
        rows = list((await db.execute(rows_stmt)).scalars().all())
        return total, rows

    @classmethod
    async def list_enabled(cls, db: AsyncSession) -> list[UnidataDatasource]:
        """查询全部启用的数据源（下拉选项用），按编码排序保证顺序稳定。"""
        stmt = (
            select(UnidataDatasource)
            .where(UnidataDatasource.del_flag == "0", UnidataDatasource.enabled == "1")
            .order_by(UnidataDatasource.code)
        )
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def add(cls, db: AsyncSession, row: UnidataDatasource) -> UnidataDatasource:
        """插入一条数据源记录（不提交，由调用方统一 commit）。"""
        db.add(row)
        await db.flush()
        await db.refresh(row)
        return row

    @classmethod
    async def update_values(cls, db: AsyncSession, row: UnidataDatasource, values: dict) -> UnidataDatasource:
        """按字段字典更新数据源行（不提交，由调用方统一 commit）。"""
        for key, value in values.items():
            setattr(row, key, value)
        await db.flush()
        await db.refresh(row)
        return row

    @classmethod
    async def soft_delete(cls, db: AsyncSession, row: UnidataDatasource) -> None:
        """软删数据源行（del_flag 置 1，物理数据保留；不提交，由调用方统一 commit）。"""
        row.del_flag = "1"
        await db.flush()

    @classmethod
    async def hard_delete(cls, db: AsyncSession, row: UnidataDatasource) -> None:
        """物理删除一行（用于「同编码软删记录」让位给新建，不提交，由调用方统一 commit）。"""
        await db.delete(row)
        await db.flush()
