from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from config.get_db import async_get_db
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.entity.vo.user_2fa_vo import TwoFaConfigModel, TwoFaResetModel, TwoFaUserPageQueryModel
from module_admin.service.login_2fa_service import Login2FAService
from utils.log_util import logger
from utils.response_util import ResponseUtil

security2faController = APIRouter(prefix='/system/2fa')


@security2faController.get('/config', dependencies=[Depends(CheckUserInterfaceAuth('system:2faConfig:query'))])
async def get_2fa_config(request: Request):
    """
    获取管理员二次认证配置（密码等敏感项回显为掩码）
    :param request: Request对象
    :return: 配置模型
    """
    try:
        config = await Login2FAService.get_2fa_config(request.app.state.redis)
        # 用 data= 包装：字段在响应的 data 键下且保持 camelCase；model_content= 会平铺到顶层，前端 res.data 读不到
        return ResponseUtil.success(data=config)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@security2faController.put('/config', dependencies=[Depends(CheckUserInterfaceAuth('system:2faConfig:edit'))])
async def save_2fa_config(request: Request, config: TwoFaConfigModel):
    """
    保存管理员二次认证配置
    :param request: Request对象
    :param config: 配置模型
    :return: 操作结果
    """
    try:
        if config.enforced and not config.global_enabled:
            return ResponseUtil.failure(msg='开启强制二次认证前需先开启全局开关')
        if config.enforced and not (config.allowed_methods or []):
            return ResponseUtil.failure(msg='强制模式下允许渠道不能为空')
        await Login2FAService.save_2fa_config(request.app.state.redis, config)
        logger.info('管理员二次认证配置已更新')
        return ResponseUtil.success(msg='保存成功')
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@security2faController.get('/users', dependencies=[Depends(CheckUserInterfaceAuth('system:2faConfig:query'))])
async def get_2fa_user_list(
        request: Request,
        query_db: AsyncSession = Depends(async_get_db),
        query_object: TwoFaUserPageQueryModel = Depends(TwoFaUserPageQueryModel.as_query),
):
    """
    分页查询用户二次认证绑定列表（联表用户信息）
    :param request: Request对象
    :param query_db: 异步orm对象
    :param query_object: 查询参数
    :return: 分页列表
    """
    try:
        page_result = await Login2FAService.get_user_2fa_page_list(query_db, query_object, is_page=True)
        return ResponseUtil.success(model_content=page_result)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@security2faController.post('/reset', dependencies=[Depends(CheckUserInterfaceAuth('system:2faConfig:edit'))])
async def reset_user_2fa(request: Request, reset_data: TwoFaResetModel):
    """
    管理员重置指定用户的二次认证绑定（用户锁死时的兜底手段）
    :param request: Request对象
    :param reset_data: 目标用户ID
    :return: 操作结果
    """
    try:
        await Login2FAService.admin_reset_user_2fa(reset_data.user_id)
        logger.info(f'管理员重置用户二次认证，user_id={reset_data.user_id}')
        return ResponseUtil.success(msg='重置成功')
    except Exception as e:
        from exceptions.exception import LoginException
        if isinstance(e, LoginException):
            return ResponseUtil.failure(msg=e.message)
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
