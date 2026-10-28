"""工单 DB 在线查看控制器。

职责边界：只负责路由、权限、Pydantic 参数校验、线程池包装与响应转换，
业务编排全部在 `modules.ticket.service.db_browse` 子服务中完成。

接口清单（前缀 /ticket）：
- GET  /db/files    列出解压目录中可在线查看的 SQLite 文件
- GET  /db/catalog  读取单库的表/视图/字段/行数目录
- GET  /db/rows     分页读取指定表数据
- POST /db/query    执行单条只读 SQL
- POST /db/cell     读取单元格完整内容（列表按 4096 字符截断时的补全）
- POST /db/export   导出表数据或 SQL 结果为 xlsx/csv
"""
from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.concurrency import run_in_threadpool
from sqlalchemy.orm import Session

from config.get_db import get_db
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.service.login_service import LoginService
from modules.ticket.entity.vo.ticket_db_vo import (
    TicketDbCellQueryModel,
    TicketDbExportModel,
    TicketDbRowsQueryModel,
    TicketDbSqlQueryModel,
)
from modules.ticket.service.db_browse.ticket_db_catalog_service import TicketDbCatalogService
from modules.ticket.service.db_browse.ticket_db_export_service import TicketDbExportService
from modules.ticket.service.db_browse.ticket_db_file_service import TicketDbFileService
from modules.ticket.service.db_browse.ticket_db_query_service import TicketDbQueryService
from utils.log_util import logger
from utils.response_util import ResponseUtil

ticketDbController = APIRouter(prefix="/ticket", dependencies=[Depends(LoginService.get_current_user)])

# 导出响应的媒体类型
_EXPORT_MEDIA_TYPES = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv; charset=utf-8",
}


@ticketDbController.get(
    "/db/files",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def list_ticket_db_files(
    request: Request,
    ticket_id: int = Query(default=0, alias="ticketId"),
    record_id: int | None = Query(default=None, alias="recordId"),
    query_db: Session = Depends(get_db),
):
    """
    列出工单日志解压目录中可在线查看的 SQLite 数据库文件。

    :param request: 请求对象
    :param ticket_id: 工单ID，0 表示未关联工单的独立拉取记录
    :param record_id: 日志拉取记录ID
    :param query_db: 数据库会话，用于校验记录归属
    :return: 数据库文件列表
    """
    try:
        files = await run_in_threadpool(TicketDbFileService.list_files, query_db, ticket_id, record_id)
        return ResponseUtil.success(data=[item.model_dump(by_alias=True) for item in files])
    except ValueError as exc:
        logger.warning(f"工单 DB 文件列表校验失败，ticket_id={ticket_id}，record_id={record_id}，原因：{exc}")
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=f"读取数据库文件列表失败：{exc}")


@ticketDbController.get(
    "/db/catalog",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def get_ticket_db_catalog(
    request: Request,
    file: str,
    ticket_id: int = Query(default=0, alias="ticketId"),
    record_id: int | None = Query(default=None, alias="recordId"),
    query_db: Session = Depends(get_db),
):
    """
    读取指定数据库文件的表/视图/字段/行数目录。

    :param request: 请求对象
    :param file: 数据库文件相对路径
    :param ticket_id: 工单ID
    :param record_id: 日志拉取记录ID
    :param query_db: 数据库会话
    :return: 目录模型
    """
    try:
        catalog = await run_in_threadpool(
            TicketDbCatalogService.get_catalog, query_db, ticket_id, record_id, file
        )
        return ResponseUtil.success(data=catalog.model_dump(by_alias=True))
    except ValueError as exc:
        logger.warning(f"工单 DB 目录读取失败，ticket_id={ticket_id}，file={file}，原因：{exc}")
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=f"读取数据库目录失败：{exc}")


@ticketDbController.get(
    "/db/rows",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def list_ticket_db_rows(
    request: Request,
    query: TicketDbRowsQueryModel = Depends(TicketDbRowsQueryModel.as_query),
    query_db: Session = Depends(get_db),
):
    """
    分页读取指定数据表的数据行。

    :param request: 请求对象
    :param query: 分页浏览参数（文件、表名、页码、每页行数、排序）
    :param query_db: 数据库会话
    :return: 分页结果
    """
    try:
        page = await run_in_threadpool(TicketDbQueryService.fetch_rows, query_db, query)
        return ResponseUtil.success(data=page.model_dump(by_alias=True))
    except ValueError as exc:
        logger.warning(
            f"工单 DB 表数据读取失败，ticket_id={query.ticket_id}，file={query.file}，"
            f"table={query.table}，原因：{exc}"
        )
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=f"读取表数据失败：{exc}")


@ticketDbController.post(
    "/db/query",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def execute_ticket_db_query(
    request: Request,
    model: TicketDbSqlQueryModel,
    query_db: Session = Depends(get_db),
):
    """
    执行单条只读 SQL（SELECT / WITH / EXPLAIN / 只读 PRAGMA）。

    :param request: 请求对象
    :param model: 查询参数（文件、SQL、最大行数、超时）
    :param query_db: 数据库会话
    :return: 查询结果
    """
    try:
        result = await run_in_threadpool(TicketDbQueryService.execute_sql, query_db, model)
        return ResponseUtil.success(data=result.model_dump(by_alias=True))
    except ValueError as exc:
        logger.warning(
            f"工单 DB 只读查询被拒绝，ticket_id={model.ticket_id}，file={model.file}，原因：{exc}"
        )
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=f"SQL 查询失败：{exc}")


@ticketDbController.post(
    "/db/cell",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def get_ticket_db_cell(
    request: Request,
    model: TicketDbCellQueryModel,
    query_db: Session = Depends(get_db),
):
    """
    读取单元格完整内容（列表接口按 4096 字符截断，双击查看时按需取全文）。

    :param request: 请求对象
    :param model: 单元格参数（文件、表、字段、行标识、最大字符数）
    :param query_db: 数据库会话
    :return: 单元格完整内容与长度
    """
    try:
        cell = await run_in_threadpool(TicketDbQueryService.fetch_cell, query_db, model)
        return ResponseUtil.success(data=cell.model_dump(by_alias=True))
    except ValueError as exc:
        logger.warning(
            f"工单 DB 单元格读取失败，ticket_id={model.ticket_id}，file={model.file}，"
            f"table={model.table}，column={model.column}，原因：{exc}"
        )
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=f"读取单元格内容失败：{exc}")


@ticketDbController.post(
    "/db/export",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def export_ticket_db_data(
    request: Request,
    model: TicketDbExportModel,
    query_db: Session = Depends(get_db),
):
    """
    导出表数据或 SQL 查询结果为 xlsx/csv。

    :param request: 请求对象
    :param model: 导出参数（文件、表名或 SQL、格式）
    :param query_db: 数据库会话
    :return: 文件流；参数或数据超限时返回业务错误 JSON
    """
    try:
        content, filename = await run_in_threadpool(TicketDbExportService.export, query_db, model)
        encoded_name = quote(filename)
        return Response(
            content=content,
            media_type=_EXPORT_MEDIA_TYPES.get(model.file_format, _EXPORT_MEDIA_TYPES["xlsx"]),
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{encoded_name}",
                "download-filename": encoded_name,
            },
        )
    except ValueError as exc:
        logger.warning(
            f"工单 DB 导出被拒绝，ticket_id={model.ticket_id}，file={model.file}，原因：{exc}"
        )
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:
        logger.exception(exc)
        return ResponseUtil.error(msg=f"导出失败：{exc}")