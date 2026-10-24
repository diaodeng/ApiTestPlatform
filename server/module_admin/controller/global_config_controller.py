from fastapi import APIRouter, Depends, Request
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from config.get_db import async_get_db
from module_admin.annotation.log_annotation import log_decorator
from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.entity.vo.global_config_vo import GlobalConfigModel
from module_admin.service.global_config_service import GlobalConfigService
from module_admin.service.login_service import CurrentUserModel, LoginService
from utils.log_util import logger
from utils.response_util import ResponseUtil

globalConfigController = APIRouter(prefix='/system/globalConfig', dependencies=[Depends(LoginService.get_current_user)])


@globalConfigController.get('', dependencies=[Depends(CheckUserInterfaceAuth('system:globalConfig:list'))])
async def get_global_config(request: Request):
    """
    查询全局系统配置（各配置项返回当前生效值，含环境变量回退口径）。

    :param request: FastAPI 请求对象。
    :return: 全局配置分组数据。
    """
    try:
        redis: Redis = request.app.state.redis
        result = await GlobalConfigService.get_global_config_services(redis)
        logger.info('全局系统配置获取成功')
        # 注意：ResponseUtil.success(model_content=...) 会把字段平铺到响应顶层（无 data 包裹），
        # 前端统一从 res.data 读取，这里必须显式用 data 传 camelCase dict，否则页面回显为空
        return ResponseUtil.success(data=result.model_dump(by_alias=True))
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@globalConfigController.put('', dependencies=[Depends(CheckUserInterfaceAuth('system:globalConfig:edit'))])
@log_decorator(title='系统配置', business_type=2)
async def save_global_config(request: Request,
                             global_config: GlobalConfigModel,
                             query_db: AsyncSession = Depends(async_get_db),
                             current_user: CurrentUserModel = Depends(LoginService.get_current_user)):
    """
    保存全局系统配置（None 字段不修改；保存后刷新 sys_config 缓存热生效）。

    :param request: FastAPI 请求对象。
    :param global_config: 待保存配置。
    :param query_db: 异步 orm 会话。
    :param current_user: 当前登录用户（审计字段）。
    :return: 保存结果。
    """
    try:
        result = await GlobalConfigService.save_global_config_services(
            query_db, request.app.state.redis, global_config, current_user.user.user_name
        )
        if result.is_success:
            logger.info(result.message)
            return ResponseUtil.success(msg=result.message)
        logger.warning(result.message)
        return ResponseUtil.failure(msg=result.message)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
