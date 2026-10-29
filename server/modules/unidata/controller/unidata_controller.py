"""大数据查询控制器：只负责路由、参数模型与鉴权，业务编排下沉到 service。"""
from urllib.parse import quote

from fastapi import APIRouter, Depends, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from config.get_db import async_get_db
from module_admin.service.login_service import LoginService
from modules.unidata.entity.vo.unidata_vo import (
    UnidataBatchExportCreateModel,
    UnidataColumnQueryModel,
    UnidataExportRequestModel,
    UnidataQueryRequestModel,
    UnidataSqlSnippetQueryModel,
    UnidataSqlSnippetSaveModel,
    UnidataTableQueryModel,
)
from modules.unidata.service.unidata_batch_export_service import UnidataBatchExportService
from modules.unidata.service.unidata_engine_service import UnidataEngineService
from modules.unidata.service.unidata_export_service import UnidataExportService
from modules.unidata.service.unidata_grid_agent_service import UnidataGridAgentService
from modules.unidata.service.unidata_query_service import UnidataQueryService
from modules.unidata.service.unidata_snippet_service import UnidataSnippetService
from utils.log_util import logger
from utils.response_util import ResponseUtil

# 各导出格式的响应 Content-Type
_EXPORT_MEDIA_TYPES = {
    "xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    "csv": "text/csv",
}

unidataController = APIRouter(prefix="/unidata", dependencies=[Depends(LoginService.get_current_user)])


@unidataController.get("/sources")
async def list_sources(request: Request, query_db: AsyncSession = Depends(async_get_db)):
    """获取启用的大数据查询数据源下拉选项。"""
    try:
        data = await UnidataQueryService.list_source_options(query_db)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(data=data)


