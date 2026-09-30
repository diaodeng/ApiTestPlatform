from sqlalchemy import distinct, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from module_hrm.entity.do.module_common_prompt_do import HrmModuleCommonPrompt
from module_hrm.entity.do.module_do import HrmModule
from module_hrm.entity.vo.module_common_prompt_vo import ModuleCommonPromptPageQueryModel
from module_hrm.enums.enums import QtrDataStatusEnum


class ModuleCommonPromptDao:
    """
    模块通用提示词数据访问层，只负责查询和持久化。

    反向双态：async 为主动迁移动作（controller 直 await），
    sync 变体保留给未迁移的工单分析链（get_prompt_text），阶段6统一清理。
    """

    @classmethod
    async def get_by_id_async(cls, db: AsyncSession, prompt_id: int):
        """查询有效的模块通用提示词（异步主方法）。"""
        stmt = select(HrmModuleCommonPrompt).where(
            HrmModuleCommonPrompt.prompt_id == prompt_id,
            HrmModuleCommonPrompt.del_flag == "0",
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    def get_by_id(cls, db: Session, prompt_id: int):
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        return (
            db.query(HrmModuleCommonPrompt)
            .filter(
                HrmModuleCommonPrompt.prompt_id == prompt_id,
                HrmModuleCommonPrompt.del_flag == "0",
            )
            .first()
        )

    @classmethod
    async def get_by_code(
        cls, db: AsyncSession, module_code: str, *, enabled_only: bool = False, include_deleted: bool = False
    ):
        """按模块编码查询提示词（异步主方法）。"""
        stmt = select(HrmModuleCommonPrompt).where(HrmModuleCommonPrompt.module_code == module_code)
        if not include_deleted:
            stmt = stmt.where(HrmModuleCommonPrompt.del_flag == "0")
        if enabled_only:
            stmt = stmt.where(HrmModuleCommonPrompt.enabled.is_(True))
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    def get_by_code_sync(
        cls, db: Session, module_code: str, *, enabled_only: bool = False, include_deleted: bool = False
    ):
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        query = db.query(HrmModuleCommonPrompt).filter(HrmModuleCommonPrompt.module_code == module_code)
        if not include_deleted:
            query = query.filter(HrmModuleCommonPrompt.del_flag == "0")
        if enabled_only:
            query = query.filter(HrmModuleCommonPrompt.enabled.is_(True))
        return query.first()

    @classmethod
    async def get_page_async(cls, db: AsyncSession, query_object: ModuleCommonPromptPageQueryModel):
        """分页查询模块通用提示词（异步主方法，流程与同步版逐行对齐）。"""
        stmt = select(HrmModuleCommonPrompt).where(HrmModuleCommonPrompt.del_flag == "0")
        if query_object.keyword:
            keyword = f"%{query_object.keyword}%"
            stmt = stmt.where(
                HrmModuleCommonPrompt.module_code.like(keyword)
                | HrmModuleCommonPrompt.prompt_content.like(keyword)
                | HrmModuleCommonPrompt.remark.like(keyword)
            )
        if query_object.module_code:
            stmt = stmt.where(HrmModuleCommonPrompt.module_code == query_object.module_code)
        if query_object.enabled is not None:
            stmt = stmt.where(HrmModuleCommonPrompt.enabled == bool(query_object.enabled))
        stmt = stmt.order_by(HrmModuleCommonPrompt.update_time.desc(), HrmModuleCommonPrompt.prompt_id.desc())
        total = len((await db.execute(select(func.count()).select_from(stmt.subquery()))).scalars().all())
        rows = list(
            (
                await db.execute(
                    stmt.offset((query_object.page_num - 1) * query_object.page_size).limit(query_object.page_size)
                )
            )
            .scalars()
            .all()
        )
        return {
            "rows": rows,
            "page_num": query_object.page_num,
            "page_size": query_object.page_size,
            "total": total,
            "has_next": total > query_object.page_num * query_object.page_size,
        }

    @classmethod
    async def get_options_async(cls, db: AsyncSession, *, keyword: str | None = None):
        """查询当前有效模块编码及其关联数量（异步主方法）。"""
        stmt = (
            select(
                HrmModule.module_code.label("module_code"),
                func.count(HrmModule.module_id).label("module_count"),
                func.count(distinct(HrmModule.project_id)).label("project_count"),
            )
            .filter(
                HrmModule.module_code.isnot(None),
                HrmModule.module_code != "",
                HrmModule.status == QtrDataStatusEnum.normal.value,
            )
            .group_by(HrmModule.module_code)
            .order_by(HrmModule.module_code.asc())
        )
        if keyword:
            stmt = stmt.filter(HrmModule.module_code.like(f"%{keyword}%"))
        return list((await db.execute(stmt)).all())

    @classmethod
    async def get_module_counts_async(cls, db: AsyncSession, module_code: str) -> tuple[int, int]:
        """统计编码对应的有效模块数和项目数（异步主方法）。"""
        stmt = (
            select(
                func.count(HrmModule.module_id),
                func.count(distinct(HrmModule.project_id)),
            )
            .filter(HrmModule.module_code == module_code, HrmModule.status == QtrDataStatusEnum.normal.value)
        )
        row = (await db.execute(stmt)).one()
        return int(row[0] or 0), int(row[1] or 0)

    @classmethod
    async def add_async(cls, db: AsyncSession, data: dict):
        """新增模块通用提示词（异步主方法）。"""
        entity = HrmModuleCommonPrompt(**data)
        db.add(entity)
        await db.flush()
        return entity

    @classmethod
    async def update_async(cls, db: AsyncSession, prompt_id: int, data: dict) -> int:
        """更新模块通用提示词（异步主方法）。"""
        result = await db.execute(
            update(HrmModuleCommonPrompt)
            .where(HrmModuleCommonPrompt.prompt_id == prompt_id, HrmModuleCommonPrompt.del_flag == "0")
            .values(**data)
        )
        return result.rowcount

    @classmethod
    async def soft_delete_async(cls, db: AsyncSession, prompt_id: int, data: dict) -> int:
        """逻辑删除模块通用提示词（异步主方法）。"""
        result = await db.execute(
            update(HrmModuleCommonPrompt)
            .where(HrmModuleCommonPrompt.prompt_id == prompt_id, HrmModuleCommonPrompt.del_flag == "0")
            .values({"del_flag": "2", **data})
        )
        return result.rowcount

    @classmethod
    def get_page(cls, db: Session, query_object: ModuleCommonPromptPageQueryModel):
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        query = db.query(HrmModuleCommonPrompt).filter(HrmModuleCommonPrompt.del_flag == "0")
        if query_object.keyword:
            keyword = f"%{query_object.keyword}%"
            query = query.filter(
                HrmModuleCommonPrompt.module_code.like(keyword)
                | HrmModuleCommonPrompt.prompt_content.like(keyword)
                | HrmModuleCommonPrompt.remark.like(keyword)
            )
        if query_object.module_code:
            query = query.filter(HrmModuleCommonPrompt.module_code == query_object.module_code)
        if query_object.enabled is not None:
            query = query.filter(HrmModuleCommonPrompt.enabled == bool(query_object.enabled))
        query = query.order_by(HrmModuleCommonPrompt.update_time.desc(), HrmModuleCommonPrompt.prompt_id.desc())
        total = query.count()
        rows = query.offset((query_object.page_num - 1) * query_object.page_size).limit(query_object.page_size).all()
        return {
            "rows": rows,
            "page_num": query_object.page_num,
            "page_size": query_object.page_size,
            "total": total,
            "has_next": total > query_object.page_num * query_object.page_size,
        }

    @classmethod
    def get_options(cls, db: Session, *, keyword: str | None = None):
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        query = (
            db.query(
                HrmModule.module_code.label("module_code"),
                func.count(HrmModule.module_id).label("module_count"),
                func.count(distinct(HrmModule.project_id)).label("project_count"),
            )
            .filter(
                HrmModule.module_code.isnot(None),
                HrmModule.module_code != "",
                HrmModule.status == QtrDataStatusEnum.normal.value,
            )
            .group_by(HrmModule.module_code)
            .order_by(HrmModule.module_code.asc())
        )
        if keyword:
            query = query.filter(HrmModule.module_code.like(f"%{keyword}%"))
        return query.all()

    @classmethod
    def get_module_counts(cls, db: Session, module_code: str) -> tuple[int, int]:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        row = (
            db.query(
                func.count(HrmModule.module_id),
                func.count(distinct(HrmModule.project_id)),
            )
            .filter(HrmModule.module_code == module_code, HrmModule.status == QtrDataStatusEnum.normal.value)
            .one()
        )
        return int(row[0] or 0), int(row[1] or 0)

    @classmethod
    def add(cls, db: Session, data: dict):
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        entity = HrmModuleCommonPrompt(**data)
        db.add(entity)
        db.flush()
        return entity

    @classmethod
    def update(cls, db: Session, prompt_id: int, data: dict) -> int:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        return (
            db.query(HrmModuleCommonPrompt)
            .filter(HrmModuleCommonPrompt.prompt_id == prompt_id, HrmModuleCommonPrompt.del_flag == "0")
            .update(data)
        )

    @classmethod
    def soft_delete(cls, db: Session, prompt_id: int, data: dict) -> int:
        """同步链路变体（供未迁移域过渡使用，阶段6删除）。"""
        return (
            db.query(HrmModuleCommonPrompt)
            .filter(HrmModuleCommonPrompt.prompt_id == prompt_id, HrmModuleCommonPrompt.del_flag == "0")
            .update({"del_flag": "2", **data})
        )
