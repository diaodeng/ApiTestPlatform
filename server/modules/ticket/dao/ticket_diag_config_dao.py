from __future__ import annotations

from sqlalchemy import func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from modules.ticket.entity.do.ticket_diag_config_do import (
    TicketDiagConfigEntry,
    TicketDiagDbColumnDict,
)
from modules.ticket.entity.vo.ticket_diag_config_vo import (
    TicketDiagConfigEntryQueryModel,
    TicketDiagDbColumnDictQueryModel,
)
from utils.page_util import AsyncPageUtil, PageResponseModel
from utils.snowflake import snowIdWorker


class TicketDiagConfigDao:
    """
    工单AI诊断配置数据库访问层：条目与字段字典的查询与持久化。
    """

    @classmethod
    async def get_entry_by_id(cls, db: AsyncSession, entry_id: int) -> TicketDiagConfigEntry | None:
        """
        按ID查询配置条目。
        :param db: 异步会话
        :param entry_id: 条目ID
        :return: 条目实体或None
        """
        stmt = (
            select(TicketDiagConfigEntry)
            .where(
                TicketDiagConfigEntry.entry_id == entry_id,
                TicketDiagConfigEntry.del_flag == "0",
            )
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def list_entry_page(cls, db: AsyncSession, query: TicketDiagConfigEntryQueryModel) -> PageResponseModel:
        """
        分页查询配置条目。
        :param db: 异步会话
        :param query: 查询条件
        :return: 分页结果
        """
        stmt = cls._build_entry_stmt(query)
        # 分页复用 AsyncPageUtil.paginate（count 自动取自原语句 where 条件）
        return await AsyncPageUtil.paginate(db, stmt, query.page_num, query.page_size, query.is_page)

    @classmethod
    def _build_entry_stmt(cls, query: TicketDiagConfigEntryQueryModel):
        """
        构建条目查询语句。
        :param query: 查询条件
        :return: SQLAlchemy 语句
        """
        conditions = [
            TicketDiagConfigEntry.del_flag == "0",
        ]
        if query.scope_type:
            conditions.append(TicketDiagConfigEntry.scope_type == query.scope_type)
        if query.project_id is not None:
            conditions.append(TicketDiagConfigEntry.project_id == query.project_id)
        if query.module_code:
            conditions.append(TicketDiagConfigEntry.module_code == query.module_code)
        if query.entry_type:
            conditions.append(TicketDiagConfigEntry.entry_type == query.entry_type)
        if query.resource_type:
            conditions.append(TicketDiagConfigEntry.resource_type == query.resource_type)
        if query.keyword:
            like = f"%{query.keyword}%"
            conditions.append(
                or_(
                    TicketDiagConfigEntry.title.like(like),
                    TicketDiagConfigEntry.tags.like(like),
                    TicketDiagConfigEntry.content.like(like),
                )
            )
        stmt = select(TicketDiagConfigEntry).where(*conditions).order_by(
            TicketDiagConfigEntry.sort,
            TicketDiagConfigEntry.create_time.desc(),
        )
        return stmt

    @classmethod
    async def list_enabled_entries_by_scope(
        cls,
        db: AsyncSession,
        *,
        project_id: int,
        module_code: str,
        entry_type: str,
    ) -> list[TicketDiagConfigEntry]:
        """
        查询与目标作用域链相关的全部启用条目（解析服务的输入）。

        覆盖范围：global 全部；project 命中 project_id；module_common 命中
        module_code；module_project 同时命中两者。
        :param db: 异步会话
        :param project_id: 目标项目ID
        :param module_code: 目标模块编码
        :param entry_type: 条目类型 resource/knowledge
        :return: 启用条目列表
        """
        conditions = [
            TicketDiagConfigEntry.del_flag == "0",
            TicketDiagConfigEntry.enabled.is_(True),
            TicketDiagConfigEntry.entry_type == entry_type,
        ]
        scope_conditions = [TicketDiagConfigEntry.scope_type == "global"]
        if project_id:
            scope_conditions.append(
                (TicketDiagConfigEntry.scope_type == "project") & (TicketDiagConfigEntry.project_id == project_id)
            )
        if module_code:
            scope_conditions.append(
                (TicketDiagConfigEntry.scope_type == "module_common")
                & (TicketDiagConfigEntry.module_code == module_code)
            )
        if project_id and module_code:
            scope_conditions.append(
                (TicketDiagConfigEntry.scope_type == "module_project")
                & (TicketDiagConfigEntry.project_id == project_id)
                & (TicketDiagConfigEntry.module_code == module_code)
            )
        stmt = select(TicketDiagConfigEntry).where(*conditions, or_(*scope_conditions))
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def add_entry(cls, db: AsyncSession, entry: TicketDiagConfigEntry) -> TicketDiagConfigEntry:
        """
        新增配置条目。
        :param db: 异步会话
        :param entry: 条目实体
        :return: 保存后的实体
        """
        entry.entry_id = snowIdWorker.get_id()
        db.add(entry)
        await db.flush()
        return entry

    @classmethod
    async def update_entry(cls, db: AsyncSession, *, edit_model, entry: TicketDiagConfigEntry) -> TicketDiagConfigEntry:
        """
        按编辑模型更新条目字段。
        :param db: 异步会话
        :param edit_model: 编辑模型
        :param entry: 待更新实体
        :return: 更新后的实体
        """
        update_data = edit_model.model_dump(exclude_unset=True, by_alias=False)
        for field, value in update_data.items():
            setattr(entry, field, value)
        await db.flush()
        return entry

    @classmethod
    async def delete_entry_by_id(cls, db: AsyncSession, entry_id: int) -> int:
        """
        逻辑删除配置条目。
        :param db: 异步会话
        :param entry_id: 条目ID
        :return: 影响行数
        """
        stmt = (
            update(TicketDiagConfigEntry)
            .where(
                TicketDiagConfigEntry.entry_id == entry_id,
                TicketDiagConfigEntry.del_flag == "0",
            )
            .values(del_flag="2")
        )
        result = await db.execute(stmt.execution_options(synchronize_session=False))
        return result.rowcount or 0

    @classmethod
    async def get_dict_by_id(cls, db: AsyncSession, dict_id: int) -> TicketDiagDbColumnDict | None:
        """
        按ID查询字段字典行。
        :param db: 异步会话
        :param dict_id: 字典ID
        :return: 实体或None
        """
        stmt = select(TicketDiagDbColumnDict).where(
            TicketDiagDbColumnDict.dict_id == dict_id,
            TicketDiagDbColumnDict.del_flag == "0",
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def list_dict_page(cls, db: AsyncSession, query: TicketDiagDbColumnDictQueryModel) -> PageResponseModel:
        """
        分页查询字段字典。
        :param db: 异步会话
        :param query: 查询条件
        :return: 分页结果
        """
        stmt = cls._build_dict_stmt(query)
        # 分页复用 AsyncPageUtil.paginate（count 自动取自原语句 where 条件）
        return await AsyncPageUtil.paginate(db, stmt, query.page_num, query.page_size, query.is_page)

    @classmethod
    def _build_dict_stmt(cls, query: TicketDiagDbColumnDictQueryModel):
        """
        构建字段字典查询语句。
        :param query: 查询条件
        :param count_mode: True 返回 count 语句
        :return: SQLAlchemy 语句
        """
        conditions = [
            TicketDiagDbColumnDict.del_flag == "0",
        ]
        if query.db_key:
            conditions.append(TicketDiagDbColumnDict.db_key == query.db_key)
        if query.table_name:
            conditions.append(TicketDiagDbColumnDict.table_name == query.table_name)
        if query.module_code:
            # 空关联表示全模块；完整编码匹配避免 pos 误命中 pos_sale。
            conditions.append(cls._module_dict_condition(query.module_code))
        if query.status is not None and query.status != "":
            # 通用 QueryModel 带 status 字段：此处复用为启用筛选（true/false/1/0）
            enabled_value = str(query.status).lower() in ("true", "1")
            conditions.append(TicketDiagDbColumnDict.enabled.is_(enabled_value))
        if query.keyword:
            like = f"%{query.keyword}%"
            conditions.append(
                or_(
                    TicketDiagDbColumnDict.db_key.like(like),
                    TicketDiagDbColumnDict.table_name.like(like),
                    TicketDiagDbColumnDict.column_name.like(like),
                    TicketDiagDbColumnDict.column_desc.like(like),
                )
            )
        return select(TicketDiagDbColumnDict).where(*conditions).order_by(
            TicketDiagDbColumnDict.db_key,
            TicketDiagDbColumnDict.table_name,
            TicketDiagDbColumnDict.column_name,
        )

    @staticmethod
    def _module_dict_condition(module_code: str):
        """按逗号分隔的模块编码精确筛选；空关联对所有模块开放。"""
        codes = func.replace(TicketDiagDbColumnDict.related_module_codes, " ", "")
        # LIKE 的 %/_ 是通配符，使用 ESCAPE 后才可按模块原始编码精确匹配。
        escaped = module_code.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        return or_(codes == "", ("," + codes + ",").like(f"%,{escaped},%", escape="\\"))

    @classmethod
    async def list_enabled_dict_by_db_keys(
        cls,
        db: AsyncSession,
        db_keys: list[str],
        module_code: str,
    ) -> list[TicketDiagDbColumnDict]:
        """
        按数据库标识集合与模块编码筛选启用字典行。
        :param db: 异步会话
        :param db_keys: 数据库标识列表（来自解析后的 database 资源）
        :param module_code: 目标模块编码，用于 related_module_codes 筛选
        :return: 字典行列表
        """
        if not db_keys:
            # 无资源授权时禁止退化为全库查询（MCP get_database_schema 同样依赖此约束）。
            return []
        conditions = [
            TicketDiagDbColumnDict.del_flag == "0",
            TicketDiagDbColumnDict.enabled.is_(True),
            TicketDiagDbColumnDict.db_key.in_(db_keys),
        ]
        if module_code:
            conditions.append(TicketDiagConfigDao._module_dict_condition(module_code))
        else:
            # 无模块上下文时只显示所有模块公用字段。
            conditions.append(func.trim(TicketDiagDbColumnDict.related_module_codes) == "")
        stmt = select(TicketDiagDbColumnDict).where(*conditions).order_by(
            TicketDiagDbColumnDict.db_key,
            TicketDiagDbColumnDict.table_name,
            TicketDiagDbColumnDict.column_name,
        )
        return list((await db.execute(stmt)).scalars().all())

    @classmethod
    async def get_dict_by_unique_key(
        cls,
        db: AsyncSession,
        db_key: str,
        table_name: str,
        column_name: str,
    ) -> TicketDiagDbColumnDict | None:
        """
        按唯一键查询字典行（新增前查重）。
        :param db: 异步会话
        :param db_key: 数据库标识
        :param table_name: 表名
        :param column_name: 字段名
        :return: 实体或None
        """
        stmt = select(TicketDiagDbColumnDict).where(
            TicketDiagDbColumnDict.db_key == db_key,
            TicketDiagDbColumnDict.table_name == table_name,
            TicketDiagDbColumnDict.column_name == column_name,
            TicketDiagDbColumnDict.del_flag == "0",
        )
        return (await db.execute(stmt)).scalars().first()

    @classmethod
    async def add_dict(cls, db: AsyncSession, row: TicketDiagDbColumnDict) -> TicketDiagDbColumnDict:
        """
        新增字典行。
        :param db: 异步会话
        :param row: 实体
        :return: 保存后的实体
        """
        row.dict_id = snowIdWorker.get_id()
        db.add(row)
        await db.flush()
        return row

    @classmethod
    async def update_dict(cls, db: AsyncSession, *, edit_model, row: TicketDiagDbColumnDict) -> TicketDiagDbColumnDict:
        """
        按编辑模型更新字典行。
        :param db: 异步会话
        :param edit_model: 编辑模型
        :param row: 待更新实体
        :return: 更新后的实体
        """
        update_data = edit_model.model_dump(exclude_unset=True, by_alias=False)
        for field, value in update_data.items():
            setattr(row, field, value)
        await db.flush()
        return row

    @classmethod
    async def delete_dict_by_id(cls, db: AsyncSession, dict_id: int) -> int:
        """
        逻辑删除字典行。
        :param db: 异步会话
        :param dict_id: 字典ID
        :return: 影响行数
        """
        stmt = (
            update(TicketDiagDbColumnDict)
            .where(
                TicketDiagDbColumnDict.dict_id == dict_id,
                TicketDiagDbColumnDict.del_flag == "0",
            )
            .values(del_flag="2")
        )
        result = await db.execute(stmt.execution_options(synchronize_session=False))
        return result.rowcount or 0


class TicketDiagConfigDaoSync:
    """
    同步会话版本的诊断配置数据访问。

    AI 分析链路同步组装路径（resolve_prompt_layers_sync 同款场景）使用，
    与异步版本字段口径一致。
    """

    @classmethod
    def list_enabled_entries_by_scope_sync(
        cls,
        db: Session,
        *,
        project_id: int,
        module_code: str,
        entry_type: str,
    ) -> list[TicketDiagConfigEntry]:
        """
        同步查询与目标作用域链相关的全部启用条目。
        :param db: 同步会话
        :param project_id: 目标项目ID
        :param module_code: 目标模块编码
        :param entry_type: 条目类型
        :return: 启用条目列表
        """
        conditions = [
            TicketDiagConfigEntry.del_flag == "0",
            TicketDiagConfigEntry.enabled.is_(True),
            TicketDiagConfigEntry.entry_type == entry_type,
        ]
        scope_conditions = [TicketDiagConfigEntry.scope_type == "global"]
        if project_id:
            scope_conditions.append(
                (TicketDiagConfigEntry.scope_type == "project") & (TicketDiagConfigEntry.project_id == project_id)
            )
        if module_code:
            scope_conditions.append(
                (TicketDiagConfigEntry.scope_type == "module_common")
                & (TicketDiagConfigEntry.module_code == module_code)
            )
        if project_id and module_code:
            scope_conditions.append(
                (TicketDiagConfigEntry.scope_type == "module_project")
                & (TicketDiagConfigEntry.project_id == project_id)
                & (TicketDiagConfigEntry.module_code == module_code)
            )
        stmt = select(TicketDiagConfigEntry).where(*conditions, or_(*scope_conditions))
        return list(db.execute(stmt).scalars().all())

    @classmethod
    def list_enabled_dict_by_db_keys_sync(
        cls,
        db: Session,
        db_keys: list[str],
        module_code: str,
    ) -> list[TicketDiagDbColumnDict]:
        """
        同步按数据库标识集合与模块编码筛选启用字典行。
        :param db: 同步会话
        :param db_keys: 数据库标识列表
        :param module_code: 目标模块编码
        :return: 字典行列表
        """
        if not db_keys:
            # 无资源授权时禁止退化为全库查询（MCP get_database_schema 同样依赖此约束）。
            return []
        conditions = [
            TicketDiagDbColumnDict.del_flag == "0",
            TicketDiagDbColumnDict.enabled.is_(True),
            TicketDiagDbColumnDict.db_key.in_(db_keys),
        ]
        if module_code:
            conditions.append(TicketDiagConfigDao._module_dict_condition(module_code))
        else:
            # 无模块上下文时只显示所有模块公用字段。
            conditions.append(func.trim(TicketDiagDbColumnDict.related_module_codes) == "")
        stmt = select(TicketDiagDbColumnDict).where(*conditions).order_by(
            TicketDiagDbColumnDict.db_key,
            TicketDiagDbColumnDict.table_name,
            TicketDiagDbColumnDict.column_name,
        )
        return list(db.execute(stmt).scalars().all())
