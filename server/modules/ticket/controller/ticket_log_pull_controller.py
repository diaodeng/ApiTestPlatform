import asyncio
from urllib.parse import quote

from fastapi import APIRouter, Depends, File, Form, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse, PlainTextResponse, StreamingResponse
from sqlalchemy.exc import DataError, IntegrityError, PendingRollbackError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session
from starlette.background import BackgroundTask

from config.get_db import async_get_db, get_db
from module_admin.annotation.log_annotation import log_decorator
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_admin.service.login_service import LoginService
from modules.ticket.entity.vo.ticket_log_pull_vo import (
    TicketLogErrorsRequestModel,
    TicketLogMemoryMetricsQueryModel,
    TicketLogMemoryMetricsRequestModel,
    TicketLogPrepareRequestModel,
    TicketLogPullContentQueryModel,
    TicketLogPullCreateModel,
    TicketLogPullExternalConfigModel,
    TicketLogPullPostProcessConfigModel,
    TicketLogPullProjectVendorMapQueryModel,
    TicketLogPullProjectVendorMapUpsertModel,
    TicketLogPullQueryModel,
    TicketLogPullStorageConfigModel,
    TicketLogPullStoreConfigQueryModel,
    TicketLogPullStoreSyncConfigSaveModel,
    TicketLogPullStoreSyncPreviewModel,
    TicketLogPullVendorConfigSaveModel,
    TicketLogSearchRequestModel,
    TicketLogSearchTimeRequestModel,
)
from modules.ticket.service.log_pull.ticket_log_memory_metrics_service import (
    TicketLogMemoryMetricsService,
)
from modules.ticket.service.log_pull.ticket_log_prepare_progress_service import TicketLogPrepareProgressService
from modules.ticket.service.log_pull.ticket_log_pull_service import TicketLogPullService
from modules.ticket.service.log_pull.ticket_log_service import LogService
from modules.ticket.service.log_pull.ticket_store_sync_config_service import TicketStoreSyncConfigService
from modules.ticket.service.log_pull.ticket_store_sync_service import TicketStoreSyncService
from utils.log_util import logger
from utils.response_util import ResponseUtil

ticketLogPullController = APIRouter(prefix="/ticket", dependencies=[Depends(LoginService.get_current_user)])


@ticketLogPullController.get(
    "/log-pull/external-config",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:config"))],
)
async def get_ticket_log_pull_external_config(request: Request, query_db: AsyncSession = Depends(async_get_db)):
    """获取日志拉取外部环境配置，不包含任何凭证明文。"""
    return ResponseUtil.success(
        data=await TicketLogPullService.get_external_config_services_async(query_db)
    )


