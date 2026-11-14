from fastapi import APIRouter, Depends, Path, Request
from sqlalchemy.ext.asyncio import AsyncSession

from config.get_db import async_get_db
from module_admin.annotation.log_annotation import log_decorator
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.service.login_service import LoginService
from modules.jenkins.entity.vo.jenkins_vo import (
    JOB_NAME_PATTERN,
    JenkinsAuditQueryModel,
    JenkinsBuildTriggerModel,
    JenkinsConsoleQueryModel,
    JenkinsInstanceQueryModel,
    JenkinsInstanceSaveModel,
)
from modules.jenkins.service.jenkins_build_service import JenkinsBuildService
from modules.jenkins.service.jenkins_console_service import JenkinsConsoleService
from modules.jenkins.service.jenkins_instance_service import JenkinsInstanceService
from modules.jenkins.service.jenkins_job_service import JenkinsJobService
from utils.log_util import logger
from utils.response_util import ResponseUtil

# Jenkins 移动端管理接口：路由只做协议、鉴权与响应转换，业务在 service 层。
# 权限码说明（需在 系统管理-菜单管理 配置对应按钮权限后生效）：
# - jenkins:instance:list / jenkins:instance:edit / jenkins:instance:remove —— 实例管理
# - jenkins:job:list    —— Job 列表与详情（含参数定义）
# - jenkins:build:list  —— 构建状态与历史
# - jenkins:build:trigger / jenkins:build:stop —— 触发与停止构建
# - jenkins:console:list —— 控制台日志查看
jenkinsController = APIRouter(prefix="/jenkins", dependencies=[Depends(LoginService.get_current_user)])

_JOB_NAME_PARAM = Path(..., pattern=JOB_NAME_PATTERN, description="顶层 Job 名称（仅字母数字与 . _ -）")


# ===== 实例管理 =====


