from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from config.get_db import async_get_db
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_admin.service.login_service import LoginService
from modules.ticket.entity.vo.ticket_diag_config_vo import (
    TicketDiagConfigEntryCreateModel,
    TicketDiagConfigEntryEditModel,
    TicketDiagConfigEntryQueryModel,
    TicketDiagDbColumnDictCreateModel,
    TicketDiagDbColumnDictEditModel,
    TicketDiagDbColumnDictQueryModel,
    TicketDiagDbDictBatchImportModel,
    TicketDiagDbDictPageResponseModel,
    TicketDiagDbDictParseDdlModel,
    TicketDiagEntryPageResponseModel,
)
from modules.ticket.service.diag_config.ticket_diag_config_admin_service import TicketDiagConfigAdminService
from utils.log_util import logger
from utils.response_util import ResponseUtil

ticketDiagConfigController = APIRouter(
    prefix="/ticket/diag-config", dependencies=[Depends(LoginService.get_current_user)]
)


@ticketDiagConfigController.get(
    "/entries",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:diagconfig:list"))],
)
async def list_diag_entries(
    request: Request,
    query: TicketDiagConfigEntryQueryModel = Depends(),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    分页查询诊断配置条目接口。
    :param request: 请求对象
    :param query: 分页与筛选条件（作用域/项目/模块/类型/关键词）
    :param query_db: 数据库会话
    :return: 分页条目列表
    """
    try:
        page_result = await TicketDiagConfigAdminService.list_entries(query_db, query)
        # DAO 分页工具序列化出的 JSON 边界再做结构校验，保留分页元信息。
        rows = page_result.rows if query.is_page else page_result
        payload = {"rows": rows}
        if query.is_page:
            payload.update(page_result.model_dump(exclude={"rows"}))
        result = TicketDiagEntryPageResponseModel.model_validate(payload)
        return ResponseUtil.success(model_content=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketDiagConfigController.post(
    "/entries",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:diagconfig:add"))],
)
async def create_diag_entry(
    request: Request,
    create_object: TicketDiagConfigEntryCreateModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    新增诊断配置条目接口。
    :param request: 请求对象
    :param create_object: 条目内容（作用域/类型/标题/content）
    :param query_db: 数据库会话
    :param current_user: 当前登录用户
    :return: 保存后的条目
    """
    try:
        entry = await TicketDiagConfigAdminService.create_entry(query_db, create_object, current_user.user.user_name)
        await query_db.commit()
        return ResponseUtil.success(
            data={
                "entryId": str(entry.entry_id),
                "title": entry.title,
                "scopeType": entry.scope_type,
            }
        )
    except Exception as e:
        await query_db.rollback()
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketDiagConfigController.put(
    "/entries",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:diagconfig:edit"))],
)
async def edit_diag_entry(
    request: Request,
    edit_object: TicketDiagConfigEntryEditModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    编辑诊断配置条目接口。
    :param request: 请求对象
    :param edit_object: 编辑内容
    :param query_db: 数据库会话
    :param current_user: 当前登录用户
    :return: 更新后的条目
    """
    try:
        entry = await TicketDiagConfigAdminService.edit_entry(query_db, edit_object, current_user.user.user_name)
        await query_db.commit()
        return ResponseUtil.success(
            data={
                "entryId": str(entry.entry_id),
                "title": entry.title,
                "scopeType": entry.scope_type,
            }
        )
    except Exception as e:
        await query_db.rollback()
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketDiagConfigController.delete(
    "/entries/{entry_id}",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:diagconfig:remove"))],
)
async def delete_diag_entry(
    request: Request,
    entry_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    删除诊断配置条目接口（逻辑删除）。
    :param request: 请求对象
    :param entry_id: 条目ID
    :param query_db: 数据库会话
    :param current_user: 当前登录用户
    :return: 操作结果
    """
    try:
        await TicketDiagConfigAdminService.delete_entry(query_db, entry_id, current_user.user.user_name)
        await query_db.commit()
        return ResponseUtil.success(msg="删除成功")
    except Exception as e:
        await query_db.rollback()
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketDiagConfigController.get(
    "/resolve-preview",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:diagconfig:list"))],
)
async def resolve_diag_context(
    request: Request,
    # 前端走 camelCase 查询参数，裸 snake_case 参数收不到会被判缺失（参数或数据异常: project_id），必须显式 alias
    project_id: int = Query(alias="projectId"),
    module_code: str = Query(default="", alias="moduleCode"),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    解析预览接口：按项目+模块执行四层合并，管理页调试配置生效结果。
    :param request: 请求对象
    :param project_id: 项目ID
    :param module_code: 模块编码
    :param query_db: 数据库会话
    :return: 合并后的模块上下文（生效资源/知识/字段字典/摘要）
    """
    try:
        context = await TicketDiagConfigAdminService.preview_resolve(query_db, project_id, module_code)
        return ResponseUtil.success(data=context.model_dump(by_alias=True))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketDiagConfigController.get(
    "/db-dicts",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:diagconfig:list"))],
)
async def list_diag_dicts(
    request: Request,
    query: TicketDiagDbColumnDictQueryModel = Depends(),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    分页查询字段字典接口。
    :param request: 请求对象
    :param query: 分页与筛选条件（库/表/模块/关键词）
    :param query_db: 数据库会话
    :return: 分页字典列表
    """
    try:
        page_result = await TicketDiagConfigAdminService.list_dicts(query_db, query)
        rows = page_result.rows if query.is_page else page_result
        payload = {"rows": rows}
        if query.is_page:
            payload.update(page_result.model_dump(exclude={"rows"}))
        result = TicketDiagDbDictPageResponseModel.model_validate(payload)
        return ResponseUtil.success(model_content=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketDiagConfigController.post(
    "/db-dicts",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:diagconfig:add"))],
)
async def create_diag_dict(
    request: Request,
    create_object: TicketDiagDbColumnDictCreateModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    新增字段字典行接口。
    :param request: 请求对象
    :param create_object: 字典行内容
    :param query_db: 数据库会话
    :param current_user: 当前登录用户
    :return: 保存后的字典行
    """
    try:
        row = await TicketDiagConfigAdminService.create_dict(query_db, create_object, current_user.user.user_name)
        await query_db.commit()
        return ResponseUtil.success(data={"dictId": str(row.dict_id)})
    except Exception as e:
        await query_db.rollback()
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketDiagConfigController.put(
    "/db-dicts",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:diagconfig:edit"))],
)
async def edit_diag_dict(
    request: Request,
    edit_object: TicketDiagDbColumnDictEditModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    编辑字段字典行接口。
    :param request: 请求对象
    :param edit_object: 编辑内容
    :param query_db: 数据库会话
    :param current_user: 当前登录用户
    :return: 更新后的字典行
    """
    try:
        row = await TicketDiagConfigAdminService.edit_dict(query_db, edit_object, current_user.user.user_name)
        await query_db.commit()
        return ResponseUtil.success(data={"dictId": str(row.dict_id)})
    except Exception as e:
        await query_db.rollback()
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketDiagConfigController.delete(
    "/db-dicts/{dict_id}",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:diagconfig:remove"))],
)
async def delete_diag_dict(
    request: Request,
    dict_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    删除字段字典行接口（逻辑删除）。
    :param request: 请求对象
    :param dict_id: 字典行ID
    :param query_db: 数据库会话
    :param current_user: 当前登录用户
    :return: 操作结果
    """
    try:
        await TicketDiagConfigAdminService.delete_dict(query_db, dict_id, current_user.user.user_name)
        await query_db.commit()
        return ResponseUtil.success(msg="删除成功")
    except Exception as e:
        await query_db.rollback()
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketDiagConfigController.post(
    "/db-dicts/parse-ddl",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:diagconfig:add"))],
)
async def parse_dict_ddl(
    request: Request,
    parse_object: TicketDiagDbDictParseDdlModel,
):
    """
    DDL 解析接口：把粘贴的 CREATE TABLE 解析为字段行候选列表（纯解析，不落库）。
    :param request: 请求对象
    :param parse_object: 含 ddl 文本
    :return: {tableName, rows} 候选字段行
    """
    try:
        result = TicketDiagConfigAdminService.parse_ddl(parse_object)
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketDiagConfigController.post(
    "/db-dicts/batch-import",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:diagconfig:add"))],
)
async def batch_import_dicts(
    request: Request,
    import_object: TicketDiagDbDictBatchImportModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    字段字典批量导入接口：确认后的字段行一次性落库，已存在行可跳过。
    :param request: 请求对象
    :param import_object: 库标识+表名+字段行列表
    :param query_db: 数据库会话
    :param current_user: 当前登录用户
    :return: 导入统计 {inserted, skipped, duplicateColumns}
    """
    try:
        stat = await TicketDiagConfigAdminService.batch_import_dicts(
            query_db, import_object, current_user.user.user_name
        )
        await query_db.commit()
        return ResponseUtil.success(data=stat, msg=f"导入完成：新增 {stat['inserted']} 条，跳过 {stat['skipped']} 条")
    except Exception as e:
        await query_db.rollback()
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