@ticketLogPullController.put(
    "/log-pull/external-config",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:config"))],
)
async def save_ticket_log_pull_external_config(
    request: Request,
    config: TicketLogPullExternalConfigModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """保存日志拉取外部环境配置（分组格式，兼容旧 environments 入参）。"""
    result = await TicketLogPullService.save_external_config_services_async(
        query_db, config.model_dump(by_alias=True), current_user
    )
    return (
        ResponseUtil.success(msg=result.message)
        if result.is_success
        else ResponseUtil.failure(msg=result.message)
    )


@ticketLogPullController.get(
    "/log-pull/vendor-config",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:config"))],
)
async def get_ticket_log_pull_vendor_config(
    request: Request,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    读取日志拉取商家清单与参数示例配置（「拉取配置」弹窗，管理口径原始数据）。
    :param request: 请求对象
    :param query_db: 异步数据库会话
    :return: vendors（商家清单）与 parameterExamples（参数示例）两个键的清洗后配置
    """
    try:
        result = await TicketLogPullService.get_vendor_config_services_async(query_db)
        return ResponseUtil.success(data=result.model_dump(by_alias=True))
    except Exception as e:
        await query_db.rollback()
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.put(
    "/log-pull/vendor-config",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:config"))],
)
@log_decorator(title="日志拉取配置", business_type=2)
async def save_ticket_log_pull_vendor_config(
    request: Request,
    config: TicketLogPullVendorConfigSaveModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    保存日志拉取商家清单与参数示例配置（按键 upsert 两个 sys_config 键，保存后即生效）。
    保存时清洗：trim、剔除空行、商家编号去重。
    :param request: 请求对象
    :param config: 商家清单与参数示例
    :param query_db: 异步数据库会话
    :param current_user: 当前登录用户（审计字段）
    :return: 清洗后回显的配置
    """
    try:
        result = await TicketLogPullService.save_vendor_config_services_async(
            query_db, config, user_name=current_user.user.user_name
        )
        return ResponseUtil.success(data=result.model_dump(by_alias=True), msg="拉取配置已保存")
    except Exception as e:
        await query_db.rollback()
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


def _report_ticket_log_prepare_download_progress(
    loop: asyncio.AbstractEventLoop,
    redis,
    ticket_id: int,
    record_id: int | None,
    downloaded: int,
    total: int | None,
    source: str,
) -> None:
    """
    在线程池下载回调中安全写入 Redis 进度，写入失败不影响日志下载。
    :param loop: 当前 FastAPI 请求所属的事件循环
    :param redis: 应用生命周期初始化的异步 Redis 客户端
    :param ticket_id: 工单ID
    :param record_id: 日志拉取记录ID
    :param downloaded: 已下载字节数
    :param total: 远程文件总字节数，未知时为 None
    :param source: 下载来源标识
    :return: 无
    """
    try:
        future = asyncio.run_coroutine_threadsafe(
            TicketLogPrepareProgressService.report_download(
                redis,
                ticket_id,
                record_id,
                downloaded,
                total,
                source,
            ),
            loop,
        )
        future.result(timeout=5)
    except Exception as exc:
        logger.warning(f"工单日志下载进度写入Redis失败，ticket_id={ticket_id}，record_id={record_id}，错误：{exc}")

@ticketLogPullController.get(
    "/log-pull/storage-config",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:config"))],
)
async def get_ticket_log_pull_storage_config(request: Request, query_db: AsyncSession = Depends(async_get_db)):
    """
    获取工单日志拉取存储配置接口。
    :param request: 请求对象
    :param query_db: 数据库会话
    :return: 日志压缩包本地/FTP 保存与轮询配置
    """
    try:
        return ResponseUtil.success(
            data=await TicketLogPullService.get_storage_config_services_async(query_db)
        )
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.get(
    "/log-pull/vendor-store-options",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def get_ticket_log_pull_vendor_store_options(
    request: Request,
    vender_no: str | None = None,
    environment: str | None = None,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    获取日志拉取页面商家/门店联动选项接口。
    :param request: 请求对象
    :param vender_no: 可选商户编号，传入后只返回该商户对应的门店列表
    :param environment: 可选环境分组 key，传入后门店只返回该环境的配置
    :param query_db: 数据库会话
    :return: 脱敏后的商家与门店选项
    """
    try:
        result = await TicketLogPullService.get_vendor_store_options_services_async(
            query_db, vender_no=vender_no, environment=environment
        )
        return ResponseUtil.success(data=result.model_dump(by_alias=True))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.get(
    "/log-pull/resolve-env-item",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def resolve_ticket_log_pull_env_item(
    request: Request,
    group_key: str | None = None,
    vender_no: str | None = None,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    根据环境分组和商家编号，解析出匹配的子环境列表。
    :param request: 请求对象
    :param group_key: 环境分组 key，如 prod/uat
    :param vender_no: 商家编号
    :param query_db: 数据库会话
    :return: 匹配到的子环境列表
    """
    try:
        result = await TicketLogPullService.resolve_env_item_services_async(
            query_db, group_key=group_key, vender_no=vender_no
        )
        return ResponseUtil.success(data=[r.model_dump(by_alias=True) for r in result])
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.put(
    "/log-pull/storage-config",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:config"))],
)
async def save_ticket_log_pull_storage_config(
    request: Request,
    config_object: TicketLogPullStorageConfigModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    保存工单日志拉取存储配置接口。
    :param request: 请求对象
    :param config_object: 本地目录、FTP 连接、轮询和压缩入库配置
    :param query_db: 数据库会话
    :param current_user: 当前登录用户，用于写入配置审计信息
    :return: 保存结果
    """
    try:
        result = await TicketLogPullService.save_storage_config_services_async(query_db, config_object, current_user)
        if result.is_success:
            return ResponseUtil.success(msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.get(
    "/log-pull/post-process-config",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:list"))],
)
async def get_ticket_log_pull_post_process_config(request: Request, query_db: AsyncSession = Depends(async_get_db)):
    """
    获取工单同步公共配置中的日志拉取后处理开关接口。
    :param request: 请求对象
    :param query_db: 数据库会话
    :return: 日志下载完成后的解压、版本提取和索引配置
    """
    try:
        result = await TicketLogPullService.get_post_process_config_services_async(query_db)
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.put(
    "/log-pull/post-process-config",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:sync:config:edit"))],
)
async def save_ticket_log_pull_post_process_config(
    request: Request,
    config_object: TicketLogPullPostProcessConfigModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    保存工单同步公共配置中的日志拉取后处理开关接口。
    :param request: 请求对象
    :param config_object: 下载完成后的解压、版本提取和索引开关
    :param query_db: 数据库会话
    :param current_user: 当前登录用户，用于写入配置审计信息
    :return: 保存结果
    """
    try:
        result = await TicketLogPullService.save_post_process_config_services_async(
            query_db, config_object, current_user
        )
        if result.is_success:
            return ResponseUtil.success(msg=result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.get(
    "/log-pulls/{record_id}/content",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def get_ticket_log_pull_content(
    request: Request,
    record_id: int,
    query: TicketLogPullContentQueryModel = Depends(TicketLogPullContentQueryModel.as_query),
    query_db: Session = Depends(get_db),
):
    """
    获取日志拉取记录文本内容接口。
    :param request: 请求对象
    :param record_id: 日志拉取记录ID
    :param query: 查看日志范围参数，支持开始/结束时间或时间点前后范围
    :param query_db: 数据库会话
    :return: 解压后的日志文本内容
    """
    try:
        result = await run_in_threadpool(TicketLogPullService.get_log_pull_content_services, query_db, record_id, query)
        return ResponseUtil.success(data=result) if result else ResponseUtil.failure(msg="日志拉取记录不存在")
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.get(
    "/log-pulls/{record_id}/content/stream",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def stream_ticket_log_pull_content(
    request: Request,
    record_id: int,
    query: TicketLogPullContentQueryModel = Depends(TicketLogPullContentQueryModel.as_query),
    query_db: Session = Depends(get_db),
):
    """
    流式获取日志拉取记录文本内容接口。
    :param request: 请求对象
    :param record_id: 日志拉取记录ID
    :param query: 查看日志范围参数，支持开始/结束时间或时间点前后范围
    :param query_db: 数据库会话
    :return: NDJSON 事件流，包含 meta/chunk/done/error
    """
    del request
    return StreamingResponse(
        TicketLogPullService.iter_log_pull_content_stream(query_db, record_id, query),
        media_type="application/x-ndjson; charset=utf-8",
    )


@ticketLogPullController.post(
    "/logs/prepare",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def prepare_ticket_logs(
    request: Request,
    prepare_object: TicketLogPrepareRequestModel,
    query_db: Session = Depends(get_db),
):
    """
    准备工单日志查看目录接口。
    :param request: 请求对象
    :param prepare_object: 工单日志准备请求
    :param query_db: 数据库会话
    :return: 日志准备结果
    """
    redis = request.app.state.redis
    try:
        await TicketLogPrepareProgressService.start(redis, prepare_object.ticket_id, prepare_object.record_id)
    except Exception as exc:
        logger.warning(
            f"工单日志准备进度初始化失败，ticket_id={prepare_object.ticket_id}，"
            f"record_id={prepare_object.record_id}，错误：{exc}"
        )
    loop = asyncio.get_running_loop()
    try:
        result = await run_in_threadpool(
            LogService.prepare,
            query_db,
            prepare_object.ticket_id,
            prepare_object.record_id,
            lambda downloaded, total, source: _report_ticket_log_prepare_download_progress(
                loop,
                redis,
                prepare_object.ticket_id,
                prepare_object.record_id,
                downloaded,
                total,
                source,
            ),
        )
        try:
            await TicketLogPrepareProgressService.complete(
                redis,
                prepare_object.ticket_id,
                prepare_object.record_id,
                result.prepared,
                result.message or "",
            )
        except Exception as exc:
            logger.warning(
                f"工单日志准备进度完成状态写入失败，ticket_id={prepare_object.ticket_id}，"
                f"record_id={prepare_object.record_id}，错误：{exc}"
            )
        return ResponseUtil.success(data=result) if result.prepared else ResponseUtil.failure(msg=result.message)
    except Exception as e:
        try:
            await TicketLogPrepareProgressService.complete(
                redis,
                prepare_object.ticket_id,
                prepare_object.record_id,
                False,
                str(e),
            )
        except Exception as progress_exc:
            logger.warning(
                f"工单日志准备失败状态写入失败，ticket_id={prepare_object.ticket_id}，"
                f"record_id={prepare_object.record_id}，错误：{progress_exc}"
            )
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.get(
    "/logs/prepare-progress",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def get_ticket_log_prepare_progress(
    request: Request,
    ticket_id: int = 0,
    record_id: int | None = None,
):
    """
    查询工单日志准备过程中的远程下载进度。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param record_id: 日志拉取记录ID
    :return: 当前准备阶段、下载标识和字节进度
    """
    try:
        progress = await TicketLogPrepareProgressService.get(request.app.state.redis, ticket_id, record_id)
    except Exception as exc:
        logger.warning(f"工单日志准备进度查询失败，ticket_id={ticket_id}，record_id={record_id}，错误：{exc}")
        progress = TicketLogPrepareProgressService._deserialize(None)
    return ResponseUtil.success(data=progress)


@ticketLogPullController.get(
    "/logs/files",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def get_ticket_log_files(request: Request, ticket_id: int = 0, record_id: int | None = None):
    """
    查询工单已准备日志文件列表接口。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :return: 日志文件列表
    """
    try:
        result = await run_in_threadpool(LogService.files, ticket_id, record_id)
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.post(
    "/logs/search",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def search_ticket_logs(
    request: Request,
    search_object: TicketLogSearchRequestModel,
    query_db: Session = Depends(get_db),
):
    """
    搜索工单日志接口。
    :param request: 请求对象
    :param search_object: 日志搜索请求
    :param query_db: 数据库会话，用于读取日志搜索资源保护配置
    :return: 搜索命中列表
    """
    try:
        result = await run_in_threadpool(
            LogService.search_keywords,
            search_object.ticket_id,
            search_object.keywords,
            search_object.search_mode,
            search_object.context_before,
            search_object.context_after,
            search_object.limit,
            search_object.with_context,
            search_object.record_id,
            search_object.file,
            query_db,
            search_object.files,
            search_object.ignore_case,
            search_object.word_regexp,
        )
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.get(
    "/logs/context",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def get_ticket_log_context(
    request: Request,
    file: str,
    line: int,
    ticket_id: int = 0,
    before: int = 20,
    after: int = 20,
    record_id: int | None = None,
):
    """
    获取日志命中上下文接口。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param file: 相对日志文件路径
    :param line: 中心行号
    :param before: 前置行数
    :param after: 后置行数
    :return: 上下文内容
    """
    try:
        result = await run_in_threadpool(LogService.context, ticket_id, file, line, before, after, record_id)
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.post(
    "/logs/search_time",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def search_ticket_logs_by_time(
    request: Request,
    search_object: TicketLogSearchTimeRequestModel,
    query_db: Session = Depends(get_db),
):
    """
    按时间关键字搜索工单日志接口。
    :param request: 请求对象
    :param search_object: 日志时间搜索请求
    :param query_db: 数据库会话，用于读取日志搜索资源保护配置
    :return: 搜索命中列表
    """
    try:
        result = await run_in_threadpool(
            LogService.search_time,
            search_object.ticket_id,
            search_object.time,
            search_object.context_before,
            search_object.context_after,
            search_object.limit,
            search_object.with_context,
            search_object.record_id,
            query_db,
        )
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.post(
    "/logs/errors",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def get_ticket_log_errors(
    request: Request,
    errors_object: TicketLogErrorsRequestModel,
    query_db: Session = Depends(get_db),
):
    """
    提取工单日志异常摘要接口。
    :param request: 请求对象
    :param errors_object: 异常摘要请求
    :param query_db: 数据库会话，用于读取日志搜索资源保护配置
    :return: 异常摘要
    """
    try:
        result = await run_in_threadpool(
            LogService.errors, errors_object.ticket_id, errors_object.limit, errors_object.record_id, query_db
        )
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.get(
    "/logs/line-content",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def get_ticket_log_line_content(
    request: Request,
    file: str,
    line: int,
    ticket_id: int = 0,
    record_id: int | None = None,
):
    """
    获取指定日志文件单行完整原始内容接口，不做截断，用于前端展开超大行的完整内容。
    返回纯文本，避免 JSON 序列化超大行内容。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param file: 相对日志文件路径
    :param line: 行号
    :param record_id: 日志拉取记录ID
    :return: 纯文本行内容
    """
    try:
        content = await run_in_threadpool(LogService.read_line_content, ticket_id, file, line, record_id)
        return PlainTextResponse(content=content, media_type="text/plain; charset=utf-8")
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.post(
    "/logs/memory-metrics",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def get_ticket_log_memory_metrics(
    request: Request,
    metrics_object: TicketLogMemoryMetricsRequestModel,
    query_db: Session = Depends(get_db),
):
    """
    提取工单日志进程资源监控数据接口。

    从已准备完成的日志文件中解析 Process cpu/mem/threads 监控数据，
    供日志查看器的内存分析图表展示。
    :param request: 请求对象
    :param metrics_object: 内存分析请求参数
    :param query_db: 数据库会话，用于读取日志搜索资源保护配置
    :return: 资源监控数据点与汇总信息
    """
    try:
        result = await run_in_threadpool(
            TicketLogMemoryMetricsService.collect_metrics, metrics_object, query_db
        )
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.get(
    "/logs/memory-metrics/stream",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def stream_ticket_log_memory_metrics(
    request: Request,
    query: TicketLogMemoryMetricsQueryModel = Depends(TicketLogMemoryMetricsQueryModel.as_query),
    query_db: Session = Depends(get_db),
):
    """
    流式提取工单日志进程资源监控数据接口。

    以 NDJSON 事件流边扫描边推送进度（start/progress/result/error），
    供日志查看器的内存分析面板实时展示解析进度与预计剩余时间。
    :param request: 请求对象
    :param query: 内存分析查询参数
    :param query_db: 数据库会话，用于读取日志搜索资源保护配置
    :return: NDJSON 事件流
    """
    del request
    metrics_object = TicketLogMemoryMetricsRequestModel(
        ticket_id=query.ticket_id,
        record_id=query.record_id,
        max_points=query.max_points,
        files=[item.strip() for item in str(query.files or "").replace("，", ",").split(",") if item.strip()],
    )
    return StreamingResponse(
        TicketLogMemoryMetricsService.iter_collect_metrics_stream(metrics_object, query_db),
        media_type="application/x-ndjson; charset=utf-8",
    )


@ticketLogPullController.get(
    "/log-pull/store-config/template",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def download_ticket_log_pull_store_config_template(request: Request):
    """
    下载门店配置导入模板接口。
    :param request: 请求对象
    :return: 门店配置导入模板 Excel 文件
    """
    try:
        filename = "门店配置导入模板.xlsx"
        return Response(
            content=TicketLogPullService.build_store_config_import_template(),
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
                "download-filename": quote(filename),
            },
        )
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.get(
    "/log-pull/store-configs",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def get_ticket_log_pull_store_configs(
    request: Request,
    query: TicketLogPullStoreConfigQueryModel = Depends(TicketLogPullStoreConfigQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    查询门店配置列表接口。
    :param request: 请求对象
    :param query: 查询条件，支持集团编号、商户编号、机构编号、SAP机构编号和关键字搜索
    :param query_db: 数据库会话
    :return: 门店配置分页列表
    """
    try:
        return ResponseUtil.success(
            data=await TicketLogPullService.get_store_config_list_services_async(query_db, query)
        )
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.post(
    "/log-pull/store-configs/import",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:config"))],
)
@log_decorator(title="门店配置导入", business_type=1)
async def import_ticket_log_pull_store_configs(
    request: Request,
    file: UploadFile = File(...),
    import_mode: str = Form(default="incremental"),
    environment: str = Form(default=""),
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    导入门店配置接口（异步）。
    :param request: 请求对象
    :param file: 门店配置 Excel 文件
    :param import_mode: 导入方式，incremental 为增量，overwrite 为覆盖
    :param environment: 环境分组 key，本次导入的门店归属该环境
    :param query_db: 数据库会话
    :param current_user: 当前登录用户
    :return: 导入汇总结果
    """
    try:
        if not file.filename.lower().endswith(".xlsx"):
            return ResponseUtil.failure(msg="仅支持 xlsx 文件")
        file_content = await file.read()
        result = await TicketLogPullService.import_store_config_services_async(
            query_db, file_content, import_mode, current_user, environment
        )
        return (
            ResponseUtil.success(data=result.result, msg=result.message)
            if result.is_success
            else ResponseUtil.failure(msg=result.message)
        )
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.post(
    "/log-pull/store-configs/sync-from-unidata",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:config"))],
)
@log_decorator(title="门店大数据同步", business_type=0)
async def sync_ticket_log_pull_store_configs_from_unidata(
    request: Request,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    手动触发门店大数据同步接口。

    复用定时任务同一链路：按 ticket.logPull.storeSync 中启用的同步链路，
    从大数据平台拉取门店维表并增量合并进本地门店配置表。

    :param request: 请求对象
    :param query_db: 数据库会话
    :param current_user: 当前登录用户
    :return: 各链路同步摘要
    """
    try:
        result = await TicketStoreSyncService.run_store_sync_services(query_db, trigger_source="manual")
        if not result.get("targets"):
            return ResponseUtil.failure(msg="未配置门店同步链路，请先在系统参数 ticket.logPull.storeSync 中维护")
        failed = [item for item in result["targets"] if not item.get("success")]
        if failed:
            failed_reason = "；".join(f"{item.get('name')}: {item.get('message')}" for item in failed)
            return ResponseUtil.failure(msg=failed_reason[:500], data=result)
        return ResponseUtil.success(data=result, msg="门店大数据同步完成")
    except (PendingRollbackError, DataError) as e:
        # 会话级/驱动级数据库错误：剥掉 sqlalchemy 包装与 SQL 堆栈，只给用户可读原因
        logger.exception(e)
        await query_db.rollback()
        return ResponseUtil.error(msg=TicketStoreSyncService._readable_error(e))
    except Exception as e:
        logger.exception(e)
        await query_db.rollback()
        return ResponseUtil.error(msg=TicketStoreSyncService._readable_error(e))


@ticketLogPullController.get(
    "/log-pull/store-sync-config",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:config"))],
)
async def get_ticket_log_pull_store_sync_config(
    request: Request,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    读取门店大数据同步配置接口（可视化配置页回显）。
    :param request: 请求对象
    :param query_db: 数据库会话
    :return: {"targets": [...]} 原始配置条目
    """
    try:
        return ResponseUtil.success(data=await TicketStoreSyncConfigService.get_config_payload(query_db))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.put(
    "/log-pull/store-sync-config",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:config"))],
)
@log_decorator(title="门店同步配置保存", business_type=2)
async def save_ticket_log_pull_store_sync_config(
    request: Request,
    config: TicketLogPullStoreSyncConfigSaveModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    保存门店大数据同步配置接口（可视化配置页提交，覆盖式保存）。
    :param request: 请求对象
    :param config: 同步链路集合
    :param query_db: 数据库会话
    :param current_user: 当前登录用户
    :return: 保存结果（条数/启用数/告警）
    """
    try:
        result = await TicketStoreSyncConfigService.save_config_payload(
            query_db,
            config.model_dump(by_alias=False),
            current_user.user.user_name,
        )
        return ResponseUtil.success(data=result, msg="门店同步配置已保存")
    except ValueError as e:
        return ResponseUtil.failure(msg=str(e))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.post(
    "/log-pull/store-sync-config/preview",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:config"))],
)
async def preview_ticket_log_pull_store_sync_config(
    request: Request,
    preview: TicketLogPullStoreSyncPreviewModel,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    门店同步配置"测试查询"接口：执行 SQL LIMIT 5 返回样本行与列名清单。
    :param request: 请求对象
    :param preview: 数据源编码 + SQL + 引擎
    :param query_db: 数据库会话
    :return: {"columns": [...], "rows": [...], "elapsedMs": N}
    """
    try:
        result = await TicketStoreSyncConfigService.preview_query(
            query_db, preview.source_code, preview.sql, preview.engine
        )
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.get(
    "/log-pull/project-vendor-maps",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def get_ticket_log_pull_project_vendor_maps(
    request: Request,
    query: TicketLogPullProjectVendorMapQueryModel = Depends(TicketLogPullProjectVendorMapQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    查询项目商家映射列表接口。
    :param request: 请求对象
    :param query: 查询条件，支持项目ID和关键字搜索
    :param query_db: 数据库会话
    :return: 项目商家映射列表
    """
    try:
        return ResponseUtil.success(
            data=await TicketLogPullService.get_project_vendor_map_list_services_async(
                query_db, query
            )
        )
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.get(
    "/log-pull/project-vendor-maps/options",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def get_ticket_log_pull_project_vendor_map_options(
    request: Request, query_db: AsyncSession = Depends(async_get_db)
):
    """
    获取全部项目商家映射选项接口。
    :param request: 请求对象
    :param query_db: 数据库会话
    :return: 项目商家映射选项列表
    """
    try:
        return ResponseUtil.success(
            data=await TicketLogPullService.get_project_vendor_map_options_services_async(query_db)
        )
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.get(
    "/log-pull/project-vendor-maps/{project_id:int}",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def get_ticket_log_pull_project_vendor_map_by_project(
    request: Request,
    project_id: int,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    根据项目ID获取项目商家映射接口。
    :param request: 请求对象
    :param project_id: 项目ID
    :param query_db: 数据库会话
    :return: 映射信息
    """
    try:
        result = await TicketLogPullService.get_project_vendor_map_by_project_services_async(query_db, project_id)
        return ResponseUtil.success(data=result) if result else ResponseUtil.failure(msg="映射不存在")
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.post(
    "/log-pull/project-vendor-maps",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:config"))],
)
@log_decorator(title="项目商家映射", business_type=1)
async def save_ticket_log_pull_project_vendor_map(
    request: Request,
    config_object: TicketLogPullProjectVendorMapUpsertModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    保存项目商家映射接口。
    :param request: 请求对象
    :param config_object: 项目ID、项目名称和商户编号
    :param query_db: 数据库会话
    :param current_user: 当前登录用户
    :return: 保存结果
    """
    try:
        result = await TicketLogPullService.save_project_vendor_map_services_async(
            query_db, config_object, current_user
        )
        return (
            ResponseUtil.success(data=result.result, msg=result.message)
            if result.is_success
            else ResponseUtil.failure(msg=result.message)
        )
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))

@ticketLogPullController.get(
    "/log-pulls/{record_id}/download",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def download_ticket_log_pull(
    request: Request,
    record_id: int,
    source: str = "auto",
    query_db: Session = Depends(get_db),
):
    """
    下载日志拉取压缩包接口。
    :param request: 请求对象
    :param record_id: 日志拉取记录ID
    :param source: 下载来源，auto/service/original
    :param query_db: 数据库会话
    :return: 压缩包文件
    """
    temp_file_path = None
    try:
        temp_file_path, should_cleanup, download_file_name = await run_in_threadpool(
            TicketLogPullService.download_log_pull_file_services,
            query_db,
            record_id,
            source,
        )
        if not temp_file_path:
            return ResponseUtil.failure(msg="日志拉取记录不存在或没有可下载的文件")
        background = BackgroundTask(temp_file_path.unlink, missing_ok=True) if should_cleanup else None
        return FileResponse(
            path=str(temp_file_path),
            filename=download_file_name or temp_file_path.name,
            background=background,
        )
    except Exception as e:
        logger.exception(e)
        if temp_file_path and getattr(temp_file_path, "exists", lambda: False)():
            try:
                temp_file_path.unlink(missing_ok=True)
            except Exception:
                pass
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.get(
    "/log-pulls-by-ticket",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def get_ticket_log_pull_list(
    request: Request,
    query: TicketLogPullQueryModel = Depends(TicketLogPullQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    获取工单日志拉取记录列表接口。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param query: 分页和状态筛选参数
    :param query_db: 数据库会话
    :return: 日志拉取记录分页列表
    """
    try:
        result = await TicketLogPullService.list_log_pull_records_services_async(query_db, query)
        if query.is_page:
            return ResponseUtil.success(model_content=result)
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.get(
    "/log-pulls",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:query"))],
)
async def get_ticket_log_pull_manage_list(
    request: Request,
    query: TicketLogPullQueryModel = Depends(TicketLogPullQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    获取日志拉取管理列表接口。
    :param request: 请求对象
    :param query: 日志拉取查询条件，支持工单、状态和关键字筛选
    :param query_db: 数据库会话
    :return: 日志拉取分页列表
    """
    try:
        result = await TicketLogPullService.list_log_pull_management_records_services_async(query_db, query)
        if query.is_page:
            return ResponseUtil.success(model_content=result)
        return ResponseUtil.success(data=result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.post(
    "/{ticket_id:int}/log-pulls",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:add"))],
)
async def create_ticket_log_pull(
    request: Request,
    ticket_id: int,
    create_object: TicketLogPullCreateModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    提交工单日志拉取申请接口。
    :param request: 请求对象
    :param ticket_id: 工单ID
    :param create_object: 日志拉取参数，包含 vendor/store/pos、命令内容和时间范围
    :param query_db: 数据库会话
    :param current_user: 当前登录用户，用于写入申请人
    :return: 创建结果
    """
    try:
        result = await TicketLogPullService.create_log_pull_services_async(
            query_db, ticket_id, create_object, current_user
        )
        return ResponseUtil.success(data=result) if result.is_success else ResponseUtil.failure(msg=result.message)
    except (DataError, IntegrityError) as e:
        logger.exception(e)
        await query_db.rollback()
        return ResponseUtil.error(msg="数据格式不正确，请检查门店编号是否为纯数字，或联系管理员处理")
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.post(
    "/log-pulls/{record_id}/retry",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:add"))],
)
async def retry_ticket_log_pull(
    request: Request,
    record_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    基于原参数重新提交日志拉取任务接口。
    :param request: 请求对象
    :param record_id: 原日志拉取记录ID
    :param query_db: 数据库会话
    :param current_user: 当前登录用户，用于写入审计信息
    :return: 重新提交结果
    """
    try:
        result = await TicketLogPullService.retry_log_pull_services_async(query_db, record_id, current_user)
        return ResponseUtil.success(data=result) if result.is_success else ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.post(
    "/log-pulls/{record_id}/stop",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:remove"))],
)
async def stop_ticket_log_pull(
    request: Request,
    record_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    停止日志拉取记录接口（协作式取消，在下次检查点生效，保留已有进度）。
    :param request: 请求对象
    :param record_id: 日志拉取记录ID
    :param query_db: 数据库会话
    :param current_user: 当前登录用户，用于写入审计信息
    :return: 停止结果
    """
    try:
        result = await TicketLogPullService.stop_log_pull_services_async(query_db, record_id, current_user)
        return ResponseUtil.success(data=result) if result.is_success else ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.post(
    "/log-pulls/{record_id}/redownload",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:add"))],
)
async def redownload_ticket_log_pull(
    request: Request,
    record_id: int,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    重新下载日志压缩包接口。
    :param request: 请求对象
    :param record_id: 日志拉取记录ID
    :param query_db: 数据库会话
    :param current_user: 当前登录用户，用于写入审计信息
    :return: 重新下载结果
    """
    try:
        result = await run_in_threadpool(
            TicketLogPullService.redownload_log_pull_services, query_db, record_id, current_user
        )
        return ResponseUtil.success(data=result) if result.is_success else ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.post(
    "/log-pulls/{record_id}/reextract",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:add"))],
)
async def reextract_ticket_log_pull(
    request: Request,
    record_id: int,
    query: TicketLogPullContentQueryModel = Depends(TicketLogPullContentQueryModel.as_query),
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    按新的时间范围重新截取日志内容接口。
    :param request: 请求对象
    :param record_id: 日志拉取记录ID
    :param query: 查看日志时使用的时间范围参数
    :param query_db: 数据库会话
    :param current_user: 当前登录用户，用于写入审计信息
    :return: 重新截取结果
    """
    try:
        result = await run_in_threadpool(
            TicketLogPullService.reextract_log_pull_services, query_db, record_id, query, current_user
        )
        return ResponseUtil.success(data=result) if result.is_success else ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@ticketLogPullController.delete(
    "/log-pulls/{record_id}",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:remove"))],
)
@log_decorator(title="日志拉取记录", business_type=3)
async def delete_ticket_log_pull(
    request: Request,
    record_id: int,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    删除日志拉取记录接口。
    :param request: 请求对象
    :param record_id: 日志拉取记录ID
    :param query_db: 数据库会话
    :param current_user: 当前登录用户，用于写入审计信息
    :return: 删除结果
    """
    try:
        result = await run_in_threadpool(
            TicketLogPullService.delete_log_pull_services,
            query_db,
            record_id,
            current_user,
        )
        return ResponseUtil.success(data=result) if result.is_success else ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
@ticketLogPullController.post(
    "/log-pulls",
    dependencies=[Depends(CheckUserInterfaceAuth("ticket:logpull:add"))],
)
async def create_ticket_log_pull_manage(
    request: Request,
    create_object: TicketLogPullCreateModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    新增日志拉取管理记录接口。
    :param request: 请求对象
    :param create_object: 日志拉取参数，关联工单可选
    :param query_db: 数据库会话
    :param current_user: 当前登录用户，用于写入申请人
    :return: 创建结果
    """
    try:
        result = await TicketLogPullService.create_log_pull_services_async(
            query_db, create_object.ticket_id, create_object, current_user
        )
        return ResponseUtil.success(data=result) if result.is_success else ResponseUtil.failure(msg=result.message)
    except (DataError, IntegrityError) as e:
        logger.exception(e)
        await query_db.rollback()
        return ResponseUtil.error(msg="数据格式不正确，请检查门店编号是否为纯数字，或联系管理员处理")
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))

