from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from config.env import RedisInitKeyConfig
from config.get_db import async_get_db
from module_admin.entity.vo.user_2fa_vo import (
    TWO_FA_METHOD_EMAIL,
    TWO_FA_METHOD_TOTP,
    TwoFaLoginChallengeModel,
    TwoFaVerifyLoginModel,
)
from module_admin.service.global_config_service import GlobalConfigService
from module_admin.service.login_2fa_service import Login2FAService
from module_admin.service.login_service import LoginService
from utils.log_util import logger
from utils.response_util import ResponseUtil

verify2faController = APIRouter(prefix='/verify/2fa')

# 登录二次验证在中间态下允许的方法集合（前端预检挑战信息用）
CHALLENGE_ACTIONS = {'challenge'}


@verify2faController.post('', response_model=None)
async def verify_2fa_login(
        request: Request,
        verify_data: TwoFaVerifyLoginModel,
        query_db: AsyncSession = Depends(async_get_db),
):
    """
    登录二次验证：校验中间态token下的渠道验证码，通过后签发正式token
    :param request: Request对象
    :param verify_data: 渠道与验证码
    :param query_db: 异步orm对象
    :return: 正式token或错误提示
    """
    # 解析中间态token（不走get_current_user：该依赖会拒绝pending token）
    token = LoginService.extract_bearer_token(request)
    pending = LoginService.parse_pending_2fa_token(token)
    if not pending:
        return ResponseUtil.failure(msg='登录会话不存在或已过期，请重新登录')
    user_id = pending['user_id']
    session_id = pending['session_id']
    redis = request.app.state.redis
    try:
        await Login2FAService.check_verify_lock(redis, user_id)
        user_2fa = await Login2FAService.get_bound_2fa(query_db, user_id)
        method = verify_data.method.strip().lower()
        verified = False
        if verify_data.recovery or verify_data.code.strip().upper().startswith('R-') or (
                not user_2fa or user_2fa.method != method
        ):
            # 恢复码路径：显式 recovery 标志、R- 前缀或渠道不匹配时按恢复码处理
            verified = await Login2FAService.verify_recovery_code(query_db, user_id, verify_data.code)
            if not verified:
                await Login2FAService.record_verify_error(redis, user_id)
                return ResponseUtil.failure(msg='恢复码不正确或已使用')
        elif method == TWO_FA_METHOD_TOTP and user_2fa.method == TWO_FA_METHOD_TOTP:
            from common.security.crypto_util import CryptoUtil
            secret = CryptoUtil.decrypt_text(user_2fa.secret_enc)
            verified = Login2FAService.verify_totp_code(secret, verify_data.code)
        elif method == TWO_FA_METHOD_EMAIL and user_2fa.method == TWO_FA_METHOD_EMAIL:
            verified = await Login2FAService.verify_email_code(redis, 'login', user_id, verify_data.code)
        if not verified:
            await Login2FAService.record_verify_error(redis, user_id)
            return ResponseUtil.failure(msg='验证码不正确')
        await Login2FAService.clear_verify_error(redis, user_id)
        # 中间态token替换为正式token：按「允许账号同时登录」开关写入对应 Redis 键，
        # 与登录接口的写入逻辑保持一致（关闭时键为 access_token:{user_id}）；
        # 开关读全局系统配置（sys_config 缓存优先，未配置回退 env）
        access_token = LoginService.issue_formal_token_after_2fa(user_id=user_id, session_id=session_id)
        if await GlobalConfigService.is_same_time_login_enabled(redis):
            await redis.set(
                f"{RedisInitKeyConfig.ACCESS_TOKEN.get('key')}:{session_id}",
                access_token,
                ex=LoginService.formal_token_ttl(),
            )
        else:
            await redis.set(
                f"{RedisInitKeyConfig.ACCESS_TOKEN.get('key')}:{user_id}",
                access_token,
                ex=LoginService.formal_token_ttl(),
            )
        logger.info(f'二次认证通过，user_id={user_id}')
        return ResponseUtil.success(msg='验证成功', dict_content={'token': access_token})
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@verify2faController.get('/challenge', response_model=None)
async def get_2fa_challenge(
        request: Request,
        query_db: AsyncSession = Depends(async_get_db),
):
    """
    获取登录二次验证挑战信息：用户绑定渠道、脱敏目标与允许渠道
    :param request: Request对象
    :param query_db: 异步orm对象
    :return: 挑战信息模型
    """
    token = LoginService.extract_bearer_token(request)
    pending = LoginService.parse_pending_2fa_token(token)
    if not pending:
        return ResponseUtil.failure(msg='登录会话不存在或已过期，请重新登录')
    user_id = pending['user_id']
    try:
        user_2fa = await Login2FAService.get_bound_2fa(query_db, user_id)
        allowed_methods = await Login2FAService.get_allowed_methods(request.app.state.redis)
        enforced = await Login2FAService.is_2fa_required(request.app.state.redis, query_db, user_id)
        challenge = TwoFaLoginChallengeModel(
            bound_method=user_2fa.method if user_2fa else None,
            target_masked=Login2FAService.mask_target(user_2fa.target) if user_2fa else None,
            allowed_methods=allowed_methods,
            enforced=enforced,
        )
        return ResponseUtil.success(data=challenge)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@verify2faController.post('/resend', response_model=None)
async def resend_2fa_code(
        request: Request,
        query_db: AsyncSession = Depends(async_get_db),
):
    """
    重发登录验证码（邮箱渠道，60秒节流）
    :param request: Request对象
    :param query_db: 异步orm对象
    :return: 发送结果
    """
    token = LoginService.extract_bearer_token(request)
    pending = LoginService.parse_pending_2fa_token(token)
    if not pending:
        return ResponseUtil.failure(msg='登录会话不存在或已过期，请重新登录')
    user_id = pending['user_id']
    try:
        user_2fa = await Login2FAService.get_bound_2fa(query_db, user_id)
        if not user_2fa or user_2fa.method != TWO_FA_METHOD_EMAIL or not user_2fa.target:
            return ResponseUtil.failure(msg='当前渠道不支持重发验证码')
        await Login2FAService.send_email_code(
            request.app.state.redis, 'login', user_id, user_2fa.target, purpose='login'
        )
        return ResponseUtil.success(msg='验证码已发送')
    except Exception as e:
        from exceptions.exception import LoginException
        if isinstance(e, LoginException):
            return ResponseUtil.failure(msg=e.message)
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
