from fastapi import APIRouter, Depends, Request

from module_admin.aspect.interface_auth import CheckUserInterfaceAuth
from module_admin.entity.vo.user_auth_vo import OAuthConfigModel
from module_admin.service.oauth_config_service import OAuthConfigService
from utils.log_util import logger
from utils.response_util import ResponseUtil

oauthAdminController = APIRouter(prefix='/system/oauth')


@oauthAdminController.get('/config', dependencies=[Depends(CheckUserInterfaceAuth('system:oauthConfig:query'))])
async def get_oauth_admin_config(request: Request):
    """
    获取三方登录管理配置（appSecret回显为掩码）
    :param request: Request对象
    :return: 配置模型
    """
    try:
        config = await OAuthConfigService.get_admin_config(request.app.state.redis)
        # 用 data= 包装：字段在响应的 data 键下且保持 camelCase；model_content= 会平铺到顶层，前端 res.data 读不到
        return ResponseUtil.success(data=config)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@oauthAdminController.put('/config', dependencies=[Depends(CheckUserInterfaceAuth('system:oauthConfig:edit'))])
async def save_oauth_admin_config(request: Request, config: OAuthConfigModel):
    """
    保存三方登录管理配置（掩码 Secret 保留原值，落库并刷新缓存）
    :param request: Request对象
    :param config: 配置模型
    :return: 操作结果
    """
    try:
        await OAuthConfigService.save_admin_config(request.app.state.redis, config)
        logger.info('三方登录管理配置已更新')
        return ResponseUtil.success(msg='保存成功')
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
