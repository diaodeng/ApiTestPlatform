"""内网工具箱接口控制器：只做路由、参数契约、鉴权与响应转换，业务在 service 层。

权限码说明（需在 系统管理-菜单管理 配置对应按钮权限后生效，定义见 modules/intranet/perms.py）：
- intranet:site:list     —— 站点/书签查询、代登录与探测（App 工具箱使用门槛）
- intranet:site:edit     —— 个人站点/书签新增、修改、删除
- intranet:shared:edit   —— 共享站点维护（管理员维护全员可见的站点，P2）
"""

from fastapi import APIRouter, Depends, Path, Request
from sqlalchemy.ext.asyncio import AsyncSession

from config.get_db import async_get_db
from module_admin.annotation.log_annotation import log_decorator
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.service.login_service import LoginService
from modules.intranet.entity.vo.intranet_vo import IntranetBookmarkSaveModel, IntranetSiteSaveModel
from modules.intranet.perms import INTRANET_SHARED_EDIT_PERM
from modules.intranet.service.intranet_bookmark_service import (
    IntranetBookmarkError,
    IntranetBookmarkService,
)
from modules.intranet.service.intranet_login_service import IntranetLoginError, IntranetLoginService
from modules.intranet.service.intranet_site_service import IntranetSiteError, IntranetSiteService
from utils.log_util import logger
from utils.response_util import ResponseUtil

intranetController = APIRouter(prefix="/intranet", dependencies=[Depends(LoginService.get_current_user)])

# 站点/书签 ID 路径参数：统一为字符串形态（BIGINT ID 字符串化约定），由 service 转换校验
_SITE_ID_PARAM = Path(..., min_length=1, max_length=32, description="站点ID")
_BOOKMARK_ID_PARAM = Path(..., min_length=1, max_length=32, description="书签ID")


async def _current_identity(current_user=Depends(LoginService.get_current_user)) -> tuple[int, str]:
    """取当前用户 (user_id, user_name)：归属过滤与审计字段都需要。"""
    return current_user.user.user_id, current_user.user.user_name


def _has_shared_edit(current_user) -> bool:
    """判断当前用户是否有共享站点维护权限（程序化校验，scope 级动作按站点归属动态生效）。"""
    perms = set(getattr(current_user, "permissions", None) or [])
    return "*:*:*" in perms or INTRANET_SHARED_EDIT_PERM in perms


def _biz_failure(exc: Exception):
    """业务校验失败统一转 failure 响应（message 已面向用户）。"""
    return ResponseUtil.failure(msg=str(exc))


# ===== 站点 =====


@intranetController.get("/sites", dependencies=[Depends(CheckUserInterfaceAuth("intranet:site:list"))])
async def list_intranet_sites(
    request: Request,
    query_db: AsyncSession = Depends(async_get_db),
    identity: tuple[int, str] = Depends(_current_identity),
):
    """查询当前用户的内网站点列表（P1 仅个人站点）。"""
    user_id, _ = identity
    return ResponseUtil.success(data=await IntranetSiteService.list_sites(query_db, user_id))


