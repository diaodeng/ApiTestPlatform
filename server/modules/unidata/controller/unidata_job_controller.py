"""大数据导数作业控制器：只负责路由、参数模型与鉴权，业务编排下沉到 service。"""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession

from config.get_db import async_get_db
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.service.login_service import LoginService
from modules.unidata.entity.vo.unidata_job_vo import (
    UnidataBatchJobCreateModel,
    UnidataBatchJobPreviewModel,
)
from modules.unidata.service.unidata_batch_job_service import UnidataBatchJobService
from utils.response_util import ResponseUtil

batchJobController = APIRouter(
    prefix="/unidata/batch-jobs", dependencies=[Depends(LoginService.get_current_user)]
)


@batchJobController.post(
    "",
    dependencies=[Depends(CheckUserInterfaceAuth("unidata:job:run"))],
)
async def create_batch_job(
    request: Request,
    model: UnidataBatchJobCreateModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """创建导数作业：模板×变量矩阵展开为实例，本地校验通过后落库排队执行。"""
    owner = current_user.user.user_name if current_user.user else ""
    try:
        data = await UnidataBatchJobService.create_job(query_db, owner, model)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(data=data, msg="导数作业已创建")


@batchJobController.post("/preview")
async def preview_batch_job(request: Request, model: UnidataBatchJobPreviewModel):
    """实例数预览（纯计算）：表单实时提示「将执行 N 次」，超上限返回明确报错。"""
    try:
        data = UnidataBatchJobService.preview_count(model)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(data=data)


@batchJobController.get(
    "/mine",
    dependencies=[Depends(CheckUserInterfaceAuth("unidata:job:list"))],
)
async def list_my_batch_jobs(
    request: Request,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """我的导数作业列表（最近 50 条，含进度计数与下载可用性）。"""
    owner = current_user.user.user_name if current_user.user else ""
    try:
        rows = await UnidataBatchJobService.list_my_jobs(query_db, owner)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(data=[row.model_dump(by_alias=True) for row in rows])


@batchJobController.get(
    "/{job_id}/items",
    dependencies=[Depends(CheckUserInterfaceAuth("unidata:job:list"))],
)
async def list_batch_job_items(
    request: Request,
    job_id: int,
    status: str = "",
    keyword: str = "",
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """作业实例明细（仅创建人；可按状态/关键字过滤）。"""
    owner = current_user.user.user_name if current_user.user else ""
    try:
        rows = await UnidataBatchJobService.list_job_items(query_db, owner, job_id, status, keyword)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(data=[row.model_dump(by_alias=True) for row in rows])


@batchJobController.post(
    "/{job_id}/cancel",
    dependencies=[Depends(CheckUserInterfaceAuth("unidata:job:cancel"))],
)
async def cancel_batch_job(
    request: Request,
    job_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """取消作业（仅创建人；执行协程在实例边界退出，已完成实例产物保留）。"""
    owner = current_user.user.user_name if current_user.user else ""
    try:
        await UnidataBatchJobService.cancel_job(query_db, owner, job_id)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(msg="已请求取消")


@batchJobController.post(
    "/{job_id}/retry",
    dependencies=[Depends(CheckUserInterfaceAuth("unidata:job:retry"))],
)
async def retry_batch_job(
    request: Request,
    job_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """重试失败实例（SUCCESS 跳过；SFTP 同名幂等覆盖）。"""
    owner = current_user.user.user_name if current_user.user else ""
    try:
        data = await UnidataBatchJobService.retry_failed(query_db, owner, job_id)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return ResponseUtil.success(data=data, msg="已重新调度失败实例")


@batchJobController.get(
    "/{job_id}/download",
    dependencies=[Depends(CheckUserInterfaceAuth("unidata:job:download"))],
)
async def download_batch_job(
    request: Request,
    job_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """下载 local 渠道作业产物（ZIP，仅创建人；完成后保留 24 小时）。"""
    owner = current_user.user.user_name if current_user.user else ""
    try:
        file_path, filename = await UnidataBatchJobService.get_download(query_db, owner, job_id)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    return FileResponse(path=str(file_path), filename=filename, media_type="application/zip")
