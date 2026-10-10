"""App 运行日志上传接口（App 端调用，登录态即可）与查看接口（Web 管理员）。

上传：POST /monitor/app-log/upload — 登录用户，服务端二次校验授权开关；
查看：GET  /monitor/app-log/users|uploads|content — 管理员权限 qtr:applog:view。
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from config.get_db import get_db
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.entity.vo.user_vo import CurrentUserModel
from module_admin.service.login_service import LoginService
from modules.monitor_log.service import app_log_upload_service
from utils.log_util import logger
from utils.response_util import ResponseUtil

appLogController = APIRouter(prefix="/monitor/app-log", dependencies=[Depends(LoginService.get_current_user)])


class AppLogUploadRequest(BaseModel):
    """App 日志上传请求体。"""

    log_text: str = Field(..., alias="logText", description="日志全文")
    reason: str = Field("", description="上传原因备注")

    model_config = {"populate_by_name": True}


@appLogController.post("/upload")
async def upload_app_log(
    request: Request,
    upload_object: AppLogUploadRequest,
    query_db: Session = Depends(get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    App 运行日志上传接口（登录态即可，无菜单权限；服务端二次校验用户授权开关）。
    :param request: 请求对象
    :param upload_object: 日志全文与备注
    :param query_db: 数据库会话
    :param current_user: 当前登录用户
    :return: 保存结果
    """
    del request
    try:
        result = await run_in_threadpool(
            app_log_upload_service.save_upload,
            query_db,
            current_user.user.user_id,
            current_user.user.user_name,
            upload_object.log_text,
            upload_object.reason,
        )
        return ResponseUtil.success(data=result)
    except app_log_upload_service.AppLogUploadRequired as e:
        return ResponseUtil.error(msg=e.message)
    except ValueError as e:
        return ResponseUtil.error(msg=str(e))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@appLogController.get(
    "/users",
    dependencies=[Depends(CheckUserInterfaceAuth("qtr:applog:view"))],
)
async def get_app_log_users(request: Request):
    """
    获取有上传日志的用户清单接口（管理员）。
    :param request: 请求对象
    :return: 用户列表，含最近上传时间与份数
    """
    try:
        users = await run_in_threadpool(app_log_upload_service.list_users_with_uploads)
        return ResponseUtil.success(data=users)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@appLogController.get(
    "/uploads",
    dependencies=[Depends(CheckUserInterfaceAuth("qtr:applog:view"))],
)
async def get_app_log_uploads(
    request: Request,
    user_id: int = Query(..., alias="userId", description="用户ID"),
):
    """
    获取指定用户的历次上传清单接口（管理员）。
    :param request: 请求对象
    :param user_id: 用户ID
    :return: 上传列表，含文件名、大小、时间、备注
    """
    try:
        uploads = await run_in_threadpool(app_log_upload_service.list_uploads, user_id)
        return ResponseUtil.success(data=uploads)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@appLogController.get(
    "/content",
    dependencies=[Depends(CheckUserInterfaceAuth("qtr:applog:view"))],
)
async def get_app_log_content(
    request: Request,
    user_id: int = Query(..., alias="userId", description="用户ID"),
    file: str = Query(..., description="文件名 YYYYMMDD_HHMMSS.log"),
    tail_chars: int = Query(200000, alias="tailChars", ge=1000, le=2000000, description="尾部字符数上限"),
):
    """
    读取指定上传日志内容接口（管理员），默认取尾部避免一次渲染超大文本。
    :param request: 请求对象
    :param user_id: 用户ID
    :param file: 文件名
    :param tail_chars: 尾部字符上限
    :return: dict(content, truncated, size)
    """
    try:
        result = await run_in_threadpool(
            app_log_upload_service.read_upload, user_id, file, tail_chars=tail_chars
        )
        return ResponseUtil.success(data=result)
    except ValueError as e:
        return ResponseUtil.error(msg=str(e))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