@intranetController.post("/sites", dependencies=[Depends(CheckUserInterfaceAuth("intranet:site:edit"))])
@log_decorator(title="内网工具箱", business_type=1)
async def create_intranet_site(
    request: Request,
    model: IntranetSiteSaveModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """新增内网站点（可选凭证：账号密码齐备时联动创建凭证与绑定）。

    scope=shared（共享站点）要求 intranet:shared:edit 权限；适配器 auto 由后端自动识别。
    """
    user_id, user_name = current_user.user.user_id, current_user.user.user_name
    try:
        message = await IntranetSiteService.save_site(
            query_db, model, user_id, user_name, has_shared_edit=_has_shared_edit(current_user)
        )
        return ResponseUtil.success(msg=message)
    except (IntranetSiteError, ValueError) as exc:
        await query_db.rollback()
        logger.warning(f"内网站点保存被拒绝: user={user_name}，原因={exc}")
        return _biz_failure(exc)
    except Exception as exc:  # noqa: BLE001
        await query_db.rollback()
        logger.error(f"内网站点保存异常: {exc}")
        return ResponseUtil.error(msg="站点保存失败，请稍后重试")


@intranetController.put("/sites/{site_id}", dependencies=[Depends(CheckUserInterfaceAuth("intranet:site:edit"))])
@log_decorator(title="内网工具箱", business_type=2)
async def update_intranet_site(
    request: Request,
    model: IntranetSiteSaveModel,
    site_id: str = _SITE_ID_PARAM,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """更新内网站点（password 留空沿用原凭证；sslIgnore 置位需 confirmSslIgnore）。

    共享站点要求 intranet:shared:edit 权限（按目标站点归属动态判定）。
    """
    user_id, user_name = current_user.user.user_id, current_user.user.user_name
    model.site_id = site_id
    try:
        message = await IntranetSiteService.save_site(
            query_db, model, user_id, user_name, has_shared_edit=_has_shared_edit(current_user)
        )
        return ResponseUtil.success(msg=message)
    except (IntranetSiteError, ValueError) as exc:
        await query_db.rollback()
        logger.warning(f"内网站点更新被拒绝: user={user_name}，site_id={site_id}，原因={exc}")
        return _biz_failure(exc)
    except Exception as exc:  # noqa: BLE001
        await query_db.rollback()
        logger.error(f"内网站点更新异常: site_id={site_id}，{exc}")
        return ResponseUtil.error(msg="站点更新失败，请稍后重试")


@intranetController.delete("/sites/{site_id}", dependencies=[Depends(CheckUserInterfaceAuth("intranet:site:edit"))])
@log_decorator(title="内网工具箱", business_type=3)
async def delete_intranet_site(
    request: Request,
    site_id: str = _SITE_ID_PARAM,
    query_db: AsyncSession = Depends(async_get_db),
    current_user=Depends(LoginService.get_current_user),
):
    """删除站点（联动停用关联凭证与绑定）；共享站点要求 intranet:shared:edit 权限。"""
    user_id, user_name = current_user.user.user_id, current_user.user.user_name
    try:
        message = await IntranetSiteService.delete_site(
            query_db, site_id, user_id, user_name, has_shared_edit=_has_shared_edit(current_user)
        )
        return ResponseUtil.success(msg=message)
    except (IntranetSiteError, ValueError) as exc:
        await query_db.rollback()
        logger.warning(f"内网站点删除被拒绝: user={user_name}，site_id={site_id}，原因={exc}")
        return _biz_failure(exc)
    except Exception as exc:  # noqa: BLE001
        await query_db.rollback()
        logger.error(f"内网站点删除异常: site_id={site_id}，{exc}")
        return ResponseUtil.error(msg="站点删除失败，请稍后重试")


@intranetController.get("/sites/{site_id}/probe", dependencies=[Depends(CheckUserInterfaceAuth("intranet:site:list"))])
async def probe_intranet_site(
    request: Request,
    site_id: str = _SITE_ID_PARAM,
    query_db: AsyncSession = Depends(async_get_db),
    identity: tuple[int, str] = Depends(_current_identity),
):
    """站点可达性/证书探测（App 打开站点前预检，TLS 失败时前端弹 SSL 提示弹窗）。"""
    user_id, _ = identity
    try:
        return ResponseUtil.success(data=await IntranetSiteService.probe_site(query_db, site_id, user_id))
    except (IntranetSiteError, ValueError) as exc:
        return _biz_failure(exc)
    except Exception as exc:  # noqa: BLE001
        logger.error(f"内网站点探测异常: site_id={site_id}，{exc}")
        return ResponseUtil.error(msg="站点探测失败，请稍后重试")


@intranetController.post("/sites/{site_id}/login", dependencies=[Depends(CheckUserInterfaceAuth("intranet:site:list"))])
async def proxy_login_intranet_site(
    request: Request,
    site_id: str = _SITE_ID_PARAM,
    query_db: AsyncSession = Depends(async_get_db),
    identity: tuple[int, str] = Depends(_current_identity),
):
    """代登录：后端调站点登录接口换取票据，返回注入契约（cookie/localStorage）。

    失败不抛 500，统一以 ok=false + error_code 返回供前端映射提示。
    """
    user_id, _ = identity
    try:
        return ResponseUtil.success(data=await IntranetLoginService.proxy_login(query_db, site_id, user_id))
    except IntranetLoginError as exc:
        return _biz_failure(exc)
    except Exception as exc:  # noqa: BLE001
        logger.error(f"内网站点代登录异常: site_id={site_id}，{exc}")
        return ResponseUtil.error(msg="代登录失败，请稍后重试")


# ===== 书签 =====


@intranetController.get("/bookmarks", dependencies=[Depends(CheckUserInterfaceAuth("intranet:site:list"))])
async def list_intranet_bookmarks(
    request: Request,
    query_db: AsyncSession = Depends(async_get_db),
    identity: tuple[int, str] = Depends(_current_identity),
):
    """查询当前用户的内网书签列表。"""
    user_id, _ = identity
    return ResponseUtil.success(data=await IntranetBookmarkService.list_bookmarks(query_db, user_id))


@intranetController.post("/bookmarks", dependencies=[Depends(CheckUserInterfaceAuth("intranet:site:edit"))])
@log_decorator(title="内网工具箱", business_type=1)
async def create_intranet_bookmark(
    request: Request,
    model: IntranetBookmarkSaveModel,
    query_db: AsyncSession = Depends(async_get_db),
    identity: tuple[int, str] = Depends(_current_identity),
):
    """新增内网书签（siteId 可空=纯外链书签）。"""
    user_id, user_name = identity
    try:
        message = await IntranetBookmarkService.save_bookmark(query_db, model, user_id, user_name)
        return ResponseUtil.success(msg=message)
    except (IntranetBookmarkError, ValueError) as exc:
        await query_db.rollback()
        logger.warning(f"内网书签保存被拒绝: user={user_name}，原因={exc}")
        return _biz_failure(exc)
    except Exception as exc:  # noqa: BLE001
        await query_db.rollback()
        logger.error(f"内网书签保存异常: {exc}")
        return ResponseUtil.error(msg="书签保存失败，请稍后重试")


@intranetController.put(
    "/bookmarks/{bookmark_id}", dependencies=[Depends(CheckUserInterfaceAuth("intranet:site:edit"))]
)
@log_decorator(title="内网工具箱", business_type=2)
async def update_intranet_bookmark(
    request: Request,
    model: IntranetBookmarkSaveModel,
    bookmark_id: str = _BOOKMARK_ID_PARAM,
    query_db: AsyncSession = Depends(async_get_db),
    identity: tuple[int, str] = Depends(_current_identity),
):
    """更新内网书签。"""
    user_id, user_name = identity
    model.bookmark_id = bookmark_id
    try:
        message = await IntranetBookmarkService.save_bookmark(query_db, model, user_id, user_name)
        return ResponseUtil.success(msg=message)
    except (IntranetBookmarkError, ValueError) as exc:
        await query_db.rollback()
        logger.warning(f"内网书签更新被拒绝: user={user_name}，bookmark_id={bookmark_id}，原因={exc}")
        return _biz_failure(exc)
    except Exception as exc:  # noqa: BLE001
        await query_db.rollback()
        logger.error(f"内网书签更新异常: bookmark_id={bookmark_id}，{exc}")
        return ResponseUtil.error(msg="书签更新失败，请稍后重试")


@intranetController.delete(
    "/bookmarks/{bookmark_id}", dependencies=[Depends(CheckUserInterfaceAuth("intranet:site:edit"))]
)
@log_decorator(title="内网工具箱", business_type=3)
async def delete_intranet_bookmark(
    request: Request,
    bookmark_id: str = _BOOKMARK_ID_PARAM,
    query_db: AsyncSession = Depends(async_get_db),
    identity: tuple[int, str] = Depends(_current_identity),
):
    """删除内网书签。"""
    user_id, user_name = identity
    try:
        message = await IntranetBookmarkService.delete_bookmark(query_db, bookmark_id, user_id, user_name)
        return ResponseUtil.success(msg=message)
    except (IntranetBookmarkError, ValueError) as exc:
        await query_db.rollback()
        logger.warning(f"内网书签删除被拒绝: user={user_name}，bookmark_id={bookmark_id}，原因={exc}")
        return _biz_failure(exc)
    except Exception as exc:  # noqa: BLE001
        await query_db.rollback()
        logger.error(f"内网书签删除异常: bookmark_id={bookmark_id}，{exc}")
        return ResponseUtil.error(msg="书签删除失败，请稍后重试")