@jenkinsController.get(
    "/instances",
    dependencies=[Depends(CheckUserInterfaceAuth("jenkins:instance:list"))],
)
async def list_jenkins_instances(
    query: JenkinsInstanceQueryModel = Depends(JenkinsInstanceQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """查询 Jenkins 实例列表（不分页，管理端数据量小）。"""
    data = await JenkinsInstanceService.list_instances(query_db, query.instance_name, query.enabled)
    return ResponseUtil.success(data=data)


@jenkinsController.post(
    "/instances",
    dependencies=[Depends(CheckUserInterfaceAuth("jenkins:instance:edit"))],
)
@log_decorator(title="Jenkins实例管理", business_type=1)
async def save_jenkins_instance(
    request: Request,
    model: JenkinsInstanceSaveModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """新增/更新 Jenkins 实例。"""
    try:
        operator = current_user.user.user_name
        message = await JenkinsInstanceService.save_instance(query_db, model, operator)
        await query_db.commit()
        return ResponseUtil.success(msg=message)
    except ValueError as exc:
        await query_db.rollback()
        logger.warning(f"Jenkins 实例保存被拒绝: {exc}")
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:  # noqa: BLE001
        await query_db.rollback()
        logger.error(f"Jenkins 实例保存异常: {exc}")
        return ResponseUtil.error(msg="实例保存失败，请稍后重试")


@jenkinsController.delete(
    "/instances/{instance_id}",
    dependencies=[Depends(CheckUserInterfaceAuth("jenkins:instance:remove"))],
)
@log_decorator(title="Jenkins实例管理", business_type=3)
async def delete_jenkins_instance(
    request: Request,
    instance_id: int,
    query_db: AsyncSession = Depends(async_get_db),
):
    """删除 Jenkins 实例（逻辑删除，并同步清理其审计记录）。"""
    try:
        message = await JenkinsInstanceService.delete_instance(query_db, instance_id)
        await query_db.commit()
        return ResponseUtil.success(msg=message)
    except ValueError as exc:
        await query_db.rollback()
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:  # noqa: BLE001
        await query_db.rollback()
        logger.error(f"Jenkins 实例删除异常: {exc}")
        return ResponseUtil.error(msg="实例删除失败，请稍后重试")


@jenkinsController.post(
    "/instances/{instance_id}/test",
    dependencies=[Depends(CheckUserInterfaceAuth("jenkins:instance:list"))],
)
async def test_jenkins_instance(
    request: Request,
    instance_id: int,
    query_db: AsyncSession = Depends(async_get_db),
):
    """验证实例连通性与凭证可用性（GET /api/json）。"""
    result = await JenkinsInstanceService.test_connection(query_db, instance_id)
    return ResponseUtil.success(data=result)


# ===== Job 查询 =====


@jenkinsController.get(
    "/instances/{instance_id}/jobs",
    dependencies=[Depends(CheckUserInterfaceAuth("jenkins:job:list"))],
)
async def list_jenkins_jobs(
    request: Request,
    instance_id: int,
    keyword: str | None = None,
    query_db: AsyncSession = Depends(async_get_db),
):
    """查询实例下的顶层 Job 列表（支持名称过滤）。"""
    try:
        return ResponseUtil.success(data=await JenkinsJobService.list_jobs(query_db, instance_id, keyword))
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.error(f"Jenkins Job 列表查询异常: {exc}")
        return ResponseUtil.error(msg="Job 列表查询失败，请稍后重试")


@jenkinsController.get(
    "/instances/{instance_id}/jobs/{job_name}",
    dependencies=[Depends(CheckUserInterfaceAuth("jenkins:job:list"))],
)
async def get_jenkins_job_detail(
    request: Request,
    instance_id: int,
    job_name: str = _JOB_NAME_PARAM,
    query_db: AsyncSession = Depends(async_get_db),
):
    """查询 Job 详情与构建参数定义（App 动态渲染构建表单）。"""
    try:
        detail = await JenkinsJobService.get_job_detail(query_db, instance_id, job_name)
        return ResponseUtil.success(data=detail)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.error(f"Jenkins Job 详情查询异常: {exc}")
        return ResponseUtil.error(msg="Job 详情查询失败，请稍后重试")


# ===== 构建操作 =====


@jenkinsController.post(
    "/instances/{instance_id}/jobs/{job_name}/build",
    dependencies=[Depends(CheckUserInterfaceAuth("jenkins:build:trigger"))],
)
@log_decorator(title="Jenkins构建管理", business_type=2)
async def trigger_jenkins_build(
    request: Request,
    instance_id: int,
    job_name: str = _JOB_NAME_PARAM,
    model: JenkinsBuildTriggerModel = JenkinsBuildTriggerModel(),
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """触发（参数化）构建；返回队列项与（若已关联）构建号。"""
    try:
        operator = current_user.user.user_name
        data = await JenkinsBuildService.trigger_build(query_db, instance_id, job_name, model.parameters, operator)
        await query_db.commit()
        return ResponseUtil.success(data=data)
    except ValueError as exc:
        await query_db.rollback()
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:  # noqa: BLE001
        await query_db.rollback()
        logger.error(f"Jenkins 构建触发异常: {exc}")
        return ResponseUtil.error(msg="构建触发失败，请稍后重试")


@jenkinsController.get(
    "/instances/{instance_id}/jobs/{job_name}/builds",
    dependencies=[Depends(CheckUserInterfaceAuth("jenkins:build:list"))],
)
async def list_jenkins_builds(
    request: Request,
    instance_id: int,
    job_name: str = _JOB_NAME_PARAM,
    limit: int = 20,
    query_db: AsyncSession = Depends(async_get_db),
):
    """查询 Job 最近构建列表。"""
    try:
        builds = await JenkinsBuildService.list_builds(query_db, instance_id, job_name, limit)
        return ResponseUtil.success(data=builds)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.error(f"Jenkins 构建列表查询异常: {exc}")
        return ResponseUtil.error(msg="构建列表查询失败，请稍后重试")


@jenkinsController.get(
    "/instances/{instance_id}/jobs/{job_name}/builds/{build_number}",
    dependencies=[Depends(CheckUserInterfaceAuth("jenkins:build:list"))],
)
async def get_jenkins_build_status(
    request: Request,
    instance_id: int,
    job_name: str = _JOB_NAME_PARAM,
    build_number: int = Path(..., ge=1),
    query_db: AsyncSession = Depends(async_get_db),
):
    """查询单次构建状态。"""
    try:
        status = await JenkinsBuildService.get_build_status(query_db, instance_id, job_name, build_number)
        return ResponseUtil.success(data=status)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.error(f"Jenkins 构建状态查询异常: {exc}")
        return ResponseUtil.error(msg="构建状态查询失败，请稍后重试")


@jenkinsController.post(
    "/instances/{instance_id}/jobs/{job_name}/builds/{build_number}/stop",
    dependencies=[Depends(CheckUserInterfaceAuth("jenkins:build:stop"))],
)
@log_decorator(title="Jenkins构建管理", business_type=2)
async def stop_jenkins_build(
    request: Request,
    instance_id: int,
    job_name: str = _JOB_NAME_PARAM,
    build_number: int = Path(..., ge=1),
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """停止构建（落操作审计）。"""
    try:
        operator = current_user.user.user_name
        message = await JenkinsBuildService.stop_build(query_db, instance_id, job_name, build_number, operator)
        await query_db.commit()
        return ResponseUtil.success(msg=message)
    except ValueError as exc:
        await query_db.rollback()
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:  # noqa: BLE001
        await query_db.rollback()
        logger.error(f"Jenkins 构建停止异常: {exc}")
        return ResponseUtil.error(msg="构建停止失败，请稍后重试")


@jenkinsController.get(
    "/instances/{instance_id}/jobs/{job_name}/builds/{build_number}/console",
    dependencies=[Depends(CheckUserInterfaceAuth("jenkins:console:list"))],
)
async def get_jenkins_console(
    request: Request,
    instance_id: int,
    job_name: str = _JOB_NAME_PARAM,
    build_number: int = Path(..., ge=1),
    query: JenkinsConsoleQueryModel = Depends(JenkinsConsoleQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """增量获取控制台日志（progressiveText 代理，已清洗 ANSI）。"""
    try:
        console = await JenkinsConsoleService.get_console(query_db, instance_id, job_name, build_number, query.start)
        return ResponseUtil.success(data=console)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.error(f"Jenkins 日志查询异常: {exc}")
        return ResponseUtil.error(msg="日志查询失败，请稍后重试")


# ===== 操作审计 =====


@jenkinsController.get(
    "/audits",
    dependencies=[Depends(CheckUserInterfaceAuth("jenkins:build:list"))],
)
async def list_jenkins_audits(
    request: Request,
    query: JenkinsAuditQueryModel = Depends(JenkinsAuditQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """分页查询 Jenkins 操作审计（触发/停止）。"""
    audits = await JenkinsBuildService.list_audits(
        query_db, query.instance_id, query.job_name, query.page_num, query.page_size
    )
    return ResponseUtil.success(data=audits)
