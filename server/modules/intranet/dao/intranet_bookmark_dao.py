"""内网书签数据访问：只做查询与持久化，不处理业务状态机与外部请求。"""

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from modules.intranet.entity.do.intranet_do import IntranetBookmark


class IntranetBookmarkDao:
    """intranet_bookmark 表数据访问。"""

    @staticmethod
    async def get_bookmark(db: AsyncSession, bookmark_id: int) -> IntranetBookmark | None:
        """按主键取未删除书签。"""
        return (
            await db.execute(
                select(IntranetBookmark).where(
                    IntranetBookmark.bookmark_id == bookmark_id, IntranetBookmark.del_flag == "0"
                )
            )
        ).scalar_one_or_none()

    @staticmethod
    async def list_user_bookmarks(db: AsyncSession, user_id: int) -> list[IntranetBookmark]:
        """查本人书签列表，按 sort 升序 + 创建时间倒序。"""
        rows = (
            await db.execute(
                select(IntranetBookmark)
                .where(IntranetBookmark.user_id == user_id, IntranetBookmark.del_flag == "0")
                .order_by(IntranetBookmark.sort.asc(), IntranetBookmark.bookmark_id.desc())
            )
        ).scalars().all()
        return list(rows)

    @staticmethod
    async def add_bookmark(db: AsyncSession, values: dict) -> IntranetBookmark:
        """新增书签并 flush 取回自增主键。"""
        row = IntranetBookmark(**values)
        db.add(row)
        await db.flush()
        return row

    @staticmethod
    async def update_bookmark(db: AsyncSession, bookmark_id: int, values: dict) -> bool:
        """按主键更新书签字段。"""
        stmt = (
            update(IntranetBookmark)
            .where(IntranetBookmark.bookmark_id == bookmark_id, IntranetBookmark.del_flag == "0")
            .values(**values)
        )
        return (await db.execute(stmt)).rowcount == 1

    @staticmethod
    async def delete_bookmark(db: AsyncSession, bookmark_id: int) -> bool:
        """软删除书签。"""
        stmt = update(IntranetBookmark).where(IntranetBookmark.bookmark_id == bookmark_id).values(del_flag="1")
        return (await db.execute(stmt)).rowcount == 1
