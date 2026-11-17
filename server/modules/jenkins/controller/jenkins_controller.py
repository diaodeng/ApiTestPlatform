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
    JenkinsDefaultBindingSaveModel,
    JenkinsMyBindingSaveModel,
)
from modules.jenkins.service.jenkins_binding_service import JenkinsBindingService
from modules.jenkins.service.jenkins_build_service import JenkinsBuildService
from modules.jenkins.service.jenkins_console_service import JenkinsConsoleService
from modules.jenkins.service.jenkins_job_service import JenkinsJobService
from modules.jenkins.service.jenkins_my_binding_service import JenkinsMyBindingService
from utils.log_util import logger
from utils.response_util import ResponseUtil

# Jenkins 移动端/Web 管理接口：路由只做协议、鉴权与响应转换，业务在 service 层。
# 实例概念已合并进绑定：业务类型=jenkins 的启用绑定即实例（shared=共享/personal=个人），
# 因此资源路径统一为 /jenkins/bindings/...，键名统一为 bindingId。
# 权限码说明（需在 系统管理-菜单管理 配置对应按钮权限后生效）：
# - jenkins:job:list    —— 实例列表、Job 查看与个人连接管理（自助门槛）
# - jenkins:build:list  —— 构建状态、历史与操作审计
# - jenkins:build:trigger / jenkins:build:stop —— 触发与停止构建
# - jenkins:console:list —— 控制台日志查看
jenkinsController = APIRouter(prefix="/jenkins", dependencies=[Depends(LoginService.get_current_user)])

_JOB_NAME_PARAM = Path(..., pattern=JOB_NAME_PATTERN, description="顶层 Job 名称（仅字母数字与 . _ -）")


async def _current_identity(current_user=Depends(LoginService.get_current_user)) -> tuple[int, str]:
    """取当前用户 (user_id, user_name)：可见性过滤与默认项存取都需要。"""
    return current_user.user.user_id, current_user.user.user_name


# ===== 实例（绑定）查询 =====


@jenkinsController.get("/bindings", dependencies=[Depends(CheckUserInterfaceAuth("jenkins:job:list"))])
async def list_jenkins_bindings(
    request: Request,
    query_db: AsyncSession = Depends(async_get_db),
    identity: tuple[int, str] = Depends(_current_identity),
):
    """查询当前用户可见的 Jenkins 实例列表（共享 + 本人个人），标记默认项。"""
    user_id, user_name = identity
    return ResponseUtil.success(data=await JenkinsBindingService.list_bindings(query_db, user_id, user_name))


@jenkinsController.get("/default-binding", dependencies=[Depends(CheckUserInterfaceAuth("jenkins:job:list"))])
async def get_default_jenkins_binding(
    request: Request,
    query_db: AsyncSession = Depends(async_get_db),
    identity: tuple[int, str] = Depends(_current_identity),
):
    """查询当前用户的默认连接（未设置返回 null）。"""
    user_id, _ = identity
    return ResponseUtil.success(data=await JenkinsBindingService.get_default_binding_id(query_db, user_id))


@jenkinsController.get(
    "/personal-hosts-config", dependencies=[Depends(CheckUserInterfaceAuth("jenkins:instance:edit"))]
)
async def get_jenkins_personal_hosts_config(
    request: Request,
    query_db: AsyncSession = Depends(async_get_db),
):
    """读取个人自填地址白名单（管理员配置卡；参数设置中同步可见）。"""
    patterns = await JenkinsBindingService.get_personal_allowed_hosts(query_db)
    return ResponseUtil.success(data={"patterns": patterns})


