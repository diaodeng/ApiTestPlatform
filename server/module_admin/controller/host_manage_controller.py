"""
Host 管理控制器：只负责路由、参数模型、鉴权与响应转换，业务全部下沉到 service。
"""

from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from config.get_db import async_get_db
from module_admin.annotation.log_annotation import log_decorator
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.entity.vo.host_manage_vo import (
    HostApplyModel,
    HostEntryAddModel,
    HostEntryDeleteModel,
    HostEntryEditModel,
    HostFileLineDeleteModel,
    HostListQueryModel,
)
from module_admin.service.host_manage_service import HostManageService
from module_admin.service.login_service import CurrentUserModel, LoginService
from utils.log_util import logger
from utils.response_util import ResponseUtil

# 面向浏览器的主控制器：跟随系统管理的登录态与按钮权限
hostManageController = APIRouter(prefix='/system/hosts', dependencies=[Depends(LoginService.get_current_user)])

# Agent 上线拉取恢复用的引导端点：与现有 /qtr/agent/bootstrap/* 一致，不做用户登录鉴权，
# 仅暴露该 Agent 自己的启用条目（内网工具链约定，风险见用户说明文档）
hostAgentBootstrapController = APIRouter(prefix='/system/hosts/bootstrap')


@hostManageController.get('/list', dependencies=[Depends(CheckUserInterfaceAuth('system:host:list'))])
async def get_host_list(
    request: Request,
    host_list_query: HostListQueryModel = Depends(HostListQueryModel.as_query),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    查询某目标（服务端本机 / 指定 Agent）的 Host 配置列表与实时一致性状态。
    """
    try:
        result = await HostManageService.get_host_list_services(query_db, host_list_query)
        return ResponseUtil.success(data=result)
    except ValueError as e:
        logger.warning(f'Host 列表查询参数错误: {e}')
        return ResponseUtil.failure(msg=str(e))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@hostManageController.get('/targets', dependencies=[Depends(CheckUserInterfaceAuth('system:host:list'))])
async def get_host_targets(request: Request, query_db: AsyncSession = Depends(async_get_db)):
    """
    目标选择器数据：服务端本机 + 在线 Agent + 已有配置的 Agent。
    """
    try:
        targets = await HostManageService.get_target_list_services(query_db)
        return ResponseUtil.success(data=targets)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@hostManageController.post('', dependencies=[Depends(CheckUserInterfaceAuth('system:host:add'))])
@log_decorator(title='Host管理', business_type=1)
async def add_host_entry(
    request: Request,
    add_host: HostEntryAddModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    新增 Host 条目：先落库，再对目标执行一次增量应用。
    """
    try:
        result = await HostManageService.add_host_entry_services(
            query_db, add_host, current_user.user.user_name
        )
        return ResponseUtil.success(data=result, msg='保存成功')
    except ValueError as e:
        logger.warning(f'Host 新增校验失败: {e}')
        return ResponseUtil.failure(msg=str(e))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@hostManageController.put('', dependencies=[Depends(CheckUserInterfaceAuth('system:host:edit'))])
@log_decorator(title='Host管理', business_type=2)
async def edit_host_entry(
    request: Request,
    edit_host: HostEntryEditModel,
    query_db: AsyncSession = Depends(async_get_db),
    current_user: CurrentUserModel = Depends(LoginService.get_current_user),
):
    """
    编辑 Host 条目：仅允许修改备注与启停状态。
    """
    try:
        result = await HostManageService.edit_host_entry_services(
            query_db, edit_host, current_user.user.user_name
        )
        return ResponseUtil.success(data=result, msg='保存成功')
    except ValueError as e:
        logger.warning(f'Host 编辑校验失败: {e}')
        return ResponseUtil.failure(msg=str(e))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@hostManageController.delete('', dependencies=[Depends(CheckUserInterfaceAuth('system:host:remove'))])
@log_decorator(title='Host管理', business_type=3)
async def delete_host_entry(
    request: Request,
    delete_host: HostEntryDeleteModel,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    删除 Host 条目：删库 + 清理托管行；同名手动行返回 needConfirm 等待二次确认。
    """
    try:
        result = await HostManageService.delete_host_entry_services(query_db, delete_host)
        return ResponseUtil.success(data=result, msg='删除成功')
    except ValueError as e:
        logger.warning(f'Host 删除校验失败: {e}')
        return ResponseUtil.failure(msg=str(e))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@hostManageController.post('/apply', dependencies=[Depends(CheckUserInterfaceAuth('system:host:apply'))])
@log_decorator(title='Host管理', business_type=2)
async def apply_host_entries(
    request: Request,
    apply_model: HostApplyModel,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    重新应用（增量恢复）：把数据库中该目标的条目合并到 hosts 文件。
    """
    try:
        result = await HostManageService.apply_host_entries_services(query_db, apply_model)
        if result.get('applied'):
            return ResponseUtil.success(data=result, msg='应用完成')
        return ResponseUtil.failure(msg=result.get('message', '应用失败'))
    except ValueError as e:
        logger.warning(f'Host 应用校验失败: {e}')
        return ResponseUtil.failure(msg=str(e))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@hostManageController.post(
    '/file-line/delete', dependencies=[Depends(CheckUserInterfaceAuth('system:host:remove'))]
)
@log_decorator(title='Host管理', business_type=3)
async def delete_host_file_line(
    request: Request,
    line_model: HostFileLineDeleteModel,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    直接删除 hosts 文件中的某一行（页面确认后的显式动作，用于清理未纳管行/手动行）。
    """
    try:
        result = await HostManageService.delete_file_line_services(query_db, line_model)
        return ResponseUtil.success(data=result, msg='操作成功' if result.get('removed') else '未找到匹配行')
    except ValueError as e:
        logger.warning(f'Host 文件行删除校验失败: {e}')
        return ResponseUtil.failure(msg=str(e))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@hostAgentBootstrapController.get('/agent-entries')
async def get_agent_bootstrap_entries(request: Request, query_db: AsyncSession = Depends(async_get_db)):
    """
    Agent 上线拉取恢复：返回该 Agent 编码下的启用条目（无用户登录态，镜像现有 bootstrap 约定）。
    """
    agent_code = request.query_params.get('agentCode', '')
    try:
        payload = await HostManageService.get_agent_bootstrap_entries_services(query_db, agent_code)
        return ResponseUtil.success(data=payload)
    except ValueError as e:
        logger.warning(f'Agent hosts 引导参数错误: {e}')
        return ResponseUtil.failure(msg=str(e))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
