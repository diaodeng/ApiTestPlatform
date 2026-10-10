"""服务端日志查看接口：日期/文件清单、分页、末尾、增量 tail、搜索、单行上下文。

controller 只做协议、鉴权与线程池包装，业务在 server_log_service，
通用文件能力在 utils.log_file_reader。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.service.login_service import LoginService
from modules.monitor_log.perms import MONITOR_LOG_PERM
from modules.monitor_log.service import server_log_service
from utils.log_file_reader import LogFileReadError
from utils.log_util import logger
from utils.response_util import ResponseUtil

serverLogController = APIRouter(prefix="/monitor/server-log", dependencies=[Depends(LoginService.get_current_user)])


class ServerLogSearchRequest(BaseModel):
    """日志关键字搜索请求体。"""

    date: str = Field(..., description="日期 YYYY-MM-DD")
    keywords: list[str] = Field(..., min_length=1, description="关键字列表（任意匹配）")
    log_type: str = Field("", alias="logType", description="限定日志类型 app/error/mock，空为全部")
    ignore_case: bool = Field(True, alias="ignoreCase", description="是否忽略大小写")
    limit: int = Field(200, ge=1, le=500, description="命中上限")

    model_config = {"populate_by_name": True}


@serverLogController.get(
    "/dates",
    dependencies=[Depends(CheckUserInterfaceAuth(MONITOR_LOG_PERM))],
)
async def get_server_log_dates(request: Request):
    """
    获取可查看的日志日期列表接口。
    :param request: 请求对象
    :return: 日期列表，含日期、来源（day_dir/legacy）、文件数
    """
    try:
        dates = await run_in_threadpool(server_log_service.list_dates)
        return ResponseUtil.success(data=dates)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@serverLogController.get(
    "/files",
    dependencies=[Depends(CheckUserInterfaceAuth(MONITOR_LOG_PERM))],
)
async def get_server_log_files(
    request: Request,
    date: str = Query(..., alias="date", description="日期 YYYY-MM-DD"),
):
    """
    获取指定日期的日志文件清单接口。
    :param request: 请求对象
    :param date: 日期
    :return: 文件列表，含名称、类型、大小、行数、修改时间
    """
    try:
        files = await run_in_threadpool(server_log_service.list_files, date)
        return ResponseUtil.success(data=files)
    except LogFileReadError as e:
        return ResponseUtil.error(msg=e.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@serverLogController.get(
    "/page",
    dependencies=[Depends(CheckUserInterfaceAuth(MONITOR_LOG_PERM))],
)
async def get_server_log_page(
    request: Request,
    date: str = Query(..., alias="date", description="日期 YYYY-MM-DD"),
    log_type: str = Query(..., alias="logType", description="日志类型 app/error/mock"),
    page: int = Query(1, ge=1, description="页号，1 开始"),
    page_size: int = Query(500, alias="pageSize", ge=10, le=2000, description="每页行数"),
):
    """
    分页读取日志接口（第 1 页为文件开头）。
    :param request: 请求对象
    :param date: 日期
    :param log_type: 日志类型
    :param page: 页号
    :param page_size: 每页行数
    :return: 行列表与总行数、总页数
    """
    try:
        result = await run_in_threadpool(server_log_service.read_page, date, log_type, page, page_size)
        server_log_service.log_view_audit("page", f"date={date}, type={log_type}, page={page}")
        return ResponseUtil.success(data=result)
    except LogFileReadError as e:
        return ResponseUtil.error(msg=e.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@serverLogController.get(
    "/tail",
    dependencies=[Depends(CheckUserInterfaceAuth(MONITOR_LOG_PERM))],
)
async def get_server_log_tail(
    request: Request,
    date: str = Query(..., alias="date", description="日期 YYYY-MM-DD"),
    log_type: str = Query(..., alias="logType", description="日志类型 app/error/mock"),
    tail_size: int = Query(500, alias="tailSize", ge=10, le=2000, description="末尾行数"),
):
    """
    读取日志末尾若干行接口（进入页面默认视图），返回续读偏移。
    :param request: 请求对象
    :param date: 日期
    :param log_type: 日志类型
    :param tail_size: 末尾行数
    :return: 行列表、总行数与续读字节偏移
    """
    try:
        result = await run_in_threadpool(server_log_service.read_tail, date, log_type, tail_size)
        server_log_service.log_view_audit("tail", f"date={date}, type={log_type}")
        return ResponseUtil.success(data=result)
    except LogFileReadError as e:
        return ResponseUtil.error(msg=e.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@serverLogController.get(
    "/increment",
    dependencies=[Depends(CheckUserInterfaceAuth(MONITOR_LOG_PERM))],
)
async def get_server_log_increment(
    request: Request,
    date: str = Query(..., alias="date", description="日期 YYYY-MM-DD"),
    log_type: str = Query(..., alias="logType", description="日志类型 app/error/mock"),
    offset: int = Query(..., ge=0, description="上次读取结束的字节偏移"),
):
    """
    实时增量读取接口：前端定时轮询，从上次偏移取新增完整行。
    :param request: 请求对象
    :param date: 日期
    :param log_type: 日志类型
    :param offset: 字节偏移
    :return: dict(text, offset, fileSize)
    """
    try:
        result = await run_in_threadpool(server_log_service.read_increment, date, log_type, offset)
        return ResponseUtil.success(data=result)
    except LogFileReadError as e:
        # 偏移失效（文件轮转）等业务错误码放 data.code，前端据此重置到文件开头重读
        return ResponseUtil.error(msg=e.message, dict_content={"code": e.code} if e.code != "OFFSET_INVALID" else None)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@serverLogController.post(
    "/search",
    dependencies=[Depends(CheckUserInterfaceAuth(MONITOR_LOG_PERM))],
)
async def search_server_logs(request: Request, search_object: ServerLogSearchRequest):
    """
    日志关键字搜索接口（rg 加速）。
    :param request: 请求对象
    :param search_object: 搜索请求体
    :return: 命中列表
    """
    try:
        result = await run_in_threadpool(
            server_log_service.search,
            search_object.date,
            search_object.keywords,
            log_type=search_object.log_type,
            ignore_case=search_object.ignore_case,
            limit=search_object.limit,
        )
        server_log_service.log_view_audit(
            "search",
            f"date={search_object.date}, type={search_object.log_type or 'all'}, keywords={search_object.keywords}",
        )
        return ResponseUtil.success(data=result)
    except LogFileReadError as e:
        return ResponseUtil.error(msg=e.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@serverLogController.get(
    "/line",
    dependencies=[Depends(CheckUserInterfaceAuth(MONITOR_LOG_PERM))],
)
async def get_server_log_line(
    request: Request,
    date: str = Query(..., alias="date", description="日期 YYYY-MM-DD"),
    log_type: str = Query(..., alias="logType", description="日志类型 app/error/mock"),
    line_no: int = Query(..., alias="lineNo", ge=1, description="行号"),
    context: int = Query(0, ge=0, le=50, description="前后上下文行数"),
):
    """
    读取单行及上下文接口（搜索跳转、超大行展开）。
    :param request: 请求对象
    :param date: 日期
    :param log_type: 日志类型
    :param line_no: 行号
    :param context: 上下文行数
    :return: 行列表
    """
    try:
        result = await run_in_threadpool(server_log_service.read_line, date, log_type, line_no, context)
        return ResponseUtil.success(data=result)
    except LogFileReadError as e:
        return ResponseUtil.error(msg=e.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@serverLogController.get(
    "/offset-by-line",
    dependencies=[Depends(CheckUserInterfaceAuth(MONITOR_LOG_PERM))],
)
async def get_server_log_offset_by_line(
    request: Request,
    date: str = Query(..., alias="date", description="日期 YYYY-MM-DD"),
    log_type: str = Query(..., alias="logType", description="日志类型 app/error/mock"),
    line_no: int = Query(..., alias="lineNo", ge=1, description="行号"),
):
    """
    获取指定行号字节偏移接口（从分页视图无缝切换实时 tail）。
    :param request: 请求对象
    :param date: 日期
    :param log_type: 日志类型
    :param line_no: 行号
    :return: dict(offset)
    """
    try:
        offset = await run_in_threadpool(server_log_service.get_tail_offset_by_line, date, log_type, line_no)
        return ResponseUtil.success(data={"offset": offset})
    except LogFileReadError as e:
        return ResponseUtil.error(msg=e.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
