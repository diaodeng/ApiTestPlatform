from datetime import datetime

from fastapi import APIRouter, Depends, Query
from fastapi.requests import Request
from sqlalchemy.orm import Session

from config.get_db import get_db
from module_admin.annotation.log_annotation import log_decorator
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.entity.vo.job_vo import (
    ControlRunningTaskModel,
    DeleteJobLogModel,
    DeleteJobModel,
    EditJobModel,
    JobLogPageQueryModel,
    JobModel,
    JobPageQueryModel,
)
from module_admin.service.job_log_service import JobLogService
from module_admin.service.job_service import JobService
from module_admin.service.login_service import CurrentUserModel, LoginService
from module_task.celery_job_service import CeleryJobService
from utils.common_util import bytes2file_response
from utils.log_util import logger
from utils.page_util import PageResponseModel
from utils.response_util import ResponseUtil

jobController = APIRouter(prefix="/monitor", dependencies=[Depends(LoginService.get_current_user)])


@jobController.get(
    "/job/list", response_model=PageResponseModel, dependencies=[Depends(CheckUserInterfaceAuth("monitor:job:list"))]
)
async def get_system_job_list(
    request: Request,
    job_page_query: JobPageQueryModel = Depends(JobPageQueryModel.as_query),
    query_db: Session = Depends(get_db),
):
    try:
        # 获取分页数据
        notice_page_query_result = JobService.get_job_list_services(query_db, job_page_query, is_page=True)
        logger.info("获取成功")
        return ResponseUtil.success(model_content=notice_page_query_result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@jobController.get("/job/taskKeys", dependencies=[Depends(CheckUserInterfaceAuth("monitor:job:query"))])
async def get_system_task_key_options(request: Request):
    """
    获取系统任务可选注册键列表（中文名为主、注册键辅助）。

    label 取任务 docstring 首行标题，无说明的任务回退为注册键本身。

    :param request: FastAPI 请求对象。
    :return: 任务选项列表，元素形如 {"label": 中文标题, "value": 注册键}。
    """
    try:
        task_options = JobService.list_registered_task_options()
        return ResponseUtil.success(data=task_options)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@jobController.get("/job/taskDoc", dependencies=[Depends(CheckUserInterfaceAuth("monitor:job:query"))])
async def get_system_task_doc(request: Request, task_key: str = Query(alias="taskKey")):
    """
    获取系统任务使用说明（任务函数 docstring 的 Markdown 原文）。

    :param request: FastAPI 请求对象。
    :param task_key: 任务注册键，查询串参数名为 taskKey（驼峰，与前端约定一致）。
    :return: TaskDocModel 使用说明。
    """
    try:
        task_doc = CeleryJobService.get_task_doc(task_key)
        return ResponseUtil.success(model_content=task_doc)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@jobController.get("/job/running", dependencies=[Depends(CheckUserInterfaceAuth("monitor:job:query"))])
async def get_running_system_job_list(request: Request, query_db: Session = Depends(get_db)):
    """
    获取系统任务当前运行态快照（运行中/待执行/待调度）。

    :param request: FastAPI 请求对象。
    :param query_db: 数据库会话。
    :return: 运行态任务列表。
    """
    try:
        running_tasks = JobService.list_running_jobs_services(query_db)
        return ResponseUtil.success(data=running_tasks)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@jobController.put("/job/running/cancel", dependencies=[Depends(CheckUserInterfaceAuth("monitor:job:changeStatus"))])
@log_decorator(title="定时任务管理", business_type=2)
async def cancel_running_system_job(
    request: Request,
    page_object: ControlRunningTaskModel,
    query_db: Session = Depends(get_db),
):
    """
    取消系统运行态任务（撤销尚未执行的任务）。

    :param request: FastAPI 请求对象。
    :param page_object: 任务控制请求体（celery_task_id）。
    :param query_db: 数据库会话。
    :return: 控制结果。
    """
    try:
        cancel_result = JobService.cancel_running_job_services(query_db, page_object)
        if cancel_result.is_success:
            return ResponseUtil.success(msg=cancel_result.message)
        return ResponseUtil.failure(msg=cancel_result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@jobController.put("/job/running/terminate", dependencies=[Depends(CheckUserInterfaceAuth("monitor:job:changeStatus"))])
@log_decorator(title="定时任务管理", business_type=2)
async def terminate_running_system_job(
    request: Request,
    page_object: ControlRunningTaskModel,
    query_db: Session = Depends(get_db),
):
    """
    终止系统运行态任务（尝试中断运行中任务）。

    :param request: FastAPI 请求对象。
    :param page_object: 任务控制请求体（celery_task_id）。
    :param query_db: 数据库会话。
    :return: 控制结果。
    """
    try:
        terminate_result = JobService.terminate_running_job_services(query_db, page_object)
        if terminate_result.is_success:
            return ResponseUtil.success(msg=terminate_result.message)
        return ResponseUtil.failure(msg=terminate_result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@jobController.post("/job", dependencies=[Depends(CheckUserInterfaceAuth("monitor:job:add"))])
@log_decorator(title="定时任务管理", business_type=1)
async def add_system_job(
    request: Request,
    add_job: JobModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    try:
        add_job.create_by = current_user.user.user_name
        add_job.update_by = current_user.user.user_name
        add_job_result = JobService.add_job_services(query_db, add_job)
        if add_job_result.is_success:
            logger.info(add_job_result.message)
            return ResponseUtil.success(msg=add_job_result.message)
        else:
            logger.warning(add_job_result.message)
            return ResponseUtil.failure(msg=add_job_result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@jobController.put("/job", dependencies=[Depends(CheckUserInterfaceAuth("monitor:job:edit"))])
@log_decorator(title="定时任务管理", business_type=2)
async def edit_system_job(
    request: Request,
    edit_job: EditJobModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    try:
        edit_job.update_by = current_user.user.user_name
        edit_job.update_time = datetime.now()
        edit_job_result = JobService.edit_job_services(query_db, edit_job)
        if edit_job_result.is_success:
            logger.info(edit_job_result.message)
            return ResponseUtil.success(msg=edit_job_result.message)
        else:
            logger.warning(edit_job_result.message)
            return ResponseUtil.failure(msg=edit_job_result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@jobController.put("/job/changeStatus", dependencies=[Depends(CheckUserInterfaceAuth("monitor:job:changeStatus"))])
@log_decorator(title="定时任务管理", business_type=2)
async def change_status_system_job(
    request: Request,
    edit_job: EditJobModel,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    try:
        edit_job_result = JobService.change_status(
            query_db=query_db,
            task_id=edit_job.task_id,
            enabled=bool(edit_job.enabled),
            update_by=current_user.user.user_name,
        )
        if edit_job_result.is_success:
            logger.info(edit_job_result.message)
            return ResponseUtil.success(msg=edit_job_result.message)
        else:
            logger.warning(edit_job_result.message)
            return ResponseUtil.failure(msg=edit_job_result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@jobController.put("/job/run", dependencies=[Depends(CheckUserInterfaceAuth("monitor:job:changeStatus"))])
@log_decorator(title="定时任务管理", business_type=2)
async def execute_system_job(request: Request, execute_job: JobModel, query_db: Session = Depends(get_db)):
    try:
        execute_job_result = JobService.execute_job_once_services(query_db, execute_job)
        if execute_job_result.is_success:
            logger.info(execute_job_result.message)
            return ResponseUtil.success(msg=execute_job_result.message)
        else:
            logger.warning(execute_job_result.message)
            return ResponseUtil.failure(msg=execute_job_result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@jobController.delete("/job/{job_ids}", dependencies=[Depends(CheckUserInterfaceAuth("monitor:job:remove"))])
@log_decorator(title="定时任务管理", business_type=3)
async def delete_system_job(request: Request, job_ids: str, query_db: Session = Depends(get_db)):
    try:
        delete_job = DeleteJobModel(jobIds=job_ids)
        delete_job_result = JobService.delete_job_services(query_db, delete_job)
        if delete_job_result.is_success:
            logger.info(delete_job_result.message)
            return ResponseUtil.success(msg=delete_job_result.message)
        else:
            logger.warning(delete_job_result.message)
            return ResponseUtil.failure(msg=delete_job_result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@jobController.get(
    "/job/{job_id}", response_model=JobModel, dependencies=[Depends(CheckUserInterfaceAuth("monitor:job:query"))]
)
async def query_detail_system_job(request: Request, job_id: int, query_db: Session = Depends(get_db)):
    try:
        job_detail_result = JobService.job_detail_services(query_db, job_id)
        logger.info(f"获取job_id为{job_id}的信息成功")
        return ResponseUtil.success(data=job_detail_result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@jobController.post("/job/export", dependencies=[Depends(CheckUserInterfaceAuth("monitor:job:export"))])
@log_decorator(title="定时任务管理", business_type=5)
async def export_system_job_list(
    request: Request,
    job_page_query: JobPageQueryModel = Depends(JobPageQueryModel.as_form),
    query_db: Session = Depends(get_db),
):
    try:
        # 获取全量数据
        job_query_result = JobService.get_job_list_services(query_db, job_page_query, is_page=False)
        job_export_result = await JobService.export_job_list_services(request, job_query_result)
        logger.info("导出成功")
        return ResponseUtil.streaming(data=bytes2file_response(job_export_result))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@jobController.get(
    "/jobLog/list", response_model=PageResponseModel, dependencies=[Depends(CheckUserInterfaceAuth("monitor:job:list"))]
)
async def get_system_job_log_list(
    request: Request,
    job_log_page_query: JobLogPageQueryModel = Depends(JobLogPageQueryModel.as_query),
    query_db: Session = Depends(get_db),
):
    try:
        # 获取分页数据
        job_log_page_query_result = JobLogService.get_job_log_list_services(query_db, job_log_page_query, is_page=True)
        logger.info("获取成功")
        return ResponseUtil.success(model_content=job_log_page_query_result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@jobController.delete("/jobLog/{job_log_ids}", dependencies=[Depends(CheckUserInterfaceAuth("monitor:job:remove"))])
@log_decorator(title="定时任务日志管理", business_type=3)
async def delete_system_job_log(request: Request, job_log_ids: str, query_db: Session = Depends(get_db)):
    try:
        delete_job_log = DeleteJobLogModel(jobLogIds=job_log_ids)
        delete_job_log_result = JobLogService.delete_job_log_services(query_db, delete_job_log)
        if delete_job_log_result.is_success:
            logger.info(delete_job_log_result.message)
            return ResponseUtil.success(msg=delete_job_log_result.message)
        else:
            logger.warning(delete_job_log_result.message)
            return ResponseUtil.failure(msg=delete_job_log_result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@jobController.post("/jobLog/clean", dependencies=[Depends(CheckUserInterfaceAuth("monitor:job:remove"))])
@log_decorator(title="定时任务日志管理", business_type=9)
async def clear_system_job_log(request: Request, query_db: Session = Depends(get_db)):
    try:
        clear_job_log_result = JobLogService.clear_job_log_services(query_db)
        if clear_job_log_result.is_success:
            logger.info(clear_job_log_result.message)
            return ResponseUtil.success(msg=clear_job_log_result.message)
        else:
            logger.warning(clear_job_log_result.message)
            return ResponseUtil.failure(msg=clear_job_log_result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@jobController.post("/jobLog/export", dependencies=[Depends(CheckUserInterfaceAuth("monitor:job:export"))])
@log_decorator(title="定时任务日志管理", business_type=5)
async def export_system_job_log_list(
    request: Request,
    job_log_page_query: JobLogPageQueryModel = Depends(JobLogPageQueryModel.as_form),
    query_db: Session = Depends(get_db),
):
    try:
        # 获取全量数据
        job_log_query_result = JobLogService.get_job_log_list_services(query_db, job_log_page_query, is_page=False)
        job_log_export_result = await JobLogService.export_job_log_list_services(request, job_log_query_result)
        logger.info("导出成功")
        return ResponseUtil.streaming(data=bytes2file_response(job_log_export_result))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@jobController.get("/job/worker-check", dependencies=[Depends(CheckUserInterfaceAuth("monitor:job:query"))])
async def check_system_worker():
    """检查系统任务的进程模式 Celery Worker 是否在线。"""
    try:
        result = CeleryJobService.check_process_worker_available("sys")
        return ResponseUtil.success(data=result, msg=result.get("detail", ""))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
