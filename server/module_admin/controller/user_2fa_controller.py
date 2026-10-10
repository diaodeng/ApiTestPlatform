from fastapi import APIRouter, Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from config.get_db import async_get_db
from module_admin.entity.vo.user_2fa_vo import (
    TWO_FA_METHOD_EMAIL,
    TWO_FA_METHOD_TOTP,
    TwoFaConfirmModel,
    TwoFaDisableModel,
    TwoFaSetupModel,
    TwoFaSetupResultModel,
    TwoFaStatusModel,
)
from module_admin.service.login_2fa_service import Login2FAService
from module_admin.service.login_service import LoginService
from utils.log_util import logger
from utils.response_util import ResponseUtil

# 注意：前缀不能用 /profile——上传静态目录以 /profile 挂载（sub_applications/staticfiles.py），
# 且 Mount 先于路由注册，/profile/xxx 会被静态文件服务吞掉返回 404，故用户侧接口使用 /account/2fa
user2faController = APIRouter(prefix='/account/2fa')


@user2faController.get('/status', response_model=None)
async def get_my_2fa_status(
        request: Request,
        current_user=Depends(LoginService.get_current_user),
        query_db: AsyncSession = Depends(async_get_db),
):
    """
    获取当前用户二次认证状态与可用渠道（个人中心-安全设置）
    :param request: Request对象
    :param current_user: 当前用户
    :param query_db: 异步orm对象
    :return: 状态模型
    """
    user_id = current_user.user.user_id
    try:
        redis = request.app.state.redis
        user_2fa = await Login2FAService.get_bound_2fa(query_db, user_id)
        config = await Login2FAService.get_2fa_config(redis)
        enforced = await Login2FAService.is_2fa_required(redis, query_db, user_id)
        grace_remaining = None
        if config.enforced and await Login2FAService.is_grace_period_active(redis):
            enforced_at_raw = await Login2FAService._Login2FAService__get_config_value(
                redis, 'sys.security.2faEnforcedAt'
            )
            if enforced_at_raw:
                from datetime import datetime, timedelta
                enforced_at = datetime.fromisoformat(enforced_at_raw)
                deadline = enforced_at + timedelta(days=config.grace_period_days or 3)
                grace_remaining = max(0, (deadline - datetime.now()).days)
        status = TwoFaStatusModel(
            enabled=bool(user_2fa and user_2fa.status == '1'),
            method=user_2fa.method if user_2fa else None,
            target=Login2FAService.mask_target(user_2fa.target) if user_2fa else None,
            create_time=user_2fa.create_time if user_2fa else None,
            global_enabled=config.global_enabled,
            allowed_methods=config.allowed_methods or [],
            enforced=enforced,
            grace_remaining_days=grace_remaining,
        )
        # 用 data= 包装：字段在响应的 data 键下且保持 camelCase（与前端 res.data 读取对齐）
        return ResponseUtil.success(data=status)
    except Exception as e:
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@user2faController.post('/setup', response_model=None)
async def setup_2fa(
        request: Request,
        setup_data: TwoFaSetupModel,
        current_user=Depends(LoginService.get_current_user),
        query_db: AsyncSession = Depends(async_get_db),
):
    """
    开始绑定二次认证：TOTP返回密钥与otpauth URI；邮箱发送验证码
    :param request: Request对象
    :param setup_data: 渠道与可选绑定目标
    :param current_user: 当前用户
    :param query_db: 异步orm对象
    :return: 绑定素材
    """
    user_id = current_user.user.user_id
    user_name = current_user.user.user_name
    try:
        redis = request.app.state.redis
        if not await Login2FAService.is_2fa_enabled(redis):
            return ResponseUtil.failure(msg='管理员未开启二次认证功能')
        allowed = await Login2FAService.get_allowed_methods(redis)
        if setup_data.method not in allowed:
            return ResponseUtil.failure(msg='该渠道未被管理员允许，请联系管理员')
        if setup_data.method == TWO_FA_METHOD_TOTP:
            secret, otpauth_uri = await Login2FAService.generate_totp_setup(redis, user_name)
            result = TwoFaSetupResultModel(method=setup_data.method, otpauth_uri=otpauth_uri, secret=secret)
            return ResponseUtil.success(data=result)
        # 邮箱渠道：绑定目标取请求传入或用户资料邮箱
        target = (setup_data.target or '').strip() or (current_user.user.email or '').strip()
        if not target:
            return ResponseUtil.failure(msg='请先填写绑定邮箱')
        await Login2FAService.send_email_code(redis, 'bind', user_id, target, purpose='bind')
        result = TwoFaSetupResultModel(method=setup_data.method, target_masked=Login2FAService.mask_target(target))
        return ResponseUtil.success(data=result, msg='验证码已发送')
    except Exception as e:
        from exceptions.exception import LoginException
        if isinstance(e, LoginException):
            return ResponseUtil.failure(msg=e.message)
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@user2faController.post('/confirm', response_model=None)
async def confirm_2fa(
        request: Request,
        confirm_data: TwoFaConfirmModel,
        current_user=Depends(LoginService.get_current_user),
        query_db: AsyncSession = Depends(async_get_db),
):
    """
    确认绑定二次认证：校验验证码并落库，返回一次性恢复码
    :param request: Request对象
    :param confirm_data: 渠道、验证码与绑定目标
    :param current_user: 当前用户
    :param query_db: 异步orm对象
    :return: 恢复码列表
    """
    user_id = current_user.user.user_id
    try:
        redis = request.app.state.redis
        # 绑定确认阶段同样受防爆破保护
        await Login2FAService.check_verify_lock(redis, user_id)
        method = confirm_data.method.strip().lower()
        verified = False
        if method == TWO_FA_METHOD_TOTP:
            # TOTP：校验请求中携带的密钥（setup阶段生成，绑定成功前不落库）
            verified = Login2FAService.verify_totp_code(confirm_data.target or '', confirm_data.code)
        elif method == TWO_FA_METHOD_EMAIL:
            verified = await Login2FAService.verify_email_code(redis, 'bind', user_id, confirm_data.code)
        if not verified:
            await Login2FAService.record_verify_error(redis, user_id)
            return ResponseUtil.failure(msg='验证码不正确')
        await Login2FAService.clear_verify_error(redis, user_id)
        recovery_codes = await Login2FAService.bind_user_2fa(
            redis=redis,
            query_db=query_db,
            user_id=user_id,
            method=method,
            secret_plain=confirm_data.target if method == TWO_FA_METHOD_TOTP else None,
            target=confirm_data.target if method == TWO_FA_METHOD_EMAIL else None,
        )
        return ResponseUtil.success(msg='绑定成功', dict_content={'recoveryCodes': recovery_codes})
    except Exception as e:
        from exceptions.exception import LoginException
        if isinstance(e, LoginException):
            return ResponseUtil.failure(msg=e.message)
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@user2faController.post('/disable', response_model=None)
async def disable_2fa(
        request: Request,
        disable_data: TwoFaDisableModel,
        current_user=Depends(LoginService.get_current_user),
        query_db: AsyncSession = Depends(async_get_db),
):
    """
    关闭二次认证：必须先通过当前渠道验证（恢复码不可用于关闭）
    :param request: Request对象
    :param disable_data: 当前渠道验证码
    :param current_user: 当前用户
    :param query_db: 异步orm对象
    :return: 操作结果
    """
    user_id = current_user.user.user_id
    try:
        redis = request.app.state.redis
        user_2fa = await Login2FAService.get_bound_2fa(query_db, user_id)
        if not user_2fa or user_2fa.status != '1':
            return ResponseUtil.failure(msg='当前未开启二次认证')
        await Login2FAService.check_verify_lock(redis, user_id)
        verified = False
        if user_2fa.method == TWO_FA_METHOD_TOTP:
            from common.security.crypto_util import CryptoUtil
            secret = CryptoUtil.decrypt_text(user_2fa.secret_enc)
            verified = Login2FAService.verify_totp_code(secret, disable_data.code)
        elif user_2fa.method == TWO_FA_METHOD_EMAIL:
            verified = await Login2FAService.verify_email_code(redis, 'disable', user_id, disable_data.code)
        if not verified:
            await Login2FAService.record_verify_error(redis, user_id)
            return ResponseUtil.failure(msg='验证码不正确，关闭失败')
        await Login2FAService.clear_verify_error(redis, user_id)
        await Login2FAService.disable_user_2fa(query_db, user_id)
        return ResponseUtil.success(msg='二次认证已关闭')
    except Exception as e:
        from exceptions.exception import LoginException
        if isinstance(e, LoginException):
            return ResponseUtil.failure(msg=e.message)
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))


