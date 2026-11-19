from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from exceptions.exception import QTRBaseError
from modules.ticket.dao.ticket_diag_config_dao import TicketDiagConfigDao
from modules.ticket.entity.do.ticket_diag_config_do import TicketDiagConfigEntry, TicketDiagDbColumnDict
from modules.ticket.entity.vo.ticket_diag_config_vo import (
    SCOPE_MODULE_COMMON,
    SCOPE_PROJECT,
    TicketDiagConfigEntryCreateModel,
    TicketDiagConfigEntryEditModel,
    TicketDiagConfigEntryQueryModel,
    TicketDiagDbColumnDictCreateModel,
    TicketDiagDbColumnDictEditModel,
    TicketDiagDbColumnDictQueryModel,
)
from utils.log_util import logger
from utils.page_util import PageResponseModel


class TicketDiagConfigAdminService:
    """
    诊断配置管理服务：条目与字段字典的增删改查编排。

    只做业务校验与编排，查询/持久化在 DAO；解析合并能力在
    TicketDiagConfigResolveService（被 prompt 注入与 MCP 共用）。
    """

    @classmethod
    async def list_entries(cls, db: AsyncSession, query: TicketDiagConfigEntryQueryModel) -> PageResponseModel:
        """
        分页查询配置条目。
        :param db: 异步会话
        :param query: 查询条件
        :return: 分页结果
        """
        return await TicketDiagConfigDao.list_entry_page(db, query)

    @classmethod
    async def create_entry(
        cls,
        db: AsyncSession,
        create_model: TicketDiagConfigEntryCreateModel,
        current_user_name: str,
    ) -> TicketDiagConfigEntry:
        """
        新增配置条目，含作用域结构校验与 resource content 校验（模型层已做）。
        :param db: 异步会话
        :param create_model: 新增模型
        :param current_user_name: 当前操作人
        :return: 保存后的实体
        """
        cls._validate_scope_reference(db, create_model)
        entry = TicketDiagConfigEntry(
            scope_type=create_model.scope_type,
            project_id=create_model.project_id,
            module_code=create_model.module_code,
            entry_type=create_model.entry_type,
            resource_type=create_model.resource_type,
            resource_key=create_model.resource_key,
            title=create_model.title,
            content=create_model.content,
            tags=create_model.tags,
            source_url=create_model.source_url,
            enabled=create_model.enabled,
            sort=create_model.sort,
            remark=create_model.remark or "",
            create_by=current_user_name,
            update_by=current_user_name,
        )
        entry = await TicketDiagConfigDao.add_entry(db, entry)
        logger.info(f"新增诊断配置条目成功 entry_id={entry.entry_id} scope={entry.scope_type} title={entry.title}")
        return entry

    @classmethod
    async def edit_entry(
        cls,
        db: AsyncSession,
        edit_model: TicketDiagConfigEntryEditModel,
        current_user_name: str,
    ) -> TicketDiagConfigEntry:
        """
        编辑配置条目。
        :param db: 异步会话
        :param edit_model: 编辑模型
        :param current_user_name: 当前操作人
        :return: 更新后的实体
        """
        entry = await TicketDiagConfigDao.get_entry_by_id(db, edit_model.entry_id)
        if not entry:
            raise QTRBaseError(message="配置条目不存在或已删除")
        # 编辑同样复用创建规则校验（作用域归一、resource content 结构）
        cls._validate_entry_payload(edit_model)
        await cls._validate_scope_reference_by_fields(
            db, edit_model.scope_type, edit_model.project_id, edit_model.module_code
        )
        entry = await TicketDiagConfigDao.update_entry(db, edit_model=edit_model, entry=entry)
        entry.update_by = current_user_name
        await db.flush()
        logger.info(f"编辑诊断配置条目成功 entry_id={entry.entry_id} title={entry.title}")
        return entry

    @classmethod
    async def delete_entry(cls, db: AsyncSession, entry_id: int, current_user_name: str) -> None:
        """
        逻辑删除配置条目。
        :param db: 异步会话
        :param entry_id: 条目ID
        :param current_user_name: 当前操作人
        """
        rows = await TicketDiagConfigDao.delete_entry_by_id(db, entry_id)
        if not rows:
            raise QTRBaseError(message="配置条目不存在或已删除")
        logger.info(f"删除诊断配置条目成功 entry_id={entry_id} operator={current_user_name}")

    @classmethod
    async def _validate_scope_reference(cls, db: AsyncSession, create_model: TicketDiagConfigEntryCreateModel) -> None:
        """
        校验作用域引用的项目/模块真实存在，防止配置挂在不存在的维度上。
        :param db: 异步会话
        :param create_model: 新增模型
        """
        await cls._validate_scope_reference_by_fields(
            db, create_model.scope_type, create_model.project_id, create_model.module_code
        )

    @classmethod
    async def _validate_scope_reference_by_fields(
        cls,
        db: AsyncSession,
        scope_type: str,
        project_id: int,
        module_code: str,
    ) -> None:
        """
        按字段校验作用域引用（创建与编辑共用）。
        :param db: 异步会话
        :param scope_type: 作用域
        :param project_id: 项目ID
        :param module_code: 模块编码
        """
        scope = scope_type
        if scope == SCOPE_PROJECT or scope == "module_project":
            if not project_id:
                raise QTRBaseError(message="project/module_project 作用域必须指定项目")
            exists = await cls._project_exists(db, project_id)
            if not exists:
                raise QTRBaseError(message="指定的项目不存在")
        if scope == SCOPE_MODULE_COMMON or scope == "module_project":
            if not module_code:
                raise QTRBaseError(message="module_common/module_project 作用域必须指定模块编码")

    @classmethod
    def _validate_entry_payload(cls, edit_model: TicketDiagConfigEntryEditModel) -> None:
        """
        编辑入口复用创建模型的结构校验（content JSON、resource_type 合法性）。
        :param edit_model: 编辑模型
        """
        TicketDiagConfigEntryCreateModel(
            scope_type=edit_model.scope_type,
            project_id=edit_model.project_id,
            module_code=edit_model.module_code,
            entry_type=edit_model.entry_type,
            resource_type=edit_model.resource_type,
            resource_key=edit_model.resource_key,
            title=edit_model.title,
            content=edit_model.content,
            tags=edit_model.tags,
            source_url=edit_model.source_url,
            enabled=edit_model.enabled,
            sort=edit_model.sort,
            remark=edit_model.remark,
        )

    @classmethod
    async def _project_exists(cls, db: AsyncSession, project_id: int) -> bool:
        """
        校验项目ID是否存在于 hrm_project。
        :param db: 异步会话
        :param project_id: 项目ID
        :return: 是否存在
        """
        from sqlalchemy import select

        from module_hrm.entity.do.project_do import HrmProject

        stmt = select(HrmProject.project_id).where(
            HrmProject.project_id == project_id,
            HrmProject.del_flag == "0",
        )
        return (await db.execute(stmt)).scalar() is not None

    @classmethod
    async def list_dicts(cls, db: AsyncSession, query: TicketDiagDbColumnDictQueryModel) -> PageResponseModel:
        """
        分页查询字段字典。
        :param db: 异步会话
        :param query: 查询条件
        :return: 分页结果
        """
        return await TicketDiagConfigDao.list_dict_page(db, query)

    @classmethod
    async def create_dict(
        cls,
        db: AsyncSession,
        create_model: TicketDiagDbColumnDictCreateModel,
        current_user_name: str,
    ) -> TicketDiagDbColumnDict:
        """
        新增字段字典行，唯一键查重。
        :param db: 异步会话
        :param create_model: 新增模型
        :param current_user_name: 当前操作人
        :return: 保存后的实体
        """
        existed = await TicketDiagConfigDao.get_dict_by_unique_key(
            db, create_model.db_key, create_model.table_name, create_model.column_name
        )
        if existed:
            raise QTRBaseError(
                message=f"字段已存在：{create_model.db_key}.{create_model.table_name}.{create_model.column_name}"
            )
        row = TicketDiagDbColumnDict(
            db_key=create_model.db_key,
            table_name=create_model.table_name,
            column_name=create_model.column_name,
            column_type=create_model.column_type,
            column_desc=create_model.column_desc,
            enum_values=create_model.enum_values,
            related_module_codes=create_model.related_module_codes,
            enabled=create_model.enabled,
            create_by=current_user_name,
            update_by=current_user_name,
        )
        row = await TicketDiagConfigDao.add_dict(db, row)
        logger.info(f"新增字段字典行成功 dict_id={row.dict_id} key={row.db_key}.{row.table_name}.{row.column_name}")
        return row

    @classmethod
    async def edit_dict(
        cls,
        db: AsyncSession,
        edit_model: TicketDiagDbColumnDictEditModel,
        current_user_name: str,
    ) -> TicketDiagDbColumnDict:
        """
        编辑字段字典行，唯一键查重（排除自身）。
        :param db: 异步会话
        :param edit_model: 编辑模型
        :param current_user_name: 当前操作人
        :return: 更新后的实体
        """
        row = await TicketDiagConfigDao.get_dict_by_id(db, edit_model.dict_id)
        if not row:
            raise QTRBaseError(message="字段字典行不存在或已删除")
        if (
            edit_model.db_key != row.db_key
            or edit_model.table_name != row.table_name
            or edit_model.column_name != row.column_name
        ):
            existed = await TicketDiagConfigDao.get_dict_by_unique_key(
                db, edit_model.db_key, edit_model.table_name, edit_model.column_name
            )
            if existed:
                raise QTRBaseError(
                    message=f"字段已存在：{edit_model.db_key}.{edit_model.table_name}.{edit_model.column_name}"
                )
        row = await TicketDiagConfigDao.update_dict(db, edit_model=edit_model, row=row)
        row.update_by = current_user_name
        await db.flush()
        logger.info(f"编辑字段字典行成功 dict_id={row.dict_id}")
        return row

    @classmethod
    async def delete_dict(cls, db: AsyncSession, dict_id: int, current_user_name: str) -> None:
        """
        逻辑删除字段字典行。
        :param db: 异步会话
        :param dict_id: 字典ID
        :param current_user_name: 当前操作人
        """
        rows = await TicketDiagConfigDao.delete_dict_by_id(db, dict_id)
        if not rows:
            raise QTRBaseError(message="字段字典行不存在或已删除")
        logger.info(f"删除字段字典行成功 dict_id={dict_id} operator={current_user_name}")

    @classmethod
    async def preview_resolve(cls, db: AsyncSession, project_id: int, module_code: str) -> dict:
        """
        解析预览：按项目+模块执行解析合并并返回完整上下文（管理页调试用）。
        :param db: 异步会话
        :param project_id: 项目ID
        :param module_code: 模块编码
        :return: 解析上下文（camelCase dict）
        """
        from modules.ticket.service.diag_config.ticket_diag_config_resolve_service import (
            TicketDiagConfigResolveService,
        )

        context = await TicketDiagConfigResolveService.resolve_module_context(
            db, project_id=project_id, module_code=module_code
        )
        context = await TicketDiagConfigResolveService.attach_db_dict(db, context)
        return context.model_dump(by_alias=True)

    @classmethod
    def parse_ddl(cls, parse_model) -> dict:
        """
        解析粘贴的 MySQL CREATE TABLE 为字段行候选列表（纯解析，不落库）。
        :param parse_model: TicketDiagDbDictParseDdlModel
        :return: {tableName, rows: [{columnName, columnType, columnDesc, enumValues}]}
        """
        from utils.mysql_ddl_parse_util import parse_mysql_create_table

        try:
            table_name, columns = parse_mysql_create_table(parse_model.ddl)
        except ValueError as e:
            raise QTRBaseError(message=str(e)) from e
        return {
            "tableName": table_name,
            "rows": [
                {
                    "columnName": c.column_name,
                    "columnType": c.column_type,
                    "columnDesc": c.column_desc,
                    "enumValues": c.enum_values,
                }
                for c in columns
            ],
        }

    @classmethod
    async def batch_import_dicts(
        cls,
        db: AsyncSession,
        import_model,
        current_user_name: str,
    ) -> dict:
        """
        字段字典批量导入：按唯一键逐行落库，已存在行按 skipExisting 跳过或报错。
        :param db: 异步会话
        :param import_model: TicketDiagDbDictBatchImportModel
        :param current_user_name: 当前操作人
        :return: {inserted, skipped, duplicate} 导入统计
        """
        inserted = 0
        skipped = 0
        duplicate_names: list[str] = []
        for row_model in import_model.rows:
            existed = await TicketDiagConfigDao.get_dict_by_unique_key(
                db, import_model.db_key, import_model.table_name, row_model.column_name
            )
            if existed:
                # 已存在行：跳过模式静默计数，严格模式整批报错由调用方回滚
                if import_model.skip_existing:
                    skipped += 1
                    duplicate_names.append(row_model.column_name)
                    continue
                raise QTRBaseError(
                    message=f"字段已存在：{import_model.db_key}.{import_model.table_name}.{row_model.column_name}"
                )
            row = TicketDiagDbColumnDict(
                db_key=import_model.db_key,
                table_name=import_model.table_name,
                column_name=row_model.column_name,
                column_type=row_model.column_type,
                column_desc=row_model.column_desc or row_model.column_name,
                enum_values=row_model.enum_values or None,
                related_module_codes=import_model.related_module_codes,
                enabled=import_model.enabled,
                create_by=current_user_name,
                update_by=current_user_name,
            )
            await TicketDiagConfigDao.add_dict(db, row)
            inserted += 1
        logger.info(
            f"字段字典批量导入完成 db_key={import_model.db_key} table={import_model.table_name} "
            f"inserted={inserted} skipped={skipped} operator={current_user_name}"
        )
        return {"inserted": inserted, "skipped": skipped, "duplicateColumns": duplicate_names}
