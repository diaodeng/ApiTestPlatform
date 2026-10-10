"""大数据查询常用 SQL 片段数据访问层（异步），只承担 ORM 查询与持久化。"""
from datetime import datetime

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from modules.unidata.entity.do.unidata_do import UnidataSqlSnippet


class UnidataSnippetDao:
    """常用 SQL 片段 DAO：列表、获取、新增、更新、软删。"""

    @classmethod
    async def list_snippets(cls, db: AsyncSession, owner: str | None = None) -> list[UnidataSqlSnippet]:
        """按创建人过滤列出片段（owner=None 时返回全部），新保存的排前面。"""
        stmt = select(UnidataSqlSnippet).where(UnidataSqlSnippet.del_flag == "0")
        if owner:
            stmt = stmt.where(UnidataSqlSnippet.create_by == owner)
        stmt = stmt.order_by(UnidataSqlSnippet.snippet_id.desc())
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def get_snippet(cls, db: AsyncSession, snippet_id: int) -> UnidataSqlSnippet | None:
        """按主键取未删除的片段。"""
        stmt = select(UnidataSqlSnippet).where(
            UnidataSqlSnippet.snippet_id == snippet_id, UnidataSqlSnippet.del_flag == "0"
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def add_snippet(cls, db: AsyncSession, values: dict) -> UnidataSqlSnippet:
        """新增片段（由服务层负责提交事务）。"""
        row = UnidataSqlSnippet(**values)
        db.add(row)
        await db.flush()
        return row

    @classmethod
    async def update_snippet(cls, db: AsyncSession, snippet_id: int, values: dict) -> bool:
        """更新片段字段，返回是否命中（未命中可能是已删除或不存在）。"""
        stmt = update(UnidataSqlSnippet).where(
            UnidataSqlSnippet.snippet_id == snippet_id, UnidataSqlSnippet.del_flag == "0"
        )
        result = await db.execute(stmt.values(**values))
        return result.rowcount == 1

    @classmethod
    async def delete_snippet(cls, db: AsyncSession, snippet_id: int) -> bool:
        """软删片段，返回是否命中。"""
        stmt = update(UnidataSqlSnippet).where(
            UnidataSqlSnippet.snippet_id == snippet_id, UnidataSqlSnippet.del_flag == "0"
        )
        result = await db.execute(stmt.values(del_flag="1", update_time=datetime.now()))
        return result.rowcount == 1