@user2faController.post('/recovery/regenerate', response_model=None)
async def regenerate_recovery_codes(
        request: Request,
        disable_data: TwoFaDisableModel,
        current_user=Depends(LoginService.get_current_user),
        query_db: AsyncSession = Depends(async_get_db),
):
    """
    重新生成恢复码：需当前渠道验证码验证通过
    :param request: Request对象
    :param disable_data: 当前渠道验证码
    :param current_user: 当前用户
    :param query_db: 异步orm对象
    :return: 新恢复码列表
    """
    user_id = current_user.user.user_id
    try:
        redis = request.app.state.redis
        user_2fa = await Login2FAService.get_bound_2fa(query_db, user_id)
        if not user_2fa or user_2fa.status != '1':
            return ResponseUtil.failure(msg='当前未开启二次认证')
        await Login2FAService.check_verify_lock(redis, user_id)
        verified = False
        if user_2fa.method == TWO_FA_METHOD_TOTP:
            from common.security.crypto_util import CryptoUtil
            secret = CryptoUtil.decrypt_text(user_2fa.secret_enc)
            verified = Login2FAService.verify_totp_code(secret, disable_data.code)
        elif user_2fa.method == TWO_FA_METHOD_EMAIL:
            verified = await Login2FAService.verify_email_code(redis, 'disable', user_id, disable_data.code)
        if not verified:
            await Login2FAService.record_verify_error(redis, user_id)
            return ResponseUtil.failure(msg='验证码不正确')
        await Login2FAService.clear_verify_error(redis, user_id)
        recovery_codes = await Login2FAService.regenerate_recovery_codes(query_db, user_id)
        return ResponseUtil.success(msg='恢复码已重新生成', dict_content={'recoveryCodes': recovery_codes})
    except Exception as e:
        from exceptions.exception import LoginException
        if isinstance(e, LoginException):
            return ResponseUtil.failure(msg=e.message)
        logger.exception(e)
        return ResponseUtil.error(msg=str(e))