@unidataController.get("/sources/{source_code}/databases")
async def list_databases(
    request: Request,
    source_code: str,
    agent_code: str = "",
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """获取当前账号有权限的数据库清单（权限驱动，附分层信息）。

    agent_code：手动指定的执行节点编码（仅开启代理的数据源生效，留空自动选择）。
    """
    owner = current_user.user.user_name if current_user.user else ""
    try:
        data = await UnidataQueryService.list_databases(query_db, source_code, owner, agent_code)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(data=[item.model_dump(by_alias=True) for item in data])


@unidataController.get("/sources/{source_code}/engines")
async def list_engines(
    request: Request,
    source_code: str,
    refresh: bool = False,
    agent_code: str = "",
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """动态探测数据源可用的查询引擎（带缓存，refresh=true 强制重新探测）。"""
    owner = current_user.user.user_name if current_user.user else ""
    try:
        data = await UnidataEngineService.list_engine_statuses(query_db, source_code, refresh, owner, agent_code)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(data=[item.model_dump(by_alias=True) for item in data])


@unidataController.get("/sources/{source_code}/tables")
async def list_tables(
    request: Request,
    source_code: str,
    query: UnidataTableQueryModel = Depends(UnidataTableQueryModel.as_query),
    agent_code: str = "",
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """获取指定库下的表清单（支持表名/中文名过滤与分页）。"""
    owner = current_user.user.user_name if current_user.user else ""
    try:
        data = await UnidataQueryService.list_tables(
            query_db,
            source_code,
            query.db_name,
            query.keyword,
            query.page_no,
            query.page_size,
            owner,
            agent_code,
        )
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    rows = [row.model_dump(by_alias=True) for row in data["rows"]]
    return ResponseUtil.success(data={"total": data["total"], "rows": rows})


@unidataController.get("/sources/{source_code}/table-columns")
async def list_table_columns(
    request: Request,
    source_code: str,
    query: UnidataColumnQueryModel = Depends(UnidataColumnQueryModel.as_query),
    agent_code: str = "",
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """获取表的字段清单（字段名/类型/备注），供左侧树展开表节点使用。"""
    owner = current_user.user.user_name if current_user.user else ""
    try:
        data = await UnidataQueryService.list_columns(
            query_db, source_code, query.table_full_name, owner, agent_code
        )
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(data=[item.model_dump(by_alias=True) for item in data])


@unidataController.post("/sources/{source_code}/query")
async def execute_query(
    request: Request,
    source_code: str,
    model: UnidataQueryRequestModel,
    agent_code: str = "",
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """执行只读 SQL 查询，返回列结构与数据行。"""
    owner = current_user.user.user_name if current_user.user else ""
    try:
        result = await UnidataQueryService.execute_query(query_db, source_code, model, owner, agent_code)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(data=result.model_dump(by_alias=True))


@unidataController.get("/grid/nodes")
async def list_grid_nodes(request: Request):
    """执行节点清单与诊断信息（节点/在线数/未支持数），供查询页下拉与无节点提示使用。

    先对「在线但未登记能力」的客户端做惰性探测：部分支持代执行的客户端构建未主动上报
    grid_register，此处在用户打开页面时补确认，避免出现「在线却无可用节点」。
    """
    added = await UnidataGridAgentService.sync_capabilities()
    if added:
        logger.info(f"打开执行节点下拉时探测到 {added} 台客户端支持代执行，已自动登记")
    return ResponseUtil.success(data=UnidataGridAgentService.list_online_nodes())


@unidataController.get("/grid/online-count")
async def get_grid_online_count(request: Request):
    """查询当前在线的生产查询执行节点数（client_new Agent WebSocket 注册表）。"""
    return ResponseUtil.success(data={"online": len(UnidataGridAgentService.list_online_agent_codes())})


@unidataController.post("/export")
async def export_query_result(request: Request, model: UnidataExportRequestModel):
    """导出查询结果为 Excel/CSV 文件。

    导出的是页面当前已加载的数据（请求直接携带列与行），不重复执行 SQL；
    文件字节构建是 CPU 密集的同步逻辑，用 run_in_threadpool 包装避免阻塞事件循环。
    """
    try:
        filename, payload = await run_in_threadpool(UnidataExportService.export_result, model)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    media_type = _EXPORT_MEDIA_TYPES.get(model.format, "application/octet-stream")
    return Response(
        content=payload,
        media_type=media_type,
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
            "download-filename": quote(filename),
        },
    )


@unidataController.get("/sql-snippets")
async def list_sql_snippets(
    request: Request,
    query: UnidataSqlSnippetQueryModel = Depends(UnidataSqlSnippetQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """列出常用 SQL：默认仅当前用户，scope=all 查看全部用户（编辑/删除仍限创建人）。"""
    owner = current_user.user.user_name if current_user.user else ""
    try:
        data = await UnidataSnippetService.list_snippets(query_db, owner, query.scope)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(data=[item.model_dump(by_alias=True) for item in data])


@unidataController.post("/sql-snippets")
async def create_sql_snippet(
    request: Request,
    model: UnidataSqlSnippetSaveModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """保存常用 SQL（归属当前登录用户）。"""
    owner = current_user.user.user_name if current_user.user else ""
    try:
        snippet_id = await UnidataSnippetService.create_snippet(query_db, owner, model)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(data={"snippetId": snippet_id}, msg="保存成功")


@unidataController.put("/sql-snippets/{snippet_id}")
async def update_sql_snippet(
    request: Request,
    snippet_id: int,
    model: UnidataSqlSnippetSaveModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """编辑常用 SQL（仅创建人可改）。"""
    owner = current_user.user.user_name if current_user.user else ""
    try:
        await UnidataSnippetService.update_snippet(query_db, owner, snippet_id, model)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(msg="更新成功")


@unidataController.delete("/sql-snippets/{snippet_id}")
async def remove_sql_snippet(
    request: Request,
    snippet_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """删除常用 SQL（软删，仅创建人可删）。"""
    owner = current_user.user.user_name if current_user.user else ""
    try:
        await UnidataSnippetService.remove_snippet(query_db, owner, snippet_id)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(msg="删除成功")


@unidataController.post("/export-tasks")
async def create_batch_export_task(
    request: Request,
    model: UnidataBatchExportCreateModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """创建大批量导出任务：本地预校验通过后落库排队，由执行协程异步分批导出。"""
    owner = current_user.user.user_name if current_user.user else ""
    try:
        data = await UnidataBatchExportService.create_task(query_db, owner, model)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(data=data, msg="导出任务已创建")


@unidataController.get("/export-tasks/mine")
async def list_my_export_tasks(
    request: Request,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """我的批量导出任务列表（最近 50 条，含进度），供任务列表与进度轮询。"""
    owner = current_user.user.user_name if current_user.user else ""
    try:
        data = await UnidataBatchExportService.list_my_tasks(query_db, owner)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(data=[item.model_dump(by_alias=True) for item in data])


@unidataController.post("/export-tasks/{task_id}/cancel")
async def cancel_batch_export_task(
    request: Request,
    task_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """取消批量导出任务（仅创建人；进行中任务在批次边界退出）。"""
    owner = current_user.user.user_name if current_user.user else ""
    try:
        await UnidataBatchExportService.cancel_task(query_db, owner, task_id)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(msg="已取消")


@unidataController.get("/export-tasks/{task_id}/download")
async def download_batch_export_task(
    request: Request,
    task_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """下载批量导出产物（ZIP，仅创建人；完成后保留 24 小时）。"""
    owner = current_user.user.user_name if current_user.user else ""
    try:
        file_path, filename = await UnidataBatchExportService.get_download(query_db, owner, task_id)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return FileResponse(
        path=file_path,
        media_type="application/zip",
        headers={
            "Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}",
            "download-filename": quote(filename),
        },
    )
