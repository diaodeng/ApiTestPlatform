"""步骤片段数据访问层；只封装查询和持久化。"""

from datetime import datetime

from sqlalchemy import Select, delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from modules.configuration_task.entity.do.stage_artifact_do import ConfigurationTaskStage
from modules.configuration_task.entity.do.step_fragment_do import ConfigurationTaskStepFragment


class StepFragmentDao:
    """步骤片段数据访问。"""

    @classmethod
    async def get_fragment(cls, db: AsyncSession, fragment_id: int) -> ConfigurationTaskStepFragment | None:
        """按片段 ID 查询片段实体。"""
        stmt = select(ConfigurationTaskStepFragment).where(
            ConfigurationTaskStepFragment.fragment_id == fragment_id
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def get_by_name(cls, db: AsyncSession, fragment_name: str) -> ConfigurationTaskStepFragment | None:
        """按片段名精确查询，用于重名校验。"""
        stmt = select(ConfigurationTaskStepFragment).where(
            ConfigurationTaskStepFragment.fragment_name == fragment_name
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    def build_list_stmt(
        cls,
        keyword: str = "",
        category: str = "",
        status: str = "",
    ) -> Select:
        """构造片段列表查询语句（条件为空时按未传处理，更新时间倒序）。

        独立暴露构造器供列表与分页共用，保证筛选口径一致。
        """
        stmt = select(ConfigurationTaskStepFragment)
        if keyword:
            stmt = stmt.where(ConfigurationTaskStepFragment.fragment_name.like(f"%{keyword}%"))
        if category:
            stmt = stmt.where(ConfigurationTaskStepFragment.category == category)
        if status:
            stmt = stmt.where(ConfigurationTaskStepFragment.status == status)
        return stmt.order_by(ConfigurationTaskStepFragment.update_time.desc())

    @classmethod
    async def list_fragments(
        cls,
        db: AsyncSession,
        keyword: str = "",
        category: str = "",
        status: str = "",
        limit: int = 100,
    ) -> list[ConfigurationTaskStepFragment]:
        """按关键词/分类/状态查询片段列表。"""
        stmt = cls.build_list_stmt(keyword, category, status).limit(limit)
        return (await db.execute(stmt)).scalars().all()

    @classmethod
    async def list_categories(cls, db: AsyncSession) -> list[str]:
        """查询全部已使用的分类标签（去重、非空），供筛选下拉。"""
        stmt = select(ConfigurationTaskStepFragment.category).distinct().where(
            ConfigurationTaskStepFragment.category != ""
        )
        return [row for row in (await db.execute(stmt)).scalars().all() if row]

    @classmethod
    async def add_fragment(cls, db: AsyncSession, values: dict) -> ConfigurationTaskStepFragment:
        """新增片段实体并刷新数据库状态。"""
        row = ConfigurationTaskStepFragment(**values)
        db.add(row)
        await db.flush()
        return row

    @classmethod
    async def update_fragment(cls, db: AsyncSession, fragment_id: int, values: dict) -> bool:
        """按片段 ID 更新片段实体。"""
        update_values = {**values, "update_time": datetime.now()}
        stmt = (
            update(ConfigurationTaskStepFragment)
            .where(ConfigurationTaskStepFragment.fragment_id == fragment_id)
            .values(**update_values)
        )
        return (await db.execute(stmt)).rowcount == 1

    @classmethod
    async def delete_fragment(cls, db: AsyncSession, fragment_id: int) -> bool:
        """按片段 ID 物理删除片段实体；仅服务层确认无引用时可调用。"""
        result = await db.execute(
            delete(ConfigurationTaskStepFragment).where(
                ConfigurationTaskStepFragment.fragment_id == fragment_id
            )
        )
        return result.rowcount == 1


class StageFragmentRefDao:
    """阶段片段引用查询：片段引用保护与使用统计的数据基础。

    只做跨表只读查询，写路径仍走 ConfigurationTaskStageDao 的阶段重建。
    """

    @classmethod
    async def list_stage_refs(cls, db: AsyncSession, fragment_id: int) -> list[ConfigurationTaskStage]:
        """查询引用指定片段的全部版本阶段行（含草稿/已发布/已废弃版本）。"""
        stmt = select(ConfigurationTaskStage).where(
            ConfigurationTaskStage.fragment_id == fragment_id,
            ConfigurationTaskStage.fragment_id > 0,
        ).limit(500)
        return (await db.execute(stmt)).scalars().all()
