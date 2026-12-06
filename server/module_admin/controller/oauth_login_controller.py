from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from config.get_db import async_get_db
from module_admin.annotation.log_annotation import log_decorator
from module_admin.entity.vo.user_auth_vo import OAuthBindModel, OAuthLarkLoginModel, OAuthLoginModel, OAuthUnbindModel
from module_admin.service.login_service import LoginService
from module_admin.service.oauth_login_service import (
    OAuthLoginError,
    OAuthLoginService,
)
from utils.log_util import logger
from utils.response_util import ResponseUtil

# 三方登录公开接口：不挂 get_current_user 依赖（免鉴权=路由声明模式），登录页与回调页使用
oauthLoginController = APIRouter(prefix='/oauth')

# 三方登录登录态接口：个人中心-账号绑定使用（前缀避开 /profile 静态挂载）
accountOauthController = APIRouter(prefix='/account/oauth')


@oauthLoginController.get('/providers')
async def get_oauth_providers(request: Request):
    """
    获取登录页可展示的三方登录渠道（免鉴权，仅开关与展示名，不含任何凭证）
    :param request: Request对象
    :return: 渠道列表
    """
    try:
        providers = await OAuthLoginService.get_enabled_providers(request.app.state.redis)
        # providers 平铺到响应顶层（前端拦截器 resolve 整个信封，login.vue/oauthBinding.vue 按 res.providers 取用；
        # data= 会把列表放进 data 键导致前端永远取到空 → 登录页/绑定页入口不渲染）
        return ResponseUtil.success(dict_content={'providers': providers})
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@oauthLoginController.get('/authUrl')
async def get_oauth_auth_url(request: Request, provider: str, redirect: str = ''):
    """
    获取渠道授权跳转地址（免鉴权；后端生成一次性state并将站内回跳目标一并存入state）
    :param request: Request对象
    :param provider: 渠道类型（query参数）
    :param redirect: 登录成功后的站内回跳目标（如 /ticket/detail/123；服务端仅放行站内路径）
    :return: 授权地址模型
    """
    try:
        auth_url = await OAuthLoginService.build_auth_url(
            request.app.state.redis, provider.strip().lower(), redirect
        )
        # authUrl/state/redirect 平铺到响应顶层（前端按 res.authUrl 取用；data= 会嵌进 data 键取不到）
        return ResponseUtil.success(dict_content={
            'authUrl': auth_url.auth_url,
            'state': auth_url.state,
            'redirect': auth_url.redirect,
        })
    except OAuthLoginError as e:
        logger.warning(f'获取三方授权地址失败，provider={provider}，原因：{e.message}')
        return ResponseUtil.failure(msg=e.message, dict_content={'errorCode': e.code})
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@oauthLoginController.post('/login', response_model=None)
@log_decorator(title='三方扫码登录', business_type=0, log_type='login')
async def oauth_login(
    request: Request,
    login_data: OAuthLoginModel,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    三方扫码登录：校验state与授权码，绑定命中签发token；未绑定走email匹配/自动注册分支
    :param request: Request对象
    :param login_data: 渠道、授权码与状态码
    :param query_db: 异步orm对象
    :return: 正式token与站内回跳目标或按错误码返回失败信息
    """
    try:
        token, redirect = await OAuthLoginService.login_by_oauth(
            request, query_db, login_data.provider, login_data.code, login_data.state,
            from_url=login_data.from_url,
        )
        logger.info('三方扫码登录成功')
        # token/redirect 平铺到响应顶层（前端按 res.token 取用；data= 会嵌进 data 键取不到）
        return ResponseUtil.success(msg='登录成功', dict_content={'token': token, 'redirect': redirect})
    except OAuthLoginError as e:
        logger.warning(f'三方扫码登录失败，provider={login_data.provider}，code={e.code}，原因：{e.message}')
        # 错误码随响应下发：前端据此区分"邮箱已存在需登录绑定"与普通失败
        return ResponseUtil.failure(msg=e.message, dict_content={'errorCode': e.code})
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@oauthLoginController.post('/larkLogin', response_model=None)
@log_decorator(title='飞书客户端免登', business_type=0, log_type='login')
async def oauth_lark_login(
    request: Request,
    login_data: OAuthLarkLoginModel,
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    飞书客户端内免登：飞书 webview 打开平台时注入的免登码直接换身份登录（无state，跳过state校验）
    :param request: Request对象
    :param login_data: 渠道（固定feishu）与免登码
    :param query_db: 异步orm对象
    :return: 正式token或按错误码返回失败信息
    """
    try:
        token, redirect = await OAuthLoginService.login_by_oauth(
            request, query_db, login_data.provider, login_data.code, '',
            skip_state_check=True,
        )
        logger.info('飞书客户端免登成功')
        return ResponseUtil.success(msg='登录成功', dict_content={'token': token, 'redirect': redirect})
    except OAuthLoginError as e:
        logger.warning(f'飞书客户端免登失败，code={e.code}，原因：{e.message}')
        return ResponseUtil.failure(msg=e.message, dict_content={'errorCode': e.code})
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@accountOauthController.get('/bindings', dependencies=[Depends(LoginService.get_current_user)])
async def get_my_oauth_bindings(
    request: Request,
    current_user=Depends(LoginService.get_current_user),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    查询当前用户三方绑定列表与可用渠道（个人中心-账号绑定）
    :param request: Request对象
    :param current_user: 当前用户
    :param query_db: 异步orm对象
    :return: 绑定列表响应模型
    """
    try:
        result = await OAuthLoginService.get_binding_list(
            query_db, current_user.user.user_id, request.app.state.redis
        )
        # bindings/providers 平铺到响应顶层（前端 oauthBinding.vue 按 res.bindings / res.providers 取用；
        # data= 会把整体放进 data 键导致前端取到 undefined → 绑定按钮与列表恒为空）
        return ResponseUtil.success(dict_content={
            'bindings': result.bindings,
            'providers': result.providers,
        })
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@accountOauthController.post('/bind', dependencies=[Depends(LoginService.get_current_user)])
async def bind_oauth_account(
    request: Request,
    bind_data: OAuthBindModel,
    current_user=Depends(LoginService.get_current_user),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    登录态绑定三方账号（回调页携带授权码调用）
    :param request: Request对象
    :param bind_data: 渠道、授权码与状态码
    :param current_user: 当前用户
    :param query_db: 异步orm对象
    :return: 绑定结果
    """
    try:
        display_name = await OAuthLoginService.bind_oauth(
            request.app.state.redis, query_db, current_user.user.user_id, bind_data
        )
        return ResponseUtil.success(msg=f'绑定成功（{display_name}）')
    except OAuthLoginError as e:
        logger.warning(f'三方绑定失败，user_id={current_user.user.user_id}，code={e.code}，原因：{e.message}')
        return ResponseUtil.failure(msg=e.message, dict_content={'errorCode': e.code})
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@accountOauthController.post('/bindings/unbind', dependencies=[Depends(LoginService.get_current_user)])
async def unbind_oauth_account(
    request: Request,
    unbind_data: OAuthUnbindModel,
    current_user=Depends(LoginService.get_current_user),
    query_db: AsyncSession = Depends(async_get_db),
):
    """
    解除三方绑定（需校验登录密码；用 POST 承载避免 DELETE 请求体的兼容性问题）
    :param request: Request对象
    :param unbind_data: 绑定ID与登录密码
    :param current_user: 当前用户
    :param query_db: 异步orm对象
    :return: 解绑结果
    """
    try:
        await OAuthLoginService.unbind_oauth(query_db, current_user, unbind_data)
        return ResponseUtil.success(msg='解绑成功')
    except OAuthLoginError as e:
        logger.warning(f'三方解绑失败，user_id={current_user.user.user_id}，原因：{e.message}')
        return ResponseUtil.failure(msg=e.message, dict_content={'errorCode': e.code})
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
