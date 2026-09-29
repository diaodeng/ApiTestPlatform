from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from modules.ticket.entity.do.ticket_do import TicketVersion, TicketVersionRelease
from modules.ticket.entity.vo.ticket_version_vo import TicketVersionQueryModel


class TicketVersionDao:
    """项目版本中心的数据访问。"""

    @classmethod
    async def get_version_by_id(cls, db: AsyncSession, version_id: int) -> TicketVersion | None:
        """按主键查询版本。"""
        return (
            (await db.execute(select(TicketVersion).where(TicketVersion.version_id == version_id)))
            .scalars()
            .first()
        )

    @classmethod
    def get_version_by_id_sync(cls, db: Session, version_id: int) -> TicketVersion | None:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        return db.query(TicketVersion).filter(TicketVersion.version_id == version_id).first()

    @classmethod
    async def get_version_by_project_and_key(
        cls, db: AsyncSession, project_id: int, version_key: str
    ) -> TicketVersion | None:
        """按项目和规范化版本标识查询版本。"""
        return (
            (
                await db.execute(
                    select(TicketVersion).where(
                        TicketVersion.project_id == project_id,
                        TicketVersion.version_key == version_key,
                    )
                )
            )
            .scalars()
            .first()
        )

    @classmethod
    def get_version_by_project_and_key_sync(
        cls, db: Session, project_id: int, version_key: str
    ) -> TicketVersion | None:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        return (
            db.query(TicketVersion)
            .filter(TicketVersion.project_id == project_id, TicketVersion.version_key == version_key)
            .first()
        )

    @classmethod
    async def build_version_query(cls, db: AsyncSession, query: TicketVersionQueryModel):
        """构建项目版本查询，保持 ORM 实体供服务层完成业务编排。"""
        keyword = str(query.keyword or "").strip()
        stmt = (
            select(TicketVersion)
            .where(
                TicketVersion.project_id == query.project_id if query.project_id else True,
                TicketVersion.lifecycle_status == query.lifecycle_status if query.lifecycle_status else True,
                TicketVersion.enabled == query.enabled if query.enabled is not None else True,
                or_(
                    TicketVersion.version_key.like(f"%{keyword}%"),
                    TicketVersion.version_name.like(f"%{keyword}%"),
                    TicketVersion.project_name.like(f"%{keyword}%"),
                )
                if keyword
                else True,
            )
            .order_by(
                TicketVersion.project_id.asc(),
                TicketVersion.lifecycle_status.asc(),
                TicketVersion.planned_release_at.desc(),
                TicketVersion.version_key.desc(),
            )
        )
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    def build_version_query_sync(cls, db: Session, query: TicketVersionQueryModel):
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        keyword = str(query.keyword or "").strip()
        return (
            db.query(TicketVersion)
            .filter(
                TicketVersion.project_id == query.project_id if query.project_id else True,
                TicketVersion.lifecycle_status == query.lifecycle_status if query.lifecycle_status else True,
                TicketVersion.enabled == query.enabled if query.enabled is not None else True,
                or_(
                    TicketVersion.version_key.like(f"%{keyword}%"),
                    TicketVersion.version_name.like(f"%{keyword}%"),
                    TicketVersion.project_name.like(f"%{keyword}%"),
                )
                if keyword
                else True,
            )
            .order_by(
                TicketVersion.project_id.asc(),
                TicketVersion.lifecycle_status.asc(),
                TicketVersion.planned_release_at.desc(),
                TicketVersion.version_key.desc(),
            )
        )

    @classmethod
    async def add_version(cls, db: AsyncSession, version: TicketVersion) -> TicketVersion:
        """新增项目版本。"""
        db.add(version)
        await db.flush()
        return version

    @classmethod
    def add_version_sync(cls, db: Session, version: TicketVersion) -> TicketVersion:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        db.add(version)
        db.flush()
        return version

    @classmethod
    async def update_version(cls, db: AsyncSession, version_id: int, data: dict) -> None:
        """更新项目版本。"""
        await db.execute(update(TicketVersion).where(TicketVersion.version_id == version_id).values(**data))

    @classmethod
    def update_version_sync(cls, db: Session, version_id: int, data: dict) -> None:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        db.query(TicketVersion).filter(TicketVersion.version_id == version_id).update(data)

    @classmethod
    async def list_releases(cls, db: AsyncSession, version_id: int) -> list[TicketVersionRelease]:
        """按版本查询发布记录。"""
        stmt = (
            select(TicketVersionRelease)
            .where(TicketVersionRelease.version_id == version_id)
            .order_by(TicketVersionRelease.released_at.desc(), TicketVersionRelease.update_time.desc())
        )
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    def list_releases_sync(cls, db: Session, version_id: int) -> list[TicketVersionRelease]:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        return (
            db.query(TicketVersionRelease)
            .filter(TicketVersionRelease.version_id == version_id)
            .order_by(TicketVersionRelease.released_at.desc(), TicketVersionRelease.update_time.desc())
            .all()
        )

    @classmethod
    async def get_release_by_id(cls, db: AsyncSession, release_id: int) -> TicketVersionRelease | None:
        """按主键查询发布记录。"""
        return (
            (await db.execute(select(TicketVersionRelease).where(TicketVersionRelease.release_id == release_id)))
            .scalars()
            .first()
        )

    @classmethod
    def get_release_by_id_sync(cls, db: Session, release_id: int) -> TicketVersionRelease | None:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        return db.query(TicketVersionRelease).filter(TicketVersionRelease.release_id == release_id).first()

    @classmethod
    async def add_release(cls, db: AsyncSession, release: TicketVersionRelease) -> TicketVersionRelease:
        """新增发布记录。"""
        db.add(release)
        await db.flush()
        return release

    @classmethod
    def add_release_sync(cls, db: Session, release: TicketVersionRelease) -> TicketVersionRelease:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        db.add(release)
        db.flush()
        return release

    @classmethod
    async def update_release(cls, db: AsyncSession, release_id: int, data: dict) -> None:
        """更新发布记录。"""
        stmt = update(TicketVersionRelease).where(TicketVersionRelease.release_id == release_id).values(**data)
        await db.execute(stmt)

    @classmethod
    def update_release_sync(cls, db: Session, release_id: int, data: dict) -> None:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        db.query(TicketVersionRelease).filter(TicketVersionRelease.release_id == release_id).update(data)
