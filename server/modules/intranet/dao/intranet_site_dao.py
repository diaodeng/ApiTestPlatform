"""内网站点数据访问：只做查询与持久化，不处理业务状态机与外部请求。"""

from sqlalchemy import and_, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from modules.intranet.entity.do.intranet_do import IntranetSite


class IntranetSiteDao:
    """intranet_site 表数据访问。"""

    @staticmethod
    async def get_site(db: AsyncSession, site_id: int) -> IntranetSite | None:
        """按主键取未删除站点。"""
        return (
            await db.execute(select(IntranetSite).where(IntranetSite.site_id == site_id, IntranetSite.del_flag == "0"))
        ).scalar_one_or_none()

    @staticmethod
    async def list_visible_sites(db: AsyncSession, user_id: int) -> list[IntranetSite]:
        """查当前用户可见站点：本人（personal）+ 共享（shared），按 sort 升序 + 创建时间倒序。"""
        rows = (
            await db.execute(
                select(IntranetSite)
                .where(
                    IntranetSite.del_flag == "0",
                    or_(
                        and_(IntranetSite.owner_scope == "personal", IntranetSite.owner_user_id == user_id),
                        IntranetSite.owner_scope == "shared",
                    ),
                )
                .order_by(IntranetSite.sort.asc(), IntranetSite.site_id.desc())
            )
        ).scalars().all()
        return list(rows)

    @staticmethod
    async def find_site_by_url(
        db: AsyncSession,
        site_url: str,
        owner_scope: str,
        owner_user_id: int,
        exclude_site_id: int | None = None,
    ) -> IntranetSite | None:
        """按规范化地址查重：personal 范围限归属人，shared 范围全域查（防连点重复创建）。

        exclude_site_id 用于更新场景排除自身。
        """
        stmt = select(IntranetSite).where(
            IntranetSite.site_url == site_url,
            IntranetSite.owner_scope == owner_scope,
            IntranetSite.del_flag == "0",
        )
        if owner_scope == "personal":
            stmt = stmt.where(IntranetSite.owner_user_id == owner_user_id)
        if exclude_site_id:
            stmt = stmt.where(IntranetSite.site_id != exclude_site_id)
        return (await db.execute(stmt)).scalars().first()

    @staticmethod
    async def add_site(db: AsyncSession, values: dict) -> IntranetSite:
        """新增站点并 flush 取回自增主键。"""
        row = IntranetSite(**values)
        db.add(row)
        await db.flush()
        return row

    @staticmethod
    async def update_site(db: AsyncSession, site_id: int, values: dict) -> bool:
        """按主键更新站点字段。"""
        stmt = (
            update(IntranetSite)
            .where(IntranetSite.site_id == site_id, IntranetSite.del_flag == "0")
            .values(**values)
        )
        return (await db.execute(stmt)).rowcount == 1

    @staticmethod
    async def delete_site(db: AsyncSession, site_id: int) -> bool:
        """软删除站点。"""
        stmt = update(IntranetSite).where(IntranetSite.site_id == site_id).values(del_flag="1")
        return (await db.execute(stmt)).rowcount == 1