@jenkinsController.put(
    "/personal-hosts-config", dependencies=[Depends(CheckUserInterfaceAuth("jenkins:instance:edit"))]
)
@log_decorator(title="Jenkins构建管理", business_type=2)
async def save_jenkins_personal_hosts_config(
    request: Request,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """保存个人自填地址白名单（body 为原生 JSON：{"patterns": "..."} 或 {"patterns": [...]}）。"""
    try:
        raw = await request.json()
        value = raw.get("patterns") if isinstance(raw, dict) else ""
        if isinstance(value, list):
            value = ",".join(str(item) for item in value)
        patterns = await JenkinsBindingService.save_personal_allowed_hosts(
            query_db, str(value or ""), current_user.user.user_name
        )
        await query_db.commit()
        return ResponseUtil.success(data={"patterns": patterns})
    except Exception as exc:  # noqa: BLE001
        await query_db.rollback()
        logger.error(f"Jenkins 白名单保存异常: {exc}")
        return ResponseUtil.error(msg="白名单保存失败，请稍后重试")


@jenkinsController.put("/default-binding", dependencies=[Depends(CheckUserInterfaceAuth("jenkins:job:list"))])
async def save_default_jenkins_binding(
    request: Request,
    model: JenkinsDefaultBindingSaveModel,
    query_db: AsyncSession = Depends(async_get_db),
    identity: tuple[int, str] = Depends(_current_identity),
):
    """设置当前用户的默认连接（共享/个人均可）。"""
    user_id, user_name = identity
    try:
        await JenkinsBindingService.save_default_binding(query_db, user_id, user_name, model.binding_id)
        await query_db.commit()
        return ResponseUtil.success(msg="默认连接已更新")
    except ValueError as exc:
        await query_db.rollback()
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:  # noqa: BLE001
        await query_db.rollback()
        logger.error(f"默认连接设置异常: {exc}")
        return ResponseUtil.error(msg="默认连接设置失败，请稍后重试")


# ===== 我的 Jenkins（用户自助，Web 设置页使用）=====


@jenkinsController.put("/my-jenkins", dependencies=[Depends(CheckUserInterfaceAuth("jenkins:job:list"))])
@log_decorator(title="Jenkins个人连接", business_type=2)
async def save_my_jenkins(
    request: Request,
    model: JenkinsMyBindingSaveModel,
    query_db: AsyncSession = Depends(async_get_db),
    identity: tuple[int, str] = Depends(_current_identity),
):
    """新增/更新本人个人 Jenkins 连接（保存时实时验证，失败整体回滚）。"""
    user_id, user_name = identity
    try:
        message = await JenkinsMyBindingService.save_binding(query_db, model, user_id, user_name)
        return ResponseUtil.success(msg=message)
    except ValueError as exc:
        await query_db.rollback()
        logger.warning(f"Jenkins 个人连接保存被拒绝: user={user_name}，原因={exc}")
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:  # noqa: BLE001
        await query_db.rollback()
        logger.error(f"Jenkins 个人连接保存异常: {exc}")
        return ResponseUtil.error(msg="保存失败，请稍后重试")


@jenkinsController.delete(
    "/my-jenkins/{binding_id}", dependencies=[Depends(CheckUserInterfaceAuth("jenkins:job:list"))]
)
@log_decorator(title="Jenkins个人连接", business_type=3)
async def delete_my_jenkins(
    request: Request,
    binding_id: int,
    query_db: AsyncSession = Depends(async_get_db),
    identity: tuple[int, str] = Depends(_current_identity),
):
    """删除本人个人 Jenkins 连接（停用本人凭证与绑定，清理默认项引用）。"""
    _, user_name = identity
    try:
        message = await JenkinsMyBindingService.delete_binding(query_db, binding_id, user_name)
        await query_db.commit()
        return ResponseUtil.success(msg=message)
    except ValueError as exc:
        await query_db.rollback()
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:  # noqa: BLE001
        await query_db.rollback()
        logger.error(f"Jenkins 个人连接删除异常: {exc}")
        return ResponseUtil.error(msg="删除失败，请稍后重试")


# ===== Job 查询 =====


@jenkinsController.get(
    "/bindings/{binding_id}/jobs", dependencies=[Depends(CheckUserInterfaceAuth("jenkins:job:list"))]
)
async def list_jenkins_jobs(
    request: Request,
    binding_id: int,
    keyword: str | None = None,
    query_db: AsyncSession = Depends(async_get_db),
    identity: tuple[int, str] = Depends(_current_identity),
):
    """查询实例下的顶层 Job 列表（支持名称过滤）。"""
    _, user_name = identity
    try:
        return ResponseUtil.success(data=await JenkinsJobService.list_jobs(query_db, binding_id, user_name, keyword))
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.error(f"Jenkins Job 列表查询异常: {exc}")
        return ResponseUtil.error(msg="Job 列表查询失败，请稍后重试")


@jenkinsController.get(
    "/bindings/{binding_id}/jobs/{job_name}", dependencies=[Depends(CheckUserInterfaceAuth("jenkins:job:list"))]
)
async def get_jenkins_job_detail(
    request: Request,
    binding_id: int,
    job_name: str = _JOB_NAME_PARAM,
    query_db: AsyncSession = Depends(async_get_db),
    identity: tuple[int, str] = Depends(_current_identity),
):
    """查询 Job 详情与构建参数定义（App 动态渲染构建表单）。"""
    _, user_name = identity
    try:
        detail = await JenkinsJobService.get_job_detail(query_db, binding_id, user_name, job_name)
        return ResponseUtil.success(data=detail)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.error(f"Jenkins Job 详情查询异常: {exc}")
        return ResponseUtil.error(msg="Job 详情查询失败，请稍后重试")


# ===== 构建操作 =====


@jenkinsController.post(
    "/bindings/{binding_id}/jobs/{job_name}/build",
    dependencies=[Depends(CheckUserInterfaceAuth("jenkins:build:trigger"))],
)
@log_decorator(title="Jenkins构建管理", business_type=2)
async def trigger_jenkins_build(
    request: Request,
    binding_id: int,
    job_name: str = _JOB_NAME_PARAM,
    model: JenkinsBuildTriggerModel = JenkinsBuildTriggerModel(),
    query_db: AsyncSession = Depends(async_get_db),
    identity: tuple[int, str] = Depends(_current_identity),
):
    """触发（参数化）构建；返回队列项与（若已关联）构建号。"""
    _, user_name = identity
    try:
        data = await JenkinsBuildService.trigger_build(
            query_db, binding_id, user_name, job_name, model.parameters, user_name
        )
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
    "/bindings/{binding_id}/jobs/{job_name}/builds",
    dependencies=[Depends(CheckUserInterfaceAuth("jenkins:build:list"))],
)
async def list_jenkins_builds(
    request: Request,
    binding_id: int,
    job_name: str = _JOB_NAME_PARAM,
    limit: int = 20,
    query_db: AsyncSession = Depends(async_get_db),
    identity: tuple[int, str] = Depends(_current_identity),
):
    """查询 Job 最近构建列表。"""
    _, user_name = identity
    try:
        builds = await JenkinsBuildService.list_builds(query_db, binding_id, user_name, job_name, limit)
        return ResponseUtil.success(data=builds)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.error(f"Jenkins 构建列表查询异常: {exc}")
        return ResponseUtil.error(msg="构建列表查询失败，请稍后重试")


@jenkinsController.get(
    "/bindings/{binding_id}/jobs/{job_name}/builds/{build_number}",
    dependencies=[Depends(CheckUserInterfaceAuth("jenkins:build:list"))],
)
async def get_jenkins_build_status(
    request: Request,
    binding_id: int,
    job_name: str = _JOB_NAME_PARAM,
    build_number: int = Path(..., ge=1),
    query_db: AsyncSession = Depends(async_get_db),
    identity: tuple[int, str] = Depends(_current_identity),
):
    """查询单次构建状态。"""
    _, user_name = identity
    try:
        status = await JenkinsBuildService.get_build_status(query_db, binding_id, user_name, job_name, build_number)
        return ResponseUtil.success(data=status)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.error(f"Jenkins 构建状态查询异常: {exc}")
        return ResponseUtil.error(msg="构建状态查询失败，请稍后重试")


@jenkinsController.post(
    "/bindings/{binding_id}/jobs/{job_name}/builds/{build_number}/stop",
    dependencies=[Depends(CheckUserInterfaceAuth("jenkins:build:stop"))],
)
@log_decorator(title="Jenkins构建管理", business_type=2)
async def stop_jenkins_build(
    request: Request,
    binding_id: int,
    job_name: str = _JOB_NAME_PARAM,
    build_number: int = Path(..., ge=1),
    query_db: AsyncSession = Depends(async_get_db),
    identity: tuple[int, str] = Depends(_current_identity),
):
    """停止构建（落操作审计）。"""
    _, user_name = identity
    try:
        message = await JenkinsBuildService.stop_build(
            query_db, binding_id, user_name, job_name, build_number, user_name
        )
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
    "/bindings/{binding_id}/jobs/{job_name}/builds/{build_number}/console",
    dependencies=[Depends(CheckUserInterfaceAuth("jenkins:console:list"))],
)
async def get_jenkins_console(
    request: Request,
    binding_id: int,
    job_name: str = _JOB_NAME_PARAM,
    build_number: int = Path(..., ge=1),
    query: JenkinsConsoleQueryModel = Depends(JenkinsConsoleQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
    identity: tuple[int, str] = Depends(_current_identity),
):
    """增量获取控制台日志（progressiveText 代理，已清洗 ANSI）。"""
    _, user_name = identity
    try:
        console = await JenkinsConsoleService.get_console(
            query_db, binding_id, user_name, job_name, build_number, query.start
        )
        return ResponseUtil.success(data=console)
    except ValueError as exc:
        return ResponseUtil.failure(msg=str(exc))
    except Exception as exc:  # noqa: BLE001
        logger.error(f"Jenkins 日志查询异常: {exc}")
        return ResponseUtil.error(msg="日志查询失败，请稍后重试")


# ===== 操作审计 =====


@jenkinsController.get("/audits", dependencies=[Depends(CheckUserInterfaceAuth("jenkins:build:list"))])
async def list_jenkins_audits(
    request: Request,
    query: JenkinsAuditQueryModel = Depends(JenkinsAuditQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """分页查询 Jenkins 操作审计（触发/停止，含绑定归属快照）。"""
    audits = await JenkinsBuildService.list_audits(
        query_db, query.binding_id, query.job_name, query.page_num, query.page_size
    )
    return ResponseUtil.success(data=audits)
